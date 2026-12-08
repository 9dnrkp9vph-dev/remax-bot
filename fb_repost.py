"""[08/12 אייל + הבוט] פרסום חוזר בקבוצות פייסבוק — רק לפי בקשה (מודול טהור, stdlib, בלי Flask).

נכס חדש עולה פעם אחת אוטומטית (קבוצות + מרקטפלייס). אחר כך הבוט לא חוזר לקבוצות לבד:
- בכל סבב הבוט שולח את רשימת הנכסים שכבר פורסמו (POST /v2/api/fbbot/queue) — הרשימה האחרונה מחליפה את הקודמת.
- מנהל/מתאמת/סוכן מבקשים במסך /v2/fbrepost "לפרסם עכשיו" או "להכניס לתור", עם חשבון.
- הבוט קורא את הבקשות הפתוחות (GET /v2/api/fbbot/approved), ובקשה נסגרת כשמגיע done עם repost=true לנכס.

הקובץ fb_repost.json ב-MAP_CACHE_DIR: {"queue": {"ts", "items"}, "requests": {מפתח נכס: בקשה}, "history": [...]}.
קובץ פגום → StoreError ועותק .bad בצד; לא נכתב מעליו עד שמתקנים ביד (כמו fb_accounts.Store).
"""
import datetime as _dt
import json
import os
import shutil
import threading

from fb_posts import clean_url, web_url

QUEUE_CAP = 2000
HISTORY_DAYS = 30
EXPIRE_DAYS = 14   # [08/12 ביקורת] בקשה פגה 14 יום אחרי שנוצרה — לא נשלחת יותר לבוט (נשארת במסך עם "פג תוקף" וביטול)
CLOSE_DAYS = 30    # ...ואחרי 30 יום מהיצירה נסגרת לבד להיסטוריה כ-expired
MODES = ("now", "queue")
FIELDS = ("property_key", "fb_url", "suggested_account", "street", "city", "agent",
          "last_round_at", "last_round_groups", "blocked_reason")
_LIMITS = {"property_key": 80, "suggested_account": 100, "street": 120, "city": 80, "agent": 80,
           "last_round_at": 40, "blocked_reason": 200}


class StoreError(Exception):
    """קובץ הבקשות פגום או לא קריא — לא קוראים ולא כותבים עד שמתקנים ביד."""


class NotFound(Exception):
    pass


class Blocked(Exception):
    pass


class Exists(Exception):
    pass


def _s(x, n):
    return " ".join(str(x if x is not None else "").split())[:n]


def key(k):
    """מפתח נכס כמו social_publish._key: בלי הקידומת L:."""
    k = str(k or "").strip()
    return k[2:] if k.startswith("L:") else k


def clean_items(items):
    """רשימת הבוט → פריטים נקיים: רק אובייקטים עם property_key, כפילויות נזרקות (הראשון נשאר), עד QUEUE_CAP."""
    if not isinstance(items, list):
        return []
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict):
            continue
        pk = key(_s(it.get("property_key"), _LIMITS["property_key"]))
        if not pk or pk in seen:
            continue
        seen.add(pk)
        o = {f: _s(it.get(f), n) for f, n in _LIMITS.items()}
        o["property_key"] = pk
        o["suggested_account"] = o["suggested_account"].lower()
        o["fb_url"] = web_url(it.get("fb_url"))
        try:
            o["last_round_groups"] = max(0, min(1000, int(it.get("last_round_groups") or 0)))
        except (TypeError, ValueError):
            o["last_round_groups"] = 0
        out.append(o)
        if len(out) >= QUEUE_CAP:
            break
    return out


def _iso(ts):
    return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).replace(microsecond=0).isoformat()


def held(rec, queue, now):
    """למה בקשה פתוחה לא נשלחת לבוט: "" (נשלחת) · "expired" (14 יום) · "gone" (לא ברשימה הנוכחית) · "blocked"."""
    if now - float(rec.get("ts") or 0) >= EXPIRE_DAYS * 86400:
        return "expired"
    item = next((i for i in (queue or {}).get("items") or [] if i.get("property_key") == rec.get("property_key")), None)
    if item is None:
        return "gone"
    return "blocked" if item.get("blocked_reason") else ""


def _prune(d, now):
    old = [pk for pk, r in d["requests"].items()
           if not isinstance(r, dict) or now - float(r.get("ts") or 0) >= CLOSE_DAYS * 86400]
    for pk in old:
        r = d["requests"].pop(pk)
        if isinstance(r, dict):
            d["history"].append(dict(r, status="expired", closed_ts=float(now)))
    cut = now - HISTORY_DAYS * 86400
    d["history"] = [h for h in d.get("history") or []
                    if isinstance(h, dict) and float(h.get("closed_ts") or h.get("cancelled_ts") or 0) >= cut]


class Store:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except FileNotFoundError:
            d = {}
        except Exception as e:
            self._backup()
            raise StoreError("store unreadable: " + type(e).__name__) from e
        if not isinstance(d, dict):
            self._backup()
            raise StoreError("store is not an object")
        q = d.get("queue")
        if not isinstance(q, dict):
            d["queue"] = {"ts": None, "items": []}
        if not isinstance(d.get("requests"), dict):
            d["requests"] = {}
        if not isinstance(d.get("history"), list):
            d["history"] = []
        return d

    def _backup(self):
        try:
            bak = "%s.bad-%d" % (self.path, int(os.path.getmtime(self.path)))
            if not os.path.exists(bak):
                shutil.copy2(self.path, bak)
        except Exception:
            pass

    def _save(self, data):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def _read(self):
        with self._lock:
            return self._load()

    def _mutate(self, fn, now):
        with self._lock:
            d = self._load()
            out = fn(d)
            _prune(d, now)
            self._save(d)
            return out

    # ---------------------------------------------------------------- queue (מהבוט)

    def set_queue(self, items, ts):
        clean = clean_items(items)

        def _f(d):
            d["queue"] = {"ts": float(ts), "items": clean}
            return len(clean)
        return self._mutate(_f, ts)

    def queue(self):
        q = self._read()["queue"]
        return {"ts": q.get("ts"), "items": list(q.get("items") or [])}

    # ---------------------------------------------------------------- requests

    def request(self, property_key, account, mode, by_name, by_phone, ts, replace=True):
        """בקשה פתוחה אחת לנכס. replace=True — בקשה חדשה מחליפה חשבון/מצב של הפתוחה; False — Exists."""
        if mode not in MODES:
            raise ValueError("bad mode")
        pk = key(property_key)

        def _f(d):
            item = next((i for i in d["queue"].get("items") or [] if i.get("property_key") == pk), None)
            if item is None:
                raise NotFound(pk)
            if item.get("blocked_reason"):
                raise Blocked(item["blocked_reason"])
            cur = d["requests"].get(pk)
            if cur is not None and not replace and held(cur, d["queue"], ts) != "expired":
                raise Exists(pk)
            rec = {"property_key": pk, "fb_url": item.get("fb_url") or "", "street": item.get("street") or "",
                   "city": item.get("city") or "", "agent": item.get("agent") or "",
                   "account": _s(account, 100).lower(), "mode": mode,
                   "approved_by": _s(by_name, 80), "approved_by_phone": _s(by_phone, 20),
                   "approved_at": _iso(ts), "ts": float(ts)}
            d["requests"][pk] = rec
            return dict(rec)
        return self._mutate(_f, ts)

    def get(self, property_key):
        r = self._read()["requests"].get(key(property_key))
        return dict(r) if isinstance(r, dict) else None

    def open_requests(self):
        rs = [dict(r) for r in self._read()["requests"].values() if isinstance(r, dict)]
        rs.sort(key=lambda r: float(r.get("ts") or 0))
        return rs

    def eligible(self, now):
        """מה שהבוט מקבל ב-approved: בקשות פתוחות שהנכס ברשימה הנוכחית, לא חסום ולא פג."""
        d = self._read()
        rs = [dict(r) for r in d["requests"].values() if isinstance(r, dict) and not held(r, d["queue"], now)]
        rs.sort(key=lambda r: float(r.get("ts") or 0))
        return rs

    def _end(self, d, pk, status, now, **extra):
        r = d["requests"].pop(pk, None)
        if not isinstance(r, dict):
            return None
        r = dict(r, status=status, **extra)
        d["history"].append(r)
        return dict(r)

    def cancel(self, property_key, by, ts):
        pk = key(property_key)
        return self._mutate(lambda d: self._end(d, pk, "cancelled", ts, cancelled_by=_s(by, 80),
                                                cancelled_ts=float(ts)), ts)

    @staticmethod
    def _older(r, before):
        """[ביקורת 08/12] done סוגר רק בקשה שנוצרה לפני שה-done הגיע לשרת (לבוט אין זמן משלו ב-done)."""
        return before is None or float(r.get("ts") or 0) < float(before)

    def close(self, property_key, ts, before=None):
        """done עם repost=true לנכס — הבקשה הפתוחה נסגרת (רק אם נוצרה לפני before). אין כזו → None."""
        pk = key(property_key)

        def _f(d):
            r = d["requests"].get(pk)
            if not isinstance(r, dict) or not self._older(r, before):
                return None
            return self._end(d, pk, "done", ts, closed_ts=float(ts))
        return self._mutate(_f, ts)

    def close_by_url(self, fb_url, ts, before=None):
        """גיבוי: done על פוסט שהמפתח שלו לא נפתר — סגירה לפי הקישור ששמור בבקשה."""
        u = clean_url(fb_url)
        if not u:
            return []

        def _f(d):
            pks = [pk for pk, r in d["requests"].items()
                   if isinstance(r, dict) and clean_url(r.get("fb_url")) == u and self._older(r, before)]
            return [self._end(d, pk, "done", ts, closed_ts=float(ts)) for pk in pks]
        return self._mutate(_f, ts)

    def history(self):
        return [dict(h) for h in self._read()["history"]]

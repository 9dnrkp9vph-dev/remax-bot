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
# [08/12 ביקורת + אייל] בקשה פגה 14 יום אחרי "לא לפני" (not_before; בקשה ישנה בלי השדה — מהיצירה) — לא נשלחת
# יותר לבוט (נשארת במסך עם "פג תוקף" וביטול), ואחרי 30 יום נסגרת לבד להיסטוריה כ-expired
EXPIRE_DAYS = 14
CLOSE_DAYS = 30
NOT_BEFORE_MAX_DAYS = 60   # [08/12 אייל] "לא לפני" — מהיום ועד 60 יום קדימה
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


class NoPost(Exception):
    """נכס שהבוט עוד לא פרסם ואין לו פוסט בדף העסקי — אין מה לשכפל לקבוצות."""


try:
    from zoneinfo import ZoneInfo as _ZI
    _IL = _ZI("Asia/Jerusalem")
except Exception:   # בלי מאגר אזורי זמן — שעון חורף קבוע (עדיף על UTC)
    _IL = _dt.timezone(_dt.timedelta(hours=2))


def il_date(ts):
    """התאריך בישראל (YYYY-MM-DD) של רגע ts."""
    return _dt.datetime.fromtimestamp(float(ts), _IL).date().isoformat()


def _day(s):
    try:
        s = str(s or "").strip()
        if len(s) != 10:
            return None
        return _dt.date.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def valid_not_before(s, today):
    """YYYY-MM-DD מהיום (today) ועד NOT_BEFORE_MAX_DAYS קדימה."""
    d, t = _day(s), _day(today)
    return bool(d and t and t <= d <= t + _dt.timedelta(days=NOT_BEFORE_MAX_DAYS))


def day_start(s):
    """חצות (שעון ישראל) של YYYY-MM-DD, באפוק. תאריך לא תקין → None."""
    d = _day(s)
    if d is None:
        return None
    return _dt.datetime(d.year, d.month, d.day, tzinfo=_IL).timestamp()


def _start(rec):
    """ממתי נספר התוקף: חצות של not_before, אבל לא לפני היצירה. בקשה ישנה בלי not_before — מהיצירה.
    [ביקורת I3] בקשה לא מזדקנת בזמן שהנכס חסום: גם חצות של blocked_seen (היום האחרון שהבוט שלח אותו חסום)."""
    out = float(rec.get("ts") or 0)
    for f in ("not_before", "blocked_seen"):
        t = day_start(rec.get(f))
        if t is not None:
            out = max(out, t)
    return out


def expires_on(rec):
    """היום האחרון (ישראל, YYYY-MM-DD) שהבקשה עוד נשלחת לבוט."""
    return il_date(_start(rec) + EXPIRE_DAYS * 86400 - 1)


def not_before_of(rec):
    """not_before של בקשה; בקשה ישנה בלי השדה — תאריך היצירה (ישראל)."""
    nb = str(rec.get("not_before") or "")
    return nb if _day(nb) else il_date(float(rec.get("ts") or 0))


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


def held(rec, queue, now, today=None, active=None):
    """למה בקשה פתוחה לא נשלחת לבוט: "" (נשלחת) · "future" (לא לפני — עוד לא הגיע) · "expired" (14 יום מ-not_before)
    · "blocked" (ברשימת הבוט וחסום) · "gone" (לא פעיל במשרד כש-active ידוע — גם אם עדיין ברשימת הבוט;
      לא ברשימת הבוט ו-active=None (לא ידוע) → gone)
    · "no_post" (לא ברשימת הבוט ואין קישור לפוסט בדף). today — "היום" בישראל (ברירת מחדל: מ-now)."""
    if active is not None and rec.get("property_key") not in active:
        return "gone"   # [ביקורת C1] לא פעיל במשרד — גובר על כל סיבה אחרת (גם אם עדיין ברשימת הבוט)
    if not_before_of(rec) > (today or il_date(now)):
        return "future"
    if now - _start(rec) >= EXPIRE_DAYS * 86400:
        return "expired"
    item = next((i for i in (queue or {}).get("items") or [] if i.get("property_key") == rec.get("property_key")), None)
    if item is not None:
        return "blocked" if item.get("blocked_reason") else ""
    if active is None:
        return "gone"   # לא ברשימת הבוט ולא ידוע אם פעיל
    return "" if rec.get("fb_url") else "no_post"


def now_exp(rec, now):
    """פג תוקף (14 יום מ-not_before) — בקשה חדשה מחליפה אותה גם בלי replace."""
    return now - _start(rec) >= EXPIRE_DAYS * 86400


def _prune(d, now):
    old = [pk for pk, r in d["requests"].items()
           if not isinstance(r, dict) or now - _start(r) >= CLOSE_DAYS * 86400]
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

        blocked = {i["property_key"] for i in clean if i.get("blocked_reason")}
        today = il_date(ts)

        def _f(d):
            d["queue"] = {"ts": float(ts), "items": clean}
            for pk, r in d["requests"].items():   # [ביקורת I3] השעון עומד בזמן החסימה
                if isinstance(r, dict) and pk in blocked:
                    r["blocked_seen"] = today
            return len(clean)
        return self._mutate(_f, ts)

    def queue(self):
        q = self._read()["queue"]
        return {"ts": q.get("ts"), "items": list(q.get("items") or [])}

    # ---------------------------------------------------------------- requests

    def request(self, property_key, account, mode, by_name, by_phone, ts, replace=True, not_before=None, item=None):
        """בקשה פתוחה אחת לנכס. replace=True — בקשה חדשה מחליפה חשבון/מצב של הפתוחה; False — Exists.
        [08/12 אייל] not_before (YYYY-MM-DD, ברירת מחדל היום בישראל — החלון נבדק בשרת).
        נכס שלא ברשימת הבוט (עוד לא פורסם בקבוצות) — item מהשרת: {street, city, agent, fb_url}; בלי fb_url → NoPost.
        חסום ברשימת הבוט: "עכשיו" → Blocked; "לתור" מותר (יוצא לבוט אחרי שהחסימה תסתיים)."""
        if mode not in MODES:
            raise ValueError("bad mode")
        pk = key(property_key)
        nb = str(not_before or "") if _day(not_before) else il_date(ts)

        def _f(d):
            it = next((i for i in d["queue"].get("items") or [] if i.get("property_key") == pk), None)
            if it is None:
                if not isinstance(item, dict):
                    raise NotFound(pk)
                it = {"fb_url": web_url(item.get("fb_url")), "street": _s(item.get("street"), _LIMITS["street"]),
                      "city": _s(item.get("city"), _LIMITS["city"]), "agent": _s(item.get("agent"), _LIMITS["agent"])}
                if not it["fb_url"]:
                    raise NoPost(pk)
            elif it.get("blocked_reason") and mode == "now":
                raise Blocked(it["blocked_reason"])
            cur = d["requests"].get(pk)
            if cur is not None and not replace and not now_exp(cur, ts):
                raise Exists(pk)
            rec = {"property_key": pk, "fb_url": it.get("fb_url") or "", "street": it.get("street") or "",
                   "city": it.get("city") or "", "agent": it.get("agent") or "",
                   "account": _s(account, 100).lower(), "mode": mode, "not_before": nb,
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

    def eligible(self, now, today=None, active=None):
        """מה שהבוט מקבל ב-approved: בקשות פתוחות שלא ממתינות (held ריק) — "לא לפני" הגיע, לא פגו, ו:
        הנכס ברשימת הבוט ולא חסום, או לא ברשימה אבל פעיל (active) ויש לו פוסט בדף. first_time = לא ברשימת הבוט."""
        d = self._read()
        inq = {i.get("property_key") for i in d["queue"].get("items") or []}
        rs = [dict(r, not_before=not_before_of(r), first_time=r.get("property_key") not in inq)
              for r in d["requests"].values()
              if isinstance(r, dict) and not held(r, d["queue"], now, today=today, active=active)]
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

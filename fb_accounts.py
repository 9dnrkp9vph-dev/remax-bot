"""Facebook agent accounts: states, the short-lived verification-code encryption, and the clone decision (pure, no Flask).

Effie never holds a Facebook login or password (06/12, the bot owner's decision): they live only in the
bot's vault. FB_CRED_KEY encrypts only the verification code an agent types while the bot waits for it."""
import base64
import json
import os
import shutil
import threading

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def load_key(env):
    try:
        key = base64.b64decode((env.get("FB_CRED_KEY") or "").strip(), validate=True)
    except Exception:
        return None
    return key if len(key) == 32 else None


def encrypt(key, text):
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, text.encode("utf-8"), None)
    return "v1:" + base64.urlsafe_b64encode(nonce + ct).decode()


def decrypt(key, blob):
    try:
        if not blob.startswith("v1:"):
            raise ValueError("bad format")
        raw = base64.urlsafe_b64decode(blob[3:].encode())
        if len(raw) < 28:
            raise ValueError("too short")
        return AESGCM(key).decrypt(raw[:12], raw[12:], None).decode("utf-8")
    except ValueError:
        raise
    except (InvalidTag, Exception) as e:
        raise ValueError("decrypt failed") from e


# ---------------------------------------------------------------- states

CONSENT_V = "2"   # 06/12 ערב: הסכמה בלבד — פרטי הכניסה רק בטופס המאובטח של הבוט
BOT_STATUSES = ("needs_code", "needs_device", "connected", "paused", "error", "removed")
CODE_TTL = 600
CODE_WAIT_TTL = 720    # needs_code בלי קוד — אחרי 12 דקות → error ("נסה שוב"). הבוט מחכה לקוד רק CODE_TTL (10 דק')
DEVICE_TTL = 1800
SUBMITS_MAX, SUBMITS_WINDOW = 3, 86400
CODES_MAX, CODES_WINDOW = 5, 3600


class LimitError(Exception):
    pass


class StateError(Exception):
    pass


class StoreError(Exception):
    """קובץ הרשומות פגום או לא קריא — לא קוראים ולא כותבים עד שמתקנים ביד."""


def account_for(agent9):
    return "a" + agent9


def _touch(rec, now):
    rec["updated_ts"] = now


def _drop(rec, *keys):
    for k in keys:
        rec.pop(k, None)
    if "code" in keys:
        rec.pop("code_ts", None)


# שדות של הגרסה הראשונה (06/12 בבוקר), כשהסיסמה עוד עברה דרך אפי — נמחקים בכל sweep ו-submit
LEGACY_SECRETS = ("pw", "login", "login_masked")


def strip_legacy(rec):
    for k in LEGACY_SECRETS:
        rec.pop(k, None)


def _recent(lst, now, window):
    return [t for t in (lst or []) if now - t < window]


def can_retry(rec, consent_v=CONSENT_V):
    """שגיאה אחרי שאייל כבר אישר (קוד שלא הוזן, שגיאת בוט), באותה גרסת הסכמה — ניסיון חוזר בלי אישור חדש.
    ניתוק אמיתי עובר דרך removed, שמוחק את approved_ts — אחריו צריך אישור מחדש."""
    return (rec.get("status") == "error" and rec.get("approved_ts") is not None
            and rec.get("consent_v") == consent_v)


def submit(rec, *, agent9, agent, consent_v, now, profile_url=""):
    """בקשת חיבור = הסכמה בלבד. אין פרטי כניסה — הם מוזנים בטופס המאובטח של הבוט.
    מחזיר "requested" (ממתין לאישור אייל) או "retry" (אושר כבר — ישר ל-approved)."""
    if rec.get("status", "none") not in ("none", "error"):
        raise StateError("submit not allowed from " + str(rec.get("status")))
    subs = _recent(rec.get("submits"), now, SUBMITS_WINDOW)
    if len(subs) >= SUBMITS_MAX:
        rec["submits"] = subs
        raise LimitError("too many submits")
    subs.append(now)
    retry = can_retry(rec, consent_v)
    _drop(rec, "code", "message", "paused_until", "profile_name")
    strip_legacy(rec)
    if retry:
        rec.update(status="approved", submits=subs, retry_ts=now)
        _touch(rec, now)
        return "retry"
    rec.update(agent9=agent9, agent=agent, account=rec.get("account") or account_for(agent9),
               status="pending_approval", profile_url=profile_url,
               consent_v=consent_v, consent_ts=now, requested_ts=now, submits=subs)
    _touch(rec, now)
    return "requested"


def approve(rec, now):
    if rec.get("status") != "pending_approval":
        raise StateError("approve only from pending_approval")
    _drop(rec, "code")
    rec.update(status="approved", approved_ts=now)
    _touch(rec, now)
    return "approved"


def reject(rec, now):
    if rec.get("status") != "pending_approval":
        raise StateError("reject only from pending_approval")
    _drop(rec, "code")
    rec["status"] = "none"
    _touch(rec, now)
    return "rejected"


def request_disconnect(rec, now):
    _drop(rec, "code")
    rec["status"] = "disconnecting"
    _touch(rec, now)


def put_code(rec, code_blob, now):
    if rec.get("status") != "needs_code":
        raise StateError("code only in needs_code")
    puts = _recent(rec.get("code_puts"), now, CODES_WINDOW)
    if len(puts) >= CODES_MAX:
        rec["code_puts"] = puts
        raise LimitError("too many codes")
    puts.append(now)
    rec.update(code=code_blob, code_ts=now, code_puts=puts)
    _touch(rec, now)


def device_ack(rec, now):
    if rec.get("status") != "needs_device":
        raise StateError("ack only in needs_device")
    rec["device_ack_ts"] = now
    _touch(rec, now)


def take_code(rec, now):
    blob = rec.get("code")
    if not blob:
        return None
    ts = rec.get("code_ts") or 0
    _drop(rec, "code")
    _touch(rec, now)
    return blob if now - ts <= CODE_TTL else None


def bot_status(rec, status, payload, now):
    """Apply a bot report. Returns the status as the event to notify, or None
    when a status other than needs_code repeats unchanged, or when the record belongs to an
    agent and is none/pending_approval (any report, removed included, is ignored there).
    A stored code is always dropped."""
    if status not in BOT_STATUSES:
        raise StateError("bad status " + str(status))
    payload = payload or {}
    prev = rec.get("status")
    if rec.get("agent9") and prev in (None, "none", "pending_approval"):
        # removed חוזר (כבר none) או מאוחר (הסוכן כבר שלח בקשה חדשה) — בלי שינוי ובלי הודעה
        return None
    if status != "removed" and prev == "disconnecting":
        return None
    _drop(rec, "code")
    if status == "removed":
        keep = {k: rec[k] for k in ("agent9", "agent", "account", "fallback", "active", "submits", "code_puts") if k in rec}
        rec.clear()
        rec.update(keep, status="none")
        _touch(rec, now)
        return "removed"
    rec["status"] = status
    msg = str(payload.get("message") or "")[:300]
    if msg:
        rec["message"] = msg
    else:
        rec.pop("message", None)
    if "groups_pending" in payload:
        rec["groups_pending"] = bool(payload["groups_pending"])
    if payload.get("profile_url"):
        rec["profile_url"] = str(payload["profile_url"])[:500]
    # detail (2FA): לאן נשלח הקוד / על איזה מספר ללחוץ — רק בזמן המתנה; כל דיווח מחליף את הקודם
    detail = " ".join(str(payload.get("detail") or "").split())[:200]
    if detail and status in ("needs_code", "needs_device"):
        rec["detail"] = detail
    else:
        rec.pop("detail", None)
    if status != "needs_device":
        rec.pop("device_ack_ts", None)
    if status == "needs_code":
        rec["code_wait_ts"] = now
    else:
        rec.pop("code_wait_ts", None)
    if status == "needs_device":
        rec["device_ts"] = now
        rec.pop("device_ack_ts", None)
    elif status == "connected":
        rec.pop("message", None)
        rec.pop("paused_until", None)
        if payload.get("profile_name"):
            rec["profile_name"] = str(payload["profile_name"])[:200]
    elif status == "paused":
        rec["paused_until"] = payload.get("paused_until")
    elif status == "error":
        rec["message"] = msg
    _touch(rec, now)
    if prev == status and status != "needs_code":
        return None
    return status


def sweep(rec, now):
    st = rec.get("status")
    strip_legacy(rec)
    if st == "needs_device":
        since = rec.get("device_ts") if rec.get("device_ts") is not None else rec.get("updated_ts", 0)
        if now - since > DEVICE_TTL:
            _drop(rec, "code")
            rec.update(status="error", message="לא התקבל אישור — נסה שוב")
            _touch(rec, now)
            return "error"
    if rec.get("code") and now - (rec.get("code_ts") or 0) > CODE_TTL:
        _drop(rec, "code")
    if st == "needs_code" and not rec.get("code"):
        if rec.get("code_wait_ts") is None:   # רשומה מלפני השדה — מתחילים לספור עכשיו
            rec["code_wait_ts"] = now
            return None
        puts = rec.get("code_puts") or []
        since = max([rec["code_wait_ts"]] + [t for t in puts[-1:]])   # קוד שהוזן לאחרונה מאריך
        if now - since > CODE_WAIT_TTL:
            _drop(rec, "code")
            rec.pop("code_wait_ts", None)
            rec.update(status="error", message="לא הוזן קוד אימות בזמן — לחץ נסה שוב")
            _touch(rec, now)
            return "error"
    return None


def is_active(rec):
    """מתג "פעיל בבוט" פר-סוכן (אייל). ברירת מחדל: פעיל — רק False מפורש מכבה."""
    return rec.get("active") is not False


def action(rec):
    st = rec.get("status")
    if st == "disconnecting":
        return "disconnect"   # ניתוק תמיד מותר, גם לסוכן כבוי
    if not is_active(rec):
        return "none"
    if st == "approved":
        return "connect"
    if st == "needs_code":
        return "connect" if rec.get("code") else "none"
    if st == "needs_device":
        ack = rec.get("device_ack_ts")
        return "connect" if ack is not None and ack >= (rec.get("device_ts") or 0) else "none"
    return "none"


_PUBLIC = ("agent9", "agent", "account", "status", "consent_ts", "consent_v", "profile_url",
           "profile_name", "message", "detail", "paused_until", "groups_pending", "fallback",
           "requested_ts", "approved_ts", "device_ts", "code_wait_ts", "updated_ts")


def public_view(rec):
    v = {k: rec[k] for k in _PUBLIC if k in rec}
    v.setdefault("status", "none")
    v["active"] = is_active(rec)
    v["can_retry"] = can_retry(rec)
    v["has_code"] = bool(rec.get("code"))
    return v


class Store:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()

    def _load(self):
        """קובץ חסר = ריק. קובץ פגום/לא קריא: עותק בצד (path.bad-<mtime>) ו-StoreError —
        כדי ש-mutate לא ישמור {} מעל הנתונים."""
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except FileNotFoundError:
            return {}
        except Exception as e:
            self._backup()
            raise StoreError("store unreadable: " + type(e).__name__) from e
        if not isinstance(d, dict):
            self._backup()
            raise StoreError("store is not an object")
        return d

    def _backup(self):
        try:
            bak = "%s.bad-%d" % (self.path, int(os.path.getmtime(self.path)))
            if not os.path.exists(bak):   # אותו קובץ פגום — עותק אחד, לא בכל בקשה
                shutil.copy2(self.path, bak)
        except Exception:
            pass

    def _save(self, data):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def all(self):
        with self._lock:
            return self._load()

    def mutate(self, fn):
        with self._lock:
            data = self._load()
            out = fn(data)
            self._save(data)
            return out


# ---------------------------------------------------------------- decision

def decide_account(agent_names, recs, fallback_account, canon):
    """Pick the Facebook account to clone from for the given agent names.

    Order: the first matched record that is connected wins; otherwise any paused
    record means skip (None); otherwise a record with fallback on gives fallback_account;
    otherwise None. Names and record agents are matched by canon(); empty keys never match.
    A record with active=False is ignored entirely: no own account, no fallback, no paused-skip."""
    by_canon = {}
    for r in recs or []:
        if not is_active(r):
            continue
        key = canon(r.get("agent") or "")
        if key:
            by_canon.setdefault(key, []).append(r)
    matched = []
    for name in agent_names or []:
        key = canon(name or "")
        if key:
            matched.extend(by_canon.get(key, []))
    for r in matched:
        if r.get("status") == "connected" and r.get("account"):
            return r["account"]
    if any(r.get("status") == "paused" for r in matched):
        return None
    if fallback_account and any(r.get("fallback") for r in matched):
        return fallback_account
    return None

# tests/fb_accounts/test_api_me.py — Task 4: נתיבי הסוכן /v2/api/me/fb*, הודעות וואטסאפ והערת הבוט
import os, sys, tempfile, base64, json, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbacc_")
os.environ["MAP_CACHE_DIR"] = TMP
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
KEY = base64.b64encode(os.urandom(32)).decode()
os.environ["FB_CRED_KEY"] = KEY
ADMIN9 = "509999999"
os.environ["FB_BOT_ADMIN_PHONE"] = "0" + ADMIN9
os.environ["APP_BASE_URL"] = "https://effie.example.com"
os.environ.pop("FB_BOT_WAKE_URL", None)
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import app as A
import fb_accounts as F

SESS = {"phone": "0541234567", "name": "נדב", "role": "agent"}
AUTH = {"on": True}
A._web_auth = lambda: (dict(SESS) if AUTH["on"] else None)
sent, woke = [], []
A.send_text = lambda to, text: (sent.append((to, text)), True)[1]
REAL_WAKE = A.__dict__.get("_fb_wake")
A._fb_wake = lambda reason, account: woke.append((reason, account))
QUIET = {"on": False}
A._quiet_hours = lambda: QUIET["on"]
VPH = set()
A._agent_vphones9 = lambda: set(VPH)
A._log_activity = lambda *a, **k: None

c = A.app.test_client()
ME = "541234567"
ACC = "a" + ME
LINK = "https://effie.example.com/v2/home?me=fb"
def rec():
    return store.all().get(ME) or {}

def bot(status, payload=None):
    store.mutate(lambda d: F.bot_status(d[ME], status, payload or {}, __import__("time").time()))

def disk():
    return open(os.path.join(TMP, "fb_accounts.json"), encoding="utf-8").read()

def no_secrets(text, *secrets):
    return all(s not in text for s in secrets)

# 401 בלי כניסה
AUTH["on"] = False
for m, p in (("get", "/v2/api/me/fb"), ("post", "/v2/api/me/fb"), ("post", "/v2/api/me/fb/code"),
             ("post", "/v2/api/me/fb/device"), ("post", "/v2/api/me/fb/disconnect")):
    ck(getattr(c, m)(p, json={}).status_code == 401, "401 " + p)
AUTH["on"] = True
store = A._fb_store()

# GET ראשון — none, enabled
j = c.get("/v2/api/me/fb").json
ck(j["ok"] and j["enabled"] is True and j["code_enabled"] is True and j["rec"]["status"] == "none", j)

# בלי הסכמה → 400
r = c.post("/v2/api/me/fb", json={})
ck(r.status_code == 400 and r.json["reason"] == "consent", r.json)
ck(not sent, "no message on rejected form")

# שליחה תקינה — הסכמה בלבד. סיסמה/כניסה שנשלחות בכל זאת (לקוח ישן) — מתעלמים, לא נשמרות בשום מקום
r = c.post("/v2/api/me/fb", json={"login": "a@b.co", "password": "Secr3t!", "pw": "Secr3t!",
                                  "profile_url": "https://facebook.com/x", "consent": True})
ck(r.status_code == 200 and r.json["ok"] and r.json["rec"]["status"] == "pending_approval", r.json)
ck(no_secrets(r.get_data(as_text=True), "Secr3t!", "a@b.co"), "no secrets in POST response")
g = c.get("/v2/api/me/fb").get_data(as_text=True)
ck(no_secrets(g, "Secr3t!", "a@b.co") and "login_masked" not in g, "no pw / login in GET")
ck(sent and sent[-1][0].endswith(ADMIN9), "eyal notified: %r" % sent)
ck(LINK in sent[-1][1] and no_secrets(sent[-1][1], "Secr3t!", "a@b.co"), sent[-1][1])
ck(not woke, "no wake on submit")
ck(no_secrets(disk(), "Secr3t!", "a@b.co"), "nothing pw-like on disk")
ck(not any(k in rec() for k in ("pw", "login", "login_masked", "password")), "no credential fields: %r" % rec())
ck(rec()["account"] == ACC and rec()["agent"] == "נדב" and rec()["consent_v"] == "2", rec())

# שליחה שנייה כשממתין → 409
r = c.post("/v2/api/me/fb", json={"consent": True})
ck(r.status_code == 409, r.status_code)

# קוד לפני needs_code → 409, ולא נשמר
ck(c.post("/v2/api/me/fb/code", json={"code": "123456"}).status_code == 409, "code before needs_code")
ck(not rec().get("code"), "code not stored")
# device לפני needs_device → 409
ck(c.post("/v2/api/me/fb/device", json={}).status_code == 409, "device before needs_device")

# אישור → ההודעה לסוכן מסבירה שפרטי הכניסה מוזנים בטופס המאובטח של הבוט, לא באפי
store.mutate(lambda d: F.approve(d[ME], __import__("time").time()))
at = A._fb_text(rec(), "approved")
ck("טופס המאובטח" in at and "לא באפי" in at and LINK in at, at)
# needs_code בשעות שקט נשלח מיד
bot("needs_code")
QUIET["on"] = True
before = len(sent)
A._fb_notify(rec(), "needs_code")
ck(len(sent) == before + 1 and sent[-1][0].endswith(ME) and LINK in sent[-1][1], "needs_code sent now in quiet")
ck(not rec().get("outbox"), "needs_code not queued")
QUIET["on"] = False

# קוד לא תקין → 400
for bad in ("12", "1234", "12345", "123456789", "12ab56", ""):   # פייסבוק: 6–8 ספרות
    ck(c.post("/v2/api/me/fb/code", json={"code": bad}).status_code == 400, "bad code " + bad)
ck(not woke, "no wake on bad code")
r = c.post("/v2/api/me/fb/code", json={"code": "483921"})
ck(r.status_code == 200 and r.json["ok"] and r.json["rec"]["has_code"] is True, r.json)
ck("483921" not in r.get_data(as_text=True), "code not echoed")
ck(woke[-1] == ("code", ACC), woke)
ck("483921" not in disk() and rec().get("code"), "code encrypted on disk")
ck(all("483921" not in t for _, t in sent), "code never in a message")

ck(c.post("/v2/api/me/fb/code", json={"code": "12345678"}).status_code == 200, "8-digit code ok")

# needs_device → אישרתי
bot("needs_device")
r = c.post("/v2/api/me/fb/device", json={})
ck(r.status_code == 200 and r.json["ok"], r.json)
ck(woke[-1] == ("device", ACC) and rec().get("device_ack_ts"), woke)

# connected בשעות שקט → outbox, ונשלח ב-GET הראשון אחרי השקט
bot("connected", {"profile_name": "Nadav R"})
QUIET["on"] = True
before = len(sent)
A._fb_notify(rec(), "connected")
ck(len(sent) == before and rec().get("outbox") == ["connected"], rec().get("outbox"))
c.get("/v2/api/me/fb")
ck(len(sent) == before, "still quiet — not flushed")
QUIET["on"] = False
j = c.get("/v2/api/me/fb").json
ck(len(sent) == before + 1 and sent[-1][0].endswith(ME) and LINK in sent[-1][1], sent[-1:])
ck(not rec().get("outbox") and "outbox" not in j["rec"], "outbox cleared, not exposed")
c.get("/v2/api/me/fb")
ck(len(sent) == before + 1, "flushed once")

# recent: 5 הפרסומים האחרונים של החשבון בלבד, מהחדש לישן; כשל → []
class _SB:
    rows = []
    @staticmethod
    def fb_posts_recent(days):
        _SB.days = days
        if _SB.rows is None: raise RuntimeError("sb down")
        return list(_SB.rows)
_sb0 = A.__dict__.get("_sbdb")
A._sbdb = _SB
_SB.rows = [{"ts": "2026-12-0%dT10:00:00+00:00" % d, "platform": "group", "target": "g%d" % d, "account": ACC,
             "listing_url": "https://x.example.com/%d" % d} for d in range(1, 8)]
_SB.rows.append({"ts": "2026-12-09T10:00:00+00:00", "platform": "group", "target": "other", "account": "a500000000"})
rc = c.get("/v2/api/me/fb").json["recent"]
ck(_SB.days == 30 and len(rc) == 5 and [x["target"] for x in rc] == ["g7", "g6", "g5", "g4", "g3"], rc)
ck(set(rc[0]) == {"ts", "platform", "target"}, rc[0])
_SB.rows = None
ck(c.get("/v2/api/me/fb").json["recent"] == [], "sb failure → []")
if _sb0 is not None: A._sbdb = _sb0
else: del A._sbdb

# ניתוק ממחובר → disconnecting + הערה
r = c.post("/v2/api/me/fb/disconnect", json={})
ck(r.status_code == 200 and r.json["rec"]["status"] == "disconnecting", r.json)
ck(woke[-1] == ("disconnect", ACC), woke)
bot("removed")
ck(rec()["status"] == "none", rec())
# ניתוק מ-none → 409
ck(c.post("/v2/api/me/fb/disconnect", json={}).status_code == 409, "disconnect from none")

# ביטול בקשה ממתינה: חוזר ל-none, בלי הערה ובלי הודעה
r = c.post("/v2/api/me/fb", json={"consent": True})
ck(r.status_code == 200, r.json)   # שליחה 2 היום
nw, ns = len(woke), len(sent)
r = c.post("/v2/api/me/fb/disconnect", json={})
ck(r.status_code == 200 and r.json["rec"]["status"] == "none", r.json)
ck(len(woke) == nw and len(sent) == ns, "cancel: no wake, no message")

# הגבלת קצב: 3 שליחות ביום
ck(c.post("/v2/api/me/fb", json={"consent": True}).status_code == 200, "submit 3")
c.post("/v2/api/me/fb/disconnect", json={})
r = c.post("/v2/api/me/fb", json={"consent": True})
ck(r.status_code == 429, r.status_code)

# הגירה: רשומה ישנה עם סיסמה/כניסה — ה-tick מוחק את השדות; אושר נשאר אושר (אין יותר תפוגת סיסמה)
def old(d):
    d[ME].update(status="approved", pw="v1:x", login="old@example.com", login_masked="ol***@example.com", approved_ts=1.0)
store.mutate(old)
ns = len(sent)
j = c.get("/v2/api/me/fb").json
ck(j["rec"]["status"] == "approved" and len(sent) == ns, j)
ck(not any(k in rec() for k in ("pw", "login", "login_masked")) and "old@example.com" not in disk(), rec())

# לסוכן יש רק מספר מרכזיה → אין הודעה, אין קריסה
VPH.add(ME)
ns = len(sent)
A._fb_notify(rec(), "approved")
ck(len(sent) == ns, "no message to virtual phone")
VPH.clear()
# טלפון שלא מתחיל ב-5 → אין הודעה
A._fb_notify({"agent9": "31234567", "status": "approved"}, "approved")
ck(len(sent) == ns, "no message to landline")
# משתמש בלי טלפון → 400, לא קורס
SESS["phone"] = ""
ck(c.post("/v2/api/me/fb", json={"consent": True}).status_code == 400, "no phone")
SESS["phone"] = "0541234567"

# outbox שלא תואם יותר למצב — לא נשלח
# (א) בקשה בשעות שקט ואז ביטול → אייל לא מקבל "ביקש לחבר"
store.mutate(lambda d: d.__setitem__("541111111", {}))
S2 = {"phone": "0541111111", "name": "רוני", "role": "agent"}
SESS.update(S2)
QUIET["on"] = True
ns = len(sent)
ck(c.post("/v2/api/me/fb", json={"consent": True}).status_code == 200, "q submit")
ck(store.all()["541111111"].get("outbox") == ["requested"] and len(sent) == ns, "requested queued")
ck(c.post("/v2/api/me/fb/disconnect", json={}).json["rec"]["status"] == "none", "cancel in quiet")
ck(not store.all()["541111111"].get("outbox"), "cancel clears outbox")
store.mutate(lambda d: d["541111111"].__setitem__("outbox", ["requested"]))   # גם אם נשאר — נזרק בשחרור
QUIET["on"] = False
c.get("/v2/api/me/fb")
ck(len(sent) == ns and not store.all()["541111111"].get("outbox"), "stale requested dropped: %r" % sent[ns:])
# (ב) connected נדחה ואז ניתוק → לא נשלח "מחובר"
store.mutate(lambda d: d["541111111"].update(status="connected", account="a541111111", agent9="541111111", agent="רוני"))
QUIET["on"] = True
A._fb_notify(store.all()["541111111"], "connected", "541111111")
ck(store.all()["541111111"].get("outbox") == ["connected"], "connected queued")
ck(c.post("/v2/api/me/fb/disconnect", json={}).json["rec"]["status"] == "disconnecting", "disconnect in quiet")
ck(not store.all()["541111111"].get("outbox"), "disconnect clears outbox")
store.mutate(lambda d: d["541111111"].__setitem__("outbox", ["connected", "approved"]))
QUIET["on"] = False
c.get("/v2/api/me/fb")
ck(len(sent) == ns and not store.all()["541111111"].get("outbox"), "stale connected dropped")
# (ג) אירוע תואם עדיין נשלח
store.mutate(lambda d: d["541111111"].update(status="paused", outbox=["paused"]))
c.get("/v2/api/me/fb")
ck(len(sent) == ns + 1 and sent[-1][0].endswith("541111111"), "matching event sent")
# (ד) כשל שליחה בשחרור לא מפיל את ה-GET
def _boom(to, text): raise RuntimeError("wa down")
_st = A.send_text; A.send_text = _boom
store.mutate(lambda d: d["541111111"].update(outbox=["paused"]))
_fs = A._fb_send if "_fb_send" in A.__dict__ else None
A._fb_send = lambda r, e: _boom(None, None)
ck(c.get("/v2/api/me/fb").status_code == 200, "send failure → no 500")
A.send_text = _st
if _fs: A._fb_send = _fs
SESS.update({"phone": "0541234567", "name": "נדב", "role": "agent"})

# FB_CRED_KEY חסר → רק הזנת הקוד לא זמינה; הבקשה עצמה עובדת
os.environ.pop("FB_CRED_KEY")
j = c.get("/v2/api/me/fb").json
ck(j["enabled"] is True and j["code_enabled"] is False, j)
SESS.update({"phone": "0546666666", "name": "בלי מפתח", "role": "agent"})
r = c.post("/v2/api/me/fb", json={"consent": True})
ck(r.status_code == 200 and r.json["rec"]["status"] == "pending_approval", r.json)
SESS.update({"phone": "0541234567", "name": "נדב", "role": "agent"})
ck(c.post("/v2/api/me/fb/code", json={"code": "123456"}).json["reason"] == "disabled", "disabled code")
os.environ["FB_CRED_KEY"] = KEY

# כל ההודעות: בלי סודות, עם הקישור
ck(all(LINK in t and no_secrets(t, "Secr3t!", "Pw2", "a@b.co", "483921") for _, t in sent), sent)

# _fb_wake האמיתי: בלי URL לא עושה כלום ולא קורס; עם URL — POST ברקע עם X-Wake-Key, בלי סודות בגוף
import requests as _rq, threading as _th
calls = []
_orig_post = _rq.post
_rq.post = lambda url, **kw: calls.append((url, kw))
REAL_WAKE("connect", ACC)
ck(not calls, "no url → no call")
os.environ["FB_BOT_WAKE_URL"] = "https://bot.example.com/wake"; os.environ["FB_BOT_WAKE_KEY"] = "wk"
t = REAL_WAKE("connect", ACC)
if t is not None: t.join(3)
ck(calls and calls[0][0] == "https://bot.example.com/wake" and calls[0][1]["json"] == {"reason": "connect", "account": ACC}
   and calls[0][1]["headers"].get("X-Wake-Key") == "wk" and calls[0][1]["headers"].get("Authorization") == "Bearer wk" and calls[0][1]["timeout"] == 5, calls)
def boom(url, **kw): raise RuntimeError("down")
_rq.post = boom
t = REAL_WAKE("connect", ACC)
if t is not None: t.join(3)
_rq.post = _orig_post
os.environ.pop("FB_BOT_WAKE_URL"); os.environ.pop("FB_BOT_WAKE_KEY")
print("OK", n)

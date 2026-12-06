# tests/fb_accounts/test_retry.py — תיקון ביקורת: קוד שלא הוזן / שגיאת בוט לא מחייבים אישור חדש מאייל
import os, sys, tempfile, base64, time, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbretry_")
os.environ["MAP_CACHE_DIR"] = TMP
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ["FB_CRED_KEY"] = base64.b64encode(os.urandom(32)).decode()
os.environ["FB_BOT_ADMIN_PHONE"] = "0509999999"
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
A._web_auth = lambda: {"phone": "0541234567", "name": "נדב", "role": "agent"}
sent, woke, acts = [], [], []
A.send_text = lambda to, text: (sent.append((to, text)), True)[1]
A._fb_wake = lambda reason, account: woke.append((reason, account))
A._quiet_hours = lambda: False
A._agent_vphones9 = lambda: set()
A._log_activity = lambda *a, **k: acts.append(a)
c = A.app.test_client()
store = A._fb_store()
ME, ACC = "541234567", "a541234567"

ck(c.post("/v2/api/me/fb", json={"consent": True}).json["rec"]["status"] == "pending_approval", "request")
now = time.time()
store.mutate(lambda d: (F.approve(d[ME], now), F.bot_status(d[ME], "needs_code", {}, now - F.CODE_WAIT_TTL - 5)))
j = c.get("/v2/api/me/fb").json   # ה-tick מעביר ל-error
ck(j["rec"]["status"] == "error" and j["rec"]["can_retry"] is True, j["rec"])
sent.clear(); woke.clear()
r = c.post("/v2/api/me/fb", json={"consent": True})
ck(r.status_code == 200 and r.json["rec"]["status"] == "approved", r.json)
ck(woke == [("connect", ACC)], ("retry wakes the bot", woke))
ck(not any(t[0].endswith("509999999") for t in sent), ("no new-request message to Eyal", sent))
ck(any("ניסיון חוזר" in str(a) for a in acts), acts)

# ניתוק אמיתי → removed → בקשה חדשה ממתינה שוב לאישור, ואייל מקבל הודעה
c.post("/v2/api/me/fb/disconnect", json={})
c.post("/v2/api/fbbot/status", json={})   # (בלי מפתח — לא משנה כלום)
store.mutate(lambda d: F.bot_status(d[ME], "removed", {}, time.time()))
sent.clear(); woke.clear()
r = c.post("/v2/api/me/fb", json={"consent": True})
ck(r.status_code == 200 and r.json["rec"]["status"] == "pending_approval", r.json)
ck(not woke and any(t[0].endswith("509999999") for t in sent), (woke, sent))
print("OK", n)

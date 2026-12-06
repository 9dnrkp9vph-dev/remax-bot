# tests/fb_accounts/test_store_corrupt.py — תיקון ביקורת 4: קובץ רשומות פגום → שגיאת JSON בנתיבי fb, שאר האתר עובד
import os, sys, tempfile, base64, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbcorrupt_")
os.environ["MAP_CACHE_DIR"] = TMP
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ["FB_CRED_KEY"] = base64.b64encode(os.urandom(32)).decode()
BOTKEY = base64.b64encode(os.urandom(18)).decode()
os.environ["FB_BOT_KEY"] = BOTKEY
os.environ.pop("FB_BOT_WAKE_URL", None)
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import app as A
A._web_auth = lambda: {"phone": "0541234567", "name": "נדב", "role": "agent"}
A._is_dev = lambda p: True
A._quiet_hours = lambda: False
A._log_activity = lambda *a, **k: None
A.send_text = lambda to, text: True
A._fb_wake = lambda reason, account: None

path = os.path.join(TMP, "fb_accounts.json")
BAD = '{"541234567": {"status": "connected", "account": "a5'   # נחתך באמצע
open(path, "w").write(BAD)
c = A.app.test_client()
H = {"X-Auth-Token": "t"}
for meth, url, body, hdr in (("get", "/v2/api/me/fb", None, H),
                             ("post", "/v2/api/me/fb", {"login": "a@example.com", "password": "x", "consent": True}, H),
                             ("post", "/v2/api/me/fb/disconnect", {}, H),
                             ("get", "/v2/api/admin/fb", None, H),
                             ("post", "/v2/api/admin/fb/fallback", {"agent9": "541234567", "on": True}, H),
                             ("get", "/v2/api/fbbot/accounts", None, {"X-Bot-Key": BOTKEY}),
                             ("post", "/v2/api/fbbot/status", {"account": "a541234567", "status": "removed"}, {"X-Bot-Key": BOTKEY})):
    r = getattr(c, meth)(url, json=body, headers=hdr) if body is not None else getattr(c, meth)(url, headers=hdr)
    j = r.get_json(silent=True) or {}
    ck(r.status_code == 503 and j.get("ok") is False and j.get("reason") == "store", (url, r.status_code, j))
    ck(open(path).read() == BAD, ("file untouched after", url))
ck(any(f.startswith("fb_accounts.json.bad-") for f in os.listdir(TMP)), "backup copy made")
r = c.get("/v2/home")
ck(r.status_code == 200, ("unrelated page", r.status_code))
print("OK", n)

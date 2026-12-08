# tests/fb_repost/test_suggest.py — [08/12 ביקורת I2] חשבון מוצע לנכס שלא ברשימת הבוט (סטטוס b) = decide_account
# כמו ב-GET /v2/api/fbbot/posts — כדי שסוכן 2 / חבר צוות בלי חשבון משלו יוכל לבקש מהחשבון של סוכן 1
import os, sys, tempfile, time, datetime as dt, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbr_sug_")
os.environ["MAP_CACHE_DIR"] = TMP
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ.pop("FB_BOT_WAKE_URL", None)
os.environ["FB_BOT_KEY"] = "k1"
os.environ["FB_BOT_FALLBACK_ACCOUNT"] = "eyal"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1
import app as A
import social_publish as SP
NOW = time.time()
iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()
U = lambda k: "https://www.facebook.com/remaxfamily1/posts/pfbid" + k
SESS = {"v": None}
A._web_auth = lambda: (dict(SESS["v"]) if SESS["v"] else None)
A._fb_wake = lambda reason, account: None
A._log_activity = lambda *a, **k: None
A._agent_vphones9 = lambda: set()
A._team_for = lambda name: None
A._alias_key_map = lambda: {}
A._alias_name_map = lambda: {}
A.web_phone_name_map = lambda: {}
A._phones_for_name = lambda name: []
class FakeDB:
    def enabled(self): return True
    def social_urls_recent(self, days):
        return [{"property_key": k, "fb_status": "ok", "fb_permalink": U(k), "created_at": iso(NOW)} for k in ("P1", "P2", "P3")]
    def video_urls_recent(self, days): return []
A._sbdb = FakeDB()
SP.soc_office_rows = lambda G: [
    {"מספר מודעה": "P1", "סוכן 1": "דנה", "סוכן 2": "יהודית"},    # דנה מחוברת (eli)
    {"מספר מודעה": "P2", "סוכן 1": "רון", "סוכן 2": ""},            # רון בגיבוי → eyal
    {"מספר מודעה": "P3", "סוכן 1": "יהודית", "סוכן 2": ""}]         # בלי חשבון → אין מוצע

# [08/12 אייל] לקבוצות רק עם 2+ תמונות אמיתיות — כאן לכל שורה שתי תמונות "אמיתיות" (הכלל נבדק ב-test_images_rule)
_IMGS2 = "https://img.test/1,https://img.test/2"
_rows_noimg = SP.soc_office_rows
SP.soc_office_rows = lambda G: [r if "תמונות" in r else dict(r, **{"תמונות": _IMGS2}) for r in _rows_noimg(G)]
SP.soc_real_images = lambda http, images: (list(images), 0)
A._fb_store().mutate(lambda d: d.update({
    "542222222": {"agent9": "542222222", "agent": "דנה", "account": "eli", "status": "connected"},
    "543333333": {"agent9": "543333333", "agent": "רון", "account": "ron", "status": "error", "fallback": True},
    "k:eyal": {"account": "eyal", "status": "connected", "profile_name": "Eyal"}}))
YEH = {"phone": "0546666666", "name": "יהודית", "role": "agent"}
ADMIN = {"phone": "0500000000", "name": "אייל", "role": "admin"}
c = A.app.test_client()
def L(sess):
    SESS["v"] = sess
    return {i["property_key"]: i for i in c.get("/v2/api/fbrepost/list").json["items"]}
def REQ(sess, pk, acc):
    SESS["v"] = sess
    return c.post("/v2/api/fbrepost/request", json={"property_key": pk, "account": acc, "mode": "queue"})

m = L(ADMIN)
ck(m["P1"]["status"] == "b" and m["P1"]["suggested_account"] == "eli", m["P1"])
ck(m["P2"]["suggested_account"] == "eyal", m["P2"])          # גיבוי — כמו fbbot/posts
ck(m["P3"]["suggested_account"] == "", m["P3"])
m = L(YEH)
ck(set(m) == {"P1", "P3"} and m["P1"]["suggested_account"] == "eli", m)
r = REQ(YEH, "P1", "eli")
ck(r.status_code == 200, ("agent 2 may use agent 1's account", r.json))
r = REQ(YEH, "P3", "eli")
ck(r.status_code == 400 and r.json["reason"] == "bad_account", r.json)
print("OK", n)

# tests/fb_repost/test_images_rule.py — [08/12 אייל] נכס עולה לקבוצות (ראשון וחוזר) רק עם 2+ תמונות אמיתיות:
# אותו כלל של social_publish (MIN_IMAGES, בלי 'תמונות בקרוב'). מסך — "פחות מ-2 תמונות" בלי כפתורים;
# בקשה → 400 few_images; approved לא מחזיר נכס כזה גם אם התבקש קודם.
import os, sys, tempfile, time, datetime as dt, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbr_img_")
os.environ["MAP_CACHE_DIR"] = TMP
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ.pop("FB_BOT_WAKE_URL", None)
os.environ["FB_BOT_KEY"] = "k1"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1
import app as A
import social_publish as SP

# --- העזר המשותף ב-social_publish ---
ck(SP.soc_images_problem([], 1) == SP.PLACEHOLDER_REASON, "only placeholder")
ck(SP.soc_images_problem(["a"], 0) == SP.MIN_IMG_REASON and SP.soc_images_problem(["a"], 2) == SP.MIN_IMG_REASON, "one real")
ck(SP.soc_images_problem(["a", "b"], 1) == "" and SP.soc_images_problem([], 0) == "", "existing callers unchanged")
DL = {"calls": 0, "ph": {"https://img.test/ph1", "https://img.test/ph2"}, "fail": set()}
def fake_real(http, images):
    DL["calls"] += 1
    real = [u for u in images if u not in DL["ph"] and u not in DL["fail"]]
    return real, sum(1 for u in images if u in DL["ph"])
SP.soc_real_images = fake_real
IMG = lambda *xs: ",".join("https://" + x for x in xs)
ck(SP.soc_groups_images({"תמונות": IMG("img.test/1", "img.test/2")}, None) == (True, ""), "2 real")
ck(SP.soc_groups_images({"תמונות": IMG("img.test/1")}, None)[0] is False and DL["calls"] == 1, "1 url → no download needed? (counts)")
ck(SP.soc_groups_images({"תמונות": IMG("img.test/1", "img.test/ph1")}, None) == (False, SP.MIN_IMG_REASON), "1 real + placeholder")
ck(SP.soc_groups_images({"תמונות": IMG("img.test/ph1", "img.test/ph2")}, None) == (False, SP.PLACEHOLDER_REASON), "placeholders")
ck(SP.soc_groups_images({}, None) == (False, "אין תמונות"), "none")
DL["fail"] = {"https://img.test/8", "https://img.test/9"}
ck(SP.soc_groups_images({"תמונות": IMG("img.test/8", "img.test/9")}, None) == (None, ""), "all downloads failed → unknown")
DL["fail"] = set()

# --- השרת ---
NOW = time.time()
iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()
U = lambda k: "https://www.facebook.com/remaxfamily1/posts/pfbid" + k
SESS = {"v": {"phone": "0500000000", "name": "אייל", "role": "admin"}}
A._web_auth = lambda: dict(SESS["v"])
A._fb_wake = lambda reason, account: None
A._log_activity = lambda *a, **k: None
A._agent_vphones9 = lambda: set()
A._phones_for_name = lambda name: []
class FakeDB:
    def enabled(self): return True
    def social_urls_recent(self, days):
        return [{"property_key": k, "fb_status": "ok", "fb_permalink": U(k), "created_at": iso(NOW)} for k in ("G", "F", "P", "Q", "W")]
    def video_urls_recent(self, days): return []
A._sbdb = FakeDB()
ROWS = [{"מספר מודעה": "G", "סוכן 1": "נדב", "תמונות": IMG("img.test/1", "img.test/2")},
        {"מספר מודעה": "F", "סוכן 1": "נדב", "תמונות": IMG("img.test/1")},              # תמונה אחת
        {"מספר מודעה": "P", "סוכן 1": "נדב", "תמונות": IMG("img.test/ph1", "img.test/3")}, # אמיתית אחת + 'בקרוב'
        {"מספר מודעה": "Q", "סוכן 1": "נדב", "תמונות": IMG("img.test/4", "img.test/5")},   # בתור של הבוט
        {"מספר מודעה": "W", "סוכן 1": "נדב", "תמונות": IMG("img.test/6", "img.test/7")}]
SP.soc_office_rows = lambda G: [dict(r) for r in ROWS]
A._fb_store().mutate(lambda d: d.update({"k:eli": {"account": "eli", "agent": "דנה", "status": "connected"}}))
c = A.app.test_client()
H = {"X-Bot-Key": "k1"}
c.post("/v2/api/fbbot/queue", json={"items": [{"property_key": "Q", "fb_url": U("Q"), "suggested_account": "eli"}]}, headers=H)
def L():
    return {i["property_key"]: i for i in c.get("/v2/api/fbrepost/list").json["items"]}
REQ = lambda pk, mode="queue": c.post("/v2/api/fbrepost/request", json={"property_key": pk, "account": "eli", "mode": mode})
AP = lambda: {a["property_key"] for a in c.get("/v2/api/fbbot/approved", headers=H).json["approved"]}

d0 = DL["calls"]
m = L()
ck(DL["calls"] == d0, "list does not download images")
ck(m["F"]["few_images"] is True and not m["F"]["can_queue"] and not m["F"]["can_now"], m["F"])   # לפי מספר הכתובות
ck(m["G"]["few_images"] is False and m["G"]["can_queue"], m["G"])
ck(m["P"]["few_images"] is False, "placeholder not known yet (no download in list)")
r = REQ("F")
ck(r.status_code == 400 and r.json["reason"] == "few_images", r.json)
r = REQ("P")
ck(r.status_code == 400 and r.json["reason"] == "few_images", r.json)   # בבקשה — בדיקה אמיתית (הורדה)
ck(L()["P"]["few_images"] is True, "verdict cached → list shows it")
r = REQ("G")
ck(r.status_code == 200, r.json)
r = REQ("Q", "now")
ck(r.status_code == 200, r.json)
d1 = DL["calls"]
ck(AP() == {"G", "Q"} and DL["calls"] == d1, "approved uses cached verdicts")
# התבקש קודם ואז התמונות התחלפו ל'תמונות בקרוב' / ירדו לאחת → לא יוצא
ROWS[0]["תמונות"] = IMG("img.test/1")
ck(AP() == {"Q"}, "G now has 1 image → not approved")
ck(L()["G"]["few_images"] is True and L()["G"]["request"] is not None, "request kept for cancel")
ROWS[3]["תמונות"] = IMG("img.test/ph1", "img.test/ph2")
ck(AP() == set(), "Q images changed to placeholders → checked again, not approved")
# W: בקשה שנשמרה ישירות (לפני הכלל) — approved בודק גם בלי verdict קודם; הורדה שנכשלה → לא יוצא בסבב הזה
A._fb_repost_store().request("W", "eli", "queue", "x", "", time.time(), item={"fb_url": U("W")})
DL["fail"] = {"https://img.test/6", "https://img.test/7"}
ck("W" not in AP(), "unknown (downloads failed) → not sent this round")
r = REQ("W")
ck(r.status_code == 503 and r.json["reason"] == "temporary", r.json)
DL["fail"] = set()
ck("W" in AP(), "W checked → sent")
print("OK", n)

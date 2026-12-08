# tests/fb_repost/test_url_map.py — [08/12 ביקורת I1] מפת קישור-פוסט→נכס אחת משותפת (done / שיווק בכרטיס / פרסום חוזר):
# עמודות צרות, חלון 90 יום, מטמון 120ש', בנייה אחת בכל פעם (single-flight), מטמון שלילי 30ש' בכשל,
# ו-done שלא מצא במפה במטמון בונה מחדש פעם אחת לפני unknown_post.
import os, sys, tempfile, time, threading, datetime as dt, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbr_urlmap_")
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

NOW = time.time()
iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()
U = lambda k: "https://www.facebook.com/remaxfamily1/posts/pfbid" + k
A._fb_wake = lambda reason, account: None
A._quiet_hours = lambda: False
A._log_activity = lambda *a, **k: None
A._agent_vphones9 = lambda: set()
A._phones_for_name = lambda name: []
A.send_push = lambda *a, **k: True
SESS = {"v": {"phone": "0500000000", "name": "אייל", "role": "admin"}}
A._web_auth = lambda: dict(SESS["v"])
CNT = {"posts": 0, "videos": 0, "days": set(), "full": 0, "reach": 0}
ST = {"fail": False, "slow": 0.0, "posts": [{"property_key": "K1", "fb_status": "ok", "fb_permalink": U("K1"), "created_at": iso(NOW - 60)},
                                           {"property_key": "K1", "fb_status": "ok", "fb_permalink": U("K1old"), "created_at": iso(NOW - 9 * 86400)}]}
class FakeDB:
    def enabled(self): return True
    def social_urls_recent(self, days):
        CNT["posts"] += 1; CNT["days"].add(days)
        if ST["slow"]: time.sleep(ST["slow"])
        if ST["fail"]: raise RuntimeError("down")
        return list(ST["posts"])
    def video_urls_recent(self, days):
        CNT["videos"] += 1; CNT["days"].add(days)
        return [{"property_key": "L:K2", "fb_reel_status": "ok", "fb_reel_permalink": "https://www.facebook.com/reel/2",
                 "created_at": iso(NOW)}]
    def social_recent(self, days): CNT["full"] += 1; return []
    def video_recent(self, days): CNT["full"] += 1; return []
    def fb_posts_recent(self, days):
        CNT["reach"] += 1
        return [{"source_key": "x", "ts": NOW, "account": "eli", "platform": "group", "listing_url": U("K1"), "status": "live"}]
A._sbdb = FakeDB()
SP.soc_office_rows = lambda G: [{"מספר מודעה": "K1", "סוכן 1": "נדב"}, {"מספר מודעה": "K2", "סוכן 1": "נדב"},
                                {"מספר מודעה": "K3", "סוכן 1": "נדב"}]
c = A.app.test_client()
H = {"X-Bot-Key": "k1"}
C = A._fb_url_cache
def reset():
    C.update(ts=0.0, map=None, err_ts=0.0, errs=[])

# --- רשימה: עמודות צרות בלבד (בלי select=*), 90 יום, הקישור החדש לכל נכס ---
reset()
j = c.get("/v2/api/fbrepost/list").json
m = {i["property_key"]: i for i in j["items"]}
ck(m["K1"]["fb_url"] == U("K1") and m["K2"]["fb_url"] == "https://www.facebook.com/reel/2" and m["K3"]["status"] == "c", m)
ck(CNT["full"] == 0 and CNT["days"] == {90}, CNT)   # אותו חלון של done (_FB_RESOLVE_DAYS)
# --- מטמון משותף: רשימה + בקשה + done + שיווק בכרטיס — קריאה אחת ---
p0 = CNT["posts"]
c.get("/v2/api/fbrepost/list")
c.post("/v2/api/fbbot/done", json={"fb_url": U("K1"), "account": "eli", "groups": 1}, headers=H)
ck(c.get("/v2/api/props/fbreach?keys=K1").json["ok"] and CNT["reach"] == 1, CNT)
ck(CNT["posts"] == p0, ("shared cache", CNT["posts"], p0))
# --- done על קישור שלא במטמון → בנייה מחדש אחת לפני unknown_post ---
ST["posts"].append({"property_key": "K3", "fb_status": "ok", "fb_permalink": U("K3"), "created_at": iso(NOW)})
r = c.post("/v2/api/fbbot/done", json={"fb_url": U("K3"), "account": "eli", "groups": 1}, headers=H).json
ck(r.get("reason") != "unknown_post" and CNT["posts"] == p0 + 1, (r, CNT["posts"]))
r = c.post("/v2/api/fbbot/done", json={"fb_url": U("nope"), "account": "eli", "groups": 1}, headers=H).json
ck(r.get("reason") == "unknown_post" and CNT["posts"] == p0 + 2, (r, CNT["posts"]))
# --- single-flight: 6 קריאות במקביל כשהמטמון פג → בנייה אחת ---
reset(); ST["slow"] = 0.3
p0 = CNT["posts"]
ths = [threading.Thread(target=lambda: A._fb_url_map("t")) for _ in range(6)]
[t.start() for t in ths]; [t.join() for t in ths]
ck(CNT["posts"] == p0 + 1, ("single flight", CNT["posts"] - p0))
ST["slow"] = 0.0
# --- מטמון שלילי: מקור נופל → לא מנסים שוב 30 שניות (רשימה), done עדיין בונה מחדש ---
reset(); ST["fail"] = True
p0 = CNT["posts"]
e1, e2 = [], []
A._fb_url_map("t", e1); A._fb_url_map("t", e2)
ck(CNT["posts"] == p0 + 1 and e1 == ["social_recent"] and e2 == ["social_recent"], (CNT["posts"] - p0, e1, e2))
ck("social_recent" in c.get("/v2/api/fbrepost/list").json["errors"] and CNT["posts"] == p0 + 1, "list uses negative cache")
r = c.post("/v2/api/fbbot/done", json={"fb_url": U("K3"), "account": "eli", "groups": 1}, headers=H)
ck(r.status_code == 503 and r.json["reason"] == "temporary", r.json)
C["err_ts"] -= 31
A._fb_url_map("t")
ck(CNT["posts"] >= p0 + 2, "retries after 30s")
ST["fail"] = False
A._fb_url_map("t", fresh=True)
ck(C["errs"] == [] and C["map"].get(U("K1")) == "K1", C)
print("OK", n)

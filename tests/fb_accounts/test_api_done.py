# tests/fb_accounts/test_api_done.py — [07/12 אייל] POST /v2/api/fbbot/done: הבוט סיים נכס → פוש לסוכן של הנכס בלבד,
# + GET /v2/api/props/fbreach (קבוצות השבוע + קישור מרקטפלייס בכרטיס "הנכסים שלי")
import os, sys, tempfile, time, json, re, subprocess, datetime as dt, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbdone_")
os.environ["MAP_CACHE_DIR"] = TMP
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ.pop("FB_BOT_WAKE_URL", None)
os.environ.pop("FB_BOT_KEY", None)
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import fb_posts as FP

# --- טקסט הפוש (טהור) ---
ck(FP.done_text("נץ 5, קרית אתא", 8, False, False) == ("הנכס פורסם בפייסבוק", "נץ 5, קרית אתא: פורסם ב-8 קבוצות"), "first")
ck(FP.done_text("נץ 5, קרית אתא", 8, True, False)[1] == "נץ 5, קרית אתא: פורסם ב-8 קבוצות ובמרקטפלייס", "mp")
ck(FP.done_text("נץ 5, קרית אתא", 3, False, True)[1] == "נץ 5, קרית אתא: פורסם שוב ב-3 קבוצות", "repost")
ck(FP.done_text("נץ 5", 1, False, False)[1] == "נץ 5: פורסם בקבוצה אחת", "singular")
ck(FP.done_text("נץ 5", 0, True, False)[1] == "נץ 5: פורסם במרקטפלייס", "mp only")
ck(FP.done_text("נץ 5", 0, False, False) is None and FP.done_text("נץ 5", 0, False, True) is None, "nothing")
# --- ספירת השבוע לפי נכס (טהור) ---
NOW = time.time()
rows = [{"ts": NOW - 3600, "platform": "group", "status": "live", "listing_url": "https://www.facebook.com/p/A", "target": "g1"},
        {"ts": NOW - 7200, "platform": "group", "status": "pending", "listing_url": "https://www.facebook.com/p/A/", "target": "g2"},
        # [M8] אותה קבוצה שוב (הריל של אותו נכס) — קבוצות שונות נספרות, לא שורות
        {"ts": NOW - 1800, "platform": "group", "status": "live", "listing_url": "https://www.facebook.com/reel/A", "target": "g1"},
        {"ts": NOW - 7200, "platform": "group", "status": "failed", "listing_url": "https://www.facebook.com/p/A"},
        {"ts": NOW - 8 * 86400, "platform": "group", "status": "live", "listing_url": "https://www.facebook.com/p/A"},
        {"ts": NOW - 9 * 86400, "platform": "marketplace", "status": "live", "listing_url": "https://www.facebook.com/p/A",
         "post_url": "https://www.facebook.com/marketplace/item/1"},
        {"ts": NOW - 60, "platform": "group", "status": "live", "listing_url": "https://www.facebook.com/p/UNKNOWN"}]
R = FP.reach(rows, {"https://www.facebook.com/p/A": "K1", "https://www.facebook.com/reel/A": "K1"}.get, NOW - 7 * 86400, NOW)
ck(R == {"K1": {"groups": 2, "mp": "https://www.facebook.com/marketplace/item/1", "mp_ts": NOW - 9 * 86400}}, R)

import app as A
import fb_accounts as F
import social_publish as SP

pushes, quiet = [], [False]
A.send_push = lambda title, body, ids, path=None: (pushes.append((title, body, list(ids), path)), True)[1]
A._fb_wake = lambda reason, account: None
A._quiet_hours = lambda: quiet[0]
A._agent_vphones9 = lambda: set()
A._log_activity = lambda *a, **k: None
PHONES = {"נדב": ["0541111111"], "דנה": ["0542222222"], "רפי": ["0543333333"]}
A._phones_for_name = lambda name: list(PHONES.get(" ".join(str(name or "").split()), []))

iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()
FBROWS = []
BROKEN = {}
class FakeDB:
    def enabled(self): return True
    def social_recent(self, days):
        if BROKEN.get("social"): raise RuntimeError("supabase timeout")
        return [{"property_key": "K1", "fb_status": "ok", "fb_permalink": "https://www.facebook.com/remaxfamily1/posts/pfbidK1", "created_at": iso(NOW - 40 * 86400)},
                {"property_key": "L:K2", "fb_status": "ok", "fb_permalink": "https://www.facebook.com/remaxfamily1/posts/pfbidK2", "created_at": iso(NOW - 3600)},
                {"property_key": "K3", "fb_status": "ok", "fb_permalink": "https://www.facebook.com/remaxfamily1/posts/pfbidK3", "created_at": iso(NOW - 3600)},
                {"property_key": "K4", "fb_status": "ok", "fb_permalink": "https://www.facebook.com/remaxfamily1/posts/pfbidK4", "created_at": iso(NOW - 3600)}]
    def video_recent(self, days):
        return [{"property_key": "K1", "fb_reel_status": "ok", "fb_reel_permalink": "https://www.facebook.com/reel/111", "created_at": iso(NOW - 600)}]
    def fb_posts_recent(self, days):
        return [dict(r, ts=iso(r["ts"])) for r in FBROWS]
A._sbdb = FakeDB()
SP.soc_office_rows = lambda G: [
    {"מספר מודעה": "L:K1", "סוכן 1": "נדב", "סוכן 2": "דנה", "כתובת": "נץ", "מספר בית": "5", "עיר / ישוב": "קרית אתא"},
    {"מספר מודעה": "K2", "סוכן 1": "רפי", "סוכן 2": "", "כתובת": "יוספטל <b>", "מספר בית": "12", "עיר / ישוב": "קרית ים"},
    {"מספר מודעה": "K3", "סוכן 1": "", "סוכן 2": "", "כתובת": "הגפן", "מספר בית": "1", "עיר / ישוב": "חיפה"},
    {"מספר מודעה": "K4", "סוכן 1": "נדב", "סוכן 2": "דנה", "כתובת": "הזית", "מספר בית": "3", "עיר / ישוב": "חיפה"}]

c = A.app.test_client()
store = A._fb_store()
URL1 = "https://www.facebook.com/remaxfamily1/posts/pfbidK1"

# --- הרשאה: בלי מפתח / מפתח שגוי → 403 ---
ck(c.post("/v2/api/fbbot/done", json={"fb_url": URL1, "groups": 3}).status_code == 403, "no env")
os.environ["FB_BOT_KEY"] = "k1"; H = {"X-Bot-Key": "k1"}
ck(c.post("/v2/api/fbbot/done", json={"fb_url": URL1, "groups": 3}, headers={"X-Bot-Key": "bad"}).status_code == 403, "bad key")
ck(c.post("/v2/api/fbbot/done", json={"fb_url": URL1, "groups": 3}).status_code == 403, "no hdr")
ck(not pushes, "no push on 403")
ck(c.post("/v2/api/fbbot/done", json={"groups": 3}, headers=H).status_code == 400, "no fb_url")

# --- פוסט לא מוכר → 200 ok:false unknown_post ---
r = c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/remaxfamily1/posts/nope", "account": "eli", "groups": 3}, headers=H)
ck(r.status_code == 200 and r.json == {"ok": False, "pushed": False, "reason": "unknown_post"}, r.json)

# --- סוכן מחובר לחשבון (דנה = eli) והוא אחד מסוכני הנכס → הפוש לדנה בלבד ---
store.mutate(lambda d: d.__setitem__("542222222", {"agent9": "542222222", "agent": "דנה", "account": "eli", "status": "connected"}))
r = c.post("/v2/api/fbbot/done", json={"fb_url": URL1 + "/?ref=x", "account": "Eli", "groups": 8,
                                       "marketplace_url": "https://www.facebook.com/marketplace/item/777/?ref=y"}, headers=H).json
ck(r == {"ok": True, "pushed": True, "agent": "דנה"}, r)
ck(len(pushes) == 1, pushes)
t, b, ids, path = pushes[-1]
ck(t == "הנכס פורסם בפייסבוק" and b == "נץ 5, קרית אתא: פורסם ב-8 קבוצות ובמרקטפלייס", (t, b))
ck(ids == ["542222222"] and path == "/v2/props?mine=1", (ids, path))
# אותו נכס, אותו חשבון, אותו יום → dup בלי פוש
r = c.post("/v2/api/fbbot/done", json={"fb_url": URL1, "account": "eli", "groups": 8}, headers=H).json
ck(r.get("ok") and r.get("dup") is True and r.get("pushed") is False and r.get("reason") == "dup", r)
ck(len(pushes) == 1, "no second push")
# הסבב השבועי (repost) — מפתח אחר → פוש עם "פורסם שוב"
r = c.post("/v2/api/fbbot/done", json={"fb_url": URL1, "account": "eli", "groups": 3, "repost": True}, headers=H).json
ck(r == {"ok": True, "pushed": True, "agent": "דנה"}, r)
ck(pushes[-1][1] == "נץ 5, קרית אתא: פורסם שוב ב-3 קבוצות" and pushes[-1][2] == ["542222222"], pushes[-1])

# --- [I1] הריל של אותו נכס (גם מחשבון אחר) באותו יום → dup, בלי פוש שני ---
k1 = len(pushes)
r = c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/reel/111", "account": "eyal", "groups": 2}, headers=H).json
ck(r.get("ok") and r.get("dup") is True and r.get("pushed") is False, r)
ck(len(pushes) == k1, "reel of same property → no second push")
# --- חשבון של מי שאינו מסוכני הנכס → הסוכן הראשון (נדב) ---
r = c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/remaxfamily1/posts/pfbidK4", "account": "eyal", "groups": 2}, headers=H).json
ck(r == {"ok": True, "pushed": True, "agent": "נדב"}, r)
ck(pushes[-1][2] == ["541111111"] and pushes[-1][1] == "הזית 3, חיפה: פורסם ב-2 קבוצות", pushes[-1])
# --- [I1] posts מחזיר property_key — לפוסט ולריל של אותו נכס אותו מפתח ---
pp = c.get("/v2/api/fbbot/posts?since=" + iso(NOW - 86400).replace("+", "%2B"), headers=H).json["posts"]
ck({x["property_key"] for x in pp if x["fb_url"] in (URL1, "https://www.facebook.com/reel/111")} <= {"K1"}, pp)
ck(any(x["kind"] == "reel" and x["property_key"] == "K1" for x in pp) and
   any(x["fb_url"].endswith("pfbidK2") and x["property_key"] == "K2" for x in pp), pp)

# --- groups=0 בלי מרקטפלייס → בלי פוש ---
k0 = len(pushes)
r = c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/remaxfamily1/posts/pfbidK2", "account": "eli", "groups": 0}, headers=H).json
ck(r.get("ok") and r.get("pushed") is False and r.get("reason") == "nothing_posted", r)
# נכס בלי סוכן
r = c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/remaxfamily1/posts/pfbidK3", "account": "eli", "groups": 4}, headers=H).json
ck(r.get("ok") and r.get("pushed") is False and r.get("reason") == "no_agent", r)
# סוכן בלי טלפון
PHONES.pop("רפי")
r = c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/remaxfamily1/posts/pfbidK2", "account": "eli", "groups": 4}, headers=H).json
ck(r.get("ok") and r.get("pushed") is False and r.get("reason") == "no_device" and r.get("agent") == "רפי", r)
PHONES["רפי"] = ["0543333333"]
# שעות שקט — מדווח, בלי פוש, ולא נחסם כ-dup לקריאה הבאה
quiet[0] = True
r = c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/remaxfamily1/posts/pfbidK2", "account": "eli", "groups": 4}, headers=H).json
ck(r.get("ok") and r.get("pushed") is False and r.get("reason") == "quiet_hours", r)
ck(len(pushes) == k0, "nothing pushed")
quiet[0] = False
r = c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/remaxfamily1/posts/pfbidK2", "account": "eli", "groups": 4}, headers=H).json
ck(r == {"ok": True, "pushed": True, "agent": "רפי"} and pushes[-1][2] == ["543333333"], r)
# כתובת עם תווים — בגוף הפוש כטקסט (פוש אינו HTML), הכתובת מהגיליון
ck(pushes[-1][1].startswith("יוספטל <b> 12, קרית ים:"), pushes[-1])
# פוש שנכשל → push_failed, לא נחסם
A.send_push = lambda *a, **k: False
r = c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/remaxfamily1/posts/pfbidK2", "account": "eli", "groups": 4, "repost": True}, headers=H).json
ck(r.get("pushed") is False and r.get("reason") == "push_failed", r)
A.send_push = lambda title, body, ids, path=None: (pushes.append((title, body, list(ids), path)), True)[1]
r = c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/remaxfamily1/posts/pfbidK2", "account": "eli", "groups": 4, "repost": True}, headers=H).json
ck(r.get("pushed") is True, r)
# קישור מרקטפלייס שאינו http — לא נשמר
c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/remaxfamily1/posts/pfbidK2", "account": "x", "groups": 1,
                                   "marketplace_url": "javascript:alert(1)"}, headers=H)
# ניקוי מצב ישן (מעל 14 יום)
st = json.load(open(os.path.join(TMP, "fb_done.json"), encoding="utf-8"))
ck(st["mp"] == {"K1": {"url": "https://www.facebook.com/marketplace/item/777", "ts": st["mp"]["K1"]["ts"]}}, st["mp"])
old_key = "x|old|0|2000-01-01"
A._fb_done_store().mutate(lambda d: d.setdefault("sent", {}).__setitem__(old_key, NOW - 20 * 86400))
c.post("/v2/api/fbbot/done", json={"fb_url": URL1, "account": "zz", "groups": 1}, headers=H)
ck(old_key not in json.load(open(os.path.join(TMP, "fb_done.json"), encoding="utf-8"))["sent"], "pruned")

# --- [M3] כשל קריאה בזמן הזיהוי → 503 temporary (לא unknown_post), בלי לתפוס את מפתח הכפילות ---
K4 = "https://www.facebook.com/remaxfamily1/posts/pfbidK4"
A._fb_url_cache.update(map=None, errs=[])   # [I1] מטמון קר — הזיהוי רץ עכשיו
BROKEN["social"] = True
k3 = len(pushes)
r = c.post("/v2/api/fbbot/done", json={"fb_url": K4, "account": "eli", "groups": 2, "repost": True}, headers=H)
ck(r.status_code == 503 and r.json == {"ok": False, "reason": "temporary"}, (r.status_code, r.json))
r = c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/remaxfamily1/posts/nope", "account": "eli", "groups": 2}, headers=H)
ck(r.status_code == 503 and r.json["reason"] == "temporary", r.json)
# הריל נמצא גם כשהפוסטים נפלו — זיהוי תקין, לא 503
r = c.post("/v2/api/fbbot/done", json={"fb_url": "https://www.facebook.com/reel/111", "account": "eli", "groups": 2}, headers=H)
ck(r.status_code == 200 and r.json.get("dup") is True, r.json)
BROKEN.clear()
_orig_rows = SP.soc_office_rows
def _rows_boom(G): raise RuntimeError("sheet down")
SP.soc_office_rows = _rows_boom
r = c.post("/v2/api/fbbot/done", json={"fb_url": K4, "account": "eli", "groups": 2, "repost": True}, headers=H)
ck(r.status_code == 503 and r.json["reason"] == "temporary", r.json)
SP.soc_office_rows = _orig_rows
ck(len(pushes) == k3, "no push on temporary")
r = c.post("/v2/api/fbbot/done", json={"fb_url": K4, "account": "eli", "groups": 2, "repost": True}, headers=H).json
ck(r.get("pushed") is True, r)   # המפתח לא נתפס בכשל — הניסיון החוזר עובר

# --- GET /v2/api/props/fbreach — קבוצות השבוע + מרקטפלייס, בהיקף של "שלי" ---
FBROWS[:] = [{"ts": NOW - 3600, "platform": "group", "status": "live", "listing_url": URL1, "account": "eli", "target": "g1"},
             {"ts": NOW - 3000, "platform": "group", "status": "pending", "listing_url": "https://www.facebook.com/reel/111", "account": "eli", "target": "g2"},
             {"ts": NOW - 2000, "platform": "group", "status": "live", "listing_url": "https://www.facebook.com/reel/111", "account": "nadav", "target": "g1",
              "group_name": "דירות בקריות", "post_url": "https://www.facebook.com/groups/g1/posts/5"},
             {"ts": NOW - 3600, "platform": "group", "status": "live", "listing_url": "https://www.facebook.com/remaxfamily1/posts/pfbidK2", "account": "eli", "target": "g7"}]
A._web_auth = lambda: None
ck(c.get("/v2/api/props/fbreach?keys=K1").status_code == 401, "auth")
A._web_auth = lambda: {"phone": "0542222222", "name": "דנה", "role": "agent"}
SP.soc_user_owns = lambda G, s, row: bool(row) and "דנה" in (row.get("סוכן 1"), row.get("סוכן 2"))
j = c.get("/v2/api/props/fbreach?keys=K1,K2,L:K3").json
ck(j["ok"] and set(j["items"]) == {"K1"}, j)       # K2 לא שלה — לא מוחזר
K1 = j["items"]["K1"]
ck(K1["groups"] == 2 and K1["mp"] == "https://www.facebook.com/marketplace/item/777", j["items"])   # שדות קיימים נשמרו
# [07/12] רשימת הקבוצות: קבוצה שונה פעם אחת, החדשה קודם, קישור לפוסט / לדף הקבוצה
ck([(g["target"], g["account_label"], g["name"], g["url"]) for g in K1["groups_list"]] ==
   [("g1", "נדב", "דירות בקריות", "https://www.facebook.com/groups/g1/posts/5"),
    ("g2", "אלי", "", "https://www.facebook.com/groups/g2")], K1["groups_list"])
ck(K1["groups_list"][0]["ts"] == int(NOW - 2000), K1["groups_list"][0])
A._web_auth = lambda: {"phone": "0500000000", "name": "אייל", "role": "admin", "drole": "developer"}
j = c.get("/v2/api/props/fbreach?keys=K1,K2,K3").json
ck(set(j["items"]) == {"K1", "K2"} and j["items"]["K2"]["groups"] == 1 and j["items"]["K2"]["mp"] == "", j)   # K3 — אין כלום
ck([g["target"] for g in j["items"]["K2"]["groups_list"]] == ["g7"], j["items"]["K2"])

# --- הלקוח: השורה בתוך "שיווק" (escaped, ירוק למרקטפלייס, בלי אימוג'י) — הפירוט ב-test_ui_groups.py ---
import effie_v2 as E
html = E.V2_PROPS_HTML
fns = "".join(re.search(r"function " + f + r"\(.*?\n\}\n", html, re.S).group(0) for f in ("esc", "fbrDate", "fbrList", "fbrRow"))
prog = fns + ("var FBR={open:{},items:{K1:{groups:2,mp:'https://www.facebook.com/marketplace/item/7\"x',groups_list:[]},K2:{groups:1,mp:''},"
              "K3:{groups:0,mp:''}}};console.log(JSON.stringify([fbrRow({id:'K1'},{}),fbrRow({id:'K2'},{}),"
              "fbrRow({id:'K3'},{}),fbrRow({id:'K9'},{}),fbrRow({id:'K1'},{shtaf:true})]));")
out = json.loads(subprocess.run(["node", "-e", prog], capture_output=True, text=True, check=True).stdout)
ck("קבוצות פייסבוק: 2 השבוע" in out[0] and 'href="https://www.facebook.com/marketplace/item/7&quot;x"' in out[0], out[0])
ck('target="_blank" rel="noopener"' in out[0] and "#157A43" in out[0] and "במרקטפלייס" in out[0], out[0])
ck("קבוצות פייסבוק: 1 השבוע" in out[1] and "מרקטפלייס" not in out[1], out[1])
ck(out[2] == "" and out[3] == "" and out[4] == "", out)
ck("fbrLoad(src)" in html and "/v2/api/props/fbreach?keys=" in html and "fbrRow(p, o)" in html, "wired")
scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
for i, sc in enumerate(scripts):
    p = os.path.join(TMP, "s%d.js" % i)
    open(p, "w", encoding="utf-8").write(sc)
    rr = subprocess.run(["node", "--check", p], capture_output=True, text=True)
    ck(rr.returncode == 0, rr.stderr[:500])
print("OK", n)

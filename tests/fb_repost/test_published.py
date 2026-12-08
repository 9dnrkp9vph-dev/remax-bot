# tests/fb_repost/test_published.py — [08/12 אייל] /v2/fbrepost: בכל שורה מה פורסם בפועל ב-30 הימים האחרונים —
# שמות הקבוצות (כמו "שיווק" בכרטיס הנכס: group_list) ומרקטפלייס בשלושה מצבים: קישור / "פורסם" בלי קישור / כלום.
# נבנה פעם אחת לבקשה (fb_posts_recent אחד, מטמון), אותו היקף, מקופל כברירת מחדל, הפירוט מרונדר רק בפתיחה.
import os, sys, re, json, subprocess, tempfile, time, datetime as dt, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbr_pub_")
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
import fb_posts as FP

NOW = time.time()
U = lambda k: "https://www.facebook.com/remaxfamily1/posts/pfbid" + k
# --- העזר הטהור: מרקטפלייס שנרשם (גם בלי קישור) ---
key = {U("K1"): "K1", U("K2"): "K2"}.get
R0 = [{"ts": NOW - 60, "platform": "marketplace", "status": "live", "listing_url": U("K2")},
      {"ts": NOW - 60, "platform": "marketplace", "status": "failed", "listing_url": U("K1")},
      {"ts": NOW - 40 * 86400, "platform": "marketplace", "status": "live", "listing_url": U("K1")},
      {"ts": NOW - 60, "platform": "group", "status": "live", "listing_url": U("K1"), "target": "g"}]
ck(FP.mp_seen(R0, key, NOW - 30 * 86400, NOW) == {"K2"}, FP.mp_seen(R0, key, NOW - 30 * 86400, NOW))
ck(FP.mp_seen([], key, 0, NOW) == set() and FP.mp_seen(None, key, 0, NOW) == set(), "empty")

import app as A
import social_publish as SP
SESS = {"v": {"phone": "0500000000", "name": "אייל", "role": "admin"}}
A._web_auth = lambda: (dict(SESS["v"]) if SESS["v"] else None)
A._fb_wake = lambda reason, account: None
A._log_activity = lambda *a, **k: None
A._agent_vphones9 = lambda: set()
A._team_for = lambda name: None
A._alias_key_map = lambda: {}
A.web_phone_name_map = lambda: {}
A._phones_for_name = lambda name: []
iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()
FB = {"rows": [], "calls": 0, "days": None, "fail": False}
class FakeDB:
    def enabled(self): return True
    def social_urls_recent(self, days):
        return [{"property_key": k, "fb_status": "ok", "fb_permalink": U(k), "created_at": iso(NOW)} for k in ("K1", "K2", "K3", "K4")]
    def video_urls_recent(self, days): return []
    def fb_posts_recent(self, days):
        FB["calls"] += 1
        FB["days"] = days
        if FB["fail"]:
            raise RuntimeError("down")
        return [dict(r) for r in FB["rows"]]
A._sbdb = FakeDB()
IMGS = "https://img.test/1,https://img.test/2"
SP.soc_office_rows = lambda G: [{"מספר מודעה": k, "סוכן 1": a, "תמונות": IMGS}
                                for k, a in (("K1", "נדב"), ("K2", "נדב"), ("K3", "רפי"), ("K4", "רפי"))]
SP.soc_real_images = lambda http, images: (list(images), 0)
c = A.app.test_client()
def L(sess=None):
    if sess: SESS["v"] = sess
    return c.get("/v2/api/fbrepost/list").json
P = lambda j: {i["property_key"]: i.get("pub") for i in j["items"]}

# כשל בקריאת fb_posts: הרשימה נטענת, בלי פרסומים, והשגיאה מדווחת (ולא נשמרת במטמון)
FB["fail"] = True
j = L()
ck(j["ok"] and "fb_posts" in j["errors"], j.get("errors"))
ck(all(p == {"groups": 0, "groups_list": [], "mp": "", "mp_seen": False} for p in P(j).values()), P(j))
FB["fail"] = False

FB["rows"] = [
    {"ts": NOW - 3600, "platform": "group", "status": "live", "listing_url": U("K1"), "account": "eli", "target": "111111111",
     "group_name": "קבוצת <b>חיפה</b>", "post_url": "https://www.facebook.com/groups/111111111/posts/9"},
    {"ts": NOW - 20 * 86400, "platform": "group", "status": "live", "listing_url": U("K1") + "/", "account": "nadav",
     "target": "222222222", "post_url": "javascript:alert(1)"},
    {"ts": NOW - 25 * 86400, "platform": "group", "status": "pending", "listing_url": U("K1"), "account": "eli", "target": "111111111"},
    {"ts": NOW - 2 * 86400, "platform": "group", "status": "failed", "listing_url": U("K1"), "account": "eli", "target": "333333333"},
    {"ts": NOW - 40 * 86400, "platform": "group", "status": "live", "listing_url": U("K1"), "account": "eli", "target": "444444444"},
    {"ts": NOW - 5 * 86400, "platform": "marketplace", "status": "live", "listing_url": U("K1"), "account": "eli",
     "post_url": "https://www.facebook.com/marketplace/item/77"},
    {"ts": NOW - 4 * 86400, "platform": "marketplace", "status": "live", "listing_url": U("K2"), "account": "eli"}]
A._fb_done_store().mutate(lambda d: d.setdefault("mp", {}).update(
    {"K4": {"url": "https://www.facebook.com/marketplace/item/88", "ts": NOW - 86400}}))
A._fb_posts_cache.update(t=0, rows=None)
FB["calls"] = 0
j = L()
ck("fb_posts" not in j["errors"] and j.get("pub_days") == 30, (j.get("errors"), j.get("pub_days")))
ck(FB["calls"] == 1 and FB["days"] == 30, ("one fb_posts read per list", FB))
p = P(j)
k1 = p["K1"]
ck(k1["groups"] == 2 and [g["target"] for g in k1["groups_list"]] == ["111111111", "222222222"], k1)   # שונות, החדשה קודם, 30 יום
g1, g2 = k1["groups_list"]
ck(g1["name"] == "קבוצת <b>חיפה</b>" and g1["url"].endswith("/posts/9") and g1["kind"] == "post" and g1["account_label"] == "אלי", g1)
ck(g2["name"] == "" and g2["kind"] == "group" and g2["url"] == "https://www.facebook.com/groups/222222222" and g2["account_label"] == "נדב", g2)
ck(k1["mp"] == "https://www.facebook.com/marketplace/item/77" and k1["mp_seen"] is True, k1)
ck(p["K2"] == {"groups": 0, "groups_list": [], "mp": "", "mp_seen": True}, p["K2"])          # מרקטפלייס בלי קישור
ck(p["K3"] == {"groups": 0, "groups_list": [], "mp": "", "mp_seen": False}, p["K3"])         # כלום
ck(p["K4"]["mp"] == "https://www.facebook.com/marketplace/item/88" and p["K4"]["mp_seen"] is True, p["K4"])   # מ-done
L()
ck(FB["calls"] == 1, ("cached", FB["calls"]))
# היקף: סוכן רואה רק את הנכסים שלו (ואת הפרסומים שלהם בלבד)
j = L({"phone": "0541111111", "name": "נדב", "role": "agent"})
ck(sorted(P(j)) == ["K1", "K2"] and P(j)["K1"]["groups"] == 2, P(j))
j = L({"phone": "0543333333", "name": "רפי", "role": "agent"})
ck(sorted(P(j)) == ["K3", "K4"] and "111111111" not in json.dumps(j), P(j))

# --- הדף: שורה מקופלת, פירוט רק בפתיחה, בריחה, http(s) בלבד, שלושת מצבי המרקטפלייס ---
import effie_v2 as E
page = E.V2_FBREPOST_HTML
m = re.search(r"/\* \[FBR\] \*/(.*?)/\* \[/FBR\] \*/", page, re.S)
ck(m, "FBR markers")
ck("data-act" in page and "a === 'pub'" in page, "delegated toggle")
IT = lambda k, pub: {"property_key": k, "street": "רחוב", "number": "1", "city": "חיפה", "agent": "נדב", "agents": ["נדב"],
                     "status": "a", "fb_url": U(k), "last_round_at": "", "last_round_groups": 0, "recent": False,
                     "blocked_reason": "", "suggested_account": "", "gone": False, "request": None, "can_now": True,
                     "can_queue": True, "link_props": None, "pub": pub}
GL = [{"name": "קבוצת <b>חיפה</b>", "target": "111111111", "ts": 1796716800, "account": "eli", "account_label": "אלי <i>",
       "url": "https://www.facebook.com/groups/111111111/posts/9", "kind": "post"},
      {"name": "", "target": "222222222", "ts": 1796716800, "account": "nadav", "account_label": "נדב",
       "url": "https://www.facebook.com/groups/222222222", "kind": "group"},
      {"name": "\"x\" onmouseover=y", "target": "3", "ts": 1796716800, "account": "", "account_label": "",
       "url": "javascript:alert(1)", "kind": "post"}]
ITEMS = [IT("A1", {"groups": 3, "groups_list": GL, "mp": "https://www.facebook.com/marketplace/item/77", "mp_seen": True}),
         IT("A2", {"groups": 0, "groups_list": [], "mp": "", "mp_seen": True}),
         IT("A3", {"groups": 0, "groups_list": [], "mp": "", "mp_seen": False}),
         IT("A4", {"groups": 1, "groups_list": GL[1:2], "mp": "javascript:alert(2)", "mp_seen": True}),
         IT("A5", None)]
prog = m.group(1) + r"""
var items = %s, out = {};
var J = {ok:true, can_now:true, accounts:[], items:items, today:'2026-12-08', max_date:'2027-02-06', pub_days:30};
out.list = fbrListHtml(J, '', 'all', '');
out.line = items.map(function(it){ return fbrPubLine(it, J, false); });
out.lineOpen = fbrPubLine(items[0], J, true);
out.det = items.map(function(it){ return fbrPubHtml(it); });
console.log(JSON.stringify(out));
""" % json.dumps(ITEMS, ensure_ascii=False)
r = subprocess.run(["node", "-e", prog], capture_output=True, text=True)
ck(r.returncode == 0, r.stderr[:800])
o = json.loads(r.stdout)
ln, dt_ = o["line"], o["det"]
# מקופל כברירת מחדל: רק שורת הסיכום, בלי שמות הקבוצות ובלי הקישורים
ck("קבוצות: 3 · מרקטפלייס ✓" in ln[0] and "ב-30 הימים האחרונים" in ln[0] and "›" in ln[0], ln[0])
ck('data-act="pub" data-k="A1"' in ln[0] and 'aria-expanded="false"' in ln[0] and "min-height:44px" in ln[0], ln[0])
ck("חיפה" not in o["list"].replace("<div class=\"sb\">חיפה · נדב</div>", "") and "marketplace/item" not in o["list"], "collapsed")
ck('aria-expanded="true"' in o["lineOpen"], o["lineOpen"])
ck("קבוצות: 0 · מרקטפלייס ✓" in ln[1] and "קבוצות: 1 · מרקטפלייס ✓" in ln[3], (ln[1], ln[3]))
ck(ln[2] == "" and ln[4] == "", "nothing published → no line")
d1 = dt_[0]
ck("קבוצת &lt;b&gt;חיפה&lt;/b&gt;" in d1 and "<b>חיפה" not in d1 and "אלי &lt;i&gt;" in d1, d1)
ck("קבוצה 222222" in d1 and "08/12 · נדב" in d1, d1)   # שם חלופי (6 ספרות אחרונות) + תאריך
ck('href="https://www.facebook.com/groups/111111111/posts/9" target="_blank" rel="noopener"' in d1 and ">לפוסט<" in d1, d1)
ck('href="https://www.facebook.com/groups/222222222" target="_blank" rel="noopener"' in d1 and ">לקבוצה<" in d1, d1)
ck("javascript:" not in d1 and "&quot;x&quot; onmouseover=y" in d1, d1)
# מרקטפלייס: קישור ירוק / "פורסם במרקטפלייס" בלי קישור / כלום
ck('href="https://www.facebook.com/marketplace/item/77" target="_blank" rel="noopener"' in d1 and "#157A43" in d1 and ">במרקטפלייס<" in d1, d1)
ck("פורסם במרקטפלייס" in dt_[1] and "<a" not in dt_[1], dt_[1])
ck("מרקטפלייס" not in dt_[2] and dt_[4] == "", (dt_[2], dt_[4]))
ck("javascript:" not in dt_[3] and "פורסם במרקטפלייס" in dt_[3], dt_[3])   # קישור לא תקין → כמו בלי קישור
print("OK", n)

# tests/fb_repost/test_all_props.py — [08/12 אייל] מסך "פרסום חוזר בקבוצות" מציג את *כל* הנכסים הפעילים בהיקף
# (לא רק את רשימת הבוט): סטטוס a (פורסם בקבוצות) / b (יש פוסט בדף, לא פורסם בקבוצות) / c (אין פוסט בדף),
# "לא לפני" (not_before), תור מותר לנכס חסום, ו-approved לבוט מסנן לפי תאריך, חסימה ונכס פעיל עם פוסט.
import os, sys, tempfile, time, datetime as dt, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbrepost_all_")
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
import fb_repost as R

NOW = time.time()
TODAY = R.il_date(NOW)
def day(k):
    return (dt.date.fromisoformat(TODAY) + dt.timedelta(days=k)).isoformat()
iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()

SESS = {"v": None}
A._web_auth = lambda: (dict(SESS["v"]) if SESS["v"] else None)
woke = []
A._fb_wake = lambda reason, account: woke.append((reason, account))
A._quiet_hours = lambda: False
A._log_activity = lambda *a, **k: None
A._agent_vphones9 = lambda: set()
A._team_for = lambda name: None
A._alias_key_map = lambda: {}
A._alias_name_map = lambda: {}
A.web_phone_name_map = lambda: {}
A._phones_for_name = lambda name: []
A._removed_listing_ids = lambda: {"K8"}

U = lambda k: "https://www.facebook.com/remaxfamily1/posts/pfbid" + k
BROKEN = {}
class FakeDB:
    def enabled(self): return True
    def social_recent(self, days):
        if BROKEN.get("social"): raise RuntimeError("timeout")
        return [{"property_key": k, "fb_status": "ok", "fb_permalink": U(k), "created_at": iso(NOW - 86400 * 40)}
                for k in ("K1", "K3", "K5", "K6", "K8")] + \
               [{"property_key": "K4", "fb_status": "failed", "fb_permalink": U("K4bad"), "created_at": iso(NOW)}]
    def video_recent(self, days):
        return [{"property_key": "L:K7", "fb_reel_status": "ok", "fb_reel_permalink": "https://www.facebook.com/reel/77",
                 "created_at": iso(NOW)}]
A._sbdb = FakeDB()
ROWS = [
    {"מספר מודעה": "K1", "סוכן 1": "נדב", "כתובת": "נץ", "מספר בית": "5", "עיר / ישוב": "קרית אתא"},
    {"מספר מודעה": "K2", "סוכן 1": "דנה", "סוכן 2": "נדב", "כתובת": "הזית", "מספר בית": "3", "עיר / ישוב": "חיפה"},
    {"מספר מודעה": "K3", "סוכן 1": "רפי", "כתובת": "הגפן", "מספר בית": "1", "עיר / ישוב": "חיפה"},
    {"מספר מודעה": "K4", "סוכן 1": "רפי", "כתובת": "<b>האלה</b>", "מספר בית": "2", "עיר / ישוב": "קרית ים"},
    {"מספר מודעה": "K5", "סוכן 1": "נדב", "כתובת": "ירד", "מספר בית": "9", "עיר / ישוב": "חיפה", "ירד מפרסום": "ירד"},
    {"מספר מודעה": "K6", "סוכן 1": "גל", "כתובת": "התמר", "מספר בית": "4", "עיר / ישוב": "טירת כרמל"},
    {"מספר מודעה": "K7", "סוכן 1": "נדב", "כתובת": "השקד", "מספר בית": "7", "עיר / ישוב": "חיפה"},
    {"מספר מודעה": "K8", "סוכן 1": "נדב", "כתובת": "הוסר", "מספר בית": "8", "עיר / ישוב": "חיפה"}]
OFF = {"fail": False}
def _rows(G):
    if OFF["fail"]: raise RuntimeError("sheet down")
    return [dict(r) for r in ROWS]
SP.soc_office_rows = _rows

# [08/12 אייל] לקבוצות רק עם 2+ תמונות אמיתיות — כאן לכל שורה שתי תמונות "אמיתיות" (הכלל נבדק ב-test_images_rule)
_IMGS2 = "https://img.test/1,https://img.test/2"
_rows_noimg = SP.soc_office_rows
SP.soc_office_rows = lambda G: [r if "תמונות" in r else dict(r, **{"תמונות": _IMGS2}) for r in _rows_noimg(G)]
SP.soc_real_images = lambda http, images: (list(images), 0)

AGENT = {"phone": "0541111111", "name": "נדב", "role": "agent"}
COORD = {"phone": "0545555555", "name": "מיכל", "role": "coordinator", "agents": [], "agent_names": ["רפי", "גל"]}
ADMIN = {"phone": "0500000000", "name": "אייל", "role": "admin"}

c = A.app.test_client()
BOT = {"X-Bot-Key": "k1"}
A._fb_store().mutate(lambda d: d.update({
    "541111111": {"agent9": "541111111", "agent": "נדב", "account": "a541111111", "status": "connected"},
    "542222222": {"agent9": "542222222", "agent": "דנה", "account": "eli", "status": "connected"}}))
RECENT = iso(NOW - 2 * 86400)
ITEMS = [{"property_key": "K1", "fb_url": U("K1"), "suggested_account": "eli", "street": "נץ 5", "city": "קרית אתא",
          "agent": "נדב", "last_round_at": "2026-10-01T10:00:00Z", "last_round_groups": 7},
         {"property_key": "K2", "fb_url": U("K2"), "suggested_account": "eli", "street": "הזית 3", "city": "חיפה",
          "agent": "דנה", "last_round_at": RECENT, "last_round_groups": 3, "blocked_reason": "פורסם השבוע"},
         {"property_key": "K9", "fb_url": U("K9"), "suggested_account": "eli", "street": "הדקל 9", "city": "עכו",
          "agent": "גל", "last_round_at": "2026-11-01T10:00:00Z", "last_round_groups": 2}]
ck(c.post("/v2/api/fbbot/queue", json={"items": ITEMS}, headers=BOT).json["count"] == 3)

def L(sess):
    SESS["v"] = sess
    A._fb_url_cache.update(map=None, errs=[])
    return c.get("/v2/api/fbrepost/list").json
def REQ(sess, pk, acc, mode, nb=None):
    SESS["v"] = sess
    b = {"property_key": pk, "account": acc, "mode": mode}
    if nb is not None:
        b["not_before"] = nb
    return c.post("/v2/api/fbrepost/request", json=b)
def AP(q=""):
    A._fb_url_cache.update(map=None, errs=[])
    return {a["property_key"]: a for a in c.get("/v2/api/fbbot/approved" + q, headers=BOT).json["approved"]}
by = lambda j: {i["property_key"]: i for i in j["items"]}

# --- היקף: כל הנכסים הפעילים, גם כאלה שהבוט לא פרסם ---
j = L(AGENT)
m = by(j)
ck(set(m) == {"K1", "K2", "K7"}, sorted(m))                      # K5 ירד מפרסום, K8 ביקש הסרה
ck(m["K1"]["status"] == "a" and m["K2"]["status"] == "a" and m["K7"]["status"] == "b", m)
ck(m["K7"]["fb_url"] == "https://www.facebook.com/reel/77", m["K7"])   # מריל בדף (מפתח עם L:)
ck(m["K1"]["street"] == "נץ" and m["K1"]["number"] == "5" and m["K1"]["city"] == "קרית אתא", m["K1"])
ck(all(i["can_now"] is False for i in j["items"]) and j["can_now"] is False, "agent: no now")
ck(m["K1"]["can_queue"] and m["K7"]["can_queue"] and m["K2"]["can_queue"], "agent queue (blocked too)")
j = L(COORD)
m = by(j)
ck(set(m) == {"K3", "K4", "K6"}, sorted(m))                      # [C1] K9 — ברשימת הבוט אבל לא בגיליון → לא פעיל, מוסתר
ck(m["K3"]["status"] == "b" and m["K3"]["fb_url"] == U("K3") and m["K4"]["status"] == "c", m)
ck(m["K4"]["fb_url"] == "" and m["K4"]["can_now"] is False and m["K4"]["can_queue"] is False, m["K4"])   # פוסט שנכשל לא נחשב
ck(m["K4"]["link_props"] == {"m": "mine", "q": "<b>האלה</b> 2"}, m["K4"]["link_props"])
ck(m["K3"]["link_props"] is None and m["K3"]["can_now"] and m["K3"]["can_queue"], m["K3"])
ck(sorted(j["agents"]) == ["גל", "רפי"], j["agents"])
j = L(ADMIN)
m = by(j)
ck(set(m) == {"K1", "K2", "K3", "K4", "K6", "K7"}, sorted(m))
ck(m["K2"]["can_now"] is False and m["K2"]["can_queue"] is True, "blocked: queue only")
ck(m["K2"]["recent"] is True and m["K1"]["recent"] is False and m["K3"]["recent"] is False, "recent = published this week")
ck(m["K4"]["link_props"]["m"] == "office", m["K4"]["link_props"])
ck(m["K2"]["agents"] == ["דנה", "נדב"], m["K2"])
# מיון: לא פורסם (b, ואז c) ← פורסם, מהסבב הישן לחדש
ks = [i["property_key"] for i in j["items"]]
ck(ks[:3] == ["K3", "K6", "K7"] and ks[3] == "K4" and ks[4:] == ["K1", "K2"], ks)

# --- בקשה: אין פוסט בדף → no_page_post; ירד מפרסום → not_found; לא שלו → 403 ---
r = REQ(COORD, "K4", "eli", "queue")
ck(r.status_code == 400 and r.json["reason"] == "no_page_post", r.json)
r = REQ(ADMIN, "K5", "eli", "queue")
ck(r.status_code == 404 and r.json["reason"] == "not_found", r.json)
r = REQ(AGENT, "K3", "eli", "queue")
ck(r.status_code == 403 and r.json["reason"] == "forbidden", r.json)
r = REQ(ADMIN, "K9", "eli", "queue")   # [C1] ברשימת הבוט, לא בגיליון
ck(r.status_code == 404 and r.json["reason"] == "not_found", r.json)
# --- חלון "לא לפני": היום עד +60 ---
for bad in (day(-1), day(61), "junk", "08/12/2026"):
    r = REQ(COORD, "K3", "eli", "queue", bad)
    ck(r.status_code == 400 and r.json["reason"] == "bad_date", (bad, r.json))
r = REQ(COORD, "K3", "eli", "queue", day(5))
ck(r.status_code == 200 and r.json["request"]["not_before"] == day(5), r.json)
ck(not woke, "no wake on queue")
it = by(L(COORD))["K3"]
ck(it["request"]["held"] == "future" and it["request"]["not_before"] == day(5), it)
ck(it["request"]["expires"] == day(18), it["request"])   # [I3] 14 יום מ-not_before (עד יום 18 כולל)
ck(by(L(COORD))["K3"] is not None and [i["property_key"] for i in L(COORD)["items"]][0] == "K3", "open request first")
ck("K3" not in AP(), "future hidden from bot")
a = AP("?date=" + day(5))
ck("K3" in a and a["K3"]["first_time"] is True and a["K3"]["not_before"] == day(5) and a["K3"]["fb_url"] == U("K3"), a)
ck("K3" not in AP("?date=" + day(4)), "date param = today")
ck("K3" not in AP("?date=junk"), "bad date → real today")
# "עכשיו" — not_before תמיד היום (גם אם נשלח תאריך אחר)
r = REQ(COORD, "K6", "a541111111", "now", day(9))
ck(r.status_code == 200 and r.json["request"]["not_before"] == TODAY and r.json["request"]["mode"] == "now", r.json)
ck(woke == [("repost", "a541111111")], woke)
a = AP()
ck(set(a) == {"K6"} and a["K6"]["first_time"] is True and a["K6"]["mode"] == "now", a)
ck(set(a["K6"]) == {"property_key", "fb_url", "account", "mode", "approved_by", "approved_at", "not_before", "first_time"},
   sorted(a["K6"]))

# --- חסום: "עכשיו" נדחה, "לתור" מותר ונשאר בהמתנה עד שהחסימה מסתיימת ---
r = REQ(ADMIN, "K2", "eli", "now")
ck(r.status_code == 400 and r.json["reason"] == "blocked", r.json)
r = REQ(ADMIN, "K2", "eli", "queue")
ck(r.status_code == 200, r.json)
ck(by(L(ADMIN))["K2"]["request"]["held"] == "blocked", "held blocked")
ck("K2" not in AP(), "blocked hidden from bot")
c.post("/v2/api/fbbot/queue", json={"items": [ITEMS[0], dict(ITEMS[1], blocked_reason=""), ITEMS[2]]}, headers=BOT)
a = AP()
ck("K2" in a and a["K2"]["first_time"] is False, a)
# סוכן: תור לנכס של הבוט שלו (K1) + לנכס עם פוסט בדף שלא פורסם (K7)
r = REQ(AGENT, "K7", "a541111111", "queue")
ck(r.status_code == 200, r.json)
ck(AP()["K7"]["fb_url"] == "https://www.facebook.com/reel/77" and AP()["K7"]["first_time"] is True, AP())

# --- נכס שירד מפרסום אחרי הבקשה: נשאר במסך ("כבר לא ברשימה"), לא נשלח לבוט, אפשר לבטל ---
ROWS[6]["ירד מפרסום"] = "ירד"
m = by(L(AGENT))
ck(m["K7"]["gone"] is True and m["K7"]["request"]["held"] == "gone" and m["K7"]["can_queue"] is False, m["K7"])
ck("K7" not in AP(), "gone not sent")
SESS["v"] = AGENT
ck(c.post("/v2/api/fbrepost/cancel", json={"property_key": "K7"}).status_code == 200, "cancel gone")
ROWS[6].pop("ירד מפרסום")

# --- גיליון הנכסים לא נקרא: הבוט לא מקבל נכסים שלא פורסמו (לא ידוע אם פעילים); רשימת הבוט ממשיכה ---
OFF["fail"] = True
SESS["v"] = None
A._fb_url_cache.update(map=None, errs=[])
j = c.get("/v2/api/fbbot/approved", headers=BOT).json
ck(j == {"ok": True, "approved": [], "note": "office_unavailable"}, j)   # [C1] לא מסתכנים בנכס שנמכר
j = L(ADMIN)
ck("office_rows" in j["errors"] and j["items"] and all(not i["can_queue"] and not i["can_now"] for i in j["items"]), j)
r = REQ(ADMIN, "K1", "eli", "queue")
ck(r.status_code == 503 and r.json["reason"] == "temporary", r.json)
OFF["fail"] = False
# --- מקור הפוסטים בדף נפל: המסך מסמן, ובקשה לנכס שלא בתור → 503 temporary ---
BROKEN["social"] = True
j = L(ADMIN)
ck(j["errors"] and by(j)["K1"]["status"] == "a", j.get("errors"))
r = REQ(ADMIN, "K3", "eli", "queue")
ck(r.status_code == 503 and r.json["reason"] == "temporary", r.json)
BROKEN.clear()

# --- [C1] נכס ברשימת הבוט עם בקשה פתוחה שנמכר / ירד מפרסום: לא לבוט, לא לבקשה חדשה, במסך "לא פעיל" + ביטול ---
r = REQ(ADMIN, "K1", "eli", "queue", day(3))
ck(r.status_code == 200, r.json)
ck("K1" in AP("?date=" + day(3)), "active → sent")
ROWS[0]["ירד מפרסום"] = "ירד"
ck("K1" not in AP("?date=" + day(3)), "sold, still in bot queue → not sent")
it = by(L(ADMIN))["K1"]
ck(it["gone"] is True and it["request"]["held"] == "gone" and not it["can_queue"] and not it["can_now"], it)
r = REQ(ADMIN, "K1", "eli", "now")
ck(r.status_code == 404 and r.json["reason"] == "not_found", r.json)
del ROWS[0]   # אחרי 3 ימים השורה יוצאת מהמקור — עדיין לא פעיל
ck("K1" not in AP("?date=" + day(3)), "gone from office rows → not sent")
it = by(L(ADMIN))["K1"]
ck(it["gone"] is True and it["status"] == "a" and it["request"]["held"] == "gone", it)
ck(REQ(ADMIN, "K1", "eli", "queue").status_code == 404, "not requestable")
SESS["v"] = ADMIN
ck(c.post("/v2/api/fbrepost/cancel", json={"property_key": "K1"}).status_code == 200, "cancel")
ck("K1" not in by(L(ADMIN)), "no request → hidden")
print("OK", n)

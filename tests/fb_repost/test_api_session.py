# tests/fb_repost/test_api_session.py — [08/12] מסך "פרסום חוזר בקבוצות": /v2/api/fbrepost/list|request|cancel
# מנהל — כל המשרד, מתאמת — הסוכנים שלה, סוכן — רק שלו ובלי "לפרסם עכשיו". חשבון — רק מחובר ופעיל.
import os, sys, tempfile, time, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbrepost_sess_")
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

SESS = {"v": None}
A._web_auth = lambda: (dict(SESS["v"]) if SESS["v"] else None)
woke, acts = [], []
A._fb_wake = lambda reason, account: woke.append((reason, account))
A._quiet_hours = lambda: False
A._log_activity = lambda *a, **k: acts.append(a)
A._agent_vphones9 = lambda: set()
A._team_for = lambda name: None
A._alias_key_map = lambda: {}
A.web_phone_name_map = lambda: {}
A._phones_for_name = lambda name: []
SP.soc_office_rows = lambda G: [
    {"מספר מודעה": "K1", "סוכן 1": "נדב", "סוכן 2": ""},
    {"מספר מודעה": "K2", "סוכן 1": "דנה", "סוכן 2": "נדב"},
    {"מספר מודעה": "K3", "סוכן 1": "רפי", "סוכן 2": ""},
    {"מספר מודעה": "K4", "סוכן 1": "גל", "סוכן 2": ""}]   # [ביקורת C1] נכס שלא בגיליון = לא פעיל (נבדק ב-test_all_props)

# [08/12 אייל] לקבוצות רק עם 2+ תמונות אמיתיות — כאן לכל שורה שתי תמונות "אמיתיות" (הכלל נבדק ב-test_images_rule)
_IMGS2 = "https://img.test/1,https://img.test/2"
_rows_noimg = SP.soc_office_rows
SP.soc_office_rows = lambda G: [r if "תמונות" in r else dict(r, **{"תמונות": _IMGS2}) for r in _rows_noimg(G)]
SP.soc_real_images = lambda http, images: (list(images), 0)

AGENT = {"phone": "0541111111", "name": "נדב", "role": "agent"}
DANA = {"phone": "0542222222", "name": "דנה", "role": "agent"}
COORD = {"phone": "0545555555", "name": "מיכל", "role": "coordinator", "agents": [], "agent_names": ["רפי", "גל"]}
ADMIN = {"phone": "0500000000", "name": "אייל", "role": "admin"}
DEV = {"phone": "0509999999", "name": "מפתח", "role": "agent", "drole": "developer"}

c = A.app.test_client()
BOT = {"X-Bot-Key": "k1"}
fbs = A._fb_store()
fbs.mutate(lambda d: d.update({
    "541111111": {"agent9": "541111111", "agent": "נדב", "account": "a541111111", "status": "connected"},
    "542222222": {"agent9": "542222222", "agent": "דנה", "account": "eli", "status": "connected", "profile_name": "Dana <b>"},
    "543333333": {"agent9": "543333333", "agent": "רפי", "account": "rafi", "status": "paused"},
    "544444444": {"agent9": "544444444", "agent": "גל", "account": "gal", "status": "connected", "active": False},
    "k:yarin": {"account": "yarin", "status": "connected", "profile_name": "Yarin P"}}))
ITEMS = [{"property_key": "K1", "fb_url": "https://www.facebook.com/p/1", "suggested_account": "eli",
          "street": "נץ 5", "city": "קרית אתא", "agent": "נדב", "last_round_at": "2026-12-01T10:00:00Z", "last_round_groups": 7},
         {"property_key": "K2", "fb_url": "https://www.facebook.com/p/2", "suggested_account": "eli", "street": "הזית 3",
          "city": "חיפה", "agent": "דנה"},
         {"property_key": "K3", "fb_url": "https://www.facebook.com/p/3", "suggested_account": "rafi", "street": "הגפן 1",
          "city": "חיפה", "agent": "רפי", "blocked_reason": "החשבון מושהה"},
         {"property_key": "K4", "fb_url": "https://www.facebook.com/p/4", "suggested_account": "yarin", "street": "<img src=x>",
          "city": "קרית ים", "agent": "גל"}]
ck(c.post("/v2/api/fbbot/queue", json={"items": ITEMS}, headers=BOT).json["count"] == 4)

def L(sess):
    SESS["v"] = sess
    return c.get("/v2/api/fbrepost/list").json
def REQ(sess, pk, acc, mode):
    SESS["v"] = sess
    return c.post("/v2/api/fbrepost/request", json={"property_key": pk, "account": acc, "mode": mode})
def CAN(sess, pk):
    SESS["v"] = sess
    return c.post("/v2/api/fbrepost/cancel", json={"property_key": pk})
keys = lambda j: sorted(i["property_key"] for i in j["items"])   # [08/12] סדר: בקשות → לא פורסם → סבב ישן קודם
I = lambda j, k: next(i for i in j["items"] if i["property_key"] == k)

# --- 401 בלי כניסה ---
SESS["v"] = None
ck(c.get("/v2/api/fbrepost/list").status_code == 401)
ck(c.post("/v2/api/fbrepost/request", json={}).status_code == 401)
ck(c.post("/v2/api/fbrepost/cancel", json={}).status_code == 401)

# --- היקף ---
j = L(AGENT)
ck(j["ok"] and keys(j) == ["K1", "K2"] and j["can_now"] is False, j)   # K2 — סוכן 2 בגיליון
ck(keys(L(DANA)) == ["K2"] and L(DANA)["can_now"] is False)
j = L(COORD)
ck(keys(j) == ["K3", "K4"] and j["can_now"] is True, j)
ck(keys(L(ADMIN)) == ["K1", "K2", "K3", "K4"] and L(ADMIN)["can_now"] is True)
ck(keys(L(DEV)) == ["K1", "K2", "K3", "K4"] and L(DEV)["can_now"] is True)
acc = L(ADMIN)["accounts"]
ck([a["account"] for a in acc] == ["a541111111", "eli", "yarin"], acc)   # בלי מושהה ובלי כבוי
ck({a["account"]: a["label"] for a in acc} == {"a541111111": "נדב", "eli": "דנה", "yarin": "Yarin P"}, acc)
it = I(L(ADMIN), "K1")
ck(it["street"] == "נץ 5" and it["last_round_groups"] == 7 and it["request"] is None, it)
ck(L(ADMIN)["queue_ts"] and L(ADMIN)["stale"] is False, "fresh queue")

# --- סוכן: בלי "עכשיו", תור לנכס שלו, לא לנכס של אחר ---
r = REQ(AGENT, "K1", "a541111111", "now")
ck(r.status_code == 403 and r.json["reason"] == "forbidden", r.json)
r = REQ(AGENT, "K3", "a541111111", "queue")
ck(r.status_code == 403 and r.json["reason"] == "forbidden", r.json)
r = REQ(AGENT, "K9", "a541111111", "queue")
ck(r.status_code == 404 and r.json["reason"] == "not_found", r.json)
for bad in ("rafi", "gal", "GAL", "nobody", ""):
    r = REQ(AGENT, "K1", bad, "queue")
    ck(r.status_code == 400 and r.json["reason"] == "bad_account", (bad, r.json))
r = REQ(AGENT, "K1", "x", "later")
ck(r.status_code == 400 and r.json["reason"] == "bad_request", r.json)
# [ביקורת] סוכן בוחר רק את החשבון המוצע לנכס או חשבון שמשויך אליו
ck(L(AGENT)["own_accounts"] == ["a541111111"] and L(DANA)["own_accounts"] == ["eli"], L(AGENT))
r = REQ(AGENT, "K1", "yarin", "queue")
ck(r.status_code == 400 and r.json["reason"] == "bad_account", ("agent other account", r.json))
r = REQ(DANA, "K2", "a541111111", "queue")
ck(r.status_code == 400 and r.json["reason"] == "bad_account", ("dana other agent's account", r.json))
r = REQ(AGENT, "K1", "ELI", "queue")
ck(r.status_code == 200 and r.json["ok"] and r.json["request"]["account"] == "eli" and r.json["request"]["mode"] == "queue", r.json)
ck(not woke, "no wake on queue")
ck(any(a[3].startswith("פרסום חוזר") for a in acts), acts)
# סוכן לא מחליף בקשה קיימת
r = REQ(AGENT, "K1", "a541111111", "queue")
ck(r.status_code == 409 and r.json["reason"] == "exists", r.json)
it = I(L(AGENT), "K1")
ck(it["request"]["held"] == "", it)
ck(it["request"]["mode"] == "queue" and it["request"]["account_label"] == "דנה" and it["request"]["approved_by"] == "נדב"
   and it["request"]["mine"] is True, it)
ck("approved_by_phone" not in it["request"], "phone not exposed")

# --- חסום: אין "עכשיו", גם למנהל ([08/12] "לתור" מותר — נבדק ב-test_all_props) ---
r = REQ(ADMIN, "K3", "eli", "now")
ck(r.status_code == 400 and r.json["reason"] == "blocked", r.json)

# --- מנהל: עכשיו + מחליף בקשה קיימת + מעיר את הבוט ---
r = REQ(ADMIN, "K1", "a541111111", "now")
ck(r.status_code == 200 and r.json["request"]["mode"] == "now", r.json)
ck(woke == [("repost", "a541111111")], woke)
ap = c.get("/v2/api/fbbot/approved", headers=BOT).json["approved"]
ck(len(ap) == 1 and ap[0]["account"] == "a541111111" and ap[0]["mode"] == "now" and ap[0]["approved_by"] == "אייל", ap)
ck(I(L(AGENT), "K1")["request"]["mine"] is False, "not mine after admin replaced")

# --- מתאמת: עכשיו לנכס של הסוכן שלה, לא לנכס של אחר ---
r = REQ(COORD, "K4", "a541111111", "queue")
ck(r.status_code == 200, ("coordinator any account", r.json))
r = REQ(COORD, "K4", "yarin", "now")
ck(r.status_code == 200, r.json)
ck(woke[-1] == ("repost", "yarin"), woke)
r = REQ(COORD, "K1", "eli", "queue")
ck(r.status_code == 403, r.json)

# --- ביטול ---
r = CAN(AGENT, "K4")
ck(r.status_code == 403 and r.json["reason"] == "forbidden", r.json)
r = CAN(DANA, "K1")
ck(r.status_code == 403, "dana cannot cancel K1")
r = CAN(AGENT, "K2")
ck(r.status_code == 404 and r.json["reason"] == "not_found", r.json)
r = CAN(AGENT, "K1")
ck(r.status_code == 200 and r.json["ok"], r.json)
ck(I(L(ADMIN), "K1")["request"] is None, "cancelled")
# ביטול מותר גם כשהפריט נחסם אחרי הבקשה
ITEMS[3]["blocked_reason"] = "פורסם השבוע"
c.post("/v2/api/fbbot/queue", json={"items": ITEMS}, headers=BOT)
ck(I(L(COORD), "K4")["request"]["mode"] == "now", "request still shown on blocked")
ck(I(L(COORD), "K4")["request"]["held"] == "blocked", "held blocked")
r = CAN(COORD, "K4")
ck(r.status_code == 200 and r.json["ok"], r.json)
# בקשה פתוחה לנכס שיצא מהרשימה וירד מפרסום — עדיין מוצגת וניתנת לביטול
ITEMS[3]["blocked_reason"] = ""
c.post("/v2/api/fbbot/queue", json={"items": ITEMS}, headers=BOT)
REQ(AGENT, "K2", "eli", "queue")
c.post("/v2/api/fbbot/queue", json={"items": ITEMS[:1]}, headers=BOT)
# [08/12] עדיין פעיל בגיליון → לא "gone": נשלח לבוט כנכס שלא ברשימה (הקישור נשמר בבקשה)
j = L(AGENT)
ck(I(j, "K2")["gone"] is False and I(j, "K2")["request"]["held"] == "", I(j, "K2"))
_rows0 = SP.soc_office_rows
SP.soc_office_rows = lambda G: [dict(r, **({"ירד מפרסום": "ירד"} if r["מספר מודעה"] == "K2" else {})) for r in _rows0(G)]
j = L(AGENT)
ck(keys(j) == ["K1", "K2"] and I(j, "K2")["request"]["mode"] == "queue" and I(j, "K2").get("gone") is True, j)
ck(I(j, "K2")["request"]["held"] == "gone" and I(j, "K1")["request"] is None, j)
ck(keys(L(DANA)) == ["K2"], "dana sees gone K2")
ck(CAN(AGENT, "K2").status_code == 200, "cancel gone")
SP.soc_office_rows = _rows0

# --- [I1] בקשה שפגה (14 יום): מוצגת עם held=expired, וסוכן יכול לבקש מחדש בלי 409 ---
c.post("/v2/api/fbbot/queue", json={"items": ITEMS}, headers=BOT)
A._fb_repost_store().request("K1", "eli", "queue", "נדב", "0541111111", time.time() - 15 * 86400)
it = I(L(AGENT), "K1")
ck(it["request"]["held"] == "expired", it)
r = REQ(AGENT, "K1", "eli", "queue")
ck(r.status_code == 200 and r.json["request"]["held"] == "", r.json)
CAN(AGENT, "K1")

# --- רשימה ישנה (יותר מיומיים) → stale ---
A._fb_repost_store().set_queue(ITEMS, time.time() - 3 * 86400)
ck(L(ADMIN)["stale"] is True, "stale")
print("OK", n)

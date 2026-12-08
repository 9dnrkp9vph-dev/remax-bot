# tests/fb_repost/test_api_bot.py — [08/12] נתיבי הבוט: POST /v2/api/fbbot/queue, GET /v2/api/fbbot/approved,
# וסגירת בקשה ב-POST /v2/api/fbbot/done עם repost=true
import os, sys, tempfile, time, datetime as dt, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbrepost_bot_")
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

import app as A
import social_publish as SP

NOW = time.time()
iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()
pushes = []
A.send_push = lambda title, body, ids, path=None: (pushes.append((title, body, list(ids), path)), True)[1]
A._fb_wake = lambda reason, account: None
A._quiet_hours = lambda: False
A._agent_vphones9 = lambda: set()
A._log_activity = lambda *a, **k: None
A._phones_for_name = lambda name: ["0541111111"] if "נדב" in str(name) else []
BROKEN = {}
class FakeDB:
    def enabled(self): return True
    def social_recent(self, days):
        if BROKEN.get("social"): raise RuntimeError("timeout")
        if BROKEN.get("race"):   # בקשה חדשה שנוצרת בזמן שה-done כבר בטיפול (אחרי שהגיע)
            BROKEN.pop("race"); A._fb_repost_store().request("K2", "eli", "now", "אייל", "", time.time())
        return [{"property_key": "K1", "fb_status": "ok", "fb_permalink": "https://www.facebook.com/remaxfamily1/posts/pfbidK1", "created_at": iso(NOW - 3600)},
                {"property_key": "K2", "fb_status": "ok", "fb_permalink": "https://www.facebook.com/remaxfamily1/posts/pfbidK2", "created_at": iso(NOW - 3600)}]
    def video_recent(self, days): return []
    def fb_posts_recent(self, days): return []
A._sbdb = FakeDB()
SP.soc_office_rows = lambda G: [
    {"מספר מודעה": "K1", "סוכן 1": "נדב", "כתובת": "נץ", "מספר בית": "5", "עיר / ישוב": "קרית אתא"},
    {"מספר מודעה": "K2", "סוכן 1": "נדב", "כתובת": "הזית", "מספר בית": "3", "עיר / ישוב": "חיפה"}]

# [08/12 אייל] לקבוצות רק עם 2+ תמונות אמיתיות — כאן לכל שורה שתי תמונות "אמיתיות" (הכלל נבדק ב-test_images_rule)
_IMGS2 = "https://img.test/1,https://img.test/2"
_rows_noimg = SP.soc_office_rows
SP.soc_office_rows = lambda G: [r if "תמונות" in r else dict(r, **{"תמונות": _IMGS2}) for r in _rows_noimg(G)]
SP.soc_real_images = lambda http, images: (list(images), 0)

c = A.app.test_client()
U1 = "https://www.facebook.com/remaxfamily1/posts/pfbidK1"
U2 = "https://www.facebook.com/remaxfamily1/posts/pfbidK2"
ITEMS = [{"property_key": "K1", "fb_url": U1, "suggested_account": "eli", "street": "נץ 5", "city": "קרית אתא",
          "agent": "נדב", "last_round_at": "2026-12-01T10:00:00Z", "last_round_groups": 7, "blocked_reason": ""},
         {"property_key": "K2", "fb_url": U2, "suggested_account": "eli", "street": "הזית 3", "city": "חיפה",
          "agent": "נדב", "last_round_at": "", "last_round_groups": 0, "blocked_reason": ""}]

# --- הרשאה: בלי FB_BOT_KEY / מפתח שגוי / בלי כותרת → 403 ---
ck(c.post("/v2/api/fbbot/queue", json={"items": ITEMS}).status_code == 403, "no env queue")
ck(c.get("/v2/api/fbbot/approved").status_code == 403, "no env approved")
os.environ["FB_BOT_KEY"] = "k1"; H = {"X-Bot-Key": "k1"}
for hdr in ({"X-Bot-Key": "bad"}, {}):
    ck(c.post("/v2/api/fbbot/queue", json={"items": ITEMS}, headers=hdr).status_code == 403, ("queue 403", hdr))
    ck(c.get("/v2/api/fbbot/approved", headers=hdr).status_code == 403, ("approved 403", hdr))
import fb_repost as R
ST = A._fb_repost_store()
ck(ST.queue()["items"] == [], "nothing stored on 403")

# --- queue: {"items": [...]} או רשימה חשופה; הרשימה האחרונה מחליפה ---
ck(c.post("/v2/api/fbbot/queue", json={"nope": 1}, headers=H).status_code == 400, "bad body")
ck(c.post("/v2/api/fbbot/queue", data="x", headers=H, content_type="text/plain").status_code == 400, "not json")
r = c.post("/v2/api/fbbot/queue", json={"items": ITEMS + [{"property_key": "K9"}]}, headers=H)
ck(r.status_code == 200 and r.json == {"ok": True, "count": 3}, r.json)
r = c.post("/v2/api/fbbot/queue", json=ITEMS, headers=H)
ck(r.json == {"ok": True, "count": 2}, r.json)
ck([i["property_key"] for i in ST.queue()["items"]] == ["K1", "K2"], ST.queue())
r = c.post("/v2/api/fbbot/queue", json={"items": []}, headers=H)
ck(r.json == {"ok": True, "count": 0} and ST.queue()["items"] == [], "empty replace")
c.post("/v2/api/fbbot/queue", json={"items": ITEMS}, headers=H)

# --- approved: הבקשות הפתוחות ---
r = c.get("/v2/api/fbbot/approved?date=2026-12-08", headers=H)
ck(r.status_code == 200 and r.json == {"ok": True, "approved": []}, r.json)
ST.request("K1", "Nadav", "now", "אייל", "0500000000", NOW - 30)
ST.request("K2", "eli", "queue", "נדב", "0541111111", NOW - 20)
ap = c.get("/v2/api/fbbot/approved", headers=H).json["approved"]
ck([a["property_key"] for a in ap] == ["K1", "K2"], ap)
ck(set(ap[0]) == {"property_key", "fb_url", "account", "mode", "approved_by", "approved_at", "not_before", "first_time"},
   sorted(ap[0]))   # [08/12]
ck(ap[0]["first_time"] is False and len(ap[0]["not_before"]) == 10, ap[0])
ck(ap[0]["fb_url"] == U1 and ap[0]["account"] == "nadav" and ap[0]["mode"] == "now" and ap[0]["approved_by"] == "אייל", ap[0])
ck(ap[1]["mode"] == "queue" and ap[1]["account"] == "eli", ap[1])
ck(c.get("/v2/api/fbbot/approved?date=junk", headers=H).json["ok"] is True, "date informational")
# [I1] רק נכסים שברשימה הנוכחית ולא חסומים; בקשה שפגה (14 יום) לא נשלחת
apk = lambda: [a["property_key"] for a in c.get("/v2/api/fbbot/approved", headers=H).json["approved"]]
c.post("/v2/api/fbbot/queue", json={"items": [ITEMS[0]]}, headers=H)
# [08/12] K2 יצא מרשימת הבוט אבל עדיין פעיל בגיליון ויש לו פוסט בדף → נשלח כ-first_time
ap = {a["property_key"]: a for a in c.get("/v2/api/fbbot/approved", headers=H).json["approved"]}
ck(list(ap) == ["K1", "K2"] and ap["K2"]["first_time"] is True and ap["K1"]["first_time"] is False, ap)
_rows0 = SP.soc_office_rows
SP.soc_office_rows = lambda G: [dict(r, **({"ירד מפרסום": "ירד"} if r["מספר מודעה"] == "K2" else {})) for r in _rows0(G)]
ck(apk() == ["K1"], "K2 gone from bot list and delisted → not approved")
SP.soc_office_rows = _rows0
c.post("/v2/api/fbbot/queue", json={"items": [ITEMS[0], dict(ITEMS[1], blocked_reason="נמכר")]}, headers=H)
ck(apk() == ["K1"], "K2 blocked → not approved")
c.post("/v2/api/fbbot/queue", json={"items": ITEMS}, headers=H)
ck(apk() == ["K1", "K2"], "back")
c.post("/v2/api/fbbot/queue", json={"items": ITEMS + [{"property_key": "K8"}]}, headers=H)
ST.request("K8", "eli", "queue", "נדב", "", NOW - 15 * 86400)
ck(apk() == ["K1", "K2"] and ST.get("K8") is not None, "expired K8 not sent, still open")
ST.cancel("K8", "x", NOW)

# --- done: repost=false לא סוגר; repost=true סוגר רק את הנכס שלו ---
r = c.post("/v2/api/fbbot/done", json={"fb_url": U1, "account": "nadav", "groups": 3}, headers=H).json
ck(r.get("ok"), r)
ck(ST.get("K1") is not None, "repost=false keeps request")
r = c.post("/v2/api/fbbot/done", json={"fb_url": U1 + "/?ref=x", "account": "nadav", "groups": 3, "repost": True}, headers=H).json
ck(r.get("ok") and r.get("pushed") is True, r)
ck(pushes[-1][1].endswith("פורסם שוב ב-3 קבוצות"), pushes[-1])   # הפוש הקיים בלי שינוי
ck(ST.get("K1") is None and ST.get("K2") is not None, "only K1 closed")
ck([a["property_key"] for a in c.get("/v2/api/fbbot/approved", headers=H).json["approved"]] == ["K2"], "K1 gone from approved")
# done על פוסט לא מוכר (מעבר ל-90 יום) — סגירה לפי הקישור ששמור בבקשה
OLD = "https://www.facebook.com/remaxfamily1/posts/pfbidOLD"
c.post("/v2/api/fbbot/queue", json={"items": [{"property_key": "K7", "fb_url": OLD}]}, headers=H)
ST.request("K7", "eli", "queue", "נדב", "", NOW - 10)
r = c.post("/v2/api/fbbot/done", json={"fb_url": OLD, "account": "eli", "groups": 2, "repost": True}, headers=H).json
ck(r.get("reason") == "unknown_post", r)
ck(ST.get("K7") is None, "closed by url")
# מקור זמני שנפל — לא סוגרים (הבוט ינסה שוב)
A._fb_url_cache.update(map=None, errs=[])   # [I1] מטמון קר — הזיהוי רץ עכשיו
BROKEN["social"] = True
r = c.post("/v2/api/fbbot/done", json={"fb_url": U2, "account": "eli", "groups": 2, "repost": True}, headers=H)
ck(r.status_code == 503 and ST.get("K2") is not None, "temporary keeps request")
BROKEN.clear()
r = c.post("/v2/api/fbbot/done", json={"fb_url": U2, "account": "eli", "groups": 2, "repost": "true"}, headers=H).json
ck(r.get("ok") and ST.get("K2") is None, ("closed K2", r))

# --- [ביקורת] done שהגיע לפני שהבקשה נוצרה לא סוגר אותה ---
c.post("/v2/api/fbbot/queue", json={"items": ITEMS}, headers=H)
A._fb_url_cache.update(map=None, errs=[])   # [I1] מטמון קר — הזיהוי רץ עכשיו
BROKEN["race"] = True
r = c.post("/v2/api/fbbot/done", json={"fb_url": U2, "account": "eli", "groups": 2, "repost": True}, headers=H).json
ck(r.get("ok") and ST.get("K2") is not None and ST.get("K2")["mode"] == "now", ("request created after done survives", r))
time.sleep(0.01)
c.post("/v2/api/fbbot/done", json={"fb_url": U2, "account": "eli", "groups": 2, "repost": True}, headers=H)
ck(ST.get("K2") is None, "next done closes it")

# --- קובץ פגום → 503 store בנתיבי הבוט, done ממשיך לעבוד ---
open(os.path.join(TMP, "fb_repost.json"), "w").write("{bad")
ck(c.get("/v2/api/fbbot/approved", headers=H).status_code == 503, "approved store broken")
r = c.post("/v2/api/fbbot/queue", json={"items": ITEMS}, headers=H)
ck(r.status_code == 503 and r.json.get("reason") == "store", r.json)
r = c.post("/v2/api/fbbot/done", json={"fb_url": U2, "account": "eli", "groups": 2, "repost": True}, headers=H)
ck(r.status_code == 200 and r.json.get("ok"), ("done survives broken repost store", r.status_code, r.json))
ck(c.get("/v2/api/fbbot/accounts", headers=H).status_code == 200, "rest unaffected")
print("OK", n)

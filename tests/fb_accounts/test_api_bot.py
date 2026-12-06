# tests/fb_accounts/test_api_bot.py — Task 5: נתיבי הגרוקבוט /v2/api/fbbot/*
import os, sys, tempfile, base64, time, datetime as dt, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbbot_")
os.environ["MAP_CACHE_DIR"] = TMP
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ["FB_CRED_KEY"] = base64.b64encode(os.urandom(32)).decode()
os.environ["FB_BOT_ADMIN_PHONE"] = "0509999999"
os.environ["APP_BASE_URL"] = "https://effie.example.com"
os.environ.pop("FB_BOT_WAKE_URL", None)
os.environ.pop("FB_BOT_KEY", None)
os.environ.pop("FB_BOT_FALLBACK_ACCOUNT", None)
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import app as A
import fb_accounts as F
import social_publish as SP

sent, acts, ticks = [], [], []
A.send_text = lambda to, text: (sent.append((to, text)), True)[1]
A._fb_wake = lambda reason, account: None
A._quiet_hours = lambda: False
A._agent_vphones9 = lambda: set()
A._log_activity = lambda *a, **k: acts.append(a)
_real_tick = A._fb_tick
A._fb_tick = lambda: (ticks.append(1), _real_tick())[1]

c = A.app.test_client()
store = A._fb_store()
KEY = F.load_key(os.environ)
ME, ACC = "541234567", "a541234567"

# בלי FB_BOT_KEY — 403 לכל הנתיבים, גם עם כותרת ריקה
for m, p in (("get", "/v2/api/fbbot/accounts"),
             ("get", "/v2/api/fbbot/code?account=" + ACC), ("post", "/v2/api/fbbot/status"),
             ("get", "/v2/api/fbbot/posts")):
    ck(getattr(c, m)(p, json={}).status_code == 403, "no key env " + p)
    ck(getattr(c, m)(p, json={}, headers={"X-Bot-Key": ""}).status_code == 403, "empty hdr " + p)
os.environ["FB_BOT_KEY"] = "k1"; H = {"X-Bot-Key": "k1"}
ck(c.get("/v2/api/fbbot/accounts", headers={"X-Bot-Key": "bad"}).status_code == 403, "bad key")
ck(c.get("/v2/api/fbbot/accounts").status_code == 403, "missing hdr")

# setup: סוכן מאושר דרך ה-store
now = time.time()
def _setup(d):
    r = d.setdefault(ME, {})
    F.submit(r, agent9=ME, agent="נדב", profile_url="", consent_v="2", now=now)
    F.approve(r, now)
    d["542222222"] = {"agent9": "542222222", "agent": "ריק", "account": "a542222222", "status": "none"}
store.mutate(_setup)

ticks.clear()
j = c.get("/v2/api/fbbot/accounts", headers=H).json
ck(ticks, "tick called")
ck(j["ok"] and j["fallback_account"] == "eyal", j)
ck(len(j["accounts"]) == 1, "none skipped: %r" % j)
a0 = j["accounts"][0]
ck(a0 == {"account": ACC, "agent": "נדב", "agent_phone": "0" + ME, "status": "approved", "action": "connect", "active": True}, a0)
ck("login" not in str(j) and "password" not in str(j), "no credentials in accounts")

# אין יותר נתיב credentials — פרטי הכניסה רק בכספת של הבוט (גם עם מפתח בוט תקין: 404)
ck(c.get("/v2/api/fbbot/credentials?account=" + ACC, headers=H).status_code == 404, "credentials route gone")
ck(c.post("/v2/api/fbbot/credentials", headers=H, json={"account": ACC}).status_code in (404, 405), "no POST either")
ck(not any(str(getattr(rule, "rule", "")).endswith("/credentials") for rule in A.app.url_map.iter_rules()), "no route rule")

# code
ck(c.get("/v2/api/fbbot/code?account=nope", headers=H).status_code == 404, "code unknown")
c.post("/v2/api/fbbot/status", headers=H, json={"account": ACC, "status": "needs_code"})
ck(store.all()[ME]["status"] == "needs_code", store.all()[ME])
ck(sent and sent[-1][0].endswith(ME), "needs_code notified")
ck(c.get("/v2/api/fbbot/code?account=" + ACC, headers=H).json == {"ok": False, "reason": "no_code"}, "no code yet")
store.mutate(lambda d: F.put_code(d[ME], F.encrypt(KEY, "483921"), time.time()))
j = c.get("/v2/api/fbbot/code?account=" + ACC, headers=H).json
ck(j == {"ok": True, "code": "483921"}, j)
ck(not store.all()[ME].get("code"), "code taken")
ck(c.get("/v2/api/fbbot/code?account=" + ACC, headers=H).json["reason"] == "no_code", "code once")
store.mutate(lambda d: F.put_code(d[ME], F.encrypt(KEY, "111111"), time.time() - 700))
ck(c.get("/v2/api/fbbot/code?account=" + ACC, headers=H).json["reason"] == "no_code", "expired code")

# detail ב-needs_code: נשמר, מוצג לסוכן, ונכנס להודעת הוואטסאפ
r = c.post("/v2/api/fbbot/status", headers=H, json={"account": ACC, "status": "needs_code", "detail": "SMS למספר שמסתיים ב-89"})
ck(r.json["ok"] and store.all()[ME]["detail"] == "SMS למספר שמסתיים ב-89", store.all()[ME])
ck(sent and sent[-1][0].endswith(ME) and "SMS למספר שמסתיים ב-89" in sent[-1][1], sent[-1:])
r = c.post("/v2/api/fbbot/status", headers=H, json={"account": ACC, "status": "needs_device", "detail": "לחץ על 47"})
ck(store.all()[ME]["detail"] == "לחץ על 47" and "לחץ על 47" in sent[-1][1], sent[-1:])

# connected
r = c.post("/v2/api/fbbot/status", headers=H, json={"account": ACC, "status": "connected", "profile_name": "N"})
ck(r.json["ok"], r.json)
ck(store.all()[ME]["status"] == "connected" and store.all()[ME]["profile_name"] == "N", store.all()[ME])

# חשבון לא מוכר
ck(c.post("/v2/api/fbbot/status", headers=H, json={"account": "zzz", "status": "connected"}).json["ok"], "unknown account stored")
z = store.all().get("k:zzz")
ck(z and z["agent"] == "" and z["account"] == "zzz" and z["status"] == "connected", z)
ck(c.post("/v2/api/fbbot/status", headers=H, json={"account": "zzz", "status": "weird"}).status_code == 400, "bad status")
ck(c.post("/v2/api/fbbot/status", headers=H, json={"account": "yyy", "status": "weird"}).status_code == 400, "bad status new")
ck("k:yyy" not in store.all(), "bad status creates nothing")
ck(c.post("/v2/api/fbbot/status", headers=H, json={"status": "connected"}).status_code == 400, "no account")
acc = c.get("/v2/api/fbbot/accounts", headers=H).json["accounts"]
ck({"account": "zzz", "agent": "", "agent_phone": "", "status": "connected", "action": "none", "active": True} in acc, acc)

# posts
iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()
class FakeDB:
    days = []
    def social_recent(self, days):
        self.days.append(("s", days))
        return [{"property_key": "K1", "fb_status": "ok", "fb_permalink": "https://fb.example.com/p1", "created_at": iso(now - 3600), "body": "דירה למכירה", "images": ["https://img.example.com/1.jpg", ""]},
                {"property_key": "K2", "fb_status": "ok", "fb_permalink": "https://fb.example.com/p2", "created_at": iso(now - 3600)},
                {"property_key": "K1", "fb_status": "failed", "fb_permalink": None, "created_at": iso(now - 3600)},
                {"property_key": "K1", "fb_status": "ok", "fb_permalink": "https://fb.example.com/old", "created_at": iso(now - 5 * 86400)}]
    def video_recent(self, days):
        self.days.append(("v", days))
        return [{"property_key": "K1", "fb_reel_status": "ok", "fb_reel_permalink": "https://fb.example.com/r1", "created_at": iso(now - 600)},
                {"property_key": "K1", "fb_reel_status": "failed", "fb_reel_permalink": "https://fb.example.com/rx", "created_at": iso(now - 600)}]
A._sbdb = FakeDB()
SP.soc_office_rows = lambda G: [{"מספר מודעה": "L:K1", "סוכן 1": " נדב ", "סוכן 2": ""},
                                {"מספר מודעה": "K2", "סוכן 1": "זר", "סוכן 2": "נדב"}]
since = iso(now - 86400)
p = c.get("/v2/api/fbbot/posts?since=" + since.replace("+", "%2B"), headers=H).json["posts"]
ck({x["kind"] for x in p} == {"post", "reel"}, p)
ck(len(p) == 3, p)
ck(all(x["fb_url"] != "https://fb.example.com/old" for x in p), "since filters")
p1 = [x for x in p if x["fb_url"] == "https://fb.example.com/p1"][0]
ck(p1["agents"] == ["נדב"] and p1["agent"] == "נדב" and p1["agent_phone"] == "0" + ME and p1["account"] == ACC, p1)
ck(p1["text"] == "דירה למכירה" and p1["images"] == ["https://img.example.com/1.jpg"] and p1["created_at"], p1)
p2 = [x for x in p if x["fb_url"] == "https://fb.example.com/p2"][0]
ck(p2["agents"] == ["זר", "נדב"] and p2["agent"] == "נדב" and p2["agent_phone"] == "0" + ME and p2["account"] == ACC, p2)
r1 = [x for x in p if x["kind"] == "reel"][0]
ck(r1["text"] == "" and r1["images"] == [] and r1["created_at"], r1)
ck(FakeDB.days[-2:] == [("s", 2), ("v", 2)] or FakeDB.days[-2:] == [("s", 1), ("v", 1)], FakeDB.days)
SP.soc_office_rows = lambda G: [{"מספר מודעה": "K1", "סוכן 1": "נדב"}, {"מספר מודעה": "K2", "סוכן 1": "זר"}]
p = c.get("/v2/api/fbbot/posts?since=" + since.replace("+", "%2B"), headers=H).json["posts"]
ck([x["account"] for x in p if x["agent"] == "נדב"][0] == ACC, p)
ck([x["account"] for x in p if x["agent"] == "זר"][0] is None, p)
# ברירת מחדל 2 ימים, תקרה 14
FakeDB.days.clear()
c.get("/v2/api/fbbot/posts", headers=H)
ck(FakeDB.days == [("s", 2), ("v", 2)], FakeDB.days)
FakeDB.days.clear()
c.get("/v2/api/fbbot/posts?since=2000-01-01T00:00:00", headers=H)
ck(FakeDB.days == [("s", 14), ("v", 14)], FakeDB.days)
# fallback: סוכן עם גיבוי ולא מחובר → eyal; מושהה → None
store.mutate(lambda d: d[ME].update(status="error", fallback=True))
p = c.get("/v2/api/fbbot/posts?since=" + since.replace("+", "%2B"), headers=H).json["posts"]
ck([x["account"] for x in p if x["agent"] == "נדב"][0] == "eyal", p)
os.environ["FB_BOT_FALLBACK_ACCOUNT"] = "office2"
ck(c.get("/v2/api/fbbot/accounts", headers=H).json["fallback_account"] == "office2", "fallback env")
store.mutate(lambda d: d[ME].update(status="paused"))
p = c.get("/v2/api/fbbot/posts?since=" + since.replace("+", "%2B"), headers=H).json["posts"]
ck([x["account"] for x in p if x["agent"] == "נדב"][0] is None, p)
# מקור שנופל → ok בלי פוסטים ממנו
class Broken:
    def social_recent(self, d): raise RuntimeError("down")
    def video_recent(self, d): return FakeDB().video_recent(d)
A._sbdb = Broken()
j = c.get("/v2/api/fbbot/posts", headers=H).json
ck(j["ok"] and {x["kind"] for x in j["posts"]} == {"reel"}, j)
def _boom(G): raise RuntimeError("sheet")
SP.soc_office_rows = _boom
j = c.get("/v2/api/fbbot/posts", headers=H).json
ck(j["ok"] and j["posts"] and j["posts"][0]["agents"] == [] and j["posts"][0]["account"] is None, j)

# --- review fixes ---
# 2. non-ASCII header → 403, not 500
ck(c.get("/v2/api/fbbot/accounts", headers={"X-Bot-Key": "k\u00e9"}).status_code == 403, "non-ascii key")
# 4. bad key doesn't consume the code
store.mutate(lambda d: d[ME].update(status="needs_code"))
store.mutate(lambda d: F.put_code(d[ME], F.encrypt(KEY, "222333"), time.time()))
os.environ["FB_CRED_KEY"] = "bad"
r = c.get("/v2/api/fbbot/code?account=" + ACC, headers=H)
ck(r.status_code == 409 and r.json["reason"] == "unavailable", r.json)
ck(store.all()[ME].get("code"), "code kept when key bad")
os.environ["FB_CRED_KEY"] = base64.b64encode(KEY).decode()
ck(c.get("/v2/api/fbbot/code?account=" + ACC, headers=H).json == {"ok": True, "code": "222333"}, "code after key fixed")
# 1. fallback post shows the property agent, not the fallback account's owner
os.environ["FB_BOT_FALLBACK_ACCOUNT"] = "eyal"
store.mutate(lambda d: (d[ME].update(status="error", fallback=True),
                        d.__setitem__("550000000", {"agent9": "550000000", "agent": "אייל", "account": "eyal", "status": "connected"})))
A._sbdb = FakeDB()
SP.soc_office_rows = lambda G: [{"מספר מודעה": "K1", "סוכן 1": "נדב"}, {"מספר מודעה": "K2", "סוכן 1": "זר"}]
p = c.get("/v2/api/fbbot/posts?since=" + since.replace("+", "%2B"), headers=H).json["posts"]
p1 = [x for x in p if x["fb_url"] == "https://fb.example.com/p1"][0]
ck(p1["account"] == "eyal" and p1["agent"] == "נדב" and p1["agent_phone"] == "0" + ME, p1)
# 3. prefixed property_key still resolves
class PrefDB(FakeDB):
    def social_recent(self, days):
        return [{"property_key": "L:K1", "fb_status": "ok", "fb_permalink": "https://fb.example.com/pp", "created_at": iso(now - 60)}]
    def video_recent(self, days):
        return []
A._sbdb = PrefDB()
p = c.get("/v2/api/fbbot/posts", headers=H).json["posts"]
ck(len(p) == 1 and p[0]["agents"] == ["נדב"], p)

# agent_phone הוא תמיד הנייד האישי: מספר מרכזיה וירטואלי לא יוצא (לא ב-accounts ולא ב-posts)
A._agent_vphones9 = lambda: {ME}
acc = {a["account"]: a for a in c.get("/v2/api/fbbot/accounts", headers=H).json["accounts"]}
ck(acc[ACC]["agent_phone"] == "", acc[ACC])
p = c.get("/v2/api/fbbot/posts", headers=H).json["posts"]
ck(p and all(x["agent_phone"] == "" for x in p), p)
def _vboom(): raise RuntimeError("cfg")
A._agent_vphones9 = _vboom
ck(c.get("/v2/api/fbbot/accounts", headers=H).json["accounts"][0]["agent_phone"] == "", "lookup failure → empty, not the raw number")
A._agent_vphones9 = lambda: set()
ck(any(a["agent_phone"] == "0" + ME for a in c.get("/v2/api/fbbot/accounts", headers=H).json["accounts"]), "personal still shown")
print("OK", n)

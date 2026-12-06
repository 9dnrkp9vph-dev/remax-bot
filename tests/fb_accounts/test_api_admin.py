# tests/fb_accounts/test_api_admin.py — Task 6: נתיבי הניהול /v2/api/admin/fb* (אייל בלבד)
import os, sys, tempfile, base64, time, datetime as dt, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbadm_")
os.environ["MAP_CACHE_DIR"] = TMP
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ["FB_CRED_KEY"] = base64.b64encode(os.urandom(32)).decode()
os.environ["FB_BOT_ADMIN_PHONE"] = "0509999999"
os.environ["APP_BASE_URL"] = "https://effie.example.com"
os.environ["FB_BOT_KEY"] = "k1"
os.environ.pop("FB_BOT_WAKE_URL", None)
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

DEV9 = "509999999"
SESS = {"phone": "0" + DEV9, "name": "אייל", "role": "admin"}
AUTH = {"on": True, "dev": True}
A._web_auth = lambda: (dict(SESS) if AUTH["on"] else None)
A._is_dev = lambda p: AUTH["dev"] and A._last9(p) == DEV9
sent, woke, ticks = [], [], []
A.send_text = lambda to, text: (sent.append((to, text)), True)[1]
A._fb_wake = lambda reason, account: woke.append((reason, account))
A._quiet_hours = lambda: False
A._agent_vphones9 = lambda: {"521111111"}
A._log_activity = lambda *a, **k: None
_real_tick = A._fb_tick
A._fb_tick = lambda: (ticks.append(1), _real_tick())[1]
PHONES = {"נדב": ["0521111111", "0543333333"], "רינה": ["0545555555"], "בלי": ["0521111111"]}
A._phones_for_name = lambda name: list(PHONES.get(" ".join(str(name).split()), []))
iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()
NOW = time.time()
class FakeDB:
    def fb_posts_recent(self, days):
        return [{"account": "nadav", "ts": iso(NOW - 100)}, {"account": "nadav", "ts": iso(NOW - 5000)},
                {"account": "a541234567", "ts": iso(NOW - 200)}, {"account": "eli", "ts": iso(NOW - 300)},
                {"account": "eyal", "ts": iso(NOW - 400)}]
A._sbdb = FakeDB()

c = A.app.test_client()
store = A._fb_store()
KEY = F.load_key(os.environ)
ME, ACC = "541234567", "a541234567"
H = {"X-Bot-Key": "k1"}
ROUTES = (("get", "/v2/api/admin/fb"), ("post", "/v2/api/admin/fb/approve"), ("post", "/v2/api/admin/fb/reject"),
          ("post", "/v2/api/admin/fb/disconnect"), ("post", "/v2/api/admin/fb/fallback"), ("post", "/v2/api/admin/fb/link"),
          ("post", "/v2/api/admin/fb/active"))
bodies = []
def call(m, p, body=None):
    r = getattr(c, m)(p, json=body or {})
    bodies.append(r.get_data(as_text=True))
    return r

# 401 בלי כניסה, 403 למנהל שאינו מפתח
AUTH["on"] = False
for m, p in ROUTES:
    ck(call(m, p).status_code == 401, "401 " + p)
AUTH["on"] = True; AUTH["dev"] = False
for m, p in ROUTES:
    ck(call(m, p, {"agent9": ME, "agent": "נדב", "account": "nadav", "on": True}).status_code == 403, "403 " + p)
AUTH["dev"] = True

# setup: סוכן ממתין לאישור
def _setup(d):
    r = d.setdefault(ME, {})
    F.submit(r, agent9=ME, agent="משה", profile_url="", consent_v="2", now=NOW)
store.mutate(_setup)
ticks.clear()
j = call("get", "/v2/api/admin/fb").json
ck(ticks, "tick called")
ck(j["ok"] and j["enabled"] is True and j["code_enabled"] is True and j["active"] == 0 and j["warn"] is False, j)
ck([x["agent9"] for x in j["pending"]] == [ME] and abs(j["pending"][0]["requested_ts"] - NOW) < 2, j)
ck("login_masked" not in j["pending"][0], j["pending"][0])
ck([x["agent9"] for x in j["agents"]] == [ME] and j["agents"][0]["last_post_ts"] is not None, j)
ck(abs(j["agents"][0]["last_post_ts"] - (NOW - 200)) < 2, j["agents"][0])
ua = {x["account"] for x in j["unlinked"]}
ck(ua == {"nadav", "eli", "eyal"}, j["unlinked"])

# approve → הודעה + הערה
ck(call("post", "/v2/api/admin/fb/approve", {"agent9": "549999998"}).status_code == 404, "approve unknown")
sent.clear(); woke.clear()
r = call("post", "/v2/api/admin/fb/approve", {"agent9": ME})
ck(r.status_code == 200 and r.json["ok"] and r.json["rec"]["status"] == "approved", r.json)
ck(woke == [("connect", ACC)], woke)
ck(sent and sent[-1][0].endswith(ME) and "אושרה" in sent[-1][1], sent)
ck(call("post", "/v2/api/admin/fb/approve", {"agent9": ME}).status_code == 409, "approve twice")
ck(call("post", "/v2/api/admin/fb/reject", {"agent9": ME}).status_code == 409, "reject after approve")

# reject
store.mutate(lambda d: d.__setitem__("547777777", {}) or F.submit(
    d["547777777"], agent9="547777777", agent="דנה", profile_url="", consent_v="2", now=NOW))
sent.clear(); woke.clear()
r = call("post", "/v2/api/admin/fb/reject", {"agent9": "547777777"})
ck(r.json["ok"] and r.json["rec"]["status"] == "none" and not woke, r.json)
ck(sent and sent[-1][0].endswith("547777777") and "לא אושרה" in sent[-1][1], sent)

# disconnect: approved → disconnecting + wake; none → 409; pending → reject בלי wake
woke.clear()
r = call("post", "/v2/api/admin/fb/disconnect", {"agent9": ME})
ck(r.json["ok"] and r.json["rec"]["status"] == "disconnecting" and woke == [("disconnect", ACC)], (r.json, woke))
ck(not store.all()[ME].get("outbox"), "disconnect drops outbox")
ck(call("post", "/v2/api/admin/fb/disconnect", {"agent9": "547777777"}).status_code == 409, "disconnect none")
ck(call("post", "/v2/api/admin/fb/disconnect", {"agent9": "549999998"}).status_code == 404, "disconnect unknown")
store.mutate(lambda d: F.submit(d["547777777"], agent9="547777777", agent="דנה", profile_url="", consent_v="2", now=NOW))
woke.clear()
r = call("post", "/v2/api/admin/fb/disconnect", {"agent9": "547777777"})
ck(r.json["ok"] and r.json["rec"]["status"] == "none" and not woke, (r.json, woke))

# active / warn עם 10 מחוברים
def _ten(d):
    for i in range(10):
        a9 = "53000000%d" % i
        d[a9] = {"agent9": a9, "agent": "סוכן %d" % i, "account": "a" + a9, "status": "connected"}
store.mutate(_ten)
j = call("get", "/v2/api/admin/fb").json
ck(j["active"] == 10 and j["warn"] is True, (j["active"], j["warn"]))
store.mutate(lambda d: [d.pop("53000000%d" % i) for i in range(10)])
ck(call("get", "/v2/api/admin/fb").json["warn"] is False, "warn off")

# link: מפתח שהבוט דיווח עליו → "נדב"
c.post("/v2/api/fbbot/status", headers=H, json={"account": "nadav", "status": "connected", "profile_name": "Nadav P"})
ck("k:nadav" in store.all(), store.all().keys())
ck(call("post", "/v2/api/admin/fb/link", {"account": "nadav", "agent": "בלי"}).json["reason"] == "no_phone", "link no phone")
ck(call("post", "/v2/api/admin/fb/link", {"account": "", "agent": "נדב"}).status_code == 400, "link no account")
r = call("post", "/v2/api/admin/fb/link", {"account": "nadav", "agent": "נדב"})
ck(r.status_code == 200 and r.json["ok"], r.json)
d = store.all()
ck("k:nadav" not in d, "k: record moved")
ck(d["543333333"]["status"] == "connected" and d["543333333"]["account"] == "nadav"
   and d["543333333"]["agent"] == "נדב" and d["543333333"]["profile_name"] == "Nadav P", d["543333333"])
acc = c.get("/v2/api/fbbot/accounts", headers=H).json["accounts"]
ck({"account": "nadav", "agent": "נדב", "agent_phone": "0543333333", "status": "connected", "action": "none", "active": True} in acc, acc)
# שיוך נוסף לסוכן שכבר מחובר לחשבון אחר → 409
c.post("/v2/api/fbbot/status", headers=H, json={"account": "eli", "status": "connected"})
ck(call("post", "/v2/api/admin/fb/link", {"account": "eli", "agent": "נדב"}).status_code == 409, "link conflict")
j = call("get", "/v2/api/admin/fb").json
ua = {x["account"]: x for x in j["unlinked"]}
ck(set(ua) == {"eli", "eyal"} and ua["eli"]["status"] == "connected", j["unlinked"])
nad = [x for x in j["agents"] if x["agent9"] == "543333333"][0]
ck(abs(nad["last_post_ts"] - (NOW - 100)) < 2, nad)
ck(j["active"] == 1, j["active"])

# fallback לסוכן שמעולם לא התחבר → decide_account מחזיר eyal
ck(call("post", "/v2/api/admin/fb/fallback", {"agent": "רינה", "on": "yes"}).status_code == 400, "on must be bool")
ck(call("post", "/v2/api/admin/fb/fallback", {"agent": "בלי", "on": True}).json["reason"] == "no_phone", "fb no phone")
r = call("post", "/v2/api/admin/fb/fallback", {"agent": "רינה", "on": True})
ck(r.json["ok"] and r.json["rec"]["fallback"] is True and r.json["rec"]["status"] == "none", r.json)
rr = store.all()["545555555"]
ck(rr["account"] == "a545555555" and rr["agent9"] == "545555555" and rr["agent"] == "רינה", rr)
recs = list(store.all().values())
ck(F.decide_account(["רינה"], recs, "eyal", lambda x: " ".join(x.split())) == "eyal", "decide fallback")
r = call("post", "/v2/api/admin/fb/fallback", {"agent9": "545555555", "on": False})
ck(r.json["ok"] and r.json["rec"]["fallback"] is False, r.json)
ck(call("post", "/v2/api/admin/fb/fallback", {"agent9": "549999998", "on": True}).status_code == 404, "fb unknown a9")
j = call("get", "/v2/api/admin/fb").json
ck("545555555" in [x["agent9"] for x in j["agents"]], "none record listed in agents")

# מתג "פעיל" פר-סוכן: כבוי → ב-accounts active=false ו-action none (גם במצב אושר), ובפוסטים לא משויך אליו
import social_publish as SP
ck(call("post", "/v2/api/admin/fb/active", {"agent9": "543333333", "on": "no"}).status_code == 400, "active on must be bool")
ck(call("post", "/v2/api/admin/fb/active", {"agent9": "549999998", "on": False}).status_code == 404, "active unknown a9")
ck(call("post", "/v2/api/admin/fb/active", {"agent": "בלי", "on": False}).json["reason"] == "no_phone", "active no phone")
r = call("post", "/v2/api/admin/fb/active", {"agent9": "543333333", "on": False})
ck(r.json["ok"] and r.json["rec"]["active"] is False and store.all()["543333333"]["active"] is False, r.json)
acc = {a["account"]: a for a in c.get("/v2/api/fbbot/accounts", headers=H).json["accounts"]}
ck(acc["nadav"]["active"] is False and acc["nadav"]["action"] == "none", acc["nadav"])
store.mutate(lambda d: d["543333333"].update(status="approved"))
acc = {a["account"]: a for a in c.get("/v2/api/fbbot/accounts", headers=H).json["accounts"]}
ck(acc["nadav"]["action"] == "none", ("inactive approved: no connect", acc["nadav"]))
store.mutate(lambda d: d["543333333"].update(status="disconnecting"))
acc = {a["account"]: a for a in c.get("/v2/api/fbbot/accounts", headers=H).json["accounts"]}
ck(acc["nadav"]["action"] == "disconnect", ("inactive still disconnects", acc["nadav"]))
store.mutate(lambda d: d["543333333"].update(status="connected", fallback=True))
class PostsDB(FakeDB):
    def social_recent(self, days):
        return [{"property_key": "K9", "fb_status": "ok", "fb_permalink": "https://fb.example.com/p9", "created_at": iso(NOW - 60)}]
    def video_recent(self, days):
        return []
A._sbdb = PostsDB()
SP.soc_office_rows = lambda G: [{"מספר מודעה": "K9", "סוכן 1": "נדב"}]
p = c.get("/v2/api/fbbot/posts", headers=H).json["posts"]
ck(len(p) == 1 and p[0]["account"] is None, ("inactive: no account, no fallback", p))
r = call("post", "/v2/api/admin/fb/active", {"agent9": "543333333", "on": True})
ck(r.json["ok"] and r.json["rec"]["active"] is True, r.json)
p = c.get("/v2/api/fbbot/posts", headers=H).json["posts"]
ck(p[0]["account"] == "nadav", p)
acc = {a["account"]: a for a in c.get("/v2/api/fbbot/accounts", headers=H).json["accounts"]}
ck(acc["nadav"]["active"] is True, acc["nadav"])
# סוכן בלי רשומה — לפי שם, נוצרת רשומה כבויה
r = call("post", "/v2/api/admin/fb/active", {"agent": "רינה", "on": False})
ck(r.json["ok"] and store.all()["545555555"]["active"] is False, r.json)
A._sbdb = FakeDB()
# אישור סוכן כבוי: אושר, אבל בלי wake (הבוט ממילא לא יתחבר)
store.mutate(lambda d: d.__setitem__("548000000", {"agent9": "548000000", "agent": "כבוי", "account": "a548000000",
                                                   "status": "pending_approval", "active": False}))
woke.clear()
r = call("post", "/v2/api/admin/fb/approve", {"agent9": "548000000"})
ck(r.json["ok"] and r.json["rec"]["status"] == "approved" and woke == [], ("no wake for inactive approve", woke))

# שיוך מפתח שהבוט עוד לא דיווח (טקסט חופשי, למשל revital): אותיות אנגליות קטנות וספרות, 2–20 תווים
PHONES["רויטל"] = ["0546660000"]
for bad in ("r", "x" * 21, "re vital", "רויטל", "rev-ital", "rev_ital"):
    rb = call("post", "/v2/api/admin/fb/link", {"account": bad, "agent": "רויטל"})
    ck(rb.status_code == 400 and rb.json["reason"] == "bad_key", (bad, rb.status_code, rb.json))
ck("546660000" not in store.all(), "bad key creates nothing")
r = call("post", "/v2/api/admin/fb/link", {"account": "  Revital ", "agent": "רויטל"})
ck(r.status_code == 200 and r.json["ok"], r.json)
rv = store.all()["546660000"]
ck(rv["account"] == "revital" and rv["status"] == "connected" and rv["agent"] == "רויטל", rv)
# מפתח שהבוט כבר דיווח עליו נשאר ניתן לשיוך גם אם הוא לא בתבנית (לא תוקעים חשבון קיים)
c.post("/v2/api/fbbot/status", headers=H, json={"account": "old_key", "status": "connected"})
PHONES["עמית"] = ["0547770000"]
r = call("post", "/v2/api/admin/fb/link", {"account": "old_key", "agent": "עמית"})
ck(r.status_code == 200 and store.all()["547770000"]["account"] == "old_key" and "k:old_key" not in store.all(), r.json)

# מפתח k: עם אותיות גדולות — נשמר באותיות קטנות, ודיווחי הבוט באותו מפתח (בכל רישיות) מגיעים לרשומה
c.post("/v2/api/fbbot/status", headers=H, json={"account": "Mixed_Key", "status": "connected"})
ck("k:mixed_key" in store.all() and "k:Mixed_Key" not in store.all(), list(store.all()))
PHONES["גל"] = ["0547880000"]
r = call("post", "/v2/api/admin/fb/link", {"account": "MIXED_KEY", "agent": "גל"})
ck(r.status_code == 200 and store.all()["547880000"]["account"] == "mixed_key" and "k:mixed_key" not in store.all(), r.json)
c.post("/v2/api/fbbot/status", headers=H, json={"account": "Mixed_Key", "status": "paused", "paused_until": "2026-12-09"})
ck(store.all()["547880000"]["status"] == "paused", store.all()["547880000"])
# שיוך → connected מנקה גם detail ו-code_wait_ts מההמתנה הקודמת
PHONES["שי"] = ["0547990000"]
store.mutate(lambda d: d.__setitem__("547990000", {"agent9": "547990000", "agent": "שי", "account": "shai",
                                                   "status": "needs_code", "detail": "SMS", "code_wait_ts": 1}))
r = call("post", "/v2/api/admin/fb/link", {"account": "shai", "agent": "שי"})
sh = store.all()["547990000"]
ck(r.status_code == 200 and sh["status"] == "connected" and "detail" not in sh and "code_wait_ts" not in sh, sh)

# שום סוד באף תשובה
ck(all("Secr3t!" not in b and "moshe@example.com" not in b and "d@example.com" not in b for b in bodies), "no secrets")
print("OK", n)

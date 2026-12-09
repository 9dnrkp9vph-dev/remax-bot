"""[CARE-REEL 10/12] אישור סרטון מתוך 'דורש טיפול' — POST /v2/api/social/video/decide.
python3 tests/social/test_video_decide_app.py"""
import os, sys, re, time
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from flask import Flask
import social_video as SV

fails = []
def check(c, m):
    print(("  ✓ " if c else "  ✗ ") + m)
    if not c: fails.append(m)

NOW = time.time()
REC = {"id": "v1", "property_key": "aa1", "status": "pending", "video_token": "TOK1", "trigger": "manual", "by_phone": "0509999999",
       "sent_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - 3600))}
CLAIMS, SPAWNED = [], []
class DB:
    def video_get(self, vid): return dict(REC) if vid == "v1" else None
    def video_claim(self, vid, frm, to, fields):
        CLAIMS.append((vid, frm, to, fields)); REC["status"] = to; return True
class St:
    def exists(self, t): return t == "TOK1"
SV._store = lambda: St()
SV._spawn = lambda fn: SPAWNED.append(fn)
SV._blocked_now = lambda G, t: False

SESS = [None]
ROWS = [{"מספר מודעה": "aa1", "סוכן 1": "אלעד לוי"}]
G = {"_web_auth": lambda: SESS[0], "_sbdb": DB(), "fetch_sheet_rows": lambda: ROWS, "fetch_sheet_rows_deal": lambda d: [],
     "_phones_for_name": lambda n: set(), "_last9": lambda p: re.sub(r"\D", "", str(p or ""))[-9:],
     "_scope_keys_phones": lambda role, name, ph, a=None, b=None: ({name}, set(ph), False),
     "_row_owned": lambda row, keys, ph: row.get("סוכן 1") in keys, "_display_name_for": lambda n, p: n,
     "_log_activity": lambda *a, **k: None, "fetch_agents_phones": lambda: {}, "_canon_key": lambda n: n, "DEV_PHONES": set()}
app = Flask(__name__); SV.register(app, G)
c = app.test_client()

SESS[0] = {"name": "רויטל גל", "role": "agent", "phone": "0501111111"}
r = c.post("/v2/api/social/video/decide", json={"id": "v1", "action": "pub"})
check(r.status_code == 403 and not CLAIMS, "סוכן אחר — אין הרשאה")
SESS[0] = {"name": "אלעד לוי", "role": "agent", "phone": "0502222222"}
j = c.post("/v2/api/social/video/decide", json={"id": "v1", "action": "pub"}).get_json()
check(j.get("ok") and j.get("status") == "approved", "הסוכן של הנכס מאשר — %s" % j)
check(CLAIMS and CLAIMS[0][1:3] == ("pending", "approved") and CLAIMS[0][3].get("decided_by") == "אלעד לוי", "מעבר pending→approved, נרשם מי אישר")
check(len(SPAWNED) == 1, "הפרסום מתחיל")
j = c.post("/v2/api/social/video/decide", json={"id": "v1", "action": "pub"}).get_json()
check(j.get("ok") and len(CLAIMS) == 1 and "כבר" in (j.get("msg") or ""), "אישור כפול — לא מפרסם שוב — %s" % j.get("msg"))
check(c.post("/v2/api/social/video/decide", json={"id": "zz", "action": "pub"}).status_code == 404, "סרטון לא קיים — 404")
print("FAIL" if fails else "OK"); sys.exit(1 if fails else 0)

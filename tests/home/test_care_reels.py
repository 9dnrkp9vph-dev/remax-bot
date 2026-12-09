"""[CARE-REEL 10/12] 'שלח סרטון ללקוח' ב'דורש טיפול' — ריל שעלה לנכס פעיל שלי, אחד לנכס, בעל הנכס מההחתמה.
python3 tests/home/test_care_reels.py"""
import os, sys, re, time
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
os.environ.setdefault("HOME_WARM", "0")
from flask import Flask
import effie_v2 as E
import social_video as SV
class _St:
    def exists(self, tok): return tok in ("READY1", "REND1")
SV._store = lambda: _St()

fails = []
def check(c, m):
    print(("  ✓ " if c else "  ✗ ") + m)
    if not c: fails.append(m)

NOW = time.time()
iso = lambda sec: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - sec))
ROWS = [{"מספר מודעה": "aa1", "סוכן 1": "נחמי זקס", "כתובת": "הגפן", "מספר בית": "5", "עיר / ישוב": "קרית ים"},
        {"מספר מודעה": "bb2", "סוכן 1": "רויטל גל", "כתובת": "התאנה", "מספר בית": "2", "עיר / ישוב": "קרית ים"},
        {"מספר מודעה": "cc3", "סוכן 1": "נחמי זקס", "כתובת": "ירד", "ירד מפרסום": "01/12/2026"},
        {"מספר מודעה": "dd4", "סוכן 1": "נחמי זקס", "כתובת": "בלי ריל"},
        {"מספר מודעה": "ee5", "סוכן 1": "נחמי זקס", "כתובת": "מוכן"},
        {"מספר מודעה": "ff6", "סוכן 1": "נחמי זקס", "כתובת": "ברינדור"}]
VIDS = [{"id": 9, "property_key": "aa1", "created_at": iso(3600), "ig_reel_permalink": "https://www.instagram.com/reel/NEW/"},
        {"id": 8, "property_key": "aa1", "created_at": iso(5 * 86400), "ig_reel_permalink": "https://www.instagram.com/reel/OLD/"},
        {"id": 7, "property_key": "bb2", "created_at": iso(3600), "fb_reel_permalink": "https://www.facebook.com/reel/1"},
        {"id": 6, "property_key": "cc3", "created_at": iso(3600), "ig_reel_permalink": "https://www.instagram.com/reel/X/"},
        {"id": 5, "property_key": "dd4", "created_at": iso(3600), "ig_reel_status": "failed"},
        {"id": 4, "property_key": "ee5", "created_at": iso(600), "status": "pending", "video_token": "READY1"},
        {"id": 3, "property_key": "ff6", "created_at": iso(600), "status": "rendering", "video_token": "REND1"}]
SIGS = [{"agent": "נחמי זקס", "client_name": "משה לוי", "phone": "0523333333", "address": "הגפן 5, קרית ים",
         "deal_type": "OWNER_EXCLUSIVE", "received_at": "a"},
        {"agent": "נחמי זקס", "client_name": "קונה", "phone": "0524444444", "address": "הגפן 5",
         "deal_type": "BUYER_VIEW", "received_at": "b"}]

class SBDB:
    def video_recent(self, days): return list(VIDS)
    def enabled(self): return False

class AutoG(dict):
    def __missing__(self, k): return lambda *a, **kw: None

CFG = {}
sess = {"name": "נחמי זקס", "role": "agent", "phone": "0501111111"}
G = AutoG(log=None, _web_auth=lambda: sess, _fetch_manual_buyers=lambda: [], _sbdb=SBDB(),
          _canon_key=lambda n: " ".join(str(n or "").split()), _last9=lambda p: re.sub(r"\D", "", str(p or ""))[-9:],
          _phones_for_name=lambda n: set(), _display_name_for=lambda n, p: n, _nb_statuses=lambda: {},
          get_signings=lambda *a: SIGS, _excl_epoch=lambda s: {"a": NOW - 86400, "b": NOW}.get(s, 0),
          fetch_sheet_rows=lambda: ROWS, fetch_sheet_rows_deal=lambda d: [],
          _sign_addr_key=lambda s: re.sub(r"[^א-ת0-9a-z]", "", str(s or "").lower()),
          _crm_ai_rows=lambda: [], _is_dev=lambda p: False, _canon_agent_name=lambda n: n,
          _config_mutate=lambda fn: fn(CFG), _load_config=lambda: dict(CFG))
app = Flask(__name__); E.register(app, G)
G["_crm_ai_rows"] = lambda: []
c = app.test_client()
reels = [i for i in c.get("/v2/api/home/care").get_json()["items"] if i["kind"] == "reel"]
check(sorted(r["pk"] for r in reels) == ["aa1", "ee5"], "נכס פעיל שלי: ריל שעלה + סרטון מוכן (לא ברינדור, לא של אחר) — %s" % [r["pk"] for r in reels])
rd = [x for x in reels if x["pk"] == "ee5"]
check(rd and rd[0]["link"] == "" and rd[0]["file"] == "/v2/social/vid/READY1.mp4?dl=1", "[10/12] מוכן ועוד לא פורסם — הורדה בלי קישור")
r = ([x for x in reels if x["pk"] == "aa1"] or [{}])[0]
check(r.get("link") == "https://www.instagram.com/reel/NEW/", "הריל האחרון של הנכס")
check("owner" not in r and "phone" not in r, "[10/12] בלי חיפוש בעל הנכס — הסוכן בוחר איש קשר")
check(r.get("file") == "", "הקובץ כבר לא על השרת — בלי הורדה")
check(r.get("addr") == "הגפן 5, קרית ים" and r.get("key") == "v:9", "כתובת ומפתח להסרה")
# ה-CRM (בלי reel_ok) — בלי רילסים
crm = G["_care_collect"](lambda st: True, lambda a: True, lambda b: True, lambda a, n: True, lambda d: True)
check(not [i for i in crm if i["kind"] == "reel"], "ה-CRM לא מקבל רילסים")
print("FAIL" if fails else "OK"); sys.exit(1 if fails else 0)

# tests/crm/test_site_leads_api.py — /v2/crm/leads: הראוט האמיתי מעל קונפיג/יומן/קונים מזויפים
import os, sys, warnings; warnings.filterwarnings("ignore")
os.environ.setdefault("WARMUP_ON_BOOT", "0"); os.environ.setdefault("CLAUDE_API_KEY", "dummy-test"); os.environ.setdefault("DEALS_SYNC", "0")
os.environ["CRM_ALLOW_APP_TOKEN"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
n = 0
def ck(c, m):
    global n; assert c, m; n += 1
import time
import app as A
A._web_auth = lambda: {"phone": "505709865", "name": "אייל", "role": "admin"}
A._is_dev = lambda p: True
NOW = time.time()
class SB:
    def enabled(s): return True
    def crm_overrides_fetch(s, m): return {}
    def fetch_activity_actions(s, t0, prefixes):
        assert prefixes == ["פנייה מהאתר — "]
        return [{"ts": NOW - 86400 * 9, "action": "פנייה מהאתר — צור קשר", "detail": "אמיר אביבי · /צור-קשר"}]
A._sbdb = SB()
_lc = A._load_config
A._load_config = lambda: dict(_lc() or {}, v2_site_forms=[{"ts": NOW - 60, "kind": "value",
    "fields": {"office": "פמילי ביאליק", "name": "דנה", "phone": "0541234567", "address": "הנרקיס 5", "city": "קרית אתא"}}])
A._fetch_manual_buyers = lambda: [{"row": 7, "name": "רון", "phone": "0501112222", "agent": "אייל שמול",
                                   "date": "01/12/2026 10:00", "search": "3 חדרים", "summary": "ליד מהאתר · home"}]
c = A.app.test_client()
m = c.get("/v2/api/crm/leads/meta").get_json()
ck(m["ok"] and m["title"] == "לידים מהאתר" and m["counts"]["all"] == 3 and m["counts"]["value"] == 1 and m["counts"]["ai"] == 1, m)
l = c.get("/v2/api/crm/leads/list").get_json()
ck(l["total"] == 3 and l["rows"][0]["name"] == "דנה" and l["rows"][0]["office"] == "פמילי ביאליק", l["rows"][:1])
ck(c.get("/v2/crm/leads").status_code == 200, "page")
ck("0541234567" in c.get("/v2/api/crm/leads/export").get_data(as_text=True), "export")
ck(c.post("/v2/api/crm/leads/record", json={"fields": {}}).status_code == 400, "read only")
print("site_leads_api OK", n)

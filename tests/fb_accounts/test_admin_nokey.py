# tests/fb_accounts/test_admin_nokey.py — תיקון ביקורת 5: בלי FB_CRED_KEY — שיוך וגיבוי עובדים, רק האישור חסום
import os, sys, re, json, subprocess, tempfile, warnings; warnings.filterwarnings("ignore")
TMP = tempfile.mkdtemp(prefix="fbnokey_")
os.environ["MAP_CACHE_DIR"] = TMP
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ.pop("FB_CRED_KEY", None)
os.environ.pop("FB_BOT_WAKE_URL", None)
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import app as A
A._web_auth = lambda: {"phone": "0509999999", "name": "אייל", "role": "admin"}
A._is_dev = lambda p: True
A._quiet_hours = lambda: False
A._log_activity = lambda *a, **k: None
A.send_text = lambda to, text: True
A._fb_wake = lambda reason, account: None
A._agent_vphones9 = lambda: set()
PH = {"נדב": ["0541234567"], "רון לוי": ["0547654321"]}
A._phones_for_name = lambda name: list(PH.get(" ".join(str(name).split()), []))
class DB:
    def fb_posts_recent(self, days): return [{"account": "nadav", "ts": "2026-12-05T10:00:00+00:00"}]
A._sbdb = DB()
c = A.app.test_client()

# צד שרת: בלי מפתח — רק קליטת הקוד לא זמינה; בקשה, אישור, שיוך ומתגים עובדים
j = c.get("/v2/api/admin/fb").get_json()
ck(j["ok"] and j["enabled"] is True and j["code_enabled"] is False and any(u["account"] == "nadav" for u in j["unlinked"]), j)
A._web_auth = lambda: {"phone": "0548888888", "name": "רוני", "role": "agent"}
r = c.post("/v2/api/me/fb", json={"consent": True})
ck(r.status_code == 200 and r.get_json()["rec"]["status"] == "pending_approval", r.get_json())
A._web_auth = lambda: {"phone": "0509999999", "name": "אייל", "role": "admin"}
r = c.post("/v2/api/admin/fb/approve", json={"agent9": "548888888"})
ck(r.status_code == 200 and r.get_json()["rec"]["status"] == "approved", ("approve without key", r.get_json()))
r = c.post("/v2/api/admin/fb/disconnect", json={"agent9": "548888888"})
ck(r.status_code == 200, r.get_json())
r = c.post("/v2/api/admin/fb/link", json={"account": "nadav", "agent": "נדב"})
ck(r.status_code == 200 and r.get_json()["ok"] and r.get_json()["rec"]["status"] == "connected", r.get_json())
r = c.post("/v2/api/admin/fb/fallback", json={"agent": "רון לוי", "on": True})
ck(r.status_code == 200 and r.get_json()["ok"] and r.get_json()["rec"]["fallback"] is True, r.get_json())

# צד לקוח: בלי מפתח — הכל זמין כולל "אשר"; רק הערה שקליטת קודים לא זמינה
import effie_v2 as E
m = re.search(r"/\* \[FB-ADM\] \*/(.*?)/\* \[/FB-ADM\] \*/", E.V2_ADMIN_HTML, re.S)
ck(m, "FB-ADM markers")
js = r"""
function esc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){
  return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
function el(id){ return {style:{}}; }
function toast(){}
function POST(){ return Promise.resolve({}); }
function GET(){ return Promise.resolve({}); }
""" + m.group(1) + r"""
var J = {ok:true, enabled:true, code_enabled:false, active:0, warn:false,
  pending:[{agent9:'501111111', agent:'דנה', status:'pending_approval', requested_ts: 1764990000}],
  agents:[{agent9:'501111111', agent:'דנה', status:'pending_approval'},
          {agent9:'503333333', agent:'רון לוי', status:'none', fallback:true}],
  unlinked:[{account:'eli', status:null, profile_name:''}]};
console.log(JSON.stringify({h: fbAdmRender(J, ['רון לוי', 'מיכל אבן'])}));
"""
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
    f.write(js)
p = subprocess.run(["node", f.name], capture_output=True, text=True)
ck(p.returncode == 0, p.stderr[:800])
h = json.loads(p.stdout)["h"]
ck("FB_CRED_KEY" in h and "קוד" in h and "לא זמינה" in h, "note about missing key — codes only")
ck("גיבוי מהחשבון של אייל" in h and "fbAdmFallback(" in h and "מיכל אבן" in h, "agents + fallback shown")
ck("מפתחות לא משויכים" in h and "fbAdmLink(" in h and "שייך" in h, "link section shown")
ck("fbAdmAct('approve'" in h, "approve available without key")
ck("fbAdmAct('reject'" in h, "reject still available")
print("OK", n)

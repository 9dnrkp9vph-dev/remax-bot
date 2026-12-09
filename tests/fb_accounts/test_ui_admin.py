# tests/fb_accounts/test_ui_admin.py — Task 8: כרטיס "חשבונות פייסבוק לבוט" במסך הניהול (V2_ADMIN_HTML)
import os, sys, re, json, subprocess, tempfile, warnings; warnings.filterwarnings("ignore")
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ.setdefault("MAP_CACHE_DIR", tempfile.mkdtemp(prefix="fbadm_"))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import app as A
c = A.app.test_client()
r = c.get("/v2/admin")
ck(r.status_code == 200, r.status_code)
html = r.get_data(as_text=True)
for m in ("fbAdmCard", "/v2/api/admin/fb", "/v2/api/admin/fb/approve", "/v2/api/admin/fb/reject",
          "/v2/api/admin/fb/disconnect", "/v2/api/admin/fb/fallback", "/v2/api/admin/fb/link",
          "חשבונות פייסבוק לבוט", "fbAdmLoad()"):
    ck(m in html, m)
ck(re.search(r'id="fbAdmCard"[^>]*display:none', html), "card hidden by default")
for i, sc in enumerate(s for s in re.findall(r"<script>(.*?)</script>", html, re.S) if s.strip()):
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(sc)
    p = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
    ck(p.returncode == 0, (i, p.stderr[:400]))

# התנהגות: fbAdmRender (הפונקציות האמיתיות בין הסמנים)
import effie_v2 as E
m = re.search(r"/\* \[FB-ADM\] \*/(.*?)/\* \[/FB-ADM\] \*/", E.V2_ADMIN_HTML, re.S)
ck(m, "FB-ADM markers")
js = r"""
function esc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){
  return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
var POSTS = [], TOASTS = [], CARD = {style:{display:'none'}, innerHTML:''};
function el(id){ return CARD; }
function toast(t){ TOASTS.push(t); }
function POST(u, d){ POSTS.push([u, d]); return Promise.resolve({ok:false, reason:'state'}); }
var GETS = {};
function GET(u){ return Promise.resolve(GETS[u]); }
function confirm(){ return true; }
""" + m.group(1) + r"""
var out = {};
var J = {ok:true, enabled:true, code_enabled:true, active:1, warn:false,
  pending:[{agent9:'501111111', agent:'דנה <x>', account:'a501111111', status:'pending_approval',
            login_masked:'d***@example.com', requested_ts: 1764990000}],
  agents:[{agent9:'501111111', agent:'דנה <x>', account:'a501111111', status:'pending_approval', login_masked:'d***@example.com'},
          {agent9:'502222222', agent:'יוסי כהן', account:'a502222222', status:'connected', profile_name:'Yossi K',
           last_post_ts: 1764990000, fallback:false},
          {agent9:'503333333', agent:'רון לוי', account:'a503333333', status:'none', fallback:true, active:false}],
  unlinked:[{account:'eli', status:'connected', profile_name:'Eli P'}, {account:'eyal', status:null, profile_name:''}]};
var AG = ['דנה <x>', 'יוסי  כהן', 'רון לוי', 'מיכל אבן'];
out.warn = fbAdmRender({ok:true, enabled:true, active:11, warn:true, pending:[], agents:[], unlinked:[]}, []);
out.off = fbAdmRender({ok:true, enabled:true, code_enabled:false, active:0, warn:false, pending:[], agents:[], unlinked:[]}, []);
out.on = fbAdmRender({ok:true, enabled:true, code_enabled:true, active:0, warn:false, pending:[], agents:[], unlinked:[]}, []);
out.main = fbAdmRender(J, AG);
out.many = fbAdmRender({ok:true, active:0, pending:[], agents:[], unlinked:[]}, ['א1','א2','א3','א4','א5','א6','א7','א8','א9']);
out.main = fbAdmRender(J, AG);
out.rows = FBADM.rows.map(function(x){ return [x.name, x.agent9 || '', x.status || '']; });
fbAdmFallback(1, true);   /* יוסי — מחובר: לא נשלח */
fbAdmFallback(2, false);  /* רון — יש רשומה: agent9 */
var mi = -1; FBADM.rows.forEach(function(x, i){ if (x.name === 'מיכל אבן') mi = i; });
fbAdmFallback(mi, true);  /* מיכל — בלי רשומה: agent */
out.posts = POSTS.slice();
/* שיוך מפתח חדש בטקסט חופשי */
var KEYF = {value:''}, KEYS = {value:''};
var _el0 = el; el = function(id){ return id === 'fbAdmKey' ? KEYF : id === 'fbAdmKeySel' ? KEYS : CARD; };
var nPost = POSTS.length;
KEYF.value = 'Re vital'; KEYS.value = 'מיכל אבן'; fbAdmLinkKey();
KEYF.value = ' Revital '; KEYS.value = ''; fbAdmLinkKey();
KEYF.value = ' Revital '; KEYS.value = 'מיכל אבן'; fbAdmLinkKey();
out.kposts = POSTS.slice(nPost);
el = _el0;
POSTS.length = 0;
fbAdmActive(1, false);   /* יוסי — agent9 */
fbAdmActive(mi, false);  /* מיכל — בלי רשומה: לפי שם */
out.aposts = POSTS.slice();
Promise.resolve().then(function(){ return new Promise(function(r){ setTimeout(r, 10); }); }).then(function(){
  out.toasts = TOASTS.slice();
  /* 403 → הכרטיס נשאר מוסתר */
  GETS['/v2/api/admin/fb'] = {ok:false, reason:'forbidden'}; GETS['/api/agents'] = {ok:true, agents:[]};
  CARD.style.display = 'none';
  return fbAdmLoad();
}).then(function(){
  out.hidden403 = CARD.style.display;
  GETS['/v2/api/admin/fb'] = J; GETS['/api/agents'] = {ok:true, agents:[{name:'מיכל אבן'}]};
  return fbAdmLoad();
}).then(function(){
  out.shown = CARD.style.display;
  console.log(JSON.stringify(out));
});
"""
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
    f.write(js)
p = subprocess.run(["node", f.name], capture_output=True, text=True)
ck(p.returncode == 0, p.stderr[:800])
o = json.loads(p.stdout)
mn = o["main"]
ck("1 חשבונות פעילים" in mn, "active count")
ck("סיכון לחסימה" not in mn and "סיכון לחסימה" in o["warn"] and "#F6EEDB" in o["warn"], "warn")
ck("ממתינים לאישור" in mn and "ביקש 06/12/2025" in mn and "אשר" in mn and "דחה" in mn and "#2E6BD6" in mn, "pending")
ck("d***@example.com" not in mn and "login_masked" not in m.group(1), "no masked login in the admin card")
ck("<x>" not in mn and "&lt;x&gt;" in mn, "escaped")
ck("Yossi K" in mn and "מחובר — מתפרסם מהחשבון שלו" in mn and "גיבוי מהחשבון של אייל" in mn, "agent row")
ck("#FBEDED" in mn and "42px" in mn, "trash")
ck("נראה בפרסומים" in mn and "Eli P" in mn and "שייך" in mn and "מיכל אבן" in mn, "unlinked")
ck("FB_CRED_KEY" in o["off"] and "קוד" in o["off"] and "FB_CRED_KEY" not in o["on"], o["off"])
names = [x[0] for x in o["rows"]]
ck(names.count("יוסי כהן") + names.count("יוסי  כהן") == 1 and "מיכל אבן" in names and len(names) == 4, o["rows"])
ck([x for x in o["rows"] if x[0] == "מיכל אבן"][0][1] == "", "michal no record")
ck(o["posts"] == [["/v2/api/admin/fb/fallback", {"agent9": "503333333", "on": False}],
                  ["/v2/api/admin/fb/fallback", {"agent": "מיכל אבן", "on": True}]], o["posts"])
ck(mn.count("מפרסם מהחשבון של אייל, שעצור כרגע") == 1 and "#8B8F99" in mn, "[FB-ADM-COMPACT] fallback note only where backup is on")
ck("הצג את כולם" not in mn and "סוכנים · 4" in mn, "4 rows — no 'show all'")
ck("הצג את כולם (9)" in o["many"] and o["many"].count("fbAdmActive(") == 6, "9 rows → 6 shown + show all")
ck("פעיל בבוט" in mn and mn.count("fbAdmActive(") == 4, "active switch per agent row")
ck("כבוי — הבוט לא מתחבר ולא משכפל לו פוסטים" in mn, "inactive note for רון")
ck(o["aposts"] == [["/v2/api/admin/fb/active", {"agent9": "502222222", "on": False}],
                   ["/v2/api/admin/fb/active", {"agent": "מיכל אבן", "on": False}]], o["aposts"])
ck("/v2/api/admin/fb/active" in html, "active route in page")
ck("שיוך מפתח חדש" in mn and 'id="fbAdmKey"' in mn and 'id="fbAdmKeySel"' in mn and "fbAdmLinkKey()" in mn, "free-text key section")
ck(o["kposts"] == [["/v2/api/admin/fb/link", {"account": "revital", "agent": "מיכל אבן"}]], o["kposts"])
ck(any("2–20" in t for t in o["toasts"]) and any("בחר סוכן" in t for t in o["toasts"]), o["toasts"])
ck(any("משויך" in t or "לא ניתן" in t for t in o["toasts"]), o["toasts"])
ck(o["hidden403"] == "none" and o["shown"] != "none", (o["hidden403"], o["shown"]))
print("OK", n)

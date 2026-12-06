# tests/fb_accounts/test_ui_me.py — Task 7: כרטיס "חיבור פייסבוק לפרסום אוטומטי" באזור האישי (v2Me, V2_BOOST)
import os, sys, re, json, subprocess, tempfile, warnings; warnings.filterwarnings("ignore")
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ.setdefault("MAP_CACHE_DIR", tempfile.mkdtemp(prefix="fbui_"))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import app as A
c = A.app.test_client()

def scripts(html):
    return [s for s in re.findall(r"<script>(.*?)</script>", html, re.S) if s.strip()]

for path in ("/v2/home", "/v2/buyers"):
    r = c.get(path)
    ck(r.status_code == 200, (path, r.status_code))
    html = r.get_data(as_text=True)
    for m in ("v2meFbBox", "v2FbSubmit", "v2FbCode", "v2FbDevice", "v2FbDisconnect", "v2FbLoad", "v2FbRender",
              "one-time-code", "me=fb", "חיבור פייסבוק לפרסום אוטומטי", "בקש חיבור", "#FBEDED"):
        ck(m in html, (path, m))
    for m in ("v2fbPw", "v2fbLogin", 'autocomplete="current-password"', 'type="password"'):
        ck(m not in html, (path, "password field still served", m))
    for i, sc in enumerate(scripts(html)):
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
            f.write(sc)
        p = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
        ck(p.returncode == 0, (path, i, p.stderr[:400]))

# התנהגות: v2FbRender בכל מצב (הפונקציות האמיתיות מתוך V2_BOOST, בין הסמנים)
import effie_v2 as E
m = re.search(r"/\* \[FB-ME\] \*/(.*?)/\* \[/FB-ME\] \*/", E.V2_BOOST, re.S)
ck(m, "FB-ME block markers")
js = m.group(1) + r"""
var out = {};
function R(j){ return v2FbRender(j); }
out.none = R({ok:true, enabled:true, code_enabled:true, rec:{status:'none'}});
out.pending = R({ok:true, enabled:true, code_enabled:true, rec:{status:'pending_approval', requested_ts: 1764990000}});
out.codeOff = R({ok:true, enabled:true, code_enabled:false, rec:{status:'needs_code', code_wait_ts: Date.now()/1000}});
out.approved = R({ok:true, enabled:true, rec:{status:'approved'}});
out.code = R({ok:true, enabled:true, rec:{status:'needs_code', message:'<b>קוד שגוי</b>', updated_ts: Date.now()/1000}});
out.device = R({ok:true, enabled:true, rec:{status:'needs_device'}});
out.codeDetail = R({ok:true, enabled:true, code_enabled:true, rec:{status:'needs_code', detail:'<i>SMS</i> ל-89', code_wait_ts: Date.now()/1000}});
out.deviceDetail = R({ok:true, enabled:true, rec:{status:'needs_device', detail:'לחץ על <b>47</b>'}});
out.why = V2FB_WHY.bad_code;
out.codeRe = [/^\d{6,8}$/.source === V2FB_CODE_RE.source, V2FB_CODE_RE.test('12345'), V2FB_CODE_RE.test('123456'), V2FB_CODE_RE.test('12345678')];
out.conn = R({ok:true, enabled:true, rec:{status:'connected', profile_name:'Nadav R', groups_pending:true},
              recent:[{ts:'2026-12-01T10:00:00+00:00', platform:'group', target:'12345'},
                      {ts:'2026-12-02T10:00:00+00:00', platform:'marketplace', target:'marketplace'}]});
out.connOff = R({ok:true, enabled:true, rec:{status:'connected', active:false}, recent:[]});
out.retry = R({ok:true, enabled:true, rec:{status:'error', message:'לא הוזן קוד אימות בזמן — נסה שוב', can_retry:true}});
out.apprOff = R({ok:true, enabled:true, rec:{status:'approved', active:false}});
out.codeOff2 = R({ok:true, enabled:true, code_enabled:true, rec:{status:'needs_code', active:false, code_wait_ts: Date.now()/1000}});
out.devOff = R({ok:true, enabled:true, rec:{status:'needs_device', active:false}});
out.paused = R({ok:true, enabled:true, rec:{status:'paused', paused_until:'2026-12-09T08:00:00+00:00'}});
out.error = R({ok:true, enabled:true, rec:{status:'error', message:'סיסמה שגויה'}});
out.dis = R({ok:true, enabled:true, rec:{status:'disconnecting'}});
out.poll = ['none','pending_approval','approved','needs_code','needs_device','connected','paused','error','disconnecting']
  .filter(function(s){ return v2FbPolls(s); });
console.log(JSON.stringify(out));
"""
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
    f.write(js)
p = subprocess.run(["node", f.name], capture_output=True, text=True)
ck(p.returncode == 0, p.stderr[:600])
o = json.loads(p.stdout)
ck("לא מחובר" in o["none"] and "v2fbConsent" in o["none"] and "בקש חיבור" in o["none"] and "#2E6BD6" in o["none"]
   and "<input" in o["none"] and o["none"].count("<input") == 1 and "טופס המאובטח" in o["none"], o["none"])
ck("ממתין לאישור המשרד" in o["pending"] and "<input" not in o["pending"], o["pending"])
ck("אושר" in o["approved"] and "טופס המאובטח" in o["approved"] and "אייל ישלח" in o["approved"]
   and "לא באפי" in o["approved"] and "<input" not in o["approved"], o["approved"])
ck("v2fbCode" not in o["codeOff"] and "לא זמינה" in o["codeOff"], o["codeOff"])
ck('autocomplete="one-time-code"' in o["code"] and 'inputmode="numeric"' in o["code"] and "שלח קוד" in o["code"]
   and "v2fbTimer" in o["code"] and "<b>" not in o["code"] and "&lt;b&gt;" in o["code"], o["code"])
ck("&lt;i&gt;SMS&lt;/i&gt; ל-89" in o["codeDetail"] and "<i>" not in o["codeDetail"], o["codeDetail"])
ck("לחץ על &lt;b&gt;47&lt;/b&gt;" in o["deviceDetail"] and "<b>47" not in o["deviceDetail"], o["deviceDetail"])
ck("6–8" in o["why"] and o["codeRe"] == [True, False, True, True], (o["why"], o["codeRe"]))
ck("אשר את הכניסה בטלפון שלך" in o["device"] and "אישרתי" in o["device"], o["device"])
ck("מחובר ופעיל" in o["conn"] and "Nadav R" in o["conn"] and "מחכה לאישור מנהלי הקבוצות" in o["conn"]
   and "מרקטפלייס" in o["conn"] and "קבוצה" in o["conn"] and "#FBEDED" in o["conn"] and "42px" in o["conn"]
   and "v2FbDisconnect" in o["conn"], o["conn"])
ck("הפרסום כבוי כרגע" in o["connOff"] and "מחובר ופעיל" not in o["connOff"] and "הפרסום כבוי" not in o["conn"], o["connOff"])
ck("נסה שוב" in o["retry"] and "v2FbRetry()" in o["retry"] and "בקש חיבור" not in o["retry"] and "v2fbConsent" not in o["retry"], o["retry"])
ck("v2FbRetry()" not in o["error"], "plain error: new request")
for k in ("apprOff", "codeOff2", "devOff"):
    ck('הפרסום כבוי כרגע ע"י אייל' in o[k], (k, o[k]))
ck('ע"י אייל' not in o["approved"] and 'ע"י אייל' not in o["code"] and 'ע"י אייל' not in o["device"], "only when inactive")
ck("מושהה עד" in o["paused"] and "09/12" in o["paused"], o["paused"])
ck("סיסמה שגויה" in o["error"] and "בקש חיבור" in o["error"] and "v2fbConsent" in o["error"], o["error"])
ck("מנתק" in o["dis"], o["dis"])
ck(o["poll"] == ["approved", "needs_code", "needs_device", "disconnecting"], o["poll"])
# אין שדה סיסמה בכלל, ושום דבר לא נשמר בדפדפן
blk = m.group(1)
ck("localStorage.setItem" not in blk and "console.log" not in blk, "no persistence/logging")
ck("password" not in blk and "v2fbPw" not in blk, "no password anywhere in the card")
print("OK", n)

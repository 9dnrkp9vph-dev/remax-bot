# tests/fb_accounts/test_ui_me_cancel.py — תיקון ביקורת 3: ביטול באמצע החיבור + טקסט טיימר אמיתי
import os, sys, re, json, subprocess, tempfile
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import effie_v2 as E
m = re.search(r"/\* \[FB-ME\] \*/(.*?)/\* \[/FB-ME\] \*/", E.V2_BOOST, re.S)
ck(m, "FB-ME block")
js = m.group(1) + r"""
var out = {};
function R(j){ return v2FbRender(j); }
out.approved = R({ok:true, enabled:true, rec:{status:'approved'}});
out.code = R({ok:true, enabled:true, rec:{status:'needs_code', code_wait_ts: Date.now()/1000}});
out.device = R({ok:true, enabled:true, rec:{status:'needs_device'}});
out.endFresh = _v2fbEnd;
R({ok:true, enabled:true, rec:{status:'needs_code', code_wait_ts: Date.now()/1000 - 3600, updated_ts: Date.now()/1000}});
out.expired = v2FbClock();
/* קוד שהוקלד נשמר ברענון של אותה בקשה, ונמחק כשהבוט ביקש קוד חדש (code_wait_ts אחר) */
var CODE = null, BOX = {};
Object.defineProperty(BOX, 'innerHTML', {set: function(h){ this._h = h; CODE = h.indexOf('id="v2fbCode"') >= 0 ? {value: ''} : null; },
                                          get: function(){ return this._h; }});
var document = {getElementById: function(id){ return id === 'v2meFbBox' ? BOX : id === 'v2fbCode' ? CODE : null; }};
function setInterval(){ return 1; } function clearInterval(){}
var T0 = Date.now()/1000;
v2FbApply({ok:true, code_enabled:true, rec:{status:'needs_code', code_wait_ts: T0, detail:'SMS'}});
CODE.value = '123456';
v2FbApply({ok:true, code_enabled:true, rec:{status:'needs_code', code_wait_ts: T0, detail:'SMS', has_code:false, updated_ts: 5}});
out.keptSame = CODE.value;
v2FbApply({ok:true, code_enabled:true, rec:{status:'needs_code', code_wait_ts: T0 + 60, detail:'WhatsApp'}});
out.keptNew = CODE.value;
out.latest = BOX.innerHTML.indexOf('WhatsApp') >= 0 && BOX.innerHTML.indexOf('>SMS<') < 0;
console.log(JSON.stringify(out));
"""
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
    f.write(js)
p = subprocess.run(["node", f.name], capture_output=True, text=True)
ck(p.returncode == 0, p.stderr[:600])
o = json.loads(p.stdout)
for k in ("approved", "code", "device"):
    ck("v2FbDisconnect" in o[k] and "ביטול החיבור" in o[k] and "#FBEDED" in o[k], (k, o[k]))
ck(o["expired"] == "הזמן להזנת הקוד עבר", ("neutral between 10 and 12 minutes — the retry button comes with the error state", o["expired"]))
ck("פייסבוק תשלח קוד חדש" not in m.group(1), "no false promise")
ck(o["keptSame"] == "123456", ("typed code kept on refresh of the same request", o["keptSame"]))
ck(o["keptNew"] == "" and o["latest"] is True, ("new code request clears the typed code and shows only the latest detail", o))
print("OK", n)

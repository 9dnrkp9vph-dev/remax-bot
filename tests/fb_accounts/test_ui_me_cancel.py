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
console.log(JSON.stringify(out));
"""
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
    f.write(js)
p = subprocess.run(["node", f.name], capture_output=True, text=True)
ck(p.returncode == 0, p.stderr[:600])
o = json.loads(p.stdout)
for k in ("approved", "code", "device"):
    ck("v2FbDisconnect" in o[k] and "ביטול החיבור" in o[k] and "#FBEDED" in o[k], (k, o[k]))
ck("לא הוזן קוד בזמן" in o["expired"] and "בטל ונסה שוב" in o["expired"], o["expired"])
ck("פייסבוק תשלח קוד חדש" not in m.group(1), "no false promise")
print("OK", n)

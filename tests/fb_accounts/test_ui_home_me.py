# tests/fb_accounts/test_ui_home_me.py — תיקון ביקורת 1: כרטיס חיבור פייסבוק גם באזור האישי של מסך הבית (openMe)
import os, sys, re, subprocess, tempfile, warnings; warnings.filterwarnings("ignore")
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ.setdefault("MAP_CACHE_DIR", tempfile.mkdtemp(prefix="fbhome_"))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import app as A
html = A.app.test_client().get("/v2/home").get_data(as_text=True)
m = re.search(r"function openMe\(\)\{(.*?)\n\}\n", html, re.S)
ck(m, "openMe found")
body = m.group(1)
ck('id="v2meFbBox"' in body, "openMe has v2meFbBox")
ck("חיבור פייסבוק לפרסום אוטומטי" in body, "openMe has FB title")
ck(re.search(r"v2FbLoad\(TOK\)", body), "openMe calls v2FbLoad(TOK)")
cs = re.search(r"function closeSheet\(\)\{(.*?)\n\}\n", html, re.S)
ck(cs, "home closeSheet found")
ck("v2FbStop()" in cs.group(1) and "v2meFbBox" in cs.group(1), "closeSheet stops FB poll and removes box")
for i, sc in enumerate(s for s in re.findall(r"<script>(.*?)</script>", html, re.S) if s.strip()):
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(sc)
    p = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
    ck(p.returncode == 0, (i, p.stderr[:400]))
print("OK", n)

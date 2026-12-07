# tests/fb_accounts/test_ui_groups.py — [07/12 אייל] כרטיס הנכס: הקבוצות עברו מתחת למחיר אל "שיווק",
# שורה "קבוצות פייסבוק: N השבוע ›" שנפתחת לרשימת הקבוצות (שם · תאריך · חשבון · לפוסט/לקבוצה)
import os, sys, re, json, subprocess, tempfile, warnings; warnings.filterwarnings("ignore")
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ.setdefault("MAP_CACHE_DIR", tempfile.mkdtemp(prefix="fbgr_"))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import app as A
import effie_v2 as E
html = E.V2_PROPS_HTML

def fn(name):
    m = re.search(r"function " + name + r"\(.*?\n\}\n", html, re.S)
    ck(m, "missing " + name)
    return m.group(0)

# --- mineCard: לא מתחת למחיר, כן בתוך "שיווק" מתחת לשורת "פורסם" ---
mc = fn("mineCard")
price_area = mc[mc.index("propDate(p) ?"):mc.index("p.score != null")]
ck("fbrRow" not in price_area, "reach line still under the price")
ck(re.search(r"var fr = fbrRow\(p, o\)", mc) and re.search(r"var mk = o\.hotRow \+ \(socRow\(p, fr\) \|\| fr\)", mc), "fbr inside שיווק")

T = int(__import__("time").time()) - 3600
prog = "\n".join([fn("esc"), fn("socWhen"), fn("socOn"), fn("socRow"), fn("fbrDate"), fn("fbrList"), fn("fbrRow"), fn("fbrTog")]) + r"""
var MODE = 'mine', DEAL = '', SOC = {dev: true, user: true, mode: 'publish', items: {}, asked: {}, busy: {}};
var FBR = {items: {}, asked: {}, open: {}};
var T = %d;
FBR.items.K1 = {groups: 3, mp: 'https://www.facebook.com/marketplace/item/7"x', groups_list: [
  {name: '<img src=x onerror=alert(1)>', target: 'g1', ts: T, account: 'eli', account_label: 'אלי', url: 'https://www.facebook.com/groups/g1/posts/9', kind: 'post'},
  {name: '', target: '1234567890', ts: T, account: 'nadav', account_label: 'נדב', url: 'https://www.facebook.com/groups/1234567890', kind: 'group'},
  {name: 'רעה', target: 'g3', ts: T, account: 'eli', account_label: 'אלי', url: 'javascript:alert(1)', kind: 'post'},
  {name: 'סוגריים', target: "x(1)'y", ts: T, account: 'eli', account_label: 'אלי', url: 'https://www.facebook.com/groups/x%%281%%29%%27y', kind: 'group'}]};
FBR.items.K2 = {groups: 0, mp: 'https://www.facebook.com/marketplace/item/8', groups_list: []};
FBR.items.K3 = {groups: 0, mp: '', groups_list: []};
var out = {closed: fbrRow({id: 'K1'}, {}), mpOnly: fbrRow({id: 'K2'}, {}), none: fbrRow({id: 'K3'}, {}),
           missing: fbrRow({id: 'K9'}, {}), shtaf: fbrRow({id: 'K1'}, {shtaf: true})};
FBR.open.K1 = true; out.open = fbrRow({id: 'K1'}, {});
SOC.items.K1 = {last: {created_at: new Date().toISOString(), fb_status: 'ok', ig_status: 'ok'}, can: {fb: {ok: true}, ig: {ok: true}}};
out.soc = socRow({id: 'K1'}, out.closed);
out.socNoFr = socRow({id: 'K1'});
// fbrTog: פותח/סוגר בלי render, ושומר את המצב
FBR.open = {};
var list = {style: {display: 'none'}}, chev = {style: {}}, attrs = {'data-k': 'K1'};
var btn = {getAttribute: function(a){ return attrs[a]; }, setAttribute: function(a, v){ attrs[a] = v; },
           querySelector: function(){ return chev; }, parentNode: {nextElementSibling: list}};
fbrTog(btn); out.t1 = [list.style.display, !!FBR.open.K1, attrs['aria-expanded']];
fbrTog(btn); out.t2 = [list.style.display, !!FBR.open.K1, attrs['aria-expanded']];
console.log(JSON.stringify(out));
""" % T
r = subprocess.run(["node", "-e", prog], capture_output=True, text=True)
ck(r.returncode == 0, r.stderr[:800])
o = json.loads(r.stdout)
c, op = o["closed"], o["open"]
ck("קבוצות פייסבוק: 3 השבוע" in c and "›" in c, c)
ck("min-height:44px" in c and 'onclick="fbrTog(this)"' in c and 'data-k="K1"' in c and 'aria-expanded="false"' in c, c)
ck('display:none' in c and 'display:block' not in c, "closed by default")
ck('href="https://www.facebook.com/marketplace/item/7&quot;x"' in c and "#157A43" in c and "במרקטפלייס" in c, c)
ck('target="_blank" rel="noopener"' in c, c)
ck("פורסם ב-" not in c, "old under-price text gone")
ck('display:block' in op and 'aria-expanded="true"' in op, "open state kept across render")
ck("&lt;img src=x onerror=alert(1)&gt;" in op and "<img" not in op, "name escaped")
ck("קבוצה 567890" in op, "fallback name with short id")
ck("אלי" in op and "נדב" in op, "account labels")
dd = __import__("datetime").datetime.fromtimestamp(T).strftime("%d/%m")
ck(dd in op, (dd, op))
ck('href="https://www.facebook.com/groups/g1/posts/9"' in op and ">לפוסט<" in op, "post link")
ck('href="https://www.facebook.com/groups/1234567890"' in op and ">לקבוצה<" in op, "group link")
ck("javascript:" not in op and "רעה" in op, "javascript: url not rendered")
ck(op.count('target="_blank" rel="noopener"') == 4, op)   # מרקטפלייס + 3 קבוצות
ck(op.count(">לקבוצה<") == 2 and op.count(">לפוסט<") == 1, "label from server kind")   # [M1]
ck("encodeURIComponent" not in fn("fbrList"), "no client-side re-derivation")
ck("#2E6BD6" in op and "#5B6472" in op, "palette")
m = o["mpOnly"]
ck("במרקטפלייס" in m and "קבוצות פייסבוק" not in m and "fbrTog" not in m, m)
ck(o["none"] == "" and o["missing"] == "" and o["shtaf"] == "", o)
s = o["soc"]
ck(s.index("פורסם ") < s.index("קבוצות פייסבוק") < s.index("פרסם ברשתות"), s)   # מתחת לשורת "פורסם", לפני הכפתור
ck("קבוצות פייסבוק" not in o["socNoFr"], "socRow without fr unchanged")
ck(o["t1"] == ["block", True, "true"] and o["t2"] == ["none", False, "false"], (o["t1"], o["t2"]))
ck("open: {}" in html.split("var FBR = ")[1][:80], "FBR.open state")
# בלי אימוג'י בקוד החדש
new_js = fn("fbrRow") + fn("fbrList") + fn("fbrTog") + fn("fbrDate")
ck(not re.search("[\U0001F300-\U0001FAFF☀-➿]", new_js), "no emoji")
# כל הסקריפטים בדף עוברים node --check
for i, sc in enumerate(re.findall(r"<script>(.*?)</script>", html, re.S)):
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(sc)
    p = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
    ck(p.returncode == 0, (i, p.stderr[:400]))
print("OK", n)

# tests/fb_repost/test_ui.py — [08/12] הדף /v2/fbrepost "פרסום חוזר בקבוצות" + קישורים מהתפריט ומ"שיווק" בכרטיס הנכס
import os, sys, re, json, subprocess, tempfile, warnings; warnings.filterwarnings("ignore")
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
os.environ.setdefault("MAP_CACHE_DIR", tempfile.mkdtemp(prefix="fbrui_"))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import app as A
import effie_v2 as E
c = A.app.test_client()

r = c.get("/v2/fbrepost")
ck(r.status_code == 200, r.status_code)
html = r.get_data(as_text=True)
ck("<title>פרסום חוזר בקבוצות</title>" in html and "<nav" in html, "title + bottom nav")
ck('class="it on"' not in E.V2_FBREPOST_HTML and "class=\"it act\"" not in E.V2_FBREPOST_HTML, "no tab raised")
for m in ("/v2/api/fbrepost/list", "/v2/api/fbrepost/request", "/v2/api/fbrepost/cancel", "Heebo", 'dir="rtl"'):
    ck(m in html, m)
for i, sc in enumerate(s for s in re.findall(r"<script>(.*?)</script>", html, re.S) if s.strip()):
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(sc)
    p = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
    ck(p.returncode == 0, (i, p.stderr[:400]))
# בלי אימוג'י, צבעים מהפלטה בלבד
page = E.V2_FBREPOST_HTML
ck(not re.search("[\U0001F300-\U0001FAFF☀-➿]", page), "emoji in page")
for col in set(x.upper() for x in re.findall(r"#[0-9A-Fa-f]{6}\b", page)):
    ck(col in {"#F2EFE7", "#1E3A5F", "#2E6BD6", "#C29435", "#E4C56B", "#1FAF5E", "#C24040", "#F6EEDB", "#EAF0FA",
               "#E7F7EE", "#FBEDED", "#F0EDE3", "#8B8F99", "#5B6472", "#E9E4D8", "#DCD6C8", "#FFFFFF", "#6E7683",
               "#7A5E1C", "#6B7280", "#EBE8DD", "#D8AC4E", "#EED9A0", "#F7F5EE", "#E2DDD0"}, col)

# --- התנהגות: הרינדור הטהור בין הסמנים ---
m = re.search(r"/\* \[FBR\] \*/(.*?)/\* \[/FBR\] \*/", page, re.S)
ck(m, "FBR markers")
ITEMS = [
    {"property_key": "K1", "fb_url": "https://www.facebook.com/p/1", "suggested_account": "eli", "street": "<img src=x onerror=alert(1)>",
     "city": "חיפה", "agent": "נדב", "last_round_at": "2026-12-01T10:00:00Z", "last_round_groups": 7, "blocked_reason": "", "request": None},
    {"property_key": "K2", "fb_url": "", "suggested_account": "gone", "street": "הזית 3", "city": "חיפה", "agent": "דנה",
     "last_round_at": "", "last_round_groups": 0, "blocked_reason": "", "request":
     {"mode": "queue", "account": "eli", "account_label": "דנה <b>", "approved_by": "אייל \"ה\"", "approved_at": "", "mine": False}},
    {"property_key": "K3", "fb_url": "", "suggested_account": "", "street": "הגפן 1", "city": "", "agent": "רפי",
     "last_round_at": "", "last_round_groups": 0, "blocked_reason": "<i>החשבון מושהה</i>", "request":
     {"mode": "now", "account": "eli", "account_label": "דנה", "approved_by": "מיכל", "approved_at": "", "mine": False, "held": "blocked"}},
    {"property_key": "K'4", "fb_url": "", "suggested_account": "", "street": "רחוב", "city": "עיר", "agent": "גל",
     "last_round_at": "", "last_round_groups": 1, "blocked_reason": "פורסם השבוע", "request": None},
    {"property_key": "K5", "fb_url": "", "suggested_account": "", "street": "פג 1", "city": "", "agent": "גל", "last_round_at": "",
     "last_round_groups": 0, "blocked_reason": "", "request": {"mode": "queue", "account": "eli", "account_label": "דנה",
     "approved_by": "גל", "approved_at": "", "mine": True, "held": "expired"}},
    {"property_key": "K6", "fb_url": "", "suggested_account": "", "street": "ירד 2", "city": "", "agent": "גל", "last_round_at": "",
     "last_round_groups": 0, "blocked_reason": "", "gone": True, "request": {"mode": "queue", "account": "eli", "account_label": "דנה",
     "approved_by": "גל", "approved_at": "", "mine": True, "held": "gone"}}]
ACC = [{"account": "a541111111", "label": "נדב"}, {"account": "eli", "label": "דנה"}, {"account": "yarin", "label": "Yarin"}]
prog = m.group(1) + r"""
var out = {};
var items = %s, acc = %s;
out.admin = fbrListHtml({ok:true, can_now:true, accounts:acc, items:items, queue_ts: Date.now()/1000, stale:false}, '');
out.agent = fbrListHtml({ok:true, can_now:false, accounts:acc, own_accounts:['a541111111'], items:items, queue_ts: Date.now()/1000, stale:false}, '');
out.search = fbrListHtml({ok:true, can_now:true, accounts:acc, items:items, queue_ts: 1}, 'הזית');
out.searchAgent = fbrListHtml({ok:true, can_now:true, accounts:acc, items:items, queue_ts: 1}, 'רפי');
out.empty = fbrListHtml({ok:true, can_now:true, accounts:acc, items:[], queue_ts: Date.now()/1000}, '');
out.never = fbrListHtml({ok:true, can_now:true, accounts:acc, items:[], queue_ts: null}, '');
out.noMatch = fbrListHtml({ok:true, can_now:true, accounts:acc, items:items, queue_ts: 1}, 'zzz');
out.stale = fbrStaleNote({stale:true, queue_ts: 1796716800});
out.fresh = fbrStaleNote({stale:false, queue_ts: 1796716800});
out.why = [fbrWhy('blocked'), fbrWhy('bad_account'), fbrWhy('exists'), fbrWhy('forbidden'), fbrWhy('zzz')];
console.log(JSON.stringify(out));
""" % (json.dumps(ITEMS, ensure_ascii=False), json.dumps(ACC, ensure_ascii=False))
r = subprocess.run(["node", "-e", prog], capture_output=True, text=True)
ck(r.returncode == 0, r.stderr[:800])
o = json.loads(r.stdout)
a, g = o["admin"], o["agent"]
# כפתורים לפי תפקיד: לסוכן אין "לפרסם עכשיו"
ck(a.count("לפרסם עכשיו") == 2 and a.count("להכניס לתור") == 2, a)
ck("לפרסם עכשיו" not in g and g.count("להכניס לתור") == 2, g)
# בריחה
ck("&lt;img src=x onerror=alert(1)&gt;" in a and "<img src=x" not in a, "street escaped")
ck("דנה &lt;b&gt;" in a and "&lt;i&gt;החשבון מושהה&lt;/i&gt;" in a and "אייל &quot;ה&quot;" in a, "escaped fields")
ck("K&#39;4" in a and "K'4" not in a, "key escaped in attributes")
# שורת פרסום אחרון, עיר · סוכן
ck("פורסם לאחרונה 01/12 · 7 קבוצות" in a and "חיפה · נדב" in a, a)
# בקשה פתוחה: צ'יפ + חשבון + מי ביקש + בטל
ck("בתור" in a and "עכשיו" in a and "ביקש/ה: מיכל" in a and a.count(">בטל<") == 4, a)
# [I1] סיבה שהבקשה לא נשלחת לבוט: פג / ירד מהרשימה / חסום — והביטול נשאר
k5 = a[a.index("פג 1"):a.index("ירד 2")]
ck("לא נשלחת לבוט: פג תוקף" in k5 and ">בטל<" in k5, k5)
ck("לא נשלחת לבוט: כבר לא ברשימה של הבוט" in a[a.index("ירד 2"):], a)
ck("לא נשלחת לבוט: &lt;i&gt;החשבון מושהה&lt;/i&gt;" in a, "blocked held")
k2 = a[a.index("K2"):a.index("K3")]
ck("לא נשלחת לבוט" not in k2, "active request has no held note")
# חסום: מעומעם, כפתורים מושבתים, הסיבה מוצגת; ביטול בקשה קיימת עדיין אפשרי
ck("פורסם השבוע" in a and "disabled" in a and "fbr dim" in a, a)
k4 = a[a.index("K&#39;4"):]
ck("disabled" in k4.split("</select>")[0] + k4, "blocked K4 disabled")
# בחירת חשבון: ברירת המחדל = suggested_account כשהוא ברשימה
k1 = a[:a.index("K2")]
ck('<option value="eli" selected>' in k1, k1)
ck('<option value="gone"' not in a, "unknown suggested not offered")
# [ביקורת] לסוכן — רק החשבון המוצע לנכס + החשבונות שלו; למנהל — כולם
gk1 = g[:g.index("K2")]
ck('value="eli" selected' in gk1 and 'value="a541111111"' in gk1 and 'value="yarin"' not in gk1, gk1)
ck('value="yarin"' in k1, "admin sees all accounts")
# חיפוש לפי רחוב / סוכן
ck("הזית 3" in o["search"] and "הגפן 1" not in o["search"], o["search"])
ck("הגפן 1" in o["searchAgent"] and "הזית 3" not in o["searchAgent"], "search by agent")
# ריק: עיגול זהב 72px + כותרת + הסבר
for e in (o["empty"], o["never"]):
    ck("width:72px;height:72px" in e.replace(" ", "") or 'class="empty"' in e, e)
    ck("#F6EEDB" in e or 'class="ic"' in e, e)
ck("עוד לא" in o["never"] and o["noMatch"] != o["empty"], (o["never"], o["noMatch"]))
ck("הרשימה מהבוט עודכנה לאחרונה ב-" in o["stale"] and o["fresh"] == "", o)
ck(o["why"][0] and o["why"][1] and o["why"][2] and o["why"][3] and o["why"][4], o["why"])
ck(all(re.search("[֐-׿]", w) for w in o["why"]), "Hebrew errors")

# --- קישורים: תפריט הצד בבית (לכל התפקידים) ו"שיווק" בכרטיס הנכס ---
home = E.V2_HOME_HTML
mi = home.index('href="/v2/fbrepost"')
ck("פרסום חוזר בקבוצות" in home[mi:mi + 1200] and "display:none" not in home[home.rfind("<a", 0, mi):mi + 10], "menu link visible")
fr = re.search(r"function fbrRow\(.*?\n\}\n", E.V2_PROPS_HTML, re.S).group(0)
ck('href="/v2/fbrepost"' in fr and "פרסום חוזר" in fr, "props link")
print("OK", n)

# --- [ביקורת] סרגל הצד במחשב: "פרסום חוזר" (class dk) בכל דף שהסרגל שלו כולל תהליכים/יומן ---
SRC = open(E.__file__, encoding="utf-8").read()
DK = "<div class=\"it dk\" onclick=\"location.href='/v2/fbrepost'\">"
meets = SRC.count("<div class=\"it dk\" onclick=\"location.href='/v2/meets'\">")
ck(meets >= 11 and SRC.count(DK) == meets, (meets, SRC.count(DK)))
for name in [k for k in dir(E) if k.startswith("V2_") and k.endswith("_HTML")]:
    h = getattr(E, name)
    if isinstance(h, str) and "location.href='/v2/meets'\"" in h:
        ck(DK in h and h.index(DK) < h.index("</nav>"), name)
ck(DK in E.V2_FBREPOST_HTML, "the page itself lists it on desktop")
ck("nav .it.dk{display:none}" in E.V2_DESKTOP_CSS, "hidden on mobile")
print("OK dk", n)

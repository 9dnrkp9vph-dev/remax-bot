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
               "#7A5E1C", "#6B7280", "#157A43", "#EBE8DD", "#D8AC4E", "#EED9A0", "#F7F5EE", "#E2DDD0"}, col)

# --- התנהגות: הרינדור הטהור בין הסמנים ---
m = re.search(r"/\* \[FBR\] \*/(.*?)/\* \[/FBR\] \*/", page, re.S)
ck(m, "FBR markers")
def IT(k, **kw):
    d = {"property_key": k, "street": "רחוב", "number": "1", "city": "חיפה", "agent": "נדב", "agents": ["נדב"],
         "status": "a", "fb_url": "https://www.facebook.com/p/" + k, "last_round_at": "", "last_round_groups": 0,
         "recent": False, "blocked_reason": "", "suggested_account": "", "gone": False, "request": None,
         "can_now": True, "can_queue": True, "link_props": None}
    d.update(kw)
    return d
RQ = lambda **kw: dict({"mode": "queue", "account": "eli", "account_label": "דנה", "approved_by": "גל", "approved_at": "",
                        "mine": False, "held": "", "not_before": "2026-12-08", "expires": "2026-12-22"}, **kw)
ITEMS = [
    IT("K1", street="<img src=x onerror=alert(1)>", number="5", suggested_account="eli",
       last_round_at="2026-12-01T10:00:00Z", last_round_groups=7, recent=True),
    IT("K2", street="הזית", number="3", agent="דנה", agents=["דנה"], suggested_account="gone",
       request=RQ(account_label="דנה <b>", approved_by="אייל \"ה\"")),
    IT("K3", street="הגפן", number="1", agent="רפי", agents=["רפי"], blocked_reason="<i>החשבון מושהה</i>",
       request=RQ(mode="now", approved_by="מיכל", held="blocked")),
    IT("K'4", street="רחוב", number="", agent="גל", agents=["גל"], blocked_reason="פורסם השבוע", can_now=False,
       last_round_groups=1, recent=True),
    IT("K5", street="פג", agent="גל", agents=["גל"], request=RQ(mine=True, held="expired")),
    IT("K6", street="ירד", number="2", agent="גל", agents=["גל"], status="b", gone=True, can_now=False, can_queue=False,
       request=RQ(mine=True, held="gone")),
    IT("K7", street="התמר", number="4", agent="רפי", agents=["רפי"], status="b"),
    IT("K8", street="<b>האלה</b>", number="2", agent="רפי", agents=["רפי"], status="c", fb_url="", can_now=False,
       can_queue=False, link_props={"m": "mine", "q": "<b>האלה</b> 2"}),
    IT("K9", street="עתיד", agent="רפי", agents=["רפי"], status="b", request=RQ(held="future", not_before="2026-12-20")),
    IT("K10", street="ממתין", agent="רפי", agents=["רפי"], blocked_reason="פורסם השבוע", can_now=False,
       request=RQ(held="blocked"))]
ACC = [{"account": "a541111111", "label": "נדב"}, {"account": "eli", "label": "דנה"}, {"account": "yarin", "label": "Yarin"}]
BIG = [IT("B%d" % i, street="רחוב%d" % i, status="b") for i in range(150)]
prog = m.group(1) + r"""
var out = {};
var items = %s, acc = %s, big = %s;
var J = function(o){ var b = {ok:true, can_now:true, accounts:acc, items:items, queue_ts: Date.now()/1000, stale:false,
  today:'2026-12-08', max_date:'2027-02-06', agents:['גל','דנה','נדב','רפי']}; for (var k in o) b[k] = o[k]; return b; };
out.admin = fbrListHtml(J({}), '', 'all', '');
out.agent = fbrListHtml(J({can_now:false, own_accounts:['a541111111']}), '', 'all', '');
out.search = fbrListHtml(J({}), 'הזית', 'all', '');
out.searchAgent = fbrListHtml(J({}), 'דנה', 'all', '');
out.unpub = fbrListHtml(J({}), '', 'unpub', '');
out.week = fbrListHtml(J({}), '', 'week', '');
out.req = fbrListHtml(J({}), '', 'req', '');
out.ag = fbrListHtml(J({}), '', 'all', 'גל');
out.agOpts = fbrAgOpts(J({}));
out.few = fbrRowHtml(Object.assign({}, items[0], {few_images:true, can_now:false, can_queue:false}), J({}));
out.fewReq = fbrRowHtml(Object.assign({}, items[1], {few_images:true, can_now:false, can_queue:false}), J({}));
out.fewWhy = fbrWhy('few_images');
out.alt = fbrRowHtml(Object.assign({}, items[0], {street:'', number:'', property_key:'qwkm6o7a', alt:"מגרש · 4 חד' · אפק"}), J({}));
out.alt0 = fbrRowHtml(Object.assign({}, items[0], {street:'', number:'', property_key:'qwkm6o7a', alt:''}), J({}));
out.noAcc = fbrRowHtml(items[0], J({accounts:[]}));
out.notMine = fbrRowHtml(items[6], J({can_now:false, own_accounts:[]}));
out.agOptsNone = fbrAgOpts(J({agents:[]}));
out.empty = fbrListHtml(J({items:[]}), '', 'all', '');
out.noMatch = fbrListHtml(J({}), 'zzz', 'all', '');
out.big = fbrListHtml(J({items:big}), '', 'all', '');
out.big2 = fbrListHtml(J({items:big}), '', 'all', '', 120);
out.stale = fbrStaleNote({stale:true, queue_ts: 1796716800});
out.fresh = fbrStaleNote({stale:false, queue_ts: 1796716800});
out.errs = fbrStaleNote({errors:['social_recent', 'office_rows']});
out.why = [fbrWhy('blocked'), fbrWhy('bad_account'), fbrWhy('exists'), fbrWhy('forbidden'), fbrWhy('bad_date'),
           fbrWhy('no_page_post'), fbrWhy('temporary'), fbrWhy('zzz')];
console.log(JSON.stringify(out));
""" % (json.dumps(ITEMS, ensure_ascii=False), json.dumps(ACC, ensure_ascii=False), json.dumps(BIG, ensure_ascii=False))
r = subprocess.run(["node", "-e", prog], capture_output=True, text=True)
ck(r.returncode == 0, r.stderr[:800])
o = json.loads(r.stdout)
a, g = o["admin"], o["agent"]
def card(h, k):
    i = h.index('data-k="' + k + '"')
    j = h.find('<div class="card', i)
    return h[i:j if j > 0 else len(h)]
# כפתורים לפי תפקיד: לסוכן אין "לפרסם עכשיו"; שורות בלי בקשה ועם can_queue: K1, K'4, K7
ck(a.count(">לפרסם עכשיו<") == 3 and a.count(">להכניס לתור<") == 3, a)
ck("לפרסם עכשיו" not in g and g.count(">להכניס לתור<") == 3, g)
# חסום בלי בקשה: "עכשיו" מושבת, "לתור" פעיל
k4 = card(a, "K&#39;4")
ck('data-act="now" data-k="K&#39;4" disabled' in k4 and 'data-act="queue" data-k="K&#39;4">' in k4, k4)
ck("<span class=\"chip g\">פורסם השבוע</span>" in k4, k4)
# "לא לפני": בורר תאריך, ברירת מחדל היום, מינימום היום, מקסימום +60
k1 = card(a, "K1")
ck('type="date" aria-label="לא לפני" value="2026-12-08" min="2026-12-08" max="2027-02-06"' in k1 and ">לא לפני<" in k1, k1)
# שורת סטטוס: a / b / c
ck("פורסם בקבוצות 01/12 · 7 קבוצות" in k1, k1)
ck("עוד לא פורסם בקבוצות" in card(a, "K7"), card(a, "K7"))
k8 = card(a, "K8")
ck("אין פוסט בדף העסקי" in k8 and ">לפרסום בדף ›<" in k8 and "להכניס לתור" not in k8 and "<select" not in k8, k8)
ck('data-act="props" data-m="mine" data-q="&lt;b&gt;האלה&lt;/b&gt; 2"' in k8, k8)
ck("כבר לא פעיל" in card(a, "K6") and "<select" not in card(a, "K6"), card(a, "K6"))
# בריחה
ck("&lt;img src=x onerror=alert(1)&gt; 5" in a and "<img src=x" not in a, "street escaped")
ck("דנה &lt;b&gt;" in a and "&lt;i&gt;החשבון מושהה&lt;/i&gt;" in a and "אייל &quot;ה&quot;" in a, "escaped fields")
ck("K&#39;4" in a and "K'4" not in a, "key escaped in attributes")
ck("<b>האלה" not in a, "street c escaped")
# בקשה פתוחה: צ'יפ + חשבון + מי ביקש + בטל (K2 K3 K5 K6 K9 K10)
ck(a.count(">בטל<") == 6 and "ביקש/ה: מיכל" in a and 'data-act="cancel"' in a, a)
ck('<span class="chip n">עכשיו' in card(a, "K3") and '<span class="chip q">בתור' in card(a, "K2"), "chips")
ck("בתור · לא לפני 20/12" in card(a, "K9"), card(a, "K9"))
# [ביקורת I3] תאריך התפוגה בצ'יפ
ck('<span class="chip q">בתור · עד 22/12</span>' in card(a, "K2") and '<span class="chip n">עכשיו · עד 22/12</span>' in card(a, "K3"), card(a, "K2"))
ck("ממתין — ייצא אחרי שהחסימה תסתיים · עד 22/12" in card(a, "K10"), card(a, "K10"))
ck("ממתין — ייצא אחרי שהחסימה תסתיים" in card(a, "K10") and "לא נשלחת לבוט" not in card(a, "K10"), card(a, "K10"))
# "עכשיו" על נכס שנחסם אחרי הבקשה — נשאר עם הסיבה
ck("לא נשלחת לבוט: &lt;i&gt;החשבון מושהה&lt;/i&gt;" in card(a, "K3"), card(a, "K3"))
ck("לא נשלחת לבוט: פג תוקף" in card(a, "K5") and ">בטל<" in card(a, "K5"), card(a, "K5"))
ck("לא נשלחת לבוט: הנכס כבר לא פעיל" in card(a, "K6"), card(a, "K6"))
ck("לא נשלחת לבוט" not in card(a, "K2"), "active request has no held note")
# בחירת חשבון: ברירת המחדל = suggested_account כשהוא ברשימה; סוכן — רק המוצע + שלו
ck('<option value="eli" selected>' in k1 and 'value="yarin"' in k1, k1)
ck('<option value="gone"' not in a, "unknown suggested not offered")
gk1 = card(g, "K1")
ck('value="eli" selected' in gk1 and 'value="a541111111"' in gk1 and 'value="yarin"' not in gk1, gk1)
# מסננים + חיפוש + סוכן
keys = lambda h: re.findall(r'<div class="card fbr" data-k="([^"]+)"', h)
ck(keys(o["unpub"]) == ["K6", "K7", "K8", "K9"], keys(o["unpub"]))
ck(keys(o["week"]) == ["K1", "K&#39;4"], keys(o["week"]))
ck(keys(o["req"]) == ["K2", "K3", "K5", "K6", "K9", "K10"], keys(o["req"]))
ck(keys(o["ag"]) == ["K&#39;4", "K5", "K6"], keys(o["ag"]))
ck(keys(o["search"]) == ["K2"] and keys(o["searchAgent"]) == ["K2"], (keys(o["search"]), keys(o["searchAgent"])))
# [ביקורת I2] הודעה כשאין חשבון בבחירה: אין חשבונות מחוברים בכלל / אין חשבון שלך או של הנכס
ck("אין עדיין חשבון פייסבוק מחובר לבוט" in o["noAcc"] and "disabled" in o["noAcc"], o["noAcc"])
ck("אין חשבון פייסבוק מחובר שלך או של הנכס" in o["notMine"] and "אין עדיין" not in o["notMine"], o["notMine"])
# [08/12 אייל] פחות מ-2 תמונות: שורה אפורה, בלי כפתורים; בקשה פתוחה — עדיין עם ביטול
ck('<div class="st c">פחות מ-2 תמונות</div>' in o["few"] and "להכניס לתור" not in o["few"] and "<select" not in o["few"], o["few"])
ck("פחות מ-2 תמונות" in o["fewReq"] and 'data-act="cancel"' in o["fewReq"], o["fewReq"])
ck("תמונות" in o["fewWhy"] and o["fewWhy"] != "שגיאה — נסה שוב", o["fewWhy"])
ck('<option value="">כל הסוכנים</option>' in o["agOpts"] and o["agOptsNone"] == "", o["agOpts"])
# ~500 שורות: מציגים 60 בכל פעם + "הצג עוד"
ck(len(keys(o["big"])) == 60 and 'data-act="more">הצג עוד 90<' in o["big"], o["big"][-200:])
ck(len(keys(o["big2"])) == 120 and "הצג עוד 30" in o["big2"], "more")
# ריק: עיגול זהב 72px + כותרת + הסבר
for e in (o["empty"], o["noMatch"]):
    ck('class="empty"' in e and "width:72px;height:72px" in e.replace(" ", "") and "#F6EEDB" in e, e)
ck("אין נכסים פעילים" in o["empty"] and "לא נמצאו נכסים" in o["noMatch"], (o["empty"], o["noMatch"]))
ck("הרשימה מהבוט עודכנה לאחרונה ב-" in o["stale"] and o["fresh"] == "", o)
ck("פוסט בדף העסקי" in o["errs"] and "נכסי המשרד לא נטענה" in o["errs"], o["errs"])
ck(all(o["why"]) and len(set(o["why"])) == len(o["why"]), o["why"])
ck(all(re.search("[֐-׿]", w) for w in o["why"]), "Hebrew errors")
# האזנה אחת לרשימה (delegation), בלי onclick לכל שורה; מסננים בדף
ck("onclick=\"fbrAsk" not in page and "onclick=\"fbrCancel" not in page, "no per-row onclick")
ck("el('list').addEventListener('click'" in page and 'data-f="unpub"' in page and 'data-f="week"' in page
   and 'data-f="req"' in page and 'id="ag"' in page, "delegation + filters")
for t in ("הכל", "לא פורסם", "פורסם השבוע", "בתור"):
    ck(">" + t + "</button>" in page, t)
ck("v2st:props" in page and "location.href = '/v2/props'" in page, "props prefill")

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
ck("מגרש · 4 חד&#39; · אפק" in o["alt"] and "qwkm6o7a</div>" not in o["alt"], "[FBR-TITLE] no street → type/rooms/neighborhood, not the key")
ck("נכס בלי כתובת ביד2" in o["alt0"], "no details at all → Hebrew placeholder")
print("OK dk", n)

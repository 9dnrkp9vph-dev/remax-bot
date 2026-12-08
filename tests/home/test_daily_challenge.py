# tests/home/test_daily_challenge.py — [DAILY-CHALLENGE + HOME-BTNS 08/12]
# האתגר היומי (ספירה אוטומטית מיומן הפעילות), סדר הסטורי, כפתורי הבית ואתר הנכסים שלי.
import ast, os, re, subprocess, tempfile, sys

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
SRC = open(os.path.join(ROOT, "effie_v2.py"), encoding="utf-8").read()
T = ast.parse(SRC)
C = {}
for node in T.body:
    if isinstance(node, ast.Assign):
        for t in node.targets:
            if getattr(t, "id", "") in ("V2_HOME_HTML", "V2_DC_KIT", "V2_GOALS_KIT"):
                C[t.id] = ast.literal_eval(node.value)
HOME = C["V2_HOME_HTML"]; KIT = C["V2_DC_KIT"]

# 1) הפונקציה הטהורה — רק של המשתמש, בלי כפילויות
ns = {}
code = "\n".join(ast.get_source_segment(SRC, n) for n in T.body
                 if (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "").startswith("DC_"))
                 or (isinstance(n, ast.FunctionDef) and n.name == "dc_auto_from_activity"))
exec(code, ns)
l9 = lambda p: re.sub(r"\D", "", str(p))[-9:]
rows = [
    {"phone": "0501112222", "action": ns["DC_NB"], "detail": "הגפן 12"},
    {"phone": "+972501112222", "action": ns["DC_NB"], "detail": "הגפן 12"},          # אותה מודעה = אחת
    {"phone": "0501112222", "action": ns["DC_NB"], "detail": "הזית 3"},
    {"phone": "0509999999", "action": ns["DC_NB"], "detail": "אחר"},                 # של מישהו אחר
    {"phone": "0501112222", "action": "תיק פרזנטציה — נשלח לבעל הנכס", "detail": "x"},
    {"phone": "0501112222", "action": "תיק פרזנטציה — בהכנה", "detail": "x"},        # לא נשלח
    {"phone": "0501112222", "action": "סימון נכס חם", "detail": "k1"},
    {"phone": "0501112222", "action": "הוספת קונה", "detail": "דנה"},
    {"phone": "0501112222", "action": "מחיקת קונה", "detail": "7"},
    {"phone": "0501112222", "action": "דף קונה — שליחה", "detail": "רועי"},
    {"phone": "0501112222", "action": "פרסום ברשתות — פורסם", "detail": "abc fb:1 ig:1"},
    {"phone": "0501112222", "action": "סרטון לרשתות — נוצר", "detail": "abc"},       # אותו נכס
    {"phone": "0501112222", "action": "פרסום ברשתות — נכשל", "detail": "zzz"},       # נכשל — לא נספר
]
out = ns["dc_auto_from_activity"](rows, "501112222", l9)
assert out == {"nb": 2, "cma": 1, "hot": 1, "buyers": 3, "pub": 1}, out
assert ns["dc_auto_from_activity"]([], "501112222", l9) == {"nb": 0, "cma": 0, "hot": 0, "buyers": 0, "pub": 0}
assert "/v2/api/challenge/today" in SRC

# 2) הבית: כפתורים, קישורים, 'הצג', שם הכפתור בפס הסטורי, נוסח מאושר
for s in ("location.href='/v2/props?mine=1'", "location.href='/v2/kits'", "location.href='/v2/props?tab=office'",
          "אתר הנכסים שלי", "siteShow()", "siteCopy()", ">הצג<", ">העתק<", 'id="briefCta">האתגר היומי<', "<!--DC_KIT-->"):
    assert s in HOME, s
assert "צפה שוב" not in HOME
for s in ("פניתי לנכס נולד", "שלחתי CMA ללקוח", "סימנתי נכס חם", "3 קונים חדשים", "פרסמתי 2 נכסים שלי",
          "חמש משימות ביום. זה כל הסיפור.", "מחקו וטפלו ב״דורש טיפול״", "זה יעשה לכם סדר!",
          "cPLpMeM96JESguQ35ZYnbQ?me=1", "מעל 5,800 כניסות בחודש", "בוחרים נכס שירד מחיר או חדש מהיום"):
    assert s in KIT, s
assert "המשרד מתחילת השנה" not in HOME   # הסיכום השנתי ירד מהסטורי
# [DC-SIDE] ריבוע האתגר בבית — מחשב בלבד: מוסתר כברירת מחדל, מוצג רק בגריד של 1024+
assert 'id="dcSide"' in HOME and ".dcSide{display:none" in KIT and "function dcSideRender()" in KIT
assert "main:has(.briefBar) > .dcSide{display:flex}" in SRC

# 3) תחביר + התנהגות ב-node על הקוד האמיתי
html = HOME.replace("<!--DC_KIT-->", KIT).replace("<!--GOALS_KIT-->", C["V2_GOALS_KIT"])
for sc in re.findall(r"<script>(.*?)</script>", html, re.S):
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(sc)
    r = subprocess.run(["node", "--check", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[:400]

def fn(name, text):
    i = text.index("function " + name + "(")
    d, j = 0, text.index("{", i)
    while True:
        if text[j] == "{": d += 1
        elif text[j] == "}":
            d -= 1
            if d == 0: return text[i:j + 1]
        j += 1

js = "var M={};var GJ;var DC_MAN={},DC_A={};function dcState(){}\n" + "\n".join(
    fn(n, html) for n in ("siteSlug", "siteUrl", "dcAuto")) + "\nvar SITE_BASE='https://refamily.co.il';\n" + r"""
var out={};
M.siteName='ליאת גימפל'; M.siteOffice=false; out.a=siteUrl();
M.siteName="אור צ'רלי  לוי"; out.b=siteSlug(M.siteName);
M.siteOffice=true; out.c=siteUrl();
M.siteOffice=false; M.siteName=''; out.d=siteUrl();
DC_A={nb:0,cma:1,hot:0,buyers:2,pub:1}; GJ={view:'agent',me:{counts:{nb_wa:1,buyers:3,videos:1,groups:0}}};
out.e=dcAuto();
GJ={view:'office',me:null}; out.f=dcAuto();
console.log(JSON.stringify(out));
"""
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
    f.write(js)
r = subprocess.run(["node", f.name], capture_output=True, text=True)
assert r.returncode == 0, r.stderr
import json
o = json.loads(r.stdout)
from urllib.parse import unquote
assert unquote(o["a"]) == "https://refamily.co.il/צוות/ליאת-גימפל", o["a"]
sys.path.insert(0, "/Users/eyal/Documents/GitHub/refamily-site")
try:
    from refsite.textutil import slug as site_slug   # אותו slug כמו באתר
    assert o["b"] == site_slug("אור צ'רלי  לוי"), (o["b"], site_slug("אור צ'רלי  לוי"))
except ImportError:
    assert o["b"] == "אור-צ-רלי-לוי", o["b"]
assert o["c"] == "https://refamily.co.il/" and o["d"] == "https://refamily.co.il/"
assert o["e"] == [True, True, False, True, False], o["e"]   # פרסום: 1 מתוך 2
assert o["f"] == [False, True, False, False, False], o["f"]
print("ok")

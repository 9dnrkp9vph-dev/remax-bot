# -*- coding: utf-8 -*-
"""[MEETS-SPLIT 09/12] פרטי הנכס בכרטיס היומן (_nb_meet_info) + 'קישור לנכס' באירוע יומן Google (_nb_cal_text).
python3 tests/meets/test_meet_info.py"""
import ast, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
tree = ast.parse(src)
ns = {"re": re, "_newborn_price": lambda v: (format(int(str(v)), ",") + " ₪") if str(v or "").isdigit() else str(v or "")}
for name in ("_nb_owner_notes", "_nb_meet_info", "_nb_cal_text"):
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(ast.get_source_segment(src, fn), ns)
fails = []


def check(c, m):
    print(("  ✓ " if c else "  ✗ ") + m)
    if not c: fails.append(m)


row = {"תיאור נכס": "דירה · 4 חד' · 110 מ\"ר. משופצת, מרפסת שמש", "קישור": "https://www.yad2.co.il/item/abc",
       "מחיר": "1890000", "עיר": "קרית מוצקין"}
inf = ns["_nb_meet_info"](row)
check(inf.get("facts") == "דירה · 4 חד' · 110 מ\"ר", "פרטים: " + repr(inf.get("facts")))
check(inf.get("onotes") == "משופצת, מרפסת שמש", "הערות בעל הנכס מהמודעה")
check(inf.get("link") == "https://www.yad2.co.il/item/abc", "קישור למודעה")
check(inf.get("price") == "1,890,000 ₪", "מחיר מפורמט")
empty = ns["_nb_meet_info"](None)
check(empty == {"link": "", "price": "", "facts": "", "onotes": ""}, "שורה חסרה → הכל ריק")
check(ns["_nb_meet_info"]({"קישור": "javascript:alert(1)"}).get("link") == "", "קישור לא http נזרק")

rec = {"status": "meeting", "owner": "דורית", "addr": "מנחם בגין 28", "ophone": "0501234567"}
_, desc, _ = ns["_nb_cal_text"](rec, row)
check("קישור לנכס: https://www.yad2.co.il/item/abc" in desc, "יומן Google: שורת קישור לנכס")
check(desc.index("טלפון:") < desc.index("קישור לנכס:"), "הקישור אחרי הטלפון")
_, desc2, _ = ns["_nb_cal_text"](rec, {"תיאור נכס": "דירה · 3 חד'"})
check("קישור לנכס" not in desc2, "בלי קישור — בלי שורה")
# /api/newborn/meetings — outcome, pk ופרטי הנכס; ידני/נכס שירד — בלי pk
fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "api_newborn_meetings")
fn.decorator_list = []
code = ast.get_source_segment(src, fn); code = code[code.index("def "):]
ARGS = {}


class Req:
    args = ARGS


STS = {"a::id:1": {"status": "meeting", "agent": "עוז", "pkey": "id:1", "addr": "מנחם בגין 28", "done": True, "outcome": "visited"},
       "a::manual:5": {"status": "followup", "agent": "עוז", "pkey": "manual:5", "addr": "יקינטון 18", "note": "להתקשר"},
       "a::id:9": {"status": "meeting", "agent": "עוז", "pkey": "id:9", "addr": "נכס שירד"}}
row["_k"] = "id:1"
ns.update(request=Req(), jsonify=lambda *a, **k: (a[0] if a else k),
          _web_auth=lambda: {"name": "מנהל", "role": "admin", "phone": "0500000000"},
          _nb_statuses=lambda: STS, _meet_shown=lambda *a: True, _coord_ids=lambda: (set(), set()),
          fetch_newborn=lambda: [row], fetch_newborn_rent=lambda: [], _nb_key=lambda r: r["_k"],
          _NB_STATUS_LABELS={"meeting": "נקבעה פגישה", "followup": "פולו-אפ"}, _etag_wrap=lambda d: d,
          _canon_key=lambda n: n, _last9=lambda p: p)
exec(code, ns)
ARGS.clear(); ARGS["done"] = "1"
res = {r["skey"]: r for r in ns["api_newborn_meetings"]()["results"]}
a = res["a::id:1"]
check(a.get("outcome") == "visited" and a.get("pk") == "id:1", "outcome + pk לנכס מנכס נולד")
check(a.get("facts") == "דירה · 4 חד' · 110 מ\"ר" and a.get("link", "").startswith("https://") and a.get("price"), "פרטי הנכס בתשובה")
check(not res["a::manual:5"].get("pk") and not res["a::manual:5"].get("facts"), "פגישה ידנית — בלי פרטי נכס")
check(not res["a::id:9"].get("pk"), "נכס שכבר לא בנכס נולד — בלי pk")
ARGS["lite"] = "1"
res = {r["skey"]: r for r in ns["api_newborn_meetings"]()["results"]}
check(res["a::id:1"].get("outcome") == "visited" and "facts" not in res["a::id:1"], "lite (הבית) — בלי סריקת נכס נולד")
# [HOME-MEETS 09/12] mine=1 — כרטיס היומן בבית: רק שלי או שתיאמתי, גם למנהל
STS["b::x:1"] = {"status": "meeting", "agent": "רויטל", "addr": "של אחרת"}
STS["b::x:2"] = {"status": "followup", "agent": "רויטל", "by": "אייל", "addr": "תיאמתי"}
STS["b::x:3"] = {"status": "meeting", "agent": "רויטל", "by_phone": "0500000000", "addr": "תיאמתי בטלפון"}
STS["b::x:4"] = {"status": "meeting", "agent": "אייל", "addr": "שלי"}
ns.update(_display_name_for=lambda n, p: "אייל", _GENERIC_NAMES=("מנהל", "סוכן", ""),
          _meet_by_me=lambda s, st: st.get("by_phone") == s.get("phone"))
exec(code, ns)
ARGS.clear(); ARGS["lite"] = "1"; ARGS["mine"] = "1"
got = sorted(r["addr"] for r in ns["api_newborn_meetings"]()["results"])
check(got == ["שלי", "תיאמתי", "תיאמתי בטלפון"], "mine=1 — רק שלי ושתיאמתי, לא של עוז/רויטל — %s" % got)
del ARGS["mine"]
check(len(ns["api_newborn_meetings"]()["results"]) == 6, "בלי mine — מנהל רואה הכל (מסך היומן)")
print("FAIL" if fails else "OK")
sys.exit(1 if fails else 0)

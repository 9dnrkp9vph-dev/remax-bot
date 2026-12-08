# -*- coding: utf-8 -*-
"""[MEETS-SPLIT 09/12 אייל: 'לוקח המון זמן למצוא את התיק נכס'] /api/newborn?k=<מפתח> — רק המודעה הזו
(בלי ~2MB של כל הרשימה), גם מודעת השכרה וגם מודעה ישנה מחלון נכס נולד.
python3 tests/meets/test_nb_pin.py"""
import ast, os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "_nb_pin_result")
NOW = time.time()
SALE = [{"_k": "id:1", "רחוב1": "מנחם בגין 28", "עיר": "קרית מוצקין", "_c": NOW - 3 * 86400},
        {"_k": "id:old", "רחוב1": "ישן 1", "עיר": "חיפה", "_c": NOW - 400 * 86400}]
RENT = [{"_k": "id:r", "רחוב1": "השכרה 5", "עיר": "קרית ים", "_c": NOW - 86400}]
BUILT = []


def row_out(r, ad, city, addr, owner, lister, dropped, ctx):
    BUILT.append(r["_k"])
    return {"key": r["_k"], "address": addr, "city": city, "ageDays": ad}


ns = dict(time=time, fetch_newborn=lambda: SALE, fetch_newborn_rent=lambda: RENT, _nb_key=lambda r: r["_k"],
          _newborn_created_epoch=lambda r: r["_c"], _nb_row_out=row_out, _nb_clean=lambda v: str(v or "").strip(),
          _fetch_newborn_contacts=lambda: {}, _nb_statuses=lambda: {}, _famexcl_addr_list=lambda: [],
          _price_dropped_map=lambda: {}, _price_drop_ts_map=lambda: {}, _nb_price_key=lambda r: r["_k"],
          _last9=lambda p: p, _is_dev=lambda p: False, _nb_meet_scope=lambda s: False)
exec(ast.get_source_segment(src, fn), ns)
pin = ns["_nb_pin_result"]
S = {"name": "עוז", "role": "agent", "phone": "0501111111"}
fails = []


def check(c, m):
    print(("  ✓ " if c else "  ✗ ") + m)
    if not c: fails.append(m)


r = pin("id:1", S, "עוז", False)
check(r["ok"] and [x["key"] for x in r["results"]] == ["id:1"] and r["pin"] == "id:1", "רק המודעה המבוקשת")
check(r["results"][0]["ageDays"] == 3 and r["results"][0]["address"] == "מנחם בגין 28", "פרטי הכרטיס")
check(BUILT == ["id:1"], "נבנה כרטיס אחד בלבד (לא כל הרשימה)")
check([x["key"] for x in pin("id:old", S, "עוז", False)["results"]] == ["id:old"], "גם מודעה ישנה מחלון נכס נולד")
check(pin("id:r", S, "עוז", False)["results"] == [], "השכרה בלי הרשאת השכרה — לא מוחזרת")
check([x["key"] for x in pin("id:r", S, "עוז", True)["results"]] == ["id:r"], "השכרה עם הרשאה — מוחזרת")
check(pin("id:none", S, "עוז", True)["results"] == [], "מפתח לא קיים — רשימה ריקה")
print("FAIL" if fails else "OK")
sys.exit(1 if fails else 0)

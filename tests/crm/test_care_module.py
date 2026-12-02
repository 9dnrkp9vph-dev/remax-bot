"""[CARE-CRM 02/12] מודול 'דורש טיפול' ב-CRM — רשומות, תצוגות, היקף. python3 tests/crm/test_care_module.py"""
import os, sys, time, datetime as dt
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
os.environ.setdefault("HOME_WARM", "0")
import effie_v2 as E

fails = []
def check(c, m):
    print(("  ✓ " if c else "  ✗ ") + m)
    if not c: fails.append(m)

now = time.time()
d = lambda days: (dt.datetime.now() + dt.timedelta(days=days)).strftime("%Y-%m-%dT10:00")
items = [
    {"kind": "meet", "key": "m:1", "status": "meeting", "date": d(-2), "addr": "הגפן 1", "agent": "נחמי זקס", "by": "נויה", "owner": "דנה"},
    {"kind": "meet", "key": "m:2", "status": "followup", "date": d(0), "addr": "הגפן 2", "agent": "נחמי זקס"},
    {"kind": "meet", "key": "m:3", "status": "meeting", "date": d(3), "addr": "מחר", "agent": "נחמי זקס"},
    {"kind": "sig", "key": "s:T", "client": "ישן", "ts": now - 5 * 86400, "token": "T", "agent": "רויטל גל", "type": "קונים"},
    {"kind": "like", "key": "l:1", "name": "דנה", "n": 2, "row": "10", "agent": "נחמי זקס", "ts": now},
    {"kind": "newmatch", "key": "n:1", "name": "רון", "n": 3, "row": "11", "agent": "רויטל גל"},
    {"kind": "pastsell", "key": "ps:1", "name": "משה", "what": "מפרסם: הגפן 3", "date": now - 86400, "agent": ""},
    {"kind": "bsell", "key": "bs:1", "name": "יעל", "what": "מפרסם: התאנה 2", "date": now - 3600, "agent": "קובי חמו"},
    {"kind": "draft", "key": "d:1", "client": "טיוטא", "agent": ""},
]
recs = E.crm_care_records(items, {"s:T"}, now)
kinds = [r["kind"] for r in recs]
check("פגישה באיחור" in kinds and "פולו-אפ היום" in kinds and not any(r["what"] == "מחר" for r in recs), "פגישות: רק באיחור והיום")
check(len(recs) == 8, "כל השאר נכנסים (%d)" % len(recs))
sig = [r for r in recs if r["cat"] == "sig"][0]
check(sig["state"] == "הוסר מהרשימה" and sig["link"] == "/s/T" and "5 ימים" in sig["detail"], "חתימה שהוסרה: מצב + קישור + ימים")
late = [r for r in recs if r["cat"] == "late"][0]
check(late["by"] == "נויה" and late["client"] == "דנה", "תיאם ובעל הנכס")

V = E.CRM_VIEWS["care"]
t = dt.date.today()
cnt = lambda v: sum(1 for r in recs if V[v](r, t))
check(cnt("open") == 7 and cnt("hidden") == 1, "פתוחים / הוסרו")
check(cnt("sell") == 2 and cnt("no_agent") == 2, "מפרסמים נכס / בלי סוכן")
check({v for v, _ in E.CRM_MODULES["care"]["views"]} - {"all"} <= set(V), "לכל תצוגה יש תנאי")
check("care" in E.CRM_ACCESS_MODULES, "ניתן להרשאה במסך ההרשאות")

mine = E.crm_scope_filter("care", recs, {"נויה"}, lambda n: n)
check([r["what"] for r in mine] == ["הגפן 1"], "היקף 'שלו' כולל מה שתיאם")
print("FAIL" if fails else "OK", len(fails))
sys.exit(1 if fails else 0)

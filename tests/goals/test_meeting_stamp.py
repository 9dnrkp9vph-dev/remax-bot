import os, re, sys, ast
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import goals

assert goals.meeting_stamp({}, "meeting", 100.0) == 100.0
assert goals.meeting_stamp({"meeting_at": 50.0}, "followup", 100.0) == 50.0
# פגישה פעילה שעוד לא עברה — עריכה, החותמת נשמרת
F = "2099-01-01T10:00"
assert goals.meeting_stamp({"status": "meeting", "meeting_at": 50.0, "date": F}, "meeting", 200.0) == 50.0
# [06/12 'הפגישות לא מדויקות'] פגישה חדשה באותו נכס לאותו סוכן = נקבעה עכשיו
assert goals.meeting_stamp({"status": "meeting", "meeting_at": 50.0, "date": F, "done": True}, "meeting", 200.0) == 200.0, "אחרי בוצע"
assert goals.meeting_stamp({"status": "meeting", "meeting_at": 50.0, "date": "2020-01-01T10:00"}, "meeting", 1.9e9) == 1.9e9, "הקודמת כבר עברה"
assert goals.meeting_stamp({"status": "followup", "meeting_at": 50.0, "date": F}, "meeting", 200.0) == 200.0, "פולו-אפ שהפך לפגישה"
assert goals.meeting_stamp({"status": "not_interested", "meeting_at": 50.0}, "meeting", 200.0) == 200.0
assert goals.meeting_stamp({}, "followup", 100.0) is None
assert goals.meeting_stamp(None, "meeting", 7.0) == 7.0

src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
tree = ast.parse(src)
fns = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
def body(name): return ast.get_source_segment(src, fns[name])
assert "meeting_stamp(" in body("api_newborn_status"), "status handler"
assert "meeting_edit_stamp(" in body("api_newborn_status_edit"), "edit handler"
done = body("api_newborn_status_done")
assert "meeting_at" not in done and 'm[skey] = ' not in done and "mm[skey] = " not in done, "done must not replace record"
ed = body("api_newborn_status_edit")
assert ed.index("meeting_edit_stamp(") < ed.index('rec["status"] = new_status'), "החותמת מחושבת לפי המצב הקודם"
assert "_fresh" in body("api_newborn_status"), "פגישה חדשה — מי שתיאם עכשיו"
print("OK")

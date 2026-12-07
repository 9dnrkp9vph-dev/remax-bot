# [07/12 'המתאמות טוענות מספרים אחרים'] עריכה שהופכת פולו-אפ לפגישה / קובעת מחדש פגישה שעברה
# = פגישה חדשה, ו'תיאם' = מי שערך עכשיו. קודם 'תיאם' נשאר של מי שיצר, וקביעה מחדש בתאריך לא קיבלה חותמת.
import os, sys, ast
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import goals

F, P = "2099-01-01T10:00", "2020-01-01T10:00"
E = goals.meeting_edit_stamp
# פולו-אפ → פגישה
assert E({"status": "followup", "meeting_at": None, "date": F}, "meeting", "", 200.0) == (200.0, True)
# פגישה שעברה, מועד חדש
assert E({"status": "meeting", "meeting_at": 50.0, "date": P}, "", F, 1.9e9) == (1.9e9, True)
# פגישה שבוצעה, מועד חדש
assert E({"status": "meeting", "meeting_at": 50.0, "date": F, "done": True}, "", "2099-02-01T10:00", 200.0) == (200.0, True)
# הזזת פגישה פעילה עתידית — עריכה, לא פגישה חדשה
assert E({"status": "meeting", "meeting_at": 50.0, "date": F}, "", "2099-01-02T10:00", 200.0) == (50.0, False)
# רק הערה / בלי שינוי מועד או סוג
assert E({"status": "meeting", "meeting_at": 50.0, "date": P}, "", "", 1.9e9) == (50.0, False)
assert E({"status": "meeting", "meeting_at": 50.0, "date": P}, "meeting", P, 1.9e9) == (50.0, False)
# פגישה → פולו-אפ: החותמת נשמרת, לא חדשה
assert E({"status": "meeting", "meeting_at": 50.0, "date": F}, "followup", "", 200.0) == (50.0, False)
# פולו-אפ נשאר פולו-אפ
assert E({"status": "followup", "date": F}, "", "2099-03-01T10:00", 200.0) == (None, False)

src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
fns = {n.name: n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)}
ed = ast.get_source_segment(src, fns["api_newborn_status_edit"])
assert "meeting_edit_stamp(" in ed, "edit handler"
assert 'rec["by"]' in ed and 'rec["by_phone"]' in ed, "פגישה חדשה בעריכה — מי שערך"
assert ed.index("meeting_edit_stamp(") < ed.index('rec["status"] = new_status'), "לפי המצב הקודם"
print("OK")

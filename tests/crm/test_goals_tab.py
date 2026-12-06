# tests/crm/test_goals_tab.py — [06/12 אייל] יעדים בטאב משלו, פגישות היום במסך הפגישות, שניהם לא בלוח הבקרה
import os, sys, re, warnings, datetime; warnings.filterwarnings("ignore")
os.environ.setdefault("WARMUP_ON_BOOT", "0"); os.environ.setdefault("CLAUDE_API_KEY", "dummy-test"); os.environ.setdefault("DEALS_SYNC", "0")
os.environ["CRM_ALLOW_APP_TOKEN"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import app as A, effie_v2 as E
from zoneinfo import ZoneInfo
A._web_auth = lambda: {"phone": "505709865", "name": "אייל", "role": "admin"}
A._is_dev = lambda p: True
class SB:
    def enabled(s): return True
    def crm_overrides_fetch(s, m): return {}
A._sbdb = SB()
today = datetime.datetime.now(ZoneInfo("Asia/Jerusalem")).date().isoformat()
A._nb_statuses = lambda: {"רפי::a1": {"status": "meeting", "date": today + "T23:30", "agent": "רפי", "by": "אוצר", "pkey": "a1", "addr": "הנשיא 4"},
                          "רפי::manual:1": {"status": "followup", "date": "2026-01-05", "agent": "רפי", "by": "רפי", "pkey": "manual:1"}}
c = A.app.test_client()
# פגישות היום מגיעות עם רשימת הפגישות
l = c.get("/v2/api/crm/meetings/list").get_json()
assert l["ok"] and l.get("today", {}).get("meetings") == 1 and l["today"]["rows"][0]["address"] == "הנשיא 4", l.get("today")
assert "today" not in c.get("/v2/api/crm/calls/list").get_json(), "רק במסך הפגישות"
S = E._CRM_SCREEN_HTML
assert 'id="todayBar"' in S and "renderToday(j.today)" in S, "כרטיס בראש מסך הפגישות"
# טאב יעדים
assert c.get("/v2/crm/goals").status_code == 200, "page"
N = E._CRM_NAV_HTML
assert "'goals'" in N and "goals: 'יעדים'" in N and "have.goals" in N, "בתפריט"
D = E._CRM_DASH_HTML
body = D.split("function render(){", 1)[1].split("\nfunction dd(", 1)[0]
main = body.split("if(MODE==='goals')", 1)
assert len(main) == 2, "מצב יעדים ב-render"
dash = main[1].split("return;}", 1)[1]
assert "goalsCard()" not in dash and "meetsCard()" not in dash, "הוסרו מלוח הבקרה"
print("goals_tab OK")

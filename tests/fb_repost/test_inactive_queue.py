# tests/fb_repost/test_inactive_queue.py — [08/12 ביקורת C1] נכס שעדיין ברשימת הבוט אבל כבר לא פעיל במשרד
# (נמכר / ירד מפרסום / לא בגיליון) לא יוצא לבוט — held=gone כשהקריאה מהגיליון הצליחה (active ידוע)
import os, sys, tempfile, warnings; warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1
import fb_repost as R
T0 = 1796716800.0
S = R.Store(os.path.join(tempfile.mkdtemp(prefix="fbr_inq_"), "f.json"))
S.set_queue([{"property_key": "K", "fb_url": "https://www.facebook.com/p/k"},
             {"property_key": "B", "fb_url": "https://www.facebook.com/p/b", "blocked_reason": "פורסם השבוע"}], T0)
S.request("K", "eli", "queue", "x", "", T0)
S.request("B", "eli", "queue", "x", "", T0)
q = S.queue()
ck(R.held(S.get("K"), q, T0, active={"K", "B"}) == "", "active in queue → sent")
ck(R.held(S.get("K"), q, T0, active={"B"}) == "gone", "sold but still in bot queue → gone")
ck(R.held(S.get("K"), q, T0, active=set()) == "gone", "not in office rows → gone")
ck(R.held(S.get("B"), q, T0, active=set()) == "gone", "gone wins over blocked")
ck(R.held(S.get("K"), q, T0) == "", "active unknown → queue decides (approved returns nothing then; see server)")
ck([r["property_key"] for r in S.eligible(T0, active={"B"})] == [], S.eligible(T0, active={"B"}))
ck([r["property_key"] for r in S.eligible(T0, active={"K"})] == ["K"], "K sent when active")
print("OK", n)

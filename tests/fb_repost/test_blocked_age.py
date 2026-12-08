# tests/fb_repost/test_blocked_age.py — [08/12 ביקורת I3] בקשה לא "מזדקנת" בזמן שהנכס חסום:
# בכל עדכון רשימה מהבוט, בקשה פתוחה לנכס חסום מקבלת blocked_seen=היום; התוקף — 14 יום מ-max(not_before, blocked_seen)
import os, sys, tempfile, warnings; warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1
import fb_repost as R
D = 86400
T0 = 1796716800.0   # 08/12/2026 10:00 שעון ישראל
S = R.Store(os.path.join(tempfile.mkdtemp(prefix="fbr_bl_"), "f.json"))
BL = [{"property_key": "B", "fb_url": "https://www.facebook.com/p/b", "blocked_reason": "חשבון בהמתנה"},
      {"property_key": "A", "fb_url": "https://www.facebook.com/p/a"}]
S.set_queue(BL, T0)
S.request("B", "eli", "queue", "x", "", T0)
S.request("A", "eli", "queue", "x", "", T0)
ck(R.expires_on(S.get("B")) == "2026-12-22", R.expires_on(S.get("B")))   # 14 יום מ-10:00 ב-08/12
# הבוט ממשיך לשלוח את B חסום 20 יום
for d in range(1, 21):
    S.set_queue(BL, T0 + d * D)
b = S.get("B")
ck(b["blocked_seen"] == "2026-12-28", b)
ck("blocked_seen" not in S.get("A"), "unblocked request untouched")
ck(R.held(b, S.queue(), T0 + 20 * D) == "blocked", "still waiting, not expired")
ck(R.held(S.get("A"), S.queue(), T0 + 20 * D) == "expired", "A ages normally")
ck(R.expires_on(b) == "2027-01-10", R.expires_on(b))
# החסימה נגמרת → יוצא לבוט, ופג 14 יום אחרי היום האחרון שנראה חסום
S.set_queue([dict(BL[0], blocked_reason=""), BL[1]], T0 + 21 * D)
q = S.queue()
ck(R.held(S.get("B"), q, T0 + 21 * D) == "", "sent after block")
ck([r["property_key"] for r in S.eligible(T0 + 21 * D)] == ["B"], S.eligible(T0 + 21 * D))
start = R.day_start("2026-12-28")
ck(R.held(S.get("B"), q, start + 14 * D - 1) == "" and R.held(S.get("B"), q, start + 14 * D) == "expired", "expiry from blocked_seen")
# לא נסגר בגיזום (30 יום מהיצירה) כל עוד חסום
S2 = R.Store(os.path.join(tempfile.mkdtemp(prefix="fbr_bl2_"), "f.json"))
S2.set_queue(BL[:1], T0)
S2.request("B", "eli", "queue", "x", "", T0)
for d in range(1, 40, 3):
    S2.set_queue(BL[:1], T0 + d * D)
ck(S2.get("B") is not None, "not pruned while blocked")
print("OK", n)

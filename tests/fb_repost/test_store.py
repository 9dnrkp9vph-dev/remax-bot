# tests/fb_repost/test_store.py — [08/12] fb_repost.py: רשימת הנכסים מהבוט + בקשות "פרסום חוזר בקבוצות" (טהור, בלי Flask)
import os, sys, json, tempfile, warnings; warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import fb_repost as R

# --- ניקוי הפריטים מהבוט ---
items = R.clean_items([
    {"property_key": " L:K1 ", "fb_url": "https://www.facebook.com/p/1", "suggested_account": " Eli ",
     "street": "נץ 5", "city": "קרית אתא", "agent": "  נדב   רוזן ", "last_round_at": "2026-12-01T10:00:00Z",
     "last_round_groups": "7", "blocked_reason": ""},
    {"property_key": "K1", "street": "כפול — נזרק"},
    {"property_key": "", "street": "בלי מפתח — נזרק"},
    "לא אובייקט",
    {"property_key": "K2", "street": "x" * 500, "last_round_groups": "abc", "blocked_reason": " השבוע כבר פורסם "},
    {"property_key": "K3", "last_round_groups": -4},
])
ck([i["property_key"] for i in items] == ["K1", "K2", "K3"], items)
a = items[0]
ck(a["suggested_account"] == "eli" and a["agent"] == "נדב רוזן" and a["last_round_groups"] == 7, a)
ck(set(a) == set(R.FIELDS), sorted(a))
ck(len(items[1]["street"]) == 120 and items[1]["last_round_groups"] == 0 and items[1]["blocked_reason"] == "השבוע כבר פורסם", items[1])
ck(items[2]["last_round_groups"] == 0 and items[2]["fb_url"] == "", items[2])
big = R.clean_items([{"property_key": "P%d" % i} for i in range(R.QUEUE_CAP + 50)])
ck(len(big) == R.QUEUE_CAP, len(big))
ck(R.clean_items(None) == [] and R.clean_items("x") == [], "non-list")

TMP = tempfile.mkdtemp(prefix="fbrepost_")
path = os.path.join(TMP, "fb_repost.json")
S = R.Store(path)
T0 = 1796716800.0   # 08/12/2026 08:00 UTC
ck(S.queue() == {"ts": None, "items": []}, S.queue())
ck(S.open_requests() == [], "empty")

# --- set_queue מחליף את הרשימה הקודמת ---
ck(S.set_queue([{"property_key": "K1", "street": "a"}, {"property_key": "K2"}], T0) == 2)
ck(S.set_queue([{"property_key": "K2", "street": "b", "fb_url": "https://www.facebook.com/p/2"},
                {"property_key": "K3", "blocked_reason": "חשבון מושהה"},
                {"property_key": "K4", "fb_url": "https://www.facebook.com/p/4"}], T0 + 10) == 3)
q = S.queue()
ck(q["ts"] == T0 + 10 and [i["property_key"] for i in q["items"]] == ["K2", "K3", "K4"], q)

# --- request: פריט לא קיים / חסום / מצב לא חוקי ---
try:
    S.request("K1", "eli", "queue", "נדב", "0541111111", T0 + 20); ck(False, "K1 no longer in queue")
except R.NotFound:
    ck(True)
try:
    S.request("K3", "eli", "now", "נדב", "0541111111", T0 + 20); ck(False, "blocked")   # [08/12] רק "עכשיו" נחסם
except R.Blocked:
    ck(True)
try:
    S.request("K2", "eli", "later", "נדב", "0541111111", T0 + 20); ck(False, "bad mode")
except ValueError:
    ck(True)

r = S.request("K2", "Eli", "queue", "נדב", "0541111111", T0 + 20)
ck(r["property_key"] == "K2" and r["account"] == "eli" and r["mode"] == "queue" and r["approved_by"] == "נדב", r)
ck(r["fb_url"] == "https://www.facebook.com/p/2" and r["street"] == "b" and r["ts"] == T0 + 20, r)
ck(r["approved_at"].startswith("2026-12-08T") and r["approved_at"].endswith("+00:00"), r["approved_at"])
# אחת פתוחה לנכס — בקשה חדשה מחליפה חשבון ומצב (replace=True), או Exists (replace=False)
try:
    S.request("K2", "nadav", "now", "דנה", "0542222222", T0 + 30, replace=False); ck(False, "exists")
except R.Exists:
    ck(True)
r2 = S.request("K2", "nadav", "now", "דנה", "0542222222", T0 + 30)
ck(r2["account"] == "nadav" and r2["mode"] == "now" and r2["approved_by"] == "דנה", r2)
ck(len(S.open_requests()) == 1, S.open_requests())
S.request("K4", "eli", "queue", "נדב", "0541111111", T0 + 40)
ck([x["property_key"] for x in S.open_requests()] == ["K2", "K4"], S.open_requests())

# בקשה פתוחה נשארת גם כשהנכס יוצא מהרשימה הבאה של הבוט (נסגרת רק ב-done)
S.set_queue([{"property_key": "K2"}], T0 + 50)
ck(len(S.open_requests()) == 2, "requests survive queue replace")
# וגם כשהפריט נחסם אחרי הבקשה — הבקשה נשארת, בקשת "עכשיו" חדשה נדחית
S.set_queue([{"property_key": "K2", "blocked_reason": "פורסם השבוע"}, {"property_key": "K4"}], T0 + 55)
ck(S.get("K2")["mode"] == "now", "blocked later keeps request")
try:
    S.request("K2", "eli", "now", "נדב", "0541111111", T0 + 56); ck(False, "blocked replace")
except R.Blocked:
    ck(True)

# --- cancel ---
ck(S.cancel("NOPE", "נדב", T0 + 60) is None, "cancel missing")
c = S.cancel("K4", "נדב", T0 + 60)
ck(c and c["property_key"] == "K4" and c["status"] == "cancelled" and c["cancelled_by"] == "נדב", c)
ck([x["property_key"] for x in S.open_requests()] == ["K2"], S.open_requests())

# --- close (done עם repost=true) ---
ck(S.close("K4", T0 + 70) is None, "close cancelled → None")
d = S.close("K2", T0 + 70)
ck(d and d["status"] == "done" and d["closed_ts"] == T0 + 70, d)
ck(S.open_requests() == [] and S.get("K2") is None, "closed")
ck(S.close("K2", T0 + 71) is None, "close twice → None")
# סגירה לפי קישור (פוסט ישן שהמפתח שלו לא נפתר)
S.set_queue([{"property_key": "K5", "fb_url": "https://www.facebook.com/p/5"}], T0 + 80)
S.request("K5", "eli", "queue", "נדב", "0541111111", T0 + 81)
ck(S.close_by_url("https://www.facebook.com/p/zzz", T0 + 82) == [], "url miss")
ck([x["property_key"] for x in S.close_by_url("https://www.facebook.com/p/5/?ref=x", T0 + 82)] == ["K5"], "url hit")
ck(S.open_requests() == [], "closed by url")

# --- היסטוריה: נשמרת 30 יום ונגזמת ---
h = S.history()
ck([x["status"] for x in h] == ["cancelled", "done", "done"], h)
S.set_queue([], T0 + R.HISTORY_DAYS * 86400 + 100)
ck(S.history() == [], S.history())

# --- [I1] הבוט מקבל רק בקשות שהנכס שלהן ברשימה הנוכחית, לא חסום ולא פג (14 יום) ---
S2 = R.Store(os.path.join(TMP, "b.json"))
S2.set_queue([{"property_key": "A"}, {"property_key": "B"}, {"property_key": "C"}], T0)
for pk in ("A", "B", "C"):
    S2.request(pk, "eli", "queue", "x", "", T0)
S2.set_queue([{"property_key": "A"}, {"property_key": "B", "blocked_reason": "פורסם השבוע"}], T0 + 10)   # C ירד, B חסום
ck([r["property_key"] for r in S2.eligible(T0 + 20)] == ["A"], S2.eligible(T0 + 20))
q2 = S2.queue()
ck(R.held(S2.get("A"), q2, T0 + 20) == "" and R.held(S2.get("B"), q2, T0 + 20) == "blocked"
   and R.held(S2.get("C"), q2, T0 + 20) == "gone", "held reasons")
EXP = T0 + R.EXPIRE_DAYS * 86400
ck(S2.eligible(EXP - 1) and S2.eligible(EXP) == [], "expires at 14 days")
ck(R.held(S2.get("A"), q2, EXP) == "expired" and R.held(S2.get("C"), q2, EXP) == "expired", "expired wins")
ck(len(S2.open_requests()) == 3, "expired still open (shown on screen, cancellable)")
# בקשה חדשה על בקשה שפגה — מותרת גם בלי replace (גם לסוכן)
r3 = S2.request("A", "eli", "now", "y", "", EXP + 5, replace=False)
ck(r3["approved_by"] == "y" and [r["property_key"] for r in S2.eligible(EXP + 6)] == ["A"], r3)
# אחרי 30 יום מהיצירה — נסגרת לבד להיסטוריה כ-expired
S2.set_queue([{"property_key": "A"}], T0 + R.CLOSE_DAYS * 86400 + 1)
ck(S2.get("B") is None and S2.get("C") is None and S2.get("A") is not None, S2.open_requests())
ck(sorted(h["status"] for h in S2.history()) == ["expired", "expired"], S2.history())

# --- [ביקורת] done סוגר רק בקשה שנוצרה לפני שה-done הגיע (before) ---
S3 = R.Store(os.path.join(TMP, "c.json"))
S3.set_queue([{"property_key": "A", "fb_url": "https://www.facebook.com/p/a"}], T0)
S3.request("A", "eli", "queue", "x", "", T0 + 100)
ck(S3.close("A", T0 + 101, before=T0 + 50) is None and S3.get("A"), "newer request survives close")
ck(S3.close_by_url("https://www.facebook.com/p/a", T0 + 101, before=T0 + 50) == [] and S3.get("A"), "newer survives url close")
ck(S3.close("A", T0 + 102, before=T0 + 101)["status"] == "done" and S3.get("A") is None, "older request closed")

# --- קובץ פגום → StoreError, עותק .bad, ולא נדרס ---
BAD = '{"queue": {"ts": 1, "items": ['
open(path, "w").write(BAD)
for fn in (lambda: S.queue(), lambda: S.open_requests(), lambda: S.set_queue([], T0),
           lambda: S.request("K1", "eli", "queue", "", "", T0)):
    try:
        fn(); ck(False, "no StoreError")
    except R.StoreError:
        ck(True)
ck(open(path).read() == BAD, "corrupt file untouched")
ck(any(f.startswith("fb_repost.json.bad-") for f in os.listdir(TMP)), os.listdir(TMP))
open(path, "w").write("[1,2]")
try:
    S.queue(); ck(False, "list root")
except R.StoreError:
    ck(True)
print("OK", n)

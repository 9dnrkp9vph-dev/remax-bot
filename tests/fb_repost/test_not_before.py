# tests/fb_repost/test_not_before.py — [08/12 אייל] fb_repost.py: "לא לפני" (not_before), תוקף מ-not_before,
# בקשה לנכס שהבוט עוד לא פרסם (item), תור מותר על נכס חסום, ומה הבוט מקבל (eligible עם active/today/first_time)
import os, sys, json, tempfile, warnings; warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import fb_repost as R

T0 = 1796716800.0   # 08/12/2026 08:00 UTC = 10:00 שעון ישראל
ck(R.il_date(T0) == "2026-12-08", R.il_date(T0))
ck(R.il_date(1796767200.0 - 1) == "2026-12-08" and R.il_date(1796767200.0) == "2026-12-09", "IL midnight (22:00 UTC)")

# --- חלון התאריכים: היום עד +60, פורמט YYYY-MM-DD ---
ck(R.valid_not_before("2026-12-08", "2026-12-08") and R.valid_not_before("2027-02-06", "2026-12-08"), "window edges")
for bad in ("2026-12-07", "2027-02-07", "08/12/2026", "2026-13-01", "", None, "2026-12-8x"):
    ck(not R.valid_not_before(bad, "2026-12-08"), ("bad window", bad))

TMP = tempfile.mkdtemp(prefix="fbrepost_nb_")
S = R.Store(os.path.join(TMP, "fb_repost.json"))
S.set_queue([{"property_key": "A", "fb_url": "https://www.facebook.com/p/a"},
             {"property_key": "B", "fb_url": "https://www.facebook.com/p/b", "blocked_reason": "פורסם השבוע"}], T0)

# --- not_before נשמר; ברירת מחדל = היום (שעון ישראל) ---
r = S.request("A", "eli", "queue", "x", "", T0)
ck(r["not_before"] == "2026-12-08", r)
r = S.request("A", "eli", "queue", "x", "", T0, not_before="2026-12-20")
ck(r["not_before"] == "2026-12-20", r)

# --- חסום: "עכשיו" נדחה, "לתור" מותר (יוצא אחרי שהחסימה תסתיים) ---
try:
    S.request("B", "eli", "now", "x", "", T0); ck(False, "now on blocked")
except R.Blocked:
    ck(True)
rb = S.request("B", "eli", "queue", "x", "", T0)
ck(rb["mode"] == "queue" and S.get("B"), rb)

# --- נכס שהבוט עוד לא פרסם: item עם קישור לפוסט בדף; בלי קישור → NoPost; בלי item → NotFound ---
try:
    S.request("C", "eli", "queue", "x", "", T0); ck(False, "no item")
except R.NotFound:
    ck(True)
try:
    S.request("C", "eli", "queue", "x", "", T0, item={"street": "נץ 5", "fb_url": ""}); ck(False, "no post")
except R.NoPost:
    ck(True)
rc = S.request("C", "eli", "queue", "x", "", T0,
               item={"street": "נץ 5", "city": "חיפה", "agent": "נדב", "fb_url": "https://www.facebook.com/p/c"})
ck(rc["fb_url"] == "https://www.facebook.com/p/c" and rc["street"] == "נץ 5" and rc["agent"] == "נדב", rc)
# פריט התור גובר על item
ra = S.request("A", "eli", "queue", "x", "", T0, item={"fb_url": "https://www.facebook.com/p/zzz"})
ck(ra["fb_url"] == "https://www.facebook.com/p/a", ra)

# --- מה הבוט מקבל ---
q = S.queue()
ACT = {"A", "B", "C"}
el = lambda now, today=None, active=ACT: {r["property_key"]: r for r in S.eligible(now, today=today, active=active)}
e = el(T0)
ck(set(e) == {"A", "C"}, e)                                    # B חסום; A עם "לא לפני" 20/12? — A הוחלף ב-ra (היום)
ck(e["A"]["first_time"] is False and e["C"]["first_time"] is True, e)
ck(e["C"]["not_before"] == "2026-12-08", e["C"])
# not_before עתידי — לא יוצא עד היום הזה; date של הבוט = "היום"
S.request("A", "eli", "queue", "x", "", T0, not_before="2026-12-20")
ck("A" not in el(T0), "future hidden")
ck(R.held(S.get("A"), q, T0) == "future", R.held(S.get("A"), q, T0))
ck("A" in el(T0, today="2026-12-20") and "A" not in el(T0, today="2026-12-19"), "date param")
# לא ברשימת הבוט ולא בנכסים הפעילים → gone; active=None (לא ידוע) → gone (זהיר)
ck("C" not in el(T0, active={"A", "B"}), "inactive not in queue → held")
ck(R.held(S.get("C"), q, T0, active={"A"}) == "gone", "gone")
ck(R.held(S.get("C"), q, T0) == "gone", "active unknown → gone")
ck(R.held(S.get("C"), q, T0, active=ACT) == "", "active + post → sent")
# חסום שנפתח → יוצא; בתור הוא עדיין חסום → held=blocked
ck(R.held(S.get("B"), q, T0, active=ACT) == "blocked", "blocked held")
S.set_queue([{"property_key": "A", "fb_url": "https://www.facebook.com/p/a"},
             {"property_key": "B", "fb_url": "https://www.facebook.com/p/b"}], T0 + 60)
ck("B" in el(T0 + 60), "unblocked → sent")

# --- תוקף: 14 יום מ-not_before (לא מהיצירה); סגירה אחרי 30 יום מ-not_before ---
S2 = R.Store(os.path.join(TMP, "b.json"))
S2.set_queue([{"property_key": "F", "fb_url": "https://www.facebook.com/p/f"}], T0)
S2.request("F", "eli", "queue", "x", "", T0, not_before="2026-12-28")   # 20 יום קדימה
start = R.day_start("2026-12-28")
ck(start == 1798408800.0, start)   # 28/12/2026 00:00 שעון ישראל = 27/12 22:00 UTC
ck(R.held(S2.get("F"), S2.queue(), T0 + 15 * 86400, today="2026-12-28") == "", "not expired 15 days after creation")
ck(R.held(S2.get("F"), S2.queue(), start + 14 * 86400 - 1, today="2027-01-10") == "", "valid until 14 days")
ck(R.held(S2.get("F"), S2.queue(), start + 14 * 86400, today="2027-01-11") == "expired", "expired from not_before")
S2.set_queue([{"property_key": "F"}], T0 + 31 * 86400)   # 31 יום מהיצירה, 11 מ-not_before
ck(S2.get("F") is not None, "not pruned 31 days after creation")
S2.set_queue([{"property_key": "F"}], start + R.CLOSE_DAYS * 86400)
ck(S2.get("F") is None and S2.history()[-1]["status"] == "expired", S2.history())

# --- תאימות לקובץ ישן: בקשה בלי not_before → מהיצירה (ts) ---
p3 = os.path.join(TMP, "old.json")
json.dump({"queue": {"ts": T0, "items": [{"property_key": "O", "fb_url": "https://www.facebook.com/p/o"}]},
           "requests": {"O": {"property_key": "O", "fb_url": "https://www.facebook.com/p/o", "account": "eli",
                              "mode": "queue", "approved_by": "x", "approved_at": "2026-12-08T08:00:00+00:00",
                              "ts": T0}}, "history": []}, open(p3, "w"))
S3 = R.Store(p3)
e3 = S3.eligible(T0 + 10, active={"O"})
ck([r["property_key"] for r in e3] == ["O"] and e3[0]["not_before"] == "2026-12-08", e3)
ck(R.held(S3.get("O"), S3.queue(), T0 + 14 * 86400) == "expired", "old: 14 days from ts")
ck(R.held(S3.get("O"), S3.queue(), T0 + 14 * 86400 - 1) == "", "old: valid before")
print("OK", n)

# tests/fb_repost/test_docs.py — [08/12] התיעוד לבוט (queue / approved) ושורת יומן ההחלטות
import os, re, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

doc = open(os.path.join(ROOT, "docs", "fb-bot-api.md"), encoding="utf-8").read()
ck("### POST /v2/api/fbbot/queue" in doc and "### GET /v2/api/fbbot/approved" in doc, "both routes documented")
q = doc[doc.index("### POST /v2/api/fbbot/queue"):]
for t in ('"items"', '"property_key"', '"fb_url"', '"suggested_account"', '"street"', '"city"', '"agent"',
          '"last_round_at"', '"last_round_groups"', '"blocked_reason"', "מחליפה", "2000", '"count"',
          '"approved"', '"mode"', '"now"', '"queue"', '"approved_by"', '"approved_at"', "date=",
          '"repost": true', "נסגרת", "bad_request", "403", "503", '"store"', '"reason": "repost"'):
    ck(t in q, ("doc missing", t))
a = doc[doc.index("### GET /v2/api/fbbot/approved"):]
for t in ("ברשימה הנוכחית", "לא חסום", "14 יום", "30 יום", "expired", "פג תוקף"):
    ck(t in a, ("approved doc missing", t))
ck("בקשה פתוחה לנכס כזה לא נמחקת: היא נשארת ב-`approved`" not in doc, "old wording removed")
ck("1800" not in doc and "5–15" not in doc, "constraints of test_docs (fb_accounts)")
ck(not re.search(r"[A-Za-z0-9+/]{40,}={0,2}", doc), "looks like a real key")
cl = open(os.path.join(ROOT, "CLAUDE.md"), encoding="utf-8").read()
ck(any(l.startswith("- 08/12:") and "/v2/fbrepost" in l and "fbbot/queue" in l and "fbbot/approved" in l
       for l in cl.splitlines()), "CLAUDE.md decision line")
# [08/12 אייל] כל הנכסים הפעילים: first_time, not_before, הבוט בלי לוגיקת תאריכים, מרקטפלייס לפי כלל הבוט
for t in ('"first_time": true', '"not_before"', "first_time", "לא לפני", "מרקטפלייס", "date",
          "לא צריך לבדוק תאריכים", "פוסט בדף העסקי", "14 יום מ-`not_before`"):
    ck(t in a, ("approved doc missing (08/12)", t))
ck("`date` מתקבל לידיעה בלבד" not in doc, "old date wording removed")
ck("בקשה חדשה נדחית" not in doc, "old blocked wording removed")
ck(any(l.startswith("- 08/12:") and "first_time" in l and "לא לפני" in l and "/v2/fbrepost" in l
       for l in cl.splitlines()), "CLAUDE.md decision line (all properties)")
# [ביקורת C1] נכס לא פעיל לא יוצא גם כשהוא ברשימת הבוט; גיליון שלא נקרא → רשימה ריקה עם note
for t in ('"note": "office_unavailable"', "גם אם הוא עדיין ברשימה", "property_key` של הפריטים", "כבר לא פעיל"):
    ck(t in a, ("approved doc missing (C1)", t))
for t in ("blocked_seen", "השעון עומד"):   # [ביקורת I3]
    ck(t in doc, ("doc missing (I3)", t))
# [08/12 אייל] לא פחות מ-2 תמונות אמיתיות
for t in ("2 תמונות אמיתיות", "few_images", "תמונות בקרוב"):
    ck(t in a, ("approved doc missing (images)", t))
ck(any(l.startswith("- 08/12:") and "כל הנכסים הפעילים" in l and "2+ תמונות אמיתיות" in l for l in cl.splitlines()), "CLAUDE images")
print("OK", n)

# tests/crm/test_review_invoices.py — [02/12 אייל] בקשת ביקורת לכל מי שקיבל חשבונית מעל 10,000 ₪, שבוע אחרי החשבונית;
# לא לסוכנים / אנשי צוות / מנהלים; היסטוריה 20 ביום; בלי כפילויות מול מי שכבר קיבל בקשה (גם מהעסקאות).
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
import _load
from _load import ck
ns = _load.load("review_inv_queue", "review_inv_message", "review_inv_name_index", "review_phone", "crm_ts", "inv_parse_dt",
                 "inv_name_key", "_crm_int", "review_inv_act", extra={"os": os})
Q, M, NI, ACT = ns["review_inv_queue"], ns["review_inv_message"], ns["review_inv_name_index"], ns["review_inv_act"]
NOW = 1_800_000_000.0
DAY = 86400
def iso(ep):
    import datetime
    return datetime.datetime.utcfromtimestamp(ep).strftime("%Y-%m-%dT%H:%M:%S+00:00")
def inv(i, phone="0541234567", amount=22000, days=8, name="כהן דנה", typ="חשבונית מס קבלה", line="שכ\"ט מתווך קונה הנוטר 18"):
    return {"row_hash": "h%d" % i, "client_name": name, "phone": phone, "amount": amount, "created_at": iso(NOW - days * DAY),
            "doc_type": typ, "doc_num": "01/%04d" % i, "charge_line": line}

rows = [inv(1, days=9),                                         # בתור
        inv(2, phone="0522222222", days=3),                      # עוד לא עברו 7 ימים
        inv(3, phone="0523333333", amount=10000),                # לא מעל 10,000
        inv(4, phone="0524444444", amount="15,500", days=20),    # סכום כטקסט — בתור
        inv(5, phone="0525555555", typ="חשבונית מס זיכוי"),      # זיכוי — לא
        inv(6, phone="048008283"),                               # קווי — לא
        inv(7, phone="0527777777", name="והשקעות נדלן פמילי"),   # חברת המשרד — לא
        inv(8, phone="0505709865", name="לקוח כלשהו"),           # טלפון של איש צוות — לא
        inv(9, phone="0529999999", name="רייזר נדב"),            # שם של סוכן (בכל סדר מילים) — לא
        inv(10, phone="054-123-4567", days=30),                  # אותו טלפון כמו 1 — פעם אחת (החדשה קודם)
        inv(11, phone="0531111111", days=400),                   # היסטוריה ישנה — בתור (בסוף)
        inv(12, phone="0532222222"),                             # כבר קיבל בקשה (עסקה או חשבונית) — לא
        ] + [inv(20 + k, phone="0534354567", name=nm) for k, nm in enumerate(["א ב", "ג ד", "ה ו", "ז ח"])]  # טלפון משותף ל-4 שמות — לא
staff_p9 = {"505709865"}
staff_names = {ns["inv_name_key"]("נדב רייזר")}
q = Q(rows, staff_p9, staff_names, {"532222222"}, NOW, 50)
ck([r["row_hash"] for r in q] == ["h1", "h4", "h11"], [r["row_hash"] for r in q])
ck([r["row_hash"] for r in Q(rows, staff_p9, staff_names, set(), NOW, 2)] == ["h12", "h1"], "max_n + newest first")
ck(Q(rows, staff_p9, staff_names, {"532222222"}, NOW, 50, min_amount=20000)[0]["row_hash"] == "h1", "min_amount env")

# הצד מתוך שורת החיוב
ck(ACT("שכ\"ט מתווך קונה עופרה חזה 14") == "בקניית הנכס" and ACT("שכ\"ט מתווך מוכר פרישמן 3") == "במכירת הנכס", "act")
ck(ACT("דמי תיווך שוכר") == "בשכירת הדירה" and ACT("משכיר") == "בהשכרת הנכס" and ACT("עמלה") == 'בעסקת הנדל"ן', "act2")

# שם פרטי: רק כשהשם נמצא בקונים/חתימות/עסקאות (שם בחשבונית לפעמים הפוך — 'כהן דנה')
idx = NI([{"name": "דנה כהן"}], [{"client_name": "אבי לוי"}], [])
m = M(inv(1), "רימקס פמילי", "https://g.page/r/x/review", idx, "רפי דה פיצ'וטו")
ck(m.startswith("שלום דנה, כאן רפי דה פיצ'וטו מרימקס פמילי.") and "בקניית הנכס" in m and "https://g.page/r/x/review" in m
   and m.rstrip().endswith("רפי דה פיצ'וטו"), m)
m2 = M(inv(2, name="פרסמן אריאל"), "רימקס פמילי", "https://g.page/r/x/review", idx, "")
ck(m2.startswith("שלום, כאן צוות רימקס פמילי.") and "היה לנו תענוג ללוות אתכם" in m2 and m2.rstrip().endswith("צוות רימקס פמילי"), m2)
ck("שלום, כאן מאור קבלי." in M(inv(3, name="x y"), "", "https://l", {}, "מאור קבלי + ליאור גרונפינקל"), "agent first of team, no office")
# העסקאות לא שולחות שוב למי שקיבל בקשה מחשבונית
ns2 = _load.load("review_queue", "review_phone", "crm_ts", "inv_parse_dt", "review_max_age_days", extra={"os": os})
dr = [{"id": "1", "client_phone": "0541234567", "side": "קונה", "year": 2026, "deal_date": "2026-10-01", "created_at": iso(NOW - 8 * DAY)}]
ck(len(ns2["review_queue"](dr, {}, NOW, 10, max_age_days=0)) == 1 and ns2["review_queue"](dr, {}, NOW, 10, max_age_days=0, extra_p9={"541234567"}) == [], "deal skips invoice phones")
print("ok", _load.n)

# סימון ב-CRM (מקבלי מסמכים): לפי טלפון הלקוח
ns3 = _load.load("crm_inv_review", "review_phone", "CRM_MODULES", "CRM_VIEWS", extra={"os": os})
import datetime
from zoneinfo import ZoneInfo
dd = lambda ep: datetime.datetime.fromtimestamp(ep, ZoneInfo("Asia/Jerusalem")).strftime("%d/%m")
recs = [{"key": "iv:a", "phone": "054-1234567"}, {"key": "iv:b", "phone": "0541234567"}, {"key": "iv:c", "phone": "0522222222"},
        {"key": "iv:d", "phone": "0523333333"}, {"key": "iv:e", "phone": "0524444444"}, {"key": "iv:f", "phone": ""}]
inv_sent = {"541234567": {"ts": NOW - DAY, "r": "sent"}, "522222222": {"ts": NOW, "r": "fail"}}
deal_sent = {"d:1": {"p9": "523333333", "ts": NOW - 5 * DAY, "r": "sent"}}
ns3["crm_inv_review"](recs, inv_sent, deal_sent, {"iv:e"}, NOW)
ck([r["review"] for r in recs] == ["נשלח " + dd(NOW - DAY)] * 2 + ["נכשל", "נשלח " + dd(NOW - 5 * DAY) + " (עסקה)", "ממתין", ""],
   [r["review"] for r in recs])
ck(any(c[0] == "review" for c in ns3["CRM_MODULES"]["invoices"]["columns"]) and "review" in ns3["CRM_MODULES"]["invoices"]["default_cols"], "column")
V = ns3["CRM_VIEWS"]["invoices"]
ck(V["review_sent"](recs[3], 0) and V["review_due"](recs[4], 0) and not V["review_sent"](recs[2], 0), "views")
print("ok2", _load.n)

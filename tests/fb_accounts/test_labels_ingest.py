# tests/fb_accounts/test_labels_ingest.py — מפתחות החשבונות בבוט: תוויות במסך השיווק, ו-fb-ingest מקבל כל מפתח
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import fb_posts as FP

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

L = FP.ACCOUNT_LABELS
for k, v in (("eyal", "אייל"), ("eli", "אלי"), ("nadav", "נדב"), ("irena", "אירנה"), ("yarin", "ירין"),
             ("chai", "חי"), ("binyamin", "בנימין"), ("revital", "רויטל")):
    ck(L.get(k) == v, (k, L.get(k)))
# fb-ingest: כל מפתח (גם חדש) נשמר כמו שהוא, באותיות קטנות; מפתח סוכן a<9 ספרות גם
for acc in ("yarin", "chai", "binyamin", "revital", "a541234567", "Brand_New"):
    r = FP.norm_row({"timestamp": "2026-12-06T10:00:00", "account": acc, "platform": "group",
                     "target": "https://www.facebook.com/groups/123", "listing_url": "https://www.facebook.com/x/posts/1"})
    ck(r and r["account"] == acc.lower(), (acc, r))
rows, bad = FP.parse_payload({"rows": [{"timestamp": "2026-12-06T10:00:00", "account": "chai", "platform": "marketplace"}]})
ck(len(rows) == 1 and bad == 0 and rows[0]["account"] == "chai", (rows, bad))
print("OK", n)

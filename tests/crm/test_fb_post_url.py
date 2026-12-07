# tests/crm/test_fb_post_url.py — [07/12 אייל] קישור לפוסט שנוצר בקבוצה / למודעת המרקטפלייס (post_url)
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
for k, v in (("SUPABASE_URL", "https://sb.example.com"), ("SUPABASE_SERVICE_KEY", "dummy")):
    os.environ.setdefault(k, v)
import fb_posts as F
n = 0
def ck(c, m):
    global n; assert c, m; n += 1

BASE = {"timestamp": "2026-12-07T10:00:00+02:00", "account": "eli", "platform": "group", "target": "123",
        "status": "live", "listing_url": "https://www.facebook.com/remaxfamily1/posts/pfbidA", "note": "נץ 5, קרית אתא"}

# --- norm_row שומר post_url, מנוקה כמו listing_url ---
r = F.norm_row(dict(BASE, post_url="https://m.facebook.com/groups/123/posts/456/?ref=share#x"))
ck(r["post_url"] == "https://www.facebook.com/groups/123/posts/456", r)
# רק http(s) — קישור אחר (javascript: וכו') נזרק
ck(F.norm_row(dict(BASE, post_url="javascript:alert(1)"))["post_url"] == "", "non-http dropped")
r0 = F.norm_row(BASE)
ck(r0["post_url"] == "", r0)
# post_url לא משנה את המפתח — שורה שנשלחה קודם בלי קישור ואחר כך איתו מתעדכנת במקום
ck(r0["source_key"] == r["source_key"], "same key with/without post_url")
mp = F.norm_row(dict(BASE, platform="marketplace", post_url="https://www.facebook.com/marketplace/item/987654/?ref=x"))
ck(mp["post_url"] == "https://www.facebook.com/marketplace/item/987654", mp)
rows, bad = F.parse_payload({"csv": "timestamp,account,platform,listing_url,target,status,note,post_url\n"
                                     "2026-12-07T10:00:00+02:00,eli,group,,g1,live,x,https://www.facebook.com/groups/g1/posts/9\n"})
ck(len(rows) == 1 and rows[0]["post_url"] == "https://www.facebook.com/groups/g1/posts/9", rows)

# --- count(): רשימת הנכסים במסך השיווק נושאת את קישור המרקטפלייס האחרון ---
NOW = F._ts("2026-12-07T12:00:00+02:00")
data = [dict(F.norm_row(BASE), ts=NOW - 100),
        dict(F.norm_row(dict(BASE, platform="marketplace", post_url="https://www.facebook.com/marketplace/item/1")), ts=NOW - 50)]
out = F.count(data, NOW - 3600, NOW)
L = out["listings"][0]
ck(L["marketplace"] and L["mp_url"] == "https://www.facebook.com/marketplace/item/1", L)

# --- supabase: upsert נופל בחן כשהעמודה post_url עוד לא קיימת (לפני שאייל הריץ את ה-SQL) ---
import supabase_db as S
calls = []
def fake_bulk(table, rows, **kw):
    cols = set(rows[0].keys()) if rows else set()
    calls.append(cols)
    if "post_url" in cols and MISSING.get("post_url"):
        raise RuntimeError("column post_url does not exist")
    if "agent" in cols and MISSING.get("agent"):
        raise RuntimeError("column agent does not exist")
    return len(rows)
S._upsert_bulk = fake_bulk
row = F.norm_row(dict(BASE, agent="דנה כהן", post_url="https://www.facebook.com/groups/1/posts/2"))
MISSING = {}
ck(S.fb_posts_upsert([row]) == 1 and "post_url" in calls[-1] and "agent" in calls[-1], calls)
calls.clear(); MISSING = {"post_url": True}
ck(S.fb_posts_upsert([row]) == 1, calls)
ck("agent" in calls[-1] and "post_url" not in calls[-1], "post_url dropped, agent kept: %r" % calls)
calls.clear(); MISSING = {"post_url": True, "agent": True}
ck(S.fb_posts_upsert([row]) == 1 and not ({"agent", "post_url"} & calls[-1]), calls)
# בלי post_url בכלל — לא נשלחת העמודה (אין ניסיון מיותר)
calls.clear(); MISSING = {}
ck(S.fb_posts_upsert([F.norm_row(BASE)]) == 1 and "post_url" not in calls[0] and len(calls) == 1, calls)
# [M7] באצווה מעורבת — שורה בלי post_url לא שולחת את העמודה (לא דורסת קישור שמור בריק)
SENT = []
def rec_bulk(table, rows, **kw):
    if any("post_url" in r for r in rows) and MISSING.get("post_url"):
        raise RuntimeError("column post_url does not exist")
    cols = set(rows[0].keys()) if rows else set()
    ck(all(set(r.keys()) == cols for r in rows), "same columns within one PostgREST call")
    SENT.extend(rows)
    return len(rows)
S._upsert_bulk = rec_bulk
with_link = F.norm_row(dict(BASE, target="g1", post_url="https://www.facebook.com/groups/g1/posts/1"))
no_link = F.norm_row(dict(BASE, target="g2"))
MISSING = {}
ck(S.fb_posts_upsert([with_link, no_link]) == 2, SENT)
by = {r["source_key"]: r for r in SENT}
ck(by[with_link["source_key"]]["post_url"] == "https://www.facebook.com/groups/g1/posts/1", by)
ck("post_url" not in by[no_link["source_key"]], "no empty post_url sent: %r" % by[no_link["source_key"]])
# לפני ה-SQL — שתיהן נשמרות בלי העמודה
SENT.clear(); MISSING = {"post_url": True}
ck(S.fb_posts_upsert([with_link, no_link]) == 2 and not any("post_url" in r for r in SENT), SENT)
print("OK", n)

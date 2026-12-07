# tests/crm/test_fb_group_name.py — [07/12 אייל] שם הקבוצה (group_name) בשורות fb-ingest + עמודה חדשה בטבלה
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
for k, v in (("SUPABASE_URL", "https://sb.example.com"), ("SUPABASE_SERVICE_KEY", "dummy")):
    os.environ.setdefault(k, v)
import fb_posts as F
n = 0
def ck(c, m=""):
    global n
    if not c:
        print("FAIL", m); sys.exit(1)
    n += 1

BASE = {"timestamp": "2026-12-07T10:00:00+02:00", "account": "eli", "platform": "group", "target": "123",
        "status": "live", "listing_url": "https://www.facebook.com/remaxfamily1/posts/pfbidA", "note": "נץ 5, קרית אתא"}

# --- norm_row: שם הקבוצה נשמר, מנוקה מרווחים, חתוך ל-120, לא חלק מהמפתח ---
r = F.norm_row(dict(BASE, group_name="  דירות   למכירה  בקריות "))
ck(r["group_name"] == "דירות למכירה בקריות", r)
r0 = F.norm_row(BASE)
ck(r0["group_name"] == "", r0)
ck(r0["source_key"] == r["source_key"], "group_name not in key")
ck(len(F.norm_row(dict(BASE, group_name="א" * 300))["group_name"]) == 120, "trim 120")
rows, bad = F.parse_payload({"csv": "timestamp,account,platform,listing_url,target,status,note,group_name\n"
                                     "2026-12-07T10:00:00+02:00,eli,group,,g1,live,x,קבוצת הקריות\n"})
ck(len(rows) == 1 and rows[0]["group_name"] == "קבוצת הקריות", rows)

# --- supabase: עמודה group_name עם נפילה בחן לפני ה-SQL, בלי דריסת שם שמור בריק ---
import supabase_db as S
MISSING = {}
SENT = []
def rec_bulk(table, rows, **kw):
    for c in ("group_name", "post_url", "agent"):
        if any(c in x for x in rows) and MISSING.get(c):
            raise RuntimeError("column %s does not exist" % c)
    cols = set(rows[0].keys()) if rows else set()
    ck(all(set(x.keys()) == cols for x in rows), "same columns within one call")
    SENT.extend(rows)
    return len(rows)
S._upsert_bulk = rec_bulk
named = F.norm_row(dict(BASE, target="g1", group_name="קבוצה א"))
plain = F.norm_row(dict(BASE, target="g2"))
both = F.norm_row(dict(BASE, target="g3", group_name="קבוצה ג", post_url="https://www.facebook.com/groups/g3/posts/1"))
url_only = F.norm_row(dict(BASE, target="g4", post_url="https://www.facebook.com/groups/g4/posts/2"))
ck(S.fb_posts_upsert([named, plain, both, url_only]) == 4, SENT)
by = {x["source_key"]: x for x in SENT}
ck(by[named["source_key"]]["group_name"] == "קבוצה א" and "post_url" not in by[named["source_key"]], by[named["source_key"]])
ck("group_name" not in by[plain["source_key"]] and "post_url" not in by[plain["source_key"]], by[plain["source_key"]])
ck(by[both["source_key"]]["group_name"] == "קבוצה ג" and by[both["source_key"]]["post_url"].endswith("/g3/posts/1"), by[both["source_key"]])
ck("group_name" not in by[url_only["source_key"]] and by[url_only["source_key"]]["post_url"], by[url_only["source_key"]])
# לפני ה-SQL של group_name — נשמר בלי העמודה, post_url נשאר
SENT.clear(); MISSING = {"group_name": True}
ck(S.fb_posts_upsert([named, both]) == 2, SENT)
by = {x["source_key"]: x for x in SENT}
ck(not any("group_name" in x for x in SENT) and by[both["source_key"]].get("post_url"), SENT)
# גם בלי post_url ובלי agent — עדיין נשמר
SENT.clear(); MISSING = {"group_name": True, "post_url": True, "agent": True}
ck(S.fb_posts_upsert([dict(named, agent="דנה"), both]) == 2, SENT)
ck(not any({"group_name", "post_url", "agent"} & set(x) for x in SENT), SENT)
# --- [I1] group_name קיימת, post_url חסרה → נופלת רק post_url, group_name נשמר ---
SENT.clear(); MISSING = {"post_url": True}
ck(S.fb_posts_upsert([both]) == 1, SENT)
ck(SENT[-1].get("group_name") == "קבוצה ג" and "post_url" not in SENT[-1], SENT)
# הודעת PostgREST אמיתית (PGRST204 בגוף התשובה) — מזוהה לפי שם העמודה
class _Resp:
    def __init__(self, t): self.text = t
class _HTTPErr(Exception):
    def __init__(self, t): super().__init__("400 Client Error: Bad Request"); self.response = _Resp(t)
TRIES = []
def pgrst_bulk(table, rows, **kw):
    cols = set(rows[0].keys())
    TRIES.append(cols)
    if "group_name" in cols:
        raise _HTTPErr('{"code":"PGRST204","message":"Could not find the \'group_name\' column of \'fb_posts\' in the schema cache"}')
    return len(rows)
S._upsert_bulk = pgrst_bulk
ck(S.fb_posts_upsert([dict(both, agent="דנה")]) == 1, TRIES)
ck(len(TRIES) == 2 and {"post_url", "agent"} <= TRIES[-1] and "group_name" not in TRIES[-1], TRIES)
# --- [M3] שגיאה זמנית (timeout / 5xx) — לא מורידים עמודות בשקט; השגיאה עולה כמו קודם ---
TRIES.clear()
def boom_bulk(table, rows, **kw):
    TRIES.append(set(rows[0].keys()))
    raise _HTTPErr('{"message":"upstream timeout"}')
S._upsert_bulk = boom_bulk
try:
    S.fb_posts_upsert([dict(both, agent="דנה")]); ck(False, "should raise")
except Exception:
    ck(True)
ck(len(TRIES) == 1 and {"post_url", "group_name", "agent"} <= TRIES[0], TRIES)
TRIES.clear()
def to_bulk(table, rows, **kw):
    TRIES.append(1); raise TimeoutError("read timed out")
S._upsert_bulk = to_bulk
try:
    S.fb_posts_upsert([both]); ck(False, "should raise")
except TimeoutError:
    ck(True)
ck(len(TRIES) == 1, TRIES)
# "does not exist" על עמודה שאינה אופציונלית — לא מורידים כלום
TRIES.clear()
def other_bulk(table, rows, **kw):
    TRIES.append(1); raise RuntimeError('column "received_at" does not exist')
S._upsert_bulk = other_bulk
try:
    S.fb_posts_upsert([both]); ck(False, "should raise")
except RuntimeError:
    ck(True)
ck(len(TRIES) == 1, TRIES)
print("OK", n)

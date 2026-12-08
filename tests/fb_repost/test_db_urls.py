# tests/fb_repost/test_db_urls.py — [ביקורת I1] supabase_db: קישורי הפוסטים/הרילס בדף — עמודות צרות, רק מה שעלה בהצלחה
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
n = 0
def ck(c, m=""):
    global n
    if not c:
        print("FAIL", m); sys.exit(1)
    n += 1
import supabase_db as S
S.SB_OFFICE_ID = "off"
S.SUPABASE_URL = "https://sb.test"
class R:
    def __init__(s, j): s._j = j
    def raise_for_status(s): pass
    def json(s): return s._j
CALLS = []
def fget(url, headers=None, params=None, timeout=None):
    CALLS.append((url, dict(params or {})))
    return R([{"property_key": "a"}] if int((params or {}).get("offset", 0)) == 0 else [])
S.requests.get = fget
rows = S.social_urls_recent(90)
url, p = CALLS[-1]
ck(url.endswith("/rest/v1/social_posts") and rows == [{"property_key": "a"}], (url, rows))
ck(p["select"] == "property_key,fb_status,fb_permalink,created_at" and p["fb_status"] == "eq.ok", p)
ck(p["created_at"].startswith("gte.") and p["office_id"] == "eq.off" and p["order"] == "id.asc", p)
rows = S.video_urls_recent(90)
url, p = CALLS[-1]
ck(url.endswith("/rest/v1/social_videos"), url)
ck(p["select"] == "property_key,fb_reel_status,fb_reel_permalink,created_at" and p["fb_reel_status"] == "eq.ok", p)
ck(p["order"] == "id.asc", p)   # דפדוף יציב (created_at לא ייחודי)
print("OK", n)

# tests/goals/test_mkt_goals.py — [06/12 אייל] היעדים 'רילס וסטורי' ו'קבוצות ומרקטפלייס' נספרים מאותם נתונים
# ובאותו שיוך לסוכנים כמו מסך השיווק ב-CRM. python3 tests/goals/test_mkt_goals.py
import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import goals as g
import marketing_stats as mk
import fb_posts as fp

N = [0]
def ck(c, m=""):
    assert c, m
    N[0] += 1

NOW = 1796000000.0
iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(t))
amap = {"111": "דנה כהן", "222": "רון לוי"}

# ── רילס וסטורי: אותו סרטון בפייסבוק ובאינסטגרם = 1; רילס + סטורי = 2; לא עלה = 0 ──
videos = [
    {"property_key": "111", "decided_at": iso(NOW - 100), "fb_reel_status": "ok", "ig_reel_status": "ok",
     "fb_story_status": "ok", "ig_story_status": "failed"},
    {"property_key": "222", "created_at": iso(NOW - 200), "fb_reel_status": "failed", "ig_reel_status": "pending"},
    {"property_key": "999", "created_at": iso(NOW - 300), "ig_reel_status": "ok"},          # נכס בלי סוכן
]
vc = mk.video_credits(videos, amap.get)
ck(sorted((v["agent"], v["kind"]) for v in vc) == [("", "reels"), ("דנה כהן", "reels"), ("דנה כהן", "stories")], vc)
# אותה ספירה כמו מסך השיווק
tot = mk.count([], videos, [], [], NOW - 1000, NOW, amap.get)["totals"]
ck(tot["reels"]["n"] + tot["stories"]["n"] == len(vc), (tot, vc))

# ── קבוצות ומרקטפלייס: שורה לכל פרסום, עם הסוכן של הנכס ──
rows = [{"status": "live", "ts": NOW - 50, "listing_url": "https://fb.com/p/1", "platform": "groups", "account": "eli"},
        {"status": "pending", "ts": NOW - 40, "listing_url": "https://fb.com/p/1", "platform": "marketplace", "account": "eli"},
        {"status": "failed", "ts": NOW - 30, "listing_url": "https://fb.com/p/2", "platform": "groups"},
        {"status": "live", "ts": NOW - 20, "listing_url": "https://fb.com/p/3", "platform": "groups", "agent": "רון לוי"},
        {"status": "live", "ts": NOW - 70 * 86400, "listing_url": "https://fb.com/p/4", "platform": "groups", "agent": "יוסי ישן"}]
lc = fp.listing_credits(rows, lambda u: "דנה כהן" if u.endswith("/1") else "", {})
ck(sorted((x["key"], x["agent"]) for x in lc) == [("https://fb.com/p/1", "דנה כהן"), ("https://fb.com/p/1", "דנה כהן"),
                                                   ("https://fb.com/p/3", "רון לוי"), ("https://fb.com/p/4", "יוסי ישן")], lc)
# אותו שיוך כמו count() של מסך השיווק
ag = fp.count(rows[:4], NOW - 1000, NOW, lambda u: "דנה כהן" if u.endswith("/1") else "", {})["agents"]
ck(ag == {"דנה כהן": 1, "רון לוי": 1}, ag)

# ── mkt_build: מחוברים = 60 הימים האחרונים; בלי סוכן — לא נספר ──
b = g.mkt_build([], videos, rows, amap, lambda u: "דנה כהן" if u.endswith("/1") else "", {}, NOW)
ck(all(v["agent"] for v in b["videos"]) and len(b["videos"]) == 2, b["videos"])
ck(sorted(b["connected"]) == ["דנה כהן", "רון לוי"], b["connected"])         # יוסי — לפני 70 יום
ck(len(b["fbposts"]) == 4, b["fbposts"])

# ── mkt_src: כשל → החריגה בשלושתם; כשל בקבוצות בלבד → רילס וסטורי נשארים ──
e = RuntimeError("x")
ck(all(isinstance(v, RuntimeError) for v in g.mkt_src(e).values()), g.mkt_src(e))
s2 = g.mkt_src({"videos": [1], "fbposts": e, "connected": e})
ck(s2["videos"] == [1] and isinstance(s2["fbposts"], RuntimeError), s2)

# ── g_marketing: מטמון 5 דק', שיוך מ-effie_v2.mkt_attribution ──
class SB:
    calls = 0
    def enabled(self): return True
    def video_recent(self, d): SB.calls += 1; return videos
    def fb_posts_recent(self, d): return rows
    def social_recent(self, d): return []
import types
fake = types.ModuleType("effie_v2")
fake.mkt_attribution = lambda G, posts, vids: (amap, lambda u: "דנה כהן" if u.endswith("/1") else "", {}, True)
sys.modules["effie_v2"] = fake
G = {"_sbdb": SB(), "_canon_agent_name": lambda n: n}
g._MKT_BOX.update(t=0.0, v=None)
m1 = g.g_marketing(G, NOW)
m2 = g.g_marketing(G, NOW)
ck(SB.calls == 1 and m1 is m2 and sorted(m1["connected"]) == ["דנה כהן", "רון לוי"], (SB.calls, m1))
class SBfb(SB):
    def fb_posts_recent(self, d): raise RuntimeError("no table")
g._MKT_BOX.update(t=0.0, v=None)
m3 = g.g_marketing({"_sbdb": SBfb(), "_canon_agent_name": lambda n: n}, NOW)
ck(len(m3["videos"]) == 2 and isinstance(m3["fbposts"], RuntimeError), m3)
g._MKT_BOX.update(t=0.0, v=None)
print("mkt goals ok", N[0])

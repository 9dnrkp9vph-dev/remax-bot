# tests/crm/test_fb_posts.py — [30/11 אייל] פרסומי הגרוקבוט (קבוצות פייסבוק + מרקטפלייס) → מסך השיווק
import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import fb_posts as F
n = 0
def ck(c, m):
    global n; assert c, m; n += 1

# --- נרמול שורה ---
r = F.norm_row({"timestamp": "2026-11-25T19:05:00+02:00", "account": "Nadav", "platform": "group",
                "listing_url": "https://www.facebook.com/remaxfamily1/posts/pfbid0Pe9?x=1",
                "target": "589748856976291", "status": "pending", "note": "יקינטון, גבעת הרקפות, קרית ביאליק"})
ck(r and r["account"] == "nadav" and r["platform"] == "group" and r["status"] == "pending", r)
ck(abs(r["ts"] - 1795626300) < 2, r["ts"])
ck(r["listing_url"] == "https://www.facebook.com/remaxfamily1/posts/pfbid0Pe9", r["listing_url"])
ck(r["source_key"] and len(r["source_key"]) == 40, r["source_key"])
# אותו פרסום עם סטטוס אחר → אותו מפתח (live מחליף pending)
r2 = F.norm_row(dict(timestamp="2026-11-25T19:05:00+02:00", account="nadav", platform="group",
                     listing_url="https://www.facebook.com/remaxfamily1/posts/pfbid0Pe9/", target="589748856976291",
                     status="live", note="x"))
ck(r2["source_key"] == r["source_key"] and r2["status"] == "live", r2)
ck(F.norm_row({"account": "eyal", "platform": "group"}) is None, "no timestamp")
ck(F.norm_row({"timestamp": "zzz", "account": "eyal", "platform": "group"}) is None, "bad timestamp")
ck(F.norm_row({"timestamp": "2026-11-25T19:05:00+02:00", "account": "", "platform": "group"}) is None, "no account")
ck(F.norm_row({"timestamp": "2026-11-25T19:05:00+02:00", "account": "eli", "platform": "tiktok"}) is None, "bad platform")
mp = F.norm_row({"timestamp": "2026-11-25T19:05:00", "account": "eyal", "platform": "Marketplace", "status": "live"})
ck(mp and mp["platform"] == "marketplace" and mp["target"] == "marketplace", mp)
# backfill בלי קישור — המפתח לפי ההערה
b1 = F.norm_row({"timestamp": "2026-11-12T10:00:00+02:00", "account": "eli", "platform": "group", "target": "1", "note": "backfill: א"})
b2 = F.norm_row({"timestamp": "2026-11-12T10:00:00+02:00", "account": "eli", "platform": "group", "target": "1", "note": "backfill: ב"})
ck(b1["source_key"] != b2["source_key"], "backfill rows distinct")

# --- קליטת גוף הבקשה: JSON שורות / CSV ---
rows, bad = F.parse_payload({"rows": [{"timestamp": "2026-11-25T19:05:00+02:00", "account": "eli", "platform": "group", "target": "7"}, {"x": 1}]})
ck(len(rows) == 1 and bad == 1, (rows, bad))
csv_txt = ('timestamp,account,platform,listing_url,target,status,note\n'
           '2026-11-25T19:05:00+02:00,nadav,group,https://www.facebook.com/remaxfamily1/posts/pfbid1,589748856976291,pending,"יקינטון, גבעת הרקפות, קרית ביאליק"\n'
           '2026-11-25T19:06:00+02:00,eyal,marketplace,,marketplace,live,"נץ, קרית אתא"\n')
rows, bad = F.parse_payload({"csv": csv_txt})
ck(len(rows) == 2 and bad == 0 and rows[0]["note"] == "יקינטון, גבעת הרקפות, קרית ביאליק", rows)
rows, bad = F.parse_payload(csv_txt)
ck(len(rows) == 2, "raw csv text")
rows, bad = F.parse_payload([{"timestamp": "2026-11-25T19:05:00+02:00", "account": "eli", "platform": "group", "target": "7"}])
ck(len(rows) == 1, "plain list")

# --- ספירה ---
NOW = 1796148000            # 01/12/2026 20:00 ישראל
day0 = NOW - 3600
def row(ts, acc, plat, url, tgt, st, note):
    return F.norm_row(dict(timestamp=ts, account=acc, platform=plat, listing_url=url, target=tgt, status=st, note=note))
U1 = "https://www.facebook.com/remaxfamily1/posts/pfbidA"
U2 = "https://www.facebook.com/remaxfamily1/posts/pfbidB"
data = [
    {**row("2026-12-01T19:00:00+02:00", "eyal", "group", U1, "g1", "live", "נץ 5, קרית אתא"), "ts": day0},
    {**row("2026-12-01T19:01:00+02:00", "eyal", "group", U1, "g2", "pending", "נץ 5, קרית אתא"), "ts": day0 + 60},
    {**row("2026-12-01T19:02:00+02:00", "eyal", "marketplace", U1, "marketplace", "live", "נץ 5, קרית אתא"), "ts": day0 + 120},
    {**row("2026-12-01T19:03:00+02:00", "eli", "group", "", "g1", "live", "יוספטל, קרית ים"), "ts": day0 + 180},
    {**row("2026-12-01T19:04:00+02:00", "eli", "group", "", "g9", "failed", "יוספטל, קרית ים"), "ts": day0 + 240},
    {**row("2026-11-20T19:04:00+02:00", "nadav", "group", U2, "g1", "live", "יקינטון, גבעת הרקפות, קרית ביאליק"), "ts": NOW - 20 * 86400},
]
agent_of_url = {"https://www.facebook.com/remaxfamily1/posts/pfbidA": "דנה כהן"}.get
offices = [{"כתובת": "יוספטל 12", "עיר / ישוב": "קרית ים", "סוכן 1": "רפי"},
           {"כתובת": "יוספטל 3", "עיר / ישוב": "קרית ים", "סוכן 1": "רפי"},
           {"כתובת": "הרצל 1", "עיר / ישוב": "קרית ים", "סוכן 1": "אחר"}]
out = F.count(data, NOW - 7200, NOW, agent_of_url, F.address_index(offices))
T = out["totals"]
ck(T["groups"] == {"n": 3, "live": 2, "pending": 1} and T["marketplace"] == 1 and T["listings"] == 2, T)
acc = {a["key"]: a for a in out["accounts"]}
ck(acc["eyal"]["label"] == "אייל" and acc["eyal"]["groups"] == 2 and acc["eyal"]["marketplace"] == 1, acc)
ck(acc["eli"]["groups"] == 1 and acc["eli"]["label"] == "אלי", acc)
L = {x["note"]: x for x in out["listings"]}
ck(L["נץ 5, קרית אתא"]["groups"] == 2 and L["נץ 5, קרית אתא"]["marketplace"] and L["נץ 5, קרית אתא"]["agent"] == "דנה כהן", L)
ck(L["יוספטל, קרית ים"]["agent"] == "רפי", "address match, unique agent")
ck(out["agents"] == {"דנה כהן": 1, "רפי": 1}, out["agents"])
# חודש: גם נדב, ושיוך לא חד-משמעי לא נזקף
out2 = F.count(data, NOW - 40 * 86400, NOW, lambda u: "", F.address_index(offices + [{"כתובת": "יוספטל 9", "עיר / ישוב": "קרית ים", "סוכן 1": "שוש"}]))
ck(out2["totals"]["groups"]["n"] == 4 and {a["key"] for a in out2["accounts"]} == {"eyal", "eli", "nadav"}, out2["totals"])
ck("רפי" not in out2["agents"], "ambiguous street → not credited")
ck(F.count([], 0, NOW, None, {})["totals"] == {"groups": {"n": 0, "live": 0, "pending": 0}, "marketplace": 0, "listings": 0}, "empty")

# --- [30/11] שורות זהות ביומן = פרסומים נפרדים; סטטוס אחר = אותה שורה ---
same = dict(timestamp="2026-11-15T12:00:00+02:00", account="eli", platform="group", target="", note="backfill: יוספטל, קרית ים", status="live")
rows, bad = F.parse_payload({"rows": [same, dict(same), dict(same)]})
ck(len({r["source_key"] for r in rows}) == 3, "identical backfill rows kept apart")
rows, bad = F.parse_payload({"rows": [dict(same, status="pending"), dict(same, status="live")]})
ck(len({r["source_key"] for r in rows}) == 2, "identical rows, different status = two posts")
old_keys = {F.parse_payload({"rows": [dict(same, status=st)]})[0][0]["source_key"] for st in ("pending", "live")}
ck(old_keys <= {r["source_key"] for r in rows}, "keys from the first send are reused, not duplicated")
first, _ = F.parse_payload({"rows": [same]})
ck(first[0]["source_key"] == F.norm_row(same)["source_key"], "first copy keeps the old key")
# --- שם הסוכן מהבוט גובר; רחוב עם 'שדרות' וגרשיים; קרית חיים כשכונה של חיפה ---
ag = F.norm_row(dict(same, agent="רויטל גל"))
ck(ag["agent"] == "רויטל גל", ag)
o3 = F.count([dict(ag, ts=NOW - 60)], NOW - 3600, NOW, None, F.address_index(offices))
ck(o3["agents"] == {"רויטל גל": 1} and o3["listings"][0]["note"] == "יוספטל, קרית ים", o3)
idx = F.address_index([{"כתובת": "שד' מח״ל 4", "עיר / ישוב": "חיפה", "שכונה": "קרית חיים מערבית", "סוכן 1": "נדב רייזר"}])
ck(F.agent_from_note('שדרות מח"ל, קרית חיים', idx) == "נדב רייזר", idx)
ck(F.agent_from_note("נץ, קרית אתא", idx) == "", "no match")
print("fb_posts OK", n)

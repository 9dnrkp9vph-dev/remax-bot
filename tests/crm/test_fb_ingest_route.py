# tests/crm/test_fb_ingest_route.py — [30/11 אייל] קליטת פרסומי הגרוקבוט + הצגה במסך השיווק
import os, sys, json, re, subprocess, time, warnings; warnings.filterwarnings("ignore")
os.environ.setdefault("WARMUP_ON_BOOT", "0"); os.environ.setdefault("CLAUDE_API_KEY", "dummy-test"); os.environ.setdefault("DEALS_SYNC", "0")
os.environ["CRM_ALLOW_APP_TOKEN"] = "1"
os.environ["FB_INGEST_KEY"] = "secret-test-key"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
n = 0
def ck(c, m):
    global n; assert c, m; n += 1
import app as A
import social_sold
from datetime import datetime, timezone
now_iso = datetime.now(timezone.utc).isoformat()

A._web_auth = lambda: {"phone": "505709865", "name": "אייל שמול", "role": "admin"}
A._is_dev = lambda p: True
A.fetch_sheet_rows = lambda *a, **k: [{"מספר מודעה": "L:k1", "סוכן 1": "דנה כהן", "כתובת": "נץ 5", "עיר / ישוב": "קרית אתא"},
                                      {"מספר מודעה": "L:k2", "סוכן 1": "רפי", "כתובת": "יוספטל 12", "עיר / ישוב": "קרית ים"}]
A.fetch_sheet_rows_deal = lambda *a, **k: []
STORE = {}
class FakeSB:
    def enabled(s): return True
    def social_recent(s, days):
        return [{"property_key": "k1", "created_at": now_iso, "fb_status": "ok",
                 "fb_permalink": "https://www.facebook.com/remaxfamily1/posts/pfbidAAA", "fb_post_id": "750680235046279_1234567890123"}]
    def video_recent(s, days): return []
    def kit_list(s, agent_phone=None, days=90): return []
    def fb_posts_upsert(s, rows):
        for r in rows: STORE[r["source_key"]] = dict(r)
        return len(rows)
    def fb_posts_recent(s, days):
        return [dict(r, ts=datetime.fromtimestamp(r["ts"], timezone.utc).isoformat()) for r in STORE.values()]
A._sbdb = FakeSB()
class FakeSold:
    def all(s): return []
social_sold._DB = FakeSold()
c = A.app.test_client()
H = {"X-Ingest-Key": "secret-test-key"}
t0 = datetime.now(timezone.utc).isoformat()

# הרשאה
ck(c.post("/v2/api/marketing/fb-ingest", json={"rows": []}).status_code == 403, "no key")
ck(c.post("/v2/api/marketing/fb-ingest", json={"rows": []}, headers={"X-Ingest-Key": "x"}).status_code == 403, "bad key")
ck(c.post("/v2/api/marketing/fb-ingest", json={"rows": [{"x": 1}]}, headers=H).status_code == 400, "empty")

rows = [dict(timestamp=t0, account="eyal", platform="group", listing_url="https://www.facebook.com/remaxfamily1/posts/pfbidAAA",
             target="g1", status="pending", note="נץ 5, קרית אתא"),
        dict(timestamp=t0, account="eyal", platform="marketplace", listing_url="https://www.facebook.com/remaxfamily1/posts/pfbidAAA",
             target="marketplace", status="live", note="נץ 5, קרית אתא",
             post_url="https://www.facebook.com/marketplace/item/555\"x"),
        dict(timestamp=t0, account="eli", platform="group", listing_url="", target="g7", status="live", note="יוספטל, קרית ים")]
r = c.post("/v2/api/marketing/fb-ingest", json={"rows": rows}, headers=H)
ck(r.status_code == 200 and r.get_json()["saved"] == 3, r.get_json())
# שליחה חוזרת + pending→live — לא מכפיל
rows[0]["status"] = "live"
r = c.post("/v2/api/marketing/fb-ingest", json={"rows": rows}, headers=H)
ck(len(STORE) == 3 and sum(1 for v in STORE.values() if v["status"] == "live") == 3, STORE)
# CSV גולמי
csv_txt = "timestamp,account,platform,listing_url,target,status,note\n" + t0 + ",nadav,group,,g9,pending,\"יקינטון, קרית ביאליק\"\n"
r = c.post("/v2/api/marketing/fb-ingest", data=csv_txt, headers=dict(H, **{"Content-Type": "text/csv"}))
ck(r.status_code == 200 and len(STORE) == 4, (r.get_json(), len(STORE)))

j = c.get("/v2/api/crm/marketing?period=day").get_json()
F = j["fb"]
ck(F["totals"]["groups"] == {"n": 3, "live": 2, "pending": 1} and F["totals"]["marketplace"] == 1, F["totals"])
ag = {a["name"]: a for a in j["agents"]}
ck(ag["דנה כהן"]["fb"] == 1 and ag["דנה כהן"]["total"] == 2, ag)       # פוסט בעמוד + נכס בקבוצות
ck(ag["רפי"]["fb"] == 1 and ag["רפי"]["total"] == 1, ag)                # לפי רחוב+עיר
ck({a["label"] for a in F["accounts"]} == {"אייל", "אלי", "נדב"}, F["accounts"])

# --- [30/11] בורר סוכן ---
import effie_v2 as E0
E0_crm_roster = E0.crm_roster
E0.crm_roster = lambda G: ["דנה כהן", "רפי", "שוש בלי נכסים"]
jd = c.get("/v2/api/crm/marketing?period=day&agent=" + __import__("urllib.parse").parse.quote("דנה כהן")).get_json()
ck(jd["agent"] == "דנה כהן" and [a["name"] for a in jd["agents"]] == ["דנה כהן"], jd["agents"])
ck(jd["totals"]["posts"]["n"] == 1 and jd["fb"]["totals"]["groups"]["n"] == 1 and jd["fb"]["totals"]["marketplace"] == 1, jd["fb"]["totals"])
ck([x["note"] for x in jd["fb"]["listings"]] == ["נץ 5, קרית אתא"] and {a["label"] for a in jd["fb"]["accounts"]} == {"אייל"}, jd["fb"])
ck({"דנה כהן", "רפי", "שוש בלי נכסים"} <= set(jd["agentNames"]), jd["agentNames"])
jr = c.get("/v2/api/crm/marketing?period=day&agent=" + __import__("urllib.parse").parse.quote("רפי")).get_json()
ck(jr["totals"]["total"] == 0 and jr["fb"]["totals"]["groups"]["n"] == 1 and jr["agents"][0]["fb"] == 1, (jr["totals"], jr["agents"]))
js0 = c.get("/v2/api/crm/marketing?period=day&agent=" + __import__("urllib.parse").parse.quote("שוש בלי נכסים")).get_json()
ck(js0["agents"] == [] and js0["fb"]["totals"]["listings"] == 0, js0)
E0.crm_roster = E0_crm_roster

import effie_v2 as E
ck(any(a[0] == "fb_ingest" for a in E.CRM_AUTOMATIONS), "automation listed")
js = re.search(r"<script>(.*)</script>", E._CRM_MKT_HTML, re.S).group(1)
fn = re.search(r"function esc\(.*?\n(?=function segs)", js, re.S).group(0)
prog = fn + "\nvar j=" + json.dumps(j, ensure_ascii=False) + ";console.log(JSON.stringify({h:mkHtml(j),nofb:mkHtml({totals:{},agents:[]})}));"
out = json.loads(subprocess.run(["node", "-e", prog], capture_output=True, text=True, check=True).stdout)
h = out["h"]
ck("פוסטים בקבוצות פייסבוק" in h and "ממתין לאישור 1" in h and "מודעות מרקטפלייס" in h, h)
ck("לפי חשבון" in h and "<td>אלי</td>" in h and "נכסים שהופצו" in h and "נכסים בקבוצות" in h, h)
ck('href="https://www.facebook.com/remaxfamily1/posts/pfbidAAA"' in h, "listing link")
# [07/12] מודעת המרקטפלייס לחיצה (escaped)
ck('<a href="https://www.facebook.com/marketplace/item/555&quot;x" target="_blank" rel="noopener">כן</a>' in h, h)
ck("אין פרסומים בתקופה הזו" in out["nofb"], out["nofb"])
ck('id="ag"' in E._CRM_MKT_HTML and "&agent='+encodeURIComponent(AG)" in E._CRM_MKT_HTML, "agent picker on page")
print("fb_ingest_route OK", n)

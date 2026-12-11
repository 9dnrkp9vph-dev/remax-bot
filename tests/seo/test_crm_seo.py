# tests/seo/test_crm_seo.py — [SEO-AGENT Task 10] מודול 'קידום האתר' ב-CRM: הרשאות, אישור/עריכה/דחייה,
# כותרות, הסתרה, הגדרות, העלאת CSV של AI, הדף (בלי רשת; Flask test client על app.py האמיתי)
import os, sys, json, re, io, subprocess, warnings; warnings.filterwarnings("ignore")
os.environ.setdefault("WARMUP_ON_BOOT", "0"); os.environ.setdefault("CLAUDE_API_KEY", "dummy-test"); os.environ.setdefault("DEALS_SYNC", "0")
os.environ["CRM_ALLOW_APP_TOKEN"] = "1"
os.environ["SEO_AGENT"] = "0"     # בלי thread הלולאה בבדיקה
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
n = 0
def ck(c, m):
    global n; assert c, m; n += 1

import app as A
import effie_v2 as E
import seo_agent as S
import site_api


# --- חנויות מזויפות ---
# אותה קבוצת סטטוסים כמו ה-check ב-remax-family/supabase/migrations/20261211_seo.sql
ALLOWED = {"pending", "publishing", "approved", "rejected", "done"}
from datetime import datetime as _DT, timezone as _TZ, timedelta as _TD
def _now(): return _DT.now(_TZ.utc).isoformat()
class FakeStore:
    rows, seq = [], 0
    def __init__(s, sb=None): pass
    def add(s, kind, data, key=None, status="pending"):
        assert status in ALLOWED, "status not allowed by DB check: %s" % status
        FakeStore.seq += 1
        r = {"id": "id%d" % FakeStore.seq, "kind": kind, "key": key, "status": status, "data": json.loads(json.dumps(data)),
             "created_at": "2026-12-%02dT03:00:00+00:00" % min(28, FakeStore.seq), "updated_at": _now()}
        FakeStore.rows.append(r); return dict(r)
    def list(s, kind, status=None, limit=100, key=None):
        out = [json.loads(json.dumps(r)) for r in FakeStore.rows if r["kind"] == kind and (status is None or r["status"] == status)
               and (key is None or r["key"] == key)]
        return sorted(out, key=lambda r: r["created_at"], reverse=True)[:limit]
    def set(s, id, status=None, data=None, if_status=None, if_before=None):
        assert status is None or status in ALLOWED, "status not allowed by DB check: %s" % status
        for r in FakeStore.rows:
            if r["id"] == id:
                if if_status is not None and r["status"] != if_status: return False
                if if_before is not None and not r["updated_at"] < if_before: return False
                r["updated_at"] = _now()
                if status is not None: r["status"] = status
                if data is not None: r["data"] = json.loads(json.dumps(data))
                return True
        return False


class FakeSettings:
    puts, rows, down = [], [], False
    def __init__(s, sb=None): s.available = True
    def all(s):
        if FakeSettings.down:
            s.available = False; return []
        return [dict(r) for r in FakeSettings.rows]
    def put(s, kind, key, data, by):
        FakeSettings.puts.append((kind, key, json.loads(json.dumps(data)), by))
        FakeSettings.rows = [r for r in FakeSettings.rows if not (r["kind"] == kind and r["key"] == key)] + \
            [{"kind": kind, "key": key, "data": json.loads(json.dumps(data))}]
        return True


S.SeoStore = FakeStore
site_api.SettingsStore = FakeSettings
LOG, CFG = [], {"v2_seo": {"enabled": True, "per_week": 2}}
A._log_activity = lambda *a, **k: LOG.append(a)
A._load_config = lambda *a, **k: CFG
def _mut(fn):
    r = fn(CFG); return True, r
A._config_mutate = _mut
A._web_auth = lambda: {"phone": "505709865", "name": "אייל שמול", "role": "admin"}
A._is_dev = lambda p: True

PACK = {"median": 1850000, "deals": 12, "rooms": {"4": {"median": 1900000, "n": 5}}}
ART = {"title": "כמה שווה דירה בקרית ביאליק", "description": "נתונים מהעסקאות שסגרנו", "h1": "כמה שווה דירה בקרית ביאליק",
       "body_md": "## מה המחיר\nבעסקאות שסגרנו החציון היה 1,850,000 ₪, מתוך 12 עסקאות. [עוד](/נכסים/קרית-ביאליק)",
       "faq": [["כמה?", "כ-1.85 מיליון"], ["כמה עסקאות?", "12"], ["איפה?", "בקרית ביאליק"]],
       "slug": "כמה-שווה-דירה-בקרית-ביאליק", "city": "קרית ביאליק", "nb": "", "audience": "sellers"}
d1 = FakeStore().add("draft", {"topic": {"key": "sellers:worth:קרית ביאליק:", "title": ART["title"]}, "pack": PACK, "article": ART},
                     key="sellers:worth:קרית ביאליק:")
d2 = FakeStore().add("draft", {"topic": {"key": "buyers:guide:קרית ים:", "title": "מדריך"}, "pack": PACK,
                               "article": dict(ART, slug="madrich", title="מדריך קרית ים")}, key="buyers:guide:קרית ים:")
t1 = FakeStore().add("title", {"page": "/נכסים/קרית-ים", "url": "https://refamily.co.il/x", "impressions": 900, "ctr": 0.004,
                               "queries": ["דירות בקרית ים"], "title": "דירות למכירה בקרית ים — מחירים ונכסים",
                               "desc": "כל הדירות למכירה בקרית ים, עם מחירי העסקאות שסגרנו בשנה האחרונה."}, key="/נכסים/קרית-ים")
FakeStore().add("week", {"week": "week:2026-W49", "sources": {"gsc": "מחובר", "bing": "שגיאה (HTTP 403)"},
                         "gsc": {"clicks": 40, "impressions": 1200}, "contacts_google": {"now": 3, "prev": 1},
                         "ai": {"citations": 7}, "top_queries": [["דירות בקריות", 10, 300, 4.2]],
                         "article_pages": {"old-article": [5, 80]}}, key="week:2026-W49", status="done")
FakeSettings.rows = [{"kind": "article", "key": "old-article", "data": {"slug": "old-article", "title": "מאמר ישן", "status": "published",
                                                                          "published_at": "2026-11-01T08:00:00+00:00"}},
                     {"kind": "seo", "key": "titles", "data": {"/צוות": {"title": "הצוות שלנו", "desc": "x" * 30}}}]

c = A.app.test_client()

# 1) state — בעל המשרד
r = c.get("/v2/api/crm/seo/state"); j = r.get_json()
ck(r.status_code == 200 and j["ok"], (r.status_code, j))
ck({x["id"] for x in j["pending"]["drafts"]} == {d1["id"], d2["id"]} and "pack" not in j["pending"]["drafts"][0], j["pending"]["drafts"])
ck([x["id"] for x in j["pending"]["titles"]] == [t1["id"]], j["pending"]["titles"])
ck(j["published"][0]["slug"] == "old-article" and j["published"][0]["clicks"] == 5 and j["published"][0]["impressions"] == 80, j["published"])
ck(j["status"]["sources"] == {"gsc": "מחובר", "bing": "שגיאה (HTTP 403)"}, j["status"]["sources"])
ck(j["status"]["weeks"][0]["clicks"] == 40 and j["status"]["weeks"][0]["ai"] == 7 and j["status"]["weeks"][0]["contacts"] == 3, j["status"]["weeks"])
ck(j["settings"] == {"enabled": True, "per_week": 2} and j["me"]["edit"] is True, (j["settings"], j["me"]))

# 2) אישור טיוטה תקינה
r = c.post("/v2/api/crm/seo/approve", json={"id": d1["id"]}); j = r.get_json()
ck(r.status_code == 200 and j["ok"], j)
kind, key, data, by = FakeSettings.puts[-1]
ck(kind == "article" and key == ART["slug"] and data["status"] == "published" and data["author"] == "אייל שמול"
   and data["approved_by"] == "אייל שמול" and by == "אייל שמול", FakeSettings.puts[-1])
ck(data["published_at"] and data["updated_at"] and data["faq"] == ART["faq"] and data["body_md"] == ART["body_md"]
   and data["audience"] == "sellers" and data["city"] == "קרית ביאליק", data)
ck([x for x in FakeStore.rows if x["id"] == d1["id"]][0]["status"] == "approved", "draft approved")
ck(any("קידום האתר — פורסם: " + ART["title"] in str(a) for a in LOG), LOG)
pub_at = data["published_at"]
ck(data["draft_id"] == d1["id"] and "claim" not in [x for x in FakeStore.rows if x["id"] == d1["id"]][0]["status"], data)
# אישור שני של אותה טיוטה (כבר לא pending) → 404; תפיסה שנכשלה (מישהו אחר תפס באמצע) → 409
ck(c.post("/v2/api/crm/seo/approve", json={"id": d1["id"]}).status_code == 404, "approved twice")

# 3) עריכה עם מספר לא מוכר → אזהרה; force → פורסם
before = len(FakeSettings.puts)
ed = dict(ART, slug="madrich", body_md=ART["body_md"] + "\nבנוסף נמכרו 777 דירות.")
r = c.post("/v2/api/crm/seo/approve", json={"id": d2["id"], "article": ed}); j = r.get_json()
ck(j["ok"] is False and "777" in j["warn"] and len(FakeSettings.puts) == before, j)
ck([x for x in FakeStore.rows if x["id"] == d2["id"]][0]["status"] == "pending", "still pending")
r = c.post("/v2/api/crm/seo/approve", json={"id": d2["id"], "article": ed, "force": True}); j = r.get_json()
ck(j["ok"] and FakeSettings.puts[-1][2]["body_md"].endswith("777 דירות.") and FakeSettings.puts[-1][1] == "madrich", FakeSettings.puts[-1])
# טלפון בעריכה — חסום גם עם force
d3 = FakeStore().add("draft", {"topic": {"key": "k3"}, "pack": PACK, "article": dict(ART, slug="s3")}, key="k3")
r = c.post("/v2/api/crm/seo/approve", json={"id": d3["id"], "article": dict(ART, body_md="התקשרו 050-1234567"), "force": True})
ck(r.status_code == 400 and r.get_json()["ok"] is False, r.get_json())
ck(c.post("/v2/api/crm/seo/approve", json={"id": "nope"}).status_code == 404, "unknown id")

# 4) דחייה שומרת סיבה
r = c.post("/v2/api/crm/seo/reject", json={"id": d3["id"], "reason": "נושא לא רלוונטי"})
row = [x for x in FakeStore.rows if x["id"] == d3["id"]][0]
ck(r.get_json()["ok"] and row["status"] == "rejected" and row["data"]["reject_reason"] == "נושא לא רלוונטי"
   and row["data"]["topic"]["key"] == "k3", row)

# 5) כותרת — אישור במיזוג
r = c.post("/v2/api/crm/seo/title", json={"id": t1["id"], "approve": True}); j = r.get_json()
kind, key, data, _ = FakeSettings.puts[-1]
ck(j["ok"] and kind == "seo" and key == "titles" and "/צוות" in data and data["/נכסים/קרית-ים"]["title"].startswith("דירות למכירה"), data)
t2 = FakeStore().add("title", {"page": "/a", "title": "כותרת", "desc": "תיאור"}, key="/a")
r = c.post("/v2/api/crm/seo/title", json={"id": t2["id"], "approve": False, "reason": "לא טוב"})
ck(r.get_json()["ok"] and [x for x in FakeStore.rows if x["id"] == t2["id"]][0]["status"] == "rejected", "title reject")

# 6) הסתרה
r = c.post("/v2/api/crm/seo/hide", json={"slug": "old-article"})
ck(r.get_json()["ok"] and FakeSettings.puts[-1][2]["status"] == "hidden" and FakeSettings.puts[-1][2]["title"] == "מאמר ישן", FakeSettings.puts[-1])
ck(c.post("/v2/api/crm/seo/hide", json={"slug": "nope"}).status_code == 404, "hide unknown")

# 7) הגדרות
r = c.post("/v2/api/crm/seo/settings", json={"enabled": False, "per_week": 5})
ck(r.get_json()["ok"] and CFG["v2_seo"] == {"enabled": False, "per_week": 2}, CFG)

# 8) CSV של AI (daily) + קובץ שבור → 400
csv_txt = "Date,Citations,Cited Pages\n12/01/2026,3,2\n12/02/2026,4,1\n"
r = c.post("/v2/api/crm/seo/ai_csv", data={"file": (io.BytesIO(csv_txt.encode("utf-8-sig")), "daily.csv")}, content_type="multipart/form-data")
j = r.get_json()
ai = [x for x in FakeStore.rows if x["kind"] == "ai"]
ck(j["ok"] and j["kind"] == "daily" and ai and ai[-1]["data"]["rows"][0] == {"date": "2026-12-01", "citations": 3, "pages": 2}, (j, ai))
r = c.post("/v2/api/crm/seo/ai_csv", data={"file": (io.BytesIO(b"Date,Citations,Cited Pages\n12/01/2026\n"), "bad.csv")}, content_type="multipart/form-data")
ck(r.status_code == 400 and r.get_json()["ok"] is False and r.get_json()["reason"], r.get_json())

# 9) הדף
r = c.get("/v2/crm/seo")
page = r.get_data(as_text=True)
ck(r.status_code == 200 and 'dir="rtl"' in page and 'id="crmNav"' in page and "קידום האתר" in page, "page")

# 10) הרשאות במודול
ck("seo" in E.CRM_ACCESS_MODULES and "seo" not in E.CRM_OWNER_ONLY and E.CRM_MODULES["seo"]["editable"] == [], "access list")
ck("'seo'" in E._CRM_NAV_HTML, "nav group")
orig = E.crm_access_for
A._verify_crm_token = lambda t: ("", "viewer@test.local")
E.crm_access_for = lambda *a, **k: {"owner": False, "email": "viewer@test.local", "modules": ["seo"], "scope": "all",
                                    "export": False, "edit": False, "phone": "", "name": "צופה"}
H = {"X-Auth-Token": "tok"}
r = c.get("/v2/api/crm/seo/state", headers=H)
ck(r.status_code == 200 and r.get_json()["me"]["edit"] is False, r.get_json())
for path, body in (("approve", {"id": d1["id"]}), ("reject", {"id": d1["id"]}), ("title", {"id": t1["id"], "approve": True}),
                   ("hide", {"slug": "x"}), ("settings", {"enabled": True})):
    ck(c.post("/v2/api/crm/seo/" + path, json=body, headers=H).status_code == 403, path)
ck(c.post("/v2/api/crm/seo/ai_csv", data={"file": (io.BytesIO(csv_txt.encode()), "d.csv")}, headers=H,
          content_type="multipart/form-data").status_code == 403, "csv needs edit")
E.crm_access_for = lambda *a, **k: {"owner": False, "email": "viewer@test.local", "modules": ["calls"], "scope": "all",
                                    "export": False, "edit": True, "phone": "", "name": "אחר"}
ck(c.get("/v2/api/crm/seo/state", headers=H).status_code == 403, "no module → 403")
ck(c.post("/v2/api/crm/seo/approve", json={"id": d1["id"]}, headers=H).status_code == 403, "no module approve → 403")
E.crm_access_for = orig

# 11) markdown בדף — escaping, רק קישורים פנימיים (node)
js = re.search(r"<script>(.*?)</script>\s*</body>", S.SEO_CRM_HTML, re.S).group(1)
fn = re.search(r"function esc\(.*?\n(?=// --- end md)", js, re.S).group(0)
md = "## כותרת <b>\n**חזק** טקסט <img src=x onerror=alert(1)>\n- פריט [פנימי](/נכסים/א) [חיצוני](https://evil.com) [js](javascript:alert(1)) [כפול](//evil.com)\n\n| א | ב |\n|---|---|\n| 1 | <i>2</i> |"
out = subprocess.run(["node", "-e", fn + "\nconsole.log(mdHtml(" + json.dumps(md, ensure_ascii=False) + "));"],
                     capture_output=True, text=True, check=True).stdout
ck("<h2>" in out and "<strong>חזק</strong>" in out and "<img" not in out and "&lt;img" in out and "<b>" not in out, out)
ck('href="/נכסים/א"' in out and 'href="https' not in out and 'href="javascript' not in out and 'href="//' not in out, out)
ck("<table" not in out and "&lt;i&gt;2&lt;/i&gt;" in out, out)   # כמו באתר: טבלה = טקסט
# 13) [סבב תיקון 1] אישור: הגדרות האתר לא זמינות → 502; slug תפוס ע"י מאמר אחר → 409; slug ערוך → עובר
d4 = FakeStore().add("draft", {"topic": {"key": "k4"}, "pack": PACK, "article": dict(ART, slug="old-article")}, key="k4")
FakeSettings.down = True
n_put = len(FakeSettings.puts)
r = c.post("/v2/api/crm/seo/approve", json={"id": d4["id"]})
ck(r.status_code == 502 and len(FakeSettings.puts) == n_put, r.get_json())
FakeSettings.down = False
r = c.post("/v2/api/crm/seo/approve", json={"id": d4["id"]})
ck(r.status_code == 409 and r.get_json()["reason"] == "slug_taken" and "slug" in r.get_json()["msg"] and len(FakeSettings.puts) == n_put, r.get_json())
ck([x for x in FakeStore.rows if x["id"] == d4["id"]][0]["status"] == "pending", "not claimed")
r = c.post("/v2/api/crm/seo/approve", json={"id": d4["id"], "article": dict(ART, slug="מאמר חדש בקריות")})
ck(r.get_json()["ok"] and FakeSettings.puts[-1][1] == "מאמר-חדש-בקריות", FakeSettings.puts[-1][:2])
# אותו slug שנוצר ע"י אותה טיוטה — מותר, published_at נשמר
d5 = FakeStore().add("draft", {"topic": {"key": "k5"}, "pack": PACK, "article": dict(ART, slug="s5")}, key="k5")
FakeSettings.rows.append({"kind": "article", "key": "s5", "data": {"slug": "s5", "title": "x", "status": "published",
                                                                  "published_at": "2026-10-10T00:00:00+00:00", "draft_id": d5["id"]}})
r = c.post("/v2/api/crm/seo/approve", json={"id": d5["id"]})
ck(r.get_json()["ok"] and FakeSettings.puts[-1][2]["published_at"] == "2026-10-10T00:00:00+00:00", FakeSettings.puts[-1])
# תפיסה במקביל: מישהו תפס את הטיוטה בין הבדיקה לסימון → 409 ובלי כתיבה לאתר
d6 = FakeStore().add("draft", {"topic": {"key": "k6"}, "pack": PACK, "article": dict(ART, slug="s6")}, key="k6")
orig_set = FakeStore.set
def racing_set(self, id, status=None, data=None, if_status=None, if_before=None):
    if if_status == "pending":
        orig_set(self, id, status="publishing", data=dict(data or {}, claim="other"))
    return orig_set(self, id, status=status, data=data, if_status=if_status, if_before=if_before)
FakeStore.set = racing_set
n_put = len(FakeSettings.puts)
r = c.post("/v2/api/crm/seo/approve", json={"id": d6["id"]})
ck(r.status_code == 409 and r.get_json()["reason"] == "busy" and len(FakeSettings.puts) == n_put, r.get_json())
FakeStore.set = orig_set
# כשל כתיבה לאתר אחרי התפיסה → הטיוטה חוזרת ל-pending
d7 = FakeStore().add("draft", {"topic": {"key": "k7"}, "pack": PACK, "article": dict(ART, slug="s7")}, key="k7")
orig_put = FakeSettings.put
FakeSettings.put = lambda self, *a, **k: False
ck(c.post("/v2/api/crm/seo/approve", json={"id": d7["id"]}).status_code == 502, "put failed")
ck([x for x in FakeStore.rows if x["id"] == d7["id"]][0]["status"] == "pending", "reverted")
FakeSettings.put = orig_put

# 14) עריכת מאמר שפורסם — בדיקת מספרים מול ה-pack של הטיוטה (draft_id), warn/force, PII וקישור חיצוני חסומים
r = c.get("/v2/api/crm/seo/article?slug=" + ART["slug"])
ck(r.get_json()["ok"] and r.get_json()["article"]["draft_id"] == d1["id"], r.get_json())
LOG.clear()
pa = {"title": "כותרת חדשה", "body_md": ART["body_md"] + "\nועוד 1,850,000."}
r = c.post("/v2/api/crm/seo/edit", json={"slug": ART["slug"], "article": pa})
kd = FakeSettings.puts[-1][2]
ck(r.get_json()["ok"] and kd["title"] == "כותרת חדשה" and kd["draft_id"] == d1["id"] and kd["published_at"] == pub_at
   and kd["status"] == "published" and kd["faq"] == ART["faq"], kd)
ck(any("קידום האתר — נערך: כותרת חדשה" in str(a) and "אייל שמול" in str(a) for a in LOG), LOG)
n_put = len(FakeSettings.puts)
r = c.post("/v2/api/crm/seo/edit", json={"slug": ART["slug"], "article": {"body_md": "נמכרו 4,321 דירות"}})
ck(r.get_json()["ok"] is False and r.get_json()["warn"] and len(FakeSettings.puts) == n_put, r.get_json())
r = c.post("/v2/api/crm/seo/edit", json={"slug": ART["slug"], "article": {"body_md": "נמכרו 4,321 דירות"}, "force": True})
ck(r.get_json()["ok"] and FakeSettings.puts[-1][2]["body_md"] == "נמכרו 4,321 דירות", FakeSettings.puts[-1])
ck(c.post("/v2/api/crm/seo/edit", json={"slug": ART["slug"], "article": {"body_md": "חייגו 0501234567"}, "force": True}).status_code == 400, "pii")
ck(c.post("/v2/api/crm/seo/edit", json={"slug": ART["slug"], "article": {"body_md": "[x](https://evil.com)"}, "force": True}).status_code == 400, "ext")
ck(c.post("/v2/api/crm/seo/edit", json={"slug": ART["slug"], "article": {"slug": "other", "title": "t"}, "force": True}).get_json()["ok"]
   and FakeSettings.puts[-1][1] == ART["slug"], "slug not changed by edit")
ck(c.post("/v2/api/crm/seo/edit", json={"slug": "nope", "article": {"title": "x"}}).status_code == 404, "edit unknown")
# מאמר בלי draft_id (ישן) — כל מספר מזהיר
r = c.post("/v2/api/crm/seo/edit", json={"slug": "old-article", "article": {"body_md": "נמכרו 4,321 דירות"}})
ck(r.get_json()["warn"], r.get_json())

# 15) החזרה לאתר של מאמר מוסתר (old-article הוסתר בסעיף 6)
LOG.clear()
r = c.post("/v2/api/crm/seo/republish", json={"slug": "old-article"})
ck(r.get_json()["ok"] and FakeSettings.puts[-1][2]["status"] == "published" and FakeSettings.puts[-1][2]["title"] == "מאמר ישן", FakeSettings.puts[-1])
ck(any("קידום האתר — הוחזר לאתר: מאמר ישן" in str(a) and "אייל שמול" in str(a) for a in LOG), LOG)
ck(c.post("/v2/api/crm/seo/republish", json={"slug": "nope"}).status_code == 404, "republish unknown")
ck('החזר לאתר' in S.SEO_CRM_HTML and "אפשר לפרסם אותו שוב בהמשך" not in S.SEO_CRM_HTML, "confirm text")

# 16) נתיב כותרת
for bad_p, good in (("/a?x=1", False), ("//evil", False), ("/a#b", False), ("x", False), ("/\\x", False), ("/", True), ("/נכסים/קרית-ים", True)):
    ck(S.title_path_ok(bad_p) is good, bad_p)
t3 = FakeStore().add("title", {"page": "//evil.com/a", "title": "דירות למכירה בקרית ים — מחירים", "desc": "x" * 40}, key="//evil.com/a")
r = c.post("/v2/api/crm/seo/title", json={"id": t3["id"], "approve": True})
ck(r.status_code == 400 and r.get_json()["reason"] == "bad_path", r.get_json())

# 17) CSV גדול מ-2MB → 413 לפני קריאה
r = c.post("/v2/api/crm/seo/ai_csv", data={"file": (io.BytesIO(b"x" * (S._AI_CSV_MAX + 10)), "big.csv")}, content_type="multipart/form-data")
ck(r.status_code == 413, r.status_code)

# 18) צופה בלי edit — edit/republish/article
E.crm_access_for = lambda *a, **k: {"owner": False, "email": "viewer@test.local", "modules": ["seo"], "scope": "all",
                                    "export": False, "edit": False, "phone": "", "name": "צופה"}
ck(c.get("/v2/api/crm/seo/article?slug=old-article", headers=H).status_code == 200, "viewer can read article")
for path, body in (("edit", {"slug": "old-article", "article": {"title": "x"}}), ("republish", {"slug": "old-article"})):
    ck(c.post("/v2/api/crm/seo/" + path, json=body, headers=H).status_code == 403, path)
E.crm_access_for = orig

# 19) [סבב תיקון 2] 'publishing' תקוע (updated_at לפני יותר מ-10 דק') → שוב ממתין, מוצג ואפשר לאשר; טרי → לא
def row_of(i): return [x for x in FakeStore.rows if x["id"] == i][0]
d8 = FakeStore().add("draft", {"topic": {"key": "k8"}, "pack": PACK, "article": dict(ART, slug="s8"), "claim": "dead"}, key="k8", status="publishing")
d9 = FakeStore().add("draft", {"topic": {"key": "k9"}, "pack": PACK, "article": dict(ART, slug="s9"), "claim": "live"}, key="k9", status="publishing")
row_of(d8["id"])["updated_at"] = (_DT.now(_TZ.utc) - _TD(minutes=11)).isoformat()
ids = [x["id"] for x in c.get("/v2/api/crm/seo/state").get_json()["pending"]["drafts"]]
ck(d8["id"] in ids and d9["id"] not in ids, ids)
ck(c.post("/v2/api/crm/seo/approve", json={"id": d9["id"]}).status_code == 404, "fresh publishing not claimable")
r = c.post("/v2/api/crm/seo/approve", json={"id": d8["id"]})
ck(r.get_json()["ok"] and row_of(d8["id"])["status"] == "approved" and FakeSettings.puts[-1][1] == "s8", (r.get_json(), row_of(d8["id"])))
ck(c.post("/v2/api/crm/seo/approve", json={"id": d8["id"]}).status_code == 404, "second approve of recovered draft")
# שני מאשרים על טיוטה תקועה: השני (אחרי שהראשון רענן את updated_at) נכשל בתפיסה המותנית
d10 = FakeStore().add("draft", {"topic": {"key": "k10"}, "pack": PACK, "article": dict(ART, slug="s10")}, key="k10", status="publishing")
row_of(d10["id"])["updated_at"] = (_DT.now(_TZ.utc) - _TD(minutes=30)).isoformat()
ck(FakeStore().set(d10["id"], status="publishing", data={"claim": "A"}, if_status="publishing", if_before=S.stale_cutoff()) is True, "first claim")
ck(FakeStore().set(d10["id"], status="publishing", data={"claim": "B"}, if_status="publishing", if_before=S.stale_cutoff()) is False, "second claim")
ck(S.is_open_draft({"status": "pending"}) and not S.is_open_draft({"status": "approved"})
   and not S.is_open_draft({"status": "publishing", "updated_at": _now()}), "is_open_draft")
# החנות המזויפת אוכפת את ה-check של ה-DB
try:
    FakeStore().add("draft", {}, status="weird"); ck(False, "should raise")
except AssertionError as e:
    ck("not allowed" in str(e), e)
mig = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "remax-family", "supabase", "migrations", "20261211_seo.sql"), encoding="utf-8").read() \
    if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "remax-family", "supabase", "migrations", "20261211_seo.sql")) else None
if mig is not None:
    m = re.search(r"status text not null default 'pending' check \(status in \(([^)]*)\)\)", mig)
    ck(m and set(re.findall(r"'(\w+)'", m.group(1))) == ALLOWED, m and m.group(1))

# 20) כותרות פעילות באתר — רשימה ב-state והסרה (title_remove)
j = c.get("/v2/api/crm/seo/state").get_json()
ov = {x["page"]: x for x in j["title_overrides"]}
ck("/צוות" in ov and ov["/צוות"]["title"] == "הצוות שלנו", j["title_overrides"])
r = c.post("/v2/api/crm/seo/title_remove", json={"path": "/צוות"}); j = r.get_json()
kind, key, data, by = FakeSettings.puts[-1]
ck(j["ok"] and kind == "seo" and key == "titles" and "/צוות" not in data and "/נכסים/קרית-ים" in data and by == "אייל שמול", data)
ck(any("קידום האתר — כותרת הוסרה: /צוות" in str(a) and "אייל שמול" in str(a) for a in LOG), LOG[-1:])
ck(c.post("/v2/api/crm/seo/title_remove", json={"path": "/צוות"}).status_code == 404, "remove twice")
FakeSettings.down = True
ck(c.post("/v2/api/crm/seo/title_remove", json={"path": "/נכסים/קרית-ים"}).status_code == 502, "settings down → 502")
FakeSettings.down = False
E.crm_access_for = lambda *a, **k: {"owner": False, "email": "viewer@test.local", "modules": ["seo"], "scope": "all",
                                    "export": False, "edit": False, "phone": "", "name": "צופה"}
ck(c.post("/v2/api/crm/seo/title_remove", json={"path": "/נכסים/קרית-ים"}, headers=H).status_code == 403, "viewer → 403")
E.crm_access_for = orig
ck("/נכסים/קרית-ים" in [r_ for r_ in FakeSettings.rows if r_["key"] == "titles"][0]["data"], "viewer did not remove")

# 21) תצוגה מקדימה = בדיוק תת-הקבוצה של האתר (render_body): בלי טבלאות, בלי #/####, בלי '* ' / '1)'
md2 = ("# כותרת ראשית\n## שתיים\n### שלוש\n#### ארבע\n* כוכבית\n1) סוגר\n- פריט **חזק**\n- [קישור](/נכסים/א) [רע](/a\\b)\n"
       "1. ראשון\n2. שני\n\n| א | ב |\n|---|---|\n| 1 | <i>2</i> |\nפסקה [חוץ](https://x.com) & \"מרכאות\" 'גרש'")
out2 = subprocess.run(["node", "-e", fn + "\nconsole.log(mdHtml(" + json.dumps(md2, ensure_ascii=False) + "));"],
                      capture_output=True, text=True, check=True).stdout.strip()
ck("<table" not in out2 and "<h1" not in out2 and "<h4" not in out2 and "<h2>שתיים</h2>" in out2 and "<h3>שלוש</h3>" in out2, out2)
ck("<p># כותרת ראשית" in out2 and "#### ארבע" in out2 and "* כוכבית" in out2 and "1) סוגר" in out2, out2)
ck("<ul><li>פריט <strong>חזק</strong></li>" in out2 and "<ol><li>ראשון</li><li>שני</li></ol>" in out2, out2)
ck('href="/נכסים/א"' in out2 and "/a\\b" in out2 and 'href="/a' not in out2 and "&lt;i&gt;" in out2, out2)
site_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "refamily-site-seo")
if os.path.isdir(os.path.join(site_dir, "refsite")):
    sys.path.insert(0, site_dir)
    try:
        from refsite.articles import render_body
        for sample in (md, md2):
            js_out = subprocess.run(["node", "-e", fn + "\nconsole.log(mdHtml(" + json.dumps(sample, ensure_ascii=False) + "));"],
                                    capture_output=True, text=True, check=True).stdout.strip()
            py_out = str(render_body(sample, "https://refamily.co.il"))
            ck(js_out.replace(' target="_blank" rel="noopener"', "").replace("&quot;", "&#34;") == py_out, (js_out, py_out))   # &quot; ≡ &#34;
    except ImportError as e:
        print("skip site parity:", e)

# 12) קליקים למאמר מתוך שורות GSC (נשמר בשבוע כ-article_pages)
ap = S._article_pages([{"keys": ["q1", "https://refamily.co.il/%D7%9E%D7%93%D7%A8%D7%99%D7%9B%D7%99%D7%9D/abc"], "clicks": 2, "impressions": 30},
                       {"keys": ["q2", "https://refamily.co.il/מדריכים/abc"], "clicks": 1, "impressions": 5},
                       {"keys": ["q3", "https://refamily.co.il/נכסים/x"], "clicks": 9, "impressions": 9}])
ck(ap == {"abc": [3, 35]}, ap)

# 22) חיבור Search Console ב-OAuth (חשבון Google של בעל המשרד)
from urllib.parse import urlsplit, parse_qs
SRC = S._S
_o = {k: getattr(SRC, k) for k in ("gsc_exchange_code", "gsc_token_from_refresh_e", "gsc_rows_e", "gsc_token_e")}
for k in ("GSC_SA_JSON", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GSC_SITE"):
    os.environ.pop(k, None)
CFG.pop("v2_seo_gsc", None)
j = c.get("/v2/api/crm/seo/state").get_json()
ck(j["gsc"] == {"connected": False, "mode": "none", "stored": False, "by": "", "at": ""}, j["gsc"])
r = c.post("/v2/api/crm/seo/gsc/start", json={})
ck(r.status_code == 400 and r.get_json()["msg"] and "GOOGLE_CLIENT_ID" in r.get_json()["msg"], r.get_json())
ck(c.post("/v2/api/crm/seo/gsc/test", json={}).get_json() == {"ok": False, "status": "לא מחובר", "clicks": 0, "mode": "none"}, "none")
os.environ["GOOGLE_CLIENT_ID"] = "cid-test"; os.environ["GOOGLE_CLIENT_SECRET"] = "csec-test"
os.environ["APP_BASE_URL"] = "https://bot.test/"
r = c.post("/v2/api/crm/seo/gsc/start", json={}); j = r.get_json()
q = {k: v[0] for k, v in parse_qs(urlsplit(j["url"]).query).items()}
ck(j["ok"] and j["url"].startswith("https://accounts.google.com/o/oauth2/v2/auth?") and q["client_id"] == "cid-test"
   and q["redirect_uri"] == "https://bot.test/v2/crm/seo/gsc/callback" and q["scope"].endswith("webmasters.readonly")
   and q["access_type"] == "offline" and q["prompt"] == "consent" and len(q["state"]) >= 20, j)
ck("csec-test" not in json.dumps(j), "no secret in start")
st1 = q["state"]
EXC = []
def fake_exchange(cid, csec, code, ru, post=None):
    EXC.append((cid, csec, code, ru)); return {"refresh_token": "RT-SECRET-1", "access_token": "AT-1"}
SRC.gsc_exchange_code = fake_exchange
r = c.get("/v2/crm/seo/gsc/callback?code=CODE1&state=" + st1); body = r.get_data(as_text=True)
ck(r.status_code == 200 and "Search Console חובר" in body and 'dir="rtl"' in body and 'href="/v2/crm/seo"' in body, body[:300])
ck("RT-SECRET-1" not in body and "AT-1" not in body and "csec-test" not in body, "no token in page")
ck(EXC[-1] == ("cid-test", "csec-test", "CODE1", "https://bot.test/v2/crm/seo/gsc/callback"), EXC)
ck(set(CFG["v2_seo_gsc"]) == {"refresh_enc", "by", "at"} and CFG["v2_seo_gsc"]["by"] == "אייל שמול" and CFG["v2_seo_gsc"]["at"], CFG["v2_seo_gsc"])
ck("RT-SECRET-1" not in json.dumps(CFG, ensure_ascii=False), "plaintext token in config")
ck(S.gsc_decrypt(CFG["v2_seo_gsc"]["refresh_enc"]) == "RT-SECRET-1", "round-trip")
ck(any("קידום האתר — Search Console חובר" in str(a) and "אייל שמול" in str(a) for a in LOG), LOG[-1:])
ck(not any("RT-SECRET-1" in str(a) for a in LOG), "no token in log")
# state משומש / לא ידוע / פג
n_exc = len(EXC)
r = c.get("/v2/crm/seo/gsc/callback?code=CODE2&state=" + st1)
ck(r.status_code == 400 and "לא תקף" in r.get_data(as_text=True) and len(EXC) == n_exc, "reused state")
ck(c.get("/v2/crm/seo/gsc/callback?code=X&state=nope").status_code == 400 and len(EXC) == n_exc, "unknown state")
ck(c.get("/v2/crm/seo/gsc/callback?code=X").status_code == 400, "no state")
old = S.gsc_state_new("x", now=_DT.now().timestamp() - 700)
ck(c.get("/v2/crm/seo/gsc/callback?code=X&state=" + old).status_code == 400 and len(EXC) == n_exc, "expired state")
st = S.gsc_state_new("x")
ck(c.get("/v2/crm/seo/gsc/callback?error=access_denied&state=" + st).status_code == 400 and len(EXC) == n_exc, "denied")
# Google בלי refresh_token → הסבר, בלי לשמור
SRC.gsc_exchange_code = lambda *a, **k: {"refresh_token": "", "access_token": "AT"}
CFG_before = json.dumps(CFG.get("v2_seo_gsc"))
r = c.get("/v2/crm/seo/gsc/callback?code=C&state=" + S.gsc_state_new("x")); body = r.get_data(as_text=True)
ck(r.status_code == 400 and "myaccount.google.com/permissions" in body and json.dumps(CFG.get("v2_seo_gsc")) == CFG_before, body[:300])
SRC.gsc_exchange_code = lambda *a, **k: None
ck(c.get("/v2/crm/seo/gsc/callback?code=C&state=" + S.gsc_state_new("x")).status_code == 502, "exchange failed")
# state מחזיר מצב בלי סודות
j = c.get("/v2/api/crm/seo/state").get_json()
ck(j["gsc"]["connected"] and j["gsc"]["mode"] == "oauth" and j["gsc"]["by"] == "אייל שמול" and j["gsc"]["at"], j["gsc"])
ck("RT-SECRET-1" not in json.dumps(j, ensure_ascii=False), "no token in state")
# בדיקת חיבור: מחובר / 403 / טוקן שנכשל
TR, QR = [], []
def fake_refresh(cid, csec, rt, post=None):
    TR.append(rt); return "AT-OK", ""
def fake_rows(site, start, end, dims, token, post=None):
    QR.append((site, start, end, dims, token))
    return [{"keys": ["2026-12-01"], "clicks": 4}, {"keys": ["2026-12-02"], "clicks": 6}], ""
SRC.gsc_token_from_refresh_e = fake_refresh; SRC.gsc_rows_e = fake_rows
j = c.post("/v2/api/crm/seo/gsc/test", json={}).get_json()
ck(j == {"ok": True, "status": "מחובר", "clicks": 10, "mode": "oauth"}, j)
ck(TR == ["RT-SECRET-1"] and QR[-1][0] == "sc-domain:refamily.co.il" and QR[-1][3] == ["date"] and QR[-1][4] == "AT-OK", QR)
d0, d1_ = _DT.fromisoformat(QR[-1][1]), _DT.fromisoformat(QR[-1][2])
ck((d1_ - d0).days == 6, QR[-1])
SRC.gsc_rows_e = lambda *a, **k: (None, "HTTP 403")
ck(c.post("/v2/api/crm/seo/gsc/test", json={}).get_json() == {"ok": False, "status": "שגיאה (HTTP 403)", "clicks": 0, "mode": "oauth"}, "403")
SRC.gsc_token_from_refresh_e = lambda *a, **k: (None, "HTTP 400")
ck(c.post("/v2/api/crm/seo/gsc/test", json={}).get_json()["status"] == "שגיאה (HTTP 400)", "refresh failed")
SRC.gsc_token_from_refresh_e = lambda *a, **k: (None, "invalid_grant")
ck(c.post("/v2/api/crm/seo/gsc/test", json={}).get_json()["status"] == "שגיאה — חבר מחדש", "revoked")
try:
    S.default_srcs({"_load_config": lambda: CFG, "_sbdb": None}, 0)["gsc"]("a", "b", ["date"]); ck(False, "no raise")
except S.SourceError as e:
    ck(str(e) == "שגיאה — חבר מחדש", str(e))
# סוד חסר/הוחלף → מצב 'broken', כפתור ניתוק נשאר
os.environ["GOOGLE_CLIENT_SECRET"] = "rotated"
j = c.get("/v2/api/crm/seo/state").get_json()["gsc"]
ck(j["mode"] == "broken" and j["stored"] and not j["connected"], j)
ck(c.post("/v2/api/crm/seo/gsc/test", json={}).get_json()["status"] == "מחובר אבל לא ניתן להשתמש — חבר מחדש", "broken test")
os.environ["GOOGLE_CLIENT_SECRET"] = "csec-test"
os.environ.pop("GOOGLE_CLIENT_ID")
ck(c.get("/v2/api/crm/seo/state").get_json()["gsc"]["mode"] == "broken", "no client id → broken")
os.environ["GOOGLE_CLIENT_ID"] = "cid-test"
# מקורות ברירת מחדל: OAuth גובר על חשבון שירות; בלי OAuth → חשבון שירות
os.environ["GSC_SA_JSON"] = '{"client_email":"sa-test","private_key":"x"}'
SA_CALLS = []
SRC.gsc_token_e = lambda sa, now, post=None: (SA_CALLS.append(1), ("AT-SA", ""))[1]
SRC.gsc_token_from_refresh_e = fake_refresh; SRC.gsc_rows_e = fake_rows
G0 = {"_load_config": lambda: CFG, "_sbdb": None}
ck(S.gsc_auth(G0, 0)[0] == "oauth", "oauth wins")
rows = S.default_srcs(G0, _DT.now().timestamp())["gsc"]("2026-12-01", "2026-12-07", ["query"])
ck(rows and QR[-1][4] == "AT-OK" and not SA_CALLS, (QR[-1], SA_CALLS))
os.environ.pop("GOOGLE_CLIENT_ID")
ck(S.gsc_auth(G0, 0)[0] == "service", "no client → service")
ck(c.get("/v2/api/crm/seo/state").get_json()["gsc"]["mode"] == "broken", "stored-unusable shown even with SA")
os.environ["GOOGLE_CLIENT_ID"] = "cid-test"
# Bing — בדיקת חיבור
os.environ.pop("BING_WMT_KEY", None)
j = c.get("/v2/api/crm/seo/state").get_json()
ck(j["bing"]["configured"] is False and "KEY" not in json.dumps(j["bing"]), j["bing"])
j = c.post("/v2/api/crm/seo/bing/test", json={}).get_json()
ck(j["ok"] is False and j["status"] == "לא מחובר", j)
os.environ["BING_WMT_KEY"] = "BING-SECRET-KEY"
_bq = []
def fake_bing(site, key, get=None):
    _bq.append((site, key))
    return [{"query": "a", "clicks": 3}, {"query": "b", "clicks": 4}], ""
SRC.bing_query_stats_e = fake_bing
j = c.post("/v2/api/crm/seo/bing/test", json={}).get_json()
ck(j["ok"] and j["status"] == "מחובר" and j["queries"] == 2 and j["clicks"] == 7 and j["site"] == "https://refamily.co.il/", j)
ck(_bq[-1][1] == "BING-SECRET-KEY" and "BING-SECRET-KEY" not in json.dumps(j), "key not in response")
js = c.get("/v2/api/crm/seo/state").get_json()
ck(js["bing"]["configured"] is True and "BING-SECRET-KEY" not in json.dumps(js), "state no key")
SRC.bing_query_stats_e = lambda *a, **k: (None, "HTTP 401")
j = c.post("/v2/api/crm/seo/bing/test", json={}).get_json()
ck(j["ok"] is False and j["status"] == "שגיאה (HTTP 401)" and "BING-SECRET-KEY" not in json.dumps(j), j)
SRC.bing_query_stats_e = lambda *a, **k: (None, "invalid key")
ck(c.post("/v2/api/crm/seo/bing/test", json={}).get_json()["status"] == "שגיאה (invalid key)", "invalid key")
page_html = c.get("/v2/crm/seo").get_data(as_text=True)
ck("bingTest()" in page_html and "Bing Webmaster" in page_html and "BING_WMT_KEY" in page_html, "page card")
# צופה: בדיקת Bing מותרת — ראו למטה
# צופה לא מתחיל/מנתק; בדיקה מותרת
E.crm_access_for = lambda *a, **k: {"owner": False, "email": "viewer@test.local", "modules": ["seo"], "scope": "all",
                                    "export": False, "edit": False, "phone": "", "name": "צופה"}
ck(c.post("/v2/api/crm/seo/gsc/start", json={}, headers=H).status_code == 403, "viewer start")
ck(c.post("/v2/api/crm/seo/gsc/disconnect", json={}, headers=H).status_code == 403 and "v2_seo_gsc" in CFG, "viewer disconnect")
ck(c.post("/v2/api/crm/seo/gsc/test", json={}, headers=H).status_code == 200, "viewer test ok")
ck(c.post("/v2/api/crm/seo/bing/test", json={}, headers=H).status_code == 200, "viewer bing test ok")
os.environ.pop("BING_WMT_KEY", None)
E.crm_access_for = orig
# ניתוק
r = c.post("/v2/api/crm/seo/gsc/disconnect", json={}); j = r.get_json()
ck(j["ok"] and "v2_seo_gsc" not in CFG and j["gsc"]["mode"] == "service" and not j["gsc"]["stored"], j)
ck(any("קידום האתר — Search Console נותק" in str(a) for a in LOG), LOG[-1:])
os.environ.pop("GSC_SA_JSON")
ck(c.get("/v2/api/crm/seo/state").get_json()["gsc"]["mode"] == "none", "none after")
# הדף — כרטיס Search Console
page = c.get("/v2/crm/seo").get_data(as_text=True)
ck("gscCard" in page and "מחובר אבל לא ניתן להשתמש" in page and "חבר את Search Console" in page and "בדוק חיבור" in page and "gsc/disconnect" in page, "page card")
for k, v in _o.items():
    setattr(SRC, k, v)
for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "APP_BASE_URL"):
    os.environ.pop(k, None)

# 13) הרצה ידנית — POST /seo/run (thread, 409, הרשאות) + בלוק run ב-/state + הכפתור בדף
import threading, time as _t, datetime as _d2
cur_wk = S.week_key(_d2.datetime.now(S._IL))
FakeStore.rows = [x for x in FakeStore.rows if x["kind"] != "week" or x["key"] != cur_wk]
j = c.get("/v2/api/crm/seo/state").get_json()
ck(j["run"]["state"] == "none" and j["run"]["week_key"] == cur_wk and j["run"]["manual"] is False, j["run"])
calls, gate = [], threading.Event()
def fake_weekly(G, now, store_, srcs, force=False):
    calls.append(force); gate.wait(5)
    store_.add("week", {"week": cur_wk, "finished": "2026-12-11T10:00:00+02:00", "manual": True}, key=cur_wk, status="done")
    return {"ran": True}
o_wr, o_ds = S.weekly_run, S.default_srcs
S.weekly_run, S.default_srcs = fake_weekly, (lambda G, now: {})
# SEO_AGENT=0 → 409
r = c.post("/v2/api/crm/seo/run", json={})
ck(r.status_code == 409 and r.get_json()["msg"] == "הסוכן כבוי" and not calls, r.get_json())
CFG["v2_seo"] = {"enabled": True, "per_week": 2}
os.environ["SEO_AGENT"] = "1"
# צופה → 403
orig2 = E.crm_access_for
E.crm_access_for = lambda *a, **k: {"owner": False, "email": "viewer@test.local", "modules": ["seo"], "scope": "all",
                                    "export": False, "edit": False, "phone": "", "name": "צופה"}
ck(c.post("/v2/api/crm/seo/run", json={}, headers=H).status_code == 403 and not calls, "viewer run")
E.crm_access_for = orig2
t0 = _t.time()
r = c.post("/v2/api/crm/seo/run", json={})
ck(r.status_code == 200 and r.get_json() == {"ok": True, "started": True} and _t.time() - t0 < 2, r.get_json())   # חוזר מיד אף שהריצה חסומה
ck(any("קידום האתר — הרצה ידנית" in str(a) for a in LOG), LOG[-1:])
r2 = c.post("/v2/api/crm/seo/run", json={})            # ריצה אחת בכל רגע
ck(r2.status_code == 409 and r2.get_json()["reason"] == "running", r2.get_json())
for _ in range(50):
    if calls: break
    _t.sleep(0.05)
ck(calls == [True], calls)
gate.set()
for _ in range(100):
    if not any(th.name == "seo-manual" and th.is_alive() for th in threading.enumerate()): break
    _t.sleep(0.05)
j = c.get("/v2/api/crm/seo/state").get_json()
ck(j["run"]["state"] == "done" and j["run"]["manual"] is True and j["run"]["at"] == "11/12 10:00", j["run"])
r = c.post("/v2/api/crm/seo/run", json={})
ck(r.status_code == 409 and r.get_json()["reason"] == "already" and r.get_json()["msg"].startswith("כבר רץ השבוע — ") and len(calls) == 1, r.get_json())
# מצב running מהחנות
FakeStore.rows = [x for x in FakeStore.rows if x["key"] != cur_wk]
FakeStore().add("week", {"state": "running", "started": _now(), "manual": False}, key=cur_wk)
j = c.get("/v2/api/crm/seo/state").get_json()
ck(j["run"]["state"] == "running" and "secret" not in json.dumps(j["run"]).lower(), j["run"])
ck(c.post("/v2/api/crm/seo/run", json={}).get_json()["reason"] == "already", "running row blocks")
# שורה תקועה (running מלפני יותר מ-STALE_MIN) = none, והכפתור מתחיל ריצה (השורה התקועה נפסלת)
FakeStore.rows = [x for x in FakeStore.rows if x["key"] != cur_wk]
FakeStore().add("week", {"state": "running", "started": "2026-12-11T00:01:00+00:00"}, key=cur_wk)
FakeStore.rows[-1]["created_at"] = "2026-12-11T00:01:00+00:00"
ck(c.get("/v2/api/crm/seo/state").get_json()["run"]["state"] == "none", "stale = none")
gate.clear(); calls.clear()
r = c.post("/v2/api/crm/seo/run", json={})
ck(r.status_code == 200 and [x for x in FakeStore.rows if x["key"] == cur_wk][0]["status"] == "rejected", r.get_json())
gate.set()
for _ in range(100):
    if not any(th.name == "seo-manual" and th.is_alive() for th in threading.enumerate()): break
    _t.sleep(0.05)
# ריצה שלא רצה בפועל → last_reason ב-/state
FakeStore.rows = [x for x in FakeStore.rows if x["key"] != cur_wk]
S.weekly_run = lambda *a, **k: {"ran": False, "reason": "store"}
ck(c.post("/v2/api/crm/seo/run", json={}).status_code == 200, "start")
for _ in range(100):
    if not any(th.name == "seo-manual" and th.is_alive() for th in threading.enumerate()): break
    _t.sleep(0.05)
rj = c.get("/v2/api/crm/seo/state").get_json()["run"]
ck(rj["state"] == "none" and rj["last_reason"] == "store", rj)
S.weekly_run, S.default_srcs = o_wr, o_ds
os.environ["SEO_AGENT"] = "0"
page = c.get("/v2/crm/seo").get_data(as_text=True)
ck("runNow()" in page and "הרץ עכשיו" in page and "ולא יריץ שוב ביום ראשון השבוע" in page and "/v2/api/crm/seo/run" in page and "15000" in page and "now===was" in page, "run button")

print("crm_seo OK", n)

# tests/fb_accounts/test_docs.py — Task 9: מסמך הבוט, שורת לוח בקרה ודופק
import os, sys, re, tempfile, base64, warnings; warnings.filterwarnings("ignore")
os.environ["MAP_CACHE_DIR"] = tempfile.mkdtemp(prefix="fbdocs_")
for k, v in (("WARMUP_ON_BOOT", "0"), ("CLAUDE_API_KEY", "dummy"), ("DEALS_SYNC", "0"),
             ("MAYTAPI_TOKEN", "dummy"), ("MAYTAPI_PHONE_ID", "1"), ("MAYTAPI_PRODUCT_ID", "1")):
    os.environ.setdefault(k, v)
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

import fb_accounts as F
p = os.path.join(ROOT, "docs", "fb-bot-api.md")
ck(os.path.exists(p), "docs/fb-bot-api.md missing")
doc = open(p, encoding="utf-8").read()
for route in ("/v2/api/fbbot/accounts", "/v2/api/fbbot/code",
              "/v2/api/fbbot/status", "/v2/api/fbbot/posts", "/v2/api/marketing/fb-ingest"):
    ck(route in doc, route)
# עדכון 06/12 אחרי תשובת הבוט: אין סיסמאות דרך אפי
ck("### GET /v2/api/fbbot/credentials" not in doc and '"password"' not in doc and "login_masked" not in doc, "no credentials route documented")
ck("הוסר" in doc and "credentials" in doc and "כספת" in doc and "הטופס המאובטח" in doc, "removal explained")
for t in ('"detail"', '"active"', "6–8", "yarin", "chai", "binyamin", "revital", "שעה עגולה", "08:00–20:00",
          "wa.me", "agent_phone", "וירטואלי", "8 קבוצות", "CODE_WAIT_TTL", "X-Ingest-Key", "checkpoint",
          "17:08", "חתימה", "לפרטים נוספים"):
    ck(t in doc, ("doc missing", t))
ck("`CODE_WAIT_TTL` = 720 שניות (12 דקות)" in doc and "1800" not in doc, "CODE_WAIT_TTL 12 minutes documented")
ck("ניסיון חוזר בלי אישור חדש" in doc and "נסה שוב" in doc, "retry documented")
ck("`agent_phone` ריק" in doc, "empty agent_phone documented")
ck("5–15" not in doc, "no 5–15 minutes polling")
# [07/12] post_url ב-fb-ingest + נתיב done + שעות שקט
ck('"property_key"' in doc and "פעם אחת לכל `property_key`" in doc, "property_key documented")
ck('"temporary"' in doc and "503" in doc, "temporary documented")
ck("### POST /v2/api/fbbot/done" in doc and '"post_url"' in doc and '"marketplace_url"' in doc and '"repost"' in doc, "done + post_url documented")
for t in ("unknown_post", "no_agent", "no_device", "quiet_hours", '"dup": true', "nothing_posted", "22:00–08:00", "פעם אחת לכל נכס"):
    ck(t in doc, ("doc missing", t))
cl0 = open(os.path.join(ROOT, "CLAUDE.md"), encoding="utf-8").read()
ck(any(l.startswith("- 07/12:") and "fbbot/done" in l and "post_url" in l for l in cl0.splitlines()), "CLAUDE.md decision line")
# [07/12] group_name ב-fb-ingest + רשימת הקבוצות בכרטיס
ck('"group_name"' in doc and "- `group_name`" in doc, "group_name documented with example")
ck(any(l.startswith("- 07/12:") and "group_name" in l and "groups_list" in l for l in cl0.splitlines()), "CLAUDE.md group_name line")
sp = open(os.path.join(ROOT, "docs", "superpowers", "specs", "2026-12-06-fb-agent-accounts-design.md"), encoding="utf-8").read()
ck("עדכון 06/12 אחרי תשובת הבוט" in sp, "spec update section")
for t in ("X-Bot-Key", "X-Wake-Key", "FB_CRED_KEY", "FB_BOT_KEY", "FB_BOT_WAKE_URL", "FB_BOT_WAKE_KEY",
          "FB_BOT_FALLBACK_ACCOUNT", "FB_BOT_ADMIN_PHONE", "fb-ingest", "account"):
    ck(t in doc, t)
for st in F.BOT_STATUSES:
    ck(st in doc, st)
ck("null" in doc)
ck(not re.search(r"[A-Za-z0-9+/]{40,}={0,2}", doc), "looks like a real key")

src = open(os.path.join(ROOT, "effie_v2.py"), encoding="utf-8").read()
ck('("fb_bot", "חשבונות פייסבוק לבוט"' in src)
cl = open(os.path.join(ROOT, "CLAUDE.md"), encoding="utf-8").read()
ck("docs/fb-bot-api.md" in cl)
fbl = [l for l in cl.splitlines() if l.startswith("- 06/12:") and "חשבונות פייסבוק" in l]
# שורת התכנון ("בלי סיסמאות") + שורות המשך (למשל העלייה לאוויר 06/12)
main_l = [l for l in fbl if "בלי סיסמאות" in l]
ck(len(main_l) == 1, fbl)
ck(all("credentials" not in l and "הסיסמה מוצפנת" not in l for l in fbl), fbl)

import app as A
import effie_v2 as V
row = next((r for r in V.CRM_AUTOMATIONS if r[0] == "fb_bot"), None)
ck(row is not None and row[5] == ("FB_BOT_KEY", "set"))
# הבוט רץ כל שעה עגולה, א'–ו' 08:00–20:00 — לא כל 5–15 דקות
ck("כל שעה עגולה" in row[2] and "08:00–20:00" in row[2] and "5–15" not in row[2], row[2])
ck("5–15" not in src and "בדקות הקרובות" not in src, "no 5–15 minute assumptions left in effie_v2")
rec = V.crm_automation_records([{"ts": 1000, "action": "פייסבוק: בוט שאל"},
                                {"ts": 900, "action": "פרסומי פייסבוק — x"}], {"FB_BOT_KEY": "k"}, 2000)
fb = next(r for r in rec if r["key"] == "fb_bot")
ck(fb["status"] == "פעילה" and fb["last"] == 1000 and fb["count7"] == 1, fb)
ingest = next(r for r in rec if r["key"] == "fb_ingest")
ck(ingest["last"] == 900, ingest)
ck(next(r for r in V.crm_automation_records([], {}, 1) if r["key"] == "fb_bot")["status"] == "כבויה")

# דופק: קריאת accounts כותבת שורת יומן אחת לכל 30 דקות
os.environ["FB_BOT_KEY"] = "test-bot-key"
acts = []
A._log_activity = lambda *a, **k: acts.append(a)
c = A.app.test_client()
H = {"X-Bot-Key": "test-bot-key"}
c.get("/v2/api/fbbot/accounts", headers=H); c.get("/v2/api/fbbot/accounts", headers=H)
beats = [a for a in acts if a[3] == "פייסבוק: בוט שאל"]
ck(len(beats) == 1, acts)
c.get("/v2/api/fbbot/accounts", headers={"X-Bot-Key": "wrong"})
ck(len([a for a in acts if a[3] == "פייסבוק: בוט שאל"]) == 1)
print("OK", n)

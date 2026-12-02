"""[CARE 02/12] 'דורש טיפול' בבית — /v2/api/home/care מחזיר רק מה ששייך למשתמש (גם למנהל).
python3 tests/home/test_home_care.py"""
import os, sys, re, time
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
os.environ.setdefault("HOME_WARM", "0")
from flask import Flask
import effie_v2 as E

fails = []
def check(c, m):
    print(("  ✓ " if c else "  ✗ ") + m)
    if not c: fails.append(m)

NOW = time.time()
def iso(sec_ago):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - sec_ago))

class SB:
    pages = [{"id": "p1", "row": 10, "token": "T1", "seen_at": iso(3 * 86400), "expires_at": "2099-01-01T00:00:00Z"},
             {"id": "p2", "row": 30, "token": "T2", "seen_at": iso(3 * 86400), "expires_at": "2099-01-01T00:00:00Z"}]
    items = [{"page_id": "p1", "prop_key": "a", "mark": "like", "marked_at": iso(3600)},
             {"page_id": "p1", "prop_key": "b", "mark": "like", "marked_at": iso(5 * 86400)},   # לפני שנצפה — לא חדש
             {"page_id": "p1", "prop_key": "c", "mark": "dislike", "marked_at": iso(60)},
             {"page_id": "p2", "prop_key": "d", "mark": "like", "marked_at": iso(60)}]          # קונה של סוכן אחר
    def bpage_all(self): return list(self.pages)
    def bpage_items(self, ids): return [i for i in self.items if i["page_id"] in ids]

BUYERS = [{"row": 10, "name": "דנה כהן", "agent": "נחמי זקס", "agent_phone": "0501111111", "phone": "0521234567"},
          {"row": 30, "name": "רון בר", "agent": "רויטל גל", "agent_phone": "0502222222", "phone": "0529999999"}]
NB = {"k1": {"status": "meeting", "agent": "נחמי זקס", "date": "2026-12-01T10:00", "addr": "הגפן 1"},
      "k2": {"status": "followup", "agent": "נחמי זקס", "date": "2026-12-02T11:00", "addr": "הגפן 2", "done": True},
      "k3": {"status": "meeting", "agent": "רויטל גל", "date": "2026-12-01T10:00", "addr": "של אחר"},
      "k4": {"status": "meeting", "agent": "רויטל גל", "by": "נחמי זקס", "date": "2026-12-02T09:00", "addr": "תיאמתי"},
      "k5": {"status": "not_interested", "agent": "נחמי זקס", "addr": "לא פגישה"}}
SIGS = [{"agent": "נחמי זקס", "client_name": "ישן", "received_at": "old", "doc_token": "TokOld_aaaaaaaa", "commission_pct": "", "deal_type": "CLIENT_SALE"},
        {"agent": "נחמי זקס", "client_name": "טרי", "received_at": "fresh", "doc_token": "TokNew_aaaaaaaa", "commission_pct": "", "deal_type": "CLIENT_SALE"},
        {"agent": "נחמי זקס", "client_name": "חתם", "received_at": "old", "doc_token": "TokSig_aaaaaaaa", "commission_pct": "https://x/s/TokSig_aaaaaaaa", "deal_type": "CLIENT_SALE"},
        {"agent": "רויטל גל", "client_name": "של אחר", "received_at": "old", "doc_token": "TokOth_aaaaaaaa", "commission_pct": "", "deal_type": "CLIENT_SALE"}]
EP = {"old": NOW - 4 * 86400, "fresh": NOW - 3600}

AI = [{"type": "לקוח עבר מפרסם נכס", "key": "ps:1", "agent": "נחמי זקס", "name": "משה", "phone": "0523333333", "what": "מפרסם: הגפן 3", "date": NOW - 86400},
      {"type": "לקוח עבר מפרסם נכס", "key": "ps:2", "agent": "רויטל גל", "name": "של אחר", "date": NOW - 86400},
      {"type": "לקוח עבר מפרסם נכס", "key": "ps:3", "agent": "נחמי זקס", "name": "ישן מדי", "date": NOW - 40 * 86400},
      {"type": "קונה שמפרסם נכס", "key": "bs:1", "agent": "נחמי זקס", "name": "יעל", "status": "נשלח לסוכן", "date": NOW - 3600},
      {"type": "קונה שמפרסם נכס", "key": "bs:2", "agent": "נחמי זקס", "name": "סגר", "status": "הקונה סגר", "date": NOW - 3600},
      {"type": "לקוח עבר מפרסם נכס", "key": "ps:9", "agent": "", "name": "בלי סוכן", "date": NOW - 86400},
      {"type": "לקוח עבר נוסף כקונה", "key": "pb:1", "agent": "נחמי זקס", "name": "לא תזכורת", "date": NOW}]
CFG = {}
OWNER = [False]

class AutoG(dict):
    def __missing__(self, k):
        return lambda *a, **kw: None

def client(sess):
    G = AutoG(log=None, _web_auth=lambda: sess, _fetch_manual_buyers=lambda: BUYERS,
              _canon_key=lambda n: " ".join(str(n or "").split()), _last9=lambda p: re.sub(r"\D", "", str(p or ""))[-9:],
              _phones_for_name=lambda n: {"נחמי זקס": {"0501111111"}}.get(n, set()),
              _display_name_for=lambda n, p: "נחמי זקס" if n == "מנהל" else n,
              _nb_statuses=lambda: NB, get_signings=lambda *a: SIGS, _excl_epoch=lambda s: EP.get(s, 0),
              _sign_row_token=lambda g: g.get("doc_token", ""), _deal_label=lambda d: "קונים",
              _crm_ai_rows=lambda: AI, _is_dev=lambda p: OWNER[0] and str(p)[-9:] == "501111111", _canon_agent_name=lambda n: n,
              _config_mutate=lambda fn: fn(CFG),
              _load_config=lambda: dict(CFG, **{"v2_sign_drafts": [{"id": "d1", "phone": "501111111", "client": "שלי"},
                                                       {"id": "d2", "phone": "502222222", "client": "לא שלי"}]}))
    app = Flask(__name__); E.register(app, G)
    G["_crm_ai_rows"] = lambda: AI   # register מגדיר את האמיתי (CRM) — כאן נתונים מדומים
    E._BP_SB = SB()
    return app.test_client()

for who, sess in (("סוכן", {"name": "נחמי זקס", "role": "agent", "phone": "0501111111"}),
                  ("מנהל בשם הגנרי", {"name": "מנהל", "role": "admin", "phone": "0501111111"})):
    print(who)
    j = client(sess).get("/v2/api/home/care").get_json()
    check(j and j.get("ok"), "ok")
    its = j.get("items") or []
    meets = [i for i in its if i["kind"] == "meet"]
    check(sorted(m["addr"] for m in meets) == ["הגפן 1", "תיאמתי"], "פגישות: שלי + שתיאמתי, בלי בוצע ובלי של אחר — %s" % [m["addr"] for m in meets])
    sigs = [i for i in its if i["kind"] == "sig"]
    check([s["client"] for s in sigs] == ["ישן"], "חתימות: רק שלי, ממתינה יותר מיומיים — %s" % [s["client"] for s in sigs])
    check(sigs and sigs[0]["token"] == "TokOld_aaaaaaaa", "טוקן לקישור התזכורת")
    likes = [i for i in its if i["kind"] == "like"]
    check(len(likes) == 1 and likes[0]["name"] == "דנה כהן" and likes[0]["n"] == 1 and likes[0]["phone"] == "0521234567",
          "מתאים: רק סימון חדש (אחרי שנצפה) של הקונה שלי — %s" % likes)
    drafts = [i for i in its if i["kind"] == "draft"]
    check([d["client"] for d in drafts] == ["שלי"], "טיוטות: רק שלי")
    rem = sorted((i["kind"], i["name"]) for i in its if i["kind"] in ("pastsell", "bsell"))
    check(rem == [("bsell", "יעל"), ("pastsell", "משה")], "תזכורות: לקוח עבר / קונה שלי מפרסם, 30 יום, בלי קונה שסגר — %s" % rem)

    check(all(i.get("key") for i in its), "לכל פריט יש מפתח (אפשר להסיר כל אחד)")

print("בעל המשרד")
OWNER[0] = True
its = client({"name": "נחמי זקס", "role": "admin", "phone": "0501111111"}).get("/v2/api/home/care").get_json()["items"]
check("בלי סוכן" in [i["name"] for i in its if i["kind"] == "pastsell"], "תזכורת בלי סוכן מגיעה לבעל המשרד")
OWNER[0] = False

print("הסתרה")
c = client({"name": "נחמי זקס", "role": "agent", "phone": "0501111111"})
check(c.post("/v2/api/home/care/hide", json={"key": "ps:1"}).get_json().get("ok"), "נשמר")
its = c.get("/v2/api/home/care").get_json()["items"]
check([i["name"] for i in its if i["kind"] == "pastsell"] == [], "תזכורת שהוסתרה לא חוזרת")
check([i["name"] for i in its if i["kind"] == "bsell"] == ["יעל"], "האחרות נשארות")
sk = [i["key"] for i in its if i["kind"] == "sig"][0]
c.post("/v2/api/home/care/hide", json={"key": sk})
its = c.get("/v2/api/home/care").get_json()["items"]
check(not [i for i in its if i["kind"] == "sig"], "גם חתימה ממתינה אפשר להסיר מהרשימה")
print("FAIL" if fails else "OK", len(fails))
sys.exit(1 if fails else 0)

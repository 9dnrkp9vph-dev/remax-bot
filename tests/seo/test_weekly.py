# tests/seo/test_weekly.py — הריצה השבועית של סוכן הקידום: תזמון, פעם בשבוע, מקורות חסרים, Claude נכשל, מייל, הלולאה (בלי רשת)
import os, sys, json, datetime as dt
from zoneinfo import ZoneInfo
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import seo_agent as A

n = 0
def ck(c, m):
    global n; assert c, m; n += 1

IL = ZoneInfo("Asia/Jerusalem")
SUN = dt.datetime(2026, 12, 13, 5, 10, tzinfo=IL).timestamp()     # יום ראשון 05:10
SUN_EARLY = dt.datetime(2026, 12, 13, 4, 50, tzinfo=IL).timestamp()
MON = dt.datetime(2026, 12, 14, 5, 10, tzinfo=IL).timestamp()


# --- חנות בזיכרון (במקום seo_items) ---
class FakeStore:
    def __init__(s):
        s.rows, s.seq = [], 0
    def add(s, kind, data, key=None, status="pending"):
        s.seq += 1
        r = {"id": "id%d" % s.seq, "kind": kind, "key": key, "status": status, "data": json.loads(json.dumps(data)),
             "created_at": "2026-12-13T03:%02d:00+00:00" % s.seq}
        s.rows.append(r); return dict(r)
    def list(s, kind, status=None, limit=100, key=None):
        out = [dict(r) for r in s.rows if r["kind"] == kind and (status is None or r["status"] == status)
               and (key is None or r["key"] == key)]
        return sorted(out, key=lambda r: r["created_at"], reverse=True)[:limit]
    def set(s, id, status=None, data=None):
        for r in s.rows:
            if r["id"] == id:
                if status is not None: r["status"] = status
                if data is not None: r["data"] = json.loads(json.dumps(data))
                return True
        return False
    def week_done(s, week_key):
        return any(r["status"] != "rejected" for r in s.list("week", key=week_key))


# --- נתוני אפי: 5 עסקאות באפק (בלי שדה שכונה — השכונה מהרחוב), 3 במוצקין ---
def deal(d, city, street, amount, side="מוכר"):
    return {"deal_date": d, "city": city, "street": street, "deal_amount": amount, "side": side,
            "client_name": "ישראל ישראלי", "client_phone": "0541234567", "agent": "סוכן"}

DEALS = [deal("2026-03-01", "ביאליק", "אהוד מנור 3", 1800000), deal("2026-04-01", "ביאליק", "אהוד מנור 5", 2000000),
         deal("2026-05-01", "ביאליק", "עוזי חיטמן 7", 1900000), deal("2026-06-01", "ביאליק", "עוזי חיטמן 9", 2100000),
         deal("2026-07-01", "ביאליק", "אהוד מנור 11", 1700000),
         deal("2026-05-05", "מוצקין", "בגין 12", 1500000), deal("2026-06-05", "מוצקין", "בגין 14", 1600000),
         deal("2026-07-05", "מוצקין", "בגין 16", 1650000)]
LISTINGS = [{"עיר / ישוב": "קרית ביאליק", "שכונה": "נאות אפק, אפקה", "חדרים": "4", "מחיר": "2,050,000", "כתובת": "x 1"}]
NB_IDX = {"city": {"קרית ביאליק": ["ביאליק"], "קרית מוצקין": ["מוצקין"]},
          "nb": {"אפק": {"city": "קרית ביאליק", "aliases": ["נאות אפק", "אפקה"]}}}
STREET_ROWS = [("אהוד מנור 1", "נאות אפק", "קרית ביאליק"), ("אהוד מנור 2", "אפק", "קרית ביאליק"),
               ("עוזי חיטמן 1", "אפק", "קרית ביאליק"), ("עוזי חיטמן 4", "אפק", "קרית ביאליק")]


class R:
    def __init__(s, code=200, data=None): s.status_code = code; s._d = data
    def json(s): return s._d

def reply(obj):
    return R(200, {"content": [{"type": "text", "text": json.dumps(obj, ensure_ascii=False)}]})

para = "בקרית ביאליק יש ביקוש יציב לדירות משפחתיות ושכונה ירוקה עם גנים ובתי ספר קרובים ותחבורה נוחה לכל הכיוונים. "
BODY = "תשובה קצרה בפתיחה.\n\n## מה קובע את המחיר\n" + para * 40 + "\n\nלבדיקה: [הערכת שווי](/הערכת-שווי)."

def claude_ok(body, timeout=60):
    claude_ok.calls.append(body)
    if "desc" in body["system"] and "body_md" not in body["system"]:      # הצעת כותרת
        return reply({"title": "דירות למכירה בקרית ביאליק — מחירים ושכונות", "desc": "כל הדירות שבשיווק אצלנו בקרית ביאליק, עם נתוני עסקאות שסגרנו ומדריכי שכונות."})
    t = body["messages"][0]["content"].split("\n")[0].replace("נושא המאמר: ", "")
    return reply({"title": t, "description": "מדריך עם נתונים מהעסקאות שסגרנו.", "h1": t, "body_md": BODY,
                  "faq": [["שאלה א?", "תשובה."], ["שאלה ב?", "תשובה."], ["שאלה ג?", "תשובה."]]})
claude_ok.calls = []

def claude_boom(body, timeout=60):
    raise RuntimeError("net")


def gsc_fake(start, end, dims):
    gsc_fake.calls.append((start, end, tuple(dims)))
    if tuple(dims) == ("date",):
        d0 = dt.date.fromisoformat(end)
        return [{"keys": [(d0 - dt.timedelta(days=i)).isoformat()], "clicks": 10 if i < 7 else 5,
                 "impressions": 200 if i < 7 else 100, "ctr": 0.05, "position": 9} for i in range(14)]
    if end > "2026-11-15":   # 28 הימים האחרונים
        return [{"keys": ["דירות למכירה בקרית ביאליק", "https://refamily.co.il/%D7%A0%D7%9B%D7%A1%D7%99%D7%9D/%D7%A7%D7%A8%D7%99%D7%AA-%D7%91%D7%99%D7%90%D7%9C%D7%99%D7%A7"],
                 "clicks": 2, "impressions": 400, "ctr": 0.005, "position": 11.0},
                {"keys": ["השכרה בקריות", "https://refamily.co.il/%D7%A0%D7%9B%D7%A1%D7%99%D7%9D?%D7%A2=1"],
                 "clicks": 1, "impressions": 300, "ctr": 0.003, "position": 14.0},
                {"keys": ["רימקס פמילי", "https://refamily.co.il/"], "clicks": 90, "impressions": 400, "ctr": 0.225, "position": 1.2}]
    return [{"keys": ["דירות למכירה בקרית ביאליק", "https://refamily.co.il/x"], "clicks": 1, "impressions": 200, "ctr": 0.005, "position": 15.0}]
gsc_fake.calls = []


def mkG(mail, cfg=None):
    return {"_deal_history_linked": lambda: DEALS, "fetch_sheet_rows": lambda: LISTINGS,
            "_nb_alias_idx": lambda: NB_IDX, "_street_nb_rows": lambda: STREET_ROWS,
            "_load_config": lambda: cfg or {"v2_office": {"name": "משרד בדיקה"}},
            "_report_recipients": lambda: ["rcpt-a", "rcpt-b"],
            "_report_send_email": lambda subject, html, text, to=None, attachments=None: (mail.append((subject, html, text, to)), (True, "ok"))[1],
            "_sbdb": None, "log": None}

def srcs(gsc=gsc_fake, claude=claude_ok, bing=None, ai=None):
    return {"gsc": gsc, "bing": bing, "claude": claude, "articles": lambda: [], "contacts": lambda t0: []}


# 1) יום ראשון 05:10 — רץ ונשמר week, עם טיוטות והצעות כותרת
os.environ["APP_BASE_URL"] = "https://app.test"
mail, st = [], FakeStore()
res = A.weekly_run(mkG(mail), SUN, st, srcs())
ck(res["ran"] and res["week"] == "week:2026-W50", res)
weeks = st.list("week")
ck(len(weeks) == 1 and weeks[0]["status"] == "done" and weeks[0]["key"] == "week:2026-W50", weeks)
w = weeks[0]["data"]
ck(w["sources"]["gsc"] == "מחובר" and w["sources"]["bing"] == "לא מחובר", w["sources"])
ck(w["gsc"]["clicks"] == 70 and w["gsc"]["prev_clicks"] == 35 and w["gsc"]["impressions"] == 1400, w["gsc"])
ck(w["top_queries"][0][0] == "רימקס פמילי", w["top_queries"])
drafts = st.list("draft")
ck(len(drafts) == 2 and all(d["status"] == "pending" for d in drafts), drafts)
ids = {d["data"]["topic"]["id"] for d in drafts}
ck(sorted(d["data"]["topic"]["audience"] for d in drafts) == ["buyers", "sellers"], drafts)
ck("nb-guide" in ids, ids)   # שכונת אפק נוצרה מהרחובות (nb_of), בלי שדה nb בעסקאות
for d in drafts:
    ck(set(d["data"]) >= {"topic", "pack", "article"} and "pack" not in d["data"]["topic"], d["data"].keys())
    ck(d["key"] == d["data"]["topic"]["key"], d["key"])
nbd = [d for d in drafts if d["data"]["topic"]["id"] == "nb-guide"][0]
ck(nbd["data"]["pack"]["n_deals_12m"] == 5 and nbd["data"]["pack"]["place"] == "אפק, קרית ביאליק", nbd["data"]["pack"])
titles = st.list("title")
ck(len(titles) == 1 and titles[0]["key"] == "/נכסים/קרית-ביאליק", titles)   # עמוד עם query string לא מקבל הצעה
ck(titles[0]["data"]["title"].startswith("דירות למכירה") and titles[0]["data"]["desc"], titles[0]["data"])
ck(len(mail) == 1, mail)
subj, html, text, to = mail[0]
ck(to == "rcpt-a,rcpt-b", to)
ck("https://app.test/v2/crm/seo" in html and "https://app.test/v2/crm/seo" in text, "link")
ck('dir="rtl"' in html and "Search Console: מחובר" in text, text)
ck("+100%" in text or "100%" in text, text)   # קליקים מול שבוע קודם (70 מול 35)
ck("שבועי" not in subj and subj == "קידום האתר · סיכום 06–12/12", subj)
ck(all(c[0] == "gsc" or True for c in gsc_fake.calls) and ("2026-11-13", "2026-12-10", ("query", "page")) in gsc_fake.calls, gsc_fake.calls)

# 2) ריצה שנייה באותו שבוע — לא רצה (שני תהליכים: שתי קריאות, שליחה אחת)
res2 = A.weekly_run(mkG(mail), SUN + 600, st, srcs())
ck(not res2["ran"] and res2["reason"] == "done", res2)
ck(len(mail) == 1 and len(st.list("week")) == 1, "one send")

# 2ב) מרוץ: שני תהליכים עברו את week_done יחד — רק הראשון שנרשם ממשיך
mail_r, st_r = [], FakeStore()
st_r.add("week", {"state": "running"}, key="week:2026-W50")        # תהליך א' כבר נרשם
st_r.week_done = lambda k: False                                    # תהליך ב' בדק לפני שא' נרשם
res_r = A.weekly_run(mkG(mail_r), SUN, st_r, srcs())
ck(not res_r["ran"] and res_r["reason"] == "race", res_r)
ck(len(mail_r) == 0 and len(st_r.list("draft")) == 0, "loser does nothing")
ck(sorted(r["status"] for r in st_r.list("week")) == ["pending", "rejected"], st_r.list("week"))

# 3) יום שני / ראשון לפני 05:00 — לא רץ
for t in (MON, SUN_EARLY):
    m3, s3 = [], FakeStore()
    r3 = A.weekly_run(mkG(m3), t, s3, srcs())
    ck(not r3["ran"] and r3["reason"] == "not_due" and not m3 and not s3.rows, r3)

# 4) GSC לא מוגדר — המייל יוצא עם "Search Console: לא מחובר", ויש טיוטות מנתוני אפי
m4, s4 = [], FakeStore()
r4 = A.weekly_run(mkG(m4), SUN, s4, srcs(gsc=None))
ck(r4["ran"] and len(m4) == 1 and "Search Console: לא מחובר" in m4[0][2] and "Search Console: לא מחובר" in m4[0][1], m4[0][2] if m4 else r4)
ck(s4.list("week")[0]["data"]["sources"]["gsc"] == "לא מחובר", s4.list("week"))
ck(len(s4.list("draft")) == 2 and len(s4.list("title")) == 0, (s4.list("draft"), s4.list("title")))

# 5) Claude נכשל — week נשמר עם reason, המייל יוצא
m5, s5 = [], FakeStore()
r5 = A.weekly_run(mkG(m5), SUN, s5, srcs(claude=claude_boom))
w5 = s5.list("week")[0]
ck(r5["ran"] and w5["status"] == "done" and len(m5) == 1, (r5, w5))
ck(len(w5["data"]["draft_errors"]) == 2 and all(e["reason"] == "claude_error" for e in w5["data"]["draft_errors"]), w5["data"])
ck(not s5.list("draft") and not s5.list("title"), "nothing queued")

# 6) Bing: שורה לכל שאילתה ליום → מאוחדות לפי שאילתה
def bing_fake():
    return [{"query": "דירות בקריות", "clicks": 1, "impressions": 10, "position": 5},
            {"query": "דירות בקריות", "clicks": 2, "impressions": 30, "position": 9},
            {"query": "מוצקין", "clicks": 0, "impressions": 5, "position": 20}]
m6, s6 = [], FakeStore()
A.weekly_run(mkG(m6), SUN, s6, srcs(bing=bing_fake))
bt = s6.list("week")[0]["data"]["bing_top"]
ck(bt[0][0] == "דירות בקריות" and bt[0][1] == 3 and bt[0][2] == 40 and abs(bt[0][3] - 8.0) < 1e-9, bt)
ck(s6.list("week")[0]["data"]["sources"]["bing"] == "מחובר", "bing on")

# 7) ציטוטי AI מ-kind=ai, פניות מגוגל, הגדרות (per_week=0, כבוי)
m7, s7 = [], FakeStore()
s7.add("ai", {"kind": "daily", "rows": [{"date": "2026-12-10", "citations": 4, "pages": 2},
                                        {"date": "2026-12-03", "citations": 1, "pages": 1}]}, status="done")
s7.add("ai", {"kind": "queries", "rows": [{"query": "שכירות בקריות", "citations": 7, "share": 30.0}]}, status="done")
now_ep = SUN
cont = [{"ts": now_ep - 86400, "action": "לחיצה מהאתר — וואטסאפ לסוכן", "detail": "סוכן · נכס · גוגל אורגני"},
        {"ts": now_ep - 2 * 86400, "action": "לחיצה מהאתר — טלפון לסוכן", "detail": "סוכן · נכס · ישיר"},
        {"ts": now_ep - 9 * 86400, "action": "לחיצה מהאתר — טלפון לסוכן", "detail": "סוכן · נכס · גוגל ממומן"}]
sr7 = dict(srcs(gsc=None), contacts=lambda t0: [c for c in cont if c["ts"] >= t0])
A.weekly_run(mkG(m7, cfg={"v2_seo": {"per_week": 0}}), SUN, s7, sr7)
w7 = s7.list("week")[0]["data"]
ck(w7["ai"]["citations"] == 4 and w7["ai"]["prev_citations"] == 1 and w7["ai"]["queries"][0][0] == "שכירות בקריות", w7["ai"])
ck(w7["contacts_google"] == {"now": 1, "prev": 1}, w7["contacts_google"])
ck(not s7.list("draft"), "per_week=0 → no drafts")
m8, s8 = [], FakeStore()
r8 = A.weekly_run(mkG(m8, cfg={"v2_seo": {"enabled": False}}), SUN, s8, srcs())
ck(not r8["ran"] and r8["reason"] == "disabled" and not m8 and not s8.rows, r8)

# 8) נושא שנדחה / טיוטה ממתינה — לא נכתב שוב; הצעת כותרת ממתינה לאותו עמוד — לא חוזרת
m9, s9 = [], FakeStore()
for d in st.list("draft"):
    s9.add("draft", d["data"], key=d["key"], status="rejected")
s9.add("title", {"page": "/נכסים/קרית-ביאליק"}, key="/נכסים/קרית-ביאליק")
A.weekly_run(mkG(m9), SUN, s9, srcs())
new_keys = {d["key"] for d in s9.list("draft", status="pending")}
ck(not (new_keys & {d["key"] for d in st.list("draft")}), new_keys)
ck(len(s9.list("title")) == 1, s9.list("title"))

# 9) הלולאה: SEO_AGENT=0 → בלי before_request; אחרת אחד
class FakeApp:
    def __init__(s): s.br = []; s.routes = []
    def before_request(s, f): s.br.append(f); return f
    def route(s, *a, **k):
        def d(f): s.routes.append(a[0]); return f
        return d
os.environ["SEO_AGENT"] = "0"
fa = FakeApp(); A.register(fa, mkG([]))
ck(fa.br == [], fa.br)
os.environ["SEO_AGENT"] = "1"
fa = FakeApp(); A.register(fa, mkG([]))
ck(len(fa.br) == 1, fa.br)

# 10) default_srcs בלי env — gsc/bing None (לא מחובר), בלי לזרוק
for k in ("GSC_SA_JSON", "GSC_SITE", "BING_WMT_KEY"):
    os.environ.pop(k, None)
ds = A.default_srcs(mkG([]), SUN)
ck(ds["gsc"] is None and ds["bing"] is None and callable(ds["articles"]) and ds["articles"]() == [], ds)

# 11) SeoStore בלי Supabase — לא זורק; week_done False, add None → weekly_run לא רץ (לא שולח מייל בכל 10 דקות)
ss = A.SeoStore(None)
ck(ss.add("week", {}, key="k") is None and ss.list("week") == [] and ss.week_done("k") is False and ss.set("x") is False, "no sb")
m10 = []
r10 = A.weekly_run(mkG(m10), SUN, ss, srcs())
ck(not r10["ran"] and r10["reason"] == "store" and not m10, r10)

# 12) GSC/Bing נכשלים (403/500) → "שגיאה" עם הסטטוס, לא "מחובר" עם אפסים
def gsc_403(start, end, dims):
    raise A.SourceError("HTTP 403")
def bing_500():
    raise A.SourceError("HTTP 500")
m12, s12 = [], FakeStore()
A.weekly_run(mkG(m12), SUN, s12, srcs(gsc=gsc_403, bing=bing_500))
w12 = s12.list("week")[0]
ck(w12["status"] == "done" and w12["data"]["sources"]["gsc"] == "שגיאה (HTTP 403)" and w12["data"]["sources"]["bing"] == "שגיאה (HTTP 500)", w12["data"]["sources"])
ck(w12["data"]["gsc"] is None and len(m12) == 1, w12["data"]["gsc"])
ck("Search Console: שגיאה (HTTP 403)" in m12[0][2] and "Search Console: שגיאה (HTTP 403)" in m12[0][1], m12[0][2])
ck("Bing: שגיאה (HTTP 500)" in m12[0][2], m12[0][2])
# הרשאה בוטלה (invalid_grant) → "שגיאה — חבר מחדש" כמו שהוא
def gsc_revoked(start, end, dims):
    raise A.SourceError(A.RECONNECT)
m12b, s12b = [], FakeStore()
A.weekly_run(mkG(m12b), SUN, s12b, srcs(gsc=gsc_revoked))
ck(s12b.list("week")[0]["data"]["sources"]["gsc"] == "שגיאה — חבר מחדש", s12b.list("week")[0]["data"]["sources"])
# default_srcs: None מהמקור → SourceError עם הסטטוס
import seo_sources as S
os.environ["BING_WMT_KEY"] = "K"
orig = S.bing_query_stats_e
S.last_error["bing"] = "HTTP 999"  # שגיאה משותפת ישנה — לא אמורה לדלוף
S.bing_query_stats_e = lambda site, key, get=None: (None, "HTTP 403")
try:
    A.default_srcs(mkG([]), SUN)["bing"](); ck(False, "no raise")
except A.SourceError as e:
    ck(str(e) == "HTTP 403", str(e))
S.bing_query_stats_e = orig
os.environ.pop("BING_WMT_KEY")

# 13) שורת week תקועה ב-running מלפני שעתיים — מסומנת stale ונלקחת מחדש; ב-running טרי (10 דק') — לא
m13, s13 = [], FakeStore()
old = s13.add("week", {"state": "running", "started": dt.datetime.fromtimestamp(SUN - 7200, IL).isoformat()}, key="week:2026-W50")
r13 = A.weekly_run(mkG(m13), SUN, s13, srcs())
ck(r13["ran"] and len(m13) == 1, r13)
st13 = {r["id"]: r for r in s13.list("week")}
ck(st13[old["id"]]["status"] == "rejected" and st13[old["id"]]["data"].get("stale"), st13[old["id"]])
ck(sorted(r["status"] for r in st13.values()) == ["done", "rejected"], st13)
m14, s14 = [], FakeStore()
s14.add("week", {"state": "running", "started": dt.datetime.fromtimestamp(SUN - 600, IL).isoformat()}, key="week:2026-W50")
r14 = A.weekly_run(mkG(m14), SUN, s14, srcs())
ck(not r14["ran"] and r14["reason"] == "done" and not m14, r14)

# 14) חריגה בתוך לולאת הכותרות — רק הקטע נפגע; הריצה מגיעה ל-done והמייל יוצא
def claude_title_boom(body, timeout=60):
    if "desc" in body["system"] and "body_md" not in body["system"]:
        raise ZeroDivisionError("x")
    return claude_ok(body, timeout)
orig_pt = A.propose_title
A.propose_title = lambda *a, **k: 1 / 0
m15, s15 = [], FakeStore()
r15 = A.weekly_run(mkG(m15), SUN, s15, srcs())
A.propose_title = orig_pt
w15 = s15.list("week")[0]
ck(r15["ran"] and w15["status"] == "done" and "titles" in w15["data"]["errors"] and len(m15) == 1, w15["data"]["errors"])
ck(len(s15.list("draft")) == 2, "drafts still written")
# קטעים נוספים עטופים: top_queries / published
orig_tq = A._top_queries
A._top_queries = lambda *a, **k: 1 / 0
m16, s16 = [], FakeStore()
sr16 = dict(srcs(), articles=lambda: [{"key": "x", "data": None}])
r16 = A.weekly_run(mkG(m16), SUN, s16, sr16)
A._top_queries = orig_tq
w16 = s16.list("week")[0]["data"]
ck(r16["ran"] and len(m16) == 1 and "top_queries" in w16["errors"] and w16["top_queries"] == [], w16["errors"])

# 15) כותרת שאושרה / נדחתה ב-8 השבועות האחרונים — לא מוצעת שוב; ישנה יותר (10 שבועות) — מוצעת
P = "/נכסים/קרית-ביאליק"
for stt in ("approved", "rejected"):
    m17, s17 = [], FakeStore()
    s17.add("title", {"page": P}, key=P, status=stt)
    s17.rows[-1]["updated_at"] = "2026-11-20T10:00:00+00:00"
    A.weekly_run(mkG(m17), SUN, s17, srcs())
    ck(len(s17.list("title")) == 1 and not s17.list("title", status="pending"), (stt, s17.list("title")))
m18, s18 = [], FakeStore()
s18.add("title", {"page": P}, key=P, status="rejected")
s18.rows[-1]["created_at"] = s18.rows[-1]["updated_at"] = "2026-10-01T10:00:00+00:00"
A.weekly_run(mkG(m18), SUN, s18, srcs())
ck(len(s18.list("title", status="pending")) == 1, s18.list("title"))

# 16) מייל דרך _report_send_email_raw + רישום משלנו (לא 'דוח יומי — נשלח'); בלי APP_BASE_URL — כתובת ברירת מחדל
LOG19, RAW19, WR19 = [], [], []
G19 = mkG([])
G19["_report_send_email_raw"] = lambda subject, html, text, to=None, attachments=None: (RAW19.append((subject, html, text, to)), (True, "ok"))[1]
G19["_report_send_email"] = lambda *a, **k: (WR19.append(a), (True, "ok"))[1]
G19["_log_activity"] = lambda *a, **k: LOG19.append(a)
saved_base = os.environ.pop("APP_BASE_URL", None)
r19 = A.weekly_run(G19, SUN, FakeStore(), srcs())
ck(r19["mail"]["ok"] and len(RAW19) == 1 and not WR19, (r19, WR19))
ck(any(a[3] == "קידום האתר — מייל נשלח" and a[4] == RAW19[0][0] for a in LOG19), LOG19)
ck(not any("דוח יומי" in str(a) for a in LOG19), LOG19)
ck("https://remax-bot.onrender.com/v2/crm/seo" in RAW19[0][1] and "https://remax-bot.onrender.com/v2/crm/seo" in RAW19[0][2], "default link")
G19["_report_send_email_raw"] = lambda *a, **k: (False, "boom")
LOG19.clear()
r20 = A.weekly_run(G19, MON + 7 * 86400 - 86400, FakeStore(), srcs())
ck(r20["ran"] and r20["mail"]["ok"] is False and any(a[3] == "קידום האתר — מייל נכשל" for a in LOG19), (r20, LOG19))
if saved_base is not None:
    os.environ["APP_BASE_URL"] = saved_base


# --- הרצה ידנית (force): רביעי; פעם בשבוע; ראשון אחרי ידנית = no-op ---
WED = dt.datetime(2026, 12, 9, 11, 0, tzinfo=IL).timestamp()      # יום רביעי, שבוע 50
SUN50 = dt.datetime(2026, 12, 13, 5, 10, tzinfo=IL).timestamp()   # ראשון אחרי (שבוע 50 לפי ISO: ראשון = סוף שבוע?)
mail, st = [], FakeStore()
ck(A.weekly_run(mkG(mail), WED, st, srcs())["reason"] == "not_due", "wed without force")
res = A.weekly_run(mkG(mail), WED, st, srcs(), force=True)
ck(res["ran"] and res["week"] == A.week_key(WED), res)
wk_rows = st.list("week")
ck(len(wk_rows) == 1 and wk_rows[0]["status"] == "done" and wk_rows[0]["data"]["manual"] is True, wk_rows)
res2 = A.weekly_run(mkG(mail), WED + 3600, st, srcs(), force=True)
ck(not res2["ran"] and res2["reason"] == "done", res2)
n_mail = len(mail)
ck(A.week_key(SUN50) == A.week_key(WED), (A.week_key(SUN50), A.week_key(WED)))
res3 = A.weekly_run(mkG(mail), SUN50, st, srcs())
ck(not res3["ran"] and res3["reason"] == "done" and len(mail) == n_mail and len(st.list("week")) == 1, res3)
# force עדיין מכבד 'כבוי' ושורת running טרייה
st2 = FakeStore()
ck(A.weekly_run(mkG([], {"v2_seo": {"enabled": False}}), WED, st2, srcs(), force=True)["reason"] == "disabled", "disabled")
st3 = FakeStore(); st3.add("week", {"state": "running", "started": dt.datetime(2026, 12, 9, 10, 50, tzinfo=IL).isoformat()}, key=A.week_key(WED))
ck(A.weekly_run(mkG([]), WED, st3, srcs(), force=True)["reason"] == "done", "running row blocks")

print("OK", n)

# tests/seo/test_agent.py — המוח של סוכן הקידום: ניתוח, חבילת נתונים, בחירת נושא, כתיבה ובדיקה (בלי רשת)
import re, os, sys, json, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import seo_agent as A

n = 0
def ck(c, m):
    global n; assert c, m; n += 1

NOW = dt.datetime(2026, 12, 11, 10, 0)

# --- opportunities ---
now_rows = [
    {"keys": ["דירות למכירה בקרית ביאליק", "/נכסים/קרית-ביאליק"], "clicks": 2, "impressions": 300, "ctr": 0.006, "position": 11.2},
    {"keys": ["מחירי דירות מוצקין", "/עסקאות/קרית-מוצקין"], "clicks": 1, "impressions": 25, "ctr": 0.04, "position": 9.0},
    {"keys": ["רימקס פמילי", "/"], "clicks": 90, "impressions": 400, "ctr": 0.225, "position": 1.2},
    {"keys": ["דירה בקרית ים", "/נכסים/קרית-ים"], "clicks": 0, "impressions": 15, "ctr": 0, "position": 12},   # מתחת ל-20 הופעות
    {"keys": ["בית בקרית אתא", "/נכסים/קרית-אתא"], "clicks": 0, "impressions": 80, "ctr": 0, "position": 25},  # רחוק מדי
]
prev_rows = [
    {"keys": ["דירות למכירה בקרית ביאליק", "/נכסים/קרית-ביאליק"], "clicks": 1, "impressions": 200, "ctr": 0.005, "position": 15.2},
    {"keys": ["רימקס פמילי", "/"], "clicks": 80, "impressions": 380, "ctr": 0.21, "position": 1.1},
]
o = A.opportunities(now_rows, prev_rows)
ck([x["query"] for x in o["near"]] == ["דירות למכירה בקרית ביאליק", "מחירי דירות מוצקין"], o["near"])
ck(o["near"][0] == {"query": "דירות למכירה בקרית ביאליק", "page": "/נכסים/קרית-ביאליק", "position": 11.2, "impressions": 300}, o["near"][0])
ck([x["page"] for x in o["low_ctr"]] == ["/נכסים/קרית-ביאליק"], o["low_ctr"])
ck(o["low_ctr"][0]["impressions"] == 300 and abs(o["low_ctr"][0]["ctr"] - 0.006) < 1e-9, o["low_ctr"])
mv = {x["query"]: x["delta"] for x in o["movers"]}
ck(abs(mv["דירות למכירה בקרית ביאליק"] - 4.0) < 1e-9, mv)   # השתפר ב-4 מקומות
ck(A.opportunities([], []) == {"near": [], "low_ctr": [], "movers": []}, "empty")
many = [{"keys": ["q%d" % i, "/p"], "impressions": 30 + i, "ctr": 0.1, "position": 10} for i in range(30)]
ck(len(A.opportunities(many, [])["near"]) == 20, "cap 20")
ck(A.opportunities(many, [])["near"][0]["query"] == "q29", "by impressions")

# --- data_pack ---
def deal(d, city, street, amount, side="מוכר", nb=None, **kw):
    r = {"deal_date": d, "city": city, "street": street, "deal_amount": amount, "side": side,
         "client_name": "ישראל ישראלי", "client_phone": "0541234567", "agent": "סוכן"}
    if nb: r["nb"] = nb
    r.update(kw); return r

def lst(city, nb, rooms, price):
    return {"עיר / ישוב": city, "שכונה": nb, "חדרים": str(rooms), "מחיר": price, "כתובת": "x 1"}

deals = [
    deal("2026-03-01", "ביאליק", "אהוד מנור 3", 1800000, nb="אפק"),
    deal("2026-04-01", "ק. ביאליק", "עוזי חיטמן 5", 2000000, nb="אפק"),
    deal("2026-05-01", "קרית ביאליק", "נעמי שמר 7", 1900000, nb="אפק"),
    deal("2026-06-01", "ביאליק", "הברושים 9", 2100000, nb="אפק"),
    deal("2026-07-01", "ביאליק", "וייצמן 11", 1700000, nb="אפק"),
    deal("2026-07-02", "ביאליק", "וייצמן 11", 1700000, side="קונה", nb="אפק"),   # הצד השני של אותה עסקה
    deal("2026-08-01", "ביאליק", "גורדון 4", 5500, side="שוכר", nb="אפק"),          # שכירות — לא נספרת
    deal("2024-01-01", "ביאליק", "ישן 1", 900000, nb="אפק"),                         # מחוץ ל-12 חודשים
    deal("2026-05-05", "מוצקין", "בגין 12", 1500000),
    deal("2026-06-05", "מוצקין", "בגין 14", 1600000),
    deal("2026-06-06", "מוצקין", "אחד העם 3", 1550000, missing_since="2026-07-01"),   # נעלמה מהקובץ
]
listings = [lst("קרית ביאליק", "נאות אפק, אפקה", 4, "2,050,000"), lst("קרית ביאליק", "אפק", 4, "1950000"),
            lst("קרית ביאליק", "אפק", 4, "2000000"), lst("קרית ביאליק", "אפק", 5, "2600000"),
            lst("קרית ביאליק", "צור שלום", 3, "1400000"), lst("קרית מוצקין", "", 4, "1700000")]

ck(A.data_pack(deals, listings, "קרית מוצקין", None, NOW) is None, "city with 2 deals -> None")
p = A.data_pack(deals, listings, "קרית ביאליק", "אפק", NOW)
ck(p is not None, "nb with 5 deals -> pack")
ck(p["place"] == "אפק, קרית ביאליק", p["place"])
ck(p["n_deals_12m"] == 5, p)
ck(p["median_12m"] == 1900000, p)
ck(p["n_listings"] == 4 and p["asking_median"] == 2025000, p)
ck(p["year"] == 2026, p)
ck([4, 3, 2000000] in p["by_rooms"], p["by_rooms"])
ck(not any(r[0] == 5 for r in p["by_rooms"]), "rooms bucket under 3 omitted")
blob = json.dumps(p, ensure_ascii=False)
ck("ישראל" not in blob and "0541234567" not in blob and "סוכן" not in blob, "no pii in pack")
ck(A.data_pack(deals[:4], listings, "קרית ביאליק", "אפק", NOW) is None, "nb with 4 -> None")
pc = A.data_pack(deals, listings, "קרית ביאליק", None, NOW)
ck(pc and pc["place"] == "קרית ביאליק" and pc["n_deals_12m"] == 5 and pc["n_listings"] == 5, pc)
# עסקה בלי nb אבל עם nb_of מוזרק
p2 = A.data_pack([dict(d, nb=None) for d in deals], listings, "קרית ביאליק", "אפק", NOW,
                 nb_of=lambda r: "אפק" if "ביאליק" in (r.get("city") or "") else "")
ck(p2 and p2["n_deals_12m"] == 5, p2)
pr = A.data_pack(deals, listings, "קריות", None, NOW)
ck(pr and pr["place"] == "הקריות" and pr["n_deals_12m"] == 7, pr)
ck(pr.get("gap_pct") is not None, pr)

# --- numbers_ok ---
ok, bad = A.numbers_ok("חציון העסקאות שסגרנו: 1.9 מיליון ₪ ב-2026, לדירות 4 חדרים", p)
ck(ok and bad == [], bad)
ok, bad = A.numbers_ok("חציון 1,900,000 ₪ מתוך 5 עסקאות", p)
ck(ok, bad)
ok, bad = A.numbers_ok("מחיר ממוצע 2.4 מיליון ₪", p)
ck(not ok and bad == ["2.4 מיליון"], bad)
ok, bad = A.numbers_ok("ב-12 החודשים האחרונים, מחיר מבוקש 2,025,000", p)
ck(ok, bad)
ok, bad = A.numbers_ok("850 אלף ₪", p)
ck(not ok and bad == ["850 אלף"], bad)
ok, bad = A.numbers_ok("דירת 5 חדרים, קומה 3", p)
ck(ok, bad)

# --- no_pii ---
ck(A.no_pii("חציון 1,900,000 ₪ ב-2026"), "clean")
ck(not A.no_pii("התקשרו 054-1234567"), "phone")
ck(not A.no_pii("טלפון 0541234567"), "phone2")
ck(not A.no_pii("כתבו ל-a.b@x.co.il"), "mail")

# --- write_draft ---
class R:
    def __init__(s, code=200, data=None): s.status_code = code; s._d = data
    def json(s):
        if isinstance(s._d, Exception): raise s._d
        return s._d

def reply(obj, fence=True):
    t = json.dumps(obj, ensure_ascii=False)
    if fence: t = "```json\n" + t + "\n```"
    return R(200, {"content": [{"type": "thinking", "thinking": "..."}, {"type": "text", "text": t}]})

para = "בקרית ביאליק יש ביקוש יציב לדירות משפחתיות ושכונה ירוקה עם גנים ובתי ספר קרובים ותחבורה נוחה לכל הכיוונים. "
body = ("חציון העסקאות שסגרנו באפק ב-12 החודשים האחרונים עומד על 1.9 מיליון ₪, מתוך 5 עסקאות.\n\n"
        "## מה קובע את המחיר\n" + para * 52 + "\n\n- מצב הדירה\n- **קומה ומעלית**\n\n"
        "לבדיקה מדויקת: [הערכת שווי](/הערכת-שווי). בנושאי מס — כדאי להתייעץ עם רו\"ח או עו\"ד.")
good = {"title": "כמה שווה דירה באפק, קרית ביאליק", "description": "חציון העסקאות שסגרנו באפק: 1.9 מיליון ₪.",
        "h1": "כמה שווה דירה באפק?", "body_md": body,
        "faq": [["מה החציון?", "1.9 מיליון ₪ בעסקאות שסגרנו."], ["כמה עסקאות?", "5 עסקאות."], ["איך בודקים?", "הערכת שווי."]]}
topic = {"key": "worth|קרית ביאליק|אפק", "id": "worth", "audience": "sellers", "city": "קרית ביאליק", "nb": "אפק",
         "title": "כמה שווה דירה באפק, קרית ביאליק"}
calls = []
def cp_good(b, timeout=60):
    calls.append(b); return reply(good)
r = A.write_draft(topic, p, cp_good, ["מדריך שכונת אפק"])
ck(r["ok"], r["reason"])
ck(calls[0]["model"] == "claude-opus-5-5" and calls[0]["messages"][0]["role"] == "user", calls[0].keys())
prompt = calls[0]["system"] + calls[0]["messages"][0]["content"]
for w in ("עסקאות שסגרנו", "נכסים בשיווק אצלנו", "עו\"ד", "רו\"ח", "600", "1,200", "JSON", "1900000"):
    ck(w in prompt, w)
a = r["article"]
ck(a["slug"] == "כמה-שווה-דירה-באפק-קרית-ביאליק" == A.slug(a["slug"]), a["slug"])
# כתובות בעברית לכל תבנית; ייחודיות לכל מפתח נושא
sl_all = {(t["id"], c, nb): A._topic_slug(t["audience"], c, nb, t["id"], "2026")
          for t in A.TOPICS for c, nb in (("קרית ביאליק", None), ("קרית ביאליק", "אפק"), ("קרית מוצקין", None), (A.REGION, None))
          if not ((t["scope"] == "region") != (c == A.REGION) or (t["scope"] == "nb" and not nb) or (t["scope"] == "city" and nb))}
ck(len(set(sl_all.values())) == len(sl_all), sl_all)
ck(sl_all[("prices", "קרית ביאליק", None)] == "מחירי-עסקאות-בקרית-ביאליק-2026", sl_all)
ck(sl_all[("nb-guide", "קרית ביאליק", "אפק")] == "מדריך-שכונת-אפק-קרית-ביאליק", sl_all)
ck(sl_all[("how-sell", A.REGION, None)] == "איך-מוכרים-דירה-בקריות", sl_all)
ck(all(not v.startswith(("sellers", "buyers")) and re.search("[א-ת]", v) for v in sl_all.values()), sl_all)
ck(a["city"] == "קרית ביאליק" and a["nb"] == "אפק" and a["audience"] == "sellers", a)
ck(a["faq"][0] == ["מה החציון?", "1.9 מיליון ₪ בעסקאות שסגרנו."], a["faq"])
ck(r["topic"] is topic and r["pack"] is p, "topic+pack carried")

def run(obj, fence=True, titles=()):
    return A.write_draft(topic, p, lambda b, timeout=60: reply(obj, fence), list(titles))

r = run(dict(good, body_md=body.replace("מתוך 5 עסקאות", "מתוך 5 עסקאות ומחיר שיא של 2.4 מיליון ₪")))
ck(not r["ok"] and r["reason"].startswith("numbers") and "2.4 מיליון" in r["reason"], r["reason"])
r = run(dict(good, body_md=body + "\n\nלפרטים: 054-1234567"))
ck(not r["ok"] and r["reason"] == "pii", r["reason"])
r = A.write_draft(topic, p, lambda b, timeout=60: R(200, {"content": [{"type": "text", "text": "{לא json"}]}), [])
ck(not r["ok"] and r["reason"] == "bad_json", r["reason"])
r = run(good, fence=False)
ck(r["ok"], r["reason"])
r = A.write_draft(topic, p, lambda b, timeout=60: R(529, {}), [])
ck(not r["ok"] and r["reason"] == "claude_http_529", r["reason"])
def boom(b, timeout=60): raise RuntimeError("net")
r = A.write_draft(topic, p, boom, [])
ck(not r["ok"] and r["reason"] == "claude_error", r["reason"])
r = A.write_draft(topic, p, lambda b, timeout=60: R(200, ValueError("x")), [])
ck(not r["ok"] and r["reason"] == "bad_json", r["reason"])
r = run(dict(good, body_md="חציון 1.9 מיליון ₪."))
ck(not r["ok"] and r["reason"].startswith("length"), r["reason"])
r = run(good, titles=["כמה  שווה דירה באפק, קרית ביאליק!"])
ck(not r["ok"] and r["reason"] == "dup_title", r["reason"])
r = run(dict(good, faq=good["faq"][:2]))
ck(not r["ok"] and r["reason"] == "faq_count", r["reason"])
r = run({k: v for k, v in good.items() if k != "h1"})
ck(not r["ok"] and r["reason"] == "missing_fields", r["reason"])
r = run(dict(good, body_md=body + "\n\n[מקור](https://www.madlan.co.il)"))
ck(not r["ok"] and r["reason"] == "external_link", r["reason"])

# --- pick_topics ---
packs = {("קרית ביאליק", None): pc, ("קרית ביאליק", "אפק"): p, ("קריות", None): pr}
t = A.pick_topics(o, [], set(), packs, k=2)
ck(len(t) == 2 and {x["audience"] for x in t} == {"sellers", "buyers"}, t)
ck(all(x.get("slug") and x.get("key") and x.get("title") and x.get("pack") for x in t), t)
ck(t[0]["city"] == "קרית ביאליק", t[0])   # עדיפות ל-near של ביאליק
rej = {x["key"] for x in t}
t2 = A.pick_topics(o, [], rej, packs, k=2)
ck(not ({x["key"] for x in t2} & rej), (rej, t2))
t3 = A.pick_topics(o, [x["slug"] for x in t], set(), packs, k=2)
ck(not ({(x["id"], x["city"], x["nb"]) for x in t3} & {(x["id"], x["city"], x["nb"]) for x in t}), t3)
ck(A.pick_topics(o, [], set(), {}, k=2) == [], "no packs -> nothing")
ck(len(A.TOPICS) == 6 and {x["audience"] for x in A.TOPICS} == {"sellers", "buyers"}, A.TOPICS)

# --- fix round 1 ---
pk = dict(p, gap_pct=6.6)   # median 1.9M, window_months 12, n 5
for bad_t in ("ב2.4 מיליון", "ב2,400,000", "2.4M ₪", "בין 1.5 ל-2.1 מיליון", "1.8–2.4 מיליון", "8%", "12%",
              "חצי מיליון", "2.4 מ׳", "850K"):
    ok, bad = A.numbers_ok(bad_t, pk)
    ck(not ok and bad, (bad_t, bad))
for ok_t in ("₪1.9M", "6.6 אחוזים", "פער של 6.6%", "ב1.9 מיליון", "1.9 מ׳", "1,900,000–2,025,000", "דירה 4 חד' ב-2026",
             "מ\"ר: 5 חדרים", "12 החודשים"):
    ok, bad = A.numbers_ok(ok_t, pk)
    ck(ok, (ok_t, bad))
ok, bad = A.numbers_ok("בין 1.5 ל-2.1 מיליון", pk)
ck(bad == ["1.5 מיליון", "2.1 מיליון"], bad)
ck(not A.numbers_ok("6.6%", {k: v for k, v in p.items() if k != "gap_pct"})[0], "percent without gap_pct")
ck(A.numbers_ok("7.4 אחוז", pk)[0] and not A.numbers_ok("7.7 אחוז", pk)[0], "±1 point")
ck(A.numbers_ok("חצי מיליון", dict(pk, asking_median=500000))[0], "half million parsed")
# פסיק עשרוני ('2,4 מיליון' = 2.4M), מיל׳ / מיל' ומיליארד
ok, bad = A.numbers_ok("מחיר של 2,4 מיליון ₪", pk)
ck(not ok and bad == ["2,4 מיליון"], bad)
ck(A.numbers_ok("חציון של 1,9 מיליון", pk)[0] and A.numbers_ok("1,900,000 ₪", pk)[0] and A.numbers_ok("1,900,000, ועוד", pk)[0], "comma")
ok, bad = A.numbers_ok("בין 1,8 ל-2,4 מיליון", pk)
ck(bad == ["1,8 מיליון", "2,4 מיליון"], bad)
ck(A.numbers_ok("1.9 מיל׳", pk)[0] and A.numbers_ok("1,9 מיל'", pk)[0] and not A.numbers_ok("2.4 מיל׳", pk)[0], "mil")
ok, bad = A.numbers_ok("שוק של 2 מיליארד", pk)
ck(not ok and bad == ["2 מיליארד"], bad)

# listings: active sales only
L2 = [lst("קרית ביאליק", "", 4, "2000000") for _ in range(3)] + [
    dict(lst("קרית ביאליק", "", 4, "9000000"), **{"סוג עסקה": "מסחרי"}),
    dict(lst("קרית ביאליק", "", 4, "8000000"), **{"סוג עסקה": "השכרה"}),
    dict(lst("קרית ביאליק", "", 4, "7000000"), **{"סוג עסקה": "מכירה", "ירד מפרסום": "2026-11-01"}),
    dict(lst("קרית ביאליק", "", 4, "6000000"), **{"סטטוס": "ירד מפרסום"}),
    dict(lst("קרית ביאליק", "", 4, "2000000"), **{"סוג עסקה": "מכירה", "סטטוס": "פעילה"})]
pl = A.data_pack(deals, L2, "קרית ביאליק", None, NOW)
ck(pl["n_listings"] == 4 and pl["asking_median"] == 2000000, pl)

# dedupe sides by normalized street key
D2 = [deal("2026-05-01", "ביאליק", "וייצמן 11", 1700000), deal("2026-05-03", "ביאליק", "רח' וייצמן 11, קרית ביאליק", 1700000, side="קונה"),
      deal("2026-05-02", "ביאליק", "וייצמן 13", 1700000),
      deal("2026-06-01", "ביאליק", "", 1800000), deal("2026-06-02", "ביאליק", "", 1800000, side="קונה")]
pd2 = A.data_pack(D2, [], "קרית ביאליק", None, NOW)
ck(pd2["n_deals_12m"] == 4, pd2)

# pick_topics: never two of the same audience
only_sell = {("קריות", None): pr}
ts = A.pick_topics(o, [], set(), only_sell, k=2)
ck(len(ts) == 1 and ts[0]["audience"] == "sellers", ts)
ck(len(A.pick_topics(o, [], set(), packs, k=3)) == 2, "k=3 still one per audience")

print("OK", n)

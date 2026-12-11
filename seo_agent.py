# seo_agent.py
"""[SEO-AGENT 11/12] סוכן הקידום לאתר — "המוח" (חלק טהור): ניתוח הזדמנויות מ-Search Console, חבילת נתונים
שמכבדת את ספי הפרטיות, בחירת נושא, כתיבת טיוטת מאמר עם Claude ובדיקתה. בלי ייבוא מ-app.py/effie_v2.py —
התלויות (claude_post, שורות העסקאות והנכסים) מוזרקות. ספק: docs/superpowers/specs/2026-12-11-seo-agent-design.md"""
import re
import json
import difflib
import datetime as _dt
from urllib.parse import unquote

import deals_history as _dh

MODEL = "claude-opus-5-5"
MIN_CITY_DEALS = 3       # ספי פרטיות (כמו שוק הדירות באתר)
MIN_NB_DEALS = 5
MIN_ROOMS_BUCKET = 3     # שורת חדרים בטבלה — רק עם 3+ נכסים
WINDOW_DAYS = 365
REGION = "קריות"         # נושא אזורי (כל הקריות)
REGION_PLACE = "הקריות"
MIN_WORDS, MAX_WORDS = 600, 1200
_CITY_IDX = {"city": {c: [] for c in _dh.CITIES}}   # 'ביאליק' / 'ק. ביאליק' → 'קרית ביאליק'
_KRAYOT = ("קרית ביאליק", "קרית מוצקין", "קרית ים", "קרית אתא", "קרית חיים")

# ── תבניות נושא ────────────────────────────────────────────────────────────
TOPICS = [
    {"id": "worth", "audience": "sellers", "scope": "place", "tpl": "כמה שווה דירה ב{place}"},
    {"id": "prices", "audience": "sellers", "scope": "city", "tpl": "מחירי עסקאות ב{city} {year}"},
    {"id": "ask-vs-deal", "audience": "sellers", "scope": "region", "tpl": "מחיר מבוקש מול מחיר עסקה בקריות"},
    {"id": "how-sell", "audience": "sellers", "scope": "region", "tpl": "איך מוכרים דירה בקריות — שלב אחר שלב"},
    {"id": "nb-guide", "audience": "buyers", "scope": "nb", "tpl": "מדריך שכונת {nb} ב{city}"},
    {"id": "rooms", "audience": "buyers", "scope": "city", "tpl": "דירות {rooms} חדרים ב{city}: מה מקבלים בכל תקציב"},
]


def slug(s):
    """זהה ל-refsite.textutil.slug — אותן כתובות כמו באתר."""
    t = re.sub(r"[^\w֐-׿]+", "-", str(s or ""))
    return re.sub(r"-+", "-", t).strip("-")


def _num(v):
    t = re.sub(r"[,\s₪]", "", str(v if v is not None else ""))
    try:
        f = float(t)
    except ValueError:
        return None
    return f if f > 0 else None


def _median(xs):
    xs = sorted(xs)
    if not xs:
        return None
    m = len(xs) // 2
    v = xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2
    return int(round(v))


# ── ניתוח הזדמנויות ─────────────────────────────────────────────────────────
def _kv(r):
    k = r.get("keys") or []
    return (k[0] if len(k) > 0 else ""), (k[1] if len(k) > 1 else "")


def opportunities(gsc_now, gsc_prev):
    """שורות GSC (dimensions query,page) של השבוע מול הקודם →
    near: מיקום 8–20 עם 20+ הופעות (עד 20, לפי הופעות); low_ctr: עמודים עם 200+ הופעות ו-CTR מתחת ל-1.5%;
    movers: שאילתות שהמיקום שלהן השתנה (delta חיובי = עלייה)."""
    near, pages, prev = [], {}, {}
    for r in gsc_prev or []:
        q, _ = _kv(r)
        if q and r.get("position") is not None:
            prev.setdefault(q, float(r["position"]))
    movers = []
    for r in gsc_now or []:
        q, pg = _kv(r)
        imp = int(r.get("impressions") or 0)
        pos = float(r.get("position") or 0)
        if q and 8 <= pos <= 20 and imp >= 20:
            near.append({"query": q, "page": pg, "position": pos, "impressions": imp})
        if pg:
            a = pages.setdefault(pg, [0, 0.0])
            a[0] += imp
            a[1] += float(r["ctr"]) * imp if r.get("ctr") is not None else float(r.get("clicks") or 0)
        if q in prev and pos:
            d = round(prev[q] - pos, 2)
            if d:
                movers.append({"query": q, "delta": d})
    near.sort(key=lambda x: -x["impressions"])
    low = [{"page": pg, "impressions": imp, "ctr": (clk / imp if imp else 0.0)}
           for pg, (imp, clk) in pages.items() if imp >= 200 and (clk / imp if imp else 0) < 0.015]
    low.sort(key=lambda x: -x["impressions"])
    movers.sort(key=lambda x: -abs(x["delta"]))
    return {"near": near[:20], "low_ctr": low, "movers": movers[:20]}


# ── חבילת נתונים ────────────────────────────────────────────────────────────
def _canon_city(c, text=""):
    return _dh._city_canon(c, _CITY_IDX) if c else _dh._city_from_text(text, _CITY_IDX)


def _date(v):
    try:
        return _dt.date.fromisoformat(str(v)[:10])
    except Exception:
        return None


def _in_place(city_c, nb_label, city, nb):
    if city == REGION:
        return city_c in _KRAYOT or (city_c == "חיפה" and _dh._label_has(nb_label, ["קרית חיים"]))
    haim = city == "קרית חיים" and city_c == "חיפה" and _dh._label_has(nb_label, ["קרית חיים"])   # ביד2: שכונה של חיפה
    if not haim and city_c != _dh._city_n(city):
        return False
    return (not nb) or _dh._label_has(nb_label, [nb])


def _listing_live_sale(l):
    """רק נכסים בשיווק למכירה: 'סוג עסקה' מכירה (או ריק — שורה ישנה), לא השכרה/מסחרי, ולא 'ירד מפרסום'."""
    deal = str(l.get("סוג עסקה") or "").strip()
    if deal and deal != "מכירה":
        return False
    return not l.get("ירד מפרסום") and "ירד" not in str(l.get("סטטוס") or "")


_CITY_WORDS = sorted({w for c in _dh.CITIES for w in (c, c.replace("קרית ", ""))} | {"קריית", "קרית", "ק."}, key=len, reverse=True)


def _street_key(st):
    """שם הרחוב + מספר הבית הראשון, בלי שם עיר ופיסוק. רחוב ריק → None (לא מאחדים)."""
    s = _dh._osm_norm(st)
    for w in _CITY_WORDS:
        s = re.sub(r"(^|[\s,])" + re.escape(w) + r"(?=$|[\s,])", " ", s)
    m = re.search(r"\d+", s)
    name = re.sub(r"[^\w֐-׿ ]", " ", s[:m.start()] if m else s)
    name = re.sub(r"^(?:רח|רחוב|שד|שדרות)\s+", "", re.sub(r"\s+", " ", name).strip())
    if not name:
        return None
    return name + "|" + (m.group(0) if m else "")


def data_pack(deals, listings, city, nb, now, nb_of=None):
    """עסקאות שסגרנו (deal_history פעילות, מכירה בלבד) + הנכסים בשיווק אצלנו → חבילת המספרים היחידה
    שמותר למאמר להשתמש בה. ספים: עיר 3+, שכונה 5+ עסקאות ב-12 החודשים האחרונים; מתחת לסף → None.
    אין שמות לקוחות, טלפונים, סוכנים או 'זמן מכירה'. nb_of(row) → שכונת העסקה (ברירת מחדל row['nb'])."""
    nb_of = nb_of or (lambda r: r.get("nb") or r.get("neighborhood") or "")
    today = now.date() if isinstance(now, _dt.datetime) else now
    since = today - _dt.timedelta(days=WINDOW_DAYS)
    seen, amounts = [], []
    for r in _dh.by_kind(_dh.active_rows(deals or []), "sale"):
        d, amt = _date(r.get("deal_date")), _num(r.get("deal_amount"))
        if not d or d < since or d > today or not amt or amt < 150000:
            continue
        if not _in_place(_canon_city(r.get("city"), r.get("street")), nb_of(r) or "", city, nb):
            continue
        sk = _street_key(r.get("street"))
        key = (sk, int(amt)) if sk else None
        if key and any(k == key and abs((d - d2).days) <= 14 for k, d2 in seen):   # שני הצדדים של אותה עסקה
            continue
        seen.append((key, d))
        amounts.append(amt)
    if len(amounts) < (MIN_NB_DEALS if nb else MIN_CITY_DEALS):
        return None
    asks, rooms = [], {}
    for l in listings or []:
        if not _listing_live_sale(l):
            continue
        if not _in_place(_canon_city(l.get("עיר / ישוב") or l.get("עיר")), l.get("שכונה") or "", city, nb):
            continue
        pr = _num(l.get("מחיר"))
        if not pr or pr < 150000:
            continue
        asks.append(pr)
        rm = _num(l.get("חדרים"))
        if rm:
            rooms.setdefault(int(rm) if rm == int(rm) else rm, []).append(pr)
    place = REGION_PLACE if city == REGION else (("%s, %s" % (nb, city)) if nb else city)
    med, ask = _median(amounts), _median(asks)
    pack = {"place": place, "n_deals_12m": len(amounts), "median_12m": med,
            "by_rooms": [[k, len(v), _median(v)] for k, v in sorted(rooms.items()) if len(v) >= MIN_ROOMS_BUCKET],
            "asking_median": ask, "n_listings": len(asks), "year": today.year, "window_months": 12}
    if med and ask:
        pack["gap_pct"] = round((ask - med) / med * 100, 1)
    return pack


# ── בחירת נושא ──────────────────────────────────────────────────────────────
_SLUG_TPL = {"worth": "כמה שווה דירה ב{place}", "prices": "מחירי עסקאות ב{city} {year}",
             "ask-vs-deal": "מחיר מבוקש מול מחיר עסקה בקריות", "how-sell": "איך מוכרים דירה בקריות",
             "nb-guide": "מדריך שכונת {nb} {city}", "rooms": "דירות לפי חדרים ב{city}"}


def _topic_slug(audience, city, nb, tid, year=""):
    """כתובת בעברית (אותה slug של האתר): נושא + מקום. בלי חלקים משתנים מלבד שנה במחירי עסקאות —
    כתובת אחת לכל מפתח נושא (tid|city|nb)."""
    place = REGION if city == REGION else ("%s %s" % (nb, city) if nb else city)
    tpl = _SLUG_TPL.get(tid)
    if not tpl:
        return "%s-%s-%s" % (audience, slug(place), tid)
    return slug(tpl.format(place=place, city=city or "", nb=nb or "", year=year or ""))


def _short(city):
    return re.sub(r"^קרית\s+", "", city or "")


def _score(opps, city, nb):
    """הופעות של near/low_ctr שמזכירות את המקום (שאילתה או כתובת העמוד)."""
    names = [x for x in ({nb} if nb else {_short(city), city, slug(city)} if city != REGION else {REGION}) if x]
    s = 0
    for it in (opps or {}).get("near") or []:
        t = (it.get("query") or "") + " " + unquote(it.get("page") or "")
        if any(nm in t for nm in names):
            s += 2 * int(it.get("impressions") or 0)
    for it in (opps or {}).get("low_ctr") or []:
        if any(nm in unquote(it.get("page") or "") for nm in names):
            s += int(it.get("impressions") or 0)
    return s


def pick_topics(opps, existing_slugs, rejected_keys, packs, k=2):
    """packs: {(city, nb|None): pack}; אזורי = (REGION, None). אחד למוכרים ואחד לקונים, עדיפות למקום שיש לו
    הזדמנויות (near / CTR נמוך). בלי נושא שנדחה (key) ובלי מאמר קיים לאותו מקום ותבנית (slug)."""
    existing, rejected = set(existing_slugs or ()), set(rejected_keys or ())
    cands = []
    for (city, nb), pack in (packs or {}).items():
        if not pack:
            continue
        for t in TOPICS:
            sc = t["scope"]
            if (sc == "region") != (city == REGION) or (sc == "nb" and not nb) or (sc == "city" and nb):
                continue
            rooms = None
            if t["id"] == "rooms":
                if not pack.get("by_rooms"):
                    continue
                rooms = max(pack["by_rooms"], key=lambda x: x[1])[0]
            key = "%s|%s|%s" % (t["id"], city, nb or "")
            sl = _topic_slug(t["audience"], city, nb, t["id"], pack.get("year") or "")
            if key in rejected or sl in existing:
                continue
            title = t["tpl"].format(place=pack.get("place") or city, city=city, nb=nb or "",
                                    year=pack.get("year") or "", rooms=rooms or "")
            cands.append({"key": key, "id": t["id"], "audience": t["audience"], "city": city, "nb": nb,
                          "rooms": rooms, "year": pack.get("year") or "", "title": title, "slug": sl, "pack": pack,
                          "score": _score(opps, city, nb), "n": pack.get("n_deals_12m") or 0})
    cands.sort(key=lambda c: (-c["score"], -c["n"], c["key"]))
    out = []
    for aud in ("sellers", "buyers"):
        c = next((c for c in cands if c["audience"] == aud), None)
        if c:
            out.append(c)
    return out[:k]   # לעולם לא שני נושאים לאותו קהל


# ── בדיקות טקסט ─────────────────────────────────────────────────────────────
_BIG_UNIT = r"(?:מיליארד|מיליון|מליון|מיל[׳']|אלף|M(?![A-Za-z])|K(?![A-Za-z])|מ[׳'](?!ר))"
# '2,4 מיליון' — פסיק עשרוני (1–2 ספרות ואז יחידה, או טווח שאחריו מספר) ; '1,900,000' — מפריד אלפים
_NUM_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+,\d{1,2}(?=\s*" + _BIG_UNIT +
                     r"|\s*(?:-|–|—|עד|ו?ל-?)\s*\d)|\d+(?:\.\d+)?)"
                     r"(\s*(?:מיליארד|מיליון|מליון|מיל[׳']|אלף|אחוזים|אחוז|%)|(?:M|K)(?![A-Za-z])|\s*מ[׳'](?!ר))?"
                     r"(\s*(?:חדרים|חדר|חד'|חד׳))?")
_HALF_RE = re.compile(r"חצי\s+(?:מיליון|מליון)")
_RANGE_SEP = re.compile(r"^\s*(?:-|–|—|עד|ו?ל-?|ל)\s*$")
_SCALE = {"מיליארד": 1_000_000_000, "מיליון": 1_000_000, "מליון": 1_000_000, "M": 1_000_000, "מ׳": 1_000_000, "מ'": 1_000_000,
          "מיל׳": 1_000_000, "מיל'": 1_000_000,
          "אלף": 1000, "K": 1000}


def _pack_values(pack):
    out = []
    def walk(v):
        if isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            out.append(float(v))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
    walk(pack or {})
    return out


def numbers_ok(text, pack):
    """כל מספר בטקסט חייב להתאים (עד 1%) לערך בחבילה. פטורים: מספרים מתחת ל-10, שנים, מספר חדרים.
    אחוזים — לעולם לא פטורים, ומותאמים רק ל-gap_pct (±1 נקודה). טווח ('בין 1.5 ל-2.1 מיליון', '1.8–2.4 מיליון')
    — היחידה של המספר השני חלה גם על הראשון. מחזיר (תקין, רשימת המספרים הבעייתיים)."""
    t = str(text or "")
    vals, bad = _pack_values(pack), []
    gap = (pack or {}).get("gap_pct")
    toks = []
    for m in _NUM_RE.finditer(t):
        unit = (m.group(2) or "").strip()
        toks.append({"raw": m.group(1), "unit": unit, "rooms": bool(m.group(3)), "s": m.start(), "e": m.end(),
                     "ue": m.start(2) if m.group(2) else m.end(1)})
    for i, tk in enumerate(toks[:-1]):   # יחידה של טווח חוזרת למספר הראשון
        nx = toks[i + 1]
        if not tk["unit"] and nx["unit"] and _RANGE_SEP.match(t[tk["ue"]:nx["s"]]):
            tk["unit"] = nx["unit"]
    for tk in toks:
        raw, unit = tk["raw"], tk["unit"]
        v = float(raw.replace(",", ".") if re.fullmatch(r"\d+,\d{1,2}", raw) else raw.replace(",", ""))
        label = raw + (" " + unit if unit and unit not in ("%", "M", "K") else unit)
        if unit in ("%", "אחוז", "אחוזים"):
            if not isinstance(gap, (int, float)) or abs(v - gap) > 1:
                bad.append(label)
            continue
        v *= _SCALE.get(unit, 1)
        if tk["rooms"] or v < 10 or (not unit and "," not in raw and v == int(v) and 1990 <= v <= 2100):
            continue
        if not any(abs(v - p) <= 0.01 * max(abs(p), 1) for p in vals):
            bad.append(label)
    for m in _HALF_RE.finditer(t):
        if not any(abs(500000 - p) <= 5000 for p in vals):
            bad.append(m.group(0))
    return (not bad), bad


_PHONE_RE = re.compile(r"(?<![\d,.])(?:\+?972[-\s]?|0)\d{1,2}[-\s]?\d{3}[-\s]?\d{4}(?![\d,.])|(?<![\d,.])\d{9,10}(?![\d,.])")
_MAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def no_pii(text):
    t = str(text or "")
    return not _PHONE_RE.search(t) and not _MAIL_RE.search(t)


# ── כתיבת הטיוטה ───────────────────────────────────────────────────────────
SYSTEM_PROMPT = """אתה כותב תוכן לאתר של משרד תיווך בקריות (צפון מפרץ חיפה). הכותב הרשום של המאמר הוא זכיין המשרד.
אתה כותב בעברית תקנית, בגוף ראשון רבים בשם המשרד ("סגרנו", "אצלנו"), בטון מקצועי, ענייני ולא שיווקי מדי.

חובות:
1. הפסקה הראשונה עונה ישירות ובמשפט אחד או שניים על השאלה שבכותרת — עם המספר המרכזי מחבילת הנתונים.
2. כל מספר במאמר (מחיר, כמות, אחוז) חייב להופיע בחבילת הנתונים, בלי שינוי ובלי חישובים חדשים. אסור להמציא מספרים, טווחים, ממוצעים או אחוזים. מותר לכתוב מחיר כ"1.9 מיליון ₪" רק כשהוא תואם לערך בחבילה בדיוק של 1%. מספר חדרים ושנים מותרים.
3. עסקאות מהחבילה הן תמיד "עסקאות שסגרנו" (של המשרד), ולעולם לא "השוק", "מחירי השוק" או "כל העסקאות באזור". מחירים מבוקשים הם "נכסים בשיווק אצלנו".
4. אין שמות לקוחות, טלפונים, מיילים, כתובות מדויקות עם מספר בית, ואין "זמן מכירה" או "כמה זמן לוקח למכור".
5. בנושאי מס, משפט ומשכנתאות — רק הסבר כללי, ובסוף הפסקה הפניה להתייעצות עם עו"ד או רו"ח. בלי סכומי מס ובלי שיעורי מס.
6. אורך גוף המאמר: 600 עד 1,200 מילים.
7. 3 עד 5 שאלות נפוצות עם תשובות קצרות (משפט עד שלושה), באותם כללים.
8. פורמט הגוף (body_md) — Markdown מצומצם בלבד: כותרות ## ו-###, פסקאות, רשימות שמתחילות ב-"- ", **הדגשה**, וקישורים [טקסט](/נתיב). בלי טבלאות, בלי תמונות, בלי HTML ובלי כותרת # (ה-h1 בשדה נפרד).
9. קישורים — רק פנימיים לנתיבים האלה: {links}. בלי קישורים חיצוניים.
10. אל תכתוב שם של משרד, מותג או אדם.

הפלט: אובייקט JSON אחד בלבד, בלי טקסט לפניו או אחריו, עם השדות:
{{"title": "כותרת לדף (עד 60 תווים)", "description": "תיאור לגוגל (עד 155 תווים)", "h1": "כותרת ראשית", "body_md": "גוף המאמר", "faq": [["שאלה", "תשובה"], ...]}}"""

USER_PROMPT = """נושא המאמר: {title}
קהל היעד: {aud}
מקום: {place}

חבילת הנתונים (המקור היחיד למספרים; עסקאות = עסקאות שסגרנו ב-{wm} החודשים האחרונים, מכירה בלבד):
{pack}

מקרא:
- n_deals_12m — מספר העסקאות שסגרנו; median_12m — חציון המחיר בעסקאות שסגרנו.
- asking_median / n_listings — חציון המחיר המבוקש ומספר הנכסים בשיווק אצלנו.
- by_rooms — [חדרים, מספר נכסים בשיווק אצלנו, חציון המחיר המבוקש].
- gap_pct (אם קיים) — הפער באחוזים בין החציון המבוקש לחציון העסקאות שסגרנו.

כתוב את המאמר לפי החובות והחזר JSON בלבד."""

_AUD = {"sellers": "בעלי דירות ששוקלים למכור", "buyers": "קונים שמחפשים דירה"}
_KEYS = ("title", "description", "h1", "body_md", "faq")


def _links(city):
    ls = ["/הערכת-שווי", "/סוכן-ai"]
    cities = _KRAYOT if city == REGION else (city,)
    for c in cities:
        ls += ["/נכסים/" + slug(c), "/עסקאות/" + slug(c)]
    return ", ".join(ls)


def build_prompt(topic, pack):
    system = SYSTEM_PROMPT.format(links=_links(topic.get("city")))
    user = USER_PROMPT.format(title=topic.get("title") or "", aud=_AUD.get(topic.get("audience"), ""),
                              place=pack.get("place") or "", wm=pack.get("window_months") or 12,
                              pack=json.dumps(pack, ensure_ascii=False, indent=1))
    return system, user


def _claude_text(j):
    return "".join(b.get("text", "") for b in ((j or {}).get("content") or []) if b.get("type") == "text").strip()


def _parse_json(text):
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(text or "").strip())
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        d = json.loads(t[a:b + 1])
    except Exception:
        return None
    return d if isinstance(d, dict) else None


def _tnorm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^\w֐-׿\s]", " ", str(s or "").lower())).strip()


def _words(md):
    return len(re.findall(r"[\w֐-׿]+", re.sub(r"\]\([^)]*\)", "]", str(md or ""))))


def write_draft(topic, pack, claude_post, existing_titles):
    """כתיבת טיוטה ובדיקתה. מחזיר {"ok","article","reason","topic","pack"} — Task 9 שומר data={topic,pack,article}."""
    res = {"ok": False, "article": None, "reason": "", "topic": topic, "pack": pack}
    system, user = build_prompt(topic, pack)
    body = {"model": MODEL, "max_tokens": 8000, "system": system, "messages": [{"role": "user", "content": user}]}
    try:
        r = claude_post(body, timeout=120)
    except Exception:
        res["reason"] = "claude_error"
        return res
    if getattr(r, "status_code", 0) != 200:
        res["reason"] = "claude_http_%s" % getattr(r, "status_code", "?")
        return res
    try:
        d = _parse_json(_claude_text(r.json()))
    except Exception:
        d = None
    if d is None:
        res["reason"] = "bad_json"
        return res
    if any(not d.get(k) for k in _KEYS) or not isinstance(d.get("faq"), list):
        res["reason"] = "missing_fields"
        return res
    faq = [[str(x[0]).strip(), str(x[1]).strip()] for x in d["faq"]
           if isinstance(x, (list, tuple)) and len(x) >= 2 and str(x[0]).strip() and str(x[1]).strip()]
    art = {k: str(d[k]).strip() for k in ("title", "description", "h1", "body_md")}
    art["faq"] = faq
    every = "\n".join([art["title"], art["description"], art["h1"], art["body_md"]] + [q + "\n" + a for q, a in faq])
    if not no_pii(every):
        res["reason"] = "pii"
        return res
    ok, bad = numbers_ok(every, pack)
    if not ok:
        res["reason"] = "numbers: " + ", ".join(bad)
        return res
    if re.search(r"\]\(\s*(?!/)", art["body_md"]) or re.search(r"https?://|www\.", every):
        res["reason"] = "external_link"
        return res
    w = _words(art["body_md"])
    if not MIN_WORDS <= w <= MAX_WORDS:
        res["reason"] = "length: %d" % w
        return res
    if not 3 <= len(faq) <= 5:
        res["reason"] = "faq_count"
        return res
    tn = _tnorm(art["title"])
    if any(_tnorm(t) == tn or difflib.SequenceMatcher(None, _tnorm(t), tn).ratio() >= 0.92 for t in existing_titles or ()):
        res["reason"] = "dup_title"
        return res
    art.update(slug=topic.get("slug") or _topic_slug(topic.get("audience"), topic.get("city"), topic.get("nb"), topic.get("id"),
                                                      topic.get("year") or ""),
               city=topic.get("city") or "", nb=topic.get("nb") or "", audience=topic.get("audience") or "")
    res.update(ok=True, article=art)
    return res


# ════════════════════════════════════════════════════════════════════════════
# [SEO-AGENT 11/12 · Task 9] הריצה השבועית: אחסון (seo_items), מקורות, הצעות כותרת, טיוטות, סיכום ומייל, לולאה.
# ════════════════════════════════════════════════════════════════════════════
import os as _os
import html as _html
import time as _time
import logging as _logging
import threading as _threading
from urllib.parse import urlsplit as _urlsplit
from zoneinfo import ZoneInfo as _ZI

import seo_sources as _S

_IL = _ZI("Asia/Jerusalem")
_log = _logging.getLogger("seo_agent")
RUN_HOUR = 5                 # יום ראשון מ-05:00 שעון ישראל (לפני הדוח)
GSC_LAG_DAYS = 3             # נתוני Search Console מגיעים באיחור של 2–3 ימים
MAX_TITLES = 3
CONTACT_PREFIXES = ("לחיצה מהאתר — ", "פנייה מהאתר — ", "ליד מהאתר")   # כמו _CRM_SITE_CONTACT ב-effie_v2
NOT_CONNECTED, CONNECTED, ERROR = "לא מחובר", "מחובר", "שגיאה"
TITLE_COOLDOWN_WEEKS = 8      # כותרת שאושרה/נדחתה — לא מוצעת שוב לאותו נתיב 8 שבועות
STALE_MIN = 60               # שורת week שתקועה ב-running יותר מזה — התהליך מת; לוקחים מחדש


class SourceError(Exception):
    """כשל במקור נתונים (HTTP 403 / שם חריגה) — מוצג בסיכום כ'שגיאה (...)', בלי מפתחות."""


class SeoStore:
    """טבלת seo_items ב-Supabase (שרת בלבד). אין Supabase / כשל → add=None, list=[], set=False — לעולם לא זורק."""

    def __init__(self, sb):
        self.sb = sb

    def _on(self):
        try:
            return bool(self.sb and self.sb.enabled())
        except Exception:
            return False

    def _url(self):
        return self.sb.SUPABASE_URL + "/rest/v1/seo_items"

    def add(self, kind, data, key=None, status="pending"):
        if not self._on():
            return None
        try:
            import requests
            r = requests.post(self._url(), headers={**self.sb._headers(), "Content-Type": "application/json",
                                                    "Prefer": "return=representation"},
                              json={"office_id": self.sb.SB_OFFICE_ID, "kind": kind, "key": key, "status": status,
                                    "data": data or {}}, timeout=15)
            if r.status_code >= 300:
                _log.warning("seo_items add: HTTP %s", r.status_code)
                return None
            j = r.json()
            return (j[0] if isinstance(j, list) and j else j) or None
        except Exception as e:
            _log.warning("seo_items add failed: %s", type(e).__name__)
            return None

    def list(self, kind, status=None, limit=100, key=None):
        if not self._on():
            return []
        try:
            import requests
            p = {"office_id": "eq." + self.sb.SB_OFFICE_ID, "kind": "eq." + kind,
                 "select": "id,kind,status,key,data,created_at,updated_at",
                 "order": "created_at.desc", "limit": str(int(limit))}
            if status:
                p["status"] = "eq." + status
            if key is not None:
                p["key"] = "eq." + key
            r = requests.get(self._url(), headers=self.sb._headers(), params=p, timeout=15)
            r.raise_for_status()
            return r.json() or []
        except Exception as e:
            _log.warning("seo_items list failed: %s", type(e).__name__)
            return []

    def set(self, id, status=None, data=None, if_status=None, if_before=None):
        """if_status = עדכון רק כשהסטטוס הנוכחי הוא זה (PATCH מותנה, אטומי) → True רק אם שורה עודכנה.
        if_before (ISO) = וגם updated_at לפני הזמן הזה (תפיסת 'publishing' תקוע)."""
        if not self._on() or not id:
            return False
        try:
            import requests
            body = {"updated_at": _dt.datetime.now(_dt.timezone.utc).isoformat()}
            if status is not None:
                body["status"] = status
            if data is not None:
                body["data"] = data
            params = {"id": "eq." + str(id), "office_id": "eq." + self.sb.SB_OFFICE_ID}
            if if_status is not None:
                params["status"] = "eq." + if_status
            if if_before is not None:
                params["updated_at"] = "lt." + if_before
            r = requests.patch(self._url(), headers={**self.sb._headers(), "Content-Type": "application/json",
                                                     "Prefer": "return=representation" if if_status is not None else "return=minimal"},
                               params=params, json=body, timeout=15)
            if if_status is not None:
                return r.status_code < 300 and bool(r.json())
            return r.status_code < 300
        except Exception as e:
            _log.warning("seo_items set failed: %s", type(e).__name__)
            return False

    def week_done(self, week_key):
        return any(r.get("status") != "rejected" for r in self.list("week", key=week_key, limit=10))


# ── זמן ──────────────────────────────────────────────────────────────────────
def _il(now):
    if isinstance(now, _dt.datetime):
        return now.astimezone(_IL) if now.tzinfo else now.replace(tzinfo=_IL)
    return _dt.datetime.fromtimestamp(float(now), _IL)


def week_key(now):
    y, w, _ = _il(now).date().isocalendar()
    return "week:%d-W%02d" % (y, w)


def due(now):
    t = _il(now)
    return t.weekday() == 6 and t.hour >= RUN_HOUR


def _settings(G):
    try:
        s = (G["_load_config"]() or {}).get("v2_seo") or {}
    except Exception:
        s = {}
    try:
        per = max(0, min(2, int(s.get("per_week", 2))))
    except Exception:
        per = 2
    return {"enabled": s.get("enabled", True) is not False, "per_week": per}


# ── מקורות ברירת מחדל (env) ──────────────────────────────────────────────────
def _bing_site():
    s = (_os.environ.get("BING_SITE") or "").strip()
    if s:
        return s
    g = (_os.environ.get("GSC_SITE") or "").strip()
    if g.startswith("sc-domain:"):
        return "https://" + g[len("sc-domain:"):] + "/"
    return g or "https://refamily.co.il/"


GSC_SITE_DEFAULT = "sc-domain:refamily.co.il"


def _gsc_site():
    return (_os.environ.get("GSC_SITE") or "").strip() or GSC_SITE_DEFAULT


def _google_client():
    return (_os.environ.get("GOOGLE_CLIENT_ID") or "").strip(), (_os.environ.get("GOOGLE_CLIENT_SECRET") or "").strip()


RECONNECT = "שגיאה — חבר מחדש"           # refresh token בוטל/פג (invalid_grant)
BROKEN = "מחובר אבל לא ניתן להשתמש — חבר מחדש"


def _gsc_fernet(secret=None):
    """מפתח Fernet נגזר מ-GOOGLE_CLIENT_SECRET (sha256 → 32 בתים). בלי סוד → None."""
    secret = secret if secret is not None else _google_client()[1]
    if not secret:
        return None
    import base64 as _b64m, hashlib as _hl
    from cryptography.fernet import Fernet
    return Fernet(_b64m.urlsafe_b64encode(_hl.sha256(b"effie-seo-gsc-v1:" + secret.encode()).digest()))


def gsc_encrypt(token):
    f = _gsc_fernet()
    return f.encrypt(token.encode()).decode() if f else None


def gsc_decrypt(enc):
    """מפוענח או None (סוד חסר/הוחלף, טקסט פגום)."""
    try:
        f = _gsc_fernet()
        return f.decrypt(str(enc).encode()).decode() if f else None
    except Exception:
        return None


def _gsc_oauth_rec(G):
    """v2_seo_gsc בקונפיג ({refresh_enc, by, at}) או {} — הטוקן מוצפן; לעולם לא יוצא לדפדפן/ללוג."""
    try:
        r = (G["_load_config"]() or {}).get("v2_seo_gsc") or {}
    except Exception:
        r = {}
    return r if isinstance(r, dict) and r.get("refresh_enc") else {}


def gsc_auth(G, now):
    """(mode, get_token→(טוקן, שגיאה)): 'oauth' (חשבון Google של בעל המשרד) גובר על 'service' (GSC_SA_JSON);
    חיבור שמור שאי אפשר להשתמש בו (סוד חסר/הוחלף) → service אם יש, אחרת 'broken'; אחרת ('none', None)."""
    cid, csec = _google_client()
    rec = _gsc_oauth_rec(G)
    rt = gsc_decrypt(rec["refresh_enc"]) if rec and cid and csec else None
    if rt:
        return "oauth", lambda: _S.gsc_token_from_refresh_e(cid, csec, rt)
    sa = (_os.environ.get("GSC_SA_JSON") or "").strip()
    if sa:
        return "service", lambda: _S.gsc_token_e(sa, _il(now).timestamp())
    return ("broken" if rec else "none"), None


def gsc_token_error(err):
    """טקסט סטטוס למסך/למייל מתוך שגיאת טוקן."""
    return RECONNECT if err == "invalid_grant" else "%s (%s)" % (ERROR, (err or "token")[:40])


def default_srcs(G, now):
    """gsc/bing = None כשאין חיבור ('לא מחובר'). לעולם לא רושמים מפתחות/טוקנים ללוג."""
    sb = G.get("_sbdb")
    site = _gsc_site()
    key = (_os.environ.get("BING_WMT_KEY") or "").strip()
    out = {"claude": G.get("_claude_post"), "gsc": None, "bing": None}
    mode, get_tok = gsc_auth(G, now)
    if get_tok:
        tok = {}

        def gsc(start, end, dims):
            if "v" not in tok:
                tok["v"], tok["e"] = get_tok()
            if not tok["v"]:
                raise SourceError(RECONNECT if tok["e"] == "invalid_grant" else (tok["e"] or "token"))
            rows, err = _S.gsc_rows_e(site, start, end, dims, tok["v"])
            if rows is None:
                raise SourceError(err or "error")
            return rows
        out["gsc"] = gsc
    if key:
        def bing():
            rows, err = _S.bing_query_stats_e(_bing_site(), key)
            if rows is None:
                raise SourceError(err or "error")
            return rows
        out["bing"] = bing

    def articles():
        try:
            from site_api import SettingsStore
            return [r for r in SettingsStore(sb).all() if r.get("kind") == "article"]
        except Exception:
            return []

    def contacts(t0):
        if not (sb and sb.enabled()):
            return []
        return sb.fetch_activity_actions(t0, CONTACT_PREFIXES) or []
    out["articles"], out["contacts"] = articles, contacts
    return out


# ── נתוני אפי ────────────────────────────────────────────────────────────────
def _deals(G):
    fn = G.get("_deal_history_linked")
    if fn:
        return fn() or []
    return _dh._rows(G.get("_sbdb")) or []


def make_nb_of(G):
    """עסקה → שכונה, באותו מנגנון של חיפוש העסקאות לפי שכונה (deals_history.area_filter): רחוב+עיר → שכונה
    מנכסי המשרד/נכס נולד (2+ עדויות) והמיפוי המאושר של OSM. כשל → None (חבילות ברמת עיר בלבד)."""
    try:
        idx = G["_nb_alias_idx"]()
        si = _dh.nb_street_index(G["_street_nb_rows"](), idx, osm=_dh.load_osm_streets())
    except Exception as e:
        _log.warning("seo nb_of unavailable: %s", type(e).__name__)
        return None
    sc, s1 = si.get("sc") or {}, si.get("s") or {}

    def nb_of(r):
        if r.get("nb"):
            return r["nb"]
        sk = _dh._sk(r.get("street"))
        city = _dh._city_canon(r.get("city"), idx) if r.get("city") else _dh._city_from_text(r.get("street"), idx)
        return (sc.get((sk, city)) if city else s1.get(sk)) or ""
    return nb_of


def build_packs(deals, listings, now, nb_of=None):
    """{(עיר, שכונה|None): pack} — אזורי, 5 הקריות, וכל שכונה שיש לה 5+ עסקאות (לפי nb_of)."""
    packs = {(REGION, None): data_pack(deals, listings, REGION, None, now, nb_of=nb_of)}
    for c in _KRAYOT:
        packs[(c, None)] = data_pack(deals, listings, c, None, now, nb_of=nb_of)
    if nb_of:
        cnt = {}
        for r in _dh.by_kind(_dh.active_rows(deals or []), "sale"):
            c, nb = _canon_city(r.get("city"), r.get("street")), nb_of(r)
            if nb and c in _KRAYOT:
                cnt[(c, nb)] = cnt.get((c, nb), 0) + 1
        for (c, nb), k in cnt.items():
            if k >= MIN_NB_DEALS:
                packs[(c, nb)] = data_pack(deals, listings, c, nb, now, nb_of=nb_of)
    return {k: v for k, v in packs.items() if v}


# ── הצעות כותרת ──────────────────────────────────────────────────────────────
TITLE_SYSTEM = """אתה מנסח כותרת (title) ותיאור (meta description) לעמוד קיים באתר של משרד תיווך בקריות.
העמוד מופיע הרבה בתוצאות החיפוש של גוגל אבל כמעט לא לוחצים עליו. המטרה: כותרת ותיאור שעונים בדיוק על מה שחיפשו.
כללים: עברית תקנית; כותרת עד 60 תווים, תיאור עד 155 תווים; לשלב את מילות החיפוש העיקריות; בלי מספרים (מותרת שנה);
בלי שם של משרד, מותג או אדם; בלי טלפונים, מיילים וקישורים; בלי הבטחות שלא ניתן לאמת.
הפלט: אובייקט JSON אחד בלבד: {"title": "...", "desc": "..."}"""


def page_path(url):
    """כתובת GSC → נתיב לא מקודד; עמוד עם query string → None (עקיפה חלה על כל וריאנט של הנתיב)."""
    try:
        u = _urlsplit(str(url or ""))
    except Exception:
        return None
    if u.query or u.fragment:
        return None
    p = unquote(u.path or "/") or "/"
    return p if p.startswith("/") else None


def _title_ok(t, d):
    every = t + "\n" + d
    if not (8 <= len(t) <= 70 and 20 <= len(d) <= 170):
        return False
    if not no_pii(every) or re.search(r"https?://|www\.|@", every):
        return False
    return all(1990 <= int(x) <= 2100 for x in re.findall(r"\d+", every))


def propose_title(page, queries, imp, ctr, claude_post):
    user = ("העמוד: %s\nהופעות ב-28 הימים האחרונים: %d · שיעור הקלקה: %.1f%%\nהחיפושים שמביאים אליו: %s\n\nהחזר JSON בלבד."
            % (page, imp, ctr * 100, " · ".join(queries) or "—"))
    body = {"model": MODEL, "max_tokens": 600, "system": TITLE_SYSTEM, "messages": [{"role": "user", "content": user}]}
    try:
        r = claude_post(body, timeout=60)
    except Exception:
        return None, "claude_error"
    if getattr(r, "status_code", 0) != 200:
        return None, "claude_http_%s" % getattr(r, "status_code", "?")
    try:
        d = _parse_json(_claude_text(r.json())) or {}
    except Exception:
        d = {}
    t, ds = str(d.get("title") or "").strip(), str(d.get("desc") or "").strip()
    if not _title_ok(t, ds):
        return None, "bad_title"
    return {"title": t, "desc": ds}, ""


# ── סיכומים ─────────────────────────────────────────────────────────────────
def _agg_bing(rows):
    """Bing מחזיר שורה לכל שאילתה לכל יום → [שאילתה, קליקים, הופעות, מיקום ממוצע משוקלל הופעות]."""
    acc = {}
    for x in rows or []:
        q = str(x.get("query") or "").strip()
        if not q:
            continue
        a = acc.setdefault(q, [0, 0, 0.0])
        imp = int(x.get("impressions") or 0)
        a[0] += int(x.get("clicks") or 0)
        a[1] += imp
        a[2] += float(x.get("position") or 0) * imp
    out = [[q, c, i, round(p / i, 2) if i else 0.0] for q, (c, i, p) in acc.items()]
    out.sort(key=lambda r: (-r[1], -r[2], r[0]))
    return out


def _top_queries(rows, k=10):
    acc = {}
    for r in rows or []:
        q, _ = _kv(r)
        if not q:
            continue
        a = acc.setdefault(q, [0, 0, 0.0])
        imp = int(r.get("impressions") or 0)
        a[0] += int(r.get("clicks") or 0)
        a[1] += imp
        a[2] += float(r.get("position") or 0) * imp
    out = [[q, c, i, round(p / i, 1) if i else 0.0] for q, (c, i, p) in acc.items()]
    out.sort(key=lambda r: (-r[1], -r[2], r[0]))
    return out[:k]


def _ai_summary(store, today):
    rows = sorted(store.list("ai", limit=50), key=lambda r: str(r.get("created_at") or ""))
    daily, queries = {}, None
    for r in rows:
        d = r.get("data") or {}
        if d.get("kind") == "daily":
            for x in d.get("rows") or []:
                daily[str(x.get("date"))] = int(x.get("citations") or 0)
        elif d.get("kind") == "queries":
            queries = d.get("rows") or []
    if not daily and not queries:
        return None
    def win(a, b):
        return sum(v for k, v in daily.items() if (today - _dt.timedelta(days=b)).isoformat() <= k <= (today - _dt.timedelta(days=a)).isoformat())
    qs = sorted(queries or [], key=lambda x: -int(x.get("citations") or 0))[:5]
    return {"citations": win(1, 7), "prev_citations": win(8, 14),
            "queries": [[x.get("query"), int(x.get("citations") or 0)] for x in qs]}


ARTICLES_PREFIX = "/מדריכים/"


def _article_pages(rows):
    """קליקים/הופעות (28 יום) לכל מאמר באתר — {slug: [קליקים, הופעות]} מתוך שורות GSC של query+page."""
    out = {}
    for r in rows or []:
        _q, pg = _kv(r)
        p = page_path(pg)
        if not p or not p.startswith(ARTICLES_PREFIX):
            continue
        sl = p[len(ARTICLES_PREFIX):].strip("/")
        if not sl:
            continue
        a = out.setdefault(sl, [0, 0])
        a[0] += int(r.get("clicks") or 0)
        a[1] += int(r.get("impressions") or 0)
    return out


def _google_contacts(rows, now_ep):
    out = {"now": 0, "prev": 0}
    for a in rows or []:
        parts = [p.strip() for p in str(a.get("detail") or "").split(" · ")]
        if not any("גוגל" in p for p in parts[2:] or parts[-1:]):
            continue
        age = now_ep - float(a.get("ts") or 0)
        if 0 <= age < 7 * 86400:
            out["now"] += 1
        elif 7 * 86400 <= age < 14 * 86400:
            out["prev"] += 1
    return out


def _pct(a, b):
    if not b:
        return ""
    d = round((a - b) / b * 100)
    return ("+%d%%" % d) if d > 0 else ("%d%%" % d)


def _fmt_n(v):
    try:
        return "{:,}".format(int(v))
    except Exception:
        return str(v)


def render_email(w, link, office=""):
    """המייל השבועי: (נושא, html, טקסט). פלטת אפי, RTL, טבלאות עם עיצוב מוטמע (Gmail)."""
    e = lambda s: _html.escape(str(s if s is not None else ""))
    rng = w.get("range") or ["", ""]
    dm = lambda iso: ("%s/%s" % (iso[8:10], iso[5:7])) if iso and len(iso) >= 10 else ""
    a, b = dm(rng[0]), dm(rng[1])
    if a and b and a[3:] == b[3:]:
        a = a[:2]
    subject = "קידום האתר · סיכום %s–%s" % (a, b)
    src = w.get("sources") or {}
    g, ai, ct = w.get("gsc"), w.get("ai"), w.get("contacts_google")
    pend = w.get("pending") or {}
    lines, rows = [subject, ""], []

    def row(label, val, note=""):
        lines.append("%s: %s%s" % (label, val, (" (" + note + ")") if note else ""))
        rows.append("<tr><td style='padding:8px 12px;color:#5B6472;font-size:14px'>%s</td>"
                    "<td style='padding:8px 12px;font-weight:800;font-size:15px;color:#1E3A5F'>%s"
                    "<span style='font-weight:600;color:#7A5E1C;font-size:12.5px'>%s</span></td></tr>"
                    % (e(label), e(val), (" · " + e(note)) if note else ""))

    src_line = "Search Console: %s · Bing: %s" % (src.get("gsc") or NOT_CONNECTED, src.get("bing") or NOT_CONNECTED)
    lines += src_line.split(" · ")
    if g:
        gr = g.get("range") or ["", ""]
        gl = " (%s–%s)" % (dm(gr[0]), dm(gr[1])) if gr[0] else ""
        row("קליקים מגוגל" + gl, _fmt_n(g.get("clicks")), ("מול %s בשבוע הקודם %s" % (_fmt_n(g.get("prev_clicks")), _pct(g.get("clicks"), g.get("prev_clicks")))).strip())
        row("הופעות בגוגל" + gl, _fmt_n(g.get("impressions")), ("מול %s %s" % (_fmt_n(g.get("prev_impressions")), _pct(g.get("impressions"), g.get("prev_impressions")))).strip())
    if ai:
        row("ציטוטים בצ'אטים של AI (Bing)", _fmt_n(ai.get("citations")), "מול %s בשבוע הקודם" % _fmt_n(ai.get("prev_citations")))
    if ct is not None:
        row("פניות מהאתר שהגיעו מגוגל", _fmt_n(ct.get("now")), "מול %s בשבוע הקודם" % _fmt_n(ct.get("prev")))
    row("ממתין לאישור", "%d מאמרים · %d הצעות כותרת" % (pend.get("drafts") or 0, pend.get("titles") or 0))

    def lst(title, items):
        if not items:
            return ""
        lines.append("")
        lines.append(title + ":")
        lines.extend("- " + x for x in items)
        return ("<div style='margin-top:14px;font-weight:800;font-size:14.5px;color:#1E3A5F'>%s</div><ul style='margin:6px 0 0;padding:0 18px 0 0;color:#1E3A5F;font-size:14px;line-height:1.7'>%s</ul>"
                % (e(title), "".join("<li>%s</li>" % e(x) for x in items)))

    tq = ["%s — %s קליקים, %s הופעות, מקום %s" % (q, _fmt_n(c), _fmt_n(i), p) for q, c, i, p in (w.get("top_queries") or [])[:8]]
    mv = ["%s — %s%s מקומות" % (m["query"], "עלה " if m["delta"] > 0 else "ירד ", abs(m["delta"])) for m in (w.get("movers") or [])[:5]]
    aq = ["%s — %s ציטוטים" % (q, c) for q, c in ((ai or {}).get("queries") or [])]
    new_d = ["%s (%s)" % (d.get("title"), "למוכרים" if d.get("audience") == "sellers" else "לקונים") for d in w.get("drafts") or []]
    new_t = ["%s → %s" % (t.get("page"), t.get("title")) for t in w.get("titles") or []]
    pub = [p.get("title") or p.get("slug") for p in w.get("published") or []]
    errs = ["%s — %s" % (x.get("title") or x.get("key"), x.get("reason")) for x in w.get("draft_errors") or []]
    blocks = (lst("החיפושים המובילים בגוגל (28 יום)", tq) + lst("מה עלה ומה ירד", mv) + lst("שאלות שצוטטנו בהן ב-AI", aq)
              + lst("פורסם השבוע", pub) + lst("טיוטות חדשות לאישור", new_d) + lst("הצעות כותרת חדשות", new_t)
              + lst("טיוטות שלא נכנסו לתור", errs))
    lines += ["", "למסך קידום האתר: " + link]
    head = e(office) + " · " if office else ""
    html = ("<div dir=\"rtl\" style=\"background:#F2EFE7;padding:20px;font-family:Heebo,Arial,sans-serif\">"
            "<table role='presentation' width='100%' style='max-width:640px;margin:0 auto;border-collapse:collapse'>"
            "<tr><td style='background:linear-gradient(135deg,#0E1D33,#2C4C77);background-color:#1E3A5F;border-radius:20px 20px 0 0;padding:18px 20px;color:#fff'>"
            "<div style='font-size:12.5px;color:#E4C56B;font-weight:700'>" + head + "קידום האתר</div>"
            "<div style='font-size:20px;font-weight:800;margin-top:4px'>" + e(subject) + "</div></td></tr>"
            "<tr><td style='background:#fff;border-radius:0 0 20px 20px;padding:16px 18px;box-shadow:0 6px 20px rgba(30,58,95,.06)'>"
            "<div style='font-size:12.5px;color:#5B6472;margin-bottom:6px'>" + e(src_line) + "</div>"
            "<table role='presentation' width='100%' style='border-collapse:collapse'>" + "".join(rows) + "</table>"
            + blocks +
            "<div style='margin-top:18px;text-align:center'><a href='" + e(link) + "' style='display:inline-block;background:#2E6BD6;color:#fff;"
            "text-decoration:none;font-weight:800;padding:12px 22px;border-radius:14px'>למסך קידום האתר</a></div>"
            "</td></tr></table></div>")
    return subject, html, "\n".join(lines)


# ── הריצה ───────────────────────────────────────────────────────────────────
def _lg(G):
    return G.get("log") or _log


def _reap_stale(store, wk, t):
    """שורת week ב-running מלפני יותר מ-STALE_MIN דקות = תהליך שמת באמצע → rejected ('stale'), כדי שהשבוע לא יאבד."""
    for r in store.list("week", key=wk, limit=10):
        d = r.get("data") or {}
        if r.get("status") != "pending" or d.get("state") != "running":
            continue
        try:
            st = _dt.datetime.fromisoformat(str(d.get("started") or r.get("created_at") or "").replace("Z", "+00:00"))
            st = st if st.tzinfo else st.replace(tzinfo=_IL)
        except Exception:
            continue
        if (t - st).total_seconds() > STALE_MIN * 60:
            store.set(r.get("id"), status="rejected", data=dict(d, stale=True, reaped=t.isoformat()))


def _send_mail(G, subject, html, text, to):
    """שליחה דרך _report_send_email_raw ורישום משלנו ביומן ('קידום האתר — מייל נשלח'), כי העטיפה
    _report_send_email רושמת כל נושא בלי 'שבועי' כ'דוח יומי — נשלח' (ועם 'שבועי' — כסיכום היעדים השבועי)."""
    raw = G.get("_report_send_email_raw")
    if not raw:
        return G["_report_send_email"](subject, html, text, to=to)
    res = raw(subject, html, text, to=to)
    try:
        G["_log_activity"]("מייל", "system", "", "קידום האתר — מייל " + ("נשלח" if res and res[0] else "נכשל"),
                           str(subject)[:200])
    except Exception:
        pass
    return res


def weekly_run(G, now, store, srcs, force=False):
    """פעם בשבוע ISO, ביום ראשון מ-05:00. מחזיר {"ran", "reason"?, "week", ...}. כשל במקור אחד לא מפיל את השאר.
    force=True (הרצה ידנית מה-CRM) מדלג רק על בדיקת 'יום ראשון מ-05:00'; אותה נעילת שבוע — לא רצים פעמיים באותו שבוע."""
    t = _il(now)
    wk = week_key(t)
    if not force and not due(t):
        return {"ran": False, "reason": "not_due", "week": wk}
    cfg = _settings(G)
    if not cfg["enabled"]:
        return {"ran": False, "reason": "disabled", "week": wk}
    _reap_stale(store, wk, t)
    if store.week_done(wk):
        return {"ran": False, "reason": "done", "week": wk}
    mine = store.add("week", {"state": "running", "started": t.isoformat(), "manual": bool(force)}, key=wk)
    if not mine:   # אין אחסון → לא רצים (אחרת המייל היה יוצא כל 10 דקות)
        return {"ran": False, "reason": "store", "week": wk}
    live = sorted((r for r in store.list("week", key=wk, limit=10) if r.get("status") != "rejected"),
                  key=lambda r: (str(r.get("created_at") or ""), str(r.get("id"))))
    if live and str(live[0].get("id")) != str(mine.get("id")):   # שני תהליכים יחד — הראשון שנרשם ממשיך
        store.set(mine.get("id"), status="rejected", data={"dup": True})
        return {"ran": False, "reason": "race", "week": wk}

    lg, today = _lg(G), t.date()
    now_ep = t.timestamp()
    w = {"week": wk, "range": [(today - _dt.timedelta(days=7)).isoformat(), (today - _dt.timedelta(days=1)).isoformat()],
         "sources": {"gsc": NOT_CONNECTED, "bing": NOT_CONNECTED}, "gsc": None, "top_queries": [], "movers": [],
         "bing_top": [], "ai": None, "contacts_google": None, "drafts": [], "draft_errors": [], "titles": [],
         "title_errors": [], "published": [], "pending": {}, "errors": [], "manual": bool(force)}

    def step(name, fn):
        try:
            return fn()
        except Exception as e:
            w["errors"].append(name)
            lg.warning("seo weekly %s failed: %s", name, type(e).__name__)
            return None

    def src_step(name, fn):
        try:
            v = fn()
            w["sources"][name] = CONNECTED
            return v
        except SourceError as e:
            w["sources"][name] = str(e) if str(e) == RECONNECT else "%s (%s)" % (ERROR, str(e)[:40])
        except Exception as e:
            w["sources"][name] = ERROR
            lg.warning("seo weekly %s failed: %s", name, type(e).__name__)
        w["errors"].append(name)
        return None

    # 1) Search Console — 28 יום מול 28 הקודמים; קליקים/הופעות של השבוע מול הקודם
    end = today - _dt.timedelta(days=GSC_LAG_DAYS)
    s28, pe = end - _dt.timedelta(days=27), end - _dt.timedelta(days=28)
    ps = pe - _dt.timedelta(days=27)
    gsc_now, gsc_prev = [], []
    if srcs.get("gsc"):
        def _gsc():
            dates = srcs["gsc"]((end - _dt.timedelta(days=13)).isoformat(), end.isoformat(), ["date"]) or []
            cut = (end - _dt.timedelta(days=6)).isoformat()
            cur = [r for r in dates if (_kv(r)[0] or "") >= cut]
            prv = [r for r in dates if (_kv(r)[0] or "") < cut]
            sm = lambda rs, f: int(sum(float(r.get(f) or 0) for r in rs))
            w["gsc"] = {"clicks": sm(cur, "clicks"), "impressions": sm(cur, "impressions"),
                        "prev_clicks": sm(prv, "clicks"), "prev_impressions": sm(prv, "impressions"),
                        "range": [cut, end.isoformat()]}
            a = srcs["gsc"](s28.isoformat(), end.isoformat(), ["query", "page"]) or []
            b = srcs["gsc"](ps.isoformat(), pe.isoformat(), ["query", "page"]) or []
            return a, b
        res = src_step("gsc", _gsc)
        if res is None:
            w["gsc"] = None
        else:
            gsc_now, gsc_prev = res
    # Bing
    if srcs.get("bing"):
        b = src_step("bing", lambda: _agg_bing(srcs["bing"]()))
        w["bing_top"] = (b or [])[:10]
    # 2) הזדמנויות
    opps = step("opportunities", lambda: opportunities(gsc_now, gsc_prev)) or {"near": [], "low_ctr": [], "movers": []}
    w["top_queries"] = step("top_queries", lambda: _top_queries(gsc_now)) or []
    w["movers"] = step("movers", lambda: (opps.get("movers") or [])[:10]) or []
    w["near"] = step("near", lambda: (opps.get("near") or [])[:10]) or []
    w["article_pages"] = step("article_pages", lambda: _article_pages(gsc_now)) or {}
    claude = srcs.get("claude")

    # 3) הצעות כותרת — עד 3 עמודים עם CTR נמוך (בלי query string; לא שוב כשכבר ממתינה הצעה לאותו נתיב)
    def _titles():
        pending_t = {r.get("key") for r in store.list("title", status="pending", limit=200)}
        cut = t - _dt.timedelta(weeks=TITLE_COOLDOWN_WEEKS)   # אושרה/נדחתה לאחרונה — לא מציעים שוב
        for st_ in ("approved", "rejected"):
            for r in store.list("title", status=st_, limit=500):
                ts_ = _ts(r.get("updated_at") or r.get("created_at"))
                if ts_ is None or ts_ >= cut:
                    pending_t.add(r.get("key"))
        done_t = 0
        for it in opps.get("low_ctr") or []:
            if done_t >= MAX_TITLES or not claude:
                break
            path = page_path(it.get("page"))
            if not path or path in pending_t:
                continue
            qs = [q for q, pg in (_kv(r) for r in sorted(gsc_now, key=lambda r: -int(r.get("impressions") or 0))) if pg == it.get("page")][:5]
            prop, why = propose_title(path, qs, int(it.get("impressions") or 0), float(it.get("ctr") or 0), claude)
            done_t += 1
            if not prop:
                w["title_errors"].append({"page": path, "reason": why})
                continue
            data = {"page": path, "url": it.get("page"), "impressions": int(it.get("impressions") or 0),
                    "ctr": float(it.get("ctr") or 0), "queries": qs, "title": prop["title"], "desc": prop["desc"]}
            if store.add("title", data, key=path):
                pending_t.add(path)
                w["titles"].append({"page": path, "title": prop["title"]})
    step("titles", _titles)

    # 4) טיוטות מאמרים
    arts = step("articles", lambda: srcs["articles"]() if srcs.get("articles") else []) or []
    k = cfg["per_week"]
    if k:
        def _drafts():
            deals = _deals(G)
            listings = G["fetch_sheet_rows"]() or []
            nb_of = make_nb_of(G)
            packs = build_packs(deals, listings, t.replace(tzinfo=None), nb_of=nb_of)
            old = store.list("draft", limit=500)
            slugs = {str(r.get("key") or "") for r in arts}
            slugs |= {((r.get("data") or {}).get("topic") or {}).get("slug") for r in old if r.get("status") in ("pending", "publishing", "approved")}
            rejected = {((r.get("data") or {}).get("topic") or {}).get("key") for r in old if r.get("status") == "rejected"}
            pending_keys = {r.get("key") for r in old if r.get("status") in ("pending", "publishing")}
            titles = [str((r.get("data") or {}).get("title") or "") for r in arts]
            titles += [str(((r.get("data") or {}).get("article") or {}).get("title") or "") for r in old if r.get("status") in ("pending", "publishing", "approved")]
            for tp in pick_topics(opps, slugs, rejected | pending_keys, packs, k=k):
                pack = tp.get("pack")
                topic = {x: v for x, v in tp.items() if x != "pack"}
                if not claude:
                    w["draft_errors"].append({"key": topic["key"], "title": topic["title"], "reason": "claude_missing"})
                    continue
                r = write_draft(topic, pack, claude, titles)
                if not r.get("ok"):
                    w["draft_errors"].append({"key": topic["key"], "title": topic["title"], "reason": r.get("reason")})
                    continue
                row = store.add("draft", {"topic": topic, "pack": pack, "article": r["article"]}, key=topic["key"])
                if row:
                    titles.append(r["article"]["title"])
                    w["drafts"].append({"id": row.get("id"), "title": r["article"]["title"], "audience": topic["audience"]})
                else:
                    w["draft_errors"].append({"key": topic["key"], "title": topic["title"], "reason": "store"})
        step("drafts", _drafts)

    # 5) סיכום: AI, פניות מגוגל, פורסם, ממתין
    w["ai"] = step("ai", lambda: _ai_summary(store, today))
    if srcs.get("contacts"):
        w["contacts_google"] = step("contacts", lambda: _google_contacts(srcs["contacts"](now_ep - 14 * 86400), now_ep))
    since = (today - _dt.timedelta(days=7)).isoformat()
    w["published"] = step("published", lambda: [
        {"slug": r.get("key"), "title": (r.get("data") or {}).get("title")} for r in arts
        if (r.get("data") or {}).get("status") == "published" and str((r.get("data") or {}).get("published_at") or "")[:10] >= since]) or []
    w["pending"] = step("pending", lambda: {"drafts": len(store.list("draft", status="pending", limit=200)),
                                            "titles": len(store.list("title", status="pending", limit=200))}) or {}

    # 6) מייל
    link = (_os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/") + "/v2/crm/seo"
    try:
        office = ((G["_load_config"]() or {}).get("v2_office") or {}).get("name") or ""
    except Exception:
        office = ""
    mail = None
    try:
        subject, html, text = render_email(w, link, office)
        to = ",".join(G["_report_recipients"]() or [])
        res = _send_mail(G, subject, html, text, to or None)
        mail = {"ok": bool(res and res[0]), "msg": str((res or ["", ""])[1])[:200]}
    except Exception as e:
        mail = {"ok": False, "msg": type(e).__name__}
        lg.warning("seo weekly mail failed: %s", type(e).__name__)
    w["mail"] = mail
    w["finished"] = _dt.datetime.now(_IL).isoformat()
    store.set(mine.get("id"), status="done", data=w)
    return {"ran": True, "week": wk, "drafts": len(w["drafts"]), "titles": len(w["titles"]), "mail": mail}


def register(app, G):
    """[SEO-AGENT] מסך 'קידום האתר' ב-CRM (תמיד) + הלולאה השבועית: thread יחיד לתהליך, מתחיל בבקשה הראשונה
    (תבנית goals.register_weekly), בדיקה כל 10 דקות. SEO_AGENT=0 → אין thread (המסך נשאר)."""
    register_crm(app, G)
    if (_os.environ.get("SEO_AGENT") or "1").strip() == "0":
        return
    thr = {"t": None, "pid": 0}
    lock = _threading.Lock()

    def tick():
        now = _time.time()
        if not due(now):
            return
        weekly_run(G, now, SeoStore(G.get("_sbdb")), default_srcs(G, now))

    def loop():
        _time.sleep(120)
        while True:
            try:
                tick()
            except Exception as e:
                _lg(G).error("seo weekly loop: %s", type(e).__name__)
            _time.sleep(600)

    @app.before_request
    def _seo_weekly_kick():
        t = thr["t"]
        if t is not None and t.is_alive() and thr["pid"] == _os.getpid():
            return
        with lock:
            t = thr["t"]
            if t is not None and t.is_alive() and thr["pid"] == _os.getpid():
                return
            thr["t"] = _threading.Thread(target=loop, daemon=True, name="seo-weekly")
            thr["t"].start()
            thr["pid"] = _os.getpid()


# ════════════════════════════════════════════════════════════════════════════
# [SEO-AGENT 11/12 · Task 10] מסך 'קידום האתר' ב-CRM — אישור/עריכה/דחייה של טיוטות והצעות כותרת, מצב, הגדרות,
# העלאת CSV של AI. ההרשאות דרך _crm_guard של effie_v2 (G["_crm_guard"]): צפייה = module 'seo', פעולות = need='edit'.
# ════════════════════════════════════════════════════════════════════════════
AUTHOR = "אייל שמול"            # החלטת אייל 11/12: הכותב קבוע ולא תלוי במאשר
_ART_TEXT = ("title", "description", "h1", "body_md")
_AI_CSV_MAX = 2_000_000


def _now_iso():
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def clean_article(base, edit=None):
    """הטיוטה + השדות שנערכו ב-CRM. faq = [[שאלה, תשובה]]. עריכה לא תקינה (חסרה כותרת/גוף/slug) → None."""
    art = json.loads(json.dumps(base or {}))
    if isinstance(edit, dict):
        for k in _ART_TEXT:
            if k in edit:
                art[k] = str(edit.get(k) or "").strip()[:40000]
        if str(edit.get("slug") or "").strip():
            art["slug"] = slug(str(edit.get("slug")))[:120]
        if "faq" in edit:
            fq = edit.get("faq")
            if not isinstance(fq, list):
                return None
            art["faq"] = [[str(x[0]).strip()[:300], str(x[1]).strip()[:3000]] for x in fq
                          if isinstance(x, (list, tuple)) and len(x) >= 2 and str(x[0]).strip() and str(x[1]).strip()]
    if not str(art.get("title") or "").strip() or not str(art.get("body_md") or "").strip() or not art.get("slug"):
        return None
    art["faq"] = [list(x) for x in (art.get("faq") or [])]
    return art


def article_text(art):
    a = art or {}
    return "\n".join([str(a.get(k) or "") for k in _ART_TEXT] + [str(q) + "\n" + str(x) for q, x in (a.get("faq") or [])])


def has_external_link(art):
    every = article_text(art)
    return bool(re.search(r"\]\(\s*(?!/(?!/))", str((art or {}).get("body_md") or "")) or re.search(r"https?://|www\.", every))


def article_record(art, by, prev=None, draft_id=None, status="published"):
    """הנתונים שהאתר קורא מ-website_settings kind=article (refamily-site Task 1). draft_id — הקישור חזרה לטיוטה
    (וה-pack שלה), לבדיקת המספרים בעריכה אחרי הפרסום ולזיהוי מי 'בעל' ה-slug."""
    now = _now_iso()
    did = draft_id if draft_id is not None else (prev or {}).get("draft_id")
    return {"slug": art["slug"], "title": art.get("title") or "", "description": art.get("description") or "",
            "h1": art.get("h1") or art.get("title") or "", "body_md": art.get("body_md") or "",
            "faq": [list(x) for x in (art.get("faq") or [])], "city": art.get("city") or "", "nb": art.get("nb") or "",
            "audience": art.get("audience") or "", "status": status,
            "published_at": (prev or {}).get("published_at") or now, "updated_at": now,
            "author": AUTHOR, "approved_by": str(by or "")[:80], "draft_id": str(did or "")}


PUBLISHING_STALE_MIN = 10      # 'publishing' שלא התקדם 10 דקות (התהליך מת באמצע) → נחשב שוב pending


def _ts(v):
    try:
        t = _dt.datetime.fromisoformat(str(v or "").replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)
    except Exception:
        return None


def stale_cutoff(now=None):
    now = now or _dt.datetime.now(_dt.timezone.utc)
    return (now - _dt.timedelta(minutes=PUBLISHING_STALE_MIN)).isoformat()


def is_open_draft(r, now=None):
    """טיוטה שממתינה לאישור: pending, או publishing תקוע (updated_at לפני יותר מ-10 דקות)."""
    st = (r or {}).get("status")
    if st == "pending":
        return True
    if st != "publishing":
        return False
    t = _ts((r or {}).get("updated_at") or (r or {}).get("created_at"))
    return bool(t and t.isoformat() < stale_cutoff(now))


_TITLE_PATH = re.compile(r"^(?:/|/[^/\\?#][^?#]*)$")


def title_path_ok(p):
    return bool(_TITLE_PATH.match(str(p or "")))


def _weeks_status(store):
    rows = sorted(store.list("week", status="done", limit=12), key=lambda r: (str(r.get("created_at") or ""), str(r.get("id"))))
    out = []
    for r in rows:
        d = r.get("data") or {}
        out.append({"week": str(d.get("week") or r.get("key") or "").replace("week:", ""),
                    "clicks": (d.get("gsc") or {}).get("clicks"), "impressions": (d.get("gsc") or {}).get("impressions"),
                    "ai": (d.get("ai") or {}).get("citations"), "contacts": (d.get("contacts_google") or {}).get("now")})
    return out, ((rows[-1].get("data") or {}) if rows else {})


# ── חיבור Search Console בחשבון Google של בעל המשרד (OAuth, קריאה בלבד) ─────────────────────
GSC_STATE_TTL = 600          # nonce של state — 10 דקות, חד-פעמי
_GSC_STATES = {}             # state → {"who", "role", "phone", "exp"}
_GSC_LOCK = _threading.Lock()


def gsc_redirect_uri():
    return (_os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/") + "/v2/crm/seo/gsc/callback"


def gsc_state_new(who, role="", phone="", now=None):
    import secrets as _secrets
    t = _time.time() if now is None else now
    st = _secrets.token_urlsafe(24)
    with _GSC_LOCK:
        for k in [k for k, v in _GSC_STATES.items() if v["exp"] < t]:
            _GSC_STATES.pop(k, None)
        _GSC_STATES[st] = {"who": who, "role": role, "phone": phone, "exp": t + GSC_STATE_TTL}
    return st


def gsc_state_take(st, now=None):
    """צורך את ה-state (חד-פעמי). לא קיים/פג → None."""
    t = _time.time() if now is None else now
    with _GSC_LOCK:
        rec = _GSC_STATES.pop(str(st or ""), None)
    if not rec or rec["exp"] < t:
        return None
    return rec


def gsc_public(G):
    """מצב החיבור לדפדפן — בלי סודות."""
    mode, _ = gsc_auth(G, _time.time())
    rec = _gsc_oauth_rec(G)
    if rec and mode != "oauth":
        mode = "broken"        # חיבור שמור שאי אפשר להשתמש בו (גם אם יש חשבון שירות כגיבוי)
    return {"connected": mode in ("oauth", "service"), "mode": mode, "stored": bool(rec),
            "by": str(rec.get("by") or ""), "at": str(rec.get("at") or "")}


def gsc_page(title, msg, ok=True):
    e = _html.escape
    return ("<!doctype html><html lang=\"he\" dir=\"rtl\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><meta name=\"robots\" content=\"noindex\">"
            "<title>" + e(title) + "</title>"
            "<link href=\"https://fonts.googleapis.com/css2?family=Heebo:wght@400;700;800&display=swap\" rel=\"stylesheet\">"
            "<style>body{margin:0;background:#F2EFE7;font-family:Heebo,sans-serif;color:#1E3A5F;display:flex;min-height:100vh;align-items:center;justify-content:center;padding:20px;box-sizing:border-box}"
            ".c{background:#fff;border-radius:22px;box-shadow:0 6px 20px rgba(30,58,95,.06);padding:28px 24px;max-width:460px;width:100%;text-align:center}"
            "h1{font-size:22px;font-weight:800;margin:0 0 10px;color:" + ("#1E3A5F" if ok else "#C24040") + "}p{color:#5B6472;line-height:1.6;margin:0 0 18px}"
            "a{display:inline-flex;align-items:center;justify-content:center;min-height:44px;padding:0 22px;border-radius:12px;background:#2E6BD6;color:#fff;font-weight:700;text-decoration:none}</style>"
            "</head><body><div class=\"c\"><h1>" + e(title) + "</h1><p>" + e(msg) + "</p>"
            "<a href=\"/v2/crm/seo\">חזרה לקידום האתר</a></div></body></html>")


def register_crm(app, G):
    from flask import request, jsonify, Response
    import site_api as _sa

    def guard(edit=False):
        g = G.get("_crm_guard")
        if not g:
            return None, (jsonify({"ok": False, "reason": "unavailable"}), 503)
        ctx = g(module="seo", need="edit" if edit else None)
        if not ctx:
            return None, G["_crm_deny"]()
        return ctx, None

    def who(ctx):
        return str(ctx.get("name") or ctx.get("email") or "")[:80]

    def log(ctx, action, detail=""):
        try:
            G["_log_activity"](who(ctx) or "CRM", ctx.get("role") or "admin", ctx.get("phone") or "", action, detail)
        except Exception:
            pass

    def store():
        return SeoStore(G.get("_sbdb"))

    def settings_store():
        return _sa.SettingsStore(G.get("_sbdb"))

    def find(st, id, kinds, pending=True):
        for k in kinds:
            for r in st.list(k, limit=500):
                if str(r.get("id")) == str(id or "") and (not pending or is_open_draft(r)):
                    return r
        return None

    def bad(reason, code=400, msg=""):
        return jsonify({"ok": False, "reason": reason, "msg": msg}), code

    @app.route("/v2/crm/seo", methods=["GET"])
    def v2_crm_seo_page():
        """[SEO-AGENT] המסך; ההרשאה נבדקת ב-API. גובר על /v2/crm/<module> הכללי (ראוט סטטי)."""
        try:
            import effie_v2 as _ev
            html = _ev._crm_with_nav(SEO_CRM_HTML)
        except Exception:
            html = SEO_CRM_HTML
        return Response(html, mimetype="text/html")

    @app.route("/v2/api/crm/seo/state", methods=["GET"])
    def v2_api_crm_seo_state():
        ctx, deny = guard()
        if deny:
            return deny
        st, ss = store(), settings_store()
        drafts = []
        for r in [x for x in st.list("draft", limit=200) if is_open_draft(x)][:50]:
            d = r.get("data") or {}
            tp = d.get("topic") or {}
            drafts.append({"id": r.get("id"), "created_at": r.get("created_at"), "article": d.get("article") or {},
                           "topic": {k: tp.get(k) for k in ("key", "title", "audience", "city", "nb")}})
        titles = [{"id": r.get("id"), "created_at": r.get("created_at"),
                   **{k: (r.get("data") or {}).get(k) for k in ("page", "url", "impressions", "ctr", "queries", "title", "desc")}}
                  for r in st.list("title", status="pending", limit=50)]
        weeks, latest = _weeks_status(st)
        pages = latest.get("article_pages") or {}
        pub = []
        for r in ss.all():
            if r.get("kind") != "article":
                continue
            d = r.get("data") or {}
            pg = pages.get(r.get("key")) or [None, None]
            pub.append({"slug": r.get("key"), "title": d.get("title") or r.get("key"), "status": d.get("status") or "",
                        "published_at": d.get("published_at") or "", "approved_by": d.get("approved_by") or "",
                        "clicks": pg[0], "impressions": pg[1]})
        pub.sort(key=lambda x: str(x["published_at"]), reverse=True)
        tov = next(((x.get("data") or {}) for x in ss.all() if x.get("kind") == "seo" and x.get("key") == "titles"), {})
        overrides = sorted(({"page": k, "title": (v or {}).get("title") or "", "desc": (v or {}).get("desc") or ""}
                            for k, v in (tov.items() if isinstance(tov, dict) else []) if isinstance(v, dict)),
                           key=lambda x: x["page"])
        try:
            ai = _ai_summary(st, _dt.datetime.now(_IL).date()) or {}
        except Exception:
            ai = {}
        src = latest.get("sources") or {}
        return jsonify({"ok": True,
                        "me": {"name": who(ctx), "edit": bool(ctx.get("edit")) and not ctx.get("agent_key")},
                        "pending": {"drafts": drafts, "titles": titles},
                        "published": pub, "title_overrides": overrides, "site_ok": bool(ss.available),
                        "site_base": (_os.environ.get("SITE_BASE_URL") or "https://refamily.co.il").rstrip("/"),
                        "status": {"weeks": weeks, "top_queries": latest.get("top_queries") or [],
                                   "ai_queries": ai.get("queries") or (latest.get("ai") or {}).get("queries") or [],
                                   "ai_citations": ai.get("citations"),
                                   "sources": {"gsc": src.get("gsc") or NOT_CONNECTED, "bing": src.get("bing") or NOT_CONNECTED},
                                   "last_run": latest.get("finished") or ""},
                        "settings": _settings(G), "gsc": gsc_public(G), "run": run_info(st),
                        "bing": {"configured": bool((_os.environ.get("BING_WMT_KEY") or "").strip()), "site": _bing_site()}})

    def check_text(art, pack, force):
        """(תשובת שגיאה או None, רשימת המספרים שאושרו בכפייה). טלפון/מייל וקישור חיצוני — לעולם לא, גם עם force."""
        if not no_pii(article_text(art)):
            return bad("pii", 400, "בטקסט יש מספר טלפון או כתובת מייל — יש להסיר לפני פרסום"), []
        if has_external_link(art):
            return bad("external_link", 400, "מותר לקשר רק לעמודים באתר שלנו"), []
        _ok, warn = numbers_ok(article_text(art), pack or {})
        if warn and not force:
            return jsonify({"ok": False, "warn": warn}), []
        return None, warn or []

    run_lock = _threading.Lock()
    run_hold = {"on": False, "last": ""}

    def _is_stale(r, t):
        d = r.get("data") or {}
        if r.get("status") != "pending" or d.get("state") != "running":
            return False
        try:
            st_ = _dt.datetime.fromisoformat(str(d.get("started") or r.get("created_at") or "").replace("Z", "+00:00"))
            st_ = st_ if st_.tzinfo else st_.replace(tzinfo=_IL)
        except Exception:
            return False
        return (t - st_).total_seconds() > STALE_MIN * 60

    def _il_str(x):
        try:
            return _dt.datetime.fromisoformat(str(x).replace("Z", "+00:00")).astimezone(_IL).strftime("%d/%m %H:%M")
        except Exception:
            return ""

    def run_info(st):
        """מצב הריצה של השבוע הנוכחי (בלי סודות): none / running / done. שורה תקועה (STALE_MIN) = none."""
        t = _dt.datetime.now(_IL)
        wk = week_key(t)
        rows = [r for r in st.list("week", key=wk, limit=10) if r.get("status") != "rejected" and not _is_stale(r, t)]
        out = {"week_key": wk, "state": "none", "at": "", "manual": False, "last_reason": run_hold["last"]}
        if not rows:
            return out
        r = sorted(rows, key=lambda x: (str(x.get("created_at") or ""), str(x.get("id"))))[0]
        d = r.get("data") or {}
        done = r.get("status") == "done"
        out.update(state="done" if done else "running",
                   at=_il_str((d.get("finished") if done else d.get("started")) or r.get("created_at") or ""),
                   manual=bool(d.get("manual")))
        return out

    def run_job():
        try:
            now = _dt.datetime.now(_IL)
            res = weekly_run(G, now, store(), default_srcs(G, now.timestamp()), force=True) or {}
            run_hold["last"] = "" if res.get("ran") else str(res.get("reason") or "unknown")
            if not res.get("ran"):
                _lg(G).warning("seo manual run did not run: %s", run_hold["last"])
        except Exception as e:
            run_hold["last"] = "error"
            _lg(G).error("seo manual run: %s", type(e).__name__)
        finally:
            run_hold["on"] = False

    @app.route("/v2/api/crm/seo/run", methods=["POST"])
    def v2_api_crm_seo_run():
        ctx, deny = guard(edit=True)
        if deny:
            return deny
        if (_os.environ.get("SEO_AGENT") or "1").strip() == "0":
            return bad("disabled", 409, "הסוכן כבוי")
        if not _settings(G)["enabled"]:
            return bad("disabled", 409, "הסוכן כבוי")
        with run_lock:
            if run_hold["on"]:
                return bad("running", 409, "הסוכן כבר רץ עכשיו")
            st = store()
            try:
                t = _dt.datetime.now(_IL)
                _reap_stale(st, week_key(t), t)
            except Exception:
                pass
            info = run_info(st)
            if info["state"] != "none":
                return bad("already", 409, ("כבר רץ השבוע — " + info["at"]) if info["state"] == "done" else "הסוכן כבר רץ עכשיו")
            run_hold["on"] = True
            run_hold["last"] = ""
            _threading.Thread(target=run_job, daemon=True, name="seo-manual").start()
        log(ctx, "קידום האתר — הרצה ידנית", who(ctx))
        return jsonify({"ok": True, "started": True})

    @app.route("/v2/api/crm/seo/approve", methods=["POST"])
    def v2_api_crm_seo_approve():
        ctx, deny = guard(edit=True)
        if deny:
            return deny
        b = request.get_json(silent=True) or {}
        st = store()
        r = find(st, b.get("id"), ("draft",))
        if not r:
            return bad("not_found", 404, "הטיוטה לא נמצאה (אולי כבר טופלה)")
        did = str(r.get("id"))
        d = r.get("data") or {}
        art = clean_article(d.get("article"), b.get("article"))
        if not art:
            return bad("bad_article", 400, "חסרים כותרת, גוף המאמר או כתובת (slug)")
        err, warn = check_text(art, d.get("pack"), b.get("force"))
        if err:
            return err
        ss = settings_store()
        rows = ss.all()
        if not ss.available:
            return bad("store", 502, "לא הצלחתי לקרוא את הגדרות האתר — נסה שוב")
        prev = next(((x.get("data") or {}) for x in rows if x.get("kind") == "article" and x.get("key") == art["slug"]), None)
        if prev is not None and str(prev.get("draft_id") or "") != did:
            return bad("slug_taken", 409, "כבר קיים באתר מאמר בכתובת '%s'. ערוך את הכתובת (slug) ואשר שוב." % art["slug"])
        # תפיסה: מסמנים בחנות קודם (PATCH מותנה ב-pending) ובודקים שוב — אישור שני במקביל מקבל 409
        tok = _os.urandom(8).hex()
        if r.get("status") == "publishing":    # תקוע — תופסים רק אם עדיין תקוע (updated_at ישן), כדי ששניים לא יתפסו יחד
            claimed = st.set(did, status="publishing", data=dict(d, claim=tok), if_status="publishing", if_before=stale_cutoff())
        else:
            claimed = st.set(did, status="publishing", data=dict(d, claim=tok), if_status="pending")
        cur = find(st, did, ("draft",), pending=False) if claimed else None
        if not cur or cur.get("status") != "publishing" or (cur.get("data") or {}).get("claim") != tok:
            return bad("busy", 409, "הטיוטה כבר בטיפול או אושרה — רענן את המסך")
        rec = article_record(art, who(ctx), prev, draft_id=did)
        if not ss.put("article", art["slug"], rec, by=who(ctx)):
            st.set(did, status="pending", data=d)
            return bad("store", 502, "השמירה באתר נכשלה — נסה שוב")
        st.set(did, status="approved",
               data=dict(d, article=art, approved_by=who(ctx), approved_at=rec["updated_at"], forced_numbers=warn))
        log(ctx, "קידום האתר — פורסם: " + art["title"],
            ARTICLES_PREFIX + art["slug"] + ((" · אושר עם מספרים שלא בחבילה: " + ", ".join(warn)) if warn else ""))
        return jsonify({"ok": True, "slug": art["slug"]})

    def published_row(ss, slug_):
        rows = ss.all()
        if not ss.available:
            return None, bad("store", 502, "לא הצלחתי לקרוא את הגדרות האתר — נסה שוב")
        row = next((x for x in rows if x.get("kind") == "article" and x.get("key") == slug_), None) if slug_ else None
        if not row:
            return None, bad("not_found", 404, "המאמר לא נמצא")
        return row, None

    @app.route("/v2/api/crm/seo/article", methods=["GET"])
    def v2_api_crm_seo_article():
        """מאמר שפורסם — לעריכה בלשונית 'פורסם'."""
        ctx, deny = guard()
        if deny:
            return deny
        row, err = published_row(settings_store(), str(request.args.get("slug") or ""))
        if err:
            return err
        return jsonify({"ok": True, "article": row.get("data") or {}})

    @app.route("/v2/api/crm/seo/edit", methods=["POST"])
    def v2_api_crm_seo_edit():
        """עריכת מאמר שפורסם: אותה בדיקת מספרים מול ה-pack של הטיוטה שממנה נוצר (draft_id). ה-slug לא משתנה."""
        ctx, deny = guard(edit=True)
        if deny:
            return deny
        b = request.get_json(silent=True) or {}
        slug_ = str(b.get("slug") or "")
        ss = settings_store()
        row, err = published_row(ss, slug_)
        if err:
            return err
        prev = row.get("data") or {}
        ed = dict(b.get("article") or {}) if isinstance(b.get("article"), dict) else {}
        ed.pop("slug", None)
        art = clean_article(dict(prev, slug=slug_), ed)
        if not art:
            return bad("bad_article", 400, "חסרים כותרת או גוף המאמר")
        src = find(store(), prev.get("draft_id"), ("draft",), pending=False) if prev.get("draft_id") else None
        pack = ((src or {}).get("data") or {}).get("pack") or {}
        err, warn = check_text(art, pack, b.get("force"))
        if err:
            return err
        rec = article_record(art, who(ctx), prev, status=prev.get("status") or "published")
        if not ss.put("article", slug_, rec, by=who(ctx)):
            return bad("store", 502, "השמירה באתר נכשלה — נסה שוב")
        log(ctx, "קידום האתר — נערך: " + art["title"],
            ARTICLES_PREFIX + slug_ + ((" · מספרים שלא בחבילה: " + ", ".join(warn)) if warn else ""))
        return jsonify({"ok": True})

    @app.route("/v2/api/crm/seo/republish", methods=["POST"])
    def v2_api_crm_seo_republish():
        ctx, deny = guard(edit=True)
        if deny:
            return deny
        slug_ = str((request.get_json(silent=True) or {}).get("slug") or "")
        ss = settings_store()
        row, err = published_row(ss, slug_)
        if err:
            return err
        d = dict(row.get("data") or {}, status="published", updated_at=_now_iso(), republished_by=who(ctx))
        if not ss.put("article", slug_, d, by=who(ctx)):
            return bad("store", 502, "השמירה באתר נכשלה — נסה שוב")
        log(ctx, "קידום האתר — הוחזר לאתר: " + str(d.get("title") or slug_), ARTICLES_PREFIX + slug_)
        return jsonify({"ok": True})

    @app.route("/v2/api/crm/seo/reject", methods=["POST"])
    def v2_api_crm_seo_reject():
        ctx, deny = guard(edit=True)
        if deny:
            return deny
        b = request.get_json(silent=True) or {}
        st = store()
        r = find(st, b.get("id"), ("draft", "title"))
        if not r:
            return bad("not_found", 404, "הפריט לא נמצא (אולי כבר טופל)")
        d = r.get("data") or {}
        reason = str(b.get("reason") or "").strip()[:300]
        st.set(r.get("id"), status="rejected", data=dict(d, reject_reason=reason, rejected_by=who(ctx), rejected_at=_now_iso()))
        title = ((d.get("article") or {}).get("title") or d.get("title") or d.get("page") or "")
        log(ctx, "קידום האתר — נדחה: " + str(title)[:120], reason)
        return jsonify({"ok": True})

    @app.route("/v2/api/crm/seo/title", methods=["POST"])
    def v2_api_crm_seo_title():
        ctx, deny = guard(edit=True)
        if deny:
            return deny
        b = request.get_json(silent=True) or {}
        st = store()
        r = find(st, b.get("id"), ("title",))
        if not r:
            return bad("not_found", 404, "ההצעה לא נמצאה (אולי כבר טופלה)")
        d = r.get("data") or {}
        path = str(d.get("page") or r.get("key") or "")
        if not b.get("approve"):
            reason = str(b.get("reason") or "").strip()[:300]
            st.set(r.get("id"), status="rejected", data=dict(d, reject_reason=reason, rejected_by=who(ctx), rejected_at=_now_iso()))
            log(ctx, "קידום האתר — כותרת נדחתה: " + path, reason)
            return jsonify({"ok": True})
        t = str(b.get("title") if b.get("title") is not None else d.get("title") or "").strip()
        ds = str(b.get("desc") if b.get("desc") is not None else d.get("desc") or "").strip()
        if not title_path_ok(path):
            return bad("bad_path", 400, "נתיב העמוד לא תקין")
        if not _title_ok(t, ds):
            return bad("bad_title", 400, "כותרת 8–70 תווים ותיאור 20–170 תווים, בלי טלפון, קישורים או מספרים שאינם שנה")
        ss = settings_store()
        rows = ss.all()
        if not ss.available:
            return bad("store", 502, "לא הצלחתי לקרוא את הגדרות האתר — נסה שוב")
        cur = next(((x.get("data") or {}) for x in rows if x.get("kind") == "seo" and x.get("key") == "titles"), {})
        cur = dict(cur) if isinstance(cur, dict) else {}
        cur[path] = {"title": t, "desc": ds}
        if not ss.put("seo", "titles", cur, by=who(ctx)):
            return bad("store", 502, "השמירה באתר נכשלה — נסה שוב")
        st.set(r.get("id"), status="approved", data=dict(d, title=t, desc=ds, approved_by=who(ctx), approved_at=_now_iso()))
        log(ctx, "קידום האתר — כותרת אושרה: " + path, t)
        return jsonify({"ok": True})

    @app.route("/v2/api/crm/seo/title_remove", methods=["POST"])
    def v2_api_crm_seo_title_remove():
        """הסרת כותרת שאושרה (דריסה פעילה באתר) — העמוד חוזר לכותרת הרגילה שלו."""
        ctx, deny = guard(edit=True)
        if deny:
            return deny
        path = str((request.get_json(silent=True) or {}).get("path") or "")
        ss = settings_store()
        rows = ss.all()
        if not ss.available:
            return bad("store", 502, "לא הצלחתי לקרוא את הגדרות האתר — נסה שוב")
        cur = next(((x.get("data") or {}) for x in rows if x.get("kind") == "seo" and x.get("key") == "titles"), {})
        cur = dict(cur) if isinstance(cur, dict) else {}
        if path not in cur:
            return bad("not_found", 404, "אין כותרת פעילה לעמוד הזה")
        prev = cur.pop(path)
        old_t = str(prev.get("title") or "") if isinstance(prev, dict) else ""
        if not ss.put("seo", "titles", cur, by=who(ctx)):
            return bad("store", 502, "השמירה באתר נכשלה — נסה שוב")
        log(ctx, "קידום האתר — כותרת הוסרה: " + path, old_t)
        return jsonify({"ok": True})

    @app.route("/v2/api/crm/seo/hide", methods=["POST"])
    def v2_api_crm_seo_hide():
        ctx, deny = guard(edit=True)
        if deny:
            return deny
        slug_ = str((request.get_json(silent=True) or {}).get("slug") or "")
        ss = settings_store()
        row, err = published_row(ss, slug_)
        if err:
            return err
        d = dict(row.get("data") or {}, status="hidden", updated_at=_now_iso(), hidden_by=who(ctx))
        if not ss.put("article", slug_, d, by=who(ctx)):
            return bad("store", 502, "השמירה באתר נכשלה — נסה שוב")
        log(ctx, "קידום האתר — הוסתר: " + str(d.get("title") or slug_), ARTICLES_PREFIX + slug_)
        return jsonify({"ok": True})

    @app.route("/v2/api/crm/seo/settings", methods=["POST"])
    def v2_api_crm_seo_settings():
        ctx, deny = guard(edit=True)
        if deny:
            return deny
        b = request.get_json(silent=True) or {}
        try:
            per = max(0, min(2, int(b.get("per_week", 2))))
        except Exception:
            per = 2
        val = {"enabled": b.get("enabled") is not False, "per_week": per}

        def fn(cfg):
            cfg["v2_seo"] = dict(val)
        try:
            ok = bool(G["_config_mutate"](fn)[0])
        except Exception:
            ok = False
        if not ok:
            return bad("store", 502, "השמירה נכשלה — נסה שוב")
        log(ctx, "קידום האתר — הגדרות", ("פעיל" if val["enabled"] else "מושהה") + " · %d טיוטות בשבוע" % per)
        return jsonify({"ok": True, "settings": val})

    @app.route("/v2/api/crm/seo/gsc/start", methods=["POST"])
    def v2_api_crm_seo_gsc_start():
        ctx, deny = guard(edit=True)
        if deny:
            return deny
        cid, csec = _google_client()
        if not (cid and csec):
            return bad("no_client", 400, "חיבור Google לא מוגדר בשרת (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET)")
        st = gsc_state_new(who(ctx), ctx.get("role") or "admin", ctx.get("phone") or "")
        return jsonify({"ok": True, "url": _S.gsc_auth_url(cid, gsc_redirect_uri(), st)})

    @app.route("/v2/crm/seo/gsc/callback", methods=["GET"])
    def v2_crm_seo_gsc_callback():
        """חזרה מ-Google. בלי כותרת הזדהות (ניווט רגיל) — ההגנה היא ה-state החד-פעמי שנוצר ע"י משתמש עם הרשאת עריכה."""
        def page(t, m, ok=True, code=200):
            return Response(gsc_page(t, m, ok), status=code, mimetype="text/html")
        rec = gsc_state_take(request.args.get("state"))
        if not rec:
            return page("הקישור לא תקף", "פג התוקף של בקשת החיבור או שכבר נעשה בה שימוש. חזרו למסך קידום האתר ולחצו שוב על 'חבר את Search Console'.", False, 400)
        if request.args.get("error") or not request.args.get("code"):
            return page("החיבור בוטל", "לא אושרה גישה ל-Search Console. אפשר לנסות שוב ממסך קידום האתר.", False, 400)
        cid, csec = _google_client()
        if not (cid and csec):
            return page("החיבור נכשל", "חיבור Google לא מוגדר בשרת.", False, 500)
        res = _S.gsc_exchange_code(cid, csec, request.args.get("code"), gsc_redirect_uri())
        if not res:
            return page("החיבור נכשל", "Google לא אישר את הקוד. נסו שוב ממסך קידום האתר.", False, 502)
        if not res.get("refresh_token"):
            return page("החיבור לא הושלם", "Google לא החזיר הרשאה קבועה. היכנסו ל-myaccount.google.com/permissions, הסירו את הגישה של האפליקציה, ואז לחצו שוב על 'חבר את Search Console'.", False, 400)
        enc = gsc_encrypt(res["refresh_token"])
        if not enc:
            return page("החיבור נכשל", "חיבור Google לא מוגדר בשרת.", False, 500)
        val = {"refresh_enc": enc, "by": rec["who"], "at": _now_iso()}

        def fn(cfg):
            cfg["v2_seo_gsc"] = dict(val)
        try:
            ok = bool(G["_config_mutate"](fn)[0])
        except Exception:
            ok = False
        if not ok:
            return page("החיבור נכשל", "לא הצלחתי לשמור את החיבור — נסו שוב.", False, 502)
        try:
            G["_log_activity"](rec["who"] or "CRM", rec.get("role") or "admin", rec.get("phone") or "",
                               "קידום האתר — Search Console חובר", "")
        except Exception:
            pass
        return page("Search Console חובר", "מעכשיו הסוכן קורא את נתוני Search Console מהחשבון שלך (קריאה בלבד).")

    @app.route("/v2/api/crm/seo/gsc/test", methods=["POST"])
    def v2_api_crm_seo_gsc_test():
        ctx, deny = guard()
        if deny:
            return deny
        mode, get_tok = gsc_auth(G, _time.time())
        if not get_tok:
            return jsonify({"ok": False, "status": BROKEN if mode == "broken" else NOT_CONNECTED, "clicks": 0, "mode": mode})
        tok, err = get_tok()
        if not tok:
            return jsonify({"ok": False, "status": gsc_token_error(err), "clicks": 0, "mode": mode})
        end = _dt.datetime.now(_IL).date() - _dt.timedelta(days=GSC_LAG_DAYS)
        rows, err = _S.gsc_rows_e(_gsc_site(), (end - _dt.timedelta(days=6)).isoformat(), end.isoformat(), ["date"], tok)
        if rows is None:
            return jsonify({"ok": False, "status": "%s (%s)" % (ERROR, (err or "error")[:40]), "clicks": 0, "mode": mode})
        clicks = int(sum(_num(r.get("clicks")) or 0 for r in rows))
        return jsonify({"ok": True, "status": CONNECTED, "clicks": clicks, "mode": mode})

    @app.route("/v2/api/crm/seo/bing/test", methods=["POST"])
    def v2_api_crm_seo_bing_test():
        ctx, deny = guard()
        if deny:
            return deny
        key = (_os.environ.get("BING_WMT_KEY") or "").strip()
        site = _bing_site()
        if not key:
            return jsonify({"ok": False, "status": NOT_CONNECTED, "queries": 0, "clicks": 0, "site": site})
        rows, err = _S.bing_query_stats_e(site, key)
        if rows is None:
            return jsonify({"ok": False, "status": "%s (%s)" % (ERROR, (err or "error")[:40]), "queries": 0, "clicks": 0, "site": site})
        clicks = int(sum(_num(r.get("clicks")) or 0 for r in rows))
        return jsonify({"ok": True, "status": CONNECTED, "queries": len(rows), "clicks": clicks, "site": site})

    @app.route("/v2/api/crm/seo/gsc/disconnect", methods=["POST"])
    def v2_api_crm_seo_gsc_disconnect():
        ctx, deny = guard(edit=True)
        if deny:
            return deny

        def fn(cfg):
            cfg.pop("v2_seo_gsc", None)
        try:
            ok = bool(G["_config_mutate"](fn)[0])
        except Exception:
            ok = False
        if not ok:
            return bad("store", 502, "השמירה נכשלה — נסה שוב")
        log(ctx, "קידום האתר — Search Console נותק", "")
        return jsonify({"ok": True, "gsc": gsc_public(G)})

    @app.route("/v2/api/crm/seo/ai_csv", methods=["POST"])
    def v2_api_crm_seo_ai_csv():
        ctx, deny = guard(edit=True)
        if deny:
            return deny
        if (request.content_length or 0) > _AI_CSV_MAX:
            return bad("too_big", 413, "הקובץ גדול מדי (עד 2MB)")
        f = request.files.get("file")
        if not f:
            return bad("no_file", 400, "לא נבחר קובץ")
        raw = f.read(_AI_CSV_MAX + 1)
        if len(raw) > _AI_CSV_MAX:
            return bad("too_big", 400, "הקובץ גדול מדי")
        text = None
        for enc in ("utf-8-sig", "utf-16"):
            try:
                text = raw.decode(enc)
                break
            except Exception:
                continue
        try:
            if text is None:
                raise ValueError("encoding")
            parsed = _S.parse_ai_csv(text)
        except Exception:
            return bad("bad_csv", 400, "לא הצלחתי לקרוא את הקובץ — צריך את ה-CSV של AI Performance מ-Bing (ציטוטים לפי יום או שאלות)")
        key = "ai:%s:%s" % (parsed["kind"], _dt.datetime.now(_IL).date().isoformat())
        if not store().add("ai", parsed, key=key, status="done"):
            return bad("store", 502, "השמירה נכשלה — נסה שוב")
        log(ctx, "קידום האתר — העלאת CSV של AI", "%s · %d שורות" % (parsed["kind"], len(parsed.get("rows") or [])))
        return jsonify({"ok": True, "kind": parsed["kind"], "rows": len(parsed.get("rows") or [])})


SEO_CRM_HTML = r"""<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>קידום האתר</title>
<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;500;700;800&display=swap" rel="stylesheet">
<style>
:root{--cream:#F2EFE7;--navy:#1E3A5F;--blue:#2E6BD6;--gold:#C29435;--goldt:#7A5E1C;--green:#1FAF5E;--mut:#5B6472;--line:#ECE8DD}
*{box-sizing:border-box}body{margin:0;background:var(--cream);font-family:Heebo,sans-serif;color:var(--navy)}
.wrap{max-width:1040px;margin:0 auto;padding:22px 20px 60px}
header{display:flex;align-items:center;gap:14px;margin-bottom:16px;flex-wrap:wrap}h1{font-size:26px;font-weight:800;margin:0}
.sp{flex:1}.mut{color:var(--mut);font-size:13px}
.btn{min-height:44px;padding:0 18px;border-radius:12px;border:1px solid #d8d3c6;background:#fff;color:var(--navy);font:700 15px Heebo;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;text-decoration:none}
.btn.pri{background:var(--blue);border-color:var(--blue);color:#fff}.btn[disabled]{opacity:.5;cursor:default}
.tabs{display:inline-flex;background:#fff;border-radius:12px;padding:4px;gap:4px;box-shadow:0 6px 20px rgba(30,58,95,.06);margin-bottom:16px;flex-wrap:wrap}
.tabs button{min-height:44px;padding:0 16px;border:0;border-radius:9px;background:none;font:700 15px Heebo;color:var(--navy);cursor:pointer}
.tabs button.on{background:var(--navy);color:#fff}.tabs .cnt{display:inline-block;min-width:20px;margin-inline-start:6px;padding:0 6px;border-radius:10px;background:var(--gold);color:#231700;font-size:12px}
.card{background:#fff;border-radius:20px;box-shadow:0 6px 20px rgba(30,58,95,.06);padding:18px;margin-bottom:14px}
.meta{font-size:13px;color:var(--mut);margin-bottom:4px}.card h3{margin:0 0 4px;font-size:19px;font-weight:800}
.chip{display:inline-block;padding:2px 10px;border-radius:999px;background:#F6EEDB;color:var(--goldt);font-size:12.5px;font-weight:700;margin-inline-end:6px}
.chip.ok{background:#E6F4EC;color:#157A43}.chip.off{background:#EEF0F3;color:var(--mut)}
.art{border:1px solid var(--line);border-radius:16px;padding:16px 20px;margin:12px 0;line-height:1.7;font-size:16px;max-height:460px;overflow:auto;background:#FFFEFB}
.art h1{font-size:22px;margin:0 0 8px}.art h2{font-size:19px;margin:16px 0 6px}.art h3{font-size:17px;margin:12px 0 4px}.art p{margin:6px 0}
.art a{color:var(--blue)}.art table{border-collapse:collapse;margin:8px 0}.art td,.art th{border:1px solid var(--line);padding:6px 10px}
.art th{background:#F6EEDB;color:var(--goldt)}.art .faq{margin-top:14px;border-top:1px solid var(--line);padding-top:8px}
.art .faq b{display:block;margin-top:8px}.art .upd{color:var(--mut);font-size:13px;margin-top:12px}
label.f{display:block;font-size:13px;font-weight:700;color:var(--mut);margin:10px 0 4px}
input.t,textarea,select{width:100%;font:500 16px Heebo;color:var(--navy);border:1px solid #d8d3c6;border-radius:12px;padding:10px 12px;background:#fff}
textarea{min-height:120px;line-height:1.6}textarea.body{min-height:320px}
.acts{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:12px}.acts input.t{flex:1;min-width:180px;width:auto;min-height:44px}
.warn{background:#F6EEDB;color:var(--goldt);border-radius:14px;padding:12px 14px;font-weight:700;margin-top:12px}
.warn .acts{margin-top:8px}
table.d{width:100%;border-collapse:collapse;font-size:15px}table.d td,table.d th{padding:10px 8px;border-bottom:1px solid var(--line);text-align:center}
table.d th{background:#F6EEDB;color:var(--goldt);font-weight:800}table.d td:first-child,table.d th:first-child{text-align:right}
table.d a{color:var(--blue);text-decoration:none;font-weight:600}
.empty{text-align:center;padding:34px 18px}.empty .ic{width:64px;height:64px;border-radius:50%;background:#F6EEDB;display:inline-flex;align-items:center;justify-content:center;margin-bottom:10px}
.empty h3{margin:4px 0}.empty p{color:var(--mut);margin:4px 0 12px}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:13px;color:var(--mut);margin:8px 0}.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-inline-end:5px;vertical-align:-1px}
h2.sec{font-size:18px;font-weight:800;margin:6px 0 10px}.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:800px){.grid2{grid-template-columns:1fr}}
#toast{position:fixed;bottom:22px;left:50%;transform:translateX(-50%);background:var(--navy);color:#fff;padding:12px 20px;border-radius:14px;font-weight:700;display:none;z-index:99}
</style></head><body><div class="wrap">
<header><h1>קידום האתר</h1><span class="mut" id="sub"></span><span class="sp"></span><button class="btn" id="rf">רענן</button></header>
<div class="tabs" id="tabs" role="tablist"><button data-t="pending">ממתין לאישור<span class="cnt" id="pc"></span></button><button data-t="published">פורסם</button><button data-t="status">מצב</button><button data-t="settings">הגדרות</button></div>
<div id="app"><div class="card">טוען…</div></div></div>
<div id="toast" role="status" aria-live="polite"></div>
<script>
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
// mirror של refsite/articles.py render_body: רק ##/###, פסקאות, '- ' ו-'1.', **מודגש**, [t](/פנימי). כל השאר — טקסט מנוטרל.
var OKP=/^\/(?:[^\/\\\x00-\x1f\x7f][^\\\x00-\x1f\x7f]*)?$/;
function inl(s){var links=[],t=String(s==null?'':s).replace(/\x00/g,'');
 t=t.replace(/\[([^\]\n]+)\]\((\/[^)\s]*)\)/g,function(m0,a,b){if(!OKP.test(b))return m0;links.push([a,b]);return '\x00'+(links.length-1)+'\x00';});
 t=esc(t).replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>');
 return t.replace(/\x00(\d+)\x00/g,function(m0,k){k=+k;if(k>=links.length)return '';return '<a href="'+esc(links[k][1])+'" target="_blank" rel="noopener">'+esc(links[k][0])+'</a>';});}
function mdHtml(md){var L=String(md==null?'':md).replace(/\r/g,'').split('\n'),h='',para=[],list=null,i;
 function flushP(){if(para.length){h+='<p>'+inl(para.join(' '))+'</p>';para=[];}}
 function flushL(){if(list){h+='<'+list.t+'>'+list.items.map(function(x){return '<li>'+inl(x)+'</li>';}).join('')+'</'+list.t+'>';list=null;}}
 for(i=0;i<L.length;i++){var ln=L[i].trim(),m;
  if(!ln){flushP();flushL();continue;}
  if((m=/^(#{2,3})\s+(.+)$/.exec(ln))){flushP();flushL();var lv=m[1].length;h+='<h'+lv+'>'+inl(m[2])+'</h'+lv+'>';continue;}
  if((m=/^(?:(-)|\d+\.)\s+(.+)$/.exec(ln))){flushP();var tg=m[1]?'ul':'ol';if(list&&list.t!==tg)flushL();if(!list)list={t:tg,items:[]};list.items.push(m[2]);continue;}
  flushL();para.push(ln);}
 flushP();flushL();return h;}
// --- end md
var S=null,TAB='pending',ED={},WARN={};try{TAB=localStorage.getItem('crmSeoT')||'pending';}catch(e){}
function tok(){try{return localStorage.getItem('crmTok')||localStorage.getItem('fbTok')||'';}catch(e){return '';}}
function toast(m){var t=document.getElementById('toast');t.textContent=m;t.style.display='block';clearTimeout(toast._t);toast._t=setTimeout(function(){t.style.display='none';},3200);}
function api(path,body,isForm){var t=tok();if(!t){location.replace('/crm/login');return Promise.reject();}
 var o={headers:{'X-Auth-Token':t}};if(body!==undefined){o.method='POST';if(isForm)o.body=body;else{o.headers['Content-Type']='application/json';o.body=JSON.stringify(body);}}
 return fetch(path,o).then(function(r){if(r.status===401){location.replace('/crm/login');throw 0;}return r.json().then(function(j){j._s=r.status;return j;});});}
function dmy(s){if(!s)return '';var d=new Date(s);if(isNaN(d))return '';return d.getDate()+'/'+(d.getMonth()+1)+'/'+d.getFullYear();}
function num(v){return v==null||v===''?'—':Number(v).toLocaleString('he-IL');}
var ICON='<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#7A5E1C" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/></svg>';
function empty(t,p,cta){return '<div class="card empty"><div class="ic">'+ICON+'</div><h3>'+esc(t)+'</h3><p>'+esc(p)+'</p>'+(cta||'')+'</div>';}
var AUD={sellers:'למוכרים',buyers:'לקונים'};
function artPreview(a){var f=(a.faq||[]).map(function(x){return '<b>'+esc(x[0])+'</b><div>'+esc(x[1])+'</div>';}).join('');
 return '<div class="art"><h1>'+esc(a.h1||a.title)+'</h1>'+mdHtml(a.body_md)+(f?'<div class="faq"><h3>שאלות נפוצות</h3>'+f+'</div>':'')+'<div class="upd">כותב: אייל שמול</div></div>';}
function faqText(fq){return (fq||[]).map(function(x){return x[0]+'\n'+x[1];}).join('\n\n');}
function faqParse(t){return String(t||'').replace(/\r/g,'').split(/\n\s*\n/).map(function(b){var l=b.trim().split('\n');return [l[0]||'',l.slice(1).join(' ').trim()];}).filter(function(x){return x[0]&&x[1];});}
function draftCard(d,i){var a=d.article||{},tp=d.topic||{},ed=ED[d.id],cur=ed||a,ro=!S.me.edit;
 var h='<div class="card" id="dr'+i+'"><div class="meta"><span class="chip">טיוטת מאמר</span>'+esc(AUD[a.audience]||'')+(a.city?' · '+esc(a.city):'')+(a.nb?' · '+esc(a.nb):'')+' · '+esc(dmy(d.created_at))+'</div>';
 h+='<h3>'+esc(cur.title)+'</h3><div class="mut">'+esc(cur.description)+'</div>';
 if(ed&&ed._open){h+='<label class="f" for="et'+i+'">כותרת</label><input class="t" id="et'+i+'" value="'+esc(ed.title)+'">'+
  '<label class="f" for="ed'+i+'">תיאור לגוגל</label><input class="t" id="ed'+i+'" value="'+esc(ed.description)+'">'+
  '<label class="f" for="eh'+i+'">כותרת בעמוד</label><input class="t" id="eh'+i+'" value="'+esc(ed.h1)+'">'+
  '<label class="f" for="es'+i+'">כתובת בעמוד (slug)</label><input class="t" id="es'+i+'" value="'+esc(ed.slug)+'" dir="rtl">'+
  '<label class="f" for="eb'+i+'">גוף המאמר</label><textarea class="body" id="eb'+i+'">'+esc(ed.body_md)+'</textarea>'+
  '<label class="f" for="ef'+i+'">שאלות נפוצות (שאלה בשורה הראשונה, תשובה מתחת, שורה ריקה בין שאלות)</label><textarea id="ef'+i+'">'+esc(faqText(ed.faq))+'</textarea>'+
  '<div class="acts"><button class="btn" onclick="editDone('+i+')">סיום עריכה ותצוגה מקדימה</button></div>';}
 else h+=artPreview(cur);
 if(WARN[d.id])h+='<div class="warn">המספרים האלה לא נמצאו בנתונים שהוכנו למאמר: '+WARN[d.id].map(esc).join(', ')+'. אם בדקת ואתה בטוח שהם נכונים — אפשר לפרסם בכל זאת. האחריות על המאשר.<div class="acts"><button class="btn pri" onclick="approve('+i+',true)">פרסם בכל זאת</button><button class="btn" onclick="edit('+i+')">חזרה לעריכה</button></div></div>';
 if(!ro)h+='<div class="acts"><button class="btn pri" onclick="approve('+i+')">אשר ופרסם</button>'+(ed&&ed._open?'':'<button class="btn" onclick="edit('+i+')">עריכה</button>')+
  '<input class="t" id="rr'+i+'" placeholder="סיבת דחייה (לא חובה)" aria-label="סיבת דחייה"><button class="btn" onclick="reject('+i+')">דחה</button></div>';
 return h+'</div>';}
function titleCard(t,i){var ro=!S.me.edit;
 var h='<div class="card"><div class="meta"><span class="chip">הצעת כותרת</span>'+esc(t.page)+' · '+num(t.impressions)+' הופעות · הקלקה '+(t.ctr!=null?(t.ctr*100).toFixed(1)+'%':'—')+'</div>';
 if((t.queries||[]).length)h+='<div class="mut">החיפושים שמביאים לעמוד: '+t.queries.map(esc).join(' · ')+'</div>';
 h+='<label class="f" for="tt'+i+'">כותרת מוצעת</label><input class="t" id="tt'+i+'" value="'+esc(t.title)+'"'+(ro?' disabled':'')+'>'+
  '<label class="f" for="td'+i+'">תיאור מוצע</label><input class="t" id="td'+i+'" value="'+esc(t.desc)+'"'+(ro?' disabled':'')+'>';
 if(!ro)h+='<div class="acts"><button class="btn pri" onclick="titleAct('+i+',true)">אשר</button><input class="t" id="tr'+i+'" placeholder="סיבת דחייה (לא חובה)" aria-label="סיבת דחייה"><button class="btn" onclick="titleAct('+i+',false)">דחה</button></div>';
 return h+'</div>';}
var RUNT=null;
var RUNMSG={disabled:'הסוכן כבוי',done:'כבר רץ השבוע',store:'אין אחסון זמין — נסה שוב',race:'ריצה אחרת התחילה במקביל',not_due:'לא הורץ',error:'הריצה נכשלה',unknown:'הריצה לא התבצעה'};
function runBar(){var r=S.run||{state:'none'},h='<div class="card" style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">';
 if(r.state==='running')h+='<button class="btn pri" disabled>רץ…</button><span class="mut">הסוכן עובד על הטיוטות — אפשר להישאר בדף, הוא יתעדכן לבד.</span>';
 else if(r.state==='done')h+='<span class="mut">רץ השבוע ב-'+esc(r.at)+(r.manual?' (הרצה ידנית)':'')+'</span>';
 else if(S.me&&S.me.edit)h+='<button class="btn pri" onclick="runNow()">הרץ עכשיו</button><span class="mut">מייצר טיוטות והצעות כותרת בלי לחכות ליום ראשון.</span>';
 else h+='<span class="mut">הריצה השבועית ביום ראשון בבוקר.</span>';
 return h+'</div>';}
function runPoll(){if(RUNT)return;RUNT=setInterval(function(){api('/v2/api/crm/seo/state').then(function(j){if(!j.ok)return;
  var was=S&&S.run&&S.run.state,now=j.run&&j.run.state;if(now===was)return;
  clearInterval(RUNT);RUNT=null;S=j;
  if(now==='done')toast('הריצה הסתיימה');else toast(RUNMSG[j.run&&j.run.last_reason]||'הריצה הסתיימה בלי להתבצע');
  render();}).catch(function(){});},15000);}
function runNow(){if(!confirm('הסוכן ירוץ עכשיו ולא יריץ שוב ביום ראשון השבוע. להמשיך?'))return;
 api('/v2/api/crm/seo/run',{}).then(function(j){if(!j.ok){toast(j.msg||'לא התחיל');load();return;}S.run={week_key:'',state:'running',at:'',manual:true};render();runPoll();}).catch(function(){});}
function vPending(){var D=S.pending.drafts||[],T=S.pending.titles||[];
 if(S.run&&S.run.state==='running')runPoll();
 var rb=runBar();
 if(!D.length&&!T.length)return rb+empty('אין מה לאשר כרגע','טיוטות מאמרים והצעות כותרת חדשות נוצרות פעם בשבוע, ביום ראשון בבוקר. כשהן מוכנות הן יופיעו כאן.','<button class="btn" onclick="setTab(\'status\')">למצב האתר</button>');
 var h=rb+(S.me.edit?'':'<div class="warn">צפייה בלבד — אין לך הרשאת עריכה במסך הזה.</div>');
 if(D.length)h+='<h2 class="sec">טיוטות מאמרים</h2>'+D.map(draftCard).join('');
 if(T.length)h+='<h2 class="sec">הצעות לכותרת ולתיאור בגוגל</h2>'+T.map(titleCard).join('');
 return h;}
var PE=null;
function pubEditor(){var a=PE.art,h='<div class="card" id="pedit"><h2 class="sec">עריכת מאמר שפורסם</h2>';
 if(PE.open){h+='<label class="f" for="pt">כותרת</label><input class="t" id="pt" value="'+esc(a.title)+'">'+
  '<label class="f" for="pd">תיאור לגוגל</label><input class="t" id="pd" value="'+esc(a.description)+'">'+
  '<label class="f" for="ph">כותרת בעמוד</label><input class="t" id="ph" value="'+esc(a.h1)+'">'+
  '<label class="f" for="pb">גוף המאמר</label><textarea class="body" id="pb">'+esc(a.body_md)+'</textarea>'+
  '<label class="f" for="pf">שאלות נפוצות (שאלה בשורה הראשונה, תשובה מתחת, שורה ריקה בין שאלות)</label><textarea id="pf">'+esc(faqText(a.faq))+'</textarea>'+
  '<div class="acts"><button class="btn" onclick="pubGrab();PE.open=false;render()">תצוגה מקדימה</button></div>';}
 else h+=artPreview(a)+'<div class="acts"><button class="btn" onclick="PE.open=true;render()">חזרה לעריכה</button></div>';
 if(PE.warn)h+='<div class="warn">המספרים האלה לא נמצאו בנתונים שהוכנו למאמר: '+PE.warn.map(esc).join(', ')+'. אם בדקת ואתה בטוח — אפשר לשמור בכל זאת. האחריות על המאשר.<div class="acts"><button class="btn pri" onclick="pubSave(true)">שמור בכל זאת</button></div></div>';
 return h+'<div class="acts"><button class="btn pri" onclick="pubSave()">שמור באתר</button><button class="btn" onclick="PE=null;render()">ביטול</button></div></div>';}
function pubGrab(){if(!PE||!PE.open)return;var a=PE.art;a.title=document.getElementById('pt').value;a.description=document.getElementById('pd').value;
 a.h1=document.getElementById('ph').value;a.body_md=document.getElementById('pb').value;a.faq=faqParse(document.getElementById('pf').value);}
function editArt(i){var p=S.published[i];api('/v2/api/crm/seo/article?slug='+encodeURIComponent(p.slug)).then(function(j){
 if(!j.ok){toast(j.msg||'לא נטען');return;}PE={slug:p.slug,art:j.article,open:true,warn:null};render();var el=document.getElementById('pedit');if(el)el.scrollIntoView({block:'start'});});}
function pubSave(force){pubGrab();var a=PE.art,b={slug:PE.slug,article:{title:a.title,description:a.description,h1:a.h1,body_md:a.body_md,faq:a.faq}};if(force)b.force=true;
 api('/v2/api/crm/seo/edit',b).then(function(j){if(j.warn){PE.warn=j.warn;PE.open=false;render();return;}if(!j.ok){toast(j.msg||'לא נשמר');return;}PE=null;toast('המאמר עודכן באתר');load();});}
function republish(i){var p=S.published[i];api('/v2/api/crm/seo/republish',{slug:p.slug}).then(function(j){if(!j.ok){toast(j.msg||'לא נשמר');return;}toast('המאמר חזר לאתר');load();});}
function vPublished(){return vArticles()+vTitleOv();}
function vTitleOv(){var T=S.title_overrides||[];if(!S.site_ok||!T.length)return '';
 return '<div class="card"><h2 class="sec">כותרות פעילות באתר</h2><table class="d"><tr><th>עמוד</th><th>כותרת</th><th>תיאור</th>'+(S.me.edit?'<th></th>':'')+'</tr>'+
  T.map(function(t,i){return '<tr><td><a href="'+esc(S.site_base+t.page)+'" target="_blank" rel="noopener">'+esc(t.page)+'</a></td><td>'+esc(t.title)+'</td><td>'+esc(t.desc)+'</td>'+
   (S.me.edit?'<td><button class="btn" onclick="titleRemove('+i+')">הסר</button></td>':'')+'</tr>';}).join('')+
  '</table><div class="mut" style="margin-top:8px">כותרות שאושרו מהצעות הסוכן. הסרה מחזירה את העמוד לכותרת הרגילה שלו.</div></div>';}
function titleRemove(i){var t=(S.title_overrides||[])[i];if(!t||!confirm('להסיר את הכותרת המותאמת של '+t.page+'? העמוד יחזור לכותרת הרגילה שלו.'))return;
 api('/v2/api/crm/seo/title_remove',{path:t.page}).then(function(j){if(!j.ok){toast(j.msg||'לא נשמר');return;}toast('הכותרת הוסרה');load();});}
function vArticles(){var P=S.published||[];
 if(!S.site_ok)return '<div class="warn">לא הצלחתי לקרוא את רשימת המאמרים מהאתר — נסה לרענן.</div>';
 if(!P.length)return empty('עוד לא פורסמו מאמרים','מאמר שתאשר בלשונית "ממתין לאישור" יופיע באתר ויוצג כאן.','<button class="btn" onclick="setTab(\'pending\')">לממתינים לאישור</button>');
 return '<div class="card"><table class="d"><tr><th>מאמר</th><th>פורסם</th><th>אישר</th><th>קליקים</th><th>הופעות</th><th>מצב</th>'+(S.me.edit?'<th></th>':'')+'</tr>'+
  P.map(function(p,i){var url=S.site_base+'/מדריכים/'+encodeURIComponent(p.slug);var hid=p.status==='hidden';
   return '<tr><td><a href="'+esc(url)+'" target="_blank" rel="noopener">'+esc(p.title)+'</a></td><td>'+esc(dmy(p.published_at))+'</td><td>'+esc(p.approved_by)+'</td><td>'+num(p.clicks)+'</td><td>'+num(p.impressions)+'</td><td>'+
    (hid?'<span class="chip off">מוסתר</span>':'<span class="chip ok">באוויר</span>')+'</td>'+(S.me.edit?'<td><button class="btn" onclick="editArt('+i+')">עריכה</button> '+(hid?'<button class="btn" onclick="republish('+i+')">החזר לאתר</button>':'<button class="btn" onclick="hideArt('+i+')">הסתר</button>')+'</td>':'')+'</tr>';}).join('')+
  '</table><div class="mut" style="margin-top:8px">קליקים והופעות — 28 הימים האחרונים לפי Search Console, מהריצה השבועית האחרונה.</div></div>'+(PE?pubEditor():'');}
function chart(W){if(!W.length)return '';var mx=1;W.forEach(function(w){[w.clicks,w.ai,w.contacts].forEach(function(v){if(v>mx)mx=v;});});
 var bw=14,gap=10,gw=bw*3+gap,H=150,wd=W.length*gw+20,s='<svg viewBox="0 0 '+wd+' '+(H+24)+'" width="100%" height="'+(H+24)+'" role="img" aria-label="קליקים מגוגל, ציטוטי AI ופניות מגוגל לפי שבוע">';
 W.forEach(function(w,k){var x=10+k*gw;[[w.clicks,'#2E6BD6'],[w.ai,'#C29435'],[w.contacts,'#1FAF5E']].forEach(function(p,j){var v=p[0]||0,bh=Math.round(v/mx*H);
  s+='<rect x="'+(x+j*bw)+'" y="'+(H-bh)+'" width="'+(bw-2)+'" height="'+bh+'" rx="2" fill="'+p[1]+'"><title>'+esc(w.week)+': '+v+'</title></rect>';});
  s+='<text x="'+(x+bw*1.5)+'" y="'+(H+16)+'" font-size="10" text-anchor="middle" fill="#5B6472">'+esc(String(w.week).split('-W')[1]||w.week)+'</text>';});
 return s+'</svg>';}
function vStatus(){var st=S.status||{},W=st.weeks||[],src=st.sources||{},h='';
 h+='<div class="card"><h2 class="sec">מקורות</h2>Search Console: <span class="chip '+(src.gsc==='מחובר'?'ok':'off')+'">'+esc(src.gsc)+'</span> Bing: <span class="chip '+(src.bing==='מחובר'?'ok':'off')+'">'+esc(src.bing)+'</span>'+
  (st.last_run?'<div class="mut" style="margin-top:6px">ריצה שבועית אחרונה: '+esc(dmy(st.last_run))+'</div>':'')+'</div>';
 if(W.length)h+='<div class="card"><h2 class="sec">12 השבועות האחרונים</h2><div class="legend"><span><i style="background:#2E6BD6"></i>קליקים מגוגל</span><span><i style="background:#C29435"></i>ציטוטי AI</span><span><i style="background:#1FAF5E"></i>פניות מגוגל</span></div>'+chart(W)+'</div>';
 else h+=empty('עוד אין נתונים שבועיים','הריצה השבועית הראשונה תרוץ ביום ראשון בבוקר, והגרף יתמלא משבוע לשבוע.');
 var Q=st.top_queries||[],A=st.ai_queries||[];
 h+='<div class="grid2"><div class="card"><h2 class="sec">החיפושים המובילים בגוגל</h2>'+(Q.length?'<table class="d"><tr><th>חיפוש</th><th>קליקים</th><th>הופעות</th><th>מיקום</th></tr>'+Q.map(function(q){return '<tr><td>'+esc(q[0])+'</td><td>'+num(q[1])+'</td><td>'+num(q[2])+'</td><td>'+esc(q[3])+'</td></tr>';}).join('')+'</table>':'<div class="mut">אין עדיין נתונים.</div>')+'</div>';
 h+='<div class="card"><h2 class="sec">שאלות שמצוטטות ב-AI</h2>'+(st.ai_citations!=null?'<div class="mut">ציטוטים ב-7 הימים האחרונים: '+num(st.ai_citations)+'</div>':'')+(A.length?'<table class="d"><tr><th>שאלה</th><th>ציטוטים</th></tr>'+A.map(function(q){return '<tr><td>'+esc(q[0])+'</td><td>'+num(q[1])+'</td></tr>';}).join('')+'</table>':'<div class="mut">אין עדיין נתונים. אפשר להעלות את ה-CSV של AI Performance מ-Bing.</div>');
 if(S.me.edit)h+='<div class="acts"><input type="file" id="csv" accept=".csv,text/csv" aria-label="קובץ CSV"><button class="btn pri" onclick="upCsv()">העלה CSV</button></div>';
 return h+'</div></div>';}
function vSettings(){var s=S.settings||{},ro=S.me.edit?'':' disabled';
 return '<div class="card"><h2 class="sec">הגדרות</h2><label style="display:flex;align-items:center;gap:10px;min-height:44px;font-weight:700"><input type="checkbox" id="sen"'+(s.enabled?' checked':'')+ro+' style="width:22px;height:22px">הסוכן פעיל (כשכבוי — אין ריצה שבועית, טיוטות ומייל)</label>'+
  '<label class="f" for="spw">טיוטות מאמרים בשבוע</label><select id="spw"'+ro+' style="max-width:200px">'+[0,1,2].map(function(n){return '<option value="'+n+'"'+(s.per_week===n?' selected':'')+'>'+n+'</option>';}).join('')+'</select>'+
  (S.me.edit?'<div class="acts"><button class="btn pri" onclick="saveSet()">שמירה</button></div>':'<div class="mut" style="margin-top:8px">צפייה בלבד.</div>')+'</div>'+gscCard()+bingCard();}
var GT=null;
function gscCard(){var g=S.gsc||{},st;
 if(g.mode==='oauth')st='<span class="chip ok">מחובר</span>'+esc((g.by?'חובר ע"י '+g.by:'')+(g.at?(g.by?' · ':'')+dmy(g.at):''));
 else if(g.mode==='service')st='<span class="chip ok">מחובר</span>דרך חשבון שירות';
 else if(g.mode==='broken')st='<span class="chip off">מחובר אבל לא ניתן להשתמש — חבר מחדש</span>';
 else st='<span class="chip off">לא מחובר</span>';
 var h='<div class="card" id="gscCard"><h2 class="sec">Search Console</h2><div style="min-height:28px">'+st+'</div>'+
  '<div class="mut" style="margin-top:6px">החיבור בחשבון Google שלך, קריאה בלבד — הסוכן קורא קליקים, הופעות ושאילתות.</div><div class="acts">';
 if(S.me.edit)h+='<button class="btn pri" onclick="gscStart()">'+(g.stored?'חבר מחדש':'חבר את Search Console')+'</button>';
 h+='<button class="btn" onclick="gscTest()">בדוק חיבור</button>';
 if(S.me.edit&&g.stored)h+='<button class="btn" onclick="gscOff()">נתק</button>';
 h+='</div>';
 if(GT)h+='<div class="'+(GT.ok?'chip ok':'warn')+'" id="gscRes" style="margin-top:12px;display:inline-block">'+esc(GT.ok?'החיבור תקין · '+num(GT.clicks)+' קליקים ב-7 הימים האחרונים':(GT.status||'שגיאה'))+'</div>';
 return h+'</div>';}
var BT=null;
function bingCard(){var b=S.bing||{},st=b.configured?'<span class="chip ok">מוגדר</span>'+esc(b.site?' · '+b.site:''):'<span class="chip off">לא מוגדר</span>'+esc(' — הוסיפו BING_WMT_KEY ב-Render');
 var h='<div class="card" id="bingCard"><h2 class="sec">Bing Webmaster</h2><div style="min-height:28px">'+st+'</div>'+
  '<div class="mut" style="margin-top:6px">מפתח API של Bing Webmaster Tools — קריאה בלבד של שאילתות, קליקים והופעות.</div><div class="acts"><button class="btn" onclick="bingTest()">בדוק חיבור</button></div>';
 if(BT)h+='<div class="'+(BT.ok?'chip ok':'warn')+'" id="bingRes" style="margin-top:12px;display:inline-block">'+esc(BT.ok?'החיבור תקין · '+num(BT.queries)+' שאילתות · '+num(BT.clicks)+' קליקים':(BT.status||'שגיאה'))+'</div>';
 return h+'</div>';}
function bingTest(){BT={ok:false,status:'בודק…'};render();api('/v2/api/crm/seo/bing/test',{}).then(function(j){BT={ok:!!j.ok,status:j.status||j.msg||'שגיאה',queries:j.queries,clicks:j.clicks};render();}).catch(function(){BT={ok:false,status:'הבדיקה נכשלה — נסה שוב'};render();});}
function gscStart(){api('/v2/api/crm/seo/gsc/start',{}).then(function(j){
 if(!j.ok||!/^https:\/\/accounts\.google\.com\//.test(j.url||'')){toast(j.msg||'לא הצלחתי להתחיל חיבור');return;}location.href=j.url;}).catch(function(){toast('לא הצלחתי להתחיל חיבור — נסה שוב');});}
function gscTest(){GT={ok:false,status:'בודק…'};render();api('/v2/api/crm/seo/gsc/test',{}).then(function(j){GT={ok:!!j.ok,status:j.status||j.msg||'שגיאה',clicks:j.clicks};render();}).catch(function(){GT={ok:false,status:'הבדיקה נכשלה — נסה שוב'};render();});}
function gscOff(){if(!confirm('לנתק את Search Console? הסוכן יפסיק לקרוא נתונים מהחשבון שלך עד שתחבר שוב.'))return;
 api('/v2/api/crm/seo/gsc/disconnect',{}).then(function(j){if(!j.ok){toast(j.msg||'לא נשמר');return;}S.gsc=j.gsc;GT=null;toast('Search Console נותק');render();});}
function render(){[].forEach.call(document.querySelectorAll('#tabs button'),function(b){var on=b.getAttribute('data-t')===TAB;b.classList.toggle('on',on);b.setAttribute('aria-selected',on?'true':'false');});
 if(!S)return;var n=(S.pending.drafts||[]).length+(S.pending.titles||[]).length;document.getElementById('pc').textContent=n?n:'';document.getElementById('pc').style.display=n?'':'none';
 document.getElementById('app').innerHTML=TAB==='published'?vPublished():TAB==='status'?vStatus():TAB==='settings'?vSettings():vPending();}
function setTab(t){TAB=t;try{localStorage.setItem('crmSeoT',t);}catch(e){}render();window.scrollTo(0,0);}
function load(){api('/v2/api/crm/seo/state').then(function(j){
  if(!j.ok){document.getElementById('app').innerHTML='<div class="card">'+(j._s===403?'אין לך גישה למסך הזה. אפשר לבקש מבעל המשרד במסך ההרשאות.':'שגיאה בטעינה — נסה שוב.')+'</div>';return;}
  S=j;document.getElementById('sub').textContent=j.me&&j.me.name?j.me.name:'';render();
 }).catch(function(e){if(e!==0)document.getElementById('app').innerHTML='<div class="card">לא הצלחתי לטעון — נסה שוב.</div>';});}
function edit(i){var d=S.pending.drafts[i],a=ED[d.id]||JSON.parse(JSON.stringify(d.article||{}));a._open=true;ED[d.id]=a;delete WARN[d.id];render();var el=document.getElementById('dr'+i);if(el)el.scrollIntoView({block:'start'});}
function grab(i){var d=S.pending.drafts[i],a=ED[d.id];if(!a||!a._open)return;
 a.title=document.getElementById('et'+i).value;a.slug=document.getElementById('es'+i).value;a.description=document.getElementById('ed'+i).value;a.h1=document.getElementById('eh'+i).value;
 a.body_md=document.getElementById('eb'+i).value;a.faq=faqParse(document.getElementById('ef'+i).value);}
function editDone(i){grab(i);ED[S.pending.drafts[i].id]._open=false;render();}
function approve(i,force){grab(i);var d=S.pending.drafts[i],a=ED[d.id],b={id:d.id};
 if(a)b.article={title:a.title,slug:a.slug,description:a.description,h1:a.h1,body_md:a.body_md,faq:a.faq};if(force)b.force=true;
 api('/v2/api/crm/seo/approve',b).then(function(j){
  if(j.warn){WARN[d.id]=j.warn;if(a)a._open=false;render();var el=document.getElementById('dr'+i);if(el)el.scrollIntoView({block:'start'});return;}
  if(!j.ok){toast(j.msg||'לא נשמר');return;}delete ED[d.id];delete WARN[d.id];toast('פורסם באתר');load();}).catch(function(){toast('לא נשמר — נסה שוב');});}
function reject(i){var d=S.pending.drafts[i],r=(document.getElementById('rr'+i)||{}).value||'';
 api('/v2/api/crm/seo/reject',{id:d.id,reason:r}).then(function(j){if(!j.ok){toast(j.msg||'לא נשמר');return;}delete ED[d.id];toast('נדחה — הנושא לא יוצע שוב');load();});}
function titleAct(i,ok){var t=S.pending.titles[i],b={id:t.id,approve:ok};
 if(ok){b.title=document.getElementById('tt'+i).value;b.desc=document.getElementById('td'+i).value;}else b.reason=(document.getElementById('tr'+i)||{}).value||'';
 api('/v2/api/crm/seo/title',b).then(function(j){if(!j.ok){toast(j.msg||'לא נשמר');return;}toast(ok?'הכותרת עודכנה באתר':'נדחה');load();});}
function hideArt(i){var p=S.published[i];if(!confirm('להסתיר את המאמר "'+p.title+'" מהאתר? אפשר להחזיר אותו לאתר בכל רגע מהלשונית הזו (כפתור "החזר לאתר").'))return;
 api('/v2/api/crm/seo/hide',{slug:p.slug}).then(function(j){if(!j.ok){toast(j.msg||'לא נשמר');return;}toast('המאמר הוסתר');load();});}
function saveSet(){api('/v2/api/crm/seo/settings',{enabled:document.getElementById('sen').checked,per_week:+document.getElementById('spw').value}).then(function(j){
 if(!j.ok){toast(j.msg||'לא נשמר');return;}S.settings=j.settings;toast('נשמר');render();});}
function upCsv(){var f=document.getElementById('csv');if(!f||!f.files||!f.files[0]){toast('בחר קובץ CSV');return;}var fd=new FormData();fd.append('file',f.files[0]);
 api('/v2/api/crm/seo/ai_csv',fd,true).then(function(j){if(!j.ok){toast(j.msg||'הקובץ לא נקרא');return;}toast('נקלטו '+j.rows+' שורות');load();});}
[].forEach.call(document.querySelectorAll('#tabs button'),function(b){b.onclick=function(){setTab(b.getAttribute('data-t'));};});
document.getElementById('rf').onclick=load;render();load();
</script></body></html>"""

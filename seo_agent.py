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
def _topic_slug(audience, city, nb, tid):
    place = REGION if city == REGION else ("%s-%s" % (nb, city) if nb else city)
    return "%s-%s-%s" % (audience, slug(place), tid)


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
            sl = _topic_slug(t["audience"], city, nb, t["id"])
            if key in rejected or sl in existing:
                continue
            title = t["tpl"].format(place=pack.get("place") or city, city=city, nb=nb or "",
                                    year=pack.get("year") or "", rooms=rooms or "")
            cands.append({"key": key, "id": t["id"], "audience": t["audience"], "city": city, "nb": nb,
                          "rooms": rooms, "title": title, "slug": sl, "pack": pack,
                          "score": _score(opps, city, nb), "n": pack.get("n_deals_12m") or 0})
    cands.sort(key=lambda c: (-c["score"], -c["n"], c["key"]))
    out = []
    for aud in ("sellers", "buyers"):
        c = next((c for c in cands if c["audience"] == aud), None)
        if c:
            out.append(c)
    return out[:k]   # לעולם לא שני נושאים לאותו קהל


# ── בדיקות טקסט ─────────────────────────────────────────────────────────────
_NUM_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)"
                     r"(\s*(?:מיליון|מליון|אלף|אחוזים|אחוז|%)|(?:M|K)(?![A-Za-z])|\s*מ[׳'](?!ר))?"
                     r"(\s*(?:חדרים|חדר|חד'|חד׳))?")
_HALF_RE = re.compile(r"חצי\s+(?:מיליון|מליון)")
_RANGE_SEP = re.compile(r"^\s*(?:-|–|—|עד|ו?ל-?|ל)\s*$")
_SCALE = {"מיליון": 1_000_000, "מליון": 1_000_000, "M": 1_000_000, "מ׳": 1_000_000, "מ'": 1_000_000,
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
        v = float(raw.replace(",", ""))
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
    art.update(slug=topic.get("slug") or _topic_slug(topic.get("audience"), topic.get("city"), topic.get("nb"), topic.get("id")),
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

    def set(self, id, status=None, data=None):
        if not self._on() or not id:
            return False
        try:
            import requests
            body = {"updated_at": _dt.datetime.now(_dt.timezone.utc).isoformat()}
            if status is not None:
                body["status"] = status
            if data is not None:
                body["data"] = data
            r = requests.patch(self._url(), headers={**self.sb._headers(), "Content-Type": "application/json",
                                                     "Prefer": "return=minimal"},
                               params={"id": "eq." + str(id), "office_id": "eq." + self.sb.SB_OFFICE_ID},
                               json=body, timeout=15)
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


def default_srcs(G, now):
    """gsc/bing = None כשה-env חסר ('לא מחובר'). לעולם לא רושמים מפתחות/טוקנים ללוג."""
    sb = G.get("_sbdb")
    sa = (_os.environ.get("GSC_SA_JSON") or "").strip()
    site = (_os.environ.get("GSC_SITE") or "").strip()
    key = (_os.environ.get("BING_WMT_KEY") or "").strip()
    out = {"claude": G.get("_claude_post"), "gsc": None, "bing": None}
    if sa and site:
        tok = {}

        def gsc(start, end, dims):
            if "v" not in tok:
                tok["v"] = _S.gsc_token(sa, _il(now).timestamp())
            if not tok["v"]:
                raise SourceError("token")
            rows = _S.gsc_rows(site, start, end, dims, tok["v"])
            if rows is None:
                raise SourceError(_S.last_error.get("gsc") or "error")
            return rows
        out["gsc"] = gsc
    if key:
        def bing():
            rows = _S.bing_query_stats(_bing_site(), key)
            if rows is None:
                raise SourceError(_S.last_error.get("bing") or "error")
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


def weekly_run(G, now, store, srcs):
    """פעם בשבוע ISO, ביום ראשון מ-05:00. מחזיר {"ran", "reason"?, "week", ...}. כשל במקור אחד לא מפיל את השאר."""
    t = _il(now)
    wk = week_key(t)
    if not due(t):
        return {"ran": False, "reason": "not_due", "week": wk}
    cfg = _settings(G)
    if not cfg["enabled"]:
        return {"ran": False, "reason": "disabled", "week": wk}
    _reap_stale(store, wk, t)
    if store.week_done(wk):
        return {"ran": False, "reason": "done", "week": wk}
    mine = store.add("week", {"state": "running", "started": t.isoformat()}, key=wk)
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
         "title_errors": [], "published": [], "pending": {}, "errors": []}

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
            w["sources"][name] = "%s (%s)" % (ERROR, str(e)[:40])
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
    claude = srcs.get("claude")

    # 3) הצעות כותרת — עד 3 עמודים עם CTR נמוך (בלי query string; לא שוב כשכבר ממתינה הצעה לאותו נתיב)
    def _titles():
        pending_t = {r.get("key") for r in store.list("title", status="pending", limit=200)}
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
            slugs |= {((r.get("data") or {}).get("topic") or {}).get("slug") for r in old if r.get("status") in ("pending", "approved")}
            rejected = {((r.get("data") or {}).get("topic") or {}).get("key") for r in old if r.get("status") == "rejected"}
            pending_keys = {r.get("key") for r in old if r.get("status") == "pending"}
            titles = [str((r.get("data") or {}).get("title") or "") for r in arts]
            titles += [str(((r.get("data") or {}).get("article") or {}).get("title") or "") for r in old if r.get("status") in ("pending", "approved")]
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
    link = (_os.environ.get("APP_BASE_URL") or "").rstrip("/") + "/v2/crm/seo"
    try:
        office = ((G["_load_config"]() or {}).get("v2_office") or {}).get("name") or ""
    except Exception:
        office = ""
    mail = None
    try:
        subject, html, text = render_email(w, link, office)
        to = ",".join(G["_report_recipients"]() or [])
        res = G["_report_send_email"](subject, html, text, to=to or None)
        mail = {"ok": bool(res and res[0]), "msg": str((res or ["", ""])[1])[:200]}
    except Exception as e:
        mail = {"ok": False, "msg": type(e).__name__}
        lg.warning("seo weekly mail failed: %s", type(e).__name__)
    w["mail"] = mail
    w["finished"] = _dt.datetime.now(_IL).isoformat()
    store.set(mine.get("id"), status="done", data=w)
    return {"ran": True, "week": wk, "drafts": len(w["drafts"]), "titles": len(w["titles"]), "mail": mail}


def register(app, G):
    """[SEO-AGENT] הלולאה השבועית: thread יחיד לתהליך, מתחיל בבקשה הראשונה (תבנית goals.register_weekly),
    בדיקה כל 10 דקות. SEO_AGENT=0 → אין thread."""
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

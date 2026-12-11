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

"""cma.py — ניתוח שוק השוואתי (CMA) לעמוד "כמה שווה הנכס שלך" בתיק הפרזנטציה (אייל 06/11).

ספק: docs/superpowers/specs/2026-11-06-cma-design.md · תוכנית: docs/superpowers/plans/2026-11-06-cma.md
מקור הנתונים: טבלאות עסקאות שאייל מוריד ידנית ממדלן (proExpert) פעם בחודש, לכל שכונה, + העסקאות שסגרנו.
אין כאן משיכה אוטומטית מאף אתר ואין קריאה לבינה מלאכותית.
"""
from __future__ import annotations
import datetime as _dt
import logging
import re

MADLAN_HEADERS = ("יום מכירה", "כתובת", "מחיר (₪)", "סוג נכס", "חדרים", "שטח (מ״ר)", "קומה", "מחיר (₪) למ״ר", "שנת בנייה")
MIN_PRICE = 150000          # מתחת — לא עסקה מלאה (חלק מדירה וכד')
MIN_PPM = 7000              # מחיר למ"ר מתחת — חלק מדירה (596,666 על 103 מ"ר = 5,793); הנמוך האמיתי ב-5 שנים ~10,000
_QUOTES = "\"'״׳`"
_CITY_RE = re.compile(r"\s*(קרי+ת\s+\S+|חיפה|נשר|עכו)\s*$")


def _norm(s):
    t = str(s or "").replace("קריית", "קרית")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _cmp(s):
    """צורת השוואה: בלי גרשיים ובלי רווחים כפולים."""
    t = _norm(s)
    for q in _QUOTES:
        t = t.replace(q, "")
    return re.sub(r"\s+", " ", t).strip()


def canon_street(name, known):
    """שם רחוב ממדלן → השם כמו באפי (known). 'בגין מנחם'→'מנחם בגין', 'בן צבי'→'יצחק בן צבי', 'ערבה'→'הערבה'."""
    n = _norm(name)
    if not n:
        return ""
    km = {}
    for k in known or ():
        km.setdefault(_cmp(k), k)
    c = _cmp(n)
    toks = c.split(" ")
    cands = [" ".join(toks[i:] + toks[:i]) for i in range(len(toks))]
    for x in cands:
        for y in (x, "ה" + x, x[1:] if x.startswith("ה") else None):
            if y and y in km:
                return km[y]
    ends = [k for ck, k in km.items() if ck.endswith(" " + c)]
    if len(ends) == 1:
        return ends[0]
    return n


def parse_madlan_addr(s):
    """'בגין מנחם 12, קרית מוצקין' → {street:'בגין מנחם', house:12, city:'קרית מוצקין', project:''}.
    בלי מספר בית / שם בלועזית / 'ללא רחוב' → street '' ו-project = הטקסט."""
    t = _norm(s)
    if "," in t:
        left, city = t.split(",", 1)
        city = city.strip()
    else:
        m = _CITY_RE.search(t)
        city = m.group(1).strip() if m else ""
        left = t[:m.start()] if m else t
    left = left.strip()
    m = re.match(r"^([^\d]+?)\s+(\d+)", left)
    if m and re.search("[א-ת]", m.group(1)) and "ללא" not in m.group(1):
        return {"street": m.group(1).strip(" -"), "house": int(m.group(2)), "city": _norm(city), "project": ""}
    return {"street": "", "house": None, "city": _norm(city), "project": left}


def _num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    t = re.sub(r"[^\d.]", "", str(v).replace(",", ""))
    try:
        return float(t) if t else None
    except ValueError:
        return None


def _int(v):
    x = _num(v)
    return int(round(x)) if x is not None else None


def _rooms(v):
    x = _num(v)
    if x is None:
        return None
    return int(x) if x == int(x) else x


def _date(v):
    if isinstance(v, _dt.datetime):
        return v.date().isoformat()
    if isinstance(v, _dt.date):
        return v.isoformat()
    m = re.match(r"^\s*(\d{1,2})[./](\d{1,2})[./](\d{4})", str(v or ""))
    if m:
        try:
            return _dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            return None
    m = re.match(r"^\s*(\d{4})-(\d{2})-(\d{2})", str(v or ""))
    return m.group(0).strip() if m else None


def deal_key(r):
    return "|".join(str(x) for x in (r.get("deal_date") or "", r.get("street") or r.get("project") or "",
                                       r.get("house") if r.get("house") is not None else "", r.get("price") or "",
                                       r.get("rooms") if r.get("rooms") is not None else "",
                                       r.get("sqm") or "", r.get("floor") or ""))


def mark_dup_projects(rows):
    """אותה עסקה (תאריך ±3 ימים, מחיר, חדרים, מ"ר, קומה) תחת כמה כתובות — נשמרת רק שורה יחידה עם רחוב ומספר בית;
    אם יש כמה כאלה — כולן מסומנות bad='dup_project' (לא ידוע מה הכתובת האמיתית)."""
    groups = {}
    for r in rows:
        if r.get("price") is None:
            continue
        groups.setdefault((r["price"], r.get("rooms"), r.get("sqm"), r.get("floor")), []).append(r)
    for g in groups.values():
        if len(g) < 2:
            continue
        g.sort(key=lambda r: r.get("deal_date") or "")
        clusters, cur = [], [g[0]]
        for r in g[1:]:
            a = _dt.date.fromisoformat(cur[-1]["deal_date"]) if cur[-1].get("deal_date") else None
            b = _dt.date.fromisoformat(r["deal_date"]) if r.get("deal_date") else None
            if a and b and (b - a).days <= 3:
                cur.append(r)
            else:
                clusters.append(cur)
                cur = [r]
        clusters.append(cur)
        for c in clusters:
            addrs = {(r.get("street"), r.get("house"), r.get("project")) for r in c}
            if len(addrs) < 2:
                continue
            real = [r for r in c if r.get("street") and r.get("house") is not None]
            keep = real[0] if len(real) == 1 else None
            for r in c:
                if r is not keep:
                    r["bad"] = "dup_project"
    return rows


NEAR_DUP_DAYS = 14          # אותה דירה, אותו מחיר/שטח/קומה, הפרש של עד שבועיים — אותה עסקה (נראה אצל הבוט: דולב 4, 6 ימים)


_FLOOR_WORDS = {"קרקע": 0, "ראשונה": 1, "שניה": 2, "שנייה": 2, "שלישית": 3, "רביעית": 4, "חמישית": 5, "שישית": 6,
                "שביעית": 7, "שמינית": 8, "תשיעית": 9, "עשירית": 10, "אחת עשרה": 11, "שתים עשרה": 12,
                "שלוש עשרה": 13, "ארבע עשרה": 14, "חמש עשרה": 15}
NEAR_DUP_SQM = 3            # [15/11] קובץ רחוב וקובץ שכונה של מדלן — אותה עסקה בהפרש מ"ר אחד


def floor_num(f):
    """'שישית' / '6' / 'קרקע וראשונה' → 6 / 6 / 0; לא ידוע → None."""
    t = _norm(f)
    if not t:
        return None
    m = re.match(r"^-?\d+", t)
    if m:
        return int(m.group(0))
    for w in sorted(_FLOOR_WORDS, key=len, reverse=True):
        if t.startswith(w):
            return _FLOOR_WORDS[w]
    return None


def _same_unit(a, b):
    fa, fb = floor_num(a.get("floor")), floor_num(b.get("floor"))
    sa, sb = a.get("sqm"), b.get("sqm")
    if fa is not None and fb is not None:
        if fa != fb:
            return False
        return sa is None or sb is None or abs(float(sa) - float(sb)) <= NEAR_DUP_SQM
    return sa is not None and sb is not None and float(sa) == float(sb)   # קומה חסרה — רק שטח זהה


def mark_near_dups(rows):
    """אותה עסקה פעמיים (אותו רחוב, בית ומחיר, תאריך עד NEAR_DUP_DAYS, אותה קומה — 'שישית' = '6', שטח עד 3 מ"ר)
    — נשארת המוקדמת (ובאותו יום — זו עם יותר פרטים), השאר bad='dup'."""
    groups = {}
    for r in rows:
        if r.get("bad") or not r.get("street") or r.get("house") is None or not r.get("price") or not r.get("deal_date"):
            continue
        groups.setdefault((r["street"], r["house"], r["price"]), []).append(r)
    for g in groups.values():
        g.sort(key=lambda r: (r["deal_date"], 0 if r.get("year_built") else 1, 0 if r.get("ptype") else 1))
        kept = []
        for r in g:
            d = _dt.date.fromisoformat(r["deal_date"])
            if any((d - _dt.date.fromisoformat(k["deal_date"])).days <= NEAR_DUP_DAYS and _same_unit(k, r) for k in kept):
                r["bad"] = "dup"
                continue
            kept.append(r)
    return rows


def bot_table(deals):
    """תשובת בוט מדלן ([{date, address, price, type, rooms, sqm, floor, ppm, year_built}]) → טבלה בכותרות של מדלן."""
    out = []
    for d in deals or []:
        if not isinstance(d, dict):
            continue
        fl = d.get("floor")
        out.append({"יום מכירה": d.get("date"), "כתובת": d.get("address"), "מחיר (₪)": d.get("price"),
                    "סוג נכס": d.get("type") or "", "חדרים": d.get("rooms"), "שטח (מ״ר)": d.get("sqm"),
                    "קומה": "" if fl is None else fl, "מחיר (₪) למ״ר": d.get("ppm"), "שנת בנייה": d.get("year_built")})
    return out


def bot_rows(deals, address, known, stored):
    """תשובת הבוט לכתובת → (שורות ל-market_upsert, סטטיסטיקה), באותו ניקוי של קבצי מדלן.
    השכונה: זו שכבר רשומה במאגר לאותו רחוב, אחרת שם העיר."""
    empty = {"n": 0, "dups": 0, "bad": 0, "min_date": None, "max_date": None, "streets": 0}
    table = bot_table(deals)
    if not table:
        return [], empty
    a = parse_madlan_addr(address)
    street = canon_street(a["street"], known) if a["street"] else ""
    nb = subject_nb(street, a["city"], stored) if street else ""
    try:
        rows, st = madlan_rows(table, nb or a["city"] or "בוט מדלן", "bot:" + _norm(address)[:80], known)
    except ValueError:
        return [], empty
    for r in rows:   # [13/11] עסקה בלי עיר (nadlan.gov.il לפי רחוב) — העיר מהכתובת שביקשנו
        if not r.get("city") and a["city"]:
            r["city"] = a["city"]
    return rows, st


def yad2_rows(deals, known, since=None):
    """[13/11] 'נכסים שנמכרו באזור' מדף מודעה ביד2 (gw.yad2.co.il/latest-deals-completed, כמו שהגיע מהסורק)
    → (שורות ל-market_upsert, סטטיסטיקה). השכונה — כמו שיד2 כותב; בלי שכונה — העיר."""
    empty = {"n": 0, "dups": 0, "bad": 0, "min_date": None, "max_date": None, "streets": 0, "old": 0}
    groups, old = {}, 0
    for d in deals or []:
        if not isinstance(d, dict):
            continue
        a = d.get("address") if isinstance(d.get("address"), dict) else {}
        tx = lambda k: _norm((a.get(k) or {}).get("text") if isinstance(a.get(k), dict) else a.get(k))
        st, city, hn = tx("street"), tx("city"), a.get("houseNumber")
        if not st or not d.get("price") or not d.get("saleDate"):
            continue
        if since and (_date(d.get("saleDate")) or "") < since:   # [01/12] 200 למודעה (סורק v16.0) — גם עסקאות מ-2015
            old += 1
            continue
        fl = d.get("floor")
        nbn = tx("neighborhood")
        if nbn and city and city_key(city) not in city_key(nbn):
            nbn = nbn + ", " + city   # כמו בקבצי מדלן ('נווה גנים, קרית מוצקין') — שם שכונה זהה בערים שונות
        groups.setdefault(nbn or city or "יד2", []).append({
            "יום מכירה": d.get("saleDate"), "כתובת": ("%s %s" % (st, hn) if hn not in (None, "") else st) + (", " + city if city else ""),
            "מחיר (₪)": d.get("price"), "סוג נכס": d.get("propertyType") or "", "חדרים": d.get("rooms"),
            "שטח (מ״ר)": d.get("buildingMR"), "קומה": "" if fl is None else fl, "מחיר (₪) למ״ר": None,
            "שנת בנייה": d.get("buildYear")})
    rows, tot = [], dict(empty)
    for nb, table in groups.items():
        try:
            r, st = madlan_rows(table, nb, "yad2", known)
        except ValueError:
            continue
        for x in r:
            x["source"] = "yad2"
        rows += r
        tot["n"] += st["n"]
        tot["dups"] += st["dups"]
        tot["bad"] += st["bad"]
        for k, f in (("min_date", min), ("max_date", max)):
            if st.get(k):
                tot[k] = f(tot[k], st[k]) if tot[k] else st[k]
    tot["streets"] = len({x["street"] for x in rows if x.get("street")})
    tot["old"] = old
    return rows, tot


def madlan_rows(table, nb, file_name, known):
    """טבלת מדלן ([{כותרת: ערך}], מ-ibs_parse_table) → (שורות ל-market_upsert, סטטיסטיקה).
    כותרת חסרה → ValueError('headers'). העמודות לפי הכותרת, לא לפי המיקום."""
    heads = set()
    for t in table or []:
        heads |= {str(k).strip() for k in t.keys()}
    if not table or any(h not in heads for h in MADLAN_HEADERS):
        raise ValueError("headers")
    rows, seen, dups = [], set(), 0
    for t in table:
        t = {str(k).strip(): v for k, v in t.items()}
        a = parse_madlan_addr(t.get("כתובת"))
        price = _int(t.get("מחיר (₪)"))
        sqm = _int(t.get("שטח (מ״ר)")) or None
        r = {"source": "madlan", "nb": _norm(nb), "file_name": str(file_name or ""),
             "deal_date": _date(t.get("יום מכירה")), "city": a["city"],
             "street": canon_street(a["street"], known) if a["street"] else "", "house": a["house"],
             "project": a["project"], "ptype": _norm(t.get("סוג נכס")), "rooms": _rooms(t.get("חדרים")),
             "sqm": sqm, "floor": _norm(t.get("קומה")), "price": price,
             "ppm": int(round(price / sqm)) if price and sqm else None,
             "year_built": _int(t.get("שנת בנייה")), "bad": ""}
        if not r["deal_date"] or not price:
            continue
        if price < MIN_PRICE:
            r["bad"] = "price"
        elif r["ppm"] is not None and r["ppm"] < MIN_PPM:
            r["bad"] = "ppm"
        r["deal_key"] = deal_key(r)
        if r["deal_key"] in seen:
            dups += 1
            continue
        seen.add(r["deal_key"])
        rows.append(r)
    mark_dup_projects(rows)
    mark_near_dups(rows)
    dates = sorted(r["deal_date"] for r in rows)
    st = {"n": len(rows), "dups": dups, "bad": sum(1 for r in rows if r["bad"]),
          "min_date": dates[0] if dates else None, "max_date": dates[-1] if dates else None,
          "streets": len({r["street"] for r in rows if r["street"]})}
    return rows, st


# ── משימה 2: העסקאות שלנו, הנכס של בעל הנכס, וחישוב הטווח ──
MAX_COMPS = 7               # עד 7 עסקאות דומות (4 נתנו טווח רחב מדי בבגין 12 — הדמיה 06/11)
MIN_COMPS = 4               # פחות — אין טווח, ואין עמוד בתיק
SIZE_TOL = 0.20             # שטח ±20%
SIZE_TOL_WIDE = 0.30        # [11/11 אייל] אין 4 דומות ב-±20% → ±30%
STREET_ROOMS_TOL = 1.0       # [22/11] באותו רחוב — עד חדר הפרש נכנס לפני השכונה
OUTLIER = 0.30              # מחיר למ"ר רחוק 30%+ מהחציון — חריג
YEARS = 3
OURS_FIRST_DAYS = 365      # [13/11] עסקה שלנו מקבלת עדיפות רק אם היא מהשנה האחרונה
SHOW_COMPS = 12


def city_key(c):
    """'קרית מוצקין' / 'ק. מוצקין' / 'מוצקין' → 'מוצקין' (להשוואה בלבד)."""
    t = _norm(c)
    t = re.sub(r"^(?:קרית|ק\s*\.)\s*", "", t)
    return t.strip()


def ptype_key(p):
    t = _norm(p)
    if "גן" in t:
        return "גן"
    if "פנטהאוז" in t or "גג" in t:
        return "גג"
    if "דופלקס" in t or "טריפלקס" in t:
        return "דופלקס"
    if "קוטג" in t or "משפחתי" in t or "וילה" in t or "בית פרטי" in t:
        return "בית"
    return "דירה"


def _split_street_house(s):
    """'מנחם בגין 12' / 'בגין12 ק.מוצקין' / 'מנחם בגין, קרית מוצקין' → (רחוב, בית|None, עיר-מהטקסט)."""
    t = _norm(s)
    city = ""
    if "," in t:
        t, city = t.split(",", 1)
    m = re.search(r"\s(ק\s*\.\s*\S+|קרית\s+\S+)\s*$", " " + t)
    if m and not city:
        city = m.group(1)
        t = (" " + t)[:m.start()]
    t = re.sub(r"([א-ת])(\d)", r"\1 \2", t).strip()
    mm = re.match(r"^([^\d]+?)\s*(\d+)", t)
    if mm:
        return mm.group(1).strip(" -,"), int(mm.group(2)), _norm(city)
    return t.strip(" -,"), None, _norm(city)


def ours_rows(dh_rows, known):
    """שורות deal_history → שורות שוק (source='ours'). מכירה בלבד, בלי שורות שנעלמו ובלי עתידיות;
    שני הצדדים של אותה עסקה (רחוב, בית, מחיר, עד 14 יום) — שורה אחת. לא נוגעים בלקוח/עמלה."""
    today = _dt.date.today().isoformat()
    out = []
    for r in dh_rows or []:
        side = str(r.get("side") or "")
        if "שוכר" in side or "משכיר" in side or r.get("missing_since"):
            continue
        d = str(r.get("deal_date") or "")[:10]
        price = _int(r.get("deal_amount"))
        if not d or d > today or not price:
            continue
        st, house, tcity = _split_street_house(r.get("street"))
        if not st:
            continue
        row = {"source": "ours", "deal_date": d, "city": _norm(r.get("city")) or tcity,
               "street": canon_street(st, known), "house": house, "price": price, "ours": True}
        dup = next((o for o in out if o["street"] == row["street"] and o["house"] == row["house"]
                    and o["price"] == price and abs((_dt.date.fromisoformat(o["deal_date"])
                                                     - _dt.date.fromisoformat(d)).days) <= 14), None)
        if dup:
            dup["deal_date"] = min(dup["deal_date"], d)
            continue
        out.append(row)
    return out


def link_ours(market, ours):
    """שורת מדלן ועסקה שלנו (אותו רחוב ובית, מחיר ±1%, תאריך ±21 יום) → שורה אחת עם ours=True.
    עסקה שלנו בלי שורה במדלן — נשארת, בלי חדרים ומ"ר."""
    out = [dict(r, ours=bool(r.get("ours"))) for r in market or []]
    for o in ours or []:
        od = _dt.date.fromisoformat(o["deal_date"])
        hit = None
        for r in out:
            if (r.get("street") == o["street"] and r.get("house") == o.get("house") and r.get("price")
                    and abs(r["price"] - o["price"]) <= 0.01 * o["price"] and r.get("deal_date")
                    and abs((_dt.date.fromisoformat(r["deal_date"]) - od).days) <= 21):
                hit = r
                break
        if hit:
            hit["ours"] = True
        else:
            out.append({"source": "ours", "nb": "", "deal_date": o["deal_date"], "city": o.get("city") or "",
                        "street": o["street"], "house": o.get("house"), "project": "", "ptype": "", "rooms": None,
                        "sqm": None, "floor": "", "price": o["price"], "ppm": None, "bad": "", "ours": True,
                        "uploaded_at": ""})
    return out


def subject_from_listing(listing):
    """פרטי הנכס מהתיק (שדות בעברית או באנגלית) → {street, house, city, rooms, sqm, ptype, price, key} או None."""
    g = lambda *ks: next((listing.get(k) for k in ks if listing.get(k) not in (None, "")), None)
    raw = g("רחוב", "רחוב1", "כתובת", "street")
    st, house, tcity = _split_street_house(raw) if raw else ("", None, "")
    hv = g("מספר בית", "house")
    if hv is not None and _int(hv) is not None:
        house = _int(hv)
    rooms = _rooms(g("חדרים", "rooms"))
    if not st or not rooms:
        return None
    return {"street": st, "house": house, "city": _norm(g("עיר / ישוב", "עיר", "city")) or tcity,
            "rooms": rooms, "sqm": _int(g("sqm", 'מ"ר')) or None, "ptype": _norm(g("ptype", "סוג נכס")) or "דירה",
            "price": _int(g("מחיר", "price")), "key": str(g("listing_key", "key") or "")}


def _skey(s):
    """מפתח רחוב להשוואה: 'הפטל' = 'פטל' (מדלן לפעמים בלי ה' הידיעה, הבוט ואפי איתה)."""
    c = _cmp(s or "")
    return c[1:] if c.startswith("ה") and len(c) > 3 else c


def _same_street(r, subj):
    return bool(r.get("street")) and _skey(r.get("street")) == _skey(subj["street"]) and (not r.get("city") or not subj.get("city")
                                                    or city_key(r["city"]) == city_key(subj["city"]))


def nb_canon(nb, city):
    """[15/11] 'מרכז העיר' + 'קרית אתא' → 'מרכז העיר, קרית אתא' — כמו שיד2 נשמר מאז 13/11 ובקבצי מדלן,
    כדי שעסקאות שנקלטו לפני כן (בלי העיר) לא ייפרדו לשכונה נפרדת."""
    n = _norm(nb)
    c = _norm(city)
    if not n or not c or city_key(c) in city_key(n):
        return n
    return n + ", " + c


def subject_nb(street, city, deals):
    cnt = {}
    for r in deals or []:
        if r.get("nb") and _same_street(r, {"street": street, "city": city}):
            cnt[r["nb"]] = cnt.get(r["nb"], 0) + 1
    return max(cnt, key=lambda k: (cnt[k], k)) if cnt else ""


def _round10k(x):
    return int(round(x / 10000.0)) * 10000


def _quart(vals):
    import statistics as _st
    v = sorted(vals)
    if len(v) == 1:
        return v[0], v[0]
    q = _st.quantiles(v, n=4, method="inclusive")
    return q[0], q[2]


def _median(vals):
    import statistics as _st
    return _st.median(vals)


def _rooms_ok(r, rooms, tol):
    return r.get("rooms") is not None and abs(float(r["rooms"]) - float(rooms)) <= tol + 1e-9


def cma_compute(subject, deals, listings, today, city_wide=False):
    """הנכס + עסקאות (link_ours) + מודעות פעילות → נתוני העמוד והתצוגה לסוכן, או None כשאין מספיק.
    city_wide — במקום השכונה: כל העסקאות באותה עיר (שלב הגיבוי האחרון של cma_auto)."""
    since = today.replace(year=today.year - YEARS) if not (today.month == 2 and today.day == 29) \
        else today.replace(year=today.year - YEARS, day=28)
    since_s = since.isoformat()
    pk = ptype_key(subject.get("ptype"))
    nb = subject_nb(subject["street"], subject.get("city"), deals)
    ok = [r for r in deals or [] if not r.get("bad") and r.get("deal_date") and r["deal_date"] >= since_s
          and r.get("rooms") is not None and ptype_key(r.get("ptype")) == pk and r.get("price")]  # בלי סוג (בוט מדלן) = דירה
    street = [r for r in ok if _same_street(r, subject)]
    if city_wide:
        ck = city_key(subject.get("city") or "")
        nbrs = [r for r in ok if ck and r.get("city") and city_key(r["city"]) == ck and not _same_street(r, subject)]
    else:
        ck = city_key(subject.get("city") or "")   # [13/11] אותו שם שכונה בעיר אחרת ('מרכז העיר') — לא מערבבים
        nbrs = [r for r in ok if nb and r.get("nb") == nb and not _same_street(r, subject)
                and (not ck or not r.get("city") or city_key(r["city"]) == ck)]
    h = subject.get("house")
    street.sort(key=lambda r: (abs(r["house"] - h) if (h is not None and r.get("house") is not None) else 9999,
                               -_dt.date.fromisoformat(r["deal_date"]).toordinal()))
    nbrs.sort(key=lambda r: r["deal_date"], reverse=True)
    # [13/11] אייל (עפרה חזה 18): עסקה שלנו מהשנה האחרונה נכנסת לפני האחרות — ברחוב לפני הרחוב, בשכונה לפני השכונה
    ours_since = (today - _dt.timedelta(days=OURS_FIRST_DAYS)).isoformat()
    _first = lambda r: 0 if (r.get("ours") and r["deal_date"] >= ours_since) else 1
    street.sort(key=_first)
    nbrs.sort(key=_first)
    sqm = subject.get("sqm")

    def pick(tol, size_tol=SIZE_TOL):
        # [22/11] אייל (הברוש, תיק דורין): ברחוב — עד חדר הפרש כבר בסבב הראשון, לפני השכונה בחדרים מדויקים
        cands = ([r for r in street if _rooms_ok(r, subject["rooms"], max(tol, STREET_ROOMS_TOL))]
                 + [r for r in nbrs if _rooms_ok(r, subject["rooms"], tol)])
        rows = []
        for r in cands:
            c = {"street": r.get("street") or r.get("project") or "", "house": r.get("house"), "date": r["deal_date"],
                 "rooms": r.get("rooms"), "sqm": r.get("sqm"), "floor": r.get("floor") or "", "price": r["price"],
                 "ppm": r.get("ppm"), "ours": bool(r.get("ours")), "used": False, "reason": ""}
            if sqm and (not r.get("sqm") or abs(r["sqm"] - sqm) > size_tol * sqm):
                c["reason"] = "גדולה/קטנה מדי"
            rows.append(c)
        val = (lambda c: c["ppm"]) if sqm else (lambda c: c["price"])
        while True:
            chosen = [c for c in rows if not c["reason"] and val(c)][:MAX_COMPS]
            if len(chosen) < MIN_COMPS:
                return rows, chosen
            med = _median([val(c) for c in chosen])
            far = [c for c in chosen if abs(val(c) - med) > OUTLIER * med]
            if not far:
                return rows, chosen
            for c in far:
                c["reason"] = "חריג"

    rows, chosen = pick(0.5)
    if len(chosen) < MIN_COMPS:
        rows, chosen = pick(1.0)
    for tol in (0.5, 1.0):   # [11/11] עדיין חסר — שטח ±30%
        if len(chosen) >= MIN_COMPS or not sqm:
            break
        rows, chosen = pick(tol, SIZE_TOL_WIDE)
    if len(chosen) < MIN_COMPS:
        return None
    for c in chosen:
        c["used"] = True
    for c in rows:   # מעבר ל-7 הקרובות — לא נפסלו, פשוט לא נדרשו
        c["extra"] = (not c["used"] and not c["reason"])
    if sqm:
        q1, q3 = _quart([c["ppm"] for c in chosen])
        rng, prng, basis = [_round10k(q1 * sqm), _round10k(q3 * sqm)], [int(round(q1)), int(round(q3))], "sqm"
    else:
        q1, q3 = _quart([c["price"] for c in chosen])
        rng, prng, basis = [_round10k(q1), _round10k(q3)], [], "price"
    # המספרים לבעל הנכס: כל העסקאות ברחוב באותו סוג ומספר חדרים בדיוק; פחות מ-3 → השכונה
    exact = lambda rs: [r for r in rs if _rooms_ok(r, subject["rooms"], 0.0)]
    s_cnt = exact(street)
    level = "street"
    if len(s_cnt) < 3:
        s_cnt, level = exact(street + nbrs), ("city" if city_wide else "neighborhood")
    pp = [r["ppm"] for r in s_cnt if r.get("ppm")]
    comp_l, seen = [], set()
    for x in listings or []:
        if x.get("delisted") or "שכ" in str(x.get("deal") or "") or str(x.get("key") or "") == subject.get("key"):
            continue
        st, hs, _c = _split_street_house(x.get("address"))
        if not _same_street({"street": canon_street(st, {subject["street"]}), "city": x.get("city")}, subject):
            continue
        if ptype_key(x.get("type")) != pk or not _rooms_ok({"rooms": _rooms(x.get("rooms"))}, subject["rooms"], 1.0):
            continue
        sig = (hs, _rooms(x.get("rooms")), _int(x.get("sqm")), _int(x.get("price")))
        if sig in seen:
            continue
        seen.add(sig)
        comp_l.append({"source": x.get("source") or "", "street": subject["street"], "house": hs,
                       "rooms": _rooms(x.get("rooms")), "sqm": _int(x.get("sqm")), "price": _int(x.get("price"))})
    up = sorted(str(r.get("uploaded_at") or "")[:10] for r in deals or []
                if r.get("uploaded_at") and (r.get("nb") == nb or _same_street(r, subject)))
    return {"title": "כמה שווה הנכס שלך",
            "subject": {k: subject.get(k) for k in ("street", "house", "city", "rooms", "sqm", "ptype")},
            "level": level, "street_count": len(s_cnt), "since_year": since.year,
            "ppm_median": int(round(_median(pp) / 100.0)) * 100 if pp else 0,
            "competing": len(comp_l), "range": rng, "ppm_range": prng, "basis": basis, "n_used": len(chosen),
            "comps": rows[:SHOW_COMPS], "listings": comp_l, "data_as_of": up[-1] if up else ""}


FALLBACK_TEXT = {"nosqm": "לפי מספר החדרים, בלי התאמת שטח — אין מספיק עסקאות בגודל דומה",
                 "type": "לפי דירות רגילות באותו מספר חדרים — אין מספיק עסקאות מאותו סוג",
                 "city": "לפי כל העיר — אין מספיק עסקאות דומות בשכונה",
                 "city_type": "לפי דירות רגילות בכל העיר — אין מספיק עסקאות דומות בשכונה"}


def cma_auto(subject, deals, listings, today):
    """[13/11] אייל: 'שהמערכת תרוץ אוטומטית' — קודם החישוב המדויק; אין מספיק → מרחיבים בשלבים:
    בלי שטח → דירות רגילות → כל העיר. התוצאה מסומנת fallback + fallback_text. כלום בכלל → None."""
    res = cma_compute(subject, deals, listings, today)
    if res:
        return res
    reg = ptype_key(subject.get("ptype")) != ptype_key("דירה")
    steps = [("nosqm", dict(subject, sqm=None), False)]
    if reg:
        steps.append(("type", dict(subject, sqm=None, ptype="דירה"), False))
    steps.append(("city", dict(subject, sqm=None), True))
    if reg:
        steps.append(("city_type", dict(subject, sqm=None, ptype="דירה"), True))
    for key, subj, wide in steps:
        if key == "nosqm" and not subject.get("sqm"):
            continue
        res = cma_compute(subj, deals, listings, today, city_wide=wide)
        if res:
            res["fallback"], res["fallback_text"] = key, FALLBACK_TEXT[key]
            res["subject"] = dict(res["subject"], sqm=subject.get("sqm"), ptype=subject.get("ptype"))
            return res
    return None


# ── משימה 3: cma_block (הוק התיק), ראוטים ומסך "ניתוח שוק" ──
STALE_DAYS = 45


def _today_il():
    try:
        from zoneinfo import ZoneInfo
        return _dt.datetime.now(ZoneInfo("Asia/Jerusalem")).date()
    except Exception:
        return _dt.date.today()


def _known_streets(G, dh):
    known = set()
    for r in dh or []:
        st = _split_street_house(r.get("street"))[0]
        if st:
            known.add(st)
    try:
        rows, _l = G["_office_rows_for"]("")
        for r in rows or []:
            st = _split_street_house(r.get("כתובת"))[0]
            if st:
                known.add(st)
    except Exception:
        pass
    try:
        for r in G["fetch_newborn"]() or []:
            st = _split_street_house(r.get("רחוב1") or r.get("רחוב"))[0]
            if st:
                known.add(st)
    except Exception:
        pass
    return known


def _listings(G):
    """מודעות פעילות (משרד/שת"פ/נכס נולד) באותו מבנה של מודול הנכסים ב-CRM."""
    import effie_v2
    office = []
    try:
        rows, lbl = G["_office_rows_for"]("")
        office = [dict(r, **{"סוג עסקה": lbl}) if lbl and not r.get("סוג עסקה") else r for r in rows or []]
    except Exception:
        pass
    f = lambda k, d=None: G.get(k) or d
    h = {"nb_ep": f("_newborn_created_epoch", lambda r: 0), "nb_pkey": f("_nb_price_key", lambda r: ""),
         "nb_office": f("_nb_as_office_row", lambda r: {}),
         "excl_ep": lambda r: (f("_excl_epoch", lambda x: 0))(r.get("first_seen") or r.get("received_at") or ""),
         "excl_pkey": f("_excl_price_key", lambda r: ""), "prop_ep": f("_prop_epoch", lambda r: 0),
         "prop_pkey": f("_prop_price_key", lambda r: ""), "agent_name": lambda n: n or ""}
    recs = effie_v2.crm_props_records(G["fetch_newborn"]() or [], G["fetch_external_exclusives"]() or [], office,
                                      {}, 0, h)
    return [r for r in recs if not r.get("delisted") and "שכ" not in str(r.get("deal") or "")
            and "מסחר" not in str(r.get("deal") or "")]


def _inputs(G):
    today = _today_il()
    since = today.replace(year=today.year - YEARS - 1).isoformat()
    sb = G["_sbdb"]
    market = sb.market_all(since) or []
    dh = []
    try:
        dh = G["_deal_history_linked"]() or []
    except Exception:
        dh = []
    known = _known_streets(G, dh) | {r.get("street") for r in market if r.get("street")}
    # אותה עסקה בקבצים שונים (כתובת בקובץ אחד, שם פרויקט באחר) — הניקוי חוזר על כל המאגר
    market = [dict(r) for r in market]
    for r in market:
        r["nb"] = nb_canon(r.get("nb"), r.get("city"))
    market = mark_near_dups(mark_dup_projects(market))
    deals = link_ours(market, ours_rows(dh, known))
    try:
        listings = _listings(G)
    except Exception:
        listings = []
    return deals, listings, known


def _cached_inputs(G):
    swr = G.get("_swr")
    return swr("cma:in", 600, lambda: _inputs(G)) if swr else _inputs(G)


def ingest_bot(G, address, deals):
    """תשובת בוט מדלן → מאגר העסקאות (market_deals), ואיפוס המטמון כדי שהחישוב יראה אותה מיד."""
    sb = G["_sbdb"]
    stored = sb.market_all("1900-01-01") or []
    try:
        dh = G["_deal_history_linked"]() or []
    except Exception:
        dh = []
    known = _known_streets(G, dh) | {r.get("street") for r in stored if r.get("street")}
    rows, st = bot_rows(deals, address, known, stored)
    if rows:
        sb.market_upsert(rows)
    clear_cache(G)
    return st


def ingest_yad2(G, deals):
    """[13/11] עסקאות 'נמכרו באזור' מהסורק (נכס נולד) → מאגר העסקאות, ואיפוס המטמון."""
    sb = G["_sbdb"]
    try:
        dh = G["_deal_history_linked"]() or []
    except Exception:
        dh = []
    today = _today_il()   # אותו חלון של market_all ב-_inputs: YEARS+1 שנים אחורה
    since = today.replace(year=today.year - YEARS - 1, day=min(today.day, 28)).isoformat()
    rows, st = yad2_rows(deals, _known_streets(G, dh), since=since)
    if rows:
        sb.market_upsert(rows)
        clear_cache(G)
    return st


def clear_cache(G):
    try:
        G["_cache_clear"]("cma:in")
    except Exception:
        pass


def strip_addresses(res):
    """הגרסה שנשמרת בצילום התיק (ב-DB) ומוצגת לבעל הנכס.
    אייל 10/11: בעל הנכס רואה את רשימת העסקאות — לכן לעסקאות נשארים רחוב ומספר בית (כתובת ציבורית של עסקה,
    בלי מספר דירה). מה שיוצא: מספר הבית של הנכס עצמו, ומספרי הבית של המודעות המתחרות (דירות של אנשים
    שעוד מוכרים) — שם רק 'ברחוב שלך' או 'בשכונה'."""
    if not res:
        return res
    out = {k: v for k, v in res.items() if k not in ("subject", "comps", "listings")}
    subj = res.get("subject") or {}
    out["subject"] = {k: v for k, v in subj.items() if k != "house"}
    out["comps"] = [dict(c) for c in res.get("comps") or []]
    out["listings"] = [dict({k: v for k, v in x.items() if k not in ("street", "house")},
                            same_street=bool(x.get("street")) and x.get("street") == subj.get("street"))
                       for x in res.get("listings") or []]
    # [15/11] לסוכן בלבד, עד שהוא בוחר מה נכנס לתיק — הכתובת של כל מודעה מתחרה. נמחק בבחירה (apply_pick)
    out["_lst_addr"] = [("%s %s" % (x.get("street") or "", x.get("house") if x.get("house") is not None else "")).strip()
                        for x in res.get("listings") or []]
    return out


PICK_MAX_COMPS = MAX_COMPS   # [15/11] כמה עסקאות הסוכן יכול להכניס לתיק (עמוד העסקאות מכיל 7)
PICK_MAX_LISTINGS = 3        # מתחרות — כמה שנכנסות בעמוד


def apply_pick(c, comp_idx, list_idx):
    """[15/11] אייל: הסוכן בוחר אילו עסקאות ומודעות מתחרות נכנסות לתיק, והטווח מחושב מחדש רק מהעסקאות שבחר
    (גם עסקה שאפי סימנה כחריגה). מחזיר (cma חדש, '') או (None, סיבה): few / many / many_listings."""
    rows = [dict(x) for x in (c or {}).get("comps") or []]
    lst = list((c or {}).get("listings") or [])
    ci = sorted({int(i) for i in comp_idx or [] if 0 <= int(i) < len(rows)})
    li = sorted({int(i) for i in list_idx or [] if 0 <= int(i) < len(lst)})
    if len(ci) > PICK_MAX_COMPS:
        return None, "many"
    if len(li) > PICK_MAX_LISTINGS:
        return None, "many_listings"
    sqm = ((c or {}).get("subject") or {}).get("sqm")
    basis = "sqm" if (c.get("basis") == "sqm" and sqm) else "price"
    for i, r in enumerate(rows):
        r["used"] = i in ci
        r["extra"] = False
    chosen = [rows[i] for i in ci]
    vals = [r.get("ppm") if basis == "sqm" else r.get("price") for r in chosen]
    vals = [float(v) for v in vals if v]
    if len(vals) < MIN_COMPS:
        return None, "few"
    q1, q3 = _quart(vals)
    out = {k: v for k, v in c.items() if k != "_lst_addr"}
    if basis == "sqm":
        out.update(range=[_round10k(q1 * float(sqm)), _round10k(q3 * float(sqm))], ppm_range=[int(round(q1)), int(round(q3))])
    else:
        out.update(range=[_round10k(q1), _round10k(q3)], ppm_range=[])
    # סדר העמוד: לפי הקרבה לבית (הסדר של אפי), הנבחרות קודם
    out["comps"] = [r for r in rows if r["used"]] + [r for r in rows if not r["used"]]
    out["listings"] = [lst[i] for i in li]
    out.update(basis=basis, n_used=len(chosen), competing=len(li), picked=True)
    return out, ""


def cma_block(G, listing):
    """הוק תיק הפרזנטציה: פרטי הנכס → נתוני עמודי ה-CMA (strip_addresses), או None.
    אין מספיק עסקאות → מבקשים מבוט מדלן ברקע (פעם בשבוע לכתובת), כדי שבבנייה הבאה של התיק יהיה עמוד."""
    res = cma_full(G, listing)
    if res is None or res.get("fallback"):   # בלי חישוב מדויק — הבוט מביא עסקאות לפעם הבאה, התיק לא מחכה
        ask_bot_async(G, listing)
    return strip_addresses(res)


def bot_address(subj):
    """הכתובת שנשלחת לבוט מדלן (רחוב מספר, עיר)."""
    return (subj["street"] + (" %d" % subj["house"] if subj.get("house") is not None else "")
            + (", " + subj["city"] if subj.get("city") else ""))


def ask_bot_async(G, listing):
    subj = subject_from_listing(listing or {})
    if not subj:
        logging.getLogger("cma").info("cma: no subject (street/rooms missing) — bot not asked")
        return False
    addr = bot_address(subj)

    def run():
        try:
            import cma_bot
            r = cma_bot.request_bot(G, addr, "תיק פרזנטציה")
            logging.getLogger("cma").info("cma ask bot: %s -> %s", addr, {k: r.get(k) for k in ("ok", "reason", "reused", "status")})
        except Exception as e:
            lg = G.get("log") or logging.getLogger("cma")
            if lg:
                lg.warning(f"cma ask bot: {e}")
    if G.get("_cma_bot_sync"):
        run()
    else:
        import threading
        threading.Thread(target=run, daemon=True, name="cma-ask-bot").start()
    return True


def cma_full(G, listing):
    """פרטי הנכס → cma_compute המלא (עם כתובות — לתצוגה לסוכן בלבד), או None. כשל → None + אזהרה בלוג."""
    try:
        subj = subject_from_listing(listing or {})
        if not subj:
            return None
        deals, listings, known = _cached_inputs(G)
        subj["street"] = canon_street(subj["street"], known)
        return cma_auto(subj, deals, listings, _today_il())
    except Exception as e:
        lg = G.get("log") or logging.getLogger("cma")
        if lg:
            lg.warning(f"cma_block: {e}")
        return None


def register(app, G):
    from flask import jsonify, request

    def _owner(s):
        return bool(s) and (s.get("dev") or bool(G["_is_dev"](s.get("phone", ""))))

    def _act(s, action, detail):
        try:
            G["_log_activity"](s.get("name", ""), s.get("role", ""), s.get("phone", ""), action, detail)
        except Exception:
            pass

    @app.route("/v2/api/cma/upload", methods=["POST"])
    def cma_upload():
        s = G["_web_auth"]()
        if not s:
            return jsonify({"ok": False, "reason": "auth"}), 401
        if not _owner(s):
            return jsonify({"ok": False, "reason": "forbidden"}), 403
        import base64
        b = request.get_json(silent=True) or {}
        nb = _norm(b.get("nb"))[:60]
        if not nb:
            return jsonify({"ok": False, "reason": "nb"})
        try:
            raw = base64.b64decode(str(b.get("data") or "").split(",")[-1] or b"")
        except Exception:
            raw = b""
        if not raw:
            return jsonify({"ok": False, "reason": "no_file"})
        try:
            import effie_v2
            table = effie_v2.ibs_parse_table(str(b.get("name") or "t.xlsx"), raw)
        except Exception:
            return jsonify({"ok": False, "reason": "headers"})
        try:
            dh = G["_deal_history_linked"]() or []
        except Exception:
            dh = []
        known = _known_streets(G, dh)
        try:   # רחובות שכבר במאגר — כדי ש'בגין מנחם' בקובץ חדש יקבל את אותו שם ואותו מפתח
            known |= {r.get("street") for r in G["_sbdb"].market_all("1900-01-01") or [] if r.get("street")}
        except Exception:
            pass
        try:
            rows, st = madlan_rows(table, nb, str(b.get("name") or ""), known)
        except ValueError:
            return jsonify({"ok": False, "reason": "headers"})
        try:
            G["_sbdb"].market_upsert(rows)
        except Exception as e:
            lg = G.get("log") or logging.getLogger("cma")
            if lg:
                lg.error(f"cma upload save: {e}")
            return jsonify({"ok": False, "reason": "save"})
        clear_cache(G)
        _act(s, "עסקאות ממדלן — העלאה", "%s · %d עסקאות" % (nb, st["n"]))
        return jsonify({"ok": True, "stats": st})

    @app.route("/v2/api/cma/files", methods=["GET"])
    def cma_files():
        s = G["_web_auth"]()
        if not s:
            return jsonify({"ok": False, "reason": "auth"}), 401
        if not _owner(s):
            return jsonify({"ok": False, "reason": "forbidden"}), 403
        files = G["_sbdb"].market_files() or []
        lim = (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=STALE_DAYS)).isoformat()
        return jsonify({"ok": True, "files": files,
                        "stale": [f["nb"] for f in files if str(f.get("last_upload") or "") < lim]})

    @app.route("/v2/api/cma/view", methods=["GET"])
    def cma_view():
        s = G["_web_auth"]()
        if not s:
            return jsonify({"ok": False, "reason": "auth"}), 401
        a = request.args
        res = cma_full(G, {"street": a.get("street", ""), "house": a.get("house", ""), "city": a.get("city", ""),
                            "rooms": a.get("rooms", ""), "sqm": a.get("sqm", ""), "ptype": a.get("ptype", "")})
        try:
            import cma_bot
            bot = cma_bot.bot_enabled()
        except Exception:
            bot = False
        return jsonify({"ok": True, "cma": res, "reason": "" if res else "few", "bot": bot})


V2_CMA_HTML = r'''<!DOCTYPE html><html dir="rtl" lang="he"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>ניתוח שוק</title>
<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<style>
:root{--cream:#F2EFE7;--navy:#1E3A5F;--navy0:#0E1D33;--navy2:#2C4C77;--blue:#2E6BD6;--gold:#C29435;--gold2:#E4C56B;
  --goldtxt:#7A5E1C;--ink:#14192B;--mut:#5B6472;--mut2:#6B7280;--line:#E6E1D6;--shadow:0 6px 20px rgba(30,58,95,.06)}
*{margin:0;padding:0;box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{font-family:'Heebo',sans-serif;background:var(--cream);color:var(--ink);min-height:100dvh}
button,input,select{font-family:inherit;font-size:16px}
.hero{background:linear-gradient(160deg,var(--navy0),var(--navy2));color:#fff;padding:calc(env(safe-area-inset-top,0px) + 12px) 16px 18px;border-radius:0 0 26px 26px}
.top{display:flex;align-items:center;gap:10px}
.back{width:44px;height:44px;border-radius:50%;background:rgba(255,255,255,.12);display:flex;align-items:center;justify-content:center;color:#fff;text-decoration:none;font-size:20px}
h1{font-size:21px;font-weight:800}.sub{font-size:12.5px;opacity:.8}
.wrap{max-width:720px;margin:0 auto;padding:14px 16px 40px}
.card{background:#fff;border-radius:22px;box-shadow:var(--shadow);padding:16px;margin-bottom:12px}
.f{display:grid;grid-template-columns:2fr 1fr;gap:8px}.f3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;margin-top:8px}
label{font-size:12px;color:var(--mut);display:block;margin-bottom:3px}
input,select{width:100%;min-height:44px;border:1.5px solid var(--line);border-radius:12px;padding:0 10px;background:#fff}
.go{margin-top:12px;width:100%;min-height:48px;border:0;border-radius:14px;background:var(--blue);color:#fff;font-weight:800}
.sec{margin-top:10px;width:100%;min-height:44px;border:1.5px solid #D9DEE6;border-radius:14px;background:#fff;color:var(--navy,#1E3A5F);font-weight:700}
.sec:disabled{opacity:.55}
.kick{font-size:12px;color:var(--goldtxt);font-weight:700}
.big{font-size:30px;font-weight:800;color:var(--navy)}.lbl{font-size:12.5px;color:var(--mut)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.rng{background:linear-gradient(135deg,var(--gold),var(--gold2));color:#231700;border-radius:20px;padding:16px;text-align:center;margin-bottom:12px}
.rng .big{color:#231700;font-size:clamp(20px,6.4vw,30px);white-space:nowrap}
.cr{display:grid;grid-template-columns:1fr auto;gap:2px 8px;padding:9px 0;border-bottom:1px solid #F1EDE3;font-size:13.5px}
.cr:last-child{border:0}.cr b{font-variant-numeric:tabular-nums}.cr .m{grid-column:1/-1;font-size:12px;color:var(--mut2)}
.cr.ex{color:#6B7280}.cr.out{color:#A7ADB7}.cr.out .a,.cr.out b{text-decoration:line-through}
.chip{font-size:11px;font-weight:700;border-radius:8px;padding:1px 7px;margin-inline-start:5px}
.ours{background:#FBF4E2;color:var(--goldtxt)}.why{background:#F1F1F1;color:var(--mut2)}
.empty{text-align:center;padding:26px 10px}.dot{width:56px;height:56px;border-radius:50%;background:linear-gradient(135deg,var(--gold),var(--gold2));margin:0 auto 10px;display:grid;place-items:center;color:#231700;font-size:24px;font-weight:800}
.h{font-size:14px;font-weight:800;color:var(--navy);margin-bottom:4px}
.lst{border:1.5px solid var(--gold2)}.lst .ad{font-size:18px;font-weight:800;color:var(--navy);margin-top:2px}
.lst .pr{font-size:24px;font-weight:800;color:var(--navy);font-variant-numeric:tabular-nums;margin-top:4px}
.tags{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}.tag{font-size:13px;font-weight:700;background:#F7F5EE;color:var(--navy);border-radius:10px;padding:5px 10px}
.pk{display:flex;align-items:flex-start;gap:10px;padding:10px 0;border-bottom:1px solid #F1EDE3;cursor:pointer;min-height:44px}
.pk:last-child{border:0}.pk .bx{width:26px;height:26px;border-radius:8px;border:2px solid #C9CFD8;flex-shrink:0;display:grid;place-items:center;margin-top:1px;background:#fff}
.pk.on .bx{background:var(--blue);border-color:var(--blue)}.pk .tx{flex:1;min-width:0;font-size:13.5px}
.pk .tx .m{font-size:12px;color:var(--mut2);margin-top:2px}.pk b{font-variant-numeric:tabular-nums;font-size:14px}
.pk:not(.on) .tx,.pk:not(.on) b{color:#8A909B}
.bar{position:sticky;bottom:0;background:var(--cream);padding:10px 0 calc(env(safe-area-inset-bottom,0px) + 12px)}
.bar .go{margin-top:0}.bar .go:disabled{opacity:.5}.bar .lbl{text-align:center;margin-top:6px;min-height:16px}
</style></head><body>
<div class="hero"><div class="top"><a class="back" href="/v2/home" aria-label="חזרה">&#8250;</a>
<div><h1>ניתוח שוק</h1><div class="sub">טווח מחיר מעסקאות אמיתיות ב-3 השנים האחרונות</div></div></div></div>
<div class="wrap">
<div id="lst"></div>
<div class="card" id="form">
 <div class="f"><div><label for="st">רחוב</label><input id="st" autocomplete="off"></div>
  <div><label for="hs">מספר בית</label><input id="hs" inputmode="numeric"></div></div>
 <div style="margin-top:8px"><label for="ct">עיר</label><input id="ct" value="קרית מוצקין"></div>
 <div class="f3"><div><label for="rm">חדרים</label><input id="rm" inputmode="decimal"></div>
  <div><label for="sq">מ"ר (רשות)</label><input id="sq" inputmode="numeric"></div>
  <div><label for="pt">סוג</label><select id="pt"><option>דירה</option><option>דירת גן</option><option>פנטהאוז</option><option>דופלקס</option><option>קוטג'</option></select></div></div>
 <button class="go" onclick="run()">חשב</button>
</div>
<div id="res"></div>
</div>
<script>
var TOK = null; try{ TOK = localStorage.getItem('fbTok'); }catch(e){}
function el(i){ return document.getElementById(i); }
// CMA-FN-START
function cmaEsc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
function cmaFmt(n){ if (n == null || n === '') return ''; return String(Math.round(Number(n))).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
function cmaDate(iso){ var p = String(iso || '').split('-'); return p.length === 3 ? p[2] + '/' + p[1] + '/' + p[0] : ''; }
function cmaRow(c){
  var addr = cmaEsc(c.street) + (c.house != null ? ' ' + cmaEsc(c.house) : '');
  var meta = [cmaDate(c.date), c.rooms != null ? cmaEsc(c.rooms) + ' חד׳' : '', c.sqm ? cmaEsc(c.sqm) + ' מ"ר' : '',
              c.floor !== '' && c.floor != null ? 'קומה ' + cmaEsc(c.floor) : '', c.ppm ? cmaFmt(c.ppm) + ' ₪ למ"ר' : ''].filter(Boolean).join(' · ');
  return '<div class="cr' + (c.used ? '' : (c.extra ? ' ex' : ' out')) + '"><span class="a">' + addr +
    (c.ours ? '<span class="chip ours">עסקה שלנו</span>' : '') +
    (!c.used && c.reason ? '<span class="chip why">' + cmaEsc(c.reason) + '</span>' : '') +
    '</span><b>' + cmaFmt(c.price) + '</b><span class="m">' + meta + '</span></div>';
}
function cmaResult(j){
  var m = j && j.cma;
  if (!m) return '<div class="card empty"><div class="dot">?</div><div class="h">אין מספיק עסקאות דומות</div>' +
    '<div class="lbl">עסקאות האזור נאספות אוטומטית מיד2 עם כל מודעה חדשה — נסה שוב בעוד כמה ימים.</div></div>';
  var where = m.level === 'street' ? 'ב' + cmaEsc(m.subject.street) : (m.level === 'city' ? 'בעיר' : 'בשכונה');
  var h = (m.fallback_text ? '<div class="card lbl" style="border:1.5px solid var(--gold2)"><b style="color:var(--goldtxt)">חישוב מורחב: </b>' +
    cmaEsc(m.fallback_text) + '</div>' : '') + '<div class="rng"><div class="lbl" style="color:#231700">טווח מומלץ</div><div class="big">' +
    cmaFmt(m.range[0]) + ' – ' + cmaFmt(m.range[1]) + ' ₪</div><div class="lbl" style="color:#231700">' +
    (m.basis === 'sqm' ? cmaFmt(m.ppm_range[0]) + '–' + cmaFmt(m.ppm_range[1]) + ' ₪ למ"ר · ' : 'בלי שטח — לפי מחיר עסקאות בלבד · ') +
    'מבוסס על ' + m.n_used + ' עסקאות</div></div>';
  h += '<div class="card"><div class="kick">מה בעל הנכס רואה בתיק</div><div class="grid2" style="margin-top:8px">' +
    '<div><div class="big">' + m.street_count + '</div><div class="lbl">דירות ' + cmaEsc(m.subject.rooms) + ' חדרים נמכרו ' + where + ' מאז ' + m.since_year + '</div></div>' +
    '<div><div class="big">' + cmaFmt(m.ppm_median) + '</div><div class="lbl">מחיר ממוצע למ"ר</div></div>' +
    '<div><div class="big">' + m.competing + '</div><div class="lbl">דירות דומות מתחרות עכשיו</div></div></div></div>';
  h += '<div class="card"><div class="h">העסקאות — לפי הקרבה לבית</div>' + (m.comps || []).map(cmaRow).join('') + '</div>';
  if ((m.listings || []).length) h += '<div class="card"><div class="h">מתחרות עכשיו</div>' + m.listings.map(function(x){
    return '<div class="cr"><span class="a">' + cmaEsc(x.street) + (x.house != null ? ' ' + cmaEsc(x.house) : '') + ' · ' + cmaEsc(x.source) +
      '</span><b>' + cmaFmt(x.price) + '</b><span class="m">' + [x.rooms != null ? cmaEsc(x.rooms) + ' חד׳' : '', x.sqm ? cmaEsc(x.sqm) + ' מ"ר' : ''].filter(Boolean).join(' · ') + '</span></div>';
  }).join('') + '</div>';
  if (m.data_as_of) h += '<div class="lbl" style="text-align:center">נתוני עסקאות מעודכנים ל-' + cmaDate(m.data_as_of) + '</div>';
  return h;
}
// CMA-FN-END
function run(){
  var q = ['street=' + encodeURIComponent(el('st').value.trim()), 'house=' + encodeURIComponent(el('hs').value.trim()),
           'city=' + encodeURIComponent(el('ct').value.trim()), 'rooms=' + encodeURIComponent(el('rm').value.trim()),
           'sqm=' + encodeURIComponent(el('sq').value.trim()), 'ptype=' + encodeURIComponent(el('pt').value)].join('&');
  el('res').innerHTML = '<div class="card lbl">מחשב…</div>';
  fetch('/v2/api/cma/view?' + q, {headers: {'X-Auth-Token': TOK}}).then(function(r){
    if (r.status === 401){ location.replace('/v2'); return null; } return r.json();
  }).then(function(j){ if (j){ el('res').innerHTML = cmaResult(j) + (j.bot ? botCard() : ''); if (j.bot) botShow(); } })
    .catch(function(){ el('res').innerHTML = '<div class="card lbl">שגיאת רשת — נסה שוב</div>'; });
}
// [15/11] פרטי המודעה בראש המסך — מול העיניים להשוואה
function lstCard(L){
  if (!L || !L.address) return '';
  var pr = parseInt(String(L.price || '').replace(/\D/g, ''), 10) || 0, sq = parseInt(L.sqm, 10) || 0;
  var tags = [L.rooms ? cmaEsc(L.rooms) + ' חדרים' : '', sq ? sq + ' מ"ר' : '', L.ptype ? cmaEsc(L.ptype) : '',
              pr && sq ? cmaFmt(pr / sq) + ' ₪ למ"ר' : ''].filter(Boolean);
  return '<div class="card lst"><div class="kick">המודעה' + (L.owner ? ' · ' + cmaEsc(L.owner) : '') + '</div>' +
    '<div class="ad">' + cmaEsc(L.address) + (L.city ? ', ' + cmaEsc(L.city) : '') + '</div>' +
    (pr ? '<div class="pr">' + cmaFmt(pr) + ' ₪</div>' : '<div class="lbl">אין מחיר מבוקש</div>') +
    (tags.length ? '<div class="tags">' + tags.map(function(t){ return '<span class="tag">' + t + '</span>'; }).join('') + '</div>' : '') + '</div>';
}
// ── [15/11] תיק פרזנטציה: הסוכן בוחר עסקאות ומתחרות, ואז מפיק (בלי אישור של אייל) ──
var PK = null;
function pkQ(v, p){ var n = v.length, pos = (n - 1) * p, lo = Math.floor(pos); return lo + 1 < n ? v[lo] + (v[lo + 1] - v[lo]) * (pos - lo) : v[lo]; }
function pkRange(){
  var m = PK.cma, sq = Number((m.subject || {}).sqm) || 0, bySqm = m.basis === 'sqm' && sq;
  var v = PK.comps.map(function(i){ var c = m.comps[i]; return Number(bySqm ? c.ppm : c.price) || 0; })
    .filter(function(x){ return x > 0; }).sort(function(a, b){ return a - b; });
  if (v.length < PK.min) return null;
  var q1 = pkQ(v, .25), q3 = pkQ(v, .75), r = function(x){ return Math.round(x / 10000) * 10000; };
  return bySqm ? [r(q1 * sq), r(q3 * sq), Math.round(q1), Math.round(q3)] : [r(q1), r(q3)];
}
function pkRow(on, onclick, addr, chips, meta, price){
  return '<div class="pk' + (on ? ' on' : '') + '" role="checkbox" aria-checked="' + on + '" tabindex="0" onclick="' + onclick + '">' +
    '<span class="bx">' + (on ? '<svg width="14" height="14" viewBox="0 0 14 14"><path d="M3 7.5l2.6 2.5L11 4" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>' : '') + '</span>' +
    '<span class="tx">' + addr + chips + '<div class="m">' + meta + '</div></span><b>' + price + '</b></div>';
}
function pkRender(){
  var m = PK.cma, h = lstCard(PK.listing);
  if (!m){
    h += '<div class="card empty"><div class="dot">?</div><div class="h">אין מספיק עסקאות לניתוח שוק</div>' +
      '<div class="lbl">התיק ייצא בלי עמודי ניתוח השוק.</div></div>';
  } else {
    var rg = pkRange();
    h += (m.fallback_text ? '<div class="card lbl" style="border:1.5px solid var(--gold2)"><b style="color:var(--goldtxt)">חישוב מורחב: </b>' + cmaEsc(m.fallback_text) + '</div>' : '') +
      '<div class="rng"><div class="lbl" style="color:#231700">טווח מומלץ לפי מה שבחרת</div><div class="big">' +
      (rg ? cmaFmt(rg[0]) + ' – ' + cmaFmt(rg[1]) + ' ₪' : '—') + '</div><div class="lbl" style="color:#231700">' +
      (rg ? (rg.length > 2 ? cmaFmt(rg[2]) + '–' + cmaFmt(rg[3]) + ' ₪ למ"ר · ' : '') + 'מבוסס על ' + PK.comps.length + ' עסקאות'
          : 'צריך לפחות ' + PK.min + ' עסקאות' + (m.basis === 'sqm' ? ' עם שטח' : '')) + '</div></div>';
    h += '<div class="card"><div class="h">נמכרו — מה נכנס לתיק</div><div class="lbl" style="margin-bottom:4px">עד ' + PK.maxC +
      ' עסקאות. בעל הנכס רואה אותן ברשימה, והטווח מחושב רק מהן.</div>' + (m.comps || []).map(function(c, i){
        var on = PK.comps.indexOf(i) >= 0;
        var meta = [cmaDate(c.date), c.rooms != null ? cmaEsc(c.rooms) + ' חד׳' : '', c.sqm ? cmaEsc(c.sqm) + ' מ"ר' : '',
                    c.floor !== '' && c.floor != null ? 'קומה ' + cmaEsc(c.floor) : '', c.ppm ? cmaFmt(c.ppm) + ' ₪ למ"ר' : ''].filter(Boolean).join(' · ');
        return pkRow(on, 'pkC(' + i + ')', cmaEsc(c.street) + (c.house != null ? ' ' + cmaEsc(c.house) : ''),
          (c.ours ? '<span class="chip ours">עסקה שלנו</span>' : '') + (c.reason ? '<span class="chip why">' + cmaEsc(c.reason) + '</span>' : ''),
          meta, cmaFmt(c.price));
      }).join('') + '</div>';
    if ((m.listings || []).length) h += '<div class="card"><div class="h">מתחרות בך — מה נכנס לתיק</div><div class="lbl" style="margin-bottom:4px">עד ' +
      PK.maxL + '. בעל הנכס רואה אותן בלי מספר בית.</div>' + m.listings.map(function(x, i){
        return pkRow(PK.lst.indexOf(i) >= 0, 'pkL(' + i + ')', cmaEsc(x.addr || x.street || 'ברחוב') + (x.source ? ' · ' + cmaEsc(x.source) : ''), '',
          [x.rooms != null ? cmaEsc(x.rooms) + ' חד׳' : '', x.sqm ? cmaEsc(x.sqm) + ' מ"ר' : ''].filter(Boolean).join(' · '), cmaFmt(x.price));
      }).join('') + '</div>';
  }
  var ok = !m || !!pkRange();
  h += '<div class="bar"><button class="go" id="pkGo" onclick="pkGo()"' + (ok ? '' : ' disabled') + '>הפק את התיק' +
    (m ? ' · ' + PK.comps.length + ' עסקאות · ' + PK.lst.length + ' מתחרות' : '') + '</button><div class="lbl" id="pkMsg">' + cmaEsc(PK.msg || '') + '</div></div>';
  el('res').innerHTML = h;
}
function pkC(i){
  var k = PK.comps.indexOf(i);
  if (k >= 0) PK.comps.splice(k, 1);
  else if (PK.comps.length >= PK.maxC){ PK.msg = 'אפשר עד ' + PK.maxC + ' עסקאות — הורד אחת קודם'; pkRender(); return; }
  else PK.comps.push(i);
  PK.msg = ''; pkRender();
}
function pkL(i){
  var k = PK.lst.indexOf(i);
  if (k >= 0) PK.lst.splice(k, 1);
  else if (PK.lst.length >= PK.maxL){ PK.msg = 'אפשר עד ' + PK.maxL + ' מתחרות — הורד אחת קודם'; pkRender(); return; }
  else PK.lst.push(i);
  PK.msg = ''; pkRender();
}
var PK_ERR = {few: 'צריך לפחות 4 עסקאות', many: 'יותר מדי עסקאות', many_listings: 'יותר מדי מתחרות',
  status: 'התיק כבר הופק או פג תוקפו', preparing: 'התיק עוד בהכנה', not_found: 'התיק לא נמצא'};
function pkGo(){
  var b = el('pkGo'); b.disabled = true; b.textContent = 'מפיק את התיק…';
  fetch('/v2/api/kit/pick', {method: 'POST', headers: {'X-Auth-Token': TOK, 'Content-Type': 'application/json'},
    body: JSON.stringify({id: PK.id, comps: PK.comps, listings: PK.lst})}).then(function(r){ return r.json(); }).then(function(j){
      if (j && j.ok){ location.replace('/v2/kits?open=' + encodeURIComponent(PK.id)); return; }
      PK.msg = PK_ERR[j && j.reason] || 'לא נשמר — נסה שוב'; pkRender();
    }).catch(function(){ PK.msg = 'שגיאת רשת — נסה שוב'; pkRender(); });
}
function pkLoad(id){
  el('form').style.display = 'none';
  document.querySelector('.back').setAttribute('href', '/v2/kits');
  document.querySelector('h1').textContent = 'עסקאות לתיק';
  document.querySelector('.hero .sub').textContent = 'בחר מה בעל הנכס יראה בתיק, ואז הפק';
  el('res').innerHTML = '<div class="card lbl">טוען…</div>';
  fetch('/v2/api/kit/pick?id=' + encodeURIComponent(id), {headers: {'X-Auth-Token': TOK}}).then(function(r){
    if (r.status === 401){ location.replace('/v2'); return null; } return r.json();
  }).then(function(j){
    if (!j) return;
    if (!j.ok){ el('res').innerHTML = '<div class="card empty"><div class="dot">!</div><div class="h">' + cmaEsc(PK_ERR[j.reason] || 'לא הצלחנו לטעון') +
      '</div><button class="sec" onclick="location.href=\'/v2/kits\'">לתיקים</button></div>'; return; }
    var m = j.cma;
    PK = {id: j.id, listing: j.listing, cma: m, maxC: j.max_comps || 7, maxL: j.max_listings || 3, min: j.min_comps || 4, msg: '',
      comps: m ? (m.comps || []).map(function(c, i){ return c.used ? i : -1; }).filter(function(i){ return i >= 0; }).slice(0, j.max_comps || 7) : [],
      lst: m ? (m.listings || []).map(function(x, i){ return x.price ? i : -1; }).filter(function(i){ return i >= 0; }).slice(0, j.max_listings || 3) : []};
    pkRender();
  }).catch(function(){ el('res').innerHTML = '<div class="card lbl">שגיאת רשת — נסה שוב</div>'; });
}
// מתיק פרזנטציה: /v2/cma?street=&house=&city=&rooms=&sqm=&ptype=&price= — ממלא ומחשב; /v2/cma?kit=<id> — בחירה לתיק
(function(){
  try{
    var q = new URLSearchParams(location.search);
    if (q.get('kit')){ pkLoad(q.get('kit')); return; }
    var map = {street: 'st', house: 'hs', city: 'ct', rooms: 'rm', sqm: 'sq', ptype: 'pt'}, any = false;
    Object.keys(map).forEach(function(k){ var v = q.get(k); if (v){ el(map[k]).value = v; any = true; } });
    if (q.get('street')) el('lst').innerHTML = lstCard({address: (q.get('street') + ' ' + (q.get('house') || '')).trim(), city: q.get('city'),
      rooms: q.get('rooms'), sqm: q.get('sqm'), ptype: q.get('ptype'), price: q.get('price')});
    if (any && q.get('street')) setTimeout(run, 0);
  }catch(e){}
})();
// ── בוט מדלן: בקשת עסקאות עדכניות לכתובת (אייל 10/11) ──
var BOT = {rid: null, msg: '', busy: false, polls: 0, t: null};
function botAddr(){
  var a = (el('st').value.trim() + ' ' + el('hs').value.trim()).trim();
  return a + (el('ct').value.trim() ? ', ' + el('ct').value.trim() : '');
}
function botCard(){
  return '<div class="card" id="botCard"><div class="h">עסקאות עדכניות ממדלן</div>' +
    '<div class="lbl" id="botMsg">אפשר לבקש מהבוט את כל העסקאות בכתובת ובסביבתה. התשובה מגיעה תוך כמה דקות.</div>' +
    '<button class="sec" id="botBtn" onclick="botAsk()">בקש עסקאות עדכניות</button></div>';
}
function botShow(){
  if (BOT.msg && el('botMsg')) el('botMsg').textContent = BOT.msg;
  if (el('botBtn')) el('botBtn').disabled = BOT.busy;
}
function botAsk(){
  if (!el('st').value.trim()){ BOT.msg = 'צריך רחוב'; botShow(); return; }
  BOT.busy = true; BOT.msg = 'שולח לבוט…'; botShow();
  fetch('/v2/api/cma/bot_request', {method: 'POST', headers: {'X-Auth-Token': TOK, 'Content-Type': 'application/json'},
    body: JSON.stringify({address: botAddr()})}).then(function(r){ return r.json(); }).then(function(j){
    if (j && j.ok){ BOT.rid = j.request_id; BOT.polls = 0;
      BOT.msg = j.reused ? 'כבר ביקשנו את הכתובת הזאת השבוע — בודק אם התשובה הגיעה…' : 'ביקשתי. התשובה מגיעה בדרך כלל תוך כ-6 דקות — אפשר להישאר במסך.';
      botShow(); botPoll(); }
    else { BOT.busy = false; BOT.msg = {daily_cap: 'הגענו לתקרת הבקשות של היום — נסה מחר', no_bot_url: 'הבוט עוד לא מחובר',
      no_address: 'צריך כתובת'}[j && j.reason] || 'הבוט לא ענה — נסה שוב בעוד כמה דקות'; botShow(); }
  }).catch(function(){ BOT.busy = false; BOT.msg = 'שגיאת רשת — נסה שוב'; botShow(); });
}
function botPoll(){
  clearTimeout(BOT.t);
  fetch('/v2/api/cma/bot_status?id=' + encodeURIComponent(BOT.rid), {headers: {'X-Auth-Token': TOK}})
    .then(function(r){ return r.json(); }).then(function(j){
      if (j && j.done && j.saved){ BOT.busy = false;
        BOT.msg = j.error ? 'התשובה הגיעה אבל לא נשמרה — נסה שוב' : 'הגיעו ' + j.n + ' עסקאות — החישוב עודכן';
        run(); return; }
      if (++BOT.polls >= 30){ BOT.busy = false; BOT.msg = 'הבוט עוד לא ענה — כנראה המחשב שלו כבוי. נסה שוב מאוחר יותר'; botShow(); return; }
      BOT.t = setTimeout(botPoll, 30000);
    }).catch(function(){ BOT.t = setTimeout(botPoll, 30000); });
}
</script></body></html>'''

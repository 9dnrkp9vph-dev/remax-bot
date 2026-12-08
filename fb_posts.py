"""[30/11 אייל] פרסומי הגרוקבוט — קבוצות פייסבוק ומרקטפלייס — למסך השיווק ב-CRM.

הבוט שומר כל פרסום ב-posts_log.csv (שורה לכל קבוצה / מודעת מרקטפלייס) ושולח את השורות החדשות
ל-POST /v2/api/marketing/fb-ingest. כאן: נרמול, מפתח יציב (סטטוס pending→live מעדכן את אותה שורה),
וספירה לתקופה — לפי חשבון, לפי נכס, ולפי הסוכן של הנכס.
מודול טהור (stdlib). שיוך לסוכן: קודם לפי הקישור לפוסט בדף (social_posts), אחרת לפי הרחוב והעיר —
רק כשיש סוכן אחד לרחוב בעיר.
"""
import csv
import datetime as _dt
import hashlib
import io
import re

try:
    from zoneinfo import ZoneInfo
    _IL = ZoneInfo("Asia/Jerusalem")
except Exception:   # pragma: no cover
    _IL = _dt.timezone(_dt.timedelta(hours=2))

ACCOUNT_LABELS = {"eyal": "אייל", "eli": "אלי", "nadav": "נדב", "irena": "אירנה", "irina": "אירנה",
                  "yarin": "ירין", "chai": "חי", "binyamin": "בנימין",
                  "revital": "רויטל"}
PLATFORMS = ("group", "marketplace")
COUNTED = ("live", "pending")
MAX_ROWS = 5000


def _s(v):
    return " ".join(str(v if v is not None else "").split())


def _ts(v):
    s = _s(v)
    if not s:
        return None
    try:
        d = _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=_IL)
    return d.timestamp()


def clean_url(u):
    u = _s(u)
    if not u:
        return ""
    u = u.split("#")[0].split("?")[0].rstrip("/")
    return u.replace("://m.facebook.com", "://www.facebook.com").replace("://facebook.com", "://www.facebook.com")


def web_url(u):
    """[07/12] קישור שמוצג כ-href — רק http(s), מנוקה כמו listing_url; אחרת ריק."""
    u = clean_url(u)[:500]
    return u if re.match(r"https?://", u, re.I) else ""


def norm_row(raw):
    """שורת יומן → dict לטבלה, או None כשחסר זמן/חשבון/פלטפורמה."""
    if not isinstance(raw, dict):
        return None
    ts = _ts(raw.get("timestamp") or raw.get("ts"))
    acc = _s(raw.get("account")).lower()
    plat = _s(raw.get("platform")).lower()
    if ts is None or not acc or plat not in PLATFORMS:
        return None
    url = clean_url(raw.get("listing_url"))
    target = "marketplace" if plat == "marketplace" else _s(raw.get("target")).rstrip("/").split("/")[-1]
    status = _s(raw.get("status")).lower() or "live"
    note = _s(raw.get("note"))[:300]
    agent = _s(raw.get("agent") or raw.get("agent_name"))[:80]
    # [07/12 אייל] הקישור לפוסט שנוצר בקבוצה / למודעת המרקטפלייס. לא נכנס למפתח — שורה שנשלחה
    # קודם בלי קישור ואחר כך איתו מתעדכנת במקום.
    post_url = web_url(raw.get("post_url"))
    # [07/12 אייל] שם הקבוצה מהבוט (אופציונלי) — לרשימת הקבוצות בכרטיס הנכס. לא נכנס למפתח.
    group_name = _s(raw.get("group_name"))[:120]
    ident = "|".join([str(int(ts)), acc, plat, target, url or note])
    return {"source_key": hashlib.sha1(ident.encode("utf-8")).hexdigest(), "ts": ts, "account": acc,
            "platform": plat, "listing_url": url, "target": target, "status": status, "note": note,
            "agent": agent, "post_url": post_url, "group_name": group_name}


def parse_payload(body):
    """גוף הבקשה: {"rows":[...]} / רשימה / {"csv":"..."} / טקסט CSV. → (שורות תקינות, מספר שנדחו)."""
    items = []
    if isinstance(body, dict):
        if isinstance(body.get("rows"), list):
            items = body["rows"]
        elif isinstance(body.get("csv"), str):
            body = body["csv"]
        elif body.get("timestamp"):
            items = [body]
    if isinstance(body, list):
        items = body
    if isinstance(body, str) and body.strip():
        items = list(csv.DictReader(io.StringIO(body.strip())))
    rows, bad = [], 0
    seen = {}
    for it in items[:MAX_ROWS]:
        r = norm_row(it)
        if not r:
            bad += 1
            continue
        # [30/11] שורות זהות ביומן (בעיקר שחזורי backfill: אותו זמן, בלי קישור/קבוצה) הן פרסומים נפרדים —
        # כל עותק מקבל מפתח משלו, גם כשהסטטוס שונה (בבדיקה חיה 19 שורות live של אלי התמזגו לתוך pending).
        # שורה שהסטטוס שלה התעדכן במקום ונשלחה שוב — אותו מיקום, אותו מפתח.
        sk = r["source_key"]
        k = seen.get(sk, 0)
        seen[sk] = k + 1
        if k:
            r["source_key"] = hashlib.sha1((r["source_key"] + "#" + str(k)).encode("utf-8")).hexdigest()
        rows.append(r)
    return rows, bad


_CITY_FIX = (("קריית", "קרית"), ("ק.", "קרית "), ("  ", " "))


def _norm_city(s):
    s = _s(s)
    for a, b in _CITY_FIX:
        s = s.replace(a, b)
    return _s(s)


def _street(s):
    """שם הרחוב בלי מספר בית, בלי 'שדרות/רחוב' ובלי גרשיים — 'שד' מח״ל 4' → 'מחל'."""
    s = _s(s)
    s = re.sub(r"\s*(?:מס['׳]?\s*)?\d+[א-ת]?(?:/\d+)?\s*$", "", s)
    s = re.sub(r"\d+", "", s)
    s = re.sub(r"^(?:שדרות|שד['׳]|שד\.|רחוב|רח['׳]|רח\.)\s+", "", _s(s))
    return _s(re.sub("[\"'׳״`]", "", s))


def address_index(office_rows):
    """{(רחוב, עיר או שכונה): {סוכנים}} מנכסי המשרד. השכונה נכנסת כי ביד2 'קרית חיים' היא שכונה של חיפה."""
    idx = {}
    for r in office_rows or []:
        if not isinstance(r, dict):
            continue
        st = _street(r.get("כתובת"))
        ag = _s(r.get("סוכן 1") or r.get("סוכן"))
        if not (st and ag):
            continue
        for c in (r.get("עיר / ישוב") or r.get("עיר"), r.get("שכונה")):
            c = _norm_city(c)
            if c:
                idx.setdefault((st, c), set()).add(ag)
    return idx


def agent_from_note(note, idx):
    """'יוספטל 12, קרית ים' → הסוכן, רק כשיש סוכן אחד לרחוב הזה בעיר שמופיעה בהערה."""
    note = _s(note)
    if note.lower().startswith("backfill:"):
        note = _s(note[9:])
    parts = [p.strip() for p in note.split(",") if p.strip()]
    if not parts or not idx:
        return ""
    st = _street(parts[0])
    cities = {_norm_city(p) for p in parts[1:]}
    found = set()
    for (s2, c2), ags in idx.items():
        if s2 == st and any(c2 == c or c2.startswith(c + " ") for c in cities if c):
            found |= ags
    return next(iter(found)) if len(found) == 1 else ""


def count(rows, start, end, agent_of_url=None, addr_idx=None, only=None, canon=None):
    """→ {'totals': {groups:{n,live,pending}, marketplace, listings}, 'accounts': [...], 'listings': [...],
    'agents': {סוכן: מספר נכסים שפורסמו}}. נספרים רק live/pending (כמו הדוח היומי של הבוט).
    only = שם סוכן (30/11): רק הנכסים שלו — הקוביות, החשבונות והרשימה."""
    canon = canon or (lambda x: _s(x))
    lst = {}
    for r in rows or []:
        if not isinstance(r, dict) or r.get("status") not in COUNTED:
            continue
        ts = r.get("ts")
        try:
            ts = float(ts)
        except (TypeError, ValueError):
            ts = _ts(ts)
        if ts is None or not (start <= ts <= end):
            continue
        note = _s(r.get("note"))
        if note.lower().startswith("backfill:"):
            note = _s(note[9:])
        lk = r.get("listing_url") or ("note:" + note)
        L = lst.setdefault(lk, {"note": note, "url": r.get("listing_url") or "", "account": "",
                                "groups": 0, "marketplace": False, "mp_url": "", "last": 0, "_rows": [], "_ag": "",
                                "_mpt": 0})
        L["_rows"].append(r)
        if r.get("platform") == "marketplace" and _s(r.get("post_url")) and ts >= L["_mpt"]:
            L["_mpt"] = ts
            L["mp_url"] = _s(r.get("post_url"))
        if ts >= L["last"]:
            L["last"] = ts
            L["account"] = ACCOUNT_LABELS.get(r.get("account") or "", r.get("account") or "")
        if _s(r.get("agent")):
            L["_ag"] = _s(r.get("agent"))
    want = (canon(only) or _s(only)) if only else None
    tot = {"groups": {"n": 0, "live": 0, "pending": 0}, "marketplace": 0, "listings": 0}
    accs, agents, listings = {}, {}, []
    for L in lst.values():
        L.pop("_mpt", None)
        ag = L.pop("_ag")                      # הבוט שלח את שם הסוכן — גובר על כל ניחוש
        if not ag and L["url"] and agent_of_url:
            try:
                ag = _s(agent_of_url(L["url"]))
            except Exception:
                ag = ""
        if not ag:
            ag = agent_from_note(L["note"], addr_idx)
        L["agent"] = ag
        rs = L.pop("_rows")
        if want and not (ag and (canon(ag) or ag) == want):
            continue
        if ag:
            agents[ag] = agents.get(ag, 0) + 1
        for r in rs:
            acc = r.get("account") or ""
            a = accs.setdefault(acc, {"key": acc, "label": ACCOUNT_LABELS.get(acc, acc),
                                      "groups": 0, "live": 0, "pending": 0, "marketplace": 0})
            if r.get("platform") == "marketplace":
                tot["marketplace"] += 1
                a["marketplace"] += 1
                L["marketplace"] = True
            else:
                tot["groups"]["n"] += 1
                tot["groups"][r["status"]] += 1
                a["groups"] += 1
                a[r["status"]] += 1
                L["groups"] += 1
        listings.append(L)
    tot["listings"] = len(listings)
    listings.sort(key=lambda x: -x["last"])
    accounts = sorted(accs.values(), key=lambda x: -(x["groups"] + x["marketplace"]))
    return {"totals": tot, "accounts": accounts, "listings": listings, "agents": agents}


def listing_credits(rows, agent_of_url=None, addr_idx=None):
    """[06/12 אייל — יעד 'קבוצות ומרקטפלייס'] → [{'key', 'agent', 'ts'}] — שורה לכל פרסום שנספר (live/pending),
    עם הסוכן של הנכס, באותו סדר הכרעה כמו count(): השם שהבוט שלח, הפוסט המקורי בדף, ואז רחוב+עיר.
    key = הנכס (קישור המודעה או ההערה) — היעד סופר נכס אחד פעם אחת בתקופה, גם אם פורסם ב-15 קבוצות."""
    lst = {}
    for r in rows or []:
        if not isinstance(r, dict) or r.get("status") not in COUNTED:
            continue
        ts = r.get("ts")
        try:
            ts = float(ts)
        except (TypeError, ValueError):
            ts = _ts(ts)
        if ts is None:
            continue
        note = _s(r.get("note"))
        if note.lower().startswith("backfill:"):
            note = _s(note[9:])
        lk = r.get("listing_url") or ("note:" + note)
        L = lst.setdefault(lk, {"note": note, "url": r.get("listing_url") or "", "ts": [], "ag": ""})
        L["ts"].append(ts)
        if _s(r.get("agent")):
            L["ag"] = _s(r.get("agent"))
    out = []
    for lk, L in lst.items():
        ag = L["ag"]
        if not ag and L["url"] and agent_of_url:
            try:
                ag = _s(agent_of_url(L["url"]))
            except Exception:
                ag = ""
        if not ag:
            ag = agent_from_note(L["note"], addr_idx)
        out.extend({"key": lk, "agent": ag, "ts": t} for t in L["ts"])
    return out


# ── [07/12 אייל] הבוט סיים נכס (POST /v2/api/fbbot/done) → פוש לסוכן של הנכס, ושורה בכרטיס "הנכסים שלי" ──
DONE_TITLE = "הנכס פורסם בפייסבוק"
DONE_KEEP_DAYS = 14      # מפתחות "כבר נשלח פוש" — מספיק להגנה על אותו יום
MP_KEEP_DAYS = 30        # קישורי מרקטפלייס שהבוט דיווח


def _groups_txt(g):
    return "בקבוצה אחת" if g == 1 else "ב-%d קבוצות" % g


def done_text(address, groups, marketplace, repost):
    """→ (כותרת, גוף) לפוש, או None כשלא פורסם כלום (0 קבוצות ובלי מרקטפלייס)."""
    try:
        g = max(0, int(groups or 0))
    except (TypeError, ValueError):
        g = 0
    if g <= 0 and not marketplace:
        return None
    addr = _s(address) or "הנכס"
    again = "שוב " if repost else ""
    if g <= 0:
        what = "במרקטפלייס"
    elif repost:
        what = _groups_txt(g)
    else:
        what = _groups_txt(g) + (" ובמרקטפלייס" if marketplace else "")
    return DONE_TITLE, "%s: פורסם %s%s" % (addr, again, what)


def done_key(property_key, repost, day):
    """מפתח האידמפוטנטיות: אותו נכס + סבב (ראשון/שבועי) באותו יום בישראל = פוש אחד —
    גם כשהבוט מדווח גם על הפוסט וגם על הריל של הנכס, או מכמה חשבונות."""
    return "|".join([_s(property_key), "1" if repost else "0", str(day)])


def il_day(ts=None):
    return _dt.datetime.fromtimestamp(ts if ts is not None else _dt.datetime.now().timestamp(), _IL).date().isoformat()


def done_prune(d, now):
    """ניקוי מצב ישן — נקרא בתוך mutate."""
    sent = d.get("sent")
    if isinstance(sent, dict):
        for k in [k for k, t in sent.items() if not isinstance(t, (int, float)) or now - t > DONE_KEEP_DAYS * 86400]:
            sent.pop(k, None)
    mp = d.get("mp")
    if isinstance(mp, dict):
        for k in [k for k, v in mp.items()
                  if not isinstance(v, dict) or not isinstance(v.get("ts"), (int, float)) or now - v["ts"] > MP_KEEP_DAYS * 86400]:
            mp.pop(k, None)


def reach(rows, key_of_url, start, end):
    """→ {מפתח נכס: {'groups': קבוצות שונות בין start ל-end, 'mp': קישור המרקטפלייס האחרון, 'mp_ts'}}.
    נספרים רק live/pending; הנכס לפי הפוסט המקורי בדף (listing_url → key_of_url) — הפוסט והריל של אותו נכס
    מתאחדים, ואותה קבוצה (target) נספרת פעם אחת. מרקטפלייס — מכל השורות שניתנו."""
    out, seen = {}, {}
    for r in rows or []:
        if not isinstance(r, dict) or r.get("status") not in COUNTED:
            continue
        ts = r.get("ts")
        try:
            ts = float(ts)
        except (TypeError, ValueError):
            ts = _ts(ts)
        if ts is None:
            continue
        url = clean_url(r.get("listing_url"))
        k = key_of_url(url) if url else None
        if not k:
            continue
        if r.get("platform") == "marketplace":
            u = web_url(r.get("post_url"))
            if u:
                o = out.setdefault(k, {"groups": 0, "mp": "", "mp_ts": 0})
                if ts >= o["mp_ts"]:
                    o["mp"], o["mp_ts"] = u, ts
        elif start <= ts <= end:
            o = out.setdefault(k, {"groups": 0, "mp": "", "mp_ts": 0})
            g = _s(r.get("target")) or ("#" + _s(r.get("source_key") or id(r)))   # בלי קבוצה — שורה = קבוצה
            gs = seen.setdefault(k, set())
            if g not in gs:
                gs.add(g)
                o["groups"] += 1
    return out


GROUPS_LIST_CAP = 50


def group_list(rows, key_of_url, start, end, cap=GROUPS_LIST_CAP):
    """[07/12 אייל] → {מפתח נכס: [{name, target, ts, account, account_label, url, kind}]} — הקבוצות של השבוע, החדשה קודם.
    אותן שורות כמו reach (live/pending, קבוצות בלבד, בין start ל-end; הפוסט והריל מתאחדים). שורה אחת לקבוצה:
    הזמן והחשבון מהשורה החדשה, השם מהשורה החדשה ביותר שיש בה שם, הקישור — post_url החדש ביותר (http(s) בלבד),
    אחרת דף הקבוצה. ה-escape בצד הלקוח."""
    from urllib.parse import quote
    per = {}
    for r in rows or []:
        if not isinstance(r, dict) or r.get("status") not in COUNTED or r.get("platform") == "marketplace":
            continue
        ts = r.get("ts")
        try:
            ts = float(ts)
        except (TypeError, ValueError):
            ts = _ts(ts)
        if ts is None or not (start <= ts <= end):
            continue
        url = clean_url(r.get("listing_url"))
        k = key_of_url(url) if url else None
        if not k:
            continue
        tgt = _s(r.get("target"))
        g = tgt or ("#" + _s(r.get("source_key") or id(r)))
        e = per.setdefault(k, {}).setdefault(g, {"target": tgt, "ts": -1, "account": "", "name": "", "name_ts": -1,
                                                  "post": "", "post_ts": -1})
        if ts > e["ts"]:
            e["ts"], e["account"] = ts, _s(r.get("account")).lower()
        nm = _s(r.get("group_name"))[:120]
        if nm and ts > e["name_ts"]:
            e["name"], e["name_ts"] = nm, ts
        pu = web_url(r.get("post_url"))
        if pu and ts > e["post_ts"]:
            e["post"], e["post_ts"] = pu, ts
    out = {}
    for k, groups in per.items():
        lst = []
        for e in sorted(groups.values(), key=lambda x: -x["ts"])[:cap]:
            url = e["post"] or ("https://www.facebook.com/groups/" + quote(e["target"], safe="") if e["target"] else "")
            kind = "post" if e["post"] else ("group" if url else "")   # [M1] התווית "לפוסט"/"לקבוצה" נקבעת כאן
            lst.append({"name": e["name"], "target": e["target"], "ts": int(e["ts"]), "account": e["account"],
                        "account_label": ACCOUNT_LABELS.get(e["account"], e["account"]), "url": url, "kind": kind})
        out[k] = lst
    return out


def mp_seen(rows, key_of_url, start, end):
    """[08/12 אייל] → {מפתחות נכס} שיש להם שורת מרקטפלייס (live/pending) בין start ל-end — גם בלי קישור למודעה.
    למסך הפרסום החוזר: "פורסם במרקטפלייס" כשהבוט דיווח בלי post_url (reach סופר מרקטפלייס רק עם קישור)."""
    out = set()
    for r in rows or []:
        if not isinstance(r, dict) or r.get("status") not in COUNTED or r.get("platform") != "marketplace":
            continue
        ts = r.get("ts")
        try:
            ts = float(ts)
        except (TypeError, ValueError):
            ts = _ts(ts)
        if ts is None or not (start <= ts <= end):
            continue
        url = clean_url(r.get("listing_url"))
        k = key_of_url(url) if url else None
        if k:
            out.add(k)
    return out

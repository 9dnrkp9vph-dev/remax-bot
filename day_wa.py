# day_wa.py — [DAY-WA 01/11 אייל] דוח ערב בוואטסאפ לבעל המשרד, כל יום ב-21:00:
# 'כמה פגישות תואמו מהבוקר ועל ידי מי, החתמות קונים, תהליכים חדשים (סה"כ פתוחים), כמות נכסים בבלעדיות עדכני,
# כמה גיוסים מהבוקר ומי גייס, וכמות עסקאות מהבוקר'. פונקציות טהורות; השליפה והשליחה ב-app.py (_day_wa_tick).
# 'מהבוקר' = היום הקלנדרי בשעון ישראל. מקור שנכשל (None / חריגה) → '—' בשורה שלו, בלי להפיל את השאר.
from collections import Counter as _Counter
import time as _t

from goals import _IL, _anchor, day_bounds, parse_ts

WEEKEND_DAY = 5   # שבת (datetime.weekday)


def _bad(v):
    return v is None or isinstance(v, Exception)


def _top(cnt):
    """Counter → [(שם, מספר)] מהגדול לקטן, ואז לפי שם."""
    return sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))


def _in(ts, b):
    return ts is not None and b[0] <= ts < b[1]


def day_wa_counts(day, nb_status, sigs, deals, excl_now, canon, deleted=None, booked=None):
    """nb_status = cfg['nbStatus'] (פגישות: status='meeting' + meeting_at = מתי נקבעה; 'by' = מי תיאם);
    sigs = [{agent, address, type, signed, ts}] (goals.g_sigs); deals = _deals_load(); excl_now = נכסי משרד בבלעדיות."""
    b = day_bounds(day)
    nm = lambda s: canon(str(s or "").strip()) or "—"
    out = {"meetings": None, "meetings_by": [], "meetings_coord": [], "buyers_sign": None, "buyers_sign_by": [], "gius": None, "gius_by": [],
           "deals_new": None, "deals_new_by": [], "open_now": None, "closed": None, "closed_by": [], "closed_month": None,
           "excl_now": None if _bad(excl_now) else int(excl_now),
           "coord_detail": [], "meetings_self": [], "gius_list": [], "dups": [], "deals_new_list": [], "closed_list": [],
           "deleted": None if _bad(deleted) else []}

    if not _bad(nb_status):
        # [02/11 אייל+מתן, 'פגישות / מי תיאם' שגוי] לפי הסוכן שהפגישה שלו; מי שתיאם לסוכן אחר — בשורה נפרדת
        by, coord, seen_m, pair, selfc, prop = _Counter(), _Counter(), set(), {}, _Counter(), {}
        # [06/12] יומן הקביעות של היום (סטטוס נכס נולד · פגישה): פגישה חדשה באותו נכס לאותו סוכן נשמרה עד 06/12 עם
        # חותמת הקביעה הקודמת — נספרת אם נשמרה היום ויש לה קביעה ביומן (עריכה לבד לא נרשמת שם)
        norm = lambda a: " ".join(str(a or "").split())
        bk = {}
        for x in booked or []:
            if isinstance(x, dict) and _in(parse_ts(x.get("ts")), b) and norm(x.get("addr")):
                bk.setdefault(nm(x.get("agent")), []).append(norm(x.get("addr")))
        def booked_today(rec, ag):
            if _in(parse_ts(rec.get("meeting_at")), b):
                return True
            return _in(parse_ts(rec.get("ts")), b) and any(norm(rec.get("addr")).startswith(x) for x in bk.get(ag, []))
        for _k, rec in sorted((nb_status or {}).items(), key=lambda kv: str(kv[0])):
            if isinstance(rec, dict) and rec.get("status") == "meeting":
                ag = nm(rec.get("agent") or rec.get("by"))
                if not booked_today(rec, ag):
                    continue
                # [02/11 אייל: 'נחמי זקס 9'] אותה פגישה שנשמרה כמה פעמים (לחיצה כפולה) = פגישה אחת
                dk = (ag, str(rec.get("date") or "").strip(), " ".join(str(rec.get("addr") or "").split()))
                if dk[1] and dk in seen_m:     # בלי מועד — אין דרך לדעת שזו אותה פגישה
                    continue
                seen_m.add(dk)
                by[ag] += 1
                pk = str(rec.get("pkey") or _k.split("::", 1)[-1])
                prop.setdefault(pk, [" ".join(str(rec.get("addr") or "").split()) or "נכס", [], parse_ts(rec.get("meeting_at"))])[1].append(ag)
                cb = nm(rec.get("by")) if str(rec.get("by") or "").strip() else ag
                if cb != ag:
                    coord[cb] += 1
                    pair.setdefault(cb, _Counter())[ag] += 1
                else:
                    selfc[ag] += 1
        out["meetings"], out["meetings_by"], out["meetings_coord"] = sum(by.values()), _top(by), _top(coord)
        # [06/12 אייל] 'כמה פגישות המתאמות ולמי, ואחרי זה את הפגישות שהסוכנים תיאמו לעצמם'
        out["coord_detail"] = [(c, k, _top(pair[c])) for c, k in _top(coord)]
        out["meetings_self"] = _top(selfc)
        # [06/12 אייל] כפילויות: נכס שנקבעו לו היום כמה פגישות (לפי סדר הקביעה), הנכס עם הכי הרבה ראשון
        out["dups"] = [(v[0], v[1]) for v in sorted(prop.values(), key=lambda v: (-len(v[1]), v[2] or 0)) if len(v[1]) > 1]

    if not _bad(sigs):
        sby = _Counter()
        seen = set()
        for g in sigs or []:
            if not _in(parse_ts(g.get("ts")), b):
                continue
            if g.get("type") == "קונים":
                if g.get("signed"):              # רק מה שנחתם (ts = שעת החתימה) — אייל 01/11
                    sby[nm(g.get("agent"))] += 1
            elif g.get("type") == "בלעדיות" and g.get("signed") and "בדיקה בדיקה" not in str(g.get("address") or ""):
                kk = (nm(g.get("agent")), _anchor(g.get("address")))
                if kk not in seen:
                    out["gius_list"].append({"agent": kk[0], "address": str(g.get("address") or "").strip(),
                                             "price": g.get("price") or "", "excl_to": str(g.get("excl_to") or "").strip()})
                seen.add(kk)
        out["buyers_sign"], out["buyers_sign_by"] = sum(sby.values()), _top(sby)
        gby = _Counter(a for a, _ in seen)
        out["gius"], out["gius_by"] = sum(gby.values()), _top(gby)

    if not _bad(deals):
        # [02/11 מתן: 'תהליכים לא טוב · בן קדוש 2 · רויטל 3', 'עסקאות שנחתמו — אלי ויהודית 1'] תהליך/עסקה משותפים
        # נזקפים לכל אחד מהסוכנים שבהם (לא רק לראשון); המספר הכולל = מספר התהליכים / העסקאות
        def who(it):
            names = [nm(a) for a in (it.get("agents") or []) if str(a or "").strip()] or [nm(it.get("by"))]
            return list(dict.fromkeys(names))
        new, closed = _Counter(), _Counter()
        open_now = closed_month = n_new = n_closed = 0
        m0 = day_bounds(day.replace(day=1))[0]          # מתחילת החודש עד סוף היום
        seen_new = set()
        def row(it, price):
            sides = " / ".join(x for x in (str(it.get("side1") or "").strip(), str(it.get("side2") or "").strip()) if x)
            return {"agents": who(it), "address": str(it.get("notes") or "").strip(), "sides": sides, "price": price}
        for it in deals or []:
            if not isinstance(it, dict):
                continue
            if not it.get("deal"):
                open_now += 1
            c = parse_ts(it.get("created")) if it.get("created") else parse_ts(it.get("ts"))
            # [06/12 'קובי חמו 2'] אותו תהליך שנרשם פעמיים באותו יום (אותם סוכנים, אותה כתובת) = אחד
            nk = (tuple(sorted(who(it))), " ".join(str(it.get("notes") or "").split()))
            if _in(c, b) and not (nk[1] and nk in seen_new):
                seen_new.add(nk)
                n_new += 1
                out["deals_new_list"].append(row(it, it.get("price") or ""))
                for a in who(it):
                    new[a] += 1
            if it.get("deal"):
                cts = parse_ts(it.get("close_date"))
                if _in(cts, b):
                    n_closed += 1
                    out["closed_list"].append(row(it, it.get("sale_price") or it.get("price") or ""))
                    for a in who(it):
                        closed[a] += 1
                if _in(cts, (m0, b[1])):
                    closed_month += 1
        out.update(deals_new=n_new, deals_new_by=_top(new), open_now=open_now,
                   closed=n_closed, closed_by=_top(closed), closed_month=closed_month)
    if not _bad(deleted):     # מיומן הפעילות: 'מחיקת תהליך' / 'מחיקת עסקה' (כתובת · סוכנים · נמחק ע"י)
        for a in sorted(deleted or [], key=lambda x: x.get("ts") or 0):
            if _in(a.get("ts"), b):
                out["deleted"].append({"deal": "עסקה" in str(a.get("action") or ""), "detail": str(a.get("detail") or "").strip()})
    return out


def _v(x):
    return "—" if x is None else str(x)


def _who(pairs):
    return (" (" + ", ".join("%s %d" % (a, k) for a, k in pairs) + ")") if pairs else ""


def _money(v):
    d = "".join(ch for ch in str(v or "").split(".")[0] if ch.isdigit())
    return ("%s ₪" % format(int(d), ",")) if d and int(d) else ""


def _line(*parts):
    return " · ".join(p for p in parts if p)


def day_wa_text(c, day_str, office=""):
    """[06/12 אייל, 'יפה, תבנה ככה'] כותרת, תאריך; פגישות — המתאמות ולמי, ואז הסוכנים לעצמם; גיוסים, תהליכים חדשים,
    תהליכים שנמחקו ועסקאות — כל אחד עם פירוט; ואז הסיכומים. office נשאר בחתימה לתאימות, לא מוצג."""
    L = ["דוח סיכום יום", day_str, "", "פגישות שתואמו היום: %s" % _v(c["meetings"])]
    if c.get("coord_detail"):
        L += ["", "מתאמות: %d" % sum(k for _c, k, _p in c["coord_detail"])]
        L += ["%s %d: %s" % (b, k, ", ".join("%s %d" % (a, n) for a, n in p)) for b, k, p in c["coord_detail"]]
    if c.get("meetings_self"):
        L += ["", "סוכנים לעצמם: %d" % sum(k for _a, k in c["meetings_self"]),
              ", ".join("%s %d" % (a, k) for a, k in c["meetings_self"])]
    if c.get("dups"):
        nd = len(c["dups"])
        L += ["", "כפילויות: %s עם יותר מפגישה (%d פגישות נוספות)" % ("נכס אחד" if nd == 1 else "%d נכסים" % nd,
                                                                   sum(len(a) - 1 for _p, a in c["dups"]))]
        L += ["• %s: %d (%s)" % (p, len(a), ", ".join(a)) for p, a in c["dups"]]
    L += ["", "גיוסים היום: %s" % _v(c["gius"])]
    L += ["• %s: %s" % (g["agent"], _line(g["address"], _money(g.get("price")),
                                          ("בלעדיות עד " + g["excl_to"]) if g.get("excl_to") else "")) for g in c.get("gius_list") or []]
    L += ["", "החתמות קונים היום: %s%s" % (_v(c["buyers_sign"]), _who(c["buyers_sign_by"]))]
    L += ["", "תהליכים חדשים היום: %s" % _v(c["deals_new"])]
    L += ["• %s: %s" % (" + ".join(d["agents"]), _line(d["address"] or "נכס", d["sides"], _money(d["price"]))) for d in c.get("deals_new_list") or []]
    dl = c.get("deleted")
    L += ["", "תהליכים שנמחקו היום: %s" % ("—" if dl is None else len(dl))]
    L += ["• %s%s" % ("עסקה: " if x["deal"] else "", x["detail"]) for x in dl or []]
    L += ["", "עסקאות שנחתמו היום: %s" % _v(c["closed"])]
    L += ["• %s: %s" % (" + ".join(d["agents"]), _line(d["address"] or "נכס", _money(d["price"]))) for d in c.get("closed_list") or []]
    L += ["", "סה\"כ תהליכים פתוחים: %s" % _v(c["open_now"]),
          "סה\"כ נכסים בבלעדיות: %s" % _v(c["excl_now"]),
          "סה\"כ עסקאות שנסגרו החודש: %s" % _v(c.get("closed_month"))]
    return "\n".join(L)


def day_wa_due(now, rec, quiet, hour, now_ts=None):
    """פעם ביום מ-hour ואילך; לא בשבת ולא בחלון שבת/חג; כשל → ניסיון חוזר כל 15 דק', עד 8."""
    now_ts = _t.time() if now_ts is None else now_ts
    rec = rec or {}
    if now.hour < hour or now.weekday() == WEEKEND_DAY or quiet or rec.get("ok"):
        return False
    return int(rec.get("tries") or 0) < 8 and (now_ts - float(rec.get("ts") or 0)) >= 900


def day_wa_target(now, d=None, early_hour=4):
    """[02/11 אייל, 'זה שלח לי דוח של ה-2. אני רוצה של אתמול'] לאיזה רגע בונים דוח ידני:
    d='YYYY-MM-DD' → סוף אותו יום; בלי d ולפני early_hour בלילה → סוף אתמול (שליחה אחרי חצות = הדוח של היום שנגמר);
    אחרת → עכשיו. תאריך לא תקין → עכשיו."""
    import datetime as _d
    end = lambda day: now.replace(year=day.year, month=day.month, day=day.day, hour=23, minute=59, second=59, microsecond=0)
    if d:
        try:
            return end(_d.date.fromisoformat(str(d).strip()))
        except ValueError:
            return now
    if now.hour < early_hour:
        return end(now.date() - _d.timedelta(days=1))
    return now

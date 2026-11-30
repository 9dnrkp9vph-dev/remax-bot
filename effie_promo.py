# -*- coding: utf-8 -*-
"""[PROMO 30/11 אייל] 'מצגת אפי' חודשית לישיבת הצוות — כמה עבדו עם אפי ומה זה הביא.
'שלח לי את המצגת בוואטסאפ … וכל 1 לחודש באופן קבוע על חודש לפני'.

איך: ביום האחרון של החודש, מ-20:00, נשמר צילום של נתוני לוח הבקרה (החודש כמעט שלם) — מתעדכן כל 30 דק'
עד חצות. ב-1 לחודש מ-09:00 (לא בשבת/חג — אז ביום הבא, עד ה-7) נשלח לבעל המשרד בוואטסאפ הרשמי קישור
לעמוד המצגת של הצילום (/promo/<טוקן>, בלי כניסה, noindex). כפתור בניהול: צילום של החודש עד עכשיו + שליחה.
בלי לקוחות עבר ובלי המלצות (אייל). הפונקציות הטהורות למעלה; החיבור לאפליקציה ב-register.
כיבוי: PROMO_WA=0. נמען: PROMO_WA_TO, אחרת DAY_WA_TO, אחרת הנייד של בעל המשרד."""
import html as _html
import datetime as _dt

HEB_MONTHS = ["ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט", "ספטמבר",
              "אוקטובר", "נובמבר", "דצמבר"]
HEAVY_MIN = 300          # 5 שעות באפי בחודש = 'עובד עם אפי'
SNAP_FROM_HOUR = 20      # ביום האחרון בחודש
SEND_HOUR = 9            # ב-1 לחודש
KEEP = 6                 # חודשים בקונפיג


def month_key(d):
    return f"{d.year:04d}-{d.month:02d}"


def month_label(key):
    y, m = key.split("-")
    return f"{HEB_MONTHS[int(m) - 1]} {y}"


def prev_month_key(d):
    first = d.replace(day=1)
    return month_key(first - _dt.timedelta(days=1))


def is_last_day(d):
    return (d + _dt.timedelta(days=1)).month != d.month


def snap_due(now, rec):
    """ביום האחרון בחודש מ-20:00, צילום חוזר כל 30 דק' (האחרון גובר)."""
    if not is_last_day(now.date()) or now.hour < SNAP_FROM_HOUR:
        return False
    ts = float((rec or {}).get("snap_ts") or 0)
    return (now.timestamp() - ts) >= 1800


def send_due(now, rec, quiet):
    """1–7 לחודש מ-09:00, לא בשבת/חג, יש צילום, עוד לא נשלח בהצלחה; כשל → כל 15 דק', עד 8."""
    if now.day > 7 or (now.day == 1 and now.hour < SEND_HOUR) or quiet:
        return False
    rec = rec or {}
    if not rec.get("data") or rec.get("sent_ok"):
        return False
    if int(rec.get("tries") or 0) >= 8:
        return False
    return (now.timestamp() - float(rec.get("try_ts") or 0)) >= 900


def _n(x):
    try:
        return int(x or 0)
    except Exception:
        return 0


def summary(dash, staff=(), canon=lambda n: n):
    """נתוני לוח הבקרה (/v2/api/crm/dashboard) → מה שהמצגת צריכה. staff = שמות שאינם סוכנים."""
    dash = dash or {}
    g = ((dash.get("goals") or {}).get("month") or {})
    tot = g.get("total") or {}
    c, t, tr = tot.get("counts") or {}, tot.get("targets") or {}, tot.get("trend") or {}
    per = dash.get("periods") or {}
    pm = lambda k: _n((per.get(k) or {}).get("month"))
    labels = per.get("signings_by_label") or {}
    weeks = [w for w in (dash.get("usage_weeks") or []) if not w.get("partial")][-8:]
    um = {canon(r.get("name") or ""): _n(r.get("min")) for r in ((dash.get("usage_by") or {}).get("month") or [])}
    ag = {canon(r.get("name") or ""): r for r in ((dash.get("agents") or {}).get("month") or [])}
    staff_k = {canon(s) for s in staff}
    agents = []
    for r in g.get("rows") or []:
        nm = r.get("name") or ""
        k = canon(nm)
        if not nm or k in staff_k or "משרד" in nm:
            continue
        rc = r.get("counts") or {}
        agents.append({"name": nm, "min": um.get(k, 0), "meetings": _n(rc.get("meetings")),
                       "buyers": _n(rc.get("buyers")), "nb_wa": _n(rc.get("nb_wa")),
                       "sigs": _n((ag.get(k) or {}).get("sigs"))})

    def avg(grp, f):
        return round(sum(a[f] for a in grp) / len(grp), 1) if grp else 0
    hi = [a for a in agents if a["min"] >= HEAVY_MIN]
    lo = [a for a in agents if a["min"] < HEAVY_MIN]
    cmp_ = None
    if hi and lo:
        cmp_ = {"hi_n": len(hi), "lo_n": len(lo),
                "hi": {f: avg(hi, f) for f in ("meetings", "sigs", "buyers")},
                "lo": {f: avg(lo, f) for f in ("meetings", "sigs", "buyers")}}
    leaders = sorted([a for a in agents if a["meetings"] > 0], key=lambda a: -a["meetings"])[:5]
    nb_prev = _n(c.get("nb_wa")) - _n(tr.get("nb_wa"))
    return {
        "goals": {k: {"n": _n(c.get(k)), "t": _n(t.get(k))} for k in ("listings", "nb_wa", "meetings", "buyers")},
        "nb_prev": nb_prev if nb_prev > 0 else 0,
        "weeks": [{"from": w.get("from"), "h": round(_n(w.get("min")) / 60), "users": _n(w.get("users"))} for w in weeks],
        "cmp": cmp_,
        "leaders": [{"name": a["name"], "meetings": a["meetings"], "h": round(a["min"] / 60), "nb_wa": a["nb_wa"]} for a in leaders],
        "behind": {"newborn": pm("newborn"), "calls": pm("calls"), "signings": pm("signings"),
                   "sig_buy": _n((labels.get("קונים") or {}).get("month")),
                   "sig_excl": _n((labels.get("בלעדיות") or {}).get("month")),
                   "sig_sell": _n((labels.get("מוכר") or {}).get("month")),
                   "wa": _n(((dash.get("wa_official") or {}).get("month") or {}).get("sent")),
                   "office": _n(per.get("office_active")), "office_excl": _n(per.get("office_active_excl")),
                   "bpage": _n(c.get("bpage"))},
        "period": {"from": g.get("day"), "to": g.get("to")},
    }


def _f(n):
    return f"{_n(n):,}"


def _pct(a, b):
    return round((a - b) * 100 / b) if b else 0


_CSS = """
*{box-sizing:border-box;margin:0}html{scroll-snap-type:y mandatory}
body{font-family:'Heebo',Arial,sans-serif;direction:rtl;background:#F2EFE7;color:#14213D}
.s{min-height:100svh;scroll-snap-align:start;padding:7vh 7vw;display:flex;flex-direction:column;justify-content:center;gap:4vh}
.d{background:#14243C;color:#F5F2EA}
.e{font-size:clamp(15px,2vw,26px);font-weight:600;color:#8A6A1F}.d .e{color:#E4C56B}
h1{font-size:clamp(40px,7vw,104px);font-weight:800;line-height:1.05}
h2{font-size:clamp(28px,4.4vw,64px);font-weight:800;line-height:1.1}
.l{font-size:clamp(17px,2.2vw,32px);color:#4A5568;line-height:1.4}.d .l{color:#C9D3E0}
.g{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:2vw}
.c{background:#FBFAF6;border-radius:22px;padding:3vh 2vw;box-shadow:0 6px 20px rgba(30,58,95,.08)}
.d .c{background:#1E3350;box-shadow:none}
.b{font-size:clamp(38px,6vw,96px);font-weight:800;line-height:1;color:#1E3A5F}.d .b{color:#E4C56B}
.t{font-size:clamp(16px,2vw,30px);font-weight:600;margin-top:1vh}
.u{font-size:clamp(14px,1.6vw,24px);color:#5B6472;margin-top:.6vh}.d .u{color:#C9D3E0}
.ok{color:#7A5E1C;font-weight:700}.d .ok{color:#E4C56B}
.src{font-size:clamp(12px,1.3vw,18px);color:#6B7280}
.ch{display:flex;align-items:flex-end;gap:1.4vw;height:42vh}
.col{flex:1;display:flex;flex-direction:column;align-items:center;gap:.8vh}
.bar{width:100%;border-radius:10px 10px 0 0;background:#B9C4D4}
.vs{display:grid;grid-template-columns:1fr 1fr;gap:2vw}
.vc{border-radius:22px;padding:4vh 2.5vw;display:flex;flex-direction:column;gap:2vh}
.w{background:#14243C;color:#F5F2EA}.lo{background:#E7E2D6}
.r{display:flex;justify-content:space-between;align-items:baseline;font-size:clamp(16px,2.2vw,34px)}
.r b{font-size:clamp(28px,4vw,58px)}.w .r b{color:#E4C56B}
.lb{display:flex;align-items:center;gap:1.5vw;font-size:clamp(16px,2.2vw,34px)}
.lb .n{width:22vw;font-weight:600}.lb .v{font-weight:800}
.lb .bb{height:4vh;border-radius:2vh;background:#E4C56B}
.cta{background:#E4C56B;color:#231700;border-radius:22px;padding:3vh 2.5vw;font-size:clamp(20px,3vw,44px);font-weight:800}
@media(max-width:700px){.vs{grid-template-columns:1fr}.lb .n{width:34vw}}
"""


def html_page(s, key, office=""):
    e = _html.escape
    lab = month_label(key)
    G = s.get("goals") or {}
    out = ['<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow">',
           f'<title>{e(lab)} עם אפי</title>',
           '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;600;800&display=swap">',
           f'<style>{_CSS}</style></head><body>']
    out.append(f'<section class="s d"><p class="e">ישיבת צוות{(" · " + e(office)) if office else ""}</p>'
               f'<h1>{e(lab)} עם אפי</h1><p class="l">מה קרה החודש — במספרים אמיתיים מהמערכת</p></section>')

    def gc(k, title):
        x = G.get(k) or {}
        n, tg = x.get("n", 0), x.get("t", 0)
        if tg and n >= tg:
            sub = f'<p class="u ok">יעד {_f(tg)} · הושג ✓</p>'
        elif tg:
            sub = f'<p class="u">יעד {_f(tg)} — חסרו {_f(tg - n)}</p>'
        else:
            sub = ""
        return f'<div class="c"><p class="b">{_f(n)}</p><p class="t">{title}</p>{sub}</div>'
    nbn, nbp = (G.get("nb_wa") or {}).get("n", 0), s.get("nb_prev") or 0
    trend = (f'<p class="l">פניות לנכס נולד: {_f(nbn)} מול {_f(nbp)} באותם ימים בחודש הקודם '
             f'({"+" if nbn >= nbp else ""}{_pct(nbn, nbp)}%).</p>') if nbp else ""
    out.append(f'<section class="s"><p class="e">{e(lab)} במספרים</p><h2>היעדים של המשרד</h2><div class="g">'
               + gc("listings", "גיוסי בלעדיות") + gc("nb_wa", "פניות לנכס נולד")
               + gc("meetings", "פגישות שתואמו") + gc("buyers", "קונים חדשים")
               + f'</div>{trend}<p class="src">מקור: לוח הבקרה של אפי</p></section>')

    wk = s.get("weeks") or []
    if wk:
        mx = max(w["h"] for w in wk) or 1
        cols = []
        for i, w in enumerate(wk):
            col = "#C29435" if i == len(wk) - 1 else ("#1E3A5F" if i >= len(wk) - 4 else "#B9C4D4")
            d = w.get("from") or ""
            dd = f"{int(d[8:10])}/{int(d[5:7])}" if len(d) >= 10 else d
            cols.append(f'<div class="col"><p class="u">{w["h"]} שע׳</p>'
                        f'<div class="bar" style="height:{max(4, round(w["h"] * 100 / mx))}%;background:{col}"></div>'
                        f'<p class="u">{e(dd)}</p></div>')
        x = round(wk[-1]["h"] / wk[0]["h"], 1) if wk[0]["h"] else 0
        head = f"פי {x:g} יותר זמן באפי" if x >= 1.5 else "הזמן שהצוות עובד באפי"
        out.append(f'<section class="s"><p class="e">שימוש באפי לפי שבוע</p><h2>{head}</h2>'
                   f'<div class="ch">{"".join(cols)}</div>'
                   f'<p class="l">{wk[-1]["users"]} אנשי צוות עבדו באפי בשבוע האחרון (היו {wk[0]["users"]} לפני חודשיים).</p>'
                   f'<p class="src">שעות באפי בכל שבוע (ראשון–שבת), כל המשתמשים · מקור: יומן השימוש</p></section>')

    cm = s.get("cmp")
    if cm:
        hi, lo = cm["hi"], cm["lo"]
        ratio = round(hi["meetings"] / lo["meetings"], 1) if lo["meetings"] else 0
        head = f"מי שעובד עם אפי — קובע פי {ratio:g} יותר פגישות" if ratio >= 1.5 else "מי שעובד עם אפי מול מי שלא"
        row = lambda g: (f'<div class="r"><span>פגישות לסוכן</span><b>{g["meetings"]:g}</b></div>'
                         f'<div class="r"><span>החתמות לסוכן</span><b>{g["sigs"]:g}</b></div>'
                         f'<div class="r"><span>קונים חדשים לסוכן</span><b>{g["buyers"]:g}</b></div>')
        out.append(f'<section class="s"><p class="e">סוכנים בלבד · {e(lab)}</p><h2>{head}</h2><div class="vs">'
                   f'<div class="vc w"><p class="e">{cm["hi_n"]} סוכנים · 5 שעות ומעלה באפי</p>{row(hi)}</div>'
                   f'<div class="vc lo"><p class="e">{cm["lo_n"]} סוכנים · פחות מ-5 שעות</p>{row(lo)}</div></div>'
                   f'<p class="src">ממוצע לסוכן. בלי מתאמות ומנהלים. מקור: לוח הבקרה של אפי</p></section>')

    ld = s.get("leaders") or []
    if ld:
        mx = ld[0]["meetings"] or 1
        rows = "".join(f'<div class="lb"><span class="n">{e(a["name"])}</span>'
                       f'<div class="bb" style="width:{max(3, round(a["meetings"] * 40 / mx))}vw"></div>'
                       f'<span class="v">{a["meetings"]}</span></div>' for a in ld)
        top = ld[0]
        out.append(f'<section class="s d"><p class="e">מובילי הפגישות של {e(lab)}</p><h2>הכי הרבה פגישות</h2>{rows}'
                   f'<p class="l">{e(top["name"])}: {top["h"]} שעות באפי החודש · {_f(top["nb_wa"])} פניות לנכס נולד · {top["meetings"]} פגישות</p></section>')

    bh = s.get("behind") or {}
    card = lambda n, t, u: f'<div class="c"><p class="b">{_f(n)}</p><p class="t">{t}</p><p class="u">{u}</p></div>'
    out.append(f'<section class="s"><p class="e">מה אפי עשה בשבילכם ב{e(HEB_MONTHS[int(key[5:7]) - 1])}</p>'
               f'<h2>עבודה שקורית לבד, גם כשאתם בפגישה</h2><div class="g">'
               + card(bh.get("newborn"), "נכסים חדשים בנכס נולד", "מודעות פרטיות בקריות, ישר לטלפון")
               + card(bh.get("calls"), "שיחות נכנסות", "מתומללות ומסוכמות")
               + card(bh.get("signings"), "החתמות דיגיטליות", f'{_f(bh.get("sig_buy"))} קונים · {_f(bh.get("sig_excl"))} בלעדיות · {_f(bh.get("sig_sell"))} מוכרים')
               + card(bh.get("wa"), "הודעות וואטסאפ אוטומטיות", "התראות שיחה, קישורי חתימה ועדכונים")
               + card(bh.get("office"), "נכסי משרד בפרסום", f'{_f(bh.get("office_excl"))} מהם בבלעדיות')
               + card(bh.get("bpage"), "דפי קונה נשלחו", "הלקוח מסמן מתאים — ואתם מקבלים התראה")
               + '</div><p class="src">מקור: לוח הבקרה של אפי</p></section>')
    out.append('<section class="s d"><p class="e">החודש הבא</p><h1>מי שפותח את אפי ראשון — מגיע ראשון</h1>'
               '<div class="cta">כל בוקר ב-9:00: פותחים את אפי, נכנסים לנכס נולד, ופונים לשלושה בעלי נכסים.</div></section>')
    out.append('</body></html>')
    return "".join(out)


def wa_text(key, url):
    return (f"מצגת אפי ל{month_label(key)} מוכנה לישיבת הצוות — היעדים, הזמן באפי, מובילי הפגישות "
            f"ומה אפי עשה בשבילכם: {url}")


# ─────────────────────────────── חיבור לאפליקציה ───────────────────────────────
def register(app, G):
    import os, time, secrets
    from flask import Response, jsonify, request
    log = G.get("log")

    def staff():
        try:
            import goals as _g
            return _g.g_staff(G) or []
        except Exception as e:
            if log: log.warning(f"promo: staff: {e}")
            return []

    def canon(n):
        try:
            return G["_canon_agent_name"](n) or n
        except Exception:
            return n

    def take(key):
        """צילום של לוח הבקרה עכשיו → v2_promo[key] (שומר את הטוקן ואת מצב השליחה)."""
        get = G.get("_crm_dash_data")
        if not get:
            raise RuntimeError("dashboard not available")
        data = summary(get(), staff(), canon)

        def _m(cc):
            st = cc.get("v2_promo") or {}
            rec = dict(st.get(key) or {})
            rec.update({"data": data, "snap_ts": time.time()})
            rec.setdefault("tok", secrets.token_urlsafe(12))
            st[key] = rec
            for kk in sorted(st)[:-KEEP]:
                st.pop(kk, None)
            cc["v2_promo"] = st
            return True
        G["_config_mutate"](_m)
        return ((G["_load_config"]() or {}).get("v2_promo") or {}).get(key) or {}

    def url_for(rec):
        base = (os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/")
        return f"{base}/promo/{rec.get('tok')}"

    def to_number():
        import re
        to = re.sub(r"\D", "", os.environ.get("PROMO_WA_TO") or os.environ.get("DAY_WA_TO") or "") \
            or ("972" + G["OWNER_PUSH_ID"])
        return "972" + to[1:] if to.startswith("0") else to

    def send(key, rec, mark=True):
        ok = bool(G["send_text"](to_number(), wa_text(key, url_for(rec))))
        if mark:
            def _m(cc, _ok=ok):
                st = cc.get("v2_promo") or {}
                r = st.get(key) or {}
                r["tries"] = int(r.get("tries") or 0) + 1
                r["try_ts"] = time.time()
                r["sent_ok"] = bool(r.get("sent_ok") or _ok)
                st[key] = r
                cc["v2_promo"] = st
                return True
            G["_config_mutate"](_m)
        try:
            G["_log_activity"]("אפי", "system", "", "מצגת אפי חודשית — " + ("נשלחה" if ok else "נכשלה"), month_label(key))
        except Exception:
            pass
        return ok

    def tick(now):
        if (os.environ.get("PROMO_WA", "1") or "1") == "0":
            return
        st = (G["_load_config"]() or {}).get("v2_promo") or {}
        cur = month_key(now.date())
        if snap_due(now, st.get(cur)):
            take(cur)
            if log: log.info(f"promo: snapshot {cur}")
        prev = prev_month_key(now.date())
        if send_due(now, st.get(prev), G["_shabbat_quiet_now"]()):
            ok = send(prev, st.get(prev))
            if log: log.info(f"promo: send {prev}: {'sent' if ok else 'failed'}")
    G["_promo_tick"] = tick

    @app.route("/promo/<tok>", methods=["GET"])
    def promo_page(tok):
        st = (G["_load_config"]() or {}).get("v2_promo") or {}
        for key, rec in st.items():
            if rec.get("tok") and secrets.compare_digest(str(rec["tok"]), str(tok)) and rec.get("data"):
                office = (((G["_load_config"]() or {}).get("v2_office") or {}).get("name") or "").strip()
                r = Response(html_page(rec["data"], key, office), mimetype="text/html")
                r.headers["X-Robots-Tag"] = "noindex, nofollow"
                r.headers["Cache-Control"] = "private, max-age=60"
                return r
        return Response("לא נמצא", status=404, mimetype="text/plain")

    @app.route("/api/promo/send", methods=["POST"])
    def promo_send_now():
        """כפתור בניהול: צילום של החודש עד עכשיו ושליחה לוואטסאפ. לא מסמן 'נשלח' (ה-1 לחודש יוצא כרגיל)."""
        if not G["_report_auth_ok"]():
            return jsonify({"ok": False, "error": "forbidden"}), 403
        import threading
        now = _dt.datetime.now(G["_rep_tz"]())
        key = month_key(now.date())

        def _run():
            try:
                rec = take(key)
                ok = send(key, rec, mark=False)
                if log: log.info(f"promo manual {key}: {'sent' if ok else 'failed'}")
            except Exception as e:
                if log: log.warning(f"promo manual: {e}")
        threading.Thread(target=_run, daemon=True, name="promo-manual").start()
        return jsonify({"ok": True, "queued": True, "month": key})

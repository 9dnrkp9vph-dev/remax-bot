# meet_move.py — [02/12 אייל: 'תעביר את הפגישות מנוי לסוכנים שהלכו'] העברה חד-פעמית של פגישות שנרשמו על שם נוי.
# לא נוגעים: מועד, 'תיאם', מתי נקבעה, אירועי היומן. לא דורסים פגישה קיימת (נשמרת לצידה). אפשר לבטל.
# מזהה המודעה → הסוכן שהלך (לפי הרשימה הידנית של נוי). 'בן ובנימין' = בינימין אביטן (החלטת אייל).
import copy

MOVES = {
    "id:57699706": "בינימין אביטן", "id:57697228": "רויטל גל", "id:57707163": "רויטל גל",
    "id:57710347": "חי חיים אלבז", "id:57709313": "חי חיים אלבז", "id:57694101": "בינימין אביטן",
    "id:57712105": "רויטל גל", "id:57717073": "חי חיים אלבז", "id:57717722": "רויטל גל",
    "id:57702657": "בינימין אביטן", "id:57732025": "רויטל גל", "id:57711731": "רויטל גל",
}
LOG = "v2_meet_move_noy"


def plan(nb, src_keys, noy_phones, canon, l9):
    """[(מפתח ישן, מפתח חדש, סוכן, מתנגש)] — רק פגישה שנוי תיאמה (לפי הטלפון) והיא על שם נוי / 'מנהל' / מפתח נוי."""
    out, taken = [], set(nb or {})
    for k in sorted(nb or {}):
        rec = nb[k]
        pk = str((rec or {}).get("pkey") or k.split("::", 1)[-1]) if isinstance(rec, dict) else ""
        if pk not in MOVES or rec.get("status") != "meeting" or l9(rec.get("by_phone", "")) not in noy_phones:
            continue
        if k.split("::", 1)[0] not in src_keys and canon(rec.get("agent", "")) not in src_keys:
            continue
        to = MOVES[pk]
        if not str(rec.get("date", "")).startswith("2026-11"):
            continue
        new, n = canon(to) + "::" + pk, 1
        clash = new in taken
        while new in taken:
            n += 1
            new = canon(to) + "::" + pk + "#" + str(n)
        taken.add(new)
        out.append((k, new, to, clash))
    return out


def apply(cfg, rows):
    nb = cfg.get("nbStatus") or {}
    log = cfg.get(LOG) if isinstance(cfg.get(LOG), list) else []
    for old, new, to, _c in rows:
        rec = nb.pop(old)
        log.append({"old": old, "new": new, "rec": copy.deepcopy(rec)})
        rec = dict(rec, agent=to, pkey=new.split("::", 1)[1])
        nb[new] = rec
        for lg in (cfg.get("v2_contest_ledger") or {}).values():   # אותו מפתח גם בתחרות — שלא תיספר פעמיים
            if isinstance(lg, dict) and old in lg:
                lg[new] = dict(lg.pop(old), agent=to)
    cfg["nbStatus"], cfg[LOG] = nb, log
    return len(rows)


def undo(cfg):
    nb, n = cfg.get("nbStatus") or {}, 0
    for x in cfg.get(LOG) or []:
        if x["new"] in nb and x["old"] not in nb:
            nb.pop(x["new"])
            nb[x["old"]] = x["rec"]
            for lg in (cfg.get("v2_contest_ledger") or {}).values():
                if isinstance(lg, dict) and x["new"] in lg:
                    lg[x["old"]] = dict(lg.pop(x["new"]), agent=x["rec"].get("agent", ""))
            n += 1
    cfg["nbStatus"], cfg[LOG] = nb, []
    return n


PAGE = """<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>העברת פגישות</title><style>body{font-family:Heebo,Arial,sans-serif;background:#F2EFE7;color:#1E3A5F;margin:0;padding:20px}
.c{background:#fff;border-radius:20px;padding:18px;max-width:900px;margin:auto;overflow:auto}td,th{padding:8px;text-align:right;border-bottom:1px solid #eee}
button{min-height:44px;border:0;border-radius:12px;background:#2E6BD6;color:#fff;font-weight:700;padding:0 20px;margin:12px 0 0 8px}
button.s{background:#fff;color:#1E3A5F;border:1px solid #1E3A5F}</style><div class="c"><h2>העברת פגישות מנוי לסוכנים שהלכו</h2>
<div id="b">טוען…</div><button id="go" hidden>העבר</button><button class="s" id="un" hidden>בטל את ההעברה</button><p id="m"></p></div>
<script>var T='';try{T=localStorage.getItem('fbTok')||''}catch(e){}
function api(p){return fetch('/v2/api/dev/meet_move'+(p?'?do='+p:''),{method:p?'POST':'GET',headers:{'X-Auth-Token':T}}).then(function(r){return r.json()})}
function load(){api().then(function(j){var b=document.getElementById('b');b.textContent='';if(!j.ok){b.textContent='אין הרשאה — להתחבר לאפי באותו דפדפן';return}
if(j.rows.length){var t=document.createElement('table');[['מועד','כתובת','מ-','ל-','הערה']].concat(j.rows).forEach(function(r){var tr=document.createElement('tr');
r.forEach(function(x){var d=document.createElement('td');d.textContent=x;tr.appendChild(d)});t.appendChild(tr)});b.appendChild(t)}else b.textContent='אין מה להעביר. הועברו: '+j.done;
document.getElementById('go').hidden=!j.rows.length;document.getElementById('un').hidden=!j.done})}
['go','un'].forEach(function(id){document.getElementById(id).onclick=function(){if(!confirm(id==='go'?'להעביר את הפגישות?':'לבטל את ההעברה?'))return;
api(id==='go'?'apply':'undo').then(function(j){document.getElementById('m').textContent=j.ok?('בוצע: '+j.n):'לא נשמר';load()})}});load()</script></html>"""


def register(app, G):
    from flask import jsonify, request

    def _rows(cfg):
        canon, l9 = G["_canon_key"], G["_last9"]
        noy = {l9(p) for p in (G["_phones_for_name"]("נוי רבן") or [])} - {""}
        src = {canon("נוי רבן"), canon("מנהל"), canon("אייל שמול")}   # מפתחות שבהם נשמר כשנכנסה כ'מנהל'
        return plan(cfg.get("nbStatus") or {}, src, noy, canon, l9)

    @app.route("/v2/dev/meet_move")
    def v2_dev_meet_move():
        return PAGE

    @app.route("/v2/api/dev/meet_move", methods=["GET", "POST"])
    def v2_api_dev_meet_move():
        s = G["_web_auth"]()
        if not s or not G["_is_dev"](s.get("phone", "")):
            return jsonify({"ok": False}), 403
        if request.method == "GET":
            cfg = G["_load_config"]() or {}
            nb = cfg.get("nbStatus") or {}
            rows = [[str(nb[o].get("date", "")).replace("T", " "), nb[o].get("addr", ""), nb[o].get("agent", ""), to,
                     "לסוכן כבר פגישה בנכס — תישמר לצידה" if c else ""] for o, _n, to, c in _rows(cfg)]
            return jsonify({"ok": True, "rows": rows, "done": len(cfg.get(LOG) or [])})
        what = request.args.get("do")
        if what not in ("apply", "undo"):
            return jsonify({"ok": False}), 400
        ok, n = G["_config_mutate"](lambda cfg: apply(cfg, _rows(cfg)) if what == "apply" else undo(cfg))
        G["_nb_result_bump"]()
        G["_log_activity"](s.get("name", ""), s.get("role", ""), s.get("phone", ""),
                           "העברת פגישות מנוי לסוכנים" if what == "apply" else "ביטול העברת פגישות מנוי", "%d פגישות" % (n or 0))
        return jsonify({"ok": bool(ok), "n": n})

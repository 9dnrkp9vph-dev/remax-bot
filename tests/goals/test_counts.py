import sys, os, datetime, calendar
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import goals as g

ALIAS = {"בינימין אביטן": "בנימין אביטן"}
def canon(n):
    s = " ".join(str(n or "").split())
    return ALIAS.get(s, s)

DAY = datetime.date(2026, 10, 28)
B = g.day_bounds(DAY)
A = "בנימין אביטן"
N = 0
def ok():
    global N
    N += 1

def ep(iso):
    return datetime.datetime.fromisoformat(iso).timestamp()

def src(**kw):
    base = {"nb": {}, "buyers": [], "bpages": [], "activity": [], "videos": [], "fbposts": [], "missed": []}
    base.update(kw)
    return base

def test_day_bounds_il():
    assert B[0] == ep("2026-10-28T00:00:00+02:00"), B
    assert B[1] == ep("2026-10-29T00:00:00+02:00")
    act = [{"ts": ep("2026-10-28T23:30:00+02:00"), "name": A, "action": g.ACT_REMIND, "detail": "501111111"},
           {"ts": ep("2026-10-29T00:10:00+02:00"), "name": A, "action": g.ACT_REMIND, "detail": "502222222"}]
    # the caller filters by day; parse_ts must place them correctly
    inside = [a for a in act if B[0] <= a["ts"] < B[1]]
    assert len(inside) == 1
    ok()

def test_targets_override():
    cfg = {"v2_goals": {"default": {"meetings": 1, "groups": "x"}, "agents": {A: {"buyers": 5, "videos": 99}}}}
    t = g.targets_for(cfg, "בינימין אביטן", canon)
    assert t == dict(g.DEFAULTS, meetings=1, buyers=5, videos=50, groups=1), t
    assert g.targets_for({}, "x", canon) == g.DEFAULTS
    ok()

def test_meetings_rules():
    nb = {
        "a": {"status": "meeting", "agent": A, "pkey": "N:1", "meeting_at": ep("2026-10-28T10:00:00+02:00"), "by": "מתאמת"},
        "b": {"status": "meeting", "agent": A, "pkey": "manual:xyz", "meeting_at": ep("2026-10-28T11:00:00+02:00")},
        "c": {"status": "meeting", "agent": A, "pkey": "N:2", "meeting_at": ep("2026-10-27T11:00:00+02:00")},
    }
    r = g.count_agent(A, B, src(nb=nb), canon)
    assert r["meetings"] == 1, r
    ok()

def test_buyer_date_formats():
    bs = [{"row": 1, "date": "28/10/2026", "agent": A}, {"row": 2, "date": "2026-10-28T09:15:00+02:00", "agent": A},
          {"row": 3, "date": "", "agent": A}, {"row": 4, "date": "27/10/2026", "agent": A},
          {"row": 5, "date": "28/10/2026 14:30", "agent": "אחר"}]
    r = g.count_agent(A, B, src(buyers=bs), canon)
    assert r["buyers"] == 2, r
    ok()

def test_bpage_today():
    bs = [{"row": 1, "date": "28/10/2026", "agent": A}, {"row": 2, "date": "28/10/2026", "agent": A},
          {"row": 3, "date": "01/10/2026", "agent": A}]
    pages = [{"row": 1, "last_sent_at": "2026-10-28T08:00:00+00:00", "created_at": "2026-10-01T08:00:00+00:00"},
             {"row": 2, "last_sent_at": "2026-10-20T08:00:00+00:00"},
             {"row": 3, "last_sent_at": "2026-10-28T08:00:00+00:00"}]
    r = g.count_agent(A, B, src(buyers=bs, bpages=pages), canon)
    assert r["bpage"] == 1, r
    ok()

def test_bpage_none_row_skipped():
    bs = [{"row": None, "date": "28/10/2026", "agent": A}]
    pages = [{"row": None, "last_sent_at": "2026-10-28T08:00:00+00:00"}]
    r = g.count_agent(A, B, src(buyers=bs, bpages=pages), canon)
    assert r["bpage"] == 0, r
    ok()

def test_old_goals_gone():
    """[06/12 אייל] 'הודעות ללקוחות עבר' ו'המלצות' ירדו מהיעדים — הכפתורים עדיין נרשמים ביומן, אבל לא נספרים."""
    act = [{"name": A, "action": g.ACT_REMIND, "detail": "501111111"}]
    r = g.count_agent(A, B, src(activity=act), canon)
    assert "past_clients" not in r and "reviews" not in r, r
    assert set(g.DEFAULTS) == {"listings", "meetings", "nb_wa", "buyers", "videos", "groups"}
    assert g.OFFICE_MONTH["videos"] == 100 and g.OFFICE_MONTH["groups"] == 100
    ok()

def test_videos_count():
    """רילס וסטורי: כל רשומה (רילס / סטורי) בתקופה, לסוכן של הנכס."""
    vs = [{"agent": A, "ts": ep("2026-10-28T09:00:00+02:00")}, {"agent": "בינימין  אביטן", "ts": ep("2026-10-28T09:00:00+02:00")},
          {"agent": A, "ts": ep("2026-10-27T23:00:00+02:00")}, {"agent": "אחר", "ts": ep("2026-10-28T10:00:00+02:00")}]
    r = g.count_agent(A, B, src(videos=vs), canon)
    assert r["videos"] == 2, r
    ok()

def test_groups_unique_listing():
    """קבוצות ומרקטפלייס: נכס שהופץ ב-15 קבוצות = 1; נכס אחר = עוד 1; מחוץ ליום / סוכן אחר — לא."""
    t = ep("2026-10-28T09:00:00+02:00")
    fp = [{"key": "L1", "agent": A, "ts": t + i} for i in range(15)] + \
         [{"key": "L2", "agent": A, "ts": t}, {"key": "L3", "agent": A, "ts": ep("2026-10-27T09:00:00+02:00")},
          {"key": "L4", "agent": "אחר", "ts": t}]
    r = g.count_agent(A, B, src(fbposts=fp), canon)
    assert r["groups"] == 2, r
    d = g.count_days(A, [datetime.date(2026, 10, 27), DAY], src(fbposts=fp + [{"key": "L1", "agent": A,
                                                                            "ts": ep("2026-10-27T10:00:00+02:00")}]), canon)
    assert d["groups"] == 3, d                       # L1 בשני הימים = נכס אחד בתקופה
    assert g.count_agent(A, B, src(fbposts=RuntimeError("x")), canon)["groups"] is None
    ok()

def test_name_variants_count():
    bs = [{"row": 1, "date": "28/10/2026", "agent": "בינימין  אביטן"}]
    r = g.count_agent(A, B, src(buyers=bs), canon)
    assert r["buyers"] == 1
    ok()

def test_source_failure():
    r = g.count_agent(A, B, src(buyers=RuntimeError("x"), missed=[{"agent": A}]), canon)
    assert r["buyers"] is None and r["bpage"] is None
    assert r["meetings"] == 0 and r["videos"] == 0 and r["missed"] == 1
    ok()

def test_followups():
    nb = {"a": {"status": "followup", "agent": A, "date": "2026-10-28", "done": True},
          "b": {"status": "followup", "agent": A, "date": "28/10/2026"},
          "c": {"status": "followup", "agent": A, "date": "2026-10-27"}}
    r = g.count_agent(A, B, src(nb=nb), canon)
    assert r["followups"] == {"due": 2, "done": 1}, r
    ok()

def test_parse_ts():
    assert g.parse_ts("1792000000") == 1792000000.0
    assert g.parse_ts(1792000000) == 1792000000.0
    assert g.parse_ts("28/10/2026 14:30") == ep("2026-10-28T14:30:00+02:00")
    assert g.parse_ts("2026-10-28T09:15:00") == ep("2026-10-28T09:15:00+02:00")
    assert g.parse_ts("junk") is None and g.parse_ts("") is None and g.parse_ts(None) is None
    ok()

def test_rollup():
    a = {"meetings": 1, "buyers": 2, "bpage": 1, "videos": 3, "groups": None, "followups": {"due": 2, "done": 1}, "missed": 0}
    b = {"meetings": 2, "buyers": 0, "bpage": 0, "videos": 1, "groups": 2, "followups": {"due": 1, "done": 1}, "missed": 1}
    tg = {"x": dict(g.DEFAULTS), "y": dict(g.DEFAULTS)}
    r = g.rollup({"x": a, "y": b}, tg)
    assert r["counts"]["groups"] == 2 and r["counts"]["videos"] == 4 and r["partial"] is True
    assert r["counts"]["meetings"] == 3 and r["counts"]["followups"] == {"due": 3, "done": 2}
    assert r["targets"]["meetings"] == 4
    ok()

def test_nb_wa_dedup():
    """[GOALS2] פניות לנכס נולד: אותה מודעה פעמיים באותו יום = אחת; מחוץ ליום / סוכן אחר — לא."""
    act = [{"ts": ep("2026-10-28T10:00:00+02:00"), "name": "בינימין אביטן", "action": g.ACT_NB_WA, "detail": "הרצל 5"},
           {"ts": ep("2026-10-28T10:05:00+02:00"), "name": A, "action": g.ACT_NB_WA, "detail": "הרצל 5"},
           {"ts": ep("2026-10-28T11:00:00+02:00"), "name": A, "action": g.ACT_NB_WA, "detail": "בגין 3"},
           {"ts": ep("2026-10-27T11:00:00+02:00"), "name": A, "action": g.ACT_NB_WA, "detail": "ויצמן 1"},
           {"ts": ep("2026-10-28T11:00:00+02:00"), "name": "אחר", "action": g.ACT_NB_WA, "detail": "x"}]
    c = g.count_agent(A, B, src(activity=act), canon)
    assert c["nb_wa"] == 2, c
    assert g.count_agent(A, B, src(activity=RuntimeError("x")), canon)["nb_wa"] is None
    ok()

def test_buyers_sign_included():
    t = "28/10/2026 12:00"
    b = [{"agent": A, "date": t, "summary": "מהחתמת מתעניין · הרצל 5"}, {"agent": A, "date": t, "summary": "שיחה"}]
    c = g.count_agent(A, B, src(buyers=b), canon)
    assert c["buyers"] == 2 and c["buyers_sign"] == 1, c
    ok()

def test_listings_week_to_date():
    """גיוס נכסים: בלעדיות חתומה מתחילת השבוע (ראשון 25/10) עד היום; נכס ייחודי לפי עוגן-כתובת."""
    sigs = [{"agent": A, "address": "הרצל 5, קרית ביאליק", "type": "בלעדיות", "signed": True, "ts": "25/10/2026 09:00"},
            {"agent": A, "address": "הרצל 5 קריית ביאליק", "type": "בלעדיות", "signed": True, "ts": "27/10/2026 09:00"},
            {"agent": A, "address": "בגין 3", "type": "בלעדיות", "signed": True, "ts": "28/10/2026 09:00"},
            {"agent": A, "address": "ויצמן 1", "type": "בלעדיות", "signed": True, "ts": "24/10/2026 22:00"},   # שבוע קודם
            {"agent": A, "address": "סוקולוב 2", "type": "בלעדיות", "signed": False, "ts": "28/10/2026 09:00"},
            {"agent": A, "address": "הנשיא 4", "type": "מוכר", "signed": True, "ts": "28/10/2026 09:00"}]
    c = g.count_agent(A, B, src(sigs=sigs), canon)
    assert c["listings"] == 2, c
    d = g.count_days(A, [datetime.date(2026, 10, 25), datetime.date(2026, 10, 26)], src(sigs=sigs), canon)
    assert d["listings"] == 1, d                                 # עד סוף התקופה (26/10), לא סכום ימים
    assert g.count_agent(A, B, src(sigs=[]), canon)["listings"] == 0
    assert g.count_agent(A, B, src(sigs=RuntimeError("x")), canon)["listings"] is None
    ok()

def test_weekly_target_not_scaled():
    day = datetime.date(2026, 10, 30)    # שישי — משקל חצי
    # [GOALS3] יעד המשרד לחודש: אוקטובר 2026 = 23.5 ימי עבודה, 31 יום. סוכן יחיד מקבל את כל היעד.
    s = src(roster=[A], cfg={"v2_goals": {"office": {"meetings": 47, "listings": 31}}}, seen=[], sigs=[])
    p = g.build_periods(s, day, canon)
    assert p["today"]["rows"][0]["targets"]["listings"] == 7 and p["today"]["rows"][0]["targets"]["meetings"] == 1
    assert p["week"]["rows"][0]["targets"]["listings"] == 7 and p["week"]["rows"][0]["targets"]["meetings"] == 11
    ok()

def test_month_period():
    """[08/11 אייל] 'החודש' ביעדים: מה-1 בחודש עד היום; היעד לפי ימי העבודה שעברו; גיוס — מתחילת החודש."""
    day = datetime.date(2026, 10, 30)    # שישי; אוקטובר 2026 = 23.5 ימי עבודה, עד 30/10 כולל = 23.5
    sigs = [{"agent": A, "address": "הרצל 5", "type": "בלעדיות", "signed": True, "ts": "02/10/2026 09:00"},
            {"agent": A, "address": "בגין 3", "type": "בלעדיות", "signed": True, "ts": "29/10/2026 09:00"},
            {"agent": A, "address": "ויצמן 1", "type": "בלעדיות", "signed": True, "ts": "30/09/2026 09:00"}]
    s = src(roster=[A], cfg={"v2_goals": {"office": {"meetings": 47, "listings": 31}}}, seen=[], sigs=sigs)
    p = g.build_periods(s, day, canon)
    m = p["month"]
    assert m["day"] == "2026-10-01" and m["to"] == "2026-10-30", m
    assert m["workdays"] == 23.5, m["workdays"]
    r = m["rows"][0]
    assert r["targets"]["meetings"] == 47, r["targets"]
    assert r["targets"]["listings"] == 30, r["targets"]        # 31 × 30/31 יום
    assert r["counts"]["listings"] == 2, r["counts"]           # בלי 30/09
    assert m["total"]["counts"]["listings"] == 2
    assert p["week"]["rows"][0]["counts"]["listings"] == 1      # השבוע לא השתנה
    ok()

def test_prev_month_period():
    """[01/12 אייל: 'אפשרות של חודש שעבר'] החודש הקודם כולו; יעד לפי כל ימי העבודה בו; בלי מגמה."""
    day = datetime.date(2026, 10, 30)    # 'חודש שעבר' = ספטמבר 2026 (30 יום)
    sigs = [{"agent": A, "address": "ויצמן 1", "type": "בלעדיות", "signed": True, "ts": "30/09/2026 09:00"},
            {"agent": A, "address": "הרצל 5", "type": "בלעדיות", "signed": True, "ts": "02/10/2026 09:00"},
            {"agent": A, "address": "סוקולוב 2", "type": "בלעדיות", "signed": True, "ts": "01/09/2026 09:00"}]
    s = src(roster=[A], cfg={"v2_goals": {"office": {"meetings": 47, "listings": 31}}}, seen=[], sigs=sigs)
    m = g.build_periods(s, day, canon)["prev_month"]
    assert m["day"] == "2026-09-01" and m["to"] == "2026-09-30", m
    sept = sum(g.workday_weight(datetime.date(2026, 9, i)) for i in range(1, 31))
    assert m["workdays"] == sept, (m["workdays"], sept)
    r = m["rows"][0]
    assert r["counts"]["listings"] == 2, r["counts"]           # 01/09 + 30/09, בלי 02/10
    assert r["targets"]["listings"] > 0 and r["targets"]["meetings"] > 0, r["targets"]
    assert all(v is None for v in r["trend"].values()), r["trend"]
    ok()

def test_groups_split_connected():
    """[06/12] יעד 'קבוצות ומרקטפלייס' מתחלק רק בין המחוברים לבוט; לשאר 0 והיעד מוסתר אצלם."""
    names = ["א", "ב", "ג"]
    p = g.office_plan({}, names, canon, DAY, limit={"groups": {"א"}})
    wd = p["workdays"]
    assert abs(p["rates"]["א"]["groups"] * wd - 100) < 1e-6, p["rates"]
    assert p["rates"]["ב"]["groups"] == 0 and p["rates"]["ג"]["groups"] == 0
    assert abs(p["rates"]["ב"]["videos"] * wd - 100 / 3) < 1e-6           # רילס וסטורי — בין כולם
    assert g.rates_for(p, "ד", canon)["groups"] == 0                      # לא בחלוקה ולא מחובר
    assert g.scaled(g.rates_for(p, "ב", canon), wd)["groups"] == 0
    p0 = g.office_plan({}, names, canon, DAY, limit={"groups": set()})
    assert all(p0["rates"][n]["groups"] == 0 for n in names), p0["rates"]
    cfg = {"v2_goals": {"agents_month": {"ב": {"groups": 30}}}}
    p2 = g.office_plan(cfg, names, canon, DAY, limit={"groups": {"א"}})
    assert abs(p2["rates"]["ב"]["groups"] * wd - 30) < 1e-6 and abs(p2["rates"]["א"]["groups"] * wd - 70) < 1e-6
    src0 = src(roster=names, connected=["ג"], cfg={})
    assert g.src_plan(src0, canon, DAY)["rates"]["ג"]["groups"] > 0
    assert g.src_plan(src(roster=names, connected=RuntimeError("x"), cfg={}), canon, DAY)["rates"]["ג"]["groups"] == 0
    ok()

def test_groups_hidden_goal():
    t = dict(g.DEFAULTS, groups=0)
    assert g.goal_hidden("groups", {"groups": 0}, t) and g.goal_hidden("groups", {"groups": None}, t)
    assert not g.goal_hidden("groups", {"groups": 1}, t)                 # נספר לו — מוצג
    assert not g.goal_hidden("videos", {"videos": 0}, dict(t, videos=0))
    met, n = g._met(dict({k: 5 for k in g.DEFAULTS}, groups=0), t)
    assert n == 5 and met == 4, (met, n)          # nb_wa 5/10 לא הושג; groups מוסתר
    ok()

for name, fn in list(globals().items()):
    if name.startswith("test_"):
        fn()
print("ok", N)

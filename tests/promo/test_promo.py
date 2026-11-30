import datetime as dt, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import effie_promo as P


def dash():
    rows = [{"name": "רועי עמור", "counts": {"meetings": 51, "buyers": 17, "nb_wa": 257}},
            {"name": "חי חיים אלבז", "counts": {"meetings": 23, "buyers": 13, "nb_wa": 122}},
            {"name": "קובי חמו", "counts": {"meetings": 13, "buyers": 13, "nb_wa": 2}},
            {"name": "נוי רבן", "counts": {"meetings": 15, "buyers": 0, "nb_wa": 262}},
            {"name": "משרד ביאליק", "counts": {"meetings": 3}}]
    return {"goals": {"month": {"day": "2026-11-01", "to": "2026-11-30", "rows": rows,
              "total": {"counts": {"listings": 80, "nb_wa": 2281, "meetings": 312, "buyers": 178, "bpage": 25,
                                   "past_clients": 57, "reviews": 12},
                        "targets": {"listings": 80, "nb_wa": 2000, "meetings": 400, "buyers": 200},
                        "trend": {"nb_wa": 911}}}},
            "usage_weeks": [{"from": "2026-10-04", "min": 1322, "users": 33}, {"from": "2026-11-22", "min": 4139, "users": 43},
                            {"from": "2026-11-29", "min": 10, "users": 3, "partial": True}],
            "usage_by": {"month": [{"name": "רועי עמור", "min": 1282}, {"name": "חי חיים אלבז", "min": 430},
                                   {"name": "קובי חמו", "min": 119}, {"name": "נוי רבן", "min": 282}]},
            "agents": {"month": [{"name": "רועי עמור", "sigs": 10}, {"name": "קובי חמו", "sigs": 44}]},
            "periods": {"newborn": {"month": 357}, "calls": {"month": 767}, "signings": {"month": 393},
                        "signings_by_label": {"קונים": {"month": 145}}, "office_active": 445, "office_active_excl": 288},
            "wa_official": {"month": {"sent": 2907}}}


def test_summary():
    s = P.summary(dash(), staff=["נוי רבן"])
    assert s["goals"]["listings"] == {"n": 80, "t": 80}
    assert s["nb_prev"] == 1370
    assert len(s["weeks"]) == 2 and s["weeks"][-1]["h"] == 69
    assert s["cmp"]["hi_n"] == 2 and s["cmp"]["lo_n"] == 1
    assert s["cmp"]["hi"]["meetings"] == 37.0 and s["cmp"]["lo"]["meetings"] == 13.0
    assert [a["name"] for a in s["leaders"]] == ["רועי עמור", "חי חיים אלבז", "קובי חמו"]
    assert s["behind"]["wa"] == 2907


def test_html_no_past_clients():
    h = P.html_page(P.summary(dash(), staff=["נוי רבן"]), "2026-11", "רימקס פמילי")
    assert "נובמבר 2026" in h and "הושג ✓" in h and "פי 2.8" in h
    assert "לקוחות עבר" not in h and "המלצות" not in h and "נוי רבן" not in h
    assert "noindex" in h


def test_timing():
    il = dt.timezone(dt.timedelta(hours=2))
    last = dt.datetime(2026, 11, 30, 20, 5, tzinfo=il)
    assert P.snap_due(last, None) and not P.snap_due(last.replace(hour=19), None)
    assert not P.snap_due(dt.datetime(2026, 11, 29, 22, tzinfo=il), None)
    first = dt.datetime(2026, 12, 1, 9, 1, tzinfo=il)
    rec = {"data": {"x": 1}}
    assert P.prev_month_key(first.date()) == "2026-11"
    assert P.send_due(first, rec, quiet=False)
    assert not P.send_due(first.replace(hour=8), rec, quiet=False)
    assert not P.send_due(first, rec, quiet=True)
    assert not P.send_due(first, {"data": {"x": 1}, "sent_ok": True}, quiet=False)
    assert not P.send_due(first, {}, quiet=False)
    assert P.send_due(dt.datetime(2026, 12, 2, 10, tzinfo=il), rec, quiet=False)


if __name__ == "__main__":
    test_summary(); test_html_no_past_clients(); test_timing(); print("ok")

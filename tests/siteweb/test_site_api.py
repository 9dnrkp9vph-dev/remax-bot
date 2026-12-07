import site_api
from site_api import key_ok, search_result, form_email

def test_key_ok():
    assert key_ok("k", "k") is True
    assert not key_ok("", "") and not key_ok("x", "k") and not key_ok("k", "")

def row(lid, **kw):
    r = {"מספר מודעה": lid, "כתובת": "אהוד מנור", "טלפון 1": "0521234567"}
    r.update(kw); return r

def test_search_result_filters():
    m = [(90, row("a"), 0), (80, row("b", **{"ירד מפרסום": "05/10/2026"}), 0), (70, row("c"), 0), (60, row(""), 0), (50, row("a"), 0)]
    out = search_result({"summary_he": "דירה 3 חדרים"}, m, {"c"})
    assert out == {"ok": True, "keys": ["a"], "summary": "דירה 3 חדרים"}

def test_form_email_escapes():
    s, h, t = form_email("value", {"name": "<b>דנה</b>", "phone": "0521234567", "address": "הנרקיס 5", "x": "zz"}, "רימקס פמילי")
    assert s == "פנייה מהאתר — הערכת שווי — <b>דנה</b>"
    assert "&lt;b&gt;" in h and "<b>דנה</b>" not in h and "zz" not in h and "0521234567" in t

def test_search_route_key(make_app, monkeypatch):
    app = make_app(_parse_props_query=lambda q: {"summary_he": "דירה"},
                   search_listings_in_sheet=lambda p: [(90, row("a"), 0)])
    c = app.test_client()
    monkeypatch.delenv("SITE_KEY", raising=False)
    assert c.post("/site/api/search", json={"key": "", "q": "x"}).status_code == 403
    monkeypatch.setenv("SITE_KEY", "secret")
    assert c.post("/site/api/search", json={"key": "nope", "q": "x"}).status_code == 403
    r = c.post("/site/api/search", json={"key": "secret", "q": "3 חדרים"})
    assert r.status_code == 200 and r.get_json() == {"ok": True, "keys": ["a"], "summary": "דירה", "note": ""}
    body = r.get_data(as_text=True)
    assert "0521234567" not in body and "אהוד" not in body

def test_form_route(make_app, monkeypatch):
    monkeypatch.setenv("SITE_KEY", "secret")
    sent = []
    app = make_app(_report_send_email=lambda s, h, t: (sent.append(s) or True, ""))
    c = app.test_client()
    r = c.post("/site/api/form", json={"key": "secret", "kind": "value", "fields": {"name": "דנה", "phone": "0521234567"}})
    import time as _t
    for _ in range(50):                       # המייל יוצא ברקע אחרי הפוש
        if sent: break
        _t.sleep(0.02)
    assert r.get_json() == {"ok": True} and sent and app.logs
    assert c.post("/site/api/form", json={"key": "secret", "kind": "zzz", "fields": {}}).status_code == 400
    def no_push(*a):
        raise RuntimeError("no push")
    app2 = make_app(_report_send_email=lambda s, h, t: (False, "no channel"), send_push=no_push)
    assert app2.test_client().post("/site/api/form", json={"key": "secret", "kind": "contact", "fields": {"name": "א"}}).get_json() == {"ok": False}


def test_form_pushes_owner_with_source(make_app, monkeypatch):
    """ליד מהאתר (פרסום ממומן) — פוש מיידי לבעל המשרד עם מקור; גם כשהמייל נכשל הליד נחשב 'נשלח'."""
    monkeypatch.setenv("SITE_KEY", "secret")
    pushes = []
    app = make_app(_report_send_email=lambda s, h, t: (False, "down"), send_push=lambda *a: pushes.append(a))
    r = app.test_client().post("/site/api/form", json={"key": "secret", "kind": "value", "fields": {
        "name": "דנה", "phone": "0521234567", "address": "אהוד מנור 4", "city": "קרית ביאליק", "src": "facebook / sellers"}})
    assert r.get_json() == {"ok": True}
    title, body = pushes[0][0], pushes[0][1]
    assert title == "הערכת שווי מהאתר"
    assert "0521234567" in body and "אהוד מנור 4 קרית ביאליק" in body and "מקור: facebook / sellers" in body
    from site_api import form_email
    assert "מקור" in form_email("value", {"src": "facebook / sellers"}, "X")[2]


def test_form_answers_fast_when_mail_slow(make_app, monkeypatch):
    """🐞 20/10: מייל איטי (Apps Script) גרם לאתר לחכות ולהציג 'לא הצלחנו לשלוח' — עכשיו הפוש מספיק לתשובה."""
    import time as _t, threading as _th
    monkeypatch.setenv("SITE_KEY", "secret")
    gate = _th.Event()
    app = make_app(_report_send_email=lambda s, h, t: (gate.wait(5), "")[0:1] + ("",), send_push=lambda *a: None)
    t0 = _t.time()
    r = app.test_client().post("/site/api/form", json={"key": "secret", "kind": "value", "fields": {"name": "א", "phone": "0521234567"}})
    assert r.get_json() == {"ok": True} and _t.time() - t0 < 1.0
    gate.set()


def test_form_email_shows_office():   # בחירת משרד בטפסי האתר (אייל 07/12)
    s, h, t = form_email("contact", {"office": "פמילי מוצקין", "name": "דנה", "phone": "0521234567"}, "X")
    assert s == "פנייה מהאתר — צור קשר — דנה — פמילי מוצקין"
    assert t.startswith("משרד: פמילי מוצקין") and "פמילי מוצקין" in h
    assert form_email("contact", {"name": "דנה"}, "X")[0] == "פנייה מהאתר — צור קשר — דנה"


def test_form_kept_for_crm():   # 07/12 — 'לידים מהאתר' ב-CRM: כל השדות נשמרים, החדש בסוף, עד התקרה
    from site_api import site_form_append
    cfg = {}
    site_form_append(cfg, "contact", {"office": "פמילי ביאליק", "name": "דנה", "phone": "0521234567"}, 100.0, cap=2)
    site_form_append(cfg, "value", {"name": "יוסי"}, 200.0, cap=2)
    site_form_append(cfg, "career", {"name": "רון"}, 300.0, cap=2)
    f = cfg["v2_site_forms"]
    assert [x["fields"]["name"] for x in f] == ["יוסי", "רון"] and f[-1] == {"ts": 300.0, "kind": "career", "fields": {"name": "רון"}}


def test_form_route_stores_lead(make_app, monkeypatch):
    saved = {}
    def mutate(fn):
        fn(saved)
    app = make_app(_config_mutate=mutate, send_push=lambda *a, **k: None,
                   _report_send_email=lambda *a: True, _load_config=lambda: {})
    monkeypatch.setenv("SITE_KEY", "k")
    r = app.test_client().post("/site/api/form", json={"key": "k", "kind": "contact",
                                                        "fields": {"office": "פמילי מוצקין", "name": "דנה", "phone": "0521234567"}})
    assert r.get_json()["ok"] and saved["v2_site_forms"][0]["fields"]["office"] == "פמילי מוצקין"


def test_form_wa_target_by_office(monkeypatch):   # 07/12 אייל: מוצקין → 0544445454, ביאליק → 0505709865
    from site_api import form_wa_target
    monkeypatch.delenv("SITE_LEAD_WA_MOTZKIN", raising=False); monkeypatch.delenv("SITE_LEAD_WA_BIALIK", raising=False)
    assert form_wa_target({"office": "פמילי מוצקין"}) == "0544445454"
    assert form_wa_target({"office": "פמילי ביאליק"}) == "0505709865"
    assert form_wa_target({"office": ""}) == "" and form_wa_target({}) == ""
    monkeypatch.setenv("SITE_LEAD_WA_MOTZKIN", "0521112222")
    assert form_wa_target({"office": "פמילי מוצקין"}) == "0521112222"
    monkeypatch.setenv("SITE_LEAD_WA_MOTZKIN", "0")
    assert form_wa_target({"office": "פמילי מוצקין"}) == ""


def test_form_route_sends_wa_to_branch(make_app, monkeypatch):
    sent = []
    app = make_app(_config_mutate=lambda fn: fn({}), send_push=lambda *a, **k: None, send_text=lambda to, t: sent.append((to, t)) or True,
                   _report_send_email=lambda *a: True, _load_config=lambda: {})
    monkeypatch.setenv("SITE_KEY", "k"); monkeypatch.delenv("SITE_LEAD_WA_MOTZKIN", raising=False)
    import site_api
    monkeypatch.setattr(site_api.threading, "Thread", lambda target, **k: type("T", (), {"start": lambda s: target()})())
    r = app.test_client().post("/site/api/form", json={"key": "k", "kind": "contact",
                                                        "fields": {"office": "פמילי מוצקין", "name": "דנה", "phone": "0521234567", "message": "שלום"}})
    assert r.get_json()["ok"]
    assert len(sent) == 1 and sent[0][0] == "0544445454"
    assert "פמילי מוצקין" in sent[0][1] and "0521234567" in sent[0][1] and "שלום" in sent[0][1] and "צור קשר" in sent[0][1]

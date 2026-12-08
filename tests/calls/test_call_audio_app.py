# [REC-APP 08/12] השמעת הקלטת שיחה במסך השיחות באפי — הרשאה לפי אותו כלל של /api/history
import os, sys, importlib
ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, ROOT); os.chdir(ROOT)
for k in ("MAYTAPI_TOKEN", "MAYTAPI_PHONE_ID", "MAYTAPI_PRODUCT_ID", "CLAUDE_API_KEY"):
    os.environ.setdefault(k, "x")
os.environ.setdefault("WARMUP_ON_BOOT", "0"); os.environ.setdefault("HOME_WARM", "0")
m = importlib.import_module("a" + "pp")
c = m.app.test_client()
assert c.get("/v2/api/calls/audio?id=x").status_code == 401          # בלי כניסה
rows = [{"agent_phone": "0501112222", "event_id": "e1"}, {"agent_phone": "0509999999", "event_id": "e2"}]
agent = {"role": "agent", "name": "א", "phone": "501112222"}
assert [r["event_id"] for r in m._calls_for_session(agent, rows)] == ["e1"]          # סוכן — רק שלו
m._team_for = lambda n: ({"509999999"}, set())
assert [r["event_id"] for r in m._calls_for_session(agent, rows)] == ["e1"]          # גם בצוות — לא של השותף
assert len(m._calls_for_session({"role": "admin"}, rows)) == 2                        # מנהל — הכל
# מתאמת — רק השיחות שלה (לא של הסוכנים המשויכים)
assert m._calls_for_session({"role": "coordinator", "phone": "509999999", "agents": ["501112222"]}, rows) == [rows[1]]
assert m._calls_for_session({"role": "coordinator", "phone": "507777777", "agents": ["501112222"]}, rows) == []
# ההרשאה בראוט: G['_calls_for_session'] (נבדק למעלה) — שיחה שלא ברשימה מחזירה 404
src0 = open('effie_v2.py', encoding='utf-8').read()
assert 'G["_calls_for_session"](s, G["web_fetch_raw"]("שיחות")' in src0
src = open("effie_v2.py", encoding="utf-8").read()
assert "playRec(' + i + ', this)" in src and "/v2/api/calls/audio?id=" in src
print("ok")

# [08/12] מסך השיחות של מתאמת: השיחות שלה (חייגן — על הטלפון שלה) + של הסוכנים המשויכים (טלפון או שם)
calls = [{"agent_phone": "0526188660", "agent": "רוני", "event_id": "own", "received_at": "2026-12-07T12:00:00Z"},
         {"agent_phone": "0544342829", "agent": "יאיר חנוכאייב", "event_id": "ag", "received_at": "2026-12-07T11:00:00Z"},
         {"agent_phone": "", "agent": "עוז דנילוב", "event_id": "byname", "received_at": "2026-12-07T10:00:00Z"},
         {"agent_phone": "0509999999", "agent": "אחר", "event_id": "other", "received_at": "2026-12-07T09:00:00Z"}]
m._web_auth = lambda: {"role": "coordinator", "name": "רוני אלייב", "phone": "526188660",
                       "agents": ["544342829"], "agent_names": ["עוז דנילוב"]}
m.web_fetch_raw = lambda tab: calls if tab == "שיחות" else []
m.get_signings = lambda: []
m._fetch_hidden_calls = lambda: set()
m._phones_for_name = lambda n: []
j = c.get("/api/history").get_json()
ids = sorted(x.get("id") for x in (j.get("calls") or []))
want = sorted(m._call_uid(x) for x in calls[:3])
assert ids == want, (ids, want)
print("ok coord")

# [08/12] סוכן רואה את השיחות היוצאות של המתאמת שלו — מסומנות coord (בלי השמעה), לא את הנכנסות שלה
calls2 = [{"agent_phone": "0544342829", "agent": "יאיר", "event_id": "mine", "status": "ANSWER", "received_at": "2026-12-07T12:00:00Z"},
          {"agent_phone": "0526188660", "agent": "רוני", "event_id": "co_out", "status": "CALL2CALL", "received_at": "2026-12-07T11:00:00Z"},
          {"agent_phone": "0526188660", "agent": "רוני", "event_id": "co_in", "status": "ANSWER", "received_at": "2026-12-07T10:00:00Z"},
          {"agent_phone": "0507777777", "agent": "מתאמת אחרת", "event_id": "x_out", "status": "CALL2CALL", "received_at": "2026-12-07T09:00:00Z"}]
m._web_auth = lambda: {"role": "agent", "name": "יאיר", "phone": "544342829"}
m.web_fetch_raw = lambda tab: calls2 if tab == "שיחות" else []
m._team_for = lambda n: None
m._coordinators_all = lambda: {"526188660": {"name": "רוני", "agents": {"544342829"}, "names": set()},
                               "507777777": {"name": "אחרת", "agents": {"501111111"}, "names": set()}}
j = c.get("/api/history").get_json()
got = {x["id"]: x["coord"] for x in j["calls"]}
assert got == {m._call_uid(calls2[0]): False, m._call_uid(calls2[1]): True}, got
assert m._calls_for_session({"role": "agent", "phone": "544342829"}, calls2) == [calls2[0]]   # ולא שומע אותן
src2 = open("effie_v2.py", encoding="utf-8").read()
assert "REC_OK && !c.coord" in src2
print("ok coord-agent")

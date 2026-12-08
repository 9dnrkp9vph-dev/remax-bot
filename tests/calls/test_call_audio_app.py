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
m._coord_ids = lambda: ({"507777777"}, set())
agent = {"role": "agent", "name": "א", "phone": "501112222"}
assert [r["event_id"] for r in m._calls_for_session(agent, rows)] == ["e1"]          # סוכן — רק שלו
m._team_for = lambda n: ({"509999999"}, set())
assert [r["event_id"] for r in m._calls_for_session(agent, rows)] == ["e1"]          # גם בצוות — לא של השותף
assert len(m._calls_for_session({"role": "admin"}, rows)) == 2                        # מנהל — הכל
assert m._calls_for_session({"role": "coordinator", "agents": ["509999999"]}, rows) == []   # מתאמת — כלום
assert m._calls_for_session({"role": "agent", "phone": "507777777"}, rows) == []      # מתאמת לפי שיוך
# ההרשאה בראוט: G['_calls_for_session'] (נבדק למעלה) — שיחה שלא ברשימה מחזירה 404
src0 = open('effie_v2.py', encoding='utf-8').read()
assert 'G["_calls_for_session"](s, G["web_fetch_raw"]("שיחות")' in src0
src = open("effie_v2.py", encoding="utf-8").read()
assert "playRec(' + i + ', this)" in src and "/v2/api/calls/audio?id=" in src
print("ok")

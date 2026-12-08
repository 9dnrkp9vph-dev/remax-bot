# [08/12 אייל] סימון מחדש של אותו נכס חם = הסימון האחרון: created_at מתעדכן (האתר והסטורי ממיינים לפיו)
import os, sys, importlib, time
ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, ROOT); os.chdir(ROOT)
for k in ("MAYTAPI_TOKEN", "MAYTAPI_PHONE_ID", "MAYTAPI_PRODUCT_ID", "CLAUDE_API_KEY"):
    os.environ.setdefault(k, "x")
os.environ.setdefault("WARMUP_ON_BOOT", "0"); os.environ.setdefault("HOME_WARM", "0")
m = importlib.import_module("a" + "pp")
import effie_v2, supabase_db
supabase_db.enabled = lambda: True
m._web_sessions["T"] = {"exp": time.time() + 999, "role": "agent", "name": "עוז", "phone": "501112222"}
m._is_suspended = lambda p: False; m._review_blocked = lambda p: False
m._mark_joined = lambda p: None; m._refresh_coordinator_scope = lambda s: s
m._log_activity = lambda *a, **k: None
sent = []
class R:
    def __init__(s, j=None): s._j = j or []
    def raise_for_status(s): pass
    def json(s): return s._j
class Fake:
    def get(s, url, **k): return R([])               # אין נכס חם פעיל אחר
    def patch(s, url, **k): return R()
    def post(s, url, **k): sent.append(k.get("json")); return R()
effie_v2._requests = Fake()
c = m.app.test_client()
j = c.post("/v2/api/hot", json={"property_key": "abc", "on": True}, headers={"X-Auth-Token": "T"}).get_json()
assert j.get("ok") is True, j
assert sent and sent[0].get("created_at", "").startswith(time.strftime("%Y-", time.gmtime())), sent
print("ok")

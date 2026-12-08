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

# [08/12 אייל — עוז, מנחם בגין] סימון נכס חם מבטל 'נמכר' שסומן באתר
calls = []
m._site_unsold = lambda key, who="": calls.append(key) or True
sent.clear()
j = c.post("/v2/api/hot", json={"property_key": "acvb5rm5", "on": True}, headers={"X-Auth-Token": "T"}).get_json()
assert j.get("ok") is True and calls == ["acvb5rm5"], (j, calls)
# והפונקציה עצמה באתר: מבטלת sold ומוחקת את העותק
import site_api
class St:
    available = True
    def __init__(s): s.rows = [{"kind": "prop", "key": "k1", "data": {"sold": 123, "sold_row": {"x": 1}, "hidden": False}}]
    def all(s): return s.rows
    def put(s, kind, key, data, who): s.saved = data; return True
store = St()
G2 = {}
from flask import Flask
site_api.register_site(Flask("t"), G2, store=store) if "store" in site_api.register_site.__code__.co_varnames else None
assert "_site_unsold" in G2
if True:
    assert G2["_site_unsold"]("k1") is True and store.saved == {"sold": False, "hidden": False}, store.saved
    assert G2["_site_unsold"]("nope") is False
print("ok unsold")

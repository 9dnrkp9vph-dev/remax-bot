# -*- coding: utf-8 -*-
"""[GCAL-SCOPE 09/12] מחובר ל-Google בלי הרשאת יומן → 'noscope' באזור האישי (לא 'מסונכרן').
python3 tests/gcal/test_gcal_scope.py"""
import ast, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
src = open(os.path.join(ROOT, "a" + "pp.py"), encoding="utf-8").read()
tree = ast.parse(src)
ns = {}
for name in ("_g_refresh_status", "_gcal_status_for_phone"):
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(ast.get_source_segment(src, fn), ns)
fails = []
def check(c, m):
    print(("  ✓ " if c else "  ✗ ") + m)
    if not c: fails.append(m)

CALLS = []
class R:
    def __init__(s, ok, j): s.ok, s._j = ok, j
    def json(s): return s._j
RESP = {}
class Req:
    @staticmethod
    def post(url, data=None, timeout=None):
        CALLS.append(url); return RESP["r"]
CACHE = {}
ns.update(requests=Req, GOOGLE_CLIENT_ID="x", GOOGLE_CLIENT_SECRET="y", log=type("L", (), {"error": staticmethod(lambda *a: None)}),
          _gauth_email_for_phone=lambda p: "a@b.c", _gauth_all=lambda: {"a@b.c": {"refresh_token": "TOKEN12345678"}},
          _cache_get=lambda k, ttl: CACHE.get(k), _cache_put=lambda k, v: CACHE.__setitem__(k, v))
st = ns["_gcal_status_for_phone"]

RESP["r"] = R(True, {"access_token": "t", "scope": "openid email https://www.googleapis.com/auth/calendar.events"})
check(st("050")["status"] == "ok", "עם הרשאת יומן — מסונכרן")
CACHE.clear(); CALLS.clear()
RESP["r"] = R(True, {"access_token": "t", "scope": "openid email profile"})
check(st("050")["status"] == "noscope", "בלי הרשאת יומן — noscope")
check(len(CALLS) == 1, "קריאה אחת ל-Google (כמו קודם)")
st("050"); check(len(CALLS) == 1, "פעם שנייה — מהמטמון, בלי קריאה")
CACHE.clear()
RESP["r"] = R(False, {})
check(st("050")["status"] == "expired", "טוקן נדחה — expired")
CACHE.clear(); CALLS.clear()
RESP["r"] = R(True, {"access_token": "t", "scope": "openid email https://www.googleapis.com/auth/calendar.events"})
CACHE["gcal_noscope:a@b.c"] = "12345678"
check(st("050")["status"] == "noscope" and not CALLS, "יצירת אירוע נכשלה על הרשאה — noscope בלי בקשה")
CACHE["gcal_noscope:a@b.c"] = "OLDTOKEN"
check(st("050")["status"] == "ok", "אחרי חיבור מחדש (טוקן חדש) — הסימון הישן לא חל")
print("FAIL" if fails else "OK"); sys.exit(1 if fails else 0)

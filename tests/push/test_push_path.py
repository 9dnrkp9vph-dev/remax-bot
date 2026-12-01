"""[PUSH-OPEN 01/12] פוש עם נתיב: השדה data.path נשלח ל-OneSignal רק כשיש נתיב פנימי תקין."""
import ast, glob, os, types
ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
SRC = next(t for t in (open(f, encoding="utf-8").read() for f in sorted(glob.glob(os.path.join(ROOT, "*.py"))))
           if "def _send_push_raw(" in t)
fn = next(n for n in ast.parse(SRC).body if isinstance(n, ast.FunctionDef) and n.name == "_send_push_raw")
sent = []
class R:
    status_code = 200; ok = True; text = "{}"
class Req:
    @staticmethod
    def post(url, headers=None, json=None, timeout=None):
        sent.append(json); return R()
g = {"requests": Req, "ONESIGNAL_APP_ID": "app", "ONESIGNAL_REST_KEY": "k", "OWNER_PUSH_ID": "o",
     "_quiet_mode": lambda: False, "_quiet_hours": lambda: False, "_switch_off": lambda x: False,
     "log": types.SimpleNamespace(info=print, error=print), "_PUSH_LAST": {}}
exec(compile(ast.Module([fn], []), "x", "exec"), g)
f = g["_send_push_raw"]
assert f("t", "b", ["1"], "/v2/newborn?k=id%3A5") and sent[-1]["data"] == {"path": "/v2/newborn?k=id%3A5"}
assert f("t", "b", ["1"]) and "data" not in sent[-1]
assert f("t", "b", ["1"], "https://other.example/x") and "data" not in sent[-1]   # רק נתיב פנימי
assert '"/v2/newborn?k=" + __import__("urllib.parse").parse.quote(k, safe="")' in SRC
assert '"/v2/newborn?f=new"' in SRC
E = open(os.path.join(ROOT, "effie_v2.py"), encoding="utf-8").read()
assert "var NB_PIN = " in E and "function nbUnpin()" in E and "&& NB_PIN){" in E
print("ok push path")

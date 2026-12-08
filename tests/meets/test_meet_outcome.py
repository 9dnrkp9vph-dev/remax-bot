# -*- coding: utf-8 -*-
"""[MEETS-SPLIT 09/12] 'ביקרתי בנכס' / 'לא התקיימה' / 'דיברתי איתו' — outcome על /api/newborn/status/done.
python3 tests/meets/test_meet_outcome.py"""
import ast, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "api_newborn_status_done")
fn.decorator_list = []
code = ast.get_source_segment(src, fn)
code = code[code.index("def "):]
CFG, LOG, ST = {}, [], {"body": {}}


class Req:
    def get_json(self, silent=True): return ST["body"]


def mutate(f):
    f(CFG); return True, None


ns = dict(request=Req(), jsonify=lambda *a, **k: (a[0] if a else k),
          _web_auth=lambda: {"name": "מנהל", "role": "admin", "phone": "0500000000"},
          _load_config=lambda: CFG, _config_mutate=mutate, _nb_result_bump=lambda: None,
          _log_activity=lambda *a: LOG.append(a), gcal_delete_event=lambda a, b: None,
          _sign_now_iso=lambda: "2026-12-09T10:00")
exec(code, ns)
api = ns["api_newborn_status_done"]
fails = []


def check(c, m):
    print(("  ✓ " if c else "  ✗ ") + m)
    if not c: fails.append(m)


def reset():
    CFG.clear(); LOG.clear()
    CFG["nbStatus"] = {"k1": {"status": "meeting", "agent": "עוז", "addr": "ורד 28", "cal": [{"id": "e"}]}}


def call(body):
    ST["body"] = body
    r = api()
    return r[0] if isinstance(r, tuple) else r


reset(); r = call({"skey": "k1", "done": True, "outcome": "visited"})
rec = CFG["nbStatus"]["k1"]
check(r.get("ok") and r.get("outcome") == "visited", "תשובה עם outcome")
check(rec.get("done") is True and rec.get("outcome") == "visited", "נשמר ביקרתי")
check("ביקרתי" in " ".join(str(x) for x in LOG[-1]), "יומן פעילות: ביקרתי בנכס")
reset(); call({"skey": "k1", "done": True, "outcome": "no_show"})
check(CFG["nbStatus"]["k1"].get("outcome") == "no_show", "לא התקיימה נשמר")
reset(); call({"skey": "k1", "done": True, "outcome": "bogus"})
check(CFG["nbStatus"]["k1"].get("outcome") == "", "ערך לא מוכר → ריק")
call({"skey": "k1", "done": True, "outcome": "talked"})
call({"skey": "k1", "done": False})
rec = CFG["nbStatus"]["k1"]
check(rec.get("done") is False and rec.get("outcome") == "", "החזרה לפעיל מנקה outcome")
print("FAIL" if fails else "OK")
sys.exit(1 if fails else 0)

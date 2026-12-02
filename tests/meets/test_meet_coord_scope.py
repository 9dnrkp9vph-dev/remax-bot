# -*- coding: utf-8 -*-
"""[MEET-COORD 02/12] מתאמת: שלה + מה שתיאמה + הצוות שלה, בלי מה שמתאמת אחרת תיאמה."""
import ast, os
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "app.py"), encoding="utf-8").read()
W = ("_meet_by_me", "_coord_ids", "_meet_shown")
fns = [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name in W]
CC = {"111111111": {"name": "נוי"}, "222222222": {"name": "הודיה"}}
ns = dict(_last9=lambda p: str(p)[-9:], _canon_key=lambda n: str(n or "").strip(), _GENERIC_NAMES=("מנהל", "סוכן", ""),
          _coordinators_all=lambda: CC, _load_config=lambda: {"roles": {"0333333333": "coordinator"}},
          _name_for_phone=lambda p: {"333333333": "נטלי"}.get(p, ""))
exec(compile(ast.Module(body=fns, type_ignores=[]), "x", "exec"), ns)
ids, sh = ns["_coord_ids"](), ns["_meet_shown"]
me, team = {"name": "נוי", "role": "coordinator", "phone": "0111111111"}, {"נוי", "רויטל"}
M = lambda agent, by, ph="", s=me, al=team: sh(s, {"agent": agent, "by": by, "by_phone": ph}, al, ids)


def test_scope():
    assert M("רויטל", "נוי", "111111111") and M("חי", "נוי", "111111111"), "מה שתיאמה — גם מחוץ לצוות"
    assert M("חי", "מנהל", "111111111"), "תיאמה כשהייתה מחוברת כמנהל"
    assert M("רויטל", "רויטל", "9") and M("נוי", "הודיה", "222222222"), "הסוכן קבע לעצמו / פגישה שלה"
    assert not M("רויטל", "הודיה", "222222222") and not M("רויטל", "הודיה") and not M("רויטל", "נטלי", "333333333"), "מתאמת אחרת"
    assert not M("רויטל", "מנהל", "222222222"), "מתאמת אחרת שהייתה מחוברת כמנהל"
    assert not M("חי", "חי", "9") and not M("חי", "הודיה") and not M("חי", "מנהל"), "מחוץ לצוות"
    assert M("חי", "הודיה", al=None), "מנהל — הכל"
    ag = {"name": "רויטל", "role": "agent", "phone": "0999999999"}
    assert M("רויטל", "הודיה", "222222222", ag, {"רויטל"}) and not M("חי", "חי", "9", ag, {"רויטל"}), "סוכן — שלו"


if __name__ == "__main__":
    test_scope()
    print("OK")

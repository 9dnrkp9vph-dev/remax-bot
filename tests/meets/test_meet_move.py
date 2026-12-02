# -*- coding: utf-8 -*-
import copy, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import meet_move as M
canon = lambda n: "".join(str(n or "").split())
l9 = lambda p: str(p)[-9:]
R = lambda pk, agent, ph="500000001", date="2026-11-04T10:00": {"status": "meeting", "agent": agent, "pkey": pk, "by": "נוי רבן", "by_phone": ph,
                                                              "date": date, "meeting_at": 5, "cal": [{"id": "e"}]}


def test_move_and_undo():
    nb = {"נוירבן::id:57709313": R("id:57709313", "נוי רבן"), "מנהל::id:57699706": R("id:57699706", "מנהל"),
          "נוירבן::id:57711731": R("id:57711731", "נוי רבן"), "רויטלגל::id:57711731": R("id:57711731", "רויטל גל", date="2026-11-30T16:00"),
          "נוירבן::id:57694101": R("id:57694101", "נוי רבן", ph="599999999"), "נוירבן::id:1": R("id:1", "נוי רבן")}
    cfg = {"nbStatus": nb, "v2_contest_ledger": {"c": {"נוירבן::id:57709313": {"agent": "נוי רבן", "by": "נוי רבן"}}}}
    before = copy.deepcopy(cfg)
    rows = M.plan(nb, {"נוירבן", "מנהל"}, {"500000001"}, canon, l9)
    assert len(rows) == 3 and [r[3] for r in rows].count(True) == 1, rows
    assert M.apply(cfg, rows) == 3
    n = cfg["nbStatus"]
    assert len(n) == 6 and n["רויטלגל::id:57711731"]["date"] == "2026-11-30T16:00", "לא נדרס"
    x = n["רויטלגל::id:57711731#2"]
    assert x["agent"] == "רויטל גל" and x["by"] == "נוי רבן" and x["meeting_at"] == 5 and x["cal"] and x["pkey"].endswith("#2")
    assert n["בינימיןאביטן::id:57699706"]["agent"] == "בינימין אביטן" and "נוירבן::id:57694101" in n and "נוירבן::id:1" in n
    assert list(cfg["v2_contest_ledger"]["c"]) == ["חיחייםאלבז::id:57709313"], "תחרות: אותה פגישה, פעם אחת"
    assert M.plan(n, {"נוירבן", "מנהל"}, {"500000001"}, canon, l9) == [], "ריצה חוזרת — כלום"
    assert M.undo(cfg) == 3 and cfg["nbStatus"] == before["nbStatus"] and cfg["v2_contest_ledger"] == before["v2_contest_ledger"]


if __name__ == "__main__":
    test_move_and_undo(); print("OK")

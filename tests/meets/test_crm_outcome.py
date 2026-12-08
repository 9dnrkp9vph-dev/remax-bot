# -*- coding: utf-8 -*-
"""[MEETS-SPLIT 09/12] CRM פגישות — עמודת 'התקיימה?' ותצוגות התקיימו / לא התקיימו.
python3 tests/meets/test_crm_outcome.py"""
import os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import effie_v2 as E  # noqa: E402

fails = []


def check(c, m):
    print(("  ✓ " if c else "  ✗ ") + m)
    if not c: fails.append(m)


STS = {"v": {"status": "meeting", "agent": "עוז", "done": True, "outcome": "visited"},
       "old": {"status": "meeting", "agent": "עוז", "done": True},
       "ns": {"status": "meeting", "agent": "עוז", "done": True, "outcome": "no_show"},
       "fu": {"status": "followup", "agent": "עוז", "done": True, "outcome": "talked"},
       "open": {"status": "meeting", "agent": "עוז"}}
recs = {r["key"][2:]: r for r in E.crm_meeting_records(STS)}
check(recs["v"]["outcome"] == "התקיימה", "ביקרתי → התקיימה")
check(recs["old"]["outcome"] == "התקיימה", "פגישה ישנה שסומנה בוצע → התקיימה")
check(recs["ns"]["outcome"] == "לא התקיימה", "לא התקיימה")
check(recs["fu"]["outcome"] == "" and recs["open"]["outcome"] == "", "פולו-אפ / פתוח — ריק")
check(recs["v"]["state"] == "בוצע" and recs["open"]["state"] == "פתוח", "מצב (state) לא השתנה")
mod = E.CRM_MODULES["meetings"]
check(("outcome", "התקיימה?", "status") in mod["columns"] and "outcome" in mod["default_cols"], "עמודה בברירת המחדל")
vids = [v[0] for v in mod["views"]]
check("visited" in vids and "no_show" in vids, "תצוגות התקיימו / לא התקיימו")
VF = E.CRM_VIEWS["meetings"]
check([k for k, r in recs.items() if VF["visited"](r, 0)] == ["v", "old"], "סינון התקיימו")
check([k for k, r in recs.items() if VF["no_show"](r, 0)] == ["ns"], "סינון לא התקיימו")
print("FAIL" if fails else "OK")
sys.exit(1 if fails else 0)

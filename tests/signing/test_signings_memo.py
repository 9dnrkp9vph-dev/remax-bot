"""[02/12] get_signings נשמר עד שקלט משתנה. python3 tests/signing/test_signings_memo.py"""
import os, sys, warnings; warnings.filterwarnings("ignore")
os.environ.setdefault("WARMUP_ON_BOOT", "0"); os.environ.setdefault("CLAUDE_API_KEY", "dummy-test")
os.environ.setdefault("DEALS_SYNC", "0"); os.environ.setdefault("HOME_WARM", "0")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import app as A
fails = []
def ck(c, m):
    print(("  ✓ " if c else "  ✗ ") + m)
    if not c: fails.append(m)

RAW = [{"agent": "רויטל גל", "client_name": "דנה", "deal_type": "CLIENT_SALE", "address": "הגפן 1",
        "received_at": "2026-12-01T10:00:00", "event_id": "e1", "commission_pct": ""}]
state = {"raw": RAW, "sdt": {}, "cfg": {}}
A.web_fetch_raw = lambda *a, **k: state["raw"]
A._signdoc_times_cached = lambda: state["sdt"]
A._load_config = lambda: state["cfg"]
builds = []
_orig = A._get_signings_build
A._get_signings_build = lambda *a: (builds.append(1), _orig(*a))[1]
A._SIGNINGS_MEMO.clear(); A._RECENT_SIGNS[:] = []; A._RECENT_SIGN_DELS[:] = []

r1 = A.get_signings(); r2 = A.get_signings()
ck(len(builds) == 1 and len(r1) == 1 and r1 == r2, "אותו קלט — חישוב פעם אחת")
r1[0]["client_name"] = "שונה"
ck(A.get_signings()[0]["client_name"] == "דנה", "עותק — שינוי אצל קורא לא נוגע במטמון")
A._recent_signs_add({"agent": "רויטל גל", "client_name": "יוסי", "deal_type": "CLIENT_SALE",
                     "received_at": "2026-12-02T10:00:00", "event_id": "tok1", "address": "התאנה 2"})
r = A.get_signings()
ck(len(builds) == 2 and any(g["client_name"] == "יוסי" for g in r), "חתימה שנשלחה עכשיו מופיעה מיד")
A._recent_signs_mark_signed("tok1", "https://x/s/tok1", "123")
r = A.get_signings()
ck(len(builds) == 3 and any(g.get("commission_pct") == "https://x/s/tok1" for g in r), "חתימה — 'נחתם' מיד")
A._recent_sign_del_add("e1", "2026-12-01T10:00:00", "דנה")
r = A.get_signings()
ck(len(builds) == 4 and not any(g["client_name"] == "דנה" for g in r), "מחיקה — נעלמת מיד")
state["cfg"] = {"v2_sign_edits": {"tok1": {"notes": "x", "ts": 5}}}
A.get_signings()
ck(len(builds) == 5, "עריכת טופס — חישוב מחדש")
state["raw"] = list(RAW)
A.get_signings()
ck(len(builds) == 6, "עותק חדש מהמקור — חישוב מחדש")
A.get_signings(); A.get_signings("01/11/2026", "31/12/2026")
ck(len(builds) == 7, "טווח תאריכים אחר — מפתח משלו")
print("FAIL" if fails else "OK", len(fails)); sys.exit(1 if fails else 0)

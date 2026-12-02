"""[02/12] web_fetch_raw: עותק שפג (עד 30 דק') מוגש מיד והמשיכה ברקע. python3 tests/signing/test_raw_swr.py"""
import os, sys, time, warnings; warnings.filterwarnings("ignore")
os.environ.setdefault("WARMUP_ON_BOOT", "0"); os.environ.setdefault("CLAUDE_API_KEY", "dummy-test")
os.environ.setdefault("DEALS_SYNC", "0"); os.environ.setdefault("HOME_WARM", "0")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import app as A
fails = []
def ck(c, m):
    print(("  ✓ " if c else "  ✗ ") + m)
    if not c: fails.append(m)
calls = []
def slow(t, frm="01/01/2020", to="31/12/2099"):
    calls.append(t); time.sleep(0.5); return [{"new": 1}]
A._web_fetch_raw_uncached = slow
K = "raw:חתימות:01/01/2020:31/12/2099"
A._cache_clear(K)
t = time.time(); r = A.web_fetch_raw("חתימות")
ck(r == [{"new": 1}] and time.time() - t >= 0.5, "בלי עותק — מחכים למקור כמו קודם")
with A._TTL_LOCK: A._TTL_CACHE[K] = (time.time() - 300, [{"old": 1}])
t = time.time(); r = A.web_fetch_raw("חתימות"); r2 = A.web_fetch_raw("חתימות")
ck(r == [{"old": 1}] and r2 == [{"old": 1}] and time.time() - t < 0.2, "עותק שפג — מוגש מיד")
time.sleep(0.8)
ck(A.web_fetch_raw("חתימות") == [{"new": 1}] and len(calls) == 2, "משיכה אחת ברקע, והעותק התעדכן")
with A._TTL_LOCK: A._TTL_CACHE[K] = (time.time() - 4000, [{"old": 1}])
t = time.time(); r = A.web_fetch_raw("חתימות")
ck(r == [{"new": 1}] and time.time() - t >= 0.5, "עותק ישן מחצי שעה — מחכים למקור")
print("FAIL" if fails else "OK", len(fails)); sys.exit(1 if fails else 0)

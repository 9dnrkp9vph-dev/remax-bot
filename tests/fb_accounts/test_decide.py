import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import fb_accounts as F

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

c = lambda s: " ".join(str(s).split())
recs = [{"agent": "אלי", "account": "eli", "status": "connected"},
        {"agent": "יהודית", "account": "a5", "status": "none", "fallback": True},
        {"agent": "נדב", "account": "nadav", "status": "paused", "fallback": True},
        {"agent": "רויטל", "account": "a6", "status": "error", "fallback": True}]
ck(F.decide_account(["אלי", "יהודית"], recs, "eyal", c) == "eli", "first connected")
ck(F.decide_account(["יהודית", "אלי"], recs, "eyal", c) == "eli", "connected wins over fallback")
ck(F.decide_account(["יהודית"], recs, "eyal", c) == "eyal", "fallback on")
ck(F.decide_account(["נדב"], recs, "eyal", c) is None, "paused -> skip even with fallback")
ck(F.decide_account(["רויטל"], recs, "eyal", c) == "eyal", "error = not connected -> switch decides")
ck(F.decide_account(["זר"], recs, "eyal", c) is None, "unknown -> skip")
ck(F.decide_account([], recs, "eyal", c) is None, "no agent -> skip")
print("OK", n)

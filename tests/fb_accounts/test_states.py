import os, sys, tempfile, threading
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import fb_accounts as F

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

r = {}
ck(F.submit(r, agent9="541234567", agent="נדב", profile_url="", consent_v="2", now=100) == "requested", "")
ck(r["status"] == "pending_approval" and r["account"] == "a541234567" and r["consent_ts"] == 100, r)
ck(F.action(r) == "none", "nothing to do before approval")
ck(not any(k in r for k in ("pw", "login", "login_masked")), "no credential fields on submit: %r" % r)
ck(F.approve(r, 200) == "approved" and F.action(r) == "connect", "")
ck(F.bot_status(r, "needs_code", {}, 300) == "needs_code", "")
F.put_code(r, "C", 310)
ck(F.public_view(r)["has_code"] is True and "code" not in F.public_view(r), "has_code view")
ck(F.take_code(r, 320) == "C" and F.take_code(r, 321) is None, "code once")
F.put_code(r, "C2", 400); ck(F.take_code(r, 400 + 601) is None and not r.get("code"), "code TTL 600")
ck(F.bot_status(r, "connected", {"profile_name": "Nadav R"}, 500) == "connected", "")
ck(not r.get("code"), "code wiped on connected")
pv = F.public_view(r)
ck("pw" not in pv and "login" not in pv and "login_masked" not in pv and "outbox" not in pv, pv)
F.request_disconnect(r, 600); ck(F.action(r) == "disconnect", "")
ck(F.bot_status(r, "removed", {}, 700) == "removed" and r["status"] == "none", "")
# limits / bad states
r2 = {}
for i in range(3):
    F.submit(r2, agent9="1", agent="x", profile_url="", consent_v="1", now=10 + i); F.reject(r2, 10 + i)
try: F.submit(r2, agent9="1", agent="x", profile_url="", consent_v="1", now=20); ck(False, "4th submit")
except F.LimitError: ck(True, "")
ck(F.submit(r2, agent9="1", agent="x", profile_url="", consent_v="1", now=20 + 86400 + 5) == "requested", "window slides")
try: F.submit(r2, agent9="1", agent="x", profile_url="", consent_v="1", now=20 + 86400 + 6); ck(False, "submit while pending")
except F.StateError: ck(True, "")
try: F.put_code({"status": "connected"}, "C", 1); ck(False, "code wrong state")
except F.StateError: ck(True, "")
try: F.bot_status({}, "bogus", {}, 1); ck(False, "bad status")
except F.StateError: ck(True, "")
try: F.approve({"status": "none"}, 1); ck(False, "approve from none")
except F.StateError: ck(True, "")
r5 = {"status": "needs_code"}
for i in range(5): F.put_code(r5, "c", 1000 + i)
try: F.put_code(r5, "c", 1010); ck(False, "6th code")
except F.LimitError: ck(True, "")
ck(len(r5["code_puts"]) == 5, "limit list")
# bot_status: code always deleted, error message trimmed, paused
r6 = {"status": "needs_code", "code": "Z", "code_ts": 1}
F.bot_status(r6, "paused", {"paused_until": "2026-12-10"}, 5)
ck(not r6.get("code") and r6["paused_until"] == "2026-12-10" and r6["status"] == "paused", r6)
F.bot_status(r6, "error", {"message": "x" * 500}, 6)
ck(len(r6["message"]) == 300, "error trimmed")
# sweep: אין יותר תפוגת סיסמה — אושר נשאר אושר; שדות סיסמה ישנים נמחקים (הגירה)
r3 = {"status": "approved", "pw": "v1:X", "login": "a@example.com", "login_masked": "a***@example.com", "approved_ts": 0}
ck(F.sweep(r3, 30 * 86400) is None and r3["status"] == "approved", "approved never expires: %r" % r3)
ck(not any(k in r3 for k in ("pw", "login", "login_masked")), "legacy credential fields stripped: %r" % r3)
ck(not hasattr(F, "credentials_allowed") and not hasattr(F, "PW_TTL") and not hasattr(F, "mask_login"), "password helpers removed")
try: F.submit({}, agent9="1", agent="x", login="l", pw_blob="p", profile_url="", consent_v="2", now=1); ck(False, "submit must not take a password")
except TypeError: ck(True, "")
r4 = {"status": "needs_device", "device_ts": 0, "updated_ts": 0}
ck(F.sweep(r4, 1801) == "error", "device timeout 30m")
ck(F.sweep({"status": "connected"}, 10 ** 9) is None, "sweep noop")
# needs_code בלי קוד יותר מ-12 דקות → error (הבוט מחכה לקוד רק CODE_TTL = 10 דקות; 2 דקות מרווח)
ck(F.CODE_WAIT_TTL == 720 and F.CODE_TTL == 600, (F.CODE_WAIT_TTL, F.CODE_TTL))
rc = {"status": "approved", "agent9": "1", "account": "a1", "approved_ts": 1000}
F.bot_status(rc, "needs_code", {}, 1000)
ck(rc.get("code_wait_ts") == 1000 and F.public_view(rc).get("code_wait_ts") == 1000, "code_wait_ts set + public")
ck(F.sweep(rc, 1000 + 719) is None and rc["status"] == "needs_code", "still waiting at 11:59")
ck(F.sweep(rc, 1000 + 721) == "error" and rc["status"] == "error"
   and "קוד" in rc["message"] and "לחץ נסה שוב" in rc["message"], rc)
# קוד שהוזן לאחרונה מאריך את ההמתנה (הבוט באמצע הכניסה)
rc2 = {"status": "approved", "agent9": "1", "account": "a1", "approved_ts": 1000}
F.bot_status(rc2, "needs_code", {}, 1000); F.put_code(rc2, "C", 2700); F.take_code(rc2, 2710)
ck(F.sweep(rc2, 1000 + 1900) is None and rc2["status"] == "needs_code", "recent code put extends wait")
ck(F.sweep(rc2, 2700 + 721) == "error", "then times out")
# קוד שמור ותקף — לא פג
rc3 = {"status": "needs_code", "agent9": "1", "code_wait_ts": 0, "code": "C", "code_ts": 1795, "approved_ts": 0}
ck(F.sweep(rc3, 1801) is None and rc3["status"] == "needs_code", "stored valid code keeps it (past the wait, code still valid)")
# רשומה ישנה בלי code_wait_ts — מקבלת חותמת עכשיו ולא נכשלת מיד
rc4 = {"status": "needs_code", "agent9": "1", "updated_ts": 0, "approved_ts": 0}
ck(F.sweep(rc4, 5000) is None and rc4["code_wait_ts"] == 5000, "legacy gets timestamp")
ck(F.sweep(rc4, 5000 + 721) == "error", "legacy times out later")
# יציאה מ-needs_code מוחקת את החותמת
rc5 = {"status": "needs_code", "agent9": "1", "code_wait_ts": 5}
F.bot_status(rc5, "connected", {}, 6); ck("code_wait_ts" not in rc5, "cleared on leave")
# fix 1: action()
ra = {"status": "approved", "agent9": "1"}
ck(F.action(ra) == "connect", "approved")
F.bot_status(ra, "needs_code", {}, 10)
ck(F.action(ra) == "none", "needs_code w/o code")
F.put_code(ra, "C", 11); ck(F.action(ra) == "connect", "needs_code with code")
F.bot_status(ra, "needs_device", {}, 20); ck(F.action(ra) == "none", "needs_device waits")
F.device_ack(ra, 25); ck(F.action(ra) == "connect", "after ack")
F.bot_status(ra, "needs_device", {}, 30); ck(F.action(ra) == "none", "new report resets ack")
# fix 2: guards
rd = {"status": "disconnecting", "agent9": "1"}
ck(F.bot_status(rd, "connected", {}, 5) is None and rd["status"] == "disconnecting", "disconnecting ignores")
rp = {"status": "pending_approval", "agent9": "1"}
ck(F.bot_status(rp, "connected", {}, 5) is None and rp["status"] == "pending_approval", "pending ignores")
rn = {"status": "none", "agent9": "1"}
ck(F.bot_status(rn, "needs_code", {}, 5) is None and rn["status"] == "none", "none ignores")
ck(F.bot_status(rn, "removed", {}, 6) is None and rn["status"] == "none", "removed on none = repeat, no event")
# תיקון ביקורת 2: removed חוזר/מאוחר לא שולח הודעה כפולה ולא מוחק בקשה חדשה
rr = {"status": "connected", "agent9": "1", "account": "a1"}
ck(F.bot_status(rr, "removed", {}, 7) == "removed" and rr["status"] == "none", "first removed")
snap = dict(rr)
ck(F.bot_status(rr, "removed", {}, 8) is None and rr == snap, "retried removed: no event, no change")
rq = {"status": "pending_approval", "agent9": "1", "account": "a1", "requested_ts": 50}
snap = dict(rq)
ck(F.bot_status(rq, "removed", {}, 9) is None and rq == snap, "late removed keeps fresh request")
for st0 in ("disconnecting", "connected", "paused", "error", "approved", "needs_code", "needs_device"):
    rx = {"status": st0, "agent9": "1", "account": "a1"}
    ck(F.bot_status(rx, "removed", {}, 10) == "removed" and rx["status"] == "none", st0)
ck(F.bot_status({"status": "disconnecting", "agent9": "1"}, "removed", {}, 6) == "removed", "disc->removed")
ru = {"account": "eyal"}
ck(F.bot_status(ru, "connected", {}, 5) == "connected" and ru["status"] == "connected", "unlinked accepts")
# fix 3: payload fields
rm = {"status": "approved", "agent9": "1"}
ck(F.bot_status(rm, "needs_code", {"message": "m" * 400}, 5) == "needs_code" and len(rm["message"]) == 300, "msg needs_code")
ck(F.bot_status(rm, "needs_code", {"message": "m" * 400}, 6) == "needs_code", "repeat needs_code event")
F.bot_status(rm, "needs_device", {"message": "ok?"}, 7); ck(rm["message"] == "ok?", "msg needs_device")
F.bot_status(rm, "connected", {"profile_name": "N", "groups_pending": 1, "profile_url": "https://fb.example/x"}, 8)
ck("message" not in rm and rm["groups_pending"] is True and rm["profile_url"] == "https://fb.example/x", rm)
F.bot_status(rm, "paused", {"message": "limited", "paused_until": "d"}, 9); ck(rm["message"] == "limited", "msg paused")
F.bot_status(rm, "connected", {}, 10); ck("message" not in rm, "stale msg cleared")
# detail (2FA): לאן נשלח הקוד / על איזה מספר ללחוץ. נשמר רק ב-needs_code/needs_device, עד 200 תווים;
# כל דיווח חדש מחליף אותו (בלי detail — נמחק), כך שהסוכן רואה רק את הבקשה האחרונה
rdt = {"status": "approved", "agent9": "1", "account": "a1"}
F.bot_status(rdt, "needs_code", {"detail": "SMS ל-05xxxxx89  " + "x" * 300}, 1)
ck(len(rdt["detail"]) == 200 and rdt["detail"].startswith("SMS ל-05xxxxx89"), rdt.get("detail"))
ck(F.public_view(rdt)["detail"] == rdt["detail"], "detail is public")
F.put_code(rdt, "C", 2)
ck(F.bot_status(rdt, "needs_code", {"detail": "WhatsApp"}, 3) == "needs_code" and rdt["detail"] == "WhatsApp"
   and not rdt.get("code") and rdt["code_wait_ts"] == 3, ("new request replaces detail, drops code, restarts wait", rdt))
F.bot_status(rdt, "needs_code", {}, 4); ck("detail" not in rdt, "report without detail clears the old one")
F.bot_status(rdt, "needs_device", {"detail": "לחץ על 47"}, 5); ck(rdt["detail"] == "לחץ על 47", rdt)
F.bot_status(rdt, "needs_device", {"detail": 12345}, 6); ck(rdt["detail"] == "12345", "non-string detail coerced")
F.bot_status(rdt, "connected", {"detail": "x"}, 7); ck("detail" not in rdt and "detail" not in F.public_view(rdt), "detail only while waiting")
F.bot_status(rdt, "error", {"message": "צריך אימות פנים בפייסבוק", "detail": "x"}, 8)
ck("detail" not in rdt and rdt["message"] == "צריך אימות פנים בפייסבוק", rdt)

# מתג "פעיל" שורד ניתוק: כבוי → ניתוק → removed → עדיין כבוי
ri = {"status": "connected", "agent9": "1", "account": "a1", "active": False, "fallback": True}
F.request_disconnect(ri, 1); F.bot_status(ri, "removed", {}, 2)
ck(ri["status"] == "none" and ri["active"] is False and ri["fallback"] is True, ("active kept after removed", ri))

# ניסיון חוזר אחרי שגיאה: מי שאייל כבר אישר (ובאותה גרסת הסכמה) חוזר ישר ל"אושר", בלי אישור חדש
rt = {}
F.submit(rt, agent9="1", agent="x", consent_v=F.CONSENT_V, now=100); F.approve(rt, 110)
F.bot_status(rt, "needs_code", {}, 120)
ck(F.sweep(rt, 120 + F.CODE_WAIT_TTL + 1) == "error" and F.can_retry(rt), rt)
ck(F.public_view(rt)["can_retry"] is True, "can_retry public")
ck(F.submit(rt, agent9="1", agent="x", consent_v=F.CONSENT_V, now=5000) == "retry", rt)
ck(rt["status"] == "approved" and F.action(rt) == "connect" and len(rt["submits"]) == 2 and "message" not in rt, rt)
ck(F.public_view(rt)["can_retry"] is False, "no retry outside error")
# גרסת הסכמה אחרת → בקשה רגילה שממתינה לאישור
rv = {"status": "error", "agent9": "1", "approved_ts": 1, "consent_v": "1"}
ck(not F.can_retry(rv) and F.submit(rv, agent9="1", agent="x", consent_v=F.CONSENT_V, now=10) == "requested"
   and rv["status"] == "pending_approval", rv)
# ניתוק אמיתי עובר דרך removed (מוחק approved_ts) → בקשה אחרי ניתוק שוב צריכה אישור
F.request_disconnect(rt, 6000); F.bot_status(rt, "removed", {}, 6001)
ck("approved_ts" not in rt, rt)
F.bot_status(rt, "error", {"message": "x"}, 6002)   # (מתעלמים — רשומה של סוכן ב-none)
ck(F.submit(rt, agent9="1", agent="x", consent_v=F.CONSENT_V, now=6003) == "requested" and rt["status"] == "pending_approval", rt)
# מגבלת השליחות חלה גם על ניסיון חוזר
rl = {"status": "error", "agent9": "1", "approved_ts": 1, "consent_v": F.CONSENT_V, "submits": [10, 11, 12]}
try: F.submit(rl, agent9="1", agent="x", consent_v=F.CONSENT_V, now=13); ck(False, "retry limit")
except F.LimitError: ck(True, "")

# Store
d = tempfile.mkdtemp()
p = os.path.join(d, "fb.json")
S = F.Store(p)
ck(S.all() == {}, "missing file")
ts = [threading.Thread(target=lambda i=i: S.mutate(lambda a: a.setdefault("k%d" % i, {"i": i}))) for i in range(20)]
[t.start() for t in ts]; [t.join() for t in ts]
ck(len(S.all()) == 20 and len(F.Store(p).all()) == 20, "20 threads no lost update")
# תיקון ביקורת 4: קובץ פגום לא נדרס — נשמר עותק בצד ונזרקת שגיאה
open(p, "w").write("{not json")
try: F.Store(p).all(); ck(False, "corrupt all() must raise")
except F.StoreError: ck(True, "")
try: F.Store(p).mutate(lambda a: a.update(z={}) or "ret"); ck(False, "corrupt mutate must raise")
except F.StoreError: ck(True, "")
ck(open(p).read() == "{not json", "corrupt file preserved, not overwritten")
baks = [f for f in os.listdir(d) if f.startswith("fb.json.bad-")]
ck(len(baks) == 1 and open(os.path.join(d, baks[0])).read() == "{not json", baks)
open(p, "w").write("[1, 2]")   # JSON תקין אבל לא מילון — גם פגום
try: F.Store(p).mutate(lambda a: None); ck(False, "non-dict must raise")
except F.StoreError: ck(True, "")
ck(open(p).read() == "[1, 2]", "non-dict preserved")
p2 = os.path.join(d, "missing.json")
ck(F.Store(p2).all() == {} and F.Store(p2).mutate(lambda a: a.update(z={}) or "ret") == "ret"
   and "z" in F.Store(p2).all(), "missing file -> empty, mutate creates")
print("OK", n)

import base64, os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import fb_accounts as F

n = 0
def ck(cond, msg=""):
    global n
    if not cond:
        print("FAIL", msg); sys.exit(1)
    n += 1

k = base64.b64encode(os.urandom(32)).decode()
key = F.load_key({"FB_CRED_KEY": k})
ck(len(key) == 32, "key 32")
ck(F.load_key({}) is None and F.load_key({"FB_CRED_KEY": "short"}) is None, "bad key -> None")
b1, b2 = F.encrypt(key, "pw!"), F.encrypt(key, "pw!")
ck(b1 != b2 and b1.startswith("v1:"), "random nonce")
ck(F.decrypt(key, b1) == "pw!", "roundtrip")
ck("pw!" not in b1, "no plaintext")
try:
    F.decrypt(F.load_key({"FB_CRED_KEY": base64.b64encode(os.urandom(32)).decode()}), b1); ck(False, "wrong key")
except ValueError:
    ck(True, "")
ck(F.mask_login("agent.test@example.com") == "ag***@example.com", F.mask_login("agent.test@example.com"))
ck(F.mask_login("0541234567") == "05*****567", F.mask_login("0541234567"))
ck(F.mask_login("") == "", "empty")
print("OK", n)

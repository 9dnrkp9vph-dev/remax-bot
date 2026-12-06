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
ck(not hasattr(F, "mask_login"), "no login masking — Effie holds no login")
ck(F.load_key({}) is None and F.load_key({"FB_CRED_KEY": "short"}) is None, "bad key -> None")
b1, b2 = F.encrypt(key, "483921"), F.encrypt(key, "483921")
ck(b1 != b2 and b1.startswith("v1:"), "random nonce")
ck(F.decrypt(key, b1) == "483921", "roundtrip")
ck("483921" not in b1, "no plaintext")
try:
    F.decrypt(F.load_key({"FB_CRED_KEY": base64.b64encode(os.urandom(32)).decode()}), b1); ck(False, "wrong key")
except ValueError:
    ck(True, "")
print("OK", n)

"""Facebook agent accounts: credential encryption and masking (pure, no Flask)."""
import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def load_key(env):
    try:
        key = base64.b64decode((env.get("FB_CRED_KEY") or "").strip(), validate=True)
    except Exception:
        return None
    return key if len(key) == 32 else None


def encrypt(key, text):
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, text.encode("utf-8"), None)
    return "v1:" + base64.urlsafe_b64encode(nonce + ct).decode()


def decrypt(key, blob):
    try:
        if not blob.startswith("v1:"):
            raise ValueError("bad format")
        raw = base64.urlsafe_b64decode(blob[3:].encode())
        if len(raw) < 28:
            raise ValueError("too short")
        return AESGCM(key).decrypt(raw[:12], raw[12:], None).decode("utf-8")
    except ValueError:
        raise
    except (InvalidTag, Exception) as e:
        raise ValueError("decrypt failed") from e


def mask_login(s):
    s = (s or "").strip()
    if not s:
        return ""
    if "@" in s:
        user, _, dom = s.partition("@")
        return user[:2] + "***@" + dom
    if s.isdigit() and len(s) > 5:
        return s[:2] + "*" * (len(s) - 5) + s[-3:]
    return s[:2] + "***"

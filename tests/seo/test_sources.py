# tests/seo/test_sources.py — מקורות SEO: GSC, Bing, CSV של AI (בלי רשת)
import os, sys, json, base64
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives import serialization, hashes
import seo_sources as S

n = 0
def ck(c, m):
    global n; assert c, m; n += 1

def b64d(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

class R:
    def __init__(s, code=200, data=None): s.status_code = code; s._d = data
    def json(s): return s._d

# --- JWT ---
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
sa = json.dumps({"client_email": "bot@x.iam.gserviceaccount.com", "private_key": pem, "private_key_id": "kid1"})
seen = {}
def post_tok(url, **kw):
    seen["url"] = url; seen["kw"] = kw
    return R(200, {"access_token": "tok123"})
t = S.gsc_token(sa, 1000, post_tok)
ck(t == "tok123", t)
ck(seen["url"] == "https://oauth2.googleapis.com/token", seen["url"])
form = seen["kw"]["data"]
ck(form["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer", form)
h, c, sig = form["assertion"].split(".")
hdr = json.loads(b64d(h)); cl = json.loads(b64d(c))
ck(hdr["alg"] == "RS256" and hdr["typ"] == "JWT" and hdr["kid"] == "kid1", hdr)
ck(cl["iss"] == "bot@x.iam.gserviceaccount.com" and cl["iat"] == 1000 and cl["exp"] == 4600, cl)
ck(cl["scope"] == "https://www.googleapis.com/auth/webmasters.readonly", cl)
ck(cl["aud"] == "https://oauth2.googleapis.com/token", cl)
key.public_key().verify(b64d(sig), (h + "." + c).encode(), padding.PKCS1v15(), hashes.SHA256())
ck("=" not in form["assertion"], "no padding")
ck(S.gsc_token(sa, 1, lambda u, **k: R(401, {})) is None, "401")
ck(S.gsc_token("not json", 1, post_tok) is None, "bad sa")
def boom(*a, **k): raise RuntimeError("net")
ck(S.gsc_token(sa, 1, boom) is None, "exc")

# --- GSC rows ---
cap = {}
def post_q(url, **kw):
    cap["url"] = url; cap["kw"] = kw
    return R(200, {"rows": [{"keys": ["q1", "/p"], "clicks": 3, "impressions": 40, "ctr": 0.075, "position": 4.2}]})
rows = S.gsc_rows("sc-domain:refamily.co.il", "2026-12-01", "2026-12-07", ["query", "page"], "T", post_q)
ck(rows == [{"keys": ["q1", "/p"], "clicks": 3, "impressions": 40, "ctr": 0.075, "position": 4.2}], rows)
ck(cap["url"] == "https://searchconsole.googleapis.com/webmasters/v3/sites/sc-domain%3Arefamily.co.il/searchAnalytics/query", cap["url"])
body = cap["kw"]["json"]
ck(body["startDate"] == "2026-12-01" and body["endDate"] == "2026-12-07" and body["dimensions"] == ["query", "page"] and body["rowLimit"] == 1000, body)
ck(cap["kw"]["headers"]["Authorization"] == "Bearer T", cap["kw"])
ck(S.gsc_rows("s", "a", "b", ["query"], "T", lambda u, **k: R(403, {})) is None and S.last_error["gsc"] == "HTTP 403", "403")
ck(S.gsc_rows("s", "a", "b", ["query"], "T", boom) is None and S.last_error["gsc"] == "RuntimeError", "exc")
ck(S.gsc_rows("s", "a", "b", ["query"], "T", lambda u, **k: R(200, {})) == [] and S.last_error["gsc"] == "", "no rows")

# --- Bing ---
gc = {}
def get_b(url, **kw):
    gc["url"] = url
    return R(200, {"d": [{"Query": "דירות", "Clicks": 2, "Impressions": 30, "AvgImpressionPosition": 5.5, "AvgClickPosition": 1}]})
b = S.bing_query_stats("https://refamily.co.il/", "KEY", get_b)
ck(b == [{"query": "דירות", "clicks": 2, "impressions": 30, "position": 5.5}], b)
ck(gc["url"].startswith("https://ssl.bing.com/webmaster/api.svc/json/GetQueryStats?"), gc["url"])
ck("apikey=KEY" in gc["url"] and "siteUrl=https%3A%2F%2Frefamily.co.il%2F" in gc["url"], gc["url"])
ck(S.bing_query_stats("s", "K", lambda u, **k: R(500, {})) is None and S.last_error["bing"] == "HTTP 500", "500")
ck(S.bing_query_stats("s", "K", boom) is None and S.last_error["bing"] == "RuntimeError", "exc")
ck(S.bing_query_stats("s", "K", lambda u, **k: R(200, {"d": []})) == [] and S.last_error["bing"] == "", "empty 200")

be, e1 = S.bing_query_stats_e("s", "SECRETKEY", get_b)
ck(e1 == "" and be and be[0]["clicks"] == 2, (be, e1))
ck(S.bing_query_stats_e("s", "SECRETKEY", lambda u, **k: R(401, {})) == (None, "HTTP 401"), "401")
ck(S.bing_query_stats_e("s", "SECRETKEY", boom) == (None, "RuntimeError"), "exc")
ck(S.bing_query_stats_e("s", "SECRETKEY", lambda u, **k: R(200, {"ErrorCode": 3, "Message": "InvalidApiKey SECRETKEY"})) == (None, "invalid key"), "err json")
ck(S.bing_query_stats_e("s", "SECRETKEY", lambda u, **k: R(200, {"ErrorCode": 5, "Message": "Site not verified SECRETKEY"})) == (None, "Bing error 5"), "other code")
ck(S.bing_query_stats_e("s", "SECRETKEY", lambda u, **k: R(200, {"ErrorCode": "x", "Message": "boom"})) == (None, "Bing error"), "no int code")
ck(S.bing_query_stats_e("s", "SECRETKEY", lambda u, **k: R(200, {"ErrorCode": 99, "Message": "Invalid API key"})) == (None, "invalid key"), "msg invalid key")
ck(S.bing_query_stats_e("s", "SECRETKEY", lambda u, **k: R(200, {"d": []})) == ([], ""), "empty")
import logging, io as _io
_h = _io.StringIO(); _lh = logging.StreamHandler(_h); logging.getLogger("seo_sources").addHandler(_lh)
S.bing_query_stats_e("s", "SECRETKEY", lambda u, **k: R(401, {})); S.bing_query_stats_e("s", "SECRETKEY", lambda u, **k: R(200, {"ErrorCode": 3}))
ck("SECRETKEY" not in _h.getvalue(), "key not logged")

# --- CSV ---
daily = '﻿"Date","Citations","Cited Pages"\r\n"6/11/2026 12:00:00 AM","8","1"\r\n"6/12/2026 12:00:00 AM","0","0"\r\n\r\n'
d = S.parse_ai_csv(daily)
ck(d["kind"] == "daily", d)
ck(d["rows"][0] == {"date": "2026-06-11", "citations": 8, "pages": 1}, d)
ck(d["rows"][1]["date"] == "2026-06-12" and len(d["rows"]) == 2, d)
q = '﻿"Grounding Query","Intent","Topic","Citations","Citation Share"\n"דירות להשכרה בקריות","Commercial","Homes for Rent","114","9.43%"\n"רימקס פמילי","Others","Others","18","72.00%"\n\n'
r = S.parse_ai_csv(q)
ck(r["kind"] == "queries" and len(r["rows"]) == 2, r)
ck(r["rows"][0] == {"query": "דירות להשכרה בקריות", "citations": 114, "share": 9.43}, r)
ck(r["rows"][1]["share"] == 72.0, r)
for bad in ("", "a,b,c\n1,2,3\n"):
    try: S.parse_ai_csv(bad); ck(False, "no raise")
    except ValueError: ck(True, "")

# --- OAuth (חשבון Google של בעל המשרד) ---
from urllib.parse import urlsplit, parse_qs
u = S.gsc_auth_url("CID", "https://x.test/v2/crm/seo/gsc/callback", "ST8")
pu = urlsplit(u); qs = {k: v[0] for k, v in parse_qs(pu.query).items()}
ck(pu.scheme + "://" + pu.netloc + pu.path == "https://accounts.google.com/o/oauth2/v2/auth", u)
ck(qs == {"client_id": "CID", "redirect_uri": "https://x.test/v2/crm/seo/gsc/callback", "response_type": "code",
          "scope": "https://www.googleapis.com/auth/webmasters.readonly", "access_type": "offline", "prompt": "consent",
          "include_granted_scopes": "false", "state": "ST8"}, qs)
ex = {}
def post_ex(url, **kw):
    ex["url"] = url; ex["data"] = kw.get("data")
    return R(200, {"access_token": "AT", "refresh_token": "RT", "expires_in": 3599})
ck(S.gsc_exchange_code("CID", "CS", "CODE", "https://r", post_ex) == {"refresh_token": "RT", "access_token": "AT"}, "exchange")
ck(ex["url"] == "https://oauth2.googleapis.com/token" and ex["data"] == {"grant_type": "authorization_code", "code": "CODE",
   "client_id": "CID", "client_secret": "CS", "redirect_uri": "https://r"}, ex)
ck(S.gsc_exchange_code("C", "S", "X", "r", lambda u, **k: R(200, {"access_token": "AT"})) == {"refresh_token": "", "access_token": "AT"}, "no refresh")
ck(S.gsc_exchange_code("C", "S", "X", "r", lambda u, **k: R(400, {"error": "invalid_grant"})) is None and S.last_error["gsc"] == "HTTP 400", "400")
ck(S.gsc_exchange_code("C", "S", "X", "r", boom) is None, "exc")
rf = {}
def post_rf(url, **kw):
    rf["data"] = kw.get("data"); return R(200, {"access_token": "AT2"})
ck(S.gsc_token_from_refresh("CID", "CS", "RT", post_rf) == "AT2", "refresh")
ck(rf["data"] == {"grant_type": "refresh_token", "refresh_token": "RT", "client_id": "CID", "client_secret": "CS"}, rf)
ck(S.gsc_token_from_refresh("C", "S", "R", lambda u, **k: R(400, {})) is None and S.last_error["gsc"] == "HTTP 400", "refresh 400")
ck(S.gsc_token_from_refresh("C", "S", "R", boom) is None and S.last_error["gsc"] == "RuntimeError", "refresh exc")
ck(S.gsc_token_from_refresh_e("C", "S", "R", lambda u, **k: R(400, {"error": "invalid_grant"})) == (None, "invalid_grant"), "revoked")
ck(S.gsc_token_from_refresh_e("C", "S", "R", lambda u, **k: R(200, {"access_token": "X"})) == ("X", ""), "ok_e")
ck(S.gsc_token_e(sa, 1, lambda u, **k: R(401, {})) == (None, "HTTP 401") and S.last_error["gsc"] == "HTTP 401", "sa err")
ck(S.gsc_rows_e("s", "a", "b", ["query"], "T", lambda u, **k: R(403, {})) == (None, "HTTP 403"), "rows_e")
print("OK", n)

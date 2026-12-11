# seo_sources.py — מקורות נתוני SEO: Google Search Console, Bing Webmaster, CSV של AI Performance.
# מודול טהור: post/get מוזרקים (בדיקות בלי רשת); אין ייבוא מ-app.py. לעולם לא רושמים מפתחות/טוקנים ללוג.
import base64, csv, io, json, logging
from datetime import datetime
from urllib.parse import quote, urlencode

log = logging.getLogger("seo_sources")

GSC_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
GSC_TOKEN_URL = "https://oauth2.googleapis.com/token"
GSC_API = "https://searchconsole.googleapis.com/webmasters/v3/sites/"
BING_API = "https://ssl.bing.com/webmaster/api.svc/json/GetQueryStats"
# הכשל האחרון לכל מקור ("" = הקריאה האחרונה הצליחה): "HTTP 403" / שם החריגה. בלי מפתחות ובלי גוף התשובה.
last_error = {"gsc": "", "bing": ""}


def _default_post(url, **kw):
    import requests
    kw.setdefault("timeout", 30)
    return requests.post(url, **kw)


def _default_get(url, **kw):
    import requests
    kw.setdefault("timeout", 30)
    return requests.get(url, **kw)


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def gsc_token(sa_json, now, post=None):
    """טוקן גישה מ-service account (JWT RS256). כשל → None."""
    post = post or _default_post
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        sa = json.loads(sa_json)
        hdr = {"alg": "RS256", "typ": "JWT"}
        if sa.get("private_key_id"):
            hdr["kid"] = sa["private_key_id"]
        claims = {"iss": sa["client_email"], "scope": GSC_SCOPE, "aud": GSC_TOKEN_URL,
                  "iat": int(now), "exp": int(now) + 3600}
        signing = _b64(json.dumps(hdr, separators=(",", ":")).encode()) + "." + \
            _b64(json.dumps(claims, separators=(",", ":")).encode())
        pk = serialization.load_pem_private_key(sa["private_key"].encode(), password=None)
        sig = pk.sign(signing.encode(), padding.PKCS1v15(), hashes.SHA256())
        r = post(GSC_TOKEN_URL, data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                      "assertion": signing + "." + _b64(sig)})
        if r.status_code != 200:
            log.warning("gsc_token: HTTP %s", r.status_code)
            return None
        return (r.json() or {}).get("access_token") or None
    except Exception as e:
        log.warning("gsc_token failed: %s", type(e).__name__)
        return None


def gsc_rows(site, start, end, dims, token, post=None):
    """שורות GSC; כשל HTTP/חריגה → None (ו-last_error), [] רק בתשובת 200 ריקה."""
    post = post or _default_post
    try:
        url = GSC_API + quote(site, safe="") + "/searchAnalytics/query"
        r = post(url, headers={"Authorization": "Bearer " + token},
                 json={"startDate": start, "endDate": end, "dimensions": list(dims), "rowLimit": 1000})
        if r.status_code != 200:
            log.warning("gsc_rows: HTTP %s", r.status_code)
            last_error["gsc"] = "HTTP %s" % r.status_code
            return None
        out = []
        for x in (r.json() or {}).get("rows") or []:
            out.append({"keys": list(x.get("keys") or []), "clicks": x.get("clicks", 0),
                        "impressions": x.get("impressions", 0), "ctr": x.get("ctr", 0),
                        "position": x.get("position", 0)})
        last_error["gsc"] = ""
        return out
    except Exception as e:
        log.warning("gsc_rows failed: %s", type(e).__name__)
        last_error["gsc"] = type(e).__name__
        return None


def bing_query_stats(site, key, get=None):
    """שורה לכל שאילתה לכל יום; כשל HTTP/חריגה → None (ו-last_error), [] רק בתשובת 200 ריקה."""
    get = get or _default_get
    try:
        r = get(BING_API + "?" + urlencode({"siteUrl": site, "apikey": key}))
        if r.status_code != 200:
            log.warning("bing_query_stats: HTTP %s", r.status_code)
            last_error["bing"] = "HTTP %s" % r.status_code
            return None
        out = []
        for x in (r.json() or {}).get("d") or []:
            out.append({"query": x.get("Query", ""), "clicks": x.get("Clicks", 0),
                        "impressions": x.get("Impressions", 0),
                        "position": x.get("AvgImpressionPosition", 0)})
        last_error["bing"] = ""
        return out
    except Exception as e:
        log.warning("bing_query_stats failed: %s", type(e).__name__)
        last_error["bing"] = type(e).__name__
        return None


def _int(s):
    return int(float((s or "0").strip().replace(",", "") or 0))


def parse_ai_csv(text):
    """CSV של Bing AI Performance. daily: Date,Citations,Cited Pages · queries: Grounding Query,...,Citations,Citation Share."""
    text = (text or "").lstrip("﻿")
    rd = list(csv.reader(io.StringIO(text)))
    rd = [r for r in rd if any((c or "").strip() for c in r)]
    if not rd:
        raise ValueError("empty csv")
    head = [h.strip().lstrip("﻿").lower() for h in rd[0]]
    body = rd[1:]
    if head == ["date", "citations", "cited pages"]:
        rows = []
        for r in body:
            d = datetime.strptime(r[0].strip().split(" ")[0], "%m/%d/%Y")
            rows.append({"date": d.strftime("%Y-%m-%d"), "citations": _int(r[1]), "pages": _int(r[2])})
        return {"kind": "daily", "rows": rows}
    if "grounding query" in head and "citations" in head and "citation share" in head:
        iq, ic, isr = head.index("grounding query"), head.index("citations"), head.index("citation share")
        rows = [{"query": r[iq].strip(), "citations": _int(r[ic]),
                 "share": float(r[isr].strip().rstrip("%").replace(",", "") or 0)} for r in body]
        return {"kind": "queries", "rows": rows}
    raise ValueError("unrecognized csv header")

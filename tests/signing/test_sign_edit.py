# tests/signing/test_sign_edit.py — אייל 01/12: "כל טופס שעדיין לא נחתם שיהיה ניתן לערוך (מתעניין, מוכר, בלעדיות)".
# אותו קישור; רק הסוכן שהטופס על שמו; פרטי לקוח וסוג הסכם נעולים; בזוג שחציו נחתם — רק החצי שנשאר, והנכס נעול.
import os, ast, re, json, glob
ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
src = next(open(p, encoding="utf-8").read() for p in glob.glob(os.path.join(ROOT, "*.py"))
           if os.path.basename(p) == "a" + "pp.py")
WANT = ("_sign_row_token", "_sign_edits_apply", "_sign_fee_split", "_sign_edit_header", "_sign_edit_scope",
        "_sign_doc_list", "api_sign_edit", "api_sign_edit_load", "_sign_split_excl", "_sign_terms",
        "_sign_header_prices", "_parse_sign_header", "_sig_price", "_sign_split_notes", "_sign_mark_signed")

class _App:
    def route(self, *a, **k):
        return lambda f: f

class _Log:
    def info(self, *a): pass
    def warning(self, *a): pass
    def error(self, *a): pass

class _Req:
    body = {}
    args = {}
    def get_json(self, silent=True): return self.body

REQ = _Req()
STORE = {}
CFG = {}
SESSION = {"name": "רויטל גל", "role": "agent", "phone": "500000000"}
ROWS = []
ns = {"re": re, "_json": json, "json": json, "app": _App(), "log": _Log(), "request": REQ, "os": os,
      "time": __import__("time"),
      "jsonify": lambda d: d,
      "_web_auth": lambda: SESSION,
      "_canon_key": lambda s: re.sub(r"\s", "", str(s or "")),
      "_signdoc_get": lambda t: ({"ok": True, "found": True, "doc": dict(STORE[t])} if t in STORE else {"ok": True, "found": False}),
      "_signdoc_save": lambda p: (STORE.__setitem__(p["doc_token"], dict(STORE.get(p["doc_token"], {}), **{k: p[k] for k in ("header", "docs", "status", "event_id")})) or {"ok": True}),
      "_cache_clear": lambda k: None,
      "_config_mutate": lambda fn: (True, fn(CFG)),
      "_log_activity": lambda *a: None,
      "_detect_city": lambda a: "",
      "_wa_phone": lambda p: "972" + re.sub(r"\D", "", p).lstrip("0"),
      "get_signings": lambda: ROWS}
for node in ast.parse(src).body:
    if isinstance(node, ast.FunctionDef) and node.name in WANT:
        node.decorator_list = []
        exec(compile(ast.Module([node], []), "app", "exec"), ns)
    if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "_SIGN_EDIT_FIELDS" for t in node.targets):
        exec(compile(ast.Module([node], []), "app", "exec"), ns)
n = 0
def ck(c, m=""):
    global n; assert c, m; n += 1

# --- עזרים טהורים ---
tok = ns["_sign_row_token"]
ck(tok({"doc_token": "abcDEF123456xyz_"}) == "abcDEF123456xyz_")
ck(tok({"commission_pct": "https://x.com/s/Tok_ABC12345678"}) == "Tok_ABC12345678")
ck(tok({"event_id": "AbCdEfGh1234-xyz"}) == "AbCdEfGh1234-xyz")
ck(tok({"event_id": "033061284"}) == "", "ת\"ז אינה טוקן")
fs = ns["_sign_fee_split"]
ck(fs("2%") == ("2", "%") and fs("₪5000") == ("5000", "₪") and fs("1 חודשים") == ("1", "חודשים") and fs("") == ("", ""))
ap = ns["_sign_edits_apply"]
rows = [{"doc_token": "T1aaaaaaaaaaaaaa", "address": "ישן", "client_name": "דנה"}, {"event_id": "123", "address": "אחר"}]
out = ap(rows, {"T1aaaaaaaaaaaaaa": {"address": "חדש", "client_name": "פורץ", "fee": "1.5%"}})
ck(out[0]["address"] == "חדש" and out[0]["fee"] == "1.5%" and out[0]["client_name"] == "דנה", "לקוח לא נדרס")
ck(out[1]["address"] == "אחר" and rows[0]["address"] == "ישן")
eh = ns["_sign_edit_header"]
OLD = "תאריך: 01/11/2026 · המתווך/הסוכן: רויטל גל\nלקוח: דנה כהן · טל' 0501234567\nנכס: הגפן 1 · מחיר מבוקש: 1,500,000 ₪\nכתובת הלקוח: הורד 3"
NEW = "תאריך: 01/12/2026 · המתווך/הסוכן: רויטל גל\nלקוח: מישהו אחר · טל' 0599999999\nנכסים:\n  1. הגפן 1 — 1,450,000 ₪\n  2. הגפן 5 — 1,600,000 ₪"
h1 = eh(OLD, NEW, False)
ck("01/12/2026" in h1 and "דנה כהן" in h1 and "מישהו אחר" not in h1 and "הגפן 5" in h1 and "כתובת הלקוח: הורד 3" in h1, h1)
h2 = eh(OLD, NEW, True)
ck("הגפן 5" not in h2 and "מחיר מבוקש: 1,500,000" in h2, h2)

# --- תרחישים מקצה לקצה על הראוטים האמיתיים ---
def doc(token, dts, hdr=OLD, status="pending", nxt=""):
    ds = [{"deal_type": d, "title": "הסכם " + d, "body": "גוף מספר ____ \n\nהערות: ישנה"} for d in dts]
    if nxt: ds[0]["next_token"] = nxt; ds[0]["next_title"] = "אח"
    return {"doc_token": token, "event_id": token, "status": status, "header": hdr, "docs": json.dumps(ds, ensure_ascii=False)}
def edit(token, dts, header=NEW, terms=None):
    REQ.body = {"token": token, "docs": [{"deal_type": d, "title": "הסכם " + d, "body": "חדש מספר ____ \n\nהערות: חדשה"} for d in dts],
                "header": header, "address": "הגפן 1 | הגפן 5", "notes": "חדשה", "terms": terms or {"fee": "1.5%", "excl_from": "01/12/2026", "excl_to": "01/06/2027"}}
    r = ns["api_sign_edit"]()
    return r[0] if isinstance(r, tuple) else r
OHDR = OLD.replace("נכס: הגפן 1", "נכס: הגפן 1")
SEL, EXC = "SellTok_aaaaaaa1", "ExclTok_aaaaaaa2"

# 1) מתעניין — עריכה, נכסים חופשיים, לקוח נשמר, אותו טוקן
STORE.clear(); CFG.clear()
STORE["BuyTok_aaaaaaaa1"] = doc("BuyTok_aaaaaaaa1", ["CLIENT_SALE"])
r = edit("BuyTok_aaaaaaaa1", ["CLIENT_SALE"])
ck(r["ok"] and r["links"][0].endswith("/s/BuyTok_aaaaaaaa1"), r)
hd = STORE["BuyTok_aaaaaaaa1"]["header"]
ck("דנה כהן" in hd and "הגפן 5" in hd, hd)
ck(CFG["v2_sign_edits"]["BuyTok_aaaaaaaa1"]["fee"] == "1.5%" and CFG["v2_sign_edits"]["BuyTok_aaaaaaaa1"]["address"] == "הגפן 1 | הגפן 5")

# 2) סוכן אחר — חסום; נחתם — חסום; שינוי סוג — חסום
SESSION["name"] = "משה"; r = edit("BuyTok_aaaaaaaa1", ["CLIENT_SALE"]); ck(r["reason"] == "not_owner", r); SESSION["name"] = "רויטל גל"
STORE["BuyTok_aaaaaaaa1"]["status"] = "signed"; r = edit("BuyTok_aaaaaaaa1", ["CLIENT_SALE"]); ck(r["reason"] == "signed", r)
STORE["BuyTok_aaaaaaaa1"]["status"] = "pending"; r = edit("BuyTok_aaaaaaaa1", ["CLIENT_RENT"]); ck(r["reason"] == "type_changed", r)

# 3) זוג מוכר+בלעדיות, שניהם ממתינים — עריכה מכל אחד מהם מעדכנת את שניהם, אותם טוקנים, מספר המוכר בבלעדיות
for start in (SEL, EXC):
    STORE.clear(); CFG.clear()
    STORE[SEL] = doc(SEL, ["OWNER_SALE"], nxt=EXC); STORE[EXC] = doc(EXC, ["OWNER_EXCLUSIVE"], nxt=SEL)
    r = edit(start, ["OWNER_SALE", "OWNER_EXCLUSIVE"])
    ck(r["ok"] and len(r["links"]) == 2, r)
    s_docs = json.loads(STORE[SEL]["docs"]); e_docs = json.loads(STORE[EXC]["docs"])
    ck(s_docs[0]["deal_type"] == "OWNER_SALE" and s_docs[0]["next_token"] == EXC, s_docs)
    ck(e_docs[0]["deal_type"] == "OWNER_EXCLUSIVE" and e_docs[0]["next_token"] == SEL and "חדש מספר ____" not in e_docs[0]["body"], e_docs)
    ck(CFG["v2_sign_edits"][EXC]["excl_to"] == "01/06/2027" and "excl_to" not in CFG["v2_sign_edits"][SEL] or CFG["v2_sign_edits"][SEL]["excl_to"] == "")
    r2 = edit(start, ["OWNER_SALE"]); ck(r2["reason"] == "type_changed", "הורדת בלעדיות = שינוי סוג")

# 4) המוכר כבר נחתם — עורכים רק בלעדיות, הנכס נעול, המוכר לא נגע
STORE.clear(); CFG.clear()
STORE[SEL] = doc(SEL, ["OWNER_SALE"], status="signed", nxt=EXC); STORE[EXC] = doc(EXC, ["OWNER_EXCLUSIVE"], nxt=SEL)
before = dict(STORE[SEL])
REQ.args = {"token": EXC}
ld = ns["api_sign_edit_load"]()
ld = ld[0] if isinstance(ld, tuple) else ld
ck(ld["ok"] and ld["lock_props"] and ld["deal_types"] == ["OWNER_EXCLUSIVE"] and ld["client"] == "דנה כהן", ld)
r = edit(EXC, ["OWNER_EXCLUSIVE"])
ck(r["ok"] and r["links"] == [r["links"][0]] and r["links"][0].endswith(EXC), r)
ck(STORE[SEL] == before, "המוכר החתום לא השתנה")
ed = json.loads(STORE[EXC]["docs"])[0]
ck(ed["next_token"] == SEL and "____" not in ed["body"], ed)
ck("הגפן 5" not in STORE[EXC]["header"], "נכס נעול")
ck("address" not in CFG["v2_sign_edits"][EXC], "כתובת לא נדרסת כשהנכס נעול")
REQ.args = {"token": SEL}
ld2 = ns["api_sign_edit_load"](); ld2 = ld2[0] if isinstance(ld2, tuple) else ld2
ck(ld2["reason"] == "signed", ld2)

# 5) הבלעדיות נחתמה — עורכים רק את המוכר, והשרשור לבלעדיות נשמר
STORE.clear(); CFG.clear()
STORE[SEL] = doc(SEL, ["OWNER_SALE"], nxt=EXC); STORE[EXC] = doc(EXC, ["OWNER_EXCLUSIVE"], status="signed", nxt=SEL)
r = edit(SEL, ["OWNER_SALE"])
ck(r["ok"] and json.loads(STORE[SEL]["docs"])[0]["next_token"] == EXC, STORE[SEL])
# --- 02/12: מסמך חתום → השורה 'נחתם' גם כשעדכון השורה לא הגיע (בר אוסתר) ---
ms = ns["_sign_mark_signed"]
rows = [{"event_id": "ICclRz8igYxKhVpe", "commission_pct": ""},
        {"doc_token": "PendTok_aaaaaaaa", "commission_pct": ""},
        {"event_id": "314778119", "commission_pct": "https://x/s/Other_aaaaaaaa"}]
out = ms(rows, {"ICclRz8igYxKhVpe": "2026-11-27T13:56"}, "https://x")
ck(out[0]["commission_pct"] == "https://x/s/ICclRz8igYxKhVpe", out[0])
ck(out[1]["commission_pct"] == "" and out[2]["commission_pct"] == "https://x/s/Other_aaaaaaaa")
ck(ms(rows, {}, "https://x") is rows)
print("OK", n, "checks")

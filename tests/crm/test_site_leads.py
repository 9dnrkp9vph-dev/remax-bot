# tests/crm/test_site_leads.py — [07/12 אייל] מודול 'לידים מהאתר': טפסים (שמורים מעכשיו), היסטוריה מיומן הפעילות, סוכן AI (קונים)
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
import _load
from _load import ck
ns = _load.load("crm_site_lead_records", "CRM_VIEWS", "CRM_MODULES", "_crm_day", "crm_query", "_crm_norm", "inv_phone9", "_CRM_LEAD_KINDS")
rec, q = ns["crm_site_lead_records"], ns["crm_query"]
NOW = 1_800_000_000.0
forms = [{"ts": NOW - 600, "kind": "contact", "fields": {"office": "פמילי מוצקין", "name": "דנה כהן", "phone": "0541234567",
                                                          "message": "מחפשת 4 חדרים", "page": "/צור-קשר", "src": "google"}},
         {"ts": NOW - 300, "kind": "value", "fields": {"office": "פמילי ביאליק", "name": "יוסי", "phone": "0529998888",
                                                        "address": "הנרקיס 5", "city": "קרית ביאליק", "when": "בחודשים הקרובים"}},
         {"ts": NOW - 200, "kind": "contact", "fields": {"name": "אייל בדיקה", "phone": "0505709865"}}]
act = [{"ts": NOW - 590, "action": "פנייה מהאתר — צור קשר", "detail": "דנה כהן · /צור-קשר · google"},     # אותה פנייה — לא כפול
       {"ts": NOW - 86400 * 20, "action": "פנייה מהאתר — קריירה", "detail": "קוראל לוי · /קריירה"},       # היסטוריה
       {"ts": NOW - 86400 * 21, "action": "פנייה מהאתר — הערכת שווי", "detail": "בדיקה · /הערכת-שווי"},
       {"ts": NOW - 50, "action": "לחיצה מהאתר — וואטסאפ לסוכן", "detail": "רפי"}]
buyers = [{"name": "רון", "phone": "0501112222", "agent": "אייל שמול", "date": "x1", "search": "3 חדרים במוצקין", "summary": "ליד מהאתר · home"},
          {"name": "לא מהאתר", "phone": "0501113333", "agent": "רפי", "date": "x1", "summary": "שיחה"}]
ep = lambda s: {"x1": NOW - 86400 * 2}.get(s, 0)
out = rec(forms, act, buyers, ep)
by = {r["name"]: r for r in out}
ck(set(by) == {"דנה כהן", "יוסי", "קוראל לוי", "רון"}, sorted(by))
d = by["דנה כהן"]
ck(d["kind"] == "צור קשר" and d["office"] == "פמילי מוצקין" and d["phone"] == "0541234567" and d["message"] == "מחפשת 4 חדרים"
   and d["src"] == "google" and d["date"] == NOW - 600 and d["key"], d)
y = by["יוסי"]
ck(y["kind"] == "הערכת שווי" and y["place"] == "הנרקיס 5, קרית ביאליק" and "בחודשים הקרובים" in y["extra"], y)
k = by["קוראל לוי"]
ck(k["kind"] == "קריירה" and k["phone"] == "" and "במייל" in k["message"] and k["date"] == NOW - 86400 * 20, k)
r = by["רון"]
ck(r["kind"] == "סוכן AI" and r["agent"] == "אייל שמול" and r["message"] == "3 חדרים במוצקין" and r["src"] == "home"
   and r["link"] == "/v2/crm/buyers?q=0501112222", r)
ck(len({x["key"] for x in out}) == len(out), "unique keys")
cnt = lambda v: q(out, "", {"view": v}, "date", "desc", 1, 50, NOW, module="leads")["total"]
ck(cnt("all") == 4 and cnt("today") == 2 and cnt("contact") == 1 and cnt("value") == 1 and cnt("career") == 1 and cnt("ai") == 1, "views")
ck(cnt("bialik") == 1 and cnt("motzkin") == 1, "office views")
ck(q(out, "", {"view": "all"}, "date", "desc", 1, 50, NOW, module="leads")["rows"][0]["name"] == "יוסי", "newest first")
M = ns["CRM_MODULES"]["leads"]
ck(M["title"] == "לידים מהאתר" and not M["editable"], M["title"])
ck(all(v in ns["CRM_VIEWS"]["leads"] or v == "all" for v, _ in M["views"]), "views defined")
print("site_leads OK", _load.n)

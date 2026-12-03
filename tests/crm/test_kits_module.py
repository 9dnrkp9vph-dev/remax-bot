# tests/crm/test_kits_module.py — טאב 'תיקי פרזנטציה' ב-CRM (אייל 03/12) בהתאמה למסך התיקים באפי
import os, sys, warnings, datetime; warnings.filterwarnings("ignore")
os.environ.setdefault("WARMUP_ON_BOOT", "0"); os.environ.setdefault("CLAUDE_API_KEY", "dummy-test"); os.environ.setdefault("DEALS_SYNC", "0")
os.environ["CRM_ALLOW_APP_TOKEN"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import app as A
import effie_v2 as E
now = datetime.datetime.now(datetime.timezone.utc)
iso = lambda h=0: (now - datetime.timedelta(hours=h)).isoformat()
def kit(i, **k):
    return dict({"id": i, "created_at": iso(1), "status": "approved", "agent_name": "רון לוי", "agent_phone": "501111111",
                 "created_by": "רון לוי", "created_by_phone": "501111111", "source": "manual", "owner_name": "משה", "owner_phone": "54000000" + i[-1],
                 "view_token": "v" + i, "snapshot": {"street": "הנשיא", "city": "קרית ביאליק", "price": "1,650,000 ₪", "rooms": "4"}, "views": {}}, **k)
ROWS = [kit("1", status="pending", sent_review_at=iso(1), snapshot={"_building": True}, source="nb"),
        kit("2", status="pending", sent_review_at=iso(1), snapshot={"_cma_wait": True}),
        kit("3", status="pending", sent_review_at=iso(1), created_by="מנהל", created_by_phone="502222222", source="meet"),
        kit("4", status="pending", sent_review_at=iso(60), created_at=iso(60)),
        kit("5"), kit("6", status="sent", sent_at=iso(2), views={"opens": 2, "secs": 200, "last": now.timestamp()}),
        kit("7", status="sent", sent_at=iso(2)), kit("8", status="rejected", reject_reason="מחיר")]
ROWS += [kit("a%d" % i, status="sent", sent_at=iso(9 - i), owner_phone="549999999") for i in (1, 2, 3)]
ROWS.append(kit("b1", owner_phone="549999999"))
A._web_auth = lambda: {"phone": "505709865", "name": "אייל", "role": "admin"}
A._is_dev = lambda p: True
A._display_name_for = lambda n, p="": "נוי רבן" if n == "מנהל" else n
class SB:
    ok = True
    def enabled(s): return True
    def crm_overrides_fetch(s, m): return {}
    def kit_list(s, agent_phone=None, days=90):
        if not s.ok: raise RuntimeError("down")
        assert days >= 3650; return ROWS
A._sbdb = SB()
c = A.app.test_client()
m = c.get("/v2/api/crm/kits/meta").get_json()
assert m["ok"] and m["title"] == "תיקי פרזנטציה" and m["editable"] == [], m
assert m["counts"] == {"all": 12, "today": m["counts"]["today"], "preparing": 2, "pick": 1, "ready": 1, "sent": 5, "opened": 1, "unopened": 4,
                       "closed": 3, "coordinated": 1, "newborn": 1, "meet": 1, "manual": 10}, m["counts"]
assert sorted(m["agents"]) == ["נוי רבן", "רון לוי"], m["agents"]
L = lambda q: c.get("/v2/api/crm/kits/list?" + q).get_json()
by = {r["key"][2:]: r for r in L("view=all")["rows"]}
assert [by[k]["status"] for k in ("4", "8", "b1", "a1")] == ["פג תוקף", "נדחה", "כבר נשלחו 3 תיקים", "נשלח"]
assert by["6"]["opens"] == 2 and by["6"]["mins"] == 3 and by["6"]["link"] == "/k/v6?me=1" and by["6"]["price"] == 1650000 and by["6"]["phone"] == "0540000006", by["6"]
assert by["3"]["link"] == "" and by["8"]["link"] == "" and by["8"]["reason"] == "מחיר"
assert by["3"]["by"] == "נוי רבן" and by["3"]["agent"] == "רון לוי" and by["3"]["source"] == "פגישה / פולו-אפ"
assert L("f_agent=נוי רבן")["total"] == 1 and L("q=0540000006")["total"] == 1
# היקף: סוכן/מתאמת רואים את שלהם ואת מה שפתחו
ck = lambda n: "".join(n.split())
assert len(E.crm_scope_filter("kits", list(by.values()), {ck("נוי רבן")}, ck)) == 1
assert c.post("/v2/api/crm/kits/record", json={"fields": {}}).status_code == 400
assert "הנשיא" in c.get("/v2/api/crm/kits/export").get_data(as_text=True)
assert c.get("/v2/crm/kits").status_code == 200
SB.ok = False
r = c.get("/v2/api/crm/kits/list"); assert r.status_code >= 500 or not r.get_json()["ok"]
print("kits_module OK")

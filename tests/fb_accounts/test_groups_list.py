# tests/fb_accounts/test_groups_list.py — [07/12 אייל] רשימת הקבוצות לכל נכס ("שיווק" בכרטיס הנכס): fb_posts.group_list
import os, sys, time
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import fb_posts as FP
n = 0
def ck(c, m=""):
    global n
    if not c:
        print("FAIL", m); sys.exit(1)
    n += 1

NOW = time.time()
P, REEL = "https://www.facebook.com/p/A", "https://www.facebook.com/reel/A"
rows = [
    {"ts": NOW - 3600, "platform": "group", "status": "live", "listing_url": P, "target": "g1", "account": "eli",
     "group_name": "", "post_url": ""},
    # אותה קבוצה — הריל, חדש יותר, משם אחר: שורה אחת לקבוצה, החדשה, עם השם מהישנה אם בחדשה אין
    {"ts": NOW - 1800, "platform": "group", "status": "live", "listing_url": REEL, "target": "g1", "account": "nadav",
     "group_name": "", "post_url": "https://www.facebook.com/groups/g1/posts/9"},
    {"ts": NOW - 4000, "platform": "group", "status": "live", "listing_url": P, "target": "g1", "account": "eli",
     "group_name": "דירות בקריות", "post_url": ""},
    {"ts": NOW - 7200, "platform": "group", "status": "pending", "listing_url": P + "/", "target": "222", "account": "a123456789",
     "group_name": "<b>נדלן</b>", "post_url": "javascript:alert(1)"},
    {"ts": NOW - 100, "platform": "group", "status": "failed", "listing_url": P, "target": "g9", "account": "eli"},
    {"ts": NOW - 8 * 86400, "platform": "group", "status": "live", "listing_url": P, "target": "old", "account": "eli"},
    {"ts": NOW - 50, "platform": "marketplace", "status": "live", "listing_url": P, "target": "marketplace", "account": "eli",
     "post_url": "https://www.facebook.com/marketplace/item/1"},
    {"ts": NOW - 60, "platform": "group", "status": "live", "listing_url": "https://www.facebook.com/p/UNKNOWN", "target": "g5"},
]
L = FP.group_list(rows, {P: "K1", REEL: "K1"}.get, NOW - 7 * 86400, NOW)
ck(set(L) == {"K1"}, L)
g = L["K1"]
ck([x["target"] for x in g] == ["g1", "222"], g)                       # קבוצה שונה פעם אחת, החדש קודם
ck(g[0]["ts"] == int(NOW - 1800) and g[0]["account"] == "nadav" and g[0]["account_label"] == "נדב", g[0])
ck(g[0]["name"] == "דירות בקריות", g[0])                                 # שם מכל שורה של אותה קבוצה
ck(g[0]["url"] == "https://www.facebook.com/groups/g1/posts/9", g[0])   # post_url כשיש
ck(g[1]["url"] == "https://www.facebook.com/groups/222", g[1])           # javascript: נדחה → קישור לקבוצה
ck(g[1]["name"] == "<b>נדלן</b>" and g[1]["account_label"] == "a123456789", g[1])   # ה-escape בצד הלקוח
ck(set(g[0]) == {"name", "target", "ts", "account", "account_label", "url", "kind"}, g[0])
ck(g[0]["kind"] == "post" and g[1]["kind"] == "group", g)   # [M1] התווית נקבעת בשרת
# מרקטפלייס לא ברשימה; failed / מחוץ לחלון לא
ck(not any(x["target"] in ("marketplace", "g9", "old") for x in g), g)
# אורך הרשימה = מספר הקבוצות שב-reach
ck(FP.reach(rows, {P: "K1", REEL: "K1"}.get, NOW - 7 * 86400, NOW)["K1"]["groups"] == len(g), "same count")
# תקרה
many = [{"ts": NOW - i, "platform": "group", "status": "live", "listing_url": P, "target": "t%d" % i} for i in range(80)]
L2 = FP.group_list(many, {P: "K1"}.get, NOW - 86400, NOW)
ck(len(L2["K1"]) == 50 and L2["K1"][0]["target"] == "t0", len(L2["K1"]))
# target עם תווים — מקודד בקישור; בלי target ובלי post_url → בלי קישור
L3 = FP.group_list([{"ts": NOW, "platform": "group", "status": "live", "listing_url": P, "target": "a b?c"},
                    {"ts": NOW - 5, "platform": "group", "status": "live", "listing_url": P, "target": "", "source_key": "s1"}],
                   {P: "K1"}.get, NOW - 60, NOW + 1)
ck(L3["K1"][0]["url"] == "https://www.facebook.com/groups/a%20b%3Fc" and L3["K1"][0]["kind"] == "group", L3)
L4 = FP.group_list([{"ts": NOW, "platform": "group", "status": "live", "listing_url": P, "target": "x(1)'y"}], {P: "K1"}.get, NOW - 60, NOW + 1)
ck(L4["K1"][0]["kind"] == "group", L4)   # תווים ש-quote ו-encodeURIComponent מקודדים אחרת
ck(L3["K1"][1]["url"] == "" and L3["K1"][1]["target"] == "" and L3["K1"][1]["kind"] == "", L3)
ck(FP.group_list(None, {}.get, 0, NOW) == {}, "empty")
print("OK", n)

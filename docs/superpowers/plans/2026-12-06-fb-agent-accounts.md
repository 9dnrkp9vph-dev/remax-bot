# חיבור חשבון פייסבוק של סוכן לגרוקבוט — תוכנית בנייה

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** סוכן מבקש מהאזור האישי לחבר את חשבון הפייסבוק שלו. אייל מאשר. הגרוקבוט מושך את הפרטים, מתחבר ומדווח. אפי אומרת לבוט מאיזה חשבון לשכפל כל פוסט של המשרד.

**Architecture:** מודול טהור חדש, `fb_accounts.py`, מחזיק את כל הלוגיקה בלי Flask: הצפנה, מצבים, מחיקת סודות, הגבלות קצב, החלטת השכפול ומיסוך. הוא נבדק ביחידה. הנתיבים ב-`effie_v2.py` הם שכבה דקה מעליו: אימות, קריאה למודול, שליחת וואטסאפ והערת הבוט. השמירה היא בקובץ JSON בדיסק הקבוע, עם נעילה, באותו דפוס של `v2_gauth.json`. אין thread חדש. ניקוי (`sweep`) והודעות שנדחו בגלל שעות השקט רצים בכל קריאה לנתיבי הפיצ'ר. הבוט פונה כל 5–15 דקות, ולכן זה מספיק.

**Tech Stack:** Python 3.11, Flask, `cryptography` (AESGCM, כבר מותקן דרך `PyJWT[crypto]`), JS וניל בתוך מחרוזות ה-HTML של `effie_v2.py`.

**Spec:** `docs/superpowers/specs/2026-12-06-fb-agent-accounts-design.md`

## Global Constraints
- כתיבה רק דרך השרת. סודות רק ב-env: `FB_CRED_KEY`, `FB_BOT_KEY`, `FB_BOT_WAKE_URL`, `FB_BOT_WAKE_KEY`, `FB_BOT_FALLBACK_ACCOUNT` (ברירת מחדל `eyal`), `FB_BOT_ADMIN_PHONE` (ברירת מחדל: מספר המפתח הראשון ב-`DEV_PHONES`).
- סיסמה וקוד לא נכתבים לעולם ללוג, ליומן הפעילות, לתשובה שאינה `GET /v2/api/fbbot/credentials` או `GET /v2/api/fbbot/code`, ולא להודעה.
- AES-256-GCM: nonce אקראי של 12 בתים לכל הצפנה. המפתח הוא 32 בתים ב-base64 מ-`FB_CRED_KEY`. בלי מפתח תקין הפיצ'ר כבוי (`enabled=false`).
- TTL של קוד: 600 שניות. הגבלות קצב: 5 קודים בשעה לחשבון, 3 שליחות טופס ביום לסוכן. סיסמה שלא נמשכה 7 ימים מהאישור עוברת ל-`error`. `needs_device` בלי דיווח 30 דקות עובר ל-`error`.
- מפתח חשבון חדש: `"a" + last9` (הנייד האישי של הסוכן).
- אישור, דחייה, שיוך, גיבוי וניתוק של אחר: **`_is_dev` בלבד** (אייל). מנהלים אחרים מקבלים 403.
- הודעות לנייד האישי בלבד: בלי מספרי `_agent_vphones9`, ספרה ראשונה 5. בשעות שקט (`_quiet_hours()`) נשלחים מיד רק `needs_code` ו-`needs_device`. כל השאר נדחה ויוצא בקריאה הראשונה אחרי השקט.
- כל הודעה מקשרת ל-`<APP_BASE_URL>/v2/home?me=fb`.
- עיצוב (CLAUDE.md): בלי אימוג'י. כפתור ראשי כחול `#2E6BD6`. ניתוק הוא אייקון פח 42×42 על `#FBEDED` עם confirm. מגע מינימלי 44px. Heebo, RTL.
- לא לגעת בפרסום של אפי לדף המשרד, ולא בנתיב `fb-ingest` הקיים.
- הרצת בדיקות: `python3 tools/run_tests.py fb_accounts`. אחרי כל שינוי ב-`effie_v2.py`: `python3 -c "import ast; ast.parse(open('effie_v2.py').read())"`, וגם חילוץ ה-JS שהשתנה והרצת `node --check` עליו.

## Review Focus
1. **סיסמה דולפת לתשובה או ללוג.** שום תשובה של `/v2/api/me/fb` או `/v2/api/admin/fb` לא מכילה את הסיסמה, את הקוד או את ה-login המלא. בודקים בכל המצבים (Task 4, Task 6).
2. **env חסר:** בלי `FB_BOT_KEY` כל `/v2/api/fbbot/*` מחזיר 403, גם עם כותרת ריקה. בלי `FB_CRED_KEY` הטופס נדחה עם `reason:"disabled"` (Task 4, Task 5).
3. **לסוכן אין נייד אישי** (רק מספר מרכזיה, או אין טלפון בכלל): הודעה לא נשלחת, ושום דבר לא קורס (Task 4).
4. **קוד שנשלח כשהמצב אינו `needs_code`:** נדחה עם 409, ולא נשמר (Task 4).
5. **דיווח מהבוט על מפתח לא מוכר:** נשמר כרשומה "לא משויכת" ולא קורס. `credentials` עליו מחזיר 409 (Task 5).

---

### Task 1: הצפנה ומיסוך (`fb_accounts.py`)

**Files:**
- Create: `fb_accounts.py`
- Test: `tests/fb_accounts/test_crypto.py`

**Interfaces:**
- Produces: `load_key(env: dict) -> bytes | None` · `encrypt(key: bytes, text: str) -> str` (פורמט `"v1:" + base64url(nonce‖ct)`) · `decrypt(key: bytes, blob: str) -> str` (זורק `ValueError` על מפתח או נתון לא תקינים) · `mask_login(s: str) -> str`

- [ ] **Step 1: Write the failing test** — `tests/fb_accounts/test_crypto.py`, בסגנון הסקריפטים בריפו (`ck(cond, msg)`, ובסוף `print("OK", n)`):
```python
import base64, os
k = base64.b64encode(os.urandom(32)).decode()
key = F.load_key({"FB_CRED_KEY": k})
ck(len(key) == 32, "key 32")
ck(F.load_key({}) is None and F.load_key({"FB_CRED_KEY": "short"}) is None, "bad key -> None")
b1, b2 = F.encrypt(key, "pw!"), F.encrypt(key, "pw!")
ck(b1 != b2 and b1.startswith("v1:"), "random nonce")
ck(F.decrypt(key, b1) == "pw!", "roundtrip")
ck("pw!" not in b1, "no plaintext")
try: F.decrypt(F.load_key({"FB_CRED_KEY": base64.b64encode(os.urandom(32)).decode()}), b1); ck(False, "wrong key")
except ValueError: ck(True, "")
ck(F.mask_login("agent.test@example.com") == "ag***@example.com", F.mask_login("agent.test@example.com"))
ck(F.mask_login("0541234567") == "05*****567", F.mask_login("0541234567"))
ck(F.mask_login("") == "", "empty")
```
- [ ] **Step 2: Run** `python3 tests/fb_accounts/test_crypto.py`. Expected: FAIL (`No module named 'fb_accounts'`).
- [ ] **Step 3: Implement** in `fb_accounts.py` with `cryptography.hazmat.primitives.ciphers.aead.AESGCM`. `load_key` returns None when decoding fails or the length is not 32. `mask_login`: email → first 2 characters + `***` + `@domain`. Digits only → first 2 + asterisks + last 3.
- [ ] **Step 4: Run** the test. Expected: `OK 9`.
- [ ] **Step 5: Commit** `git add fb_accounts.py tests/fb_accounts/test_crypto.py && git commit -m "fb_accounts: הצפנת AES-GCM ומיסוך"`

### Task 2: מצבים, שמירה ומחיקת סודות (`fb_accounts.py`)

**Files:**
- Modify: `fb_accounts.py`
- Modify: `.gitignore` (adds `fb_accounts.json`)
- Test: `tests/fb_accounts/test_states.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `class Store(path: str)` with `.all() -> dict[str, dict]` and `.mutate(fn: Callable[[dict], Any]) -> Any` (a `threading.Lock` plus load→fn→save on disk. The key is `agent9`, or `"k:"+account` for an account that isn't linked yet).
  - `class LimitError(Exception)` and `class StateError(Exception)`.
  - Functions that change a record and return the name of the event to notify, or `None`:
    - `submit(rec, *, agent9, agent, login, pw_blob, profile_url, consent_v, now) -> "requested"` (allowed from `none` or `error`; otherwise `StateError`; more than 3 in 24h → `LimitError`)
    - `approve(rec, now) -> "approved"` (only from `pending_approval`)
    - `reject(rec, now) -> "rejected"` (deletes `pw`, back to `none`)
    - `request_disconnect(rec, now) -> None` (→ `disconnecting`, deletes `pw` and `code`)
    - `put_code(rec, code_blob, now) -> None` (only in `needs_code`, otherwise `StateError`; more than 5 in an hour → `LimitError`)
    - `device_ack(rec, now) -> None` (only in `needs_device`)
    - `take_code(rec, now) -> str | None` (returns the blob and deletes it; expired → deletes and returns `None`)
    - `bot_status(rec, status, payload: dict, now) -> str | None` (`status` ∈ `needs_code, needs_device, connected, paused, error, removed`; anything else → `StateError`)
    - `sweep(rec, now) -> str | None`
  - Read-only queries: `credentials_allowed(rec) -> bool` · `action(rec) -> "connect" | "disconnect" | "none"` · `public_view(rec) -> dict` (no `pw` and no `code`; has `login_masked`, `has_code: bool`) · `account_for(agent9) -> "a"+agent9`.
  - Record fields: `agent9, agent, account, status, login, pw, code, code_ts, consent_ts, consent_v, profile_url, profile_name, message, paused_until, groups_pending, fallback, requested_ts, approved_ts, device_ts, updated_ts, submits: list[float], code_puts: list[float], outbox: list[str]`.

- [ ] **Step 1: Write the failing test** `tests/fb_accounts/test_states.py`. Path in the scratch directory, `now` injected:
```python
r = {}
ck(F.submit(r, agent9="541234567", agent="נדב", login="a@b.co", pw_blob="X", profile_url="", consent_v="1", now=100) == "requested", "")
ck(r["status"] == "pending_approval" and r["account"] == "a541234567" and r["consent_ts"] == 100, r)
ck(F.action(r) == "none" and not F.credentials_allowed(r), "no creds before approval")
ck(F.approve(r, 200) == "approved" and F.action(r) == "connect" and F.credentials_allowed(r), "")
ck(F.bot_status(r, "needs_code", {}, 300) == "needs_code", "")
F.put_code(r, "C", 310); ck(F.take_code(r, 320) == "C" and F.take_code(r, 321) is None, "code once")
F.put_code(r, "C2", 400); ck(F.take_code(r, 400 + 601) is None and not r.get("code"), "code TTL 600")
ck(F.bot_status(r, "connected", {"profile_name": "Nadav R"}, 500) == "connected", "")
ck(not r.get("pw") and not r.get("code") and not F.credentials_allowed(r), "secrets wiped on connected")
ck("pw" not in F.public_view(r) and F.public_view(r)["login_masked"] == "a***@b.co", F.public_view(r))
F.request_disconnect(r, 600); ck(F.action(r) == "disconnect", "")
ck(F.bot_status(r, "removed", {}, 700) == "removed" and r["status"] == "none", "")
# limits / bad states
r2 = {}
for i in range(3):
    F.submit(r2, agent9="1", agent="x", login="l", pw_blob="p", profile_url="", consent_v="1", now=10 + i); F.reject(r2, 10 + i)
try: F.submit(r2, agent9="1", agent="x", login="l", pw_blob="p", profile_url="", consent_v="1", now=20); ck(False, "4th submit")
except F.LimitError: ck(True, "")
try: F.put_code({"status": "connected"}, "C", 1); ck(False, "code wrong state")
except F.StateError: ck(True, "")
# sweep
r3 = {"status": "approved", "pw": "X", "approved_ts": 0}
ck(F.sweep(r3, 7 * 86400 + 1) == "error" and not r3.get("pw"), "stale pw -> error")
r4 = {"status": "needs_device", "device_ts": 0, "updated_ts": 0}
ck(F.sweep(r4, 1801) == "error", "device timeout 30m")
# Store: two threads mutate concurrently without losing updates
```
plus a test of `Store` with 20 threads that each add a key; at the end `len(all()) == 20`.
- [ ] **Step 2: Run** `python3 tests/fb_accounts/test_states.py`. Expected: FAIL (`AttributeError: submit`).
- [ ] **Step 3: Implement** in `fb_accounts.py`. `paused` saves `paused_until` from the payload. `error` saves `message` (trimmed to 300 characters). `removed` resets the record to `{status:"none", agent9, agent, account, fallback}`. Every transition sets `updated_ts`. Every state transition other than `needs_code` deletes `code`.
- [ ] **Step 4: Run.** Expected: `OK` with all checks passing.
- [ ] **Step 5: Commit** `fb_accounts.py tests/fb_accounts/test_states.py .gitignore`, with the message "fb_accounts: מצבים, שמירה ומחיקת סודות".

### Task 3: החלטת השכפול (`fb_accounts.py`)

**Files:**
- Modify: `fb_accounts.py`
- Test: `tests/fb_accounts/test_decide.py`

**Interfaces:**
- Produces: `decide_account(agent_names: list[str], recs: list[dict], fallback_account: str, canon: Callable[[str], str]) -> str | None`.

- [ ] **Step 1: Write the failing test**:
```python
c = lambda s: " ".join(str(s).split())
recs = [{"agent": "אלי", "account": "eli", "status": "connected"},
        {"agent": "יהודית", "account": "a5", "status": "none", "fallback": True},
        {"agent": "נדב", "account": "nadav", "status": "paused", "fallback": True},
        {"agent": "רויטל", "account": "a6", "status": "error", "fallback": True}]
ck(F.decide_account(["אלי", "יהודית"], recs, "eyal", c) == "eli", "first connected")
ck(F.decide_account(["יהודית", "אלי"], recs, "eyal", c) == "eli", "connected wins over fallback")
ck(F.decide_account(["יהודית"], recs, "eyal", c) == "eyal", "fallback on")
ck(F.decide_account(["נדב"], recs, "eyal", c) is None, "paused -> skip even with fallback")
ck(F.decide_account(["רויטל"], recs, "eyal", c) == "eyal", "error = not connected -> switch decides")
ck(F.decide_account(["זר"], recs, "eyal", c) is None, "unknown -> skip")
ck(F.decide_account([], recs, "eyal", c) is None, "no agent -> skip")
```
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** The order: the first agent in the list who is `connected` → his account. Otherwise, if any agent in the list is `paused`, the result is `None`. Otherwise, if any agent in the list has `fallback` on → `fallback_account`. Otherwise `None`.
- [ ] **Step 4: Run.** Expected: `OK 7`.
- [ ] **Step 5: Commit** "fb_accounts: החלטת חשבון לשכפול".

### Task 4: נתיבי הסוכן, הודעות והערת הבוט (`effie_v2.py`)

**Files:**
- Modify: `effie_v2.py` (a new route block inside `register`, after `fb-ingest`, ~23150)
- Test: `tests/fb_accounts/test_api_me.py`

**Interfaces:**
- Consumes: Tasks 1–2. From `G`: `_web_auth`, `_last9`, `_is_dev`, `_agent_vphones9`, `_quiet_hours`, `send_text`, `_wa_phone`, `_log_activity`, `MAP_CACHE_DIR` (env).
- Produces (inside `register`, for Tasks 5–6):
  - `_fb_store()`: the singleton `Store(os.path.join(MAP_CACHE_DIR or dirname(app.py), "fb_accounts.json"))`
  - `_fb_key()`: `load_key(os.environ)`
  - `_fb_notify(rec, event)`: sends now, or appends to `rec["outbox"]` during quiet hours. `needs_code` and `needs_device` always go out now. The `requested` event goes to Eyal (`FB_BOT_ADMIN_PHONE`). Every other event goes to the agent's personal phone (`rec["agent9"]`, only when it starts with 5 and isn't in `_agent_vphones9`).
  - `_fb_wake(reason, account)`: a background thread that sends `requests.post(FB_BOT_WAKE_URL, json={"reason","account"}, headers={"X-Wake-Key"}, timeout=5)`. With no URL it does nothing. A failure goes to `log.warning` without the URL or the key.
  - `_fb_tick()`: `sweep` on every record, plus sending the outbox when it isn't quiet hours. Called at the start of every route in this task and in Tasks 5–6.
- Routes (all need `_web_auth`, otherwise 401):
  - `GET /v2/api/me/fb` → `{ok, enabled, rec: public_view}`
  - `POST /v2/api/me/fb` `{login, password, profile_url, consent:true}` → `submit`. When `enabled=false`: `{ok:false, reason:"disabled"}`. Without consent: 400 `reason:"consent"`. On `LimitError`: 429. On `StateError`: 409. On success: `_fb_notify("requested")`.
  - `POST /v2/api/me/fb/code` `{code}` → `put_code`, then `_fb_wake("code", account)`. A code that isn't 4–8 digits: 400.
  - `POST /v2/api/me/fb/device` → `device_ack`, then `_fb_wake("device", account)`.
  - `POST /v2/api/me/fb/disconnect` → `request_disconnect`, then `_fb_wake("disconnect", account)`.
- The message text (Hebrew, no emoji, with a link to `/v2/home?me=fb`) is up to the builder, one line per event.

- [ ] **Step 1: Write the failing test** `tests/fb_accounts/test_api_me.py`. Imports `app` with a dummy env, `MAP_CACHE_DIR` in a temporary directory, a random `FB_CRED_KEY`, and a patch of `_web_auth` to a session `{"phone":"0541234567","name":"נדב","role":"agent"}`. It replaces `send_text` and `_fb_wake` with collectors:
```python
r = c.post("/v2/api/me/fb", json={"login": "a@b.co", "password": "Secr3t!", "consent": True})
ck(r.json["ok"] and r.json["rec"]["status"] == "pending_approval", r.json)
for path in ("/v2/api/me/fb",):
    ck("Secr3t!" not in c.get(path).get_data(as_text=True), "no pw in GET")
ck("a@b.co" not in c.get("/v2/api/me/fb").get_data(as_text=True), "login masked")
ck(sent and sent[-1][0].endswith(ADMIN9), "eyal notified")       # requested → Eyal
ck(c.post("/v2/api/me/fb/code", json={"code": "123456"}).status_code == 409, "code before needs_code")
ck(c.post("/v2/api/me/fb", json={"login": "a", "password": "b"}).status_code == 400, "consent required")
disk = open(os.path.join(TMP, "fb_accounts.json"), encoding="utf-8").read()
ck("Secr3t!" not in disk, "encrypted on disk")
# FB_CRED_KEY missing
os.environ.pop("FB_CRED_KEY"); ck(c.post("/v2/api/me/fb", json={...}).json["reason"] == "disabled", "")
# agent with only a virtual phone → no message, no crash (patch _agent_vphones9 to contain 541234567)
```
plus `needs_code` during quiet hours (patch `_quiet_hours` → True) is sent now, while `connected` during quiet hours goes to `outbox` and is sent on the first `GET` after the quiet ends.
- [ ] **Step 2: Run** `python3 tests/fb_accounts/test_api_me.py`. Expected: FAIL (404).
- [ ] **Step 3: Implement** the routes and helpers, in the same style as `v2_api_me_apple_unlink`.
- [ ] **Step 4: Run** the test + `ast.parse`. Expected: `OK`.
- [ ] **Step 5: Commit** "fb: נתיבי הסוכן, הודעות וואטסאפ והערת הבוט".

### Task 5: נתיבי הבוט (`effie_v2.py`)

**Files:**
- Modify: `effie_v2.py` (same block)
- Test: `tests/fb_accounts/test_api_bot.py`

**Interfaces:**
- Consumes: Tasks 2–4. `G["_sbdb"].social_recent(days)`, `.video_recent(days)`. `social_publish.soc_office_rows(G)`, `social_publish._key`. `G["_canon_key"]`.
- Produces: `_fb_bot_ok() -> bool` (`hmac.compare_digest` of `X-Bot-Key` against `FB_BOT_KEY`; empty → False). All routes return 403 without it.
  - `GET /v2/api/fbbot/accounts` → `{ok, accounts:[{account, agent, agent_phone:"0"+agent9, status, action}], fallback_account}`. Skips `none`.
  - `GET /v2/api/fbbot/credentials?account=` → `{ok, login, password}` (decrypted) when `credentials_allowed`, otherwise 409. Writes `_log_activity("גרוקבוט","system","","פייסבוק: פרטי כניסה", <agent>)` without the secret.
  - `GET /v2/api/fbbot/code?account=` → `{ok, code}` or `{ok:false, reason:"no_code"}`.
  - `POST /v2/api/fbbot/status` `{account, status, message?, paused_until?, profile_name?, profile_url?, groups_pending?}` → `bot_status` + `_fb_notify(event)`. An unknown account creates a record under `"k:"+account` with `agent:""`. Bad status: 400.
  - `GET /v2/api/fbbot/posts?since=<ISO>` → `{ok, posts:[{fb_url, kind:"post"|"reel", agents:[...], agent, agent_phone, account}]}`. Pulls from `social_recent` and `video_recent` with days = from `since`, capped at 14 (default 2). `fb_url` = `fb_permalink` or `fb_reel_permalink` (only rows that have one, and only when fb is `ok`). The agents come from the office row by `property_key`: `סוכן 1`, then `סוכן 2`, without empty values. `account` = `decide_account(...)` with `FB_BOT_FALLBACK_ACCOUNT` (default `eyal`).

- [ ] **Step 1: Write the failing test**:
```python
ck(c.get("/v2/api/fbbot/accounts").status_code == 403, "no key env")
os.environ["FB_BOT_KEY"] = "k1"; H = {"X-Bot-Key": "k1"}
ck(c.get("/v2/api/fbbot/accounts", headers={"X-Bot-Key": "bad"}).status_code == 403, "bad key")
# setup: an approved agent via the store
ck(c.get("/v2/api/fbbot/accounts", headers=H).json["accounts"][0]["action"] == "connect", "")
j = c.get("/v2/api/fbbot/credentials?account=a541234567", headers=H).json
ck(j["password"] == "Secr3t!", "decrypted for bot")
c.post("/v2/api/fbbot/status", headers=H, json={"account": "a541234567", "status": "connected", "profile_name": "N"})
ck(c.get("/v2/api/fbbot/credentials?account=a541234567", headers=H).status_code == 409, "pw gone after connected")
ck(c.post("/v2/api/fbbot/status", headers=H, json={"account": "zzz", "status": "connected"}).json["ok"], "unknown account stored")
ck(c.get("/v2/api/fbbot/credentials?account=zzz", headers=H).status_code == 409, "")
ck(c.post("/v2/api/fbbot/status", headers=H, json={"account": "zzz", "status": "weird"}).status_code == 400, "")
# posts: fake _sbdb with one post (fb ok, permalink, property_key K1) + one reel, office rows K1→"נדב" (connected), K2→"זר"
p = c.get("/v2/api/fbbot/posts?since=2026-12-05T00:00:00", headers=H).json["posts"]
ck({x["kind"] for x in p} == {"post", "reel"}, p)
ck([x["account"] for x in p if x["agent"] == "נדב"][0] == "a541234567", "")
ck([x["account"] for x in p if x["agent"] == "זר"][0] is None, "")
```
- [ ] **Step 2: Run.** Expected: FAIL (404).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** + `ast.parse`. Expected: `OK`.
- [ ] **Step 5: Commit** "fb: נתיבים לגרוקבוט".

### Task 6: נתיבי הניהול, אייל בלבד (`effie_v2.py`)

**Files:**
- Modify: `effie_v2.py` (same block)
- Test: `tests/fb_accounts/test_api_admin.py`

**Interfaces:**
- Consumes: Tasks 2–5. `G["_sbdb"].fb_posts_recent(30)` for the last post date of each account.
- Produces (all need `_web_auth` + `_is_dev(s["phone"])`, otherwise 403):
  - `GET /v2/api/admin/fb` → `{ok, enabled, active: int (connected), warn: active>=10, pending:[public_view], agents:[public_view + last_post_ts], unlinked:[{account, status, profile_name}]}`
  - `POST /v2/api/admin/fb/approve` `{agent9}` → `approve` + notify the agent + `_fb_wake("connect", account)`
  - `POST /v2/api/admin/fb/reject` `{agent9}` → `reject` + notify the agent
  - `POST /v2/api/admin/fb/disconnect` `{agent9}` → `request_disconnect` + wake
  - `POST /v2/api/admin/fb/fallback` `{agent9 | agent, on: bool}` → sets `fallback` (creates a `none` record for an agent who never connected; looks up `agent9` via `_phones_for_name` like `_agent_personal`)
  - `POST /v2/api/admin/fb/link` `{account, agent}` → moves the `"k:"+account` record (or creates one) to the agent's key, with status `connected` and the existing `account` (for `eyal`/`eli`/`nadav`/`irena`)

- [ ] **Step 1: Write the failing test**: an admin who isn't a dev → 403 on all six routes. A dev: approve → the agent is notified and `wake` is called with `("connect","a541234567")`. `active`/`warn` with 10 connected records → `warn: true`. `link` of `nadav` to "נדב" → `accounts` (Task 5) returns `nadav` for him. `fallback` on for an agent who never connected → `decide_account` returns `eyal`. No response contains `Secr3t!`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** + `ast.parse`. Expected: `OK`.
- [ ] **Step 5: Commit** "fb: נתיבי ניהול (אייל בלבד)".

### Task 7: כרטיס באזור האישי (`effie_v2.py`, V2_BOOST)

**Files:**
- Modify: `effie_v2.py`: `v2Me()` (~675) adds a `<div id="v2meFbBox">` after the license field, plus new functions `v2FbLoad(tok)`, `v2FbRender(j)`, `v2FbSubmit()`, `v2FbCode()`, `v2FbDevice()`, `v2FbDisconnect()`. Deep link: in V2_BOOST, when `location.search` contains `me=fb`, open `v2Me()` and scroll to `v2meFbBox`.
- Test: `tests/fb_accounts/test_ui_me.py`

**Interfaces:**
- Consumes: the routes from Task 4.
- The card per state (spec section 6). In `none`/`error`: the form from spec section 10 (`autocomplete="username"`/`"current-password"`, consent checkbox, blue "שלח לאישור המשרד" button). In `needs_code`: a field with `inputmode="numeric" autocomplete="one-time-code"`, "שלח קוד" and a 10-minute countdown. In `needs_device`: the text + "אישרתי". In `connected`: the profile name, the line "מחכה לאישור מנהלי הקבוצות" when `groups_pending`, 5 recent posts (this task adds the field `recent:[{ts, platform, target}]` to `GET /v2/api/me/fb` from Task 4: `G["_sbdb"].fb_posts_recent(30)` filtered by `account`, newest first, at most 5), and a 42×42 trash icon on `#FBEDED` with confirm. When `enabled=false`: "החיבור לא זמין כרגע". The card refreshes every 20 seconds while the state is `approved`/`needs_code`/`needs_device`/`disconnecting`.

- [ ] **Step 1: Write the failing test**: GET `/v2/home` (or any page with V2_BOOST) contains `v2meFbBox`, `v2FbSubmit`, `one-time-code`, `me=fb`. Extract the `<script>` blocks from the page into a temporary file and run `node --check`, expecting exit 0.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Copy the colours and style from the license field and the `v2meBtn` buttons that already exist in `v2Me`.
- [ ] **Step 4: Run** + `ast.parse`. Expected: `OK`.
- [ ] **Step 5: Commit** "fb: כרטיס חיבור פייסבוק באזור האישי".

### Task 8: כרטיס בניהול (`effie_v2.py`, V2_ADMIN_HTML)

**Files:**
- Modify: `effie_v2.py`: `V2_ADMIN_HTML` (~2718) gets a new card "חשבונות פייסבוק לבוט", shown only when `whoami.dev`, with data from `GET /v2/api/admin/fb`.
- Test: `tests/fb_accounts/test_ui_admin.py`

**Interfaces:**
- Consumes: Task 6.
- What's shown (spec section 10): "N חשבונות פעילים" + a gold warning when `warn`. Pending requests with "אשר" (blue) / "דחה" (secondary). A row per agent: status, profile name, last post, a "גיבוי מהחשבון של אייל" toggle (disabled when the agent is connected), and a disconnect trash icon. Unlinked accounts with an agent picker (from `/api/agents`) and "שייך".

- [ ] **Step 1: Write the failing test**: GET `/v2/admin` contains `fbAdmCard` and calls to `/v2/api/admin/fb`. Run `node --check` on the extracted JS.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** + `ast.parse`. Expected: `OK`.
- [ ] **Step 5: Commit** "fb: כרטיס חשבונות פייסבוק במסך הניהול".

### Task 9: מסמך לבוט, לוח בקרה ויומן החלטות

**Files:**
- Create: `docs/fb-bot-api.md`
- Modify: `effie_v2.py`: the health board list (~17304) gets a row `("fb_bot", "חשבונות פייסבוק לבוט", …, ("FB_BOT_KEY", "set"), …)` in the format of the `fb_ingest` row
- Modify: `CLAUDE.md`: a line in the decision log
- Test: `tests/fb_accounts/test_docs.py`

- [ ] **Step 1: Write the failing test**: `docs/fb-bot-api.md` exists and mentions every route in Task 5, `X-Bot-Key`, `X-Wake-Key` and every status in `bot_status`. The health board text contains `fb_bot`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Write** `docs/fb-bot-api.md` in Hebrew for Eyal: the bot's order of operations (wake/check every 5–15 minutes → `accounts` → for `connect`: `credentials` → login → `status` → on code: wait for a wake/check `code` every 30 seconds for up to 10 minutes → `connected`; for `disconnect`: delete the Chrome profile → `removed`; before duplicating: `posts`, and a post not in the list is handled by name only for an agent who is `connected` in `accounts`). Include JSON examples for every route and the meaning of `account:null`. Explain that `fb-ingest` continues as before. Add the CLAUDE.md line, the health board row, and the list of env variables for Render.
- [ ] **Step 4: Run** `python3 tools/run_tests.py fb_accounts` + `ast.parse`. Expected: all pass.
- [ ] **Step 5: Commit** "fb: מסמך ממשק לגרוקבוט, לוח בקרה ויומן החלטות".

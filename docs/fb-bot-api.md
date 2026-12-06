# ממשק החשבונות של פייסבוק — מסמך לגרוקבוט

סוכנים מחברים את חשבון הפייסבוק שלהם באזור האישי באפי. רק אייל מאשר. הסיסמה נשמרת מוצפנת עד שהחשבון מחובר ואז נמחקת. הבוט שולף הכל מכאן, ומשכפל פוסטים רק עבור סוכן ש**מחובר** (`connected`).
פרסום הפוסטים והרילס של אפי עצמה לדף המשרד לא משתנה, וגם `fb-ingest` (דיווח פרסומי הבוט לאפי) ממשיך לעבוד בדיוק כמו קודם.

## אימות

כל הנתיבים מתחת ל-`/v2/api/fbbot/` דורשים כותרת `X-Bot-Key: <FB_BOT_KEY>`. מפתח חסר או שגוי (או `FB_BOT_KEY` ריק בשרת) מחזיר `403 {"ok": false, "reason": "forbidden"}`.

## סדר הפעולות של הבוט

1. כל 5–15 דקות, או כשהתעורר מ-wake (ראו למטה): `GET accounts`.
2. לכל חשבון עם `"action": "connect"`:
   1. `GET credentials?account=...` — מקבלים `login` ו-`password`. לא לשמור בדיסק, לא ללוג.
   2. מתחברים בפרופיל Chrome ייעודי לחשבון.
   3. מדווחים `POST status`:
      - הצליח: `connected` (אפשר עם `profile_name`, `profile_url`).
      - פייסבוק ביקשה קוד: `needs_code`. אחר כך ממתינים לקוד: `GET code?account=...` כל 30 שניות, עד 10 דקות (`CODE_TTL`=600 שניות). הקוד נמסר פעם אחת ונמחק. כשהוזן — `connected`. אם הסוכן לא הזין קוד תוך 30 דקות מהדיווח `needs_code` האחרון (`CODE_WAIT_TTL`=1800 שניות; קוד שהוזן מאריך את הספירה מרגע ההזנה), אפי מעבירה את החשבון ל-`error` ("לא הוזן קוד אימות בזמן"), מוחקת את הסיסמה, ומודיעה לסוכן. מבחינת הבוט: `credentials` יחזיר `409 state` ו-`action` יהיה `none` — לעזוב את החשבון.
      - נדרש אישור במכשיר של הסוכן: `needs_device` (האפליקציה מבקשת מהסוכן לאשר; האישור תקף 30 דקות). נחכה ל-`action: connect` שוב ב-`accounts`.
      - כישלון: `error` עם `message` בעברית קצרה (מוצג לסוכן).
3. לכל חשבון עם `"action": "disconnect"`: מוחקים את פרופיל ה-Chrome של החשבון ומדווחים `removed`.
4. לפני שכפול פוסט: `GET posts?since=...`. כל פוסט נשכפל לפי השדה `account` שלו בלבד (ראו `account: null` למטה). פוסט שאין בו חשבון — לא משכפלים אותו בשם כלשהו. טיפול לפי שם סוכן מותר רק לסוכן שמופיע ב-`accounts` בסטטוס `connected`.
5. `fb-ingest` — ממשיכים לדווח פרסומים כמו קודם.

## הנתיבים

### GET /v2/api/fbbot/accounts
מחזיר את החשבונות שיש להם סטטוס (לא `none`) ושם חשבון.
```json
{"ok": true,
 "fallback_account": "eyal",
 "accounts": [
   {"account": "a5xxxxxxxx", "agent": "ישראל ישראלי", "agent_phone": "05xxxxxxxx",
    "status": "approved", "action": "connect"},
   {"account": "a5yyyyyyyy", "agent": "דנה לוי", "agent_phone": "05xxxxxxxx",
    "status": "connected", "action": "none"}
 ]}
```
`action`: `connect` (לחבר עכשיו), `disconnect` (לנתק ולמחוק פרופיל), `none` (אין מה לעשות).
שמות הסטטוסים ברשימה כוללים גם את אלה שהבוט לא מדווח בעצמו: `approved`, `disconnecting`, `pending_approval`. הבוט מדווח רק: `needs_code`, `needs_device`, `connected`, `paused`, `error`, `removed`.

### GET /v2/api/fbbot/credentials?account=a5xxxxxxxx
```json
{"ok": true, "login": "<אימייל או טלפון של הכניסה>", "password": "<סיסמה>"}
```
זמין רק כשהחשבון במצב `approved`, `needs_code` או `needs_device`. הסוכן יכול לבטל בכל אחד מהמצבים האלה — אז `action` הופך ל-`disconnect`. שגיאות: `404 unknown` (חשבון לא מוכר), `409 state` (המצב לא מתאים), `409 unavailable` (מפתח ההצפנה חסר או שגוי). כל קריאה נרשמת ביומן הפעילות (בלי הסיסמה).

### GET /v2/api/fbbot/code?account=a5xxxxxxxx
```json
{"ok": true, "code": "123456"}
```
אם עדיין אין קוד (הסוכן לא הזין, או שפג — 10 דקות): `{"ok": false, "reason": "no_code"}` — לנסות שוב בעוד 30 שניות. הקוד נמחק מיד אחרי המסירה. `404 unknown`, `409 unavailable` כמו למעלה.

### POST /v2/api/fbbot/status
```json
{"account": "a5xxxxxxxx", "status": "connected",
 "message": "", "profile_name": "ישראל ישראלי",
 "profile_url": "https://www.facebook.com/example", "groups_pending": false}
```
`account` ו-`status` חובה. שדות אופציונליים: `message`, `paused_until`, `profile_name`, `profile_url`, `groups_pending`.
הסטטוסים המותרים (`BOT_STATUSES`): `needs_code`, `needs_device`, `connected`, `paused`, `error`, `removed`.
`removed` מנקה את החשבון (נשאר השיוך לסוכן). דיווח על חשבון לא מוכר יוצר רשומה בלי סוכן.
`removed` שחוזר על עצמו (החשבון כבר לא מחובר), או שמגיע אחרי שהסוכן כבר שלח בקשה חדשה (ממתין לאישור), לא משנה כלום ומחזיר `event: null` — בטוח לשלוח שוב אחרי timeout.
```json
{"ok": true, "status": "connected", "event": "connected"}
```
`event` הוא הסטטוס שנשלחה בגללו הודעה לסוכן ולאייל, או `null` כשהדיווח חזר על עצמו. סטטוס לא חוקי: `400 {"reason": "bad_request"}` או `bad_status`.

### GET /v2/api/fbbot/posts?since=2026-12-06T08:00:00Z
פוסטים ורילס שאפי העלתה לדף המשרד מאז `since` (ISO; בלי `since` — יומיים אחרונים; מקסימום 14 יום).
```json
{"ok": true, "posts": [
  {"fb_url": "https://www.facebook.com/example/posts/1", "kind": "post",
   "agents": ["ישראל ישראלי"], "agent": "ישראל ישראלי",
   "agent_phone": "05xxxxxxxx", "account": "a5xxxxxxxx"},
  {"fb_url": "https://www.facebook.com/example/videos/2", "kind": "reel",
   "agents": ["דנה לוי", "אחר"], "agent": "דנה לוי",
   "agent_phone": "", "account": null}
]}
```
`kind`: `post` או `reel`.
**`account: null`** — אין לנכס סוכן עם חשבון מחובר, והגיבוי של אף אחד מהם לא דולק (או שהסוכן מושהה, `paused`). **לא משכפלים** פוסט כזה.
כשהגיבוי של סוכן דולק, `account` הוא חשבון הגיבוי (`fallback_account`, ברירת מחדל `eyal`).

## Wake — להעיר את הבוט

כשיש מה לעשות (חיבור, ניתוק, קוד חדש, אישור מכשיר) אפי שולחת בקשת POST ל-`FB_BOT_WAKE_URL` עם כותרת `X-Wake-Key: <FB_BOT_WAKE_KEY>` וגוף:
```json
{"reason": "connect", "account": "a5xxxxxxxx"}
```
`reason`: `connect` | `disconnect` | `code` | `device`. התשובה לא נבדקת וה-timeout הוא 5 שניות. אם `FB_BOT_WAKE_URL` ריק — אפי לא שולחת wake, והבוט תופס הכל בבדיקה התקופתית. ה-wake רק מקצר את ההמתנה: חובה גם בדיקה תקופתית.

## משתני סביבה ב-Render (בלי ערכים אמיתיים בקוד או בגיט)

| משתנה | תפקיד |
|---|---|
| `FB_CRED_KEY` | מפתח הצפנת סיסמאות וקודים: 32 בתים ב-base64. ליצור: `python3 -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"`. בלי מפתח תקין החיבור לא זמין. |
| `FB_BOT_KEY` | הערך ש-`X-Bot-Key` חייב להתאים. ריק = כל נתיבי הבוט 403. |
| `FB_BOT_WAKE_URL` | כתובת ה-wake של הבוט (אופציונלי). |
| `FB_BOT_WAKE_KEY` | הערך שנשלח ב-`X-Wake-Key`. |
| `FB_BOT_FALLBACK_ACCOUNT` | שם חשבון הגיבוי (ברירת מחדל `eyal`). |
| `FB_BOT_ADMIN_PHONE` | הנייד של אייל לקבלת הודעות אישור ואירועים. |

## לוח הבקרה

בטאב האוטומציות יש שורה "חשבונות פייסבוק לבוט" (`fb_bot`): פעילה כש-`FB_BOT_KEY` מוגדר, ו"נרשם לאחרונה" הוא הפעם האחרונה שהבוט קרא ל-`accounts` (נרשמת שורת יומן "פייסבוק: בוט שאל" לכל היותר אחת ל-30 דקות). אם הזמן הזה ישן — הבוט לא שואל.

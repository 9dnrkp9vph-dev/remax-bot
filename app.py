"""
שרת בוט וואטסאפ — מצגות נדל"ן אוטומטיות + חיפוש קונים
RE/MAX Family | Railway.app deployment
זרימה:
1. סוכן שולח "מצגת" + טקסט + תמונות → מצגת PDF
2. סוכן שולח "מחפש דירה ..." → חיפוש נכסים מהמאגר
3. סוכן שולח "מחפש קונה ..." → חיפוש קונים בשיחות שלו
"""
import os, re, json, time, uuid, base64, tempfile, subprocess, logging, threading
from pathlib import Path
from io import BytesIO
import requests
from flask import Flask, request, jsonify, redirect
# ── Logging ────────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)
app = Flask(__name__)
# [SWR-2 24/08] JSON ב-UTF-8 אמיתי: ברירת המחדל של Flask משדרת כל אות עברית
# כ-\uXXXX (פי 6 בייטים) — נמדד ~1.5MB אוויר ב-/api/newborn לבדו (311K רצפי \u05).
# lossless: אותו תוכן בדיוק, הדפדפן מפענח UTF-8 טבעית. להחזרה: מחיקת שתי השורות.
try:
    app.json.ensure_ascii = False
except Exception:
    app.config["JSON_AS_ASCII"] = False
# [NOINDEX 02/11] השרת של אפי לא אמור להופיע בגוגל (האתר הציבורי הוא refamily.co.il) —
# כל תשובה מסומנת noindex. לא חוסמים ב-robots.txt: גוגל צריך לסרוק כדי לראות את הסימון ולהסיר.
# כיבוי: ROBOTS_NOINDEX=0.
@app.after_request
def _robots_noindex(resp):
    if os.environ.get("ROBOTS_NOINDEX", "1") != "0" and "X-Robots-Tag" not in resp.headers:
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp
# ── Config from env vars ───────────────────────────────────────────────────────
# Maytapi — אופציונלי מאז המעבר ל-360dialog (נשאר לקבוצות וואטסאפ ולחזרה מהירה)
MAYTAPI_TOKEN    = os.environ.get("MAYTAPI_TOKEN", "")
MAYTAPI_PHONE_ID = os.environ.get("MAYTAPI_PHONE_ID", "")
MAYTAPI_PRODUCT  = os.environ.get("MAYTAPI_PRODUCT_ID", "")
# ── WhatsApp Business API רשמי דרך 360dialog (Coexistence על 054-2060001) ─────
# WA_PROVIDER=360dialog + D360_API_KEY ב-Render מפעילים. ברירת מחדל maytapi = אין שינוי התנהגות.
WA_PROVIDER  = (os.environ.get("WA_PROVIDER") or "maytapi").strip().lower()
D360_API_KEY = os.environ.get("D360_API_KEY", "").strip()
D360_BASE    = (os.environ.get("D360_BASE") or "https://waba-v2.360dialog.io").strip().rstrip("/")
# תבנית UTILITY מאושרת עם פרמטר גוף אחד {{1}} — להודעות מחוץ לחלון 24 השעות
WA_TPL_NAME  = os.environ.get("WA_TPL_NAME", "").strip()
WA_TPL_LANG  = (os.environ.get("WA_TPL_LANG") or "he").strip()
CLAUDE_API_KEY   = os.environ["CLAUDE_API_KEY"]
# [MODEL 01/12] claude-sonnet-4-5 הוצא משימוש ב-30/11 וכל חיפושי ה-AI החזירו 0. מעכשיו המודל במקום אחד,
# ואפשר להחליף ב-Render (CLAUDE_MODEL) בלי פריסה של קוד.
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "").strip() or "claude-sonnet-5-5"


def _claude_text(j):
    """[AI-TEXT 02/12] הטקסט מהתשובה. התשובה יכולה לפתוח בבלוק 'thinking' — content[0] אינו בהכרח טקסט
    (כך כל חיפוש שהמודל 'חשב' עליו נפל ב-KeyError: 'text')."""
    return "".join(b.get("text", "") for b in ((j or {}).get("content") or []) if b.get("type") == "text").strip()


def _claude_post(body, timeout=60):
    """קריאת Claude קצרה (פענוח ל-JSON): ב-Sonnet 5.5 בלי שלב חשיבה — מהיר, ולא אוכל את max_tokens.
    מודל שלא מקבל את הפרמטר (400) — ניסיון שני בלעדיו, עם מקום לחשיבה."""
    hd = {"anthropic-version": "2023-06-01", "x-api-key": CLAUDE_API_KEY, "content-type": "application/json"}
    url = "https://api.anthropic.com/v1/messages"
    if str(body.get("model", "")).startswith("claude-sonnet-5-5"):
        r = requests.post(url, headers=hd, json=dict(body, thinking={"type": "between_tools"}), timeout=timeout)
        if r.status_code != 400:
            return r
        log.warning(f"claude thinking param rejected: {r.text[:160]}")
    return requests.post(url, headers=hd, json=dict(body, max_tokens=max(4000, int(body.get("max_tokens", 0)))), timeout=timeout)


TRIGGER_WORD     = os.environ.get("TRIGGER_WORD", "מצגת")
GOOGLE_SHEETS_API_KEY  = os.environ.get("GOOGLE_SHEETS_API_KEY", "")
PROPERTIES_SHEET_ID    = os.environ.get("PROPERTIES_SHEET_ID", "1PnQm-ifyLrh6sBbNNQbNlAHmJWeBnbzXJJERmTuaAVM")
PROPERTIES_SHEET_NAME  = "נכסים"
CONTACTS_SHEET_NAME    = "אנשי קשר"
SEARCH_TRIGGERS        = ["מחפש דירה", "מחפשת דירה", "מחפש נכס", "מחפשת נכס"]
# Apps Script — לחיפוש קונים בשיחות (דוחות נדלן וואן)
APPS_SCRIPT_URL   = os.environ.get("APPS_SCRIPT_URL", "")
APPS_SCRIPT_TOKEN = os.environ.get("APPS_SCRIPT_TOKEN", "")
BUYER_SEARCH_TRIGGERS = ["מחפש קונה", "מחפשת קונה"]
_buyer_calls_cache = {"data": None, "ts": 0}
MAYTAPI_BASE = f"https://api.maytapi.com/api/{MAYTAPI_PRODUCT}/{MAYTAPI_PHONE_ID}"
# מזהי קבוצות וואטסאפ למנהלים (chat id של הקבוצה, למשל 120363xxxxxxxxxx@g.us) — נשלח אליהן בנוסף לסוכן האישי
WA_GROUP_CALLS      = os.environ.get("WA_GROUP_CALLS", "120363409255066492@g.us").strip()       # קבוצת "שיחות"
WA_GROUP_SIGNATURES = os.environ.get("WA_GROUP_SIGNATURES", "120363430208269536@g.us").strip()  # קבוצת "חתימות"
# ── Push notifications (OneSignal) — נחוץ לאפליקציה הנייד, לא להסיר ──────────────
ONESIGNAL_APP_ID   = "f13c245a-17c2-415d-a81d-41a3df58e1a9"
ONESIGNAL_REST_KEY = os.environ.get("ONESIGNAL_REST_KEY", "")   # נשמר ב-Render בלבד, לא בקוד
# ── Google Sign-In + Calendar — נחוץ לכניסה עם גוגל וסנכרון יומן (לא להסיר) ───────
# כל המפתחות נשמרים ב-Render בלבד, לא בקוד. ריק = הפיצ'ר רדום והכניסה הרגילה לא מושפעת.
GOOGLE_CLIENT_ID     = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REDIRECT_URI  = os.environ.get("GOOGLE_REDIRECT_URI", "https://remax-bot.onrender.com/auth/google/callback").strip()
_PUSH_LAST = {}   # אבחון אחרון של שליחת Push — לצפייה ב-/api/push/test
OWNER_PUSH_ID = "505709865"   # טלפון אייל (9 ספרות) — אליאס הפוש של הבעלים (במקום "owner" שירד)
_QUIET_PATH = os.path.join(os.environ.get("MAP_CACHE_DIR", "") or os.path.dirname(__file__), "quiet_mode.json")

# ── [SHABBAT 16/10 אייל] השתקה אוטומטית: שעה לפני כניסת שבת/חג עד שעה אחרי צאתם (זמני חיפה) ──
# "יש כפתור כיבוי התראות (פוש) וגם כפתור שלא שולח וואטסאפ — שתכבה את שניהם ותדליק שעה אחרי צאת שבת
# ושעה לפני כניסה בשישי". הזמנים: tools/shabbat_times_haifa.json (hebcal, 2026–2031). כיבוי: SHABBAT_AUTO=0.
def _shabbat_windows(events):
    """[['c'|'h', 'YYYY-MM-DDTHH:MM'], ...] → [(הדלקה, הבדלה)] — חג צמוד לשבת = חלון אחד (מההדלקה הראשונה)."""
    import datetime as _dts
    out, start = [], None
    for k, t in sorted(events or [], key=lambda e: e[1]):
        try:
            ts = _dts.datetime.strptime(t[:16], "%Y-%m-%dT%H:%M")
        except Exception:
            continue
        if k == "c" and start is None:
            start = ts
        elif k == "h" and start is not None:
            out.append((start, ts))
            start = None
    return out


def _in_shabbat_window(now, windows, before=60, after=60):
    import datetime as _dts
    return any(a - _dts.timedelta(minutes=before) <= now < b + _dts.timedelta(minutes=after) for a, b in windows or [])


_SHABBAT_W = {"w": None}
def _shabbat_quiet_now():
    if (os.environ.get("SHABBAT_AUTO") or "1").strip() == "0":
        return False
    try:
        if _SHABBAT_W["w"] is None:
            p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "shabbat_times_haifa.json")
            with open(p, encoding="utf-8") as f:
                _SHABBAT_W["w"] = _shabbat_windows(json.load(f).get("events"))
        from zoneinfo import ZoneInfo
        import datetime as _dts
        now = _dts.datetime.now(ZoneInfo("Asia/Jerusalem")).replace(tzinfo=None)
        return _in_shabbat_window(now, _SHABBAT_W["w"])
    except Exception:
        return False


def _quiet_mode():
    """מצב שקט: QUIET_MODE ב-env גובר תמיד; שבת/חג אוטומטית (16/10); אחרת — המתג מהקונסולה (נשמר לדיסק)."""
    if (os.environ.get("QUIET_MODE") or "").strip():
        return True
    if _shabbat_quiet_now():
        return True
    try:
        with open(_QUIET_PATH, "r", encoding="utf-8") as f:
            return bool(json.load(f).get("on"))
    except Exception:
        return False

def _quiet_set(on):
    try:
        with open(_QUIET_PATH, "w", encoding="utf-8") as f:
            json.dump({"on": bool(on)}, f)
        return True
    except Exception:
        return False

_QUIET_START = int(os.environ.get("QUIET_HOURS_START", "22") or 22)   # 22:00
_QUIET_END   = int(os.environ.get("QUIET_HOURS_END", "8") or 8)       # 08:00
def _quiet_hours():
    """שעות שקט (ברירת מחדל 22:00–08:00, שעון ישראל): חוסם פוש ווואטסאפ אוטומטיים
    מהמערכת. לא חל על SMS כניסה (קוד התחברות) ולא על פעולות שהמשתמש יזם."""
    try:
        from zoneinfo import ZoneInfo
        import datetime as _dtq
        h = _dtq.datetime.now(ZoneInfo("Asia/Jerusalem")).hour
    except Exception:
        import datetime as _dtq
        h = (_dtq.datetime.utcnow().hour + 3) % 24   # קירוב לשעון ישראל
    if _QUIET_START == _QUIET_END:
        return False
    if _QUIET_START < _QUIET_END:               # חלון באותו יום
        return _QUIET_START <= h < _QUIET_END
    return h >= _QUIET_START or h < _QUIET_END   # חלון שחוצה חצות (22→8)

def _send_push_raw(title, body, external_id=OWNER_PUSH_ID, path=None):
    """שולח התראת Push דרך OneSignal לפי external_id (alias). מחזיר True/False.
    שומר אבחון מלא ב-_PUSH_LAST (סטטוס + תגובת OneSignal) לצורך /api/push/test."""
    global _PUSH_LAST
    if _quiet_mode():   # מתג השתקה כללי (שבת/חג/תחזוקה) — env או כפתור בקונסולה
        _PUSH_LAST = {"ok": False, "reason": "QUIET_MODE"}
        log.info("QUIET_MODE — push suppressed")
        return False
    if _quiet_hours():   # שעות לילה (22:00–08:00) — לא מטרידים בפוש
        _PUSH_LAST = {"ok": False, "reason": "QUIET_HOURS"}
        return False
    if _switch_off("push_off"):   # [CRM-2] כיבוי כל הפושים מלוח הבקרה
        _PUSH_LAST = {"ok": False, "reason": "PUSH_OFF"}
        return False
    if not ONESIGNAL_REST_KEY:
        _PUSH_LAST = {"ok": False, "reason": "no_rest_key (משתנה הסביבה ONESIGNAL_REST_KEY לא מוגדר ב-Render)"}
        return False
    ids = external_id if isinstance(external_id, list) else [external_id]
    payload = {
        "app_id": ONESIGNAL_APP_ID,
        "target_channel": "push",
        "include_aliases": {"external_id": ids},
        "headings": {"en": title},
        "contents": {"en": body},
    }
    # [PUSH-OPEN 01/12] לאן לנווט בלחיצה — האפליקציה (iOS build 15+) פותחת את הנתיב בתוך אפי.
    # גרסאות ישנות של האפליקציה מתעלמות מהשדה ונפתחות בבית כמו קודם.
    if path and str(path).startswith("/"):
        payload["data"] = {"path": str(path)[:400]}
    def _post(scheme):
        return requests.post(
            "https://api.onesignal.com/notifications",
            headers={"Authorization": scheme + " " + ONESIGNAL_REST_KEY,
                     "Content-Type": "application/json"},
            json=payload, timeout=10)
    try:
        scheme = "Key"
        r = _post(scheme)
        # מפתח legacy של OneSignal דורש 'Basic' במקום 'Key' — ננסה אוטומטית אם נדחה
        if r.status_code in (401, 403):
            r2 = _post("Basic")
            if r2.status_code not in (401, 403):
                r, scheme = r2, "Basic"
        _PUSH_LAST = {"ok": r.ok, "status": r.status_code, "scheme": scheme,
                      "ids": ids, "resp": (r.text or "")[:600]}
        if not r.ok:
            log.error(f"push http {r.status_code} ({scheme}): {(r.text or '')[:300]}")
        return r.ok
    except Exception as e:
        _PUSH_LAST = {"ok": False, "ids": ids, "reason": str(e)[:300]}
        log.error(f"push error: {e}")
        return False
def send_push(title, body, external_id=OWNER_PUSH_ID, path=None):
    """[CRM-2 19/10] כל פוש נרשם ביומן ('נכנס ויוצא' ב-CRM): כותרת + מספר נמענים, בלי התוכן.
    path — נתיב באפי שנפתח בלחיצה על ההתראה (למשל /v2/newborn?k=...)."""
    ok = _send_push_raw(title, body, external_id, path)
    if _PUSH_LAST.get("reason") not in ("QUIET_MODE", "QUIET_HOURS", "PUSH_OFF") if isinstance(_PUSH_LAST, dict) else True:
        try:
            ids = external_id if isinstance(external_id, list) else [external_id]
            who = [_flow_to(x).split(" ·")[0] for x in ids[:3]]
            to = ", ".join(w for w in who if w) + (" ועוד %d" % (len(ids) - 3) if len(ids) > 3 else "")
            _log_activity("פוש", "system", "", "פוש — " + ("נשלח" if ok else "נכשל"),
                          " · ".join(x for x in (to, str(title)[:40], _flow_snip(body, 60)) if x))
        except Exception:
            pass
    return ok
# ── Temp dir for processing ────────────────────────────────────────────────────
WORK_DIR = Path(tempfile.gettempdir()) / "remax_bot"
WORK_DIR.mkdir(exist_ok=True)
# ── Active sessions: phone → {text, images, timer} ────────────────────────────
sessions = {}
SESSION_TIMEOUT = 45
# ══════════════════════════════════════════════════════════════════════════════
# MAYTAPI HELPERS
# ══════════════════════════════════════════════════════════════════════════════
def maytapi_headers():
    return {"x-maytapi-key": MAYTAPI_TOKEN, "Content-Type": "application/json"}
_WA_LAST = {}   # אבחון אחרון של שליחת WhatsApp — לצפייה ב-/api/wa/test
_wa_throttle = {"ts": 0.0}
_wa_throttle_lock = threading.Lock()
WA_MIN_GAP = float(os.environ.get("WA_MIN_GAP", "4") or 4)   # שניות מינימום בין הודעות

def _wa_auto_on():
    """התראות וואטסאפ אוטומטיות מהשרת (שיחה חדשה/חתימה). מושהות כברירת מחדל —
    בקשת אייל (2026-07-06), שוקל מעבר ל-API הרשמי. הפעלה מחדש: המתג "וואטסאפ
    אוטומטי" בניהול /v2/admin (config v2_policies.wa_auto). תשובות הבוט לפקודות
    ושליחת חוזים ע"י סוכן אינן מושפעות — הן "מבחירה"."""
    if _quiet_hours():   # שעות לילה (22:00–08:00) — לא שולחים וואטסאפ אוטומטי
        return False
    try:
        return bool((_load_config().get("v2_policies") or {}).get("wa_auto"))
    except Exception:
        return False

def _maytapi_send_text(to: str, text: str):
    """שולח הודעת WhatsApp דרך Maytapi. מחזיר True/False לפי הצלחה אמיתית (success מ-Maytapi)."""
    global _WA_LAST
    if _quiet_mode():   # מתג השתקה כללי (שבת/חג/תחזוקה) — env או כפתור בקונסולה
        _WA_LAST = {"ok": False, "reason": "QUIET_MODE"}
        log.info("QUIET_MODE — WhatsApp suppressed")
        return False
    # מגביל-קצב: מרווח מינימלי בין הודעות — מונע פרצים שגורמים ל-WhatsApp לחסום את המספר
    with _wa_throttle_lock:
        _gap = time.time() - _wa_throttle["ts"]
        if _gap < WA_MIN_GAP:
            time.sleep(WA_MIN_GAP - _gap)
        _wa_throttle["ts"] = time.time()
    try:
        r = requests.post(f"{MAYTAPI_BASE}/sendMessage",
            headers=maytapi_headers(),
            json={"to_number": to, "type": "text", "message": text}, timeout=20)
        ok = False
        try:
            j = r.json()
            ok = bool(r.ok and isinstance(j, dict) and j.get("success"))
        except Exception:
            pass
        _WA_LAST = {"ok": ok, "status": r.status_code, "to": to, "resp": (r.text or "")[:400]}
        log.info(f"send_text → {to} · {r.status_code} ok={ok} · {(r.text or '')[:150]}")
        return ok
    except Exception as e:
        _WA_LAST = {"ok": False, "to": to, "reason": str(e)[:200]}
        log.error(f"send_text error: {e}")
        return False
def download_profile_pic(phone: str, dest: Path) -> bool:
    """הורד תמונת פרופיל ושמור לקובץ — מנסה כמה endpoints (Maytapi בלבד; ב-API הרשמי אין תמונת פרופיל)"""
    if _d360_on() or not MAYTAPI_TOKEN:
        return False
    try:
        number = phone.replace("+","").replace("-","").strip()
        number_at = f"{number}@c.us"
        endpoints = [
            {"method": "GET",  "url": f"{MAYTAPI_BASE}/getProfilePic", "params": {"number": number_at}},
            {"method": "GET",  "url": f"{MAYTAPI_BASE}/getProfilePic", "params": {"number": number}},
            {"method": "POST", "url": f"{MAYTAPI_BASE}/getProfilePic", "json": {"number": number_at}},
            {"method": "GET",  "url": f"{MAYTAPI_BASE}/profile/pic",   "params": {"number": number_at}},
        ]
        for ep in endpoints:
            try:
                if ep["method"] == "GET":
                    r = requests.get(ep["url"], headers=maytapi_headers(),
                        params=ep.get("params"), timeout=10)
                else:
                    r = requests.post(ep["url"], headers=maytapi_headers(),
                        json=ep.get("json"), timeout=10)
                log.info(f"Profile pic endpoint {ep['url']}: {r.status_code} {r.text[:100]}")
                if r.status_code == 200:
                    data = r.json()
                    pic_url = (data.get("data") or data.get("url") or
                               data.get("imgUrl") or data.get("profilePicUrl") or
                               data.get("image"))
                    if pic_url and pic_url.startswith("http"):
                        img_r = requests.get(pic_url, timeout=15)
                        if img_r.status_code == 200:
                            dest.write_bytes(img_r.content)
                            log.info("Profile pic downloaded OK")
                            return True
            except Exception as ex:
                log.warning(f"Endpoint {ep['url']} failed: {ex}")
                continue
    except Exception as e:
        log.error(f"Download profile pic error: {e}")
    return False
def _maytapi_send_document(to: str, file_path: str, filename: str, caption: str = ""):
    with open(file_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    r = requests.post(f"{MAYTAPI_BASE}/sendMessage",
        headers=maytapi_headers(),
        json={
            "to_number": to,
            "type": "media",
            "message": f"data:application/pdf;base64,{b64}",
            "text": caption,
            "filename": filename,
        })
    log.info(f"send_document → {r.status_code} {r.text[:120]}")
    return r.status_code == 200
def _maytapi_download_media(url: str, dest: Path) -> bool:
    try:
        r = requests.get(url, headers={"x-maytapi-key": MAYTAPI_TOKEN}, timeout=30)
        if r.status_code == 200:
            dest.write_bytes(r.content)
            return True
        log.warning(f"Media download failed: {r.status_code}")
        return False
    except Exception as e:
        log.error(f"Download error: {e}")
        return False
# ══════════════════════════════════════════════════════════════════════════════
# 360dialog — WhatsApp Business API רשמי + מתג ספק (send_text / send_document / download_media)
# ══════════════════════════════════════════════════════════════════════════════
_WA_CALL_LOG = []     # אבחון: לאן נשלחה כל התראת שיחה ומה חזר (29/09)
_WA_DIAG_PATH = os.path.join(os.environ.get("MAP_CACHE_DIR", "") or os.path.dirname(os.path.abspath(__file__)),
                             "wa_diag.json")   # 30/09: יומן אבחון על הדיסק — שורד דיפלוי
_wa_diag_lock = threading.Lock()

def _il_now_hm():
    """שעה בשעון ישראל ליומן האבחון (השרת רץ ב-UTC)."""
    try:
        from zoneinfo import ZoneInfo
        from datetime import datetime
        return datetime.now(ZoneInfo("Asia/Jerusalem")).strftime("%d/%m %H:%M")
    except Exception:
        return time.strftime("%d/%m %H:%M")

def _wa_diag_load():
    try:
        with open(_WA_DIAG_PATH, encoding="utf-8") as f:
            d = json.load(f) or {}
        _WA_CALL_LOG[:] = list(d.get("calls") or [])[-60:]
        _WA_STATUS_LOG[:] = list(d.get("statuses") or [])[-60:]
    except Exception:
        pass

_WA_HEART = {}   # 04/10: דופק לולאת השיחות (מתי רצה, כמה שורות, מאיזה תהליך)

def _wa_diag_read():
    try:
        with open(_WA_DIAG_PATH, encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}

def _wa_diag_save():
    """04/10: שמירה עם מיזוג מול הדיסק — בטוח גם כשיותר מתהליך אחד כותב (לולאה/ווב-הוק)."""
    with _wa_diag_lock:
        try:
            d = _wa_diag_read()
            def _merge(old, new, key):
                seen, out = set(), []
                for x in list(old or []) + list(new or []):
                    k = key(x)
                    if k in seen: continue
                    seen.add(k); out.append(x)
                return out[-60:]
            calls = _merge(d.get("calls"), _WA_CALL_LOG,
                           lambda x: (x.get("at"), x.get("reason"), x.get("caller"), x.get("call_time")))
            sts = _merge(d.get("statuses"), _WA_STATUS_LOG,
                         lambda x: (x.get("to"), x.get("ts"), x.get("status")))
            heart = dict(d.get("heartbeat") or {})
            if _WA_HEART: heart.update(_WA_HEART)
            with open(_WA_DIAG_PATH, "w", encoding="utf-8") as f:
                json.dump({"calls": calls, "statuses": sts, "heartbeat": heart}, f, ensure_ascii=False)
        except Exception as e:
            log.warning(f"wa_diag save: {e}")

def _agent_vphones9():
    """04/10: כל המספרים הווירטואליים (מרכזיה) של הסוכנים — אין להם וואטסאפ, לא שולחים אליהם."""
    out = set()
    try:
        for ag in (_load_config().get("agents") or []):
            v = _last9(ag.get("vphone", ""))
            if v: out.add(v)
    except Exception:
        pass
    try:
        for vp in (fetch_agent_virtual_phones() or {}).values():
            v = _last9(vp)
            if v: out.add(v)
    except Exception:
        pass
    return out

def _wa_call_diag(r, reason, targets=None, sent=None, vphone=""):
    """רישום כל שיחה חדשה + למה נשלחה/לא נשלחה התראה."""
    try:
        _WA_CALL_LOG.append({"at": _il_now_hm(), "reason": reason,
                             "agent": str((r or {}).get("agent", "")),
                             "caller": str((r or {}).get("caller_phone", "")),
                             "call_time": str((r or {}).get("received_at", ""))[:16],
                             "vphone": vphone, "targets": sorted(targets or []), "sent": sent or []})
        del _WA_CALL_LOG[:-60]
        _wa_diag_save()
    except Exception:
        pass
_WA_STATUS_LOG = []   # סטטוסים אחרונים מ-webhook של 360 (נמסר/נקרא/נכשל) — לאבחון ב-/api/wa/test
_WA_WINDOW_PATH = os.path.join(os.environ.get("MAP_CACHE_DIR", "") or os.path.dirname(os.path.abspath(__file__)),
                               "wa_window.json")
_wa_window = None      # wa_id → חותמת זמן של ההודעה הנכנסת האחרונה (חלון 24 שעות של Meta)
_wa_window_lock = threading.Lock()

def _d360_on():
    return WA_PROVIDER in ("360dialog", "360", "d360") and bool(D360_API_KEY)

def _maytapi_on():
    return bool(MAYTAPI_TOKEN and MAYTAPI_PHONE_ID and MAYTAPI_PRODUCT)

def _d360_headers(json_body=True):
    h = {"D360-API-KEY": D360_API_KEY}
    if json_body: h["Content-Type"] = "application/json"
    return h

def _wa_digits(to):
    return re.sub(r"\D", "", str(to or "").split("@")[0])

def _wa_window_get():
    global _wa_window
    if _wa_window is None:
        try:
            with open(_WA_WINDOW_PATH, encoding="utf-8") as f: _wa_window = json.load(f) or {}
        except Exception:
            _wa_window = {}
    return _wa_window

def _wa_window_mark(wa_id):
    d = _wa_digits(wa_id)
    if not d: return
    with _wa_window_lock:
        w = _wa_window_get(); w[d] = time.time()
        cutoff = time.time() - 2 * 86400   # ניקוי רשומות ישנות
        for k in [k for k, v in w.items() if v < cutoff]: w.pop(k, None)
        try:
            with open(_WA_WINDOW_PATH, "w", encoding="utf-8") as f: json.dump(w, f)
        except Exception as e:
            log.warning(f"wa_window save: {e}")

def _wa_window_open(to):
    """האם הנמען כתב לנו ב-24 השעות האחרונות (מותר טקסט חופשי). מרווח ביטחון של 10 דק'."""
    ts = _wa_window_get().get(_wa_digits(to))
    return bool(ts and time.time() - ts < 24 * 3600 - 600)

def _tpl_param(text):
    """Meta אוסרת ירידות שורה/טאבים/4+ רווחים בפרמטר תבנית — משטחים לשורה אחת."""
    t = str(text or "").replace("\r", "")
    t = " | ".join(x.strip() for x in t.split("\n") if x.strip())
    t = re.sub(r"[\t ]{2,}", " ", t)
    return t[:1000]

def _switch_off(name):
    """[CRM-2 19/10] מתגי כיבוי מלוח הבקרה (config v2_switches): wa_official_off / push_off."""
    try:
        return bool((_load_config().get("v2_switches") or {}).get(name))
    except Exception:
        return False

# ── [CRM-FLOW 19/10] פירוט ל'נכנס ויוצא' (אייל: "תוסיף פירוט בלוג"): למי, מטרה, תוכן קצר בלי קישורים ──
def _buyer_phone_names():
    """last9 → 'שם (קונה)' — מטמון 10 דק' (רק לפירוט ביומן)."""
    m = _cache_get("flow_buyer_names", 600)
    if m is not None:
        return m
    m = {}
    try:
        for b in _fetch_manual_buyers() or []:
            l9 = _last9(str(b.get("phone") or ""))
            if l9 and b.get("name"):
                m.setdefault(l9, str(b.get("name")).strip() + " (קונה)")
    except Exception:
        pass
    _cache_put("flow_buyer_names", m)
    return m

def _flow_to(phone):
    """נמען לתצוגה ביומן: שם לפי הטלפון (צוות, ואז קונים) + 4 ספרות אחרונות."""
    l9 = _last9(str(phone or ""))
    if not l9:
        return ""
    nm = ""
    for src in (web_phone_name_map, web_contacts_phone_name, _buyer_phone_names):
        try:
            nm = str((src() or {}).get(l9) or "").strip()
        except Exception:
            nm = ""
        if nm:
            break
    return (nm + " ·…" + l9[-4:]) if nm else ("…" + l9[-4:])

def _flow_snip(text, n=70):
    """תוכן קצר לשורה אחת — קישורים מוחלפים ב-[קישור] (טוקנים של חתימה/דף קונה לא נכנסים ליומן)."""
    t = re.sub(r"https?://\S+", "[קישור]", str(text or ""))
    t = " ".join(t.split())
    return (t[:n] + "…") if len(t) > n else t

def _sms_purpose(body):
    """מטרת ה-SMS בלי התוכן (קודי כניסה לא נרשמים לעולם)."""
    b = str(body or "")
    if re.search(r"קוד|code", b, re.I):
        return "קוד כניסה"
    if "/s/" in b:
        return "קישור חתימה"
    if "/b/" in b:
        return "דף קונה"
    if "הוזמנת" in b or "הזמנה" in b:
        return "הזמנה לאפליקציה"
    return "הודעה"

def _wa_payload_detail(payload):
    """פירוט שליחת וואטסאפ רשמי: למי · תבנית/סוג · תוכן קצר."""
    p = payload or {}
    typ = str(p.get("type") or "")
    parts = [_flow_to(p.get("to"))]
    if typ == "template":
        tpl = p.get("template") or {}
        parts.append(str(tpl.get("name") or "template"))
        txt = " | ".join(str(x.get("text") or "") for c in (tpl.get("components") or []) for x in (c.get("parameters") or [])
                         if isinstance(x, dict) and x.get("type") == "text")
        if txt:
            parts.append(_flow_snip(txt))
    elif typ == "text":
        parts.append(_flow_snip((p.get("text") or {}).get("body")))
    elif typ == "document":
        parts.append("מסמך " + str((p.get("document") or {}).get("filename") or ""))
    else:
        parts.append(typ)
    return " · ".join(x for x in parts if x)

class _BlockedResp:
    ok, status_code, text = False, 0, "blocked by switch (wa_official_off)"
    def json(self): return {}

def _d360_post_message(payload):
    if _switch_off("wa_official_off"):   # כיבוי כל הוואטסאפ הרשמי מלוח הבקרה
        try:
            _log_activity("וואטסאפ רשמי", "system", "", "וואטסאפ רשמי — מושבת", _wa_payload_detail(payload))
        except Exception:
            pass
        return False, _BlockedResp()
    r = requests.post(f"{D360_BASE}/messages", headers=_d360_headers(), json=payload, timeout=20)
    try: j = r.json()
    except Exception: j = {}
    ok = bool(r.ok and isinstance(j, dict) and j.get("messages"))
    # [CRM-3 19/10] אייל: "כמה הודעות יצאו מתוך הוואטסאפ הרשמי" — כל שליחה (טקסט/תבנית/מסמך) עוברת כאן
    try:
        _det = _wa_payload_detail(payload)
        if not ok:   # [01/11 אייל] קוד השגיאה של 360dialog ביומן — לראות מיד למה נדחה
            _e = _d360_err(r)
            if _e:
                _det = str(_det or "")[:280] + " · שגיאה: " + _e   # בסוף — לוח הבקרה קורא 'למי · תבנית' מההתחלה
        _log_activity("וואטסאפ רשמי", "system", "", "וואטסאפ רשמי — " + ("נשלח" if ok else "נכשל"), _det)
    except Exception:
        pass
    return ok, r

def _d360_err(r):
    """תשובת שגיאה של 360dialog/Meta → 'HTTP 400 · 131047 · הסבר' (עד 200 תווים). בלי תשובה → ''."""
    if r is None:
        return ""
    try:
        st = int(getattr(r, "status_code", 0) or 0)
    except Exception:
        st = 0
    code, msg = "", ""
    try:
        j = r.json()
    except Exception:
        j = None
    if isinstance(j, dict):
        er = j.get("error")
        if not isinstance(er, dict):
            ers = j.get("errors")
            er = ers[0] if isinstance(ers, list) and ers and isinstance(ers[0], dict) else None
        if isinstance(er, dict):
            code = str(er.get("code") or "")
            det = (er.get("error_data") or {}).get("details") if isinstance(er.get("error_data"), dict) else ""
            msg = " — ".join(x for x in (str(er.get("message") or er.get("title") or ""), str(det or "")) if x)
        elif isinstance(j.get("meta"), dict):
            msg = str(j["meta"].get("developer_message") or "")
    elif st:
        msg = str(getattr(r, "text", "") or "")[:60]
    return " · ".join(x for x in ("HTTP %d" % st if st else "", code, msg.strip()) if x)[:200]

def _d360_send_text(to: str, text: str, force_template=False):
    global _WA_LAST
    num = _wa_digits(to)
    use_tpl = bool(WA_TPL_NAME) and (force_template or not _wa_window_open(num))
    if use_tpl:
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": num,
                   "type": "template",
                   "template": {"name": WA_TPL_NAME, "language": {"code": WA_TPL_LANG},
                                "components": [{"type": "body", "parameters": [
                                    {"type": "text", "text": _tpl_param(text)}]}]}}
    else:
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": num,
                   "type": "text", "text": {"body": text[:4096], "preview_url": True}}
    try:
        ok, r = _d360_post_message(payload)
        _WA_LAST = {"ok": ok, "provider": "360dialog", "mode": "template" if use_tpl else "text",
                    "status": r.status_code, "to": num, "resp": (r.text or "")[:400]}
        if not use_tpl and not WA_TPL_NAME and not _wa_window_open(num):
            _WA_LAST["warning"] = "מחוץ לחלון 24ש' ואין WA_TPL_NAME — Meta צפויה לדחות (שגיאה 131047 ב-webhook)"
        log.info(f"send_text[360] → {num} · {r.status_code} ok={ok} mode={_WA_LAST['mode']} · {(r.text or '')[:150]}")
        return ok
    except Exception as e:
        _WA_LAST = {"ok": False, "provider": "360dialog", "to": num, "reason": str(e)[:200]}
        log.error(f"send_text[360] error: {e}")
        return False

def send_text(to: str, text: str):
    """שולח וואטסאפ דרך הספק הפעיל. קבוצות (@g.us) — רק דרך Maytapi (ה-API הרשמי לא שולח לקבוצות קיימות)."""
    global _WA_LAST
    is_group = "@g.us" in str(to or "")
    if is_group and _d360_on():   # ה-API הרשמי לא שולח לקבוצות — מנהלים מקבלים אישית (_send_managers)
        _WA_LAST = {"ok": False, "to": to, "reason": "group_unsupported_on_360"}
        log.info(f"send_text: group {to} skipped (360dialog)")
        return False
    if not _d360_on():
        return _maytapi_send_text(to, text)
    if _quiet_mode():
        _WA_LAST = {"ok": False, "reason": "QUIET_MODE"}
        log.info("QUIET_MODE — WhatsApp suppressed")
        return False
    with _wa_throttle_lock:   # ב-API הרשמי אין סכנת חסימה — מרווח קטן בלבד
        _gap = time.time() - _wa_throttle["ts"]
        if _gap < 0.3: time.sleep(0.3 - _gap)
        _wa_throttle["ts"] = time.time()
    return _d360_send_text(to, text)

def _send_managers(msg, exclude9=None):
    """הודעה אישית לכל מנהל (במקום קבוצת וואטסאפ — ה-API הרשמי לא תומך בקבוצות).
    exclude9 = סט 9 ספרות אחרונות שכבר קיבלו (למשל הסוכן עצמו) — שלא יקבלו פעמיים."""
    sent = set(_last9(x) for x in (exclude9 or ()) if _last9(x))
    for m9 in _manager_push_ids():
        m9 = _last9(m9)
        if not m9 or m9 in sent: continue
        sent.add(m9)
        w = _wa_phone(m9)
        if w:
            try: send_text(w, msg)
            except Exception: pass

def send_document(to: str, file_path: str, filename: str, caption: str = ""):
    if not _d360_on():
        return _maytapi_send_document(to, file_path, filename, caption)
    try:
        import mimetypes
        mime = mimetypes.guess_type(filename)[0] or "application/pdf"
        with open(file_path, "rb") as f:
            up = requests.post(f"{D360_BASE}/media", headers=_d360_headers(False),
                               data={"messaging_product": "whatsapp"},
                               files={"file": (filename, f, mime)}, timeout=60)
        mid = (up.json() or {}).get("id") if up.ok else None
        if not mid:
            log.error(f"send_document[360] upload failed {up.status_code} {up.text[:200]}")
            return False
        doc = {"id": mid, "filename": filename}
        if caption: doc["caption"] = caption[:1024]
        ok, r = _d360_post_message({"messaging_product": "whatsapp", "recipient_type": "individual",
                                    "to": _wa_digits(to), "type": "document", "document": doc})
        log.info(f"send_document[360] → {r.status_code} ok={ok} {r.text[:120]}")
        return ok
    except Exception as e:
        log.error(f"send_document[360] error: {e}")
        return False

def download_media(url: str, dest: Path) -> bool:
    """360: מקבל media id (או קישור lookaside) ומוריד. Maytapi: קישור ישיר."""
    if not _d360_on():
        return _maytapi_download_media(url, dest)
    try:
        link = url
        if not str(url).startswith("http"):
            m = requests.get(f"{D360_BASE}/{url}", headers=_d360_headers(False), timeout=15)
            link = (m.json() or {}).get("url", "") if m.ok else ""
        if not link: return False
        link = link.replace("\\", "").replace("https://lookaside.fbsbx.com", D360_BASE)
        r = requests.get(link, headers=_d360_headers(False), timeout=30)
        if r.status_code == 200:
            dest.write_bytes(r.content); return True
        log.warning(f"download_media[360] failed: {r.status_code}")
    except Exception as e:
        log.error(f"download_media[360] error: {e}")
    return False

def _d360_webhook(body):
    """webhook בפורמט Cloud API: מסמן חלון 24ש' לכל שולח ושומר סטטוסים (כולל כישלונות) לאבחון."""
    for entry in body.get("entry") or []:
        for ch in entry.get("changes") or []:
            v = ch.get("value") or {}
            for m in v.get("messages") or []:
                _wa_window_mark(m.get("from", ""))
                try:   # [SOCIAL-VIDEO 02/11] כפתורי "פרסם"/"דלג" של סרטון לרשתות (social_video.vid_on_button)
                    _pl = ""
                    if m.get("type") == "interactive":
                        _pl = ((m.get("interactive") or {}).get("button_reply") or {}).get("id", "")
                    elif m.get("type") == "button":
                        _pl = (m.get("button") or {}).get("payload", "")
                    if str(_pl).startswith("vid:"):
                        globals()["_social_video"].vid_on_button(globals(), m.get("from", ""), _pl)
                except Exception as _ve:
                    log.warning(f"video button hook: {_ve}")
                try:   # [SITE-LEAD 14/10] 'סוכן AI אישי' מהאתר — רק הפורמט המדויק, מטופל ב-thread
                    _sli = globals().get("_site_lead_inbound")
                    if _sli and m.get("type") == "text":
                        _nm = next((str((c.get("profile") or {}).get("name", "") or "") for c in (v.get("contacts") or [])
                                    if c.get("wa_id") == m.get("from")), "")
                        _sli(m.get("from", ""), _nm, (m.get("text") or {}).get("body", ""), mid=str(m.get("id", "") or ""))
                except Exception as _le:
                    log.warning(f"site lead hook: {_le}")
            for st in v.get("statuses") or []:
                rec = {"to": st.get("recipient_id"), "status": st.get("status"), "ts": st.get("timestamp")}
                if st.get("errors"):
                    e0 = st["errors"][0]
                    rec["error"] = f"{e0.get('code')}: {e0.get('title') or e0.get('message')}"
                    log.warning(f"WA status failed → {rec}")
                if st.get("status") in ("failed", "delivered") or rec.get("error"):
                    rec["at"] = _il_now_hm()
                    _WA_STATUS_LOG.append(rec)
                    del _WA_STATUS_LOG[:-60]
                    _wa_diag_save()

# ══════════════════════════════════════════════════════════════════════════════
# CLAUDE API — פירסור טקסט
# ══════════════════════════════════════════════════════════════════════════════
def parse_listing_text(raw_text: str) -> dict:
    prompt = f"""אתה מנתח מודעות נדל"ן בעברית. קרא את הטקסט הבא והחזר JSON בלבד (ללא backticks).
שדות נדרשים:
- address: כתובת מלאה
- city: עיר
- neighborhood: שכונה (אם יש)
- price: מחיר (מספר בלבד, ללא ₪)
- price_display: מחיר לתצוגה (עם ₪)
- rooms: מספר חדרים
- size_sqm: שטח מ"ר (מספר)
- balcony_sqm: מרפסת מ"ר (או null)
- floor: קומה (מספר)
- total_floors: סה"כ קומות
- elevator: true/false
- parking: תיאור חניה או null
- storage: true/false
- shelter: true/false (ממ"ד)
- condition: תיאור מצב הנכס
- agent_name: שם הסוכן
- agent_phone: טלפון (מספרים בלבד, ללא מקפים)
- agency: שם הסוכנות
- property_type: סוג נכס (דירה/פנטהאוז/קוטג'/בית)
- exclusive: true אם בלעדיות
- description: תיאור שיווקי מלא מהמודעה
- highlights: רשימת יתרונות (array of strings)
- image_labels: רשימה של 4 כיתובים לתמונות לפי מה שמוזכר בטקסט (למשל ["סלון","מטבח","חדר הורים","אמבטיה"]) — השתמש תמיד ב-4 פריטים
טקסט:
{raw_text}"""
    r = _claude_post({
            "model": CLAUDE_MODEL,
            "max_tokens": 1500,
            "messages": [{"role": "user", "content": prompt}]
        }, timeout=60)
    if r.status_code != 200:
        log.error(f"Claude API error: {r.text}")
        return {}
    text = _claude_text(r.json())
    text = re.sub(r"```(?:json)?\s*", "", text).strip()
    text = text.strip("`").strip()
    match = re.search(r'\{.*\}', text, re.DOTALL)
    if match:
        text = match.group()
    try:
        return json.loads(text)
    except Exception as e:
        log.error(f"JSON parse error: {e}\nText: {text[:200]}")
        return {}
# ══════════════════════════════════════════════════════════════════════════════
# PDF GENERATOR
# ══════════════════════════════════════════════════════════════════════════════
def install_deps():
    pkgs = ["reportlab", "arabic-reshaper", "python-bidi", "Pillow"]
    subprocess.run(
        ["pip", "install", "--break-system-packages", "-q"] + pkgs,
        capture_output=True)
def has_remax_logo(img_path: Path) -> bool:
    try:
        from PIL import Image
        import numpy as np
        img = Image.open(img_path).convert("RGB")
        arr = np.array(img)
        h, w = arr.shape[:2]
        corners = [arr[:h//4, :w//4], arr[:h//4, 3*w//4:],
                   arr[3*h//4:, :w//4], arr[3*h//4:, 3*w//4:]]
        for region in corners:
            red = (region[:,:,0] > 150) & (region[:,:,1] < 80) & (region[:,:,2] < 80)
            if red.sum() > 50:
                return True
        return False
    except:
        return False
def remove_logo_from_image(img_path: Path, out_path: Path):
    from PIL import Image, ImageFilter, ImageDraw
    import numpy as np
    img = Image.open(img_path).convert("RGB")
    arr = np.array(img, dtype=np.float32)
    h, w = arr.shape[:2]
    crop_top = int(h * 0.25)
    cropped = img.crop((0, crop_top, w, h))
    cropped.save(out_path, "JPEG", quality=93)
def add_remax_logo_to_image(img_path: Path, out_path: Path, logo_path: Path):
    from PIL import Image
    img = Image.open(img_path).convert("RGBA")
    logo = Image.open(logo_path).convert("RGBA")
    iw, ih = img.size
    logo_w = int(iw * 0.22)
    logo_h = int(logo_w * logo.size[1] / logo.size[0])
    logo_r = logo.resize((logo_w, logo_h), Image.LANCZOS)
    mx, my = int(iw * 0.015), int(ih * 0.02)
    img.paste(logo_r, (iw - logo_w - mx, ih - logo_h - my), logo_r)
    img.convert("RGB").save(out_path, "JPEG", quality=93)
def get_area_info(city: str, neighborhood: str) -> list:
    area = neighborhood or city
    if not area:
        return []
    prompt = f"""חפש מידע אמיתי ועדכני על שכונת "{area}" ב{city} לרוכשי דירות.
חפש: תחבורה ציבורית, מוסדות חינוך, מרכזים מסחריים, שטחי טבע, מגמות נדל"ן.
לאחר החיפוש, החזר JSON בלבד — מערך של 5 אובייקטים עם שדות:
- icon (אימוג'י מתאים)
- title (כותרת קצרה בעברית)
- desc (תיאור 1-2 משפטים בעברית עם עובדות אמיתיות)"""
    r = requests.post("https://api.anthropic.com/v1/messages",
        headers={"anthropic-version":"2023-06-01","x-api-key":CLAUDE_API_KEY,"content-type":"application/json"},
        json={
            "model": CLAUDE_MODEL,
            "max_tokens": 2000,
            "tools": [{"type": "web_search_20250305", "name": "web_search"}],
            "messages": [{"role": "user", "content": prompt}]
        }, timeout=50)
    if r.status_code != 200:
        log.error(f"Area info error: {r.text}")
        return []
    content = r.json().get("content", [])
    text = ""
    for block in reversed(content):
        if block.get("type") == "text":
            text = block["text"].strip()
            break
    text = re.sub(r"```json\s*|\s*```", "", text).strip()
    match = re.search(r'\[.*\]', text, re.DOTALL)
    if match:
        try: return json.loads(match.group())
        except: pass
    return []
def get_transactions(city: str, neighborhood: str, rooms: str, address: str) -> list:
    area = neighborhood or city
    street = address.split(",")[0].strip() if address else area
    prompt = f"""חפש עסקאות נדל"ן אמיתיות ועדכניות ברחוב "{street}", {city} לדירות {rooms} חדרים, 2024-2025.
חפש ב: nadlan.gov.il, madlan.co.il, mynet, ynet.
סדר עדיפויות:
1. עסקאות מרחוב {street} עצמו — {rooms} חדרים
2. אם אין — שכונת {area} — {rooms} חדרים
3. מחירים בטווח של עד 30% ממחיר הנכס
4. מהעדכניות ביותר (2025 לפני 2024)
החזר JSON בלבד — מערך 5-6 עסקאות, שדות:
- price: מחיר ב-₪ (למשל "1,800,000 ₪")
- floor: קומה (חובה! אם לא ידוע השתמש ב"?/?" — לעולם לא "לא צוין")
- area: שטח במ"ר (חובה! אם לא ידוע השתמש בשטח ממוצע לאזור — לעולם לא "לא צוין")
- ppm: מחיר/מ"ר מחושב (חובה! חשב price/area — לעולם לא "לא צוין")
- date: תאריך (למשל "מאי 25")
- details: "רח' X — {rooms} חד', [תיאור]"
מיין מהעדכני לישן."""
    r = requests.post("https://api.anthropic.com/v1/messages",
        headers={"anthropic-version":"2023-06-01","x-api-key":CLAUDE_API_KEY,"content-type":"application/json"},
        json={
            "model": CLAUDE_MODEL,
            "max_tokens": 2000,
            "tools": [{"type": "web_search_20250305", "name": "web_search"}],
            "messages": [{"role": "user", "content": prompt}]
        }, timeout=50)
    if r.status_code != 200:
        log.error(f"Transactions error: {r.text}")
        return []
    content = r.json().get("content", [])
    text = ""
    for block in reversed(content):
        if block.get("type") == "text":
            text = block["text"].strip()
            break
    text = re.sub(r"```json\s*|\s*```", "", text).strip()
    match = re.search(r'\[.*\]', text, re.DOTALL)
    if match:
        try: return json.loads(match.group())
        except: pass
    return []
def generate_pdf(data: dict, image_paths: list, session_dir: Path) -> Path:
    """צור PDF פרמיום 6 עמודים בסגנון RE/MAX"""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
        Image as RLImage, PageBreak, HRFlowable
    )
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.enums import TA_RIGHT, TA_CENTER
    from bidi.algorithm import get_display
    import arabic_reshaper
    from PIL import Image as PILImage
    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/local/share/fonts/DejaVuSans.ttf",
        "/app/fonts/DejaVuSans.ttf",
    ]
    font_reg = next((p for p in font_paths if os.path.exists(p)), None)
    if not font_reg:
        font_dir = Path("/tmp/fonts"); font_dir.mkdir(exist_ok=True)
        font_reg = str(font_dir / "DejaVuSans.ttf")
        if not os.path.exists(font_reg):
            r = requests.get("https://github.com/dejavu-fonts/dejavu-fonts/raw/master/ttf/DejaVuSans.ttf")
            Path(font_reg).write_bytes(r.content)
    font_bold = font_reg.replace("DejaVuSans.ttf", "DejaVuSans-Bold.ttf")
    if not os.path.exists(font_bold):
        font_bold = font_reg
    try:
        pdfmetrics.registerFont(TTFont("Reg", font_reg))
    except: pass
    try:
        pdfmetrics.registerFont(TTFont("Bold", font_bold))
    except: pass
    INK   = colors.HexColor("#0D1B2A")
    CHAR  = colors.HexColor("#162030")
    GOLD  = colors.HexColor("#C9972A")
    WARM  = colors.HexColor("#1E3050")
    MID   = colors.HexColor("#90A8C8")
    WHITE = colors.white
    GREEN = colors.HexColor("#4ADE80")
    RED   = colors.HexColor("#CC0033")
    BLUE  = colors.HexColor("#003DA5")
    D1    = colors.HexColor("#1A2438")
    PAGE_W, PAGE_H = A4
    M  = 16*mm
    CW = PAGE_W - 2*M
    def h(text):
        if not text: return ""
        return get_display(arabic_reshaper.reshape(str(text)))
    def S(name, size=11, color=WHITE, align=TA_RIGHT, bold=False, leading=None):
        return ParagraphStyle(name, fontName="Bold" if bold else "Reg",
            fontSize=size, textColor=color, alignment=align,
            leading=leading or size*1.55)
    def fit_img(path, mw, mh):
        try:
            img = PILImage.open(path)
            iw, ih = img.size
            r = min(mw/iw, mh/ih)
            return RLImage(str(path), width=iw*r, height=ih*r)
        except: return None
    def logo_flowable(max_w, max_h):
        logo_path = "/app/logo.png" if os.path.exists("/app/logo.png") else "logo.png"
        if not os.path.exists(logo_path):
            return None
        try:
            logo = PILImage.open(logo_path).convert("RGBA")
            bg = PILImage.new("RGBA", logo.size, (13, 27, 42, 255))
            comp = PILImage.alpha_composite(bg, logo).convert("RGB")
            tmp = str(session_dir / "logo_dark.jpg")
            comp.save(tmp, "JPEG", quality=95)
            iw, ih = comp.size
            r = min(max_w/iw, max_h/ih)
            return RLImage(tmp, width=iw*r, height=ih*r)
        except: return None
    def cover_bg(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(INK)
        canvas.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)
        canvas.setFillColor(BLUE)
        canvas.rect(0, PAGE_H-4*mm, PAGE_W, 4*mm, fill=1, stroke=0)
        canvas.setFillColor(RED)
        canvas.rect(0, PAGE_H-8*mm, PAGE_W, 4*mm, fill=1, stroke=0)
        canvas.setFillColor(GOLD)
        canvas.rect(0, 0, PAGE_W, 2*mm, fill=1, stroke=0)
        canvas.restoreState()
    def inner_bg(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(INK)
        canvas.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)
        canvas.setFillColor(BLUE)
        canvas.rect(0, PAGE_H-4*mm, PAGE_W, 4*mm, fill=1, stroke=0)
        canvas.setFillColor(RED)
        canvas.rect(0, PAGE_H-13*mm, PAGE_W, 9*mm, fill=1, stroke=0)
        agent = f"{data.get('agent_name','')} | {data.get('agency','RE/MAX Family')} | {data.get('agent_phone','')}"
        canvas.setFillColor(WHITE)
        canvas.setFont("Bold", 8)
        canvas.drawCentredString(PAGE_W/2, PAGE_H-10*mm, h(agent))
        canvas.setFillColor(GOLD)
        canvas.rect(0, 0, PAGE_W, 9*mm, fill=1, stroke=0)
        canvas.setFillColor(INK)
        canvas.setFont("Bold", 8)
        canvas.drawCentredString(PAGE_W/2, 3*mm, str(doc.page))
        canvas.setFillColor(BLUE)
        canvas.rect(M-5*mm, 12*mm, 3, PAGE_H-24*mm, fill=1, stroke=0)
        canvas.restoreState()
    def page_cb(canvas, doc):
        cover_bg(canvas, doc) if doc.page == 1 else inner_bg(canvas, doc)
    story = []
    # PAGE 1: COVER
    hero = fit_img(image_paths[0], PAGE_W-2*M, 82*mm) if image_paths else None
    if hero:
        hero.hAlign = "CENTER"
        story.append(Spacer(1, 8*mm))
        story.append(hero)
    story.append(Spacer(1, 5*mm))
    story.append(Table([[""]], colWidths=[CW],
        style=[("LINEABOVE",(0,0),(-1,-1),1.5,GOLD),("TOPPADDING",(0,0),(-1,-1),0)]))
    story.append(Spacer(1, 4*mm))
    excl = "  ✨ בלעדיות | לא פורסמה מעולם  " if data.get("exclusive") else "  🏠 למכירה  "
    story.append(Paragraph(h(excl), S("badge",12,GOLD,TA_CENTER,bold=True)))
    story.append(Spacer(1, 3*mm))
    addr = data.get("address","")
    neighborhood = data.get("neighborhood","")
    city = data.get("city","")
    subtitle = f"{neighborhood} — {city}".strip(" —") if neighborhood else city
    story.append(Paragraph(h(addr), S("addr",26,WHITE,TA_CENTER,bold=True,leading=32)))
    story.append(Paragraph(h(subtitle), S("city",13,MID,TA_CENTER,leading=20)))
    story.append(Spacer(1, 5*mm))
    price_display = data.get("price_display","")
    pt = Table([[Paragraph(h(price_display), S("price",22,GOLD,TA_CENTER,bold=True))]], colWidths=[82*mm])
    pt.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,-1),BLUE),("ROUNDEDCORNERS",[5]),
        ("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7),
        ("ALIGN",(0,0),(-1,-1),"CENTER"),
    ]))
    story.append(Table([[pt]], colWidths=[CW],
        style=[("ALIGN",(0,0),(-1,-1),"CENTER"),("VALIGN",(0,0),(-1,-1),"MIDDLE")]))
    story.append(Spacer(1, 5*mm))
    story.append(Table([[""]], colWidths=[CW],
        style=[("LINEABOVE",(0,0),(-1,-1),1.5,GOLD),("TOPPADDING",(0,0),(-1,-1),0)]))
    story.append(Spacer(1, 4*mm))
    rooms = str(data.get("rooms",""))
    size  = str(data.get("size_sqm",""))
    balc  = str(data.get("balcony_sqm","")) if data.get("balcony_sqm") else "—"
    floor = f"{data.get('floor','')}/{data.get('total_floors','')}"
    stats = []
    for val, lbl in [(rooms,"חדרים"),(size,'מ"ר'),(balc,'מרפסת'),(floor,"קומה")]:
        stats.append(Table([
            [Paragraph(h(val), S("sv",19,GOLD,TA_CENTER,bold=True))],
            [Paragraph(h(lbl), S("sl",9,MID,TA_CENTER))],
        ], colWidths=[CW/4]))
    story.append(Table([stats], colWidths=[CW/4]*4,
        style=[("ALIGN",(0,0),(-1,-1),"CENTER"),("VALIGN",(0,0),(-1,-1),"MIDDLE"),
               ("LINEBEFORE",(1,0),(-1,-1),0.5,CHAR)]))
    story.append(Spacer(1, 5*mm))
    logo = logo_flowable(52*mm, 18*mm)
    if logo:
        logo.hAlign = "CENTER"
        story.append(logo)
        story.append(Spacer(1, 3*mm))
    phone_raw = data.get("agent_phone","")
    agent_line = f"{data.get('agent_name','')}  |  {phone_raw}"
    story.append(Paragraph(h(agent_line), S("ac",10,MID,TA_CENTER)))
    story.append(PageBreak())
    # PAGE 2: GALLERY
    story.append(Spacer(1,5*mm))
    story.append(Paragraph(h("הנכס"), S("sec",16,GOLD,TA_RIGHT,bold=True)))
    story.append(HRFlowable(width="100%",thickness=1.5,color=GOLD,spaceAfter=4*mm))
    ph_w = (CW-3*mm)/2
    ph_h = 54*mm
    if len(image_paths) == 1:
        big = fit_img(image_paths[0], CW, 110*mm)
        if big:
            big.hAlign = "CENTER"
            story.append(big)
    elif len(image_paths) >= 2:
        imgs = image_paths[:4]
        while len(imgs) < 4:
            imgs.append(None)
        row1 = []
        caps1 = []
        img_labels = data.get("image_labels", [])
        captions = (img_labels + ["📷 תמונה 1","📷 תמונה 2","📷 תמונה 3","📷 תמונה 4"])[:4]
        for i in range(2):
            im = fit_img(imgs[i], ph_w, ph_h) if imgs[i] else None
            if im: im.hAlign = "CENTER"
            row1.append(im or Paragraph("",S(f"e{i}",8,MID,TA_CENTER)))
            caps1.append(Paragraph(h(captions[i]), S(f"c{i}",9,MID,TA_CENTER)))
        grid = [row1]
        row_h = [ph_h]
        if len(image_paths) >= 3:
            row2 = []
            for i in range(2, min(4, len(image_paths))):
                im = fit_img(image_paths[i], ph_w, ph_h)
                if im: im.hAlign = "CENTER"
                row2.append(im or Paragraph("",S(f"e2{i}",8,MID,TA_CENTER)))
            while len(row2) < 2:
                row2.append(Paragraph("",S("ep",8,MID,TA_CENTER)))
            grid += [row2]
            row_h += [ph_h]
        story.append(Table(grid, colWidths=[ph_w,ph_w], rowHeights=row_h,
            style=[("ALIGN",(0,0),(-1,-1),"CENTER"),("VALIGN",(0,0),(-1,-1),"MIDDLE"),
                   ("COLPADDING",(0,0),(-1,-1),2),("ROWPADDING",(0,0),(-1,-1),1)]))
    story.append(Spacer(1,4*mm))
    amenities = []
    if data.get("parking"): amenities.append(("P","חניה"))
    if data.get("elevator"): amenities.append(("↑","מעלית"))
    if data.get("storage"): amenities.append(("■","מחסן"))
    if data.get("shelter"): amenities.append(("*",'ממ"ד'))
    if not amenities:
        amenities = [("◆","נכס"),("m",'מ"ר'),("K","מפתח"),("★","איכות")]
    amenities = amenities[:4]
    bar_cells = [Table([
        [Paragraph(icon, S("bi",14,GOLD,TA_CENTER))],
        [Paragraph(h(txt), S("bt",9,WHITE,TA_CENTER,bold=True))],
    ], colWidths=[CW/len(amenities)]) for icon,txt in amenities]
    bt = Table([bar_cells], colWidths=[CW/len(amenities)]*len(amenities))
    bt.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,-1),BLUE),("ALIGN",(0,0),(-1,-1),"CENTER"),
        ("VALIGN",(0,0),(-1,-1),"MIDDLE"),
        ("TOPPADDING",(0,0),(-1,-1),5),("BOTTOMPADDING",(0,0),(-1,-1),5),
        ("ROUNDEDCORNERS",[4]),
    ]))
    story.append(bt)
    story.append(PageBreak())
    # PAGE 3: DETAILS
    story.append(Spacer(1,5*mm))
    story.append(Paragraph(h("פרטי הנכס"), S("sec2",16,GOLD,TA_RIGHT,bold=True)))
    story.append(HRFlowable(width="100%",thickness=1.5,color=GOLD,spaceAfter=4*mm))
    detail_rows = [
        ("כתובת",     data.get("address","")),
        ("מחיר",      data.get("price_display","")),
        ("חדרים",     str(data.get("rooms",""))),
        ("שטח",       f"{data.get('size_sqm','')} מ\"ר"),
        ("מרפסת",     f"{data.get('balcony_sqm','')} מ\"ר" if data.get("balcony_sqm") else ""),
        ("קומה",      f"{data.get('floor','')} מתוך {data.get('total_floors','')}"),
        ("חניה",      str(data.get("parking","")) if data.get("parking") else ""),
        ("מחסן",      "כן" if data.get("storage") else ""),
        ('ממ"ד',      "כן" if data.get("shelter") else ""),
        ("מצב",       data.get("condition","")),
    ]
    rows_data = [[
        Paragraph(h(v), S("dv",11,WHITE,TA_RIGHT,bold=True)),
        Paragraph(h(l), S("dl",10,MID,TA_RIGHT)),
    ] for l,v in detail_rows if v]
    dt = Table(rows_data, colWidths=[CW*0.62, CW*0.38])
    dt.setStyle(TableStyle([
        ("ALIGN",(0,0),(-1,-1),"RIGHT"),("VALIGN",(0,0),(-1,-1),"MIDDLE"),
        ("TOPPADDING",(0,0),(-1,-1),5),("BOTTOMPADDING",(0,0),(-1,-1),5),
        ("LEFTPADDING",(0,0),(-1,-1),8),("RIGHTPADDING",(0,0),(-1,-1),8),
        ("ROWBACKGROUNDS",(0,0),(-1,-1),[CHAR, D1]),
        ("LINEBELOW",(0,0),(-1,-1),0.4,WARM),("ROUNDEDCORNERS",[3]),
    ]))
    story.append(dt)
    story.append(Spacer(1,5*mm))
    desc = data.get("description","")
    if desc:
        story.append(Paragraph(h("על הנכס"), S("sec3",16,GOLD,TA_RIGHT,bold=True)))
        story.append(HRFlowable(width="100%",thickness=1.5,color=GOLD,spaceAfter=4*mm))
        for line in desc.split("\n"):
            if line.strip():
                story.append(Paragraph(h(line.strip()), S("body",11,WHITE,TA_RIGHT,leading=17)))
                story.append(Spacer(1,2*mm))
    story.append(PageBreak())
    # PAGE 4: AREA
    try:
        area_items = data.get("_area_info") or get_area_info(data.get("city",""), data.get("neighborhood",""))
        if area_items:
            story.append(Spacer(1,5*mm))
            area_name = data.get("neighborhood") or data.get("city","")
            story.append(Paragraph(h(f"למה {area_name}?"), S("sec4",16,GOLD,TA_RIGHT,bold=True)))
            story.append(HRFlowable(width="100%",thickness=1.5,color=GOLD,spaceAfter=4*mm))
            for item in area_items:
                if isinstance(item, dict):
                    row = [[
                        Paragraph(h(item.get("desc","")), S("ad",10,WHITE,TA_RIGHT,leading=15)),
                        Paragraph(h(item.get("title","")), S("at",11,WHITE,TA_RIGHT,bold=True)),
                        Paragraph(str(item.get("icon","🏠")), S("ai2",15,GOLD,TA_CENTER)),
                    ]]
                    rt = Table(row, colWidths=[CW*0.60, CW*0.28, CW*0.12])
                    rt.setStyle(TableStyle([
                        ("ALIGN",(0,0),(-1,-1),"RIGHT"),("VALIGN",(0,0),(-1,-1),"TOP"),
                        ("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7),
                        ("LEFTPADDING",(0,0),(-1,-1),8),("RIGHTPADDING",(0,0),(-1,-1),6),
                        ("BACKGROUND",(0,0),(-1,-1),CHAR),("ROUNDEDCORNERS",[4]),
                        ("BOX",(0,0),(-1,-1),0.5,WARM),
                    ]))
                    story.append(rt)
                    story.append(Spacer(1,2.5*mm))
            story.append(PageBreak())
    except Exception as e:
        log.error(f"Area info page error: {e}")
    # PAGE 5: TRANSACTIONS
    try:
        transactions = data.get("_transactions") or get_transactions(
            data.get("city",""), data.get("neighborhood",""),
            str(data.get("rooms","")), data.get("address",""))
        if transactions:
            story.append(Spacer(1,5*mm))
            area_name = data.get("neighborhood") or data.get("city","")
            story.append(Paragraph(
                h(f"דוח עסקאות — {area_name} | {data.get('rooms','')} חדרים | 2024–2025"),
                S("sec5",13,GOLD,TA_RIGHT,bold=True)))
            story.append(HRFlowable(width="100%",thickness=1.5,color=GOLD,spaceAfter=3*mm))
            story.append(Paragraph(h('מקור: רשות המסים, mynet, מדלן | עסקאות מאומתות'),
                S("src",9,MID,TA_RIGHT)))
            story.append(Spacer(1,3*mm))
            col_w = [CW*0.22,CW*0.13,CW*0.13,CW*0.13,CW*0.12,CW*0.27]
            header = [
                Paragraph(h("מחיר עסקה"), S("th",9.5,WHITE,TA_CENTER,bold=True)),
                Paragraph(h("קומה"),       S("th",9.5,WHITE,TA_CENTER,bold=True)),
                Paragraph(h('מ"ר'),       S("th",9.5,WHITE,TA_CENTER,bold=True)),
                Paragraph(h('מחיר/מ"ר'),  S("th",9.5,WHITE,TA_CENTER,bold=True)),
                Paragraph(h("תאריך"),      S("th",9.5,WHITE,TA_CENTER,bold=True)),
                Paragraph(h("פרטים"),      S("th",9.5,WHITE,TA_RIGHT,bold=True)),
            ]
            tbl_data = [header]
            for t in transactions:
                if isinstance(t, dict):
                    tbl_data.append([
                        Paragraph(h(str(t.get("price",""))),   S("td",9.5,GREEN,TA_CENTER,bold=True)),
                        Paragraph(h(str(t.get("floor",""))),   S("td",9.5,WHITE,TA_CENTER)),
                        Paragraph(h(str(t.get("area",""))),    S("td",9.5,WHITE,TA_CENTER)),
                        Paragraph(h(str(t.get("ppm",""))),     S("td",9,MID,TA_CENTER)),
                        Paragraph(h(str(t.get("date",""))),    S("td",9,MID,TA_CENTER)),
                        Paragraph(h(str(t.get("details",""))), S("td",9,WHITE,TA_RIGHT)),
                    ])
            tt = Table(tbl_data, colWidths=col_w)
            tt.setStyle(TableStyle([
                ("BACKGROUND",(0,0),(-1,0),BLUE),
                ("ALIGN",(0,0),(-1,-1),"CENTER"),("VALIGN",(0,0),(-1,-1),"MIDDLE"),
                ("TOPPADDING",(0,0),(-1,-1),5),("BOTTOMPADDING",(0,0),(-1,-1),5),
                ("LEFTPADDING",(0,0),(-1,-1),4),("RIGHTPADDING",(0,0),(-1,-1),4),
                ("ROWBACKGROUNDS",(0,1),(-1,-1),[CHAR, D1]),
                ("LINEBELOW",(0,0),(-1,-1),0.4,WARM),
                ("LINEBELOW",(0,0),(-1,0),1.5,GOLD),
                ("ROUNDEDCORNERS",[3]),("BOX",(0,0),(-1,-1),0.5,WARM),
            ]))
            story.append(tt)
            story.append(Spacer(1,5*mm))
            story.append(HRFlowable(width="100%",thickness=0.5,color=WARM,spaceAfter=4*mm))
            story.append(Paragraph(h("ניתוח השוק"), S("sumh",13,GOLD,TA_RIGHT,bold=True)))
            story.append(Spacer(1,2*mm))
            prices = []
            ppms = []
            for t in transactions:
                if isinstance(t, dict):
                    try:
                        p = str(t.get("price","")).replace("₪","").replace(",","").replace(" ","").strip()
                        if p: prices.append(int(float(p)))
                    except: pass
                    try:
                        pm = str(t.get("ppm","")).replace("~","").replace(",","").replace(" ","").strip()
                        if pm: ppms.append(int(float(pm)))
                    except: pass
            summary_rows = []
            if prices:
                mn, mx = min(prices), max(prices)
                avg_ppm = int(sum(ppms)/len(ppms)) if ppms else 0
                price_display = data.get("price_display","")
                rooms_str = str(data.get("rooms",""))
                shekel = "₪"
                summary_rows = [
                    (f"טווח מחירים — {rooms_str} חד' באזור:", f"{mn:,} – {mx:,} {shekel}"),
                    ('מחיר ממוצע למ"ר:', f"~{avg_ppm:,} {shekel}" if avg_ppm else "—"),
                    ("מחיר השיווק:", f"{price_display}  ← השווה לשוק"),
                ]
            for lbl, val in summary_rows:
                sr = Table([[
                    Paragraph(h(val), S("sv2",11,GREEN,TA_RIGHT,bold=True)),
                    Paragraph(h(lbl), S("sl2",10,MID,TA_RIGHT)),
                ]], colWidths=[CW*0.45, CW*0.55])
                sr.setStyle(TableStyle([
                    ("ALIGN",(0,0),(-1,-1),"RIGHT"),("VALIGN",(0,0),(-1,-1),"MIDDLE"),
                    ("TOPPADDING",(0,0),(-1,-1),5),("BOTTOMPADDING",(0,0),(-1,-1),5),
                    ("LEFTPADDING",(0,0),(-1,-1),8),("RIGHTPADDING",(0,0),(-1,-1),8),
                    ("ROWBACKGROUNDS",(0,0),(-1,-1),[CHAR]),
                    ("LINEBELOW",(0,0),(-1,-1),0.4,WARM),
                ]))
                story.append(sr)
            story.append(Spacer(1,3*mm))
            story.append(Paragraph(
                h("* הנתונים מבוססים על עסקאות שדווחו לרשות המסים ופורסמו בתקשורת. אינם מהווים ייעוץ השקעות."),
                S("disc2",8,MID,TA_RIGHT)))
            story.append(PageBreak())
    except Exception as e:
        log.error(f"Transactions page error: {e}")
    # PAGE 6: CONTACT
    story.append(Spacer(1,10*mm))
    story.append(Paragraph(h(addr), S("recap",18,WHITE,TA_CENTER,bold=True,leading=24)))
    story.append(Spacer(1,3*mm))
    summary = f"{rooms} חדרים | {size} מ\"ר | קומה {floor}"
    story.append(Paragraph(h(summary), S("recap2",11,MID,TA_CENTER)))
    story.append(Spacer(1,5*mm))
    story.append(HRFlowable(width="70%",thickness=1,color=WARM,spaceAfter=5*mm))
    logo2 = logo_flowable(68*mm, 24*mm)
    phone_fmt = phone_raw
    if len(phone_fmt) == 10:
        phone_fmt = f"{phone_fmt[:3]}-{phone_fmt[3:6]}-{phone_fmt[6:]}"
    profile_pic_path = data.get("_profile_pic")
    profile_pic_img = None
    if profile_pic_path and os.path.exists(profile_pic_path):
        try:
            from PIL import Image as PILImg
            pic = PILImg.open(profile_pic_path).convert("RGB")
            size_px = min(pic.size)
            left = (pic.width - size_px) // 2
            top  = (pic.height - size_px) // 2
            pic = pic.crop((left, top, left+size_px, top+size_px))
            pic = pic.resize((200, 200))
            tmp_pic = str(Path(profile_pic_path).parent / "profile_square.jpg")
            pic.save(tmp_pic, "JPEG", quality=90)
            profile_pic_img = RLImage(tmp_pic, width=28*mm, height=28*mm)
            profile_pic_img.hAlign = "CENTER"
        except Exception as e:
            log.error(f"Profile pic in PDF error: {e}")
    contact_rows = []
    if logo2:
        logo2.hAlign = "CENTER"
        contact_rows += [[logo2],[Spacer(1,4*mm)]]
    if profile_pic_img:
        contact_rows += [[profile_pic_img],[Spacer(1,3*mm)]]
    contact_rows += [
        [Paragraph(h(data.get("agent_name","")), S("cn",23,WHITE,TA_CENTER,bold=True))],
        [Spacer(1,2*mm)],
        [Paragraph(h(data.get("agency","RE/MAX Family")), S("ct",11,MID,TA_CENTER))],
        [Spacer(1,6*mm)],
        [Paragraph(h(f"📲  {phone_fmt}"), S("cp",21,GOLD,TA_CENTER,bold=True))],
        [Spacer(1,8*mm)],
        [Paragraph(h("לפרטים נוספים ולתיאום סיור — צרו קשר עכשיו!"),
            S("cta",12,GOLD,TA_CENTER,bold=True))],
        [Spacer(1,8*mm)],
        [HRFlowable(width="60%",thickness=1,color=WARM)],
        [Spacer(1,5*mm)],
        [Paragraph(h(f"מחיר: {price_display}"), S("pf",22,GOLD,TA_CENTER,bold=True))],
    ]
    ct = Table(contact_rows, colWidths=[CW])
    ct.setStyle(TableStyle([
        ("ALIGN",(0,0),(-1,-1),"CENTER"),("VALIGN",(0,0),(-1,-1),"MIDDLE"),
        ("BACKGROUND",(0,0),(-1,-1),CHAR),
        ("BOX",(0,0),(-1,-1),1,WARM),("ROUNDEDCORNERS",[6]),
        ("TOPPADDING",(0,0),(0,0),14),("BOTTOMPADDING",(0,-1),(-1,-1),14),
        ("LEFTPADDING",(0,0),(-1,-1),16),("RIGHTPADDING",(0,0),(-1,-1),16),
    ]))
    story.append(ct)
    story.append(Spacer(1,5*mm))
    story.append(Paragraph(h("המידע כפוף לאימות ובדיקה."), S("disc",8,MID,TA_CENTER)))
    out_path = session_dir / "presentation.pdf"
    doc = SimpleDocTemplate(str(out_path), pagesize=A4,
        leftMargin=M, rightMargin=M, topMargin=14*mm, bottomMargin=12*mm)
    doc.build(story, onFirstPage=page_cb, onLaterPages=page_cb)
    return out_path
# VERSION: v13-buyers
# ══════════════════════════════════════════════════════════════════════════════
# SESSION PROCESSOR
# ══════════════════════════════════════════════════════════════════════════════
def process_session(phone: str):
    session = sessions.pop(phone, None)
    if not session:
        return
    send_text(phone, "⏳ מכין את המצגת... כולל חיפוש עסקאות ומידע על השכונה.\nאנא המתן כ-90 שניות 🏠")
    session_dir = WORK_DIR / str(uuid.uuid4())
    session_dir.mkdir(exist_ok=True)
    try:
        log.info(f"Parsing text for {phone}")
        data = parse_listing_text(session["text"])
        if not data:
            send_text(phone, "❌ לא הצלחתי לפרסר את פרטי הנכס. נסה שוב.")
            return
        processed_images = []
        for _lp in [Path("/app/logo.png"), Path("logo.png"), Path(__file__).parent / "logo.png"]:
            if _lp.exists():
                logo_path = _lp
                break
        else:
            logo_path = None
        log.info(f"Logo path: {logo_path}")
        for i, img_info in enumerate(session["images"][:4]):
            img_path = session_dir / f"img_{i}.jpg"
            if img_info.get("url"):
                ok = download_media(img_info["url"], img_path)
                if not ok:
                    continue
            elif img_info.get("data"):
                img_path.write_bytes(base64.b64decode(img_info["data"]))
            if has_remax_logo(img_path):
                processed_images.append(img_path)
                log.info(f"Image {i}: RE/MAX logo found — keeping as-is")
            else:
                if logo_path and logo_path.exists():
                    out_img = session_dir / f"img_{i}_logo.jpg"
                    add_remax_logo_to_image(img_path, out_img, logo_path)
                    processed_images.append(out_img)
                    log.info(f"Image {i}: added RE/MAX logo")
                else:
                    processed_images.append(img_path)
                    log.info(f"Image {i}: no logo file available")
        from concurrent.futures import ThreadPoolExecutor
        area_result = [None]
        trans_result = [None]
        def fetch_area():
            try:
                area_result[0] = get_area_info(data.get("city",""), data.get("neighborhood",""))
                log.info(f"Area info fetched: {len(area_result[0]) if isinstance(area_result[0], list) else 0} items")
            except Exception as e:
                log.error(f"Area fetch error: {e}")
        def fetch_trans():
            try:
                trans_result[0] = get_transactions(
                    data.get("city",""), data.get("neighborhood",""),
                    str(data.get("rooms","")), data.get("address",""))
                log.info(f"Transactions fetched: {len(trans_result[0]) if isinstance(trans_result[0], list) else 0} items")
            except Exception as e:
                log.error(f"Trans fetch error: {e}")
        def fetch_pic():
            try:
                pic_path = session_dir / "profile_pic.jpg"
                ok = download_profile_pic(phone, pic_path)
                if ok:
                    data["_profile_pic"] = str(pic_path)
                    log.info("Profile pic fetched OK")
                else:
                    log.info("Profile pic not available")
            except Exception as e:
                log.error(f"Profile pic fetch error: {e}")
        with ThreadPoolExecutor(max_workers=1) as executor:
            f3 = executor.submit(fetch_pic)
        fetch_area()
        time.sleep(5)
        fetch_trans()
        try: f3.result(timeout=15)
        except: pass
        data["_area_info"]    = area_result[0] if isinstance(area_result[0], list) else []
        data["_transactions"] = trans_result[0] if isinstance(trans_result[0], list) else []
        log.info(f"Generating PDF for {phone}")
        pdf_path = generate_pdf(data, processed_images, session_dir)
        addr  = data.get("address", "נכס")
        price = data.get("price_display", "")
        fname = f"מצגת_{addr.replace(' ','_')[:30]}.pdf"
        caption = f"✅ מצגת מוכנה!\n📍 {addr}\n💰 {price}"
        ok = send_document(phone, str(pdf_path), fname, caption)
        if ok:
            log.info(f"PDF sent successfully to {phone}")
        else:
            send_text(phone, "⚠️ ה-PDF נוצר אך נכשל בשליחה. נסה שוב.")
    except Exception as e:
        log.error(f"Process error for {phone}: {e}", exc_info=True)
        send_text(phone, f"❌ שגיאה בעיבוד: {str(e)[:100]}")
    finally:
        import shutil
        try: shutil.rmtree(session_dir)
        except: pass
def schedule_processing(phone: str):
    if phone in sessions and sessions[phone].get("timer"):
        sessions[phone]["timer"].cancel()
    timer = threading.Timer(SESSION_TIMEOUT, process_session, args=[phone])
    timer.daemon = True
    timer.start()
    if phone in sessions:
        sessions[phone]["timer"] = timer
# ══════════════════════════════════════════════════════════════════════════════
# SEARCH BOT — מציאת נכסים תואמים (קונה מחפש דירה)
# ══════════════════════════════════════════════════════════════════════════════
_CITY_NB_MAP_HE = """נרמול ערים — הערים האפשריות:
- "מוצקין" / "קרית מוצקין" / "קריית מוצקין" → city = "קרית מוצקין"
- "ביאליק" / "קרית ביאליק" → city = "קרית ביאליק"
- "אתא" / "קרית אתא" → city = "קרית אתא"
- "ים" / "קרית ים" → city = "קרית ים"
- "חיים" / "קרית חיים" → city = "חיפה" (קרית חיים היא שכונה בחיפה)
- "חיפה" → city = "חיפה"
מיפוי מלא של שכונות לערים (חשוב מאוד!):

🏙️ **קרית ביאליק**:
- "אפק" / "נאות אפק" / "אפקה" / "הברושים" → neighborhood="אפק"
- "צור שלום" → neighborhood="צור שלום"
- "גבעת הרקפות בביאליק" → neighborhood="גבעת הרקפות"
- "הפרפר" → neighborhood="הפרפר"
- "מרכז העיר בביאליק" / "סביניה" → neighborhood="מרכז" / "סביניה"
- "הוותיקה בביאליק" → neighborhood="ותיק"
- "ביאליק דרום" → neighborhood="ביאליק דרום"

🏙️ **קרית מוצקין**:
- "מוצקין הותיקה" / "ותיקה" (ברירת מחדל) → neighborhood="ותיק"
- "אביבים" → neighborhood="אביבים"
- "נווה גנים" → neighborhood="נווה גנים"
- "משכנות האומנים" / "משכנות אומנים" / "משכנות" → neighborhood="משכנות"
- "לב מוצקין" / "בנה ביתך" → neighborhood="לב מוצקין"

🏙️ **קרית ים**:
- "קרית ים א'" / "קרית ים ב'" / "קרית ים ג'" / "קרית ים ד'" → neighborhood="קרית ים X"
- "פסגות ים" → neighborhood="פסגות ים"
- "סביונים" / "סביוני ים" → neighborhood="סביונ"
- "גלי ים" → neighborhood="גלי ים"
- "אלמוגים" → neighborhood="אלמוגים"
- "בנה ביתך" (בקרית ים — לא להתבלבל עם לב מוצקין שבקרית מוצקין) → neighborhood="בנה ביתך"
- "יוספטל" → neighborhood="יוספטל"
- "אג״ש" → neighborhood="אג״ש"
- "נווה חוף" → neighborhood="נווה חוף"
- "לכיש" → neighborhood="לכיש"

🏙️ **קרית אתא**:
- "גבעת רם" → neighborhood="גבעת רם"
- "גבעת הרקפות באתא" / "גבעת תל חי" → neighborhood="גבעת הרקפות"
- "גבעת טל" → neighborhood="גבעת טל"
- "אלונים" / "גבעת אלונים" → neighborhood="אלונים"
- "מרכז העיר באתא" → neighborhood="מרכז"
- "קרית בנימין" → neighborhood="קרית בנימין"
- "גבעה א'" / "שביט" → neighborhood="גבעה א" / "שביט"
- "בית וגן" → neighborhood="בית וגן"
- "בן גוריון" → neighborhood="בן גוריון"
- "נווה חן" → neighborhood="נווה חן"
- "נווה אברהם" → neighborhood="נווה אברהם"
- "אברמסקי" → neighborhood="אברמסקי"
- "פרוסטיג" → neighborhood="פרוסטיג"
- "דשנים" → neighborhood="דשנים"
- "גבעת הכלניות" → neighborhood="גבעת הכלניות"

🏙️ **חיפה**:
- "קרית חיים מערבית" / "מערבית" → neighborhood="מערבית"
- "קרית חיים מזרחית" / "מזרחית" → neighborhood="מזרחית"
- "קרית חיים" (בלי כיוון) → neighborhood="קרית חיים"

⚠️ כללים חשובים:
1. אם הסוכן ציין שכונה — תמצא בה את העיר הנכונה מהרשימה. אל תניח אוטומטית "קרית מוצקין".
2. שכונות עם אותו שם בערים שונות (גבעת הרקפות / מרכז העיר / ותיקה) — חכה לציון מפורש של העיר. אם לא צוינה עיר, שאל: השתמש בברירת המחדל הנפוצה (לרוב מוצקין).
3. אם השכונה לא מופיעה ברשימה ולא צוינה עיר — השאר city=null ואל תנחש."""

# מיפוי שכונות חד-משמעיות → עיר (לאכיפה בצד השרת, כדי שלא ייכנסו נכסים מעיר אחרת עם אותו שם רחוב)
_NB_TO_CITY = {
    "נווה גנים": "קרית מוצקין", "אביבים": "קרית מוצקין", "משכנות": "קרית מוצקין", "לב מוצקין": "קרית מוצקין",
    "אפק": "קרית ביאליק", "צור שלום": "קרית ביאליק", "הפרפר": "קרית ביאליק", "ביאליק דרום": "קרית ביאליק",
    "פסגות ים": "קרית ים", "סביונ": "קרית ים", "גלי ים": "קרית ים", "אלמוגים": "קרית ים",
    "יוספטל": "קרית ים", "נווה חוף": "קרית ים", "לכיש": "קרית ים",
    "גבעת רם": "קרית אתא", "גבעת טל": "קרית אתא", "אלונים": "קרית אתא", "קרית בנימין": "קרית אתא",
    "בית וגן": "קרית אתא", "בן גוריון": "קרית אתא", "נווה חן": "קרית אתא", "נווה אברהם": "קרית אתא",
    "אברמסקי": "קרית אתא", "פרוסטיג": "קרית אתא", "דשנים": "קרית אתא", "גבעת הכלניות": "קרית אתא",
}
# שכונות עמומות (אותו שם בכמה ערים) — לא אוכפים: גבעת הרקפות, מרכז, ותיק, בנה ביתך, שביט, גבעה א'

# ── [BUYER-AI-AREA 01/10] "אותו מוח" של חיפוש הנכסים לחיפוש קונה (אייל): כינויי שכונות/ערים מתוך
# _CITY_NB_MAP_HE (אפקה/נאות אפק/הברושים = אפק), ורחוב → שכונה לפי נכסי המשרד ונכס נולד ──────────────
_NB_GENERIC = {"מרכז", "מרכז העיר", "ותיק", "ותיקה"}

def _nb_alias_index(text):
    """מפת השכונות (טקסט הפרומפט) → {"city": {עיר: [כינויים]}, "nb": {שכונה: {"city", "aliases"}},
    "ambiguous": {כינויים שמופיעים ביותר מעיר אחת / כלליים}}."""
    norm = lambda t: re.sub(r"\s+", " ", str(t or "").replace("קריית", "קרית")).strip()
    cities, nbs, seen_city = {}, {}, {}
    cur = None
    for ln in str(text or "").splitlines():
        h = re.search(r"\*\*(.+?)\*\*", ln)
        if "🏙" in ln and h:
            cur = norm(h.group(1)); continue
        if "→" not in ln:
            continue
        left, right = ln.split("→", 1)
        left = re.sub(r"\(.*?\)", "", left)
        als = [norm(a) for a in re.findall(r'"([^"]+)"', left)]
        mc = re.search(r'city\s*=\s*"([^"]+)"', right)
        if mc and "neighborhood" not in right:
            c = norm(mc.group(1))
            cities.setdefault(c, set()).update(als + [c])
            continue
        canons = [norm(x) for x in re.findall(r'"([^"]+)"', right.split("neighborhood", 1)[-1])] if "neighborhood" in right else []
        if not cur or not canons:
            continue
        for cn in canons:
            e = nbs.setdefault(cn, {"city": cur, "aliases": set(), "cities": set()})
            e["cities"].add(cur)
            e["aliases"].update(als + [cn])
            for a in als + [cn]:
                seen_city.setdefault(a, set()).add(cur)
    amb = {a for a, cs in seen_city.items() if len(cs) > 1} | set(_NB_GENERIC)
    for cn, e in nbs.items():
        if len(e["cities"]) > 1:
            amb.add(cn)
    for c in cities:
        cities[c] = sorted(a for a in cities[c] if len(a) >= 3)
    return {"city": cities,
            "nb": {cn: {"city": e["city"], "aliases": sorted(a for a in e["aliases"] if len(a) >= 3)} for cn, e in nbs.items()},
            "ambiguous": amb}

def _street_key(s):
    """שם רחוב בלי מספר בית ('נעמי שמר 12' → 'נעמי שמר')."""
    t = re.sub(r"\s+", " ", str(s or "").replace("קריית", "קרית")).strip()
    return re.sub(r"\s*\d.*$", "", t).strip()

def _street_nb_pick(rows, street, city):
    """רחוב → השכונה הנפוצה בנתונים (rows = [(רחוב, שכונה, עיר)]); פחות מ-2 עדויות → ''."""
    sk = _street_key(street); ck = re.sub(r"\s+", " ", str(city or "").replace("קריית", "קרית")).strip()
    if len(sk) < 3:
        return ""
    from collections import Counter as _C
    cnt = _C()
    for st, nb, c in rows or []:
        c2 = re.sub(r"\s+", " ", str(c or "").replace("קריית", "קרית")).strip()
        if _street_key(st) == sk and nb and (not ck or not c2 or c2 == ck):
            cnt[str(nb).strip()] += 1
    if not cnt:
        return ""
    top, k = cnt.most_common(1)[0]
    return top if k >= 2 else ""

def _street_nb_rows():
    """(רחוב, שכונה, עיר) מנכסי המשרד ומנכס נולד — מטמון שעה."""
    c = _cache_get("street_nb_rows", 3600)
    if c is not None:
        return c
    rows = []
    try:
        for r in fetch_sheet_rows() or []:
            if (r.get("שכונה") or "").strip():
                rows.append((r.get("כתובת", ""), r.get("שכונה", ""), r.get("עיר / ישוב", "")))
    except Exception:
        pass
    try:
        for r in fetch_newborn() or []:
            if (r.get("שכונה") or "").strip():
                rows.append((r.get("רחוב1", "") or r.get("רחוב", ""), r.get("שכונה", ""), r.get("עיר", "")))
    except Exception:
        pass
    if rows:
        _cache_put("street_nb_rows", rows)
    return rows

def _buyer_parse_to_query(raw):
    """פלט המפרק (מאפייני הנכס למכירה) → המבנה שהניקוד (bai_score) מצפה לו."""
    if not isinstance(raw, dict) or not raw:
        return {}
    def _num(v):
        try:
            return float(str(v).replace(",", "")) if v not in (None, "") else None
        except Exception:
            return None
    rooms = _num(raw.get("rooms"))
    rooms = int(rooms) if rooms is not None and rooms == int(rooms) else rooms
    price = _num(raw.get("price"))
    q = {"city": raw.get("city") or None, "cities": raw.get("cities") or None,
         "neighborhood": raw.get("neighborhood") or None, "neighborhoods": raw.get("neighborhoods") or None,
         "street": _street_key(raw.get("street") or "") or None,
         "rooms_min": rooms, "rooms_max": rooms,
         "budget_max": int(price) if price else None,
         "property_type": raw.get("property_type") or None,
         "must_have": [str(f) for f in (raw.get("features") or []) if str(f or "").strip()],
         "deal_type": raw.get("deal_type") or "מכירה",
         "summary_he": raw.get("summary_he") or ""}
    return q

def _buyer_query_enrich(q, rows, idx):
    """רחוב בלי שכונה → השכונה הנפוצה ברחוב בנתונים (נכסי המשרד/נכס נולד), מנורמלת לשם הקנוני במפה;
    עיר חסרה → העיר של השכונה. שכונה מפורשת גוברת."""
    if not q or q.get("neighborhood") or q.get("neighborhoods") or not q.get("street"):
        return q
    raw_nb = _street_nb_pick(rows, q.get("street"), q.get("city") or "")
    if not raw_nb:
        return q
    norm = lambda t: re.sub(r"\s+", " ", str(t or "").replace("קריית", "קרית")).strip()
    rn = norm(raw_nb)
    canon = ""
    for cn, e in ((idx or {}).get("nb") or {}).items():
        if rn == cn or rn in e.get("aliases", []) or any(len(a) >= 3 and a in rn for a in e.get("aliases", [])):
            canon = cn
            break
    q["neighborhood"] = canon or rn
    if not q.get("city") and canon:
        q["city"] = ((idx or {}).get("nb") or {}).get(canon, {}).get("city")
    return q

def parse_property_for_buyers(text):
    """[BUYER-AI-AREA 01/10] מפרק ייעודי לחיפוש קונה (אייל: "אנחנו מחפשים קונים, לא מוכרים"): הטקסט הוא
    *נכס למכירה* — המחיר הוא מחיר הנכס, החדרים/התכונות הם מה שיש בנכס, וקוטג' נשאר קוטג'.
    אותו מוח של ערים/שכונות (_CITY_NB_MAP_HE) כמו חיפוש הנכסים."""
    prompt = f"""אתה עוזר לסוכן נדל"ן. לסוכן יש נכס למכירה (או תיאור של נכס) והוא מחפש לו **קונים** מתאימים במאגר הקונים.
חלץ את מאפייני **הנכס** ל-JSON בלבד (ללא markdown, ללא backticks).
לפעמים הסוכן מנסח את זה כדרישה ("מחפש פנטהאוז עד 5 מיליון", "קונה ל-4 חדרים באפק") — זה אותו דבר: חלץ את סוג הנכס, האזור, החדרים והמחיר בדיוק באותו אופן.
{_CITY_NB_MAP_HE}
שדות JSON:
- city: עיר הנכס (מהרשימה למעלה) או null
- neighborhood: שכונה קנונית מהמיפוי (לפי השכונה שצוינה) או null — רחוב לבד לא מספיק, אל תנחש
- street: שם הרחוב בלי מספר בית, או null
- house_number: מספר הבית, או null
- rooms: מספר החדרים בנכס (מספר עשרוני) או null
- price: מחיר הנכס בש"ח (מספר) — "2.1 מיליון" → 2100000, "1,950,000" → 1950000. מספר בודד הוא מחיר הנכס, לא תקציב
- size: מ"ר או null
- floor: קומה או null
- property_type: סוג הנכס בדיוק: "דירה" / "דירת גן" / "פנטהאוז" / "דופלקס" / "קוטג'" / "וילה" / "דו משפחתי" / "מגרש" / "חנות" / "משרד" — קוטג' נשאר "קוטג'"; ברירת מחדל "דירה"
- features: מה שיש בנכס (מערך): "מעלית" / "חניה" / "ממ\\"ד" / "מרפסת" / "גינה" / "מחסן"
- deal_type: "מכירה" / "השכרה" — ברירת מחדל "מכירה"
- summary_he: תיאור קצר של מה שמחפשים לו קונה, בלי הסברים — למשל "פנטהאוז עד 5 מיליון" / "דירת 4 חדרים באפק, 2.1 מיליון"
דוגמאות:
- "נעמי שמר 12 קרית ביאליק 4 חדרים 2.1 מיליון עם מעלית" → city="קרית ביאליק", street="נעמי שמר", house_number="12", rooms=4, price=2100000, property_type="דירה", features=["מעלית"]
- "קוטג' בקרית ים 3 מיליון" → city="קרית ים", property_type="קוטג'", price=3000000
- "4 חדרים באפקה 1.9" → city="קרית ביאליק", neighborhood="אפק", rooms=4, price=1900000
- "מחפש פנטהאוז עד 5 מיליון" → property_type="פנטהאוז", price=5000000, summary_he="פנטהאוז עד 5 מיליון"
טקסט:
{text}"""
    r = _claude_post({"model": CLAUDE_MODEL, "max_tokens": 600, "messages": [{"role": "user", "content": prompt}]}, timeout=20)
    if r.status_code != 200:
        log.error(f"buyer-ai parse error: {r.text[:200]}")
        return {}
    out = re.sub(r"```(?:json)?\s*", "", _claude_text(r.json())).strip("` \n")
    m = re.search(r"\{.*\}", out, re.DOTALL)
    try:
        return json.loads(m.group() if m else out)
    except Exception as e:
        log.error(f"buyer-ai JSON parse error: {e}")
        return {}

def _parse_buyer_ai_query(q):
    """פירוק לחיפוש קונה — מטמון 10 דק' + single-flight; → מבנה bai_score + העשרת רחוב→שכונה. עותק."""
    import copy as _copy
    key = "bq:" + q
    c = _cache_get(key, _PARSE_Q_TTL)
    if c is None:
        _lk = _sf_lock(key)
        _got = _lk.acquire(timeout=_SF_WAIT)
        try:
            c = _cache_get(key, _PARSE_Q_TTL)
            if c is None:
                c = _buyer_parse_to_query(parse_property_for_buyers(q))
                if c:
                    c = _enforce_nb_city(c)
                    c = _buyer_query_enrich(c, _street_nb_rows(), _nb_alias_idx())
                    _cache_put(key, c)
        finally:
            if _got:
                _lk.release()
    return _copy.deepcopy(c or {})

_NB_ALIAS_IDX = None
def _nb_alias_idx():
    global _NB_ALIAS_IDX
    if _NB_ALIAS_IDX is None:
        _NB_ALIAS_IDX = _nb_alias_index(_CITY_NB_MAP_HE)
    return _NB_ALIAS_IDX

def _enforce_nb_city(parsed):
    """אם צוינה שכונה אחת חד-משמעית — אוכפים את העיר שלה (מונע דליפת נכסים מעיר אחרת)."""
    try:
        if isinstance(parsed, dict) and not parsed.get("neighborhoods"):
            pn = (parsed.get("neighborhood") or "").strip()
            if pn:
                for nb, ct in _NB_TO_CITY.items():
                    if pn == nb or nb in pn:   # שם השכונה המלא מופיע בערך שחזר מהפענוח
                        parsed["city"] = ct
                        parsed["cities"] = None
                        break
    except Exception:
        pass
    return parsed

def _enforce_ptype(parsed, text):
    """אכיפת סוג נכס מתוך טקסט החיפוש — אם הפענוח פספס (קבוצת גן / פנטהאוז)."""
    try:
        t = str(text or "")
        if re.search(r"דיר\S*\s*גן|גינה|קומת\s*קרקע|קומה\s*0|קרקע|קוטג", t):
            parsed["property_type"] = "דירת גן"   # קבוצת גן: גן/קרקע/קומה 0/קוטג'
        elif re.search(r"פנטהאו", t):
            parsed["property_type"] = "פנטהאוז"
    except Exception:
        pass
    return parsed

# [SEARCH-AUDIT 22/10] בדיקת 46 חיפושים אמיתיים: כללים שלא סומכים על ה-AI (רק בחיפוש נכסים, לא בשת"פ)
_GARDEN_WORDS_RE = r"דיר\S*\s*גן|גינ[הת]|חצר|קומת\s*קרקע|קומה\s*0|קרקע|קוטג"
_HAIM_RE = r"(?:^|[\s,])(?:[בוה]|או\s+)?(?:קרי?י?ת\s+)?חיים(?=$|[\s,.])"

def _search_post_rules(parsed, text):
    """(1) 'דו משפחתי' / 'בית פרטי' — הסוג שנכתב (ה-AI ממפה את שניהם לקוטג'); (2) דירת גן שהלקוח לא ביקש
    ('דן קרית ביאליק' הובן כ'דירת גן') → דירה; (3) 'חיים' כשלא נכתב 'חיפה' = קרית חיים בלבד, לא כל חיפה
    ('ביאליק או מוצקין או חיים' החזיר נכס במרכז הכרמל)."""
    if not isinstance(parsed, dict):
        return parsed
    t = str(text or "")
    try:
        pt = (parsed.get("property_type") or "").strip()
        if pt == "דירת גן" and not re.search(_GARDEN_WORDS_RE, t):
            parsed["property_type"] = "דירה"
            parsed["must_have"] = [f for f in (parsed.get("must_have") or []) if str(f).strip() != "גינה"]
        elif pt != "דירת גן" and re.search(r"דו[\s-]*משפח", t):
            parsed["property_type"] = "דו משפחתי"
        elif pt != "דירת גן" and re.search(r"בית\s+פרטי", t):
            parsed["property_type"] = "קוטג'"
        if "חיפה" not in t and re.search(_HAIM_RE, t):
            cs = parsed.get("cities")
            if isinstance(cs, list) and "חיפה" in cs:
                parsed["cities"] = ["קרית חיים" if c == "חיפה" else c for c in cs]
            elif (parsed.get("city") or "").strip() == "חיפה" and not parsed.get("neighborhood") and not parsed.get("neighborhoods"):
                parsed["neighborhood"] = "קרית חיים"
        # [SEARCH-2 28/10] (2ד) 'רק במשכנות' — אזור קשיח: שכונה אחרת לא נכנסת גם כשהמחיר צמוד לתקציב
        if re.search(r"(?:^|\s)רק\s+(?:ב|ל|באזור|בשכונ)", t) and (parsed.get("neighborhood") or parsed.get("neighborhoods")
                                                              or parsed.get("city") or parsed.get("cities")):
            parsed["_strict_area"] = True
    except Exception:
        pass
    try:
        _street_prefix_fix(parsed, t)
    except Exception:
        pass
    return parsed

def parse_search_query(text: str) -> dict:
    prompt = f"""אתה עוזר לסוכן נדל"ן ברימקס שמחפש נכסים במאגר המשרד עבור לקוח.
הסוכן שלח לך הודעה עם דרישות הלקוח. חלץ פרמטרים ל-JSON בלבד (ללא markdown, ללא backticks).
{_CITY_NB_MAP_HE}
חוקי זיהוי must_have — חשוב מאוד!
- "דירת גן" / "עם גינה" / "עם חצר" → must_have כולל "גינה", property_type = "דירת גן"
- "עם חנייה" / "חנייה פרטית" → must_have כולל "חנייה"
- "עם מעלית" → must_have כולל "מעלית"
- "עם ממ"ד" → must_have כולל "ממ\"ד"
- "עם מרפסת" → must_have כולל "מרפסת"
- "ללא מעלית" / "בלי מעלית" / "אין צורך במעלית" → must_not כולל "מעלית" (לא must_have!). כך גם ללא ממ"ד/מרפסת/חנייה
- "קרקע" / "קומת קרקע" / "קומה 0" → must_have כולל "גינה", property_type = "דירת גן"
חוקי property_type — חשוב מאוד!
- קבוצת "גן" (כולן נחשבות חיפוש דירת גן): "דירת גן" / "קרקע" / "קומת קרקע" / "קומה 0" / "קוטג'" / "מיני קוטג'" → property_type = "דירת גן" (לא "דירה"! לא פנטהאוז!) וגם must_have כולל "גינה"
- "פנטהאוז" / "גג" / "קומה עליונה" → property_type = "פנטהאוז"
- "דו משפחתי" / "בית פרטי" → property_type = "קוטג'"
- "וילה" → property_type = "וילה"
- "דופלקס" → property_type = "דופלקס"
- דירה רגילה ללא ציון מיוחד → property_type = "דירה"
שדות JSON:
- city: עיר ראשית (אחת מהערים למעלה או null) — אם ציינו עיר אחת
- cities: רשימת ערים (אם ציינו יותר מעיר אחת, למשל ["קרית מוצקין","קרית ביאליק"]) — אחרת null
- neighborhood: שכונה (substring לחיפוש, או null) — אם ציינו שכונה אחת
- neighborhoods: רשימת שכונות (אם ציינו יותר משכונה אחת, למשל ["סביונ","פסגות ים"]) — אחרת null
- street: שם רחוב (אם הסוכן ציין, או null)
- rooms_min: מספר חדרים מינימלי (מספר עשרוני, או null)
- rooms_max: מספר חדרים מקסימלי (מספר עשרוני, או null) - "4 חדרים" → min=max=4
- budget_min: מחיר מינימלי בש"ח (מספר, או null) - "בין 3 ל-3.5 מיליון" → budget_min=3000000
- budget_max: מחיר מקסימלי בש"ח (מספר, או null) - "עד 2 מיליון" → 2000000, "בין 3 ל-3.5 מיליון" → budget_max=3500000
- size_min: מ"ר מינימלי (מספר, או null)
- size_max: מ"ר מקסימלי (מספר, או null)
- floor_max: קומה מקסימלית (מספר, או null) - "עד קומה 2" → floor_max=2, "קומה נמוכה" → floor_max=3
- property_type: סוג נכס מנורמל ("דירה" / "פנטהאוז" / "דופלקס" / "קוטג'" / "וילה" / "דו משפחתי" / null)
- deal_type: "מכירה" / "השכרה" - ברירת מחדל "מכירה" אם לא צוין
- must_have: רשימת תכונות חובה לפי החוקים למעלה (מערך, יכול להיות ריק)
- must_not: תכונות שהלקוח לא רוצה ("ללא מעלית" → ["מעלית"]) (מערך, יכול להיות ריק)
- summary_he: סיכום קצר בעברית של הבקשה (משפט אחד)
דוגמאות:
- "מחפש דירת גן 4 חדרים בביאליק עד 3 מיליון" →
  city="קרית ביאליק", rooms_min=4, rooms_max=4, budget_max=3000000,
  property_type="דירת גן", must_have=["גינה"]
- "מחפש פנטהאוז 5 חדרים בחיפה" →
  city="חיפה", rooms_min=5, rooms_max=5, property_type="פנטהאוז", must_have=[]
- "מחפש דירה בביאליק עם מעלית עד קומה 2" →
  city="קרית ביאליק", property_type="דירה", floor_max=2, must_have=["מעלית"]
- "מחפש דירה 4 חדרים בקרית מוצקין עד 2 מיליון" →
  city="קרית מוצקין", rooms_min=4, rooms_max=4, budget_max=2000000,
  property_type="דירה", must_have=[]
- "אני מחפש דירת גן בסביוני ים" → (שכונה בלי ציון עיר מפורש — הסק את העיר מהשכונה)
  city="קרית ים", neighborhood="סביונ", property_type="דירת גן", must_have=["גינה"]
- "4 חדרים בפסגות ים או בסביונים" → (כמה שכונות)
  city="קרית ים", neighborhoods=["פסגות ים","סביונ"], rooms_min=4, rooms_max=4
- "דירה בקרית מוצקין או קרית ביאליק" → (כמה ערים)
  cities=["קרית מוצקין","קרית ביאליק"], property_type="דירה"
טקסט:
{text}"""
    r = _claude_post({
            "model": CLAUDE_MODEL,
            "max_tokens": 800,
            "messages": [{"role": "user", "content": prompt}]
        }, timeout=20)
    if r.status_code != 200:
        log.error(f"Search parse error: {r.text}")
        return {}
    text_out = _claude_text(r.json())
    text_out = re.sub(r"```(?:json)?\s*", "", text_out).strip("` \n")
    match = re.search(r'\{.*\}', text_out, re.DOTALL)
    if match:
        text_out = match.group()
    try:
        out = _search_post_rules(_apply_text_rules(_enforce_ptype(_enforce_nb_city(json.loads(text_out)), text), text), text)   # [SEARCH-NEG 20/10]
        if isinstance(out, dict):
            out["_qtext"] = text   # [SEARCH-AUDIT 22/10] לזיהוי שם רחוב שה-AI פספס (_street_hint)
        return out
    except Exception as e:
        log.error(f"Search JSON parse error: {e}")
        return {}
# ── [TEAM 19/10] מקור אחד לאנשי הקשר: הגיליון (ברירת מחדל) או team_contacts ב-Supabase (CONTACTS_SOURCE=supabase).
# מחזיר שורות במבנה הגיליון בדיוק — [A=שם, B=טלפון, C=וירטואלי, D=רישיון, E=מייל] — כך שארבעת הקוראים
# ממשיכים לפרש אותן בדיוק כמו קודם. Supabase נופל → הגיליון. קריאה אחת משרתת את כולם (מטמון 60ש').
_contacts_rows_cache = {"data": None, "ts": 0, "src": ""}
_contacts_rows_lock = threading.Lock()
def _contacts_source():
    return "supabase" if (os.environ.get("CONTACTS_SOURCE") or "").strip().lower() == "supabase" else "sheets"
def _contacts_rows_sheet():
    if not GOOGLE_SHEETS_API_KEY:
        return []
    from urllib.parse import quote
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{PROPERTIES_SHEET_ID}/values/{quote(CONTACTS_SHEET_NAME)}!A1:E200?key={GOOGLE_SHEETS_API_KEY}"
    try:
        r = requests.get(url, timeout=10)
        if r.status_code != 200:
            log.error(f"Contacts API error {r.status_code}: {r.text[:300]}")
            return None
        return r.json().get("values", []) or []
    except Exception as e:
        log.error(f"contacts sheet fetch error: {e}")
        return None
def _contacts_rows():
    src = _contacts_source()
    c = _contacts_rows_cache
    if c["data"] is not None and c["src"] == src and (time.time() - c["ts"]) < 60:
        return c["data"]
    with _contacts_rows_lock:
        if c["data"] is not None and c["src"] == src and (time.time() - c["ts"]) < 60:
            return c["data"]
        rows = None
        if src == "supabase" and _sbdb is not None and _sbdb.enabled():
            try:
                rows = [[str(t.get("name") or ""), str(t.get("phone") or ""), str(t.get("vphone") or ""),
                         str(t.get("license") or ""), str(t.get("email") or "")]
                        for t in (_sbdb.team_fetch(active_only=True) or [])]
            except Exception as e:
                log.error(f"team_contacts read failed — falling back to the sheet: {e}")
                rows = None
            if rows is not None and not rows:   # טבלה ריקה (לפני ייבוא) — לא נועלים את כולם בחוץ
                log.error("team_contacts empty — falling back to the sheet")
                rows = None
        if rows is None:
            rows = _contacts_rows_sheet()
        if rows is None:              # כשל גם בגיליון — לא שומרים במטמון, מחזירים את האחרון שהצליח
            if c["data"]:
                return c["data"]
            raise RuntimeError("contacts unavailable")   # הקוראים לא שומרים ריק במטמון — הבקשה הבאה מנסה שוב
        c.update({"data": rows, "ts": time.time(), "src": src})
        return rows
def _contacts_cache_clear():
    """אחרי עריכה במסך הצוות / החלפת מקור — כל ארבעת הקוראים נטענים מחדש."""
    with _contacts_rows_lock:     # לא באמצע מילוי (שהיה כותב נתונים מלפני העריכה)
        _contacts_rows_cache.update({"data": None, "ts": 0})
    for _c in (_agents_cache, _agents_full_cache, _agent_emails_cache, _vphone_cache):
        _c.update({"data": None, "ts": 0})

_agents_cache = {"data": None, "ts": 0}
_agents_lock = threading.Lock()
def fetch_agents_phones() -> dict:
    if _agents_cache["data"] is not None and (time.time() - _agents_cache["ts"]) < 300:
        return _agents_cache["data"]
    # singleflight (30/08): בקר אחרי deploy, 5 בקשות מקבילות משכו כל אחת את הגיליון —
    # הראשונה מושכת, השאר ממתינות ומקבלות מהמטמון
    with _agents_lock:
        if _agents_cache["data"] is not None and (time.time() - _agents_cache["ts"]) < 300:
            return _agents_cache["data"]
        return _fetch_agents_phones_locked()
def _fetch_agents_phones_locked() -> dict:
    try:
        data = _contacts_rows()
        agents = {}
        for row in data:
            if len(row) < 2:
                continue
            name = (row[0] or "").strip()
            phone = (row[1] or "").strip()
            if name and phone and name not in ("שם מלא", "משרד", "משרד ביאליק"):
                agents[name] = phone
        _agents_cache["data"] = agents
        _agents_cache["ts"] = time.time()
        log.info(f"Loaded {len(agents)} agent contacts")
        return agents
    except Exception as e:
        log.error(f"Fetch agents error: {e}")
        return {}

_agents_full_cache = {"data": None, "ts": 0}
def fetch_agents_full() -> dict:
    """מפה: שם מנורמל -> {name, phone, license} מגיליון 'אנשי קשר' (A=שם, B=טלפון, D=רישיון תיווך)."""
    if _agents_full_cache["data"] is not None and (time.time() - _agents_full_cache["ts"]) < 300:
        return _agents_full_cache["data"]
    out = {}
    try:
        for row in _contacts_rows():
            name = (row[0] if len(row) > 0 else "").strip()
            phone = (row[1] if len(row) > 1 else "").strip()
            lic = (row[3] if len(row) > 3 else "").strip()
            if "@" in lic: lic = ""   # עמודה D מכילה מייל, לא רישיון — לא להציג כרישיון על מסמכים
            if name and name not in ("שם מלא", "משרד", "משרד ביאליק", "רישיון תיווך"):
                out[_norm_name(name)] = {"name": name, "phone": phone, "license": lic}
        _agents_full_cache["data"] = out
        _agents_full_cache["ts"] = time.time()
        return out
    except Exception as e:
        log.error(f"agents full error: {e}")
        return {}

_agent_emails_cache = {"data": None, "ts": 0}
def web_agent_emails():
    """מיילים של סוכנים מגיליון 'אנשי קשר' (A=שם, B=טלפון, E=מייל). מפתחות: canon(שם) ו-'p:'+last9(טלפון)."""
    if _agent_emails_cache["data"] is not None and (time.time() - _agent_emails_cache["ts"]) < 300:
        return _agent_emails_cache["data"]
    out = {}
    try:
        if True:
            for row in _contacts_rows():
                name = (row[0] if len(row) > 0 else "").strip()
                phone = (row[1] if len(row) > 1 else "").strip()
                # מייל בעמודה D; אם יש עמודה E עם מייל — עדיפה (גמיש לשני המבנים)
                email = (row[3] if len(row) > 3 else "").strip().lower()
                _e5 = (row[4] if len(row) > 4 else "").strip().lower()
                if "@" in _e5: email = _e5
                if not email or "@" not in email:
                    continue
                if name: out[_canon_key(name)] = email
                _l9 = _last9(phone)
                if _l9: out["p:" + _l9] = email
            _agent_emails_cache["data"] = out
            _agent_emails_cache["ts"] = time.time()
    except Exception as e:
        log.error(f"agent emails error: {e}")
    return out
def _agent_email_for(name="", phone=""):
    m = web_agent_emails()
    if phone:
        e = m.get("p:" + _last9(phone))
        if e: return e
    if name:
        return m.get(_canon_key(name), "")
    return ""

def _fmt_vphone(v):
    """נרמול טלפון ישראלי לתצוגה: 0XXXXXXXXX."""
    d = re.sub(r"\D", "", str(v or ""))
    if not d:
        return ""
    if d.startswith("972"):
        d = "0" + d[3:]
    elif not d.startswith("0"):
        d = "0" + d
    return d

_vphone_cache = {"data": None, "ts": 0}
def fetch_agent_virtual_phones() -> dict:
    """מפה: שם סוכן (מנורמל) -> טלפון וירטואלי. גיליון 'אנשי קשר' (עמודה C) + דריסת קונפיג."""
    cached = _vphone_cache["data"] if (_vphone_cache["data"] is not None and (time.time() - _vphone_cache["ts"]) < 300) else None
    if cached is not None:
        out = dict(cached)
    else:
        out = {}
        if True:
            try:
                if True:
                    for row in _contacts_rows():
                        if len(row) < 3: continue
                        name = (row[0] or "").strip()
                        vp = _fmt_vphone((row[2] or "").strip())
                        if name and vp and name not in ("שם מלא", "משרד", "משרד ביאליק", "טלפון וירטואלי"):
                            out[_norm_name(name)] = vp
            except Exception as e:
                log.error(f"vphone fetch error: {e}")
        _vphone_cache["data"] = dict(out)
        _vphone_cache["ts"] = time.time()
    # דריסת קונפיג (קונסולת המפתח) — מספר וירטואלי שהוגדר ידנית
    try:
        for ag in (_load_config().get("agents") or []):
            vp = (ag.get("vphone") or "").strip()
            nm = _norm_name(ag.get("name", ""))
            if vp and nm: out[nm] = _fmt_vphone(vp)
    except Exception:
        pass
    return out

import threading as _threading
_TTL_CACHE = {}
_TTL_LOCK = _threading.Lock()
def _cache_get(key, ttl):
    with _TTL_LOCK:
        e = _TTL_CACHE.get(key)
        if e and (time.time() - e[0]) < ttl:
            return e[1]
    return None
def _cache_put(key, val):
    with _TTL_LOCK:
        _TTL_CACHE[key] = (time.time(), val)
def _cache_clear(key):
    with _TTL_LOCK:
        _TTL_CACHE.pop(key, None)

# [PERF-SWR 30/09] "ישן אבל מיידי" לבניות כבדות (דוח שבועי 5-73ש׳, בריף 7-11ש׳ — נמדד 29-30/09).
# טרי → מוחזר. פג אבל לא ישן מדי → מוחזר מיד + בנייה חדשה ב-thread רקע (לכל היותר אחת לכל מפתח).
# אין עותק בכלל (או ישן מ-max_stale) → בנייה רגילה בתוך הבקשה, כמו קודם.
_SWR_BUSY = set()
_SWR_COLD = {}
_SWR_LOCK = _threading.Lock()
def _swr(key, ttl, build, max_stale=1800):
    with _TTL_LOCK:
        e = _TTL_CACHE.get(key)
    now = time.time()
    if e and (now - e[0]) < ttl:
        return e[1]
    if e and (now - e[0]) < max_stale:
        with _SWR_LOCK:
            start = key not in _SWR_BUSY
            if start:
                _SWR_BUSY.add(key)
        if start:
            def _bg():
                try:
                    v = build()
                    if v is not None:
                        _cache_put(key, v)
                except Exception as _e:
                    log.warning(f"swr rebuild failed ({key}): {_e}")
                finally:
                    with _SWR_LOCK:
                        _SWR_BUSY.discard(key)
            try:
                _threading.Thread(target=_bg, daemon=True, name="swr").start()
            except Exception:
                with _SWR_LOCK:
                    _SWR_BUSY.discard(key)
        return e[1]
    # [10/11] בנייה קרה: פעם אחת לכל מפתח — מי שמגיע באמצע מחכה לתוצאה (אחרי פריסה ה-warmer ובקשות
    # בנו את אותו דבר במקביל על מעבד אחד ולוח הבקרה נתקע 60ש'+)
    with _SWR_LOCK:
        lk = _SWR_COLD.setdefault(key, _threading.RLock())
    with lk:
        with _TTL_LOCK:
            e = _TTL_CACHE.get(key)
        if e and (time.time() - e[0]) < max_stale:
            return e[1]
        v = build()
        if v is not None:
            _cache_put(key, v)
        return v

# [DEALS 13/10] אייל: "למה הוא לא סורק במשרד שלנו גם נכסים להשכרה ונכסים מסחריים?" — מ-v13.45 הסורק
# מביא גם השכרה ומסחרי מסניפי Family. fetch_sheet_rows נשאר מכירה בלבד (כל הצרכנים הקיימים);
# מסך הנכסים מבקש השכרה/מסחרי במפורש (deal=rent/commercial).
OFFICE_DEALS = {"rent": "השכרה", "commercial": "מסחרי"}
def fetch_sheet_rows_deal(deal_he) -> list:
    key = 'sheet_rows:' + deal_he
    c = _cache_get(key, _src_ttl(PROPS_SOURCE, 60, 90))
    if c is not None:
        return c
    rows = []
    if PROPS_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
        try:
            rows = _sbdb.fetch_properties_rows(deals=(deal_he,)) or []
        except Exception as _sbe:
            log.error(f"supabase properties ({deal_he}) read failed: {_sbe}")
            return []
    _cache_put(key, rows)
    return rows
def _office_rows_for(deal_code):
    lbl = OFFICE_DEALS.get(str(deal_code or "").strip())
    return (fetch_sheet_rows_deal(lbl) if lbl else fetch_sheet_rows()), lbl
def fetch_sheet_rows() -> list:
    c = _cache_get('sheet_rows', _src_ttl(PROPS_SOURCE, 60, 90))
    if c is not None:
        return c
    if PROPS_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
        try:
            rows = _sbdb.fetch_properties_rows()
            if rows:
                _cache_put('sheet_rows', rows)
            return rows
        except Exception as _sbe:
            log.error(f"supabase properties read failed — falling back to sheets: {_sbe}")
    rows = _fetch_sheet_rows_raw()
    if rows:
        _cache_put('sheet_rows', rows)
    return rows
def _fetch_sheet_rows_raw() -> list:
    if not GOOGLE_SHEETS_API_KEY:
        log.error("GOOGLE_SHEETS_API_KEY not set!")
        return []
    from urllib.parse import quote
    sheet_encoded = quote(PROPERTIES_SHEET_NAME)
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{PROPERTIES_SHEET_ID}/values/{sheet_encoded}!A1:AR?key={GOOGLE_SHEETS_API_KEY}"
    try:
        r = requests.get(url, timeout=15)
        if r.status_code != 200:
            log.error(f"Sheets API error {r.status_code}: {r.text[:300]}")
            return []
        data = r.json().get("values", [])
        if len(data) < 2:
            return []
        headers_row = data[0]
        rows = []
        for row in data[1:]:
            row_padded = row + [""] * (len(headers_row) - len(row))
            d = dict(zip(headers_row, row_padded))
            # תיאור הנכס מעמודה AE (אינדקס 30) — לתצוגת "עוד" בכרטיס
            if len(row_padded) > 30:
                d["_desc_ae"] = str(row_padded[30] or "").strip()
            rows.append(d)
        # אין סוכנים מוחרגים — אווה אזולאי שוחררה להתנהג כסוכנת רגילה (בקשת אייל 13/07).
        # להחרגה עתידית: להוסיף שמות ל-EXCLUDED_AGENTS.
        EXCLUDED_AGENTS = set()
        if EXCLUDED_AGENTS:
            rows = [r for r in rows
                    if (r.get("סוכן 1","") or "").strip() not in EXCLUDED_AGENTS
                    and (r.get("סוכן 2","") or "").strip() not in EXCLUDED_AGENTS]
        return rows
    except Exception as e:
        log.error(f"Fetch sheet error: {e}")
        return []
_RECENT_SIGNS = []   # (ts, rec) — גשר נראות: חתימה שנשלחה עכשיו מופיעה מיד, עד שהסנכרון למקור נוחת
def _recent_signs_add(rec):
    try:
        _RECENT_SIGNS.append((time.time(), dict(rec)))
    except Exception:
        pass
def _recent_signs_mark_signed(token, link, cid):
    """הלקוח חתם — מסמן את רשומת הנראות-המיידית כ'נחתם' מיד (link + event_id=ת״ז),
    בלי להמתין לסנכרון גיליון→Supabase. gunicorn=worker יחיד → הזיכרון משותף לכל
    הבקשות, כך שהסוכן רואה 'נחתם' תכף ומיד. (תיקון 'ממתין למרות שחתם', 16/07)"""
    try:
        for i, (t, r) in enumerate(list(_RECENT_SIGNS)):
            if str(r.get("event_id", "") or "") == str(token):
                r = dict(r)
                r["commission_pct"] = link
                if cid:
                    r["event_id"] = cid
                _RECENT_SIGNS[i] = (time.time(), r)   # רענון ה-ts כדי שלא יפוג לפני שהאמת נוחתת
    except Exception:
        pass

_RECENT_SIGN_DELS = []   # (ts, eid, received, client_canon) — הסתרה מיידית של חתימות שנמחקו
def _recent_sign_del_add(eid, received, client):
    try:
        _RECENT_SIGN_DELS.append((time.time(), str(eid or ""), str(received or ""), _canon_key(client or "")))
    except Exception:
        pass
def _recent_sign_dels_filter(rows):
    now = time.time()
    keep = [x for x in _RECENT_SIGN_DELS if now - x[0] < 900]
    _RECENT_SIGN_DELS[:] = keep
    if not keep:
        return rows
    def _gone(r):
        r_eid = str(r.get("event_id", "") or "")
        r_rc = str(r.get("received_at", "") or "")
        r_cl = _canon_key(r.get("client_name", "") or "")
        for (_t, eid, rc, cl) in keep:
            if eid and r_eid == eid and (not rc or r_rc == rc):
                return True
            if not eid and cl and r_cl == cl and rc and r_rc == rc:
                return True
        return False
    return [r for r in rows if not _gone(r)]

def _recent_signs_merge(rows):
    """מוסיף חתימות טריות (עד 15 דק') שעוד לא הגיעו מהמקור. דדופ יציב: גם לפי
    event_id+deal_type וגם לפי סוכן+לקוח+deal_type — כי כשהלקוח חותם, event_id של
    השורה משתנה מהטוקן ל-ת״ז, ודדופ לפי טוקן בלבד היה משאיר רשומת 'ממתין' יתומה
    ליד ה'נחתם' (כפילות שאייל ראה 16/07)."""
    now = time.time()
    keep = [(t, r) for (t, r) in _RECENT_SIGNS if now - t < 900]
    _RECENT_SIGNS[:] = keep
    if not keep:
        return rows

    def _tokkey(r):
        return (str(r.get("event_id", "") or ""), str(r.get("deal_type", "") or ""))

    def _stablekey(r):
        return (_canon_key(r.get("agent", "") or ""),
                _canon_key(r.get("client_name", "") or ""),
                str(r.get("deal_type", "") or ""))

    # מפת "נחתם מהגשר" — לשדרוג שורות אמת שעדיין 'ממתין' אך כבר נחתמו בפועל
    # (הגשר סומן ע"י _recent_signs_mark_signed; בלי זה המיזוג היה מעדיף את שורת
    #  האמת הממתינה וזורק את הגשר החתום → 'ממתין למרות שחתם', תיקון 16/07).
    signed_link = {}
    for (t, r) in keep:
        _lk = str(r.get("commission_pct", "") or "")
        if _lk:
            signed_link[_stablekey(r)] = _lk
            signed_link[_tokkey(r)] = _lk

    out = []
    for r in rows:
        if not str(r.get("commission_pct", "") or ""):   # שורת אמת ממתינה
            _lk = signed_link.get(_stablekey(r)) or signed_link.get(_tokkey(r))
            if _lk:
                r = dict(r)
                r["commission_pct"] = _lk                 # שדרוג ל'נחתם'
        out.append(r)

    seen_tok = set(_tokkey(r) for r in rows)
    seen_stable = set(_stablekey(r) for r in rows)
    # דדופ גם בין רשומות הגשר עצמן (stablekey) — שליחה כפולה/פיצול שיצרו שתי
    # רשומות לאותו סוכן+לקוח+deal_type לא יופיעו פעמיים (כפילות בלעדיות, 19/07).
    extra = []
    added_stable = set()
    for (t, r) in keep:
        sk = _stablekey(r)
        if _tokkey(r) in seen_tok or sk in seen_stable or sk in added_stable:
            continue
        added_stable.add(sk)
        extra.append(r)
    return out + extra

def _signdoc_times_cached():
    _sdt = _cache_get("signdoc_times", 60)
    if _sdt is None:
        _sdt = (_sbdb.signdoc_times() if (_sbdb and _sbdb.enabled()) else {})
        _cache_put("signdoc_times", _sdt)
    return _sdt

# [02/12 אייל: 'תזרז את החתימות'] בלוג הבית sigs=15-24ש'. כל קריאה ל-get_signings (11 מקומות — הבית,
# מסך החתימות, דורש טיפול, ה-CRM, הדוחות…) חישבה מחדש את הדדופ על כל ההיסטוריה, וכמה מסכים עשו את זה
# בבת אחת על אותו מעבד. עכשיו התוצאה נשמרת כל עוד שום קלט לא השתנה: אותו עותק מהמקור ומ-sign_docs
# (בדיקת זהות האובייקט), אותן חתימות טריות/מחיקות בגשר ואותן עריכות טפסים. שליחה, חתימה, מחיקה
# ועריכה משנות קלט → חישוב מחדש מיד. ה-warmer בונה את התוצאה ברקע אחרי כל רענון של המקור.
_SIGNINGS_MEMO = {}

def get_signings(frm="01/01/2020", to="31/12/2099"):
    """חתימות לתקופה — מהמקור האוטומטי (Supabase/Apps Script) + גשר הטריות.
    (13/08: הוסר מסלול "טאב הייצוא מהקרם" — התגלה שטאב כזה לא קיים בגיליון;
    הקריאה החזירה [] תמיד וכל ההיסטוריה ממילא במקור האוטומטי. git: c04da63~)"""
    _t0 = time.time()
    raw = web_fetch_raw("חתימות", frm, to)
    _t1 = time.time()
    try:
        sdt = _signdoc_times_cached()
    except Exception as _se2:
        log.warning(f"sign signed-from-docs: {_se2}")
        sdt = {}
    try:
        edits = _load_config().get("v2_sign_edits") or {}
    except Exception as _se:
        log.warning(f"sign edits overlay: {_se}")
        edits = {}
    now = time.time()
    bridge = (tuple((t, str(r.get("commission_pct", "") or ""), str(r.get("event_id", "") or ""))
                    for (t, r) in list(_RECENT_SIGNS) if now - t < 900),
              tuple(x[0] for x in list(_RECENT_SIGN_DELS) if now - x[0] < 900),
              len(edits), max([int((v or {}).get("ts") or 0) for v in edits.values() if isinstance(v, dict)] or [0]))
    key = (frm, to)
    m = _SIGNINGS_MEMO.get(key)
    if m and m[0] is raw and m[1] is sdt and m[2] == bridge:
        return [dict(g) for g in m[3]]
    out = _get_signings_build(raw, sdt, edits, frm, to)
    _SIGNINGS_MEMO[key] = (raw, sdt, bridge, out)
    _dt = time.time() - _t0
    if _dt > 1.5:
        log.info("get_signings build %.1fs (source %.1fs) rows=%d" % (_dt, _t1 - _t0, len(out)))
    return [dict(g) for g in out]

def _get_signings_build(allsig, _sdt, edits, frm, to):
    allsig = _recent_signs_merge(allsig)
    allsig = _recent_sign_dels_filter(allsig)
    try:   # 01/12: עריכות של טפסים ממתינים (שכבה לפי טוקן המסמך — לפני הדדופ, כדי שכל העותקים יתעדכנו יחד)
        allsig = _sign_edits_apply(allsig, edits)
    except Exception as _se:
        log.warning(f"sign edits overlay: {_se}")
    try:   # 02/12: מסמך שנחתם ב-sign_docs → השורה 'נחתם' גם אם עדכון השורה לא הגיע
        allsig = _sign_mark_signed(allsig, _sdt,
                                   (os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/"))
    except Exception as _se2:
        log.warning(f"sign signed-from-docs: {_se2}")
    # דדופ יציב אחד (13/08) במקום שתי השכבות הישנות: המפתח הישן של המיזוג
    # (סוכן+לקוח+יום+תווית, בלי כתובת) בלע נכס שני של אותו לקוח באותו יום,
    # וההשוואה המדויקת פספסה את אותה החתמה משני מקורות בהבדלי פורמט ("2 נכסים").
    # המפתח: סוכן+לקוח+יום+תווית+עוגן-כתובת (עד המספר הראשון — עמיד לעיר שנוספת).
    # זוג מוכר+בלעדיות שורד (תווית שונה); שורה עם קישור חתום גוברת על כפילתה.
    def _sig_day(s):
        e = _excl_epoch(s)
        if not e: return ""
        import datetime as _dt
        try: return _dt.datetime.fromtimestamp(e).strftime("%d/%m/%Y")
        except Exception: return ""
    def _addr_anchor(a):
        k = _sign_addr_key(str(a or "").split("|")[0])
        m = re.match(r"^(\D*?\d+)", k)
        return m.group(1) if m else k
    _best = {}
    _order = []
    for g in allsig:
        ak = _canon_key(g.get("agent", "")); ck = _canon_key(g.get("client_name", ""))
        if not ak and not ck:
            _k = ("_anon_", id(g))   # שורות בלי שם — לא מקבצים ביניהן
        else:
            _k = (ak, ck, _sig_day(g.get("received_at", "")),
                  _deal_label(g.get("deal_type", "")), _addr_anchor(g.get("address", "")))
        _cur = _best.get(_k)
        if _cur is None:
            _best[_k] = g
            _order.append(_k)
        else:
            if str(g.get("commission_pct", "") or "") and not str(_cur.get("commission_pct", "") or ""):
                _cur, g = g, _cur
                _best[_k] = _cur   # השורה החתומה (עם קישור המסמך) גוברת
            # [CRM 19/10] 'למה אין תקציב?' — העותק החתום (מהגיליון) בלי תקציב/נייד; משלימים מהעותק השני
            _miss = {f: g.get(f) for f in ("budget", "phone", "doc_token", "notes")
                     if g.get(f) and not str(_cur.get(f, "") or "").strip()}
            if _miss:
                _best[_k] = dict(_cur, **_miss)
    allsig = [_best[_k] for _k in _order]
    lo = _excl_epoch(frm); hi = _excl_epoch(to) + 86399
    out = []
    for g in allsig:
        e = _excl_epoch(g.get("received_at", ""))
        if e and lo <= e <= hi:
            out.append(g)
    return out
def normalize_city(city: str) -> str:
    if not city:
        return ""
    c = city.strip().replace("קריית", "קרית")
    return re.sub(r"\s+", " ", c)
# שכונות "הקריות" של חיפה שרשומות בגיליון תחת עיר="חיפה" (05/08: "הנוטר 28" נעלם
# מחיפוש "קרית חיים" כי המפענח הוציא אותה כעיר ופילטר העיר פסל) — חיפוש בשם
# השכונה תופס גם עיר="חיפה", בניקוד נמוך מעט מהתאמת עיר מפורשת.
HAIFA_KRAYOT_NEIGHBORHOODS = {"קרית חיים", "קרית חיים מזרחית", "קרית חיים מערבית", "קרית שמואל"}
def _is_krayot_haifa(nb):
    """[SEARCH-AUDIT 22/10] שכונה של חיפה שהיא 'קריות' (קרית חיים / קרית שמואל / מזרחית / מערבית)."""
    s = str(nb or "").replace("קריית", "קרית").strip()
    return "קרית חיים" in s or "קרית שמואל" in s or s in ("מזרחית", "מערבית")
def parse_price(s: str) -> int:
    if not s:
        return 0
    digits = re.sub(r"[^\d]", "", str(s))
    try:
        return int(digits) if digits else 0
    except ValueError:
        return 0
# [SEARCH-NB 05/11 אייל: 'נווה גנים לא בראש' → 'כן תבנה את שניהם'] נכס בלי שכונה ביד2 — השכונה מהרחוב:
# מפת הרחובות המאושרת (tools/street_nb_osm.json — OSM + נכסי המשרד, 12/10) ועדויות נכסי המשרד עצמם (2+ באותו רחוב,
# גוברות). בזמן החישוב בלבד — לא נכתב לטבלה. מטמון 10 דק'.
_NB_GUESS = {"ts": 0.0, "idx": None}

def _nb_street_key(s):
    s = str(s or "").replace("\xa0", " ").replace("קריית", "קרית")
    s = re.sub(r"[\d\"'׳״,.\-()]", " ", s)
    s = re.sub(r"(^|\s)(רחוב|רח|שדרות|שד)(?=\s|$)", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def _nb_guess_index():
    import json as _js
    if _NB_GUESS["idx"] is not None and time.time() - _NB_GUESS["ts"] < 600:
        return _NB_GUESS["idx"]
    idx = {}
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "street_nb_osm.json")
        for city, m in ((_js.load(open(path, encoding="utf-8")) or {}).get("streets") or {}).items():
            c = normalize_city(city)
            for st, lab in (m or {}).items():
                k = _nb_street_key(st)
                if len(k) >= 2 and lab:
                    idx.setdefault(c, {})[k] = str(lab).strip()
    except Exception as e:
        log.warning(f"nb guess: osm map: {e}")
    try:
        votes = {}
        for r in fetch_sheet_rows() or []:
            nb = str(r.get("שכונה", "") or "").strip()
            k = _nb_street_key(r.get("כתובת", ""))
            if nb and len(k) >= 2:
                vv = votes.setdefault((normalize_city(r.get("עיר / ישוב", "") or ""), k), {})
                vv[nb] = vv.get(nb, 0) + 1
        for (c, k), vv in votes.items():
            top = max(vv.items(), key=lambda kv: kv[1])
            if top[1] >= 2:
                idx.setdefault(c, {})[k] = top[0]
    except Exception as e:
        log.warning(f"nb guess: office rows: {e}")
    _NB_GUESS.update({"ts": time.time(), "idx": idx})
    return idx

def _row_nb_guess(row):
    """השכונה המשוערת לנכס שאין לו שכונה רשומה ('' = יש שכונה רשומה, או רחוב לא מוכר)."""
    if str(row.get("שכונה", "") or "").strip():
        return ""
    k = _nb_street_key(row.get("כתובת", ""))
    if len(k) < 2:
        return ""
    try:
        return (_nb_guess_index().get(normalize_city(row.get("עיר / ישוב", "") or "")) or {}).get(k, "")
    except Exception:
        return ""

_ST_WORD = r"ו?ב?(?:רחוב|רח['׳]|שדרות|שד['׳])"
_ST_PHRASE_RE = re.compile(r"(?:^|[\s,;])" + _ST_WORD + r"\s+(.+?)(?=$|[\n,;.]|\s+" + _ST_WORD + r"\s|\s+ו?ב?שכונ|\s+עד\s)", re.M)

def _query_streets(query):
    """[SEARCH-ST 05/11 אייל: 'אם אני מוסיף שכונה או רחוב בסוף — שיחפש ויטפס לראש הרשימה'] כל הרחובות שביקשו:
    הרחוב שה-AI זיהה + כל 'ברחוב X' / 'בשדרות X' בטקסט ('…וברחוב החשמונאים\nוברחוב לוי אשכול'). בלי כפילות."""
    q = query or {}
    if "_qstreets" in q:
        return q["_qstreets"]
    out, seen = [], set()
    for st in [q.get("street"), q.get("_street_alt")] + _ST_PHRASE_RE.findall(str(q.get("_qtext") or "")):
        st = re.sub(r"\s+ו$", "", re.sub(r"\s+", " ", str(st or "")).strip(" -")).strip()   # 'ויצמן' נשאר עם ו'
        k = _street_norm(st)
        if len(k) >= 2 and k not in seen:
            seen.add(k)
            out.append(st)
    try:
        q["_qstreets"] = out   # אותו query לכל השורות בחיפוש — מחשבים פעם אחת
    except Exception:
        pass
    return out

def _query_house_no(query, q_street):
    """[SEARCH-NUM 01/12 אייל: 'כן תתקן'] מספר הבית שהוקלד — מהרחוב שה-AI החזיר, ואם ה-AI השמיט אותו
    ('בלינסון 8' → 'בלינסון') מהטקסט עצמו: המספר שמיד אחרי שם הרחוב. לא 'N חדרים' ולא מחיר. '' = אין."""
    m = re.search(r"\d+", str(q_street or ""))
    if m:
        return m.group()
    ws = str(q_street or "").split()
    if not ws:
        return ""
    m = re.search(re.escape(ws[-1]) + r"\s+(\d{1,3})(?![\d.,])(?!\s*(?:חד|מ\"ר|מטר|מיליון|מליון|אלף))", str((query or {}).get("_qtext") or ""))
    return m.group(1) if m else ""

def _row_house_no(row):
    return str(row.get("מספר בית", "") or "").strip() or "".join(re.findall(r"\d+", str(row.get("כתובת", "") or ""))[:1])

def _row_street_rank(row, query):
    """0 = ברחוב שביקשו ובמספר הבית שהוקלד · 1 = ברחוב שביקשו · 2 = רחוב אחר."""
    r = str(row.get("כתובת", "") or "")
    best = 2
    for st in (_query_streets(query) if r else []):
        if _street_match(st, r):
            n = _query_house_no(query, st)
            if n and _row_house_no(row) == n:
                return 0
            best = 1
    return best

def _row_on_query_street(row, query):
    r = str(row.get("כתובת", "") or "")
    return bool(r) and any(_street_match(st, r) for st in _query_streets(query))

def _search_nb_tier(query):
    """[SEARCH-NB 05/11] חיפוש שכונה → row → 0 בשכונה המבוקשת / 1 בלי שכונה ידועה / 2 שכונה אחרת. בלי שכונה בחיפוש → None."""
    q = query or {}
    qn = q.get("neighborhoods") if isinstance(q.get("neighborhoods"), list) else []
    qn = [str(n).strip() for n in (qn or [q.get("neighborhood")]) if n and str(n).strip()]
    if not qn:
        return None

    def tier(row):
        if _row_on_query_street(row, q):   # רחוב שביקשו — כמו השכונה המבוקשת, גם בשכונה אחרת
            return 0
        rn = str(row.get("שכונה", "") or "").strip() or _row_nb_guess(row)
        addr = str(row.get("כתובת", "") or "")
        if any((rn and (n in rn or (len(rn) >= 2 and rn in n))) or n in addr for n in qn):
            return 0
        return 1 if not rn else 2
    return tier

def score_match(row: dict, query: dict, flex_level: int = 0) -> int:
    score = 0
    deal_type = (row.get("סוג עסקה", "") or "").strip()
    want_deal = query.get("deal_type", "מכירה") or "מכירה"
    if deal_type and deal_type != want_deal:
        return 0
    floor_max = query.get("floor_max")
    if floor_max:
        # [SEARCH-FLOOR 20/10] בשורות יד2 הקומה בתיאור, לא בעמודה — _row_floor קורא את שניהם
        try:
            r_floor = _row_floor(row)
            if r_floor is not None and r_floor > int(float(floor_max)):
                return 0   # "עד קומה X" — סינון קשיח, מעל הקומה לא תואם
        except (ValueError, TypeError):
            pass
    # [SEARCH-NEG 20/10] "ללא מעלית" — נכס שידוע שיש בו את התכונה לא מוצג; ידוע שאין = בונוס
    for _nf in (query.get("must_not") or []):
        _nf = str(_nf).strip().replace('"', "״")
        _ns = _row_feature_state(row, _nf, _nf)
        if _ns is True:
            return 0
        if _ns is False:
            score += 8
    r_city = normalize_city(row.get("עיר / ישוב", "") or "")
    q_cities_raw = query.get("cities") or []
    q_city_single = normalize_city(query.get("city", "") or "")
    if q_cities_raw and isinstance(q_cities_raw, list):
        q_cities = [normalize_city(c) for c in q_cities_raw if c]
    elif q_city_single:
        q_cities = [q_city_single]
    else:
        q_cities = []
    implied_neigh = ""   # שכונת-קריות שחיפשו כ"עיר" — תוזן לניקוד השכונה למטה
    if q_cities:
        matched_city = False
        for qc in q_cities:
            if r_city == qc:
                score += 30
                matched_city = True
                break
            elif r_city and (r_city in qc or qc in r_city):
                score += 18
                matched_city = True
                break
            elif qc in HAIFA_KRAYOT_NEIGHBORHOODS and r_city == "חיפה":
                # מיפוי עיר↔שכונה: הנכס רשום עיר="חיפה" והחיפוש הוא שכונת-קריות שלה
                score += 22
                matched_city = True
                implied_neigh = qc
                break
        if not matched_city:
            return 0
    else:
        score += 5
    # ── שכונה — חובה ב-flex 0 ו-1, בונוס/קנס ב-flex 2 ──
    q_neighs_raw = query.get("neighborhoods") or []
    if not (isinstance(q_neighs_raw, list) and q_neighs_raw):
        _qn = (query.get("neighborhood") or "").strip()
        q_neighs_raw = [_qn] if _qn else []
    q_neighs = [str(n).strip() for n in q_neighs_raw if str(n).strip()]
    if not q_neighs and implied_neigh:
        # החיפוש "קרית חיים" בלי שכונה מפורשת — השכונה המשתמעת עוברת את אותו ניקוד:
        # שכונה תואמת +30, אין-נתון-שכונה +6, שכונת-חיפה אחרת → כלל ה-±10% הקיים
        q_neighs = [implied_neigh]
    if q_neighs:
        r_neigh = (row.get("שכונה", "") or "").strip() or _row_nb_guess(row)   # [SEARCH-NB 05/11] שכונה מהרחוב
        r_addr_n = (row.get("כתובת", "") or "").strip()
        hit_nb = _row_on_query_street(row, query)   # [SEARCH-ST 05/11] רחוב שביקשו — לא נפסל בגלל שכונה
        for qn in ([] if hit_nb else q_neighs):
            # התאמה גם אם השכונה מופיעה רק בכתובת (עמודת "שכונה" לרוב ריקה)
            if (r_neigh and (qn in r_neigh or (len(r_neigh) >= 2 and r_neigh in qn))) or (qn in r_addr_n):
                hit_nb = True; break
        if hit_nb:
            score += 30
        elif not r_neigh:
            # אין נתון שכונה בגיליון (העמודה לרוב ריקה) והעיר כבר תאמה — לא פוסלים
            # (05/08: "הנוטר" נעלם מחיפוש "מזרחית" כי אין לו שכונה רשומה), רק בלי הבונוס
            score += 6
        else:
            # [SEARCH-AUDIT 22/10] חיפוש שכונת-קריות של חיפה — שכונה אחרת בחיפה (מרכז הכרמל) היא לא 'שכנה'
            if r_city == "חיפה" and any(_is_krayot_haifa(qn) for qn in q_neighs) and not _is_krayot_haifa(r_neigh):
                return 0
            if query.get("_strict_area"):   # [SEARCH-2 28/10] 'רק ב…' — בלי חציית שכונה
                return 0
            # שכונה אחרת מפורשת (05/08): מוצגת רק כשהמחיר צמוד לתקציב — ±10%
            # מהתקרה — קרבת-תקציב מצדיקה להציע חציית שכונה; אחרת מחוץ לחיפוש
            _bm2 = query.get("budget_max")
            _pr2 = parse_price(row.get("מחיר", ""))
            if not (_bm2 and _pr2 and abs(_pr2 - _bm2) / _bm2 <= 0.10):
                return 0
            score -= 6   # נכנס, אבל תמיד אחרי נכסי השכונה המבוקשת
    r_street = (row.get("כתובת", "") or "").strip()
    for q_street in (_query_streets(query) if r_street else []):   # [SEARCH-ST 05/11] כל הרחובות שביקשו
        # [SEARCH-AUDIT 22/10] בלי מספר בית / 'רחוב' / ה' הידיעה ('בגין 12' ↔ 'מנחם בגין'); רחוב שנמצא — ראשון
        if _street_match(q_street, r_street):
            score += 60
            _qn = _query_house_no(query, q_street)   # [SEARCH-NUM 01/12] גם כשה-AI השמיט את המספר
            if _qn and _row_house_no(row) == _qn:
                score += 10
            break
    q_bmax = query.get("budget_max")
    q_bmin = query.get("budget_min")
    r_price = parse_price(row.get("מחיר", ""))
    if q_bmax and r_price:
        if flex_level == 0:
            max_allowed = q_bmax * 1.10
        elif flex_level == 1:
            max_allowed = q_bmax * 1.20
        else:
            max_allowed = q_bmax * 1.35
        if r_price > max_allowed:
            return 0
        if q_bmin and r_price < q_bmin * 0.7:
            return 0
        diff_pct = abs(r_price - q_bmax) / q_bmax
        if q_bmin:
            if diff_pct < 0.05:
                score += 25
            elif diff_pct < 0.10:
                score += 20
            elif diff_pct < 0.20:
                score += 15
            else:
                score += 8
        else:
            # רק תקרה ("עד X") — הקרוב לתקציב מדורג ראשון (בקשת אייל 05/08): רציף עד +40,
            # ונכס מתחת ל-55% מהתקציב = ליגת-מחיר אחרת, סופג קנס (מוצג, אבל בתחתית)
            # [SEARCH-2 28/10] (2א) 'עד 1.7M' — קודם מה שבתוך התקציב; מעליו (עד התקרה של שלב ה-flex) אחריהם
            if r_price > q_bmax:
                score += max(0, 10 - int(diff_pct * 100))
            else:
                score += max(0, 40 - int(diff_pct * 80))
            if r_price < q_bmax * 0.55:
                score -= 18
    q_rmin = query.get("rooms_min")
    q_rmax = query.get("rooms_max")
    r_rooms_raw = (row.get("חדרים", "") or "").strip()
    try:
        r_rooms = float(r_rooms_raw) if r_rooms_raw else None
    except ValueError:
        r_rooms = None
    if r_rooms is not None and (q_rmin or q_rmax):
        flex = 0.5 if flex_level == 1 else (1.0 if flex_level == 2 else 0)
        rmin_eff = (q_rmin - flex) if q_rmin else None
        rmax_eff = (q_rmax + flex) if q_rmax else None
        in_range = True
        if rmin_eff is not None and r_rooms < rmin_eff:
            in_range = False
        if rmax_eff is not None and r_rooms > rmax_eff:
            in_range = False
        exact_n = bool(q_rmin and q_rmax and q_rmin == q_rmax)
        if in_range:
            if exact_n and r_rooms == q_rmin:
                score += 20
            else:
                score += 12
        elif exact_n and q_rmax < r_rooms <= q_rmax + 2:
            # חיפוש "N חדרים" בדיוק (לא "עד N" ולא טווח): דירה גדולה יותר עד +2 חד'
            # רלוונטית לקונה — לא נפסלת ב-flex 0, רק מדורגת מתחת להתאמות המדויקות
            # (05/08: הנוטר 28, 6.5 חד' מול חיפוש 5, נעלם — flex 0 פסל וסולם ה-flex
            # עצר מוקדם כי כבר היו >=3 תוצאות)
            score += max(0, 10 - int((r_rooms - q_rmax) * 4))
        elif flex_level == 0:
            return 0
    q_smin = query.get("size_min")
    q_smax = query.get("size_max")
    r_size_raw = (row.get('מ"ר', "") or row.get("מ״ר", "") or "").strip()
    try:
        r_size = int(float(r_size_raw)) if r_size_raw else None
    except ValueError:
        r_size = None
    if r_size and (q_smin or q_smax):
        if q_smin and r_size >= q_smin:
            score += 8
        if q_smax and r_size <= q_smax:
            score += 8
    q_ptype = (query.get("property_type") or "").strip()
    r_ptype = (row.get("סוג נכס", "") or "").strip()
    PENTHOUSE_TYPES = {"פנטהאוז", "גג", "מיני פנטהאוז"}
    if q_ptype == "דירת גן":
        # סינון קשיח: רק דירת גן/קרקע/קוטג'/מיני קוטג'/דו משפחתי או קומה 0
        r_floor_g = (row.get("קומה", "") or "").strip()
        ground0 = False
        try: ground0 = (r_floor_g != "" and int(float(r_floor_g)) == 0)
        except ValueError: pass
        if any(t in r_ptype for t in ("גן", "גינה", "קרקע", "קוטג", "דו משפח")) or ground0:
            score += 30
        else:
            return 0
    elif q_ptype == "דירה":
        # דירה רגילה (ברירת מחדל) — לא מסננים בקשיחות; רק פנטהאוז לא מתאים
        if r_ptype in PENTHOUSE_TYPES:
            return 0
        if q_ptype == r_ptype: score += 15
        elif r_ptype and (q_ptype in r_ptype or r_ptype in q_ptype): score += 7
    elif q_ptype:
        # סוג ספציפי (פנטהאוז/קוטג'/דופלקס/וילה) — סינון קשיח: רק הסוג המבוקש
        _HOUSE = ("קוטג", "בית פרטי", "דו משפח", "וילה")
        if r_ptype and (q_ptype == r_ptype or q_ptype in r_ptype or r_ptype in q_ptype):
            score += 15
        elif any(h in q_ptype for h in _HOUSE) and any(h in r_ptype for h in _HOUSE):
            score += 8   # [SEARCH-AUDIT 22/10] בית פרטי / קוטג' / דו משפחתי / וילה — קבוצה אחת, הסוג שנכתב ראשון
        else:
            return 0
    must_have = query.get("must_have") or []
    if isinstance(must_have, list) and must_have:
        col_map = {
            "מעלית": "מעלית",
            "חנייה": "חנייה",
            'ממ"ד': 'ממ״ד',
            'ממ״ד': 'ממ״ד',
            "מרפסת": "מרפסת",
            "גישה לנכים": "גישה לנכים",
        }
        missing_features = 0
        garden_only = True
        for feature in must_have:
            feature_clean = feature.strip()
            if feature_clean == "גינה":
                # רך — לא מסנן (מציג את כל הנכסים בשכונה); גן/גינה/קרקע/קוטג'/קומה 0 מקבלים בונוס דירוג
                pv = (row.get("סוג נכס", "") or "").strip()
                fr2 = (row.get("קומה", "") or "").strip()
                g0 = False
                try: g0 = (fr2 != "" and int(float(fr2)) == 0)
                except ValueError: pass
                if any(t in pv for t in ("גן", "גינה", "קרקע", "קוטג", "דו משפח")) or g0:
                    score += 20
                continue
            garden_only = False
            # 14/09: שורות יד2 בלי עמודות מעלית/חנייה/ממ"ד/מרפסת → "עם מעלית" פסל את כל המשרד (0 תוצאות).
            # עכשיו: עמודה מפורשת (גיליון ישן) או תגיות/תיאור יד2; לא-ידוע = לא פוסל, רק בלי בונוס.
            _fs = _row_feature_state(row, col_map.get(feature_clean, feature_clean), feature_clean)
            if _fs is True:
                score += 10
            elif _fs is False:
                missing_features += 1
                if flex_level <= 1:
                    return 0
                score -= 15
            else:
                score -= 3
        if flex_level == 2 and not garden_only and missing_features == len([f for f in must_have if f.strip() != "גינה"]):
            return 0
    return max(0, score)
_FEATURE_SYN = {
    "מעלית": ("מעלית",),
    "חנייה": ("חניה", "חנייה", "חניות"),
    "ממ״ד": ('ממ"ד', "ממ״ד", "ממד", 'ממ"דים'),
    "מרפסת": ("מרפסת", "מרפסות"),
    "גישה לנכים": ("גישה לנכים", "נגיש לנכים", "נגישות"),
}
_FEATURE_NEG = ("ללא", "בלי", "אין")

def _row_feats(row):
    """[FEATS 21/10] תגיות לכרטיס באפי: מעלית / ממ"ד / מרפסת — רק כשכתוב שיש (תגיות יד2 / התיאור)."""
    out = []
    for f in ("מעלית", "ממ״ד", "מרפסת"):
        try:
            if _row_feature_state(row, f, f) is True:
                out.append(f.replace("״", '"'))
        except Exception:
            pass
    return out

def _row_feature_state(row, col, feature):
    """True/False/None לתכונה בשורת נכס: עמודה מפורשת של הגיליון הישן ('כן'/'לא'), ואם אין —
    תגיות יד2 ('מעלית · חניה · ממ"ד') והתיאור ('… עם מעלית …' / '… ללא מעלית …'). None = לא ידוע."""
    val = str(row.get(col, "") or "").strip()
    if val:
        return val not in ("ללא", "לא", "0", "אין")
    feature = str(feature or "").replace('"', "״")
    syn = _FEATURE_SYN.get(feature, (feature,))
    txt = " ".join(str(row.get(k, "") or "") for k in ("תגיות", "_desc_ae", "תיאור", "הערות"))
    if not txt.strip():
        return None
    for w in syn:
        for m in re.finditer(re.escape(w), txt):
            pre = txt[max(0, m.start() - 6):m.start()]
            if any(n in pre for n in _FEATURE_NEG):
                return False
            return True
    return None

_FLOOR_WORDS = {"קרקע": 0, "ראשונה": 1, "שנייה": 2, "שניה": 2, "שלישית": 3, "רביעית": 4,
                "חמישית": 5, "שישית": 6, "שביעית": 7, "שמינית": 8, "תשיעית": 9, "עשירית": 10}

def _row_floor(row):
    """[SEARCH-FLOOR 20/10] קומת הנכס: עמודת 'קומה' (גיליון ישן), ואם ריקה — מהתיאור של יד2
    ('קומה 9 מתוך 24', 'קומה 2/4', 'בקומה ראשונה', 'קומת קרקע'). None = לא ידוע."""
    v = str(row.get("קומה", "") or "").strip()
    if v:
        try:
            return int(float(v))
        except ValueError:
            pass
    txt = " ".join(str(row.get(k, "") or "") for k in ("_desc_ae", "תיאור", "הערות"))
    m = re.search(r"קומה\s*(-?\d+)", txt)
    if m:
        return int(m.group(1))
    m = re.search(r"קומ[הת]\s+(" + "|".join(_FLOOR_WORDS) + r")", txt)
    return _FLOOR_WORDS[m.group(1)] if m else None

_NEG_FEATURES = (("מעלית", ("מעלית",)), ("ממ״ד", ('ממ"ד', "ממ״ד", "ממד")),
                 ("מרפסת", ("מרפסת",)), ("חנייה", ("חניה", "חנייה")))

def _query_text_rules(text):
    """[SEARCH-NEG 20/10] כללים שלא סומכים על ה-AI: 'ללא/בלי/אין מעלית' → must_not,
    'עד קומה N' → floor_max. מחזיר רק מה שנמצא."""
    t = str(text or "")
    out = {}
    neg = []
    for feat, syns in _NEG_FEATURES:
        for w in syns:
            if re.search(r"(?:ללא|בלי|אין|לא צריך)\s+(?:ה)?" + re.escape(w), t):
                neg.append(feat)
                break
    if neg:
        out["must_not"] = neg
    m = re.search(r"עד\s+(?:ה)?קומה\s*(\d+)", t)
    if m:
        out["floor_max"] = int(m.group(1))
    return out

def _apply_text_rules(query, text):
    """מוסיף ל-query המפורק את must_not/floor_max מהטקסט, ומוציא מ-must_have מה שבוקש בלעדיו."""
    if not isinstance(query, dict):
        return query
    r = _query_text_rules(text)
    if r.get("must_not"):
        mn = list(dict.fromkeys((query.get("must_not") or []) + r["must_not"]))
        query["must_not"] = mn
        norm = lambda f: str(f).replace('"', "״").replace("ממד", "ממ״ד").strip()
        query["must_have"] = [f for f in (query.get("must_have") or []) if norm(f) not in {norm(x) for x in mn}]
    if r.get("floor_max") is not None and not query.get("floor_max"):
        query["floor_max"] = r["floor_max"]
    return query

def _street_norm(s):
    """[SEARCH-AUDIT 22/10] שם רחוב להשוואה: בלי מספרים, 'רחוב'/'רח''/'שדרות', פיסוק וה' הידיעה בתחילת מילה."""
    s = re.sub(r"[\d\"'׳״,.\-()]", " ", str(s or ""))
    s = re.sub(r"(^|\s)(רחוב|רח|שדרות|שד)(?=\s|$)", " ", s)
    return " ".join(w[1:] if w.startswith("ה") and len(w) > 2 else w for w in s.split())

def _street_match(q_street, r_street):
    """הרחוב שבחיפוש מופיע כמילים שלמות ברחוב הנכס (או להפך) — 'בגין 12' ↔ 'מנחם בגין'."""
    a, b = _street_norm(q_street), _street_norm(r_street)
    if len(a) < 2 or len(b) < 2:
        return False
    if re.search(r"(^|\s)" + re.escape(a) + r"($|\s)", b) or re.search(r"(^|\s)" + re.escape(b) + r"($|\s)", a):
        return True
    # [SEARCH-SPELL 18/11 אייל: 'כן תתחיל מ-1 ו-2'] כתיב מלא/חסר — 'בלינסון' / 'ביילינסון' ↔ 'בילינסון', 'מטיס' ↔ 'מאטיס'
    a2, b2 = _street_skel(a), _street_skel(b)
    if a2 == a and b2 == b:
        return False
    for x, y in ((a2, b2), (b2, a2)):
        if len(x.replace(" ", "")) >= 4 and re.search(r"(^|\s)" + re.escape(x) + r"($|\s)", y):
            return True
    return False

def _street_skel(norm):
    """שלד השם להשוואת כתיב: בלי י/ו/א באמצע מילה (האות הראשונה והאחרונה נשארות — 'שמעון' אינו 'שמעוני').
    משמש רק כשהשלד באורך 4 אותיות ומעלה ('שמיר' לא יתאים ל'שמר')."""
    return " ".join((w[0] + re.sub(r"[יוא]", "", w[1:-1]) + w[-1]) if len(w) > 2 else w for w in str(norm or "").split())

_KNOWN_ST = {"ts": 0.0, "names": None}

def _known_street(name):
    """האם זה שם של רחוב מוכר — מפת הרחובות המאושרת + הרחובות של נכסי המשרד. מטמון 10 דק'."""
    if len(_street_norm(name)) < 2:
        return False
    if _KNOWN_ST["names"] is None or time.time() - _KNOWN_ST["ts"] > 600:
        names = set()
        try:
            for m in (_nb_guess_index() or {}).values():
                names.update(m.keys())
        except Exception:
            pass
        try:
            for r in fetch_sheet_rows() or []:
                k = _nb_street_key(r.get("כתובת", ""))
                if len(k) >= 2:
                    names.add(k)
        except Exception:
            pass
        _KNOWN_ST.update({"ts": time.time(), "names": names})
    return any(_street_match(name, k) for k in _KNOWN_ST["names"])

def _street_prefix_fix(parsed, text):
    """[SEARCH-SPELL 18/11] ה-AI חותך אות ראשונה משם הרחוב כאילו היא מילת יחס: 'ברק 54' → 'רק', 'בלינסון 8' →
    'לינסון', 'ביקינטון' → 'קינטון'. כשהמילה שה-AI החזיר לא נכתבה כך — בוחרים את הצורה שהיא רחוב מוכר
    (כפי שנכתב, או בלי אות היחס); כשאף אחת לא מוכרת — הרחוב של ה-AI נשאר, והצורה שנכתבה נבדקת גם היא."""
    st = re.sub(r"\s+", " ", str(parsed.get("street") or "")).strip()
    if not st:
        return parsed
    w0 = st.split()[0]
    if len(w0) < 2 or re.search(r"(?:^|[\s,])" + re.escape(w0) + r"(?=$|[\s,.]|\d)", text):
        return parsed
    m = re.search(r"(?:^|[\s,])(\S{1,2}" + re.escape(w0) + r")(?=$|[\s,.]|\d)", text)
    if not m:
        return parsed
    typed = m.group(1)
    cands = [st]
    if typed[0] in "בלומ" and typed[1:] != w0:
        cands.append(typed[1:] + st[len(w0):])
    cands.append(typed + st[len(w0):])
    for c in cands:
        if _known_street(c):
            parsed["street"] = c
            return parsed
    if text.strip().startswith(typed):   # בתחילת החיפוש זה שם ('בלינסון 8'); באמצע משפט זו מילת יחס ('דירה בסוקולוב')
        parsed["_street_alt"] = cands[-1]
    return parsed

_STREET_HINT_STOP = {"מחפש", "מחפשת", "דירה", "דירת", "דירות", "גן", "גינה", "חדרים", "חדר", "חד", "מעלית", "מרפסת",
                     "חניה", "חנייה", "ממד", "עד", "מיליון", "מליון", "אלף", "בית", "פרטי", "פנטהאוז", "פנטהוז", "גג",
                     "קרקע", "ים", "להשקעה", "השקעה", "משפחתי", "דו", "קומה", "נוף", "חדש", "חדשה", "משופצת", "עם",
                     "או", "בלי", "ללא", "תקציב", "מרכז", "פארק", "ליד", "שקט", "שקטה", "גדולה", "למכירה", "להשכרה",
                     "קוטג", "וילה", "דופלקס", "ביאליק", "מוצקין", "אתא", "חיפה", "חיים", "קריות", "בקריות"}

def _street_hint(text, rows, parsed):
    """[SEARCH-AUDIT 22/10] חיפוש קצר עם שם רחוב שה-AI לא זיהה ('דן קרית ביאליק') — הרחוב מתוך הנכסים שלנו
    (באותה עיר אם צוינה). רק כשנשארות עד 3 מילים משמעותיות — משפט ארוך לא נחשב חיפוש רחוב. '' = אין."""
    t = re.sub(r"קרי?י?ת\s+\S+", " ", str(text or ""))   # 'קרית ביאליק', 'קריית חיים' — מקום, לא רחוב
    for nb in list(_NB_TO_CITY) + ["נאות אפק", "אפקה", "משכנות האומנים", "סביוני ים", "מזרחית", "מערבית"]:
        t = t.replace(nb, " ")
    tn = _street_norm(t)
    stop = {_street_norm(w) for w in _STREET_HINT_STOP}
    words = [w for w in tn.split() if w not in stop and w.lstrip("בול") not in stop]
    if not words or len(words) > 3:
        return ""
    cs = [normalize_city(c) for c in ((parsed or {}).get("cities") or []) if c] or \
         ([normalize_city(parsed.get("city"))] if (parsed or {}).get("city") else [])
    best = ""
    for r in rows or []:
        if cs:
            rc = normalize_city(r.get("עיר / ישוב", "") or "")
            if rc not in cs and not (rc == "חיפה" and any(c in HAIFA_KRAYOT_NEIGHBORHOODS for c in cs)):
                continue
        s = _street_norm(r.get("כתובת", "") or "")
        if len(s) < 2 or s in stop or len(s) <= len(best):
            continue
        if re.search(r"(^|\s)[בול]?" + re.escape(s) + r"($|\s)", tn):
            best = s
    return best

def _agent_in_query(text, rows):
    """[SEARCH-2 28/10] (2ג) 'נכסים של אלעד לוי' — שם סוכן מתוך הסוכנים שבנכסים עצמם: שם מלא (2+ מילים),
    או שם פרטי ייחודי אחרי 'של'/'הסוכן'/'הסוכנת'. מחזיר את השם כפי שבנכסים, או ''."""
    t = " " + re.sub(r"[^\w\s]", " ", str(text or "")) + " "
    names = {}
    for r in rows or []:
        for col in ("סוכן 1", "סוכן 2"):
            nm = str(r.get(col, "") or "").strip()
            if nm and nm not in ("מנהל", "סוכן", "משרד", "(לא משויך)") and not re.match(r"^סוכן\s*\d", nm):
                names.setdefault(nm, 0)
                names[nm] += 1
    best = ""
    for nm in names:
        ws = nm.split()
        if len(ws) >= 2 and all(re.search(r"\s[ו]?" + re.escape(w) + r"\s", t) for w in ws):
            if len(nm) > len(best):
                best = nm
    if best:
        return best
    m = re.search(r"(?:של|הסוכן|הסוכנת)\s+(\S+)", t)
    if m:
        hits = [nm for nm in names if nm.split()[0] == m.group(1)]
        if len(hits) == 1:
            return hits[0]
    return ""

def _strip_words(text, name):
    t = str(text or "")
    for w in str(name or "").split():
        t = re.sub(r"(^|\s)[ושה]?" + re.escape(w) + r"(?=$|\s)", " ", t)
    return re.sub(r"\s+", " ", re.sub(r"(^|\s)(של|הסוכנת|הסוכן|נכסים|נכסי)(?=$|\s)", " ", t)).strip()

def search_area_note(query, matches):
    """[SEARCH-2 28/10] (2ב) רחוב/שכונה שאין לנו בהם נכס — משפט כנה מעל התוצאות במקום רשימה שנראית תואמת.
    '' = יש התאמה (או לא חיפשו רחוב/שכונה)."""
    q = query or {}
    rows = [m[1] if isinstance(m, (tuple, list)) else m for m in (matches or [])]
    city = (q.get("city") or "").strip() or ", ".join([c for c in (q.get("cities") or []) if c][:2])
    tail = (" · הנה נכסים ב" + city) if (rows and city) else (" · הנה נכסים קרובים לחיפוש" if rows else "")
    st = (q.get("street") or "").strip()
    if st:
        alt = (q.get("_street_alt") or "").strip()   # [SEARCH-SPELL 18/11] הצורה שנכתבה ('בלינסון') — נבדקת גם היא
        if not any(_street_match(s, r.get("כתובת", "") or "") for r in rows for s in ([st, alt] if alt else [st])):
            nm = re.sub(r"\s*\d+\s*$", "", alt or st).strip() or st
            return "אין לנו כרגע נכס ברחוב " + nm + tail
        return ""
    nbs = [n for n in ([q.get("neighborhood")] + list(q.get("neighborhoods") or [])) if n and str(n).strip()]
    if nbs:
        def _hit(r):
            rn = str(r.get("שכונה", "") or "")
            return any(str(n).strip() in rn or (rn and rn in str(n)) for n in nbs)
        if rows and not any(_hit(r) for r in rows):
            return "אין לנו כרגע נכס ב" + " / ".join(str(n).strip() for n in nbs[:2]) + tail
    return ""

_GARDEN_ROW_WORDS = ("גן", "גינה", "קרקע")
_HOUSE_TYPED_RE = r"קוטג|בית\s+פרטי|דו[\s-]*משפח|וילה"

def _search_rank_tier(query):
    """[SEARCH-QA 05/11 אייל: 'תתקן את 1 ו-2'] שכבות קשיחות לפני הציון (בקרת החיפושים מצאה 67 חיפושים עם יקר-לפני-זול):
    (1) 'דירת גן' — דירת גן / קומת קרקע לפני קוטג' ודו משפחתי (ה-AI ממפה את כולם ל'דירת גן'), אלא אם הוקלד קוטג'/בית;
    (2) 'עד X' — בתוך התקציב (או בלי מחיר) לפני מעליו; בונוס שכונה/חדרים כבר לא מקפיץ נכס יקר מעל זול.
    מחזיר פונקציה row → tuple למיון (קטן = קודם)."""
    q = query or {}
    garden = (q.get("property_type") or "").strip() == "דירת גן" and not re.search(_HOUSE_TYPED_RE, str(q.get("_qtext") or ""))
    nbt = _search_nb_tier(q)   # [SEARCH-NB 05/11] השכונה המבוקשת → בלי שכונה → שכונה אחרת
    bmax = q.get("budget_max")

    streets = _query_streets(q)

    def tier(row):
        t = (_row_street_rank(row, q),) if streets else ()   # [SEARCH-ST] רחוב שביקשו — ראשון
        if garden:
            pt = str(row.get("סוג נכס", "") or "")
            fl = str(row.get("קומה", "") or "").strip()
            try:
                g0 = fl != "" and int(float(fl)) == 0
            except ValueError:
                g0 = False
            t += (0 if (g0 or (any(w in pt for w in _GARDEN_ROW_WORDS) and not re.search(_HOUSE_TYPED_RE, pt))) else 1,)
        if nbt:
            t += (nbt(row),)
        if bmax:
            p = parse_price(row.get("מחיר", ""))
            t += (1 if (p and p > bmax) else 0,)
        return t
    return tier

def _search_live_rows(rows):
    """[15/11 אייל: 'למה זה מראה נכסים שירדו מפרסום?'] תוצאות חיפוש — בלי מודעות שירדו מפרסום.
    משרד: 'ירד מפרסום'; נכס נולד (שורה ממופה): delisted_at בשורה המקורית (_nb). בלי חיפוש — הרשימה המלאה לא משתנה."""
    out = []
    for r in rows or []:
        if str(r.get("ירד מפרסום", "") or "").strip():
            continue
        _o = r.get("_nb")
        if isinstance(_o, dict) and str(_o.get("delisted_at", "") or "").strip():
            continue
        out.append(r)
    return out

def search_listings_in_sheet(query: dict, rows=None, cap=None) -> list:
    # [NB-SEARCH 30/09] rows/cap אופציונליים — אותו סולם flex משמש גם לנכס נולד (rows=שורות ממופות)
    if rows is None:
        # [SEARCH-AUDIT 22/10] 'להשכרה …' החזיר דירות למכירה — fetch_sheet_rows הוא מכירה בלבד
        rows = fetch_sheet_rows_deal("השכרה") if "שכר" in str(query.get("deal_type") or "") else fetch_sheet_rows()
    rows = _search_live_rows(rows)   # [15/11 אייל] חיפוש לא מחזיר מודעות שירדו מפרסום
    if not rows:
        return []
    _ag = _agent_in_query(query.get("_qtext") or "", rows) if query.get("_qtext") else ""
    if _ag:   # [SEARCH-2 28/10] (2ג) רק הנכסים של הסוכן; השם לא נקרא כרחוב
        _ak = _canon_key(_ag)
        rows = [r for r in rows if _ak in (_canon_key(r.get("סוכן 1", "")), _canon_key(r.get("סוכן 2", "")))]
        _st = (query.get("street") or "").strip()
        query = dict(query, _qtext=_strip_words(query["_qtext"], _ag),
                     street="" if (_st and any(w in _st for w in _ag.split())) else _st)
        if not (query.get("city") or query.get("cities") or query.get("neighborhood") or query.get("neighborhoods")
                or query.get("rooms_min") or query.get("rooms_max") or query.get("budget_max") or query.get("street")
                or (query.get("property_type") or "דירה") != "דירה" or query.get("must_have")):
            rows = sorted(rows, key=_prop_epoch, reverse=True)
            return [(100, r, 0) for r in rows[:cap or 40]]
    if not (query.get("street") or "").strip() and query.get("_qtext"):
        _h = _street_hint(query["_qtext"], rows, query)
        if _h:
            query = dict(query, street=_h)
    _has_nb = bool((query.get("neighborhoods")) or (query.get("neighborhood") or "").strip())
    cap = cap or (40 if _has_nb else 25)   # תקרת תוצאות
    _tier = _search_rank_tier(query)
    for flex in [0, 1, 2]:
        scored = []
        for row in rows:
            s = score_match(row, query, flex_level=flex)
            if s > 0:
                scored.append((s, row, flex))
        scored.sort(key=lambda x: _tier(x[1]) + (-x[0],))
        if len(scored) >= 3 or flex == 2:
            return [(s, r, f) for (s, r, f) in scored[:cap]]
    return []
def format_match_reply(query: dict, matches: list) -> str:
    if not matches:
        return ("\U0001f50d חיפשתי במאגר הנכסים ולא מצאתי נכס מתאים כרגע.\n\n"
                "טיפים:\n"
                "• נסה לציין רק עיר ומספר חדרים\n"
                "• הרחב את טווח התקציב\n"
                "• דוגמה: \"מחפש דירה 4 חדרים בקרית ביאליק עד 2 מיליון\"")
    summary = query.get("summary_he", "")
    # ── בדיקה: האם התוצאות באמת בשכונה שביקשו? ──
    q_neigh = (query.get("neighborhood") or "").strip()
    neighborhood_mismatch = False
    if q_neigh:
        match_in_neigh = 0
        for _, row, _ in matches:
            r_neigh = (row.get("שכונה", "") or "").strip()
            if r_neigh and (q_neigh in r_neigh or r_neigh in q_neigh):
                match_in_neigh += 1
        if match_in_neigh == 0:
            neighborhood_mismatch = True
    lines = [f"\U0001f3e0 *מצאתי {len(matches)} נכסים מתאימים!*"]
    if summary:
        lines.append(f"_{summary}_")
    if neighborhood_mismatch:
        lines.append(f"⚠️ לא מצאתי דירות בשכונת *{q_neigh}*. הנה דירות באזורים סמוכים:")
    lines.append("")
    for i, (score, row, flex) in enumerate(matches, 1):
        city      = (row.get("עיר / ישוב", "") or "").strip()
        neigh     = (row.get("שכונה", "") or "").strip()
        street    = (row.get("כתובת", "") or "").strip()
        number    = (row.get("מספר בית", "") or "").strip()
        rooms     = (row.get("חדרים", "") or "").strip()
        size      = (row.get('מ"ר', "") or row.get("מ״ר", "") or "").strip()
        floor     = (row.get("קומה", "") or "").strip()
        total_floors = (row.get("מספר קומות", "") or "").strip()
        price_raw = (row.get("מחיר", "") or "").strip()
        prop_type = (row.get("סוג נכס", "") or "").strip()
        agent_name  = (row.get("סוכן 1", "") or "").strip()
        agent_phone = (row.get("טלפון 1", "") or "").strip()
        match_pct = min(100, int(score))
        badge = "\U0001f7e2 התאמה מצוינת" if score >= 70 else ("\U0001f7e1 התאמה טובה" if score >= 50 else "\U0001f7e0 התאמה חלקית")
        address_full = f"{street} {number}".strip()
        location = address_full
        if neigh:
            location += f" — {neigh}"
        if city:
            location += f", {city}"
        lines.append(f"*{i}. {prop_type or 'נכס'}* — {match_pct}% {badge}")
        lines.append(f"   \U0001f4cd {location}")
        details = []
        if rooms: details.append(f"{rooms} חדרים")
        if size: details.append(f"{size} מ\"ר")
        if floor and total_floors and floor != "0":
            details.append(f"קומה {floor}/{total_floors}")
        if details:
            lines.append("   " + " | ".join(details))
        if price_raw:
            lines.append(f"   \U0001f4b0 {price_raw}")
        features = []
        if (row.get("חנייה", "") or "").strip() == "כן": features.append("חנייה")
        if (row.get("מעלית", "") or "").strip() == "כן": features.append("מעלית")
        if (row.get("מרפסת", "") or "").strip() == "כן": features.append("מרפסת")
        if (row.get("מ״ד", "") or "").strip() == "כן": features.append('ממ"ד')
        if features:
            lines.append(f"   ✨ {' • '.join(features)}")
        if agent_name:
            lines.append(f"   \U0001f464 סוכן: *{agent_name}*")
        agents_phones = fetch_agents_phones()
        real_phone = agents_phones.get(agent_name, agent_phone)
        if real_phone:
            wa_clean = re.sub(r"[^\d]", "", real_phone)
            if wa_clean and not wa_clean.startswith("972"):
                wa_clean = "972" + wa_clean.lstrip("0")
            lines.append(f"   \U0001f4f2 https://wa.me/{wa_clean}")
        lines.append("")
    lines.append("━" * 9)
    lines.append("\U0001f4a1 לחץ על קישור ה-WhatsApp לקבלת פרטים מהסוכן")
    return "\n".join(lines)
def handle_search_request(sender_phone: str, message_text: str):
    try:
        send_text(sender_phone, "🔍 מחפש נכסים מתאימים במאגר...\nרגע ⏳")
        parsed = parse_search_query(message_text)
        log.info(f"Parsed search: {parsed}")
        if not parsed:
            send_text(sender_phone,
                "❌ לא הצלחתי להבין את הבקשה.\n\n"
                "נסה לכתוב כך:\n"
                "*מחפש דירה 4 חדרים בקרית ביאליק עד 2 מיליון*")
            return
        matches = search_listings_in_sheet(parsed)
        log.info(f"Found {len(matches)} matches")
        reply = format_match_reply(parsed, matches)
        send_text(sender_phone, reply)
    except Exception as e:
        log.error(f"Search handler error: {e}", exc_info=True)
        send_text(sender_phone, f"❌ שגיאה: {str(e)[:100]}")
def is_search_query(text: str) -> bool:
    if not text:
        return False
    t = text.strip()
    if t.startswith("אני "):
        t = t[4:].strip()
    pattern = r'^מחפש[ת]?\s+דיר[הת]\b'
    return bool(re.match(pattern, t))
# ══════════════════════════════════════════════════════════════════════════════
# BUYER SEARCH — מציאת קונים תואמים בשיחות (סוכן מחפש קונה)
# ══════════════════════════════════════════════════════════════════════════════
def normalize_phone_simple(p: str) -> str:
    """0522575747 / 972522575747 / 052-2575747 → 522575747"""
    digits = re.sub(r"\D", "", str(p or ""))
    if digits.startswith("972"): digits = digits[3:]
    if digits.startswith("0"):   digits = digits[1:]
    return digits
def fetch_calls_for_agent(agent_phone: str) -> list:
    """קרא שיחות מ-Apps Script (cache 5 דקות), סנן רק ANSWER של הסוכן הזה"""
    if CALLS_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
        # [LIVE-CALLS 13/11] אותו מקור כמו מסך השיחות (Supabase, אחרי איחוד הכפילויות) — הגיליון
        # מפסיק להתעדכן עם הניתוק מפיירברי
        try:
            norm = normalize_phone_simple(agent_phone)
            return [row for row in (web_fetch_raw("שיחות") or [])
                    if _is_answered_status(row.get("status", ""))
                    and normalize_phone_simple(str(row.get("agent_phone", ""))) == norm]
        except Exception as _fe:
            log.error(f"fetch_calls_for_agent supabase: {_fe}")
    if not APPS_SCRIPT_URL or not APPS_SCRIPT_TOKEN:
        log.error("APPS_SCRIPT_URL or APPS_SCRIPT_TOKEN missing in env")
        return []
    if _buyer_calls_cache["data"] is not None and (time.time() - _buyer_calls_cache["ts"]) < 300:
        all_rows = _buyer_calls_cache["data"]
    else:
        try:
            from urllib.parse import quote
            url = (f"{APPS_SCRIPT_URL}?action=raw&type={quote('שיחות')}"
                   f"&from=01/01/2020&to=31/12/2099&token={APPS_SCRIPT_TOKEN}")
            r = requests.get(url, timeout=30, allow_redirects=True)
            if r.status_code != 200:
                log.error(f"Apps Script error {r.status_code}: {r.text[:200]}")
                return []
            all_rows = _strip_call_reviews(r.json().get("rows", []))
            _buyer_calls_cache["data"] = all_rows
            _buyer_calls_cache["ts"] = time.time()
            log.info(f"Loaded {len(all_rows)} call rows from Apps Script")
        except Exception as e:
            log.error(f"Fetch calls error: {e}")
            return []
    norm = normalize_phone_simple(agent_phone)
    filtered = []
    for row in all_rows:
        if not _is_answered_status(row.get("status", "")):
            continue
        if normalize_phone_simple(str(row.get("agent_phone", ""))) != norm:
            continue
        filtered.append(row)
    return filtered
def parse_buyer_search_query(text: str) -> dict:
    """חלץ מילות מפתח + תקציב מבקשת החיפוש של הסוכן"""
    cleaned = re.sub(r"^(אני\s+)?(מחפש|מחפשת)\s+קונה\s*", "", text.strip()).strip()
    if not cleaned:
        return {"query_text": "", "keywords": [], "summary_he": "כל הקונים האחרונים שלך", "budget": None}
    prompt = f"""אתה עוזר לסוכן נדל"ן ברימקס שמחפש קונה במאגר השיחות שלו.
הסוכן ביקש: "{cleaned}"
חלץ JSON בלבד (ללא markdown):
- keywords: רשימת מילות מפתח חשובות בעברית לחיפוש בתמלולי שיחות (לדוגמה: "4 חדרים" → "4 חדרים"; אזור → שם האזור)
- budget: התקציב המבוקש בש"ח כמספר עגול (לדוגמה: "2 מיליון" → 2000000, "1.8 מ" → 1800000, "עד 2.5 מ ש"ח" → 2500000). אם לא צוין — null.
- summary_he: סיכום קצר בעברית (משפט אחד) של מה הסוכן מחפש"""
    try:
        r = _claude_post({"model":CLAUDE_MODEL,"max_tokens":400,
                  "messages":[{"role":"user","content":prompt}]}, timeout=15)
        if r.status_code != 200:
            return {"query_text": cleaned, "keywords": cleaned.split(), "summary_he": cleaned, "budget": None}
        out = _claude_text(r.json())
        out = re.sub(r"```(?:json)?\s*","",out).strip("` \n")
        m = re.search(r"\{.*\}", out, re.DOTALL)
        if m: out = m.group()
        parsed = json.loads(out)
        parsed["query_text"] = cleaned
        if "budget" not in parsed:
            parsed["budget"] = None
        return parsed
    except Exception as e:
        log.error(f"Buyer query parse error: {e}")
        return {"query_text": cleaned, "keywords": cleaned.split(), "summary_he": cleaned, "budget": None}

def extract_budget_from_transcript(transcript: str):
    """חלץ תקציב מתמלול שיחה. מחזיר מספר בש\"ח או None."""
    if not transcript:
        return None
    t = str(transcript)
    # 1. מיליונים: "2 מיליון", "1.8 מליון", "2.5 מ'", "2 מ ש"ח"
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:מיליון|מליון|מ['׳`]?\s*(?:ש[\"״']ח|₪)?)", t)
    if m:
        try:
            return int(float(m.group(1).replace(",", ".")) * 1_000_000)
        except: pass
    # 2. מספרים עם פסיקים: "1,800,000 ש"ח"
    m = re.search(r"(\d{1,3}(?:,\d{3})+)\s*(?:ש[\"״']ח|₪|שח)?", t)
    if m:
        try:
            return int(m.group(1).replace(",", ""))
        except: pass
    # 3. מספר גדול חשוף: "1800000 ש"ח"
    m = re.search(r"\b(\d{6,8})\s*(?:ש[\"״']ח|₪|שח)\b", t)
    if m:
        try:
            return int(m.group(1))
        except: pass
    return None

def format_price_il(n) -> str:
    if not n: return ""
    try:
        return f"{int(n):,} ₪"
    except:
        return str(n)
def _epoch_from_iso(s: str) -> float:
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(s).replace("Z","+00:00")).timestamp()
    except:
        return 0
def _fmt_il_dt(s: str) -> str:
    from datetime import datetime, timezone, timedelta
    try:
        d = datetime.fromisoformat(str(s).replace("Z","+00:00"))
        # ערך ללא אזור-זמן נחשב UTC (כך מגיע מהמקור), וממירים לשעון ישראל
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        try:
            from zoneinfo import ZoneInfo
            d = d.astimezone(ZoneInfo("Asia/Jerusalem"))
        except Exception:
            d = d.astimezone(timezone.utc) + timedelta(hours=3)
        return d.strftime("%d/%m/%Y %H:%M")
    except:
        return ""
def _excl_epoch(s) -> float:
    """תאריך → epoch למיון. תומך גם ב-ISO (2026-06-07T03:04:15Z) וגם ב-DD/MM/YYYY [HH:MM[:SS]].
    מחזיר 0 אם לא ניתן לפענח. מבטיח שנכסים חדשים תמיד ממוינים ראשונים גם אם הפורמט משתנה."""
    from datetime import datetime
    s = str(s or "").strip()
    if not s:
        return 0.0
    try:
        return datetime.fromisoformat(s.replace("Z","+00:00")).timestamp()
    except Exception:
        pass
    # גם 12.8.2026 (פורמט ייצוא פיירברי) — תאריך-נקודות החזיר 0 ונפל מסינוני טווח (13/08)
    m = re.match(r"^(\d{1,2})[./](\d{1,2})[./](\d{4})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh, mi, ss = int(m.group(4) or 0), int(m.group(5) or 0), int(m.group(6) or 0)
        try:
            return datetime(y, mo, d, hh, mi, ss).timestamp()
        except Exception:
            return 0.0
    return 0.0

def _is_our_office(o):
    """האם שם המשרד הוא RE/MAX Family (כל הווריאציות)."""
    t = re.sub(r"[\s/\\.\-_'\"׳״]", "", str(o or "").lower())
    rmx = ("remax" in t) or ("רימקס" in t) or ("רמקס" in t)
    fam = ("family" in t) or ("פמילי" in t) or ("פמלי" in t)
    return rmx and fam
def _prop_epoch(row) -> float:
    """תאריך יצירה של נכס מגיליון המשרד → epoch למיון. תומך ב-DD.M.YYYY (18.5.2026),
    DD/MM/YYYY ו-ISO. נכסים חדשים יותר מקבלים ערך גבוה יותר (מיון יורד = החדש ראשון)."""
    from datetime import datetime
    s = str(row.get("תאריך יצירה", "") or row.get("_y2_first_seen", "") or "").strip()
    if not s:
        return 0.0
    m = re.match(r"^(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})(?:[ T](\d{1,2}):(\d{2}))?", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh, mi = (int(m.group(4)), int(m.group(5))) if m.group(4) else (0, 0)
        try:
            return datetime(y, mo, d, hh, mi).timestamp()
        except Exception:
            return 0.0
    return _excl_epoch(s)
def format_buyer_match_reply(summary: str, matches: list) -> str:
    if not matches:
        return ("🔍 לא מצאתי קונים תואמים בשיחות שלך.\n\n"
                "טיפ: שלח 'מחפש קונה' לבד וקבל את 5 הקונים האחרונים שלך.")
    lines = [f"🏠 *מצאתי {len(matches)} קונים תואמים*"]
    if summary: lines.append(f"_{summary}_")
    lines.append("")
    for i, c in enumerate(matches, 1):
        phone = re.sub(r"\D", "", str(c.get("caller_phone","")))
        date_s = _fmt_il_dt(c.get("received_at",""))
        t = re.sub(r"https?://\S+", "", str(c.get("transcript_summary",""))).strip()
        budget = extract_budget_from_transcript(c.get("transcript_summary",""))
        lines.append(f"*{i}.* 📞 {phone}")
        if date_s: lines.append(f"   📅 {date_s}")
        if budget: lines.append(f"   💰 תקציב: {format_price_il(budget)}")
        if t: lines.append(f"   {t}")
        if phone:
            wa = phone if phone.startswith("972") else "972" + phone.lstrip("0")
            lines.append(f"   📲 https://wa.me/{wa}")
        lines.append("")
    return "\n".join(lines)
def handle_buyer_search_request(sender_phone: str, message_text: str):
    try:
        send_text(sender_phone, "🔍 מחפש קונים מתאימים בשיחות שלך... ⏳")
        parsed = parse_buyer_search_query(message_text)
        log.info(f"Parsed buyer search: {parsed}")
        candidates = fetch_calls_for_agent(sender_phone)
        log.info(f"{len(candidates)} ANSWER calls for {sender_phone}")
        if not candidates:
            send_text(sender_phone,
                "🔍 לא מצאתי שיחות שענית להן.\n\n"
                "אם זו טעות — בדוק שמספר הטלפון שלך מופיע בעמודה agent_phone בגיליון.")
            return

        # סינון לפי תקציב — סנן החוצה קונים עם הפרש >30% מהמבוקש
        target_budget = parsed.get("budget")
        if target_budget:
            filtered = []
            for c in candidates:
                cb = extract_budget_from_transcript(c.get("transcript_summary",""))
                if cb is None:
                    # ללא תקציב ידוע — סנן החוצה (כדי לעמוד בדרישה)
                    continue
                diff_pct = abs(cb - target_budget) / target_budget
                if diff_pct <= 0.30:
                    filtered.append(c)
            log.info(f"Budget filter ±30% of {target_budget}: {len(candidates)} → {len(filtered)}")
            candidates = filtered

        keywords = parsed.get("keywords") or []
        if not keywords:
            candidates.sort(key=lambda c: _epoch_from_iso(c.get("received_at","")), reverse=True)
            matches = candidates[:5]
        else:
            scored = []
            for c in candidates:
                t = str(c.get("transcript_summary","")).lower()
                s = sum(1 for k in keywords if str(k).strip().lower() in t)
                if s > 0: scored.append((s, c))
            scored.sort(key=lambda x: (-x[0], -_epoch_from_iso(x[1].get("received_at",""))))
            matches = [c for _, c in scored[:5]]
            if not matches:
                candidates.sort(key=lambda c: _epoch_from_iso(c.get("received_at","")), reverse=True)
                matches = candidates[:5]
        send_text(sender_phone, format_buyer_match_reply(parsed.get("summary_he",""), matches))
    except Exception as e:
        log.error(f"Buyer search error: {e}", exc_info=True)
        send_text(sender_phone, f"❌ שגיאה: {str(e)[:100]}")
def is_buyer_search_query(text: str) -> bool:
    if not text: return False
    t = text.strip()
    if t.startswith("אני "): t = t[4:].strip()
    return bool(re.match(r'^מחפש[ת]?\s+קונה\b', t))

# ══════════════════════════════════════════════════════════════════════════════
# EXCLUSIVITY SEARCH — חיפוש בלעדויות חיצוניות מלשונית "בלעדויות חיצוניות"
# ══════════════════════════════════════════════════════════════════════════════
_external_excl_cache = {"data": None, "ts": 0}

def fetch_external_exclusives() -> list:
    """קרא בלעדויות חיצוניות מ-Apps Script (cache 5 דקות)"""
    if not APPS_SCRIPT_URL or not APPS_SCRIPT_TOKEN:
        log.error("APPS_SCRIPT_URL or APPS_SCRIPT_TOKEN missing in env")
        return []
    if _external_excl_cache["data"] is not None and (time.time() - _external_excl_cache["ts"]) < _src_ttl(EXCL_SOURCE, 300, 60):
        return _external_excl_cache["data"]
    if EXCL_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
        try:
            rows = _sbdb.fetch_excl_rows()
            if rows:
                _external_excl_cache["data"] = rows
                _external_excl_cache["ts"] = time.time()
            return rows
        except Exception as _sbe:
            log.error(f"supabase excl read failed — falling back to sheets: {_sbe}")
    try:
        from urllib.parse import quote
        url = (f"{APPS_SCRIPT_URL}?action=raw&type={quote('בלעדויות חיצוניות')}"
               f"&from=01/01/2020&to=31/12/2099&token={APPS_SCRIPT_TOKEN}")
        r = requests.get(url, timeout=30, allow_redirects=True)
        if r.status_code != 200:
            log.error(f"Apps Script error {r.status_code}: {r.text[:200]}")
            return []
        rows = r.json().get("rows", [])
        _external_excl_cache["data"] = rows
        _external_excl_cache["ts"] = time.time()
        log.info(f"Loaded {len(rows)} external exclusives")
        return rows
    except Exception as e:
        log.error(f"Fetch external exclusives error: {e}")
        return []

def parse_exclusivity_search_query(text: str) -> dict:
    """חלץ פרמטרי חיפוש עבור בלעדויות חיצוניות (זהה ל-parse_search_query אבל פשוט יותר)"""
    cleaned = re.sub(r"^(אני\s+)?(מחפש|מחפשת)\s+בלעדיות?\s*", "", text.strip()).strip()
    if not cleaned:
        return {"query_text": "", "keywords": [], "summary_he": "כל הבלעדויות האחרונות", "budget_max": None, "city": None, "neighborhood": None, "rooms": None}
    prompt = f"""אתה עוזר לסוכן נדל"ן ברימקס שמחפש בלעדויות במאגר.
הסוכן ביקש: "{cleaned}"
{_CITY_NB_MAP_HE}
חלץ JSON בלבד (ללא markdown):
- keywords: רשימת מילות מפתח חשובות בעברית לחיפוש בתיאורי נכסים
- city: עיר מנורמלת לפי הרשימה למעלה, או null — אם ציינו עיר אחת
- cities: רשימת ערים (אם ציינו יותר מעיר אחת) — אחרת null
- neighborhood: שכונה מנורמלת לפי הרשימה למעלה (substring לחיפוש), או null — אם ציינו שכונה אחת
- neighborhoods: רשימת שכונות (אם ציינו יותר משכונה אחת) — אחרת null
- rooms: מספר חדרים (מספר עשרוני) או null
- budget_max: תקציב מקסימלי בש"ח כמספר (לדוגמה "עד 2 מיליון" → 2000000), או null
- property_type: סוג נכס מנורמל, או null. קבוצת "גן" — "דירת גן"/"קרקע"/"קומת קרקע"/"קומה 0"/"קוטג'"/"מיני קוטג'" → "דירת גן". אחרת: "פנטהאוז"/"דירה" וכו'
- summary_he: סיכום קצר בעברית של מה הסוכן מחפש"""
    try:
        r = _claude_post({"model":CLAUDE_MODEL,"max_tokens":500,
                  "messages":[{"role":"user","content":prompt}]}, timeout=15)
        if r.status_code != 200:
            return {"query_text": cleaned, "keywords": cleaned.split(), "summary_he": cleaned, "budget_max": None, "city": None, "neighborhood": None, "rooms": None}
        out = _claude_text(r.json())
        out = re.sub(r"```(?:json)?\s*","",out).strip("` \n")
        m = re.search(r"\{.*\}", out, re.DOTALL)
        if m: out = m.group()
        parsed = json.loads(out)
        parsed["query_text"] = cleaned
        return _enforce_ptype(_enforce_nb_city(parsed), cleaned)
    except Exception as e:
        log.error(f"Exclusivity query parse error: {e}")
        return {"query_text": cleaned, "keywords": cleaned.split(), "summary_he": cleaned, "budget_max": None, "city": None, "neighborhood": None, "rooms": None}

def _parse_price_to_int(p: str):
    """'1,800,000 ₪' → 1800000"""
    if not p: return None
    s = re.sub(r"[^\d.]", "", str(p))
    try:
        return int(float(s)) if s else None
    except:
        return None

def score_exclusivity_match(row: dict, query: dict) -> int:
    """דרג נכס: 0=לא רלוונטי, 100=מושלם"""
    score = 0
    street = (row.get("street","") or "")
    dest = (row.get("dest","") or "")
    desti = (row.get("desti","") or "")
    combined = f"{street} {dest} {desti}".lower()

    # עיר — תמיכה בכמה ערים; אם צוינו ערים, חובה התאמה לאחת מהן
    q_cities = query.get("cities") or []
    if not (isinstance(q_cities, list) and q_cities):
        _qc = (query.get("city") or "").strip()
        q_cities = [_qc] if _qc else []
    q_cities = [str(c).strip() for c in q_cities if str(c).strip()]
    if q_cities:
        hit_city = any((c.lower() in combined) or (c.replace("קרית","קריית").lower() in combined) for c in q_cities)
        if hit_city:
            score += 30
        else:
            return 0

    # שכונה — אם צוינו שכונות, חובה התאמה לאחת מהן (תוצאות רק מהשכונה/ות)
    q_nbs = query.get("neighborhoods") or []
    if not (isinstance(q_nbs, list) and q_nbs):
        _qn = (query.get("neighborhood") or "").strip()
        q_nbs = [_qn] if _qn else []
    q_nbs = [str(n).strip() for n in q_nbs if str(n).strip()]
    if q_nbs:
        if any(n.lower() in combined for n in q_nbs):
            score += 25
        else:
            return 0

    # סוג נכס — סינון קשיח (זיהוי מתוך הטקסט, לשת"פ אין שדה סוג מסודר)
    q_pt = (query.get("property_type") or "").strip()
    if q_pt == "דירת גן":
        # רק ביטויים מפורשים של גן — לא "קרקע" בתוך "תת קרקעית" ולא "גן" בתוך "גני ילדים"
        if not re.search(r"דיר[הת]\s*גן|דירות\s*גן|קומת\s*קרקע|בקרקע|קומה\s*0|קוטג|דו\s*משפח", combined):
            return 0
        score += 20
    elif q_pt in ("פנטהאוז", "גג", "מיני פנטהאוז"):
        if not re.search(r"פנטהאוז|פנטהאוס|גג", combined):
            return 0
        score += 20
    elif q_pt == "קוטג'":
        if "קוטג" not in combined:
            return 0
        score += 20

    # חדרים
    q_rooms = query.get("rooms")
    if q_rooms is not None:
        m = re.search(r"(\d+(?:\.\d+)?)\s*חדרים?", dest)
        if m:
            try:
                r_rooms = float(m.group(1))
                if abs(r_rooms - float(q_rooms)) < 0.6:
                    score += 25
                elif abs(r_rooms - float(q_rooms)) < 1.1:
                    score += 10
                else:
                    return 0
            except: pass

    # תקציב
    q_bmax = query.get("budget_max")
    if q_bmax:
        r_price = _parse_price_to_int(row.get("price",""))
        if r_price:
            if r_price > q_bmax * 1.15:
                return 0
            diff_pct = abs(r_price - q_bmax) / q_bmax
            if diff_pct < 0.05: score += 20
            elif diff_pct < 0.15: score += 12
            else: score += 5

    # מילות מפתח
    keywords = query.get("keywords") or []
    if keywords:
        kw_hits = sum(1 for kw in keywords if str(kw).strip().lower() in combined and len(str(kw).strip()) > 1)
        score += min(kw_hits * 5, 25)

    return score

def format_exclusivity_match_reply(query: dict, matches: list) -> str:
    if not matches:
        return ("🔍 לא מצאתי בלעדויות תואמות במאגר.\n\n"
                "נסה לחפש עם פחות פרטים, או \"מחפש בלעדיות\" לבד לקבלת הבלעדויות האחרונות.")
    summary = query.get("summary_he","")
    lines = [f"🏠 *מצאתי {len(matches)} בלעדויות תואמות*"]
    if summary: lines.append(f"_{summary}_")
    lines.append("")
    for i, m in enumerate(matches, 1):
        street = (m.get("street","") or "").strip()
        dest = (m.get("dest","") or "").strip()
        desti = (m.get("desti","") or "").strip()
        price = (m.get("price","") or "").strip()
        office = (m.get("office","") or "").strip()
        link = (m.get("link","") or "").strip()
        received = (m.get("received_at","") or "").strip()

        lines.append(f"*{i}.* 📍 {street}")
        if dest: lines.append(f"   🏘 {dest}")
        if price: lines.append(f"   💰 {price}")
        if office: lines.append(f"   🏢 {office}")
        if received: lines.append(f"   📅 {received[:10]}")
        if desti: lines.append(f"   📝 {desti}")
        if link: lines.append(f"   🔗 {link}")
        lines.append("")
    return "\n".join(lines)

def handle_exclusivity_search_request(sender_phone: str, message_text: str):
    try:
        send_text(sender_phone, "🔍 מחפש בלעדויות מתאימות במאגר... ⏳")
        parsed = parse_exclusivity_search_query(message_text)
        log.info(f"Parsed exclusivity search: {parsed}")
        all_rows = fetch_external_exclusives()
        if not all_rows:
            send_text(sender_phone, "🔍 אין כרגע בלעדויות במאגר. בדוק שה-MailParser → Sheets פעיל.")
            return

        # אם אין קריטריונים — החזר את 5 האחרונות
        if not (parsed.get("city") or parsed.get("cities") or parsed.get("neighborhood") or parsed.get("neighborhoods") or parsed.get("rooms") or parsed.get("budget_max") or parsed.get("keywords") or parsed.get("property_type")):
            all_rows.sort(key=lambda r: _excl_epoch(r.get("received_at","")), reverse=True)
            matches = all_rows[:5]
        else:
            scored = [(score_exclusivity_match(r, parsed), r) for r in all_rows]
            scored = [(s, r) for s, r in scored if s > 0]
            scored.sort(key=lambda x: (-x[0], -_excl_epoch(x[1].get("received_at",""))))
            matches = [r for _, r in scored[:5]]

        send_text(sender_phone, format_exclusivity_match_reply(parsed, matches))
    except Exception as e:
        log.error(f"Exclusivity search error: {e}", exc_info=True)
        send_text(sender_phone, f"❌ שגיאה: {str(e)[:100]}")

def is_exclusivity_search_query(text: str) -> bool:
    if not text: return False
    t = text.strip()
    if t.startswith("אני "): t = t[4:].strip()
    return bool(re.match(r'^מחפש[ת]?\s+בלעדיות?\b', t))
# ══════════════════════════════════════════════════════════════════════════════
# WEBHOOK
# ══════════════════════════════════════════════════════════════════════════════
@app.route("/webhook", methods=["GET", "POST"])
def webhook():
    if request.method == "GET":
        return jsonify({"status": "ok", "message": "RE/MAX Bot Webhook Active"}), 200
    # 360dialog (Cloud API) — חלון 24ש' + סטטוסי מסירה. לא מפעיל את הבוט הנכנס (עדיין מושבת).
    _b = request.get_json(silent=True) or {}
    if isinstance(_b, dict) and (_b.get("object") == "whatsapp_business_account" or "entry" in _b):
        try: _d360_webhook(_b)
        except Exception as e: log.error(f"360 webhook error: {e}")
        return jsonify({"ok": True})
    # הבוט הנכנס בוואטסאפ (חיפוש דירה/קונה/בלעדיות + מצגת PDF) הושבת לבקשת המשתמש —
    # Maytapi משמש ליציאה בלבד (תמלול שיחה + חתימות). מתעלמים מכל הודעה נכנסת.
    return jsonify({"ok": True, "message": "inbound disabled"})
    try:
        body = request.get_json(force=True)
        log.info(f"Webhook: {json.dumps(body)[:300]}")
        if body.get("type") in ("ack", "status", "notify", "error"):
            return jsonify({"ok": True})
        msg  = body.get("message", {})
        user_obj = body.get("user") if isinstance(body.get("user"), dict) else {}
        user_phone = user_obj.get("phone", "")
        conversation = body.get("conversation", "")
        if "@lid" in conversation and user_phone:
            from_number = user_phone
        else:
            from_number = (conversation
                           or user_phone
                           or msg.get("from_number", "")
                           or body.get("from", ""))
        if not from_number:
            return jsonify({"ok": True})
        msg_type = msg.get("type", "")
        text     = msg.get("text", "") or msg.get("caption", "") or ""
        media    = msg.get("url", "") or msg.get("media_url", "")
        # ── טריגר חיפוש קונה — "מחפש קונה" / "מחפשת קונה" ──────────────
        if msg_type == "text" and is_buyer_search_query(text):
            threading.Thread(
                target=handle_buyer_search_request,
                args=[from_number, text],
                daemon=True
            ).start()
            return jsonify({"ok": True})

        # ── טריגר חיפוש בלעדויות — "מחפש בלעדיות" / "מחפשת בלעדיות" ─────
        if msg_type == "text" and is_exclusivity_search_query(text):
            threading.Thread(
                target=handle_exclusivity_search_request,
                args=[from_number, text],
                daemon=True
            ).start()
            return jsonify({"ok": True})
        # ── טריגר חיפוש דירה ──
        if msg_type == "text" and is_search_query(text):
            threading.Thread(
                target=handle_search_request,
                args=[from_number, text],
                daemon=True
            ).start()
            return jsonify({"ok": True})
        # ── טריגר מצגת ──
        if msg_type == "text" and TRIGGER_WORD in text:
            body_text = text.replace(TRIGGER_WORD, "").strip()
            sessions[from_number] = {
                "text": body_text,
                "images": [],
                "timer": None,
            }
            send_text(from_number,
                f"✅ קיבלתי! עכשיו שלח את תמונות הנכס (עד 4).\n"
                f"אחרי התמונות — אחפש עסקאות ומידע על השכונה ואשלח מצגת תוך ~90 שניות.")
            return jsonify({"ok": True})
        if from_number in sessions and msg_type in ("image", "media"):
            sessions[from_number]["images"].append({
                "url": media,
                "data": msg.get("data"),
            })
            count = len(sessions[from_number]["images"])
            send_text(from_number, f"📸 קיבלתי תמונה {count}/4")
            if count >= 4:
                threading.Thread(target=process_session, args=[from_number], daemon=True).start()
            else:
                schedule_processing(from_number)
            return jsonify({"ok": True})
        if from_number in sessions and msg_type == "text" and text:
            sessions[from_number]["text"] += "\n" + text
            schedule_processing(from_number)
            return jsonify({"ok": True})
    except Exception as e:
        log.error(f"Webhook error: {e}", exc_info=True)
    return jsonify({"ok": True})
@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "trigger": TRIGGER_WORD})
@app.route("/", methods=["GET"])
def index():
    return "RE/MAX Bot 🏠 — Running"
# ══════════════════════════════════════════════════════════════════════════════
# FAMILY BOT — WEB APP LAYER  (אפליקציית web, ללא תלות בוואטסאפ)
# ══════════════════════════════════════════════════════════════════════════════
import secrets as _secrets
from flask import send_file, Response, redirect

# --- Twilio + admin config (env vars) ---
TWILIO_SID   = os.environ.get("TWILIO_SID", "")
TWILIO_AUTH  = os.environ.get("TWILIO_AUTH", "")
TWILIO_FROM  = os.environ.get("TWILIO_FROM", "")           # +972... או MG... (Messaging Service)
# ── ספק SMS חלופי: Maskyoo / sms.deals (חיסכון בעלויות Twilio) ──
SMS_DEALS_TOKEN  = os.environ.get("SMS_DEALS_TOKEN", "").strip()
SMS_DEALS_SENDER = os.environ.get("SMS_DEALS_SENDER", "").strip()
SMS_DEALS_URL    = (os.environ.get("SMS_DEALS_URL", "") or "https://sms.deals/api/ws.php").strip()
# מנהלים קבועים (מוגדרים לפי מספר טלפון) — בנוסף למשתנה הסביבה ADMIN_PHONES אם קיים
_DEFAULT_ADMIN_PHONES = [
    "0546000808",  # אודי שמול
    "0544448065",  # מתן ביטון
    "0525640615",  # אוריין שמול
]
ADMIN_PHONES = _DEFAULT_ADMIN_PHONES + [p.strip() for p in os.environ.get("ADMIN_PHONES", "").split(",") if p.strip()]

# קודי כניסה קבועים שעוקפים את ה-SMS (Twilio) — { 9 ספרות אחרונות של הטלפון: קוד }
# לשימוש אישי בלבד. מי שמכניס מספר+קוד תואמים נכנס בלי SMS.
# קוד כניסה קבוע בוטל (בקשת אייל 13/07) — כולם נכנסים עם קוד SMS. אייל מזוהה כ-admin
# דרך DEV_PHONES ב-web_role_for, כך שאין נעילה. להוסיף חזרה: {"<last9>": "<code>"}.
# חשבון ביקורת App Store: 0501234567 + קוד קבוע — הבודקים של אפל לא מקבלים SMS ישראלי.
# מקבל role=agent בלבד (לא admin — ראה api_auth_verify). להסרה אחרי האישור: לרוקן ל-{}.
# 20/10 (אייל: "לכבות עכשיו") — כבוי: האפליקציה אושרה ב-Unlisted, והקוד הקבוע פותח כניסת סוכן לכל מי שמכיר אותו.
# להחזרה לפני הגשת גרסה לאפל: env APPLE_REVIEW_LOGIN=1 ב-Render. כשכבוי — גם סשן קיים של המספר נחסם (_review_blocked).
_REVIEW_PHONE = "501234567"
_BYPASS_LOGINS = {_REVIEW_PHONE: "1905"} if os.environ.get("APPLE_REVIEW_LOGIN") == "1" else {}

def _review_blocked(phone):
    return _last9(phone or "") == _REVIEW_PHONE and _REVIEW_PHONE not in _BYPASS_LOGINS

# --- in-memory OTP + sessions ---
_otp_store = {}     # last9 -> {"code","exp","tries"}
_web_sessions = {}  # token -> {"phone","role","name","exp"}
_OTP_TTL  = 300
_SESS_TTL = 6 * 3600

# ── טוקן חתום (stateless) ששורד רסטארט/cold-start של Render ──────────────────────
import hmac as _hmac, hashlib as _hashlib
_SESSION_SECRET = (os.environ.get("SESSION_SECRET") or os.environ.get("APPS_SCRIPT_TOKEN")
                   or "fb-static-session-secret-v1").encode()
def _b64u(b): return base64.urlsafe_b64encode(b).decode().rstrip("=")
def _b64u_dec(s):
    s = str(s) + "=" * (-len(str(s)) % 4)
    return base64.urlsafe_b64decode(s.encode())
def _mint_token(phone, ttl=_SESS_TTL):
    """טוקן חתום: טלפון + תוקף, חתום ב-HMAC. תקף גם אחרי שהשרת התעורר מחדש."""
    exp = int(time.time() + ttl)
    data = _b64u(json.dumps({"p": _last9(phone), "e": exp}).encode())
    sig = _b64u(_hmac.new(_SESSION_SECRET, data.encode(), _hashlib.sha256).digest())
    return data + "." + sig
def _verify_token(tok):
    """מאמת חתימה+תוקף ומחזיר את הטלפון, או None."""
    try:
        data, sig = str(tok).split(".", 1)
        good = _b64u(_hmac.new(_SESSION_SECRET, data.encode(), _hashlib.sha256).digest())
        if not _hmac.compare_digest(sig, good): return None
        obj = json.loads(_b64u_dec(data))
        if int(obj.get("e", 0)) < time.time(): return None
        if obj.get("k"): return None   # [ביקורת 21/10] טוקן CRM (k=crm) אינו סשן של האפליקציה
        return _last9(str(obj.get("p", "")))
    except Exception:
        return None
_CRM_TTL = 12 * 3600
def _mint_crm_token(phone, email, ttl=_CRM_TTL):
    """[CRM-ACCESS 21/10] טוקן ל-CRM ולוח הבקרה — נוצר רק בכניסה עם Google (k=crm + המייל).
    חתום באותו סוד, ולכן עובד גם באפי כאותו אדם; טוקן רגיל של אפי לא נחשב טוקן CRM."""
    exp = int(time.time() + ttl)
    data = _b64u(json.dumps({"p": _last9(phone), "e": exp, "k": "crm", "m": str(email or "").strip().lower()}).encode())
    sig = _b64u(_hmac.new(_SESSION_SECRET, data.encode(), _hashlib.sha256).digest())
    return data + "." + sig

def _verify_crm_token(tok):
    """(טלפון, מייל) לטוקן CRM תקף, אחרת None."""
    try:
        data, sig = str(tok).split(".", 1)
        good = _b64u(_hmac.new(_SESSION_SECRET, data.encode(), _hashlib.sha256).digest())
        if not _hmac.compare_digest(sig, good): return None
        obj = json.loads(_b64u_dec(data))
        if obj.get("k") != "crm" or int(obj.get("e", 0)) < time.time() or not obj.get("m"): return None
        return _last9(str(obj.get("p", ""))), str(obj.get("m"))
    except Exception:
        return None

def _session_from_phone(phone):
    """בונה מחדש סשן מהטלפון בלבד (לשחזור אחרי רסטארט) — זהה לכניסה רגילה."""
    phone = _last9(phone)
    scope, drole = _resolve_roles(phone)
    if not scope: scope = "agent"
    if _is_dev(phone): scope = "admin"; drole = "developer"
    name = _login_name(phone, scope, drole)
    sess = {"phone": phone, "role": scope, "drole": drole, "name": name, "exp": time.time() + _SESS_TTL}
    if _is_dev(phone): sess["dev"] = True
    _cc = _coordinators_all()
    if scope == "coordinator" and phone in _cc:
        sess["agents"] = list(_cc[phone]["agents"])
        sess["agent_names"] = list(_cc[phone]["names"])
    return sess

def _last9(s):
    d = re.sub(r"\D", "", str(s or ""))
    return d[-9:]

def _to_e164(last9):
    return "+972" + last9

def _wa_phone(p):
    d = re.sub(r"\D", "", str(p or ""))
    if not d: return ""
    return d if d.startswith("972") else "972" + d.lstrip("0")

def _il_phone(p):
    """מחזיר (תצוגה מקומית 05X..., קישור חיוג +972...)"""
    d = re.sub(r"\D", "", str(p or ""))
    if not d: return ("", "")
    if d.startswith("972"): d = d[3:]
    d = d.lstrip("0")
    return ("0" + d, "+972" + d)

def _norm_name(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()

def _name_key(s):
    """מפתח השוואה גמיש לשמות — מתעלם מרווחים, יוד/וו כפול, גרשיים ואותיות סופיות.
    משמש *רק* להתאמה (לא לתצוגה), כדי שסוכן יזוהה גם אם נכתב מעט אחר בלשוניות שונות."""
    t = re.sub(r"[֑-ׇ]", "", str(s or ""))   # הסר ניקוד/דגש
    t = re.sub(r"[\s'\"`׳״’.\-_,()\[\]]", "", t)
    for _a, _b in (("ך", "כ"), ("ם", "מ"), ("ן", "נ"), ("ף", "פ"), ("ץ", "צ")):
        t = t.replace(_a, _b)
    return t.replace("יי", "י").replace("וו", "ו")

# ── קונפיג מרכזי + זיהוי מפתח (קונסולת ניהול) ──────────────────────────────────
import json as _json
_DEV_PHONES_RAW = ["0505709865"]  # אייל שמול (מפתח)
DEV_PHONES = set(_last9(p) for p in _DEV_PHONES_RAW
                 + [x.strip() for x in os.environ.get("DEV_PHONES", "").split(",") if x.strip()])
def _is_dev(phone):
    return _last9(phone) in DEV_PHONES

_LAST_GOOD_CONFIG = None   # קונפיג תקין אחרון — מגן מפני דריסה כש-getconfig נכשל זמנית
_CFG_DEGRADED = [False]    # [02/11] קריאת Supabase נכשלה בלי קונפיג תקין בזיכרון — שמירה חסומה

def _load_config():
    """קונפיג מערכת (dict) מטאב 'config' ב-Apps Script. מטמון 60ש'.
    קריטי: אם getconfig נכשל/לא-ok — לא שומרים {} במטמון (זה גרם בעבר לדריסת הקונפיג
    ומחיקת סוכנים), אלא מחזירים את הקונפיג התקין האחרון כך שכתיבה הבאה לא תמחק נתונים."""
    global _LAST_GOOD_CONFIG
    c = _cache_get("app_config", 60)
    if c is not None: return c
    with _sf_lock("app_config"):
        c = _cache_get("app_config", 60)
        if c is not None: return c
        # מסלול Supabase — קונפיג משורות office_config (מהיר, בלי גוגל)
        # 🐞 02/11: אין נפילה לגיליון — הוא קפוא מאוגוסט, ושמירה אחרי קריאה ממנו החזירה את
        # הקונפיג הישן ל-Supabase ומחקה כל מפתח חדש (פגישות, מושהים, בקשות ביקורת).
        # כשל = הקונפיג התקין האחרון; בלי כזה (מיד בעלייה) = ריק + מצב פגוע שחוסם שמירה.
        if CONFIG_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
            try:
                cfg = _sbdb.fetch_config()
                if isinstance(cfg, dict) and cfg:
                    _LAST_GOOD_CONFIG = cfg
                    _CFG_DEGRADED[0] = False
                    _cache_put("app_config", cfg)
                    return cfg
                log.error("supabase config read returned empty — not falling back to sheets")
            except Exception as _sbe:
                log.error(f"supabase config read failed — not falling back to sheets: {_sbe}")
            if isinstance(_LAST_GOOD_CONFIG, dict) and _LAST_GOOD_CONFIG:
                return _LAST_GOOD_CONFIG
            _CFG_DEGRADED[0] = True
            return {}
        j = None
        try:
            j = _buyers_apps_post("getconfig", {})
        except Exception:
            j = None
        if j and j.get("ok"):
            raw = (j.get("config") or "").strip()
            cfg = None
            if raw:
                try: cfg = _json.loads(raw)
                except Exception: cfg = None
            else:
                cfg = {}
            if isinstance(cfg, dict):
                _LAST_GOOD_CONFIG = cfg
                _cache_put("app_config", cfg)
                return cfg
        # נכשל/לא תקין — לא מאחסנים {} (כדי לנסות שוב בפעם הבאה), נופלים לקונפיג התקין האחרון
        if isinstance(_LAST_GOOD_CONFIG, dict):
            return _LAST_GOOD_CONFIG
        return {}

_CFG_BACKUP_MUTE_UNTIL = 0.0   # מנתק-זרם לגיבוי-הגיליון: אחרי כשל ממתינים 15 דק' (13/08)

def _config_shrunk(prev, cfg, changed):
    """[02/11] כיווץ חריג במפתח גדול (מילון/רשימה עם 20+ פריטים שנשאר עם פחות מחצי, או מפתח
    כזה שנמחק) = כמעט תמיד קונפיג ישן או חלקי, לא פעולת משתמש — מחיקת פגישה מורידה אחת.
    מחזיר תיאור ('nbStatus 200→70') או ''."""
    for k in changed:
        a = (prev or {}).get(k)
        if not isinstance(a, (dict, list)) or len(a) < 20:
            continue
        b = cfg.get(k)
        n = len(b) if isinstance(b, (dict, list)) else 0
        if n * 2 < len(a):
            return f"{k} {len(a)}→{n}"
    return ""

def _save_config(cfg):
    """כתיבת הקונפיג חזרה ל-Apps Script. מעדכן מטמון בהצלחה.
    הגנה: לא כותבים קונפיג שמרוקן את הסוכנים+תפקידים אם קודם היו כאלה (מונע מחיקה בטעות)."""
    global _LAST_GOOD_CONFIG, _CFG_BACKUP_MUTE_UNTIL
    if not isinstance(cfg, dict):
        return False
    if isinstance(_LAST_GOOD_CONFIG, dict) and (_LAST_GOOD_CONFIG.get("agents") or _LAST_GOOD_CONFIG.get("roles")):
        if not (cfg.get("agents") or cfg.get("roles")):
            log.error("save_config refused: would wipe agents/roles (likely stale/empty config)")
            return False
    # מסלול Supabase — כותבים רק את המפתחות שהשתנו (שמירה אטומית פר-מפתח,
    # במקום דריסת הבלוב כולו). הגיליון מתעדכן במקביל דרך ה-hook ב-Apps Script.
    if CONFIG_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
        if _CFG_DEGRADED[0]:
            log.error("save_config refused: config read from Supabase failed — not writing a partial config")
            return False
        try:
            prev = _LAST_GOOD_CONFIG if isinstance(_LAST_GOOD_CONFIG, dict) else None
            if prev is None:
                # שמירה ראשונה אחרי אתחול: בלי prev נכתבים *כל* המפתחות — אם הטעינה
                # שביד הייתה ישנה (בזמן דפלוי) זה דורס שינויים טריים (כמו שחזור סוכן).
                # לכן משווים מול קריאה טרייה מהמקור וכותבים רק מה שבאמת השתנה.
                try:
                    prev = _sbdb.fetch_config() or {}
                except Exception:
                    prev = {}
            changed = [k for k in cfg if _json.dumps(cfg.get(k), sort_keys=True, ensure_ascii=False)
                       != _json.dumps(prev.get(k), sort_keys=True, ensure_ascii=False)]
            _shr = _config_shrunk(prev, cfg, changed)
            if _shr:
                log.error(f"save_config refused: abnormal shrink {_shr} — not writing")
                return False
            for k in changed:
                _sbdb.save_config_key(k, cfg[k])
            _LAST_GOOD_CONFIG = cfg
            _cache_put("app_config", cfg)
            _cache_clear("alias_key_map")
            # שכפול לגיליון — אם נכשל, הסנכרון גיליון→Supabase עלול להחזיר מצב ישן; חייבים לוג.
            # 13/08: מנתק-זרם — Apps Script קורס הציף עשרות כשלים בשעה (ניסיון פר-כתיבה);
            # אחרי כשל משתיקים ניסיונות ל-15 דק'. בריא = lockstep מלא כמו תמיד (בטוח מול
            # סנכרון-ההחייאה); הכתיבה הבאה אחרי החלון מגבה את הקונפיג המלא העדכני.
            # 10/09: CONFIG_SHEET_BACKUP=0 מכבה את השכפול לגיליון — הקונפיג חי ב-Supabase, סנכרון
            # ההחייאה גיליון→Supabase כבוי מ-24/08, וה-Apps Script מחזיר תשובה לא-JSON בכל עלייה.
            if CONFIG_SHEET_BACKUP and time.time() >= _CFG_BACKUP_MUTE_UNTIL:
                try:
                    _bj = _buyers_apps_post("setconfig", {"config": _json.dumps(cfg, ensure_ascii=False)})
                    if _bj and _bj.get("ok"):
                        _CFG_BACKUP_MUTE_UNTIL = 0.0
                    else:
                        _CFG_BACKUP_MUTE_UNTIL = time.time() + 900
                        log.error(f"config sheet backup failed (muting retries 15m; sync may resurrect stale state): {str(_bj)[:200]}")
                except Exception as _be:
                    _CFG_BACKUP_MUTE_UNTIL = time.time() + 900
                    log.error(f"config sheet backup exception (muting retries 15m): {_be}")
            return True
        except Exception as _sbe:
            # 🐞 02/11: בלי נפילה ל-setconfig — ה-Apps Script מפצל את הבלוב ל-office_config ומוחק
            # כל מפתח שאין בו; בלוב שנבנה מקריאה חלקית מוחק נתונים אמיתיים.
            log.error(f"supabase config save failed — not falling back to sheets: {_sbe}")
            return False
    try:
        j = _buyers_apps_post("setconfig", {"config": _json.dumps(cfg, ensure_ascii=False)})
        ok = bool(j and j.get("ok"))
        if ok:
            _LAST_GOOD_CONFIG = cfg
            _cache_put("app_config", cfg)
            _cache_clear("alias_key_map")
        return ok
    except Exception:
        return False

# ── שינוי קונפיג בטוח (RMW) — מונע דריסת סוכן מוזמן ──────────────────────────────
# הבאג: כל שינוי לרשימת האנשים עשה _load_config()→שינוי→_save_config() בלי נעילה,
# ו-_mark_joined רץ ב-thread רקע בכל כניסה ועושה בדיוק את זה. סוכן שהוזמן נדרס כש-
# thread רקע קרא קונפיג-רגע-לפני ושמר אותו בחזרה. תיקון: נעילה גלובלית + קריאה
# טרייה מהמקור בתוך הנעילה + מוטציה על עותק (כדי שה-diff של _save_config במצב
# Supabase יזהה שינוי ויכתוב לדיסק — מוטציה במקום על אותו object נבלעה).
_cfg_mut_lock = _threading.Lock()
def _config_mutate(fn):
    """RMW אטומי של הקונפיג. fn(cfg) משנה את cfg במקום (ויכול להחזיר ערך).
    מחזיר (ok, ערך-שהוחזר-מ-fn). שתי כתיבות בו-זמנית מסתדרות בתור, כל אחת רואה
    את תוצאת קודמתה."""
    import copy as _copy
    with _cfg_mut_lock:
        _cache_clear("app_config")          # כפה קריאה טרייה מהמקור (לא מהקאש)
        base = _load_config()               # base נשמר כ-_LAST_GOOD_CONFIG (טרי)
        cfg = _copy.deepcopy(base)          # מוטציה על עותק → ה-diff יזהה שינוי אמיתי
        res = fn(cfg)
        ok = _save_config(cfg)
        return ok, res

def _suspended_set():
    """קבוצת טלפונים (9 ספרות) של סוכנים מושהים — חוסם SMS וכניסה (חיסכון בטווילו)."""
    try:
        return set(_last9(p) for p in (_load_config().get("suspended") or []) if p)
    except Exception:
        return set()
def _is_suspended(last9):
    return _last9(last9) in _suspended_set()

def _alias_key_map():
    """name_key(שם או כינוי) -> name_key קנוני של הסוכן. מאפשר זיהוי גם באיות חלופי."""
    c = _cache_get("alias_key_map", 60)
    if c is not None: return c
    m = {}
    for ag in (_load_config().get("agents") or []):
        ck = _name_key(ag.get("name", ""))
        if not ck: continue
        m[ck] = ck
        for al in (ag.get("aliases") or []):
            ak = _name_key(al)
            if ak: m[ak] = ck
    _cache_put("alias_key_map", m)
    return m

def _alias_name_map():
    """name_key(שם/כינוי) -> השם הקנוני המלא של הסוכן (בן → בן קדוש)."""
    c = _cache_get("alias_name_map", 60)
    if c is not None: return c
    m = {}
    for ag in (_load_config().get("agents") or []):
        nm = (ag.get("name", "") or "").strip()
        ck = _name_key(nm)
        if not ck: continue
        m[ck] = nm
        for al in (ag.get("aliases") or []):
            ak = _name_key(al)
            if ak: m[ak] = nm
    _cache_put("alias_name_map", m)
    return m

def _canon_agent_name(name):
    """השם הקנוני המלא לתצוגה — ממפה כינוי (בן) לשם מלא (בן קדוש); אחרת מחזיר כמו שהוא."""
    nm = (name or "").strip()
    return _alias_name_map().get(_name_key(nm), nm) if nm else nm

def _canon_key(name):
    """מפתח התאמה קנוני: name_key אחרי מיפוי כינויים (אם הוגדרו בקונפיג)."""
    k = _name_key(name)
    return _alias_key_map().get(k, k)

# ── תפקידים (6) → היקף נתונים + טאבים. קונפיג ריק = התנהגות נוכחית מדויקת. ──────
_ROLE_SCOPE = {"developer": "admin", "manager": "admin", "accountant": "admin",
               "secretary": "admin", "coordinator": "coordinator", "agent": "agent"}
_ALL_TABS = ["calls", "buyers", "sigs", "props", "excl", "newborn", "report", "activity"]

def _name_for_phone(last9):
    return (web_phone_name_map().get(last9) or web_contacts_phone_name().get(last9)
            or _config_agent_phones().get(last9) or "")

_GENERIC_NAMES = ("מנהל", "סוכן", "")
_DN_UNRESOLVED_LOGGED = set()
def _display_name_for(name, phone):
    """[USAGE 30/09] שם לתצוגה ביומנים. מי שמוגדר 'מנהל' בניהול מקבל בכניסה את השם הגנרי 'מנהל'
    (_login_name — במכוון, צפייה כמשרד), ולכן ביומן השימוש 5 טלפונים שונים התמזגו לשורה אחת
    ('מתן ביטון לא מופיע' — אייל). כאן: שם גנרי → השם האמיתי לפי הטלפון; בלי שם ידוע → גנרי + 4 ספרות.
    חשבון הביקורת (בדיקות המהירות שלי) מסומן במפורש."""
    nm = str(name or "").strip()
    # 05/10: שם בלי אף אות עברית ("eyal-shmul" מכניסת Google/Apple) → השם האמיתי לפי הטלפון, אם ידוע
    if nm and nm not in _GENERIC_NAMES and not re.search(r"[\u0590-\u05FF]", nm):
        # 08/10: שם הכניסה מ-Google ("eyal-shmul") יושב ראשון במפה — מעדיפים שם עם עברית מכל המקורות
        l9, cands = _last9(phone or ""), []
        if l9:
            for _src in (lambda: web_phone_name_map(), lambda: web_contacts_phone_name(), lambda: _config_agent_phones()):
                try:
                    cands.append(str(_src().get(l9) or "").strip())
                except Exception:
                    pass
            try:
                cands.append(str(_name_for_phone(l9) or "").strip())
            except Exception:
                pass
            try:   # [CRM 20/10] טבלת הצוות (מקור אנשי הקשר) — ישירות לפי הטלפון, גם כשמקור אחר נכשל
                cands.extend(str(r[0] or "").strip() for r in (_contacts_rows() or []) if len(r) > 1 and _last9(r[1]) == l9)
            except Exception:
                pass
        real = next((x for x in cands if re.search(r"[\u0590-\u05FF]", x)), "")
        if not real:   # [04/11 'eyal-shmul' \u05D1\u05DB\u05E8\u05D8\u05D9\u05E1 \u05D4\u05D7\u05D9\u05E4\u05D5\u05E9\u05D9\u05DD] \u05D1\u05DC\u05D9 \u05E9\u05DD \u05E2\u05D1\u05E8\u05D9 \u05DC\u05E4\u05D9 \u05D4\u05D8\u05DC\u05E4\u05D5\u05DF \u2014 \u05DC\u05E4\u05D9 \u05D4\u05DE\u05D9\u05D9\u05DC \u05D1\u05D8\u05D1\u05DC\u05EA \u05D4\u05E6\u05D5\u05D5\u05EA
            key = re.sub(r"[^a-z0-9]", "", nm.lower())
            try:
                for r in (_contacts_rows() or []):
                    loc = re.sub(r"[^a-z0-9]", "", str(r[4] if len(r) > 4 else "").lower().split("@")[0])
                    if key and loc == key and re.search(r"[\u0590-\u05FF]", str(r[0] or "")):
                        real = str(r[0]).strip()
                        break
            except Exception:
                pass
        real = real or next((x for x in cands if x), "")
        # 12/11: בלי טלפון = פעולת מערכת (SMS, Fireberry, Claude) — אין מה לתרגם, בלי שורת אזהרה
        if l9 and not re.search(r"[\u0590-\u05FF]", real or nm) and nm not in _DN_UNRESOLVED_LOGGED:
            # 04/11 אבחון: באוויר 'eyal-shmul' לא מתורגם למרות שבבדיקה מקומית כן — שורה אחת לשם בכל עלייה
            _DN_UNRESOLVED_LOGGED.add(nm)
            try:
                _rows = _contacts_rows() or []
                _emails = sum(1 for r in _rows if len(r) > 4 and "@" in str(r[4]))
                _err = ""
            except Exception as _e:
                _rows, _emails, _err = [], 0, repr(_e)[:120]
            log.warning(f"display name unresolved: {nm!r} phone={l9!r} cands={cands!r} contacts={len(_rows)} "
                        f"emails={_emails} src={_contacts_source()!r} err={_err}")
        return real or nm
    if nm not in _GENERIC_NAMES:
        return nm
    l9 = _last9(phone or "")
    if not l9:
        return nm
    if l9 == _REVIEW_PHONE:
        return "חשבון בדיקה"
    try:
        real = str(_name_for_phone(l9) or "").strip()
    except Exception:
        real = ""
    if real and real not in _GENERIC_NAMES:
        # [04/11 באוויר] פעימות של מנהל נשמרות בשם 'מנהל', ולפי הטלפון חוזר ראשון שם הכניסה מ-Google
        # ('eyal-shmul') — שם בלי עברית עובר לתרגום של הענף למעלה (שם עברי לפי הטלפון / לפי המייל)
        if not re.search(r"[֐-׿]", real):
            return _display_name_for(real, l9)
        return _full_team_name(real)
    return (nm or "משתמש") + " · " + l9[-4:]

def _full_team_name(nm):
    """[02/11 'אוצר 1' לצד 'אוצר בן חמו 6'] שם כניסה של מילה אחת → השם המלא מטבלת הצוות,
    רק כשיש בדיוק חבר צוות אחד ששמו הפרטי כזה."""
    nm = str(nm or "").strip()
    if not nm or " " in nm:
        return nm
    try:
        full = {str(r[0] or "").strip() for r in (_contacts_rows() or []) if r and str(r[0] or "").strip()}
    except Exception:
        return nm
    hits = [f for f in full if f.split()[0] == nm and " " in f]
    return hits[0] if len(hits) == 1 else nm

def _resolve_roles(last9):
    """מחזיר (scope_role, display_role). scope ל-data (admin/coordinator/agent), display ל-UI/טאבים.
    אם אין תפקיד בקונפיג — נופל בדיוק להתנהגות הקיימת (web_role_for)."""
    disp = (_load_config().get("roles") or {}).get(last9)
    if disp in _ROLE_SCOPE:
        return _ROLE_SCOPE[disp], disp
    base = web_role_for(last9) or "agent"
    return base, {"admin": "manager", "coordinator": "coordinator", "agent": "agent"}.get(base, "agent")

def _tabs_for_role(drole):
    """רשימת הטאבים הגלויים לתפקיד. ללא הגדרה בקונפיג = כל הטאבים (אפס שינוי)."""
    perms = (_load_config().get("rolePerms") or {}).get(drole)
    if perms and isinstance(perms.get("tabs"), list):
        return [t for t in perms["tabs"] if t in _ALL_TABS]
    return list(_ALL_TABS)

def _login_name(phone, scope, drole):
    _cc = _coordinators_all()
    if drole == "coordinator" and phone in _cc:
        return _cc[phone]["name"]
    if scope == "admin" and drole in ("manager", "developer"):
        return "מנהל"
    return (web_contacts_phone_name().get(phone) or web_phone_name_map().get(phone)
            or _config_agent_phones().get(phone) or ("מנהל" if scope == "admin" else "סוכן"))

def _team_for(name):
    """צוות הסוכן: (phones:set, keys:set) של כל החברים כולל עצמו. None אם אין צוות.
    אדיטיבי והדדי — מאחד את כל הצוותים שהסוכן חבר בהם (לא רק הראשון),
    כך שאם סוכן מופיע בכמה צוותים הוא מקושר לכולם וכל החברים רואים זה את זה."""
    ck = _canon_key(name)
    if not ck: return None
    phones = set(); keys = set(); found = False
    for grp in (_load_config().get("teams") or []):
        if not isinstance(grp, list): continue
        gkeys = set(_canon_key(m) for m in grp if m)
        if ck in gkeys:
            found = True
            for m in grp:
                k = _canon_key(m)
                if k: keys.add(k)
                for ph in _phones_for_name(m):
                    if ph: phones.add(ph)
    keys.discard("")
    return (phones, keys) if found else None

def _row_owned(row, keys, phones):
    """האם שורת נכס שייכת לאחד מחברי הצוות (שם קנוני או טלפון).
    11/09: בשורות יד2 "טלפון 1" הוא טלפון איש-הקשר של המודעה (לא בהכרח הסוכן) — מודעה של
    אוריין שמול עם טלפון משפחתי הופיעה ב'שלי' של אייל. בשורות יד2 השם הוא המקור היחיד."""
    for col in ("סוכן 1", "סוכן 2"):
        if _canon_key(row.get(col, "")) in keys: return True
    if phones and str(row.get("מקור", "") or "") != "yad2":
        for col in ("טלפון 1", "טלפון 2", "טלפון"):
            ph = _last9(row.get(col, ""))
            if ph and ph in phones: return True
    return False

def _scope_keys_phones(role, name, own_phones, agents=None, agent_names=None):
    """מחזיר (keys:set, phones:set, multi:bool) לסינון נכסים/קונים.
    - מתאמת: כל הסוכנים שלה (חד-כיווני) — הסוכנים עצמם אינם מקבלים את הצוות הזה.
    - צוות (קונפיג teams): הדדי — כל חברי הצוות.
    - יחיד: רק הסוכן עצמו.
    multi=True כשהתצוגה כוללת כמה סוכנים (כדי להציג את שם הסוכן על כל כרטיס)."""
    keys = set(); phones = set(_last9(p) for p in (own_phones or set()) if _last9(p))
    nk = _canon_key(name)
    if nk: keys.add(nk)
    # מתאמת — רואה את כל הסוכנים שלה (לא הדדי בין הסוכנים)
    if role == "coordinator":
        for a in (agents or []):
            aa = _last9(a)
            if aa: phones.add(aa)
            k = _canon_key(web_phone_name_map().get(aa, ""))
            if k: keys.add(k)
        for nm in (agent_names or []):
            k = _canon_key(nm)
            if k: keys.add(k)
        keys.discard("")
        return keys, phones, True
    # צוות הדדי
    t = _team_for(name)
    if t:
        tphones, tkeys = t
        keys |= tkeys; phones |= tphones
        keys.discard("")
        return keys, phones, True
    keys.discard("")
    return keys, phones, False

def _valid_il_id(idnum):
    """בדיקת תקינות תעודת זהות ישראלית (ספרת ביקורת לפי התקן)."""
    s = re.sub(r"\D", "", str(idnum or ""))
    if not s or len(s) > 9:
        return False
    s = s.zfill(9)
    total = 0
    for i, ch in enumerate(s):
        d = int(ch) * (1 if i % 2 == 0 else 2)
        total += d if d < 10 else d - 9
    return total % 10 == 0

def _vphone_for_name(name):
    """מספר וירטואלי של סוכן — חיפוש גמיש (גם אם השם כתוב מעט אחר בלשוניות שונות)."""
    vm = fetch_agent_virtual_phones()
    v = vm.get(_norm_name(name))
    if v: return v
    ck = _canon_key(name)
    for nm, vp in vm.items():
        if _canon_key(nm) == ck: return vp
    return ""

def _is_answered_status(st):
    """שיחה שנענתה: ANSWER (נכנסת) או CALL2CALL (יוצאת דרך המרכזיה, 10/09 — הסנריו
    'לוג שיחה מסקיו' מסמן כך שיחות שנפתחו מקישור click2call של האפליקציה)."""
    st = str(st or "").upper().strip()
    return st in ("ANSWER", "CALL2CALL")

def _c2c_agent_entry(who):
    """רשומת הצוות (קונפיג agents[]) של המשתמש: לפי **טלפון** הסשן (הזהות האמיתית — מנהלים
    מקבלים את השם הגנרי 'מנהל', כפי שקרה לאוצר 10/09), ואם אין התאמה — לפי שם.
    who = dict סשן (name/phone/phones) או מחרוזת שם (מנהל ב'צפה כסוכן')."""
    try:
        agents = _load_config().get("agents") or []
    except Exception:
        agents = []
    phones = set()
    if isinstance(who, dict):
        for p in ([who.get("phone", "")] + list(who.get("phones") or [])):
            p9 = _last9(p)
            if p9: phones.add(p9)
    if phones:
        for ag in agents:
            if _last9(ag.get("phone", "")) in phones:
                return ag
    nm = _canon_key(who.get("name", "") if isinstance(who, dict) else who)
    if nm:
        for ag in agents:
            if _canon_key(ag.get("name", "")) == nm:
                return ag
    return None

def _c2c_enabled_for(who):
    """גידור הפיילוט של click2call (10/09): C2C_PILOT="all" → כולם; רשימת שמות → רק הם
    (לפי שם הרשומה או שם הסשן); ריק → רק מי שהוגדר לו מספר וירטואלי בניהול הצוות
    (agents[].vphone). הזיהוי לפי טלפון הסשן, לא לפי השם."""
    pilot = (C2C_PILOT or "").strip()
    if pilot.lower() == "all": return True
    ag = _c2c_agent_entry(who)
    if pilot:
        names = {_canon_key(x) for x in pilot.split(",") if x.strip()}
        cand = {_canon_key(who.get("name", "") if isinstance(who, dict) else who)}
        if ag: cand.add(_canon_key(ag.get("name", "")))
        return bool(names & cand - {""})
    return bool(ag and (ag.get("vphone") or "").strip())

def make_c2c_link(from_phone, to_phone):
    """קישור click2call של Maskyoo דרך Make — הסנריו 'קישור חיוג (click2call)' (7321077):
    from_phone = הקו הווירטואלי של הסוכן, to_phone = היעד (כל פורמט; הסנריו מנרמל).
    מחזיר (link, error). פתיחת הקישור מפעילה את החיוג (היעד מצלצל ראשון, ואז הסוכן)."""
    url = f"https://{MAKE_ZONE}/api/v2/scenarios/{MAKE_C2C_SCENARIO}/run"
    try:
        r = requests.post(url, headers={"Authorization": "Token " + MAKE_API_TOKEN,
                                        "Content-Type": "application/json"},
                          json={"data": {"from_phone": str(from_phone or "").strip(),
                                         "to_phone": str(to_phone or "").strip(),
                                         "first_target": (C2C_FIRST_TARGET or "destination")},
                                "responsive": True}, timeout=25)
    except Exception as e:
        log.warning(f"click2call: Make request failed: {e}")
        return "", f"Make לא זמין ({type(e).__name__})"
    if r.status_code != 200:
        log.warning(f"click2call: Make HTTP {r.status_code}: {(r.text or '')[:200]}")
        return "", f"Make HTTP {r.status_code}"
    try:
        body = r.json() or {}
    except Exception:
        return "", "תשובה לא תקינה מ-Make"
    out = body.get("outputs")
    if not isinstance(out, dict):
        log.warning(f"click2call: no outputs in Make response: {json.dumps(body, ensure_ascii=False)[:300]}")
        return "", "Make לא החזיר outputs"
    link = str(out.get("link", "") or "").strip()
    err = str(out.get("error", "") or "").strip()
    if not link:
        return "", (err or "לא התקבל קישור")
    return link, ""

def make_c2c_run(from_phone, to_phone, agent_phone=""):
    """מריץ את סנריו 'קישור חיוג' ב-Make (7321077). מ-02/11/2026 הסנריו קורא ל-Maskyoo
    `create_maskyoo_call_v2` (click2call_link בוטל ע"י Maskyoo). הנייד של הסוכן (agent_phone) מצלצל
    ראשון ואז הלקוח; C2C_FIRST_TARGET=customer הופך את הסדר.
    שני הצדדים רואים את הקו הווירטואלי (from_phone). ה-REST של Make לא מחזיר outputs לסנריו הזה, אז השרת מסתמך על
    סטטוס ההרצה — הסנריו זורק שגיאה כש-Maskyoo מסרב. מחזיר (ok, msg, link) — link תמיד ריק."""
    url = f"https://{MAKE_ZONE}/api/v2/scenarios/{MAKE_C2C_SCENARIO}/run"
    try:
        r = requests.post(url, headers={"Authorization": "Token " + MAKE_API_TOKEN,
                                        "Content-Type": "application/json"},
                          json={"data": {"from_phone": str(from_phone or "").strip(),
                                         "to_phone": str(to_phone or "").strip(),
                                         "agent_phone": str(agent_phone or "").strip(),
                                         # מי מצלצל ראשון: בסנריו 'customer' = הלקוח ראשון; כל ערך אחר
                                         # (כולל ברירת המחדל destination) = הסוכן ראשון (02/11, אחרי תיקון 972).
                                         "first_target": (C2C_FIRST_TARGET or "destination")},
                                "responsive": True}, timeout=40)
    except Exception as e:
        log.warning(f"click2call: Make request failed: {e}")
        return False, f"Make לא זמין ({type(e).__name__})", ""
    if r.status_code != 200:
        log.warning(f"click2call: Make HTTP {r.status_code}: {(r.text or '')[:300]}")
        return False, f"Make HTTP {r.status_code}", ""
    try:
        body = r.json() or {}
    except Exception:
        return False, "תשובה לא תקינה מ-Make", ""
    out = body.get("outputs") if isinstance(body.get("outputs"), dict) else {}
    link = str(out.get("link", "") or "").strip()
    err = str(out.get("error", "") or "").strip()
    st = body.get("status")
    if err:
        return False, err, link
    if st not in (1, "1", None):
        e = body.get("error")
        msg = (e.get("message") if isinstance(e, dict) else e) or f"הרצה ב-Make נכשלה (status {st})"
        log.warning(f"click2call: Make run status={st}: {json.dumps(body, ensure_ascii=False)[:300]}")
        return False, str(msg), link
    return True, "call in progress", link

def maskyoo_trigger_link(link):
    """מפעיל את קישור ה-click2call מהשרת (10/09 בוקר): GET לקישור = Maskyoo מתחיל לחייג,
    בלי לפתוח דפדפן בטלפון (ב-iOS פתיחת חלון מהאפליקציה לא אמינה). מחזיר (ok, msg).
    התשובה של Maskyoo היא XML (ברירת מחדל) או JSON: status.code/description + result."""
    link = str(link or "").strip()
    if not link: return False, "אין קישור"
    try:
        r = requests.get(link, timeout=15, headers={"User-Agent": "remax-bot click2call"})
    except Exception as e:
        log.warning(f"click2call: trigger failed: {e}")
        return False, f"Maskyoo לא זמין ({type(e).__name__})"
    if r.status_code != 200:
        return False, f"Maskyoo HTTP {r.status_code}"
    t = r.text or ""
    m = re.search(r"<result>(.*?)</result>", t, re.S) or re.search(r'"result"\s*:\s*"([^"]*)"', t)
    res = (m.group(1).strip() if m else "")
    d = re.search(r"<description>(.*?)</description>", t, re.S) or re.search(r'"description"\s*:\s*"([^"]*)"', t)
    desc = (d.group(1).strip() if d else "")
    c = re.search(r"<code>(\d+)</code>", t) or re.search(r'"code"\s*:\s*(\d+)', t)
    code = c.group(1) if c else ""
    if "call in progress" in res.lower() or code == "200":
        return True, (res or desc or "call in progress")
    return False, (desc or res or f"תשובה לא צפויה מ-Maskyoo: {t[:120]}")

def _deal_label(code):
    c = str(code or "").upper()
    if "OWNER_EXCLUSIVE" in c: return "בלעדיות"
    if "CLIENT_SALE" in c:     return "קונים"
    if "OWNER_RENT" in c or "CLIENT_RENT" in c: return "שכירות"
    if "OWNER_SALE" in c:      return "מוכר"
    return code or "חתימה"

def _web_valid_pct(v):
    if v is None or v == "": return None
    if isinstance(v, str) and re.search(r"https?://", v): return None
    try: return float(v)
    except: return None

def _sms_local_il(last9):
    """ממיר מזהה טלפון לפורמט מקומי ישראלי 05xxxxxxxx (Maskyoo דורש מקומי, לא +972)."""
    d = re.sub(r"\D", "", str(last9 or ""))
    if d.startswith("972"): d = d[3:]
    d = d.lstrip("0")[-9:]
    return ("0" + d) if d else ""

def _send_sms_dealsmaskyoo(last9, body):
    """שליחה דרך sms.deals (Maskyoo). מחזיר True/False אם נשלח,
    או None אם הספק לא מוגדר — אז web_send_sms נופלת חזרה ל-Twilio."""
    if not (SMS_DEALS_TOKEN and SMS_DEALS_SENDER):
        return None
    dest = _sms_local_il(last9)
    if not dest:
        log.error("sms.deals: invalid destination")
        return False
    # הטוקן נשלח גם כפרמטר בכתובת וגם ב-Bearer header — בדיוק כמו בדוגמת ה-PHP הרשמית של Maskyoo
    params  = {"service": "send_sms", "dest": dest, "sender": SMS_DEALS_SENDER, "message": body, "token": SMS_DEALS_TOKEN}
    headers = {"Authorization": "Bearer " + SMS_DEALS_TOKEN}
    try:
        r = requests.get(SMS_DEALS_URL, params=params, headers=headers, timeout=15)
        if r.status_code >= 300:
            log.error(f"sms.deals HTTP {r.status_code}: {r.text[:300]}")
            return False
        low = (r.text or "").lower()
        # הצלחה לפי סמן מובהק (Message_id / Message in Action) — לא לפי היעדר 'error'
        # (תשובת הצלחה עלולה להכיל שדה כמו Error:0 וגרמה לסימון כשל שגוי).
        if ("message_id" in low) or ("message in action" in low) or ("messageid" in low):
            return True
        log.error(f"sms.deals failed (HTTP {r.status_code}): {r.text[:300]}")
        return False
    except Exception as e:
        log.error(f"sms.deals error: {e}")
        return False

def _web_send_sms_raw(last9, body):
    res = _send_sms_dealsmaskyoo(last9, body)
    if res is not None:
        return res
    if not (TWILIO_SID and TWILIO_AUTH and TWILIO_FROM):
        log.error("Twilio not configured")
        return False
    url = f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_SID}/Messages.json"
    data = {"To": _to_e164(last9), "Body": body}
    if TWILIO_FROM.startswith("MG"): data["MessagingServiceSid"] = TWILIO_FROM
    else: data["From"] = TWILIO_FROM
    try:
        r = requests.post(url, data=data, auth=(TWILIO_SID, TWILIO_AUTH), timeout=15)
        if r.status_code >= 300:
            log.error(f"Twilio error {r.status_code}: {r.text[:200]}")
            return False
        return True
    except Exception as e:
        log.error(f"Twilio send error: {e}")
        return False

def web_send_sms(last9, body):
    """[CRM-2 19/10] כל SMS נרשם ביומן — רק 4 ספרות אחרונות, לעולם לא התוכן (קודי כניסה)."""
    ok = _web_send_sms_raw(last9, body)
    try:
        _log_activity("SMS", "system", "", "SMS — " + ("נשלח" if ok else "נכשל"), _flow_to(last9) + " · " + _sms_purpose(body))
    except Exception:
        pass
    return ok

# Single-flight: כשהרבה בקשות נכשלות במטמון בו-זמנית (למשל 20 סוכנים בבוקר על מטמון קר),
# רק חוט אחד מבצע את הקריאה ל-Apps Script והשאר ממתינים לתוצאה — במקום 20 קריאות מקבילות.
_sf_locks = {}
_sf_guard = _threading.Lock()
def _sf_lock(key):
    with _sf_guard:
        lk = _sf_locks.get(key)
        if lk is None:
            lk = _threading.Lock(); _sf_locks[key] = lk
        return lk

# תקרת ההמתנה לנעילת ה-singleflight. 13/08 01:30: fetch שנתלה החזיק את הנעילה,
# כל הבקשות נערמו מאחוריה בהמתנה אינסופית → כל 8 ה-threads נחנקו → השירות נפל.
_SF_WAIT = 20
# ביקורת קצרה על השיחה (15/10): Make מוסיף לסיכום שבפיירברי קטע שמתחיל בשורה "ביקורת קצרה".
# הקטע נחתך כאן מ-transcript_summary כבר בקריאת השיחות — כך הוספת קונה, התאמות, חיפוש קונים
# וחילוץ התקציב לא רואים אותו לעולם — ונשמר בנפרד ב-call_review להצגה לסוכן ולמנהל בלבד.
_CALL_REVIEW_RX = re.compile(r"(?m)^[ \t*_•\-]*ביקורת קצרה")
def _split_call_review(text):
    t = str(text or "")
    m = _CALL_REVIEW_RX.search(t)
    if not m:
        return t, ""
    rev = t[m.start():]
    rev = re.sub(r"^[ \t*_•\-]*ביקורת קצרה:?\**[ \t]*", "", rev).strip()
    return t[:m.start()].rstrip(), rev

def _strip_call_reviews(rows):
    out = []
    for r in rows or []:
        if isinstance(r, dict) and "ביקורת קצרה" in str(r.get("transcript_summary", "") or ""):
            r = dict(r)
            r["transcript_summary"], r["call_review"] = _split_call_review(r.get("transcript_summary", ""))
        out.append(r)
    return out

_c2c_clicks_mem = []   # חיוגים מהאפליקציה בתהליך הזה (לפני שה-activity_log נקרא מחדש)

def _c2c_parse_detail(detail):
    """'0525640615 · 052-9125944 ✓' → (to9, vp9, ok). פורמט מ-02/11; שורות ישנות בלי קו → vp9 ריק."""
    d = str(detail or "")
    parts = [x for x in re.split(r"\s*·\s*", d.split("✓")[0].split("✗")[0]) if x.strip()]
    to9 = _last9(parts[0]) if parts else ""
    vp9 = _last9(parts[1]) if len(parts) > 1 else ""
    return to9, vp9, ("✓" in d)

def _c2c_clicks():
    """חיוגי click2call מ-3 הימים האחרונים: [{ts, to9, vp9, agent9}] — מ-activity_log ('חיוג ללקוח')
    + חיוגים מהתהליך הנוכחי. cache 60ש'. כשל בקריאה → רק מהזיכרון."""
    c = _cache_get("c2c_clicks", 60)
    if c is not None:
        return c
    out = []
    try:
        if _sbdb and _sbdb.enabled():
            for e in _sbdb.fetch_activity_actions(time.time() - 3 * 86400, ["חיוג ללקוח"]):
                to9, vp9, ok = _c2c_parse_detail(e.get("detail"))
                if ok and to9 and not vp9:   # רשומה מלפני 02/11 22:30 — הקו מרשומת הצוות לפי הטלפון
                    ag = _c2c_agent_entry({"phone": e.get("phone", ""), "name": e.get("name", "")}) or {}
                    vp9 = _last9(ag.get("vphone", "") or _vphone_for_name(ag.get("name", "") or e.get("name", "")))
                if ok and to9 and vp9:
                    out.append({"ts": float(e.get("ts") or 0), "to9": to9, "vp9": vp9,
                                "agent9": _last9(e.get("phone", ""))})
    except Exception as _e:
        log.warning(f"c2c clicks read failed: {_e}")
    seen = {(round(x["ts"]), x["to9"]) for x in out}
    for x in list(_c2c_clicks_mem)[-200:]:
        if (round(x["ts"]), x["to9"]) not in seen:
            out.append(dict(x))
    out.sort(key=lambda x: x["ts"])
    _cache_put("c2c_clicks", out)
    return out

def _dedupe_direct_calls(rows, window=900):
    """[LIVE-CALLS 13/11] מעבר לזרם הישיר (CALLS_DIRECT=live): אותה שיחה עלולה להופיע פעמיים בטבלת calls —
    השורה הישירה מ-Make (event_id mk:<uuid>, מגיעה תוך שניות) והשורה שמגיעה מפיירברי דרך הגיליון (דקות אחר כך).
    השורה הישירה נשארת; שורת פיירברי עם אותו טלפון לקוח + טלפון סוכן עד 15 דק' ממנה יורדת (התאמה אחת לכל שורה,
    לקרובה בזמן — כמו בדוח המקבילות). המזהה הישן נשמר ב-_legacy_uid כדי שהתראה שכבר נשלחה לא תישלח שוב.
    בלי שורות mk: (לפני המעבר) — הרשימה כמו שהיא."""
    if not rows:
        return rows
    def _isd(r):
        return isinstance(r, dict) and str(r.get("event_id", "") or "").startswith("mk:")
    direct = [r for r in rows if _isd(r)]
    if not direct:
        return rows
    def _pk(v):
        # [13/11 → 16/11] הגיליון מוחק 0 מוביל ('46000800' מול '046000800') — משווים בלי 972/0 מובילים
        d = "".join(ch for ch in str(v or "") if ch.isdigit())
        if d.startswith("972"):
            d = d[3:]
        return d.lstrip("0")[-9:]
    def _key(r):
        return _pk(r.get("caller_phone", "")), _pk(r.get("agent_phone", ""))
    free = [(_key(r), _epoch_from_iso(r.get("received_at", "")), r) for r in direct]
    drop = set()
    for i, r in enumerate(rows):
        if not isinstance(r, dict) or _isd(r):
            continue
        k, ts = _key(r), _epoch_from_iso(r.get("received_at", ""))
        if not ts or not k[0]:
            continue
        best = None
        for j, (k2, t2, _) in enumerate(free):
            if k2 == k and t2 and abs(ts - t2) <= window and (best is None or abs(ts - t2) < best[0]):
                best = (abs(ts - t2), j)
        if best is None:
            continue
        _, _, d = free.pop(best[1])
        try:
            d["_legacy_uid"] = _call_uid(r)
            for _f in ("transcript_summary", "duration_sec"):   # שדה שחסר בשורה הישירה — מהשורה הישנה
                if not str(d.get(_f, "") or "").strip() and str(r.get(_f, "") or "").strip():
                    d[_f] = r.get(_f)
        except Exception:
            pass
        drop.add(i)
    return [r for i, r in enumerate(rows) if i not in drop] if drop else rows

def _apply_c2c(rows, clicks=None):
    """שיחות click2call (create_maskyoo_call_v2, 02/11): מסקיו מדווחת כל רגל כשיחה שהמחייג שלה הוא
    **הקו הווירטואלי של הסוכן** — ולכן ביומן הלקוח הופיע כ-0529125944. כל השורות של חיוג אחד
    (קו → אותו חיוג מהאפליקציה, עד 30 דק' אחריו) מתאחדות לשורה אחת: הלקוח = מי שחויג,
    טלפון הסוכן = הנייד שלו, סטטוס CALL2CALL כשהלקוח ענה, אחרת C2C_MISS ('יוצאת · לא ענה').
    שורה שאין לה חיוג תואם — כמו שהיא."""
    clicks = _c2c_clicks() if clicks is None else clicks
    if not clicks or not rows:
        return rows
    vps = {}
    for k in clicks:
        vps.setdefault(k["vp9"], []).append(k)
    groups, out = {}, []
    for r in rows:
        cp9 = _last9((r or {}).get("caller_phone", "")) if isinstance(r, dict) else ""
        cand = vps.get(cp9) if cp9 else None
        if not cand:
            out.append(r); continue
        ts = _epoch_from_iso(r.get("received_at", ""))
        hit = None
        for k in cand:   # החיוג האחרון שלפני השורה (עד 2 דק' סטייה בשעונים), בחלון 30 דק'
            if k["ts"] - 120 <= ts <= k["ts"] + 1800:
                hit = k
        if not hit:
            out.append(r); continue
        key = (hit["vp9"], round(hit["ts"]), hit["to9"])
        if key not in groups:
            groups[key] = {"click": hit, "rows": [], "pos": len(out)}
            out.append(None)
        groups[key]["rows"].append(r)
    for g in groups.values():
        k, rs = g["click"], g["rows"]
        def _st(x): return str(x.get("status", "") or "").strip().upper()
        def _summ(x):
            t = str(x.get("transcript_summary", "") or "")
            return "" if "click2call_link" in t else t
        # מסקיו שולחת לחיוג דיווח אחד: ANSWER רק כשהלקוח ענה והשיחה התחברה; כשהלקוח לא ענה —
        # CALLER CANCEL (אומת מול CDR 02/11: 22:25/22:29 ANSWER, 21:58/22:17/22:21 CALLER CANCEL)
        cust_ans = any(_st(x) in ("ANSWER", "CALL2CALL") for x in rs)
        best = max(rs, key=lambda x: (len(_summ(x)), _st(x) in ("ANSWER", "CALL2CALL"), _epoch_from_iso(x.get("received_at", ""))))
        m = dict(best)
        # [REC-C2C 11/11] הטלפונים כפי שמסקיו דיווחה (קו וירטואלי / רגל) — כדי למצוא את השיחה הישירה
        # (mk:<uuid>) בטבלת הצל ולנגן את ההקלטה בכרטיס ב-CRM
        m["c2c_src_caller"] = best.get("caller_phone", "")
        m["c2c_src_agent"] = best.get("agent_phone", "")
        m["caller_phone"] = "0" + k["to9"]
        if k.get("agent9"):
            m["agent_phone"] = "0" + k["agent9"]
        m["status"] = "CALL2CALL" if cust_ans else "C2C_MISS"
        m["transcript_summary"] = _summ(best)
        m["c2c"] = True
        out[g["pos"]] = m
    return [x for x in out if x is not None]

def web_fetch_raw(type_he, frm="01/01/2020", to="31/12/2099"):
    _ck = "raw:" + str(type_he) + ":" + str(frm) + ":" + str(to)
    _ttl = 60
    if type_he == "שיחות":     _ttl = _src_ttl(CALLS_SOURCE, 60, 90)
    elif type_he == "חתימות":  _ttl = _src_ttl(SIGNATURES_SOURCE, 60, 90)
    c = _cache_get(_ck, _ttl)
    if c is not None:
        return c
    _lk = _sf_lock(_ck)
    # [02/12 אייל: 'תזרז את החתימות'] בלוג: get_signings חיכה 3-10ש' למשיכה מהמקור בכל פעם שהמטמון
    # פג (כל דקה), גם כשהיה עותק בן דקה. עכשיו — עותק עד 30 דק' מוגש מיד והמשיכה רצה ברקע (אחת לכל מפתח).
    _stale = _cache_get(_ck, 1800)
    if _stale is not None and _lk.acquire(blocking=False):
        def _bg_refresh():
            try:
                _rows = _web_fetch_raw_post(type_he, _web_fetch_raw_uncached(type_he, frm, to))
                if _rows:
                    _cache_put(_ck, _rows)
            except Exception as _be:
                log.warning(f"web_fetch_raw {type_he} refresh failed: {_be}")
            finally:
                _lk.release()
        try:
            _threading.Thread(target=_bg_refresh, daemon=True, name="raw-refresh").start()
        except Exception:
            _lk.release()
        return _stale
    if _stale is not None:
        return _stale   # רענון כבר רץ ברקע
    if not _lk.acquire(timeout=_SF_WAIT):
        # לא ממתינים לנצח: מגישים cache ישן אם קיים (עדיף מספרים של אתמול מכלום),
        # אחרת ריק — וה-thread משתחרר לשרת בקשות אחרות
        _stale = _cache_get(_ck, 10**9)
        if _stale is not None:
            log.warning(f"web_fetch_raw {type_he}: lock busy {_SF_WAIT}s — serving stale cache")
            return _stale
        log.warning(f"web_fetch_raw {type_he}: lock busy {_SF_WAIT}s — returning empty")
        return []
    try:
        c = _cache_get(_ck, _ttl)   # בדיקה כפולה — אולי חוט אחר כבר מילא בזמן ההמתנה
        if c is not None:
            return c
        rows = _web_fetch_raw_post(type_he, _web_fetch_raw_uncached(type_he, frm, to))
        if rows:
            _cache_put(_ck, rows)
        return rows
    finally:
        _lk.release()

def _web_fetch_raw_post(type_he, rows):
    if type_he == "שיחות":
        rows = _strip_call_reviews(rows)
        try:
            rows = _dedupe_direct_calls(rows)
        except Exception as _de:
            log.warning(f"direct calls dedupe failed: {_de}")
        try:
            rows = _apply_c2c(rows)
        except Exception as _ce:
            log.warning(f"c2c normalize failed: {_ce}")
    return rows
def _web_fetch_raw_uncached(type_he, frm="01/01/2020", to="31/12/2099"):
    if type_he == "שיחות" and CALLS_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
        try:
            return _sbdb.fetch_calls_rows(frm, to)
        except Exception as _sbe:
            log.error(f"supabase calls read failed — falling back to sheets: {_sbe}")
    if type_he == "חתימות" and SIGNATURES_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
        try:
            return _sbdb.fetch_signatures_rows(frm, to)
        except Exception as _sbe:
            log.error(f"supabase signatures read failed — falling back to sheets: {_sbe}")
    if not (APPS_SCRIPT_URL and APPS_SCRIPT_TOKEN):
        return []
    from urllib.parse import quote
    url = (f"{APPS_SCRIPT_URL}?action=raw&type={quote(type_he)}"
           f"&from={frm}&to={to}&token={APPS_SCRIPT_TOKEN}")
    try:
        r = requests.get(url, timeout=30, allow_redirects=True)
        j = r.json()
        return j.get("rows", []) if j.get("ok") else []
    except Exception as e:
        log.error(f"web_fetch_raw {type_he}: {e}")
        return []

_web_phonemap = {"data": None, "ts": 0}
def web_phone_name_map():
    if _web_phonemap["data"] is not None and (time.time() - _web_phonemap["ts"]) < 3600:
        return _web_phonemap["data"]
    rows = web_fetch_raw("שיחות")
    m = {}
    for r in rows:
        ph = _last9(r.get("agent_phone", "")); ag = (r.get("agent", "") or "").strip()
        if ph and ag: m[ph] = ag
    _web_phonemap["data"] = m; _web_phonemap["ts"] = time.time()
    return m

def web_contacts_phone_name():
    """{last9(phone): name} מלשונית 'אנשי קשר' (A=שם, B=טלפון) — מקור הכניסה לסוכנים."""
    m = {}
    for name, phone in fetch_agents_phones().items():
        p = _last9(phone)
        if p and name:
            m[p] = name
    return m

def _office_agent_keys():
    """canon-keys של סוכני המשרד — מאנשי קשר + ספריית הקונסולה, בלי שנמחקו.
    משמש לסינון ספירת עסקאות/תהליכים: מתווך חיצוני שאינו מהמשרד לא נספר."""
    rem = _removed_agent_keys()
    keys = set()
    for _n in web_contacts_phone_name().values():
        if _n and _name_key(_n) not in rem:
            _k = _canon_key(_n)
            if _k: keys.add(_k)
    for _ag in (_load_config().get("agents") or []):
        _nm = _ag.get("name", "")
        if _nm and _name_key(_nm) not in rem:
            _k = _canon_key(_nm)
            if _k: keys.add(_k)
    return keys

def _phones_for_name(name):
    nn = _norm_name(name)
    if not nn: return set()
    ck = _canon_key(name)   # התאמה קנונית — אותו סוכן בשני איותים (רווחים/גרשים) עדיין נמצא
    s = set(p for p, n in web_phone_name_map().items()
            if _norm_name(n) == nn or _canon_key(n) == ck)
    for p, n in web_contacts_phone_name().items():
        if _norm_name(n) == nn or _canon_key(n) == ck:
            s.add(p)
    ck = _canon_key(name)
    for ag in (_load_config().get("agents") or []):
        if _canon_key(ag.get("name", "")) == ck:
            for fld in ("phone", "vphone"):
                v = _last9(ag.get(fld, ""))
                if v: s.add(v)
    return s

def _parse_coordinators():
    """COORDINATORS env (JSON): {"<טלפון מתאמת>":{"name":"...","agents":["<טלפון סוכן>",...]}}"""
    raw = os.environ.get("COORDINATORS", "").strip()
    if not raw: return {}
    try:
        data = json.loads(raw)
    except Exception:
        log.error("COORDINATORS env is not valid JSON"); return {}
    out = {}
    for k, v in (data.items() if isinstance(data, dict) else []):
        kk = _last9(k)
        if not kk or not isinstance(v, dict): continue
        agents = set(_last9(a) for a in (v.get("agents") or []) if _last9(a))
        names = set(_norm_name(n) for n in (v.get("names") or []) if _norm_name(n))
        out[kk] = {"name": v.get("name") or "מתאמת", "agents": agents, "names": names}
    return out
_COORDINATORS = _parse_coordinators()

def _coordinators_all():
    """כל המתאמות: env (_COORDINATORS) + קונפיג מרכזי (coordinators).
    הקונפיג נשמר לפי שמות (מתאמת + סוכנים) ומומר כאן לטלפונים.
    מחזיר { טלפון_מתאמת(9): {name, agents:set(טלפונים), names:set(שמות)} }."""
    out = {}
    for k, v in _COORDINATORS.items():
        kk = _last9(k)
        if kk:
            out[kk] = {"name": v.get("name") or "מתאמת",
                       "agents": set(v.get("agents") or set()),
                       "names": set(v.get("names") or set())}
    cc = _load_config().get("coordinators")
    items = cc if isinstance(cc, list) else []
    for it in items:
        if not isinstance(it, dict): continue
        cname = str(it.get("coordinator") or it.get("name") or "").strip()
        agnames = it.get("agents")
        if not cname or not isinstance(agnames, list): continue
        ag_phones = set(); ag_names = set()
        for an in agnames:
            an = str(an).strip()
            if not an: continue
            ag_names.add(_norm_name(an))
            for ph in _phones_for_name(an):
                if ph: ag_phones.add(ph)
        for cp in _phones_for_name(cname):
            cp = _last9(cp)
            if not cp: continue
            ex = out.get(cp) or {"name": cname, "agents": set(), "names": set()}
            ex["name"] = cname or ex["name"]
            ex["agents"] = set(ex["agents"]) | ag_phones
            ex["names"] = set(ex["names"]) | ag_names
            out[cp] = ex
    return out

def _config_agent_phones():
    """{last9(phone): name} מתוך טלפונים אישיים שהוגדרו ידנית בקונסולה (agents[].phone)."""
    out = {}
    for ag in (_load_config().get("agents") or []):
        nm = (ag.get("name") or "").strip()
        ph = _last9(ag.get("phone", ""))
        if nm and ph: out[ph] = nm
    return out

def _removed_agent_keys():
    """name_key של סוכנים שנמחקו — לא מופיעים בספרייה ולא יכולים להתחבר.
    כולל גם purgedAgents (נמחקו לצמיתות — לא מוצגים אף לשחזור)."""
    cfg = _load_config()
    names = list(cfg.get("removedAgents") or []) + list(cfg.get("purgedAgents") or [])
    return set(_name_key(n) for n in names if _name_key(n))

def web_role_for(last9):
    if _last9(last9) in DEV_PHONES: return "admin"   # מפתח/בעלים — תמיד admin (רשת ביטחון לכניסה)
    if last9 in set(_last9(a) for a in ADMIN_PHONES): return "admin"
    if last9 in _coordinators_all(): return "coordinator"
    nm = (web_contacts_phone_name().get(last9) or web_phone_name_map().get(last9)
          or _config_agent_phones().get(last9))
    if nm:
        if _name_key(nm) in _removed_agent_keys(): return None   # סוכן שנמחק — חסום
        return "agent"
    return None

def _refresh_coordinator_scope(s):
    """סקופ מתאמת חי — נמשך מהקונפיג בכל בקשה, לא רק בכניסה. מתקן את הבאג שמתאמת
    לא ראתה את הסוכנים שלה: שיוך שנעשה בניהול אחרי שהיא כבר מחוברת (או תפקיד
    מתאמת שניתן לסשן קיים) תופס מיד, בלי כניסה מחדש."""
    try:
        ph = _last9(s.get("phone", ""))
        if not ph or s.get("role") == "admin":
            return s
        cc = _coordinators_all()
        if ph in cc:
            s["role"] = "coordinator"
            if s.get("drole") in ("", "agent", None):
                s["drole"] = "coordinator"
            s["agents"] = list(cc[ph]["agents"])
            s["agent_names"] = list(cc[ph]["names"])
        elif s.get("role") == "coordinator":
            s["role"] = "agent"          # הוסרה מהשיוך — חוזרת לסקופ אישי
            if s.get("drole") == "coordinator":
                s["drole"] = "agent"
            s.pop("agents", None); s.pop("agent_names", None)
    except Exception:
        pass
    return s

def _web_auth():
    tok = (request.headers.get("X-Auth-Token") or request.args.get("token")
           or ((request.get_json(silent=True) or {}).get("token") if request.method == "POST" else None))
    if not tok: return None
    s = _web_sessions.get(tok)
    if s:
        if s["exp"] < time.time() or _review_blocked(s.get("phone", "")):
            _web_sessions.pop(tok, None); return None
        if _is_suspended(s.get("phone", "")) and not _is_dev(s.get("phone", "")):
            return None   # סוכן מושהה — חסום (לא נועל את המפתח)
        _mark_joined(s.get("phone", ""))   # יציאה מ"ממתין לכניסה ראשונה" גם ל-session קיים
        return _refresh_coordinator_scope(s)
    # נפילה לטוקן חתום (stateless) — שורד רסטארט של השרת, בלי לזרוק את המשתמש החוצה
    phone = _verify_token(tok)
    if phone:
        if _review_blocked(phone):
            return None
        if _is_suspended(phone) and not _is_dev(phone):
            return None
        sess = _session_from_phone(phone)
        _web_sessions[tok] = sess
        _mark_joined(phone)
        return _refresh_coordinator_scope(sess)
    return None

# --- activity log (in-memory, newest last) ---
_activity = []
def _persist_activity(entry):
    # supabase ראשי; כשל → נפילה ל-Apps Script (לא מאבדים רשומה). sheets = המסלול הישן.
    if ACTIVITY_WRITE == "supabase" and _sbdb is not None and _sbdb.enabled():
        try:
            _sbdb.activity_insert(entry)
            return
        except Exception as _ae:
            log.warning(f"activity supabase write failed — falling back to sheets: {_ae}")
    try:
        _buyers_apps_post("logactivity", {"entry": json.dumps(entry, ensure_ascii=False)})
    except Exception:
        pass
def _login_where():
    """[PRESENCE 19/10] פירוט לשורת הכניסה: IP · מכשיר · במשרד/מחוץ (אייל: 'מי במשרד ומי מהבית')."""
    try:
        from flask import has_request_context
        if not has_request_context():
            return ""
        import office_presence as _op
        return _op.where_label(request.headers, request.remote_addr, (_load_config() or {}).get("v2_office_ips") or [])
    except Exception:
        return ""

def _log_activity(name, role, phone, action, detail=""):
    try:   # [HOME-BUNDLE 06/11] חימום-מקדים של מסך הבית — לא פעולה של משתמש, לא נרשם
        from flask import has_request_context as _hrc, g as _fg
        if _hrc() and getattr(_fg, "effie_warm", False):
            return
    except Exception:
        pass
    if not detail and str(action or "").startswith("כניסה"):
        detail = _login_where()
    entry = {
        "ts": time.time(), "name": name or "", "role": role or "",
        "phone": phone or "", "action": action, "detail": str(detail)[:80],
    }
    _activity.append(entry)
    if len(_activity) > 800:
        del _activity[:len(_activity) - 800]
    try:
        _threading.Thread(target=_persist_activity, args=(entry,), daemon=True).start()
    except Exception:
        pass

_joined_seen = set()   # short-circuit בתהליך — מונע עבודה חוזרת בכל בקשה מאומתת
def _mark_joined(phone):
    """מסמן שסוכן נכנס בפועל (SMS/Google/כל בקשה מאומתת) — כדי שלא יישאר 'ממתין לכניסה ראשונה'.
    לא חוסם: הכתיבה רצה ב-thread; פעם ראשונה בלבד לכל טלפון (short-circuit דרך _joined_seen)."""
    p = _last9(phone)
    if not p or p in _joined_seen:
        return
    _joined_seen.add(p)   # מיידי — כדי לא לשגר עוד thread לאותו טלפון
    def _w():
        try:
            # RMW בטוח: לא לדרוס סוכן שהוזמן בו-זמנית (thread רקע קרא קונפיג ישן ושמר)
            def _mut(cfg):
                joined = [x for x in (cfg.get("v2_joined") or []) if x]
                if p in joined:
                    return False   # כבר מסומן — לא צריך לכתוב
                joined.append(p)
                cfg["v2_joined"] = joined
                return True
            ok, changed = _config_mutate(_mut)
            if not (ok or changed is False):
                _joined_seen.discard(p)   # כתיבה נכשלה — לאפשר ניסיון חוזר
        except Exception:
            _joined_seen.discard(p)   # כשל — לאפשר ניסיון חוזר בבקשה הבאה
    try:
        _threading.Thread(target=_w, daemon=True).start()
    except Exception:
        _joined_seen.discard(p)

# --- recent searches per user (phone -> {kind: [queries]}) ---
_recent = {}
def _push_recent(phone, kind, q):
    q = (q or "").strip()
    if not q or not phone: return
    # חיפושי משרד ושת"פ משותפים — כל חיפוש מופיע ב"חיפושים אחרונים" של שני הטאבים
    kinds = ["props", "excl"] if kind in ("props", "excl") else [kind]
    for k in kinds:
        lst = _recent.setdefault(phone, {}).setdefault(k, [])
        lst[:] = [x for x in lst if x != q]
        lst.insert(0, q)
        del lst[8:]

# ── Auth endpoints ─────────────────────────────────────────────────────────────
@app.route("/api/auth/request", methods=["POST"])
def api_auth_request():
    phone = _last9((request.get_json(silent=True) or {}).get("phone", ""))
    if not phone: return jsonify({"ok": False, "reason": "bad_phone"})
    if not web_role_for(phone) and phone not in _BYPASS_LOGINS:
        return jsonify({"ok": False, "reason": "unknown"})
    if phone in _BYPASS_LOGINS:
        return jsonify({"ok": True})   # קוד קבוע — אין צורך ב-SMS, הקש את הקוד שלך
    if _is_suspended(phone):
        return jsonify({"ok": False, "reason": "suspended"})   # מושהה — לא שולחים SMS (חיסכון בטווילו)
    code = f"{_secrets.randbelow(9000) + 1000}"   # 4 ספרות (בקשת אייל 13/07) — מוגן ע"י תקרת 5 ניסיונות + תוקף 5 ד'
    _otp_store[phone] = {"code": code, "exp": time.time() + _OTP_TTL, "tries": 0}
    # נוסח שהמפענח של iOS מזהה כקוד אימות (מציע מעל המקלדת): שורה עברית נקייה
    # בלי לטינית בין "קוד" למספר, שורה אנגלית בתבנית code: — ובלי ספרות מתחרות ("חמש" במילים).
    _sms = f"קוד הכניסה שלך לאפי: {code}\nEffie code: {code}\n(תקף לחמש דקות)"
    if not web_send_sms(phone, _sms):
        return jsonify({"ok": False, "reason": "sms_failed"})
    return jsonify({"ok": True})

@app.route("/api/auth/verify", methods=["POST"])
def api_auth_verify():
    body  = request.get_json(silent=True) or {}
    phone = _last9(body.get("phone", "")); code = str(body.get("code", "")).strip()
    # קוד כניסה קבוע (עוקף SMS) — רק למספרים שהוגדרו ב-_BYPASS_LOGINS
    if phone in _BYPASS_LOGINS and code == _BYPASS_LOGINS[phone]:
        scope, drole = _resolve_roles(phone)
        if not scope: scope = "agent"   # בייפאס לא-רשום (חשבון ביקורת) = סוכן, לא admin
        if _is_dev(phone): scope = "admin"; drole = "developer"
        role = scope
        name = _login_name(phone, scope, drole)
        token = _mint_token(phone)
        sess = {"phone": phone, "role": role, "drole": drole, "name": name, "exp": time.time() + _SESS_TTL}
        if _is_dev(phone): sess["dev"] = True
        _cc = _coordinators_all()
        if role == "coordinator" and phone in _cc:
            sess["agents"] = list(_cc[phone]["agents"])
            sess["agent_names"] = list(_cc[phone]["names"])
        _web_sessions[token] = sess
        _log_activity(name, sess["role"], phone, "כניסה (קוד קבוע)")
        return jsonify({"ok": True, "token": token, "role": role, "drole": drole, "name": name, "dev": sess.get("dev", False), "tabs": _tabs_for_role(drole)})
    rec = _otp_store.get(phone)
    if not rec or rec["exp"] < time.time(): return jsonify({"ok": False, "reason": "expired"})
    if rec["tries"] >= 5: _otp_store.pop(phone, None); return jsonify({"ok": False, "reason": "too_many"})
    if code != rec["code"]:
        rec["tries"] += 1; return jsonify({"ok": False, "reason": "wrong"})
    _otp_store.pop(phone, None)
    scope, drole = _resolve_roles(phone)
    if _is_dev(phone): scope = "admin"; drole = "developer"
    role = scope
    name = _login_name(phone, scope, drole)
    token = _mint_token(phone)
    sess = {"phone": phone, "role": role, "drole": drole, "name": name, "exp": time.time() + _SESS_TTL}
    if _is_dev(phone): sess["dev"] = True
    _cc = _coordinators_all()
    if role == "coordinator" and phone in _cc:
        sess["agents"] = list(_cc[phone]["agents"])
        sess["agent_names"] = list(_cc[phone]["names"])
    _web_sessions[token] = sess
    _log_activity(name, sess["role"], phone, "כניסה")
    _mark_joined(phone)   # יציאה מ"ממתין לכניסה ראשונה" גם בכניסת SMS
    return jsonify({"ok": True, "token": token, "role": role, "drole": drole, "name": name, "dev": sess.get("dev", False), "tabs": _tabs_for_role(drole)})

# ── Google Sign-In (OAuth) + יומן Google ────────────────────────────────────────
# כניסה עם Google כאופציה ראשית; SMS נשאר כגיבוי. בכניסה ראשונה הסוכן מקשר את
# חשבון הגוגל לטלפון שלו (אימות SMS פעם אחת) ומאז נכנס בקליק. רדום אם אין מפתחות.
from urllib.parse import urlencode as _urlencode
_goauth_state   = {}   # state(csrf) -> {"exp", "native"}
NATIVE_URL_SCHEME = os.environ.get("NATIVE_URL_SCHEME", "remaxfamily")   # deep-link חזרה לאפליקציה
NATIVE_ANDROID_PACKAGE = os.environ.get("NATIVE_ANDROID_PACKAGE", "com.remaxfamily.familybot")

def _deep_back(token, dest="/v2/home"):
    """שתי צורות של קישור-חזרה לאפליקציה אחרי כניסת Google בדפדפן חיצוני.

    iOS/ספארי — scheme רגיל (עובד). אנדרואיד — intent:// עם browser_fallback_url:
    דפדפן מרשה הפעלת אפליקציה חיצונית רק בתוך חלון קצר אחרי מגע של המשתמש, ואם
    החלון נסגר (חזרה איטית מ-Google) הניווט נחסם. בלי fallback מוגדר סמסונג
    גילגל את זה ל-intent גנרי שנחת ב-Gmail — מכאן ה"לפעמים עובד ולפעמים לא".
    עם browser_fallback_url הכישלון דטרמיניסטי: הדפדפן פשוט הולך ל-/v2/home."""
    from urllib.parse import quote as _q
    sch = NATIVE_URL_SCHEME + "://login?token=" + token
    try:
        base = request.url_root.rstrip("/")
    except Exception:
        base = ""
    fb = _q(base + dest, safe="")
    intent = ("intent://login?token=" + token + "#Intent;scheme=" + NATIVE_URL_SCHEME +
              ";package=" + NATIVE_ANDROID_PACKAGE + ";S.browser_fallback_url=" + fb + ";end")
    return sch, intent
_goauth_pending = {}   # glink token -> {"email","name","refresh_token","exp"} לאימייל שעוד לא מקושר

def _gauth_enabled():
    return bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)

_GAUTH_PATH = os.path.join(os.environ.get("MAP_CACHE_DIR", "") or os.path.dirname(os.path.abspath(__file__)),
                           "v2_gauth.json")
_gauth_lock = threading.Lock()
_gauth_seeded = [False]

def _gauth_disk_load():
    try:
        with open(_GAUTH_PATH, encoding="utf-8") as f:
            m = json.load(f)
        return m if isinstance(m, dict) else {}
    except Exception:
        return {}

def _gauth_disk_save(m):
    try:
        with open(_GAUTH_PATH, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False)
    except Exception as _e:
        log.error(f"gauth disk save failed: {_e}")

def _gauth_all():
    # קישורי גוגל בדיסק הקבוע — הסנכרון מהגיליון לא נוגע בהם. שחזור חד-פעמי מהקונפיג
    # (מי שעדיין מקושר שם לא יאבד; אחרי השחזור המקור הבלעדי הוא הדיסק).
    with _gauth_lock:
        disk = _gauth_disk_load()
        if not _gauth_seeded[0]:
            _gauth_seeded[0] = True
            legacy = _load_config().get("gauth")
            if isinstance(legacy, dict) and legacy:
                merged = dict(legacy)
                merged.update(disk)   # הדיסק גובר על עותק ישן בקונפיג
                if merged != disk:
                    _gauth_disk_save(merged)
                return merged
        return disk

def _gauth_email_for_phone(phone):
    # [GAUTH-LATEST 22/10] לאותו טלפון יכולים להיות כמה מיילים (מי שקישר חשבון נוסף). עד היום הראשון
    # בקובץ ניצח תמיד, ולכן אי אפשר היה להחליף חשבון יומן (ירין לוי). עכשיו: חשבון עם טוקן יומן קודם,
    # ומביניהם — האחרון שקושר.
    phone = _last9(phone)
    best, key = "", None
    for em, rec in _gauth_all().items():
        rec = rec or {}
        if _last9(rec.get("phone", "")) != phone:
            continue
        k = (1 if rec.get("refresh_token") else 0, int(rec.get("ts") or 0))
        if key is None or k > key:
            best, key = em, k
    return best

def _gauth_email_for_phones(phones):
    """[CAL-PHONES 05/11] חשבון Google של הסוכן מתוך *כל* הטלפונים שלו (נויה → רועי עמור: פגישה
    שמתאמת קבעה לא נכנסה ליומן, כי נבדק טלפון אחד שרירותי והחשבון מקושר לטלפון אחר).
    אותו סדר עדיפות כמו _gauth_email_for_phone: חשבון עם טוקן יומן קודם, ואז האחרון שקושר."""
    want = {_last9(p) for p in (phones or ()) if _last9(p)}
    if not want:
        return ""
    best, key = "", None
    for em, rec in _gauth_all().items():
        rec = rec or {}
        if _last9(rec.get("phone", "")) not in want:
            continue
        k = (1 if rec.get("refresh_token") else 0, int(rec.get("ts") or 0))
        if key is None or k > key:
            best, key = em, k
    return best

def _gauth_link(email, phone, refresh_token=None, name=""):
    """מקשר אימייל-גוגל ↔ טלפון-סוכן ושומר refresh_token לשימוש ביומן. בדיסק הקבוע."""
    email = (email or "").strip().lower()
    if not email:
        return
    _gauth_all()   # מוודא שחזור מהקונפיג לפני כתיבה
    with _gauth_lock:
        g = _gauth_disk_load()
        rec = g.get(email) or {}
        rec["phone"] = _last9(phone)
        if name:
            rec["name"] = name
        if refresh_token:             # גוגל מחזירה refresh_token רק בהסכמה הראשונה — לא לדרוס בריק
            rec["refresh_token"] = refresh_token
        rec["ts"] = int(time.time())
        g[email] = rec
        _gauth_disk_save(g)

def _g_token_exchange(code):
    try:
        r = requests.post("https://oauth2.googleapis.com/token", data={
            "code": code, "client_id": GOOGLE_CLIENT_ID, "client_secret": GOOGLE_CLIENT_SECRET,
            "redirect_uri": GOOGLE_REDIRECT_URI, "grant_type": "authorization_code"}, timeout=15)
        return r.json() if r.ok else None
    except Exception as e:
        log.error(f"google token exchange: {e}"); return None

def _g_access_from_refresh(rt):
    try:
        r = requests.post("https://oauth2.googleapis.com/token", data={
            "refresh_token": rt, "client_id": GOOGLE_CLIENT_ID, "client_secret": GOOGLE_CLIENT_SECRET,
            "grant_type": "refresh_token"}, timeout=15)
        return (r.json() or {}).get("access_token") if r.ok else None
    except Exception as e:
        log.error(f"google refresh: {e}"); return None

def _g_refresh_status(rt):
    """[GCAL-SCOPE 09/12] ok / noscope (אין הרשאת יומן) / expired — מאותה קריאת רענון אחת."""
    try:
        r = requests.post("https://oauth2.googleapis.com/token", data={
            "refresh_token": rt, "client_id": GOOGLE_CLIENT_ID, "client_secret": GOOGLE_CLIENT_SECRET,
            "grant_type": "refresh_token"}, timeout=15)
        j = (r.json() or {}) if r.ok else {}
        if not j.get("access_token"):
            return "expired"
        sc = str(j.get("scope") or "")
        if sc and "auth/calendar" not in sc:
            return "noscope"
        return "ok"
    except Exception as e:
        log.error(f"google refresh: {e}"); return "expired"

def _g_userinfo(access_token):
    try:
        r = requests.get("https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": "Bearer " + access_token}, timeout=15)
        return r.json() if r.ok else None
    except Exception as e:
        log.error(f"google userinfo: {e}"); return None

def _g_mint(phone, label="כניסה עם Google"):
    """מנפיק את אותו סשן/טוקן בדיוק כמו כניסת SMS — כדי שהתפקידים/הטאבים זהים."""
    phone = _last9(phone)
    scope, drole = _resolve_roles(phone)
    if not scope: scope = "agent"
    if _is_dev(phone): scope = "admin"; drole = "developer"
    role = scope
    name = _login_name(phone, scope, drole)
    token = _mint_token(phone)
    sess = {"phone": phone, "role": role, "drole": drole, "name": name, "exp": time.time() + _SESS_TTL}
    if _is_dev(phone): sess["dev"] = True
    _cc = _coordinators_all()
    if role == "coordinator" and phone in _cc:
        sess["agents"] = list(_cc[phone]["agents"])
        sess["agent_names"] = list(_cc[phone]["names"])
    _web_sessions[token] = sess
    _log_activity(name, role, phone, label)
    return token, {"token": token, "role": role, "drole": drole, "name": name,
                   "phone": phone, "dev": sess.get("dev", False), "tabs": _tabs_for_role(drole)}

def _g_page(inner):
    return ("<!doctype html><html lang=he dir=rtl><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1,maximum-scale=1'>"
            "<title>Family Bot</title></head>"
            "<body style=\"margin:0;background:#eef1f5;font-family:Heebo,Arial,sans-serif;"
            "min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px\">"
            "<div style=\"width:100%;max-width:340px;text-align:center\">"
            "<img src='/assets/logo' style='height:46px;margin-bottom:22px' onerror=\"this.style.display='none'\">"
            + inner + "</div></body></html>")

def _g_msg(title, sub="", href="/app", btn="חזרה לכניסה"):
    return _g_page(
        "<div style='font-size:20px;font-weight:800;color:#0D1B2A;margin-bottom:8px'>" + title + "</div>"
        + ("<div style='font-size:14px;color:#6b7280;margin-bottom:22px'>" + sub + "</div>" if sub else "")
        + "<a href='" + href + "' style='display:inline-block;padding:13px 22px;background:#0D1B2A;color:#fff;"
          "border-radius:13px;font-weight:800;text-decoration:none'>" + btn + "</a>")

def _g_done_page(payload, dest="/app"):
    js = _json.dumps(payload, ensure_ascii=False)
    return _g_page(
        "<div style='font-size:18px;font-weight:800;color:#0D1B2A'>מתחבר…</div>"
        "<script>var p=" + js + ";try{localStorage.setItem('fbTok',p.token);"
        "localStorage.setItem('fbRole',p.role||'');localStorage.setItem('fbDrole',p.drole||'');"
        "localStorage.setItem('fbName',p.name||'');localStorage.setItem('fbDev',p.dev?'1':'0');"
        "if(p.phone)localStorage.setItem('fbPhone',p.phone);"
        "localStorage.setItem('fbTabs',JSON.stringify(p.tabs||null));}catch(e){}"
        "location.replace(" + _json.dumps(dest) + ");</script>")

def _g_link_page(glink, email, dest="/app"):
    return _g_page(
        "<div style='font-size:19px;font-weight:800;color:#0D1B2A;margin-bottom:6px'>חיבור ראשון</div>"
        "<div style='font-size:14px;color:#6b7280;margin-bottom:18px'>" + email +
        "<br>הזן את מספר הטלפון שלך כדי לקשר את החשבון פעם אחת</div>"
        "<input id='ph' type='tel' inputmode='numeric' placeholder='מספר טלפון' "
        "style='width:100%;padding:13px;border:1px solid #cbd5e1;border-radius:12px;font-size:16px;text-align:center;margin-bottom:10px'>"
        "<div id='codewrap' style='display:none'><input id='cd' type='tel' inputmode='numeric' placeholder='קוד מ-SMS' "
        "style='width:100%;padding:13px;border:1px solid #cbd5e1;border-radius:12px;font-size:16px;text-align:center;margin-bottom:10px'></div>"
        "<button id='btn' onclick='go()' style='width:100%;padding:14px;background:#0D1B2A;color:#fff;border:none;"
        "border-radius:13px;font-size:16px;font-weight:800'>שלח קוד</button>"
        "<div id='err' style='color:#dc2626;font-size:13px;margin-top:10px;min-height:18px'></div>"
        "<script>var G='" + glink + "',stage=0,_FB=encodeURIComponent(location.origin+'/v2/home');"
        "function px(u,d){return fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)}).then(function(r){return r.json()})}"
        "function go(){var e=document.getElementById('err');e.textContent='';"
        "var ph=document.getElementById('ph').value.replace(/\\D/g,'');"
        "if(stage===0){px('/api/auth/glink_request',{glink:G,phone:ph}).then(function(j){"
        "if(!j.ok){e.textContent=(j.reason==='unknown')?'המספר לא רשום במערכת':'שגיאה, נסה שוב';return;}"
        "stage=1;document.getElementById('codewrap').style.display='block';document.getElementById('btn').textContent='התחבר';"
        "});}else{var cd=document.getElementById('cd').value.replace(/\\D/g,'');"
        "px('/api/auth/glink_verify',{glink:G,phone:ph,code:cd}).then(function(p){"
        "if(!p.ok){e.textContent='קוד שגוי, נסה שוב';return;}"
        "if(p.native&&!window.Capacitor){"
        "var isA=/Android/i.test(navigator.userAgent||'');"
        "var D=isA?('intent://login?token='+p.token+'#Intent;scheme=" + NATIVE_URL_SCHEME +
        ";package=" + NATIVE_ANDROID_PACKAGE + ";S.browser_fallback_url='+_FB+';end')"
        ":('" + NATIVE_URL_SCHEME + "://login?token='+p.token);location.href=D;"
        "setTimeout(function(){try{localStorage.setItem('fbTok',p.token);localStorage.setItem('fbRole',p.role||'');"
        "if(p.phone)localStorage.setItem('fbPhone',p.phone);"
        "localStorage.setItem('fbDrole',p.drole||'');localStorage.setItem('fbName',p.name||'');"
        "localStorage.setItem('fbDev',p.dev?'1':'0');localStorage.setItem('fbTabs',JSON.stringify(p.tabs||null));}catch(x){}"
        "location.replace('/v2/home');},1800);return;}"
        "if(p.native){try{localStorage.setItem('fbTok',p.token);localStorage.setItem('fbRole',p.role||'');"
        "if(p.phone)localStorage.setItem('fbPhone',p.phone);"
        "localStorage.setItem('fbDrole',p.drole||'');localStorage.setItem('fbName',p.name||'');"
        "localStorage.setItem('fbDev',p.dev?'1':'0');localStorage.setItem('fbTabs',JSON.stringify(p.tabs||null));}catch(x){}"
        "location.replace('/v2/home');return;}"
        "try{localStorage.setItem('fbTok',p.token);localStorage.setItem('fbRole',p.role||'');"
        "if(p.phone)localStorage.setItem('fbPhone',p.phone);"
        "localStorage.setItem('fbDrole',p.drole||'');localStorage.setItem('fbName',p.name||'');"
        "localStorage.setItem('fbDev',p.dev?'1':'0');localStorage.setItem('fbTabs',JSON.stringify(p.tabs||null));}catch(x){}"
        "location.replace(" + _json.dumps(dest) + ");});}}"
        "</script>")

def _crm_owner_emails():
    return [x.strip().lower() for x in (os.environ.get("CRM_OWNER_EMAILS") or "eyalshmul@gmail.com").split(",") if x.strip()]

def _crm_google_done(email):
    """[CRM-ACCESS] אחרי Google: מי מורשה → טוקן CRM נשמר בדפדפן (crmTok) ומעבר ללוח הבקרה / למודול הראשון שמותר."""
    import effie_v2 as _ev2
    linked = _last9((_gauth_all().get(email) or {}).get("phone", ""))
    ctx = _ev2.crm_access_for(email, linked, _load_config() or {}, _crm_owner_emails(), _is_dev)
    if not ctx:
        _log_activity(email, "crm", "", "כניסה ל-CRM נדחתה", email)
        return _g_msg("אין לך הרשאה ל-CRM", "בקש מבעל המשרד להוסיף את " + email), 200
    phone = linked or _last9(ctx.get("phone") or "") or (sorted(DEV_PHONES)[0] if ctx["owner"] and DEV_PHONES else "")
    if phone and _is_suspended(phone) and not _is_dev(phone):
        return _g_msg("המשתמש מושהה", "פנה למנהל המערכת"), 200
    token = _mint_crm_token(phone, email)
    _log_activity(ctx.get("name") or email, "crm", phone, "כניסה ל-CRM עם Google", email)
    mods = [m for m in ctx["modules"] if m != "access"]
    _first = [m for m in mods if m != "dashboard"]
    dest = ("/v2/crm/dashboard" if ("dashboard" in mods and ctx["scope"] == "all")
            else ("/v2/crm/" + _first[0] if _first else "/crm/login?empty=1"))
    return ("<!doctype html><html lang='he' dir='rtl'><head><meta charset='utf-8'><title>CRM</title></head>"
            "<body style='font-family:Heebo,Arial,sans-serif;background:#F2EFE7;color:#1E3A5F;text-align:center;padding:64px'>"
            "<h2>נכנסת ל-CRM</h2><script>try{localStorage.setItem('crmTok', " + _json.dumps(token) + ");}catch(e){}"
            "location.replace(" + _json.dumps(dest) + ");</script></body></html>"), 200

@app.route("/crm/login")
def crm_login_page():
    """[CRM-ACCESS] כניסה ל-CRM ולוח הבקרה — Google בלבד."""
    note = "אין לך מודולים פתוחים — בקש מבעל המשרד." if request.args.get("empty") else ""
    return ("<!doctype html><html lang='he' dir='rtl'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>כניסה ל-CRM</title><link href='https://fonts.googleapis.com/css2?family=Heebo:wght@400;700;800&display=swap' rel='stylesheet'></head>"
            "<body style='margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#F2EFE7;font-family:Heebo,Arial,sans-serif;color:#1E3A5F'>"
            "<div style='background:#fff;border-radius:22px;box-shadow:0 6px 20px rgba(30,58,95,.06);padding:36px 32px;max-width:360px;text-align:center'>"
            "<h1 style='margin:0 0 6px;font-size:24px'>CRM ולוח בקרה</h1>"
            "<div style='color:#5B6472;margin-bottom:22px'>הכניסה עם חשבון Google בלבד</div>"
            + ("<div style='color:#C24040;margin-bottom:14px'>" + note + "</div>" if note else "") +
            "<a href='/auth/google/login?next=crm' style='display:block;background:#2E6BD6;color:#fff;font-weight:700;padding:14px;border-radius:14px;text-decoration:none'>כניסה עם Google</a>"
            "<script>try{localStorage.removeItem('crmTok');}catch(e){}</script>"
            "</div></body></html>"), 200

@app.route("/auth/google/login")
def auth_google_login():
    if not _gauth_enabled():
        return _g_msg("התחברות Google אינה פעילה עדיין", "פנה למנהל המערכת"), 200
    state = _secrets.token_urlsafe(16)
    native = request.args.get("native") == "1"
    _nx = request.args.get("next")
    _goauth_state[state] = {"exp": time.time() + 600, "native": native,
                            "next": (_nx if _nx in ("v2", "crm") else "")}
    params = {"client_id": GOOGLE_CLIENT_ID, "redirect_uri": GOOGLE_REDIRECT_URI,
              "response_type": "code",
              "scope": "openid email profile https://www.googleapis.com/auth/calendar.events",
              "access_type": "offline",
              # [GCAL-STATUS 11/10] Google מחזירה refresh_token רק בהסכמה הראשונה. סוכן שהטוקן שלו
              # אבד/פג נשאר בלי יומן גם אחרי כניסה חוזרת — כפתור 'סנכרון יומן Google' שולח consent=1
              # ומכריח מסך הסכמה, וכך מגיע טוקן חדש. כניסה רגילה — בלי מסך הסכמה.
              "prompt": ("consent select_account" if request.args.get("consent") == "1" else "select_account"),
              "include_granted_scopes": "true",
              "state": state}
    return redirect("https://accounts.google.com/o/oauth2/v2/auth?" + _urlencode(params))

@app.route("/auth/google/callback")
def auth_google_callback():
    if not _gauth_enabled():
        return _g_msg("התחברות Google אינה פעילה עדיין", "פנה למנהל המערכת"), 200
    if request.args.get("error"):
        return _g_msg("הכניסה בוטלה", "אפשר לנסות שוב או להיכנס עם טלפון")
    state = request.args.get("state", "")
    st = _goauth_state.get(state)
    if not st or st.get("exp", 0) < time.time():
        return _g_msg("פג תוקף ההתחברות", "נסה להתחבר שוב")
    _goauth_state.pop(state, None)
    native = bool(st.get("native"))
    _dest = "/v2/home" if st.get("next") == "v2" else "/app"   # אפי (/v2) חוזרת אליה, לא לאפליקציה הקיימת
    tok = _g_token_exchange(request.args.get("code", ""))
    if not tok or not tok.get("access_token"):
        return _g_msg("שגיאת התחברות מול Google", "נסה שוב")
    info = _g_userinfo(tok["access_token"]) or {}
    email = (info.get("email") or "").strip().lower()
    name = info.get("name") or ""
    rt = tok.get("refresh_token")
    if not email:
        return _g_msg("לא הצלחנו לקרוא את כתובת האימייל", "נסה שוב")
    if st.get("next") == "crm":   # [CRM-ACCESS 21/10] כניסה ל-CRM — רק עם Google, רק לבעל המשרד או למי שברשימה
        if info.get("email_verified") is False:
            return _g_msg("כתובת המייל לא מאומתת ב-Google", "נסה חשבון אחר"), 200
        return _crm_google_done(email)
    rec = _gauth_all().get(email)
    if rec and rec.get("phone"):
        if _is_suspended(rec["phone"]):
            return _g_msg("המשתמש מושהה", "פנה למנהל המערכת"), 200   # חסום כניסה עם מייל
        if rt:
            _gauth_link(email, rec["phone"], rt, name)   # רענון הטוקן אם הגיע חדש
        token, payload = _g_mint(rec["phone"])
        if native:   # אפליקציה — בתוך ה-WebView (אנדרואיד): שמירת טוקן והמשך ישיר;
                     # דפדפן חיצוני (iOS/ספארי): deep-link חזרה לאפליקציה (אוטומטי + כפתור גיבוי).
                     # תיקון 21/07: באנדרואיד ה-OAuth רץ בתוך ה-WebView עצמו, וה-deep-link
                     # שם התפרש עקום (נפתח Gmail) והטוקן אבד — window.Capacitor מכריע.
            try:
                log.info("gauth: native return page ua=%s", (request.headers.get("User-Agent") or "")[:120])
            except Exception:
                pass
            _scheme, _intent = _deep_back(token, "/v2/home")
            _pj = _json.dumps(payload, ensure_ascii=False)
            _save = ('try{localStorage.setItem("fbTok",p.token);'
                     'localStorage.setItem("fbRole",p.role||"");localStorage.setItem("fbDrole",p.drole||"");'
                     'localStorage.setItem("fbName",p.name||"");localStorage.setItem("fbDev",p.dev?"1":"0");'
                     'if(p.phone)localStorage.setItem("fbPhone",p.phone);'
                     'localStorage.setItem("fbTabs",JSON.stringify(p.tabs||null));}catch(e){}')
            return ('<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width,initial-scale=1"><title>Family Bot</title></head>'
                    '<body style="font-family:-apple-system,Heebo,Arial,sans-serif;background:#0D1B2A;color:#fff;text-align:center;padding:64px 24px;margin:0">'
                    '<div style="font-size:52px">✅</div>'
                    '<h2 style="margin:14px 0 6px">התחברת בהצלחה</h2>'
                    '<div id="ht" style="opacity:.75;font-size:15px">חוזר לאפליקציה…</div>'
                    '<a id="bk" href="' + _scheme + '" style="display:inline-block;margin-top:22px;background:#e0b85a;color:#231700;font-weight:800;font-size:18px;padding:15px 30px;border-radius:14px;text-decoration:none">פתח את אפי</a>'
                    '<div style="margin-top:16px"><a href="/v2/home" style="color:#9fb6d4;font-size:14px">להמשיך כאן בדפדפן</a></div>'
                    '<script>var p=' + _pj + ';'
                    'function sv(){' + _save + '}'
                    'if(window.Capacitor){sv();location.replace("/v2/home");}'
                    'else{sv();'   # שומרים מיד — כך שגם מסלול הגיבוי בדפדפן נוחת מחובר
                    'var isA=/Android/i.test(navigator.userAgent||"");'
                    'var D=isA?' + _json.dumps(_intent) + ':' + _json.dumps(_scheme) + ';'
                    'var b=document.getElementById("bk");if(b)b.href=D;'
                    # אנדרואיד: אין ניווט אוטומטי בכלל. ניווט מתוזמן נחסם (user activation)
                    # ובסמסונג התגלגל ל-intent גנרי שנחת ב-Gmail. מגע של המשתמש לא נחסם.
                    'if(isA){var h=document.getElementById("ht");'
                    'if(h)h.textContent="הקש כדי לחזור לאפליקציה";}'
                    'else{location.href=D;'
                    'setTimeout(function(){location.replace("/v2/home");},2500);}}'
                    '</script>'
                    '</body></html>'), 200
        return _g_done_page(payload, _dest)
    # אימייל שעוד לא מקושר → דף קישור חד-פעמי עם אימות טלפון
    glink = _secrets.token_urlsafe(18)
    _goauth_pending[glink] = {"email": email, "name": name, "refresh_token": rt,
                              "native": native, "exp": time.time() + 900}
    return _g_link_page(glink, email, _dest)

@app.route("/api/auth/glink_request", methods=["POST"])
def api_glink_request():
    b = request.get_json(silent=True) or {}
    glink = b.get("glink", ""); phone = _last9(b.get("phone", ""))
    pend = _goauth_pending.get(glink)
    if not pend or pend["exp"] < time.time():
        return jsonify({"ok": False, "reason": "expired"})
    if not phone:
        return jsonify({"ok": False, "reason": "bad_phone"})
    if not web_role_for(phone) and phone not in _BYPASS_LOGINS:
        return jsonify({"ok": False, "reason": "unknown"})
    if phone in _BYPASS_LOGINS:
        return jsonify({"ok": True})   # קוד קבוע — אין SMS
    if _is_suspended(phone):
        return jsonify({"ok": False, "reason": "suspended"})
    code = f"{_secrets.randbelow(9000) + 1000}"   # 4 ספרות — כמו בכניסה הרגילה (בקשת אייל 13/07)
    _otp_store[phone] = {"code": code, "exp": time.time() + _OTP_TTL, "tries": 0}
    # נוסח שהמפענח של iOS מזהה כקוד אימות (מציע מעל המקלדת): שורה עברית נקייה
    # בלי לטינית בין "קוד" למספר, שורה אנגלית בתבנית code: — ובלי ספרות מתחרות ("חמש" במילים).
    _sms = f"קוד הכניסה שלך לאפי: {code}\nEffie code: {code}\n(תקף לחמש דקות)"
    if not web_send_sms(phone, _sms):
        return jsonify({"ok": False, "reason": "sms_failed"})
    return jsonify({"ok": True})

@app.route("/api/auth/glink_verify", methods=["POST"])
def api_glink_verify():
    b = request.get_json(silent=True) or {}
    glink = b.get("glink", ""); phone = _last9(b.get("phone", "")); code = str(b.get("code", "")).strip()
    pend = _goauth_pending.get(glink)
    if not pend or pend["exp"] < time.time():
        return jsonify({"ok": False, "reason": "expired"})
    if phone in _BYPASS_LOGINS and code == _BYPASS_LOGINS[phone]:
        pass
    else:
        rec = _otp_store.get(phone)
        if not rec or rec["exp"] < time.time():
            return jsonify({"ok": False, "reason": "expired"})
        if rec["tries"] >= 5:
            _otp_store.pop(phone, None); return jsonify({"ok": False, "reason": "too_many"})
        if code != rec["code"]:
            rec["tries"] += 1; return jsonify({"ok": False, "reason": "wrong"})
        _otp_store.pop(phone, None)
    _gauth_link(pend["email"], phone, pend.get("refresh_token"), pend.get("name", ""))
    _goauth_pending.pop(glink, None)
    token, payload = _g_mint(phone, "כניסה עם Google (קישור ראשון)")
    return jsonify({"ok": True, "native": bool(pend.get("native")), **payload})

# ── Sign in with Apple (App Store Guideline 4.8) ────────────────────────────────
# הקליינט הנייטיבי (Capacitor) מקבל identityToken מהמכשיר ושולח לכאן. השרת מאמת את
# ה-JWT מול המפתחות הציבוריים של אפל (JWKS), וממפה apple-sub ↔ טלפון-סוכן — קישור
# חד-פעמי באימות SMS, בדיוק כמו קישור Google. אין OAuth-דפדפן ואין סוד שרת.
APPLE_BUNDLE_ID = (os.environ.get("APPLE_BUNDLE_ID") or "com.remaxfamily.familybot").strip()
_APPLE_PATH = os.path.join(os.path.dirname(_GAUTH_PATH), "apple_auth.json")
_apple_lock = threading.Lock()
_appleauth_pending = {}   # alink -> {"sub","email","name","exp"} — Apple ID שטרם קושר לטלפון

def _apple_links_all():
    with _apple_lock:
        try:
            with open(_APPLE_PATH, encoding="utf-8") as f:
                m = json.load(f)
            return m if isinstance(m, dict) else {}
        except Exception:
            return {}

def _apple_unlink_sub(sub):
    """מסיר קישור Apple-ID בודד (לבדיקה חוזרת של מסלול המשתמש-החדש)."""
    with _apple_lock:
        try:
            with open(_APPLE_PATH, encoding="utf-8") as f:
                m = json.load(f)
            if not isinstance(m, dict): return
        except Exception:
            return
        if str(sub) in m:
            m.pop(str(sub), None)
            try:
                with open(_APPLE_PATH, "w", encoding="utf-8") as f:
                    json.dump(m, f, ensure_ascii=False)
            except Exception:
                pass

def _apple_link(sub, phone, email="", name=""):
    """מקשר Apple-ID (sub) ↔ טלפון-סוכן. בדיסק הקבוע, כמו קישורי Google."""
    with _apple_lock:
        try:
            with open(_APPLE_PATH, encoding="utf-8") as f:
                m = json.load(f)
            if not isinstance(m, dict): m = {}
        except Exception:
            m = {}
        m[str(sub)] = {"phone": _last9(phone), "email": (email or "").strip().lower(),
                       "name": name or "", "ts": int(time.time())}
        try:
            with open(_APPLE_PATH, "w", encoding="utf-8") as f:
                json.dump(m, f, ensure_ascii=False)
        except Exception as _e:
            log.warning(f"apple link save failed: {_e}")

_apple_jwks = [None]
def _apple_verify_token(id_token):
    """אימות identityToken: חתימת RS256 מול JWKS של אפל + iss/aud/exp. מחזיר payload או None."""
    try:
        import jwt as _pyjwt
        from jwt import PyJWKClient as _PyJWKClient
    except Exception:
        log.error("apple auth: PyJWT not installed (add PyJWT[crypto] to requirements)")
        return None
    try:
        if _apple_jwks[0] is None:
            _apple_jwks[0] = _PyJWKClient("https://appleid.apple.com/auth/keys", cache_keys=True)
        key = _apple_jwks[0].get_signing_key_from_jwt(id_token)
        return _pyjwt.decode(id_token, key.key, algorithms=["RS256"],
                             audience=APPLE_BUNDLE_ID, issuer="https://appleid.apple.com")
    except Exception as _e:
        log.warning(f"apple auth: token verify failed: {_e}")
        return None

@app.route("/api/auth/apple", methods=["POST"])
def api_auth_apple():
    b = request.get_json(silent=True) or {}
    payload = _apple_verify_token(str(b.get("token") or ""))
    if not payload or not payload.get("sub"):
        return jsonify({"ok": False, "reason": "bad_token"})
    sub = str(payload["sub"])
    email = (payload.get("email") or "").strip().lower()
    name = str(b.get("name") or "").strip()   # השם מגיע מהמכשיר רק בהרשאה הראשונה
    rec = _apple_links_all().get(sub)
    if rec and rec.get("phone"):
        if _is_suspended(rec["phone"]):
            return jsonify({"ok": False, "reason": "suspended"})
        token, out = _g_mint(rec["phone"], "כניסה עם Apple")
        return jsonify({"ok": True, **out})
    # Apple ID שטרם קושר → אימות טלפון חד-פעמי (מקביל לקישור Google)
    alink = _secrets.token_urlsafe(18)
    _appleauth_pending[alink] = {"sub": sub, "email": email, "name": name,
                                 "exp": time.time() + 900}
    return jsonify({"ok": True, "link": alink, "email": email})

@app.route("/api/auth/alink_request", methods=["POST"])
def api_alink_request():
    b = request.get_json(silent=True) or {}
    alink = b.get("alink", ""); phone = _last9(b.get("phone", ""))
    pend = _appleauth_pending.get(alink)
    if not pend or pend["exp"] < time.time():
        return jsonify({"ok": False, "reason": "expired"})
    if not phone:
        return jsonify({"ok": False, "reason": "bad_phone"})
    if not web_role_for(phone) and phone not in _BYPASS_LOGINS:
        return jsonify({"ok": False, "reason": "unknown"})
    if phone in _BYPASS_LOGINS:
        return jsonify({"ok": True})   # חשבון ביקורת — קוד קבוע, אין SMS
    if _is_suspended(phone):
        return jsonify({"ok": False, "reason": "suspended"})
    code = f"{_secrets.randbelow(9000) + 1000}"
    _otp_store[phone] = {"code": code, "exp": time.time() + _OTP_TTL, "tries": 0}
    _sms = f"קוד הכניסה שלך לאפי: {code}\nEffie code: {code}\n(תקף לחמש דקות)"
    if not web_send_sms(phone, _sms):
        return jsonify({"ok": False, "reason": "sms_failed"})
    return jsonify({"ok": True})

@app.route("/api/auth/alink_verify", methods=["POST"])
def api_alink_verify():
    b = request.get_json(silent=True) or {}
    alink = b.get("alink", ""); phone = _last9(b.get("phone", "")); code = str(b.get("code", "")).strip()
    pend = _appleauth_pending.get(alink)
    if not pend or pend["exp"] < time.time():
        return jsonify({"ok": False, "reason": "expired"})
    if phone in _BYPASS_LOGINS and code == _BYPASS_LOGINS[phone]:
        pass
    else:
        rec = _otp_store.get(phone)
        if not rec or rec["exp"] < time.time():
            return jsonify({"ok": False, "reason": "expired"})
        if rec["tries"] >= 5:
            _otp_store.pop(phone, None); return jsonify({"ok": False, "reason": "too_many"})
        if code != rec["code"]:
            rec["tries"] += 1; return jsonify({"ok": False, "reason": "wrong"})
        _otp_store.pop(phone, None)
    _apple_link(pend["sub"], phone, pend.get("email", ""), pend.get("name", ""))
    _appleauth_pending.pop(alink, None)
    token, out = _g_mint(phone, "כניסה עם Apple (קישור ראשון)")
    return jsonify({"ok": True, **out})

@app.route("/api/auth/whoami", methods=["GET", "POST"])
def api_auth_whoami():
    """החזרת תפקיד/שם/טאבים מהטוקן — ל-hydration אחרי כניסת Google ב-deep-link (טוקן בלבד)."""
    s = _web_auth()
    if not s:
        return jsonify({"ok": False, "auth": False}), 401
    out = {"ok": True, "role": s.get("role"), "drole": s.get("drole", ""),
           "name": s.get("name", ""), "phone": _last9(s.get("phone", "")),
           "dev": bool(s.get("dev", False)),
           "tabs": _tabs_for_role(s.get("drole", "")),
           # click2call (10/09): true → הקליינט מחייג דרך המרכזיה; false → tel: ישיר בלי חלון ריק
           "c2c": bool(MAKE_API_TOKEN) and _c2c_enabled_for(s)}
    # 28/10 (אייל): 'חייג' בנכס נולד בחיוג רגיל מהטלפון — מתג בכרטיס החבר בניהול.
    # 04/11 (אייל): ברירת המחדל = חיוג רגיל לכולם; רק newbornPlainDial: False מפורש מחזיר למרכזיה.
    try:
        _ag = _c2c_agent_entry(s)
        out["nbPlainDial"] = not (_ag and _ag.get("newbornPlainDial") is False)
    except Exception:
        out["nbPlainDial"] = True
    # [HOME-BTNS 08/12] 'אתר הנכסים שלי' בבית: השם כפי שהאתר מכיר אותו (לפי הטלפון — גם מנהל שנכנס כ'מנהל'),
    # ומנהל/מתאמת → 'אתר המשרד' (דף הבית של האתר)
    try:
        out["siteName"] = _display_name_for(s.get("name", ""), s.get("phone", "")) or ""
    except Exception:
        out["siteName"] = s.get("name", "") or ""
    try:
        _p9 = _last9(s.get("phone", ""))
        out["siteOffice"] = bool(s.get("role") in ("admin", "coordinator")
                                 or s.get("drole") in ("manager", "developer", "coordinator", "accountant", "secretary")
                                 or (_p9 and _p9 in _coord_ids()[0]))
    except Exception:
        out["siteOffice"] = s.get("role") in ("admin", "coordinator")
    out["recOk"] = True   # [REC-APP 08/12] כל אחד שומע רק את השיחות שלו (מנהל — הכל); נאכף בשרת
    return jsonify(out)

def gcal_create_event(email, summary, description="", start_iso=None, end_iso=None,
                      location=None, tz="Asia/Jerusalem", attendees=None, send_updates="none", color_id=None):
    """יוצר אירוע ביומן הראשי של הסוכן (לפי האימייל המקושר). מחזיר eventId או None.
    attendees = רשימת מיילים שיוזמנו (מקבלים הזמנה במייל אם send_updates='all').
    לעולם לא זורק חריגה — כשל ביומן לא ישבור את הפעולה במערכת.
    start_iso/end_iso = '2026-06-25T17:00:00' לאירוע עם שעה, או '2026-06-25' ליום שלם."""
    try:
        email = (email or "").strip().lower()
        rec = _gauth_all().get(email) or {}
        rt = rec.get("refresh_token")
        if not rt:
            return None
        if rec.get("cal_off"):           # הסוכן כיבה סנכרון יומן
            return None
        access = _g_access_from_refresh(rt)
        if not access:
            return None
        ev = {"summary": summary or "", "description": description or ""}
        if location:
            ev["location"] = location
        if color_id:
            ev["colorId"] = str(color_id)   # צבעי Google: 11 = אדום
        if attendees:
            _at = [{"email": a} for a in attendees if a and "@" in a]
            if _at: ev["attendees"] = _at
        if start_iso and end_iso and "T" in start_iso:
            ev["start"] = {"dateTime": start_iso, "timeZone": tz}
            ev["end"]   = {"dateTime": end_iso, "timeZone": tz}
        elif start_iso:
            ev["start"] = {"date": start_iso[:10]}
            ev["end"]   = {"date": (end_iso or start_iso)[:10]}
        _url = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
        if send_updates and send_updates != "none":
            _url += "?sendUpdates=" + send_updates
        r = requests.post(_url,
            headers={"Authorization": "Bearer " + access, "Content-Type": "application/json"},
            json=ev, timeout=15)
        if r.ok:
            return (r.json() or {}).get("id")
        log.error(f"gcal create {r.status_code}: {(r.text or '')[:200]}")
        if r.status_code == 403 and "insufficient" in (r.text or "").lower():
            _cache_put("gcal_noscope:" + email, rt[-8:])   # [GCAL-SCOPE 09/12] לאזור האישי — בלי בקשה נוספת
        return None
    except Exception as e:
        log.error(f"gcal error: {e}"); return None

def gcal_delete_event(email, event_id):
    """מוחק אירוע מהיומן (ומודיע למוזמנים על הביטול). מחזיר True/False."""
    try:
        email = (email or "").strip().lower()
        rec = _gauth_all().get(email) or {}
        rt = rec.get("refresh_token")
        if not rt or not event_id:
            return False
        access = _g_access_from_refresh(rt)
        if not access:
            return False
        r = requests.delete(
            "https://www.googleapis.com/calendar/v3/calendars/primary/events/" + str(event_id) + "?sendUpdates=all",
            headers={"Authorization": "Bearer " + access}, timeout=15)
        return r.status_code in (200, 204, 404, 410)   # 404/410 = כבר נמחק
    except Exception as e:
        log.error(f"gcal delete: {e}"); return False

def _gcal_status_for_phone(phone):
    """[GCAL-STATUS 11/10] חשבון Google של הסוכן ומצב סנכרון היומן — לאזור האישי.
    אירנה: פגישות נשמרו באפליקציה ולא הגיעו ליומן Google, בלי שום התרעה (gcal_create_event
    מחזיר None בשקט כשאין refresh_token / הטוקן פג). כאן רואים את זה.
    status: none (לא מקושר) · no_token (מקושר בלי הרשאת יומן) · off (הסוכן כיבה) ·
            expired (Google דחתה את הטוקן) · ok."""
    email = _gauth_email_for_phone(phone) if phone else ""
    if not email:
        return {"email": "", "status": "none"}
    rec = _gauth_all().get(email) or {}
    rt = rec.get("refresh_token")
    if not rt:
        return {"email": email, "status": "no_token"}
    if rec.get("cal_off"):
        return {"email": email, "status": "off"}
    ck = "gcal_status:" + email
    c = _cache_get(ck, 600)
    if c is not None and c.get("rt") == rt[-8:]:
        return {"email": email, "status": c["status"]}
    # [GCAL-SCOPE 09/12] הודיה צרויה: מחוברת, אבל בלי הרשאת יומן — האזור האישי הראה 'מסונכרן'.
    # אותה קריאה ל-Google כמו קודם; התשובה כוללת את ההרשאות שניתנו, אז בודקים גם את היומן.
    if _cache_get("gcal_noscope:" + email, 86400) == rt[-8:]:
        return {"email": email, "status": "noscope"}
    st = _g_refresh_status(rt)
    _cache_put(ck, {"rt": rt[-8:], "status": st})
    return {"email": email, "status": st}

@app.route("/api/gcal/test", methods=["GET", "POST"])
def api_gcal_test():
    """בדיקת יומן: יוצר אירוע דמו ביומן של המשתמש המחובר (לאימות שהחיבור עובד)."""
    s = _web_auth()
    if not s:
        return jsonify({"ok": False, "reason": "no_session"}), 401
    email = _gauth_email_for_phone(s.get("phone", ""))
    if not email:
        return jsonify({"ok": False, "reason": "no_google_link (התחבר פעם אחת עם Google)"})
    eid = gcal_create_event(email, "בדיקת Family Bot ✅",
                            "אירוע בדיקה — אם אתה רואה אותו, סנכרון היומן עובד.",
                            start_iso=None, end_iso=None)
    return jsonify({"ok": bool(eid), "eventId": eid, "email": email})

def _loginas_primary_phone(phones, cfg, gauth_email):
    """[LOGINAS-PHONE 05/11] כניסה כסוכן: הטלפון שהסוכן באמת נכנס איתו — לא אחד שרירותי מתוך set.
    (רועי עמור: האזור האישי בכניסה כסוכן הראה 'Google לא מחובר' ונוסח ברירת מחדל, כי הסשן קיבל
    את הטלפון הווירטואלי.) סדר: טלפון עם חשבון Google מקושר → טלפון עם הגדרות אישיות → הקבוע הראשון."""
    ps = sorted(p for p in (phones or ()) if p)
    if not ps:
        return ""
    for p in ps:
        if gauth_email(p):
            return p
    mine = set()
    for k in ("v2_nb_wa_texts", "v2_licenses"):
        mine |= set((cfg or {}).get(k) or {})
    for p in ps:
        if _last9(p) in mine:
            return p
    return ps[0]

@app.route("/api/admin/loginas", methods=["POST"])
def api_admin_loginas():
    """כניסת בדיקה: מנהל מקבל סשן סוכן אמיתי (role=agent) — לא התחזות."""
    s = _web_auth()
    if not s or s["role"] != "admin":
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    name = ((request.get_json(silent=True) or {}).get("name", "") or "").strip()
    if not name:
        return jsonify({"ok": False, "reason": "no_name"}), 400
    phones = _phones_for_name(name)
    try:
        phone = _loginas_primary_phone(phones, _load_config(), _gauth_email_for_phone)
    except Exception:
        phone = sorted(phones)[0] if phones else ""
    # פתרון התפקיד והסקופ של הנבדק — כדי שהטאבים *וגם הנתונים* יוצגו בדיוק כמו בכניסה אמיתית שלו
    _scope, drole = _resolve_roles(_last9(phone)) if phone else ("agent", "agent")
    # 04/10 (אייל: "שמי שמוגדר מנהל יוכל להתחזות לסוכן"): מנהל שאינו בעל המשרד נכנס רק כסוכן/מתאמת —
    # לא כמנהל אחר ולא כבעל המשרד (שם היה מקבל הרשאות מפתח: עריכת הקונפיג, קונסולת המפתח)
    if not _is_dev(s.get("phone", "")):
        if drole not in ("agent", "coordinator") or any(_is_dev(p) for p in phones):
            return jsonify({"ok": False, "reason": "not_agent"}), 403
    token = _secrets.token_urlsafe(24)
    sess = {"phone": phone, "role": _scope, "drole": drole, "name": name, "exp": time.time() + _SESS_TTL}
    # סינון שיחות/נתונים לפי *כל* הטלפונים של הסוכן (כמו ב"צפה כסוכן") — לא רק טלפון אחד שרירותי
    if phones:
        sess["phones"] = [_last9(p) for p in phones if _last9(p)]
    _cc = _coordinators_all()
    if _scope == "coordinator" and _last9(phone) in _cc:
        sess["agents"] = list(_cc[_last9(phone)]["agents"])
        sess["agent_names"] = list(_cc[_last9(phone)]["names"])
    _web_sessions[token] = sess
    _log_activity(s["name"], s["role"], s["phone"], "כניסת בדיקה כסוכן", name)
    return jsonify({"ok": True, "token": token, "role": _scope, "drole": drole,
                    "name": name, "tabs": _tabs_for_role(drole)})

# ── קונסולת מפתח: קריאה/כתיבה של הקונפיג המרכזי (מוגן ל-DEV בלבד) ──────────────
@app.route("/api/dev/config", methods=["GET"])
def api_dev_config_get():
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    return jsonify({"ok": True, "config": _load_config()})

@app.route("/api/dev/config", methods=["POST"])
def api_dev_config_set():
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    body = request.get_json(silent=True) or {}
    cfg = body.get("config")
    if not isinstance(cfg, dict):
        return jsonify({"ok": False, "reason": "bad_config"}), 400
    ok = _save_config(cfg)
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "עדכון הגדרות מערכת")
    return jsonify({"ok": ok})

@app.route("/api/dev/people", methods=["GET"])
def api_dev_people():
    """ספריית סוכנים (קנוני מ'אנשי קשר' + קונפיג) + שמות בחתימות/נכסים שלא מזוהים לאף סוכן."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    cfg = _load_config()
    cfg_roles = cfg.get("roles") or {}
    cfg_by_key = {_name_key(a.get("name", "")): a for a in (cfg.get("agents") or []) if a.get("name")}
    contacts = web_contacts_phone_name()       # {last9: name}
    vmap = fetch_agent_virtual_phones()         # {norm_name: vphone}
    known = {}   # name_key -> {name, phones:set, vphone, aliases:[]}
    for ph, nm in contacts.items():
        k = _name_key(nm)
        if not k: continue
        d = known.setdefault(k, {"name": nm, "phones": set(), "vphone": vmap.get(_norm_name(nm), ""), "aliases": []})
        d["phones"].add(ph)
    alias_keys = {}   # name_key(alias) -> canonical name
    for ag in (cfg.get("agents") or []):
        cn = (ag.get("name") or "").strip()
        if not cn: continue
        k = _name_key(cn)
        d = known.setdefault(k, {"name": cn, "phones": set(), "vphone": ag.get("vphone", ""), "aliases": []})
        if ag.get("phone"): d["phones"].add(_last9(ag["phone"]))
        if ag.get("vphone") and not d["vphone"]: d["vphone"] = ag["vphone"]
        for al in (ag.get("aliases") or []):
            al = (al or "").strip()
            if al:
                d["aliases"].append(al)
                alias_keys[_name_key(al)] = cn
    known_keys = set(known.keys()) | set(alias_keys.keys())
    _removed_keys = _removed_agent_keys()   # שם שנמחק — לא מוצג גם ברשימת הלא-משויכים
    def _scan(names):
        cnt = {}
        for nm in names:
            nm = (nm or "").strip()
            if nm: cnt[nm] = cnt.get(nm, 0) + 1
        out = [{"name": nm, "count": c} for nm, c in cnt.items()
               if _name_key(nm) not in known_keys and _name_key(nm) not in _removed_keys]
        out.sort(key=lambda x: -x["count"])
        return out
    sig_names = [g.get("agent", "") for g in get_signings()]
    list_names = []
    for r in fetch_sheet_rows():
        list_names.append(r.get("סוכן 1", "")); list_names.append(r.get("סוכן 2", ""))
    try:   # [BS-CTRL 06/10] גם שם הסוכן בקונים ("דוד עובדיה" לעומת "דודו עובדיה" — ההודעה לא הגיעה אליו)
        buyer_names = [b.get("agent", "") for b in (_fetch_manual_buyers() or [])]
    except Exception:
        buyer_names = []
    removed = _removed_agent_keys()
    _susp = _suspended_set()
    agents = []
    for v in sorted(known.values(), key=lambda x: x["name"]):
        if _name_key(v["name"]) in removed: continue   # סוכן שנמחק — מוסתר מהספרייה
        role = ""
        for ph in v["phones"]:
            if ph in cfg_roles: role = cfg_roles[ph]; break
        _ce = cfg_by_key.get(_name_key(v["name"]), {})
        agents.append({"name": v["name"], "vphone": v["vphone"],
                       "phones": sorted(p for p in v["phones"] if p),
                       "aliases": v["aliases"], "role": role,
                       "phone": (_ce.get("phone", "") or (sorted(v["phones"])[0] if v["phones"] else "")),
                       "nbRent": bool(_ce.get("newbornRent")),
                       "nbPlain": _ce.get("newbornPlainDial") is not False,   # 04/11: ברירת מחדל דלוק
                       "suspended": bool(set(v["phones"]) & _susp)})
    # חברי צוות שנמחקו — חוזרים עם מונה חתימות, לשחזור מהניהול. בלי זה סוכן שנמחק
    # "נעלם" מכל הרשימות (ספרייה + לא-משויכים) למרות שכבר ביצע חתימות (בקשת אייל 13/07).
    _sig_cnt = {}
    for _nm in sig_names:
        _k = _name_key(_nm)
        if _k: _sig_cnt[_k] = _sig_cnt.get(_k, 0) + 1
    removed_out = [{"name": _nm, "sigs": _sig_cnt.get(_name_key(_nm), 0)}
                   for _nm in (str(x or "").strip() for x in (cfg.get("removedAgents") or [])) if _nm]
    return jsonify({"ok": True, "agents": agents,
                    "unmatchedSignings": _scan(sig_names),
                    "unmatchedListings": _scan(list_names),
                    "unmatchedBuyers": _scan(buyer_names),
                    "removed": removed_out})

@app.route("/api/dev/parity", methods=["GET"])
def api_dev_parity():
    """הרצת parity_check על השרת (שם הסודות כבר בסביבה) — מפתח בלבד.
    מחזיר את הדוח המלא; green=true אומר שבטוח להדליק את דגלי ה-Supabase."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    import io as _io, contextlib as _ctx
    buf = _io.StringIO()
    try:
        import parity_check as _pc
        with _ctx.redirect_stdout(buf):
            code = _pc.main()
        return jsonify({"ok": True, "green": code == 0, "report": buf.getvalue()})
    except Exception as e:
        return jsonify({"ok": False, "report": buf.getvalue(), "error": str(e)[:300]})

@app.route("/api/dev/suspend", methods=["POST"])
def api_dev_suspend():
    """השהיית/שחרור סוכן — מפתח בלבד. מושהה לא יכול לקבל SMS או להיכנס (חיסכון בטווילו)."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    b = request.get_json(silent=True) or {}
    ph = _last9(b.get("phone", ""))
    if not ph:
        return jsonify({"ok": False, "reason": "bad_phone"})
    _res = {}
    def _mut(cfg):   # RMW בטוח (נגד דריסת רקע)
        susp = set(_last9(p) for p in (cfg.get("suspended") or []) if p)
        if b.get("suspend"): susp.add(ph)
        else: susp.discard(ph)
        cfg["suspended"] = sorted(susp)
        _res["on"] = ph in susp
    ok, _ = _config_mutate(_mut)
    if not ok:
        return jsonify({"ok": False, "reason": "save_failed"})
    return jsonify({"ok": True, "suspended": _res.get("on", False)})

@app.route("/api/dev/quiet", methods=["GET", "POST"])
def api_dev_quiet():
    """מתג השתקת התראות (וואטסאפ+פוש) מהקונסולה — מפתח בלבד. env גובר על הכפתור."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    env_forced = bool((os.environ.get("QUIET_MODE") or "").strip())
    if request.method == "POST":
        on = bool((request.get_json(silent=True) or {}).get("on"))
        _quiet_set(on)
        _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""),
                      "השתקת התראות" if on else "הפעלת התראות", "מהקונסולה")
    return jsonify({"ok": True, "on": _quiet_mode(), "env": env_forced, "shabbat": _shabbat_quiet_now()})

def _bbfix_build():
    """תוכנית התיקון על הנתונים החיים (18/10) — קונים, חתימות, נכסי המשרד/שת"פ ומסמכי ההחתמה."""
    idx = _office_prop_index()
    excl = fetch_external_exclusives() or []
    look = {}
    def infos(g):
        k = (g.get("address", ""), g.get("city", ""))
        if k not in look:
            look[k] = [x for x in (_sign_prop_lookup(a.strip(), g.get("city", ""), idx=idx, excl=excl)
                                   for a in str(g.get("address", "") or "").split("|")) if x]
        return look[k]
    docs = {}
    def typed(g):
        b = _sig_price(g.get("budget") or g.get("תקציב"))
        if b:
            return [b]
        m = re.search(r"/s/([\w-]{8,})", str(g.get("commission_pct", "") or ""))
        tok = m.group(1) if m else str(g.get("event_id", "") or "").strip()
        if not tok or tok.isdigit():   # אחרי החתימה event_id = ת"ז הלקוח — אין ממנו מסמך
            return []
        if tok not in docs:
            try:
                j = _signdoc_get(tok) or {}
                docs[tok] = _sign_header_prices((j.get("doc") or {}).get("header", "")) if j.get("found") else []
            except Exception:
                docs[tok] = []
        return docs[tok]
    def desc_for(g, tp):
        inf = infos(g)
        old = next((x["desc"] for x in inf if x.get("desc")), "")
        return (old, _buyer_desc_for(inf, tp)) if old else None
    return _bbfix_plan(_fetch_manual_buyers(), get_signings(), _canon_key, _excl_epoch,
                       lambda g: [_sig_price(x.get("price")) for x in infos(g) if _sig_price(x.get("price"))],
                       typed, desc_for)


@app.route("/api/dev/buyer_budget_fix", methods=["GET", "POST"])
def api_dev_buyer_budget_fix():
    """[18/10 אייל] תיקון חד-פעמי: קונים מהחתמה עם תקציב של נכס אחר באותה כתובת. GET = תצוגה מקדימה,
    POST {rows:[...]} = מתקן רק את השורות שנבחרו ושעדיין בתוכנית. מפתח בלבד."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    try:
        plan = _bbfix_build()
    except Exception as e:
        log.warning(f"buyer budget fix: {e}")
        return jsonify({"ok": False, "reason": "plan_failed"})
    if request.method == "GET":
        return jsonify({"ok": True, "items": plan})
    want = {str(x) for x in ((request.get_json(silent=True) or {}).get("rows") or [])}
    done, failed = [], []
    for it in plan:
        if str(it["row"]) not in want:
            continue
        up = {"row": str(it["row"]), "budget": it["budget_new"], "budget_day": it["date"]}   # הלולאה לא תחזיר את הישן
        if it["search_new"] != it["search_old"]:
            up["search"] = it["search_new"][:480]
        try:
            ok = bool((_buyers_write("updatebuyer", up) or {}).get("ok"))
        except Exception:
            ok = False
        (done if ok else failed).append(it["name"])
    if done:
        _cache_clear("buyers")
        _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "תיקון תקציב קונים מהחתמה",
                      f"{len(done)} קונים: " + ", ".join(done)[:300])
    return jsonify({"ok": True, "done": done, "failed": failed})


@app.route("/api/dev/smstest", methods=["POST"])
def api_dev_smstest():
    """אבחון ספק SMS (Maskyoo/sms.deals) — מפתח בלבד. שולח הודעת בדיקה ומחזיר את
    התשובה הגולמית של הספק, כדי לאתר בעיית IP/שולח/טוקן. שולח למספר של המפתח כברירת מחדל."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    b = request.get_json(silent=True) or {}
    to = (b.get("phone") or s.get("phone", "")).strip()
    dest = _sms_local_il(to)
    out = {"ok": True, "provider": "sms.deals", "dest": dest, "sender": SMS_DEALS_SENDER,
           "token_set": bool(SMS_DEALS_TOKEN), "sender_set": bool(SMS_DEALS_SENDER), "url": SMS_DEALS_URL,
           "token_len": len(SMS_DEALS_TOKEN),
           "token_preview": ((SMS_DEALS_TOKEN[:4] + "…" + SMS_DEALS_TOKEN[-4:]) if len(SMS_DEALS_TOKEN) >= 8 else "?")}
    # ה-IP היוצא בפועל — נבדק כמה פעמים כדי לחשוף אם Render משתמש במאגר כתובות מתחלף
    _ips = []
    for _i in range(6):
        try:
            _ipr = requests.get("https://api.ipify.org", timeout=6)
            if _ipr.status_code < 300 and (_ipr.text or "").strip():
                _ip = (_ipr.text or "").strip()[:60]
                if _ip not in _ips: _ips.append(_ip)
        except Exception:
            continue
    out["outbound_ips"] = _ips
    out["outbound_ip"] = (_ips[0] if _ips else "?")
    if not (SMS_DEALS_TOKEN and SMS_DEALS_SENDER):
        out["ok"] = False; out["reason"] = "not_configured"
        return jsonify(out)
    if not dest:
        out["ok"] = False; out["reason"] = "bad_dest"
        return jsonify(out)
    params  = {"service": "send_sms", "dest": dest, "sender": SMS_DEALS_SENDER, "message": "בדיקת Family Bot", "token": SMS_DEALS_TOKEN}
    headers = {"Authorization": "Bearer " + SMS_DEALS_TOKEN}
    try:
        r = requests.get(SMS_DEALS_URL, params=params, headers=headers, timeout=15)
        low = (r.text or "").lower()
        out["status"] = r.status_code
        out["response"] = (r.text or "")[:600]
        out["sent_ok"] = (r.status_code < 300) and (("message_id" in low) or ("message in action" in low) or ("messageid" in low))
    except Exception as e:
        out["ok"] = False; out["reason"] = str(e)[:240]
    return jsonify(out)

@app.route("/api/dev/alias", methods=["POST"])
def api_dev_alias():
    """שיוך שם לא-מזוהה (איות חלופי) לסוכן קנוני — נשמר בקונפיג, משפיע מיד על ההתאמה."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    body = request.get_json(silent=True) or {}
    alias = (body.get("alias") or "").strip()
    agent = (body.get("agent") or "").strip()
    if not alias or not agent:
        return jsonify({"ok": False, "reason": "missing"}), 400
    def _mut(cfg):   # RMW בטוח (נגד דריסת רקע)
        agents = cfg.setdefault("agents", [])
        entry = next((a for a in agents if _name_key(a.get("name", "")) == _name_key(agent)), None)
        if not entry:
            entry = {"name": agent, "aliases": []}
            agents.append(entry)
        al = entry.setdefault("aliases", [])
        if alias not in al:
            al.append(alias)
    ok, _ = _config_mutate(_mut)
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "שיוך כינוי שם", agent + " ← " + alias)
    return jsonify({"ok": ok})

@app.route("/api/dev/agent_add", methods=["POST"])
def api_dev_agent_add():
    """הוספת סוכן קנוני חדש לקונפיג (כדי שיהיה ניתן לשייך אליו / שיופיע כסוכן מוכר)."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"ok": False, "reason": "missing"}), 400
    def _mut(cfg):   # RMW בטוח (נגד דריסת רקע)
        agents = cfg.setdefault("agents", [])
        if not any(_name_key(a.get("name", "")) == _name_key(name) for a in agents):
            ent = {"name": name, "aliases": []}
            if (body.get("phone") or "").strip():  ent["phone"]  = _last9(body["phone"])
            if (body.get("vphone") or "").strip(): ent["vphone"] = body["vphone"].strip()
            agents.append(ent)
        # אם הסוכן היה מסומן כמחוק (רגיל או לצמיתות) — להחזיר אותו
        cfg["removedAgents"] = [x for x in (cfg.get("removedAgents") or []) if _name_key(x) != _name_key(name)]
        cfg["purgedAgents"] = [x for x in (cfg.get("purgedAgents") or []) if _name_key(x) != _name_key(name)]
    ok, _ = _config_mutate(_mut)
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "הוספת סוכן", name)
    return jsonify({"ok": ok})

@app.route("/api/dev/agent_update", methods=["POST"])
def api_dev_agent_update():
    """עדכון שדות סוכן בקונפיג: מספר וירטואלי, טלפון, וימי השהיה לנכס נולד."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"ok": False, "reason": "missing"}), 400
    def _mut(cfg):   # RMW בטוח (נגד דריסת רקע)
        agents = cfg.setdefault("agents", [])
        entry = next((a for a in agents if _name_key(a.get("name", "")) == _name_key(name)), None)
        if not entry:
            entry = {"name": name, "aliases": []}
            agents.append(entry)
        if "vphone" in body:
            vp = (body.get("vphone") or "").strip()
            if vp: entry["vphone"] = vp
            else: entry.pop("vphone", None)
        if "phone" in body:
            ph = _last9(body.get("phone") or "")
            if ph: entry["phone"] = ph
            else: entry.pop("phone", None)
        if "newbornRent" in body:   # 27/10: השכרות בנכס נולד לסוכן הזה
            if body.get("newbornRent") is True: entry["newbornRent"] = True
            else: entry.pop("newbornRent", None)
        if "newbornPlainDial" in body:   # 28/10: 'חייג' בנכס נולד = חיוג רגיל (בלי המרכזיה)
            if body.get("newbornPlainDial") is True: entry.pop("newbornPlainDial", None)   # 04/11: דלוק = ברירת המחדל
            else: entry["newbornPlainDial"] = False
    ok, _ = _config_mutate(_mut)
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "עדכון סוכן", name)
    return jsonify({"ok": ok})

@app.route("/api/dev/agent_delete", methods=["POST"])
def api_dev_agent_delete():
    """מחיקת סוכן מהקונסולה: מסיר רשומת קונפיג, תפקיד ושיוכי צוות/מתאמת,
    מסתיר אותו מהספרייה (גם אם מקורו ב'אנשי קשר') וחוסם כניסה."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    # מחיקה = בחירה מפורשת של בעל המשרד בלבד (בקשת אייל 13/07): הכפתור חי רק בכרטיס
    # החבר (עם אישור דו-שלבי) — לא בפח של "שמות לא משויכים" (שם נמחק בטעות סוכן בדיקה 4).
    # השם שנמחק נכנס לרשימת "חברי צוות שנמחקו" בניהול — ממנה משחזרים או מוחקים לצמיתות.
    name = ((request.get_json(silent=True) or {}).get("name") or "").strip()
    if not name:
        return jsonify({"ok": False, "reason": "missing"}), 400
    nk = _name_key(name); ck = _canon_key(name)
    phs = set(_phones_for_name(name))
    def _mut(cfg):   # RMW בטוח (נגד דריסת רקע)
        cfg["agents"] = [a for a in (cfg.get("agents") or [])
                         if _name_key(a.get("name", "")) != nk]
        roles = cfg.get("roles") or {}
        for ph in list(roles.keys()):
            if _last9(ph) in phs: roles.pop(ph, None)
        cfg["roles"] = roles
        new_teams = []
        for grp in (cfg.get("teams") or []):
            if not isinstance(grp, list): continue
            members = [m for m in grp if _canon_key(m) != ck]
            if len(members) >= 2: new_teams.append(members)
        cfg["teams"] = new_teams
        new_co = []
        for it in (cfg.get("coordinators") or []):
            if not isinstance(it, dict): continue
            if _canon_key(it.get("coordinator", "")) == ck: continue
            ags = [a for a in (it.get("agents") or []) if _canon_key(a) != ck]
            if ags: new_co.append({"coordinator": it.get("coordinator"), "agents": ags})
        cfg["coordinators"] = new_co
        rem = cfg.get("removedAgents") or []
        if not any(_name_key(x) == nk for x in rem):
            rem.append(name)
        cfg["removedAgents"] = rem
    ok, _ = _config_mutate(_mut)
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "מחיקת סוכן", name)
    return jsonify({"ok": ok})

@app.route("/api/dev/agent_purge", methods=["POST"])
def api_dev_agent_purge():
    """מחיקה לצמיתות מרשימת המחוקים: השם נשאר חסום ומוסתר (purgedAgents) אך לא מוצג
    יותר לשחזור. הרשומות ההיסטוריות בגיליון נשארות. הזמנה מחדש מפורשת עדיין משחררת."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    name = ((request.get_json(silent=True) or {}).get("name") or "").strip()
    if not name:
        return jsonify({"ok": False, "reason": "missing"}), 400
    nk = _name_key(name)
    def _mut(cfg):   # RMW בטוח (נגד דריסת רקע)
        cfg["removedAgents"] = [x for x in (cfg.get("removedAgents") or []) if _name_key(x) != nk]
        pg = cfg.get("purgedAgents") or []
        if not any(_name_key(x) == nk for x in pg):
            pg.append(name)
        cfg["purgedAgents"] = pg
    ok, _ = _config_mutate(_mut)
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "מחיקת סוכן לצמיתות", name)
    return jsonify({"ok": ok})

@app.route("/api/dev/role", methods=["POST"])
def api_dev_role():
    """שיוך תפקיד לאדם (לפי טלפון). ריק = הסרה (חוזר לברירת מחדל)."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    body = request.get_json(silent=True) or {}
    phone = _last9(body.get("phone") or "")
    role = (body.get("role") or "").strip()
    if not phone:
        return jsonify({"ok": False, "reason": "missing"}), 400
    def _mut(cfg):   # RMW בטוח (נגד דריסת רקע)
        roles = cfg.setdefault("roles", {})
        if role in _ROLE_SCOPE:
            roles[phone] = role
        else:
            roles.pop(phone, None)
    ok, _ = _config_mutate(_mut)
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "שיוך תפקיד", role + " ← " + phone)
    return jsonify({"ok": ok})

@app.route("/api/dev/roleperms", methods=["GET", "POST"])
def api_dev_roleperms():
    """מטריצת טאבים לכל תפקיד. GET=קריאה, POST {role, tabs:[...]}=עדכון."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    if request.method == "GET":
        out = {}
        for r in _ROLE_SCOPE:
            out[r] = _tabs_for_role(r)
        return jsonify({"ok": True, "allTabs": _ALL_TABS, "perms": out})
    body = request.get_json(silent=True) or {}
    role = (body.get("role") or "").strip()
    tabs = body.get("tabs")
    if role not in _ROLE_SCOPE or not isinstance(tabs, list):
        return jsonify({"ok": False, "reason": "bad"}), 400
    def _mut(cfg):   # RMW בטוח (נגד דריסת רקע)
        cfg.setdefault("rolePerms", {})[role] = {"tabs": [t for t in tabs if t in _ALL_TABS]}
    ok, _ = _config_mutate(_mut)
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "עדכון הרשאות תפקיד", role)
    return jsonify({"ok": ok})

@app.route("/api/dev/teams", methods=["GET", "POST"])
def api_dev_teams():
    """צוותים (מי רואה את מי). GET=קריאה, POST {teams:[[name,name,...],...]}=שמירה."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    if request.method == "GET":
        return jsonify({"ok": True, "teams": _load_config().get("teams") or []})
    body = request.get_json(silent=True) or {}
    teams = body.get("teams")
    if not isinstance(teams, list):
        return jsonify({"ok": False, "reason": "bad"}), 400
    clean = []
    for grp in teams:
        if isinstance(grp, list):
            members = []
            for m in grp:
                m = str(m).strip()
                if m and m not in members: members.append(m)
            if len(members) >= 2: clean.append(members)
    # RMW בטוח — צוות "נמחק אחרי כמה דקות" כי _mark_joined ברקע דרס את הכתיבה
    def _mut(cfg): cfg["teams"] = clean
    ok, _ = _config_mutate(_mut)
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "עדכון צוותים", str(len(clean)))
    return jsonify({"ok": ok})

@app.route("/api/dev/coordinators", methods=["GET", "POST"])
def api_dev_coordinators():
    """מתאמות (מי רואה אילו סוכנים — חד-כיווני). GET=קריאה,
    POST {coordinators:[{coordinator:name, agents:[name,...]},...]}=שמירה."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    if request.method == "GET":
        cc = _load_config().get("coordinators")
        out = cc if isinstance(cc, list) else []
        return jsonify({"ok": True, "coordinators": out})
    body = request.get_json(silent=True) or {}
    coords = body.get("coordinators")
    if not isinstance(coords, list):
        return jsonify({"ok": False, "reason": "bad"}), 400
    clean = []
    for it in coords:
        if not isinstance(it, dict): continue
        cname = str(it.get("coordinator") or it.get("name") or "").strip()
        if not cname: continue
        agents = []
        for a in (it.get("agents") or []):
            a = str(a).strip()
            if a and a != cname and a not in agents: agents.append(a)
        if agents:
            clean.append({"coordinator": cname, "agents": agents})
    def _mut(cfg): cfg["coordinators"] = clean   # RMW בטוח (נגד דריסת רקע)
    ok, _ = _config_mutate(_mut)
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "עדכון מתאמות", str(len(clean)))
    return jsonify({"ok": ok})

_CONTRACT_TYPES = {
    "buyer_both": "מתעניין — קניה ושכירות",
    "buyer_buy":  "מתעניין — קניה",
    "buyer_rent": "מתעניין — שכירות",
    "seller_both": "בעל נכס — מכירה והשכרה",
    "seller_sell": "בעל נכס — מכירה",
    "exclusive":  "בלעדיות",
    "shtaf":      "שיתוף פעולה (שת״פ)",
}
_PARTIES = """בין הלקוח, שפרטיו המלאים מופיעים לעיל ו/או מי מטעמו
לבין מנהלי המשרד RE/MAX Family, אייל שמול, ת.ז 039627989, מ.ר 20039
ו/או אודי שמול, ת.ז 301055901, מ.ר 313254 ו/או גיל קדם ת.ז 039456868 מ.ר 313369 ו/או אוהד פלד ת.ז 033056938 מ.ר 3156247
והמתווך שפרטיו מופיעים לעיל
ממשרד רימקס פמילי (פמלי נדל"ן והשקעות בע"מ) שכתובתו רח' יגאל בשן 2, ק. ביאליק ח.פ. 515506293 ו/או (פמלי תיווך בע"מ) שושנה דמארי 4, קרית מוצקין ח.פ 515466548
ו/או כל מורשה אחר שהוסמך על ידם לביצוע הזמנה זו (כולם ביחד, להלן: "המתווך")."""

# נוסחי ברירת מחדל (ניתנים לעריכה בקונסולה — config דורס). משתנים: SALE_FEE / RENT_FEE / EXCLUSIVE_FROM / EXCLUSIVE_TO / CON_REF_ID / CON_REF_DATE.
_DEFAULT_CONTRACTS = {
"buyer_both": _PARTIES + """
1. הלקוח מזמין שרותי תיווך מקרקעין מהמתווך, כדי לקבל שירותי תיווך בקשר לנכסים המפורטים לעיל.
2. הלקוח מאשר כי המתווך הציג בפניו את הנכסים המפורטים להלן, והוא מתחייב לדווח למתווך מיד על כל משא ומתן המתנהל עמו ו/או עם שולחו בקשר לאחד או יותר מהנכסים, וכן מיד עם חתימת הסכם מחייב ו/או עם התחייבות לביצוע העסקה, המוקדם מביניהם, ביחס לאחד או יותר מהנכסים להלן.
3. הלקוח מתחייב לשלם למתווך דמי תיווך בשיעור המפורט להלן בסעיף 5 מיד עם חתימת הסכם מחייב ו/או עם התחייבות לביצוע העסקה המוקדם מביניהם, בנוגע לאחד או יותר מהנכסים המפורטים לעיל.
4. הלקוח מתחייב לא למסור לגורם כלשהו מידע שיקבל מהמתווך בנוגע לנכסים שלהלן ומתחייב לפצות את המתווך על כל נזק שייגרם לו באם יפר התחייבות זאת.
5. דמי התיווך שישולמו למתווך כמפורט בסעיף 3 לעיל, יהיו במזומן כדלקמן:
   5.1  בקניה: SALE_FEE ממחיר המכירה הכולל של הנכס, בתוספת מע"מ.
   5.2  בכל מקרה עמלת התיווך בקנייה לא תפחת מ-26,500 ש"ח + מע"מ (עמלת מינימום בנכסים מתחת ל-1,325,000 ש"ח).
   5.3  בהשכרה: דמי שכירות של RENT_FEE בתוספת מע"מ.
   5.4  האמור לעיל בא בנוסף לזכותו של המתווך לגבות דמי תיווך מהמוכר / משכיר.
   5.5  היה ותתפתח עסקה דרך בעל נכס שפרטיו רשומים בפרטי הנכס לעיל עם הקונה הנ"ל, יחוייב בדמי תיווך כמסומן בסעיף 5.1 וגם 5.2.
   5.6  במידה ותיחתם עסקה שלא בידיעת המתווך/משרד התיווך ו/או אי תשלום שכ"ט תוך 30 יום מיום ביצוע העסקה, יפוצה המתווך ב-1% + מע"מ נוספים ללא הוכחת נזק או חודש שכירות נוסף (בשכירות בלבד).
6. הלקוח מאשר כי עם מכירת הנכס ורכישתו על ידי הקונה המתווך יוכל להודיע לציבור כי הנכס נמכר.
7. הלקוח מצהיר כי ידוע לו כי דמי התיווך ייגבו על ידי מנהל המשרד וכנגד חשבונית מס כחוק מטעם פמילי נדל"ן והשקעות בע"מ ו/או פמילי תיווך בע"מ.
8. הלקוח מאשר שהומלץ לו על ידי המתווך להסתייע בשרותי עורך דין ו/או מומחים אחרים לפי העניין והצורך במהלך העסקה.
9. בחתימתי מטה הנני מאשר לחברת רימקס לעדכן אותי בנכסים מוצעים למכירה ועדכונים שוטפים על אופן השיווק אפשרויות מימון בוואטסאפ ובכלל.""",
"buyer_buy": _PARTIES + """
1. הלקוח מזמין שרותי תיווך מקרקעין מהמתווך, כדי לקבל שירותי תיווך בקשר לנכסים המפורטים לעיל.
2. הלקוח מאשר כי המתווך הציג בפניו את הנכסים המפורטים להלן, והוא מתחייב לדווח למתווך מיד על כל משא ומתן המתנהל עמו ו/או עם שולחו בקשר לאחד או יותר מהנכסים, וכן מיד עם חתימת הסכם מחייב ו/או עם התחייבות לביצוע העסקה, המוקדם מביניהם, ביחס לאחד או יותר מהנכסים להלן.
3. הלקוח מתחייב לשלם למתווך דמי תיווך בשיעור המפורט להלן בסעיף 5 מיד עם חתימת הסכם מחייב ו/או עם התחייבות לביצוע העסקה המוקדם מביניהם, בנוגע לאחד או יותר מהנכסים המפורטים לעיל.
4. הלקוח מתחייב לא למסור לגורם כלשהו מידע שיקבל מהמתווך בנוגע לנכסים שלהלן ומתחייב לפצות את המתווך על כל נזק שייגרם לו באם יפר התחייבות זאת.
5. דמי התיווך שישולמו למתווך כמפורט בסעיף 3 לעיל, יהיו במזומן כדלקמן:
   5.1  בקניה: SALE_FEE ממחיר המכירה הכולל של הנכס, בתוספת מע"מ.
   5.2  בכל מקרה עמלת התיווך בקנייה לא תפחת מ-26,500 ש"ח + מע"מ (עמלת מינימום בנכסים מתחת ל-1,325,000 ש"ח).
   5.3  האמור לעיל בא בנוסף לזכותו של המתווך לגבות דמי תיווך מהמוכר / משכיר.
   5.4  היה ותתפתח עסקה דרך בעל נכס שפרטיו רשומים בפרטי הנכס לעיל עם הקונה הנ"ל, יחוייב בדמי תיווך כמסומן בסעיף 5.1 וגם 5.2.
   5.5  במידה ותיחתם עסקה שלא בידיעת המתווך/משרד התיווך ו/או אי תשלום שכ"ט תוך 30 יום מיום ביצוע העסקה, יפוצה המתווך ב-1% + מע"מ נוספים ללא הוכחת נזק או חודש שכירות נוסף (בשכירות בלבד).
6. הלקוח מאשר כי עם מכירת הנכס ורכישתו על ידי הקונה המתווך יוכל להודיע לציבור כי הנכס נמכר.
7. הלקוח מצהיר כי ידוע לו כי דמי התיווך ייגבו על ידי מנהל המשרד וכנגד חשבונית מס כחוק מטעם פמילי נדל"ן והשקעות בע"מ ו/או פמילי תיווך בע"מ.
8. הלקוח מאשר שהומלץ לו על ידי המתווך להסתייע בשרותי עורך דין ושמאי מוסמך ו/או מומחים אחרים טרם ביצוע העסקה.
9. בחתימתי מטה הנני מאשר לחברת רימקס לעדכן אותי בנכסים מוצעים למכירה ועדכונים שוטפים על אופן השיווק אפשרויות מימון בוואטסאפ ובכלל.""",
"buyer_rent": _PARTIES + """
1. הלקוח מזמין שרותי תיווך מקרקעין מהמתווך, כדי לקבל שירותי תיווך בקשר לנכסים המפורטים לעיל.
2. הלקוח מאשר כי המתווך הציג בפניו את הנכסים המפורטים להלן, והוא מתחייב לדווח למתווך מיד על כל משא ומתן המתנהל עמו ו/או עם שולחו בקשר לאחד או יותר מהנכסים, וכן מיד עם חתימת הסכם מחייב ו/או עם התחייבות לביצוע העסקה, המוקדם מביניהם, ביחס לאחד או יותר מהנכסים להלן.
3. הלקוח מתחייב לשלם למתווך דמי תיווך בשיעור המפורט להלן בסעיף 5 מיד עם חתימת הסכם מחייב ו/או עם התחייבות לביצוע העסקה המוקדם מביניהם, בנוגע לאחד או יותר מהנכסים המפורטים לעיל.
4. הלקוח מתחייב לא למסור לגורם כלשהו מידע שיקבל מהמתווך בנוגע לנכסים שלהלן ומתחייב לפצות את המתווך על כל נזק שייגרם לו באם יפר התחייבות זאת.
5. דמי התיווך שישולמו למתווך כמפורט בסעיף 3 לעיל, יהיו במזומן כדלקמן:
   5.1  בשכירות: דמי שכירות של RENT_FEE בתוספת מע"מ.
   5.2  האמור לעיל בא בנוסף לזכותו של המתווך לגבות דמי תיווך מהמשכיר.
   5.3  היה ותתפתח עסקה דרך בעל הנכס שפרטיו רשומים בפרטי הנכס עם הקונה הנ"ל, יחוייב בדמי תיווך כמסומן בסעיף 5.1.
   5.4  במידה ותיחתם עסקה שלא בידיעת המתווך/משרד התיווך, יפוצה המתווך בחודש שכירות נוסף.
6. הלקוח מאשר כי עם מכירת הנכס ורכישתו על ידי הקונה המתווך יוכל להודיע לציבור כי הנכס נמכר.
7. הלקוח מצהיר כי ידוע לו כי דמי התיווך ייגבו על ידי מנהל המשרד וכנגד חשבונית מס כחוק מטעם פמילי נדל"ן והשקעות בע"מ ו/או פמילי תיווך בע"מ.
8. הלקוח מאשר שהומלץ לו על ידי המתווך להסתייע בשרותי עורך דין ו/או מומחים אחרים לפי העניין והצורך במהלך העסקה.
9. בחתימתי מטה הנני מאשר לחברת רימקס לעדכן אותי בנכסים מוצעים למכירה ועדכונים שוטפים על אופן השיווק אפשרויות מימון בוואטסאפ ובכלל.""",
"seller_both": _PARTIES + """
הסכם והזמנה זו מתייחסים לנכס שפרטיו רשומים בנספח להלן וכן לכל עסקת מקרקעין אחרת שתתפתח בעסקה זו.
1. הלקוח מצהיר כי הינו בעל הזכויות המלאות בנכס המקרקעין המתואר לעיל והמהווה חלק בלתי נפרד מהסכם זה (להלן "הנכס") או שהינו מורשה מטעם בעל/י הזכויות למוכרו ו/או להשכירו. הלקוח מצהיר כי הובהר לו כי פרטי הנכס יועמדו לידיעת קונים/שוכרים/מתווכים כדי לקדם את שיווק הנכס וכן שפרטי הנכס שמסר למתווך והרשומים בנספח הינם הפרטים המהותיים, הנכונים והמלאים.
2. הלקוח מתחייב להמציא למתווך מיידית נסח רישום או אישור זכויות מהמנהל ו/או החברה המשכנת, עדכניים.
3. הלקוח ישלם למתווך עבור פעולת התיווך מיד עם חתימת הסכם מחייב למכירת או השכרת הנכס (עד 3 ימי עסקים מחתימת הסכם מחייב) בסכומים המפורטים בסעיף 4.
4. דמי התיווך שהלקוח מתחייב לשלמם בהתאם לאמור בסעיף 3 לעיל יהיו כדלקמן:
   4.1  במכירה SALE_FEE ממחיר המכירה הכולל של הנכס, בתוספת מע"מ.
   4.2  בכל מקרה עמלת התיווך לא תפחת מ-26,500 ש"ח + מע"מ (עמלת מינימום בנכסים מתחת ל-1,325,000 ש"ח).
   4.3  בהשכרה: דמי שכירות של RENT_FEE בתוספת מע"מ.
   4.4  האמור לעיל בא בנוסף לזכותו של המתווך לגבות דמי תיווך מהקונה/שוכר.
   4.5  במידה ותיחתם עסקה שלא בידיעת המתווך/משרד התיווך ו/או אי תשלום שכ"ט תוך 30 יום מיום ביצוע העסקה, יפוצה המתווך ב-1% + מע"מ נוספים ללא הוכחת נזק או חודש שכירות נוסף (בשכירות בלבד).
5. הלקוח מאשר כי עם מכירת הנכס המתווך יוכל להודיע לציבור כי הנכס נמכר.
6. הלקוח מאשר שהומלץ לו על ידי המתווך להסתייע בשירותי עורך דין ו/או מומחים אחרים לפי העניין והצורך במהלך העסקה.
7. הלקוח מצהיר כי ידוע לו כי דמי התיווך ייגבו על ידי מנהל המשרד וכנגד חשבונית מס כחוק מטעם פמילי נדל"ן והשקעות בע"מ ו/או פמילי תיווך בע"מ.
8. בחתימתי מטה הנני מאשר לחברת רימקס לעדכן אותי בנכסים מוצעים למכירה ועדכונים שוטפים על אופן השיווק אפשרויות מימון בוואטסאפ ובכלל.""",
"seller_sell": "",
"exclusive": _PARTIES + """
הסכם זה מהווה חלק בלתי נפרד מהסכם הזמנת שירותי תיווך מספר CON_REF_ID אשר נחתמה בין הצדדים ביום CON_REF_DATE
ומתייחס לנכס שפרטיו רשומים לעיל בהזמנה כאמור (להלן: "הנכס") וכן לכל עסקת מקרקעין אחרת שתתפתח מהסכם והזמנה אלו.
1. הלקוח מצהיר בזאת כי הינו בעל הזכויות המלאות ב"נכס" ומהווה חלק בלתי נפרד מהסכם זה, או שהינו מורשה מטעם בעל/י הזכויות בנכס למוכרו ו/או להשכירו. הלקוח מצהיר כי הובהר לו כי פרטי הנכס יועברו לידיעת קונים/שוכרים/מתווכים כדי לקדם את שיווק הנכס וכן שפרטי הנכס שמסר למתווך והרשומים בנספח הינם הפרטים המהותיים, הנכונים והמלאים.
2. הלקוח מתחייב להמציא למתווך מיידית נוסח רישום או אישור זכויות מהמנהל ו/או החברה המשכנת, עדכניים. הלקוח מייפה בזה את כוחו של המתווך או באי כוחו לפנות ולקבל בשמו ועבורו את כל הידע הדרוש לשיווק הנכס מכל רשות, משרד, עירייה, אדם או גוף כלשהוא ולמסרם ללקוחות פוטנציאליים לצורך שיווק הנכס.
3. הלקוח מזמין מהמתווך שירותי תיווך ומסמיך אותו לפעול עבורו באופן בלעדי לשיווק הנכס לתקופה מיום EXCLUSIVE_FROM ועד יום EXCLUSIVE_TO (להלן: "תקופת הבלעדיות"). עם גמר תקופת הבלעדיות יהווה הסכם זה הזמנת שירותי תיווך רגילה, ללא בלעדיות, של הלקוח מהמתווך. המתווך יוכל אז לשווק את הנכס ואם הנכס יירכש כתוצאה מטיפול המתווך יהיה המתווך זכאי לדמי תיווך כמפורט להלן בסעיף 5.
4. הלקוח ישלם למתווך עבור פעולת התיווך, מיד עם חתימת הסכם מחייב למכירת או השכרת הנכס, דמי תיווך בשיעורים המפורטים בסעיף 5 להלן, וזאת בכל מקרה אם ההסכם ייחתם במהלך תקופת הבלעדיות ובהמשך לסעיף 14ב' לחוק המתווכים. במידה והנכס ימכר/יושכר ע"י המתווך לאחר תקופת הבלעדיות יהיה זכאי המתווך לדמי התיווך בשיעורים המפורטים בסעיף 5.
5. דמי התיווך שהלקוח מתחייב בזה לשלמם, בהתאם לאמור בסעיף 4 לעיל הם בהתאם למפורט ומוסכם בהסכם הזמנת שירותי תיווך מספר CON_REF_ID מיום CON_REF_DATE.
6. הלקוח מצהיר כי ידוע לו כי דמי התיווך ייגבו על ידי המתווך הח"מ וכנגד חשבונית מס כחוק מטעם פמילי נדל"ן והשקעות בע"מ ו/או פמילי תיווך בע"מ.
7. הלקוח מאשר שהומלץ לו ע"י המתווך להסתייע בשרותי עורך דין ו/או מומחים אחרים לפני העניין והצורך במהלך העסקה.
8. המתווך ירכז את כל הפעולות לשיווקו של הנכס בתקופת הבלעדיות. הלקוח מתחייב כי בתקופה זו לא יבקש ו/או יקבל שירותי תיווך לשיווק הנכס מכל מתווך אחר וכי כל קשר ו/או משא ומתן בינו לבין מתווכים אחרים ו/או קונים ו/או שוכרים מיועדים יעשה אך ורק דרך המתווך ובאמצעותו. הלקוח מצהיר כי ידוע לו שהפרת סעיף זה עלולה לפגוע ביכולתו של המתווך, בחוסר תום לב, לשמש כגורם היעיל בעסקה, וכי במקרה של הפרה יהיה המתווך זכאי כפיצוי למלוא העמלה שהייתה מגיעה לו, בנוסף לכיסוי כל נזק אחר אשר נגרם לו כתוצאה מההפרה, בכפוף לסעיף 14 (ב) לחוק המתווכים.
9. הלקוח יביא את עובדת התקשרותו בהסכם זה לידיעת הפונים אליו ישירות ובמיוחד לכל מתווך אחר ו/או קונה ו/או שוכר עמם היה קשור בעבר. כמו כן יביא לסיומה המיידי של כל התחייבות קיימת הסותרת התחייבויותיו עפ"י הסכם זה. המתווך מתחייב לפעול בשקידה, במסירות ובנאמנות ולשתף מתווכים ומשרדי תיווך אחרים במציאת קונים מעוניינים ולבנות ולבצע תכנית שיווקית ופרסומית לקידום שיווק הנכס. כל זאת בהתאם לשיקול דעתו המקצועית ובהתאם למפרט בטופס פעולות שיווקיות המצורף להזמנה זו.
10. מובן וידוע ללקוח בזאת שהלקוח ממנה את המתווך להיות הגורם הפעיל והיחיד שיפעל לקידום מכירת ו/או השכרת הנכס.
11. בחתימתי מטה הנני מאשר לחברת רימקס לעדכן אותי בנכסים מוצעים למכירה ועדכונים שוטפים על אופן השיווק אפשרויות מימון בוואטסאפ ובכלל.""",
"shtaf": "",
}

def _contract_title(ctype):
    return {"buyer_both": "הזמנת שירותי תיווך לקניה/שכירות נכס מקרקעין",
            "buyer_buy": "הזמנת שירותי תיווך לקניית נכס מקרקעין",
            "buyer_rent": "הזמנת שירותי תיווך לשכירות נכס מקרקעין",
            "seller_both": "הזמנת שירותי תיווך למכירת ו/או השכרת נכס מקרקעין",
            "seller_sell": "הזמנת שירותי תיווך למכירת נכס מקרקעין",
            "exclusive": "הזמנת שירותי תיווך בבלעדיות",
            "shtaf": "הסכם שיתוף פעולה"}.get(ctype, "הזמנת שירותי תיווך")

_CONTRACT_FALLBACK = {"seller_sell": "seller_both"}

def _contract_text(ctype):
    """הנוסח האפקטיבי: מה שנשמר ב-config, ואם ריק — ברירת המחדל המוטמעת (עם נפילה הגיונית)."""
    c = (_load_config().get("contracts") or {}).get(ctype)
    if c is not None and str(c).strip() != "":
        return c
    d = _DEFAULT_CONTRACTS.get(ctype, "")
    if d.strip():
        return d
    fb = _CONTRACT_FALLBACK.get(ctype)
    return _DEFAULT_CONTRACTS.get(fb, "") if fb else ""

@app.route("/api/dev/contract", methods=["GET", "POST"])
def api_dev_contract():
    """נוסחי ההסכמים (ניתנים לעריכה במנהל). GET=קריאה, POST {type, body}=שמירה."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    if request.method == "GET":
        eff = {t: _contract_text(t) for t in _CONTRACT_TYPES}
        return jsonify({"ok": True, "types": _CONTRACT_TYPES, "contracts": eff})
    body = request.get_json(silent=True) or {}
    ctype = (body.get("type") or "").strip()
    text = body.get("body")
    if ctype not in _CONTRACT_TYPES or not isinstance(text, str):
        return jsonify({"ok": False, "reason": "bad"}), 400
    def _mut(cfg):   # RMW בטוח (נגד דריסת רקע)
        cfg.setdefault("contracts", {})[ctype] = text
    ok, _ = _config_mutate(_mut)
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "עדכון נוסח הסכם", _CONTRACT_TYPES.get(ctype, ctype))
    return jsonify({"ok": ok})

@app.route("/api/sign/contract")
def api_sign_contract():
    """נוסח ההסכם לסוכן (לא רק למפתח) — לשימוש במסך החתימה."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    t = (request.args.get("type") or "buyer_both").strip()
    return jsonify({"ok": True, "type": t, "body": _contract_text(t), "title": _contract_title(t), "types": _CONTRACT_TYPES})

@app.route("/api/sign/validate_id")
def api_sign_validate_id():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    return jsonify({"ok": True, "valid": _valid_il_id(request.args.get("id", ""))})

def _eff_agent_ctx(s):
    """(name, phones, is_all) של הסוכן האפקטיבי לבקשה (כולל צפייה-כסוכן + צוות)."""
    name = s.get("name", "")
    as_name = request.args.get("as", "").strip() if s.get("role") in ("admin", "coordinator") else ""
    if as_name: name = as_name
    phs = set(_phones_for_name(name))
    if s.get("phone"): phs.add(_last9(s["phone"]))
    t = _team_for(name)
    if t: phs |= t[0]
    is_all = (s.get("role") == "admin" and not as_name)
    return name, phs, is_all

@app.route("/api/sign/clients")
def api_sign_clients():
    """לקוחות לבחירה — המתקשרים בהיסטוריית השיחות של הסוכן (טלפון + תאריך אחרון)."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    name, phs, is_all = _eff_agent_ctx(s)
    calls = web_fetch_raw("שיחות")
    if not is_all and phs:
        calls = [c for c in calls if _last9(c.get("agent_phone", "")) in phs]
    seen = {}
    for c in sorted(calls, key=lambda c: _epoch_from_iso(c.get("received_at", "")), reverse=True):
        ph = _last9(c.get("caller_phone", ""))
        if not ph or ph in seen: continue
        disp = _il_phone(c.get("caller_phone", ""))[0]
        seen[ph] = {"phone": disp, "date": (_fmt_il_dt(c.get("received_at", "")) or "")[:10]}
        if len(seen) >= 200: break
    return jsonify({"ok": True, "clients": list(seen.values())})

@app.route("/api/sign/properties")
def api_sign_properties():
    """נכסים לבחירה — המודעות של הסוכן (כתובת + מחיר)."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    name, phs, is_all = _eff_agent_ctx(s)
    if request.args.get("all") == "1":   # השלמה אוטומטית מכל מודעות המשרד (לא רק של הסוכן)
        is_all = True
    rows = fetch_sheet_rows()
    out, seen = [], set()
    for r in rows:
        if not is_all and not _agent_owns_row(r, name, phs): continue
        street = (r.get("רחוב1", "") or r.get("רחוב", "") or r.get("כתובת", "") or "").strip()
        house = (r.get("מספר בית", "") or r.get("מס בית", "") or r.get("מס' בית", "") or r.get("בית", "") or "").strip()
        if street and house and house not in street.split():
            street = (street + " " + house).strip()
        city = (r.get("עיר / ישוב", "") or r.get("עיר", "") or r.get("ישוב", "") or "").strip()
        addr = ", ".join([x for x in [street, city] if x])
        if not addr or addr in seen: continue
        seen.add(addr)
        out.append({"address": addr, "price": (r.get("מחיר", "") or "").strip(),
                    "type": (r.get("סוג נכס", "") or "").strip(),
                    "rooms": (r.get("חדרים", "") or "").strip(),
                    "size": (r.get('מ"ר', "") or r.get("מ״ר", "") or "").strip()})
        if len(out) >= 300: break
    return jsonify({"ok": True, "properties": out})

def _sign_split_excl(docs, excl_i, token, token2):
    """בלעדיות = הסכם נפרד (דרישה משפטית, 16/07): מסמך המוכר (token) ומסמך הבלעדיות (token2).
    מספר הסכם המוכר נשתל בשורת "מספר ___" שבגוף הבלעדיות ובכותרתה; שרשור סימטרי בין השניים.
    משותף לשליחה מרחוק ולהחתמה במקום (07/10, אייל: "שיהיו 2 נפרדים"). → (docs1, docs2)"""
    _num1 = "%05d" % ((sum(ord(c) for c in token) * 7) % 90000 + 10000)   # אותה נוסחת מספר של עמוד הצפייה
    _d2 = dict(docs[excl_i])
    # כל המופעים של "מספר ____" (המבוא + סעיף 5), עמיד לתווי כיווניות נסתרים ולקו מקוף/מפריד
    _b2, _nsub = re.subn(r"(מספר|מס['׳]?)[\s‎‏‪-‮]*[_–—־]{2,}",
                         "\\g<1> " + _num1, str(_d2.get("body", "")))
    if _nsub:
        _d2["body"] = _b2
        log.info(f"sign split: seller number injected into {_nsub} blank(s) in exclusivity body")
    else:
        log.warning("sign split: exclusivity number blank not found in contract body — number shown in title only")
    _d2["title"] = str(_d2.get("title", "")).strip() + " · להסכם מס' " + _num1
    docs1 = [dict(d) for i, d in enumerate(docs) if i != excl_i]
    docs1[0]["next_token"] = token2
    docs1[0]["next_title"] = str(docs[excl_i].get("title", "")).strip() or "הסכם בלעדיות"
    # שרשור סימטרי (05/08): לקוח שנכנס מקישור הבלעדיות (ה-SMS הכפול) מנותב
    # אחרי חתימתה גם להסכם המוכר — בלי זה חצי מהזוג נשאר "ממתין לחתימה"
    _d2["next_token"] = token
    _d2["next_title"] = str(docs1[0].get("title", "")).strip() or "הסכם מוכר"
    return docs1, [_d2]

@app.route("/api/sign/submit", methods=["POST"])
def api_sign_submit():
    """שמירת חתימה דיגיטלית → רשומה בגליון 'חתימות' (נכנס לדוחות) + שמירת המסמך לצפייה."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    body = request.get_json(silent=True) or {}
    docs = body.get("docs") or []
    agent = (body.get("agent") or s.get("name", "")).strip()
    client = (body.get("client") or "").strip()
    cid = re.sub(r"\D", "", (body.get("cid") or ""))
    address = (body.get("address") or "").strip()
    phone = (body.get("phone") or "").strip()
    notes = (body.get("notes") or "").strip()
    signature = body.get("signature") or ""
    header = body.get("header") or ""
    if not docs:
        return jsonify({"ok": False, "reason": "no_docs"}), 400
    if not cid:
        return jsonify({"ok": False, "reason": "no_id"}), 400
    # פיצול כתובת לרחוב + עיר (כמו בגליון: address נפרד מ-city)
    city = ""
    if "|" in address:
        pass  # מתעניין על כמה נכסים — לא מפצלים לעיר
    elif "," in address:
        _p = address.rsplit(",", 1)
        address, city = _p[0].strip(), _p[1].strip()
    else:
        _c = _detect_city(address)
        if _c and _c != "אחר": city = _c
    import datetime as _dt
    try:
        from zoneinfo import ZoneInfo
        now_iso = _dt.datetime.now(ZoneInfo("Asia/Jerusalem")).isoformat()
    except Exception:
        now_iso = _dt.datetime.utcnow().isoformat()
    eid = cid if cid else ("SIGN%d" % int(time.time() * 1000))   # event_id = ת"ז הלקוח (משותף לכל מסמכי החתימה)
    token = _secrets.token_urlsafe(12)
    base = (os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/")
    link = base + "/s/" + token
    # 07/10 (אייל: "לוחץ על הבלעדיות ומקבל את הסכם התיווך הרגיל" → "שיהיו 2 נפרדים"): גם בהחתמה
    # במקום הבלעדיות = מסמך נפרד עם קישור משלו, כמו בשליחה מרחוק. אותה חתימה לשני המסמכים.
    token2 = link2 = ""
    _excl_i = next((i for i, d in enumerate(docs)
                    if "OWNER_EXCLUSIVE" in str(d.get("deal_type", "")).upper()), None)
    if _excl_i is not None and len(docs) >= 2:
        token2 = _secrets.token_urlsafe(12)
        link2 = base + "/s/" + token2
        docs1, docs2 = _sign_split_excl(docs, _excl_i, token, token2)
    else:
        docs1, docs2 = list(docs), None
    # ⚡ מהירות (בקשת אייל 13/07): סינכרוני רק שמירת המסמך החתום (חיוני); שורות
    # הגיליון, הקונה, הפוש וה-SMS לסוכן — ברקע. _recent_signs_add שומר נראות מיידית.
    _sprices = _sign_header_prices(header)   # 14/10: המחיר שהסוכן הקליד בטופס
    recs = []
    for d in docs:
        _is_x = bool(token2) and "OWNER_EXCLUSIVE" in str(d.get("deal_type", "")).upper()
        _srec = {"event_id": eid, "deal_type": d.get("deal_type", ""), "agent": agent,
                 "client_name": client, "phone": phone, "address": address, "city": city,
                 "commission_pct": (link2 if _is_x else link), "received_at": now_iso, "notes": notes}
        _srec.update(_sign_terms(body.get("terms"), d.get("deal_type", ""), _sprices))   # מחיר/עמלה/בלעדיות עד — לכל סוג הסכם
        recs.append(_srec)
    doc_saved = False; doc_resp = ""
    try:   # שמירת המסמך לעמוד הציבורי (טוקן → הסכם + חתימה) — סינכרוני, זה המסמך החתום
        jd = _signdoc_save({
            "doc_token": token, "event_id": eid, "status": "signed",
            "header": header, "docs": _json.dumps(docs1, ensure_ascii=False),
            "signature": signature, "signed_at": now_iso})
        doc_saved = bool(jd and jd.get("ok"))
        doc_resp = str(jd)[:200] if jd is not None else "None (אין תגובה)"
        if doc_saved and docs2 is not None:
            jd2 = _signdoc_save({
                "doc_token": token2, "event_id": eid, "status": "signed",
                "header": header, "docs": _json.dumps(docs2, ensure_ascii=False),
                "signature": signature, "signed_at": now_iso})
            if not (jd2 and jd2.get("ok")):
                doc_saved = False
                doc_resp = "excl: " + (str(jd2)[:180] if jd2 is not None else "None (אין תגובה)")
    except Exception as _e:
        doc_saved = False; doc_resp = "EXC: " + str(_e)[:160]
    if doc_saved:
        for _r in recs:
            _recent_signs_add(_r)   # נראות מיידית במסך החתימות
    s_name, s_role, s_phone = s.get("name", ""), s.get("role", ""), s.get("phone", "")
    def _sign_submit_bg():
        try:
            _sign_rows_to_supabase(recs)   # 22/09: כל טופס בשורה משלו ב-Supabase (הזוג לא נבלע בסנכרון)
            for _r in recs:
                _buyers_apps_post("addsigning", _r)
            _cache_clear("signings_sheet")
            _cache_clear("raw:חתימות:01/01/2020:31/12/2099")
            _log_activity(s_name, s_role, s_phone, "החתמה דיגיטלית", (client + " · " + address).strip(" ·"))
            # רק חתימת קונה (לא מוכר/בלעדיות) נכנסת אוטומטית ל"קונים שלי" של הסוכן
            if any(str(d.get("deal_type", "")).startswith("CLIENT") for d in docs):
                _add_buyer_from_signing(agent, client, phone, address, "מהחתמה דיגיטלית",
                                        price="|".join(str(x) for x in _sprices),
                                        deal_kind=("rent" if any("RENT" in str(d.get("deal_type", "")).upper() for d in docs) else "sale"))
            # פוש לכל המנהלים על חתימה חדשה (17/11 אייל: בלי SMS לסוכן — הוא מקבל וואטסאפ)
            _notify_managers_signing("נחתם", client, agent, address)
            # עותק ללקוח (החתמה במקום — בקשת אייל 05/08): קישור להסכם החתום שלו.
            # בהחתמה מרחוק הלקוח כבר מחזיק את הקישור; כאן הוא חתם על מכשיר הסוכן.
            try: _send_client_signed_copy(phone, client, link, link2)   # SMS + וואטסאפ
            except Exception: pass
        except Exception as _bge:
            log.error(f"sign submit bg error: {_bge}")
    if doc_saved:   # נכשל = הסוכן ינסה שוב — לא כותבים שורות שיוכפלו בניסיון הבא
        import threading as _thr
        _thr.Thread(target=_sign_submit_bg, daemon=True).start()
    return jsonify({"ok": doc_saved, "event_id": eid, "link": link, "link2": link2, "doc_saved": doc_saved, "doc_resp": doc_resp})

def _sign_now_iso():
    import datetime as _dt
    try:
        from zoneinfo import ZoneInfo
        return _dt.datetime.now(ZoneInfo("Asia/Jerusalem")).isoformat()
    except Exception:
        return _dt.datetime.utcnow().isoformat()

# ── זיהוי נכס מהחתמה בנכסי המשרד/שת"פ + ממוצע נצפים (בקשת אייל 13/07) ──────────
def _sign_addr_key(s):
    """מפתח השוואת כתובות: אותיות/ספרות בלבד — עמיד לפסיקים, גרשים, רווחים וקריית/קרית."""
    return re.sub(r"[^א-ת0-9a-z]", "", str(s or "").lower().replace("קריית", "קרית"))

def _office_prop_index():
    """אינדקס מפתח-כתובת → שורת נכס מגיליון המשרד. cache 60ש' — נבנה פעם, לא פר-בקשה."""
    c = _cache_get("sign_office_idx", 60)
    if c is not None:
        return c
    idx = {}
    for r in fetch_sheet_rows():
        street = (r.get("כתובת", "") or r.get("רחוב1", "") or r.get("רחוב", "") or "").strip()
        house = (r.get("מספר בית", "") or r.get("מס בית", "") or r.get("מס' בית", "") or r.get("בית", "") or "").strip()
        if street and house and house not in street.split():
            street = (street + " " + house).strip()
        if not street:
            continue
        city = (r.get("עיר / ישוב", "") or r.get("עיר", "") or "").strip()
        idx.setdefault(_sign_addr_key(street + city), r)
        idx.setdefault(_sign_addr_key(street), r)   # חתימות נשמרות לעיתים בלי עיר
    _cache_put("sign_office_idx", idx)
    return idx

def _excl_key_list():
    """שת"פ עם מפתח-כתובת מחושב מראש: [(key, row)]. cache 300ש' (כמו מקור השת"פ).
    ⚡ ביצועים: בלי זה _sign_prop_lookup טיקנן את כל השת"פ מחדש בכל קריאה —
    ~200K הפעלות regex לבקשת /api/signatures אחת (סעיף 2 בדוח הביצועים 14/07)."""
    c = _cache_get("excl_key_list", 300)
    if c is not None:
        return c
    out = []
    for r in (fetch_external_exclusives() or []):
        ks = _sign_addr_key(r.get("street", ""))
        if ks:
            out.append((ks, r))
    _cache_put("excl_key_list", out)
    return out

def _price_int(v):
    d = re.sub(r"[^0-9]", "", str(v or ""))
    return int(d) if d else 0

def _office_prop_desc(r):
    """תיאור נכס משרד לשדה 'מה מחפש' של הקונה — סוג · חדרים · מ"ר · קומה · שכונה · עיר · עד מחיר."""
    size = (r.get('מ"ר', "") or r.get("מ״ר", "") or "").strip()
    parts = [(r.get("סוג נכס", "") or "").strip(),
             ((r.get("חדרים", "") or "").strip() + " חדרים") if (r.get("חדרים", "") or "").strip() else "",
             (size + ' מ"ר') if size else "",
             ("קומה " + (r.get("קומה", "") or "").strip()) if (r.get("קומה", "") or "").strip() else "",
             (r.get("שכונה", "") or "").strip(),
             (r.get("עיר / ישוב", "") or r.get("עיר", "") or "").strip()]
    p = _price_int(r.get("מחיר", ""))
    if p:
        parts.append("עד {:,}".format(p))
    return " · ".join([x for x in parts if x])

def _sign_prop_lookup(address, city="", idx=None, excl=None):
    """מזהה את נכס החתימה — קודם בנכסי המשרד, אחר-כך בשת"פ.
    מחזיר {desc, price, src} או None. idx/excl ניתנים להעברה כדי לא לבנות מחדש בלולאה."""
    addr = str(address or "").strip()
    if not addr:
        return None
    if idx is None:
        idx = _office_prop_index()
    k_city = _sign_addr_key(addr + str(city or ""))
    k = _sign_addr_key(addr)
    r = idx.get(k_city) or idx.get(k)
    if r:
        return {"desc": _office_prop_desc(r), "price": _price_int(r.get("מחיר", "")), "src": "משרד"}
    if len(k) < 6:   # כתובת קצרה מדי — התאמת-הכלה בשת"פ תיתן זיהויי שווא
        return None
    # שת"פ — מהרשימה המטוקננת-מראש (cache); הפרמטר excl נשמר לתאימות אך אינו נדרש עוד
    for ks, r in _excl_key_list():
        if (k in ks or ks in k):
            desc = " · ".join([x for x in [
                str(r.get("dest", "") or "").strip(),
                str(r.get("desti", "") or "").strip()[:120]] if x])
            p = _price_int(r.get("price", ""))
            if p:
                desc = (desc + " · " if desc else "") + "עד {:,}".format(p)
            return {"desc": desc, "price": p, "src": 'שת"פ'}
    return None

def _client_view_prices(client, kind="sale", idx=None, excl=None, sigs=None):
    """מחירי כל הנכסים שהלקוח חתם עליהם (טפסי מתעניין CLIENT_*), מופרד מכירה/שכירות
    כדי שממוצע קנייה לא יתערבב בשכר-דירה. לפי זיהוי הכתובת בנכסי המשרד/שת"פ."""
    ck = _canon_key(client)
    if not ck:
        return []
    if sigs is None:
        try:
            sigs = get_signings()
        except Exception:
            return []
    if idx is None:
        idx = _office_prop_index()
    prices = []
    for g in sigs:
        dt = str(g.get("deal_type", "")).upper()
        if not dt.startswith("CLIENT"):
            continue
        if ("RENT" in dt) != (kind == "rent"):
            continue
        if _canon_key(g.get("client_name", "")) != ck:
            continue
        for part in str(g.get("address", "") or "").split("|"):
            info = _sign_prop_lookup(part.strip(), g.get("city", ""), idx=idx, excl=excl)
            if info and info.get("price"):
                prices.append(info["price"])
    return prices

def _seen_norm(a):
    t = str(a or "").replace("קריית", "קרית")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", t)).strip()

def _summary_add_seen(summary, seen):
    """[01/10 אייל] מוסיף לסיכום האוטומטי ("מהחתמת…") כתובות שהלקוח ראה ושעוד לא מופיעות בו.
    סיכום שהסוכן כתב / סיכום שיחה — לא נוגעים. → סיכום חדש או None. (תאום של ibs_seen_summary)"""
    sm = str(summary or "").strip()
    if not sm.startswith("מהחתמת"):
        return None
    have = _seen_norm(sm)
    add, _k = [], set()
    for a in seen or []:
        k = _seen_norm(a)
        if k and k not in have and k not in _k:
            _k.add(k); add.append(str(a).strip())
    if not add:
        return None
    return (sm + (" · ראה גם: " if "ראה" in sm else " · ראה: ") + "; ".join(add))[:480]

def _sig_price(v):
    """מחיר מחתימה ("1,220,000" / "1220000.0" / "4,000") → int; לא-מספר → 0.
    (שם נפרד: _price_int המקורי משמש את זיהוי נכסי המשרד — לא לדרוס אותו.)"""
    d = re.sub(r"[^\d.]", "", str(v or ""))
    try:
        return max(0, int(float(d))) if d else 0
    except ValueError:
        return 0

def _sign_row_prices(g, idx=None, excl=None):
    """מחירי הנכסים בשורת חתימה: התקציב שפיירברי שולח (budget), אחרת זיהוי הכתובות בנכסי המשרד/שת"פ."""
    b = _sig_price(g.get("budget") or g.get("תקציב"))
    if b:
        return [b]
    out = []
    for part in str(g.get("address", "") or "").split("|"):
        info = _sign_prop_lookup(part.strip(), g.get("city", ""), idx=idx, excl=excl)
        if info and _sig_price(info.get("price")):
            out.append(_sig_price(info.get("price")))
    return out

def _client_last_sign_budget(client, kind="sale", idx=None, excl=None, extra=None, sigs=None, extra_ts=None, agent=""):
    """[20/10 אייל: 'התקציב בדיוק כמו ההחתמה האחרונה של הלקוח, ואם חתם באותו טופס על כמה נכסים — ממוצע']
    החתימה האחרונה = הטופס האחרון (לפי זמן החתימה), לא כל חתימות היום. extra = מחירי החתימה שמעבדים עכשיו,
    בזמן שלה (extra_ts; ברירת מחדל עכשיו) — עד 20/10 הלולאה ייחסה כל חתימה ישנה ל'היום' והישנה גברה (בוריס
    גולדברג). agent — רק חתימות של הסוכן הזה (קונה אחד לכל סוכן). → (ממוצע או 0, 'YYYY-MM-DDTHH:MM:SS' או '')."""
    import datetime as _dtb
    try:
        from zoneinfo import ZoneInfo as _ZB
        _tz = _ZB("Asia/Jerusalem")
    except Exception:
        _tz = None
    ck, ak = _canon_key(client), _canon_key(agent) if agent else ""
    forms = {}
    if ck:
        if sigs is None:
            try:
                sigs = get_signings()
            except Exception:
                sigs = []
        for g in sigs or []:
            dt = str(g.get("deal_type", "") or "").upper()
            if not dt.startswith("CLIENT") or (("RENT" in dt) != (kind == "rent")):
                continue
            if _canon_key(g.get("client_name", "")) != ck:
                continue
            if ak and _canon_key(g.get("agent", "")) != ak:
                continue
            e = _excl_epoch(g.get("received_at", ""))
            if not e:
                continue
            ps = [p for p in _sign_row_prices(g, idx, excl) if p]
            if ps:
                forms.setdefault(int(e), set()).update(ps)
    cur = [p for p in (_sig_price(x) for x in (extra or [])) if p]
    if cur:
        import time as _tmb
        t = int(extra_ts) if extra_ts else int(_tmb.time())
        # החתימה שמעבדים כבר ברשימה (אותו טופס, עד דקה הפרש) — לא טופס נוסף
        near = [k for k in forms if abs(k - t) <= 60]
        forms.setdefault(near[0] if near else t, set()).update(cur)
    if not forms:
        return 0, ""
    last = max(forms)
    vals = sorted(forms[last])
    return sum(vals) // len(vals), _dtb.datetime.fromtimestamp(last, _tz).strftime("%Y-%m-%dT%H:%M:%S")


def _budget_key_newer(new, old):
    """[20/10] לעדכן את תקציב הקונה? רק מטופס חדש יותר (עריכה ידנית נשמרת עד הטופס הבא).
    ערך ישן בלי שעה (רק יום — מלפני 20/10, נכתב לפעמים בטעות ע"י הלולאה) — מתעדכן פעם אחת."""
    new, old = str(new or ""), str(old or "")
    if not new:
        return False
    if not old or "T" not in old:
        return True
    return new > old

def _merge_buyer_search(r, desc, budget_txt=""):
    """קונה קיים שחתם על נכס נוסף — מוסיף את תיאור הנכס ל'מה מחפש' (בלי לדרוס טקסט של הסוכן)."""
    try:
        if not desc or not r.get("row"):
            return
        old = str(r.get("search", "") or "").strip()
        if _sign_addr_key(desc) and _sign_addr_key(desc) in _sign_addr_key(old):
            return   # התיאור הזה כבר שם
        up = {"row": str(r.get("row")), "search": ((old + " · " + desc).strip(" ·") if old else desc)[:480]}
        if budget_txt:
            up["budget"] = budget_txt   # ממוצע נצפים מעודכן — ייקלט אם ה-Apps Script תומך, יתעלם אחרת
        j = _buyers_write("updatebuyer", up)
        if j and j.get("ok"):
            _cache_clear("buyers")
    except Exception:
        pass

def _sign_terms(terms, deal_type, prices):
    """[CRM 19/10 אייל: 'לראות את התקציב גם במוכר ובבלעדיות, עד איזה תאריך וכמה עמלה'] התנאים מטופס ההחתמה
    → שדות בשורת החתימה: מחיר/תקציב (ממוצע המחירים שהוקלדו — לכל סוג הסכם), עמלה (או חודשי שכירות),
    ותקופת הבלעדיות (רק בטופס הבלעדיות). עד 40 תווים לשדה."""
    out = {}
    if prices:
        out["budget"] = str(sum(prices) // len(prices))
    t = terms if isinstance(terms, dict) else {}
    cap = lambda v: str(v or "").strip()[:40]
    dt = str(deal_type or "").upper()
    fee = cap(t.get("rent")) if "RENT" in dt and t.get("rent") else cap(t.get("fee"))
    if fee:
        out["fee"] = fee
    if "EXCLUSIVE" in dt:
        for k in ("excl_from", "excl_to"):
            if cap(t.get(k)):
                out[k] = cap(t.get(k))
    return out


def _sign_header_prices(header):
    """[14/10 אייל] המחירים שהסוכן הקליד בטופס ההחתמה (שורות 'מחיר מבוקש' בכותרת ההסכם) → [int]."""
    return [p for p in (_sig_price(x.get("price")) for x in (_parse_sign_header(header).get("props") or [])) if p]


def _buyer_desc_for(infos, cur):
    """תיאור הנכס ל'מה מחפש' של הקונה. [14/10 אייל: 'למה התקציב 2,480,000 אם נדב שלח 1,830,000?']
    כתובת של בניין עם כמה דירות (אהוד מנור 13) מזהה לפעמים דירה אחרת: כשהמחיר שהוקלד רחוק ביותר מ-15%
    ממחיר המודעה שזוהתה — רק המיקום (בלי חדרים/מ"ר/מחיר של הדירה האחרת) + 'עד <המחיר שהוקלד>'."""
    info = next((x for x in (infos or []) if x.get("desc")), None)
    if not info:
        return ""
    lp = int(info.get("price") or 0)
    if not cur or not lp:
        return info["desc"]
    avg = sum(cur) // len(cur)
    if abs(lp - avg) <= 0.15 * avg:
        return info["desc"]
    parts = [x.strip() for x in str(info["desc"]).split("·") if x.strip() and not re.search(r"\d", x)]
    return " · ".join(parts + ["עד {:,}".format(avg)])


def _bbfix_plan(buyers, sigs, canon, epoch, listing_prices, typed_prices, desc_for, tol=0.15):
    """[18/10 אייל: 'חתם על 1,790,000 — למה 2,350,000?'] קונים שנוצרו מהחתמה לפני התיקון של 14/10 קיבלו
    תקציב/תיאור של נכס אחר באותה כתובת. מתקנים רק כשבטוח: התקציב שווה (±1%) למחיר המודעה שזוהתה
    בחתימה האחרונה של הלקוח אצל אותו סוכן, והמחיר שהוקלד בטופס רחוק ממנו ביותר מ-15%.
    תקציב שהסוכן ערך ידנית — לא נוגעים. התיאור מוחלף רק כשהוא מכיל את התיאור האוטומטי (desc_for)."""
    import datetime as _dtf
    out = []
    for b in buyers or []:
        bk, ak = canon(b.get("name", "")), canon(b.get("agent", ""))
        if not bk or not ak:
            continue
        days = {}
        for g in sigs or []:
            dt = str(g.get("deal_type", "") or "").upper()
            if not dt.startswith("CLIENT") or "RENT" in dt:
                continue
            if canon(g.get("client_name", "")) != bk or canon(g.get("agent", "")) != ak:
                continue
            e = epoch(g.get("received_at", ""))
            if e:
                days.setdefault(_dtf.datetime.fromtimestamp(e).strftime("%Y-%m-%d"), []).append(g)
        if not days:
            continue
        day = days[max(days)]
        lp = [p for g in day for p in listing_prices(g) if p]
        B = _sig_price(b.get("budget"))
        if not lp or not B or abs(B - sum(lp) // len(lp)) > 0.01 * (sum(lp) // len(lp)):
            continue   # התקציב לא בא מהמודעה (הסוכן ערך / אין זיהוי) — לא נוגעים; גם חוסך קריאת מסמכים
        L = sum(lp) // len(lp)
        typed = {id(g): [p for p in typed_prices(g) if p] for g in day}
        tp = [p for v in typed.values() for p in v]
        if not tp:
            continue
        T = sum(tp) // len(tp)
        if abs(L - T) <= tol * T:
            continue
        search = str(b.get("search", "") or "")
        new_search = search
        for g in day:
            r = desc_for(g, typed[id(g)]) if typed[id(g)] else None
            if r and r[0] and r[0] in new_search and r[1] != r[0]:
                new_search = new_search.replace(r[0], r[1])
        out.append({"row": b.get("row"), "name": b.get("name", ""), "agent": b.get("agent", ""), "date": max(days),
                    "address": " | ".join(str(g.get("address", "") or "") for g in day),
                    "budget_old": str(b.get("budget", "") or ""), "budget_new": "{:,}".format(T),
                    "search_old": search, "search_new": new_search})
    return out


def _add_buyer_from_signing(agent, client, phone="", address="", origin="החתמה דיגיטלית", deal_kind="sale", price="", when=""):
    """כל מתעניין שחותם / שנשלחה לו חתימה — נכנס אוטומטית כקונה אצל הסוכן (אם עוד לא קיים).
    אם הנכס מזוהה בנכסי המשרד/שת"פ — הקונה נכנס עם תיאור הנכס (search) ותקציב = ממוצע הנצפים;
    ואם הקונה כבר קיים — התיאור החדש מתווסף ל'מה מחפש' שלו (להתאמות נוספות)."""
    try:
        agent = (agent or "").strip()
        client = (client or "").strip()
        phone = (phone or "").strip()
        if not (client or phone):
            return False
        ps = list(_phones_for_name(agent))
        agent_phone = ps[0] if ps else ""
        ln = _last9(phone)
        # זיהוי הנכס/ים שנחתמו בנכסי המשרד/שת"פ — תיאור לקונה + ממוצע הנצפים כתקציב
        info_desc, budget_txt, budget_day = "", "", ""
        try:
            idx = _office_prop_index()
            excl = fetch_external_exclusives() or []
            infos = [x for x in (_sign_prop_lookup(a.strip(), idx=idx, excl=excl)
                                 for a in str(address or "").split("|")) if x]
            # 01/10 (אייל): התקציב = החתימה האחרונה (ממוצע אם היו בה כמה נכסים), לא ממוצע כל ההיסטוריה.
            # מחיר מפיירברי (budget) / מהטופס באפליקציה (14/10) גובר על זיהוי הכתובת; כמה נכסים — 'א|ב'.
            typed = [p for p in (_sig_price(x) for x in str(price or "").split("|")) if p]
            info_desc = _buyer_desc_for(infos, typed)
            cur = typed or [x["price"] for x in infos if x.get("price")]
            # 20/10: החתימה שמעבדים — בזמן שלה (when), לא 'עכשיו'; רק חתימות של הסוכן הזה
            _avg, budget_day = _client_last_sign_budget(client, kind=deal_kind, idx=idx, excl=excl, extra=cur,
                                                        extra_ts=(_excl_epoch(when) if when else None), agent=agent)
            if _avg:
                budget_txt = "{:,}".format(_avg)
        except Exception:
            budget_day = ""
        # מניעת כפילות — אם כבר קיים קונה לאותו סוכן עם אותו טלפון (או אותו שם כשאין טלפון);
        # קונה קיים שחתם על נכס נוסף — מקבל את התיאור החדש ל"מה מחפש" (התאמות נוספות).
        # קריטי: אם קריאת הקונים נכשלת — לא יוצרים חדש (למנוע כפילות מדיווח אייל 19/07),
        # אלא מוותרים על ההוספה האוטומטית הפעם. קאש נקי + ניסיון חוזר לצמצם race/תקלה.
        _dedup_ok = False
        for _attempt in range(2):
            try:
                if _attempt:
                    _cache_clear("buyers")
                rows = _fetch_manual_buyers()
                _dedup_ok = True
                ak = _canon_key(agent)
                ck = _canon_key(client)
                for r in rows:
                    same_agent = (_canon_key(r.get("agent", "")) == ak) or (
                        agent_phone and _last9(r.get("agent_phone", "")) == _last9(agent_phone))
                    if not same_agent:
                        continue
                    # התאמה לפי טלפון או לפי שם (טלפון בפורמט שונה לא יוצר כפיל)
                    if (ln and _last9(r.get("phone", "")) == ln) or (ck and _canon_key(r.get("name", "")) == ck):
                        _merge_buyer_search(r, info_desc, "")
                        # 01/10: חתימה מיום חדש → התקציב מתעדכן לחתימה האחרונה (עריכה ידנית של הסוכן
                        # נשמרת עד החתימה הבאה — budget_day מסמן מאיזה יום הגיע התקציב)
                        _upd = {}
                        # רק חתימה *חדשה יותר* מזו שהתקציב נלקח ממנה — אחרת הלולאה (מטבלת החתימות, שחסרות בה
                        # חתימות ישנות בלי מחיר) מחזירה תקציב ישן מעל מה שהייבוא קבע (נתפס 01/10: 4 קונים מתנדנדים)
                        if budget_txt and _budget_key_newer(budget_day, r.get("budget_day", "")):
                            _upd.update(budget=budget_txt, budget_day=budget_day)
                        # 01/10 (אייל): רשימת הנכסים שהלקוח ראה אצל הסוכן — רק בסיכום אוטומטי ("מהחתמת…")
                        _sm = _summary_add_seen(r.get("summary", ""), [a.strip() for a in str(address or "").split("|")])
                        if _sm:
                            _upd["summary"] = _sm
                        if _upd and r.get("row"):
                            try:
                                if (_buyers_write("updatebuyer", dict(_upd, row=r.get("row"))) or {}).get("ok"):
                                    _cache_clear("buyers")
                            except Exception as _be:
                                log.warning(f"add_buyer_from_signing: update failed: {_be}")
                        # 01/10: קונה שנכנס מחתימה בלי טלפון — משלימים מהחתימה (ובודקים "קונה שמפרסם נכס")
                        if ln and len(ln) == 9 and not _last9(r.get("phone", "")) and r.get("row"):
                            try:
                                if (_buyers_write("updatebuyer", {"row": r.get("row"), "phone": phone}) or {}).get("ok"):
                                    _cache_clear("buyers")
                                    _bsa = globals().get("_bs_scan_async")
                                    if _bsa:
                                        _bsa("buyer")
                            except Exception as _pe:
                                log.warning(f"add_buyer_from_signing: phone backfill failed: {_pe}")
                        return False
                break
            except Exception:
                _dedup_ok = False
        if not _dedup_ok:
            log.warning("add_buyer_from_signing: buyers read failed — skipping auto-add to avoid duplicate")
            return False
        from datetime import datetime, timezone, timedelta
        try:
            from zoneinfo import ZoneInfo
            now = datetime.now(ZoneInfo("Asia/Jerusalem"))
        except Exception:
            now = datetime.now(timezone.utc) + timedelta(hours=3)
        summary = origin + ((" · " + address) if address else "")
        payload = {
            "date": now.strftime("%d/%m/%Y %H:%M"),
            "name": client, "phone": phone, "budget": budget_txt, "summary": summary,
            "agent": agent, "agent_phone": agent_phone, "search": info_desc,
        }
        j = _buyers_write("addbuyer", payload)
        if j and j.get("ok"):
            _cache_clear("buyers")
            if budget_day and j.get("row"):
                try:
                    _buyers_write("updatebuyer", {"row": j.get("row"), "budget_day": budget_day})
                except Exception:
                    pass
            # addbuyer עשוי להתעלם מ-search (תלוי בגרסת ה-Apps Script) — מוודאים שהתיאור
            # נכתב דרך updatebuyer (עמודה 'חיפוש' — מסלול מוכח). no-op אם כבר נקלט.
            if info_desc:
                try:
                    ak2 = _canon_key(agent)
                    for r in _fetch_manual_buyers():
                        if _canon_key(r.get("agent", "")) != ak2 and not (
                                agent_phone and _last9(r.get("agent_phone", "")) == _last9(agent_phone)):
                            continue
                        if (ln and _last9(r.get("phone", "")) == ln) or (
                                (not ln) and client and _canon_key(r.get("name", "")) == _canon_key(client)):
                            _merge_buyer_search(r, info_desc, budget_txt)
                            break
                except Exception:
                    pass
            return True
    except Exception:
        pass
    return False

def _manager_push_ids():
    """external_id (=9 ספרות אחרונות של הטלפון) של כל מי שמוגדר 'מנהל' — לקבלת פוש על חתימות.
    כולל גם 'owner' כדי שמכשיר הבעלים הקיים (שרשום כ-owner ב-OneSignal) ימשיך לקבל."""
    ids = set()
    for p in ADMIN_PHONES:
        l = _last9(p)
        if l: ids.add(l)
    for ph, role in (_load_config().get("roles") or {}).items():
        if _ROLE_SCOPE.get(role) == "admin":
            l = _last9(ph)
            if l: ids.add(l)
    ids.add(OWNER_PUSH_ID)   # אייל (במקום אליאס "owner" שירד מ-OneSignal)
    return [i for i in ids if i]

def _sms_agent_signing(client, agent, address, link=""):
    """SMS לנייד האישי של הסוכן על חתימה שהושלמה — עובד גם כשהוואטסאפ האוטומטי מושהה.
    לא לוירטואלי (מרכזיה — לא מקבל SMS)."""
    try:
        _v = _last9(_vphone_for_name(agent or "") or "")
        targets = sorted(set(_last9(p) for p in _phones_for_name(agent or "")
                             if _last9(p) and _last9(p) != _v))
        if not targets:
            log.error(f"sms_agent_signing: no phone for agent '{agent}'")
            return
        msg = "נחתם: " + (client or "לקוח")
        if address: msg += " · " + address
        if link:    msg += "\nלמסמך החתום: " + link
        def _send():
            for _p in targets[:2]:
                try: web_send_sms(_p, msg)
                except Exception: pass
        threading.Thread(target=_send, daemon=True).start()
    except Exception:
        pass

def _notify_managers_signing(status_label, client, agent, address):
    """פוש לכל המנהלים על חתימה שנכנסה לטאב 'חתימות' — לא חוסם את התשובה."""
    try:
        ids = set(_manager_push_ids())
        for _ph in _phones_for_name(agent or ""):   # + הסוכן שביצע את החתימה
            _l = _last9(_ph)
            if _l: ids.add(_l)
        ids = list(ids)
        if not ids:
            return
        body = status_label + ": " + (client or "לקוח")
        if agent:   body += " · 👤 " + agent
        if address: body += " · " + address
        _pp = ("/v2/sigs?q=" + __import__("urllib.parse").parse.quote(client.strip(), safe="")) if (client or "").strip() else "/v2/sigs"
        threading.Thread(target=send_push, args=("חתימה חדשה ✍️", body, ids, _pp), daemon=True).start()
    except Exception:
        pass

def _wa_signing(client, agent, address, link):
    """וואטסאפ לסוכן + מנהלים על כל חתימה שנחתמה — לא חוסם את התשובה."""
    try:
        msg = "✍️ *חתימה חדשה*\n"
        if client:  msg += "לקוח: " + client + "\n"
        if agent:   msg += "סוכן: " + agent + "\n"
        if address: msg += "נכס: " + address + "\n"
        if link:    msg += "למסמך החתום:\n" + link
        _allv = _agent_vphones9()   # 04/10: לא לשלוח למספר מרכזיה (131026 — אין וואטסאפ)
        agent_phones = set(p for p in _phones_for_name(agent) if p and _last9(p) not in _allv)   # לסוכן האישי
        def _send():
            for last9 in agent_phones:
                wa = _wa_phone(last9)
                if wa:
                    try: send_text(wa, msg)
                    except Exception: pass
            if _d360_on():
                pass   # 30/09 (אייל): חתימה — ללקוח ולסוכן בלבד; המנהל רואה בביזנס מה נשלח
            elif WA_GROUP_SIGNATURES:                                  # Maytapi — לקבוצת "חתימות" של המנהלים
                try: send_text(WA_GROUP_SIGNATURES, msg)
                except Exception: pass
        if _wa_auto_on():   # מושהה כברירת מחדל — בקשת אייל 06/07
            threading.Thread(target=_send, daemon=True).start()
    except Exception:
        pass

# ── עריכת טופס שעוד לא נחתם (01/12 אייל: 'כל טופס שעדיין לא נחתם שיהיה ניתן לערוך') ─────────
# אותו קישור (/s/<token>) מתעדכן במקום; רק הסוכן שהטופס על שמו; פרטי הלקוח וסוג ההסכם נעולים;
# בזוג מוכר+בלעדיות שחציו נחתם — רק החצי שנשאר, והנכס נעול. שורות החתימה (גיליון/Supabase) לא
# נכתבות מחדש — השדות המעודכנים נשמרים בקונפיג (v2_sign_edits[token]) ומוחלים בקריאה (get_signings).
_SIGN_EDIT_FIELDS = ("address", "city", "budget", "fee", "excl_from", "excl_to", "notes")

def _sign_row_token(g):
    """טוקן המסמך של שורת חתימה: doc_token, אחרת מתוך קישור /s/<token>, אחרת event_id בפורמט טוקן."""
    t = str(g.get("doc_token") or "").strip()
    if t:
        return t
    m = re.search(r"/s/([A-Za-z0-9_\-]{8,})", str(g.get("commission_pct") or ""))
    if m:
        return m.group(1)
    e = str(g.get("event_id") or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_\-]{12,24}", e) and re.search(r"[^0-9]", e):
        return e
    return ""

def _sign_edits_apply(rows, edits):
    """מחיל עריכות שמורות על שורות החתימה (לפי טוקן המסמך). בלי עריכות — אותה רשימה."""
    if not edits:
        return rows
    out = []
    for g in rows:
        e = edits.get(_sign_row_token(g)) if isinstance(edits, dict) else None
        if e:
            g = dict(g)
            g.update({k: v for k, v in e.items() if k in _SIGN_EDIT_FIELDS})
        out.append(g)
    return out

def _sign_mark_signed(rows, signed, base):
    """[02/12 אייל, צילום 'בר אוסתר': ממתין בכרטיס אבל הלקוח חתם ב-27/11] שורה בלי קישור חתום שהמסמך
    שלה חתום ב-sign_docs → מקבלת את הקישור (= 'נחתם'). מכסה כשל עדכון השורה אחרי החתימה / סנכרון שהחזיר אותה."""
    if not signed:
        return rows
    out = []
    for g in rows:
        if not re.search(r"https?://", str(g.get("commission_pct") or "")):
            t = _sign_row_token(g)
            if t and t in signed:
                g = dict(g)
                g["commission_pct"] = base + "/s/" + t
        out.append(g)
    return out

def _sign_fee_split(s):
    """'2%' → ('2','%') · '₪5000' → ('5000','₪') · '1 חודשים' → ('1','חודשים') · '' → ('','')."""
    s = str(s or "").strip()
    if not s:
        return "", ""
    if s.startswith("₪") or s.endswith("₪"):
        return re.sub(r"[^0-9.,]", "", s), "₪"
    if s.endswith("%"):
        return s[:-1].strip(), "%"
    m = re.match(r"^([0-9.]+)\s*(.*)$", s)
    if m:
        un = m.group(2).strip()
        return m.group(1), ("חודשים" if "חוד" in un else un)
    return s, ""

def _sign_edit_header(old, new, lock_props):
    """כותרת אחרי עריכה: שורת התאריך/סוכן מהחדשה, פרטי הלקוח (לקוח/כתובת/מייל) תמיד מהישנה,
    והנכסים מהחדשה — או מהישנה כשהם נעולים (חצי זוג שכבר נחתם)."""
    def split(h):
        top, client, props, extra = [], [], [], []
        for ln in str(h or "").split("\n"):
            s = ln.strip()
            if s.startswith("תאריך:"):
                top.append(ln)
            elif s.startswith("לקוח:"):
                client.append(ln)
            elif s.startswith("כתובת הלקוח:") or s.startswith("מייל הלקוח:"):
                extra.append(ln)
            elif s:
                props.append(ln)
        return top, client, props, extra
    o_top, o_client, o_props, o_extra = split(old)
    n_top, n_client, n_props, n_extra = split(new)
    return "\n".join((n_top or o_top) + o_client + (o_props if lock_props else (n_props or o_props)) + o_extra)

def _sign_edit_scope(token, sname):
    """בודק אם המסמך ניתן לעריכה ע"י sname. → (err, info). err: not_found / signed / not_owner.
    info: main (המסמך), sib (המסמך-האח בזוג או None), targets (טוקנים לעריכה), lock_props,
    tok_s/tok_e (מוכר/בלעדיות בזוג)."""
    j = _signdoc_get(token)
    if not (j and j.get("ok") and j.get("found")):
        return "not_found", None
    doc = j.get("doc") or {}
    if str(doc.get("status", "")) == "signed":
        return "signed", None
    h = _parse_sign_header(doc.get("header", ""))
    if not sname or _canon_key(h.get("agent", "")) != _canon_key(sname):
        return "not_owner", None
    try:
        docs = _json.loads(doc.get("docs") or "[]")
    except Exception:
        docs = []
    d0 = docs[0] if docs else {}
    nt = str(d0.get("next_token") or "")
    sib = None
    if nt:
        sj = _signdoc_get(nt)
        if sj and sj.get("ok") and sj.get("found"):
            sib = sj.get("doc") or {}
    is_excl = "OWNER_EXCLUSIVE" in str(d0.get("deal_type", "")).upper()
    tok_s, tok_e = (nt, token) if is_excl else (token, nt)
    sib_pending = bool(sib) and str(sib.get("status", "")) != "signed"
    targets = [tok_s, tok_e] if (nt and sib_pending) else [token]
    return "", {"main": doc, "docs": docs, "sib": sib, "targets": targets, "header": h,
                "lock_props": bool(nt) and not sib_pending, "tok_s": tok_s if nt else token,
                "tok_e": tok_e if nt else ""}

def _sign_doc_list(doc):
    try:
        return _json.loads((doc or {}).get("docs") or "[]")
    except Exception:
        return []

@app.route("/api/sign/edit_load", methods=["GET"])
def api_sign_edit_load():
    """טעינת טופס ממתין לעריכה — המצב שמולא בטופס ההחתמה (לקוח נעול, נכסים, עמלה, בלעדיות, הערות)."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    token = (request.args.get("token") or "").strip()
    err, info = _sign_edit_scope(token, s.get("name", ""))
    if err:
        return jsonify({"ok": False, "reason": err}), (404 if err == "not_found" else 409 if err == "signed" else 403)
    h = info["header"]
    docs_by_tok = {token: info["docs"]}
    if info["sib"] is not None:
        docs_by_tok[info["tok_s"] if token == info["tok_e"] else info["tok_e"]] = _sign_doc_list(info["sib"])
    deal_types, titles, notes = [], [], ""
    for t in info["targets"]:
        for d in docs_by_tok.get(t) or []:
            deal_types.append(str(d.get("deal_type", "")))
            titles.append(str(d.get("title", "")))
            if not notes:
                notes = _sign_split_notes(d.get("body", ""))[1]
    fees, ex_from, ex_to = {}, "", ""
    try:
        for g in get_signings():
            if _sign_row_token(g) not in info["targets"]:
                continue
            dt = str(g.get("deal_type", ""))
            if g.get("fee") and dt not in fees:
                fees[dt] = _sign_fee_split(g.get("fee"))
            if "EXCLUSIVE" in dt.upper():
                ex_from = ex_from or str(g.get("excl_from") or "")
                ex_to = ex_to or str(g.get("excl_to") or "")
    except Exception as _e:
        log.warning(f"sign edit_load rows: {_e}")
    return jsonify({"ok": True, "token": token, "targets": info["targets"],
                    "kind": "buyer" if any(x.startswith("CLIENT") for x in deal_types) else "owner",
                    "client": h.get("client", ""), "phone": h.get("phone", ""), "cid": h.get("cid", ""),
                    "caddr": h.get("caddr", ""), "cmail": h.get("email", ""), "props": h.get("props") or [],
                    "notes": notes, "deal_types": deal_types, "titles": titles,
                    "fees": {k: list(v) for k, v in fees.items()}, "excl_from": ex_from, "excl_to": ex_to,
                    "lock_props": info["lock_props"]})

@app.route("/api/sign/edit", methods=["POST"])
def api_sign_edit():
    """שמירת עריכה של טופס ממתין — אותו קישור, אותו מספר הסכם; לקוח וסוג הסכם נעולים."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    body = request.get_json(silent=True) or {}
    token = str(body.get("token") or "").strip()
    docs = body.get("docs") or []
    err, info = _sign_edit_scope(token, s.get("name", ""))
    if err:
        return jsonify({"ok": False, "reason": err}), (404 if err == "not_found" else 409 if err == "signed" else 403)
    targets = info["targets"]
    old = {token: info["main"]}
    if info["sib"] is not None:
        old[info["tok_s"] if token == info["tok_e"] else info["tok_e"]] = info["sib"]
    want = sorted(str(d.get("deal_type", "")) for t in targets for d in _sign_doc_list(old.get(t)))
    got = sorted(str(d.get("deal_type", "")) for d in docs)
    if not docs or want != got:
        return jsonify({"ok": False, "reason": "type_changed"}), 400
    old_header = str(info["main"].get("header", ""))
    header = _sign_edit_header(old_header, body.get("header") or "", info["lock_props"])
    is_ex = lambda d: "OWNER_EXCLUSIVE" in str(d.get("deal_type", "")).upper()
    new_docs = {}
    if len(targets) == 2:                       # זוג ששני חלקיו ממתינים — מפוצל מחדש, אותם טוקנים ומספר
        ei = next(i for i, d in enumerate(docs) if is_ex(d))
        d1, d2 = _sign_split_excl(docs, ei, info["tok_s"], info["tok_e"])
        new_docs = {info["tok_s"]: d1, info["tok_e"]: d2}
    elif info["tok_e"] and targets[0] == info["tok_e"]:   # רק הבלעדיות (המוכר כבר נחתם)
        sd = (_sign_doc_list(old.get(info["tok_s"])) or [{}])[0]
        _d1, d2 = _sign_split_excl([{"deal_type": sd.get("deal_type", "OWNER_SALE"), "title": sd.get("title", "")}] + list(docs),
                                   1, info["tok_s"], info["tok_e"])
        new_docs = {info["tok_e"]: d2}
    else:                                        # טופס יחיד, או רק המוכר (הבלעדיות נחתמה)
        d1 = [dict(d) for d in docs]
        od0 = (_sign_doc_list(old.get(targets[0])) or [{}])[0]
        if od0.get("next_token") and d1:
            d1[0]["next_token"] = od0.get("next_token")
            d1[0]["next_title"] = od0.get("next_title", "")
        new_docs = {targets[0]: d1}
    for t in targets:                            # הלקוח לא חתם באמצע? בדיקה אחרונה לפני הכתיבה
        cj = _signdoc_get(t)
        if not (cj and cj.get("found")) or str((cj.get("doc") or {}).get("status", "")) == "signed":
            return jsonify({"ok": False, "reason": "signed"}), 409
    for t, dl in new_docs.items():
        od = old.get(t) or {}
        jd = _signdoc_save({"doc_token": t, "event_id": od.get("event_id") or t, "status": "pending",
                            "header": header, "docs": _json.dumps(dl, ensure_ascii=False),
                            "signature": "", "signed_at": ""})
        if not (jd and jd.get("ok")):
            return jsonify({"ok": False, "reason": "doc_save_failed"})
        _cache_clear("signdoc:" + t)
    # השדות שמוצגים בכרטיס/CRM/דוחות — שכבת עריכה לפי טוקן
    address = str(body.get("address") or "").strip()
    city = ""
    if "|" not in address and "," in address:
        address, city = [x.strip() for x in address.rsplit(",", 1)]
    elif "|" not in address:
        _c = _detect_city(address)
        if _c and _c != "אחר": city = _c
    prices = _sign_header_prices(header)
    notes = str(body.get("notes") or "").strip()
    patches = {}
    for t, dl in new_docs.items():
        dt = str((dl[0] if dl else {}).get("deal_type", ""))
        f = {"notes": notes}
        if not info["lock_props"]:
            f.update({"address": address, "city": city})
        f.update(_sign_terms(body.get("terms"), dt, prices))
        for k in ("fee", "excl_from", "excl_to"):
            f.setdefault(k, "")
        patches[t] = f
    def _mut(cfg):
        m = dict(cfg.get("v2_sign_edits") or {})
        for t, f in patches.items():
            m[t] = dict(m.get(t) or {}, **f, ts=int(time.time()))
        cfg["v2_sign_edits"] = m
    try:
        _config_mutate(_mut)
    except Exception as _me:
        log.error(f"sign edit overlay save failed: {_me}")
    _cache_clear("signings_sheet")
    _cache_clear("raw:חתימות:01/01/2020:31/12/2099")
    h = info["header"]
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "עריכת טופס חתימה",
                  (h.get("client", "") + " · " + (address or "")).strip(" ·"))
    base = (os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/")
    return jsonify({"ok": True, "links": [base + "/s/" + t for t in targets],
                    "client": h.get("client", ""), "waPhone": _wa_phone(h.get("phone", ""))})

@app.route("/api/sign/send_remote", methods=["POST"])
def api_sign_send_remote():
    """שלב 2 — שליחת קישור חתימה ללקוח (SMS+WhatsApp). יוצר חתימה 'ממתינה' ללא קישור עד שהלקוח חותם."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    body = request.get_json(silent=True) or {}
    docs = body.get("docs") or []
    agent = (body.get("agent") or s.get("name", "")).strip()
    client = (body.get("client") or "").strip()
    phone = (body.get("phone") or "").strip()
    address = (body.get("address") or "").strip()
    notes = (body.get("notes") or "").strip()
    header = body.get("header") or ""
    if not docs:
        return jsonify({"ok": False, "reason": "no_docs"}), 400
    if not client:
        return jsonify({"ok": False, "reason": "no_client"}), 400
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 9:
        return jsonify({"ok": False, "reason": "bad_phone"}), 400
    last9 = digits.lstrip("0")[-9:]
    # פיצול כתובת לרחוב + עיר
    city = ""
    if "|" in address:
        pass  # מתעניין על כמה נכסים — לא מפצלים לעיר
    elif "," in address:
        _p = address.rsplit(",", 1)
        address, city = _p[0].strip(), _p[1].strip()
    else:
        _c = _detect_city(address)
        if _c and _c != "אחר": city = _c
    now_iso = _sign_now_iso()
    token = _secrets.token_urlsafe(12)
    base = (os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/")
    link = base + "/s/" + token
    # ⚡ מהירות (בקשת אייל 13/07): הסוכן חיכה 10-20 שניות ("האפליקציה תקועה") כי כל
    # קריאות ה-Apps Script רצו סינכרונית. עכשיו: סינכרוני רק מה שחיוני לפני התשובה —
    # שמירת המסמך (הקישור ב-SMS חייב לעבוד) + ה-SMS עצמו. שורות הגיליון, הקונה
    # האוטומטי והיומן רצים ברקע; הנראות המיידית במסך החתימות נשמרת דרך _recent_signs_add.
    # בלעדיות = הסכם נפרד (דרישה משפטית, 16/07): המוכר נחתם ראשון; לבלעדיות טוקן,
    # מספר הסכם וחתימה משלה; ומספר הסכם המוכר נשתל בשורת "מספר ___" שבגוף הבלעדיות.
    token2 = ""
    _excl_i = next((i for i, d in enumerate(docs)
                    if "OWNER_EXCLUSIVE" in str(d.get("deal_type", "")).upper()), None)
    if _excl_i is not None and len(docs) >= 2:
        token2 = _secrets.token_urlsafe(12)
        docs1, docs2 = _sign_split_excl(docs, _excl_i, token, token2)
    else:
        docs1, docs2 = list(docs), None
    _sprices = _sign_header_prices(header)   # 14/10: המחיר שהסוכן הקליד בטופס
    recs = []
    for d in docs:
        _ev = token2 if (token2 and "OWNER_EXCLUSIVE" in str(d.get("deal_type", "")).upper()) else token
        _srec = {"event_id": _ev, "doc_token": _ev, "deal_type": d.get("deal_type", ""), "agent": agent,
                 "client_name": client, "phone": phone, "address": address, "city": city,
                 "commission_pct": "", "received_at": now_iso, "notes": notes}
        _srec.update(_sign_terms(body.get("terms"), d.get("deal_type", ""), _sprices))   # מחיר/עמלה/בלעדיות עד — לכל סוג הסכם
        recs.append(_srec)
    # שמירת המסמכים במצב 'pending' — סינכרוני: הקישור ב-SMS חייב לעבוד, וגם הסכם ההמשך
    doc_saved = False
    try:
        jd = _signdoc_save({
            "doc_token": token, "event_id": token, "status": "pending",
            "header": header, "docs": _json.dumps(docs1, ensure_ascii=False),
            "signature": "", "signed_at": ""})
        doc_saved = bool(jd and jd.get("ok"))
    except Exception:
        doc_saved = False
    if doc_saved and docs2 is not None:
        try:
            jd2 = _signdoc_save({
                "doc_token": token2, "event_id": token2, "status": "pending",
                "header": header, "docs": _json.dumps(docs2, ensure_ascii=False),
                "signature": "", "signed_at": ""})
            if not (jd2 and jd2.get("ok")):
                doc_saved = False
        except Exception:
            doc_saved = False
    if not doc_saved:
        # אין מסמך = הקישור שבור — לא שולחים SMS ומבקשים לנסות שוב (במקום לשלוח קישור מת)
        return jsonify({"ok": False, "reason": "doc_save_failed"})
    for _r in recs:
        _recent_signs_add(_r)   # נראות מיידית ב"ממתין לחתימה" — עד שהכתיבה ברקע נוחתת
    # שליחה אוטומטית ב-SMS + וואטסאפ רשמי (כש-360dialog פעיל). כפתור הוואטסאפ הידני של הסוכן נשאר.
    if token2:
        # זוג בלעדיות (בקשת אייל 05/08): שני הקישורים כבר ב-SMS הראשון — מוכר + בלעדיות
        msg = ("שלום %s,\nהתבקשת לחתום על 2 מסמכים מטעם RE/MAX Family (%s).\n"
               "הסכם מוכר — לצפייה וחתימה:\n%s\n"
               "הסכם בלעדיות — לצפייה וחתימה:\n%s" % (client, agent, link, base + "/s/" + token2))
    else:
        msg = ("שלום %s,\nהתבקשת לחתום על מסמך מטעם RE/MAX Family (%s).\nלצפייה וחתימה:\n%s" % (client, agent, link))
    sms_ok = False
    try: sms_ok = bool(web_send_sms(last9, msg))
    except Exception: sms_ok = False
    wa_link = _wa_phone(phone)   # מספר wa.me לכפתור השיתוף הידני
    # וואטסאפ רשמי (29/09, אייל): בנוסף ל-SMS — ברקע, כדי לא לעכב את הסוכן.
    # מחוץ לחלון 24ש' יוצא דרך התבנית המאושרת (family_update).
    wa_queued = False
    if _d360_on() and wa_link:
        wa_queued = True
        def _wa_remote():
            try: send_text(wa_link, msg)
            except Exception as _we: log.error(f"sign send_remote wa error: {_we}")
        threading.Thread(target=_wa_remote, daemon=True).start()
    s_name, s_role, s_phone = s.get("name", ""), s.get("role", ""), s.get("phone", "")
    def _send_remote_bg():
        try:
            _sign_rows_to_supabase(recs)   # 22/09: כל טופס בשורה משלו ב-Supabase (הזוג לא נבלע בסנכרון)
            for _r in recs:
                _buyers_apps_post("addsigning", _r)
            _cache_clear("signings_sheet")
            _cache_clear("raw:חתימות:01/01/2020:31/12/2099")
            _log_activity(s_name, s_role, s_phone, "שליחת חתימה מרחוק", (client + " · " + address).strip(" ·"))
            # רק חתימת קונה (לא מוכר/בלעדיות) — גם אם עוד לא חתם — נכנסת ל"קונים שלי"
            if any(str(d.get("deal_type", "")).startswith("CLIENT") for d in docs):
                _add_buyer_from_signing(agent, client, phone, address, "נשלחה חתימה",
                                        price="|".join(str(x) for x in _sprices),
                                        deal_kind=("rent" if any("RENT" in str(d.get("deal_type", "")).upper() for d in docs) else "sale"))
        except Exception as _bge:
            log.error(f"sign send_remote bg error: {_bge}")
    import threading as _thr
    _thr.Thread(target=_send_remote_bg, daemon=True).start()
    return jsonify({"ok": True, "sms": sms_ok, "wa": wa_queued, "phone": last9, "link": link, "waPhone": wa_link})

@app.route("/api/sign/complete", methods=["POST"])
def api_sign_complete():
    """ציבורי — הלקוח חתם מרחוק: מאמת ת״ז, שומר חתימה, מוסיף את הקישור לשורת החתימה הקיימת."""
    body = request.get_json(silent=True) or {}
    token = (body.get("token") or "").strip()
    cid = re.sub(r"\D", "", (body.get("cid") or ""))
    signature = body.get("signature") or ""
    if not token:
        return jsonify({"ok": False, "reason": "no_token"}), 400
    if not _valid_il_id(cid):
        return jsonify({"ok": False, "reason": "bad_id"}), 400
    if not signature:
        return jsonify({"ok": False, "reason": "no_signature"}), 400
    j = _signdoc_get(token)
    if not (j and j.get("ok") and j.get("found")):
        return jsonify({"ok": False, "reason": "not_found"}), 404
    doc = j.get("doc", {})
    if str(doc.get("status", "")) == "signed":
        return jsonify({"ok": False, "reason": "already_signed"}), 409
    # הוספת ת״ז לשורת ה'לקוח' בכותרת
    header = str(doc.get("header", ""))
    if cid and ("ת״ז" not in header and "ת\"ז" not in header):
        lines = header.split("\n")
        for _i, _ln in enumerate(lines):
            if _ln.startswith("לקוח"):
                lines[_i] = _ln + " · ת״ז " + cid
                break
        header = "\n".join(lines)
    now_iso = _sign_now_iso()
    base = (os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/")
    link = base + "/s/" + token
    upd_ok = False
    try:
        ju = _signdoc_update(token, {
            "event_id": cid, "status": "signed",
            "header": header, "signature": signature, "signed_at": now_iso})
        upd_ok = bool(ju and ju.get("ok"))
    except Exception:
        upd_ok = False
    # נראות מיידית: מסמנים את גשר הנראות כ'נחתם' עכשיו — הסוכן לא ממתין לסנכרון המקור
    _recent_signs_mark_signed(token, link, cid)
    _cache_clear("signdoc:" + token)   # שהעמוד הציבורי יציג את החתימה, לא עותק ממתין מה-cache
    # השאר — שורת חתימה, קאש והתראות — ברקע: הלקוח מקבל אישור מיד אחרי שמירת המסמך
    # (אותו דפוס כמו האצת send_remote — הסינכרוני הוא רק מה שקובע הצלחה/כישלון).
    def _post_sign_bg():
        try:
            _buyers_apps_post("updatesigning", {"doc_token": token, "commission_pct": link, "event_id": cid})
        except Exception:
            pass
        # כשמקור החתימות הוא Supabase — עדכון ישיר של השורה (הקישור=נחתם), אחרת הסטטוס
        # באפליקציה מחכה לסנכרון הגיליון→Supabase ו"ממתין לחתימה" נשאר תקוע דקות ארוכות.
        try:
            if SIGNATURES_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
                from urllib.parse import quote as _q2
                rows = []
                _flt = ""
                for _key in ("doc_token", "token"):   # שם המפתח בשורת הגיליון
                    _flt = "raw->>" + _key + "=eq." + _q2(token, safe="")
                    _rr = requests.get(_sbdb.SUPABASE_URL + "/rest/v1/signatures?" + _flt + "&select=raw",
                                       headers=_sbdb._headers(), timeout=12)
                    rows = _rr.json() if _rr.status_code == 200 else []
                    if isinstance(rows, list) and rows:
                        break
                if isinstance(rows, list) and rows:
                    _raw0 = rows[0].get("raw") or {}
                    _raw0["commission_pct"] = link
                    if cid:
                        _raw0["event_id"] = cid
                    requests.patch(_sbdb.SUPABASE_URL + "/rest/v1/signatures?" + _flt,
                                   headers={**_sbdb._headers(), "Prefer": "return=minimal"},
                                   json={"raw": _raw0}, timeout=12)
                else:
                    log.warning(f"sign complete: signatures row not found in supabase for token")
        except Exception as _e:
            log.warning(f"sign complete: supabase link update failed: {_e}")
        _cache_clear("signings_sheet")
        _cache_clear("raw:חתימות:01/01/2020:31/12/2099")
        try:
            _ag = _cl = _addr = ""
            for _ln in header.split("\n"):
                _ln = _ln.strip()
                if "הסוכן:" in _ln:
                    _ag = _ln.split("הסוכן:", 1)[1].strip()
                elif _ln.startswith("לקוח"):
                    _cl = re.split(r"\s*·\s*", _ln.split(":", 1)[-1].strip())[0].strip() if ":" in _ln else _ln[4:].strip()
                elif _ln.startswith("נכס"):
                    _addr = re.split(r"\s*·\s*", _ln.split(":", 1)[-1].strip())[0].strip()
            _notify_managers_signing("נחתם", _cl, _ag, _addr)
            _wa_signing(_cl, _ag, _addr, link)   # 17/11 אייל: בלי SMS לסוכן — הוואטסאפ מספיק
            # 29/09 (אייל): גם בהחתמה מרחוק — עותק חתום ללקוח (SMS + וואטסאפ)
            try:
                _ph = _parse_sign_header(header).get("phone", "")
                _send_client_signed_copy(_ph, _cl, link)
            except Exception as _ce:
                log.warning(f"sign complete: client copy failed: {_ce}")
        except Exception:
            pass
    if upd_ok:
        try:
            _threading.Thread(target=_post_sign_bg, daemon=True).start()
        except Exception:
            _post_sign_bg()   # נפילה חזרה לסינכרוני — שלא יאבדו התראות
    _nx, _nxt = "", ""
    try:   # הסכם-אח בזוג (מוכר↔בלעדיות): מוצע להמשך רק אם עדיין לא נחתם
        _docs0 = _json.loads(doc.get("docs") or "[]")
        _nt = str((_docs0[0].get("next_token") if _docs0 else "") or "")
        if _nt:
            _sj = _signdoc_get(_nt)
            if _sj and _sj.get("found") and str((_sj.get("doc") or {}).get("status", "")) != "signed":
                _nx = _nt
                _nxt = str((_docs0[0].get("next_title") if _docs0 else "") or "")
    except Exception:
        pass
    return jsonify({"ok": upd_ok, "link": link, "next": _nx, "next_title": _nxt})

@app.route("/api/sign/share", methods=["POST"])
def api_sign_share():
    """שיתוף קישור החתימה החתומה ללקוח (אחרי הפקה במקום) — WhatsApp + SMS."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    body = request.get_json(silent=True) or {}
    phone = (body.get("phone") or "").strip()
    link = (body.get("link") or "").strip()
    client = (body.get("client") or "").strip()
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 9 or not link:
        return jsonify({"ok": False, "reason": "bad_input"}), 400
    last9 = digits.lstrip("0")[-9:]
    msg = ("שלום %s,\nמצורף קישור למסמך החתום שלך מ-RE/MAX Family:\n%s" % (client, link))
    wa_ok = False; sms_ok = False
    try:
        wa = _wa_phone(phone)
        if wa: wa_ok = bool(send_text(wa, msg))
    except Exception: wa_ok = False
    try: sms_ok = bool(web_send_sms(last9, msg))
    except Exception: sms_ok = False
    return jsonify({"ok": (wa_ok or sms_ok), "wa": wa_ok, "sms": sms_ok})

def _send_client_signed_copy(phone, client, link, link2=""):
    """עותק ההסכם החתום ללקוח — SMS + וואטסאפ רשמי (29/09, אייל). משמש בהחתמה במקום ובמרחוק.
    link2 = הסכם הבלעדיות כשנחתם במקום יחד עם הסכם המוכר (07/10 — שני מסמכים נפרדים)."""
    _cl9 = _last9(phone or "")
    if not (_cl9 and link):
        return
    _first = (client or "").split()[0] if (client or "").strip() else ""
    if link2:
        _msg = ("שלום" + ((" " + _first) if _first else "") +
                ", ההסכמים שחתמת מטעם RE/MAX Family זמינים לצפייה ולשמירה:\n"
                "הסכם מוכר:\n" + link + "\nהסכם בלעדיות:\n" + link2)
    else:
        _msg = ("שלום" + ((" " + _first) if _first else "") +
                ", ההסכם שחתמת מטעם RE/MAX Family זמין לצפייה ולשמירה:\n" + link)
    try: web_send_sms(_cl9, _msg)
    except Exception: pass
    if _d360_on():
        try: send_text(_wa_phone(_cl9), _msg)
        except Exception as _e: log.error(f"client signed copy wa error: {_e}")

def _parse_sign_header(header):
    """מפרק את מחרוזת הכותרת המובנית (תאריך/סוכן/לקוח/נכסים) לשדות לרינדור נקי בעמוד ההסכם."""
    import re as _re2
    out = {"date": "", "agent": "", "client": "", "phone": "", "cid": "", "props": [], "caddr": "", "email": ""}
    for ln in str(header or "").split("\n"):
        ln = ln.strip()
        if not ln:
            continue
        # [10/11 אייל — עיצוב חתימה טובה] שורות רשות מטופס ההחתמה; כותרות ישנות בלעדיהן
        if ln.startswith("כתובת הלקוח:"):
            out["caddr"] = ln[len("כתובת הלקוח:"):].strip()
            continue
        if ln.startswith("מייל הלקוח:"):
            out["email"] = ln[len("מייל הלקוח:"):].strip()
            continue
        if ln.startswith("תאריך:"):
            m = _re2.search(r"תאריך:\s*([^·]+)", ln)
            if m: out["date"] = m.group(1).strip()
            m = _re2.search(r"הסוכן:\s*(.+)$", ln)
            if m: out["agent"] = m.group(1).strip()
        elif ln.startswith("לקוח:"):
            parts = [p.strip() for p in ln[len("לקוח:"):].strip().split("·")]
            if parts and parts[0]: out["client"] = parts[0]
            for p in parts[1:]:
                if "טל" in p: out["phone"] = _re2.sub(r"[^0-9+\-]", "", p)
                elif "ז" in p and "ת" in p: out["cid"] = _re2.sub(r"[^0-9]", "", p)
        elif ln.startswith("נכס:"):
            seg = ln[len("נכס:"):].strip().split("·")
            addr = seg[0].strip()
            price = ""
            for s in seg[1:]:
                if "מחיר" in s: price = _re2.sub(r"[^0-9,]", "", s)
            if addr: out["props"].append({"addr": addr, "price": price})
        elif _re2.match(r"^\d+\.", ln):
            m = _re2.match(r"^\d+\.\s*(.+?)\s*—\s*(.+)$", ln)
            if m:
                out["props"].append({"addr": m.group(1).strip(), "price": _re2.sub(r"[^0-9,]", "", m.group(2))})
            else:
                out["props"].append({"addr": _re2.sub(r"^\d+\.\s*", "", ln), "price": ""})
    return out

def _sign_price_label(docs):
    """כותרת עמודת המחיר בטבלת הנכסים (עיצוב חתימה טובה, 10/11): לפי סוג ההסכם הראשון."""
    d0 = (docs or [{}])[0] if docs else {}
    dt = str(d0.get("deal_type", "")).upper()
    tt = str(d0.get("title", ""))
    if "/" in tt or "ו/או" in tt:            # קניה/שכירות · מכירה ו/או השכרה
        return "מחיר מבוקש"
    if "CLIENT_RENT" in dt or "OWNER_RENT" in dt or "שכירות" in tt or "השכרת" in tt:
        return "מחיר שכירות מבוקש"
    if "CLIENT" in dt or "קניי" in tt or "קניה" in tt:
        return "מחיר קניה מבוקש"
    if "OWNER" in dt or "מכירת" in tt or "בלעדיות" in tt:
        return "מחיר מכירה מבוקש"
    return "מחיר מבוקש"

def _sign_split_notes(body):
    """ההערות מטופס ההחתמה מודבקות לסוף גוף ההסכם ('\\n\\nהערות: …') → (גוף, הערות) לסקשן נפרד."""
    b = str(body or "")
    i = b.rfind("\n\nהערות: ")
    if i < 0:
        return b, ""
    return b[:i].rstrip(), b[i + len("\n\nהערות: "):].strip()

def _sign_keep_refs(body_html):
    """[10/11 אייל: 'תתקן את ה-5.2, נראה לא ברור'] הפניה לסעיף לא נשברת לשורה חדשה ולא נקראת הפוך:
    'בסעיף 5.1 וגם 5.2.' — רווחים קשיחים בתוך ההפניה, והמספר בבידוד כיוון (bdi) כדי שהנקודה שאחריו לא תקפוץ."""
    t = str(body_html or "")
    t = re.sub(r"(סעיפים|סעיף)\s+(\d+(?:\.\d+)*)", "\\1\u00a0\\2", t)
    t = re.sub(r"(\d+(?:\.\d+)+)\s+(וגם|ו-|או)\s+(\d+(?:\.\d+)+)", "\\1\u00a0\\2\u00a0\\3", t)
    t = re.sub(r"(?<=[\s\u00a0])(\d+\.\d+)(?=[.,)])", r"<bdi>\1</bdi>", t)
    return t

def _sign_mark_excl(body_html):
    """[10/11 אייל] בהסכם בלעדיות — תקופת הבלעדיות מודגשת: 'מיום X ועד יום Y' (על טקסט שכבר עבר escape)."""
    _d = r"(\d{1,2}[/.]\d{1,2}[/.]\d{2,4})"   # רק הזוג 'מיום X ועד יום Y' — לא 'מיום' של תאריך הסכם המוכר
    return re.sub(r"מיום(\s+)" + _d + r"(\s+)ועד יום(\s+)" + _d,
                  r"מיום\1<mark class=xd>\2</mark>\3ועד יום\4<mark class=xd>\5</mark>", str(body_html or ""))

def _sign_fmt_price(v):
    """תצוגה בלבד (10/11): '2090000' → '2,090,000'; כל דבר אחר — כמו שהוא."""
    t = str(v or "").strip()
    return "{:,}".format(int(t)) if t.isdigit() and len(t) >= 4 else t

def _sign_fmt_phone(v):
    """תצוגה בלבד (10/11): '+97252-320-4372' → '052-3204372'; מספר שאינו נייד ישראלי — כמו שהוא."""
    d = re.sub(r"\D", "", str(v or ""))
    if d.startswith("972") and len(d) == 12:
        d = "0" + d[3:]
    return (d[:3] + "-" + d[3:]) if (len(d) == 10 and d.startswith("05")) else str(v or "")

def _sign_fmt_when(iso):
    """'2026-11-04T19:49:57+02:00' → '19:49 · 04/11/2026' (שעת החתימה מתחת לקו 'תאריך ושעה')."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", str(iso or ""))
    if not m:
        return ""
    return "%s:%s · %s/%s/%s" % (m.group(4), m.group(5), m.group(3), m.group(2), m.group(1))

def _pick_avatar_phone(cands, local_has, db_phones):
    """תמונת הסוכן בדף ההסכם (אייל 18/10, רפי): קודם מספר עם קובץ בדיסק, אחר כך מספר עם
    תמונה ב-Supabase (הדיסק מתאפס בפריסה). db_phones=None (לא ידוע) → המספר הראשון כמו פעם;
    ידוע שאין תמונה → '' (האות בלבד, בלי תמונה שבורה)."""
    for c in cands or []:
        if local_has(c):
            return c
    if db_phones is None:
        return (cands or [""])[0]
    for c in cands or []:
        if c in db_phones:
            return c
    return ""


@app.route("/s/<token>")
def public_sign_doc(token):
    """עמוד ציבורי של ההסכם החתום (ללא התחברות) — נפתח מהקישור בשורת החתימה / מה-SMS.
    עם cache: מסמך חתום קבוע לנצח (6ש'); ממתין-לחתימה — 120ש'. בלי זה כל פתיחה
    משכה מ-Apps Script (נמדד 20-40ש' בזמן האטה של גוגל) ותקעה thread."""
    import html as _h
    _ck = "signdoc:" + token
    j = _cache_get(_ck, 21600)
    if j is not None and str(((j.get("doc") or {}) if isinstance(j, dict) else {}).get("status", "")) != "signed":
        j = _cache_get(_ck, 120)   # טרם נחתם — טריות קצרה, שהחתימה תופיע מהר
    if j is None:
        j = _signdoc_get(token)
        if j and j.get("ok") and j.get("found"):
            _cache_put(_ck, j)
    if not (j and j.get("ok") and j.get("found")):
        _dbg = _h.escape(str(j)[:400]) if j else "אין תגובה מ-Apps Script (None)"
        return ("<!DOCTYPE html><html dir=rtl lang=he><head><meta charset=utf-8>"
                "<meta name=viewport content='width=device-width,initial-scale=1'><title>מסמך</title></head>"
                "<body style='font-family:Arial;text-align:center;padding:40px'><h2>המסמך לא נמצא</h2>"
                "<p>ייתכן שהקישור שגוי או שפג תוקפו.</p>"
                "<p style='color:#bbb;font-size:11px;direction:ltr;word-break:break-all'>token=" + _h.escape(token) +
                "<br>resp=" + _dbg + "</p></body></html>"), 404
    doc = j.get("doc", {})
    header = str(doc.get("header", ""))
    try:
        docs = _json.loads(doc.get("docs") or "[]")
    except Exception:
        docs = []
    signature = str(doc.get("signature", ""))
    status = str(doc.get("status", "signed"))
    # [10/11 אייל — עיצוב חתימה טובה] כותרת ההסכם הראשון עולה לראש העמוד (h1); הערות → סקשן נפרד
    _t0 = str((docs[0].get("title") if docs else "") or "")
    _ref = ""
    if " · להסכם מס' " in _t0:
        _t0, _ref = _t0.split(" · להסכם מס' ", 1)
    _notes = []
    docs_html = ""
    for _i, d in enumerate(docs):
        _b, _nt = _sign_split_notes(d.get("body", ""))
        if _nt and _nt not in _notes:
            _notes.append(_nt)
        _bh = _sign_keep_refs(_h.escape(_b))
        if "EXCLUSIVE" in str(d.get("deal_type", "")).upper() or "בלעדיות" in str(d.get("title", "")):
            _bh = _sign_mark_excl(_bh)
        docs_html += "<div class=doc>%s<div class=body>%s</div></div>" % (
            ("<h2>%s</h2>" % _h.escape(str(d.get("title", "")))) if _i else "", _bh)
    if _notes:
        docs_html += ("<div class=notes><h4>הערות ותוספות להסכם:</h4>" +
                      "".join("<div class=nt>%s</div>" % _h.escape(x) for x in _notes) + "</div>")
    # הסכם המשך (בלעדיות): מוצג כ"חתימה ממתינה" מתחת להסכם המוכר, ונפתח אחרי חתימתו
    _next_tok = str((docs[0].get("next_token") if docs else "") or "")
    _next_title = str((docs[0].get("next_title") if docs else "") or "")
    _sib_pending = False
    if _next_tok and status == "pending":
        try:   # מציגים "חתימה ממתינה" רק כשהאח באמת טרם נחתם (Supabase — מילישניות)
            _sj = _signdoc_get(_next_tok)
            _sib_pending = bool(_sj and _sj.get("found")
                                and str((_sj.get("doc") or {}).get("status", "")) != "signed")
        except Exception:
            _sib_pending = True   # ספק — עדיף להציג
    if _sib_pending:
        docs_html += ("<div style='display:flex;align-items:center;gap:11px;background:#faf8f4;border:1.5px dashed var(--gold);"
                      "border-radius:14px;padding:13px 15px;margin-top:4px'>"
                      "<div style='width:10px;height:10px;border-radius:50%;background:var(--gold);flex:0 0 auto'></div>"
                      "<div><div style='font-weight:800;font-size:14px'>" + _h.escape(_next_title or "הסכם בלעדיות") + " · חתימה ממתינה</div>"
                      "<div style='font-size:12.5px;color:#67707e;font-weight:600'>ייפתח לחתימה מיד לאחר חתימת ההסכם הזה</div></div></div>")
    _when = _sign_fmt_when(doc.get("signed_at", ""))
    sig_html = (("<p class=terms><span class=cb>✓</span> הלקוח אישר את "
                 "<a href='/sign-terms' target='_blank' rel='noopener'>תנאי השימוש ומדיניות הפרטיות</a> של מערכת החתימה</p>"
                 "<div class=sigs><div><div class=sv><img src='" + _h.escape(signature, quote=True) + "' alt='חתימה'></div>"
                 "<div class=ln>חתימה</div></div>"
                 "<div><div class='sv dt'>" + _h.escape(_when) + "</div><div class=ln>תאריך ושעה</div></div></div>")
                if signature else "")
    _head = ("<!DOCTYPE html><html dir=rtl lang=he><head><meta charset=utf-8>"
             "<meta name=viewport content='width=device-width,initial-scale=1'>"
             "<link href='https://fonts.googleapis.com/css2?family=Heebo:wght@400;500;600;700;800;900&display=swap' rel='stylesheet'>"
             "<title>הסכם — RE/MAX Family</title><style>"
             ":root{--ink:#15263b;--gold:#bb8a2c;--green:#1f8a4c;--muted:#8b93a1;--line:#efece6}"
             "*{box-sizing:border-box}"
             "body{font-family:'Heebo',Arial,sans-serif;background:#f6f5f2;color:var(--ink);margin:0;padding:22px 14px 40px;direction:rtl;letter-spacing:-.011em;-webkit-font-smoothing:antialiased}"
             ".page{max-width:820px;margin:0 auto;background:#fff;padding:34px 40px 28px;border-radius:4px;box-shadow:0 6px 20px rgba(30,58,95,.08);border:1px solid #e4e1da;color:#111}"
             ".logobar{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;padding-bottom:14px;margin-bottom:6px;border-bottom:1.5px solid #d9d9d9}"
             ""
             ".logobar img{height:56px;width:auto;object-fit:contain;flex:0 0 auto;border:1px solid #eee;padding:5px;background:#fff}"
             ".agentbox .an{font-size:17px;font-weight:800;color:#1E3A5F}"
             ".agentbox .al{font-size:13.5px;color:#555;font-weight:500;margin-top:2px}"
             ".doctitle{text-align:center;font-size:21px;font-weight:800;margin:22px 0 2px;line-height:1.35}.docnum{text-align:center;font-size:16px;font-weight:700;margin:0 0 4px}.docnum span{color:#C29435;font-size:26px;font-weight:800}.docref{text-align:center;font-size:13.5px;color:#444;margin-bottom:4px}"
             ".cline{font-size:14.5px;color:#111;font-weight:500;line-height:2;text-align:center;margin:12px 0 16px}"
             ".cline u{font-weight:600;text-decoration-color:#888;text-underline-offset:4px}.cline .cp{display:inline-block;margin:0 6px}mark.xd{background:#FBF1D6;color:#111;font-weight:800;text-decoration:underline;text-underline-offset:4px;padding:0 3px;border-radius:3px}"
             ".ptt{font-size:15px;font-weight:700;color:#111;margin:0 0 7px}"
             ""
             ".ptable{width:100%;border-collapse:collapse;margin-bottom:20px}"
             ".ptable th{background:#f0f0f0;font-size:14px;color:#111;font-weight:700;padding:9px 12px;text-align:start;border:1px solid #bbb}"
             ".ptable td{padding:10px 12px;font-size:14.5px;font-weight:500;border:1px solid #bbb}"
             ""
             ".doc{margin-bottom:18px}"
             ".doc h2{font-size:18px;font-weight:800;margin:26px 0 10px;text-align:center;line-height:1.35}"
             ".doc .body{font-size:14.5px;line-height:1.85;color:#111;white-space:pre-line;text-align:justify}.notes{margin:18px 0 6px}.notes h4{font-size:15px;font-weight:800;margin:0 0 6px}.notes .nt{white-space:pre-line;font-size:14.5px;line-height:1.9}.terms{font-size:14px;margin:20px 0 6px;color:#111}.terms a{color:#2E6BD6}.cb{display:inline-flex;width:16px;height:16px;border:1.5px solid #1E3A5F;align-items:center;justify-content:center;font-size:12px;margin-left:6px;color:#1E3A5F;vertical-align:-2px}.sigs{display:flex;gap:40px;margin-top:18px}.sigs>div{flex:1;text-align:center}.sv{height:84px;display:flex;align-items:flex-end;justify-content:center}.sv img{max-height:84px;max-width:100%}.sv.dt{font-size:15px;font-weight:600;padding-bottom:4px}.ln{border-top:1px solid #111;padding-top:5px;font-size:13.5px}"
             ".signbox{margin-top:22px;border-top:2px solid var(--line);padding-top:20px}"
             ".signlbl{font-weight:800;font-size:14px;margin-bottom:8px}"
             ".signinp{width:100%;box-sizing:border-box;padding:13px 14px;font-size:16px;font-weight:700;border:1.5px solid #e0e4e9;border-radius:12px;direction:ltr;text-align:center;letter-spacing:1px;background:#fbfcfd;font-family:inherit}"
             ".signinp::placeholder{color:#bcc2cc;letter-spacing:.5px}"
             "#idmsg{font-size:12.5px;margin-top:6px;font-weight:700;color:var(--green)}"
             ".signpad{width:100%;height:170px;border:1.5px dashed #d6d0c4;border-radius:14px;background:#fff;margin-top:6px;touch-action:none;display:block}"
             ".clrbtn{background:none;border:none;color:var(--muted);font-size:13px;font-weight:700;cursor:pointer;padding:6px}"
             ".sig{margin-top:20px;border-top:1px solid var(--line);padding-top:14px;font-size:14px;font-weight:600}"
             ".sig img{max-width:260px;height:auto}"
             ".pb{display:block;width:100%;max-width:820px;margin:18px auto 6px;padding:16px;background:linear-gradient(180deg,#d4a437,#c0901f);color:#231700;border:none;border-radius:14px;font-size:16px;font-weight:800;font-family:inherit;cursor:pointer;box-shadow:0 8px 20px rgba(187,138,44,.28)}"
             ".agentrow{display:flex;align-items:center;gap:12px}"
             ".avwrap{width:84px;height:84px;border-radius:50%;border:2.5px solid var(--gold);padding:2px;flex:0 0 auto;box-sizing:border-box}"
             ".avin{position:relative;width:100%;height:100%;border-radius:50%;background:#15263b;display:flex;align-items:center;justify-content:center;overflow:hidden}"
             ".avin span{color:#fff;font-size:30px;font-weight:800;line-height:1}"
             ".logobar .avin img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;border:0;padding:0;background:none}"
             ".okcard{text-align:center;padding:14px 0 4px}"
             ".okcard .big{font-size:44px}"
             ".okcard h2{font-size:20px;font-weight:800;margin:8px 0 4px}"
             ".okcard p{font-size:14px;color:#67707e;font-weight:600;margin:0 0 16px;line-height:1.6}"
             ".stickybar{position:fixed;left:0;right:0;bottom:0;padding:10px 14px calc(env(safe-area-inset-bottom,0px) + 12px);"
             "background:linear-gradient(180deg,rgba(246,245,242,0),rgba(246,245,242,.94) 38%);z-index:5}"
             ".stickybar .pb{margin:0 auto;box-shadow:0 10px 26px rgba(187,138,44,.4)}"
             ".greet{font-size:19px;font-weight:800;margin:4px 0 2px}"
             ".greet2{font-size:13.5px;color:#67707e;font-weight:600;margin-bottom:14px}"
             ".agree{display:flex;align-items:flex-start;gap:9px;margin:16px 0 4px;font-size:13.5px;font-weight:600;color:#46505f;line-height:1.55}"
             ".agree input{width:19px;height:19px;margin-top:1px;accent-color:#bb8a2c;flex:0 0 auto}"
             ".backlink{display:block;text-align:center;margin-top:12px;background:none;border:none;color:#67707e;font-size:13.5px;font-weight:700;cursor:pointer;font-family:inherit;text-decoration:underline;width:100%}"
             ".efoot{display:flex;align-items:center;justify-content:center;gap:7px;margin-top:20px;padding-top:14px;border-top:1px solid var(--line);font-size:12px;color:var(--muted);font-weight:600}"
             ".efoot a{color:var(--muted)}"
             "#step2{display:none}"
             "@media(max-width:520px){.page{padding:22px 16px 20px}.logobar img{height:40px}.avwrap{width:66px;height:66px}.doctitle{font-size:19px}.sigs{gap:16px}}"
             "@media print{.pb,.signbox,.stickybar,.efoot,.backlink{display:none}body{background:#fff;padding:0}.page{box-shadow:none;border-radius:0;max-width:100%;border:none}}"
             "</style></head><body><div class=page>")
    _p = _parse_sign_header(header)
    _docnum = "%05d" % ((sum(ord(c) for c in token) * 7) % 90000 + 10000)
    _cid_eff = _p["cid"]
    if not _cid_eff:
        _ev = str(doc.get("event_id", ""))
        if _ev.isdigit() and len(_ev) >= 7: _cid_eff = _ev
    _rows = ""
    for pr in _p["props"]:
        _prc = (_h.escape(_sign_fmt_price(pr["price"])) + " ₪") if pr.get("price") else "—"
        _rows += "<tr><td>" + _h.escape(pr["addr"]) + "</td><td>" + _prc + "</td></tr>"
    _ptbl = ("<div class=ptt>פרטי הנכס" + ("ים" if len(_p["props"]) > 1 else "") + ":</div><table class=ptable><tr><th>כתובת</th><th>" +
             _sign_price_label(docs) + "</th></tr>" + _rows + "</table>") if _p["props"] else ""
    _cparts = []
    _U = lambda lbl, v: "<span class=cp>" + lbl + " <u>" + _h.escape(v) + "</u></span>"
    if _p["client"]: _cparts.append(_U("שם הלקוח:", _p["client"]))
    if _cid_eff: _cparts.append(_U("ת״ז:", _cid_eff))
    if _p["caddr"]: _cparts.append(_U("מכתובת:", _p["caddr"]))
    if _p["email"]: _cparts.append(_U("מייל:", _p["email"]))
    if _p["phone"]: _cparts.append(_U("טלפון:", _sign_fmt_phone(_p["phone"])))
    if _p["date"]: _cparts.append(_U("תאריך:", _p["date"]))
    _ainfo = {}
    if _p["agent"]:
        try: _ainfo = fetch_agents_full().get(_norm_name(_p["agent"]), {})
        except Exception: _ainfo = {}
    _aphone = _fmt_vphone(_ainfo.get("phone", "")) if _ainfo.get("phone") else ""
    _alic = (_ainfo.get("license", "") or "").strip()
    try:   # רישיון שהסוכן הזין באזור האישי גובר על עמודת הגיליון
        _lic_own = (_load_config().get("v2_licenses") or {}).get(_last9(_ainfo.get("phone", "")), "")
        if _lic_own:
            _alic = str(_lic_own)
    except Exception:
        pass
    _agent_box = ""
    if _p["agent"]:
        # תמונת הסוכן מהאפליקציה (כמו בסטורי) — טבעת זהב; בלי תמונה: האות הראשונה על נייבי.
        # הטלפון נפתר מכל מספרי הסוכן הידועים (מפת החברים+אנשי קשר+קונפיג) — ונבחר
        # דווקא המספר שיש לו תמונה שמורה בדיסק, לא סתם הראשון.
        _avraw = ""
        try:
            _av_dir = os.path.join(os.environ.get("MAP_CACHE_DIR", "") or os.path.dirname(os.path.abspath(__file__)), "v2_avatars")
            _cands = []
            try:
                _cands = [c for c in (_last9(x) for x in (_phones_for_name(_p["agent"]) or set())) if c]
            except Exception:
                pass
            _ai9 = "".join(ch for ch in str(_ainfo.get("phone", "")) if ch.isdigit())[-9:]
            if _ai9 and _ai9 not in _cands:
                _cands.append(_ai9)
            _haslocal = lambda c: os.path.exists(os.path.join(_av_dir, c + ".jpg"))
            _dbp = None
            if _cands and not any(_haslocal(c) for c in _cands):
                _dbp = _sbdb.avatar_phones(_cands) if _sbdb else None
            _avraw = _pick_avatar_phone(_cands, _haslocal, _dbp)
        except Exception:
            _avraw = ""
        _aletter = _h.escape(_p["agent"].strip()[:1]) if _p["agent"].strip() else ""
        _av = ("<div class=avwrap><div class=avin><span>" + _aletter + "</span>" +
               (("<img src='/v2/api/avatar?p=" + _avraw + "' alt='' onerror='this.remove()'>") if _avraw else "") +
               "</div></div>")
        _agent_box = ("<div class=agentrow>" + _av +
            "<div class=agentbox><div class=an>" + _h.escape(_p["agent"]) + "</div>" +
            (("<div class=al>רישיון תיווך מס׳: " + _h.escape(_alic) + "</div>") if _alic else "") +
            (("<div class=al>טלפון: " + _h.escape(_aphone) + "</div>") if _aphone else "") +
            "<div class=al>RE/MAX Family</div></div></div>")
    _logobar = "<div class=logobar>" + _agent_box + "<img src='/assets/logo?v=3' alt='RE/MAX Family'></div>"
    _efoot = ("<div class=efoot>"
              "<svg width='16' height='14' viewBox='0 0 118 106'><path d='M58 8L20 44l14 54h48l14-54z' fill='#E4C56B'/><path d='M20 44l-14 8 14 6z' fill='#1E3A5F'/><circle cx='40' cy='34' r='4.2' fill='#1E3A5F'/></svg>"
              "מופעל על ידי אפי · <a href='/sign-terms' target='_blank' rel='noopener'>תנאי שימוש ופרטיות</a></div>")
    meta_html = (_logobar +
        (("<div class=doctitle>" + _h.escape(_t0) + "</div>") if _t0 else "") +
        "<div class=docnum>מס׳ <span>" + _docnum + "</span></div>" +
        (("<div class=docref>מצורף להסכם הזמנת שירותי תיווך מס׳ " + _h.escape(_ref) + "</div>") if _ref else "") +
        (("<div class=cline>" + " &nbsp; ".join(_cparts) + "</div>") if _cparts else "") +
        _ptbl)
    if status == "pending":
        _greet = ("<div class=greet>שלום" + ((" " + _h.escape(_p["client"])) if _p["client"] else "") + ",</div>"
                  "<div class=greet2>קראת את ההסכם — נשאר רק לאמת זהות ולחתום. לוקח פחות מדקה.</div>")
        _form = ("<div id=step1>" + docs_html +
                 "<div style='height:66px'></div></div>"   # מרווח לכפתור הצף
                 "<div id=step2><div class=signbox style='border-top:none;margin-top:4px;padding-top:0'>" +
                 _greet +
                 "<div class=signlbl>תעודת זהות</div>"
                 "<input id=cid class=signinp type=text inputmode=numeric maxlength=9 name=sg_tz autocomplete=off autocorrect=off data-form-type=other data-lpignore=true placeholder='9 ספרות' oninput='chkId()'>"
                 "<div id=idmsg></div>"
                 "<div class=signlbl style='margin-top:14px'>✍️ חתימה באצבע, בתוך המסגרת</div>"
                 "<canvas id=pad class=signpad></canvas>"
                 "<div style='text-align:left'><button class=clrbtn onclick='clrPad()'>נקה וחתום מחדש</button></div>"
                 "<label class=agree><input id=agree type=checkbox> קראתי את ההסכם ואני מסכים/ה "
                 "<a href='/sign-terms' target='_blank' rel='noopener'>לתנאי השימוש והפרטיות</a> של מערכת החתימה</label>"
                 "<button id=sbtn class=pb onclick='doSign()'>✅ אשר וחתום</button>"
                 "<button class=backlink onclick='backToDoc()'>חזרה לקריאת ההסכם</button>"
                 "</div></div>" + _efoot + "</div>"
                 "<div class=stickybar id=contBar><button class=pb onclick='showSign()'>המשך לחתימה ›</button></div>")
        _js = ("<script>var TOKEN=" + _json.dumps(token) + ",NEXT=" + _json.dumps(_next_tok) + ",NEXTT=" + _json.dumps(_next_title) + ";"
               "function showSign(){document.getElementById('step1').style.display='none';"
               "document.getElementById('contBar').style.display='none';"
               "document.getElementById('step2').style.display='block';"
               "szPad();window.scrollTo(0,0);}"
               "function backToDoc(){document.getElementById('step2').style.display='none';"
               "document.getElementById('step1').style.display='block';"
               "document.getElementById('contBar').style.display='block';window.scrollTo(0,0);}"
               "function validIL(v){v=String(v).replace(/\\D/g,'');if(v.length>9)return false;while(v.length<9)v='0'+v;var s=0;for(var i=0;i<9;i++){var n=parseInt(v[i],10)*((i%2)+1);if(n>9)n-=9;s+=n;}return s%10===0;}"
               "function chkId(){var v=document.getElementById('cid').value;var m=document.getElementById('idmsg');if(!v){m.textContent='';return;}if(validIL(v)){m.textContent='✓ תקין';m.style.color='#1a8a4a';}else{m.textContent='✗ ת״ז לא תקינה';m.style.color='#c0392b';}}"
               "var cv=document.getElementById('pad'),cx=cv.getContext('2d'),drawing=false,signed=false;"
               "function szPad(){var r=cv.getBoundingClientRect();if(r.width<10)return;cv.width=r.width;cv.height=180;cx.lineWidth=2.5;cx.lineCap='round';cx.lineJoin='round';cx.strokeStyle='#0D1B2A';}"
               "szPad();"
               "function pos(e){var r=cv.getBoundingClientRect();var t=(e.touches&&e.touches[0])?e.touches[0]:e;return{x:t.clientX-r.left,y:t.clientY-r.top};}"
               "function dn(e){drawing=true;var p=pos(e);cx.beginPath();cx.moveTo(p.x,p.y);if(e.cancelable)e.preventDefault();}"
               "function mv(e){if(!drawing)return;var p=pos(e);cx.lineTo(p.x,p.y);cx.stroke();signed=true;if(e.cancelable)e.preventDefault();}"
               "function up(){drawing=false;}"
               "cv.addEventListener('mousedown',dn);cv.addEventListener('mousemove',mv);window.addEventListener('mouseup',up);"
               "cv.addEventListener('touchstart',dn,{passive:false});cv.addEventListener('touchmove',mv,{passive:false});cv.addEventListener('touchend',up);"
               "function clrPad(){cx.clearRect(0,0,cv.width,cv.height);signed=false;}"
               "function doSign(){var id=(document.getElementById('cid').value||'').replace(/\\D/g,'');if(!id){alert('נא להזין תעודת זהות');return;}if(!validIL(id)){alert('תעודת הזהות אינה תקינה');return;}if(!signed){alert('נא לחתום בתיבת החתימה');return;}"
               "if(!document.getElementById('agree').checked){alert('נא לאשר את תנאי השימוש והפרטיות');return;}"
               "var tw=440,th=Math.round(tw*cv.height/cv.width);var c=document.createElement('canvas');c.width=tw;c.height=th;var x=c.getContext('2d');x.fillStyle='#fff';x.fillRect(0,0,tw,th);x.drawImage(cv,0,0,tw,th);var sig=c.toDataURL('image/jpeg',0.55);"
               "var b=document.getElementById('sbtn');b.disabled=true;b.textContent='שומר…';"
               "fetch('/api/sign/complete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:TOKEN,cid:id,signature:sig})}).then(function(r){return r.json();}).then(function(r){if(r&&r.ok){"
               "var NX=(r.next!==undefined)?r.next:NEXT,NXT=(r.next_title)||NEXTT;var okh = NX"
               # הכתובת נאפית לתוך ה-onclick בזמן בניית הכרטיס — onclick רץ בסקופ גלובלי,
               # שם NX לא קיים (24/08: הכפתור "לא הוביל לטופס הבלעדיות" — ReferenceError שקט)
               "? '<div class=okcard><div class=big>✅</div><h2>ההסכם נחתם</h2><p>נותר הסכם אחד לחתימה: '+(NXT||'ההסכם הנוסף')+'.</p><button class=pb onclick=\"location.href=\\''+('/s/'+encodeURIComponent(NX))+'\\'\">המשך לחתימת '+(NXT||'ההסכם הנוסף')+' ›</button></div>'"
               ": '<div class=okcard><div class=big>🎉</div><h2>ההסכם נחתם ונשמר</h2><p>עותק חתום נשמר אצל המתווך.<br>מומלץ לשמור עותק גם אצלך.</p><button class=pb onclick=\"location.reload()\">צפייה במסמך החתום · שמירת PDF</button></div>';"
               "document.getElementById('step2').innerHTML=okh;"
               "window.scrollTo(0,0);}else{b.disabled=false;b.textContent='✅ אשר וחתום';alert('שמירה נכשלה: '+((r&&r.reason)||'שגיאה'));}}).catch(function(){b.disabled=false;b.textContent='✅ אשר וחתום';alert('שגיאת רשת');});}"
               "</script>")
        return _head + meta_html + _form + _js + "</body></html>"
    _tail = (docs_html + sig_html + _efoot + "</div>"
             "<button class=pb onclick='window.print()'>שמור / הדפס PDF</button></body></html>")
    return _head + meta_html + _tail

@app.route("/api/dev/sources", methods=["GET"])
def api_dev_sources():
    """מצב מקורות הנתונים — אילו מודולים קוראים מ-Supabase ואילו מהגיליון. מפתח בלבד."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    flags = {"נכס נולד": NEWBORN_SOURCE, "שיחות": CALLS_SOURCE, "חתימות": SIGNATURES_SOURCE,
             "קונים": BUYERS_SOURCE, "שת\"פ": EXCL_SOURCE, "נכסים": PROPS_SOURCE, "קונפיג": CONFIG_SOURCE}
    on_sb = [k for k, v in flags.items() if v == "supabase"]
    return jsonify({"ok": True, "flags": flags,
                    "supabase_ready": bool(_sbdb and _sbdb.enabled()),
                    "all_on_supabase": len(on_sb) == len(flags),
                    "count": f"{len(on_sb)}/{len(flags)}"})

@app.route("/api/dev/diag", methods=["GET"])
def api_dev_diag():
    """אבחון חיבור הקונפיג ל-Apps Script — לזיהוי 'השמירה נכשלה'."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    raw_get = _buyers_apps_post("getconfig", {})
    getok = bool(raw_get and raw_get.get("ok") and "config" in raw_get)
    if CONFIG_SOURCE == "supabase":
        # 🐞 02/11 07:19: הבדיקה שמרה קונפיג שלם כ'ניסוי'; בקריאה שנפלה לגיליון זה החזיר את אוגוסט
        # ומחק את כל המפתחות החדשים. במצב Supabase הבדיקה קוראת בלבד, לא כותבת.
        try:
            wrote = readback = bool(_sbdb.fetch_config())
        except Exception:
            wrote = readback = False
    else:
        probe = dict(_load_config()); probe["_diag_ts"] = int(time.time())
        wrote = _save_config(probe)
        raw2 = _buyers_apps_post("getconfig", {})
        readback = bool(raw2 and raw2.get("ok") and ("_diag_ts" in (raw2.get("config") or "")))
    if getok and wrote and readback:
        msg = "✅ החיבור תקין — שמירה וקריאה עובדות."
    elif not APPS_SCRIPT_URL:
        msg = "❌ APPS_SCRIPT_URL לא מוגדר בשרת."
    elif not getok:
        msg = "❌ getconfig לא עונה ok — ה-Apps Script כנראה לא פרוס בגרסה חדשה (חסר getconfig/setconfig), או טוקן שגוי."
    elif not wrote or not readback:
        msg = "❌ setconfig לא כותב — ודא שפרסת גרסה חדשה ושלגיליון יש הרשאת כתיבה."
    else:
        msg = "⚠️ מצב לא ידוע."
    # [PERF-4 מדידה] גודל בלוב הקונפיג + הרכבו — לדעת מתי ארכוב nbStatus נהיה נחוץ
    _cfg_stats = {}
    try:
        _cfg = _load_config()
        _cfg_stats = {"config_kb": round(len(_json.dumps(_cfg, ensure_ascii=False)) / 1024, 1),
                      "nbStatus_n": len(_cfg.get("nbStatus") or {}),
                      "nbNotes_n": sum(len(v) for v in (_cfg.get("nbNotes") or {}).values() if isinstance(v, list))}
    except Exception:
        pass
    return jsonify({"ok": True, "msg": msg, "url_set": bool(APPS_SCRIPT_URL),
                    "getconfig_ok": getok, "write_ok": bool(wrote), "readback_ok": readback,
                    "raw": str(raw_get)[:200], **_cfg_stats})

# ── History (calls + signatures) ───────────────────────────────────────────────
def _call_uid(c):
    """מזהה יציב לשיחה. אם אין event_id (קורה בחלק מהשיחות) — בונים hash דטרמיניסטי
    מהטלפון+הזמן+הסוכן, כדי שאפשר יהיה להסתיר/לשחזר גם שיחות ללא מזהה."""
    eid = str(c.get("event_id", "") or "").strip()
    if eid: return eid
    base = (str(c.get("caller_phone", "")) + "|" + str(c.get("received_at", "")) +
            "|" + str(c.get("agent_phone", "")) + "|" + str(c.get("status", "")))
    return "h" + _hashlib.md5(base.encode("utf-8")).hexdigest()[:16]

def _etag_wrap(payload):
    """[SWR 24/08] טביעת-אצבע לתשובות ה-API הכבדות: הקליינט שולח ?etag= של התשובה
    הקודמת; אין שינוי → {"unchanged": true} זעיר במקום מאות KB. המסכים מציירים מיד
    מהעותק המקומי ומרעננים ברקע — אותה טריות, בלי המתנה. הדפוס של /api/newborn [PERF-3]."""
    import zlib as _zl
    _etag_in = (request.args.get("etag", "") or "").strip()
    _tag = format(_zl.crc32(_json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                        default=str).encode("utf-8")) & 0xffffffff, "08x")
    if _etag_in and _etag_in == _tag:
        return jsonify({"ok": True, "unchanged": True, "etag": _tag})
    payload["etag"] = _tag
    return jsonify(payload)

def _calls_for_session(s, calls):
    """[REC-APP 08/12 אייל: 'רק הסוכן יכול לשמוע ומנהל את כולם' + '(המתאמת) לשמוע רק את עצמה']
    אילו הקלטות המשתמש רשאי לשמוע: מנהל — הכל; סוכן ומתאמת — רק השיחות שלהם (לא של שותף או סוכן משויך)."""
    if s.get("role") == "admin":
        return list(calls or [])
    own = set(s.get("phones") or ([s["phone"]] if s.get("phone") else []))
    own = {_last9(p) for p in own} - {""}
    return [c for c in calls or [] if _last9(c.get("agent_phone", "")) in own]   # סוכן ומתאמת — רק השיחות שלהם


@app.route("/api/history", methods=["GET"])
def api_history():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    eff = s
    if s["role"] == "admin":                       # "צפה כסוכן" — למנהל בלבד (לפי שם)
        as_name = request.args.get("as", "").strip()
        if as_name:
            phones = _phones_for_name(as_name)
            if phones:
                eff = {"role": "agent", "name": as_name, "phones": phones}
    calls = web_fetch_raw("שיחות"); sigs = get_signings()
    all_calls = calls
    coord_ids = set()   # [08/12] שיחות יוצאות של המתאמת שמוצגות לסוכן — בלי הקלטה
    if eff["role"] == "coordinator":
        agset = set(eff.get("agents") or [])
        names = set(_canon_key(n) for n in (eff.get("agent_names") or []))
        for a in agset:
            nm = _canon_key(web_phone_name_map().get(a, ""))
            if nm: names.add(nm)
        names.discard("")
        # [08/12 אייל: 'למה המתאמת רוני אלייב לא רואה את השיחות שלה ושל הסוכנים שלה?'] המתאמת מחייגת בעצמה
        # (חייגן / click2call — השיחה נרשמת על הטלפון שלה) ולכן גם השיחות שלה; וסוכן לפי טלפון או לפי שם
        own = {_last9(p) for p in (eff.get("phones") or [eff.get("phone", "")])} - {""}
        own |= {_last9(p) for p in _phones_for_name(eff.get("name", ""))} - {""}
        cset = agset | own
        calls = [c for c in calls if _last9(c.get("agent_phone", "")) in cset
                 or (names and _canon_key(c.get("agent", "")) in names)]
        sigs  = [g for g in sigs if _canon_key(g.get("agent", "")) in names]
    elif eff["role"] != "admin":
        _team = _team_for(eff["name"])
        if _team:
            tphones, tkeys = _team
            own = set(eff.get("phones") or ([eff["phone"]] if eff.get("phone") else []))
            tphones = tphones | own
            calls = [c for c in calls if _last9(c.get("agent_phone", "")) in tphones]
            sigs  = [g for g in sigs if _canon_key(g.get("agent", "")) in tkeys]
        else:
            nm = _canon_key(eff["name"])
            if eff.get("phones"):
                pset = eff["phones"]
                calls = [c for c in calls if _last9(c.get("agent_phone", "")) in pset]
            else:
                ph = eff["phone"]
                calls = [c for c in calls if _last9(c.get("agent_phone", "")) == ph]
            sigs  = [g for g in sigs if _canon_key(g.get("agent", "")) == nm]
        # [08/12 אייל: 'שהסוכנים של המתאמת יראו את השיחות היוצאות של המתאמת (אבל לא יוכלו לשמוע הקלטות)']
        try:
            mine = {_last9(p) for p in (eff.get("phones") or [eff.get("phone", "")])} - {""}
            cphones = {cp for cp, v in _coordinators_all().items() if set(v.get("agents") or ()) & mine} - mine
            if cphones:
                have = {_call_uid(c) for c in calls}
                extra = [c for c in all_calls if _last9(c.get("agent_phone", "")) in cphones
                         and str(c.get("status", "")).upper() in ("CALL2CALL", "C2C_MISS") and _call_uid(c) not in have]
                coord_ids = {_call_uid(c) for c in extra}
                calls = list(calls) + extra
        except Exception as _ce:
            log.warning(f"history coord calls: {_ce}")
    _hidden = _fetch_hidden_calls()
    if request.args.get("hidden") == "1":
        calls = [c for c in calls if _call_uid(c) in _hidden]
    else:
        calls = [c for c in calls if _call_uid(c) not in _hidden]
    calls.sort(key=lambda c: _epoch_from_iso(c.get("received_at", "")), reverse=True)
    sigs.sort(key=lambda g: _excl_epoch(g.get("received_at", "")), reverse=True)
    call_out = []
    for c in calls[:500]:
        raw = str(c.get("transcript_summary", ""))
        m = re.search(r"https?://\S+", raw)
        callback = m.group(0) if (m and ("maskyoo" in raw or "click2call" in raw)) else ""
        # Maskyoo ביטלה את click2call_link (02/11/2026) — קישור כזה כבר לא מחייג; בלי callback
        # 'חייג חזרה' עובר ל-c2cDial (create_maskyoo_call_v2 דרך Make).
        if "click2call_link" in callback: callback = ""
        text = re.sub(r"https?://\S+", "", raw)
        text = re.sub(r"\*", "", text)                       # נקה כוכביות (סימון bold של וואטסאפ)
        text = re.sub(r"AI מתמלל ומסכם שיחות", "", text)
        text = re.sub(r"[ \t]+", " ", text).strip()
        client_details = ""
        mi = text.find("פרטים שנאספו על הלקוח")
        if mi >= 0:
            client_details = text[mi:].strip()
            text = text[:mi].strip()
        # אם אחרי הסרת התווית "סיכום השיחה:" לא נשאר תוכן אמיתי — אין סיכום
        if not re.sub(r"[\s.\-–—:·•]", "", re.sub(r"^\s*סיכום השיחה:?\s*", "", text)):
            text = ""
        caller_disp, caller_tel = _il_phone(c.get("caller_phone", ""))
        call_out.append({
            "time": _fmt_il_dt(c.get("received_at", "")),
            "status": str(c.get("status", "")).upper(),
            "caller": caller_disp,
            "tel": caller_tel,
            "wa": _wa_phone(c.get("caller_phone", "")),
            "duration": c.get("duration_sec", ""),
            "agent": (c.get("agent", "") or "").strip(),
            "summary": text,
            "clientDetails": client_details,
            "review": str(c.get("call_review", "") or "").replace("*", "").strip(),
            "callback": callback,
            "id": _call_uid(c),
            "ts": _epoch_from_iso(c.get("received_at", "")),
            "coord": _call_uid(c) in coord_ids,   # שיחה של המתאמת — מוצגת, בלי השמעה
        })
    sig_out = [{
        "time": (_fmt_il_dt(g.get("received_at", "")) or str(g.get("received_at", "") or "").strip()),
        "type": _deal_label(g.get("deal_type", "")),
        "client": (g.get("client_name", "") or "").strip(),
        "address": ", ".join([x for x in [g.get("address", ""), g.get("city", "")] if x]),
        "pct": _web_valid_pct(g.get("commission_pct")),
        "link": (str(g.get("commission_pct")).strip()
                 if isinstance(g.get("commission_pct"), str) and re.search(r"https?://", str(g.get("commission_pct"))) else ""),
        "agent": (g.get("agent", "") or "").strip(),
        "ts": _excl_epoch(g.get("received_at", "")),
        "eid": str(g.get("event_id", "") or "").strip(),
        "notes": (g.get("notes") or g.get("הערות") or "").strip(),
        "raw": str(g.get("received_at", "") or "").strip(),
    } for g in sigs[:500]]
    # שעת החתימה האמיתית (sign_docs ב-Supabase) — "נחתם · <מתי נחתם>" במקום שעת השליחה.
    # מסמכים מלפני המעבר (05/08) אינם בטבלה — יציגו את שעת השליחה כמו קודם.
    _sdt = _cache_get("signdoc_times", 60)
    if _sdt is None:
        _sdt = (_sbdb.signdoc_times() if (_sbdb and _sbdb.enabled()) else {})
        _cache_put("signdoc_times", _sdt)
    for _r0 in sig_out:
        _lk = _r0.get("link") or ""
        if "/s/" in _lk:
            _sa = _sdt.get(_lk.rsplit("/s/", 1)[-1].strip("/ "))
            if _sa:
                _r0["signed_time"] = _fmt_il_dt(_sa) or _sa
                _r0["ts_eff"] = _excl_epoch(_sa) or _r0.get("ts") or 0
    # 17/09 (אייל: "למה החתימה לא לפי השעה?"): הכרטיס מציג לנחתם את שעת החתימה ולממתין את שעת
    # השליחה — המיון היה לפי received_at (שמתעדכן בכל עדכון מפיירברי) → סדר שלא תואם לשעה שרואים.
    # עכשיו: מיון לפי השעה המוצגת — חתימה כשנחתם, שליחה כשממתין.
    sig_out.sort(key=lambda r: -float(r.get("ts_eff") or r.get("ts") or 0))
    vphone = _vphone_for_name(eff["name"])
    return _etag_wrap({"ok": True, "role": eff["role"], "name": eff["name"],
                       "dev": bool(s.get("dev", False)),
                       "drole": s.get("drole", ""), "tabs": _tabs_for_role(s.get("drole", "")),
                       "vphone": vphone, "calls": call_out, "signatures": sig_out})

# ── [13/11 אייל] טאב 'בלעדיות': מי שהבלעדיות שלו נגמרת בחודש הקרוב — למעלה, עם 'בלעדיות עד' מודגש ──
_EXCL_END_CACHE = {}   # token → תאריך הסיום מגוף ההסכם ('' = אין). הסכם חתום לא משתנה — נשמר לתמיד בזיכרון.
_EXCL_SOON_DAYS = 30

def _excl_parse_date(v):
    """'12/02/2027' / '12.2.27' / '2027-02-12' → date, אחרת None."""
    import datetime as _dx
    t = str(v or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2}).*", t)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = re.fullmatch(r"(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})", t)
        if not m:
            return None
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
    try:
        return _dx.date(y, mo, d)
    except ValueError:
        return None

def _sig_doc_token(g):
    """טוקן מסמך אפי של שורת חתימה: doc_token, קישור /s/<token>, או מזהה בפורמט טוקן (16 תווים)."""
    tok = str(g.get("doc_token") or "").strip()
    if tok:
        return tok
    m = re.search(r"/s/([A-Za-z0-9_-]{8,64})", str(g.get("commission_pct") or ""))
    if m:
        return m.group(1)
    eid = str(g.get("event_id") or "")
    return eid if (re.fullmatch(r"[A-Za-z0-9_-]{16}", eid) and re.search(r"[A-Za-z]", eid)) else ""

def _sig_is_signed(g):
    cp = g.get("commission_pct")
    return bool((isinstance(cp, str) and re.search(r"https?://", cp)) or _web_valid_pct(cp))

def _excl_end_map(sigs, fetch=None):
    """{id(g): date} לחתימות בלעדיות שנחתמו ב-400 הימים האחרונים: excl_to מהשורה, אחרת מגוף ההסכם באפי
    (שאילתה אחת לטוקנים שעוד לא נבדקו). כשל במקור = בלי תאריך; לא נופלים."""
    import time as _tx
    out, need = {}, {}
    cutoff = _tx.time() - 400 * 86400
    for g in sigs or []:
        if "EXCLUSIVE" not in str(g.get("deal_type", "")).upper() or not _sig_is_signed(g):
            continue
        d = _excl_parse_date(g.get("excl_to"))
        if d:
            out[id(g)] = d
            continue
        if (_excl_epoch(g.get("received_at", "")) or 0) < cutoff:
            continue
        tok = _sig_doc_token(g)
        if tok:
            need.setdefault(tok, []).append(g)
    miss = [t for t in need if t not in _EXCL_END_CACHE]
    if miss:
        try:
            if fetch is None:
                import supabase_db as _sbx
                fetch = _sbx.signdoc_excl_to
            _EXCL_END_CACHE.update(fetch(miss) or {})
        except Exception as _e:
            log.warning(f"excl end fetch failed: {_e}")
    for tok, gs in need.items():
        d = _excl_parse_date(_EXCL_END_CACHE.get(tok))
        if d:
            for g in gs:
                out[id(g)] = d
    return out


@app.route("/api/signatures", methods=["GET"])
def api_signatures():
    """חתימות בלבד — קליל ומהיר (לא מושך/מעבד את כל השיחות כמו /api/history)."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    eff = s
    if s["role"] == "admin":
        as_name = request.args.get("as", "").strip()
        if as_name:
            phones = _phones_for_name(as_name)
            if phones:
                eff = {"role": "agent", "name": as_name, "phones": phones}
    sigs = get_signings()
    if eff["role"] == "coordinator":
        names = set(_canon_key(n) for n in (eff.get("agent_names") or []))
        for a in (eff.get("agents") or []):
            nm = _canon_key(web_phone_name_map().get(a, ""))
            if nm: names.add(nm)
        names.discard("")
        sigs = [g for g in sigs if _canon_key(g.get("agent", "")) in names]
    elif eff["role"] != "admin":
        _team = _team_for(eff["name"])
        if _team:
            _tphones, tkeys = _team
            sigs = [g for g in sigs if _canon_key(g.get("agent", "")) in tkeys]
        else:
            nm = _canon_key(eff["name"])
            sigs = [g for g in sigs if _canon_key(g.get("agent", "")) == nm]
    sigs.sort(key=lambda g: _excl_epoch(g.get("received_at", "")), reverse=True)
    # חיפוש בכל ההיסטוריה (בקשת אייל 09/09): q של טוקנים שכולם חייבים להופיע
    # בלקוח/כתובת/עיר/סוכן — רץ לפני תקרת ה-500, כך שההיסטוריה כולה נגישה.
    _q = (request.args.get("q", "") or "").strip().lower()
    if _q:
        _toks = [t for t in _q.split() if t]
        def _sig_match(g):
            hay = " ".join(str(g.get(k, "") or "") for k in
                           ("client_name", "address", "city", "agent")).lower().replace("קריית", "קרית")
            return all(t.replace("קריית", "קרית") in hay for t in _toks)
        sigs = [g for g in sigs if _sig_match(g)]
    try:
        _ends = _excl_end_map(sigs)
    except Exception as _ee:
        log.error(f"signatures excl end error: {_ee}")
        _ends = {}
    # בלעדיות שנגמרת בחודש הקרוב — גם כשהיא ישנה מכדי להיכנס ל-500 האחרונות (6-12 חודשים אחורה)
    import datetime as _dsx
    from zoneinfo import ZoneInfo as _ZIx
    _today = _dsx.datetime.now(_ZIx("Asia/Jerusalem")).date()
    _soon_extra = [g for g in sigs[500:] if id(g) in _ends
                   and 0 <= (_ends[id(g)] - _today).days <= _EXCL_SOON_DAYS]
    _rows = sigs[:500] + _soon_extra
    sig_out = [{
        "time": (_fmt_il_dt(g.get("received_at", "")) or str(g.get("received_at", "") or "").strip()),
        "type": _deal_label(g.get("deal_type", "")),
        "client": (g.get("client_name", "") or "").strip(),
        "address": ", ".join([x for x in [g.get("address", ""), g.get("city", "")] if x]),
        "pct": _web_valid_pct(g.get("commission_pct")),
        "link": (str(g.get("commission_pct")).strip()
                 if isinstance(g.get("commission_pct"), str) and re.search(r"https?://", str(g.get("commission_pct"))) else ""),
        "agent": (g.get("agent", "") or "").strip(),
        "ts": _excl_epoch(g.get("received_at", "")),
        "eid": str(g.get("event_id", "") or "").strip(),
        "notes": (g.get("notes") or g.get("הערות") or "").strip(),
        "raw": str(g.get("received_at", "") or "").strip(),
        "exclTo": (_ends[id(g)].strftime("%d/%m/%Y") if id(g) in _ends else ""),
        # 01/12: טוקן לעריכה — רק לטופס אפי שעוד לא נחתם, ורק לסוכן שהטופס על שמו (השרת בודק שוב בשמירה)
        "etok": (_sign_row_token(g)
                 if (not str(g.get("commission_pct") or "").strip()
                     and _canon_key(g.get("agent", "")) == _canon_key(s.get("name", "")))
                 else ""),
    } for g in _rows]
    # ממוצע הנכסים שהלקוח חתם עליהם (טפסי מתעניין) — לפי זיהוי הכתובת בנכסי המשרד/שת"פ.
    # מופרד מכירה/שכירות; מוצג באפור קטן על כרטיס החתימה (בקשת אייל 13/07).
    # ⚡ המפה נשמרת ב-cache פר-סקופ ל-120ש' — הבית ומסך החתימות קוראים לכאן בכל
    # ביקור, ובלי ה-cache החישוב רץ מחדש על כל בקשה (סעיף 2 בדוח הביצועים 14/07).
    try:
        _avgkey = "sigavg:%s:%s" % (eff["role"], _canon_key(eff.get("name", "")))
        by_client = _cache_get(_avgkey, 120)
        if by_client is None:
            idx = _office_prop_index()
            by_client = {}   # (לקוח, מכירה/שכירות) → [מחירים]
            for g in sigs[:500]:
                dt = str(g.get("deal_type", "")).upper()
                if not dt.startswith("CLIENT"):
                    continue
                ck = (_canon_key(g.get("client_name", "")), "R" if "RENT" in dt else "S")
                if not ck[0]:
                    continue
                for part in str(g.get("address", "") or "").split("|"):
                    info = _sign_prop_lookup(part.strip(), g.get("city", ""), idx=idx)
                    if info and info.get("price"):
                        by_client.setdefault(ck, []).append(info["price"])
            _cache_put(_avgkey, by_client)
        for d, g in zip(sig_out, sigs[:500]):
            dt = str(g.get("deal_type", "")).upper()
            if not dt.startswith("CLIENT"):
                continue
            ps = by_client.get((_canon_key(g.get("client_name", "")), "R" if "RENT" in dt else "S")) or []
            if ps:
                d["avg"] = "{:,}".format(sum(ps) // len(ps))
                d["avg_n"] = len(ps)
    except Exception as _ae:
        log.error(f"signatures avg error: {_ae}")
    return _etag_wrap({"ok": True, "role": eff["role"], "name": eff["name"], "signatures": sig_out})

# ── תהליכים ועסקאות (אחסון מקומי בדיסק — ללא Google) ───────────────────────────
import os as _os2, threading as _th, json as _j2  # כינויים (מוגדרים כאן כי בלוק זה רץ לפני בלוק המפה)
_DEALS_PATH = _os2.path.join(_os2.environ.get("MAP_CACHE_DIR", "") or _os2.path.dirname(__file__), "deals.json")
_deals_lock = _th.Lock()
def _deals_load():
    try:
        with open(_DEALS_PATH, encoding="utf-8") as f:
            d = _j2.load(f)
            return d if isinstance(d, list) else []
    except Exception:
        return []
def _deals_save_all(items):
    try:
        with open(_DEALS_PATH, "w", encoding="utf-8") as f:
            _j2.dump(items, f, ensure_ascii=False)
    except Exception as e:
        log.error(f"deals save error: {e}")
def _is_deals_group_manager(s):
    """מתאמת שהוגדרה כ'מנהל קבוצה' — רואה גם תהליכים/עסקאות של הסוכנים שלה.
    מוגדר בקונפיג v2_deals_group_managers (רשימת שמות ו/או טלפונים). בקשת אייל 09/07."""
    try:
        want = set()
        # env — עמיד לחלוטין לסנכרון הגיליון (מומלץ לפרודקשן)
        for x in (os.environ.get("DEALS_GROUP_MANAGERS", "") or "").split(","):
            x = x.strip()
            if x:
                want.add(_canon_key(x)); want.add(_last9(x))
        # קונפיג — ניתן לניהול; שורד סנכרון דרך גיבוי הגיליון ב-_save_config
        gm = _load_config().get("v2_deals_group_managers") or []
        if isinstance(gm, (list, tuple, set)):
            for x in gm:
                x = str(x or "").strip()
                if x:
                    want.add(_canon_key(x)); want.add(_last9(x))
        want.discard("")
        return (_canon_key(s.get("name", "")) in want) or (_last9(s.get("phone", "")) in want)
    except Exception:
        return False

def _deals_can_see(item, s):
    # מתאמת רגילה אינה רואה תהליכים/עסקאות של הסוכנים שלה (בקשת אייל 07/07) — רק את שלה, כמו סוכן.
    # חריג: "מנהל קבוצה" (v2_deals_group_managers) — רואה גם את של הסוכנים שלו (בקשת אייל 09/07).
    if s.get("role") == "admin":
        return True
    nm = _canon_key(s.get("name", ""))
    keys = {nm}
    t = _team_for(s.get("name", ""))   # צוות (קונפיג teams) — חברי צוות רואים גם תהליכים ועסקאות זה של זה
    if t:
        keys |= t[1]
    if s.get("role") == "coordinator" and _is_deals_group_manager(s):
        keys |= set(_canon_key(a) for a in (s.get("agent_names") or []))
    keys.discard("")
    ags = [_canon_key(a) for a in (item.get("agents") or [])]
    return any(a in keys for a in ags) or (_canon_key(item.get("by", "")) in keys)
def _deals_notify(rec, is_new=False, became_deal=False):
    """פוש: עסקה חדשה / תהליך חדש → למנהלים + לסוכן/ים שביצעו (לא לכל המשרד)."""
    try:
        addr = (rec.get("notes", "") or "נכס").strip()
        # קהל: מנהלים + הסוכנים המעורבים בעסקה/בתהליך
        targets = set(_manager_push_ids())
        for _a in (rec.get("agents") or []):
            for _ph in _phones_for_name(_a):
                _l = _last9(_ph)
                if _l: targets.add(_l)
        for _ph in _phones_for_name(rec.get("by", "") or ""):   # + מי שיצר את הרשומה
            _l = _last9(_ph)
            if _l: targets.add(_l)
        targets = list(targets)
        if rec.get("deal") and (is_new or became_deal):
            price = (rec.get("sale_price", "") or rec.get("price", "") or "").strip()
            body = addr + (" · ₪" + price if price else "")
            _th.Thread(target=lambda: send_push("עסקה חדשה 🎉", body, targets, "/v2/deals"), daemon=True).start()
        elif (not rec.get("deal")) and is_new:
            ag = " + ".join([a for a in (rec.get("agents") or []) if a])
            body = (ag + " · " if ag else "") + addr
            _th.Thread(target=lambda: send_push("תהליך חדש 📋", body, targets, "/v2/deals"), daemon=True).start()
    except Exception:
        pass

@app.route("/api/deals", methods=["GET"])
def api_deals():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    eff = s
    if s["role"] == "admin":
        as_name = request.args.get("as", "").strip()
        if as_name:
            eff = {"role": "agent", "name": as_name}   # "צפה כסוכן" — רואים רק את התהליכים של אותו סוכן
    all_items = _deals_load()
    items = [it for it in all_items if _deals_can_see(it, eff)]
    items.sort(key=lambda it: it.get("ts", 0), reverse=True)
    agents = sorted(set(n for n in web_phone_name_map().values() if n and n.strip()))
    if s["name"] and s["name"] not in agents:
        agents = [s["name"]] + agents
    imported = any(it.get("src") == "reminders" for it in all_items) and any(it.get("src") == "sales2026" for it in all_items)
    return _etag_wrap({"ok": True, "role": s["role"], "name": eff["name"], "items": items, "agents": agents, "imported": imported})

def _il_today():
    """[02/11] התאריך של היום בשעון ישראל (השרת ב-UTC — בין חצות ל-02:00 נרשם אתמול)."""
    from datetime import datetime as _d
    from zoneinfo import ZoneInfo
    return _d.now(ZoneInfo("Asia/Jerusalem")).strftime("%d/%m/%Y")

@app.route("/api/deals/save", methods=["POST"])
def api_deals_save():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    b = request.get_json(silent=True) or {}
    agents = [str(a).strip() for a in (b.get("agents") or []) if str(a).strip()][:2]
    if not agents and s["role"] not in ("admin", "coordinator"):
        agents = [s["name"]]
    if not agents or not str(b.get("notes", "") or "").strip():
        return jsonify({"ok": False, "reason": "חובה סוכן וכתובת"}), 400
    with _deals_lock:
        items = _deals_load()
        iid = str(b.get("id", "") or "").strip()
        existing = next((it for it in items if it.get("id") == iid), None) if iid else None
        if existing and not _deals_can_see(existing, s):
            return jsonify({"ok": False, "reason": "forbidden"}), 403
        _was_deal = bool(existing.get("deal")) if existing else False
        rec = {
            "id": iid or (str(int(time.time() * 1000)) + str(_secrets.randbelow(1000))),
            "agents": agents,
            "notes": str(b.get("notes", "") or "").strip(),
            "side1": str(b.get("side1", "") or "").strip(),
            "side2": str(b.get("side2", "") or "").strip(),
            "lawyers": str(b.get("lawyers", "") or "").strip(),
            "lawyers2": str(b.get("lawyers2", "") or "").strip(),   # עו"ד מצד המוכר
            "offer": bool(b.get("offer")),                          # תהליך במצב "הצעה"
            "offer_seller": str(b.get("offer_seller", "") or "").strip(),
            "offer_buyer": str(b.get("offer_buyer", "") or "").strip(),
            "price": str(b.get("price", "") or "").strip(),
            "deal": bool(b.get("deal")),
            "sale_price": str(b.get("sale_price", "") or "").strip(),
            # תאריך סגירה לא חובה — אם ריק בעסקה, ברירת מחדל = היום (רגע השמירה)
            "close_date": (str(b.get("close_date", "") or "").strip()
                           or (_il_today() if b.get("deal") else "")),
            # שדות אפי (טופס 24a/27a): שלב בתהליך + עמלה (אוטומטית 2%+מע"מ או ידנית)
            "stage": str(b.get("stage", "") or "").strip(),
            "commission": str(b.get("commission", "") or "").strip(),
            "commission_manual": bool(b.get("commission_manual")),
            "commission2": str(b.get("commission2", "") or "").strip(),
            "commission2_manual": bool(b.get("commission2_manual")),
        }
        if existing:
            rec["created"] = existing.get("created", "")
            rec["ts"] = existing.get("ts", time.time())
            rec["by"] = existing.get("by", s["name"])
            if existing.get("by_phone"):
                rec["by_phone"] = existing.get("by_phone")
            items = [rec if it.get("id") == rec["id"] else it for it in items]
        else:
            rec["created"] = _il_today()
            rec["ts"] = time.time()
            # [13/11 אייל] מנהל נכנס בשם הגנרי 'מנהל' — שומרים את השם האמיתי לפי הטלפון
            try:
                rec["by"] = _display_name_for(s["name"], s.get("phone", "")) or s["name"]
            except Exception:
                rec["by"] = s["name"]
            rec["by_phone"] = _last9(s.get("phone", "") or "")
            items.append(rec)
        _deals_save_all(items)
    _deals_notify(rec, is_new=(not existing), became_deal=(bool(existing) and (not _was_deal) and bool(rec.get("deal"))))
    return jsonify({"ok": True, "id": rec["id"]})

_DEALS_SEED = [
    {"agents": ["ליקה", "חי"], "side1": "מוכר", "side2": "קונה", "price": "2215000", "notes": "נעמי שמר 10"},
    {"agents": ["אלי", "יהודית"], "side1": "מוכר", "side2": "קונה", "price": "1240000", "notes": "לויק"},
    {"agents": ["רויטל"], "side1": "קונה", "side2": "", "price": "", "notes": "דליה 9"},
    {"agents": ["רויטל"], "side1": "מוכר", "side2": "", "price": "960000", "notes": "דב פרומר"},
    {"agents": ["חי", "קובי"], "side1": "מוכר", "side2": "קונה", "price": "2550000", "notes": "אהובה עוזרי"},
    {"agents": ["ליקה", "רפי"], "side1": "מוכר", "side2": "קונה", "price": "1600000", "notes": "ההגנה 50"},
    {"agents": ["סיון"], "side1": "מוכר", "side2": "", "price": "", "notes": "ששת הימים"},
    {"agents": ["ליקה", "אלעד"], "side1": "מוכר", "side2": "קונה", "price": "", "notes": "השקדים 10"},
    {"agents": ["יאיר"], "side1": "מוכר", "side2": "", "price": "1890000", "notes": "אילנות"},
    {"agents": ["יאיר"], "side1": "מוכר וקונה", "side2": "", "price": "1000000", "notes": "מרדכי נמיר"},
    {"agents": ["קובי"], "side1": "קונה", "side2": "", "price": "4200000", "notes": "פנטהאוז קדם"},
    {"agents": ["ליקה"], "side1": "", "side2": "", "price": "1950000", "notes": "עפרה חזה 11"},
    {"agents": ["ליקה", "אלעד"], "side1": "מוכר", "side2": "קונה", "price": "", "notes": "נעמי שמר 38"},
    {"agents": ["חי"], "side1": "מוכר", "side2": "", "price": "1450000", "notes": "ורד 29"},
    {"agents": ["חי"], "side1": "קונה", "side2": "", "price": "1688000", "notes": "אהוד מנור 15"},
    {"agents": ["רויטל", "צדוק"], "side1": "קונה", "side2": "מוכר", "price": "1250000", "notes": "ציזלינג 36"},
]
try:
    _SALES_SEED = _j2.load(open(_os2.path.join(_os2.path.dirname(__file__), "sales_seed_2026.json"), encoding="utf-8"))  # עסקאות 2026 מקובץ המעקב (fallback לסנכרון החי)
except Exception:
    _SALES_SEED = []

# ── סנכרון חי של עסקאות מקובץ המעקב ב-Dropbox (בקשת אייל 09/07) ─────────────────
# שם-קצר בקובץ → שם/שמות מלאים של הסוכן במערכת (צוות = כמה שמות). מיפוי מפורש = בלי ניחוש.
_DROPBOX_AGENT_MAP = {
    "נדב": ["נדב רייזר"], "אלעד": ["אלעד לוי"], "רויטל": ["רויטל גל"],
    "ליאור": ["ליאור גרונפינקל"], "ליאור וקבלי": ["ליאור גרונפינקל", "מאור קבלי"],
    "ענבר": ["ענבר אלון"], "ליקה": ["ליקה אוברוב"], "חי": ["חי אלבס"],
    "אירנה": ["אירנה אוברוב"], "מתן": ["מתן הרשקו"], "עוז": ["עוז דנילוב"],
    "עידן": ["עידן חליווה"], "רפי": ["רפי דה פיצוטו"], "יאיר": ["יאיר חנוכייב"],
    "אלמוג": ["אלמוג וויל"], "לירון": ["לירון דהן"], "אבירן": ["אבירן"],
    "רוי": ["רוי אזולאי"], "ירין": ["ירין לוי"],
    "אלי ויהודית": ["אלי שמול", "יהודית שמול"], "אור צוקרמן": ["אור צוקרמן"],
    "הרשקו וקובי": ["מתן הרשקו"],
    # קובץ 2:
    "יהונתן": ["יהונתן"],                       # סוכן לשעבר — עסקאות היסטוריות נשמרות
    "שי ושרלי": ["שי", "שירלי גוטמן"],           # צוות
}
_DEALS_XLSX_SHEET = os.environ.get("DEALS_XLSX_SHEET", "עסקאות 26")

def _dropbox_direct(url):
    """קישור שיתוף של Dropbox → הורדה ישירה (dl=1)."""
    u = (url or "").strip()
    if "dropbox.com" not in u:
        return u
    if "dl=0" in u:
        return u.replace("dl=0", "dl=1")
    if "dl=1" in u:
        return u
    return u + ("&dl=1" if "?" in u else "?dl=1")

def _parse_deals_xlsx(raw_bytes, pwd):
    """מפענח (אם מוצפן) וקורא את גיליון העסקאות. זיהוי עמודות לפי שם כותרת — עמיד לשינוי סדר.
    מחזיר רשומות בפורמט seed (agents/side1/sale_price/close_date/notes), 2026 בלבד."""
    import io as _io3
    import msoffcrypto, openpyxl
    buf = _io3.BytesIO(raw_bytes)
    try:
        of = msoffcrypto.OfficeFile(buf)
        if of.is_encrypted():
            of.load_key(password=pwd or "")
            dec = _io3.BytesIO(); of.decrypt(dec); dec.seek(0); buf = dec
        else:
            buf.seek(0)
    except Exception:
        buf.seek(0)
    wb = openpyxl.load_workbook(buf, read_only=True, data_only=True)
    def _nz0(v): return re.sub(r"\s+", " ", str(v or "").strip())
    # זיהוי גיליון העסקאות לפי כותרות (עמיד לשם שונה: "עסקאות 26" מול "עסקאות26")
    ws = None
    for _sn in wb.sheetnames:
        _cand = wb[_sn]
        _hset = set(_nz0(h) for h in (next(_cand.iter_rows(min_row=1, max_row=1, values_only=True), ()) or ()))
        if "סוכן" in _hset and "סכום העסקה" in _hset:
            ws = _cand; break
    if ws is None:
        ws = wb[_DEALS_XLSX_SHEET] if _DEALS_XLSX_SHEET in wb.sheetnames else wb[wb.sheetnames[0]]
    rit = ws.iter_rows(values_only=True)
    header = next(rit, None) or []
    def _nz(v): return re.sub(r"\s+", " ", str(v or "").strip())
    def _col(*names):
        for i, h in enumerate(header):
            if _nz(h) in names:
                return i
        return None
    ci_ag = _col("סוכן"); ci_sd = _col("קונה / מוכר", "קונה/מוכר")
    ci_pr = _col("סכום העסקה"); ci_dt = _col("תאריך עסקה")
    ci_ct = _col("עיר"); ci_st = _col("רחוב")
    if ci_ag is None or ci_pr is None:
        return []
    def _g(r, i): return r[i] if (i is not None and i < len(r)) else None
    out = []
    for r in rit:
        ag = _nz(_g(r, ci_ag)); amt = str(_g(r, ci_pr) or "").strip()
        if not ag or not amt:
            continue
        dv = _g(r, ci_dt)
        d = dv.strftime("%d/%m/%Y") if hasattr(dv, "strftime") else _nz(dv)
        if not d.endswith("2026"):   # רק 2026 (בקשת אייל)
            continue
        agents = list(_DROPBOX_AGENT_MAP.get(ag, [ag]))
        price = str(int(float(amt))) if amt.replace(".", "", 1).isdigit() else amt
        notes = ", ".join([x for x in [_nz(_g(r, ci_st)), _nz(_g(r, ci_ct))] if x])
        out.append({"agents": agents, "side1": _nz(_g(r, ci_sd)), "side2": "",
                    "sale_price": price, "close_date": d, "notes": notes})
    return out

def _fetch_dropbox_deals():
    """מושך את קובץ/קבצי העסקאות מ-Dropbox ומחזיר רשומות. כישלון (רשת/פענוח/מבנה) → None (נופלים
    ל-seed הסטטי, שהוא תצלום אחרון של הקובץ). מוגדר ע"י env: DEALS_XLSX_URLS (מופרד בפסיקים), DEALS_XLSX_PWD."""
    urls = [u.strip() for u in (os.environ.get("DEALS_XLSX_URLS", "") or "").split(",") if u.strip()]
    if not urls:
        return None
    # סיסמה לכל קובץ (מקבילי, מופרד בפסיקים). גיבוי לשם הישן היחיד DEALS_XLSX_PWD.
    pwds = [p.strip() for p in (os.environ.get("DEALS_XLSX_PWDS", os.environ.get("DEALS_XLSX_PWD", "")) or "").split(",")]
    allrecs = []
    for i, u in enumerate(urls):
        pwd = pwds[i] if i < len(pwds) else (pwds[-1] if pwds else "")
        try:
            resp = requests.get(_dropbox_direct(u), timeout=30)
            if resp.status_code >= 300 or not resp.content:
                log.error(f"dropbox deals fetch failed HTTP {resp.status_code}")
                return None
            allrecs.extend(_parse_deals_xlsx(resp.content, pwd))
        except Exception as e:
            log.error(f"dropbox deals error: {e}")
            return None   # כישלון בקובץ כלשהו → fallback מלא (לא לאבד עסקאות של סוכן)
    return allrecs

@app.route("/api/deals/import", methods=["POST"])
def api_deals_import():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    if s["role"] not in ("admin", "coordinator"):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    # מיפוי שם מקוצר (מהתזכורות) → שם מלא של סוכן במערכת, כדי שכל סוכן יראה את שלו
    _names = [n for n in web_phone_name_map().values() if n and n.strip()]
    def _map_agent(short):
        short = (short or "").strip()
        if not short:
            return short
        for full in _names:
            f = full.strip()
            parts = f.split()
            if f == short or (parts and (parts[0] == short or short in parts)):
                return full
        return short
    added = 0
    with _deals_lock:
        items = _deals_load()
        now = time.time()
        if not any(it.get("src") == "reminders" for it in items):   # תהליכים מהתזכורות
            for i, r in enumerate(_DEALS_SEED):
                items.append({
                    "id": str(int(now * 1000)) + str(1000 + i),
                    "agents": [_map_agent(a) for a in r["agents"]], "side1": r.get("side1", ""), "side2": r.get("side2", ""),
                    "notes": r.get("notes", ""), "price": r.get("price", ""), "lawyers": "",
                    "deal": False, "sale_price": "", "close_date": "",
                    "src": "reminders", "by": s["name"], "created": time.strftime("%d/%m/%Y"), "ts": now - i,
                })
                added += 1
        # עסקאות 2026 — מקור אמת: הקובץ החי מ-Dropbox (אם מוגדר/זמין), אחרת ה-seed הסטטי (תצלום אחרון).
        # רענון מלא: מסירים ייבוא קודם של sales2026 ומכניסים מחדש את המצב הנוכחי של הקובץ.
        items = [it for it in items if it.get("src") != "sales2026"]
        _today = time.strftime("%d/%m/%Y")
        _live = _fetch_dropbox_deals()
        _sales = _live if _live is not None else _SALES_SEED
        for i, r in enumerate(_sales):
            items.append({
                "id": str(int(now * 1000)) + str(5000 + i),
                "agents": [_map_agent(a) for a in (r.get("agents") or [])], "side1": r.get("side1", ""), "side2": r.get("side2", ""),
                "notes": r.get("notes", ""), "price": "", "lawyers": "",
                "deal": True, "sale_price": r.get("sale_price", ""), "close_date": r.get("close_date", ""),
                "src": "sales2026", "by": s["name"], "created": _today, "ts": now - 1000 - i,
            })
            added += 1
        if added:
            _deals_save_all(items)
    return jsonify({"ok": True, "count": added, "already": (added == 0)})

@app.route("/api/deals/delete", methods=["POST"])
def api_deals_delete():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    iid = str((request.get_json(silent=True) or {}).get("id", "") or "").strip()
    with _deals_lock:
        items = _deals_load()
        it = next((x for x in items if x.get("id") == iid), None)
        if it and not _deals_can_see(it, s):
            return jsonify({"ok": False, "reason": "forbidden"}), 403
        _deals_save_all([x for x in items if x.get("id") != iid])
    if it:
        _deals_notify_deleted(it, s)
    return jsonify({"ok": True})

def _deals_notify_deleted(rec, s):
    """פוש על מחיקת תהליך/עסקה → למנהלים (כולל אייל). בקשת אייל 12/11."""
    try:
        title = ("עסקה נמחקה" if rec.get("deal") else "תהליך נמחק") + " 🗑"
        ag = " + ".join(dict.fromkeys(a for a in (rec.get("agents") or []) if a))
        addr = (rec.get("notes", "") or "נכס").strip()
        who = _display_name_for(s.get("name", "") or "", s.get("phone", "") or "")   # 'מנהל' → השם האמיתי
        body = " · ".join(x for x in (addr, ag, "נמחק ע\"י " + (who or "")) if x)
        # [06/12] נרשם ביומן תמיד (דוח הערב קורא משם) — גם כשאין למי לשלוח פוש
        _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "מחיקת " + ("עסקה" if rec.get("deal") else "תהליך"), body[:120])
        ids = list(_manager_push_ids())
        if ids:
            threading.Thread(target=send_push, args=(title, body[:180], ids, "/v2/deals"), daemon=True).start()
    except Exception:
        pass

# ── Activity log (admin only) ──────────────────────────────────────────────────
@app.route("/api/recent", methods=["GET", "POST"])
def api_recent():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        q = (body.get("q", "") or "").strip()
        kind = (body.get("kind", "") or "props").strip()
        if q: _push_recent(s["phone"], kind if kind in ("props", "excl") else "props", q)
        return jsonify({"ok": True})
    kind = request.args.get("kind", "")
    return jsonify({"ok": True, "items": _recent.get(s["phone"], {}).get(kind, [])})

@app.route("/api/agents", methods=["GET"])
def api_agents():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    if s["role"] not in ("admin", "coordinator"):   # מתאמת — בשביל "אחר במשרד…" בתיאום פגישה
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    # מיזוג: אנשי קשר (קנוני) + סוכני קונפיג + לשונית שיחות — דדופ לפי מפתח גמיש
    by_canon = {}
    for n in (list(web_contacts_phone_name().values())
              + [ag.get("name", "") for ag in (_load_config().get("agents") or [])]
              + list(web_phone_name_map().values())):
        nn = _norm_name(n)
        if not nn: continue
        ck = _canon_key(nn)
        if ck not in by_canon: by_canon[ck] = nn
    names = sorted(by_canon.values())
    return jsonify({"ok": True, "agents": [{"name": n} for n in names]})

@app.route("/api/my/agents", methods=["GET"])
def api_my_agents():
    """רשימת סוכנים לשיוך קונה: מנהל=כולם, מתאמת=הסוכנים שלה, סוכן=ריק."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    role = s.get("role")
    if role == "admin":
        by_canon = {}
        for n in (list(web_contacts_phone_name().values())
                  + [ag.get("name", "") for ag in (_load_config().get("agents") or [])]
                  + list(web_phone_name_map().values())):
            nn = _norm_name(n)
            if not nn: continue
            ck = _canon_key(nn)
            if ck not in by_canon: by_canon[ck] = nn
        return jsonify({"ok": True, "agents": [{"name": n} for n in sorted(by_canon.values())]})
    if role == "coordinator":
        # דדופ קנוני — אותו שם בשני איותים (קונפיג מול גיליון) לא יופיע פעמיים;
        # עדיפות לאיות מאנשי הקשר (הקנוני), כמו ברשימת המנהל
        _contacts = {_canon_key(n): n for n in web_contacts_phone_name().values() if n}
        by_canon = {}
        for nm in (s.get("agent_names") or []):
            nn = _norm_name(nm)
            if not nn: continue
            ck = _canon_key(nn)
            if ck not in by_canon: by_canon[ck] = _contacts.get(ck, nn)
        for ph in (s.get("agents") or []):
            nm = web_contacts_phone_name().get(_last9(ph)) or web_phone_name_map().get(_last9(ph))
            nn = _norm_name(nm or "")
            if not nn: continue
            ck = _canon_key(nn)
            if ck not in by_canon: by_canon[ck] = _contacts.get(ck, nn)
        return jsonify({"ok": True, "agents": [{"name": n} for n in sorted(by_canon.values())]})
    return jsonify({"ok": True, "agents": []})

def _activity_fetch(t0, today=True):
    """[USAGE-REPORT 05/10] רשומות יומן הפעולות מ-t0 (epoch) — Supabase; נפילה ל-Apps Script רק ל"היום"
    (הוא מחזיר את היום בלבד). משותף למסך יומן השימוש ולדוח היומי."""
    c = None
    if ACTIVITY_WRITE == "supabase" and _sbdb is not None and _sbdb.enabled():
        try:
            c = _sbdb.fetch_activity_today(t0)
        except Exception as _ae:
            log.warning(f"activity supabase read failed — falling back to sheets: {_ae}")
            c = None
    if c is None and today:
        jj = _buyers_apps_post("listactivity", {})
        c = jj.get("items", []) if (jj and jj.get("ok")) else []
    return c or []

def _activity_merge(c):
    """רשומות + הזיכרון המקומי (פעולות שטרם נכתבו) → בלי כפילויות, שמות אמיתיים במקום 'מנהל', מהחדש לישן."""
    seen = set(); merged = []
    for it in (list(c) + list(_activity[-400:])):
        _gn = str(it.get("name", "") or "").strip()
        # [USAGE 30/09] 'מנהל' גנרי → השם האמיתי לפי הטלפון; 05/10: גם שם בלי עברית ("eyal-shmul")
        _dn = _display_name_for(_gn, it.get("phone", "")) if (_gn in _GENERIC_NAMES or not re.search(r"[\u0590-\u05FF]", _gn)) else _gn
        if _dn != _gn:
            it = dict(it); it["name"] = _dn
        try: tsr = round(float(it.get("ts", 0)))
        except Exception: tsr = 0
        k = (tsr, str(it.get("name", "")), str(it.get("action", "")), str(it.get("detail", "")))
        if k in seen: continue
        seen.add(k); merged.append(it)
    merged.sort(key=lambda x: float(x.get("ts", 0) or 0), reverse=True)
    return merged

import office_presence as _office_presence_mod
import goals as _goals
import social_publish as _social   # [SOCIAL 31/10] פרסום נכסים בעמוד ובאינסטגרם
import social_video as _social_video   # [SOCIAL-VIDEO 02/11] סרטוני סטורי + ריל

USAGE_RETENTION_DAYS = 60   # הפעימות נגזמות אחרי 60 יום (prune_pings)


def _usage_periods(now):
    """[CRM 20/10 אייל: 'למה זה לא משנה "הכי פעילים" בחודש?'] זמן פעיל לכל תקופה של לוח הבקרה —
    היום / השבוע (מיום ראשון) / החודש / השנה — משליפה אחת של הפעימות. 'השנה' מוגבלת ל-60 יום (שמירת הנתונים)."""
    import datetime as _dtp
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - _dtp.timedelta(days=(day.weekday() + 1) % 7)
    month = day.replace(day=1)
    keep = day - _dtp.timedelta(days=USAGE_RETENTION_DAYS)
    year = max(day.replace(month=1, day=1), keep)
    pings = _sbdb.fetch_pings_today(keep.isoformat()) if (_sbdb is not None and _sbdb.enabled()) else []
    out, tot = {}, {}
    for k, t in (("day", day), ("week", week), ("month", month), ("year", year)):
        rows = _usage_rows(t, pings=pings)
        # [04/11 אייל: 'שגם אם מישהו נכנס לדקה יופיע'] — כל המשתמשים, לא רק 10 המובילים
        out[k] = rows
        # [22/10 אייל: 'סה"כ של כל המשתמשים'] — כל מי שהשתמש בתקופה
        tot[k] = {"users": len(rows), "min": sum(int(r.get("min") or 0) for r in rows)}
    # [01/12 אייל: 'חודש שעבר'] החודש הקודם כולו (בתוך 60 ימי השמירה)
    pm = max((month - _dtp.timedelta(days=1)).replace(day=1), keep)
    rows = _usage_rows(pm, month, pings=pings) if pm < month else []
    out["prev_month"] = rows
    tot["prev_month"] = {"users": len(rows), "min": sum(int(r.get("min") or 0) for r in rows)}
    out["totals"] = tot
    out["year_from"] = year.date().isoformat()
    # [04/11 אייל: 'גרף לפי שימוש כללי במערכת לפי שבועות והיסטוריה של חודשיים אחורה'] — שבועות מיום ראשון,
    # מהראשון שנכנס כולו לתקופת השמירה (60 יום) ועד השבוע הנוכחי (חלקי)
    ws = keep + _dtp.timedelta(days=(6 - keep.weekday()) % 7)
    weeks = []
    while ws <= day:
        we = ws + _dtp.timedelta(days=7)
        rows = _usage_rows(ws, we, pings=pings, places=False)
        weeks.append({"from": ws.date().isoformat(), "users": len(rows),
                      "min": sum(int(r.get("min") or 0) for r in rows), "partial": we > now})
        ws = we
    out["weeks"] = weeks
    return out


def _usage_rows(t_from, t_to=None, no_weekend=False, pings=None, places=True):
    """[USAGE-REPORT 05/10] זמן-פעיל אמיתי לכל סוכן מפעימות usage_pings, בטווח [t_from, t_to) (datetime עם
    אזור זמן). פער > 90ש' = סשן חדש; פעימה בודדת ≈ 45ש'. משותף ל-/v2/api/usage_today ולדוח היומי."""
    if not (_sbdb is not None and _sbdb.enabled()):
        return []
    tz = t_from.tzinfo
    if pings is None:
        pings = _sbdb.fetch_pings_today(t_from.isoformat())
    _places = _usage_places(t_from) if places else None
    import datetime as _dt2
    by = {}
    for p in pings:
        ph = str(p.get("phone", "") or "")
        # [USAGE 30/09] 'מנהל' גנרי (כל מי שמוגדר מנהל) → השם האמיתי לפי הטלפון — אחרת כולם שורה אחת
        nm = _display_name_for(str(p.get("name", "") or "").strip(), ph)
        # איחוד לפי שם הסוכן (canon) — סוכן עם כמה טלפונים (רגיל+וירטואלי) נספר
        # פעם אחת, לא שורה לכל מספר (תיקון "יאיר/מנהל פעמיים", 19/07). בלי שם — לפי טלפון.
        gk = ("n:" + _canon_key(nm)) if nm else ("p:" + ph)
        if not gk or gk in ("n:", "p:"):
            continue
        try:
            dt = _dt2.datetime.fromisoformat(str(p.get("ts", "")).replace("Z", "+00:00")).astimezone(tz)
        except Exception:
            continue
        if t_to is not None and dt >= t_to:
            continue
        if dt < t_from:   # [CRM 20/10] פעימות שנשלפו פעם אחת לכמה תקופות
            continue
        if no_weekend and dt.weekday() in (4, 5):   # שישי=4, שבת=5
            continue
        d = by.setdefault(gk, {"name": "", "ts": [], "days": set(), "pts": []})
        if nm:
            d["name"] = nm
        d["ts"].append(dt.timestamp())
        d["pts"].append((dt.timestamp(), _last9(ph)))
        d["days"].add(dt.date().isoformat())
    rows = []
    for ph, d in by.items():
        ts = sorted(d["ts"])
        if not ts:
            continue
        mins = 0.0
        start = prev = ts[0]
        for i in range(1, len(ts) + 1):
            if i == len(ts) or ts[i] - prev > 90:   # פער > 90 שנ' = סשן חדש
                mins += max((prev - start) / 60.0, 0.75)   # פעימה בודדת ≈ 45 שנ'
                if i < len(ts):
                    start = ts[i]
            if i < len(ts):
                prev = ts[i]
        row = {"name": d["name"] or ph, "min": int(round(mins)), "pings": len(ts), "days": len(d["days"])}
        if _places is not None:   # [PRESENCE 19/10] כמה מהזמן ב-WiFi של המשרד
            row["office"] = min(row["min"], int(round(_office_presence_mod.office_minutes(d["pts"], _places))))
        rows.append(row)
    rows.sort(key=lambda x: -x["min"])
    return rows

def _usage_places(t_from):
    """[PRESENCE 19/10] ציר 'במשרד/מחוץ' מיומן הפעילות (מיום לפני הטווח — כדי לדעת איפה כל אחד התחיל).
    None = לא הוגדרו כתובות משרד (אין עמודת 'במשרד')."""
    try:
        if not ((_load_config() or {}).get("v2_office_ips")):
            return None
        items = _sbdb.fetch_activity_actions(t_from.timestamp() - 86400, ["מיקום:"])
        return _office_presence_mod.timeline_from_activity(list(items) + list(_activity[-400:]))
    except Exception as e:
        log.warning(f"usage places: {e}")
        return None

@app.route("/api/activity", methods=["GET"])
def api_activity():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    if s["role"] != "admin": return jsonify({"ok": False, "reason": "forbidden"}), 403
    c = _cache_get("activity_today", 45)
    if c is None:
        import datetime as _dta
        from zoneinfo import ZoneInfo as _ZIa
        _mid0 = _dta.datetime.now(_ZIa("Asia/Jerusalem")).replace(hour=0, minute=0, second=0, microsecond=0)
        c = _activity_fetch(_mid0.timestamp(), today=True)
        _cache_put("activity_today", c)
    merged = _activity_merge(c)
    # יומן שימוש אמין: כל פעולות היום (00:00 שעון ישראל → עכשיו), בלי תקרת 300 שחתכה את הבוקר
    import datetime as _dt
    try:
        from zoneinfo import ZoneInfo
        _mid = _dt.datetime.now(ZoneInfo("Asia/Jerusalem")).replace(hour=0, minute=0, second=0, microsecond=0)
    except Exception:
        _mid = _dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    _t0 = _mid.timestamp()
    today = [it for it in merged if float(it.get("ts", 0) or 0) >= _t0]
    return jsonify({"ok": True, "items": merged[:300], "today": today})

def _web_org_summary(frm, to, agent_name=None, agent_phones=None, agent_keys=None):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=3) as _ex:
        _fc = _ex.submit(web_fetch_raw, "שיחות", frm, to)
        _fs = _ex.submit(get_signings, frm, to)
        _fp = _ex.submit(web_fetch_raw, "נכסים", frm, to)
        calls, sigs, props = _fc.result(), _fs.result(), _fp.result()
    # דירוג משרדי (לפני הסינון): איפה הסוכן עומד מול כל המשרד בגיוסים ובהחתמות
    _rank = None
    if agent_name or agent_keys:
        _rk_keys = set(agent_keys) if agent_keys else ({_canon_key(agent_name)} if (agent_name and _canon_key(agent_name)) else set())
        _cnt_b, _cnt_k = {}, {}
        for _g in sigs:
            _dtu = str(_g.get("deal_type", "") or "")
            _agk = _canon_key(_g.get("agent", ""))
            if not _agk:
                continue
            if "OWNER_EXCLUSIVE" in _dtu: _cnt_b[_agk] = _cnt_b.get(_agk, 0) + 1
            if "CLIENT_SALE" in _dtu:     _cnt_k[_agk] = _cnt_k.get(_agk, 0) + 1
        def _pos(cnt):
            if not cnt:
                return None
            mine = max([cnt.get(k, 0) for k in _rk_keys] or [0])
            return {"pos": len([v for v in cnt.values() if v > mine]) + 1,
                    "of": len(cnt), "n": mine}
        _rank = {"gius": _pos(_cnt_b), "konim": _pos(_cnt_k)}
    if agent_name or agent_phones or agent_keys:
        _nks = set(agent_keys) if agent_keys else ({_canon_key(agent_name)} if (agent_name and _canon_key(agent_name)) else set())
        _phs = set(agent_phones or [])
        def _is_mine(row, use_phone=False):
            if _nks and _canon_key(row.get("agent", "")) in _nks: return True
            if use_phone and _phs and _last9(row.get("agent_phone", "")) in _phs: return True
            return False
        calls = [c for c in calls if _is_mine(c, True)]
        sigs  = [g for g in sigs if _is_mine(g)]
        props = [p for p in props if _is_mine(p)]
    answered = cc = busy = 0; by_agent = {}
    for c in calls:
        st = str(c.get("status", "")).upper().strip()
        if _is_answered_status(st): answered += 1
        elif st == "CALLER_CANCEL": cc += 1
        elif st == "BUSY": busy += 1
        ag = (c.get("agent", "") or "").strip()
        if ag:
            d = by_agent.setdefault(ag, {"total": 0, "answered": 0}); d["total"] += 1
            if _is_answered_status(st): d["answered"] += 1
    total = len(calls); noanswer = total - answered - cc - busy
    rate = round(answered / total * 100) if total else 0
    agents = sorted(({"name": k, "total": v["total"], "answered": v["answered"],
                      "rate": round(v["answered"] / v["total"] * 100) if v["total"] else 0}
                     for k, v in by_agent.items()), key=lambda x: -x["total"])
    konim = bladiut = skhirut = 0; exc = []; sigs_list = []; sig_agents = {}
    for g in sigs:
        dt = str(g.get("deal_type", "")).upper()
        _ag = (g.get("agent", "") or "").strip()
        if "CLIENT_SALE" in dt: konim += 1
        elif "OWNER_EXCLUSIVE" in dt: bladiut += 1
        elif "OWNER_RENT" in dt or "CLIENT_RENT" in dt: skhirut += 1
        if _ag:
            _d = sig_agents.setdefault(_ag, {"konim": 0, "bladiut": 0})
            if "CLIENT_SALE" in dt: _d["konim"] += 1
            elif "OWNER_EXCLUSIVE" in dt: _d["bladiut"] += 1
        if "OWNER_EXCLUSIVE" in dt:
            exc.append({"date": g.get("_date_key", ""),
                        "address": ", ".join([x for x in [g.get("address", ""), g.get("city", "")] if x]),
                        "agent": (g.get("agent", "") or "").strip()})
        sigs_list.append({"date": g.get("_date_key", ""),
                          "type": _deal_label(g.get("deal_type", "")),
                          "client": (g.get("client_name", "") or "").strip(),
                          "address": ", ".join([x for x in [g.get("address", ""), g.get("city", "")] if x]),
                          "agent": (g.get("agent", "") or "").strip()})
    st_total = len(sigs)
    pct = lambda n: round(n / st_total * 100) if st_total else 0
    by_city = {}
    for p in props:
        city = (p.get("city", "") or "").strip()
        if city: by_city[city] = by_city.get(city, 0) + 1
    top_cities = sorted(({"city": k, "n": v} for k, v in by_city.items()), key=lambda x: -x["n"])[:5]
    return {
        "period": {"from": frm, "to": to},
        "calls": {"total": total, "answered": answered, "notAnswered": cc + busy + noanswer,
                  "cc": cc, "busy": busy, "noanswer": noanswer, "rate": rate},
        "agents": agents,
        "sigs": {"total": st_total, "konim": konim, "bladiut": bladiut, "skhirut": skhirut,
                 "pctK": pct(konim), "pctB": pct(bladiut), "pctS": pct(skhirut)},
        "exclusives": exc,
        "sigsList": sigs_list,
        "topGius": sorted(({"name": k, "n": v["bladiut"]} for k, v in sig_agents.items() if v["bladiut"]),
                          key=lambda x: -x["n"])[:10],
        "topKonim": sorted(({"name": k, "n": v["konim"]} for k, v in sig_agents.items() if v["konim"]),
                           key=lambda x: -x["n"])[:10],
        "props": {"total": len(props), "topCities": top_cities},
        "myRank": _rank,
    }

def _agent_insights(frm, to, prev_frm, prev_to, eff_name, eff_phones, cur_sm, eff_keys=None):
    """מלל חופשי על ביצועי הסוכן: מגמות מול התקופה הקודמת + דירוג בלעדיות."""
    out = []
    try:
        prev = _web_org_summary(prev_frm, prev_to, eff_name, eff_phones, eff_keys)
    except Exception:
        prev = None
    def _trend(label, cur, prevn, suf=""):
        if cur > prevn: return f"📈 {label}: עלייה מ-{prevn}{suf} ל-{cur}{suf}"
        if cur < prevn: return f"📉 {label}: ירידה מ-{prevn}{suf} ל-{cur}{suf}"
        return f"➡️ {label}: ללא שינוי ({cur}{suf})"
    def _add(label, cur, prevn, suf=""):
        if cur == 0 and prevn == 0: return
        out.append(_trend(label, cur, prevn, suf))
    if prev is not None:
        _add("שיחות נכנסות", cur_sm["calls"]["total"], prev["calls"]["total"])
        _add("אחוז מענה", cur_sm["calls"]["rate"], prev["calls"]["rate"], "%")
        _add("החתמות קונים", cur_sm["sigs"]["konim"], prev["sigs"]["konim"])
        _add("בלעדיות חדשות", cur_sm["sigs"]["bladiut"], prev["sigs"]["bladiut"])
        _add("נכסים חדשים", cur_sm["props"]["total"], prev["props"]["total"])
    # דירוג בגיוס בלעדיות מול כל המשרד (מוצג רק אם בעשירייה הראשונה)
    try:
        org_sigs = get_signings(frm, to)
        cnt = {}
        for g in org_sigs:
            if "OWNER_EXCLUSIVE" in str(g.get("deal_type", "")).upper():
                ag = _norm_name(g.get("agent", ""))
                if ag: cnt[ag] = cnt.get(ag, 0) + 1
        mine = cnt.get(_norm_name(eff_name or ""), 0)
        if mine > 0:
            rank = 1 + sum(1 for v in cnt.values() if v > mine)
            if rank <= 10:
                out.append(f"🏆 מקום {rank} בגיוס בלעדיות במשרד ({mine} בלעדיות)")
    except Exception:
        pass
    return out

def _report_wa_text(sm, label, frm, to):
    c = sm["calls"]; sg = sm["sigs"]; pr = sm.get("props", {}) or {}
    L = [f"📊 *סיכום {label}* ({frm}–{to})", ""]
    # שיחות
    L.append(f"📞 *שיחות:* {c['total']} · נענו {c['answered']} ({c['rate']}%)")
    L.append(f"   לא נענו {c['notAnswered']}: ניתק {c['cc']} · תפוס {c['busy']} · ללא מענה {c['noanswer']}")
    L.append("")
    # מתווכים מובילים (שיחות)
    L.append("👥 *מתווכים מובילים (שיחות):*")
    for i, a in enumerate(sm["agents"][:10], 1):
        L.append(f"{i}. {a['name']}: {a['total']} שיחות ({a['answered']} נענו · {a['rate']}%)")
    L.append("")
    # חתימות
    L.append(f"✍️ *חתימות:* {sg['total']} — קונים {sg['konim']} ({sg.get('pctK', 0)}%) · בלעדיות {sg['bladiut']} ({sg.get('pctB', 0)}%) · שכירויות {sg['skhirut']} ({sg.get('pctS', 0)}%)")
    # מובילים בגיוס נכסים
    _tg = sm.get("topGius") or []
    if _tg:
        L.append("")
        L.append("🏆 *מובילים בגיוס נכסים:*")
        for i, a in enumerate(_tg[:10], 1):
            L.append(f"{i}. {a['name']}: {a['n']} נכסים")
    # מובילים בהחתמת קונים
    _tk = sm.get("topKonim") or []
    if _tk:
        L.append("")
        L.append("🤝 *מובילים בהחתמת קונים:*")
        for i, a in enumerate(_tk[:10], 1):
            L.append(f"{i}. {a['name']}: {a['n']} קונים")
    # נכסים שגויסו בבלעדיות
    _exc = sm.get("exclusives") or []
    L.append("")
    L.append(f"🏠 *נכסים שגויסו בבלעדיות: {len(_exc)}*")
    for e in sorted(_exc, key=lambda x: str(x.get("date", "")), reverse=True):
        L.append("• " + (e.get("agent", "") or "—") + " · " + (e.get("address", "") or "—")
                 + ((" · " + e.get("date")) if e.get("date") else ""))
    return "\n".join(L)

@app.route("/api/report", methods=["GET"])
def api_report():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    period = request.args.get("period", "month")
    from datetime import datetime, timedelta, timezone
    try:
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo("Asia/Jerusalem"))
    except Exception:
        now = datetime.now(timezone.utc) + timedelta(hours=3)
    _HE_MONTHS = ["ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
                  "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר"]
    # בחירת חודש ספציפי מתחילת השנה (month=1..12)
    sel_month = request.args.get("month", "").strip()
    end = now
    label = {"day": "היום", "week": "השבוע", "lastweek": "שבוע שעבר", "month": "החודש", "year": "השנה"}.get(period, "החודש")
    if sel_month.isdigit() and 1 <= int(sel_month) <= 12:
        mo = int(sel_month)
        start = now.replace(month=mo, day=1, hour=0, minute=0, second=0, microsecond=0)
        if mo < now.month:  # חודש שכבר הסתיים — עד סוף החודש
            nxt = start.replace(year=start.year + 1, month=1) if mo == 12 else start.replace(month=mo + 1)
            end = nxt - timedelta(days=1)
        label = f"{_HE_MONTHS[mo - 1]} {start.year}"
    elif period == "day":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)   # מהיום ב-00:00
    elif period == "week":
        start = now - timedelta(days=(now.weekday() + 1) % 7)   # ראשון
    elif period == "lastweek":
        _sun = (now - timedelta(days=(now.weekday() + 1) % 7)).replace(hour=0, minute=0, second=0, microsecond=0)
        start = _sun - timedelta(days=7)   # יום ראשון של שבוע שעבר
        end = _sun - timedelta(days=1)      # יום שבת של שבוע שעבר
    elif period == "year":
        start = now.replace(month=1, day=1)
    else:
        period = "month"; start = now.replace(day=1)
    frm = start.strftime("%d/%m/%Y"); to = end.strftime("%d/%m/%Y")
    as_name = request.args.get("as", "").strip() if s["role"] in ("admin", "coordinator") else ""
    eff_keys = None
    if s["role"] == "agent":
        eff_name = s.get("name", "")
        eff_phones = set(_phones_for_name(eff_name))
        if s.get("phone"): eff_phones.add(_last9(s["phone"]))
        scope = eff_name or "הדוח שלי"
        _team = _team_for(eff_name)
    elif as_name:
        eff_name = as_name
        eff_phones = set(_phones_for_name(as_name))
        scope = as_name
        _team = _team_for(as_name)
    else:
        eff_name = None; eff_phones = None; scope = "כל המשרד"; _team = None
    if _team:
        tphones, tkeys = _team
        eff_phones = (eff_phones or set()) | tphones
        eff_keys = tkeys
        scope = scope + " (צוות)"
    # [PERF-SWR 30/09] התפקיד במפתח: מנהל ומתאמת חלקו את "כל המשרד" (לתוכן שונה — meetMgr למנהל בלבד)
    _rk = "report:%s:%s:%s:%s" % (period, sel_month, scope, s.get("role", ""))
    def _build_report():
        insights = []
        try:
            # שליפות מקבילות: הסיכום המרכזי והמקורות האיטיים (נכסים/בלעדויות/נכס נולד)
            # רצים יחד — הזמן הכולל הוא האיטי שבהם, לא הסכום של כולם
            from concurrent.futures import ThreadPoolExecutor as _TPE
            with _TPE(max_workers=3) as _rex:
                _f_sheet = _rex.submit(fetch_sheet_rows)
                _f_excl = _rex.submit(fetch_external_exclusives) if s["role"] in ("admin", "coordinator") else None
                _f_nb = _rex.submit(fetch_newborn) if s["role"] in ("admin", "coordinator") else None
                sm = _web_org_summary(frm, to, eff_name, eff_phones, eff_keys)
            try:   # ספירת "מודעות" — אותו מקור של "נכסים במשרד" (יד2): סוכן=שלו, מנהל=סה"כ
                _lr = _f_sheet.result()
                if eff_keys:
                    listings_total = sum(1 for r in _lr if _row_owned(r, eff_keys, eff_phones or set()))
                elif eff_name:
                    listings_total = sum(1 for r in _lr if _agent_owns_row(r, eff_name, eff_phones or set()))
                else:
                    listings_total = len(_lr)
            except Exception:
                listings_total = 0
            shtaf = []; shtaf_total = 0; shtaf_offices = 0   # גיוס נכסים בשת״פ — פילוח לפי משרד (למנהל/רכז)
            if s["role"] in ("admin", "coordinator"):
                try:
                    _se = start.timestamp(); _ee = end.timestamp() + 86400
                    _by = {}
                    for _r in _dedupe_exclusives(_f_excl.result() if _f_excl else []):
                        _ep = _excl_epoch(_r.get("received_at", ""))
                        if _ep and _se <= _ep < _ee:
                            _raw = (str(_r.get("office", "") or "").strip() or "ללא שם משרד")
                            _off = "RE/MAX Family" if _is_our_office(_raw) else _raw   # אחד את כל הווריאציות שלנו
                            _by[_off] = _by.get(_off, 0) + 1
                    _full = sorted([{"office": k, "count": v} for k, v in _by.items()], key=lambda x: -x["count"])
                    shtaf_total = sum(o["count"] for o in _full)
                    shtaf_offices = len(_full)
                    shtaf = _full[:10]   # רק 10 המובילים
                except Exception:
                    shtaf = []; shtaf_total = 0; shtaf_offices = 0
            nb_cities = []; nb_total = 0   # נכס נולד — פילוח לפי ערים לפי התקופה שנבחרה (למנהל/רכז)
            if s["role"] in ("admin", "coordinator"):
                try:
                    _nse = start.timestamp(); _nee = end.timestamp() + 86400
                    _bc = {}
                    for _r in (_f_nb.result() if _f_nb else []):
                        _ep = _newborn_created_epoch(_r)
                        if _ep and _nse <= _ep < _nee:
                            nb_total += 1
                            _ct = _detect_city(_r.get("רחוב1", "") or _r.get("רחוב", "") or _r.get("עיר", ""))
                            _bc[_ct] = _bc.get(_ct, 0) + 1
                    nb_cities = sorted(({"city": k, "n": v} for k, v in _bc.items()), key=lambda x: -x["n"])
                except Exception:
                    nb_cities = []; nb_total = 0
            if eff_name:
                _delta = end - start
                _pe = start - timedelta(days=1)
                _ps = _pe - _delta
                insights = _agent_insights(frm, to, _ps.strftime("%d/%m/%Y"), _pe.strftime("%d/%m/%Y"), eff_name, eff_phones, sm, eff_keys)
            wa = _report_wa_text(sm, label + " · " + scope, frm, to)
            if listings_total:
                wa = wa + "\n\n📋 *מודעות פעילות:* " + str(listings_total)
            if insights:
                wa = "📊 *תובנות:*\n" + "\n".join(insights) + "\n\n" + wa
            if shtaf:
                _lines = "\n".join((("🏠 " if _is_our_office(o["office"]) else "• ") + o["office"] + ": " + str(o["count"]))
                                   for o in shtaf)
                _note = (' · מציג 10 מובילים' if shtaf_offices > 10 else '')
                wa = wa + '\n\n🤝 *גיוס נכסים בשת"פ — ' + label + '* (סה"כ ' + str(shtaf_total) + ' נכסים, ' + str(shtaf_offices) + ' משרדים' + _note + ')\n' + _lines
            if nb_cities:
                _ncl = "\n".join("• " + cc["city"] + ": " + str(cc["n"]) for cc in nb_cities)
                wa = wa + '\n\n🏙️ *נכס נולד לפי ערים* (סה"כ ' + str(nb_total) + ' נכסים)\n' + _ncl
            wa = wa + "\n\n_הופק מ-Family Bot 🏠_"
            # טבלת פגישות ופולו-אפ מ"נכס נולד" — לפי הסטטוסים שנשמרו, בהתאם להיקף הדוח
            meetings = []
            try:
                _allowed = None
                if eff_name:
                    _allowed = {_canon_key(eff_name)}
                    if eff_keys: _allowed |= set(eff_keys)
                for _st in (_nb_statuses() or {}).values():
                    if _st.get("status") not in ("meeting", "followup"): continue
                    if _allowed is not None and _canon_key(_st.get("agent", "")) not in _allowed: continue
                    meetings.append({"status": _st.get("status"),
                                     "label": _NB_STATUS_LABELS.get(_st.get("status"), ""),
                                     "date": _st.get("date", ""), "agent": _st.get("agent", ""),
                                     "addr": _st.get("addr", "")})
                meetings.sort(key=lambda x: str(x.get("date", "")))
            except Exception:
                meetings = []
            # חתך מנהל: פגישות בלבד (בלי פולו-אפ) של כל המשרד, מקובצות לפי מי שתיאם
            # (המתאם ב-'by' — נופל לסוכן ברשומות ישנות). מספרים + נכסים לפירוט בלחיצה.
            # רק בדוח מלא (מנהל/כל המשרד); מסונן לפי תאריך הפגישה בתוך התקופה. בקשת אייל 13/07.
            meet_mgr = []
            if s["role"] == "admin" and not eff_name:   # דוח מנהל מלא בלבד (לא דרך "as", לא מתאמת)
                try:
                    _grp = {}
                    for _st in (_nb_statuses() or {}).values():
                        if _st.get("status") != "meeting":   # פגישות בלבד
                            continue
                        _md = None
                        _mm = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", str(_st.get("date", "") or ""))
                        if _mm:
                            try:
                                from datetime import date as _date
                                _md = _date(int(_mm.group(1)), int(_mm.group(2)), int(_mm.group(3)))
                            except Exception:
                                _md = None
                        if _md is not None and not (start.date() <= _md <= end.date()):
                            continue   # פגישה מחוץ לתקופה (רשומה בלי תאריך תקין — נכללת)
                        _who = (str(_st.get("by", "") or "").strip()
                                or str(_st.get("agent", "") or "").strip() or "—")
                        g = _grp.setdefault(_who, {"by": _who, "count": 0, "items": []})
                        g["count"] += 1
                        g["items"].append({"addr": _st.get("addr", ""), "date": _st.get("date", ""),
                                           "agent": _st.get("agent", "")})
                    for g in _grp.values():
                        g["items"].sort(key=lambda x: str(x.get("date", "")))
                    meet_mgr = sorted(_grp.values(), key=lambda x: -x["count"])
                except Exception:
                    meet_mgr = []
            # 5 המובילים בעסקאות (מהמאגר המקומי) — לפי מספר צדדים, עסקאות שנסגרו בתקופה
            top_deals = []
            try:
                from collections import Counter as _Counter
                _dc = _Counter()
                _office_keys = _office_agent_keys()
                for _it in _deals_load():
                    if not _it.get("deal"): continue
                    try:
                        _dd = datetime.strptime(str(_it.get("close_date", "") or "")[:10], "%d/%m/%Y").date()
                    except Exception:
                        continue
                    if not (start.date() <= _dd <= end.date()): continue
                    _ags = [a for a in (_it.get("agents") or []) if a and _canon_key(a) in _office_keys]
                    if not _ags: continue   # רק סוכני המשרד — מתווך חיצוני לא נספר
                    if _it.get("side1") == "מוכר וקונה":
                        _dc[_ags[0]] += 2
                    else:
                        for _a in _ags:
                            _dc[_a] += 1
                top_deals = [{"name": n, "n": c} for n, c in _dc.most_common(10)]
            except Exception:
                top_deals = []
            _resp = {"ok": True, "label": label, "scope": scope, "from": frm, "to": to,
                     "insights": insights, "summary": sm, "listings": listings_total,
                     "shtaf": shtaf, "shtaf_total": shtaf_total, "shtaf_offices": shtaf_offices,
                     "top_deals": top_deals,
                     "nbCities": nb_cities, "nbTotal": nb_total, "meetings": meetings,
                     "meetMgr": meet_mgr, "meetMgrTotal": sum(g["count"] for g in meet_mgr), "wa_text": wa}
            return _resp
        except Exception as e:
            log.error(f"report error: {e}", exc_info=True)
            raise
    try:
        return jsonify(_swr(_rk, 120, _build_report))   # ישן אבל מיידי; בנייה חדשה ברקע
    except Exception as e:
        return jsonify({"ok": False, "reason": str(e)[:160]}), 500


# ── Property search ────────────────────────────────────────────────────────────
_PARSE_Q_TTL = 600
def _parse_props_query(q):
    """[NB-SEARCH 30/09] פירוק חיפוש נכסים (AI) משותף למשרד ולנכס נולד: מטמון 10 דק' לפי הטקסט +
    single-flight — שתי הבקשות שהמסך שולח במקביל עושות קריאת AI אחת. נעילה תקועה (_SF_WAIT) →
    פירוק ישיר, בלי המתנה אינסופית. מחזיר עותק ({} בכשל; כשל לא נשמר במטמון)."""
    import copy as _copy
    text = q if q.startswith("מחפש") else ("מחפש דירה " + q)
    key = "pq:" + text
    c = _cache_get(key, _PARSE_Q_TTL)
    if c is None:
        _lk = _sf_lock(key)
        _got = _lk.acquire(timeout=_SF_WAIT)
        try:
            c = _cache_get(key, _PARSE_Q_TTL)
            if c is None:
                c = parse_search_query(text) or {}
                if c:
                    _cache_put(key, c)
        finally:
            if _got:
                _lk.release()
    return _copy.deepcopy(c)

@app.route("/api/search/properties", methods=["POST"])
def api_search_properties():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    try:
        q = (request.get_json(silent=True) or {}).get("q", "").strip()
        _rows_all, _deal_lbl = _office_rows_for((request.get_json(silent=True) or {}).get("deal"))   # [DEALS 13/10]
        # [BPAGE-NMFULL 11/10] keys = שליפת נכסים מסוימים לפי pkey (התאמות חדשות לדף קונה שלא בתוצאות
        # החיפוש) — אותו כרטיס בדיוק; בלי רישום חיפוש ביומן
        _keys = (request.get_json(silent=True) or {}).get("keys")
        _keys = set(str(k) for k in _keys[:60]) if isinstance(_keys, list) else None
        if _keys is None:
            _log_activity(s["name"], s["role"], s["phone"], "חיפוש נכסים", q or "(כל הנכסים)")
        if q and _keys is None and not (request.get_json(silent=True) or {}).get("nosave"):
            _push_recent(s["phone"], "props", q)
        _scan_price_changes()
        _pc_map = _price_changed_map()   # נכסים שהמחיר שלהם השתנה ב-7 ימים — תג לכולם
        _pd_map = _price_dropped_map()   # ירידת מחיר — תג נפרד (אייל 09/09)
        _pd_ts = _price_drop_ts_map()
        phones = fetch_agents_phones()

        def _row_out(row, score=None):
            ag = (row.get("סוכן 1", "") or "").strip()
            d = {
                "type": (row.get("סוג נכס", "") or "").strip(),
                "city": (row.get("עיר / ישוב", "") or "").strip(),
                "neighborhood": (row.get("שכונה", "") or "").strip() or _row_nb_guess(row),   # [SEARCH-NB] מהרחוב
                "address": (f"{row.get('כתובת','')} {row.get('מספר בית','')}").strip(),
                "rooms": (row.get("חדרים", "") or "").strip(),
                "size": (row.get('מ"ר', "") or row.get("מ״ר", "") or "").strip(),
                "floor": (row.get("קומה", "") or "").strip(),
                "price": (row.get("מחיר", "") or "").strip(),
                "priceChanged": _prop_price_key(row) in _pc_map,   # תג "עדכון מחיר" (לכולם)
                "priceDropped": _prop_price_key(row) in _pd_map,
                "priceOld": _pd_map.get(_prop_price_key(row), ""),
                "priceDropAt": _pd_ts.get(_prop_price_key(row), 0),   # [HOME-TILES 08/11] 'ירידות מחיר היום'
                "date": (row.get("תאריך יצירה", "") or row.get("_y2_first_seen", "") or "").strip(),
                "isNew": _prop_is_new(row),
                "agent": _canon_agent_name(ag),
                "wa": _wa_phone(phones.get(ag, row.get("טלפון 1", ""))),
                "desc": (row.get("_desc_ae", "") or "").strip(),
                "link": (row.get("קישור", "") or "").strip(),   # מודעת יד2 (בקשת אייל 01/09)
                "delisted": (row.get("ירד מפרסום", "") or "").strip(),   # תווית 3 ימים (09/09)
                "feats": _row_feats(row),   # [FEATS 21/10] מעלית / ממ"ד / מרפסת — תגיות בכרטיס
                "excl": _y2_excl_flag(row.get("בלעדיות", "")),          # 27/09: בלעדי/רגיל גם במשרד (רשימת בלעדיות מול רגילות לאייל)
                "branch": str(row.get("_y2_office_id", "") or ""),
                "pkey": _prop_price_key(row),   # [BPAGE 06/10] מפתח יציב לדף הקונה
                "image": str(row.get("תמונה", "") or "").strip(),   # [CARD 26/11] תמונה ראשית בכרטיס
                "id": str(row.get("מספר מודעה", "") or "").strip(),   # [SITE 13/10] "הסתר מהאתר" גם בטאב המשרד (מזכירה)
            }
            if score is not None:
                d["score"] = min(100, int(score))
            # קואורדינטות מה-geocache (אותו מפתח כמו במפה) — כדי לצייר את התוצאה ישירות
            _st = _mnb(row.get("כתובת", "")); _ho = _mnb(row.get("מספר בית", "")); _ci = _mnb(row.get("עיר / ישוב", ""))
            _ll = _mlookup(f"{_st} {_ho}, {_ci}".strip()) if (_st and _ci) else None
            d["lat"] = round(_ll[0], 6) if _ll else None
            d["lng"] = round(_ll[1], 6) if _ll else None
            return d

        if _keys is not None:
            return jsonify({"ok": True, "results": [_row_out(r) for r in fetch_sheet_rows() if _prop_price_key(r) in _keys]})
        # חיפוש ריק = כל הנכסים הפעילים, ממוינים מהחדש לישן (לפי תאריך יצירה)
        if not q:
            rows = [r for r in _rows_all
                    if (r.get("סטטוס", "") or "").strip() in ("", "פעילה")]
            rows.sort(key=_prop_epoch, reverse=True)
            # 24/09 (אייל): חדשים → ירידות מחיר → השאר → ירד מפרסום (כמו ב-CRM; מיון יציב)
            rows.sort(key=lambda r: _tier_new_drop_rest(_prop_is_new(r), _prop_price_key(r) in _pd_map,
                                                        bool(str(r.get("ירד מפרסום", "") or "").strip())))
            out = [_row_out(r) for r in rows]
            return _etag_wrap({"ok": True,   # [SWR 14/09] המסך מצייר מהעותק השמור ומרענן ברקע
                               "summary": f"כל הנכסים {('ל' + _deal_lbl) if _deal_lbl == 'השכרה' else ('המסחריים' if _deal_lbl else 'הפעילים')} ({len(out)}) — מהחדש לישן",
                               "updated": _props_updated(rows),
                               "results": out})

        parsed = _parse_props_query(q)   # [NB-SEARCH 30/09] משותף עם /api/search/newborn (AI פעם אחת)
        if parsed and _deal_lbl:   # [DEALS] השכרה/מסחרי — הניקוד מסנן לפי סוג העסקה; עותק (הפירוק במטמון)
            parsed = dict(parsed, deal_type=_deal_lbl)
        matches = (search_listings_in_sheet(parsed, _rows_all) if _deal_lbl else search_listings_in_sheet(parsed)) if parsed else []
        out = [_row_out(row, score) for score, row, flex in matches]
        return jsonify({"ok": True, "summary": (parsed or {}).get("summary_he", ""), "ptype": (parsed or {}).get("property_type", ""),
                        "note": search_area_note(parsed, matches) if parsed else "",   # [SEARCH-2 28/10] (2ב)
                        "updated": _props_updated(_rows_all), "results": out})
    except Exception as e:
        log.error(f"properties search error: {e}", exc_info=True)
        return jsonify({"ok": False, "reason": str(e)[:160]}), 500

# ── "הנכסים שלי" — כל הנכסים של הסוכן מגיליון המשרד, לפי שם וטלפון ──────────────
def _agent_owns_row(row, agent_name, agent_phones):
    """האם הנכס שייך לסוכן — לפי שם (סוכן 1/2) או מספר טלפון (טלפון 1/2)."""
    nn = _canon_key(agent_name)
    if nn and nn not in ("מנהל", "סוכן"):
        for col in ("סוכן 1", "סוכן 2"):
            if _canon_key(row.get(col, "")) == nn:
                return True
    if agent_phones and str(row.get("מקור", "") or "") != "yad2":   # יד2: שם בלבד (ראה _row_owned)
        for col in ("טלפון 1", "טלפון 2", "טלפון"):
            ph = _last9(row.get(col, ""))
            if ph and ph in agent_phones:
                return True
    return False

@app.route("/api/my/properties", methods=["GET", "POST"])
def api_my_properties():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    try:
        # מנהל/מתאמת יכולים לצפות כסוכן עם as; אחרת הזהות של המחובר עצמו
        as_name = ""
        if s["role"] in ("admin", "coordinator"):
            as_name = ((request.get_json(silent=True) or {}).get("as", "")
                       or request.args.get("as", "")).strip()
        if as_name:
            eff_name = as_name
            eff_phones = set(_phones_for_name(as_name))
            keys, phones, multi = _scope_keys_phones("agent", eff_name, eff_phones)
        else:
            eff_name = s.get("name", "")
            eff_phones = set(_phones_for_name(eff_name))
            if s.get("phone"):
                eff_phones.add(_last9(s["phone"]))
            keys, phones, multi = _scope_keys_phones(
                s["role"], eff_name, eff_phones, s.get("agents"), s.get("agent_names"))
        rows, _deal_lbl = _office_rows_for((request.get_json(silent=True) or {}).get("deal")
                                           or request.args.get("deal", ""))   # [DEALS 13/10]
        mine = [r for r in rows if _row_owned(r, keys, phones)]
        # 24/09: מפות המחירים נבנות *לפני* המיון — המיון המדורג משתמש ב-_pd_map
        # (24/09 ערב: 'שלי' הציג 0 לכולם — UnboundLocalError שנתפס ב-except → 500 → המסך ריק)
        _scan_price_changes()
        _pc_map = _price_changed_map()      # תג "עדכון מחיר" (7 ימים, לכולם)
        _pd_map = _price_dropped_map()      # תג "ירידת מחיר"
        mine.sort(key=_prop_epoch, reverse=True)   # החדש למעלה (אייל 09/09)
        mine.sort(key=lambda r: _tier_new_drop_rest(_prop_is_new(r), _prop_price_key(r) in _pd_map,
                                                    bool(str(r.get("ירד מפרסום", "") or "").strip())))   # 24/09
        phones_map = fetch_agents_phones()
        pending = _fetch_pending_listings()
        removed = _removed_listing_ids()   # נכסים שהסוכן ביקש להסיר — יורדים מיד מהתצוגה והספירה
        out = []
        for r in mine:
            ag = (r.get("סוכן 1", "") or "").strip()
            lid = (r.get("מספר מודעה", "") or "").strip()
            if lid and lid in removed:      # ממתין להסרה בגיליון — כבר לא מוצג/נספר
                continue
            out.append({
                "id": lid,
                # מתאמת/מנהל יכולים לעדכן מחיר/להסיר מודעה של הסוכנים שלהם (התוצאות כבר מסוננות להיקף שלהם)
                "own": (s["role"] in ("admin", "coordinator")) or _agent_owns_row(r, eff_name, eff_phones),
                "pending": lid in pending and lid not in _PENDING_AUTO_DONE,
                "type": (r.get("סוג נכס", "") or "").strip(),
                "city": (r.get("עיר / ישוב", "") or "").strip(),
                "neighborhood": (r.get("שכונה", "") or "").strip(),
                "address": (f"{r.get('כתובת','')} {r.get('מספר בית','')}").strip(),
                "rooms": (r.get("חדרים", "") or "").strip(),
                "size": (r.get('מ"ר', "") or r.get("מ״ר", "") or "").strip(),
                "floor": (r.get("קומה", "") or "").strip(),
                "price": (r.get("מחיר", "") or "").strip(),
                "priceChanged": _prop_price_key(r) in _pc_map,
                "priceDropped": _prop_price_key(r) in _pd_map,
                "priceOld": _pd_map.get(_prop_price_key(r), ""),
                "agent": _canon_agent_name(ag),
                "wa": _wa_phone(phones_map.get(ag, r.get("טלפון 1", ""))),
                "desc": (r.get("_desc_ae", "") or "").strip(),
                "link": (r.get("קישור", "") or "").strip(),   # מודעת יד2 (בקשת אייל 01/09)
                "pkey": _prop_price_key(r),   # [BPAGE 06/10]
                "image": str(r.get("תמונה", "") or "").strip(),   # [CARD 26/11] תמונה ראשית בכרטיס "שלי"
                "delisted": (r.get("ירד מפרסום", "") or "").strip(),
                "date": (r.get("תאריך יצירה", "") or r.get("_y2_first_seen", "") or "").strip(),
                "isNew": _prop_is_new(r),
                # בלעדי/רגיל לפי סימון יד2 (מהסורק) — מוצג רק ב"נכסים שלי" (בקשת אייל 11/09)
                "feats": _row_feats(r),   # [FEATS 21/10]
                "excl": _y2_excl_flag(r.get("בלעדיות", "")),
            })

        _log_activity(s["name"], s["role"], s["phone"], "הנכסים שלי",
                      eff_name if as_name else "")
        return _etag_wrap({"ok": True, "count": len(out), "name": eff_name, "multi": multi, "results": out})
    except Exception as e:
        log.error(f"my properties error: {e}", exc_info=True)
        return jsonify({"ok": False, "reason": str(e)[:160]}), 500

SECRETARY_EMAIL = os.environ.get("SECRETARY_EMAIL", "orianshmul@gmail.com")
def _fetch_pending_listings():
    c = _cache_get("pending_listings", 180)
    if c is not None: return c
    j = _buyers_apps_post("listpending", {})
    ids = set(str(x).strip() for x in (j.get("ids", []) if (j and j.get("ok")) else []))
    _cache_put("pending_listings", ids)
    return ids

# [PENDING-AUTO 01/11] אייל: "שהמערכת תזהה שהמחיר ירד ושהסימון (בטיפול אצל המזכירה) יבוטל".
# בבקשת עדכון מחיר נרשם המחיר באותו רגע (v2_price_reqs). סבב סריקת המחירים בודק את הממתינים:
# המחיר בנכסי המשרד נמוך מהמחיר שנרשם → 'בוצע' אוטומטי (donelisting). בקשה ישנה בלי רישום
# (מלפני הפריסה): ירידת מחיר שנרשמה ב-7 הימים → בוצע; אחרת נרשם המחיר הנוכחי כנקודת התחלה.
PENDING_REQ_KEEP_DAYS = 60

def pending_autoclear_plan(pending, reqs, cur_prices, drops, now):
    """טהור. pending=מזהי מודעות ממתינים; reqs={lid:{ts,price}}; cur_prices={lid:ספרות};
    drops=v2_price_drops ({'L:'+lid:{ts,old}}). מחזיר (לביטול, reqs מעודכן)."""
    out = {}
    for lid, rec in (reqs or {}).items():
        if isinstance(rec, dict) and (now - (rec.get("ts") or 0)) < PENDING_REQ_KEEP_DAYS * 86400:
            out[lid] = dict(rec)
    clear = []
    for lid in sorted(pending or ()):
        if lid not in (cur_prices or {}):
            continue                       # לא בנכסי המשרד (הסרה / לא ידוע) — לא נוגעים
        cur = _price_digits(cur_prices.get(lid))
        if not cur:
            continue
        rec = out.get(lid)
        if rec and _price_digits(rec.get("price")):
            if int(cur) < int(_price_digits(rec.get("price"))):
                clear.append(lid)
                out.pop(lid, None)
            continue
        d = (drops or {}).get("L:" + lid)
        dts = (d.get("ts") if isinstance(d, dict) else d) or 0
        if dts and (now - dts) < 7 * 86400:
            clear.append(lid)
            out.pop(lid, None)
            continue
        out[lid] = {"ts": int(now), "price": cur}
    return clear, out

_PENDING_AUTO_DONE = {}   # lid -> ts — מוסתר מיד במסך עד שהגיליון מתעדכן

def _pending_autoclear_run(now=None):
    """רץ ב-thread של סריקת המחירים."""
    now = now or time.time()
    try:
        pending = set(_fetch_pending_listings() or ()) - _removed_listing_ids()   # בקשות הסרה — לא נוגעים
        cfg = _load_config() or {}
        reqs = cfg.get("v2_price_reqs") or {}
        if not pending and not reqs:
            return []
        cur = {}
        for r in fetch_sheet_rows() or []:
            lid = str(r.get("מספר מודעה", "") or "").strip()
            if lid and lid in pending:
                cur[lid] = _price_digits(r.get("מחיר", ""))
        clear, new_reqs = pending_autoclear_plan(pending, reqs, cur, cfg.get("v2_price_drops") or {}, now)
    except Exception as _e:
        log.warning(f"pending autoclear failed: {_e}")
        return []
    done = []
    for lid in clear:
        j = _buyers_apps_post("donelisting", {"listing_id": lid})
        if j and j.get("ok"):
            done.append(lid)
            _PENDING_AUTO_DONE[lid] = now
            _log_activity("אפי", "system", "", "סימון בוצע אוטומטי — המחיר ירד", lid)
        elif reqs.get(lid):
            new_reqs[lid] = reqs[lid]   # הגיליון לא אישר — הרישום נשאר, ננסה שוב בסבב הבא
    if done:
        _cache_clear("pending_listings")
        _cache_clear("my_properties")
    if new_reqs != reqs:
        try:
            _config_mutate(lambda c: c.__setitem__("v2_price_reqs", new_reqs))
        except Exception as _e:
            log.warning(f"pending autoclear save failed: {_e}")
    return done

def _pending_record_request(lid, now=None):
    """בקשת עדכון מחיר — רישום המחיר הנוכחי של המודעה (בסיס להשוואה)."""
    now = now or time.time()
    price = ""
    try:
        for r in fetch_sheet_rows() or []:
            if str(r.get("מספר מודעה", "") or "").strip() == lid:
                price = _price_digits(r.get("מחיר", ""))
                break
    except Exception:
        pass
    if not price:
        return
    def _mut(cfg):
        m = dict(cfg.get("v2_price_reqs") or {})
        m[lid] = {"ts": int(now), "price": price}
        cfg["v2_price_reqs"] = m
    try:
        _config_mutate(_mut)
    except Exception as _e:
        log.warning(f"price request record failed: {_e}")

def _removed_listing_ids():
    """מזהי מודעות שסוכן ביקש להסיר — נסתרים מ'הנכסים שלי' ומהספירה מיד, עד שהמזכירה
    מסירה מהגיליון (ואז נעלמים ממילא). נשמר בקונפיג (durable), נגזם אחרי 90 יום."""
    try:
        m = _load_config().get("v2_removed_listings") or {}
        return set(str(k) for k in m.keys())
    except Exception:
        return set()

def _props_updated(rows):
    """חותמת הקליטה הטרייה ביותר (raw._y2_ingested, DD/MM/YYYY HH:MM) — לתצוגת
    "עדכון אחרון" במסך הנכסים. ריק כשאין (מקור גיליון ישן)."""
    best, bestk = "", ""
    for r in rows or []:
        t = str(r.get("_y2_ingested", "") or "")
        m = re.match(r"(\d{2})/(\d{2})/(\d{4}) (\d{2}:\d{2})", t)
        if m:
            k = m.group(3) + m.group(2) + m.group(1) + m.group(4)
            if k > bestk:
                bestk, best = k, t
    return best

def _prop_is_new(row, days=3):
    """נכס 'חדש' = נראה לראשונה ב-3 הימים האחרונים (תווית זהב, אייל 09/09)."""
    e = _prop_epoch(row)
    return bool(e) and (time.time() - e) < days * 86400

def _prop_price_key(row):
    """מפתח יציב לזיהוי נכס לאורך העלאות — מספר מודעה, ובלעדיו כתובת+עיר מנורמלים."""
    lid = str(row.get("מספר מודעה", "") or "").strip()
    if lid:
        return "L:" + lid
    a = re.sub(r"\s+", " ", (str(row.get("כתובת", "")) + " " + str(row.get("מספר בית", "")) +
                             " " + str(row.get("עיר / ישוב", ""))).strip()).lower()
    return ("A:" + a) if a else ""

def _price_digits(p):
    return re.sub(r"\D", "", str(p or ""))

# גל תגי-שווא 01/09 (המעבר ליד2: backfill עם ".0" ואז נקי → "שינוי" בכל נכס) — תגים
# שנרשמו לפני הרגע הזה נזרקים. תגים אמיתיים מכאן והלאה חיים 7 ימים כרגיל.
_PC_FLUSH_BEFORE = 1788260400   # 01/09/2026 14:00 IL
CONFIG_SHEET_BACKUP = (os.environ.get("CONFIG_SHEET_BACKUP", "1") or "1").strip() not in ("0", "false", "off")
_PRICE_SCAN = {"ts": 0.0, "running": False, "last_s": None, "last_write": None}
_PRICE_SCAN_LOCK = _threading.Lock()
PRICE_SCAN_INTERVAL = 120

def _scan_price_changes():
    """[PERF 30/09] הפעלה לא-חוסמת של סריקת המחירים. נקרא מתוך בקשות (נכסים/שלי/שת"פ/נכס נולד).
    עד היום הסריקה רצה *בתוך* הבקשה: כל 2 דק' משתמש אחד חיכה 4-21ש' (סריקת ~3,600 נכסים,
    קריאה טרייה של כל הקונפיג, deepcopy, כתיבה, ולפעמים גיבוי לגיליון) — נמדד 29/09 ב'נכסים שלי'
    שממנו הבית ממתין. עכשיו: מתוזמן ב-thread רקע (לכל היותר אחד בכל רגע, לכל היותר פעם ב-2 דק'),
    והבקשה ממשיכה מיד עם התגים הקיימים. תג חדש מופיע בבקשה שאחרי הסריקה (שניות)."""
    now = time.time()
    with _PRICE_SCAN_LOCK:
        if _PRICE_SCAN["running"] or now - _PRICE_SCAN["ts"] < PRICE_SCAN_INTERVAL:
            return False
        _PRICE_SCAN["ts"] = now
        _PRICE_SCAN["running"] = True
    def _bg():
        t0 = time.time()
        try:
            _price_scan_run(t0)
        except Exception as _e:
            log.warning(f"price scan bg failed: {_e}")
        try:
            _pending_autoclear_run()   # [PENDING-AUTO 01/11] אחרי שהירידות נרשמו
        except Exception as _e:
            log.warning(f"pending autoclear bg failed: {_e}")
        finally:
            _PRICE_SCAN["last_s"] = round(time.time() - t0, 2)
            _PRICE_SCAN["running"] = False
    try:
        _threading.Thread(target=_bg, daemon=True, name="price-scan").start()
    except Exception as _te:
        _PRICE_SCAN["running"] = False
        log.warning(f"price scan thread start failed: {_te}")
        return False
    return True

def _price_scan_merge(cfg, cur, now):
    """הלוגיקה הטהורה של הסריקה: מעדכן snap/changes/drops ב-cfg לפי המחירים הנוכחיים cur."""
    snap = dict(cfg.get("v2_price_snap") or {})
    changes = dict(cfg.get("v2_price_changes") or {})
    drops = dict(cfg.get("v2_price_drops") or {})   # ירידת מחיר (אייל 09/09) — תג נפרד
    for k, pn in cur.items():
        old = snap.get(k)
        if old is not None and old != pn:   # מחיר השתנה (לא מופע ראשון) → תג
            changes[k] = int(now)
            try:
                if int(pn) < int(old):
                    prev = drops.get(k)
                    # ירידה על ירידה בתוך החלון — המחיר "לפני" נשאר המקורי (הגבוה)
                    drops[k] = {"ts": int(now), "old": (prev.get("old") if isinstance(prev, dict) else None) or old}
                else:
                    drops.pop(k, None)   # עלייה — מבטלת תג ירידה קודם
            except Exception:
                pass
        snap[k] = pn
    cutoff = max(int(now) - 7 * 86400, _PC_FLUSH_BEFORE)
    changes = {k: v for k, v in changes.items() if (v or 0) >= cutoff}   # גיזום >7 יום + שטיפת גל-השווא
    drops = {k: v for k, v in drops.items() if ((v.get("ts") if isinstance(v, dict) else v) or 0) >= cutoff}
    cfg["v2_price_snap"] = snap
    cfg["v2_price_changes"] = changes
    cfg["v2_price_drops"] = drops

def _price_scan_needs_write(cfg, cur, now):
    """בדיקה יבשה על הקונפיג שבמטמון: האם הסריקה תשנה משהו? בלי שינוי → אין קריאה טרייה,
    אין deepcopy ואין כתיבה (רוב הסבבים בין מודעה חדשה לבאה)."""
    probe = {k: cfg.get(k) for k in ("v2_price_snap", "v2_price_changes", "v2_price_drops")}
    before = {k: (dict(v) if isinstance(v, dict) else v) for k, v in probe.items()}
    _price_scan_merge(probe, cur, now)
    return any((probe.get(k) or {}) != (before.get(k) or {}) for k in probe)

def _price_scan_run(now=None):
    """הסריקה עצמה (רצה ב-thread רקע מ-_scan_price_changes)."""
    now = now or time.time()
    try:
        rows = fetch_sheet_rows()
    except Exception:
        return
    cur = {}
    for r in rows:
        k = _prop_price_key(r); pn = _price_digits(r.get("מחיר", ""))
        if k and pn:
            cur[k] = pn
    # 24/09 (אייל): ירידות מחיר גם בשת"פ ובנכס נולד — אותו סנאפשוט, מפתחות עם קידומת משלהם
    try:
        for r in fetch_external_exclusives():
            k = _excl_price_key(r); pn = _price_digits(r.get("price", ""))
            if k and pn:
                cur[k] = pn
    except Exception as _e:
        log.warning(f"price scan (shtaf) skipped: {_e}")
    try:
        for r in list(fetch_newborn() or []) + list(fetch_newborn_rent() or []):
            k = _nb_price_key(r); pn = _price_digits(r.get("מחיר", ""))
            if k and pn:
                cur[k] = pn
    except Exception as _e:
        log.warning(f"price scan (newborn) skipped: {_e}")
    if not cur:
        return
    try:
        if not _price_scan_needs_write(_load_config() or {}, cur, now):
            _PRICE_SCAN["last_write"] = False
            return
    except Exception as _pe:
        log.warning(f"price scan dry-check failed (writing anyway): {_pe}")
    try:
        _config_mutate(lambda cfg: _price_scan_merge(cfg, cur, now))
        _PRICE_SCAN["last_write"] = True
    except Exception as _e:
        log.warning(f"price scan failed: {_e}")

def _excl_price_key(r):
    """מפתח יציב למודעת שת"פ לאורך סריקות — טוקן יד2 מהקישור, ובלעדיו כתובת+משרד."""
    m = re.search(r"/item/([A-Za-z0-9]+)", str(r.get("link", "") or ""))
    if m:
        return "X:" + m.group(1)
    st = re.sub(r"\s+", " ", str(r.get("street", "") or "")).strip().lower()
    return ("XA:" + st + "|" + str(r.get("office", "") or "").strip().lower()) if st else ""

def _nb_price_key(r):
    """מפתח יציב למודעת נכס נולד — אותו מפתח כמו מעקב הפניות (_nb_key)."""
    k = _nb_key(r)
    return ("N:" + k) if k else ""

def _excl_is_new(r, days=3):
    """שת"פ 'חדש' = נראה לראשונה ב-3 הימים האחרונים (first_seen מהסורק; נפילה לקליטה)."""
    e = _excl_epoch(r.get("first_seen", "") or r.get("received_at", ""))
    return bool(e) and (time.time() - e) < days * 86400

def _tier_new_drop_rest(is_new, dropped, delisted=False):
    """סדר אחיד לשלושת הזרמים (אייל 24/09, כמו ב-CRM): חדשים → ירידות מחיר → השאר → ירד מפרסום."""
    if delisted:
        return 3
    if is_new:
        return 0
    if dropped:
        return 1
    return 2

def _price_changed_map():
    """{key: ts} של נכסים שהמחיר שלהם השתנה ב-7 הימים האחרונים."""
    try:
        now = time.time()
        m = _load_config().get("v2_price_changes") or {}
        return {k: v for k, v in m.items() if (now - (v or 0)) < 7 * 86400}
    except Exception:
        return {}

def _price_dropped_map():
    """{key: המחיר-לפני (ספרות)} של נכסים שהמחיר שלהם ירד ב-7 הימים האחרונים (תג 'ירידת מחיר')."""
    try:
        now = time.time()
        m = _load_config().get("v2_price_drops") or {}
        out = {}
        for k, v in m.items():
            ts = v.get("ts") if isinstance(v, dict) else v
            if (now - (ts or 0)) < 7 * 86400:
                out[k] = str(v.get("old") or "") if isinstance(v, dict) else ""
        return out
    except Exception:
        return {}

def _price_drop_ts_map():
    """{key: זמן הירידה (epoch)} לאותם נכסים — לסדר 'ירידות מחיר' מהאחרונה (נכס נולד, אייל 06/11)."""
    try:
        now = time.time()
        out = {}
        for k, v in (_load_config().get("v2_price_drops") or {}).items():
            ts = v.get("ts") if isinstance(v, dict) else v
            if (now - (ts or 0)) < 7 * 86400:
                out[k] = int(ts or 0)
        return out
    except Exception:
        return {}

def _il_midnight_epoch(now=None):
    """[HOME-TILES 08/11] תחילת היום בשעון ישראל (epoch) — 'ירידות מחיר היום'."""
    from datetime import datetime as _d
    from zoneinfo import ZoneInfo
    t = _d.fromtimestamp(now if now is not None else time.time(), ZoneInfo("Asia/Jerusalem"))
    return int(t.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())

def drops_today_count(rows, key_fn, ts_map, midnight):
    """כמה מהשורות ירדו במחיר מחצות (ישראל). שורה שירדה מפרסום לא נספרת."""
    n = 0
    for r in rows or []:
        if str(r.get("ירד מפרסום", "") or r.get("delisted_at", "") or "").strip():
            continue
        k = key_fn(r)
        if k and int(ts_map.get(k, 0) or 0) >= midnight:
            n += 1
    return n

def _office_drops_today():
    """[HOME-TILES 08/11] ירידות מחיר היום בנכסי המשרד (מכירה, פעילים) — לכל המשרד (אייל: לריבוע בבית)."""
    c = _cache_get("office_drops_today", 60)
    if c is not None:
        return c
    try:
        rows = [r for r in fetch_sheet_rows() if (r.get("סטטוס", "") or "").strip() in ("", "פעילה")]
        # 15/11 (אייל): בריבוע 'הורדות מחיר · המשרד' — כל ההורדות של 7 הימים האחרונים (לא רק מחצות)
        n = drops_today_count(rows, _prop_price_key, _price_drop_ts_map(), int(time.time()) - 7 * 86400)
    except Exception as e:
        log.warning(f"office drops today: {e}")
        return 0
    _cache_put("office_drops_today", n)
    return n

def _mark_listing_removed(lid):
    lid = str(lid or "").strip()
    if not lid:
        return
    _now = int(time.time())
    def _mut(cfg):
        m = cfg.get("v2_removed_listings") or {}
        m[lid] = _now
        # גיזום ישנים (>90 יום) — כבר הוסרו מהגיליון מזמן
        cutoff = _now - 90 * 86400
        cfg["v2_removed_listings"] = {k: v for k, v in m.items() if (v or 0) >= cutoff}
    try:
        _config_mutate(_mut)
    except Exception as _e:
        log.warning(f"mark listing removed failed: {_e}")

# ניתוב בקשות עדכון/מחיקת נכס: סוכנים תחת מנהלים מסוימים → מייל ייעודי (בקשת אייל 12/07)
_LISTING_REQ_ROUTED_MANAGERS = ("גיל קדם", "אוהד פלד")
_LISTING_REQ_ROUTED_EMAIL = "ohadpeled7@gmail.com"

def _secretary_for_agent(agent_name, agent_phone):
    """סוכן המשויך למנהל 'גיל קדם' או 'אוהד פלד' → המייל של אוהד פלד; אחרת ברירת המחדל (מזכירה)."""
    try:
        aph = _last9(agent_phone or "")
        ak = _canon_key(agent_name or "")
        routed = {_canon_key(m) for m in _LISTING_REQ_ROUTED_MANAGERS}
        for _cp, c in (_coordinators_all() or {}).items():
            if _canon_key(c.get("name", "")) not in routed:
                continue
            if aph and aph in {_last9(p) for p in (c.get("agents") or set())}:
                return _LISTING_REQ_ROUTED_EMAIL
            if ak and ak in {_canon_key(n) for n in (c.get("names") or set())}:
                return _LISTING_REQ_ROUTED_EMAIL
    except Exception:
        pass
    return SECRETARY_EMAIL

@app.route("/api/listing/request", methods=["POST"])
def api_listing_request():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    body = request.get_json(silent=True) or {}
    kind = (body.get("kind") or "").strip()
    lid = str(body.get("id") or "").strip()
    if kind not in ("remove", "price") or not lid:
        return jsonify({"ok": False, "reason": "bad_request"}), 400
    eff_name = s.get("name", "")
    eff_phone = s.get("phone", "")
    if s["role"] in ("admin", "coordinator"):
        an = (body.get("as") or "").strip()
        if an:
            eff_name = an
            eff_phone = ""   # לא הטלפון של המנהל — ננתב לפי שם הסוכן
    payload = {
        "listing_id": lid,
        "address": (body.get("address") or "").strip(),
        "kind": kind,
        "new_price": (body.get("new_price") or "").strip(),
        "agent": eff_name,
        "agent_phone": _last9(s.get("phone", "")),
        "secretary": _secretary_for_agent(eff_name, eff_phone),
    }
    # סיבת ההסרה (אייל 02/11): 'נגמרה הבלעדיות' / 'הנכס נמכר' — נכנסת לבקשה למזכירה וליומן
    _reason = {"excl_end": "נגמרה הבלעדיות", "sold": "הנכס נמכר", "closed": "נסגרה עסקה"}.get((body.get("reason") or "").strip(), "")
    if kind == "remove" and _reason:
        payload["reason"] = _reason
    j = _buyers_apps_post("requestchange", payload)
    if not j or not j.get("ok"):
        return jsonify({"ok": False, "reason": (j or {}).get("error", "fail")}), 502
    _cache_clear("pending_listings")
    if kind == "remove":   # הסרה — הנכס יורד מיד מהתצוגה והספירה (המייל למזכירה כבר יצא)
        _mark_listing_removed(lid)
        _cache_clear("my_properties")
    else:                  # [PENDING-AUTO 01/11] המחיר עכשיו — כשירד, הסימון יורד לבד
        _PENDING_AUTO_DONE.pop(lid, None)
        _pending_record_request(lid)
    _log_activity(s["name"], s["role"], s["phone"], ("בקשת הסרת מודעה" if kind == "remove" else "בקשת עדכון מחיר"),
                  (lid + " · " + _reason) if (kind == "remove" and _reason) else lid)
    return jsonify({"ok": True})

@app.route("/api/listing/done", methods=["POST"])
def api_listing_done():
    """סימון 'בוצע' — מסיר את הנכס מרשימת 'בטיפול אצל המזכירה'."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    lid = str((request.get_json(silent=True) or {}).get("id") or "").strip()
    if not lid: return jsonify({"ok": False, "reason": "bad_request"}), 400
    j = _buyers_apps_post("donelisting", {"listing_id": lid})
    if not j or not j.get("ok"):
        return jsonify({"ok": False, "reason": (j or {}).get("error", "fail")}), 502
    _cache_clear("pending_listings")
    _log_activity(s["name"], s["role"], s["phone"], "סימון בוצע (הסרת בטיפול)", lid)
    return jsonify({"ok": True})

# ── "נכס נולד" — נכסים חדשים עם חשיפה מושהית פר-סוכן ─────────────────────────────
# מקור נתונים לקריאה פר-מודול: sheets (ברירת מחדל) / supabase — feature flags
NEWBORN_SOURCE    = (os.environ.get("NEWBORN_SOURCE", "sheets") or "sheets").strip().lower()
CALLS_SOURCE      = (os.environ.get("CALLS_SOURCE", "sheets") or "sheets").strip().lower()
SIGNATURES_SOURCE = (os.environ.get("SIGNATURES_SOURCE", "sheets") or "sheets").strip().lower()
BUYERS_SOURCE     = (os.environ.get("BUYERS_SOURCE", "sheets") or "sheets").strip().lower()
# כתיבות קונים (23/08): supabase = ישירות (הגיליון קפא; הקונים מוזנים רק מהאפליקציה);
# sheets = המסלול הישן דרך Apps Script — rollback במשתנה סביבה אחד.
BUYERS_WRITE      = (os.environ.get("BUYERS_WRITE", "supabase") or "supabase").strip().lower()
# "הקטנים" (24/08): activity + מי-פנה ישירות ל-Supabase (בטוח — add-only, ה-reconcile לא
# מוחק אותם). hidecall ברירת מחדל sheets עד ש-sbBackfillHidden ינוטרל ב-Apps Script —
# אחרת ה-reconcile "מחייה" שיחה ששוחזרה מהסתרה; אז HIDECALL_WRITE=supabase.
ACTIVITY_WRITE    = (os.environ.get("ACTIVITY_WRITE", "supabase") or "supabase").strip().lower()
NBCONTACT_WRITE   = (os.environ.get("NBCONTACT_WRITE", "supabase") or "supabase").strip().lower()
# click2call דרך Make (10/09): הסנריו "קישור חיוג" מייצר קישור Maskyoo לחיוג מהקו הווירטואלי
# של הסוכן אל הלקוח. MAKE_API_TOKEN ריק = הפיצ'ר כבוי (הכפתור נופל ל-tel: כמו קודם).
MAKE_API_TOKEN    = (os.environ.get("MAKE_API_TOKEN", "") or "").strip()
MAKE_ZONE         = (os.environ.get("MAKE_ZONE", "eu1.make.com") or "eu1.make.com").strip()
MAKE_C2C_SCENARIO = (os.environ.get("MAKE_C2C_SCENARIO", "7321077") or "7321077").strip()
# פיילוט click2call: "all" = כולם; רשימת שמות מופרדת בפסיקים = רק הם; ריק = רק סוכנים שהוגדר
# להם "מספר וירטואלי" בניהול הצוות (הקונפיג, לא גיליון אנשי הקשר) — כך אייל מדליק לסוכן בלחיצה.
C2C_PILOT         = (os.environ.get("C2C_PILOT", "") or "").strip()
# איזו רגל מצלצלת ראשונה בקישור: destination (הלקוח, כמו בסנריו האח — אומת 10/09) / maskyoo (הסוכן).
C2C_FIRST_TARGET  = (os.environ.get("C2C_FIRST_TARGET", "destination") or "destination").strip()
# מייל סיכום 12:00 (Make → Gmail): GET /api/digest?k=<DIGEST_KEY>. ריק = כבוי.
DIGEST_KEY        = (os.environ.get("DIGEST_KEY", "") or "").strip()
# דוח יומי למשרד במייל (אייל 15/09): SMTP (Gmail app password) — ריק = לא נשלח אוטומטית (הדוח זמין ב-API).
REPORT_TO         = (os.environ.get("REPORT_TO", "eyalshmul@gmail.com") or "").strip()
REPORT_HOUR       = int((os.environ.get("REPORT_HOUR", "7") or "7").strip() or 7)
SMTP_HOST         = (os.environ.get("SMTP_HOST", "smtp.gmail.com") or "").strip()
SMTP_PORT         = int((os.environ.get("SMTP_PORT", "587") or "587").strip() or 587)
SMTP_USER         = (os.environ.get("SMTP_USER", "") or "").strip()
SMTP_PASS         = (os.environ.get("SMTP_PASS", "") or "").strip()
HIDECALL_WRITE    = (os.environ.get("HIDECALL_WRITE", "sheets") or "sheets").strip().lower()
EXCL_SOURCE       = (os.environ.get("EXCL_SOURCE", "sheets") or "sheets").strip().lower()
PROPS_SOURCE      = (os.environ.get("PROPS_SOURCE", "sheets") or "sheets").strip().lower()
CONFIG_SOURCE     = (os.environ.get("CONFIG_SOURCE", "sheets") or "sheets").strip().lower()
try:
    import supabase_db as _sbdb
except Exception:
    _sbdb = None

NEWBORN_SHEET_TAB   = os.environ.get("NEWBORN_SHEET_TAB", "נכס נולד")
# השהיות נכס נולד הוסרו (אייל 30/09 — "לכולם הנכסים מגיעים במיידי"; מנגנון כבוי מ-09/07, נמחק 27/10).
NEWBORN_WINDOW_DAYS   = int(os.environ.get("NEWBORN_WINDOW_DAYS", "400") or 400)


def _src_ttl(flag, sheets_ttl, sb_ttl):
    """TTL דינמי למטמון: קצר כשהמקור הוא Supabase (קריאה זולה ומהירה — מידע טרי),
    ארוך כשהמקור הוא Sheets (קריאה יקרה — שומרים על העומס הנמוך הקיים)."""
    return sb_ttl if (flag == "supabase" and _sbdb and _sbdb.enabled()) else sheets_ttl

def fetch_newborn():
    c = _cache_get("newborn_rows", _src_ttl(NEWBORN_SOURCE, 300, 90))
    if c is not None: return c
    with _sf_lock("newborn_rows"):
        c = _cache_get("newborn_rows", _src_ttl(NEWBORN_SOURCE, 300, 90))
        if c is not None: return c
        rows, rent = None, []
        if NEWBORN_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
            try:
                # 27/10: קריאה אחת לשני הפידים — מכירה (לכולם) והשכרה (רק לסוכנים שהודלקו בניהול)
                allr = _sbdb.fetch_newborn_rows(include_rent=True)
                rows = [r for r in allr if not _nb_is_rent(r)]
                rent = [r for r in allr if _nb_is_rent(r)]
            except Exception as _sbe:
                log.error(f"supabase newborn read failed — falling back to sheets: {_sbe}")
                rows = None
        if rows is None:
            j = _buyers_apps_post("listnewborn", {})
            rows = (j.get("rows", []) or []) if (j and j.get("ok")) else []
        if rows:   # תשובה ריקה = כמעט תמיד תקלה זמנית — לא לקבע אותה במטמון ל-5 דקות
            _cache_put("newborn_rows", rows)
            _cache_put("newborn_rent", rent)
        return rows

def _nb_is_rent(r):
    return "שכר" in str((r or {}).get("סוג עסקה") or "")

def fetch_newborn_rent():
    """השכרות נכס נולד (אותה קריאה של fetch_newborn — נשמרות יחד במטמון)."""
    c = _cache_get("newborn_rent", _src_ttl(NEWBORN_SOURCE, 300, 90))
    if c is not None:
        return c
    fetch_newborn()
    return _cache_get("newborn_rent", 10 ** 9) or []

def _nb_rent_allowed(name, phone):
    """השכרות בנכס נולד — בעל המשרד תמיד; אחרים רק כשהודלק להם בניהול (newbornRent, 27/10)."""
    try:
        if _is_dev(phone or ""):
            return True
    except Exception:
        pass
    ck = _canon_key(name or "")
    if not ck:
        return False
    for ag in (_load_config().get("agents") or []):
        if not ag.get("newbornRent"):
            continue
        if any(_canon_key(x) == ck for x in [ag.get("name", "")] + list(ag.get("aliases") or [])):
            return True
    return False

def _nb_key(r):
    """מפתח יציב לזיהוי נכס נולד (למעקב פניות)."""
    pid = (r.get("מזהה", "") or "").strip()
    if pid: return "id:" + pid
    link = (r.get("קישור", "") or "").strip()
    if link: return "ln:" + link
    addr = (r.get("רחוב1", "") or r.get("רחוב", "") or "").strip()
    return "ad:" + addr + "|" + (r.get("נוצר בתאריך", "") or "").strip()

def _fetch_newborn_contacts():
    c = _cache_get("newborn_contacts", _src_ttl(NEWBORN_SOURCE, 150, 15))
    if c is not None: return c
    if NEWBORN_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
        try:
            d = _sbdb.fetch_newborn_contacts()
            if d:
                _cache_put("newborn_contacts", d)
            return d
        except Exception as _sbe:
            log.error(f"supabase newborn contacts read failed — falling back to sheets: {_sbe}")
    j = _buyers_apps_post("listnewborncontacts", {})
    rows = (j.get("rows", []) or []) if (j and j.get("ok")) else []
    d = {}
    for r in rows:
        k = (r.get("key", "") or r.get("מפתח", "") or "").strip()
        ag = (r.get("agent", "") or r.get("סוכן", "") or "").strip()
        if not k: continue
        d.setdefault(k, [])
        if ag and ag not in d[k]: d[k].append(ag)
    if d:   # תשובה ריקה = כנראה תקלה זמנית — לא לקבע במטמון
        _cache_put("newborn_contacts", d)
    return d

# ── סטטוס טיפול לכל נכס נולד (פגישה/פולואפ/לא מעוניין) — נשמר בקונפיג ──
_NB_STATUS_LABELS = {
    "meeting": "נקבעה פגישה", "followup": "פולו-אפ",
    "not_interested": "לא מעוניין",
}
def _nb_statuses():
    """{key: {status,date,agent,ts}} מהקונפיג."""
    m = _load_config().get("nbStatus")
    return m if isinstance(m, dict) else {}

def _nb_notes():
    """הערות משותפות לכל נכס נולד — {key: [{name,text,by,ts}]}. כל המשתמשים רואים את ההערות של כולם."""
    m = _load_config().get("nbNotes")
    return m if isinstance(m, dict) else {}

def _nb_notes_for(key, me9="", is_mgr=False):
    """רשימת הערות משותפות לנכס לפי key (ממוין מהישן לחדש).
    me9/is_mgr קובעים את הדגל mine (האם המשתמש רשאי למחוק את ההערה)."""
    lst = _nb_notes().get(key)
    if not isinstance(lst, list): return []
    out = [{"name": x.get("name", ""), "text": x.get("text", ""), "ts": x.get("ts", 0),
            "mine": bool(is_mgr or (me9 and x.get("by") == me9))}
           for x in lst if isinstance(x, dict) and (x.get("text") or "").strip()]
    out.sort(key=lambda x: x.get("ts", 0))
    return out

def _nb_owner_notes(row):
    """[OWNER-NOTE 05/11] הערות בעל הנכס = טקסט המודעה בלי שורת הפרטים ('דירה · 4 חד' · 110 מ"ר.').
    אייל: 'שכל הערות פגישה מנכס נולד יכנסו אוטו לתוך הערה באפי'. בלי שורה — ''."""
    dsc = str((row or {}).get("תיאור נכס", "") or "").strip()
    m = re.match(r"^([^.\n]*·[^.\n]*)(?:\.\s*|\n|$)(.*)$", dsc, re.S)
    return (m.group(2).strip() if m else dsc)[:1000]


def _nb_meet_info(row):
    """[MEETS-SPLIT 09/12 אייל] פרטי הנכס לכרטיס ביומן ופולו-אפ, משורת נכס נולד (בלי תמונה):
    facts = שורת הפרטים מהמודעה ('דירה · 4 חד' · 110 מ"ר'), onotes = שאר טקסט המודעה, link = המודעה, price."""
    row = row or {}
    dsc = str(row.get("תיאור נכס", "") or "").strip()
    m = re.match(r"^([^.\n]*·[^.\n]*)(?:\.\s*|\n|$)(.*)$", dsc, re.S)
    facts = " · ".join(x.strip() for x in m.group(1).split("·") if x.strip()) if m else ""
    link = str(row.get("קישור", "") or "").strip()
    return {"link": link if link.startswith(("http://", "https://")) else "",
            "price": _newborn_price(row.get("מחיר", "")) if row.get("מחיר") else "",
            "facts": facts, "onotes": _nb_owner_notes(row) if dsc else ""}


def _nb_cal_text(rec, row):
    """[20/10 אייל: 'שהפגישות ליומן מאפי יגיעו כמו מנדלן וואן'] → (כותרת, תיאור, מיקום).
    כותרת 'פגישה עם בעל נכס - <שם>'; המיקום = כתובת מלאה (נפתחת במפות); בתיאור: שורת הנכס
    (סוג/חדרים/מ"ר/קומה, כתובת, עיר, מחיר), טלפון, הערת הסוכן, והערות בעל הנכס (טקסט המודעה).
    row = שורת נכס נולד (או None כשלא נמצאה)."""
    row = row or {}
    st, owner = rec.get("status"), str(rec.get("owner", "") or "").strip()
    base = "פגישה עם בעל נכס" if st == "meeting" else "פולו-אפ לבעל נכס" if st == "followup" else "בעל נכס"
    summary = base + (" - " + owner if owner else "")
    addr = str(rec.get("addr", "") or "").strip()
    city = str(row.get("עיר", "") or "").strip()
    nb = str(row.get("שכונה", "") or "").strip()
    has = lambda part: part and part.replace("קריית", "קרית") in addr.replace("קריית", "קרית")
    loc = ", ".join([x for x in [addr, nb if not has(nb) else "", city if not has(city) else ""] if x])
    dsc = str(row.get("תיאור נכס", "") or "").strip()
    head, notes = "", dsc
    m = re.match(r"^([^.\n]*·[^.\n]*)(?:\.\s*|\n|$)(.*)$", dsc, re.S)   # 'דירה · 4 חד' · 110 מ"ר. טקסט'
    if m:
        head, notes = ", ".join(x.strip() for x in m.group(1).split("·") if x.strip()), m.group(2).strip()
    kind = "להשכרה" if "השכר" in str(row.get("סוג עסקה", "") or "") else "למכירה"
    price = _newborn_price(rec.get("price") or row.get("מחיר", ""))
    first = ", ".join([x for x in [head, addr, city if not has(city) else ""] if x])
    lines = [kind + ": " + first + ((" " + price) if price else "")]
    if rec.get("ophone"):
        lines.append("טלפון: " + str(rec["ophone"]))
    _lk = str(row.get("קישור", "") or "").strip()
    if _lk.startswith(("http://", "https://")):   # [MEETS-SPLIT 09/12 אייל] 'שיהיה קישור לנכס בתוך היומן של גוגל'
        lines.append("קישור לנכס: " + _lk)
    if rec.get("note") and str(rec["note"]).strip() != notes[:1000].strip():
        lines.append("הערה: " + str(rec["note"]))
    if notes:
        lines += ["", "הערות בעל הנכס:", notes]
    return summary, "\n".join(lines), (loc or addr)


def _nb_cal_row(key):
    """שורת נכס נולד לפי המפתח (מהמטמון הקיים) — לפרטי האירוע ביומן; לא נמצא → None."""
    try:
        for r in list(fetch_newborn() or []) + list(fetch_newborn_rent() or []):
            if _nb_key(r) == key:
                return r
    except Exception:
        pass
    return None


def _nb_cal_create(rec, date, organizer_email):
    """יוצר אירועי יומן לפגישה/פולואפ לפי הרשומה והתאריך — ביומן הקובע + הסוכן. מחזיר [{email,id}]."""
    summary, desc, location = _nb_cal_text(rec, _nb_cal_row(rec.get("pkey", "")))
    color = "11" if rec.get("status") == "meeting" else None   # פגישה — אדום כמו בנדל"ן וואן
    start_iso = date; end_iso = None
    if "T" in date:
        if len(date) == 16: start_iso = date + ":00"
        try:
            from datetime import datetime as _dtm, timedelta as _td
            end_iso = (_dtm.fromisoformat(start_iso) + _td(hours=1)).isoformat()
        except Exception:
            end_iso = None
    nm = rec.get("agent", "")
    _ps = list(_phones_for_name(nm))
    _agent_g = _gauth_email_for_phones(_ps)
    _agent_mail = _agent_g or _agent_email_for(nm, _ps[0] if _ps else "")
    targets = []
    if organizer_email: targets.append(organizer_email)
    if _agent_g and all(_agent_g.lower() != e.lower() for e in targets):
        targets.append(_agent_g)
    invite = [_agent_mail] if (not _agent_g and _agent_mail and organizer_email and _agent_mail.lower() != organizer_email.lower()) else []
    cal = []
    for em in targets:
        atts = invite if em == organizer_email else []
        eid = gcal_create_event(em, summary, desc, start_iso, end_iso, location=location,
                                attendees=atts, send_updates=("all" if atts else "none"), color_id=color)
        if eid: cal.append({"email": em, "id": eid})
    return cal

def _newborn_created_epoch(r):
    # 26/09 (אייל): 'נראה לראשונה' (הפתיחה אצלנו/בגיליון הסורק, לא משתנה) גובר על 'נוצר בתאריך'
    # (modified של יד2 — מתעדכן בכל עריכת מודעה ומקפיץ מודעה ישנה ל"חדש"). שורות ישנות בלי השדה — כמו קודם.
    raw = (r.get("נראה לראשונה", "") or r.get("נוצר בתאריך", "") or r.get("תאריך יצירה", "") or "").strip()
    if not raw:
        return 0
    raw = raw.replace("-", "/").split(",")[0].strip()
    import datetime as _dt
    from zoneinfo import ZoneInfo as _ZIL
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y", "%d.%m.%Y %H:%M", "%d.%m.%Y",
                "%Y/%m/%d %H:%M", "%Y/%m/%d", "%d/%m/%y %H:%M", "%d/%m/%y"):
        try:
            # 🐞 05/10 (אייל: "קיבלתי פוש והנכס לא נמצא"): הזמנים נשמרים בשעון ישראל בלי אזור-זמן,
            # והשרת (Render, UTC) קרא אותם כ-UTC → נכס חדש נראה "3 שעות בעתיד" (2 בחורף), נחשב
            # לא-נחשף ונעלם מהמסך עד אז, בזמן שהפוש כבר יצא. קוראים אותם כשעון ישראל.
            return _dt.datetime.strptime(raw, fmt).replace(tzinfo=_ZIL("Asia/Jerusalem")).timestamp()
        except Exception:
            pass
    try:
        return _prop_epoch(r) or 0
    except Exception:
        return 0

def _detect_city(addr):
    """זיהוי עיר מתוך כתובת חופשית (לפילוח 'נכס נולד' לפי ערים)."""
    a = str(addr or "")
    if "ביאליק" in a: return "קרית ביאליק"
    if "מוצקין" in a: return "קרית מוצקין"
    if "אתא" in a: return "קרית אתא"
    if "חיים" in a or "חיפה" in a: return "חיפה"
    if "קרית ים" in a or "קריית ים" in a: return "קרית ים"
    return "אחר"

def _newborn_price(p):
    p = str(p or "").strip()
    if not p:
        return ""
    try:
        n = int(round(float(p.replace(",", "").replace("₪", "").strip())))
        return f"{n:,} ₪"
    except Exception:
        return p

# ── 🗺️ MAP: geocoding (חינם, OSM) + cache לפי כתובת + endpoint ──────────────
import datetime as _dt, threading as _th, json as _j2, os as _os2
_MAP_CITIES=["קרית ביאליק","קריית ביאליק","קרית מוצקין","קריית מוצקין","קרית ים","קריית ים",
 "קרית אתא","קריית אתא","קרית חיים","קריית חיים","קרית טבעון","טירת כרמל","נשר","חיפה","נהריה","עכו","אפק"]
def _mnc(c): return (c or "").replace("קריית","קרית").strip()
def _mkey(s):
    s=re.sub(r'["״\'`.,]',' ',s or '').replace("קריית","קרית")
    return re.sub(r'\s+',' ',s).strip().lower()
def _mcoop(s):
    """שדה 'street' מבולגן (רחוב+מספר+קומה+שכונה+עיר) → (רחוב+מספר, עיר)."""
    s=(s or "").strip(); city=""
    for c in sorted(_MAP_CITIES,key=len,reverse=True):
        if c in s: city=_mnc(c); break
    sp=re.split(r'קומה',s)[0].strip()
    if not re.search(r'קומה',s):
        for c in _MAP_CITIES: sp=sp.replace(c,"")
    sp=re.sub(r'\bדירת?\b|\d+\s*מ["״]ר','',sp)
    return re.sub(r'\s+',' ',sp).strip(' ,'),city
def _mdate(s):
    s=(s or "").strip().replace("T"," ").replace("Z"," ").strip()  # תומך גם ב-ISO: 2026-06-07T03:04:15Z
    tok=s.split()[0] if s.split() else ""
    for f in ("%d/%m/%Y","%d/%m/%y","%Y-%m-%d","%d.%m.%Y"):
        try: return _dt.datetime.strptime(tok,f).date()
        except: pass
    return None
def _mnb(v): v=str(v or "").strip(); return "" if v in ("","-","—") else v
_MBB=(29.4,33.45,34.2,35.95)  # כל ישראל — מציג את כל הנכסים, מסנן רק טעויות גאוקוד מחוץ למדינה
# cache: נטען מ-map-geocache.json אם קיים (seed אופציונלי שמזרז), אחרת ריק ובונה את עצמו.
_MGEO_PATH=_os2.path.join(_os2.environ.get("MAP_CACHE_DIR","") or _os2.path.dirname(__file__),"map-geocache.json")  # MAP_CACHE_DIR=דיסק קבוע ב-Render → שורד פריסות
_GKEY=_os2.environ.get("GOOGLE_GEOCODE_KEY","")  # אם מוגדר → Google Geocoding (דיוק בניין); אחרת Nominatim/OSM
_GSRC="google" if _GKEY else "osm"
try:
    _raw=_j2.load(open(_MGEO_PATH,encoding="utf-8"))
    _mgeo=({k:v for k,v in _raw.items() if v and k!="__src__"} if _raw.get("__src__")==_GSRC else {})  # החליפו מקור גאוקוד → בונים מחדש
except Exception: _mgeo={}
_mq=[]; _mbusy=[False]; _mlock=_th.Lock(); _mtried=set()  # כתובות שנכשלו בריצה הנוכחית — לא לנסות שוב עד הפעלה הבאה (retry אחרי deploy)
def _mworker():
    while True:
        with _mlock:
            if not _mq: _mbusy[0]=False; return
            addr=_mq.pop(0)
        k=_mkey(addr); res=None
        try:
            if _GKEY:   # Google — דיוק ברמת בניין
                r=requests.get("https://maps.googleapis.com/maps/api/geocode/json",
                    params={"address":addr+", ישראל","key":_GKEY,"region":"il","language":"he"},timeout=15)
                j=r.json()
                if j.get("status")=="OK" and j.get("results"):
                    loc=j["results"][0]["geometry"]["location"]; res=[float(loc["lat"]),float(loc["lng"])]
            else:
                r=requests.get("https://nominatim.openstreetmap.org/search",
                    params={"q":addr+", ישראל","format":"json","limit":1,"countrycodes":"il"},
                    headers={"User-Agent":"remax-family-map/1.0"},timeout=15)
                d=r.json(); res=[float(d[0]["lat"]),float(d[0]["lon"])] if d else None
        except Exception: res=None
        with _mlock:
            if res:
                _mgeo[k]=res
                try: _j2.dump(dict(_mgeo,__src__=_GSRC),open(_MGEO_PATH,"w",encoding="utf-8"))
                except Exception: pass
            else:
                _mtried.add(k)  # נכשל — לא נשמר לדיסק; יְנוסה שוב בהפעלה הבאה
        time.sleep(0.12 if _GKEY else 1.1)  # Google מהיר (3000/min); Nominatim צריך ~1.1s
def _mlookup(addr):
    k=_mkey(addr)
    if k in _mgeo: return _mgeo[k]
    with _mlock:
        if k in _mtried: return None  # כבר נוסה ונכשל בריצה הזו — לא להציף את התור
        if addr not in _mq: _mq.append(addr)
        if not _mbusy[0]: _mbusy[0]=True; _th.Thread(target=_mworker,daemon=True).start()
    return None  # יופיע בטעינה הבאה אחרי שיגאוקד ברקע
@app.route("/api/map/properties",methods=["GET"])
def api_map_properties():
    s=_web_auth()
    if not s: return jsonify({"ok":False,"auth":False}),401
    c=_cache_get("map_props",120)
    if c is not None: return jsonify({"ok":True,"items":c})
    cut=_dt.date.today()-_dt.timedelta(days=92); out=[]
    for r in fetch_sheet_rows():  # נכסי משרד — כל הנכסים (ללא סינון תאריך)
        city=_mnb(r.get("עיר / ישוב","")); street=_mnb(r.get("כתובת","")); house=_mnb(r.get("מספר בית",""))
        if not(city and street): continue
        ll=_mlookup(f"{street} {house}, {city}".strip())
        if ll and _MBB[0]<=ll[0]<=_MBB[1] and _MBB[2]<=ll[1]<=_MBB[3]:
            out.append({"t":"office","a":f"{street} {house}".strip(),"c":city,"p":_mnb(r.get("מחיר","")),
                "r":_mnb(r.get("חדרים","")),"z":_mnb(r.get('מ"ר',"") or r.get("מ״ר","")),"fl":_mnb(r.get("קומה","")),
                "g":_mnb(r.get("סוכן 1","")),"l":_mnb(r.get("קישור","")),"d":(r.get("_desc_ae","") or "").strip(),"lat":round(ll[0],5),"lng":round(ll[1],5)})
    for r in fetch_external_exclusives():  # שת"פ — כל הנכסים (ללא סינון תאריך)
        raw=_mnb(r.get("street",""))
        if not raw: continue
        sp,city=_mcoop(raw); ll=_mlookup(f"{sp}, {city}" if city else sp)
        if ll and _MBB[0]<=ll[0]<=_MBB[1] and _MBB[2]<=ll[1]<=_MBB[3]:
            out.append({"t":"coop","a":sp,"c":city,"p":_mnb(r.get("price","")),"r":"",
                "g":_mnb(r.get("office","")),"l":_mnb(r.get("link","")),"d":(r.get("desti","") or r.get("dest","") or "").strip(),"lat":round(ll[0],5),"lng":round(ll[1],5)})
    _cache_put("map_props",out)
    return jsonify({"ok":True,"items":out})

def _addr_tokens(*parts):
    """מנרמל כתובת לאסימונים: (מספרים, מילות רחוב/עיר משמעותיות) — לצורך הצלבה.
    10/09: קריית→קרית; "קומה N"/"דירה N"/"מתוך N" מוסרים לפני הטוקניזציה — אחרת מספר
    הקומה נתפס כמספר בית ("אהוד מנור 4 קומה 13" התאים ל"אהוד מנור 13")."""
    t = " ".join(str(p or "") for p in parts).replace("קריית", "קרית")
    t = re.sub(r"(?:קומה|דירה|מתוך)\s*-?\d+", " ", t)
    t = re.sub(r"[^0-9֐-׿ ]", " ", t)
    _noise = {"רחוב", "רח", "שדרות", "שד", "דרך", "סמטה", "ככר", "כיכר", "דירה", "בית", "קומה"}
    toks = [w for w in t.split() if w]
    nums = set(w for w in toks if w.isdigit())
    words = set(w for w in toks if (not w.isdigit()) and len(w) >= 2 and w not in _noise)
    return nums, words

def _famexcl_price(p):
    """מחיר לנתון מספרי להשוואת famexcl — None כשאין/לא מספר סביר."""
    d = re.sub(r"[^\d]", "", str(p or ""))
    if not d:
        return None
    try:
        n = int(d)
        return n if n >= 10000 else None   # ערכים זעירים = לא מחיר נכס
    except Exception:
        return None

def _famexcl_floor(v):
    """קומה לערך מספרי (0=קרקע תקין) — None כשאין נתון."""
    m = re.search(r"-?\d+", str(v or ""))
    return int(m.group(0)) if m else None

def _y2_excl_flag(v):
    """דגל 'בלעדי' של מודעת יד2 (מהסורק: 1/0, לפעמים 1.0/true) → True/False; ריק/לא ידוע → None."""
    t = str(v or "").strip().lower()
    if not t:
        return None
    if t in ("1", "1.0", "true", "yes", "כן", "בלעדי", "בלעדיות"):
        return True
    if t in ("0", "0.0", "false", "no", "לא", "רגיל"):
        return False
    return None

def _famexcl_rooms(v):
    """חדרים ("4", "6.5", "5 חד'", "דירה, 4 חדרים") → float; None כשאין."""
    m = re.search(r"(\d+(?:\.\d)?)\s*(?:חד|$)", str(v or "").strip())
    try:
        return float(m.group(1)) if m else None
    except Exception:
        return None

def _famexcl_sqm(v):
    """מ"ר ("162", '162 מ"ר', "… 120 מ\"ר …") → int; None כשאין."""
    t = str(v or "")
    m = re.search(r"(\d{2,4})\s*מ[\"״]ר", t) or (re.match(r"^\s*(\d{2,4})\s*$", t))
    return int(m.group(1)) if m else None

def _famexcl_floor_txt(v):
    """קומה מתוך תיאור ("קומה 3 מתוך 4") → int; None כשאין."""
    m = re.search(r"קומה\s*(-?\d+)", str(v or ""))
    return int(m.group(1)) if m else None

def _famexcl_top_txt(v):
    """קומות בבניין מתוך תיאור ("קומה 5/10", "קומה 3 מתוך 8") → int; None כשאין."""
    m = re.search(r"קומה\s*-?\d+\s*(?:/|מתוך)\s*(\d+)", str(v or ""))
    return int(m.group(1)) if m else None

def _nb_clean(v):
    """ערך שורת נכס נולד — '-'/'—'/ריק → ''."""
    v = str(v or "").strip()
    return "" if v in ("-", "—", "") else v

def _nb_delisted_days(v, today=None):
    """[NB-GONE 09/12] כמה ימים עברו מאז שהמודעה ירדה מפרסום (delisted_at: 'DD/MM/YYYY HH:MM' או ISO).
    לא מפוענח → None."""
    import datetime as _dtg
    s = str(v or "").strip()
    if not s:
        return None
    d = None
    try:
        m = re.match(r"(\d{1,2})[/.](\d{1,2})[/.](\d{4})", s)
        if m:
            d = _dtg.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        else:
            m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
            if m:
                d = _dtg.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        d = None
    if d is None:
        return None
    if today is None:
        try:
            from zoneinfo import ZoneInfo
            today = _dtg.datetime.now(ZoneInfo("Asia/Jerusalem")).date()
        except Exception:
            today = _dtg.date.today()
    return max(0, (today - d).days)

def _nb_as_office_row(r):
    """[NB-SEARCH 30/09] שורת נכס נולד → מבנה שורת משרד, כדי ש-score_match ינקד אותה כמו נכס משרד.
    חדרים/מ"ר/קומה: מהשדה אם יש, אחרת מהתיאור ('דירה · 4 חד' · 100 מ"ר · קומה 2')."""
    desc = _nb_clean(r.get("תיאור נכס", ""))
    _ro, _sq, _fl = _famexcl_rooms(desc), _famexcl_sqm(desc), _famexcl_floor_txt(desc)
    rooms = _nb_clean(r.get("חדרים", "")) or (("%g" % _ro) if _ro is not None else "")
    sqm = _nb_clean(r.get('מ"ר', "")) or (str(_sq) if _sq is not None else "")
    floor = _nb_clean(r.get("קומה", "")) or (str(_fl) if _fl is not None else "")
    ptype = desc.split(" · ", 1)[0].strip() if " · " in desc else ""
    return {"סוג עסקה": "מכירה",   # נכס נולד = מכירה בלבד (31/08)
            "עיר / ישוב": _nb_clean(r.get("עיר", "") or r.get("עיר / ישוב", "")),
            "שכונה": _nb_clean(r.get("שכונה", "")),
            "כתובת": _nb_clean(r.get("רחוב1", "") or r.get("רחוב", "")), "מספר בית": "",
            "חדרים": rooms, 'מ"ר': sqm, "קומה": floor, "מחיר": _nb_clean(r.get("מחיר", "")),
            "סוג נכס": ptype, "תיאור": desc,
            "תגיות": _nb_clean(r.get("תגיות", ""))}   # 28/10: מאפיינים מדף המודעה (סורק v14.5)

def nb_meet_index(statuses, canon=None):
    """[NB-MEET 15/11] {מפתח נכס: [{date, agent, ak}]} — פגישות שתואמו (לא 'בוצע') מכל הסוכנים.
    אייל: 'על נכסים שתואמו פגישות שיופיע מתחת לפנו מועד הפגישה, ולמתאמות למי תואם'."""
    out = {}
    for sk, v in (statuses or {}).items():
        if not isinstance(v, dict) or v.get("status") != "meeting" or v.get("done"):
            continue
        k = str(v.get("pkey") or (str(sk).split("::", 1)[1] if "::" in str(sk) else "") or "")
        if not k or k.startswith("manual:"):
            continue
        ak = str(sk).split("::", 1)[0] if "::" in str(sk) else ((canon or (lambda x: x))(v.get("agent", "")))
        out.setdefault(k, []).append({"date": str(v.get("date", "") or ""), "agent": str(v.get("agent", "") or ""), "ak": ak,
                                      "by": str(v.get("by", "") or ""), "by9": re.sub(r"\D", "", str(v.get("by_phone", "") or ""))[-9:]})
    for lst in out.values():
        lst.sort(key=lambda x: x["date"])
    return out

def nb_meet_visible(m, mgr):
    """mgr = True (מנהל — הכל) או {'keys','phones','me'} של מתאמת: פגישה שהיא תיאמה או של סוכן שלה."""
    if mgr is True:
        return True
    if not isinstance(mgr, dict):
        return False
    if m.get("by9") and m["by9"] in mgr.get("phones9", ()):
        return True
    if m.get("by") and _canon_key(m["by"]) in mgr.get("me", ()):
        return True
    return m.get("ak") in mgr.get("keys", ())

def _nb_meet_scope(s):
    """[NB-MEET 15/11] היקף הפגישות שמוצגות בכרטיס נכס נולד: None (סוכן) / True (מנהל) / dict (מתאמת)."""
    if _is_dev(s.get("phone", "")):
        return True
    coord = s.get("role") == "coordinator" or bool(s.get("agents") or s.get("agent_names"))
    if not coord:
        return True if s.get("role") == "admin" else None
    try:
        keys, _ph, _m = _scope_keys_phones("coordinator", s.get("name", ""), set(), s.get("agents"), s.get("agent_names"))
    except Exception:
        keys = set()
    me = {_canon_key(x) for x in (s.get("name", ""), _display_name_for(s.get("name", ""), s.get("phone", ""))) if x and x not in ("מנהל", "סוכן")}
    return {"keys": set(keys) | me, "me": me, "phones9": {_last9(s.get("phone", ""))} - {""}}

def _nb_meets_ctx(ctx):
    if "_meets" not in ctx:
        try:
            ctx["_meets"] = nb_meet_index(ctx.get("statuses") or {}, _canon_key)
        except Exception:
            ctx["_meets"] = {}
    return ctx["_meets"]

def _nb_row_out(r, ad, city, addr, owner, lister, dropped, ctx):
    """[NB-SEARCH 30/09] כרטיס נכס נולד לקליינט — משותף ל-/api/newborn ול-/api/search/newborn.
    ctx: contacts, statuses, fam_list, pd_map, eff_name, phone9, notes_admin."""
    _k = _nb_key(r)
    _vstat = ctx["statuses"].get(_canon_key(ctx["eff_name"]) + "::" + _k)
    ophone = _nb_clean(r.get("טלפון בעל הנכס-", "") or r.get("טלפון בעל הנכס", ""))
    _fl = _famexcl_floor(r.get("קומה", ""))
    if _fl is None:   # שורות ישנות בלי שדה קומה — מהתיאור ("קומה N")
        _m_fl = re.search(r"קומה\s*(-?\d+)", str(r.get("תיאור נכס", "") or ""))
        _fl = int(_m_fl.group(1)) if _m_fl else None
    _dsc = str(r.get("תיאור נכס", "") or "")
    _top = _famexcl_floor(r.get("קומות בבניין", ""))
    if _top is None:
        _top = _famexcl_top_txt(_dsc)
    _famv = _is_famexcl(addr, city, ctx["fam_list"], _famexcl_price(r.get("מחיר", "")), _fl,
                        _famexcl_rooms(_dsc), _famexcl_sqm(_dsc), _top)   # שם הסוכן שבבלעדיות / '' / None
    return {
        # [SWR-2] "released"/"own" הוסרו — אף מסך לא קורא אותם (נסרק 24/08)
        "key": _k,
        "rent": _nb_is_rent(r),   # 27/10: השכרה (רק בפיד ההשכרות)
        "contacted": ctx["contacts"].get(_k, []),
        "city": city,
        "address": addr,
        "desc": _nb_clean(r.get("תיאור נכס", "")),
        # 28/10: מעלית / ממ"ד / מרפסת — מהתגיות (סורק v14.5) או מהתיאור, כמו בכרטיסי המשרד
        "feats": _row_feats({"תגיות": _nb_clean(r.get("תגיות", "")), "תיאור": _dsc}),
        "price": _newborn_price(r.get("מחיר", "")),
        "notes": _nb_clean(r.get("הערות חדש", ""))[:160],
        "owner": owner,
        "phone": _fmt_vphone(ophone),
        "wa": _wa_phone(ophone),
        "agent": lister,
        "link": _nb_clean(r.get("קישור", "")),
        "image": (lambda _u: _u if _u.startswith("http") else "")(_nb_clean(r.get("תמונה", ""))),   # 26/11: סורק v15.9
        "date": _nb_clean(r.get("נראה לראשונה", "") or r.get("נוצר בתאריך", "") or r.get("תאריך יצירה", "")),   # 26/09: נראה לראשונה
        "stat": _vstat or None,
        # [NB-MEET 15/11] פגישות של סוכנים אחרים על הנכס (שלי — כבר בשורת הסטטוס)
        # 15/11 (אייל): סוכן רגיל לא רואה פגישות של סוכנים אחרים — רק מנהל/מתאמת
        # 15/11 (אייל): מתאמת — רק פגישות שהיא תיאמה או של הסוכנים שלה; מנהל — הכל
        "meets": ([{"date": m["date"], "agent": m["agent"]} for m in _nb_meets_ctx(ctx).get(_k, [])
                   if m["ak"] != _canon_key(ctx["eff_name"]) and nb_meet_visible(m, ctx.get("mgr"))][:3]
                  if ctx.get("mgr") else []),
        "unotes": _nb_notes_for(_k, ctx["phone9"], ctx["notes_admin"]),
        "ageDays": ad,
        "delisted": _nb_clean(r.get("delisted_at", "")),   # ירד מיד2 — תווית; 24/09: המודעה נשארת (אייל)
        "delistedDays": _nb_delisted_days(r.get("delisted_at", "")),   # 09/12: 'ירד לפני N יום' + 3 חודשים בתגית
        "famexcl": (_famv is not None),
        "famexclAgent": (_famv or ""),
        "priceDropped": dropped,   # 24/09: תג ירידת מחיר בנכס נולד
        "priceOld": ctx["pd_map"].get(_nb_price_key(r), "") if dropped else "",
        "priceDropAt": (ctx.get("pd_ts") or {}).get(_nb_price_key(r), 0) if dropped else 0,   # 06/11: סדר בתגית 'ירידות מחיר'
    }

def _famexcl_addr_list():
    """כתובות שכבר בבלעדיות/טיפול RE/MAX Family — לסימון ב'נכס נולד', עם שם הסוכן.
    11/09 (אייל: "רק אם בטוח"): מקור יחיד — נכסי המשרד מיד2 (רחוב/בית/עיר בנפרד + מחיר/חדרים/
    מ"ר/קומה כמאמתים). חתימות בלעדיות הוסרו: אין להן מחיר/חדרים → אי-אפשר לאמת (יחזרו כשנשמור
    מחיר בהחתמה). אינדקס לפי מספר-בית: {house: [entry, ...]}; cache 300ש'."""
    c = _cache_get("famexcl_index", 300)
    if c is not None:
        return c
    idx = {}
    try:
        for r in fetch_sheet_rows():
            if (r.get("סטטוס", "") or "").strip() not in ("", "פעילה"):
                continue
            street = (r.get("כתובת", "") or r.get("רחוב1", "") or r.get("רחוב", "") or "").strip()
            house = (r.get("מספר בית", "") or r.get("מס בית", "") or r.get("מס' בית", "") or r.get("בית", "") or "").strip()
            city = (r.get("עיר / ישוב", "") or r.get("עיר", "") or "").strip()
            s_nums, s_words = _addr_tokens(street, house)
            c_nums, c_words = _addr_tokens(city)
            _m = re.search(r"\d+", street)
            hn = re.sub(r"\D", "", house) or (_m.group(0) if _m else "")
            if not hn or not s_words:
                continue
            ent = {"house": hn, "street": s_words, "city": c_words,
                   "agent": _canon_agent_name((r.get("סוכן 1", "") or "").strip()),
                   "price": _famexcl_price(r.get("מחיר", "")), "rooms": _famexcl_rooms(r.get("חדרים", "")),
                   "sqm": _famexcl_sqm(r.get('מ"ר', "") or r.get("מ״ר", "")), "floor": _famexcl_floor(r.get("קומה", ""))}
            if ent["floor"] is None:   # שורות יד2 של המשרד: הקומה לרוב רק בתיאור
                ent["floor"] = _famexcl_floor_txt(r.get("_desc_ae", "") or r.get("תיאור", ""))
            # 28/10: קומות בבניין ("קומה 5/10") — פוסל דירה אחרת באותה כתובת (ברוריה/אירנה, בגין 12)
            ent["top"] = _famexcl_top_txt(r.get("_desc_ae", "") or r.get("תיאור", ""))
            idx.setdefault(hn, []).append(ent)
    except Exception:
        pass
    _cache_put("famexcl_index", idx)
    return idx

def _is_famexcl(addr, city, fam_idx, price=None, floor=None, rooms=None, sqm=None, top=None):
    """שם הסוכן שבבלעדיות אם הנכס-הנולד הוא *בוודאות* נכס משרד שלנו, אחרת None.
    כלל (אייל 11/09): כתובת מדויקת — כל מילות הרחוב והעיר של נכס המשרד מופיעות בנכס-הנולד
    ומספר הבית הראשון זהה — **ולפחות אימות אחד** בין: מחיר ±5%, חדרים זהים, מ"ר ±10%, קומה זהה.
    נתון שקיים בשני הצדדים וסותר — פוסל. נתון חסר — לא מאמת ולא פוסל."""
    if not fam_idx:
        return None
    a = re.sub(r"(?:קומה|דירה|מתוך)\s*-?\d+", " ", str(addr or ""))
    nb_nums, nb_words = _addr_tokens(a, city)
    if not nb_nums or not nb_words:
        return None
    m = re.search(r"\d+", a.replace("קריית", "קרית"))
    house = m.group(0) if m else ""
    if not house:
        return None
    for e in fam_idx.get(house, ()):
        if not (e["street"] <= nb_words):
            continue
        if e["city"] and not (e["city"] <= nb_words):
            continue
        conf = 0
        if price is not None and e["price"] is not None:
            if abs(price - e["price"]) > 0.05 * max(price, e["price"]):
                continue
            conf += 1
        if rooms is not None and e["rooms"] is not None:
            if abs(rooms - e["rooms"]) > 0.01:
                continue
            conf += 1
        if sqm is not None and e["sqm"] is not None:
            if abs(sqm - e["sqm"]) > 0.10 * max(sqm, e["sqm"]):
                continue
            conf += 1
        if floor is not None and e["floor"] is not None:
            if floor != e["floor"]:
                continue
            conf += 1
        # 28/10: קומות בבניין שונות (יותר מקומה אחת — בעלים סופרים לפעמים בלי/עם קרקע) = דירה אחרת.
        # רק פוסל, לא מאמת (כל הדירות בבניין חולקות אותו מספר).
        if top is not None and e.get("top") is not None and abs(top - e["top"]) > 1:
            continue
        if conf >= 1:
            return e["agent"] or ""
    return None

_NB_RESULT_VER = [0]   # מעלים בכל שינוי (סטטוס/הערה/פנייה) כדי לבטל את מטמון התוצאה לכל הסקופים
# [05/11 זיכרון] התוצאות הישנות נשארו בזיכרון לתמיד (≈5MB כל אחת, 154 בבוקר = 510MB → OOM ב-2GB):
# העלאת גרסה מוחקת את כל ה-nbres, ושמירה גוזמת תוצאות שעברו את חלון המטמון (90ש׳ לכל היותר).
_NB_RES_MAX_AGE = 300
def _nb_drop_results(older_than=None):
    now = time.time()
    with _TTL_LOCK:
        for k in [k for k, e in _TTL_CACHE.items() if k.startswith("nbres:")
                  and (older_than is None or now - e[0] > older_than)]:
            _TTL_CACHE.pop(k, None)
def _nb_result_bump():
    _NB_RESULT_VER[0] += 1
    _nb_drop_results()
def _nb_cache_put(key, val):
    _nb_drop_results(_NB_RES_MAX_AGE)
    _cache_put(key, val)
_NB_BUCKETS = [(0, 30), (30, 60), (60, 90), (90, 120), (120, 150), (150, 180), (180, 10**9)]   # דליי ותק לפי חודשים — חייב להתאים ל-NB_AGE_BUCKETS בפרונט

def _nb_pin_result(k, s, eff_name, rent_ok):
    """[MEETS-SPLIT 09/12 אייל: 'לוקח המון זמן למצוא את התיק נכס'] /api/newborn?k= — רק המודעה הזו.
    עד היום 'תיק הנכס' מהיומן (וקישור מפוש) חיכה לכל הרשימה (~2MB) עד שהמודעה נמצאה. מחפש במכירה,
    ובהשכרה רק עם הרשאת השכרה; גם מודעה ישנה מחלון נכס נולד (הפגישה עליה עדיין קיימת)."""
    rows = list(fetch_newborn() or [])
    if rent_ok:
        rows += list(fetch_newborn_rent() or [])
    r = next((x for x in rows if _nb_key(x) == k), None)
    if not r:
        return {"ok": True, "results": [], "pin": k, "rentAllowed": rent_ok}
    created = _newborn_created_epoch(r) or time.time()
    ad = max(0, int((time.time() - created) / 86400))
    pd_map = _price_dropped_map()
    ctx = {"contacts": _fetch_newborn_contacts(), "statuses": _nb_statuses(), "fam_list": _famexcl_addr_list(),
           "pd_map": pd_map, "pd_ts": _price_drop_ts_map(), "eff_name": eff_name, "phone9": _last9(s.get("phone", "")),
           "notes_admin": (s["role"] == "admin" or _is_dev(s.get("phone", ""))), "mgr": _nb_meet_scope(s)}
    out = _nb_row_out(r, ad, _nb_clean(r.get("עיר", "") or r.get("עיר / ישוב", "")),
                      _nb_clean(r.get("רחוב1", "") or r.get("רחוב", "")), _nb_clean(r.get("שם בעל הנכס", "")),
                      _nb_clean(r.get("משתמש", "") or r.get("סוכן 1", "")), _nb_price_key(r) in pd_map, ctx)
    return {"ok": True, "results": [out], "pin": k, "rentAllowed": rent_ok}


@app.route("/api/newborn", methods=["GET", "POST"])
def api_newborn():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    try:
        as_name = ""
        if s["role"] in ("admin", "coordinator"):
            as_name = ((request.get_json(silent=True) or {}).get("as", "")
                       or request.args.get("as", "")).strip()
        eff_name = as_name or s.get("name", "")
        eff_norm = _norm_name(eff_name)
        q = (request.args.get("q", "") or ((request.get_json(silent=True) or {}).get("q", "")) or "").strip().lower()
        # סינון לפי ותק בפרסום (דלי נבחר) — נשלח מהפרונט
        def _intp(nm):
            try: return int(str(request.args.get(nm) or ((request.get_json(silent=True) or {}).get(nm)) or "").strip())
            except Exception: return None
        min_days = _intp("minDays"); max_days = _intp("maxDays")
        # [PERF-NB 30/09] limit: רק N הראשונים בסדר התצוגה (המסך מצייר אותם מיד, והרשימה המלאה ~2MB
        # נטענת אחריו ברקע; הבית צריך רק את המונה ואת החדשים של היום). הספירות תמיד על הכל.
        _lim = _intp("limit")
        _lim = _lim if (_lim and _lim > 0) else None
        # [PERF-3] etag: הקליינט שולח את טביעת-האצבע של התוצאה הקודמת; אם אין שינוי —
        # מוחזרת תשובה זעירה (unchanged) במקום מאות KB. חוסך דאטה/סוללה ברענון של כל דקה.
        _etag_in = (request.args.get("etag", "") or ((request.get_json(silent=True) or {}).get("etag", "")) or "").strip()
        # מטמון תוצאה לפי סקופ — פתיחה חוזרת של הטאב מיידית (מתבטל בכל שינוי דרך _NB_RESULT_VER)
        _deal = "rent" if (request.args.get("deal", "") or "").strip() == "rent" else ""
        _rent_ok = _nb_rent_allowed(eff_name, "" if as_name else s.get("phone", ""))
        if _deal and not _rent_ok:
            return jsonify({"ok": True, "count": 0, "results": [], "bucketCounts": [], "total": 0,
                            "rentAllowed": False, "deal": "rent"})
        _pin_k = (request.args.get("k", "") or "").strip()
        if _pin_k:   # [MEETS-SPLIT 09/12] 'תיק הנכס' — רק המודעה הזו, מיד
            return jsonify(_nb_pin_result(_pin_k, s, eff_name, _rent_ok))
        _nbkey = "nbres:%d:%s:%s:%s:%s:%s:%s:%s" % (_NB_RESULT_VER[0], _last9(s.get("phone", "")), as_name, q, min_days, max_days, _lim, _deal)
        _nbc = _cache_get(_nbkey, _src_ttl(NEWBORN_SOURCE, 90, 12))
        if _nbc is not None:
            if _etag_in and _etag_in == _nbc.get("etag"):
                return jsonify({"ok": True, "unchanged": True, "etag": _etag_in})
            return jsonify(_nbc)
        now = time.time()
        contacts = _fetch_newborn_contacts()
        nbstatuses = _nb_statuses()
        fam_list = _famexcl_addr_list()
        rows = [r for r in (fetch_newborn_rent() if _deal else fetch_newborn()) if _newborn_created_epoch(r)]
        rows.sort(key=_newborn_created_epoch, reverse=True)
        _scan_price_changes()                 # 24/09: ירידות מחיר גם בנכס נולד
        _pd_map = _price_dropped_map()
        _pd_ts = _price_drop_ts_map()
        _mid = _il_midnight_epoch()
        _nb_drops_today = 0   # [HOME-TILES 08/11] ריבוע 'ירידות מחיר · נכס נולד' בבית
        out = []
        _cand = []
        bucket_counts = [0] * len(_NB_BUCKETS)
        for r in rows:
            created = _newborn_created_epoch(r)
            age_f = (now - created) / 86400
            if age_f > NEWBORN_WINDOW_DAYS:   # ישנים מדי לא מציגים
                continue
            def _nb(v):
                v = str(v or "").strip()
                return "" if v in ("-", "—", "") else v
            lister = _nb(r.get("משתמש", "") or r.get("סוכן 1", ""))
            city = _nb(r.get("עיר", "") or r.get("עיר / ישוב", ""))
            _addr = _nb(r.get("רחוב1", "") or r.get("רחוב", ""))
            _owner = _nb(r.get("שם בעל הנכס", ""))
            if q:
                # חיפוש לפי רחוב, שכונה (שדה ייעודי או מהתיאור), עיר ובעל הנכס
                _hood = _nb(r.get("שכונה", "") or r.get("שכונה ", "") or r.get("שכונה/אזור", ""))
                _dsc = str(r.get("תיאור נכס", "") or "")
                if q not in (_addr + " " + _owner + " " + city + " " + _hood + " " + _dsc).lower():
                    continue
            ad = int(age_f)
            for _bi, (_lo, _hi) in enumerate(_NB_BUCKETS):   # ספירת דליים על *כל* הנכסים הנראים (לא רק 300)
                if _lo <= ad < _hi:
                    bucket_counts[_bi] += 1
                    break
            if not _nb(r.get("delisted_at", "")) and int(_pd_ts.get(_nb_price_key(r), 0) or 0) >= _mid:
                _nb_drops_today += 1
            if min_days is not None and max_days is not None and not (min_days <= ad < max_days):
                continue   # לא בדלי הוותק שנבחר
            if len(_cand) >= 5000:   # תקרת בטיחות גבוהה; כל הנכסים חוזרים בטעינה אחת לסינון חודשים בצד הלקוח
                continue
            # [PERF-NB 30/09] מעבר זול: רק מה שנדרש לסדר; השדות הכבדים (famexcl/פניות/הערות) — אחרי החיתוך
            _cand.append((r, ad, city, _addr, _owner, lister,
                          _nb_price_key(r) in _pd_map, bool(_nb(r.get("delisted_at", "")))))
        # 24/09 (אייל): חדשים (עד יומיים) → ירידות מחיר → השאר → ירד מפרסום; בתוך כל קבוצה מהחדש לישן
        _cand.sort(key=lambda c: _tier_new_drop_rest(c[1] <= 2, c[6], c[7]))
        _ctx = {"contacts": contacts, "statuses": nbstatuses, "fam_list": fam_list, "pd_map": _pd_map,
                "pd_ts": _pd_ts, "eff_name": eff_name, "phone9": _last9(s.get("phone", "")),
                "notes_admin": (s["role"] == "admin" or _is_dev(s.get("phone", ""))),
                "mgr": _nb_meet_scope(s)}
        for (r, ad, city, _addr, _owner, lister, _dropped, _dl) in (_cand[:_lim] if _lim else _cand):
            out.append(_nb_row_out(r, ad, city, _addr, _owner, lister, _dropped, _ctx))   # [NB-SEARCH 30/09] בונה משותף
        _res = {"ok": True, "count": len(_cand), "rentAllowed": _rent_ok, "deal": _deal,
                "results": out, "bucketCounts": bucket_counts, "total": sum(bucket_counts),
                "partial": bool(_lim and len(_cand) > len(out)),
                "dropsToday": {"nb": _nb_drops_today, "office": _office_drops_today() if not _deal else 0}}
        # [PERF-3] טביעת-אצבע לתוצאה — מחושבת פעם אחת בבנייה (לא פר-בקשה)
        import zlib as _zl
        _res["etag"] = format(_zl.crc32(_json.dumps(
            [out, bucket_counts, _res["dropsToday"]], ensure_ascii=False, sort_keys=True).encode("utf-8")) & 0xffffffff, "08x")
        if rows:   # אין לקבע במטמון תוצאה שנבנתה מקריאה ריקה/כושלת
            _nb_cache_put(_nbkey, _res)
        if _etag_in and _etag_in == _res["etag"]:
            return jsonify({"ok": True, "unchanged": True, "etag": _etag_in})
        return jsonify(_res)
    except Exception as e:
        log.error(f"newborn error: {e}", exc_info=True)
        return jsonify({"ok": False, "reason": str(e)[:160]}), 500

@app.route("/api/search/newborn", methods=["POST"])
def api_search_newborn():
    """[NB-SEARCH 30/09] חיפוש נכס — טאב נכס נולד: אותה הבנה של חיפוש המשרד (_parse_props_query),
    אותו ניקוד (score_match דרך _nb_as_office_row), בלי השהיה (החלטת אייל 30/09), עד 30 תוצאות."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    q = ((request.get_json(silent=True) or {}).get("q", "") or "").strip()
    _keys = (request.get_json(silent=True) or {}).get("keys")   # [BPAGE-NMFULL 11/10] שליפה לפי מפתח נכס נולד
    _keys = set(str(k) for k in _keys[:60]) if isinstance(_keys, list) else None
    if not q and _keys is None:
        return jsonify({"ok": True, "results": [], "count": 0, "summary": "", "rent": False})
    try:
        if _keys is None:
            _log_activity(s["name"], s["role"], s["phone"], "חיפוש נכס נולד", q)
            parsed = _parse_props_query(q)
        else:
            parsed = {}
        if not parsed and _keys is None:
            return jsonify({"ok": True, "results": [], "count": 0, "summary": "", "rent": False})
        now = time.time()
        pseudo = []
        for r in fetch_newborn():
            c = _newborn_created_epoch(r)
            if _keys is not None:
                if _nb_key(r) not in _keys:
                    continue
            elif not c or (now - c) / 86400 > NEWBORN_WINDOW_DAYS:
                continue
            pr = _nb_as_office_row(r)
            pr["_nb"] = r; pr["_age"] = int((now - c) / 86400) if c else 0
            pseudo.append(pr)
        matches = ([(0, pr, 0) for pr in pseudo] if _keys is not None
                   else search_listings_in_sheet(parsed, rows=pseudo, cap=30))
        _scan_price_changes()
        _pd = _price_dropped_map()
        _ctx = {"contacts": _fetch_newborn_contacts(), "statuses": _nb_statuses(), "fam_list": _famexcl_addr_list(),
                "pd_map": _pd, "eff_name": s.get("name", ""), "phone9": _last9(s.get("phone", "")),
                "notes_admin": (s["role"] == "admin" or _is_dev(s.get("phone", ""))),
                "mgr": _nb_meet_scope(s)}
        out = []
        for sc, pr, _fx in matches:
            r = pr["_nb"]
            try:
                o = _nb_row_out(r, pr["_age"], pr["עיר / ישוב"], pr["כתובת"], _nb_clean(r.get("שם בעל הנכס", "")),
                                _nb_clean(r.get("משתמש", "") or r.get("סוכן 1", "")), _nb_price_key(r) in _pd, _ctx)
            except Exception as _re:
                log.warning(f"newborn search: row skipped ({_nb_key(r)}): {_re}")
                continue   # שורה פגומה לא מפילה את החיפוש
            o["score"] = min(100, int(sc))
            out.append(o)
        return jsonify({"ok": True, "results": out, "count": len(out),
                        "summary": parsed.get("summary_he", ""), "rent": parsed.get("deal_type") == "השכרה"})
    except Exception as e:
        log.error(f"newborn search error: {e}", exc_info=True)
        return jsonify({"ok": False, "reason": str(e)[:160]}), 500

@app.route("/api/newborn/contact", methods=["POST"])
def api_newborn_contact():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    d = request.get_json(silent=True) or {}
    key = (d.get("key", "") or "").strip()
    addr = (d.get("addr", "") or "").strip()
    as_name = (d.get("as", "") or "").strip() if s["role"] in ("admin", "coordinator") else ""
    nm = as_name or s.get("name", "")
    _log_activity(nm, s["role"], s.get("phone", ""), "📲 וואטסאפ — נכס נולד", addr or key)
    if key:
        def _contact_bg():
            # supabase ראשי; כשל → Apps Script (הרשומה לא הולכת לאיבוד)
            if NBCONTACT_WRITE == "supabase" and _sbdb is not None and _sbdb.enabled():
                try:
                    _sbdb.newborn_contact_add(key, nm, addr)
                    return
                except Exception as _ce:
                    log.warning(f"newborn contact supabase write failed — falling back: {_ce}")
            _buyers_apps_post("newborncontact", {"key": key, "agent": nm, "addr": addr})
        try:
            _threading.Thread(target=_contact_bg, daemon=True).start()
        except Exception:
            pass
        _cache_clear("newborn_contacts")
    _nb_result_bump()
    return jsonify({"ok": True})

@app.route("/api/newborn/status", methods=["POST"])
def api_newborn_status():
    """עדכון סטטוס טיפול לנכס נולד. meeting/followup עם תאריך → אירוע ביומן Google של הסוכן."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    d = request.get_json(silent=True) or {}
    key = (d.get("key", "") or "").strip()
    addr = (d.get("addr", "") or "").strip()
    price = (d.get("price", "") or "").strip()
    owner_phone = (d.get("phone", "") or "").strip()
    owner_name = (d.get("owner", "") or "").strip()
    status = (d.get("status", "") or "").strip()
    date = (d.get("date", "") or "").strip()   # 'YYYY-MM-DD' או 'YYYY-MM-DDTHH:MM'
    as_name = (d.get("as", "") or "").strip() if s["role"] in ("admin", "coordinator") else ""
    # סוכן יעד: מתאמת/מנהל בוחרים סוכן; סוכן רגיל = עצמו. מתאמת מוגבלת לסוכנים שלה.
    chosen = (d.get("agent", "") or "").strip() if s["role"] in ("admin", "coordinator") else ""
    if chosen and s["role"] == "coordinator":
        cc = _coordinators_all().get(_last9(s.get("phone", "")))
        allowed = set()
        if cc:
            allowed |= set(_canon_key(n) for n in (cc.get("names") or set()))
            for ph in (cc.get("agents") or set()):
                _nmm = web_phone_name_map().get(_last9(ph)) or web_contacts_phone_name().get(_last9(ph))
                if _nmm: allowed.add(_canon_key(_nmm))
        if _canon_key(chosen) not in allowed:
            # "אחר במשרד…" — מותר לתאם גם לסוכן שאינו שלה, כל עוד הוא סוכן מוכר במשרד
            _office = set(_canon_key(n) for n in web_phone_name_map().values() if n)
            try:
                _office |= set(_canon_key(a.get("name", "")) for a in (_load_config().get("agents") or []) if a.get("name"))
            except Exception:
                pass
            if _canon_key(chosen) not in _office:
                chosen = ""   # שם לא מוכר — מתעלמים
    nm = chosen or as_name or s.get("name", "")
    if not key or status not in _NB_STATUS_LABELS:
        return jsonify({"ok": False, "reason": "bad_input"}), 400
    if status in ("meeting", "followup") and not date:
        return jsonify({"ok": False, "reason": "no_date"}), 400
    # מפתח לפי סוכן+נכס — כך שכל סוכן רואה את הסטטוס שלו והסתרת "לא ניתן לגיוס" היא אישית
    skey = _canon_key(nm) + "::" + key
    # תגית פולו-אפ: 'before' (לפני פגישה) / 'after' (אחרי פגישה) / '' (כללי). בקשת אייל 13/07.
    _tag = (d.get("tag", "") or "").strip()
    if _tag not in ("before", "after"):
        _tag = ""
    rec = {"status": status, "addr": addr, "agent": nm, "pkey": key, "ts": int(time.time()),
           "owner": owner_name, "price": price, "ophone": owner_phone,
           "note": str(d.get("note", "") or "")[:1000], "tag": _tag,
           "date": (date if status in ("meeting", "followup") else ""), "cal": []}
    if status in ("meeting", "followup") and not rec["note"].strip() and not key.startswith("manual:"):
        try:
            rec["note"] = _nb_owner_notes(_nb_cal_row(key))
        except Exception:
            pass
    # אירוע יומן לפגישה/פולואפ (שומרים מזהי אירוע למחיקה/עריכה עתידית)
    cal_ok = False
    if status in ("meeting", "followup") and date:
        rec["cal"] = _nb_cal_create(rec, date, _gauth_email_for_phone(s.get("phone", "")))
        cal_ok = bool(rec["cal"])
    # שמירה בקונפיג — RMW בטוח (נעילה + קריאה טרייה + כתיבה durable). בלי זה כמה
    # פגישות ברצף (או _mark_joined ברקע בכניסה) דרסו זו את זו והפגישות "נעלמו". אייל 13/07.
    _old_cal = []   # 🐞 04/11 (אירנה: אותו פולו-אפ 4 פעמים ביומן) — אירועי השמירה הקודמת נמחקים אחרי השמירה
    def _mut(cfg):
        m = cfg.get("nbStatus")
        if not isinstance(m, dict): m = {}
        # "מי תיאם" — נשמר מהיוצר; בעריכה נשמר המקורי (לא נדרס למי שערך אחרון).
        _prev = m.get(skey) or {}
        _old_cal[:] = [e for e in (_prev.get("cal") or []) if isinstance(e, dict)]
        _ms = _goals.meeting_stamp(_prev, status, time.time())   # יעדים: מתי נקבעה הפגישה (עריכה — נשמרת)
        # [06/12] פגישה חדשה באותו נכס (החותמת התחדשה) — 'תיאם' = מי שקבע אותה עכשיו, לא מי שקבע את הקודמת
        _fresh = status == "meeting" and _ms is not None and _ms != _prev.get("meeting_at")
        rec["by"] = (not _fresh and _prev.get("by")) or s.get("name", "")
        rec["by_phone"] = (not _fresh and _prev.get("by_phone")) or _last9(s.get("phone", ""))
        if _ms is not None: rec["meeting_at"] = _ms
        m[skey] = rec
        cfg["nbStatus"] = m
    ok, _ = _config_mutate(_mut)
    def _cal_drop(evs):
        for ev in evs:
            try: gcal_delete_event(ev.get("email", ""), ev.get("id", ""))
            except Exception: pass
    if not ok:   # שמירה נכשלה — לא מדווחים הצלחה כוזבת; האירוע החדש שלא נשמר לא נשאר יתום ביומן
        if rec["cal"]:
            _threading.Thread(target=_cal_drop, args=(list(rec["cal"]),), daemon=True).start()
        return jsonify({"ok": False, "reason": "save_failed"})
    _keep = {(e.get("email", ""), e.get("id", "")) for e in rec["cal"]}
    _stale = [e for e in _old_cal if (e.get("email", ""), e.get("id", "")) not in _keep]
    if _stale:
        _threading.Thread(target=_cal_drop, args=(_stale,), daemon=True).start()
    _nb_result_bump()
    # יומן פעילות: מי עשה = המתאם בפועל (המשתמש), לא סוכן היעד; היעד נכנס לפירוט
    _tgt = (" · לסוכן " + nm) if _canon_key(nm) != _canon_key(s.get("name", "")) else ""
    _log_activity(s.get("name", ""), s["role"], s.get("phone", ""), "סטטוס נכס נולד",
                  (_NB_STATUS_LABELS.get(status, status) + " · " + (addr or key) + _tgt)[:100])
    return jsonify({"ok": True, "calendar": cal_ok, "status": status, "date": date})

@app.route("/api/newborn/note", methods=["POST"])
def api_newborn_note():
    """הוספת הערה משותפת לנכס נולד — כל המשתמשים רואים את ההערות של כולם."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    d = request.get_json(silent=True) or {}
    key = (d.get("key", "") or "").strip()
    addr = (d.get("addr", "") or "").strip()
    text = (d.get("text", "") or "").strip()[:500]
    if not key or not text:
        return jsonify({"ok": False, "reason": "bad_input"}), 400
    def _mut(cfg):   # RMW בטוח — הערה לא תיעלם בגלל כתיבה מתחרה
        m = cfg.get("nbNotes")
        if not isinstance(m, dict): m = {}
        lst = m.get(key)
        if not isinstance(lst, list): lst = []
        lst.append({"name": s.get("name", ""), "by": _last9(s.get("phone", "")),
                    "text": text, "ts": int(time.time())})
        m[key] = lst
        cfg["nbNotes"] = m
    _config_mutate(_mut)
    _nb_result_bump()
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""),
                  "הערה נכס נולד", (addr or key) + " · " + text[:60])
    return jsonify({"ok": True, "notes": _nb_notes_for(key, _last9(s.get("phone", "")), (s["role"] == "admin" or _is_dev(s.get("phone", ""))))})

@app.route("/api/newborn/note/delete", methods=["POST"])
def api_newborn_note_delete():
    """מחיקת הערה — רק הכותב או מנהל/מפתח."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    d = request.get_json(silent=True) or {}
    key = (d.get("key", "") or "").strip()
    ts = int(d.get("ts", 0) or 0)
    if not key or not ts:
        return jsonify({"ok": False, "reason": "bad_input"}), 400
    my9 = _last9(s.get("phone", ""))
    is_mgr = (s["role"] == "admin") or _is_dev(s.get("phone", ""))
    _found = [False]
    def _mut(cfg):   # RMW בטוח
        m = cfg.get("nbNotes")
        if not isinstance(m, dict): return
        lst = m.get(key)
        if not isinstance(lst, list): return
        _found[0] = True
        m[key] = [x for x in lst if not (int(x.get("ts", 0) or 0) == ts and (is_mgr or x.get("by") == my9))]
        cfg["nbNotes"] = m
    _config_mutate(_mut)
    if not _found[0]:
        return jsonify({"ok": True, "notes": []})
    _nb_result_bump()
    return jsonify({"ok": True, "notes": _nb_notes_for(key, my9, is_mgr)})

def _meet_by_me(s, st):
    """[MEET-COORD 02/12] המשתמש הוא מי שתיאם את הפגישה (לפי הטלפון, ואם אין — לפי השם)."""
    ph = _last9(st.get("by_phone", "") or "")
    if ph:
        return ph == _last9(s.get("phone", ""))
    by = str(st.get("by", "") or "").strip()
    return bool(by) and by not in _GENERIC_NAMES and _canon_key(by) == _canon_key(s.get("name", ""))

def _coord_ids():
    """טלפונים ושמות (קנוניים) של כל המתאמות: שיוך בקונפיג + תפקיד 'מתאמת' בניהול."""
    cc = _coordinators_all()
    phones = set(cc) | {_last9(p) for p, r in (_load_config().get("roles") or {}).items() if r == "coordinator"}
    names = {_canon_key(v.get("name", "")) for v in cc.values()} | {_canon_key(_name_for_phone(p)) for p in phones}
    return phones - {""}, names - {""}

def _meet_shown(s, st, allowed, coord_ids):
    """[MEET-COORD 02/12 אייל: 'למה המתאמות רואות את הפגישות של מתאמות אחרות?' / 'אם מתאמת תיאמה לסוכן אחר שיופיע']
    allowed=None → מנהל. שלי או שאני תיאמתי — תמיד; של סוכן בצוות — אלא אם מתאמת אחרת תיאמה אותה."""
    if allowed is None or _meet_by_me(s, st):
        return True
    ak = _canon_key(st.get("agent", ""))
    if ak == _canon_key(s.get("name", "")):
        return True
    if ak not in allowed:
        return False
    if s.get("role") != "coordinator":
        return True
    phones, names = coord_ids
    by = _canon_key(st.get("by", ""))
    return by == ak or not (_last9(st.get("by_phone", "") or "") in phones or by in names)

@app.route("/api/newborn/meetings", methods=["GET"])
def api_newborn_meetings():
    """פגישות ופולו-אפ מ'נכס נולד' — סוכן רואה את שלו, מתאמת את כל הצוות שלה, מנהל את הכל."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    allowed = None   # None = הכל (מנהל)
    if s["role"] == "coordinator":
        allowed = set()
        cc = _coordinators_all().get(_last9(s.get("phone", "")))
        if cc:
            allowed |= set(_canon_key(n) for n in (cc.get("names") or set()))
            for ph in (cc.get("agents") or set()):
                nm = web_phone_name_map().get(_last9(ph)) or web_contacts_phone_name().get(_last9(ph))
                if nm: allowed.add(_canon_key(nm))
        allowed.add(_canon_key(s.get("name", "")))
    elif s["role"] != "admin":
        allowed = {_canon_key(s.get("name", ""))}
    _cids = _coord_ids() if s["role"] == "coordinator" else (set(), set())
    _inc_done = request.args.get("done") == "1"   # מסך היומן מבקש גם 'בוצע'; הבית לא
    _lite = request.args.get("lite") == "1"   # [02/12] הבית — בלי השלמת הערות מכל נכס נולד (12ש' למנהל)
    # [HOME-MEETS 09/12] mine=1 — כרטיס 'יומן ופולו-אפ' בבית: רק שלי (הסוכן) או שאני תיאמתי, גם למנהל ולמתאמת
    _mine = request.args.get("mine") == "1"
    _mine_keys = set()
    if _mine:
        try:
            _real = _display_name_for(s.get("name", ""), s.get("phone", "")) or ""
        except Exception:
            _real = ""
        _mine_keys = {_canon_key(x) for x in (_real, s.get("name", "")) if x and x not in _GENERIC_NAMES}
        _mine_keys.discard("")
    _nb_rows = None   # נבנה רק אם יש פגישה מנכס נולד בלי הערה
    out = []
    for k, st in (_nb_statuses() or {}).items():
        if st.get("status") not in ("meeting", "followup"):
            continue
        if not _meet_shown(s, st, allowed, _cids):
            continue
        if st.get("done") and not _inc_done:
            continue   # 'בוצע' — לא מוצג בתצוגות הפעילות (בית/דורש טיפול)
        if _mine and not (_canon_key(st.get("agent", "")) in _mine_keys or _meet_by_me(s, st)
                          or _canon_key(st.get("by", "")) in _mine_keys):
            continue
        _oph = (st.get("ophone", "") or "").strip()
        _dig = "".join(ch for ch in _oph if ch.isdigit())
        _wa = ("" if not _dig else (_dig if _dig.startswith("972") else "972" + _dig.lstrip("0")))
        out.append({"status": st.get("status"), "label": _NB_STATUS_LABELS.get(st.get("status"), ""),
                    "date": st.get("date", ""), "agent": st.get("agent", ""),
                    "by": st.get("by", ""),   # מי תיאם את הפגישה/פולו-אפ (המתאם/מנהל שיצר)
                    "tag": st.get("tag", ""),   # 'before'/'after'/'' — קטגוריית פולו-אפ
                    "done": bool(st.get("done")),   # 'בוצע' (אחרי לחיצת וי)
                    "outcome": st.get("outcome", ""),   # [MEETS-SPLIT 09/12] visited / no_show / talked
                    "addr": st.get("addr", ""), "skey": k,
                    "ophone": _oph, "wa": _wa, "owner": st.get("owner", ""), "note": st.get("note", "")})
        _pk = str(st.get("pkey", "") or "")
        if _pk and not _pk.startswith("manual:") and not _lite:
            if _nb_rows is None:
                _nb_rows = {}
                try:
                    for _r in list(fetch_newborn() or []) + list(fetch_newborn_rent() or []):
                        _nb_rows.setdefault(_nb_key(_r), _r)
                except Exception:
                    pass
            _row = _nb_rows.get(_pk)
            if _row:   # [MEETS-SPLIT 09/12] פרטי הנכס + 'תיק הנכס' (pk) — רק כשהנכס עוד בנכס נולד
                out[-1].update(_nb_meet_info(_row), pk=_pk)
            if not str(out[-1]["note"] or "").strip():
                # פגישה ישנה בלי הערה — הערות בעל הנכס מהמודעה (תצוגה; נשמרות בעריכה הבאה)
                out[-1]["note"] = _nb_owner_notes(_row)
    out.sort(key=lambda x: str(x.get("date", "")))
    return _etag_wrap({"ok": True, "results": out})

@app.route("/api/newborn/status/delete", methods=["POST"])
def api_newborn_status_delete():
    """מחיקת פגישה/פולו-אפ — מסיר מהקונפיג וגם מוחק את אירוע היומן."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    d = request.get_json(silent=True) or {}
    cfg = _load_config()
    m = cfg.get("nbStatus")
    if not isinstance(m, dict): m = {}
    # מחיקה לפי מפתח האחסון המדויק (skey) — תומך גם ברשומות ישנות ללא pkey
    skey = (d.get("skey", "") or "").strip()
    if not skey:
        pkey = (d.get("pkey", "") or d.get("key", "") or "").strip()
        agent = (d.get("agent", "") or "").strip() or s.get("name", "")
        if not pkey:
            return jsonify({"ok": False, "reason": "no_key"}), 400
        skey = _canon_key(agent) + "::" + pkey
    rec = m.get(skey)
    if not rec:
        return jsonify({"ok": False, "reason": "not_found"}), 404
    # הרשאה: סוכן מוחק את שלו; מתאמת את הסוכנים שלה; מנהל הכל
    if s["role"] != "admin":
        allowed = {_canon_key(s.get("name", ""))}
        if s["role"] == "coordinator":
            cc = _coordinators_all().get(_last9(s.get("phone", "")))
            if cc:
                allowed |= set(_canon_key(n) for n in (cc.get("names") or set()))
                for ph in (cc.get("agents") or set()):
                    nm = web_phone_name_map().get(_last9(ph)) or web_contacts_phone_name().get(_last9(ph))
                    if nm: allowed.add(_canon_key(nm))
        if _canon_key(rec.get("agent", "")) not in allowed and not _meet_by_me(s, rec):
            return jsonify({"ok": False, "reason": "forbidden"}), 403
    for ev in (rec.get("cal") or []):   # מחיקה מהיומן
        try: gcal_delete_event(ev.get("email", ""), ev.get("id", ""))
        except Exception: pass
    def _mut(cfg):   # RMW בטוח — לא לדרוס פגישות אחרות שנכתבו בו-זמנית
        mm = cfg.get("nbStatus")
        if isinstance(mm, dict):
            mm.pop(skey, None)
            cfg["nbStatus"] = mm
    _config_mutate(_mut)
    _nb_result_bump()
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "מחיקת פגישה/פולו-אפ", (rec.get("addr") or skey)[:80])
    return jsonify({"ok": True})

@app.route("/api/newborn/status/edit", methods=["POST"])
def api_newborn_status_edit():
    """עריכת תאריך/שעה של פגישה/פולו-אפ — מעדכן ביומן (מוחק את הישן ויוצר חדש)."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    d = request.get_json(silent=True) or {}
    skey = (d.get("skey", "") or "").strip()
    new_date = (d.get("date", "") or "").strip()
    new_status = (d.get("status", "") or "").strip()
    note_in = d.get("note", None)   # None = לא נשלח (לא לגעת); "" = ניקוי הערה
    if not skey or (not new_date and new_status not in ("meeting", "followup") and note_in is None):
        return jsonify({"ok": False, "reason": "bad_input"}), 400
    cfg = _load_config()
    m = cfg.get("nbStatus")
    if not isinstance(m, dict): m = {}
    rec = m.get(skey)
    if not rec:
        return jsonify({"ok": False, "reason": "not_found"}), 404
    if rec.get("status") not in ("meeting", "followup"):
        return jsonify({"ok": False, "reason": "not_editable"}), 400
    # הרשאה: סוכן את שלו; מתאמת את הסוכנים שלה; מנהל הכל
    if s["role"] != "admin":
        allowed = {_canon_key(s.get("name", ""))}
        if s["role"] == "coordinator":
            cc = _coordinators_all().get(_last9(s.get("phone", "")))
            if cc:
                allowed |= set(_canon_key(n) for n in (cc.get("names") or set()))
                for ph in (cc.get("agents") or set()):
                    nm = web_phone_name_map().get(_last9(ph)) or web_contacts_phone_name().get(_last9(ph))
                    if nm: allowed.add(_canon_key(nm))
        if _canon_key(rec.get("agent", "")) not in allowed and not _meet_by_me(s, rec):
            return jsonify({"ok": False, "reason": "forbidden"}), 403
    # [MEET-REASSIGN 12/11] החלפת הסוכן בעריכה (אייל: "איך המתאמת יכולה בעריכה לשנות לסוכן אחר?").
    # אותם כללים כמו ביצירה: מנהל — כל סוכן במשרד; מתאמת — הסוכנים שלה או סוכן מוכר במשרד; סוכן — לא.
    new_skey = skey
    new_agent = (d.get("agent", "") or "").strip() if s["role"] in ("admin", "coordinator") else ""
    if new_agent and _canon_key(new_agent) != _canon_key(rec.get("agent", "")):
        _office = set(_canon_key(n) for n in web_phone_name_map().values() if n)
        try:
            _office |= set(_canon_key(a.get("name", "")) for a in (_load_config().get("agents") or []) if a.get("name"))
        except Exception:
            pass
        _office.add(_canon_key(s.get("name", "")))
        if _canon_key(new_agent) not in _office:
            return jsonify({"ok": False, "reason": "agent"}), 400
        new_skey = _canon_key(new_agent) + "::" + (rec.get("pkey") or skey.split("::", 1)[-1])
        _ex = m.get(new_skey)
        if _ex and _ex.get("status") in ("meeting", "followup") and not _ex.get("done"):
            return jsonify({"ok": False, "reason": "agent_busy"}), 409
        rec = dict(rec)
        rec["agent"] = new_agent
    cal_changed = new_skey != skey
    # [07/12] פולו-אפ→פגישה או מועד חדש לפגישה שעברה = פגישה חדשה; 'תיאם' = מי שערך עכשיו
    _ms, _fresh = _goals.meeting_edit_stamp(dict(rec), new_status if new_status in ("meeting", "followup") else "",
                                            new_date, time.time())
    if _ms is not None: rec["meeting_at"] = _ms
    if _fresh:
        rec["by"] = s.get("name", "")
        rec["by_phone"] = _last9(s.get("phone", ""))
    if new_status in ("meeting", "followup") and new_status != rec.get("status"):
        rec["status"] = new_status
        cal_changed = True
    if note_in is not None and str(note_in)[:1000] != (rec.get("note") or ""):
        rec["note"] = str(note_in)[:1000]
        cal_changed = True   # ההערה מופיעה בתיאור אירוע היומן — רענון שישקף אותה
    if "tag" in d:   # עדכון תגית לפני/אחרי פגישה
        _t = (d.get("tag", "") or "").strip()
        rec["tag"] = _t if _t in ("before", "after") else ""
    if new_date and new_date != rec.get("date", ""):
        rec["date"] = new_date
        cal_changed = True
    if cal_changed:
        for ev in (rec.get("cal") or []):   # מחיקת אירוע היומן הישן
            try: gcal_delete_event(ev.get("email", ""), ev.get("id", ""))
            except Exception: pass
        rec["cal"] = _nb_cal_create(rec, rec.get("date", ""), _gauth_email_for_phone(s.get("phone", "")))
    rec["ts"] = int(time.time())
    def _mut(cfg):   # RMW בטוח — כותב רק את skey הזה, לא דורס פגישות אחרות בו-זמנית
        mm = cfg.get("nbStatus")
        if not isinstance(mm, dict): mm = {}
        if new_skey != skey:
            mm.pop(skey, None)
        mm[new_skey] = rec
        cfg["nbStatus"] = mm
    _config_mutate(_mut)
    _nb_result_bump()
    _det = (rec.get("addr") or skey)[:80]
    if new_skey != skey:
        _det = (_det + " · הועבר ל" + rec.get("agent", ""))[:120]
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "עריכת פגישה/פולו-אפ", _det)
    return jsonify({"ok": True, "calendar": bool(rec.get("cal"))})

@app.route("/api/newborn/status/done", methods=["POST"])
def api_newborn_status_done():
    """סימון פגישה/פולו-אפ כ'בוצע' (במקום מחיקה) — עובר לקטגוריית 'בוצע', נשמר.
    אפשר גם להחזיר (done=false). מסיר את אירוע היומן כשמסמנים בוצע. בקשת אייל 13/07."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    d = request.get_json(silent=True) or {}
    skey = (d.get("skey", "") or "").strip()
    done = bool(d.get("done", True))
    # [MEETS-SPLIT 09/12 אייל] מה קרה: ביקרתי בנכס / לא התקיימה (פגישה) / דיברתי איתו (פולו-אפ)
    outcome = d.get("outcome") if d.get("outcome") in ("visited", "no_show", "talked") else ""
    if not skey:
        return jsonify({"ok": False, "reason": "no_key"}), 400
    m = (_load_config().get("nbStatus") or {})
    rec = m.get(skey)
    if not rec:
        return jsonify({"ok": False, "reason": "not_found"}), 404
    # הרשאה: סוכן את שלו; מתאמת את הסוכנים שלה; מנהל הכל (זהה למחיקה/עריכה)
    if s["role"] != "admin":
        allowed = {_canon_key(s.get("name", ""))}
        if s["role"] == "coordinator":
            cc = _coordinators_all().get(_last9(s.get("phone", "")))
            if cc:
                allowed |= set(_canon_key(n) for n in (cc.get("names") or set()))
                for ph in (cc.get("agents") or set()):
                    nm = web_phone_name_map().get(_last9(ph)) or web_contacts_phone_name().get(_last9(ph))
                    if nm: allowed.add(_canon_key(nm))
        if _canon_key(rec.get("agent", "")) not in allowed and not _meet_by_me(s, rec):
            return jsonify({"ok": False, "reason": "forbidden"}), 403
    if done:   # בסימון בוצע — מסירים את אירוע היומן (העבר, אין צורך בתזכורת)
        for ev in (rec.get("cal") or []):
            try: gcal_delete_event(ev.get("email", ""), ev.get("id", ""))
            except Exception: pass
    def _mut(cfg):   # RMW בטוח — כותב רק את skey הזה
        mm = cfg.get("nbStatus")
        if not isinstance(mm, dict): return
        r = mm.get(skey)
        if not r: return
        r["done"] = done
        r["done_at"] = _sign_now_iso() if done else ""
        r["outcome"] = outcome if done else ""
        if done: r["cal"] = []
        cfg["nbStatus"] = mm
    _config_mutate(_mut)
    _nb_result_bump()
    _act = {"visited": "ביקרתי בנכס", "no_show": "פגישה לא התקיימה", "talked": "דיברתי עם בעל הנכס"}.get(outcome, "סימון בוצע")
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""),
                  (_act if done else "החזרה מבוצע") + " · פגישה/פולו-אפ", (rec.get("addr") or skey)[:80])
    return jsonify({"ok": True, "done": done, "outcome": outcome if done else ""})

# ── Exclusivity search ─────────────────────────────────────────────────────────
def _web_num(v):
    if v is None or v == "": return None
    try: return float(v)
    except: return None

def _sign_rows_to_supabase(recs):
    """22/09 (אייל: 'למה לא רואים את טופס המוכר, רק את הבלעדיות?'): זוג מוכר+בלעדיות מהאפליקציה
    חולק event_id; Apps Script `sbSyncRecent` מסנכרן חתימות ל-Supabase במפתח event_id בלבד
    ('אחרון מנצח בתוך החלון') → הטופס השני נבלע. לכן האפליקציה כותבת בעצמה כל טופס ב-source_key
    נפרד `app:<event_id>:<deal_type>` (כמו `fb:id:TYPE` בקליטה מפיירברי). שורת הסנכרון (מפתח eid)
    נבלעת בדדופ התצוגה (סוכן+לקוח+יום+תווית+כתובת; שורה עם קישור חתום גוברת). best-effort."""
    if not (_sbdb and _sbdb.enabled()):
        return 0
    n = 0
    for r in (recs or []):
        try:
            eid = str(r.get("event_id", "") or "").strip()
            if not eid:
                continue
            dt = re.sub(r"[^A-Za-z0-9_]", "", str(r.get("deal_type", "") or "")) or "X"
            riso = str(r.get("received_at", "") or "")[:10] or time.strftime("%Y-%m-%d")
            _sbdb.upsert_signature_row(f"app:{eid}:{dt}", riso, dict(r))
            n += 1
        except Exception as e:
            log.warning(f"sign rows → supabase: {e}")
    if n:
        try: _cache_clear("raw:חתימות:01/01/2020:31/12/2099")
        except Exception: pass
    return n

def _dedupe_exclusives(rows):
    """אם אותו נכס מופיע כמה פעמים — להשאיר רק את החדש ביותר.
    24/09 (אייל: "ברכה פולד של דניאל שקד לא מופיע בשת\"פ"): המפתח היה הכתובת בלבד, ושתי מודעות
    שונות באותו רחוב (RICH 1.95M מ-22/09 ודניאל שקד 2.27M מ-17/09, 'פולד ברכה, חיפה') נבלעו לאחת.
    עכשיו: כתובת + מחיר + משרד — אותה מודעה שנקלטה שוב מתאחדת, דירה אחרת באותו בניין נשארת."""
    best = {}
    for r in rows:
        key = re.sub(r"\s+", " ", str(r.get("street", "") or "")).strip().lower()
        if not key:
            key = "id:" + str(r.get("event_id", ""))
        else:
            key += "|" + _price_digits(r.get("price", "")) + "|" + str(r.get("office", "") or "").strip().lower()
        cur = best.get(key)
        if cur is None or _excl_epoch(r.get("received_at", "")) > _excl_epoch(cur.get("received_at", "")):
            best[key] = r
    return list(best.values())

def _excl_updated_stamp(rows):
    """'עדכון אחרון' של השת"פ — הקליטה הטרייה ביותר. 14/09: max לקסיקוגרפי הניח ISO; שורות יד2
    נושאות 'DD/MM/YYYY HH:MM' ואחרי איפוס הישן נשארו רק הן → '26//2/11/0'. עכשיו לפי epoch,
    והפלט תמיד DD/MM/YYYY[ HH:MM]."""
    best, be = "", 0.0
    for r in rows or []:
        sv = str(r.get("received_at", "") or "").strip()
        e = _excl_epoch(sv)
        if e > be:
            be, best = e, sv
    if not best:
        return ""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?", best)
    if m:
        return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" + (f" {m.group(4)}:{m.group(5)}" if m.group(4) else "")
    return best[:16]

@app.route("/api/search/exclusives", methods=["POST"])
def api_search_exclusives():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    try:
        q = (request.get_json(silent=True) or {}).get("q", "").strip()
        _keys = (request.get_json(silent=True) or {}).get("keys")   # [BPAGE-NMFULL 11/10] שליפה לפי pkey
        _keys = set(str(k) for k in _keys[:60]) if isinstance(_keys, list) else None
        if _keys is not None:
            q = ""
        if q: _log_activity(s["name"], s["role"], s["phone"], "חיפוש בלעדיות", q)
        if _keys is None and not (request.get_json(silent=True) or {}).get("nosave"):
            _push_recent(s["phone"], "excl", q)
        parsed = {} if _keys is not None else (parse_exclusivity_search_query(q if q.startswith("מחפש") else ("מחפש בלעדיות " + q)) or {})
        parsed["budget_max"] = _web_num(parsed.get("budget_max"))   # מנע TypeError בכפל
        parsed["rooms"]      = _web_num(parsed.get("rooms"))
        rows = _dedupe_exclusives(fetch_external_exclusives())
        _scan_price_changes()                 # 24/09: ירידות מחיר גם בשת"פ
        _pd_map = _price_dropped_map()
        if _keys is not None:
            matches = [(0, r) for r in rows if _excl_price_key(r) in _keys]
        elif not (parsed.get("city") or parsed.get("cities") or parsed.get("neighborhood") or parsed.get("neighborhoods") or parsed.get("rooms") or parsed.get("budget_max") or parsed.get("keywords") or parsed.get("property_type")):
            # "כל הבלעדיות" (בלי חיפוש) — כל השת"פ, כמו שהמשרד מציג את כל 471 (בלי
            # חיתוך ל-30 שהסתיר נכסים; תיקון "רק 27 בשת\"פ", 19/07). ממויין מהחדש לישן.
            rows = sorted(rows, key=lambda r: _excl_epoch(r.get("received_at", "")), reverse=True)
            # 24/09 (אייל): חדשים → ירידות מחיר → השאר → ירד מפרסום (מיון יציב על הסדר שלמעלה)
            rows.sort(key=lambda r: _tier_new_drop_rest(_excl_is_new(r), _excl_price_key(r) in _pd_map,
                                                        bool(str(r.get("delisted_at", "") or "").strip())))
            matches = [(1, r) for r in rows]
        else:
            scored = [(score_exclusivity_match(r, parsed), r) for r in rows
                      if not str(r.get("delisted_at", "") or "").strip()]   # [15/11] בלי מודעות שירדו
            scored = [(sc, r) for sc, r in scored if sc > 0]
            scored.sort(key=lambda x: -x[0])
            matches = scored[:15]
        out = []
        for sc, r in matches:
            _raw = _mnb(r.get("street", "")); _ll = None
            if _raw:
                _sp, _ci = _mcoop(_raw); _ll = _mlookup(f"{_sp}, {_ci}" if _ci else _sp)
            out.append({
                "score": min(100, int(sc)),
                "street": str(r.get("street", "") or "").strip(),
                "dest": str(r.get("dest", "") or "").strip(),
                "desc": str(r.get("desti", "") or "").strip(),
                "price": str(r.get("price", "") or "").strip(),
                "office": str(r.get("office", "") or "").strip(),
                "own": _is_our_office(r.get("office", "")),   # בלעדיות חיצונית של רימקס פמילי עצמו → הבלטה בלקוח
                "date": str(r.get("received_at", "") or "")[:10],
                "link": str(r.get("link", "") or "").strip(),
                "delisted": str(r.get("delisted_at", "") or "").strip(),
                "isNew": _excl_is_new(r),                                   # 24/09
                "priceDropped": _excl_price_key(r) in _pd_map,               # 24/09: תג ירידת מחיר בשת"פ
                "priceOld": _pd_map.get(_excl_price_key(r), ""),
                "pkey": _excl_price_key(r),     # [BPAGE 06/10]
                "image": str(r.get("image", "") or "").strip(),   # [CARD 26/11] תמונה ראשית בכרטיס
                "lat": round(_ll[0], 6) if _ll else None,
                "lng": round(_ll[1], 6) if _ll else None,
            })
        _upd = _excl_updated_stamp(rows)
        return _etag_wrap({"ok": True, "summary": parsed.get("summary_he", ""), "ptype": parsed.get("property_type", ""), "updated": _upd, "results": out})
    except Exception as e:
        log.error(f"exclusives search error: {e}", exc_info=True)
        return jsonify({"ok": False, "reason": str(e)[:160]}), 500

# ── Buyer search (in agent's own answered calls) ───────────────────────────────
@app.route("/api/search/buyers", methods=["POST"])
def api_search_buyers():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    try:
        q = (request.get_json(silent=True) or {}).get("q", "").strip()
        _log_activity(s["name"], s["role"], s["phone"], "חיפוש קונים", q)
        parsed = parse_buyer_search_query(q if q.startswith("מחפש") else ("מחפש קונה " + q)) or {}
        # candidates = answered calls (agent → his own; admin → all)
        as_name = (request.get_json(silent=True) or {}).get("as", "").strip() if s["role"] == "admin" else ""
        as_pset = _phones_for_name(as_name) if as_name else set()
        if as_pset:
            candidates = [c for c in web_fetch_raw("שיחות")
                          if _is_answered_status(c.get("status", "")) and _last9(c.get("agent_phone", "")) in as_pset]
        elif s["role"] == "admin":
            candidates = [c for c in web_fetch_raw("שיחות") if _is_answered_status(c.get("status", ""))]
        elif s["role"] == "coordinator":
            agset = set(s.get("agents") or [])
            candidates = [c for c in web_fetch_raw("שיחות")
                          if _is_answered_status(c.get("status", "")) and _last9(c.get("agent_phone", "")) in agset]
        else:
            candidates = fetch_calls_for_agent(s["phone"])
        target_budget = _web_num(parsed.get("budget"))
        if target_budget:
            filt = []
            for c in candidates:
                cb = extract_budget_from_transcript(c.get("transcript_summary", ""))
                if cb is None: continue
                if abs(cb - target_budget) / target_budget <= 0.30: filt.append(c)
            candidates = filt
        keywords = parsed.get("keywords") or []
        if not keywords:
            candidates.sort(key=lambda c: _epoch_from_iso(c.get("received_at", "")), reverse=True)
            matches = candidates[:10]
        else:
            scored = []
            for c in candidates:
                t = str(c.get("transcript_summary", "")).lower()
                sc = sum(1 for k in keywords if str(k).strip().lower() in t)
                if sc > 0: scored.append((sc, c))
            scored.sort(key=lambda x: (-x[0], -_epoch_from_iso(x[1].get("received_at", ""))))
            matches = [c for _, c in scored[:10]]
            if not matches:
                candidates.sort(key=lambda c: _epoch_from_iso(c.get("received_at", "")), reverse=True)
                matches = candidates[:10]
        out = []
        for c in matches:
            disp, tel = _il_phone(c.get("caller_phone", ""))
            out.append({
                "phone": disp,
                "tel": tel,
                "wa": _wa_phone(c.get("caller_phone", "")),
                "agent": (c.get("agent", "") or "").strip(),
                "date": _fmt_il_dt(c.get("received_at", "")),
                "budget": format_price_il(extract_budget_from_transcript(c.get("transcript_summary", ""))),
                "summary": re.sub(r"https?://\S+", "", str(c.get("transcript_summary", ""))).strip(),
            })
        return jsonify({"ok": True, "summary": parsed.get("summary_he", ""), "results": out})
    except Exception as e:
        log.error(f"buyers search error: {e}", exc_info=True)
        return jsonify({"ok": False, "reason": str(e)[:160]}), 500

# ── Manual buyers — נשמרים בטאב "קונים" בקובץ נדל"ן וואן דרך ה-Apps Script ──────
def _buyers_apps_post(action, payload):
    """שולח פעולה (addbuyer/listbuyers) ל-Apps Script ומחזיר את ה-JSON."""
    if not (APPS_SCRIPT_URL and APPS_SCRIPT_TOKEN):
        return None
    data = {"action": action, "token": APPS_SCRIPT_TOKEN}
    data.update(payload or {})
    try:
        r = requests.post(APPS_SCRIPT_URL, data=data, timeout=30, allow_redirects=True)
        return r.json()
    except Exception as e:
        log.error(f"buyers {action} error: {e}")
        return None

# ── מסמכי החתימה: Supabase ראשי, הגיליון גיבוי (05/08 — Apps Script זחל 20-40ש'
#    והפיל את עמוד ההסכם; המסמך הוא הנתיב שהלקוח פוגש, אסור תלות בגוגל) ─────────
def _signdoc_save(payload):
    """שמירה: Supabase סינכרוני — ה-SMS נשלח רק אחרי ok (אין מסמך = אין קישור מת);
    הצלחה → העתק לגיליון ברקע. Supabase נופל → Apps Script סינכרוני (כמו קודם)."""
    if _sbdb and _sbdb.enabled() and _sbdb.signdoc_save(payload):
        def _bg():
            try:
                _buyers_apps_post("savesigndoc", payload)
            except Exception:
                pass
        threading.Thread(target=_bg, daemon=True).start()
        return {"ok": True}
    return _buyers_apps_post("savesigndoc", payload)

def _signdoc_get(token):
    """קריאה: Supabase קודם (מילישניות); לא נמצא (מסמך ישן) → Apps Script —
    כל הקישורים שנשלחו לפני המעבר ממשיכים לעבוד."""
    if _sbdb and _sbdb.enabled():
        d = _sbdb.signdoc_get(token)
        if d is not None:
            return {"ok": True, "found": True, "doc": d}
    return _buyers_apps_post("getsigndoc", {"doc_token": token})

def _signdoc_update(token, fields):
    """עדכון (חתימת הלקוח): Supabase סינכרוני; עודכן → גיליון ברקע;
    לא נמצא (מסמך ישן שחי רק בגיליון) → Apps Script סינכרוני."""
    payload = {"doc_token": token}
    payload.update(fields)
    if _sbdb and _sbdb.enabled() and _sbdb.signdoc_update(token, fields):
        def _bg():
            try:
                _buyers_apps_post("updatesigndoc", payload)
            except Exception:
                pass
        threading.Thread(target=_bg, daemon=True).start()
        return {"ok": True}
    return _buyers_apps_post("updatesigndoc", payload)


def _buyers_write(action, payload):
    """מפזר כתיבות קונים — אותה חתימת תשובה כמו _buyers_apps_post ({"ok": True} / {"ok": False, "error"}).
    BUYERS_WRITE=supabase (וגם הקריאות על Supabase, כדי שלא נכתוב למקום שלא קוראים ממנו) →
    כתיבה ישירה; אחרת המסלול הישן (Apps Script → גיליון)."""
    _direct = (BUYERS_WRITE == "supabase" and BUYERS_SOURCE == "supabase"
               and _sbdb is not None and _sbdb.enabled())
    if not _direct:
        return _buyers_apps_post(action, payload)
    try:
        p = payload or {}
        if action == "addbuyer":
            row = _sbdb.buyers_insert(p)
            try:   # [BUYER-SELLER 01/10] קונה חדש — האם הוא מפרסם נכס בנכס נולד (הודעה לסוכן שלו)
                _bsa = globals().get("_bs_scan_async")
                if _bsa and not p.get("_noscan"):   # ייבוא מרוכז — סריקה אחת בסוף
                    _bsa("buyer")
            except Exception:
                pass
            return {"ok": True, "row": row}
        if action == "updatebuyer":
            fields = {k: v for k, v in p.items() if k != "row"}
            ok = _sbdb.buyers_update(int(p.get("row")), fields)
            return {"ok": True} if ok else {"ok": False, "error": "row_not_found"}
        if action == "deletebuyer":
            _sbdb.buyers_delete(int(p.get("row")))
            return {"ok": True}
        return _buyers_apps_post(action, payload)
    except Exception as _e:
        log.error(f"buyers write ({action}) failed on supabase: {_e}")
        return {"ok": False, "error": str(_e)[:160]}

def _fetch_manual_buyers():
    c = _cache_get("buyers", _src_ttl(BUYERS_SOURCE, 60, 10))
    if c is not None:
        return c
    if BUYERS_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
        try:
            rows = _sbdb.fetch_buyers_rows()
            if rows:
                _cache_put("buyers", rows)
            return rows
        except Exception as _sbe:
            log.error(f"supabase buyers read failed — falling back to sheets: {_sbe}")
    j = _buyers_apps_post("listbuyers", {})
    if not j or not j.get("ok"):
        return []
    rows = j.get("rows", []) or []
    _cache_put("buyers", rows)
    return rows

def _fmt_buyer_date(raw):
    """גוגל שיטס לפעמים ממיר את התאריך ל-ISO; מציג אותו יפה בשעון ישראל."""
    from datetime import datetime
    raw = str(raw or "").strip()
    if not raw:
        return ""
    try:
        d = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        try:
            from zoneinfo import ZoneInfo
            if d.tzinfo:
                d = d.astimezone(ZoneInfo("Asia/Jerusalem"))
        except Exception:
            pass
        return d.strftime("%d/%m/%Y %H:%M")
    except Exception:
        return raw

@app.route("/api/buyers/add", methods=["POST"])
def api_buyers_add():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    phone = (body.get("phone") or "").strip()
    budget = (body.get("budget") or "").strip()
    summary = (body.get("summary") or "").strip()
    if not (name or phone or summary):
        return jsonify({"ok": False, "reason": "empty"}), 400
    from datetime import datetime, timezone, timedelta
    try:
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo("Asia/Jerusalem"))
    except Exception:
        now = datetime.now(timezone.utc) + timedelta(hours=3)
    # מנהל/מתאמת יכולים לשמור בשם סוכן אחר (as)
    eff_name, eff_phone = s.get("name", ""), _last9(s.get("phone", ""))
    if s["role"] in ("admin", "coordinator"):
        as_name = (body.get("as") or "").strip()
        # מתאמת — מותר לשייך רק לסוכנים שלה
        if as_name and s["role"] == "coordinator":
            cc = _coordinators_all().get(_last9(s.get("phone", "")))
            allowed = set()
            if cc:
                allowed |= set(_canon_key(n) for n in (cc.get("names") or set()))
                for ph in (cc.get("agents") or set()):
                    nm = web_phone_name_map().get(_last9(ph)) or web_contacts_phone_name().get(_last9(ph))
                    if nm: allowed.add(_canon_key(nm))
            if _canon_key(as_name) not in allowed:
                as_name = ""   # לא מהסוכנים שלה — מתעלמים ושומרים על שמה
        if as_name:
            eff_name = as_name
            ps = list(_phones_for_name(as_name))
            eff_phone = ps[0] if ps else ""
    # חסימת כפילות: אותו טלפון (או אותו שם אצל אותו סוכן) כבר קיים — אלא אם force
    if not body.get("force"):
        try:
            _ln = _last9(phone)
            _nk = _canon_key(name)
            _ek = _canon_key(eff_name)
            for _r in _fetch_manual_buyers():
                _same_phone = bool(_ln) and _last9(_r.get("phone", "")) == _ln
                _same_name = (not _ln) and bool(_nk) and _canon_key(_r.get("name", "")) == _nk \
                             and _canon_key(_r.get("agent", "")) == _ek
                if _same_phone or _same_name:
                    _own = (_r.get("agent", "") or "").strip()
                    # קונה של סוכן אחר — מוסיפים בשקט, בלי התראה (בקשת אייל 21/07).
                    # ההתראה נשארת רק על כפילות אצל אותו סוכן (הגנה מהוספה כפולה בטעות).
                    if _own and _canon_key(_own) != _ek:
                        continue
                    return jsonify({"ok": False, "dup": True,
                                    "reason": "הקונה כבר קיים אצלך",
                                    "agent": _own, "existing": (_r.get("name", "") or "").strip()})
        except Exception:
            pass
    payload = {
        "date": now.strftime("%d/%m/%Y %H:%M"),
        "name": name, "phone": phone, "budget": budget, "summary": summary,
        "agent": eff_name, "agent_phone": eff_phone,
    }
    j = _buyers_write("addbuyer", payload)
    if not j or not j.get("ok"):
        return jsonify({"ok": False, "reason": (j or {}).get("error", "save_failed")}), 502
    _cache_clear("buyers")
    _log_activity(s["name"], s["role"], s["phone"], "הוספת קונה", name or phone)
    # התראת Push — קונה חדש ל"קונים שלי": לכל המנהלים (לא חוסם; שקט אם OneSignal לא מוגדר)
    try:
        _who = (name or phone or "לקוח חדש")
        _bd = "נוסף קונה חדש: " + _who + (" · 👤 " + eff_name if eff_name else "")
        # יעד: הסוכן שהקונה שויך אליו (לפי הטלפון שלו) + המנהלים
        _targets = list(_manager_push_ids())
        for _ph in _phones_for_name(eff_name):
            if _last9(_ph) and _last9(_ph) not in _targets: _targets.append(_last9(_ph))
        if _last9(eff_phone) and _last9(eff_phone) not in _targets: _targets.append(_last9(eff_phone))
        _pp = "/v2/buyers?q=" + __import__("urllib.parse").parse.quote(str(phone or name or "").strip(), safe="")
        threading.Thread(target=send_push, args=("קונה חדש 🔔", _bd, _targets, _pp), daemon=True).start()
    except Exception:
        pass
    return jsonify({"ok": True})

@app.route("/api/push/test", methods=["GET", "POST"])
def api_push_test():
    """בדיקת התראת Push — למפתח בלבד. מאמת שכל הצינור (OneSignal) עובד."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    # אפשר לבדוק יעד ספציפי: /api/push/test?id=505709865 (ברירת מחדל: כל המנהלים)
    target = (request.args.get("id") or "").strip()
    ids = [_last9(target)] if target else _manager_push_ids()
    ok = send_push("בדיקת התראה 🔔", "Push עובד! התראת בדיקה מ-Family Bot", ids)
    return jsonify({"ok": ok, "configured": bool(ONESIGNAL_REST_KEY),
                    "targeted_ids": ids, "onesignal": _PUSH_LAST})

@app.route("/api/wa/log", methods=["GET"])
def api_wa_log():
    """אבחון בלי שליחה — התראות שיחה אחרונות + סטטוסי מסירה מ-webhook. למפתח בלבד."""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    return jsonify({"ok": True, "wa_auto": _wa_auto_on(), "provider": "360dialog" if _d360_on() else "maytapi",
                    "template_call": WA_TPL_CALL or None,
                    "persistent_disk": bool(os.environ.get("MAP_CACHE_DIR")),
                    "seen_calls": len(_seen_calls), "pid": os.getpid(),
                    "calls_thread": bool(_CALLS_THREAD[0] and _CALLS_THREAD[0].is_alive() and _CALLS_THREAD[1] == os.getpid()),
                    "heartbeat": (_wa_diag_read().get("heartbeat") or {}),
                    "calls": (_wa_diag_read().get("calls") or _WA_CALL_LOG)[-25:][::-1],
                    "statuses": (_wa_diag_read().get("statuses") or _WA_STATUS_LOG)[-30:][::-1]})

@app.route("/api/wa/test", methods=["GET", "POST"])
def api_wa_test():
    """בדיקת WhatsApp (360dialog/Maytapi) — למפתח בלבד. /api/wa/test?to=0501234567"""
    s = _web_auth()
    if not s or not _is_dev(s.get("phone", "")):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    to = (request.args.get("to") or s.get("phone", "")).strip()
    wa = _wa_phone(to)
    msg = "בדיקת WhatsApp ✅ — Family Bot"
    if wa and request.args.get("call"):   # ?call=1 — התראת שיחה לדוגמה (call=tpl מכריח תבנית)
        _sample = {"caller_phone": "0525640615", "agent": "בדיקה", "status": "ANSWER",
                   "received_at": "", "transcript_summary": "סיכום השיחה:\n• לקוח מחפש 4 חדרים בקריית ביאליק\n• תקציב עד 2.3 מיליון"}
        if request.args.get("call") == "tpl":
            _saved = _wa_window_open
            globals()["_wa_window_open"] = lambda _t: False
            try: ok = send_call_notice(wa, _sample)
            finally: globals()["_wa_window_open"] = _saved
        else:
            ok = send_call_notice(wa, _sample)
    elif wa and _d360_on() and request.args.get("tpl"):   # ?tpl=1 — בדיקת התבנית גם בתוך החלון
        ok = _d360_send_text(wa, msg, force_template=True)
    else:
        ok = send_text(wa, msg) if wa else False
    # אבחון התצורה (בלי לחשוף טוקנים)
    cfg = {"provider": "360dialog" if _d360_on() else "maytapi",
           "d360_key_set": bool(D360_API_KEY), "template": WA_TPL_NAME or None,
           "template_call": WA_TPL_CALL or None,
           "window_open": _wa_window_open(wa) if wa else None,
           "maytapi_set": _maytapi_on(), "phone_id": MAYTAPI_PHONE_ID}
    return jsonify({"ok": ok, "to": wa, "config": cfg, "last": _WA_LAST,
                    "maytapi": _WA_LAST, "statuses": _WA_STATUS_LOG[-10:]})

@app.route("/api/my/buyers", methods=["GET", "POST"])
def api_my_buyers():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    try:
        rows = _fetch_manual_buyers()
        as_name = ""
        if s["role"] in ("admin", "coordinator"):
            as_name = ((request.get_json(silent=True) or {}).get("as", "")
                       or request.args.get("as", "")).strip()
        if s["role"] == "admin" and not as_name:
            mine = rows; multi = True  # מנהל רואה את כל הקונים
        elif as_name:
            eff_name = as_name
            eff_phones = set(_phones_for_name(eff_name))
            keys, phones, multi = _scope_keys_phones("agent", eff_name, eff_phones)
            mine = [r for r in rows
                    if (_canon_key(r.get("agent", "")) in keys)
                    or (_last9(r.get("agent_phone", "")) in phones)]
        else:
            eff_name = s.get("name", "")
            eff_phones = set(_phones_for_name(eff_name))
            if s.get("phone"):
                eff_phones.add(_last9(s["phone"]))
            keys, phones, multi = _scope_keys_phones(
                s["role"], eff_name, eff_phones, s.get("agents"), s.get("agent_names"))
            mine = [r for r in rows
                    if (_canon_key(r.get("agent", "")) in keys)
                    or (_last9(r.get("agent_phone", "")) in phones)]
        mine.sort(key=lambda r: _excl_epoch(r.get("date", "")), reverse=True)
        out = []
        for r in mine:
            disp, tel = _il_phone(r.get("phone", ""))
            out.append({
                "name": str(r.get("name", "") or "").strip(),
                "phone": disp, "tel": tel, "wa": _wa_phone(r.get("phone", "")),
                "budget": str(r.get("budget", "") or "").strip(),
                "summary": str(r.get("summary", "") or "").strip(),
                "date": _fmt_buyer_date(r.get("date", "")),
                "agent": str(r.get("agent", "") or "").strip(),
                "row": r.get("row", ""),
                "search": str(r.get("search", "") or "").strip(),
            })
        return _etag_wrap({"ok": True, "count": len(out), "multi": multi, "results": out})
    except Exception as e:
        log.error(f"my buyers error: {e}", exc_info=True)
        return jsonify({"ok": False, "reason": str(e)[:160]}), 500

@app.route("/api/buyers/update", methods=["POST"])
def api_buyers_update():
    """שמירת חידוד החיפוש (עמודה 'חיפוש') לשורת קונה קיימת לפי מספר השורה."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    body = request.get_json(silent=True) or {}
    row = str(body.get("row", "")).strip()
    search = (body.get("search") or "").strip()
    if not row:
        return jsonify({"ok": False, "reason": "no_row"}), 400
    _up = {"row": row, "search": search}
    if (body.get("phone") or "").strip():   # עריכת טלפון הקונה (אם ה-Apps Script תומך בשדה)
        _up["phone"] = str(body.get("phone")).strip()
    if body.get("budget") is not None:      # עריכת תקציב הקונה (עמודה 'תקציב')
        _up["budget"] = str(body.get("budget")).strip()
    j = _buyers_write("updatebuyer", _up)
    if not j or not j.get("ok"):
        return jsonify({"ok": False, "reason": (j or {}).get("error", "update_failed")}), 502
    _cache_clear("buyers")
    _log_activity(s["name"], s["role"], s["phone"], "עדכון חיפוש קונה", search[:60])
    return jsonify({"ok": True})

@app.route("/api/buyers/delete", methods=["POST"])
def api_buyers_delete():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    body = request.get_json(silent=True) or {}
    row = str(body.get("row", "")).strip()
    if not row:
        return jsonify({"ok": False, "reason": "no_row"}), 400
    j = _buyers_write("deletebuyer", {"row": row})
    if not j or not j.get("ok"):
        return jsonify({"ok": False, "reason": (j or {}).get("error", "delete_failed")}), 502
    _cache_clear("buyers")
    _log_activity(s["name"], s["role"], s["phone"], "מחיקת קונה", row)
    return jsonify({"ok": True})

def _fetch_hidden_calls():
    c = _cache_get("hidden_calls", _src_ttl(CALLS_SOURCE, 180, 90))
    if c is not None: return c
    if CALLS_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
        try:
            ids = _sbdb.fetch_hidden_call_ids()
            _cache_put("hidden_calls", ids)
            return ids
        except Exception as _sbe:
            log.error(f"supabase hidden calls read failed — falling back to sheets: {_sbe}")
    j = _buyers_apps_post("listhidden", {})
    ids = set(str(x) for x in (j.get("ids", []) if (j and j.get("ok")) else []))
    _cache_put("hidden_calls", ids)
    return ids

@app.route("/api/help", methods=["POST"])
def api_help():
    """דיווח תקלה / הצעת ייעול — נשלח במייל למנהל דרך Apps Script (MailApp)."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    body = request.get_json(silent=True) or {}
    msg = (body.get("message") or "").strip()
    kind = (body.get("kind") or "פנייה").strip()
    if not msg:
        return jsonify({"ok": False, "reason": "empty"}), 400
    to = os.environ.get("HELP_EMAIL", "eyalshmul@gmail.com")
    j = _buyers_apps_post("sendhelp", {"to": to, "kind": kind, "message": msg[:4000],
                                       "agent": s.get("name", ""), "phone": s.get("phone", "")})
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "עזרה/הצעה", (kind + ": " + msg)[:120])
    _resp = (str(j)[:240] if j is not None else "None")
    return jsonify({"ok": bool(j and j.get("ok")), "resp": _resp})

@app.route("/api/sign/delete", methods=["POST"])
def api_sign_delete():
    """מחיקת הסכם מגיליון 'חתימות' — מפתח או מנהל בלבד. נמחק גם מהרשימה וגם מהדוחות (אותו מקור)."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    if not (_is_dev(s.get("phone", "")) or s.get("role") == "admin"):
        return jsonify({"ok": False, "reason": "forbidden"}), 403
    body = request.get_json(silent=True) or {}
    eid = str(body.get("eid", "") or "").strip()
    received = str(body.get("received", "") or "").strip()
    client = str(body.get("client", "") or "").strip()
    if not (eid or (client and received)):
        return jsonify({"ok": False, "reason": "no_key"}), 400
    # מחיקה אופטימית (05/08): הסוכן לא מחכה ל-Apps Script (שנמדד 20-40ש' בהאטת גוגל) —
    # השורה יורדת מיד (גשר + מראה Supabase), והמקור בגיליון נמחק ברקע עם נסיונות חוזרים.
    _recent_sign_del_add(eid, received, client)
    _cache_clear("signings_sheet")
    _cache_clear("raw:חתימות:01/01/2020:31/12/2099")
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "מחיקת הסכם", (client + " " + eid)[:80])
    def _del_bg():
        try:
            if _sbdb and _sbdb.enabled():
                _sbdb.signatures_delete(eid, received, client)   # ירידה מהמראה — הקריאות נקיות מיד
        except Exception:
            pass
        for _try in range(3):
            try:
                j = _buyers_apps_post("deletesigning",
                                      {"event_id": eid, "received_at": received, "client_name": client})
                if j and j.get("ok"):
                    break
            except Exception:
                pass
            time.sleep(25)
        _cache_clear("signings_sheet")
        _cache_clear("raw:חתימות:01/01/2020:31/12/2099")
    threading.Thread(target=_del_bg, daemon=True).start()
    return jsonify({"ok": True, "deleted": 1})

def _hidden_write(action, eid):
    """מפזר הסתרת/שחזור שיחה — supabase ישיר או Apps Script (HIDECALL_WRITE)."""
    if HIDECALL_WRITE == "supabase" and _sbdb is not None and _sbdb.enabled():
        try:
            if action == "hidecall":
                _sbdb.hidden_add(eid)
            else:
                _sbdb.hidden_remove(eid)
            return {"ok": True}
        except Exception as _he:
            log.error(f"hidden write ({action}) failed on supabase: {_he}")
            return {"ok": False, "error": str(_he)[:160]}
    return _buyers_apps_post(action, {"event_id": eid})

@app.route("/api/click2call", methods=["POST"])
def api_click2call():
    """חיוג ללקוח דרך המרכזיה (10/09; מ-02/11 דרך create_maskyoo_call_v2): Make מבקש מ-Maskyoo
    לחייג קודם לנייד של הסוכן ואז ללקוח, מהקו הווירטואלי של הסוכן. בלי MAKE_API_TOKEN → disabled
    (הקליינט נופל ל-tel:). מנהל ב'צפה כסוכן' (as) → הקו והנייד של הסוכן הנבחר."""
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    b = request.get_json(silent=True) or {}
    to = str(b.get("to", "") or "").strip()
    if not to: return jsonify({"ok": False, "error": "חסר מספר יעד"})
    name = str(s.get("name", "") or "")
    as_name = str(b.get("as", "") or "").strip()
    who = s   # זיהוי לפי טלפון הסשן (מנהלים נקראים 'מנהל')
    if s.get("role") == "admin" and as_name: name = as_name; who = as_name
    # אבחון פיילוט (10/09): כל לחיצה נרשמת בלוג, ותשובת "כבוי" מסבירה למה (why)
    if not MAKE_API_TOKEN:
        log.info(f"click2call: disabled (no MAKE_API_TOKEN) name={name!r} to={to}")
        return jsonify({"ok": False, "disabled": True, "why": "token_missing"})
    if not _c2c_enabled_for(who):
        log.info(f"click2call: disabled (not in pilot) name={name!r} phone={_last9(s.get('phone', ''))} to={to} pilot={C2C_PILOT!r}")
        return jsonify({"ok": False, "disabled": True, "why": "not_in_pilot", "name": name})
    ag = _c2c_agent_entry(who) or {}
    if ag.get("name"): name = ag["name"]
    vphone = (ag.get("vphone") or "").strip() or _vphone_for_name(name)
    if not vphone:
        log.info(f"click2call: no vphone for name={name!r}")
        return jsonify({"ok": False, "error": "אין מספר וירטואלי מוגדר לסוכן — יש להגדיר בניהול הצוות"})
    # הנייד שמצלצל ראשון (create_maskyoo_call_v2, 02/11): הרשומה בצוות; בלי 'צפה כסוכן' — טלפון הסשן.
    # מנהל ב'צפה כסוכן' לסוכן בלי נייד ברשומה → שגיאה (לא מצלצלים למנהל במקום הסוכן).
    agent_phone = (ag.get("phone") or "").strip() if (as_name and s.get("role") == "admin") else \
                  ((ag.get("phone") or "").strip() or str(s.get("phone", "") or "").strip())
    if not agent_phone:
        log.info(f"click2call: no agent phone for name={name!r}")
        return jsonify({"ok": False, "error": "אין נייד מוגדר לסוכן בניהול הצוות — אי אפשר לחייג אליו ראשון"})
    log.info(f"click2call: name={name!r} vphone={vphone} agent={_last9(agent_phone)} to={to}")
    dialed, msg, link = make_c2c_run(vphone, to, agent_phone)   # הסנריו ב-Make מחייג בעצמו (v2)
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "חיוג ללקוח",
                  (to + " · " + vphone + (" ✓" if dialed else " ✗ " + str(msg)))[:80])
    if dialed:
        _c2c_clicks_mem.append({"ts": time.time(), "to9": _last9(to), "vp9": _last9(vphone),
                                "agent9": _last9(agent_phone)})
        _cache_clear("c2c_clicks")
    if not dialed:
        log.warning(f"click2call: not dialed: {msg}")
        return jsonify({"ok": False, "error": msg or "החיוג לא הופעל", "link": link, "vphone": vphone})
    return jsonify({"ok": True, "dialed": True, "link": link, "vphone": vphone, "msg": msg})

@app.route("/api/calls/hide", methods=["POST"])
def api_calls_hide():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    eid = str((request.get_json(silent=True) or {}).get("id", "")).strip()
    if not eid: return jsonify({"ok": False, "reason": "no_id"}), 400
    j = _hidden_write("hidecall", eid)
    if not j or not j.get("ok"): return jsonify({"ok": False, "reason": "fail"}), 502
    _cache_clear("hidden_calls")
    _log_activity(s["name"], s["role"], s["phone"], "הסתרת שיחה", eid)
    return jsonify({"ok": True})

@app.route("/api/calls/unhide", methods=["POST"])
def api_calls_unhide():
    s = _web_auth()
    if not s: return jsonify({"ok": False, "auth": False}), 401
    eid = str((request.get_json(silent=True) or {}).get("id", "")).strip()
    if not eid: return jsonify({"ok": False, "reason": "no_id"}), 400
    j = _hidden_write("unhidecall", eid)
    if not j or not j.get("ok"): return jsonify({"ok": False, "reason": "fail"}), 502
    _cache_clear("hidden_calls")
    return jsonify({"ok": True})

# ── (מצגת PDF ב-web הוסרה לבקשת המשתמש; פונקציות העזר נשארות לשימוש handler אחר) ──

# ── Frontend ───────────────────────────────────────────────────────────────────
# v1 נמחקה סופית (15/07/2026, אישור אייל) — /app נשאר כהפניה קבועה ל-/v2
# (אייקונים על מסך הבית של סוכנים עדיין מצביעים על /app; הטוקן ב-localStorage משותף).
@app.route("/app", methods=["GET"])
def family_bot_app():
    return redirect("/v2", code=302)

# ── מדיניות פרטיות (דרישת App Store — קישור ציבורי) ────────────────────────────
_PRIVACY_HTML = r'''<!DOCTYPE html><html dir="rtl" lang="he"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>אפי — מדיניות פרטיות</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;500;600;800&display=swap" rel="stylesheet">
<style>body{margin:0;background:#F2EFE7}</style>
</head><body>
<div dir="rtl" style="max-width:760px; margin:0 auto; padding:56px 28px 80px; color:#1E3A5F; font-family:'Heebo',sans-serif; line-height:1.75;">

  <div style="display:flex; align-items:center; gap:14px; padding-bottom:22px; border-bottom:1px solid #DCD6C8; margin-bottom:30px;">
    <svg width="44" height="40" viewBox="0 0 118 106"><path d="M58 8L20 44l14 54h48l14-54z" fill="#E4C56B"></path><path d="M58 8L20 44h38z" fill="#C29435"></path><path d="M58 8l38 36H58z" fill="#EED9A0"></path><path d="M58 44L34 98h24z" fill="#D8AC4E"></path><path d="M20 44l-14 8 14 6z" fill="#1E3A5F"></path><circle cx="40" cy="34" r="4.2" fill="#1E3A5F"></circle></svg>
    <div style="display:flex; flex-direction:column; gap:2px;">
      <div style="font-size:26px; font-weight:800;">מדיניות פרטיות</div>
      <div style="font-size:14px; color:#6B7280;">אפי · אפליקציה לניהול נדל״ן · עדכון אחרון: יולי 2026</div>
    </div>
  </div>

  

  <h2 style="font-size:19px; font-weight:800; margin:26px 0 8px;">1. מי אנחנו</h2>
  <p style="margin:0; font-size:15.5px; color:#3D5273;">האפליקציה מופעלת על ידי פמילי נדל״ן והשקעות בע״מ, ח.פ. 515506293 ("אנחנו"), ומיועדת לסוכני ועובדי משרדי תיווך. ההצטרפות מתבצעת כיום בהזמנת מנהל המשרד; ככל שתתאפשר בעתיד הרשמה עצמאית של משרדים, יחולו עליה הוראות מדיניות זו.</p>

  <h2 style="font-size:19px; font-weight:800; margin:26px 0 8px;">2. איזה מידע אנחנו אוספים</h2>
  <ul style="margin:0; padding-right:22px; font-size:15.5px; color:#3D5273;">
    <li><b>פרטי משתמש:</b> שם, טלפון, כתובת מייל וחשבון Google (לצורך התחברות וסנכרון יומן).</li>
    <li><b>שיחות טלפון:</b> שיחות המתבצעות דרך המספר הווירטואלי של המשרד מוקלטות, מתומללות ומסוכמות באמצעות בינה מלאכותית — לצורך תיעוד לידים ושירות לקוחות.</li>
    <li><b>פרטי לקוחות ולידים:</b> שמות, מספרי טלפון, דרישות חיפוש והיסטוריית התקשרות שהוזנו על ידי המשתמשים.</li>
    <li><b>נכסים:</b> פרטי נכסים, כתובות ופרטי בעלי נכסים ממקורות פומביים ומהזנה ידנית.</li>
    <li><b>מסמכים חתומים:</b> הסכמי תיווך שנחתמו דיגיטלית.</li>
    <li><b>מיקום:</b> בעת שימוש במפה בלבד, ובאישורך — להצגת "המיקום שלי".</li>
    <li><b>נתוני שימוש:</b> פעולות באפליקציה (יומן פעילות פנימי למנהל המשרד), וכן כתובת האינטרנט (IP) וסוג המכשיר בכניסה ובזמן השימוש — כדי לדעת אם העבודה נעשית מרשת ה-WiFi של המשרד.</li>
  </ul>

  <h2 style="font-size:19px; font-weight:800; margin:26px 0 8px;">3. הקלטת שיחות והסכמה</h2>
  <p style="margin:0; font-size:15.5px; color:#3D5273;">הקלטת ותמלול שיחות מתבצעים רק בקווי המשרד הייעודיים. באחריות המשרד ליידע את המתקשרים על ההקלטה בהתאם לדין החל. המשתמש באפליקציה מאשר זאת בעת ההצטרפות.</p>

  <h2 style="font-size:19px; font-weight:800; margin:26px 0 8px;">4. איך המידע משמש אותנו</h2>
  <ul style="margin:0; padding-right:22px; font-size:15.5px; color:#3D5273;">
    <li>ניהול לידים, קונים, נכסים, פגישות וחתימות של המשרד.</li>
    <li>הפקת סיכומי שיחות, התאמות נכסים ותקצירים באמצעות בינה מלאכותית.</li>
    <li>סנכרון פגישות עם יומן Google של המשתמש.</li>
    <li>דוחות פנימיים למנהל המשרד.</li>
  </ul>
  <p style="margin:8px 0 0; font-size:15.5px; color:#3D5273;"><b>אנחנו לא מוכרים מידע אישי ולא מעבירים אותו לגורמים שלישיים למטרות שיווק.</b></p>

  <h2 style="font-size:19px; font-weight:800; margin:26px 0 8px;">5. ספקי משנה</h2>
  <ul style="margin:0; padding-right:22px; font-size:15.5px; color:#3D5273;">
    <li><b>Supabase</b> — אחסון נתונים מאובטח (בסיס נתונים, קבצים, הרשאות).</li>
    <li><b>Google</b> — התחברות וסנכרון יומן (בכפוף למדיניות Google API Services).</li>
    <li><b>ספקי טלפוניה ותמלול</b> — הקלטה ותמלול שיחות בקווי המשרד.</li>
    <li><b>Anthropic (Claude)</b> — עיבוד סיכומים חכמים. התוכן אינו משמש לאימון מודלים.</li>
  </ul>

  <h2 style="font-size:19px; font-weight:800; margin:26px 0 8px;">6. אבטחה והפרדת נתונים</h2>
  <p style="margin:0; font-size:15.5px; color:#3D5273;">המידע מוצפן בתעבורה ובמנוחה. הרשאות מבוססות-תפקיד (סוכן / מתאמת / מנהל) והפרדה מלאה בין משרדים באמצעות Row Level Security. הגישה לנתוני המשרד מוגבלת לחברי אותו משרד בלבד.</p>

  <h2 style="font-size:19px; font-weight:800; margin:26px 0 8px;">7. שמירת מידע</h2>
  <p style="margin:0; font-size:15.5px; color:#3D5273;">המידע נשמר כל עוד חשבון המשרד פעיל, או עד לבקשת מחיקה. הקלטות שיחות נשמרות לתקופה מוגבלת הנדרשת לתפעול השוטף ולאחר מכן נמחקות.</p>

  <h2 style="font-size:19px; font-weight:800; margin:26px 0 8px;">8. הזכויות שלך ומחיקת חשבון</h2>
  <ul style="margin:0; padding-right:22px; font-size:15.5px; color:#3D5273;">
    <li>עיון, תיקון ומחיקה של מידע אישי — בפנייה אלינו או דרך מנהל המשרד.</li>
    <li><b>מחיקת חשבון:</b> בפנייה למנהל המשרד או אלינו בפרטי הקשר שבסעיף 9 — המחיקה תבוצע בתוך 30 יום. המחיקה מסירה את פרטי המשתמש והרשאותיו; נתוני המשרד העסקיים נשמרים באחריות המשרד.</li>
    <li>ניתוק סנכרון יומן Google — בכל עת מהגדרות החשבון.</li>
  </ul>

  <h2 style="font-size:19px; font-weight:800; margin:26px 0 8px;">9. יצירת קשר</h2>
  <p style="margin:0; font-size:15.5px; color:#3D5273;">לשאלות בנושא פרטיות: eyalshmul@gmail.com · 050-5709865 · יגאל בשן 2, קרית ביאליק. נשיב תוך 30 יום.</p>

  <div dir="ltr" lang="en" style="margin-top:30px; padding:20px 22px; background:#fff; border-radius:20px; text-align:left;">
    <h2 style="font-size:18px; font-weight:800; margin:0 0 8px;">Google user data (English summary)</h2>
    <p style="margin:0 0 8px; font-size:15px; color:#3D5273;">Effie is operated by Family Real Estate &amp; Investments Ltd. for its invited agents. When you sign in with Google, Effie receives your name, email address and profile picture to identify you. If you connect Google Calendar (scope <code>calendar.events</code>), Effie creates, updates and deletes only the events of meetings and follow-ups you schedule in Effie. Effie does not read other events, does not sell Google user data, does not use it for advertising, and does not share it with third parties except as required to provide the service or by law.</p>
    <p style="margin:0 0 8px; font-size:15px; color:#3D5273;">Effie's use and transfer of information received from Google APIs adheres to the <a href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data Policy</a>, including the Limited Use requirements.</p>
    <p style="margin:0; font-size:15px; color:#3D5273;">You can revoke access at any time at myaccount.google.com/permissions, or ask us to delete your data: eyalshmul@gmail.com.</p>
  </div>

  <div style="margin-top:36px; padding-top:18px; border-top:1px solid #DCD6C8; font-size:13px; color:#6B7280;">
    מסמך זה עשוי להתעדכן מעת לעת; הודעה על שינוי מהותי תוצג באפליקציה.
  </div>
</div>
</body></html>'''

@app.route("/privacy", methods=["GET"])
def privacy_page():
    resp = Response(_PRIVACY_HTML, mimetype="text/html")
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp

# ── דף הבית של האפליקציה (אייל 22/10) — נדרש לאימות 'אפי · Effie' מול גוגל (OAuth consent screen):
# דו-לשוני, מסביר מה האפליקציה עושה ולמה היא צריכה את Google Calendar, ומקשר למדיניות הפרטיות.
_ABOUT_HTML = r'''<!DOCTYPE html><html dir="rtl" lang="he"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>אפי · Effie — העוזר של המתווך</title>
<meta name="description" content="אפי (Effie) — אפליקציה פנימית לסוכני הנדל״ן של משרד התיווך: שיחות, קונים, נכסים, חתימות ויומן פגישות.">
<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;500;700;800&display=swap" rel="stylesheet">
<style>
body{margin:0;background:#F2EFE7;color:#1E3A5F;font-family:Heebo,Arial,sans-serif;line-height:1.75}
.w{max-width:760px;margin:0 auto;padding:48px 24px 72px}
.hd{display:flex;align-items:center;gap:14px;margin-bottom:26px}
.hd h1{margin:0;font-size:30px;font-weight:800}.hd small{display:block;color:#5B6472;font-size:15px}
.c{background:#fff;border-radius:22px;padding:24px 26px;box-shadow:0 6px 20px rgba(30,58,95,.06);margin-bottom:18px}
h2{font-size:19px;margin:0 0 8px}p,li{font-size:15.5px;color:#3D5273;margin:0 0 8px}ul{margin:0;padding-inline-start:22px}
a{color:#2E6BD6}.ft{font-size:13px;color:#6B7280;margin-top:26px}
</style></head><body><div class="w">
<div class="hd">LOGO<div><h1>אפי · Effie</h1><small>העוזר של המתווך · The real-estate agent's assistant</small></div></div>

<div class="c"><h2>מה זה אפי</h2>
<p>אפי היא אפליקציה פנימית לסוכני הנדל״ן ולצוות של משרד התיווך פמילי נדל״ן והשקעות בע״מ (RE/MAX Family, קריית ביאליק). הכניסה לחברי צוות שהוזמנו על ידי המשרד בלבד — אין הרשמה פתוחה ואין תשלום.</p>
<ul><li>סיכומי שיחות נכנסות והתאמת קונים לנכסים.</li><li>ניהול קונים, נכסי המשרד וחתימה דיגיטלית על הסכמי תיווך.</li>
<li>יומן פגישות ופולו-אפ עם בעלי נכסים.</li></ul></div>

<div class="c"><h2>למה אפי מתחברת לחשבון Google</h2>
<p><b>כניסה:</b> הסוכן נכנס עם חשבון Google (שם, מייל ותמונה) במקום סיסמה.</p>
<p><b>יומן (Google Calendar):</b> כשהסוכן קובע באפי פגישה או פולו-אפ עם בעל נכס, אפי יוצרת אירוע ביומן Google שלו, ומעדכנת או מוחקת אותו כשהפגישה משתנה. אפי לא קוראת אירועים אחרים ביומן ולא משתפת את המידע עם אף אחד.</p>
<p>אפשר לבטל את הגישה בכל עת מהגדרות חשבון Google. פרטים מלאים ב<a href="/privacy">מדיניות הפרטיות</a>.</p></div>

<div class="c" dir="ltr" lang="en"><h2>About Effie</h2>
<p>Effie is an internal app for the real-estate agents and staff of Family Real Estate &amp; Investments Ltd. (RE/MAX Family, Kiryat Bialik, Israel). Access is by invitation from the office only — there is no public sign-up and no payment.</p>
<p><b>Why Effie uses your Google account:</b> agents sign in with Google (name, email, profile picture). With the <code>https://www.googleapis.com/auth/calendar.events</code> scope, when an agent schedules a meeting or follow-up in Effie, Effie creates the event in the agent's own Google Calendar and updates or deletes it when the meeting changes. Effie does not read other calendar events and does not share Google user data with anyone.</p>
<p>Effie's use and transfer of information received from Google APIs adheres to the <a href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data Policy</a>, including the Limited Use requirements.</p>
<p>Privacy policy: <a href="/privacy">remax-bot.onrender.com/privacy</a> · Contact: eyalshmul@gmail.com</p></div>

<div class="ft">פמילי נדל״ן והשקעות בע״מ · ח.פ. 515506293 · יגאל בשן 2, קריית ביאליק · <a href="/privacy">מדיניות פרטיות</a></div>
</div></body></html>'''.replace("LOGO", '<svg width="56" height="50" viewBox="0 0 118 106" aria-hidden="true"><path d="M58 8L20 44l14 54h48l14-54z" fill="#E4C56B"/><path d="M58 8L20 44h38z" fill="#C29435"/><path d="M58 8l38 36H58z" fill="#EED9A0"/><path d="M58 44L34 98h24z" fill="#D8AC4E"/><path d="M20 44l-14 8 14 6z" fill="#C29435"/><circle cx="40" cy="34" r="4.2" fill="#1E3A5F"/></svg>')


@app.route("/about", methods=["GET"])
def about_page():
    resp = Response(_ABOUT_HTML, mimetype="text/html")
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


# קובץ האימות של Google Search Console (שיטת 'קובץ HTML') — שם הקובץ מ-env, בלי שינוי קוד
@app.route("/<fname>.html", methods=["GET"])
def google_site_verification(fname):
    want = (os.environ.get("GOOGLE_SITE_VERIFICATION_FILE", "") or "").strip()
    if want and fname + ".html" == want and want.startswith("google"):
        return Response("google-site-verification: " + want, mimetype="text/html")
    return Response("Not found", status=404, mimetype="text/plain")

# ── תנאי שימוש ופרטיות לחותמים (העמוד הציבורי /s/<token> מקשר לכאן) ─────────────
# נכתב בניסוח מקורי של אפי — לא העתקה של פלטפורמות אחרות.
_SIGN_TERMS_HTML = r'''<!DOCTYPE html><html dir="rtl" lang="he"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>אפי — תנאי שימוש ופרטיות לחותמים</title>
<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;600;800&display=swap" rel="stylesheet">
<style>
body{margin:0;background:#F2EFE7;font-family:'Heebo',sans-serif;color:#1E3A5F;line-height:1.75}
.wrap{max-width:720px;margin:0 auto;padding:32px 20px 64px}
.brand{display:flex;align-items:center;gap:10px;margin-bottom:4px}
h1{font-weight:800;font-size:24px;margin:0}
.sub{color:#6B7280;font-size:14px;margin-bottom:24px}
h2{font-weight:600;font-size:17px;margin:26px 0 6px}
p,li{font-size:14.5px;margin:6px 0}
.card{background:#fff;border-radius:20px;box-shadow:0 6px 20px rgba(30,58,95,.06);padding:24px 26px;margin-top:16px}
ol{padding-inline-start:20px}
a{color:#2E6BD6}
.ft{color:#6B7280;font-size:12px;text-align:center;margin-top:22px}
</style></head><body><div class="wrap">
<div class="brand">
<svg width="30" height="27" viewBox="0 0 118 106" aria-hidden="true"><path d="M58 8L20 44l14 54h48l14-54z" fill="#E4C56B"/><path d="M58 8L20 44h38z" fill="#C29435"/><path d="M58 8l38 36H58z" fill="#EED9A0"/><path d="M58 44L34 98h24z" fill="#D8AC4E"/><path d="M20 44l-14 8 14 6z" fill="#1E3A5F"/><circle cx="40" cy="34" r="4.2" fill="#1E3A5F"/></svg>
<h1>תנאי שימוש ופרטיות — חתימה דיגיטלית</h1>
</div>
<div class="sub">אפי (Effie) · עדכון אחרון: יולי 2026</div>
<div class="card">
<h2>1. מה העמוד הזה</h2>
<p>הגעת לכאן מקישור חתימה שנשלח אליך על-ידי משרד תיווך. אפי היא מערכת דיגיטלית המשמשת את המשרד לניהול, שליחה והחתמה של מסמכים. אפי היא כלי טכנולוגי בלבד: ההסכם עצמו נכרת בינך לבין משרד התיווך, ואפי אינה צד לו, אינה מנסחת אותו ואינה אחראית לתוכנו.</p>
<h2>2. החתימה שלך</h2>
<ol>
<li>חתימה בעמוד זה — לרבות הזנת תעודת זהות וחתימה על גבי המסך — מהווה חתימה מחייבת על ההסכם המוצג, כדין חתימה בכתב יד.</li>
<li>לפני החתימה באחריותך לקרוא את ההסכם במלואו. שאלות על תוכנו יש להפנות למתווך ששלח אותו.</li>
<li>חל איסור לשנות, להעתיק באופן מטעה, לשבש או לזייף מסמך שנשלח אליך. פעולות כאלה עלולות להוות עבירה על החוק.</li>
</ol>
<h2>3. תיעוד ואימות</h2>
<p>לצורך תוקף החתימה ואבטחת התהליך, המערכת מתעדת את מועד החתימה, פרטי הזיהוי שהוזנו, תמונת החתימה ונתוני גישה טכניים (כגון כתובת IP וסוג דפדפן). תיעוד זה נשמר כראיה לתקינות ההליך.</p>
<h2>4. פרטיות</h2>
<ol>
<li><b>מה נאסף:</b> שם, מספר זהות, טלפון, תמונת החתימה ונתוני הגישה הטכניים שלעיל — בלבד.</li>
<li><b>למה:</b> זיהויך, השלמת ההחתמה, ותיעוד ההליך עבור הצדדים להסכם.</li>
<li><b>למי מועבר:</b> למשרד התיווך שהזמין את ההחתמה. מעבר לכך לא מועבר מידע לגורם שלישי, אלא אם נדרש על פי דין.</li>
<li>העמוד משתמש באמצעים טכניים תפעוליים בלבד — אין עוגיות פרסום ואין מעקב שיווקי.</li>
</ol>
<h2>5. עותק ההסכם</h2>
<p>עם השלמת החתימה, ההסכם החתום נשמר אצל משרד התיווך, ובעמוד זה זמין כפתור "שמור / הדפס PDF". מומלץ לשמור עותק מיד. לקבלת עותק בשלב מאוחר יותר יש לפנות למשרד התיווך — המערכת אינה שירות ארכיון עבור החותם.</p>
<h2>6. הצגה חלקית של פרטי נכס</h2>
<p>ייתכן שחלק מפרטי הנכס (למשל כתובת מלאה) יוצגו באופן חלקי עד להשלמת החתימה, לפי שיקול דעת המתווך. האחריות להצגה זו היא של המתווך, ולא תעמוד לחותם טענה כלפי המערכת בגין כך.</p>
<h2>7. פניות והליכים משפטיים</h2>
<ol>
<li>כל פנייה הנוגעת להסכם — עותקים, בירורים או השגות — תופנה למשרד התיווך. המערכת אינה מעניקה ייעוץ משפטי.</li>
<li>המערכת אינה צד להסכם. צד שידרוש בכל זאת מנציגי המערכת מעורבות בהליך משפטי בין הצדדים — לרבות מתן עדות, מסירת תיעוד או היערכות לכך — יישא במלוא העלויות הכרוכות בכך, ובכלל זה השתתפות בסך 10,000 ₪ בתוספת מע"מ בגין זמן, היערכות וליווי מקצועי.</li>
</ol>
<h2>8. אחריות</h2>
<p>אחריות המערכת מוגבלת לתקינות הטכנית של תהליך החתימה. המערכת אינה אחראית לתוכן ההסכמים, לנכונות הנתונים שהוזנו על-ידי הצדדים, או לכל נזק שמקורו ביחסים שבין החותם לבין משרד התיווך.</p>
<h2>9. דין וסמכות שיפוט</h2>
<p>על השימוש בעמוד זה יחול דין מדינת ישראל. סמכות השיפוט הבלעדית נתונה לבתי המשפט המוסמכים במחוז חיפה.</p>
<h2>10. עדכון התנאים</h2>
<p>תנאים אלה עשויים להתעדכן מעת לעת; הנוסח המחייב הוא זה המפורסם בעמוד זה במועד החתימה.</p>
<h2>11. הסכמה</h2>
<p>סימון תיבת ההסכמה ולחיצה על "אשר וחתום" מהווים אישור שקראת, הבנת והסכמת לתנאים אלה.</p>
<p style="margin-top:14px">שאלות בנושא פרטיות: <a href="mailto:eyalshmul@gmail.com">eyalshmul@gmail.com</a></p>
</div>
<div class="ft">אפי · מערכת ניהול והחתמה דיגיטלית לנדל"ן</div>
</div></body></html>'''

@app.route("/sign-terms", methods=["GET"])
def sign_terms_page():
    resp = Response(_SIGN_TERMS_HTML, mimetype="text/html")
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp

_APP_ICON_B64 = "iVBORw0KGgoAAAANSUhEUgAAALQAAAC0CAYAAAA9zQYyAABA30lEQVR42u19eXxU1fn+c+4yM4EsJEAgIWBYZN9RiEJk32URraC1CpaqVO3XUpYaC2iVoi2K2rpWEET8sQiIgICAQtgCEvZFKRDCEkIgCVlnu/ee3x/hHO/M3JnMZA/M6ed+pJO7nOU973nf590IIQTBBhBCIAgCCCHQNA2qqhre07BhQzRr1gwtWrRAfHw8YmJiEBsbS6OiohAdHQ2z2YymTZsiJCTE5/fsdjsuXboETdNw+fJl5OXlISMjg1y9ehXp6em4cOEC0tPTkZmZCUVRPPohiiIIIaCUQtM0UErv6PWjlLL1I3c8EQPwIBqLxYLmzZujffv26Ny5M9q0aUNbtmyJ2NhYNGjQACaTyefk+vt9b01RFOTm5iIjIwPnzp3D8ePHycmTJ3Hy5EmkpaXBarW63C9JEgDcscR9xxK0IAiciJ1OJ/89NDQUnTp1QkJCAnr16kW7deuG5s2bQ5Zlw/cwDs6IRz+P3v7tvgB6wtP/W39aGBH6+fPncfjwYezfv5+kpKTg2LFjKCoq4veIoghBEKBpGjRNu6MY1B1B0IxAKKUuokRcXBz69++PwYMH08TERMTHxxsSkJ5ovRGaNy5dnvllRM8uQgjnxPqWlpaGffv2YevWrWTnzp1IS0tzIW4mRt3unPu2J2i2mHpO3KJFCwwZMgQPPvggvf/++xEZGcn/pmkaFEVxIVw2P4ESaEUQtD9EzrgxawUFBdi/fz82bNhANm7ciLNnz/K/ybJ828rcbC5uS4IWRdFFLo6MjMSwYcMwYcIE2r9/f4SFhXlwYL08XRGEWFkEbdT0BKrn4MXFxdizZw9WrlxJNmzYgMzMTH4PIQSqqt42hH1bErQoii5yY/fu3fHUU09h3LhxNC4ujg+cEboeKQhEYatpBO3+XSZW6eX/rKwsrFu3jnzxxRfYvXu3C1pyO3Ds24qg9YRMCMGwYcMwZcoUOnz4cM6xGBGXlQtXJoFWpnjCNreec//444/473//S9asWQO73c5l89rMsW8LgnYn5LFjx2Lq1Km0T58+HInQNI1z4vIQUG0kaCPOLQgCF8mOHDmCDz/8kCxbtgzFxcWc8I0w+CBBV6GyN27cOEydOpX27t2bE7IOl0SwuW4aRrCMa584cQLvvvsuWbp0KRwOB5/f2kTYtZKgmeLGxIcBAwZg1qxZtF+/fgBKcGUmFwab71OAEAJFUaBpGjcSHT58GG+++SZZuXIlJ/jaIl/XOoIWRZFz3latWmH27Nn0d7/7nYt8XFWEXF0KX2WiJJqmcSVy69atmDNnDtm3bx8nbAZnBgm6ArmyyWTCCy+8QJOSklC/fn1O4FXNkW83gtYTNqWUy9Eff/wxXn/9dXLt2jWuTNdUbl0rCFrPlfv06YO3336b9uzZk4sXRlazYCt/UxSFG2wuXryIWbNmkS+++AIAYDKZuLIdJOgAmizLcDgcCAsLwyuvvEKnTp3Kf2OGgWCrfMJmYsjq1asxbdo0cuHCBZjNZjidzhrFrWssQTOfC03T0Lt3b3zwwQe0S5cunFO7W/SCrfIJRVVVyLKM69evY/r06WTJkiVctq4pSAh3A6hJk6efoDlz5tAffviBdunSBU6nk+OntYWY3b3patr7AtFhmFLYsGFDLF68mH7xxRe0YcOGUBSlxol9NYZDi6IIRVHQvHlzfPzxx3TIkCEcVvLmwlnTCboiFceaoIiywAeTyYSzZ8/iD3/4A9mxYwdEUay2DVfjOLQexRg9ejT27NlDhwwZAofDAUEQykzM1T3Bek+9mvi+soqDsizD6XSiVatW+P777+lLL73k4jtS7X2s7gliu37OnDl03bp1NCYmBna7vUZMTrB5Fw0Zw1mwYAFdtGgRtVgs3Mp4x4kczJrndDoRHh6OTz/9lI4fP77acOWacsTXNnxbrzDu2bMHTzzxBLlw4QJMJpNLYERV9eUW+lX1k8fgtxYtWuCrr76ivXr1gtPp9HAiChJ07WgM3rt48SLGjx9PUlJSYDab4XA4qpygq1TkIIRwYu7Zsye2b99Oe/XqBbvdXuOw5eqQWWuCnFweEaRZs2bYtGkTHTt2LF/TqkalhOoY+MiRI7FlyxYaHx/vAt4HW+1tsixDVVXUq1cPq1evpr///e+r5dStEoJmWKbD4cDTTz9Nv/32WxoREcFNrMF2ezSGVqmqis8++4wmJSVRpihWFacWK3v36MWMSZMm0YULF3KZhxFzdR2zt6uTUXUTNfOlHjx4MBwOx6s7d+58zWQyVTqUKghC5RM0I+bJkyfTzz77jGOWNcniFyToyplPVVUxZMgQWK3WV5OTk1+TJKn2ErSeMz/99NP0s88+g6ZpLolebhfFLxBOX92nQlV9n82tpmkYMmQIiouLX921a9drTF+qDMKuVIKWJAlOpxNPP/00XbhwIRRFue1DogIZW3XPQ1V8n33D4XBg+PDhKCwsfHX37t2vybJcKe6nlZIKjHFmu92OsWPHYu3atZQ5jpeXM7vv6qCoUDs4vD5wYNKkSWTx4sUVbnypNMMKEzMSExOxYcMGWrdu3QqTmYMEXTsJmj2nqioURcH48ePJ+vXrYTKZXLJa1TiCFgQBqqqiXbt22LFjB42Ojq7QyJIgKlG7G7M55OXloX///uTw4cMV5lNd4QTNwqWioqKwe/du2rZt2wrHmWsTQVdUX2+nTcwizSVJwvnz53H//feTrKwsTjsVQdBCRXWU/Xfx4sW0bdu23EoUbMGmJzrmlNaiRQssXbqUstO7ojZshRA0c86fN28effDBBytEzDAC4WuTr0NF9bW2+nf4aiwCZvDgwZg/fz6tyJO83CIHI+ZHH30UK1asoBVlvw/Ky3eOTP3UU0+RL774ArIse1RSqFIZmhFz69atsW/fPhoREeET0ahuuTK4SWqWzsDgPKvVisTERHL06NEyK4kVJkObTCYsXLiQRkVF8WSAwRZsfsm7tyKWwsLCsGTJEhoaGsoj+6tchmbHw6xZs2ifPn3gdDpLdQOtbrnydpRHq4r7lmYAMZpbf55jFuUuXbpg3rx5VFXVcomsZRI5mKhx//33Y8eOHZT9FiSWoDhR1ucYnDdq1CiycePGgEWPMsvQLErbbDZj7969tHPnznA4HEEn/WArV1NVFZIk4dy5c+jZsye5efOmy6aoNBmaOXEnJSXRzp07BxRxUt2pBSr6mL3dxYiqbOzUb9myJebOnUuZZ2alihzsoz169MCePXsoi0So7spQNemYvd3FiKrg1IQQDBo0iOzYscNv0SNgkYOJGoIg4Mcff6T3339/pYRQVWe0tft471T5uDqJnZUQOXLkCBISEgjLdFraaRJw5iQmavz+97/nxByE6IKtopsgCHA6nejatSv+9Kc/0UDpzC8Ozdh+w4YNceTIERodHc138O16NFfluPz5Vm3OlefrW0Z/Y0WgcnNz0a1bN3L58uVSHZgCUgpZettp06bRxo0b1/jyBMFW+7m0oiioX78+kpKSaCDBIaVyaGbNadOmDVJTU6nFYqmQ6JOgElfzx1Cd/WEojKIo6N27Nzl06JBPLu03h2ZixaxZs2idOnVQVjgl2IItkMbozmw2Y9asWdRfmNEnh2Y7onv37tizZw+tjtROwXZnN8ZA+/fvT3bu3OkVxvOLQ7NdMm3aNGo2mwOO1K1s8L687/fn+dvdwFLTx8yclWbMmEH1YpCPe4lX2VlVVXTt2hX79u2jJpOpxrlrlvf91YEuBGX5wPvCGOnAgQNJcnKyIZcuFYdmg3nppZeoxWIpk49qZXm3MQ5S1vf7et6dOwXyjduFm1eFV2IAMjEXJ/7v//6P+nE/8YpstGrVCocOHaJ169Yt1U+VUAJKbu3sWx2l/HYKCgICAu3WbwKtPg4SKC56JyEtNfUUoJTC4XAgISGBHDt2zAPx8Mmh2a6YOHEiDQ0N9YI7E5BbFEsBaFSDplEoCoXV6YTD6YSqaVA0BZqqgioqiAaoFNAUClANGrQycbXychD351kfystdA+1XRXH02ngyBDpXqqrCYrFg8uTJ1Bdz9eDQLB9ZvXr1cOTIEdq0aVMvuDOBBtziyhSKaoVJtECACLZvxFvEzr5gp4DZpkGTCDRRg6BR4NZ7q5OrVZcvRzDVQeDKYXZ2Njp16kSuXbvmYqlmHNojNJvlcR47dizuuusuHw5IFBooiKpC1ABJrgulyIqzu3/A1X37UZiWjqYOiqbhYXC0awJLzx6Quz8ANSQENlUDoYCJAKKBDFsZ4oC/XKMqiaQ879b3704QcViK3gYNGmDChAl49913eUUuF/o1wv0IIXjyySepr0nXCAFUBRIRoakq9iz6FCn/+RDqieNQoUEFEA6gDbsfdZGXcC+EpD8iatQ4CA4RVNRAAFAQgNASdh5swVZK++1vf0s/+OADYhQh7iJyMKiue/fuSElJod5ya2hQASeFYJKRn5GBb555Hhc3foMQABZRAhHMMFEVD1gEtFIcsGoaQlQBmqogBybg90+i3n/ehiCHg0KFAA2iJkKVBAgl5B1swebzZOrbty/ZvXs3RFHk7qUeSiEj7nHjxlFfORKIAiiigIIbmVg6+mGc3/gN6pvMEEUJNmhQNDtsqgKrEyAOQHRKJXK1LCPSRCEs/AxZE/8I6iiCDQClBBohoCoNeHCVrQxVh8J1Jxpz/G3McjhhwgRDCUJwl1HMZjPGjh3LObYnNQNUEyCKBNv/708wpaYgqm5dKJoCMygsAEygoCJgFykgEQgigSAQqNCgAIgMNcO0YhkK5y1AXVEs4dGCBkALih3B5rMxmhwxYgTCwsI8EDhBfyOlFL169UL79u295tigqgbRLODYF/8PJ75ahSIASlER7IqKYlWFU9VQrKqwKwrEYivgcEJT7KBOJ4hTBXVo0ArtCAdQ/NZ7KExJgSgKEBQ7IBLAzyz4pRlWysrlymNYqUpI607l4ozxxsfHo1evXiVomg60kNzFjdGjR1MG3RlzaAGgCtJTDiCiU1eEhMqQNQ1OlUICgQACBRpARBBZRj7VYKcSiOIAIU441boQJA2yTODIvYmbqQcRkZAAu0QhqRRE0OF8wRZsBo3l7nj00Ufptm3biBsD+pV6ZFnGoUOHaIcOHUrJgqSBKNot4tZKCJAQJo+UiA2iAI1S/v8ppRzJILfeK2gaAAFUlktsiZT4JObq9s+trm/X5r5VxlhY3OGFCxfQsWNHUlRUxE81QS9udO7cGe3atfPDgf8WEUoiNEmCJkqgogRNFKGJEjRJBiUiiCiBSCZAkkFkE0TZAtFkAZFMIJIJ1GQBNZluieYkyJmDzW85WtM0F7GD0aug/z9Dhw6lLPyl1J2kaaCqBkJpie+GpoFoGgQAhGqgVAO0kovdw+W+W79TTQW0W2ZMgjKlm6oqVKEmGzAqy4GqovSQyhgL8+MYOnSoC9oh6f84YMAAv48ujQKgJSKE3rxdoqyx30r+d8s4ye4ouZmWmC0FkUIE4X8uazpVfdL10oIQVFWtcIXKW7k6TdO4+yMhpMxpH/zpsz8l85hS5c+73OmAjUVvcta/V19M1R/4zZd/PZsrvZ+Nvk9snH379uX2E0IICPNaaty4MU6cOEHr16/PO+31YxSAUBHcqkSGhlOFImmQiFxhHJeFvxstcGVxWvd5Y7Ker3v8kScDiRIqde0CTHdrBJn5yz293W80L97G795fd92uuLgYXbp0IefOnSvx5WAPdO/eHfXr1y81eQwhBFaHE0u+/AE5+QIESYEkSKBU13kCEA0gEc1Aw2IhUQUKBSgRAWIHqAxBFFHkKELXuxx4sEcsBFCcOnYM6zdthiQJ0LTAOGhYWBhiYmLQsmVLtG3blqcn04+HTdCqVavAJsAdoivLyaBpGu655x7069ePf4Mt2oYNG3D8+HEIgoD4+HiMHz/eb6Jm7youLsZnn32G4uJiw7VhtUt69eqFfv36GSJU7F2ZmZlYunSp1++JogiHw4EBAwbg3nvv5QQoCAJWr16NM2fOQJZl/j69EqcoCh5//HHExcV55b7sG19//TXOnj0L9+qy+ljCP/zhD7Bardi2bRucTicGDhyI6Oho/m1FUVC3bl306tUL586dKxkzW/g33niDUkqp3W6nmqZ5vVRFpYpG6ZDR/6TAZIrwSRQhL1KY/kRhfv7Xy/IiRcftFA84KfoUU/QtoEh0UgzKpRhYRDFApeiVRedvPks1qlBKKf30kw/pLdmkzJfFYqFdu3alr7zyCr148SKllFJFUaiqqlRRSr7Tq1evcn/H/ZoyZQqllFKHw0GdTidVVZVeunSJhoWF8XvCw8NpdnY2pZRSVVV9zrOmadTpdFJKKV23bp1ffXjhhRd4H1zWTFWpw+GglFL63nvv+fWu0aNH83fZ7XZKKaWrVq0q9bmnnnrKsA9sPJqm0dOnT1NRFH2+549//CNVFIW+/fbb9C9/+QudMWMGnT17Nr158yafOzamjz76iDKUTmA7ie3GUgF9ACLR8FrSw6gbKcISGgU5oh7E+hbI9etAblAXcv26kKPMqBdhgiVcghRhhqleXZgiCKS64QiJqANZtuGBHk5MHtgE1Fpc8m5LHUiSBIvFDFmWA7okSYIoirDZbDhy5Ajmzp2Le+65Bx9++CG39+u5ecl3LAF/x/0KCQmBJEmoU6eOCxcSBAFvvvkmCgoKYLFYYLFYUFBQgD179rgcy/60VatWQRRFr/1lfQgJCfG6huw0WrNmjc+xm0wmSJKElJQU3LhxA5IkQZIkaJqGRx55BBMnTgQhxOvzy5cvR2pqKmRZ9hgjO5leeeUVqKqKOnXquDxrNpese7t27fDuu+/i/PnzCA8PR926dREWFoa7774bv/zyC0fl2Dh79OjBkQ9BVVVERkaiU6dOHlYXY2WBQFWdSOjVAo9P7ARbxjUIggOa4oSqUKiKBlXVoNhNUGwmqCpAVAdgo4AGEIcGWAHivIoXnjQjQrLAjpJvmp0lsq9TUaAEeLEcaIIgQBRFmM1mZGVl4fnnn8f06dP5ouhl7Iq+2KLJsoyTJ09i0aJFEAQBdrudK2Lr1q3zW34WRRE3btzA9u3boaoqHA6Hz++zBXZX2NgGO3nyJFJSUqCqKux2u+E7nE4nKKXIyspCcnKyixKpaRpmz56NyMhIOBwOXkiTPadpGux2O/7+9797bCxVVWEymfDDDz9g7dq1kCQJNpvNZf3Y+/71r39BlmVERUUhLS0NDRo0QL169XD69Gk0b97cw0rcpk0bxMbGlsjXANCiRQs0btzYf82fyFA1FfNmTUL3hBjYcylkMRTQRIAqoJoISglUkx2KDKhUhiIQaMQJIqqw2gvx9Pg6GNcrEqpGIUq3CpqzuCzqXV5lmq77v/WLp2kaHA4HRFGEyWTC/Pnz8dlnn/md9pe9M5CLeSayOZw7dy6sViuXZdlm2rJlC3Jzcz1kR2/K3ZYtW3D16lUPeT9QZRUAvv32W9jtdj+YVkmf169f7zLviqKgefPmmD17todi56437Nq1i2erZQTodDrxt7/9zcUpX3+C3Koyi5EjR8LpdKJ+/fp46qmnIAgCJEnC7373OzRs2JCPh3Hl8PBwtGnT5lccumPHjnwn+qOsEEJAoaF+ZAgWL/w/NG54DY7iPBDJDE0ggGwDEewloB0FQAUQDTARMxwFdozpk4P5T0dDcBAQnT2F+rEwjBO7/9sXzCQIApKSknD16lVDDubOzdhz/lwOh4OX/QUAs9mMffv2cTGBTT5b7MuXL2Pfvn2cAEpDI5YvX15uZIYRy5o1a0odv34DbN++Hfn5+XzzMaJ+9tln0aNHDzidTg/lk43r9ddf55uSjX3ZsmXYt2+fR9Q2o71GjRrhX//6F/8+K0j1/PPP47nnngMr5qr/JntPx44dfyXorl27Un8G+iuIQSASEYpSjE7tm+Dr5dNRP0yBWqxAEqJAtToAFTmFCkSFZFZRXFiMYT3zseSvjVCHAA5RdfFfLW3RIiMj0bRpU8TFxaFJkyaIi4tDbGwswsLCXEQO96NOFEVcv34dX375ZanyqyzLiImJQUxMDGJjYw2vJk2a8KtZs2aIjo5GWFgYH8O8efO4CKCfU7YQGzZs8MtXIT09nR/7/uREMVo/NieHDh3C0aNHPd5lZMhgz1y6dAn79+/nfWKnkMViwTvvvGPI6dl927Ztw/r16/kzOTk5eO211wwxbMZpX331VcTFxfHxM0hZL5J4gwK7d+/+60u/++47SinlWqh/F6Wq5qRWexGllNI9KWdpTIs/UdR9iUpNZlHSYCYNSdhFxdGUmkY6Kfrm0BFzztOcYhulqoMWOxXq1Bwu2urnn39OAVBRFCkhhF+SJFEA9J133qH5+fk0Ozub5ubm0tzcXJqdnU0vXLhAly5dSps3b+71eUII7devH6WU0n79+lEA/HdCCBUEgQKgsbGx9Pz58/zd7ldOTg7Nycnh38/JyaHXr1+neXl5lFJKt2zZQgVB8OiD/hvx8fE0Pz/fK9rBUIV///vfFAA1mUwe79JfsixTAHT69OkeCANDSmbOnEkBUFmWPebG6P3snS+++CJ/J6XUZb2effZZw/lmCEa3bt1oUVEJfcyZM8djzvVr279/f6ooSoA0qHHkavfu3VQQBCA0NBRnzpzh8JbfL1MpVTWNKqpK7bcGePTkVdolYQZFyDNUjn6d1uu9h2I0pUi8QX//TgbNd6iUqiq1KVaqqA5Kna7wy6JFiwwniE3uRx99xInAqJ04cYJGRERw4nEnpCZNmtDi4mI6aNAgnwR98+ZNGmhjxHPfffcZjsF9ATdt2lQqvPXAAw8YEqG/BM02i9VqpW3atPHoF9tcTz/9tMffGFG2atWKFhUVubyP0cm1a9doTEyMx3zrx7l8+XKanZ1Nw8PDqSAIHusiiiKtU6cOPXz4cBmYqsZp4dKlS7RBgwYQYmNjoc/37L9FoSRUSiAEsiTB6VTQuX0j/PDdbDzxZDc4b15BgV1DXekG3nnRjs/+3BBhkgAVBGbBAoFIoCIJWLlhCIW7LGu329GhQweMGjXKq3PVzZs3kZOT41MpYvIw+68/crTNZgMhBGvWrMG+ffsgy7JXEcFd4XI/fjVNgyRJOHXqFPbv388NCGU1lxNCsHfvXpw5c8ZFpmf9uPfeezFlyhSPvjC599y5c0hJSXERVZipOTo6Gq+//rrhfDNFcP78+fjTn/6E/Px8Drfp50JVVUybNg1du3blinxZWv369dGkSRMId911F8LDw8tV8JACEEQBqmJFVD0RSz9+Dgs+GIfEDjlY9486+PNvoqDZHdAohUBK0s6Ux3HF/WImbk3T0LJlS6+bk0FEpdUh1/sP+Lr08JrNZsPcuXNLVbqY/L5582YUFhZyq5u7QrZu3Tq/EAl/ZOoVK1Z4EB2bn4EDB6Jr166IiYnxsDAyZGXTpk0epnC20SZNmoT+/ft7WJjZuw4ePIhly5Z5JIZhCmbnzp0xY8YMLjeX1VIbEhKCpk2bQmjatKnfSod3JfGWM4lgAdUkUJXipcmD8cPCvhjYRkQRlaGZTKhIFwp3omIL5qscmNlsBksJ7KuZTCYOFTHlxOhimLcsy1i0aBGOHTtWapEbttDnz5/H7t27XeaepbxyOp1YtWqVX4iENz8NSilkWcbNmzexceNGD4JUVRUhISFITEyEJEl44IEHPPwv9JvPZrO5MALurnnLgGSxWDz6wMbKmI0RY3rnnXfAMnMZcXl/xs/efdddd0GKj48PeOKMeDSBWuLwTyRQaFAUOzRIoCoQogqAoACi3i8v8OZuQGF9ZqC9qqrYvn27x3jYJEdHRyMqKgoOh8PnRklPT0d4eLiHVm3kcyCKIvLy8vDPf/7TK2NwP/3Y0f/tt99i2LBhHgaQ1NRUHDt2zIMQAhXPJEnCjh07cOXKFRdxg8F43bt3R+vWrQEAQ4YMwYoVKwyx8FOnTiE1NRW9e/d24cSiKMJut6Nnz56YMmUKFixY4FGA3oiuGHeePHkyBg4cWGF1Llu1agUpNja2AvwoCQCRu4kSAJJoggbmdE1LHJPKeXSGhYVx7qhvjHMkJSXhxIkTHlySEUbXrl29ZoFn37h+/ToSEhI8PN3ciZIRn6qq6NixI65fv264eIyT6xOisO9///33sFqtCAkJ4fi3KIpYuXIlNE2DyWSC0+n81ddXkrihwl/YbuXKlS5zoN/gQ4cO5XOXmJiIOnXqoLi42IVZsBPju+++Q+/evT2+wSywL7/8MlatWgVWD8WXDqEoCpo0aYJ//OMfHgYaXwl09JZQIxE5JiaGSg0bNqwgIYB4/FtgJC6gXJyZDfLgwYNo1KgRCgsLXQjtypUrWLNmDZKTkw0nk03AmDFjfCq/DOAvKiryu2/R0dF47rnn8OyzzxpmMiWEYODAgfj+++9dRAumcO3duxcDBw7knK+4uJjj1IzwNU2DxWLBAw88gK1bt/o1X7IsIysri9+v38SsWOqIESMAAE6nEy1btkTXrl2xd+9eF6yY9XnTpk149dVXuZFF75fMCkrNmzcPEydO9MvQ889//hMNGzYMqDSg0brq5zwyMhLYv39/4JBdBV+lwXZ6mMnXZfQcg7zatWtHCwoKKKWUDhw40BAT1cNJvi49VPbaa6/RY8eOldhD3aArBgUuWLCAY+TsHpPJ5OIhx/DaTZs2udzH3tGxY0c6b948n7Amg+0KCwsppZQuWbLEY5wMjuvUqRP3rLTZbJRSSv/6178awoQMXjtw4IBXaI1hyK1atfK6FuzbHTt2LBNEVxoWfeDAASowL7HaEGDJlDDmAaa/jDiz/oiaO3cuQkND/dIXSkM39HnWXnzxRRQUFPiE6O6++2706dPH5Te9wlVUVATTrdhKZp5mxz7jXkOHDkXjxo39NnUzLz1vferfvz9MJpML6tOvXz9DSyoT4Rja4f53hlCsWbMGaWlpXkUOJqadOXOGOyiVB4xwb+Hh4RDi4uJQWxqTM5kZVH8ZRVdQSuF0OjFz5kw89NBDXI71RdAM3dBvFP0lSRJYeY7nn38ekZGRsFqtpaIPDz30kCHacfbsWe7fcOPGDXz33XcuChkb14QJE/yO7jabzUhLS8OPP/7ocVSzdwwfPpzj6Axz7969Oxo1amQYeXPLouxiAtePIy8vD0lJSaXWEiSEwOFwYPr06cjPz+djLA8owfoaGRkJoV69euXCoKuyuWPPvvosCAJCQkIwd+5cvPnmm3A4HC5Qk69Jdzqd/DJyr7RarVx29ieOLi8vD4MHD0ZkZKSLmyd7bvXq1QCArVu34sqVKy7OQKqqolmzZujWrRsKCwv9nqdvvvkGRUVFLl59TCFu3bo1Bg8eDEEQYDab+cZt2LAh+vfv7zFHjMBTU1Nx4sQJFw7MnIXmzZuHc+fO+TQq6d1rz507h7feegv6oOzyBNZqmoaGDRtCCiTGrbqb0US5W5/YwjmdTrz33nuYMmWKCzF743BMEQoPD8fUqVM5Xs0mSx+E63Q6ce+993IRoLT5czqdCA0NxQMPPIB169ZxQmXj+f7777k3nF67ZwQ4atQoDrX5C29+/fXXXuevoKAAY8aM8ciATwjB2bNnPeBHtmkVRcGWLVvQpUsXzlXNZjMOHz6M999/39Cpn62Pu/FIkiQsWLAADz/8MLp3716uUtv6sDepNiVtqV+/PkJDQ7nboqZpyMrK8npkrV+/HpMnT3bh7KX1KzQ0FH/729/86pvD4YA/xZTYZhk9erSLgz/bKGlpafj888+xb98+F1dUtsi/+c1vXLhmad87fPgwfvrpJy7ru8/71atXubHFV3+N2nfffYfp06e7ZP2cMWMGrFary2nA5lsfMKtHTkRRhNVqxbRp07B169ZypYnQP1srig4yEyzDmY8ePYqTJ0/i6NGjaN++vYeVicl5mzZtwtq1az04R2n+0Dk5OVAUBQ6Hw0X8YCII+6+/CyCKIofv6tWr5/EsC0u6du0aX3i2YTt06ICePXuWKiqxDQCUOPI7nU6vJn69nqDXDXzVoWSb7+DBg0hLS+Pv+PLLL7Ft2zZD7F9VVUyaNInj1+5rJMsyfvzxRyxevDigE8gncFCdsnCgQn9ISAhCQ0MRFRWFsLAwNGjQAH/+858NIyDYv9944w3YbDZD0cQbQesXWW/m1qMsjEj9kf3Yfc2aNTOUUZlBR58vQ5fa2GesoJGBae3atV5FNNZfvTKtV7R9GW0kSUJRURE2btwISikyMjLw8ssvG86tpmmIjIzEggULeJSKN7/r2bNn86ic8qIetaosrLu3naIomDBhArp27ephcWJy2vHjx/Hf//7XhYOURhiMWBkRM0IuT5IY9l2WqtgIznI38JjNZjzyyCN+fycsLAyHDx/GyZMnPZye2HuNIE8jCNTXHH377bcghODvf/87V2LdjUaapiEpKQkREREYPHgwhg8fbujAJEkSMjIykJSU5DfT8UnQZX1BdaRz1XN2JudZLBZMnz7dsC+MUN566y1+nPvT8vLyUFxcjLy8PBQUFKCwsBA3b97kjk9l1RkopRg0aBAiIyM9wt3c3SoppUhISED79u1hs9n8+o4syxwxcc+ZwZQmdxHK6GIMw9vGPHHiBJYvX47FixfDPXUcM89369YNzz//PHcJnTt3ruFJw3DwJUuW4IcffuCm9kBoS28jkCpiV1SXyMI4wcMPP4y33noLrH6dPo5PkiRcuXIFCxYswJtvvun1KGZH4o0bN9C7d2+X9FKSJKGwsBB/+ctfMGPGjIDMte5oR2xsLBITE/Htt9969SvRixv+OCix9WPxinp5Wn9PdHQ0fvvb33rd2Ppo6q+++gpXr171qDRFCMH169cxefJkQycvPRMJCQmB3W6H3W5Ht27d8Ic//AHvv/++y2mpJ8Zp06Zhz549pbr3elNiRVEEAkl84h4pEOgzZTV9M9PuBx98wE2m+igRSildsWKF4bPMXB0eHk7Pnj1LNU2jffv2NTR9M3OzkVk9KiqKXrp0yWWu2Ld37NhhaPpmURtffvklpZTS4uJiSimlCxcu9Gp6Z+8ICwujaWlpPPmPPiTLqN8AaPv27WmdOnUoAJ/hVP60yZMn+3QP8BWl8sgjj7iYtplbRUZGBo2JifGIXNG7AsybN89rJE9pUSuZmZlUuHz5crlA7eqyGLobCx566CH06NHD4yhnikd+fj5effVVv+p662VmZpKeOXMm4uLiXLzfAlVqGWccMmQIoqKiDLV6dmIOHDgQ8fHxhpH43vJunDp1Clar1VD5AoAxY8ZAURTYbDav4gbLlcESd3qjC3doj/3/unXr8igWdwemmJgYTJ8+3TDhI4Mo33zzTZw7d65MZvGbN29CsNvttUrU8KZ0ybKMGTNmeCAITMESBAHLly/HiRMnUK9ePb9M7ExMiI+PxzPPPOO9qoG/CssteTMuLo77TbiLLmyRJ0yY4JWgvM2DkTLHiKl169a47777IEkSz45kdLG/JSYmIioqymsePiNjlqqqeOmllwzTDbB+PPPMM+jUqZOHCZ1tyry8PMycOZMTfCCM1mq1QsjMzKwS6K00rsje6Qsu87agzNw6ZswYdOvWDZRSmEwmFx8Mds9bb73Fv6PnxEYXMxTMmDED9erV8xpGz97n7TI6WUaOHMkJwX2MTZo0weDBgz0SIrrDhu7RMwyZcR+DIAh48MEHUadOHa/4uV6WVVUVcXFx6NmzJwRBgCzLPsfH5rZ58+aYMWOGYXZRppQyDs4USPd5MpvNWLduHTZs2MAVTH9p6Pr165Cys7NrjMjBUmYZeXPpFR1v+SfMZjNmzJiBxx57zOMd7Nkvv/ySG1pKyy+nKAo6duyISZMm+VQE9XkjjL6pPwXZhhg0aBDMZjOMTkgmkjidTheua7PZ/Oq3UR9Gjx7tl2KlN3sPGDAAmzdv9vt7r732GsLDw73OFQt0GD16NAYPHmzo2836+8wzz+DIkSNo0KBBqb5GjB5u3LgB6cqVKwQVWExNryn7s0kYV6GUYsCAAfjqq6/4jtcnuVYUBffccw//zVtY05gxY7B69WpuHncPZmWQlCzLPvvIfDY6dOjAvevcJ5VZMDt06IAVK1Z4hGsxnxJm6WMcn1KKpk2b4ttvv0V2djZMJhPvB0uLy57Xz8+IESMQExMDs9nMjSC+qoCx52RZxr333ltqXma9zEspxeOPP46mTZvycbpbN92ZyYgRI1zC44zEH9Y+/fRT7N69G2az2UXOZ98qLi6G3W73m44A4MqVK4Q888wz+OSTT6jvIkGBQyhlMZr4A4XplSRvylJFjMP9m95EDX+jld2tmKV56TEZlI3RXeYsq1HK37nxdz28GZB8yfqB9MMfumR9nTJlCpEYylFRRFAeF8DSTK+llVxgm0kfv+duvNCbq/1RPJjJ15vpVi9y6MPC3P9txOH0iQy99VEvo7PvGK2Xt9qK7qUc2EnjS47Wb6LSlEL30tr+5kZ0j400ciNguoG/YEFGRgakixcvori42MVdsjqNJRXxnkA4WSDfNMrJpreQeQve9BXD6G9f2MZyRwa8PVdaZQL3tfaWRqCiTzs9sfqa40DKdgiCAJvNhvT0dEhXrlxBVlYW4uPja42jf0U2RVGQkZFh6AGnP/aio6N5CBf77fLly/woZ3KxPhyfLU5OTk4JRqrzDY6JieGmYDbv+fn5yMrK4pxOVVXUr1+fw4w5OTnIzc3lJ1VcXByX069cucIdjRo3bgx9aB2lFJcuXeInV0hICGJjY12IWhAEXL9+HXl5eZxIWrRoUa3QrD/Eze65du0arly5UvLj1q1byx20WJGWw6q4mHUpOzubtmjRglosFhoaGkrDwsJoeHg4vyIjI2ndunXp+vXrKaWUB5QmJyfz+yMiImhISAhdtWqVS246ZuGbM2cOtVgstF69ejQ8PJxaLBY6f/58lxIWlFI6Y8YMajabaXh4OI2IiKAWi4V+/vnn3Hr3+uuvU4vFQkNCQmi3bt2o1WqllFJ67tw52rBhQxoaGkotFgvvq/7dSUlJVJZlGh4eThs3bsytpixQNicnh1saZVmmzz77rCFNVOU6+/MtNr7k5GTKC2/+/PPPtc5aWJGoTGFhIWw2GwoLC1FQUID8/Hx+5ebmoqioiPstMBl2w4YNKCwshNVqRUFBAaxWK9auXWvITVRVhc1mQ35+PoqKimCz2fDNN99wDslSia1fvx52ux0FBQUoKCiAzWZzsZbZ7XbYbDZYrVYPh6WioiI+Dj1nY6fClClTEBERgYKCAmRmZuI///mPS07wRYsW4dSpU3A4HLBYLJg2bVrAIll1rR8AnD59ukQsA4BTp06VVA4sR+fLO/CKLu8byPv0lQB69OiBJk2acNiPwXexsbHciONwOPDdd9+BEIKQkBBomobi4mLs2LEDOTk5iIyMNIxAZ9CiKIo4ePAgfv75Z7Rv3x4AcOjQIfz8888u97grrHpMWq8w6eMsjVxGmXVy6tSpSEpKgiRJWLx4MaZOnYrY2Fjk5+fjww8/5JbMF198Ea1atTLEk8uzPv7I/N7EvtKAh9OnTxPgVuHNkydPVgrcVdW71Ju27O5K6Q3SopTir3/9K8aNG+cVQpJlGcnJyZwjDBw4EE6nExs3bkRGRgZ27NiBcePGuRA0IzSGfzMjybZt2zhBb9iwgWPGDKnxpqgZjdU9iaSR+fu5557DJ598gkuXLuHmzZv48MMPMW/ePHz66ac4f/48CCFo2rQp/vKXv6CiYFx9n32tUyAmfncmAQDHjh0rGSsTObKzs8uVS83fgfmC5dz9d8tz6Z3z9b8bOfa4G2i8ETObm7Vr13LRY8yYMRg6dCi/j2U90kNY+hx8PXv2RExMDADwPBd2ux2bN28GALRr1w7t27d3cYH1hmX7e1oybh8ZGYlp06Zx48fSpUuRnp6OhQsX8rlJSkry8OHQ+7b4M/fuyJX7mhj9xszf7mvljdDZ3wVBQG5uLmfKkiAIyMrKwpkzZ3DfffdVmxztT0njQMQdX3nRfL0nNTWV53hjfrvR0dHo2bMnr9y0ZcsWTigJCQkoLCzkE7x9+3bk5eUhIiLCxeeXtdatW6Nx48ZIS0vD3r17ce3aNVy7dg3Hjx8HUJLelnGbiobJVFXFxIkT8dFHH+H06dPIysrC+PHjkZaWBkopunbtys387tBnILBqIHCkt2e9QaDuJ6sgCPjf//6HrKyskvJ+TGZLTU2tdIL25S0nSRJmzZqFzz//HGazudwBk+5O6ZqmISwsDFu3buV1PNwNAYIgcMcZfRs2bBjnpikpKfjll18AAG3btkWLFi1gs9nQrFkzpKen4+LFi0hOTsaoUaPgdDq59xprsixj2LBhWLlyJfLz87Fnzx5cvnyZy6sPPvggDh48WC49xZsFVdM0hIaGYtasWXjssccAAPv37+f9e+211zzmXs8FhwwZgszMzHJV5HI/JY1kflYK791338Wjjz7q1TeEPZuamsr7yWd6165d5IUXXqDVpdVqmoaOHTti3LhxMJlMHvmEAzEkeJtEVqQyUCunPjJj7dq1vG9jx46FyWSCyWTCsGHD8MknnwAoibkbNWqUi3WONavVihEjRiAkJARWqxVLly5FTk4OFzcSEhJQXFxcrrn05kzEvNcefvhhJCYmYteuXfw0Gj58OEaNGmVIPMyoM2zYMBQUFJSZoEsTJdytxvqahL5aSkoKv0Fik/3TTz+hsLAQdevWrXJiZqfE+PHjMX78+CpRIo3EG0opxo8fj3vuuYdHijudTrRt2xZASaF0JusKgoCdO3di0qRJoJTi9OnTfLG2bt2K/Px8l+qyrNlsNjRq1Aj33nsvkpOTOecHgFGjRsFsNvvMX+3PZtQruUbR2CaTCdOnT8euXbu4R19SUpKhjsF+Cw0NNTy9qoLReRNFZVmGzWbjlbo0TSshaEEQcOHCBRw9ehS9e/euUA3X3+aeTaiyRB4jGEp/Ajz55JM8zax7279/P/73v/9x1GL37t3YvXu3x/vT09Oxa9cu7vNspPyOGDECycnJAMAhQiMXT3+L3Oub2WzmLgDePN5YGmWn0wmLxYJGjRqVqo/4yk1dWYzO2/gZtHny5Eme7Ynj0Mx8mpycjN69e5c7MqM8RF2Z3/UWGa5veXl5PI8dO1pZfuZvvvmGH79ASQUxvYdfYWEhd5DftGkTJ2gjTHro0KGYPXs238Tt2rVD586dy+Tl5k6IVqsVxcXFvJItOwFZTXBGnHpI0Z9ToTz1XiqDc4uiiB07dnAdjFJaAtuxCd+6dSupaR2vbKVUT5Dscs9RYTabUVxcjC1btnAxZP78+Th16hQOHTqEQ4cO4dSpU5g2bRrfCFu3bnVJrqiHrACgU6dO6NGjByeshx9+GHXq1OHuqEa1SfTvcee++kj4P/7xj+jUqRO6deuGzp07o2vXrmjXrh1Wr17N15ZFsrjDmWUJfaoOuwMbx6ZNm1wWVdIjAQcOHEBaWhqaN29eLWJHdU2O3W73mWWIEIIdO3ZwdCMkJATjxo3zyNc8duxY/OMf/4Cqqjhz5gx27tyJkSNHuohS+qibZcuW8VIWd999N+f++v7oFTyHw8F/t1qtLpzJarXyv127ds1wLPo81syRiX2jtq21IAhIT0/HgQMHXOJGJb0WW1RUhM2bN2PKlClQFIVHPFfUUV8T/QIIIWjRogWys7O58mMEL/30009o1qwZCCHo3bs3h/70HKNjx47o27cvLly4AAA4fvw4Ro4cifr16+Ouu+4CUBIvyJ5p3rw5mjdv7oJOCIKA+Ph4ntQmKiqK/71+/fq8D02bNnVRjtq2bYuioiLD2tsmkwk2mw0RERH8d5PJhGbNmvF4wYoo2lNVjdHm1q1bUVBQ4J4V61ffAEVRMHToUGzevJlWhumzJhG0HgVg8iOD9thxrC80WVhYyHUL/T161ETPKdlRzlAL/W+yLLs8q58bluKMBTswgmOJwvUnCSulpmkaHA6Hx7vY6cJ8NEwmE8xmMzet22w2rieEhIR47VNNJGhZlvHQQw+Rb775BrIs6+MvXVNr1alTB0eOHKGtWrUq91FU0yfGSLb2x0nf3f/APTrEXXlxt7KVFiHjHpuoj9P0ptAG4hDva0y1QUQkhODKlSvo1KkTuXnzJreCiqL4a7JGdmwWFRXxsr2VCaHVpKYvc+yNONzv8bYx9PfpN4b+t9I2l7f+uGcN9dY/b5cRJl3amIz6V50Mirm7rl+/Hjdv3vRISCMY7d7ly5eTspaqrUmDD7Sfvvpq5ODkrZaer9/L25/S3u+P01Ag4/a2saurMRFpxYoVxOhkEdw7y+ozs4LlgeSAqKlHVGUcp9XpxHWnhcm5K82pqanYu3evMaxptAM0TcPixYvJnTpxwVaz25IlSwizrhpseGIow0VGRuL48eM0Nja2woJnjZTEmqA4VmUfyvutyuxrdayFv9/Up/Lt2LEjuXHjhkeqXxel0F05zM3NxbJly7wWZA+2YKsOZXD58uW4fv26V48/Q7GCySZ33303Dh06ROvUqXNHpjgItpp1KjkcDvTs2ZOcOHHCQ372yqGZciiKIs6cOYNVq1bdFsphsNXexsCKb775BsePH/cZKuhV8WMPdezYEfv376fMJfF25Aa1xQB0JxO0qqpITEwkBw4c8CghVyqHZi9hVaTWrl3rURwm2IKtKhrzXtywYQO8EbNfHBr4NWSnc+fOSElJoSwFbZCTBVtVcmdKKRITE0lKSgrP7W0Uve+TQ+t3x9GjR7FixQq/CiOW1ZDhb4qD8oojlWVkuROzTlUFsiGKItauXYuUlBTuQOcrp3epxhM94pGamsoRD1+lwcoijwaaVac6tO2gDF71upDD4UCvXr1Iacogc4Eu1ZWOydJnzpzBu+++6/WlvrzC/Gm+nqvIVLuVQXTVLYZ5OyFqyskRaD9Y+jVBEPDRRx/h2LFjflXFukV//uV+o5QiIiICqampND4+3iPuMMilah6yU1PWpCw5nwEgMzMT3bp1I9nZ2aVCx37J0HouzZKNzJ49mycAdM+dUduIubwcrKZwwNK86ap7XgPpB4PoBEHAG2+8gaysLL/tIH7J0PqbmSP1li1b6KBBg+B0OstV96Omcrag7Fx988riJPft24d+/foRf/3ImQwdkEcd0zI7dOiAAwcOUJPJ5HddjduZsIPEXrGc3el0onfv3uTQoUOl4s4BK4VGu+fkyZN44403ylS+NtiCzZe4IYoi3n77bQRCzG6SROB1qxlXTk5OpgkJCbVe9Ai26m8sseXhw4fRu3dv4nQ6/RI1ysWh9UepoiiYMmUKKSoqKnNtwtqujNX0vteWeWJ9tNvtmDJlCrFarS6/B9LKFNLNMtkfOXKElzgIeuMFW1mbqqowmUz4+9//jv3798NkMpWZnsoVZsWUxHXr1tHRo0fD4XDUqoQlwVb9zeFwwGw2Y8uWLRg+fDhh7hWBcucyoRwe7P2WwaVRo0bYs2cPjY+PR0VEiwfbncOZBUFAZmYm7rvvPsLqDJYFaCizDO2ulQqCgKtXr2LixImkJrqX1iZ5+07SDfRVBZ566ily8eLFCqnxI1TELmOVoaZNmxaUp4PNb2YoSRJefvllbNu2DbIsV4i/fYWlKmDy9EcffUSfe+65oDxdRchATTHcBNIflpvu888/x9NPP02YPaO8bgjllqHddgaXqzds2ECHDh0axKeDBG14okuShD179mDgwIGE1WOsiO9XKEHrBxMZGYldu3bRdu3aBYk62Dw488WLF9GnTx9y6dIlLjdXhK97uZVCo5cKgoDs7GyMHTuWpKen12jzeDDSpGplZlEUkZWVhXHjxpFLly7xqrkVyVSFyui4yWTCmTNn8Oijj5Li4mLupRdsdy4xM2vyk08+SVJTU2EymSol6LrCCZp5S5lMJhw4cACPPPIIzyxf0zj17RrwW9EnT3nepy8x9/jjj2PLli0wmUxwOp2VMvZKK6yhKAosFgs2b95Mxo0bh6KioiCnvkM5syAIeOqpp7By5UpisVgqlQYqPcOoLMtwOBwYNGgQXb16NcLCwmqcNTHou1zxTU+0EydOxLJly0hFYc1VphT64tTbtm0jDz74ILKzs4PGlztEAQSAJ554AsuWLSNms7lK1rzSCZqVTTOZTNi1axcZM2YMrl27BkmSKk2OutNk6ZqE1rDT12az4bHHHsOKFSsIK+pTFX2ssuJ0rATv3r17Sb9+/cipU6cqTdMNtuojZkmSkJWVhWHDhpGvv/6asDWuqg1XpdUWmTn8559/xuDBg8nOnTtRlbv3dm014YRhBrQzZ85g0KBBJDk5uVLRjBpB0JRSXi8vIyMDI0aMIEuXLoXJZOI1tWtzuxMNNawyl8lkws6dO9G/f39y/PjxaiHmKido/dEkyzJsNhuefPJJ8vLLL/Mi60ERpPYhGZIkYdGiRRg+fDjJyMjgST6r6bSqvqOKHZWqqmLkyJF04cKFaNSoEex2O1im09K4A3tPoFylLM9V1fuqirN663Np49GftIqiYObMmXjnnXcIAL8SelbWePzOnFSZndA0DbIsY+PGjeS+++4jW7Zsgdls5vBPsNVcEeP8+fMYPnw4eeeddwgrFV3dcKxQEyaJeWGlpaVh5MiR5NVXX+VYpi+FsTISQ9ZWpawi++ztb0wmlmUZa9asQZ8+fQhzzmc5m6t7HmpULUKW/FFVVfTt25e+99576NKlC+fk5ak7HmzlP0klSUJhYSFeeeUVvP/++4TJzzXBSFYjRA73xhxZJEnCzp07SZ8+fciCBQt4Z4PwXtUTicPhgCAIkCQJ27dvx/3330/ef/99IopijfTNEWriJDIZraioCFOnTiWDBg3CTz/9BJPJxEWUYKt85qKqKsxmM3JzczF16lQMHjyYQ3LVXfO7VogcRnKcKIo8d8Of//xnOnPmTNSrV4/LbMGUCZXDUFg86Jo1a/Dyyy+TM2fOQBTFGlvij9FCrajnzY42Silat25NZ82ahSeeeIJza+aiGGwVR8gnTpzAnDlzsGbNmholK98WBM04tiRJcDgcAIDBgwfTV155BX379uUauJ6wg66gZSPkzMxMzJ8/Hx9//DEpKiri8aA13Tuy1hG0ERICABMmTKAzZsxAt27dXOTrihZFbjefab0CDgC5ubn49NNP8e9//5tnMKpNbr61lqD1YohegXzsscfo1KlT0blzZ07wFSlj3y4E7U7I2dnZWLJkCf7zn/+QtLQ0rreUN09GkKDLQdiMK5vNZvzmN7+hzz//PBISEjhhsxxqd6oCqXf8YoSckZGBJUuW4JNPPiHp6en8b7WNkG87gmZck5ldWSqFoUOH0meeeQZDhw5FSEiIC9e+HcpolIUbA8DRo0exaNEirFy5kmRmZgIosfzVVBjujiRob4QNAB07dsTjjz9OH330UbRs2ZLfWxnoSHWLJYwTs03LTqT8/Hxs3boVn3/+Ofn+++9dTNi1nZBva4L2JmMDQGhoKIYMGULHjx+PAQMGoEGDBvxevR9CeQi8OgjaSJxg3Pmnn37C8uXLsW7dOpKWlsb/5q1edpCgawkqIgiCi7N5TEwMBg8eTEeNGoXExEQ0atTIhRDYJtDXk6kpi+bOhfVE7HA4cOjQIWzatAmbNm0iP/30E//brbxvt62VVSdK3hl4LSNOPdcGgOjoaNx///10yJAhSExMRJs2bTyypqqqynNM6D3RKmvuGOdkBMxOD2ap07eMjAwcPHgQ27Ztw7Zt28gvv/zCOTYTO24XscKfNSZ3ogFCL1roOZYsy2jfvj0SEhJoQkIC7rnnHrRs2ZIrld6ULiO3SW9ErydW/X91C+JV7NE0Denp6Th9+jRSUlKwZ88ecvToUWRnZ7ucSAytqK2IRbkI2n0BKmICqrIqVmnf8ufv7sYavRzerFkztG3bFp06daLt27dHq1atEBcXh6ioKISGhnrl0t5wcH02IW/NarUiNzcXGRkZOH/+PH755RccP36cnD59GmlpaSgqKjIUq/zhxKWtc1VXNKuI9XchaKOJreic0ZUpN/nzrUAczxlxsDAjdyInhKBBgwZo3Lgx4uLiEBcXh7vuuovGx8ejXr16aNy4MURRROvWrWGxWAw5tMPhwJkzZ2C323H9+nXk5eXh8uXLSEtLI5cuXcLly5eRmZmJGzdueMi8jAMzAg4kMLe0+XKfp6pQcsub5Nx9bf4/FxevchpqPyQAAAAASUVORK5CYII="
@app.route("/assets/icon", methods=["GET"])
def family_icon():
    import base64 as _b64
    resp = Response(_b64.b64decode(_APP_ICON_B64), mimetype="image/png")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp

@app.route("/assets/logo", methods=["GET"])
def family_logo():
    names = ["family-logo.png", "family-logo.webp", "family-logo.jpg", "family-logo.jpeg",
             "family-logo.png.jpg", "logo.png", "logo.jpg"]
    dirs = [Path(__file__).parent, Path("."), Path("/app")]
    for d in dirs:
        for n in names:
            p = d / n
            if p.exists():
                ext = p.suffix.lower()
                mt = "image/jpeg" if ext in (".jpg", ".jpeg") else ("image/webp" if ext == ".webp" else "image/png")
                resp = send_file(str(p), mimetype=mt, max_age=3600)
                resp.headers["Cache-Control"] = "public, max-age=3600"
                return resp
    return ("", 404)

# ══════════════════════════════════════════════════════════════════════════════
# הורדת אפליקציית האנדרואיד (APK ישיר — לא דרך Play Store).
# /android = עמוד הסבר עם כפתור · /apk = הקובץ עצמו.
# ══════════════════════════════════════════════════════════════════════════════
APK_VERSION = "1.2"

def _apk_path():
    for d in (Path(__file__).parent, Path("."), Path("/app")):
        p = d / "effie.apk"
        if p.exists():
            return p
    return None

@app.route("/apk", methods=["GET"])
def apk_download():
    p = _apk_path()
    if not p:
        return ("APK not found", 404)
    resp = send_file(str(p), mimetype="application/vnd.android.package-archive",
                     as_attachment=True, download_name="effie-%s.apk" % APK_VERSION)
    resp.headers["Cache-Control"] = "public, max-age=300"
    return resp

# ── סקריפט הסריקה של יד2 — מוגש כדי שטמפרמונקי יעדכן את מחשב המשרד לבד ──────────
# בלי זה כל עדכון לסורק דורש גישה פיזית ללפטופ שבמשרד. עם זה: מעדכנים את הקובץ
# בריפו, פורסים, והלפטופ מתקין את הגרסה החדשה בעצמו (@updateURL בכותרת הסקריפט).
def _yad2_script_path():
    for d in (Path(__file__).parent, Path("."), Path("/app")):
        p = d / "yad2_sync.user.js"
        if p.exists():
            return p
    return None

@app.route("/yad2.user.js", methods=["GET"])
def yad2_userscript():
    p = _yad2_script_path()
    if not p:
        return ("userscript not found", 404)
    resp = Response(p.read_text(encoding="utf-8"), mimetype="text/javascript; charset=utf-8")
    # בלי מטמון — אחרת טמפרמונקי ימשיך לראות גרסה ישנה אחרי פריסה
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp

_APK_PAGE = """<!doctype html><html lang="he" dir="rtl"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>התקנת אפי לאנדרואיד</title>
<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;600;800&display=swap" rel="stylesheet">
<style>
*{box-sizing:border-box}
body{margin:0;background:#F2EFE7;font-family:Heebo,system-ui,sans-serif;color:#1E3A5F;
     padding:24px 18px;display:flex;justify-content:center}
.card{background:#fff;border-radius:22px;box-shadow:0 6px 20px rgba(30,58,95,.06);
      padding:26px 22px;max-width:520px;width:100%}
h1{font-size:22px;font-weight:800;margin:0 0 4px}
.sub{color:#5B6472;font-size:14px;margin:0 0 22px}
.btn{display:block;background:#2E6BD6;color:#fff;text-decoration:none;text-align:center;
     font-weight:800;font-size:17px;padding:16px;border-radius:16px;margin:0 0 22px}
.btn:active{opacity:.72}
ol{margin:0;padding-inline-start:20px;line-height:1.9;font-size:15px}
li b{font-weight:600}
.note{margin-top:20px;background:#FBF6E8;border-radius:14px;padding:14px 16px;
      font-size:14px;line-height:1.7;color:#7A5E1C}
.q{color:#C24040;font-weight:600}
.ver{margin-top:18px;text-align:center;color:#6B7280;font-size:13px}
</style></head><body><div class="card">
<h1>התקנת אפי לאנדרואיד</h1>
<p class="sub">העוזר של המתווך · __OFFICE__</p>
<a class="btn" href="/apk">הורדת האפליקציה</a>
<ol>
<li><b>אפי כבר מותקנת אצלך?</b> מוחקים אותה קודם: לחיצה ארוכה על האייקון ← <b>הסר התקנה</b>.</li>
<li>מקישים על <b>הורדת האפליקציה</b> — הקובץ יורד לטלפון.</li>
<li>פותחים את הקובץ שירד (הודעת ההורדה למעלה, או תיקיית <b>Downloads</b>).</li>
<li>אנדרואיד ישאל אם לאפשר התקנה ממקור זה — מאשרים <b>הגדרות ← אפשר</b>, וחוזרים.</li>
<li>מקישים <b>התקן</b>.</li>
<li>אם קופץ <b>"האפליקציה נחסמה כדי להגן על המכשיר"</b> — מקישים <b>פרטים נוספים</b>, ואז על השורה <b>"אני רוצה להתקין"</b> (או <b>"התקן בכל זאת"</b> — תלוי בטלפון). היא נראית כמו טקסט רגיל, אבל היא לחיצה. <span class="q">לא להקיש "הבנתי" — זה מבטל את ההתקנה.</span></li>
<li>בסיום מקישים <b>פתח</b>, ונכנסים עם מספר הטלפון כרגיל.</li>
<li>כשאפי שואלת <b>"לאפשר התראות?"</b> — מקישים <b>אפשר</b>. כך מגיעות התראות על שיחות, חתימות ונכסים חדשים.</li>
</ol>
<div class="note"><b>למה האזהרה מופיעה?</b> אפי לא מותקנת דרך חנות Play אלא ישירות מהמשרד, ולכן אנדרואיד לא מזהה אותה. זה תקין — ממשיכים דרך <b>פרטים נוספים</b> ואז <b>"אני רוצה להתקין"</b>.</div>
<div class="note"><b>כבר מותקנת אצלך אפי?</b> יש למחוק אותה קודם (לחיצה ארוכה על האייקון ← הסר התקנה) ורק אז להתקין. <span class="q">בלי מחיקה ההתראות נשארות חסומות.</span> שום נתון לא נמחק — רק נכנסים שוב עם מספר הטלפון.</div>
<div class="ver">גרסה __VER__</div>
</div></body></html>"""

@app.route("/android", methods=["GET"])
def apk_page():
    try:
        v2o = (_load_config() or {}).get("v2_office") or {}
        office = (v2o.get("name") or os.environ.get("OFFICE_NAME", "") or "רימקס פמילי").strip()
    except Exception:
        office = "רימקס פמילי"
    html = _APK_PAGE.replace("__OFFICE__", office).replace("__VER__", APK_VERSION)
    return Response(html, mimetype="text/html; charset=utf-8")

# ══════════════════════════════════════════════════════════════════════════════
# BACKGROUND CACHE WARMER — מרענן ברקע את הקריאות הכבדות מ-Apps Script,
# כך שבקשות הסוכנים תמיד מקבלות תשובה מיידית מהמטמון (לא ממתינות בתור).
# עדכון אטומי בלבד (אף פעם לא מרוקן את המטמון תוך כדי). config-agnostic לשכפול.
# ══════════════════════════════════════════════════════════════════════════════
WARM_INTERVAL = int(os.environ.get("WARM_INTERVAL", "30") or 30)

def _key_age(key):
    with _TTL_LOCK:
        e = _TTL_CACHE.get(key)
    return (time.time() - e[0]) if e else 1e9

def _warm_key(key, ttl, fetch):
    """רענון-מקדים: מושך מחדש רק כשהמטמון יפוג לפני המחזור הבא של ה-warmer, כך
    שמשתמשים תמיד פוגעים במטמון חם — ואף מקור לא נקרא בתדירות גבוהה מה-TTL שלו."""
    if _key_age(key) < max(ttl - WARM_INTERVAL - 5, 1):
        return
    try:
        rows = fetch()
        if rows:   # תשובה ריקה = כמעט תמיד תקלה זמנית — לא מקבעים אותה במטמון
            _cache_put(key, rows)
    except Exception:
        pass

def _newborn_fetch_raw():
    if NEWBORN_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
        try:
            return _sbdb.fetch_newborn_rows()
        except Exception as _sbe:
            log.error(f"warmer newborn supabase: {_sbe}")
    j = _buyers_apps_post("listnewborn", {})
    return (j.get("rows", []) or []) if (j and j.get("ok")) else []

def _props_fetch_raw():
    if PROPS_SOURCE == "supabase" and _sbdb and _sbdb.enabled():
        try:
            return _sbdb.fetch_properties_rows()
        except Exception as _sbe:
            log.error(f"warmer props supabase: {_sbe}")
    return _fetch_sheet_rows_raw()

_CRM_WARM_LAST = [0.0]
def _warm_once():
    # המפתחות הכבדים — רענון-מקדים לפי דגל המקור (Supabase = שאילתה זולה; Sheets בקצב ה-TTL)
    _warm_key("raw:שיחות:01/01/2020:31/12/2099", _src_ttl(CALLS_SOURCE, 60, 90),
              lambda: _web_fetch_raw_uncached("שיחות"))
    _warm_key("raw:חתימות:01/01/2020:31/12/2099", _src_ttl(SIGNATURES_SOURCE, 60, 90),
              lambda: _web_fetch_raw_uncached("חתימות"))
    # [02/12] החתימות המעובדות — נבנות כאן ולא בבקשה של משתמש (get_signings שומר אותן עד שהקלט משתנה)
    try:
        _warm_key("signdoc_times", 60, lambda: (_sbdb.signdoc_times() if (_sbdb and _sbdb.enabled()) else {}))
        get_signings()
    except Exception as _we:
        log.warning(f"warm signings: {_we}")
    _warm_key("newborn_rows", _src_ttl(NEWBORN_SOURCE, 300, 90), _newborn_fetch_raw)
    _warm_key("sheet_rows", _src_ttl(PROPS_SOURCE, 60, 90), _props_fetch_raw)
    # אלה מנהלים מטמון בעצמם — קריאה דרך העטיפה עושה עבודה רק כשה-TTL פג,
    # וכך ברוב המקרים ה-warmer (ולא משתמש) משלם את המשיכה האיטית
    for _fn in (_fetch_hidden_calls, fetch_external_exclusives, _load_config, fetch_agents_phones):
        try:
            _fn()
        except Exception:
            pass
    # [30/11] מודולי ה-CRM והדשבורד מתחממים ב-thread משלהם (effie_v2, 'crm-warm') — כאן הם חיכו
    # לכל השלבים שלמעלה, ובפריסה של 30/11 לוח הבקרה נשאר קר 29 דקות.

_warmer_started = False
def _start_warmer():
    global _warmer_started
    if _warmer_started:
        return
    _warmer_started = True
    def _loop():
        time.sleep(3)
        while True:
            try:
                _warm_once()
            except Exception:
                pass
            time.sleep(WARM_INTERVAL)
    try:
        _threading.Thread(target=_loop, daemon=True, name="cache-warmer").start()
        log.info("Cache warmer started (interval %ss)" % WARM_INTERVAL)
    except Exception as _e:
        log.error("warmer start failed: %s" % _e)

# ה-warmer פעיל כברירת מחדל. הגרסה הישנה כובתה כי משכה הכל מ-Apps Script ללא מטמון
# כל 30ש' (מונופוליזציה שחנקה כתיבות); הנוכחית קוראת כל מקור לפי הדגל וה-TTL שלו —
# Supabase מתרענן בזול, Sheets לא נקרא תכוף יותר מהיום. לכיבוי: DISABLE_WARMER=1
if os.environ.get("DISABLE_WARMER", "") != "1":
    _start_warmer()

# ── פוש "נכס נולד 🐥" — גלאי שמזהה נכס חדש שנכנס למערכת ושולח לכל הסוכנים והמנהלים ──
def _all_agent_push_ids():
    """כל טלפוני הסוכנים (9 ספרות) + מנהלים — נכס נולד נשלח לכולם."""
    ids = set()
    try:
        for ph in (web_contacts_phone_name() or {}):   # last9 -> שם, מאנשי קשר
            l = _last9(ph)
            if l: ids.add(l)
        for ph in (web_phone_name_map() or {}):
            l = _last9(ph)
            if l: ids.add(l)
        for ag in (_load_config().get("agents") or []):
            for fld in ("phone", "vphone"):
                l = _last9(ag.get(fld, ""))
                if l: ids.add(l)
    except Exception:
        pass
    try: ids |= set(_manager_push_ids())
    except Exception: pass
    return [i for i in ids if i]

def _nb_push_targets():
    """פוש נכס נולד — לכל חברי הצוות המוכרים (טלפון → שם) ולמנהלים. ההשהיות הוסרו (27/10)."""
    names_by_phone = {}
    for src_map in (web_contacts_phone_name(), web_phone_name_map()):
        for ph, nm in src_map.items():
            l = _last9(ph)
            if l and nm:
                names_by_phone.setdefault(l, nm)
    for ag in (_load_config().get("agents") or []):
        for fld in ("phone", "vphone"):
            l = _last9(ag.get(fld, ""))
            if l and ag.get("name"):
                names_by_phone.setdefault(l, ag["name"])
    ids = set(names_by_phone)
    try:
        ids |= set(_manager_push_ids())
    except Exception:
        pass
    return [i for i in ids if i]

_seen_newborns = set()
_seen_newborns_seeded = False
_NB_SEEN_PATH = os.path.join(os.environ.get("MAP_CACHE_DIR", "") or os.path.dirname(__file__), "newborn_seen.json")
_NB_PUSH_MAX_BURST = 15   # שסתום בטיחות: יותר מזה "חדשים" בבת אחת = אנומליה (איפוס מצב), לא מפציצים
_NB_PUSH_DIGEST_MAX = 80  # 16-80 חדשים = batch אמיתי (מכונת יד2 השלימה פער) → פוש מסכם אחד; מעל = אנומליה, שקט

def _nb_seen_load():
    """טעינת הסט מהדיסק (שורד restart/deploy — מונע הצפת פוש אחרי כל פריסה)."""
    global _seen_newborns, _seen_newborns_seeded
    try:
        with open(_NB_SEEN_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list) and data:
            _seen_newborns = set(str(x) for x in data)
            _seen_newborns_seeded = True
    except Exception:
        pass

def _nb_seen_save():
    try:
        with open(_NB_SEEN_PATH, "w", encoding="utf-8") as f:
            json.dump(sorted(_seen_newborns), f, ensure_ascii=False)
    except Exception:
        pass

def check_new_newborns():
    """מזהה נכס נולד חדש (diff מול הסט הקיים) ושולח פוש.
    הגנות מפני הצפה: (א) קריאה ריקה/כושלת לא זורעת ולא דוחפת; (ב) אם פתאום הרבה
    'חדשים' בבת אחת (איפוס מצב) — סופגים בשקט בלי פוש; (ג) הסט נשמר לדיסק לשרוד פריסות."""
    global _seen_newborns, _seen_newborns_seeded
    try:
        rows = fetch_newborn() or []
    except Exception:
        return
    keymap = {}
    for r in rows:
        if not _newborn_created_epoch(r):
            continue
        try: keymap[_nb_key(r)] = r
        except Exception: pass
    if not keymap:
        return   # קריאה ריקה/כושלת — לא לזרוע סט ריק (זה מה שגרם להצפת 300 פוש)
    if not _seen_newborns_seeded:
        _seen_newborns = set(keymap.keys())
        _seen_newborns_seeded = True
        _nb_seen_save()
        return
    new_keys = [k for k in keymap.keys() if k not in _seen_newborns]
    if len(new_keys) > _NB_PUSH_MAX_BURST:
        _seen_newborns |= set(keymap.keys())
        _nb_seen_save()
        if len(new_keys) <= _NB_PUSH_DIGEST_MAX:
            # batch גדול אמיתי (מכונת יד2 השלימה פער אחרי השבתה) — פוש מסכם אחד במקום שקט
            try:
                threading.Thread(target=send_push,
                    args=("נכס נולד 🐥", f"{len(new_keys)} נכסים חדשים נכנסו למערכת",
                          _nb_push_targets(), "/v2/newborn?f=new"), daemon=True).start()
            except Exception:
                pass
            log.warning(f"newborn push digest: {len(new_keys)} new at once — one summary push")
        else:
            # אנומליה (מצב אופס/שינוי מפתחות) — מסמנים כמוכרים בלי לדחוף, כדי לא להפציץ
            log.error(f"newborn push burst guard: {len(new_keys)} new at once — suppressed")
        return
    for k in new_keys:
        r = keymap[k]
        _addr = str(r.get("רחוב1", "") or r.get("רחוב", "") or "").strip()
        _city = str(r.get("עיר", "") or r.get("עיר / ישוב", "") or "").strip()
        label = (_addr + ((", " + _city) if _city else "")).strip(" ,") or "נכס חדש"
        try:
            threading.Thread(target=send_push,
                args=("נכס נולד 🐥", "נכס חדש נכנס למערכת: " + label, _nb_push_targets(),
                      "/v2/newborn?k=" + __import__("urllib.parse").parse.quote(k, safe="")),
                daemon=True).start()
        except Exception:
            pass
        _seen_newborns.add(k)
    if new_keys:
        _nb_seen_save()

def _newborn_push_loop():
    import time as _t
    _nb_seen_load()                    # טעינת הסט מהדיסק — אם קיים, לא זורעים מחדש (מונע הצפה אחרי deploy)
    _t.sleep(180)                      # השהיה ראשונית — לא להתחרות בטעינה הראשונה אחרי boot
    while True:
        try: check_new_newborns()
        except Exception: pass
        _t.sleep(600)                  # כל 10 דק' במקום 120ש' — עומס זניח על Apps Script
try:
    threading.Thread(target=_newborn_push_loop, daemon=True).start()
except Exception:
    pass

# ── וואטסאפ לסוכן על כל שיחה חדשה: תמלול + קישור להוסיף קונה ל"קונים שלי" ──────────
_seen_calls = set()
_seen_calls_seeded = False
_CALLS_SEEN_PATH = os.path.join(os.environ.get("MAP_CACHE_DIR", "") or os.path.dirname(__file__), "calls_seen.json")
_CALLS_WA_MAX_BURST = 8   # שסתום בטיחות — פרץ גדול מדי = חסימת WhatsApp

def _calls_seen_load():
    global _seen_calls, _seen_calls_seeded
    try:
        with open(_CALLS_SEEN_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list) and data:
            _seen_calls = set(str(x) for x in data)
            _seen_calls_seeded = True
    except Exception:
        pass

def _calls_seen_save():
    try:
        with open(_CALLS_SEEN_PATH, "w", encoding="utf-8") as f:
            # 30/09: בלי קיצוץ ל-4000 ממוינים — הקיצוץ השמיט מזהים שעדיין בגיליון, ואחרי כל
            # הפעלה-מחדש הם נראו "חדשים" → שסתום הפרץ דיכא גם שיחות אמיתיות. גיזום לפי הגיליון.
            json.dump(sorted(_seen_calls), f, ensure_ascii=False)
    except Exception:
        pass

# קישורים מקוצרים להוספת קונה — וואטסאפ שובר URL ארוך, אז שומרים את המטען בצד
# ומנפיקים /l/<token> קצר שמפנה לקישור העמוק המלא. נשמר לדיסק הקבוע.
_AB_LINKS_PATH = os.path.join(os.environ.get("MAP_CACHE_DIR", "") or os.path.dirname(__file__), "ab_links.json")
_AB_LINKS = None

def _ab_links():
    global _AB_LINKS
    if _AB_LINKS is None:
        try:
            with open(_AB_LINKS_PATH, "r", encoding="utf-8") as f:
                _AB_LINKS = json.load(f)
            if not isinstance(_AB_LINKS, dict): _AB_LINKS = {}
        except Exception:
            _AB_LINKS = {}
    return _AB_LINKS

def _ab_link_make(payload_b64):
    m = _ab_links()
    tok = _hashlib.md5(payload_b64.encode("utf-8")).hexdigest()[:8]
    m[tok] = payload_b64
    if len(m) > 3000:   # שמירה על גודל סביר — מוחקים את הישנים
        for _k in list(m.keys())[:len(m) - 3000]:
            m.pop(_k, None)
    try:
        with open(_AB_LINKS_PATH, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False)
    except Exception:
        pass
    return tok

APPLE_TEAM_ID = (os.environ.get("APPLE_TEAM_ID") or "").strip()

@app.route("/.well-known/apple-app-site-association")
@app.route("/apple-app-site-association")
def apple_app_site_association():
    """Universal Links (30/09, אייל): קישור https://…/l/<קוד> נפתח ישר באפליקציה באייפון.
    דורש APPLE_TEAM_ID ב-Render + Associated Domains (applinks:remax-bot.onrender.com) באפליקציה."""
    app_id = (APPLE_TEAM_ID + "." + APPLE_BUNDLE_ID) if APPLE_TEAM_ID else ""
    body = {"applinks": {"apps": [], "details": ([{"appID": app_id, "appIDs": [app_id],
                                                   "paths": ["/l/*"],
                                                   "components": [{"/": "/l/*"}]}] if app_id else [])}}
    return Response(json.dumps(body), mimetype="application/json")

@app.route("/l/<tok>")
def ab_short_link(tok):
    """קישור מקוצר להוספת קונה. אייפון/אנדרואיד: מנסה לפתוח את האפליקציה (remaxfamily://);
    אם לא נפתחה — מציג שני כפתורים (אפליקציה / דפדפן) במקום לקפוץ אוטומטית לדפדפן (30/09, אייל:
    הקפיצה האוטומטית שלחה משתמשי אייפון ל-web). ?in=1 = ניווט מתוך האפליקציה עצמה."""
    v = _ab_links().get(str(tok)[:16], "")
    if not v:
        return redirect("/app")
    target = "/app#ab=" + v
    if request.args.get("in"):
        return redirect(target)
    t16 = str(tok)[:16]
    native = NATIVE_URL_SCHEME + "://ab?t=" + t16
    base = (os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/")
    android = ("intent://ab?t=" + t16 + "#Intent;scheme=" + NATIVE_URL_SCHEME + ";package=" +
               NATIVE_ANDROID_PACKAGE + ";S.browser_fallback_url=" +
               _urlencode({"u": base + target})[2:] + ";end")
    store = (os.environ.get("APP_STORE_URL") or "").strip().strip("'\"")   # 01/10: קישור הורדת האפליקציה
    if store.upper().startswith("APP_STORE_URL="): store = store.split("=", 1)[1].strip()
    if store and not store.lower().startswith(("http://", "https://", "itms-apps://")):
        store = "https://" + store.lstrip("/")   # בלי https:// הקישור נהיה יחסי → Not Found בשרת שלנו
    if "'" in store or "<" in store: store = ""
    # 01/10 (אייל): כרטיס שיווקי גדול להורדת אפי מה-App Store (עיצוב: נייבי + זהב, בלי אימוג'י)
    _feat = ("<li style='margin:7px 0'><b style='color:#E4C56B'>פוש מיידי</b> על כל נכס נולד באזור שלך</li>"
             "<li style='margin:7px 0'><b style='color:#E4C56B'>תמלול וסיכום חכם</b> של כל שיחה, ישר לנייד</li>"
             "<li style='margin:7px 0'><b style='color:#E4C56B'>חתימה דיגיטלית</b> ללקוח בשניות, גם מרחוק</li>"
             "<li style='margin:7px 0'><b style='color:#E4C56B'>כניסה בזיהוי פנים</b> בלי סיסמאות וקודים</li>")
    store_html = ("<div style='margin:30px auto 0;max-width:340px;padding:22px 18px 20px;border-radius:22px;"
                  "background:linear-gradient(160deg,#1E3A5F,#0E1D33);border:1px solid #C29435;"
                  "box-shadow:0 10px 28px rgba(0,0,0,.35);text-align:right'>"
                  "<div style='font-size:20px;font-weight:800;color:#fff;text-align:center;margin-bottom:4px'>"
                  "יש לך אייפון? מצוין.</div>"
                  "<div style='font-size:15px;color:#DCD6C8;text-align:center;margin-bottom:14px'>"
                  "הורד את אפי וקבל את כל המשרד בכיס</div>"
                  "<ul style='list-style:none;padding:0;margin:0 0 18px;font-size:15px;color:#fff;line-height:1.45'>"
                  + _feat + "</ul>"
                  "<a href='" + store + "' style='display:block;padding:17px 18px;border-radius:16px;"
                  "background:linear-gradient(135deg,#E4C56B,#C29435);color:#0E1D33;font-size:18px;"
                  "font-weight:800;text-decoration:none;text-align:center;box-shadow:0 6px 18px rgba(194,148,53,.45)'>"
                  "הורדה חינם מה-App Store</a></div>") if store else ""
    btn = ("display:block;margin:12px auto;max-width:320px;padding:15px 18px;border-radius:14px;"
           "font-weight:700;text-decoration:none;font-size:16px;")
    return ("<!doctype html><html dir=rtl lang=he><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>RE/MAX Family</title></head>"
            "<body style='font-family:-apple-system,Arial,sans-serif;text-align:center;"
            "padding:48px 16px;background:#0E1D33;color:#fff'>"
            "<div id=msg style='margin:0 0 22px;font-weight:600;font-size:17px'>פותח את האפליקציה…</div>"
            "<div id=btns style='display:none'>"
            "<a id=appbtn href='" + native + "' style='" + btn + "background:#2E6BD6;color:#fff'>פתח באפליקציה</a>"
            "<a href='" + target + "' style='" + btn + "background:#fff;color:#1E3A5F'>המשך בדפדפן</a>" + store_html + "</div>"
            "<script>var T='" + target + "',N='" + native + "',A='" + android + "',S='" + store + "';"
            "var ua=navigator.userAgent,and=/Android/i.test(ua),"
            "ios=/iPhone|iPad|iPod/i.test(ua)||(/Macintosh/.test(ua)&&navigator.maxTouchPoints>1)||"
            "((('ontouchstart' in window)||navigator.maxTouchPoints>0)&&!and);"
            "function show(){document.getElementById('msg').textContent='איך לפתוח?';"
            "document.getElementById('btns').style.display='block';}"
            "if(and){document.getElementById('appbtn').href=A;location.href=A;setTimeout(show,1500);}"
            "else if(ios){try{location.href=N;}catch(e){}setTimeout(show,1200);"
            # לחיצה על 'פתח באפליקציה': אם האפליקציה לא נפתחה תוך 2.5ש' (הדף לא איבד פוקוס/לא הוסתר) → App Store
            "if(S){document.getElementById('appbtn').addEventListener('click',function(){var gone=false;"
            "function g(){gone=true;}window.addEventListener('blur',g);window.addEventListener('pagehide',g);"
            "document.addEventListener('visibilitychange',function(){if(document.hidden)g();});"
            "setTimeout(function(){if(!gone&&!document.hidden)location.href=S;},2500);});}}"
            "else{location.replace(T);}</script></body></html>")

def _wa_call_parts(c):
    """חלקי הודעת השיחה לסוכן — משותף להודעה החופשית ולתבנית call_summary."""
    disp, tel = _il_phone(c.get("caller_phone", ""))
    raw = str(c.get("transcript_summary", "") or "")
    text = re.sub(r"https?://\S+", "", raw)
    text = re.sub(r"\*", "", text)
    text = re.sub(r"AI מתמלל ומסכם שיחות", "", text)
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not re.sub(r"[\s.\-–—:·•]", "", re.sub(r"^\s*סיכום השיחה:?\s*", "", text)):
        text = ""
    st = str(c.get("status", "")).upper()
    st_he = "שיחה יוצאת" if st == "CALL2CALL" else ("נענתה" if _is_answered_status(st) else "לא נענתה")
    when = _fmt_il_dt(c.get("received_at", "")) or ""
    base = (os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/")
    import base64 as _b64c
    payload = json.dumps({"phone": (disp or tel or ""), "summary": text[:600]}, ensure_ascii=False)
    tok = _b64c.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    code = _ab_link_make(tok)   # קישור קצר — וואטסאפ שובר URL ארוך
    review = re.sub(r"[ \t]+", " ", str(c.get("call_review", "") or "").replace("*", "")).strip()
    return {"disp": disp, "agent": str(c.get("agent", "") or "").strip(), "when": when,
            "status": st_he, "text": text, "review": review, "code": code, "link": base + "/l/" + code}

def _wa_call_message(c):
    """בונה את הודעת הוואטסאפ לסוכן: תמלול/סיכום השיחה + קישור עמוק להוספת הקונה."""
    p = _wa_call_parts(c)
    lines = ["📞 *שיחה חדשה* — " + (p["disp"] or "מספר לא ידוע")]
    if p["agent"]: lines.append("👤 " + p["agent"])
    if p["when"]: lines.append("🕐 " + p["when"] + " · " + p["status"])
    lines.append("")
    lines.append("📝 " + (p["text"] if p["text"] else "אין סיכום לשיחה זו"))
    if p.get("review"):
        lines.append("")
        lines.append("🧭 ביקורת קצרה:")
        lines.append(p["review"])
    lines.append("")
    lines.append('➕ להוספת הקונה ל"קונים שלי":')
    lines.append(p["link"])
    return "\n".join(lines)

# תבנית UTILITY ייעודית לסיכום שיחה (5 פרמטרים בגוף + כפתור URL דינמי /l/{{1}}).
# ריק = לא בשימוש (נופלים ל-send_text → WA_TPL_NAME הכללית). להגדיר רק אחרי אישור Meta.
WA_TPL_CALL = os.environ.get("WA_TPL_CALL", "").strip()

def send_call_notice(to, c):
    """התראת שיחה לסוכן: בחלון 24ש' (או ב-Maytapi) — ההודעה המלאה; מחוצה לו — תבנית call_summary."""
    global _WA_LAST
    if not (_d360_on() and WA_TPL_CALL) or "@g.us" in str(to) or _wa_window_open(to):
        return send_text(to, _wa_call_message(c))
    if _quiet_mode():
        _WA_LAST = {"ok": False, "reason": "QUIET_MODE"}
        return False
    p = _wa_call_parts(c)
    def _v(x, dflt="—"):   # Meta דוחה פרמטר ריק
        x = _tpl_param(x)
        return x if x.strip() else dflt
    _t = re.sub(r"^\s*סיכום השיחה:?\s*", "", p["text"])   # בתבנית כבר יש 📝
    summary = _v(re.sub(r"\s*\n\s*[•\-]?\s*", " • ", _t).strip(" •"), "אין סיכום לשיחה זו")
    if p.get("review"):
        summary += " · ביקורת: " + re.sub(r"\s*\n\s*[•\-]?\s*", " · ", p["review"]).strip(" ·")
    params = [_v(p["disp"], "מספר לא ידוע"), _v(p["agent"]), _v(p["when"]), _v(p["status"]), summary[:700]]
    payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": _wa_digits(to),
               "type": "template",
               "template": {"name": WA_TPL_CALL, "language": {"code": WA_TPL_LANG},
                            "components": [
                                {"type": "body", "parameters": [{"type": "text", "text": x} for x in params]},
                                {"type": "button", "sub_type": "url", "index": "0",
                                 "parameters": [{"type": "text", "text": p["code"]}]}]}}
    try:
        ok, r = _d360_post_message(payload)
        _WA_LAST = {"ok": ok, "provider": "360dialog", "mode": "template:" + WA_TPL_CALL,
                    "status": r.status_code, "to": _wa_digits(to), "resp": (r.text or "")[:400]}
        log.info(f"send_call_notice[360] → {_wa_digits(to)} · {r.status_code} ok={ok} · {(r.text or '')[:150]}")
        return ok
    except Exception as e:
        _WA_LAST = {"ok": False, "provider": "360dialog", "reason": str(e)[:200]}
        log.error(f"send_call_notice error: {e}")
        return False

def build_daily_digest(now_ts=None):
    """מייל סיכום 12:00 (10/09, פיילוט אוצר): פגישות/פולו-אפ שתואמו ב-24 השעות האחרונות,
    פגישות היום ומחר, פולו-אפ להיום, שיחות יוצאות (click2call) עם סיכום, ומוני שיחות נכנסות.
    מחזיר {subject, html, text, counts}. Make (סנריו 'סיכום יומי 12:00') שולח את ה-html ב-Gmail."""
    import datetime as _dt
    try:
        from zoneinfo import ZoneInfo
        _tz = ZoneInfo("Asia/Jerusalem")
    except Exception:
        _tz = _dt.timezone(_dt.timedelta(hours=3))
    now_ts = float(now_ts or time.time())
    now = _dt.datetime.fromtimestamp(now_ts, _tz)
    today = now.date(); tomorrow = today + _dt.timedelta(days=1)
    day_start = _dt.datetime(today.year, today.month, today.day, tzinfo=_tz).timestamp()
    since = now_ts - 86400
    def _d(s):   # 'YYYY-MM-DD' / 'YYYY-MM-DDTHH:MM' → (date, 'HH:MM')
        s = str(s or "").strip()
        try: d = _dt.date.fromisoformat(s[:10])
        except Exception: return None, ""
        return d, (s[11:16] if len(s) >= 16 else "")
    def _when(rec):
        d, t = _d(rec.get("date", ""))
        return (d.strftime("%d/%m") + (" " + t if t else "")) if d else ""
    def _esc(x):
        return (str(x or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    def _clean(raw):
        t = re.sub(r"https?://\S+", "", str(raw or ""))
        t = re.sub(r"\*", "", t); t = re.sub(r"AI מתמלל ומסכם שיחות", "", t)
        t = re.sub(r"[ \t]+", " ", t).strip()
        if not re.sub(r"[\s.\-–—:·•]", "", re.sub(r"^\s*סיכום השיחה:?\s*", "", t)): t = ""
        return t
    new_m, today_m, tomorrow_m, fu_today = [], [], [], []
    for k, st in (_nb_statuses() or {}).items():
        try:
            if st.get("status") not in ("meeting", "followup") or st.get("done"): continue
            d, t = _d(st.get("date", ""))
            row = {"kind": "פגישה" if st.get("status") == "meeting" else "פולו-אפ", "agent": st.get("agent", ""),
                   "by": st.get("by", "") or st.get("agent", ""), "addr": st.get("addr", ""), "owner": st.get("owner", ""),
                   "ophone": st.get("ophone", ""), "when": _when(st), "note": st.get("note", ""), "tag": st.get("tag", "")}
            if float(st.get("ts") or 0) >= since: new_m.append(row)
            if d == today and st.get("status") == "meeting": today_m.append(row)
            if d == tomorrow and st.get("status") == "meeting": tomorrow_m.append(row)
            if d == today and st.get("status") == "followup": fu_today.append(row)
        except Exception:
            continue
    calls_out, ans_in, missed_in = [], 0, 0
    try:
        rows = web_fetch_raw("שיחות") or []
    except Exception as e:
        log.warning(f"digest: calls failed: {e}"); rows = []
    for c in rows:
        try:
            e = _epoch_from_iso(c.get("received_at", ""))
            st = str(c.get("status", "") or "").upper().strip()
            if st == "CALL2CALL" and e >= since:
                calls_out.append({"agent": c.get("agent", ""), "phone": _il_phone(c.get("caller_phone", ""))[0] or c.get("caller_phone", ""),
                                  "time": _fmt_il_dt(c.get("received_at", "")), "dur": c.get("duration_sec", ""),
                                  "summary": _clean(c.get("transcript_summary", ""))})
            elif e >= day_start and st != "CALL2CALL":
                if _is_answered_status(st): ans_in += 1
                else: missed_in += 1
        except Exception:
            continue
    calls_out.sort(key=lambda x: x.get("time", ""), reverse=True)
    for lst in (new_m, today_m, tomorrow_m, fu_today): lst.sort(key=lambda x: x.get("when", ""))
    try:
        office = ((_load_config() or {}).get("v2_office") or {}).get("name") or "המשרד"
    except Exception:
        office = "המשרד"
    counts = {"meetings_new": len(new_m), "meetings_today": len(today_m), "meetings_tomorrow": len(tomorrow_m),
              "followups_today": len(fu_today), "calls_out": len(calls_out), "calls_in_answered": ans_in, "calls_in_missed": missed_in}
    stamp = now.strftime("%d/%m/%Y %H:%M")
    subject = f"סיכום פגישות ושיחות · {stamp} · {office}"
    # ── טקסט ──
    L = [f"סיכום {office} · {stamp}", ""]
    def _mline(r):
        s = f"{r['kind']} · {r['when'] or 'ללא מועד'} · {r['addr']}"
        if r.get("owner") or r.get("ophone"): s += f" · {r.get('owner','')} {r.get('ophone','')}".rstrip()
        s += f" · לסוכן: {r['agent']}"
        if r.get("by") and r["by"] != r["agent"]: s += f" · תיאם: {r['by']}"
        if r.get("note"): s += f" · הערה: {r['note']}"
        return s
    def _sec(title, rows, fmt, empty):
        L.append(title); L.extend(("- " + fmt(r)) for r in rows) if rows else L.append("- " + empty); L.append("")
    _sec("תואמו ב-24 השעות האחרונות:", new_m, _mline, "אין פגישות חדשות")
    _sec("פגישות היום:", today_m, _mline, "אין פגישות היום")
    _sec("פגישות מחר:", tomorrow_m, _mline, "אין פגישות מחר")
    _sec("פולו-אפ להיום:", fu_today, _mline, "אין פולו-אפ להיום")
    def _cline(c):
        s = f"{c['time']} · {c['agent']} → {c['phone']}" + (f" · {c['dur']} שנ'" if c.get("dur") else "")
        return s + (f" · {c['summary']}" if c.get("summary") else " · אין סיכום")
    _sec("שיחות יוצאות (click2call) ב-24 השעות האחרונות:", calls_out, _cline, "אין שיחות יוצאות")
    L.append(f"שיחות נכנסות היום: נענו {ans_in} · לא נענו {missed_in}")
    text = "\n".join(L)
    # ── HTML ──
    def _hsec(title, rows, fmt, empty):
        body = "".join(f"<li style='margin:0 0 8px'>{fmt(r)}</li>" for r in rows) if rows else f"<li style='color:#6B7280'>{_esc(empty)}</li>"
        return f"<h3 style='margin:18px 0 6px;color:#1E3A5F;font-size:16px'>{_esc(title)}</h3><ul style='margin:0;padding-inline-start:18px'>{body}</ul>"
    def _hm(r):
        s = f"<b>{_esc(r['kind'])}</b> · {_esc(r['when'] or 'ללא מועד')} · {_esc(r['addr'])}"
        if r.get("owner") or r.get("ophone"): s += f" · {_esc(r.get('owner',''))} {_esc(r.get('ophone',''))}"
        s += f" · לסוכן: <b>{_esc(r['agent'])}</b>"
        if r.get("by") and r["by"] != r["agent"]: s += f" · תיאם/ה: {_esc(r['by'])}"
        if r.get("note"): s += f"<br><span style='color:#5B6472'>הערה: {_esc(r['note'])}</span>"
        return s
    def _hc(c):
        s = f"{_esc(c['time'])} · <b>{_esc(c['agent'])}</b> → {_esc(c['phone'])}" + (f" · {_esc(c['dur'])} שנ'" if c.get("dur") else "")
        return s + (f"<br><span style='color:#5B6472'>{_esc(c['summary'])}</span>" if c.get("summary") else " · <span style='color:#6B7280'>אין סיכום</span>")
    html = (f"<div dir=\"rtl\" style=\"font-family:Heebo,Arial,sans-serif;color:#1E3A5F;max-width:640px;margin:0 auto;padding:16px;background:#F2EFE7\">"
            f"<div style='background:#fff;border-radius:20px;padding:18px 20px;box-shadow:0 6px 20px rgba(30,58,95,.06)'>"
            f"<h2 style='margin:0 0 4px;font-size:20px'>סיכום פגישות ושיחות</h2>"
            f"<div style='color:#6B7280;font-size:13px'>{_esc(office)} · {_esc(stamp)}</div>"
            f"<div style='margin:14px 0 4px;font-size:14px'>תואמו ב-24ש': <b>{counts['meetings_new']}</b> · היום: <b>{counts['meetings_today']}</b> · מחר: <b>{counts['meetings_tomorrow']}</b> · פולו-אפ להיום: <b>{counts['followups_today']}</b> · שיחות יוצאות: <b>{counts['calls_out']}</b></div>"
            + _hsec("תואמו ב-24 השעות האחרונות", new_m, _hm, "אין פגישות חדשות")
            + _hsec("פגישות היום", today_m, _hm, "אין פגישות היום")
            + _hsec("פגישות מחר", tomorrow_m, _hm, "אין פגישות מחר")
            + _hsec("פולו-אפ להיום", fu_today, _hm, "אין פולו-אפ להיום")
            + _hsec("שיחות יוצאות (click2call) ב-24 השעות האחרונות", calls_out, _hc, "אין שיחות יוצאות")
            + f"<div style='margin-top:16px;font-size:13px;color:#5B6472'>שיחות נכנסות היום: נענו <b>{ans_in}</b> · לא נענו <b>{missed_in}</b></div>"
            "</div></div>")
    return {"subject": subject, "html": html, "text": text, "counts": counts}

@app.route("/api/digest", methods=["GET"])
def api_digest():
    """סיכום 12:00 ל-Make (מייל): מפתח משותף DIGEST_KEY (env) ב-?k=. ריק = כבוי (403)."""
    import hmac as _h
    k = str(request.args.get("k", "") or "").strip()
    if not DIGEST_KEY or not k or not _h.compare_digest(k, DIGEST_KEY):
        return jsonify({"ok": False, "error": "forbidden"}), 403
    d = build_daily_digest()
    return jsonify({"ok": True, "subject": d["subject"], "html": d["html"], "text": d["text"], "counts": d["counts"]})

# ── דוח יומי למשרד (אייל 15/09): שיחות · החתמות · שת"פ/נכס נולד · קונים · תהליכים — יומי/שבוע/חודש/שנה ──
def _rep_tz():
    import datetime as _dt
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Asia/Jerusalem")
    except Exception:
        return _dt.timezone(_dt.timedelta(hours=3))

def _rep_date(s):
    """תאריך של רשומה בכל פורמט שבמערכת → date (שעון ישראל) או None.
    'DD/MM/YYYY[ HH:MM]' ו-'DD.MM.YYYY' נקראים ישירות (בלי המרת אזור-זמן — הם כבר שעון ישראל);
    ISO עם אזור-זמן מומר לישראל; ISO בלי אזור-זמן = ישראל."""
    import datetime as _dt
    s = str(s or "").strip()
    if not s:
        return None
    m = re.match(r"^(\d{1,2})[./](\d{1,2})[./](\d{4})", s)
    if m:
        try: return _dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except Exception: return None
    try:
        d = _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo is not None:
            d = d.astimezone(_rep_tz())
        return d.date()
    except Exception:
        pass
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try: return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except Exception: return None
    return None

def _rep_periods(day):
    """יומי / מתחילת השבוע (ראשון) / מתחילת החודש / מתחילת השנה — כולם עד היום המבוקש כולל."""
    import datetime as _dt
    wk = day - _dt.timedelta(days=(day.weekday() + 1) % 7)   # weekday: שני=0 … ראשון=6
    m1 = day.replace(day=1)
    pm_end = m1 - _dt.timedelta(days=1)                      # [01/12 אייל] 'חודש שעבר' — החודש הקודם כולו
    return {"day": (day, day), "week": (wk, day), "month": (m1, day),
            "year": (day.replace(month=1, day=1), day), "prev_month": (pm_end.replace(day=1), pm_end)}

_REP_PERIOD_HE = (("day", "אתמול"), ("week", "השבוע"), ("month", "החודש"), ("year", "השנה"))

def _rep_count(items, getdate, periods, key=None):
    """מונים לכל תקופה + פירוט לפי key (סוכן/משרד/תווית) לכל תקופה."""
    from collections import Counter as _C
    out = {p: 0 for p in periods}
    by = {p: _C() for p in periods}
    for it in items:
        try:
            d = getdate(it)
        except Exception:
            d = None
        if not d:
            continue
        for p, (a, b) in periods.items():
            if a <= d <= b:
                out[p] += 1
                if key:
                    try: k = key(it) or "—"
                    except Exception: k = "—"
                    by[p][k] += 1
    return out, by

# ── [USAGE-REPORT 05/10] דוח שימוש יומי (אייל): זמן באפליקציה + פעולות לפי סוכן — אותם נתונים כמו /v2/activity ──
USAGE_CATS = (("wa_nb", "וואטסאפ לנכס נולד"), ("buyer_add", "קונים שהוכנסו"), ("prop_search", "חיפושי נכסים"),
              ("buyer_search", "חיפושי קונים"), ("login", "כניסות"), ("other", "אחר"))
_USAGE_SYSTEM = ("Fireberry", "אפי", "system")

def usage_action_cat(action):
    """שם פעולה ביומן → עמודה בדוח."""
    a = str(action or "").strip()
    if "וואטסאפ — נכס נולד" in a:
        return "wa_nb"
    if a == "הוספת קונה":
        return "buyer_add"
    # 05/10 (אימות חי): חיפוש אחד במסך הנכסים רושם 3 פעולות במקביל (נכסים + נכס נולד + בלעדיות) —
    # סופרים רק את "חיפוש נכסים", כדי שחיפוש אחד = 1 (השאר מופיעים בטבלת כל הפעולות)
    if a == "חיפוש נכסים":
        return "prop_search"
    if a in ("חיפוש קונים", "חיפוש קונה AI"):
        return "buyer_search"
    # "כניסה", "כניסה עם Google/Apple", "(קוד קבוע)", "(קישור ראשון)" — לא "כניסת בדיקה כסוכן"
    if a.startswith("כניסה"):
        return "login"
    return "other"

def usage_report_aggregate(time_rows, items):
    """זמן (מפעימות) + פעולות (מהיומן) → שורה לכל סוכן, ממוינת לפי זמן; סך הכול; ספירת כל סוגי הפעולות.
    פעולות מערכת (Fireberry/אפי) לא נכנסות לטבלת הסוכנים — רק לספירת הפעולות."""
    import collections as _col
    rows = {}
    def _row(name):
        name = re.sub(r"\s+", " ", name).strip()   # "דנה  כהן" (רווח כפול בפעימות) → "דנה כהן"
        k = _canon_key(name) or name
        r = rows.get(k)
        if r is None:
            r = rows[k] = {"name": name, "min": 0, "actions": 0, **{c: 0 for c, _ in USAGE_CATS}}
        return r
    for t in time_rows or []:
        if str(t.get("name", "")).strip():
            _row(str(t["name"]).strip())["min"] += int(t.get("min") or 0)
    acts = _col.Counter()
    for it in items or []:
        a = str(it.get("action", "") or "").strip()
        if not a or a.startswith("מיקום:"):   # [PRESENCE 19/10] שורת מיקום אוטומטית — לא פעולה של הסוכן
            continue
        acts[a] += 1
        nm = str(it.get("name", "") or "").strip()
        if not nm or nm in _USAGE_SYSTEM or str(it.get("role", "")) == "system":
            continue
        r = _row(nm)
        r[usage_action_cat(a)] += 1
        r["actions"] += 1
    out = sorted(rows.values(), key=lambda r: (-r["min"], -r["actions"], r["name"]))
    tot = {"name": "סה\"כ", "min": sum(r["min"] for r in out), "actions": sum(r["actions"] for r in out),
           **{c: sum(r[c] for r in out) for c, _ in USAGE_CATS}}
    return {"rows": out, "total": tot, "action_counts": acts.most_common()}

def build_usage_report(day=None):
    """הדוח ליום (date; ברירת מחדל היום, שעון ישראל): מחצות עד חצות."""
    import datetime as _dt
    tz = _rep_tz()
    now = _dt.datetime.now(tz)
    if day is None:
        day = now.date()
    t0 = _dt.datetime(day.year, day.month, day.day, tzinfo=tz)
    t1 = t0 + _dt.timedelta(days=1)
    try:
        trows = _usage_rows(t0, t1)
    except Exception as e:
        log.warning(f"usage report: pings failed: {e}")
        trows = []
    try:
        items = _activity_merge(_activity_fetch(t0.timestamp(), today=(day == now.date())))
        items = [it for it in items if t0.timestamp() <= float(it.get("ts", 0) or 0) < t1.timestamp()]
    except Exception as e:
        log.warning(f"usage report: activity failed: {e}")
        items = []
    u = usage_report_aggregate(trows, items)
    u["day"] = day.isoformat()
    return u

def _fmt_minutes(m):
    m = int(m or 0)
    return (f"{m // 60} ש׳" + (f" {m % 60} ד׳" if m % 60 else "")) if m >= 60 else f"{m} ד׳"

def render_usage_table(u):
    """טבלת הדוח — HTML בטוח למייל (טבלאות, עיצוב מוטמע, RTL; בלי flex/grid)."""
    import html as _h
    F = "font-family:Heebo,Arial,sans-serif"
    th = f"padding:7px 6px;{F};font-size:11.5px;color:#6B7280;font-weight:700;text-align:center;border-bottom:1px solid #E9E4D8"
    td = f"padding:7px 6px;{F};font-size:13px;color:#1E3A5F;text-align:center;border-bottom:1px solid #F0EDE3"
    rows = u.get("rows") or []
    if not rows:
        return f"<div style='{F};font-size:13px;color:#6B7280;padding:6px 0'>לא נרשם שימוש באפליקציה ביום הזה</div>"
    head = (f"<tr><th style='{th};text-align:right'>סוכן</th><th style='{th}'>זמן</th>"
            + "".join(f"<th style='{th}'>{_h.escape(lb)}</th>" for _, lb in USAGE_CATS) + "</tr>")
    def _tr(r, bold=False):
        w = "font-weight:800;" if bold else ""
        bg = "background:#F7F5EE;" if bold else ""
        return (f"<tr style='{bg}'><td style='{td};{w}text-align:right;white-space:nowrap'>{_h.escape(str(r['name']))}</td>"
                f"<td style='{td};{w}white-space:nowrap'>{_fmt_minutes(r['min'])}</td>"
                + "".join(f"<td style='{td};{w}'>{r[c] or '–'}</td>" for c, _ in USAGE_CATS) + "</tr>")
    tbl = (f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' dir='rtl' style='border-collapse:collapse'>"
           + head + "".join(_tr(r) for r in rows) + _tr(u["total"], True) + "</table>")
    ac = u.get("action_counts") or []
    acts = ""
    if ac:
        acts = (f"<div style='{F};font-size:13px;font-weight:800;color:#1E3A5F;margin:14px 0 6px'>כל הפעולות שנרשמו</div>"
                f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' dir='rtl' style='border-collapse:collapse'>"
                + "".join(f"<tr><td style='{td};text-align:right'>{_h.escape(a.replace('📲', '').strip())}</td><td style='{td};width:60px;font-weight:800'>{n}</td></tr>" for a, n in ac)
                + "</table>")
    return tbl + acts

def render_usage_report_page(u, office):
    """העמוד העצמאי (/v2/reports/daily) — אותה טבלה עם כותרת, מוכן גם להדבקה במייל."""
    import html as _h, datetime as _dt
    F = "font-family:Heebo,Arial,sans-serif"
    try:
        dstr = _dt.date.fromisoformat(u.get("day", "")).strftime("%d/%m/%Y")
    except Exception:
        dstr = u.get("day", "")
    t = u.get("total") or {}
    return ("<!DOCTYPE html><html dir='rtl' lang='he'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>יומן שימוש · {_h.escape(dstr)}</title></head><body style='margin:0;background:#F2EFE7'>"
            "<div dir='rtl' style='background:#F2EFE7;padding:12px 0'><table role='presentation' width='640' align='center' cellpadding='0' cellspacing='0' style='max-width:640px;margin:0 auto'>"
            f"<tr><td style='padding:6px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#1E3A5F;border-radius:22px'><tr><td style='padding:18px 20px;{F}'>"
            f"<div style='font-size:21px;font-weight:800;color:#fff'>יומן שימוש · {_h.escape(office)}</div>"
            f"<div style='font-size:13px;color:#D9DEE8;margin-top:4px'>יום {_h.escape(dstr)} · {len(u.get('rows') or [])} סוכנים · זמן כולל {_fmt_minutes(t.get('min'))} · {t.get('actions', 0)} פעולות</div>"
            "</td></tr></table></td></tr>"
            f"<tr><td style='padding:8px 6px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#fff;border-radius:18px'><tr><td style='padding:14px 16px'>{render_usage_table(u)}</td></tr></table></td></tr>"
            f"<tr><td style='padding:10px;{F};font-size:11.5px;color:#6B7280;text-align:center'>זמן = זמן פעיל באפליקציה (כמו במסך יומן השימוש) · הופק על ידי אפי</td></tr>"
            "</table></div></body></html>")

REPORT_KEY = (os.environ.get("REPORT_KEY", "") or "").strip()

@app.route("/v2/reports/daily", methods=["GET"])
def v2_reports_daily():
    """דוח שימוש יומי כ-HTML מוכן למייל. ?key=REPORT_KEY (env; ריק = כבוי) · ?d=YYYY-MM-DD (ברירת מחדל: היום)."""
    import hmac as _hm, datetime as _dt
    k = (request.args.get("key", "") or "").strip()
    if not REPORT_KEY or not k or not _hm.compare_digest(k, REPORT_KEY):
        return Response("forbidden", status=403, mimetype="text/plain")
    day = None
    if request.args.get("d"):
        try:
            day = _dt.date.fromisoformat(request.args["d"].strip())
        except Exception:
            return Response("bad date (YYYY-MM-DD)", status=400, mimetype="text/plain")
    u = build_usage_report(day)
    office = ((_load_config() or {}).get("v2_office") or {}).get("name") or "המשרד"
    resp = Response(render_usage_report_page(u, office), mimetype="text/html")
    resp.headers["Cache-Control"] = "no-store"
    return resp

def bpage_report_counts(pages, items, P, agent_of):
    """[BPAGE-REPORT 08/10] דף קונה לפי סוכן לכל תקופה: דפים שהוקמו (created_at), שליחות (נכסים שנוספו
    לאותו דף באותה דקה = שליחה אחת) ונכסים שנשלחו. → {new, sends, items, by: {סוכן: {new, sends, items}}}"""
    pmap = {p.get("id"): p for p in (pages or [])}
    ag = lambda p: str(agent_of(p) or "").strip() or "ללא סוכן"
    new_all, new_by = _rep_count(list(pmap.values()), lambda p: _rep_date(p.get("created_at", "")), P, key=ag)
    its = [dict(i, _ag=ag(pmap[i.get("page_id")])) for i in (items or []) if i.get("page_id") in pmap]
    batches = {}
    for i in its:
        batches.setdefault((i.get("page_id"), str(i.get("added_at") or "")[:16]), i)
    snd_all, snd_by = _rep_count(list(batches.values()), lambda i: _rep_date(i.get("added_at", "")), P, key=lambda i: i["_ag"])
    it_all, it_by = _rep_count(its, lambda i: _rep_date(i.get("added_at", "")), P, key=lambda i: i["_ag"])
    by = {}
    for per, src in (("new", new_by), ("sends", snd_by), ("items", it_by)):
        for p, cnt in src.items():
            for a, nn in cnt.items():
                by.setdefault(a, {}).setdefault(per, {})[p] = nn
    return {"new": dict(new_all), "sends": dict(snd_all), "items": dict(it_all), "by": by}

def render_bpage_table(bp):
    """[BPAGE-REPORT 08/10] טבלת 'דף קונה לפי סוכן' — HTML בטוח למייל. אתמול / החודש לכל מדד."""
    import html as _h
    F = "font-family:Heebo,Arial,sans-serif"
    th = f"padding:7px 6px;{F};font-size:11.5px;color:#6B7280;font-weight:700;text-align:center;border-bottom:1px solid #E9E4D8"
    td = f"padding:7px 6px;{F};font-size:13px;color:#1E3A5F;text-align:center;border-bottom:1px solid #F0EDE3"
    by = (bp or {}).get("by") or {}
    g = lambda d, m, p: int(((d or {}).get(m) or {}).get(p, 0) or 0)
    rows = [a for a in by if any(g(by[a], m, p) for m in ("new", "sends", "items") for p in ("day", "month"))]
    if not rows:
        return f"<div style='{F};font-size:13px;color:#6B7280;padding:6px 0'>לא הוקמו ולא נשלחו דפי קונה החודש</div>"
    rows.sort(key=lambda a: (-g(by[a], "sends", "month"), -g(by[a], "new", "month"), a))
    cell = lambda d, m: f"{g(d, m, 'day') or '–'} · {g(d, m, 'month') or '–'}"
    head = (f"<tr><th style='{th};text-align:right'>סוכן</th><th style='{th}'>דפים שהוקמו</th><th style='{th}'>שליחות</th>"
            f"<th style='{th}'>נכסים שנשלחו</th></tr>")
    tot = {m: {"day": int(((bp or {}).get(m) or {}).get("day", 0) or 0), "month": int(((bp or {}).get(m) or {}).get("month", 0) or 0)} for m in ("new", "sends", "items")}
    def _tr(name, d, bold=False):
        w = "font-weight:800;background:#F7F5EE;" if bold else ""
        return (f"<tr><td style='{td};{w}text-align:right;white-space:nowrap'>{_h.escape(str(name))}</td>"
                + "".join(f"<td style='{td};{w}white-space:nowrap'>{cell(d, m)}</td>" for m in ("new", "sends", "items")) + "</tr>")
    return (f"<div style='{F};font-size:11.5px;color:#6B7280;margin-bottom:4px'>בכל עמודה: אתמול · החודש</div>"
            f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' dir='rtl' style='border-collapse:collapse'>"
            + head + "".join(_tr(a, by[a]) for a in rows) + _tr("סה\"כ", tot, True) + "</table>")

def build_office_report(day=None):
    """הדוח היומי (אייל 15/09). day = התאריך המדווח (ברירת מחדל: אתמול, שעון ישראל).
    מחזיר {subject, html, text, data}. כל מקור נתונים עטוף — כשל באחד לא מפיל את הדוח."""
    import datetime as _dt
    tz = _rep_tz()
    now = _dt.datetime.now(tz)
    if day is None:
        day = (now - _dt.timedelta(days=1)).date()
    P = _rep_periods(day)
    timing = {}
    def _safe(fn, what):
        t0 = time.time()
        _REPORT_LAST["stage"] = what; _REPORT_LAST["stage_at"] = time.time()   # אבחון: איפה הבנייה עומדת
        try:
            return fn() or []
        except Exception as e:
            log.warning(f"daily report: {what} failed: {e}")
            return []
        finally:
            timing[what] = round(time.time() - t0, 1)
    try:
        office = ((_load_config() or {}).get("v2_office") or {}).get("name") or "המשרד"
    except Exception:
        office = "המשרד"
    # ── שיחות ──
    calls = _safe(lambda: web_fetch_raw("שיחות"), "calls")
    c_all, c_by = _rep_count(calls, lambda c: _rep_date(c.get("received_at", "")), P, key=lambda c: _canon_agent_name(str(c.get("agent", "") or "").strip()))
    c_ans, _ = _rep_count([c for c in calls if _is_answered_status(str(c.get("status", "") or ""))], lambda c: _rep_date(c.get("received_at", "")), P)
    # ── החתמות ──
    sigs = _safe(get_signings, "signings")
    s_all, s_by = _rep_count(sigs, lambda g: _rep_date(g.get("received_at", "")), P, key=lambda g: _canon_agent_name(str(g.get("agent", "") or "").strip()))
    s_lab = {}
    for lab in ("קונים", "מוכר", "בלעדיות", "שכירות"):
        s_lab[lab], _ = _rep_count([g for g in sigs if _deal_label(g.get("deal_type", "")) == lab], lambda g: _rep_date(g.get("received_at", "")), P)
    # ── שת"פ (משרדים אחרים) ונכס נולד ──
    shtaf = _safe(fetch_external_exclusives, "shtaf")
    _xoff = lambda r: str(r.get("office", "") or "").strip() or "ללא שם משרד"
    _xd = lambda r: _rep_date(r.get("first_seen", "")) or _rep_date(r.get("received_at", ""))   # 15/09: נראה-לראשונה מהסורק, לא זמן קליטה
    _excl_on = lambda v: str(v or "").strip().lower() in ("1", "1.0", "true", "yes", "כן", "בלעדי")
    x_all, x_by = _rep_count(shtaf, _xd, P, key=_xoff)
    _, x_excl_by = _rep_count([r for r in shtaf if _excl_on(r.get("excl"))], _xd, P, key=_xoff)
    # המשרד שלנו (כל הסניפים כאחד) — מודעות שנראו לראשונה ביד2 + כמה מהן בבלעדיות (אייל 15/09)
    props = _safe(fetch_sheet_rows, "office_props")
    _pd = lambda r: _rep_date(r.get("_y2_first_seen", "") or r.get("תאריך יצירה", ""))
    o_all, _ = _rep_count(props, _pd, P)
    o_excl, _ = _rep_count([r for r in props if _excl_on(r.get("בלעדיות"))], _pd, P)
    branches = len(set(str(r.get("_y2_office_id", "") or "").strip() for r in props if r.get("_y2_office_id")))
    # 15/09 (אייל): ההשוואה בין המשרדים = מודעות **בפרסום כרגע** ביד2 (אותו מדד כמו 'המשרד שלנו' במסך הנכסים)
    from collections import Counter as _C1
    x_active = _C1(_xoff(r) for r in shtaf)
    x_active_excl = _C1(_xoff(r) for r in shtaf if _excl_on(r.get("excl")))
    o_active = len(props)
    o_active_excl = sum(1 for r in props if _excl_on(r.get("בלעדיות")))
    nb = _safe(fetch_newborn, "newborn")
    _nbd = lambda r: _rep_date(r.get("נוצר בתאריך", ""))
    # 15/09 (אייל): כפילויות — אותה מודעה מגיעה גם מפיירברי (הצינור הישן) וגם מסריקת יד2.
    # מפתח: טלפון בעל הנכס (9 ספרות); בלי טלפון — רחוב+מספר+עיר. נשמרת המוקדמת (לא נספרת פעמיים כ'חדשה').
    def _nb_key(r):
        for k in ("טלפון בעל הנכס-:", "טלפון בעל הנכס:", "טלפון בעל הנכס", "owner_phone", "טלפון"):
            p9 = re.sub(r"\D", "", str(r.get(k, "") or ""))[-9:]
            if len(p9) == 9:
                return "p:" + p9
        addr = " ".join(str(r.get(k, "") or "") for k in ("רחוב", "כתובת", "street")).replace("קריית", "קרית")
        nums = re.findall(r"\d+", addr); words = [w for w in re.sub(r"[^֐-׿ ]", " ", addr).split() if len(w) >= 2][:3]
        city = str(r.get("עיר", "") or r.get("עיר / ישוב", "") or "").strip().replace("קריית", "קרית")
        return ("a:" + " ".join(words) + "|" + (nums[0] if nums else "") + "|" + city) if words and nums else ""
    _seen = {}
    for r in nb:
        k = _nb_key(r)
        if not k:
            _seen[id(r)] = r; continue
        cur = _seen.get(k)
        if cur is None or (_excl_epoch(r.get("נוצר בתאריך", "")) or 0) < (_excl_epoch(cur.get("נוצר בתאריך", "")) or 0):
            _seen[k] = r
    nb_dupes = len(nb) - len(_seen)
    nb = list(_seen.values())
    _NB_CITIES = ("קרית חיים", "קרית אתא", "קרית מוצקין", "קרית ביאליק", "קרית ים")
    def _nb_city(r):
        c = str(r.get("עיר", "") or r.get("עיר / ישוב", "") or "").strip().replace("קריית", "קרית")
        zone = " ".join(str(r.get(k, "") or "") for k in ("שכונה", "רחוב", "כתובת", "תיאור נכס")).replace("קריית", "קרית")
        if "קרית חיים" in (c + " " + zone):
            return "קרית חיים"           # מזרחית+מערבית — כולל שורות שהעיר בהן 'חיפה'
        for k in _NB_CITIES:
            if k in c: return k
        for k in _NB_CITIES:             # אין עיר (הצינור הישן) — מהכתובת/השכונה/התיאור
            if k in zone: return k
        return c or ""
    n_all, n_city = _rep_count(nb, _nbd, P, key=_nb_city)
    from collections import Counter as _C0
    n_city_total = _C0(_nb_city(r) for r in nb)
    for _d0 in (n_city_total,) + tuple(n_city.values()):   # לא-ידוע לא מוצג (אייל 15/09 'תוריד את הללא עיר')
        _d0.pop("", None); _d0.pop("—", None)
    # ── קונים ──
    buyers = _safe(_fetch_manual_buyers, "buyers")
    b_all, b_by = _rep_count(buyers, lambda r: _rep_date(r.get("date", "")), P, key=lambda r: _canon_agent_name(str(r.get("agent", "") or "").strip()))
    # ── תהליכים ועסקאות ──
    deals = _safe(_deals_load, "deals")
    def _dagent(it):
        ags = it.get("agents") or []
        return _canon_agent_name(str(ags[0] if ags else (it.get("by", "") or "")).strip()) or "—"
    def _dcreated(it):
        d = _rep_date(it.get("created", ""))
        if d: return d
        try: return _dt.datetime.fromtimestamp(float(it.get("ts") or 0), tz).date() if it.get("ts") else None
        except Exception: return None
    d_open, d_open_by = _rep_count(deals, _dcreated, P, key=_dagent)
    closed = [it for it in deals if it.get("deal")]
    d_closed, d_closed_by = _rep_count(closed, lambda it: _rep_date(it.get("close_date", "")), P, key=_dagent)
    lawyer_now = [it for it in deals if not it.get("deal") and str(it.get("stage", "") or "").strip() == 'אצל עו"ד']
    from collections import Counter as _C
    lawyer_by = _C(_dagent(it) for it in lawyer_now)
    open_now = sum(1 for it in deals if not it.get("deal"))
    _REPORT_LAST["stage"] = "render"
    # ── סריקות אחרונות ──
    try: scan_office = _props_updated(fetch_sheet_rows()) or "—"
    except Exception: scan_office = "—"
    try: scan_shtaf = _excl_updated_stamp(shtaf) or "—"
    except Exception: scan_shtaf = "—"
    scan_nb = "—"
    try:
        best, be = "", 0.0
        for r in nb:
            v = str(r.get("נוצר בתאריך", "") or ""); e = _excl_epoch(v)
            if e > be: be, best = e, v
        scan_nb = best[:16] or "—"
    except Exception:
        pass
    # ── תובנות (מבוססות נתונים בלבד) ──
    ins = []
    try:
        days_m = max(1, (day - P["month"][0]).days + 1)
        avg_calls = c_all["month"] / days_m
        if c_all["day"] == 0:
            ins.append("אפס שיחות נכנסות ביום המדווח — לבדוק שהמרכזיה/הוובהוק מזרימים.")
        elif avg_calls and c_all["day"] >= avg_calls * 1.5:
            ins.append(f"יום חזק בשיחות: {c_all['day']} מול ממוצע חודשי של {avg_calls:.1f} ליום.")
        elif avg_calls and c_all["day"] <= avg_calls * 0.5:
            ins.append(f"יום חלש בשיחות: {c_all['day']} מול ממוצע חודשי של {avg_calls:.1f} ליום.")
        if c_all["day"]:
            rate = 100.0 * c_ans["day"] / c_all["day"]
            if rate < 60: ins.append(f"רק {rate:.0f}% מהשיחות אתמול נענו — {c_all['day'] - c_ans['day']} לא נענו, שווה 'חייג חזרה'.")
        if c_by["week"]:
            top, n = c_by["week"].most_common(1)[0]
            ins.append(f"הכי הרבה שיחות השבוע: {top} ({n}).")
        if s_all["day"] == 0 and c_all["day"] >= 10:
            ins.append("הרבה שיחות ואפס החתמות אתמול — פער בין לידים לפגישות.")
        if s_lab["בלעדיות"]["month"] and s_lab["מוכר"]["month"] and s_lab["בלעדיות"]["month"] > s_lab["מוכר"]["month"]:
            ins.append("יש החתמות בלעדיות בלי טופס מוכר תואם החודש — לבדוק זוגות חסרים.")
        # אנחנו מול השוק (החודש): דירוג לפי מודעות חדשות, כולל בלעדיות
        others = sorted(x_active.items(), key=lambda kv: -kv[1])
        if others:
            o1, n1 = others[0]
            if o_active >= n1:
                ins.append(f"{office} מובילה את השוק: {o_active} נכסים בפרסום ({o_active_excl} בבלעדיות) מול {n1} של {o1} — פער של {o_active - n1}.")
            else:
                pos = 1 + sum(1 for _, n in others if n > o_active)
                ins.append(f"{o1} מוביל את השוק עם {n1} נכסים בפרסום; אנחנו במקום {pos} עם {o_active} ({o_active_excl} בבלעדיות).")
        # 09/10 (אייל): בלי תובנות על תהליכים ועסקאות (אצל עו"ד / אפס סגירות)
        if scan_office != "—":
            so = _rep_date(scan_office)
            if so and (day - so).days >= 1:
                ins.append(f"סריקת נכסי המשרד האחרונה {scan_office} — לא רצה ביום המדווח.")
    except Exception as e:
        log.warning(f"daily report insights: {e}")
    # [USAGE-REPORT 05/10] זמן ופעולות באפליקציה ביום המדווח — אותם נתונים כמו מסך יומן השימוש
    try:
        usage = build_usage_report(day)
    except Exception as e:
        log.warning(f"daily report: usage failed: {e}")
        usage = {"rows": [], "total": {}, "action_counts": []}
    # ── דף קונה לפי סוכן (אייל 08/10): דפים שהוקמו ושליחות (אצווה של נכסים שנוספו יחד = שליחה) ──
    bpages = _safe(lambda: (_sbdb.bpage_all() or []) if (_sbdb and _sbdb.enabled()) else [], "bpages")
    bp_items = _safe(lambda: (_sbdb.bpage_items([p["id"] for p in bpages]) or []) if bpages else [], "bpage_items")
    bp_data = bpage_report_counts(bpages, bp_items, P, lambda p: _canon_agent_name(_display_name_for(str(p.get("agent_name") or ""), p.get("agent_phone", ""))))
    data = {"day": day.isoformat(), "office": office, "usage": usage, "bpage": bp_data,
            "calls": c_all, "calls_answered": c_ans, "calls_by_agent": {p: dict(v) for p, v in c_by.items()},
            "signings": s_all, "signings_by_label": s_lab, "signings_by_agent": {p: dict(v) for p, v in s_by.items()},
            "shtaf": x_all, "shtaf_by_office": {p: dict(v) for p, v in x_by.items()},
            "shtaf_excl_by_office": {p: dict(v) for p, v in x_excl_by.items()},
            "office_new": o_all, "office_new_excl": o_excl, "branches": branches,
            "office_active": o_active, "office_active_excl": o_active_excl,
            "shtaf_active_by_office": dict(x_active), "shtaf_active_excl_by_office": dict(x_active_excl),
            "newborn": n_all, "newborn_by_city": {p: dict(v) for p, v in n_city.items()}, "newborn_city_total": dict(n_city_total), "newborn_dupes": nb_dupes,
            "buyers": b_all, "buyers_by_agent": {p: dict(v) for p, v in b_by.items()},
            "deals_opened": d_open, "deals_closed": d_closed, "deals_closed_by_agent": {p: dict(v) for p, v in d_closed_by.items()},
            "deals_opened_by_agent": {p: dict(v) for p, v in d_open_by.items()},
            "lawyer_now": len(lawyer_now), "lawyer_by_agent": dict(lawyer_by), "open_now": open_now,
            "scans": {"office": scan_office, "shtaf": scan_shtaf, "newborn": scan_nb}, "insights": ins, "timing": timing}
    # ── רינדור ──
    dstr = day.strftime("%d/%m/%Y")
    subject = f"דוח יומי {office} · {dstr}"
    def _esc(x): return str(x or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    def _row(label, vals, bold=False):
        cells = "".join(f"<td style='padding:7px 10px;text-align:center;border-bottom:1px solid #EFEAE0;{'font-weight:800' if bold else ''}'>{_esc(v)}</td>" for v in vals)
        return f"<tr><td style='padding:7px 10px;border-bottom:1px solid #EFEAE0;{'font-weight:800' if bold else ''}'>{_esc(label)}</td>{cells}</tr>"
    def _table(title, rows):
        head = "".join(f"<th style='padding:7px 10px;text-align:center;color:#6B7280;font-weight:600;font-size:12px'>{h}</th>" for _, h in _REP_PERIOD_HE)
        return (f"<h3 style='margin:18px 0 6px;color:#1E3A5F;font-size:16px'>{_esc(title)}</h3>"
                f"<table dir='rtl' style='width:100%;border-collapse:collapse;font-size:14px'><tr><th></th>{head}</tr>{''.join(rows)}</table>")
    def _vals(c): return [c[p] for p, _ in _REP_PERIOD_HE]
    def _by_list(by, p, n=6):
        return ", ".join(f"{a} ({k})" for a, k in by[p].most_common(n)) if by[p] else "—"
    H = []
    H.append(_table("שיחות", [_row("שיחות נכנסות", _vals(c_all), True), _row("נענו", _vals(c_ans)),
                              _row("לא נענו", [c_all[p] - c_ans[p] for p, _ in _REP_PERIOD_HE])]))
    H.append(f"<div style='font-size:12.5px;color:#5B6472;margin-top:4px'>לפי סוכן (השבוע): {_esc(_by_list(c_by, 'week'))}</div>")
    H.append(_table("החתמות", [_row("סה\"כ", _vals(s_all), True), _row("קונים", _vals(s_lab["קונים"])), _row("מוכרים", _vals(s_lab["מוכר"])),
                               _row("בלעדיות", _vals(s_lab["בלעדיות"])), _row("שכירות", _vals(s_lab["שכירות"]))]))
    H.append(f"<div style='font-size:12.5px;color:#5B6472;margin-top:4px'>לפי סוכן (החודש): {_esc(_by_list(s_by, 'month', 8))}</div>")
    H.append(_table("נכסים שיצאו לשוק", [_row("שת\"פ (משרדים אחרים)", _vals(x_all), True), _row("נכס נולד (פרטיים)", _vals(n_all), True)]))
    H.append(f"<div style='font-size:12.5px;color:#5B6472;margin-top:4px'>שת\"פ לפי משרד — אתמול: {_esc(_by_list(x_by, 'day'))}<br>החודש: {_esc(_by_list(x_by, 'month', 8))}</div>")
    H.append(_table("קונים שנכנסו למערכת", [_row("קונים", _vals(b_all), True)]))
    H.append(f"<div style='font-size:12.5px;color:#5B6472;margin-top:4px'>לפי סוכן (החודש): {_esc(_by_list(b_by, 'month', 8))}</div>")
    H.append(_table("תהליכים ועסקאות", [_row("תהליכים שנפתחו", _vals(d_open)), _row("עסקאות שנסגרו", _vals(d_closed), True)]))
    # 08/10 (אייל): בלי פירוט העסקאות לפי שמות סוכנים — מספרים בלבד
    H.append(f"<div style='font-size:12.5px;color:#5B6472;margin-top:4px'>פתוחים כרגע: <b>{open_now}</b> · אצל עו\"ד: <b>{len(lawyer_now)}</b></div>")
    H.append(f"<h3 style='margin:18px 0 6px;color:#1E3A5F;font-size:16px'>סריקות אחרונות</h3>"
             f"<div style='font-size:13.5px'>נכסי המשרד (יד2): <b>{_esc(scan_office)}</b> · שת\"פ: <b>{_esc(scan_shtaf)}</b> · נכס נולד (מודעה אחרונה): <b>{_esc(scan_nb)}</b></div>")
    if ins:
        H.append("<h3 style='margin:18px 0 6px;color:#7A5E1C;font-size:16px'>תובנות</h3><ul style='margin:0;padding-inline-start:18px;font-size:13.5px'>"
                 + "".join(f"<li style='margin:0 0 6px'>{_esc(i)}</li>" for i in ins) + "</ul>")
    html = (f"<div dir=\"rtl\" style=\"font-family:Heebo,Arial,sans-serif;color:#1E3A5F;max-width:680px;margin:0 auto;padding:16px;background:#F2EFE7\">"
            f"<div style='background:#fff;border-radius:20px;padding:18px 20px;box-shadow:0 6px 20px rgba(30,58,95,.06)'>"
            f"<h2 style='margin:0 0 4px;font-size:20px'>דוח יומי · {_esc(office)}</h2>"
            f"<div style='color:#6B7280;font-size:13px'>יום {_esc(dstr)} · השבוע מ-{P['week'][0].strftime('%d/%m')} · הופק {now.strftime('%d/%m/%Y %H:%M')}</div>"
            + "".join(H) + "</div></div>")
    # ── קישור לדוח המעוצב (15/09): המייל דרך Apps Script הוא טקסט (ונחתך) — הקישור פותח את המצגת בדפדפן ──
    _base = (os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/")
    _tvk = (os.environ.get("TV_KEY", "") or "").strip()
    report_url = f"{_base}/api/daily-report?d={day.isoformat()}" + (f"&k={_tvk}" if _tvk else "")
    data["report_url"] = report_url
    html = html.replace("<h2 style='margin:0 0 4px;font-size:20px'>",
                        f"<a href='{report_url}' style='display:inline-block;margin:0 0 12px;padding:10px 16px;background:#2E6BD6;color:#fff;border-radius:12px;text-decoration:none;font-weight:800'>פתח את הדוח המעוצב</a>"
                        "<h2 style='margin:0 0 4px;font-size:20px'>", 1)
    # ── טקסט ──
    L = [subject, f"יום {dstr} · השבוע מ-{P['week'][0].strftime('%d/%m')} · הופק {now.strftime('%d/%m/%Y %H:%M')}", "",
         f"לדוח המעוצב (מצגת): {report_url}", "",
         "(אתמול · השבוע · החודש · השנה)", ""]
    def _tl(label, c): L.append(f"{label}: " + " · ".join(f"{h} {c[p]}" for p, h in _REP_PERIOD_HE))
    L.append("— שיחות —"); _tl("נכנסות", c_all); _tl("נענו", c_ans)
    L.append("לפי סוכן (השבוע): " + _by_list(c_by, "week")); L.append("")
    L.append("— החתמות —"); _tl("סה\"כ", s_all); _tl("קונים", s_lab["קונים"]); _tl("מוכרים", s_lab["מוכר"]); _tl("בלעדיות", s_lab["בלעדיות"]); _tl("שכירות", s_lab["שכירות"])
    L.append("לפי סוכן (החודש): " + _by_list(s_by, "month", 8)); L.append("")
    L.append("— נכסים שיצאו לשוק —"); _tl("שת\"פ", x_all); _tl("נכס נולד", n_all)
    for _c, _tot in sorted(n_city_total.items(), key=lambda kv: -kv[1])[:8]:
        L.append(f"  {_c}: פעילים {_tot} · " + " · ".join(f"{h} {n_city[p].get(_c, 0)}" for p, h in _REP_PERIOD_HE))
    L.append(f"נכסים חדשים שלנו ביד2: " + " · ".join(f"{h} {o_all[p]}" for p, h in _REP_PERIOD_HE) + f" (בבלעדיות ביד2 החודש {o_excl['month']} · החתמות בלעדיות החודש {s_lab['בלעדיות']['month']})")
    _mk = sorted([(office, o_active, o_active_excl)] + [(o, n, x_active_excl.get(o, 0)) for o, n in x_active.items()], key=lambda t: -t[1])
    L.append("בפרסום כרגע ביד2 לפי משרד: " + ", ".join(f"{o} {n} ({e} בלעדיות)" for o, n, e in _mk[:10]))
    L.append("שת\"פ לפי משרד — אתמול: " + _by_list(x_by, "day")); L.append("שת\"פ לפי משרד — החודש: " + _by_list(x_by, "month", 8)); L.append("")
    L.append("— קונים —"); _tl("נכנסו למערכת", b_all); L.append("לפי סוכן (החודש): " + _by_list(b_by, "month", 8)); L.append("")
    L.append("— תהליכים ועסקאות —"); _tl("נפתחו", d_open); _tl("נסגרו", d_closed)
    L.append(f"פתוחים כרגע {open_now} · אצל עו\"ד {len(lawyer_now)}"); L.append("")
    _bpd = bp_data or {}
    L.append("— דף קונה —")
    L.append("דפים שהוקמו — אתמול %s · החודש %s · שליחות — אתמול %s · החודש %s" % (
        (_bpd.get("new") or {}).get("day", 0), (_bpd.get("new") or {}).get("month", 0),
        (_bpd.get("sends") or {}).get("day", 0), (_bpd.get("sends") or {}).get("month", 0)))
    for _a, _v in sorted((_bpd.get("by") or {}).items(), key=lambda kv: -((kv[1].get("sends") or {}).get("month", 0))):
        if (_v.get("sends") or {}).get("month") or (_v.get("new") or {}).get("month"):
            L.append(f"  {_a}: הוקמו {(_v.get('new') or {}).get('month', 0)} · שליחות {(_v.get('sends') or {}).get('month', 0)} (החודש)")
    L.append("")
    L.append(f"סריקות אחרונות: נכסי המשרד {scan_office} · שת\"פ {scan_shtaf} · נכס נולד {scan_nb}")
    _ur = usage.get("rows") or []
    if _ur:
        L += ["", "— זמן ופעולות באפליקציה —"]
        L += [f"{r['name']}: {_fmt_minutes(r['min'])} · " + " · ".join(f"{lb} {r[c]}" for c, lb in USAGE_CATS if r[c]) for r in _ur]
    if ins: L += ["", "— תובנות —"] + ["- " + i for i in ins]
    return {"subject": subject, "html": html, "text": "\n".join(L), "data": data}

def render_office_report_page(rep):
    """עמוד מצגת לישיבת צוות (אייל 15/09: 'מסודר ושיווקי לצופה'). מהנתונים של build_office_report.
    היירו נייבי עם לוגו המשרד + הישג היום; כרטיסי מדדים; פודיום סוכנים; 'אנחנו מול השוק'
    (3 הסניפים כמשרד אחד, כולל בלעדיות); צנרת; תובנות. מספרים תמיד מחוץ לפסים."""
    import datetime as _dt
    d = rep["data"]; office = d.get("office") or "המשרד"
    def _e(x): return str(x or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    try: dstr = _dt.date.fromisoformat(d["day"]).strftime("%d/%m/%Y")
    except Exception: dstr = d.get("day", "")
    try:
        _dd = _dt.date.fromisoformat(d["day"]); wkstr = (_dd - _dt.timedelta(days=(_dd.weekday() + 1) % 7)).strftime("%d/%m")
        mname = ("ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר")[_dd.month - 1]
    except Exception:
        wkstr, mname = "", "החודש"
    try:
        import effie_v2 as _ev
        effie_logo = _ev.EFFIE_LOGO_SVG.format(w=34, h=31, beak="#fff")
    except Exception:
        effie_logo = ""
    PH = (("day", "אתמול"), ("week", "השבוע"), ("month", "החודש"), ("year", "השנה"))
    calls, ans = d["calls"], d["calls_answered"]
    sig = d["signings"]; lab = d["signings_by_label"]
    o_all, o_excl = d.get("office_new") or {}, d.get("office_new_excl") or {}
    branches = d.get("branches") or 0
    # ── אנחנו מול השוק (החודש) ──
    # 15/09 (אייל): השוואה לפי נכסים **בפרסום כרגע** ביד2 — אותו מדד לכולם (לנו: כמו 'המשרד שלנו' במסך הנכסים)
    o_act, o_act_ex = d.get("office_active", 0), d.get("office_active_excl", 0)
    xact = d.get("shtaf_active_by_office") or {}; xex = d.get("shtaf_active_excl_by_office") or {}
    market = [(office, o_act, o_act_ex, True)] + [(o, n, xex.get(o, 0), False) for o, n in xact.items()]
    market.sort(key=lambda t: -t[1])
    pos = next((i + 1 for i, t in enumerate(market) if t[3]), 1)
    n_offices = len(market)
    runner = next((t for t in market if not t[3]), None)
    gap = (o_act - runner[1]) if runner else 0
    # ── היירו: המצב בשוק ──
    if pos == 1 and runner and gap > 0:
        hero_title = "מקום 1 בשוק"
        hero_sub = f"{o_act} נכסים בפרסום ביד2, מתוכם {o_act_ex} בבלעדיות — פער של {gap} מול {runner[0]} ({n_offices} משרדים בהשוואה)"
    elif pos == 1:
        hero_title = "מקום 1 בשוק"
        hero_sub = f"{o_act} נכסים בפרסום ביד2, מתוכם {o_act_ex} בבלעדיות"
    else:
        hero_title = f"מקום {pos} מתוך {n_offices} בשוק"
        hero_sub = f"{o_act} נכסים בפרסום ביד2 ({o_act_ex} בבלעדיות) · המוביל: {market[0][0]} עם {market[0][1]}"
    hero_sub += f" · נכסים חדשים שלנו החודש: {o_all.get('month', 0)}"
    hero_stats = "".join(f"<div class='hs'><div class='hn'>{v}</div><div class='hl'>{_e(l)}</div></div>" for v, l in (
        (o_act, "נכסים בפרסום ביד2"), (lab["בלעדיות"]["month"], "החתמות בלעדיות החודש"),
        (d["deals_closed"]["year"], "עסקאות שנסגרו השנה"), (calls["month"], "שיחות נכנסות החודש")))
    # ── כרטיסי מדדים ──
    def _kpi(title, c, sub="", accent="#1E3A5F"):
        small = " · ".join(f"<span style='white-space:nowrap'>{h} <b>{c.get(p, 0)}</b></span>" for p, h in (PH[0], PH[1], PH[3]))
        return (f"<div class='kpi'><div class='kt'>{_e(title)} <span class='kh'>החודש</span></div><div class='kv' style='color:{accent}'>{c.get('month', 0)}</div>"
                f"<div class='ks'>{small}</div>" + (f"<div class='ks2'>{_e(sub)}</div>" if sub else "") + "</div>")
    rate = (100.0 * ans["day"] / calls["day"]) if calls["day"] else None
    kpis = "".join([
        _kpi("שיחות נכנסות", calls, f"נענו החודש {ans['month']}" + (f" ({100.0 * ans['month'] / calls['month']:.0f}%)" if calls['month'] else "") + f" · אתמול {ans['day']}"),
        _kpi("החתמות", sig, f"קונים {lab['קונים']['month']} · מוכרים {lab['מוכר']['month']} · בלעדיות {lab['בלעדיות']['month']} (החודש)", "#7A5E1C"),
        _kpi("נכסים חדשים שלנו", o_all, f"בבלעדיות: אתמול {o_excl.get('day', 0)} · החודש {o_excl.get('month', 0)}", "#C29435"),
        _kpi("קונים חדשים", d["buyers"], "", "#157A43"),
        _kpi("עסקאות שנסגרו", d["deals_closed"], f"פתוחים {d['open_now']} · אצל עו\"ד {d['lawyer_now']}", "#2E6BD6"),
    ])
    # ── פודיום סוכנים: ניקוד משולב ──
    from collections import defaultdict as _dd_
    sc = _dd_(lambda: {"calls": 0, "sigs": 0, "buyers": 0, "closed": 0})
    for a, n in (d["calls_by_agent"].get("week") or {}).items(): sc[a]["calls"] += n
    for a, n in (d["signings_by_agent"].get("month") or {}).items(): sc[a]["sigs"] += n
    for a, n in (d["buyers_by_agent"].get("month") or {}).items(): sc[a]["buyers"] += n
    for a, n in (d["deals_closed_by_agent"].get("year") or {}).items(): sc[a]["closed"] += n
    sc.pop("—", None); sc.pop("", None)
    rank = sorted(sc.items(), key=lambda kv: -(kv[1]["calls"] + 5 * kv[1]["sigs"] + 3 * kv[1]["buyers"] + 20 * kv[1]["closed"]))[:10]
    mx = {k: max([v[k] for _, v in rank] + [1]) for k in ("calls", "sigs", "buyers", "closed")}
    def _bar(v, m, color):
        w = int(100 * v / m) if m else 0
        return f"<div class='cell'><b class='num'>{v}</b><div class='bar'><div class='fill' style='width:{w}%;background:{color}'></div></div></div>"
    medal = {0: "#E4C56B", 1: "#C9CDD4", 2: "#D9A066"}
    rows = "".join(f"<tr><td class='nm'><span class='pos' style='background:{medal.get(i, '#EFEAE0')}'>{i+1}</span>{_e(a)}</td>"
                   f"<td>{_bar(v['calls'], mx['calls'], '#1E3A5F')}</td><td>{_bar(v['sigs'], mx['sigs'], '#C29435')}</td>"
                   f"<td>{_bar(v['buyers'], mx['buyers'], '#157A43')}</td><td>{_bar(v['closed'], mx['closed'], '#2E6BD6')}</td></tr>"
                   for i, (a, v) in enumerate(rank))
    leaders = (f"<div class='tbl'><table class='lead'><tr><th>סוכן</th><th>שיחות · השבוע</th><th>החתמות · החודש</th><th>קונים · החודש</th><th>סגירות · השנה</th></tr>{rows}</table></div>"
               if rank else "<div class='empty'>עדיין אין פעילות לפי סוכן בתקופה</div>")
    # ── אנחנו מול השוק ──
    mm = max([t[1] for t in market] + [1])
    mrows = ""
    shown = list(enumerate(market[:12]))
    if not any(t[3] for _, t in shown):   # אנחנו מחוץ ל-9 הראשונים → בכל זאת מוצגים, במקום האמיתי (אייל 15/09)
        shown.append(next((i, t) for i, t in enumerate(market) if t[3]))
    for i, (name, n, ex, ours) in shown:
        w = int(100 * n / mm) if mm else 0
        mrows += (f"<div class='mrow{' ours' if ours else ''}'><div class='ml'><span class='mp'>{i+1}</span>{_e(name)}</div>"
                  f"<div class='cell'><b class='num'>{n}</b><div class='bar'><div class='fill' style='width:{w}%;background:{'#C29435' if ours else '#2C4C77'}'></div></div></div>"
                  f"<div class='mx'>{ex} בבלעדיות ביד2</div></div>")
    if not mrows: mrows = "<div class='empty'>אין מודעות חדשות החודש</div>"
    # ── צנרת ──
    def _lst(dct): return ", ".join(f"{_e(a)} ({n})" for a, n in sorted((dct or {}).items(), key=lambda kv: -kv[1])) or "—"
    # 08/10 (אייל): צנרת העסקאות בלי שמות סוכנים — מספרים בלבד
    law = ""; closed_m = ""; opened_m = str((d.get("deals_opened") or {}).get("month", 0))
    ins = "".join(f"<div class='ins'>{_e(i)}</div>" for i in (d.get("insights") or [])) or "<div class='empty'>אין תובנות מיוחדות ליום הזה</div>"
    # ── נכס נולד לפי ערים (אייל 15/09): פעילים כרגע + נוספו לפי תקופה ──
    nct = d.get("newborn_city_total") or {}; nbc = d.get("newborn_by_city") or {}
    cities = sorted(nct.items(), key=lambda kv: -kv[1])[:8]
    nb_rows = "".join(f"<tr><td class='nm'>{_e(c)}</td><td class='tot'>{t}</td>" + "".join(f"<td>{(nbc.get(p) or {}).get(c, 0)}</td>" for p, _ in PH) + "</tr>" for c, t in cities)
    nb_tot_row = (f"<tr class='sum'><td class='nm'>סה\"כ</td><td class='tot'>{sum(nct.values())}</td>" + "".join(f"<td>{d['newborn'].get(p, 0)}</td>" for p, _ in PH) + "</tr>") if cities else ""
    _dup = d.get("newborn_dupes") or 0
    nb_sec = (f"<div class='sec'><h2>נכס נולד לפי ערים<small>מודעות של פרטיים — הזדמנויות לגיוס" + (f" · אחרי ניכוי {_dup} כפילויות (פיירברי+יד2)" if _dup else "") + "</small></h2>"
              + (f"<div class='tbl'><table class='cty'><tr><th>עיר</th><th>פעילים כרגע</th>" + "".join(f"<th>{h}</th>" for _, h in PH) + f"</tr>{nb_rows}{nb_tot_row}</table></div>" if cities else "<div class='empty'>אין מודעות פרטיות</div>")
              + "</div>")
    sc_ = d.get("scans") or {}
    css = """
    *{box-sizing:border-box}body{margin:0;background:#F2EFE7;color:#1E3A5F;font-family:Heebo,Arial,sans-serif}
    .wrap{max-width:1180px;margin:0 auto;padding:22px 22px 48px}
    .hero{background:linear-gradient(135deg,#0E1D33,#2C4C77);color:#fff;border-radius:26px;padding:26px 28px;box-shadow:0 10px 30px rgba(14,29,51,.25);position:relative;overflow:hidden}
    .hero:after{content:'';position:absolute;inset-inline-start:-80px;top:-120px;width:360px;height:360px;border-radius:50%;background:rgba(228,197,107,.12)}
    .htop{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;position:relative;z-index:1}
    .hbrand{display:flex;align-items:center;gap:14px}.hlogo{width:74px;height:74px;border-radius:50%;background:#fff;display:flex;align-items:center;justify-content:center;padding:9px;box-shadow:0 0 0 3px #E4C56B}
    .hlogo img{width:100%;height:100%;object-fit:contain}.hlogo .init{font-size:30px;font-weight:800;color:#1E3A5F}
    .hero h1{margin:0;font-size:30px;font-weight:800;line-height:1.1}.hero .hsub{color:#D9DEE8;font-size:15px;margin-top:4px}
    .effie{display:flex;align-items:center;gap:12px;color:#E4C56B;font-size:13px}.effie b{display:block;font-size:17px;color:#fff;line-height:1}
    .back{display:inline-block;padding:9px 14px;border:1.5px solid rgba(255,255,255,.55);border-radius:12px;color:#fff;text-decoration:none;font-weight:800;font-size:13px;background:rgba(255,255,255,.08)}.back:hover{background:rgba(255,255,255,.16)}
    @media print{.back{display:none}}
    .ach{margin-top:20px;position:relative;z-index:1}.ach .t{font-size:13px;letter-spacing:.06em;color:#E4C56B;font-weight:700;text-transform:uppercase}
    .ach .h{font-size:38px;font-weight:800;line-height:1.1;margin:4px 0 6px}.ach .s{color:#D9DEE8;font-size:15px;max-width:820px}
    .hstats{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:20px;position:relative;z-index:1}
    .hs{background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.14);border-radius:16px;padding:12px 14px}.hn{font-size:30px;font-weight:800;color:#E4C56B;line-height:1}.hl{font-size:12.5px;color:#D9DEE8;margin-top:4px}
    .grid{display:grid;grid-template-columns:repeat(5,1fr);gap:14px;margin-top:18px}
    .kpi{background:#fff;border-radius:20px;padding:18px 18px 14px;box-shadow:0 6px 20px rgba(30,58,95,.06);display:flex;flex-direction:column;min-height:196px}
    .kpi .ks{display:grid;grid-template-columns:1fr;gap:2px}.kpi .ks span{display:flex;justify-content:space-between}.kpi .ks2{margin-top:auto;padding-top:8px}
    .kt{font-size:14px;color:#6B7280;font-weight:600}.kh{font-size:11px;color:#C29435;font-weight:800;margin-inline-start:4px}.kv{font-size:50px;font-weight:800;line-height:1.05;margin:6px 0 4px}
    .ks{font-size:13px;color:#5B6472}.ks b{color:#1E3A5F}.ks2{font-size:12.5px;color:#6B7280;margin-top:6px;border-top:1px solid #EFEAE0;padding-top:6px}
    .sec{background:#fff;border-radius:22px;padding:20px 22px;box-shadow:0 6px 20px rgba(30,58,95,.06);margin-top:18px}
    .sec h2{margin:0 0 12px;font-size:20px;font-weight:800}.sec h2 small{font-weight:500;color:#6B7280;font-size:13px;margin-inline-start:8px}
    .two{display:grid;grid-template-columns:1.2fr 1fr;gap:18px}
    .tbl{overflow-x:auto}table.lead{width:100%;min-width:560px;border-collapse:collapse;font-size:15px}table.lead th{color:#6B7280;font-weight:600;font-size:12.5px;text-align:right;padding:4px 8px}
    table.lead td{padding:7px 8px;border-top:1px solid #F1EDE3;vertical-align:middle}td.nm{font-weight:800;white-space:nowrap;width:1%}
    .pos{display:inline-block;width:26px;height:26px;border-radius:50%;color:#231700;font-size:13px;font-weight:800;text-align:center;line-height:26px;margin-inline-end:8px}
    .cell{display:grid;grid-template-columns:30px 1fr;align-items:center;gap:8px}.num{font-size:15px;font-weight:800;color:#1E3A5F;text-align:center}
    .bar{background:#F2EFE7;border-radius:999px;height:16px;overflow:hidden}.bar .fill{height:100%;border-radius:999px}
    .mrow{display:grid;grid-template-columns:200px 1fr 110px;gap:12px;align-items:center;padding:8px 10px;border-radius:14px;margin:4px 0}
    .mrow.ours{background:#FBF3DD;border:1px solid #E4C56B}.ml{font-size:15px;font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .mp{display:inline-block;width:22px;height:22px;border-radius:50%;background:#EFEAE0;color:#1E3A5F;font-size:12px;font-weight:800;text-align:center;line-height:22px;margin-inline-end:8px}.ours .mp{background:#C29435;color:#fff}
    .mx{font-size:12.5px;color:#7A5E1C;font-weight:700;white-space:nowrap}
    table.cty{width:100%;min-width:520px;border-collapse:collapse;font-size:15px}table.cty th{color:#6B7280;font-weight:600;font-size:12.5px;text-align:center;padding:4px 8px}table.cty th:first-child{text-align:right}
    table.cty td{padding:8px;border-top:1px solid #F1EDE3;text-align:center;font-weight:700}table.cty td.nm{text-align:right;font-weight:800}table.cty td.tot{color:#7A5E1C;font-size:17px}table.cty tr.sum td{background:#F7F5EE;border-top:2px solid #E4C56B}
    .pipe{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.pbox{background:#F7F5EE;border-radius:16px;padding:14px}.pbox .n{font-size:34px;font-weight:800}.pbox .l{font-size:13px;color:#6B7280}.pbox .w{font-size:13px;margin-top:6px}
    .ins{background:#FBF3DD;border-inline-start:4px solid #C29435;border-radius:12px;padding:10px 14px;margin:8px 0;font-size:15px}
    .empty{color:#6B7280;font-size:14px}.ft{margin-top:18px;color:#6B7280;font-size:12.5px;text-align:center}
    @media(max-width:900px){.grid{grid-template-columns:1fr 1fr}.two{grid-template-columns:1fr}.hstats{grid-template-columns:1fr 1fr}.ach .h{font-size:28px}.kv{font-size:40px}.mrow{grid-template-columns:1fr;gap:4px}.mx{justify-self:start}.hbrand{flex:1}.pipe{grid-template-columns:1fr}}
    @media print{body{background:#fff}.kpi,.sec{box-shadow:none;border:1px solid #EFEAE0}.hero{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
    """
    init = _e(office[:1])
    return (f"<!doctype html><html lang='he' dir='rtl'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{_e(rep['subject'])}</title><link href='https://fonts.googleapis.com/css2?family=Heebo:wght@400;600;700;800&display=swap' rel='stylesheet'><style>{css}</style></head><body><div class='wrap'>"
            f"<div class='hero'><div class='htop'><div class='hbrand'><div class='hlogo'><img src='/assets/logo' alt='' onerror=\"this.outerHTML='<span class=init>{init}</span>'\"></div>"
            f"<div><h1>סיכום יומי · {_e(office)}</h1><div class='hsub'>יום {_e(dstr)} · השבוע מ-{_e(wkstr)} · הנתונים לפי אתמול / השבוע / החודש / השנה</div></div></div>"
            f"<div class='effie'><a href='/v2/home' onclick=\"if(history.length>1){{history.back();return false;}}\" class='back'>חזרה לאפליקציה</a>{effie_logo}<div>אפי<b>העוזר של המתווך</b></div></div></div>"
            f"<div class='ach'><div class='t'>המצב בשוק</div><div class='h'>{_e(hero_title)}</div><div class='s'>{_e(hero_sub)}</div></div>"
            f"<div class='hstats'>{hero_stats}</div></div>"
            f"<div class='grid'>{kpis}</div>"
            f"<div class='sec'><h2>אנחנו מול השוק<small>נתוני יד2 עדכניים ל-{_e(sc_.get('shtaf') or sc_.get('office') or '')} · נכסים בפרסום כרגע · {n_offices} משרדים</small></h2>{mrows}"
            "</div>" + nb_sec +
            f"<div class='sec'><h2>פודיום הסוכנים<small>דירוג משולב: שיחות, החתמות, קונים, סגירות</small></h2>{leaders}</div>"
            f"<div class='sec'><h2>צנרת העסקאות</h2><div class='pipe'>"
            f"<div class='pbox'><div class='n'>{d['open_now']}</div><div class='l'>תהליכים פתוחים</div><div class='w'>נפתחו החודש: {opened_m}</div></div>"
            f"<div class='pbox'><div class='n'>{d['lawyer_now']}</div><div class='l'>אצל עו\"ד</div><div class='w'>{law}</div></div>"
            f"<div class='pbox'><div class='n' style='color:#2E6BD6'>{d['deals_closed']['month']}</div><div class='l'>נסגרו החודש · השנה {d['deals_closed']['year']}</div><div class='w'>{closed_m}</div></div></div></div>"
            f"<div class='sec'><h2>דף קונה לפי סוכן<small>דפים שהוקמו, שליחות ונכסים שנשלחו</small></h2>{render_bpage_table(d.get('bpage') or {})}</div>"
            f"<div class='sec'><h2>זמן ופעולות באפליקציה</h2>{render_usage_table(d.get('usage') or {})}</div>"
            f"<div class='sec'><h2>תובנות</h2>{ins}</div>"
            f"<div class='ft'>סריקות אחרונות — נכסי המשרד {_e(sc_.get('office'))} · שת\"פ {_e(sc_.get('shtaf'))} · נכס נולד {_e(sc_.get('newborn'))} · הופק על ידי אפי</div>"
            "</div></body></html>")

def render_office_report_email(rep):
    """המייל = המצגת (אייל 15/09 'בדיוק כמו הדוח') — אותם סקשנים בטבלאות עם עיצוב מוטמע
    (Gmail לא תומך ב-grid/flex/גרדיאנט; רוחב 640, פסים = תאים ברוחב %)."""
    import datetime as _dt
    d = rep["data"]; office = d.get("office") or "המשרד"
    def _e(x): return str(x or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    try: dstr = _dt.date.fromisoformat(d["day"]).strftime("%d/%m/%Y")
    except Exception: dstr = d.get("day", "")
    PH = (("day", "אתמול"), ("week", "השבוע"), ("month", "החודש"), ("year", "השנה"))
    calls, ans, sig, lab = d["calls"], d["calls_answered"], d["signings"], d["signings_by_label"]
    o_all, o_act, o_act_ex = d.get("office_new") or {}, d.get("office_active", 0), d.get("office_active_excl", 0)
    xact = d.get("shtaf_active_by_office") or {}; xex = d.get("shtaf_active_excl_by_office") or {}
    market = sorted([(office, o_act, o_act_ex, True)] + [(o, n, xex.get(o, 0), False) for o, n in xact.items()], key=lambda t: -t[1])
    pos = next((i + 1 for i, t in enumerate(market) if t[3]), 1); n_off = len(market)
    runner = next((t for t in market if not t[3]), None); gap = (o_act - runner[1]) if runner else 0
    if pos == 1 and runner and gap > 0:
        hero_t, hero_s = "מקום 1 בשוק", f"{o_act} נכסים בפרסום ביד2, מתוכם {o_act_ex} בבלעדיות — פער של {gap} מול {runner[0]} ({n_off} משרדים בהשוואה)"
    elif pos == 1:
        hero_t, hero_s = "מקום 1 בשוק", f"{o_act} נכסים בפרסום ביד2, מתוכם {o_act_ex} בבלעדיות"
    else:
        hero_t, hero_s = f"מקום {pos} מתוך {n_off} בשוק", f"{o_act} נכסים בפרסום ביד2 ({o_act_ex} בבלעדיות) · המוביל: {market[0][0]} עם {market[0][1]}"
    hero_s += f" · נכסים חדשים שלנו החודש: {o_all.get('month', 0)}"
    F = "font-family:Heebo,Arial,Helvetica,sans-serif"
    def _hstat(v, l):
        return (f"<td style='padding:4px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#24406A;border-radius:12px'><tr><td style='padding:10px 12px;{F}'>"
                f"<div style='font-size:26px;font-weight:800;color:#E4C56B;line-height:1'>{v}</div><div style='font-size:12px;color:#D9DEE8;margin-top:4px'>{_e(l)}</div></td></tr></table></td>")
    hero_stats = "".join(_hstat(v, l) for v, l in ((o_act, "נכסים בפרסום ביד2"), (lab["בלעדיות"]["month"], "החתמות בלעדיות החודש"), (d["deals_closed"]["year"], "עסקאות שנסגרו השנה"), (calls["month"], "שיחות נכנסות החודש")))
    def _kpi(title, c, sub, accent, width):
        small = "".join(f"<tr><td style='{F};font-size:11.5px;color:#5B6472;padding:1px 0'>{h}</td><td align='left' style='{F};font-size:11.5px;color:#1E3A5F;font-weight:800;padding:1px 0'>{c.get(p, 0)}</td></tr>" for p, h in (PH[0], PH[1], PH[3]))
        return (f"<td width='{width}' valign='top' style='padding:5px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#fff;border-radius:16px'><tr><td style='padding:12px 14px 10px;{F};height:150px' valign='top'>"
                f"<div style='font-size:12px;color:#6B7280;font-weight:600'>{_e(title)} <span style='color:#C29435;font-size:10px;font-weight:800'>החודש</span></div>"
                f"<div style='font-size:36px;font-weight:800;color:{accent};line-height:1.1;margin:4px 0 6px'>{c.get('month', 0)}</div>"
                f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0'>{small}</table>"
                + (f"<div style='font-size:11px;color:#6B7280;margin-top:6px;border-top:1px solid #EFEAE0;padding-top:5px'>{_e(sub)}</div>" if sub else "") + "</td></tr></table></td>")
    row1 = "".join([
        _kpi("שיחות נכנסות", calls, f"נענו החודש {ans['month']}" + (f" ({100.0 * ans['month'] / calls['month']:.0f}%)" if calls['month'] else ""), "#1E3A5F", "33%"),
        _kpi("החתמות", sig, f"קונים {lab['קונים']['month']} · מוכרים {lab['מוכר']['month']} · בלעדיות {lab['בלעדיות']['month']}", "#7A5E1C", "33%"),
        _kpi("נכסים חדשים שלנו", o_all, f"בבלעדיות החודש {d.get('office_new_excl', {}).get('month', 0)}", "#C29435", "34%")])
    row2 = "".join([
        _kpi("קונים חדשים", d["buyers"], "", "#157A43", "50%"),
        _kpi("עסקאות שנסגרו", d["deals_closed"], f"פתוחים {d['open_now']} · אצל עו\"ד {d['lawyer_now']}", "#2E6BD6", "50%")])
    kpis = f"<tr>{row1}</tr></table><table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr>{row2}"
    def _bar(v, m, color):
        w = max(2, int(100 * v / m)) if m else 2
        return (f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr><td width='34' style='{F};font-size:13px;font-weight:800;color:#1E3A5F;text-align:center'>{v}</td>"
                f"<td><table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#F2EFE7;border-radius:7px'><tr><td width='{w}%' style='background:{color};border-radius:7px;height:12px;font-size:1px;line-height:12px'>&nbsp;</td><td></td></tr></table></td></tr></table>")
    mm = max([t[1] for t in market] + [1])
    shown = list(enumerate(market[:12]))
    if not any(t[3] for _, t in shown): shown.append(next((i, t) for i, t in enumerate(market) if t[3]))
    mrows = "".join(f"<tr style='{'background:#FBF3DD' if ours else ''}'><td style='padding:6px 8px;{F};font-size:13px;font-weight:{'800' if ours else '700'};white-space:nowrap;border-radius:10px 0 0 10px'>{i+1}. {_e(name)}</td>"
                    f"<td style='padding:6px 4px;width:55%'>{_bar(n, mm, '#C29435' if ours else '#2C4C77')}</td>"
                    f"<td style='padding:6px 8px;{F};font-size:11.5px;color:#7A5E1C;font-weight:700;white-space:nowrap'>{ex} בבלעדיות</td></tr>" for i, (name, n, ex, ours) in shown)
    # פודיום
    from collections import defaultdict as _dd_
    sc = _dd_(lambda: {"calls": 0, "sigs": 0, "buyers": 0, "closed": 0})
    for a, n in (d["calls_by_agent"].get("week") or {}).items(): sc[a]["calls"] += n
    for a, n in (d["signings_by_agent"].get("month") or {}).items(): sc[a]["sigs"] += n
    for a, n in (d["buyers_by_agent"].get("month") or {}).items(): sc[a]["buyers"] += n
    for a, n in (d["deals_closed_by_agent"].get("year") or {}).items(): sc[a]["closed"] += n
    sc.pop("—", None); sc.pop("", None)
    rank = sorted(sc.items(), key=lambda kv: -(kv[1]["calls"] + 5 * kv[1]["sigs"] + 3 * kv[1]["buyers"] + 20 * kv[1]["closed"]))[:10]
    mx = {k: max([v[k] for _, v in rank] + [1]) for k in ("calls", "sigs", "buyers", "closed")}
    medal = {0: "#E4C56B", 1: "#C9CDD4", 2: "#D9A066"}
    th = "".join(f"<th style='{F};font-size:11px;color:#6B7280;font-weight:600;text-align:right;padding:4px 6px'>{h}</th>" for h in ("סוכן", "שיחות · השבוע", "החתמות · החודש", "קונים · החודש", "סגירות · השנה"))
    lrows = "".join(f"<tr><td style='padding:5px 6px;{F};font-size:13px;font-weight:800;white-space:nowrap;border-top:1px solid #F1EDE3'><span style='display:inline-block;width:20px;height:20px;border-radius:10px;background:{medal.get(i, '#EFEAE0')};color:#231700;font-size:11px;text-align:center;line-height:20px;margin-left:6px'>{i+1}</span>{_e(a)}</td>"
                    + "".join(f"<td style='padding:5px 4px;border-top:1px solid #F1EDE3;width:19%'>{_bar(v[k], mx[k], c)}</td>" for k, c in (("calls", "#1E3A5F"), ("sigs", "#C29435"), ("buyers", "#157A43"), ("closed", "#2E6BD6")))
                    + "</tr>" for i, (a, v) in enumerate(rank))
    leaders = f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr>{th}</tr>{lrows}</table>" if rank else f"<div style='{F};color:#6B7280;font-size:13px'>עדיין אין פעילות לפי סוכן</div>"
    # ערים
    nct = d.get("newborn_city_total") or {}; nbc = d.get("newborn_by_city") or {}
    cities = sorted(nct.items(), key=lambda kv: -kv[1])[:8]
    cth = "".join(f"<th style='{F};font-size:11px;color:#6B7280;font-weight:600;padding:4px 6px;text-align:{'right' if i == 0 else 'center'}'>{h}</th>" for i, h in enumerate(("עיר", "פעילים כרגע") + tuple(h for _, h in PH)))
    crows = "".join(f"<tr><td style='padding:6px;{F};font-size:13px;font-weight:800;border-top:1px solid #F1EDE3'>{_e(c)}</td><td style='padding:6px;{F};font-size:15px;font-weight:800;color:#7A5E1C;text-align:center;border-top:1px solid #F1EDE3'>{t}</td>"
                    + "".join(f"<td style='padding:6px;{F};font-size:13px;font-weight:700;text-align:center;border-top:1px solid #F1EDE3'>{(nbc.get(p) or {}).get(c, 0)}</td>" for p, _ in PH) + "</tr>" for c, t in cities)
    ctot = (f"<tr><td style='padding:6px;{F};font-size:13px;font-weight:800;background:#F7F5EE;border-top:2px solid #E4C56B'>סה\"כ</td><td style='padding:6px;{F};font-size:15px;font-weight:800;color:#7A5E1C;text-align:center;background:#F7F5EE;border-top:2px solid #E4C56B'>{sum(nct.values())}</td>"
            + "".join(f"<td style='padding:6px;{F};font-size:13px;font-weight:800;text-align:center;background:#F7F5EE;border-top:2px solid #E4C56B'>{d['newborn'].get(p, 0)}</td>" for p, _ in PH) + "</tr>") if cities else ""
    cities_tbl = f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr>{cth}</tr>{crows}{ctot}</table>" if cities else f"<div style='{F};color:#6B7280;font-size:13px'>אין מודעות פרטיות</div>"
    # צנרת + תובנות
    def _lst(dct): return ", ".join(f"{_e(a)} ({n})" for a, n in sorted((dct or {}).items(), key=lambda kv: -kv[1])) or "—"
    def _pbox(n, l, w, color="#1E3A5F"):
        return (f"<td width='33%' valign='top' style='padding:4px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#F7F5EE;border-radius:14px'><tr><td style='padding:10px 12px;{F}'>"
                f"<div style='font-size:28px;font-weight:800;color:{color}'>{n}</div><div style='font-size:12px;color:#6B7280'>{_e(l)}</div><div style='font-size:12px;margin-top:4px'>{w}</div></td></tr></table></td>")
    # 08/10 (אייל): בלי פירוט העסקאות לפי שמות סוכנים
    pipe = (_pbox(d["open_now"], "תהליכים פתוחים", "נפתחו החודש: " + str((d.get("deals_opened") or {}).get("month", 0)))
            + _pbox(d["lawyer_now"], "אצל עו\"ד", "")
            + _pbox(d["deals_closed"]["month"], f"נסגרו החודש · השנה {d['deals_closed']['year']}", "", "#2E6BD6"))
    ins = "".join(f"<div style='background:#FBF3DD;border-right:4px solid #C29435;border-radius:10px;padding:8px 12px;margin:6px 0;{F};font-size:13.5px;color:#1E3A5F'>{_e(i)}</div>" for i in (d.get("insights") or [])) or f"<div style='{F};color:#6B7280;font-size:13px'>אין תובנות מיוחדות ליום הזה</div>"
    sc_ = d.get("scans") or {}
    def _sec(title, small, body):
        return (f"<tr><td style='padding:8px 6px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#fff;border-radius:18px'><tr><td style='padding:14px 16px'>"
                f"<div style='{F};font-size:17px;font-weight:800;color:#1E3A5F;margin-bottom:8px'>{_e(title)} <span style='font-size:11.5px;color:#6B7280;font-weight:500'>{_e(small)}</span></div>{body}</td></tr></table></td></tr>")
    url = d.get("report_url", "")
    btn = f"<a href='{url}' style='display:inline-block;padding:9px 14px;background:#E4C56B;color:#231700;border-radius:10px;text-decoration:none;font-weight:800;{F};font-size:13px'>פתח את הדוח המלא בדפדפן</a>" if url else ""
    _base = (os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/")
    return (f"<div dir='rtl' style='background:#F2EFE7;padding:12px 0'><table role='presentation' width='640' align='center' cellpadding='0' cellspacing='0' style='max-width:640px;margin:0 auto'>"
            f"<tr><td style='padding:6px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#1E3A5F;border-radius:22px'><tr><td style='padding:18px 20px'>"
            f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr><td width='64' valign='middle'><img src='{_base}/assets/logo' width='56' height='56' alt='' style='display:block;background:#fff;border-radius:28px;padding:4px;border:3px solid #E4C56B'></td>"
            f"<td valign='middle' style='padding-right:10px;{F}'><div style='font-size:22px;font-weight:800;color:#fff'>סיכום יומי · {_e(office)}</div><div style='font-size:12.5px;color:#D9DEE8;margin-top:3px'>יום {_e(dstr)} · אתמול / השבוע / החודש / השנה</div></td>"
            f"<td align='left' valign='middle' style='{F};font-size:12px;color:#E4C56B;white-space:nowrap'>אפי<br><b style='color:#fff;font-size:14px'>העוזר של המתווך</b></td></tr></table>"
            f"<div style='margin-top:14px;{F}'><div style='font-size:11px;letter-spacing:.06em;color:#E4C56B;font-weight:700'>המצב בשוק</div><div style='font-size:28px;font-weight:800;color:#fff;line-height:1.15;margin:3px 0 4px'>{_e(hero_t)}</div><div style='font-size:13px;color:#D9DEE8'>{_e(hero_s)}</div></div>"
            f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='margin-top:12px'><tr>{hero_stats}</tr></table>"
            + (f"<div style='margin-top:12px'>{btn}</div>" if btn else "") + "</td></tr></table></td></tr>"
            f"<tr><td style='padding:2px 0'><table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr>{kpis}</tr></table></td></tr>"
            + _sec("אנחנו מול השוק", f"נתוני יד2 עדכניים ל-{sc_.get('shtaf') or sc_.get('office') or ''} · נכסים בפרסום כרגע · {n_off} משרדים", f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0'>{mrows}</table>")
            + _sec("נכס נולד לפי ערים", "מודעות של פרטיים — הזדמנויות לגיוס" + (f" · אחרי ניכוי {d.get('newborn_dupes', 0)} כפילויות" if d.get("newborn_dupes") else ""), cities_tbl)
            + _sec("פודיום הסוכנים", "דירוג משולב: שיחות, החתמות, קונים, סגירות", leaders)
            + _sec("צנרת העסקאות", "", f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr>{pipe}</tr></table>")
            + _sec("דף קונה לפי סוכן", "דפים שהוקמו, שליחות ונכסים שנשלחו", render_bpage_table(d.get("bpage") or {}))
            + _sec("זמן ופעולות באפליקציה", "ביום המדווח · לפי סוכן, ממוין לפי זמן", render_usage_table(d.get("usage") or {}))
            + _sec("תובנות", "", ins)
            + f"<tr><td style='padding:10px;{F};font-size:11.5px;color:#6B7280;text-align:center'>סריקות אחרונות — נכסי המשרד {_e(sc_.get('office'))} · שת\"פ {_e(sc_.get('shtaf'))} · נכס נולד {_e(sc_.get('newborn'))} · הופק על ידי אפי</td></tr>"
            "</table></div>")

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")

def _report_recipients():
    """נמעני הדוח: רשימת המיילים מניהול (קונפיג v2_report_emails); ריק → REPORT_TO (env / ברירת מחדל)."""
    try:
        lst = (_load_config() or {}).get("v2_report_emails") or []
    except Exception:
        lst = []
    out = [str(x).strip().lower() for x in lst if isinstance(x, str) and _EMAIL_RE.match(str(x).strip())]
    return out or ([REPORT_TO] if REPORT_TO else [])

def _report_recipients_set(emails):
    """עדכון הרשימה (מנהל): ולידציה, ניקוי כפילויות, עד 10. מחזיר (ok, רשימה_או_שגיאה)."""
    clean, bad = [], []
    for e in (emails or []):
        e = str(e or "").strip().lower()
        if not e: continue
        if not _EMAIL_RE.match(e): bad.append(e); continue
        if e not in clean: clean.append(e)
    if bad:
        return False, "כתובת לא תקינה: " + ", ".join(bad[:3])
    if len(clean) > 10:
        return False, "עד 10 נמענים"
    def _mut(cfg):
        cfg["v2_report_emails"] = clean
        return True
    ok, _ = _config_mutate(_mut)
    return bool(ok), clean

def _logo_file():
    """קובץ הלוגו של המשרד (אותו חיפוש כמו /assets/logo) או None."""
    for d in (Path(__file__).parent, Path("."), Path("/app")):
        for n in ("family-logo.png", "family-logo.webp", "family-logo.jpg", "family-logo.jpeg",
                  "family-logo.png.jpg", "logo.png", "logo.jpg"):
            if (d / n).exists():
                return str(d / n)
    return None

def _report_story_files(rep):
    """[REPORT-STORY 05/10] תמונות סטורי מהדוח (אייל: 'באותו מייל כמה תמונות לסטורי, אם ארצה להשתמש').
    כשל בציור לא מפיל את המייל — הוא יוצא בלי תמונות. כיבוי: REPORT_STORIES=0."""
    if (os.environ.get("REPORT_STORIES", "0") or "0").strip() != "1":   # 08/10 (אייל): "לא רלוונטיים" — כבוי; REPORT_STORIES=1 מחזיר
        return []
    try:
        import report_story as _rs
        return _rs.rs_story_files((rep or {}).get("data") or {}, _logo_file())
    except Exception as e:
        log.warning(f"daily report: story images failed: {e}")
        return []

def _report_send_email_raw(subject, html, text, to=None, attachments=None):
    """שליחת הדוח במייל דרך SMTP (Gmail app password ב-env). מחזיר (ok, הודעה).
    attachments = [(שם, bytes)] — תמונות JPEG מצורפות (סטורי, 05/10)."""
    to = (to or ",".join(_report_recipients()) or "").strip()
    attachments = attachments or []
    if not (SMTP_USER and SMTP_PASS and to):
        # אייל 15/09 "באותה דרך, בלי Environment": המסלול הקיים של 'דיווח תקלה' — Apps Script של
        # ה-CRM (action=sendhelp → MailApp.sendEmail, טקסט). נושא: '[Family Bot] <kind> — <agent>'.
        if not (APPS_SCRIPT_URL and APPS_SCRIPT_TOKEN and to):
            return False, "אין ערוץ מייל (SMTP / Apps Script)"
        payload = {"to": to, "kind": subject, "message": text, "agent": "אפי", "phone": "",
                   "html": html}   # 15/09: htmlBody — נדרשת שורה אחת ב-Apps Script של ה-CRM
        if attachments:   # 05/10: התמונות כמחרוזת JSON אחת (ה-POST הוא טופס) — Apps Script מפענח ל-blobs
            import base64 as _b64r
            payload["attachments_json"] = json.dumps([{"name": n, "mime": "image/jpeg", "b64": _b64r.b64encode(b).decode("ascii")}
                                                      for n, b in attachments])
        j = _buyers_apps_post("sendhelp", payload)
        ok = bool(j and j.get("ok"))
        return ok, ("נשלח דרך Apps Script" if ok else f"Apps Script סירב: {str(j)[:120]}")
    try:
        import smtplib
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText
        from email.utils import formataddr
        from email.mime.image import MIMEImage
        alt = MIMEMultipart("alternative")
        alt.attach(MIMEText(text, "plain", "utf-8"))
        alt.attach(MIMEText(html, "html", "utf-8"))
        if attachments:
            msg = MIMEMultipart("mixed")
            msg.attach(alt)
            for n, b in attachments:
                im = MIMEImage(b, _subtype="jpeg")
                im.add_header("Content-Disposition", "attachment", filename=n)
                msg.attach(im)
        else:
            msg = alt
        msg["Subject"] = subject
        msg["From"] = formataddr(("אפי", SMTP_USER))
        msg["To"] = to
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as sm:
            sm.ehlo(); sm.starttls(); sm.login(SMTP_USER, SMTP_PASS)
            sm.sendmail(SMTP_USER, [x.strip() for x in to.split(",") if x.strip()], msg.as_string())
        return True, "נשלח"
    except Exception as e:
        log.warning(f"daily report mail failed: {e}")
        return False, f"שליחה נכשלה: {type(e).__name__}"


def _report_send_email(subject, html, text, to=None, attachments=None):
    """[CRM-2 19/10] כל שליחת דוח במייל נרשמת ביומן (דוח יומי / סיכום שבועי)."""
    res = _report_send_email_raw(subject, html, text, to, attachments=attachments)
    try:
        kind = "סיכום שבועי" if "שבועי" in str(subject) else ("התראות AI" if "התראות AI" in str(subject) else "דוח יומי")
        _log_activity("מייל", "system", "", kind + " — " + ("נשלח" if res and res[0] else "נכשל"), str(subject)[:60])
    except Exception:
        pass
    return res

def _report_auth_ok():
    """מפתח משותף (?k=DIGEST_KEY) או סשן מנהל/מפתח."""
    import hmac as _h
    k = str(request.args.get("k", "") or "").strip()
    if DIGEST_KEY and k and _h.compare_digest(k, DIGEST_KEY):
        return True
    _tvk = (os.environ.get("TV_KEY", "") or "").strip()   # מסך המשרד (קיוסק) — צפייה בלבד
    if _tvk and k and _h.compare_digest(k, _tvk):
        return True
    s = _web_auth()
    return bool(s and (s.get("role") == "admin" or _is_dev(s.get("phone", ""))))

def _report_day_arg():
    import datetime as _dt
    d = str(request.args.get("d", "") or "").strip()
    if not d:
        return None
    try: return _dt.date.fromisoformat(d)
    except Exception: return _rep_date(d)

@app.route("/api/daily-report", methods=["GET"])
def api_daily_report():
    """הדוח היומי: ברירת מחדל HTML (לדפדפן / Make → Gmail); ?fmt=json → {subject, html, text, data}."""
    if not _report_auth_ok():
        return jsonify({"ok": False, "error": "forbidden"}), 403
    rep = build_office_report(_report_day_arg())
    fmt = (request.args.get("fmt", "") or "").lower()
    if fmt == "json":
        return jsonify({"ok": True, **rep})
    if fmt == "mail":
        return Response("<!doctype html><meta charset='utf-8'><title>" + rep["subject"] + "</title>" + render_office_report_email(rep), mimetype="text/html")
    return Response(render_office_report_page(rep), mimetype="text/html")   # 15/09: עמוד מצגת לישיבת צוות

@app.route("/api/daily-report/status", methods=["GET"])
def api_daily_report_status():
    """מצב השליחות האוטומטיות (14 ימים) — לניהול/אבחון."""
    if not _report_auth_ok():
        return jsonify({"ok": False, "error": "forbidden"}), 403
    d = (_load_config() or {}).get("v2_daily_report") or {}
    th = _REPORT_THREAD[0]
    return jsonify({"ok": True, "to": ", ".join(_report_recipients()), "recipients": _report_recipients(), "hour": REPORT_HOUR,
                    "channel": "smtp" if (SMTP_USER and SMTP_PASS) else ("apps_script" if (APPS_SCRIPT_URL and APPS_SCRIPT_TOKEN) else "none"),
                    "thread_alive": bool(th is not None and th.is_alive()),
                    "weekly": {"last": _WEEKLY_LAST, "sent": (_load_config() or {}).get("v2_weekly_report") or {}},
                    "thread_started": th is not None, "pid": os.getpid(),
                    "threads": sorted(t.name for t in _threading.enumerate())[:24],
                    "server": {"web_concurrency": os.environ.get("WEB_CONCURRENCY", ""), "argv": " ".join(__import__("sys").argv)[:120],
                               "gunicorn": os.environ.get("SERVER_SOFTWARE", "")},
                    "env": {"apps_script": bool(APPS_SCRIPT_URL and APPS_SCRIPT_TOKEN), "smtp": bool(SMTP_USER and SMTP_PASS),
                            "report_to": bool(REPORT_TO), "daily_report": (os.environ.get("DAILY_REPORT", "1") or "1")},
                    "last": dict(_REPORT_LAST),
                    "days": {k: d[k] for k in sorted(d)[-14:]}})

_REPORT_LAST = {}          # מצב ההפקה/שליחה האחרונה בזיכרון — לאבחון גם כשהקונפיג לא נשמר
_REPORT_THREAD = [None]    # ה-thread של הלולאה היומית (לבדיקת חיים ב-status)

def _report_record(key, ok, msg, extra=None):
    """רישום תוצאת שליחה ב-v2_daily_report[יום] (מקור האמת לכרטיס בניהול). מחזיר האם נשמר."""
    def _mark(cfg):
        d = cfg.get("v2_daily_report") or {}
        prev = d.get(key) or {}
        rec = {"ts": time.time(), "ok": bool(ok), "tries": int(prev.get("tries") or 0) + 1, "msg": str(msg)[:160]}
        if extra: rec.update(extra)
        d[key] = rec
        for kk in sorted(d)[:-14]: d.pop(kk, None)
        cfg["v2_daily_report"] = d
        return True
    try:
        saved, _ = _config_mutate(_mark)
        _REPORT_LAST["cfg_saved"] = bool(saved)
        if not saved: log.warning("daily report record: config save refused")
        return bool(saved)
    except Exception as e:
        log.warning(f"daily report record: {e}")
        _REPORT_LAST["cfg_saved"] = False; _REPORT_LAST["cfg_error"] = f"{type(e).__name__}: {str(e)[:120]}"
        return False

def _report_build_and_send(day, to=""):
    """הפקה + שליחה + רישום — רץ ב-thread (הכפתור בניהול חוזר מיד)."""
    import datetime as _dt
    t0 = time.time()
    key = (day or (_dt.datetime.now(_rep_tz()) - _dt.timedelta(days=1)).date()).isoformat() if isinstance(day, _dt.date) or day is None else str(day)
    _REPORT_LAST.update({"state": "running", "day": key, "started": time.time(), "ok": None, "msg": "", "secs": None, "timing": {}})
    try:
        rep = build_office_report(day)
        tm = rep["data"].get("timing") or {}
        subj = rep["subject"] + " · נשלח " + _dt.datetime.now(_rep_tz()).strftime("%H:%M")   # נושא ייחודי — לא נבלע בשרשור הקודם ב-Gmail
        _REPORT_LAST.update({"state": "sending", "timing": tm, "subject": subj})
        ok, msg = _report_send_email(subj, render_office_report_email(rep), rep["text"], to, attachments=_report_story_files(rep))
        _REPORT_LAST.update({"state": "done", "ok": bool(ok), "msg": msg, "secs": round(time.time() - t0, 1)})
        _report_record(key, ok, msg, {"secs": round(time.time() - t0, 1), "timing": tm})
        log.info(f"daily report manual {key}: {msg} in {round(time.time() - t0, 1)}s timing={tm}")
    except Exception as e:
        log.warning(f"daily report manual {key} crashed: {e}", exc_info=True)
        _REPORT_LAST.update({"state": "done", "ok": False, "msg": f"קריסה: {type(e).__name__}: {str(e)[:100]}", "secs": round(time.time() - t0, 1)})
        _report_record(key, False, _REPORT_LAST["msg"], {"secs": round(time.time() - t0, 1)})

@app.route("/api/daily-report/recipients", methods=["POST"])
def api_daily_report_recipients():
    """עדכון נמעני הדוח מניהול (אייל 15/09): {emails: [...]} — מנהל/מפתח בלבד."""
    s = _web_auth()
    if not (s and (s.get("role") == "admin" or _is_dev(s.get("phone", "")))):
        return jsonify({"ok": False, "error": "forbidden"}), 403
    b = request.get_json(silent=True) or {}
    ok, res = _report_recipients_set(b.get("emails") or [])
    if not ok:
        return jsonify({"ok": False, "msg": res if isinstance(res, str) else "השמירה נכשלה"})
    _log_activity(s.get("name", ""), s.get("role", ""), s.get("phone", ""), "נמעני דוח יומי", ", ".join(res)[:120])
    return jsonify({"ok": True, "recipients": _report_recipients()})

@app.route("/api/daily-report/send", methods=["POST", "GET"])
def api_daily_report_send():
    """הפקה + שליחה במייל — ברקע (15/09: הבנייה על דאטה חי עלולה לעבור את תקרת הבקשה);
    התוצאה נרשמת ב-/api/daily-report/status. ?to= לעקוף את REPORT_TO."""
    if not _report_auth_ok():
        return jsonify({"ok": False, "error": "forbidden"}), 403
    day = _report_day_arg()
    to = str(request.args.get("to", "") or "").strip()
    _REPORT_LAST.update({"queued_at": time.time(), "queued_pid": os.getpid(), "state": "queued"})
    try:
        _threading.Thread(target=_report_build_and_send, args=(day, to), daemon=True, name="daily-report-manual").start()
    except BaseException as e:
        _REPORT_LAST.update({"state": "done", "ok": False, "msg": f"thread לא נפתח: {type(e).__name__}: {str(e)[:120]}"})
        return jsonify({"ok": False, "msg": _REPORT_LAST["msg"]})
    return jsonify({"ok": True, "queued": True})

# ── [WEEKLY 09/10] סיכום שבועי — כל יום ראשון ב-REPORT_HOUR על השבוע שהסתיים (ראשון–שבת) (אייל) ──
def weekly_end_for(today):
    """השבת האחרונה שהסתיימה לפני today (ביום ראשון — אתמול)."""
    import datetime as _dt
    back = (today.weekday() - 5) % 7 or 7   # weekday: שני=0 … שבת=5, ראשון=6
    return today - _dt.timedelta(days=back)

def weekly_exclusives(sigs, start, end):
    """גיוסים בבלעדיות שנחתמו בשבוע (נחתם = יש קישור/עמלה — כלל מסך החתימות): [{agent, address, date}] לפי תאריך."""
    out = []
    for g in sigs or []:
        if _deal_label(g.get("deal_type", "")) != "בלעדיות":
            continue
        if not str(g.get("commission_pct", "") or "").strip():
            continue
        d = _rep_date(g.get("received_at", ""))
        if not d or not (start <= d <= end):
            continue
        addr = ", ".join(x for x in (str(g.get("address", "") or "").strip(), str(g.get("city", "") or "").strip()) if x)
        out.append({"agent": _canon_agent_name(_norm_name(str(g.get("agent", "") or ""))) or "—", "address": addr or "—",
                    "date": d.strftime("%d/%m/%Y"), "_d": d.isoformat()})
    out.sort(key=lambda x: (x["_d"], x["agent"]))
    for x in out:
        x.pop("_d", None)
    return out

def build_weekly_report(end=None):
    """הסיכום השבועי: עמודת 'השבוע' של הדוח היומי ליום שבת + רשימת גיוסים בבלעדיות. → {subject, html, text, data}."""
    import datetime as _dt
    if end is None:
        end = weekly_end_for(_dt.datetime.now(_rep_tz()).date())
    start = end - _dt.timedelta(days=6)
    rep = build_office_report(end)
    d = rep["data"]
    try:
        excl = weekly_exclusives(get_signings(), start, end)
    except Exception as e:
        log.warning(f"weekly report: exclusives failed: {e}")
        excl = []
    wk = lambda k: int(((d.get(k) or {}).get("week")) or 0)
    byw = lambda k: dict(((d.get(k) or {}).get("week")) or {})
    agents = {}
    for col, src in (("calls", byw("calls_by_agent")), ("signings", byw("signings_by_agent")), ("buyers", byw("buyers_by_agent"))):
        for a, n in src.items():
            a = _norm_name(a)
            if a and a != "—":
                agents.setdefault(a, {})[col] = agents.get(a, {}).get(col, 0) + n
    for x in excl:
        agents.setdefault(x["agent"], {})["excl"] = agents.get(x["agent"], {}).get("excl", 0) + 1
    for a, v in ((d.get("bpage") or {}).get("by") or {}).items():
        n = int(((v.get("sends") or {}).get("week")) or 0)
        if n:
            a = _norm_name(a)
            agents.setdefault(a, {})["bp"] = agents.get(a, {}).get("bp", 0) + n
    ans = int(((d.get("calls_answered") or {}).get("week")) or 0)
    kpis = [("שיחות נכנסות", wk("calls"), ("נענו %d%%" % round(100 * ans / wk("calls"))) if wk("calls") else ""),
            ("החתמות", wk("signings"), "קונים %s · מוכרים %s" % (((d.get("signings_by_label") or {}).get("קונים") or {}).get("week", 0),
                                                              ((d.get("signings_by_label") or {}).get("מוכר") or {}).get("week", 0))),
            ("גיוסים בבלעדיות", len(excl), "נחתמו השבוע"),
            ("קונים חדשים", wk("buyers"), ""),
            ("נכסים חדשים שלנו ביד2", wk("office_new"), ""),
            ("שליחות דף קונה", int(((d.get("bpage") or {}).get("sends") or {}).get("week", 0) or 0), "")]
    office = d.get("office") or "המשרד"
    rng = "%s–%s" % (start.strftime("%d/%m"), end.strftime("%d/%m/%Y"))
    data = {"office": office, "start": start.isoformat(), "end": end.isoformat(), "range": rng, "kpis": kpis,
            "exclusives": excl, "agents": agents, "report_url": d.get("report_url", "")}
    subject = "סיכום שבועי %s · %s" % (office, rng)
    L = [subject, ""] + ["%s: %s%s" % (k, n, (" (" + s2 + ")") if s2 else "") for k, n, s2 in kpis]
    L += ["", "— גיוסים בבלעדיות (%d) —" % len(excl)] + ["%s · %s · %s" % (x["date"], x["agent"], x["address"]) for x in excl]
    L += ["", "— לפי סוכן —"] + ["%s: שיחות %s · החתמות %s · בלעדיות %s · קונים %s · דף קונה %s" % (
        a, v.get("calls", 0), v.get("signings", 0), v.get("excl", 0), v.get("buyers", 0), v.get("bp", 0))
        for a, v in sorted(agents.items(), key=lambda kv: (-kv[1].get("excl", 0), -kv[1].get("signings", 0), kv[0]))]
    wr = {"subject": subject, "text": "\n".join(L), "data": data}
    wr["html"] = render_weekly_email(wr)
    return wr

def render_weekly_email(wr):
    """מייל הסיכום השבועי — טבלאות בלבד, עיצוב מוטמע (בטוח ל-Gmail), RTL, פלטת אפי."""
    import html as _h
    d = wr["data"]
    F = "font-family:Heebo,Arial,sans-serif"
    e = lambda x: _h.escape(str(x if x is not None else ""))
    base = (os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/")
    th = f"padding:7px 6px;{F};font-size:11.5px;color:#6B7280;font-weight:700;border-bottom:1px solid #E9E4D8"
    td = f"padding:8px 6px;{F};font-size:13px;color:#1E3A5F;border-bottom:1px solid #F0EDE3"
    tiles = "".join(
        (("</tr><tr>" if i and i % 3 == 0 else "")
         + f"<td width='33%' valign='top' style='padding:4px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#fff;border-radius:16px'>"
           f"<tr><td style='padding:12px 12px;{F}'><div style='font-size:12px;color:#7A5E1C;font-weight:700'>{e(k)}</div>"
           f"<div style='font-size:30px;font-weight:800;color:#1E3A5F;line-height:1.2'>{e(n)}</div><div style='font-size:11.5px;color:#6B7280'>{e(s2)}</div></td></tr></table></td>")
        for i, (k, n, s2) in enumerate(d["kpis"]))
    ex = d["exclusives"]
    if ex:
        exc = (f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' dir='rtl' style='border-collapse:collapse'>"
               f"<tr><th style='{th};text-align:right'>סוכן</th><th style='{th};text-align:right'>כתובת</th><th style='{th};text-align:center'>תאריך הגיוס</th></tr>"
               + "".join(f"<tr><td style='{td};font-weight:800;white-space:nowrap'>{e(x['agent'])}</td><td style='{td}'>{e(x['address'])}</td>"
                         f"<td style='{td};text-align:center;white-space:nowrap'>{e(x['date'])}</td></tr>" for x in ex) + "</table>")
    else:
        exc = f"<div style='{F};font-size:13px;color:#6B7280'>לא נחתמו בלעדיות השבוע</div>"
    ag = sorted(d["agents"].items(), key=lambda kv: (-kv[1].get("excl", 0), -kv[1].get("signings", 0), kv[0]))
    cols = (("calls", "שיחות"), ("signings", "החתמות"), ("excl", "בלעדיות"), ("buyers", "קונים"), ("bp", "דף קונה"))
    agt = (f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0' dir='rtl' style='border-collapse:collapse'>"
           f"<tr><th style='{th};text-align:right'>סוכן</th>" + "".join(f"<th style='{th};text-align:center'>{lb}</th>" for _, lb in cols) + "</tr>"
           + "".join(f"<tr><td style='{td};text-align:right;white-space:nowrap'>{e(a)}</td>"
                     + "".join(f"<td style='{td};text-align:center'>{v.get(c) or '–'}</td>" for c, _ in cols) + "</tr>" for a, v in ag)
           + "</table>") if ag else f"<div style='{F};font-size:13px;color:#6B7280'>אין פעילות לפי סוכן השבוע</div>"
    def sec(title, small, body):
        return (f"<tr><td style='padding:8px 6px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#fff;border-radius:18px'><tr><td style='padding:14px 16px'>"
                f"<div style='{F};font-size:17px;font-weight:800;color:#1E3A5F;margin-bottom:8px'>{e(title)} <span style='font-size:11.5px;color:#6B7280;font-weight:500'>{e(small)}</span></div>{body}</td></tr></table></td></tr>")
    return (f"<div dir='rtl' style='background:#F2EFE7;padding:12px 0'><table role='presentation' width='640' align='center' cellpadding='0' cellspacing='0' style='max-width:640px;margin:0 auto'>"
            f"<tr><td style='padding:6px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#1E3A5F;border-radius:22px'><tr><td style='padding:18px 20px'>"
            f"<table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr><td width='64' valign='middle'><img src='{base}/assets/logo' width='56' height='56' alt='' style='display:block;background:#fff;border-radius:28px;padding:4px;border:3px solid #E4C56B'></td>"
            f"<td valign='middle' style='padding-right:10px;{F}'><div style='font-size:22px;font-weight:800;color:#fff'>סיכום שבועי · {e(d['office'])}</div>"
            f"<div style='font-size:12.5px;color:#D9DEE8;margin-top:3px'>שבוע {e(d['range'])} · ראשון עד שבת</div></td></tr></table></td></tr></table></td></tr>"
            f"<tr><td style='padding:2px 2px'><table role='presentation' width='100%' cellpadding='0' cellspacing='0'><tr>{tiles}</tr></table></td></tr>"
            + sec("גיוסים בבלעדיות", "%d השבוע · נחתמו" % len(ex), exc)
            + sec("לפי סוכן", "השבוע · ממוין לפי בלעדיות והחתמות", agt)
            + f"<tr><td style='padding:10px;{F};font-size:11.5px;color:#6B7280;text-align:center'>הופק על ידי אפי</td></tr></table></div>")

_WEEKLY_LAST = {}

def _weekly_build_and_send(end=None, to=""):
    t0 = time.time()
    _WEEKLY_LAST.update({"state": "running", "started": t0, "ok": None, "msg": ""})
    try:
        wr = build_weekly_report(end)
        ok, msg = _report_send_email(wr["subject"], wr["html"], wr["text"], to or None)
    except Exception as ex:
        ok, msg = False, f"{type(ex).__name__}: {str(ex)[:120]}"
        log.error(f"weekly report failed: {ex}", exc_info=True)
    _WEEKLY_LAST.update({"state": "done", "ok": bool(ok), "msg": msg, "secs": round(time.time() - t0, 1)})
    return ok, msg

@app.route("/api/weekly-report", methods=["GET"])
def api_weekly_report():
    """הסיכום השבועי בדפדפן (?end=YYYY-MM-DD — שבת שבוע; ברירת מחדל: השבוע שהסתיים); ?fmt=json."""
    if not _report_auth_ok():
        return jsonify({"ok": False, "error": "forbidden"}), 403
    import datetime as _dt
    end = None
    try:
        if request.args.get("end"):
            end = _dt.date.fromisoformat(request.args["end"])
    except Exception:
        end = None
    wr = build_weekly_report(end)
    if (request.args.get("fmt", "") or "").lower() == "json":
        return jsonify({"ok": True, **wr})
    return Response("<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>"
                    + wr["subject"] + "</title>" + wr["html"], mimetype="text/html")

@app.route("/api/weekly-report/send", methods=["POST", "GET"])
def api_weekly_report_send():
    """שליחה ידנית של הסיכום השבועי — ברקע; מצב ב-/api/daily-report/status (weekly)."""
    if not _report_auth_ok():
        return jsonify({"ok": False, "error": "forbidden"}), 403
    to = str(request.args.get("to", "") or "").strip()
    _threading.Thread(target=_weekly_build_and_send, args=(None, to), daemon=True, name="weekly-report-manual").start()
    return jsonify({"ok": True, "queued": True})

def _weekly_tick(now):
    """ביום ראשון אחרי REPORT_HOUR — פעם אחת (v2_weekly_report[תאריך]); כשל → ניסיון חוזר כל 15 דק', עד 8."""
    if now.weekday() != 6 or now.hour < REPORT_HOUR or (os.environ.get("WEEKLY_REPORT", "1") or "1") == "0":
        return False
    key = now.date().isoformat()
    rec = ((_load_config() or {}).get("v2_weekly_report") or {}).get(key) or {}
    if rec.get("ok") or int(rec.get("tries") or 0) >= 8 or (time.time() - float(rec.get("ts") or 0)) < 900:
        return False
    ok, msg = _weekly_build_and_send()
    log.info(f"weekly report {key}: {msg}")
    def _mark(cfg, _k=key, _ok=ok, _msg=msg):
        d = cfg.get("v2_weekly_report") or {}
        prev = d.get(_k) or {}
        d[_k] = {"ts": time.time(), "ok": _ok, "tries": int(prev.get("tries") or 0) + 1, "msg": str(_msg)[:120]}
        for kk in sorted(d)[:-8]: d.pop(kk, None)
        cfg["v2_weekly_report"] = d
        return True
    _config_mutate(_mark)
    return True

def _ai_digest_tick(now):
    """[AI-DIGEST 29/10 אייל] 'סריקת AI כל יום ב-11 ומייל של כל השינויים מיום לפני — רק טאב ה-AI, בלי שבתות וחגים'.
    שינוי = התראה שלא הייתה בצילום של המייל הקודם, או שהמצב שלה השתנה (ai_digest.digest_diff). לבעל המשרד בלבד
    (CRM_OWNER_EMAILS). פעם ביום (v2_ai_digest[תאריך]); כשל → ניסיון חוזר כל 15 דק', עד 8. כיבוי: AI_DIGEST=0."""
    if (os.environ.get("AI_DIGEST", "1") or "1") == "0":
        return False
    import ai_digest as _aid
    cfg = _load_config() or {}
    key = now.date().isoformat()
    store = cfg.get("v2_ai_digest") or {}
    hour = int(os.environ.get("AI_DIGEST_HOUR", "11") or 11)
    if not _aid.digest_due(now, (store.get("days") or {}).get(key), quiet=_shabbat_quiet_now(), hour=hour):
        return False
    getter = globals().get("_crm_ai_rows")
    if not getter:
        return False
    prev = store.get("snap")   # None = ריצה ראשונה → מה שקרה ב-24 השעות האחרונות
    since = float(store.get("last_ok") or 0) or (time.time() - 86400)
    new, changed, snap = _aid.digest_diff(getter() or [], prev, since_ts=since)
    office = ((cfg.get("v2_office") or {}).get("name") or "").strip()
    base = (os.environ.get("APP_BASE_URL") or "https://remax-bot.onrender.com").rstrip("/")
    subj, html, text = _aid.digest_render(new, changed, office, base, now.strftime("%d/%m/%Y"))
    ok, msg = _report_send_email(subj, html, text, to=",".join(_crm_owner_emails()))
    log.info(f"ai digest {key}: {msg} (new={len(new)} changed={len(changed)})")
    # [29/10 אייל] לקוחות חוזרים — גם וואטסאפ, רק לאייל ('לא לסוכנים'). פעם אחת ביום גם אם המייל נוסה שוב.
    wa = None
    wtxt = _aid.digest_wa_text(new, changed, base, now.strftime("%d/%m/%Y"))
    if wtxt and not ((store.get("days") or {}).get(key) or {}).get("wa"):
        to = re.sub(r"\D", "", os.environ.get("AI_DIGEST_WA") or "") or ("972" + OWNER_PUSH_ID)
        if to.startswith("0"):
            to = "972" + to[1:]
        wa = bool(send_text(to, wtxt))
        log.info(f"ai digest {key}: returning clients WhatsApp → {'sent' if wa else 'failed'}")
    def _mark(c, _k=key, _ok=ok, _msg=msg, _snap=snap, _wa=wa):
        st = c.get("v2_ai_digest") or {}
        days = st.get("days") or {}
        prev_d = days.get(_k) or {}
        days[_k] = {"ts": time.time(), "ok": _ok, "tries": int(prev_d.get("tries") or 0) + 1, "msg": str(_msg)[:120],
                    "new": len(new), "changed": len(changed), "wa": bool(_wa or prev_d.get("wa"))}
        for kk in sorted(days)[:-14]: days.pop(kk, None)
        st["days"] = days
        if _ok:   # הצילום מתקדם רק אחרי שליחה מוצלחת — כשל לא מאבד שינויים
            st["snap"] = _snap
            st["last_ok"] = time.time()
        c["v2_ai_digest"] = st
        return True
    _config_mutate(_mark)
    return True

# ── [SEARCH-QA 04/11 אייל] בקרת חיפושים — כל יום ראשון: חיפושי השבוע רצים שוב ונבדקים, מייל לבעל המשרד (search_qa.py) ──
_SEARCH_QA = {"state": "", "started": 0, "secs": None, "msg": "", "report": None, "subject": "", "html": "", "text": ""}
_SEARCH_QA_LOCK = _threading.Lock()

def _search_qa_one(q):
    """חיפוש אחד דרך אותו מנוע של אפי והאתר → (parsed, matches, note). כשל = פירוק ריק."""
    parsed = _parse_props_query(q) or {}
    matches = search_listings_in_sheet(parsed) if parsed else []
    note = search_area_note(parsed, matches) if parsed else ""
    return parsed, matches, note

def _search_qa_build(days=7):
    """→ (נושא, html, טקסט, דוח). קורא את היומן, מריץ כל ניסוח פעם אחת (4 במקביל) + הבדיקה הקבועה."""
    import search_qa as _sq, supabase_db as _sbdb, datetime as _dt
    from concurrent.futures import ThreadPoolExecutor
    acts = _sbdb.fetch_activity_actions(time.time() - days * 86400, (_sq.ACT_EFFIE, _sq.ACT_SITE))
    acts = [a for a in acts if a.get("action") in (_sq.ACT_EFFIE, _sq.ACT_SITE)]   # הסינון בשרת לפי קידומת
    items = _sq.collect(acts)[:int(os.environ.get("SEARCH_QA_MAX", "150") or 150)]
    queries = list(dict.fromkeys([it["q"] for it in items] + _sq.REGRESSION))
    feat = lambda r, col, f: _row_feature_state(r, col, f)

    def _run(q):
        try:
            p, m, n = _search_qa_one(q)
            return q, len(m), _sq.check_search(q, p, m, n, feature_state=feat)
        except Exception as e:
            log.warning(f"search qa '{q[:40]}': {e}")
            return q, 0, [{"code": "parse_fail", "info": type(e).__name__}]
    with ThreadPoolExecutor(max_workers=4) as ex:
        res = {q: (c, iss) for q, c, iss in ex.map(_run, queries)}
    results = [dict(it, count=res[it["q"]][0], issues=res[it["q"]][1]) for it in items if it["q"] in res]
    regression = [_sq.regression_result(q, res.get(q, (0, []))[1]) for q in _sq.REGRESSION]
    rep = _sq.build_report(results, regression)
    end = _dt.datetime.now(_rep_tz()).date()
    rng = "%s–%s" % ((end - _dt.timedelta(days=days - 1)).strftime("%d/%m"), end.strftime("%d/%m/%Y"))
    office = (((_load_config() or {}).get("v2_office") or {}).get("name") or "").strip()
    subj, html, text = _sq.render(rep, office, rng)
    return subj, html, text, rep

def _search_qa_run(send=False, to=None, days=7):
    """בנייה (ושליחה) ברקע; פעם אחת בכל רגע. → (נשלח?, הודעה)."""
    if not _SEARCH_QA_LOCK.acquire(blocking=False):
        return False, "כבר רץ"
    t0 = time.time()
    _SEARCH_QA.update({"state": "running", "started": t0, "msg": ""})
    ok, msg = False, ""
    try:
        subj, html, text, rep = _search_qa_build(days)
        _SEARCH_QA.update({"report": rep, "subject": subj, "html": html, "text": text})
        if send:
            ok, msg = _report_send_email(subj, html, text, to=to or ",".join(_crm_owner_emails()))
            try:
                _log_activity("אפי", "system", "", "בקרת חיפושים — " + ("נשלח" if ok else "נכשל"),
                              "%d חיפושים · %d בעיות" % (rep["total"], len(rep["groups"])))
            except Exception:
                pass
        else:
            ok, msg = True, "נבנה"
        log.info(f"search qa: {msg} (searches={rep['total']} groups={len(rep['groups'])} {round(time.time() - t0)}s)")
    except Exception as e:
        ok, msg = False, f"{type(e).__name__}: {str(e)[:120]}"
        log.error(f"search qa failed: {e}", exc_info=True)
    finally:
        _SEARCH_QA.update({"state": "done", "secs": round(time.time() - t0, 1), "msg": msg})
        _SEARCH_QA_LOCK.release()
    return ok, msg

def _search_qa_tick(now):
    """יום ראשון מ-SEARCH_QA_HOUR (08:00, אחרי הסיכום השבועי) — פעם אחת; רץ ב-thread נפרד (כמה דקות של קריאות AI)
    כדי לא לעכב את שאר הדוחות. כשל → ניסיון חוזר כל 15 דק', עד 8. כיבוי: SEARCH_QA=0."""
    if (os.environ.get("SEARCH_QA", "1") or "1") == "0" or _SEARCH_QA["state"] == "running":
        return False
    import search_qa as _sq
    key = now.date().isoformat()
    rec = ((_load_config() or {}).get("v2_search_qa") or {}).get(key)
    if not _sq.due(now, rec, hour=int(os.environ.get("SEARCH_QA_HOUR", "8") or 8)):
        return False

    def _go(_k=key):
        ok, msg = _search_qa_run(send=True)
        def _mark(cfg, _ok=ok, _msg=msg):
            d = cfg.get("v2_search_qa") or {}
            prev = d.get(_k) or {}
            d[_k] = {"ts": time.time(), "ok": _ok, "tries": int(prev.get("tries") or 0) + 1, "msg": str(_msg)[:120]}
            for kk in sorted(d)[:-8]: d.pop(kk, None)
            cfg["v2_search_qa"] = d
            return True
        _config_mutate(_mark)
    _threading.Thread(target=_go, daemon=True, name="search-qa").start()
    return True

def _search_qa_auth():
    """דוחות (מפתח/מנהל) או מפתח הקריאה של ה-CRM (GET בלבד)."""
    import hmac as _hm
    if _report_auth_ok():
        return True
    ak = (os.environ.get("CRM_AGENT_KEY") or "").strip()
    hk = (request.headers.get("X-CRM-Key") or "").strip()
    return bool(request.method == "GET" and ak and hk and _hm.compare_digest(hk.encode("utf-8"), ak.encode("utf-8")))

@app.route("/api/search-qa", methods=["GET"])
def api_search_qa():
    """הדוח האחרון (?fmt=json); ?run=1 מריץ מחדש ברקע (בלי מייל); ?days=N."""
    if not _search_qa_auth():
        return jsonify({"ok": False, "error": "forbidden"}), 403
    if request.args.get("run") == "1":
        days = max(1, min(30, int(request.args.get("days", "7") or 7)))
        _threading.Thread(target=_search_qa_run, kwargs={"days": days}, daemon=True, name="search-qa-manual").start()
        return jsonify({"ok": True, "queued": True})
    st = {k: _SEARCH_QA.get(k) for k in ("state", "started", "secs", "msg")}
    if (request.args.get("fmt", "") or "").lower() == "json" or not _SEARCH_QA.get("html"):
        return jsonify({"ok": True, **st, "subject": _SEARCH_QA.get("subject"), "report": _SEARCH_QA.get("report")})
    return Response("<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>"
                    + _SEARCH_QA["subject"] + "</title>" + _SEARCH_QA["html"], mimetype="text/html")

@app.route("/api/search-qa/send", methods=["POST"])
def api_search_qa_send():
    """הרצה ושליחה עכשיו לבעל המשרד (או ?to=)."""
    if not _report_auth_ok():
        return jsonify({"ok": False, "error": "forbidden"}), 403
    to = str(request.args.get("to", "") or "").strip() or None
    _threading.Thread(target=_search_qa_run, kwargs={"send": True, "to": to}, daemon=True, name="search-qa-send").start()
    return jsonify({"ok": True, "queued": True})

def _day_wa_build_and_send(now, cfg=None):
    """[DAY-WA 01/11] בונה את דוח הערב של היום (מהבוקר עד now) ושולח לוואטסאפ של בעל המשרד → (נשלח?, הטקסט).
    משותף ל-21:00 ולכפתור 'שלח דוח ערב עכשיו' בניהול."""
    import day_wa as _dw
    cfg = cfg if cfg is not None else (_load_config() or {})
    def _src(fn, what):
        try:
            return fn()
        except Exception as e:
            log.warning(f"day wa: {what} failed: {e}")
            return None
    excl_on = lambda v: str(v or "").strip().lower() in ("1", "1.0", "true", "yes", "כן", "בלעדי")
    # 'מי תיאם' — מנהלים נשמרים בשם הגנרי 'מנהל'; השם האמיתי לפי הטלפון (by_phone)
    # [02/11 אייל: 'אייל שמול פגישה?'] גם הסוכן נשמר כ'מנהל' כשמתאמת קובעת בלי לבחור סוכן → השם האמיתי לפי הטלפון
    nb = _src(lambda: {k: (dict(r, by=_display_name_for(r.get("by") or r.get("agent") or "", r.get("by_phone") or ""),
                                agent=_display_name_for(r.get("agent") or r.get("by") or "", r.get("by_phone") or ""))
                           if isinstance(r, dict) else r) for k, r in (cfg.get("nbStatus") or {}).items()}, "nbStatus")
    sigs = _src(lambda: _goals.g_sigs(globals(), now.date()), "get_signings")
    deals = _src(_deals_load, "deals")
    excl = _src(lambda: sum(1 for r in (fetch_sheet_rows() or []) if excl_on(r.get("בלעדיות"))), "office_props")
    # [06/12 אייל] תהליכים שנמחקו — מיומן הפעילות (נרשם במחיקה: כתובת · סוכנים · נמחק ע"י)
    deleted = _src(lambda: [{"ts": a.get("ts"), "action": a.get("action"), "detail": a.get("target") or a.get("detail") or ""}
                            for a in _sbdb.fetch_activity_actions(time.time() - 2 * 86400, ["מחיקת תהליך", "מחיקת עסקה"])],
                   "deleted processes")
    c = _dw.day_wa_counts(now.date(), nb, sigs, deals, excl, canon=_canon_agent_name, deleted=deleted)
    office = ((cfg.get("v2_office") or {}).get("name") or "").strip()
    text = _dw.day_wa_text(c, now.strftime("%d/%m/%Y"), office)
    to = re.sub(r"\D", "", os.environ.get("DAY_WA_TO") or "") or ("972" + OWNER_PUSH_ID)
    if to.startswith("0"):
        to = "972" + to[1:]
    ok = bool(send_text(to, text))
    return ok, text

def _day_wa_tick(now):
    """[DAY-WA 01/11 אייל] דוח ערב בוואטסאפ לבעל המשרד, כל יום ב-21:00 (DAY_WA_HOUR): פגישות שתואמו ומי תיאם, החתמות
    קונים, תהליכים חדשים + סה"כ פתוחים, נכסים בבלעדיות, גיוסים ומי גייס, עסקאות שנסגרו — מהבוקר (day_wa.py).
    לא בשבת ולא בחלון שבת/חג. פעם ביום (v2_day_wa[תאריך]); כשל → ניסיון חוזר כל 15 דק', עד 8. כיבוי: DAY_WA=0.
    נמען: DAY_WA_TO, אחרת הנייד של בעל המשרד (OWNER_PUSH_ID)."""
    if (os.environ.get("DAY_WA", "1") or "1") == "0":
        return False
    import day_wa as _dw
    cfg = _load_config() or {}
    key = now.date().isoformat()
    store = cfg.get("v2_day_wa") or {}
    hour = int(os.environ.get("DAY_WA_HOUR", "21") or 21)
    if not _dw.day_wa_due(now, store.get(key), quiet=_shabbat_quiet_now(), hour=hour):
        return False
    ok, _msg = _day_wa_build_and_send(now, cfg)
    log.info(f"day wa {key}: {'sent' if ok else 'failed'}")
    def _mark(cc, _k=key, _ok=ok):
        st = cc.get("v2_day_wa") or {}
        prev = st.get(_k) or {}
        st[_k] = {"ts": time.time(), "ok": _ok, "tries": int(prev.get("tries") or 0) + 1}
        for kk in sorted(st)[:-14]: st.pop(kk, None)
        cc["v2_day_wa"] = st
        return True
    _config_mutate(_mark)
    return True

@app.route("/api/day-wa/send", methods=["POST", "GET"])
def api_day_wa_send():
    """[DAY-WA 01/11 אייל] 'שלח דוח ערב עכשיו' — הדוח של היום עד הרגע הזה, ברקע. לא מסמן את היום: ה-21:00 יוצא כרגיל.
    [02/11] ?d=YYYY-MM-DD = יום מסוים; לפני 04:00 בלילה בלי d = אתמול (day_wa_target)."""
    if not _report_auth_ok():
        return jsonify({"ok": False, "error": "forbidden"}), 403
    import day_wa as _dw
    target = _dw.day_wa_target(_dt.datetime.now(_rep_tz()), request.args.get("d") or (request.get_json(silent=True) or {}).get("d"))
    def _run():
        try:
            ok, _t = _day_wa_build_and_send(target)
            log.info(f"day wa manual: {'sent' if ok else 'failed'}")
        except Exception as e:
            log.warning(f"day wa manual: {e}")
    _threading.Thread(target=_run, daemon=True, name="day-wa-manual").start()
    return jsonify({"ok": True, "queued": True, "day": target.date().isoformat()})

def _report_daily_loop():
    """שליחה אוטומטית פעם ביום ב-REPORT_HOUR (שעון ישראל) — idempotent דרך הקונפיג (v2_daily_report[יום])."""
    import datetime as _dt
    _REPORT_LAST["loop_started"] = time.time(); _REPORT_LAST["pid"] = os.getpid()
    try:
        _report_daily_loop_body(_dt)
    except BaseException as e:   # 15/09: אם הלולאה מתה — שנדע למה (status), לא בשקט
        _REPORT_LAST["loop_error"] = f"{type(e).__name__}: {str(e)[:160]}"
        log.error(f"daily report loop died: {e}", exc_info=True)
        raise

def _report_daily_loop_body(_dt):
    while True:
        try:
            now = _dt.datetime.now(_rep_tz())
            if now.hour >= REPORT_HOUR:   # השלמה: עלייה/deploy אחרי השעה → נשלח מיד (פעם אחת ביום)
                key = now.date().isoformat()
                sent = (_load_config() or {}).get("v2_daily_report") or {}
                rec = sent.get(key) or {}
                # 15/09: כשל שליחה לא "נשלח" — ניסיון חוזר כל 15 דק', עד 8 ביום; הצלחה נועלת את היום
                due = (not rec.get("ok")) and int(rec.get("tries") or 0) < 8 \
                      and (time.time() - float(rec.get("ts") or 0)) >= 900
                if due:
                    _REPORT_LAST.update({"state": "running", "day": key, "started": time.time(), "ok": None, "msg": "", "secs": None, "timing": {}, "auto": True})
                    _t0 = time.time()
                    rep = build_office_report()
                    ok, msg = _report_send_email(rep["subject"], render_office_report_email(rep), rep["text"],
                                                 attachments=_report_story_files(rep))
                    _REPORT_LAST.update({"state": "done", "ok": bool(ok), "msg": msg, "secs": round(time.time() - _t0, 1), "timing": rep["data"].get("timing") or {}})
                    log.info(f"daily report {key}: {msg} (try {int(rec.get('tries') or 0) + 1})")
                    def _mark(cfg, _k=key, _ok=ok, _msg=msg):
                        d = cfg.get("v2_daily_report") or {}
                        prev = d.get(_k) or {}
                        d[_k] = {"ts": time.time(), "ok": _ok, "tries": int(prev.get("tries") or 0) + 1, "msg": str(_msg)[:120]}
                        for kk in sorted(d)[:-14]: d.pop(kk, None)   # שומרים שבועיים
                        cfg["v2_daily_report"] = d
                        return True
                    _config_mutate(_mark)
            try:
                _weekly_tick(now)   # [WEEKLY 09/10] יום ראשון — הסיכום השבועי (אחרי היומי)
            except Exception as _we:
                log.warning(f"weekly report tick: {_we}")
            try:
                _search_qa_tick(now)   # [SEARCH-QA 04/11] יום ראשון 08:00 — בקרת חיפושים לבעל המשרד
            except Exception as _qe:
                log.warning(f"search qa tick: {_qe}")
            try:
                _ai_digest_tick(now)   # [AI-DIGEST 29/10] 11:00 — מייל השינויים בטאב AI
            except Exception as _ae:
                log.warning(f"ai digest tick: {_ae}")
            try:
                _day_wa_tick(now)   # [DAY-WA 01/11] 21:00 — דוח ערב בוואטסאפ לבעל המשרד
            except Exception as _de:
                log.warning(f"day wa tick: {_de}")
            try:   # [PROMO 30/11] מצגת אפי: צילום ביום האחרון בחודש, וואטסאפ ב-1 לחודש (effie_promo.py)
                _pt = globals().get("_promo_tick")
                if _pt:
                    _pt(now)
            except Exception as _pe:
                log.warning(f"promo tick: {_pe}")
        except Exception as e:
            log.warning(f"daily report loop: {e}")
            _REPORT_LAST.update({"state": "done", "ok": False, "msg": f"לולאה: {type(e).__name__}: {str(e)[:100]}"})
        time.sleep(60)

_REPORT_THREAD_LOCK = _threading.Lock()

def _report_ensure_thread():
    """15/09: הלולאה מתחילה **בתוך תהליך ההגשה** (בבקשה הראשונה), לא בזמן הייבוא — בפרודקשן
    הכרטיס הראה 'מתה: ללא שגיאה' + 'מפיק…' תקוע: השרת מייבא ואז מפצל תהליך (fork); thread שנולד
    לפני הפיצול מת בתהליך הבן, ונעילות שהחזיק ברגע הפיצול נשארות נעולות → גם השליחה הידנית נתקעה."""
    if not (((SMTP_USER and SMTP_PASS) or (APPS_SCRIPT_URL and APPS_SCRIPT_TOKEN)) and REPORT_TO
            and (os.environ.get("DAILY_REPORT", "1") or "1") != "0"):
        return False
    with _REPORT_THREAD_LOCK:
        th = _REPORT_THREAD[0]
        if th is not None and th.is_alive():
            return True
        _REPORT_THREAD[0] = _threading.Thread(target=_report_daily_loop, daemon=True, name="daily-report")
        _REPORT_THREAD[0].start()
        _REPORT_LAST["thread_pid"] = os.getpid()
        return True

@app.before_request
def _report_thread_kick():
    try:
        if _REPORT_THREAD[0] is None or not _REPORT_THREAD[0].is_alive():
            _report_ensure_thread()
    except Exception as e:
        log.warning(f"daily report thread kick: {e}")

_CHECK_CALLS_LOCK = threading.Lock()

def check_new_calls():
    """[LIVE-CALLS 13/11] נעילה: הלולאה (כל 3 דק') והדחיפה מיד אחרי שיחה ישירה לא רצות במקביל."""
    if not _CHECK_CALLS_LOCK.acquire(timeout=60):
        return
    try:
        _check_new_calls_inner()
    finally:
        _CHECK_CALLS_LOCK.release()

def _kick_calls_notify(delay=3):
    """[LIVE-CALLS 13/11] שיחה ישירה נכנסה לטבלה → התראה לסוכן עכשיו, לא בסבב הבא של הלולאה (עד 3 דק')."""
    def _run():
        try:
            time.sleep(delay)
            if _seen_calls_seeded:   # לפני ה-seed הראשון — רק הלולאה (אחרת כל השיחות 'חדשות')
                check_new_calls()
        except Exception as e:
            log.warning(f"calls notify kick: {e}")
    threading.Thread(target=_run, daemon=True, name="calls-kick").start()

def _check_new_calls_inner():
    """מזהה שיחה חדשה בגיליון 'שיחות' ושולח לסוכן וואטסאפ עם תמלול + קישור הוספת קונה.
    seed בריצה הראשונה + שמירה לדיסק + שסתום בטיחות — בדיוק כמו נכס נולד (מונע הצפה)."""
    global _seen_calls, _seen_calls_seeded
    try:
        rows = web_fetch_raw("שיחות") or []
    except Exception:
        return
    keymap = {}
    for r in rows:
        try:
            u = _call_uid(r)
        except Exception:
            u = ""
        if u: keymap[u] = r
    try:
        _WA_HEART.update({"last_run": _il_now_hm(), "rows": len(keymap), "seen": len(_seen_calls),
                          "pid": os.getpid(), "wa_auto": _wa_auto_on()})
    except Exception:
        pass
    if not keymap:
        _wa_diag_save()
        return
    if not _seen_calls_seeded:
        _seen_calls = set(keymap.keys())
        _seen_calls_seeded = True
        _calls_seen_save()
        _wa_call_diag({}, f"seeded: {len(keymap)} existing calls marked seen (no seen-file found) — none sent")
        return
    new_keys = [k for k in keymap.keys() if k not in _seen_calls]
    _WA_HEART["new_last_run"] = len(new_keys)
    if not new_keys:
        _wa_diag_save()
    if len(new_keys) > _CALLS_WA_MAX_BURST:
        # 30/09: במקום לדכא הכל — שולחים רק שיחות מ-20 הדקות האחרונות (עד 8), השאר מסומנות כנראו
        _now = time.time()
        def _ep(rr):
            try:
                from datetime import datetime, timezone
                d = datetime.fromisoformat(str(rr.get("received_at", "")).replace("Z", "+00:00"))
                if d.tzinfo is None: d = d.replace(tzinfo=timezone.utc)
                return d.timestamp()
            except Exception:
                return 0
        fresh = [k for k in new_keys if 0 <= _now - _ep(keymap[k]) <= 20 * 60][:_CALLS_WA_MAX_BURST]
        _wa_call_diag({}, f"burst_guard: {len(new_keys)} new at once — sending only {len(fresh)} recent")
        log.error(f"calls WA burst guard: {len(new_keys)} new at once — sending {len(fresh)} recent")
        _seen_calls |= (set(keymap.keys()) - set(fresh))
        _calls_seen_save()
        new_keys = fresh
    for k in new_keys:
        r = keymap[k]
        _lu = r.get("_legacy_uid") if isinstance(r, dict) else None
        if _lu and _lu in _seen_calls:   # [LIVE-CALLS] אותה שיחה כבר נשלחה מהשורה של פיירברי
            _seen_calls.add(k)
            continue
        if not _wa_auto_on():   # מושהה — מסמנים כנצפה בלי לשלוח (אין הצפת עבר בהפעלה מחדש)
            _wa_call_diag(r, "skipped: quiet_hours" if _quiet_hours() else "skipped: wa_auto_off")
            _seen_calls.add(k)
            continue
        try:
            _cmsg = _wa_call_message(r)
            # לסוכן האישי — לפי *שם* הסוכן (כמו בחתימות): agent_phone בגיליון הוא
            # המספר הווירטואלי של המרכזיה, שאין לו וואטסאפ
            # יעד: הנייד האישי של הסוכן — לא המספר הווירטואלי (מרכזייה) שבשורת השיחה
            _vphone9 = _last9(r.get("agent_phone", ""))
            _allv = _agent_vphones9() | ({_vphone9} if _vphone9 else set())   # 04/10: אף מספר מרכזיה
            _agent_targets = set()
            for _p9 in _phones_for_name(str(r.get("agent", "") or "").strip()):
                _l = _last9(_p9)
                if _l and _l not in _allv:
                    _agent_targets.add(_l)
            if not _agent_targets and _vphone9:   # אין נייד ידוע — ננסה את מה שיש
                _agent_targets.add(_vphone9)
            _res = []
            for _t9 in _agent_targets:
                _w = _wa_phone(_t9)
                if _w:
                    try: _ok = bool(send_call_notice(_w, r))   # תבנית call_summary מחוץ לחלון 24ש'
                    except Exception: _ok = False
                    _res.append({"to": _w, "ok": _ok, "mode": (_WA_LAST or {}).get("mode"),
                                 "resp": str((_WA_LAST or {}).get("resp", ""))[:160]})
            _reason = ("no_phone_for_agent" if not _agent_targets else
                       "only_virtual_phone (אין נייד אישי לסוכן — נשלח למרכזיה)" if _agent_targets == {_vphone9} else
                       "sent" if any(x.get("ok") for x in _res) else "send_failed")
            _wa_call_diag(r, _reason, _agent_targets, _res, _vphone9)
            if _d360_on():
                pass   # 29/09 (אייל): התראת שיחה — לנייד של הסוכן בלבד, לא למנהלים
            elif WA_GROUP_CALLS:
                send_text(WA_GROUP_CALLS, _cmsg)           # Maytapi — לקבוצת "שיחות" של המנהלים
        except Exception as _ce:
            _wa_call_diag(r, "error: " + str(_ce)[:120])
        _seen_calls.add(k)
    if len(_seen_calls) > len(keymap) + 500:   # גיזום: רק מזהים שעדיין בגיליון
        _seen_calls &= set(keymap.keys())
        _calls_seen_save()
    elif new_keys:
        _calls_seen_save()

def _sync_signing_buyers():
    """כל חתימת מתעניין (קונים) ב-14 הימים האחרונים — נכנסת אוטומטית ל"קונים שלי",
    לא משנה מאיפה הגיעה (האפליקציה או השיטס). דדופ מובנה ב-_add_buyer_from_signing."""
    try:
        import datetime as _dt
        frm = (_dt.date.today() - _dt.timedelta(days=14)).strftime("%d/%m/%Y")
        to = _dt.date.today().strftime("%d/%m/%Y")
        for g in get_signings(frm, to):
            dt = str(g.get("deal_type", "") or "")
            if not (_deal_label(dt) == "קונים" or "מתעניין" in dt):
                continue
            ag = (g.get("agent", "") or "").strip()
            cl = (g.get("client_name", "") or "").strip()
            if not (ag and cl):
                continue
            addr = ", ".join([x for x in [g.get("address", ""), g.get("city", "")] if x])
            # 01/10: גם הטלפון (חתימות פיירברי נושאות אותו ב-raw.phone) — עד היום הקונה נכנס בלי טלפון,
            # ולכן לא הייתה לסוכן דרך ליצור קשר מהכרטיס ולא נבדק "קונה שמפרסם נכס".
            ph = str(g.get("phone", "") or g.get("טלפון", "") or "").strip()
            _add_buyer_from_signing(ag, cl, ph, addr, "מהחתמת מתעניין", price=str(g.get("budget", "") or ""),
                                    when=str(g.get("received_at", "") or ""))
    except Exception as _e:
        log.error(f"sync_signing_buyers: {_e}")

def _signing_buyers_loop():
    import time as _t
    _t.sleep(240)
    while True:
        try: _sync_signing_buyers()
        except Exception: pass
        _t.sleep(600)
try:
    threading.Thread(target=_signing_buyers_loop, daemon=True).start()
except Exception:
    pass

def _calls_wa_loop():
    import time as _t
    _calls_seen_load()
    _wa_diag_load()
    _t.sleep(200)
    while True:
        try: check_new_calls()
        except Exception: pass
        _t.sleep(180)
# 19/10: כמו הדוח היומי (15/09) — thread שנולד בזמן הייבוא מת/רץ בתהליך הלא נכון אחרי ה-fork של השרת,
# ואז אף שיחה חדשה לא נשלחה לסוכנים. מתחילים את הלולאה בתוך תהליך ההגשה, בבקשה הראשונה, פעם אחת לכל pid.
_CALLS_THREAD = [None, 0]
_CALLS_THREAD_LOCK = threading.Lock()
def _calls_ensure_thread():
    with _CALLS_THREAD_LOCK:
        th = _CALLS_THREAD[0]
        if th is not None and th.is_alive() and _CALLS_THREAD[1] == os.getpid():
            return True
        _CALLS_THREAD[0] = threading.Thread(target=_calls_wa_loop, daemon=True, name="calls-wa")
        _CALLS_THREAD[0].start()
        _CALLS_THREAD[1] = os.getpid()
        return True

@app.before_request
def _calls_thread_kick():
    try:
        th = _CALLS_THREAD[0]
        if th is None or not th.is_alive() or _CALLS_THREAD[1] != os.getpid():
            _calls_ensure_thread()
    except Exception as e:
        log.warning(f"calls WA thread kick: {e}")

# ── [04/11 אבחון זיכרון] השרת נהרג על חוסר זיכרון (2GB) — 04/11 11:48 ו-02/11 16:28; בשעות עבודה
# הזיכרון עולה ~300MB לחצי שעה. כל 10 דק' שורת לוג אחת: זיכרון התהליך + מה תופס מקום במטמון.
import sys as _sys_mem
def _approx_size(obj, budget=200000):
    """גודל משוער (בתים) של אובייקט ומה שבתוכו — עם תקרת אובייקטים, כדי לא לתקוע את השרת."""
    seen, stack, total, n = set(), [obj], 0, 0
    while stack and n < budget:
        o = stack.pop()
        if id(o) in seen:
            continue
        seen.add(id(o)); n += 1
        try: total += _sys_mem.getsizeof(o)
        except Exception: continue
        if isinstance(o, dict):
            stack.extend(o.keys()); stack.extend(o.values())
        elif isinstance(o, (list, tuple, set, frozenset)):
            stack.extend(o)
    return total, n >= budget

def _mem_report():
    try:
        rss = 0
        with open("/proc/self/status") as f:
            for ln in f:
                if ln.startswith("VmRSS:"):
                    rss = int(ln.split()[1]) // 1024
    except Exception:
        import resource as _res
        rss = _res.getrusage(_res.RUSAGE_SELF).ru_maxrss // 1024
    with _TTL_LOCK:
        items = list(_TTL_CACHE.items())
    sizes = []
    for k, (ts, v) in items:
        sz, cut = _approx_size(v)
        sizes.append((sz, str(k)[:40], int(time.time() - ts), cut))
    sizes.sort(reverse=True)
    groups = {}
    for sz, k, age, cut in sizes:
        g = re.split(r"[:|]", k, 1)[0]
        c, s = groups.get(g, (0, 0)); groups[g] = (c + 1, s + sz)
    top = ", ".join(f"{k}={sz // 1048576}MB/{age // 60}m{'+' if cut else ''}" for sz, k, age, cut in sizes[:8])
    grp = ", ".join(f"{g}×{c}={s // 1048576}MB" for g, (c, s) in sorted(groups.items(), key=lambda x: -x[1][1])[:8])
    tot = sum(s for s, *_ in sizes) // 1048576
    log.warning(f"mem: rss={rss}MB cache_keys={len(items)} cache≈{tot}MB threads={_threading.active_count()} "
                f"activity={len(globals().get('_activity') or [])} | top: {top} | groups: {grp}")

_MEM_THREAD = [None, 0]
_MEM_LOCK = _threading.Lock()
def _mem_loop():
    while True:
        try: _mem_report()
        except Exception as e: log.warning(f"mem report: {e}")
        time.sleep(600)

@app.before_request
def _mem_thread_kick():
    try:
        th = _MEM_THREAD[0]
        if th is not None and th.is_alive() and _MEM_THREAD[1] == os.getpid():
            return
        if os.environ.get("MEM_REPORT", "1") == "0":
            return
        with _MEM_LOCK:
            th = _MEM_THREAD[0]
            if th is not None and th.is_alive() and _MEM_THREAD[1] == os.getpid():
                return
            _MEM_THREAD[0] = _threading.Thread(target=_mem_loop, daemon=True, name="mem-report")
            _MEM_THREAD[1] = os.getpid()
            _MEM_THREAD[0].start()
    except Exception as e:
        log.warning(f"mem thread kick: {e}")

# ── אֶפִי (/v2) — מודול נפרד; כשל כאן לא מפיל את האפליקציה הרצה ─────────────────
try:
    import effie_v2 as _effie_v2
    _effie_v2.register(app, globals())
except Exception as _effie_err:
    log.error(f"effie v2 init failed (old app unaffected): {_effie_err}")

# ── אתר refamily.co.il — חיפוש/טפסים לאתר + ניהול האתר (שלב ג', 13/10) — מודול נפרד ──
try:
    import site_api as _site_api
    _site_api.register_site(app, globals())
except Exception as _site_err:
    log.error(f"site_api init failed (app unaffected): {_site_err}")

# ── במשרד / מחוץ למשרד לפי IP (אייל 19/10) — מודול נפרד ──
try:
    import office_presence as _office_presence
    _office_presence.register(app, globals())
except Exception as _op_err:
    log.error(f"office_presence init failed (app unaffected): {_op_err}")

# ── יעדים יומיים (אייל 28/10) — מודול נפרד ──
try:
    _goals.register(app, globals())
except Exception as _goals_err:
    log.error(f"goals init failed (app unaffected): {_goals_err}")

# ── סוכן קידום לאתר — ריצה שבועית ומייל (אייל 11/12) — מודול נפרד ──
try:
    import seo_agent as _seo_agent
    _seo_agent.register(app, globals())
except Exception as _seo_err:
    log.error(f"seo_agent init failed (app unaffected): {_seo_err}")

# ── תחרות בין קבוצות (אייל 02/11) — מודול נפרד ──
try:
    import contest as _contest
    _contest.register(app, globals())
except Exception as _contest_err:
    log.error(f"contest init failed (app unaffected): {_contest_err}")

# ── חייגן חכם למתאמות (אייל 03/11) — מודול נפרד ──
try:
    import dialer as _dialer
    _dialer.register(app, globals())
except Exception as _dialer_err:
    log.error(f"dialer init failed (app unaffected): {_dialer_err}")

# ── העברה חד-פעמית של פגישות מנוי לסוכנים שהלכו (אייל 02/12) — מודול נפרד ──
try:
    import meet_move as _meet_move
    _meet_move.register(app, globals())
except Exception as _mm_err:
    log.error(f"meet_move init failed (app unaffected): {_mm_err}")

# ── ניתוח שוק (CMA) — העלאת עסקאות ממדלן, טווח מחיר לתיק הפרזנטציה (אייל 06/11) — מודול נפרד ──
try:
    import cma as _cma
    _cma.register(app, globals())
except Exception as _cma_err:
    log.error(f"cma init failed (app unaffected): {_cma_err}")

# ── CMA: בוט מדלן חיצוני — שליחת כתובת וקבלת עסקאות (אייל 10/11, שלב בדיקה) — מודול נפרד ──
try:
    import cma_bot as _cma_bot
    _cma_bot.register(app, globals())
except Exception as _cmab_err:
    log.error(f"cma_bot init failed (app unaffected): {_cmab_err}")

# ── מסך הבית: בקשה אחת + חימום-מקדים למשתמשים הפעילים (אייל 06/11) — מודול נפרד ──
try:
    import home_bundle as _home_bundle
    _home_bundle.register(app, globals())
except Exception as _hb_err:
    log.error(f"home_bundle init failed (app unaffected): {_hb_err}")

# ── מצגת אפי החודשית לישיבת הצוות (אייל 30/11) — מודול נפרד ──
try:
    import effie_promo as _effie_promo
    _effie_promo.register(app, globals())
except Exception as _pr_err:
    log.error(f"effie_promo init failed (app unaffected): {_pr_err}")

# ── פרסום נכסים בעמוד הפייסבוק ובאינסטגרם (אייל 31/10) — מודול נפרד ──
try:
    _social.register(app, globals())
    try:   # [SHARE 01/11] שליחת נכס ללקוח עם תמונות
        import prop_share as _prop_share
        _prop_share.register(app, globals())
    except Exception as _pse:
        log.error(f"prop_share register failed: {_pse}")
except Exception as _social_err:
    log.error(f"social init failed (app unaffected): {_social_err}")

# ── סרטוני סטורי + ריל לנכסי המשרד (אייל 02/11) — מודול נפרד ──
try:
    _social_video.register(app, globals())
except Exception as _sv_err:
    log.error(f"social_video init failed (app unaffected): {_sv_err}")

# ── תיק פרזנטציה לבעל נכס (אייל 06/11) — מודול נפרד ──
try:
    import kit as _kit
    _kit.register(app, globals())
except Exception as _kit_err:
    log.warning(f"kit init failed (app unaffected): {_kit_err}")

# ── סטורי SOLD (נכס שנמכר / עסקת קונה) — סטורי בלבד באינסטגרם ובפייסבוק (אייל 05/11) ──
try:
    import social_sold as _social_sold
    _social_sold.register(app, globals())
except Exception as _ss_err:
    log.error(f"social_sold init failed (app unaffected): {_ss_err}")

# ══════════════════════════════════════════════════════════════════════════════
# WARMUP — חימום ה-caches הכבדים בעליית התהליך (deploy/restart מרוקן הכל)
# 05/08: המשתמש הראשון אחרי deploy ספג בנייה קרה — /api/report נמדד 78ש' (מול
# 0.3ש' חם) וחצה את תקרת ה-100ש' של Cloudflare → אריחי הבית הציגו אפסים.
# ══════════════════════════════════════════════════════════════════════════════



def _sentinel_loop():
    """שומר-סף (13/08): השירות מת פעמיים בלי שום שגיאה בלוג — בקשות פשוט הפסיקו
    להיענות. בודק מבפנים כל 15ש'; 3 כשלים רצופים → dump מלא של כל ה-threads ללוג
    (faulthandler) — האבחנה הסופית של איפה הכל תקוע. SENTINEL=0 מכבה."""
    import faulthandler, sys as _sys
    _port = os.environ.get("PORT", "10000")
    _fails = 0
    time.sleep(20)   # לא בודקים בזמן העלייה
    while True:
        _ok = False
        try:
            _r = requests.get("http://127.0.0.1:%s/health" % _port, timeout=5)
            _ok = _r.status_code < 500
        except Exception:
            _ok = False
        if _ok:
            if _fails >= 3:
                log.error("sentinel: service recovered after %s failed checks" % _fails)
            _fails = 0
        else:
            _fails += 1
            log.warning("sentinel: local /health failed (%s consecutive)" % _fails)
            if _fails == 3 or (_fails > 3 and _fails % 20 == 0):
                log.error("sentinel: service wedged — dumping all thread stacks")
                try:
                    faulthandler.dump_traceback(file=_sys.stderr, all_threads=True)
                except Exception as _se:
                    log.error("sentinel dump failed: %s" % _se)
        time.sleep(15)

def _start_sentinel():
    if os.environ.get("SENTINEL", "1") != "1":
        return
    threading.Thread(target=_sentinel_loop, daemon=True, name="sentinel").start()

_start_sentinel()

# ══════════════════════════════════════════════════════════════════════════════
# STARTUP
# ══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    log.info("Installing dependencies...")
    install_deps()
    log.info(f"Bot starting — trigger word: '{TRIGGER_WORD}'")
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, threaded=True)

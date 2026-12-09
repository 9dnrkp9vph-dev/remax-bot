"""social_video_voice.py — קריינות בעברית לסרטוני "סיור בדירה" (ElevenLabs) [10/12 אייל].

Claude כותב משפט קצר לכל תמונה (באותה קריאה של בחירת התמונות — tour_pick), אנחנו מוסיפים משפט סיום עם המחיר
במילים, ו-ElevenLabs מקריא כל משפט בנפרד. כל שוט מתארך כדי שהמשפט שלו ייגמר בתוכו; הפסקול נבנה כאן (WAV מונו)
ומורכב בשרת המדיה מתחת למוזיקה. כל כשל → None, והסרטון יוצא כמו קודם, בלי קריינות.
env: ELEVENLABS_API_KEY (חובה), ELEVENLABS_VOICE (שם או מזהה; ברירת מחדל Nimrod), ELEVENLABS_MODEL
(ברירת מחדל eleven_v4), SOCIAL_VIDEO_VOICE=0 מכבה.
"""
from __future__ import annotations
import io, re, struct, threading, wave

SR = 24000            # pcm_24000 — זמין בכל החבילות; האורך = בתים / 2 / SR
LEAD = 0.2            # שקט קצר בתחילת שוט לפני המשפט
GAP = 0.35            # אחרי המשפט, לפני המעבר לתמונה הבאה
END_GAP = 0.8         # אחרי משפט הסיום
DEFAULT_VOICE = "Nimrod"
DEFAULT_MODEL = "eleven_v4"
END_CTA = "רוצים לתאם ביקור? התקשרו עכשיו."
API = "https://api.elevenlabs.io/v1"

_VOICE_CACHE: dict = {}
_VLK = threading.Lock()


# ── מחיר במילים ──────────────────────────────────────────────────────────────────
_U = ["", "אחד", "שניים", "שלושה", "ארבעה", "חמישה", "שישה", "שבעה", "שמונה", "תשעה"]
_TEEN = ["עשרה", "אחד עשר", "שנים עשר", "שלושה עשר", "ארבעה עשר", "חמישה עשר", "שישה עשר", "שבעה עשר",
         "שמונה עשר", "תשעה עשר"]
_T = ["", "", "עשרים", "שלושים", "ארבעים", "חמישים", "שישים", "שבעים", "שמונים", "תשעים"]
_H = ["", "מאה", "מאתיים", "שלוש מאות", "ארבע מאות", "חמש מאות", "שש מאות", "שבע מאות", "שמונה מאות", "תשע מאות"]
_K = {1: "אלף", 2: "אלפיים", 3: "שלושת אלפים", 4: "ארבעת אלפים", 5: "חמשת אלפים", 6: "ששת אלפים",
      7: "שבעת אלפים", 8: "שמונת אלפים", 9: "תשעת אלפים", 10: "עשרת אלפים"}


def _parts999(n):
    """1..999 → רשימת רכיבים (מאות, עשרות-ואחדות) לפני חיבור ב-ו."""
    out = []
    if n >= 100:
        out.append(_H[n // 100])
    r = n % 100
    if 10 <= r < 20:
        out.append(_TEEN[r - 10])
    elif r >= 20:
        out.append(_T[r // 10])
        if r % 10:
            out.append(_U[r % 10])
    elif r:
        out.append(_U[r])
    return out


def _w999(n):
    p = _parts999(n)
    return " ".join(p[:-1] + ["ו" + p[-1]]) if len(p) > 1 else (p[0] if p else "")


def he_price_words(v, rent=False):
    """1890000 → 'מיליון שמונה מאות ותשעים אלף' (מכירה מעוגלת לאלפים, שכירות למאות). לא תקין → ''."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return ""
    if not (0 < x < 1e9):
        return ""
    step = 100 if rent else 1000
    x = int(round(x / step)) * step
    m, k, r = x // 1000000, (x // 1000) % 1000, x % 1000
    groups = []          # (טקסט, מספר רכיבים) — 'ו' לפני הקבוצה האחרונה רק אם היא רכיב בודד
    if m:
        groups.append(("מיליון" if m == 1 else "שני מיליון" if m == 2 else _w999(m) + " מיליון", 1))
    if k:
        groups.append((_K[k], 1) if k in _K else (_w999(k) + " אלף", len(_parts999(k))))
    if r:
        groups.append((_w999(r), len(_parts999(r))))
    if not groups:
        return ""
    if len(groups) > 1 and groups[-1][1] == 1:
        groups[-1] = ("ו" + groups[-1][0], 1)
    return " ".join(g for g, _ in groups)


def _line_ok(s):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    if not s or re.search(r"\d", s) or len(s) > 140:   # ספרות מוקראות לא נכון — Claude מתבקש לכתוב במילים
        return ""
    return s


def voice_lines(shots, price, rent, slogan=""):
    """→ [משפט לכל שוט] + [משפט סיום: המחיר במילים, קריאה לפעולה, משפט על המשרד]. משפט לא תקין → '' (בלי דיבור)."""
    lines = [_line_ok((s or {}).get("say")) for s in shots or []]
    pw = he_price_words(price, rent)
    end = ("המחיר: %s שקל%s. " % (pw, " לחודש" if rent else "") if pw else "") + END_CTA
    sl = re.sub(r"\s*[—–-]\s*", ", ", str(slogan or "")).strip()
    if sl and not re.search(r"\d", sl):
        end += " " + sl.rstrip(".") + "."
    return lines + [end]


# ── הגדרות ───────────────────────────────────────────────────────────────────────
def voice_on(env):
    env = env or {}
    return bool(str(env.get("ELEVENLABS_API_KEY") or "").strip()) and \
        str(env.get("SOCIAL_VIDEO_VOICE") or "1").strip().lower() not in ("0", "off", "false", "no")


def voice_model(env):
    return str((env or {}).get("ELEVENLABS_MODEL") or "").strip() or DEFAULT_MODEL


def voice_id(http, env):
    """ELEVENLABS_VOICE = מזהה (מחרוזת של 20 תווים) או שם/תחילת שם מהקולות בחשבון ('Nimrod')."""
    want = str((env or {}).get("ELEVENLABS_VOICE") or "").strip() or DEFAULT_VOICE
    if re.fullmatch(r"[A-Za-z0-9]{20}", want):
        return want
    with _VLK:
        if want in _VOICE_CACHE:
            return _VOICE_CACHE[want]
    key = str(env.get("ELEVENLABS_API_KEY") or "").strip()
    try:
        r = http.get(API + "/voices", headers={"xi-api-key": key}, params={"search": want}, timeout=20)
        if getattr(r, "status_code", 200) >= 400:
            return None
        vs = (r.json() or {}).get("voices") or []
    except Exception:
        return None
    lw = want.lower()
    hit = next((v for v in vs if str(v.get("name") or "").lower() == lw), None) or \
        next((v for v in vs if str(v.get("name") or "").lower().startswith(lw)), None)
    vid = (hit or {}).get("voice_id")
    if vid:
        with _VLK:
            _VOICE_CACHE[want] = vid
    return vid


# ── פסקול ────────────────────────────────────────────────────────────────────────
def build_track(segs, end_seg, shot_min, end_min):
    """segs = PCM לכל שוט (b'' = בלי דיבור), end_seg = PCM של משפט הסיום.
    → (durs, end_dur, wav_bytes) או None כשאין דיבור בכלל. משפט נכנס LEAD אחרי תחילת השוט שלו."""
    if not any(segs) and not end_seg:
        return None
    sec = lambda b: len(b) / 2.0 / SR
    durs = [round(max(shot_min, LEAD + sec(b) + GAP), 2) if b else shot_min for b in segs]
    end_dur = round(max(end_min, LEAD + sec(end_seg) + END_GAP), 2) if end_seg else end_min
    total = int(round((sum(durs) + end_dur) * SR))
    buf = bytearray(total * 2)
    t0 = 0.0
    for b, d in list(zip(segs, durs)) + [(end_seg, end_dur)]:
        if b:
            off = int(round((t0 + LEAD) * SR)) * 2
            b = b[: max(0, len(buf) - off)]
            buf[off:off + len(b)] = b
        t0 += d
    out = io.BytesIO()
    w = wave.open(out, "wb")
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes(bytes(buf))
    w.close()
    return durs, end_dur, out.getvalue()


def _tts(http, key, vid, model, text):
    """→ (pcm, status). כל כשל רשת → (b'', 0)."""
    try:
        r = http.post("%s/text-to-speech/%s" % (API, vid), headers={"xi-api-key": key, "content-type": "application/json"},
                      params={"output_format": "pcm_%d" % SR}, json={"text": text, "model_id": model}, timeout=60)
    except Exception:
        return b"", 0
    code = getattr(r, "status_code", 200)
    data = getattr(r, "content", b"") or b""
    if code >= 400 or not data:
        return b"", code
    return data[: len(data) - len(data) % 2], code


def synth(http, env, lines, end_line, shot_min, end_min):
    """→ {'ok', 'durs', 'end_dur', 'wav', 'chars', 'auth' (מפתח/קרדיט), 'error'}."""
    res = {"ok": False, "durs": [], "end_dur": end_min, "wav": None, "chars": 0, "auth": False, "error": ""}
    key = str((env or {}).get("ELEVENLABS_API_KEY") or "").strip()
    if not http or not key:
        res["error"] = "no key"
        return res
    vid = voice_id(http, env)
    if not vid:
        res["error"] = "voice not found"
        return res
    model = voice_model(env)
    segs = []
    for t in list(lines) + [end_line]:
        if not t:
            segs.append(b"")
            continue
        b, code = _tts(http, key, vid, model, t)
        if code in (401, 402, 403):
            res["auth"], res["error"] = True, "elevenlabs %s" % code
            return res
        if b:
            res["chars"] += len(t)
        segs.append(b)
    built = build_track(segs[:-1], segs[-1], shot_min, end_min)
    if not built:
        res["error"] = "no audio"
        return res
    res["durs"], res["end_dur"], res["wav"] = built
    res["ok"] = True
    return res

# tests/social_video/test_voice.py — קריינות לסרטוני הסיור (ElevenLabs) [10/12 אייל]
import os, sys, io, json, struct, wave
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
n = 0
def ck(c, m):
    global n; assert c, m; n += 1
import social_video_voice as VO

# ── מחיר במילים (מוקרא נכון; לא ספרות) ──
W_ = VO.he_price_words
ck(W_(1890000) == "מיליון שמונה מאות ותשעים אלף", W_(1890000))
ck(W_(1500000) == "מיליון וחמש מאות אלף", W_(1500000))
ck(W_(2300000) == "שני מיליון ושלוש מאות אלף", W_(2300000))
ck(W_(3000000) == "שלושה מיליון", W_(3000000))
ck(W_(850000) == "שמונה מאות וחמישים אלף", W_(850000))
ck(W_(1250000) == "מיליון מאתיים וחמישים אלף", W_(1250000))
ck(W_(1100000) == "מיליון ומאה אלף", W_(1100000))
ck(W_(1000000) == "מיליון", W_(1000000))
ck(W_(1023000) == "מיליון עשרים ושלושה אלף", W_(1023000))
ck(W_(12000000) == "שנים עשר מיליון", W_(12000000))
ck(W_(4500, rent=True) == "ארבעת אלפים וחמש מאות", W_(4500, rent=True))
ck(W_(3000, rent=True) == "שלושת אלפים", W_(3000, rent=True))
ck(W_(2000, rent=True) == "אלפיים", W_(2000, rent=True))
ck(W_(11500, rent=True) == "אחד עשר אלף וחמש מאות", W_(11500, rent=True))
ck(W_(1889999) == "מיליון שמונה מאות ותשעים אלף", "rounds to thousands")
ck(W_(4520, rent=True) == "ארבעת אלפים וחמש מאות", "rent rounds to hundreds")
ck(W_(0) == "" and W_(None) == "" and W_(-5) == "" and W_(5e9) == "", "junk → empty")

# ── שורות הקריינות ──
shots = [{"i": 0, "say": "דירת ארבעה חדרים בקריית מוצקין."}, {"i": 3, "say": "סלון מואר."}, {"i": 1, "say": ""}]
ln = VO.voice_lines(shots, 1890000, False)
ck(ln[:3] == ["דירת ארבעה חדרים בקריית מוצקין.", "סלון מואר.", ""], ln)
ck(ln[3].startswith("המחיר: מיליון שמונה מאות ותשעים אלף שקל.") and "התקשרו" in ln[3], ln[3])
ck("לחודש" in VO.voice_lines(shots, 4500, True)[3], "rent")
ck(VO.voice_lines(shots, 0, False)[3].startswith("רוצים"), "no price → no price sentence")
ck(VO.voice_lines([{"i": 0, "say": "בלי טלפון 0521234567 כאן"}], 0, False)[0] == "", "digits in a line → dropped (would be misread)")

# ── מתג + הגדרות ──
ck(not VO.voice_on({}), "no key → off")
ck(VO.voice_on({"ELEVENLABS_API_KEY": "k"}), "key → on")
ck(not VO.voice_on({"ELEVENLABS_API_KEY": "k", "SOCIAL_VIDEO_VOICE": "0"}), "switch off")
ck(VO.voice_model({}) == "eleven_v4" and VO.voice_model({"ELEVENLABS_MODEL": "eleven_v3"}) == "eleven_v3", "model")

# ── בניית הפסקול: כל שוט מתארך לפי הדיבור שלו; הדיבור במקום הנכון ──
SR = VO.SR
def pcm(sec, amp=8000):
    return struct.pack("<%dh" % int(sec * SR), *([amp] * int(sec * SR)))
durs, end_dur, wav = VO.build_track([pcm(1.0), pcm(3.5), b""], pcm(4.0), shot_min=2.6, end_min=3.0)
ck(durs[0] == 2.6, ("short line keeps the normal shot", durs))
ck(abs(durs[1] - (VO.LEAD + 3.5 + VO.GAP)) < 0.01, ("long line stretches its shot", durs))
ck(durs[2] == 2.6 and abs(end_dur - (VO.LEAD + 4.0 + VO.END_GAP)) < 0.01, (durs, end_dur))
w = wave.open(io.BytesIO(wav))
ck(w.getframerate() == SR and w.getnchannels() == 1, "mono wav")
total = sum(durs) + end_dur
ck(abs(w.getnframes() / SR - total) < 0.02, (w.getnframes() / SR, total))
fr = w.readframes(w.getnframes())
def at(t):
    return struct.unpack_from("<h", fr, int(t * SR) * 2)[0]
ck(at(0.05) == 0 and at(VO.LEAD + 0.5) == 8000, "line 1 starts after the lead-in")
ck(at(durs[0] + VO.LEAD + 1.0) == 8000 and at(durs[0] - 0.1) == 0, "line 2 at its shot start")
ck(at(sum(durs) + VO.LEAD + 1.0) == 8000, "end line on the end card")
ck(VO.build_track([b"", b""], b"", 2.6, 3.0) is None, "no speech at all → None")

# ── קריאה ל-ElevenLabs (מזויף) ──
class R:
    def __init__(s, code, body=b"", js=None): s.status_code, s.content, s._js = code, body, js
    def json(s): return s._js
class H:
    def __init__(s, code=200): s.calls, s.code = [], code
    def get(s, url, **k):
        s.calls.append(("GET", url, k))
        return R(200, js={"voices": [{"voice_id": "nim123", "name": "Nimrod - Warm & Confident"}, {"voice_id": "x", "name": "Dana"}]})
    def post(s, url, **k):
        s.calls.append(("POST", url, k))
        return R(s.code, pcm(0.5) if s.code == 200 else b"")
VO._VOICE_CACHE.clear()
h = H()
env = {"ELEVENLABS_API_KEY": "k"}
ck(VO.voice_id(h, env) == "nim123", "default voice 'Nimrod' found by name")
ck(VO.voice_id(h, {"ELEVENLABS_API_KEY": "k", "ELEVENLABS_VOICE": "AbCdEfGhIjKlMnOpQrSt"}) == "AbCdEfGhIjKlMnOpQrSt", "an id is used as is")
VO._VOICE_CACHE.clear()
r = VO.synth(h, env, ["שלום.", "", "סלון."], "רוצים לראות?", 2.6, 3.0)
ck(r["ok"] and len(r["durs"]) == 3 and r["chars"] == len("שלום.") + len("סלון.") + len("רוצים לראות?"), r)
posts = [c for c in h.calls if c[0] == "POST"]
ck(len(posts) == 3 and "nim123" in posts[0][1] and posts[0][2]["params"]["output_format"] == "pcm_24000", posts[:1])
ck(posts[0][2]["json"]["model_id"] == "eleven_v4" and posts[0][2]["headers"]["xi-api-key"] == "k", posts[0][2])
VO._VOICE_CACHE.clear()
bad = VO.synth(H(401), env, ["שלום."], "רוצים?", 2.6, 3.0)
ck(not bad["ok"] and bad["auth"], bad)
print("video_voice OK", n)

# ── Claude מחזיר משפט קריינות לכל תמונה; הוא עובר לשוט ──
import json as _j
from PIL import Image
import social_video_tour as T
import social_video as V
def jpg(color=(90, 90, 90), size=(1440, 960)):
    b = io.BytesIO(); Image.new("RGB", size, color).save(b, "JPEG"); return b.getvalue()
class RC:
    def __init__(s, j): s.status_code, s._j = 200, j
    def json(s): return s._j
class HC:
    def __init__(s, ans): s.ans, s.log = ans, []
    def post(s, url, headers=None, json=None, timeout=None):
        s.log.append(json); return RC({"content": [{"type": "text", "text": s.ans}]})
IMGS = [jpg() for _ in range(4)]
hc = HC(_j.dumps({"shots": [{"i": 2, "caption": "המטבח", "say": "מטבח חדש עם אי."},
                            {"i": 0, "caption": "הסלון", "say": "התקשרו 050-1234567"}, {"i": 1, "caption": "חדר", "say": "nice"}],
                  "wm": {}, "skip": []}))
pk = T.tour_pick(hc, "k", IMGS, "", "m")
ck(pk["says"].get(2) == "מטבח חדש עם אי." and 1 not in pk["says"], pk["says"])
ck("050" not in (pk["says"].get(0) or ""), "phone scrubbed from a line")
ck('"say"' in hc.log[0]["messages"][0]["content"][-1]["text"], "prompt asks for a narration line")
sh = T.tour_plan({"open": {"title": "דירה", "place": "קרית ביאליק"}}, [2, 0, 1], pk["captions"], [], pk["says"])
ck(sh[0]["say"] == "מטבח חדש עם אי." and sh[2]["say"] == "", sh)
ck(T.shot_dur({"dur": 4.2}) == 4.2 and T.shot_dur({}) == T.SHOT and T.shot_dur({"dur": "x"}) == T.SHOT, "shot_dur")

# ── הרכבה עם קריינות: אורך לפי השוטים, ויש קול ──
import tempfile, subprocess
d = tempfile.mkdtemp()
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
photos = {0: jpg((200, 120, 60)), 1: jpg((60, 160, 90))}
TX = {"open": {"title": "דירה", "place": "קרית ביאליק", "price": "1,890,000 ₪"}, "end": {"agent": "דנה"}}
shots = [{"i": 0, "title": "הסלון", "sub": "", "dur": 3.4}, {"i": 1, "title": "המטבח", "sub": "", "dur": 2.6}]
_, _, wavb = VO.build_track([pcm(2.5, 3000), pcm(1.0, 3000)], pcm(2.0, 3000), 2.6, 3.0)
vp = os.path.join(d, "v.wav"); open(vp, "wb").write(wavb)
out = os.path.join(d, "o.mp4")
rr = T.vid_compose_tour(photos, shots, TX, "full", None, out, os.path.join(ROOT, "family-logo.png"), None,
                        voice_path=vp, end_dur=3.2)
ck(rr["ok"] and abs(rr["duration"] - (3.4 + 2.6 + 3.2)) < 0.01, rr)
ff = V.vid_ffmpeg()
probe = subprocess.run([ff, "-i", out, "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
ck("Audio" in probe and "mean_volume: -91" not in probe, "has audible audio")
rr2 = T.vid_compose_tour(photos, [dict(s, dur=None) for s in shots], TX, "full", None, os.path.join(d, "p.mp4"),
                         None, None)
ck(rr2["ok"] and rr2["duration"] == T.tour_duration(2), rr2)   # בלי קריינות — כמו קודם

# ── _tour_voice: הכל ביחד, כבוי בלי מפתח, התראה על מפתח שנדחה ──
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fakes import ROW, make_G
G, *_ = make_G()
alerts = []
import social_publish as SP
_orig = SP.soc_daily_alert
SP.soc_daily_alert = lambda G, kind, title, body, now: alerts.append(kind)
sh2 = [{"i": 0, "say": "דירת ארבעה חדרים בקרית ביאליק."}, {"i": 1, "say": "סלון מואר."}, {"i": 2, "say": ""}]
tx = {"tour": {}}
VO._VOICE_CACHE.clear()
path, endd = V._tour_voice(G, ROW, sh2, {"ELEVENLABS_API_KEY": "k"}, H(), os.path.join(d, "x.mp4"), tx)
ck(path and os.path.exists(path) and path.endswith("-voice.wav") and endd >= 3.0, (path, endd))
ck(all("dur" in s for s in sh2) and tx["tour"]["voice"]["lines"][-1].startswith("המחיר: מיליון שמונה מאות ותשעים אלף"), tx)
ck(sh2[0]["sub"] == "דירת ארבעה חדרים בקרית ביאליק." and "sub" not in sh2[2], ("narration shown as a subtitle", sh2))
ck(V._tour_voice(G, ROW, sh2, {}, H(), os.path.join(d, "y.mp4"), {}) == (None, None), "off without key")
ck(V._tour_voice(G, ROW, [{"say": "רק אחד."}, {"say": ""}], {"ELEVENLABS_API_KEY": "k"}, H(), os.path.join(d, "z.mp4"), {}) == (None, None),
   "fewer than two lines → no voice")
VO._VOICE_CACHE.clear()
ck(V._tour_voice(G, ROW, [dict(s) for s in sh2], {"ELEVENLABS_API_KEY": "k"}, H(402), os.path.join(d, "w.mp4"), {}) == (None, None)
   and alerts == ["elevenlabs"], alerts)
SP.soc_daily_alert = _orig
print("video_voice render OK", n)

# ── [10/12 אייל] משפט על המשרד בסוף + לוגו גדול ב-20% ──
ck(T.tour_slogan("רימקס פמילי") == "רימקס פמילי — מוכרים הכי הרבה דירות בקריות", T.tour_slogan("רימקס פמילי"))
ck(T.tour_slogan("") == T.SLOGAN and T.tour_slogan("x", {"SOCIAL_VIDEO_SLOGAN": "-"}) == "", "no office / off")
ck(T.tour_slogan("א", {"SOCIAL_VIDEO_SLOGAN": "הכי טובים"}) == "א — הכי טובים", "env slogan")
ck(VO.voice_lines([], 0, False, "רימקס פמילי — מוכרים הכי הרבה דירות בקריות")[-1].endswith(
    "התקשרו עכשיו. רימקס פמילי, מוכרים הכי הרבה דירות בקריות."), "slogan spoken at the end")
ck(T.LOGO_H == 77, "logo +20%")
P = T._Painter("full", shots, photos, dict(TX, end={"agent": "דנה", "phone": "0521234567", "slogan": "רימקס פמילי — מוכרים"}),
               os.path.join(ROOT, "family-logo.png"), None)
ck(P.logo.height == 77 + 32, P.logo.size)
ck(P.end(2.5).size == (1080, 1920), "end card with slogan renders")
print("video_voice slogan OK", n)

"""[AI-TEXT 02/12] תשובה שפותחת בבלוק thinking לא מפילה את החיפוש. python3 tests/search/test_claude_text.py"""
import os, sys
os.environ.setdefault("CLAUDE_API_KEY", "dummy-test"); os.environ.setdefault("WARMUP_ON_BOOT", "0"); os.environ.setdefault("HOME_WARM", "0"); os.environ.setdefault("DEALS_SYNC", "0")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import app as A
sent = []
class R:
    text = "bad"
    def __init__(s, code, out): s.status_code, s.out = code, out
    def json(s): return {"content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": s.out}]}
reject = [False]
def post(url, headers=None, json=None, timeout=None):
    sent.append(json)
    return R(400 if reject[0] and "thinking" in json else 200, '{"city": "קרית אתא", "rooms": 5, "price": 2800000, "summary_he": "x"}')
A.requests = type("Q", (), {"post": staticmethod(post), "exceptions": A.requests.exceptions})
A.CLAUDE_MODEL = "claude-sonnet-5-5"
assert A.parse_search_query("דירת גן קרית אתא").get("city"), "חיפוש נכסים"
assert sent[-1]["thinking"] == {"type": "between_tools"}
assert A.parse_property_for_buyer(" ") is not None if hasattr(A, "parse_property_for_buyer") else True
assert A.parse_exclusivity_query("דירה בקרית אתא").get("city") == "קרית אתא" if hasattr(A, "parse_exclusivity_query") else True
reject[0] = True; n = len(sent)
assert A.parse_search_query("דירה בקרית ים 3").get("city")
assert len(sent) == n + 2 and "thinking" not in sent[-1] and sent[-1]["max_tokens"] >= 4000, "400 → ניסיון בלי הפרמטר"
A.CLAUDE_MODEL = "claude-other"; A.parse_search_query("דירה"); assert "thinking" not in sent[-1]
print("OK")

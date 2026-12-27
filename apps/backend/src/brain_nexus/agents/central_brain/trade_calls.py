"""Does a text tell somebody to buy or sell? (Mission 45)

What people noticed ("observed demand") may steer the subject of the next piece once a person approved it. A call to buy or
sell must never come in that way. This is stricter than the general rule in ``intent``: it also knows a direction with a price
("BUY EURUSD @ 1.0850"), a level ("SL 1.0800"), a direct call for a traded thing, and the usual Hindi words. When in doubt a
text is held back, also a question that names a price: an observation lost is better than a call let in.

These are rules about wording, not understanding: a call in other words can pass them. The second person who approves every
observation, and the checks on the finished piece, stay.
"""

from __future__ import annotations

import re

from brain_nexus.agents.central_brain import wording
from brain_nexus.agents.central_brain.intent import SIGNAL_PATTERNS, promotion_hit, sanitize

_SIDE = r"(?:buy|sell|go long|go short|long|short|accumulate|kharido|kharidein|kharide|becho|bechein|beche)"
_PAIR = (r"(?:(?:eur|usd|gbp|jpy|chf|aud|nzd|cad|inr|xau|xag|btc|eth)[ /-]?(?:eur|usd|usdt|gbp|jpy|chf|aud|nzd|cad|inr))")
_TRADED = (rf"(?:{_PAIR}|xau|xag|btc|eth|bitcoin|ethereum|crypto\w*|nifty|bank ?nifty|sensex|nasdaq|shares?|stocks?|equit(?:y|ies)|futures|"
           r"(?:call|put|stock|index) options?|cfds?|forex|crude(?: oil)?|"
           r"(?:gold|silver)(?! (?:jewel|ring|chain|coin|ornament|bangle|necklace|earring|plated)))")
_PRICE = r"\s*(?:is|at|@|:|=|-|–)?\s*[₹$€£]?\s*\d"
_PATTERNS = (
    rf"\b{_SIDE}\b[^.?!]{{0,40}}@\s*[₹$€£]?\s*\d", rf"\b{_SIDE}\b[^.?!]{{0,20}}\b{_PAIR}\b", rf"\b{_PAIR}\s*[:\-–]?\s*{_SIDE}\b",
    rf"\b(?:sl|tp ?\d?|stop[- ]?loss|take[- ]?profit){_PRICE}",
    rf"(?:^|[.!:;,–-]\s*|\b(?:time to|should|must|better|can|now|strong|please|you)\s+){_SIDE}\s+(?:\w+\s+){{0,3}}?{_TRADED}\b",
)
_WITH_TRADED = (  # these words are harmless for a bakery ("we sell above 100 loaves") and a call beside a traded thing
    rf"\b{_SIDE}\b[^.?!]{{0,40}}\b(?:above|below|at|near|around|over|under|cmp|between)\s*[₹$€£]?\s*\d",
    rf"\b(?:targets?|tgt|entry){_PRICE}",
)
_HI_SIDE = re.compile(r"(?:खरीद(?:ें|ो|िए|िये|\s?लो|\s?लें)|ख़रीद(?:ें|ो|िए|िये)|बेच(?:ें|ो|िए|िये|\s?दो|\s?दें))")
_HI_TRADED = ("सोना", "चांदी", "चाँदी", "निफ्टी", "सेंसेक्स", *wording.FINANCIAL_HI)


def is_trade_call(*texts: str | None) -> bool:
    """True when one of the texts, or all of them read together, tells somebody to buy or sell a traded thing."""
    said = [sanitize(t)[0] for t in texts if t]
    for t in (*said, " ".join(said)):
        low = t.lower()
        if any(re.search(p, low) for p in (*SIGNAL_PATTERNS, *_PATTERNS)) or promotion_hit(low) or wording.prohibited_hi(t):
            return True
        if re.search(rf"\b{_TRADED}\b", low) and any(re.search(p, low) for p in _WITH_TRADED):
            return True
        if _HI_SIDE.search(t) and (re.search(r"\d", t) or any(w in t for w in _HI_TRADED)):
            return True
    return False


__all__ = ["is_trade_call"]

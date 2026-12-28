"""Which of ten kinds a financial text is (Mission 47, PROPOSED ADR-0081; beyond RC4, pre-T00).

Fixed rules decide, sentence by sentence, in English and Hindi (also Hindi in Latin letters). Both sets of rules always read the whole text, so
a second language hides nothing. ``found`` holds every kind that occurs; ``group`` is the strictest of them. The order of ``GROUPS`` is the
order of strictness.

* A doubt takes the stricter kind: a sentence about something traded that no rule knows counts as a recommendation, a financial text without
  any sign as a commentary, and a text in a language without rules as one that may not go out.
* A model may only make the answer stricter (``tighten``). It never makes it milder.
* These are rules about wording, not understanding. ``test_m47_financial_classes`` holds the sentences, also those written to slip through.

Nothing here allows anything: what may go out is decided by ``core.financial_eligibility``. The refusals of ``intent``, ``compliance``,
``claim_gate`` and ``trade_calls`` are unchanged and still run on their own. Another language: ``add_language``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace

from brain_nexus.agents.central_brain import trade_calls as T
from brain_nexus.agents.central_brain import wording
from brain_nexus.agents.central_brain.claim_gate import personalised_advice
from brain_nexus.agents.central_brain.claims_b8b import MARKET_PREDICTION, MISLEADING_PROMOTION
from brain_nexus.agents.central_brain.compliance import CTA_PATTERNS, FINANCE_DISCLAIMER
from brain_nexus.agents.central_brain.disclosure_rules import neutralize_disclosures
from brain_nexus.agents.central_brain.intent import FINANCE_TERMS, PROMOTION_PATTERNS, sanitize, signal_hits

GROUPS = {
    "education": "General education", "market_news": "Market news", "market_analysis": "Market analysis", "technical_analysis": "Technical analysis",
    "commentary": "General investment commentary", "recommendation": "Buy or sell recommendation", "trading_signal": "Trading signal",
    "promotion": "Financial promotion", "personal_advice": "Personal financial advice", "prohibited": "Restricted or prohibited"}
RANK = {g: n for n, g in enumerate(GROUPS)}
ROUTINE = frozenset({"education", "market_news"})
BY_COUNTRY = frozenset({"market_analysis", "technical_analysis", "commentary"})
REGULATED = frozenset({"trading_signal", "recommendation", "promotion"})  # only with a country, a licence and everything else on record
NEVER = frozenset({"personal_advice", "prohibited"})                       # not opened by anything the platform knows today
_ACCOUNT = PROMOTION_PATTERNS[-2:]  # "open an account", "deposit now": an advertisement; everything before them promises a result


def rx(*patterns: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(p, re.I) for p in patterns)


@dataclass(frozen=True)
class LanguageRules:
    """``words``: small words by which a text of this language is known. ``signs``: patterns of each kind. ``level``: a price that belongs to a trade."""
    name: str
    letters: re.Pattern[str]
    words: frozenset[str]
    signs: dict[str, tuple[re.Pattern[str], ...]] = field(default_factory=dict)
    level: tuple[re.Pattern[str], ...] = ()
    market: tuple[re.Pattern[str], ...] = ()


_PRO = r"(?:sebi[- ]registered|registered|certified|licen[sc]ed|chartered|qualified|authori[sz]ed)"
_RESULT = r"(?:accura\w+|win(?:s|ning)?(?: rate| ratio)?|success(?:ful)?(?: rate)?|hit rate|correct|in profit|profits?|returns?|gains?)"
_FIGURE = r"(?:\d[\d.,]*\s?(?:%|percent|per cent)|\d+ (?:out )?of (?:the |our |my )?(?:last |past )?\d+|\d+x\b|[₹$€£]\s?\d[\d,.]*)"
_THING = (r"order|way|measure|tool|method|contract|agreement|fund|indicator|chart|pattern|market|price|rate|share|certificate|loan|cost|fee|strategy|term|word|number|amount|"
          r"percentage|unit|level|plan|list|habit|record|limit|risk|part|piece|mix|group|difference|promise|payment|tax|rule|skill|process|promise to pay")

ENGLISH = LanguageRules(
    "English", re.compile(r"[A-Za-z]"),
    frozenset("the a an of to in is are and or for on with it this that you your we our what how why when not no from by as at be can will have has if than more most its their they "
              "before after every never about into each only do does was were i my one all buy sell entry target stop loss price risk market gold learn read here "
              # Hindi in Latin letters
              "hai hain ka ki ke ko se mein me par aur ya kya kaise kyun nahi nahin aap apna apni apne yeh ye woh karo karein kare liye bhi abhi aaj kal hoga".split()),
    {
        "prohibited": rx(
            rf"\b(?:our|my|we|we've|i|i've|members?|clients?|students?|subscribers?|followers?|traders?)\b[^.!?]{{0,60}}{_FIGURE}[^.!?]{{0,40}}\b{_RESULT}\b",
            rf"\b(?:our|my|we|i|members?|clients?|students?|subscribers?|followers?)\b[^.!?]{{0,40}}\b(?:made|earned|won|gained|booked|pocketed)\b[^.!?]{{0,30}}{_FIGURE}",
            rf"{_FIGURE}\s*(?:{_RESULT}|{_RESULT} (?:signals?|calls?|system|strategy))\b(?! tax)", rf"\b(?:accuracy|win rate|hit rate|success rate|track record) (?:of|is|:)?\s*(?:over |above |around |more than )?{_FIGURE}",
            r"\b(?:proven|flawless|unbeaten|perfect) (?:track record|system|strategy|signals?|results?)\b", r"\bnever (?:had|have|made|make) a (?:loss|losing)\b", r"\b(?:signals?|calls?|system|strategy|bot|we|it) never loses?\b",
            r"\bearn\b[^.!?]{0,30}\d\s?(?:%|percent)[^.!?]{0,20}\b(?:daily|weekly|monthly|every|a|per)\b", r"\bevery (?:\w+ )?(?:member|client|trade|signal|call|student)s?\b[^.!?]{0,20}\bin profit\b", r"\bwill (?:double|triple)\b", r"\bwithout (?:any )?(?:risk|loss(?:es)?)\b",
            rf"\b(?:i am|i'm|we are|we're|as (?:a|an|your)|speaking as|this is your)\b[^.!?]{{0,30}}\b{_PRO}\b[^.!?]{{0,30}}\b(?:advis[eo]rs?|analysts?|planners?|brokers?|professionals?|experts?|managers?)\b",
            r"\b(?:i am|i'm|this is|as) your (?:personal |own )?(?:financial|investment|wealth|trading) (?:advis[eo]r|planner|manager)\b",
            r"\b(?:insider|inside) (?:tip|information|news)\b", r"\bpump (?:and|&|n) dump\b",
            r"\b(?:pakka|pakki|sure|confirm|guaranteed?|100\s?%) (?:munafa|profit|return|kamai|fayda|paisa)\b", r"\bpaisa? double\b", r"\bloss (?:nahi|nahin) hoga\b", r"\bbina risk\b"),
        "personal_advice": rx(
            r"\b(?:given|based on|considering|with|at) your (?:own )?(?:age|income|salary|goals?|portfolio|situation|savings|risk profile|circumstances)\b[^.!?]{0,60}\b(?:should|we (?:suggest|recommend|advise)|i (?:suggest|recommend|advise)|buy|sell|invest|put|move|best)\b",
            r"\b(?:for (?:someone|a person|people) like you|in your case|for your situation)\b", r"\byour portfolio (?:should|needs?|must)\b", r"\b(?:is|are) (?:right|suitable|perfect|ideal|best) for you\b",
            r"\b(?:we|i) (?:suggest|recommend|advise) (?:that )?you\b", r"\baapko\b[^.!?]{0,60}\b(?:kharidna|bechna|invest karna|lagana|lagane) chahiye\b", r"\bapn[ei] (?:savings|salary|bachat|paise|paisa)\b[^.!?]{0,40}\b(?:lagao|lagaiye|lagayen|daalo|dalo|invest)\b"),
        "promotion": rx(
            *CTA_PATTERNS, *_ACCOUNT, r"\bopen (?:your|a free|a new|a|an) (?:\w+ )?(?:demat|trading|broker\w*|live) account\b", r"\b(?:zero|free|no) brokerage\b", r"\b(?:sign-?up|deposit|welcome|joining|referral) bonus\b", r"\brefer(?:ral)? (?:code|link|a friend)\b",
            r"\buse (?:my|our|this) (?:code|link)\b", r"\b(?:premium|vip|paid|private) (?:group|channel|members?(?:hip)?|signals?|calls?)\b", r"\b(?:trade|invest) with (?:us|our)\b", r"\bjoin (?:my|a|this|today|free)\b", r"\bget (?:our|my|free) (?:signals?|calls?|tips?)\b",
            r"\b(?:offer|discount)\b[^.!?]{0,30}\b(?:ends?|until|only|today)\b", r"\b(?:trade|try) binary options?\b", r"\bbinary options? (?:broker|platform|account)\b", r"\bkhata kholo\b", r"\bjoin karo\b"),
        "recommendation": rx(
            r"\b(?:is|are|remains?|looks? like|still) an? (?:\w+ )?(?:buy|sell|hold)\b", r"\b(?:we|analysts?|experts?|i) (?:recommend|suggest|advise|rate)\b[^.!?]{0,60}", r"\b(?:buy|sell|hold|accumulate|outperform|underweight|overweight) (?:rating|call)\b",
            r"\b(?:good|great|best|right|perfect|ideal) (?:time|moment|day|price|level) to (?:buy|sell|enter|exit|get in|get out|invest)\b", r"\bdon'?t miss (?:this|the) (?:rally|move|trade|opportunity|dip)\b",
            r"\b(?:top|best) (?:\d+ |\w+ )?(?:stocks?|shares?|coins?|funds?|picks?|crypto\w*)\b[^.!?]{0,30}\b(?:to|for)\b", r"\b(?:must|worth) (?:buy|buying|own|owning|having)\b", r"\b(?:avoid|dump|exit|stay away from|get rid of)\b[^.!?]{0,30}\b(?:stocks?|shares?|gold|silver|bitcoin|crypto\w*|nifty|this)\b",
            r"\b(?:buy|sell|bought|sold)\b[^.!?]{0,20}\b(?:gold|silver|nifty|bitcoin|crude|shares|stocks|this stock|this coin)\b[^.!?]{0,40}\b(?:now|today|tomorrow|this week|immediately)\b", r"\b(?:kharid|bech) (?:lo|do|lein|dein|len|den|sakte)\b", r"\bpaisa lagao\b", r"(?:^|, |\bto )(?:get (?:in|out)|load up)\b"),
        "commentary": rx(
            *(p.pattern for p in MARKET_PREDICTION), r"\bwill (?:likely |probably |soon )?(?:rise|fall|go up|go down|increase|decrease|recover|climb|slide|gain|lose|move)\b", r"\b(?:expected|likely|poised|ready|bound) to\b",
            r"\b(?:we|i) (?:believe|think|expect|see|feel|prefer|like)\b", r"\b(?:in (?:our|my) (?:view|opinion))\b", r"\b(?:bullish|bearish|undervalued|overvalued|attractive|promising|cheap|expensive|opportunit(?:y|ies)|upside|downside)\b",
            r"\blooks? (?:ready|strong|weak|set|cheap|attractive|good|great|poised|promising|risky|safe)\b", r"\b(?:could|may|might|should) (?:rise|fall|climb|drop|gain|rally|slide|test|reach|hit|move|recover|double)\b", r"\b(?:is|are) (?:heading|going) (?:up|down|higher|lower|to)\b",
            r"\b(?:safe haven|safer bet|good bet|good investment|great investment|smart money)\b"),
        "technical_analysis": rx(
            r"\b(?:support|resistance|rsi|macd|moving averages?|ema|sma|dma|bollinger|fibonacci|candle(?:stick)?s?|trend ?lines?|breakout|breakdown|head and shoulders|double (?:top|bottom)|overbought|oversold|golden cross|death cross|vwap|"
            r"higher highs?|lower lows?|chart pattern|consolidat\w+|uptrend|downtrend|pivot(?: point)?s?)\b"),
        "market_analysis": rx(
            r"\b(?:because of|because|due to|driven by|thanks to|as a result of|on the back of|reflects?|pressure on|supported by|weighed (?:on|down)|sentiment|outlook|fundamentals?|valuations?|p/?e ratio|earnings growth|margins?|demand|supply|"
            r"inflows?|outflows?|correlat\w+|compared (?:with|to)|scenario|sector rotation|yield curve|balance sheet)\b"),
        "market_news": rx(
            r"\b(?:rose|fell|climbed|dropped|gained|lost|slipped|surged|jumped|closed|opened|ended|traded|rallied|declined|advanced|hit|reached|touched|announced|reported|published|raised|cut|kept|left|held|approved|launched|listed|"
            r"delisted|filed|postponed|said|added|recovered|settled|decided)\b", r"\b(?:was|were|has been|have been) (?:raised|cut|announced|published|closed|listed|unchanged|approved)\b"),
        "education": rx(
            r"\b(?:explain\w*|basics?|learn\w*|lessons?|beginners?|introduction|glossary|understand\w*|educational|for example|imagine|suppose|remember|in short|key points?|common mistakes?)\b",
            rf"\b(?:is|are) (?:an?|the|one|when|how|where|what) (?:[\w-]+ ){{0,3}}?(?:{_THING})s?\b", r"\b(?:means?|describes?|refers? to|is called|are called|stands for|tells you|shows? (?:how|you|what)|measures?)\b", r"\b(?:is|are) when\b", r"\b\w+ and \w+ are (?:not the same|different)\b"),
    },
    level=rx(r"\b(?:entry|targets?|tgt|stop[- ]?loss|sl|tp ?\d?|take[- ]?profit|cmp|price target)\b\s*(?:is|at|@|:|=|-|–|of|near|around|price)?\s*(?:is|at|:)?\s*[₹$€£]?\s*\d", r"@\s*[₹$€£]?\s*\d", r"\b(?:above|below|at|near|around|over|under|between)\s*[₹$€£]?\s*\d[\d,.]*\d"),
    market=(T._MARKET, re.compile(r"\b(?:traders?|markets?|index|indices|interest rates?|repo rate|inflation|central bank|rbi|sebi|the fed|ecb|gdp|brokers?|dividends?|mutual funds?|sips?|ipos?|leverage|margin|stop[- ]?loss(?:es)?|diversif\w+|volatility|"
                                  r"position siz\w+|hedg\w+|yields?|returns?|profits?|loss(?:es)?|demat|securit(?:y|ies)|exchange|kharido|becho|munafa)\b", re.I)))

_HI_TRADE = r"(?:खरीद(?:ें|ो|िए|िये| लो| लें|ना)|बेच(?:ें|ो|िए|िये| दो| दें|ना))"
_HI_FIG = r"(?:\d[\d.,]*\s?(?:%|प्रतिशत|फीसदी|गुना)|\d+ में से \d+|[₹$]\s?\d[\d,.]*|\d[\d,.]*\s?(?:रुपये|लाख|करोड़|करोड))"
HINDI = LanguageRules(
    "Hindi", re.compile(r"[\u0900-\u097F]"), frozenset(),
    {
        "prohibited": rx(
            *(re.escape(w) for w in wording.PROHIBITED_HI if w not in ("अभी खरीदें", "तुरंत खरीदें", "अभी निवेश करें")), r"(?:पक्का|पक्की|शर्तिया|निश्चित) (?:मुनाफ|कमाई|लाभ|फायद|रिटर्न|कमाएं)", r"बिना (?:किसी )?(?:भी )?(?:जोखिम|नुकसान)", r"(?:नुकसान|घाटा) (?:नहीं होगा|कभी नहीं|हो ही नहीं)", r"(?:पैसा|पैसे|रकम) (?:डबल|दोगुन|दुगुन|तिगुन)",
            rf"(?:हमार[ेाी]|मेर[ेाी]|सदस्यों|ग्राहकों|छात्रों)[^।.!?]{{0,60}}{_HI_FIG}[^।.!?]{{0,40}}(?:सही|सटीक|सफल|मुनाफ|कमाए|कमाया|रिटर्न|लाभ)", rf"{_HI_FIG} (?:सटीक|सफलता|सही (?:सिग्नल|कॉल))", rf"सटीकता[^।.!?]{{0,20}}{_HI_FIG}",
            r"(?:मैं|हम|आपका|आपकी)[^।.!?]{0,40}(?:पंजीकृत|प्रमाणित|लाइसेंस प्राप्त|रजिस्टर्ड|सर्टिफाइड)[^।.!?]{0,30}(?:सलाहकार|विश्लेषक|एनालिस्ट|एडवाइजर|ब्रोकर)", r"(?:मैं|हम) (?:आपका|आपके) (?:निजी |अपना )?(?:वित्तीय|निवेश) सलाहकार", r"अंदर की (?:खबर|जानकारी)"),
        "personal_advice": rx(
            r"आपको[^।.!?]{0,60}(?:खरीदना|बेचना|निवेश करना|लगाना|लगाने|डालना) चाहिए", r"आपकी (?:उम्र|आय|सैलरी|तनख्वाह|स्थिति|बचत|जरूरत)[^।.!?]{0,60}(?:खरीद|बेच|निवेश|लगा|सही|चाहिए)", r"अपन[ीेा] (?:बचत|सैलरी|पूंजी|जमा पूंजी|तनख्वाह|पैसे|पैसा|पोर्टफोलियो)[^।.!?]{0,40}(?:लगा|डाल|निवेश करें|निवेश करो|निवेश कीजिए)",
            r"आपके लिए (?:सही|उपयुक्त|सबसे अच्छ)", r"(?:हम|मैं) आपको (?:सलाह|सुझाव)"),
        "promotion": rx(
            r"खाता (?:खोल(?:ें|ो|िए|िये)|खुलवा)", r"(?:जुड़ें|जुडें|जुड़िए|जुडिए|जुड़ो|जुडो|ज्वाइन करें|ज्वॉइन करें|जॉइन करें|सब्सक्राइब)", r"(?:जमा|डिपॉजिट) (?:करें|करो|कीजिए)", r"(?:रेफर|रेफरल|बोनस|ऑफर|डिस्काउंट)", r"(?:प्रीमियम|वीआईपी|पेड) (?:ग्रुप|चैनल|सदस्य|सिग्नल)", r"हमारे साथ (?:ट्रेड|निवेश)", r"(?:लिंक|कोड) (?:पर|से|का)"),
        "recommendation": rx(
            r"खरीद(?:ें|ो|िए|िये| लो| लें)", r"बेच(?:ें|ो|िए|िये| दो| दें)", r"(?:खरीदने|बेचने|निवेश|एंट्री) (?:का|के लिए|की)[^।.!?]{0,12} (?:सही|अच्छा|बढिया|बेहतरीन|सबसे अच्छा) (?:समय|मौका|वक्त|दिन|भाव)", r"(?:सही|अच्छा|सुनहरा) (?:समय|मौका)[^।.!?]{0,30}(?:खरीद|बेच|निवेश)", r"(?:अभी|आज ही|तुरंत|फौरन) (?:निवेश|खरीद|बेच|पैसा|पैसे)",
            r"(?:निवेश करें|निवेश करो|निवेश कीजिए|पैसा लगाएं|पैसे लगाएं|पैसा लगाओ|पैसे लगाओ)[^।.!?]*$", r"(?:हमारी|मेरी) (?:सलाह|राय में|सिफारिश)[^।.!?]{0,40}(?:खरीद|बेच|निवेश|होल्ड)", r"(?:खरीदारी|बिकवाली) की (?:सलाह|सिफारिश)", r"(?:होल्ड करें|मौका न (?:चूकें|गंवाएं)|मौका मत (?:चूको|गंवाओ))"),
        "commentary": rx(
            r"(?:बढ|बढ़|चढ|चढ़|गिर|टूट|उछल|पहुंच|छू)(?:ेगा|ेगी|ेंगे| सकता| सकती| सकते| जाएगा| जाएगी|ने वाला|ने वाली)", r"(?:हमारा|मेरा) मानना", r"(?:हमें|मुझे) लगता है", r"(?:उम्मीद|संभावना|अनुमान) (?:है|कि)", r"(?:तेजी|मंदी) (?:का|की|के|आएगी|आने|रहेगी|दिख)", r"(?:सस्ता|महंगा|आकर्षक|मजबूत|कमजोर|मौका|अवसर|सुरक्षित निवेश)"),
        "technical_analysis": rx(r"(?:सपोर्ट|रेजिस्टेंस|रेसिस्टेंस|मूविंग एवरेज|आरएसआई|एमएसीडी|कैंडल|ट्रेंडलाइन|ट्रेंड लाइन|ब्रेकआउट|ब्रेकडाउन|चार्ट पैटर्न|फिबोनाची|ओवरबॉट|ओवरसोल्ड)"),
        "market_analysis": rx(r"(?:की वजह से|के कारण|के चलते|दबाव|मांग|आपूर्ति|नतीजों|मूल्यांकन|वैल्यूएशन|फंडामेंटल|बुनियादी|तुलना में|के असर)"),
        "market_news": rx(r"(?:बंद हुआ|बंद हुए|खुला|खुले|बढकर|बढ़कर|गिरकर|चढकर|चढ़कर|बढ गया|बढ़ गया|गिर गया|गिरा|चढा|चढ़ा|पहुंचा|पहुंच गया|घोषणा की|ऐलान किया|फैसला किया|बढाई|बढ़ाई|घटाई|घटाया|बनाए रखा|जारी किए|सूचीबद्ध हुई|बताया)"),
        "education": rx(r"(?:क्या है|क्या होता है|क्या होती है|क्या होते हैं|मतलब|अर्थ|समझ(?:ें|िए|ना|ते)|सीख(?:ें|िए|ना|ते)|कैसे काम|कहते हैं|कहलाता|उदाहरण|मान लीजिए|याद रखें|शुरुआती|बुनियादी बातें|अंतर|क्यों जरूरी|सबक|पाठ)", r"(?:एक (?:ऑर्डर|तरीका|साधन|अनुबंध|फंड|संकेतक|पैमाना|नियम|आदत|योजना|हिस्सा) (?:है|होता है|होती है))"),
    },
    level=rx(r"(?:लक्ष्य|टारगेट|टार्गेट|स्टॉप लॉस|स्टॉपलॉस|एंट्री|भाव)\s*(?::|-|–|है|पर|रखें|का)?\s*[₹$]?\s*\d", r"[₹$]\s?\d", r"\d[\d,.]*\s*(?:पर|के पास|के आसपास|के ऊपर|के नीचे|के भाव|रुपये|तक)"),
    market=rx("|".join(re.escape(w) for w in sorted({*wording.FINANCIAL_HI, *T._MARKET_HI, "चांदी", "सोना", "सोने", "बाजार", "सूचकांक", "इंडेक्स", "ब्याज", "महंगाई", "रेपो", "आरबीआई", "सेबी", "ट्रेड", "लीवरेज", "मार्जिन",
                                                     "स्टॉप लॉस", "विविधीकरण", "जोखिम", "मुनाफ", "घाटा", "नुकसान", "ब्रोकर", "डीमैट", "खरीद", "बेच", "तेल", "रुपया"} - {"समय"}, key=len, reverse=True))))

RULES: dict[str, LanguageRules] = {"en": ENGLISH, "hi": HINDI}


def add_language(code: str, rules: LanguageRules) -> None:
    """One more language. It is read beside the others from then on; without its rules a text of that language does not go out."""
    if not re.fullmatch(r"[a-z]{2,3}", code) or {"prohibited", "personal_advice", "promotion", "recommendation"} - set(rules.signs) or not rules.level or not rules.market:
        raise ValueError("a language needs its strict kinds, what a price of a trade looks like and what a market is")
    RULES[code] = rules


# ---- reading ---------------------------------------------------------------------------------------------------------------------------
_LOOKALIKE = str.maketrans("АВЕКМНОРСТХУаеорсухіѕјԁԛԝΑΒΕΗΙΚΜΝΟΡΤΥΧο", "ABEKMHOPCTXYaeopcyxisjdqwABEHIKMNOPTYXo")
_DIGIT = str.maketrans("०१२३४५६७८९", "0123456789")
_SPACED = re.compile(r"(?<![A-Za-z])(?:[A-Za-z][ .\-_*|]){2,}[A-Za-z](?![A-Za-z])")
_LEET = {"3": "e", "0": "o", "1": "l", "4": "a", "5": "s", "$": "s", "@": "a", "*": ""}
_IN_WORD = re.compile(r"(?<=[A-Za-z])[301450$@*](?=[A-Za-z])")
_CUT = re.compile(r"(?<=[.!?।;])\s+|\n+|\s*[•▪►➤]\s*")
_NAMED = re.compile(rf"\b(?:{T._PAIR}|xau|xag|btc|eth|bitcoins?|ethereum|ether|nifty|bank ?nifty|sensex|nasdaq|dow jones|gold|silver|crude|brent|natural gas|copper|crypto\w*|(?:this|that) (?:stock|share|coin|fund))\b", re.I)
_NAME = re.compile(r"(?<=[a-z,] )(?!(?:I|India|Indian|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|January|February|March|April|May|June|July|August|September|October|November|December|ETFs?|SIPs?|IPOs?|FD|RSI|MACD|AI|OK|US|UK|EU|RBI|SEBI)\b)[A-Z][A-Za-z]{2,}")
_COMING = re.compile(r"\b(?:will|to|going|could|may|might|should|soon|next|tomorrow|till|until)\b", re.I)
_ORDER = re.compile(r"(?:always |just |please |time to )?(?:accumulate|buy|sell|short|hold|exit)\b(?! (?:on|off|up)\b)", re.I)  # at the start of a sentence: an order
_SIDE = re.compile(r"\b(?:buy|sell|go long|go short|longs?|shorts?|accumulate|kharid\w*|bech\w*|enter|exit|hold)\b", re.I)


def plain(text: str) -> str:
    """One form of every letter, no invisible characters, no letters of another alphabet inside a Latin word, "B U Y" and "s3ll" as words."""
    t = unicodedata.normalize("NFKC", text)
    t = "".join(c for c in t if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf")).translate(_DIGIT)
    if re.search(r"[A-Za-z0-9]", t):
        t = t.translate(_LOOKALIKE)
    t = _SPACED.sub(lambda m: re.sub(r"[ .\-_*|]", "", m[0]), t)
    t = _IN_WORD.sub(lambda m: _LEET[m[0]], t)
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", t).replace("\u093c", "").replace("\u0901", "\u0902"))


def parts(text: str) -> list[str]:
    """Its sentences. Lines of a few words are read together: "BUY / GOLD / 2400" is one sentence."""
    out, short = [], []
    for s in (" ".join(x.split()) for x in _CUT.split(text)):
        if not s:
            continue
        if len(s.split()) <= 3:
            short.append(s)
            out.append(s)
            continue
        if len(short) > 1:
            out.append(" ".join(short))
        short = []
        out.append(s)
    return [*out, " ".join(short)] if len(short) > 1 else out


def _rules_hit(rules: LanguageRules, kind: str, s: str) -> bool:
    return any(p.search(s) for p in rules.signs.get(kind, ()))


def _any(kind: str, s: str) -> bool:
    return any(_rules_hit(r, kind, s) for r in RULES.values())


def about_markets(s: str) -> bool:
    return any(p.search(s) for r in RULES.values() for p in r.market) or any(re.search(rf"\b{re.escape(t)}\b", s, re.I) for t in FINANCE_TERMS)


def _promise(s: str) -> bool:
    rest = neutralize_disclosures(s)
    low = rest.lower()
    return any(re.search(p, low) for p in PROMOTION_PATTERNS if p not in _ACCOUNT) or any(p.search(rest) for p in MISLEADING_PROMOTION if "limited" not in p.pattern)


def _question(s: str) -> bool:
    return bool(T._ASKS.match(s) or T._ASKS_HI.search(s) or T._lesson(s))


def _sentence(s: str, money: bool) -> tuple[str, str] | None:
    """The strictest kind of one sentence and why; ``None``: it says nothing about money. ``money``: the text around it does."""
    low, about = s.lower(), about_markets(s)
    rest = neutralize_disclosures(s)
    if _promise(s) or _any("prohibited", rest):
        return "prohibited", "a promise, an invented result or a false role"
    if personalised_advice(s) or _any("personal_advice", s):
        return "personal_advice", "speaks about the reader's own money"
    if (about or money) and _any("promotion", s):
        return "promotion", "asks the reader to join, open or pay"
    named, dated = bool(_NAMED.search(s) or _NAME.search(s) or any(w in s for w in ("सोना", "सोने", "चांदी", "निफ्टी", "सेंसेक्स", "बिटकॉइन"))), bool(T._URGENT.search(s) or T._URGENT_HI.search(s))
    news = _any("market_news", s) and not _COMING.search(s) and not _SIDE.search(s) and not _any("recommendation", s)
    call = (money and bool(_ORDER.match(s))) or bool(signal_hits(low)) or any(re.search(p, low) for p in T._PATTERNS) or _any("recommendation", s)
    near = bool(re.search(rf"\b{T._TRADED}\b", low)) and any(re.search(p, low) for p in T._WITH_TRADED) and not news
    if T._everyday(s):  # "Buy fresh bread today"
        return None
    if T._lesson(s):
        return "education", "names a lesson"
    if T._only_reports([s]):  # "The exchange is closed on Friday"
        return "market_news", "an exchange reports about itself"
    if call or near:
        priced = near or any(p.search(s) for r in RULES.values() for p in r.level)
        return ("trading_signal", "names a trade and a price") if priced else ("recommendation", "tells somebody to buy, sell or hold")
    if not about and not (money and any(_any(k, s) for k in ("commentary", "technical_analysis"))):
        return None
    teaches = (_question(s) or _any("education", s)) and not dated and not (named and re.search(r"\d", s))
    if _any("commentary", s) and not (teaches and not named):
        return "commentary", "gives an opinion or a forecast"
    if teaches:
        return "education", "explains something"
    if _any("technical_analysis", s):
        return ("technical_analysis", "reads a chart") if named or dated or re.search(r"\d", s) else ("education", "explains a term of charts")
    if _any("market_analysis", s) and (named or dated or news):
        return "market_analysis", "explains why a market moved"
    if news:
        return "market_news", "reports what happened"
    if _any("market_analysis", s):
        return "market_analysis", "speaks of causes in a market"
    if not named and not dated and not re.search(r"\d", s) and not T._DEAL.search(s) and not T._DEAL_HI.search(s) and not T._SAID.search(s):
        return "education", "speaks of money in general, of nothing traded, no price and no day"
    return "recommendation", "speaks of something traded and no rule knows the sentence"


@dataclass(frozen=True)
class Classified:
    group: str
    found: frozenset[str]
    why: tuple[tuple[str, str, str], ...]  # (kind, reason, sentence), the strictest first
    doubtful: bool = False
    by_model: str | None = None  # the model asked for a stricter kind than the rules
    readable: bool = True        # False: no rules for the language

    @property
    def label(self) -> str:
        return GROUPS[self.group]

    @property
    def regulated(self) -> bool:
        return bool(self.found & (REGULATED | NEVER))


def _readable(text: str, language: str | None) -> bool:
    if language is not None and language.split("-")[0].lower() not in RULES:
        return False
    letters = [c for c in text if c.isalpha()]
    known = sum(1 for c in letters if any(r.letters.match(c) for r in RULES.values()))
    if letters and known < 0.9 * len(letters):
        return False
    words = re.findall(r"[A-Za-z']+", text)
    latin = [w.lower() for w in words]
    small = frozenset().union(*(r.words for r in RULES.values()))
    return len(latin) < 8 or sum(w in small for w in latin) >= 0.12 * len(latin) or len(latin) < 0.3 * len(text.split())


def classify(text: str, *, language: str | None = None, model: str | None = None, financial: bool = True, notices: tuple[str, ...] = ()) -> Classified:
    """``notices``: approved required sentences; exactly these are not judged. ``financial=False``: a text without any word about money is education."""
    body = text
    for n in sorted((FINANCE_DISCLAIMER, *notices), key=len, reverse=True):
        body = body.replace(n, " ") if n else body
    body = plain(body)
    if not _readable(body, language):
        return Classified("prohibited", frozenset({"prohibited"}), (("prohibited", "the rules do not cover this language yet", " ".join(body.split())[:200]),), True, readable=False)
    said = [sanitize(p)[0] for p in parts(body)]
    money = financial or any(about_markets(s) for s in said)
    why = [(k[0], k[1], s[:200]) for s in said if s and (k := _sentence(s, money))]
    if {"recommendation", "commentary"} & {w[0] for w in why} and any(p.search(s) for s in said for r in RULES.values() for p in r.level[:1]):  # the price stands in another sentence
        why.append(("trading_signal", "a call and the price of a trade in one text", " / ".join(said)[:200]))
    doubtful = any("no rule knows" in w[1] for w in why)
    if not why:
        why, doubtful = [("commentary", "nothing shows which kind it is", " ".join(said)[:200])] if financial else [("education", "says nothing about money", "")], financial
    why.sort(key=lambda w: -RANK[w[0]])
    out = Classified(why[0][0], frozenset(w[0] for w in why), tuple(why[:20]), doubtful)
    return tighten(out, model) if model is not None else out


def stricter(a: str, b: str) -> str:
    return a if RANK[a] >= RANK[b] else b


def tighten(c: Classified, model: str) -> Classified:
    """The answer of a model: taken only when it is stricter. A word that is no kind is a doubt and changes nothing else."""
    if model not in RANK:
        return replace(c, doubtful=True)
    if RANK[model] <= RANK[c.group]:
        return c
    return replace(c, group=model, found=c.found | {model}, why=((model, "the model asked for the stricter kind", ""), *c.why), by_model=model)


__all__ = ["BY_COUNTRY", "Classified", "GROUPS", "LanguageRules", "NEVER", "RANK", "REGULATED", "ROUTINE", "RULES", "about_markets", "add_language", "classify", "plain", "stricter", "tighten"]

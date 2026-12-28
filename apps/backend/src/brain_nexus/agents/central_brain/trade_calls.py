"""Does a text tell somebody to buy or sell? (Mission 45)

What people noticed ("observed demand") may steer the subject of the next piece once a person approved it. A call to buy or
sell must never come in that way. This is stricter than the general rule in ``intent``: it also knows a direction with a price
("BUY EURUSD @ 1.0850"), a level ("SL 1.0800"), a direct call for a traded thing, and the usual Hindi words. When in doubt a
text is held back, also a question that names a price: an observation lost is better than a call let in.

A sentence that speaks of a traded thing, or of buying and selling at all, is refused by default. It may stay only

* as a plain question or as words about a learner ("What is a stop-loss", "Leverage confuses beginners"), without a price and
  without "now" or "today";
* when **every** word of it is on a closed list of everyday words and one names everyday goods ("Buy fresh bread today"). One
  word that is not on the list, for example the name of a company, and it is refused;
* when it is a plain report of an exchange about its opening times, holidays or rules ("The exchange is closed on Friday"). That is a
  closed list too, and only a second report or where it was read may stand beside it.

"Long" or "short" straight before a thing nobody trades (a queue, a walk, an appointment) counts as ordinary too. None of this
is taken out when a text beside it speaks of trading.

These are rules about wording, not understanding. ``test_m45_trade_calls`` holds the lists and both error rates: ordinary
sentences are still refused now and then (say it in other words), and about half of the calls written after the last correction,
without a word about buying or a known market, still pass. That is why a second person approves every observation and
why the finished piece is checked again.
"""

from __future__ import annotations

import re

from brain_nexus.agents.central_brain import wording
from brain_nexus.agents.central_brain.intent import SIGNAL_PATTERNS, promotion_hit, sanitize

_SENTENCE = re.compile(r"(?<=[.!?;।\n])\s+")
_SIDE = r"(?:buy|sell|go long|go short|long|short|accumulate|kharido|kharidein|kharide|becho|bechein|beche)"
_PAIR = (r"(?:(?:eur|usd|gbp|jpy|chf|aud|nzd|cad|inr|xau|xag|btc|eth)[ /-]?(?:eur|usd|usdt|gbp|jpy|chf|aud|nzd|cad|inr))")
_TRADED = (rf"(?:{_PAIR}|xau|xag|btc|eth|bitcoin|ethereum|crypto\w*|nifty|bank ?nifty|sensex|nasdaq|shares?|stocks?|equit(?:y|ies)|futures|"
           r"(?:call|put|stock|index) options?|cfds?|forex|crude(?: oil)?|"
           r"(?:gold|silver)(?! (?:jewel|ring|chain|coin|ornament|bangle|necklace|earring|plated)))")
_DO = r"load up|stock up|get in(?:to)?|enter|exit|add|hold|dump|grab|pick up|go in|invest|book|ride|short|cash out|take a position"
_PRICE = r"\s*(?:is|at|@|:|=|-|–)?\s*[₹$€£]?\s*\d"
_PATTERNS = (
    rf"\b{_SIDE}\b[^.?!]{{0,40}}@\s*[₹$€£]?\s*\d", rf"\b{_SIDE}\b[^.?!]{{0,20}}\b{_PAIR}\b", rf"\b{_PAIR}\s*[:\-–]?\s*{_SIDE}\b",
    rf"\b(?:sl|tp ?\d?|stop[- ]?loss|take[- ]?profit){_PRICE}",
    r"\bstrong (?:buy|sell)\b", rf"\b{_TRADED}\s*[:\-–]?\s*{_SIDE}\s+(?:\w+\s+)?\d",
    r"\b(?:kharido|kharidein|kharide|kharid lo|becho|bechein|bech do)\b",
    # doing something else than "buy" with a traded thing, said as an instruction
    rf"(?:^|[.!:;,–-]\s*|\b(?:time to|should|must|better|now|please)\s+)(?:{_DO})\b[^.?!]{{0,30}}\b(?:{_TRADED}|earnings)\b",
    rf"(?:^|[.!:;,–-]\s*)(?:{_DO})\b[^.?!]{{0,30}}\bat\s*[₹$€£]?\s*(?:2[5-9]|[3-9]\d|\d{{3,}})\b(?!\s*(?:%|percent|degrees|seconds|minutes|steps|bpm|kg))",
    r"\b(?:invest|dump|cash out)\b[^.?!]{0,30}\b(?:now|today|immediately|before)\b", r"\b(?:invest|buy)\b[^.?!]{0,30}\b(?:doubles?|triples?|moons?|explodes?|takes off)\b",
    r"\b(?:stock|share|market|forex|crypto|option|intraday|gold|trading)s? (?:tips?|calls?|picks?|signals?|alerts?)\b", r"\b\d+\s*(?:ce|pe)\b",
    r"\bentry\s*[:@]?\s*\d[^?!]{0,40}\btargets?\b", rf"\b{_SIDE}\s+(?:the\s+)?(?:euro|dollar|pound|yen|franc|rupee)s?\b(?!\s+(?:store|shop))",
    r"\b(?:buy|sell) the (?:dip|rally|breakout|news)\b", r"\b(?:to the moon|multibagger|sure profit|easy money)\b",
    rf"(?:^|[.!:;,–-]\s*|\b(?:time to|should|must|better|can|now|strong|please|you)\s+){_SIDE}\s+(?:\w+\s+){{0,3}}?{_TRADED}\b",
)
_WITH_TRADED = (  # these words are harmless for a bakery ("we sell above 100 loaves") and a call beside a traded thing
    rf"\b{_SIDE}\b[^.?!]{{0,40}}\b(?:above|below|at|near|around|over|under|cmp|between)\s*[₹$€£]?\s*\d",
    rf"\b(?:targets?|tgt|entry){_PRICE}",
    r"\b(?:hits?|reach(?:es)?|touch(?:es)?|enter|exit|add|hold|till|until|limit|cross(?:es)?|goes? to|going to|heading (?:to|for)|break(?:s|ing)?)\b[^.?!]{0,20}?\b(?!(?:19|20)\d\d\b)\d{2,}(?!\s*(?:%|percent|years?|minutes?|hours?|days?))",
)
_HI_SIDE = re.compile(r"(?:खरीद(?:ें|ो|िए|िये|\s?लो|\s?लें)|ख़रीद(?:ें|ो|िए|िये)|बेच(?:ें|ो|िए|िये|\s?दो|\s?दें))")
_HI_MONEY = re.compile(r"(?:पैसा|पैसे) (?:लगा(?:ओ|एं|एँ|इए|ये)|डाल(?:ो|ें|िए))|(?:अभी|आज ही|तुरंत) निवेश")
_HI_TRADED = ("सोना", "चांदी", "चाँदी", "निफ्टी", "सेंसेक्स", *wording.FINANCIAL_HI)


# ---- ordinary sentences ------------------------------------------------------------------------------------------------
_CONTEXT = re.compile(  # with one of these anywhere in what was entered, nothing is taken out
    rf"\b(?:{_TRADED}|options?|tokens?|coins?|trad\w*|positions?|lots?|leverage\w*|margin|broker\w*|demat|intraday|scalp\w*|swing|breakout|"
    r"bull\w*|bear\w*|pips?|candles?|resistance|portfolio|dividends?|bonds?|funds?|etfs?|ipos?|nse|bse|mcx|commodit\w*|currenc\w*|"
    r"fx|sona|chandi|sl|tp ?\d?|tgt|stop[- ]?loss|take[- ]?profit|entry|targets?|signals?)\b", re.I)
_NO_STOCK = re.compile(r"\b(?:chicken|vegetable|beef|fish|soup|bone)s? stock\b|\b(?:is|are|back|now|still) in stock\b|\b(?:is|are|now) out of stock\b", re.I)
_FOOD_OIL = re.compile(r"\b(?:olive|sunflower|coconut|sesame|mustard|cooking|essential|massage|baby) oils?\b", re.I)
_THINGS = (  # after "long" or "short": nothing of it is traded and no trader says it of a price
    r"queues?|walks?|workouts?|warm-?ups?|cool-?downs?|stretch(?:es)?|class(?:es)?|courses?|naps?|sleeps?|notice|appointments?|visits?|"
    r"consultations?|videos?|stor(?:y|ies)|recipes?|proofs?|proofing|fermentation|sleeves?|hair|waiting (?:times?|lists?|rooms?)|opening hours")
_ADJECTIVE = rf"\b(?:long|short)\s+(?:(?:morning|evening|daily|warm|slow|quiet|home|easy)\s+)?(?:{_THINGS})\b"
_NUMBER = re.compile(r"\d[\d.,]*")  # beside "long" or "short" only a time of day or an amount of something everyday may stand
_TIMED = re.compile(r"(?:(?<=\bat )(?:[1-9]|1\d|2[0-4])(?=\s*(?:$|[.!?;,]|(?:am|pm|o'clock|today|tomorrow|every|for|before|after|on|in)\b))|"
                    r"\d+(?=\s*(?:am|pm|seconds?|minutes?|hours?|days?|weeks?|km|steps?|people|patients|members|classes|times)\b))", re.I)
_DAILY = (r"\bdaily tips (?:for|on|about) (?:a |an |your |better |good |healthy |healthier |more |less )*(?:back pain|sleep|skin|posture|hydration|"
          r"walking|running|stretching|baking|bread|meals|eating|food|energy|stress|knees|teeth|hearts?|beginners)\b")
_ASKED = r"\bhow long\b|\bshortness of breath\b"
_ORDINARY = re.compile(rf"{_ADJECTIVE}|{_DAILY}|{_ASKED}", re.I)
_LENGTHS = frozenset("break breaks line lines run runs day days night nights weekend weekends hours shift shifts rest wait".split())
_GOODS = frozenset(  # everyday goods that are neither traded nor the name of something traded
    "bread breads loaf loaves roll rolls bun buns cookie cookies pastry pastries muffin muffins cake cakes pie pies bagel bagels croissant croissants "
    "flour yeast sourdough starter starters dough soup sandwich sandwiches lunch breakfast snack snacks shoes shoe socks mat mats dumbbell dumbbells "
    "weights band bands bottle bottles towel towels clothes monitor monitors mask masks vitamins vitamin glasses plaster plasters bandage bandages "
    "cream soap toothbrush toothbrushes toothpaste pillow pillows thermometer thermometers medicine medicines painkillers ticket tickets gift gifts "
    "membership memberships voucher vouchers card cards flowers toys pasta rye oats jam butter cheese salad salads smoothie smoothies juice water tea "
    "protein bar bars powder shake shakes sugar-free leggings gloves rope ropes bike bikes helmet insoles tape inhaler inhalers sunscreen tissues "
    "gloves syrup tablets pills plants candles napkins boxes box".split())
_EVERYDAY = _GOODS | frozenset(
    "a an the and or of in on for to with from by at as is are be do does did can could should would will may i we you they people customers clients "
    "patients members guests families parents kids children my our your their it this that these those there here where when what which how why who "
    "one two three four five some any more most many much few each every all another same new fresh warm hot cold good better best cheap cheaper "
    "homemade organic vegan gluten free gluten-free whole grain wholegrain seeded small big large half birthday wedding running walking yoga blood "
    "pressure electric get gets make bake want wants ask asks asking need needs find buy buys buying sell sells selling sold out online local shop "
    "shops store stores bakery bakeries pharmacy pharmacies gym gyms market markets counter today tonight tomorrow now soon again already always "
    "early late morning evening afternoon noon weekend weekday monday tuesday wednesday thursday friday saturday sunday week month before after "
    "until during between holidays christmas diwali am pm clock dentist doctor doctors clinic practice trainer family daily very "
    "bulk not no only still also just too than then if so has have had was were been our bakes baked day-old leftover sliced frozen cut plain sweet salted "
    "dark white brown wheat-free nut-free allergy allergies child teacher school office winter summer spring autumn season free extra share friend "
    "friends table tables price prices size sizes colour thing things something anything kind kinds type types brand brands used safe healthy "
    "first last next class classes course oven dough training exercise exercises body legs leg arms knees feet".split())
_SIDES = re.compile(r"^(?:buy|buys|buying|bought|sell|sells|selling|sold)$")
_UNITS = frozenset("am pm shops stores markets days hours minutes people".split())
_HI_GOODS = ("ब्रेड", "रोटी", "केक", "बिस्कुट", "जूते", "दवा", "दवाई", "मास्क", "विटामिन", "टिकट")
_HI_EVERYDAY = frozenset((*_HI_GOODS, *"ताज़ी ताजी ताज़ा गरम नई नए आज कल अभी सुबह शाम दोपहर बजे के की का को से में पर बाद पहले तक कहाँ कहां कैसे कब और या खरीदें खरीदो खरीदिए".split()))


def _everyday(sentence: str) -> bool:
    """Every word is an everyday word, one names goods (or how long something takes), and a number only says a time or counts shops."""
    words = re.findall(r"[^\s,!?\"'()]+", sentence)
    if not words or any(ch in sentence for ch in "@$€£₹%:#"):
        return False
    if any(w in _HI_GOODS for w in words):
        return all(w in _HI_EVERYDAY or (w.isdigit() and words[n + 1:n + 2] == ["बजे"]) for n, w in enumerate(words))
    low = [w.lower().rstrip(".") for w in words]
    goods = [w for w, x in zip(words, low, strict=True) if x in _GOODS]
    length = any(x in ("long", "short") and _LENGTHS & set(low[n + 1:n + 3]) for n, x in enumerate(low)) and not any(_SIDES.match(x) for x in low)
    if any(len(w) > 1 and w.isupper() for w in goods) or not (length or (goods and any(_SIDES.match(x) for x in low))):
        return False  # "BUY CAKE" may be the short name of something traded
    known = _EVERYDAY | _LENGTHS | {"long", "short"} if length else _EVERYDAY
    timed = not _NUMBER.search(_TIMED.sub("", sentence))
    return all(x in known or (x.isdigit() and (timed or low[n + 1:n + 2] and low[n + 1] in _UNITS)) for n, x in enumerate(low))


# ---- a sentence about something traded, or about buying and selling: refused unless it is plainly harmless ----------------
# The other way round from the patterns above: not "which wordings are calls", but "which few sentences may stay".
_MARKET = re.compile(
    rf"\b(?:{_PAIR}|xau|xag|btc|eth|ether|bitcoins?|ethereum|crypto\w*|nifty|sensex|nasdaq|shares|(?:this|that|the|a|is|us|ye|yeh|per|penny|which) share|"
    r"stocks?|equit(?:y|ies)|futures|options|cfds?|forex|crude|oil|natural gas|copper|bonds?|funds?|etfs?|ipos?|commodit\w*|currenc\w*|"
    r"gold(?! (?:jewel|ring|chain|coin|ornament|bangle|necklace|earring|plated))|silver(?! (?:jewel|ring|chain|coin|ornament|bangle|necklace|earring|plated|foil))|"
    r"(?:this|that|the|which|new|meme) coins?|tokens?|trades?|trading|invest\w*|portfolio|sona|chandi|paisa|dollars?|euros?|pound sterling|the pound|yen|rupees?|savings)\b", re.I)
_URGENT = re.compile(r"\b(?:now|today|tonight|tomorrow|immediately|quick\w*|hurry|this week|this month|next week|monday|tuesday|wednesday|thursday|friday|"
                     r"abhi|aaj|kal|buy(?:ing)? (?:it|this|these|some|more)|worth buying)\b", re.I)
_TEACHES = re.compile(r"\b(?:lessons? (?:on|about)|glossary|confus\w+|struggles? with|do(?:es)? not understand|mix(?:es)? up)\b", re.I)  # about a learner, not a price
_ASKS = re.compile(r"^(?:(?:interest in|questions about|requests for) )?(?:people |many |clients |members |they |some(?:one|body)? )?(?:ask(?:s|ed)? |want to know |wonder )?(?:how|what|why|when|where|who|which|is|are|does|do|can|could|"
                   r"should|if|whether|about|explain\w*|the difference|difference|basics|the basics|meaning|introduction|history|the history)\b", re.I)
_AMOUNT = re.compile(r"\b(?!(?:19|20)\d\d\b)\d[\d,.]*\b(?!\s*(?:years?|people|classes|steps|places|times|questions|clients|members)\b)")
_ASKS_HI = re.compile(r"क्या|क्यों|कैसे|कहाँ|कहां|कौन|मतलब")
_URGENT_HI = re.compile(r"\d|अभी|आज|कल|सही समय|मौका|दोगुन|ले लो|पकड़")
_MARKET_HI = (*_HI_TRADED, "शेयर", "स्टॉक", "बिटकॉइन", "डॉलर", "क्रिप्टो", "निवेश")
_DEAL = re.compile(r"\b(?:buy|buys|buying|bought|sell|sells|selling|kharid\w*|bech\w*)\b|\ba (?:screaming |strong |clear )?(?:buy|sell)\b", re.I)
_DEAL_HI = re.compile(r"खरीद|ख़रीद|बेच|(?:पैसा|पैसे) (?:लगा(?:ओ|एं|एँ|इए)|डाल(?:ो|ें|िए))")
_SAID = re.compile(  # said by traders of anything, also of a name this list does not know
    r"\b[Aa]verage (?:down|up) on\b|\b[Gg]o (?:long|short)\s*(?:$|[.!,;]|now\b|on\b|here\b)|\b(?:open|close|take|hold|be|a|your) (?:a |your |the )?(?:longs?|shorts?) (?:on|the|in|at|from)\b|"
    r"\b(?:short it|load the boat|trail the (?:rest|stop)|\d+x|(?:long|short) from \d)|\b(?:accumulate|enter)\b[^.?!]{0,30}\d|\d+\.\d+\s+(?:buy|sell|exit)\b|"
    r"\b(?:lelo|le lo|pakdo|pakad lo|(?:paisa|paise) (?:dalo|lagao|laga do))\b", re.I)


# ---- a plain report of an exchange about itself --------------------------------------------------------------------------
# "The exchange changes its trading hours from Monday" speaks of trading and calls nobody to trade. It may stay only when the whole
# sentence is built like this: an exchange, a market or its regulator comes first (or its hours, its holiday, its rules), then one of a
# few verbs about opening times and rules, then only words of the closed list below. There is no word for buying, selling, holding,
# entering, a price, a direction or a named security on it, and a number is only a date, a time of day or a length of time. One other
# word and the sentence is judged like every other one. Beside such a report only a second one, or where it was read, may stand.
_WHO = (r"(?:(?:national|local|largest|city's|country's|bombay|mumbai|london|new york|tokyo|singapore|frankfurt|dubai|indian|german|british|japanese) )?"
        r"(?:(?:stock |commodity |derivatives |currency )?exchanges?|(?:stock|share) markets?|market regulator|regulator|clearing house|nse|bse|mcx|sebi)")
_KEPT = (r"(?:(?:new|longer|shorter|extended|normal|usual|regular|special|evening|morning|holiday|summer|winter) )?"
         r"(?:trading (?:hours|holidays?|calendar|rules?|days?|week|sessions?|times|timetable|break)|opening (?:hours|times)|exchange (?:holidays?|rules?|calendar))")
_DOES = (r"(?:(?:has|have|will|plans to|wants to|does not|will not) )?(?:chang(?:es?|ed)|mov(?:es?|ed)|extend(?:s|ed)?|shorten(?:s|ed)?|announc(?:es?|ed)|publish(?:es|ed)?|"
         r"updat(?:es?|ed)|explain(?:s|ed)?|simplif(?:y|ies|ied)|introduc(?:es?|ed)|postpon(?:es?|ed)|delay(?:s|ed)?|clos(?:es?|ed)|opens?|reopens?|appl(?:y|ies)|"
         r"stays? (?:closed|open)|remains? (?:closed|open)|starts?|begins?|ends?)|(?:is|are|was|were|will be|has been|have been) (?:not )?(?:closed|open|changed|moved|extended|shortened|updated|published|postponed|delayed|announced)")
_DAYS = r"mondays?|tuesdays?|wednesdays?|thursdays?|fridays?|saturdays?|sundays?"
_MONTHS = r"january|february|march|april|may|june|july|august|september|october|november|december"
_WHEN = (rf"(?:\d{{1,2}}(?:st|nd|rd|th)? (?:{_MONTHS})|(?:{_MONTHS}) \d{{1,2}}(?:st|nd|rd|th)?|{_DAYS}|{_MONTHS}|20\d\d|(?:[01]?\d|2[0-3]):[0-5]\d(?: ?[ap]m)?|(?:1[0-2]|[1-9]) ?[ap]m|"
         r"(?:(?:by|for) )?(?:half an hour|an hour|(?:one|two|three|four|five|\d{1,2}) (?:minutes?|hours?))|(?:by|for) (?:one|two|three|four|five|\d{1,2}) (?:days?|weeks?)|today|tomorrow)")
_THEN = (rf"(?:{_WHEN}|{_KEPT}|{_WHO}|the|a|an|its|their|and|or|of|on|at|in|from|to|until|between|after|before|during|for|because|due|as|than|with|by|new|old|usual|normal|"
         r"earlier|later|longer|shorter|again|also|both|all|every|each|next|this|first|half|hours?|times?|days?|weeks?|months?|years?|weekends?|mornings?|evenings?|afternoons?|"
         r"holidays?|holiday calendar|public|national|bank|diwali|holi|eid|christmas|easter|new year|republic day|independence day|election|summer|winter|"
         r"rules?|timetable|calendar|sessions?|schedule|closed|open|members|reporting|registration|identity checks?|complaints|beginners|clients|"
         r"maintenance|system|test|technical|upgrade|website|notice|clocks? changes?|time change)")
# ``(?>...)``: a word that was read is not read in another way again; without it "holiday calendar" fits twice and a long text takes for ever.
_NEXT = rf"(?:,? (?>{_THEN}(?!\w)))*"
_NOTICE = re.compile(rf"(?:(?:news|notice|update): )?(?:(?:the |an |a )?{_WHO}|(?:the |its )?{_KEPT}(?: (?:of|at|on) (?:the )?{_WHO})?) (?:{_DOES}){_NEXT}"
                     rf"|(?:there is |there will be )?no trading on (?:{_WHEN}){_NEXT}", re.I)
_READ_AT = re.compile(r"(?:asked|seen|read|noticed|reported|published|announced) (?:in|on|at|by)(?: (?:of|the|a|an|its|two|three|several|our|classes|class|website|page|paper|newspaper|"
                      r"letter|notice|board|announcement|exchange|regulator|lesson|lessons))+", re.I)
_HI_WHO = r"(?:(?:शेयर|स्टॉक) (?:बाज़ार|बाजार|एक्सचेंज|मार्केट)|एक्सचेंज)"
_HI_THEN = (r"(?:सोमवार|मंगलवार|बुधवार|गुरुवार|शुक्रवार|शनिवार|रविवार|कल|आज|को|से|तक|का|की|के|में|समय|ट्रेडिंग|नया|नए|नियम|छुट्टी|कारण|दिवाली|होली|ईद|क्रिसमस|"
            r"सुबह|शाम|(?:1[0-2]|[1-9]) बजे)")
_HI_NOTICE = re.compile(rf"(?:{_HI_THEN} )*{_HI_WHO}(?: {_HI_THEN})* (?:बंद रहेगा|बंद रहेंगे|बंद है|खुला रहेगा|खुलेगा|बदलेगा|बदलेंगे|बदल गया है|बदल गए हैं)")
_EXCHANGE = re.compile(rf"\b(?:the {_WHO}|{_WHO} (?:{_DOES}))\b", re.I)  # a sentence about one of them is about trading


def _only_reports(said: list[str]) -> bool:
    """Every sentence is a plain report about opening times or rules, or says where one was read."""
    parts = [" ".join(s.split()).rstrip(".!।") for t in said for s in _SENTENCE.split(t) if s.strip()]
    told = [bool(_NOTICE.fullmatch(s) or _HI_NOTICE.fullmatch(s)) for s in parts]
    return any(told) and all(n or _READ_AT.fullmatch(s) for n, s in zip(told, parts, strict=True))


# The name of a lesson about keeping losses small ("Risk per trade"): nothing but terms every beginner's course has. No thing to
# trade, no verb, no number and no time is on this list; one other word and the sentence is judged like every other one.
_TERM = (r"(?:risks?(?: (?:management|control|limits?))?|position siz(?:e|es|ing)|lot sizes?|stop[- ]loss(?: orders?)?|take[- ]profit orders?|margin|leverage|"
         r"drawdowns?|trading (?:journals?|plans?|psychology|costs|terms))")
_LESSON = re.compile(rf"(?:the (?:basics|meaning|idea) of )?{_TERM}(?:(?:,| and|, and| or| versus) {_TERM})*(?: per trade| in trading)?(?: basics| explained(?: simply)?)?"
                     r"(?: for (?:beginners|learners|new traders))?[.?]?", re.I)


def names_a_market(word: str) -> bool:
    return bool(_MARKET.search(word))


def _lesson(said: str) -> bool:
    return bool(_LESSON.fullmatch(" ".join(said.split())))


# What people ask about such a lesson ("What a stop loss is for: asked in three classes"): a question word, the terms above and the few
# words between them, nothing else. A question with any other word is read together with the lesson, like before.
_LESSON_WORD = (rf"(?:{_TERM}|what|how|why|when|which|who|is|are|does|do|can|should|to|a|an|the|i|you|we|they|it|my|your|for|of|in|and|or|with|per|trade|"
                r"mean|means|work|works|use|used|set|calculate|choose|explained|beginners|learners|people|ask|asked|many|often)")
_LESSON_ASKED = re.compile(rf"(?:what|how|why|when|which|who|is|are|does|do|can|should|people ask) (?>{_LESSON_WORD}(?!\w))(?: (?>{_LESSON_WORD}(?!\w)))*"
                           r"(?:[:,;-]? (?:asked|seen|read|noticed) (?:in|on|at|by) (?:(?:the|a|an|two|three|four|five|several|our|many) )?(?:class|classes|lesson|lessons|course|courses|people|clients|members))?", re.I)


def _beside_a_lesson(said: str) -> bool:
    plain = " ".join(said.split()).rstrip(".!?")
    return bool(_READ_AT.fullmatch(plain) or _LESSON_ASKED.fullmatch(plain))


def _about_a_trade(sentence: str, lesson_may: bool = True) -> bool:
    """The sentence speaks of a traded thing, or of buying and selling, and is neither a plain question nor made of everyday words."""
    if _SAID.search(sentence):
        return True
    if lesson_may and _lesson(sentence):
        return False
    if any(w in sentence for w in _MARKET_HI):
        return bool(_URGENT_HI.search(sentence)) or not _ASKS_HI.search(sentence)
    if _MARKET.search(sentence):
        return bool(_AMOUNT.search(sentence) or _URGENT.search(sentence)) or not (
            _ASKS.match(sentence.strip()) or (_TEACHES.search(sentence) and not _DEAL.search(sentence)))
    if _EXCHANGE.search(sentence) and (_AMOUNT.search(sentence) or _URGENT.search(sentence) or not _ASKS.match(sentence.strip())):
        return True
    return bool(_DEAL.search(sentence) or _DEAL_HI.search(sentence)) and not _everyday(sentence)


def _without_ordinary(said: list[str]) -> list[str]:
    said = [_FOOD_OIL.sub("butter", _NO_STOCK.sub(" soup ", t)) for t in said]
    if _CONTEXT.search(" ".join(said)) or any(w in t for t in said for w in _HI_TRADED):
        return said
    left = []
    for t in said:
        kept = [s for s in _SENTENCE.split(t) if not _everyday(s)]
        left.append(" ".join(s if _NUMBER.search(_TIMED.sub("", s)) else _ORDINARY.sub(" ... ", s) for s in kept))
    return left


def is_trade_call(*texts: str | None) -> bool:
    """True when one of the texts, or all of them read together, tells somebody to buy or sell a traded thing."""
    entered = [sanitize(t)[0] for t in texts if t]
    if _only_reports(entered):
        return False
    said = _without_ordinary(entered)
    # The name of a lesson stays a sentence of its own when all is read together, but only beside a question or a note of where it was
    # asked. With anything else in the other field ("Trading plan" and "Tesla", "today", "2400" or "Why bitcoin goes up"), whichever
    # stands first, the exception for lessons does not hold and all of it is judged like before.
    alone = all(_lesson(t) or _beside_a_lesson(t) for t in said)
    whole = " ".join(f"{t}." if alone and _lesson(t) else t for t in said)
    for t in (*said, whole):
        low = t.lower()
        if any(_about_a_trade(x, alone) for x in _SENTENCE.split(t) if x):
            return True
        if any(re.search(p, low) for p in (*SIGNAL_PATTERNS, *_PATTERNS)) or promotion_hit(low) or wording.prohibited_hi(t):
            return True
        if re.search(rf"\b{_TRADED}\b", low) and any(re.search(p, low) for p in _WITH_TRADED):
            return True
        if _HI_SIDE.search(t) and (re.search(r"\d", t) or any(w in t for w in _HI_TRADED)):
            return True
        if any(w in t for w in _HI_TRADED) and (_HI_MONEY.search(t) or re.search(r"\d", t) and re.search(r"लक्ष्य|टारगेट|टार्गेट|तक जाएगा|तक पहुँच", t)):
            return True
    return False


# Where something was seen: "Announced on the website of the exchange", "Circular of the stock exchange, 12 March 2026". A closed list
# again, only of places, of who published it and of dates; there is no thing to trade and no word for doing something with it on it.
_PLACE_WORD = (rf"(?:{_WHO}|{_WHEN}|asked|seen|read|noticed|reported|published|announced|in|on|at|by|of|from|the|a|an|and|its|official|public|press|website|web page|page|"
               r"circular|release|notice|notice board|board|statement|announcement|letter|newsletter|newspaper|paper|calendar|holiday calendar|town|city)")
_PLACE = re.compile(rf"(?>{_PLACE_WORD}(?!\w))(?:,? (?>{_PLACE_WORD}(?!\w)))*(?: (?:no\.? ?)?\d{{1,4}}/\d{{2,4}})?", re.I)
_FILE = re.compile(r"[\w-]+\.(?:pdf|docx?|html?|png|jpe?g|txt|eml)")


def only_a_place(where: str) -> bool:
    """The note of where something was seen names only a place, or a file with such a name ("exchange.pdf"). It says nothing about
    trading and may stand beside a report. Every other note is read together with the report, like one text."""
    said = " ".join(where.split()).rstrip(".!")
    if _FILE.fullmatch(said):
        said = " ".join(re.sub(r"[\d_-]+", " ", said.rsplit(".", 1)[0]).split())
    return bool(_READ_AT.fullmatch(said) or _PLACE.fullmatch(said))


__all__ = ["is_trade_call", "names_a_market", "only_a_place"]

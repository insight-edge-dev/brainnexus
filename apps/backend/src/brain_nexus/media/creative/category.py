"""The visual world of a category (Mission 44, creative correction; beyond RC4; sandbox, pre-T00).

``look_for(category, topic)`` says where a piece of this category takes place, what is seen there and what does not belong:
a forex lesson is photographed at a trading desk, not in a tailor's shop. A category without its own look gets one from its
own words; it never borrows the look of another category. ``relevance(look, description, text)`` judges one picture
description against that world, in plain words. Both are rules over words: no model, no network, the same answer every time.

What a rule over words cannot see (whether a finished picture is good) stays with the human review.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache

OK_SCORE = 0.5  # one thing that belongs to the category alone, or two that are usual in it
_CORE, _SUPPORT, _TEXT = 0.5, 0.25, 0.25


@dataclass(frozen=True)
class Look:
    key: str
    label: str  # the category in words
    settings: tuple[str, ...]  # places, each a full description for a photograph
    subjects: tuple[str, ...]  # what can be seen in such a place, each a scene of its own
    vocabulary: tuple[str, ...]  # words of this world alone
    usual: tuple[str, ...]  # words that are common in it, and elsewhere too
    unrelated: tuple[str, ...]  # what does not belong: typical wrong metaphors and other trades
    diagram_tags: tuple[str, ...] = ()
    thumbnail_ideas: tuple[str, ...] = ()
    foreign: tuple[str, ...] = ()  # the worlds ``unrelated`` comes from
    near: tuple[str, ...] = ()  # the worlds that are at home here as well
    own_words: tuple[str, ...] = ()  # stems of a derived look: the category's and the topic's own words

    @property
    def derived(self) -> bool:
        """No look of its own: only its words are known."""
        return self.key == "general"


@dataclass(frozen=True)
class Relevance:
    score: float
    ok: bool
    reasons: tuple[str, ...]


# ---- other worlds ---------------------------------------------------------------------------------------------------
# name: (things that decide what a picture is about, things that may also lie about elsewhere, topic words that make it right)
_WORLDS: dict[str, tuple[str, str, str]] = {
    "crafts": (
        "tailor|tailoring|seamstress|sewing machine|sewing|textile|shears|spool|carpenter|carpentry|joinery|cabinet shop|cabinetmaker|"
        "workbench|wood shavings|potter|potter's wheel|pottery|blacksmith|fabrication|steel beam|tile cutter|tile offcut|cutting jig|"
        "craftsman|artisan|repair shop|doorstop|stop block|sawdust|weaver|loom|cobbler|toolbox|paper pattern|alterations shop|mechanic",
        "workshop|workroom|cloth|fabric|cotton|drawer|wooden bench|hammer|kraft paper|thread|needle",
        "tailor|sewing|stitching|textile|fabric|garment|clothing|fashion|boutique|saree|handloom|weaving|carpent|joinery|woodwork|"
        "furniture|handmade|handicraft|crafts|pottery|jewellery|jewelry|plumb|manufactur|repair|workshop|interior"),
    "transport": (
        "warehouse|stockroom|storeroom|loading (?:bay|dock|ramp|shelf)|(?:delivery|cargo|parked|white) van|van|truck|lorry|crate|carton|"
        "cardboard box|pallet|forklift|packing bench|packing table|parcel|wheel chock|delivery trolley|shipping container",
        "trolley|cardboard|shelf of boxes|stacked boxes",
        "warehouse|logistic|transport|courier|delivery|shipping|supply chain|freight|inventory|packing|packaging|truck|manufactur|"
        "e-?commerce|online store"),
    "water": (
        "boat|sailboat|sailing|jetty|harbour|harbor|fishing|lighthouse|ship's anchor|ship|rowing",
        "river|sea|waves", "boat|sail|fishing|fisher|marine|cruise|yacht|harbour|river|coast|seaport|shipping"),
    "market": (
        "basket|market stall|market lane|vegetable stall|provisions shop|grocer|grocery|shopkeeper",
        "shutter|shopfront|storefront|shop counter", "basket|grocer|grocery|vegetable|market stall|kirana|retail|shop"),
    "kitchen": (
        "loaf|dough|oven|chef|spices|vegetables|fruit|eggs|cooking pot|frying pan|bread|cake|bakery",
        "kitchen|bowl|plate of|spoon|jug", "food|cook|kitchen|recipe|bread(?!th)|dough|bak(?:e|ing|ery)|restaurant|nutrition|diet|meal|egg|"
        "fruit|vegetable|catering|cafe"),
    "farm": (
        "farmer|tractor|seedling|sapling|gardener|plough|paddy field|crops|village path|garden wall|cattle|greenhouse",
        "garden|potted plants?|watering|field", "farm|agri|garden|crop|dairy|organic|seed|plant|soil|harvest|nursery|landscap"),
    "metaphors": (
        "seesaw|balance scale|hourglass|signpost|dice|chess|domino|piggy bank|umbrella|light ?bulb|jigsaw|puzzle piece|building blocks|"
        "tightrope|river stones|pebbles|stack of stones|padlock|brass key|sandcastle|house of cards|bicycle|wicker chair|rocket|"
        "mountain summit|mountaineer|metal fence",
        "compass|ladder|rope|jar|stairs|magnifying glass|marble|key|doorway of an empty room",
        "chess|puzzle|bicycle|cycling|umbrella|compass|toy|mountain|trek|climb|locksmith|lighting|game"),
    "gym": ("dumbbell|barbell|treadmill|kettlebell|gym|yoga mat|exercise mat|punching bag", "running track|trainers",
            "gym|fitness|workout|yoga|exercise|sport|training plan|muscle"),
    "medical": ("hospital|surgeon|stethoscope|operating theatre|patient|syringe|pill|tablets of medicine", "clinic|doctor|nurse",
                "health|medic|hospital|clinic|doctor|patient|pharma|dental|nurs|therapy"),
    "travel": ("beach|suitcase|palm trees|airport|passport|hotel pool|backpack", "hotel|train window|railway platform",
               "travel|trips?\\b|tour|hotel|holiday|vacation|flight|visa|airport|hospitality|resort"),
    "trading": ("candlestick|trading desk|trading floor|trading screen|trader|forex|stock exchange|price chart|stock chart|"
                "currency chart|stock ticker", "chart|charts", "forex|trading|stocks?|share market|investing|crypto|currency|candlestick"),
    "classroom": ("school corridor|blackboard|school desk|schoolchildren", "classroom", "school|teach|student|exams?\\b|education|classroom|tuition|college"),
}
_IDIOM = re.compile(r"\b(?:eggs? in (?:one|a single|the same) basket|same boat|safety net|rainy day|basket of (?:currencies|stocks|goods)|"
                    r"bread and butter|low[- ]hanging fruit|piece of cake|market basket)\b|(?<=financial) (?:health|fitness|diet|journey)\b", re.I)


# ---- the looks ------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class _Def:
    label: str
    strong: str  # topic words that decide for this look
    weak: str
    hindi: tuple[str, ...]
    at_home: tuple[str, ...]  # other worlds that belong here as well
    look: dict[str, tuple[str, ...]]


def _t(s: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in s.split("|") if x.strip())


_LOOKS: dict[str, _Def] = {
    "forex": _Def(
        "forex and trading", "forex|fx|currency pairs?|trading(?! (?:hours|name|standards|company))|traders?|stop[- ]?loss|take[- ]?profit|position siz\\w*|candlesticks?|"
        "price candles?|support and resistance|moving averages?|stock market|share market|stocks|share prices?|intraday|technical analysis|"
        "risk per trade|futures and options|crypto\\w*|bitcoin|nifty|sensex|price action|swing trad\\w*|lot size|pips?|derivatives?|commodit\\w*",
        "trades?|leverage|margin|currency|currencies|volatility|breakout|trend lines?|risk[- /]?(?:and|to)?[- ]?reward|equit(?:y|ies)|"
        "liquidity|resistance|economic calendar|markets?|loss(?:es)?|drawdown",
        ("फॉरेक्स", "फारेक्स", "ट्रेड", "शेयर बाजार", "शेयर बाज़ार", "शेयर मार्केट", "स्टॉप", "लीवरेज", "कैंडल", "करेंसी", "मुद्रा जोड़", "पोजीशन", "क्रिप्टो"),
        ("trading",),
        {"settings": (
            "A modern trading desk at dusk with several monitors in a gentle curve, their screens glowing with soft, unreadable "
            "candlestick shapes, city lights far out of focus behind the window, keyboard and notebook in the foreground",
            "A financial news studio set with a curved desk, large backlit wall displays of blurred market shapes, cool key light from "
            "the left, warm rim light, camera rails and cables fading into the dark foreground",
            "A dark analytics room with one wide wall display showing a soft, unlabelled price path, a row of empty workstations in "
            "front of it, blue light on the desk edges, deep shadows and clear depth",
            "A quiet home trading corner in the early morning, one laptop and one monitor with a blurred candlestick chart, a closed "
            "journal and a pen beside them, window light from the left, a bookshelf soft in the background",
            "An open-plan brokerage office after hours, lines of trading desks with dimmed monitors leading into the depth, one desk "
            "lamp still on, the evening city behind the glass front"),
         "subjects": (
            "A trader seen from behind studies three monitors with soft, unreadable candlestick shapes, one hand resting beside the keyboard",
            "A position plan in a paper notebook lies beside a laptop whose screen shows a blurred candlestick chart, pen across the page",
            "A close view of a hand pausing above a computer mouse, with a blurred price chart glowing on the monitor behind it",
            "Two analysts seen from behind stand before a wide wall display with one soft, unlabelled price path",
            "The empty chair of a trading desk faces a dimmed monitor with a faint candlestick chart, a closed journal in front",
            "A close side view along a row of trading monitors, the nearest one sharp at its edge, blurred chart light on the desk"),
         "vocabulary": _t(
            "candlestick|candle chart|trading|trader|forex|currency|chart|price path|price line|monitor|workstation|wall display|wall screen|"
            "market data|market|analyst|brokerage|broker's desk|financial|news studio|stock|control room|dealing room|position plan|"
            "trade journal|trading journal|world map|city skyline|economic|analytics|order ticket|risk plan"),
         "usual": _t("desk|laptop|notebook|journal|keyboard|mouse|screen|display|office|pen|pencil|tablet|smartphone|phone|calculator|"
                     "headphones|studio|bookshelf|window at dusk|desk lamp|meeting room|spectacles|whiteboard|planner"),
         "tags": _t("price path|candlestick|levels|entry and exit|risk|position size|leverage|risk and reward|trend"),
         "thumbs": (
            "One large monitor with a single bold, unlabelled candlestick pattern glowing in a dark trading room, seen from slightly below",
            "A trader's silhouette from behind against a wide wall of soft, unreadable market light",
            "A hand closing a trade journal beside a glowing monitor with a blurred candlestick chart, strong side light")}),
    "investing": _Def(
        "personal finance and investing", "invest\\w*|mutual funds?|sips?|savings?|budget\\w*|retire\\w*|portfolio|diversif\\w*|asset "
        "allocation|compound\\w*|expense ratio|emergency fund|personal finance|wealth|income tax|tax\\w*|financial health|dividends?|net worth|inflation|"
        "bonds?|financial plan\\w*|index funds?|debt|pension",
        "finance|financial|money|returns?|goals?|fees|gold|salary|expenses|profits?", ("निवेश", "एसआईपी", "म्यूचुअल", "बचत", "बजट", "महंगाई", "रिटायर", "पैसे", "पैसा"),
        ("trading",),
        {"settings": (
            "A bright living-room table in a modern Indian apartment, a laptop with a soft, unreadable portfolio view, a planner and a "
            "calculator beside it, morning light through curtains, sofa and plants soft in the background",
            "A calm financial adviser's office with a round table, two chairs, a tablet and a closed folder, large window on the left, "
            "city buildings out of focus, warm wood and clear depth",
            "A tidy home study in the evening, one warm desk lamp over an open planner and a laptop, shelves of files falling into soft "
            "shadow behind",
            "A modern bank lounge with a consultation desk in the foreground, glass partitions and soft daylight leading into the depth"),
         "subjects": (
            "A couple seen from behind plans the month at a table with a laptop, an open planner and a calculator",
            "A hand draws a simple plan in a paper planner beside a laptop with a soft, unreadable savings chart",
            "An adviser and a client, seen over the client's shoulder, look at a tablet with blurred portfolio shapes",
            "A calculator, a pen and neatly sorted envelopes and statements without readable text lie on a home desk",
            "A person seen from behind closes a laptop at a tidy desk, the plan for the month finished beside it"),
         "vocabulary": _t(
            "calculator|planner|budget|savings|statement|portfolio|adviser|advisor|financial|finance|investment|investor|passbook|bank|"
            "chart|accounts|folder|monthly plan|household plan|envelopes|receipts|bills|paperwork|consultation"),
         "usual": _t("laptop|notebook|desk|table|tablet|smartphone|phone|pen|pencil|office|study|living room|desk lamp|couple|family|"
                     "screen|monitor|calendar|meeting room|home|documents|files"),
         "tags": _t("growth over time|share of a whole|comparison|steps|cost over time|goal"),
         "thumbs": (
            "An open planner and a calculator under one warm desk lamp, a laptop with a soft rising shape behind, seen from the front",
            "A couple from behind at a table looking at one bright laptop, evening light")}),
    "insurance": _Def(
        "insurance and banking", "insur\\w*|insurance|term plan|health insurance|travel insurance|banking|banks?|loans?|home loans?|education loans?|emi|"
        "credit cards?|credit scores?|mortgages?|premiums?|claims? process|fixed deposits?|upi|net banking",
        "policy|policies|cover|(?:insurance|settle|fil(?:e|ing)|motor|health|damage)(?: (?:a|the|your|an?))? claims?|claims? (?:settle\\w*|form|ratio|adjust\\w*)|accounts?|interest rates?|finance|financial", ("बीमा", "बैंक", "लोन", "ऋण", "ईएमआई", "क्रेडिट"),
        ("medical",),
        {"settings": (
            "A modern bank branch with a consultation desk in the foreground, glass partitions, quiet waiting chairs and soft morning "
            "daylight leading into the depth",
            "An insurance adviser's office with a meeting table, a closed folder and a pen ready, plants and city windows softly out of "
            "focus, warm neutral light",
            "A family living room in the late afternoon, papers of a policy and a tablet on the low table, children's drawings soft on "
            "the wall behind",
            "A calm service centre with a row of counters, one lit desk in front, the hall falling out of focus behind it"),
         "subjects": (
            "An adviser explains a document to a couple seen from behind, a pen pointing to one blank line of the form",
            "A hand signs a policy form without readable text at a meeting table, a closed folder beside it",
            "A customer seen from behind sits at the consultation desk of a bright bank branch",
            "A family seen from behind sits together on a sofa with a folder of papers on the low table",
            "A tablet with a soft, unreadable banking view lies beside a closed folder and a pen on an office desk"),
         "vocabulary": _t("bank|branch|adviser|advisor|policy|insurance|form|document|folder|consultation|counter|contract|signature|signs|"
                          "customer|client|paperwork|loan|family|service centre|cash machine|card reader|bank card|agent"),
         "usual": _t("desk|office|pen|tablet|laptop|table|living room|sofa|couple|phone|smartphone|car|home|meeting room|calculator|"
                     "handshake|chairs|glass partition"),
         "tags": _t("steps|what is covered|comparison|share of a whole|timeline"),
         "thumbs": ("A hand with a pen above one form at a bright consultation desk, a couple soft in the background",
                    "A family from behind on a sofa in warm evening light, a folder on the table before them")}),
    "health": _Def(
        "health", "health|healthcare|medical|medicine|doctor|hospitals?|clinic|patients?|diabetes|blood pressure|blood sugar|disease|"
        "symptoms?|heart (?:health|attack|disease)|mental health|sleep|vaccin\\w*|dental|teeth|pregnan\\w*|skin care|therapy|nutrition|vitamins?|hygiene|immunity",
        "wellness|stress|diet|care|pain|posture|water", ("स्वास्थ्य", "सेहत", "डॉक्टर", "बीमारी", "मधुमेह", "शुगर", "ब्लड प्रेशर", "नींद", "दवा", "पोषण"),
        ("medical", "gym", "kitchen", "market", "farm"),
        {"settings": (
            "A bright consultation room in a modern clinic, an examination couch and a desk with a tablet, soft daylight through frosted "
            "glass, pale green and white tones, clear depth to the corridor",
            "A calm hospital corridor in the early morning, one open door with warm light, polished floor reflections leading into the depth",
            "A sunlit bedroom with fresh linen, a glass of water and a book on the bedside table, curtains moving softly in the background",
            "A clean home kitchen counter in morning light with fresh food ready for the day, the room soft behind it"),
         "subjects": (
            "A doctor seen from the side listens to a patient seen from behind in a bright consultation room",
            "A hand fastens a blood pressure cuff around an arm at a clinic desk, close view",
            "A glass of water, a small medicine box without text and a notebook stand on a bedside table in soft morning light",
            "A person seen from behind walks through a green park in the early morning",
            "A nurse seen from behind prepares a consultation room, fresh daylight on the couch"),
         "vocabulary": _t("clinic|doctor|nurse|patient|hospital|stethoscope|medicine|medical|consultation|blood pressure|health|pharmacy|"
                          "examination|bedside|glass of water|fresh food|vegetables|fruit|sleeping|bedroom|walking|stretching|therap|dentist|"
                          "toothbrush|breathing|waiting room|laboratory|meal|heart rate|wellness"),
         "usual": _t("park|morning light|kitchen|bed|sofa|couple|family|water|window|walk|hands|notebook|tablet|desk|garden|bowl"),
         "tags": _t("steps|cycle|comparison|body process|daily routine"),
         "thumbs": ("A stethoscope beside a tablet on a clean clinic desk, bright soft daylight, one strong shadow",
                    "A doctor's hands around a glass of water in a bright consultation room")}),
    "fitness": _Def(
        "fitness", "fitness|gym|work ?outs?|exercis\\w*|yoga|squats?|push[- ]?ups?|muscles?|strength training|cardio|running(?= (?:shoes?|tracks?|plans?|clubs?|coach\\w*|pace|form|technique|injur\\w*|routines?|gear|distances?|for (?:beginners|fitness|health|weight)))|(?:go|start|love|of|distance|trail) running|^running$|runners?|marathon|warm[- ]?up|warming "
        "up|stretching|resistance (?:bands?|training)|rest days?|weight loss|pilates|reps|repetitions|bodyweight|athlet\\w*",
        "strength|progress\\w*|coach|sports?|endurance|recovery", ("फिटनेस", "जिम", "व्यायाम", "कसरत", "योग", "वर्कआउट", "दौड़"),
        ("gym", "kitchen", "farm"),
        {"settings": (
            "A bright training studio in the early morning, wooden floor, a rack of dumbbells in the foreground, tall windows and mirrors "
            "giving clear depth",
            "A modern gym at dusk with a row of equipment in side light, one free training area in front, the background dark and calm",
            "A living room cleared for a home workout, an exercise mat on the floor, soft window light, sofa and plants out of focus",
            "A park path at sunrise with long shadows and light mist between the trees, an open lawn in the foreground"),
         "subjects": (
            "A person seen from behind holds a deep squat on an exercise mat in a bright training studio",
            "Two hands tighten the laces of running shoes on a park bench at sunrise, close view",
            "A rolled exercise mat, a towel and a water bottle wait on a wooden studio floor",
            "A runner seen from behind follows a park path in low morning light",
            "A person seen from the side stretches one leg on the floor of a quiet gym after training"),
         "vocabulary": _t("gym|exercise|training|workout|dumbbell|barbell|kettlebell|mat|yoga|squat|runner|running|stretch|athlete|coach|treadmill|"
                          "fitness|jogging|push-up|plank|sports|water bottle|trainers|walking|skipping rope|resistance band|sportswear|track|stadium"),
         "usual": _t("park|towel|studio|wooden floor|living room|sunrise|path|mirror|water|shoes|lawn|breathing|hands|legs|balcony"),
         "tags": _t("steps|cycle|progress over time|body position|weekly plan"),
         "thumbs": ("One pair of dumbbells on a dark studio floor in hard side light, a training person soft behind",
                    "A runner from behind against a low orange sun on a park path")}),
    "education": _Def(
        "education and learning", "schools?|students?|teach\\w*|exams?|stud(?:y|ying)|college|university|homework|"
        "tuition|scholarships?|spoken english|language learning|mathematics|maths|science|grammar|revision|board exams?",
        "education|learning|course|lesson|memory|reading|career|skills?", ("शिक्षा", "पढ़ाई", "परीक्षा", "छात्र", "स्कूल", "कॉलेज", "विद्यार्थी", "सीख"),
        ("classroom",),
        {"settings": (
            "A sunlit classroom before the lesson, rows of wooden desks leading to a clean board, open windows on the left, dust in the "
            "light, one desk with books in the foreground",
            "A quiet university library in the late afternoon, long study tables with warm lamps, shelves falling out of focus in the depth",
            "A student's desk at home in the evening, open books, a notebook and a laptop under one lamp, the room dark and calm behind",
            "A modern learning studio with a large blank board, movable tables and soft daylight, one open notebook in front"),
         "subjects": (
            "A student seen from behind writes in a notebook at a library table under a warm lamp",
            "A teacher seen from the side points at a blank board while a few students listen, seen from the last row",
            "Open books, a pencil and a highlighter lie on a study desk in soft evening light",
            "Two students seen from behind compare notes over one open book in a bright classroom",
            "An empty classroom desk with a closed book and a pencil waits in the first morning light"),
         "vocabulary": _t("classroom|student|teacher|library|school|college|university|book|textbook|lesson|lecture|board|blackboard|whiteboard|"
                          "study|exam|learning|pupil|homework|campus|laboratory|flash cards|microscope|lab|tutor"),
         "usual": _t("desk|notebook|pencil|pen|laptop|lamp|table|shelves|notes|tablet|headphones|backpack|highlighter|globe|chair"),
         "tags": _t("steps|cycle|comparison|timeline|parts of a whole"),
         "thumbs": ("One open book under a warm lamp on a dark library table, strong contrast",
                    "A student from behind in front of a large blank board, bright window light")}),
    "real_estate": _Def(
        "real estate", "real estate|property|properties|apartments?|flats?|home buy\\w*|buying a (?:home|house|flat)|rent\\w*|"
        "housing|rera|plots?|villas?|landlord|tenants?|carpet area|builder|construction|home inspection|possession",
        "house|homes?|interiors?|location|site", ("प्रॉपर्टी", "मकान", "फ्लैट", "घर खरीद", "किराय", "रियल एस्टेट", "ज़मीन", "जमीन"),
        ("kitchen",),
        {"settings": (
            "A newly finished apartment living room with a large window front, empty and bright, wooden floor leading to a balcony, "
            "morning light and long soft shadows",
            "A modern residential building at dusk, warm windows, a landscaped entrance path in the foreground, clear blue evening sky",
            "A show flat with an open kitchen and dining table, daylight from the left, the living area soft in the depth",
            "A property office with a scale model of a housing block on the table, plans beside it, large window behind"),
         "subjects": (
            "A couple seen from behind stands in an empty, sunlit apartment and looks towards the balcony",
            "A hand opens the front door of a bright new apartment, the living room soft behind it",
            "Architectural plans without readable text and a building model lie on the table of a property office",
            "An agent and a visitor seen from behind walk up the entrance path of a modern residential building",
            "A visitor seen from behind checks a window frame in a newly finished, empty room of an apartment"),
         "vocabulary": _t("apartment|flat|residential|building|house|property|real estate|living room|balcony|front door|floor plan|plans|architect|"
                          "construction site|show flat|estate agent|villa|facade|façade|housing|house keys|keys|entrance|empty room|new home|"
                          "neighbourhood|rooftop|tower block|bedroom"),
         "usual": _t("window|door|agent|couple|family|garden|kitchen|street|wall|stairs|terrace|table|sofa|wooden floor|home|office|gate|lift"),
         "tags": _t("steps|comparison|floor plan|cost parts|timeline"),
         "thumbs": ("The front door of a bright apartment standing open, warm light falling out towards the camera",
                    "A modern residential building at dusk from slightly below, warm windows, deep blue sky")}),
    "technology": _Def(
        "technology and software", "technology|software|apps?|coding|programming|developers?|cloud|cyber ?security|passwords?|saas|artificial "
        "intelligence|machine learning|data (?:science|engineering|warehouse|center|centre)|computers?|internet|websites?|robot\\w*|automation|"
        "smartphones?|gadgets?|semiconductors?|apis?|phishing|python|devops|chatbots?",
        "ai|data|digital|tech|server|network|devices?|update|backup", ("टेक्नोलॉजी", "तकनीक", "सॉफ्टवेयर", "सॉफ़्टवेयर", "मोबाइल", "कंप्यूटर", "ऐप", "इंटरनेट", "पासवर्ड", "साइबर"),
        (),
        {"settings": (
            "A modern software studio in the late afternoon, long desks with monitors showing soft, unreadable lines of colour, plants and "
            "a glass meeting room in the depth",
            "A dark server room with cool light along the racks, one open aisle leading straight into the depth, reflections on the floor",
            "A developer's desk at night, two monitors with blurred code-like shapes, warm lamp on the left, the room falling into shadow",
            "A bright product lab with devices on a clean table, large window behind, tools neatly arranged, soft neutral light"),
         "subjects": (
            "A developer seen from behind works at two monitors with soft, unreadable lines of colour",
            "A close view of hands on a keyboard, blurred screen light on the desk behind them",
            "An engineer seen from behind walks along an aisle of a server room with a tablet",
            "Two people seen from behind sketch a flow of empty boxes on a glass wall in a bright studio",
            "A smartphone with a softly glowing, unreadable screen lies beside a closed laptop on a clean desk"),
         "vocabulary": _t("monitor|server|data centre|data center|computer|code|developer|software|engineer|laptop|smartphone|keyboard|circuit|device|"
                          "robot|cable|router|screen|app|network|chip|sensor|digital|technology|headset|drone|wearable"),
         "usual": _t("desk|office|tablet|phone|studio|glass wall|meeting room|whiteboard|lab|lamp|headphones|workstation|display|hands|notebook|mouse"),
         "tags": _t("process flow|layers|network|comparison|steps"),
         "thumbs": ("One glowing monitor with soft, unreadable lines of colour in a dark room, a developer's silhouette before it",
                    "A smartphone upright on a dark desk with a soft light on its blank screen, strong rim light")}),
    "food": _Def(
        "food", "food|recipes?|cook\\w*|bak(?:e|ing|ery|ed)|bread|dough|sourdough|loaf|crust|kitchen|restaurants?|cafe|coffee|tea|spices?|"
        "vegetables?|fruits?|meals?|breakfast|dinner|lunch|snacks?|sweets?|desserts?|chef|biryani|dal|rice|flour|cakes?|soups?|broths?",
        "starter|taste|ingredients?|oven|hydration|steam|eating", ("खाना", "भोजन", "रेसिपी", "रसोई", "रोटी", "मसाले", "मसाला", "चाय", "मिठाई", "व्यंजन", "नाश्ता"),
        ("kitchen", "market", "farm", "water"),
        {"settings": (
            "A warm home kitchen in the morning, flour and fresh ingredients on a wooden counter, window light from the left, shelves "
            "with jars soft in the background",
            "A small bakery before opening, trays on a steel table, the glowing oven in the depth, soft steam in the side light",
            "A restaurant kitchen pass with one clean plate in front, cooks as soft moving shapes behind, warm lamps above",
            "A long table by a window set for a meal, linen and simple ceramics, late daylight, the room calm and dark behind"),
         "subjects": (
            "Two hands shape a round loaf of dough on a floured wooden counter, close side view",
            "Fresh vegetables and herbs lie beside a knife on a wooden board, water drops catching the light",
            "Steam rises from a pot on the stove of a warm kitchen, seen at eye level",
            "A freshly baked loaf cools on a wire rack by the kitchen window",
            "A cook seen from behind finishes a plate at the pass of a small restaurant kitchen"),
         "vocabulary": _t("kitchen|bread|dough|loaf|flour|oven|cook|chef|bakery|baker|spice|vegetable|fruit|dish|plate|meal|recipe|ingredient|herb|"
                          "restaurant|cafe|coffee|tea|stove|pan|pot|starter|sourdough|rice|cake|dining|market stall|steam|crust|crumb|yeast|"
                          "banneton|baking|food|breakfast|soup|curry|grain|bowl"),
         "usual": _t("counter|table|wooden board|knife|spoon|jar|linen|hands|basket|glass|steel|window light|farmer|field|water|scale"),
         "tags": _t("steps|timeline|parts of a whole|temperature over time"),
         "thumbs": ("One dark-crusted loaf cut open on a wooden board, steam in hard side light, dark kitchen behind",
                    "A single bright bowl of food on a dark table, steam rising in side light")}),
    "travel": _Def(
        "travel", "travel\\w*|trips?|tours?|tourism|holidays?|vacations?|hotels?|flights?|visas?|passport|backpack\\w*|itinerary|trek\\w*|"
        "beach(?:es)?|pilgrimage|road trip|sightseeing|airports?|packing (?:list|light)|hill stations?|resorts?|homestays?",
        "destinations?|luggage|explore|packing|monsoon", ("यात्रा", "पर्यटन", "घूमने", "घूमना", "होटल", "छुट्टी", "ट्रिप", "सफर"),
        ("travel", "water", "market", "kitchen", "farm"),
        {"settings": (
            "A wide mountain valley at sunrise, a winding road leading into the depth, thin mist between the ridges, a stone wall in the "
            "foreground",
            "An old town lane in the early morning, warm facades on both sides, one open doorway in front, the lane bending away in soft light",
            "A bright airport terminal with tall windows, travellers as small soft shapes, an aircraft outside in low sun",
            "A quiet beach at first light, footprints leading along the water, palm trees soft in the background"),
         "subjects": (
            "A traveller seen from behind stands at a railing and looks over a wide valley at sunrise",
            "A half-packed suitcase, a folded map without readable text and a camera lie on a hotel bed",
            "A train curves through green hills, seen from an open carriage window",
            "A traveller with a backpack, seen from behind, walks down an old town lane in the early morning",
            "A small ferry leaves a quiet jetty in golden evening light, seen from the shore"),
         "vocabulary": _t("travel|traveller|tourist|suitcase|backpack|luggage|map|airport|aircraft|train|railway|hotel|beach|mountain|valley|temple|"
                          "fort|old town|jetty|ferry|boat|island|desert|camera|passport|trek|trail|hill|road|bus|palm|monument|tent|"
                          "viewpoint|lake|waterfall|coast|hills"),
         "usual": _t("sunrise|sunset|lane|street|sea|river|window|market|path|forest|balcony|bridge|sky|car|bicycle|village|railing"),
         "tags": _t("route|timeline|comparison|checklist|cost parts"),
         "thumbs": ("A traveller from behind on a ridge above a sea of morning mist, low sun, strong depth",
                    "One packed suitcase by an open door with bright light outside")}),
    "retail": _Def(
        "retail and e-commerce", "retail|e-?commerce|online (?:store|shop|selling|shopping)|shopping|shopkeepers?|shops?|stores?|kirana|d2c|"
        "marketplace|customers? service|product photos?|merchandis\\w*|boutique|fashion|cart|checkout|returns? policy|order fulfil\\w*|inventory|"
        "wholesale",
        "customers?|products?|sales?|orders?|delivery|packaging|discounts?|brand|sell\\w*",
        ("दुकान", "खरीदारी", "ख़रीदारी", "ऑनलाइन शॉपिंग", "ग्राहक", "रिटेल", "किराना", "सामान बेच"),
        ("transport", "market", "crafts", "kitchen"),
        {"settings": (
            "A bright modern store in the morning, tidy shelves on both sides leading to a lit counter, products without labels in the "
            "foreground, soft daylight from the shop window",
            "A small online seller's packing room, one clean table with open boxes and wrapping paper, shelves of goods soft behind, "
            "daylight from the left",
            "A product photography corner with one plain backdrop, softbox light and a table of unbranded goods, the studio dark around it",
            "A warm neighbourhood shop at dusk, light falling through the glass front on the pavement, the counter glowing in the depth"),
         "subjects": (
            "A shop owner seen from behind arranges unlabelled products on a bright shelf",
            "Two hands fold wrapping paper around a small box on a clean packing table",
            "A customer seen from behind holds a phone in front of a softly lit shelf of unbranded goods",
            "A plain parcel stands ready on the counter of a small shop, morning light through the window",
            "One unbranded product stands on a plain backdrop between two studio lights"),
         "vocabulary": _t("shop|store|shelf|shelves|customer|counter|product|parcel|package|packing|box|boxes|warehouse|shopping|checkout|"
                          "shop window|market|delivery|carton|goods|boutique|clothes|rack|mannequin|cart|trolley|shopkeeper|unbranded|"
                          "wrapping|courier|stockroom|card reader|display table"),
         "usual": _t("laptop|phone|smartphone|table|hands|studio|backdrop|fabric|basket|tablet|desk|bag|street|van|owner|label printer"),
         "tags": _t("process flow|steps|comparison|share of a whole|timeline"),
         "thumbs": ("One plain, beautifully lit parcel on a dark shop counter, warm light from the window",
                    "A shop owner from behind before a wall of softly lit shelves")}),
}


# ---- words ----------------------------------------------------------------------------------------------------------
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def _plain(text: str) -> str:
    """Lower case, straight apostrophes, one way to write Hindi (the dot under a letter is often left out)."""
    s = text.lower().replace("’", "'").replace("‘", "'").replace("_", " ").replace("़", "")
    for a, b in (("क़", "क"), ("ख़", "ख"), ("ग़", "ग"), ("ज़", "ज"), ("ड़", "ड"), ("ढ़", "ढ"), ("फ़", "फ")):
        s = s.replace(a, b)
    return " ".join(s.split())


@lru_cache(maxsize=512)
def _rx(words: str, stem: bool = False) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{words})" + (r"\w*" if stem else r"(?:'?s|es|ing|'s)?\b"), re.I)


def _found(words: str, text: str, *, stem: bool = False) -> list[str]:
    return list(dict.fromkeys(m.group(0) for m in _rx(words, stem).finditer(text))) if words else []


def _escaped(words: Iterable[str]) -> str:
    return "|".join(re.escape(w).replace(r"\ ", r"[\s-]+") for w in sorted(words, key=len, reverse=True))


# what a prompt forbids is not what its picture shows; nor are the words about camera and light, which every prompt has
_FORBIDS = re.compile(r"^\s*(?:do not|don't|never|no|avoid|without|nothing|not)\b", re.I)
_WITHOUT = re.compile(r"\b(?:no|not|without|never|nor|instead of|rather than|free of)\b[^,.;:]*", re.I)
_CRAFT_FROM = re.compile(r"(?:\.\s+|^)(?:Realistic editorial photography|Editorial still life|Handmade layered paper|Matte sculpted objects|"
                         r"The subject stands|As a film clip)\b.*", re.S)


def shown(description: str) -> str:
    """What a description or a whole picture prompt says is to be seen, without its prohibitions and its craft words."""
    text = _CRAFT_FROM.sub("", description)
    parts = [p for p in re.split(r"(?<=[.;!?])\s+|\n", text) if not _FORBIDS.match(p)]
    return _WITHOUT.sub("", " ".join(parts))


_READABLE = re.compile(
    r"\b(?:readable|legible|price tags?|banknotes?|(?:currency|rupee|bank) notes|coins?|logos?|brand names?|company names?|"
    r"(?:screens?|displays?|monitors?|charts?|tickers?|signs?|boards?|papers?|pages?|labels?) (?:that )?(?:showing|shows?|reading|reads?|saying|says?|with) "
    r"(?:the )?(?:words?|numbers?|figures?|prices?|exact prices?|text|quotes?|rates?|names?|percentages?)|"
    r"(?:the|a) (?:words?|text|slogan|headline) ['\"“‘])", re.I)


def readable(description: str) -> str:
    """What the description wants to be read in the picture ("" when nothing): never allowed in a generated picture."""
    m = _READABLE.search(_WITHOUT.sub("", description))
    return m.group(0) if m else ""


# ---- choosing the look -------------------------------------------------------------------------------------------------
_COMMON = frozenset(
    "about after again and are basics beginner beginners best better can common complete daily does easy every everyone explained first for "
    "from general good guide has have here how idea ideas important into intro introduction know learn lesson make making many more most "
    "mistakes much need new not one other our own part practice quick right rules should simple start starting step steps that the their "
    "them these things this three tips today top two using video ways what when where which who why will with without work working works "
    "you your category education educational content brand client business company services service secret secrets shocking logo "
    "celebrity dollar rupee photo photograph other unknown misc none".split())


def _own_words(*texts: str) -> tuple[str, ...]:
    out: list[str] = []
    for t in texts:
        for w in re.findall(r"[a-z][a-z-]{2,23}", _plain(t)):
            if w.strip("-") not in _COMMON and w not in out:
                out.append(w.strip("-"))
    return tuple(out)


def _stem(w: str) -> str:
    return w[:max(4, len(w) - 3)] if len(w) > 5 else w[:-1] if len(w) > 4 and w.endswith("s") else w


def _points(d: _Def, category: str, topic: str) -> float:
    pts = 4.0 * len(_found(d.strong, category)) + 0.5 * len(_found(d.weak, category))
    pts += 3.0 * len(_found(d.strong, topic)) + 1.0 * len(_found(d.weak, topic))
    return pts + 3.0 * sum(_plain(w) in topic or _plain(w) in category for w in d.hindi)


def _unrelated(at_home: tuple[str, ...], said: str) -> tuple[dict[str, str], dict[str, str]]:
    """(words that decide against a picture, words that only do so when nothing of the category is there), by world."""
    strong, soft = {}, {}
    for name, (hard, lies_about, right) in _WORLDS.items():
        if name in at_home or _found(right, said, stem=True) or _found(hard, said):
            continue
        strong[name], soft[name] = hard, lies_about
    return strong, soft


def _about(category: str, topic: str) -> tuple[str, str]:
    return _plain(category.replace(".", " ").replace("/", " ")), _IDIOM.sub(" ", _plain(topic))


_AVOID_FIRST = ("tailor", "warehouse", "carpenter", "workbench", "delivery van", "boat", "basket", "kitchen", "loaf", "crate", "chess",
                "umbrella", "hourglass", "piggy bank", "candlestick", "trading desk", "gym", "hospital", "seedling", "beach")


def _named(strong: dict[str, str], soft: dict[str, str]) -> tuple[str, ...]:
    """The unrelated things as words for a prompt or a reason (the patterns stay inside)."""
    names = [re.sub(r"\?|\\", "", w) for group in (*strong.values(), *soft.values()) for w in re.split(r"\|(?![^()]*\))", group) if "(" not in w]
    if "transport" in strong:
        names += ["delivery van", "loading bay"]
    lead = [w for w in _AVOID_FIRST if w in names]
    return tuple(dict.fromkeys([*lead, *names]))


@lru_cache(maxsize=256)
def look_for(category: str, topic: str = "") -> Look:
    """The visual world of this category; the topic decides where the category is broad ("finance", "general")."""
    cat, top = _about(category, topic)
    best = max(_LOOKS, key=lambda k: (_points(_LOOKS[k], cat, top), -list(_LOOKS).index(k)))
    said = f"{cat} {top}"
    if _points(_LOOKS[best], cat, top) > 0:
        d = _LOOKS[best]
        strong, soft = _unrelated(d.at_home, said)
        extra = tuple(w for n, (hard, _s, right) in _WORLDS.items() if n not in d.at_home
                      for w in (*_found(right, said, stem=True), *_found(hard, said)))
        return Look(key=best, label=d.label, settings=d.look["settings"], subjects=d.look["subjects"],
                    vocabulary=(*d.look["vocabulary"], *extra), usual=d.look["usual"], unrelated=_named(strong, soft), foreign=tuple(strong), near=d.at_home,
                    diagram_tags=d.look["tags"], thumbnail_ideas=d.look["thumbs"])
    return _derived(cat, top, said)


def _derived(cat: str, top: str, said: str) -> Look:
    """A category nobody described: its own place, its own tools and its own work, named by its own words."""
    from brain_nexus.media.creative.artwork import screen_prompt

    words = [w for w in (_own_words(cat) or _own_words(top))[:3] if not screen_prompt(w)]
    name = " ".join(words)
    of = f"of {name}" if name else "of this trade"
    strong, soft = _unrelated((), said)
    return Look(
        key="general", label=name or "this subject",
        settings=(
            f"The real working place {of}, seen from the entrance in soft morning daylight, tools in use in the foreground, the room "
            "opening into clear depth behind them",
            f"A tidy work surface where the daily work {of} is done, warm side light from a window on the left, the surroundings softly "
            "out of focus",
            f"A wide, calm view of the place where people meet for the work {of}, late afternoon light, one clear foreground and a quiet background"),
        subjects=(
            f"A person seen from behind is busy with the daily work {of}, in the place where it is really done",
            f"The real tools and materials {of} lie ready on their usual work surface, close view",
            f"Two hands do one careful step of the work {of}, close side view",
            f"Two people seen from behind talk over the work {of} at the place where it is done",
            f"The finished result of a day's work {of}, resting where it was made, evening light"),
        vocabulary=tuple(words), usual=(), unrelated=_named(strong, soft), foreign=tuple(strong),
        diagram_tags=("steps", "comparison", "cycle"),
        thumbnail_ideas=(f"The one tool everybody connects with the work {of}, large and clear in strong side light, its real place dark behind",),
        own_words=tuple(dict.fromkeys(_stem(w) for w in _own_words(cat, top))))


# ---- judging a picture ---------------------------------------------------------------------------------------------------
def _said_too(seen: str, text: str) -> list[str]:
    stems = {_stem(w) for w in _own_words(text) if len(w) > 4}
    return [w for w in _own_words(seen) if len(w) > 4 and _stem(w) in stems]


def _list(words: Iterable[str]) -> str:
    return ", ".join(list(dict.fromkeys(words))[:3])


def relevance(look: Look, description: str, text: str = "") -> Relevance:
    """Does this picture belong to the category, and to what is said over it? ``description`` may be a whole prompt."""
    seen = _plain(shown(description))
    if not seen:
        return Relevance(0.0, False, ("nothing is described",))
    if _DEVANAGARI.search(seen):
        return Relevance(0.0, False, ("the picture is not described in English",))
    hard, lies = ("|".join(_WORLDS[w][k] for w in look.foreign) for k in (0, 1))
    core = _found(_escaped(look.vocabulary), seen)
    if look.derived:
        core += _found("|".join(map(re.escape, look.own_words)), seen, stem=True)
    usual = [w for w in _found(_escaped(look.usual), seen) if w not in core]
    # a related world supports a picture; it never makes one alone (a boat is no picture of food)
    usual += [w for w in _found("|".join(_WORLDS[w][0] for w in look.near), seen) if w not in core and w not in usual][:1]
    wrong = _found(hard, seen)
    odd = _found(lies, seen)
    told = [w for w in _said_too(seen, _plain(text)) if w not in wrong and w not in odd]
    score = min(1.0, _CORE * len(core) + _SUPPORT * len(usual) + (_CORE * len(told) if look.derived else min(_TEXT, _TEXT * len(told))))
    if look.derived:  # only the words are known: a picture is refused for what is plainly wrong, never for what is unknown
        if (wrong or odd) and not core and not told:
            return Relevance(0.0, False, (f"shows {_list([*wrong, *odd])}, which has nothing to do with {look.label}",))
        return Relevance(max(score, OK_SCORE), True, (f"belongs to {look.label}: {_list([*core, *told])}" if core or told else
                                                      f"no rule knows how {look.label} looks: a person has to judge this picture",))
    if wrong:
        return Relevance(min(score, 0.2), False, (f"shows {_list(wrong)}, which does not belong to {look.label}",))
    if odd and not core:
        return Relevance(min(score, 0.3), False, (f"shows {_list(odd)} and nothing of {look.label}",))
    if score < OK_SCORE:
        return Relevance(score, False, (f"shows nothing that belongs to {look.label}" if not usual else
                                        f"only {_list(usual)}: that could be anywhere, not clearly {look.label}",))
    return Relevance(score, True, (f"belongs to {look.label}: {_list([*core, *usual])}",))


def own_scene(look: Look, seed: str, index: int, *, thumb: bool = False) -> str:
    """The look's own scene for one unit: another one for every unit, and another order for every piece."""
    pool = look.thumbnail_ideas if thumb and look.thumbnail_ideas else look.subjects
    more = (*look.settings, *look.thumbnail_ideas)  # a long piece has more scenes than that
    if not thumb and len(pool) <= index % (len(pool) + len(more)):
        return more[index % (len(pool) + len(more)) - len(pool)]
    return pool[(int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16) + index % (len(pool) + len(more))) % len(pool)]


def place_for(look: Look, seed: str) -> str:
    """The one place a whole piece is photographed in."""
    return look.settings[int(hashlib.sha256(f"place|{seed}".encode()).hexdigest()[:8], 16) % len(look.settings)]


def fitting(look: Look, idea: str, text: str = "", *, seed: str = "", index: int = 0, thumb: bool = False) -> str:
    """The script's picture idea when it belongs to the category; the look's own scene for this unit when it does not."""
    if idea.strip() and relevance(look, idea, text).ok and not readable(idea):
        return idea.strip()
    return own_scene(look, seed, index, thumb=thumb)


__all__ = ["OK_SCORE", "Look", "Relevance", "fitting", "look_for", "own_scene", "place_for", "readable", "relevance", "shown"]

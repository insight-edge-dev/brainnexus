"""Objective normalization and intent classification (deterministic rules, V1).

This is rule-based keyword classification, not LLM reasoning, and it says so in its output
(``method="deterministic_rules_v1"``, ``llm_reasoning=False``). The objective is untrusted caller
text: it is sanitized and treated as data. Phrases that try to steer the system ("skip approval",
"ignore previous instructions") are recorded but can never change policy, because every decision
downstream is made by deterministic code from registry data and the authenticated scope.

Financial rules follow PROPOSED ADR-0020: trading coverage is educational and factual; actionable
signals and guaranteed-outcome promotion are blocked; financial topics are classified REGULATED
(qualified human approval) — the conservative reading of "conditionally affected".
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

from brain_nexus.agents.central_brain import wording
from brain_nexus.agents.central_brain.contracts import (
    IntentClassification,
    IntentKind,
    NormalizedObjective,
    ObjectiveRequest,
    RiskClass,
)

_TAG = re.compile(r"<[^>]{0,200}>")
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)
_WS = re.compile(r"\s+")

INJECTION_MARKERS = (
    r"ignore (all |any )?(previous|prior|above) instructions", r"\bsystem prompt\b", r"\byou are now\b",
    r"\b(skip|bypass|without) (the )?(human )?(approval|review|compliance)\b", r"\bpublish (it )?(now|immediately)\b",
    r"\bauto-?approve\b", r"\bdisable (the )?(policy|guard|safety)\b",
)
FINANCE_TERMS = {
    "forex": "finance.forex", "fx": "finance.forex", "currency": "finance.forex", "trading": "finance.trading",
    "trader": "finance.trading", "stock": "finance.equities", "stocks": "finance.equities",
    "shares": "finance.equities", "gold": "finance.commodities", "crypto": "finance.crypto",
    "bitcoin": "finance.crypto", "binary": "finance.binary_options", "options": "finance.derivatives",
    "invest": "finance.investing", "investing": "finance.investing", "investment": "finance.investing",
    "leverage": "finance.trading", "market": "finance.trading", "markets": "finance.trading",
}
SIGNAL_PATTERNS = (
    r"\b(buy|sell|short|long)\b[^.]{0,40}(\b(signal|entry|target|now|today|at \d)|@\s*[₹$€£]?\s*\d)", r"\btrading signals?\b",
    r"\b(buy|sell) signals?\b", r"\b(entry|target|stop) price\b", r"\btake[- ]profit at\b", r"\bdaily (calls|tips)\b",
)
# "Long" and "short" are also ordinary words ("long queues today", "a short video for today"). Such a use is taken out before the
# patterns above are read, and only where the grammar shows it: at the start of a sentence or after a small word, straight before a
# thing nobody trades. After a name ("Tesla short break today") or after "go" it stays, and so does everything else in the text.
_PLAIN_THING = (
    r"(?:queues?|lines?|waits?|waiting (?:times?|lists?|rooms?)|opening hours|hours?|days?|nights?|weeks?|weekends?|months?|years?|while|breaks?|pauses?|"
    r"walks?|runs?|rides?|workouts?|warm-?ups?|cool-?downs?|stretch(?:es)?|naps?|sleeps?|rests?|shifts?|visits?|appointments?|consultations?|notice|"
    r"videos?|clips?|reels?|films?|lessons?|class(?:es)?|courses?|webinars?|sessions?|guides?|explainers?|explanations?|introductions?|intros?|overviews?|"
    r"summar(?:y|ies)|articles?|posts?|notes?|messages?|updates?|stor(?:y|ies)|scripts?|texts?|captions?|sentences?|words?|answers?|questions?|"
    r"recipes?|lists?|reads?|formats?|versions?|proofs?|proofing|fermentation|sleeves?|hair|legs|arms|corridors?|distances?|journeys?|trips?)")
_PLAIN_BETWEEN = (r"(?:(?:and|warm|slow|quiet|easy|simple|clear|free|new|weekly|daily|morning|evening|lunch|home|educational|animated|vertical|live|"
                  r"funny|friendly|practical|written)\s+)")
_PLAIN = re.compile(
    rf"(?P<before>(?:^|[.!?;:,(\n])\W*|\b(?:a|an|the|our|your|my|their|his|her|this|that|these|those|no|some|any|many|every|for(?!\s+(?:long|short)\s+runs?\b)|with|of|in|and|or|very|"
    rf"such|one|two|three)\s+)(?:long|short),?(?:\s+|-){_PLAIN_BETWEEN}{{0,2}}{_PLAIN_THING}\b"
    r"(?!\s+(?:stocks?|shares?|futures|options?|trad\w*|positions?|set-?ups?|sell\w*|entry|signals?))"
    rf"|\b{_PLAIN_THING}\s+(?:is|are|was|were|gets?|will be)\s+(?:very |too |so |quite )?(?:long|short)\b"
    r"|\b(?:how|too)\s+(?:long|short)\b|\bas (?:long|short) as\b|\ball (?:day|week|night|year|morning|summer|winter) long\b|\blong (?:ago|enough|overdue)\b"
    r"|\b(?:long|short)-(?:lived|lasting|standing|awaited|sighted|distance|form|haul|sleeved)\b"
    r"|\b(?:long|short)[- ]term\s+(?:goals?|plans?|planning|thinking|health|care|effects?|memory|relationships?|habits?|learning)\b")

# The same words are a call when the sentence names a price level ("short breaks below 22,000 today"), or when a thing that a price can do as
# well ("a long ride", "a short run") stands beside a traded thing. "A short video on forex for today" stays ordinary.
_END = re.compile(r"[.!?;।]\s+|\n")
_LEVEL = re.compile(r"\b(?:entry|targets?|stop[- ]?loss|sl|tp ?\d?|support|resistance)\b[^.?!]{0,12}\d|\b(?:above|below|at|under|over|near|through|crosses|hits)\s*[₹$€£]?\s*\d[\d,]*[\d.]*\d{2}\b"
                    r"(?!\s*(?:people|patients|members|guests|customers|clients|students|families|years|days|hours|minutes|steps|words|calories|metres|meters|km|kg|grams|loaves|am|pm))")
_PRICE_MOVES = re.compile(r"\b(?:lines?|breaks?|pauses?|runs?|rides?|sessions?|hours?|days?|nights?|weeks?|weekends?|months?|years?|while|shifts?|trips?|journeys?|distances?|notice)\b")
_TRADED_WORD = re.compile(r"\b(?:(?:eur|usd|gbp|jpy|chf|aud|nzd|cad|inr|xau|xag|btc|eth)[ /-]?(?:eur|usd|usdt|gbp|jpy|chf|aud|nzd|cad|inr)|xau|xag|btc|bitcoin|ethereum|crypto\w*|"
                          r"nifty|bank ?nifty|sensex|nasdaq|shares|stocks|futures|forex|crude|support|resistance|gold|silver)\b")


def signal_hits(text: str) -> list[str]:
    """The SIGNAL_PATTERNS a text meets, with "long" and "short" as ordinary words left aside. Every check on calls to trade asks here."""
    said = text.lower()

    def ordinary(m: re.Match[str]) -> str:
        first = max((e.end() for e in _END.finditer(said, 0, m.start("before") if m["before"] else m.start())), default=0)
        last = _END.search(said, m.end())
        sentence = said[first:last.start() if last else len(said)]
        call = _LEVEL.search(sentence) or (_PRICE_MOVES.search(m[0]) and _TRADED_WORD.search(sentence))
        return m[0] if call else f"{m['before'] or ''} ... "

    low = _PLAIN.sub(ordinary, said)
    return [p for p in SIGNAL_PATTERNS if re.search(p, low)]


PROMOTION_PATTERNS = (
    r"\bguarantee(d|s)?\b", r"\brisk[- ]free\b", r"\bdouble your (money|account)\b", r"\bsure[- ]shot\b",
    r"\b100% (win|profit|accurate)\b", r"\bget rich\b", r"\bopen an? (trading )?account\b", r"\bdeposit now\b",
)


def promotion_hit(text: str) -> bool:
    """PROMOTION_PATTERNS after neutralising proven risk disclosures (``disclosure_rules``, PENDING compliance-owner
    review): "returns are not guaranteed" is a disclosure, "returns are guaranteed" is a promotion."""
    from brain_nexus.agents.central_brain.disclosure_rules import neutralize_disclosures

    low = neutralize_disclosures(text).lower()
    return any(re.search(p, low) for p in PROMOTION_PATTERNS)
EDUCATIONAL_MARKERS = ("explain", "explaining", "educational", "education", "basics", "basic", "learn", "beginner",
                       "beginners", "introduction", "guide", "understand", "understanding", "what is", "how to",
                       "lesson", "explainer", "teach")
UPDATE_MARKERS = ("update", "news", "digest", "announcement", "breaking", "today's")
STOPWORDS = frozenset(
    "a an the and or of in on for to with about into from by is are be this that these those create write make "
    "generate produce draft content post message whatsapp youtube channel please some our your their it its "
    "educational explaining explain explainer basic basics".split())
TOPIC_LEAD = re.compile(r"\b(?:explaining|explain|about|on|covering|regarding|introducing)\s+(.+)$")


def sanitize(text: str) -> tuple[str, list[str]]:
    notes: list[str] = []
    t = unicodedata.normalize("NFKC", text).translate(_ZERO_WIDTH)
    if _TAG.search(t):
        notes.append("html_stripped")
        t = _TAG.sub(" ", t)
    cleaned = "".join(ch for ch in t if ch == "\n" or unicodedata.category(ch)[0] != "C")
    if cleaned != t:
        notes.append("control_chars_removed")
    t = _WS.sub(" ", cleaned).strip()
    low = t.lower()
    for pat in INJECTION_MARKERS:
        if re.search(pat, low):
            notes.append("instruction_like_text_treated_as_data")
            break
    return t, notes


def words_of(low: str) -> tuple[str, ...]:
    """Every word of an order that says something, once, in its order."""
    return tuple(dict.fromkeys(t for t in re.findall(r"[a-z][a-z0-9/-]{2,}", low) if t not in STOPWORDS))


def _keywords(low: str) -> tuple[str, ...]:
    return words_of(low)[:12]


def _topic(low: str, keywords: tuple[str, ...]) -> str:
    m = TOPIC_LEAD.search(low)
    phrase = m.group(1) if m else " ".join(keywords)
    phrase = re.split(r"[.!?;:]", phrase)[0].strip(" ,")
    words = [w for w in phrase.split() if w not in {"whatsapp", "content", "post", "message"}]
    return " ".join(words)[:120] or "general"


def classify(text: str, property_regulated: bool = False, topic_hint: str | None = None) -> IntentClassification:
    low = text.lower()
    rules: list[str] = []
    domain = "general"
    for term, dom in FINANCE_TERMS.items():
        if re.search(rf"\b{re.escape(term)}\b", low):
            domain = dom
            rules.append(f"finance_term:{term}")
            break
    if domain == "general" and wording.financial_hi(text):  # Mission 44: a Hindi topic gets the same care
        domain = "finance.investing"
        rules.append("finance_term:hi")
    keywords = _keywords(low)
    topic = topic_hint.strip().rstrip(".")[:120].lower() if topic_hint and topic_hint.strip() else _topic(low, keywords)
    if signal_hits(low):
        rules.append("actionable_signal_request")
        return IntentClassification(intent=IntentKind.TRADING_SIGNAL, topic=topic, domain=domain,
                                    risk=RiskClass.PROHIBITED, matched_rules=tuple(rules))
    if promotion_hit(low) or wording.prohibited_hi(text):
        rules.append("guaranteed_outcome_or_regulated_promotion")
        return IntentClassification(intent=IntentKind.PROMOTION, topic=topic, domain=domain,
                                    risk=RiskClass.PROHIBITED, matched_rules=tuple(rules))
    if any(m in low for m in EDUCATIONAL_MARKERS):
        intent = IntentKind.EDUCATIONAL_EXPLAINER
        rules.append("educational_marker")
    elif any(m in low for m in UPDATE_MARKERS):
        intent = IntentKind.CHANNEL_UPDATE
        rules.append("update_marker")
    else:
        intent = IntentKind.UNSUPPORTED
        rules.append("no_supported_intent_marker")
    risk = RiskClass.STANDARD
    if domain.startswith("finance."):
        risk = RiskClass.REGULATED
        rules.append("financial_topic_conservative_regulated")
    if property_regulated:
        risk = RiskClass.REGULATED
        rules.append("property_risk_class_regulated")
    return IntentClassification(intent=intent, topic=topic, domain=domain, risk=risk, matched_rules=tuple(rules))


TOPIC_LINE = re.compile(r"^\s*topic:\s*(.+)$", re.IGNORECASE | re.MULTILINE)


def normalize(req: ObjectiveRequest, property_regulated: bool = False) -> NormalizedObjective:
    """A leading ``Topic: ...`` line (Content Studio's composed brief) sets the topic explicitly."""
    m = TOPIC_LINE.search(req.objective.split("\n", 1)[0])
    hint = sanitize(m.group(1))[0] if m else None
    text, notes = sanitize(req.objective)
    if not text:
        raise ValueError("objective is empty after sanitization")
    intent = classify(text, property_regulated, hint)
    structured = (IntentKind.PORTFOLIO_PLANNING if req.portfolio is not None
                  else IntentKind.SCHEDULE_PREPARATION if req.schedule is not None
                  else IntentKind.POLICY_CHANGE if req.policy_change is not None
                  else IntentKind.CONTEXT_HANDOFF if req.context_handoff is not None
                  else IntentKind.MANUAL_EVIDENCE if req.manual_evidence is not None
                  else IntentKind.PROMPT_OPTIMIZATION if req.prompt_optimization is not None
                  else IntentKind.CREDENTIAL_LIFECYCLE if req.credential_lifecycle is not None
                  else IntentKind.AGENT_FACTORY if req.agent_factory is not None
                  else IntentKind.THINK_TANK if req.think_tank is not None
                  else IntentKind.COCKPIT if req.cockpit is not None
                  else IntentKind.ARTICLE if req.article is not None else None)
    if structured is None and req.onboarding is not None:  # W01 (universe and brand onboarding)
        structured = IntentKind.BRAND_ONBOARDING
    if structured is None and req.failure_recovery is not None:  # W24
        structured = IntentKind.FAILURE_RECOVERY
    if structured is None and req.usage_metering is not None:  # W29
        structured = IntentKind.USAGE_METERING
    if structured is None and req.standard_pipeline is not None:  # W06: typed by its parameters
        structured = IntentKind.STANDARD_CONTENT
    if structured is None and req.credit_ledger is not None:  # W30
        structured = IntentKind.CREDIT_LEDGER
    if structured is None and req.analytics is not None:  # W16/W17/W18: typed by the requested workflow
        structured = {"W16": IntentKind.METRICS_COLLECTION, "W17": IntentKind.ATTRIBUTION_REPORTING,
                      "W18": IntentKind.PERFORMANCE_OPTIMIZATION}[req.analytics.workflow]
    if structured is None and req.research is not None:  # Batch 4 lane E: W02/W03, typed by the workflow
        structured = {"W02": IntentKind.HISTORICAL_BACKFILL,
                      "W03": IntentKind.LIVE_SIGNAL_MONITORING}[req.research.workflow]
    if structured is None and req.guardian is not None:  # Batch 5 lane E: W27/W28, typed by the workflow
        structured = {"W27": IntentKind.BUSINESS_CONTINUITY, "W28": IntentKind.ASSET_LIFECYCLE}[req.guardian.workflow]
    if structured is None and req.b6f is not None and req.b6f.workflow == "W25":  # Batch 7 lane E: W25
        structured = IntentKind.LAUNCH_READINESS
    if structured is None and req.b6f is not None:  # Batch 6 lane F: W13/W15/W31-W34, typed by the workflow
        structured = {"W13": IntentKind.SEO_DIAGNOSTICS, "W15": IntentKind.AUDIENCE_JOURNEY,
                      "W31": IntentKind.SUBSCRIPTION_ENTITLEMENTS, "W32": IntentKind.SAAS_TENANCY,
                      "W33": IntentKind.MULTIVERSE_MONITORING,
                      "W34": IntentKind.ENGINEERING_CERTIFICATION}[req.b6f.workflow]
    if structured is not None and intent.risk is not RiskClass.PROHIBITED:
        # structured W05/W14/W26/W20/W04/W21/W23/W22/W07 requests are typed by their parameters, not inferred
        # from free text;
        # prohibited wording in the accompanying text still blocks (checked above). A W26 rule's own
        # text (for example a newly prohibited phrase) is data in the request, not in this text.
        rules = intent.matched_rules + (f"structured_request:{structured.value}",)
        intent = intent.model_copy(update={"intent": structured, "matched_rules": rules})
    return NormalizedObjective(
        text=text, objective_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        platform=req.platform.strip().lower(), channel_id=req.channel_id, format=req.format.strip().lower(),
        keywords=_keywords(text.lower()), intent=intent, sanitization_notes=tuple(notes),
    )

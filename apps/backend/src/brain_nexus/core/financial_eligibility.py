"""May exactly this piece go out in these countries, on this platform, in this language? (Mission 47, PROPOSED ADR-0081; beyond RC4, pre-T00)

One question, one answer: ``eligible(conn, piece)`` gathers what is on record and ``decide(piece, facts)`` answers. It covers the financial rules;
the property, the account, the limits and the approval of the ordinary way out are asked by the publishing gate as before.

``BLOCKED``: never, whatever is on record: promised or invented results, misleading claims, advice for one person. ``HELD``: something is
missing; every missing thing is named with who can bring it. ``ELIGIBLE``: the financial rules do not stand in the way.

**Education, news, analysis and commentary** need no extra person: the notice, the rules of the platform and the separate compliance check, as every
financial piece today. Once part 6 of the amendment is in force they go by themselves under an approved policy, analysis where the record of the
country allows it; otherwise the approval of a person, as today, is enough.

**Signals, recommendations and promotions** do not go out while part 6 is not accepted (the rule of today). Afterwards every point of it is asked:
country, licence, responsible name, audience, platform, policy, notice, current market data, the approval of a qualified person (of the piece, or
of the policy within half a year where the country says so), and the separate compliance check.

No platform we publish to can limit its viewers to countries (``LIMITS_COUNTRIES`` is empty). So everybody can see the piece: every country it is
aimed at has to be on record, and no country on record may have rules that also reach viewers elsewhere or that ask for a limited audience. "Not
known" counts as yes.

This is no legal advice and no statement about the law of any country. It reads what named people recorded.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain.financial_classes import BY_COUNTRY, RANK, REGULATED, ROUTINE, classify
from brain_nexus.core import amendments, finance_records, market_data
from brain_nexus.core import signal_values as S

LIMITS_COUNTRIES: frozenset[str] = frozenset()  # a platform enters only with proof that it keeps other countries out
POLICY_DAYS = 183  # part 6: a policy a qualified person approved stands in for single approvals for six months at most
BLOCKED, HELD, ELIGIBLE = "BLOCKED", "HELD", "ELIGIBLE"
OWNER, PLATFORM, CLIENT, WRITER = "owner", "platform", "client", "writer"
WHY: dict[str, tuple[str, str]] = {  # code: (sentence, who can bring what is missing)
    "ALWAYS_BLOCKED": ("It promises a result, claims results nobody can show, or misleads. That never goes out.", WRITER),
    "PERSONAL_ADVICE": ("It advises one person about their own money. The platform does not do that.", WRITER),
    "LANGUAGE_NOT_COVERED": ("The rules do not cover this language yet, so nobody can say what kind of text it is.", PLATFORM),
    "AMENDMENT_NOT_ACCEPTED": ("The change of the specification for financial content is not accepted. The rule of today stays: this kind of content does not go out.", OWNER),
    "COUNTRY_MISSING": ("Nobody said for which countries this piece is meant.", WRITER),
    "COUNTRY_NOT_VERIFIED": ("The rules of this country are not on record.", PLATFORM),
    "COUNTRY_ENDED": ("The record of this country is over or was withdrawn.", PLATFORM),
    "COUNTRY_NOT_THIS_KIND": ("The record of this country does not allow this kind of content.", PLATFORM),
    "COUNTRY_NOT_THIS_INSTRUMENT": ("The record of this country does not cover this kind of instrument, or nobody said which one it is.", PLATFORM),
    "COUNTRY_NOT_THIS_LANGUAGE": ("The record of this country does not cover this language.", PLATFORM),
    "AUDIENCE_WORLDWIDE": ("Everybody in the world can see it on this platform, and the rules of this country also reach viewers elsewhere, or nobody knows whether they do.", PLATFORM),
    "AUDIENCE_NOT_LIMITED": ("The rules of this country ask for a limited audience, or nobody knows whether they do. This platform cannot keep other people out.", PLATFORM),
    "LICENCE_MISSING": ("There is no licence or registration on record for this country, this kind of content and this kind of instrument.", CLIENT),
    "RESPONSIBLE_NOT_NAMED": ("The piece does not name the licensed person or company that answers for it.", WRITER),
    "PLATFORM_RULES_NOT_KNOWN": ("Nobody has recorded and approved lately what the official rules of this platform ask for.", CLIENT),
    "PLATFORM_NO_CALLS": ("Nobody has recorded that the rules of this platform allow this kind of financial content.", CLIENT),
    "POLICY_MISSING": ("There is no approved policy for financial content in this language.", PLATFORM),
    "NOTICE_MISSING": ("There is no approved notice for financial content in this language.", PLATFORM),
    "NOTICE_NOT_IN_TEXT": ("The approved notice is not in the text, word for word.", WRITER),
    "SIGNAL_NOT_RECORDED": ("It contains a call to trade that is not recorded as a signal with all its values.", WRITER),
    "QUALIFIED_APPROVAL_MISSING": ("A qualified person has to approve exactly this text. The record of the country asks for it, or does not say that a policy is enough.", CLIENT),
    "PERSON_APPROVES": ("No policy or country record releases this kind of piece by itself. As today, a person approves it.", CLIENT),
    "COMPLIANCE_NOT_PASSED": ("The separate compliance check has not passed exactly this text.", PLATFORM),
    **{k: (v, PLATFORM) for k, v in market_data.SENTENCE.items()}, **{k: (v, WRITER) for k, v in S.SENTENCE.items()}}


@dataclass(frozen=True)
class Reason:
    code: str
    country: str | None = None

    def as_dict(self) -> dict[str, Any]:
        said, who = WHY[self.code]
        return {"code": self.code, "country": self.country, "text": said, "who": who}


@dataclass(frozen=True)
class Answer:
    decision: str
    reasons: tuple[Reason, ...] = ()
    group: str = "prohibited"
    acceptance: str | None = None

    @property
    def eligible(self) -> bool:
        return self.decision == ELIGIBLE

    @property
    def codes(self) -> list[str]:
        return list(dict.fromkeys(r.code for r in self.reasons))

    def as_dict(self) -> dict[str, Any]:
        return {"decision": self.decision, "group": self.group, "reasons": [r.as_dict() for r in self.reasons]}


@dataclass(frozen=True)
class Piece:
    tenant_id: str
    brand_id: str
    platform: str
    language: str
    countries: tuple[str, ...]
    text: str                                       # exactly what goes out, with its notice
    asset_class: str | None = None
    signal: Mapping[str, Any] | None = None         # the values of the recorded signal this text was written from
    quote: market_data.Quote | None = None
    responsible: str | None = None
    declared: str | None = None                     # what a model or a person called it; only ever makes it stricter
    compliance_passed: bool = False                 # the separate compliance check about exactly this text
    approvals: tuple[Mapping[str, Any], ...] = ()   # {"asset_sha256", "qualification_stated", "valid_until"}: people who approved this text
    approval_id: Any = None


@dataclass(frozen=True)
class Facts:
    now: datetime
    acceptance: str | None = None
    countries: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # finance_records.countries: {"state", "value"}
    licences: tuple[Mapping[str, Any], ...] = ()
    platform_refusal: bool = True
    platform_calls: str | None = None
    policies: tuple[Mapping[str, Any], ...] = ()                              # {"category", "decided_at", "valid_until", "qualification_stated"}
    notice: str | None = None
    data_record: Mapping[str, Any] | None = None
    fresh_s: Mapping[str, int] = field(default_factory=lambda: market_data.FRESH_S)


def _when(v: Any) -> datetime | None:
    if isinstance(v, str):
        v = datetime.fromisoformat(v.replace("Z", "+00:00"))
    return v if v is None or v.tzinfo else v.replace(tzinfo=timezone.utc)


def _live(p: Mapping[str, Any], now: datetime) -> bool:
    return (end := _when(p.get("valid_until"))) is None or end > now


def _value(f: Facts, cc: str) -> Mapping[str, Any]:
    return (f.countries.get(cc) or {}).get("value") or {}


def _country(cc: str, piece: Piece, kinds: frozenset[str], f: Facts, asset: str | None) -> Iterable[str]:
    state = (f.countries.get(cc) or {}).get("state", "draft")
    if state != "authorized":
        yield "COUNTRY_NOT_VERIFIED" if state == "draft" else "COUNTRY_ENDED"
        return
    v = _value(f, cc)
    if any(v["kinds"].get(k) not in ("each_piece", "policy") for k in kinds):
        yield "COUNTRY_NOT_THIS_KIND"
    if asset is None or asset not in v["asset_classes"]:
        yield "COUNTRY_NOT_THIS_INSTRUMENT"
    if piece.language not in v["languages"]:
        yield "COUNTRY_NOT_THIS_LANGUAGE"


def _licence(cc: str, piece: Piece, need: frozenset[str], f: Facts, asset: str | None) -> Iterable[str]:
    fits = [x for x in f.licences if x["country"] == cc and need <= set(x["kinds"]) and asset in x["asset_classes"]]
    if need and not fits:
        yield "LICENCE_MISSING"
    elif need and not any(piece.responsible and x["holder"] in piece.responsible and piece.responsible in piece.text for x in fits):
        yield "RESPONSIBLE_NOT_NAMED"


def _audience(piece: Piece, f: Facts) -> Iterable[Reason]:
    """Who else can see it. Every country somebody wrote something down about is asked, not only those the piece is aimed at."""
    if piece.platform in LIMITS_COUNTRIES:
        return
    for cc in sorted(f.countries):
        if _value(f, cc).get("reaches_viewers_elsewhere") != "no":
            yield Reason("AUDIENCE_WORLDWIDE", cc)
        if _value(f, cc).get("limited_audience") != "no":
            yield Reason("AUDIENCE_NOT_LIMITED", cc)


def _approved(piece: Piece, f: Facts, *, qualified: bool) -> bool:
    sha = S.fingerprint(piece.text)
    return any(a["asset_sha256"] == sha and (a.get("qualification_stated") or not qualified) and _live(a, f.now) for a in piece.approvals)


def _under_policy(piece: Piece, f: Facts, kinds: frozenset[str]) -> bool:
    """Every country the piece is aimed at says that an approved policy is enough for this kind."""
    return bool(piece.countries) and all(_value(f, cc).get("kinds", {}).get(k) == "policy" for cc in piece.countries for k in kinds)


def decide(piece: Piece, f: Facts) -> Answer:
    """The whole rule, in its order. No database, no clock of its own."""
    c = classify(piece.text, language=piece.language, model=piece.declared, notices=(f.notice,) if f.notice else ())
    if not c.readable:
        return Answer(BLOCKED, (Reason("LANGUAGE_NOT_COVERED"),), c.group)
    never = [Reason(code) for g, code in (("prohibited", "ALWAYS_BLOCKED"), ("personal_advice", "PERSONAL_ADVICE")) if g in c.found]
    if never:
        return Answer(BLOCKED, tuple(never), c.group)
    groups = c.found
    if piece.signal is not None:  # the analysis inside a signal is part of the signal
        groups = (groups | {"trading_signal"}) - BY_COUNTRY - ROUTINE - {"recommendation"}
    group = max(groups, key=RANK.__getitem__)
    regulated = groups & REGULATED
    asset = piece.signal["asset_class"] if piece.signal is not None else piece.asset_class
    policy = [p for p in f.policies if p.get("category") == "financial" and _live(p, f.now)]
    out: list[Reason] = []
    if regulated:
        if f.acceptance is None:
            out.append(Reason("AMENDMENT_NOT_ACCEPTED"))
        if not piece.countries:
            out.append(Reason("COUNTRY_MISSING"))
        for cc in piece.countries:
            out += [Reason(x, cc) for x in _country(cc, piece, regulated, f, asset)]
        out += _audience(piece, f)
        for cc in piece.countries:
            out += [Reason(x, cc) for x in _licence(cc, piece, regulated | (groups & set(_value(f, cc).get("licence_for", ()))), f, asset)]
    else:
        for cc in piece.countries:
            v = _value(f, cc)  # a country without a record says nothing about these kinds
            if any(v.get("kinds", {}).get(k) == "not_allowed" for k in groups):
                out.append(Reason("COUNTRY_NOT_THIS_KIND", cc))
            out += [Reason(x, cc) for x in _licence(cc, piece, groups & set(v.get("licence_for", ())), f, asset)]
    if f.platform_refusal:
        out.append(Reason("PLATFORM_RULES_NOT_KNOWN"))
    if regulated:
        if f.platform_calls != "allowed":
            out.append(Reason("PLATFORM_NO_CALLS"))
        if not policy:
            out.append(Reason("POLICY_MISSING"))
        if not f.notice:
            out.append(Reason("NOTICE_MISSING"))
    if f.notice and f.notice not in piece.text:
        out.append(Reason("NOTICE_NOT_IN_TEXT"))
    if piece.signal is not None:
        v = piece.signal
        out += [Reason(x) for x in (*S.value_problems(v, f.now, f.fresh_s), *S.text_problems(v), *market_data.problems(piece.quote, S.ask_of(v), f.data_record, f.now, f.fresh_s), *S.price_problems(v, piece.quote))]
    elif regulated & {"trading_signal", "recommendation"}:
        out += [Reason("SIGNAL_NOT_RECORDED"), Reason("MARKET_DATA_MISSING")]
    if regulated:
        recent = any(p.get("qualification_stated") and (at := _when(p.get("decided_at"))) and at > f.now - timedelta(days=POLICY_DAYS) for p in policy)
        if not _approved(piece, f, qualified=True) and not (recent and _under_policy(piece, f, regulated)):
            out.append(Reason("QUALIFIED_APPROVAL_MISSING"))
    elif f.acceptance is not None and not _approved(piece, f, qualified=False):
        strict = any(_value(f, cc).get("kinds", {}).get(k) == "each_piece" for cc in piece.countries for k in groups)
        if not policy or strict or groups & BY_COUNTRY and not _under_policy(piece, f, groups & BY_COUNTRY):
            out.append(Reason("PERSON_APPROVES"))
    if not piece.compliance_passed:
        out.append(Reason("COMPLIANCE_NOT_PASSED"))
    return Answer(HELD if out else ELIGIBLE, tuple(out), group, f.acceptance)


# ---- what is on record --------------------------------------------------------------------------------------------------------------------
def reference(a: Any) -> str | None:
    """How a record names the acceptance it relied on."""
    return None if a is None else str(getattr(a, "decision_sha256", None) or a)[:200]


def notice(conn: Connection, tenant: str, brand: str, language: str) -> str | None:
    """The approved notice (``core.compliance_notices``, media part). Without that part there is none."""
    try:
        from brain_nexus.core.compliance_notices import notice_in_force
    except ImportError:
        return None
    return notice_in_force(conn, tenant, brand, "financial", language).text


def policies(conn: Connection, tenant: str, brand: str, language: str) -> tuple[Mapping[str, Any], ...]:
    """The approved policies (``core.compliance_policies``, governance part). Without that part there are none."""
    try:
        from brain_nexus.core.compliance_policies import in_force
    except ImportError:
        return ()
    return tuple(in_force(conn, tenant, brand, "financial", language))


def _platform(conn: Connection, piece: Piece) -> tuple[bool, str | None]:
    from brain_nexus.publishing import platform_rules as R

    if R.refusal(conn, piece.tenant_id, piece.brand_id, piece.platform, piece.approval_id) is not None:
        return True, None
    found = R.entries(conn, piece.tenant_id, piece.brand_id, [piece.platform])
    return False, found[(piece.platform, "content")][0]["value"].get("trading_calls")


def gather(conn: Connection, piece: Piece) -> Facts:
    """``conn`` is in the scope of the client and the brand."""
    now = conn.execute(text("SELECT clock_timestamp()")).scalar_one()
    no_rules, calls = _platform(conn, piece)
    return Facts(now, reference(amendments.accepted(conn, amendments.FINANCIAL)), finance_records.countries(conn, now), tuple(finance_records.licences(conn, piece.tenant_id, piece.brand_id, now)),
                 no_rules, calls, policies(conn, piece.tenant_id, piece.brand_id, piece.language), notice(conn, piece.tenant_id, piece.brand_id, piece.language),
                 finance_records.data_source(conn, piece.quote.source_key, now) if piece.quote and not piece.quote.test else None, finance_records.freshness(conn, now))


def eligible(conn: Connection, piece: Piece) -> Answer:
    """The one question every way out asks, in the transaction of the action."""
    return decide(piece, gather(conn, piece))


__all__ = ["Answer", "BLOCKED", "ELIGIBLE", "Facts", "HELD", "LIMITS_COUNTRIES", "POLICY_DAYS", "Piece", "Reason", "WHY", "decide", "eligible", "gather", "notice", "policies", "reference"]

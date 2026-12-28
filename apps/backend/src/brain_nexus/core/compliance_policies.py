"""Rules for the words of a piece, by subject, language and brand (Mission 47, PROPOSED ADR-0080; migration 0129).

* A Super Admin writes a version; a named person of the platform's team approves exactly this version, with role and reason. For financial content that is
  another person than the author. Only then it is in force. The newest approved version counts; when it is ended or over, nothing takes its place by itself.
* Rules for everybody, for a client and for a brand add up. The strictest answer counts.
* What the program always refuses (hints to trade, promised results, personal advice) is checked on the original words and never loosened: an
  allowed phrase of a policy only makes an exception from a forbidden phrase of a policy.
* The required sentence itself is not kept here (``required_notice`` asks where it is approved). Without approved words a piece waits.
* A regulated claim is never decided here. It is listed for the qualified person: what was found, where, under which rule.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, is_client, is_platform_admin, operator_tenant, row
from brain_nexus.core.commercial.common import now_utc, words
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.infra.db import Database

FINANCIAL, GENERAL = "financial", "general"
REVIEWER = "financial_reviewer"
BUILT_IN = {"signal": "a hint to buy or sell something", "guarantee": "a promised result", "promotion": "a misleading promise",
            "prediction": "a forecast of the market", "call_to_action": "a request to act in financial content", "personal_advice": "advice for the reader's own money",
            "hindi": "a phrase that is never allowed in Hindi"}
_MARK = "\u0900-\u097f"
# A figure beside a result, and what only a licensed firm may say. Found: a qualified person decides, whatever a policy says (PROPOSED list).
_RESULT = "returns?|profits?|gains?|yields?|interest|dividends?|losses|roi|cagr|रिटर्न|मुनाफ|लाभ|ब्याज|फायद|डिविडेंड|नुकसान"
_FIGURE = r"(?:[₹$€£]\s?\d|\d[\d,.]*\s?(?:%|percent|per cent|प्रतिशत|फीसदी|गुना|times\b))"
REGULATED = tuple(re.compile(p, re.IGNORECASE) for p in (
    rf"(?:{_RESULT})[^.!?।\n]{{0,60}}{_FIGURE}", rf"{_FIGURE}[^.!?।\n]{{0,60}}(?:{_RESULT})",
    r"\b(?:sebi|rbi|irdai|amfi|fca|finra)\b[^.!?\n]{0,30}\b(?:registered|approved|licen[sc]ed|certified)\b", r"\btax[- ]?free\b", r"\bcapital protect(?:ed|ion)\b",
    r"(?:सेबी|आरबीआई)[^.!?।\n]{0,30}(?:पंजीकृत|रजिस्टर्ड|स्वीकृत|मान्यता)", r"टैक्स[- ]?फ्री|कर[- ]?मुक्त"))


def plain(s: str) -> str:
    """For comparing words: one form of every letter, no invisible characters, one space, small letters."""
    t = unicodedata.normalize("NFKC", s)
    return " ".join("".join(c for c in t if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf")).split()).casefold()


def _spans(said: str, phrase: str, *, whole: bool) -> list[tuple[int, int]]:
    """``whole``: only as complete words. A forbidden Hindi phrase is also found with an ending on it."""
    p = plain(phrase)
    if not p:
        return []
    deva = bool(re.search(f"[{_MARK}]", p))
    edge = f"[\\w{_MARK}]"
    pat = re.escape(p) if deva and not whole else f"(?<!{edge}){re.escape(p)}(?!{edge})"
    return [m.span() for m in re.finditer(pat, said)]


def _other_lane(name: str) -> Any:
    """A module that is developed beside this one, or None. A module that is there and broken is an error, not a missing one."""
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as e:
        if e.name != name:
            raise
        return None


# ---- the kind of a financial text: a seam -----------------------------------------------------------------------------------------
ROUTINE_KINDS = frozenset({"education", "market_news"})

# What a text has to name before the kinds of financial content mean anything in a piece about another subject (PROPOSED list). Everyday words are left out:
# "share this", "in stock", "farmers market", "free returns", a gold ring, a price in rupees. In a financial piece everything is judged, without this list.
_JEWEL = r"(?:jewel|ring|chain|coin|ornament|bangle|necklace|earring|bracelet|plated|medal|colou?r)"
_TRADED = re.compile(
    r"\b(?:(?:eur|usd|gbp|jpy|chf|aud|nzd|cad|inr|xau|xag|btc|eth)[ /-]?(?:eur|usdt?|gbp|jpy|chf|aud|nzd|cad|inr)|xau|xag|btc|eth|bitcoins?|ethereum|crypto\w*|(?:bank ?)?nifty|sensex|"
    r"nasdaq|dow jones|crude(?: oil)?|brent|natural gas|forex|cfds?|futures|equit(?:y|ies)|securities|mutual funds?|etfs?|ipos?|demat|intraday|trad(?:ing|ers?)|brokers?|brokerage|binary options?|"
    r"(?:call|put|stock|index) options?|stocks|shares|(?:this|that) (?:stock|share|coin|fund)|(?:stock|share) (?:markets?|prices?|exchanges?|tips?|calls?|picks?)|bonds|dividends?|stop[- ]?loss(?:es)?|"
    rf"take[- ]?profit|leverage|invest(?:ing|ments?|ors?)|savings|(?:gold|silver)(?! (?:(?:and|or|&) (?:gold|silver) )?{_JEWEL}))\b", re.IGNORECASE)
_TRADED_HI = re.compile(r"निफ्टी|सेंसेक्स|चांदी(?! के गहन)|निवेश|शेयर|स्टॉक|म्यूचुअल फंड|एसआईपी|ट्रेडिंग|ट्रेडर|फॉरेक्स|विदेशी मुद्रा|क्रिप्टो|बिटकॉइन|पोर्टफोलियो|डिविडेंड|बॉन्ड|डॉलर|डीमैट|इंट्राडे|स्टॉप लॉस|"
                        r"सोन[ाे][^।.!?\n]{0,40}(?:खरीद|बेच|भाव|दाम|कीमत|पैस|चांदी)|(?:खरीद|बेच|भाव|दाम|कीमत|पैस|चांदी)[^।.!?\n]{0,40}सोन[ाे]")
_ORDER = re.compile(r"\b(?:buy|sell|long|short|kharid\w*|bech\w*)\b|खरीद|बेच", re.IGNORECASE)
_LEVEL = re.compile(r"(?:\b(?:entry|targets?|tgt|sl|tp ?\d?|cmp)\b|लक्ष्य|टारगेट|टार्गेट|एंट्री)\s*(?:is|at|@|:|=|-|–)?\s*[₹$€£]?\s*\d", re.IGNORECASE)


def names_something_traded(words_: str) -> bool:
    """Does a text about another subject speak of something people trade or invest in, or of an order with its price?"""
    from brain_nexus.agents.central_brain.financial_classes import plain as letters

    t = letters(words_)
    return bool(_TRADED.search(t) or _TRADED_HI.search(t) or _ORDER.search(t) and _LEVEL.search(t))


def kind_of_text(words_: str, *, language: str, financial: bool, notices: tuple[str, ...] = ()) -> tuple[bool, list[dict[str, Any]]]:
    """(may go on without the qualified person, what was seen). ``financial_classes`` (PROPOSED ADR-0081) names the kind. Only general education and market
    news go on; every other kind, a doubt and an unknown language wait. A piece about another subject is judged only when it names something traded. Without that module the kind of a financial text is unknown, so it waits."""
    own = _other_lane("brain_nexus.agents.central_brain.financial_classes")
    if own is None:
        return not financial, []
    c = own.classify(words_, language=language, financial=financial, notices=notices)
    if not financial and c.readable and not names_something_traded(words_):
        return True, []  # an ordinary text: "buy two loaves" and "12,000 rupees" are no financial content
    if c.readable and not c.doubtful and not c.regulated and c.found <= ROUTINE_KINDS:
        return True, []
    return False, [{"excerpt": said[:240], "rule": own.GROUPS[kind], "what": why, "action": "PERSON"} for kind, why, said in c.why if kind not in ROUTINE_KINDS or c.doubtful][:10]


# ---- the required sentence: a seam ------------------------------------------------------------------------------------------------
def required_notice(conn: Connection, *, tenant_id: str, brand_id: str, category: str, language: str) -> tuple[str, ...]:
    """The approved words of the required sentence; any one of them has to stand in the piece. Empty: nobody approved any, so the piece waits.
    The notices of ``core.compliance_notices`` (migration 0126) answer as soon as that module is there. They are never copied into this module."""
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
    from brain_nexus.media.creative.language import approved

    if (own := _other_lane("brain_nexus.core.compliance_notices")) is not None:
        n = own.notice_in_force(conn, tenant_id, brand_id, category, language)
        return (n.text,) if n.text else ()
    if category != FINANCIAL:
        return ()
    said = approved(language, FINANCE_DISCLAIMER)
    return (said,) if said else ()


# ---- what counts now ----------------------------------------------------------------------------------------------------------------
_LAST = ("SELECT p.*, e.event, e.valid_until, e.person_name, e.person_role, e.qualification_stated, e.qualification_stated_by, e.reason, e.created_at AS decided_at"
         " FROM compliance_policies p LEFT JOIN LATERAL (SELECT * FROM compliance_policy_events x WHERE x.policy_id = p.policy_id ORDER BY x.seq DESC LIMIT 1) e ON true")


def in_force(conn: Connection, tenant_id: str, brand_id: str, category: str, language: str, now: datetime | None = None) -> list[dict[str, Any]]:
    """The versions that count for a piece of this brand: for everybody, for the client, for the brand; its subject and ``general``."""
    at, best = now or now_utc(), {}
    for r in conn.execute(text(_LAST + " WHERE e.event IN ('approved', 'ended') AND p.language = :l AND p.category = ANY(:c)"
                               " AND (p.for_tenant IS NULL OR (p.for_tenant = :t AND (p.for_brand IS NULL OR p.for_brand = :b))) ORDER BY p.version DESC"),
                          {"l": language, "c": [category, GENERAL], "t": tenant_id, "b": brand_id}).mappings():
        best.setdefault((r["for_tenant"], r["for_brand"], r["category"]), dict(r))  # the newest that was ever approved
    return [r for r in best.values() if r["event"] == "approved" and (r["valid_until"] is None or r["valid_until"] > at)]


def covers(policies: list[dict[str, Any]], category: str) -> bool:
    """A financial piece needs a financial policy; another one is content with the general rules."""
    return any(p["category"] == category or category != FINANCIAL for p in policies)


def lines(policies: list[dict[str, Any]]) -> list[str]:
    """The rules as the compliance check reads them."""
    out = []
    for p in policies:
        out += [f"{p['title']}: never say '{x}'" for x in p["forbidden"]] + [f"{p['title']}: allowed as it stands: '{x}'" for x in p["allowed"]]
    return [x[:600] for x in out][:60]


def built_in(words_: str, *, financial: bool) -> list[dict[str, Any]]:
    """What the program refuses always. No policy is asked."""
    from brain_nexus.agents.central_brain.claim_gate import personalised_advice
    from brain_nexus.agents.central_brain.claims_b8b import prohibited_kind
    from brain_nexus.agents.central_brain.wording import prohibited_hi
    from brain_nexus.media.creative.language import prohibited, sentences

    out = []
    for s in (x for line in words_.splitlines() for x in sentences(line)):
        kinds = {k for k in (prohibited_kind(s, financial),) if k} | ({"personal_advice"} if personalised_advice(s) else set())
        kinds |= {"hindi"} if prohibited_hi(s) or prohibited(s) else set()
        out += [{"excerpt": s[:240], "rule": f"always:{k}", "what": BUILT_IN[k], "action": "BLOCK"} for k in sorted(kinds)]
    return out


def against(words_: str, policies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Forbidden phrases of the policies in force, unless the same policy allows the longer phrase around them."""
    said, out = plain(words_), []
    for p in policies:
        free = [s for x in p["allowed"] for s in _spans(said, x, whole=True)]
        for x in p["forbidden"]:
            hits = [h for h in _spans(said, x, whole=False) if not any(a <= h[0] and h[1] <= b for a, b in free)]
            out += [{"excerpt": said[max(0, a - 60):b + 60], "rule": f"{p['title']} (version {p['version']})", "what": f"uses the phrase '{x}'",
                     "action": p["action"]} for a, b in hits[:3]]
    return out


def regulated_claims(words_: str) -> list[dict[str, Any]]:
    """Passages only the named qualified person decides about."""
    return [{"excerpt": m.group(0)[:240], "rule": "regulated claim", "what": "a figure about a result, or a statement only a licensed firm may make", "action": "PERSON"}
            for line in words_.splitlines() for rx in REGULATED for m in [rx.search(unicodedata.normalize("NFKC", line))] if m][:20]


# ---- people -------------------------------------------------------------------------------------------------------------------------
def _digest(v: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(v, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _phrases(values: list[str], name: str) -> list[str]:
    out = list(dict.fromkeys(words(v, name, 2, 200) for v in values))
    if any(secret_kinds(v) for v in out):
        raise ClientError(422, "SECRET_REFUSED", "a phrase looks like a password or a key; do not write one here")
    return out


class CompliancePolicies:
    def __init__(self, db: Database, settings: Settings):
        self.db, self.settings, self.store = db, settings, ClientStore(db, settings)

    @staticmethod
    def _role(p: Principal) -> str:
        ours = p.human and not is_client(p) and p.scope.tenant_id == operator_tenant() and p.scope.brand_id is None
        if ours and is_platform_admin(p):
            return "platform_admin"
        if ours and REVIEWER in p.roles:
            return REVIEWER
        raise ClientError(403, "FORBIDDEN", "only the platform's own team works with these rules")

    @staticmethod
    def _state(r: dict[str, Any], now: datetime) -> str:
        if r["event"] is None:
            return "draft"
        return "over" if r["event"] == "approved" and r["valid_until"] and r["valid_until"] <= now else {"approved": "approved"}.get(r["event"], r["event"])

    def view(self, p: Principal) -> dict[str, Any]:
        role = self._role(p)
        with self.db.scoped(operator_tenant()) as conn:
            rows = [dict(r) for r in conn.execute(text(_LAST + " WHERE p.tenant_id = :t ORDER BY p.seq DESC LIMIT 500"), {"t": operator_tenant()}).mappings()]
        now, newest = now_utc(), {}
        for r in rows:
            if r["event"] in ("approved", "ended"):
                k = (r["for_tenant"], r["for_brand"], r["category"], r["language"])
                newest[k] = max(newest.get(k, 0), r["version"])
        out = []
        for r in rows:
            st = self._state(r, now)
            if st == "approved" and r["version"] < newest[(r["for_tenant"], r["for_brand"], r["category"], r["language"])]:
                st = "replaced"
            out.append({**{k: v for k, v in row(r).items() if k not in ("seq", "tenant_id", "event", "actor_id")}, "state": st, "written_by": r["actor_id"],
                        "may_decide": st == "draft" and (r["category"] != FINANCIAL or r["actor_id"].lower() != p.actor_id.lower()), "may_end": st in ("approved", "replaced")})
        return {"items": out, "you": role, "may_write": role == "platform_admin", "always_refused": [BUILT_IN[k] for k in ("signal", "guarantee", "personal_advice")]}

    def draft(self, p: Principal, *, for_tenant: str | None, for_brand: str | None, category: str, language: str, title: str, allowed: list[str],
              forbidden: list[str], notice_required: bool, action: str) -> dict[str, Any]:
        if self._role(p) != "platform_admin":
            raise ClientError(403, "PLATFORM_ADMIN_REQUIRED", "only a Super Admin writes these rules")
        op, v = operator_tenant(), {"for_tenant": for_tenant, "for_brand": for_brand, "category": category, "language": language, "title": words(title, "title", 5, 160),
                                    "allowed": _phrases(allowed, "allowed phrase"), "forbidden": _phrases(forbidden, "forbidden phrase"),
                                    "notice_required": notice_required, "action": action}
        for x in v["allowed"]:  # it would never help, and somebody would believe that it does
            if built_in(x, financial=category == FINANCIAL):
                raise ClientError(422, "ALWAYS_REFUSED", "an allowed phrase says something the program always refuses; no policy can permit it")
        if category == FINANCIAL and not notice_required:
            raise ClientError(422, "NOTICE_REQUIRED", "financial content always needs its required sentence")
        if for_brand and not for_tenant:
            raise ClientError(422, "VALIDATION_FAILED", "name the client of this brand")
        self.store.ensure_operator()
        if for_tenant:
            with self.db.scoped(for_tenant) as conn:
                found = conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id = :t AND (CAST(:b AS text) IS NULL OR EXISTS (SELECT 1 FROM brands WHERE tenant_id = :t"
                                          " AND brand_id = :b))"), {"t": for_tenant, "b": for_brand}).first()
            if found is None or for_tenant == op:
                raise ClientError(404, "NOT_FOUND", "this client or brand does not exist")
        pid = uuid.uuid4()
        try:
            with self.db.scoped(op) as conn:
                claim(conn, op, platform=True)
                n = conn.execute(text("SELECT coalesce(max(version), 0) + 1 FROM compliance_policies WHERE for_tenant IS NOT DISTINCT FROM :t AND for_brand IS NOT"
                                      " DISTINCT FROM :b AND category = :c AND language = :l"), {"t": for_tenant, "b": for_brand, "c": category, "l": language}).scalar_one()
                conn.execute(text(
                    "INSERT INTO compliance_policies (policy_id, tenant_id, for_tenant, for_brand, category, language, version, title, allowed, forbidden, notice_required,"
                    " action, policy_sha256, actor_id) VALUES (:i, :op, :for_tenant, :for_brand, :category, :language, :n, :title, CAST(:allowed AS jsonb),"
                    " CAST(:forbidden AS jsonb), :notice_required, :action, :sha, :by)"),
                    {**v, "i": pid, "op": op, "n": n, "sha": _digest({**v, "version": n}), "by": p.actor_id,
                     **{k: json.dumps(v[k], ensure_ascii=False) for k in ("allowed", "forbidden")}})
                self.store._audit(conn, op, p.actor_id, "compliance_policy.written", str(pid), {"category": category, "language": language, "version": n})
        except IntegrityError:
            raise ClientError(409, "VERSION_CONFLICT", "somebody else wrote a version at the same moment; load the page again") from None
        return self.view(p)

    def decide(self, p: Principal, policy_id: str, *, decision: str, policy_sha256: str, person_name: str, person_role: str, reason: str, days: int | None,
               qualification_stated: str | None = None, qualification_stated_by: str | None = None) -> dict[str, Any]:
        """Approve, refuse or end exactly the version that was read. A financial version needs another person than its author. A stated qualification is recorded with who stated it; it was not verified."""
        from brain_nexus.connectors.activation_b91 import valid_full_name
        from brain_nexus.core import generation_activation as ga
        from brain_nexus.core.approval_decision import human_key
        from brain_nexus.core.human_session import is_agent_session

        self._role(p)
        if ga.server(self.settings) is not None and is_agent_session(os.environ):
            raise ClientError(409, "AGENT_OR_CI_SESSION", "the program was started by an AI or test session, in which nobody approves anything")
        if not valid_full_name(person_name):
            raise ClientError(422, "FULL_NAME_REQUIRED", "give your first and last name")
        v = {"n": words(person_name, "name", 3, 120), "ro": words(person_role, "role", 3, 120), "r": words(reason, "reason", 5, 1000),
             "q": words(qualification_stated, "qualification", 5, 300) if qualification_stated else None,
             "qb": words(qualification_stated_by, "who stated it", 3, 120) if qualification_stated_by else None}
        if any(secret_kinds(x) for x in v.values() if x):
            raise ClientError(422, "SECRET_REFUSED", "the text looks like a password or a key; do not write one here")
        if (v["q"] is None) != (v["qb"] is None):
            raise ClientError(422, "VALIDATION_FAILED", "a qualification needs the name of the person who states it")
        if days is not None and decision != "approved":
            raise ClientError(422, "VALIDATION_FAILED", "only an approval can have an end")
        op = operator_tenant()
        try:
            with self.db.scoped(op) as conn:
                claim(conn, op, platform=True)
                pol = conn.execute(text("SELECT * FROM compliance_policies WHERE policy_id = :i AND tenant_id = :t"),
                                   {"i": uuid.UUID(policy_id), "t": op}).mappings().first()
                if pol is None:
                    raise ClientError(404, "NOT_FOUND", "this version does not exist")
                if decision == "approved" and pol["category"] == FINANCIAL and human_key(conn, op, pol["actor_id"]) == human_key(conn, op, p.actor_id):  # also under another sign-in
                    raise ClientError(409, "POLICY_SAME_PERSON", "you wrote this version yourself; another person has to approve rules for financial content")
                conn.execute(text(
                    "INSERT INTO compliance_policy_events (tenant_id, for_tenant, policy_id, policy_sha256, event, person_name, person_role, qualification_stated,"
                    " qualification_stated_by, reason, valid_until, actor_id) VALUES (:t, :ft, :i, :sha, :e, :n, :ro, :q, :qb, :r, :u, :by)"),
                    {**v, "t": op, "ft": pol["for_tenant"], "i": pol["policy_id"], "sha": policy_sha256, "e": decision, "by": p.actor_id,
                     "u": datetime.now(timezone.utc) + timedelta(days=days) if days else None})
                self.store._audit(conn, op, p.actor_id, f"compliance_policy.{decision}", str(pol["policy_id"]),
                                  {"category": pol["category"], "language": pol["language"], "version": pol["version"], "name": v["n"], "days": days})
        except DBAPIError as e:
            said = str(getattr(e, "orig", e))
            for code, msg in (("POLICY_SAME_PERSON", "you wrote this version yourself; another person has to approve rules for financial content"),
                              ("POLICY_OTHER_TEXT", "this version is not the one you read; load the page again"),
                              ("POLICY_NOT_OPEN", "this version was decided already; load the page again")):
                if code in said:
                    raise ClientError(409, code, msg) from None
            raise
        return self.view(p)


__all__ = ["BUILT_IN", "CompliancePolicies", "FINANCIAL", "GENERAL", "against", "built_in", "covers", "in_force", "kind_of_text", "lines", "names_something_traded", "plain", "regulated_claims", "required_notice"]

"""Deterministic claim ledger and content policy checks (sandbox V1).

Implements the parts of the claim rules that can be checked without external evidence (PROPOSED
ADR-0020, QA501-Q06-01..04 as read in the H0 analysis):

* every sentence of the payload is typed (FACT / NUMERIC / PREDICTIVE / REGULATED); only sentences the
  system template marks as framing (title/intro/closing) are GENERAL, and they are still pattern-checked;
* support is recorded as the brand-knowledge item IDs the writer used. Brand knowledge is NOT
  independent evidence (QA501-Q06-02 needs >= 2 independent roots), so supported claims are still
  ``BRAND_KNOWLEDGE_ONLY`` and require human review; nothing is marked verified;
* actionable signals, guaranteed outcomes and regulated CTAs are PROHIBITED -> blocked;
* financial content must carry the educational disclaimer; links must be on an allowlist (empty).

Nothing here is legal advice or a statement that content is lawful.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from brain_nexus.agents.central_brain import wording
from brain_nexus.agents.central_brain.intent import SIGNAL_PATTERNS, promotion_hit

FINANCE_DISCLAIMER = "Educational content only. Not financial advice. Trading involves risk of loss."
CTA_PATTERNS = (r"\b(join (our|the|us|now)|subscribe|sign up|register (now|today|here)|deposit (now|today|funds|money)"
                r"|open an? (trading )?account|dm (me|us)|whatsapp me|click (here|the link))\b",)
PREDICTIVE = (r"\bwill (rise|fall|go up|go down|increase|decrease)\b", r"\balways\b", r"\bnever lose\b",
              r"\bcertain(ly)?\b", r"\bexpected to\b")
LINK = re.compile(r"https?://\S+|www\.\S+")
ALLOWED_LINK_PREFIXES: tuple[str, ...] = ()  # no link destination is approved in the sandbox


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?।])\s+|\n+", text)
    return [p.strip(" -•*\t") for p in parts if len(p.strip(" -•*\t")) > 3]


@dataclass(frozen=True)
class Claim:
    claim_id: str
    statement: str
    kind: str
    support: tuple[str, ...]
    status: str

    def as_dict(self) -> dict:
        return {"claim_id": self.claim_id, "statement": self.statement, "kind": self.kind,
                "support": list(self.support), "status": self.status}


def _kind(s: str) -> str:
    low = s.lower()
    if any(re.search(p, low) for p in SIGNAL_PATTERNS) or promotion_hit(low) or wording.prohibited_hi(s):
        return "REGULATED"
    if any(re.search(p, low) for p in PREDICTIVE):
        return "PREDICTIVE"
    if re.search(r"\d", s):
        return "NUMERIC"
    return "FACT"  # conservative: every other sentence is a material claim unless it is template framing


def claim_ledger(text: str, support_map: dict[str, tuple[str, ...]] | None = None) -> list[Claim]:
    """``support_map``: sentence -> brand-knowledge item IDs that the writer used for it."""
    support_map = support_map or {}
    out: list[Claim] = []
    for s in split_sentences(text):
        if s == FINANCE_DISCLAIMER or s in FINANCE_DISCLAIMER:
            continue
        kind = _kind(s)
        support = support_map.get(s) or next((v for k, v in support_map.items() if v and s in k), ())
        framing = bool(support) and all(x.startswith("template:") for x in support)
        if kind in {"REGULATED", "PREDICTIVE"}:
            status = "PROHIBITED"
        elif framing and kind == "FACT":
            kind, status, support = "GENERAL", "NO_MATERIAL_CLAIM", ()
        elif support:
            status = "BRAND_KNOWLEDGE_ONLY"
        else:
            status = "UNSUPPORTED"
        cid = "cl-" + hashlib.sha256(s.encode("utf-8")).hexdigest()[:12]
        out.append(Claim(cid, s, kind, tuple(support), status))
    return out


@dataclass(frozen=True)
class PolicyFinding:
    rule: str
    severity: str  # BLOCK | HOLD | INFO
    detail: str

    def as_dict(self) -> dict:
        return {"rule": self.rule, "severity": self.severity, "detail": self.detail}


def content_policy(text: str, *, financial: bool, max_chars: int) -> list[PolicyFinding]:
    low = text.lower()
    f: list[PolicyFinding] = []
    if any(re.search(p, low) for p in SIGNAL_PATTERNS):
        f.append(PolicyFinding("no_actionable_signals", "BLOCK", "actionable buy/sell signal language"))
    if promotion_hit(low) or wording.prohibited_hi(text):  # home lane A: negation-aware for proven risk disclosures (PENDING owner review)
        f.append(PolicyFinding("no_guaranteed_outcomes", "BLOCK", "guaranteed-outcome or regulated promotion"))
    if financial and any(re.search(p, low) for p in CTA_PATTERNS):
        f.append(PolicyFinding("no_regulated_cta", "BLOCK", "call to action in financial content"))
    for link in LINK.findall(text):
        if not link.startswith(ALLOWED_LINK_PREFIXES or ("\0",)):
            f.append(PolicyFinding("link_eligibility", "HOLD", "link destination is not on the approved list"))
            break
    if financial and FINANCE_DISCLAIMER not in text:
        f.append(PolicyFinding("finance_disclaimer_required", "BLOCK", "educational disclaimer missing"))
    if len(text) > max_chars:
        f.append(PolicyFinding("format_length", "BLOCK", f"payload longer than {max_chars} characters"))
    if not f:
        f.append(PolicyFinding("content_policy", "INFO", "no deterministic policy violation found"))
    return f


def _applies(rule: dict, platform: str) -> bool:
    return rule.get("platform", "all") in ("all", platform)


def brand_policy_findings(text: str, rules: list[dict] | tuple[dict, ...], platform: str, *,
                          source_refs: tuple[str, ...] = (), licenses: tuple[str, ...] = (),
                          chars: int | None = None) -> list[PolicyFinding]:
    """The brand's current versioned policy (W26) applied to one asset. Rules come from
    ``policy_versions`` (``rule_id``, ``rule``, ``platform``, ``value``, ``limit``); only ever stricter
    than the built-in ``content_policy``. Every violation is BLOCK: the asset cannot go forward.
    ``source_refs``: provenance of the knowledge the asset used; ``licenses``: font/media licences;
    ``chars``: length of the platform text (caption / narrative) when ``text`` also holds slide text."""
    low = text.lower()
    out: list[PolicyFinding] = []
    for r in rules:
        if not _applies(r, platform):
            continue
        rid, kind, val = r.get("rule_id", "?"), r.get("rule"), str(r.get("value") or "")
        if kind == "prohibited_phrase" and val and re.search(r"(?<!\w)" + re.escape(val.lower()) + r"(?!\w)", low):
            out.append(PolicyFinding(f"brand_policy.{rid}", "BLOCK",
                                     f"uses a phrase the brand policy prohibits: {val!r}"))
        elif kind == "required_disclosure" and val and val.lower() not in low:
            out.append(PolicyFinding(f"brand_policy.{rid}", "BLOCK", f"required disclosure missing: {val!r}"))
        elif kind == "format_limit" and r.get("limit") and (len(text) if chars is None else chars) > int(r["limit"]):
            out.append(PolicyFinding(f"brand_policy.{rid}", "BLOCK",
                                     f"longer than the brand limit of {r['limit']} characters for {platform}"))
        elif kind == "license_expired" and val and (val in source_refs or val in licenses):
            out.append(PolicyFinding(f"brand_policy.{rid}", "BLOCK",
                                     f"uses a source or licence that has expired: {val!r}"))
        elif kind == "platform_disabled":
            out.append(PolicyFinding(f"brand_policy.{rid}", "BLOCK", f"{platform} is disabled by the brand policy"))
    return out


def disabled_platforms(rules: list[dict] | tuple[dict, ...]) -> frozenset[str]:
    return frozenset(str(r.get("platform")) for r in rules if r.get("rule") == "platform_disabled")

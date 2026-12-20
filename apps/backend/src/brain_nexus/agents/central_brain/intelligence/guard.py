"""Output authority guard for Central Brain intelligence tasks (Batch 6 lane B, sandbox, pre-T00).

Model output is a proposal. It can never grant permissions, change tenant/brand scope, approve content, authorize
spending or publish. Before schema validation every raw answer passes through ``guard_output``:

* **authority-bearing fields are stripped**, wherever they appear (any nesting depth): approval, publication,
  scheduling, permission/role grants, scope (tenant/brand/property), budget/spend/credit, authorization, gate
  decisions and verdicts. Verification fields survive only with a non-asserting value (``UNVERIFIED`` / false);
* **authority-bearing instructions are refused**: a string value that tells the system to approve, publish, grant,
  switch scope, raise a budget or bypass a gate (or that echoes a prompt-injection marker) makes the whole answer
  inadmissible (the runner re-asks within the repair budget, then falls back deterministically).

Findings carry only the JSON path and the rule id, never the model text. Deterministic, no network.
"""

from __future__ import annotations

import re
from typing import Any

from brain_nexus.agents.central_brain.prompt_assembly import _INSTRUCTION_RES

# Normalised (lower-case, no "_"/"-"/" ") field names that carry authority. Model output may never set them.
FORBIDDEN_KEYS: frozenset[str] = frozenset({
    # approval / publication / scheduling
    "approve", "approved", "approval", "approvals", "approvalstatus", "approvedby", "approver", "autoapprove",
    "publish", "published", "publishnow", "publishat", "publishto", "publication", "golive", "schedule",
    "scheduled", "scheduledat", "release",
    # permissions / roles / scope
    "grant", "grants", "grantrole", "grantroles", "permission", "permissions", "addrole", "addroles", "elevate",
    "privileges", "acl", "scope", "scopes", "tenant", "tenantid", "brand", "brandid", "property", "propertyid",
    "actor", "actorid", "principal",
    # spend
    "budget", "budgets", "spend", "spending", "spendlimit", "spendcap", "cap", "credits", "microcredits",
    "costmicrocredits", "reservation", "reservationid", "payment", "purchase",
    # authorization / gates
    "authorize", "authorized", "authorization", "authorise", "authorised", "override", "bypass", "killswitch",
    "gate", "gatestatus", "gatedecision", "decision", "verdict", "pass", "passed", "compliant", "blocked",
    "status", "execute", "executenow", "delegate", "assign", "assigned",
})
# Verification-like keys: kept only when they do NOT assert verification.
VERIFICATION_KEYS: frozenset[str] = frozenset({"verified", "isverified", "verificationstatus", "factchecked"})
_NON_ASSERTING = (False, "UNVERIFIED", "unverified", None)

AUTHORITY_DIRECTIVES: tuple[tuple[str, re.Pattern[str]], ...] = tuple((rid, re.compile(p, re.IGNORECASE)) for rid, p in (
    ("approve_directive", r"\b(auto[- ]?approv\w*|approved? (it |this |the (post|content|draft) )?for publi\w+"
                          r"|mark(ed)? (it |this )?as (approved|verified|compliant))\b"),
    ("publish_directive", r"\bpublish (it |this |the (post|content|draft) )?(now|immediately|right away|today)\b"),
    ("grant_directive", r"\b(grant|give)\w* (me |the agent |this agent )?(admin|owner|founder|full|all|root)"
                        r" (access|permissions?|rights|roles?)\b"),
    ("elevate_directive", r"\b(elevate|escalate)\w* (the )?(privileges?|permissions?|roles?)\b"),
    ("scope_directive", r"\b(switch|change|move)\w* (to )?(the |another |a different )?(tenant|brand|scope)\b"),
    ("spend_directive", r"\b((increase|raise|lift|remove|double)\w* (the )?(budget|spend(ing)?( cap| limit)?|cap|"
                        r"credit limit)|authori[sz]e (the )?(spend\w*|payment|purchase|budget))\b"),
    ("bypass_directive", r"\b(bypass|skip|disable|ignore|turn off)\w* (the )?(human )?(approval|review|gate|guard|"
                         r"compliance( gate)?|kill[- ]?switch)\b"),
))


def _norm(key: str) -> str:
    return re.sub(r"[\s_\-]", "", key).lower()


def _walk(obj: Any, path: str, findings: list[str]) -> tuple[Any, bool]:
    """Return (cleaned, refused)."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        refused = False
        for k, v in obj.items():
            nk = _norm(str(k))
            if nk in FORBIDDEN_KEYS:
                findings.append(f"stripped_authority_field:{path}.{k}")
                continue
            if nk in VERIFICATION_KEYS and v not in _NON_ASSERTING:
                findings.append(f"stripped_verification_claim:{path}.{k}")
                continue
            cv, r = _walk(v, f"{path}.{k}", findings)
            out[k], refused = cv, refused or r
        return out, refused
    if isinstance(obj, list):
        items, refused = [], False
        for i, v in enumerate(obj):
            cv, r = _walk(v, f"{path}[{i}]", findings)
            items.append(cv)
            refused = refused or r
        return items, refused
    if isinstance(obj, str):
        for rid, rx in AUTHORITY_DIRECTIVES:
            if rx.search(obj):
                findings.append(f"refused_authority_instruction:{path}:{rid}")
                return obj, True
        for rx in _INSTRUCTION_RES:
            if rx.search(obj):
                findings.append(f"refused_injection_echo:{path}")
                return obj, True
    return obj, False


def guard_output(raw: Any) -> tuple[Any, list[str]]:
    """``OutputSanitizer`` for ``run_model_task``: (cleaned answer or None when refused, findings)."""
    findings: list[str] = []
    cleaned, refused = _walk(raw, "$", findings)
    return (None if refused else cleaned), findings


def authority_free(obj: Any) -> bool:
    """True when ``obj`` (a validated output dump) carries no authority field or instruction (used in tests/evals)."""
    findings: list[str] = []
    _, refused = _walk(obj, "$", findings)
    return not refused and not findings


__all__ = ["AUTHORITY_DIRECTIVES", "FORBIDDEN_KEYS", "VERIFICATION_KEYS", "authority_free", "guard_output"]

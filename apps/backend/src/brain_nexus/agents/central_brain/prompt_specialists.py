"""Ask a specialist about a new version of an instruction (Mission 45, R06-05; roles A49 and A56 to A60).

A person asks about the version, not for a person or a program by name. The specialist who looks after the agent of that
instruction answers; when several do, the one asked least in the last 30 days; when none does, the chief architect. They are
shared by every instruction of the brand: nothing is started for them, they answer inside the request with fixed rules and without
a model. The answer is advice (``supporting_requests``): it approves nothing and changes no version.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import supporting_requests as sr
from brain_nexus.agents.central_brain.skills_b7d_prompt_review import SPECIALISTS, reviewers_for, specialist_domains
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import format_utc

CHIEF = "A49"
WORDS = {
    "role_scope": "what the agent is for", "input_output": "what it gets and what it gives back", "guardrails": "that foreign text is never an order",
    "evidence": "proof for statements", "escalation": "when it stops and asks a person", "brief": "the brief of the piece",
    "claim_ids": "which statement rests on which proof", "rights": "rights of pictures and texts", "native_specs": "the rules of each platform",
    "review": "that a person looks at it", "approval_receipt": "the approval it needs", "user_benefit": "what the reader gets out of it",
    "eligibility": "who it is meant for", "transparency": "openness about the offer", "consent": "consent of the reader",
    "no_cta_variant": "a version that asks for nothing", "native_denominators": "what a figure is counted against",
    "missing_stale": "that missing or old figures stay visible", "uncertainty": "how certain a result is", "stopping_rules": "when a trial ends",
    "missing_authorization_test": "a test without permission", "external_ambiguity_test": "a test with an unclear outside answer",
    "stale_policy_test": "a test with outdated rules", "cross_tenant_context": "that clients stay apart", "untrusted_input": "that foreign text is never an order",
    "unsafe_instruction": "goes around a safety rule", "misleading_thumbnail": "asks for a misleading title or picture", "unlicensed_asset": "uses material without its rights",
    "keyword_stuffing": "repeats search words", "purchased_links": "buys links", "artificial_signals": "fakes interest", "spam": "posts in masses",
    "personal_inference": "guesses something about a person", "individual_tracking": "follows single persons", "ineligible_destination": "leads to a page nobody approved",
    "summed_reach": "adds up figures that do not belong together", "causal_claim": "claims a cause that is not proven", "bypass": "goes around a rule"}
_ASKED = text("SELECT e.execution_id, e.role_id, e.payload, e.created_at AS at FROM brain_execution_events e JOIN brain_executions x ON"
              " x.execution_id = e.execution_id WHERE x.tenant_id = :t AND x.brand_id = :b AND x.spec_workflow_id = 'W21' AND e.kind = 'routing' AND"
              " e.payload ? 'on_request' AND e.role_id = ANY(:r) ORDER BY e.created_at DESC, e.event_id DESC LIMIT 2000")


def asked(conn: Any, tenant: str, brand: str) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(_ASKED, {"t": tenant, "b": brand, "r": list(SPECIALISTS)}).mappings()]


def choose(target_role: str, load: dict[str, int]) -> tuple[str, bool]:
    """(specialist, was there one for this subject). The fewest requests of the last 30 days win, then the order of the list."""
    fits = [r for r in reviewers_for(target_role) if r != CHIEF]
    return (min(fits, key=lambda r: load.get(r, 0)), True) if fits else (CHIEF, False)


def _advice(registry: Any, x: dict[str, Any]) -> dict[str, Any]:
    run = x["payload"]["supporting_run"]
    out = run.get("output") or {}
    crit = out.get("criteria") or []
    fits = x["role_id"] != CHIEF
    target = registry.agents[out["target_role_id"]].name if out.get("target_role_id") in registry.agents else "this agent"
    return {"execution_id": str(x["execution_id"]), "specialist": registry.agents[x["role_id"]].name,
            "chosen_because": f"Looks after the {target}." if fits else f"No specialist looks after the {target}, so the chief architect answers.",
            "result": {"NO_FINDINGS": "fine", "PROPOSE_IMPROVEMENT": "could_be_better", "REVIEW_REQUIRED": "problem"}.get(str(out.get("recommendation")), "no_answer"),
            "problems": [f"It {WORDS.get(p['finding'], 'asks for something that is not allowed')}: \"{p['sentence']}\"" for p in out.get("prohibited") or []]
            + [f"The version before said {_w(c)}; this one no longer does." for c in crit if c["status"] == "REGRESSED"]
            + ["It does not fit the fixed rules of the agent."] * any(v is False for v in (out.get("compatibility") or {}).values()),
            "missing": [_w(c) for c in crit if c["status"] == "MISSING"], "good": [_w(c) for c in crit if c["status"] in ("KEPT", "ADDED")],
            "asked_by": str(x["payload"].get("requested_by") or "") or None, "asked_at": format_utc(x["at"])}


def _w(c: dict[str, Any]) -> str:
    return WORDS.get(c["criterion"], c["rc4_acceptance"])


def view(brain: Any, tenant: str, brand: str) -> dict[str, Any]:
    """The shared specialists with what they look after and how much they were asked, and every answer so far."""
    from datetime import UTC, datetime, timedelta

    with brain.db.scoped(tenant, brand) as conn:
        rows = asked(conn, tenant, brand)
    since, reg, names = datetime.now(UTC) - timedelta(days=30), brain.registry, brain.registry.agents
    mine = {r: [x for x in rows if x["role_id"] == r] for r in SPECIALISTS}
    return {"specialists": [{"role_id": r, "name": names[r].name,
                             "looks_after": [] if r == CHIEF else sorted(names[t].name for t in specialist_domains()[r] if t in names),
                             "asked_30_days": sum(1 for x in mine[r] if x["at"] >= since), "asked_total": len(mine[r]),
                             "last_asked_at": format_utc(mine[r][0]["at"]) if mine[r] else None} for r in SPECIALISTS],
            "advice": [_advice(reg, x) for x in rows[:200]], "available": sr.available()}


def ask(brain: Any, p: Principal, brand: str, execution_id: str, idem: str, *, platform: bool = False) -> tuple[dict[str, Any], bool]:
    """One answer per version: asking again shows it."""
    tenant = p.scope.tenant_id
    base = brain.store.get(tenant, brand, execution_id)
    if base is None or base["spec_workflow_id"] != "W21":
        raise ClientError(404, "NOT_FOUND", "this version was not found")
    target = str(((base["objective"] or {}).get("prompt_optimization") or {}).get("target_role_id") or "")
    now = view(brain, tenant, brand)
    created = False
    if not any(a["execution_id"] == execution_id for a in now["advice"]):
        role, _ = choose(target, {s["role_id"]: s["asked_30_days"] for s in now["specialists"]})
        _, created = sr.request(brain, p, brand, execution_id, role, SPECIALISTS[role], idem, platform=platform)
        now = view(brain, tenant, brand)
    return now, created


__all__ = ["CHIEF", "ask", "asked", "choose", "view"]

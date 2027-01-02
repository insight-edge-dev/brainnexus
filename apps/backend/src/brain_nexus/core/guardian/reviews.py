"""What the Guardian watches about the AI reviews (Mission 47, PROPOSED ADR-0080): pieces that pile up, a checker that gives no answer, two agents
that disagree, results and rules that are too old. It also keeps the evidence reports of open releases current. It changes no verdict and
lets nothing go on."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import ends_soon

SOURCE, POLICIES, DUTIES = "ai_review", "ai_policy", "standing_role"
PILE, SOON = 3, timedelta(days=30)
LINK = "/platform/ai-governance"
# the newest case of every piece that still waits for a person, with its verdicts
_OPEN = """SELECT c.brand_id, c.case_id, jsonb_object_agg(v.kind, v.verdict) AS got, bool_or(v.valid_until <= :n) AS old,
  bool_or(v.provider_id = 'none' AND v.verdict = 'HOLD' AND NOT v.checks @> '[{"id": "whole_text_read", "state": "hold"}]') AS silent
 FROM (SELECT DISTINCT ON (approval_id) * FROM ai_review_cases WHERE tenant_id = :t ORDER BY approval_id, seq DESC) c
 JOIN approvals a ON a.approval_id = c.approval_id AND a.tenant_id = c.tenant_id AND a.decision = 'PENDING'
 JOIN ai_verdicts v ON v.case_id = c.case_id
 WHERE NOT EXISTS (SELECT 1 FROM ai_routine_releases r WHERE r.case_id = c.case_id) GROUP BY c.brand_id, c.case_id"""


def check(db: Any, tenant: str, now: datetime) -> int:
    with db.scoped(tenant) as conn:
        by: dict[str, dict[str, int]] = {}
        for r in conn.execute(text(_OPEN), {"t": tenant, "n": now}).mappings():
            b, got = by.setdefault(r["brand_id"], dict.fromkeys(("waiting", "silent", "apart", "old"), 0)), r["got"]
            b["waiting"] += any(v != "PASS" for v in got.values())
            b["silent"] += bool(r["silent"])
            b["apart"] += "REVIEW" in got and "VERIFY" in got and got["REVIEW"] != got["VERIFY"]
            b["old"] += bool(r["old"])
        found = []

        def say(brand: str, kind: str, severity: str, title: str, detail: str, action: str, level: str | None = None) -> None:
            found.append(AL.Finding(SOURCE, f"ai_review.{kind}", f"ai_review:{kind}:{brand}", severity, title, detail, action, LINK, brand_id=brand, level=level))
        for brand, n in by.items():
            if n["waiting"] >= PILE:
                say(brand, "pile", "warning", f"{n['waiting']} checked pieces wait for a person", "The AI agents found something open in each of them.", "Look at the pieces and decide.")
            if n["silent"]:
                say(brand, "silent", "warning", f"An AI check gave no answer for {n['silent']} pieces", "Without an answer a piece is never passed. A person decides about these pieces.",
                    "Look at the provider and the budget of this brand.")
            if n["apart"]:
                say(brand, "apart", "warning", f"Two AI agents disagree about {n['apart']} pieces", "The review and the second check came to different results.", "Read both reasons and decide.")
            if n["old"]:
                say(brand, "old", "info", f"The AI check of {n['old']} pieces is too old", "Its result does not count any more.", "Decide about the pieces, or have them made again.")
        for s in conn.execute(text("SELECT DISTINCT ON (brand_id) brand_id, mode, valid_until, person_name, created_at FROM ai_review_settings WHERE tenant_id = :t ORDER BY brand_id, seq DESC"),
                              {"t": tenant}).mappings():
            if s["mode"] == "ROUTINE" and s["valid_until"] and (at := ends_soon.step(s["valid_until"], now, s["created_at"])):
                over = at == "ended"
                say(s["brand_id"], "routine_ends", "warning", "Routine operation is over" if over else f"Routine operation {ends_soon.in_words(s['valid_until'], now)}",
                    f"{s['person_name']} switched it on until {s['valid_until']:%Y-%m-%d}. After that a person decides about every piece.", "Switch it on again if it should go on.", at)
        AL.settle(conn, tenant, SOURCE, found)
    return len(found)


def check_platform(db: Any, settings: Any, now: datetime) -> int:
    from brain_nexus.core.release_readiness import ReleaseReadiness

    op = operator_tenant()
    with db.scoped(op) as conn:
        found = []
        for p in conn.execute(text(
                "SELECT * FROM (SELECT DISTINCT ON (p.for_tenant, p.for_brand, p.category, p.language) p.policy_id, p.title, p.version, p.language, e.event, e.valid_until"
                " FROM compliance_policies p JOIN LATERAL (SELECT * FROM compliance_policy_events x WHERE x.policy_id = p.policy_id ORDER BY x.seq DESC LIMIT 1) e ON true"
                " WHERE p.tenant_id = :t AND e.event IN ('approved', 'ended') ORDER BY p.for_tenant, p.for_brand, p.category, p.language, p.version DESC) q"
                " WHERE q.event = 'approved' AND q.valid_until <= :soon"), {"t": op, "soon": now + SOON}).mappings():
            over = p["valid_until"] <= now
            found.append(AL.Finding(POLICIES, "ai_policy.ends", f"ai_policy:{p['policy_id']}", "critical" if over else "warning",
                                    f"The content rules \"{p['title']}\" {'are over' if over else 'end soon'}", f"Version {p['version']}, until {p['valid_until']:%Y-%m-%d}. Without rules in force "
                                    "every piece they are for waits for a person.", "Write a new version and have another person approve it.", "/policy", level="over" if over else ends_soon.step(p["valid_until"], now) or "soon"))
        AL.settle(conn, op, POLICIES, found)
    from brain_nexus.core import standing_roles as SR

    off = SR.check_all(db, now)
    with db.scoped(op) as conn:
        AL.settle(conn, op, DUTIES, [AL.Finding(DUTIES, "standing_role.suspended", f"standing_role:{r['duty']}", "warning", f"A duty is suspended: {SR.DUTIES[r['duty']]}",
                                                f"{r['person_name']}: {' '.join(SR.WHY[w] for w in r['why'])}", "Put it right, then confirm the duty or give it to somebody else.", LINK) for r in off])
    ready = ReleaseReadiness(db, settings)
    for r in ready.open_ones():
        ready.write(r, now)
    return len(found) + len(off)


__all__ = ["check", "check_platform"]

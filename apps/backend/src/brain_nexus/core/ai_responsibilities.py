"""The twelve responsibilities of the AI agents that watch over this platform, and which registered agent has each (Mission 47, PROPOSED ADR-0080).

No new agents: each responsibility belongs to one the registry already has, with its own capability, limits and tests. This module says which, and what each may
do, is given, gives back, keeps as a record and passes on to a person. The record itself is read from where the work is done; nothing is estimated, and
a responsibility without a record says so.

An agent advises, holds or reports. What is certain (money, rights, separation of clients, hashes) is decided by fixed rules and the database, which no agent can
change. ``DECIDES_NOTHING`` lists what no agent here ever decides.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientStore, operator_tenant, require_platform_admin

DAYS = 30
DECIDES_NOTHING = ("T19, T47 and T50 of a release", "a regulated piece", "the first post on a new place", "a budget, a price list or a permission", "these rules or its own rights")


@dataclass(frozen=True)
class Duty:
    key: str
    title: str
    role_id: str
    capability_id: str
    does: str
    may: str
    given: str
    gives: str
    knows: str
    passes_on: str
    verdicts: tuple[str, ...] = ()    # kinds of ``ai_verdicts``
    releases: tuple[str, ...] = ()    # roles of ``ai_release_reviews``
    reports: bool = False             # ``ai_release_reports``
    steps: tuple[str, ...] = ()       # agents whose steps in production and planning runs are its record
    checks: tuple[str, ...] = ()      # checks of the Guardian
    tasks: tuple[str, ...] = ()       # its versioned instructions for a model; none: fixed rules only


R = "Reads. Can hold."
DUTIES = (
    Duty("guardian", "AI Guardian", "A45", "C045", "Runs every check of the platform on a schedule and tells people what needs them.", "Reads, warns, closes its own warnings.",
         "The records of all checks", "A warning with cause and next step", "The state of the platform", "Every warning goes to a person; a serious one at once",
         checks=("ai_reviews", "content_rules", "watchdog", "receivers", "reminders")),
    Duty("reviewer", "Independent AI Reviewer", "A52", "O52", "Reviews every finished piece and every release it did not make.", R, "The final piece or the changed lines, the approved facts, the fixed checks",
         "pass, hold or block, with what was looked at, evidence, findings and doubts", "Approved knowledge of the brand", "Anything but a clear yes", verdicts=("REVIEW",), releases=("reviewer",),
         tasks=("ai_content_review", "ai_release_review")),
    Duty("verifier", "Release Verification", "A44", "C042", "Checks the review and the evidence a second time and prepares the evidence for the people of T19 and T47.", R + " Decides no check of a release.",
         "The same piece or release, and the reasons of the review without its answer", "pass, hold or block; a report of what is there and what is missing", "Records of the installed build",
         "Missing evidence, another opinion than the review", verdicts=("VERIFY",), releases=("verifier",), reports=True, tasks=("ai_review_check", "ai_release_check")),
    Duty("security", "Security Verification", "A46", "O46", "Looks at every release for access, secrets and separation of clients, and at the accounts of the people with a duty.", R + " Can suspend a duty, never give one.",
         "The changed lines, the security checks, the accounts", "pass, hold or block; a suspended duty with its reason", "The rules of access", "Every finding", releases=("security",),
         checks=("access_keys", "refused_requests", "planted_orders"), tasks=("ai_release_security",)),
    Duty("budget", "Financial and Budget Monitoring", "A36", "V4C12", "Watches balances, open orders and the plans of the suppliers.", "Reads and warns. The limits themselves are kept by the database.",
         "Orders, reservations, invoices, balances", "A warning before money runs out or when an order has no known end", "The confirmed price list", "Every difference between order and invoice",
         checks=("runway", "open_orders", "provider_plans", "provider_errors")),
    Duty("quality", "Content Quality", "A22", "C039", "Inspects drafts, pictures and films for the brand and for faults.", R, "Drafts and files", "Findings with the exact place", "Brand book and format rules",
         "A fault it cannot name exactly", steps=("A22",)),
    Duty("compliance", "Financial Compliance", "A42", "C037", "Compares every piece with the approved rules and required sentences, in English and Hindi.", R + " Never approves a regulated piece.",
         "The final words, the rules in force", "pass, hold or block, with the passage and the rule", "Approved content rules and notices", "Every regulated claim, always", verdicts=("COMPLIANCE",),
         tasks=("ai_policy_check",)),
    Duty("evidence", "Research and Evidence Verification", "A09", "C047", "Checks sources and facts before anything is written from them.", R, "Sources and claims", "Accepted or refused evidence, with the reason",
         "Sources with a recorded right", "Claims without a source", steps=("A09", "A16")),
    Duty("publishing", "Publishing Verification", "A29", "C041", "Compares what was approved with what the platform reports after publishing.", "Reads the receipt of the platform. Publishes nothing that is not approved.",
         "The approved version, the receipt", "Published as approved, different, or unknown", "Accounts and rules of the channel", "An unknown end of an upload", steps=("A29",), checks=("connections", "links", "orchestration")),
    Duty("automation", "Automation Health Monitoring", "A03", "O03", "Watches that automations start, go on and end.", "Starts a waiting run again. Changes no automation.", "Runs, waits and workers",
         "A warning, or a run that goes on", "The plans of the automations", "A run that needs a person", steps=("A03",), checks=("missed_runs", "waiting_runs")),
    Duty("incidents", "Incident Detection", "A47", "O47", "Finds faults of servers, workers, backups and unusual figures.", "Reads and warns. A person closes an incident.", "Measurements of the platform", "A warning or an incident",
         "The normal values", "Everything that cannot be undone", checks=("backups", "capacity", "unusual_figures", "event_keeping")),
    Duty("learning", "Learning and Optimization", "A40", "O40", "Compares results and proposes one change at a time.", "Proposes. Nothing changes before an independent evaluation.", "Figures of published pieces",
         "A proposal with its evidence", "Results of the same brand only", "A change of rules or a promotion", steps=("A40",), checks=("knowledge_feed", "served_models")),
)


def _instructions(d: Duty) -> list[str]:
    from brain_nexus.agents.central_brain.prompt_assembly import BRAIN_TEMPLATES
    from brain_nexus.agents.central_brain.production_b9c_ai import ASKABLE  # noqa: F401 - registers the templates of the checks

    return [f"{BRAIN_TEMPLATES[t][0]} {BRAIN_TEMPLATES[t][1]}" for t in d.tasks]


def _of_clients(conn: Connection, tenant: str, since: datetime) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """What the agents did for one client: verdicts and steps, by day. Counts only, no content."""
    v = conn.execute(text("SELECT kind, verdict, synthetic, count(*) AS n, max(created_at) AS at FROM ai_verdicts WHERE tenant_id = :t AND created_at > :s GROUP BY 1, 2, 3"), {"t": tenant, "s": since})
    s = conn.execute(text("SELECT role_id, count(*) AS n, max(created_at) AS at FROM brain_execution_events WHERE tenant_id = :t AND kind = 'step' AND created_at > :s"
                          " AND role_id = ANY(:r) GROUP BY 1"), {"t": tenant, "s": since, "r": sorted({x for d in DUTIES for x in d.steps})})
    return [dict(x) for x in v.mappings()], [dict(x) for x in s.mappings()]


def _apart(conn: Connection, tenant: str, since: datetime) -> int:
    """Pieces about which two of the three agents came to another result."""
    return conn.execute(text("SELECT count(*) FROM (SELECT case_id FROM ai_verdicts WHERE tenant_id = :t AND created_at > :s GROUP BY case_id HAVING count(DISTINCT verdict) > 1) x"),
                        {"t": tenant, "s": since}).scalar_one()


def _failing(conn: Connection, tenant: str) -> set[str]:
    """Checks that could not run and have not run since. A check that runs leaves no record of its own: the pass of all checks does, and its warning ends by itself."""
    return {str(f).removeprefix("check:") for f in conn.execute(text(
        "SELECT fingerprint FROM guardian_alerts WHERE tenant_id = :t AND state = 'open' AND kind = 'check.failed'"), {"t": tenant}).scalars()}


class AiResponsibilities:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.store = db, settings, ClientStore(db, settings)

    def view(self, p: Principal) -> dict[str, Any]:
        from brain_nexus.core.amendments import PARTS, accepted
        from brain_nexus.core.guardian.checks import NAMES, fresh_s

        require_platform_admin(p)
        now, op = datetime.now(timezone.utc), operator_tenant()
        since, verdicts, steps, apart, failing = now - timedelta(days=DAYS), [], [], 0, set()
        for t in [x for x in self.store.tenant_ids() if x != op]:
            with self.db.scoped(t) as conn:
                v, s = _of_clients(conn, t, since)
                verdicts, steps, apart = verdicts + v, steps + s, apart + _apart(conn, t, since)
                failing |= _failing(conn, t)
        names = sorted({c for d in DUTIES for c in d.checks})
        with self.db.scoped(op) as conn:
            looks = [dict(r) for r in conn.execute(text("SELECT role, verdict, answered, synthetic, count(*) AS n, max(created_at) AS at FROM ai_release_reviews WHERE tenant_id = :t AND"
                                                        " created_at > :s GROUP BY 1, 2, 3, 4"), {"t": op, "s": since}).mappings()]
            reports = conn.execute(text("SELECT count(*), max(created_at) FROM ai_release_reports WHERE tenant_id = :t AND created_at > :s"), {"t": op, "s": since}).one()
            failing |= _failing(conn, op)
            passed = conn.execute(text("SELECT max(measured_at) FROM guardian_measurements WHERE tenant_id = :t AND measure = 'check_pass' AND measured_at > :f"),
                                  {"t": op, "f": now - timedelta(seconds=fresh_s())}).scalar_one()
            on = {n: accepted(conn, n) is not None for n in PARTS}
        from brain_nexus.agents.central_brain.service import default_registry

        agents, out = default_registry().agents, []
        for d in DUTIES:
            rows = [(r["verdict"], r["n"], r["at"], r["synthetic"]) for r in verdicts if r["kind"] in d.verdicts]
            rows += [(r["verdict"].upper() if r["answered"] else "NO_ANSWER", r["n"], r["at"], r["synthetic"]) for r in looks if r["role"] in d.releases]
            done = sum(r[1] for r in rows) + sum(s["n"] for s in steps if s["role_id"] in d.steps) + (reports[0] if d.reports else 0)
            seen = bool(d.checks and passed)
            at = max((x for x in [*(r[2] for r in rows), *(s["at"] for s in steps if s["role_id"] in d.steps), reports[1] if d.reports else None,
                                  passed if seen else None] if x), default=None)
            bad = [NAMES[c] for c in d.checks if c in failing]
            out.append({**{k: getattr(d, k) for k in ("key", "title", "role_id", "capability_id", "does", "may", "given", "gives", "knows", "passes_on")}, "agent": agents[d.role_id].name, "instructions": _instructions(d),
                        "done": done, "held": sum(r[1] for r in rows if r[0] != "PASS"), "simulated": sum(r[1] for r in rows if r[3]), "last_at": at,
                        "checks": [NAMES[c] for c in d.checks], "checks_known": seen, "checks_failed": bad,
                        "state": "problem" if bad else "works" if done or seen else "no_record"})
        return {"days": DAYS, "items": out, "disagreements": apart, "never_decided_by_ai": list(DECIDES_NOTHING), "counts_as_check": on[4], "releases_count": on[1], "checks": names}


__all__ = ["AiResponsibilities", "DECIDES_NOTHING", "DUTIES", "Duty"]

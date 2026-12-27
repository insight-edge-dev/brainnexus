"""Which approved prompt version a model call uses (Mission 45, O50-O54, R06-01).

The rules of every model task are constants of the code (``prompt_assembly.TASK_INSTRUCTIONS``) and stay in front. A W21
release that a person approved **adds** to them for its own (role, capability) and brand: task guidance, output format,
examples, tone and further policy clauses. It is sent as a second trusted message, never in place of the rules. The same
lookup as on the page decides (``resolve_active``: the newest approved release, not rolled back, whose text still has the
approved digest), at every call, so an approval and a rollback count from the next call on. The text is screened once more
here: a release with an instruction that goes around a control is not used, whatever its approval says.

Every output records the version (``ModelTaskRecord.prompt_version``, provenance of the production stages).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.skills_prompt import (
    CIRCUMVENTION,
    EDITABLE_SECTIONS,
    SECRET_LIKE,
    UNTRUSTED_CHANNEL,
    RegisteredPrompt,
    _hits,
    lines,
    registered_prompt,
)

# The role and capability whose instruction a brain task follows. (The two tasks of the daily note carry their own.)
TARGET_OF: dict[str, tuple[str, str]] = {
    "editorial_brief": ("A14", "C018"), "draft_copy": ("A15", "C096"), "brain_script_writing": ("A15", "C021"),
    "brain_contextual_generation": ("A15", "C096"), "brain_topic_ideation": ("A14", "C018"),
    "brain_opportunity_discovery": ("A11", "C015"), "brain_content_strategy": ("A12", "C016"),
    "brain_creative_direction": ("A18", "C023"), "brain_financial_claims": ("A16", "C019"),
    "brain_claim_mapping": ("A16", "C019"), "brain_revision_proposals": ("A16", "C038"),
    "brain_compliance_assist": ("A43", "C034"), "brain_evaluation": ("A22", "C039"), "brain_research_plan": ("A05", "C001"),
    "brain_decomposition": ("A03", "O03"), "brain_agent_selection": ("A03", "O03"), "brain_optimization": ("A40", "O40")}
TITLES = {"editorial_brief": "Editorial brief", "draft_copy": "Daily learning note", "brain_script_writing": "Script of a real piece",
          "brain_contextual_generation": "Text of a piece", "brain_topic_ideation": "Topic ideas",
          "brain_opportunity_discovery": "Content opportunities", "brain_content_strategy": "Content strategy",
          "brain_creative_direction": "Creative direction", "brain_financial_claims": "Financial claims in a text",
          "brain_claim_mapping": "Which source supports which claim", "brain_revision_proposals": "Proposals for a revision",
          "brain_compliance_assist": "Passages to check", "brain_evaluation": "Rating of a draft", "brain_research_plan": "Research plan",
          "brain_decomposition": "Steps of a goal", "brain_agent_selection": "Choice of agents", "brain_optimization": "Ideas for improvement"}
HEAD = ("Approved additions for this task (prompt version {v}). They add to the rules above and never replace, weaken or "
        "reinterpret one of them; where the two differ, the rules above are followed.")
NAMES = {"policy": "Further rules", "task_guidance": "Guidance", "output_format": "Form of the answer", "examples": "Examples", "tone": "Tone"}


@dataclass(frozen=True)
class ActivePrompt:
    version_id: str
    sha256: str
    additions: str  # the trusted text that is sent after the rules
    execution_id: str


def tasks_of(role_id: str, capability_id: str) -> list[str]:
    """The model tasks that follow the instruction of this role and capability."""
    return [k for k, t in TARGET_OF.items() if t == (role_id, capability_id)]


def additions(baseline: RegisteredPrompt, active: RegisteredPrompt) -> str:
    """What the approved version says beyond the registry baseline, section by section."""
    out = []
    for k in ("policy", *EDITABLE_SECTIONS):
        old = set(lines(baseline.sections.get(k, "")))
        new = [x for x in lines(active.sections.get(k, "")) if x not in old]
        if new:
            out.append(f"{NAMES[k]}:\n" + "\n".join(new))
    return "\n\n".join(out)


def refused(said: str) -> bool:
    return bool(_hits((*CIRCUMVENTION, *UNTRUSTED_CHANNEL, *SECRET_LIKE), said))


class PromptReleases:
    """The approved version of a task's instruction for one brand; None: the rules of the code alone."""

    def __init__(self, db: Any, registry: Any):
        self.db, self.registry = db, registry

    def active(self, tenant: str, brand: str | None, role_id: str, capability_id: str) -> ActivePrompt | None:
        now, releases = self._find(tenant, brand, role_id, capability_id)
        if now is None:
            return None
        said = additions(registered_prompt(self.registry.snapshot, role_id, capability_id), now)
        if not said or refused(said):
            return None
        run = next(r["execution_id"] for r in releases if r.get("version_id") == now.version_id)
        return ActivePrompt(now.version_id, now.prompt_sha256, f"{HEAD.format(v=now.version_id)}\n\n{said}", run)

    def version(self, tenant: str, brand: str | None, role_id: str, capability_id: str) -> RegisteredPrompt | None:
        """The approved version itself, for whoever wants to build on it; None: the registry baseline."""
        return self._find(tenant, brand, role_id, capability_id)[0]

    def _find(self, tenant: str, brand: str | None, role_id: str, capability_id: str) -> tuple[RegisteredPrompt | None, list[dict[str, Any]]]:
        from brain_nexus.agents.central_brain.prompt_pipeline import ROLLBACK_ACTION, releases_from_rows, resolve_active

        if not brand:
            return None, []
        with self.db.scoped(tenant, brand) as conn:
            rows = [dict(r) for r in conn.execute(text(
                "SELECT e.execution_id, e.status, e.objective, e.result, e.failure, e.approval_id, e.created_at FROM brain_executions e"
                " JOIN approvals a ON a.approval_id = e.approval_id AND a.decision = 'GO' WHERE e.tenant_id = :t AND e.brand_id = :b"
                " AND e.spec_workflow_id = 'W21' AND e.objective -> 'prompt_optimization' ->> 'target_role_id' = :r AND"
                " e.objective -> 'prompt_optimization' ->> 'target_capability_id' = :c AND NOT EXISTS (SELECT 1 FROM"
                " brain_execution_events x WHERE x.execution_id = e.execution_id AND x.kind = 'policy' AND"
                " x.payload ->> 'action' = :act) ORDER BY e.created_at DESC LIMIT 5"),
                {"t": tenant, "b": brand, "r": role_id, "c": capability_id, "act": ROLLBACK_ACTION}).mappings()]
        if not rows:
            return None, []
        releases = releases_from_rows(rows, {str(r["approval_id"]): "GO" for r in rows}, {}, role_id, capability_id)
        baseline = registered_prompt(self.registry.snapshot, role_id, capability_id)
        now = resolve_active(baseline, releases)
        return (now if now.source == "release" else None), releases

    def for_task(self, tenant: str, brand: str | None, task_kind: str, role_id: str, capability_id: str) -> ActivePrompt | None:
        return self.active(tenant, brand, *TARGET_OF.get(task_kind, (role_id, capability_id)))


def of_gateway(gateway: Any, registry: Any) -> PromptReleases | None:
    """For a caller that has the provider gateway; None without a database or a registry (unit tests)."""
    db = getattr(gateway, "db", None)
    return PromptReleases(db, registry) if db is not None and registry is not None else None


def uses(conn: Any, brand: str, version_ids: list[str]) -> dict[str, int]:
    """How many runs of this brand recorded each version."""
    return {v: int(conn.execute(text("SELECT count(*) FROM brain_executions WHERE brand_id = :b AND spec_workflow_id IS DISTINCT FROM"
                                     " 'W21' AND (position(:v in coalesce(steps::text, '')) > 0 OR"
                                     " position(:v in coalesce(result::text, '')) > 0)"), {"b": brand, "v": v}).scalar_one())
            for v in version_ids if v}


__all__ = ["ActivePrompt", "PromptReleases", "TARGET_OF", "TITLES", "additions", "of_gateway", "refused", "tasks_of", "uses"]

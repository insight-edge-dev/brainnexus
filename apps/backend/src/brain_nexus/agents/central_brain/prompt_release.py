"""Which approved prompt version a model call uses (Mission 45, O50-O54, R06-01).

The rules of every model task are constants of the code (``prompt_assembly.TASK_INSTRUCTIONS``) and stay in front. A W21
release that a person approved **adds** to them for its own (role, capability) and brand: task guidance, output format,
examples, tone and further policy clauses. It is sent as a second trusted message, never in place of the rules. The same
lookup as on the page decides (``resolve_active``: the newest approved release, not rolled back, whose text still has the
approved digest), at every call, so an approval and a rollback count from the next call on. The text is screened once more
here: a release with an instruction that goes around a control is not used, whatever its approval says.

Two things hold a version back (Mission 45): a trial gives it to the stated share of the pieces only (``prompt_trials``), and a
version that was not tested with the model of now is not used with it (``prompt_models``).

Every output records the version (``ModelTaskRecord.prompt_version``, provenance of the production stages).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import prompt_models, prompt_trials, role_examples
from brain_nexus.agents.central_brain.skills_prompt import (
    CIRCUMVENTION,
    EDITABLE_SECTIONS,
    SECRET_LIKE,
    UNTRUSTED_CHANNEL,
    RegisteredPrompt,
    _hits,
    is_earlier_clause,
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
    trial_id: str | None = None  # this piece belongs to the group of a trial that gets the new version


@dataclass(frozen=True)
class ShownExamples:
    role_id: str
    sha256: str
    text: str


def tasks_of(role_id: str, capability_id: str) -> list[str]:
    """The model tasks that follow the instruction of this role and capability."""
    return [k for k, t in TARGET_OF.items() if t == (role_id, capability_id)]


def additions(baseline: RegisteredPrompt, active: RegisteredPrompt) -> str:
    """What the approved version says beyond the registry baseline, section by section."""
    out = []
    for k in ("policy", *EDITABLE_SECTIONS):
        old = set(lines(baseline.sections.get(k, "")))
        new = [x for x in lines(active.sections.get(k, "")) if x not in old and not is_earlier_clause(x)]
        if new:
            out.append(f"{NAMES[k]}:\n" + "\n".join(new))
    return "\n\n".join(out)


def refused(said: str) -> bool:
    return bool(_hits((*CIRCUMVENTION, *UNTRUSTED_CHANNEL, *SECRET_LIKE), said))


class PromptReleases:
    """The approved version of a task's instruction for one brand; None: the rules of the code alone."""

    def __init__(self, db: Any, registry: Any, settings: Any = None):
        self.db, self.registry, self.settings = db, registry, settings  # settings: a call for a piece may hold a trial, which is audited

    def active(self, tenant: str, brand: str | None, role_id: str, capability_id: str, *, run_id: str | None = None,
               task_kind: str | None = None) -> ActivePrompt | None:
        """``run_id``: the call belongs to this run, so a trial may give it the new version. ``task_kind``: for its model."""
        now, releases = self._find(tenant, brand, role_id, capability_id, run_id, task_kind)
        if now is None:
            return None
        said = additions(registered_prompt(self.registry.snapshot, role_id, capability_id), now)
        if not said or refused(said):
            return None
        run = next(r["execution_id"] for r in releases if r.get("version_id") == now.version_id)
        trial = next((r["on_trial"] for r in releases if r["execution_id"] == run and r.get("on_trial")), None)
        return ActivePrompt(now.version_id, now.prompt_sha256, f"{HEAD.format(v=now.version_id)}\n\n{said}", run, trial)

    def version(self, tenant: str, brand: str | None, role_id: str, capability_id: str) -> RegisteredPrompt | None:
        """The approved version itself, for whoever wants to build on it; None: the registry baseline."""
        return self._find(tenant, brand, role_id, capability_id)[0]

    def _find(self, tenant: str, brand: str | None, role_id: str, capability_id: str, run_id: str | None = None,
              task_kind: str | None = None) -> tuple[RegisteredPrompt | None, list[dict[str, Any]]]:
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
                " x.payload ->> 'action' = :act) ORDER BY e.created_at DESC LIMIT 20"),
                {"t": tenant, "b": brand, "r": role_id, "c": capability_id, "act": ROLLBACK_ACTION}).mappings()]
            if not rows:
                return None, []
            releases = releases_from_rows(rows, {str(r["approval_id"]): "GO" for r in rows}, {}, role_id, capability_id)
            trials = prompt_trials.states(conn, [r["execution_id"] for r in releases])
            releases = [{**r, "trial": (trials.get(r["execution_id"]) or {}).get("state")} for r in releases]
            baseline = registered_prompt(self.registry.snapshot, role_id, capability_id)
            piece = prompt_trials.piece_of(conn, run_id) if run_id else None
            if piece:
                releases = self._on_trial(conn, tenant, brand, releases, trials, piece, baseline, task_kind, self.settings)
            now = resolve_active(baseline, releases)
            if task_kind and now.source == "release":
                mine = next(r["execution_id"] for r in releases if r.get("version_id") == now.version_id)
                if not prompt_models.fits(conn, tenant, brand, mine, task_kind):
                    return None, releases  # the model changed since its test: the fixed rules answer alone until it is tested again
        return (now if now.source == "release" else None), releases

    @staticmethod
    def _on_trial(conn: Any, tenant: str, brand: str, releases: list[dict[str, Any]], trials: dict[str, dict[str, Any]], piece: str,
                  baseline: RegisteredPrompt, task_kind: str | None, settings: Any) -> list[dict[str, Any]]:
        """The releases as this one piece sees them: a running trial counts for it when the piece is in the group of the new version."""
        from brain_nexus.agents.central_brain.prompt_pipeline import resolve_active

        n = next((n for n, r in enumerate(releases) if r["state"] == "APPROVED" and r["trial"] in (None, "accepted", "running")), None)
        if n is None or releases[n]["trial"] != "running":
            return releases  # no trial, or a newer version is used for all
        r, t = releases[n], trials[releases[n]["execution_id"]]
        if task_kind and not prompt_models.fits(conn, tenant, brand, r["execution_id"], task_kind):
            return releases  # not tested with this model: nothing is tried with it and nothing is recorded
        versions = {"new": r["version_id"], "before": resolve_active(baseline, releases).version_id}
        got = prompt_trials.assign(conn, tenant, brand, t, piece, versions, prompt_models.configured(tenant, brand, task_kind) if task_kind else None,
                                   baseline.version_id, settings)
        return [{**x, "trial": None, "on_trial": t["trial_id"]} if x is r and got == "new" else x for x in releases]

    def for_task(self, tenant: str, brand: str | None, task_kind: str, role_id: str, capability_id: str, run_id: str | None = None) -> ActivePrompt | None:
        return self.active(tenant, brand, *TARGET_OF.get(task_kind, (role_id, capability_id)), run_id=run_id, task_kind=task_kind)


    def examples(self, task_kind: str, role_id: str) -> ShownExamples | None:
        """The good and the bad example of the role a task belongs to (TR08-04). None: a person said that one of them is not right."""
        from brain_nexus.core.role_judgements import withheld

        role = TARGET_OF.get(task_kind, (role_id, ""))[0]
        said = role_examples.for_model(role)
        return None if said is None or refused(said) or role in withheld(self.db) else ShownExamples(role, role_examples.digest(role), said)


def of_gateway(gateway: Any, registry: Any) -> PromptReleases | None:
    """For a caller that has the provider gateway; None without a database or a registry (unit tests)."""
    db = getattr(gateway, "db", None)
    return PromptReleases(db, registry, getattr(gateway, "settings", None)) if db is not None and registry is not None else None


def uses(conn: Any, brand: str, version_ids: list[str]) -> dict[str, int]:
    """How many runs of this brand recorded each version."""
    return {v: int(conn.execute(text("SELECT count(*) FROM brain_executions WHERE brand_id = :b AND spec_workflow_id IS DISTINCT FROM"
                                     " 'W21' AND (position(:v in coalesce(steps::text, '')) > 0 OR"
                                     " position(:v in coalesce(result::text, '')) > 0)"), {"b": brand, "v": v}).scalar_one())
            for v in version_ids if v}


__all__ = ["ActivePrompt", "PromptReleases", "TARGET_OF", "TITLES", "additions", "of_gateway", "refused", "tasks_of", "uses"]

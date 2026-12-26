"""Stage 5 seam: financial claim extraction (Batch 7 lane H).

**Integration point for Lane A** (Central Brain intelligence tasks via the provider gateway). Today the twelve
intelligence tasks are model-ready but not wired to a handle, so this runs ``brain_financial_claims`` with no handle:
the task's own deterministic fallback (``claim_ledger``), output schema-validated, every claim ``UNVERIFIED``
(the schema allows no other value). Main swaps :func:`extract` to the gateway path (mock in tests) at integration;
the output model is the same, so callers do not change.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from brain_nexus.agents.central_brain.compliance import content_policy
from brain_nexus.agents.central_brain.intelligence.base import run_brain_task
from brain_nexus.agents.central_brain.intelligence.tasks import FINANCIAL_CLAIMS

PATH = "deterministic_fallback (gateway wiring pending Lane A)"
ROLE, CAPABILITY = "A16", "C038"  # the fact-check owner (W06 step 4); used only as the calling identity


def extract(text: str, *, max_items: int = 30) -> dict[str, Any]:
    res = run_brain_task(FINANCIAL_CLAIMS, {"text": text[:20_000], "max_items": max_items},
                         SimpleNamespace(binding=None, handle=None, step=None), role_id=ROLE, capability_id=CAPABILITY)
    out = res.output.model_dump(mode="json")
    return {"path": PATH, "fallback_used": res.provenance.fallback_used, "model_route": res.provenance.model_route,
            "claims": out["claims"], "all_unverified": out["all_unverified"],
            "knowledge_status": out["knowledge_status"], "synthetic": True}


def policy_findings(text: str, *, financial: bool = True) -> list[dict[str, str]]:
    """The deterministic content policy (the gate that blocks; the extraction above only proposes).

    ``financial``: the run's own classification (Mission 41 Lane G, journey finding 11; ``runner.is_financial``):
    the finance-only rules (educational disclaimer, regulated call to action) apply to financial content, as in the
    Central Brain's own policy steps. The general rules (actionable signals, guaranteed outcomes, links, length)
    always apply. The default stays financial: an unknown classification is treated as financial (fail closed)."""
    return [f.as_dict() for f in content_policy(text, financial=financial, max_chars=20_000)]

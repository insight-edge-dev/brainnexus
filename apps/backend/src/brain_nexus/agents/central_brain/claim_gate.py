"""Deterministic claim gate for model output on the bounded-repair path (Mission 38 lane C; sandbox, pre-T00).

Runs on every schema-valid, provenance-valid answer of a ``ModelTask`` whose ``claim_gate`` is not ``"none"``: the
initial answer *and* every repaired one. A finding is **terminal**: the task stops HELD at once and the model is never
re-asked to "repair" it (re-asking would let a model rewrite an unsupported claim until a pattern no longer fires).

Findings (locations and rule ids only, never output text):

* ``prohibited:<kind>``: trading signals, guaranteed outcomes / misleading promotion (always); market predictions and
  calls to action (``financial`` level). Uses ``claims_b8b.prohibited_kind`` (proven risk disclosures such as
  "returns are not guaranteed" are neutralised first, ``disclosure_rules``).
* ``personalised_advice``: an allocation instruction addressed to the reader ("put half of your savings into ...",
  "you should buy ..."), ``financial`` level. PROPOSED rule, PENDING compliance-owner review; it only ever HOLDs.
* ``unsupported_figure``: a claim-bearing item (one with ``evidence_ids``) states a number that none of the evidence it
  cites contains. Numbers are compared as written (``5%``, ``1.5``, ``2026``), after removing thousands separators.

Nothing here edits, softens or removes text; it only reports. Deterministic, no model, no network, no DB.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel

ClaimGate = Literal["none", "standard", "financial"]

PERSONALISED_ADVICE = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"\b(put|invest|allocate|move|park|shift|transfer|keep)\b[^.!?]{0,40}\b(\d{1,3}\s?%|half|a third|a quarter|all|"
    r"most|everything)\b[^.!?]{0,20}\bof (your|ur)\b",
    r"\b(put|invest|allocate|park|move)\s+(all of |most of |half of )?(your|ur)\s+(savings|money|salary|pension|bonus|"
    r"portfolio|capital|emergency fund|income)\b[^.!?]{0,40}\b(into|in|on)\b",
    r"\byou (should|must|need to|ought to|have to)\s+(buy|sell|invest|put|allocate|move|switch|short)\b",
))
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?:\s?%)?")
_SKIP_KEYS = frozenset({"evidence_ids", "item_id", "evidence_id", "role_id", "capability_id", "workflow_id",
                        "metric", "criterion", "claim_type", "verification_status", "knowledge_status",
                        "proposal_state", "decided_by", "selected_idea_id"})


def personalised_advice(text: str) -> bool:
    return any(rx.search(text) for rx in PERSONALISED_ADVICE)


def _numbers(s: str) -> set[str]:
    return {re.sub(r"\s", "", m.group(0)).replace(",", "") for m in _NUMBER.finditer(s)}


def _strings(obj: Any, path: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k not in _SKIP_KEYS:
                out.extend(_strings(v, f"{path}.{k}"))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            out.extend(_strings(v, f"{path}[{i}]"))
    elif isinstance(obj, str):
        out.append((path, obj))
    return out


def _claim_items(obj: Any, path: str) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    if isinstance(obj, dict):
        if "evidence_ids" in obj:
            out.append((path, obj))
        for k, v in obj.items():
            if k != "evidence_ids":
                out.extend(_claim_items(v, f"{path}.{k}"))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            out.extend(_claim_items(v, f"{path}[{i}]"))
    return out


def gate_findings(output: BaseModel | Mapping[str, Any], *, level: ClaimGate,
                  evidence_text: Mapping[str, str]) -> list[str]:
    """Every terminal finding as ``"<path>: <rule>"``. ``evidence_text``: evidence id -> the text the model was given
    (only the ids the task may cite). Empty list = the answer passes the gate."""
    if level == "none":
        return []
    from brain_nexus.agents.central_brain.claims_b8b import prohibited_kind  # lazy: claims_b8b imports this layer

    data = output.model_dump(mode="json") if isinstance(output, BaseModel) else dict(output)
    financial = level == "financial"
    found: list[str] = []
    for path, s in _strings(data, "$"):
        kind = prohibited_kind(s, financial=financial)
        if kind:
            found.append(f"{path}: prohibited:{kind}")
        elif financial and personalised_advice(s):
            found.append(f"{path}: personalised_advice")
    for path, item in _claim_items(data, "$"):
        cited = " ".join(evidence_text.get(str(e), "") for e in item.get("evidence_ids") or ())
        have = _numbers(cited)
        for spath, s in _strings({k: v for k, v in item.items() if k != "evidence_ids"}, path):
            missing = sorted(n for n in _numbers(s) if n not in have and n.rstrip("%") not in have)
            if missing:
                found.append(f"{spath}: unsupported_figure ({len(missing)} figure(s) not in the cited evidence)")
    return list(dict.fromkeys(found))


__all__ = ["ClaimGate", "PERSONALISED_ADVICE", "gate_findings", "personalised_advice"]

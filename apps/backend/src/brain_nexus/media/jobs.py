"""Resumable, idempotent media jobs with partial-asset cleanup (Batch 6 lane D, sandbox, pre-T00).

A ``MediaJob`` runs named steps in order. After each step its output (JSON) and the content hashes it stored are
journaled atomically under the brand's scope. A re-run with the same job id and inputs skips completed steps
(idempotent: no step is executed twice, no asset is stored twice). A step that raises leaves the journal at the
last completed step; ``recover`` removes temp files and orphan objects (assets stored by the failed attempt that
the journal does not reference) and the next run resumes from the failed step. If the inputs digest changes the
journal is refused (a content correction is a new job/version, as W08 requires), never silently mixed.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from brain_nexus.media.store import LocalAssetStore, write_json_atomic
from brain_nexus.media.timeline import sha256_of

StepFn = Callable[[dict[str, Any], "StepContext"], dict[str, Any]]


class JobConflict(RuntimeError):
    pass


class StepContext:
    def __init__(self, store: LocalAssetStore, tenant_id: str, brand_id: str, label_prefix: str):
        self.store, self.tenant_id, self.brand_id, self.prefix = store, tenant_id, brand_id, label_prefix
        self.stored: list[str] = []

    def put(self, data: bytes, provenance: Any, label: str = "") -> str:
        rec = self.store.put(self.tenant_id, self.brand_id, data, provenance, label=f"{self.prefix}{label}")
        self.stored.append(rec.sha256)
        return rec.sha256


class MediaJob:
    def __init__(self, store: LocalAssetStore, tenant_id: str, brand_id: str, job_id: str,
                 steps: list[tuple[str, StepFn]]):
        self.store, self.tenant_id, self.brand_id, self.job_id, self.steps = store, tenant_id, brand_id, job_id, steps
        self.path = store.journal_path(tenant_id, brand_id, job_id)

    def journal(self) -> dict[str, Any] | None:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else None

    def run(self, inputs: dict[str, Any]) -> dict[str, Any]:
        digest = sha256_of(inputs)
        j = self.journal() or {"job_id": self.job_id, "inputs_sha256": digest, "completed": [], "outputs": {},
                               "assets": {}, "executed": [], "status": "RUNNING"}
        if j["inputs_sha256"] != digest:
            raise JobConflict("inputs changed for an existing job: start a new job/version")
        state = {"inputs": inputs, **j["outputs"]}
        j["executed"] = []
        for name, fn in self.steps:
            if name in j["completed"]:
                continue
            ctx = StepContext(self.store, self.tenant_id, self.brand_id, f"job:{self.job_id}:{name}:")
            j["status"] = f"RUNNING:{name}"
            try:
                out = fn(state, ctx)
            except Exception as e:  # noqa: BLE001 -- journal the failure class only (no payload)
                j["status"], j["failed_step"], j["error"] = "FAILED", name, type(e).__name__
                write_json_atomic(self.path, j)
                raise
            state[name] = out
            j["outputs"][name], j["assets"][name] = out, sorted(set(ctx.stored))
            j["completed"].append(name)
            j["executed"].append(name)
            j.pop("failed_step", None)
            j.pop("error", None)
            write_json_atomic(self.path, j)
        j["status"] = "COMPLETED"
        write_json_atomic(self.path, j)
        return j

    def recover(self) -> dict[str, Any]:
        """Remove partial writes and assets not referenced by any completed step of any journaled job."""
        removed = self.store.cleanup_partials(self.tenant_id, self.brand_id)
        jobs_dir = self.path.parent
        keep: set[str] = set()
        for p in jobs_dir.glob("*.json"):
            for shas in json.loads(p.read_text(encoding="utf-8")).get("assets", {}).values():
                keep.update(shas)
        orphans = [a.sha256 for a in self.store.list(self.tenant_id, self.brand_id)
                   if a.sha256 not in keep and a.label.startswith(f"job:{self.job_id}:")]
        for sha in orphans:
            self.store.delete(self.tenant_id, self.brand_id, sha)
        return {"partials_removed": removed, "orphan_assets_removed": len(orphans)}


__all__ = ["JobConflict", "MediaJob", "StepContext"]

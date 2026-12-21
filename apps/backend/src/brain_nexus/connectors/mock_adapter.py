"""Deterministic mock ``ProviderAdapter`` for every ``Operation`` (batch 5, lane A). No network; ``synthetic=True``.

Outputs are a pure function of the request (sha256-derived), so replays and tests are reproducible. Tests can
inject a fault ``script``: one entry per attempt, either ``None`` (answer normally), a ``ProviderError`` to raise,
or a callable ``(request) -> ProviderResponse`` (e.g. to return an invalid response).
The synthetic rates below are SYNTHETIC: they meter only the synthetic cap and never satisfy a gate.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from typing import Any

from brain_nexus.connectors.provider_types import (
    CancelToken,
    ErrorKind,
    MediaAssetRef,
    MediaKind,
    Operation,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    RateSnapshot,
    Usage,
)

MOCK_PROVIDER_ID = "mock"
MOCK_MODELS = {Operation.IMAGE: "mock-image", Operation.SPEECH: "mock-speech", Operation.VIDEO: "mock-video"}
MOCK_DEFAULT_MODEL = "mock-text"


def mock_model_for(op: Operation) -> str:
    return MOCK_MODELS.get(op, MOCK_DEFAULT_MODEL)


def synthetic_rates(provider_id: str = MOCK_PROVIDER_ID) -> dict[tuple[str, str], RateSnapshot]:
    def rs(model: str, unit: str) -> RateSnapshot:
        return RateSnapshot(provider_id=provider_id, model_id=model, version="synthetic-rate-v1", unit=unit,
                            input_microcredits_per_unit=1, output_microcredits_per_unit=1, source="SYNTHETIC")

    return {(provider_id, MOCK_DEFAULT_MODEL): rs(MOCK_DEFAULT_MODEL, "token"),
            (provider_id, "mock-image"): rs("mock-image", "image"),
            (provider_id, "mock-speech"): rs("mock-speech", "character"),
            (provider_id, "mock-video"): rs("mock-video", "second")}


def _instance(schema: dict[str, Any], seed: str) -> Any:
    """Smallest deterministic instance of a (supported-subset) JSON schema."""
    if "const" in schema:
        return schema["const"]
    if schema.get("enum"):
        return schema["enum"][0]
    t = schema.get("type", "object")
    t = t[0] if isinstance(t, list) else t
    if t == "object":
        props = schema.get("properties") or {}
        return {k: _instance(props.get(k, {"type": "string"}), seed + k) for k in schema.get("required") or props}
    if t == "array":
        n = max(1, int(schema.get("minItems", 1)))
        return [_instance(schema.get("items") or {"type": "string"}, f"{seed}{i}") for i in range(n)]
    if t == "integer":
        return int(schema.get("minimum", 0))
    if t == "number":
        return float(schema.get("minimum", 0))
    if t == "boolean":
        return False
    if t == "null":
        return None
    s = f"synthetic-{hashlib.sha256(seed.encode()).hexdigest()[:8]}"
    lo, hi = int(schema.get("minLength", 0)), int(schema.get("maxLength", 64))
    s = s[:hi] if hi >= 1 else ""
    return s + "x" * max(0, lo - len(s))


class MockAdapter:
    """Implements ``ProviderAdapter`` for all operations, deterministically."""

    synthetic = True

    def __init__(self, provider_id: str = MOCK_PROVIDER_ID, script: list[Any] | None = None,
                 supported: frozenset[Operation] | None = None):
        self.provider_id = provider_id
        self.supported_operations = supported if supported is not None else frozenset(Operation)
        self.script = list(script or [])
        self.calls = 0
        self.timeouts_seen: list[float] = []
        self.last_error_kind: str | None = None

    def _text(self, r: ProviderRequest) -> str:
        return " ".join([p.text or "" for m in r.messages for p in m.parts if p.kind == "text"] + list(r.input_texts))

    def execute(self, request: ProviderRequest, *, timeout_s: float, cancel: CancelToken) -> ProviderResponse:
        self.calls += 1
        self.timeouts_seen.append(timeout_s)
        if cancel.cancelled:
            raise ProviderError(ErrorKind.CANCELLED, "cancelled before send")
        if self.script:
            step = self.script.pop(0)
            if isinstance(step, ProviderError):
                self.last_error_kind = step.kind.value
                raise step
            if callable(step):
                return step(request)
        if request.operation not in self.supported_operations:
            raise ProviderError(ErrorKind.UNSUPPORTED, f"mock does not support {request.operation.value}")
        return self.answer(request)

    def answer(self, r: ProviderRequest) -> ProviderResponse:
        text = self._text(r)
        digest = hashlib.sha256(json.dumps([r.operation.value, text, r.json_schema], sort_keys=True,
                                           default=str).encode()).hexdigest()
        tin = max(1, math.ceil(len(text) / 4))
        out: dict[str, Any] = {}
        op = r.operation
        tout = 0
        if op in (Operation.TEXT, Operation.REASONING):
            out["output_text"] = f"[synthetic {op.value} {digest[:12]}] {text[:80]}"
            tout = min(r.max_output_units, max(1, len(out["output_text"]) // 4))
            if op is Operation.REASONING and r.json_schema is not None:
                out["output_json"] = _instance(r.json_schema, digest)
        elif op is Operation.STRUCTURED:
            out["output_json"] = _instance(r.json_schema or {"type": "object"}, digest)
            tout = min(r.max_output_units, max(1, len(json.dumps(out["output_json"])) // 4))
        elif op is Operation.EMBEDDING:
            vecs = []
            for t in r.input_texts:
                h = hashlib.sha256(t.encode()).digest()
                vecs.append(tuple(round((b - 127.5) / 127.5, 6) for b in h[:8]))
            out["embeddings"] = tuple(vecs)
        elif op is Operation.VIDEO:
            secs = int(r.options.get("max_duration_s", 1)) if isinstance(r.options.get("max_duration_s"), int) else 1
            secs = max(1, min(secs, math.ceil(len(text) / 15) or 1))  # ~15 chars/s of speech, within the bound
            vertical = r.options.get("aspect_ratio") == "9:16"
            out["asset"] = MediaAssetRef(
                asset_id=f"mock-{digest[:16]}", kind=MediaKind.VIDEO, mime_type="video/mp4", sha256=digest,
                byte_size=0, storage_ref=f"mock://synthetic/{digest[:32]}", width=1080 if vertical else 1920,
                height=1920 if vertical else 1080, duration_ms=secs * 1000, provider_id=self.provider_id,
                model_id=r.model_id, request_id=None, synthetic=True)
            tin, tout = 0, secs
        elif op in (Operation.IMAGE, Operation.SPEECH):
            img = op is Operation.IMAGE
            out["asset"] = MediaAssetRef(
                asset_id=f"mock-{digest[:16]}", kind=MediaKind.IMAGE if img else MediaKind.AUDIO,
                mime_type="image/png" if img else "audio/mpeg", sha256=digest, byte_size=0,
                storage_ref=f"mock://synthetic/{digest[:32]}", width=1024 if img else None,
                height=1024 if img else None, duration_ms=None if img else 1000, provider_id=self.provider_id,
                model_id=r.model_id, request_id=None, synthetic=True)
            if img:
                tin, tout = 0, int(r.options.get("n", 1)) if isinstance(r.options.get("n", 1), int) else 1
            else:
                tin, tout = len(text), 0
        return ProviderResponse(idempotency_key=r.idempotency_key, provider_id=self.provider_id, model_id=r.model_id,
                                operation=op, usage=Usage(input_units=tin, output_units=tout, cost_status="ESTIMATED"),
                                provider_request_ref=f"mock-req-{digest[:16]}", latency_ms=0, synthetic=True, **out)

    def health(self) -> dict[str, Any]:
        return {"configured": True, "enabled": True, "last_error_kind": self.last_error_kind, "synthetic": True}


ScriptStep = ProviderError | Callable[[ProviderRequest], ProviderResponse] | None

__all__ = ["MockAdapter", "MOCK_PROVIDER_ID", "MOCK_DEFAULT_MODEL", "mock_model_for", "synthetic_rates", "ScriptStep"]

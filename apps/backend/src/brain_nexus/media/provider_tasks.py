"""Image and voiceover task preparation (Batch 6 lane D, sandbox, pre-T00).

Builds ``ProviderRequest`` specs (``Operation.IMAGE`` / ``Operation.SPEECH``) for the single provider gateway. This
module never calls a provider and never constructs an adapter: ``submit`` hands the request to
``ProviderGateway.execute``, which enforces the ADR-0017 order (scope, kill switch, idempotency, approval, route,
rate, cap) and refuses every real provider today (no approved decision, cap 0, ``REAL_SPEND_DENIED``). In the
sandbox only the ``mock`` provider answers, with a synthetic asset reference.

Brief text is caller data: it is placed in a ``user`` message marked ``trusted=False`` (never instructions). A
voice id is never invented: without an owner-approved voice the voiceover task is HELD and no request is built.
"""

from __future__ import annotations

import hashlib
import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.connectors.provider_types import ContentPart, Message, Operation, ProviderRequest

APPROVED_VOICES: frozenset[str] = frozenset()  # PENDING_OWNER: no voice is approved (no clone, no default)
MAX_IMAGE_PROMPT = 2000
MAX_VOICE_CHARS = 5000
MAX_REALTIME_SCRIPT_CHARS = 2000


class ImageTask(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    brief: str = Field(min_length=1, max_length=MAX_IMAGE_PROMPT)
    width: int = Field(ge=64, le=4096)
    height: int = Field(ge=64, le=4096)
    n: int = Field(default=1, ge=1, le=4)
    purpose: Literal["thumbnail", "cover", "feed_visual", "scene_still"] = "thumbnail"
    # explicit quality: the gateway admits an IMAGE request only for an explicit (size, quality) with an
    # owner-verified ceiling; ``auto`` is never sent (final mission integration, fm-2 finding)
    quality: Literal["low", "medium", "high"] = "low"


class VoiceTask(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    script: str = Field(min_length=1, max_length=MAX_VOICE_CHARS)
    voice_id: str | None = None
    language: str = Field(default="en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")


class PreparedTask(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: str
    status: Literal["PREPARED", "HELD"]
    reason: str
    request: ProviderRequest | None = None
    spec_sha256: str | None = None
    generation: Literal["DISABLED_REAL_MOCK_ONLY"] = "DISABLED_REAL_MOCK_ONLY"
    synthetic: Literal[True] = True


def _key(kind: str, tenant_id: str, brand_id: str, task_id: str, body: str) -> str:
    return f"media:{kind}:{hashlib.sha256(f'{tenant_id}|{brand_id}|{task_id}|{body}'.encode()).hexdigest()[:40]}"


def prepare_image(task: ImageTask, *, tenant_id: str, brand_id: str, correlation_id: str,
                  provider_id: str = "mock", run_id: str | None = None) -> PreparedTask:
    body = f"{task.width}x{task.height}|{task.n}|{task.quality}|{task.purpose}|{task.brief}"
    req = ProviderRequest(
        idempotency_key=_key("image", tenant_id, brand_id, task.task_id, body), correlation_id=correlation_id,
        tenant_id=tenant_id, brand_id=brand_id, provider_id=provider_id, operation=Operation.IMAGE,
        messages=(Message(role="user", parts=(ContentPart(kind="text", text=task.brief),), trusted=False),),
        # options["purpose"] is the routing key (connectors/model_routing): the media purpose travels separately
        max_output_units=task.n, options={"size": f"{task.width}x{task.height}", "n": task.n,
                                          "quality": task.quality, "purpose": "image_generation",
                                          "media_purpose": task.purpose}, run_id=run_id)
    return PreparedTask(task_id=task.task_id, status="PREPARED", reason="request prepared for the gateway",
                        request=req, spec_sha256=hashlib.sha256(body.encode()).hexdigest())


def prepare_voiceover(task: VoiceTask, *, tenant_id: str, brand_id: str, correlation_id: str,
                      provider_id: str = "mock", approved_voices: frozenset[str] = APPROVED_VOICES,
                      run_id: str | None = None) -> PreparedTask:
    if provider_id != "mock" and (task.voice_id is None or task.voice_id not in approved_voices):
        return PreparedTask(task_id=task.task_id, status="HELD",
                            reason="VOICE_PENDING_OWNER: no owner-approved voice id (none is invented)")
    if provider_id != "mock" and len(task.script) > MAX_REALTIME_SCRIPT_CHARS:
        return PreparedTask(task_id=task.task_id, status="HELD",
                            reason=f"SCRIPT_TOO_LONG: a real speech request takes at most {MAX_REALTIME_SCRIPT_CHARS} "
                                   "characters (bounded Realtime output); split the script into segments")
    body = f"{task.language}|{task.voice_id or 'mock-voice'}|{task.script}"
    # Realtime speech is bounded in audio output tokens (fm-2): ~1.5 tokens per character + headroom, <= 4096.
    # The synthetic mock keeps its per-character unit so its exact synthetic cost is unchanged.
    units = len(task.script) if provider_id == "mock" else min(4096, math.ceil(1.5 * len(task.script)) + 64)
    req = ProviderRequest(
        idempotency_key=_key("speech", tenant_id, brand_id, task.task_id, body), correlation_id=correlation_id,
        tenant_id=tenant_id, brand_id=brand_id, provider_id=provider_id, operation=Operation.SPEECH,
        input_texts=(task.script,), max_output_units=units,
        options={"voice": task.voice_id or "mock-voice", "language": task.language}, run_id=run_id)
    return PreparedTask(task_id=task.task_id, status="PREPARED", reason="request prepared for the gateway",
                        request=req, spec_sha256=hashlib.sha256(body.encode()).hexdigest())


def submit(gateway: Any, principal: Any, prepared: PreparedTask) -> dict[str, Any]:
    """Send a prepared request through the gateway (the only path). Returns a redacted summary."""
    if prepared.request is None:
        return {"task_id": prepared.task_id, "decision": "HOLD", "reason": prepared.reason, "asset": None,
                "synthetic": True}
    out = gateway.execute(principal, principal.scope, prepared.request)
    resp = out.response
    return {"task_id": prepared.task_id, "decision": out.decision.value, "reason": out.reason,
            "error_kind": out.error.kind.value if out.error else None,
            "asset": resp.asset.model_dump(mode="json") if resp is not None and resp.asset is not None else None,
            "synthetic": True if resp is None else resp.synthetic}


__all__ = ["APPROVED_VOICES", "ImageTask", "PreparedTask", "VoiceTask", "prepare_image", "prepare_voiceover",
           "submit"]

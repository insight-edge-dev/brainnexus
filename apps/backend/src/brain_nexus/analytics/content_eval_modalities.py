"""Mock-mode evaluation across modalities: text, image, embedding, speech (home lane A, 2026-12-21; sandbox, pre-T00).

The Brain task evaluation (``intelligence.evaluation.evaluate_tasks``) covers text/structured/reasoning tasks only.
This runner exercises the other operations end to end in **mock mode**: build a typed ``ProviderRequest`` exactly as
the production path would (OpenAI size mapping for images, bounded speech script, embeddings batch), send it through
an executor, then check the answer deterministically:

* text      - non-empty, compliance ``content_policy`` (negation-aware disclosures), length bound;
* image     - the request size is a docs-valid OpenAI size chosen by ``provider_image_size_for_frame`` for the
              delivery frame; the answer is an IMAGE asset, synthetic, with positive dimensions;
* embedding - one finite, equal-dimension, non-zero vector per input; deterministic on replay; similarity in [-1, 1];
* speech    - script within the realtime bound, AUDIO asset, synthetic, positive duration.

Executors: ``gateway_executor(gateway, principal)`` (the ProviderGateway with the synthetic ``mock`` provider: real
reservations, idempotency and audit; used by the DB test) or ``direct_mock_executor()`` (the MockAdapter behind the
gateway's own ``request_problem`` / ``response_problem`` checks; no DB, used by the CLI). Real mode is refused here:
nothing in this module can reach a paid provider (``provider_id`` is always ``mock``). Every report is synthetic,
never gate evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors.model_routing import openai_image_size_problem, provider_image_size_for_frame
from brain_nexus.connectors.provider_types import (
    CancelToken,
    ContentPart,
    MediaKind,
    Message,
    Operation,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
)

Modality = Literal["text", "image", "embedding", "speech"]
MODALITIES: tuple[Modality, ...] = ("text", "image", "embedding", "speech")
PROVIDER_ID = "mock"
MAX_SPEECH_CHARS = 2000      # same bound as media.provider_tasks.MAX_REALTIME_SCRIPT_CHARS (realtime response)
MAX_EMBED_INPUTS = 64
MAX_TEXT_CHARS = 4000

DEFAULT_INPUTS: dict[str, dict[str, Any]] = {
    "text": {"prompt": "Explain what a systematic investment plan is, for beginners.", "max_chars": 1000,
             "financial": False},
    "image": {"brief": "Calm illustration of a savings jar on a desk", "frame_width": 1080, "frame_height": 1920,
              "quality": "low"},
    "embedding": {"texts": ["SIP basics", "Mutual fund risk disclosure", "SIP basics"]},
    "speech": {"script": "A systematic investment plan invests a fixed amount at regular intervals.",
               "voice": "marin"},
}

Executor = Callable[[ProviderRequest], ProviderResponse]


class ModalityInputError(ValueError):
    pass


@dataclass(frozen=True)
class ModalityResult:
    modality: Modality
    status: Literal["PASS", "FAIL", "HELD", "ERROR"]
    checks: tuple[str, ...]
    problems: tuple[str, ...] = ()
    request_summary: dict[str, Any] = field(default_factory=dict)
    synthetic: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {"modality": self.modality, "status": self.status, "checks": list(self.checks),
                "problems": list(self.problems), "request": self.request_summary, "synthetic": self.synthetic}


@dataclass(frozen=True)
class ModalityReport:
    results: tuple[ModalityResult, ...]
    synthetic: bool = True
    live_validated: bool = False
    evidence_effect: str = "NONE"
    approval_effect: str = "NONE"
    network_calls: int = 0
    provider_id: str = PROVIDER_ID

    @property
    def counts(self) -> dict[str, int]:
        out = {k: 0 for k in ("PASS", "FAIL", "HELD", "ERROR")}
        for r in self.results:
            out[r.status] += 1
        return out | {"total": len(self.results)}

    def as_dict(self) -> dict[str, Any]:
        return {"results": [r.as_dict() for r in self.results], "counts": self.counts, "synthetic": True,
                "live_validated": False, "evidence_effect": "NONE", "approval_effect": "NONE",
                "network_calls": self.network_calls, "provider_id": self.provider_id}


# ---- request builders (validated inputs only) -----------------------------------------------------------------------
def _key(modality: str, tenant: str, brand: str | None, body: Any) -> str:
    h = hashlib.sha256(json.dumps([modality, tenant, brand, body], sort_keys=True).encode()).hexdigest()[:40]
    return f"meval:{modality}:{h}"


def _str(v: Any, name: str, max_len: int) -> str:
    if not isinstance(v, str) or not v.strip() or len(v) > max_len:
        raise ModalityInputError(f"{name} must be non-empty text of at most {max_len} characters")
    return v


def build_request(modality: Modality, inp: Mapping[str, Any], *, tenant_id: str, brand_id: str | None,
                  correlation_id: str = "meval") -> ProviderRequest:
    base = dict(correlation_id=correlation_id, tenant_id=tenant_id, brand_id=brand_id, provider_id=PROVIDER_ID)
    if modality == "text":
        prompt = _str(inp.get("prompt"), "text.prompt", MAX_TEXT_CHARS)
        mc = inp.get("max_chars", 1000)
        if not isinstance(mc, int) or isinstance(mc, bool) or not 50 <= mc <= MAX_TEXT_CHARS:
            raise ModalityInputError(f"text.max_chars must be 50..{MAX_TEXT_CHARS}")
        return ProviderRequest(idempotency_key=_key("text", tenant_id, brand_id, [prompt, mc]),
                               operation=Operation.TEXT, max_output_units=max(1, mc // 2),
                               messages=(Message(role="user", trusted=False,
                                                 parts=(ContentPart(kind="text", text=prompt),)),), **base)
    if modality == "image":
        brief = _str(inp.get("brief"), "image.brief", 1000)
        w, h = inp.get("frame_width"), inp.get("frame_height")
        try:
            choice = provider_image_size_for_frame(w, h)
        except ValueError as e:
            raise ModalityInputError(f"image frame invalid: {e}") from None
        q = inp.get("quality", "low")
        if q not in ("low", "medium", "high"):
            raise ModalityInputError("image.quality must be low|medium|high")
        return ProviderRequest(idempotency_key=_key("image", tenant_id, brand_id, [brief, w, h, q]),
                               operation=Operation.IMAGE, max_output_units=1,
                               options={"size": choice.size, "quality": q, "n": 1, "frame": choice.frame,
                                        "fit": choice.fit},
                               messages=(Message(role="user", trusted=False,
                                                 parts=(ContentPart(kind="text", text=brief),)),), **base)
    if modality == "embedding":
        texts = inp.get("texts")
        if not isinstance(texts, list) or not 1 <= len(texts) <= MAX_EMBED_INPUTS:
            raise ModalityInputError(f"embedding.texts must be a list of 1..{MAX_EMBED_INPUTS} texts")
        texts = [_str(t, "embedding.texts[]", 2000) for t in texts]
        return ProviderRequest(idempotency_key=_key("embedding", tenant_id, brand_id, texts),
                               operation=Operation.EMBEDDING, input_texts=tuple(texts), max_output_units=1, **base)
    if modality == "speech":
        script = _str(inp.get("script"), "speech.script", MAX_SPEECH_CHARS)
        voice = _str(inp.get("voice", "marin"), "speech.voice", 40)
        return ProviderRequest(idempotency_key=_key("speech", tenant_id, brand_id, [script, voice]),
                               operation=Operation.SPEECH, input_texts=(script,),
                               max_output_units=min(4096, math.ceil(1.5 * len(script)) + 64),
                               options={"voice": voice}, **base)
    raise ModalityInputError(f"unknown modality {modality!r}")


# ---- deterministic checks -------------------------------------------------------------------------------------------
def _check(modality: Modality, req: ProviderRequest, resp: ProviderResponse, inp: Mapping[str, Any],
           replay: Executor | None) -> tuple[list[str], list[str], bool]:
    """(checks passed, problems, held)."""
    ok: list[str] = []
    bad: list[str] = []
    held = False
    if resp.synthetic is not True:
        bad.append("response is not synthetic (mock mode only)")
    if modality == "text":
        from brain_nexus.agents.central_brain.compliance import content_policy

        t = resp.output_text or ""
        (ok if t.strip() else bad).append("non_empty_text")
        fs = [f for f in content_policy(t, financial=bool(inp.get("financial")), max_chars=int(
            inp.get("max_chars", 1000))) if f.severity != "INFO"]
        if any(f.severity == "BLOCK" for f in fs):
            bad.extend(f"policy.{f.rule}" for f in fs if f.severity == "BLOCK")
        elif fs:
            held = True
            bad.extend(f"policy.{f.rule}" for f in fs)
        else:
            ok.append("content_policy_clean")
    elif modality == "image":
        size = req.options.get("size")
        (ok if openai_image_size_problem(size, allow_auto=False) is None else bad).append("provider_size_docs_valid")
        a = resp.asset
        (ok if a is not None and a.kind is MediaKind.IMAGE else bad).append("image_asset")
        if a is not None:
            (ok if a.synthetic else bad).append("asset_synthetic")
            (ok if (a.width or 0) > 0 and (a.height or 0) > 0 else bad).append("asset_dimensions")
    elif modality == "embedding":
        e = resp.embeddings or ()
        (ok if len(e) == len(req.input_texts) else bad).append("one_vector_per_input")
        dims = {len(v) for v in e}
        (ok if len(dims) == 1 and 0 not in dims else bad).append("equal_positive_dimension")
        finite = all(math.isfinite(x) for v in e for x in v)
        (ok if finite else bad).append("finite_values")
        (ok if all(any(x != 0 for x in v) for v in e) else bad).append("non_zero_vectors")
        if finite and e and len(dims) == 1:
            def cos(a, b):
                na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
                return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0
            sims = [cos(e[0], v) for v in e]
            (ok if all(-1.0 - 1e-9 <= s <= 1.0 + 1e-9 for s in sims) else bad).append("similarity_in_range")
            same = [i for i, t in enumerate(req.input_texts) if t == req.input_texts[0]]
            (ok if all(abs(sims[i] - 1.0) < 1e-9 for i in same) else bad).append("identical_inputs_identical")
        if replay is not None:
            again = replay(req)
            (ok if again.embeddings == resp.embeddings else bad).append("deterministic_replay")
    elif modality == "speech":
        a = resp.asset
        (ok if len(req.input_texts[0]) <= MAX_SPEECH_CHARS else bad).append("script_within_realtime_bound")
        (ok if a is not None and a.kind is MediaKind.AUDIO else bad).append("audio_asset")
        if a is not None:
            (ok if a.synthetic else bad).append("asset_synthetic")
            (ok if (a.duration_ms or 0) > 0 else bad).append("positive_duration")
    return ok, bad, held


def run_modalities(execute: Executor, *, tenant_id: str, brand_id: str | None,
                   modalities: list[str] | tuple[str, ...] | None = None,
                   inputs: Mapping[str, Mapping[str, Any]] | None = None,
                   replay: Executor | None = None, network_calls: Callable[[], int] = lambda: 0) -> ModalityReport:
    chosen = list(dict.fromkeys(modalities or MODALITIES))
    unknown = [m for m in chosen if m not in MODALITIES]
    if unknown:
        raise ModalityInputError(f"unknown modality: {', '.join(unknown)}")
    extra = set(inputs or {}) - set(MODALITIES)
    if extra:
        raise ModalityInputError(f"inputs for unknown modality: {', '.join(sorted(extra))}")
    out: list[ModalityResult] = []
    for m in chosen:
        inp = {**DEFAULT_INPUTS[m], **dict((inputs or {}).get(m) or {})}
        try:
            req = build_request(m, inp, tenant_id=tenant_id, brand_id=brand_id)  # type: ignore[arg-type]
        except ModalityInputError as e:
            out.append(ModalityResult(m, "ERROR", (), (f"INPUT_INVALID: {e}",)))  # type: ignore[arg-type]
            continue
        summary = {"operation": req.operation.value, "options": {k: v for k, v in req.options.items()},
                   "idempotency_key": req.idempotency_key}
        try:
            resp = execute(req)
        except ProviderError as e:
            out.append(ModalityResult(m, "HELD", (), (f"{e.kind.value}: {gp.safe_text(e.message)}",),  # type: ignore
                                      summary))
            continue
        ok, bad, held = _check(m, req, resp, inp, replay)  # type: ignore[arg-type]
        status = "FAIL" if bad and not held else ("HELD" if held else "PASS")
        out.append(ModalityResult(m, status, tuple(ok), tuple(bad), summary))  # type: ignore[arg-type]
    return ModalityReport(tuple(out), network_calls=int(network_calls()))


def direct_mock_executor() -> Executor:
    """MockAdapter behind the gateway's own request/response checks (no DB; no reservation)."""
    from brain_nexus.connectors.mock_adapter import MockAdapter, mock_model_for

    adapter = MockAdapter()

    def execute(req: ProviderRequest) -> ProviderResponse:
        req = req.model_copy(update={"model_id": req.model_id or mock_model_for(req.operation)})
        if (p := gp.request_problem(req, adapter.supported_operations)) is not None:
            from brain_nexus.connectors.provider_types import ErrorKind

            raise ProviderError(ErrorKind.INVALID_REQUEST, f"{p[0]}: {p[1]}")
        resp = adapter.execute(req, timeout_s=10.0, cancel=CancelToken())
        if (prob := gp.response_problem(req, resp, synthetic=True)) is not None:
            from brain_nexus.connectors.provider_types import ErrorKind

            raise ProviderError(ErrorKind.RESPONSE_INVALID, prob)
        return resp

    return execute


def gateway_executor(gateway: Any, principal: Any) -> Executor:
    """Through ``ProviderGateway.execute`` (mock provider): reservations, idempotency, audit."""
    from brain_nexus.core.contracts import Decision

    def execute(req: ProviderRequest) -> ProviderResponse:
        out = gateway.execute(principal, principal.scope, req)
        if out.decision is Decision.ALLOW and out.response is not None:
            return out.response
        from brain_nexus.connectors.provider_types import ErrorKind

        raise out.error or ProviderError(ErrorKind.INVALID_REQUEST, out.reason)

    return execute


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Mock-mode modality evaluation (synthetic; no network; no DB)")
    ap.add_argument("--modality", action="append", choices=MODALITIES)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    ex = direct_mock_executor()
    rep = run_modalities(ex, tenant_id="synthetic-tenant", brand_id=None, modalities=a.modality, replay=ex)
    if a.json:
        print(json.dumps(rep.as_dict(), indent=2, sort_keys=True))
    else:
        for r in rep.results:
            print(f"  [{r.status:5}] {r.modality:9} checks={len(r.checks)} problems={','.join(r.problems) or '-'}")
        print("  " + "  ".join(f"{k}={v}" for k, v in rep.counts.items()) + "  synthetic=true network_calls=0")
    return 0 if all(r.status == "PASS" for r in rep.results) else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

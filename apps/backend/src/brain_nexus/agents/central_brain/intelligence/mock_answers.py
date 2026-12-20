"""Schema-valid synthetic answers for the mock provider (final mission lane fm-3-brain; sandbox, pre-T00).

Known issue fixed here: the synthetic ``MockAdapter`` answers a structured request with the *smallest* instance of the
request schema (``synthetic-xxxxxxxx`` strings, empty evidence ids, minimum numbers). Those answers fail every brain
task's pydantic model, evidence-provenance rule or semantic checks, so a ``mock`` run silently fell back to the
deterministic output after one repair and the parsing / guard / validation path was never exercised in mock mode.

``SyntheticAnswerHandle`` wraps the execute handle of one brain task. The request still goes through the handle (the
gateway reservation, the ``MockAdapter`` call, usage metering and settle are unchanged). Only when the response is
**synthetic and from the ``mock`` provider** is its ``output_json`` replaced by a schema-valid synthetic answer: the
task's own deterministic template output, serialised as JSON. That answer then travels the *real* path: output
guard, pydantic validation, evidence-provenance check, the task's semantic checks, repair on failure, fallback.

Honesty rules:
* a non-synthetic response, or a response from any provider other than ``mock``, is never touched (a real answer is
  never replaced, and nothing here can turn a mock answer into a real one: ``synthetic`` stays ``True``);
* the provenance records ``answer_source = "mock_synthetic_template"`` and ``synthetic = True``; it is never labelled
  AI output;
* the substitution count is recorded (``substituted``) so tests and provenance can prove which path ran.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from brain_nexus.connectors.provider_types import ProviderRequest, ProviderResponse

MOCK_PROVIDER_ID = "mock"
ANSWER_SOURCE_MOCK_TEMPLATE = "mock_synthetic_template"


MOCK_ADAPTER_REF_PREFIX = "mock-req-"  # the ``MockAdapter``'s generic (sha256-derived) answer reference


def is_mock_synthetic(resp: ProviderResponse) -> bool:
    """The generic ``MockAdapter`` answer: synthetic, provider ``mock``, its own ``mock-req-`` reference.

    Scripted test answers (their own reference or none) and every non-synthetic answer are left untouched."""
    return (bool(resp.synthetic) and resp.provider_id == MOCK_PROVIDER_ID
            and str(resp.provider_request_ref or "").startswith(MOCK_ADAPTER_REF_PREFIX))


class SyntheticAnswerHandle:
    """Execute-handle wrapper: a synthetic ``mock`` structured answer becomes the task's schema-valid template."""

    def __init__(self, inner: Any, synth: Callable[[], Any]):
        self.inner, self.synth = inner, synth
        self.substituted = 0
        self.passed_through = 0

    def __getattr__(self, name: str) -> Any:  # used_units, reservation_id, responses, ... of the inner handle
        return getattr(self.inner, name)

    def execute(self, request: ProviderRequest, *, cancel: Any = None) -> ProviderResponse:
        resp = self.inner.execute(request, cancel=cancel)
        if request.json_schema is None or not is_mock_synthetic(resp):
            self.passed_through += 1
            return resp
        self.substituted += 1
        return resp.model_copy(update={"output_json": self.synth(), "output_text": None, "synthetic": True})


__all__ = ["ANSWER_SOURCE_MOCK_TEMPLATE", "SyntheticAnswerHandle", "is_mock_synthetic"]

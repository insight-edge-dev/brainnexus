"""Mission 43 (RC4 placements, PROPOSED; sandbox, pre-T00): run an unplaced mapped capability as an advisory annex.

``GET /sandbox/v1/brain/proposed-annexes`` lists the proposals and whether each is switched on;
``POST /sandbox/v1/brain/proposed-annexes/{id}/runs`` runs one beside a finished execution. Everything is OFF by
default and in staging/production (``agents/central_brain/proposed_annex.py``); the target execution never changes.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Response
from pydantic import Field

from brain_nexus.sandbox.category_router import STANDARD_ERRORS, UUID_RE
from brain_nexus.sandbox.intelligence_ops_router import _In, _Out, guarded, idem
from brain_nexus.sandbox.service import SandboxError

BASE = "/sandbox/v1/brain/proposed-annexes"


class ProposedAnnex(_Out):
    proposal_id: str
    role_id: str
    capability_id: str
    workflow_id: str
    source_workflow_id: str
    status: Literal["PROPOSED"]
    enabled: bool


class ProposedAnnexList(_Out):
    annexes: list[ProposedAnnex]


class ProposedAnnexRunIn(_In):
    brand_id: str = Field(max_length=128)
    target_execution_id: str = Field(pattern=UUID_RE)
    source_execution_id: str | None = Field(default=None, pattern=UUID_RE)


class ProposedAnnexRunOut(_Out):
    proposal_id: str
    proposal_status: Literal["PROPOSED"]
    advisory: bool
    target_execution_id: str
    target_status: str
    source_execution_id: str
    source_step_id: str
    run_status: str
    reason: str | None = None
    output: dict[str, Any] | None = None
    warnings: list[str]
    synthetic: bool


def build_proposed_annex_router(svc: Any) -> APIRouter:
    from brain_nexus.agents.central_brain import proposed_annex as pa

    r = APIRouter(tags=["central-brain"], responses=STANDARD_ERRORS)

    @r.get(BASE, response_model=ProposedAnnexList)
    def proposed_annexes(authorization: str | None = Header(default=None)):
        svc.principal(authorization)
        return {"annexes": pa.catalog()}

    @r.post(BASE + "/{proposal_id}/runs", status_code=201, response_model=ProposedAnnexRunOut,
            responses={200: {"model": ProposedAnnexRunOut, "description": "the same run again (idempotent)"}})
    def proposed_annex_run(proposal_id: str, body: ProposedAnnexRunIn, response: Response,
                           idempotency_key: str | None = Header(default=None),
                           authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        key = idem(idempotency_key)
        if key is None:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        out, created = guarded(pa.record_annex, svc.brain, p, proposal_id, body.brand_id, body.target_execution_id,
                               body.source_execution_id, key)
        if not created:
            response.status_code = 200
        return out

    return r


__all__ = ["build_proposed_annex_router"]

"""FastAPI routes for the provisional /sandbox/v1 contract (PROTOTYPE)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import JSONResponse

from brain_nexus.core.build_info import running_build
from brain_nexus.core.client_read import client_scope, whole_client_scope
from brain_nexus.publishing import urgent
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.models import ApprovalDecisionRequest, BrainObjectiveCreate, ContentRequestCreate
from brain_nexus.sandbox.service import SandboxError, SandboxService, platform_only
from brain_nexus.core.clients import is_platform_admin


def _int_param(value: str | None, name: str, default: int, lo: int, hi: int) -> int:
    if value is None:
        return default
    try:
        n = int(value)
    except ValueError as e:
        raise SandboxError(422, "VALIDATION_FAILED", f"{name} must be an integer") from e
    if n < lo or n > hi:
        raise SandboxError(422, "VALIDATION_FAILED", f"{name} must be between {lo} and {hi}")
    return n


def _page(items: list[dict[str, Any]], request: Request, limit: int, cursor: str | None,
          extra: dict[str, Any] | None = None) -> dict[str, Any]:
    start = _int_param(cursor, "cursor", 0, 0, 10**9)
    page_items = items[start:start + limit]
    next_cursor = str(start + limit) if start + limit < len(items) else None
    body: dict[str, Any] = {"items": page_items, "next_cursor": next_cursor, **(extra or {})}
    return body


def _idem_key(request: Request) -> str:
    key = request.headers.get("Idempotency-Key")
    if not key or not key.strip():
        raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
    return key


def build_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1")
    running_build()  # read when the server starts, not when somebody asks later

    def corr(request: Request) -> str:
        return getattr(request.state, "correlation_id", "missing-correlation-id")

    @r.get("/system/health", response_model=m.HealthResponse)
    def system_health(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Open without a sign-in, because start scripts ask it. Only a platform administrator reads the parts."""
        h = svc.system_health()
        try:
            whole = is_platform_admin(svc.principal(authorization, client_ok=True))
        except SandboxError:  # nobody signed in, or no longer
            whole = False
        return h if whole else h | {"service": "application"} | dict.fromkeys(
            ("database", "temporal", "objectstore", "worker_heartbeat", "watchdog_last_seen"))

    @r.get("/context", response_model=m.ContextResponse)
    def context(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization, client_ok=True)
        return svc.context(p)

    # Mission 43: the media, connections and analytics pages start from these two lists, so a platform administrator
    # reading one client gets that client's brand and channels (core.client_read: GET only, audited)
    @r.get("/brands", response_model=m.BrandList, dependencies=[Depends(client_scope)])
    def brands(request: Request, limit: str | None = None, cursor: str | None = None,
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        items = svc.brands(p)
        lim = _int_param(limit, "limit", 50, 1, 100)
        return _page(items, request, lim, cursor, {"synthetic": True})

    @r.get("/channels", response_model=m.ChannelList, dependencies=[Depends(client_scope)])
    def channels(request: Request, limit: str | None = None, cursor: str | None = None,
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        items = svc.channels(p)
        lim = _int_param(limit, "limit", 50, 1, 100)
        return _page(items, request, lim, cursor, {"synthetic": True})

    @r.get("/workflows/executions", response_model=m.WorkflowExecutionList)
    def workflows(request: Request, limit: str | None = None, cursor: str | None = None,
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        items = svc.list_workflows(p)
        lim = _int_param(limit, "limit", 50, 1, 100)
        return _page(items, request, lim, cursor, {"synthetic": True})

    @r.get("/agents", response_model=m.AgentList)
    def agents(request: Request, limit: str | None = None, cursor: str | None = None,
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        items = svc.list_agents(p)
        lim = _int_param(limit, "limit", 50, 1, 100)
        return _page(items, request, lim, cursor, {"synthetic": True})

    # Mission 46: a platform administrator reads the queue of the client they name (core.client_read: GET only, audited).
    # The decision knows the same parameter only to refuse it by name.
    @r.get("/approvals", response_model=m.ApprovalList, dependencies=[Depends(whole_client_scope)])
    def approvals(request: Request, limit: str | None = None, cursor: str | None = None,
                  group: Literal["content", "draft", "working_step"] | None = None,
                  decision: Literal["PENDING", "GO", "REJECTED", "REVOKED"] | None = None,
                  order: Literal["oldest", "newest"] = "oldest", hide_working_steps: bool = False,
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """``counts`` covers every approval of the scope that passes the group filters, not only this page."""
        p = svc.principal(authorization)
        rows = svc.list_approvals(p)
        items = [i for i in rows if (group is None or i["group"] == group)
                 and not (hide_working_steps and i["group"] == "working_step")]
        counts = {"working_steps": sum(1 for i in rows if i["group"] == "working_step"),
                  "drafts": sum(1 for i in items if i["group"] == "draft" and i["decision"] == "PENDING"),
                  "stopped": svc.stopped_approvals(p, items),
                  **{k: sum(1 for i in items if i["decision"] == d) for k, d in (
                      ("pending", "PENDING"), ("approved", "GO"), ("rejected", "REJECTED"), ("revoked", "REVOKED"))}}
        items = [i for i in items if decision is None or i["decision"] == decision]
        lim = _int_param(limit, "limit", 50, 1, 100)
        page = _page(urgent.ahead(items[::-1] if order == "newest" else items), request, lim, cursor,
                     {"synthetic": True, "counts": counts})
        svc.approval_previews(p, page["items"])
        page["deciding"] = svc.approval_rights(p, page["items"])
        return page

    @r.post("/approvals/{approval_id}/decision", response_model=m.ApprovalDecisionResponse, dependencies=[Depends(whole_client_scope)])
    def decide(approval_id: str, body: ApprovalDecisionRequest, request: Request,
               authorization: str | None = Header(default=None),
               idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
        p = svc.principal(authorization)
        key = _idem_key(request)
        body_hash = _body_hash(request, body)
        lock = svc.state.key_lock(p.scope.tenant_id, "approval_decision", key)
        with lock:
            prior = svc._check_idem(p, "approval_decision", key, body_hash)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            result = svc.decide_approval(p, approval_id, body, correlation_id=corr(request))
            svc._save_idem(p, "approval_decision", key, body_hash, 200, result)
            return JSONResponse(status_code=200, content=result)

    @r.get("/media/{asset_id}", response_model=m.MediaMetadata)
    def media_metadata(asset_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return svc.media_metadata(p, asset_id)

    @r.get("/media/{asset_id}/content")
    def media_content(asset_id: str, authorization: str | None = Header(default=None)) -> Response:
        p = svc.principal(authorization)
        data, mime = svc.media_content(p, asset_id)
        return Response(content=data, media_type=mime)

    @r.get("/receipts", response_model=m.ReceiptList)
    def receipts(request: Request, limit: str | None = None, cursor: str | None = None,
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        items = svc.list_receipts(p)
        lim = _int_param(limit, "limit", 50, 1, 100)
        return _page(items, request, lim, cursor, {"synthetic": True})

    @r.get("/spend", response_model=m.SpendResponse)
    def spend(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return svc.spend(platform_only(svc.principal(authorization), also="team"))

    @r.get("/audit", response_model=m.AuditResponse)
    def audit_log(request: Request, limit: str | None = None, cursor: str | None = None, newest_first: bool = False,
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        result = svc.audit_rows(p)
        if newest_first:  # Mission 45: the last thing that happened, not the last one of the first page
            result["items"].reverse()
        lim = _int_param(limit, "limit", 50, 1, 100)
        return _page(result["items"], request, lim, cursor, {
            "chain_valid": result["chain_valid"], "chain_reason": result["chain_reason"], "synthetic": True})

    @r.get("/calendar", response_model=m.CalendarList, dependencies=[Depends(client_scope)])
    def calendar(request: Request, limit: str | None = None, cursor: str | None = None,
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        items = svc.calendar(p)
        lim = _int_param(limit, "limit", 50, 1, 100)
        return _page(items, request, lim, cursor, {"synthetic": True})

    @r.get("/content-requests", response_model=m.ContentRequestList, dependencies=[Depends(client_scope)])
    def list_content_requests(limit: str | None = None, cursor: str | None = None,
                              authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return svc.content_requests(p, _int_param(limit, "limit", 50, 1, 100), _int_param(cursor, "cursor", 0, 0, 10**9))

    @r.get("/content-requests/{request_id}", response_model=m.ContentRequestOut, dependencies=[Depends(client_scope)])
    def get_content_request(request_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return svc.content_request(p, request_id)

    @r.post("/content-requests", status_code=202, response_model=m.ContentRequestCreated, dependencies=[Depends(client_scope)])
    def create_content_request(body: ContentRequestCreate, request: Request,
                               authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        key = _idem_key(request)
        status, result = svc.create_content_request(p, body, key, corr(request))
        return JSONResponse(status_code=status, content=result)

    # ---- Central Brain V1 (sandbox; deterministic routing, mock provider, ends at human approval) ----
    @r.get("/brain/registry", response_model=m.BrainRegistryResponse)
    def brain_registry(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return svc.brain_registry(p)

    @r.post("/brain/executions", status_code=202, response_model=m.BrainExecutionOut, dependencies=[Depends(client_scope)])
    def brain_execute(body: BrainObjectiveCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        key = _idem_key(request)
        status, view = svc.brain_submit(p, body, key, corr(request))
        return JSONResponse(status_code=status, content=m.BrainExecutionOut.model_validate(view).model_dump(mode="json"))

    @r.get("/brain/executions", response_model=m.BrainExecutionList, dependencies=[Depends(client_scope)])
    def brain_executions(request: Request, limit: str | None = None, cursor: str | None = None,
                         authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        items = svc.brain_list(p)
        lim = _int_param(limit, "limit", 50, 1, 100)
        return _page(items, request, lim, cursor, {"synthetic": True})

    @r.get("/brain/executions/{execution_id}", response_model=m.BrainExecutionOut, dependencies=[Depends(client_scope)])
    def brain_execution(execution_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return svc.brain_get(p, execution_id)

    return r


def _body_hash(request: Request, body: Any) -> str:
    import hashlib
    import json

    raw = body.model_dump(mode="json")
    return hashlib.sha256(json.dumps({"op": "approval_decision", "path": request.url.path, "body": raw},
                                     sort_keys=True, separators=(",", ":")).encode()).hexdigest()

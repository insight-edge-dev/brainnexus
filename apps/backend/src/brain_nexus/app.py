"""FastAPI app (PROTOTYPE, minimal).

``POST /v501/tasks`` is a prototype route only: it is NOT one of the 52 reference
``/v501`` operations (ADR-0016 §4/§5); the canonical HTTP style is open question Q2.
"""

from __future__ import annotations

import hashlib
import os
import threading
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text

from brain_nexus.config.settings import Settings, load_settings
from brain_nexus.core import audit
from brain_nexus.core.authz import OTHER_PROPERTY, WHOLE_BRAND, AuthError, DevTokenAuthenticator, authorize_scope
from brain_nexus.core.contracts import Ack, AckStatus, Error, ErrorCode, EventStatus, K01Envelope
from brain_nexus.infra import tables_version
from brain_nexus.infra.db import Database
from brain_nexus.sandbox.router import build_router
# Batch 7 lane B: /auth/v1 is mounted by sandbox.auth_router.install_auth (imported in create_app)
from brain_nexus.sandbox.calendar_router import build_calendar_router
from brain_nexus.sandbox.context_router import build_context_router
from brain_nexus.sandbox.evidence_router import build_evidence_router
from brain_nexus.sandbox.factory_router import build_factory_router
from brain_nexus.sandbox.policy_router import build_policy_router
from brain_nexus.sandbox.prompt_router import build_prompt_router
from brain_nexus.sandbox.recovery_router import build_recovery_router
from brain_nexus.sandbox.usage_router import build_usage_router
from brain_nexus.sandbox.credit_router import build_credit_router
from brain_nexus.sandbox.analytics_router import build_analytics_router
from brain_nexus.sandbox.research_router import build_research_router  # Batch 4 lane E
from brain_nexus.sandbox.guardian_router import build_guardian_routers  # Batch 5 lane E
from brain_nexus.sandbox.b6f_router import build_b6f_routers  # Batch 6 lane F
from brain_nexus.memory.sandbox_router import build_memory_router  # Batch 6 lane H
from brain_nexus.sandbox.media_router import build_media_router  # Batch 6 lane D
from brain_nexus.sandbox.security_router import build_security_router
from brain_nexus.sandbox.service import SandboxError, SandboxService
from brain_nexus.sandbox.thinktank_router import build_thinktank_router
from brain_nexus.sandbox.onboarding_router import build_onboarding_router
from brain_nexus.sandbox.cockpit_router import build_cockpit_router
from brain_nexus.sandbox.pipeline_router import build_pipeline_router
from brain_nexus.sandbox.article_router import build_article_router
from brain_nexus.sandbox.watchdog_router import build_watchdog_router
from brain_nexus.sandbox.providers_router import build_providers_router  # Batch 5 lane A
from brain_nexus.agents.central_brain.intelligence.router import build_brain_intelligence_router  # Batch 6 lane B
from brain_nexus.sandbox.staging_eval_router import build_staging_eval_router  # Batch 7 lane A
from brain_nexus.sandbox.intelligence_router import build_intelligence_router  # Mission 40: Intelligence Hub

STATUS = {
    ErrorCode.UNAUTHENTICATED: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.SCOPE_MISMATCH: 403,
    ErrorCode.ACTOR_MISMATCH: 403,
    ErrorCode.VALIDATION_FAILED: 400,
    ErrorCode.IDEMPOTENCY_CONFLICT: 409,
    ErrorCode.NOT_FOUND: 404,
}


def _err(code: ErrorCode, msg: str, trace: str) -> JSONResponse:
    body = Error(code=code, message=msg, trace_id=trace)
    return JSONResponse(status_code=STATUS[code], content=body.model_dump(mode="json"))


def create_app(settings: Settings | None = None, db: Database | None = None,
               authn: DevTokenAuthenticator | None = None, *, signs_in: bool = True) -> FastAPI:
    settings = settings or load_settings()
    db = db or Database(settings.app_dsn())
    # Batch 7 lane B: staging/production never build dev tokens; principals come from the session cookie only.
    from brain_nexus.config.environment import DEPLOYED as _B7B_DEPLOYED, canonical_env as _b7b_env
    from brain_nexus.sandbox.auth_router import RefuseBearerAuthenticator, install_auth
    if authn is None and _b7b_env(settings.env) in _B7B_DEPLOYED:
        authn = RefuseBearerAuthenticator()
    authn = authn or DevTokenAuthenticator.from_env()
    from brain_nexus.core.release_manifest import RELEASE


    @asynccontextmanager
    async def served(_app: FastAPI) -> AsyncIterator[None]:  # Mission 47: only while the application is really served
        from brain_nexus.media.deliverables import start_resume

        stop = threading.Event()
        start_resume(db, stop)
        try:
            yield
        finally:
            stop.set()

    app = FastAPI(title="BRAIN NEXUS backend PROTOTYPE", version=RELEASE, lifespan=served)
    # Mission 38 lane H: structured JSON logs (correlation_id, tenant/brand, redacted; config/logs.py).
    from brain_nexus.config import logs as _bn_logs

    _bn_logs.configure_logging(env_name=settings.env)

    sandbox = SandboxService(settings, db, authn)
    app.state.sandbox = sandbox
    from brain_nexus.connectors import app_secrets

    app_secrets.install(app_secrets.AppSecrets(db, settings, "web", os.environ))  # Mission 47 (PROPOSED ADR-0085): the platform's own app at Google
    # Mission 39 lane I: the API-side Temporal client uses the same mTLS settings as the workers; a deployed API
    # refuses to start with an incomplete (or, in production, absent) configuration instead of failing at first use.
    from brain_nexus.config.environment import DEPLOYED as _M39_DEPLOYED
    from brain_nexus.config.temporal_tls import load_temporal_tls as _m39_tls

    if _b7b_env(settings.env) in _M39_DEPLOYED:
        _m39_tls(os.environ, settings.env)
    # Mission 39 lane I: Prometheus /metrics (protected by BN_METRICS_TOKEN in staging/production; not in OpenAPI).
    from brain_nexus.infra import app_metrics as _m39_metrics

    _metrics = _m39_metrics.install(app, sandbox, settings)

    @app.middleware("http")
    async def _correlation(request: Request, call_next):
        import re

        cid = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", cid):
            cid = str(uuid.uuid4())
        request.state.correlation_id = cid
        import time as _t

        _tok, _t0 = _bn_logs.begin_request(cid), _t.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        finally:
            _elapsed = _t.perf_counter() - _t0
            _bn_logs.log_request(request.method, request.url.path, status, _elapsed * 1000)
            _bn_logs.end_request(_tok)
            if _metrics is not None and _metrics.cfg.enabled:  # route TEMPLATE only: no ids in labels
                _route = getattr(request.scope.get("route"), "path", None) or "unmatched"
                _metrics.observe(request.method, _route, status, _elapsed)
        response.headers["X-Correlation-ID"] = cid
        return response

    from brain_nexus.core import rate_limit as _rl
    from brain_nexus.core.sessions import SESSION_COOKIE as _RL_COOKIE

    app.state.rate_limiter = _rl.limiter_from_env()

    @app.middleware("http")
    async def _rate_limit(request: Request, call_next):
        # Mission 40 recovery: a credential earns its own bucket only after an authentication path verified it;
        # forged/expired/unverified credentials share the peer's bucket and one global ceiling (core/rate_limit.py).
        # In-process pipeline calls (AsgiClient) are not network traffic: the request that started them was charged.
        limiter = request.app.state.rate_limiter
        if limiter is None or request.url.path in _rl.EXEMPT_PATHS or _rl.internal_call(request.scope):
            return await call_next(request)
        cred = _rl.credential_key(request.headers.get("authorization"), request.cookies.get(_RL_COOKIE))
        host = _rl.client_host(request.client.host if request.client else None,
                               request.headers.get("x-forwarded-for"), limiter.trusted_proxies)
        decision = limiter.admit(cred, _rl.peer_key(host), _rl.endpoint_group(request.url.path))
        if not decision.allowed:
            cid = getattr(request.state, "correlation_id", str(uuid.uuid4()))
            resp = JSONResponse(status_code=429, content={
                "error_code": "RATE_LIMITED", "message": "too many requests",
                "correlation_id": cid, "retryable": True,
            })
            for k, v in decision.headers.items():
                resp.headers[k] = v
            return resp
        tok, mark = _rl.bind_auth_mark()
        try:
            response = await call_next(request)
        finally:
            _rl.reset_auth_mark(tok)
        limiter.record_outcome(cred, authenticated=mark.authenticated, status=response.status_code,
                               issued=mark.issued)
        for k, v in decision.headers.items():
            response.headers[k] = v
        return response

    def _sandbox_error(status: int, code: str, message: str, cid: str, retryable: bool = False,
                       details: dict | None = None) -> JSONResponse:
        from brain_nexus.core.access_refusals import ASKER
        from brain_nexus.core.service_names import refusal

        asker = ASKER.get()  # Mission 45: a client reads what a service does, not who runs it
        person = asker.person if asker is not None else None
        message, details = refusal(person.scope.tenant_id if person is not None else None, message, details)
        return JSONResponse(status_code=status, content={
            "error_code": code, "message": message, "correlation_id": cid,
            "retryable": retryable, "details": details,
        })

    @app.exception_handler(SandboxError)
    async def _sandbox_http_error(request: Request, exc: SandboxError):
        cid = getattr(request.state, "correlation_id", str(uuid.uuid4()))
        if exc.status == 403:
            request.state.refusal = exc.error_code  # Mission 45 (O46): counted by the middleware of the sign-in
            request.state.not_theirs = exc.message if exc.message in (WHOLE_BRAND, OTHER_PROPERTY) else None  # Mission 46: and recorded in the audit chain of the client
        answer = _sandbox_error(exc.status, exc.error_code, exc.message, cid, exc.retryable, exc.details)
        if exc.status == 429 and exc.details and exc.details.get("retry_after_seconds"):
            answer.headers["Retry-After"] = str(exc.details["retry_after_seconds"])
        return answer

    from brain_nexus.media.media_jobs import MediaJobUnavailable  # Mission 38 lane B

    @app.exception_handler(MediaJobUnavailable)
    async def _media_worker_unavailable(request: Request, exc: MediaJobUnavailable):
        cid = getattr(request.state, "correlation_id", str(uuid.uuid4()))
        return _sandbox_error(503, exc.code, exc.message, cid, True, {"job_id": exc.job_id, "state": exc.state})

    from brain_nexus.media.store import AssetPurged

    @app.exception_handler(AssetPurged)
    async def _file_removed_for_good(request: Request, exc: AssetPurged):
        return _sandbox_error(410, "ASSET_PURGED", str(exc), getattr(request.state, "correlation_id", str(uuid.uuid4())), False, None)

    from brain_nexus.media.cloudinary_store import CloudinaryError  # Mission 41 lane B

    @app.exception_handler(CloudinaryError)
    async def _cloudinary_refused(request: Request, exc: CloudinaryError):
        # codes and setting names only: never a credential, a URL or a provider error body
        cid = getattr(request.state, "correlation_id", str(uuid.uuid4()))
        return _sandbox_error(exc.status, exc.code, exc.message[:300], cid, exc.retryable,
                              {"codes": list(exc.codes)} if exc.codes else None)

    def _refused(request: Request) -> str:
        """A client's other systems (/interface/) get the same shape in words of their own."""
        return ("the request holds a value that cannot be used" if request.url.path.startswith("/interface/")
                else "request failed sandbox contract validation")

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        cid = getattr(request.state, "correlation_id", str(uuid.uuid4()))
        if request.url.path.startswith(("/sandbox/", "/interface/")):
            return _sandbox_error(422, "VALIDATION_FAILED", _refused(request), cid,
                                  details={"errors": [str(e.get("msg", "invalid")) for e in exc.errors()]})
        return _err(ErrorCode.VALIDATION_FAILED, "request failed canonical contract validation", str(uuid.uuid4()))

    @app.exception_handler(ValidationError)
    async def _pydantic_validation(request: Request, exc: ValidationError):
        cid = getattr(request.state, "correlation_id", str(uuid.uuid4()))
        if request.url.path.startswith(("/sandbox/", "/interface/")):
            return _sandbox_error(422, "VALIDATION_FAILED", _refused(request), cid,
                                  details={"errors": [str(e.get("msg", "invalid")) for e in exc.errors()]})
        return _err(ErrorCode.VALIDATION_FAILED, "request failed canonical contract validation", str(uuid.uuid4()))

    # Mission 38 lane B: /sandbox/v1/media/jobs|workers (durable media jobs). Included BEFORE the core sandbox router so
    # its literal paths win over GET /sandbox/v1/media/{asset_id} (asset ids are UUIDs, never "jobs" / "workers").
    from brain_nexus.sandbox.media_jobs_router import build_media_jobs_router
    app.include_router(build_media_jobs_router(sandbox))
    from brain_nexus.sandbox.media_library_router import build_media_library_router

    app.include_router(build_media_library_router(sandbox))  # Mission 43: /sandbox/v1/media/library
    from brain_nexus.sandbox.creative_references_router import build_creative_references_router

    app.include_router(build_creative_references_router(sandbox))  # Mission 45: /sandbox/v1/creative/references
    from brain_nexus.sandbox.creative_ratings_router import build_creative_ratings_router

    app.include_router(build_creative_ratings_router(sandbox))  # Mission 45: /sandbox/v1/creative/ratings
    app.include_router(build_router(sandbox))
    app.include_router(build_calendar_router(sandbox))
    app.include_router(build_policy_router(sandbox))
    app.include_router(build_context_router(sandbox))
    app.include_router(build_evidence_router(sandbox))
    app.include_router(build_prompt_router(sandbox))
    app.include_router(build_security_router(sandbox))
    app.include_router(build_factory_router(sandbox))
    app.include_router(build_thinktank_router(sandbox))
    app.include_router(build_onboarding_router(sandbox))
    app.include_router(build_cockpit_router(sandbox))
    app.include_router(build_recovery_router(sandbox))
    app.include_router(build_usage_router(sandbox))
    app.include_router(build_credit_router(sandbox))
    app.include_router(build_pipeline_router(sandbox))
    app.include_router(build_article_router(sandbox))
    app.include_router(build_watchdog_router(sandbox))
    app.include_router(build_analytics_router(sandbox))
    app.include_router(build_research_router(sandbox))  # Batch 4 lane E: W02/W03
    app.include_router(build_providers_router(sandbox))  # Batch 5 lane A: provider gateway health
    for _r in build_guardian_routers(sandbox):  # Batch 5 lane E: W27 /continuity, W28 /lifecycle
        app.include_router(_r)
    app.include_router(build_memory_router(sandbox))  # Batch 6 lane H: /sandbox/v1/memory (read-only)
    app.include_router(build_brain_intelligence_router(sandbox))  # Batch 6 lane B: intelligence task readiness
    install_auth(app, sandbox, signs_in=signs_in)  # Batch 7 lane B: /auth/v1 + DB sessions/memberships + session-cookie principals
    from brain_nexus.sandbox.media_production_router import build_media_production_router  # Mission 39 lane F
    app.include_router(build_media_production_router(sandbox))  # /sandbox/v1/creative/production
    from brain_nexus.sandbox.trust_router import build_trust_router  # Mission 45

    app.include_router(build_trust_router(sandbox))  # /sandbox/v1/claims, /sandbox/v1/withdrawals
    from brain_nexus.sandbox.intelligence_use_router import build_intelligence_use_router
    from brain_nexus.sandbox.look_back_router import build_look_back_router
    from brain_nexus.sandbox.work_registry_router import build_work_registry_router

    from brain_nexus.sandbox.experiments_router import build_experiments_router

    app.include_router(build_experiments_router(sandbox))  # /sandbox/v1/learning/experiments
    from brain_nexus.sandbox.planning_router import build_planning_router

    app.include_router(build_planning_router(sandbox))  # /sandbox/v1/planning
    from brain_nexus.sandbox.topics_router import build_topics_router  # Mission 48: B-18
    app.include_router(build_topics_router(sandbox))  # /sandbox/v1/topics
    app.include_router(build_look_back_router(sandbox))  # analytics/look-back
    app.include_router(build_intelligence_use_router(sandbox))  # agents/knowledge, executions/*/contexts, learning/insights, prompts/drafts
    app.include_router(build_work_registry_router(sandbox))  # work-registry: workflows, agents, abilities, tools
    # ---- Mission 41 Lane C (operator-approved beyond RC4): /sandbox/v1/creative/lab ----
    from brain_nexus.sandbox.creative_lab_router import build_creative_lab_router

    app.include_router(build_creative_lab_router(sandbox))
    # ---- end Mission 41 Lane C ----
    # ---- Mission 41 Lane E (operator-approved beyond RC4): /sandbox/v1/benchmark ----
    from brain_nexus.sandbox.benchmark_router import build_benchmark_router

    app.include_router(build_benchmark_router(sandbox))
    # ---- end Mission 41 Lane E ----
    from brain_nexus.sandbox.provider_selection_router import (  # Mission 43/44
        build_provider_options_router,
        build_provider_selection_router,
    )

    app.include_router(build_provider_selection_router(sandbox))  # /sandbox/v1/platform/provider-selections
    app.include_router(build_provider_options_router(sandbox))  # /sandbox/v1/provider-options (client settings)
    from brain_nexus.sandbox.studio_router import build_studio_router

    app.include_router(build_studio_router(sandbox))  # /sandbox/v1/studio (avatars, voices, preferences, choices)
    from brain_nexus.sandbox.owner_decision_router import build_owner_decision_router  # Mission 44

    app.include_router(build_owner_decision_router(sandbox))  # /sandbox/v1/platform/decisions
    from brain_nexus.sandbox.compliance_notice_router import build_compliance_notice_router  # Mission 47

    app.include_router(build_compliance_notice_router(sandbox))  # /sandbox/v1/platform/notices
    from brain_nexus.sandbox.media_store_router import build_media_store_router  # Mission 47

    app.include_router(build_media_store_router(sandbox))  # /sandbox/v1/platform/media-store
    from brain_nexus.sandbox.incident_ack_router import build_incident_ack_router  # Mission 45

    app.include_router(build_incident_ack_router(sandbox))  # /sandbox/v1/platform/incidents
    from brain_nexus.sandbox.role_changes_router import build_role_changes_router  # Mission 45

    app.include_router(build_role_changes_router(sandbox))  # /sandbox/v1/platform/role-changes
    from brain_nexus.sandbox.resellers_router import build_resellers_router  # Mission 45

    app.include_router(build_resellers_router(sandbox))  # /sandbox/v1/platform/resellers + /portal/look/preview
    from brain_nexus.sandbox.passport_router import build_passport_router

    app.include_router(build_passport_router(sandbox))  # /sandbox/v1/content/items/{id}/passport|related|native, corrections, /quality
    from brain_nexus.sandbox.claim_path_router import build_claim_path_router

    app.include_router(build_claim_path_router(sandbox))  # /sandbox/v1/content/items/{id}/path
    from brain_nexus.sandbox.search_router import build_search_router

    app.include_router(build_search_router(sandbox))  # /sandbox/v1/search-figures, /client-studio/selections
    from brain_nexus.sandbox.work_control_router import build_work_control_router  # Mission 45
    app.include_router(build_work_control_router(sandbox))  # /sandbox/v1/work/stops
    from brain_nexus.sandbox.piece_control_router import build_piece_control_router

    app.include_router(build_piece_control_router(sandbox))  # /sandbox/v1/work/pieces, runs and assignments
    from brain_nexus.sandbox.channel_profile_router import build_channel_profile_router

    app.include_router(build_channel_profile_router(sandbox))  # /sandbox/v1/accounts/{id}/profile
    from brain_nexus.sandbox.work_map_router import build_work_map_router

    app.include_router(build_work_map_router(sandbox))  # /sandbox/v1/work/map and /holds
    from brain_nexus.sandbox.generation_router import build_generation_router  # Mission 44

    app.include_router(build_generation_router(sandbox))  # /sandbox/v1/media/generations
    app.include_router(build_media_router(sandbox))  # Batch 6 lane D: /sandbox/v1/creative
    [app.include_router(_r) for _r in build_b6f_routers(sandbox)]  # Batch 6 lane F: W13/W15/W31-W34 runs
    from brain_nexus.publishing.registries.router import build_registry_router  # Batch 7 lane E: registries (+ W25 above)
    app.include_router(build_registry_router(sandbox))  # Batch 7 lane E: /sandbox/v1/registries
    app.include_router(build_staging_eval_router(sandbox))  # Batch 7 lane A: /sandbox/v1/staging-eval
    app.include_router(build_intelligence_router(sandbox))  # Mission 40: /sandbox/v1/intelligence
    # Mission 41 Lane D (operator-approved beyond RC4): taxonomy, knowledge levels, acquisition, references, learning
    from brain_nexus.sandbox.category_router import build_category_routers
    for _r in build_category_routers(sandbox):  # /sandbox/v1/{platform,clients,category-knowledge,learning}
        app.include_router(_r)
    # end Mission 41 Lane D
    from brain_nexus.sandbox.intelligence_ops_router import build_intelligence_ops_router  # Mission 43
    app.include_router(build_intelligence_ops_router(sandbox))  # imports, retry, quarantine, source health, insights
    from brain_nexus.sandbox.library_router import build_library_router  # Mission 45
    app.include_router(build_library_router(sandbox))  # what people feed: jobs, library, versions, archive
    from brain_nexus.sandbox.training_center_router import build_training_center_router
    app.include_router(build_training_center_router(sandbox))  # the overview of all of it, and all feedback of people
    from brain_nexus.sandbox.company_intelligence_router import build_company_intelligence_router  # Mission 48
    app.include_router(build_company_intelligence_router(sandbox))  # what a company wants to know, read over years
    from brain_nexus.sandbox.knowledge_playground import build_playground_router
    app.include_router(build_playground_router(sandbox))  # a question to the knowledge, stored without its text
    from brain_nexus.sandbox.competitor_book import build_competitor_book_router
    app.include_router(build_competitor_book_router(sandbox))  # competitors of a brand: seen, concluded, own steps
    from brain_nexus.sandbox.learning_guard_router import build_learning_guard_router  # Mission 43 (T18)
    app.include_router(build_learning_guard_router(sandbox))  # shadow comparison, canary, drift alerts
    from brain_nexus.sandbox.automation_events_router import build_automation_events_router  # Mission 43
    app.include_router(build_automation_events_router(sandbox))  # research events that start automations
    from brain_nexus.sandbox.proposed_annex_router import build_proposed_annex_router  # Mission 43 (PROPOSED)
    app.include_router(build_proposed_annex_router(sandbox))  # opt-in advisory annex runs, OFF by default
    from brain_nexus.sandbox.brain_monitor_router import build_brain_monitor_router  # Mission 43 (PROPOSED)
    app.include_router(build_brain_monitor_router(sandbox))  # Central Brain monitor: activity, decisions, lineage
    # Mission 41 lane H (RC4 QA501-Q03-03, T15): owner toggles, four states per governed scope
    from brain_nexus.sandbox.owner_toggles_router import build_owner_toggles_router

    app.include_router(build_owner_toggles_router(sandbox))  # /sandbox/v1/owner-toggles
    # end Mission 41 lane H
    # Batch 9 lane 3: Central Brain content-production runs (/sandbox/v1/production)
    from brain_nexus.agents.central_brain.production_b9c_router import build_production_router  # Batch 9 lane 3
    app.include_router(build_production_router(sandbox))  # Batch 9 lane 3
    from brain_nexus.sandbox.client_spending_router import build_client_spending_router  # Mission 45 (PROPOSED ADR-0076)
    app.include_router(build_client_spending_router(sandbox))  # /sandbox/v1/client-spending: a client's money for real content
    from brain_nexus.sandbox.generation_activation_router import build_generation_activation_router  # PROPOSED ADR-0078
    app.include_router(build_generation_activation_router(sandbox))  # …/generation-activation: two people open a server
    from brain_nexus.sandbox.amendment_router import build_amendment_router  # PROPOSED ADR-0080
    app.include_router(build_amendment_router(sandbox))  # …/platform/amendments: people accept a change of the specification
    from brain_nexus.sandbox.spending_budgets_router import build_spending_budgets_router  # Mission 47 (PROPOSED ADR-0079)
    app.include_router(build_spending_budgets_router(sandbox))  # …/spending-budgets: the budgets of the Super Admin
    from brain_nexus.sandbox.finance_router import build_finance_router  # Mission 47 (PROPOSED ADR-0081)
    app.include_router(build_finance_router(sandbox))  # /sandbox/v1/finance: countries, licences, market data, trading signals
    from brain_nexus.sandbox.provider_keys_router import build_provider_keys_router  # Mission 47 (PROPOSED ADR-0085)
    app.include_router(build_provider_keys_router(sandbox))  # /sandbox/v1/provider-keys: stored sealed, never shown
    from brain_nexus.sandbox.content_router import build_content_router  # Mission 41 lane A (operator-approved)
    app.include_router(build_content_router(sandbox))  # /sandbox/v1/content (Command Center) + /portal/me
    from brain_nexus.sandbox.overview_router import build_overview_router  # Mission 45 (PROPOSED)
    app.include_router(build_overview_router(sandbox))  # command overview of both portals, activity history
    from brain_nexus.sandbox.profile_router import build_profile_router  # Mission 45 (PROPOSED)
    app.include_router(build_profile_router(sandbox))  # /sandbox/v1/me/profile: the own name, client and brands
    from brain_nexus.sandbox.content_strategy_router import build_content_strategy_router  # Mission 44: D-11, D-12, D-16
    app.include_router(build_content_strategy_router(sandbox))  # …/content-strategy, …/contract-records, …/platform/release
    from brain_nexus.sandbox.content_requests_router import build_content_requests_router  # Mission 43
    from brain_nexus.workflows.automation.events import content_request_starter
    app.include_router(build_content_requests_router(sandbox, content_request_starter(sandbox)))  # …/content/requests
    from brain_nexus.sandbox.platforms_router import build_platforms_router  # Final mission fm-5-connectors
    app.include_router(build_platforms_router(sandbox))  # Final mission fm-5-connectors: /sandbox/v1/platforms
    from brain_nexus.sandbox.multiclient_router import build_multiclient_routers  # Mission 37 (PROPOSED)
    for _r in build_multiclient_routers(sandbox):  # /sandbox/v1/{platform,clients,accounts,automations}
        app.include_router(_r)
    from brain_nexus.sandbox.properties_router import build_properties_router  # Mission 45: T16, T17, T42
    app.include_router(build_properties_router(sandbox))  # …/clients/{id}/launch, properties, team access, export
    from brain_nexus.sandbox.automation_router import build_automation_router  # Mission 38 lane A (PROPOSED)
    app.include_router(build_automation_router(sandbox))  # scheduler state/fires/trigger/reconcile, run detail
    from brain_nexus.sandbox.executions_router import build_executions_router  # Mission 43 (operator-approved)
    app.include_router(build_executions_router(sandbox))  # /sandbox/v1/executions: history + visual graphs (read-only)
    from brain_nexus.memory.knowledge_router import build_knowledge_router  # Mission 37: client knowledge base
    app.include_router(build_knowledge_router(sandbox))
    from brain_nexus.sandbox.webhooks_router import build_webhooks_router  # home lane B: signed provider webhooks
    app.include_router(build_webhooks_router(sandbox))  # home lane B: /sandbox/v1/webhooks (HMAC, durable dedup)
    from brain_nexus.sandbox.conversions_router import build_conversions_router  # Mission 45
    from brain_nexus.sandbox.growth_router import build_growth_router  # Mission 45
    app.include_router(build_growth_router(sandbox))  # /sandbox/v1/next-steps
    app.include_router(build_conversions_router(sandbox))  # /sandbox/v1/conversions + …/webhooks/conversions (HMAC)
    from brain_nexus.sandbox.publishing_router import build_publishing_routers  # Mission 39 lane YT
    for _r in build_publishing_routers(sandbox):  # /sandbox/v1/publishing (engine) + /sandbox/v1/youtube
        app.include_router(_r)
    from brain_nexus.sandbox.after_restore_router import build_after_restore_router
    from brain_nexus.sandbox.guardian_ops_router import build_guardian_ops_router  # Mission 45 (T09, T20 to T28)
    app.include_router(build_after_restore_router(sandbox))  # /sandbox/v1/after-restore: what a person compares after a restore
    app.include_router(build_guardian_ops_router(sandbox))  # /sandbox/v1/guardian: measured, stored, enforced
    from brain_nexus.sandbox.release_router import build_release_router  # Mission 45: named people, checks, one trial
    app.include_router(build_release_router(sandbox))
    from brain_nexus.sandbox.ai_governance_router import build_ai_governance_router  # Mission 47: PROPOSED ADR-0080

    app.include_router(build_ai_governance_router(sandbox))  # AI review of pieces, content rules, evidence of a release
    from brain_nexus.sandbox.release_center_router import build_release_center_router  # Mission 47 (PROPOSED ADR-0082)
    app.include_router(build_release_center_router(sandbox))  # /sandbox/v1/release-center: one confirmation, the server does the rest
    from brain_nexus.sandbox.whatsapp_router import build_whatsapp_router  # Mission 39 lane WA (EXPERIMENTAL)
    app.include_router(build_whatsapp_router(sandbox))  # /sandbox/v1/whatsapp (manual default + gateway bridge)
    from brain_nexus.sandbox.live_router import build_live_router  # Mission 45: an open page hears that something changed
    app.include_router(build_live_router(sandbox))
    from brain_nexus.core.commercial.payments import Payments  # Mission 45 (T29 to T43): commercially switched off
    from brain_nexus.sandbox.commercial_router import build_commercial_router
    from brain_nexus.sandbox.my_plan_router import build_my_plan_router
    _payments = Payments(sandbox.db, sandbox.settings)  # the stand-in gateway: no money moves
    app.include_router(build_commercial_router(sandbox, _payments))  # /sandbox/v1/platform/commercial
    app.include_router(build_my_plan_router(sandbox, _payments))  # /sandbox/v1/{my-plan,my-data,payments/webhook,sign-up}
    from brain_nexus.sandbox.client_interface_router import build_client_interface_router  # T43, V4C24: switched off by default
    app.include_router(build_client_interface_router(sandbox))  # …/my-data/keys and /interface/v1 for a client's other systems

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok", "prototype": True, "live_side_effects": False}

    # Orchestrator probes (container HEALTHCHECK, reverse proxy, watchdog). Not part of the API contract.
    @app.get("/livez", include_in_schema=False)
    def livez() -> dict:
        """Liveness: the process serves requests. Never touches dependencies (a DB outage must not restart it)."""
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz() -> JSONResponse:
        """Readiness: configuration validated at startup, database reachable, Temporal reachable. Names only."""
        h = sandbox.system_health(workers=False)
        tables = "not checked"
        if h["database"] == "ok":  # Mission 48 (R3.13): after half an update the tables belong to another version
            try:
                tables = "ok" if tables_version.problem(db) is None else "another version"
            except Exception:  # noqa: BLE001 - readiness reports, it never raises
                tables = "unavailable"
        ready = h["database"] == "ok" and h["temporal"] == "ok" and tables == "ok"
        body = {"status": "ready" if ready else "not_ready", "environment": settings.env,
                "database": h["database"], "tables": tables, "temporal": h["temporal"], "objectstore": h["objectstore"]}
        return JSONResponse(status_code=200 if ready else 503, content=body)

    @app.post("/v501/tasks", response_model=Ack, status_code=202)
    def submit_task(envelope: K01Envelope, authorization: str | None = Header(default=None)):
        trace = envelope.trace_id
        try:
            p = authn.authenticate(authorization)
            _rl.note_authenticated()  # Mission 40 recovery: verified credential (rate-limit bucket of its own)
            scope = authorize_scope(p, envelope.scope_claim())
        except AuthError as e:
            return _err(e.code, e.message, trace)
        if envelope.actor_id != p.actor_id:
            return _err(ErrorCode.ACTOR_MISMATCH, "actor_id must equal the authenticated actor", trace)
        if envelope.event_type != "task.submitted":
            return _err(ErrorCode.VALIDATION_FAILED, "event_type must be task.submitted", trace)
        req_hash = hashlib.sha256(
            envelope.model_dump_json(exclude={"received_at", "trace_id"}).encode()
        ).hexdigest()
        with db.scoped(scope.tenant_id, scope.brand_id) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('task:' || :t || ':' || :k))"),
                         {"t": scope.tenant_id, "k": envelope.idempotency_key})
            prior = conn.execute(
                text("SELECT request_sha256, result_ref FROM idempotency_keys"
                     " WHERE tenant_id=:t AND operation='submit_task' AND idempotency_key=:k"),
                {"t": scope.tenant_id, "k": envelope.idempotency_key},
            ).first()
            if prior is not None:
                if prior[0] != req_hash:
                    return _err(ErrorCode.IDEMPOTENCY_CONFLICT,
                                "idempotency key reused with a different request", trace)
                ack = Ack(record_id=prior[1], status=AckStatus.duplicate, trace_id=trace)
                return JSONResponse(status_code=200, content=ack.model_dump(mode="json"))
            task_id = uuid.uuid4()  # opaque server task id; never an authorization token
            conn.execute(
                text(
                    "INSERT INTO tasks (task_id, tenant_id, brand_id, property_id, client_task_id, event_id,"
                    " event_type, correlation_id, actor_id, idempotency_key, payload_ref, status)"
                    " VALUES (:id, :t, :b, :p, :ct, :e, :et, :c, :a, :k, :pr, 'accepted')"
                ),
                {"id": task_id, "t": scope.tenant_id, "b": scope.brand_id, "p": scope.property_id,
                 "ct": envelope.task_id, "e": envelope.event_id, "et": envelope.event_type,
                 "c": envelope.correlation_id, "a": p.actor_id, "k": envelope.idempotency_key,
                 "pr": envelope.payload_ref},
            )
            conn.execute(
                text("INSERT INTO idempotency_keys (tenant_id, operation, idempotency_key, request_sha256,"
                     " result_ref) VALUES (:t, 'submit_task', :k, :h, :r)"),
                {"t": scope.tenant_id, "k": envelope.idempotency_key, "h": req_hash, "r": str(task_id)},
            )
            audit.append(conn, settings.audit_hmac_key, settings.audit_key_id,
                         envelope.model_copy(update={"status": EventStatus.accepted}),
                         {"server_task_id": str(task_id)})
        return Ack(record_id=str(task_id), status=AckStatus.accepted, trace_id=trace)

    return app

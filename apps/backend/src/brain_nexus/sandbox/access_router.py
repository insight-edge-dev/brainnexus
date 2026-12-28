"""Mission 39 lane H: client onboarding (invitations, member lifecycle) and independent approvals API
(sandbox, pre-T00; PROPOSED beyond RC4; docs/sandbox/ONBOARDING_AND_APPROVALS.md). Mounted by
``sandbox.multiclient_router.build_multiclient_routers``.

| Route | Who |
|---|---|
| ``POST /sandbox/v1/clients/{tenant_id}/invitations`` | human tenant-wide ``tenant_admin`` / platform admin |
| ``GET  /sandbox/v1/clients/{tenant_id}/invitations[?status=]`` | same |
| ``POST /sandbox/v1/clients/{tenant_id}/invitations/{invitation_id}/revoke`` | same (``expected_version``) |
| ``POST /sandbox/v1/clients/{tenant_id}/team/{actor_id}/lifecycle`` | same (``expected_version``) |
| ``GET  /sandbox/v1/clients/{tenant_id}/team/{actor_id}/events`` | same |
| ``POST /sandbox/v1/invitations/accept/start`` | anyone (starts an IdP login; no account needed) |
| ``POST /sandbox/v1/invitations/accept/complete`` | the invitee, with the IdP code + the invitation token |
| ``GET  /sandbox/v1/approvals/{approval_id}/signoffs`` | internal principals in scope |
| ``POST /sandbox/v1/approvals/{approval_id}/revision`` | ``brand_editor`` / ``publisher`` / ``tenant_admin`` (Idempotency-Key) |
| ``POST /sandbox/v1/approvals/{approval_id}/financial-review`` | a person of the team who makes or approves content (Idempotency-Key) |
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Cookie, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core import approval_decision as AD
from brain_nexus.core.authz import AuthError
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import Scope, format_utc
from brain_nexus.core.invitations import InvitationStore, normalize_email
from brain_nexus.core.sessions import SESSION_COOKIE
from brain_nexus.core.team import TeamStore
from brain_nexus.sandbox.people_sign_in import NO_STORE, SignInResult, accounts_of, build_sign_in_router, follow, managed
from brain_nexus.sandbox.service import SandboxError

ActorId = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]{1,128}$")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class InvitationIn(_In):
    actor_id: str = ActorId
    display_name: str = Field(min_length=1, max_length=200)
    roles: list[str] = Field(min_length=1, max_length=8)
    brand_id: str | None = Field(default=None, max_length=128)
    account_ids: list[str] | None = Field(default=None, min_length=1, max_length=50)
    email: str | None = Field(default=None, min_length=3, max_length=254)
    subject: str | None = Field(default=None, min_length=1, max_length=255)
    expires_in_hours: int | None = Field(default=None, ge=1, le=720)
    # Mission 45: the person starts with no brand; an administrator then chooses brands and properties
    choose_access: bool = False
    # Mission 47: without an e-mail service the one who invites says that the address was checked with the person
    address_checked: bool = False


class InvitationOut(_Out):
    invitation_id: str
    tenant_id: str
    actor_id: str
    display_name: str
    roles: list[str]
    kind: Literal["internal", "client"]
    brand_id: str | None
    account_ids: list[str] | None
    email_normalized: str | None
    subject_binding: str | None
    status: Literal["pending", "accepted", "revoked", "expired", "locked"]
    expires_at: str
    failed_attempts: int
    created_by: str
    created_at: str
    version: int
    sign_in: SignInResult | None = Field(default=None, description="what happened at the sign-in service, after a change")


class InvitationCreated(InvitationOut):
    # Returned exactly once (the creating response); only its SHA-256 digest is stored. Mission 39 lane J: an
    # Idempotency-Key replay returns the stored invitation with ``token: null`` and ``replayed: true``.
    token: str | None
    replayed: bool = False


class InvitationList(_Out):
    items: list[InvitationOut]
    total: int


class RevokeIn(_In):
    expected_version: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=500)


class LifecycleIn(_In):
    to: Literal["active", "suspended", "removed"]
    expected_version: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=500)


class AcceptStartIn(_In):
    tenant_id: str = Field(min_length=1, max_length=128)
    redirect_uri: str = Field(min_length=1, max_length=2048)


class AcceptCompleteIn(_In):
    tenant_id: str = Field(min_length=1, max_length=128)
    token: str = Field(min_length=1, max_length=200)
    state: str = Field(min_length=1, max_length=512)
    code: str = Field(min_length=1, max_length=2048)
    redirect_uri: str = Field(min_length=1, max_length=2048)


class RevisionIn(_In):
    asset_hash: str = Field(min_length=1, max_length=128)
    expected_content_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)


# ---- Mission 39 lane J: typed responses (were untyped ``{}`` in the contract) ---------------------------------
class MemberEffects(_Out):
    revoked_sessions: int
    revoked_memberships: int
    revoked_invitations: int


class MemberLifecycleOut(_Out):
    actor_id: str
    display_name: str
    roles: list[str]
    brand_id: str | None
    account_ids: list[str] | None = None
    status: Literal["invited", "active", "suspended", "removed", "disabled"]
    status_reason: str | None = None
    version: int
    created_at: str
    updated_at: str
    effects: MemberEffects
    sign_in: SignInResult | None = None


class MemberEventOut(_Out):
    event_id: str | int
    actor_id: str
    from_status: str | None
    to_status: str
    member_version: int
    changed_by: str
    reason: str | None
    detail: dict[str, Any] | None
    created_at: str


class MemberEventList(_Out):
    items: list[MemberEventOut]
    total: int


class SignoffEntry(_Out):
    signoff_id: str
    approver_id: str
    capacity: Literal["content", "financial"]
    decision: Literal["approve", "reject"]
    content_version: int
    asset_hash: str
    human: bool
    signed_at: str  # ms-Z UTC (core.contracts.format_utc)
    expires_at: str  # ms-Z UTC


class RequirementSigner(_Out):
    approver_id: str
    capacity: str
    signed_at: str | None


class SignoffRequirement(_Out):
    policy: str
    policy_source: str
    min_signers: int
    financial_review_required: bool
    human_required: bool
    regulated_content: bool
    client_regulated: bool
    run_min_approvers: int | None
    collected: int
    financial_collected: bool
    signers: list[RequirementSigner]
    satisfied: bool
    missing: list[str]
    legacy_single_record: bool
    publication_missing: list[str] = Field(description="who else has to sign before it can be approved for publication or released")


class PublishAuthorizationView(_Out):
    authorized: bool
    reason: str | None


class SignoffsOut(_Out):
    approval_id: str
    decision: str
    content_version: int
    asset_hash: str | None
    requirement: SignoffRequirement
    history: list[SignoffEntry]
    publish_authorization: PublishAuthorizationView
    not_yours: str | None = Field(description="why somebody limited to one property may not change it; empty: it is theirs, or they are not limited")
    synthetic: Literal[True]


class RevisionOut(_Out):
    approval_id: str
    content_version: int
    asset_hash: str
    decision: Literal["PENDING"]
    previous_decision: str
    voided_signoffs: int
    previous_content_version: int
    synthetic: Literal[True]


class FinancialReviewIn(_In):
    expected_content_version: int = Field(ge=1)
    reason: str = Field(min_length=5, max_length=400)


class FinancialReviewOut(_Out):
    approval_id: str
    decision: Literal["PENDING"]
    previous_decision: Literal["GO"]
    content_version: int
    signatures_kept: bool = Field(description="signatures for a publication still count; those of a rehearsal ended")
    synthetic: Literal[True]


class AcceptStartOut(_Out):
    authorization_url: str
    state: str
    expires_in_s: int


def build_access_routers(svc: Any) -> list[APIRouter]:
    invites = InvitationStore(svc.db, svc.settings)
    team = TeamStore(svc.db, svc.settings)

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    cl = APIRouter(prefix="/sandbox/v1/clients", tags=["client-onboarding"])

    @cl.post("/{tenant_id}/invitations", status_code=201, response_model=InvitationCreated)
    def create_invitation(tenant_id: str, body: InvitationIn, request: Request,
                          authorization: str | None = Header(default=None)):
        # Mission 39 lane J: optional Idempotency-Key (8..200). Same key + same request -> the stored invitation,
        # 200, WITHOUT the token (it is never re-revealed); same key + different request -> 409.
        raw = request.headers.get("Idempotency-Key")
        key = raw.strip() if raw is not None else None
        if key is not None and not 8 <= len(key) <= 200:
            raise SandboxError(400, "IDEMPOTENCY_KEY_INVALID", "Idempotency-Key must be 8-200 characters")
        p, data = svc.principal(authorization), body.model_dump()
        checked = data.pop("address_checked")
        out, acc = None, managed(svc, authorization)
        if acc:  # Mission 47: the account at the sign-in service is made in the same step
            out = call(invites.replay, p, tenant_id, data, key)
            if out is None:
                tid = call(invites.may_invite, p, tenant_id, data)
                call(acc.before_inviting, p, tid, email=call(normalize_email, data["email"]), roles=data["roles"], address_checked=checked)
        if out is None:
            out = call(invites.create, p, tenant_id, data, idempotency_key=key)
            if acc and not out["replayed"]:
                out["sign_in"] = acc.follow(p, out["tenant_id"], out["actor_id"], first=True, address_checked=checked)
        out.setdefault("sign_in", None)
        return JSONResponse(status_code=200 if out.get("replayed") else 201, content=out, headers=NO_STORE)

    @cl.get("/{tenant_id}/invitations", response_model=InvitationList)
    def list_invitations(tenant_id: str, status: str | None = None,
                         authorization: str | None = Header(default=None)):
        return call(invites.list, svc.principal(authorization), tenant_id, status=status)

    @cl.post("/{tenant_id}/invitations/{invitation_id}/revoke", response_model=InvitationOut)
    def revoke_invitation(tenant_id: str, invitation_id: str, body: RevokeIn,
                          authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        managed(svc, authorization)
        out = call(invites.revoke, p, tenant_id, invitation_id, body.expected_version, body.reason)
        return {**out, "sign_in": follow(svc, p, tenant_id, out["actor_id"])}

    @cl.post("/{tenant_id}/team/{actor_id}/lifecycle", response_model=MemberLifecycleOut)
    def member_lifecycle(tenant_id: str, actor_id: str, body: LifecycleIn,
                         authorization: str | None = Header(default=None)):
        p, acc = svc.principal(authorization), managed(svc, authorization)
        if acc and body.to == "active":
            call(acc.may_give, p)
        out = call(team.transition, p, tenant_id, actor_id, body.to, body.expected_version, body.reason)  # here first, at once
        return {**out, "sign_in": follow(svc, p, tenant_id, actor_id)}

    @cl.get("/{tenant_id}/team/{actor_id}/events", response_model=MemberEventList)
    def member_events(tenant_id: str, actor_id: str, authorization: str | None = Header(default=None)):
        return call(team.events, svc.principal(authorization), tenant_id, actor_id)

    # ---- invitation acceptance (the invitee has no membership yet) ---------------------------------------------
    inv = APIRouter(prefix="/sandbox/v1/invitations", tags=["client-onboarding"])

    def _runtime() -> Any:
        rt = getattr(svc, "auth_runtime", None)
        if rt is None or rt.authenticator is None:
            raise SandboxError(503, "IDP_DECISION_PENDING", "no identity provider is configured")
        return rt

    @inv.post("/accept/start", response_model=AcceptStartOut)
    def accept_start(body: AcceptStartIn):
        rt = _runtime()
        call(invites.record_start, body.tenant_id)  # Mission 39 lane J: client-wide attempt limit (429)
        try:
            start = rt.authenticator.begin_login(body.redirect_uri, Scope(tenant_id=body.tenant_id, brand_id=None,
                                                                          property_id=None))
        except AuthError as e:
            raise SandboxError(400 if e.code.value == "VALIDATION_FAILED" else 401, getattr(e, "reason", e.code.value),
                               e.message) from None
        return {"authorization_url": start.authorization_url, "state": start.state,
                "expires_in_s": int(start.expires_at - rt.authenticator.clock())}

    @inv.post("/accept/complete")
    def accept_complete(body: AcceptCompleteIn, request: Request,
                        bn_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
        from brain_nexus.core.oidc import resolve_claims

        rt = _runtime()
        if request.headers.get("origin") not in rt.origins:
            raise SandboxError(403, "CSRF_ORIGIN_DENIED", "request origin is not allowed")
        auth = rt.authenticator
        try:
            claims, requested = auth.complete_identity(state=body.state, code=body.code,
                                                       redirect_uri=body.redirect_uri)
        except AuthError as e:
            raise SandboxError(401, getattr(e, "reason", e.code.value), e.message) from None
        if requested.tenant_id != body.tenant_id:
            raise SandboxError(400, "VALIDATION_FAILED", "the login was started for another client")
        acc = call(invites.accept, tenant_id=body.tenant_id, token=body.token, claims=claims,
                   issuer=auth.config.issuer, idp_roles=auth.config.role_mapping.roles_for(claims))
        try:  # the new membership now resolves exactly like a normal login (roles = IdP AND membership; MFA)
            res = resolve_claims(claims, issuer=auth.config.issuer, mapping=auth.config.role_mapping,
                                 memberships=rt.memberships, requested=Scope(tenant_id=acc.tenant_id,
                                                                             brand_id=acc.brand_id, property_id=None),
                                 mfa=auth.config.mfa)
        except AuthError as e:
            raise SandboxError(403, getattr(e, "reason", e.code.value),
                               "invitation accepted; sign-in refused: " + e.message) from None
        rt.sessions.revoke(bn_session)  # never reuse a pre-login session (fixation)
        m = res.membership
        token, rec = rt.sessions.create(res.principal, auth_method="oidc", issuer=auth.config.issuer,
                                        subject=claims.get("sub"), acr=res.acr, amr=res.amr, mfa=res.mfa,
                                        user_id=m.user_id, membership_id=m.membership_id)
        view = rec.public_view(rt.sessions.clock())
        resp = JSONResponse(content={"invitation_id": acc.invitation_id, "membership_id": acc.membership_id,
                                     "session": view})
        resp.set_cookie(SESSION_COOKIE, token, max_age=rt.sessions.absolute_timeout_s, path="/", secure=True,
                        httponly=True, samesite="lax")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # ---- independent approvals ---------------------------------------------------------------------------------
    ap = APIRouter(prefix="/sandbox/v1/approvals", tags=["approvals"])

    def _approval(conn: Any, p: Any, approval_id: str, *, lock: bool = False) -> dict[str, Any]:
        row = AD.load(conn, approval_id, lock=lock)
        if row is None:
            raise SandboxError(404, "NOT_FOUND", "approval not found")
        svc._require_scope(p, row["tenant_id"], row["brand_id"], row["property_id"])
        return row

    @ap.get("/{approval_id}/signoffs", response_model=SignoffsOut)
    def signoffs(approval_id: str, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        with svc.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            row = _approval(conn, p, approval_id)
            st = AD.state(conn, row, regulated_slugs=svc.settings.regulated_properties)
            history = [{"signoff_id": str(s["signoff_id"]), "approver_id": s["approver_actor_id"],
                        "capacity": s["capacity"], "decision": s["decision"], "content_version": s["content_version"],
                        "asset_hash": s["asset_sha256"], "human": s["approver_human"],
                        "signed_at": format_utc(s["created_at"]),  # Mission 39 lane J: repo ms-Z UTC format
                        "expires_at": format_utc(s["expires_at"])}
                       for s in AD._signoffs(conn, row)]
            auth = AD.publish_authorization(conn, row, row.get("asset_sha256"),
                                            regulated_slugs=svc.settings.regulated_properties)
            other = AD.of_others(conn, p, row["tenant_id"], [row["approval_id"]])
        return {"approval_id": approval_id, "decision": row["decision"],
                "content_version": int(row.get("content_version") or 1), "asset_hash": row["asset_sha256"],
                "requirement": st.view(), "history": history,
                "publish_authorization": {"authorized": auth is None, "reason": auth},
                "not_yours": AD.OTHER_PROPERTY[1] if other else None, "synthetic": True}

    @ap.post("/{approval_id}/revision", response_model=RevisionOut)
    def revision(approval_id: str, body: RevisionIn, request: Request,
                 authorization: str | None = Header(default=None)):
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip() or len(key) > 200:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        p = svc.principal(authorization)
        import hashlib
        import json

        body_hash = hashlib.sha256(json.dumps(body.model_dump(), sort_keys=True).encode()).hexdigest()
        lock = svc.state.key_lock(p.scope.tenant_id, "approval_revision", key.strip())
        with lock:
            prior = svc._check_idem(p, "approval_revision", key.strip(), body_hash)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            try:
                with svc.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
                    row = _approval(conn, p, approval_id, lock=True)
                    out = AD.revise_content(conn, p, row, new_hash=body.asset_hash,
                                            expected_version=body.expected_content_version, reason=body.reason)
                    from brain_nexus.core import audit
                    from brain_nexus.core.contracts import EventStatus

                    env = audit.audit_envelope(
                        tenant_id=row["tenant_id"], brand_id=row["brand_id"], property_id=row["property_id"],
                        actor_id=p.actor_id, event_type="approval.content_revised", task_id=approval_id,
                        correlation_id=f"approval-revision:{approval_id}",
                        idempotency_key=f"approval-revision:{approval_id}:{key.strip()}",
                        payload_ref=f"approval:{approval_id}", status=EventStatus.accepted)
                    audit.append(conn, svc.settings.audit_hmac_key, svc.settings.audit_key_id, env,
                                 {**out, "reason": body.reason[:500], "synthetic": True})
            except AD.DecisionRefused as e:
                raise SandboxError(e.status, e.code, e.message, details=e.details) from None
            out = {**out, "synthetic": True}
            svc._save_idem(p, "approval_revision", key.strip(), body_hash, 200, out)
            return JSONResponse(status_code=200, content=out)

    @ap.post("/{approval_id}/financial-review", response_model=FinancialReviewOut)
    def financial_review(approval_id: str, body: FinancialReviewIn, request: Request, authorization: str | None = Header(default=None)):
        """Open an approved piece again because the financial review of its regulated content is missing. Approves nothing."""
        from brain_nexus.core import audit
        from brain_nexus.core.contracts import EventStatus
        from brain_nexus.sandbox.passport_router import posted

        p = svc.principal(authorization)

        def ask() -> dict[str, Any]:
            try:
                with svc.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
                    row = _approval(conn, p, approval_id, lock=True)
                    out = AD.ask_financial(conn, p, row, expected_version=body.expected_content_version, reason=body.reason,
                                           regulated_slugs=svc.settings.regulated_properties)
                    env = audit.audit_envelope(
                        tenant_id=row["tenant_id"], brand_id=row["brand_id"], property_id=row["property_id"], actor_id=p.actor_id,
                        event_type="approval.financial_review_asked", task_id=approval_id,
                        correlation_id=f"approval-financial:{approval_id}",
                        idempotency_key=f"approval-financial:{approval_id}:{request.headers['Idempotency-Key'].strip()}",
                        payload_ref=f"approval:{approval_id}", status=EventStatus.accepted)
                    audit.append(conn, svc.settings.audit_hmac_key, svc.settings.audit_key_id, env, {**out, "reason": body.reason, "synthetic": True})
            except AD.DecisionRefused as e:
                raise SandboxError(e.status, e.code, e.message, details=e.details) from None
            return {**out, "synthetic": True}

        return posted(svc, p, request, body, FinancialReviewOut, ask)

    return [cl, inv, ap, build_sign_in_router(svc)]


__all__ = ["build_access_routers"]

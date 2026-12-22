"""Worker-side ``automation_runner`` identity for scheduled runs (Mission 38 lane A; sandbox, pre-T00; PROPOSED).

A run fired by a Temporal Schedule has no HTTP caller, yet the production-run pipeline executes every stage through
the application's own endpoints **with the caller's credentials** (``production_b9c_dispatch``): each stage re-checks
authentication, role, tenant/brand scope, idempotency and gates. The scheduler therefore needs a principal that those
endpoints accept, without minting anything a network client could ever present.

Design (deterministic; never an LLM):

* ``runner_principal(tenant_id, brand_id, schedule_id)`` builds a **non-human** principal fixed to exactly the
  schedule's tenant and brand (``Scope(tenant, brand)``; no property, no tenant-wide scope), with the brand runner
  role set ``RUNNER_ROLES`` (the same roles the Mission 37 brand runner workload identity holds; never ``tenant_admin``,
  ``platform_admin``, an approver or a client role). The caller (``AutomationStore.fire``) derives tenant and brand
  from the schedule row read **under that tenant's forced RLS**, so a schedule id from another client resolves to
  nothing and no principal is built.
* ``runner_session(principal)`` is a context manager that holds the principal in a process-local ``ContextVar``
  together with a fresh 256-bit random credential, and yields the ``Authorization`` header value carrying it.
  ``workload_principal(authorization)`` (called first by ``SandboxService.principal``) returns the principal only when
  **both** hold: the call runs inside that context (the ``ContextVar`` is set for this logical call chain) **and** the
  presented credential matches (constant-time). On exit the session is revoked, so copies of the context that
  outlive it (a stray thread or task) are refused too; a session also expires after ``max_age_s``.

Why this is not an HTTP-reachable bypass: an HTTP request served by uvicorn starts in a fresh context in which the
``ContextVar`` is unset, so ``workload_principal`` returns ``None`` whatever the request carries, and the normal
session/dev-token path decides (in staging/production a bearer token is still refused). The credential exists only
in this process's memory for the duration of one execution, is never logged, stored, returned or sent over a network
(the in-process ASGI dispatcher calls the app object directly), and does not exist at all outside a worker activity.
"""

from __future__ import annotations

import contextvars
import hmac
import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from brain_nexus.core.authz import Principal, Scope

RUNNER_ROLE = "automation_runner"
# Brand runner roles: what the production stages need to plan, draft and prepare (held) content inside one brand.
# Deliberately excluded: tenant_admin, platform_admin, sandbox_approver / any approver, billing roles, client roles.
RUNNER_ROLES = frozenset({RUNNER_ROLE, "brand_editor", "publisher"})
FORBIDDEN_ROLES = frozenset({"tenant_admin", "platform_admin", "sandbox_approver", "billing_approver",
                             "account_owner", "client_viewer", "financial_reviewer"})
PREFIX = "bnwl."  # marks a workload credential (only ever valid inside its own runner_session)


class RunnerIdentityError(ValueError):
    pass


@dataclass
class _Session:
    digest: bytes
    principal: Principal
    expires_at: float
    revoked: bool = field(default=False)


_SESSION: contextvars.ContextVar[_Session | None] = contextvars.ContextVar("bn_automation_runner", default=None)


def runner_actor_id(brand_id: str) -> str:
    return f"automation-runner:{brand_id}"


def runner_principal(tenant_id: str, brand_id: str, schedule_id: str) -> Principal:
    """The deterministic non-human runner principal for one schedule's brand. Scope is exactly (tenant, brand)."""
    if not tenant_id or not brand_id or not schedule_id:
        raise RunnerIdentityError("tenant_id, brand_id and schedule_id are required")
    p = Principal(actor_id=runner_actor_id(brand_id), roles=RUNNER_ROLES,
                  scope=Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=None), human=False)
    assert not p.roles & FORBIDDEN_ROLES  # invariant: never widened
    return p


def _digest(credential: str) -> bytes:
    import hashlib

    return hashlib.sha256(credential.encode("utf-8")).digest()


@contextmanager
def runner_session(principal: Principal, *, max_age_s: float = 3600.0) -> Iterator[str]:
    """Yield the ``Authorization`` header value for ``principal``, valid only inside this context."""
    if principal.human or RUNNER_ROLE not in principal.roles or principal.roles & FORBIDDEN_ROLES:
        raise RunnerIdentityError("only a non-human automation_runner principal can hold a runner session")
    if principal.scope.brand_id is None:
        raise RunnerIdentityError("a runner session is brand-scoped")
    if _SESSION.get() is not None:
        raise RunnerIdentityError("runner sessions do not nest")
    credential = PREFIX + secrets.token_urlsafe(32)
    sess = _Session(digest=_digest(credential), principal=principal, expires_at=time.monotonic() + max_age_s)
    tok = _SESSION.set(sess)
    try:
        yield f"Bearer {credential}"
    finally:
        sess.revoked = True
        _SESSION.reset(tok)


def workload_principal(authorization: str | None) -> Principal | None:
    """The runner principal when called inside its own ``runner_session`` with its credential; otherwise ``None``.

    Never raises: anything that is not exactly a live in-context session falls through to normal authentication."""
    sess = _SESSION.get()
    if sess is None or not authorization or sess.revoked or time.monotonic() > sess.expires_at:
        return None
    scheme, _, cred = authorization.partition(" ")
    if scheme.lower() != "bearer" or not cred.startswith(PREFIX):
        return None
    if not hmac.compare_digest(_digest(cred), sess.digest):
        return None
    return sess.principal


def in_runner_session() -> bool:
    s = _SESSION.get()
    return s is not None and not s.revoked


__all__ = ["RUNNER_ROLE", "RUNNER_ROLES", "RunnerIdentityError", "in_runner_session", "runner_actor_id",
           "runner_principal", "runner_session", "workload_principal"]

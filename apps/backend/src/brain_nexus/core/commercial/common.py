"""Money, names and scopes shared by the commercial functions. Money is a whole number of the smallest unit, never a float:

``micro``       millionths of a supplier's currency (one microcredit of the provider gateway = one millionth of a US dollar)
``micropaisa``  millionths of a paisa (contract K19), for rates and costs in rupees
``paisa``       what a client's document states
``microcredits`` millionths of a credit
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import audit
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import CLIENT_ADMIN_ROLE, ClientError, claim, is_platform_admin, operator_tenant
from brain_nexus.core.contracts import EventStatus

GATEWAY_CURRENCY = "USD"
MICRO = 1_000_000
MICROPAISA_PER_INR = 100 * MICRO
# the five ways the application makes a piece, in the words of the pages
PIPELINES = {"whatsapp": "WhatsApp message", "static": "Picture", "carousel": "Carousel", "shorts": "Short video",
             "longform": "Long video"}
# work outside a finished piece, each with its own unit (T34); an entry of the credit price may leave them out: then nobody can order it.
# An article (C065) is a piece whose price may be left out in the same way: prices from before it stay complete
ARTICLE = {"article": "Article"}
WORK_UNITS = {**ARTICLE, "picture": "Single picture", "picture_large": "Single large picture (over 2 megapixels)", "voice_text": "Voice, 1,000 characters",
              "presenter_second": "Presenter, one second", "clip_second": "Generated scene, one second", "film_minute": "Film from a media job, one minute",
              "media_job": "Other media job"}
EXTRA = "extra_percent"  # how much more than its own credits a piece may use for extra work, in percent
WORK_UNITS_AND_EXTRA = {**WORK_UNITS, EXTRA: "Extra work for a piece, percent of its credits"}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def half_up(v: Decimal) -> int:
    return int(v.to_integral_value(rounding=ROUND_HALF_UP))


def to_micropaisa(amount_micro: int | None, rate: Any) -> int | None:
    """``rate``: rupees for one unit of the currency. A missing amount or rate stays missing."""
    if amount_micro is None or rate is None:
        return None
    return half_up(Decimal(amount_micro) * Decimal(str(rate)) * 100)


def paisa_from_micropaisa(v: int) -> int:
    return half_up(Decimal(v) / MICRO)


@contextmanager
def as_operator(conn: Connection) -> Iterator[None]:
    """Read or write operator records inside a client's transaction. The scope of before comes back afterwards; after an
    error the transaction is dead anyway."""
    was = conn.execute(text("SELECT coalesce(current_setting('app.tenant_id', true), ''), coalesce(current_setting("
                            "'app.brand_id', true), ''), coalesce(current_setting('app.platform_admin', true), '')")).one()
    claim(conn, operator_tenant(), platform=True)
    yield
    conn.execute(text("SELECT set_config('app.tenant_id', :t, true), set_config('app.brand_id', :b, true),"
                      " set_config('app.platform_admin', :p, true)"), {"t": was[0], "b": was[1], "p": was[2]})


def audit_row(conn: Connection, settings: Any, tenant: str, actor: str, event: str, ref: str, detail: dict[str, Any],
              brand: str | None = None) -> None:
    import uuid

    env = audit.audit_envelope(tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=event,
                               task_id=ref, correlation_id=ref, idempotency_key=f"{ref}:{event}:{uuid.uuid4()}",
                               payload_ref=f"commercial:{ref}", status=EventStatus.accepted)
    audit.append(conn, settings.audit_hmac_key, settings.audit_key_id, env, detail)


def audit_both(conn: Connection, settings: Any, tenant: str, actor: str, event: str, ref: str, detail: dict[str, Any]) -> None:
    """The client's chain and the operator's, in one transaction (the transaction is scoped to the client)."""
    audit_row(conn, settings, tenant, actor, event, ref, detail)
    if tenant != operator_tenant():
        with as_operator(conn):
            audit_row(conn, settings, operator_tenant(), actor, event, ref, {**detail, "client": tenant})


def client_of(p: Principal) -> str:
    """The client whose own plan and credits this person may read: any person of the client, never the operator's staff here."""
    if is_platform_admin(p) or p.scope.tenant_id == operator_tenant():
        raise ClientError(403, "CLIENT_ONLY", "this page belongs to a client; open the client under Clients instead")
    return p.scope.tenant_id


def sees_documents(p: Principal) -> bool:
    """Invoices and the subscription belong to the whole client: its own administrator, never a person of one brand."""
    return p.human and p.scope.brand_id is None and CLIENT_ADMIN_ROLE in p.roles and not is_client(p)


def words(value: str | None, name: str, low: int = 3, high: int = 500) -> str:
    v = " ".join((value or "").split())
    if not low <= len(v) <= high:
        raise ClientError(422, "VALIDATION_FAILED", f"{name}: {low} to {high} characters are needed")
    return v


def known_client(conn: Connection, tenant: str) -> str:
    """Its status. The transaction is scoped to it."""
    st = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tenant}).scalar()
    if st is None or tenant == operator_tenant():
        raise ClientError(404, "NOT_FOUND", "client not found")
    return str(st)

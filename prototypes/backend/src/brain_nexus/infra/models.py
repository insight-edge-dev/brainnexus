"""SQLAlchemy 2 models (PROTOTYPE). DDL incl. RLS lives in migrations/versions/0001_initial.py."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

EMBEDDING_DIM = 8  # prototype dimension


class Vector(UserDefinedType):
    """Minimal pgvector column type (text literal I/O; no extra dependency)."""

    cache_ok = True

    def __init__(self, dim: int):
        self.dim = dim

    def get_col_spec(self, **kw):
        return f"vector({self.dim})"

    def bind_processor(self, dialect):
        def process(value):
            if value is None:
                return None
            return "[" + ",".join(repr(float(x)) for x in value) + "]"

        return process

    def result_processor(self, dialect, coltype):
        def process(value):
            if value is None:
                return None
            return [float(x) for x in value.strip("[]").split(",")]

        return process


class Base(DeclarativeBase):
    pass


class Tenant(Base):
    __tablename__ = "tenants"
    tenant_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)


class Brand(Base):
    __tablename__ = "brands"
    brand_id: Mapped[str] = mapped_column(String, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.tenant_id"))
    name: Mapped[str] = mapped_column(String)


class Property(Base):
    __tablename__ = "properties"
    property_id: Mapped[str] = mapped_column(String, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.tenant_id"))
    brand_id: Mapped[str] = mapped_column(ForeignKey("brands.brand_id"))
    slug: Mapped[str] = mapped_column(String)
    risk_class: Mapped[str] = mapped_column(String)  # STANDARD | REGULATED


class Task(Base):
    __tablename__ = "tasks"
    task_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String)
    brand_id: Mapped[str | None] = mapped_column(String)
    property_id: Mapped[str | None] = mapped_column(String)
    client_task_id: Mapped[str] = mapped_column(String)
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    event_type: Mapped[str] = mapped_column(String)
    correlation_id: Mapped[str] = mapped_column(String)
    actor_id: Mapped[str] = mapped_column(String)
    idempotency_key: Mapped[str] = mapped_column(String)
    payload_ref: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    tenant_id: Mapped[str] = mapped_column(String, primary_key=True)
    operation: Mapped[str] = mapped_column(String, primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String, primary_key=True)
    request_sha256: Mapped[str] = mapped_column(String)
    result_ref: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    __tablename__ = "audit_log"
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String)
    chain_index: Mapped[int] = mapped_column(BigInteger)
    event: Mapped[dict] = mapped_column(JSONB)
    prev_hash: Mapped[str] = mapped_column(String)
    record_hash: Mapped[str] = mapped_column(String)
    key_id: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (UniqueConstraint("tenant_id", "chain_index"),)


class KillSwitch(Base):
    __tablename__ = "kill_switches"
    level: Mapped[str] = mapped_column(String, primary_key=True)  # global|tenant|provider|platform|worker
    key: Mapped[str] = mapped_column(String, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean)


class SpendLimit(Base):
    """Approved cap claim (ADR-0017 §3.2 step 5). None exist with cap > 0 today."""

    __tablename__ = "spend_limits"
    limit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String)
    provider_id: Mapped[str] = mapped_column(String)
    decision: Mapped[str] = mapped_column(String)
    max_microcredits: Mapped[int] = mapped_column(BigInteger)
    requested_by: Mapped[str] = mapped_column(String)
    approved_by: Mapped[str | None] = mapped_column(String)
    approver_role: Mapped[str | None] = mapped_column(String)
    source: Mapped[str] = mapped_column(String)
    synthetic: Mapped[bool] = mapped_column(Boolean)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SpendAccount(Base):
    __tablename__ = "spend_accounts"
    tenant_id: Mapped[str] = mapped_column(String, primary_key=True)
    provider_id: Mapped[str] = mapped_column(String, primary_key=True)
    synthetic: Mapped[bool] = mapped_column(Boolean, primary_key=True)
    cap_microcredits: Mapped[int] = mapped_column(BigInteger)
    reserved_microcredits: Mapped[int] = mapped_column(BigInteger)
    consumed_microcredits: Mapped[int] = mapped_column(BigInteger)


class SpendReservation(Base):
    __tablename__ = "spend_reservations"
    reservation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String)
    brand_id: Mapped[str | None] = mapped_column(String)
    provider_id: Mapped[str] = mapped_column(String)
    idempotency_key: Mapped[str] = mapped_column(String)
    amount_microcredits: Mapped[int] = mapped_column(BigInteger)
    synthetic: Mapped[bool] = mapped_column(Boolean)
    state: Mapped[str] = mapped_column(String)  # RESERVED | SETTLED | RELEASED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (UniqueConstraint("tenant_id", "idempotency_key"),)


class SpendLedger(Base):
    __tablename__ = "spend_ledger"
    entry_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String)
    reservation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String)  # reserve | settle | release
    amount_microcredits: Mapped[int] = mapped_column(BigInteger)
    synthetic: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (UniqueConstraint("reservation_id", "kind"),)


class MemoryItem(Base):
    __tablename__ = "memory_items"
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String)
    brand_id: Mapped[str] = mapped_column(String)
    property_id: Mapped[str | None] = mapped_column(String)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
    trust: Mapped[str] = mapped_column(String)  # trusted | quarantined
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Approval(Base):
    __tablename__ = "approvals"
    approval_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String)
    brand_id: Mapped[str | None] = mapped_column(String)
    property_id: Mapped[str | None] = mapped_column(String)
    subject_ref: Mapped[str] = mapped_column(String)  # task id or asset ref
    asset_sha256: Mapped[str | None] = mapped_column(String)
    author_id: Mapped[str] = mapped_column(String)
    approver_id: Mapped[str | None] = mapped_column(String)
    approver_role: Mapped[str | None] = mapped_column(String)
    approver_human: Mapped[bool] = mapped_column(Boolean)
    risk_class: Mapped[str] = mapped_column(String)
    level: Mapped[str] = mapped_column(String)
    decision: Mapped[str] = mapped_column(String)  # PENDING | GO | REJECTED
    source: Mapped[str] = mapped_column(String)
    synthetic: Mapped[bool] = mapped_column(Boolean)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublishRecord(Base):
    __tablename__ = "publish_records"
    tenant_id: Mapped[str] = mapped_column(String, primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String, primary_key=True)
    brand_id: Mapped[str | None] = mapped_column(String)
    property_id: Mapped[str | None] = mapped_column(String)
    platform: Mapped[str] = mapped_column(String)
    asset_sha256: Mapped[str] = mapped_column(String)
    mode: Mapped[str] = mapped_column(String)
    decision: Mapped[str] = mapped_column(String)
    reason: Mapped[str] = mapped_column(String)
    delivery_ref: Mapped[str | None] = mapped_column(String)
    synthetic: Mapped[bool] = mapped_column(Boolean)
    attempts: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

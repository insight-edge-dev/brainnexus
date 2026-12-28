"""Client Intelligence & Research Hub service (Mission 40, sandbox, pre-T00; collection pipeline: Mission 40 recovery PA).

CRUD for competitors, research sources, research items, intelligence briefs and trend signals, plus the collection
pipeline: per-source collector settings with a required permission basis, collection runs (``CollectionRunner``:
raw evidence, normalization, quarantine, dedup, cursor), run history, item detail with raw evidence, Temporal
schedule sync (``workflows.research_schedules``) and source revocation that propagates everywhere (items, raw
evidence, trend signals, promoted knowledge, schedule).

Every query runs through forced RLS (``Database.scoped(tenant, brand)``) after application-level brand authorization.
Deterministic code only: scope, authorization, permission basis, schedules and revocation never depend on an LLM.
No network access: the only collector that runs is the SYNTHETIC fixture; real collectors fail closed.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from brain_nexus.core import ai_use, audit, property_gate
from brain_nexus.core.authz import AuthError, Principal, authorize_brand
from brain_nexus.core.client_read import own_brand
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import EventStatus, format_utc
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.separation import SELF_APPROVAL, is_same_person, is_self_decision
from brain_nexus.infra.db import Database
from brain_nexus.sandbox import feed_reader
from brain_nexus.sandbox.intelligence_collect import (
    MANUAL_SOURCE_TYPES,
    RUN_COLUMNS,
    CollectionRefused,
    CollectionRunner,
    freshness_label,
    topic_label,
    topics_in,
)
from brain_nexus.sandbox.intelligence_models import (
    BriefRequest,
    CollectRequest,
    CompetitorCreate,
    CompetitorUpdate,
    IntelligenceDashboard,
    ResearchItemCreate,
    SourceBulkCreate,
    SourceCreate,
    SourceUpdate,
)
from brain_nexus.sandbox.service import SandboxError, whole_brand

WRITE_ROLES = frozenset({"publisher", "brand_editor", "tenant_admin", "platform_admin"})
EDITOR_ROLE = "brand_editor"
UTC = timezone.utc
_IDEM = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _wire(row: Any) -> dict[str, Any]:
    """DB row -> response dict; timestamps in the wire format (RFC 3339 UTC, ms, Z), not Python isoformat."""
    return {k: format_utc(v) if isinstance(v, datetime) else v for k, v in dict(row).items()}


def _require_write(p: Principal) -> None:
    if not p.roles & WRITE_ROLES:
        raise SandboxError(403, "FORBIDDEN", "write access requires publisher, brand_editor, tenant_admin or platform_admin role")


def _require_brand_write(p: Principal) -> None:
    """The sources, their timetable and what is kept or becomes brand knowledge hold for the whole brand (Mission 46)."""
    _require_write(p)
    whole_brand(p)


def _said(p: Principal, brand_id: str, answer: str | None, note: str | None) -> dict[str, Any]:
    if answer == "allowed" and p.human and not ai_use.may_decide(p, "client", p.scope.tenant_id, brand_id):
        raise SandboxError(403, "FORBIDDEN", "an administrator or an editor of the brand says whether AI may read this; add it without the answer")
    try:
        return ai_use.stated(p, answer, note)
    except ClientError as e:
        raise SandboxError(e.status, e.code, e.message) from None


def _uuid_or_404(value: str, what: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise SandboxError(404, "NOT_FOUND", f"{what} not found") from None


# Mission 41 Lane G (operator-approved beyond RC4; RC4 R16-02 separation of duties): who requested a brief.
REQUESTER_UNKNOWN = "REQUESTER_UNKNOWN"


def _brief(row: Any) -> dict[str, Any]:
    """A brief row on the wire, plus ``requested_by``: the actor who requested it (``metadata.generated_by``;
    None on a brief generated before requesters were recorded)."""
    out = _wire(row)
    md = out.get("metadata") if isinstance(out.get("metadata"), dict) else {}
    out["requested_by"] = md.get("generated_by")
    return out


def _require_active_client(conn: Connection, tenant_id: str, what: str) -> None:
    """Mission 41 Lane G (findings 8/9): a suspended or archived client starts no new work, exactly like collection
    (``CollectionRunner.run``): 403 ``CLIENT_SUSPENDED`` / ``CLIENT_ARCHIVED``, before anything is written."""
    st = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).scalar()
    if st in ("suspended", "archived"):
        raise SandboxError(403, f"CLIENT_{st.upper()}", f"client is {st}: new {what} is refused")


def _require_research(conn: Connection, tenant_id: str, brand_id: str) -> None:
    """Mission 45: analysis and briefs are research work and obey the switch of the brand's properties."""
    try:
        property_gate.require(conn, tenant_id, brand_id, "research")
    except property_gate.PropertyRefused as e:
        raise SandboxError(e.status, e.code, e.message) from None


class IntelligenceService:
    def __init__(self, db: Database, settings: Any = None, *, schedules: Any = None, clock: Any = None, egress: Any = None) -> None:
        self.db = db
        self.settings = settings
        self.clock = clock or (lambda: datetime.now(UTC))
        self.runner = CollectionRunner(db, clock=self.clock, egress=egress)
        if schedules is None:
            from brain_nexus.workflows.research_schedules import ResearchSchedules

            schedules = ResearchSchedules(db)
        self.schedules = schedules

    # ---- scope, audit, settings ----------------------------------------------------------------------------------
    def _authz(self, p: Principal, brand_id: str) -> None:
        """Exact tenant and brand; the client's own administrator may work in every brand of that client."""
        try:
            authorize_brand(own_brand(self.db, p, brand_id), p.scope.tenant_id, brand_id)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message) from None
        except AuthError:
            raise SandboxError(403, "SCOPE_DENIED", "a brand-scoped principal is required for this brand") from None

    def _scoped(self, p: Principal, brand_id: str) -> Connection:
        self._authz(p, brand_id)
        return self.db.scoped(p.scope.tenant_id, brand_id)

    def _audit(self, conn: Connection, p: Principal, brand_id: str, event_type: str, ref: str,
               detail: dict[str, Any]) -> None:
        if self.settings is None or not getattr(self.settings, "audit_hmac_key", None):
            raise SandboxError(503, "AUDIT_UNAVAILABLE", "audit is not configured; the change was refused")
        env = audit.audit_envelope(tenant_id=p.scope.tenant_id, brand_id=brand_id, property_id=None,
                                   actor_id=p.actor_id, event_type=event_type, task_id="n/a", correlation_id=ref,
                                   idempotency_key=f"{event_type}:{ref}:{uuid.uuid4().hex[:8]}",
                                   payload_ref=f"intelligence:{ref}")
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    def _audit_refused(self, p: Principal, brand_id: str, event_type: str, ref: str, detail: dict[str, Any]) -> None:
        """A refused decision is a no-op recorded in the audit chain (status ``rejected``), in its own transaction:
        the refused one rolled back. Fail closed: an audit failure propagates instead of the refusal."""
        if self.settings is None or not getattr(self.settings, "audit_hmac_key", None):
            raise SandboxError(503, "AUDIT_UNAVAILABLE", "audit is not configured; the change was refused")
        env = audit.audit_envelope(tenant_id=p.scope.tenant_id, brand_id=brand_id, property_id=None,
                                   actor_id=p.actor_id, event_type=event_type, task_id="n/a", correlation_id=ref,
                                   idempotency_key=f"{event_type}:{ref}:{uuid.uuid4().hex[:8]}",
                                   payload_ref=f"intelligence:{ref}", status=EventStatus.rejected)
        with self._scoped(p, brand_id) as conn:
            audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    def _deployed(self) -> bool:
        from brain_nexus.config.environment import DEPLOYED, canonical_env

        return self.settings is not None and canonical_env(self.settings.env) in DEPLOYED

    def _check_collection(self, source_type: str, collector: str | None, basis: str | None,
                          sandbox_s: int | None, row: int | None = None) -> tuple[str, str | None]:
        """Deterministic collection policy for one source; returns ``(collector, permission_basis)``."""
        det = {"row": row} if row is not None else None
        col = collector or ("manual" if source_type in MANUAL_SOURCE_TYPES else "fixture")
        if source_type in MANUAL_SOURCE_TYPES and col != "manual":
            raise SandboxError(422, "COLLECTOR_NOT_SUPPORTED", f"a {source_type} source is imported by a person "
                               "(collector manual)", details=det)
        if col != "manual" and not basis:
            raise SandboxError(422, "PERMISSION_BASIS_REQUIRED", "a collected source needs a permission basis: "
                               "own_property, public_api_terms, licensed or client_supplied", details=det)
        if source_type == "whatsapp_channel" and col != "manual" and basis not in ("own_property", "client_supplied"):
            raise SandboxError(422, "PERMISSION_BASIS_INVALID", "a WhatsApp channel is collected only from the "
                               "client's own channel or a client-supplied export", details=det)
        if col == "rss" and sandbox_s:
            raise SandboxError(422, "SANDBOX_CADENCE_REFUSED", "the website of somebody else is not read every minute; "
                               "use fetch_interval_minutes", details=det)
        if sandbox_s and self._deployed():
            raise SandboxError(422, "SANDBOX_CADENCE_REFUSED", "the sandbox test cadence is refused in deployed "
                               "environments; use fetch_interval_minutes", details=det)
        return col, basis

    @staticmethod
    def _refuse_secrets(value: Any, what: str, row: int | None = None) -> None:
        kinds = secret_kinds(json.dumps(value, default=str))
        if kinds:
            raise SandboxError(422, "SECRET_REFUSED", f"{what} looks like it carries a credential ({', '.join(kinds)})"
                               "; reference a vault secret instead", details={"row": row} if row is not None else None)

    def _sync(self, p: Principal, brand_id: str, source_ids: list[str]) -> None:
        if source_ids:
            self.schedules.sync(p.scope.tenant_id, brand_id, source_ids)

    # ---- Competitors ----

    def list_competitors(self, p: Principal, brand_id: str, *, status: str | None = None,
                         limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        with self._scoped(p, brand_id) as conn:
            where = "tenant_id=:t AND brand_id=:b"
            params: dict[str, Any] = {"t": p.scope.tenant_id, "b": brand_id, "lim": limit, "off": offset}
            if status:
                where += " AND status=:s"
                params["s"] = status
            rows = conn.execute(text(
                f"SELECT c.*, (SELECT count(*) FROM competitor_sources cs WHERE cs.competitor_id=c.competitor_id) AS source_count "
                f"FROM competitors c WHERE {where} ORDER BY name LIMIT :lim OFFSET :off"), params).mappings().all()
            return [_wire(r) for r in rows]

    def get_competitor(self, p: Principal, brand_id: str, competitor_id: str) -> dict[str, Any]:
        competitor_id = _uuid_or_404(competitor_id, "competitor")
        with self._scoped(p, brand_id) as conn:
            row = conn.execute(text(
                "SELECT c.*, (SELECT count(*) FROM competitor_sources cs WHERE cs.competitor_id=c.competitor_id) AS source_count "
                "FROM competitors c WHERE competitor_id=:id AND tenant_id=:t AND brand_id=:b"),
                {"id": competitor_id, "t": p.scope.tenant_id, "b": brand_id}).mappings().first()
            if not row:
                raise SandboxError(404, "NOT_FOUND", "competitor not found")
            return _wire(row)

    def create_competitor(self, p: Principal, brand_id: str, body: CompetitorCreate) -> dict[str, Any]:
        _require_brand_write(p)
        cid = str(uuid.uuid4())
        with self._scoped(p, brand_id) as conn:
            conn.execute(text(
                "INSERT INTO competitors (competitor_id, tenant_id, brand_id, name, display_name, description, "
                "category, website_url, tags, created_by) "
                "VALUES (:id, :t, :b, :n, :dn, :d, :cat, :url, CAST(:tags AS jsonb), :cb)"),
                {"id": cid, "t": p.scope.tenant_id, "b": brand_id, "n": body.name,
                 "dn": body.display_name or body.name, "d": body.description, "cat": body.category,
                 "url": body.website_url, "tags": _json(body.tags), "cb": p.actor_id})

        return self.get_competitor(p, brand_id, cid)

    def update_competitor(self, p: Principal, brand_id: str, competitor_id: str,
                          body: CompetitorUpdate) -> dict[str, Any]:
        _require_brand_write(p)
        competitor_id = _uuid_or_404(competitor_id, "competitor")
        sets: list[str] = []
        params: dict[str, Any] = {"id": competitor_id, "t": p.scope.tenant_id, "b": brand_id, "now": _now()}
        for field in ("display_name", "description", "category", "website_url", "status"):
            val = getattr(body, field, None)
            if val is not None:
                sets.append(f"{field}=:{field}")
                params[field] = val
        if body.tags is not None:
            sets.append("tags=CAST(:tags AS jsonb)")
            params["tags"] = _json(body.tags)
        if not sets:
            return self.get_competitor(p, brand_id, competitor_id)
        sets.append("updated_at=:now")
        with self._scoped(p, brand_id) as conn:
            result = conn.execute(text(
                f"UPDATE competitors SET {', '.join(sets)} WHERE competitor_id=:id AND tenant_id=:t AND brand_id=:b"),
                params)
            if result.rowcount == 0:
                raise SandboxError(404, "NOT_FOUND", "competitor not found")

        return self.get_competitor(p, brand_id, competitor_id)

    def delete_competitor(self, p: Principal, brand_id: str, competitor_id: str) -> None:
        _require_brand_write(p)
        competitor_id = _uuid_or_404(competitor_id, "competitor")
        with self._scoped(p, brand_id) as conn:
            result = conn.execute(text(
                "UPDATE competitors SET status='archived', updated_at=:now "
                "WHERE competitor_id=:id AND tenant_id=:t AND brand_id=:b"),
                {"id": competitor_id, "t": p.scope.tenant_id, "b": brand_id, "now": _now()})
            if result.rowcount == 0:
                raise SandboxError(404, "NOT_FOUND", "competitor not found")

    # ---- Research Sources ----

    def _source_view(self, row: Any, now: datetime, p: Principal, way: Any) -> dict[str, Any]:
        out = _wire(row)
        out["feed"] = None
        if row["collector"] == "rss":
            said, st = feed_reader.approval(dict(row)), feed_reader.state(dict(row), way)
            out["feed"] = {"state": st, "sentence": feed_reader.SENTENCE[st],
                           "approved_at": said.get("approved_at") if feed_reader.approved(dict(row)) else None,
                           "may_approve": st == "waiting" and row["status"] != "revoked" and p.actor_id != (said.get("proposed_by") or row["created_by"])
                           and ai_use.may_decide(p, "client", row["tenant_id"], row["brand_id"])}
        out["freshness"] = freshness_label(dict(row), now)
        out["synthetic"] = row["collector"] == "fixture"
        return out

    def list_sources(self, p: Principal, brand_id: str, *, status: str | None = None,
                     limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        now = self.clock()
        with self._scoped(p, brand_id) as conn:
            where = "tenant_id=:t AND brand_id=:b"
            params: dict[str, Any] = {"t": p.scope.tenant_id, "b": brand_id, "lim": limit, "off": offset}
            if status:
                where += " AND status=:s"
                params["s"] = status
            rows = conn.execute(text(
                f"SELECT * FROM research_sources WHERE {where} ORDER BY name LIMIT :lim OFFSET :off"),
                params).mappings().all()
        way = self.runner.feeds() if any(r["collector"] == "rss" for r in rows) else None
        return [self._source_view(r, now, p, way) for r in rows]

    def get_source(self, p: Principal, brand_id: str, source_id: str) -> dict[str, Any]:
        source_id = _uuid_or_404(source_id, "source")
        with self._scoped(p, brand_id) as conn:
            row = conn.execute(text("SELECT * FROM research_sources WHERE source_id=:id AND tenant_id=:t AND "
                                    "brand_id=:b"), {"id": source_id, "t": p.scope.tenant_id, "b": brand_id}
                               ).mappings().first()
            if row is None:
                raise SandboxError(404, "NOT_FOUND", "source not found")
        return self._source_view(row, self.clock(), p, self.runner.feeds() if row["collector"] == "rss" else None)

    def approve_feed(self, p: Principal, brand_id: str, source_id: str, url: str) -> dict[str, Any]:
        """Mission 46: a second person says that this address may be read for the brand. It holds for this address only."""
        from brain_nexus.sandbox.knowledge_acquisition import UrlRefused, check_url

        whole_brand(p)  # what a feed brings is read for the whole brand
        source_id = _uuid_or_404(source_id, "source")
        t = p.scope.tenant_id
        with self._scoped(p, brand_id) as conn:
            row = conn.execute(text("SELECT * FROM research_sources WHERE source_id=:id AND tenant_id=:t AND brand_id=:b FOR UPDATE"),
                               {"id": source_id, "t": t, "b": brand_id}).mappings().first()
            if row is None:
                raise SandboxError(404, "NOT_FOUND", "source not found")
            if not ai_use.may_decide(p, "client", t, brand_id):
                raise SandboxError(403, "FORBIDDEN", "an administrator or an editor of the brand approves the address of a feed")
            if row["collector"] != "rss" or row["status"] == "revoked":
                raise SandboxError(409, "NOT_A_FEED", "this source does not read a feed")
            if row["url"] != url:
                raise SandboxError(409, "ADDRESS_CHANGED", "the address of this source is another one by now; look at it again")
            proposer = feed_reader.approval(dict(row)).get("proposed_by") or row["created_by"]
            if is_same_person(conn, t, p, proposer):
                raise SandboxError(409, SELF_APPROVAL, "who proposed the address cannot approve it; another person does")
            try:
                host, _ = check_url(url)
            except UrlRefused as e:
                raise SandboxError(422, e.code, e.message) from None
            now = self.clock()
            conn.execute(text("UPDATE research_sources SET metadata = jsonb_set(COALESCE(metadata, '{}'::jsonb), '{feed}', CAST(:f AS jsonb)), updated_at=:now"
                              " WHERE source_id=:id AND tenant_id=:t AND brand_id=:b"),
                         {"f": _json({"proposed_by": proposer, "approved_by": p.actor_id, "approved_at": format_utc(now), "approved_url": url}), "now": now,
                          "id": source_id, "t": t, "b": brand_id})
            self._audit(conn, p, brand_id, "intelligence.feed_approved", source_id, {"source_id": source_id, "host": host, "proposed_by": proposer})
        self._sync(p, brand_id, [source_id])
        return self.get_source(p, brand_id, source_id)

    def _insert_source(self, conn: Connection, p: Principal, brand_id: str, body: SourceCreate,
                       row: int | None = None) -> str:
        col, basis = self._check_collection(body.source_type, body.collector, body.permission_basis,
                                            body.sandbox_interval_seconds, row)
        self._refuse_secrets(body.config, "source config", row)
        self._refuse_secrets(body.url or "", "source url", row)
        dup = conn.execute(text(
            "SELECT source_id FROM research_sources WHERE tenant_id=:t AND brand_id=:b AND source_type=:st AND "
            "lower(name)=lower(:n) AND status <> 'revoked' LIMIT 1"),
            {"t": p.scope.tenant_id, "b": brand_id, "st": body.source_type, "n": body.name}).scalar()
        if dup is not None:
            raise SandboxError(409, "DUPLICATE_SOURCE", "a source of this type and name already exists for this brand",
                               details={"row": row, "source_id": str(dup)} if row is not None
                               else {"source_id": str(dup)})
        sid = str(uuid.uuid4())
        conn.execute(text(
            "INSERT INTO research_sources (source_id, tenant_id, brand_id, source_type, name, url, config, "
            "fetch_interval_minutes, created_by, collector, permission_basis, backfill_days, retention_days, "
            f"sandbox_interval_seconds, {ai_use.COLUMNS}) "
            f"VALUES (:id, :t, :b, :st, :n, :url, CAST(:cfg AS jsonb), :fi, :cb, :col, :pb, :bd, :rd, :sbx, {ai_use.VALUES})"),
            {**_said(p, brand_id, body.ai_use, body.ai_use_note), "id": sid, "t": p.scope.tenant_id, "b": brand_id, "st": body.source_type,
             "n": body.name, "url": body.url, "cfg": _json(body.config),
             "fi": body.fetch_interval_minutes, "cb": p.actor_id, "col": col, "pb": basis,
             "bd": body.backfill_days, "rd": body.retention_days, "sbx": body.sandbox_interval_seconds})
        for cid in dict.fromkeys(body.competitor_ids):
            # Only a competitor visible under this brand's RLS scope can be linked; anything else is refused
            # (the whole create rolls back) instead of being linked or silently dropped.
            linked = conn.execute(text(
                "INSERT INTO competitor_sources (competitor_id, source_id, tenant_id, brand_id) "
                "SELECT competitor_id, :sid, tenant_id, brand_id FROM competitors WHERE competitor_id = :cid "
                "ON CONFLICT DO NOTHING RETURNING competitor_id"),
                {"cid": str(cid), "sid": sid}).first()
            if linked is None:
                raise SandboxError(404, "NOT_FOUND", "competitor not found for this brand",
                                   details={"row": row} if row is not None else None)
        self._audit(conn, p, brand_id, "intelligence.source_registered", sid,
                    {"source_id": sid, "source_type": body.source_type, "collector": col, "permission_basis": basis,
                     "competitors": len(set(body.competitor_ids)), "backfill_days": body.backfill_days,
                     "retention_days": body.retention_days, "synthetic": col == "fixture"})
        return sid

    def create_source(self, p: Principal, brand_id: str, body: SourceCreate) -> dict[str, Any]:
        _require_brand_write(p)
        with self._scoped(p, brand_id) as conn:
            sid = self._insert_source(conn, p, brand_id, body)
        self._sync(p, brand_id, [sid])
        return self.get_source(p, brand_id, sid)

    def bulk_create_sources(self, p: Principal, brand_id: str, body: SourceBulkCreate) -> dict[str, Any]:
        """All rows in ONE transaction: any invalid row refuses the whole request (its index in ``details.row``)."""
        _require_brand_write(p)
        seen: dict[tuple[str, str], int] = {}
        for i, s in enumerate(body.sources):
            k = (s.source_type, s.name.strip().lower())
            if k in seen:
                raise SandboxError(409, "DUPLICATE_SOURCE", f"rows {seen[k]} and {i} register the same source",
                                   details={"row": i})
            seen[k] = i
        with self._scoped(p, brand_id) as conn:
            ids = [self._insert_source(conn, p, brand_id, s, i) for i, s in enumerate(body.sources)]
        self._sync(p, brand_id, ids)
        created = [self.get_source(p, brand_id, sid) for sid in ids]
        return {"count": len(created), "created": created}

    def update_source(self, p: Principal, brand_id: str, source_id: str, body: SourceUpdate) -> dict[str, Any]:
        _require_brand_write(p)
        source_id = _uuid_or_404(source_id, "source")
        if body.status == "revoked":  # revocation always takes the full propagation path
            self.revoke_source(p, brand_id, source_id, "revoked through a source update")
            return self.get_source(p, brand_id, source_id)
        fields = body.model_dump(exclude_none=True)
        if not fields:
            raise SandboxError(422, "VALIDATION_FAILED", "no fields to update")
        with self._scoped(p, brand_id) as conn:
            row = conn.execute(text("SELECT * FROM research_sources WHERE source_id=:id AND tenant_id=:t AND "
                                    "brand_id=:b FOR UPDATE"),
                               {"id": source_id, "t": p.scope.tenant_id, "b": brand_id}).mappings().first()
            if row is None:
                raise SandboxError(404, "NOT_FOUND", "source not found")
            if row["status"] == "revoked":
                raise SandboxError(409, "SOURCE_REVOKED", "a revoked source is never changed or re-activated; "
                                   "register a new source")
            sandbox = body.sandbox_interval_seconds
            col, basis = self._check_collection(
                row["source_type"], body.collector or row["collector"], body.permission_basis or row["permission_basis"],
                (sandbox if sandbox is not None else row["sandbox_interval_seconds"]) or None)
            if body.config is not None:
                self._refuse_secrets(body.config, "source config")
            if body.url is not None:
                self._refuse_secrets(body.url, "source url")
            sets: list[str] = ["updated_at=:now"]
            params: dict[str, Any] = {"id": source_id, "t": p.scope.tenant_id, "b": brand_id, "now": self.clock()}
            for field in ("name", "url", "status", "fetch_interval_minutes", "backfill_days", "retention_days"):
                val = getattr(body, field, None)
                if val is not None:
                    sets.append(f"{field}=:{field}")
                    params[field] = val
            if (body.url is not None and body.url != row["url"]) or (body.collector is not None and body.collector != row["collector"]):
                # another address is read only after another person approved it again
                sets.append("metadata = jsonb_set(COALESCE(metadata, '{}'::jsonb), '{feed}', CAST(:feed AS jsonb))")
                params["feed"] = _json({"proposed_by": p.actor_id})
            if body.collector is not None or body.permission_basis is not None:
                sets += ["collector=:col", "permission_basis=:pb"]
                params.update(col=col, pb=basis)
            if sandbox is not None:
                sets.append("sandbox_interval_seconds=:sbx")
                params["sbx"] = sandbox or None
            if body.config is not None:
                sets.append("config=CAST(:config AS jsonb)")
                params["config"] = _json(body.config)
            if body.status == "active" and row["status"] == "error":
                sets.append("error_count=0")  # a person re-activated it after repeated failures
            conn.execute(text(f"UPDATE research_sources SET {', '.join(sets)} WHERE source_id=:id AND tenant_id=:t "
                              "AND brand_id=:b"), params)
            self._audit(conn, p, brand_id, "intelligence.source_updated", source_id,
                        {"source_id": source_id, "fields": sorted(fields), "status": body.status or row["status"],
                         "collector": col, "permission_basis": basis})
        self._sync(p, brand_id, [source_id])
        return self.get_source(p, brand_id, source_id)

    def revoke_source(self, p: Principal, brand_id: str, source_id: str, reason: str) -> dict[str, Any]:
        """Revocation propagates everywhere: the source never collects again, its items leave every list, analysis,
        brief and Central Brain context, its raw evidence is deleted, trend signals citing it expire, knowledge
        promoted from it is revoked, and its Temporal schedule is deleted. Idempotent."""
        _require_brand_write(p)
        source_id = _uuid_or_404(source_id, "source")
        reason = (reason or "").strip()[:500] or "revoked"
        t = p.scope.tenant_id
        with self._scoped(p, brand_id) as conn:
            row = conn.execute(text("SELECT status FROM research_sources WHERE source_id=:id AND tenant_id=:t AND "
                                    "brand_id=:b"), {"id": source_id, "t": t, "b": brand_id}).first()
            if row is None:
                raise SandboxError(404, "NOT_FOUND", "source not found")
            chunks = [r[0] for r in conn.execute(text(
                "SELECT DISTINCT knowledge_chunk_id FROM research_items WHERE tenant_id=:t AND brand_id=:b AND "
                "source_id=:s AND knowledge_chunk_id IS NOT NULL UNION SELECT m.chunk_id FROM memory_chunks m WHERE "
                "m.brand_id=:b AND m.source_kind='research' AND m.source_ref IN (SELECT 'research_item:' || "
                "i.item_id::text FROM research_items i WHERE i.tenant_id=:t AND i.brand_id=:b AND i.source_id=:s)"),
                {"t": t, "b": brand_id, "s": source_id})]
        if chunks and EDITOR_ROLE not in p.roles:
            raise SandboxError(403, "FORBIDDEN", "items of this source were promoted to brand knowledge; revoking it "
                               "revokes that knowledge too and needs the brand_editor role")
        knowledge_revoked = 0
        if chunks:  # first, so a failure leaves more revoked, never less
            from brain_nexus.memory.intelligence import MemoryIntelligence

            mem = MemoryIntelligence(self.db, self.settings)
            for c in chunks:
                try:
                    knowledge_revoked += int(mem.revoke(p, brand_id, uuid.UUID(str(c)),
                                                        f"research source revoked: {reason}"[:500]))
                except AuthError as e:
                    if getattr(e.code, "value", e.code) != "NOT_FOUND":
                        raise SandboxError(403, "FORBIDDEN", "knowledge revocation refused") from None
        now = self.clock()
        with self._scoped(p, brand_id) as conn:
            st = conn.execute(text("SELECT status FROM research_sources WHERE source_id=:id AND tenant_id=:t AND "
                                   "brand_id=:b FOR UPDATE"), {"id": source_id, "t": t, "b": brand_id}).scalar()
            already = st == "revoked"
            conn.execute(text("UPDATE research_sources SET status='revoked', updated_at=:now WHERE source_id=:id AND "
                              "tenant_id=:t AND brand_id=:b"), {"id": source_id, "t": t, "b": brand_id, "now": now})
            items = [str(r[0]) for r in conn.execute(text(
                "UPDATE research_items SET revoked_at=:now, processing_status='archived', updated_at=:now "
                "WHERE tenant_id=:t AND brand_id=:b AND source_id=:s AND revoked_at IS NULL RETURNING item_id"),
                {"now": now, "t": t, "b": brand_id, "s": source_id})]
            raw = conn.execute(text("DELETE FROM research_raw_evidence WHERE tenant_id=:t AND brand_id=:b AND "
                                    "source_id=:s"), {"t": t, "b": brand_id, "s": source_id}).rowcount
            signals = 0
            if items:
                signals = conn.execute(text(
                    "UPDATE trend_signals SET status='expired', updated_at=:now WHERE tenant_id=:t AND brand_id=:b "
                    "AND status IN ('active', 'acknowledged') AND source_items ?| CAST(:ids AS text[])"),
                    {"now": now, "t": t, "b": brand_id, "ids": items}).rowcount
            if not already:
                conn.execute(text(
                    "INSERT INTO source_revocations (tenant_id, brand_id, source_id, reason, revoked_by, propagated) "
                    "VALUES (:t, :b, :sid, :r, :by, true)"),
                    {"t": t, "b": brand_id, "sid": source_id, "r": reason, "by": p.actor_id})
            self._audit(conn, p, brand_id, "intelligence.source_revoked", source_id,
                        {"source_id": source_id, "reason": reason[:200], "already_revoked": already,
                         "items_revoked": len(items), "raw_evidence_deleted": raw, "signals_expired": signals,
                         "knowledge_revoked": knowledge_revoked})
        self._sync(p, brand_id, [source_id])
        sched = self.get_source(p, brand_id, source_id)["schedule_state"]
        return {"status": "revoked", "source_id": source_id, "already_revoked": already,
                "items_revoked": len(items), "raw_evidence_deleted": raw, "signals_expired": signals,
                "knowledge_revoked": knowledge_revoked, "schedule_state": sched}

    # ---- Collection runs ----

    def collect(self, p: Principal, brand_id: str, source_id: str, body: CollectRequest,
                idempotency_key: str | None) -> dict[str, Any]:
        _require_brand_write(p)
        self._authz(p, brand_id)
        source_id = _uuid_or_404(source_id, "source")
        if idempotency_key is not None and not _IDEM.match(idempotency_key):
            raise SandboxError(422, "VALIDATION_FAILED", "Idempotency-Key must be 1-128 characters [A-Za-z0-9._:-]")
        entries = [e.model_dump(mode="json") for e in body.entries]
        if body.mode != "manual" and entries:
            raise SandboxError(422, "VALIDATION_FAILED", "entries are only accepted with mode=manual")
        for i, e in enumerate(entries):
            self._refuse_secrets({k: e.get(k) for k in ("title", "content", "url", "tags")}, "entry", i)
        try:
            return self.runner.run(
                tenant_id=p.scope.tenant_id, brand_id=brand_id, source_id=source_id, mode=body.mode,
                trigger="manual" if p.human else "api", actor_id=p.actor_id, days=body.days, entries=entries,
                idempotency_key=f"api:{source_id}:{idempotency_key}" if idempotency_key else None)
        except CollectionRefused as e:
            raise SandboxError(e.status, e.code, e.message) from None

    def list_collections(self, p: Principal, brand_id: str, *, source_id: str | None = None,
                         status: str | None = None, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        with self._scoped(p, brand_id) as conn:
            where = "tenant_id=:t AND brand_id=:b"
            params: dict[str, Any] = {"t": p.scope.tenant_id, "b": brand_id, "lim": limit, "off": offset}
            if source_id:
                where += " AND source_id=:s"
                params["s"] = _uuid_or_404(source_id, "source")
            if status:
                where += " AND status=:st"
                params["st"] = status
            rows = conn.execute(text(f"SELECT {RUN_COLUMNS} FROM research_collections WHERE {where} "
                                     "ORDER BY created_at DESC, collection_id LIMIT :lim OFFSET :off"),
                                params).mappings().all()
        return [{**_runwire(r), "duplicate": False} for r in rows]

    def get_collection(self, p: Principal, brand_id: str, collection_id: str) -> dict[str, Any]:
        collection_id = _uuid_or_404(collection_id, "collection")
        self._authz(p, brand_id)
        got = self.runner.get_run(p.scope.tenant_id, brand_id, collection_id)
        if got is None:
            raise SandboxError(404, "NOT_FOUND", "collection not found")
        return {**got, "duplicate": False}

    # ---- Research Items ----

    def list_items(self, p: Principal, brand_id: str, *, item_type: str | None = None,
                   competitor_id: str | None = None, source_id: str | None = None,
                   processing_status: str | None = None, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        with self._scoped(p, brand_id) as conn:
            where = "tenant_id=:t AND brand_id=:b AND revoked_at IS NULL"
            params: dict[str, Any] = {"t": p.scope.tenant_id, "b": brand_id, "lim": limit, "off": offset}
            if item_type:
                where += " AND item_type=:it"
                params["it"] = item_type
            if competitor_id:
                where += " AND competitor_id=:cid"
                params["cid"] = _uuid_or_404(competitor_id, "competitor")
            if source_id:
                where += " AND source_id=:sid"
                params["sid"] = _uuid_or_404(source_id, "source")
            if processing_status:
                where += " AND processing_status=:ps"
                params["ps"] = processing_status
            rows = conn.execute(text(
                f"SELECT * FROM research_items WHERE {where} "
                "ORDER BY COALESCE(published_at, created_at) DESC, item_id LIMIT :lim OFFSET :off"),
                params).mappings().all()
            return [_wire(r) for r in rows]

    def get_item(self, p: Principal, brand_id: str, item_id: str) -> dict[str, Any]:
        item_id = _uuid_or_404(item_id, "item")
        t = p.scope.tenant_id
        with self._scoped(p, brand_id) as conn:
            row = conn.execute(text("SELECT * FROM research_items WHERE item_id=:i AND tenant_id=:t AND brand_id=:b "
                                    "AND revoked_at IS NULL"), {"i": item_id, "t": t, "b": brand_id}).mappings().first()
            if row is None:
                raise SandboxError(404, "NOT_FOUND", "item not found")
            raw = None
            if row["raw_evidence_id"] is not None:
                raw = conn.execute(text(
                    "SELECT raw_evidence_id, source_id, collection_id, collector, content_type, payload, "
                    "payload_sha256, external_ref, synthetic, received_at, expires_at FROM research_raw_evidence "
                    "WHERE raw_evidence_id=:r AND tenant_id=:t AND brand_id=:b"),
                    {"r": row["raw_evidence_id"], "t": t, "b": brand_id}).mappings().first()
            src = None
            if row["source_id"] is not None:
                src = conn.execute(text(
                    "SELECT source_id, name, source_type, collector, permission_basis, status FROM research_sources "
                    "WHERE source_id=:s AND tenant_id=:t AND brand_id=:b"),
                    {"s": row["source_id"], "t": t, "b": brand_id}).mappings().first()
            knowledge = None
            if row["knowledge_chunk_id"] is not None:
                k = conn.execute(text(
                    "SELECT c.chunk_id, CASE WHEN EXISTS (SELECT 1 FROM memory_revocations v WHERE v.chunk_id = "
                    "c.chunk_id) THEN 'REVOKED' ELSE COALESCE((SELECT r.decision FROM memory_chunk_reviews r WHERE "
                    "r.chunk_id = c.chunk_id ORDER BY r.created_at DESC, r.review_id DESC LIMIT 1), c.approval_state) "
                    "END AS status FROM memory_chunks c WHERE c.chunk_id=:c AND c.brand_id=:b"),
                    {"c": row["knowledge_chunk_id"], "b": brand_id}).mappings().first()
                knowledge = {"chunk_id": str(row["knowledge_chunk_id"]), "status": k["status"] if k else None}
        if raw is not None:
            state = "present"
        elif row["collection_id"] is not None:
            state = "expired"  # collected with raw evidence that retention (or revocation) has since deleted
        else:
            state = "not_recorded"  # created directly through POST /items: there was no raw payload
        return {"item": _wire(row), "raw_evidence": _wire(raw) if raw is not None else None,
                "raw_evidence_state": state, "source": dict(src) if src is not None else None,
                "knowledge": knowledge}

    def create_item(self, p: Principal, brand_id: str, body: ResearchItemCreate) -> dict[str, Any]:
        _require_write(p)
        self._refuse_secrets({"title": body.title, "content": body.content, "url": body.url}, "item")
        iid = str(uuid.uuid4())
        t = p.scope.tenant_id
        from brain_nexus.sandbox.intelligence_collect import content_hash, instruction_like_text

        quarantined = instruction_like_text(f"{body.title or ''} {body.content or ''}")
        with self._scoped(p, brand_id) as conn:
            if body.source_id is not None:
                st = conn.execute(text("SELECT status FROM research_sources WHERE source_id=:s AND tenant_id=:t AND "
                                       "brand_id=:b"), {"s": str(body.source_id), "t": t, "b": brand_id}).scalar()
                if st is None:
                    raise SandboxError(404, "NOT_FOUND", "source not found for this brand")
                if st == "revoked":
                    raise SandboxError(409, "SOURCE_REVOKED", "a revoked source accepts no items")
            if body.competitor_id is not None and conn.execute(text(
                    "SELECT 1 FROM competitors WHERE competitor_id=:c AND tenant_id=:t AND brand_id=:b"),
                    {"c": str(body.competitor_id), "t": t, "b": brand_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "competitor not found for this brand")
            h = (content_hash(body.item_type, body.title or "", body.content or "", body.url)
                 if body.source_id is not None else None)
            ed = dict(body.extracted_data)
            if quarantined:
                ed["quarantine_reason"] = "instruction_like_text"
            ed.setdefault("topics", topics_in(f"{body.title or ''} {body.content or ''}"))
            got = conn.execute(text(
                "INSERT INTO research_items (item_id, tenant_id, brand_id, item_type, title, content, url, "
                "published_at, source_id, competitor_id, tags, extracted_data, synthetic, content_hash, "
                f"processing_status, trust, collected_at, {ai_use.COLUMNS}) "
                "VALUES (:id, :t, :b, :it, :title, :content, :url, :pub, :sid, :cid, CAST(:tags AS jsonb), "
                f"CAST(:ed AS jsonb), :syn, :h, :ps, :tr, :now, {ai_use.VALUES}) "
                "ON CONFLICT (tenant_id, brand_id, source_id, content_hash) DO NOTHING RETURNING item_id"),
                {**_said(p, brand_id, body.ai_use if body.source_id is None else None, body.ai_use_note), "id": iid, "t": t, "b": brand_id, "it": body.item_type,
                 "title": body.title, "content": body.content, "url": body.url,
                 "pub": body.published_at, "sid": str(body.source_id) if body.source_id else None,
                 "cid": str(body.competitor_id) if body.competitor_id else None,
                 "tags": _json(body.tags), "ed": _json(ed), "syn": body.synthetic, "h": h,
                 "ps": "quarantined" if quarantined else "raw", "tr": "quarantined" if quarantined else "untrusted",
                 "now": self.clock()}).scalar()
            if got is None:
                raise SandboxError(409, "DUPLICATE_ITEM", "this source already holds an identical item")
            row = conn.execute(text("SELECT * FROM research_items WHERE item_id=:id"), {"id": iid}).mappings().first()
            return _wire(row) if row else {"item_id": iid}

    # ---- Intelligence Briefs ----

    def list_briefs(self, p: Principal, brand_id: str, *, brief_type: str | None = None,
                    limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
        with self._scoped(p, brand_id) as conn:
            where = "tenant_id=:t AND brand_id=:b"
            params: dict[str, Any] = {"t": p.scope.tenant_id, "b": brand_id, "lim": limit, "off": offset}
            if brief_type:
                where += " AND brief_type=:bt"
                params["bt"] = brief_type
            rows = conn.execute(text(
                f"SELECT * FROM intelligence_briefs WHERE {where} ORDER BY created_at DESC LIMIT :lim OFFSET :off"),
                params).mappings().all()
            return [_brief(r) for r in rows]

    def generate_brief(self, p: Principal, brand_id: str, body: BriefRequest) -> dict[str, Any]:
        """Deterministic brief from the brand's own live research (every section cites evidence item ids). The brief
        stays ``generated`` until a human other than its requester reviews it (``review_brief``). The requester is
        recorded (actor id and, on a session, the IdP user) so separation of duties can be decided later."""
        from brain_nexus.sandbox import intelligence_analysis as A

        _require_brand_write(p)
        bid = str(uuid.uuid4())
        now = self.clock()
        t = p.scope.tenant_id
        with self._scoped(p, brand_id) as conn:
            _require_active_client(conn, t, "brief generation")
            _require_research(conn, t, brand_id)
            sections, summary, ids, synthetic = A.brief_sections(conn, t, brand_id, now, body.brief_type)
            conn.execute(text(
                "INSERT INTO intelligence_briefs (brief_id, tenant_id, brand_id, brief_type, title, summary, "
                "sections, item_ids, status, generated_at, synthetic, metadata) "
                "VALUES (:id, :t, :b, :bt, :title, :sum, CAST(:sec AS jsonb), CAST(:ids AS jsonb), 'generated', :now, "
                ":syn, CAST(:md AS jsonb))"),
                {"id": bid, "t": t, "b": brand_id, "bt": body.brief_type, "title": body.title, "sum": summary,
                 "sec": _json(sections), "ids": _json(ids), "now": now, "syn": synthetic,
                 "md": _json({"generator": A.GENERATOR, "generated_by": p.actor_id,
                              "generated_by_user": p.user_id})})
            row = conn.execute(text("SELECT * FROM intelligence_briefs WHERE brief_id=:id"),
                               {"id": bid}).mappings().first()
            return _brief(row) if row else {"brief_id": bid}

    def review_brief(self, p: Principal, brand_id: str, brief_id: str, decision: str, note: str) -> dict[str, Any]:
        """A human marks a generated brief reviewed (or archives it). Deterministic generation is never a review.

        Mission 41 Lane G (RC4 R16-02, the shared rule of ``core.separation`` and ``core.approval_decision``): the
        person who requested the brief can neither review nor reject it (403 ``SELF_APPROVAL``): not by the same
        actor id, and not as the same human (``human_key``: one IdP user across actor ids, roles and sessions). A
        brief generated before requesters were recorded fails closed (409 ``REQUESTER_UNKNOWN``): independence
        cannot be shown, so no review is recorded; generating a new brief records its requester. Every refusal is
        audited (status ``rejected``)."""
        from brain_nexus.core.approval_decision import human_key

        _require_brand_write(p)
        if not p.human:
            raise SandboxError(403, "HUMAN_REVIEW_REQUIRED", "a brief is reviewed by an authenticated person")
        brief_id = _uuid_or_404(brief_id, "brief")
        status = {"reviewed": "reviewed", "rejected": "archived"}[decision]
        t = p.scope.tenant_id
        refused: tuple[int, str, str] | None = None
        with self._scoped(p, brand_id) as conn:
            row = conn.execute(text("SELECT status, metadata FROM intelligence_briefs WHERE brief_id=:i AND "
                                    "tenant_id=:t AND brand_id=:b FOR UPDATE"),
                               {"i": brief_id, "t": t, "b": brand_id}).mappings().first()
            if row is None:
                raise SandboxError(404, "NOT_FOUND", "brief not found")
            md = row["metadata"] if isinstance(row["metadata"], dict) else {}
            requester = md.get("generated_by")
            if not requester:
                refused = (409, REQUESTER_UNKNOWN, "this brief predates requester recording, so an independent "
                                                   "review cannot be shown (R16-02); generate a new brief")
            elif is_self_decision(requester, p.actor_id) or (
                    human_key(conn, t, requester, md.get("generated_by_user")) == human_key(conn, t, p.actor_id,
                                                                                             p.user_id)):
                refused = (403, SELF_APPROVAL, "the person who requested this brief cannot review it (R16-02)")
            elif row["status"] != "generated":
                raise SandboxError(409, "BRIEF_NOT_REVIEWABLE", f"the brief is {row['status']}; only a generated "
                                   "brief is reviewed")
            else:
                conn.execute(text("UPDATE intelligence_briefs SET status=:s, reviewed_by=:a, reviewed_at=:now, "
                                  "metadata = COALESCE(metadata, '{}'::jsonb) || CAST(:md AS jsonb) WHERE brief_id=:i"),
                             {"s": status, "a": p.actor_id, "now": self.clock(), "i": brief_id,
                              "md": _json({"review_note": (note or "")[:500], "review_decision": decision})})
                self._audit(conn, p, brand_id, "intelligence.brief_reviewed", brief_id,
                            {"brief_id": brief_id, "decision": decision, "requested_by": requester,
                             "separation_of_duties": "OK"})
                got = conn.execute(text("SELECT * FROM intelligence_briefs WHERE brief_id=:i"),
                                   {"i": brief_id}).mappings().first()
        if refused is not None:
            self._audit_refused(p, brand_id, "intelligence.brief_review_refused", brief_id,
                                {"brief_id": brief_id, "requested_decision": decision, "error_code": refused[1],
                                 "status_unchanged": row["status"], "requirement": "R16-02"})
            raise SandboxError(*refused)
        return _brief(got)

    # ---- Analysis (deterministic; intelligence_analysis) ----

    def run_analysis(self, p: Principal, brand_id: str, window_days: int) -> dict[str, Any]:
        from brain_nexus.sandbox import intelligence_analysis as A

        _require_brand_write(p)
        now = self.clock()
        t = p.scope.tenant_id
        with self._scoped(p, brand_id) as conn:
            _require_active_client(conn, t, "analysis")  # Mission 41 Lane G (finding 9): nothing is written
            _require_research(conn, t, brand_id)
            rows = A.load_rows(conn, t, brand_id, now - timedelta(days=2 * window_days))
            tr = A.trends(rows, now, window_days, A.earliest(conn, t, brand_id))
            opp = A.opportunities(rows, now, window_days, A.own_source_count(conn, t, brand_id))
            counts = A.persist_signals(conn, t, brand_id, now, tr, opp, window_days)
            self._audit(conn, p, brand_id, "intelligence.analysis_run", f"analysis:{now.isoformat()}",
                        {"window_days": window_days, "items": len(rows), "trend_status": tr["status"], **counts})
        return {"generated_at": format_utc(now), "window_days": window_days, "items_analyzed": len(rows),
                "trends": tr, "opportunities": opp, **counts}

    def _rows(self, conn: Connection, p: Principal, brand_id: str, days: int) -> list[Any]:
        from brain_nexus.sandbox import intelligence_analysis as A

        return A.load_rows(conn, p.scope.tenant_id, brand_id, self.clock() - timedelta(days=days))

    def trend_report(self, p: Principal, brand_id: str, window_days: int) -> dict[str, Any]:
        from brain_nexus.sandbox import intelligence_analysis as A

        with self._scoped(p, brand_id) as conn:
            rows = self._rows(conn, p, brand_id, 2 * window_days)
            return A.trends(rows, self.clock(), window_days, A.earliest(conn, p.scope.tenant_id, brand_id))

    def opportunity_report(self, p: Principal, brand_id: str, window_days: int) -> dict[str, Any]:
        from brain_nexus.sandbox import intelligence_analysis as A

        with self._scoped(p, brand_id) as conn:
            rows = self._rows(conn, p, brand_id, window_days)
            return A.opportunities(rows, self.clock(), window_days, A.own_source_count(conn, p.scope.tenant_id,
                                                                                         brand_id))

    def competitor_analysis(self, p: Principal, brand_id: str, competitor_id: str, window_days: int
                            ) -> dict[str, Any]:
        from brain_nexus.sandbox import intelligence_analysis as A

        competitor_id = _uuid_or_404(competitor_id, "competitor")
        t = p.scope.tenant_id
        with self._scoped(p, brand_id) as conn:
            comp = conn.execute(text("SELECT competitor_id, name FROM competitors WHERE competitor_id=:c AND "
                                     "tenant_id=:t AND brand_id=:b"), {"c": competitor_id, "t": t, "b": brand_id}
                                ).mappings().first()
            if comp is None:
                raise SandboxError(404, "NOT_FOUND", "competitor not found")
            sources = conn.execute(text(
                "SELECT s.source_id, s.name, s.source_type, s.status, s.collector, s.fetch_interval_minutes, "
                "s.sandbox_interval_seconds, s.last_collected_at FROM competitor_sources cs JOIN research_sources s "
                "ON s.source_id = cs.source_id WHERE cs.competitor_id=:c AND cs.tenant_id=:t AND cs.brand_id=:b "
                "AND s.status <> 'revoked' ORDER BY s.name"), {"c": competitor_id, "t": t, "b": brand_id}
            ).mappings().all()
            rows = self._rows(conn, p, brand_id, window_days)
        return A.competitor_analysis(rows, dict(comp), self.clock(), window_days, [dict(s) for s in sources])

    def creative_reference_report(self, p: Principal, brand_id: str, window_days: int) -> dict[str, Any]:
        from brain_nexus.sandbox import intelligence_analysis as A

        with self._scoped(p, brand_id) as conn:
            rows = self._rows(conn, p, brand_id, window_days)
        return A.creative_references(rows, self.clock(), window_days)

    def freshness(self, p: Principal, brand_id: str) -> dict[str, Any]:
        from brain_nexus.sandbox import intelligence_analysis as A

        with self._scoped(p, brand_id) as conn:
            return A.freshness_report(conn, p.scope.tenant_id, brand_id, self.clock())

    def apply_retention(self, p: Principal, brand_id: str) -> dict[str, Any]:
        """Purge expired raw evidence and expired items. An item promoted to brand knowledge is kept (archived, its
        link to the knowledge retained so a later revocation still reaches it). Audited."""
        _require_brand_write(p)
        now = self.clock()
        t = p.scope.tenant_id
        with self._scoped(p, brand_id) as conn:
            raw = conn.execute(text("DELETE FROM research_raw_evidence WHERE tenant_id=:t AND brand_id=:b AND "
                                    "expires_at IS NOT NULL AND expires_at <= :now"),
                               {"t": t, "b": brand_id, "now": now}).rowcount
            items = conn.execute(text("DELETE FROM research_items WHERE tenant_id=:t AND brand_id=:b AND expires_at "
                                      "IS NOT NULL AND expires_at <= :now AND knowledge_chunk_id IS NULL"),
                                 {"t": t, "b": brand_id, "now": now}).rowcount
            kept = conn.execute(text("UPDATE research_items SET processing_status='archived', updated_at=:now WHERE "
                                     "tenant_id=:t AND brand_id=:b AND expires_at IS NOT NULL AND expires_at <= :now "
                                     "AND knowledge_chunk_id IS NOT NULL AND processing_status <> 'archived'"),
                                {"t": t, "b": brand_id, "now": now}).rowcount
            signals = conn.execute(text("UPDATE trend_signals SET status='expired', updated_at=:now WHERE "
                                        "tenant_id=:t AND brand_id=:b AND status='active' AND expires_at IS NOT NULL "
                                        "AND expires_at <= :now"), {"t": t, "b": brand_id, "now": now}).rowcount
            out = {"applied_at": format_utc(now), "raw_evidence_deleted": raw, "items_deleted": items,
                   "promoted_items_kept": kept, "signals_expired": signals}
            self._audit(conn, p, brand_id, "intelligence.retention_applied", f"retention:{now.isoformat()}",
                        {k: v for k, v in out.items() if k != "applied_at"})
        return out

    # ---- Knowledge promotion (PENDING until an independent human review) ----

    def promote_item(self, p: Principal, brand_id: str, item_id: str) -> dict[str, Any]:
        from brain_nexus.memory.intelligence import MemoryIntelligence

        _require_brand_write(p)
        if not p.human:
            raise SandboxError(403, "HUMAN_REQUIRED", "promoting research to brand knowledge is a person's decision")
        item_id = _uuid_or_404(item_id, "item")
        t = p.scope.tenant_id
        with self._scoped(p, brand_id) as conn:
            row = conn.execute(text(
                "SELECT i.item_id, i.item_type, i.title, i.content, i.url, i.synthetic, i.processing_status, i.expires_at, "
                "i.knowledge_chunk_id, i.extracted_data, COALESCE(i.published_at, i.collected_at, i.created_at) AS at, "
                f"s.name AS source_name, s.source_type, s.permission_basis, {ai_use.RESEARCH} AS for_ai FROM research_items i LEFT JOIN "
                "research_sources s ON s.source_id = i.source_id AND s.tenant_id = i.tenant_id AND s.brand_id = "
                "i.brand_id WHERE i.item_id=:i AND i.tenant_id=:t AND i.brand_id=:b AND i.revoked_at IS NULL"),
                {"i": item_id, "t": t, "b": brand_id}).mappings().first()
        if row is None:
            raise SandboxError(404, "NOT_FOUND", "item not found")
        if row["processing_status"] == "quarantined":
            raise SandboxError(409, "ITEM_QUARANTINED", "a quarantined item (instruction-like text) is never promoted")
        if not row["for_ai"]:
            raise SandboxError(409, "AI_USE_NOT_ALLOWED", "nobody recorded that AI may read this source; knowledge of the brand is read by "
                               "AI. Record the permission first")
        if row["knowledge_chunk_id"] is not None:
            return {"item_id": item_id, "knowledge_chunk_id": str(row["knowledge_chunk_id"]),
                    "approval_state": "PENDING", "duplicate": True, "chunks": 0}
        now = self.clock()
        if row["processing_status"] == "archived" or (row["expires_at"] is not None and row["expires_at"] <= now):
            raise SandboxError(409, "ITEM_NOT_CURRENT", "this item ran out, or its publisher replaced it; it is not taken over any more")
        ed = row["extracted_data"] or {}
        # current news is knowledge only as long as the entry holds
        ttl = max(1, int((row["expires_at"] - now).total_seconds())) if ed.get("feed_host") and row["expires_at"] is not None else None
        topics = [str(x) for x in (ed.get("topics") or [])][:5]
        provenance = (f"Source: {row['source_name'] or 'manual item'} ({row['source_type'] or 'item'}; permission "
                      f"basis {row['permission_basis'] or 'not recorded'}); research item {item_id}; published "
                      f"{row['at'].date().isoformat()}; synthetic={'yes' if row['synthetic'] else 'no'}.")
        content = "\n\n".join(x for x in (row["title"], row["content"], provenance) if x)
        domain = "financial" if row["item_type"] in ("financial_data", "regulatory_change") else "general"
        mem = MemoryIntelligence(self.db, self.settings)
        try:
            res = mem.ingest(own_brand(self.db, p, brand_id), brand_id, content, source_kind="research",
                             source_ref=f"research_item:{item_id}",
                             origin="human", domain=domain, trusted=True, tags=("research", *topics), ttl_s=ttl,
                             synthetic=bool(row["synthetic"]), require_review=True)
        except AuthError:
            raise SandboxError(403, "FORBIDDEN", "knowledge ingestion refused for this principal") from None
        if res.tombstoned and not res.chunk_ids:
            raise SandboxError(409, "KNOWLEDGE_TOMBSTONED", "this content was revoked from brand knowledge before; a "
                               "human must reinstate it first")
        chunk = (res.chunk_ids[0] if res.chunk_ids
                 else (res.duplicates[0]["duplicate_of"] if res.duplicates else None))
        if chunk is None:
            raise SandboxError(409, "NOTHING_PROMOTED", "no knowledge chunk was produced")
        with self._scoped(p, brand_id) as conn:
            conn.execute(text("UPDATE research_items SET knowledge_chunk_id=:c, updated_at=:now WHERE item_id=:i AND "
                              "tenant_id=:t AND brand_id=:b"), {"c": str(chunk), "now": self.clock(), "i": item_id,
                                                               "t": t, "b": brand_id})
            self._audit(conn, p, brand_id, "intelligence.item_promoted", item_id,
                        {"item_id": item_id, "chunk_id": str(chunk), "chunks": len(res.chunk_ids),
                         "duplicate": not res.chunk_ids, "synthetic": bool(row["synthetic"])})
        return {"item_id": item_id, "knowledge_chunk_id": str(chunk), "approval_state": "PENDING",
                "duplicate": not res.chunk_ids, "chunks": len(res.chunk_ids)}

    # ---- Trend Signals ----

    def list_trends(self, p: Principal, brand_id: str, *, signal_type: str | None = None,
                    status: str = "active", limit: int = 20) -> list[dict[str, Any]]:
        with self._scoped(p, brand_id) as conn:
            where = "tenant_id=:t AND brand_id=:b AND status=:s"
            params: dict[str, Any] = {"t": p.scope.tenant_id, "b": brand_id, "s": status, "lim": limit}
            if signal_type:
                where += " AND signal_type=:st"
                params["st"] = signal_type
            rows = conn.execute(text(
                f"SELECT * FROM trend_signals WHERE {where} ORDER BY confidence DESC, created_at DESC LIMIT :lim"),
                params).mappings().all()
            return [_wire(r) for r in rows]

    # ---- Dashboard ----

    def dashboard(self, p: Principal, brand_id: str) -> dict[str, Any]:
        with self._scoped(p, brand_id) as conn:
            t, b = p.scope.tenant_id, brand_id
            now = self.clock()
            live = "tenant_id=:t AND brand_id=:b AND revoked_at IS NULL"

            comp_count = _scalar(conn, "SELECT count(*) FROM competitors WHERE tenant_id=:t AND brand_id=:b AND status='active'",
                                 {"t": t, "b": b})
            src_count = _scalar(conn, "SELECT count(*) FROM research_sources WHERE tenant_id=:t AND brand_id=:b", {"t": t, "b": b})
            active_src = _scalar(conn, "SELECT count(*) FROM research_sources WHERE tenant_id=:t AND brand_id=:b AND status='active'",
                                 {"t": t, "b": b})
            items_total = _scalar(conn, f"SELECT count(*) FROM research_items WHERE {live}", {"t": t, "b": b})
            items_24h = _scalar(conn, f"SELECT count(*) FROM research_items WHERE {live} AND created_at >= :since",
                                {"t": t, "b": b, "since": now - timedelta(hours=24)})
            items_7d = _scalar(conn, f"SELECT count(*) FROM research_items WHERE {live} AND created_at >= :since",
                               {"t": t, "b": b, "since": now - timedelta(days=7)})
            briefs = _scalar(conn, "SELECT count(*) FROM intelligence_briefs WHERE tenant_id=:t AND brand_id=:b", {"t": t, "b": b})
            trends = _scalar(conn, "SELECT count(*) FROM trend_signals WHERE tenant_id=:t AND brand_id=:b AND status='active'",
                             {"t": t, "b": b})
            quarantined = _scalar(conn, f"SELECT count(*) FROM research_items WHERE {live} AND "
                                  "processing_status='quarantined'", {"t": t, "b": b})
            synthetic = _scalar(conn, f"SELECT count(*) FROM research_items WHERE {live} AND synthetic", {"t": t, "b": b})
            runs_24h = _scalar(conn, "SELECT count(*) FROM research_collections WHERE tenant_id=:t AND brand_id=:b AND "
                               "created_at >= :since", {"t": t, "b": b, "since": now - timedelta(hours=24)})
            failed_7d = _scalar(conn, "SELECT count(*) FROM research_collections WHERE tenant_id=:t AND brand_id=:b AND "
                                "status='failed' AND created_at >= :since",
                                {"t": t, "b": b, "since": now - timedelta(days=7)})

            sentiment_rows = conn.execute(text(
                f"SELECT sentiment, count(*) as cnt FROM research_items WHERE {live} AND sentiment IS NOT NULL "
                "GROUP BY sentiment"), {"t": t, "b": b}).mappings().all()
            sentiment = {r["sentiment"]: r["cnt"] for r in sentiment_rows}
            topic_rows = conn.execute(text(
                "SELECT topic, count(*) AS cnt FROM research_items, "
                "jsonb_array_elements_text(COALESCE(extracted_data->'topics', '[]'::jsonb)) AS topic "
                f"WHERE {live} AND processing_status <> 'quarantined' AND COALESCE(published_at, created_at) >= :since "
                "GROUP BY topic ORDER BY cnt DESC, topic LIMIT 8"),
                {"t": t, "b": b, "since": now - timedelta(days=7)}).mappings().all()
            sources = conn.execute(text(
                "SELECT source_id, name, source_type, status, collector, fetch_interval_minutes, "
                "sandbox_interval_seconds, last_collected_at, error_count, schedule_state FROM research_sources "
                "WHERE tenant_id=:t AND brand_id=:b AND status <> 'revoked' ORDER BY name LIMIT 50"),
                {"t": t, "b": b}).mappings().all()
        health = [{"source_id": str(s["source_id"]), "name": s["name"], "source_type": s["source_type"],
                   "status": s["status"], "collector": s["collector"], "freshness": freshness_label(dict(s), now),
                   "last_collected_at": format_utc(s["last_collected_at"]) if s["last_collected_at"] else None,
                   "error_count": int(s["error_count"] or 0), "schedule_state": s["schedule_state"]}
                  for s in sources]
        fresh: dict[str, int] = {}
        for h in health:
            fresh[h["freshness"]] = fresh.get(h["freshness"], 0) + 1
        return IntelligenceDashboard(
            competitor_count=comp_count, source_count=src_count, active_sources=active_src,
            items_total=items_total, items_last_24h=items_24h, items_last_7d=items_7d,
            briefs_generated=briefs, active_trends=trends,
            top_topics=[{"topic": r["topic"], "label": topic_label(r["topic"]), "count": int(r["cnt"])}
                        for r in topic_rows],
            sentiment_distribution=sentiment, source_health=health,
            quarantined_items=quarantined, synthetic_items=synthetic, collections_last_24h=runs_24h,
            failed_collections_last_7d=failed_7d, freshness_counts=fresh,
        ).model_dump()


def _runwire(row: Any) -> dict[str, Any]:
    return {k: format_utc(v) if isinstance(v, datetime) else (str(v) if isinstance(v, uuid.UUID) else v)
            for k, v in dict(row).items()}


def _scalar(conn: Connection, sql: str, params: dict[str, Any]) -> int:
    row = conn.execute(text(sql), params).scalar()
    return int(row) if row else 0


def _json(obj: Any) -> str:
    return json.dumps(obj, default=str)

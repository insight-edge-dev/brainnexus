"""Platform connector store (migration 0021_platform_connectors; Final mission fm-5-connectors; pre-T00).

Deterministic code owns every decision here (never an agent): who may configure a channel, which credential
references are acceptable, OAuth state validity, work-order idempotency and state, receipt verification, retry vs
reconcile, and whether an import may be stored. Every write is audited (HMAC chain) in the same transaction.

Nothing is ever sent: work orders are ``PREPARED_HELD`` (``sent`` pinned false in the DB); receipts and imports are
``synthetic`` only (pinned in the DB) while live publishing is OFF and native data access is not authorized.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.analytics.native_b8e import FeedbackItem, NativeMetric, anonymize
from brain_nexus.config.settings import Settings
from brain_nexus.core import audit
from brain_nexus.core.authz import Principal, property_in_scope
from brain_nexus.core.contracts import EventStatus, format_utc
from brain_nexus.infra.db import Database
from brain_nexus.publishing.calendar import check_timezone, CalendarError
from brain_nexus.publishing.platforms import adapters, credentials as cred, formats, oauth
from brain_nexus.publishing.platforms import switches
from brain_nexus.publishing.platforms.descriptors import CLOSED_CODE, DESCRIPTORS, PlatformDenied, require_enabled
from brain_nexus.publishing.platforms.limits import RetryPolicy, youtube_quota_check

CONFIG_ROLES = frozenset({"publisher"})
WORK_ORDER_ROLES = frozenset({"publisher", "brand_editor"})
RECEIPT_ROLES = frozenset({"publisher"})
SHA = re.compile(r"^[0-9a-f]{64}$")
WA_URL = re.compile(r"^https://(www\.)?whatsapp\.com/channel/[A-Za-z0-9]{10,64}(/[0-9]{1,12})?$")
YT_URL = re.compile(r"^https://(www\.youtube\.com/(watch\?v=|shorts/)|youtu\.be/)[A-Za-z0-9_-]{11}$")
REASON_MAX = 1000
NOT_YOUR_CHANNEL = "this channel does not belong to your property: somebody who works for the whole brand sets it up"


class PlatformError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _iso(v: Any) -> Any:
    if isinstance(v, datetime):
        return format_utc(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


def _row(r: Any) -> dict[str, Any]:
    return {k: (list(v) if isinstance(v, (list, tuple)) else _iso(v)) for k, v in dict(r).items()}


def channel_catalog(brand_id: str) -> dict[str, dict[str, Any]]:
    from brain_nexus.sandbox.service import channels_for_brand  # the one sandbox channel catalog

    return {c["channel_id"]: c for c in channels_for_brand(brand_id)}


def _need(p: Principal, roles: frozenset[str], what: str, *, human: bool = True) -> None:
    if human and not p.human:
        raise PlatformError(403, "HUMAN_REQUIRED", f"{what} is a human action")
    if not p.roles & roles:
        raise PlatformError(403, "FORBIDDEN", f"{what} needs one of the roles {sorted(roles)}")


@dataclass
class PlatformStore:
    db: Database
    settings: Settings
    resolver: cred.CredentialResolver = field(default_factory=cred.NoVaultResolver)
    exchange: oauth.DisabledTokenExchange = field(default_factory=oauth.DisabledTokenExchange)
    retry: RetryPolicy = field(default_factory=RetryPolicy)

    # ---- helpers ---------------------------------------------------------------------------------------------
    def _audit(self, conn: Connection, tenant: str, brand: str, actor: str, event_type: str, ref: str,
               detail: dict[str, Any], ok: bool = True) -> None:
        env = audit.audit_envelope(
            tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=event_type, task_id=ref,
            correlation_id=ref, idempotency_key=f"{ref}:{event_type}:{uuid.uuid4()}", payload_ref=f"platform:{ref}",
            status=EventStatus.accepted if ok else EventStatus.rejected)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    def channel(self, brand_id: str, channel_id: str) -> dict[str, Any]:
        """The catalog channel, after the platform deny point (disabled/excluded/pending platforms refused)."""
        c = channel_catalog(brand_id).get(channel_id)
        if c is None:
            raise PlatformError(404, "CHANNEL_NOT_FOUND", "channel not found for this brand")
        try:
            require_enabled(c["platform"])
        except PlatformDenied as e:
            raise PlatformError(403, e.code, e.message) from None
        if c["platform"] not in ("whatsapp", "youtube"):  # Mission 48: their connection and their jobs stand in ``channel_store`` and the engine
            raise PlatformError(409, "OTHER_CONNECTION", f"{DESCRIPTORS[c['platform']].label} is connected with its account, not here")
        return c

    def _killed(self, conn: Connection, tenant: str, platform: str) -> bool:
        return conn.execute(text(
            "SELECT 1 FROM kill_switches WHERE enabled=false AND ((level='global' AND key='*')"
            " OR (level='tenant' AND key=:t) OR (level='brand' AND key=current_setting('app.brand_id', true))"
            " OR (level='platform' AND key=:pl))"), {"t": tenant, "pl": platform}
        ).first() is not None

    # ---- channel configuration -------------------------------------------------------------------------------
    _CFG = ("channel_id, platform, property_id, display_name, timezone, credential_refs, oauth_scopes,"
            " oauth_redirect_uri, publishing_method, manual_daily_capacity, live_enabled, version, updated_by,"
            " synthetic, updated_at")

    def configs(self, tenant: str, brand: str) -> list[dict[str, Any]]:
        with self.db.scoped(tenant, brand) as conn:
            rows = {r["channel_id"]: _row(r) for r in conn.execute(text(
                f"SELECT {self._CFG} FROM platform_channel_configs WHERE brand_id=:b"), {"b": brand}).mappings()}
        out = []
        for cid, c in channel_catalog(brand).items():
            if c["platform"] not in ("whatsapp", "youtube"):
                continue
            r = rows.get(cid)
            out.append(r | {"configured": True, "label": c["label"]} if r else {
                "channel_id": cid, "platform": c["platform"], "label": c["label"], "configured": False,
                "property_id": None, "display_name": c["label"], "timezone": "UTC", "credential_refs": {},
                "oauth_scopes": [], "oauth_redirect_uri": None,
                "publishing_method": DESCRIPTORS[c["platform"]].publishing_method, "manual_daily_capacity": None,
                "live_enabled": False, "version": 0, "updated_by": None, "synthetic": False, "updated_at": None})
        return out

    def config(self, tenant: str, brand: str, channel_id: str) -> dict[str, Any]:
        self.channel(brand, channel_id)
        return next(c for c in self.configs(tenant, brand) if c["channel_id"] == channel_id)

    def _own(self, p: Principal, brand: str, channel_id: str) -> None:
        """Mission 46: somebody limited to one property sets up and uses only its channels; one of no property is for people of the whole brand."""
        if not (property_in_scope(p, None) or property_in_scope(p, self.config(p.scope.tenant_id, brand, channel_id)["property_id"])):
            raise PlatformError(403, "SCOPE_DENIED", NOT_YOUR_CHANNEL)

    def set_config(self, p: Principal, brand: str, channel_id: str, body: dict[str, Any]) -> dict[str, Any]:
        _need(p, CONFIG_ROLES, "channel configuration")
        c = self.channel(brand, channel_id)
        self._own(p, brand, channel_id)
        if not property_in_scope(p, body.get("property_id")):
            raise PlatformError(403, "SCOPE_DENIED", NOT_YOUR_CHANNEL)
        platform = c["platform"]
        try:
            check_timezone(body["timezone"])
        except CalendarError as e:
            raise PlatformError(422, e.code, e.message) from None
        try:
            refs = cred.validate_refs(platform, body.get("credential_refs") or {})
        except cred.CredentialRefError as e:
            raise PlatformError(422, e.code, e.message) from None
        scopes, redirect = list(body.get("oauth_scopes") or []), body.get("oauth_redirect_uri")
        if platform == "whatsapp":
            if scopes or redirect:
                raise PlatformError(422, "OAUTH_NOT_SUPPORTED", "WhatsApp Channels has no OAuth publishing path")
        else:
            if body.get("manual_daily_capacity") is not None:
                raise PlatformError(422, "VALIDATION_FAILED", "manual_daily_capacity applies to WhatsApp only")
            try:
                scopes = oauth.validate_scopes(scopes) if scopes else []
                redirect = oauth.validate_redirect_uri(redirect) if redirect else None
            except oauth.OAuthError as e:
                raise PlatformError(e.status, e.code, e.message) from None
        prop = body.get("property_id")
        expected = int(body.get("expected_version", 0))
        with self.db.scoped(p.scope.tenant_id, brand) as conn:
            if prop is not None and conn.execute(text(
                    "SELECT 1 FROM properties WHERE property_id=:p AND brand_id=:b"), {"p": prop, "b": brand}
            ).first() is None:
                raise PlatformError(422, "PROPERTY_NOT_IN_BRAND", "property not found in this brand")
            cur = conn.execute(text("SELECT version FROM platform_channel_configs WHERE brand_id=:b AND channel_id=:c"
                                    " FOR UPDATE"), {"b": brand, "c": channel_id}).first()
            current = cur[0] if cur else 0
            if current != expected:
                raise PlatformError(409, "VERSION_CONFLICT", f"config is at version {current}, not {expected}")
            params = {"t": p.scope.tenant_id, "b": brand, "c": channel_id, "pl": platform, "p": prop,
                      "dn": body["display_name"], "tz": body["timezone"], "cr": json.dumps(refs), "sc": scopes,
                      "ru": redirect, "pm": DESCRIPTORS[platform].publishing_method,
                      "cap": body.get("manual_daily_capacity"), "v": current + 1, "u": p.actor_id}
            if cur is None:
                conn.execute(text(
                    "INSERT INTO platform_channel_configs (tenant_id, brand_id, channel_id, platform, property_id,"
                    " display_name, timezone, credential_refs, oauth_scopes, oauth_redirect_uri, publishing_method,"
                    " manual_daily_capacity, version, updated_by) VALUES (:t, :b, :c, :pl, :p, :dn, :tz,"
                    " CAST(:cr AS jsonb), :sc, :ru, :pm, :cap, :v, :u)"), params)
            else:
                conn.execute(text(
                    "UPDATE platform_channel_configs SET property_id=:p, display_name=:dn, timezone=:tz,"
                    " credential_refs=CAST(:cr AS jsonb), oauth_scopes=:sc, oauth_redirect_uri=:ru,"
                    " manual_daily_capacity=:cap, version=:v, updated_by=:u, updated_at=now()"
                    " WHERE brand_id=:b AND channel_id=:c"), params)
            change = {"display_name": body["display_name"], "timezone": body["timezone"], "property_id": prop,
                      "credential_kinds": sorted(refs), "oauth_scopes": scopes, "redirect_set": redirect is not None,
                      "manual_daily_capacity": body.get("manual_daily_capacity")}
            conn.execute(text("INSERT INTO platform_config_events (tenant_id, brand_id, channel_id, version, actor_id,"
                              " change) VALUES (:t, :b, :c, :v, :u, CAST(:ch AS jsonb))"),
                         {**params, "ch": json.dumps(change)})
            self._audit(conn, p.scope.tenant_id, brand, p.actor_id, "platform.config_set", channel_id,
                        {"version": current + 1, **change})
        return self.config(p.scope.tenant_id, brand, channel_id)

    def config_events(self, tenant: str, brand: str, channel_id: str) -> list[dict[str, Any]]:
        self.channel(brand, channel_id)
        with self.db.scoped(tenant, brand) as conn:
            return [_row(r) for r in conn.execute(text(
                "SELECT channel_id, version, actor_id, change, created_at FROM platform_config_events"
                " WHERE brand_id=:b AND channel_id=:c ORDER BY seq DESC LIMIT 200"),
                {"b": brand, "c": channel_id}).mappings()]

    # ---- OAuth preparation (YouTube) ------------------------------------------------------------------------
    def oauth_start(self, p: Principal, brand: str, channel_id: str) -> dict[str, Any]:
        _need(p, CONFIG_ROLES, "OAuth connection")
        c = self.channel(brand, channel_id)
        self._own(p, brand, channel_id)
        if not DESCRIPTORS[c["platform"]].oauth_supported:
            raise PlatformError(422, "OAUTH_NOT_SUPPORTED", "this platform has no OAuth publishing path")
        cfg = self.config(p.scope.tenant_id, brand, channel_id)
        if not cfg["configured"] or "oauth_client_id" not in cfg["credential_refs"]:
            raise PlatformError(409, "CREDENTIAL_REF_MISSING", "configure the oauth_client_id vault reference first")
        if not cfg["oauth_scopes"] or not cfg["oauth_redirect_uri"]:
            raise PlatformError(409, "OAUTH_CONFIG_INCOMPLETE", "configure scopes and a redirect URI first")
        pk, state = oauth.pkce_pair(), oauth.new_state()
        sid = uuid.uuid4()
        expires = datetime.now(timezone.utc) + timedelta(seconds=oauth.STATE_TTL_SECONDS)
        with self.db.scoped(p.scope.tenant_id, brand) as conn:
            conn.execute(text(
                "INSERT INTO platform_oauth_states (state_id, tenant_id, brand_id, channel_id, platform, state_sha256,"
                " code_challenge, code_verifier, scopes, redirect_uri, created_by, expires_at)"
                " VALUES (:i, :t, :b, :c, 'youtube', :sh, :ch, :v, :sc, :ru, :u, :e)"),
                {"i": sid, "t": p.scope.tenant_id, "b": brand, "c": channel_id, "sh": oauth.state_hash(state),
                 "ch": pk.challenge, "v": pk.verifier, "sc": cfg["oauth_scopes"], "ru": cfg["oauth_redirect_uri"],
                 "u": p.actor_id, "e": expires})
            self._audit(conn, p.scope.tenant_id, brand, p.actor_id, "platform.oauth_started", channel_id,
                        {"state_id": str(sid), "scopes": cfg["oauth_scopes"]})
        return {"state_id": str(sid), "channel_id": channel_id, "state": state, "code_challenge": pk.challenge,
                "code_challenge_method": "S256", "scopes": cfg["oauth_scopes"],
                "redirect_uri": cfg["oauth_redirect_uri"], "expires_at": format_utc(expires),
                "authorization_url_template": oauth.authorization_url_template(
                    redirect_uri=cfg["oauth_redirect_uri"], scopes=cfg["oauth_scopes"], state=state,
                    challenge=pk.challenge),
                "client_id_ref": cfg["credential_refs"]["oauth_client_id"], "client_id_resolved": False,
                "exchange_enabled": False, "token_stored": False}

    def oauth_callback(self, p: Principal, brand: str, channel_id: str, *, state: str, code: str | None,
                       error: str | None) -> dict[str, Any]:
        _need(p, CONFIG_ROLES, "OAuth connection")
        self.channel(brand, channel_id)
        self._own(p, brand, channel_id)
        with self.db.scoped(p.scope.tenant_id, brand) as conn:
            row = conn.execute(text(
                "SELECT state_id, brand_id, channel_id, code_verifier, redirect_uri, expires_at > now() AS live,"
                " consumed_at FROM platform_oauth_states WHERE state_sha256=:h FOR UPDATE"),
                {"h": oauth.state_hash(state)}).mappings().first()
            if row is None or row["brand_id"] != brand:
                raise PlatformError(400, "OAUTH_STATE_INVALID", "unknown OAuth state")
            if row["consumed_at"] is not None:
                raise PlatformError(409, "OAUTH_STATE_REPLAYED", "OAuth state already used (single use)")
            if row["channel_id"] != channel_id:
                outcome = "MISMATCH"
            elif not row["live"]:
                outcome = "EXPIRED"
            elif error is not None or not code:
                outcome = "DENIED_BY_USER"
            else:
                outcome = "EXCHANGE_DISABLED"
            conn.execute(text("UPDATE platform_oauth_states SET consumed_at=now(), outcome=:o WHERE state_id=:i"),
                         {"o": outcome, "i": row["state_id"]})
            self._audit(conn, p.scope.tenant_id, brand, p.actor_id, "platform.oauth_callback", channel_id,
                        {"state_id": str(row["state_id"]), "outcome": outcome}, ok=False)
            verifier, redirect = row["code_verifier"], row["redirect_uri"]
        if outcome == "MISMATCH":
            raise PlatformError(400, "OAUTH_STATE_MISMATCH", "OAuth state belongs to another channel")
        if outcome == "EXPIRED":
            raise PlatformError(400, "OAUTH_STATE_EXPIRED", "OAuth state expired")
        if outcome == "DENIED_BY_USER":
            raise PlatformError(400, "OAUTH_DENIED", "authorization was not granted")
        try:  # never reaches a network: the only exchange shipped is disabled
            self.exchange.exchange(code=code or "", verifier=verifier, redirect_uri=redirect)
        except oauth.OAuthError as e:
            raise PlatformError(e.status, e.code, e.message) from None
        raise PlatformError(409, "OAUTH_EXCHANGE_DISABLED", "token exchange disabled")  # pragma: no cover

    def oauth_status(self, tenant: str, brand: str, channel_id: str) -> dict[str, Any]:
        with self.db.scoped(tenant, brand) as conn:
            r = conn.execute(text(
                "SELECT state_id, outcome, consumed_at, expires_at, created_at FROM platform_oauth_states"
                " WHERE brand_id=:b AND channel_id=:c ORDER BY created_at DESC LIMIT 1"),
                {"b": brand, "c": channel_id}).mappings().first()
        return {"connected": False, "token_stored": False, "exchange_enabled": False,
                "last_attempt_outcome": (r["outcome"] or ("PENDING" if r["consumed_at"] is None else None)) if r
                else None}

    # ---- work orders ----------------------------------------------------------------------------------------
    _WO = ("work_order_id, channel_id, platform, idempotency_key, request_sha256, asset_sha256, intent_id, method,"
           " prepared_request, format_verdict, state, attempts, max_attempts, last_failure, sent, created_by,"
           " synthetic, created_at, updated_at")

    def validate_content(self, platform: str, content: dict[str, Any]) -> formats.FormatResult:
        try:
            if platform == "youtube":
                return formats.validate_youtube(formats.YouTubeMetadata.model_validate(content))
            if platform in ("telegram", "facebook"):
                return formats.validate_channel_post(platform, formats.ChannelPost.model_validate(content))
            return formats.validate_whatsapp(formats.WhatsAppUpdate.model_validate(content))
        except ValidationError as e:
            raise PlatformError(422, "VALIDATION_FAILED", "content does not match the platform content contract",
                                {"errors": [str(x.get("msg")) for x in e.errors()][:20]}) from None
        except PlatformDenied as e:
            raise PlatformError(403, e.code, e.message) from None

    def work_order(self, tenant: str, brand: str, work_order_id: str) -> dict[str, Any]:
        try:
            wid = uuid.UUID(work_order_id)
        except ValueError:
            raise PlatformError(404, "NOT_FOUND", "work order not found") from None
        with self.db.scoped(tenant, brand) as conn:
            r = conn.execute(text(f"SELECT {self._WO} FROM platform_work_orders WHERE work_order_id=:w"
                                  " AND brand_id=:b"), {"w": wid, "b": brand}).mappings().first()
            if r is None:
                raise PlatformError(404, "NOT_FOUND", "work order not found")
            rc = [_row(x) for x in conn.execute(text(
                "SELECT receipt_id, kind, placement_url, asset_sha256, observed_at, failure_code, verdict, recorded_by,"
                " recorded_human, note, synthetic, created_at FROM platform_receipts WHERE work_order_id=:w"
                " ORDER BY seq"), {"w": wid}).mappings()]
        return _row(r) | {"receipts": rc}

    def work_orders(self, tenant: str, brand: str, channel_id: str | None = None,
                    limit: int = 100) -> list[dict[str, Any]]:
        q = f"SELECT {self._WO} FROM platform_work_orders WHERE brand_id=:b"
        if channel_id:
            q += " AND channel_id=:c"
        with self.db.scoped(tenant, brand) as conn:
            return [_row(r) | {"receipts": []} for r in conn.execute(
                text(q + " ORDER BY created_at DESC LIMIT :l"),
                {"b": brand, "c": channel_id, "l": max(1, min(limit, 500))}).mappings()]

    def create_work_order(self, p: Principal, brand: str, *, idempotency_key: str, channel_id: str,
                          asset_sha256: str, content: dict[str, Any], intent_id: str | None) -> tuple[bool, dict]:
        """Returns (created, view). Same key + same request -> the existing order (never a second one)."""
        _need(p, WORK_ORDER_ROLES, "a publication work order", human=False)
        c = self.channel(brand, channel_id)
        self._own(p, brand, channel_id)
        platform = c["platform"]
        if not SHA.match(asset_sha256):
            raise PlatformError(422, "VALIDATION_FAILED", "asset_sha256 is 64 lowercase hex characters")
        req_hash = _sha({"channel_id": channel_id, "asset_sha256": asset_sha256, "content": content,
                         "intent_id": intent_id})
        with self.db.scoped(p.scope.tenant_id, brand) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('platform_wo:' || :t || ':' || :k))"),
                         {"t": p.scope.tenant_id, "k": idempotency_key})
            prior = conn.execute(text("SELECT work_order_id, request_sha256, brand_id FROM platform_work_orders"
                                      " WHERE idempotency_key=:k"), {"k": idempotency_key}).first()
        if prior is not None:
            if prior[1] != req_hash or prior[2] != brand:
                raise PlatformError(409, "IDEMPOTENCY_CONFLICT", "idempotency key reused with a different request")
            return False, self.work_order(p.scope.tenant_id, brand, str(prior[0]))
        verdict = self.validate_content(platform, content)
        if verdict.verdict == "INVALID":
            raise PlatformError(422, "FORMAT_INVALID", "content fails the platform format rules",
                                {"issues": [i.model_dump() for i in verdict.issues]})
        if platform == "youtube":
            prepared = adapters.prepare_youtube(formats.YouTubeMetadata.model_validate(content),
                                                asset_sha256=asset_sha256, channel_id=channel_id)
            if (m := formats.YouTubeMetadata.model_validate(content)).publish_at is not None:
                prepared["quota_check"] = youtube_quota_check([("videos.insert", m.publish_at)])
        else:
            u = formats.WhatsAppUpdate.model_validate(content)
            if u.media_sha256 is not None and u.media_sha256 != asset_sha256:
                raise PlatformError(422, "ASSET_HASH_MISMATCH", "media_sha256 must equal asset_sha256")
            prepared = adapters.prepare_whatsapp_manual(u, asset_sha256=asset_sha256, channel_id=channel_id,
                                                        channel_label=c["label"])
        wid = uuid.uuid4()
        try:
            with self.db.scoped(p.scope.tenant_id, brand) as conn:
                if self._killed(conn, p.scope.tenant_id, platform):
                    raise PlatformError(423, "KILL_SWITCH", "a kill switch stops this platform/tenant")
                if (why := switches.closed(conn, p.scope.tenant_id, platform)):
                    raise PlatformError(403, CLOSED_CODE, why)
                cap = conn.execute(text("SELECT manual_daily_capacity, timezone FROM platform_channel_configs"
                                        " WHERE brand_id=:b AND channel_id=:c"), {"b": brand, "c": channel_id}).first()
                if cap is not None and cap[0] is not None:  # manual admin capacity (owner-set), channel-local day
                    used = conn.execute(text(
                        "SELECT count(*) FROM platform_work_orders WHERE brand_id=:b AND channel_id=:c"
                        " AND state <> 'CANCELLED' AND (created_at AT TIME ZONE :tz)::date = (now() AT TIME ZONE"
                        " :tz)::date"), {"b": brand, "c": channel_id, "tz": cap[1]}).scalar_one()
                    if used >= cap[0]:
                        raise PlatformError(429, "MANUAL_CAPACITY_EXCEEDED",
                                            f"manual admin capacity of {cap[0]} work orders/day reached on this channel")
                iid = None
                if intent_id is not None:
                    try:
                        iid = uuid.UUID(intent_id)
                    except ValueError:
                        raise PlatformError(422, "VALIDATION_FAILED", "intent_id is a UUID") from None
                    it = conn.execute(text("SELECT channel_id, asset_sha256, state FROM schedule_intents"
                                           " WHERE intent_id=:i AND brand_id=:b"), {"i": iid, "b": brand}).first()
                    if it is None:
                        raise PlatformError(404, "INTENT_NOT_FOUND", "schedule intent not found in this brand")
                    if it[0] != channel_id or it[1] != asset_sha256:
                        raise PlatformError(409, "INTENT_MISMATCH", "schedule intent is for another channel/asset")
                    if it[2] != "PREPARED":
                        raise PlatformError(409, "INTENT_NOT_PREPARED", f"schedule intent is {it[2]}")
                conn.execute(text(
                    "INSERT INTO platform_work_orders (work_order_id, tenant_id, brand_id, channel_id, platform,"
                    " idempotency_key, request_sha256, asset_sha256, intent_id, method, prepared_request,"
                    " format_verdict, state, created_by) VALUES (:w, :t, :b, :c, :pl, :k, :h, :a, :i, :m,"
                    " CAST(:pr AS jsonb), :fv, 'PREPARED_HELD', :u)"),
                    {"w": wid, "t": p.scope.tenant_id, "b": brand, "c": channel_id, "pl": platform,
                     "k": idempotency_key, "h": req_hash, "a": asset_sha256, "i": iid, "m": prepared["method"],
                     "pr": json.dumps(prepared, default=str), "fv": verdict.verdict, "u": p.actor_id})
                self._audit(conn, p.scope.tenant_id, brand, p.actor_id, "platform.work_order_prepared", str(wid),
                            {"channel_id": channel_id, "platform": platform, "asset_sha256": asset_sha256,
                             "sent": False})
        except IntegrityError:
            raise PlatformError(409, "IDEMPOTENCY_CONFLICT", "concurrent work order with the same key") from None
        return True, self.work_order(p.scope.tenant_id, brand, str(wid))

    def dispatch(self, p: Principal, brand: str, work_order_id: str) -> dict[str, Any]:
        """The send entry point: always refused (adapters disabled; live OFF). Audited; state unchanged."""
        _need(p, RECEIPT_ROLES, "publication dispatch")
        wo = self.work_order(p.scope.tenant_id, brand, work_order_id)
        self._own(p, brand, wo["channel_id"])
        try:
            adapters.adapter_for(wo["platform"]).send(wo["prepared_request"])
        except adapters.AdapterRefused as e:
            with self.db.scoped(p.scope.tenant_id, brand) as conn:
                self._audit(conn, p.scope.tenant_id, brand, p.actor_id, "platform.dispatch_refused", work_order_id,
                            {"code": e.code}, ok=False)
            raise PlatformError(409, e.code, e.message) from None
        raise PlatformError(409, "LIVE_PUBLISHING_OFF", "live publishing is OFF")  # pragma: no cover

    def record_receipt(self, p: Principal, brand: str, work_order_id: str, body: dict[str, Any]) -> dict[str, Any]:
        _need(p, RECEIPT_ROLES, "a publication receipt")
        if not body.get("synthetic", False):
            raise PlatformError(409, "LIVE_PUBLISHING_OFF", "a real publication receipt cannot be recorded while "
                                "live publishing is OFF (production HOLD; T47/T50/T51 pending)")
        wo = self.work_order(p.scope.tenant_id, brand, work_order_id)
        self.channel(brand, wo["channel_id"])
        self._own(p, brand, wo["channel_id"])
        if wo["state"] in ("RECEIPT_RECORDED", "CANCELLED", "FAILED_TERMINAL"):
            raise PlatformError(409, "WORK_ORDER_CLOSED", f"work order is {wo['state']}; no further receipt")
        if wo["state"] == "FAILED_RETRYABLE":
            raise PlatformError(409, "WORK_ORDER_NOT_REQUEUED", "requeue the work order before a new attempt")
        kind = body["kind"]
        observed = body["observed_at"]
        if observed.tzinfo is None:
            raise PlatformError(422, "VALIDATION_FAILED", "observed_at needs a timezone")
        created = datetime.fromisoformat(wo["created_at"].replace("Z", "+00:00"))
        if observed > datetime.now(timezone.utc) + timedelta(minutes=5) or observed < created - timedelta(minutes=5):
            raise PlatformError(422, "OBSERVED_AT_OUT_OF_RANGE", "observed_at is before the work order or in the future")
        url, fcode = body.get("placement_url"), body.get("failure_code")
        if kind == "PUBLISHED":
            if fcode is not None or not url:
                raise PlatformError(422, "VALIDATION_FAILED", "a PUBLISHED receipt has a placement_url, no failure")
            rx = YT_URL if wo["platform"] == "youtube" else WA_URL
            if not rx.match(url) or urlsplit(url).username:
                raise PlatformError(422, "PLACEMENT_URL_INVALID", f"not a {wo['platform']} placement URL")
            verdict = "MATCHED" if body["asset_sha256"] == wo["asset_sha256"] else "MISMATCH"
            new_state = "RECEIPT_RECORDED" if verdict == "MATCHED" else "RECONCILE_REQUIRED"
            decision = None
        else:
            if url is not None or not fcode:
                raise PlatformError(422, "VALIDATION_FAILED", "a FAILED receipt has a failure_code, no placement_url")
            verdict = "FAILURE_RECORDED"
            decision = self.retry.decide(fcode, wo["attempts"] + 1, seed=work_order_id)
            new_state = {"RETRY": "FAILED_RETRYABLE", "STOP": "FAILED_TERMINAL",
                         "RECONCILE": "RECONCILE_REQUIRED"}[decision["action"]]
        rid = uuid.uuid4()
        with self.db.scoped(p.scope.tenant_id, brand) as conn:
            st = conn.execute(text("SELECT state FROM platform_work_orders WHERE work_order_id=:w FOR UPDATE"),
                              {"w": uuid.UUID(work_order_id)}).scalar_one()
            if st != wo["state"]:
                raise PlatformError(409, "CONCURRENT_UPDATE", "work order changed; reload")
            conn.execute(text(
                "INSERT INTO platform_receipts (receipt_id, tenant_id, brand_id, work_order_id, channel_id, platform,"
                " kind, placement_url, asset_sha256, observed_at, failure_code, verdict, recorded_by, recorded_human,"
                " note, synthetic) VALUES (:r, :t, :b, :w, :c, :pl, :k, :u, :a, :o, :f, :v, :by, :h, :n, true)"),
                {"r": rid, "t": p.scope.tenant_id, "b": brand, "w": uuid.UUID(work_order_id), "c": wo["channel_id"],
                 "pl": wo["platform"], "k": kind, "u": url, "a": body["asset_sha256"], "o": observed, "f": fcode,
                 "v": verdict, "by": p.actor_id, "h": p.human, "n": body.get("note")})
            conn.execute(text(
                "UPDATE platform_work_orders SET state=:s, attempts=attempts+1, last_failure=:f, updated_at=now()"
                " WHERE work_order_id=:w"), {"s": new_state, "f": fcode, "w": uuid.UUID(work_order_id)})
            self._audit(conn, p.scope.tenant_id, brand, p.actor_id, "platform.receipt_recorded", work_order_id,
                        {"kind": kind, "verdict": verdict, "state": new_state, "synthetic": True})
        out = self.work_order(p.scope.tenant_id, brand, work_order_id)
        return out | {"retry_decision": decision}

    def requeue(self, p: Principal, brand: str, work_order_id: str, *, reconciled_not_published: bool,
                reason: str) -> dict[str, Any]:
        _need(p, RECEIPT_ROLES, "a work order requeue")
        wo = self.work_order(p.scope.tenant_id, brand, work_order_id)
        self._own(p, brand, wo["channel_id"])
        if wo["state"] == "RECONCILE_REQUIRED" and not reconciled_not_published:
            raise PlatformError(409, "RECONCILIATION_REQUIRED", "confirm the update was NOT published before a "
                                "new attempt (unknown side effect: never a blind retry)")
        if wo["state"] not in ("FAILED_RETRYABLE", "RECONCILE_REQUIRED"):
            raise PlatformError(409, "NOT_REQUEUEABLE", f"work order is {wo['state']}")
        if wo["attempts"] >= wo["max_attempts"]:
            raise PlatformError(409, "MAX_ATTEMPTS", "maximum attempts reached")
        return self._move(p, brand, work_order_id, wo["state"], "PREPARED_HELD", "platform.work_order_requeued",
                          reason)

    def cancel(self, p: Principal, brand: str, work_order_id: str, reason: str) -> dict[str, Any]:
        _need(p, WORK_ORDER_ROLES, "a work order cancellation", human=False)
        wo = self.work_order(p.scope.tenant_id, brand, work_order_id)
        self._own(p, brand, wo["channel_id"])
        if wo["state"] in ("RECEIPT_RECORDED", "CANCELLED"):
            raise PlatformError(409, "WORK_ORDER_CLOSED", f"work order is {wo['state']}")
        return self._move(p, brand, work_order_id, wo["state"], "CANCELLED", "platform.work_order_cancelled", reason)

    def _move(self, p: Principal, brand: str, wid: str, old: str, new: str, ev: str, reason: str) -> dict[str, Any]:
        with self.db.scoped(p.scope.tenant_id, brand) as conn:
            n = conn.execute(text("UPDATE platform_work_orders SET state=:n, updated_at=now() WHERE work_order_id=:w"
                                  " AND state=:o"), {"n": new, "o": old, "w": uuid.UUID(wid)}).rowcount
            if n != 1:
                raise PlatformError(409, "CONCURRENT_UPDATE", "work order changed; reload")
            self._audit(conn, p.scope.tenant_id, brand, p.actor_id, ev, wid,
                        {"from": old, "to": new, "reason": reason[:REASON_MAX]})
        return self.work_order(p.scope.tenant_id, brand, wid)

    # ---- recorded imports (analytics / feedback) ------------------------------------------------------------
    def record_import(self, p: Principal, brand: str, body: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        _need(p, WORK_ORDER_ROLES, "a recorded import")
        c = self.channel(brand, body["channel_id"])
        self._own(p, brand, body["channel_id"])
        if not body.get("synthetic", False):
            raise PlatformError(409, "NATIVE_DATA_NOT_AUTHORIZED", "native analytics/feedback access is not "
                                "authorized; only synthetic fixtures may be recorded (flagged synthetic)")
        kind, rows = body["kind"], body["rows"]
        if not 1 <= len(rows) <= 500:
            raise PlatformError(422, "VALIDATION_FAILED", "1..500 rows")
        removed = 0
        clean: list[dict[str, Any]] = []
        try:
            for r in rows:
                if kind == "analytics":
                    m = NativeMetric.model_validate({**r, "synthetic": True})
                    clean.append(m.model_dump())
                else:
                    t, n = anonymize(str(r.get("text", "")))
                    removed += n
                    clean.append(FeedbackItem.model_validate({**r, "text": t, "synthetic": True}).model_dump())
        except ValidationError as e:
            raise PlatformError(422, "VALIDATION_FAILED", "import rows do not match the contract",
                                {"errors": [str(x.get("msg")) for x in e.errors()][:20]}) from None
        if body["period_end"] < body["period_start"]:
            raise PlatformError(422, "VALIDATION_FAILED", "period_end before period_start")
        sha = _sha({"kind": kind, "period": [str(body["period_start"]), str(body["period_end"])], "rows": clean})
        iid = uuid.uuid4()
        with self.db.scoped(p.scope.tenant_id, brand) as conn:
            prior = conn.execute(text(
                "SELECT import_id FROM platform_imports WHERE brand_id=:b AND channel_id=:c AND kind=:k"
                " AND content_sha256=:h"), {"b": brand, "c": c["channel_id"], "k": kind, "h": sha}).first()
            if prior is not None:
                return False, self._import_view(conn, prior[0])
            conn.execute(text(
                "INSERT INTO platform_imports (import_id, tenant_id, brand_id, channel_id, platform, kind, period_start,"
                " period_end, rows, row_count, removed_pii, content_sha256, recorded_by, synthetic) VALUES (:i, :t,"
                " :b, :c, :pl, :k, :ps, :pe, CAST(:r AS jsonb), :n, :rm, :h, :u, true)"),
                {"i": iid, "t": p.scope.tenant_id, "b": brand, "c": c["channel_id"], "pl": c["platform"], "k": kind,
                 "ps": body["period_start"], "pe": body["period_end"], "r": json.dumps(clean), "n": len(clean),
                 "rm": removed, "h": sha, "u": p.actor_id})
            self._audit(conn, p.scope.tenant_id, brand, p.actor_id, "platform.import_recorded", str(iid),
                        {"kind": kind, "rows": len(clean), "synthetic": True})
            return True, self._import_view(conn, iid)

    @staticmethod
    def _import_view(conn: Connection, iid: Any) -> dict[str, Any]:
        r = conn.execute(text(
            "SELECT import_id, channel_id, platform, kind, period_start, period_end, rows, row_count, removed_pii,"
            " content_sha256, recorded_by, synthetic, created_at FROM platform_imports WHERE import_id=:i"),
            {"i": iid}).mappings().one()
        return _row(r)

    def imports(self, tenant: str, brand: str, *, channel_id: str | None = None, kind: str | None = None,
                limit: int = 100) -> list[dict[str, Any]]:
        q = ("SELECT import_id, channel_id, platform, kind, period_start, period_end, rows, row_count, removed_pii,"
             " content_sha256, recorded_by, synthetic, created_at FROM platform_imports WHERE brand_id=:b")
        if channel_id:
            q += " AND channel_id=:c"
        if kind:
            q += " AND kind=:k"
        with self.db.scoped(tenant, brand) as conn:
            return [_row(r) for r in conn.execute(text(q + " ORDER BY seq DESC LIMIT :l"),
                                                  {"b": brand, "c": channel_id, "k": kind,
                                                   "l": max(1, min(limit, 500))}).mappings()]

    # ---- health / readiness ---------------------------------------------------------------------------------
    def health(self, tenant: str, brand: str) -> list[dict[str, Any]]:
        out = []
        with self.db.scoped(tenant, brand) as conn:
            counts = {(r[0], r[1]): r[2] for r in conn.execute(text(
                "SELECT channel_id, state, count(*) FROM platform_work_orders WHERE brand_id=:b"
                " GROUP BY channel_id, state"), {"b": brand})}
            killed = {pl: self._killed(conn, tenant, pl) for pl in ("whatsapp", "youtube")}
        for cfg in self.configs(tenant, brand):
            pl = cfg["platform"]
            refs = cred.ref_status(pl, cfg["credential_refs"], self.resolver)
            blockers = []
            if not cfg["configured"]:
                blockers.append({"code": "CHANNEL_NOT_CONFIGURED", "dependency": "channel configuration by a human "
                                 "publisher"})
            for s in refs:
                if s["status"] != "RESOLVABLE":
                    blockers.append({"code": f"CREDENTIAL_{s['status']}",
                                     "dependency": f"{s['kind']} in the vault (reference name only here)"})
            if pl == "youtube":
                oa = self.oauth_status(tenant, brand, cfg["channel_id"])
                blockers.append({"code": "OAUTH_NOT_CONNECTED", "dependency": "authorized Google OAuth client + "
                                 "channel owner consent; token exchange disabled"})
            else:
                oa = None
                blockers.append({"code": "NO_OFFICIAL_CHANNELS_API", "dependency": "manual channel admin access "
                                 "(private); publishing is a manual work order"})
            if killed[pl]:
                blockers.append({"code": "KILL_SWITCH", "dependency": "kill switch release by an authorized human"})
            blockers.append({"code": "LIVE_PUBLISHING_OFF", "dependency": "T19 -> T47 -> T50 named human GO -> T51"})
            wo = [{"state": s, "count": n} for (cid, s), n in sorted(counts.items()) if cid == cfg["channel_id"]]
            out.append({"channel_id": cfg["channel_id"], "platform": pl, "label": cfg["label"],
                        "configured": cfg["configured"], "adapter": "DISABLED", "publishing_method":
                        DESCRIPTORS[pl].publishing_method, "credentials": refs, "oauth": oa,
                        "kill_switch_engaged": killed[pl], "work_orders": wo, "analytics_source": "DISABLED",
                        "feedback_source": "DISABLED", "live_enabled": False,
                        "readiness": "PREPARATION_READY" if cfg["configured"] else "NOT_CONFIGURED",
                        "blockers": blockers})
        return out


__all__ = ["PlatformStore", "PlatformError", "channel_catalog"]

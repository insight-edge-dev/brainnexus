"""Cloudinary as the managed media store and delivery provider (Mission 41 lane B, operator OP-12; sandbox, pre-T00).

Ships disabled. Selected only with ``BN_MEDIA_STORE_BACKEND=cloudinary`` AND a live, human-recorded activation for
provider ``cloudinary`` (``provider_activation_records``: OWNER_VERIFY of this store's config hash, PROVIDER_APPROVE
of ``cloudinary-media-store``, an independent BILLING_APPROVE and a GO; ``./dev.sh cloudinary owner-verify|authorize|
billing-approve|go``). Without it construction raises ``CloudinaryNotAuthorized`` (``CLOUDINARY_NOT_AUTHORIZED``) and
nothing falls back silently to another store. Tests inject ``httpx.MockTransport``; no test reaches Cloudinary.

PostgreSQL stays authoritative for ownership, metadata, versions, provenance and authorization (``media_assets``,
``media_storage_objects`` (migration 0041), ``media_asset_events``). This module holds:

* **Identity.** Bytes live under an immutable, content-addressed public ID ``<root>/<env>/<tenant>/<brand>/<sha256>``
  uploaded with ``overwrite=false``; asset identity = public ID + version + sha256 (+ resource and delivery type).
  An expiring delivery URL is never persisted. Folders, tags and context are never security; the context carries only
  non-confidential identifiers (content hash, media kind, synthetic flag).
* **Uploads.** Server-side signed uploads (``api_signature``: the documented algorithm), ``image`` / ``video`` (also
  audio) / ``raw`` resource types, chunked uploads above the configured threshold, idempotency by content hash (an
  indexed asset is never uploaded twice; ``existing`` responses are verified by etag), bounded retries with full-jitter
  backoff, HTTP 420/429 honoured. An upload whose outcome is unknown (timeout after send, 5xx) is **reconciled by an
  Admin API lookup** (size + etag = MD5 of the bytes) before any retry: never a blind re-upload loop.
* **Delivery.** Confidential media is stored ``authenticated`` by default (the docs: original AND derived versions need
  a signed URL; ``private`` leaves derived versions public unless Strict Transformations is on, so it is refused unless
  the owner confirms that). Bytes reach clients through the backend's authorized routes (Range kept there); the
  store fetches them with a short-lived signed private download URL, verifies the sha256 and keeps a hash-verified
  local read cache. An optional client URL (``download_url``) is issued only when the owner-verified config enables it,
  after the caller's DB/RLS check, with a TTL <= ``max_download_url_ttl_s`` (<= 300 s); it is returned once, never
  stored and never logged.
* **Accounting.** Uploads, deliveries, client URLs and purges become usage lines of the existing real-provider usage
  ledger (``staging_usage_records``, NON_BILLABLE; RESERVED -> SETTLED | UNCERTAIN -> RECONCILED | RELEASED) through
  the governor; prices are ``PENDING_OWNER`` (cost UNKNOWN, never invented). Processes without database access
  journal lines locally (``_usage/pending``); ``cloudinary_ops.ingest_usage`` loads them (idempotent).
* **Index.** The ``StoredAsset`` metadata, provider object records, upload journals, media-job journals and the read
  cache live in a local index (``BN_MEDIA_CLOUDINARY_INDEX_DIR``, default ``<BN_MEDIA_STORE_DIR>/_cloudinary``) shared
  by the API and the workers like the local store's volume. ``delete`` only forgets an index entry: a remote object is
  removed only by the audited operator purge (``purge_object`` via ``./dev.sh cloudinary purge``).
* **Secrets.** ``CLOUDINARY_CLOUD_NAME``, ``CLOUDINARY_API_KEY`` and ``CLOUDINARY_API_SECRET`` are read by name from
  the environment the config layer bootstrapped (``config/environment.py``), held as ``SecretStr`` and never put into
  a repr, a log line, an exception or a report (no value, prefix, length or hash). Requests go straight to the
  transport (``handle_request``), so the httpx client's request logging never sees a URL.

Documentation pages used (read 2026-12-24; no API endpoint was called):

* signatures ............. https://cloudinary.com/documentation/authentication_signatures
* upload API ............. https://cloudinary.com/documentation/image_upload_api_reference_upload
* chunked upload ......... https://cloudinary.com/documentation/upload_images#chunked_asset_upload
* delivery types + private download URL
                           https://cloudinary.com/documentation/control_access_to_media
* Admin API (auth, 420 rate limit, headers, errors, pagination)
                           https://cloudinary.com/documentation/admin_api_overview
* resource lookup ........ https://cloudinary.com/documentation/admin_api_resources_get_details_of_a_single_resource_by_public_id
* resource listing ....... https://cloudinary.com/documentation/admin_api_resources_get_resources
* resource deletion ...... https://cloudinary.com/documentation/admin_api_resources_delete_resources_by_public_id
* ping ................... https://cloudinary.com/documentation/admin_api_ping

Not verified against the live API (no real call was made): the ``format`` parameter for ``raw`` downloads (the docs
give no guidance; it is omitted as the SDKs drop empty parameters), whether the download endpoint answers with a
redirect (one validated ``*.cloudinary.com`` hop is followed) and idempotent re-sending of an intermediate chunk.
"""

from __future__ import annotations

import base64
import email.utils
import hashlib
import hmac
import json
import logging
import os
import random
import re
import secrets
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import urlencode, urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from brain_nexus.connectors.gateway_policy import real_execution_enabled
from brain_nexus.connectors.provider_types import MediaAssetRef, MediaKind
from brain_nexus.media.inspect import MediaInfo, inspect_bytes
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import (
    _SCOPE_ID,
    _SHA,
    MAX_ASSET_BYTES,
    AssetCorrupted,
    AssetNotFound,
    MediaStoreError,
    StoredAsset,
    StoreScopeError,
    _check,
    write_json_atomic,
)

log = logging.getLogger(__name__)

BACKEND = PROVIDER_ID = "cloudinary"
CAPABILITY = "cloudinary-media-store"  # the PROVIDER_APPROVE allow-list entry (``--models cloudinary-media-store``)
CRED_ENV = ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")
CONFIG_ENV = "BN_MEDIA_CLOUDINARY_CONFIG"
INDEX_ENV = "BN_MEDIA_CLOUDINARY_INDEX_DIR"
GRANT_ENV = "BN_MEDIA_CLOUDINARY_GRANT_FILE"
STORE_DIR_ENV = "BN_MEDIA_STORE_DIR"
ENABLED_ENV = "BN_CLOUDINARY_ENABLED"  # a server: the one switch of the form (infra/deploy/server.env.example)
EVERY_CLIENT = "*"  # server settings only; one client or brand is switched off with the owner switches
API_BASE = "https://api.cloudinary.com/v1_1"
MAX_URL_TTL_S = 300
SERVER_DOWNLOAD_TTL_S = 60
RESOURCE_TYPES = ("image", "video", "raw")
CONFIG_SCHEMA = "bn.cloudinary_store.v1"
GRANT_SCHEMA = "bn.cloudinary_grant.v1"
GRANT_MAX_S = 24 * 3600
# Conservative planning defaults per resource type, never above the sandbox bound; the plan's real limits are
# PENDING_OWNER (the owner sets them in the verified config). The docs: files over 100 MB need a chunked upload.
PLAN_LIMIT_DEFAULTS = {"image": 10 * 1024 * 1024, "video": MAX_ASSET_BYTES, "raw": 10 * 1024 * 1024}
DOCS = (
    "https://cloudinary.com/documentation/authentication_signatures",
    "https://cloudinary.com/documentation/image_upload_api_reference_upload",
    "https://cloudinary.com/documentation/upload_images#chunked_asset_upload",
    "https://cloudinary.com/documentation/control_access_to_media",
    "https://cloudinary.com/documentation/admin_api_overview",
    "https://cloudinary.com/documentation/admin_api_resources_get_details_of_a_single_resource_by_public_id",
    "https://cloudinary.com/documentation/admin_api_resources_get_resources",
    "https://cloudinary.com/documentation/admin_api_resources_delete_resources_by_public_id",
    "https://cloudinary.com/documentation/admin_api_ping",
)
_CLOUD = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_FORMAT = re.compile(r"^[a-z0-9]{1,10}$")
_KEY = re.compile(r"^[A-Za-z0-9._:-]{1,200}$")
# docs (authentication_signatures): every POST field is signed except these four
_UNSIGNED = frozenset({"file", "cloud_name", "resource_type", "api_key"})
Op = Literal["read", "write", "purge"]


# ---- errors ---------------------------------------------------------------------------------------------------------
class CloudinaryError(MediaStoreError):
    """A refusal or failure with a stable ``code``. Never carries a credential, a URL or a provider error body."""

    def __init__(self, code: str, message: str, *, status: int = 503, retryable: bool = False,
                 codes: tuple[str, ...] = ()):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.status, self.retryable, self.codes = code, message, status, retryable, codes


class CloudinaryNotConfigured(CloudinaryError):
    def __init__(self, message: str):
        super().__init__("CLOUDINARY_NOT_CONFIGURED", message, status=503)


class CloudinaryNotAuthorized(CloudinaryError):
    """No live activation for the operation: fail closed, explicit (``codes`` lists every missing pre-condition)."""

    def __init__(self, codes: tuple[str, ...] | list[str], message: str | None = None):
        cs = tuple(sorted(dict.fromkeys(codes))) or ("ACTIVATION_RECORD_MISSING",)
        super().__init__("CLOUDINARY_NOT_AUTHORIZED", message or "Cloudinary is not authorized: " + ", ".join(cs),
                         status=503, codes=cs)


class _Transient(Exception):
    """Transport failure or retryable status. ``sent``: the request may have reached Cloudinary (an upload may have
    committed), so the caller reconciles before any retry."""

    def __init__(self, code: str, *, sent: bool, retry_after: float | None = None, status: int | None = None):
        super().__init__(code)
        self.code, self.sent, self.retry_after, self.status = code, sent, retry_after, status


class _RateLimited(_Transient):
    def __init__(self, retry_after: float | None, status: int):
        super().__init__("RATE_LIMITED", sent=False, retry_after=retry_after, status=status)


class _Refused(Exception):
    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.status = status


class _NotFound(Exception):
    pass


# ---- signing --------------------------------------------------------------------------------------------------------
def param_str(v: Any) -> str:
    """The exact string sent (and signed) for a parameter value."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return ",".join(param_str(x) for x in v)
    return str(v)


def api_signature(params: Mapping[str, Any], api_secret: str, algorithm: str = "sha1") -> str:
    """Cloudinary request signature, exactly as documented (authentication_signatures): take every parameter except
    ``file``, ``cloud_name``, ``resource_type`` and ``api_key``; sort the ``name=value`` pairs alphabetically by name and
    join them with ``&``; append the API secret with no separator; hash with SHA-1 (the default) or SHA-256; the
    lowercase hex digest is the signature. Empty parameters are neither sent nor signed (the SDKs drop them)."""
    pairs = [f"{k}={param_str(params[k])}" for k in sorted(params)
             if k not in _UNSIGNED and params[k] is not None and param_str(params[k]) != ""]
    to_sign = ("&".join(pairs) + api_secret).encode("utf-8")
    if algorithm == "sha256":
        return hashlib.sha256(to_sign).hexdigest()
    if algorithm != "sha1":
        raise ValueError("signature algorithm must be sha1 or sha256")
    return hashlib.new("sha1", to_sign).hexdigest()  # noqa: S324 - the documented protocol default (sha256 optional)


def context_value(pairs: Mapping[str, str]) -> str:
    """docs (upload API, ``context``): ``key=value`` pairs joined with ``|``; ``=`` and ``|`` in values escaped."""
    esc = {k: str(v).replace("\\", "\\\\").replace("=", "\\=").replace("|", "\\|") for k, v in pairs.items()}
    return "|".join(f"{k}={esc[k]}" for k in sorted(esc))


# ---- credentials + settings -----------------------------------------------------------------------------------------
class CloudinaryCredentials:
    """The three credential values, read by NAME; every rendering is redacted."""

    __slots__ = ("_cloud", "_key", "_secret")

    def __init__(self, cloud_name: str, api_key: str, api_secret: str):
        if not _CLOUD.match(cloud_name or "") or not (api_key or "").strip() or not (api_secret or "").strip() \
                or any(c.isspace() for c in api_key + api_secret):
            raise CloudinaryNotConfigured("Cloudinary credentials are malformed (" + ", ".join(CRED_ENV) + ")")
        self._cloud, self._key, self._secret = SecretStr(cloud_name), SecretStr(api_key), SecretStr(api_secret)

    @staticmethod
    def given(env: Mapping[str, str]) -> dict[str, str]:
        """The three values that count now. On a server what a Super Admin entered on the page Providers goes before the settings file
        (PROPOSED ADR-0085); read at every use, so another key counts without a restart."""
        if on_server(env):
            from brain_nexus.connectors import app_secrets

            return app_secrets.values(PROVIDER_ID, CRED_ENV, env)
        return {n: (env.get(n) or "").strip() for n in CRED_ENV}

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> CloudinaryCredentials:
        return cls.of(cls.given(env))

    @classmethod
    def of(cls, given: Mapping[str, str]) -> CloudinaryCredentials:
        missing = [n for n in CRED_ENV if not given[n]]
        if missing:
            raise CloudinaryNotConfigured(f"Cloudinary credentials missing: {missing}")  # names only, never values
        return cls(*(given[n] for n in CRED_ENV))

    @classmethod
    def presence(cls, env: Mapping[str, str]) -> dict[str, bool]:
        return {n: bool(v) for n, v in cls.given(env).items()}

    def __repr__(self) -> str:
        return "CloudinaryCredentials(<redacted>)"

    __str__ = __repr__

    def __reduce__(self) -> Any:  # never pickled into a job payload or a Temporal history
        raise TypeError("Cloudinary credentials are never serialized")

    # internal accessors (the store only)
    def _cloud_name(self) -> str:
        return self._cloud.get_secret_value()

    def _api_key(self) -> str:
        return self._key.get_secret_value()

    def _api_secret(self) -> str:
        return self._secret.get_secret_value()

    def _basic(self) -> str:
        raw = f"{self._api_key()}:{self._api_secret()}".encode()
        return "Basic " + base64.b64encode(raw).decode("ascii")  # docs (admin_api_overview): Basic authentication


class StoreSettings(BaseModel):
    """The owner-verified, non-secret store configuration (``BN_MEDIA_CLOUDINARY_CONFIG``, default
    ``.local/cloudinary_store.json``). ``config_sha256`` (canonical JSON) is what ``owner-verify --provider cloudinary``
    records; any semantic change invalidates the verification (``OWNER_VERIFICATION_STALE``)."""

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    schema_id: Literal["bn.cloudinary_store.v1"] = Field(default=CONFIG_SCHEMA, alias="schema")
    environment: str = Field(pattern=r"^[a-z][a-z0-9-]{1,15}$")
    public_id_root: str = Field(default="bn", pattern=r"^[a-z][a-z0-9-]{0,15}$")
    delivery_type: Literal["authenticated", "private"] = "authenticated"
    allowed_tenants: tuple[str, ...] = Field(min_length=1, max_length=200)
    # SERVER_RECORD: a server; what the account may cost and hold is in the recorded activation (migration 0126)
    cost_basis: Literal["PENDING_OWNER", "OWNER_ATTESTED_FREE_PLAN", "SERVER_RECORD"] = "PENDING_OWNER"
    rate_card: Literal["PENDING_OWNER"] = "PENDING_OWNER"
    direct_download_urls: bool = False
    max_download_url_ttl_s: int = Field(default=120, ge=1, le=MAX_URL_TTL_S)
    # docs (chunked upload): chunks larger than 5 MB except the last; SDK default 20 MB; > 100 MB must be chunked
    chunk_size_bytes: int = Field(default=20_000_000, ge=6_000_000, le=100_000_000)
    chunked_threshold_bytes: int = Field(default=20_000_000, ge=6_000_000, le=100_000_000)
    max_bytes: dict[Literal["image", "video", "raw"], int] = Field(default_factory=lambda: dict(PLAN_LIMIT_DEFAULTS))
    timeout_s: float = Field(default=60.0, ge=1.0, le=300.0)
    max_attempts: int = Field(default=3, ge=1, le=5)
    backoff_base_s: float = Field(default=1.0, ge=0.0, le=30.0)
    backoff_max_s: float = Field(default=30.0, ge=0.0, le=300.0)
    signature_algorithm: Literal["sha1", "sha256"] = "sha1"
    strict_transformations_confirmed: bool = False

    @field_validator("allowed_tenants")
    @classmethod
    def _tenants(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        if any(not _SCOPE_ID.match(t or "") for t in v if t != EVERY_CLIENT):
            raise ValueError("allowed_tenants holds an invalid tenant id")
        return tuple(sorted(set(v)))

    @field_validator("max_bytes")
    @classmethod
    def _limits(cls, v: dict[str, int]) -> dict[str, int]:
        if set(v) != set(RESOURCE_TYPES) or any(not 1 <= int(n) <= MAX_ASSET_BYTES for n in v.values()):
            raise ValueError(f"max_bytes needs image, video and raw limits of 1..{MAX_ASSET_BYTES} bytes")
        return dict(v)

    def allows(self, tenant_id: str) -> bool:
        return tenant_id in self.allowed_tenants or (self.cost_basis == "SERVER_RECORD" and EVERY_CLIENT in self.allowed_tenants)

    def config_sha256(self) -> str:
        body = json.dumps(self.model_dump(mode="json", by_alias=True), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> StoreSettings:
        p = Path(path)
        if not p.is_file():
            raise CloudinaryNotConfigured(f"the Cloudinary store config is missing ({CONFIG_ENV}; "
                                          "./dev.sh cloudinary prepare-config)")
        try:
            s = cls.model_validate(json.loads(p.read_text(encoding="utf-8")))
            if s.cost_basis == "SERVER_RECORD" or EVERY_CLIENT in s.allowed_tenants:
                raise ValueError("a file cannot claim the settings of a server")
            return s
        except (OSError, ValueError, ValidationError) as e:
            fields = sorted({".".join(str(x) for x in err.get("loc", ())) for err in e.errors()}) \
                if isinstance(e, ValidationError) else []
            raise CloudinaryNotConfigured(f"the Cloudinary store config is invalid ({type(e).__name__}"
                                          f"{': ' + ', '.join(fields[:8]) if fields else ''})") from None


def settings_problems(s: StoreSettings) -> list[str]:
    """Owner decisions still missing in the verified config (each refuses every real call)."""
    out = []
    if s.cost_basis == "PENDING_OWNER":
        out.append("COST_BASIS_PENDING_OWNER")
    if s.delivery_type == "private" and not s.strict_transformations_confirmed:
        out.append("PRIVATE_DERIVED_VERSIONS_PUBLIC")  # docs: derived versions of private assets are public
    if s.cost_basis == "SERVER_RECORD" and (s.delivery_type != "authenticated" or s.direct_download_urls):
        out.append("SERVER_DELIVERY_MUST_STAY_PRIVATE")
    return out


def on_server(env: Mapping[str, str] | None = None) -> bool:
    """Mission 47: the managed store of a server. There the server's own disk stays the first place of every file, the managed store holds
    a second, private copy of the finished ones, and one recorded decision of a person opens it (``cloudinary_ops.activate``)."""
    from brain_nexus.config.environment import DEPLOYED, ConfigError, canonical_env

    e = os.environ if env is None else env
    if (e.get(ENABLED_ENV) or "").strip() != "1":
        return False
    try:
        return canonical_env(e.get("BN_ENV")) in DEPLOYED
    except ConfigError:
        return False


def settings_from(env: Mapping[str, str]) -> StoreSettings:
    """A server has no settings file to keep: private delivery, every client, the limits of the recorded activation."""
    if not on_server(env):
        return StoreSettings.load(default_config_path(env))
    from brain_nexus.config.environment import installed_as

    # the folder of this installation: after a switch from staging to production still the first one, or its files there would be nobody's
    return StoreSettings(environment=installed_as(env), allowed_tenants=(EVERY_CLIENT,), cost_basis="SERVER_RECORD")


def account_tag(creds: CloudinaryCredentials) -> str:
    """Which account an activation is about, without its name. Another account needs a decision of its own."""
    return hashlib.sha256(b"bn.cloudinary.account|" + creds._cloud_name().encode("utf-8")).hexdigest()[:32]


def default_config_path(env: Mapping[str, str] | None = None) -> Path:
    from brain_nexus.config.environment import REPO_ROOT

    e = os.environ if env is None else env
    raw = (e.get(CONFIG_ENV) or "").strip()
    return Path(raw) if raw else REPO_ROOT / ".local" / "cloudinary_store.json"


def template_config(tenants: list[str], *, environment: str = "sandbox") -> dict[str, Any]:
    """A DISABLED starting point for ``prepare-config``: cost basis and plan limits stay PENDING_OWNER."""
    return StoreSettings(environment=environment, allowed_tenants=tuple(tenants)).model_dump(mode="json",
                                                                                             by_alias=True)


# ---- authorization --------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class CloudinaryAuthorization:
    source: str  # "DB" | "GRANT" (or a test double)
    config_sha256: str
    readable_tenants: frozenset[str]
    writable_tenants: frozenset[str]
    grant_id: str | None = None


@dataclass(frozen=True)
class UsageLine:
    """One usage event (``staging_usage_records`` row once ingested). Quantities are bytes; None = not measured."""

    tenant_id: str
    brand_id: str
    request_key: str
    kind: Literal["RESERVED", "SETTLED", "UNCERTAIN", "RECONCILED", "RELEASED"]
    meter: Literal["upload", "delivery", "url_issued", "purge"]
    input_units: int | None = None
    output_units: int | None = None
    asset_sha256: str | None = None
    synthetic: bool = True
    detail: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


class Governor(Protocol):
    """Who may call Cloudinary, and where usage goes. ``cloudinary_ops.DbGovernor`` (database processes) and
    ``GrantGovernor`` (database-less media workers) implement it."""

    source: str

    def authorization(self) -> CloudinaryAuthorization: ...

    def require(self, tenant_id: str, op: Op) -> None: ...

    def begin_upload(self, tenant_id: str, brand_id: str, sha256: str, nbytes: int, synthetic: bool) -> str: ...

    def record(self, line: UsageLine) -> None: ...


class UsageJournal:
    """Usage lines written by processes without database access; one file per (tenant, request, kind) = idempotent."""

    def __init__(self, index_root: str | os.PathLike[str]):
        self.pending = Path(index_root) / "_usage" / "pending"
        self.ingested = Path(index_root) / "_usage" / "ingested"

    @staticmethod
    def _name(line: UsageLine) -> str:
        return hashlib.sha256(f"{line.tenant_id}|{line.request_key}|{line.kind}".encode()).hexdigest()[:40] + ".json"

    def append(self, line: UsageLine) -> None:
        self.pending.mkdir(parents=True, exist_ok=True)
        p = self.pending / self._name(line)
        if not p.exists() and not (self.ingested / p.name).exists():
            write_json_atomic(p, line.to_json())

    def lines(self) -> list[tuple[Path, UsageLine]]:
        out = []
        for p in sorted(self.pending.glob("*.json")) if self.pending.is_dir() else ():
            try:
                out.append((p, UsageLine(**json.loads(p.read_text(encoding="utf-8")))))
            except (OSError, ValueError, TypeError):
                continue
        return out

    def mark_ingested(self, p: Path) -> None:
        self.ingested.mkdir(parents=True, exist_ok=True)
        os.replace(p, self.ingested / p.name)


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _grant_mac(creds: CloudinaryCredentials, payload: Mapping[str, Any]) -> str:
    """Keyed by a key derived from the API secret: a grant cannot be forged without the secret and is bound to the
    account. (A keyed MAC reveals nothing about the key.)"""
    key = hmac.new(creds._api_secret().encode("utf-8"), b"bn.cloudinary.grant.v1", hashlib.sha256).digest()
    return hmac.new(key, _canon(payload), hashlib.sha256).hexdigest()


def write_grant(path: str | os.PathLike[str], creds: CloudinaryCredentials, payload: dict[str, Any]) -> None:
    """Write a database-issued grant (``cloudinary_ops.issue_grant`` only, after its activation checks)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(p, {"payload": payload, "mac": _grant_mac(creds, payload)})
    try:
        os.chmod(p, 0o600)
    except OSError:  # pragma: no cover - best effort on Windows
        pass


def read_grant(path: str | os.PathLike[str], creds: CloudinaryCredentials, settings: StoreSettings,
               *, now: float | None) -> dict[str, Any]:
    """The verified grant payload, or ``CloudinaryNotAuthorized`` (GRANT_MISSING | GRANT_INVALID | GRANT_EXPIRED |
    OWNER_VERIFICATION_STALE). Constant-time MAC check. ``now=None`` skips only the expiry check (release)."""
    p = Path(path)
    if not p.is_file():
        raise CloudinaryNotAuthorized(("GRANT_MISSING",), "no Cloudinary grant for this database-less process "
                                      "(./dev.sh cloudinary grant, after the activation records)")
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        payload, mac = doc["payload"], str(doc["mac"])
    except (OSError, ValueError, KeyError, TypeError):
        raise CloudinaryNotAuthorized(("GRANT_INVALID",)) from None
    if not isinstance(payload, dict) or not hmac.compare_digest(_grant_mac(creds, payload), mac):
        raise CloudinaryNotAuthorized(("GRANT_INVALID",))
    if payload.get("schema") != GRANT_SCHEMA or not isinstance(payload.get("tenants"), dict) or \
            not re.fullmatch(r"[0-9a-f]{16,64}", str(payload.get("grant_id", ""))):
        raise CloudinaryNotAuthorized(("GRANT_INVALID",))
    if payload.get("config_sha256") != settings.config_sha256():
        raise CloudinaryNotAuthorized(("OWNER_VERIFICATION_STALE",), "the store config changed after the grant")
    if now is not None and not any(float(g.get("read_until", 0)) > now for g in payload["tenants"].values()
                                   if isinstance(g, dict)):
        raise CloudinaryNotAuthorized(("GRANT_EXPIRED",))
    return payload


# Mission 43: the grant is the outer bound; the pulse is the live permission. The database side re-checks the records,
# the kill switches and the owner switches every ``PULSE_EVERY_S`` and writes the answer beside the grant. A worker acts
# only on a fresh, positive pulse, so a stop reaches it within one interval, and a silent database side stops it too.
PULSE_EVERY_S = 15.0
PULSE_MAX_AGE_S = 60.0


def pulse_path(index_root: str | os.PathLike[str], grant_id: str) -> Path:
    return Path(index_root) / "_grants" / grant_id / "pulse.json"


def write_pulse(index_root: str | os.PathLike[str], grant_id: str, at: float, tenants: Mapping[str, Any]) -> None:
    p = pulse_path(index_root, grant_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(p, {"grant_id": grant_id, "at": at, "tenants": dict(tenants)})


def pulse_codes(index_root: str | os.PathLike[str], grant_id: str, tenant_id: str, op: str, now: float) -> tuple[str, ...]:
    """Why the live permission refuses ``op`` now; empty = confirmed. Anything unreadable is a refusal."""
    try:
        doc = json.loads(pulse_path(index_root, grant_id).read_text(encoding="utf-8"))
        at, entry = float(doc["at"]), doc["tenants"][tenant_id]
        same, codes = doc["grant_id"] == grant_id, [str(c)[:60] for c in entry[op]]
    except (OSError, ValueError, KeyError, TypeError):
        return ("GRANT_NOT_CONFIRMED",)
    if not same or not -5 <= now - at <= PULSE_MAX_AGE_S:
        return ("GRANT_NOT_CONFIRMED",)
    return tuple(codes)


class GrantGovernor:
    """Authorization for a database-less process (the media worker): a grant the database side issued after checking
    the live activation records, bounded in time (<= the GO, <= 24 h) and in uploads (``write_tickets`` reserved as
    RESERVED usage rows at issuance), AND a fresh pulse (``pulse_codes``) that the records still hold. A ticket is claimed atomically (``O_EXCL``) so concurrent workers never exceed
    it. Usage is journaled and ingested by the database side. Purges always need the database."""

    source = "GRANT"

    def __init__(self, payload: dict[str, Any], index_root: str | os.PathLike[str], *,
                 clock: Callable[[], float] = time.time):
        self.payload, self.index_root, self._clock = payload, Path(index_root), clock
        self.grant_id = str(payload["grant_id"])
        self.journal = UsageJournal(index_root)

    @classmethod
    def from_file(cls, path: str | os.PathLike[str], creds: CloudinaryCredentials, settings: StoreSettings,
                  index_root: str | os.PathLike[str], *, clock: Callable[[], float] = time.time) -> GrantGovernor:
        return cls(read_grant(path, creds, settings, now=clock()), index_root, clock=clock)

    def _tenant(self, tenant_id: str) -> dict[str, Any]:
        g = self.payload["tenants"].get(tenant_id)
        return g if isinstance(g, dict) else {}

    def authorization(self) -> CloudinaryAuthorization:
        now = self._clock()
        ts = {t: g for t, g in self.payload["tenants"].items() if isinstance(g, dict)}
        return CloudinaryAuthorization(
            source=self.source, config_sha256=str(self.payload["config_sha256"]),
            readable_tenants=frozenset(t for t, g in ts.items() if float(g.get("read_until", 0)) > now),
            writable_tenants=frozenset(t for t, g in ts.items() if float(g.get("write_until", 0)) > now
                                       and int(g.get("write_tickets", 0)) > 0), grant_id=self.grant_id)

    def require(self, tenant_id: str, op: Op) -> None:
        now, g = self._clock(), self._tenant(tenant_id)
        if op == "purge":
            raise CloudinaryNotAuthorized(("PURGE_NEEDS_DATABASE",), "a purge is an audited operator command")
        if float(g.get("read_until", 0)) <= now:
            raise CloudinaryNotAuthorized(("GRANT_EXPIRED",) if g else ("TENANT_NOT_IN_GRANT",))
        if op == "write" and (float(g.get("write_until", 0)) <= now or int(g.get("write_tickets", 0)) < 1):
            raise CloudinaryNotAuthorized(("HUMAN_GO_MISSING",), "the grant carries no live GO for uploads")
        if codes := pulse_codes(self.index_root, self.grant_id, tenant_id, "write" if op == "write" else "read", now):
            raise CloudinaryNotAuthorized(codes, "the database side does not confirm this grant now")

    def begin_upload(self, tenant_id: str, brand_id: str, sha256: str, nbytes: int, synthetic: bool) -> str:
        self.require(tenant_id, "write")
        d = self.index_root / "_grants" / self.grant_id / tenant_id
        d.mkdir(parents=True, exist_ok=True)
        for n in range(int(self._tenant(tenant_id).get("write_tickets", 0))):
            try:
                fd = os.open(d / f"{n}.ticket", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps({"brand_id": brand_id, "sha256": sha256, "bytes": nbytes, "at": self._clock()}))
            return grant_ticket_key(self.grant_id, tenant_id, n)
        raise CloudinaryNotAuthorized(("GO_EXHAUSTED",), "every upload ticket of this grant is used")

    def record(self, line: UsageLine) -> None:
        self.journal.append(line)


def grant_ticket_key(grant_id: str, tenant_id: str, n: int) -> str:
    return f"cld:grant:{grant_id}:{tenant_id}:{n}"


def claimed_tickets(index_root: str | os.PathLike[str], grant_id: str, tenant_id: str) -> set[int]:
    d = Path(index_root) / "_grants" / grant_id / tenant_id
    return {int(p.stem) for p in d.glob("*.ticket") if p.stem.isdigit()} if d.is_dir() else set()


# ---- resource type --------------------------------------------------------------------------------------------------
def resource_type_for(info: MediaInfo) -> Literal["image", "video", "raw"]:
    """docs: images are ``image``; video AND audio are ``video``; everything else (JSON, captions) is ``raw``."""
    if info.kind == "image":
        return "image"
    if info.kind in ("video", "audio"):
        return "video"
    return "raw"


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- the metadata index (no credentials, no network) ----------------------------------------------------------------
class CloudinaryIndexView:
    """The store's local metadata: ``StoredAsset`` records, provider object records, upload and job journals, the read
    cache. Used directly where no credentials exist (the core worker registers job outputs from it); every operation
    that would need Cloudinary raises ``CloudinaryNotConfigured``."""

    backend = BACKEND

    def __init__(self, index_root: str | os.PathLike[str], settings: StoreSettings):
        self.index_root = Path(index_root)
        self.settings = settings

    def __repr__(self) -> str:
        return (f"{type(self).__name__}(environment={self.settings.environment!r}, "
                f"delivery_type={self.settings.delivery_type!r})")

    # -- identity
    def public_id(self, tenant_id: str, brand_id: str | None, sha: str) -> str:
        _check(tenant_id, brand_id)
        if not _SHA.match(sha or ""):
            raise AssetNotFound("invalid content hash")
        pid = "/".join((self.settings.public_id_root, self.settings.environment, tenant_id, str(brand_id), sha))
        if len(pid) > 255:  # docs (upload API, public_id): up to 255 characters
            raise StoreScopeError("the content-addressed public id would exceed 255 characters")
        return pid

    def _base(self, tenant_id: str, brand_id: str | None) -> Path:
        _check(tenant_id, brand_id)
        return self.index_root / tenant_id / str(brand_id)

    def _path(self, tenant_id: str, brand_id: str, kind: str, sha: str) -> Path:
        if not _SHA.match(sha or ""):
            raise AssetNotFound("invalid content hash")
        b = self._base(tenant_id, brand_id)
        return b / "cache" / sha[:2] / sha if kind == "cache" else b / kind / f"{sha}.json"

    # -- store interface (metadata)
    def head(self, tenant_id: str, brand_id: str, sha: str) -> StoredAsset:
        m, o = self._path(tenant_id, brand_id, "meta", sha), self._path(tenant_id, brand_id, "objects", sha)
        if not (m.is_file() and o.is_file()):
            raise AssetNotFound(sha)
        rec = StoredAsset.model_validate_json(m.read_text(encoding="utf-8"))
        if (rec.tenant_id, rec.brand_id, rec.sha256) != (tenant_id, brand_id, sha):
            raise AssetNotFound(sha)  # an entry that does not belong to this scope is never returned
        return rec

    def provider_object(self, tenant_id: str, brand_id: str, sha: str) -> dict[str, Any] | None:
        """The recorded identity (public id, version, resource/delivery type, bytes, etag, format) or None."""
        o = self._path(tenant_id, brand_id, "objects", sha)
        if not o.is_file():
            return None
        try:
            d = json.loads(o.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(d, dict) or d.get("public_id") != self.public_id(tenant_id, brand_id, sha) or \
                d.get("resource_type") not in RESOURCE_TYPES:
            return None
        return d

    def storage_key(self, tenant_id: str, brand_id: str, sha: str) -> str:
        """``<resource_type>/<delivery_type>/<public_id>``: the identity recorded in ``media_assets.storage_key``."""
        obj = self.provider_object(tenant_id, brand_id, sha)
        if obj is None:
            raise AssetNotFound(sha)
        return f"{obj['resource_type']}/{obj['delivery_type']}/{obj['public_id']}"

    def list(self, tenant_id: str, brand_id: str) -> list[StoredAsset]:
        d = self._base(tenant_id, brand_id) / "meta"
        out: list[StoredAsset] = []
        for p in sorted(d.glob("*.json")) if d.is_dir() else ():
            if _SHA.match(p.stem):
                try:
                    out.append(self.head(tenant_id, brand_id, p.stem))
                except (AssetNotFound, ValueError):
                    continue
        return out

    def to_ref(self, rec: StoredAsset, asset_id: str | None = None) -> MediaAssetRef:
        kind = {"image": MediaKind.IMAGE, "audio": MediaKind.AUDIO, "video": MediaKind.VIDEO}.get(rec.info.kind,
                                                                                                    MediaKind.TEXT)
        obj = self.provider_object(rec.tenant_id, rec.brand_id, rec.sha256)
        synthetic = bool(rec.provenance.synthetic or obj is None or obj.get("synthetic"))
        ref = (f"mock://cloudinary/{rec.tenant_id}/{rec.brand_id}/{rec.sha256}" if synthetic or obj is None
               else f"cloudinary://{obj['resource_type']}/{obj['delivery_type']}/{obj['public_id']}")
        return MediaAssetRef(asset_id=asset_id or f"cld-{rec.sha256[:16]}", kind=kind,
                             mime_type=rec.info.mime_type or "application/octet-stream", sha256=rec.sha256,
                             byte_size=rec.byte_size, storage_ref=ref, width=rec.info.width, height=rec.info.height,
                             duration_ms=rec.info.duration_ms, provider_id=rec.provenance.provider_id,
                             request_id=rec.provenance.request_id, synthetic=synthetic)

    def delete(self, tenant_id: str, brand_id: str, sha: str) -> bool:
        """Forget the index entry (metadata, object record, cached copy). Cloudinary is NOT touched: a remote object is
        removed only by the audited operator purge; ``reconcile`` reports an object no record names."""
        found = False
        for kind in ("meta", "objects", "uploads", "cache"):
            p = self._path(tenant_id, brand_id, kind, sha)
            if p.exists():
                p.unlink()
                found = True
        return found

    def left(self, tenant_id: str, brand_id: str, sha: str) -> bool:
        """Is anything of this file still on the disk here? Says nothing about the remote object (``reconcile`` does)."""
        return any(self._path(tenant_id, brand_id, kind, sha).exists() for kind in ("meta", "objects", "uploads", "cache"))

    def cleanup_partials(self, tenant_id: str, brand_id: str) -> int:
        """Remove interrupted atomic-write temp files of this scope (local only; nothing remote is ever deleted)."""
        base, n = self._base(tenant_id, brand_id), 0
        for p in base.rglob("*.partial") if base.exists() else ():
            p.unlink()
            n += 1
        return n

    # -- media-job journals (Mission 39 lane F): the same interface on every backend
    def journal_path(self, tenant_id: str, brand_id: str, job_id: str) -> Path:
        if not _SCOPE_ID.match(job_id or ""):
            raise StoreScopeError("invalid job id")
        p = self._base(tenant_id, brand_id) / "jobs" / f"{job_id}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def read_journal(self, tenant_id: str, brand_id: str, job_id: str) -> dict | None:
        p = self.journal_path(tenant_id, brand_id, job_id)
        if not p.is_file():
            return None
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return obj if isinstance(obj, dict) else None

    def write_journal(self, tenant_id: str, brand_id: str, job_id: str, obj: dict) -> None:
        write_json_atomic(self.journal_path(tenant_id, brand_id, job_id), obj)

    # -- operations that need Cloudinary
    def _no_credentials(self) -> CloudinaryNotConfigured:
        return CloudinaryNotConfigured("this process holds no Cloudinary credentials (index-only view)")

    def put(self, tenant_id: str, brand_id: str, data: bytes, provenance: Provenance, *, label: str = "") -> StoredAsset:
        raise self._no_credentials()

    def get(self, tenant_id: str, brand_id: str, sha: str) -> bytes:
        cached = self._cache_read(tenant_id, brand_id, sha)
        if cached is not None:
            return cached
        raise self._no_credentials()

    # -- hash-verified read cache (local copies of bytes that live in Cloudinary)
    def _cache_read(self, tenant_id: str, brand_id: str, sha: str) -> bytes | None:
        if self.provider_object(tenant_id, brand_id, sha) is None:
            return None
        p = self._path(tenant_id, brand_id, "cache", sha)
        if not p.is_file():
            return None
        data = p.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            p.unlink()  # a damaged local copy is dropped; the next read fetches the original again
            return None
        return data

    def _cache_write(self, tenant_id: str, brand_id: str, sha: str, data: bytes) -> None:
        p = self._path(tenant_id, brand_id, "cache", sha)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f"{p.name}.{uuid.uuid4().hex}.partial")
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)


# ---- the store ------------------------------------------------------------------------------------------------------
_TRANSPORT: httpx.BaseTransport | None = None
_TRANSPORT_LOCK = threading.Lock()


def _shared_transport() -> httpx.BaseTransport:  # pragma: no cover - the real transport is never used by tests
    global _TRANSPORT
    with _TRANSPORT_LOCK:
        if _TRANSPORT is None:
            _TRANSPORT = httpx.HTTPTransport(retries=0)  # TLS verified; retries are ours (bounded, reconciled)
        return _TRANSPORT


def require_real_execution(transport: httpx.BaseTransport) -> None:
    """Mission 42: the environment emergency switch covers Cloudinary like every other provider. Over the real HTTP
    transport nothing is sent (and no signed URL is issued) unless ``BN_PROVIDER_REAL_ENABLED=1`` outside tests. A server keeps that switch
    at 0 in every program but the generation worker; its own switch for this store is ``BN_CLOUDINARY_ENABLED``."""
    if isinstance(transport, httpx.HTTPTransport) and not (real_execution_enabled() or on_server()):
        raise CloudinaryNotAuthorized(("REAL_EXECUTION_DISABLED",))


class CloudinaryAssetStore(CloudinaryIndexView):
    """``LocalAssetStore`` interface over Cloudinary. Construction refuses without credentials (NOT_CONFIGURED) or a
    governor whose live authorization covers this config and at least one allow-listed tenant (NOT_AUTHORIZED)."""

    def __init__(self, creds: CloudinaryCredentials, settings: StoreSettings, governor: Governor | None, *,
                 index_root: str | os.PathLike[str], transport: httpx.BaseTransport | None = None,
                 clock: Callable[[], float] | None = None, sleep: Callable[[float], None] | None = None,
                 rng: random.Random | None = None, synthetic: bool | None = None,
                 owner_check: Callable[[str, str, str], Any] | None = None):
        super().__init__(index_root, settings)
        if not isinstance(creds, CloudinaryCredentials):
            raise CloudinaryNotConfigured("Cloudinary credentials missing: " + ", ".join(CRED_ENV))
        if governor is None:
            raise CloudinaryNotAuthorized(("ACTIVATION_RECORD_MISSING",))
        if probs := settings_problems(settings):
            raise CloudinaryNotAuthorized(probs)
        # A server's files on its own disk stay readable before anybody activated this store: there each request is asked for itself.
        self.server = settings.cost_basis == "SERVER_RECORD"
        auth = None if self.server else governor.authorization()  # may raise CloudinaryNotAuthorized (every missing record listed)
        if auth is not None and auth.config_sha256 != settings.config_sha256():
            raise CloudinaryNotAuthorized(("OWNER_VERIFICATION_STALE",))
        if auth is not None and not auth.readable_tenants & set(settings.allowed_tenants):
            raise CloudinaryNotAuthorized(("NO_AUTHORIZED_TENANT",))
        self._creds, self.gov, self.auth = creds, governor, auth
        self._transport = transport if transport is not None else _shared_transport()
        # anything but the real HTTP transport is a fake provider: everything it "stores" is labelled synthetic
        self.synthetic = (not isinstance(self._transport, httpx.HTTPTransport)) if synthetic is None else \
            bool(synthetic)
        self._clock = clock or time.time
        self._sleep = sleep or time.sleep
        self._rng = rng or random.Random()
        self.owner_check = owner_check
        self.journal = UsageJournal(index_root)
        self.network_calls = 0

    # -- authorization + usage
    def _require(self, tenant_id: str, op: Op) -> None:
        if not self.settings.allows(tenant_id):
            raise CloudinaryNotAuthorized(("TENANT_NOT_ALLOWLISTED",), "tenant is not in the verified allow-list")
        require_real_execution(self._transport)
        self.gov.require(tenant_id, op)

    def _record(self, tenant_id: str, brand_id: str, key: str, kind: Any, meter: Any, **kw: Any) -> None:
        line = UsageLine(tenant_id=tenant_id, brand_id=brand_id, request_key=key, kind=kind, meter=meter,
                         synthetic=self.synthetic, **kw)
        try:
            self.gov.record(line)
        except Exception as e:  # noqa: BLE001 - usage is never lost: journal it for ingestion
            log.warning("cloudinary usage line journaled for later ingestion (%s)", type(e).__name__)
            self.journal.append(line)

    # -- http (straight to the transport: the client-level request log never sees a URL)
    def _send(self, method: str, path: str, *, params: Mapping[str, str] | None = None,
              data: Mapping[str, Any] | None = None, files: Mapping[str, Any] | None = None,
              headers: Mapping[str, str] | None = None, basic: bool = False, url: str | None = None) -> httpx.Response:
        require_real_execution(self._transport)  # also between the requests of one operation
        h = {"User-Agent": "brain-nexus-media-store/1", "Accept": "application/json", **(headers or {})}
        if basic:
            h["Authorization"] = self._creds._basic()
        req = httpx.Request(method, url or f"{API_BASE}/{self._creds._cloud_name()}/{path}", params=params,
                            data=data, files=files, headers=h,
                            extensions={"timeout": httpx.Timeout(self.settings.timeout_s).as_dict()})
        self.network_calls += 1
        try:
            resp = self._transport.handle_request(req)
            try:
                resp.read()
            finally:
                resp.close()
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise _Transient("UNREACHABLE", sent=False) from None
        except httpx.TransportError:  # read/write timeout, reset, protocol error: it may have reached Cloudinary
            raise _Transient("TIMEOUT_OR_RESET", sent=True) from None
        return resp

    def _retry_after(self, resp: httpx.Response) -> float | None:
        # docs (admin_api_overview): X-FeatureRateLimit-Limit / -Remaining / -Reset; HTTP 420 when exceeded
        for name in ("retry-after", "x-featureratelimit-reset"):
            v = (resp.headers.get(name) or "").strip()
            if not v:
                continue
            try:
                return max(0.0, float(v))
            except ValueError:
                pass
            try:
                return max(0.0, email.utils.parsedate_to_datetime(v).timestamp() - self._clock())
            except (TypeError, ValueError, IndexError):
                continue
        return None

    def _json(self, resp: httpx.Response, *, upload: bool) -> dict[str, Any]:
        s = resp.status_code
        if s in (420, 429):
            raise _RateLimited(self._retry_after(resp), s)
        if s >= 500:
            raise _Transient("SERVER_ERROR", sent=upload, status=s)
        if s == 404:
            raise _NotFound()
        if not 200 <= s < 300:
            raise _Refused(s)  # 400 / 401 / 403 / 409: never retried; the provider's message is not repeated
        try:
            j = resp.json()
        except ValueError:
            raise CloudinaryError("CLOUDINARY_BAD_RESPONSE", "response is not JSON", status=502) from None
        if not isinstance(j, dict):
            raise CloudinaryError("CLOUDINARY_BAD_RESPONSE", "response is not a JSON object", status=502)
        return j

    def _backoff(self, attempt: int, retry_after: float | None) -> None:
        cap = min(self.settings.backoff_max_s, self.settings.backoff_base_s * (2 ** max(0, attempt - 1)))
        delay = self._rng.uniform(0, cap)  # full jitter
        if retry_after is not None:
            delay = max(delay, min(retry_after, self.settings.backoff_max_s))
        self._sleep(delay)

    def _signed(self, params: dict[str, str]) -> dict[str, str]:
        p = {k: v for k, v in params.items() if v is not None and v != ""}
        p["signature"] = api_signature(p, self._creds._api_secret(), self.settings.signature_algorithm)
        p["api_key"] = self._creds._api_key()
        return p

    def _admin(self, method: str, path: str, *, params: dict[str, str] | None = None,
               data: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Admin API call (Basic auth). Reads and deletes are idempotent: bounded retries on 420/429/5xx/transport.
        None = 404. Exhausted or refused: ``CloudinaryError`` (RATE_LIMITED | UNREACHABLE | REFUSED)."""
        for attempt in range(1, self.settings.max_attempts + 1):
            try:
                return self._json(self._send(method, path, params=params, data=data, basic=True), upload=False)
            except _NotFound:
                return None
            except _RateLimited as e:
                if attempt == self.settings.max_attempts:
                    raise CloudinaryError("CLOUDINARY_RATE_LIMITED", f"Admin API rate limit (HTTP {e.status}); "
                                          "retry later", retryable=True) from None
                self._backoff(attempt, e.retry_after)
            except _Transient as e:
                if attempt == self.settings.max_attempts:
                    raise CloudinaryError("CLOUDINARY_UNREACHABLE", f"Admin API unavailable ({e.code})",
                                          retryable=True) from None
                self._backoff(attempt, None)
            except _Refused as e:
                raise CloudinaryError("CLOUDINARY_REFUSED", f"Admin API refused the request: HTTP {e.status}",
                                      status=502) from None
        raise AssertionError("unreachable")  # pragma: no cover

    def lookup(self, resource_type: str, public_id: str) -> dict[str, Any] | None:
        """docs (resource details): GET /resources/:resource_type/:type/:public_id; ``media_metadata`` also returns
        the etag (the MD5 of the stored original)."""
        if resource_type not in RESOURCE_TYPES:
            raise ValueError("unknown resource type")
        return self._admin("GET", f"resources/{resource_type}/{self.settings.delivery_type}/{public_id}",
                           params={"media_metadata": "true"})

    # -- uploads
    def put(self, tenant_id: str, brand_id: str, data: bytes, provenance: Provenance, *, label: str = "") -> StoredAsset:
        if len(data) > MAX_ASSET_BYTES:
            raise ValueError("asset exceeds the sandbox size bound")
        info = inspect_bytes(data)
        sha = info.sha256
        pid = self.public_id(tenant_id, brand_id, sha)  # validates the scope ids
        try:
            return self.head(tenant_id, brand_id, sha).model_copy(update={"duplicate": True})  # dedup: no network
        except AssetNotFound:
            pass
        rt = resource_type_for(info)
        if len(data) > self.settings.max_bytes[rt]:
            raise CloudinaryError("ASSET_TOO_LARGE_FOR_PLAN", f"{rt} assets are limited to "
                                  f"{self.settings.max_bytes[rt]} bytes (plan limits PENDING_OWNER)", status=413)
        self._require(tenant_id, "write")  # explicit refusal before any request
        obj = self._upload(tenant_id, brand_id, sha, rt, pid, data, info)
        rec = StoredAsset(sha256=sha, tenant_id=tenant_id, brand_id=brand_id, byte_size=len(data), info=info,
                          provenance=provenance, label=label[:200])
        if not self.server:  # a server keeps the file itself (``tiered_store``): no second copy on the same disk
            self._cache_write(tenant_id, brand_id, sha, data)
        self._write_index(tenant_id, brand_id, sha, "objects", obj)
        self._write_index(tenant_id, brand_id, sha, "meta", json.loads(rec.model_dump_json()))  # last = committed
        return rec

    def _write_index(self, tenant_id: str, brand_id: str, sha: str, kind: str, obj: dict[str, Any]) -> None:
        p = self._path(tenant_id, brand_id, kind, sha)
        p.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(p, obj)

    def _upload_journal(self, tenant_id: str, brand_id: str, sha: str) -> dict[str, Any] | None:
        p = self._path(tenant_id, brand_id, "uploads", sha)
        try:
            d = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
        except (OSError, ValueError):
            return None
        return d if isinstance(d, dict) else None

    def _write_upload_journal(self, tenant_id: str, brand_id: str, sha: str, up: dict[str, Any]) -> None:
        p = self._path(tenant_id, brand_id, "uploads", sha)
        p.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(p, up)

    def _upload(self, t: str, b: str, sha: str, rt: str, pid: str, data: bytes, info: MediaInfo) -> dict[str, Any]:
        """One logical upload: journaled, reconciled after any uncertain outcome, bounded, never overwriting."""
        up = self._upload_journal(t, b, sha)
        if up and up.get("state") in ("PENDING", "UNCERTAIN") and _KEY.match(str(up.get("request_key", ""))):
            found = self._reconcile_upload(t, b, sha, rt, pid, data, up)  # a previous attempt may have committed
            if found is not None:
                return found
            key = str(up["request_key"])
        else:
            key = self.gov.begin_upload(t, b, sha, len(data), self.synthetic)  # RESERVED (DB) or a grant ticket
        up = {"state": "PENDING", "request_key": key, "public_id": pid, "resource_type": rt, "bytes": len(data),
              "attempts": 0, "started_at": _iso(self._clock())}
        self._write_upload_journal(t, b, sha, up)
        attempt = 0
        while True:
            attempt += 1
            up["attempts"] = attempt
            self._write_upload_journal(t, b, sha, up)
            try:
                resp = self._upload_request(rt, pid, data, info)
            except _RateLimited as e:  # refused before processing: nothing committed
                if attempt >= self.settings.max_attempts:
                    return self._give_up(t, b, sha, up, "CLOUDINARY_RATE_LIMITED",
                                         f"upload rate limited (HTTP {e.status}); retry later")
                self._backoff(attempt, e.retry_after)
                continue
            except _Transient as e:
                if not e.sent:  # never reached Cloudinary: nothing committed
                    if attempt >= self.settings.max_attempts:
                        return self._give_up(t, b, sha, up, "CLOUDINARY_UNREACHABLE", f"upload failed ({e.code})")
                    self._backoff(attempt, None)
                    continue
                up["state"] = "UNCERTAIN"
                self._write_upload_journal(t, b, sha, up)
                self._record(t, b, key, "UNCERTAIN", "upload", input_units=len(data), asset_sha256=sha,
                             detail=e.code)
                found = self._reconcile_upload(t, b, sha, rt, pid, data, up)
                if found is not None:
                    return found
                if attempt >= self.settings.max_attempts:  # the lookup proved nothing was stored
                    return self._give_up(t, b, sha, up, "CLOUDINARY_UPLOAD_FAILED",
                                         "upload failed and nothing was stored (verified by lookup)")
                self._backoff(attempt, None)
                continue
            except _Refused as e:
                return self._give_up(t, b, sha, up, "CLOUDINARY_REFUSED", f"upload refused: HTTP {e.status}",
                                     retryable=False)
            except _NotFound:
                return self._give_up(t, b, sha, up, "CLOUDINARY_REFUSED", "upload endpoint answered 404",
                                     retryable=False)
            try:
                obj = self._accept(t, b, sha, rt, pid, data, resp, up)
            except CloudinaryError as e:
                if e.code == "CLOUDINARY_OBJECT_CONFLICT":  # nothing of ours was stored
                    self._record(t, b, key, "RELEASED", "upload", input_units=0, asset_sha256=sha, detail=e.code)
                else:  # the object exists but is unverified: the next attempt reconciles first
                    up["state"] = "UNCERTAIN"
                    self._write_upload_journal(t, b, sha, up)
                    self._record(t, b, key, "UNCERTAIN", "upload", input_units=len(data), asset_sha256=sha,
                                 detail=e.code)
                raise
            up.update(state="COMMITTED", version=obj["version"])
            self._write_upload_journal(t, b, sha, up)
            self._record(t, b, key, "SETTLED", "upload", input_units=len(data), output_units=obj["bytes"],
                         asset_sha256=sha, detail="existing" if resp.get("existing") else None)
            return obj

    def _give_up(self, t: str, b: str, sha: str, up: dict[str, Any], code: str, msg: str, *,
                 retryable: bool = True) -> dict[str, Any]:
        up["state"] = "FAILED"
        self._write_upload_journal(t, b, sha, up)
        self._record(t, b, str(up["request_key"]), "RELEASED", "upload", input_units=0, asset_sha256=sha, detail=code)
        raise CloudinaryError(code, msg, status=502 if not retryable else 503, retryable=retryable)

    def _reconcile_upload(self, t: str, b: str, sha: str, rt: str, pid: str, data: bytes,
                          up: dict[str, Any]) -> dict[str, Any] | None:
        """After an unknown outcome: look the resource up. Found with our bytes -> committed (RECONCILED); absent ->
        None (a retry is safe); a lookup failure leaves the journal UNCERTAIN and raises (reconciled next time)."""
        try:
            r = self.lookup(rt, pid)
        except CloudinaryError:
            up["state"] = "UNCERTAIN"
            self._write_upload_journal(t, b, sha, up)
            raise CloudinaryError("CLOUDINARY_UPLOAD_UNCERTAIN", "the upload outcome is unknown and the lookup failed; "
                                  "the next attempt reconciles first (never a blind re-upload)",
                                  retryable=True) from None
        if r is None:
            return None
        obj = self._object(r, t, b, sha, rt, pid, data, up)
        up.update(state="COMMITTED", version=obj["version"], reconciled=True)
        self._write_upload_journal(t, b, sha, up)
        self._record(t, b, str(up["request_key"]), "RECONCILED", "upload", input_units=len(data),
                     output_units=obj["bytes"], asset_sha256=sha, detail="found by lookup")
        return obj

    def _accept(self, t: str, b: str, sha: str, rt: str, pid: str, data: bytes, resp: dict[str, Any],
                up: dict[str, Any]) -> dict[str, Any]:
        if resp.get("existing"):  # docs: overwrite=false skipped the upload because the public ID exists
            try:
                r = self.lookup(rt, pid)
            except CloudinaryError as e:
                raise CloudinaryError("CLOUDINARY_LOOKUP_FAILED", f"existing object could not be verified ({e.code})",
                                      retryable=True) from None
            if r is None:
                raise CloudinaryError("CLOUDINARY_BAD_RESPONSE", "existing object reported but not found", status=502)
            return self._object(r, t, b, sha, rt, pid, data, up)
        return self._object(resp, t, b, sha, rt, pid, data, up)

    def _object(self, r: dict[str, Any], t: str, b: str, sha: str, rt: str, pid: str, data: bytes,
                up: dict[str, Any]) -> dict[str, Any]:
        """Verify a provider resource against our bytes; any mismatch is a CONFLICT (never overwritten)."""
        def conflict(why: str) -> CloudinaryError:
            up["state"] = "CONFLICT"
            self._write_upload_journal(t, b, sha, up)
            return CloudinaryError("CLOUDINARY_OBJECT_CONFLICT", why + " (never overwritten; see reconcile)",
                                   status=409)

        if r.get("public_id") != pid:
            raise conflict("the provider answered for a different public id")
        if r.get("resource_type") not in (None, rt) or r.get("type") not in (None, self.settings.delivery_type):
            raise conflict("the provider stored a different resource or delivery type")
        try:
            version = int(r.get("version"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise CloudinaryError("CLOUDINARY_BAD_RESPONSE", "no asset version in the response", status=502) from None
        if version <= 0:
            raise CloudinaryError("CLOUDINARY_BAD_RESPONSE", "invalid asset version", status=502)
        if r.get("bytes") is not None and int(r["bytes"]) != len(data):
            raise conflict("the stored size differs from the uploaded bytes")
        etag = str(r.get("etag") or "").strip('"').lower() or None
        if etag is not None:
            if not _HEX32.match(etag) or etag != hashlib.md5(data, usedforsecurity=False).hexdigest():
                raise conflict("the stored content differs from the uploaded bytes (etag)")
        fmt = r.get("format") if isinstance(r.get("format"), str) and _FORMAT.match(r["format"]) else None
        return {"provider": PROVIDER_ID, "public_id": pid, "resource_type": rt,
                "delivery_type": self.settings.delivery_type, "version": version, "bytes": len(data), "etag": etag,
                "etag_verified": etag is not None, "format": fmt, "synthetic": self.synthetic,
                "recorded_at": _iso(self._clock())}

    def _upload_request(self, rt: str, pid: str, data: bytes, info: MediaInfo) -> dict[str, Any]:
        """docs (upload API): POST /:resource_type/upload, multipart; signed public_id, type, overwrite, timestamp,
        context. Above the threshold, chunked (docs, chunked upload): the same signed parameters on every chunk,
        ``X-Unique-Upload-Id`` + ``Content-Range: bytes <start>-<end>/<total>``; the final chunk answers done: true."""
        params = self._signed({"public_id": pid, "type": self.settings.delivery_type, "overwrite": "false",
                               "timestamp": str(int(self._clock())),
                               "context": context_value({"bn_sha256": info.sha256, "bn_kind": info.kind,
                                                         "bn_store": "bn.media.v1"})})
        mime = info.mime_type or "application/octet-stream"
        if len(data) <= self.settings.chunked_threshold_bytes:
            return self._json(self._send("POST", f"{rt}/upload", data=params,
                                         files={"file": (info.sha256, data, mime)}), upload=True)
        total, cs, uid = len(data), self.settings.chunk_size_bytes, uuid.uuid4().hex
        last: dict[str, Any] = {}
        for start in range(0, total, cs):
            end = min(total, start + cs) - 1
            final = end == total - 1
            hdr = {"X-Unique-Upload-Id": uid, "Content-Range": f"bytes {start}-{end}/{total}"}
            for attempt in range(1, self.settings.max_attempts + 1):
                try:
                    last = self._json(self._send("POST", f"{rt}/upload", data=params, headers=hdr,
                                                 files={"file": (info.sha256, data[start:end + 1], mime)}),
                                      upload=final)
                    break
                except _RateLimited as e:
                    if attempt == self.settings.max_attempts:
                        raise
                    self._backoff(attempt, e.retry_after)
                except _Transient as e:
                    if (final and e.sent) or attempt == self.settings.max_attempts:
                        raise  # the final chunk may have committed the asset: the caller reconciles
                    self._backoff(attempt, None)
            if not final and last.get("done") is True:
                raise CloudinaryError("CLOUDINARY_BAD_RESPONSE", "upload completed before the last chunk", status=502)
        if last.get("done") is False:
            raise CloudinaryError("CLOUDINARY_BAD_RESPONSE", "the final chunk did not complete the upload", status=502)
        return last

    # -- delivery
    def _download_params(self, obj: dict[str, Any], *, ttl_s: int, attachment: bool = False) -> dict[str, str]:
        """docs (private download URL): /:resource_type/download with public_id, format, type, expires_at (UNIX s),
        attachment, timestamp, api_key and signature."""
        now = int(self._clock())
        return self._signed({"public_id": obj["public_id"], "format": obj.get("format") or "",
                             "type": obj["delivery_type"], "timestamp": str(now), "expires_at": str(now + ttl_s),
                             "attachment": "true" if attachment else ""})

    def get(self, tenant_id: str, brand_id: str, sha: str) -> bytes:
        obj = self.provider_object(tenant_id, brand_id, sha)
        if obj is None:
            raise AssetNotFound(sha)  # unknown to this scope: no request is ever made
        # The read cache is partitioned by the validated scope (the caller's own tenant + brand), so a hit serves only
        # bytes this scope stored; the API routes check DB ownership + lifecycle (``artifacts.access_state``) before
        # serving. A provider read additionally passes the DB/RLS owner check here, BEFORE any Cloudinary request.
        cached = self._cache_read(tenant_id, brand_id, sha)
        if cached is not None:
            return cached
        if self.owner_check is not None:
            self.owner_check(tenant_id, brand_id, sha)
        self._require(tenant_id, "read")
        data = self._download(obj)
        if hashlib.sha256(data).hexdigest() != sha:
            raise AssetCorrupted(f"content hash mismatch for {sha[:12]}")  # never served, never cached
        if not self.server:
            self._cache_write(tenant_id, brand_id, sha, data)
        self._record(tenant_id, brand_id, f"cld:dl:{uuid.uuid4().hex}", "SETTLED", "delivery",
                     output_units=len(data), asset_sha256=sha)
        return data

    def _download(self, obj: dict[str, Any]) -> bytes:
        rt = obj["resource_type"]
        for attempt in range(1, self.settings.max_attempts + 1):
            try:
                resp = self._send("GET", f"{rt}/download", params=self._download_params(obj, ttl_s=SERVER_DOWNLOAD_TTL_S))
                if resp.status_code in (301, 302, 303, 307, 308):
                    resp = self._follow(resp)
                s = resp.status_code
                if s == 200:
                    return resp.content
                if s == 404:
                    raise AssetNotFound("the object is not in Cloudinary (see reconcile)")
                if s in (420, 429):
                    raise _RateLimited(self._retry_after(resp), s)
                if s >= 500:
                    raise _Transient("SERVER_ERROR", sent=False, status=s)
                raise CloudinaryError("CLOUDINARY_REFUSED", f"download refused: HTTP {s}", status=502)
            except _Transient as e:  # reads are idempotent
                if attempt == self.settings.max_attempts:
                    code = "CLOUDINARY_RATE_LIMITED" if isinstance(e, _RateLimited) else "CLOUDINARY_UNREACHABLE"
                    raise CloudinaryError(code, f"download unavailable ({e.code})", retryable=True) from None
                self._backoff(attempt, e.retry_after)
        raise AssertionError("unreachable")  # pragma: no cover

    def _follow(self, resp: httpx.Response) -> httpx.Response:
        loc = resp.headers.get("location") or ""
        u = urlsplit(loc)
        host = (u.hostname or "").lower()
        if u.scheme != "https" or not (host == "cloudinary.com" or host.endswith(".cloudinary.com")) or u.username:
            raise CloudinaryError("CLOUDINARY_BAD_RESPONSE", "download redirected outside Cloudinary", status=502)
        return self._send("GET", "", url=loc)  # one hop, no credentials

    def download_url(self, tenant_id: str, brand_id: str, sha: str, *, ttl_s: int,
                     attachment: bool = True) -> dict[str, Any]:
        """A short-lived signed private download URL for an authorized client. Only when the verified config enables
        it, after the owner check, TTL 1..``max_download_url_ttl_s`` (<= 300). Returned once: never stored or logged
        (it reveals the cloud name and the API key, never the secret, to its recipient)."""
        if not self.settings.direct_download_urls:
            raise CloudinaryError("DIRECT_URLS_DISABLED", "client download URLs are disabled; bytes are streamed "
                                  "through the authorized backend routes", status=403)
        ttl = int(ttl_s)
        if not 1 <= ttl <= min(self.settings.max_download_url_ttl_s, MAX_URL_TTL_S):
            raise CloudinaryError("TTL_OUT_OF_RANGE", f"ttl_s must be 1..{self.settings.max_download_url_ttl_s}",
                                  status=422)
        obj = self.provider_object(tenant_id, brand_id, sha)
        if obj is None:
            raise AssetNotFound(sha)
        if self.owner_check is not None:
            self.owner_check(tenant_id, brand_id, sha)
        self._require(tenant_id, "read")
        params = self._download_params(obj, ttl_s=ttl, attachment=attachment)
        url = f"{API_BASE}/{self._creds._cloud_name()}/{obj['resource_type']}/download?{urlencode(params)}"
        self._record(tenant_id, brand_id, f"cld:url:{uuid.uuid4().hex}", "SETTLED", "url_issued", asset_sha256=sha,
                     detail=f"ttl_s={ttl}")  # the client's own fetch is not observable: bytes not measured
        return {"url": url, "expires_at_epoch": int(params["expires_at"]), "ttl_s": ttl, "persisted": False}

    # -- recovery + purge (operator paths)
    def list_remote(self, tenant_id: str, brand_id: str | None = None, *, max_pages: int = 20, op: Op = "read") -> dict[str, Any]:
        """docs (resource listing): GET /resources/:resource_type/:type?prefix=&max_results=500&next_cursor= for
        every resource type, bounded. Returns ``{"resources": [...], "truncated": bool}``."""
        _check(tenant_id, brand_id or "x")
        self._require(tenant_id, op)
        prefix = "/".join((self.settings.public_id_root, self.settings.environment, tenant_id)) + "/"
        if brand_id:
            prefix += f"{brand_id}/"
        out: list[dict[str, Any]] = []
        truncated = False
        for rt in RESOURCE_TYPES:
            cursor: str | None = None
            for page in range(max_pages):
                params = {"prefix": prefix, "max_results": "500", "context": "true"}
                if cursor:
                    params["next_cursor"] = cursor
                j = self._admin("GET", f"resources/{rt}/{self.settings.delivery_type}", params=params) or {}
                for r in j.get("resources") or []:
                    if isinstance(r, dict) and str(r.get("public_id", "")).startswith(prefix):
                        out.append({"public_id": r["public_id"], "resource_type": rt, "version": r.get("version"),
                                    "bytes": r.get("bytes"), "format": r.get("format"),
                                    "context": (r.get("context") or {}).get("custom") if isinstance(
                                        r.get("context"), dict) else None})
                cursor = j.get("next_cursor") if isinstance(j.get("next_cursor"), str) else None
                if not cursor:
                    break
                if page == max_pages - 1:
                    truncated = True
        return {"resources": out, "truncated": truncated}

    def purge_object(self, tenant_id: str, brand_id: str, sha: str, obj: Mapping[str, Any]) -> str:
        """docs (delete resources): DELETE /resources/:resource_type/:type with ``public_ids[]``. Only the audited
        operator purge (``cloudinary_ops.purge``) calls this, for a PURGE_PENDING asset; the object identity comes
        from the database record and must be this scope's content-addressed public id."""
        pid = self.public_id(tenant_id, brand_id, sha)
        if obj.get("public_id") != pid or obj.get("resource_type") not in RESOURCE_TYPES:
            raise StoreScopeError("the storage object does not belong to this scope")
        self._require(tenant_id, "purge")
        j = self._admin("DELETE", f"resources/{obj['resource_type']}/{obj.get('delivery_type') or self.settings.delivery_type}",
                        data={"public_ids[]": [pid]}) or {}
        result = str((j.get("deleted") or {}).get(pid) or "unknown")
        if result not in ("deleted", "not_found"):
            raise CloudinaryError("CLOUDINARY_PURGE_UNCONFIRMED", "the deletion was not confirmed", status=502)
        for kind in ("meta", "objects", "uploads", "cache"):
            p = self._path(tenant_id, brand_id, kind, sha)
            if p.exists():
                p.unlink()
        self._record(tenant_id, brand_id, f"cld:purge:{brand_id}:{sha}", "SETTLED", "purge",
                     output_units=int(obj.get("bytes") or 0), asset_sha256=sha, detail=result)
        return result

    def ping(self) -> dict[str, Any]:  # pragma: no cover - HUMAN ONLY (./dev.sh cloudinary check); never in tests
        """docs (ping): GET /ping (Admin API) -> {"status": "ok"}. One free read-only call."""
        return self._admin("GET", "ping") or {}


def admin_ping(creds: CloudinaryCredentials, *, transport: httpx.BaseTransport | None = None,
               timeout_s: float = 15.0) -> dict[str, Any]:
    """docs (ping): ONE ``GET /ping`` on the Admin API (Basic auth; free, read-only, rate-limited). Only a person
    calls it: ``./dev.sh cloudinary check``, or a Super Admin on the page Providers of a server (``core.provider_keys``);
    never a test with a real transport, never an agent.
    Returns the status and the documented rate-limit headers; never a credential or a URL."""
    t = transport if transport is not None else _shared_transport()
    require_real_execution(t)
    req = httpx.Request("GET", f"{API_BASE}/{creds._cloud_name()}/ping",
                        headers={"Authorization": creds._basic(), "Accept": "application/json",
                                 "User-Agent": "brain-nexus-media-store/1"},
                        extensions={"timeout": httpx.Timeout(timeout_s).as_dict()})
    try:
        resp = t.handle_request(req)
        resp.read()
        resp.close()
    except httpx.TransportError as e:
        raise CloudinaryError("CLOUDINARY_UNREACHABLE", f"ping failed ({type(e).__name__})", retryable=True) from None
    body: dict[str, Any] = {}
    try:
        j = resp.json()
        body = j if isinstance(j, dict) else {}
    except ValueError:
        pass
    rl = {k: resp.headers.get(f"x-featureratelimit-{k}") for k in ("limit", "remaining", "reset")}
    return {"http_status": resp.status_code, "status": str(body.get("status"))[:20] if body.get("status") else None,
            "rate_limit": {k: (v[:40] if v else None) for k, v in rl.items()}, "network_calls": 1}


# ---- selection -------------------------------------------------------------------------------------------------------
def index_root_from(env: Mapping[str, str], local_root: str | None = None) -> str:
    raw = (env.get(INDEX_ENV) or "").strip()
    if raw:
        return raw
    base = (local_root or "").strip() or (env.get(STORE_DIR_ENV) or "").strip()
    if not base:
        raise CloudinaryNotConfigured(f"{INDEX_ENV} (or {STORE_DIR_ENV}) is not set: the Cloudinary store keeps its "
                                      "metadata index on the shared media volume")
    return str(Path(base) / "_cloudinary")


def grant_path_from(env: Mapping[str, str], index_root: str) -> Path:
    raw = (env.get(GRANT_ENV) or "").strip()
    return Path(raw) if raw else Path(index_root) / "_grants" / "grant.json"


def index_root_for_grant(path: str | os.PathLike[str]) -> Path:
    """The index a grant at its default place belongs to (``<index>/_grants/grant.json``)."""
    p = Path(path)
    return p.parent.parent if p.parent.name == "_grants" else p.parent


def store_from_env(env: Mapping[str, str], *, db: Any = None, local_root: str | None = None, index_only: bool = False,
                   transport: httpx.BaseTransport | None = None,
                   owner_check: Callable[[str, str, str], Any] | None = None) -> Any:
    """``BN_MEDIA_STORE_BACKEND=cloudinary``: the index-only view, or the full store governed by the database
    (``db`` given: live activation records) or by a database-issued grant. Never falls back to another store."""
    root = index_root_from(env, local_root)
    settings = settings_from(env)
    # a worker of a server without the keys works with the server's own disk and uploads nothing (compose.cloudinary.yml)
    if index_only or (not any((given := CloudinaryCredentials.given(env)).values()) and on_server(env)):
        return CloudinaryIndexView(root, settings)
    creds = CloudinaryCredentials.of(given)
    if db is not None:
        from brain_nexus.media.cloudinary_ops import DbGovernor

        gov: Governor = DbGovernor(db, settings, account=account_tag(creds) if on_server(env) else None)
    else:
        gov = GrantGovernor.from_file(grant_path_from(env, root), creds, settings, root)
    return CloudinaryAssetStore(creds, settings, gov, index_root=root, transport=transport, owner_check=owner_check)


# ---- offline readiness ------------------------------------------------------------------------------------------------
def readiness(env: Mapping[str, str], *, sources: Any = None, db_codes: dict[str, list[str]] | None = None,
              config_path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """What is still missing before the Cloudinary store may be used. Offline: credential presence by NAME (and the
    config layer it came from), never a value; ``network_calls`` is always 0. ``db_codes`` = activation problems per
    tenant from ``--db`` (None = not checked)."""
    from brain_nexus.media.s3_store import selected_backend

    blockers: list[str] = []
    creds = {n: {"present": p, "source": (sources.source(n) if sources is not None and p else None)}
             for n, p in CloudinaryCredentials.presence(env).items()}
    if not all(c["present"] for c in creds.values()):
        blockers.append("CREDENTIALS_MISSING")
    path = Path(config_path) if config_path else default_config_path(env)
    cfg: dict[str, Any] = {"path_env": CONFIG_ENV, "present": path.is_file(), "valid": False}
    settings: StoreSettings | None = None
    if not cfg["present"]:
        blockers.append("CONFIG_MISSING")
    else:
        try:
            settings = StoreSettings.load(path)
        except CloudinaryNotConfigured as e:
            cfg["error"] = e.message
            blockers.append("CONFIG_INVALID")
    if settings is not None:
        cfg.update(valid=True, config_sha256=settings.config_sha256(), environment=settings.environment,
                   delivery_type=settings.delivery_type, allowed_tenants=list(settings.allowed_tenants),
                   cost_basis=settings.cost_basis, rate_card=settings.rate_card,
                   direct_download_urls=settings.direct_download_urls,
                   max_download_url_ttl_s=settings.max_download_url_ttl_s, max_bytes=settings.max_bytes,
                   chunk_size_bytes=settings.chunk_size_bytes, chunked_threshold_bytes=settings.chunked_threshold_bytes)
        blockers += settings_problems(settings)
    backend = selected_backend(env)
    if backend != BACKEND:
        blockers.append("BACKEND_NOT_SELECTED")
    try:
        index_root_from(env)
        index = {"configured": True}
    except CloudinaryNotConfigured:
        index = {"configured": False}
        blockers.append("INDEX_ROOT_NOT_CONFIGURED")
    if db_codes is None:
        auth: dict[str, Any] = {"checked": False, "note": "offline: activation records not read (use --db)"}
        blockers.append("ACTIVATION_NOT_CHECKED")
    else:
        auth = {"checked": True, "tenants": {t: sorted(c) for t, c in db_codes.items()}}
        if not db_codes or any(c for c in db_codes.values()):
            blockers.append("ACTIVATION_INCOMPLETE")
    return {"event": "cloudinary-readiness", "provider": PROVIDER_ID, "ready": not blockers,
            "blockers": sorted(dict.fromkeys(blockers)), "credentials": creds, "config": cfg,
            "backend_selected": backend, "index": index, "authorization": auth, "network_calls": 0,
            "real_calls_made": 0, "price": "PENDING_OWNER",
            "key_scope_note": "the Cloudinary API secret is account-wide (no bucket-scoped key); a worker holding it "
                              "can reach every asset of the account: give media workers a dedicated product "
                              "environment key (PENDING_OWNER)",
            "actions": ["./dev.sh cloudinary prepare-config --tenant <tenant>   (then set cost_basis and plan limits)",
                        "./dev.sh cloudinary owner-verify --tenant <tenant> --name ... --actor-id ... --evidence-ref ...",
                        f"./dev.sh cloudinary authorize --tenant <tenant> --models {CAPABILITY} --name ... ",
                        "./dev.sh cloudinary billing-approve --tenant <tenant> ... (independent approver)",
                        "./dev.sh cloudinary go --tenant <tenant> --operator-id ... --max-requests N ...",
                        "./dev.sh cloudinary check   (HUMAN ONLY: one free read-only ping)",
                        "./dev.sh cloudinary grant --tenant <tenant> --write-tickets N   (media workers)",
                        "BN_MEDIA_STORE_BACKEND=cloudinary ./dev.sh up"],
            "doc_sources": list(DOCS)}


__all__ = ["API_BASE", "BACKEND", "admin_ping", "CAPABILITY", "CONFIG_ENV", "CRED_ENV", "CloudinaryAssetStore",
           "CloudinaryAuthorization", "CloudinaryCredentials", "CloudinaryError", "CloudinaryIndexView",
           "CloudinaryNotAuthorized", "CloudinaryNotConfigured", "DOCS", "GRANT_ENV", "GRANT_SCHEMA", "Governor",
           "GrantGovernor", "INDEX_ENV", "PULSE_EVERY_S", "PULSE_MAX_AGE_S", "pulse_codes", "write_pulse", "MAX_URL_TTL_S", "PROVIDER_ID", "RESOURCE_TYPES", "StoreSettings", "UsageJournal",
           "UsageLine", "api_signature", "claimed_tickets", "context_value", "default_config_path", "grant_path_from",
           "grant_ticket_key", "index_root_from", "read_grant", "readiness", "resource_type_for", "settings_problems",
           "store_from_env", "template_config", "write_grant"]

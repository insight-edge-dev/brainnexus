"""S3-compatible asset store behind the ``LocalAssetStore`` interface (Batch 8 lane C, sandbox, pre-T00).

Reuses the dev stack's object-store architecture (Garage, S3 API, path-style, SigV4 as in
``tools/infra/verify_dev_stack.py``) with no new dependency: stdlib SigV4 + the installed ``httpx``. The local store
stays the development default; this store is selected only with ``BN_MEDIA_STORE_BACKEND=s3``.

Key layout (same scoping as the local store)::

    <prefix>/<tenant_id>/<brand_id>/objects/<sha256>        bytes
    <prefix>/<tenant_id>/<brand_id>/meta/<sha256>.json      StoredAsset JSON
    <prefix>/<tenant_id>/<brand_id>/jobs/<job>.json         media-job commit record (Mission 39 lane F)

* Content addressed + idempotent: a second ``put`` of the same bytes returns the existing record (``duplicate``).
* Reads verify the sha256 (a mismatch raises ``AssetCorrupted``; never served). The object PUT also carries
  ``x-amz-content-sha256`` so the server rejects a body that changed in transit.
* Scope ids and hashes are validated with the local store's patterns (no key traversal).
* Credentials come from environment variable NAMES given in config, are held as ``SecretStr`` and never logged; a
  non-loopback endpoint must be https. Tests inject ``httpx.MockTransport``: no test reaches a real server.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import ipaddress
import json
import os
import xml.etree.ElementTree as ET  # noqa: S405 - parses only ListObjectsV2 responses of the configured store
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from brain_nexus.connectors.provider_types import MediaAssetRef, MediaKind
from brain_nexus.media.inspect import inspect_bytes
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import (
    _SCOPE_ID as _JOB_ID,
    _SHA,
    MAX_WORK_BYTES,
    AssetCorrupted,
    AssetNotFound,
    MediaStoreError,
    StoredAsset,
    StoreScopeError,
    _check,
)

BACKEND_ENV = "BN_MEDIA_STORE_BACKEND"  # "local" (default) | "s3" | "cloudinary" (Mission 41 lane B)
BACKENDS = ("local", "s3", "cloudinary")
ENV = {"endpoint": "BN_MEDIA_S3_ENDPOINT", "bucket": "BN_MEDIA_S3_BUCKET", "region": "BN_MEDIA_S3_REGION",
       "prefix": "BN_MEDIA_S3_PREFIX", "access_key_id": "BN_MEDIA_S3_ACCESS_KEY_ID",
       "secret_access_key": "BN_MEDIA_S3_SECRET_ACCESS_KEY"}
_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"


class S3StoreError(MediaStoreError):
    pass


class S3Config(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    endpoint: str = Field(min_length=8, max_length=300)
    bucket: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{1,62}$")
    region: str = Field(default="garage", pattern=r"^[a-z0-9-]{1,40}$")
    prefix: str = Field(default="media", pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")
    access_key_id: SecretStr
    secret_access_key: SecretStr

    def model_post_init(self, _: Any) -> None:
        u = urlsplit(self.endpoint)
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query:
            raise ValueError("endpoint must be http(s)://host[:port] without credentials")
        if u.scheme == "http" and not _loopback(u.hostname):
            raise ValueError("a non-loopback object store endpoint must use https")

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> S3Config:
        e = os.environ if env is None else env
        missing = [v for k, v in ENV.items() if k not in ("region", "prefix") and not e.get(v)]
        if missing:
            raise S3StoreError(f"S3 media store not configured: missing {missing}")  # names only, never values
        vals: dict[str, Any] = {k: e[v] for k, v in ENV.items() if e.get(v)}
        return cls(**vals)


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def sigv4_headers(*, method: str, url: str, region: str, access_key_id: str, secret_access_key: str,
                  payload_sha256: str, now: dt.datetime, extra: dict[str, str] | None = None,
                  service: str = "s3") -> dict[str, str]:
    """AWS Signature Version 4 header signing (path-style). Returns the headers to send, incl. Authorization."""
    u = urlsplit(url)
    host = u.netloc
    amz, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    hdrs = {"host": host, "x-amz-content-sha256": payload_sha256, "x-amz-date": amz,
            **{k.lower(): v.strip() for k, v in (extra or {}).items()}}
    signed = ";".join(sorted(hdrs))
    pairs = []
    for part in filter(None, u.query.split("&")):
        k, _, v = part.partition("=")
        pairs.append((quote(_unq(k), safe="-_.~"), quote(_unq(v), safe="-_.~")))
    cq = "&".join(f"{k}={v}" for k, v in sorted(pairs))
    path = quote(_unq(u.path) or "/", safe="/-_.~")
    canon = "\n".join([method, path, cq, *(f"{k}:{hdrs[k]}" for k in sorted(hdrs)), "", signed, payload_sha256])
    scope = f"{day}/{region}/{service}/aws4_request"
    sts = "\n".join(["AWS4-HMAC-SHA256", amz, scope, hashlib.sha256(canon.encode()).hexdigest()])
    k = ("AWS4" + secret_access_key).encode()
    for p in (day, region, service, "aws4_request"):
        k = hmac.new(k, p.encode(), hashlib.sha256).digest()
    sig = hmac.new(k, sts.encode(), hashlib.sha256).hexdigest()
    out = {k2: v for k2, v in hdrs.items() if k2 != "host"}
    out["Authorization"] = f"AWS4-HMAC-SHA256 Credential={access_key_id}/{scope}, SignedHeaders={signed}, Signature={sig}"
    return out


def _unq(s: str) -> str:
    from urllib.parse import unquote

    return unquote(s)


class S3AssetStore:
    """Same public interface as ``LocalAssetStore`` (put/head/get/list/delete/cleanup_partials/to_ref)."""

    backend = "s3"

    def __init__(self, cfg: S3Config, *, transport: httpx.BaseTransport | None = None, timeout_s: float = 30.0,
                 clock: Any = None):
        self.cfg = cfg
        self._client = httpx.Client(transport=transport, timeout=timeout_s, follow_redirects=False)
        self._clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))

    def __repr__(self) -> str:  # never expose credentials
        return f"S3AssetStore(endpoint={self.cfg.endpoint!r}, bucket={self.cfg.bucket!r}, prefix={self.cfg.prefix!r})"

    # -- keys / http
    def _key(self, tenant_id: str, brand_id: str | None, *parts: str) -> str:
        _check(tenant_id, brand_id)
        return "/".join((self.cfg.prefix.strip("/"), tenant_id, str(brand_id), *parts))

    def _obj_keys(self, tenant_id: str, brand_id: str, sha: str) -> tuple[str, str]:
        if not _SHA.match(sha):
            raise AssetNotFound("invalid content hash")
        return (self._key(tenant_id, brand_id, "objects", sha), self._key(tenant_id, brand_id, "meta", f"{sha}.json"))

    def _req(self, method: str, key: str = "", *, body: bytes = b"", query: str = "",
             content_type: str | None = None) -> httpx.Response:
        url = f"{self.cfg.endpoint.rstrip('/')}/{self.cfg.bucket}/{quote(key, safe='/-_.~')}" if key else \
            f"{self.cfg.endpoint.rstrip('/')}/{self.cfg.bucket}"
        if query:
            url += "?" + query
        extra = {"content-type": content_type} if content_type else None
        h = sigv4_headers(method=method, url=url, region=self.cfg.region,
                          access_key_id=self.cfg.access_key_id.get_secret_value(),
                          secret_access_key=self.cfg.secret_access_key.get_secret_value(),
                          payload_sha256=hashlib.sha256(body).hexdigest(), now=self._clock(), extra=extra)
        try:
            r = self._client.request(method, url, content=body if body else None, headers=h)
        except httpx.HTTPError as e:
            raise S3StoreError(f"object store unreachable: {type(e).__name__}") from e
        if r.status_code >= 500 or r.status_code in (400, 401, 403):
            raise S3StoreError(f"object store refused {method}: HTTP {r.status_code}")
        return r

    # -- interface
    def put(self, tenant_id: str, brand_id: str, data: bytes, provenance: Provenance, *, label: str = "") -> StoredAsset:
        if len(data) > MAX_WORK_BYTES:
            raise ValueError("asset exceeds the sandbox size bound")
        info = inspect_bytes(data)
        okey, mkey = self._obj_keys(tenant_id, brand_id, info.sha256)
        try:
            return self.head(tenant_id, brand_id, info.sha256).model_copy(update={"duplicate": True})
        except AssetNotFound:
            pass
        r = self._req("PUT", okey, body=data, content_type=info.mime_type or "application/octet-stream")
        if r.status_code not in (200, 201):
            raise S3StoreError(f"object PUT failed: HTTP {r.status_code}")
        etag = r.headers.get("etag", "").strip('"')
        if etag and len(etag) == 32 and etag != hashlib.md5(data, usedforsecurity=False).hexdigest():
            raise S3StoreError("object store ETag does not match the uploaded bytes")
        rec = StoredAsset(sha256=info.sha256, tenant_id=tenant_id, brand_id=brand_id, byte_size=len(data), info=info,
                          provenance=provenance, label=label[:200])
        r2 = self._req("PUT", mkey, body=rec.model_dump_json().encode("utf-8"), content_type="application/json")
        if r2.status_code not in (200, 201):
            raise S3StoreError(f"metadata PUT failed: HTTP {r2.status_code}")
        return rec

    def head(self, tenant_id: str, brand_id: str, sha: str) -> StoredAsset:
        _, mkey = self._obj_keys(tenant_id, brand_id, sha)
        r = self._req("GET", mkey)
        if r.status_code == 404:
            raise AssetNotFound(sha)
        rec = StoredAsset.model_validate_json(r.content)
        if (rec.tenant_id, rec.brand_id, rec.sha256) != (tenant_id, brand_id, sha):
            raise AssetNotFound(sha)  # metadata that does not belong to this scope is never returned
        return rec

    def get(self, tenant_id: str, brand_id: str, sha: str) -> bytes:
        okey, _ = self._obj_keys(tenant_id, brand_id, sha)
        r = self._req("GET", okey)
        if r.status_code == 404:
            raise AssetNotFound(sha)
        if hashlib.sha256(r.content).hexdigest() != sha:
            raise AssetCorrupted(f"content hash mismatch for {sha[:12]}")
        return r.content

    def _list_keys(self, prefix: str) -> list[str]:
        keys: list[str] = []
        token: str | None = None
        for _ in range(1000):
            q = "list-type=2&prefix=" + quote(prefix, safe="-_.~")
            if token:
                q += "&continuation-token=" + quote(token, safe="-_.~")
            r = self._req("GET", query=q)
            root = ET.fromstring(r.content)  # noqa: S314 - response of the configured store, bounded
            keys += [c.findtext(f"{_NS}Key") or "" for c in root.iter(f"{_NS}Contents")]
            if (root.findtext(f"{_NS}IsTruncated") or "false") != "true":
                break
            token = root.findtext(f"{_NS}NextContinuationToken")
        return keys

    def list(self, tenant_id: str, brand_id: str) -> list[StoredAsset]:
        base = self._key(tenant_id, brand_id, "meta") + "/"
        shas = sorted(k[len(base):-5] for k in self._list_keys(base) if k.endswith(".json"))
        return [self.head(tenant_id, brand_id, s) for s in shas if _SHA.match(s)]

    def delete(self, tenant_id: str, brand_id: str, sha: str) -> bool:
        okey, mkey = self._obj_keys(tenant_id, brand_id, sha)
        codes = [self._req("DELETE", k).status_code for k in (mkey, okey)]
        return any(c in (200, 204) for c in codes)

    def left(self, tenant_id: str, brand_id: str, sha: str) -> bool:
        """Is anything of this file still in the bucket?"""
        return any(k in self._list_keys(k) for k in self._obj_keys(tenant_id, brand_id, sha))

    def cleanup_partials(self, tenant_id: str, brand_id: str) -> int:
        """Remove orphan objects without metadata (an interrupted put). S3 has no partial objects."""
        obase, mbase = self._key(tenant_id, brand_id, "objects") + "/", self._key(tenant_id, brand_id, "meta") + "/"
        metas = {k[len(mbase):-5] for k in self._list_keys(mbase)}
        n = 0
        for k in self._list_keys(obase):
            if k[len(obase):] not in metas:
                self._req("DELETE", k)
                n += 1
        return n

    def to_ref(self, rec: StoredAsset, asset_id: str | None = None) -> MediaAssetRef:
        kind = {"image": MediaKind.IMAGE, "audio": MediaKind.AUDIO, "video": MediaKind.VIDEO}.get(rec.info.kind,
                                                                                                    MediaKind.TEXT)
        okey, _ = self._obj_keys(rec.tenant_id, rec.brand_id, rec.sha256)
        ref = (f"mock://s3/{rec.tenant_id}/{rec.brand_id}/{rec.sha256}" if rec.provenance.synthetic
               else f"s3://{self.cfg.bucket}/{okey}")
        return MediaAssetRef(asset_id=asset_id or f"s3-{rec.sha256[:16]}", kind=kind,
                             mime_type=rec.info.mime_type or "application/octet-stream", sha256=rec.sha256,
                             byte_size=rec.byte_size, storage_ref=ref, width=rec.info.width, height=rec.info.height,
                             duration_ms=rec.info.duration_ms, provider_id=rec.provenance.provider_id,
                             request_id=rec.provenance.request_id, synthetic=rec.provenance.synthetic)

    def journal_path(self, tenant_id: str, brand_id: str, job_id: str) -> Any:
        raise StoreScopeError("S3 journals have no local path; use read_journal / write_journal")

    # -- job journals (Mission 39 lane F): ``<prefix>/<tenant>/<brand>/jobs/<job_id>.json``
    backend = "s3"

    def storage_key(self, tenant_id: str, brand_id: str, sha: str) -> str:
        return self._obj_keys(tenant_id, brand_id, sha)[0]

    def _journal_key(self, tenant_id: str, brand_id: str, job_id: str) -> str:
        if not _JOB_ID.match(job_id):
            raise StoreScopeError("invalid job id")
        return self._key(tenant_id, brand_id, "jobs", f"{job_id}.json")

    def read_journal(self, tenant_id: str, brand_id: str, job_id: str) -> dict | None:
        r = self._req("GET", self._journal_key(tenant_id, brand_id, job_id))
        if r.status_code == 404:
            return None
        try:
            obj = json.loads(r.content)
        except ValueError:
            return None
        return obj if isinstance(obj, dict) else None

    def write_journal(self, tenant_id: str, brand_id: str, job_id: str, obj: dict) -> None:
        body = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
        r = self._req("PUT", self._journal_key(tenant_id, brand_id, job_id), body=body, content_type="application/json")
        if r.status_code not in (200, 201):
            raise S3StoreError(f"journal PUT failed: HTTP {r.status_code}")


def selected_backend(env: Any = None) -> str:
    """The backend NAME selected by ``BN_MEDIA_STORE_BACKEND`` (``local`` when unset). Unknown values are returned
    as given (lower case) so the factory refuses them explicitly; nothing is constructed here."""
    e = os.environ if env is None else env
    return ((e.get(BACKEND_ENV) if hasattr(e, "get") else None) or "local").strip().lower()


def tiered(managed: Any, local_root: str | None, *, read_only: bool = False, keep_local: bool = False) -> Any:
    """Mission 43 (D5): the managed store with the local working tier in front of it. Storing an asset writes the shared
    local volume; only ``promote`` uploads (``media.deliverables``: final deliverables and approved reusable assets)."""
    from brain_nexus.media.store import LocalAssetStore
    from brain_nexus.media.tiered_store import TieredStore

    root = (local_root or "").strip() or str(managed.index_root / "_working")
    return TieredStore(managed, LocalAssetStore(root), read_only=read_only, keep_local=keep_local)


def store_from_env(local_root: str | None, env: dict[str, str] | None = None, *, db: Any = None,
                   index_only: bool = False, owner_check: Any = None) -> Any:
    """The configured media store: ``local`` (default; needs a root), ``s3`` (needs every BN_MEDIA_S3_* name) or,
    Mission 41 lane B, ``cloudinary`` (credentials + owner-verified config + a live human activation, checked in the
    database when ``db`` is given and through a database-issued grant otherwise; ``index_only`` returns the
    credential-free metadata view; both with the local working tier, see ``tiered``). A refusal raises a ``MediaStoreError``; there is never a silent fallback."""
    from brain_nexus.media.store import LocalAssetStore

    e = os.environ if env is None else env
    backend = selected_backend(e)
    if backend == "s3":
        return S3AssetStore(S3Config.from_env(dict(e)))
    if backend == "cloudinary":
        from brain_nexus.media import cloudinary_store

        return tiered(cloudinary_store.store_from_env(e, db=db, local_root=local_root, index_only=index_only,
                                                      owner_check=owner_check), local_root, read_only=index_only,
                      keep_local=cloudinary_store.on_server(e))
    if backend != "local":
        raise S3StoreError(f"unknown {BACKEND_ENV} {backend!r} (local | s3 | cloudinary)")
    if not local_root:
        raise S3StoreError("local media store root is not configured")
    return LocalAssetStore(local_root)


__all__ = ["BACKENDS", "BACKEND_ENV", "ENV", "S3AssetStore", "S3Config", "S3StoreError", "selected_backend",
           "sigv4_headers", "store_from_env", "tiered"]

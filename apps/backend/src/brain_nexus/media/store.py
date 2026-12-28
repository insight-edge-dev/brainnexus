"""Content-addressed local asset store, tenant + brand scoped (Batch 6 lane D, sandbox, pre-T00).

Layout under an explicit root directory (never a default inside the repository)::

    <root>/<tenant_id>/<brand_id>/objects/<sha[:2]>/<sha256>      bytes
    <root>/<tenant_id>/<brand_id>/meta/<sha256>.json               StoredAsset (inspection + provenance)
    <root>/<tenant_id>/<brand_id>/tmp/*.partial                    in-flight writes (cleaned on recovery)

* Writes are atomic (temp file + fsync + ``os.replace``) and idempotent: putting the same bytes again returns the
  existing record (``duplicate=True``) and never rewrites it.
* Reads verify the content hash; a mismatch raises ``AssetCorrupted`` (never served).
* Scope is part of the path; ids are validated against a strict pattern (no traversal). One brand can never read,
  list or delete another brand's assets: a lookup under another scope is ``AssetNotFound``.
* Only ``synthetic`` sandbox assets can be expressed as a ``MediaAssetRef`` (``mock://``); a real asset needs the
  provisioned ``s3://`` object store (not available here), so ``to_ref`` refuses it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.connectors.provider_types import MediaAssetRef, MediaKind
from brain_nexus.media.inspect import MediaInfo, inspect_bytes
from brain_nexus.media.rights import Provenance

_SCOPE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
MAX_ASSET_BYTES = 64 * 1024 * 1024  # sandbox bound per asset that comes in from outside or goes out to a managed store
# what the own renderer keeps between two steps: the joined shots of a Short with real photographs are nearly lossless
# and larger than anything that is uploaded or delivered (Mission 44, D-61)
MAX_WORK_BYTES = 512 * 1024 * 1024


class AssetNotFound(LookupError):
    pass


class AssetPurged(RuntimeError):
    """A person removed this file for good. It is not used any more, also while its bytes still wait for their removal."""

    def __init__(self, sha: str):
        super().__init__(f"the file {sha[:12]} was removed for good and can no longer be used")


class MediaStoreError(RuntimeError):
    """A configured media store backend is unavailable, unauthorized or refused (Mission 41 lane B: the common base of
    ``S3StoreError`` and ``CloudinaryError``). Messages name settings and codes, never values."""


class AssetCorrupted(RuntimeError):
    pass


class StoreScopeError(ValueError):
    pass


class StoredAsset(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sha256: str
    tenant_id: str
    brand_id: str
    byte_size: int = Field(ge=0)
    info: MediaInfo
    provenance: Provenance
    label: str = ""
    duplicate: bool = False


def _check(tenant_id: str, brand_id: str | None) -> None:
    if not brand_id:
        raise StoreScopeError("assets are brand scoped: brand_id is required")
    for v in (tenant_id, brand_id):
        if not _SCOPE_ID.match(v or ""):
            raise StoreScopeError("invalid scope id")


class StoreOfPieces:
    """What the making of a piece reads and writes. A file whose record says PURGED is refused here: its steps read through this, and a job
    for the media worker asks for every input file before it starts. What the piece itself just stored is its own, also with the same bytes."""

    def __init__(self, store: Any, db: Any):
        self._store, self._db, self._made = store, db, set[tuple[str, str, str]]()

    def __getattr__(self, name: str) -> Any:
        if name == "_store":  # a copy that is not built yet
            raise AttributeError(name)
        return getattr(self._store, name)

    def ask(self, tenant_id: str, brand_id: str, sha: str) -> None:
        from brain_nexus.media.lifecycle import MediaAssetRegistry

        if (tenant_id, brand_id, sha) not in self._made:
            a = MediaAssetRegistry(self._db).get(tenant_id, brand_id, sha)
            if a is not None and a["state"] == "PURGED":
                raise AssetPurged(sha)

    def put(self, tenant_id: str, brand_id: str, *args: Any, **kwargs: Any) -> StoredAsset:
        rec = self._store.put(tenant_id, brand_id, *args, **kwargs)
        self._made.add((tenant_id, brand_id, rec.sha256))
        return rec

    def head(self, tenant_id: str, brand_id: str, sha: str) -> StoredAsset:
        self.ask(tenant_id, brand_id, sha)
        return self._store.head(tenant_id, brand_id, sha)

    def get(self, tenant_id: str, brand_id: str, sha: str) -> bytes:
        self.ask(tenant_id, brand_id, sha)
        return self._store.get(tenant_id, brand_id, sha)


class LocalAssetStore:
    def __init__(self, root: str | os.PathLike[str]):
        self.root = Path(root)

    def _base(self, tenant_id: str, brand_id: str | None) -> Path:
        _check(tenant_id, brand_id)
        return self.root / tenant_id / str(brand_id)

    def _paths(self, tenant_id: str, brand_id: str, sha: str) -> tuple[Path, Path]:
        if not _SHA.match(sha):
            raise AssetNotFound("invalid content hash")
        b = self._base(tenant_id, brand_id)
        return b / "objects" / sha[:2] / sha, b / "meta" / f"{sha}.json"

    def put(self, tenant_id: str, brand_id: str, data: bytes, provenance: Provenance, *, label: str = "",
            _fail_after_temp: bool = False) -> StoredAsset:
        if len(data) > MAX_WORK_BYTES:
            raise ValueError("asset exceeds the sandbox size bound")
        info = inspect_bytes(data)
        obj, meta = self._paths(tenant_id, brand_id, info.sha256)
        if obj.exists() and meta.exists():
            prior = self.head(tenant_id, brand_id, info.sha256)
            return prior.model_copy(update={"duplicate": True})
        tmp_dir = self._base(tenant_id, brand_id) / "tmp"
        for d in (obj.parent, meta.parent, tmp_dir):
            d.mkdir(parents=True, exist_ok=True)
        tmp = tmp_dir / f"{uuid.uuid4().hex}.partial"
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if _fail_after_temp:  # test hook: simulate a crash between the temp write and the commit
            raise OSError("simulated crash after temp write")
        os.replace(tmp, obj)
        rec = StoredAsset(sha256=info.sha256, tenant_id=tenant_id, brand_id=brand_id, byte_size=len(data), info=info,
                          provenance=provenance, label=label[:200])
        mtmp = tmp_dir / f"{uuid.uuid4().hex}.partial"
        mtmp.write_text(rec.model_dump_json(), encoding="utf-8")
        os.replace(mtmp, meta)
        return rec

    def head(self, tenant_id: str, brand_id: str, sha: str) -> StoredAsset:
        obj, meta = self._paths(tenant_id, brand_id, sha)
        if not (obj.exists() and meta.exists()):
            raise AssetNotFound(sha)
        return StoredAsset.model_validate_json(meta.read_text(encoding="utf-8"))

    def get(self, tenant_id: str, brand_id: str, sha: str) -> bytes:
        obj, _ = self._paths(tenant_id, brand_id, sha)
        if not obj.exists():
            raise AssetNotFound(sha)
        data = obj.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise AssetCorrupted(f"content hash mismatch for {sha[:12]}")
        return data

    def list(self, tenant_id: str, brand_id: str) -> list[StoredAsset]:
        d = self._base(tenant_id, brand_id) / "meta"
        if not d.exists():
            return []
        return [StoredAsset.model_validate_json(p.read_text(encoding="utf-8")) for p in sorted(d.glob("*.json"))]

    def delete(self, tenant_id: str, brand_id: str, sha: str) -> bool:
        obj, meta = self._paths(tenant_id, brand_id, sha)
        found = obj.exists() or meta.exists()
        for p in (obj, meta):  # the content first: while it cannot be removed, its record says so
            if p.exists():
                p.unlink()
        return found

    def left(self, tenant_id: str, brand_id: str, sha: str) -> bool:
        """Is anything of this file still on the disk?"""
        return any(p.exists() for p in self._paths(tenant_id, brand_id, sha))

    def content_there(self, tenant_id: str, brand_id: str, sha: str) -> bool:
        """Is the content itself on the disk? Its note alone is not the file."""
        return self._paths(tenant_id, brand_id, sha)[0].is_file()

    def cleanup_partials(self, tenant_id: str, brand_id: str) -> int:
        """Recovery: remove in-flight temp files and orphan objects without metadata. Returns the count removed."""
        base, n = self._base(tenant_id, brand_id), 0
        for p in (base / "tmp").glob("*.partial") if (base / "tmp").exists() else ():
            p.unlink()
            n += 1
        objs = base / "objects"
        if objs.exists():
            for p in objs.glob("*/*"):
                if not (base / "meta" / f"{p.name}.json").exists():
                    p.unlink()
                    n += 1
        return n

    def to_ref(self, rec: StoredAsset, asset_id: str | None = None) -> MediaAssetRef:
        if not rec.provenance.synthetic:
            raise StoreScopeError("a non-synthetic asset needs the provisioned s3:// object store (not available "
                                  "in the sandbox); no MediaAssetRef is issued")
        kind = {"image": MediaKind.IMAGE, "audio": MediaKind.AUDIO, "video": MediaKind.VIDEO}.get(rec.info.kind,
                                                                                                    MediaKind.TEXT)
        return MediaAssetRef(asset_id=asset_id or f"local-{rec.sha256[:16]}", kind=kind,
                             mime_type=rec.info.mime_type or "application/octet-stream", sha256=rec.sha256,
                             byte_size=rec.byte_size,
                             storage_ref=f"mock://local/{rec.tenant_id}/{rec.brand_id}/{rec.sha256}",
                             width=rec.info.width, height=rec.info.height, duration_ms=rec.info.duration_ms,
                             provider_id=rec.provenance.provider_id, request_id=rec.provenance.request_id,
                             synthetic=True)

    def journal_path(self, tenant_id: str, brand_id: str, job_id: str) -> Path:
        if not _SCOPE_ID.match(job_id):
            raise StoreScopeError("invalid job id")
        p = self._base(tenant_id, brand_id) / "jobs" / f"{job_id}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    # -- job journals (Mission 39 lane F): the same interface on every backend
    backend = "local"

    def storage_key(self, tenant_id: str, brand_id: str, sha: str) -> str:
        _check(tenant_id, brand_id)
        return f"{tenant_id}/{brand_id}/objects/{sha[:2]}/{sha}"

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


def write_json_atomic(path: Path, obj: object) -> None:
    tmp = path.with_suffix(path.suffix + f".{uuid.uuid4().hex}.partial")
    tmp.write_text(json.dumps(obj, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


__all__ = ["AssetCorrupted", "AssetNotFound", "LocalAssetStore", "MAX_ASSET_BYTES", "MAX_WORK_BYTES", "MediaStoreError", "StoreScopeError",
           "StoredAsset", "write_json_atomic"]

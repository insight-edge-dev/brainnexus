"""Sandbox media store (batch 5 lane B): the default ``asset_sink`` / ``asset_reader`` for adapters.

Adapters never return bytes: generated media is written through ``asset_sink(data, mime, meta) -> MediaAssetRef`` and
only the reference travels. This in-memory store computes the sha256, returns ``mock://`` references and can read the
bytes back (for multimodal *input*) after re-verifying the checksum. It is process-local and holds nothing durable;
object storage (``s3://``) is a later, separately approved integration.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any

from brain_nexus.connectors.provider_types import MediaAssetRef, MediaKind

_KIND_BY_PREFIX = {"image/": MediaKind.IMAGE, "audio/": MediaKind.AUDIO, "video/": MediaKind.VIDEO, "text/": MediaKind.TEXT}


class MockAssetStore:
    def __init__(self, *, synthetic: bool = True, max_bytes: int = 64 * 1024 * 1024):
        self._lock = threading.Lock()
        self._blobs: dict[str, bytes] = {}
        self.synthetic = synthetic
        self.max_bytes = max_bytes

    def sink(self, data: bytes, mime: str, meta: dict[str, Any]) -> MediaAssetRef:
        if not isinstance(data, (bytes, bytearray)) or len(data) > self.max_bytes:
            raise ValueError("asset bytes missing or too large")
        digest = hashlib.sha256(data).hexdigest()
        kind = next((k for p, k in _KIND_BY_PREFIX.items() if mime.startswith(p)), None)
        if kind is None:
            raise ValueError("unsupported asset mime type")
        with self._lock:
            self._blobs[digest] = bytes(data)
        return MediaAssetRef(
            asset_id=f"asset-{digest[:32]}",
            kind=kind,
            mime_type=mime,
            sha256=digest,
            byte_size=len(data),
            storage_ref=f"mock://assets/{digest}",
            width=meta.get("width"),
            height=meta.get("height"),
            duration_ms=meta.get("duration_ms"),
            provider_id=meta.get("provider_id"),
            model_id=meta.get("model_id"),
            request_id=meta.get("request_id"),
            synthetic=bool(meta.get("synthetic", self.synthetic)),
        )

    def reader(self, ref: MediaAssetRef) -> bytes:
        with self._lock:
            data = self._blobs.get(ref.sha256)
        if data is None or ref.storage_ref != f"mock://assets/{ref.sha256}":
            raise LookupError("asset not found in sandbox store")
        if hashlib.sha256(data).hexdigest() != ref.sha256 or len(data) != ref.byte_size:
            raise LookupError("asset checksum mismatch")
        return data

    def __len__(self) -> int:
        with self._lock:
            return len(self._blobs)

    def __bool__(self) -> bool:  # an empty store is still a store (``store or default`` must not replace it)
        return True


class PaidFileStore(MockAssetStore):
    """The files real providers answered with (Mission 44, D-56). A provider hands a picture over once: it is on disk before
    anything else happens to it, so an ended program or a refused later step never loses what was paid for.

    One file per content hash in ``folder`` (git-ignored, next to the provider configuration) with a small note of its
    origin. Reading falls back to the disk, also in another process. The brand's media store stays the place a piece is
    made from; nothing here is served to anyone."""

    def __init__(self, folder: Path, *, max_bytes: int = 400 * 1024 * 1024):
        super().__init__(synthetic=False, max_bytes=max_bytes)
        self.folder = Path(folder)

    def _path(self, sha256: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise LookupError("not a content hash")
        return self.folder / sha256[:2] / sha256

    def sink(self, data: bytes, mime: str, meta: dict[str, Any]) -> MediaAssetRef:
        ref = super().sink(data, mime, meta)
        if ref.synthetic:
            return ref
        try:
            p = self._path(ref.sha256)
            p.parent.mkdir(parents=True, exist_ok=True)
            for path, body in ((p, bytes(data)), (p.with_suffix(".json"), json.dumps(
                    ref.model_dump(mode="json"), indent=1, sort_keys=True).encode("utf-8"))):
                if not path.is_file():
                    tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.part")
                    tmp.write_bytes(body)
                    os.replace(tmp, path)
        except OSError as e:  # the answer is paid for and still in memory: a full disk must not turn it into a failure
            logging.getLogger(__name__).error("a paid file could not be kept on disk (%s)", type(e).__name__)
        return ref

    @staticmethod
    def orders(folder: Path) -> dict[str, str | None]:
        """Every file below ``folder`` (content and note, by its path) with the supplier's reference of the order that brought it; None when
        no readable note says it. Hidden files at the top (the id of the storage) are not files of an order."""
        found: dict[str, str | None] = {}
        for p in sorted(folder.rglob("*")) if folder.is_dir() else ():
            if p.is_file() and not (p.parent == folder and p.name.startswith(".")):
                note, ref = p if p.suffix == ".json" else p.with_suffix(".json"), None
                with contextlib.suppress(OSError, ValueError, AttributeError):
                    ref = json.loads(note.read_text(encoding="utf-8")).get("request_id")
                found[p.relative_to(folder).as_posix()] = str(ref) if ref else None
        return found

    def reader(self, ref: MediaAssetRef) -> bytes:
        with contextlib.suppress(LookupError):
            return super().reader(ref)
        try:
            data = self._path(ref.sha256).read_bytes()
        except OSError:
            raise LookupError("the paid file is not kept on this computer") from None
        if hashlib.sha256(data).hexdigest() != ref.sha256 or len(data) != ref.byte_size:
            raise LookupError("asset checksum mismatch")
        return data

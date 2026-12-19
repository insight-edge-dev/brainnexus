"""Sandbox media store (batch 5 lane B): the default ``asset_sink`` / ``asset_reader`` for adapters.

Adapters never return bytes: generated media is written through ``asset_sink(data, mime, meta) -> MediaAssetRef`` and
only the reference travels. This in-memory store computes the sha256, returns ``mock://`` references and can read the
bytes back (for multimodal *input*) after re-verifying the checksum. It is process-local and holds nothing durable;
object storage (``s3://``) is a later, separately approved integration.
"""

from __future__ import annotations

import hashlib
import threading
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

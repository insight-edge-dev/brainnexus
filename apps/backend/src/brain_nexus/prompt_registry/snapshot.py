"""Pinned registry snapshot loader (sandbox, pre-T00).

The snapshot is generated from the frozen reference by
``tools/central_brain/build_registry_snapshot.py`` and committed together with a SHA-256 sidecar.
Loading verifies the digest first: a modified or truncated snapshot is refused (fail closed),
so the runtime can never silently execute against an edited registry (T06: "checksum mismatch ->
refuse").
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"
SNAPSHOT_PATH = DATA_DIR / "registry_snapshot.json"
DIGEST_PATH = DATA_DIR / "registry_snapshot.sha256"
# Earlier snapshots with the same roles, tools, owners, steps and mappings, in other words (2026-12-27: own wording). A plan
# or candidate that was made with one of them stays valid. Proof: build_registry_snapshot.py --same-structure-as <file>.
WORDING_ONLY_PREDECESSORS = frozenset({"6a56b8ad60e31422895df90456ec4aeb9b2455462afe18a2f480f1fc99d27189"})


def same_registry(recorded: str | None, current: str | None) -> bool:
    """A recorded snapshot digest still stands for the current registry."""
    return bool(recorded) and (recorded == current or (recorded in WORDING_ONLY_PREDECESSORS and current == _pinned_digest()))


@lru_cache(maxsize=1)
def _pinned_digest() -> str:
    return pinned_snapshot()["_sha256"]


class RegistryIntegrityError(RuntimeError):
    """The registry snapshot is missing, unreadable or does not match its pinned digest."""


def load_snapshot_bytes(raw: bytes, expected_sha256: str) -> dict[str, Any]:
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected_sha256:
        raise RegistryIntegrityError(f"registry snapshot digest mismatch (expected {expected_sha256[:12]}…, "
                                     f"got {actual[:12]}…); refusing to load")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or data.get("snapshot_version") != "1.0.0":
        raise RegistryIntegrityError("unsupported registry snapshot version")
    data["_sha256"] = actual
    return data


def read_pinned(json_path: Path = SNAPSHOT_PATH, digest_path: Path = DIGEST_PATH) -> dict[str, Any]:
    try:
        raw = json_path.read_bytes()
        expected = digest_path.read_text(encoding="utf-8").split()[0]
    except (OSError, IndexError) as e:
        raise RegistryIntegrityError(f"registry snapshot unavailable: {type(e).__name__}") from e
    return load_snapshot_bytes(raw, expected)


@lru_cache(maxsize=1)
def pinned_snapshot() -> dict[str, Any]:
    """Process-wide verified snapshot (read once)."""
    return read_pinned()

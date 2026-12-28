"""Releases with a real proof of a throwaway authority, for the Mission 47 tests. The keys live only in this process."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

from brain_nexus.core import release_gate as G
from brain_nexus.core import release_manifest as RM
from brain_nexus.core import release_provenance as P

ROOT = Path(__file__).resolve().parents[5]
BASE = "b" * 40


def tool(rel: str) -> Any:
    """A program of ``tools`` or ``infra`` as a module."""
    spec = importlib.util.spec_from_file_location(Path(rel).name.split(".")[0], ROOT / rel)
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@lru_cache(maxsize=1)
def authority() -> tuple[Any, dict[str, Any]]:
    a = tool("tools/ci/release_rehearsal/authority.py").Authority()
    t = a.trust(P.load_trust())
    return a, {**t, "root": json.dumps(t["trusted_root"])}


@lru_cache(maxsize=1)
def _manifest() -> dict[str, Any]:
    return RM.build(ROOT)[0]


def manifest(commit: str, tree: str = "e" * 40) -> dict[str, Any]:
    m = json.loads(json.dumps({k: v for k, v in _manifest().items() if k != "manifest_sha256"}))
    m["source"] = {"commit": commit, "tree": tree, "uncommitted_files": 0}
    return {**m, "manifest_sha256": RM._sha(RM.canonical(m))}


def package(commit: str = "a" * 40, **change: Any) -> str:
    """The description of a release with every check passed. ``change`` replaces fields; ``failed`` and ``without`` name checks."""
    failed, without = change.pop("failed", ()), change.pop("without", ())
    p = {"format": P.FORMAT, "repository": P.load_trust()["repository"], "commit": commit, "tree": "e" * 40, "created_at": "2026-12-28T00:00:00.000Z",
         "images": {k: f"{P.load_trust()['images']}{k}@sha256:{n * 64}" for k, n in zip(P.IMAGES, "123")}, "manifest": manifest(commit),
         "checks": [{"id": k, "result": "failure" if k in failed else "success", "source": "invented run"} for k in G.CHECKS if k not in without],
         "runs": {"ci": "1", "release": "2"}}
    return json.dumps({**p, **change}, sort_keys=True)


def proof(raw: str, **kw: Any) -> dict[str, Any]:
    a, trust = authority()
    return a.attest(raw, trust, kw.pop("commit", None) or json.loads(raw)["commit"], **kw)


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout

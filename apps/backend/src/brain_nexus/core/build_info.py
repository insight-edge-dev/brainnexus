"""Which build runs here (Mission 45): its short commit and the time of it, read once when the server starts.

An installed release says so itself in its manifest (``BN_RELEASE_MANIFEST``, ``core.release_manifest``). A working copy asks
git. Where neither exists the answer is ``unknown``; no version is ever made up. It is information for people who are signed
in, and it proves nothing about a signature (that is what the page of the release says).
"""

from __future__ import annotations

import subprocess
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from brain_nexus.core.contracts import format_utc
from brain_nexus.core.release_manifest import installed

UNKNOWN: dict[str, Any] = {"source": "unknown", "commit": None, "built_at": None, "changed": None}


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(Path(__file__).resolve().parent), *args], capture_output=True, text=True,
                          check=False, timeout=10)


def read_build() -> dict[str, Any]:
    if m := installed():
        src = m["source"]
        return {"source": "release", "commit": str(src["commit"])[:8], "built_at": m["created_at"],
                "changed": bool(src.get("uncommitted_files"))}
    try:
        said = _git("log", "-1", "--format=%h %cI", "--abbrev=8")
        commit, _, at = said.stdout.strip().partition(" ")
        if said.returncode or not commit:
            return UNKNOWN
        return {"source": "checkout", "commit": commit, "built_at": format_utc(datetime.fromisoformat(at)),
                "changed": _git("diff-index", "--quiet", "HEAD", "--").returncode != 0}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return UNKNOWN


@lru_cache(maxsize=1)
def running_build() -> dict[str, Any]:
    """What this process was started from: a later commit in the folder does not change what runs."""
    return read_build()


__all__ = ["read_build", "running_build"]

"""Mission 45: the build that runs says where it comes from, and never invents a version."""

from __future__ import annotations

import json
import re

import pytest

from brain_nexus.core import build_info, release_manifest
from brain_nexus.core.release_manifest import ENV, FORMAT, _sha, canonical

WIRE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")


def _manifest(path, **source):
    body = {"format": FORMAT, "created_at": "2026-12-27T00:00:00.000Z",
            "source": {"commit": "a" * 40, "tree": "b" * 40, "uncommitted_files": 0, **source}}
    path.write_text(json.dumps({**body, "manifest_sha256": _sha(canonical(body))}), encoding="utf-8")
    return path


def test_a_release_names_the_commit_of_its_manifest(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV, str(_manifest(tmp_path / "m.json")))
    assert build_info.read_build() == {"source": "release", "commit": "aaaaaaaa", "built_at": "2026-12-27T00:00:00.000Z", "changed": False}
    monkeypatch.setenv(ENV, str(_manifest(tmp_path / "n.json", uncommitted_files=2)))
    assert build_info.read_build()["changed"] is True


def test_a_changed_manifest_is_not_believed(tmp_path, monkeypatch):
    p = _manifest(tmp_path / "m.json")
    p.write_text(p.read_text(encoding="utf-8").replace("a" * 40, "c" * 40), encoding="utf-8")
    monkeypatch.setenv(ENV, str(p))
    assert release_manifest.installed() is None
    assert build_info.read_build()["commit"] != "cccccccc"


def test_a_working_copy_names_its_commit_and_its_time(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    b = build_info.read_build()
    if b["source"] == "unknown":
        pytest.skip("this copy of the files has no history")
    assert b["source"] == "checkout" and re.fullmatch(r"[0-9a-f]{8,}", b["commit"]) and WIRE.match(b["built_at"])


def test_without_manifest_and_history_nothing_is_made_up(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)

    def gone(*_args):
        raise FileNotFoundError("git")
    monkeypatch.setattr(build_info, "_git", gone)
    assert build_info.read_build() == {"source": "unknown", "commit": None, "built_at": None, "changed": None}

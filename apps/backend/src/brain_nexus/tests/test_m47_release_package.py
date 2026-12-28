"""The description of a release (tools/release/package.py, PROPOSED ADR-0082): results come from the jobs of exactly one commit, nothing is typed in."""

from __future__ import annotations

import json
from typing import Any

import pytest

from brain_nexus.core import release_gate as G
from brain_nexus.core import release_provenance as P
from brain_nexus.tests.m47_release import ROOT, tool

T = tool("tools/release/package.py")
IMAGES = {k: f"{P.load_trust()['images']}{k}@sha256:{n * 64}" for k, n in zip(P.IMAGES, "123")}


@pytest.fixture(scope="module")
def commit() -> str:
    return T.RM.build(ROOT)[0]["source"]["commit"]


def lines(names: set[str], commit: str, run: int, **result: Any) -> str:
    return "\n".join(json.dumps({"name": n, "head_sha": commit, "run_id": run, "conclusion": result.get("of", {}).get(n, "success")}) for n in sorted(names))


CI = {n for _t, ci, _own, _f in G.CHECKS.values() for n in ci}
OWN = {n for _t, _ci, own, _f in G.CHECKS.values() for n in own}


def result(p: dict[str, Any]) -> dict[str, str]:
    return {c["id"]: c["result"] for c in p["checks"]}


def test_every_job_passed_and_the_server_can_read_it(commit):
    p = T.package(ROOT, lines(CI, commit, 7), lines(OWN, commit, 8), IMAGES)
    assert set(result(p).values()) == {"success"} and p["commit"] == commit and p["runs"] == {"ci": "7", "release": "8"}
    assert P.read_package(json.dumps(p), P.load_trust())["commit"] == commit


def test_a_failed_job_and_a_job_that_did_not_run_are_said(commit):
    secrets, rehearsal = "secret scan and ignore rules", G.REHEARSAL_JOB.format("recover")
    p = T.package(ROOT, lines(CI, commit, 7, of={secrets: "failure"}), lines(OWN - {rehearsal}, commit, 8), IMAGES)
    assert result(p)["secrets"] == "failure" and result(p)["rehearsal_restore"] == "missing" and result(p)["rehearsal_update"] == "success"
    again = lines(CI, commit, 7, of={secrets: "failure"}) + "\n" + lines({secrets}, commit, 7)   # a second job with the same name does not wash it clean
    assert result(T.package(ROOT, again, lines(OWN, commit, 8), IMAGES))["secrets"] == "failure"
    unfinished = lines(CI, commit, 7, of={secrets: None})
    assert result(T.package(ROOT, unfinished, lines(OWN, commit, 8), IMAGES))["secrets"] == "missing"


@pytest.mark.parametrize("ci", ["other", "two", "none"])
def test_jobs_of_another_commit_or_of_several_runs_are_refused(commit, ci):
    raw = {"other": lines(CI, "f" * 40, 7), "two": lines(CI, commit, 7) + "\n" + lines(CI, commit, 9), "none": ""}[ci]
    with pytest.raises(ValueError):
        T.package(ROOT, raw, lines(OWN, commit, 8), IMAGES)


def test_an_image_without_its_digest_is_no_release(commit):
    p = T.package(ROOT, lines(CI, commit, 7), lines(OWN, commit, 8), {**IMAGES, "backend": f"{P.load_trust()['images']}backend:newest"})
    with pytest.raises(P.NotTrusted):
        P.read_package(json.dumps(p), P.load_trust())

"""Mission 38: K-S1 (production images cannot re-enable development auth) and K-S5 (independent recovery evidence).

DB-free. Recovery evidence is verified by ``tools/ci/recovery_evidence.py`` (the same file the locked production
workflow runs); every adversarial case below must be REFUSED. Identifiers are synthetic placeholders.
"""

from __future__ import annotations

import copy
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from brain_nexus.config import environment as envmod

REPO = Path(__file__).resolve().parents[5]
_spec = importlib.util.spec_from_file_location("recovery_evidence", REPO / "tools" / "ci" / "recovery_evidence.py")
rev = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(rev)

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
SHA = "a" * 40
REPO_NAME = "example-org/example-repo"
APP_ID, APP_SLUG = 900001, "bn-recovery-attestor"
DISPATCHER, OPERATOR = "release-dispatcher", "recovery-operator"


# ---- K-S1: backend image stamp ------------------------------------------------------------------------------
def test_production_image_refuses_dev_and_test_envs(tmp_path):
    stamp = tmp_path / "image-profile"
    stamp.write_text("production\n", encoding="utf-8")
    assert envmod.image_profile(stamp) == "production"
    for env in ("development", "test"):
        with pytest.raises(envmod.ConfigError, match="production image"):
            envmod.refuse_dev_env_in_production_image(env, "production")
    for env in ("staging", "production"):
        envmod.refuse_dev_env_in_production_image(env, "production")  # allowed


def test_unstamped_checkout_keeps_dev_and_resolve_sources_enforces_the_stamp(monkeypatch, tmp_path):
    assert envmod.image_profile(tmp_path / "absent") == ""
    envmod.refuse_dev_env_in_production_image("development", "")  # local checkout: unchanged
    stamp = tmp_path / "image-profile"
    stamp.write_text("production", encoding="utf-8")
    monkeypatch.setattr(envmod, "IMAGE_PROFILE_FILE", stamp)
    for raw in ("dev", "development", "test", None):  # None: unset BN_ENV defaults to dev -> refused in the image
        environ = {} if raw is None else {"BN_ENV": raw}
        with pytest.raises(envmod.ConfigError, match="production image"):
            envmod.resolve_sources(environ, tmp_path)
    assert envmod.resolve_sources({"BN_ENV": "production"}, tmp_path).env == "production"


def test_backend_dockerfile_stamps_the_image():
    text = (REPO / "apps" / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "/etc/brain-nexus/image-profile" in text and "BN_ENV=production" in text


def test_frontend_dockerfile_bakes_build_profile_and_env():
    text = (REPO / "apps" / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "BN_BUILD_PROFILE=production" in text and "BN_ENV=production" in text
    cfg = (REPO / "apps" / "frontend" / "next.config.ts").read_text(encoding="utf-8")
    assert "BN_BUILD_PROFILE" in cfg  # inlined at build time
    assert (REPO / "apps" / "frontend" / "instrumentation.ts").is_file()


# ---- K-S5: recovery evidence -------------------------------------------------------------------------------
def _issuers(**over):
    d = {"schema": rev.ISSUERS_SCHEMA, "status": "APPROVED", "approval_reference": "OWNER-DECISION-PLACEHOLDER",
         "repository": REPO_NAME, "environment": "production", "deployment_target": "prod-core-1",
         "issuers": [{"app_id": APP_ID, "app_slug": APP_SLUG, "operator_logins": [OPERATOR]}]}
    d.update(over)
    return d


def _evidence(check, eid, **over):
    issued = (NOW - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    d = {"schema": rev.EVIDENCE_SCHEMA, "check": check, "repository": REPO_NAME, "environment": "production",
         "deployment_target": "prod-core-1", "commit": SHA, "issuer_app_id": APP_ID, "issued_at": issued,
         "evidence_id": eid, "attested_by": OPERATOR, "artifact": {"name": "bn-backup-20261222.tar", "sha256": "b" * 64}}
    if check == "backup-readiness":
        d["restore_drill"] = {"archive_sha256": "b" * 64, "duration_s": 412,
                              "completed_at": (NOW - timedelta(hours=2)).isoformat()}
    else:
        d["artifact"] = {"name": "release-0001", "sha256": "c" * 64}
        d["rollback_to"] = {"release_id": "release-0000", "backend_digest": "sha256:" + "d" * 64,
                            "frontend_digest": "sha256:" + "e" * 64}
    d.update(over)
    return d


def _run(check, ev, *, app_id=APP_ID, slug=APP_SLUG, sha=SHA, completed=None, conclusion="success"):
    return {"name": check, "head_sha": sha, "status": "completed", "conclusion": conclusion,
            "completed_at": (completed or NOW - timedelta(minutes=30)).isoformat().replace("+00:00", "Z"),
            "app": {"id": app_id, "slug": slug},
            "output": {"summary": ev if isinstance(ev, str) else json.dumps(ev)}}


def _good_runs():
    return {"check_runs": [_run("backup-readiness", _evidence("backup-readiness", "ev-backup-0000000001")),
                           _run("rollback-readiness", _evidence("rollback-readiness", "ev-rollbk-0000000001"))]}


def _verify(runs=None, issuers=None, consumed=frozenset(), actor=DISPATCHER, checks=("backup-readiness",
            "rollback-readiness"), sha=SHA):
    return rev.verify(runs if runs is not None else _good_runs(), issuers if issuers is not None else _issuers(),
                      set(consumed), repo=REPO_NAME, sha=sha, actor=actor, checks=list(checks), now=NOW)


def test_valid_independent_evidence_is_accepted():
    assert _verify() == []


def test_committed_issuer_file_fails_closed_until_owner_approval():
    committed = json.loads((REPO / "infra/deploy/release/trusted_recovery_issuers.json").read_text("utf-8"))
    assert committed["status"] == "PENDING_OWNER" and committed["issuers"] == []
    problems = _verify(issuers=committed)
    assert problems and "not APPROVED" in problems[0]


@pytest.mark.parametrize("mutate,needle", [
    (lambda i: i.update(status="PENDING_OWNER"), "not APPROVED"),
    (lambda i: i.update(approval_reference=None), "approval_reference"),
    (lambda i: i.update(repository="someone/else"), "repository"),
    (lambda i: i.update(issuers=[]), "no approved issuer"),
    (lambda i: i["issuers"][0].update(app_id=15368, app_slug="github-actions"), "GitHub-operated"),
    (lambda i: i["issuers"][0].update(app_slug="github-actions"), "GitHub-operated"),
    (lambda i: i["issuers"][0].update(operator_logins=[]), "operator_logins"),
])
def test_issuer_configuration_refusals(mutate, needle):
    cfg = _issuers()
    mutate(cfg)
    problems = _verify(issuers=cfg)
    assert problems and needle in problems[0], problems


def test_github_actions_forgery_is_refused_even_alongside_valid_evidence():
    runs = _good_runs()
    forged = _run("backup-readiness", _evidence("backup-readiness", "ev-forged-000000000"), app_id=15368,
                  slug="github-actions")
    runs["check_runs"].append(forged)
    problems = _verify(runs=runs)
    assert any("GitHub-operated app" in p and "forged" in p for p in problems), problems
    # the same forgery with a spoofed id but the actions slug, or an unknown app, is refused too
    for app_id, slug in ((424242, "github-actions"), (424242, "someone-elses-app")):
        r = _good_runs()
        r["check_runs"][0]["app"] = {"id": app_id, "slug": slug}
        assert _verify(runs=r), (app_id, slug)


@pytest.mark.parametrize("field,value,needle", [
    ("repository", "attacker/fork", "repository"),
    ("environment", "staging", "environment"),
    ("deployment_target", "other-host", "deployment_target"),
    ("commit", "f" * 40, "commit"),
    ("issuer_app_id", 900002, "issuer_app_id"),
    ("check", "rollback-readiness", "check"),
    ("schema", "bn.recovery-evidence.v0", "schema"),
    ("attested_by", DISPATCHER, "attested_by"),
    ("attested_by", "random-person", "attested_by"),
    ("evidence_id", "short", "evidence_id"),
    ("artifact", {"name": "x", "sha256": "nothex"}, "artifact"),
    ("issued_at", (NOW - timedelta(days=3)).isoformat(), "issued_at"),
    ("issued_at", (NOW + timedelta(hours=2)).isoformat(), "issued_at"),
    ("issued_at", "yesterday", "timestamp"),
])
def test_tampered_evidence_documents_are_refused(field, value, needle):
    runs = _good_runs()
    ev = json.loads(runs["check_runs"][0]["output"]["summary"])
    ev[field] = value
    runs["check_runs"][0]["output"]["summary"] = json.dumps(ev)
    problems = _verify(runs=runs)
    assert any(needle in p for p in problems), problems


def test_check_run_level_refusals():
    cases = {
        "another commit": lambda r: r.update(head_sha="f" * 40),
        "not completed/success": lambda r: r.update(conclusion="failure"),
        "stale": lambda r: r.update(completed_at=(NOW - timedelta(days=2)).isoformat()),
        "not a JSON": lambda r: r["output"].update(summary="all good, trust me"),
        "app slug does not match": lambda r: r["app"].update(slug="renamed-app"),
    }
    for needle, mutate in cases.items():
        runs = _good_runs()
        mutate(runs["check_runs"][0])
        problems = _verify(runs=runs)
        assert any(needle in p for p in problems), (needle, problems)


def test_missing_evidence_and_duplicates_fail_closed():
    runs = _good_runs()
    runs["check_runs"] = runs["check_runs"][1:]
    assert any("no check run" in p for p in _verify(runs=runs))
    dup = _good_runs()
    dup["check_runs"].append(copy.deepcopy(dup["check_runs"][0]))
    assert any("exactly one" in p for p in _verify(runs=dup))
    assert _verify(runs={"not": "runs"}) == ["check runs document is malformed"]


def test_replay_and_self_attestation_are_refused():
    assert any("replay" in p for p in _verify(consumed={"ev-backup-0000000001"}))
    same = _good_runs()
    ev = json.loads(same["check_runs"][1]["output"]["summary"])
    ev["evidence_id"] = "ev-backup-0000000001"
    same["check_runs"][1]["output"]["summary"] = json.dumps(ev)
    assert "same evidence_id" in " ".join(_verify(runs=same))
    # the operator dispatching the release cannot attest for it
    assert any("cannot attest" in p for p in _verify(actor=OPERATOR))


def test_backup_and_rollback_bindings():
    runs = _good_runs()
    ev = json.loads(runs["check_runs"][0]["output"]["summary"])
    ev["restore_drill"]["archive_sha256"] = "9" * 64  # drill of a different archive
    runs["check_runs"][0]["output"]["summary"] = json.dumps(ev)
    assert any("restore drill" in p for p in _verify(runs=runs))
    runs = _good_runs()
    ev = json.loads(runs["check_runs"][1]["output"]["summary"])
    ev["rollback_to"]["backend_digest"] = "latest"  # tag, not a digest
    runs["check_runs"][1]["output"]["summary"] = json.dumps(ev)
    assert any("rollback_to" in p for p in _verify(runs=runs))


def test_bad_invocation_inputs_fail_closed():
    assert _verify(sha="abc") == ["commit is not a full 40-hex SHA"]
    assert _verify(actor="") == ["dispatching actor missing"]
    assert _verify(checks=("backup-readiness", "backup-readiness"))[0].startswith("checks must be")


def test_cli_refuses_with_committed_config(tmp_path):
    runs = tmp_path / "runs.json"
    runs.write_text(json.dumps(_good_runs()), encoding="utf-8")
    rc = rev.main(["--check-runs", str(runs),
                   "--issuers", str(REPO / "infra/deploy/release/trusted_recovery_issuers.json"),
                   "--consumed", str(REPO / "infra/deploy/release/consumed_evidence.txt"),
                   "--repo", REPO_NAME, "--sha", SHA, "--actor", DISPATCHER,
                   "--check", "backup-readiness", "--check", "rollback-readiness"])
    assert rc == 1


def test_production_workflow_uses_the_verifier_and_no_repository_variable():
    wf = (REPO / ".github/workflows/production.yml").read_text(encoding="utf-8")
    assert "tools/ci/recovery_evidence.py" in wf and "trusted_recovery_issuers.json" in wf
    assert "PRODUCTION_RECOVERY_APP_ID" not in wf  # a repository variable is no longer an issuer authority
    assert "if: ${{ false }}" in wf and "exit 1" in wf  # production job stays locked
    assert "checks: read" in wf and "write" not in wf.split("jobs:")[0]  # read-only permissions

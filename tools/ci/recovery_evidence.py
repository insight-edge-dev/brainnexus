#!/usr/bin/env python3
"""Mission 38 (K-S5): verify independent backup / rollback evidence for a production release candidate.

Run by ``.github/workflows/production.yml`` (job ``recovery``) and by the backend test suite. Standard library only;
it never makes a network call: the workflow fetches the commit's check runs with ``gh api`` and passes the JSON here.

Trust model (fail closed at every step):

* **Issuer.** A check run is evidence only if it was created by a GitHub App listed in the reviewed, committed file
  ``infra/deploy/release/trusted_recovery_issuers.json`` (``status`` must be ``APPROVED``, with an approval reference).
  GitHub authenticates the app behind a check run, and only that app's installation can create one under its id.
  The **GitHub Actions app** (and other GitHub-operated apps) is refused by id *and* by slug, because any workflow
  with ``checks: write`` could otherwise forge the evidence. If any check with the same name comes from an
  untrusted or forbidden app, the release fails: that is treated as a forgery attempt.
* **Binding.** The check run's summary is a JSON evidence document (``bn.recovery-evidence.v1``) that must name the
  same repository, environment, deployment target, commit and check, plus the artifact (backup archive or rollback
  release) by name and sha256. The issuing app id inside the document must match the app that created the check.
* **Freshness.** ``issued_at`` and the check's ``completed_at`` must be within ``--max-age`` (default 24 h), not in the
  future (5 min skew), and ``issued_at`` must not be after ``completed_at``.
* **Replay.** ``evidence_id`` is single-use: it must not appear in the committed consumed-evidence list, and the
  backup and rollback evidence must have different ids.
* **No self-attestation.** ``attested_by`` must be a named operator of that issuer and must differ from the actor who
  dispatched the release.
* **Ledger binding (K-S6, Mission 38 lane H; optional ``--ledger``).** With the release ledger
  (``infra/deploy/release/releases.tsv.example`` format, kept outside the repository), the rollback evidence's
  ``rollback_to`` must name exactly one ledger release with a real (non-placeholder) approval reference, and its
  backend/frontend digests must equal that ledger line's. ``--self-test`` runs the offline adversarial cases.

Exit 0 only when every requested check passes; otherwise prints the reasons (no secrets exist in these inputs) and
exits 1. Usage::

    recovery_evidence.py --check-runs runs.json --issuers trusted.json --consumed consumed.txt \\
        --repo OWNER/NAME --sha <40-hex> --actor <login> --check backup-readiness --check rollback-readiness
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

EVIDENCE_SCHEMA = "bn.recovery-evidence.v1"
ISSUERS_SCHEMA = "bn.trusted-recovery-issuers.v1"
CHECKS = ("backup-readiness", "rollback-readiness")
# GitHub-operated apps can be driven by any workflow or bot in the repository: never an independent issuer.
FORBIDDEN_APP_IDS = frozenset({15368})  # github-actions on github.com
FORBIDDEN_APP_SLUGS = frozenset({"github-actions", "dependabot", "github-advanced-security", "copilot"})
SHA = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
EVIDENCE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{15,63}$")
ARTIFACT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
SKEW = timedelta(minutes=5)


class Refused(Exception):
    pass


def _ts(value: Any, what: str) -> datetime:
    if not isinstance(value, str):
        raise Refused(f"{what} missing")
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise Refused(f"{what} is not an ISO-8601 timestamp") from None
    if t.tzinfo is None:
        raise Refused(f"{what} has no timezone")
    return t.astimezone(timezone.utc)


def load_issuers(cfg: dict[str, Any], repo: str) -> dict[str, Any]:
    """Validate the committed trusted-issuer file; returns it. Refuses anything not explicitly approved."""
    if cfg.get("schema") != ISSUERS_SCHEMA:
        raise Refused("trusted issuer file: wrong schema")
    if cfg.get("status") != "APPROVED":
        raise Refused(f"trusted issuer file: status is {cfg.get('status')!r}, not APPROVED (owner decision pending)")
    if not isinstance(cfg.get("approval_reference"), str) or len(cfg["approval_reference"].strip()) < 3:
        raise Refused("trusted issuer file: approval_reference missing")
    if cfg.get("repository") != repo:
        raise Refused("trusted issuer file: repository does not match this repository")
    if not isinstance(cfg.get("environment"), str) or not cfg["environment"]:
        raise Refused("trusted issuer file: environment missing")
    if not isinstance(cfg.get("deployment_target"), str) or not cfg["deployment_target"]:
        raise Refused("trusted issuer file: deployment_target missing")
    issuers = cfg.get("issuers")
    if not isinstance(issuers, list) or not issuers:
        raise Refused("trusted issuer file: no approved issuer")
    seen: set[int] = set()
    for i in issuers:
        app_id, slug, ops = i.get("app_id"), i.get("app_slug"), i.get("operator_logins")
        if not isinstance(app_id, int) or isinstance(app_id, bool) or app_id <= 0:
            raise Refused("trusted issuer file: app_id must be a positive integer")
        if app_id in FORBIDDEN_APP_IDS or not isinstance(slug, str) or slug.lower() in FORBIDDEN_APP_SLUGS:
            raise Refused(f"trusted issuer file: app {app_id} ({slug}) is a GitHub-operated app and cannot attest")
        if not isinstance(ops, list) or not ops or not all(isinstance(o, str) and LOGIN.match(o) for o in ops):
            raise Refused(f"trusted issuer file: app {app_id} needs named operator_logins")
        if app_id in seen:
            raise Refused("trusted issuer file: duplicate app_id")
        seen.add(app_id)
    return cfg


def _check_one(name: str, runs: list[dict[str, Any]], cfg: dict[str, Any], *, repo: str, sha: str, actor: str,
               consumed: set[str], now: datetime, max_age: timedelta) -> str:
    trusted = {i["app_id"]: i for i in cfg["issuers"]}
    same = [r for r in runs if r.get("name") == name]
    if not same:
        raise Refused(f"{name}: no check run for this commit")
    for r in same:
        app = r.get("app") or {}
        app_id, slug = app.get("id"), str(app.get("slug") or "").lower()
        if app_id in FORBIDDEN_APP_IDS or slug in FORBIDDEN_APP_SLUGS:
            raise Refused(f"{name}: a check run with this name was created by a GitHub-operated app ({slug or app_id});"
                          " treated as forged evidence")
        if app_id not in trusted:
            raise Refused(f"{name}: a check run with this name was created by an untrusted app ({slug or app_id})")
    if len(same) != 1:
        raise Refused(f"{name}: expected exactly one check run, found {len(same)}")
    run = same[0]
    issuer = trusted[run["app"]["id"]]
    if str(run["app"].get("slug") or "") != issuer["app_slug"]:
        raise Refused(f"{name}: app slug does not match the approved issuer")
    if run.get("head_sha") != sha:
        raise Refused(f"{name}: check run is for another commit")
    if run.get("status") != "completed" or run.get("conclusion") != "success":
        raise Refused(f"{name}: check run is not completed/success")
    completed = _ts(run.get("completed_at"), f"{name}: completed_at")
    if completed > now + SKEW or now - completed > max_age:
        raise Refused(f"{name}: evidence is stale or from the future")

    summary = ((run.get("output") or {}).get("summary") or "").strip()
    try:
        ev = json.loads(summary)
    except ValueError:
        raise Refused(f"{name}: check summary is not a JSON evidence document") from None
    if not isinstance(ev, dict) or ev.get("schema") != EVIDENCE_SCHEMA:
        raise Refused(f"{name}: evidence schema must be {EVIDENCE_SCHEMA}")
    expect = {"check": name, "repository": repo, "environment": cfg["environment"],
              "deployment_target": cfg["deployment_target"], "commit": sha, "issuer_app_id": run["app"]["id"]}
    for k, v in expect.items():
        if ev.get(k) != v:
            raise Refused(f"{name}: evidence {k} does not match")
    issued = _ts(ev.get("issued_at"), f"{name}: issued_at")
    if issued > completed + SKEW or issued > now + SKEW or now - issued > max_age:
        raise Refused(f"{name}: issued_at is stale, in the future or after the check completed")
    eid = ev.get("evidence_id")
    if not isinstance(eid, str) or not EVIDENCE_ID.match(eid):
        raise Refused(f"{name}: evidence_id missing or malformed")
    if eid in consumed:
        raise Refused(f"{name}: evidence_id was already used (replay)")
    attested = ev.get("attested_by")
    if not isinstance(attested, str) or attested not in issuer["operator_logins"]:
        raise Refused(f"{name}: attested_by is not a named operator of the issuer")
    if attested.lower() == actor.lower():
        raise Refused(f"{name}: the release dispatcher cannot attest their own recovery evidence")
    art = ev.get("artifact")
    if not isinstance(art, dict) or not ARTIFACT_NAME.match(str(art.get("name") or "")) \
            or not SHA256.match(str(art.get("sha256") or "")):
        raise Refused(f"{name}: artifact name/sha256 missing or malformed")
    if name == "backup-readiness":
        drill = ev.get("restore_drill")
        if not isinstance(drill, dict) or drill.get("archive_sha256") != art["sha256"] \
                or not isinstance(drill.get("duration_s"), (int, float)) or drill["duration_s"] <= 0:
            raise Refused(f"{name}: restore drill must name the same archive sha256 and a positive duration")
        if _ts(drill.get("completed_at"), f"{name}: restore_drill.completed_at") > issued + SKEW:
            raise Refused(f"{name}: restore drill completed after the evidence was issued")
    else:
        rb = ev.get("rollback_to")
        if not isinstance(rb, dict) or not ARTIFACT_NAME.match(str(rb.get("release_id") or "")) \
                or not DIGEST.match(str(rb.get("backend_digest") or "")) \
                or not DIGEST.match(str(rb.get("frontend_digest") or "")):
            raise Refused(f"{name}: rollback_to needs release_id and sha256 image digests")
    return eid


LEDGER_REF = re.compile(r"^(?:[a-z0-9.-]+(?::[0-9]+)?/)?(?:[a-z0-9._-]+/)*brain-nexus-(backend|frontend)@(sha256:[0-9a-f]{64})$")
PLACEHOLDER_APPROVAL = ("PENDING", "HELD", "TBD", "TODO", "EXAMPLE", "SYNTHETIC")
ZERO_DIGEST = "sha256:" + "0" * 64


def parse_ledger(text: str) -> dict[str, dict[str, str] | None]:
    """Release ledger -> {release_id: {backend, frontend, schema, approval}}; ``None`` marks a duplicated id."""
    out: dict[str, dict[str, str] | None] = {}
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) != 5:
            raise Refused("release ledger: every line needs 5 TAB-separated columns")
        rid, b, f, schema, approval = (c.strip() for c in cols)
        mb, mf = LEDGER_REF.match(b), LEDGER_REF.match(f)
        if not (mb and mb.group(1) == "backend" and mf and mf.group(1) == "frontend"):
            raise Refused(f"release ledger: {rid}: image references must be brain-nexus-backend/frontend@sha256 digests")
        out[rid] = None if rid in out else {"backend": mb.group(2), "frontend": mf.group(2), "schema": schema,
                                             "approval": approval}
    return out


def _check_ledger(ev: dict[str, Any], ledger: dict[str, dict[str, str] | None]) -> None:
    rb = ev.get("rollback_to") or {}
    rid = rb.get("release_id")
    if rid not in ledger:
        raise Refused("rollback-readiness: rollback_to release is not in the release ledger")
    entry = ledger[rid]
    if entry is None:
        raise Refused("rollback-readiness: rollback_to release appears more than once in the ledger")
    if not entry["approval"] or entry["approval"].upper().startswith(PLACEHOLDER_APPROVAL):
        raise Refused("rollback-readiness: rollback_to release has no real approval reference in the ledger")
    if ZERO_DIGEST in (entry["backend"], entry["frontend"]):
        raise Refused("rollback-readiness: rollback_to release uses a placeholder digest in the ledger")
    if rb.get("backend_digest") != entry["backend"] or rb.get("frontend_digest") != entry["frontend"]:
        raise Refused("rollback-readiness: rollback_to digests do not match the release ledger")


def verify(runs_doc: dict[str, Any], issuers_doc: dict[str, Any], consumed: set[str], *, repo: str, sha: str,
           actor: str, checks: list[str], now: datetime | None = None,
           max_age: timedelta = timedelta(hours=24),
           ledger: dict[str, dict[str, str] | None] | None = None) -> list[str]:
    """Returns the list of reasons the evidence is refused (empty = accepted)."""
    now = now or datetime.now(timezone.utc)
    problems: list[str] = []
    if not SHA.match(sha):
        return ["commit is not a full 40-hex SHA"]
    if not LOGIN.match(actor or ""):
        return ["dispatching actor missing"]
    if not checks or any(c not in CHECKS for c in checks) or len(set(checks)) != len(checks):
        return [f"checks must be a subset of {list(CHECKS)} without repeats"]
    try:
        cfg = load_issuers(issuers_doc, repo)
    except Refused as e:
        return [str(e)]
    runs = runs_doc.get("check_runs") if isinstance(runs_doc, dict) else None
    if not isinstance(runs, list):
        return ["check runs document is malformed"]
    ids: dict[str, str] = {}
    for c in checks:
        try:
            ids[c] = _check_one(c, runs, cfg, repo=repo, sha=sha, actor=actor, consumed=consumed, now=now,
                                max_age=max_age)
            if c == "rollback-readiness" and ledger is not None:
                run = next(r for r in runs if r.get("name") == c)
                _check_ledger(json.loads(run["output"]["summary"]), ledger)
        except Refused as e:
            problems.append(str(e))
    if len(ids) == len(checks) and len(set(ids.values())) != len(ids):
        problems.append("backup and rollback evidence reuse the same evidence_id")
    return problems


def self_test() -> list[str]:
    """Offline adversarial cases with FICTIONAL fixtures (app id 999001, repo example/fixture). Returns failures."""
    now = datetime.now(timezone.utc)
    sha, repo, app_id, slug = "a" * 40, "example/fixture", 999001, "bn-recovery-fixture"
    bd, fd = "sha256:" + "b" * 64, "sha256:" + "c" * 64
    iss = {"schema": ISSUERS_SCHEMA, "status": "APPROVED", "approval_reference": "FIXTURE-APPROVAL", "repository": repo,
           "environment": "production", "deployment_target": "fixture-target",
           "issuers": [{"app_id": app_id, "app_slug": slug, "operator_logins": ["fixture-operator"]}]}
    ledger_text = (f"r-1\tbrain-nexus-backend@{bd}\tbrain-nexus-frontend@{fd}\t0029_x\tFIXTURE-T50-1\n"
                   f"r-pend\tbrain-nexus-backend@{bd}\tbrain-nexus-frontend@{fd}\t0029_x\tPENDING-T50\n")

    def ev(check: str, eid: str, **over: Any) -> dict[str, Any]:
        t = (now - timedelta(minutes=30)).isoformat()
        d: dict[str, Any] = {"schema": EVIDENCE_SCHEMA, "check": check, "repository": repo, "environment": "production",
                             "deployment_target": "fixture-target", "commit": sha, "issuer_app_id": app_id,
                             "issued_at": t, "evidence_id": eid, "attested_by": "fixture-operator",
                             "artifact": {"name": "archive-1", "sha256": "d" * 64}}
        if check == "backup-readiness":
            d["restore_drill"] = {"archive_sha256": "d" * 64, "duration_s": 42, "completed_at": t}
        else:
            d["rollback_to"] = {"release_id": "r-1", "backend_digest": bd, "frontend_digest": fd}
        d.update(over)
        return d

    def run(check: str, doc: dict[str, Any], **over: Any) -> dict[str, Any]:
        r = {"name": check, "app": {"id": app_id, "slug": slug}, "head_sha": sha, "status": "completed",
             "conclusion": "success", "completed_at": (now - timedelta(minutes=20)).isoformat(),
             "output": {"summary": json.dumps(doc)}}
        r.update(over)
        return r

    good = [run("backup-readiness", ev("backup-readiness", "fixture-backup-000001")),
            run("rollback-readiness", ev("rollback-readiness", "fixture-rollback-00001"))]
    ledger = parse_ledger(ledger_text)
    both = ["backup-readiness", "rollback-readiness"]

    def v(runs: list[dict[str, Any]], consumed: frozenset[str] = frozenset(), actor: str = "release-dispatcher",
          led: Any = ledger) -> list[str]:
        return verify({"check_runs": runs}, iss, set(consumed), repo=repo, sha=sha, actor=actor, checks=both,
                      now=now, ledger=led)

    rb = ev("rollback-readiness", "fixture-rollback-00001")
    forged = {
        "GitHub Actions app as issuer": good + [run("backup-readiness", ev("backup-readiness", "fixture-backup-000002"),
                                                    app={"id": 15368, "slug": "github-actions"})],
        "untrusted app": [run("backup-readiness", ev("backup-readiness", "fixture-backup-000001"),
                              app={"id": 4242, "slug": "someone"}), good[1]],
        "other commit": [run("backup-readiness", ev("backup-readiness", "fixture-backup-000001"), head_sha="e" * 40),
                         good[1]],
        "stale": [run("backup-readiness", ev("backup-readiness", "fixture-backup-000001"),
                      completed_at=(now - timedelta(hours=30)).isoformat()), good[1]],
        "wrong deployment target": [run("backup-readiness", ev("backup-readiness", "fixture-backup-000001",
                                                               deployment_target="other")), good[1]],
        "reused evidence id": [good[0], run("rollback-readiness", ev("rollback-readiness", "fixture-backup-000001"))],
        "ledger digest mismatch": [good[0], run("rollback-readiness", {**rb, "rollback_to": {
            **rb["rollback_to"], "backend_digest": "sha256:" + "f" * 64}})],
        "release not in ledger": [good[0], run("rollback-readiness", {**rb, "rollback_to": {
            **rb["rollback_to"], "release_id": "r-404"}})],
        "release with PENDING approval": [good[0], run("rollback-readiness", {**rb, "rollback_to": {
            **rb["rollback_to"], "release_id": "r-pend"}})],
    }
    fails = []
    if v(good):
        fails.append(f"valid fixture refused: {v(good)}")
    for name, runs in forged.items():
        if not v(runs):
            fails.append(f"accepted forged evidence: {name}")
    if not v(good, consumed=frozenset({"fixture-backup-000001"})):
        fails.append("accepted a replayed evidence id")
    if not v(good, actor="fixture-operator"):
        fails.append("accepted self-attestation by the dispatcher")
    try:
        parse_ledger("r-1\tbrain-nexus-backend:latest\tbrain-nexus-frontend@" + fd + "\t0029\tA-1\n")
        fails.append("ledger with a tag reference parsed")
    except Refused:
        pass
    return fails


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv == ["--self-test"]:
        fails = self_test()
        for f in fails:
            print(f"recovery evidence self-test: FAIL {f}")
        if not fails:
            print("recovery evidence self-test: OK (valid fixture accepted; GitHub Actions issuer, untrusted app, "
                  "other commit, stale, wrong target, reused id, replay, self-attestation, ledger digest mismatch, "
                  "release missing from / PENDING in the ledger and a tag-reference ledger all refused)")
        return 1 if fails else 0
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--check-runs", required=True, type=Path)
    ap.add_argument("--issuers", required=True, type=Path)
    ap.add_argument("--consumed", required=True, type=Path)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--actor", required=True)
    ap.add_argument("--check", action="append", required=True)
    ap.add_argument("--max-age-hours", type=float, default=24.0)
    ap.add_argument("--ledger", type=Path, default=None, help="release ledger (TSV) to bind rollback evidence to")
    a = ap.parse_args(argv)
    try:
        runs = json.loads(a.check_runs.read_text(encoding="utf-8"))
        issuers = json.loads(a.issuers.read_text(encoding="utf-8"))
        consumed = {ln.strip() for ln in a.consumed.read_text(encoding="utf-8").splitlines()
                    if ln.strip() and not ln.lstrip().startswith("#")}
        ledger = parse_ledger(a.ledger.read_text(encoding="utf-8")) if a.ledger is not None else None
    except (OSError, ValueError) as e:
        print(f"recovery evidence: REFUSED (input unreadable: {type(e).__name__})")
        return 1
    except Refused as e:
        print(f"recovery evidence: REFUSED ({e})")
        return 1
    problems = verify(runs, issuers, consumed, repo=a.repo, sha=a.sha, actor=a.actor, checks=a.check,
                      max_age=timedelta(hours=a.max_age_hours), ledger=ledger)
    if problems:
        print("recovery evidence: REFUSED")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"recovery evidence: accepted ({', '.join(a.check)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""One launch run on a named state, kept as one bundle of evidence (Mission 45, TR20-03).

The bundle holds what a person needs before deciding about a launch: every test of the green run by name, the abilities that
are still open, the way back, the seven sealed steps of the launch run (W25) and the release manifest. It is evidence that
the preparation was done and nothing more: the run ends HELD, records no GO, and the decision belongs to a named person.

Everything is read from its source: the tests from the logs of the green run, the open abilities from the pinned registry
and the list of open work, the way back from git and from the records of the backups. What a source does not say is written
down as missing; nothing is assumed. ``problems`` empty means that the bundle is complete, not that a launch is allowed.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from brain_nexus.core.contracts import format_utc

FORMAT = "bn-launch-bundle/1"
SUITE = "src/brain_nexus/tests/"
VERSIONS = "apps/backend/migrations/versions"
# Which tests answer which question of the launch run. A name without "::" means every test of that file.
SECURITY = (("access-to-every-address", "access", ("test_api_authz.py",)),
            ("walls-between-clients", "tenant_isolation", ("test_separation.py",)),
            ("keys-never-shown", "credentials", ("test_fm7_security.py",)),
            ("withdrawn-stays-withdrawn", "data_use", ("test_m38i_revocation.py",)))
DRILLS = (
    ("worker-killed-in-the-middle", "fault_restart", ("test_m37_a2_distributed_workers.py::"
     "test_media_worker_killed_mid_activity_resumes_on_restarted_worker_without_duplicate_render",)),
    ("same-post-ordered-twice", "duplicate_publish", ("test_m39_e2e_scenarios.py::test_e_duplicate_execution_never_double_publishes",)),
    ("provider-says-wait", "rate_limit", ("test_gateway_db.py::test_rate_limit_honours_retry_after_capped",)),
    ("everything-down-at-once", "alert", ("test_watchdog.py::test_total_primary_outage_detected_by_separate_process",)))
_STAMP = r"^(?:[^\t]*\t[^\t]*\t)?\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z "
_NAMED = re.compile(_STAMP + r"(PASSED|FAILED|ERROR|XFAIL|XPASS) (\S.*)$")
_SKIP = re.compile(_STAMP + r"SKIPPED \[(\d+)\] (.*)$")
_SUM = re.compile(_STAMP + r"=* ?((?:\d+ \w+(?:, )?)+) in [\d.]+s")
_PAGE = re.compile(_STAMP + r"\s+(✓|✘|-|ok|x)\s+\d+ (\[[^\]]+\] › .*?)(?: \([\d.]+m?s\))?$")
_PAGES = re.compile(_STAMP + r"\s+(\d+) (passed|failed|flaky|skipped|did not run)\b")
_GATE = re.compile(_STAMP + r"(✔|✖|﹣) (.*?) \([\d.]+ms\)")
_GATES = re.compile(_STAMP + r"ℹ (pass|fail|skipped|cancelled|todo) (\d+)$")
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_DOWN = "downgrade base"


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", timeout=120)
    if r.returncode != 0:
        raise ValueError(f"git {args[0]} failed: {r.stderr.strip()[:200]}")
    return r.stdout.strip()


# ---- the state -------------------------------------------------------------------------------------------------------
def state(root: Path, named: str) -> tuple[dict[str, Any], list[str]]:
    """The working copy must be exactly the state that was named: the code that runs is the code the bundle speaks of."""
    head, want = git(root, "rev-parse", "HEAD"), git(root, "rev-parse", f"{named}^{{commit}}")
    changed = [x for x in git(root, "status", "--porcelain").splitlines() if x]
    bad = [] if head == want else [f"the working copy is at {head[:12]}, not at the named state {want[:12]}"]
    bad += [f"{len(changed)} file(s) differ from the commit"] if changed else []
    return {"commit": head, "tree": git(root, "rev-parse", "HEAD^{tree}"), "changed_files": len(changed)}, bad


# ---- the tests ------------------------------------------------------------------------------------------------------
def fetch_run(run_id: str, folder: Path, root: Path) -> None:
    """The record of one GitHub run (read only): ``run.txt`` and one log for each job."""
    def gh(*args: str) -> bytes:
        for wait in (5, 20, None):  # reading only, so a lost connection may simply be tried again
            r = subprocess.run(["gh", *args], capture_output=True, timeout=600, cwd=root)
            if r.returncode == 0 or wait is None:
                break
            time.sleep(wait)
        if r.returncode != 0:
            raise ValueError(f"GitHub did not answer: {r.stderr.decode('utf-8', 'replace').strip()[:200]}")
        return r.stdout

    (folder / "logs").mkdir(parents=True, exist_ok=True)
    run = json.loads(gh("run", "view", run_id, "--json", "conclusion,status,headSha,url,createdAt,updatedAt,jobs"))
    jobs = run.pop("jobs")
    (folder / "run.txt").write_text(json.dumps(run), encoding="utf-8", newline="\n")
    (folder / "jobs.tsv").write_text("".join(f"{j['name']}\t{j['conclusion']}\t{j['startedAt']}\t{j['completedAt']}\t{j['databaseId']}\n"
                                             for j in jobs), encoding="utf-8", newline="\n")
    for j in jobs:
        (folder / "logs" / f"{j['databaseId']}.log").write_bytes(gh("run", "view", run_id, "--job", str(j["databaseId"]), "--log"))


def read_log(text: str) -> tuple[list[tuple[str, str, str]], Counter[str], bool]:
    """(kind, result, name) of every test the log names, what its own closing lines count, and whether the migrations were
    taken back to nothing and forward again."""
    names: list[tuple[str, str, str]] = []
    said: Counter[str] = Counter()
    down = False
    for raw in text.splitlines():
        line = _ANSI.sub("", raw)
        if (m := _NAMED.match(line)):
            names.append(("server", m[1].lower(), m[2]))
        elif (m := _SKIP.match(line)):
            names += [("server", "skipped", m[2])] * int(m[1])
        elif (m := _PAGE.match(line)):
            names.append(("pages", {"✓": "passed", "ok": "passed", "-": "skipped"}.get(m[1], "failed"), m[2]))
        elif (m := _GATE.match(line)):
            names.append(("messages", {"✔": "passed", "✖": "failed"}.get(m[1], "skipped"), m[2]))
        elif (m := _PAGES.match(line)):
            said[f"pages {m[2]}"] += int(m[1])
        elif (m := _GATES.match(line)):
            said[f"messages { {'pass': 'passed', 'fail': 'failed'}.get(m[1], m[1]) }"] += int(m[2])
        elif (m := _SUM.match(line)):
            for n, word in re.findall(r"(\d+) (\w+)", m[1]):
                said[f"server {word}"] += int(n)
        elif _DOWN in line and "migrations ok:" in line:
            down = True
    return names, said, down


def tests(folder: Path, root: Path, tree: str) -> tuple[dict[str, Any], list[tuple[str, str, str]], list[str]]:
    """Every test of the green run by name. The names must add up to what the run itself counted."""
    run = json.loads((folder / "run.txt").read_text(encoding="utf-8-sig"))
    rows = [x.split("\t") for x in (folder / "jobs.tsv").read_text(encoding="utf-8-sig").splitlines() if x.strip()]
    bad: list[str] = []
    if run.get("status") != "completed" or run.get("conclusion") != "success":
        bad.append(f"the run ended as {run.get('conclusion') or run.get('status')}, not green")
    if git(root, "rev-parse", f"{run['headSha']}^{{tree}}") != tree:
        bad.append(f"the run tested {run['headSha'][:12]}, whose files are not those of the named state")
    bad += [f"part of the run was not green: {r[0]} ({r[1]})" for r in rows if r[1] != "success"]
    names: list[tuple[str, str, str]] = []
    said: Counter[str] = Counter()
    down = False
    for r in rows:
        log = folder / "logs" / f"{r[4]}.log"
        if not log.is_file():
            bad.append(f"the log of one part is missing: {r[0]}")
            continue
        n, s, d = read_log(log.read_text(encoding="utf-8", errors="replace"))
        names, said, down = names + n, said + s, down or d
    names.sort()
    found = Counter(f"{k} {r}" for k, r, _ in names)
    for kind in ("server", "pages", "messages"):
        if not said[f"{kind} passed"]:
            bad.append(f"the run says nothing about the tests of the {kind}")
        for res in ("passed", "skipped", "failed"):
            if found[f"{kind} {res}"] != said[f"{kind} {res}"]:
                bad.append(f"{kind}: the run counts {said[f'{kind} {res}']} {res}, its log names {found[f'{kind} {res}']}")
        if found[f"{kind} failed"] or found[f"{kind} error"]:
            bad.append(f"{kind}: a test failed")
    return {"run": run.get("url"), "commit": run["headSha"], "finished_at": run.get("updatedAt"), "parts": len(rows), "counts": dict(sorted(found.items())),
            "named": len(names), "schema_taken_back_and_forward": down}, names, bad


def result_of(wanted: tuple[str, ...], names: list[tuple[str, str, str]]) -> str:
    """PASS only when every wanted test was run and passed; a test nobody ran is NOT_RUN, never PASS."""
    worst = "PASS"
    for w in wanted:
        full = SUITE + w
        hits = {r for k, r, n in names if k == "server" and (n == full or n.startswith((full + "[", full + "::", full + ":")))}
        if hits & {"failed", "error"}:
            return "FAIL"
        if hits != {"passed"}:
            worst = "NOT_RUN"
    return worst


# ---- what the launch run is asked ---------------------------------------------------------------------------------------
def metrics(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The newest figures of the server's own checks. A figure nobody could measure stays without a value."""
    return [{"metric_id": f"{r['measure']} of {r['subject']}"[:300], "value": r["value"], "source": "none" if r["value"] is None else "first_party",
             "observed_at": r["measured_at"] if isinstance(r["measured_at"], str) else format_utc(r["measured_at"])} for r in rows]


def question(brand: str, lanes: list[str], names: list[tuple[str, str, str]], summary: dict[str, Any], platforms: list[str],
             metrics: list[dict[str, Any]], way_back: str | None, facts: dict[str, Any] | None = None) -> dict[str, Any]:
    ref = str(summary.get("run") or "")[:300] or None
    drills = [{"drill_id": i, "kind": k, "result": result_of(t, names), "environment": "sandbox", "evidence_kind": "ci_log", "ref": ref}
              for i, k, t in DRILLS]
    drills += [{"drill_id": "schema-taken-back-and-forward", "kind": "rollback", "environment": "sandbox", "evidence_kind": "ci_log",
                "result": "PASS" if summary.get("schema_taken_back_and_forward") else "NOT_RUN", "ref": ref},
               # A program put back on an approved server has never been tried: said here so that it holds the run.
               {"drill_id": "program-put-back-on-a-server", "kind": "rollback", "environment": "staging", "evidence_kind": "manual",
                "result": "NOT_RUN", "ref": None}]
    extra = facts or {}
    if set(extra) - {"rights", "activation_phases", "canary"}:
        raise ValueError(f"unknown facts: {sorted(set(extra) - {'rights', 'activation_phases', 'canary'})}")
    return {"brand_id": brand, "launch_lanes": lanes, "drills": drills, "metrics": metrics[:100],
            "security_tests": [{"test_id": i, "area": a, "result": result_of(t, names), "evidence_kind": "ci_log", "ref": ref}
                               for i, a, t in SECURITY],
            "data_uses": [{"use_id": "texts-for-the-model", "kind": "prompt_context"}, {"use_id": "figures-added-up", "kind": "analytics_aggregate"}],
            "requested_platforms": platforms, "rollback_ref": way_back, **extra}


def judged(view: dict[str, Any]) -> list[str]:
    """What must be true of a launch run that prepares and decides nothing."""
    from brain_nexus.agents.central_brain.skills_analytics import chain_ok

    res = view.get("result") or {}
    steps = res.get("steps") or []
    bad = []
    if len(steps) != 7 or not chain_ok(steps):
        bad.append("the seven steps are not all there with an unbroken seal")
    if view.get("status") != "HELD" or view.get("approval_id"):
        bad.append(f"the launch run did not end held (it is {view.get('status')})")
    if res.get("published") is not False or res.get("applied") is not False or res.get("acceptance_evidence") is not False:
        bad.append("the launch run claims an effect or an acceptance")
    if len(steps) == 7:
        rows = {s["step"]: s["rows"] for s in steps}
        if any(r.get("go_recorded") for r in rows[6]) or not any(r.get("go_recorded") is False for r in rows[6]):
            bad.append("the launch run speaks of a recorded GO")
        if steps[6]["status"] != "BLOCKED":
            bad.append("the first publication is not blocked")
        rev = next((r for r in rows[3] if r.get("check") == "migration_revision"), {})
        if not rev.get("head") or rev.get("head") != rev.get("current"):
            bad.append(f"the database is at {rev.get('current')}, the program at {rev.get('head')}")
    return bad


# ---- open abilities -----------------------------------------------------------------------------------------------------
WHY = {"DISABLED_BY_SCOPE": "the platform is not in use", "BLOCKED_BY_POLICY": "it comes with or after a publication, which is switched off",
       "PROPOSED_ONLY": "it waits for a decision about its place and is switched off", "NO_PATH": "nothing in this workflow leads to it"}
# The YouTube script of W06 brings its hook and its description with it, and the run stops before they are used
NO_PROFILE, WAITS_FOR_PROFILE = "it waits for the owner's approved picture profile of YouTube", {("C020", "W06"), ("C026", "W06")}


def open_abilities(registry: Any, listed: Path | None) -> tuple[dict[str, Any], list[str]]:
    """Every ability of the pinned registry that a workflow needs and that nobody can use there, and every ability the list of
    open work does not call finished. A program alone is not enough: a step, a format or an address has to lead to it
    (``execution_audit``). ``built``: the program is there and tested for this workflow, only the way to it is switched off."""
    from brain_nexus.agents.central_brain.execution_audit import triples
    from brain_nexus.agents.central_brain.w06_youtube import APPROVED_YOUTUBE_CREATIVE_PROFILES

    gaps = []
    for (r, c, w), (group, detail) in triples(registry).items():
        impl = registry.implementation(r, c, w)
        ready = impl is not None and bool(impl.tests) and registry.executable_pair(r, c)
        if group != "EXECUTABLE" or not ready:
            why = NO_PROFILE if (c, w) in WAITS_FOR_PROFILE and not APPROVED_YOUTUBE_CREATIVE_PROFILES else WHY.get(group) or ("no program for this workflow" if impl is None else "no test" if not impl.tests else "switched off")
            gaps.append({"workflow": w, "role": r, "ability": c, "priority": registry.capabilities[c].priority, "why": why, "detail": detail, "built": ready})
    out: dict[str, Any] = {"workflows": len(registry.workflows), "needed": len(registry.mappings), "can_be_used": len(registry.mappings) - len(gaps),
                           "cannot_run": gaps, "reasons": dict(Counter(g["why"] for g in gaps).most_common()), "not_finished": None}
    if listed is None:
        return out, ["the list of open work was not given: abilities without a proof are not named"]
    rows = [r for r in csv.DictReader(io.StringIO(listed.read_text(encoding="utf-8-sig"))) if r.get("type") == "registry.capability"]
    if not rows:
        return out, ["the list of open work names no ability"]
    open_ = [{"ability": r["id"], "status": r["status"], "left": r.get("remaining_work", "")} for r in rows if r["status"].strip().upper() != "COMPLETE"]
    return {**out, "not_finished": open_, "listed": len(rows), "list_sha256": sha(listed.read_bytes())}, []


# ---- the way back -------------------------------------------------------------------------------------------------------
def _revisions(root: Path, commit: str) -> tuple[list[str], str]:
    lines = git(root, "grep", "-hE", r"^(down_)?revision(: [^=]+)? *=", commit, "--", VERSIONS).splitlines()
    revs = [m[1] for x in lines if (m := re.match(r'revision[^=]*= *"([^"]+)"', x))]
    below = {y for x in lines if x.startswith("down_revision") for y in re.findall(r'"([^"]+)"', x)}
    heads = set(revs) - below
    if len(heads) != 1:
        raise ValueError(f"{commit[:12]} has not one last migration but {sorted(heads)}")
    return sorted(revs), heads.pop()


def way_back(root: Path, before: str | None, commit: str, backups: Path | None) -> tuple[dict[str, Any], list[str]]:
    """To what one would go back: the state before, the migrations to undo and the backup that holds that state's data."""
    if not before:
        return {"before": None}, ["the state before was not named: there is no way back to write down"]
    old = git(root, "rev-parse", f"{before}^{{commit}}")
    had, old_head = _revisions(root, old)
    has, head = _revisions(root, commit)
    undo = sorted(set(has) - set(had), reverse=True)
    bad = ["the state before is the named state itself"] if old == commit else []
    found, note = None, "nobody said where the backups are"
    if backups is not None:
        note = f"no whole backup at {old_head} was found"
        for d in sorted((x for x in backups.iterdir() if re.fullmatch(r"\d{8}T\d{6}Z", x.name)), reverse=True):
            try:
                if json.loads((d / "expected_status.json").read_text(encoding="utf-8-sig")).get("revision") != old_head:
                    continue
                sums = [x.split(maxsplit=1) for x in (d / "SHA256SUMS").read_text(encoding="ascii").splitlines() if x.strip()]
            except (OSError, ValueError, AttributeError):
                continue
            if sums and all(_same(d / n.lstrip("*").strip(), want) for want, n in sums):
                found, note = d.name, "every file has its recorded digest"
                break
    checks = [] if backups is None or found is None else _checks(backups, found)
    if found is None:
        bad.append(f"way back: {note}")
    elif not any(c["verified"] for c in checks):
        bad.append(f"way back: nobody has tried to restore the backup {found}")
    return {"before": old, "before_revision": old_head, "now": commit, "now_revision": head, "migrations_to_undo": undo,
            "backup": found, "backup_note": note, "restore_checks": checks,
            "steps": ["Stop the workers and the publication, then the application.",
                      *([f"Restore the backup {found}: the newest migrations are not undone one by one, the data goes back as a whole."] if undo else
                        ["The database stays: both states have the same migrations."]),
                      f"Start the program of {old[:12]}.", "Compare counts, walls between clients and audit trails, then start the workers again."],
            "tried_on_a_server": False}, bad


def _same(f: Path, want: str) -> bool:
    try:
        h = hashlib.sha256()
        with f.open("rb") as fh:
            for part in iter(lambda: fh.read(1 << 20), b""):
                h.update(part)
        return h.hexdigest() == want
    except OSError:
        return False


def _checks(backups: Path, ident: str) -> list[dict[str, Any]]:
    out = []
    for f in sorted((backups / "restore_checks").glob("*.json")) if (backups / "restore_checks").is_dir() else []:
        try:
            r = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if r.get("backup") == ident:
            out.append({"at": f.stem, "verified": r.get("verified") is True, "problems": len(r.get("problems") or [])})
    return out


def uses(o: dict[str, Any]) -> str:
    return f"{o['can_be_used']} of {o['needed']} uses can be used; {len(o['cannot_run'])} cannot, {sum(g['built'] for g in o['cannot_run'])} of these are built and switched off"


# ---- the bundle --------------------------------------------------------------------------------------------------------
def summary(b: dict[str, Any]) -> str:
    t, o, w = b["tests"], b["open_abilities"], b["way_back"]
    steps = (b["launch_run"].get("result") or {}).get("steps") or []
    left = o["not_finished"]
    lines = [f"Launch run on {b['state']['commit']}, {b['made_at']}", "",
             "This bundle prepares a decision. It is not a permission: no GO is recorded, nothing was published or put into operation.", "",
             f"Tests: {t['named']} by name, {', '.join(f'{n} {k}' for k, n in t['counts'].items())}", f"       {t['run']}",
             f"Abilities in {o['workflows']} workflows: {uses(o)}", *(f"       {n}: {why}" for why, n in o["reasons"].items()),
             "       " + ("the list of open work was not given" if left is None else f"{len(left)} of {o['listed']} abilities are not finished"),
             f"Way back: to {str(w.get('before'))[:12]}, backup {w.get('backup')}, {len(w.get('migrations_to_undo') or [])} migration(s) to undo; "
             "never tried on a server", "", f"Launch run {b['launch_run'].get('execution_id')}: {b['launch_run'].get('status')}"]
    for s in steps:
        lines.append(f"  step {s['step']} {s['status']}: {len(s['findings'])} finding(s), {len(s['holds'])} hold(s)")
        lines += [f"    - {h}" for h in s["holds"]]
    lines += ["", "This bundle is complete." if b["complete"] else "This bundle is NOT complete:", *(f"  - {p}" for p in b["problems"])]
    return "\n".join(lines) + "\n"


def names_file(names: list[tuple[str, str, str]]) -> bytes:
    return "".join(f"{k}\t{r}\t{n}\n" for k, r, n in names).encode()


def write(out: Path, b: dict[str, Any], names: list[tuple[str, str, str]], manifest: dict[str, Any], sbom: dict[str, Any]) -> str:
    """Writes the files and their digests; returns the digest of the list of digests, which names the whole bundle."""
    out.mkdir(parents=True, exist_ok=True)
    def dump(v: object) -> bytes:
        return (json.dumps(v, indent=2, sort_keys=True, ensure_ascii=False, default=str) + "\n").encode()

    files = {"bundle.json": dump(b), "release-manifest.json": dump(manifest), "sbom.cdx.json": dump(sbom), "SUMMARY.txt": summary(b).encode(),
             "tests.tsv": names_file(names)}
    for n, raw in files.items():
        (out / n).write_bytes(raw)
    kept = {f.relative_to(out).as_posix(): sha(f.read_bytes()) for f in sorted(out.rglob("*")) if f.is_file() and f.name != "SHA256SUMS"}
    sums = "".join(f"{d}  {n}\n" for n, d in kept.items()).encode()
    (out / "SHA256SUMS").write_bytes(sums)
    return sha(sums)


def bundle(*, state: dict[str, Any], tests: dict[str, Any], abilities: dict[str, Any], back: dict[str, Any], run: dict[str, Any],
           problems: list[str], now: datetime | None = None) -> dict[str, Any]:
    return {"format": FORMAT, "made_at": format_utc(now or datetime.now(timezone.utc)), "state": state, "tests": tests, "open_abilities": abilities,
            "way_back": back, "launch_run": run, "problems": problems, "complete": not problems, "go_recorded": False,
            "production_authorized": False}


__all__ = ["DRILLS", "FORMAT", "SECURITY", "SUITE", "bundle", "fetch_run", "judged", "metrics", "names_file", "open_abilities", "question", "read_log", "result_of", "state",
           "summary", "tests", "way_back", "write"]

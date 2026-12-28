"""One launch run on a named state, kept as one bundle (Mission 45, TR20-03): the tests by name, the open abilities, the way
back; the launch run itself ends held and speaks of no GO. The last test makes the run on the disposable database."""

from __future__ import annotations

import copy
import hashlib
import json
import re
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.execution_audit import triples
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.core import launch_bundle as L
from brain_nexus.tests.conftest import T1

ROOT = Path(__file__).resolve().parents[5]
AT = "2026-12-28T00:00:00.0000000Z"


def log(*lines: str, job: str = "part 1") -> str:
    return "".join(f"{job}\tBackend tests\t{AT} {x}\n" for x in lines)


SERVER = [f"PASSED {L.SUITE}{f if '::' in f else f + '::test_a'}" for _, _, t in (*L.SECURITY, *L.DRILLS) for f in t]


@pytest.fixture
def repo(tmp_path):
    """A small history: the state before with one migration, the named state with a second one."""
    r = tmp_path / "repo"
    (r / L.VERSIONS).mkdir(parents=True)

    def git(*a: str) -> str:
        return subprocess.run(["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], check=True,
                              capture_output=True, text=True).stdout.strip()

    git("init", "-q")
    out = []
    for n, below in (("0001_one", None), ("0002_two", '"0001_one"')):
        (r / L.VERSIONS / f"{n}.py").write_text(f'revision = "{n}"\ndown_revision = {below}\n', encoding="utf-8")
        git("add", ".")
        git("commit", "-qm", n)
        out.append(git("rev-parse", "HEAD"))
    return r, out[0], out[1]


def record(folder: Path, commit: str, server: list[str] = SERVER, passed: int | None = None, conclusion: str = "success") -> Path:
    (folder / "logs").mkdir(parents=True, exist_ok=True)
    (folder / "run.txt").write_text(json.dumps({"status": "completed", "conclusion": conclusion, "headSha": commit, "url": "https://example.invalid/run/1"}))
    (folder / "jobs.tsv").write_text(f"part 1\t{conclusion}\ta\tb\t1\npages\tsuccess\ta\tb\t2\n")
    n = sum(x.startswith("PASSED") for x in server) if passed is None else passed
    skipped = sum(int(x.split("[")[1].split("]")[0]) for x in server if x.startswith("SKIPPED"))
    (folder / "logs" / "1.log").write_text(log("migrations ok: single head 0002_two; upgrade -> downgrade base -> upgrade", *server,
                                               f"{n} passed{f', {skipped} skipped' if skipped else ''}, 3 warnings in 61.02s (0:01:01)"), encoding="utf-8")
    (folder / "logs" / "2.log").write_text(log(
        "  ✓    1 [chromium] › e2e/a.spec.ts:3:1 › a page says 416 passed through (4ms)", "  ✓    2 [chromium] › e2e/a.spec.ts:9:1 › b (1.2s)",
        "  -    3 [chromium] › e2e/a.spec.ts:12:1 › c", "  1 skipped", "  2 passed (12.4m)", "✔ sends: refused by policy (7.6ms)", "ℹ pass 1", "ℹ fail 0"),
        encoding="utf-8")
    return folder


def test_every_test_of_the_run_is_listed_by_name(repo, tmp_path):
    r, before, now = repo
    state, bad = L.state(r, now)
    s, names, more = L.tests(record(tmp_path / "ci", now), r, state["tree"])
    assert bad == more == [] and state["changed_files"] == 0
    assert s["counts"] == {"messages passed": 1, "pages passed": 2, "pages skipped": 1, "server passed": len(SERVER)}
    assert ("pages", "passed", "[chromium] › e2e/a.spec.ts:3:1 › a page says 416 passed through") in names and s["schema_taken_back_and_forward"]
    assert s["named"] == len(names) == len(L.names_file(names).decode().splitlines())


def test_a_run_that_is_red_of_another_state_or_without_names_is_no_proof(repo, tmp_path):
    r, before, now = repo
    tree = L.state(r, now)[0]["tree"]
    assert any("not green" in x for x in L.tests(record(tmp_path / "a", now, conclusion="failure"), r, tree)[2])
    assert any("not those of the named state" in x for x in L.tests(record(tmp_path / "b", before), r, tree)[2])
    assert any("its log names" in x for x in L.tests(record(tmp_path / "c", now, passed=99), r, tree)[2])  # an older run, without "-rsp"
    f = record(tmp_path / "d", now)
    (f / "logs" / "2.log").unlink()
    assert {x for x in L.tests(f, r, tree)[2]} >= {"the log of one part is missing: pages", "the run says nothing about the tests of the pages"}
    (r / "new.txt").write_text("x")
    assert L.state(r, now)[1] == ["1 file(s) differ from the commit"] and "not at the named state" in L.state(r, before)[1][0]


def test_an_answer_counts_only_when_its_tests_ran_and_passed(repo, tmp_path):
    r, _, now = repo
    tree = L.state(r, now)[0]["tree"]
    wanted = L.SECURITY[0][2]
    f = f"{L.SUITE}{wanted[0]}"
    cases = {"PASS": [f"PASSED {f}::test_a[x y]"], "FAIL": [f"PASSED {f}::test_a", f"FAILED {f}::test_b - AssertionError"],
             "NOT_RUN": [f"PASSED {f}::test_a", f"SKIPPED [2] {f}:12: no database"]}
    for i, (want, lines) in enumerate(cases.items()):
        _, names, _ = L.tests(record(tmp_path / str(i), now, lines), r, tree)
        assert L.result_of(wanted, names) == want
    assert L.result_of(wanted, []) == "NOT_RUN" and L.result_of((wanted[0][:-3],), [("server", "passed", f"{f}::test_a")]) == "NOT_RUN"


def test_the_named_tests_exist():
    for _, _, wanted in (*L.SECURITY, *L.DRILLS):
        for w in wanted:
            name, _, test = w.partition("::")
            src = (ROOT / "apps/backend" / L.SUITE / name).read_text(encoding="utf-8")
            assert re.search(rf"^def {test}\(" if test else r"^def test_", src, re.M), w
    assert "pytest -q -p no:cacheprovider -rsp " in (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")


def backup(at: Path, ident: str, revision: str, tried: bool | None = True) -> Path:
    d = at / ident
    d.mkdir(parents=True)
    (d / "expected_status.json").write_text(json.dumps({"revision": revision}))
    (d / "x.dump").write_bytes(b"data")
    (d / "SHA256SUMS").write_text("".join(f"{hashlib.sha256((d / n).read_bytes()).hexdigest()}  {n}\n" for n in ("expected_status.json", "x.dump")))
    (at / "restore_checks").mkdir(exist_ok=True)
    if tried is not None:
        (at / "restore_checks" / f"{ident}.json").write_text(json.dumps({"backup": ident, "verified": tried, "problems": []}))
    return d


def test_the_way_back_needs_the_state_before_and_a_backup_that_was_restored(repo, tmp_path):
    r, before, now = repo
    b = tmp_path / "backups"
    backup(b, "20261228T010000Z", "0002_two")  # newer, but of the state one wants to leave
    assert L.way_back(r, before, now, b)[1] == ["way back: no whole backup at 0001_one was found"]
    d = backup(b, "20261227T010000Z", "0001_one", tried=None)
    assert L.way_back(r, before, now, b)[1] == ["way back: nobody has tried to restore the backup 20261227T010000Z"]
    (b / "restore_checks" / "20261227T020000Z.json").write_text(json.dumps({"backup": "20261227T010000Z", "verified": True, "problems": []}))
    w, bad = L.way_back(r, before, now, b)
    assert bad == [] and (w["backup"], w["migrations_to_undo"], w["before_revision"]) == ("20261227T010000Z", ["0002_two"], "0001_one")
    assert w["tried_on_a_server"] is False and any("20261227T010000Z" in s for s in w["steps"])
    (d / "x.dump").write_bytes(b"changed")
    assert "no whole backup" in L.way_back(r, before, now, b)[1][0]
    assert L.way_back(r, None, now, b)[1] and L.way_back(r, now, now, b)[1] and L.way_back(r, before, now, None)[1]


def test_open_abilities_come_from_the_registry_and_the_list(tmp_path):
    reg = default_registry()
    o, bad = L.open_abilities(reg, None)
    assert bad and o["not_finished"] is None and o["needed"] == len(reg.mappings) and all(g["why"] for g in o["cannot_run"])
    # the number is the one of the page "Agents & work": what a step, a format or an address really leads to
    works = {k for k, v in triples(reg).items() if v[0] == "EXECUTABLE"}
    gone = {(g["role"], g["ability"], g["workflow"]): g for g in o["cannot_run"]}
    assert o["can_be_used"] == len(works) and not works & set(gone) and len(works) + len(gone) == o["needed"] == 504
    assert sum(o["reasons"].values()) == len(gone) and set(o["reasons"]) == {*L.WHY.values(), L.NO_PROFILE}
    assert {(g["ability"], g["workflow"]) for g in o["cannot_run"] if g["why"] == L.NO_PROFILE} == L.WAITS_FOR_PROFILE
    # a program that only a switched-off proposal reaches is built, and still nobody can use it
    described = gone[("A15", "C057", "W08")]
    assert described["built"] and described["why"] == L.WHY["PROPOSED_ONLY"] and not gone[("A15", "C057", "W10")]["built"]
    assert L.uses(o) == f"{len(works)} of 504 uses can be used; {len(gone)} cannot, {sum(g['built'] for g in gone.values())} of these are built and switched off"
    f = tmp_path / "list.csv"
    f.write_text("id,type,status,remaining_work\nX1,registry.capability,COMPLETE,\nX2,registry.capability,BLOCKED,a person\nX3,registry.role,PARTIAL,\n")
    o, bad = L.open_abilities(reg, f)
    assert bad == [] and o["listed"] == 2 and o["not_finished"] == [{"ability": "X2", "status": "BLOCKED", "left": "a person"}]


def test_the_launch_run_is_made_once_and_the_bundle_is_kept(repo, tmp_path, db, settings, admin_engine):
    from brain_nexus.scenarios import inprocess

    r, before, now = repo
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES ('brand-m45lb', :t, 'Brand of the launch bundle test') ON CONFLICT DO NOTHING"), {"t": T1})
    state, _ = L.state(r, now)
    summary, names, bad = L.tests(record(tmp_path / "ci", now), r, state["tree"])
    backup(tmp_path / "backups", "20261227T010000Z", "0001_one")
    back, more = L.way_back(r, before, now, tmp_path / "backups")
    figures = L.metrics([{"measure": "disk_used", "subject": "server", "value": 40.0, "measured_at": "2026-12-28T00:00:00.000Z"},
                         {"measure": "backup_age", "subject": "backups", "value": None, "measured_at": "2026-12-28T00:00:00.000Z"}])
    body = L.question("brand-m45lb", sorted(default_registry().workflows), names, summary, sorted(settings.platforms.in_planning_scope), figures,
                      "program and backup of the state before")
    with pytest.raises(ValueError):
        L.question("b", [], names, summary, [], [], None, {"approved": True})
    tok = "m45lb-" + "t" * 32
    h = {"Authorization": f"Bearer {tok}"}
    with inprocess.build_client(settings, db, {tok: {"actor_id": "launch-run", "roles": ["publisher"], "tenant_id": T1, "brand_id": "brand-m45lb"}}) as c:
        a = c.post("/sandbox/v1/launch-readiness/runs", headers={**h, "Idempotency-Key": "m45lb-once"}, json=body)
        assert a.status_code == 202, a.text
        view = c.get(f"/sandbox/v1/brain/executions/{a.json()['execution_id']}", headers=h).json()
    assert L.judged(view) == [] and view["status"] == "HELD" and view["approval_id"] is None
    steps = view["result"]["steps"]
    assert {t["result"] for t in steps[1]["rows"] if "test_id" in t} == {"PASS"} and len(steps[0]["rows"]) == len(default_registry().workflows)
    assert any("program-put-back-on-a-server" in x for x in steps[2]["holds"])  # never tried, so it is said
    assert any("backup_age" in x for x in steps[3]["holds"])

    # a run that claims more than it may is found
    for change in (lambda v: v.update(status="AWAITING_APPROVAL"), lambda v: v["result"].update(published=True),
                   lambda v: v["result"]["steps"][5]["rows"][-1].update(go_recorded=True), lambda v: v["result"]["steps"].pop()):
        v = copy.deepcopy(view)
        change(v)
        assert L.judged(v), change

    abilities, gone = L.open_abilities(default_registry(), None)
    b = L.bundle(state=state, tests=summary, abilities=abilities, back=back, run=view, problems=bad + more + gone)
    assert b["complete"] is False and b["go_recorded"] is False and b["production_authorized"] is False
    out = tmp_path / "bundle"
    digest = L.write(out, b, names, {"m": 1}, {"s": 1})
    sums = (out / "SHA256SUMS").read_bytes()
    assert hashlib.sha256(sums).hexdigest() == digest
    for line in sums.decode().splitlines():
        want, name = line.split("  ")
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == want
    said = (out / "SUMMARY.txt").read_text(encoding="utf-8")
    assert L.uses(abilities) in said and "the platform is not in use" in said
    assert "NOT complete" in said and "no GO is recorded" in said and "backup 20261227T010000Z" in said

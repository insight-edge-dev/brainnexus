"""PROPOSED (Mission 48). The two evidence matrices of the closure: 52 fault scenarios and 627 requirements.

    python -I tools/sandbox/m48_matrices.py tests                         the tests the matrices rest on, one per line
    python -I tools/sandbox/m48_matrices.py results A.xml B.xml --commit SHA    keeps what those tests printed
    python -I tools/sandbox/m48_matrices.py                               writes docs/sandbox/M48_*.csv and .md
    python -I tools/sandbox/m48_matrices.py --private DIR --spec FILE --reference DIR    also with the original wording

It reads what is already there (docs/h0, RC4_REQUIREMENTS_STATUS_M38, TRACEABILITY_MATRIX) and two files written by hand:
m48/scenarios.json (which test shows which scenario) and m48/leaves_read.json (which code was opened for which requirement).
The public files hold IDs, paths and own words only. The private ones are never written into the repository.
Nothing here can say VERIFIED: that word belongs to an independent person. A test that is named and does not exist, was not
run, or failed stops the program.
"""
import argparse
import csv
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE, OUT, H0 = Path(__file__).resolve().parent / "m48", ROOT / "docs/sandbox", ROOT / "docs/h0"
TESTS = "src/brain_nexus/tests"
RESULTS = OUT / "M48_FAULT_RESULTS.json"
STATUS = ("TESTED OFFLINE", "NEEDS STAGING", "NEEDS NATIVE PLATFORM", "NOT COVERED", "HELD")
APPLIES, DEFERRED, NOT_APPLICABLE = "APPLIES", "DEFERRED", "NOT APPLICABLE"
ENVIRONMENT = "throwaway PostgreSQL 16 and Temporal in Docker on a development computer; stand-ins for every outside party; no network"
# scope of the directive of 2026-12-31, section 6: these platforms are not part of this launch
LATER, NEVER = {"website", "google_seo"}, {"instagram", "x"}
NEW = {"telegram", "facebook"}


class Refused(SystemExit):
    pass


def refuse(why):
    raise Refused(f"refused: {why}")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def table(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def node(ref):
    """m45_properties::a_name -> the pytest id; the function must exist."""
    module, name = ref.split("::")
    path = ROOT / "apps/backend" / TESTS / f"test_{module}.py"
    if not path.is_file() or not re.search(rf"^\s*(async )?def test_{re.escape(name)}\(", path.read_text(encoding="utf-8"), re.MULTILINE):
        refuse(f"no such test: {ref}")
    return f"{TESTS}/test_{module}.py::test_{name}"


def position(name):
    """The order of the file: some tests of this repository build on the ones above them."""
    file, test = name.split("::")
    lines = (ROOT / "apps/backend" / file).read_text(encoding="utf-8").splitlines()
    return file, next(n for n, line in enumerate(lines) if f"def {test}(" in line)


def place(fact):
    """The line where the code that was read stands today. The text must still be there, once or first."""
    path = ROOT / fact["file"]
    if not path.is_file():
        refuse(f"no such file: {fact['file']}")
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if fact["anchor"] in line:
            return f"{fact['file']}:{n}"
    refuse(f"{fact['file']} no longer holds: {fact['anchor']}")


def every_test(data, read):
    refs = {t for s in data["scenarios"] for t in s["tests"]} | {t for s in data["intelligence"] for t in s["tests"]}
    return sorted(refs | {t for f in read["facts"].values() for t in f["tests"]})


def keep_results(files, commit, note, data, read):
    wanted = {node(t): t for t in every_test(data, read)}
    every = {}
    for file in files:
        found = {}
        for case in ET.parse(file).getroot().iter("testcase"):
            ref = f"{TESTS}/{case.get('classname').split('.')[-1]}.py::{case.get('name').split('[')[0]}"
            if ref not in wanted:
                continue
            kinds = {c.tag: c for c in case}
            kind = "passed"
            if "failure" in kinds or "error" in kinds:
                kind = "failed"
            elif "skipped" in kinds:
                kind = "shows the defect" if "xfail" in (kinds["skipped"].get("type") or "") else "skipped"
            found.setdefault(wanted[ref], Counter())[kind] += 1
        every |= found  # a later file replaces what an earlier one said about a test
    old = load(RESULTS)["tests"] if RESULTS.is_file() and load(RESULTS)["commit"] == commit else {}
    new = {k: dict(sorted(v.items())) for k, v in every.items()}
    RESULTS.write_text(json.dumps({"commit": commit, "note": note, "environment": ENVIRONMENT, "tests": dict(sorted({**old, **new}.items()))},
                                  indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(new)} of {len(wanted)} tests kept")


def outcome(refs, results):
    """What the named tests printed. A missing, failed or skipped one stops the program."""
    total = Counter()
    for ref in refs:
        got = results["tests"].get(ref)
        if not got:
            refuse(f"not run at {results['commit'][:9]}: {ref}")
        if got.get("failed") or got.get("skipped"):
            refuse(f"failed or skipped: {ref} {got}")
        total.update(got)
    return ", ".join(f"{n} {k}" for k, n in sorted(total.items())) or "no test"


def write(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"{path.name}: {len(rows)} rows")


def cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def grid(head, rows):
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(cell(c) for c in r) + " |" for r in rows)]


def scenarios(data, results, wording=None):
    defects, rows = {d["id"]: d for d in data["defects"]}, []
    for s in data["scenarios"]:
        if s["status"] not in STATUS:
            refuse(f"{s['id']}: status {s['status']}")
        if s["defects"] and s["status"] == "TESTED OFFLINE":
            refuse(f"{s['id']}: a scenario with a defect is not tested offline")
        rows.append({
            "scenario_id": s["id"], "injected_condition": s["condition"], "expected_result": s["expected"],
            "observed_result": s["observed"], "kind_of_test": "automatic, offline, stand-ins" if s["tests"] else "none",
            "test_outcome": outcome(s["tests"], results), "exact_commit": results["commit"], "environment": results["environment"],
            "route_and_scope": s["scope"], "evidence_location": "; ".join(node(t) for t in s["tests"]) or "none",
            "defects": "; ".join(f"{d}: {defects[d]['what']} ({defects[d]['place']})" for d in s["defects"]) or "none",
            "still_needed": s["still_needed"], "reviewer": "PENDING", "status": s["status"]})
    for s in data["intelligence"]:
        rows.append({
            "scenario_id": s["id"], "injected_condition": s["condition"], "expected_result": "as the directive of 2026-12-31, section 10, says",
            "observed_result": "The intelligence engine is not in this commit (lane core builds it)."
                               + (" The named tests show the present neighbour of this scenario only." if s["tests"] else ""),
            "kind_of_test": "automatic, offline, stand-ins" if s["tests"] else "none", "test_outcome": outcome(s["tests"], results),
            "exact_commit": results["commit"], "environment": results["environment"], "route_and_scope": "company intelligence engine",
            "evidence_location": "; ".join(node(t) for t in s["tests"]) or "none", "defects": "none",
            "still_needed": "A test together with the engine.", "reviewer": "PENDING", "status": "NOT COVERED"})
    if wording:
        for r in rows:
            r.update(wording.get(r["scenario_id"], {}))
    return rows


def spec_wording(path):
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\|\s*(R[123]\.\d+)\s*\|(.*)\|\s*$", line)
        if m:
            parts = [p.strip() for p in m[2].split("|")]
            out[m[1]] = dict(zip(("original_condition", "original_expected", "original_evidence"), parts, strict=False))
    if len(out) != 52:
        refuse(f"the specification has {len(out)} scenarios, not 52")
    for i in range(1, 21):
        out[f"IE-{i:02d}"] = dict.fromkeys(("original_condition", "original_expected", "original_evidence"), "directive, section 10")
    return out


def applicability(q, platforms):
    """APPLIES, DEFERRED or NOT APPLICABLE, with the reason. platforms: those of the capabilities the requirement belongs to."""
    if q["group"].startswith("team_query_leaf"):
        return APPLIES, "additive leaf; the whole tree is part of this launch"
    if q.get("mandatory_or_deferred") == "DEFERRED_POST_LAUNCH":
        return DEFERRED, "the specification itself puts it after the launch"
    tasks = set(q.get("related_tasks") or [])
    if tasks == {"T48"}:
        return DEFERRED, "belongs to the later commercial step (T48) only"
    inside = platforms - LATER - NEVER
    if inside or not platforms:
        why = "shared by every route" if not platforms or "shared" in platforms else "route in scope: " + ", ".join(sorted(inside))
        if platforms & NEW:
            why += "; Telegram and Facebook came into scope with the directive of 2026-12-31"
        if platforms & (LATER | NEVER):
            why += "; not for " + ", ".join(sorted(platforms & (LATER | NEVER)))
        return APPLIES, why
    if platforms & LATER:
        return DEFERRED, "website and search work comes later (directive, section 6); no public action of it is allowed before"
    return NOT_APPLICABLE, "Instagram and X are outside this launch; only the refusal of them has to be shown"


def gate(q):
    tasks = set(q.get("related_tasks") or [])
    order = [t for t in ("T19", "T47", "T48", "T50", "T51") if t in tasks]
    if order:
        return ", ".join(order)
    text = q.get("mandatory_or_deferred") or ""
    return {"MANDATORY_PRE_CANARY_OR_OBSERVATION": "T47 before the first trial, or T51 while it is watched",
            "DEFERRED_POST_LAUNCH": "after the launch"}.get(text, "T47")


def requirements(read, results):
    found = load(H0 / "REQUIREMENTS_TRACEABILITY.json")["requirements"]
    status = {r["item_id"]: r for r in table(OUT / "RC4_REQUIREMENTS_STATUS_M38.csv") if r["item_type"].startswith("requirement.")}
    of_cap = {q["capability"]: q.get("platform") or "shared" for q in found if q["group"].endswith("capability")}
    by_test, by_role = {}, {}
    for r in table(OUT / "TRACEABILITY_MATRIX.csv"):
        cap = of_cap.get(r.get("capability_id"))
        if cap:
            by_role.setdefault(r.get("agent_id") or r.get("role_id"), set()).add(cap)
    for q in found:
        if q["group"].endswith("capability"):
            by_test[q["id"]] = {of_cap[q["capability"]]}
    unknown = set(read["leaves"]) - {q["id"] for q in found}
    if unknown:
        refuse(f"leaves_read.json names unknown requirements: {sorted(unknown)}")
    rows = []
    for q in found:
        s = status.get(q["id"]) or refuse(f"no status for {q['id']}")
        caps = {of_cap[c] for c in re.findall(r"\bC\d{3}\b", s["linked_ids"]) if c in of_cap}
        applies, why = applicability(q, by_test.get(q["id"]) or caps or by_role.get(q["id"], set()))
        seen = read["leaves"].get(q["id"])
        facts = [read["facts"][k] for k in seen["facts"]] if seen else []
        tests = sorted({t for f in facts for t in f["tests"]})
        now = {APPLIES: s["status"], DEFERRED: "deferred", NOT_APPLICABLE: "not part of this launch"}[applies]
        if applies == APPLIES and now.startswith("disabled by scope"):
            now = "not built at this commit (the route came into scope with the directive of 2026-12-31)"
        if seen and seen.get("status"):
            now = seen["status"]
        if "VERIFIED" in now.upper().replace("NOT LIVE-VALIDATED", ""):
            refuse(f"{q['id']} says {now}")
        rows.append({
            "requirement_id": q["id"], "group": q["group"], "topic": s["topic"], "applicability": applies, "justification": why,
            "implementation_location": "; ".join(dict.fromkeys(place(f) for f in facts)) or s["source_paths"],
            "tasks_and_route_scope": f"{', '.join(q.get('related_tasks') or []) or 'no task named'} / "
                                     f"{', '.join(sorted(by_test.get(q['id']) or caps)) or 'shared'}",
            "test_or_evidence": "; ".join(node(t) for t in tests) or s["test_evidence"],
            "test_outcome": outcome(tests, results) if tests else "not run for this matrix",
            "owner": " / ".join(x for x in (q.get("owner_role"), q.get("accountable_lane"), "named person PENDING") if x),
            "independent_reviewer": "PENDING", "release_gate": gate(q), "current_status": now,
            "how_checked": "CHECKED BY READING" if seen else "CARRIED OVER",
            "blockers": ", ".join(seen["blockers"]) if seen else "", "seen_in_the_code": " ".join(dict.fromkeys(
                [*(f["seen"] for f in facts), *([seen["note"]] if seen and seen.get("note") else [])])),
            "remaining_work": s["remaining_technical_work"]})
    if len(rows) != 627 or len({r["requirement_id"] for r in rows}) != 627:
        refuse(f"{len(rows)} requirements, not 627")
    return rows


def original(reference, q):
    """The original record in the frozen reference, only for the private file."""
    data = load(reference / q["source_file"])
    for name, number in re.findall(r"([A-Za-z_]\w*)|\[(\d+)\]", q["source_location"]):
        data = data[name] if name else data[int(number)]
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("what", nargs="?", choices=("tests", "results", "write"), default="write")
    p.add_argument("files", nargs="*", type=Path)
    p.add_argument("--commit")
    p.add_argument("--note", default="", help="what a reader has to know about these runs")
    p.add_argument("--private", type=Path)
    p.add_argument("--spec", type=Path)
    p.add_argument("--reference", type=Path)
    a = p.parse_args()
    data, read = load(HERE / "scenarios.json"), load(HERE / "leaves_read.json")
    if a.what == "tests":
        print("\n".join(sorted((node(t) for t in every_test(data, read)), key=position)))
        return
    if a.what == "results":
        if not re.fullmatch(r"[0-9a-f]{40}", a.commit or ""):
            refuse("--commit needs the full SHA the tests ran on")
        keep_results(a.files, a.commit, a.note, data, read)
        return
    results = load(RESULTS)
    faults, leaves = scenarios(data, results), requirements(read, results)
    if len(data["scenarios"]) != 52:
        refuse("not 52 scenarios")
    write(OUT / "M48_FAULT_SCENARIOS.csv", faults)
    write(OUT / "M48_REQUIREMENTS_627.csv", leaves)
    summary(data, results, faults, leaves)
    if a.private:
        if not (a.spec and a.reference):
            refuse("--private needs --spec and --reference")
        inside = subprocess.run(["git", "-C", str(a.private), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False)
        if ROOT in (a.private.resolve(), *a.private.resolve().parents) or inside.returncode == 0:
            refuse("the private folder lies in a repository")
        write(a.private / "FAULT_SCENARIOS_52.csv", scenarios(data, results, spec_wording(a.spec)))
        by_id = {q["id"]: q for q in load(H0 / "REQUIREMENTS_TRACEABILITY.json")["requirements"]}
        for r in leaves:
            r["original_record"] = original(a.reference, by_id[r["requirement_id"]])
        write(a.private / "REQUIREMENTS_627.csv", leaves)


def summary(data, results, faults, leaves):
    commit = results["commit"]
    text = ["# Mission 48: the fault scenarios", "", "PROPOSED. Made by `tools/sandbox/m48_matrices.py`; do not edit by hand.", "",
            f"Tests ran on commit `{commit}`: {results['environment']}. The reviewer of every row is PENDING.",
            f"The results of each test are in `M48_FAULT_RESULTS.json`. {results['note']}".rstrip(),
            ("A scenario is NOT COVERED as soon as one part of its expected result is not shown, or a test shows that the product "
            "does not do it."), "", "## Count", "",
            *grid(("Status", "52 scenarios"), Counter(r["status"] for r in faults[:52]).most_common()), "",
            "The 20 further scenarios of the intelligence engine (IE-01 to IE-20) are NOT COVERED: the engine is not in this commit.", "",
            "## Defects", "",
            "A test that shows a defect is marked as an expected failure. It fails loudly once the product is repaired; the mark then goes away.", "",
            *grid(("ID", "What", "Place", "Smallest repair", "Shown by", "On the integration branch, 2026-12-31"),
                  [(d["id"], d["what"], d["place"], d["fix"], d["shown_by"], d["integration"]) for d in data["defects"]]), "",
            "## Scenarios", "",
            *grid(("ID", "Condition", "Status", "Observed", "Still needed"),
                  [(r["scenario_id"], r["injected_condition"], r["status"], r["observed_result"], r["still_needed"]) for r in faults])]
    (OUT / "M48_FAULT_SCENARIOS.md").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
    both = Counter((r["applicability"], r["how_checked"]) for r in leaves)
    text = ["# Mission 48: the 627 requirements", "", "PROPOSED. Made by `tools/sandbox/m48_matrices.py`; do not edit by hand.", "",
            ("574 inherited and 53 additive requirements. None is VERIFIED: that needs evidence from the real environment and an "
            "independent person, both PENDING."),
            ("CHECKED BY READING: the code named in the row was opened for this matrix and its tests ran on "
            f"`{commit}` (see the note in `M48_FAULT_RESULTS.json`). CARRIED OVER: place and status come from the earlier status table."), "", "## Count", "",
            *grid(("Applicability", "Checked by reading", "Carried over", "Together"),
                  [(k, both[k, "CHECKED BY READING"], both[k, "CARRIED OVER"], both[k, "CHECKED BY READING"] + both[k, "CARRIED OVER"])
                   for k in (APPLIES, DEFERRED, NOT_APPLICABLE)]), "",
            *grid(("Current status of those that apply", "Number"),
                  Counter(r["current_status"] for r in leaves if r["applicability"] == APPLIES).most_common()), "",
            "The company intelligence engine is an additive change of scope with its own numbers; it is not counted here.", "",
            "## Checked by reading", "",
            *grid(("ID", "Topic", "Status", "Blockers", "Seen in the code"),
                  [(r["requirement_id"], r["topic"], r["current_status"], r["blockers"], r["seen_in_the_code"]) for r in leaves
                   if r["how_checked"] == "CHECKED BY READING"])]
    (OUT / "M48_REQUIREMENTS_627.md").write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    sys.exit(main())

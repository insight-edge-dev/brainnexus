"""tools/ci/confidential_scan.py with a made-up reference: finds passages in all tracked files and never prints them."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCAN = Path(__file__).resolve().parents[5] / "tools" / "ci" / "confidential_scan.py"
# invented for this test; nothing here comes from a real document
PASSAGE = ("every orange lantern must sleep beside seven quiet turtles until the baker "
           "counts all silver spoons before winter returns")
HARMLESS = "An ordinary sentence about boats that shares nothing with the invented text of this small test file."


def git(repo: Path, *args: str) -> str:
    who = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
           "-c", "core.autocrlf=false"]
    return subprocess.run(["git", "-C", str(repo), *who, *args], check=True, capture_output=True, text=True).stdout.strip()


def commit(repo: Path, files: dict[str, str]) -> str:
    for name, text in files.items():
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "test")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    ref = tmp_path / "private" / "reference"
    ref.mkdir(parents=True)
    (ref / "spec.md").write_text(f"# Title\n\n{PASSAGE}.\n", encoding="utf-8")
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q")
    commit(r, {"a.md": HARMLESS})
    return r


def scan(repo: Path, *args: str, reference: Path | None = None, minimum: int = 1,
         env: dict[str, str] | None = None) -> tuple[int, str]:
    base = {k: v for k, v in os.environ.items() if k not in ("GITHUB_ACTIONS", "BN_CONFIDENTIAL_REFERENCE")}
    p = subprocess.run([sys.executable, "-I", str(SCAN), str(repo), "--reference",
                        str(reference or repo.parent / "private" / "reference"), "--min-reference-files", str(minimum),
                        *args], capture_output=True, text=True, env={**base, **(env or {})})
    out = p.stdout + p.stderr
    assert "lantern" not in out and "turtles" not in out, "the passage itself must never be printed"
    return p.returncode, out


def test_clean_repository_passes(repo):
    code, out = scan(repo)
    assert code == 0 and "1 tracked files read" in out and "0 findings" in out


@pytest.mark.parametrize("name,text", [
    ("docs/x.md", f"Intro. {PASSAGE.upper()}!"),
    ("src/x.py", "# " + PASSAGE.replace(" until ", "\n# until ").replace(" counts ", ",\n#   counts ") + "\n"),
    ("data/x.json", json.dumps({"t": PASSAGE.replace(" until ", "\nuntil ").replace("quiet", "“quiet”")})),
    ("x.csv", "1," + PASSAGE.replace(" ", ";")),
    ("no_extension", PASSAGE),
])
def test_passage_is_found_in_every_kind_of_file(repo, name, text):
    commit(repo, {name: text})
    code, out = scan(repo)
    assert code == 1 and name in out and "1 findings" in out


def test_old_content_counts_and_a_short_common_run_does_not(repo):
    commit(repo, {"old.md": PASSAGE, "short.md": " ".join(PASSAGE.split()[:9])})
    commit(repo, {"new.md": HARMLESS})
    code, out = scan(repo)
    assert code == 1 and "old.md" in out and "short.md" not in out


def test_naming_a_reference_file_is_allowed(repo):
    path = "RC9_LOCKED_HANDOFF/every/orange/lantern/must/sleep/beside/seven/quiet/turtles/until/the/baker/counts.json"
    (repo.parent / "private" / "reference" / "list.md").write_text(path, encoding="utf-8")
    commit(repo, {"links.md": f"See reference/frozen_rc4/{path} for it."})
    assert scan(repo)[0] == 0


def test_reviewed_exception_has_a_limit(repo):
    n = len(PASSAGE.split()) - 11
    allow = {"allowed": {"x.md": {"phrases": n, "reason": "names that the application needs"}}}
    commit(repo, {"x.md": PASSAGE, "tools/ci/confidential_scan_allowlist.json": json.dumps(allow)})
    code, out = scan(repo)
    assert code == 0 and f"1 reviewed exceptions with {n} phrases" in out
    assert scan(repo, "--no-allowlist")[0] == 1
    commit(repo, {"x.md": f"{PASSAGE}\n{HARMLESS}\n{PASSAGE}"})
    code, out = scan(repo)
    assert code == 1 and f"(allowed: {n})" in out
    commit(repo, {"x.md": HARMLESS})
    code, out = scan(repo)
    assert code == 0 and "no longer needed" in out


def test_exception_without_a_reason_is_refused(repo):
    commit(repo, {"tools/ci/confidential_scan_allowlist.json": json.dumps({"allowed": {"x.md": {"phrases": 3}}})})
    code, out = scan(repo)
    assert code != 0 and "x.md needs a number of phrases and a reason" in out


def test_range_reads_every_commit_and_not_only_the_end_state(repo):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, {"slip.md": PASSAGE})
    commit(repo, {"slip.md": HARMLESS})
    assert scan(repo)[0] == 0
    code, out = scan(repo, "--range", f"{base}..HEAD")
    assert code == 1 and "slip.md added by commit" in out


def test_an_earlier_commit_can_be_checked(repo):
    old = commit(repo, {"slip.md": PASSAGE})
    commit(repo, {"slip.md": HARMLESS})
    assert scan(repo)[0] == 0 and scan(repo, "--commit", old)[0] == 1


@pytest.mark.parametrize("missing", [True, False])
def test_without_the_whole_reference_nothing_is_claimed(repo, tmp_path, missing):
    commit(repo, {"x.md": PASSAGE})
    where = {"reference": tmp_path / "nowhere"} if missing else {"minimum": 300}
    code, out = scan(repo, **where)
    assert code == 3 and "NOT CHECKED, reference not available" in out and "findings" not in out
    code, out = scan(repo, "--allow-unavailable", env={"GITHUB_ACTIONS": "true"}, **where)
    assert code == 0 and "::warning title=Confidential passages NOT CHECKED::" in out and "findings" not in out


def test_details_never_go_into_a_checkout(repo, tmp_path):
    commit(repo, {"x.md": PASSAGE})
    code, out = scan(repo, "--details", str(repo / "d.json"))
    assert code == 2 and not (repo / "d.json").exists()
    assert scan(repo, "--details", str(tmp_path / "d.json"))[0] == 1
    assert "x.md" in json.loads((tmp_path / "d.json").read_text(encoding="utf-8"))

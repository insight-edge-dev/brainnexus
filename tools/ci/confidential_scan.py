"""Finds passages of the confidential reference in tracked files. Standard library only; no network; never prints a passage.

The reference (the client's specification) is never in Git. It lives in ``reference/`` of the main checkout. This check
reads it there, and compares runs of 12 consecutive words (at least 7 of them real words; case, punctuation, comment
marks and JSON escapes do not matter) with

* every tracked file as it is on disk now (default), or as it is in one commit (``--commit <rev>``), and
* with ``--range <base>..<head>``: also every line that ANY commit of the range adds, not only the end state.

Output: number of phrases and path. Nothing derived from the reference is stored or published, not even hashes.
Reviewed exceptions: ``confidential_scan_allowlist.json`` (path, highest allowed number of phrases, reason). More phrases
than allowed is a finding again; an entry that is no longer needed is reported.

Exit code: 0 checked, nothing found; 1 findings; 2 usage error;
3 NOT CHECKED: the reference is not on this machine (``--allow-unavailable`` turns this into a visible notice and 0,
for CI, where the reference can never be).

``--details <file>`` writes the matching words for the person who corrects them; refused inside a Git checkout.

Usage: python -I tools/ci/confidential_scan.py <repo-root> [--reference DIR] [--commit REV] [--range A..B] [...]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

PHRASE = 12
REAL_WORDS = 7
MIN_REFERENCE_FILES = 300  # a half-copied reference must not count as a check
REFERENCE_TYPES = {".md", ".json", ".csv", ".txt", ".html", ".yaml", ".yml", ".py", ".sql",
                   ".ts", ".tsx", ".js", ".mjs", ".cjs", ".sh"}
MAX_BYTES = 12_000_000
ALLOWLIST = "tools/ci/confidential_scan_allowlist.json"
WORD = re.compile(r"[a-z0-9]+")
UNICODE_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")
CONTROL_ESCAPE = re.compile(r"\\[nrtbf]")
# Naming a reference FILE is allowed (AGENTS.md: "reference it by path/ID only"), so its path counts as one word.
REFERENCE_PATH = re.compile(r"(?:reference/)?\b(?:frozen_rc4|current_handoff|RC\d_[A-Z_]+|V50\d_[A-Z0-9_]+)(?:/[\w.-]+)+")


class Unavailable(Exception):
    """The reference is not on this machine (or not complete)."""


def words(text: str) -> list[str]:
    text = REFERENCE_PATH.sub(" referencepath ", UNICODE_ESCAPE.sub(lambda m: chr(int(m[1], 16)), text))
    return WORD.findall(CONTROL_ESCAPE.sub(" ", text).lower())


def phrases(w: list[str]) -> Iterator[tuple[int, int]]:
    """(position, hash) of every run of PHRASE words that has enough real words. The hash lives in memory only."""
    real = [len(x) > 2 and x.isalpha() for x in w]
    count = sum(real[:PHRASE])
    for i in range(len(w) - PHRASE + 1):
        if count >= REAL_WORDS:
            yield i, hash(tuple(w[i:i + PHRASE]))
        if i + PHRASE < len(w):
            count += real[i + PHRASE] - real[i]


def git(root: Path, *args: str) -> bytes:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
    if r.returncode != 0:
        raise SystemExit(f"confidential scan: git {args[0]} failed: {r.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return r.stdout


def reference_dir(root: Path, given: str | None) -> Path:
    """The given folder, BN_CONFIDENTIAL_REFERENCE, ``reference/`` here, or ``reference/`` of the main checkout."""
    if given or os.environ.get("BN_CONFIDENTIAL_REFERENCE"):
        return Path(given or os.environ["BN_CONFIDENTIAL_REFERENCE"])
    if (root / "reference").is_dir():
        return root / "reference"
    common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").decode("utf-8", "replace").strip()
    return Path(common).parent / "reference"


def load_reference(folder: Path, minimum: int) -> tuple[set[int], int]:
    known: set[int] = set()
    n = 0
    if folder.is_dir():
        for p in sorted(folder.rglob("*")):
            if p.suffix.lower() in REFERENCE_TYPES and p.is_file() and p.stat().st_size < MAX_BYTES:
                known.update(h for _, h in phrases(words(p.read_text(encoding="utf-8", errors="ignore"))))
                n += 1
    if n < max(minimum, 1) or not known:
        raise Unavailable(f"{n} reference files found, at least {max(minimum, 1)} needed")
    return known, n


def tracked(root: Path, commit: str | None) -> list[str]:
    out = git(root, "ls-tree", "-r", "-z", "--name-only", commit) if commit else git(root, "ls-files", "-z")
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def contents(root: Path, commit: str | None, paths: Iterable[str]) -> Iterator[tuple[str, bytes | None]]:
    if commit is None:
        for rel in paths:
            p = root / rel
            yield rel, p.read_bytes() if p.is_file() else None
        return
    with subprocess.Popen(["git", "-C", str(root), "cat-file", "--batch"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as cat:
        assert cat.stdin and cat.stdout
        for rel in paths:
            cat.stdin.write(f"{commit}:{rel}\n".encode("utf-8", "surrogateescape"))
            cat.stdin.flush()
            head = cat.stdout.readline().split()
            if len(head) != 3 or head[1] != b"blob":
                yield rel, None
                continue
            yield rel, cat.stdout.read(int(head[2]) + 1)[:-1]
        cat.stdin.close()


def matches(known: set[int], text: str) -> list[str]:
    w = words(text)
    return [" ".join(w[i:i + PHRASE]) for i, h in phrases(w) if h in known]


def added_text(root: Path, span: str) -> Iterator[tuple[str, str, str]]:
    """(commit, path, text) of every hunk that a commit of the range adds."""
    log = subprocess.Popen(["git", "-C", str(root), "-c", "core.quotepath=off", "log", "-p", "--cc", "--unified=0",
                            "--no-color", "--no-renames", "--format=@@@commit %H", span], stdout=subprocess.PIPE)
    assert log.stdout
    commit = path = ""
    lines: list[str] = []
    for raw in log.stdout:
        line = raw.decode("utf-8", "ignore").rstrip("\r\n")
        start = line.startswith(("@@@commit ", "+++ ", "@@"))
        if start and lines:
            yield commit, path, "\n".join(lines)
            lines = []
        if line.startswith("@@@commit "):
            commit, path = line[10:19], ""
        elif line.startswith("+++ "):
            path = "" if line == "+++ /dev/null" else line[6:]
        elif not start and path and re.match(r" *\+", line):
            lines.append(line.lstrip(" ").lstrip("+"))
    if lines:
        yield commit, path, "\n".join(lines)
    if log.wait() != 0:
        raise SystemExit(f"confidential scan: git log {span} failed")


def load_allowlist(root: Path) -> dict[str, dict]:
    f = root / ALLOWLIST
    if not f.is_file():
        return {}
    entries = json.loads(f.read_text(encoding="utf-8"))["allowed"]
    for path, e in entries.items():
        if not isinstance(e.get("phrases"), int) or e["phrases"] < 1 or len(str(e.get("reason", ""))) < 15:
            raise SystemExit(f"confidential scan: allowlist entry {path} needs a number of phrases and a reason")
    return entries


def inside_git(p: Path) -> bool:
    return any((d / ".git").exists() for d in p.resolve().parents)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Search tracked files for passages of the confidential reference.")
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--reference", help="folder of the reference (default: reference/ of the main checkout)")
    ap.add_argument("--commit", help="check the files of this commit instead of the files on disk")
    ap.add_argument("--range", dest="span", metavar="BASE..HEAD", help="also check what every commit of the range adds")
    ap.add_argument("--min-reference-files", type=int, default=MIN_REFERENCE_FILES)
    ap.add_argument("--allow-unavailable", action="store_true", help="a missing reference is a notice, not an error")
    ap.add_argument("--details", metavar="FILE", help="write the matching words to a private file outside any checkout")
    ap.add_argument("--no-allowlist", action="store_true", help="count everything, reviewed exceptions too")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    if a.details and inside_git(Path(a.details)):
        print("confidential scan: --details must be outside every Git checkout")
        return 2

    try:
        known, n_ref = load_reference(reference_dir(root, a.reference), a.min_reference_files)
    except Unavailable as e:
        text = f"NOT CHECKED, reference not available ({e}). This run says nothing about confidential passages."
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=Confidential passages NOT CHECKED::{text}")
        print(f"confidential scan: {text}")
        return 0 if a.allow_unavailable else 3

    allow = {} if a.no_allowlist else load_allowlist(root)
    details: dict[str, list[str]] = {}
    found: list[tuple[int, str, str]] = []
    allowed_files = allowed_phrases = read = binary = 0
    used: set[str] = set()
    for rel, data in contents(root, a.commit, tracked(root, a.commit)):
        if data is None:  # removed on disk but not committed yet, or a submodule
            continue
        if b"\0" in data[:8000]:
            binary += 1
            continue
        read += 1
        hits = matches(known, data.decode("utf-8", "ignore"))
        if not hits:
            continue
        details[rel] = hits
        limit = allow.get(rel, {}).get("phrases", 0)
        if len(hits) <= limit:
            used.add(rel)
            allowed_files += 1
            allowed_phrases += len(hits)
        else:
            found.append((len(hits), rel, f" (allowed: {limit})" if limit else ""))

    if a.span:
        for commit, path, text in added_text(root, a.span):
            hits = matches(known, text)
            if len(hits) > allow.get(path, {}).get("phrases", 0):
                details.setdefault(f"{commit} {path}", []).extend(hits)
                found.append((len(hits), path, f" added by commit {commit}"))

    found.sort(key=lambda x: (-x[0], x[1]))
    for n, path, note in found:
        print(f"{n:6d} phrases  {path}{note}")
    for path in sorted(set(allow) - used - {p for _, p, _ in found}):
        print(f"note: the exception for {path} is no longer needed")
    if a.details:
        Path(a.details).write_text(json.dumps(details, indent=1), encoding="utf-8")
    print(f"confidential scan: {read} tracked files read, {binary} binary files not readable, {n_ref} reference files; "
          f"{len(found)} findings with {sum(n for n, _, _ in found)} phrases; "
          f"{allowed_files} reviewed exceptions with {allowed_phrases} phrases")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

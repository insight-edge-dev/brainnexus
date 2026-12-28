"""The description of one release, written by the release workflow and signed there by GitHub (Mission 47, PROPOSED ADR-0082). Files only, no network.

  python tools/release/package.py --ci ci.jobs --own own.jobs --backend REF --frontend REF --media REF --out release-package.json

``ci.jobs`` and ``own.jobs``: the jobs of the two runs as GitHub's interface gives them, one JSON object on each line. Nothing is typed in: a job that did not
run or did not pass makes its check "missing" or "failure" (``core/release_gate.py``), and no server installs such a release. It refuses a job of another commit
and an image that is not named by its digest.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/backend/src"))
from brain_nexus.core import release_gate as G  # noqa: E402
from brain_nexus.core import release_manifest as RM  # noqa: E402
from brain_nexus.core import release_provenance as P  # noqa: E402


def jobs(raw: str, commit: str) -> tuple[dict[str, str], str]:
    """({name: result}, number of the run). Two jobs with one name: the worse one counts."""
    out: dict[str, str] = {}
    runs = set()
    for j in (json.loads(x) for x in raw.splitlines() if x.strip()):
        if j.get("head_sha") != commit:
            raise ValueError("a job belongs to another commit")
        runs.add(str(j["run_id"]))
        said = str(j.get("conclusion") or "missing")
        out[j["name"]] = said if out.get(j["name"], "success") == "success" else out[j["name"]]
    if len(runs) != 1:
        raise ValueError("the jobs of exactly one run are needed")
    return {k: v for k, v in out.items() if v != "missing"}, runs.pop()


def package(root: Path, ci: str, own: str, images: dict[str, str]) -> dict[str, Any]:
    m, _ = RM.build(root)
    commit = m["source"]["commit"]
    (from_ci, a), (from_own, b) = jobs(ci, commit), jobs(own, commit)
    return {"format": P.FORMAT, "repository": P.load_trust()["repository"], "commit": commit, "tree": m["source"]["tree"], "created_at": m["created_at"],
            "images": images, "manifest": m, "runs": {"ci": a, "release": b},
            "checks": G.results(from_ci, from_own, lambda f: (root / f).is_file(), f"runs {a} and {b}")}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for k in ("ci", "own", "out"):
        ap.add_argument(f"--{k}", type=Path, required=True)
    for k in P.IMAGES:
        ap.add_argument(f"--{k}", required=True)
    a = ap.parse_args(argv)
    p = package(ROOT, a.ci.read_text(encoding="utf-8"), a.own.read_text(encoding="utf-8"), {k: getattr(a, k) for k in P.IMAGES})
    raw = json.dumps(p, sort_keys=True, indent=1) + "\n"
    P.read_package(raw, P.load_trust())   # the same reading as on the server
    a.out.write_text(raw, encoding="utf-8", newline="\n")
    for c in p["checks"]:
        print(f"{c['result']:8} {c['id']}: {c['source']}")
    held = [c["id"] for c in p["checks"] if c["result"] != "success"]
    print(f"release {p['commit'][:12]}: " + (f"no server installs it: {', '.join(held)}" if held else "every fixed check passed"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

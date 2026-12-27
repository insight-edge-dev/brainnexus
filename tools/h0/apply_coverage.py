#!/usr/bin/env python3
"""Merge analysis-agent coverage reports into SPEC_COVERAGE.json (private: keep it in .local/h0/, never in Git).

Each report is JSON {"files": {"<path relative to frozen_rc4>": "READ_FULL|READ_PARTIAL"}}.
Only upgrades depth (NOT_REVIEWED < MACHINE_INDEXED < READ_PARTIAL < READ_FULL); unknown paths are rejected.
Usage: python apply_coverage.py <.local/h0/SPEC_COVERAGE.json> <report.json> [...]
"""
import json, sys

RANK = {"NOT_REVIEWED": 0, "MACHINE_INDEXED": 1, "READ_PARTIAL": 2, "READ_FULL": 3}


def main():
    cov_path, reports = sys.argv[1], sys.argv[2:]
    cov = json.load(open(cov_path, encoding="utf-8"))
    files = cov["files"]
    unknown, changed = [], 0
    for rp in reports:
        for path, depth in json.load(open(rp, encoding="utf-8"))["files"].items():
            if path not in files:
                unknown.append(path); continue
            if depth not in RANK:
                raise SystemExit(f"bad depth {depth} for {path}")
            if RANK[depth] > RANK[files[path]]:
                files[path] = depth; changed += 1
    json.dump(cov, open(cov_path, "w", encoding="utf-8"), indent=1)
    print(f"updated {changed} entries; unknown paths: {unknown}")


if __name__ == "__main__":
    main()

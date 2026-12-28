# Reference documents that are kept privately

The specification of the client is confidential and this repository is public. Documents that quote or summarise it, and
logs that the reference's own programs printed, were taken out of the branch on 2026-12-27 (owner decision). They are
kept on the owner's computer, under the same names and paths, with checksums:

- `docs/spec_analysis/` (batches A–F, coverage, contract conflict tables, ticket lane proposal)
- `docs/tasks/` (task packs T01–T06, T22, T42)
- `docs/h0/SPEC_INVENTORY.csv`, `docs/h0/SPEC_COVERAGE.json`
- `docs/h0/intake/` (intake draft and preflight results; the empty template `assignments.example.json` stays here)
- `docs/h0/evidence/`: `replay_windows/` and the `03_run_candidate.log` of each verification run

Where another document names one of these files, it means the private copy. Ask the owner for access. Do not put such
documents back: refer to the specification by path and ID only. `tools/ci/confidential_scan.py` checks this.

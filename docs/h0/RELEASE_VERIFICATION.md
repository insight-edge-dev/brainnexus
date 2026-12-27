# RC4 Release Verification — H0 evidence

Executed by: AI coding agent (Claude Code), 2026-12-17, host described in `ENVIRONMENT_INVENTORY.json`.
**This is not independent human verification.** L06 + a distinct reviewer must re-run or witness it.
Raw logs: `evidence/` (`COMMAND_LEDGER.txt`, `01_*.log`, `02_*.log`; `03_*.log` and `replay_windows/` are kept privately, see `docs/spec_analysis/README.md`).

## 1. Archive integrity

| Item | Result |
|---|---|
| Supplied archive | `BRAIN_NEXUS_V502_RC4_Current_Team_Handoff (4).zip` (workspace) and identical copy in `%USERPROFILE%\Downloads` |
| Outer SHA-256 | `8dadfadb791ed904ebcc33b62d201c439f12a8060e96a7a6305cb83ecca7c4db` (both copies identical, 18,197,431 bytes) |
| Outer checksum authority | **None supplied.** Envelope states the outer digest is transfer integrity only. LIMITATION recorded, not a blocker. |
| Outer CRC (`zipfile.testzip`) | PASS, 10 entries, safe extraction 10/0 rejected |
| Inner frozen archive | `BRAIN_NEXUS_V502_RC4_Corrective_Engineering_Handoff_HOLD.zip`, 18,167,487 bytes |
| Inner SHA-256 | `19ae96c8a852e582672ead56cf505a93969c8faddd726b34c589ada0ef667497` |
| vs companion `.sha256` | **MATCH** (`sha256sum -c` OK) |
| vs owner-approved digest (envelope START_HERE + status JSON + H0_KICKOFF) | **MATCH**. Note: all three sources travel inside the same envelope; START_HERE asks for comparison "through the release-owner channel" — an out-of-band confirmation from the owner is still **PENDING**. |
| Digital signature | Not present (`digital_signature_present_or_verified: false` in status). Checksum ≠ provenance. |
| Inner extraction | 490 files, 0 rejected (path traversal/absolute/symlink checks), to `reference/frozen_rc4/` |

The 7 files named in the master prompt are all present: 5 at envelope root + inner ZIP + its `.sha256`. The original ZIPs were not modified.

## 2. Official offline commands (from inner START_HERE.md)

Interpreter: isolated venv `.venv-reference` (Python 3.15.3 + `jsonschema==4.26.0`, the only stated dependency). Node v26.15.0 (≥22.13 required).

| # | Command (cwd `reference/frozen_rc4`) | UTC | Exit | Result |
|---|---|---|---|---|
| 1 | `python verify_release.py verify-directory .` | 08:37:46 | 0 | PASS 5.0.2-RC4: 490 files (manifest + 489 hashed) |
| 2 | `python RC4_CORRECTIVE_OVERLAY/prepare_candidate_rc4.py <abs>/reference_runs/rc4-candidate` | 08:37:47–49 | 0 | PASS exact RC4 candidate: 302 files; 2 RC3 replacements |
| 3 | `sh RC4_CORRECTIVE_OVERLAY/run_candidate_rc4.sh <abs>/reference_runs/rc4-candidate` | 08:37:54–08:39:24 | **1** | Stopped at stage 1 (`set -e`): 431 tests, **6 errors**, all `PermissionError [WinError 32]` |
| 4 | `prepare_candidate_rc4.py --verify-only <candidate>` | (replay stage 00 and 25) | 0 | PASS before and after replay — candidate unchanged |

## 3. Per-stage replay (NON-OFFICIAL, Windows)

Because #3 aborts at its first stage on Windows, `tools/h0/replay_rc4_stages.py` re-ran every stage of `run_candidate_rc4.sh` independently (same order/args; `;` PYTHONPATH separator; continue on failure). Summary: `replay_summary.json` (logs of the reference's programs are kept privately, see `docs/spec_analysis/README.md`).

| Check class | Executed | Passed | Errors | Cause of errors |
|---|---:|---:|---:|---|
| Python inherited + corrective (tests, v49, v50, v501, RC2/RC3 regressions, commercial, adversarial) | 705 | 698 | 7 | 6× WinError 32 (SQLite file still open at TemporaryDirectory cleanup); 1× WinError 1314 (symlink privilege) |
| Portal (node --test) | 32 | 32 | 0 | — |
| Guarded demo | 66 | 66 | 0 | — |
| Pricing parity (verify_client_studio) | 101 | 101 | 0 | first attempt failed `spawnSync python EOF` because replay PATH lacked the venv; re-run with venv on PATH exit 0 (`18b_*.log`) |
| Independent challenge (13 Py + 2 UI) | 15 | 15 | 0 | — |
| Release integrity mutations | 15 | 14 | 1 | WinError 1314 (symlink privilege) |
| **Total** | **934** | **926** | **8** | All 8 are Windows-host environment errors, not assertion failures |

Plus structural stages: `nexus.py` 0, `validate_contracts.py` 0 (8 event schemas, 24 typed routes), `sync_prompts.py --check` 0 (52 task, 185 capability, 8 parent + 3 L02 sublane prompts).

`verify_tree.py` exit 1 "requirement tree source mismatch". Root cause isolated: `str(Path.relative_to())` emits `\` on Windows in three `sources.*.filename` fields. After normalising separators the computed tree **equals** the stored tree; all source SHA-256 values match. Registry counts reproduced: 627 (574+53), 52 tasks, 185 tickets, 65 agents, 185 capabilities, 34 workflows, 24 contracts, 504 role mappings, 46 UI criteria, 129 trace requirements, 191 workflow-step owners, 10 decisions.

## 4. Official run on native Linux (2026-12-17, session 2)

Host: WSL2 Ubuntu 26.04.1 LTS (kernel 6.18.58.1-microsoft-standard-WSL2), unprivileged user `bnverify` (uid 1000), native ext4 home directory. Script: `tools/h0/linux_official_verify.sh` (copies the inner ZIP, re-checks the owner digest, safe-extracts into a fresh timestamped directory, creates a venv with only `jsonschema==4.26.0`, runs the four START_HERE commands verbatim, then re-verifies the frozen tree). Reference scripts not modified.

| Run | Toolchain | Result | Evidence |
|---|---|---|---|
| 1 | Python 3.14.4, distro Node 22.22.1, **no ffmpeg** | `run_candidate_rc4.sh` exit 1: 2 `setUpClass` errors `FileNotFoundError: 'ffmpeg'` (376 tests ran) | `evidence/linux_run1_missing_ffmpeg/` |
| 2 | + ffmpeg 8.0.1 (apt), distro Node 22.22.1 | exit 1: all 705 Python checks OK; `node --test` failed `ERR_UNKNOWN_FILE_EXTENSION ".ts"` — Ubuntu's `nodejs 22.22.1+dfsg` build lacks TypeScript stripping | `evidence/linux_run2_distro_node_no_strip_types/` |
| **3** | + **official nodejs.org v22.23.5** (SHASUMS256 verified), ffmpeg 8.0.1 | **all five commands exit 0** | `evidence/linux/` |

Run 3 detail (fresh dir `~/rc4-verify-20261217T092125Z`, never reused):

| # | Command | UTC | Exit |
|---|---|---|---|
| 1 | `python verify_release.py verify-directory .` | 09:21:28 | 0 (490 files, 489 hashed) |
| 2 | `python RC4_CORRECTIVE_OVERLAY/prepare_candidate_rc4.py <abs>/rc4-candidate` | 09:21:29 | 0 (302 files) |
| 3 | `sh RC4_CORRECTIVE_OVERLAY/run_candidate_rc4.sh <abs>/rc4-candidate` | 09:21:29–09:22:18 | **0** |
| 4 | `python RC4_CORRECTIVE_OVERLAY/prepare_candidate_rc4.py --verify-only <abs>/rc4-candidate` | 09:22:18 | 0 |
| 5 | `python verify_release.py verify-directory .` (post-run, frozen tree unchanged) | 09:22:18 | 0 |

Check tally from the private `evidence/linux/03_run_candidate.log` (counted, not inferred): Python unittest 733 tests in 15 runs, 15× `OK`, 0× `FAILED` (705 inherited/corrective + 13 independent + 15 integrity mutations); node portal 22 + 10 = 32 pass, 0 fail; guarded demo 66 pass, 0 fail; UI probes 2 PASS; pricing parity "101 cross-language canonical full estimates match"; `verify_tree.py`: "PASS exact requirement tree" with all 13 registry counts. **Total 934/934 passed. Matches RC4_CLOSEOUT 934/934.**

Linux vs Windows replay: the 6 WinError 32, 2 WinError 1314 errors and the `verify_tree` path-separator mismatch do not occur on Linux — confirmed host-specific.

## 5. Disposition

- **Integrity: VERIFIED** (exact owner digest, manifest 489/489, candidate 302/302, frozen tree unchanged after run).
- **Official reference regression: PASS on native Linux — 934/934, exit 0** (AI-agent execution; L06 + distinct human must witness or re-run for it to count as independent evidence).
- New findings: (F3) START_HERE prerequisites omit **ffmpeg** (required by `test_delivery_v47` / `test_hardening_v48`); (F4) Debian/Ubuntu `nodejs` packages do not satisfy "TypeScript stripping" — use official nodejs.org builds. Earlier: (F1) unclosed SQLite connections in 6 test paths (visible only on Windows); (F2) `verify_tree.py` not path-portable on Windows.
- Owner-approved digest still needs out-of-band confirmation (B-11).
- Nothing here is production evidence. Production remains HOLD.

# Local restore drill on throwaway containers (Mission 38 lane H, 2026-12-22)

**SYNTHETIC engineering evidence** (`"synthetic": true`). AI-run on the home laptop, sandbox, pre-T00. It is **not** a
W27 restore receipt, not T24 evidence and cannot satisfy a gate: a named human records those from a real drill on the
drill host. No persistent database was touched (`bn_sandbox_dev` and the `brain-nexus-dev` stack were not addressed).

## What ran
`tools/ci/restore_drill_local.py` mirrors `infra/deploy/backup/restore_drill.example.sh` without its off-host parts
(no rclone remote and no `age` key custody exist yet, D-6):

1. new pinned `pgvector/pgvector:0.8.7-pg16-bookworm@sha256:484e8380…579f` container `bn-drill-src-<random>` on
   `127.0.0.1:55563`, random admin password;
2. `BN_ENV=test`, `BN_TEST_PG_DISPOSABLE=1`: `bootstrap.recreate_database` (guarded by
   `assert_disposable_cluster`), `bootstrap.migrate` to head, 2 synthetic tenants × 5 HMAC audit records signed with an
   ephemeral key;
3. source status captured (revision, per-table rows + digests via `restore_verify.DIGEST_SQL`, audit chain heads),
   `pg_dump -Fc` inside that container, `SHA256SUMS` (backup.example.sh layout);
4. `apps/backend/scripts/restore_verify.py --backup DIR --expect-status status.json --json` (restores into another new
   `--network none` container and compares everything);
5. a tampered copy (one byte appended to the dump) must be refused;
6. both containers and the work directory removed.

## Command and result
```bash
apps/backend/.venv/Scripts/python.exe tools/ci/restore_drill_local.py --port 55563 --json <scratch>/drill.json
```
Exit **0**. Report (verbatim values):

| Field | Value |
|---|---|
| revision | `0029_platform_directory` (head of this tree) |
| dump | 395 932 bytes, sha256 `e35d3ed7c2c1a66983ce789561e8d94aebb06f30a303ecac5ec6cd58039a3da1` |
| tables compared (rows + digests) | 72 |
| audit chains | 2, both verified in `hmac` mode after restore |
| `restore_verify.py` exit / verified / problems | 0 / true / `[]` |
| tables without FORCE RLS after restore | `[]` |
| restore container removed | true |
| tampered backup | exit 1, `refused: BACKUP_CHECKSUM_MISMATCH: bn_proto_test.dump` |
| source container removed | true |
| timings | source ready 15.1 s; migrated by 23.8 s; dump 0.7 s; restore + verify 14.3 s; **total 41.8 s** |

The 41.8 s is for a near-empty synthetic database on a laptop; it says nothing about the proposed 2 h RTO (A10),
which stays a target until a measured drill on representative data by a named human.

## Template checks (same day)
- `restore_drill.example.sh` dry run with `backup.env.example` (+ `BN_RESTORE_DRILL_ROOT`, `BN_RESTORE_DRILL_REPO`):
  plan printed, exit 0. Refused (exit 2): `BN_DEPLOY_ENV=dev`, archive name `../etc/passwd`, drill root `/tmp/x`.
- Both backup templates now read their env file literally (no `source`); `./dev.sh deploy check` proves refusal of
  command substitution, non-`BN_` lines and `BN_DEPLOY_ENV=dev`, and that no code ran.
- Not exercised (no infrastructure): rclone fetch, `age` decryption, node-exporter metric write, multi-database
  archives (`temporal`, `temporal_visibility`), PITR/WAL (D-7).
- The backend suite also runs the drill (`test_b96_restore_verify.py`) against its own throwaway test database.

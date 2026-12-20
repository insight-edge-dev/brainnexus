# B9 lane 6 — final security and deployment preparation (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED (throwaway DBs/containers only). REVIEW_PENDING (named independent human reviewer).
Nothing deployed, pushed, or logged in to a registry; no provider called; `bn_sandbox_dev` and `.local/` untouched.
Results record: `docs/operations/SECURITY_VERIFICATION.md`.

## What
| Piece | File |
|---|---|
| Catalog-wide forced-RLS proof (every public table, reviewed exemptions, no TRUNCATE, SECURITY DEFINER search_path) | `tests/test_b96_rls_catalog.py` |
| Backup verification, audit linkage, forward-only, lock-timeout guards | `infra/deploy_safety.py` |
| `deploy_db.py migrate --backup-dir` (enforced), forward-only refusal, `audit-verify` | `scripts/deploy_db.py` |
| Migration `lock_timeout` (deployed default 5s; `BN_MIGRATION_LOCK_TIMEOUT`) | `migrations/env.py` |
| Restore drill into a throwaway `--network none` container | `scripts/restore_verify.py`, `tests/test_b96_restore_verify.py` |
| Migrate job mounts the pre-migration backup read-only | `infra/deploy/compose.yml`, `deploy.env.example` |
| Base images digest-pinned; CI actions SHA-pinned; CI imports every module inside the built image | Dockerfiles, `.github/workflows/ci.yml` |
| **Defect fix:** `REPO_ROOT = parents[5]` crashed the backend image on import (no `apps/` level in `/app/src`) | `config/environment.py` |

Requirement IDs: QA501-Q01-05 (T50 human GO stays human; untouched), QA501-Q07-03 (restore drill is the
mechanism; "never resurrects revoked trust" is NOT yet proven — needs a drill with a revoked session/key fixture).
Invariants re-tested: unauthorized actor denied, unapproved paid call denied, self-approval denied, cross-tenant denied.

## Limits / blocked
- `docker scout cves` needs a Docker ID login (external; not authorized). Advisory lookup done via deps.dev/OSV (GET).
- `orjson 3.13.0` (transitive, langsmith/langgraph-sdk): 4 advisories, no fixed release (no dep changes allowed).
- `scenarios/demo.py` (Lane 3) has the same `parents[5]` defect; new CI import step fails until fixed:
  `_HERE = Path(__file__).resolve(); REPO_ROOT = _HERE.parents[5] if _HERE.parents[4].name == "apps" else _HERE.parents[3]`.
- Production: identity provider (`IDP_DECISION_PENDING` in the image), servers/TLS/proxy/domain, Temporal topology
  (T13), object storage + Garage licence (T01), FFmpeg licensing, external credentials/secret manager, off-host
  backups + retention + alerting channel, T19 → T47 → T50 → T51.

## Rollback
Revert the lane commits. No migration; no data change. Compose: the migrate job then no longer requires a backup mount.

# FM-7 — security, reliability and deployment closure (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED (throwaway DB/containers, lane image tags only). REVIEW_PENDING (named independent
human reviewer). Nothing deployed, pushed or logged in; no provider called; `bn_sandbox_dev` and `.local/` untouched.
Results: `docs/operations/SECURITY_VERIFICATION.md` (FM-7 section).

## What
| Piece | File |
|---|---|
| External tracing refused in every environment (flags/keys; names only in the error) | `config/settings.py` (`refuse_external_tracing`) |
| Staging/production refuse an MFA policy that drops a default privileged role | `core/oidc.py` (`load_oidc_config`) |
| Restore never resurrects revoked trust: `deploy_db.py post-restore --confirm-restored` | `infra/deploy_safety.py`, `scripts/deploy_db.py` |
| Production template, non-secret backend config file, value-free secret templates | `infra/deploy/*.env.example`, `infra/deploy/secrets/` |
| Compose: backend config file before secrets; tracing pinned off | `infra/deploy/compose.yml` |
| Template validation (staging + production, all profiles, negative) | `tools/ci/deploy_check.sh`; `./dev.sh deploy check` |
| Offline Trivy image scan (digest-pinned scanner; no account/upload) + reviewed accepted list | `tools/ci/image_scan.sh`, `tools/ci/trivyignore`, CI `containers` job |
| Backend on Debian 13 slim (digest-pinned), pip removed; frontend runtime without npm/npx/corepack/yarn | Dockerfiles |
| `websockets==17.4` declared directly (FM-2 Realtime adapter; same locked version) | `pyproject.toml`, `uv.lock` |
| Tests | `tests/test_fm7_security.py` (DB-free, 29), `tests/test_fm7_restore_trust.py` (DB, 2) |

Requirement IDs: QA501-Q07-03 (restore drill: revoked trust not resurrected — sessions proven; kill switches and
provider keys revoked after the backup remain an operator step), QA501-Q01-05 (T50 stays human; untouched).
Invariants re-run: unauthorized actor denied, unapproved paid call denied, self-approval denied, cross-tenant denied,
forced RLS on every table through 0019.

## Limits / blocked (exact dependency)
- orjson PYSEC-2026-4403..4406: no upstream fix. Replacement `meteorjson[orjson]` = **owner decision** (new
  dependency from a temporary fork, younger than ADR-0014's 14 days, shim runtime not verified here).
- Residual OS CVEs without Debian fixes; accepted CVE-2026-18140 (review 2027-01-31 / temporalio upgrade).
- FFmpeg in images: LGPL-only build possible, but codec set and licence/patent position = **owner decision** (T01).
- IdP choice (`IDP_DECISION_PENDING`), servers/TLS/domain, T13 Temporal topology, object storage + Garage licence,
  secret manager, off-host backups/retention, alerting channel, T19 → T47 → T50 → T51.

## Rollback
Revert the lane commits. No migration, no data change. Images: rebuild from the previous Dockerfiles (bookworm digest
in git history). `post-restore` is opt-in and only revokes sessions (users sign in again).

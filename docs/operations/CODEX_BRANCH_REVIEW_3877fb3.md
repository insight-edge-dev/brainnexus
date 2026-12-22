# Review: Codex `origin/infra/production-deployment` @ 3877fb3 vs `development/dec21-home` @ dcd3840

Status: sandbox, pre-T00 · AI review (Mission 37 lane K, 2026-12-22) · **not** the independent human review the
merge needs (AGENTS.md: AI review never replaces it) · Production **HOLD** · nothing pushed, deployed or published.

## 1. Refs and history

| Item | Value |
|---|---|
| Codex tip | `3877fb31e28dd0e20a36d374bef193acf7371b80` (present locally; no fetch needed) |
| Home tip | `dcd38403d33930ec3aaffe5080e0711bee94e850` (`development/dec21-home`) |
| Merge base | `1c3ada11c7418e917279107537754665227f1217` (Checkpoint #35, the parent of the `00de2fe` main merge) |
| Codex side since base | **1 commit**: `3877fb3 T13 guard deployed frontend access and prepare locked production verification` (8 files, +179 / −2) |
| Home side since base | 43 commits, 138 files (+26 406 / −10 399) |
| Files touched by both sides | **none**; none of the 8 Codex files changed on the home side since the base |
| `git merge-tree --write-tree dcd3840 3877fb3` | exit 0, tree `7f656419…`: **no textual conflict** |

Commands: `git merge-base HEAD 3877fb3`, `git log --oneline <base>..3877fb3`, `git diff --stat HEAD...3877fb3`,
`git diff --shortstat 3877fb3...dcd3840`, `git merge-tree --write-tree --name-only HEAD 3877fb3`.

## 2. Per-file classification

| File | Change | Classification | Notes |
|---|---|---|---|
| `.github/workflows/production.yml` (new) | manual "Production readiness" workflow: verification → recovery evidence → `production` job locked (`if: false`, `exit 1`) | compatible · **security implication** · integration requirement | §4.2. The five CI job names it requires match `.github/workflows/ci.yml` on dec21-home exactly (checked). Adding/renaming a CI job breaks it (fails closed). |
| `apps/frontend/src/lib/dev-principal.ts` | `sessionOnly(env)`: true when `BN_ENV` is set and not `dev`/`development`/`test`; `configuredPrincipals()` returns nothing then | compatible · **security implication** | §4.1. Home side has no change here; `b9-lane-5` dev-principal tests still pass. |
| `apps/frontend/app/api/sandbox/[...path]/route.ts` | deployed modes: no session → 401; unsafe method without same Origin → 403 (before any backend call) | compatible · security implication | Home side unchanged since base. |
| `apps/frontend/app/api/dev-principal/route.ts` | deployed modes: GET/POST → 404 | compatible | — |
| `apps/frontend/app/api/demo/[...path]/route.ts` | deployed modes: demo files → 404 | compatible | — |
| `apps/frontend/e2e/production-access.spec.ts` (new) | server-less unit-style spec over modes `production`, `staging`, `unknown`, `""` | compatible | Runs in the default `chromium` project (not `connected-*`). |
| `infra/deploy/compose.yml` | frontend `environment: BN_ENV: ${BN_DEPLOY_ENV}` | compatible · **integration requirement (Lane A1 overlap)** | §5. |
| `docs/operations/PRODUCTION_ACCESS.md` (new) | trust boundary + release lock description | compatible · duplicate-adjacent | Overlaps in topic with `DEPLOYMENT_INTEGRATION_HOME.md` (I-1) and `DEPLOYMENT.md` §4 (rollback); no contradiction found. Its "Local engineering evidence" counts (2 305 backend / 268 frontend / 94 connected) are from Codex's older base and are **not** current evidence (current: 2839 / 340 / 95 per Checkpoint #36). |

No duplicate implementation was found: the home side has no other deployed-mode guard on the BFF, no production
workflow and no frontend `BN_ENV`. The home topology overlays (`infra/deploy/topology/*`) do not redefine the frontend
`environment`, so they merge with it (rendered check in §6).

## 3. Conflict hunks

None. `git merge-tree` reported a clean tree, and a real `git merge --no-ff --no-commit 3877fb3` in the lane K
worktree completed with "Automatic merge went well". Semantic checks done on the merged tree (§6) found no conflict
either: the sandbox dev path keeps `BN_ENV` unset for the frontend (`dev.sh` sets `BN_ENV` only for backend
processes; `playwright.config.ts` sets none), so local/offline/connected-fixture behaviour is unchanged.

## 4. Security review

### 4.1 Deployed-frontend access guards (T13, QA501-Q05-03)

Good:
- Stale developer tokens are ignored in any non-dev mode (`configuredPrincipals()` empty), so a leftover
  `BN_SANDBOX_API_TOKEN` in a frontend secrets file can no longer act as the private sandbox operator.
- An **empty** `BN_ENV` and unknown values are treated as deployed (fail closed for typos).
- Anonymous BFF calls get 401 before any backend request; unsafe cookie calls need the exact own Origin (403 otherwise)
  — adds a frontend-side CSRF check on top of the backend's.
- Dev-principal switcher and demo files are hidden (404) in deployed modes.
- In the compose template, `BN_ENV` comes from `environment:`, which overrides `env_file:`; `BN_DEPLOY_ENV` is required
  by the project `name:` (`:?`), so the deployed frontend can never start with `BN_ENV` unset via this template.

Findings:

| ID | Severity (AI estimate) | Finding | Recommendation |
|---|---|---|---|
| K-S1 | Medium | `sessionOnly()` **fails open when `BN_ENV` is unset**. The frontend image started outside `infra/deploy/compose.yml` (plain `docker run`, another orchestrator, a future template) with a dev token in its environment would re-enable the dev-principal fallback, the switcher and demo files. | Fail closed at the image: `ENV BN_ENV=production` in `apps/frontend/Dockerfile`, with `dev.sh` and `playwright.config.ts` setting `BN_ENV=dev` explicitly. Not done here: it changes frontend-lane files and test configs; needs a frontend-lane change + full e2e. (`NODE_ENV` cannot be used: `next start` also sets `production` in tests.) |
| K-S2 | Low | `sameOrigin()` trusts `Host` and `X-Forwarded-Proto`. Safe only because the frontend is published on loopback (or not at all with the proxy overlay) and Caddy sets these headers itself. | Keep the frontend unreachable except through the proxy (topology_check P1 enforces it); do not add `trusted_proxies` in Caddy without review. |
| K-S3 | Low | The guard does not verify identity (Codex doc says so): a forged `__Host-bn_session` cookie is forwarded for GET. | Correct by design: the backend validates sessions; keep backend session/membership/client-viewer tests in the T19 evidence set. |
| K-S4 | Info | A `BN_DEPLOY_ENV=dev` value would disable the guard (and enable backend dev behaviour). | Pre-existing; backup/drill scripts already refuse anything but `staging|production`. Consider a compose-time check in `deploy_check.sh`. |

### 4.2 Locked production workflow (`production.yml`)

Good: `workflow_dispatch` only; `permissions` read-only (`contents/actions/checks: read`); no third-party actions and
no secrets; the commit input reaches the shell only via `env` (no `${{ }}` expression injection in `run:`); it must
equal `GITHUB_SHA`, the dispatch ref must be `refs/heads/main` and main's HEAD must still be that SHA (a moved main
fails closed); it requires a successful **push** CI run on main for that SHA with exactly the five named jobs, all
successful (`filter=latest` handles re-runs); `concurrency` serialises releases without cancelling; the `production`
job is doubly locked (`if: ${{ false }}` and `exit 1`) and has no deploy command or SSH material.

Findings:

| ID | Severity (AI estimate) | Finding | Recommendation |
|---|---|---|---|
| K-S5 | Medium (latent) | Recovery evidence trusts any check run from the app id in `vars.PRODUCTION_RECOVERY_APP_ID`. If someone sets it to the **GitHub Actions app** (id 15368 on github.com — verify), any workflow with `checks: write` could forge `backup-readiness`/`rollback-readiness` checks. | Reject the Actions app id explicitly in the job, and require a dedicated GitHub App whose private key is held by the recovery operator (named human). Document who may edit repository variables. |
| K-S6 | Low | Evidence freshness is 24 h of `completed_at`, but nothing ties the evidence to the backup actually used (digest, archive name). | When the deploy step is designed, require the check output to carry the archive name + sha256 and the restore-drill duration, and compare them to the release ledger (`infra/deploy/release/releases.tsv.example`). |
| K-S7 | Info | `ci.yml` uses `cancel-in-progress: true`; a superseded main push leaves a cancelled run → this workflow fails closed. | Acceptable; rerun CI on the candidate SHA. |
| K-S8 | Info | When the `production` job is unlocked it needs an environment with required reviewers, no self-review, no admin bypass, deployment branch = main, and a job timeout. | Codex doc lists these; keep them as T47/T50 checklist items. |

No secret, token, account id or client data in the 8 files (secret scan on the merged tree: 0 findings).

## 5. Overlap with Lane A1 (watchdog healthcheck in `infra/deploy/compose.yml`)

- Codex changes compose.yml only at the **frontend** `environment:` block (one inserted line, ~line 93). Lane A1 is to
  add an explicit healthcheck to the **watchdog** service (~lines 110–130). The hunks are not adjacent, so a textual
  conflict is not expected in either merge order (not provable until A1's commit exists: re-run
  `git merge-tree --write-tree` against it).
- Once A1 lands, `infra/deploy/topology/compose.workers.yml` still overrides the watchdog healthcheck (the home-lane-D
  workaround, DEPLOYMENT_INTEGRATION_HOME.md §1). The override must be identical to, or removed in favour of, the
  compose.yml one, and `topology_check.py` P5 re-run. Owner: whoever merges A1.
- `test_fm7_security.py::test_compose_backend_pins_tracing_off_and_loads_config_before_secrets` reads compose.yml; A1
  should run it (`./dev.sh test backend`) after its edit.

## 6. Validation done on the merged tree (lane K worktree; local, AI-run; not acceptance evidence)

| Check | Result |
|---|---|
| `./dev.sh deploy check` before the merge | both deploy templates valid + refusal; monitoring overlay valid + refusal; `topology: OK (7 combinations, Dockerfiles checked, 7 documented exceptions)` |
| `./dev.sh deploy check` after the merge | identical result (all OK) |
| Rendered `compose.yml + topology/compose.workers.yml + topology/compose.proxy.yml` (production template) | frontend environment = `{BN_API_MODE: connected-sandbox, BN_ENV: production, BN_SANDBOX_API_ALLOWED_HOSTS: backend, BN_SANDBOX_API_BASE: http://backend:8000}`, no frontend ports (proxy overlay) |
| `npx tsc --noEmit`, `npx eslint app/api src/lib/dev-principal.ts e2e/production-access.spec.ts e2e/b9-lane-5.spec.ts` | 0 errors |
| `next build` + full offline Playwright suite on isolated ports (`BN_E2E_PORT=3700`, `BN_E2E_CONNECTED_PORT=3750`) | **341 passed** (340 previous + the new T13 spec), 0 failed |
| `python -I tools/ci/secret_scan.py <worktree>` | 0 findings |
| Not run | backend suite (shared test ports in use by other lanes; the merge touches no backend file), container builds, image scan, GitHub workflow run (never run locally; nothing pushed) |

## 7. Recommended merge order and exact steps

1. **Independent human review** of 3877fb3 and of this report (named reviewer, no self-review). Decide K-S1 and K-S5
   (accept as follow-ups or require before merge).
2. Merge the integration commit prepared by lane K (`Lane K: merge Codex origin/infra/production-deployment 3877fb3…`)
   into `development/dec21-home` — or redo it there:
   ```bash
   git switch development/dec21-home
   git merge --no-ff 3877fb3            # clean: no conflicts expected (merge-tree verified)
   ./dev.sh deploy check                # must print "topology: OK" and the rollback template line
   (cd apps/frontend && npx tsc --noEmit && npm run lint && npm run build && npx playwright test)
   ./dev.sh test backend                # only when no other lane uses the test ports
   python -I tools/ci/secret_scan.py .
   ```
3. Then Lane A1's watchdog healthcheck in compose.yml (re-run `git merge-tree` first; reconcile the
   `compose.workers.yml` override; re-run `./dev.sh deploy check` and `./dev.sh test backend`).
4. Follow-ups: K-S1 (image-level fail-closed `BN_ENV`, frontend lane), K-S5 (reject Actions app id; dedicated recovery
   app), K-S6 (evidence ↔ release ledger).
5. Push / PR to `main` only on human instruction (AGENTS.md); `production.yml` stays locked; T19 → T47 → T50 → T51
   unchanged. Merging grants no deployment authority.

Rollback of the merge: `git revert -m 1 <merge commit>` (the guards are frontend-only; per PRODUCTION_ACCESS.md, close
ingress first if a deployed frontend ever depended on them).

## 8. Mission 38 status of the findings (lane H, 2026-12-22; AI work, review pending)
| ID | Status | Where |
|---|---|---|
| K-S1 | FIXED by central (`5391220`, image `BN_ENV=production`, build profile, startup guard, backend image stamp); lane H re-ran `tools/ci/image_auth_check.sh` on a fresh backend build: OK | `SECURITY_VERIFICATION.md` (Mission 38 lane H) |
| K-S2 | Unchanged by design: frontend unreachable except via the proxy (topology_check P1 still OK, 8 combinations) | — |
| K-S3 | Unchanged by design (backend validates sessions) | — |
| K-S4 | FIXED: compose-time allowlist `include: env-guard/${BN_DEPLOY_ENV}.yml`; `deploy_check.sh` proves 6 refusals per template | `CONFIGURATION_SEPARATION.md` §4 |
| K-S5 | FIXED by central (`tools/ci/recovery_evidence.py`, reviewed issuer file, GitHub-operated apps refused); lane H added an offline `--self-test` run by `deploy_check.sh` and CI | — |
| K-S6 | PARTIAL → rollback evidence bound to the release ledger (`--ledger`); backup archive ↔ ledger binding open (no archive column); wiring into `production.yml` belongs to the T47 deploy-step design | `SECURITY_VERIFICATION.md` |
| K-S7 | Unchanged (acceptable) | — |
| K-S8 | Unchanged: T47/T50 checklist items (environment reviewers, no self-review, no admin bypass, branch = main, job timeout) | — |

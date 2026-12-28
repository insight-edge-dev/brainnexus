# Developer environment: dev IdP, local workers, worktrees, Windows/Linux notes (Mission 38 lane H, 2026-12-22)

Sandbox, pre-T00 · development only · nothing here applies to staging or production (every helper below refuses a
shell whose `BN_ENV`, or root `.env` `BN_ENV`, is not development).

## 1. Dev IdP settings (`.run/idp.env`)
`./dev.sh idp up` starts the loopback OIDC provider (`:8189`) **and writes `.run/idp.env`** (mode 0600; atomic) with
the backend settings for it: `BN_OIDC_ISSUER`, `BN_OIDC_CLIENT_ID`, `BN_OIDC_DISCOVERY`, `BN_OIDC_REDIRECT_ALLOWLIST`,
`BN_OIDC_POST_LOGOUT_REDIRECT_ALLOWLIST`, `BN_OIDC_ROLE_CLAIM`, `BN_OIDC_ROLE_MAP`, `BN_OIDC_CLIENT_ROLE_MAP` (public PKCE
client: no secret). The JSON values are not shell-quoted, so **never `source` this file**.

- `./dev.sh backend` and `./dev.sh up` load it automatically while the IdP answers on the file's issuer (otherwise a
  warning, nothing loaded). Lines are read literally (no eval, no expansion, no quote processing); only the names
  above are accepted; the issuer must be `http://127.0.0.1|localhost|[::1]:PORT`; duplicates, control characters,
  `export` prefixes and malformed lines are refused. A variable already set in the shell wins. `BN_DEV_IDP_AUTOLOAD=0`
  turns autoloading off. `./dev.sh idp stop` removes the file.
- `./dev.sh idp env` prints the literal lines (root `.env` format; the backend's own parser handles them);
  `./dev.sh idp env --export` prints `export NAME='…'` lines (`eval "$(./dev.sh idp env --export)"`);
  `./dev.sh idp env --check` validates `.run/idp.env` and prints names only.
- Connected integration tests (`./dev.sh test integration`) previously needed the backend started with these values
  exported by hand; now: `./dev.sh idp up && ./dev.sh stop && ./dev.sh up`.

## 1a. After an update of the code
`./dev.sh up` refuses to start when the installed Python packages are older than the code and names them: `./dev.sh setup backend`
installs them from the lockfile (the frontend is not touched). `./dev.sh sandbox restore TS --confirm bn_sandbox_dev` puts a backup
back after `./dev.sh stop`; the present database keeps all its rows as `bn_sandbox_dev_kept_<time>`, the state file is kept next to it,
and `./dev.sh sandbox-db put-back bn_sandbox_dev_kept_<time>` turns it around. Nothing is dropped.
The files are not unpacked by it. By hand, in the main folder and with the app stopped; what is there already stays as it is, and an archive
that a backup does not have is left out (`restore-check` names missing paid files):
```bash
B=.local/backups/TS
mkdir -p .local/media .local/production-runs .local/paid-media
tar -xzf $B/media_store.tar.gz     --skip-old-files -C .local/media
tar -xzf $B/production_runs.tar.gz --skip-old-files -C .local/production-runs
tar -xzf $B/paid_media.tar.gz      --skip-old-files -C .local/paid-media
```
With `BN_MEDIA_STORE_DIR` or `BN_PRODUCTION_RUNS_DIR` set, those folders are the targets. Files of a client that was deleted since come back too:
carry out its deletion again.
Both hold what may have gone out in the meantime (posts, accounts, orders with money) until a person compared it: `DEPLOYMENT.md` §5, "After a restore".
Encrypted copies on another disk or in a store: `BACKUP_AWAY.md`. Nothing leaves this computer before a person decided where to.

## 2. Local Temporal workers
```bash
./dev.sh workers check [core|media|all]     # role/environment guard (worker_main check), no network
./dev.sh workers start [core|media|all]     # health :8091 (core) / :8092 (media); logs/pids/status in .run/
./dev.sh workers status                     # GET /status of each worker + the API dispatch mode
./dev.sh workers stop  [core|media|all]     # also stopped by ./dev.sh stop
BN_TEMPORAL_DISPATCH=queue ./dev.sh up      # opt-in distributed mode: workers start before the backend
```
- Since Mission 45 `./dev.sh up` starts both workers in the default `inprocess` mode too: schedules, the checks of the Guardian and
  imports of knowledge run in the core worker. `BN_UP_WORKERS=0` leaves them out. `BN_TEMPORAL_DISPATCH` may also come from the
  root `.env`; `./dev.sh backend` in `queue` mode warns when the workers are not ready (requests would get 503).
- Each worker runs with a **clean environment** (`env -i` + an allowlist): never the root `.env`
  (`BN_CONFIG_FILES=0`), never a provider/publish credential. core gets the sandbox app role + audit key from
  `.local/sandbox.env` and the compose file path (POSTGRES_* are read by the settings layer but never exported, so the
  guard sees no admin value); media gets no database, audit or credential setting at all.
- Overrides: `BN_TEMPORAL_TARGET` (default `127.0.0.1:7233`), `BN_TEMPORAL_NAMESPACE` (`brain-nexus-dev`),
  `BN_WORKER_CORE_PORT`, `BN_WORKER_MEDIA_PORT`, `BN_SANDBOX_ENV_FILE` (verification against throwaway clusters only),
  and the non-secret worker/media tuning names (`BN_WORKER_*`, `BN_TEMPORAL_*_QUEUE`, `BN_FFMPEG_PATH`, `BN_MEDIA_*`).
- Stop on Windows is a hard stop (`taskkill /T /F`); an in-flight activity is retried by Temporal after its heartbeat
  timeout (A2 crash-recovery test). On Linux `kill` sends SIGTERM and the worker drains.

**Verified 2026-12-22 (lane H, throwaway Temporal `:57561` + throwaway Postgres `:55561`, never the dev stack):**
`./dev.sh workers check` → both `"allowed": true` (an `OPENAI_API_KEY` set in the calling shell did not reach the
worker); `start` → core `polling` on `proto-core` (identity `core:<pid>@<host>`), media `polling` on `proto-media`;
`temporal task-queue describe`: only `core:*` pollers on `proto-core`, only `media:*` on `proto-media`;
`MediaProbeWorkflow` on `proto-media` → `media AVAILABLE`; the same workflow on `proto-core` was not executed (core
worker: "Workflow class MediaProbeWorkflow is not registered on this worker"); `BN_TEMPORAL_CORE_QUEUE=proto-media`
→ guard exit 3 "must differ"; `BN_TEMPORAL_MEDIA_QUEUE=core` → exit 3 "must start with 'proto-'";
`BN_ENV=production ./dev.sh workers start` → refused; `stop` → both stopped, status "not running".

## 3. Lane worktrees
```bash
./dev.sh worktree setup            # backend .venv (uv sync --frozen) + frontend node_modules junction/symlink
BN_CI_PG_PORT=55561 BN_CI_TEMPORAL_PORT=57561 ./dev.sh test backend [files]
BN_E2E_PORT=3221 BN_E2E_CONNECTED_PORT=3271 ./dev.sh test frontend
```
The main checkout is found through `git rev-parse --git-common-dir`. On Windows the junction is created through
PowerShell `New-Item -ItemType Junction` (cmd's `mklink /J` mis-parses quoted paths with spaces from Git Bash). Never
run `npm install` in a worktree with a linked `node_modules` (it writes through the link into the main checkout).
`./dev.sh test frontend` picks webpack when the link crosses drives (Turbopack needs a common root).

## 4. Windows / Linux reliability fixes
- **CRLF:** `.gitattributes` now forces LF for `infra/**`, `tools/ci/**`, `**/Dockerfile`, `*.env.example` and the
  workflows (a Windows checkout with `core.autocrlf=true` had CRLF in every deploy template). The deploy-check
  renderer, the rollback template and the env loaders also strip `\r`.
- **Python discovery:** `tools/ci/deploy_check.sh`, `image_scan.sh`, `topology_up_check.sh` use the first
  interpreter that actually runs (`BN_PYTHON`, `python3`, `python`, `py -3`): the Windows Store `python3` alias exists
  on PATH but runs nothing.
- **uv discovery:** `find_uv` (A1) covers `BN_UV`, PATH, `~/.local/bin`, `~/.cargo/bin`, WinGet links, Python Scripts
  folders and `python -m uv`; no gap found.
- **Port checks:** `port_busy` now detects any TCP listener (`/dev/tcp`, 3 s timeout), not only HTTP ones; ports are
  range-checked (1–65535) at startup.
- **Paths with spaces:** the repository path on this laptop contains a space; all new code quotes paths and passes
  argument arrays (worker env, junction creation).
- `./dev.sh help` prints the whole header (it was cut at line 30).

## 5. Self-test
`./dev.sh selftest` (offline, temp files only; also in CI and in `test_m38_h_infra_devex.py`): 23 checks — IdP env
parsing (CRLF, quotes and `$( )` kept literal, no command executed, runtime wins, BN_ENV=staging/production refused,
7 malformed inputs refused, control characters), `--export` quoting round trip, dispatch-mode parsing, worker
environments (no provider/dev/admin credential; media without DB/audit; core with the app role; root `.env` off),
port check.

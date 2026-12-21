# Mission 37 lane A2: distributed workers (sandbox note, pre-T00)

Status: IMPLEMENTED + TESTED locally, REVIEW_PENDING. Production HOLD · live publishing OFF · paid execution OFF.
Details, scope limits and rollback: `docs/operations/DEPLOYMENT_INTEGRATION_HOME.md` §10.

## Run the API against real workers (local)

```bash
# terminal 1: media worker (clean environment: no DB, no credentials; the role guard refuses them)
cd apps/backend && env -i PATH="$PATH" SYSTEMROOT="$SYSTEMROOT" PYTHONPATH=src BN_ENV=dev BN_CONFIG_FILES=0 \
  BN_TEMPORAL_TARGET=127.0.0.1:7233 BN_TEMPORAL_NAMESPACE=brain-nexus-dev \
  .venv/Scripts/python.exe -m brain_nexus.workflows.worker_main run --role media --health-port 8092 \
  --status-file ../../.run/worker-media.status.json
# terminal 2: core worker. Needs the sandbox DB settings (BN_PG_*, BN_PROTO_APP_PASSWORD, BN_PROTO_AUDIT_HMAC_KEY
# from .local/sandbox.env) and REFUSES provider/publish credentials or POSTGRES_* admin settings in its environment
# (exit 3, names only): give it the sandbox values, not your root .env. Check first with `worker_main check --role core`.
cd apps/backend && PYTHONPATH=src .venv/Scripts/python.exe -m brain_nexus.workflows.worker_main run --role core \
  --health-port 8091 --status-file ../../.run/worker-core.status.json
# API: BN_TEMPORAL_DISPATCH=queue ./dev.sh backend
```

`./dev.sh` does not start the workers; with the default `BN_TEMPORAL_DISPATCH=inprocess` nothing changes for
`./dev.sh up`. Health: `GET :8091/livez|readyz` (200 only while polling), `GET :8091/status` (state, pid, identity,
queue, limits). Stop with Ctrl+C / SIGTERM: in-flight activities drain for `BN_WORKER_GRACEFUL_SHUTDOWN_S`.

## What the tests prove (throwaway Temporal, `./dev.sh test backend`)

- duplicate requests never execute twice (deterministic id + USE_EXISTING + REJECT_DUPLICATE; memo fingerprint → 409);
- the API in `queue` mode runs only on the core worker; worker down → 503 retryable; the retry attaches;
- one workflow crosses both queues; the render runs in the separate media worker process, never on core;
- a hard-killed media worker mid-activity → the activity resumes on a restarted worker after the heartbeat timeout,
  without a second render (idempotent per render key);
- SIGTERM / CTRL_BREAK → draining → the in-flight activity completes → exit 0.

Synthetic only: the rendered clip is a local test artifact (`publish: BLOCKED`), never evidence for a gate.

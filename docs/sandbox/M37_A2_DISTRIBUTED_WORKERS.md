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

Since Mission 45 `./dev.sh up` starts the core and media workers in the default `BN_TEMPORAL_DISPATCH=inprocess` mode too
(`BN_UP_WORKERS=0`: without). Health: `GET :8091/livez|readyz` (200 only while polling), `GET :8091/status` (state, pid, identity,
queue, limits). Stop with Ctrl+C / SIGTERM: in-flight activities drain for `BN_WORKER_GRACEFUL_SHUTDOWN_S`.

## What the tests prove (throwaway Temporal, `./dev.sh test backend`)

- duplicate requests never execute twice (deterministic id + USE_EXISTING + REJECT_DUPLICATE; memo fingerprint → 409);
- the API in `queue` mode runs only on the core worker; worker down → 503 retryable; the retry attaches;
- one workflow crosses both queues; the render runs in the separate media worker process, never on core;
- a hard-killed media worker mid-activity → the activity resumes on a restarted worker after the heartbeat timeout,
  without a second render (idempotent per render key);
- SIGTERM / CTRL_BREAK → draining → the in-flight activity completes → exit 0.

Synthetic only: the rendered clip is a local test artifact (`publish: BLOCKED`), never evidence for a gate.

## Mission 38 lane B update (I-3)

The render pipelines no longer run in the API process in `queue` mode: every heavy media operation (W08/W09 cut, voiceover,
subtitles, static image, carousel, presenter timeline, presenter clip processing, media validation, content package) is a
durable media job (`MediaJobWorkflow` on the core queue → `media_job_execute` on the media queue →
`core_media_job_finalize`), with the job API under `/sandbox/v1/media`. The media worker now also needs
`BN_MEDIA_STORE_DIR` (the shared media volume) and registers `media_job_execute`; the core worker registers
`MediaJobWorkflow` + `core_media_job_finalize`. The proposed `POST /sandbox/v1/media/distributed-renders` was not built:
`POST /sandbox/v1/media/jobs` supersedes it. Details, limits, commands and gaps: `docs/sandbox/M38_MEDIA_WORKERS.md`.

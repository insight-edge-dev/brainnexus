# Mission 38 lane B: dedicated Temporal media workers (sandbox note, pre-T00)

Status: IMPLEMENTED + TESTED locally (AI-run), REVIEW_PENDING. Production HOLD · live publishing OFF · paid execution
OFF. Mock providers only. Nothing here is gate evidence; every output is synthetic and publish BLOCKED. Builds on
`docs/sandbox/M37_A2_DISTRIBUTED_WORKERS.md` (I-2 dispatch, queues, role guard, health, graceful shutdown).

## 1. What moved out of the API process

With `BN_TEMPORAL_DISPATCH=queue` (the staging/production default) every heavy media operation runs as a durable
**media job** on a media worker. The API only submits and monitors.

| Job type | Runs (on the media worker) | Primary output | Default timeout |
|---|---|---|---|
| `video_render` | W09 Shorts / W08 long-form cut (`render_short_from_w09`, `render_longform_from_w08`) | MP4 | 900 s |
| `audio_voiceover` | `prepare_voiceover` (timed placeholder bed + cues; replays the API's gateway answers) | WAV | 300 s |
| `subtitles` | cues → SRT + WebVTT | SRT | 60 s |
| `image_static` | static creative / W10 design slides / cover thumbnail (`mode`) | PNG/JPEG | 120 s |
| `carousel` | W10 carousel slides, contact sheet, sequence manifest, optional slideshow MP4 | manifest | 300 s |
| `presenter_timeline` | long-form/Shorts presenter timeline assembly (`assemble_timeline_local`) | MP4 | 900 s |
| `presenter_clip` | one COMPLETED presenter clip: verify, probe, codec/aspect/bound checks, poster frame, SRT/VTT | report JSON | 300 s |
| `media_validation` | YouTube/voiceover rules + full FFmpeg decode of every frame | report JSON | 300 s |
| `content_package` | `production_package.build_package` over stored assets | package JSON | 60 s |

Timeouts: `BN_MEDIA_JOB_TIMEOUT_<TYPE>_S` (10..7200).

Which callers use it in queue mode:
- the job API (below);
- the existing creative routes, because the pipeline functions dispatch themselves: `/creative/render/static|w10|thumbnail|video|carousel`, `/creative/voiceover/prepare`, `/creative/video/presenter/timeline|orchestrate`;
- the production-run stage-14 render (`scenarios/render_adapter.py` calls the same pipeline functions);
- presenter orchestration (`presenter_timeline.assemble_timeline`).

In `inprocess` mode (the development default) those functions render locally exactly as before. The job API still runs
through Temporal there, using a throwaway in-process core + media worker.

Still in the API process (honest scope):
- `render_thumbnail` (headline only), `render_w06_static`, `compose_thumbnail`, `transcode_delivery` and the stored-asset capability QA routes;
- a voiceover whose gateway answer is a non-synthetic provider voice. That ingest needs the gateway's asset reader. The real path is disabled anyway;
- renders that pass explicit `audio_inputs`;
- mock presenter clip generation. That is the mock provider adapter itself, behind the gateway.

## 2. Topology, queues, activities

```
API ──POST /sandbox/v1/media/jobs──▶ media_jobs row (QUEUED) + MediaJobWorkflow (core queue, id = media-job-<sha>)
core worker   MediaJobWorkflow ─▶ media_job_execute        task_queue = BN_TEMPORAL_MEDIA_QUEUE (default proto-media)
                               ─▶ core_media_job_finalize  core queue (DB row + media_assets registration)
media worker  media_job_execute  (no DB, no credential; shared media volume BN_MEDIA_STORE_DIR)
```

- Workflow `MediaJobWorkflow` and activity `core_media_job_finalize` run on the core role. Activity `media_job_execute` runs on the media role. The A2 registration guard refuses them on the other role.
- Workflow id: `workflow_id_for("media-job", tenant, "<Idempotency-Key>#<attempt>")`, started with USE_EXISTING + REJECT_DUPLICATE. A duplicate submission attaches; it never executes twice.
- Retry policy:
  - initial interval 0.5 s, backoff 1.5, `BN_MEDIA_JOB_MAX_ATTEMPTS` (default 3);
  - `NON_RETRYABLE`: INPUT_INVALID, CANCELLED, TIMELINE_REFUSED, INPUT_ASSET_NOT_FOUND, INPUT_ASSET_CORRUPTED, DISK_QUOTA_EXCEEDED, RENDER_FAILED, RENDERER_UNAVAILABLE, JOB_TIMEOUT, UNKNOWN_JOB_TYPE;
  - retries are safe because outputs commit atomically and a valid commit record is reused.
- Heartbeats every `BN_WORKER_HEARTBEAT_S` carry `{stage, progress, job_id, attempt, activity_attempt, worker}`. The heartbeat timeout is `BN_WORKER_HEARTBEAT_TIMEOUT_S`. The API reads the live progress from Temporal's pending-activity view.

## 3. Durable job record (migration `0025_media_jobs`)

`media_jobs`:
- forced RLS with the tenant predicate;
- UNIQUE (tenant, idempotency key), UNIQUE (tenant, workflow id);
- state machine QUEUED → RUNNING → SUCCEEDED | FAILED | CANCELLED;
- `stage`, `progress_pct`, `attempt` (logical), `activity_attempts`, `worker_identity`;
- `request_sha256` (input hash), `output_sha256` (output hash) and `output_assets`;
- `error_code` / `error_detail`, `cancel_requested_at`;
- `synthetic` and `publish_status=BLOCKED`, both pinned by CHECK.

`media_job_events` is append-only (triggers) and records every transition (actor, cause). RUNNING is recorded when the
API observes the activity STARTED in Temporal. The media worker cannot write the database.

## 4. Job API (`/sandbox/v1/media`; contract regeneration pending, L00)

| Method | Path | Request | Response |
|---|---|---|---|
| POST | `/jobs` | header `Idempotency-Key` (8..255, required); body `{brand_id?, job_type, params, retry=false}` | 202 `MediaJobOut` (queue mode: QUEUED/RUNNING) · 200 (terminal: inprocess mode or replay) · 400 `IDEMPOTENCY_KEY_REQUIRED` · 403 · 404 brand · 409 `IDEMPOTENCY_CONFLICT` / `TIMELINE_<code>` / `VIDEO_JOB_NOT_COMPLETED` · 422 · 503 `MEDIA_WORKER_UNAVAILABLE` (Temporal unreachable; retryable) |
| GET | `/jobs` | `brand_id?, state?, job_type?, limit≤200` | 200 `MediaJobList {items[]}` |
| GET | `/jobs/{job_id}` | `brand_id?` | 200 `MediaJobOut` + `live {workflow_status, activity {state, attempt, worker_identity, stage, progress, last_failure}}` + `events[]` · 404 (incl. another tenant/brand) |
| POST | `/jobs/{job_id}/cancel` | `{brand_id?}` | 200 `MediaJobOut` (CANCELLED once the worker killed FFmpeg; terminal jobs unchanged) · 404 |
| GET | `/workers` | – | 200 `{dispatch, core_queue, media_queue, core_pollers, media_pollers, limits, note}` (`null` = Temporal not reachable, not 0) |

Rules for submissions:
- Submissions need the publisher or brand_editor role.
- A suspended or archived client is refused (`require_client_executable`).
- Parameters are typed per job type (`media/media_jobs.py` `PARAM_MODELS`, `extra=forbid`). A client can never pass server-side inputs such as gateway answers.
- `presenter_timeline` is planned by the API from the RLS-scoped `video_jobs` rows, with the same refusal codes as `/creative/video/presenter/timeline`.
- `presenter_clip` takes a COMPLETED `video_jobs` id.

Queue-mode creative routes:
- They answer 503 `MEDIA_WORKER_UNAVAILABLE` (retryable, `details.job_id`) when no media worker polled the queue in the last 70 s, when none started the job within `BN_MEDIA_JOB_START_WAIT_S` (default 30), or when the job did not finish within its limit.
- The job stays durable, and a retry with the same input attaches to it.
- Bundles carry `checks.media_job` (job id, attempt, worker identity, reused, output hash).

`POST /sandbox/v1/media/distributed-renders` (A2 proposal): **not built**. `POST /jobs` supersedes it. It has the same
id/dedup/queue guarantees for every media operation and adds the record, progress, list and cancel.

## 5. Worker robustness

**Concurrency.** `BN_WORKER_MAX_ACTIVITIES` limits concurrent activities per worker (A2).

**FFmpeg control.** `engine.JobControl` is bound per job:
- every `-threads N` argument is capped at `BN_MEDIA_FFMPEG_THREADS` (default 2);
- every FFmpeg call is bounded by the job deadline;
- FFmpeg starts in its own process group or session;
- cancel kills the whole process tree: `taskkill /T /F` on Windows, `killpg(SIGKILL)` on POSIX.

**Cancellation.** A user cancel, the job timeout (`JOB_TIMEOUT`) or the temp-disk quota (`BN_MEDIA_JOB_DISK_QUOTA_MB`, default 2048, measured under the job's scratch directory) each kill the job's FFmpeg processes. The workflow then finalizes CANCELLED or FAILED. The workflow uses `WAIT_CANCELLATION_COMPLETED`, so CANCELLED is written only after the kill.

**Graceful shutdown.** On SIGTERM, in-flight jobs keep running for `BN_WORKER_GRACEFUL_SHUTDOWN_S`. Past that, the SDK cancels the job; the worker kills FFmpeg and raises a retryable `WORKER_SHUTDOWN`, so Temporal retries the job on another worker.

**Crash recovery.** If a worker is killed, the heartbeat times out and Temporal retries the activity on another worker.
- If the killed attempt had already committed, the retry finds the commit record and returns the same output hash without rendering again. The test proves this.
- If it had not committed, the retry renders again from scratch. Byte-identical output across re-renders is not asserted: x264 output depends on the thread count.

**Partial artifacts.** Outputs are written to a per-job staging store under `BN_MEDIA_SCRATCH_DIR/jobs/<tenant>/<brand>/`.
- After success, every object is copied into the brand store (temp file + fsync + `os.replace`).
- The commit record (`<store>/<tenant>/<brand>/jobs/mj-<job>-a<attempt>.json`) is written last.
- The job's scratch directory is always removed.
- A failed or cancelled job commits nothing.

## 6. Tenant-scoped artifact storage

What the store already did correctly:
- `LocalAssetStore` keys are `<tenant>/<brand>/objects/<sha[:2]>/<sha>`, and scope ids are validated, so no traversal is possible;
- a read in another scope is `AssetNotFound`, even for the same content hash;
- content addressing (sha-based dedup per brand) is unchanged.

Gaps closed in Mission 38:
- Media-job scratch, staging and commit records are tenant/brand prefixed. The A2 `media_render_clip` scratch is keyed only by the render key, which is itself derived from tenant and brand.
- A media job reads inputs only through the scope-checked store, so an asset hash from another tenant fails with `INPUT_ASSET_NOT_FOUND` (tested).
- Job rows are RLS-scoped. Another tenant's job id returns 404 on status and cancel (tested).
- A corrupted output never satisfies a commit record (tested).

Remaining gap: the S3 store backend is not usable by media workers. The role guard refuses any `S3_*`/`AWS_*`
credential, so media workers need the shared local volume (`BN_MEDIA_STORE_DIR`). Object-store access for workers
would need a scoped, non-publishing credential decision (I-3 / D-11).

## 7. No duplicate provider spending

Media jobs never call a provider:
- no gateway is bound on the media worker (`speech_results` replays answers the API's single gateway already returned);
- the role guard refuses every provider or publish credential;
- presenter clips come only from COMPLETED `video_jobs`, which are billable-key idempotent.

A test kills the media worker in the middle of a `presenter_timeline` job and restarts it. The result was 0 extra
`provider_requests` rows, 0 non-synthetic requests, an output hash identical to the killed attempt's commit, and one
assembly in the ledger.

## 8. Operator commands (local, exact)

```bash
# shared volume for API + media worker (outside the repo), scratch per worker
export BN_MEDIA_STORE_DIR="$HOME/.bn-media-store" BN_MEDIA_SCRATCH_DIR="$HOME/.bn-media-scratch"
# check, then run, the media worker (clean environment: no DB, no credential; the role guard refuses them, exit 3)
cd apps/backend && env -i PATH="$PATH" SYSTEMROOT="$SYSTEMROOT" PYTHONPATH=src BN_ENV=dev BN_CONFIG_FILES=0 \
  BN_TEMPORAL_TARGET=127.0.0.1:7233 BN_TEMPORAL_NAMESPACE=brain-nexus-dev \
  BN_MEDIA_STORE_DIR="$BN_MEDIA_STORE_DIR" BN_MEDIA_SCRATCH_DIR="$BN_MEDIA_SCRATCH_DIR" \
  .venv/Scripts/python.exe -m brain_nexus.workflows.worker_main check --role media
#   ... same environment with: run --role media --health-port 8092 --status-file ../../.run/worker-media.status.json
# core worker: the sandbox DB settings (BN_PG_*, BN_PROTO_APP_PASSWORD, BN_PROTO_AUDIT_HMAC_KEY from .local/sandbox.env)
# plus BN_MEDIA_STORE_DIR (for the media_assets registration); never provider/publish credentials or POSTGRES_*.
cd apps/backend && PYTHONPATH=src BN_MEDIA_STORE_DIR="$BN_MEDIA_STORE_DIR" .venv/Scripts/python.exe \
  -m brain_nexus.workflows.worker_main run --role core --health-port 8091 --status-file ../../.run/worker-core.status.json
# API in queue mode (same BN_MEDIA_STORE_DIR):  BN_TEMPORAL_DISPATCH=queue ./dev.sh backend
# observe: GET /sandbox/v1/media/workers ; GET /sandbox/v1/media/jobs?brand_id=... ; worker GET :8092/status
```

`./dev.sh up` stays `inprocess`; since Mission 45 it starts the core and media workers in this mode too (`BN_UP_WORKERS=0`: without).

**Cloudinary store in queue mode (Mission 41 central, operator OP-12, opt-in, development).** `./dev.sh workers start`
(and `BN_TEMPORAL_DISPATCH=queue ./dev.sh up`) give both workers the Cloudinary selection when
`BN_MEDIA_STORE_BACKEND=cloudinary` is set in the shell or the root `.env`, together with the non-secret
`BN_MEDIA_ARTIFACT_STORE_SCOPE`, `BN_MEDIA_CLOUDINARY_CONFIG`, `BN_MEDIA_CLOUDINARY_INDEX_DIR` and (media worker only)
`BN_MEDIA_CLOUDINARY_GRANT_FILE` when they are set. The key pair (`CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`,
`CLOUDINARY_API_SECRET`) reaches **only the media worker**, **only from the shell that runs `./dev.sh`** (dev.sh never
reads a secret from the root `.env`) and **only with `BN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts`** (the worker
guard's exception). The core worker registers outputs from the credential-free index view. The key pair authorizes
nothing: the media worker also needs the database-issued grant, which exists only after the live human activation;
without it every Cloudinary job is refused (fail closed, nothing falls back to another store). `./dev.sh workers start`
warns when the backend is selected without the scoped key pair. `./dev.sh selftest` checks all of this by name only.

```bash
# HUMAN ONLY, after OWNER_VERIFY + PROVIDER_APPROVE + independent BILLING_APPROVE + GO for provider cloudinary
./dev.sh cloudinary readiness --db                                    # offline; names only, no request
./dev.sh cloudinary grant --tenant <tenant> --write-tickets <N>        # database-issued grant for the media worker
export BN_MEDIA_STORE_BACKEND=cloudinary BN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts
read -rs CLOUDINARY_CLOUD_NAME; read -rs CLOUDINARY_API_KEY; read -rs CLOUDINARY_API_SECRET   # typed, never echoed
export CLOUDINARY_CLOUD_NAME CLOUDINARY_API_KEY CLOUDINARY_API_SECRET
./dev.sh stop && BN_TEMPORAL_DISPATCH=queue ./dev.sh up
```

Not live-validated: no Cloudinary activation record exists, so this path was exercised only by the selftest, the worker
role guard (`./dev.sh workers check all` with placeholder values) and the lane B tests (fake transport).

## 9. Failure modes

| Situation | Behaviour |
|---|---|
| no core/media worker (queue) | job API: 202 QUEUED, stays durable; creative routes: 503 `MEDIA_WORKER_UNAVAILABLE` (retryable, attaches on retry) |
| Temporal unreachable | job API 503 (row stays QUEUED; retry with same key re-attaches) |
| media worker killed | heartbeat timeout → retry elsewhere (≤ `BN_MEDIA_JOB_MAX_ATTEMPTS`); committed output reused |
| bad input / refusal | FAILED with the explicit code (`TIMELINE_*` details kept), never retried |
| timeout / disk quota | FFmpeg killed, FAILED `JOB_TIMEOUT` / `DISK_QUOTA_EXCEEDED`, nothing committed |
| cancel | FFmpeg tree killed, CANCELLED, nothing committed; QUEUED job with no core worker keeps `cancel_requested_at` until a core worker processes the cancel |
| worker SIGTERM | finish within the grace period, else hand back (`WORKER_SHUTDOWN`, retried elsewhere) |
| `BN_MEDIA_STORE_DIR` unset | worker: retryable `MEDIA_STORE_NOT_CONFIGURED`; API hook: 503 |

## 10. Remaining gaps

- **Contract.** The 5 routes are not in `packages/contracts/openapi.json`. Regenerating it and the frontend `generated.ts` is central (L00). The contract check will report drift until then.
- **No frontend surface yet.** Lane D owns the frontend.
- **RUNNING is updated lazily.** The row moves to RUNNING when the API reads the status, not at the moment the activity starts. The live progress comes from Temporal, but if nobody polls, the row stays QUEUED until finalize.
- **Progress is stage-level only** (10 rendering / 95 committing / 100). FFmpeg `-progress` parsing is not implemented.
- **Re-renders are not byte-identical.** After a crash before commit, the re-render is not guaranteed to reproduce the same bytes, because x264 output depends on the thread count.
- **Some operations still run in the API process.** They are listed in §1.
- **S3 backend** for workers is not supported (§6).
- **Cloudinary in queue mode** (Mission 41): the dev.sh plumbing is done and opt-in (§8). It is not live-validated, because no activation record exists.
- **Two-host deployment is not exercised.** Only one host was used locally, with the API, core worker and media worker sharing one filesystem.
- **Container image.** No container image for the media role was built in this lane.
- **Media pipelines not run end to end in staging or production.** Every validation is AI-run in the sandbox.
- **Independent human review** is pending.

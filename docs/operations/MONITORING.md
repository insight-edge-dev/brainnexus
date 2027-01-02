# Monitoring: metrics, alerts, worker logs, Temporal mTLS (Mission 39 lane I)

Status: **PREPARED, NOT DEPLOYED** (sandbox, pre-T00). Production HOLD. Thresholds are PROPOSED starting points.
Nothing here is gate evidence. Related: `docs/operations/DEPLOYMENT.md`, `docs/operations/VPS_DEPLOYMENT_PLAN.md` §8.3,
`infra/deploy/monitoring/`.

## 1. Endpoints

| Process | Endpoint | Protection | Source |
|---|---|---|---|
| Backend API | `GET /metrics` on :8000 | In staging/production it is off by default. When on, `BN_METRICS_TOKEN` (32+ characters) is required as `Authorization: Bearer …` (constant-time compare, 401 otherwise). In development it is on and needs no token. It is not in the OpenAPI contract. | `infra/app_metrics.py`, `config/observability.py` |
| Workers (core, media) | `GET /metrics` on the health port :8091 | Unauthenticated. It sits only on the internal `temporal-rpc` network (no published port) and carries no tenant data. | `workflows/worker_main.py` |
| Watchdog (T22) | `GET /metrics` on the status port :8090 | Same as its status page: internal network, no tenant data. | `analytics/watchdog/__main__.py`, `expo.py` |

The exposition is Prometheus text format 0.0.4, produced with the standard library only (no new dependency).

**Cardinality rule.** Allowed labels: `role`, `queue`, `kind`, `provider`, `state`, `method`, `route`, `status_class`, `result`, `metric`, `reason`, `service`, `version`.
- Tenant, brand, actor, correlation, job and request ids are refused as labels (`infra/metrics.FORBIDDEN_LABELS`).
- Routes are the template (`/v1/brands/{brand_id}`), never the raw path. Unmatched requests become `route="unmatched"`.
- A metric family is capped at 200 series. Series dropped beyond the cap are counted in `bn_metrics_series_dropped_total`.

**Not reported is never zero.** When a value cannot be read, its series is ABSENT and
`bn_metric_unavailable{metric,reason} 1` is emitted instead. Causes: the database is down, Temporal is unreachable, the server does not report backlog stats, the gateway has not started, or the collector is disabled. Dashboards must show "not reported", never 0.

## 2. Metric catalogue

| Metric | Type | Labels | Meaning |
|---|---|---|---|
| `bn_http_requests_total` | counter | method, route, status_class | API requests |
| `bn_http_request_duration_seconds` | histogram | method, route | API latency |
| `bn_build_info`, `bn_process_start_time_seconds` | gauge | version | build identity, process start |
| `bn_temporal_task_queue_backlog` | gauge | queue, kind | Approximate backlog from `DescribeTaskQueue` with `report_stats`, for `proto-core`, `proto-core-scheduler` and `proto-media`. Absent when not reported. |
| `bn_temporal_task_queue_pollers` | gauge | queue, kind | pollers seen by the server |
| `bn_temporal_task_queue_stats_reported` | gauge | queue, kind | 1 = the server reported stats, 0 = it did not (backlog unknown) |
| `bn_provider_circuit_state` / `bn_provider_circuit_open` | gauge | provider, state | Gateway circuit breaker per provider. Absent until the gateway is built (`gateway_not_started`). |
| `bn_media_jobs` | gauge | state | Media jobs per state, summed across clients (see §5), cached (`BN_METRICS_CACHE_S`, default 30 s) |
| `bn_worker_up` | gauge | role, queue | 1 while the worker polls the queue |
| `bn_worker_state` | gauge | role, state | lifecycle state (`starting`, `polling`, `draining`, `stopped`) |
| `bn_worker_activities_in_flight` / `bn_worker_activity_slots` | gauge | role, queue | slots in use / configured |
| `bn_worker_activities_total` | counter | role, queue, result | finished activities (ok / error) |
| `bn_worker_start_time_seconds` | gauge | role | process start |
| `bn_watchdog_up`, `bn_watchdog_last_tick_timestamp_seconds` | gauge | — | Watchdog alive; time of the last completed tick (absent before the first tick) |
| `bn_watchdog_open_incidents`, `bn_watchdog_active_freezes` | gauge | — | watchdog incident/freeze counts |
| `bn_watchdog_challenge_timestamp_seconds`, `bn_watchdog_challenge_passed` | gauge | — | Weekly challenge: the watchdog is given a decoy service that is really stopped and must notice it. Time and result of the last one (absent before the first); by hand: `./dev.sh watchdog challenge` |
| `bn_watchdog_alerts_enabled`, `bn_watchdog_alerts_reach_somebody` | gauge | — | Messages of the watchdog to people: switched on; a person of the first step is set up |
| `bn_watchdog_alert_delivered` | gauge | receiver | 1 when the newest message to this receiver arrived. Absent before the first message |
| `bn_watchdog_service_state` | gauge | service, state | OK / AWAITING_FIRST / ABSENT_INITIAL / STALE per registered service |
| `bn_metric_unavailable` | gauge | metric, reason | see §1 |

Settings (documented in `docs/operations/CONFIGURATION.md`):
- `BN_METRICS_ENABLED`
- `BN_METRICS_TOKEN`
- `BN_METRICS_QUEUE_DEPTH` (DescribeTaskQueue on or off)
- `BN_METRICS_MEDIA_JOBS`
- `BN_METRICS_CACHE_S` (5–600)

## 3. Collection and alerts

- **Scraping.** The `metrics-agent` profile of `infra/deploy/monitoring/compose.monitoring.yml` scrapes the endpoints. It is a second Alloy instance on the application host, configured by `metrics.alloy.example`.
  - It reaches `backend:8000`, `watchdog:8090` and `worker-*:8091` by service name.
  - It reads the bearer token from a file (`BN_METRICS_TOKEN_FILE`).
  - It remote-writes to Prometheus. Prometheus runs with `--web.enable-remote-write-receiver` and keeps its loopback-only port.
  - The agent publishes no port.
  - **Separate monitoring server (production SV02).** The remote-write endpoint must first be reachable over the mesh. That needs a reviewed change, which is NOT templated here.
- **Alert rules.** `alert-rules.yml.example`, group `brain-nexus-m39-metrics`:

| Alert | Condition | Severity |
|---|---|---|
| BrainNexusWorkerMetricsDown | scrape down or `bn_worker_up == 0` for 3 min | P0 |
| BrainNexusTaskQueueBacklog | backlog > 50 for 10 min | P1 |
| BrainNexusTaskQueueStatsNotReported | stats not reported for 1 h | P2 |
| BrainNexusProviderCircuitOpen | circuit open for 5 min | P1 |
| BrainNexusMediaJobFailures | more than 3 FAILED in 30 min | P1 |
| BrainNexusWatchdogSilent | no tick for > 120 s, or the metric is absent | P1 |
| BrainNexusMetricNotReported | any `bn_metric_unavailable` for 30 min | P3 |

- **Alert delivery.** Two ways exist and both are off as shipped. Alertmanager has a null receiver until a person changes its example file.
  The application itself sends the Guardian's alerts to a receiver (section 9).

## 4. Worker logs

- `worker_main run` calls `config/logs.configure_logging(env, service="worker-<role>")`.
- The output is one JSON object per line (`BN_LOG_FORMAT=json`; this is the default when deployed), with the existing secret redaction.
- State changes are logged as `event=worker_state`. A refused start logs `event=worker_refused` before it exits 3.
- Alloy ships these lines to Loki with only `level` and `event` as labels.

## 5. Security notes

- The backend `/metrics` collector for media jobs needs the list of clients. It gets it through the reviewed SECURITY DEFINER directory function `platform_client_ids` (migration 0029), under a platform claim. It then counts each client's jobs under that client's own forced-RLS claim.
- Only the per-state sums leave the process. No client id is emitted.
- If there are more than 5000 clients, the collector reports `too_many_clients` instead of scanning them.
- In staging/production the endpoint is off unless enabled with a token. `./dev.sh config check` refuses "enabled without a token" when deployed.
- Worker and watchdog metrics are unauthenticated by design: they are internal-network only. Topology rule P1 (no published ports) still applies.

## 6. Temporal mTLS: settings and manual verification

**Settings.** `config/temporal_tls.py`. All three files are given together, or none:
- `BN_TEMPORAL_TLS_CA_FILE`
- `BN_TEMPORAL_TLS_CERT_FILE`
- `BN_TEMPORAL_TLS_KEY_FILE`
- optional `BN_TEMPORAL_TLS_SERVER_NAME`

**Who uses them.** The same loader serves both Temporal clients:
- the workers (`worker_main`);
- the API-side client (`workflows.worker.connect()`).

**Fail closed.** These cases are refused:
- production without TLS;
- a partial set of files;
- `SERVER_NAME` set without the files;
- `vault:` references (no vault client exists);
- a non-DNS server name;
- in staging/production, files that are missing, empty, not PEM, or a key that is group/world-readable (POSIX).

**Where the refusals happen.**
- The backend refuses at `create_app` in staging/production.
- Workers refuse with exit 3.
- `./dev.sh config check` reports the refusal.

**Templates.** `infra/deploy/topology/compose.workers-mtls.yml` gives the backend, worker-core and worker-media each their own client identity directory (`BN_BACKEND_TLS_DIR`, `BN_WORKER_CORE_TLS_DIR`, `BN_WORKER_MEDIA_TLS_DIR`). Topology rule **P10** refuses a production application host where any of the three lacks the settings.

**Automated test.** `test_m39i_tls_metrics.py` uses a throwaway CA and a local TLS listener that requires a client certificate. It proves that the SDK:
- presents the configured identity (peer CN);
- refuses a server signed by another CA;
- cannot connect without a client certificate, or with a rogue one.

The dev Temporal image has no TLS frontend, so a full server round trip is **manual**.

**Manual procedure.** Run it on a disposable machine only, never against a shared cluster.

1. Make a private CA and certificates with a 1-day validity. Use any tool, for example `openssl`.
   - `ca.crt` / `ca.key`;
   - a server certificate for SAN `temporal.mesh.invalid` (`server.crt` / `server.key`);
   - one client certificate per identity: `backend`, `worker-core`, `worker-media`.
   - Key files must have mode 0600.
2. Start a disposable Temporal server with frontend mTLS (`tls.frontend.server` with `requireClientAuth: true` and the CA as `clientCAFiles`). The server image and its configuration are the T13 decision; use the candidate image pinned by digest.
3. Export the three `BN_TEMPORAL_TLS_*` files for one identity and set `BN_TEMPORAL_TLS_SERVER_NAME=temporal.mesh.invalid` and `BN_TEMPORAL_TARGET=<host>:7233`. Run `python -m brain_nexus.workflows.worker_main check --role core` first. It validates the configuration only: expect `"allowed": true`. Then run `... run --role core`. Expect `GET :8091/readyz` to return 200 (state `polling`) and `bn_worker_up 1` on `:8091/metrics`. Stop the worker with SIGTERM.
4. **Negative checks.**
   - Unset the cert/key: the server must reject the handshake.
   - Use a client certificate from another CA: rejected.
   - Use `BN_TEMPORAL_TLS_SERVER_NAME=wrong.invalid`: the client refuses.
   - Use `BN_ENV=production` without the files: worker exit 3 (`worker_refused`).
5. Start the API with the backend identity in staging mode against that server. `/readyz` must reach Temporal.
6. Record the results as a human-run receipt (`synthetic: false` only for a real run, with a named operator). Destroy the CA key afterwards.

## 7. Debugging the shell-less backend image (distroless runtime, Mission 39 lane I)

The backend image has no shell, no package manager and no coreutils, so `docker exec … sh` fails by design. Use these instead.

1. **Python is the tool.** For example, `docker exec <container> python -c "import os; print(os.getuid())"`. You can also run the application's own CLIs:
   - `python -m brain_nexus.workflows.worker_main check --role media`
   - `python -m brain_nexus.analytics.watchdog status …`
   - `python scripts/deploy_db.py status`
2. **Files.** Copy them out with `docker cp <container>:/path ./local-copy`. Nothing needs to be installed in the container.
3. **Debug sidecar.** Only with the incident lead's approval, and only for a bounded time. It shares the namespaces of the target container without changing it:
   `docker run --rm -it --pid container:<c> --network container:<c> --cap-drop ALL --read-only <digest-pinned debug image> sh`.
   - The sidecar sees the processes and the network of the target. It does **not** get the target's env files: never mount the secrets files into it.
   - Record the session in the incident log.
4. **Rollback image.** `docs/operations/evaluations/backend-slim-trixie.Dockerfile` (Debian slim, with a shell) builds the previous image. It is a rollback and diagnosis path only. Its Trivy baseline is higher (51 HIGH vs 10).

## 8. How long events are kept (Mission 45, T05 and PLAN-06)

Nothing is set: the events of finished work are kept without end. A platform administrator records a number of days on *Guardian, Server
and workers* and names who decided it. A first or a shorter duration counts after seven days and can be taken back until then; a longer
one or "without end" counts at once. The checks of the core worker then remove once a day, in small parts, the technical trail of work
that ended before the limit (`event_keeping_clear`, migration 0119): which step was taken, started, handed over and ended, and the states
of picture, sound and film jobs. A held run
that nobody ended or decided about is not finished, and neither are the parts of a production that still waits (migration 0122).
What always stays: the run with its results, decisions, routing, approvals, costs, orders to providers
and the audit trail, which also gets a line with the counts. A client with a legal hold or an incident that is not closed loses nothing; an incident
of the whole platform, of a channel or of a provider counts for every client. The pages of an old run show its
results, but no longer when each step was taken. What was removed can come back only from a backup.

## 9. What the Guardian watches and whom it tells (Mission 48, B-21, proposed)

The core worker runs all checks every five minutes. A value that was not reported is "not known"; it never counts as good and never closes an alert.

| What | Measured from | Warning | Needs action now |
|---|---|---|---|
| Worker heartbeat | pollers of each queue in Temporal | | no live poller. `generation`, `publisher` and `research` count only while they are switched on |
| Queue age | age of the oldest order in each queue (Temporal) | 15 minutes | 60 minutes |
| Runs without progress | the newest movement of each run that counts as running | 90 minutes (one step may take an hour) | 4 hours: its time is over |
| Failed jobs | runs and posts that failed for good in the last day | 3 runs and more than a quarter; any post | 5 runs and more than half |
| Provider health, budget use | providers' answers, balances, spending limits | as on the page *Providers and money* | |
| Collection freshness | time each approved source was last read | later than three intervals, or three failures in a row | |
| Backup age | record of the backup script | as on the page *Backups* | |
| What ends soon | every record with an end (*What ends soon*) | 14 and 7 days before, each once | 3 days and 1 day before and when it has ended, each once |

While collection is switched off the page says so and nothing warns.

**Who is told.** A receiver of the first step gets an alert at once and once for each later notice. A receiver of the second step gets it only when
nobody has said "I have seen it" within its minutes (5 to 1440). Only a person can say that; a session of an AI or a service is refused.
A message has five attempts. After two messages in a row that did not arrive, the alert "Alerts do not reach ..." opens and the page shows the
code of the last attempt; it closes when a message arrives again. The page also says when sending is on and nobody is there to send to.

**To switch it on** a person puts the values behind the names into the server's form (`BN_ALERT_DELIVERY_ENABLED=1`, `BN_ALERT_SENDER` and
`BN_ALERT_CHAT`, or `BN_ALERT_WEBHOOK`; `..._SECOND` for the second person) and runs `install.example.sh switch` with that form. Then on *Guardian,
Alert receivers*: add the receiver, send a test, switch it on; the same for the second step.

### The watchdog tells people by itself

The watchdog is a program of its own and may run on another computer. It tells people of an outage also when the application and its
database are gone. It shares no code and no database with them. Off as shipped.

- **Settings.** `BN_ALERT_DELIVERY_ENABLED=1`, and the values `BN_ALERT_SENDER` with `BN_ALERT_CHAT`, or `BN_ALERT_WEBHOOK`, in its own environment.
  `BN_ALERT_CHAT_SECOND` and `BN_ALERT_WEBHOOK_SECOND` are the second person. The configuration (`infra/watchdog/deploy.json`) holds the names only; a
  value in it is refused at the start.
- **On the server of the application** the one command `install.example.sh switch` gives them to the watchdog too (`compose.guardian-egress.yml`).
- **On a computer of its own:** fill `watchdog-alerts.env` (template in `infra/deploy/secrets/`), set `BN_ALERT_DELIVERY_ENABLED=1` in `watchdog-host.env`, start it
  again. Its firewall must let it reach `api.telegram.org`, or the host of the webhook, on port 443. Use another bot than the application.
- **Test:** `python -m brain_nexus.analytics.watchdog test-alert --config ... --state ...` in its container. It ends with 1 unless the first person got the message.
- **Who hears what.** The first person hears of an incident at once and of each further step. The second person hears of it when nobody answered within
  the time of the service (`ack_timeout_s`). `watchdog ack` ends that. The weekly challenge sends nothing to people.
- **When it does not arrive:** five attempts with growing pauses in about eight minutes. Each is recorded without the address. After two in a row, or
  when nobody is set up, the application shows "Messages of the watchdog do not arrive" (only where it can read the watchdog's journal).
- **Limits of a message:** HTTPS on port 443 to a public IPv4 address, no redirect, no proxy, ten seconds in all.

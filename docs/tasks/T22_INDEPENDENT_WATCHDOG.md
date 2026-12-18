# T22 · Independent watchdog and incident fanout — task pack

Source: `executionTasks[T22]` in `TEAM_REQUIREMENTS_TREE_RC3.json` (identical in `executionV501.json`) and `### T22` in `TEAM_REQUIREMENTS_TREE_RC3.md`. Quoted text is official; everything else is the H0 proposal.

| Field | Value |
|---|---|
| Status | **NOT_STARTED** — gated by T00 (signed H0) + T02 merged |
| Lane / owner role | **L01** (Guardian) · **A47 Reliability & Recovery Agent** · P0 · MISSION_72 |
| Predecessors | **T00, T02** |
| Dependents | T47 |
| Query leaf | QA501-Q09-04 `WATCHDOG_INCIDENT` (accountable lane **L06**, implementing L01, verifier L06) |
| Inherited tests (4) | V4TEST03, CA44-V4C03, V4TEST28, CA44-V4C28 |
| Tickets (2) | BUILD-V4C03 (this task), BUILD-V4C28 (Mission 72 gate, also needs T19–T37, T42, T47, T49) |
| UI criteria | 32, 34, 37, 38 |
| Developer track | **Dev 2 (guardian + frontend)** — L01 T20–T28 proposal, UNSIGNED |
| Named owner / independent reviewer | PENDING / PENDING · Estimate PENDING |

**Deliverable (official):** "Provision independent watchdog at H2; register expected service, cadence and start time before startup; alert on absent initial heartbeat or stale heartbeat; prove independent notification receipt. Register and prepare H2–8, install and verify H8–18."

**Acceptance (official):** "Total primary outage still detected by independent watchdog; missed ack escalates; duplicate incident suppressed." + QA501-Q09-04 expected "Daily anomaly/time heartbeat, weekly challenge; opening incident freezes affected scope and pending approvals; owner, severity, ETA." Procedure: "Trigger incident/watchdog missing heartbeat, prove scope block plus independent recovery/human reset; no fabricated scheduler pass." Fallback: "Hold affected lane or authorized fallback; alert assigned owner".

## Design (PROVISIONAL-DEV ADRs + proposal)
- **Independence**: separate process/container with its own state store and no import of the primary DB, Temporal client or API; in staging on a different host/failure domain (T13). Needs an ADR-0001 amendment (ADR-0001 lists only api, workers, web processes) — **PENDING L00**.
- Registry of expected services (`service_id`, cadence, start_time, grace) written **before** the service starts; absent-initial and stale heartbeat both open incidents.
- Incident: owner, severity, ETA, scope; idempotent by (service_id, scope, window) → duplicates suppressed; un-acked incident escalates on timer.
- Freeze: incident publishes a scope freeze record consumed by the publish gateway/approvals; reset only by named human (deterministic code, never LLM).
- Notification fan-out behind an interface with **mock sinks only**; real automated channels HELD (`COMMUNICATION_STATUS.md`) → "prove independent notification receipt" stays HELD.

## Files / modules
`src/brain_nexus/analytics/watchdog/{registry,heartbeat,detector,incident,escalation,freeze,notify}.py`, `src/brain_nexus/analytics/watchdog/__main__.py` (standalone entrypoint), `infra/compose/` service entry (dev only), `tests/{unit,integration}/test_watchdog_*.py`.

## Required tests
No initial heartbeat → incident · stale heartbeat → incident · primary api+workers+DB all stopped → watchdog still detects · missed ack → escalation · duplicate incident suppressed · open incident freezes scope + pending approvals; publish intent in frozen scope denied (**must-test: disabled platforms cannot publish / unapproved production action denied**) · reset requires named human · mock sinks only; any real sink config → refuse · synthetic incident receipts rejected as gate evidence.

## Evidence
`docs/evidence/T22/`: registry dump, outage-drill log with UTC, incident/escalation records, test argv/output, reviewer. Real notification receipt + H8–18 install: HELD.

## Rollback
Stop and remove the watchdog service; it writes no primary data. Revert merge.

## Parallelism / conflicts
Runs in parallel with Dev 1's **T03/T04** (no shared modules). Freeze consumer wiring touches `publishing/` later — coordinate with the owner of the publish gateway (PENDING). Prototypes on `proto/backend-foundation` are not evidence (ADR-0021).

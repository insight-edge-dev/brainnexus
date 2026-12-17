# Rollback & Recovery Assessment (H0)

## Bible requirements (summary)
- T11 failure recovery, T24 backup/disaster recovery/security incidents, T22 independent watchdog and incident fanout, T23 provider failover; T05 restore verification; T13 load + restore drill; T19/T47 require actual backup restoration evidence before canary.
- Incident freeze and manual takeover on one boundary (H8–36); stale-callback / reservation / receipt-expiry defects were the RC4 corrections (reference scope).

## Current state
| Item | State |
|---|---|
| Application to roll back | None exists yet |
| H0 artifacts rollback | Plain files in a local Git repo; revert by commit |
| Frozen reference | Immutable; re-extract from ZIP (digest-verified) at any time |
| Reference candidate | Disposable; recreate with `prepare_candidate_rc4.py` into a new absent dir |
| Database backups / restore drill | NOT STARTED (needs T05 + Docker) |
| Staging rollback | HELD (no staging, B-06) |

## Rules adopted for implementation
- Every task PR states rollback steps; migrations are reversible (Alembic downgrade tested in CI).
- Temporal workflows idempotent; outbox + idempotency keys prevent duplicate publish on retry.
- Real-provider flags default OFF; disabling a route is the first rollback lever.
- Restore drill evidence required before T19 is marked anything but HELD.

"""T22 independent watchdog — FOUNDATION PROTOTYPE (sandbox, pre-T00; task status stays NOT_STARTED).

Monitoring and detection only. It never restarts, repairs or reconfigures anything.

Independence (T22 pack, ADR-0024): this package imports only the Python standard library. It does not
import the primary database layer, the Temporal client, FastAPI or SQLAlchemy, and it keeps its own
state in a separate SQLite file. That way a total outage of the primary stack (API, workers, PostgreSQL)
does not take the watchdog with it.

Pieces: ``registry`` (expected services, registered before startup) · ``heartbeat`` (records and
loopback probes) · ``detector`` (absent-initial / stale) · ``incident`` (dedup, ack, human reset) ·
``escalation`` (missed ack) · ``freeze`` (scope freeze record + deterministic check) · ``notify``
(a mock sink, and since Mission 48 Telegram and a webhook, off as shipped) · ``store`` (own SQLite state, append-only
journal).
"""

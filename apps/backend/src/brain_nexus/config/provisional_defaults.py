"""PROVISIONAL sandbox engineering defaults (owner direction 2026-12-19 batch 5, provisional).

Every value here is a sandbox engineering default, not an approved product policy. Each one is PROVISIONAL until
the owner confirms or replaces it (see ``docs/sandbox/API_INTEGRATION_READINESS.md`` and the latest checkpoint);
authoritative RC4 requirements win over anything here. Code reads the constant from this module instead of
repeating a literal, so a later owner decision changes one place.

Groups:

* W03 live signal monitoring (batch 4 lane E values, adopted by the owner direction): minimum audience cohort,
  minimum baseline periods, response windows (SLA hours), two independent sources with provenance for a verified
  signal.
* Source revocation: revoked source records are quarantined and excluded, never destroyed.
* W24 recovery: a resume HOLDS unless the independent watchdog state is readable, current and healthy.
* Approvals: a rejected approval is final (a resubmission creates a new approval); a rejected recovery decision
  keeps its history and reassessment needs an explicit new attempt (a claim is never released silently).
* Offline fixtures: always synthetic.
* W27/W28 Guardian thresholds (batch 5 lane E choices, PROVISIONAL pending the owner): billing balance staleness,
  low-runway alert, renewal notice window, endpoint/capacity observation age.
"""

from __future__ import annotations

PROVISIONAL = True
SOURCE = "owner direction 2026-12-19 batch 5, provisional"

# ---- W03 / W02 research ------------------------------------------------------------------------------------
W03_MIN_COHORT = 50  # an aggregate audience cohort below this size could identify people: rejected
MIN_BASELINE_PERIODS = 3  # fewer usable periods -> INSUFFICIENT_HISTORY (values null, never estimated)
RESPONSE_WINDOW_HOURS = {"high": 24, "medium": 72, "low": 168}  # queued opportunity SLA by urgency
VERIFIED_SIGNAL_MIN_SOURCES = 2  # independent authorized sources, each with an evidence reference (provenance)

# ---- source revocation -------------------------------------------------------------------------------------
REVOKED_SOURCE_POLICY = "QUARANTINE_EXCLUDE"  # quarantined and excluded from use; never destroyed (no purge)

# ---- W24 recovery ------------------------------------------------------------------------------------------
# A resume (or a "resume allowed" assessment) is refused unless the watchdog state is one of these.
RECOVERY_RESUME_WATCHDOG_OK = frozenset({"OK"})
RECOVERY_RESUME_WATCHDOG_HOLD = frozenset({"MISSING", "STALE", "INVALID"})

# ---- approvals ---------------------------------------------------------------------------------------------
REJECTED_APPROVAL_FINAL = True  # resubmission creates a new approval, never re-decides the old one
REJECTED_RECOVERY_KEEPS_HISTORY = True  # reassessment only through an explicit new attempt

# ---- fixtures ----------------------------------------------------------------------------------------------
OFFLINE_FIXTURES_SYNTHETIC = True

# ---- W27 / W28 Guardian (batch 5 lane E, PROVISIONAL) ------------------------------------------------------
BILLING_BALANCE_MAX_AGE_HOURS = 24  # an older balance observation is STALE (never green)
LOW_RUNWAY_DAYS = 7  # runway below this many days raises a LOW_RUNWAY alert
RENEWAL_NOTICE_DAYS = 30  # an asset expiring within this window carries a persistent renewal notice
OBSERVATION_MAX_AGE_HOURS = 24  # endpoint (TLS/DNS/HTTP) observation older than this is STALE (UNKNOWN)
PROVIDER_OUTAGE_EVENTS = 2  # this many server/timeout/circuit events for one provider = an outage for its lanes

__all__ = [n for n in dir() if n.isupper()]

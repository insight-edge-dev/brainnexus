"""Brand-scoped consent, destination-verification and platform link-rule registries (Batch 7 lane E, sandbox).

Deny by default: an entry counts only when a human internal author RECORDED it, a *different* human approver
APPROVED it, it is not synthetic and no later entry for the same subject (a REVOKE or a newer RECORD) supersedes it.
"""

"""Compact per-step trace for the workflow summaries (W07/W21/W22/W23 consoles; PROTOTYPE, sandbox).

Each planned step with its role, capability and the status it reached; a planned step that never ran (the run
stopped earlier) is ``NOT_RUN``. No step output is copied: the summaries carry the reviewed fields only.
"""

from __future__ import annotations

from typing import Any


def execution_steps(view: dict[str, Any]) -> list[dict[str, Any]]:
    ran = {s.get("step_id"): s for s in view.get("steps") or []}
    planned = (view.get("plan") or {}).get("steps") or []
    out: list[dict[str, Any]] = []
    for p in planned or list(ran.values()):
        s = ran.get(p.get("step_id")) or {}
        out.append({"step_id": str(p.get("step_id") or ""), "role_id": str(p.get("role_id") or ""),
                    "capability_id": str(p.get("capability_id") or ""),
                    "status": str(s.get("status") or "NOT_RUN"), "attempt": s.get("attempt")})
    return out


def vote_counts(votes: Any) -> list[dict[str, Any]]:
    """W07 final-position preferences as ``[{option_id, votes}]`` (also for rows stored before the list form,
    when the matrix kept a map keyed by option ID: option IDs are never wire keys)."""
    if isinstance(votes, dict):
        items = sorted(((str(k), int(n)) for k, n in votes.items()), key=lambda kv: (-kv[1], kv[0]))
        return [{"option_id": k, "votes": n} for k, n in items]
    return [{"option_id": str(v["option_id"]), "votes": int(v["votes"])} for v in votes or []]


__all__ = ["execution_steps", "vote_counts"]

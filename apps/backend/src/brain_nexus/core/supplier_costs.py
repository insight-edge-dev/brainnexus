"""Mission 45: a stored record without what a supplier takes, for somebody signed in for a client.

``core.clients.sees_supplier_costs`` says who may see it. A record of a run holds such amounts in many places and also in its own sentences, so
they are taken out by the name of the field, wherever it stands. The limit a person confirmed for the piece (``run_ceiling_microcredits``,
``max_microcredits``) stays: that is the one sum they decide about.
"""

from __future__ import annotations

import re
from typing import Any

AMOUNTS = frozenset({
    "actual_cost_microcredits", "cost_microcredits", "cost_bound_microcredits", "real_spent_microcredits", "spent_microcredits", "spent_elsewhere_microcredits",
    "estimated_upper_bound_microcredits", "requested_microcredits", "reserved_microcredits", "per_clip_max_microcredits", "per_video_microcredits", "usd_per_video_bound",
    "rate_source", "cost_note", "cost_estimate_microcredits", "real_reserved_or_consumed"})
_IN_WORDS = re.compile(r"\b\d[\d,_ ]* ?micro(?:credits|_usd)\b")


def without_amounts(x: Any) -> Any:
    """The same record; every amount of a supplier in it is ``None``, and "an amount" where a sentence of the server names one."""
    if isinstance(x, dict):
        return {k: None if k in AMOUNTS else without_amounts(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [without_amounts(v) for v in x]
    return _IN_WORDS.sub("an amount", x) if isinstance(x, str) and "micro" in x else x


__all__ = ["AMOUNTS", "without_amounts"]

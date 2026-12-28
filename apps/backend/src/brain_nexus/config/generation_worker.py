"""The one program that may hold the real switch and the provider keys on a server (Mission 45, PROPOSED ADR-0076 and ADR-0078).

Whether anything may be ordered is not decided here: the database asks for the approval of two people, the client's budget and the confirmed amount
at each order (``core.generation_activation``, ``connectors.client_spend``). This only keeps every other program without the switch: on production
the API, the migration and the other workers refuse to start with it.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

WORKER_ENV = "BN_GENERATION_WORKER_ENABLED"
_worker = False


def this_is_the_worker() -> None:
    """Called once by ``workflows.worker_main`` for the generation role, after its role guard."""
    global _worker
    _worker = True


def real_allowed(environ: Mapping[str, str] | None = None) -> bool:
    """May ``BN_PROVIDER_REAL_ENABLED=1`` stand in the settings of THIS program on production?"""
    env = os.environ if environ is None else environ
    return _worker and (env.get(WORKER_ENV) or "").strip() == "1"


__all__ = ["WORKER_ENV", "real_allowed", "this_is_the_worker"]

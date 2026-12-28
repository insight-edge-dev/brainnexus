"""What the recorded checks of one exact release prove, for every other part of the platform (Mission 47, PROPOSED ADR-0082). Read only.

The answers come from the authenticated description of the release (``core.release_provenance``) that the program on the server brought: nobody types or
copies them. The release that is installed is brought too, so its evidence is there from the first day.

    with db.scoped(operator_tenant()) as conn:
        found = release_evidence(conn, commit)      # [] = nothing is proven for this commit
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import release_gate as G
from brain_nexus.core import release_provenance as P
from brain_nexus.core.clients import operator_tenant


@dataclass(frozen=True)
class Evidence:
    item: str            # the id of a fixed check (``release_gate.CHECKS``)
    title: str
    result: str          # success, failure or missing
    reference: str       # the run of GitHub that signed it, and the jobs behind this result
    digest: str          # SHA-256 of the signed description
    simulated: bool      # True: signed by the authority of a rehearsal, no evidence for a real decision
    at: datetime         # when it was signed


def release_evidence(conn: Connection, commit: str, trust: Mapping[str, Any] | None = None) -> list[Evidence]:
    """Every fixed check of exactly this commit, from its newest description whose proof is right (checked again now). Ask inside a transaction of the
    platform's own organization."""
    for c in conn.execute(text("SELECT package, bundle, created_at FROM release_candidates WHERE tenant_id=:t AND commit_sha=:c ORDER BY created_at DESC LIMIT 20"),
                          {"t": operator_tenant(), "c": commit}).mappings():
        try:   # what was signed stays signed: only installing it has a time limit
            v = P.verify(c["package"], c["bundle"], trust, now=c["created_at"])
        except P.NotTrusted:
            continue
        said = {x["id"]: x for x in v["package"]["checks"]}
        got = {"ok": "success", "failed": "failure"}
        return [Evidence(x["id"], x["title"], got.get(x["state"], "missing"), f"{v['proof']['run']} ({str((said.get(x['id']) or {}).get('source') or '')})"[:600],
                         v["package_sha256"], not v["proof"]["real"], datetime.fromisoformat(v["proof"]["signed_at"]))
                for x in G.judge_checks(json.loads(c["package"])["checks"])]
    return []


__all__ = ["Evidence", "release_evidence"]

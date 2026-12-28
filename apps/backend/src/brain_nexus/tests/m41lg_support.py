"""Mission 41 Lane G test support (operator-approved beyond RC4; sandbox, pre-T00). Not a test module.

Since journey finding 11 a production run takes its calendar category from the record (the brand's niche, else the
client's single authorized taxonomy subtree) and HOLDs with ``CATEGORY_NOT_ON_RECORD`` when there is none; it no longer
defaults to "forex". Test worlds that onboard a client through the platform API and then produce forex content record
the category those tests always implied, through the same platform API a Super Admin uses (no SQL, no code path).
"""

from __future__ import annotations

from typing import Any

FOREX = ("finance", "trading", "forex")  # slug path in core/data/taxonomy_seed_sandbox.json


def authorize_category(c: Any, headers: dict[str, str], tenant_id: str, path: tuple[str, ...] = FOREX,
                       reason: str = "synthetic test world: the client's content category") -> str:
    """Load the sandbox taxonomy seed (idempotent) and authorize the subtree at ``path`` for ``tenant_id`` (an
    existing active authorization is returned as it is). ``headers`` must carry a human platform admin."""
    r = c.post("/sandbox/v1/platform/taxonomy/seed", headers=headers)
    assert r.status_code == 200, r.text
    r = c.get("/sandbox/v1/platform/taxonomy/nodes", headers=headers)
    assert r.status_code == 200, r.text
    nodes = r.json()["nodes"]
    by_id = {n["node_id"]: n for n in nodes}
    node = next(n for n in nodes if n["effective_status"] == "active"
                and tuple(by_id[x["node_id"]]["slug"] for x in n["path"]) == tuple(path))
    r = c.post(f"/sandbox/v1/platform/clients/{tenant_id}/taxonomy", headers=headers,
               json={"node_id": node["node_id"], "reason": reason})
    assert r.status_code == 201, r.text
    return r.json()["authorization_id"]


__all__ = ["FOREX", "authorize_category"]

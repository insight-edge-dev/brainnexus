"""Mission 41 Lane D test support (operator-approved beyond RC4; sandbox, pre-T00). Not a test module.

Every Lane D test module builds its own synthetic world: two client organizations created through the platform API
(never SQL), each with brands ``<client>-one`` / ``<client>-two``, and dev tokens for every role a test needs. Client
ids carry a random suffix, so modules never share rows; the taxonomy catalogue is global (tests never assume counts).
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass, field
from typing import Any

from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope

OP = "platform-operator"
SEED_ID = "m41-ld-sandbox-v1"


@dataclass
class World:
    prefix: str
    clients: list[str]
    tok: dict[str, str] = field(default_factory=dict)
    table: dict[str, dict[str, Any]] = field(default_factory=dict)

    def h(self, key: str, *, idem: bool = False) -> dict[str, str]:
        out = {"Authorization": f"Bearer {self.tok[key]}"}
        if idem:
            out["Idempotency-Key"] = f"{self.prefix}-{uuid.uuid4()}"
        return out

    def spec(self, key: str) -> dict[str, Any]:
        return self.table[self.tok[key]]

    def p(self, key: str, *, user_id: str | None = None) -> Principal:
        """The ``Principal`` a token resolves to (for store-level tests)."""
        s = self.spec(key)
        return Principal(actor_id=s["actor_id"], roles=frozenset(s.get("roles", [])),
                         scope=Scope(tenant_id=s["tenant_id"], brand_id=s.get("brand_id"), property_id=None),
                         human=bool(s.get("human", False)), user_id=user_id)


def world(prefix: str, n_clients: int = 2) -> World:
    sfx = secrets.token_hex(3)
    w = World(prefix=prefix, clients=[f"{prefix}-{x}-{sfx}" for x in "abcdef"[:n_clients]])

    def add(key: str, spec: dict[str, Any]) -> None:
        t = secrets.token_urlsafe(32)
        w.tok[key] = t
        w.table[t] = spec

    for i in (1, 2):
        add(f"padmin{i}", {"actor_id": f"{prefix}-{sfx}-padmin-{i}", "roles": ["platform_admin"], "tenant_id": OP,
                           "human": True})
    add("pbot", {"actor_id": f"{prefix}-{sfx}-pbot", "roles": ["platform_admin"], "tenant_id": OP})
    for c in w.clients:
        for i in (1, 2):
            add(f"{c}:admin{i}", {"actor_id": f"{c}-admin-{i}", "roles": ["tenant_admin"], "tenant_id": c,
                                  "human": True})
        add(f"{c}:approver", {"actor_id": f"{c}-approver", "roles": ["sandbox_approver"], "tenant_id": c,
                              "human": True})
        add(f"{c}:viewer", {"actor_id": f"{c}-viewer", "roles": ["client_viewer"], "tenant_id": c, "human": True})
        for b in ("one", "two"):
            add(f"{c}-{b}:editor", {"actor_id": f"{c}-{b}-editor", "roles": ["brand_editor", "publisher"],
                                    "tenant_id": c, "brand_id": f"{c}-{b}", "human": True})
            add(f"{c}-{b}:viewer", {"actor_id": f"{c}-{b}-viewer", "roles": ["client_viewer"], "tenant_id": c,
                                    "brand_id": f"{c}-{b}", "human": True})
    return w


def onboard(c: Any, w: World) -> None:
    """Create and activate every client of ``w`` through the platform API (two brands each)."""
    for cid in w.clients:
        r = c.post("/sandbox/v1/platform/clients", headers=w.h("padmin1"), json={
            "tenant_id": cid, "display_name": f"Client {cid} (synthetic, Lane D tests)",
            "brands": [{"brand_id": f"{cid}-one", "name": f"{cid} brand one"},
                       {"brand_id": f"{cid}-two", "name": f"{cid} brand two"}]})
        assert r.status_code == 201, r.text
        act = c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=w.h("padmin1"),
                     json={"status": "active", "reason": "Lane D test onboarding", "expected_version": r.json()["version"]})
        assert act.status_code == 200, act.text


def seed(c: Any, w: World) -> dict[str, dict[str, Any]]:
    """Load the sandbox seed (idempotent) and return its nodes keyed by slug path ``a/b/c/d``."""
    r = c.post("/sandbox/v1/platform/taxonomy/seed", headers=w.h("padmin1"))
    assert r.status_code == 200, r.text
    return nodes_by_path(c, w)


def nodes_by_path(c: Any, w: World) -> dict[str, dict[str, Any]]:
    r = c.get("/sandbox/v1/platform/taxonomy/nodes", headers=w.h("padmin1"))
    assert r.status_code == 200, r.text
    nodes = r.json()["nodes"]
    by_id = {n["node_id"]: n for n in nodes}
    out = {}
    for n in nodes:
        out["/".join(by_id[x["node_id"]]["slug"] for x in n["path"])] = n
    return out


# Seed paths used by the tests (data from core/data/taxonomy_seed_sandbox.json)
FINANCE = "finance"
TRADING = "finance/trading"
FOREX = "finance/trading/forex"
FOREX_BEGINNERS = "finance/trading/forex/forex-education-beginners"
FOREX_RISK = "finance/trading/forex/forex-risk-management"
FITNESS = "health-fitness"
HOME_WORKOUTS = "health-fitness/fitness/strength-training/home-workouts"
SOURDOUGH = "food-beverage/home-cooking/baking/sourdough-baking"
BAKING = "food-beverage/home-cooking/baking"

__all__ = ["BAKING", "FINANCE", "FITNESS", "FOREX", "FOREX_BEGINNERS", "FOREX_RISK", "HOME_WORKOUTS", "OP", "SEED_ID",
           "SOURDOUGH", "TRADING", "World", "nodes_by_path", "onboard", "seed", "world"]

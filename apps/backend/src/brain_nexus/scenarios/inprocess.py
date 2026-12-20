"""In-process scenario setup on a DISPOSABLE database (Batch 7 lane H).

Seeds one synthetic scenario brand (+ STANDARD property) with the synthetic seed knowledge pack and four fuller
synthetic educational items (general statements: no prices, figures, predictions or signals), indexes the same text
for ``/sandbox/v1/memory/search``, and builds dev-token principals: a requester (publisher + brand_editor), a distinct
synthetic sandbox approver (``human: false``) and an operator (publisher + sandbox_approver) used only to show that a
submitter cannot decide its own W16 report. Tokens are random per process and never written anywhere.

Refuses the persistent sandbox database unless explicitly allowed (synthetic data only).
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass

from sqlalchemy import create_engine, text

from brain_nexus.agents.central_brain import seed_knowledge as seed
from brain_nexus.config.settings import SANDBOX_DB, Settings
from brain_nexus.core.authz import DevTokenAuthenticator, Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.infra.db import Database
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.scenarios.api import Identity

SOURCE_REF = "synthetic:b7h-scenarios (not client data)"
FULLER = (
    ("Risk management in practice",
     "Risk management means deciding in advance how much of your account you are prepared to lose on a single "
     "trade, and writing that limit down before you open any position at all."),
    ("Placing a stop-loss",
     "A stop-loss order closes a position at a pre-set level to limit a loss. Place it where your trade idea is "
     "proven wrong, not at a distance chosen only to feel comfortable."),
    ("Leverage in practice",
     "Leverage increases both potential gains and potential losses. A small move against a highly leveraged "
     "position can remove a large share of the account in a short time."),
    ("Sizing each position",
     "Position sizing links the distance to your stop-loss with the amount you are willing to risk, so every "
     "trade risks a similar, planned share of the account balance."),
)


class PersistentDatabaseRefused(RuntimeError):
    pass


def assert_target_allowed(settings: Settings, *, allow_persistent_sandbox: bool) -> None:
    t = settings.db
    if (t.persistent or t.name == SANDBOX_DB.name) and not allow_persistent_sandbox:
        raise PersistentDatabaseRefused(
            f"{t.name} is the persistent sandbox database: refused (pass --allow-persistent-sandbox to write "
            "synthetic scenario data to it)")


@dataclass
class Principals:
    author: Identity
    approver: Identity
    operator: Identity
    table: dict[str, dict]


def principals(tenant_id: str, brand_id: str, property_id: str | None, tag: str) -> Principals:
    a, b, o = (secrets.token_urlsafe(32) for _ in range(3))
    table = {
        a: {"actor_id": f"b7h-requester-{tag}", "roles": ["publisher", "brand_editor"], "tenant_id": tenant_id,
            "brand_id": brand_id, "property_id": property_id},
        b: {"actor_id": f"b7h-synthetic-approver-{tag}", "roles": ["sandbox_approver"], "human": False,
            "tenant_id": tenant_id, "brand_id": brand_id, "property_id": None},
        o: {"actor_id": f"b7h-operator-{tag}", "roles": ["publisher", "sandbox_approver"], "tenant_id": tenant_id,
            "brand_id": brand_id, "property_id": property_id},
    }
    return Principals(Identity("requester", a), Identity("synthetic-approver", b), Identity("operator", o), table)


def seed_brand(settings: Settings, db: Database, *, tenant_id: str, brand_id: str, property_id: str,
               allow_persistent_sandbox: bool = False) -> None:
    """Idempotent synthetic seed (the tenant must exist)."""
    assert_target_allowed(settings, allow_persistent_sandbox=allow_persistent_sandbox)
    eng = create_engine(settings.admin_dsn(settings.db.name))
    try:
        with eng.begin() as c:
            c.execute(text("INSERT INTO brands VALUES (:b, :t, :n) ON CONFLICT DO NOTHING"),
                      {"b": brand_id, "t": tenant_id, "n": f"Scenario brand {brand_id} (synthetic)"})
            c.execute(text("INSERT INTO properties VALUES (:p, :t, :b, :s, 'STANDARD') ON CONFLICT DO NOTHING"),
                      {"p": property_id, "t": tenant_id, "b": brand_id, "s": f"{property_id}-standard"})
            have = c.execute(text("SELECT count(*) FROM memory_items WHERE brand_id=:b AND kind='knowledge'"),
                             {"b": brand_id}).scalar_one()
    finally:
        eng.dispose()
    if have:
        return
    ed = Principal(actor_id=f"b7h-editor-{brand_id}", roles=frozenset({"brand_editor"}),
                   scope=Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=None), human=True)
    mem = BrandMemory(db)
    for kind, title, content, tags in seed.ITEMS:
        mem.add_knowledge(ed, brand_id, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
    for title, content in FULLER:
        mem.add_knowledge(ed, brand_id, kind="knowledge", title=title, content=content, source_ref=SOURCE_REF,
                          tags=seed.FOREX_TAGS)
    from brain_nexus.memory.intelligence import MemoryIntelligence  # memory search index (synthetic embeddings)

    mi = MemoryIntelligence(db, settings)
    for title, content in FULLER:
        mi.ingest(ed, brand_id, f"{title}. {content}", source_kind="manual", source_ref=SOURCE_REF, origin="human")


def build_client(settings: Settings, db: Database, table: dict[str, dict]):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app

    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(table)))

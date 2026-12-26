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
from brain_nexus.core.property_gate import ALL_ON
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
            c.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class, status, switches)"
                           " VALUES (:p, :t, :b, :s, 'STANDARD', 'active', CAST(:on AS jsonb)) ON CONFLICT DO NOTHING"),
                      {"p": property_id, "t": tenant_id, "b": brand_id, "s": f"{property_id}-standard", "on": ALL_ON})
            have = c.execute(text("SELECT count(*) FROM memory_items WHERE brand_id=:b AND kind='knowledge'"),
                             {"b": brand_id}).scalar_one()
    finally:
        eng.dispose()
    seed_category(settings, db, tenant_id=tenant_id)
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
    seed_memory(settings, db, tenant_id=tenant_id, brand_id=brand_id)


SCENARIO_CATEGORY = ("finance", "trading", "forex")  # slug path in core/data/taxonomy_seed_sandbox.json
SEED_PLATFORM_ADMIN = "b7h-seed-platform-admin"


def seed_category(settings: Settings, db: Database, *, tenant_id: str) -> str | None:
    """Mission 41 Lane G (operator-approved beyond RC4; journey finding 11): the scenario client's category on record.

    The scenario runner derives the calendar category from the taxonomy (it no longer hard-codes "forex"). The
    synthetic scenario brand is a forex education brand (its seeded knowledge is forex), so its client is authorized
    for the sandbox seed's Finance > Trading > Forex subtree through the taxonomy store's own authorize path (audited,
    actor ``b7h-seed-platform-admin``). Only a client with NO authorization on record is given one; an existing
    record is never changed or extended. No brand niche is selected, so the Central Brain context stays as before.
    Returns the authorization id, or None when the client already had a record."""
    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.core.taxonomy import TaxonomyStore, authorized_roots

    with db.scoped(tenant_id) as conn:
        if authorized_roots(conn, tenant_id):
            return None
    admin = Principal(actor_id=SEED_PLATFORM_ADMIN, roles=frozenset({"platform_admin"}),
                      scope=Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None), human=True)
    tax = TaxonomyStore(db, settings)

    def forex() -> dict | None:
        nodes = tax.list_nodes(admin)["nodes"]
        by_id = {n["node_id"]: n for n in nodes}
        return next((n for n in nodes if tuple(by_id[x["node_id"]]["slug"] for x in n["path"]) == SCENARIO_CATEGORY
                     and n["effective_status"] == "active"), None)

    node = forex()
    if node is None:
        tax.seed_sandbox(admin)  # idempotent: existing nodes are kept as they are
        node = forex()
    if node is None:  # the seed's forex node exists but was retired by a platform admin: leave the record alone
        return None
    out = tax.authorize(admin, tenant_id, {"node_id": node["node_id"],
                                           "reason": "synthetic scenario seed: the forex scenario brand's category"})
    return str(out["authorization_id"])


DEFAULT_TOPIC = "Risk management basics for forex beginners"


def memory_tags(topic: str = DEFAULT_TOPIC) -> tuple[str, ...]:
    """The topic tags Lane F retrieval matches on, from the objectives the calendar/pipeline build for ``topic``."""
    from brain_nexus.agents.central_brain.context import topic_tags
    from brain_nexus.agents.central_brain.contracts import ObjectiveRequest
    from brain_nexus.agents.central_brain.intent import normalize

    tags: list[str] = []
    for platform in ("whatsapp", "youtube"):
        for text_ in (f"Topic: {topic}\n\nCreate educational {platform} content explaining {topic}. "
                      "Angle: the basics. Category: forex.",
                      f"Topic: {topic}\n\nRun the standard content pipeline for {platform}: {topic}."):
            req = ObjectiveRequest(objective=text_, brand_id="x", platform=platform, channel_id=f"x-{platform}-1")
            tags += topic_tags(normalize(req, False).keywords)
    return tuple(dict.fromkeys(tags))


def seed_memory(settings: Settings, db: Database, *, tenant_id: str, brand_id: str,
                topic: str = DEFAULT_TOPIC) -> list[str]:
    """Approved brand knowledge through the existing memory review path: a human writer (no editor role) ingests,
    so each chunk starts PENDING; an independent human editor reviews it APPROVED (``MemoryIntelligence.review``
    refuses self-review and non-human reviewers). Only these chunks are Lane F ``claim_support``."""
    from brain_nexus.memory.intelligence import MemoryIntelligence

    writer = Principal(actor_id=f"b7h-writer-{brand_id}", roles=frozenset({"viewer"}),
                       scope=Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=None), human=True)
    reviewer = Principal(actor_id=f"b7h-reviewer-{brand_id}", roles=frozenset({"brand_editor"}),
                         scope=Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=None), human=True)
    mi = MemoryIntelligence(db, settings)
    tags = memory_tags(topic)
    approved: list[str] = []
    for i, (title, content) in enumerate(FULLER):
        ing = mi.ingest(writer, brand_id, f"{title}. {content}", source_kind="brand_document",
                        source_ref=f"{SOURCE_REF}#{i}", origin="human", domain="financial", tags=tags)
        for cid in ing.chunk_ids:
            mi.review(reviewer, brand_id, cid, "APPROVED", "B7-H synthetic seed: independent human review")
            approved.append(str(cid))
    return approved


def build_client(settings: Settings, db: Database, table: dict[str, dict]):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app

    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(table)))

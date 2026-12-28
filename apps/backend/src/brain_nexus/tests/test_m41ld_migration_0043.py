"""Migration 0042 (Mission 41 Lane D, operator-approved beyond RC4: category intelligence) verified on data.

Throwaway database only (``./dev.sh test backend``). Covers what the empty-schema round trip of
``scripts/validate_migrations.py`` cannot: FORCE RLS and grants of every new table, the constraints and guard triggers
on real rows (taxonomy levels / versions / never deleted, compliance CHECKs of sources, consent + independent review of
promotions, pinned learning flags, composite execution key of references, brand-of-tenant guards) and a downgrade to
0042 (numbered from 0040 in the lane; renumbered at the central merge) with rows present (pre-existing data untouched) followed by an upgrade that restores everything.
Rows belong to brands created for this module; ``finally`` always returns the database to head.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.content_items import SCHEMA_REVISION
from brain_nexus.infra import bootstrap
from brain_nexus.tests.conftest import T1, T2

PREV, HEAD = "0042_content_items", "0043_category_intelligence"  # lane 0042 (parent 0040), renumbered at the central merge
TIP = SCHEMA_REVISION  # the suite runs at the chain tip
OP = "platform-operator"
BR, BR2, BR_OTHER = "m41ld-0042-brand", "m41ld-0042-brand-2", "m41ld-0042-other"
TABLES = ("taxonomy_nodes", "taxonomy_node_versions", "client_taxonomy_authorizations", "brand_niche_selections",
          "brand_knowledge_grants", "knowledge_sources", "knowledge_collection_runs", "client_intelligence_items",
          "knowledge_promotions", "shared_knowledge_items", "knowledge_references", "learning_proposals")
VEC = "[" + ",".join(["1"] + ["0"] * 63) + "]"


def _alembic(direction: str, rev: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(bootstrap.BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(bootstrap.BACKEND_ROOT / "migrations"))
    getattr(command, direction)(cfg, rev)


@pytest.fixture(scope="module")
def brands(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name, status, display_name, settings) VALUES (:op,"
                       " 'Platform operator', 'active', 'Platform operator', '{\"kind\": \"platform_operator\"}'::jsonb)"
                       " ON CONFLICT (tenant_id) DO NOTHING"), {"op": OP})
        c.execute(text("INSERT INTO brands VALUES (:a, :t1, 'Brand M41LD 0042 (migration tests)'),"
                       " (:a2, :t1, 'Brand M41LD 0042 second (migration tests)'),"
                       " (:b, :t2, 'Brand M41LD 0042 other tenant (migration tests)') ON CONFLICT DO NOTHING"),
                  {"a": BR, "a2": BR2, "b": BR_OTHER, "t1": T1, "t2": T2})
    return BR, BR2, BR_OTHER


def _one(c, sql: str, /, **kw):
    return c.execute(text(sql), kw).scalar_one()


def _node(c, level: str, slug: str, parent: str | None) -> str:
    return str(_one(c, "INSERT INTO taxonomy_nodes (tenant_id, parent_id, level, slug, name, created_by, updated_by)"
                       " VALUES (:op, :p, :lv, :s, :n, 'm41ld-mig', 'm41ld-mig') RETURNING node_id",
                    op=OP, p=parent, lv=level, s=slug, n=f"M41LD {level} {slug}"))


def _rows(c, tag: str) -> dict[str, str]:
    """A four-level tree, an authorization + selection + grant for T1/BR, a client item, a shared source + item, a
    brain execution with one reference and one learning proposal."""
    r: dict[str, str] = {}
    r["ind"] = _node(c, "industry", f"m41ld-{tag}", None)
    r["cat"] = _node(c, "category", f"cat-{tag}", r["ind"])
    r["sub"] = _node(c, "subcategory", f"sub-{tag}", r["cat"])
    r["niche"] = _node(c, "niche", f"niche-{tag}", r["sub"])
    r["auth"] = str(_one(c, "INSERT INTO client_taxonomy_authorizations (tenant_id, node_id, granted_by) VALUES (:t, :n,"
                           " 'm41ld-padmin') RETURNING authorization_id", t=T1, n=r["cat"]))
    r["sel"] = str(_one(c, "INSERT INTO brand_niche_selections (tenant_id, brand_id, node_id, selected_by)"
                          " VALUES (:t, :b, :n, 'm41ld-admin') RETURNING selection_id", t=T1, b=BR, n=r["niche"]))
    r["grant"] = str(_one(c, "INSERT INTO brand_knowledge_grants (tenant_id, brand_id, node_id, granted_by, reason)"
                            " VALUES (:t, :b, :n, 'm41ld-admin', 'migration test grant') RETURNING grant_id",
                          t=T1, b=BR, n=r["sub"]))
    r["item"] = str(_one(c, "INSERT INTO client_intelligence_items (tenant_id, node_id, title, content, content_sha256,"
                           " origin, source_label, permission_basis, synthetic, created_by, embedding, space_id, dim,"
                           " embedding_synthetic) VALUES (:t, :n, :ti, 'migration item', :h, 'human', 'client team',"
                           " 'client_supplied', true, 'm41ld-admin', CAST(:v AS vector), 'synthetic-hash-v1', 64, true)"
                           " RETURNING item_id", t=T1, n=r["niche"], ti=f"item {tag}", h=uuid.uuid4().hex * 2, v=VEC))
    r["src"] = str(_one(c, "INSERT INTO knowledge_sources (tenant_id, level, node_id, name, source_type, collector,"
                          " permission_basis, synthetic, created_by) VALUES (:op, 'shared', :n, :nm, 'fixture',"
                          " 'fixture', 'own_property', true, 'm41ld-padmin') RETURNING source_id",
                        op=OP, n=r["sub"], nm=f"src {tag}"))
    r["shared"] = str(_one(c, "INSERT INTO shared_knowledge_items (tenant_id, node_id, title, content, content_sha256,"
                             " source_kind, source_id, source_label, permission_basis, synthetic, created_by, embedding,"
                             " space_id, dim, embedding_synthetic) VALUES (:op, :n, :ti, 'shared migration item', :h,"
                             " 'curated_source', :s, 'src', 'own_property', true, 'm41ld-padmin', CAST(:v AS vector),"
                             " 'synthetic-hash-v1', 64, true) RETURNING item_id",
                           op=OP, n=r["niche"], ti=f"shared {tag}", h=uuid.uuid4().hex * 2, s=r["src"], v=VEC))
    r["exe"] = str(uuid.uuid4())
    c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id,"
                   " idempotency_key, request_sha256, temporal_workflow_id, status, objective) VALUES (:e, :t, :b,"
                   " 'm41ld-pub', 'corr', :k, :h, 'wf', 'PLANNED', '{}'::jsonb)"),
              {"e": r["exe"], "t": T1, "b": BR, "k": f"m41ld-0042-{tag}", "h": "a" * 64})
    r["ref"] = str(_one(c, "INSERT INTO knowledge_references (tenant_id, brand_id, execution_id, step_id, usage, purpose,"
                          " level, item_ref, item_id, claim_support, synthetic, composer_version) VALUES (:t, :b, :e,"
                          " 'context', 'context', 'planning_context', 'shared', :ref, :i, false, true, 'm41ld-test')"
                          " RETURNING reference_id", t=T1, b=BR, e=r["exe"], ref=f"kn:shared:{r['shared']}",
                        i=r["shared"]))
    r["learn"] = str(_one(c, "INSERT INTO learning_proposals (tenant_id, scope_level, brand_id, kind, target_key,"
                            " version, payload, payload_sha256, rationale, proposed_by) VALUES (:t, 'brand', :b,"
                            " 'strategy', :tk, 1, '{}'::jsonb, :h, 'migration test', 'm41ld-editor')"
                            " RETURNING proposal_id", t=T1, b=BR, tk=f"strategy:{tag}", h="b" * 64))
    return r


def _refused(admin_engine, sql: str, **kw) -> None:
    with pytest.raises(DBAPIError):
        with admin_engine.begin() as c:
            c.execute(text(sql), kw)


def test_every_new_table_forces_rls_and_the_app_role_never_deletes(admin_engine, settings):
    with admin_engine.connect() as c:
        flags = {r[0]: (r[1], r[2]) for r in c.execute(text(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relkind = 'r' AND"
            " relname = ANY(:t)"), {"t": list(TABLES)})}
        privs: dict[str, set[str]] = {}
        for t, p in c.execute(text("SELECT table_name, privilege_type FROM information_schema.role_table_grants"
                                   " WHERE grantee = :r AND table_name = ANY(:t)"),
                              {"r": settings.db.app_role, "t": list(TABLES)}):
            privs.setdefault(t, set()).add(p)
        tenant_col = {r[0] for r in c.execute(text(
            "SELECT table_name FROM information_schema.columns WHERE column_name = 'tenant_id' AND"
            " table_name = ANY(:t)"), {"t": list(TABLES)})}
        exe_key = c.execute(text("SELECT count(*) FROM pg_constraint WHERE conname = 'brain_executions_id_scope_key'")
                            ).scalar_one()
    assert flags == {t: (True, True) for t in TABLES}
    assert tenant_col == set(TABLES)
    for t in TABLES:
        assert not privs[t] & {"DELETE", "TRUNCATE"}, t
    assert privs["taxonomy_node_versions"] == privs["knowledge_references"] == {"SELECT", "INSERT"}
    assert exe_key == 1


def test_constraints_and_guards_hold_on_real_rows(admin_engine, brands):
    tag = uuid.uuid4().hex[:8]
    with admin_engine.begin() as c:
        r = _rows(c, tag)
        hist = c.execute(text("SELECT count(*), min(action), max(action) FROM taxonomy_node_versions WHERE"
                              " node_id = ANY(CAST(:n AS uuid[]))"),
                         {"n": [r["ind"], r["cat"], r["sub"], r["niche"]]}).one()
    assert tuple(hist) == (4, "create", "create")  # the history row is written by the database itself
    ref = {"t": T1, "b": BR, "t2": T2, "b2": BR_OTHER, "b1": BR2, "op": OP, "v": VEC, **r}
    refused = [
        # taxonomy: level under the wrong parent, root rule, duplicate sibling slug, version jumps, identity changes
        ("INSERT INTO taxonomy_nodes (tenant_id, parent_id, level, slug, name, created_by, updated_by)"
         " VALUES (:op, :ind, 'niche', 'x-niche', 'x', 'a', 'a')", {}),
        ("INSERT INTO taxonomy_nodes (tenant_id, level, slug, name, created_by, updated_by)"
         " VALUES (:op, 'category', 'x-orphan', 'x', 'a', 'a')", {}),
        ("INSERT INTO taxonomy_nodes (tenant_id, parent_id, level, slug, name, created_by, updated_by)"
         " VALUES (:op, :ind, 'category', :dup, 'x', 'a', 'a')", {"dup": f"cat-{tag}"}),
        ("UPDATE taxonomy_nodes SET version = version + 2, name = 'skip' WHERE node_id = :niche", {}),
        ("UPDATE taxonomy_nodes SET version = version + 1, level = 'category' WHERE node_id = :niche", {}),
        # never deleted; retiring a node with an active child is refused; history is append-only
        ("DELETE FROM taxonomy_nodes WHERE node_id = :niche", {}),
        ("UPDATE taxonomy_nodes SET version = version + 1, status = 'retired', retired_by = 'a', retired_at = now()"
         " WHERE node_id = :sub", {}),
        ("UPDATE taxonomy_node_versions SET name = 'rewritten' WHERE node_id = :niche", {}),
        # sources: compliance CHECKs
        ("INSERT INTO knowledge_sources (tenant_id, level, node_id, name, source_type, collector, permission_basis,"
         " synthetic, created_by) VALUES (:op, 'shared', :sub, 'x', 'manual_entry', 'manual', 'client_supplied',"
         " false, 'a')", {}),
        ("INSERT INTO knowledge_sources (tenant_id, level, node_id, name, source_type, collector, permission_basis,"
         " robots_policy, synthetic, created_by) VALUES (:t, 'client', :sub, 'x', 'manual_entry', 'manual',"
         " 'licensed', 'disallowed', false, 'a')", {}),
        ("INSERT INTO knowledge_sources (tenant_id, level, node_id, name, source_type, url, collector,"
         " permission_basis, synthetic, created_by) VALUES (:t, 'client', :sub, 'x', 'rss_feed',"
         " 'https://feeds.example.org/x', 'rss', 'licensed', false, 'a')", {}),
        ("INSERT INTO knowledge_sources (tenant_id, level, node_id, name, source_type, collector, permission_basis,"
         " synthetic, created_by) VALUES (:t, 'client', :sub, 'x', 'manual_entry', 'manual', 'licensed', true, 'a')",
         {}),
        # promotions: approval without consent / review, reviewer = proposer, auto_apply, backwards transition
        ("INSERT INTO knowledge_promotions (tenant_id, client_item_id, node_id, title, content, content_sha256,"
         " status, proposed_by) VALUES (:t, :item, :niche, 'x', 'y', :h, 'consented', 'a')", {"h": "c" * 64}),
        ("INSERT INTO knowledge_promotions (tenant_id, client_item_id, node_id, title, content, content_sha256,"
         " status, proposed_by, consent_by, consent_at, consent_statement, reviewer_id, reviewed_at)"
         " VALUES (:t, :item, :niche, 'x', 'y', :h, 'rejected', 'same', 'other', now(), 'we consent to share',"
         " 'same', now())", {"h": "c" * 64}),
        ("INSERT INTO knowledge_promotions (tenant_id, client_item_id, node_id, title, content, content_sha256,"
         " proposed_by, auto_apply) VALUES (:t, :item, :niche, 'x', 'y', :h, 'a', true)", {"h": "c" * 64}),
        # shared items: no client-supplied curated rows, a promotion row must be approved, independent review
        ("INSERT INTO shared_knowledge_items (tenant_id, node_id, title, content, content_sha256, source_kind,"
         " source_id, source_label, permission_basis, synthetic, created_by, embedding, space_id, dim,"
         " embedding_synthetic) VALUES (:op, :niche, 'x', 'y', :h, 'curated_source', :src, 's', 'client_supplied',"
         " true, 'a', CAST(:v AS vector), 'synthetic-hash-v1', 64, true)", {"h": "d" * 64}),
        ("UPDATE shared_knowledge_items SET review_state = 'approved', reviewed_by = created_by, reviewed_at = now()"
         " WHERE item_id = :shared", {}),
        # learning: pinned flags, scope rule, self-approval, skipping the status machine
        ("UPDATE learning_proposals SET fine_tuning = true WHERE proposal_id = :learn", {}),
        ("UPDATE learning_proposals SET counts_as_evidence = true WHERE proposal_id = :learn", {}),
        ("UPDATE learning_proposals SET auto_apply = true WHERE proposal_id = :learn", {}),
        ("UPDATE learning_proposals SET status = 'ACTIVE', activated_at = now(), approved_by = 'x', approved_at = now(),"
         " evaluation = '{}'::jsonb, evaluated_at = now() WHERE proposal_id = :learn", {}),
        ("UPDATE learning_proposals SET status = 'EVALUATED', evaluation = '{}'::jsonb, evaluated_at = now(),"
         " evaluation_synthetic = false WHERE proposal_id = :learn", {}),
        ("INSERT INTO learning_proposals (tenant_id, scope_level, kind, target_key, version, payload, payload_sha256,"
         " rationale, proposed_by) VALUES (:t, 'brand', 'strategy', 'strategy:x', 1, '{}'::jsonb, :h, 'abc', 'a')",
         {"h": "e" * 64}),
        ("INSERT INTO learning_proposals (tenant_id, scope_level, brand_id, kind, target_key, version, payload,"
         " payload_sha256, rationale, status, proposed_by, evaluation, evaluated_at, approved_by, approved_at)"
         " VALUES (:t, 'brand', :b, 'strategy', 'strategy:y', 1, '{}'::jsonb, :h, 'abc', 'APPROVED', 'same',"
         " '{}'::jsonb, now(), 'same', now())", {"h": "e" * 64}),
        # references: the execution must be of the same tenant AND brand (composite key); append-only
        ("INSERT INTO knowledge_references (tenant_id, brand_id, execution_id, step_id, usage, purpose, level,"
         " item_ref, item_id, claim_support, synthetic, composer_version) VALUES (:t, :b1, :exe, 'context',"
         " 'context', 'planning_context', 'shared', 'kn:shared:x', 'x', false, true, 'v')", {}),
        ("UPDATE knowledge_references SET usage = 'cited' WHERE reference_id = :ref", {}),
        # brand-of-tenant guard: a brand of another tenant can never be attached
        ("INSERT INTO brand_niche_selections (tenant_id, brand_id, node_id, selected_by) VALUES (:t, :b2, :niche,"
         " 'a')", {}),
        ("INSERT INTO brand_knowledge_grants (tenant_id, brand_id, granted_by, reason) VALUES (:t, :b2, 'a',"
         " 'cross tenant')", {}),
        # authorizations / grants are final once revoked
        ("UPDATE client_taxonomy_authorizations SET node_id = :sub WHERE authorization_id = :auth", {}),
    ]
    for sql, kw in refused:
        _refused(admin_engine, sql, **{**ref, **kw})
    with admin_engine.begin() as c:  # a valid move of the history machine still works (version + 1, history row)
        c.execute(text("UPDATE taxonomy_nodes SET version = version + 1, name = 'renamed niche', updated_by = 'm'"
                       " WHERE node_id = :n"), {"n": r["niche"]})
        last = c.execute(text("SELECT version, action, name FROM taxonomy_node_versions WHERE node_id = :n"
                              " ORDER BY version DESC LIMIT 1"), {"n": r["niche"]}).one()
        c.execute(text("UPDATE client_taxonomy_authorizations SET status = 'revoked', revoked_by = 'p',"
                       " revoked_at = now() WHERE authorization_id = :a"), {"a": r["auth"]})
    assert tuple(last) == (2, "rename", "renamed niche")
    _refused(admin_engine, "UPDATE client_taxonomy_authorizations SET status = 'active', revoked_by = NULL,"
             " revoked_at = NULL WHERE authorization_id = :a", a=r["auth"])


def test_rls_scopes_the_new_tables_for_the_app_role(db, admin_engine, brands):
    tag = uuid.uuid4().hex[:8]
    with admin_engine.begin() as c:
        r = _rows(c, tag)
    count = "SELECT count(*) FROM {t} WHERE {k} = :i"
    checks = {"client_taxonomy_authorizations": ("authorization_id", r["auth"]),
              "brand_niche_selections": ("selection_id", r["sel"]),
              "brand_knowledge_grants": ("grant_id", r["grant"]),
              "client_intelligence_items": ("item_id", r["item"]),
              "knowledge_references": ("reference_id", r["ref"]),
              "learning_proposals": ("proposal_id", r["learn"])}
    for t, (k, i) in checks.items():
        with db.scoped(T1, BR) as conn:  # the owning brand sees its rows (client item: through the grant)
            assert conn.execute(text(count.format(t=t, k=k)), {"i": i}).scalar_one() == 1, t
        with db.scoped(T2, BR_OTHER) as conn:  # another tenant never does
            assert conn.execute(text(count.format(t=t, k=k)), {"i": i}).scalar_one() == 0, t
    with db.scoped(T1, BR2) as conn:  # another brand of the same tenant: no selection, grant, item or reference
        for t in ("brand_niche_selections", "client_intelligence_items", "knowledge_references", "learning_proposals",
                  "brand_knowledge_grants"):
            k, i = checks[t]
            assert conn.execute(text(count.format(t=t, k=k)), {"i": i}).scalar_one() == 0, t
    with db.scoped(T1) as conn:  # the shared catalogue is readable, the operator's shared items are not
        assert conn.execute(text("SELECT count(*) FROM taxonomy_nodes WHERE node_id = :n"),
                            {"n": r["niche"]}).scalar_one() == 1
        assert conn.execute(text("SELECT count(*) FROM shared_knowledge_items WHERE item_id = :i"),
                            {"i": r["shared"]}).scalar_one() == 0
    for sql in (  # inserts the client side can never make (WITH CHECK: operator tenant + platform claim)
            "INSERT INTO taxonomy_nodes (tenant_id, level, slug, name, created_by, updated_by) VALUES (:t, 'industry',"
            " 'client-made', 'x', 'a', 'a')",
            "INSERT INTO client_taxonomy_authorizations (tenant_id, node_id, granted_by) VALUES (:t, :n, 'self')"):
        with pytest.raises(DBAPIError):
            with db.scoped(T1) as conn:
                conn.execute(text(sql), {"t": T1, "n": r["ind"]})
    with db.scoped(T1) as conn:  # updates without the platform claim see no row at all (USING), so change nothing
        assert conn.execute(text("UPDATE client_taxonomy_authorizations SET status = 'revoked', revoked_by = 'x',"
                                 " revoked_at = now() WHERE authorization_id = :a"), {"a": r["auth"]}).rowcount == 0
        assert conn.execute(text("UPDATE taxonomy_nodes SET version = version + 1, name = 'client rename'"
                                 " WHERE node_id = :n"), {"n": r["niche"]}).rowcount == 0


def test_downgrade_to_0042_with_rows_and_upgrade_restores(settings, admin_engine, downgradable, brands):
    assert bootstrap.current_revision(settings) == TIP
    tag = uuid.uuid4().hex[:8]
    with admin_engine.begin() as c:
        r = _rows(c, tag)
        before = c.execute(text("SELECT count(*) FROM brain_executions WHERE execution_id = :e"),
                           {"e": r["exe"]}).scalar_one()
        pols_before = c.execute(text("SELECT count(*) FROM pg_policies WHERE tablename = ANY(:t) AND permissive = 'PERMISSIVE' AND policyname NOT LIKE 'privacy_erase_%'"),
                                {"t": list(TABLES)}).scalar_one()
    try:
        _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == PREV
        with admin_engine.connect() as c:
            gone = [t for t in TABLES if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar() is not None]
            fns = c.execute(text("SELECT count(*) FROM pg_proc WHERE proname IN ('taxonomy_lineage',"
                                 " 'taxonomy_nodes_guard', 'm41ld_brand_of_tenant', 'learning_proposals_guard')")
                            ).scalar_one()
            key = c.execute(text("SELECT count(*) FROM pg_constraint WHERE conname = 'brain_executions_id_scope_key'")
                            ).scalar_one()
            kept = c.execute(text("SELECT count(*) FROM brain_executions WHERE execution_id = :e"),
                             {"e": r["exe"]}).scalar_one()
        # Mission 41 central merge: the composite execution key belongs to 0042_content_items (Lane A), so the 0043
        # downgrade must keep it (the lane draft created and dropped it itself)
        assert gone == [] and fns == 0 and key == 1
        assert kept == before == 1  # pre-existing data is untouched by the downgrade
        _alembic("upgrade", HEAD)
    finally:
        _alembic("upgrade", "head")
    assert bootstrap.current_revision(settings) == TIP
    with admin_engine.connect() as c:
        flags = {x[0]: (x[1], x[2]) for x in c.execute(text(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relkind = 'r' AND"
            " relname = ANY(:t)"), {"t": list(TABLES)})}
        pols = c.execute(text("SELECT count(*) FROM pg_policies WHERE tablename = ANY(:t) AND permissive = 'PERMISSIVE' AND policyname NOT LIKE 'privacy_erase_%'"),
                         {"t": list(TABLES)}).scalar_one()
        empty = c.execute(text("SELECT count(*) FROM taxonomy_nodes WHERE slug = :s"),
                          {"s": f"m41ld-{tag}"}).scalar_one()
    assert flags == {t: (True, True) for t in TABLES} and pols == pols_before == 29
    assert empty == 0  # the downgrade dropped lane D's own rows (documented); nothing else was rewritten

"""V4C23 (tenant isolation): every separation test of the repository in one list, and the walls of every table tried out.

``PROOFS`` names what proves that clients, brands, chosen brands, files, streams, work and money stay apart. A green full run proves the
whole list: a name that no longer exists fails here, and so does a table of a client whose own wall lets a row of somebody else through.

The second half needs no list. It takes the rules of every table as the database holds them now, puts them on an empty copy, and tries to
read and to write as another client, as another brand's person and as nobody. A table that a later migration adds is in it by itself.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.config.settings import APP_ROLE
from brain_nexus.tests.test_b96_rls_catalog import RLS_EXEMPT

HERE = Path(__file__).parent
PROOFS: dict[str, dict[str, tuple[str, ...]]] = {
    "the walls of the database": {
        "test_b96_rls_catalog": ("test_every_table_has_forced_rls_or_a_documented_exemption",
                                 "test_every_rls_table_has_tenant_column_and_tenant_predicate_policies",
                                 "test_app_role_owns_nothing_cannot_truncate_and_exempt_tables_are_ungranted",
                                 "test_security_definer_functions_are_owned_by_owner_role_and_pin_search_path"),
        "test_rls": ("test_force_rls_enabled_on_every_tenant_table", "test_roles_are_not_superuser_and_cannot_bypass_rls",
                     "test_app_role_session_is_really_non_superuser", "test_no_claim_sees_nothing", "test_claim_after_commit_does_not_leak",
                     "test_tenant_claim_isolates_reads", "test_cross_tenant_write_rejected_by_with_check", "test_force_rls_binds_table_owner"),
        "test_separation": ("test_no_client_reads_or_writes_a_row_of_another_client", "test_a_person_with_chosen_brands_reads_no_row_of_another_brand",
                            "test_a_view_has_the_rights_of_whoever_asks", "test_a_wall_with_a_gap_is_found"),
        "test_m41_isolation_matrix": ("test_db_matrix", "test_db_another_client_cannot_write_into_the_owners_references"),
        "test_m40r_migration_0039": ("test_app_role_sees_and_writes_only_its_own_brand_links", "test_composite_keys_refuse_mixed_scope_even_for_the_owner"),
        "test_m41ld_migration_0043": ("test_rls_scopes_the_new_tables_for_the_app_role",),
    },
    "another client": {
        "test_m41_isolation_matrix": ("test_api_matrix", "test_api_portal_and_listings_stay_in_the_callers_client",
                                      "test_api_refusals_changed_nothing_of_the_owner"),
        "test_api_authz": ("test_foreign_tenant_scope_claim_denied",),
        "test_m37_multiclient": ("test_client_workspace_isolation_and_client_admin", "test_usage_summaries_are_isolated_and_supplier_costs_restricted"),
        "test_m38_client_maturity": ("test_cross_client_denied_on_every_new_endpoint",),
        "test_m45_access_refusals": ("test_an_id_of_another_client_is_counted_and_answered_like_one_that_does_not_exist",),
        "test_m45_client_interface": ("test_a_key_reads_its_own_client_and_nothing_else",),
        "test_m45_command_overview": ("test_a_client_never_sees_another_client",),
        "test_m45_work_map": ("test_a_client_sees_its_own_part_only",),
        "test_m45_installation_closed": ("test_the_lists_of_the_guardian_hold_nothing_of_another_client",),
        "test_b7b_auth_store": ("test_users_and_memberships_invisible_across_tenants",),
        "test_b8d_identity_admin": ("test_cross_tenant_administration_is_denied",),
    },
    "another brand of the same client": {
        "test_api_authz": ("test_other_brand_or_wildcard_claim_denied",),
        "test_sandbox_api": ("test_context_and_brand_scope", "test_brand_boundary_on_content_request_get", "test_cross_brand_approval_decision_denied"),
        "test_approval_separation": ("test_cross_brand_and_cross_tenant_decisions_denied",),
        "test_m41_content_api": ("test_another_clients_items_and_media_are_not_found", "test_a_brand_scoped_member_sees_only_its_brand"),
        "test_m41_lg_journey_fixes": ("test_7_another_clients_or_brands_execution_is_absent_and_other_results_are_refused",),
        "test_m43_executions_api": ("test_another_client_or_brand_gets_not_found",),
        "test_m45_api_state_db": ("test_another_client_or_brand_reads_nothing",),
        "test_m45_piece_performance": ("test_another_client_or_brand_sees_nothing_and_a_reader_fetches_nothing",),
        "test_m45_publication_chain": ("test_another_client_or_brand_never_takes_a_step",),
    },
    "a person with chosen brands": {
        "test_m45_access": ("test_a_new_person_with_chosen_access_sees_nothing_until_somebody_gives_it",
                            "test_a_subset_is_all_the_person_can_open_list_count_and_download", "test_a_single_property_is_less_than_its_brand",
                            "test_a_withdrawal_counts_from_the_next_request_of_the_open_session", "test_an_end_date_ends_it_without_anybody_doing_anything",
                            "test_a_new_brand_is_closed_unless_an_administrator_switched_it_on_for_the_person",
                            "test_every_table_with_a_brand_carries_the_access_policy",
                            "test_a_selection_for_the_whole_client_is_not_shown_to_a_person_with_chosen_brands"),
        "test_m45_commercial_api": ("test_a_person_with_chosen_brands_reads_only_their_pieces_and_no_total_of_the_client",),
        "test_m45_client_selections": ("test_a_person_with_chosen_brands_is_not_the_whole_client",),
        "test_m45_live": ("test_only_the_chosen_brands_of_the_own_client_are_heard", "test_a_withdrawal_counts_while_the_stream_is_open",
                          "test_a_stream_for_one_brand_ends_with_the_access_to_it", "test_a_person_with_one_property_hears_nothing_of_the_rest_of_the_brand",
                          "test_a_sign_out_and_a_removed_person_end_an_open_stream_and_the_stream_is_no_activity"),
    },
    "files": {
        "test_m41_isolation_matrix": ("test_media_local_another_clients_hash_is_refused_before_any_store_read",
                                      "test_media_cloudinary_another_clients_hash_is_refused_before_any_provider_request"),
        "test_m41_lb_cloudinary_store": ("test_cross_tenant_and_cross_brand_access_is_denied_before_any_request", "test_remote_listing_is_prefix_scoped_and_paginated"),
        "test_media_b6_api": ("test_asset_store_upload_list_validate_and_isolation",),
        "test_m38_client_maturity": ("test_media_library_is_brand_scoped",),
        "test_m38_media_workers": ("test_staged_objects_are_invisible_until_commit_and_scope_is_enforced",),
        "test_m43_client_read": ("test_the_media_file_itself_and_the_scope_rules",),
        "test_m45_client_selections": ("test_a_file_of_another_client_is_refused_and_not_seen",),
    },
    "work, queue and publishing": {
        "test_m41_isolation_matrix": ("test_workflow_a_fire_addressed_to_another_client_never_runs_the_owners_work",
                                      "test_a_suspended_clients_collection_fires_are_refused_while_other_clients_collect"),
        "test_m43_three_clients_temporal": ("test_three_clients_run_together_and_one_suspension_stops_only_that_client",),
        "test_m38_scheduler_db": ("test_cross_tenant_and_bad_schedule_ids_are_refused",),
        "test_m39_yt_api": ("test_one_publisher_per_channel_multi_channel_and_cross_tenant_isolation",),
        "test_m39_wa_api": ("test_cross_tenant_denial",),
        "test_m39_lane_j_gaps": ("test_account_scoped_member_cannot_act_on_another_account",),
        "test_home_b_webhook_api": ("test_cross_tenant_delivery_cannot_touch_another_tenants_job",),
        "test_m45_brand_places": ("test_typed_figures_never_change_the_queue_and_other_clients_see_nothing",),
        "test_m45_work_stops": ("test_one_brand_is_stopped_everywhere_and_the_other_brand_works_on",),
    },
    "knowledge and memory": {
        "test_memory": ("test_cross_tenant_denied", "test_cross_brand_same_tenant_denied", "test_rls_blocks_cross_brand_even_if_app_check_bypassed"),
        "test_memory_b6_intelligence": ("test_cross_brand_and_cross_tenant_denied_app_and_rls", "test_property_isolation"),
        "test_b7f_brain_memory": ("test_cross_brand_tenant_and_property_isolation",),
        "test_cb_execution": ("test_context_scope_violations_denied", "test_reads_are_scope_isolated"),
        "test_cb_model_tasks": ("test_evidence_from_another_brand_or_tenant_is_refused",),
        "test_m40r_intel_collect": ("test_cross_tenant_and_cross_brand_access_is_404_and_writes_nothing",),
        "test_m41ld_brain_refs": ("test_another_client_never_receives_private_intelligence",),
        "test_m45_playground": ("test_nothing_of_another_client_or_brand",),
        "test_m45_training_center": ("test_nothing_of_another_client_or_brand",),
    },
    "money and fairness": {
        "test_m45_commercial_db": ("test_one_client_without_credits_does_not_stop_another", "test_missing_ids_and_other_clients_are_refused"),
        "test_m45_commercial_api": ("test_a_clients_own_pages_show_only_its_own",),
        "test_m45_client_spending_db": ("test_another_client_cannot_use_or_see_it",),
        "test_staging_usage_db": ("test_records_are_append_only_and_tenant_isolated",),
        "test_m40r_rate_limit_hardening": ("test_app_genuine_tokens_of_two_tenants_have_their_own_buckets",),
    },
    # one entry per table that came with 0096 and later, by the records of the feature itself; every table is in the second half anyway
    "the tables of 0096 and later": {
        "test_m45_migration_0096": ("test_the_table_protects_itself",),
        "test_m45_visit_opt_out": ("test_another_brand_is_untouched_and_sees_nothing",),
        "test_m45_asset_property": ("test_the_database_keeps_brands_apart_and_the_history",),
        "test_m45_visit_pages": ("test_another_brand_sees_nothing_and_the_table_keeps_its_rows",),
        "test_m45_plan_records": ("test_the_database_keeps_the_history_and_the_walls_and_0101_goes_back_only_without_records",),
        "test_m45_provider_plans": ("test_the_database_itself_keeps_the_orders_waiting",),
        "test_m45_event_keeping": ("test_the_database_keeps_the_rule_and_the_events",),
        "test_m45_migration_0112": ("test_the_tables_protect_themselves",),
    },
}
# rows that every client may read, each with the reason; nothing of a client is in them
FOR_EVERYONE = {
    "taxonomy_nodes": "the catalogue of industries and topics", "search_terms": "word groups of a language",
    "provider_speech_models": "the public list of speech models", "provider_plan_waits": "whether the orders of a provider wait",
}
A, B, A1, A2, B1 = "sep-a", "sep-b", "sep-a1", "sep-a2", "sep-b1"
KEYS = ("app.tenant_id", "app.brand_id", "app.access_scope", "app.access_brands", "app.access_named", "app.access_properties", "app.platform_admin",
        "app.oidc_subject", "app.oidc_issuer")


def test_every_named_proof_exists_once_and_is_never_switched_off():
    wrong = []
    for area, files in PROOFS.items():
        for name, tests in files.items():
            path = HERE / f"{name}.py"
            tree = ast.parse(path.read_text(encoding="utf-8")) if path.is_file() else ast.Module(body=[], type_ignores=[])
            there: dict[str, list[ast.FunctionDef]] = {}
            for f in tree.body:
                if isinstance(f, ast.FunctionDef):
                    there.setdefault(f.name, []).append(f)
            for t in tests:
                found = there.get(t, [])
                if len(found) != 1:
                    wrong.append(f"{area}: {name}::{t} is there {len(found)} times")
                elif any("skip" in ast.unparse(d) or "xfail" in ast.unparse(d) for d in found[0].decorator_list):
                    wrong.append(f"{area}: {name}::{t} is switched off")
    assert wrong == [], "\n".join(wrong)


def _claim(conn, **over: str) -> None:
    for k in KEYS:
        conn.execute(text("SELECT set_config(:k, :v, true)"), {"k": k, "v": over.get(k.removeprefix("app."), "")})


def _copies(engine, hole: tuple[str, str] | None = None):
    """``hole``: one table and one rule too many, to see that a gap is found. Every table with rows of a client: an empty copy that carries exactly its rules, with one row for each of three brands. Undone after use."""
    with engine.connect() as conn:
        cols: dict[str, list[tuple[str, bool]]] = {}
        for t, col, needed in conn.execute(text(
                "SELECT c.relname, a.attname, a.attnotnull FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_attribute a ON"
                " a.attrelid = c.oid WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND c.relrowsecurity AND a.attnum > 0 AND NOT"
                " a.attisdropped ORDER BY c.relname, a.attnum")):
            cols.setdefault(t, []).append((col, needed))
        rules: dict[str, list] = {}
        for r in conn.execute(text("SELECT tablename, policyname, permissive, cmd, qual, with_check, roles::text[] AS roles FROM pg_policies WHERE schemaname = 'public' ORDER BY tablename, policyname")).mappings():
            rules.setdefault(r["tablename"], []).append(r)
    for t in sorted(cols):
        names = [c for c, _ in cols[t]]
        if "tenant_id" not in names or t in RLS_EXEMPT or (hole and t != hole[0]):
            continue
        with engine.connect() as conn:
            tx = conn.begin()
            try:
                conn.execute(text(f'CREATE SCHEMA sep; CREATE TABLE sep."{t}" (LIKE public."{t}")'))
                for c, needed in cols[t]:
                    if needed:
                        conn.execute(text(f'ALTER TABLE sep."{t}" ALTER COLUMN "{c}" DROP NOT NULL'))
                for tenant, brand in ((A, A1), (A, A2), (B, B1)):
                    # for_tenant: the row belongs to the platform and is about one client (empty: for everybody); here it is always about one
                    row = {"tenant_id": tenant, **({"brand_id": brand} if "brand_id" in names else {}), **({"for_tenant": tenant} if "for_tenant" in names else {})}
                    conn.execute(text(f'INSERT INTO sep."{t}" ({", ".join(row)}) VALUES ({", ".join(":" + k for k in row)})'), row)
                conn.execute(text(f'ALTER TABLE sep."{t}" ENABLE ROW LEVEL SECURITY; ALTER TABLE sep."{t}" FORCE ROW LEVEL SECURITY;'
                                  f' GRANT USAGE ON SCHEMA sep TO "{APP_ROLE}"; GRANT SELECT, INSERT, UPDATE, DELETE ON sep."{t}" TO "{APP_ROLE}"'))
                for r in rules.get(t, []):
                    sql = (f'CREATE POLICY "{r["policyname"]}" ON sep."{t}" AS {r["permissive"]} FOR {r["cmd"]} TO '
                           + ", ".join("PUBLIC" if x == "public" else f'"{x}"' for x in r["roles"])
                           + (f" USING ({r['qual']})" if r["qual"] else "") + (f" WITH CHECK ({r['with_check']})" if r["with_check"] else ""))
                    conn.exec_driver_sql(sql.replace("%", "%%"))
                if hole:
                    conn.execute(text(f'CREATE POLICY hole ON sep."{t}" {hole[1]}'))
                conn.execute(text(f'SET LOCAL ROLE "{APP_ROLE}"'))
                yield t, names, conn
            finally:
                tx.rollback()


def _seen(conn, t: str, names: list[str]) -> set[tuple[str, str | None]]:
    return {tuple(r) for r in conn.execute(text(f'SELECT DISTINCT tenant_id, {"brand_id" if "brand_id" in names else "NULL"} FROM sep."{t}"'))}


def _gaps(conn, t: str, names: list[str]) -> tuple[list[str], bool]:
    """What another client could do with this table, and whether a client reads its own row."""
    wrong, got, everyone = [], False, t in FOR_EVERYONE
    for tenant, brand in ((A, ""), (A, A1), (A, A2), (B, ""), (B, B1)):
        _claim(conn, tenant_id=tenant, brand_id=brand)
        seen = _seen(conn, t, names)
        got |= any(x[0] == tenant for x in seen)
        if not everyone and any(x[0] != tenant for x in seen):
            wrong.append(f"{t}: as {tenant}/{brand or '-'} rows of another client are read")
    _claim(conn)
    if not everyone and _seen(conn, t, names):
        wrong.append(f"{t}: rows are read without a client")
    _claim(conn, tenant_id=A, brand_id=A1)
    row = {"tenant_id": B, **({"brand_id": B1} if "brand_id" in names else {})}
    here = conn.begin_nested()
    try:
        conn.execute(text(f'INSERT INTO sep."{t}" ({", ".join(row)}) VALUES ({", ".join(":" + k for k in row)})'), row)
        wrong.append(f"{t}: a row for another client is written")
        here.rollback()
    except DBAPIError as e:
        here.rollback()
        if "row-level security" not in str(e):
            raise
    for sql in (f'UPDATE sep."{t}" SET tenant_id = tenant_id WHERE tenant_id = :b', f'DELETE FROM sep."{t}" WHERE tenant_id = :b'):
        if conn.execute(text(sql), {"b": B}).rowcount:
            wrong.append(f"{t}: a row of another client is changed or removed")
    return wrong, got


def test_no_client_reads_or_writes_a_row_of_another_client(admin_engine):
    wrong, tried, own = [], 0, 0
    for t, names, conn in _copies(admin_engine):
        found, shown = _gaps(conn, t, names)
        wrong, tried, own = wrong + found, tried + 1, own + shown
    assert wrong == [], "\n".join(wrong)
    print(f"separation: {tried} tables tried, {own} of them show their own rows")
    assert tried >= 250 and own >= tried * 0.9  # a wall that hides everything would prove nothing


@pytest.mark.parametrize(("rule", "found"), [
    ("FOR SELECT USING (true)", "rows of another client are read"), ("FOR INSERT WITH CHECK (true)", "a row for another client is written"),
    ("FOR ALL USING (true)", "is changed or removed")])
def test_a_wall_with_a_gap_is_found(admin_engine, rule, found):
    copies = _copies(admin_engine, ("daily_plans", rule))
    t, names, conn = next(copies)
    try:
        assert any(found in w for w in _gaps(conn, t, names)[0])
    finally:
        copies.close()


def test_a_person_with_chosen_brands_reads_no_row_of_another_brand(admin_engine):
    wrong, tried, own = [], 0, 0
    for t, names, conn in _copies(admin_engine):
        if "brand_id" not in names:
            continue
        tried += 1
        got: set = set()
        for brand in ("", A1):
            _claim(conn, tenant_id=A, brand_id=brand, access_scope="on", access_brands=A1, access_named=A1)
            got |= _seen(conn, t, names)
        own += (A, A1) in got
        if got - {(A, A1)}:
            wrong.append(f"{t}: {sorted(map(str, got - {(A, A1)}))}")
        _claim(conn, tenant_id=A, access_scope="on")  # nothing was given to this person
        if _seen(conn, t, names):
            wrong.append(f"{t}: rows are read without any brand")
    assert wrong == [], "\n".join(wrong)
    print(f"separation: {tried} tables with a brand tried, {own} of them show the chosen brand")
    assert tried >= 150 and own >= tried * 0.9


def test_a_view_has_the_rights_of_whoever_asks(admin_engine):
    """A view with the rights of its owner would be a door around the walls of its tables."""
    with admin_engine.connect() as conn:
        views = conn.execute(text("SELECT c.relname, coalesce(array_to_string(c.reloptions, ','), '') FROM pg_class c JOIN pg_namespace n ON n.oid ="
                                  " c.relnamespace WHERE n.nspname = 'public' AND c.relkind IN ('v', 'm') AND NOT EXISTS (SELECT 1 FROM pg_depend d"
                                  " WHERE d.objid = c.oid AND d.deptype = 'e')")).all()
    assert {"counted_visits", "counted_pages"} <= {v for v, _ in views}
    assert [v for v, options in views if "security_invoker=true" not in options] == []


if __name__ == "__main__":  # the list for a run by name
    print("\n".join(f"{name}.py::{t}" for files in PROOFS.values() for name, tests in files.items() for t in tests))

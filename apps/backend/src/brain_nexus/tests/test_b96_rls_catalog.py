"""B9-6: catalog-wide tenant isolation proof (throwaway DB at head).

Enumerates EVERY table in the public schema (so tables added by any later migration are covered automatically)
and asserts: RLS enabled AND forced, at least one policy, every policy's USING and WITH CHECK carry the tenant
predicate, the table has a ``tenant_id`` column, and the application role can neither TRUNCATE (bypasses RLS) nor
own any table. The only exemptions are listed below with a reason; an exempt table pins the app role's exact privileges.
"""

from sqlalchemy import text

from brain_nexus.config.settings import APP_ROLE, OWNER_ROLE

TENANT_PREDICATE = "current_setting('app.tenant_id'"

# Documented exemptions (no tenant data). Adding an entry here needs a reviewer-visible reason. Value: (reason,
# the exact privilege set the app role may hold on it).
RLS_EXEMPT = {
    "alembic_version": ("migration bookkeeping (schema revision only); no tenant data", set()),
    "kill_switches": ("operator-wide fail-closed switches (global/tenant/brand/provider/platform/worker); the app may only "
                      "READ them, changes are owner/operator actions", {"SELECT"}),
    # Mission 45 (0112): when this database was made or put back; no client data. Read only through restore_state().
    "restore_marks": ("marks of the database itself (made here, or put back from a backup)", set()),
}
# Reviewed policies that legitimately do not use the tenant predicate (0013 identity). Value: (cmd, roles that the
# policy applies to, a fragment that must be in USING). Anything else without the tenant predicate fails.
POLICY_EXCEPTIONS = {
    # Identity rows are cross-tenant by nature: a user sees itself (issuer+subject claim) or users that share a
    # membership visible to it (tenant_memberships is itself tenant-predicated). Inserts only for its own identity.
    ("users", "users_visible"): ("ALL", "{public}", "current_setting('app.oidc_subject'"),
    # Session lookup by token digest, restricted to the OWNER role (used only via the SECURITY DEFINER function
    # auth_session_lookup); the app role can never use this policy.
    ("auth_sessions", "auth_sessions_digest_lookup"): ("SELECT", "{" + OWNER_ROLE + "}", "app.session_digest"),
    # Mission 37 (0023): the plan catalogue is platform-owned and holds no tenant data (no prices: PENDING_OWNER).
    # Every client may read it; only a platform-admin transaction (``app.platform_admin=on``, set by
    # core.clients.claim after require_platform_admin) may insert or update it.
    ("subscription_plans", "subscription_plans_read"): ("SELECT", "{public}", "true"),
    ("subscription_plans", "subscription_plans_write"): ("INSERT", "{public}", "app.platform_admin"),
    ("subscription_plans", "subscription_plans_update"): ("UPDATE", "{public}", "app.platform_admin"),
    # Mission 38 (0029, replaces 0023 tenants_platform_read): owner-role-only SELECT used solely inside the
    # SECURITY DEFINER directory functions (admin fields only, gated on the platform-admin claim); the application
    # role can never use it (same pattern as auth_sessions_digest_lookup).
    ("tenants", "tenants_platform_directory"): ("SELECT", "{" + OWNER_ROLE + "}", "app.platform_directory"),
    # Mission 39 (0032): the YouTube quota is per Google Cloud project, so the daily total spans tenants. Owner-role
    # only SELECT used solely inside the SECURITY DEFINER function youtube_quota_project_usage (returns sums, never
    # rows); the application role can never use it (same pattern as tenants_platform_directory).
    ("youtube_quota_ledger", "youtube_quota_ledger_project_total"): ("SELECT", "{" + OWNER_ROLE + "}",
                                                                    "app.quota_project_total"),
    # Mission 44 (0051): work a stopped worker left behind is found across tenants. Owner-role only SELECTs, switched on
    # solely inside the SECURITY DEFINER functions production_runs_to_hand_over and publication_jobs_to_look_up, which
    # return ids (tenant, brand, record) and no content; the worker then opens each record in its own tenant scope.
    # Mission 45 (0069): places for automated work are shared by all clients. Owner-role only SELECT, switched on solely inside
    # the SECURITY DEFINER function automation_load, which returns counts per priority and names no client.
    ("automation_runs", "automation_runs_load"): ("SELECT", "{" + OWNER_ROLE + "}", "app.automation_load"),
    ("brain_executions", "brain_executions_production_relay"): ("SELECT", "{" + OWNER_ROLE + "}", "app.production_relay"),
    ("publication_jobs", "publication_jobs_lookup"): ("SELECT", "{" + OWNER_ROLE + "}", "app.publication_lookup"),
    ("publication_job_events", "publication_job_events_lookup"): ("SELECT", "{" + OWNER_ROLE + "}",
                                                                  "app.publication_lookup"),
    # Mission 47 (0127): the same switch, for the functions of the publisher worker that find uploads that are due, uploads that were begun
    # and connected channels (application_uploads_due, application_uploads_open, standing_authorizations_open, youtube_channels_to_read). They return ids and no content.
    **{(t, f"{t}_lookup"): ("SELECT", "{" + OWNER_ROLE + "}", "app.publication_lookup")
       for t in ("manual_releases", "upload_authorizations", "upload_authorization_ends", "application_uploads", "youtube_connections",
                 "channel_connections")},  # Mission 48 (0137): the same for a connected Telegram channel or Facebook Page (channel_connections_to_read)
    # Mission 45 (0079): fed knowledge that waits for a worker is found across tenants. Owner-role only SELECT used solely
    # inside the SECURITY DEFINER function knowledge_feed_waiting, which returns ids and no content (as in 0051 above).
    ("knowledge_feed_jobs", "knowledge_feed_jobs_relay"): ("SELECT", "{" + OWNER_ROLE + "}", "app.knowledge_feed_relay"),
    # Mission 48 (0136; PROPOSED ADR-0089): parts of the company research that wait for a worker are found across tenants. Owner-role only SELECTs used
    # solely inside the SECURITY DEFINER functions ci_waiting, ci_due and ci_model_waiting: client, brand and number of the record, no content.
    **{(t, f"{t}_relay"): ("SELECT", "{" + OWNER_ROLE + "}", "app.ci_relay") for t in ("ci_profiles", "ci_jobs", "ci_batches", "ci_sources", "ci_model_orders")},
    # Mission 41 Lane D (0042; operator-approved beyond RC4, OP-05): the Industry/Category/Subcategory/Niche taxonomy
    # is a platform-owned catalogue (names, slugs, keywords; never client data), like the plan catalogue above. Every
    # client may read it (a client's usable subtree comes from its own tenant-predicated authorizations, and the
    # niche-selection policy walks it with taxonomy_lineage); insert and update stay tenant-predicated (operator
    # tenant) AND need the platform-admin claim. Rows are never deleted (trigger + no grant).
    ("taxonomy_nodes", "taxonomy_nodes_read"): ("SELECT", "{public}", "true"),
    # Mission 44 (0050; PROPOSED ADR-0072): the spending limits of the development testing mode count the whole
    # installation. Owner-role only SELECT used solely inside SECURITY DEFINER functions that return sums or refusal
    # codes, never rows; the application role sees its own client only (same pattern as youtube_quota_ledger above).
    ("development_ledger", "development_ledger_installation"): ("SELECT", "{" + OWNER_ROLE + "}", "app.development_total"),
    # Mission 44 (0056; PROPOSED ADR-0074): the credits of the one ElevenLabs account are shared by the installation. Owner-role
    # only SELECTs used solely inside the SECURITY DEFINER function provider_credits, which returns sums, never rows.
    ("provider_requests", "provider_requests_credits"): ("SELECT", "{" + OWNER_ROLE + "}", "app.provider_credits"),
    ("provider_credit_readings", "provider_credit_readings_credits"): ("SELECT", "{" + OWNER_ROLE + "}",
                                                                       "app.provider_credits"),
    # 0056: ElevenLabs' public list of speech models (names, limits, factors); no client data.
    ("provider_speech_models", "provider_speech_models_read"): ("SELECT", "{public}", "true"),
    # Mission 44 (0057): the word groups of the search (words of a language, no client data). Everyone reads them; insert and
    # update stay with the operator tenant's platform administrator.
    ("search_terms", "search_terms_read"): ("SELECT", "{public}", "true"),
    # 0057: the registry of embedding models has no client. Owner-role only INSERT used solely inside the SECURITY DEFINER
    # function register_embedding_space, which needs a live authorization of a named owner; the application role has no grant.
    ("memory_embedding_spaces", "memory_embedding_spaces_register"): ("INSERT", "{" + OWNER_ROLE + "}", "true"),
    # Mission 44 (0059; PROPOSED ADR-0075): one manual release is open in the whole installation, so an expired one of
    # another client must be found. Owner-role only SELECT used solely inside the SECURITY DEFINER function
    # manual_releases_expire, which returns nothing and changes each row in the scope of its own client.
    ("manual_releases", "manual_releases_sweep"): ("SELECT", "{" + OWNER_ROLE + "}", "app.manual_release_sweep"),
    # Mission 45 (0065): which tables a deletion of a client erases or keeps, and why (names of tables, no client data). Everyone
    # reads it; nobody has a grant to write it: only migrations do.
    ("privacy_rules", "privacy_rules_read"): ("SELECT", "{public}", "true"),
    # Mission 45 (0119): how long events are kept is one rule for the installation. Owner-role only SELECT used solely inside the SECURITY
    # DEFINER function event_keeping_clear, which returns counts for the caller's own client, never the row.
    ("event_keeping", "event_keeping_rule"): ("SELECT", "{" + OWNER_ROLE + "}", "app.event_keeping"),
    ("development_shutdowns", "development_shutdowns_installation"): ("SELECT", "{" + OWNER_ROLE + "}",
                                                                      "app.development_total"),
    # Mission 45 (0068): a stop of the whole installation concerns every client, so everyone may read that it exists. The
    # rows name no client; the API leaves out the reason and the person. Writing stays with the platform administrator.
    ("work_pauses", "work_pauses_everyone"): ("SELECT", "{public}", "'global'"),
    # Mission 47 (0134; PROPOSED ADR-0087): the same for a platform that is closed for the whole installation. Those rows name no client; the
    # API leaves out the reason and the person for everybody but the platform administrator.
    ("platform_switches", "platform_switches_everyone"): ("SELECT", "{public}", "'installation'"),
    # Mission 45 (0062): the spending limits of real client work count against the same wallets as the development tests. Owner-role
    # only SELECTs used solely inside SECURITY DEFINER functions: they return the caller's own sums (client_spend_used filters by the
    # caller's client), refusal codes, or whether a record number exists; never rows. The functions that return rows are not granted.
    **{(t, f"{t}_installation"): ("SELECT", "{" + OWNER_ROLE + "}", "app.development_total")
       for t in ("client_spend_approvals", "client_paid_runs", "client_paid_run_ends", "client_spend_ledger", "studio_records")},
    # Mission 45 (0125; PROPOSED ADR-0078): whether two people opened real content on this server concerns every order of every client.
    # Owner-role only SELECTs of the platform's own records, used solely inside SECURITY DEFINER functions: they return refusal codes, the
    # number and the ceilings of the approval in force, or sums; never a row, a name or a client. The one that reads both tables is not granted.
    **{(t, f"{t}_installation"): ("SELECT", "{" + OWNER_ROLE + "}", "app.development_total")
       for t in ("generation_activations", "release_decisions")},
    # Mission 47 (0129): whether a part of the amendment is in force is asked for every client. Owner-role only SELECT, switched on solely
    # inside the SECURITY DEFINER function amendment_accepted, which returns the acceptance and no person.
    ("amendment_acceptances", "amendment_acceptances_installation"): ("SELECT", "{" + OWNER_ROLE + "}", "app.amendments"),
    # Mission 47 (0131; PROPOSED ADR-0082): an open critical incident of any client holds the releases of the whole server. Owner-role only SELECT used
    # solely inside the SECURITY DEFINER function release_incidents: it returns whether one is open and when the newest began, never a row or a client.
    ("guardian_incidents", "guardian_incidents_release"): ("SELECT", "{" + OWNER_ROLE + "}", "app.release_look"),
    # Mission 47 (0128; PROPOSED ADR-0079): the budgets of the Super Admin count every real order of the installation. Owner-role only SELECTs used solely
    # inside SECURITY DEFINER functions: refusal codes for everybody; sums only for the platform's own organization; never rows.
    **{(t, f"{t}_installation"): ("SELECT", "{" + OWNER_ROLE + "}", "app.development_total") for t in ("spend_reservations", "spend_ledger", "spending_budgets",
                                                                                                                      "spending_stops", "provider_price_lists", "provider_price_ceilings")},
    # the one row such a function writes: a price list of this installation that was not on record yet; no client, no person
    ("provider_price_lists", "provider_price_lists_seen"): ("INSERT", "{" + OWNER_ROLE + "}", "app.development_total"),
    # Mission 47 (0126): one Cloudinary account and one record of its limits serve the installation. Owner-role only SELECTs, switched on
    # solely inside the SECURITY DEFINER functions media_store_used and media_store_problems: two sums or refusal codes, never rows.
    **{(t, "media_store_total"): ("SELECT", "{" + OWNER_ROLE + "}", "app.media_store_total") for t in ("media_store_activations", "staging_usage_records")},
}
# Mission 45 (0067): the one RESTRICTIVE policy. PostgreSQL ANDs it with the permissive ones, so it can only hide rows (brands
# that are not open to a person), never show one of another client. Value: (cmd, roles, a fragment that must be in USING).
RESTRICTIVE = {"access_scope": ("SELECT", "{public}", "current_setting('app.access_scope'")}
TENANT_COLUMN_EXEMPT = {"users": "identity table; tenancy via tenant_memberships",
                        "subscription_plans": "platform-owned plan catalogue (Mission 37); no tenant data",
                        "privacy_rules": "names of tables and what a deletion does with them (Mission 45); no tenant data"}


def _tables(c) -> dict[str, tuple[bool, bool, str]]:
    return {r[0]: (r[1], r[2], r[3]) for r in c.execute(text(
        "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, pg_get_userbyid(c.relowner)"
        " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
        " WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')")).all()}


def test_every_table_has_forced_rls_or_a_documented_exemption(admin_engine):
    with admin_engine.connect() as c:
        tables = _tables(c)
    assert len(tables) >= 40, sorted(tables)  # sanity: the catalog query really sees the schema
    missing = sorted(t for t, (rls, force, _o) in tables.items() if t not in RLS_EXEMPT and not (rls and force))
    assert missing == [], f"tables without ENABLE+FORCE ROW LEVEL SECURITY: {missing}"
    assert set(RLS_EXEMPT) <= set(tables), "stale exemption entries"


def test_every_rls_table_has_tenant_column_and_tenant_predicate_policies(admin_engine):
    with admin_engine.connect() as c:
        tables = _tables(c)
        cols = {r[0] for r in c.execute(text(
            "SELECT table_name FROM information_schema.columns"
            " WHERE table_schema = 'public' AND column_name = 'tenant_id'")).all()}
        pols: dict[str, list[tuple]] = {}
        narrowing: list[tuple] = []
        for t, name, roles, qual, check, cmd, kind in c.execute(text(
                "SELECT tablename, policyname, roles::text, qual, with_check, cmd, permissive FROM pg_policies"
                " WHERE schemaname = 'public'")).all():
            if kind == "RESTRICTIVE":
                narrowing.append((t, name, roles, qual, check, cmd))
            else:
                pols.setdefault(t, []).append((name, roles, qual, check, cmd))
    problems = [f"{t}.{name}: unknown restrictive policy ({cmd}, {roles}, {qual!r})" for t, name, roles, qual, check, cmd in narrowing
                if name not in RESTRICTIVE or (cmd, roles) != RESTRICTIVE[name][:2] or RESTRICTIVE[name][2] not in (qual or "") or check]
    # it stands on every table with rows of a brand: a table added later must not forget it (``apply_access_scope()``)
    with admin_engine.connect() as c:
        of_brands = {r[0] for r in c.execute(text("SELECT c.table_name FROM information_schema.columns c JOIN information_schema.tables t"
                                                  " USING (table_schema, table_name) WHERE c.table_schema = 'public' AND c.column_name ="
                                                  " 'brand_id' AND t.table_type = 'BASE TABLE'"))}
    problems += [f"{t}: no access_scope policy (end the migration with SELECT apply_access_scope())"
                 for t in sorted(of_brands - set(RLS_EXEMPT) - {x[0] for x in narrowing})]
    for t in sorted(set(tables) - set(RLS_EXEMPT)):
        if t not in cols and t not in TENANT_COLUMN_EXEMPT:
            problems.append(f"{t}: no tenant_id column")
        if not pols.get(t):
            problems.append(f"{t}: RLS without any policy")
        for name, roles, qual, check, cmd in pols.get(t, []):
            exc = POLICY_EXCEPTIONS.get((t, name))
            if exc is not None:
                if (cmd, roles) != exc[:2] or exc[2] not in (qual or "") + (check or ""):
                    problems.append(f"{t}.{name}: reviewed exception changed ({cmd}, {roles}, {qual!r})")
                continue
            # A permissive policy without the tenant predicate would OR-widen visibility across tenants.
            if cmd in ("ALL", "SELECT", "UPDATE", "DELETE") and (qual is None or TENANT_PREDICATE not in qual):
                problems.append(f"{t}.{name}: USING lacks the tenant predicate ({qual!r})")
            if cmd in ("ALL", "INSERT", "UPDATE") and check is not None and TENANT_PREDICATE not in check:
                problems.append(f"{t}.{name}: WITH CHECK lacks the tenant predicate ({check!r})")
    assert problems == [], "\n".join(problems)


def test_app_role_owns_nothing_cannot_truncate_and_exempt_tables_are_ungranted(admin_engine):
    with admin_engine.connect() as c:
        tables = _tables(c)
        truncatable = [t for t in tables if c.execute(
            text("SELECT has_table_privilege(:r, :t, 'TRUNCATE')"), {"r": APP_ROLE, "t": f"public.{t}"}).scalar()]
        exempt_grants = {t: {p for p in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
                             if c.execute(text("SELECT has_table_privilege(:r, :t, :p)"),
                                          {"r": APP_ROLE, "t": f"public.{t}", "p": p}).scalar()}
                         for t in RLS_EXEMPT}
    assert {o for (_r, _f, o) in tables.values()} == {OWNER_ROLE}
    assert truncatable == [], f"TRUNCATE bypasses RLS; app role holds it on {truncatable}"
    assert exempt_grants == {t: allowed for t, (_why, allowed) in RLS_EXEMPT.items()}, exempt_grants


def test_security_definer_functions_are_owned_by_owner_role_and_pin_search_path(admin_engine):
    # SECURITY DEFINER runs as the owner (bypassing nothing: the owner is NOBYPASSRLS and RLS is forced), but an
    # unpinned search_path would let a caller shadow objects. Every such function must pin it.
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT p.proname, pg_get_userbyid(p.proowner), coalesce(array_to_string(p.proconfig, ','), '')"
            " FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
            " WHERE n.nspname = 'public' AND p.prosecdef")).all()
    bad = [r for r in rows if r[1] != OWNER_ROLE or "search_path=" not in r[2]]
    assert bad == [], bad

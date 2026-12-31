"""Shared by the Mission 44 tests: records that by design cannot be deleted are taken out of the throwaway database."""

from __future__ import annotations

import hashlib
import json
import uuid
from contextlib import contextmanager
from datetime import date, timedelta

import pytest
from sqlalchemy import text


STUDIO = ("studio_selections", "studio_favourites", "studio_rights", "studio_collection_clients", "studio_collection_items",
          "studio_collections")
M45 = ("spending_budget_waits", "spending_budget_notices", "spending_budgets", "spending_stops", "provider_price_ceilings", "provider_price_lists", "client_spend_ledger", "client_paid_run_ends", "client_paid_runs", "client_spend_approvals", "paid_start_codes", "generation_activations", "provider_credential_checks", "provider_credentials")
M47_FINANCE = ("trading_signal_events", "trading_signals", "finance_record_events", "finance_records")  # migration 0130
DEVELOPMENT = ("development_ledger", "development_shutdowns", "development_authorizations")
CONTENT = ("broadcast_plans", "content_passport_approvals", "content_passports", "content_relations", "content_correction_items", "content_corrections",
           "delivery_profiles", "native_versions", "quality_ratings", "quality_examples", "quality_thresholds", "content_feedback", "content_derived", "quality_rubrics",
           "search_observations", "search_runs", "search_connectors", "studio_receipts")  # Mission 45, migration 0070

GUARDIAN = ("guardian_end_items", "guardian_endings", "guardian_deliveries", "guardian_receivers",
            "guardian_incident_events", "guardian_incidents", "guardian_balances", "guardian_destination_checks", "guardian_asset_blocks", "guardian_asset_events", "guardian_assets", "guardian_measurements",
            "guardian_alert_events", "guardian_alerts", "provider_plan_waits", "provider_plan_records", "connector_records", "event_keeping")  # Mission 45
PLANS = ("prompt_trial_pieces", "prompt_trial_events", "prompt_trials", "prompt_model_tests", "brand_planning_decisions", "brand_planning_entries")  # Mission 45, 0088
AUTOMATIC = ("release_run_events", "release_runs", "release_candidate_events", "release_candidates", "release_policies")  # Mission 47, 0131
RELEASES = ("release_events", "release_decisions", "release_records")
UPLOADS = ("application_uploads", "routine_approvals", "publishing_policies", "upload_authorization_ends", "upload_authorizations")  # Mission 47, 0127
COMPANY = ("ci_usage", "ci_model_orders", "ci_gaps", "ci_relations", "ci_entities", "ci_facts", "ci_document_versions", "ci_documents", "ci_batches", "ci_jobs",
           "ci_sources", "ci_profile_versions", "ci_profiles")  # Mission 48, 0136
CHANNELS = ("channel_readings", "channel_sends", "channel_oauth_sessions", "channel_connections")  # Mission 48, 0137


def drop_file_leftovers(c) -> None:
    """What still speaks of a file whose record a test took away. With the triggers off nothing goes along by itself, and a database
    with such rows cannot be restored from its own backup."""
    for t in ("media_asset_events", "media_storage_objects", "media_rights_decisions", "media_asset_holds", "media_asset_scopes"):
        c.execute(text(f"DELETE FROM {t} x WHERE NOT EXISTS (SELECT 1 FROM media_assets a WHERE a.asset_id = x.asset_id)"))


@contextmanager
def cleared_build(engine, tenant: str, brand: str, places: list[tuple[str, str]]):
    """A server on which named people cleared the installed build for these places (property, platform); without it a server
    lets nothing go live (Mission 45, ``core.release_records``). The build, the people and the proofs are made up; so is the look at the
    official rules of these platforms, without which nothing goes live either (Mission 46)."""
    from brain_nexus.core import release_manifest as RM

    sha, mp = hashlib.sha256(uuid.uuid4().bytes).hexdigest(), pytest.MonkeyPatch()
    ids = [uuid.uuid4() for _ in places]
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for i, (prop, platform) in zip(ids, places, strict=True):
            c.execute(text(
                "INSERT INTO release_records (release_id, tenant_id, name, scope_tenant, scope_brand, scope_property, platform, builder, qa,"
                " human, expires_at, state, manifest_sha256, created_by, started_at, ended_at) VALUES (:i, 'platform-operator', 'Cleared for"
                " tests', :t, :b, :p, :pl, 'cleared-builder', 'cleared-qa', 'cleared-human', now() + interval '2 days', 'passed', :m,"
                " 'cleared-builder', now(), now())"), {"i": i, "t": tenant, "b": brand, "p": prop, "pl": platform, "m": sha})
            for gate, by in (("T19", "cleared-qa"), ("T47", "cleared-human")):
                c.execute(text(
                    "INSERT INTO release_decisions (tenant_id, scope_tenant, release_id, gate, decision, manifest_sha256, evidence_sha256,"
                    " evidence_name, intent, decided_by) VALUES ('platform-operator', :t, :i, :g, 'GO', :m, :e, 'made up report',"
                    " 'only for tests', :by)"),
                    {"t": tenant, "i": i, "g": gate, "m": sha, "e": hashlib.sha256(f"{i}{gate}".encode()).hexdigest(), "by": by})
    rules = [e for platform in sorted({x for _, x in places}) for e in record_rules(engine, tenant, brand, platform)]
    mp.setattr(RM, "status", lambda: {"state": "VALID", "text": "", "manifest": {"manifest_sha256": sha}, "signed_at": None, "key_id": None})
    try:
        yield
    finally:
        mp.undo()
        forget_rules(engine, rules)
        with engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            for t in ("release_decisions", "release_records"):
                c.execute(text(f"DELETE FROM {t} WHERE release_id = ANY(:i)"), {"i": ids})


def looked(**kw) -> dict:
    """A look at the rules of a platform, made up."""
    today = date.today()
    return {"source_url": "https://www.whatsapp.com/legal/channels-guidelines", "looked_on": today.isoformat(), "sha256": "a" * 64,
            "until": (today + timedelta(days=60)).isoformat(), "follows": "A made up conclusion, only for tests.", **kw}


def record_rules(engine, tenant: str, brand: str, platform: str, *, minutes_ago: int = 0, decision: str | None = "APPROVED", topics=("content", "tools"), **kw) -> list:
    """What one person recorded about the official rules of a platform and another one approved (Mission 46, G46-01). Made up."""
    ids = [uuid.uuid4() for _ in topics]
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for e, topic in zip(ids, topics, strict=True):
            c.execute(text("INSERT INTO registry_entries (entry_id, tenant_id, brand_id, registry, subject_key, action, value, author_id, author_role,"
                           " author_human, synthetic, entry_sha256, created_at) VALUES (:e, :t, :b, 'platform_rules', :k, 'RECORD', CAST(:v AS jsonb), 'rules-reader',"
                           " 'publisher', true, false, :h, now() - make_interval(mins => :m))"),
                      {"e": e, "t": tenant, "b": brand, "k": f"{platform}:{topic}", "v": json.dumps(looked(**kw)), "h": "0" * 64, "m": minutes_ago})
            if decision:
                c.execute(text("INSERT INTO registry_reviews (review_id, tenant_id, brand_id, entry_id, decision, reviewer_id, reviewer_role, reviewer_human,"
                               " synthetic, created_at) VALUES (:r, :t, :b, :e, :d, 'rules-checker', 'sandbox_approver', true, false, now() - make_interval(mins => :m))"),
                          {"r": uuid.uuid4(), "t": tenant, "b": brand, "e": e, "d": decision, "m": minutes_ago})
    return ids


def forget_rules(engine, ids: list) -> None:
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("registry_reviews", "registry_entries"):
            c.execute(text(f"DELETE FROM {t} WHERE entry_id = ANY(:i)"), {"i": ids})


def record_connector(engine, key: str, *, may=("read",), until=None, decision: str | None = "APPROVED"):
    """What one administrator recorded about a connector and another one approved (Mission 46, T07). Made up."""
    i = uuid.uuid4()
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES ('platform-operator', 'platform-operator') ON CONFLICT DO NOTHING"))
        c.execute(text("INSERT INTO connector_records (record_id, tenant_id, connector_id, kind, may, what, terms_url, terms_read_on, terms, until, person_name, recorded_by)"
                       " VALUES (:i, 'platform-operator', :k, 'record', :m, 'made up, only for tests', 'https://terms.example/', :d, 'made up, only for tests', :u, 'Test Person', 'record-writer')"),
                  {"i": i, "k": key, "m": list(may), "d": date.today() - timedelta(days=9), "u": until or date.today() + timedelta(days=60)})
        if decision:
            c.execute(text("INSERT INTO connector_records (tenant_id, connector_id, kind, of_record, outcome, reason, person_name, recorded_by) VALUES"
                           " ('platform-operator', :k, 'review', :i, :o, 'only for tests', 'Second Person', 'record-checker')"), {"k": key, "i": i, "o": decision})
    return i


def forget_connectors(engine) -> None:
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM connector_records"))


def record_look(engine, tenant: str, brand: str, url: str, *, decision: str | None = "APPROVED", **kw):
    """What a person saw on a phone at the page as it was read last, approved by another one (Mission 46, CA44-C121). Made up."""
    e = uuid.uuid4()
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        digest = c.execute(text("SELECT detail->>'look' FROM guardian_measurements WHERE tenant_id=:t AND measure='page_content' AND detail->>'brand_id'=:b AND"
                                " detail->>'url'=:u ORDER BY measured_at DESC, seq DESC LIMIT 1"), {"t": tenant, "b": brand, "u": url}).scalar_one()
        v = {"looked_on": date.today().isoformat(), "page_sha256": digest, "device": "A made up phone", "notice": "seen", "touch": "easy", "form": "no_form", "thanks": "no_form", **kw}
        c.execute(text("INSERT INTO registry_entries (entry_id, tenant_id, brand_id, registry, subject_key, action, value, author_id, author_role, author_human,"
                       " synthetic, entry_sha256) VALUES (:e, :t, :b, 'page_look', :k, 'RECORD', CAST(:v AS jsonb), 'page-looker', 'publisher', true, false, :h)"),
                  {"e": e, "t": tenant, "b": brand, "k": url, "v": json.dumps(v), "h": "0" * 64})
        if decision:
            c.execute(text("INSERT INTO registry_reviews (review_id, tenant_id, brand_id, entry_id, decision, reviewer_id, reviewer_role, reviewer_human, synthetic)"
                           " VALUES (:r, :t, :b, :e, :d, 'look-checker', 'sandbox_approver', true, false)"), {"r": uuid.uuid4(), "t": tenant, "b": brand, "e": e, "d": decision})
    return e


COMMERCIAL = ("billing_case_decisions", "billing_cases", "shared_cost_shares", "shared_costs", "plan_terms", "credit_price_versions",
              "usage_price_locks", "payment_events", "payment_intents", "client_invoice_events", "client_invoices",
              "client_subscription_events", "client_subscriptions", "privacy_requests", "legal_holds", "signup_requests")


def drop_commercial_rows(c) -> None:
    """Rows that make the 0065 downgrade refuse. ``c``: a transaction whose triggers are off."""
    if c.execute(text("SELECT to_regclass('client_subscriptions')")).scalar() is None:
        return
    for t in COMMERCIAL:
        c.execute(text(f"DELETE FROM {t}"))
    if c.execute(text("SELECT to_regclass('price_decisions')")).scalar() is not None:  # 0089
        for t in ("price_decisions", "brand_credit_limits"):
            c.execute(text(f"DELETE FROM {t}"))
        for t in ("usage_rate_cards", "usage_fx_records"):
            c.execute(text(f"DELETE FROM {t} WHERE needs_second AND tenant_id='platform-operator'"))
        c.execute(text("DELETE FROM usage_invoice_entries WHERE charge IS NOT NULL"))
    for t in ("credit_ledger_entries", "credit_reservations", "credit_wallets"):
        c.execute(text(f"DELETE FROM {t} WHERE brand_id IS NULL"))
    c.execute(text("DELETE FROM usage_records WHERE source='PROVIDER_GATEWAY' OR replaces IS NOT NULL"))


def approve_waiting(db, settings) -> int:
    """A second administrator approves every price, rate and shared cost that waits (0089). Everything is synthetic."""
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.clients import claim
    from brain_nexus.core.commercial import second
    from brain_nexus.core.contracts import Scope

    p = Principal(actor_id="m45-second", roles=frozenset({"platform_admin"}), human=True,
                  scope=Scope(tenant_id="platform-operator", brand_id=None, property_id=None))
    n = 0
    for kind in second.KINDS:
        with db.scoped("platform-operator") as conn:
            claim(conn, "platform-operator", platform=True)
            waiting = [r for r, s in second.states(conn, kind, p).items() if s["state"] == "waiting"]
        for ref in sorted(waiting, key=lambda r: int(r.rsplit(":", 1)[-1]) if r.rsplit(":", 1)[-1].isdigit() else 0):  # the oldest version first
            second.SecondPerson(db, settings).decide(p, {"kind": kind, "ref": ref, "outcome": "APPROVED", "person_name": "Second Example Person",
                                                         "reason": "an example of a test"})
            n += 1
    return n


def _visit_events(c) -> str | None:
    """The table of the events of visits: other files of the same run go below the migration that renames it (0094)."""
    return next((t for t in ("visit_events", "conversion_events") if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar() is not None), None)


def drop_publishing_facts(c) -> None:
    """What the 0086 and 0092 downgrades refuse to lose (inside a transaction with the triggers off)."""
    if c.execute(text("SELECT to_regclass('unknown_results')")).scalar() is None:
        return
    c.execute(text("DELETE FROM unknown_results"))
    if c.execute(text("SELECT to_regclass('visit_pages')")).scalar():  # 0100
        c.execute(text("DELETE FROM visit_pages"))
    if c.execute(text("SELECT to_regclass('visit_opt_outs')")).scalar():  # 0098
        c.execute(text("DELETE FROM visit_opt_outs"))
    c.execute(text(f"DELETE FROM {_visit_events(c)} WHERE kind = 'qualified'"))
    c.execute(text("DELETE FROM registry_reviews WHERE entry_id IN (SELECT entry_id FROM registry_entries WHERE registry IN ('visit_rule', 'made_public', 'next_step', 'discovery', 'audience', 'origin', 'platform_rules', 'playlist', 'page_look'))"))
    c.execute(text("DELETE FROM registry_entries WHERE registry IN ('visit_rule', 'made_public', 'next_step', 'discovery', 'audience', 'origin', 'platform_rules', 'playlist', 'page_look')"))
    c.execute(text("UPDATE channel_schedule_config SET quiet_from = NULL, quiet_to = NULL WHERE quiet_from IS NOT NULL"))
    if c.execute(text("SELECT to_regclass('youtube_video_viewing')")).scalar():
        c.execute(text("DELETE FROM youtube_video_viewing"))


def drop_m45_conversions(engine) -> None:
    """Journeys, sources and events: append-only, and the 0071 downgrade refuses while one exists."""
    with engine.begin() as c:
        if (events := _visit_events(c)) is None:
            return
        c.execute(text("SET LOCAL session_replication_role = replica"))
        drop_publishing_facts(c)
        for t in (events, "measured_accounts" if events == "visit_events" else "callback_accounts"):
            c.execute(text(f"DELETE FROM {t}"))
        c.execute(text("DELETE FROM registry_reviews WHERE entry_id IN (SELECT entry_id FROM registry_entries WHERE registry IN ('callback_source', 'journey'))"))
        c.execute(text("DELETE FROM registry_entries WHERE registry IN ('callback_source', 'journey')"))


def forget_ai_use(c) -> None:
    """The 0116 downgrade refuses while a person's answer about AI use is recorded; tests of older migrations go below it (``conftest``)."""
    if c.execute(text("SELECT 1 FROM information_schema.columns WHERE table_name = 'knowledge_sources' AND column_name = 'ai_use'")).scalar():
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("research_sources", "research_items", "knowledge_sources", "knowledge_entries", "client_intelligence_items", "shared_knowledge_items"):
            c.execute(text(f"UPDATE {t} SET ai_use = 'unknown', ai_use_by = NULL, ai_use_at = NULL, ai_use_note = NULL WHERE ai_use <> 'unknown'"))


def forget_decisions(c, of: str = "shared-test-fixture") -> None:
    """The same for 0124 (records of the shared fixture ``of`` only) and 0126. Their guards are proven with a decision of ``guard-...``, which stays."""
    c.execute(text("SET LOCAL session_replication_role = replica"))
    for t, whose in (("work_exceptions", "actor_id = :a"), ("media_store_activations", "actor_id NOT LIKE 'guard-%'"), ("compliance_notices", "actor_id NOT LIKE 'guard-%'")):
        if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar():
            c.execute(text(f"DELETE FROM {t} WHERE {whose}"), {"a": of} if ":a" in whose else {})


def drop_guarded_rows(c) -> None:
    """The remaining rows that a way down between 0119 and 0050 refuses to lose. ``c``: a transaction whose triggers are off."""
    for t in ("interface_key_days", "interface_messages", "interface_targets", "interface_keys",  # 0103, 0096
              "restore_hold_decisions", "restore_holds", "content_archive_events", "owner_decisions"):  # 0112, 0078, 0052
        if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar() is not None:
            c.execute(text(f"DELETE FROM {t}"))
    c.execute(text("DELETE FROM youtube_analytics_snapshots"))  # 0071: the platform may repeat a figure
    c.execute(text("UPDATE social_accounts SET authorization_state = 'revoked' WHERE authorization_state = 'authorized'"))  # 0064
    if c.execute(text("SELECT to_regclass('content_strategies')")).scalar() is not None:  # 0057
        c.execute(text("DELETE FROM semantic_vectors WHERE NOT synthetic"))
    c.execute(text("DELETE FROM brain_execution_events WHERE kind = 'step_leased'"))  # 0051 checks every row on the way up


def drop_m44_rows(engine, *, keep: tuple[str, ...] = ()) -> None:
    """Every migration refuses to drop records, and the files of one run share a database: each round trip takes the rows of other files
    out first, whatever ran before it. ``keep``: the records whose own refusal the calling test proves."""
    drop_m45_conversions(engine)
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        drop_commercial_rows(c)
        drop_guarded_rows(c)
        if c.execute(text("SELECT to_regclass('piece_takeovers')")).scalar() is not None:  # 0068
            c.execute(text("DELETE FROM content_revisions WHERE kind = 'manual_edit'"))
        if c.execute(text("SELECT to_regclass('knowledge_entries')")).scalar() is not None:  # Mission 45: the library (0079)
            for t in ("client_intelligence_items", "shared_knowledge_items"):
                c.execute(text(f"DELETE FROM knowledge_chunks WHERE item_id IN (SELECT item_id FROM {t} WHERE entry_id IS NOT NULL)"))
                c.execute(text(f"DELETE FROM {t} WHERE entry_id IS NOT NULL"))
            c.execute(text("DELETE FROM shared_knowledge_items WHERE source_kind = 'promotion' AND promotion_id IS NULL"))  # 0121
            for t in ("knowledge_tries", "knowledge_feed_jobs", "knowledge_entry_versions", "knowledge_entries"):
                c.execute(text(f"DELETE FROM {t}"))
        c.execute(text("DELETE FROM registry_reviews WHERE entry_id IN (SELECT entry_id FROM registry_entries WHERE registry = 'metric')"))
        c.execute(text("DELETE FROM registry_entries WHERE registry = 'metric'"))
        if c.execute(text("SELECT to_regclass('member_access_grants')")).scalar() is not None:  # 0067; 0104 refuses to go back while there is one
            c.execute(text("UPDATE properties SET kind = 'generic' WHERE kind = 'adjacent'"))
        for t in ("reseller_client_notes", "reseller_clients", "reseller_look_records", "reseller_looks", "resellers", "role_change_events", "role_changes", "plan_step_events", "priority_question_ends", "priority_questions", "daily_plans", "plan_forecasts", "media_asset_scopes", "channel_profiles", "channel_format_settings", "work_pauses", "piece_takeovers", "piece_control_events", "work_assignments", "brand_places",
                  *AUTOMATIC, *RELEASES, *GUARDIAN, "access_refusals", "published_reviews", "role_judgements", "role_evaluations", *PLANS, *M45, *M47_FINANCE, "competitor_notes", "platform_admin_requests", "incident_acknowledgements", "voice_pronunciations", "content_strategies", "client_provider_choices", "provider_request_links", *STUDIO, *DEVELOPMENT, *CONTENT):
            if t not in keep and c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar() is not None:
                c.execute(text(f"DELETE FROM {t}"))
        if c.execute(text("SELECT to_regclass('knowledge_sources')")).scalar() is not None:  # Mission 48: 0136 knows one collector more
            c.execute(text("UPDATE knowledge_sources SET collector='website_fetch' WHERE collector='company_research'"))
        if c.execute(text("SELECT to_regclass('topic_queue')")).scalar() is not None:  # Mission 48: 0138
            c.execute(text("DELETE FROM topic_queue"))
        for t in (*COMPANY, *CHANNELS, *UPLOADS, "platform_switches", "manual_release_decisions", "manual_releases"):  # 0059, 0064: a release that another file recorded; 0134
            if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar() is not None:
                c.execute(text(f"DELETE FROM {t}"))
        if c.execute(text("SELECT to_regclass('channel_sends')")).scalar() is not None:  # 0137: a right for one of its two platforms
            c.execute(text("DELETE FROM media_rights_decisions WHERE uses && ARRAY['telegram', 'facebook']"))
        if c.execute(text("SELECT to_regclass('provider_credit_readings')")).scalar() is not None:
            c.execute(text("UPDATE provider_requests SET credits_reserved=NULL, credits_used=NULL WHERE credits_reserved IS NOT NULL"))
            for t in ("provider_credit_readings", "provider_speech_models", "provider_library_voices"):
                c.execute(text(f"DELETE FROM {t}"))
        if c.execute(text("SELECT to_regclass('provider_people')")).scalar() is not None:  # what ``desk`` took in
            c.execute(text("DELETE FROM provider_people WHERE person_id IN ('look_1', 'v_en', 'v_hi')"))
            for t in ("provider_selection_versions", "provider_selection_rules"):
                c.execute(text(f"DELETE FROM {t}"))
        c.execute(text("DELETE FROM provider_activation_records WHERE kind = 'BILLING_APPROVE' AND"
                       " max_microcredits > 5000000"))

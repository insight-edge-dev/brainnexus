"""Shared by the Mission 44 tests: records that by design cannot be deleted are taken out of the throwaway database."""

from __future__ import annotations

from sqlalchemy import text


STUDIO = ("studio_selections", "studio_favourites", "studio_rights", "studio_collection_clients", "studio_collection_items",
          "studio_collections")
M45 = ("client_spend_ledger", "client_paid_run_ends", "client_paid_runs", "client_spend_approvals", "paid_start_codes")
DEVELOPMENT = ("development_ledger", "development_shutdowns", "development_authorizations")

GUARDIAN = ("guardian_end_items", "guardian_endings", "guardian_deliveries", "guardian_receivers",
            "guardian_incident_events", "guardian_incidents", "guardian_balances", "guardian_destination_checks", "guardian_asset_blocks", "guardian_asset_events", "guardian_assets", "guardian_measurements",
            "guardian_alert_events", "guardian_alerts")  # Mission 45
RELEASES = ("release_events", "release_decisions", "release_records")


def drop_m45_conversions(engine) -> None:
    """Journeys, sources and events: append-only, and the 0071 downgrade refuses while one exists."""
    with engine.begin() as c:
        if c.execute(text("SELECT to_regclass('conversion_events')")).scalar() is None:
            return
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("conversion_events", "callback_accounts"):
            c.execute(text(f"DELETE FROM {t}"))
        c.execute(text("DELETE FROM registry_reviews WHERE entry_id IN (SELECT entry_id FROM registry_entries WHERE registry IN ('callback_source', 'journey'))"))
        c.execute(text("DELETE FROM registry_entries WHERE registry IN ('callback_source', 'journey')"))


def drop_m44_rows(engine) -> None:
    """The 0050 downgrade refuses while such rows exist, and other files of the same run go below it."""
    drop_m45_conversions(engine)
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        if c.execute(text("SELECT to_regclass('piece_takeovers')")).scalar() is not None:  # 0068
            c.execute(text("DELETE FROM content_revisions WHERE kind = 'manual_edit'"))
        if c.execute(text("SELECT to_regclass('knowledge_entries')")).scalar() is not None:  # Mission 45: the library (0079)
            for t in ("client_intelligence_items", "shared_knowledge_items"):
                c.execute(text(f"DELETE FROM knowledge_chunks WHERE item_id IN (SELECT item_id FROM {t} WHERE entry_id IS NOT NULL)"))
                c.execute(text(f"DELETE FROM {t} WHERE entry_id IS NOT NULL"))
            for t in ("knowledge_tries", "knowledge_feed_jobs", "knowledge_entry_versions", "knowledge_entries"):
                c.execute(text(f"DELETE FROM {t}"))
        for t in ("work_pauses", "piece_takeovers", "piece_control_events", "work_assignments", "brand_places",
                  *RELEASES, *GUARDIAN, *M45, "competitor_notes", "platform_admin_requests", "incident_acknowledgements", "voice_pronunciations", "content_strategies", "client_provider_choices", "provider_request_links", *STUDIO, *DEVELOPMENT):
            if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar() is not None:
                c.execute(text(f"DELETE FROM {t}"))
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

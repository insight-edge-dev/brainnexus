"""Shared by the Mission 44 tests: records that by design cannot be deleted are taken out of the throwaway database."""

from __future__ import annotations

from sqlalchemy import text


STUDIO = ("studio_selections", "studio_favourites", "studio_rights", "studio_collection_clients", "studio_collection_items",
          "studio_collections")
M45 = ("client_spend_ledger", "client_paid_run_ends", "client_paid_runs", "client_spend_approvals", "paid_start_codes")
DEVELOPMENT = ("development_ledger", "development_shutdowns", "development_authorizations")


COMMERCIAL = ("billing_case_decisions", "billing_cases", "shared_cost_shares", "shared_costs", "plan_terms", "credit_price_versions",
              "usage_price_locks", "payment_events", "payment_intents", "client_invoice_events", "client_invoices",
              "client_subscription_events", "client_subscriptions", "privacy_requests", "legal_holds", "signup_requests")


def drop_commercial_rows(c) -> None:
    """Rows that make the 0065 downgrade refuse. ``c``: a transaction whose triggers are off."""
    if c.execute(text("SELECT to_regclass('client_subscriptions')")).scalar() is None:
        return
    for t in COMMERCIAL:
        c.execute(text(f"DELETE FROM {t}"))
    for t in ("credit_ledger_entries", "credit_reservations", "credit_wallets"):
        c.execute(text(f"DELETE FROM {t} WHERE brand_id IS NULL"))
    c.execute(text("DELETE FROM usage_records WHERE source='PROVIDER_GATEWAY' OR replaces IS NOT NULL"))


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
        drop_commercial_rows(c)
        if c.execute(text("SELECT to_regclass('knowledge_entries')")).scalar() is not None:  # Mission 45: the library (0079)
            for t in ("client_intelligence_items", "shared_knowledge_items"):
                c.execute(text(f"DELETE FROM knowledge_chunks WHERE item_id IN (SELECT item_id FROM {t} WHERE entry_id IS NOT NULL)"))
                c.execute(text(f"DELETE FROM {t} WHERE entry_id IS NOT NULL"))
            for t in ("knowledge_tries", "knowledge_feed_jobs", "knowledge_entry_versions", "knowledge_entries"):
                c.execute(text(f"DELETE FROM {t}"))
        for t in (*M45, "competitor_notes", "platform_admin_requests", "incident_acknowledgements", "voice_pronunciations", "content_strategies", "client_provider_choices", "provider_request_links", *STUDIO, *DEVELOPMENT):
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

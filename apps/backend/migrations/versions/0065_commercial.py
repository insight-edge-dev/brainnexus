"""Mission 45, build plan T29-T43 (sandbox, pre-T00; commercially switched off): what the supplier costs, what a client's
plan allows and what it has used. No row here is a real invoice, payment or price: every client document is
``simulated`` by CHECK, no table can hold card data, and the owner's figures are missing until a named person enters them.

Operator records (tenant = the platform operator; read and written only with the platform-administrator claim):
``shared_costs`` + ``shared_cost_shares``  a cost that belongs to several clients, split once; weights sum to one and shares to
    the whole amount (checked at commit). A new split replaces an old one by a new row.
``billing_cases`` + ``billing_case_decisions``  an invoice of a provider that differs from what was measured, for a person.
``credit_price_versions``  what a credit costs and what each kind of piece uses. A version never changes and never
    applies backwards.
``plan_terms``  versioned terms of a plan (price, included credits, trial, grace, rollover, features, add-ons).
    The supplier's rates, exchange rates and invoices use the tables of 0008, stored for the operator.
Client records (forced RLS on the client):
``usage_price_locks``  the exchange rate and supplier rate that were first used for an order; a later rate changes nothing.
``client_subscriptions`` + events  one live subscription per client, a fixed state machine, the terms as agreed.
``client_invoices`` + events  drafts and issued documents; an issued one never changes, a correction is a credit note.
``payment_intents`` + ``payment_events``  the boundary to a payment gateway: signed, once per event.
``privacy_requests``, ``legal_holds``  export and deletion of a client's data. ``privacy_rules`` says for every table whether a
    deletion erases it or why its rows stay; ``privacy_erase`` is the only way to erase, and checks the approved request,
    the waiting period, the legal holds and the archived client itself.
``signup_requests``  (operator) somebody who wants to become a client; a platform administrator decides.

``usage_records`` (0008) learns lines that the provider gateway writes about its own orders; ``replaces`` names the line
    whose place a later one takes.

The credit wallet of 0009 is extended, not duplicated: a wallet without a brand is the client's own (contract K20 allows
it), with the entries ``adjustment`` and ``expiry``. Triggers close a reservation when its run ends, so every way a run
can end gives the credits back or uses them exactly once.

Revision ID: 0065_commercial
Revises: 0074_release_records
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0065_commercial"
down_revision = "0074_release_records"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
OPERATOR = f"({TENANT} AND current_setting('app.platform_admin', true) = 'on')"
WHO = "text NOT NULL CHECK (length(btrim({0})) BETWEEN 1 AND 128)"
WHY = "text NOT NULL CHECK (length(btrim({0})) BETWEEN 3 AND 500)"
CURRENCY = "text NOT NULL CHECK (currency ~ '^[A-Z]{3}$')"
PIPELINES = "ARRAY['whatsapp', 'static', 'carousel', 'shorts', 'longform']"

OPERATOR_TABLES = ("shared_costs", "shared_cost_shares", "billing_cases", "billing_case_decisions", "credit_price_versions",
                   "plan_terms", "signup_requests")
CLIENT_TABLES = ("usage_price_locks", "client_subscriptions", "client_subscription_events", "client_invoices",
                 "client_invoice_events", "payment_intents", "payment_events", "privacy_requests", "legal_holds")
CHANGEABLE = ("client_subscriptions", "client_invoices", "payment_intents", "privacy_requests", "signup_requests")

DDL = f"""
-- ---- suppliers -----------------------------------------------------------------------------------------------------
CREATE TABLE shared_costs (
  cost_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 3 AND 200),
  category text NOT NULL CHECK (category IN ('subscription', 'compute', 'storage', 'research', 'other')),
  provider_id text NULL CHECK (provider_id ~ '^[a-z][a-z0-9_-]{{0,63}}$'),
  amount_micro bigint NOT NULL CHECK (amount_micro > 0),
  currency {CURRENCY},
  inr_micropaisa bigint NULL CHECK (inr_micropaisa >= 0),
  fx_id text NULL,
  period_start date NOT NULL,
  period_end date NOT NULL,
  basis text NOT NULL CHECK (basis IN ('EQUAL', 'USAGE', 'WEIGHTS', 'NOT_SHARED_YET')),
  source_ref text NOT NULL CHECK (length(btrim(source_ref)) BETWEEN 3 AND 300),
  example boolean NOT NULL,
  replaces uuid NULL UNIQUE REFERENCES shared_costs(cost_id),
  reason {WHY.format('reason')},
  recorded_by {WHO.format('recorded_by')},
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (period_end >= period_start)
);
CREATE TABLE shared_cost_shares (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  cost_id uuid NOT NULL REFERENCES shared_costs(cost_id),
  client_id text NOT NULL REFERENCES tenants(tenant_id),
  weight numeric(20, 12) NOT NULL CHECK (weight >= 0 AND weight <= 1),
  share_micro bigint NOT NULL CHECK (share_micro >= 0),
  share_inr_micropaisa bigint NULL CHECK (share_inr_micropaisa >= 0),
  PRIMARY KEY (cost_id, client_id)
);
CREATE FUNCTION shared_costs_add_up() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE c shared_costs%ROWTYPE; n bigint; w numeric; s numeric; i numeric;
BEGIN
  SELECT * INTO c FROM shared_costs WHERE cost_id = NEW.cost_id;
  SELECT count(*), sum(weight), sum(share_micro), sum(share_inr_micropaisa) INTO n, w, s, i
    FROM shared_cost_shares WHERE cost_id = NEW.cost_id;
  IF c.basis = 'NOT_SHARED_YET' THEN
    IF n > 0 THEN RAISE EXCEPTION 'SHARED_COST: a cost that is not shared yet has no shares'; END IF;
  ELSIF n = 0 OR w <> 1 OR s <> c.amount_micro OR (c.inr_micropaisa IS NOT NULL AND i IS DISTINCT FROM c.inr_micropaisa) THEN
    RAISE EXCEPTION 'SHARED_COST: the weights must sum to one and the shares to the whole amount';
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER shared_costs_add_up AFTER INSERT ON shared_costs DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION shared_costs_add_up();
CREATE CONSTRAINT TRIGGER shared_cost_shares_add_up AFTER INSERT ON shared_cost_shares DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION shared_costs_add_up();

CREATE TABLE billing_cases (
  case_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NOT NULL,
  invoice_id text NOT NULL,
  invoice_state_sha256 text NOT NULL CHECK (invoice_state_sha256 ~ '^[0-9a-f]{{64}}$'),
  currency {CURRENCY},
  kind text NOT NULL CHECK (kind IN ('MATCH', 'DIFFERENCE', 'NOT_COMPARABLE')),
  invoiced_micro bigint NULL,
  measured_micro bigint NULL,
  estimated_micro bigint NULL,
  unknown_orders integer NOT NULL CHECK (unknown_orders >= 0),
  booked_micro bigint NOT NULL DEFAULT 0,
  difference_micro bigint NULL,
  owner_role text NOT NULL DEFAULT 'billing_owner' CHECK (owner_role = 'billing_owner'),
  opened_by {WHO.format('opened_by')},
  opened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, provider_id, invoice_id, invoice_state_sha256, currency),
  CHECK ((kind = 'NOT_COMPARABLE') = (difference_micro IS NULL)),
  CHECK (kind <> 'MATCH' OR difference_micro = 0)
);
CREATE TABLE billing_case_decisions (
  decision_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  case_id uuid NOT NULL REFERENCES billing_cases(case_id),
  outcome text NOT NULL CHECK (outcome IN ('INVOICE_ACCEPTED', 'ASKED_PROVIDER', 'EXPLAINED')),
  adjustment_micro bigint NULL,
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  reason {WHY.format('reason')},
  decided_by {WHO.format('decided_by')},
  decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((outcome = 'INVOICE_ACCEPTED') = (adjustment_micro IS NOT NULL))
);
CREATE UNIQUE INDEX billing_case_decisions_final ON billing_case_decisions (case_id) WHERE outcome <> 'ASKED_PROVIDER';

-- ---- prices and plans ----------------------------------------------------------------------------------------------
CREATE TABLE credit_price_versions (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  version integer NOT NULL CHECK (version >= 1),
  status text NOT NULL CHECK (status IN ('EXAMPLE', 'OWNER_SET')),
  currency {CURRENCY},
  credit_price_micropaisa bigint NOT NULL CHECK (credit_price_micropaisa > 0),
  credit_basis_micropaisa bigint NULL CHECK (credit_basis_micropaisa > 0),
  charges jsonb NOT NULL CHECK (jsonb_typeof(charges) = 'object' AND charges ?& {PIPELINES}
    AND (SELECT_CHARGES)),
  effective_from timestamptz NOT NULL,
  rolls_back_to integer NULL,
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  reason {WHY.format('reason')},
  recorded_by {WHO.format('recorded_by')},
  recorded_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, version),
  FOREIGN KEY (tenant_id, rolls_back_to) REFERENCES credit_price_versions (tenant_id, version),
  CHECK (currency = 'INR'),
  CHECK (effective_from >= recorded_at)
);
CREATE TABLE plan_terms (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  plan_id text NOT NULL REFERENCES subscription_plans(plan_id),
  version integer NOT NULL CHECK (version >= 1),
  terms jsonb NOT NULL CHECK (jsonb_typeof(terms) = 'object'),
  status text NOT NULL CHECK (status IN ('EXAMPLE', 'OWNER_SET')),
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  reason {WHY.format('reason')},
  recorded_by {WHO.format('recorded_by')},
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, plan_id, version)
);

-- ---- a client's costs, subscription and documents ------------------------------------------------------------------
CREATE TABLE usage_price_locks (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  request_id uuid NOT NULL REFERENCES provider_requests(request_id),
  kind text NOT NULL CHECK (kind IN ('FX', 'RATE')),
  ref text NOT NULL CHECK (length(ref) BETWEEN 1 AND 300),
  currency {CURRENCY},
  rate numeric(24, 9) NULL CHECK (rate > 0),
  amount_micro bigint NULL CHECK (amount_micro >= 0),
  example boolean NOT NULL,
  locked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, request_id, kind),
  CHECK ((kind = 'FX') = (rate IS NOT NULL)),
  CHECK ((kind = 'RATE') = (amount_micro IS NOT NULL))
);

CREATE TABLE client_subscriptions (
  subscription_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  plan_id text NOT NULL REFERENCES subscription_plans(plan_id),
  plan_version integer NOT NULL,
  terms jsonb NOT NULL CHECK (jsonb_typeof(terms) = 'object'),
  charges jsonb NOT NULL CHECK (jsonb_typeof(charges) = 'object'),
  price_version integer NOT NULL,
  billing_period text NOT NULL CHECK (billing_period IN ('month', 'year')),
  state text NOT NULL CHECK (state IN ('draft', 'trial', 'active', 'grace', 'suspended', 'expired')),
  period_no integer NOT NULL DEFAULT 0 CHECK (period_no >= 0),
  anchor timestamptz NULL,
  period_start timestamptz NULL,
  period_end timestamptz NULL,
  grace_until timestamptz NULL,
  payment_needed boolean NOT NULL DEFAULT false,
  ends_at_period_end boolean NOT NULL DEFAULT false,
  after_end text NOT NULL DEFAULT 'STOP' CHECK (after_end IN ('STOP', 'GO_ON')),
  next_plan jsonb NULL CHECK (jsonb_typeof(next_plan) = 'object'),
  add_ons jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(add_ons) = 'array'),
  simulated boolean NOT NULL DEFAULT true CHECK (simulated),
  version integer NOT NULL DEFAULT 0,
  created_by {WHO.format('created_by')},
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (period_end > period_start),
  CHECK (state = 'draft' OR (period_start IS NOT NULL AND period_end IS NOT NULL)),
  CHECK (state <> 'grace' OR grace_until IS NOT NULL)
);
CREATE UNIQUE INDEX client_subscriptions_one_live ON client_subscriptions (tenant_id) WHERE state <> 'expired';
CREATE FUNCTION client_subscriptions_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.subscription_id, NEW.tenant_id, NEW.created_by, NEW.created_at) IS DISTINCT FROM
     (OLD.subscription_id, OLD.tenant_id, OLD.created_by, OLD.created_at) OR NEW.version <> OLD.version + 1
     OR NEW.period_no < OLD.period_no THEN
    RAISE EXCEPTION 'client_subscriptions: identity, history and version order are fixed';
  END IF;
  IF OLD.state = 'expired' THEN  -- only whether the client may work without a subscription can still be decided
    IF (to_jsonb(NEW) - ARRAY['after_end', 'version', 'updated_at']) IS DISTINCT FROM
       (to_jsonb(OLD) - ARRAY['after_end', 'version', 'updated_at']) THEN
      RAISE EXCEPTION 'client_subscriptions: an ended subscription never changes';
    END IF;
  ELSIF NEW.state <> OLD.state AND NOT (CASE OLD.state
      WHEN 'draft' THEN NEW.state IN ('trial', 'active', 'expired')
      WHEN 'trial' THEN NEW.state IN ('active', 'grace', 'suspended', 'expired')
      WHEN 'active' THEN NEW.state IN ('grace', 'suspended', 'expired')
      WHEN 'grace' THEN NEW.state IN ('active', 'suspended', 'expired')
      WHEN 'suspended' THEN NEW.state IN ('active', 'expired') ELSE false END) THEN
    RAISE EXCEPTION 'client_subscriptions: % -> % is not allowed', OLD.state, NEW.state;
  END IF;
  NEW.updated_at := clock_timestamp();
  RETURN NEW;
END $$;
CREATE TRIGGER client_subscriptions_guard BEFORE UPDATE ON client_subscriptions
  FOR EACH ROW EXECUTE FUNCTION client_subscriptions_guard();
CREATE TABLE client_subscription_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  subscription_id uuid NOT NULL REFERENCES client_subscriptions(subscription_id),
  version integer NOT NULL,
  event text NOT NULL CHECK (event ~ '^[a-z][a-z_]{{2,40}}$'),
  from_state text NULL,
  to_state text NOT NULL,
  happened_at timestamptz NOT NULL,
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  actor_id {WHO.format('actor_id')},
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX client_subscription_events_of ON client_subscription_events (tenant_id, seq);

CREATE TABLE client_invoices (
  invoice_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  subscription_id uuid NULL REFERENCES client_subscriptions(subscription_id),
  kind text NOT NULL CHECK (kind IN ('INVOICE', 'CREDIT_NOTE')),
  corrects uuid NULL REFERENCES client_invoices(invoice_id),
  status text NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'ISSUED', 'DISCARDED')),
  number text NULL CHECK (number ~ '^SIM-(INV|CN)-[0-9]{{4}}-[0-9]{{5}}$'),
  period_key text NULL,
  period_start timestamptz NULL,
  period_end timestamptz NULL,
  currency {CURRENCY},
  price_version integer NULL,
  lines jsonb NOT NULL CHECK (jsonb_typeof(lines) = 'array' AND jsonb_array_length(lines) BETWEEN 1 AND 100),
  net_paisa bigint NOT NULL CHECK (net_paisa >= 0),
  tax_rate_percent numeric(7, 4) NULL CHECK (tax_rate_percent BETWEEN 0 AND 100),
  tax_note text NULL CHECK (length(tax_note) BETWEEN 3 AND 300),
  tax_paisa bigint NULL CHECK (tax_paisa >= 0),
  total_paisa bigint NULL,
  due_on date NULL,
  simulated boolean NOT NULL DEFAULT true CHECK (simulated),
  created_by {WHO.format('created_by')},
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  issued_by text NULL,
  issued_at timestamptz NULL,
  UNIQUE (tenant_id, number),
  CHECK ((kind = 'CREDIT_NOTE') = (corrects IS NOT NULL)),
  CHECK ((tax_rate_percent IS NULL) = (tax_paisa IS NULL) AND (tax_rate_percent IS NULL OR tax_note IS NOT NULL)),
  CHECK (total_paisa IS NOT DISTINCT FROM net_paisa + tax_paisa),
  CHECK ((status = 'ISSUED') = (number IS NOT NULL AND issued_by IS NOT NULL AND issued_at IS NOT NULL))
);
CREATE UNIQUE INDEX client_invoices_one_per_period ON client_invoices (tenant_id, period_key)
  WHERE period_key IS NOT NULL AND status <> 'DISCARDED';
CREATE FUNCTION client_invoices_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status <> 'DRAFT' THEN
    RAISE EXCEPTION 'client_invoices: an issued or discarded document never changes; correct it with a credit note';
  END IF;
  IF (NEW.invoice_id, NEW.tenant_id, NEW.kind, NEW.corrects, NEW.created_by, NEW.created_at) IS DISTINCT FROM
     (OLD.invoice_id, OLD.tenant_id, OLD.kind, OLD.corrects, OLD.created_by, OLD.created_at) THEN
    RAISE EXCEPTION 'client_invoices: the identity of a document is fixed';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER client_invoices_guard BEFORE UPDATE ON client_invoices
  FOR EACH ROW EXECUTE FUNCTION client_invoices_guard();
CREATE TABLE client_invoice_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  invoice_id uuid NOT NULL REFERENCES client_invoices(invoice_id),
  event text NOT NULL CHECK (event IN ('drafted', 'changed', 'discarded', 'issued', 'payment_waiting', 'payment_failed',
                                       'paid', 'credited')),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  actor_id {WHO.format('actor_id')},
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX client_invoice_events_of ON client_invoice_events (invoice_id, seq);
CREATE UNIQUE INDEX client_invoice_paid_once ON client_invoice_events (invoice_id) WHERE event = 'paid';

-- No column for a card, an account number or a payer: a gateway keeps those.
CREATE TABLE payment_intents (
  intent_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  invoice_id uuid NOT NULL REFERENCES client_invoices(invoice_id),
  gateway text NOT NULL CHECK (gateway = 'stand-in'),
  gateway_ref text NOT NULL CHECK (length(gateway_ref) BETWEEN 8 AND 200),
  amount_paisa bigint NOT NULL CHECK (amount_paisa > 0),
  currency {CURRENCY},
  state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'failed', 'succeeded', 'cancelled')),
  attempt integer NOT NULL CHECK (attempt BETWEEN 1 AND 20),
  simulated boolean NOT NULL DEFAULT true CHECK (simulated),
  created_by {WHO.format('created_by')},
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (gateway, gateway_ref),
  UNIQUE (invoice_id, attempt)
);
CREATE UNIQUE INDEX payment_intents_one_open ON payment_intents (invoice_id) WHERE state IN ('pending', 'succeeded');
CREATE FUNCTION payment_intents_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state <> 'pending' OR (to_jsonb(NEW) - 'state') IS DISTINCT FROM (to_jsonb(OLD) - 'state') THEN
    RAISE EXCEPTION 'payment_intents: only a pending payment can be closed, once';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER payment_intents_guard BEFORE UPDATE ON payment_intents
  FOR EACH ROW EXECUTE FUNCTION payment_intents_guard();
CREATE TABLE payment_events (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  gateway text NOT NULL,
  event_id text NOT NULL CHECK (length(event_id) BETWEEN 8 AND 200),
  type text NOT NULL,
  gateway_ref text NOT NULL,
  amount_paisa bigint NULL,
  currency text NULL,
  occurred_at timestamptz NOT NULL,
  body_sha256 text NOT NULL CHECK (body_sha256 ~ '^[0-9a-f]{{64}}$'),
  outcome text NOT NULL CHECK (outcome ~ '^[A-Z][A-Z_]{{2,40}}$'),
  simulated boolean NOT NULL DEFAULT true CHECK (simulated),
  received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (gateway, event_id)
);

-- ---- somebody wants to become a client --------------------------------------------------------------------------------
CREATE TABLE signup_requests (
  request_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  secret_sha256 text NOT NULL UNIQUE CHECK (secret_sha256 ~ '^[0-9a-f]{{64}}$'),
  company text NOT NULL CHECK (length(btrim(company)) BETWEEN 2 AND 200),
  website text NULL CHECK (length(website) <= 300),
  contact_name text NULL CHECK (length(btrim(contact_name)) BETWEEN 2 AND 120),
  contact_email text NULL CHECK (length(contact_email) BETWEEN 5 AND 254),
  brand_name text NOT NULL CHECK (length(btrim(brand_name)) BETWEEN 2 AND 200),
  answers jsonb NOT NULL CHECK (jsonb_typeof(answers) = 'object'),
  plan_id text NULL REFERENCES subscription_plans(plan_id),
  state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'approved', 'refused')),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  client_id text NULL REFERENCES tenants(tenant_id),
  accounts_proved boolean NULL,
  person_name text NULL,
  decision_reason text NULL CHECK (length(btrim(decision_reason)) BETWEEN 3 AND 500),
  decided_by text NULL,
  decided_at timestamptz NULL,
  CHECK ((state = 'waiting') = (decided_at IS NULL) AND (state = 'waiting' OR (decided_by IS NOT NULL AND decision_reason IS NOT NULL
         AND person_name IS NOT NULL))),
  CHECK ((state = 'approved') = (client_id IS NOT NULL) AND (state <> 'approved' OR accounts_proved)),
  CHECK (CASE WHEN state = 'refused' THEN contact_name IS NULL AND contact_email IS NULL
         ELSE contact_name IS NOT NULL AND contact_email IS NOT NULL END)
);
CREATE UNIQUE INDEX signup_requests_one_open ON signup_requests (lower(contact_email)) WHERE state = 'waiting';
CREATE FUNCTION signup_requests_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state <> 'waiting' OR (NEW.request_id, NEW.tenant_id, NEW.secret_sha256, NEW.company, NEW.brand_name, NEW.answers, NEW.created_at)
     IS DISTINCT FROM (OLD.request_id, OLD.tenant_id, OLD.secret_sha256, OLD.company, OLD.brand_name, OLD.answers, OLD.created_at) THEN
    RAISE EXCEPTION 'signup_requests: a decision is made once, and an application never changes';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER signup_requests_guard BEFORE UPDATE ON signup_requests
  FOR EACH ROW EXECUTE FUNCTION signup_requests_guard();

-- ---- a client's data -----------------------------------------------------------------------------------------------
CREATE TABLE legal_holds (
  entry_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  kind text NOT NULL CHECK (kind IN ('PLACED', 'LIFTED')),
  lifts uuid NULL UNIQUE REFERENCES legal_holds(entry_id),
  reason {WHY.format('reason')},
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  recorded_by {WHO.format('recorded_by')},
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((kind = 'LIFTED') = (lifts IS NOT NULL))
);
CREATE TABLE privacy_requests (
  request_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  kind text NOT NULL CHECK (kind IN ('EXPORT', 'DELETION')),
  state text NOT NULL CHECK (state IN ('requested', 'approved', 'refused', 'withdrawn', 'done')),
  reason {WHY.format('reason')},
  requested_by {WHO.format('requested_by')},
  requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  decided_by text NULL,
  decided_at timestamptz NULL,
  decision_reason text NULL CHECK (length(btrim(decision_reason)) BETWEEN 3 AND 500),
  not_before timestamptz NULL,
  keep_records_until date NULL,
  result jsonb NULL CHECK (jsonb_typeof(result) = 'object'),
  done_by text NULL,
  done_at timestamptz NULL,
  CHECK ((state IN ('approved', 'refused')) <= (decided_by IS NOT NULL AND decided_at IS NOT NULL)),
  CHECK ((state = 'done') = (done_at IS NOT NULL AND done_by IS NOT NULL AND result IS NOT NULL)),
  CHECK (kind <> 'DELETION' OR state NOT IN ('approved', 'done') OR (not_before IS NOT NULL AND decided_by <> requested_by))
);
CREATE UNIQUE INDEX privacy_requests_one_open ON privacy_requests (tenant_id, kind) WHERE state IN ('requested', 'approved');
CREATE FUNCTION privacy_requests_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state IN ('refused', 'withdrawn', 'done') OR (NEW.request_id, NEW.tenant_id, NEW.kind, NEW.reason, NEW.requested_by,
      NEW.requested_at) IS DISTINCT FROM (OLD.request_id, OLD.tenant_id, OLD.kind, OLD.reason, OLD.requested_by, OLD.requested_at)
     OR NOT (CASE OLD.state WHEN 'requested' THEN NEW.state IN ('approved', 'refused', 'withdrawn')
                                              OR (NEW.kind = 'EXPORT' AND NEW.state = 'done')
                           WHEN 'approved' THEN NEW.state IN ('withdrawn', 'done') ELSE false END) THEN
    RAISE EXCEPTION 'privacy_requests: % -> % is not allowed', OLD.state, NEW.state;
  END IF;
  IF NEW.kind = 'DELETION' AND NEW.state = 'done' AND (OLD.not_before > clock_timestamp() OR EXISTS (
      SELECT 1 FROM legal_holds h WHERE h.tenant_id = NEW.tenant_id AND h.kind = 'PLACED'
         AND NOT EXISTS (SELECT 1 FROM legal_holds x WHERE x.lifts = h.entry_id))) THEN
    RAISE EXCEPTION 'privacy_requests: a waiting period or a legal hold forbids the deletion';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER privacy_requests_guard BEFORE UPDATE ON privacy_requests
  FOR EACH ROW EXECUTE FUNCTION privacy_requests_guard();
"""
# a CHECK cannot hold a subquery: every charge must be a positive whole number of microcredits
DDL = DDL.replace("(SELECT_CHARGES)", "NOT jsonb_path_exists(charges, '$.* ? (@.type() != \"number\")')"
                                      " AND NOT jsonb_path_exists(charges, '$.* ? (@ < 1 || @ != @.floor())')")

# What a deletion does with every table that holds rows of a client. A table that is not named here is shown as "not decided"
# and stops the deletion, so that a later function cannot be forgotten silently.
ERASE = {
    "what the application remembers about the client": (
        "memory_feedback", "memory_revocations", "memory_chunk_reviews", "memory_embeddings", "memory_embedding_jobs", "memory_chunks",
        "memory_items", "memory_proposals", "semantic_vectors", "semantic_index_jobs", "semantic_queries", "content_index",
        "content_index_dirty", "search_terms", "context_handoffs", "derived_artifact_holds", "run_contexts", "learning_insight_decisions",
        "prompt_draft_events", "prompt_drafts"),
    "knowledge and research": (
        "client_intelligence_items", "knowledge_promotions", "knowledge_references", "knowledge_documents", "knowledge_chunks",
        "knowledge_collection_runs", "knowledge_sources", "brand_knowledge_grants", "research_items", "research_raw_evidence",
        "research_collections", "research_sources", "source_revocations", "competitor_sources", "competitors", "trend_signals",
        "intelligence_briefs", "learning_canary_samples", "learning_canaries", "learning_shadow_runs", "learning_proposals",
        "drift_alerts", "brand_niche_selections", "client_taxonomy_authorizations", "policy_impacts", "policy_versions",
        "registry_reviews", "registry_entries", "search_runs", "search_observations", "search_connectors", "knowledge_tries", "competitor_notes",
        "knowledge_feed_jobs", "knowledge_entry_versions", "knowledge_entries", "brand_claim_decisions", "brand_claims"),
    "content and how it was made": (
        "brain_execution_events", "recovery_claims", "content_revisions", "brain_executions", "content_calendar_entries",
        "calendar_events", "schedule_intents", "channel_schedule_config", "content_strategies", "client_content_requests",
        "brand_experiment_pieces", "brand_experiment_events", "brand_experiments", "channel_format_settings",
        "creative_briefs", "creative_dna_profiles", "creative_qc_reports", "voice_pronunciations", "automation_schedule_fires",
        "automation_runs", "automation_schedules", "automation_versions", "automations", "tasks", "idempotency_keys",
        "studio_selections", "studio_favourites", "studio_collection_clients", "studio_receipts", "studio_records", "api_replays", "provider_selection_versions",
        "provider_selection_rules", "client_provider_choices", "content_passport_approvals", "content_passports", "content_relations",
        "content_correction_items", "content_corrections", "delivery_profiles", "native_versions", "quality_ratings",
        "quality_examples", "quality_thresholds", "quality_rubrics", "piece_control_events", "piece_takeovers", "work_assignments",
        "work_pauses", "brand_places", "content_archive_events", "content_feedback", "content_derived", "creative_reference_events",
        "creative_references"),
    "files": (
        "media_asset_events", "media_asset_holds", "media_rights_decisions", "media_storage_objects", "media_upload_tasks",
        "media_assets", "media_job_events", "media_jobs", "video_webhook_events", "video_job_events", "video_jobs"),
    "connections to other services": (
        "platform_token_vault", "platform_oauth_states", "platform_receipts", "platform_work_orders", "platform_imports",
        "platform_channel_configs", "platform_config_events", "youtube_analytics_snapshots", "youtube_oauth_sessions",
        "youtube_upload_sessions", "youtube_connections", "whatsapp_gateway_accounts", "whatsapp_gateway_events",
        "whatsapp_gateway_kill_switches", "whatsapp_engine_leases", "provider_people", "provider_people_syncs",
        "provider_library_voices", "provider_speech_models", "conversion_events", "callback_accounts"),
    "people": (
        "client_invitation_attempts", "client_invitations", "client_team_members", "client_member_events", "client_notifications",
        "brand_takeovers", "auth_sessions", "member_access_grants"),
}
KEEP = {
    "proof of who did what; it cannot be changed and holds no content": (
        "audit_log", "approvals", "approval_signoffs", "owner_toggle_events", "tenant_memberships", "tenant_account_status",
        "tenant_lifecycle_events", "owner_decisions", "platform_admin_requests", "incident_acknowledgements", "manual_release_decisions",
        "revocation_tombstones", "revocation_reinstatements", "privacy_requests", "legal_holds", "signup_requests"),
    "what was published, and with whose approval": (
        "publication_jobs", "publication_job_events", "publish_records", "manual_releases", "whatsapp_send_ledger",
        "youtube_quota_ledger", "social_accounts", "property_destinations", "property_routes", "property_events", "guardian_endings",
        "guardian_end_items"),
    "accounts: credits, documents, orders and what they cost": (
        "credit_wallets", "credit_reservations", "credit_ledger_entries", "credit_price_book", "client_subscriptions",
        "client_subscription_events", "client_invoices", "client_invoice_events", "payment_intents", "payment_events",
        "usage_records", "usage_price_locks", "usage_escalations", "usage_rate_cards", "usage_fx_records", "usage_invoice_entries",
        "provider_requests", "provider_request_links", "spend_accounts", "spend_limits", "spend_reservations", "spend_ledger",
        "staging_usage_records", "staging_eval_authorizations", "staging_eval_controls", "development_authorizations",
        "development_ledger", "development_shutdowns", "provider_activation_records", "provider_catalogue_switch",
        "provider_credit_readings", "shared_costs", "shared_cost_shares", "billing_cases", "billing_case_decisions",
        "credit_price_versions", "plan_terms", "client_spend_approvals", "client_paid_runs", "client_paid_run_ends",
        "client_spend_ledger", "paid_start_codes"),
    "the name of the client and its brands, which the records above need": (
        "tenants", "brands", "properties", "client_entitlements", "internal_test_clients"),
    "belongs to the platform, not to a client": (
        "taxonomy_nodes", "taxonomy_node_versions", "shared_knowledge_items", "memory_embedding_spaces", "studio_collections",
        "studio_collection_items", "studio_rights", "guardian_alerts", "guardian_alert_events", "guardian_measurements",
        "guardian_assets", "guardian_asset_events", "guardian_asset_blocks", "guardian_destination_checks", "guardian_balances",
        "guardian_incidents", "guardian_incident_events", "guardian_receivers", "guardian_deliveries", "release_records",
        "release_decisions", "release_events"),
}
PRIVACY = """
CREATE TABLE privacy_rules (
  table_name text PRIMARY KEY CHECK (table_name ~ '^[a-z][a-z0-9_]{1,62}$'),
  rule text NOT NULL CHECK (rule IN ('ERASE', 'KEEP')),
  what text NOT NULL CHECK (length(what) BETWEEN 3 AND 200)
);
CREATE FUNCTION privacy_erase(p_request uuid, p_table text, p_count_only boolean) RETURNS jsonb
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE r privacy_requests%ROWTYPE; was text := coalesce(current_setting('app.brand_id', true), ''); by_brand boolean;
  b text; cond text; seen bigint := 0; gone bigint := 0; n bigint; one tid;
BEGIN
  SELECT * INTO r FROM privacy_requests WHERE request_id = p_request;
  IF NOT FOUND OR r.kind <> 'DELETION' OR r.tenant_id IS DISTINCT FROM current_setting('app.tenant_id', true) THEN
    RAISE EXCEPTION 'PRIVACY: there is no such request to delete';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM privacy_rules WHERE table_name = p_table AND rule = 'ERASE') THEN
    RAISE EXCEPTION 'PRIVACY: these records are not erased';
  END IF;
  IF NOT p_count_only AND (r.state <> 'approved' OR r.not_before > clock_timestamp()
      OR EXISTS (SELECT 1 FROM legal_holds h WHERE h.tenant_id = r.tenant_id AND h.kind = 'PLACED'
                 AND NOT EXISTS (SELECT 1 FROM legal_holds x WHERE x.lifts = h.entry_id))
      OR NOT EXISTS (SELECT 1 FROM tenants t WHERE t.tenant_id = r.tenant_id AND t.status = 'archived')) THEN
    RAISE EXCEPTION 'PRIVACY: not approved, still waiting, on legal hold, or the client is not archived';
  END IF;
  by_brand := EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass(p_table) AND attname = 'brand_id' AND NOT attisdropped);
  IF NOT p_count_only THEN
    EXECUTE format('ALTER TABLE %I DISABLE TRIGGER USER', p_table);
  END IF;
  FOR b IN SELECT '' UNION SELECT brand_id FROM brands WHERE tenant_id = r.tenant_id ORDER BY 1 LOOP
    CONTINUE WHEN b <> '' AND NOT by_brand;
    PERFORM set_config('app.brand_id', b, true);
    cond := CASE WHEN NOT by_brand THEN 'tenant_id = $1 AND $2 = $2' WHEN b <> '' THEN 'tenant_id = $1 AND brand_id = $2'
            ELSE 'tenant_id = $1 AND $2 = $2 AND (brand_id IS NULL OR brand_id NOT IN (SELECT brand_id FROM brands WHERE tenant_id = $1))' END;
    EXECUTE format('SELECT count(*) FROM %I WHERE %s', p_table, cond) INTO n USING r.tenant_id, b;
    seen := seen + n;
    CONTINUE WHEN p_count_only OR n = 0;
    BEGIN
      EXECUTE format('DELETE FROM %I WHERE %s', p_table, cond) USING r.tenant_id, b;
      GET DIAGNOSTICS n = ROW_COUNT;
      gone := gone + n;
    EXCEPTION WHEN foreign_key_violation THEN  -- something that stays still needs a row: every other row goes
      FOR one IN EXECUTE format('SELECT ctid FROM %I WHERE %s', p_table, cond) USING r.tenant_id, b LOOP
        BEGIN
          EXECUTE format('DELETE FROM %I WHERE ctid = $1', p_table) USING one;
          gone := gone + 1;
        EXCEPTION WHEN foreign_key_violation THEN NULL;
        END;
      END LOOP;
    END;
  END LOOP;
  IF NOT p_count_only THEN
    EXECUTE format('ALTER TABLE %I ENABLE TRIGGER USER', p_table);
  END IF;
  PERFORM set_config('app.brand_id', was, true);
  RETURN jsonb_build_object('rows', seen, 'erased', gone, 'left', seen - gone);
END $$;
REVOKE ALL ON FUNCTION privacy_erase(uuid, text, boolean) FROM PUBLIC;
"""

ENTRIES, HOLDS, WALLETS = "credit_ledger_entries", "credit_reservations", "credit_wallets"
WALLET = f"""
ALTER TABLE {WALLETS} ALTER COLUMN brand_id DROP NOT NULL;
ALTER TABLE {HOLDS} ALTER COLUMN brand_id DROP NOT NULL;
ALTER TABLE {ENTRIES} ALTER COLUMN brand_id DROP NOT NULL;
CREATE UNIQUE INDEX {WALLETS}_one_per_client ON {WALLETS} (tenant_id) WHERE brand_id IS NULL;
ALTER TABLE {WALLETS} ADD CONSTRAINT {WALLETS}_names CHECK (length(tenant_id) > 0 AND length(brand_id) > 0);
ALTER TABLE {HOLDS} ADD CONSTRAINT {HOLDS}_names CHECK (length(tenant_id) > 0 AND length(brand_id) > 0
    AND length(btrim(idempotency_key)) > 0);
ALTER TABLE {HOLDS} ADD COLUMN used_by_brand_id text NULL REFERENCES brands(brand_id);
ALTER TABLE {HOLDS} ADD COLUMN work_kind text NULL CHECK (work_kind IN ('automation_run', 'production_run'));
ALTER TABLE {HOLDS} ADD COLUMN pipeline text NULL CHECK (length(pipeline) BETWEEN 1 AND 40);
ALTER TABLE {HOLDS} ADD COLUMN price_version integer NULL CHECK (price_version >= 1);
ALTER TABLE {HOLDS} ADD CONSTRAINT {HOLDS}_client_work CHECK (brand_id IS NOT NULL
    OR (used_by_brand_id IS NOT NULL AND work_kind IS NOT NULL AND pipeline IS NOT NULL AND price_version IS NOT NULL));
ALTER TABLE {ENTRIES} ADD COLUMN grant_kind text NULL CHECK (grant_kind IN ('included', 'trial', 'promotional', 'add_on',
    'manual'));
ALTER TABLE {ENTRIES} ADD COLUMN expires_at timestamptz NULL;
ALTER TABLE {ENTRIES} ADD COLUMN expires_grant uuid NULL REFERENCES {ENTRIES}(transaction_id);
ALTER TABLE {ENTRIES} DROP CONSTRAINT {ENTRIES}_kind_check, DROP CONSTRAINT {ENTRIES}_consumed_delta_check,
  DROP CONSTRAINT {ENTRIES}_check;
ALTER TABLE {ENTRIES}
  ADD CONSTRAINT {ENTRIES}_kind_check CHECK (kind IN ('grant', 'reserve', 'settle', 'release', 'adjustment', 'expiry')),
  ADD CONSTRAINT {ENTRIES}_consumed_delta_check CHECK (consumed_delta >= 0 OR kind = 'adjustment'),
  ADD CONSTRAINT {ENTRIES}_check CHECK (CASE WHEN kind IN ('grant', 'expiry') THEN reservation_id IS NULL
      WHEN kind = 'adjustment' THEN true ELSE reservation_id IS NOT NULL END),
  ADD CONSTRAINT {ENTRIES}_adjustment CHECK (kind <> 'adjustment' OR (reserved_delta = 0 AND CASE
      WHEN reservation_id IS NOT NULL THEN granted_delta = 0 AND available_delta > 0
      ELSE consumed_delta = 0 AND available_delta <> 0 END)),
  ADD CONSTRAINT {ENTRIES}_expiry CHECK ((kind = 'expiry') = (expires_grant IS NOT NULL) AND (kind <> 'expiry'
      OR (available_delta < 0 AND reserved_delta = 0 AND consumed_delta = 0))),
  ADD CONSTRAINT {ENTRIES}_grant CHECK (kind = 'grant' OR (grant_kind IS NULL AND expires_at IS NULL));
CREATE POLICY {WALLETS}_client ON {WALLETS} USING ({TENANT} AND brand_id IS NULL) WITH CHECK ({TENANT} AND brand_id IS NULL);
CREATE POLICY {HOLDS}_client ON {HOLDS} USING ({TENANT} AND brand_id IS NULL) WITH CHECK ({TENANT} AND brand_id IS NULL);
CREATE POLICY {ENTRIES}_client ON {ENTRIES} USING ({TENANT} AND brand_id IS NULL) WITH CHECK ({TENANT} AND brand_id IS NULL);

-- a refund gives back at most what the piece used
CREATE FUNCTION credit_refund_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE used bigint; back bigint;
BEGIN
  SELECT settled_microcredits INTO used FROM {HOLDS} WHERE reservation_id = NEW.reservation_id AND state = 'SETTLED'
     AND wallet_id = NEW.wallet_id FOR UPDATE;
  SELECT coalesce(sum(available_delta), 0) INTO back FROM {ENTRIES} WHERE reservation_id = NEW.reservation_id
     AND kind = 'adjustment';
  IF used IS NULL OR back + NEW.available_delta > used THEN
    RAISE EXCEPTION 'CREDIT_REFUND: more than the piece used';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER credit_refund_guard BEFORE INSERT ON {ENTRIES} FOR EACH ROW
  WHEN (NEW.kind = 'adjustment' AND NEW.reservation_id IS NOT NULL) EXECUTE FUNCTION credit_refund_guard();

-- the end of a run closes its reservation in the same transaction: delivered = used, anything else = given back
CREATE FUNCTION client_credits_close(p_tenant text, p_key text, p_delivered boolean, p_why text) RETURNS void
  LANGUAGE plpgsql AS $$
DECLARE h {HOLDS}%ROWTYPE; used bigint;
BEGIN
  SELECT * INTO h FROM {HOLDS} WHERE tenant_id = p_tenant AND idempotency_key = p_key AND brand_id IS NULL;
  IF NOT FOUND OR h.state <> 'RESERVED' THEN RETURN; END IF;
  PERFORM 1 FROM {WALLETS} WHERE wallet_id = h.wallet_id FOR UPDATE;
  SELECT * INTO h FROM {HOLDS} WHERE reservation_id = h.reservation_id FOR UPDATE;
  IF h.state <> 'RESERVED' THEN RETURN; END IF;
  used := CASE WHEN p_delivered THEN h.amount_microcredits ELSE 0 END;
  INSERT INTO {ENTRIES} (tenant_id, brand_id, wallet_id, reservation_id, kind, idempotency_key, granted_delta, available_delta,
      reserved_delta, consumed_delta, reason, actor_id, created_at)
    VALUES (h.tenant_id, NULL, h.wallet_id, h.reservation_id, CASE WHEN p_delivered THEN 'settle' ELSE 'release' END,
      p_key || '\\:close', 0, h.amount_microcredits - used, -h.amount_microcredits, used, left(p_why, 300), 'system:run-end',
      clock_timestamp());
  UPDATE {HOLDS} SET state = CASE WHEN p_delivered THEN 'SETTLED' ELSE 'RELEASED' END,
      settled_microcredits = CASE WHEN p_delivered THEN used END, release_reason = CASE WHEN NOT p_delivered THEN 'cancelled' END,
      closed_at = now() WHERE reservation_id = h.reservation_id;
  UPDATE {WALLETS} SET available_microcredits = available_microcredits + h.amount_microcredits - used,
      reserved_microcredits = reserved_microcredits - h.amount_microcredits,
      consumed_microcredits = consumed_microcredits + used WHERE wallet_id = h.wallet_id;
END $$;
CREATE FUNCTION automation_run_credits() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.status = 'succeeded' OR (NEW.status = 'held' AND coalesce(NEW.error_code, 'SCHEDULING_HELD') = 'SCHEDULING_HELD') THEN
    PERFORM client_credits_close(NEW.tenant_id, 'run:' || NEW.idempotency_key, true, 'the piece was delivered');
  ELSIF NEW.status IN ('failed', 'cancelled', 'skipped', 'held') THEN
    PERFORM client_credits_close(NEW.tenant_id, 'run:' || NEW.idempotency_key, false,
                                 'not delivered: ' || coalesce(NEW.error_code, NEW.status));
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER automation_run_credits AFTER UPDATE OF status ON automation_runs FOR EACH ROW
  WHEN (NEW.status IS DISTINCT FROM OLD.status) EXECUTE FUNCTION automation_run_credits();
CREATE FUNCTION production_run_credits() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s text := NEW.result->>'run_status';
BEGIN
  -- a run that ended with holds delivered something only if its piece was approved; one held before that made nothing to use
  IF s = 'COMPLETED_WITH_HOLDS' AND NOT jsonb_path_exists(NEW.result, '$.stages[*] ? (@.key == "approval" && @.status == "PASS")') THEN
    s := 'HELD';
  END IF;
  IF s IN ('COMPLETED', 'COMPLETED_WITH_HOLDS', 'AWAITING_EVIDENCE', 'AWAITING_REVIEW') THEN
    PERFORM client_credits_close(NEW.tenant_id, 'run:' || NEW.idempotency_key, true, 'the piece was delivered');
  ELSIF s IN ('REJECTED', 'FAILED', 'HELD') OR NEW.status IN ('DENIED', 'FAILED', 'CANCELLED') THEN
    PERFORM client_credits_close(NEW.tenant_id, 'run:' || NEW.idempotency_key, false,
                                 'not delivered: ' || coalesce(s, NEW.status));
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER production_run_credits AFTER UPDATE ON brain_executions FOR EACH ROW
  WHEN (NEW.objective->>'kind' = 'production_run_b9c') EXECUTE FUNCTION production_run_credits();
-- a piece started by hand goes on only when somebody asks for it: the decision of the person already closes its reservation
CREATE FUNCTION approval_run_credits() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE k text;
BEGIN
  SELECT idempotency_key INTO k FROM brain_executions WHERE tenant_id = NEW.tenant_id AND objective->>'kind' = 'production_run_b9c'
     AND result->'state'->>'approval_id' = CAST(NEW.approval_id AS text) ORDER BY created_at DESC LIMIT 1;
  IF k IS NOT NULL THEN
    PERFORM client_credits_close(NEW.tenant_id, 'run:' || k, NEW.decision = 'GO',
                                 CASE WHEN NEW.decision = 'GO' THEN 'the piece was approved' ELSE 'the piece was rejected' END);
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER approval_run_credits AFTER UPDATE OF decision ON approvals FOR EACH ROW
  WHEN (OLD.decision = 'PENDING' AND NEW.decision IN ('GO', 'REJECTED')) EXECUTE FUNCTION approval_run_credits();
"""


# a usage line that the provider gateway wrote about its own order (0008 knew typed and synthetic lines only)
USAGE = """
ALTER TABLE usage_records ADD COLUMN replaces text NULL UNIQUE REFERENCES usage_records(usage_record_id);
ALTER TABLE usage_records DROP CONSTRAINT usage_records_source_check, DROP CONSTRAINT usage_records_check1,
  DROP CONSTRAINT usage_records_check2;
ALTER TABLE usage_records
  ADD CONSTRAINT usage_records_source_check CHECK (source IN ('MOCK_GATEWAY', 'RECORDED_EXPORT', 'SYNTHETIC', 'PROVIDER_GATEWAY')),
  ADD CONSTRAINT usage_records_check1 CHECK (source IN ('RECORDED_EXPORT', 'PROVIDER_GATEWAY') OR synthetic),
  ADD CONSTRAINT usage_records_check2 CHECK (synthetic OR quantity = 0 OR source = 'PROVIDER_GATEWAY');
-- the moment an order really went out, once; a charge is never dated before it (an order from before 0065 has none)
ALTER TABLE provider_requests ADD COLUMN started_at timestamptz NULL;
CREATE FUNCTION provider_requests_start() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.state = 'SENT' AND OLD.state = 'PENDING' AND OLD.started_at IS NULL THEN
    NEW.started_at := clock_timestamp();
  ELSIF NEW.started_at IS DISTINCT FROM OLD.started_at THEN
    RAISE EXCEPTION 'provider_requests: the start of an order never changes';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER provider_requests_start BEFORE UPDATE ON provider_requests FOR EACH ROW EXECUTE FUNCTION provider_requests_start();
CREATE FUNCTION usage_records_order() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM provider_requests p WHERE p.request_id::text = NEW.request_id AND p.tenant_id = NEW.tenant_id
      AND NEW.occurred_at < date_trunc('milliseconds', coalesce(p.started_at, p.created_at))) THEN
    RAISE EXCEPTION 'usage_records: a charge cannot be dated before its order started';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM provider_requests p WHERE p.request_id::text = NEW.request_id AND p.tenant_id = NEW.tenant_id
      AND p.provider_id = NEW.provider_id AND p.synthetic = NEW.synthetic AND p.brand_id IS NOT DISTINCT FROM NEW.brand_id) THEN
    RAISE EXCEPTION 'usage_records: only an order of the provider gateway has such a line';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER usage_records_order BEFORE INSERT ON usage_records FOR EACH ROW
  WHEN (NEW.source = 'PROVIDER_GATEWAY' OR NEW.recorded_by = 'system:provider-gateway') EXECUTE FUNCTION usage_records_order();
"""


def _protect(t: str, pred: str) -> None:
    changes = t in CHANGEABLE
    op.execute(f"CREATE TRIGGER {t}_keep BEFORE {'DELETE' if changes else 'UPDATE OR DELETE'} ON {t}"
               " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {t}_scope ON {t} USING ({pred}) WITH CHECK ({pred})")
    op.execute(f"GRANT SELECT, INSERT{', UPDATE' if changes else ''} ON {t} TO {APP_ROLE}")


def upgrade() -> None:
    op.execute(DDL)
    for t in OPERATOR_TABLES:
        _protect(t, OPERATOR)
    for t in CLIENT_TABLES:
        _protect(t, TENANT)
    for s in ("client_subscription_events", "client_invoice_events"):
        op.execute(f"GRANT USAGE ON SEQUENCE {s}_seq_seq TO {APP_ROLE}")
    op.execute(WALLET)
    op.execute(USAGE)
    op.execute(PRIVACY)
    for rule, groups in (("ERASE", ERASE), ("KEEP", KEEP)):
        for what, tables in groups.items():
            op.execute("INSERT INTO privacy_rules (table_name, rule, what) VALUES "
                       + ", ".join(f"('{t}', '{rule}', '{what}')" for t in tables))
    # names of tables and why their records stay or go: no record of a client. Read by everybody, written by migrations only
    op.execute("ALTER TABLE privacy_rules ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")
    op.execute("CREATE POLICY privacy_rules_read ON privacy_rules FOR SELECT USING (true)")
    op.execute(f"GRANT SELECT ON privacy_rules TO {APP_ROLE}")
    op.execute(f"GRANT EXECUTE ON FUNCTION privacy_erase(uuid, text, boolean) TO {APP_ROLE}")
    # 0067 keeps a person with access to some brands inside them, on every table with a brand; it may run before this one
    op.execute("DO $$ BEGIN IF to_regproc('apply_access_scope') IS NOT NULL THEN PERFORM apply_access_scope(); END IF; END $$")


def downgrade() -> None:
    kept = (*OPERATOR_TABLES, *CLIENT_TABLES)
    for t in (*kept, WALLETS, "usage_records"):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute("DO $$ BEGIN IF " + " OR ".join(f"EXISTS (SELECT 1 FROM {t})" for t in kept)
               + f" OR EXISTS (SELECT 1 FROM {WALLETS} WHERE brand_id IS NULL) OR EXISTS (SELECT 1 FROM usage_records WHERE"
               " source = 'PROVIDER_GATEWAY' OR replaces IS NOT NULL) THEN RAISE EXCEPTION"
               " 'COMMERCIAL_RECORDS_PRESENT: 0065 cannot be downgraded while records exist (nothing is deleted)'; END IF; END $$")
    for t in (WALLETS, "usage_records"):
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute("DROP TRIGGER usage_records_order ON usage_records; DROP FUNCTION usage_records_order();"
               " DROP TRIGGER provider_requests_start ON provider_requests; DROP FUNCTION provider_requests_start();"
               " ALTER TABLE provider_requests DROP COLUMN started_at;"
               " ALTER TABLE usage_records DROP CONSTRAINT usage_records_source_check, DROP CONSTRAINT usage_records_check1,"
               " DROP CONSTRAINT usage_records_check2, DROP COLUMN replaces; ALTER TABLE usage_records"
               " ADD CONSTRAINT usage_records_source_check CHECK (source IN ('MOCK_GATEWAY', 'RECORDED_EXPORT', 'SYNTHETIC')),"
               " ADD CONSTRAINT usage_records_check1 CHECK (source = 'RECORDED_EXPORT' OR synthetic),"
               " ADD CONSTRAINT usage_records_check2 CHECK (synthetic OR quantity = 0)")
    op.execute("DROP TRIGGER production_run_credits ON brain_executions; DROP TRIGGER automation_run_credits ON automation_runs;"
               f" DROP TRIGGER credit_refund_guard ON {ENTRIES}; DROP FUNCTION production_run_credits();"
               " DROP TRIGGER approval_run_credits ON approvals; DROP FUNCTION approval_run_credits();"
               " DROP FUNCTION automation_run_credits(); DROP FUNCTION credit_refund_guard();"
               " DROP FUNCTION client_credits_close(text, text, boolean, text)")
    for t in (WALLETS, HOLDS, ENTRIES):
        op.execute(f"DROP POLICY {t}_client ON {t}")
    op.execute(f"ALTER TABLE {ENTRIES} DROP CONSTRAINT {ENTRIES}_grant, DROP CONSTRAINT {ENTRIES}_expiry,"
               f" DROP CONSTRAINT {ENTRIES}_adjustment, DROP CONSTRAINT {ENTRIES}_check, DROP CONSTRAINT"
               f" {ENTRIES}_consumed_delta_check, DROP CONSTRAINT {ENTRIES}_kind_check, DROP COLUMN expires_grant,"
               " DROP COLUMN expires_at, DROP COLUMN grant_kind")
    op.execute(f"ALTER TABLE {ENTRIES} ADD CONSTRAINT {ENTRIES}_kind_check CHECK (kind IN ('grant', 'reserve', 'settle',"
               f" 'release')), ADD CONSTRAINT {ENTRIES}_consumed_delta_check CHECK (consumed_delta >= 0),"
               f" ADD CONSTRAINT {ENTRIES}_check CHECK ((kind = 'grant') = (reservation_id IS NULL)),"
               " ALTER COLUMN brand_id SET NOT NULL")
    op.execute(f"ALTER TABLE {HOLDS} DROP CONSTRAINT {HOLDS}_client_work, DROP CONSTRAINT {HOLDS}_names, DROP COLUMN"
               " price_version, DROP COLUMN pipeline, DROP COLUMN work_kind, DROP COLUMN used_by_brand_id,"
               " ALTER COLUMN brand_id SET NOT NULL")
    op.execute(f"DROP INDEX {WALLETS}_one_per_client")
    op.execute(f"ALTER TABLE {WALLETS} DROP CONSTRAINT {WALLETS}_names, ALTER COLUMN brand_id SET NOT NULL")
    op.execute("DROP FUNCTION privacy_erase(uuid, text, boolean); DROP TABLE privacy_rules")
    for t in reversed(kept):
        op.execute(f"DROP TABLE {t} CASCADE")
    for f in ("shared_costs_add_up", "client_subscriptions_guard", "client_invoices_guard", "payment_intents_guard",
              "privacy_requests_guard", "signup_requests_guard"):
        op.execute(f"DROP FUNCTION {f}()")

"""Mission 37 (2026-12-22): multi-client SaaS foundations + Automation Studio (sandbox, pre-T00; PROPOSED beyond RC4).

Hierarchy: platform -> client organization (= ``tenants`` row) -> brands -> properties -> social accounts ->
automations -> runs. Nothing here activates paid execution, publishing or production schedules: those flags are
**pinned false by CHECK constraints** and clearing them needs a later reviewed migration plus the T19/T47/T50/T51 gates.

* ``tenants``            + lifecycle (``onboarding | active | suspended | archived``), display name, plan, settings,
                           version, timestamps; ``paid_execution_enabled`` / ``publishing_enabled`` pinned false.
                           A second **SELECT-only** policy lets a platform-admin transaction (``app.platform_admin=on``,
                           set only by deterministic code after the platform-admin check) list organizations. No other
                           tenant-owned table gets a platform policy: cross-client metrics are read per tenant with
                           that tenant's own RLS claim.
* ``tenant_lifecycle_events``  append-only history of every client status change (who, why, from, to).
* ``brands``             + status (``active | paused | archived``), settings, version, created_at. INSERT/UPDATE granted.
* ``properties``         INSERT granted (onboarding creates them under forced RLS).
* ``social_accounts``    brand-owned account registry (platform, handle, owner, credential *reference* only, auth state,
                           language, timezone, audience, categories, frequency, formats, instructions, approval, budget).
                           ``live_enabled`` pinned false; raw tokens are never stored (``credential_ref`` is a vault URI).
* ``subscription_plans`` platform-owned plan catalogue (entitlements + limits). Prices are never invented:
                           ``price_status`` is pinned ``PENDING_OWNER`` and there is no price column.
* ``client_entitlements`` one row per client: plan, overrides, credit allocation, spend limit, max brands/accounts/
                           automations, concurrent-run limit, version.
* ``automations`` / ``automation_versions`` typed, versioned workflow definitions (DRAFT -> VALIDATED -> APPROVED ->
                           SUPERSEDED); the approver of a version can never be its author (CHECK). Approved versions
                           are immutable (trigger). ``production_enabled`` pinned false.
* ``automation_schedules`` account-level daily / weekly / interval schedules with IANA timezone, missed-run policy,
                           version; ``production_enabled`` pinned false (synthetic execution only).
* ``automation_runs``    one row per execution; UNIQUE (tenant, idempotency_key) prevents duplicate execution of the
                           same schedule slot; ``synthetic`` pinned true.

Forced RLS tenant predicate on every tenant-owned table. Append-only tables: SELECT, INSERT + mutation triggers.
Reversible: downgrade drops the new tables/columns/policies (existing rows in pre-existing tables are untouched).

Revision ID: 0023_multi_client
Revises: 0022_video_jobs
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0023_multi_client"
down_revision = "0022_video_jobs"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
PLATFORM_PRED = "current_setting('app.platform_admin', true) = 'on'"
ID = r"^[a-z0-9][a-z0-9_.:-]{1,63}$"
PLATFORMS = "'whatsapp','youtube','instagram','facebook','x','telegram','linkedin','website','google_seo'"

DDL = rf"""
ALTER TABLE tenants
  ADD COLUMN status text NOT NULL DEFAULT 'active'
    CHECK (status IN ('onboarding','active','suspended','archived')),
  ADD COLUMN display_name text NULL CHECK (display_name IS NULL OR length(display_name) BETWEEN 1 AND 200),
  ADD COLUMN plan_id text NULL,
  ADD COLUMN settings jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(settings) = 'object'),
  ADD COLUMN status_reason text NULL CHECK (status_reason IS NULL OR length(status_reason) BETWEEN 1 AND 500),
  ADD COLUMN paid_execution_enabled boolean NOT NULL DEFAULT false CHECK (paid_execution_enabled = false),
  ADD COLUMN publishing_enabled boolean NOT NULL DEFAULT false CHECK (publishing_enabled = false),
  ADD COLUMN version integer NOT NULL DEFAULT 0 CHECK (version >= 0),
  ADD COLUMN created_by text NULL,
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now();

CREATE FUNCTION tenants_lifecycle_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.tenant_id <> OLD.tenant_id THEN
    RAISE EXCEPTION 'tenant identity is immutable';
  END IF;
  IF OLD.status = 'archived' AND NEW.status <> 'archived' THEN
    RAISE EXCEPTION 'an archived client is terminal';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER tenants_lifecycle_guard BEFORE UPDATE ON tenants
  FOR EACH ROW EXECUTE FUNCTION tenants_lifecycle_guard();

CREATE TABLE tenant_lifecycle_events (
  event_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  from_status text NULL,
  to_status text NOT NULL CHECK (to_status IN ('onboarding','active','suspended','archived')),
  reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 128),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE brands
  ADD COLUMN status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','paused','archived')),
  ADD COLUMN settings jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(settings) = 'object'),
  ADD COLUMN version integer NOT NULL DEFAULT 0 CHECK (version >= 0),
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now();

CREATE TABLE social_accounts (
  account_id text PRIMARY KEY CHECK (account_id ~ '{ID}'),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  property_id text NULL REFERENCES properties(property_id),
  platform text NOT NULL CHECK (platform IN ({PLATFORMS})),
  handle text NOT NULL CHECK (length(handle) BETWEEN 1 AND 200),
  display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 200),
  owner_actor_id text NULL CHECK (owner_actor_id IS NULL OR length(owner_actor_id) BETWEEN 1 AND 128),
  status text NOT NULL DEFAULT 'draft'
    CHECK (status IN ('draft','pending_authorization','connected_synthetic','disabled','archived')),
  credential_ref text NULL CHECK (credential_ref IS NULL OR credential_ref ~ '^vault://[A-Za-z0-9/_.-]{{3,250}}$'),
  authorization_state text NOT NULL DEFAULT 'none'
    CHECK (authorization_state IN ('none','pending','authorized_synthetic','revoked')),
  language text NOT NULL DEFAULT 'en' CHECK (language ~ '^[a-z]{{2,3}}(-[A-Za-z0-9]{{2,8}})?$'),
  timezone text NOT NULL DEFAULT 'UTC' CHECK (length(timezone) BETWEEN 1 AND 64),
  target_audience text NULL CHECK (target_audience IS NULL OR length(target_audience) <= 1000),
  content_categories text[] NOT NULL DEFAULT '{{}}',
  posting_frequency jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(posting_frequency) = 'object'),
  approved_formats text[] NOT NULL DEFAULT '{{}}',
  instructions text NULL CHECK (instructions IS NULL OR length(instructions) <= 4000),
  approval_required boolean NOT NULL DEFAULT true,
  budget_microcredits bigint NULL CHECK (budget_microcredits IS NULL OR budget_microcredits >= 0),
  analytics_available boolean NOT NULL DEFAULT false,
  live_enabled boolean NOT NULL DEFAULT false CHECK (live_enabled = false),
  synthetic boolean NOT NULL DEFAULT true,
  version integer NOT NULL DEFAULT 0 CHECK (version >= 0),
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, platform, handle)
);
CREATE INDEX social_accounts_brand ON social_accounts (tenant_id, brand_id);

CREATE TABLE subscription_plans (
  plan_id text PRIMARY KEY CHECK (plan_id ~ '{ID}'),
  name text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  description text NULL CHECK (description IS NULL OR length(description) <= 1000),
  entitlements jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(entitlements) = 'object'),
  limits jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(limits) = 'object'),
  price_status text NOT NULL DEFAULT 'PENDING_OWNER' CHECK (price_status = 'PENDING_OWNER'),
  active boolean NOT NULL DEFAULT true,
  version integer NOT NULL DEFAULT 0,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE client_entitlements (
  tenant_id text PRIMARY KEY REFERENCES tenants(tenant_id),
  plan_id text NULL REFERENCES subscription_plans(plan_id),
  overrides jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(overrides) = 'object'),
  credit_allocation_microcredits bigint NOT NULL DEFAULT 0 CHECK (credit_allocation_microcredits >= 0),
  spend_limit_microcredits bigint NOT NULL DEFAULT 0 CHECK (spend_limit_microcredits >= 0),
  max_brands integer NOT NULL DEFAULT 3 CHECK (max_brands BETWEEN 0 AND 1000),
  max_accounts integer NOT NULL DEFAULT 20 CHECK (max_accounts BETWEEN 0 AND 10000),
  max_automations integer NOT NULL DEFAULT 20 CHECK (max_automations BETWEEN 0 AND 10000),
  max_concurrent_runs integer NOT NULL DEFAULT 2 CHECK (max_concurrent_runs BETWEEN 0 AND 100),
  version integer NOT NULL DEFAULT 0,
  updated_by text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE tenants ADD CONSTRAINT tenants_plan_fk FOREIGN KEY (plan_id) REFERENCES subscription_plans(plan_id);

CREATE TABLE automations (
  automation_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  name text NOT NULL CHECK (length(name) BETWEEN 1 AND 160),
  template_id text NOT NULL CHECK (template_id ~ '{ID}'),
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','active','paused','archived')),
  latest_version integer NOT NULL DEFAULT 1 CHECK (latest_version >= 1),
  approved_version integer NULL CHECK (approved_version IS NULL OR approved_version >= 1),
  cloned_from uuid NULL,
  production_enabled boolean NOT NULL DEFAULT false CHECK (production_enabled = false),
  version integer NOT NULL DEFAULT 0,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX automations_brand ON automations (tenant_id, brand_id);

CREATE TABLE automation_versions (
  automation_id uuid NOT NULL REFERENCES automations(automation_id),
  version integer NOT NULL CHECK (version >= 1),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  definition jsonb NOT NULL CHECK (jsonb_typeof(definition) = 'object'),
  definition_sha256 text NOT NULL CHECK (definition_sha256 ~ '^[0-9a-f]{{64}}$'),
  state text NOT NULL DEFAULT 'DRAFT' CHECK (state IN ('DRAFT','VALIDATED','APPROVED','SUPERSEDED')),
  validation jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  estimated_cost_microcredits bigint NULL CHECK (estimated_cost_microcredits IS NULL
    OR estimated_cost_microcredits >= 0),
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  approved_by text NULL,
  approved_at timestamptz NULL,
  PRIMARY KEY (automation_id, version),
  CHECK (approved_by IS NULL OR approved_by <> created_by),
  CHECK ((state = 'APPROVED') = (approved_by IS NOT NULL) OR state = 'SUPERSEDED')
);

CREATE FUNCTION automation_versions_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.definition <> OLD.definition OR NEW.definition_sha256 <> OLD.definition_sha256
     OR NEW.automation_id <> OLD.automation_id OR NEW.version <> OLD.version OR NEW.tenant_id <> OLD.tenant_id
     OR NEW.created_by <> OLD.created_by THEN
    RAISE EXCEPTION 'automation version content is immutable';
  END IF;
  IF OLD.state = 'SUPERSEDED' THEN
    RAISE EXCEPTION 'a superseded automation version is terminal';
  END IF;
  IF OLD.state = 'APPROVED' AND NEW.state NOT IN ('APPROVED','SUPERSEDED') THEN
    RAISE EXCEPTION 'an approved automation version can only be superseded';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER automation_versions_guard BEFORE UPDATE ON automation_versions
  FOR EACH ROW EXECUTE FUNCTION automation_versions_guard();

CREATE TABLE automation_schedules (
  schedule_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  automation_id uuid NOT NULL REFERENCES automations(automation_id),
  account_id text NULL REFERENCES social_accounts(account_id),
  kind text NOT NULL CHECK (kind IN ('daily','weekly','interval')),
  spec jsonb NOT NULL CHECK (jsonb_typeof(spec) = 'object'),
  timezone text NOT NULL CHECK (length(timezone) BETWEEN 1 AND 64),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','paused','archived')),
  missed_policy text NOT NULL DEFAULT 'skip' CHECK (missed_policy IN ('skip','run_once')),
  next_run_at timestamptz NULL,
  last_run_at timestamptz NULL,
  production_enabled boolean NOT NULL DEFAULT false CHECK (production_enabled = false),
  version integer NOT NULL DEFAULT 0,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX automation_schedules_due ON automation_schedules (tenant_id, status, next_run_at);

CREATE TABLE automation_runs (
  run_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  automation_id uuid NOT NULL REFERENCES automations(automation_id),
  automation_version integer NOT NULL,
  schedule_id uuid NULL REFERENCES automation_schedules(schedule_id),
  account_id text NULL REFERENCES social_accounts(account_id),
  trigger text NOT NULL CHECK (trigger IN ('manual','schedule','test','event')),
  scheduled_for timestamptz NULL,
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 8 AND 255),
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','awaiting_approval','held','succeeded',
                                                           'failed','cancelled','skipped')),
  estimated_cost_microcredits bigint NULL,
  actual_cost_microcredits bigint NULL,
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic = true),
  attempt integer NOT NULL DEFAULT 1 CHECK (attempt BETWEEN 1 AND 10),
  error_code text NULL,
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz NULL,
  finished_at timestamptz NULL,
  UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX automation_runs_automation ON automation_runs (tenant_id, automation_id, created_at DESC);
CREATE INDEX automation_runs_status ON automation_runs (tenant_id, status);
"""

TENANT_TABLES = ["tenant_lifecycle_events", "social_accounts", "client_entitlements", "automations",
                 "automation_versions", "automation_schedules", "automation_runs"]
APPEND_ONLY = ["tenant_lifecycle_events"]
MUTABLE = ["social_accounts", "client_entitlements", "automations", "automation_versions", "automation_schedules",
           "automation_runs"]


def upgrade() -> None:
    op.execute(DDL)
    for t in TENANT_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
    for t in APPEND_ONLY:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t}"
                   " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t}"
                   " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    for t in MUTABLE:
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {t} TO {APP_ROLE}")
    # Platform-owned plan catalogue: readable by every app transaction, writable only by a platform-admin transaction.
    op.execute("ALTER TABLE subscription_plans ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE subscription_plans FORCE ROW LEVEL SECURITY")
    op.execute("CREATE POLICY subscription_plans_read ON subscription_plans FOR SELECT USING (true)")
    op.execute(f"CREATE POLICY subscription_plans_write ON subscription_plans FOR INSERT WITH CHECK ({PLATFORM_PRED})")
    op.execute(f"CREATE POLICY subscription_plans_update ON subscription_plans FOR UPDATE USING ({PLATFORM_PRED})"
               f" WITH CHECK ({PLATFORM_PRED})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON subscription_plans TO {APP_ROLE}")
    # Client organizations: platform admins may list (SELECT only); creation/updates stay under the tenant predicate.
    op.execute(f"CREATE POLICY tenants_platform_read ON tenants FOR SELECT USING ({PLATFORM_PRED})")
    op.execute(f"GRANT INSERT ON tenants TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (status, display_name, plan_id, settings, status_reason, version, updated_at)"
               f" ON tenants TO {APP_ROLE}")
    op.execute(f"GRANT INSERT ON brands TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (name, status, settings, version, updated_at) ON brands TO {APP_ROLE}")
    op.execute(f"GRANT INSERT ON properties TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE INSERT ON properties FROM {APP_ROLE}")
    op.execute(f"REVOKE INSERT, UPDATE ON brands FROM {APP_ROLE}")
    op.execute(f"REVOKE INSERT, UPDATE ON tenants FROM {APP_ROLE}")
    op.execute("DROP POLICY IF EXISTS tenants_platform_read ON tenants")
    for t in ["automation_runs", "automation_schedules", "automation_versions", "automations"]:
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    op.execute("DROP FUNCTION IF EXISTS automation_versions_guard()")
    op.execute("ALTER TABLE tenants DROP CONSTRAINT IF EXISTS tenants_plan_fk")
    for t in ["client_entitlements", "subscription_plans", "social_accounts", "tenant_lifecycle_events"]:
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    op.execute("ALTER TABLE brands DROP COLUMN IF EXISTS updated_at, DROP COLUMN IF EXISTS created_at,"
               " DROP COLUMN IF EXISTS version, DROP COLUMN IF EXISTS settings, DROP COLUMN IF EXISTS status")
    op.execute("DROP TRIGGER IF EXISTS tenants_lifecycle_guard ON tenants")
    op.execute("DROP FUNCTION IF EXISTS tenants_lifecycle_guard()")
    op.execute("ALTER TABLE tenants DROP COLUMN IF EXISTS updated_at, DROP COLUMN IF EXISTS created_at,"
               " DROP COLUMN IF EXISTS created_by, DROP COLUMN IF EXISTS version,"
               " DROP COLUMN IF EXISTS publishing_enabled, DROP COLUMN IF EXISTS paid_execution_enabled,"
               " DROP COLUMN IF EXISTS status_reason, DROP COLUMN IF EXISTS settings, DROP COLUMN IF EXISTS plan_id,"
               " DROP COLUMN IF EXISTS display_name, DROP COLUMN IF EXISTS status")

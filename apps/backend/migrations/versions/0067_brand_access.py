"""Mission 45 (tasks T16, T17, T42; sandbox, pre-T00): properties of a brand, and access to a chosen part of a client. Additive.

``properties`` becomes a record a person sets up: name, kind (branded or generic), identity, languages, regions, how it is
present, goals, approvers and rights, plus one switch per function (``switches``). A new row is a DRAFT with every switch
OFF: the column defaults say so, and ``core.property_gate`` reads nothing as "off". The rows that exist when this migration
runs belong to brands that already work; they are carried over as active with every switch on (``carried_over``), which is
what they do today. Nobody is switched off or on by surprise.

``property_destinations``: where a property may send people, each one proposed by one person and decided by another.
``property_routes``: per property the exact platform, account, format and action, its mode (off, manual, automatic) and what
is known about the permission. Of one account, format and action only one property can have the working route.
``property_events``: append-only record of every change.

``member_access_grants``: a person of a client may see one brand, or one property of a brand, in one role, until a date.
A grant is withdrawn, never deleted. ``client_team_members`` says whether a person works from such grants
(``access_mode = 'selected'``), whether new brands join by themselves (off unless a person chose it) and when all access ends.

``access_scope`` (a RESTRICTIVE policy on every table with a brand): while a reading request of such a person runs
(``app.access_scope = 'on'``), the database itself shows only rows of the granted brands and properties, so that no list,
total or export can count more. Requests of everybody else never set it. ``apply_access_scope()`` puts the policy on tables
that later migrations add.

Downgrade: refused while grants or property changes exist (nothing of a client is deleted); otherwise everything here is dropped.

Revision ID: 0067_brand_access
Revises: 0081_creative_references
"""

from alembic import op
from sqlalchemy import text

from brain_nexus.config.settings import load_settings

revision = "0067_brand_access"
down_revision = "0081_creative_references"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
SWITCHES = ("research", "content", "publishing", "analytics", "seo", "website", "cta")
ALL_ON = "{" + ", ".join(f'"{s}": true' for s in SWITCHES) + "}"
ID = "^[A-Za-z0-9_.:-]{1,128}$"
NEW_TABLES = ("property_destinations", "property_routes", "property_events", "member_access_grants")

PROPERTIES = f"""
ALTER TABLE properties
  ADD COLUMN name text NULL CHECK (length(btrim(name)) BETWEEN 1 AND 120),
  ADD COLUMN kind text NOT NULL DEFAULT 'branded' CHECK (kind IN ('branded', 'generic')),
  ADD COLUMN status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'requested', 'active', 'paused', 'archived')),
  ADD COLUMN presence text NOT NULL DEFAULT 'social_only' CHECK (presence IN ('website', 'social_only', 'independent_media')),
  ADD COLUMN identity jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(identity) = 'object'),
  ADD COLUMN languages text[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(languages) <= 20),
  ADD COLUMN regions text[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(regions) <= 50),
  ADD COLUMN goals jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(goals) = 'array'),
  ADD COLUMN approvers text[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(approvers) <= 20),
  ADD COLUMN rights jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(rights) = 'object'),
  ADD COLUMN switches jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(switches) = 'object'),
  ADD COLUMN carried_over boolean NOT NULL DEFAULT false,
  ADD COLUMN source_ref text NULL UNIQUE CHECK (length(source_ref) <= 200),
  ADD COLUMN version integer NOT NULL DEFAULT 0 CHECK (version >= 0),
  ADD COLUMN created_by text NULL, ADD COLUMN updated_by text NULL,
  ADD COLUMN requested_by text NULL, ADD COLUMN requested_at timestamptz NULL,
  ADD COLUMN activated_by text NULL, ADD COLUMN activated_at timestamptz NULL,
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(), ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now(),
  ADD CONSTRAINT properties_two_people CHECK (activated_by IS NULL OR requested_by IS NULL OR activated_by <> requested_by);
-- a brand from before without any property gets one, or its work would stop; the stricter class until a person decides
INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class)
  SELECT b.brand_id || '-main', b.tenant_id, b.brand_id, b.brand_id || '-main', 'REGULATED' FROM brands b
   WHERE NOT EXISTS (SELECT 1 FROM properties p WHERE p.brand_id = b.brand_id) ON CONFLICT (property_id) DO NOTHING;
UPDATE properties SET status = 'active', switches = '{ALL_ON}'::jsonb, carried_over = true;

CREATE FUNCTION properties_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.property_id, NEW.tenant_id, NEW.brand_id, NEW.slug, NEW.created_by, NEW.created_at, NEW.carried_over, NEW.source_ref)
     IS DISTINCT FROM
     (OLD.property_id, OLD.tenant_id, OLD.brand_id, OLD.slug, OLD.created_by, OLD.created_at, OLD.carried_over, coalesce(OLD.source_ref, NEW.source_ref)) THEN
    RAISE EXCEPTION 'the identity of a property never changes';
  END IF;
  IF OLD.status = 'archived' THEN
    RAISE EXCEPTION 'an archived property never changes';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER properties_guard BEFORE UPDATE ON properties FOR EACH ROW EXECUTE FUNCTION properties_guard();

CREATE TABLE property_destinations (
  destination_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  property_id text NOT NULL REFERENCES properties(property_id),
  url text NOT NULL CHECK (url ~ '^https://[^\\s]+$' AND length(url) BETWEEN 11 AND 1000),
  label text NOT NULL CHECK (length(btrim(label)) BETWEEN 1 AND 120),
  purpose text NOT NULL CHECK (purpose IN ('website', 'article', 'contact_form', 'community', 'shop', 'booking', 'other')),
  state text NOT NULL DEFAULT 'proposed' CHECK (state IN ('proposed', 'approved', 'refused', 'withdrawn')),
  proposed_by text NOT NULL, proposed_at timestamptz NOT NULL DEFAULT now(),
  decided_by text NULL, decided_at timestamptz NULL, note text NULL CHECK (length(note) <= 500),
  version integer NOT NULL DEFAULT 0,
  CHECK (state NOT IN ('approved', 'refused') OR (decided_by IS NOT NULL AND decided_by <> proposed_by))
);
CREATE UNIQUE INDEX property_destinations_one ON property_destinations (property_id, url)
  WHERE state IN ('proposed', 'approved');

CREATE TABLE property_routes (
  route_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  property_id text NOT NULL REFERENCES properties(property_id),
  platform text NOT NULL CHECK (length(platform) BETWEEN 1 AND 40),
  account_id text NULL REFERENCES social_accounts(account_id),
  format text NOT NULL CHECK (length(format) BETWEEN 1 AND 60),
  action text NOT NULL CHECK (action IN ('publish', 'read_analytics', 'reply')),
  mode text NOT NULL DEFAULT 'off' CHECK (mode IN ('off', 'manual', 'automatic')),
  evidence_state text NOT NULL DEFAULT 'none' CHECK (evidence_state IN ('none', 'declared', 'verified')),
  evidence_ref text NULL CHECK (length(evidence_ref) <= 300),
  evidence_by text NULL, evidence_at timestamptz NULL,
  created_by text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  updated_by text NOT NULL, updated_at timestamptz NOT NULL DEFAULT now(),
  version integer NOT NULL DEFAULT 0,
  CHECK (mode = 'off' OR account_id IS NOT NULL),
  CHECK (mode = 'off' OR evidence_state = 'verified'),
  CHECK (evidence_state <> 'verified' OR (evidence_ref IS NOT NULL AND evidence_by IS NOT NULL AND evidence_by <> created_by))
);
CREATE UNIQUE INDEX property_routes_one ON property_routes
  (property_id, platform, coalesce(account_id, ''), format, action);
CREATE UNIQUE INDEX property_routes_no_collision ON property_routes (account_id, format, action) WHERE mode <> 'off';

CREATE TABLE property_events (
  event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  property_id text NOT NULL REFERENCES properties(property_id),
  event text NOT NULL CHECK (length(event) BETWEEN 1 AND 80),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 128),
  version integer NOT NULL,
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX property_events_of ON property_events (property_id, created_at);
CREATE TRIGGER property_events_append_only BEFORE UPDATE OR DELETE ON property_events
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
"""

ACCESS = f"""
ALTER TABLE client_team_members
  ADD COLUMN access_mode text NOT NULL DEFAULT 'all' CHECK (access_mode IN ('all', 'selected')),
  ADD COLUMN include_new_brands boolean NOT NULL DEFAULT false,
  ADD COLUMN include_role text NULL CHECK (include_role IN ('viewer', 'analyst', 'approver', 'editor', 'publisher', 'full')),
  ADD COLUMN access_expires_at timestamptz NULL,
  ADD CONSTRAINT client_team_members_selected CHECK (access_mode = 'all' OR (brand_id IS NULL AND NOT 'tenant_admin' = ANY(roles))),
  ADD CONSTRAINT client_team_members_include CHECK (NOT include_new_brands OR access_mode = 'all' OR include_role IS NOT NULL);
-- today everybody without a brand sees every brand, also a new one: the record now says so
UPDATE client_team_members SET include_new_brands = true, version = version + 1 WHERE brand_id IS NULL;

CREATE TABLE member_access_grants (
  grant_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL,
  actor_id text NOT NULL CHECK (actor_id ~ '{ID}'),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  property_id text NULL REFERENCES properties(property_id),
  role text NOT NULL CHECK (role IN ('viewer', 'analyst', 'approver', 'editor', 'publisher', 'full')),
  source text NOT NULL DEFAULT 'person' CHECK (source IN ('person', 'new_brand')),
  expires_at timestamptz NULL,
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 128),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  revoked_at timestamptz NULL, revoked_by text NULL, revoked_reason text NULL CHECK (length(revoked_reason) <= 500),
  FOREIGN KEY (tenant_id, actor_id) REFERENCES client_team_members (tenant_id, actor_id),
  CHECK (property_id IS NULL OR role IN ('viewer', 'analyst', 'approver')),
  CHECK ((revoked_at IS NULL) = (revoked_by IS NULL))
);
CREATE UNIQUE INDEX member_access_grants_one ON member_access_grants
  (tenant_id, actor_id, brand_id, coalesce(property_id, '')) WHERE revoked_at IS NULL;

CREATE FUNCTION member_access_grants_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.revoked_at IS NOT NULL THEN
    RAISE EXCEPTION 'a withdrawn grant never changes';
  END IF;
  IF (NEW.grant_id, NEW.tenant_id, NEW.actor_id, NEW.brand_id, NEW.property_id, NEW.role, NEW.source, NEW.expires_at,
      NEW.created_by, NEW.created_at) IS DISTINCT FROM
     (OLD.grant_id, OLD.tenant_id, OLD.actor_id, OLD.brand_id, OLD.property_id, OLD.role, OLD.source, OLD.expires_at,
      OLD.created_by, OLD.created_at) OR NEW.revoked_at IS NULL THEN
    RAISE EXCEPTION 'a grant can only be withdrawn; give a new one instead';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER member_access_grants_guard BEFORE UPDATE ON member_access_grants
  FOR EACH ROW EXECUTE FUNCTION member_access_grants_guard();
CREATE TRIGGER member_access_grants_no_delete BEFORE DELETE ON member_access_grants
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
"""

# Rows without a brand say something about the whole client. These tables hold settings and shared references: they stay
# visible. In every other table such a row is work, a cost or a person of the client outside the granted brands: hidden.
SHARED = ("registry_entries", "registry_reviews", "competitor_sources", "owner_toggle_events", "client_provider_choices",
          "provider_selection_rules", "semantic_vectors", "semantic_index_jobs", "learning_proposals", "knowledge_references")
APPLY = rf"""
CREATE FUNCTION access_scope_list(p_key text) RETURNS text[] LANGUAGE sql STABLE AS
$$ SELECT string_to_array(coalesce(current_setting(p_key, true), ''), chr(31)) $$;

CREATE FUNCTION apply_access_scope() RETURNS integer LANGUAGE plpgsql AS $fn$
DECLARE r record; n integer := 0; rule text;
BEGIN
  FOR r IN
    SELECT c.oid, c.relname AS t,
           EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'property_id' AND NOT a.attisdropped) AS prop
      FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace
     WHERE s.nspname = 'public' AND c.relkind IN ('r', 'p') AND c.relrowsecurity
       AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'brand_id' AND NOT a.attisdropped)
       AND NOT EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid AND p.polname = 'access_scope')
  LOOP
    rule := 'brand_id = ANY(access_scope_list(''app.access_brands''))';
    IF r.t = 'brands' THEN
      rule := 'brand_id = ANY(access_scope_list(''app.access_named''))';
    ELSIF r.prop THEN
      rule := rule || ' OR property_id = ANY(access_scope_list(''app.access_properties''))';
    END IF;
    IF r.t = ANY(ARRAY[{", ".join(f"'{t}'" for t in SHARED)}]) THEN
      rule := rule || ' OR brand_id IS NULL';
    END IF;
    EXECUTE format('CREATE POLICY access_scope ON %I AS RESTRICTIVE FOR SELECT USING '
                   '(coalesce(current_setting(''app.access_scope'', true), '''') <> ''on'' OR %s)', r.t, rule);
    n := n + 1;
  END LOOP;
  RETURN n;
END $fn$;
"""
OFF = "coalesce(current_setting('app.access_scope', true), '') <> 'on'"
# tables without a brand column whose rows still belong to one: judged by the record they belong to
THROUGH = {
    "audit_log": "(event->'envelope'->>'brand_id') = ANY(access_scope_list('app.access_brands'))"
                 " OR (event->'envelope'->>'property_id') = ANY(access_scope_list('app.access_properties'))",
    "automation_versions": "EXISTS (SELECT 1 FROM automations a WHERE a.automation_id = automation_versions.automation_id)",
    "brain_execution_events": "EXISTS (SELECT 1 FROM brain_executions e WHERE e.execution_id = brain_execution_events.execution_id)",
    # money of the whole client: not a figure of the granted brands
    "spend_accounts": "false", "spend_ledger": "false", "usage_invoice_entries": "false", "client_member_events": "false",
    "client_invitation_attempts": "false",
    # a wish list for every property of the client with its costs
    "studio_receipts": "false"}


# migrations run as the owner of the tables, who sees no row of a client while the walls are forced for the owner too
FILLED = ("brands", "properties", "client_team_members")


def upgrade() -> None:
    for t in FILLED:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(PROPERTIES)
    op.execute(ACCESS)
    for t in FILLED:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    for t in NEW_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT}) WITH CHECK ({TENANT})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (name, kind, status, presence, identity, languages, regions, goals, approvers, rights, switches,"
               f" source_ref, risk_class, version, updated_by, updated_at, requested_by, requested_at, activated_by, activated_at)"
               f" ON properties TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (state, decided_by, decided_at, note, version) ON property_destinations TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (mode, evidence_state, evidence_ref, evidence_by, evidence_at, updated_by, updated_at, version)"
               f" ON property_routes TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (revoked_at, revoked_by, revoked_reason) ON member_access_grants TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (access_mode, include_new_brands, include_role, access_expires_at) ON client_team_members"
               f" TO {APP_ROLE}")
    op.execute(APPLY)
    op.execute(f"GRANT EXECUTE ON FUNCTION access_scope_list(text) TO {APP_ROLE}")
    op.execute("REVOKE ALL ON FUNCTION apply_access_scope() FROM PUBLIC")
    op.execute("SELECT apply_access_scope()")
    for t, rule in THROUGH.items():
        if t == "studio_receipts" and op.get_bind().execute(text("SELECT to_regclass('studio_receipts')")).scalar() is None:
            continue  # 0070 comes later in this chain
        op.execute(f"CREATE POLICY access_scope ON {t} AS RESTRICTIVE FOR SELECT USING ({OFF} OR {rule})")


def downgrade() -> None:
    bind = op.get_bind()
    for t in ("member_access_grants", "property_events"):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
        if bind.execute(text(f"SELECT EXISTS (SELECT 1 FROM {t})")).scalar():
            raise RuntimeError(f"downgrade refused: {t} has rows (nothing of a client is deleted)")
    for t in bind.execute(text("SELECT polrelid::regclass::text FROM pg_policy WHERE polname = 'access_scope'")).scalars().all():
        op.execute(f"DROP POLICY access_scope ON {t}")
    op.execute("DROP FUNCTION apply_access_scope()")
    op.execute("DROP TABLE member_access_grants, property_events, property_routes, property_destinations")
    op.execute("DROP FUNCTION member_access_grants_guard()")
    op.execute("DROP FUNCTION access_scope_list(text)")
    op.execute("ALTER TABLE client_team_members DROP CONSTRAINT client_team_members_selected,"
               " DROP CONSTRAINT client_team_members_include, DROP COLUMN access_mode, DROP COLUMN include_new_brands,"
               " DROP COLUMN include_role, DROP COLUMN access_expires_at")
    op.execute("DROP TRIGGER properties_guard ON properties")
    op.execute("DROP FUNCTION properties_guard()")
    op.execute("ALTER TABLE properties DROP CONSTRAINT properties_two_people, " + ", ".join(
        f"DROP COLUMN {c}" for c in ("name", "kind", "status", "presence", "identity", "languages", "regions", "goals", "approvers",
                                     "rights", "switches", "carried_over", "source_ref", "version", "created_by", "updated_by", "requested_by",
                                     "requested_at", "activated_by", "activated_at", "created_at", "updated_at")))

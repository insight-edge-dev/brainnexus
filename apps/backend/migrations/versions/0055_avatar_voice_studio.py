"""Avatar & Voice Studio (operator-approved 2026-12-25, beyond RC4; sandbox, pre-T00; PROPOSED ADR-0074). Additive.

Platform-wide, without client data (``tenant_id`` is the platform's own id; written only with the platform claim):

* ``provider_people``: the avatars and voices the providers list, as the providers describe them. An account's own ones
  (``restricted``) are visible to the platform and to a client with an approved record in ``studio_rights``.
* ``provider_people_syncs``: every import and reading. ``provider_catalogue_switch``: append-only; the last row says whether
  the backend may read the providers' lists.
* ``studio_collections`` / ``_items`` / ``_clients``: what the Super Admin offers to which client. A client sees the
  collections it was given.

Per client: ``studio_favourites``, ``studio_rights`` (documented right to use an avatar or voice; its facts never change,
only its decision), ``studio_selections`` (append-only: candidates, choice and reasons, also with a run).

Extended: ``provider_selection_rules`` and ``client_provider_choices`` get the levels channel (``account_id``) and, for the
client's own choices, automation. Existing rows keep their meaning.

Downgrade: refused while a client's record, a collection or a channel or automation setting exists (nothing is deleted).
The catalogue itself is a copy of the providers' lists and is dropped.

Revision ID: 0055_avatar_voice_studio
Revises: 0054_learning_and_limits
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0055_avatar_voice_studio"
down_revision = "0054_learning_and_limits"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
PLATFORM = "current_setting('app.platform_admin', true) = 'on'"
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
BRAND = "coalesce(current_setting('app.brand_id', true), '')"
OPERATOR = f"({PLATFORM} AND {TENANT})"
ID = "^[A-Za-z0-9_-]{1,128}$"
PERSON = f"""provider_id text NOT NULL CHECK (provider_id IN ('heygen', 'elevenlabs', 'mock')),
  kind text NOT NULL CHECK (kind IN ('avatar', 'voice')),
  person_id text NOT NULL CHECK (person_id ~ '{ID}')"""
WHO = "text NOT NULL CHECK (length({}) BETWEEN 1 AND 200)"
RULES, CHOICES = "provider_selection_rules", "client_provider_choices"

DDL = f"""
CREATE TABLE provider_people (
  tenant_id text NOT NULL,
  {PERSON},
  name text NOT NULL DEFAULT '' CHECK (length(name) <= 200),
  group_id text NULL, person_type text NULL, gender text NULL, orientation text NULL, status text NULL,
  engines text[] NOT NULL DEFAULT '{{}}', tags text[] NOT NULL DEFAULT '{{}}', styles text[] NOT NULL DEFAULT '{{}}',
  clothing text[] NOT NULL DEFAULT '{{}}', backgrounds text[] NOT NULL DEFAULT '{{}}',
  languages text[] NOT NULL DEFAULT '{{}}', accents text[] NOT NULL DEFAULT '{{}}',
  facts jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(facts) = 'object'),
  restricted boolean NOT NULL DEFAULT false,
  preview_image_url text NULL CHECK (preview_image_url ~ '^https://'),
  preview_video_url text NULL CHECK (preview_video_url ~ '^https://'),
  preview_audio_url text NULL CHECK (preview_audio_url ~ '^https://'),
  previews_read_at timestamptz NULL,
  source text NOT NULL CHECK (source IN ('file', 'provider', 'built_in')),
  available boolean NOT NULL DEFAULT true,
  first_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  last_seen_at timestamptz NOT NULL,
  gone_at timestamptz NULL,
  PRIMARY KEY (provider_id, kind, person_id)
);
CREATE INDEX provider_people_name_idx ON provider_people (kind, lower(name), person_id);
CREATE INDEX provider_people_group_idx ON provider_people (kind, group_id);
CREATE INDEX provider_people_styles_idx ON provider_people USING gin (styles);

CREATE TABLE provider_people_syncs (
  sync_id uuid PRIMARY KEY,
  tenant_id text NOT NULL,
  provider_id text NOT NULL, kind text NOT NULL,
  source text NOT NULL CHECK (source IN ('file', 'provider')),
  status text NOT NULL CHECK (status IN ('RUNNING', 'DONE', 'PARTIAL', 'FAILED')),
  rows_read integer NOT NULL DEFAULT 0, added integer NOT NULL DEFAULT 0, updated integer NOT NULL DEFAULT 0,
  gone integer NOT NULL DEFAULT 0,
  complete boolean NULL,
  error_code text NULL CHECK (error_code ~ '^[A-Z][A-Z0-9_]{{2,59}}$'),
  started_by {WHO.format('started_by')},
  started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  beat_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  finished_at timestamptz NULL
);
CREATE UNIQUE INDEX provider_people_syncs_one_running ON provider_people_syncs (provider_id) WHERE status = 'RUNNING';

CREATE TABLE provider_catalogue_switch (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  enabled boolean NOT NULL,
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  changed_by {WHO.format('changed_by')},
  changed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE studio_collections (
  collection_id uuid PRIMARY KEY,
  tenant_id text NOT NULL,
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 2 AND 80),
  description text NOT NULL DEFAULT '' CHECK (length(description) <= 500),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'retired')),
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  updated_by {WHO.format('updated_by')},
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX studio_collections_name ON studio_collections (lower(name)) WHERE status = 'active';
CREATE TABLE studio_collection_items (
  collection_id uuid NOT NULL REFERENCES studio_collections(collection_id),
  tenant_id text NOT NULL,
  {PERSON},
  added_by {WHO.format('added_by')},
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (collection_id, provider_id, kind, person_id),
  FOREIGN KEY (provider_id, kind, person_id) REFERENCES provider_people (provider_id, kind, person_id)
);
CREATE TABLE studio_collection_clients (
  collection_id uuid NOT NULL REFERENCES studio_collections(collection_id),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  assigned_by {WHO.format('assigned_by')},
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (collection_id, tenant_id)
);
CREATE INDEX studio_collection_clients_tenant ON studio_collection_clients (tenant_id);

CREATE TABLE studio_favourites (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  {PERSON},
  added_by {WHO.format('added_by')},
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, provider_id, kind, person_id)
);

CREATE TABLE studio_rights (
  right_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  {PERSON} ,
  display_name text NOT NULL CHECK (length(btrim(display_name)) BETWEEN 1 AND 200),
  custom boolean NOT NULL,
  subject text NOT NULL CHECK (subject IN ('self', 'employee', 'contractor', 'stock', 'provider_library')),
  consent_ref text NOT NULL CHECK (length(btrim(consent_ref)) BETWEEN 3 AND 200),
  brands text[] NOT NULL CHECK (cardinality(brands) BETWEEN 1 AND 100),
  languages text[] NOT NULL DEFAULT '{{}}',
  uses text[] NOT NULL CHECK (cardinality(uses) >= 1),
  voice_ids text[] NOT NULL DEFAULT '{{}}',
  expires_on date NOT NULL,
  status text NOT NULL DEFAULT 'REQUESTED' CHECK (status IN ('REQUESTED', 'APPROVED', 'REJECTED', 'REVOKED')),
  requested_by {WHO.format('requested_by')},
  decided_by text NULL, decided_at timestamptz NULL,
  decision_note text NULL CHECK (length(decision_note) <= 500),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (provider_id <> 'mock'),
  CHECK ((status = 'REQUESTED') = (decided_by IS NULL)),
  CHECK (kind = 'voice' OR cardinality(voice_ids) >= 1),
  CHECK (kind = 'avatar' OR cardinality(languages) >= 1),
  -- a person's likeness or voice: two people. A provider's licensed one may be recorded by the Super Admin alone.
  CHECK (status <> 'APPROVED' OR subject IN ('stock', 'provider_library') OR decided_by <> requested_by)
);
CREATE INDEX studio_rights_person ON studio_rights (tenant_id, kind, person_id);

CREATE TABLE studio_selections (
  selection_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  execution_id text NULL CHECK (length(execution_id) BETWEEN 1 AND 128),
  automation_id text NULL CHECK (length(automation_id) <= 128),
  account_id text NULL CHECK (length(account_id) <= 128),
  mode text NOT NULL CHECK (mode IN ('manual', 'automatic')),
  status text NOT NULL CHECK (status IN ('CHOSEN', 'PROPOSED', 'OVERRIDDEN')),
  simulated boolean NOT NULL,
  avatar_provider text NULL, avatar_id text NULL CHECK (avatar_id ~ '{ID}'),
  voice_provider text NULL, voice_id text NULL CHECK (voice_id ~ '{ID}'),
  presenter_engine text NULL,
  ask jsonb NOT NULL CHECK (jsonb_typeof(ask) = 'object'),
  result jsonb NOT NULL CHECK (jsonb_typeof(result) = 'object'),
  supersedes uuid NULL REFERENCES studio_selections(selection_id),
  made_by {WHO.format('made_by')},
  made_by_human boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
-- one first choice per run; a manual change names the choice it replaces, and each is replaced at most once
CREATE UNIQUE INDEX studio_selections_run ON studio_selections (tenant_id, execution_id)
  WHERE execution_id IS NOT NULL AND supersedes IS NULL;
CREATE UNIQUE INDEX studio_selections_next ON studio_selections (supersedes) WHERE supersedes IS NOT NULL;
CREATE INDEX studio_selections_recent ON studio_selections (tenant_id, brand_id, created_at DESC);

ALTER TABLE {RULES} ADD COLUMN account_id text NULL REFERENCES social_accounts(account_id);
ALTER TABLE {RULES} ADD CONSTRAINT {RULES}_channel_brand CHECK (account_id IS NULL OR brand_id IS NOT NULL);
DROP INDEX {RULES}_one_active;
CREATE UNIQUE INDEX {RULES}_one_active ON {RULES} (coalesce(tenant_id, ''), coalesce(brand_id, ''),
  coalesce(account_id, ''), coalesce(automation_id, ''), coalesce(language, ''), coalesce(content_type, ''),
  coalesce(min_seconds, 0), coalesce(max_seconds, 0)) WHERE status = 'active';
ALTER TABLE {CHOICES} ADD COLUMN account_id text NULL REFERENCES social_accounts(account_id);
ALTER TABLE {CHOICES} ADD COLUMN automation_id text NULL CHECK (length(automation_id) BETWEEN 1 AND 128);
ALTER TABLE {CHOICES} ADD CONSTRAINT {CHOICES}_levels CHECK ((account_id IS NULL AND automation_id IS NULL)
  OR brand_id IS NOT NULL);
DROP INDEX {CHOICES}_one;
CREATE UNIQUE INDEX {CHOICES}_one ON {CHOICES} (tenant_id, coalesce(brand_id, ''), coalesce(account_id, ''),
  coalesce(automation_id, ''));
"""

GUARD = f"""
CREATE FUNCTION studio_rights_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (to_jsonb(NEW) - ARRAY['status', 'decided_by', 'decided_at', 'decision_note'])
     IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['status', 'decided_by', 'decided_at', 'decision_note']) THEN
    RAISE EXCEPTION 'the facts of a recorded right do not change' USING ERRCODE = 'check_violation';
  END IF;
  IF NOT (OLD.status = 'REQUESTED' AND NEW.status IN ('APPROVED', 'REJECTED')
          OR OLD.status = 'APPROVED' AND NEW.status = 'REVOKED') THEN
    RAISE EXCEPTION 'this right is already decided' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION {RULES}_channel_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.account_id IS DISTINCT FROM OLD.account_id THEN
    RAISE EXCEPTION 'the scope of a selection does not change' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
"""
CATALOGUE = ("provider_people", "provider_people_syncs", "provider_catalogue_switch")
COLLECTIONS = ("studio_collections", "studio_collection_items")
CLIENT = ("studio_favourites", "studio_rights", "studio_selections")
ALL = (*CATALOGUE, *COLLECTIONS, "studio_collection_clients", *CLIENT)
APPEND_ONLY = ("provider_catalogue_switch", "studio_selections")
KEEP = ("provider_people", "provider_people_syncs", "studio_collections", "studio_rights")
GRANTS = {"provider_people": "SELECT, INSERT, UPDATE", "provider_people_syncs": "SELECT, INSERT, UPDATE",
          "provider_catalogue_switch": "SELECT, INSERT", "studio_collections": "SELECT, INSERT, UPDATE",
          "studio_collection_items": "SELECT, INSERT, UPDATE, DELETE", "studio_collection_clients": "SELECT, INSERT, DELETE",
          "studio_favourites": "SELECT, INSERT, DELETE", "studio_rights": "SELECT, INSERT, UPDATE",
          "studio_selections": "SELECT, INSERT"}


def _policy(table: str, name: str, cmd: str, using: str | None = None, check: str | None = None) -> None:
    op.execute(f"CREATE POLICY {table}_{name} ON {table} FOR {cmd}" + (f" USING ({using})" if using else "")
               + (f" WITH CHECK ({check})" if check else ""))


def upgrade() -> None:
    op.execute(DDL)
    op.execute(GUARD)
    for t in ALL:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT {GRANTS[t]} ON {t} TO {APP_ROLE}")
    for t in APPEND_ONLY:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    for t in KEEP:
        op.execute(f"CREATE TRIGGER {t}_no_delete BEFORE DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"GRANT USAGE ON SEQUENCE provider_catalogue_switch_seq_seq TO {APP_ROLE}")
    op.execute("CREATE TRIGGER studio_rights_guard BEFORE UPDATE ON studio_rights FOR EACH ROW EXECUTE FUNCTION studio_rights_guard()")
    op.execute(f"CREATE TRIGGER {RULES}_channel_guard BEFORE UPDATE ON {RULES} FOR EACH ROW"
               f" EXECUTE FUNCTION {RULES}_channel_guard()")
    # the providers' public entries are open to every client; an account's own ones need an approved record of that client
    _policy("provider_people", "read", "SELECT", f"NOT restricted OR {PLATFORM} OR EXISTS (SELECT 1 FROM studio_rights r WHERE"
            " r.tenant_id = current_setting('app.tenant_id', true) AND r.status = 'APPROVED' AND"
            " r.provider_id = provider_people.provider_id AND r.kind = provider_people.kind"
            " AND r.person_id = provider_people.person_id)")
    for t in ("provider_people_syncs", "provider_catalogue_switch"):
        _policy(t, "read", "SELECT", OPERATOR)
    for t in COLLECTIONS:
        _policy(t, "read", "SELECT", f"{PLATFORM} OR EXISTS (SELECT 1 FROM studio_collection_clients a WHERE a.collection_id ="
                f" {t}.collection_id AND a.tenant_id = current_setting('app.tenant_id', true))")
    for t in (*CATALOGUE, *COLLECTIONS):
        _policy(t, "insert", "INSERT", check=OPERATOR)
        if "UPDATE" in GRANTS[t]:
            _policy(t, "update", "UPDATE", OPERATOR, OPERATOR)
    _policy("studio_collection_items", "delete", "DELETE", OPERATOR)
    _policy("studio_collection_clients", "read", "SELECT", f"{TENANT} OR {PLATFORM}")
    # the platform names the client in the row: its own claim is the operator's
    _policy("studio_collection_clients", "insert", "INSERT", check=f"{PLATFORM} AND current_setting('app.tenant_id', true) <> ''")
    _policy("studio_collection_clients", "delete", "DELETE", f"{PLATFORM} AND current_setting('app.tenant_id', true) <> ''")
    _policy("studio_favourites", "all", "ALL", TENANT, TENANT)
    _policy("studio_rights", "read", "SELECT", TENANT)
    _policy("studio_rights", "insert", "INSERT", check=f"{TENANT} AND status = 'REQUESTED'")
    _policy("studio_rights", "update", "UPDATE", TENANT, f"{TENANT} AND ({PLATFORM} OR status = 'REVOKED')")
    seen = f"{TENANT} AND ({BRAND} = '' OR brand_id = {BRAND})"
    _policy("studio_selections", "read", "SELECT", seen)
    _policy("studio_selections", "insert", "INSERT", check=seen)
    op.execute("CREATE TRIGGER studio_selections_brand_of_tenant BEFORE INSERT ON studio_selections FOR EACH ROW"
               " EXECUTE FUNCTION m41ld_brand_of_tenant()")


def downgrade() -> None:
    held = ("studio_favourites", "studio_rights", "studio_selections", "studio_collections")
    for t in (*held, RULES, CHOICES):  # the owner must see every row for the guard query
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"""
    DO $$
    BEGIN
      IF {' OR '.join(f'EXISTS (SELECT 1 FROM {t})' for t in held)}
         OR EXISTS (SELECT 1 FROM {RULES} WHERE account_id IS NOT NULL)
         OR EXISTS (SELECT 1 FROM {CHOICES} WHERE account_id IS NOT NULL OR automation_id IS NOT NULL) THEN
        RAISE EXCEPTION 'STUDIO_RECORDS_PRESENT: 0055 cannot be downgraded while studio records exist (nothing is deleted)';
      END IF;
    END $$;
    """)
    for t in (RULES, CHOICES):
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP TRIGGER {RULES}_channel_guard ON {RULES}")
    op.execute(f"DROP FUNCTION {RULES}_channel_guard()")
    op.execute(f"DROP INDEX {RULES}_one_active")
    op.execute(f"DROP INDEX {CHOICES}_one")
    op.execute(f"ALTER TABLE {RULES} DROP COLUMN account_id")
    op.execute(f"ALTER TABLE {CHOICES} DROP COLUMN account_id, DROP COLUMN automation_id")
    op.execute(f"""CREATE UNIQUE INDEX {RULES}_one_active ON {RULES} (coalesce(tenant_id, ''), coalesce(brand_id, ''),
      coalesce(automation_id, ''), coalesce(language, ''), coalesce(content_type, ''), coalesce(min_seconds, 0),
      coalesce(max_seconds, 0)) WHERE status = 'active'""")
    op.execute(f"CREATE UNIQUE INDEX {CHOICES}_one ON {CHOICES} (tenant_id, coalesce(brand_id, ''))")
    op.execute("DROP POLICY provider_people_read ON provider_people")
    for t in ("studio_selections", "studio_favourites", "studio_rights", "studio_collection_clients", "studio_collection_items",
              "studio_collections", "provider_catalogue_switch", "provider_people_syncs", "provider_people"):
        op.execute(f"DROP TABLE {t} CASCADE" if t == "studio_collection_clients" else f"DROP TABLE {t}")
    op.execute("DROP FUNCTION studio_rights_guard()")

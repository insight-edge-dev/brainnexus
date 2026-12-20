"""Identity: OIDC users, tenant memberships, server-side sessions (sandbox, pre-T00, batch 7 lane B). Additive.

* ``users``: one row per IdP identity, ``UNIQUE (issuer, subject)``. Email is not stored and never identifies anyone.
  Not tenant-owned, so its RLS predicate is: the identity named by the transaction-local ``app.oidc_issuer`` /
  ``app.oidc_subject`` settings (login, membership grant), OR the user holds a membership visible in the current
  tenant (``tenant_memberships`` is itself tenant-RLS'd, so a tenant can never see another tenant's users).
* ``tenant_memberships``: the server-side authority for tenant/brand/property scope and the maximum roles of a user;
  ``kind`` client|internal (client rows may only hold ``client_viewer``); one active row per user and exact scope;
  an ``actor_id`` belongs to exactly one user inside a tenant (trigger); roles and scope are immutable (a change is
  revoke + new grant); ``active`` can only go true -> false. Forced RLS tenant predicate. No DELETE grant.
* ``auth_sessions``: SHA-256 token digest only (never the token), idle + absolute expiry, ``revoked_at`` (set once,
  never cleared), rotation chain (``rotated_from``), ``acr``/``amr``/``mfa``. Forced RLS tenant predicate; identity
  columns immutable, ``last_seen_at`` monotonic, the absolute deadline cannot move (trigger). No DELETE grant.
* Session lookup happens before the tenant is known (the cookie is the only input). ``auth_session_lookup(digest)``
  is a ``SECURITY DEFINER`` function (owner role, fixed ``search_path``) returning only ``(session_row_id,
  tenant_id)`` of a non-revoked session with exactly that digest. Inside it a transaction-local
  ``app.session_digest`` satisfies a SELECT policy that applies to the owner role only, so the application role can
  never read sessions by digest directly, and cannot enumerate: the digest of an unknown token matches nothing.
  Every further read/write is tenant-scoped under the normal predicate. (Proposed ADR text in
  ``docs/sandbox/B7_B_auth.md``.)
* Login, logout, rotation and revocation are recorded in the existing append-only, HMAC-chained ``audit_log``.

Revision ID: 0013_identity
Revises: 0012_memory_embeddings
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0013_identity"
down_revision = "0012_memory_embeddings"
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE = _DB.app_role
OWNER_ROLE = _DB.owner_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
IDENTITY_PRED = ("(issuer = current_setting('app.oidc_issuer', true)"
                 " AND subject = current_setting('app.oidc_subject', true))")

DDL = r"""
CREATE TABLE users (
  user_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  issuer text NOT NULL CHECK (length(issuer) BETWEEN 8 AND 512),
  subject text NOT NULL CHECK (length(subject) BETWEEN 1 AND 255),
  created_at timestamptz NOT NULL DEFAULT now(),
  last_login_at timestamptz,
  disabled_at timestamptz,
  UNIQUE (issuer, subject)
);

CREATE TABLE tenant_memberships (
  membership_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(user_id),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text,
  property_id text,
  actor_id text NOT NULL CHECK (actor_id ~ '^[A-Za-z0-9_.:-]{1,128}$'),
  roles text[] NOT NULL CHECK (cardinality(roles) BETWEEN 1 AND 16),
  kind text NOT NULL CHECK (kind IN ('internal','client')),
  human boolean NOT NULL DEFAULT true,
  active boolean NOT NULL DEFAULT true,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  revoked_at timestamptz,
  revoked_by text,
  CHECK (kind = 'internal' OR roles <@ ARRAY['client_viewer']::text[]),
  CHECK (kind = 'client' OR NOT (roles && ARRAY['client_viewer']::text[])),
  CHECK (property_id IS NULL OR brand_id IS NOT NULL),
  CHECK (active = (revoked_at IS NULL))
);
CREATE UNIQUE INDEX tenant_memberships_active_scope ON tenant_memberships
  (user_id, tenant_id, coalesce(brand_id, ''), coalesce(property_id, '')) WHERE active;
CREATE INDEX tenant_memberships_actor ON tenant_memberships (tenant_id, actor_id);

CREATE FUNCTION tenant_memberships_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF EXISTS (SELECT 1 FROM tenant_memberships m WHERE m.tenant_id = NEW.tenant_id
               AND m.actor_id = NEW.actor_id AND m.user_id <> NEW.user_id) THEN
      RAISE EXCEPTION 'actor % already belongs to another user in this tenant', NEW.actor_id;
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.membership_id <> OLD.membership_id OR NEW.user_id <> OLD.user_id OR NEW.tenant_id <> OLD.tenant_id
     OR NEW.brand_id IS DISTINCT FROM OLD.brand_id OR NEW.property_id IS DISTINCT FROM OLD.property_id
     OR NEW.actor_id <> OLD.actor_id OR NEW.roles <> OLD.roles OR NEW.kind <> OLD.kind OR NEW.human <> OLD.human
     OR NEW.created_by <> OLD.created_by OR NEW.created_at <> OLD.created_at THEN
    RAISE EXCEPTION 'tenant_memberships scope, roles and identity are immutable (revoke and grant anew)';
  END IF;
  IF NEW.active AND NOT OLD.active THEN
    RAISE EXCEPTION 'a revoked membership cannot be reactivated';
  END IF;
  IF NOT OLD.active AND (NEW.revoked_at IS DISTINCT FROM OLD.revoked_at OR NEW.revoked_by IS DISTINCT FROM OLD.revoked_by) THEN
    RAISE EXCEPTION 'a revoked membership is immutable';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER tenant_memberships_guard BEFORE INSERT OR UPDATE ON tenant_memberships
  FOR EACH ROW EXECUTE FUNCTION tenant_memberships_guard();

CREATE TABLE auth_sessions (
  session_row_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id text NOT NULL CHECK (session_id ~ '^[0-9a-f]{24}$'),
  token_sha256 text NOT NULL UNIQUE CHECK (token_sha256 ~ '^[0-9a-f]{64}$'),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text,
  property_id text,
  user_id uuid REFERENCES users(user_id),
  membership_id uuid REFERENCES tenant_memberships(membership_id),
  actor_id text NOT NULL,
  roles text[] NOT NULL,
  human boolean NOT NULL,
  auth_method text NOT NULL CHECK (auth_method IN ('oidc','dev_token')),
  issuer text,
  acr text CHECK (acr IS NULL OR length(acr) <= 256),
  amr text[] NOT NULL DEFAULT '{}' CHECK (cardinality(amr) <= 16),
  mfa boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL,
  last_seen_at timestamptz NOT NULL,
  idle_timeout_s integer NOT NULL CHECK (idle_timeout_s BETWEEN 60 AND 3600),
  absolute_expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  revoked_reason text CHECK (revoked_reason IN ('logout','revoked','actor_revoked','rotated','expired','idle')),
  rotated_from uuid REFERENCES auth_sessions(session_row_id),
  CHECK (absolute_expires_at > created_at AND absolute_expires_at <= created_at + interval '24 hours'),
  CHECK ((revoked_at IS NULL) = (revoked_reason IS NULL)),
  CHECK (auth_method <> 'oidc' OR (user_id IS NOT NULL AND membership_id IS NOT NULL AND issuer IS NOT NULL))
);
CREATE INDEX auth_sessions_actor ON auth_sessions (tenant_id, actor_id) WHERE revoked_at IS NULL;
CREATE INDEX auth_sessions_family ON auth_sessions (tenant_id, session_id);

CREATE FUNCTION auth_sessions_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF ROW(NEW.session_row_id, NEW.session_id, NEW.token_sha256, NEW.tenant_id, NEW.brand_id, NEW.property_id,
         NEW.user_id, NEW.membership_id, NEW.actor_id, NEW.roles, NEW.human, NEW.auth_method, NEW.issuer, NEW.acr,
         NEW.amr, NEW.mfa, NEW.created_at, NEW.idle_timeout_s, NEW.absolute_expires_at, NEW.rotated_from)
     IS DISTINCT FROM
     ROW(OLD.session_row_id, OLD.session_id, OLD.token_sha256, OLD.tenant_id, OLD.brand_id, OLD.property_id,
         OLD.user_id, OLD.membership_id, OLD.actor_id, OLD.roles, OLD.human, OLD.auth_method, OLD.issuer, OLD.acr,
         OLD.amr, OLD.mfa, OLD.created_at, OLD.idle_timeout_s, OLD.absolute_expires_at, OLD.rotated_from) THEN
    RAISE EXCEPTION 'auth_sessions identity, scope, roles and deadlines are immutable';
  END IF;
  IF OLD.revoked_at IS NOT NULL THEN
    RAISE EXCEPTION 'a revoked session is immutable';
  END IF;
  IF NEW.last_seen_at < OLD.last_seen_at THEN
    RAISE EXCEPTION 'last_seen_at cannot move backwards';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER auth_sessions_guard BEFORE UPDATE ON auth_sessions
  FOR EACH ROW EXECUTE FUNCTION auth_sessions_guard();

CREATE FUNCTION auth_session_lookup(p_digest text) RETURNS TABLE (session_row_id uuid, tenant_id text)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  IF p_digest IS NULL OR p_digest !~ '^[0-9a-f]{64}$' THEN
    RETURN;
  END IF;
  PERFORM set_config('app.session_digest', p_digest, true);
  RETURN QUERY SELECT s.session_row_id, s.tenant_id FROM public.auth_sessions s
    WHERE s.token_sha256 = p_digest AND s.revoked_at IS NULL;
  PERFORM set_config('app.session_digest', '', true);
END $$;
REVOKE ALL ON FUNCTION auth_session_lookup(text) FROM PUBLIC;
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in ("users", "tenant_memberships", "auth_sessions"):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY users_visible ON users USING ({IDENTITY_PRED} OR EXISTS (SELECT 1 FROM"
               " tenant_memberships m WHERE m.user_id = users.user_id)) WITH CHECK ("
               f"{IDENTITY_PRED})")
    for t in ("tenant_memberships", "auth_sessions"):
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
    op.execute(f'CREATE POLICY auth_sessions_digest_lookup ON auth_sessions FOR SELECT TO "{OWNER_ROLE}"'
               " USING (token_sha256 = current_setting('app.session_digest', true))")
    op.execute(f"GRANT SELECT, INSERT ON users TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (last_login_at, disabled_at) ON users TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON tenant_memberships TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (active, revoked_at, revoked_by) ON tenant_memberships TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON auth_sessions TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (last_seen_at, revoked_at, revoked_reason) ON auth_sessions TO {APP_ROLE}")
    op.execute(f"GRANT EXECUTE ON FUNCTION auth_session_lookup(text) TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS auth_session_lookup(text)")
    op.execute("DROP TABLE IF EXISTS auth_sessions")
    op.execute("DROP FUNCTION IF EXISTS auth_sessions_guard()")
    op.execute("DROP POLICY IF EXISTS users_visible ON users")  # depends on tenant_memberships
    op.execute("DROP TABLE IF EXISTS tenant_memberships")
    op.execute("DROP FUNCTION IF EXISTS tenant_memberships_guard()")
    op.execute("DROP TABLE IF EXISTS users")

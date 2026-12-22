"""Mission 39 lane H (2026-12-22): client invitations, member lifecycle, account-scoped members and independent
approval sign-offs (sandbox, pre-T00; PROPOSED beyond RC4 where marked in docs/sandbox/ONBOARDING_AND_APPROVALS.md).

* ``client_invitations``: single-use invitations. Only the SHA-256 digest of the token is stored (never the token),
  with an expiry (<= 30 days), revocation, a failed-attempt counter and a lock. The invitee is named by a normalized
  e-mail address and/or an expected IdP subject; acceptance binds the authenticated OIDC identity. Terminal states
  (accepted, revoked, expired, locked) never change again (trigger).
* ``client_invitation_attempts``: append-only acceptance attempts (outcome, reason, keyed subject hash only); used
  for the per-identity rate limit. Never a token.
* ``client_team_members`` gains the member lifecycle ``invited -> active -> suspended -> removed`` (``disabled`` stays
  valid for Mission 38 rows), ``removed`` is terminal (trigger), an optional ``account_ids`` scope (specific social
  accounts), the bound ``user_id`` and a ``status_reason``. The role allowlist gains ``financial_reviewer``, which is an
  approval power (never combined with ``tenant_admin``).
* ``client_member_events``: append-only lifecycle history (from/to, member version, who, why).
* ``approvals`` gains ``content_version`` (bumped on every content revision), ``invalidated_at`` /
  ``invalidated_reason``.
* ``approval_signoffs``: append-only individual sign-offs bound to the approval's asset hash AND content version,
  with the signer's actor, IdP user and a deterministic ``human_key`` (one human = one key across sessions, roles
  and actor ids), the capacity (``content`` | ``financial``) and an expiry. A trigger refuses a second live sign-off
  by the same human on the same content version.

Forced RLS with the tenant predicate on every new table. No cross-tenant policy is added.

Revision ID: 0033_invitations_approvals
Revises: 0032_youtube_publishing  (CENTRAL MUST RE-CHAIN: this lane was developed in parallel with the lane that
creates 0032; for local tests ``down_revision`` is temporarily set to ``0031_manual_takeover`` below. The central owner
sets it to ``0032_youtube_publishing`` when integrating.)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0033_invitations_approvals"
# TEMPORARY (lane H local runs): central re-chains to "0032_youtube_publishing" at integration.
down_revision = "0031_manual_takeover"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
TEAM_ROLES = ("'tenant_admin','brand_editor','publisher','sandbox_reviewer','sandbox_approver','viewer',"
              "'billing_approver','client_viewer','financial_reviewer'")
OLD_TEAM_ROLES = ("'tenant_admin','brand_editor','publisher','sandbox_reviewer','sandbox_approver','viewer',"
                  "'billing_approver','client_viewer'")
ACTOR_RE = "^[A-Za-z0-9_.:-]{1,128}$"

DROP_ROSTER_CHECKS = r"""
DO $$
DECLARE c record;
BEGIN
  FOR c IN SELECT conname, pg_get_constraintdef(oid) AS def FROM pg_constraint
           WHERE conrelid = 'client_team_members'::regclass AND contype = 'c' LOOP
    IF c.def LIKE '%status%' OR c.def LIKE '%roles <@%' THEN
      EXECUTE format('ALTER TABLE client_team_members DROP CONSTRAINT %I', c.conname);
    END IF;
  END LOOP;
END $$;
"""

DDL = rf"""
-- ---- roster: lifecycle, account scope, IdP binding, financial reviewer ---------------------------------------
ALTER TABLE client_team_members
  ADD COLUMN account_ids text[] NULL
    CHECK (account_ids IS NULL OR (cardinality(account_ids) BETWEEN 1 AND 50)),
  ADD COLUMN user_id uuid NULL,
  ADD COLUMN status_reason text NULL CHECK (status_reason IS NULL OR length(status_reason) BETWEEN 1 AND 500);
ALTER TABLE client_team_members
  ADD CONSTRAINT client_team_members_status_m39
    CHECK (status IN ('invited','active','suspended','removed','disabled')),
  ADD CONSTRAINT client_team_members_roles_m39
    CHECK (cardinality(roles) BETWEEN 1 AND 8 AND roles <@ ARRAY[{TEAM_ROLES}]::text[]),
  ADD CONSTRAINT client_team_members_admin_financial_sep
    CHECK (NOT ('tenant_admin' = ANY(roles) AND 'financial_reviewer' = ANY(roles)));

CREATE FUNCTION client_team_members_terminal() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'team members are never deleted (status removed is the end state)' USING ERRCODE = '42501';
  END IF;
  IF OLD.status = 'removed' AND (NEW.status <> 'removed' OR NEW.roles <> OLD.roles
       OR NEW.brand_id IS DISTINCT FROM OLD.brand_id OR NEW.account_ids IS DISTINCT FROM OLD.account_ids) THEN
    RAISE EXCEPTION 'a removed team member cannot change again' USING ERRCODE = '42501';
  END IF;
  IF OLD.user_id IS NOT NULL AND NEW.user_id IS DISTINCT FROM OLD.user_id THEN
    RAISE EXCEPTION 'the bound identity of a team member is immutable' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER client_team_members_terminal BEFORE UPDATE OR DELETE ON client_team_members
  FOR EACH ROW EXECUTE FUNCTION client_team_members_terminal();

CREATE TABLE client_member_events (
  event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  actor_id text NOT NULL CHECK (actor_id ~ '{ACTOR_RE}'),
  from_status text NULL,
  to_status text NOT NULL CHECK (to_status IN ('invited','active','suspended','removed','disabled')),
  member_version integer NOT NULL CHECK (member_version >= 0),
  changed_by text NOT NULL CHECK (length(changed_by) BETWEEN 1 AND 128),
  reason text NULL CHECK (reason IS NULL OR length(reason) <= 500),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX client_member_events_member ON client_member_events (tenant_id, actor_id, created_at);
CREATE TRIGGER client_member_events_append_only BEFORE UPDATE OR DELETE ON client_member_events
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER client_member_events_no_truncate BEFORE TRUNCATE ON client_member_events
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

-- ---- invitations --------------------------------------------------------------------------------------------
CREATE TABLE client_invitations (
  invitation_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  token_sha256 text NOT NULL UNIQUE CHECK (token_sha256 ~ '^[0-9a-f]{{64}}$'),
  email_normalized text NULL CHECK (email_normalized IS NULL OR (length(email_normalized) BETWEEN 3 AND 254
                                    AND email_normalized ~ '^[^@\s]+@[^@\s]+$' AND email_normalized = lower(email_normalized))),
  subject_binding text NULL CHECK (subject_binding IS NULL OR length(subject_binding) BETWEEN 1 AND 255),
  actor_id text NOT NULL CHECK (actor_id ~ '{ACTOR_RE}'),
  display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 200),
  roles text[] NOT NULL CHECK (cardinality(roles) BETWEEN 1 AND 8 AND roles <@ ARRAY[{TEAM_ROLES}]::text[]),
  kind text NOT NULL CHECK (kind IN ('internal','client')),
  brand_id text NULL REFERENCES brands(brand_id),
  account_ids text[] NULL CHECK (account_ids IS NULL OR (cardinality(account_ids) BETWEEN 1 AND 50)),
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','revoked','expired','locked')),
  expires_at timestamptz NOT NULL,
  failed_attempts integer NOT NULL DEFAULT 0 CHECK (failed_attempts >= 0),
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 128),
  created_at timestamptz NOT NULL DEFAULT now(),
  accepted_at timestamptz NULL,
  accepted_user_id uuid NULL,
  accepted_subject_hash text NULL,
  revoked_at timestamptz NULL,
  revoked_by text NULL,
  revoked_reason text NULL CHECK (revoked_reason IS NULL OR length(revoked_reason) BETWEEN 1 AND 500),
  version integer NOT NULL DEFAULT 0 CHECK (version >= 0),
  CHECK (email_normalized IS NOT NULL OR subject_binding IS NOT NULL),
  CHECK ((status = 'accepted') = (accepted_at IS NOT NULL)),
  CHECK (status <> 'accepted' OR accepted_user_id IS NOT NULL),
  CHECK ((status = 'revoked') = (revoked_at IS NOT NULL)),
  CHECK (expires_at > created_at AND expires_at <= created_at + interval '30 days'),
  CHECK (kind = 'internal' OR roles <@ ARRAY['client_viewer']::text[]),
  CHECK (kind = 'client' OR NOT (roles && ARRAY['client_viewer']::text[])),
  CHECK (NOT ('tenant_admin' = ANY(roles)) OR brand_id IS NULL),
  CHECK (NOT ('tenant_admin' = ANY(roles) AND roles && ARRAY['sandbox_approver','billing_approver',
                                                                'financial_reviewer']::text[]))
);
CREATE UNIQUE INDEX client_invitations_one_pending ON client_invitations (tenant_id, actor_id)
  WHERE status = 'pending';
CREATE INDEX client_invitations_tenant ON client_invitations (tenant_id, created_at DESC);

CREATE FUNCTION client_invitations_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'invitations are never deleted' USING ERRCODE = '42501';
  END IF;
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.token_sha256 <> OLD.token_sha256 OR NEW.actor_id <> OLD.actor_id
     OR NEW.roles <> OLD.roles OR NEW.kind <> OLD.kind OR NEW.brand_id IS DISTINCT FROM OLD.brand_id
     OR NEW.account_ids IS DISTINCT FROM OLD.account_ids OR NEW.email_normalized IS DISTINCT FROM OLD.email_normalized
     OR NEW.subject_binding IS DISTINCT FROM OLD.subject_binding OR NEW.expires_at <> OLD.expires_at
     OR NEW.created_by <> OLD.created_by OR NEW.created_at <> OLD.created_at THEN
    RAISE EXCEPTION 'invitation terms are immutable' USING ERRCODE = '42501';
  END IF;
  IF OLD.status <> 'pending' THEN
    RAISE EXCEPTION 'a % invitation is final', OLD.status USING ERRCODE = '42501';
  END IF;
  IF NEW.version <> OLD.version + 1 THEN
    RAISE EXCEPTION 'invitation version must increase by exactly one' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER client_invitations_guard BEFORE UPDATE OR DELETE ON client_invitations
  FOR EACH ROW EXECUTE FUNCTION client_invitations_guard();
CREATE TRIGGER client_invitations_no_truncate BEFORE TRUNCATE ON client_invitations
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

CREATE TABLE client_invitation_attempts (
  attempt_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  invitation_id uuid NULL REFERENCES client_invitations(invitation_id),
  subject_hash text NULL CHECK (subject_hash IS NULL OR length(subject_hash) BETWEEN 8 AND 64),
  outcome text NOT NULL CHECK (outcome IN ('accepted','refused')),
  reason text NOT NULL CHECK (reason ~ '^[A-Z][A-Z0-9_]{{2,63}}$'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX client_invitation_attempts_subject ON client_invitation_attempts (tenant_id, subject_hash, created_at);
CREATE TRIGGER client_invitation_attempts_append_only BEFORE UPDATE OR DELETE ON client_invitation_attempts
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER client_invitation_attempts_no_truncate BEFORE TRUNCATE ON client_invitation_attempts
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

-- ---- approvals: content binding + individual sign-offs ------------------------------------------------------
ALTER TABLE approvals
  ADD COLUMN content_version integer NOT NULL DEFAULT 1 CHECK (content_version >= 1),
  ADD COLUMN invalidated_at timestamptz NULL,
  ADD COLUMN invalidated_reason text NULL CHECK (invalidated_reason IS NULL OR length(invalidated_reason) <= 500);

CREATE TABLE approval_signoffs (
  signoff_id uuid PRIMARY KEY,
  tenant_id text NOT NULL,
  brand_id text NULL,
  approval_id uuid NOT NULL REFERENCES approvals(approval_id),
  approver_actor_id text NOT NULL CHECK (length(approver_actor_id) BETWEEN 1 AND 128),
  approver_user_id uuid NULL,
  human_key text NOT NULL CHECK (length(human_key) BETWEEN 3 AND 200),
  session_id text NULL CHECK (session_id IS NULL OR length(session_id) <= 64),
  approver_human boolean NOT NULL,
  roles text[] NOT NULL CHECK (cardinality(roles) BETWEEN 1 AND 16),
  capacity text NOT NULL CHECK (capacity IN ('content','financial')),
  decision text NOT NULL CHECK (decision IN ('approve','reject')),
  asset_sha256 text NOT NULL CHECK (length(asset_sha256) BETWEEN 1 AND 128),
  content_version integer NOT NULL CHECK (content_version >= 1),
  policy text NOT NULL CHECK (policy IN ('single_independent','dual_independent')),
  note text NULL CHECK (note IS NULL OR length(note) <= 1000),
  synthetic boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  expires_at timestamptz NOT NULL,
  CHECK (expires_at > created_at),
  CHECK (capacity <> 'financial' OR 'financial_reviewer' = ANY(roles))
);
CREATE INDEX approval_signoffs_approval ON approval_signoffs (tenant_id, approval_id, content_version);

CREATE FUNCTION approval_signoffs_one_per_human() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM approval_signoffs s WHERE s.approval_id = NEW.approval_id
             AND s.content_version = NEW.content_version AND s.human_key = NEW.human_key
             AND s.expires_at > NEW.created_at) THEN
    RAISE EXCEPTION 'this human already holds a live sign-off on this content version' USING ERRCODE = '23505';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER approval_signoffs_one_per_human BEFORE INSERT ON approval_signoffs
  FOR EACH ROW EXECUTE FUNCTION approval_signoffs_one_per_human();
CREATE TRIGGER approval_signoffs_append_only BEFORE UPDATE OR DELETE ON approval_signoffs
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER approval_signoffs_no_truncate BEFORE TRUNCATE ON approval_signoffs
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""

NEW_TABLES = ("client_member_events", "client_invitations", "client_invitation_attempts", "approval_signoffs")


def upgrade() -> None:
    op.execute(DROP_ROSTER_CHECKS)
    op.execute(DDL)
    for t in NEW_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (status, failed_attempts, accepted_at, accepted_user_id, accepted_subject_hash,"
               f" revoked_at, revoked_by, revoked_reason, version) ON client_invitations TO {APP_ROLE}")
    # The roster's new lifecycle columns (0027 granted column-level UPDATE on the original ones only).
    op.execute(f"GRANT UPDATE (account_ids, user_id, status_reason) ON client_team_members TO {APP_ROLE}")


def downgrade() -> None:
    for t in ("approval_signoffs", "client_invitation_attempts", "client_invitations", "client_member_events"):
        op.execute(f"DROP TABLE IF EXISTS {t}")
    for f in ("approval_signoffs_one_per_human", "client_invitations_guard"):
        op.execute(f"DROP FUNCTION IF EXISTS {f}()")
    op.execute("ALTER TABLE approvals DROP COLUMN IF EXISTS invalidated_reason, DROP COLUMN IF EXISTS invalidated_at,"
               " DROP COLUMN IF EXISTS content_version")
    op.execute("DROP TRIGGER IF EXISTS client_team_members_terminal ON client_team_members")
    op.execute("DROP FUNCTION IF EXISTS client_team_members_terminal()")
    # The only data change: lifecycle states outside the 0027 set map to the nearest 0027 state, and the
    # financial_reviewer role is dropped from rows (removed from roles; a row left with no role is disabled with
    # its original first role kept, so the 0027 CHECK holds).
    op.execute("UPDATE client_team_members SET status = CASE WHEN status IN ('invited','suspended','removed')"
               " THEN 'disabled' ELSE status END, roles = CASE WHEN cardinality(array_remove(roles,"
               " 'financial_reviewer')) > 0 THEN array_remove(roles, 'financial_reviewer') ELSE ARRAY['viewer'] END,"
               " version = version + 1 WHERE status IN ('invited','suspended','removed')"
               " OR 'financial_reviewer' = ANY(roles)")
    op.execute("ALTER TABLE client_team_members DROP CONSTRAINT IF EXISTS client_team_members_status_m39,"
               " DROP CONSTRAINT IF EXISTS client_team_members_roles_m39,"
               " DROP CONSTRAINT IF EXISTS client_team_members_admin_financial_sep")
    op.execute("ALTER TABLE client_team_members DROP COLUMN IF EXISTS status_reason, DROP COLUMN IF EXISTS user_id,"
               " DROP COLUMN IF EXISTS account_ids")
    op.execute(f"ALTER TABLE client_team_members ADD CHECK (status IN ('active','disabled')),"
               f" ADD CHECK (cardinality(roles) BETWEEN 1 AND 8 AND roles <@ ARRAY[{OLD_TEAM_ROLES}]::text[])")

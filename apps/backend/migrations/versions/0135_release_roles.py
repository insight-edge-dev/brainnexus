"""Mission 48 (PROPOSED ADR-0088; extends ADR-0075 and ADR-0083): the two people of a release can be given their role in the application.

``release_reviewer`` (independent review, T47) and ``release_human`` (GO, T50) existed at the sign-in and in the publish rules, but neither the team
list nor an invitation could hold them. On a server nobody could therefore review or release a publication. Both lists take the roles now.

The database keeps the separation whatever a program believes: one member never holds both roles, and never one of them together with the administration
of the client. That a platform administrator appoints them is checked by the application (``core.team.release_role``), as for ``billing_approver``.

Nobody gets a role by this migration, no switch is opened and no row is changed.

Downgrade: refused while somebody holds one of the roles or is invited to it (nothing is deleted, no role is taken away silently).

Revision ID: 0135_release_roles
Revises: 0129_ai_governance
"""

from alembic import op

revision = "0135_release_roles"
down_revision = "0129_ai_governance"
branch_labels = None
depends_on = None

TABLES = ("client_team_members", "client_invitations")
OLD = ("'tenant_admin','brand_editor','publisher','sandbox_reviewer','sandbox_approver','viewer','billing_approver','client_viewer',"
       "'financial_reviewer'")
RELEASE = "'release_reviewer','release_human'"
NAME = {"client_team_members": "client_team_members_roles_m39", "client_invitations": "client_invitations_roles_check"}


def _allow(roles: str) -> None:
    """Exchange the list of roles. The old rule is found by what it says: the name of the one on invitations was chosen by the database."""
    for t in TABLES:
        op.execute(f"""DO $$ DECLARE c record; n integer := 0; BEGIN
          FOR c IN SELECT conname FROM pg_constraint WHERE conrelid = '{t}'::regclass AND contype = 'c'
                   AND pg_get_constraintdef(oid) LIKE '%cardinality(roles)%' AND pg_get_constraintdef(oid) LIKE '%<@%' LOOP
            EXECUTE format('ALTER TABLE {t} DROP CONSTRAINT %I', c.conname); n := n + 1;
          END LOOP;
          IF n <> 1 THEN RAISE EXCEPTION 'expected one list of roles on {t}, found %', n; END IF; END $$""")
        op.execute(f"ALTER TABLE {t} ADD CONSTRAINT {NAME[t]} CHECK (cardinality(roles) BETWEEN 1 AND 8 AND roles <@ ARRAY[{roles}]::text[])")


def upgrade() -> None:
    _allow(f"{OLD},{RELEASE}")
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ADD CONSTRAINT {t}_release_sep CHECK (NOT (roles @> ARRAY[{RELEASE}]::text[]) AND NOT"
                   f" ('tenant_admin' = ANY(roles) AND roles && ARRAY[{RELEASE}]::text[]))")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("DO $$ BEGIN IF " + " OR ".join(f"EXISTS (SELECT 1 FROM {t} WHERE roles && ARRAY[{RELEASE}]::text[])" for t in TABLES)
               + " THEN RAISE EXCEPTION 'RELEASE_ROLES_PRESENT: 0135 cannot be downgraded while a person holds a release role or was invited to one"
               " (nothing is deleted)'; END IF; END $$")
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} DROP CONSTRAINT {t}_release_sep")
    _allow(OLD)

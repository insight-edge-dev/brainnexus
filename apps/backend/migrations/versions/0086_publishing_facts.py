"""Mission 45 lane PUBLISHING (PROPOSED, beyond RC4 where it names no rule; sandbox, pre-T00): quiet hours of a channel, results whose origin
is unknown, visits counted under a recorded definition, and videos that a person made public. Additive.

* ``channel_schedule_config.quiet_from`` / ``quiet_to``: between these times of the channel nothing is posted (both empty: no
  quiet hours). The publish gate keeps them.
* ``unknown_results``: a registered source or a person reported a result and nobody knows from which piece it came. It is stored and
  listed as such and never counted for a piece. It has no visit code and nothing about a person. Append-only, forced RLS.
* ``conversion_events`` takes the kind ``qualified`` with the approved definition it was counted under. Figures under different
  definitions are never added.
* ``registry_entries`` takes ``visit_rule`` (what a qualified visit is) and ``made_public`` (a person made a private video public, with
  its link and the time); a second person approves both, as for every entry.

Downgrade: refused while one of these facts is recorded.

Revision ID: 0086_publishing_facts
Revises: 0084_channel_settings
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0086_publishing_facts"
down_revision = "0084_channel_settings"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OWN = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)"
OLD = "'consent','destination','link_rule','callback_source','journey','metric'"
CLOCK = "^([01][0-9]|2[0-3]):[0-5][0-9]$"

UP = f"""
ALTER TABLE channel_schedule_config ADD COLUMN quiet_from text NULL CHECK (quiet_from ~ '{CLOCK}'),
  ADD COLUMN quiet_to text NULL CHECK (quiet_to ~ '{CLOCK}'),
  ADD CONSTRAINT channel_schedule_config_quiet CHECK (quiet_from IS NULL AND quiet_to IS NULL
    OR quiet_from IS NOT NULL AND quiet_to IS NOT NULL AND quiet_from <> quiet_to);
ALTER TABLE conversion_events ADD COLUMN definition_id uuid NULL REFERENCES registry_entries(entry_id),
  DROP CONSTRAINT conversion_events_kind_check,
  ADD CONSTRAINT conversion_events_kind_check CHECK (kind IN ('click','qualified','conversion','reversal')),
  ADD CONSTRAINT conversion_events_definition CHECK ((kind = 'qualified') = (definition_id IS NOT NULL));
CREATE TABLE unknown_results (
  result_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  kind text NOT NULL CHECK (kind IN ('conversion','reversal')),
  reverses uuid NULL UNIQUE REFERENCES unknown_results(result_id),
  recorded_via text NOT NULL CHECK (recorded_via IN ('callback','person')),
  provider text NOT NULL,
  provider_account text NOT NULL,
  provider_event text NOT NULL CHECK (length(provider_event) BETWEEN 1 AND 200),
  reported_as text NULL CHECK (length(reported_as) BETWEEN 1 AND 60),
  occurred_at timestamptz NOT NULL,
  recorded_by text NOT NULL,
  evidence_ref text NULL CHECK (evidence_ref IS NULL OR length(evidence_ref) BETWEEN 3 AND 300),
  body_sha256 text NOT NULL CHECK (body_sha256 ~ '^[0-9a-f]{{64}}$'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((kind = 'reversal') = (reverses IS NOT NULL)),
  CHECK ((recorded_via = 'person') = (evidence_ref IS NOT NULL)),
  UNIQUE (provider, provider_account, provider_event)
);
CREATE INDEX unknown_results_time_idx ON unknown_results (tenant_id, brand_id, occurred_at);
CREATE TRIGGER unknown_results_append_only BEFORE UPDATE OR DELETE ON unknown_results FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER unknown_results_no_truncate BEFORE TRUNCATE ON unknown_results FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER unknown_results_brand_of_tenant BEFORE INSERT ON unknown_results FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant();
ALTER TABLE unknown_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE unknown_results FORCE ROW LEVEL SECURITY;
CREATE POLICY unknown_results_brand ON unknown_results USING ({OWN}) WITH CHECK ({OWN});
GRANT SELECT, INSERT ON unknown_results TO {APP_ROLE};
"""


def _registries(kinds: str) -> None:
    op.execute("ALTER TABLE registry_entries DROP CONSTRAINT registry_entries_registry_check")
    op.execute(f"ALTER TABLE registry_entries ADD CONSTRAINT registry_entries_registry_check CHECK (registry IN ({kinds}))")


def _rules(sql: str) -> None:
    """As in 0081: only a migration writes there, so its owner's binding is lifted for this one statement."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    _registries(OLD + ",'visit_rule','made_public'")
    op.execute(UP)
    op.execute("SELECT apply_access_scope()")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES ('unknown_results', 'ERASE', 'results whose origin is unknown')"
           " ON CONFLICT (table_name) DO NOTHING")


def downgrade() -> None:
    seen = ("registry_entries", "channel_schedule_config", "conversion_events", "unknown_results")
    for t in seen:  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM unknown_results) OR EXISTS (SELECT 1 FROM conversion_events WHERE kind = 'qualified')
     OR EXISTS (SELECT 1 FROM channel_schedule_config WHERE quiet_from IS NOT NULL)
     OR EXISTS (SELECT 1 FROM registry_entries WHERE registry IN ('visit_rule', 'made_public')) THEN
    RAISE EXCEPTION 'PUBLISHING_FACTS_PRESENT: 0086 cannot be downgraded while one of its facts is recorded';
  END IF;
END $$""")
    for t in seen[:3]:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    _rules("DELETE FROM privacy_rules WHERE table_name = 'unknown_results'")
    op.execute("DROP TABLE unknown_results")
    op.execute("ALTER TABLE conversion_events DROP CONSTRAINT conversion_events_definition, DROP COLUMN definition_id,"
               " DROP CONSTRAINT conversion_events_kind_check, ADD CONSTRAINT conversion_events_kind_check"
               " CHECK (kind IN ('click','conversion','reversal'))")
    op.execute("ALTER TABLE channel_schedule_config DROP CONSTRAINT channel_schedule_config_quiet, DROP COLUMN quiet_from, DROP COLUMN quiet_to")
    _registries(OLD)

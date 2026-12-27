"""Mission 45 (T07, T08, T12; sandbox, pre-T00): what belongs to a finished piece, how people judge it, own search data.

``content_passports``            one numbered record per finished piece and platform version: a hash of every component
``content_passport_approvals``   the exact passport a decision was about
``content_relations``            which piece leads to which other piece; proposed by the planner, decided by people
``content_corrections`` / ``_items``  a mistake after a publication and everything that depends on it
``delivery_profiles``            a brand's own settings per platform and format, inside the platform's limits
``native_versions``              the text, format and metadata of a piece for another platform or format
``quality_rubrics`` / ``_examples`` / ``_ratings`` / ``_thresholds``  the judgement of people, and the limits a person set
``content_feedback``             what people say about a version: scores, corrections, wishes, examples, and how the version was made
``content_derived``              a translation written by a person, or the plan of a Short from a long video
``search_connectors`` / ``search_runs`` / ``search_observations``  own search figures: rights, quota, cursor, health, rows
``studio_receipts``              a selection exported from the Client Studio, read as a draft

Records of what somebody decided are append-only. What has a state changes only in its state columns. Every table is
under forced row security; all but ``studio_receipts`` need the claim of the brand. Nothing is seeded: no rubric, limit,
rating, right or profile exists until a person enters one.

Downgrade: refused while rows exist (nothing is deleted); otherwise the tables are dropped.

Revision ID: 0070_content_passports
Revises: 0073_edited_piece_credits
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0070_content_passports"
down_revision = "0073_edited_piece_credits"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
BRAND = TENANT + " AND brand_id = current_setting('app.brand_id', true)"
SHA = "'^[0-9a-f]{64}$'"
ITEM = "'^(pr|ar)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'"
PIECE = "'^(pr|ar|nv)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'"
WHERE = """tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id)"""
SLUG = "'^[a-z][a-z0-9_]{1,39}$'"

DDL = f"""
CREATE TABLE content_passports (
  passport_id uuid PRIMARY KEY,
  {WHERE},
  property_id text NULL,
  content_id text NOT NULL CHECK (content_id ~ {PIECE}),
  platform text NOT NULL CHECK (platform ~ {SLUG}),
  format text NOT NULL CHECK (format ~ {SLUG}),
  version integer NOT NULL CHECK (version BETWEEN 1 AND 10000),
  run_id uuid NULL,
  passport_sha256 text NOT NULL CHECK (passport_sha256 ~ {SHA}),
  components jsonb NOT NULL CHECK (jsonb_typeof(components) = 'array'),
  checks jsonb NOT NULL CHECK (jsonb_typeof(checks) = 'array'),
  changed jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(changed) = 'array'),
  recorded_by text NOT NULL CHECK (length(recorded_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, content_id, version),
  UNIQUE (passport_id, tenant_id, brand_id)
);

CREATE TABLE content_passport_approvals (
  {WHERE},
  approval_id uuid NOT NULL,
  content_version integer NOT NULL CHECK (content_version >= 1),
  passport_id uuid NOT NULL,
  passport_sha256 text NOT NULL CHECK (passport_sha256 ~ {SHA}),
  -- the checks that were open and that the person who approved for publication confirmed by name
  confirmed jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(confirmed) = 'array'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, approval_id, content_version),
  FOREIGN KEY (passport_id, tenant_id, brand_id) REFERENCES content_passports (passport_id, tenant_id, brand_id)
);
CREATE INDEX content_passport_approvals_passport ON content_passport_approvals (tenant_id, passport_id);

CREATE TABLE content_relations (
  relation_id uuid PRIMARY KEY,
  {WHERE},
  from_content text NOT NULL CHECK (from_content ~ {PIECE}),
  to_content text NOT NULL CHECK (to_content ~ {PIECE}),
  kind text NOT NULL CHECK (kind IN ('long_version', 'article', 'post', 'next_part', 'background')),
  state text NOT NULL DEFAULT 'proposed' CHECK (state IN ('proposed', 'accepted', 'removed')),
  source text NOT NULL CHECK (source IN ('planner', 'person')),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  decided_by text NULL CHECK (length(decided_by) BETWEEN 1 AND 200),
  decided_at timestamptz NULL,
  CHECK (from_content <> to_content),
  CHECK (state = 'proposed' OR (decided_by IS NOT NULL AND decided_at IS NOT NULL))
);
CREATE UNIQUE INDEX content_relations_once ON content_relations (tenant_id, from_content, to_content, kind)
  WHERE state <> 'removed';
-- one piece names one next piece of each kind, so its link is never a guess
CREATE UNIQUE INDEX content_relations_one_target ON content_relations (tenant_id, from_content, kind)
  WHERE state = 'accepted';
CREATE INDEX content_relations_to ON content_relations (tenant_id, to_content);

CREATE TABLE content_corrections (
  correction_id uuid PRIMARY KEY,
  {WHERE},
  property_id text NULL,
  content_id text NOT NULL CHECK (content_id ~ {PIECE}),
  content_version integer NOT NULL CHECK (content_version >= 1),
  kind text NOT NULL CHECK (kind IN ('wrong_fact', 'outdated', 'rights', 'wrong_media', 'link', 'disclosure', 'policy', 'other')),
  remedy text NOT NULL CHECK (remedy IN ('correct', 'withdraw')),
  what_is_wrong text NOT NULL CHECK (length(btrim(what_is_wrong)) BETWEEN 5 AND 2000),
  what_is_right text NULL CHECK (length(what_is_right) <= 2000),
  state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'closed')),
  opened_by text NOT NULL CHECK (length(opened_by) BETWEEN 1 AND 200),
  opened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  closed_by text NULL CHECK (length(closed_by) BETWEEN 1 AND 200),
  closed_note text NULL CHECK (length(btrim(closed_note)) BETWEEN 5 AND 1000),
  closed_at timestamptz NULL,
  CHECK ((state = 'closed') = (closed_at IS NOT NULL)),
  CHECK (state = 'open' OR (closed_by IS NOT NULL AND closed_note IS NOT NULL)),
  CONSTRAINT content_corrections_second_person CHECK (closed_by IS NULL OR closed_by <> opened_by),
  CHECK (remedy = 'withdraw' OR what_is_right IS NOT NULL),
  UNIQUE (correction_id, tenant_id, brand_id)
);
CREATE UNIQUE INDEX content_corrections_one_open ON content_corrections (tenant_id, content_id) WHERE state = 'open';

CREATE TABLE content_correction_items (
  item_id uuid PRIMARY KEY,
  correction_id uuid NOT NULL,
  {WHERE},
  kind text NOT NULL CHECK (kind IN ('published', 'job', 'schedule', 'approval', 'version', 'native', 'related', 'waiting')),
  ref text NOT NULL CHECK (length(ref) BETWEEN 1 AND 200),
  label text NOT NULL CHECK (length(label) BETWEEN 1 AND 300),
  platform text NULL CHECK (length(platform) <= 40),
  link text NULL CHECK (length(link) <= 500),
  todo text NOT NULL CHECK (todo IN ('take_down', 'change', 'remake', 'look', 'check', 'none')),
  state text NOT NULL CHECK (state IN ('open', 'stopped', 'done', 'not_needed')),
  done_by text NULL CHECK (length(done_by) BETWEEN 1 AND 200),
  done_at timestamptz NULL,
  note text NULL CHECK (length(note) <= 1000),
  observed_at timestamptz NULL,
  evidence text NULL CHECK (length(btrim(evidence)) BETWEEN 3 AND 500),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (correction_id, kind, ref),
  CHECK (state NOT IN ('done', 'not_needed') OR (done_by IS NOT NULL AND done_at IS NOT NULL AND length(btrim(note)) >= 5)),
  -- nothing is taken down by this system: a person says when they saw it gone or changed, and where the proof is kept
  CHECK (NOT (kind = 'published' AND state = 'done') OR (observed_at IS NOT NULL AND evidence IS NOT NULL)),
  CHECK (kind <> 'published' OR state <> 'stopped'),
  FOREIGN KEY (correction_id, tenant_id, brand_id) REFERENCES content_corrections (correction_id, tenant_id, brand_id)
);

CREATE TABLE delivery_profiles (
  profile_id uuid PRIMARY KEY,
  {WHERE},
  property_id text NULL REFERENCES properties(property_id),
  platform text NOT NULL CHECK (platform ~ {SLUG}),
  format text NOT NULL CHECK (format ~ {SLUG}),
  version integer NOT NULL CHECK (version BETWEEN 1 AND 10000),
  settings jsonb NOT NULL CHECK (jsonb_typeof(settings) = 'object'),
  note text NULL CHECK (length(note) <= 500),
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX delivery_profiles_version ON delivery_profiles
  (tenant_id, brand_id, coalesce(property_id, ''), platform, format, version);

CREATE TABLE native_versions (
  native_id uuid NOT NULL,
  revision integer NOT NULL CHECK (revision BETWEEN 1 AND 1000),
  {WHERE},
  property_id text NULL,
  content_id text NOT NULL CHECK (content_id ~ {ITEM}),
  content_version integer NOT NULL CHECK (content_version >= 1),
  source_run_id uuid NOT NULL,
  source_sha256 text NOT NULL CHECK (source_sha256 ~ {SHA}),
  platform text NOT NULL CHECK (platform ~ {SLUG}),
  format text NOT NULL CHECK (format ~ {SLUG}),
  body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
  body_sha256 text NOT NULL CHECK (body_sha256 ~ {SHA}),
  profile_ref text NOT NULL CHECK (length(profile_ref) BETWEEN 1 AND 120),
  correction_id uuid NULL,
  withdrawn boolean NOT NULL DEFAULT false,
  note text NULL CHECK (length(note) <= 500),
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (native_id, revision),
  FOREIGN KEY (source_run_id, tenant_id, brand_id) REFERENCES brain_executions (execution_id, tenant_id, brand_id)
);
CREATE INDEX native_versions_item ON native_versions (tenant_id, brand_id, content_id);

CREATE TABLE quality_rubrics (
  rubric_id uuid PRIMARY KEY,
  {WHERE},
  content_type text NOT NULL CHECK (content_type ~ {SLUG}),
  version integer NOT NULL CHECK (version BETWEEN 1 AND 10000),
  criteria jsonb NOT NULL CHECK (jsonb_typeof(criteria) = 'array'),
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, brand_id, content_type, version),
  UNIQUE (rubric_id, tenant_id, brand_id)
);

CREATE TABLE quality_examples (
  example_id uuid PRIMARY KEY,
  {WHERE},
  content_type text NOT NULL CHECK (content_type ~ {SLUG}),
  content_id text NOT NULL CHECK (content_id ~ {ITEM}),
  piece_sha256 text NOT NULL CHECK (piece_sha256 ~ {SHA}),
  label text NOT NULL CHECK (label IN ('good', 'bad')),
  why text NOT NULL CHECK (length(btrim(why)) BETWEEN 5 AND 1000),
  labelled_by text NOT NULL CHECK (length(labelled_by) BETWEEN 1 AND 200),
  labelled_key text NOT NULL CHECK (labelled_key ~ '^user:'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX quality_examples_item ON quality_examples (tenant_id, brand_id, content_type, created_at);

CREATE TABLE quality_ratings (
  rating_id uuid PRIMARY KEY,
  {WHERE},
  content_id text NOT NULL CHECK (content_id ~ {ITEM}),
  content_type text NOT NULL CHECK (content_type ~ {SLUG}),
  platform text NOT NULL CHECK (platform ~ {SLUG}),
  language text NOT NULL CHECK (language ~ '^[a-z]{{2,3}}$'),
  piece_sha256 text NOT NULL CHECK (piece_sha256 ~ {SHA}),
  rubric_id uuid NOT NULL,
  scores jsonb NOT NULL CHECK (jsonb_typeof(scores) = 'object'),
  promise_kept boolean NOT NULL,
  use_it boolean NOT NULL,
  note text NULL CHECK (length(note) <= 1000),
  rater_id text NOT NULL CHECK (length(rater_id) BETWEEN 1 AND 200),
  -- a rating is a person's own: only an account of a person has such a key
  rater_key text NOT NULL CHECK (rater_key ~ '^user:'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, piece_sha256, rubric_id, rater_key),
  FOREIGN KEY (rubric_id, tenant_id, brand_id) REFERENCES quality_rubrics (rubric_id, tenant_id, brand_id)
);
CREATE INDEX quality_ratings_item ON quality_ratings (tenant_id, brand_id, content_id);

CREATE TABLE quality_thresholds (
  threshold_id uuid PRIMARY KEY,
  {WHERE},
  content_type text NOT NULL CHECK (content_type ~ {SLUG}),
  platform text NOT NULL CHECK (platform ~ {SLUG}),
  language text NOT NULL CHECK (language ~ '^[a-z]{{2,3}}$'),
  version integer NOT NULL CHECK (version BETWEEN 1 AND 10000),
  -- NULL: from this version on no limit applies
  rubric_id uuid NULL,
  min_scores jsonb NULL CHECK (jsonb_typeof(min_scores) = 'object'),
  min_raters integer NULL CHECK (min_raters BETWEEN 1 AND 20),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  set_by text NOT NULL CHECK (length(set_by) BETWEEN 1 AND 200),
  set_by_key text NOT NULL CHECK (set_by_key ~ '^user:'),
  set_by_name text NOT NULL CHECK (length(btrim(set_by_name)) BETWEEN 3 AND 120),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, brand_id, content_type, platform, language, version),
  CHECK ((rubric_id IS NULL) = (min_scores IS NULL) AND (rubric_id IS NULL) = (min_raters IS NULL)),
  FOREIGN KEY (rubric_id, tenant_id, brand_id) REFERENCES quality_rubrics (rubric_id, tenant_id, brand_id)
);

CREATE TABLE search_connectors (
  connection_id uuid PRIMARY KEY,
  {WHERE},
  connector_id text NOT NULL CHECK (connector_id ~ {SLUG}),
  site text NOT NULL CHECK (length(site) BETWEEN 3 AND 300),
  rights text NOT NULL CHECK (rights IN ('own_site', 'own_account', 'public_figures')),
  rights_note text NOT NULL CHECK (length(btrim(rights_note)) BETWEEN 5 AND 500),
  registered_by text NOT NULL CHECK (length(registered_by) BETWEEN 1 AND 200),
  state text NOT NULL DEFAULT 'registered' CHECK (state IN ('registered', 'confirmed', 'withdrawn')),
  decided_by text NULL CHECK (length(decided_by) BETWEEN 1 AND 200),
  decided_at timestamptz NULL,
  expires_on date NULL,
  daily_quota integer NOT NULL CHECK (daily_quota BETWEEN 1 AND 100000),
  used_on date NULL,
  used_today integer NOT NULL DEFAULT 0 CHECK (used_today >= 0),
  fresh_for_hours integer NOT NULL CHECK (fresh_for_hours BETWEEN 1 AND 8760),
  cursor_day date NULL,
  last_success_at timestamptz NULL,
  last_outcome text NULL CHECK (length(last_outcome) <= 64),
  failures integer NOT NULL DEFAULT 0 CHECK (failures >= 0),
  not_before timestamptz NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (state = 'registered' OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)),
  CONSTRAINT search_connectors_second_person CHECK (state <> 'confirmed' OR decided_by <> registered_by),
  UNIQUE (connection_id, tenant_id, brand_id)
);
CREATE UNIQUE INDEX search_connectors_once ON search_connectors (tenant_id, brand_id, connector_id, site)
  WHERE state <> 'withdrawn';

CREATE TABLE search_runs (
  run_id uuid PRIMARY KEY,
  connection_id uuid NOT NULL,
  {WHERE},
  kind text NOT NULL CHECK (kind IN ('fetch', 'upload')),
  outcome text NOT NULL CHECK (outcome ~ '^[A-Z][A-Z0-9_]{{2,63}}$'),
  message text NOT NULL CHECK (length(message) BETWEEN 1 AND 500),
  -- NULL: nothing was received; never 0 for a failure
  rows_received integer NULL CHECK (rows_received >= 0),
  rows_new integer NULL CHECK (rows_new >= 0),
  requests integer NOT NULL DEFAULT 0 CHECK (requests >= 0),
  period_start date NULL,
  period_end date NULL,
  source_name text NULL CHECK (length(source_name) <= 200),
  source_sha256 text NULL CHECK (source_sha256 ~ {SHA}),
  exported_on date NULL,
  synthetic boolean NOT NULL,
  started_by text NOT NULL CHECK (length(started_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  deleted_by text NULL CHECK (length(deleted_by) BETWEEN 1 AND 200),
  deleted_at timestamptz NULL,
  CHECK (kind <> 'upload' OR (source_name IS NOT NULL AND source_sha256 IS NOT NULL AND exported_on IS NOT NULL)),
  CHECK ((deleted_at IS NULL) = (deleted_by IS NULL)),
  FOREIGN KEY (connection_id, tenant_id, brand_id) REFERENCES search_connectors (connection_id, tenant_id, brand_id),
  UNIQUE (run_id, tenant_id, brand_id)
);
CREATE INDEX search_runs_connection ON search_runs (tenant_id, connection_id, created_at DESC);
CREATE UNIQUE INDEX search_runs_same_file ON search_runs (tenant_id, connection_id, source_sha256)
  WHERE kind = 'upload' AND deleted_at IS NULL;

CREATE TABLE search_observations (
  observation_id uuid PRIMARY KEY,
  run_id uuid NOT NULL,
  connection_id uuid NOT NULL,
  {WHERE},
  kind text NOT NULL CHECK (kind ~ {SLUG}),
  observed_on date NOT NULL,
  subject jsonb NOT NULL CHECK (jsonb_typeof(subject) = 'object'),
  figures jsonb NOT NULL CHECK (jsonb_typeof(figures) = 'object'),
  row_key text NOT NULL CHECK (row_key ~ {SHA}),
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, connection_id, row_key),
  FOREIGN KEY (run_id, tenant_id, brand_id) REFERENCES search_runs (run_id, tenant_id, brand_id)
);
CREATE INDEX search_observations_day ON search_observations (tenant_id, connection_id, observed_on DESC);

CREATE TABLE content_feedback (
  feedback_id uuid PRIMARY KEY,
  {WHERE},
  content_id text NOT NULL CHECK (content_id ~ {ITEM}),
  content_version integer NOT NULL CHECK (content_version BETWEEN 1 AND 1000),
  piece_sha256 text NOT NULL CHECK (piece_sha256 ~ {SHA}),
  run_id uuid NOT NULL,
  content_type text NOT NULL CHECK (content_type ~ {SLUG}),
  scores jsonb NOT NULL CHECK (jsonb_typeof(scores) = 'object'),
  verdict text NULL CHECK (verdict IN ('use', 'do_not_use')),
  correct_part text NULL CHECK (correct_part IN ('title', 'words', 'picture', 'voice', 'captions', 'cta', 'other')),
  correct_wrong text NULL CHECK (length(correct_wrong) BETWEEN 1 AND 2000),
  correct_right text NULL CHECK (length(correct_right) BETWEEN 1 AND 2000),
  wish text NULL CHECK (length(wish) BETWEEN 3 AND 2000),
  example text NULL CHECK (example IN ('good', 'bad')),
  example_why text NULL CHECK (length(example_why) BETWEEN 5 AND 500),
  made_by jsonb NOT NULL CHECK (jsonb_typeof(made_by) = 'array'),
  sources jsonb NOT NULL CHECK (jsonb_typeof(sources) = 'array'),
  practice boolean NOT NULL,
  given_by text NOT NULL CHECK (length(given_by) BETWEEN 1 AND 200),
  given_key text NOT NULL CHECK (length(given_key) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (scores <> '{{}}' OR verdict IS NOT NULL OR correct_right IS NOT NULL OR wish IS NOT NULL OR example IS NOT NULL),
  CHECK ((correct_part IS NULL) = (correct_right IS NULL)),
  CHECK ((example IS NULL) = (example_why IS NULL)),
  FOREIGN KEY (run_id, tenant_id, brand_id) REFERENCES brain_executions (execution_id, tenant_id, brand_id)
);
CREATE INDEX content_feedback_piece ON content_feedback (tenant_id, brand_id, content_id, created_at DESC);
CREATE TABLE content_derived (
  derived_id uuid NOT NULL,
  revision integer NOT NULL CHECK (revision BETWEEN 1 AND 10000),
  {WHERE},
  content_id text NOT NULL CHECK (content_id ~ {ITEM}),
  content_version integer NOT NULL CHECK (content_version BETWEEN 1 AND 1000),
  piece_sha256 text NOT NULL CHECK (piece_sha256 ~ {SHA}),
  kind text NOT NULL CHECK (kind IN ('translation', 'short')),
  language text NOT NULL CHECK (language ~ '^[a-z]{{2,3}}$'),
  body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
  problems jsonb NOT NULL CHECK (jsonb_typeof(problems) = 'array'),
  state text NOT NULL DEFAULT 'draft' CHECK (state IN ('draft', 'accepted', 'rejected')),
  made_by text NOT NULL CHECK (length(made_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  decided_by text NULL CHECK (length(decided_by) BETWEEN 1 AND 200),
  decided_at timestamptz NULL,
  decision_note text NULL CHECK (length(btrim(decision_note)) BETWEEN 5 AND 1000),
  request_id uuid NULL,
  PRIMARY KEY (derived_id, revision),
  UNIQUE (tenant_id, brand_id, content_id, kind, language, revision),
  CHECK ((state = 'draft') = (decided_at IS NULL)),
  CHECK (state = 'draft' OR (decided_by IS NOT NULL AND decision_note IS NOT NULL)),
  CHECK (state <> 'accepted' OR problems = '[]'),
  CONSTRAINT content_derived_second_person CHECK (decided_by IS NULL OR decided_by <> made_by)
);
CREATE TABLE studio_receipts (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  receipt_id uuid NOT NULL,
  reference text NOT NULL CHECK (length(reference) BETWEEN 1 AND 200),
  receipt_sha256 text NOT NULL CHECK (receipt_sha256 ~ {SHA}),
  receipt jsonb NOT NULL CHECK (jsonb_typeof(receipt) = 'object'),
  draft jsonb NOT NULL CHECK (jsonb_typeof(draft) = 'object'),
  issued_at timestamptz NOT NULL,
  state text NOT NULL DEFAULT 'draft' CHECK (state IN ('draft', 'accepted', 'rejected')),
  imported_by text NOT NULL CHECK (length(imported_by) BETWEEN 1 AND 200),
  imported_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  reviewed_by text NULL CHECK (length(reviewed_by) BETWEEN 1 AND 200),
  reviewed_at timestamptz NULL,
  review_note text NULL CHECK (length(btrim(review_note)) BETWEEN 5 AND 1000),
  PRIMARY KEY (tenant_id, receipt_id),
  CHECK ((state = 'draft') = (reviewed_at IS NULL)),
  CONSTRAINT studio_receipts_second_person CHECK (reviewed_by IS NULL OR reviewed_by <> imported_by),
  CHECK (state = 'draft' OR (reviewed_by IS NOT NULL AND review_note IS NOT NULL))
);
"""

# table -> the columns the application may change (none: append-only)
TABLES: dict[str, str] = {
    "content_passports": "", "content_passport_approvals": "",
    "content_relations": "state, decided_by, decided_at",
    "content_corrections": "state, closed_by, closed_note, closed_at",
    "content_correction_items": "state, done_by, done_at, note, observed_at, evidence",
    "delivery_profiles": "", "native_versions": "",
    "quality_rubrics": "", "quality_examples": "", "quality_ratings": "", "quality_thresholds": "", "content_feedback": "",
    "content_derived": "state, decided_by, decided_at, decision_note, request_id",
    "search_connectors": ("state, decided_by, decided_at, used_on, used_today, cursor_day, last_success_at, last_outcome,"
                          " failures, not_before"),
    "search_runs": "deleted_by, deleted_at", "search_observations": "",
    "studio_receipts": "state, reviewed_by, reviewed_at, review_note",
}
DELETABLE = {"search_observations"}  # figures of a deleted upload or of a withdrawn right are really removed
CLOSED = {  # a finished record never changes again
    "content_relations": "OLD.state = 'removed'", "content_corrections": "OLD.state = 'closed'",
    "content_correction_items": "OLD.state IN ('done', 'not_needed', 'stopped')",
    "search_connectors": "OLD.state = 'withdrawn'", "search_runs": "OLD.deleted_at IS NOT NULL",
    "studio_receipts": "OLD.state <> 'draft'", "content_derived": "OLD.state <> 'draft'"}


def upgrade() -> None:
    op.execute(DDL)
    for t, columns in TABLES.items():
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        pred = TENANT if t == "studio_receipts" else BRAND
        op.execute(f"CREATE POLICY {t}_scope ON {t} USING ({pred}) WITH CHECK ({pred})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        if t in DELETABLE:
            op.execute(f"GRANT DELETE ON {t} TO {APP_ROLE}")
            op.execute(f"CREATE TRIGGER {t}_no_update BEFORE UPDATE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        elif not columns:
            op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW"
                       " EXECUTE FUNCTION forbid_mutation()")
        else:
            op.execute(f"GRANT UPDATE ({columns}) ON {t} TO {APP_ROLE}")
            op.execute(f"CREATE TRIGGER {t}_no_delete BEFORE DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
            op.execute(f"CREATE TRIGGER {t}_final BEFORE UPDATE ON {t} FOR EACH ROW WHEN ({CLOSED[t]})"
                       " EXECUTE FUNCTION forbid_mutation()")
    # 0067 keeps a person with access to some brands inside them, on every table with a brand; it may run before this one
    op.execute("DO $$ BEGIN IF to_regproc('apply_access_scope') IS NOT NULL THEN PERFORM apply_access_scope(); END IF; END $$")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    some = " OR ".join(f"EXISTS (SELECT 1 FROM {t})" for t in TABLES)
    op.execute(f"""
    DO $$
    BEGIN
      IF {some} THEN
        RAISE EXCEPTION 'CONTENT_RECORDS_PRESENT: 0070 cannot be downgraded while records exist (nothing is deleted)';
      END IF;
    END $$;
    """)
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t}")

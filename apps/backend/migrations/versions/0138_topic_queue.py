"""Mission 48 (B-18; PROPOSED beyond RC4; sandbox, pre-T00): the subjects of a brand wait in a queue, without a fixed number.

``topic_queue``: one subject for one piece: in which language and for which kind of piece, why it is proposed and on what it rests, who proposed it
and who decided. An automation takes the next approved one; two runs never take the same (``FOR UPDATE SKIP LOCKED`` and one open row per run).

What the database keeps, whatever a program believes:
* a subject starts as ``proposed``. Only a list that another person had already approved with its automation is carried over as ``approved``;
* nobody approves what they proposed or asked for, and no program decides;
* what was proposed is never rewritten, and nothing goes from an open to a decided state without the name of the person who decided;
* a run that made its piece uses its subject up, a run that was cancelled gives it back (``topic_queue_follow_run``).

``automations.topic_level`` / ``topic_level_to``: below how many approved subjects the program looks for new ones, and up to how many.

Carried over: the list of every automation whose approved version has one, in its order, with the author and the approver of that version. The list
itself stays in the version. Lists that only name themes for a choice from knowledge are no subjects and stay where they are.

Downgrade: refused while the queue holds anything but carried lists (nothing a person or a program added is deleted).

Revision ID: 0138_topic_queue
Revises: 0136_company_intelligence
"""

import re

from alembic import op
from sqlalchemy import text

from brain_nexus.config.settings import load_settings

revision = "0138_topic_queue"
down_revision = "0136_company_intelligence"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
SCOPE = ("tenant_id = current_setting('app.tenant_id', true)"
         " AND brand_id = coalesce(nullif(current_setting('app.brand_id', true), ''), brand_id)")
PROGRAM = "^(agent|service|system|ai|bot|workload|job|automation-runner)[:/@.-]"
OPEN = "('proposed', 'approved', 'scheduled')"
CHANGES = ("priority", "position", "state", "state_note", "decided_by", "decided_at", "decision_note", "run_id", "taken_at", "used_at", "tries", "updated_at")

DDL = f"""
CREATE SEQUENCE topic_queue_position;
CREATE TABLE topic_queue (
  topic_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  property_id text NULL REFERENCES properties(property_id),
  automation_id uuid NULL REFERENCES automations(automation_id),          -- NULL: any automation of the brand that takes subjects from the queue
  subject text NOT NULL CHECK (length(btrim(subject)) BETWEEN 3 AND 200),
  topic_key text NOT NULL CHECK (length(topic_key) BETWEEN 1 AND 200),
  language text NOT NULL CHECK (language ~ '^[a-z]{{2,3}}$'),
  pipeline text NULL CHECK (pipeline ~ '^[a-z_]{{2,40}}$'),                -- NULL: any kind of piece
  source text NOT NULL CHECK (source IN ('person', 'list', 'knowledge', 'intelligence', 'calendar')),
  reason text NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 1000),
  refs jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(refs) = 'array' AND jsonb_array_length(refs) <= 20),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  priority smallint NOT NULL DEFAULT 2 CHECK (priority BETWEEN 1 AND 3),
  position bigint NOT NULL DEFAULT nextval('topic_queue_position') * 1024,
  use_by date NULL,
  state text NOT NULL DEFAULT 'proposed' CHECK (state IN ('proposed', 'approved', 'rejected', 'scheduled', 'used', 'expired', 'withdrawn')),
  state_note text NULL CHECK (length(state_note) <= 500),
  proposed_by text NOT NULL CHECK (length(proposed_by) BETWEEN 1 AND 200),
  asked_by text NULL CHECK (length(asked_by) BETWEEN 1 AND 200),           -- who asked the program for suggestions
  proposed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  decided_by text NULL CHECK (length(decided_by) BETWEEN 1 AND 200),
  decided_at timestamptz NULL,
  decision_note text NULL CHECK (length(decision_note) <= 500),
  run_id uuid NULL REFERENCES automation_runs(run_id),
  taken_at timestamptz NULL,
  used_at timestamptz NULL,
  tries integer NOT NULL DEFAULT 0 CHECK (tries >= 0),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT topic_queue_reasons CHECK (source IN ('person', 'list') OR (reason IS NOT NULL AND jsonb_array_length(refs) > 0)),
  CONSTRAINT topic_queue_decided CHECK (state NOT IN ('approved', 'rejected', 'scheduled', 'used') OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)),
  CONSTRAINT topic_queue_second_person CHECK (decided_by IS NULL OR (decided_by <> proposed_by AND decided_by IS DISTINCT FROM asked_by AND decided_by !~* '{PROGRAM}')),
  CONSTRAINT topic_queue_taken CHECK (state <> 'scheduled' OR run_id IS NOT NULL)
);
CREATE UNIQUE INDEX topic_queue_open_once ON topic_queue (tenant_id, brand_id, coalesce(automation_id::text, ''), language, coalesce(pipeline, ''), topic_key)
  WHERE state IN {OPEN};
CREATE UNIQUE INDEX topic_queue_run_once ON topic_queue (run_id) WHERE state IN ('scheduled', 'used') AND run_id IS NOT NULL;
CREATE INDEX topic_queue_next ON topic_queue (tenant_id, brand_id, priority, position) WHERE state = 'approved';
CREATE INDEX topic_queue_list ON topic_queue (tenant_id, brand_id, state, proposed_at DESC);

CREATE FUNCTION topic_queue_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NOT (NEW.state = 'proposed' AND NEW.decided_by IS NULL OR NEW.state = 'approved' AND NEW.source = 'list') THEN
      RAISE EXCEPTION 'a subject starts as a proposal' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF (NEW.topic_id, NEW.tenant_id, NEW.brand_id, NEW.property_id, NEW.automation_id, NEW.subject, NEW.topic_key, NEW.language, NEW.pipeline, NEW.source, NEW.reason,
      NEW.refs, NEW.detail, NEW.use_by, NEW.proposed_by, NEW.asked_by, NEW.proposed_at) IS DISTINCT FROM
     (OLD.topic_id, OLD.tenant_id, OLD.brand_id, OLD.property_id, OLD.automation_id, OLD.subject, OLD.topic_key, OLD.language, OLD.pipeline, OLD.source, OLD.reason,
      OLD.refs, OLD.detail, OLD.use_by, OLD.proposed_by, OLD.asked_by, OLD.proposed_at) THEN
    RAISE EXCEPTION 'what was proposed is not rewritten' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.decided_by IS NOT NULL AND (NEW.decided_by, NEW.decided_at, NEW.decision_note) IS DISTINCT FROM (OLD.decided_by, OLD.decided_at, OLD.decision_note) THEN
    RAISE EXCEPTION 'a decision is not rewritten' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.state <> OLD.state AND NOT (
       OLD.state = 'proposed' AND NEW.state IN ('approved', 'rejected', 'withdrawn', 'expired')
    OR OLD.state = 'approved' AND NEW.state IN ('scheduled', 'used', 'withdrawn', 'expired')
    OR OLD.state = 'scheduled' AND NEW.state IN ('approved', 'used', 'withdrawn')
    OR OLD.state = 'used' AND NEW.state = 'approved') THEN
    RAISE EXCEPTION 'a subject does not go from % to %', OLD.state, NEW.state USING ERRCODE = 'check_violation';
  END IF;
  NEW.updated_at := clock_timestamp();
  RETURN NEW;
END $$;
CREATE TRIGGER topic_queue_rules BEFORE INSERT OR UPDATE ON topic_queue FOR EACH ROW EXECUTE FUNCTION topic_queue_rules();
CREATE TRIGGER topic_queue_no_delete BEFORE DELETE ON topic_queue FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER topic_queue_no_truncate BEFORE TRUNCATE ON topic_queue FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

CREATE FUNCTION topic_queue_follow_run() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.status IN ('awaiting_approval', 'succeeded') THEN
    UPDATE topic_queue SET state = 'used', used_at = clock_timestamp(), state_note = NULL
     WHERE tenant_id = NEW.tenant_id AND run_id = NEW.run_id AND state = 'scheduled';
  ELSIF NEW.status IN ('cancelled', 'skipped') THEN
    UPDATE topic_queue SET state = 'approved', run_id = NULL, state_note = 'given back: its run was cancelled'
     WHERE tenant_id = NEW.tenant_id AND run_id = NEW.run_id AND state = 'scheduled';
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER topic_queue_follow_run AFTER UPDATE OF status ON automation_runs FOR EACH ROW
  WHEN (NEW.status IS DISTINCT FROM OLD.status) EXECUTE FUNCTION topic_queue_follow_run();

ALTER TABLE automations ADD COLUMN topic_level integer NULL CHECK (topic_level BETWEEN 1 AND 500),
  ADD COLUMN topic_level_to integer NULL CHECK (topic_level_to BETWEEN 1 AND 1000),
  ADD COLUMN topic_level_by text NULL CHECK (length(topic_level_by) BETWEEN 1 AND 200),
  ADD CONSTRAINT automations_topic_level CHECK ((topic_level IS NULL) = (topic_level_to IS NULL) AND (topic_level IS NULL) = (topic_level_by IS NULL)
    AND coalesce(topic_level_to >= topic_level, true));
"""
# How subjects are compared (``publishing.calendar.topic_key``), as it was when this migration was written.
STOP = frozenset("a an and the of in on for to with about how what why your our is are do i you basic basics".split())


def _key(topic: str) -> str:
    toks = sorted({t for t in re.findall(r"[a-z0-9\u0900-\u097f]+", topic.lower()) if t not in STOP and len(t) > 1})
    return " ".join(toks)[:200] or topic.strip().lower()[:200]


def _rules(sql: str) -> None:
    """``privacy_rules`` has no policy for writing and binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def _pipeline_of() -> dict[str, str]:
    return {"whatsapp_text": "whatsapp", "whatsapp_image": "whatsapp", "whatsapp_carousel": "carousel", "youtube_short": "shorts", "youtube_longform": "longform",
            "presenter_video": "longform", "static_graphic": "static", "carousel": "carousel"}


def _carry_over() -> None:
    bind = op.get_bind()
    for t in ("automations", "automation_versions", "brands"):  # the owner must see every row for this one step
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    rows = bind.execute(text(
        "SELECT a.automation_id, a.tenant_id, a.brand_id, v.version, v.created_by, v.approved_by, v.approved_at, v.definition->'settings' AS s, b.settings->>'language' AS house"
        " FROM automations a JOIN automation_versions v ON v.automation_id = a.automation_id AND v.version = a.approved_version JOIN brands b ON b.brand_id = a.brand_id"
        " WHERE a.status <> 'archived' AND v.approved_by IS NOT NULL AND jsonb_typeof(v.definition->'settings'->'topic_rotation') = 'array'"
        " ORDER BY a.created_at, a.automation_id")).mappings().all()
    for r in rows:
        s = r["s"]
        if s.get("topic_source") == "knowledge":
            continue
        seen = set()
        for topic in s["topic_rotation"]:
            subject = " ".join(str(topic).split())
            if not 3 <= len(subject) <= 200 or _key(subject) in seen:
                continue
            seen.add(_key(subject))
            lang = re.match(r"[a-z]{2,3}", str(s.get("language") or r["house"] or "en").lower())
            bind.execute(text(
                "INSERT INTO topic_queue (tenant_id, brand_id, automation_id, subject, topic_key, language, pipeline, source, reason, detail, state, proposed_by, decided_by,"
                " decided_at, decision_note) VALUES (:t, :b, :a, :s, :k, :l, :p, 'list', :r, jsonb_build_object('version', CAST(:v AS integer)), 'approved', :by, :ok, :at, :n)"),
                {"t": r["tenant_id"], "b": r["brand_id"], "a": r["automation_id"], "s": subject, "k": _key(subject), "l": lang[0] if lang else "en",
                 "p": _pipeline_of().get(str(s.get("content_format"))), "v": r["version"], "r": f"From the list of the automation, version {r['version']}.",
                 "by": r["created_by"], "ok": r["approved_by"], "at": r["approved_at"], "n": f"approved with version {r['version']} of the automation"})
    for t in ("automations", "automation_versions", "brands"):
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    _carry_over()
    op.execute("ALTER TABLE topic_queue ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE topic_queue FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY topic_queue_brand ON topic_queue USING ({SCOPE}) WITH CHECK ({SCOPE})")
    op.execute(f"GRANT SELECT, INSERT ON topic_queue TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE ({', '.join(CHANGES)}) ON topic_queue TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE topic_queue_position TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES ('topic_queue', 'ERASE', 'the subjects planned for a brand') ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT privacy_reach()")
    op.execute("DO $$ BEGIN IF to_regprocedure('apply_access_scope()') IS NOT NULL THEN PERFORM apply_access_scope(); END IF; END $$")


def downgrade() -> None:
    op.execute("ALTER TABLE topic_queue NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM topic_queue WHERE source <> 'list') THEN RAISE EXCEPTION 'TOPICS_PRESENT: 0138 cannot be downgraded while"
               " the queue holds subjects that no list of an automation holds (nothing is deleted)'; END IF; END $$")
    _rules("DELETE FROM privacy_rules WHERE table_name = 'topic_queue'")
    op.execute("DROP TRIGGER topic_queue_follow_run ON automation_runs")
    op.execute("DROP TABLE topic_queue")
    for f in ("topic_queue_follow_run", "topic_queue_rules"):
        op.execute(f"DROP FUNCTION {f}()")
    op.execute("DROP SEQUENCE topic_queue_position")
    op.execute("ALTER TABLE automations DROP CONSTRAINT automations_topic_level, DROP COLUMN topic_level, DROP COLUMN topic_level_to, DROP COLUMN topic_level_by")

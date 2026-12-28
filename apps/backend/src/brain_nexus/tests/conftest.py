"""Test fixtures (PROTOTYPE). Ephemeral secrets are generated in memory per run; the only
database touched is the disposable bn_proto_test (dropped and recreated per session), and only on
a throwaway cluster: see infra.bootstrap.assert_disposable_cluster. Run via ./dev.sh test backend."""

from __future__ import annotations

import json
import os
import secrets
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

# Must be set before brain_nexus modules read the environment.
os.environ["BN_ENV"] = "test"
# Never read the repository's root .env / .local/provider.env (developer credentials) from a test process.
os.environ["BN_CONFIG_FILES"] = "0"
# Suites that test other stages of a production run use the plain layout cards (a full designed render takes minutes).
# The product default is the creative engine: test_m43_production_design*.py run with it.
os.environ.setdefault("BN_PRODUCTION_DESIGN", "layout")
os.environ["BN_HOLD_LOW_PRIORITY_MEMORY_PERCENT"] = "0"  # a full test machine must not hold test runs (Mission 45, T09)
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ.pop("LANGSMITH_API_KEY", None)
os.environ["BN_PROTO_AUDIT_HMAC_KEY"] = secrets.token_hex(32)
os.environ["BN_PROTO_APP_PASSWORD"] = secrets.token_urlsafe(24)

from brain_nexus.config.settings import TEST_DB_NAME, load_settings  # noqa: E402
from brain_nexus.core import properties, property_gate  # noqa: E402
from brain_nexus.core.authz import Principal  # noqa: E402
from brain_nexus.core.contracts import Scope  # noqa: E402
from brain_nexus.infra import bootstrap  # noqa: E402
from brain_nexus.infra.db import Database  # noqa: E402
from brain_nexus.tests.m44_support import drop_commercial_rows  # noqa: E402

T1, T2 = "tenant-a", "tenant-b"
B1, B2, B3 = "brand-a1", "brand-a2", "brand-b1"
P_STD, P_REG, P_B2 = "prop-a1-std", "prop-a1-reg", "prop-a2-std"

TOKENS = {
    "publisher": secrets.token_urlsafe(32),
    "publisher_t2": secrets.token_urlsafe(32),
    "agency": secrets.token_urlsafe(32),
}
TOKEN_TABLE = {
    TOKENS["publisher"]: {"actor_id": "actor-a1", "roles": ["publisher"], "tenant_id": T1, "brand_id": B1,
                          "property_id": P_STD},
    TOKENS["publisher_t2"]: {"actor_id": "actor-b1", "roles": ["publisher"], "tenant_id": T2, "brand_id": B3,
                             "property_id": None},
    TOKENS["agency"]: {"actor_id": "actor-agency", "roles": [], "tenant_id": T1, "brand_id": None,
                       "property_id": None},
}
os.environ["BN_PROTO_DEV_TOKENS"] = json.dumps(TOKEN_TABLE)


@pytest.fixture(scope="session", autouse=True)
def _refusals_are_not_counted():
    """Hundreds of tests provoke refusals. Their counts would stand in the way of the migration tests, which refuse to go below
    0085 while records exist. ``test_m45_access_refusals`` takes this back for itself and proves the counting."""
    from brain_nexus.core.access_refusals import Refusals

    real, looking = Refusals.record, Refusals.not_found
    Refusals.record = Refusals.not_found = lambda *a, **k: False
    Refusals.really_not_found = looking
    yield real
    Refusals.record, Refusals.not_found = real, looking


def principal(actor="actor-a1", roles=("publisher",), tenant=T1, brand=B1, prop=P_STD, human=False) -> Principal:
    return Principal(actor_id=actor, roles=frozenset(roles), scope=Scope(tenant_id=tenant, brand_id=brand,
                                                                         property_id=prop), human=human)


@pytest.fixture(scope="session")
def settings():
    return load_settings()


# Mission 45: in the product a new property is a draft with every switch off. The suites are about brands that already work,
# so what they set up is ready like a brand that existed before migration 0067. The tests of the drafts, switches and routes
# themselves (test_m45_properties*.py, ``as_in_production``) take this away again.
READY = {"status": "active", "switches": {f: True for f in property_gate.FUNCTIONS}, "carried_over": True}


def ready_properties(c) -> None:
    """Only this throwaway database: properties that a test inserts by SQL are ready too."""
    c.execute(text("ALTER TABLE properties ALTER COLUMN status SET DEFAULT 'active', ALTER COLUMN carried_over SET DEFAULT true,"
                   f" ALTER COLUMN switches SET DEFAULT '{json.dumps(READY['switches'])}'::jsonb"))


# Mission 45 (0124): a client without a subscription starts no paid work unless an exception is recorded. The suites are about clients that
# work, so each one they make gets such a record, with its reason and its end, in the table where a platform administrator's decision stands.
# The rule itself is proven by test_m45_work_exceptions.py, whose clients have the record taken away again.
EXCEPTION_OF_TESTS = "shared-test-fixture"
_RECORD = ("INSERT INTO work_exceptions (tenant_id, step, origin, valid_until, reason, actor_id) {what} 'given', 'person', now() + interval '9 years',"
           f" 'a client of a test that is not about subscriptions', '{EXCEPTION_OF_TESTS}'")


def clients_may_work(c) -> None:
    """Only this throwaway database: a client that a test makes, by SQL or over the API, gets the recorded exception."""
    c.execute(text("CREATE OR REPLACE FUNCTION test_client_may_work() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE was text := current_setting('app.tenant_id',"
                   " true); BEGIN IF to_regclass('work_exceptions') IS NOT NULL AND NEW.tenant_id <> 'platform-operator' THEN"
                   " PERFORM set_config('app.tenant_id', NEW.tenant_id, true); " + _RECORD.format(what="SELECT NEW.tenant_id,") + ";"
                   " PERFORM set_config('app.tenant_id', coalesce(was, ''), true); END IF; RETURN NULL; END $$"))
    c.execute(text("CREATE OR REPLACE TRIGGER test_client_may_work AFTER INSERT ON tenants FOR EACH ROW EXECUTE FUNCTION test_client_may_work()"))


def _those_without_a_record_too(c) -> None:
    """After a migration round trip of another module only clients without a subscription have the record of the system."""
    if c.execute(text("SELECT to_regclass('work_exceptions')")).scalar() is not None:
        c.execute(text(_RECORD.format(what="SELECT t.tenant_id,") + " FROM tenants t WHERE t.tenant_id <> 'platform-operator' AND NOT EXISTS"
                       " (SELECT 1 FROM work_exceptions e WHERE e.tenant_id = t.tenant_id)"))


_check, _require = property_gate.check, property_gate.require


def _as_before_for_brands_without_any(conn, tenant_id, brand_id, function, property_id=None, **kw):
    """Many suites insert a brand by SQL and no property; in the product every brand has one (created with it or by 0067)."""
    a = _check(conn, tenant_id, brand_id, function, property_id, **kw)
    return property_gate.Answer(True) if a.code == property_gate.NO_PROPERTY and property_id is None else a


def _require_as_before(conn, tenant_id, brand_id, function, property_id=None, **kw):
    a = _as_before_for_brands_without_any(conn, tenant_id, brand_id, function, property_id, **kw)
    if not a.allowed:
        raise property_gate.PropertyRefused(a)
    return a.property_id


_GUARD_OF_0067 = {"on": False}  # True while the module under test proves the refusal of 0067 itself (``as_in_production``)


def _downgrade_past_0067(real):
    """Clients that a test sets up over the API leave a history of their properties, and 0067 rightly refuses to drop it. The
    round trips of older migrations are about their own guards: here, and only in the throwaway database, the history goes first."""
    def downgrade(cfg, rev, *a, **kw):
        if not _GUARD_OF_0067["on"]:
            eng = create_engine(load_settings().admin_dsn(TEST_DB_NAME))
            with eng.begin() as c:
                if c.execute(text("SELECT to_regclass('property_events')")).scalar():
                    c.execute(text("SET LOCAL session_replication_role = replica"))
                    c.execute(text("DELETE FROM member_access_grants"))
                    c.execute(text("DELETE FROM property_events"))
            eng.dispose()
        eng = create_engine(load_settings().admin_dsn(TEST_DB_NAME))
        with eng.begin() as c:  # the records of the shared fixture are no decisions of a person: 0124 would refuse to drop them
            if c.execute(text("SELECT to_regclass('work_exceptions')")).scalar():
                c.execute(text("SET LOCAL session_replication_role = replica"))
                c.execute(text("DELETE FROM work_exceptions WHERE actor_id = :a"), {"a": EXCEPTION_OF_TESTS})
            for t, who in (("media_store_activations", "actor_id"), ("compliance_notices", "actor_id")):  # Mission 47 (0126): the same; its guard is proven
                if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar():  # with a decision of 'guard-...'
                    c.execute(text("SET LOCAL session_replication_role = replica"))
                    c.execute(text(f"DELETE FROM {t} WHERE {who} NOT LIKE 'guard-%'"))
        eng.dispose()
        if not str(rev).startswith("0116"):  # test_m45_migration_0116 proves that guard; every way further down passes it first
            from brain_nexus.tests.m44_support import forget_ai_use

            eng = create_engine(load_settings().admin_dsn(TEST_DB_NAME))
            with eng.begin() as c:
                forget_ai_use(c)
            eng.dispose()
        return real(cfg, rev, *a, **kw)
    return downgrade


@pytest.fixture(scope="session", autouse=True)
def _ready_properties():
    from alembic import command

    mp = pytest.MonkeyPatch()
    mp.setattr(command, "downgrade", _downgrade_past_0067(command.downgrade))
    mp.setattr(properties, "STARTS_AS", READY)
    mp.setattr(property_gate, "check", _as_before_for_brands_without_any)
    mp.setattr(property_gate, "require", _require_as_before)
    yield
    mp.undo()


@pytest.fixture(scope="module", autouse=True)
def _ready_after_a_migration_round_trip(request):
    """A module that ran before may have taken 0067 down and up again; the defaults of this database went with it."""
    mine = (i for i in request.session.items if getattr(i, "module", None) is request.module)
    if any({"db", "admin_engine"} & set(i.fixturenames) for i in mine):
        with request.getfixturevalue("admin_engine").begin() as c:
            if "active" not in str(c.execute(text("SELECT column_default FROM information_schema.columns WHERE table_name ="
                                                  " 'properties' AND column_name = 'status'")).scalar()):
                ready_properties(c)
            _those_without_a_record_too(c)


@pytest.fixture(scope="module")
def as_in_production():
    mp = pytest.MonkeyPatch()
    mp.setitem(_GUARD_OF_0067, "on", True)
    mp.setattr(properties, "STARTS_AS", {"status": "draft", "switches": {}, "carried_over": False})
    mp.setattr(property_gate, "check", _check)
    mp.setattr(property_gate, "require", _require)
    yield
    mp.undo()


@pytest.fixture(scope="session")
def admin_engine(settings):
    try:
        bootstrap.recreate_database(settings, os.environ["BN_PROTO_APP_PASSWORD"])
    except bootstrap.DestructiveOperationRefused as e:  # fail closed: never drop data on a shared cluster
        pytest.exit(f"REFUSED destructive test setup: {e}", returncode=4)
    bootstrap.migrate(settings)
    eng = create_engine(settings.admin_dsn(TEST_DB_NAME))
    with eng.begin() as c:
        ready_properties(c)
        clients_may_work(c)
        c.execute(text("INSERT INTO tenants VALUES (:a,'Tenant A'),(:b,'Tenant B')"), {"a": T1, "b": T2})
        c.execute(text("INSERT INTO brands VALUES (:b1,:t1,'Brand A1'),(:b2,:t1,'Brand A2'),(:b3,:t2,'Brand B1')"),
                  {"b1": B1, "b2": B2, "b3": B3, "t1": T1, "t2": T2})
        c.execute(text(
            "INSERT INTO properties VALUES (:p1,:t1,:b1,'standard-demo','STANDARD'),"
            " (:p2,:t1,:b1,'generic-trading','REGULATED'), (:p3,:t1,:b2,'standard-demo-2','STANDARD'),"
            " (:p4,:t2,:b3,'standard-demo-3','STANDARD')"),
            {"p1": P_STD, "p2": P_REG, "p3": P_B2, "p4": "prop-b1-std", "t1": T1, "t2": T2, "b1": B1, "b2": B2, "b3": B3})
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def db(admin_engine, settings):
    d = Database(settings.app_dsn())
    yield d
    d.dispose()


@pytest.fixture
def kill_switch(admin_engine):
    created = []

    @contextmanager
    def _ks(level: str, key: str):
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO kill_switches VALUES (:l,:k,false)"), {"l": level, "k": key})
        created.append((level, key))
        try:
            yield
        finally:
            with admin_engine.begin() as c:
                c.execute(text("DELETE FROM kill_switches WHERE level=:l AND key=:k"), {"l": level, "k": key})

    return _ks


def insert_approval(admin_engine, **over) -> uuid.UUID:
    aid = uuid.uuid4()
    row = {
        "approval_id": aid, "tenant_id": T1, "brand_id": B1, "property_id": P_REG, "subject_ref": "asset",
        "asset_sha256": "a" * 64, "author_id": "author-1", "approver_id": "human-release-1",
        "approver_role": "release_human", "approver_human": True, "risk_class": "regulated", "level": "L4_human",
        "decision": "GO", "source": "PRIVATE_ACTUAL", "synthetic": False,
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    row.update(over)
    cols = ", ".join(row)
    vals = ", ".join(f":{k}" for k in row)
    with admin_engine.begin() as c:
        c.execute(text(f"INSERT INTO approvals ({cols}) VALUES ({vals})"), row)
    return aid


# Rows of these tables make a downgrade below them refuse, by design: nothing of a client is ever deleted by a migration.
# Children first. ``provider_requests`` and the selection rules are emptied only of the rows the guards ask about.
_GUARDED = ("trading_signal_events", "trading_signals", "finance_record_events", "finance_records", "reseller_client_notes", "reseller_clients", "reseller_look_records", "reseller_looks", "resellers", "role_change_events", "role_changes", "plan_step_events", "priority_question_ends", "priority_questions", "daily_plans", "plan_forecasts", "media_asset_scopes", "member_access_grants", "property_events", "platform_admin_requests", "incident_acknowledgements", "manual_release_decisions", "manual_releases", "content_strategies", "studio_favourites", "studio_rights",
            "studio_selections", "studio_collection_items", "studio_collection_clients", "studio_collections",
            "owner_decisions", "development_ledger", "development_shutdowns", "development_authorizations",
            "provider_request_links", "client_provider_choices", "creative_briefs", "media_rights_decisions",
            "client_paid_run_ends", "client_spend_ledger", "client_paid_runs", "client_spend_approvals", "content_archive_events",
            "competitor_notes", "knowledge_entry_versions", "knowledge_entries", "work_pauses", "piece_control_events", "piece_takeovers",
            "work_assignments", "brand_places")


@pytest.fixture(scope="module")
def downgradable(admin_engine):
    """The shared throwaway database without the rows that other test modules left behind and that the guards of the later
    migrations refuse to drop. For the round trips of older migrations: each proves its own guard, not those of the others."""
    from brain_nexus.tests.m44_support import CONTENT, GUARDIAN, PLANS, RELEASES, drop_file_leftovers, drop_guarded_rows, drop_m45_conversions, drop_publishing_facts

    drop_m45_conversions(admin_engine)  # 0071
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))  # append-only triggers, this transaction only
        drop_commercial_rows(c)
        drop_publishing_facts(c)  # 0086
        drop_guarded_rows(c)
        # 0070: every approval of a piece records its passport; 0084: settings of a channel and what a figure means
        c.execute(text("DELETE FROM registry_reviews WHERE entry_id IN (SELECT entry_id FROM registry_entries WHERE registry = 'metric')"))
        c.execute(text("DELETE FROM registry_entries WHERE registry = 'metric'"))
        for t in (*RELEASES, *GUARDIAN, "access_refusals", "published_reviews", "role_judgements", "role_evaluations", *PLANS, *CONTENT, "channel_format_settings", "channel_profiles", *_GUARDED):
            c.execute(text(f"DELETE FROM {t}"))
        c.execute(text("UPDATE properties SET kind = 'generic' WHERE kind = 'adjacent'"))  # 0104
        for t in ("shared_knowledge_items", "client_intelligence_items"):  # 0079 checks every row on the way down
            c.execute(text(f"DELETE FROM {t} WHERE entry_id IS NOT NULL"))
        c.execute(text("DELETE FROM shared_knowledge_items WHERE source_kind = 'promotion' AND promotion_id IS NULL"))  # 0121
        for t in ("owner_toggle_events", "media_upload_tasks", "media_asset_holds", "client_content_requests", "creative_dna_profiles",  # 0044, 0045, 0048
                  "creative_qc_reports", "media_storage_objects"):  # 0044, 0041
            c.execute(text(f"DELETE FROM {t}"))
        c.execute(text("DELETE FROM learning_proposals WHERE status = 'HELD' OR origin = 'self_heal' OR corrects_proposal_id IS NOT NULL"))  # 0045
        c.execute(text("DELETE FROM media_jobs WHERE job_type = 'creative_render'"))  # 0044
        c.execute(text("DELETE FROM media_asset_events WHERE event = 'PURGED' OR state_after = 'PURGED'"))  # 0041
        c.execute(text("DELETE FROM media_assets WHERE backend = 'cloudinary'"))
        drop_file_leftovers(c)
        c.execute(text("DELETE FROM content_revisions WHERE kind = 'manual_edit'"))
        c.execute(text("UPDATE provider_requests SET credits_reserved = NULL WHERE credits_reserved IS NOT NULL"))
        for t in ("provider_selection_versions", "provider_selection_rules"):  # 0049
            c.execute(text(f"DELETE FROM {t}"))
        c.execute(text("DELETE FROM provider_activation_records WHERE kind = 'BILLING_APPROVE' AND max_microcredits > 5000000"))

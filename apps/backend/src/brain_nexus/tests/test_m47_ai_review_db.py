"""Mission 47 (PROPOSED ADR-0080): independent AI agents check a finished piece, and a routine piece goes on without an individual person.

Throwaway database, simulated providers: every verdict here is stamped as a stand-in. Two clients, each with an automation on a schedule, from
research to the prepared (never published) time, and one whose subject is regulated: there a person decides, whatever the agents say."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import ai_governance as AG
from brain_nexus.core import compliance_notices as CN
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.media.creative import language as lang
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as M
from brain_nexus.tests import m47_support as G
from brain_nexus.tests.amendment_support import parts_in_force
from brain_nexus.tests.m43_automation_support import err, ok
from brain_nexus.workflows.automation.store import AutomationStore

W = M.world("m47ai", 3)
FX, BK, BT = W.clients
RUNS: dict = {}
FACTS = {
    FX: (S.FOREX, S.FOREX_BEGINNERS, (
        ("Risk per trade", "Risk management means deciding in advance how much of your account you are prepared to lose on a single forex trade."),
        ("Placing a stop-loss", "A stop-loss order closes a forex position at a pre-set level to limit a loss."))),
    BK: (S.BAKING, S.SOURDOUGH, (
        ("Feed the starter", "Feed a sourdough starter with equal weights of flour and water before baking bread."),
        ("Bread dough hydration", "Hydration in sourdough baking is the weight of water divided by the flour's."),
        ("Steam for a crisp crust", "Steam early in baking keeps sourdough bread soft so the loaf can rise."))),
    BT: (S.BAKING, S.SOURDOUGH, (
        ("Proof the loaf", "Proofing in sourdough baking means letting the shaped bread rise until it springs back slowly."),
        ("Score the loaf", "Scoring sourdough bread before baking lets the loaf open where the baker wants it.")))}


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp, root = pytest.MonkeyPatch(), tmp_path_factory.mktemp("m47ai")
    for k, v in {"BN_PRODUCTION_RUNS_DIR": root / "runs", "BN_MEDIA_STORE_DIR": root / "media", "BN_PROVIDER_CONFIG": root / "absent.json",
                 "BN_AUTOMATION_TEMPORAL_SYNC": "0"}.items():
        mp.setenv(k, str(v))
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        nodes = S.seed(client, W)
        for cid, spec in FACTS.items():
            M.set_up(client, W, cid, nodes, *spec)
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def store(c):
    svc = c.app.state.sandbox
    return AutomationStore(svc.db, svc.settings)


def test_without_the_switch_everything_is_as_before(c, store, admin_engine):
    run = G.scheduled(c, W, store, BK, "Feed the starter", "As before")
    assert run["status"] == "awaiting_approval" and "routine" not in run["detail"]["result"]
    p = G.piece(c, W, BK, run)
    assert (p["mode"], p["checked"], p["goes_on"], p["checks"]) == ("OFF", False, "person", [])
    with admin_engine.connect() as x:
        assert x.execute(text("SELECT count(*) FROM ai_review_cases WHERE tenant_id = :t"), {"t": BK}).scalar_one() == 0


def test_two_brands_of_two_clients_go_from_research_to_the_prepared_time(c, store, admin_engine):
    """No individual person takes part, nothing is published, and the record says that the checkers were stand-ins."""
    G.rule(c, W)
    G.rule(c, W, category="financial")
    for cid, topic in ((BK, "Bread dough hydration"), (BT, "Proof the loaf")):
        assert G.switch(c, W, cid, "ROUTINE")["mode"] == "ROUTINE"
        run = RUNS[cid] = G.scheduled(c, W, store, cid, topic, f"Routine {topic}")
        p, st = G.piece(c, W, cid, run), G.stages(c, W, cid, run)
        assert p["checked"] and p["simulated"] and [x["result"] for x in p["checks"]] == ["PASS"] * 3, p
        assert p["goes_on"] == "rehearsal" and run["status"] == "succeeded", (run["status"], p["why"])
        assert st["scheduling"]["status"] == "PASS" and st["scheduling"]["evidence"]["publish_state"] == "NOT_PUBLISHED"
        assert len({x["role_id"] for x in p["checks"]}) == 3 and not {x["role_id"] for x in p["checks"]} & {m["role_id"] for m in p["makers"]}
        assert all(x["model"] is None for x in p["checks"])  # somebody of a client reads no supplier
    with admin_engine.connect() as x:  # nobody signed: the approval is as open as before
        assert set(x.execute(text("SELECT decision FROM approvals WHERE approval_id IN (SELECT approval_id FROM ai_review_cases WHERE tenant_id = ANY(:t))"),
                             {"t": [BK, BT]}).scalars()) == {"PENDING"}


def notice_approved(svc) -> None:
    """In this throwaway database only: a made-up person approved the English sentence for financial content."""
    text_ = lang.built_in()["financial"]
    boss = Principal(actor_id="m47-notice-person", scope=Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None), roles=frozenset({"platform_admin"}), human=True)
    CN.decide(svc.db, svc.settings, boss, tenant=None, brand=None, notice_sha256=lang.notice_sha256("financial", "en", text_), decision="approved", person_name="Example Reviewer",
              qualification="an example of a qualification", reason="read in full", days=30, after=None)


def test_a_regulated_piece_waits_for_the_qualified_person_even_when_everything_else_passed(c, store):
    notice_approved(c.app.state.sandbox)  # without approved words the sentence itself would hold the piece as well
    G.switch(c, W, FX, "ROUTINE")
    run = RUNS[FX] = G.scheduled(c, W, store, FX, "Placing a stop-loss", "Routine regulated")
    p = G.piece(c, W, FX, run)
    assert (run["status"], p["goes_on"], [x["result"] for x in p["checks"]]) == ("awaiting_approval", "person", ["PASS", "PASS", "HOLD"])
    assert AG.why("REGULATED") in p["why"] and [k["id"] for k in p["checks"][2]["checks"] if k["state"] != "pass"] == ["no_regulated_claim"]


def test_the_twelve_duties_show_what_was_really_done_and_only_to_the_platform(c):
    d = c.get("/sandbox/v1/platform/ai-responsibilities", headers=W.h("padmin1")).json()
    by = {x["key"]: x for x in d["items"]}
    assert len(d["items"]) == 12 and d["counts_as_check"] is d["releases_count"] is False
    for k in ("reviewer", "verifier", "compliance"):
        assert by[k]["state"] == "works" and by[k]["done"] >= 3 and by[k]["simulated"] == by[k]["done"], by[k]
    assert by["compliance"]["held"] >= 1 and d["disagreements"] >= 1  # the regulated piece
    assert by["security"]["done"] == 0  # no version of the software was offered here
    assert {x["state"] for x in d["items"]} <= {"works", "problem", "no_record"}
    err(c.get("/sandbox/v1/platform/ai-responsibilities", headers=W.h(f"{BK}:admin1")), 403, "PLATFORM_ADMIN_REQUIRED")


def test_the_checks_of_the_guardian_count_as_work_and_a_failed_one_only_until_it_runs_again(c, db, settings, admin_engine):
    from brain_nexus.core.guardian import measure as ME
    from brain_nexus.core.guardian.checks import Checks

    def duty(key):
        return next(x for x in c.get("/sandbox/v1/platform/ai-responsibilities", headers=W.h("padmin1")).json()["items"] if x["key"] == key)

    def passed(at=None):
        with db.scoped(operator_tenant()) as x:
            ME.store(x, operator_tenant(), "check_pass", "all", 0.0, "failed", "ok", "the pass itself", at)

    with admin_engine.begin() as a:  # a pass of an earlier test file would count as one of now
        a.execute(text("SET LOCAL session_replication_role = replica"))
        a.execute(text("DELETE FROM guardian_measurements WHERE measure = 'check_pass'"))
    assert (duty("incidents")["state"], duty("incidents")["checks_known"]) == ("no_record", False)
    passed(datetime.now(timezone.utc) - timedelta(days=2))
    assert duty("incidents")["state"] == "no_record"  # too old to say anything about now
    passed()
    d = duty("incidents")
    assert (d["state"], d["checks_known"], d["checks_failed"]) == ("works", True, []) and d["last_at"]
    checks, failed = Checks(db, settings), []
    checks._one("missed_runs", BK, lambda: 1 / 0, failed)  # in the records of one client
    d = duty("automation")
    assert failed == [f"missed_runs:{BK}"] and d["state"] == "problem" and len(d["checks_failed"]) == 1
    checks._one("missed_runs", BK, lambda: None, failed)
    assert (duty("automation")["checks_failed"], duty("automation")["state"]) == ([], "works")


def test_a_client_sees_and_changes_nothing_of_another_client(c, db):
    rid = RUNS[BK]["detail"]["result"]["run_id"]
    err(c.get(f"{G.REVIEW}/pieces/{rid}", headers=W.h(f"{BT}-one:editor")), 404, "NOT_FOUND")
    assert c.post(f"{G.REVIEW}/brands/{BK}-one", headers=W.h(f"{BT}:admin1"), json={"mode": "OFF", "person_name": "Nora Named", "accept": True}).status_code in (403, 404)
    G.switch(c, W, BK, "OFF", who=f"{BK}-one:editor", code=403)
    with db.scoped(BT) as x:
        for t in ("ai_review_settings", "ai_review_cases", "ai_verdicts", "ai_routine_releases"):
            assert set(x.execute(text(f"SELECT tenant_id FROM {t}")).scalars()) == {BT}
        with pytest.raises(DBAPIError):
            x.execute(text("INSERT INTO ai_review_settings (tenant_id, brand_id, mode, statement, person_name, actor_id) VALUES (:t, :b, 'OFF', 'not mine', 'Nora Named', 'x')"),
                      {"t": BK, "b": f"{BK}-one"})


# ---- what the database refuses, whatever the application says -----------------------------------------------------------------------------
@pytest.fixture()
def piece(db):
    """A second case of the piece of BK, still without a verdict, in a transaction that is rolled back."""
    with db.scoped(BK, f"{BK}-one") as x:
        old = dict(x.execute(text("SELECT * FROM ai_review_cases WHERE tenant_id = :t ORDER BY seq DESC LIMIT 1"), {"t": BK}).mappings().one())
        cols = [k for k in old if k not in ("seq", "case_id", "created_at")]

        def case(**over):
            i = uuid.uuid4()
            x.execute(text(f"INSERT INTO ai_review_cases (case_id, {', '.join(cols)}) SELECT :new, {', '.join(f':{k}' if k in over else k for k in cols)} FROM ai_review_cases"
                           " WHERE case_id = :old"), {"new": i, "old": old["case_id"], **over})
            return i

        def verdict(case_id, kind="REVIEW", **over):
            role = AG.ROLES[kind][0]
            v = {"verdict_id": uuid.uuid4(), "case_id": case_id, "tenant_id": BK, "brand_id": f"{BK}-one", "asset_sha256": old["asset_sha256"], "kind": kind,
                 "identity": f"agent:{role}@{kind.lower()}", "role_id": role, "run_id": f"another-run-{kind}", "checked_verdict": None, "task": "t", "task_version": "1",
                 "provider_id": "mock", "model_id": "m", "request_ref": None, "same_model": False, "synthetic": True, "verdict": "PASS",
                 "checks": AG.dump([AG.check(k, "pass", "fine") for k in AG.REQUIRED[kind]]), "reasons": '["fine"]', "evidence_sha256": old["evidence_sha256"],
                 "valid_until": datetime.now(timezone.utc) + timedelta(days=30), **over}
            x.execute(text(f"INSERT INTO ai_verdicts ({', '.join(v)}) VALUES (" + ", ".join(f"CAST(:{k} AS jsonb)" if k in ("checks", "reasons") else f":{k}" for k in v) + ")"), v)
            return v["verdict_id"]

        @contextmanager
        def refused(code):
            s = x.begin_nested()
            with pytest.raises(DBAPIError, match=code):
                yield
            s.rollback()

        yield SimpleNamespace(x=x, old=old, case=case, verdict=verdict, refused=refused)
        x.rollback()


def test_whoever_made_a_piece_cannot_pass_it_not_even_with_another_name(piece):
    maker = next(r for r in piece.old["maker_roles"])
    k = piece.case()
    with piece.refused("AI_SELF_APPROVAL"):
        piece.verdict(k, role_id=maker, identity=f"agent:{maker}@review")
    with piece.refused("AI_SELF_APPROVAL"):  # the run that made it, under the name of the reviewer
        piece.verdict(k, run_id=piece.old["maker_runs"][0])
    with piece.refused("AI_REVIEW_MAKER_LEFT_OUT"):  # and nobody is left out of the list
        piece.case(maker_identities=["agent:A99@nobody"])
    first = piece.verdict(k)
    for same in ({"role_id": "A52", "identity": "agent:A52@verify"}, {"run_id": "another-run-REVIEW"}):
        with piece.refused("AI_SELF_APPROVAL"):
            piece.verdict(k, "VERIFY", checked_verdict=first, **same)
    piece.verdict(k, "VERIFY", checked_verdict=first)


def test_a_verdict_counts_for_one_hash_one_evidence_and_never_changes(piece):
    k = piece.case()
    with piece.refused("AI_VERDICT_OTHER_PIECE"):
        piece.verdict(k, asset_sha256="0" * 64)
    with piece.refused("AI_REVIEW_OTHER_PIECE"):
        piece.case(asset_sha256="0" * 64)
    with piece.refused("AI_OTHER_EVIDENCE"):
        piece.verdict(k, evidence_sha256="1" * 64)
    with piece.refused("AI_CHECK_MISSING"):
        piece.verdict(k, checks=AG.dump([AG.check(n, "pass", "fine") for n in AG.REQUIRED["REVIEW"][:-1]]))
    with piece.refused("AI_CHECK_MISSING"):
        piece.verdict(k, checks=AG.dump([AG.check(n, "hold" if n == "quality" else "pass", "x") for n in AG.REQUIRED["REVIEW"]]))
    with piece.refused("AI_NOTHING_TO_VERIFY"):
        piece.verdict(k, "VERIFY", checked_verdict=piece.x.execute(text("SELECT verdict_id FROM ai_verdicts WHERE case_id = :c AND kind = 'REVIEW'"), {"c": piece.old["case_id"]}).scalar_one())
    with piece.refused("check constraint"):  # a simulated answer is never written down as a real one
        piece.verdict(k, synthetic=False)
    piece.verdict(k)
    for sql in ("UPDATE ai_verdicts SET verdict = 'PASS'", "DELETE FROM ai_verdicts", "UPDATE ai_review_cases SET regulated = false"):
        with piece.refused("permission denied|append-only|immutable"):
            piece.x.execute(text(sql))


def test_the_checks_that_must_pass_are_the_same_in_the_program_and_the_database(db):
    with db.scoped(BK) as x:
        for k in AG.KINDS:
            assert tuple(x.execute(text("SELECT ai_required_checks(:k)"), {"k": k}).scalar_one()) == AG.REQUIRED[k]


def test_the_record_of_who_listened_is_for_this_piece_by_a_person_who_did_not_make_it(piece):
    """In the database as well."""
    def heard(actor, sha=piece.old["asset_sha256"]):
        piece.x.execute(text("INSERT INTO ai_piece_listenings (tenant_id, brand_id, approval_id, asset_sha256, statement, person_name, actor_id) VALUES (:t, :b, :a, :h, :s,"
                             " 'Lena Listener', :w)"), {"t": BK, "b": f"{BK}-one", "a": piece.old["approval_id"], "h": sha, "s": AG.LISTENED, "w": actor})
    piece.case(maker_identities=[*piece.old["maker_identities"], "maria-maker"])
    with piece.refused("AI_SELF_APPROVAL"):
        heard("maria-maker")
    with piece.refused("AI_LISTENING_OTHER_PIECE"):
        heard("lena", "0" * 64)
    with piece.refused("check constraint"):
        heard("agent:A52@review")
    heard("lena")


# ---- a piece that is not simulated -------------------------------------------------------------------------------------------------------
@pytest.fixture()
def real_piece(admin_engine):
    """The records of BK as if a real supplier had answered, and a first trial that a person ended. Written by the owner of the throwaway database: no
    program of this product can write them, and nothing was generated or paid."""
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        k = dict(x.execute(text("SELECT * FROM ai_review_cases WHERE tenant_id = :t ORDER BY seq DESC LIMIT 1"), {"t": BK}).mappings().one())
        x.execute(text("UPDATE ai_review_cases SET piece_synthetic = false WHERE case_id = :c"), {"c": k["case_id"]})
        x.execute(text("UPDATE ai_verdicts SET synthetic = false, provider_id = 'invented', request_ref = 'req-' || kind WHERE case_id = :c"), {"c": k["case_id"]})
        rel = x.execute(text("INSERT INTO release_records (tenant_id, name, scope_tenant, scope_brand, scope_property, platform, builder, qa, human, expires_at, state, manifest_sha256,"
                             " created_by, started_at, ended_at) VALUES ('platform-operator', 'invented trial', :t, :b, :p, 'whatsapp', 'b', 'q', 'h', now() + interval '1 day',"
                             " 'passed', repeat('a', 64), 'b', now(), now()) RETURNING release_id"), {"t": BK, "b": f"{BK}-one", "p": k["property_id"]}).scalar_one()
    yield k
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE ai_review_cases SET piece_synthetic = true WHERE case_id = :c"), {"c": k["case_id"]})
        x.execute(text("UPDATE ai_verdicts SET synthetic = true, provider_id = 'mock', request_ref = NULL WHERE case_id = :c"), {"c": k["case_id"]})
        x.execute(text("DELETE FROM release_records WHERE release_id = :r"), {"r": rel})


def _ask(db, k, **over):
    with db.scoped(BK, f"{BK}-one") as x:
        return AG.routine_release(x, tenant_id=BK, brand_id=f"{BK}-one", property_id=k["property_id"], approval_id=k["approval_id"],
                                  **{"asset_sha256": k["asset_sha256"], "platform": "whatsapp", **over})


def test_without_the_accepted_change_a_person_confirms_and_with_it_a_routine_piece_goes_on(db, admin_engine, real_piece, monkeypatch):
    from brain_nexus.core import content_passport

    as_it_is = _ask(db, real_piece)
    assert not as_it_is.passed and "PERSON_CONFIRMS" in as_it_is.codes and not as_it_is.rehearsal
    fine = SimpleNamespace(failed=lambda: [], open=lambda: [], ended=False, platform="whatsapp")
    with parts_in_force(admin_engine, 1, 4):
        assert "PASSPORT_OPEN" in _ask(db, real_piece).codes  # the files of this piece come from a stand-in: that alone stops it
        monkeypatch.setattr(content_passport, "of_run", lambda *a, **k: fine)
        a = _ask(db, real_piece)
        assert a.passed and a.codes == () and a.verdict_id == str(real_piece["case_id"]) and a.asset_sha256 == real_piece["asset_sha256"] and a.expires_at
        assert _ask(db, real_piece, asset_sha256="0" * 64).code == "PIECE_CHANGED"
        assert _ask(db, real_piece, platform="youtube").codes == ("FIRST_ON_THIS_ROUTE",)  # a place nobody has tried
        with admin_engine.connect() as x:  # never committed
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": BK})
            x.execute(text("UPDATE ai_review_cases SET category = 'financial' WHERE case_id = :c"), {"c": real_piece["case_id"]})
            assert x.execute(text("SELECT ai_routine_problems(:c, 'whatsapp')"), {"c": real_piece["case_id"]}).scalar_one() == ["FINANCIAL_BY_PERSON"]  # part 4 without part 6
        for sql in ("UPDATE ai_verdicts SET synthetic = true WHERE case_id = :c AND kind = 'VERIFY'", "UPDATE ai_verdicts SET verdict = 'HOLD' WHERE case_id = :c AND kind = 'VERIFY'",
                    "UPDATE ai_verdicts SET created_at = now() - interval '9 days', valid_until = now() - interval '1 day' WHERE case_id = :c AND kind = 'VERIFY'"):
            with admin_engine.connect() as x:  # never committed: seen only in here
                x.execute(text("SET LOCAL session_replication_role = replica"))
                x.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": BK})
                x.execute(text(sql), {"c": real_piece["case_id"]})
                assert len(x.execute(text("SELECT ai_routine_problems(:c, 'whatsapp')"), {"c": real_piece["case_id"]}).scalar_one()) == 1, sql
                x.rollback()
    assert _ask(db, real_piece).codes == ("PERSON_CONFIRMS",)  # withdrawn: at once as before


def test_an_upload_on_a_standing_authorization_asks_the_same_question(db, admin_engine, real_piece, monkeypatch):
    """``publishing.routine_verdict`` gives the answer of ``core.ai_governance`` on, with what an upload knows about its job."""
    from brain_nexus.core import content_passport
    from brain_nexus.publishing import routine_verdict as V

    def ask(**over):
        with db.scoped(BK, f"{BK}-one") as x:
            now, sha = datetime.now(timezone.utc), over.get("asset_sha256", real_piece["asset_sha256"])
            v = V.routine_release(x, **{"tenant_id": BK, "brand_id": f"{BK}-one", "property_id": real_piece["property_id"], "approval_id": real_piece["approval_id"], "asset_sha256": sha,
                                        "content_sha256": None, "platform": "whatsapp", "fmt": "post", "category_id": None, "now": now, **over})
            return V.passes(v, sha, now), V.accepted(x, 4) is not None
    monkeypatch.setattr(content_passport, "of_run", lambda *a, **k: SimpleNamespace(failed=lambda: [], open=lambda: [], ended=False, platform="whatsapp"))
    assert ask() == (False, False)
    with parts_in_force(admin_engine, 1, 4):
        assert ask() == (True, True) and ask(asset_sha256="0" * 64) == (False, True) and ask(platform="youtube") == (False, True)
    assert ask() == (False, False)


def test_a_spoken_routine_piece_needs_one_person_who_listens_and_no_more(c, store, db, admin_engine, real_piece, monkeypatch):
    """Nothing in the program hears a voice, and the specification asks for that by hand: it stays with a person, once, for exactly these files."""
    from brain_nexus.agents.central_brain import production_b9c
    from brain_nexus.core import content_passport as CP
    from brain_nexus.publishing import routine_verdict as V
    from brain_nexus.workflows.automation import continuation

    open_ = [CP.check("picture", "open", CP.LISTEN)]
    monkeypatch.setattr(CP, "of_run", lambda *a, **k: SimpleNamespace(failed=lambda: [], open=lambda: list(open_), ended=False, platform="whatsapp"))
    rid, sha = str(real_piece["production_run_id"]), real_piece["asset_sha256"]
    url, body = f"{G.REVIEW}/pieces/{rid}/listened", {"asset_sha256": sha, "person_name": "Lena Listener", "accept": True}

    advanced = []

    class Coordinator:
        """In the place of the production run, which has no real provider here."""
        def __init__(self, *a): ...
        def get(self, p, run_id): return {"run_status": "AWAITING_APPROVAL"}
        def advance(self, p, run_id, body): return advanced.append(run_id) or {"run_status": "AWAITING_EVIDENCE"}

    def went_on() -> str:
        auto = RUNS[BK]["run_id"]
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("UPDATE automation_runs SET status = 'awaiting_approval', detail = jsonb_set(detail, '{result,waiting_for}', jsonb_build_object('approval_id', CAST(:a AS text)))"
                           " WHERE run_id = CAST(:r AS uuid)"), {"r": auto, "a": str(real_piece["approval_id"])})
        out = {x["run_id"]: x["status"] for x in continuation.sweep(c.app.state.sandbox, c.app, store, BK)}
        return out.get(auto, "awaiting_approval")
    monkeypatch.setattr(production_b9c, "ProductionCoordinator", Coordinator)

    def say(who="approver", code=409, name="LISTENING_NOT_NEEDED", **over):
        err(c.post(url, headers=W.h(f"{BK}-one:{who}"), json={**body, **over}), code, name)
    try:
        say()  # without the accepted change a person approves the piece, and listens with that approval
        assert set(_ask(db, real_piece).codes) == {"PERSON_CONFIRMS", "NOBODY_LISTENED"}
        with parts_in_force(admin_engine, 1, 4):
            no = _ask(db, real_piece)
            assert no.codes == ("NOBODY_LISTENED",) and V.missing(no) == "NOBODY_LISTENED"  # and says so, whatever the agents found
            view = G.piece(c, W, BK, RUNS[BK], who="approver")
            assert view["listening"]["needed"] and view["listening"]["may"] and view["why"] == [AG.why("NOBODY_LISTENED")]
            say("editor", 403, "FORBIDDEN")
            say(code=409, name="CONTENT_CHANGED", asset_sha256="0" * 64)
            say(code=422, name="CONFIRMATION_REQUIRED", accept=False)
            open_.append(CP.check("facts", "open", "One statement was not checked."))  # listening answers one question only
            say()
            open_.pop()
            assert went_on() == "awaiting_approval" and not advanced  # nobody listened yet
            done = ok(c.post(url, headers=W.h(f"{BK}-one:approver"), json=body), 201)
            assert done["listening"]["heard"] and done["listening"]["person_name"] == "Lena Listener" and not done["listening"]["needed"] and done["why"] == []
            a = _ask(db, real_piece)
            assert a.passed and a.codes == ()  # nothing else is asked of a person
            assert went_on() == "succeeded" and len(advanced) == 1  # the automated run that waited goes on by itself, once
            open_[0] = CP.check("picture", "open", "No automatic picture check is recorded. Look at the piece yourself.", CP.LISTEN)
            assert _ask(db, real_piece).codes == ("PASSPORT_OPEN",)  # a measured check that is missing holds, also after somebody listened
            open_[0] = CP.check("picture", "open", CP.LISTEN)
            assert _ask(db, real_piece, asset_sha256="0" * 64).code == "PIECE_CHANGED"
        assert _ask(db, real_piece).codes == ("PERSON_CONFIRMS",)
        with admin_engine.connect() as x:  # it is no approval
            assert x.execute(text("SELECT decision FROM approvals WHERE approval_id = :a"), {"a": real_piece["approval_id"]}).scalar_one() == "PENDING"
        with db.scoped(BT, f"{BT}-one") as x:
            assert x.execute(text("SELECT count(*) FROM ai_piece_listenings")).scalar_one() == 0
        with admin_engine.begin() as x, pytest.raises(DBAPIError, match="append-only|immutable|permission"):
            x.execute(text("UPDATE ai_piece_listenings SET person_name = 'Somebody Else'"))
    finally:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM ai_piece_listenings"))
            x.execute(text("UPDATE automation_runs SET status = 'succeeded', detail = CAST(:d AS jsonb) WHERE run_id = CAST(:r AS uuid)"), {"r": RUNS[BK]["run_id"], "d": AG.dump(RUNS[BK]["detail"])})


def test_the_compliance_check_counts_for_one_text_only_and_never_from_a_stand_in(db, admin_engine, real_piece):
    def ask(**over):
        with db.scoped(BK, f"{BK}-one") as x:
            return AG.compliance_passed(x, **{"tenant_id": BK, "brand_id": f"{BK}-one", "asset_sha256": real_piece["asset_sha256"], **over})
    assert ask() is True and ask(asset_sha256="0" * 64) is False and ask(brand_id="another") is False
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE ai_verdicts SET synthetic = true WHERE case_id = :c AND kind = 'COMPLIANCE'"), {"c": real_piece["case_id"]})
    assert ask() is False


def test_a_real_piece_is_never_a_rehearsal(db, real_piece):
    with db.scoped(BK, f"{BK}-one") as x, pytest.raises(DBAPIError, match="AI_ROUTINE_REFUSED"):
        x.execute(text("INSERT INTO ai_routine_releases (release_id, case_id, tenant_id, brand_id, approval_id, asset_sha256, platform, setting_seq, rehearsal, allowed_by, valid_until)"
                       " SELECT gen_random_uuid(), case_id, tenant_id, brand_id, approval_id, asset_sha256, 'whatsapp', (SELECT max(seq) FROM ai_review_settings WHERE tenant_id = :t), true, 'x',"
                       " now() + interval '1 day' FROM ai_review_cases WHERE case_id = :c"), {"t": BK, "c": real_piece["case_id"]})


# ---- people stay in charge ------------------------------------------------------------------------------------------------------------------
def test_a_person_can_still_refuse_the_piece_and_switch_the_whole_thing_off(c, db):
    with db.scoped(BT, f"{BT}-one") as x:
        k = dict(x.execute(text("SELECT * FROM ai_review_cases WHERE tenant_id = :t ORDER BY seq DESC LIMIT 1"), {"t": BT}).mappings().one())
        a = dict(x.execute(text("SELECT * FROM approvals WHERE approval_id = :a"), {"a": k["approval_id"]}).mappings().one())
        assert AG.went_on(x, a) is not None
    ok(c.post(f"/sandbox/v1/approvals/{k['approval_id']}/decision", headers={**W.h(f"{BT}-one:approver"), "Idempotency-Key": f"m47-no-{k['approval_id']}"},
              json={"decision": "reject", "asset_hash": k["asset_sha256"], "note": "not this one"}))
    with db.scoped(BT, f"{BT}-one") as x:
        a = dict(x.execute(text("SELECT * FROM approvals WHERE approval_id = :a"), {"a": k["approval_id"]}).mappings().one())
        assert AG.went_on(x, a) is None
    assert AG.why("PERSON_REFUSED") in G.piece(c, W, BT, RUNS[BT])["why"]
    assert G.switch(c, W, BT, "OFF")["mode"] == "OFF"
    assert AG.why("ROUTINE_OFF") in G.piece(c, W, BT, RUNS[BT])["why"]


def test_a_checker_that_gives_no_answer_holds_the_piece(c, store, monkeypatch):
    from brain_nexus.agents.central_brain.intelligence.review_tasks import REVIEW_TASKS
    from brain_nexus.agents.central_brain.production_b9c_ai import StageAI

    run_ = StageAI.run

    def run(self, key, *a, **k):
        if key in REVIEW_TASKS:
            raise TimeoutError("no answer")
        return run_(self, key, *a, **k)
    monkeypatch.setattr(StageAI, "run", run)
    run = G.scheduled(c, W, store, BK, "Steam for a crisp crust", "No answer")
    p = G.piece(c, W, BK, run)
    assert (run["status"], p["goes_on"], [x["result"] for x in p["checks"]]) == ("awaiting_approval", "person", ["HOLD"] * 3)


def test_the_guardian_says_that_pieces_wait_and_a_checker_is_silent(db, monkeypatch):
    from brain_nexus.core.guardian import reviews

    monkeypatch.setattr(reviews, "PILE", 1)
    now = datetime.now(timezone.utc)
    assert reviews.check(db, BK, now) and reviews.check(db, FX, now)
    with db.scoped(BK) as x:
        got = set(x.execute(text("SELECT kind FROM guardian_alerts WHERE tenant_id = :t AND state = 'open'"), {"t": BK}).scalars())
    assert {"ai_review.pile", "ai_review.silent"} <= got


def test_no_program_decides_a_check_of_a_release(admin_engine):
    with admin_engine.connect() as x:
        x.execute(text("SELECT set_config('app.tenant_id', 'platform-operator', true)"))
        for sql in ("INSERT INTO release_decisions (tenant_id, scope_tenant, release_id, gate, decision, manifest_sha256, evidence_sha256, evidence_name, intent, decided_by)"
                    " VALUES ('platform-operator', 'x', gen_random_uuid(), 'T47', 'GO', repeat('a', 64), repeat('b', 64), 'evidence', 'I looked', 'agent:A44@release')",
                    "INSERT INTO release_records (tenant_id, name, scope_tenant, scope_brand, scope_property, platform, builder, qa, human, expires_at, created_by)"
                    " VALUES ('platform-operator', 'a release', 'x', 'y', 'z', 'youtube', 'b', 'agent:A44@release', 'h', now() + interval '1 day', 'b')"):
            s = x.begin_nested()
            with pytest.raises(DBAPIError, match="AI_DECIDES_NO_GATE"):
                x.execute(text(sql))
            s.rollback()


# ---- the rules for content -----------------------------------------------------------------------------------------------------------------
def test_a_rule_needs_two_people_and_the_newest_approved_version_counts(c, db):
    from brain_nexus.core import compliance_policies as CP

    def now_(lang="en"):
        with db.scoped(BK, f"{BK}-one") as x:
            return [(p["version"], p["forbidden"]) for p in CP.in_force(x, BK, f"{BK}-one", "food", lang)]
    d = G.rule(c, W, category="food", for_tenant=BK, forbidden=("miracle bread",), approve=False)
    assert ([1, ["miracle bread"]] not in [list(x) for x in now_()]) and d["state"] == "draft"
    money = G.rule(c, W, category="financial", for_tenant=BK, forbidden=("sure gain",), approve=False)
    assert G.decide(c, W, money, who="padmin1", code=409)["error_code"] == "POLICY_SAME_PERSON"  # rules for financial content need a second person
    assert G.decide(c, W, {**d, "policy_sha256": "0" * 64}, code=409)["error_code"] == "POLICY_OTHER_TEXT"
    assert G.decide(c, W, d)["state"] == "approved" and (1, ["miracle bread"]) in now_()
    two = G.rule(c, W, category="food", for_tenant=BK, forbidden=("magic bread",), approve=False)
    assert (1, ["miracle bread"]) in now_()  # a draft changes nothing
    G.decide(c, W, two, who="padmin1")  # rules for other content do not
    assert (2, ["magic bread"]) in now_() and (1, ["miracle bread"]) not in now_()
    G.decide(c, W, two, decision="ended")
    assert not [x for x in now_() if x[1] == ["magic bread"] or x[1] == ["miracle bread"]]  # the older one does not come back
    with db.scoped(BT, f"{BT}-one") as x:  # a rule for one client is read by that client only
        assert x.execute(text("SELECT count(*) FROM compliance_policies WHERE for_tenant = :t"), {"t": BK}).scalar_one() == 0
    err(c.get(G.RULES, headers=W.h(f"{BK}:admin1")), 403, "FORBIDDEN")
    bad = c.post(G.RULES, headers=W.h("padmin1"), json={"category": "financial", "language": "en", "title": "Too much", "allowed": ["guaranteed profit"], "forbidden": [],
                                                        "notice_required": True, "action": "HOLD"})
    err(bad, 422, "ALWAYS_REFUSED")


def test_a_hindi_piece_is_checked_against_a_hindi_rule_and_waits_while_there_is_none(c, db):
    """The compliance agent itself, on Hindi words, with the rules as they are stored. An English rule never stands in for a missing Hindi one."""
    from brain_nexus.agents.central_brain.ai_review import Look

    def look(words, category="general"):
        me = object.__new__(Look)
        me.db, me.tenant, me.brand, me.words, me.language, me.subject = db, BK, f"{BK}-one", words, "hi", category
        checks, found, _rules = me._compliance({"regulated": False})
        return {k["id"]: k["state"] for k in checks}, [f["what"] for f in found]
    bread, miracle = "रोटी का आटा धीरे धीरे गूंथें और ढककर रखें।", "यह चमत्कारी आटा है।"
    assert look(bread)[0]["policy_in_force"] == "hold"
    G.rule(c, W, language="hi", forbidden=("चमत्कारी",))
    assert look(bread)[0] == {"built_in_rules": "pass", "policy_in_force": "pass", "policy_claims": "pass", "required_notice": "not_needed", "no_regulated_claim": "pass"}
    got, found = look(miracle)
    assert got["policy_claims"] == "hold" and found == ["uses the phrase 'चमत्कारी'"]
    assert look("इस शेयर में 20% मुनाफा मिला।", "financial")[0]["no_regulated_claim"] == "hold"


def test_down_and_up_again_and_a_verdict_stops_the_way_down(settings, admin_engine):
    from brain_nexus.infra import bootstrap
    from brain_nexus.tests import conftest
    from brain_nexus.tests.test_m47_amendments_db import _alembic

    try:
        conftest._GUARD_OF_0129["on"] = True
        with pytest.raises(Exception, match="AI_GOVERNANCE_PRESENT"):
            _alembic("downgrade", "0131_release_automation")
        conftest._GUARD_OF_0129["on"] = False
        _alembic("downgrade", "0131_release_automation")
        with admin_engine.connect() as x:
            assert x.execute(text("SELECT count(*) FROM pg_class WHERE relname LIKE 'ai\\_%' OR relname LIKE 'compliance\\_polic%'")).scalar_one() == 0
            assert x.execute(text("SELECT count(*) FROM pg_proc WHERE proname IN ('ai_routine_problems', 'ai_required_checks', 'release_people_guard', 'release_decider_guard')")).scalar_one() == 0
    finally:
        conftest._GUARD_OF_0129["on"] = False
        bootstrap.migrate(settings)
    with admin_engine.connect() as x:
        assert x.execute(text("SELECT count(*) FROM ai_verdicts")).scalar_one() == 0

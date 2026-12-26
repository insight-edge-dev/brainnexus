"""Mission 44 (OP-11, DB): the guided approval command. Fake terminal, throwaway database, no network, no real key.

Covers: closed for an AI or CI session and without a terminal; one full list of what is missing; ``--check`` writes
nothing; every sentence is needed; three different people; the local files and records it makes let the gateway price and
route every planned request; a second run asks nothing again; the billing approver can come later.
"""

from __future__ import annotations

import io
import json
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.media import presenter_catalog as pc
from brain_nexus.media import provider_accounts as pa
from brain_nexus.tests.test_m41_le_benchmark_live_db import _no_network, scope  # noqa: F401 - fixtures

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import activate_benchmark as cmd  # noqa: E402

from brain_nexus.media.benchmark import costs  # noqa: E402
from brain_nexus.tests import m44_real as MR  # noqa: E402
from brain_nexus.tests.m44_support import drop_m44_rows  # noqa: E402

TODAY = datetime.now(timezone.utc).date()
KEYS = {k: "test-" + "x7" * 12 for ks in cmd.KEYS.values() for k in ks}


class _Answers:
    """A database that answers."""
    @contextmanager
    def scoped(self, _tenant):
        yield None


class _Tty(io.StringIO):
    def isatty(self):
        return True


def answers(tenant="tenant-x", brand="brand-x", **over):
    a = json.loads(cmd.TEMPLATE.read_text(encoding="utf-8"))
    a |= {"client_id": tenant, "brand_id": brand, "mode": "staging", "decision_reference": "test decision 1"}
    for role, name in (("owner", "Olga Owner"), ("billing_approver", "Bela Biller"), ("operator", "Oskar Operator")):
        a["people"][role] = {"full_name": name, "actor_id": f"{role}-{tenant}"}
    a["prices"] |= {"checked_on": TODAY.isoformat(), "accepted_by_owner": True, "elevenlabs_per_1000_characters": 0.08, "avatar_6_per_second": 0.05,
                    "avatar_3_per_second": 0.01, "video_1_per_second": 0.02, "hyperframes_per_minute": 0.15,
                    "heygen_billing_step_seconds": 1}
    a["cloudinary"]["free_plan"] = True
    for k in list(a["rights"]):
        if k.startswith("we_may") or k.startswith("heygen_api"):
            a["rights"][k] = True
    a["rights"] |= {"english_voice_id": "v_en", "hindi_voice_id": "v_hi", "avatar_id": "look_1",
                    "licence_reference": "terms read by the owner", "valid_until": (TODAY + timedelta(days=60)).isoformat()}
    return {**a, **over}


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """Every local file of the command in a temporary folder; ``run`` answers with the typed sentences."""
    from brain_nexus.media.render import presenter_video as pv

    env = dict(KEYS)
    for k, name in (("BN_BENCHMARK_APPROVAL", "approval"), ("BN_PROVIDER_CONFIG", "providers"),
                    ("BN_PROVIDER_GATEWAY_CONFIG", "gateway"), ("BN_MEDIA_CLOUDINARY_CONFIG", "store"),
                    ("BN_PROVIDER_PIPELINES", "pipelines"), ("BN_ELEVENLABS_VOICES", "voices"),
                    ("BN_PROVIDER_ACCOUNTS", "accounts"), ("BN_HEYGEN_CATALOG", "looks")):
        env[k] = str(tmp_path / f"{name}.json")
        monkeypatch.setenv(k, env[k])
    monkeypatch.setattr(pv, "consents_path", lambda: tmp_path / "avatars.json")
    (tmp_path / "ends.json").write_text(json.dumps({"elevenlabs": {"premade": {"ends_on": str(TODAY + timedelta(days=9))}}}),
                                        encoding="utf-8")
    monkeypatch.setenv("BN_VOICE_ENDS", str(tmp_path / "ends.json"))
    pa.save(pa.AccountFacts(read_at=datetime.now(timezone.utc), heygen=pa.VideoAccount(billing="wallet", balance=100),
                            elevenlabs=pa.SpeechAccount(plan="creator", status="active", credits_used=0,
                                                         credits_allowed=131_000, voices={
                                "en": pa.VoiceFacts(voice_id="v_en", name="Bella", category="premade"),
                                "hi": pa.VoiceFacts(voice_id="v_hi", name="Anjali", category="professional", shared=True,
                                                    notice_days=730)})), tmp_path / "accounts.json")
    pc.write_cache("avatars", [{"avatar_id": "look_1", "name": "Test presenter", "gender": "Female", "supported_api_engines": [
        "heygen-avatar-6", "avatar_iii"]}], scope="public", complete=True, path=tmp_path / "looks.json")

    def run(a, *argv, db=None, settings=None, stop_at=99, environ=None, tty=True):
        (tmp_path / "approval.json").write_text(json.dumps(a), encoding="utf-8")
        out, asked = (_Tty if tty else io.StringIO)(), []

        def typed(_prompt):
            line = out.getvalue().strip().splitlines()[-1].strip()
            asked.append(line)
            return line if len(asked) < stop_at else "no"

        rc = cmd.main(list(argv), io={"stdin": _Tty() if tty else io.StringIO(), "stdout": out, "input_fn": typed,
                                      "environ": environ or env, "db_factory": lambda: (db, settings)})
        return rc, out.getvalue(), asked

    run.env, run.dir = env, tmp_path
    return run


def test_an_ai_session_and_a_pipe_are_refused_before_anything_is_written(desk, capsys):
    before = {p.name for p in desk.dir.iterdir()} | {"approval.json"}
    for marker in ("CLAUDECODE", "CI"):
        assert desk(answers(), environ={**desk.env, marker: "1"})[0] == 2
        assert "AGENT_OR_CI_SESSION" in capsys.readouterr().out
    assert desk(answers(), tty=False)[0] == 2 and "INTERACTIVE_TERMINAL_REQUIRED" in capsys.readouterr().out
    assert {p.name for p in desk.dir.iterdir()} == before


def test_one_full_list_and_a_check_that_writes_nothing(desk, capsys):
    rc, out, asked = desk({**json.loads(cmd.TEMPLATE.read_text(encoding="utf-8")), "mode": "staging"}, "--check",
                          environ={k: v for k, v in desk.env.items() if k != "HEYGEN_API_KEY"} | {"CLAUDECODE": "1"})
    for part in ("client_id", "people.billing_approver", "prices.avatar_6_per_second", "rights.licence_reference", "free_plan",
                 "HEYGEN_API_KEY", "heygen_api_credit_counts_as_a_paid_plan"):
        assert part in out, part
    assert "rights.avatar_id" not in out  # the owner's benchmark presenter is filled in, and only there
    src = cmd.TEMPLATE.parents[1] / "src" / "brain_nexus"
    assert not [p.name for p in src.rglob("*.py") if "tests" not in p.parts and "Kavya" in p.read_text(encoding="utf-8")]
    assert rc == 2 and asked == [] and "test-x7" not in out + capsys.readouterr().out
    before = {p.name: p.read_bytes() for p in desk.dir.iterdir() if p.name != "approval.json"}
    rc, out, asked = desk(answers(), "--check", environ={**desk.env, "CLAUDECODE": "1"})
    assert rc == 0 and "The file is complete" in out and "Together: at most USD" in out and asked == []
    assert {p.name: p.read_bytes() for p in desk.dir.iterdir() if p.name != "approval.json"} == before


def missing(a, env=None):
    return "\n".join(cmd.problems(a, env))


def test_the_check_shows_the_most_the_chosen_stage_can_cost(desk):
    """An unanswered question about HeyGen's seconds must not look like the price; the stage of the command counts."""
    import activation_questions as ask

    form = ask.prefill(json.loads(cmd.TEMPLATE.read_text(encoding="utf-8")))
    assert form["stage"] == "full" and form["prices"]["heygen_billing_step_seconds"] is None
    for stage in ("smoke", "full"):
        rc, out, _asked = desk(form, "--stage", stage, "--check")
        assert rc == cmd.EXIT_REFUSED and "Still missing" in out
        plan = cmd.plan_of({**form, "stage": stage, "prices": {**form["prices"], "heygen_billing_step_seconds": 1}})  # the answer
        assert f"Stage {stage}: at most USD {plan['max_usd']}. This holds if HeyGen counts every second" in out


def test_wrong_answers_are_named(desk):
    e = desk.env
    assert cmd.problems(answers(), e) == []
    a = answers()
    a["people"]["billing_approver"] = dict(a["people"]["owner"])
    assert "another person than the owner" in missing(a, e)
    a = answers()
    a["people"]["owner"]["full_name"] = "Claude Code"
    assert "people.owner.full_name" in missing(a, e)
    a = answers()
    a["limits_usd"]["heygen"] = 11
    assert "limits_usd.heygen: more than 0 and at most 10" in missing(a, e)
    a = answers()
    a["prices"]["checked_on"] = (TODAY - timedelta(days=9)).isoformat()
    a["prices"]["openai_most_per_picture"] = 0.05
    assert "prices.checked_on" in missing(a, e) and "prices.openai_most_per_picture" in missing(a, e)
    a = answers(stage="full")
    a["prices"]["avatar_6_per_second"] = 0.2  # dearer than the planned upper bound: the stage no longer fits
    assert "the plan does not fit" in missing(a, e)
    assert "existing_keys" in missing(answers(existing_keys="rotated"), e)
    assert "looks like a key" in missing(answers(note="sk-" + "a1B2" * 12), e)


def test_the_account_speaks_against_the_file(desk):
    path = desk.dir / "accounts.json"
    f = pa.load(path)
    pa.save(f.model_copy(update={"estimates": (pa.Estimate(engine="avatar_6", seconds=33, usd=3.3, same_call=False),)}), path)
    assert "HeyGen calculated USD 0.1 a second" in missing(answers(), desk.env)
    pa.save(f.model_copy(update={"elevenlabs": pa.SpeechAccount(plan="free", status="free")}), path)
    assert "paid ElevenLabs plan" in missing(answers(), desk.env)
    path.unlink()
    assert "--read-accounts" in missing(answers(), desk.env)


def test_the_same_answers_give_the_same_bytes(desk):
    a = answers()
    one = cmd.provider_config(a, None)
    assert cmd.provider_config(a, one) == one and cmd.provider_config(a, json.loads(json.dumps(one))) == one
    assert {r["model_id"] for r in one["rates"] if r["source"] == "OWNER_VERIFIED"} >= {
        "eleven_multilingual_v2", "heygen-avatar-6", "avatar_iii", "heygen-video-1", "hyperframes-render"}
    texts = [r for r in one["routes"] if r["provider_id"] == "openai"]
    assert texts and all(r["source"] != "OWNER_VERIFIED" for r in texts)  # only what the owner confirmed


def checked(gw, who, db, stage, **limits):
    """The preflight of a stage with the settings the command wrote for the brand."""
    from brain_nexus.media import generation as gen
    from brain_nexus.media import provider_pipeline as pp
    from brain_nexus.media.benchmark import pieces as P
    from brain_nexus.media.benchmark import real

    sel, problem = pp.resolve_safe(who.scope.brand_id, tenant_id=who.scope.tenant_id, db=db)
    assert problem is None, problem
    return real.check(gw, who, sel, gen.Choices(avatar_id="look_1", voices={"en": "v_en", "hi": "v_hi"}), list(P.pieces_of(stage)),
                      stage=stage, correlation_id=str(uuid.uuid4()), confirm_spend=True, media_backend="cloudinary", **limits)


def records(admin_engine, tenant):
    with admin_engine.begin() as c:
        return c.execute(text("SELECT provider_id, kind, human_name, human_role FROM provider_activation_records WHERE"
                              " tenant_id=:t ORDER BY seq"), {"t": tenant}).all()


def test_one_staging_go_does_not_cover_the_full_stage(desk):
    assert "one decision allows 60" in missing(answers(stage="full"), desk.env)


@pytest.mark.parametrize("stage", ["smoke"])
def test_the_whole_walk_and_what_the_gateway_makes_of_it(desk, scope, db, settings, admin_engine, monkeypatch, stage):
    from brain_nexus.connectors.provider_gateway import ProviderGateway
    from brain_nexus.connectors.provider_setup import configure_gateway
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope
    from brain_nexus.media.benchmark import real

    tenant, brand = scope(f"walk{stage[0]}")
    MR.seed_facts(settings, db, tenant, brand, f"prop-{uuid.uuid4().hex[:6]}")
    a = answers(tenant, brand, stage=stage)
    rc, out, asked = desk(a, db=db, settings=settings, stop_at=3)  # the billing approver is not there
    assert rc == 2 and len(asked) == 3 and asked[2].startswith("I Bela Biller APPROVE SPENDING UP TO USD 30.00")
    assert {k for _p, k, *_ in records(admin_engine, tenant)} == {"OWNER_VERIFY", "PROVIDER_APPROVE"}
    rc, out, asked = desk(a, db=db, settings=settings)
    assert rc == 0 and [x.split()[1] for x in asked] == ["Bela", "Olga"], asked
    got = records(admin_engine, tenant)
    assert len(got) == 16 and {(r.human_name, r.human_role) for r in got if r.kind == "BILLING_APPROVE"} == {
        ("Bela Biller", "billing_approver")}
    assert f"--stage {stage}" in out and "--confirm-spend" in out
    rc, out, asked = desk(a, db=db, settings=settings)
    assert rc == 0 and asked == [] and len(records(admin_engine, tenant)) == 16  # nothing is asked twice

    env = {**desk.env, "BN_ENV": "dev", "BN_PROVIDER_REAL_ENABLED": "1"}
    for k, v in env.items():
        if k != "BN_ENV":
            monkeypatch.setenv(k, v)
    gw = configure_gateway(ProviderGateway(db, settings, environ=env), env)
    prices, step = real.confirmed_prices(gw)
    assert (prices["avatar_6"], prices["avatar_3"], prices["video_1"], prices["hyperframes"], step) == (
        50_000, 10_000, 20_000, 2_500, 1)
    op = Principal(actor_id=a["people"]["operator"]["actor_id"], roles=frozenset({"publisher", "brand_editor"}), human=True,
                   scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))
    ask = {"max_microcredits": cmd.plan_of(a)["max_microcredits"],
           "store_uploads": cmd.limits_of(a, cmd.plan_of(a))["cloudinary"]["go_requests"]}
    pre = checked(gw, op, db, stage, **ask)
    assert pre["ok"], pre["problems"]
    assert sum(gw.real_calls.values()) == 0
    rc, out, _asked = desk(a, "--stop", db=db, settings=settings, environ={**desk.env, "CI": "1"})  # stopping is always open
    assert rc == 0 and "are stopped" in out
    again = checked(gw, op, db, stage, **ask)
    assert "STAGING_SHUTDOWN" in again["codes"] and not again["ok"]


def test_wrong_words_record_nothing(desk, scope, db, settings, admin_engine):
    tenant, brand = scope("wrong")
    MR.seed_facts(settings, db, tenant, brand, f"prop-{uuid.uuid4().hex[:6]}")
    for n in (1, 2):
        rc, _out, asked = desk(answers(tenant, brand), db=db, settings=settings, stop_at=n)
        assert rc == 2 and len(asked) == n and records(admin_engine, tenant) == []
    assert not (desk.dir / "providers.json").exists() and not (desk.dir / "voices.json").exists()


# ---- development testing mode (PROPOSED ADR-0072) ---------------------------------------------------------------------
@pytest.fixture
def internal(scope, admin_engine, db, settings):
    drop_m44_rows(admin_engine)
    tenant, brand = scope("devwalk")
    MR.seed_facts(settings, db, tenant, brand, f"prop-{uuid.uuid4().hex[:6]}")
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO internal_test_clients (tenant_id, marked_by) VALUES (:t, 'test')"), {"t": tenant})
    yield tenant, brand
    drop_m44_rows(admin_engine)


def dev_answers(tenant, brand, **over):
    a = answers(tenant, brand, **{"mode": "development", **over})
    a["people"] = {k: {"full_name": "Olga Owner", "actor_id": f"owner-{tenant}"} for k in ("owner", "operator")}
    return a


def test_the_template_asks_for_the_development_mode_and_needs_no_approver(desk):
    assert json.loads(cmd.TEMPLATE.read_text(encoding="utf-8"))["mode"] == "development"
    a = dev_answers("t", "b")
    assert cmd.problems(a, desk.env) == []
    assert "mode:" in missing({**a, "mode": "production"}, desk.env)
    a["limits_usd"]["heygen"] = 11
    assert "limits_usd.heygen: more than 0 and at most 10" in missing(a, desk.env)


def test_one_sentence_for_the_full_test_names_the_small_stage_first(desk, internal, db, settings, admin_engine):
    tenant, brand = internal
    rc, out, asked = desk(dev_answers(tenant, brand, stage="full"), db=db, settings=settings, environ={**desk.env, "BN_ENV": "dev"})
    assert rc == 0 and len(asked) == 1, out
    assert out.index("starts the small stage first") < out.index("--stage smoke") < out.index("Only when they are good") \
        < out.index("--stage full")
    with admin_engine.connect() as c:
        ups = [costs.store_uploads(s, "cloudinary") for s in ("smoke", "full")]  # room for the files of both stages
        assert c.execute(text("SELECT max_requests, max_bytes FROM development_authorizations WHERE tenant_id=:t AND"
                              " provider_id='cloudinary'"), {"t": tenant}).one() == (
            sum(u["planned_uploads"] for u in ups), sum(u["max_bytes"] for u in ups))


def test_one_sentence_of_the_owner_opens_a_development_test_and_stop_ends_it(desk, internal, db, settings, admin_engine,
                                                                             monkeypatch):
    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.connectors.provider_gateway import ProviderGateway
    from brain_nexus.connectors.provider_setup import configure_gateway
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope

    tenant, brand = internal
    env = {**desk.env, "BN_ENV": "dev"}
    a = dev_answers(tenant, brand)

    def made():
        with admin_engine.connect() as c:
            return c.execute(text("SELECT provider_id, kind, max_microcredits, human_name, operator_actor_id, rate_verification"
                                  " FROM development_authorizations WHERE tenant_id=:t ORDER BY seq"), {"t": tenant}).all()

    rc, out, asked = desk(a, db=db, settings=settings, environ=env, stop_at=1)  # other words: nothing is recorded
    assert rc == 2 and len(asked) == 1 and made() == [] and not (desk.dir / "providers.json").exists()
    rc, out, asked = desk(a, db=db, settings=settings, environ=env)
    assert rc == 0 and len(asked) == 1 and asked[0].startswith("I Olga Owner CONFIRM THE FACTS, RIGHTS AND PRICES ABOVE AND"), out
    assert "$env:BN_PROVIDER_REAL_ENABLED='1'; $env:BN_MEDIA_STORE_BACKEND='cloudinary'; .\\dev.ps1 benchmark run" in out
    assert "nobody else has verified them yet" in out and "cannot be published" in out and "test-x7" not in out
    got = made()
    assert {r.provider_id for r in got} == {"openai", "elevenlabs", "heygen", "cloudinary"} and len(got) == 4
    assert all(r.max_microcredits <= 10_000_000 and r.operator_actor_id == f"owner-{tenant}"
               and r.rate_verification == "OWNER_VERIFIED_INDEPENDENT_PENDING" for r in got)
    assert records(admin_engine, tenant) == []  # no staging record, so nothing of staging is open
    assert dev.status(db, settings, tenant, environ=env)["ready"] is True
    on = {**env, "BN_PROVIDER_REAL_ENABLED": "1"}
    for k, v in on.items():
        if k != "BN_ENV":
            monkeypatch.setenv(k, v)
    gw = configure_gateway(ProviderGateway(db, settings, environ=on), on)
    who = Principal(actor_id=f"owner-{tenant}", roles=frozenset({"publisher", "brand_editor"}), human=True,
                    scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))
    most, files = cmd.plan_of(a)["max_microcredits"], costs.store_uploads("smoke", "cloudinary")["planned_uploads"]
    pre = checked(gw, who, db, "smoke", max_microcredits=most, store_uploads=files)
    assert pre["ok"], pre["problems"]  # what the owner typed is exactly enough for the stage
    assert any("Bella" in w for w in pre["warnings"]) and sum(gw.real_calls.values()) == 0
    assert not checked(gw, who, db, "smoke", max_microcredits=most, store_uploads=99)["ok"]
    assert not checked(gw, who, db, "smoke", max_microcredits=most // 2, store_uploads=files)["ok"]
    rc, out, _ = desk(a, "--stop", db=db, settings=settings, environ={**env, "CI": "1"})
    v = dev.status(db, settings, tenant, environ=env)
    assert rc == 0 and v["ready"] is False and v["stopped"]["code"] == "STOPPED_BY_PERSON"


def test_who_and_where_a_development_test_is_refused(desk, internal, scope, db, settings, admin_engine, capsys):
    tenant, brand = internal
    env, a = {**desk.env, "BN_ENV": "dev"}, dev_answers(tenant, brand)

    def refused(code, a=a, **kw):
        rc, out, asked = desk(a, db=db, settings=settings, **{"environ": env, **kw})
        assert rc != 0 and asked == [] and code in out + capsys.readouterr().out, code

    for marker in ("CLAUDECODE", "CI"):
        refused("AGENT_OR_CI_SESSION", environ={**env, marker: "1"})
    refused("INTERACTIVE_TERMINAL_REQUIRED", tty=False)
    for name in ("staging", "production"):
        refused("DEVELOPMENT_ENVIRONMENT_REQUIRED", environ={**env, "BN_ENV": name})
    refused("DEVELOPMENT_ENVIRONMENT_REQUIRED", environ=desk.env)
    refused("DEVELOPMENT_CLIENT_NOT_INTERNAL", a=dev_answers(*scope("client")))
    from brain_nexus.tests.test_m41_le_benchmark_live_db import activate

    activate(db, settings, tenant, "openai")
    refused("STAGING_APPROVAL_IN_FORCE")
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM development_authorizations")).scalar() == 0


def test_the_guided_way_asks_only_what_the_owner_alone_can_say(desk, monkeypatch, tmp_path):
    """One command: the accounts, the questions, then the sentence. Every "no" ends it, and nothing is answered for the owner."""
    import activation_questions as ask

    path = tmp_path / "approval.json"
    assert cmd.main(["--new"], io={"stdin": _Tty(), "stdout": _Tty(), "environ": desk.env}) == 0
    a = json.loads(path.read_text(encoding="utf-8"))
    assert (a["client_id"], a["brand_id"], a["mode"], a["stage"]) == ("demo-forex", "demo-forex-brand", "development", "full")
    assert a["prices"]["avatar_6_per_second"] == 0.1 and a["limits_usd"] == {"openai": 10, "elevenlabs": 10, "heygen": 10}
    assert not a["people"]["owner"]["full_name"] and a["prices"]["accepted_by_owner"] is None and not a["prices"]["checked_on"]
    assert all(v is None for k, v in a["rights"].items() if k.startswith(("we_may", "heygen_api")))
    said = missing(a, desk.env)
    assert "accepted_by_owner" in said and "people.owner.full_name" in said and "stock_avatar" in said
    path.unlink()

    monkeypatch.setattr(cmd, "read_accounts", lambda *_a: 0)  # the fixture's reading is there already
    went = []
    monkeypatch.setattr(cmd, "run_development", lambda a, _io: went.append(a) or 0)

    def go(replies, environ=None):
        left, out = iter(replies), _Tty()
        rc = cmd.main(["--guided"], io={"stdin": _Tty(), "stdout": out, "input_fn": lambda _p: next(left), "environ": environ or {
            **desk.env, "BN_ELEVENLABS_VOICE_ID_EN": "v_en"}, "db_factory": lambda: (_Answers(), None)})
        return rc, out.getvalue(), list(left)

    assert go([], {**desk.env, "CLAUDECODE": "1"})[0] == 2 and not path.exists()
    a = ask.prefill(json.loads(cmd.TEMPLATE.read_text(encoding="utf-8")))
    a["rights"] |= {"english_voice_id": "v_en", "hindi_voice_id": "v_hi", "avatar_id": "look_1"}
    ask.save(path, a)
    rc, out, _ = go(["Olga Owner", "no"])
    assert rc == 2 and went == [] and "Nothing was authorized" in out
    assert json.loads(path.read_text(encoding="utf-8"))["prices"]["accepted_by_owner"] is None
    # the name is kept; the rest is asked in turn, and a right that is not confirmed ends it
    rc, out, _ = go(["yes", "yes", "yes", "yes", ""])
    assert rc == 2 and went == [] and "we_may_use_the_voices_for_a_speaking_avatar is not confirmed" in out
    rc, out, left = go(["yes", "yes", "yes", "", ""])
    assert rc == 0 and left == [] and len(went) == 1 and went[0]["people"]["operator"]["full_name"] == "Olga Owner", out
    assert went[0]["prices"]["checked_on"] == datetime.now(timezone.utc).date().isoformat() and cmd.problems(went[0], desk.env) == []


@pytest.mark.parametrize("argv", [["--guided"], []])
def test_a_database_that_does_not_answer_is_said_before_the_first_question(desk, monkeypatch, capsys, argv):
    """D-55: the owner answered everything, and only then the command found out that it could not reach the database."""
    import socket

    from brain_nexus.infra import db as D

    monkeypatch.setattr(D, "CONNECT_TIMEOUT_S", 2)
    monkeypatch.setattr(cmd, "read_accounts", lambda *_a: pytest.fail("nothing is read before the database answers"))
    with socket.socket() as s:  # a port on which nobody listens
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    db = D.Database(f"postgresql+psycopg://nobody:not-a-password@127.0.0.1:{port}/none")
    (desk.dir / "approval.json").write_text(json.dumps(answers(mode="development")), encoding="utf-8")
    before = (desk.dir / "approval.json").read_bytes()
    rc = cmd.main(argv, io={"stdin": _Tty(), "stdout": _Tty(), "environ": desk.env, "input_fn": lambda _p: pytest.fail("asked"),
                            "db_factory": lambda: (db, SimpleNamespace(pg_host="127.0.0.1", pg_port=port))})
    said = capsys.readouterr().out
    assert rc == 2 and "DATABASE_NOT_REACHABLE" in said and f"127.0.0.1:{port}" in said and "not-a-password" not in said
    assert (desk.dir / "approval.json").read_bytes() == before


def test_a_finished_piece_is_made_anew_only_when_the_owner_names_it(desk, capsys):
    rc, out, _asked = desk(answers(), "--stage", "smoke", "--again", "D01,D10", "--check")
    assert rc == 0 and out.count("made anew") == 2
    rc, out, _asked = desk(answers(), "--stage", "smoke", "--again", "D01", "D06", "D10", "--check")  # as PowerShell passes it on
    assert rc == 0 and out.count("made anew") == 3
    for wrong in ("D99", "D01=0", "D01=x"):
        capsys.readouterr()
        rc, _out, _asked = desk(answers(), "--stage", "smoke", "--again", wrong, "--check")
        assert rc == cmd.EXIT_REFUSED and "RETAKE_NOT_ALLOWED" in capsys.readouterr().out, wrong
    a = {**answers(), "stage": "smoke", "again": {"D10": 1, "D01": 1}}
    line = cmd.start_command(a, cmd.plan_of(a))
    assert line.endswith(" --retake D01=1 --retake D10=1") and "--retake" in cmd.powershell(line)
    assert "--retake" not in cmd.start_command({**a, "again": {}}, cmd.plan_of(a))

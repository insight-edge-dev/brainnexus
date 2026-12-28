"""Mission 45 (PROPOSED, operator OP-11): one missing presenter clip for a finished film. A person's order, never a program's;
one at most; and the same film afterwards, with the presenter in one more scene. Fake transports only: no key, no spend."""

from __future__ import annotations

import json
import os
import shlex
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.connectors.provider_types import ChargeStatus, ErrorKind, Operation, ProviderError
from brain_nexus.media.benchmark import missing_clip as mc
from brain_nexus.media.creative import provider_media as PM
from brain_nexus.tests.test_m41_le_benchmark_live_db import _no_network, rows, scope  # noqa: F401 - fixtures
from brain_nexus.tests.test_m44_activate_benchmark import cmd, desk, dev_answers, internal  # noqa: F401 - fixtures
from brain_nexus.tests.test_m44_real_benchmark_db import B, needs_renderer, owner  # noqa: F401 - fixtures


def an_offer(**over) -> mc.Offer:
    """The figures of an invented film: 40 s, 12 s with the presenter, a scene of 7 s with a voice of 6.9 s."""
    task = SimpleNamespace(script="Keep every loss small.", avatar_id="look_1", voice_id="v_en", engine="presenter_premium")
    return mc.Offer(**{**dict(brief_id="bf-1", unit_id="u02", format_key="presenter_short", run_id="", scene_no=2, headline="Small losses",
                              speech_sha256="a" * 64, speech_ms=6_900, scene_ms=7_000, film_ms=40_000, seen_ms=12_000, share_needed=0.45,
                              aspect="9:16", task=task, price=100_000, step_s=1, reserved_s=10), **over})


def test_what_the_person_reads_and_why_a_limit_refuses():
    o = an_offer()
    assert (o.share_now, o.share_after, o.likely_s, o.likely, o.reserved) == (0.30, 0.475, 7, 700_000, 1_000_000)
    shown = "\n".join(mc.lines(o, mc.MOST_USUAL))
    for said in ("scene 2 (u02)", "Keep every loss small.", "6.900 s", "30.0%", "47.5%; needed: 45%", "10 s = USD 1.0000", "7 s = USD 0.7000",
                 "Your limit for this order: USD 0.9000"):
        assert said in shown, said
    code, why = mc.why_not(o, mc.MOST_USUAL)
    assert code == "CLIP_ABOVE_LIMIT" and "10 s have to be reserved" in why and "USD 0.7000" in why
    assert mc.why_not(o, 1_000_000) is None
    for wrong in (0, -1, mc.MOST_EVER + 1, 5_000_000):  # whatever a person types, one clip never costs more than the fixed bound
        assert mc.why_not(o, wrong)[0] == "LIMIT_NOT_ALLOWED"
    assert mc.why_not(an_offer(reserved_s=11), mc.MOST_EVER)[0] == "CLIP_ABOVE_LIMIT"
    assert mc.why_not(an_offer(scene_ms=5_900), mc.MOST_EVER)[0] == "CLIP_NOT_ENOUGH"
    there = an_offer(have="b" * 64)
    assert there.reserved == 0 and mc.why_not(there, 1) is None and "Nothing is ordered" in mc.lines(there, 1)[-1]


def test_a_clip_that_was_paid_for_is_found_by_every_later_version():
    """The order is known by this key. Another key for the same words, face and voice would buy the clip a second time, so
    a change of it is a decision about money and not a detail."""
    from brain_nexus.media import video_tasks as vt

    task = vt.AvatarVideoTask(task_id="bf-1-pres-u02", script="Keep every loss small.", avatar_id="look_1", voice_id="v_en", aspect_ratio="16:9",
                              use="short_presenter", language="en", engine="presenter_premium", audio_sha256="a" * 64, audio_duration_ms=6_900,
                              audio_provider="elevenlabs")
    assert vt.billable_key("t1", "b1", mc.PROVIDER, task) == "media:video:1b38ff1843ab3d3fe1a920ea2dd43d979b3dc4f9"
    assert vt.billable_key("t1", "b1", mc.PROVIDER, task.model_copy(update={"task_id": "another-film-u02"})) == "media:video:1b38ff1843ab3d3fe1a920ea2dd43d979b3dc4f9"


def test_the_limit_as_a_person_types_it():
    import missing_clip as cli

    assert [cli.limit_of(x) for x in (None, "0.90", "1", "1.01", "0", "-1", "much", "NaN", "Infinity")] == [
        900_000, 900_000, 1_000_000, 1_010_000, 0, 0, 0, 0, 0]


def test_no_program_can_order_and_the_arguments_belong_together(desk, monkeypatch, capsys):  # noqa: F811
    import benchmark_m41 as bench

    a, said = dev_answers("t", "b"), ("--missing-clip", "bf-1", "--scene", "u02")
    for env, tty, code in (({"CLAUDECODE": "1"}, True, "AGENT_OR_CI_SESSION"), ({"CI": "1"}, True, "AGENT_OR_CI_SESSION"),
                           ({}, False, "INTERACTIVE_TERMINAL_REQUIRED")):
        assert desk(a, *said, "--most-usd", "1.00", environ={**desk.env, **env}, tty=tty)[0] == 2
        assert code in capsys.readouterr().out
    line = ["clip", "--tenant", "t", "--brand", "b", "--film", "bf-1", "--scene", "u02", "--operator-id", "o", "--confirm-spend",
            "--max-microcredits", "900000"]
    monkeypatch.setattr(bench, "_client", lambda *_a: pytest.fail("nothing is opened for a program"))
    monkeypatch.setenv("CI", "1")
    assert bench.main(line) == 2 and "AGENT_OR_CI_SESSION" in capsys.readouterr().out
    monkeypatch.setattr(bench, "human_guard", lambda *_a: None)
    assert bench.main(line[:9]) == 2
    out = capsys.readouterr().out
    assert all(c in out for c in ("OPERATOR_ID_REQUIRED", "CONFIRM_SPEND_REQUIRED", "MAX_MICROCREDITS_REQUIRED"))
    # composing again is a person's step too, and it takes no word about money
    monkeypatch.setattr(bench, "human_guard", lambda *_a: "AGENT_OR_CI_SESSION")
    again = [*line[:7], "--again", "--operator-id", "o"]
    assert bench.main(again) == 2 and "AGENT_OR_CI_SESSION" in capsys.readouterr().out
    monkeypatch.setattr(bench, "human_guard", lambda *_a: None)
    for more in (["--confirm-spend"], ["--max-microcredits", "1"], ["--scene", "u02"]):
        assert bench.main([*again, *more]) == 2 and "NOTHING_IS_ORDERED_HERE" in capsys.readouterr().out
    assert bench.main([*line[:7], *line[9:]]) == 2 and "SCENE_REQUIRED" in capsys.readouterr().out
    for wrong in (("--missing-clip", "bf-1"), ("--scene", "u02"), ("--show",), ("--most-usd", "1")):
        with pytest.raises(SystemExit):
            desk(a, *wrong)


def test_an_unknown_film_is_refused_and_nothing_is_recorded(desk, internal, db, settings, admin_engine):  # noqa: F811
    tenant, brand = internal
    rc, out, asked = desk(dev_answers(tenant, brand), "--missing-clip", "bf-0000000000000000", "--scene", "u02", db=db, settings=settings,
                          environ={**desk.env, "BN_ENV": "dev"})
    assert rc == 2 and not asked and "no finished real film with this name" in out
    assert rows(admin_engine, "SELECT count(*) FROM development_authorizations WHERE tenant_id=:t", t=tenant) == [(0,)]


def test_a_clip_with_the_scenes_own_voice_puts_the_presenter_into_that_scene():
    from pydantic import BaseModel

    class Unit(BaseModel):
        unit_id: str
        presenter: bool = False

    class Film(BaseModel):
        format_key: str = "presenter_short"
        format_kind: str = "video"
        units: tuple[Unit, ...] = (Unit(unit_id="u01", presenter=True), Unit(unit_id="u02"), Unit(unit_id="u03"))

    has = lambda *x: [{"role": r, "unit_id": u, "asset_sha256": "a" * 64} for r, u in x]  # noqa: E731
    seen = lambda f: [u.unit_id for u in f.units if u.presenter]  # noqa: E731
    film = Film()
    assert seen(PM.presented(film, has(("narration", "u02"), ("presenter", "u02")))) == ["u01", "u02"]
    assert seen(film) == ["u01"]  # the stored plan itself is never changed
    assert PM.presented(film, has(("presenter", "u02"))) is film and PM.presented(film, has(("narration", "u02"))) is film
    assert PM.presented(film, None) is film
    drawn = Film(format_key="motion_graphic_short")
    assert PM.presented(drawn, has(("narration", "u02"), ("presenter", "u02"))) is drawn  # a format without a presenter


@needs_renderer
def test_one_clip_is_ordered_once_and_the_film_is_composed_again(owner, desk, db, settings, admin_engine, monkeypatch, capsys):  # noqa: F811
    """The whole way on fake transports: a film, the free look, the owner's sentence, the printed line, and the line again."""
    import benchmark_m41 as bench

    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.media import piece_limits as L

    x = owner("clip", only=("D10",))
    v = next(d for d in x.command()["deliverables"] if d["deliverable_id"] == "D10")
    assert v["status"] == "PRODUCED", (v.get("error_code"), v.get("message"))
    film = rows(admin_engine, "SELECT brief_id FROM creative_qc_reports WHERE tenant_id=:t ORDER BY created_at DESC LIMIT 1", t=x.tn)[0][0]
    brief, made = mc.film_of(db, x.tn, x.b, film)
    given = {(i["role"], i["unit_id"]): i["asset_sha256"] for i in made["provider_inputs"]}
    clips = [u for r, u in given if r == "presenter"]
    free = [u.unit_id for u in brief.units if ("narration", u.unit_id) in given and u.unit_id not in clips]
    assert free, given
    if len(clips) >= L.MOST[brief.format_key].clips:  # this film of the fake writer already has the most clips: one more for the test
        most = L.MOST[brief.format_key]
        monkeypatch.setitem(L.MOST, brief.format_key, type(most)(**{**most.__dict__, "clips": len(clips) + 1}))
    scene, env, before = free[0], {**desk.env, "BN_ENV": "dev"}, dict(x.fake.calls)

    def ask(*more, a=x.a):
        return desk(a, "--missing-clip", film, "--scene", scene, *more, db=db, settings=settings, environ=env)

    def auths():
        return rows(admin_engine, "SELECT count(*) FROM development_authorizations WHERE tenant_id=:t AND kind='AUTHORIZE'", t=x.tn)[0][0]

    n = auths()
    rc, out, asked = ask("--show")
    assert rc == 0 and not asked and "Only shown" in out and "HeyGen wallet: USD" in out and "after this order at least USD" in out, out
    for limit, code in (("0.05", "CLIP_ABOVE_LIMIT"), ("1.01", "LIMIT_NOT_ALLOWED")):
        rc, out, asked = ask("--most-usd", limit)
        assert rc == 2 and not asked and code in capsys.readouterr().out and "Nothing was ordered" in out
    taken = desk(x.a, "--missing-clip", film, "--scene", clips[0], db=db, settings=settings, environ=env)
    assert taken[0] == 2 and "shows the presenter already" in taken[1]
    small = {**x.a, "limits_usd": {**x.a["limits_usd"], "heygen": 0.10}}
    assert ask(a=small)[0] == 2 and "CEILING_REACHED" in capsys.readouterr().out  # what was used before counts first
    assert auths() == n and x.fake.calls == before

    rc, out, asked = ask()
    assert rc == 0 and len(asked) == 1 and "ORDER ONE PRESENTER CLIP FOR SCENE" in asked[0], out
    o = mc.offer(db, x.tn, x.b, brief_id=film, unit_id=scene, prices=cmd.prices_of(x.a)[0], step_s=1)
    got = rows(admin_engine, "SELECT provider_id, max_requests, per_request_max_microcredits, per_run_max_microcredits FROM"
               " development_authorizations WHERE tenant_id=:t ORDER BY seq DESC LIMIT 1", t=x.tn)
    assert auths() == n + 1 and got == [("heygen", 1, o.reserved, o.reserved)]
    told = shlex.split(next(s for s in out.splitlines() if s.strip().startswith("BN_PROVIDER_REAL_ENABLED=1")))
    assert told[:2] == ["BN_PROVIDER_REAL_ENABLED=1", "BN_MEDIA_STORE_BACKEND=local"]
    line = [*told[told.index("clip"):], "--allow-persistent-sandbox"]

    def run():
        capsys.readouterr()
        rc = bench.main(line)
        return rc, {e["event"]: e for e in map(json.loads, (s for s in capsys.readouterr().out.splitlines() if s.startswith("{")))}

    rc, said = run()
    assert rc == 0 and said["clip"]["ordered"] is True, said
    sent = [r for r in x.fake.of("heygen", Operation.VIDEO)][len(clips):]
    assert len(sent) == 1 and x.fake.calls == {**before, "heygen": before["heygen"] + 1}  # no new voice, no new picture, no new script
    again, new = mc.film_of(db, x.tn, x.b, film)
    media = {(i["role"], i["unit_id"]): i["asset_sha256"] for i in new["provider_inputs"]}
    assert media == {**given, ("presenter", scene): said["clip"]["asset_sha256"]} and again == brief
    lips = rows(admin_engine, "SELECT settings FROM video_jobs WHERE tenant_id=:t AND asset_sha256=:s", t=x.tn, s=said["clip"]["asset_sha256"])
    assert lips[0][0]["audio"] == given["narration", scene]  # the mouth says exactly the stored voice
    share = said["film"]["presenter_share"]
    assert share == pytest.approx(o.share_after, abs=0.02) and share > o.share_now and said["film"]["published"] is False
    assert dev.status(db, settings, x.tn)["stopped"]["code"] == "BENCHMARK_FINISHED"  # the one order is used up

    rc, said = run()  # the same line again, although the authorization has ended: the stored clip, no order
    assert rc in (0, 2) and x.fake.calls["heygen"] == before["heygen"] + 1, said
    assert said.get("refused", {}).get("codes") == ["CLIP_ALREADY_IN_THE_FILM"]

    # a later version of the composer draws the same film again from the stored files alone: the clip is bought once
    reports = lambda: rows(admin_engine, "SELECT report_id FROM creative_qc_reports WHERE tenant_id=:t AND brief_id=:f ORDER BY created_at",  # noqa: E731
                           t=x.tn, f=film)
    decided = lambda: rows(admin_engine, "SELECT (SELECT count(*) FROM approvals WHERE tenant_id=:t), (SELECT count(*) FROM provider_requests"  # noqa: E731
                                         " WHERE tenant_id=:t), (SELECT count(*) FROM publication_jobs WHERE tenant_id=:t)", t=x.tn)
    old, was = reports(), decided()
    monkeypatch.setenv("BN_PROVIDER_REAL_ENABLED", "1")  # whatever the terminal says
    capsys.readouterr()
    at = line.index("--operator-id")
    assert bench.main([*line[:line.index("--scene")], "--again", *line[at:at + 2], "--allow-persistent-sandbox"]) == 0
    said = {e["event"]: e for e in map(json.loads, (s for s in capsys.readouterr().out.splitlines() if s.startswith("{")))}
    assert said["film"]["presenter_share"] == pytest.approx(share, abs=0.02) and said["film"]["human_acceptance"] == "PENDING"
    assert os.environ["BN_PROVIDER_REAL_ENABLED"] == "0"
    now = reports()
    assert now[:len(old)] == old and said["film"]["report_id"] == now[-1][0] and len(now) > len(old)  # the earlier versions stay
    assert decided() == was and x.fake.calls == {**before, "heygen": before["heygen"] + 1}


@needs_renderer
def test_a_clip_that_fails_or_is_unclear_is_never_ordered_twice(owner, desk, db, settings, monkeypatch, capsys):  # noqa: F811
    import benchmark_m41 as bench

    from brain_nexus.media import piece_limits as L

    x = owner("clipbad", only=("D10",))
    x.command()
    with db.scoped(x.tn, x.b) as conn:
        film = conn.execute(text("SELECT brief_id FROM creative_qc_reports WHERE NOT synthetic ORDER BY created_at DESC LIMIT 1")).scalar()
    brief, made = mc.film_of(db, x.tn, x.b, film)
    have = {(i["role"], i["unit_id"]) for i in made["provider_inputs"]}
    scene = next(u.unit_id for u in brief.units if ("narration", u.unit_id) in have and ("presenter", u.unit_id) not in have)
    most = L.MOST[brief.format_key]
    monkeypatch.setitem(L.MOST, brief.format_key, type(most)(**{**most.__dict__, "clips": 6}))
    env = {**desk.env, "BN_ENV": "dev"}
    said = ("--missing-clip", film, "--scene", scene)
    rc, out, _asked = desk(x.a, *said, db=db, settings=settings, environ=env)
    assert rc == 0, out
    line = shlex.split(next(s for s in out.splitlines() if s.strip().startswith("BN_PROVIDER_REAL_ENABLED=1")))
    line = [*line[line.index("clip"):], "--allow-persistent-sandbox"]

    def rule(prov, r, _n):
        if r.operation is Operation.VIDEO:
            raise ProviderError(ErrorKind.READ_TIMEOUT, "no answer after the order", charge=ChargeStatus.UNKNOWN)

    x.fake.rule = rule
    assert bench.main(line) == 2 and "CLIP_NOT_READY" in capsys.readouterr().out
    n = len(x.fake.of("heygen", Operation.VIDEO))
    x.fake.rule = None
    assert bench.main(line) == 2 and "CLIP_ALREADY_ORDERED" in capsys.readouterr().out
    rc, out, asked = desk(x.a, *said, db=db, settings=settings, environ=env)
    assert rc == 2 and not asked and "was ordered before" in out and len(x.fake.of("heygen", Operation.VIDEO)) == n

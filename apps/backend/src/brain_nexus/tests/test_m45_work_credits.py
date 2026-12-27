"""Mission 45, T34 to T36: credits of single pictures, voices, presenters, scenes and media jobs, and of extra work for a piece (throwaway
database). Everything is synthetic: no provider is asked, no price is one of the owner."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.commercial import prices, wallet
from brain_nexus.core.commercial import work_credits as wc
from brain_nexus.core.commercial.brand_limits import BrandLimits
from brain_nexus.media import generation as gen
from brain_nexus.media import media_jobs as mj
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m44_support import approve_waiting
from brain_nexus.tests.test_m45_commercial_db import A, BOSS, CHARGES, B, M, credits, fresh, price_body, refused, start, world  # noqa: F401

ONE = f"{A}-one"
UNITS = {"picture": 2 * M, "picture_large": 3 * M, "voice_text": M, "presenter_second": M // 2, "clip_second": M, "film_minute": 4 * M, "media_job": M}


@pytest.fixture
def priced(db, settings, fresh, world, admin_engine):  # noqa: F811
    """A client with a running subscription (100 credits) and an approved price for every kind of work."""
    start(fresh)
    last = world.price_versions(BOSS)["items"][0]["version"]
    world.add_price(BOSS, price_body(last, charges={**CHARGES, **UNITS, "extra_percent": 50}))
    approve_waiting(db, settings)
    yield last + 1
    with admin_engine.begin() as c:  # the next test begins without prices for such work
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM price_decisions WHERE kind='CREDIT_PRICE' AND ref=:v"), {"v": str(last + 1)})
        c.execute(text("DELETE FROM credit_price_versions WHERE version=:v"), {"v": last + 1})


def hold(db, *works, run_id=None, brand=ONE, kind="generation"):
    with db.scoped(A) as conn:
        return wc.hold(conn, A, brand, works, "somebody", work_kind=kind, run_id=run_id)


def end(db, base: str, made: int) -> None:
    with db.scoped(A) as conn:
        wc.close(conn, A, base, made, "the test ended it")


def test_without_an_approved_price_nothing_is_held_and_the_answer_says_why(db, settings, fresh, world, admin_engine):  # noqa: F811
    assert hold(db, wc.Work("order:free", "picture", 1)) == []  # a client without a subscription works as before
    start(fresh)
    e = refused("CREDIT_PRICE_UNKNOWN", hold, db, wc.Work("order:a", "picture", 1))
    assert "no credit price yet for: Single picture" in e.message and "another one approves it" in e.message
    last = world.price_versions(BOSS)["items"][0]["version"]
    for wrong in ({**CHARGES, "picture": 0}, {**CHARGES, "sculpture": M}, {**CHARGES, "extra_percent": 101}, {"picture": M}):
        refused("VALIDATION_FAILED", world.add_price, BOSS, price_body(last, charges=wrong))
    got = world.add_price(BOSS, price_body(last, charges={**CHARGES, "picture": 2 * M}))
    assert got["work"]["picture"] == "Single picture" and got["items"][0]["charges"]["picture"] == 2 * M
    refused("CREDIT_PRICE_UNKNOWN", hold, db, wc.Work("order:a", "picture", 1))  # entered by one person: it does not count yet
    approve_waiting(db, settings)
    assert hold(db, wc.Work("order:a", "picture", 1))[0].new
    refused("CREDIT_PRICE_UNKNOWN", hold, db, wc.Work("order:b", "picture", 1), wc.Work("order:c", "voice_text", 1))  # one part has none: nothing is held
    assert credits(db) == {"available": 98 * M, "held": 2 * M, "used": 0}
    with db.scoped(A) as conn:
        assert conn.execute(text("SELECT price_version FROM credit_reservations WHERE unit='picture'")).scalar_one() == last + 1
        said = wc.needed(conn, A, ONE, [wc.Work("order:c", "voice_text", 1)])
    assert said["microcredits"] is None and said["problem"]["code"] == "CREDIT_PRICE_UNKNOWN"
    # back to the figures of before: a new version without that price, and the history keeps both
    world.add_price(BOSS, {**price_body(last + 1), "rolls_back_to": last})
    approve_waiting(db, settings)
    refused("CREDIT_PRICE_UNKNOWN", hold, db, wc.Work("order:d", "picture", 1))
    assert [("picture" in x["charges"]) for x in world.price_versions(BOSS)["items"][:3]] == [False, True, False]


def test_what_was_made_is_used_and_the_rest_comes_back_once(db, priced):
    big, small = wc.Work("order:big", "picture_large", 2), wc.Work("clip:x", "presenter_second", 60)
    assert [h.new for h in hold(db, big, small)] == [True, True]
    assert credits(db) == {"available": 64 * M, "held": 36 * M, "used": 0}
    assert [h.new for h in hold(db, big, small)] == [False, False] and credits(db)["held"] == 36 * M  # the same order again
    end(db, "clip:x", 21)  # 21 of 60 seconds
    end(db, "clip:x", 60)
    end(db, "order:big", 0)
    assert credits(db) == {"available": 100 * M - 21 * M // 2, "held": 0, "used": 21 * M // 2}
    assert not hold(db, small)[0].new and credits(db)["held"] == 0  # used: it is not paid again
    assert hold(db, big)[0].new and credits(db)["held"] == 6 * M  # it had failed: a new try is a new hold
    end(db, "order:big", 9)  # never more than was held
    assert credits(db)["used"] == 21 * M // 2 + 6 * M
    with db.scoped(A) as conn:
        seen = {h["piece"] for h in wallet.wallet_view(conn, A, since=None)["holds"]}
    assert seen == {"Presenter, one second", "Single large picture (over 2 megapixels)"}


def test_the_client_and_the_brand_keep_their_limits_and_an_order_is_held_as_a_whole(db, settings, priced, admin_engine):
    refused("CLIENT_CREDITS_USED_UP", hold, db, wc.Work("order:1", "picture", 1), wc.Work("order:2", "clip_second", 99))
    assert credits(db) == {"available": 100 * M, "held": 0, "used": 0}
    BrandLimits(db, settings).set(BOSS, A, ONE, {"month_microcredits": 5 * M, "reason": "a limit of the test", "expected_version": 0})
    try:
        assert hold(db, wc.Work("order:1", "picture", 2))[0].new
        assert refused("BRAND_CREDITS_USED_UP", hold, db, wc.Work("order:2", "picture", 1)).details["available"] == M
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM brand_credit_limits WHERE tenant_id=:t"), {"t": A})


def _piece(db, engine, amount: int = 10) -> str:
    """A production run whose piece holds ``amount`` credits."""
    run, key = str(uuid.uuid4()), f"piece-{uuid.uuid4()}"
    with engine.begin() as c:
        c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id, idempotency_key,"
                       " request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, result) VALUES (:e, :t, :b, NULL, 'x', 'c', :k, :h,"
                       " :w, 'PROD', 'RUNNING', CAST(:o AS jsonb), '{}')"),
                  {"e": run, "w": f"m45w-{run}", "t": A, "b": ONE, "k": key, "h": "0" * 64, "o": json.dumps({"kind": "production_run_b9c"})})
    with db.scoped(A) as conn:
        wallet.hold(conn, A, ONE, key, amount * M, "x", work_kind="production_run", pipeline="static", price_version=1)
    return run


def test_extra_work_names_the_hold_of_its_piece_and_stays_inside_the_approved_share(db, priced, admin_engine):
    run = _piece(db, admin_engine)  # 10 credits, so 5 for extra work
    assert hold(db, wc.Work("order:x1", "picture", 2), run_id=run)[0].new
    e = refused("PIECE_EXTRA_USED_UP", hold, db, wc.Work("order:x2", "picture", 1), run_id=run)
    assert e.details == {"needed": 2 * M, "available": M} and credits(db)["held"] == 14 * M
    with db.scoped(A) as conn:
        parent = wc.piece_hold(conn, A, run)
        got = {str(h["reservation_id"]): h for h in wallet.wallet_view(conn, A, since=None)["holds"]}
        child = next(h for h in got.values() if h["unit"] == "picture")
        assert str(child["parent_reservation_id"]) == str(parent["reservation_id"]) and child["quantity"] == 2
        assert wc.needed(conn, A, ONE, [wc.Work("order:x2", "picture", 1)], run_id=run)["problem"]["code"] == "PIECE_EXTRA_USED_UP"
    end(db, "order:x1", 1)  # one of two pictures: the room of the other is free again
    assert hold(db, wc.Work("order:x2", "picture", 1), run_id=run)[0].new
    assert hold(db, wc.Work("order:own", "picture", 1), run_id=str(uuid.uuid4()))[0].new  # no such piece: work of its own
    # the database refuses a hold under extra work, and one under a piece of another brand
    for sql in ("SELECT gen_random_uuid(), tenant_id, wallet_id, 'bad-1', 1, 'x', used_by_brand_id, 'generation', 'picture', 1, 'picture', 1, 1, reservation_id"
                " FROM credit_reservations WHERE parent_reservation_id IS NOT NULL LIMIT 1",
                f"SELECT gen_random_uuid(), tenant_id, wallet_id, 'bad-2', 1, 'x', '{B}-one', 'generation', 'picture', 1, 'picture', 1, 1, reservation_id"
                " FROM credit_reservations WHERE work_kind='production_run' LIMIT 1"):
        with pytest.raises(DBAPIError, match="CREDIT_PARENT"), db.scoped(A) as conn:
            conn.execute(text("INSERT INTO credit_reservations (reservation_id, tenant_id, wallet_id, idempotency_key, amount_microcredits, created_by,"
                              f" used_by_brand_id, work_kind, pipeline, price_version, unit, quantity, unit_microcredits, parent_reservation_id) {sql}"))
    with db.scoped(A) as conn:
        key = conn.execute(text("SELECT idempotency_key FROM brain_executions WHERE execution_id=CAST(:r AS uuid)"), {"r": run}).scalar_one()
        wallet.release(conn, A, key, "x")
    refused("PIECE_CREDITS_GIVEN_BACK", hold, db, wc.Work("order:x3", "picture", 1), run_id=run)


def _plan() -> NS:
    """What ``generation.plan`` makes for a picture, a scene that fails, a presenter with a voice of its own, and a picture nobody knows about."""
    def req(key: str, **k) -> NS:
        return NS(idempotency_key=key, options=k.get("options", {}), input_texts=k.get("texts", ()), max_output_units=k.get("units", 1))

    def made(request: NS, **detail) -> NS:
        return NS(status="PREPARED", request=request, detail=detail)

    needs = [NS(need_id="art", role="artwork"), NS(need_id="scene", role="b_roll"), NS(need_id="host", role="presenter"), NS(need_id="lost", role="artwork")]
    size = {"size": "1024x1536", "n": 1}
    return NS(needs=needs, check={"ok": True, "problems": []}, prepared={
        "art": made(req("k-art", options=size)), "scene": made(req("k-scene", units=6)), "lost": made(req("k-lost", options=size)),
        "host": made(req("k-host", units=30), task=NS(task_id="bf-host", script="Hello there")),
        "host+voice": made(req("k-voice", texts=("x" * 1001,))), "off": NS(status="HELD", request=None, detail={})})


def test_an_order_of_media_holds_before_it_sends_and_settles_what_came_back(db, settings, priced, monkeypatch):
    pl, seen = _plan(), []
    monkeypatch.setattr(gen, "open_order", lambda *_a, **_k: (None, pl))
    p = NS(actor_id="editor", human=True)

    def make(*_a, **_k):
        seen.append(credits(db)["held"])  # 2 + 6 + 15 + 2 (voice) + 2
        it = lambda i, status, ms=None: gen.Item(i, "artwork", None, True, "x", status, duration_ms=ms)  # noqa: E731
        with db.scoped(A) as conn:  # the clip reached its end in its own record
            wc.clip_ended(conn, {"tenant_id": A, "brand_id": ONE, "task_id": "bf-host", "script_sha256": wc_sha("Hello there"), "state": "COMPLETED", "duration_ms": 9_400})
        return NS(items=[it("art", "READY"), it("scene", "FAILED"), it("host", "READY", 9_400), it("lost", "UNCERTAIN")], view=lambda: {})

    from brain_nexus.media.video_tasks import script_sha256 as wc_sha
    monkeypatch.setattr(gen, "generate", make)
    order = lambda: gen.order(db, settings, p, brief_id="bf-1", store=object(), credits=wc.OrderCredits(db, A, ONE, "editor", None))  # noqa: E731
    order()
    assert seen == [27 * M]
    # the picture 2, ten seconds 5; the scene and the voice that was never ordered came back; the unknown picture stays held
    assert credits(db) == {"available": 91 * M, "held": 2 * M, "used": 7 * M}

    def refuse(*_a, **_k):
        raise gen.GenerationRefused("X", "nothing was sent")

    monkeypatch.setattr(gen, "generate", refuse)
    with pytest.raises(gen.GenerationRefused):
        order()
    assert credits(db) == {"available": 91 * M, "held": 2 * M, "used": 7 * M}


def test_a_media_job_uses_the_minutes_of_its_film_and_a_failed_one_nothing(db, priced):
    st = mj.MediaJobStore(db)

    def job(key: str, kind: str, params: dict, state: str, output: dict | None = None) -> None:
        with db.scoped(A, ONE) as conn:
            work = wc.of_job(conn, A, ONE, kind, params, key)
        hold(db, work, kind="media_job")
        row, _ = st.claim(A, ONE, job_type=kind, idempotency_key=key, params={}, request_sha="0" * 64, actor_id="x", correlation_id="c")
        assert credits(db)["held"] > 0
        st.finalize(A, ONE, row["job_id"], 1, state=state, output=output, output_sha256="a" * 64 if state == "SUCCEEDED" else None,
                    error_code=None if state == "SUCCEEDED" else "RENDER_FAILED")
        assert credits(db)["held"] == 0

    job("job-film-1", "video_render", {"max_duration_ms": 180_000}, "SUCCEEDED", {"assets": [{"duration_ms": 61_000}, {"duration_ms": None}]})
    assert credits(db)["used"] == 8 * M  # two started minutes of three
    job("job-film-2", "production_render", {}, "FAILED")
    job("job-card-1", "image_static", {}, "SUCCEEDED", {})
    assert credits(db) == {"available": 91 * M, "held": 0, "used": 9 * M}
    with db.scoped(A, ONE) as conn:
        assert wc.of_job(conn, A, ONE, "media_validation", {}, "k") is None  # looks only
        assert wc.of_job(conn, A, ONE, "voiced_video", {"voice_wav_sha256": "0" * 64}, "k").quantity == 10  # length unknown: the longest


def test_the_address_of_media_jobs_refuses_before_a_job_exists_and_an_administrator_can_let_go(db, settings, fresh, world, admin_engine):  # noqa: F811
    start(fresh)
    tok = "w" * 43
    with inprocess.build_client(settings, db, {tok: {"actor_id": "m45w-editor", "roles": ["publisher"], "tenant_id": A, "brand_id": ONE, "human": True}}) as c:
        r = c.post("/sandbox/v1/media/jobs", headers={"Authorization": f"Bearer {tok}", "Idempotency-Key": "m45w-job-0001"},
                   json={"job_type": "image_static", "params": {"headline": "Hello"}})
    assert r.status_code == 409 and r.json()["error_code"] == "CREDIT_PRICE_UNKNOWN" and "Other media job" in r.text, r.text
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM media_jobs WHERE tenant_id=:t AND idempotency_key='m45w-job-0001'"), {"t": A}).scalar() == 0
    last = world.price_versions(BOSS)["items"][0]["version"]
    world.add_price(BOSS, price_body(last, charges={**CHARGES, "media_job": M}))
    approve_waiting(db, settings)
    hold(db, wc.Work(wc.job_base("m45w-job-0002"), "media_job", 1), kind="media_job")
    row, _ = mj.MediaJobStore(db).claim(A, ONE, job_type="carousel", idempotency_key="m45w-job-0002", params={}, request_sha="1" * 64, actor_id="x", correlation_id="c")
    desk = wallet.WalletDesk(db, settings)
    with db.scoped(A) as conn:
        hid = str(wallet.wallet_view(conn, A, since=None)["holds"][0]["reservation_id"])
    refused("WORK_GOES_ON", desk.let_go, BOSS, A, hid, {"reason": "it seems forgotten"})
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE media_jobs SET state='CANCELLED', error_code='CANCELLED', finished_at=now() WHERE job_id=:j"), {"j": row["job_id"]})
    desk.let_go(BOSS, A, hid, {"reason": "it ended without a word"})
    assert credits(db) == {"available": 100 * M, "held": 0, "used": 0}


def test_units_come_from_the_order_itself():
    r = lambda **k: NS(**{"idempotency_key": "k", "options": {}, "input_texts": (), "max_output_units": 1, **k})  # noqa: E731
    assert wc.of_request("artwork", r(options={"size": "2048x2048", "n": 3})) == wc.Work("order:k", "picture_large", 3)
    assert wc.of_request("artwork", r(options={"size": "1024x1024"})).unit == "picture"
    assert wc.of_request("artwork", r()).unit == "picture_large"  # not named: the higher price is held
    assert wc.of_request("narration", r(input_texts=("a" * 600, "b" * 401))) == wc.Work("order:k", "voice_text", 2)
    assert wc.of_request("motion", r(max_output_units=8)) == wc.Work("order:k", "clip_second", 8)
    assert prices.WORK_UNITS_AND_EXTRA.keys() >= {"picture", "voice_text", "extra_percent"}

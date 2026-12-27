"""Mission 45 (V4C04, V4TEST04; PROPOSED): pictures and scenes at the second engine, through the gateway with its records. The first
engine is away; a person decided for the other one; what was made stays and is not paid twice. Throwaway database, stand-ins."""

from __future__ import annotations

import pytest

from brain_nexus.connectors.provider_types import ErrorKind, Operation, ProviderError, RateSnapshot
from brain_nexus.media import client_spending as CS
from brain_nexus.media import generation as gen
from brain_nexus.media import provider_accounts as pa
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media.clip_tasks import ClipNeed
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.tests import test_m41_le_benchmark_live_db as live
from brain_nexus.tests.m45_paid import paid_client
from brain_nexus.tests.media_b6_fixtures import mp4_bytes
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, activate, fakes, live_gw, operator, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_db import SEL, _clean, bf, choices, different_files, need, piece  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client, needs_renderer  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_second_engine import CLIP, PICTURE, Edge, adapter

EX = "/sandbox/v1/executions/production"


def price(monkeypatch, model: str, unit: str, each: int) -> None:
    """A person confirmed this model and its price (in this test only)."""
    monkeypatch.setitem(live.MODELS, "elevenlabs", model)
    monkeypatch.setitem(live.RATES, ("elevenlabs", model), RateSnapshot(
        provider_id="elevenlabs", model_id=model, version="t", unit=unit, input_microcredits_per_unit=0,
        output_microcredits_per_unit=each, source="OWNER_VERIFIED"))


def on_plan(gw, plan: str) -> None:
    f = gw.account_facts()
    gw.account_facts = lambda: f.model_copy(update={"elevenlabs": f.elevenlabs.model_copy(update={"plan": plan})})


def test_only_the_missing_picture_is_ordered_at_the_other_engine(db, settings, admin_engine, scope, tmp_path, monkeypatch):  # noqa: F811
    tn, b = scope("second")
    monkeypatch.setitem(live.MODELS, "elevenlabs", PICTURE)
    for prov in ("openai", "elevenlabs"):
        activate(db, settings, tn, prov, go_requests=8)
    edge, adapters, store = Edge(), fakes(), LocalAssetStore(tmp_path)
    different_files(adapters)
    run = adapters["openai"].execute

    def away(r, **k):
        if adapters["openai"].calls:
            adapters["openai"].calls.append(r.idempotency_key)
            raise ProviderError(ErrorKind.CONNECT_TIMEOUT, "no connection")
        return run(r, **k)

    adapters["openai"].execute, adapters["elevenlabs"] = away, adapter(edge)
    needs = (need("art", "hero", purpose="hero", width=1080, height=1920), need("art", "u02", "u02", width=1080, height=1920))
    gw, op, one = live_gw(db, settings, adapters), operator(tn, b), bf()
    first = gen.generate(gw, op, store, piece(gw, op, b, needs, one), brief_id=one, choices=choices(b))
    assert [i.status for i in first.items] == ["READY", "FAILED"] and edge.seen == []
    asked = len(adapters["openai"].calls)
    # a person decided for the other engine; without a confirmed price and on a small plan nothing is sent
    other, two = SEL.model_copy(update={"pictures": "elevenlabs_image"}), bf()
    no = piece(gw, op, b, needs, two, sel=other)
    assert {"COST_UNKNOWN", "PLAN_WITHOUT_PICTURES"} <= {p["code"] for p in no.check["problems"] if p["provider_id"] == "elevenlabs"}
    with pytest.raises(gen.GenerationRefused):
        gen.generate(gw, op, store, no, brief_id=two, choices=choices(b))
    assert edge.seen == []
    price(monkeypatch, PICTURE, "image", 30_000)
    gw = live_gw(db, settings, adapters)
    assert "PLAN_WITHOUT_PICTURES" in piece(gw, op, b, needs, two, sel=other).check["codes"]
    on_plan(gw, "pro")
    pl = piece(gw, op, b, needs, two, sel=other)
    assert pl.check["ok"], pl.check["problems"]
    got = gen.generate(gw, op, store, pl, brief_id=two, choices=choices(b), execution_id="run-second")
    assert got.status == "COMPLETE", [(i.need_id, i.status, i.reason) for i in got.items]
    assert [(i.provider_id, i.replayed) for i in got.items] == [("openai", True), ("elevenlabs", False)]  # what was made stays
    assert len(edge.orders) == 1 and "Point" not in edge.orders[0]["prompt"] and "u02" in edge.orders[0]["prompt"]
    assert len(adapters["openai"].calls) == asked  # the engine that is away is not asked again
    linked = {x["need_id"]: x for x in gen.links(db, tn, b, execution_id="run-second")}
    assert (linked["art:u02"]["provider_id"], linked["art:u02"]["route"]["engine"]) == ("elevenlabs", "elevenlabs_image")
    assert (linked["art:hero"]["provider_id"], linked["art:hero"]["route"]["engine"]) == ("openai", "openai_image")
    assert all(x["asset_sha256"] for x in linked.values())
    paid = rows(admin_engine, "SELECT provider_id, state, cost_microcredits, synthetic FROM provider_requests WHERE tenant_id=:t"
                              " AND provider_id='elevenlabs'", t=tn)
    assert paid == [("elevenlabs", "SUCCEEDED", 30_000, False)]
    again = gen.generate(gw, op, store, piece(gw, op, b, needs, two, sel=other), brief_id=two, choices=choices(b))
    assert again.status == "COMPLETE" and all(i.replayed for i in again.items) and len(edge.orders) == 1


def test_a_scene_by_the_other_engine_is_bought_once_with_its_real_seconds(db, settings, admin_engine, scope, tmp_path, monkeypatch):  # noqa: F811
    tn, b = scope("scene")
    price(monkeypatch, CLIP, "second", 2_000)
    activate(db, settings, tn, "elevenlabs", go_requests=8)
    edge, adapters, store, brief = Edge(file=mp4_bytes(360, 640, 6000)), fakes(), LocalAssetStore(tmp_path), bf()
    adapters["elevenlabs"] = adapter(edge)
    gw, op = live_gw(db, settings, adapters), operator(tn, b)
    on_plan(gw, "pro")
    sel = SEL.model_copy(update={"broll": "elevenlabs_clip"})
    needs = (ClipNeed(need_id="roll:desk", role="b_roll", text="A quiet desk at sunrise", seconds=6),)
    pl = piece(gw, op, b, needs, brief, sel=sel)
    assert pl.check["ok"], pl.check["problems"]
    assert list(pl.estimates.values()) == [14_000]  # six seconds and one to spare, not the minute HeyGen counts in
    res = gen.generate(gw, op, store, pl, brief_id=brief, choices=choices(b), execution_id="run-scene")
    assert res.status == "COMPLETE", [(i.need_id, i.status, i.reason) for i in res.items]
    (x,) = gen.links(db, tn, b, execution_id="run-scene")
    assert (x["provider_id"], x["route"]["engine"], bool(x["asset_sha256"])) == ("elevenlabs", "elevenlabs_clip", True)
    cost = rows(admin_engine, "SELECT cost_microcredits FROM provider_requests WHERE tenant_id=:t", t=tn)
    assert cost in ([(12_000,)], [(14_000,)])
    assert gen.generate(gw, op, store, piece(gw, op, b, needs, brief, sel=sel), brief_id=brief, choices=choices(b)).items[0].replayed
    assert len(edge.orders) == 1
    # HeyGen again: the finished scene of this piece is not bought a second time there
    back = piece(gw, op, b, needs, bf(), sel=SEL.model_copy(update={"broll": "video_1"}))
    assert [p.provider_id for p in back.prepared.values()] == ["elevenlabs"]


def test_an_order_without_a_clear_end_stops_the_piece_and_is_never_sent_again(db, settings, admin_engine, scope, tmp_path, monkeypatch):  # noqa: F811
    tn, b = scope("unclear")
    price(monkeypatch, PICTURE, "image", 30_000)
    activate(db, settings, tn, "elevenlabs", go_requests=8)
    edge, adapters, brief = Edge(end={"content_url": "https://example.org/x"}), fakes(), bf()
    adapters["elevenlabs"] = adapter(edge)
    gw, op = live_gw(db, settings, adapters), operator(tn, b)
    on_plan(gw, "pro")
    sel, needs = SEL.model_copy(update={"pictures": "elevenlabs_image"}), (need("art", "hero", purpose="hero", width=1080, height=1920),)
    for _ in range(2):
        pl = piece(gw, op, b, needs, brief, sel=sel)
        if pl.check["ok"]:
            assert gen.generate(gw, op, LocalAssetStore(tmp_path), pl, brief_id=brief, choices=choices(b)).status == "INCOMPLETE"
    assert len(edge.orders) == 1
    ((state, charge),) = rows(admin_engine, "SELECT state, charge_status FROM provider_requests WHERE tenant_id=:t", t=tn)
    assert state != "SUCCEEDED" and charge != "NONE"  # the file is not usable, the money is not called free


@needs_renderer
def test_a_person_decides_and_every_check_is_read(client, monkeypatch, db, settings):  # noqa: F811
    x = paid_client(client, monkeypatch, db, settings, "pics")
    for p in ("openai", "elevenlabs", "heygen"):
        x.allow(p, 5_000_000)

    def away(provider, request, _n):
        if provider == "openai" and request.operation is Operation.IMAGE:
            raise ProviderError(ErrorKind.CONNECT_TIMEOUT, "no connection")

    x.fake.rule = away
    rid = x.pay(x.piece("D09"))["run_id"]
    x.work(rid)
    x.fake.rule = None
    h = x.call("maker", "GET", f"{EX}/{rid}/graph")["provider_hold"]
    assert h["provider_id"] == "text and picture service" and [o["label"] for o in h["others"]] and "elevenlabs" not in str(h["others"]).lower()
    (ref,) = [o["engine"] for o in h["others"]]  # the client chooses by an id that names no service
    assert "picture" in {p["part"] for p in h["held"]} and {k["part"] for k in h["kept"]} == {"script"}

    def choose(status, engine=ref):
        return x.call("maker", "POST", f"{EX}/{rid}/provider-choice", {"choice": "other_engine", "engine": engine}, status)

    assert "not opened this engine" in choose(409)["message"]  # as shipped
    choose(422, "elevenlabs_clip")
    real = pp.resolve_safe

    def opened(*a, **kw):
        sel, why = real(*a, **kw)
        asked = getattr(kw.get("steps"), "pictures", None)
        return (sel.model_copy(update={"pictures": asked}) if asked else sel), why

    monkeypatch.setattr(pp, "resolve_safe", opened)
    checks = {c["check"]: c["ok"] for c in choose(409)["details"]["checks"]}
    assert checks == {"engine": True, "right": True, "account": False, "price": False, "money": True}
    monkeypatch.setattr(CS.ClientSpending, "_drawn", staticmethod(lambda _gw, _engine, seconds=0: 30_000))
    assert {c["check"] for c in choose(409)["details"]["checks"] if not c["ok"]} == {"account"}
    monkeypatch.setattr(pa, "too_small_for_pictures", lambda _facts: None)
    ok = choose(200)
    assert ok["decision"]["engine"] == ref and ok["piece"]["studio"]["preferences"]["pictures"] == "elevenlabs_image"
    offer = {p["provider_id"]: p["max_microcredits"] for p in x.offer({k: v for k, v in ok["piece"].items() if v is not None})["by_provider"]}
    before = {p["provider_id"]: p["max_microcredits"] for p in x.offer(x.piece("D09"))["by_provider"]}
    assert offer["openai"] < before["openai"] and offer["elevenlabs"] > before["elevenlabs"]  # the money moves with the pictures

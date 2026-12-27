"""Mission 45 (V4C04, V4TEST04; PROPOSED): pictures and scenes at the second engine, through the gateway with its records. The first
engine is away; a person decided for the other one; what was made stays and is not paid twice. Throwaway database, stand-ins."""

from __future__ import annotations

import io
import json

import pytest

from brain_nexus.connectors.provider_types import ErrorKind, Operation, ProviderError, RateSnapshot
from brain_nexus.core.service_names import engine_of
from brain_nexus.media import client_spending as CS
from brain_nexus.media import generation as gen
from brain_nexus.media import provider_accounts as pa
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media.clip_tasks import ClipNeed
from brain_nexus.media.creative import stamp
from brain_nexus.media.provider_routing import ENGINES
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.tests import test_m41_le_benchmark_live_db as live
from brain_nexus.tests.m45_paid import paid_client
from brain_nexus.tests.media_b6_fixtures import mp4_bytes
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, activate, fakes, live_gw, operator, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_db import SEL, _clean, bf, choices, different_files, need, piece  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client, needs_renderer, real_media, stage  # noqa: F401 - fixture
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


# ---- the whole way (T23): OpenAI stays away, and the piece is finished without it ---------------------------------------------
def opened_by_people(x) -> None:
    """The three decisions of a person, written where a real installation has them: a model with its confirmed price and the most one
    picture may cost, an account on the plan that includes pictures, and both second engines opened to the client."""
    d = x.fake.dir
    cfg = json.loads((d / "providers.json").read_text(encoding="utf-8"))
    ok = {"source": "OWNER_VERIFIED"}
    cfg["purpose_routes"].append({"purpose": "image_generation", "provider_id": "elevenlabs", "operation": "image", "model_id": PICTURE,
                                  "verified_at": "2026-12-27", **ok})
    cfg["rates"].append({"provider_id": "elevenlabs", "model_id": PICTURE, "version": "t", "unit": "image",
                         "input_microcredits_per_unit": 0, "output_microcredits_per_unit": 30_000, **ok})
    cfg["image_cost_ceilings"] += [{"provider_id": "elevenlabs", "model_id": PICTURE, "size": s, "quality": q,
                                    "max_microcredits_per_image": 30_000, **ok}
                                   for s in ("1024x1024", "1024x1536", "1536x1024") for q in ("low", "medium", "high")]
    (d / "providers.json").write_text(json.dumps(cfg), encoding="utf-8")
    f = pa.load(d / "accounts.json")
    pa.save(f.model_copy(update={"elevenlabs": f.elevenlabs.model_copy(update={"plan": "pro"})}), d / "accounts.json")
    (d / "pipelines.json").write_text(json.dumps({"default": {"client_may": {
        "script": ["openai_text", "own_script"], "pictures": ["openai_image", "elevenlabs_image"]}}}), encoding="utf-8")


@needs_renderer
def test_a_piece_is_finished_while_the_first_provider_stays_away(client, desk, monkeypatch, db, settings, admin_engine):  # noqa: F811
    x = paid_client(client, monkeypatch, db, settings, "whole")
    x.fake.dir = desk.dir

    def away(provider, _request, _n):
        if provider == "openai":
            raise ProviderError(ErrorKind.CONNECT_TIMEOUT, "no connection")

    x.fake.rule = away
    for p in ("openai", "elevenlabs"):
        x.allow(p, 5_000_000)
    hold = lambda rid: x.call("maker", "GET", f"{EX}/{rid}/graph")["provider_hold"]  # noqa: E731
    first = x.pay(x.piece("D14"))["run_id"]
    x.work(first)
    h = hold(first)
    assert (h["provider_id"], [o["engine"] for o in h["others"]], h["kept"]) == ("text and picture service", ["own_script"], [])
    assert {p["part"] for p in h["held"]} == {"script"}

    def choose(rid, engine, status=200, k="maker"):
        return x.call(k, "POST", f"{EX}/{rid}/provider-choice", {"choice": "other_engine", "engine": engine}, status)

    # as shipped nobody may take it, and a reader never decides
    assert "not opened this engine" in choose(first, "own_script", 409)["message"]
    choose(first, "own_script", 403, "reader")
    opened_by_people(x)
    for p in ("openai", "elevenlabs"):  # other prices: the client's money is allowed again
        x.allow(p, 5_000_000)
    got = choose(first, "own_script")
    assert [(c["check"], c["ok"]) for c in got["decision"]["checks"]] == [("engine", True), ("words", True), ("price", True)]
    body = lambda d: {k: v for k, v in d["piece"].items() if v is not None}  # noqa: E731
    asked = len(x.fake.seen)
    second = x.pay(body(got))["run_id"]
    x.work(second)
    assert all(r.operation is Operation.IMAGE for _p, r in x.fake.seen[asked:]), "the model was asked for words again"
    # the words are there; now the pictures of the same provider are missing
    h = hold(second)
    (other,) = [o["engine"] for o in h["others"]]  # a client reads and sends an id that names no service
    assert other.startswith("engine_") and engine_of(other, [e.key for e in ENGINES]) == "elevenlabs_image" and {k["part"] for k in h["kept"]} == {"script"}
    got = choose(second, other)
    assert len(got["decision"]["checks"]) == 5 and all(c["ok"] for c in got["decision"]["checks"])
    assert {k: v for k, v in got["piece"]["studio"]["preferences"].items() if v} == {"script": "own_script", "pictures": "elevenlabs_image"}
    offer = x.offer(body(got))
    assert [p["provider_id"] for p in offer["by_provider"]] == ["elevenlabs"] and offer["max_microcredits"] == 30_000
    asked = len(x.fake.seen)
    third = x.pay(body(got))["run_id"]
    x.work(third)
    done = x.get_run(third)
    # finished, by the second engines only, and it waits for a person like every other piece
    assert done["run_status"] == "AWAITING_APPROVAL" and done["published"] is False, [
        (s["index"], s["status"], s["reason"]) for s in done["stages"] if s["status"] not in ("PASS", "PENDING", "NOT_APPLICABLE")]
    assert [p for p, _r in x.fake.seen[asked:]] == ["elevenlabs"]
    words = stage(done, 6)["provenance"]
    assert (words["kind"], words["provider_id"], words["ai_generated"], words["written_for_run"]) == ("local", "local", False, second)
    (item,) = real_media(done)["items"]
    assert (item["provider_id"], item["status"]) == ("elevenlabs", "READY")
    # its own check found nothing but what a person decides for every picture a provider made: the rights. The file was measured, its claims were matched, and the passport reads it like any other piece
    s14 = stage(done, 14)
    assert (s14["status"], {h.split(":")[0] for h in s14["evidence"]["design"]["holds"]}) == ("HELD", {"R-MANIFEST", "R-ARTWORK"}), s14["reason"]
    assert all(f["sha256_verified"] for f in s14["evidence"]["bundles"][0]["files"])
    assert {n: stage(done, n)["reason"] for n in (8, 9, 10, 15) if stage(done, n)["status"] != "PASS"} == {}
    piece = x.call("maker", "GET", f"/sandbox/v1/content/items/pr-{third}")
    assert piece["asset_count"] >= 1
    # paid from the right pot and once; the picture says itself what it is
    paid = rows(admin_engine, "SELECT provider_id, state, cost_microcredits FROM provider_requests WHERE tenant_id=:t AND state='SUCCEEDED'", t=x.tn)
    assert paid == [("elevenlabs", "SUCCEEDED", 30_000)]
    made = next(v for k, v in x.fake.files.items() if "storage.googleapis.com" in k)
    from PIL import Image

    im = Image.open(io.BytesIO(made)).convert("RGB")
    top = Image.open(io.BytesIO(stamp.strip(*im.size))).convert("RGB")
    assert im.crop((0, 0, *top.size)).tobytes() == top.tobytes()
    # OpenAI answers again: the next piece uses it (another subject: this one is taken while its piece waits), nothing is carried over
    x.fake.rule = None
    asked = len(x.fake.seen)
    fresh = x.pay(x.piece("D02"))["run_id"]
    x.work(fresh)
    then = x.get_run(fresh)
    assert [p for p, _r in x.fake.seen[asked:]] == ["openai", "openai"], [
        (s["key"], s["status"], s["reason"]) for s in then["stages"] if s["status"] not in ("PASS", "PENDING", "NOT_APPLICABLE")]
    assert stage(then, 6)["provenance"]["kind"] == "real"

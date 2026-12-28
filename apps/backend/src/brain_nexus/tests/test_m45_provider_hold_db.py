"""Mission 45 (T23): ElevenLabs does not answer while a client's real piece is made. The page says so, a person waits or chooses
another approved engine, and the next try pays only for what is missing. Throwaway database, stand-in providers, no spend."""

from __future__ import annotations

import uuid

import pytest

from brain_nexus.agents.central_brain import production_design as pd
from brain_nexus.connectors.provider_types import ErrorKind, Operation, ProviderError
from brain_nexus.media import client_spending as CS
from brain_nexus.media import provider_hold as ph
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media import studio_library as sl
from brain_nexus.media.studio_choice import Studio
from brain_nexus.tests.m45_paid import paid_client
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    AVATAR, PVOICE, _no_network, fakes, inputs, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client, needs_renderer  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture

EX = "/sandbox/v1/executions/production"


def away(provider, request, _n):
    if provider == "elevenlabs":
        raise ProviderError(ErrorKind.CONNECT_TIMEOUT, "no connection")


def stopped(client, monkeypatch, db, settings, rule):  # noqa: F811
    x = paid_client(client, monkeypatch, db, settings, "hold")
    for p in ("openai", "elevenlabs", "heygen"):
        x.allow(p, 5_000_000)
    x.fake.rule = rule
    x.body = x.piece("D09")
    x.rid = x.pay(x.body)["run_id"]
    x.work(x.rid)
    x.fake.rule = None
    x.graph = lambda k="maker", status=200: x.call(k, "GET", f"{EX}/{x.rid}/graph", status=status)
    x.choose = lambda body, k="maker", status=200, rid=None: x.call(k, "POST", f"{EX}/{rid or x.rid}/provider-choice", body, status)
    return x


@pytest.fixture
def held(client, monkeypatch, db, settings):  # noqa: F811
    """A client whose real short stopped because ElevenLabs was away."""
    return stopped(client, monkeypatch, db, settings, away)


def stop(*_a, **_kw):  # everything is ordered; drawing the film is another test's subject
    raise pd.Declined("TEST_ENDS_HERE", "enough")


@needs_renderer
def test_the_next_try_speaks_with_the_choice_of_the_stopped_run_and_buys_no_voice_twice(client, monkeypatch, db, settings, admin_engine):  # noqa: F811
    """The pace of the brand is changed between the two tries. The voices that are kept have the old one: they stay in the piece, so
    the rest is ordered in the same way and nothing is paid for a second time."""
    said: list[str] = []

    def after_the_first(provider, request, n):
        if provider == "elevenlabs":
            if said and request.idempotency_key not in said:
                away(provider, request, n)
            said.append(request.idempotency_key)

    x = stopped(client, monkeypatch, db, settings, after_the_first)
    assert len(set(said)) == 1 and {"part": "voice", "count": 1} in x.graph()["provider_hold"]["kept"]
    first = Studio(db, settings).of_run(x.tn, x.b, x.rid)
    d = x.choose({"choice": "wait"})
    merge = pp.merge
    monkeypatch.setattr(pp, "merge", lambda *a, **kw: merge(*a, **kw).model_copy(update={"pace": "slower"}))
    call, seen = pd._call, len(x.fake.seen)
    monkeypatch.setattr(pd, "_call", lambda ctx, path, *a, **kw: stop() if path.endswith("/productions") else call(ctx, path, *a, **kw))
    again = x.pay({k: v for k, v in d["piece"].items() if v is not None})
    x.work(again["run_id"])
    new = [r.idempotency_key for p, r in x.fake.seen[seen:] if p == "elevenlabs"]
    paid = rows(admin_engine, "SELECT count(*) FROM provider_requests WHERE tenant_id=:t AND provider_id='elevenlabs' AND state='SUCCEEDED'", t=x.tn)
    used = rows(admin_engine, "SELECT count(*) FROM provider_request_links WHERE tenant_id=:t AND execution_id=:e AND role='narration' AND"
                              " asset_sha256 IS NOT NULL", t=x.tn, e=again["run_id"])
    assert new and said[0] not in new and paid == used == [(len(new) + 1,)]  # each voice of the piece once
    assert d["piece"]["studio"]["selection_id"] == first["selection_id"]
    with db.scoped(x.tn, x.b) as conn:  # the next version of the piece takes the same way
        row = x.svc.brain.store.get(x.tn, x.b, x.rid)
        assert ph.other_choices(conn, row)["studio"]["selection_id"] == first["selection_id"]
        assert "selection_id" not in ph.piece(row, "heygen", "narration", first["selection_id"])["studio"]  # another voice
        assert ph.piece(row, "elevenlabs_image", "artwork", first["selection_id"])["studio"]["selection_id"] == first["selection_id"]


@needs_renderer
def test_wait_then_the_next_try_orders_only_what_is_missing(held, monkeypatch, admin_engine):
    x = held
    h = x.graph()["provider_hold"]
    assert (h["provider_id"], h["may_decide"], h["decision"], h["piece"]) == ("voice service", True, None, None)  # said in words to a client
    assert {p["part"] for p in h["held"] if p["because"] == "unavailable"} == {"voice"} and {k["part"] for k in h["kept"]} >= {"script"}
    piece = x.call("maker", "GET", f"/sandbox/v1/content/items/pr-{x.rid}")
    assert piece["asset_count"] == 0 and piece["synthetic"] is False  # D-65: no file is no test fixture
    assert x.see()["budgets"][0]["held_microcredits"] == 0  # the money set aside for the run is free again
    # who may decide, and what is no choice
    assert not x.graph("reader")["provider_hold"]["may_decide"]
    x.choose({"choice": "wait"}, "reader", 403)
    x.choose({"choice": "wait"}, rid=str(uuid.uuid4()), status=404)
    x.choose({"choice": "other_engine", "engine": "avatar_6"}, status=422)
    d = x.choose({"choice": "wait"})
    assert (d["decision"]["choice"], d["decision"]["by"]) == ("wait", f"maker-{x.tn}")
    seen = [r.idempotency_key for _p, r in x.fake.seen]
    paid = {r.idempotency_key for p, r in x.fake.seen if p == "openai"}

    call = pd._call
    monkeypatch.setattr(pd, "_call", lambda ctx, path, *a, **kw: stop() if path.endswith("/productions") else call(ctx, path, *a, **kw))
    again = x.pay({k: v for k, v in d["piece"].items() if v is not None})
    x.work(again["run_id"])
    new = [(p, r) for p, r in x.fake.seen[len(seen):]]
    assert not [r for _p, r in new if r.operation in (Operation.STRUCTURED, Operation.TEXT)], "the script was bought again"
    assert not paid & {r.idempotency_key for _p, r in new}
    voices = [r for p, r in new if p == "elevenlabs"]
    assert voices and not {r.idempotency_key for r in voices} & set(seen)  # the failed order is asked for in a new name
    states = rows(admin_engine, "SELECT DISTINCT state FROM provider_requests WHERE tenant_id=:t AND idempotency_key = ANY(:k)",
                  t=x.tn, k=[r.idempotency_key for r in voices])
    assert states == [("SUCCEEDED",)] and x.graph()["provider_hold"]["answered_since"]


@needs_renderer
def test_another_engine_only_when_every_check_holds(held, monkeypatch, db, admin_engine):
    x = held
    use = {"choice": "other_engine", "engine": "heygen"}
    no = x.choose(use, status=409)
    assert no["error_code"] == "ENGINE_NOT_APPROVED" and "not opened this engine" in no["message"]
    assert x.graph()["provider_hold"]["decision"] is None  # a refusal is recorded, but is no decision
    real = pp.resolve_safe

    def opened(*a, **kw):
        sel, why = real(*a, **kw)
        return (sel.model_copy(update={"narration": "heygen"}) if kw.get("steps") and kw["steps"].narration == "heygen" else sel), why

    monkeypatch.setattr(pp, "resolve_safe", opened)
    propose = CS.ClientSpending._people
    monkeypatch.setattr(CS.ClientSpending, "_people", lambda self, gw, p, body, fmt: (
        self._heygen_voice(p, body.brand_id, "en"), "heygen") if body.studio and body.studio.preferences else propose(self, gw, p, body, fmt))
    monkeypatch.setattr(sl, "in_force", lambda *_a: ({}, {}))
    checks = {c["check"]: c["ok"] for c in x.choose(use, status=409)["details"]["checks"]}
    assert checks == {"engine": True, "right": False, "account": True, "price": False, "money": True}
    monkeypatch.setattr(sl, "in_force", lambda *_a: (inputs(x.b).avatar_consents, {}))
    monkeypatch.setattr(CS.ClientSpending, "_spoken", staticmethod(lambda _gw, n: 80 * n))
    ok = x.choose(use)
    # the client reads an id that names no service; the choice kept with the piece is the engine itself (next line)
    assert ok["decision"]["engine"] in [o["engine"] for o in ok["others"]] and "heygen" not in ok["decision"]["engine"] and all(c["ok"] for c in ok["decision"]["checks"]) and len(ok["decision"]["checks"]) == 5
    assert ok["piece"]["studio"]["preferences"]["narration"] == "heygen"
    assert "elevenlabs" not in {p["provider_id"] for p in x.offer({k: v for k, v in ok["piece"].items() if v is not None})["by_provider"]}
    # the next version of the piece follows the decision; no second piece appears
    look = x.call("maker", "POST", f"/sandbox/v1/content/items/pr-{x.rid}/regenerate/offer", {"expected_version": 1})
    assert "elevenlabs" not in {p["provider_id"] for p in look["by_provider"]}
    kinds = [r[0] for r in rows(admin_engine, "SELECT event->'envelope'->>'event_type' FROM audit_log WHERE tenant_id=:t", t=x.tn)]
    assert kinds.count("brain.execution.provider_choice_refused") == 2 and kinds.count("brain.execution.provider_choice") == 1

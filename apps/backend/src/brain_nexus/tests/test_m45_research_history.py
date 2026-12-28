"""Mission 45: approved figures and signals of earlier research count in the next calculation (abilities C001 to C006)."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import research_history as rh
from brain_nexus.agents.central_brain.contracts import ContextItem, ContextStatus, Trust
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests import test_cb_research_skills as R
from brain_nexus.tests import test_research_api as A
from brain_nexus.tests.test_cb_b6c_research import fmt

client = A.client


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def run_of(reg, req, monkeypatch=None, known=None) -> dict:
    """One whole run; ``known`` is what the context found in approved runs."""
    if known:
        ctx = R._ctx

        def with_known(*a, **kw):
            c = ctx(*a, **kw)
            return c.model_copy(update={"items": (*c.items, ContextItem(key="research_history", status=ContextStatus.AVAILABLE, value=known, source="db", trust=Trust.SYSTEM))})
        monkeypatch.setattr(R, "_ctx", with_known)
    try:
        return R._chain(reg, req)[1]
    finally:
        if known:
            monkeypatch.setattr(R, "_ctx", ctx)


def stored(prior: dict, eid: str = "run-1") -> dict:
    return {"execution_id": eid, "result": {"sources": prior["s1"]["rows"], "records": prior["s4"]["records"], "evidence_registry": prior["s5"]}}


def test_a_baseline_grows_with_what_was_approved_before(reg, monkeypatch):
    first = run_of(reg, R._req(records=[R.rec("a", 0, value=10.0), R.rec("b", 1, value=20.0)]))
    assert first["s6"]["baselines"][0]["status"] == "INSUFFICIENT_HISTORY"
    known = rh.records_of([stored(first)])
    second = run_of(reg, R._req(records=[R.rec("c", 2, value=30.0)]), monkeypatch, known)["s6"]
    base = second["baselines"][0]
    assert (base["periods"], base["status"], base["median"]) == (3, "BASELINE", 20.0)
    assert any(s.startswith("2 approved figure(s) of earlier runs") for s in second["statements"])


def test_a_new_figure_replaces_the_old_one_of_the_same_period_and_another_time_window_stays_out(reg, monkeypatch):
    known = rh.records_of([stored(run_of(reg, R._req(records=[R.rec("a", 0, value=10.0), R.rec("b", 1, value=20.0)])))])
    base = run_of(reg, R._req(records=[R.rec("a2", 0, value=12.0)]), monkeypatch, known)["s6"]["baselines"][0]
    assert base["periods"] == 2  # January was corrected, not counted twice
    outside = [{**known[0], "period_start_at": "2019-01-01T00:00:00.000Z", "period_end_at": "2019-02-01T00:00:00.000Z"}]
    assert run_of(reg, R._req(records=[R.rec("c", 2)]), monkeypatch, outside)["s6"]["baselines"][0]["periods"] == 1


def test_regions_and_lengths_are_never_put_into_one_figure(reg):
    jan = {"period_start_at": "2025-01-06T00:00:00.000Z", "period_end_at": "2025-01-07T00:00:00.000Z"}
    recs = [R.rec("a", 0, value=300.0), R.rec("b", 1, value=310.0), R.rec("c", 2, value=320.0),
            R.rec("d", 0, value=10.0, **jan),  # one day beside whole months
            R.rec("e", 0, value=30.0, region="Pune"), R.rec("f", 0, value=30.0, region="pune ")]
    out = run_of(reg, R._req(records=recs))
    base = {(b["covers"], b["region"]): (b["periods"], b["median"]) for b in out["s6"]["baselines"]}
    assert base == {("month", None): (3, 310.0), ("day", None): (1, None), ("month", "Pune"): (2, None)}
    assert out["s4"]["conflicts"] == 0  # January of the brand and January of Pune do not contradict each other
    got = {(s["covers"], s["region"]): len(s["points"]) for s in rh.series(rh.records_of([stored(out)]))}
    assert got == {("month", None): 3, ("day", None): 1, ("month", "Pune"): 1}  # the same place written twice is one place
    two = run_of(reg, R._req(records=[R.rec("a", 0, value=1.0, region="Pune"), R.rec("b", 0, value=2.0, region="PUNE")]))
    assert two["s4"]["conflicts"] == 2
    assert [rh.covers("2025-01-01T00:00:00.000Z", f"2025-{e}T00:00:00.000Z") for e in ("01-02", "01-08", "02-01", "04-01")] == ["day", "week", "month", "90 days"]


def test_the_monthly_direction_is_seen_across_two_runs(reg, monkeypatch):
    known = rh.records_of([stored(run_of(reg, R._req(records=[R.rec("a", 0, value=10.0)])))])
    said = " ".join(run_of(reg, fmt(R._req(records=[R.rec("b", 1, value=30.0)]), "monthly_theme_synthesis"), monkeypatch, known)["s6"]["statements"])
    assert "UP (+20.0)" in said and "not a forecast" in said


def test_only_usable_entries_count_and_the_newest_run_wins():
    x = {"record_id": "r", "source_id": "s", "kind": "demand", "metric": "m", "unit": "index", "period_start_at": "a", "period_end_at": "b", "synthetic": False, "value": 1.0, "usable": True}
    run = lambda eid, recs, **reg: {"execution_id": eid, "result": {  # noqa: E731
        "sources": [{"source_id": "s", "synthetic": False, "ai_use": "allowed"}], "records": recs, "evidence_registry": reg}}
    got = rh.records_of([run("new", [{**x, "value": 2.0}], searchable_after_approval=["r"]), run("old", [x], searchable_after_approval=["r"])])
    assert [(g["value"], g["run_id"]) for g in got] == [(2.0, "new")]
    assert rh.records_of([run("a", [x], reporting_only=["r"])]) == []  # reporting only never becomes a basis
    assert rh.records_of([run("a", [{**x, "usable": False}], searchable_after_approval=["r"])]) == [] and rh.records_of([{"execution_id": "e", "result": None}]) == []


def test_a_figure_counts_only_from_a_place_ai_may_read_today():
    x = {"record_id": "r", "source_id": "town-paper", "kind": "demand", "metric": "m", "unit": "index", "period_start_at": "a", "period_end_at": "b", "synthetic": False,
         "value": 1.0, "usable": True}
    run = lambda said, **kw: {"execution_id": "e", "result": {"sources": [{"source_id": "town-paper", **said}], "records": [x],  # noqa: E731
                                                                "evidence_registry": {"searchable_after_approval": ["r"]}}, **kw}
    allowed = run({"ai_use": "allowed"})
    for held, why in ((run({}), "unknown"), (run({"ai_use": "refused"}), "refused"), (run({"ai_use": "allowed"}, refused_today={"town-paper"}), "refused")):
        assert rh.records_of([held]) == [] and rh.not_read([held], [], "2026-12-27") == [{"source_id": "town-paper", "ai_use": why}]
    assert len(rh.records_of([allowed])) == 1 and rh.not_read([allowed], [], "2026-12-27") == []
    assert rh.not_read([allowed, run({})], [], "2026-12-27") == []  # it was entered again with the answer
    assert rh.place_key("Town Paper!") == "town-paper" and rh.no_ai(allowed, []) == "unknown"


def test_a_subject_is_established_when_another_source_saw_it_in_an_approved_run(reg, monkeypatch):
    req = fmt(R._req("W03", signals=[R.sig("n1")]), "emerging_signals")
    now = run_of(reg, req)["s1"]["candidates"][0]
    assert any(r.startswith("EMERGING") for r in now["reasons"])
    other = {"topic": now["topic"], "source_id": "another-source", "observed_at": now["observed_at"], "expires_at": now["expires_at"], "synthetic": False}
    say = lambda e: run_of(reg, req, monkeypatch, [e])["s1"]["candidates"][0]["reasons"][-1]  # noqa: E731
    assert say(other).startswith("ESTABLISHED: 2") and "earlier approved runs" in say(other)
    assert say({**other, "expires_at": "2020-01-01T00:00:00.000Z"}).startswith("EMERGING")
    assert say({**other, "source_id": now["source_id"]}).startswith("EMERGING")  # the same source twice is one source
    assert say({**other, "synthetic": True}).startswith("EMERGING")  # practice never supports a real signal


# ---- the pages' data, on a database ---------------------------------------------------------------------------------------
def hist(c, headers=A.H):
    return c.get(f"{A.RES}/history", headers=headers)


def test_nothing_counts_before_a_second_person_approves_and_never_for_another_brand(client):
    month = lambda n, v: A.rec(f"hist-{n}", n, sid="z-hist", value=v)  # noqa: E731
    r = A._backfill(client, sources=[A.src("z-hist")], records=[month(0, 10.0), month(1, 20.0)])
    assert r.status_code == 202, r.text
    mine = lambda: [s for s in hist(client).json()["series"] if s["source_id"] == "z-hist"]  # noqa: E731
    assert mine() == []
    ok = A._decide(client, r.json()["approval_id"], A.H_APP)
    assert ok.status_code == 200, ok.text
    assert [p["value"] for p in mine()[0]["points"]] == [10.0, 20.0] and mine()[0]["practice"] is False
    nxt = A._backfill(client, sources=[A.src("z-hist")], records=[month(2, 30.0)]).json()
    base = next(b for b in nxt["report"]["baselines"] if b["source_id"] == "z-hist")
    assert base["periods"] == 3 and base["median"] == 20.0
    assert hist(client, A.H_CL).status_code == 403
    assert all(s["source_id"] != "z-hist" for s in hist(client, A.H1).json()["series"])
    assert client.get(f"{A.RES}/history", headers=A.H_OT, params={"brand_id": A.B}).status_code == 404

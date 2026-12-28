"""Mission 45: what the plain form of the research page sends (apps/frontend/src/lib/research-entry.ts) is accepted as the client's own
export, a missing figure stays missing, and an observation counts only when two places say so."""

from __future__ import annotations

from brain_nexus.tests import test_research_api as A

client = A.client

SEEN = "2026-12-10T00:00:00.000Z"


def place(name: str, proof: str, category: str = "manual_research") -> dict:
    return {"source_id": name, "category": category, "connector_id": "manual_import", "method": "manual_upload", "authorization": "owner_export", "authorization_ref": proof, "ai_use": "allowed"}


def figure(mark: str, start: str, end: str, value: float | None, kind: str = "demand") -> dict:
    return {"record_id": f"fig-{mark}", "source_id": "shop-till", "kind": kind, "metric": "bookings", "value": value, "unit": "count", "period_start_at": start, "period_end_at": end,
            "observed_at": "2026-12-20T09:00:00.000Z", "basis": "period_native", "evidence_ref": "bookings.csv", "synthetic": False,
            "missing_reason": None if value is not None else "No figure in the export for this period"}


def test_pasted_figures_are_the_clients_own_and_a_missing_one_is_never_nought(client):
    a, b, e = (f"2026-11-{d}T00:00:00.000Z" for d in ("02", "09", "16"))
    for kind, category, own in (("demand", "search_demand", (None, None)), ("content", "platform_history", (a, e))):
        r = client.post(f"{A.RES}/backfills", headers={**A.H, "Idempotency-Key": f"entry-{kind}-1"}, json={
            "brand_id": A.B, "trigger": "missing_coverage", "demand_window_start_at": a, "demand_window_end_at": e, "content_window_start_at": own[0], "content_window_end_at": own[1],
            "sources": [place("shop-till", "bookings.csv", category)], "records": [figure(f"{kind}-1", a, b, 118.0, kind), figure(f"{kind}-2", b, e, None, kind)], "note": None})
        assert r.status_code == 202 and r.json()["approval_id"], r.text
        got = {x["record_id"]: x for x in r.json()["report"]["records"]}
        assert (got[f"fig-{kind}-1"]["status"], got[f"fig-{kind}-1"]["value"], got[f"fig-{kind}-1"]["synthetic"]) == ("VALID", 118.0, False)
        assert (got[f"fig-{kind}-2"]["status"], got[f"fig-{kind}-2"]["value"]) == ("MISSING", None)


def test_figures_nobody_allowed_for_ai_are_not_taken(client):
    a, b = "2026-11-02T00:00:00.000Z", "2026-11-09T00:00:00.000Z"
    for n, answer in enumerate(({}, {"ai_use": "unknown"}, {"ai_use": "refused"})):
        source = {**{k: v for k, v in place("shop-till", "bookings.csv", "search_demand").items() if k != "ai_use"}, **answer}
        r = client.post(f"{A.RES}/backfills", headers={**A.H, "Idempotency-Key": f"entry-no-ai-{n}"}, json={
            "brand_id": A.B, "trigger": "missing_coverage", "demand_window_start_at": a, "demand_window_end_at": b, "content_window_start_at": None, "content_window_end_at": None,
            "sources": [source], "records": [figure(f"no-ai-{n}", a, b, 9.0)], "note": None})
        assert r.status_code == 202, r.text
        assert (r.json()["status"], r.json()["failure_code"], r.json()["approval_id"], r.json()["report"]["records"]) == ("HELD", "SOURCE_NOT_AUTHORIZED", None, []), r.text
        assert "AI may" in r.json()["report"]["sources"][0]["reason"]


def test_a_stored_figure_says_what_it_is_when_it_was_read_and_by_what_right(client):
    """TR02-02: read back from the store, a figure shows its kind, its period, when it was read, the right to use it, how much of the asked time
    there is, and its source. Demand, own content and results stay apart. A post of last year is not its figures of last year."""
    at = lambda d: f"{d}T00:00:00.000Z"  # noqa: E731
    ask = {"brand_id": A.B, "trigger": "missing_coverage", "demand_window_start_at": at("2025-12-01"), "demand_window_end_at": at("2026-12-01"),
           "content_window_start_at": at("2026-09-02"), "content_window_end_at": at("2026-12-01"), "note": None,
           "sources": [place("search-export", "searches.csv", "search_demand"), place("own-posts", "posts.csv", "platform_history")]}
    of = lambda x, sid, metric: {**x, "source_id": sid, "metric": metric}  # noqa: E731
    old_post = {**of(figure("tr0202-old", at("2026-09-10"), at("2026-10-10"), 5400.0, "content"), "own-posts", "views"), "basis": "current_counter"}
    r = client.post(f"{A.RES}/backfills", headers={**A.H, "Idempotency-Key": "entry-tr0202"}, json={**ask, "records": [
        of(figure("tr0202-d", at("2026-10-01"), at("2026-11-01"), 71.0), "search-export", "searches"),
        of(figure("tr0202-c", at("2026-11-01"), at("2026-12-01"), 310.0, "content"), "own-posts", "views"), old_post]})
    assert r.status_code == 202, r.text
    stored = next(x for x in client.get(f"{A.RES}/runs", headers=A.H, params={"workflow": "W02"}).json()["items"] if x["execution_id"] == r.json()["execution_id"])
    rep = stored["report"]
    records, rights, cover = ({x[k]: x for x in rep[n]} for n, k in (("records", "record_id"), ("sources", "source_id"), ("coverage", "source_id")))
    shown = {rid: (x["kind"], x["period_start_at"][:10], x["period_end_at"][:10], x["observed_at"], x["evidence_ref"], rights[x["source_id"]]["status"],
                   *(rights[x["source_id"]][k] for k in ("authorization", "authorization_ref", "ai_use")), cover[x["source_id"]]["window_kind"], cover[x["source_id"]]["days_covered"], cover[x["source_id"]]["days_asked"])
             for rid, x in records.items() if x["usable"]}
    assert shown == {
        "fig-tr0202-d": ("demand", "2026-10-01", "2026-11-01", "2026-12-20T09:00:00.000Z", "bookings.csv", "AUTHORIZED", "owner_export", "searches.csv", "allowed", "demand", 31, 365),
        "fig-tr0202-c": ("content", "2026-11-01", "2026-12-01", "2026-12-20T09:00:00.000Z", "bookings.csv", "AUTHORIZED", "owner_export", "posts.csv", "allowed", "content", 30, 90)}
    old = records["fig-tr0202-old"]  # what the counter of that post says today is not what it said then
    assert old["status"] == "REJECTED" and not old["usable"] and "never inferred as a historical metric" in old["reasons"][0]
    assert {b["metric"] for b in rep["baselines"]} == {"searches"}  # what people look for is not calculated from own posts
    assert A._decide(client, stored["approval_id"], A.H_APP).status_code == 200
    series = {s["source_id"]: s for s in client.get(f"{A.RES}/history", headers=A.H).json()["series"] if s["source_id"] in rights}
    assert {k: (s["kind"], s["metric"], [p["value"] for p in s["points"]]) for k, s in series.items()} == {
        "search-export": ("demand", "searches", [71.0]), "own-posts": ("content", "views", [310.0])}
    results = client.get("/sandbox/v1/analytics/runs", headers=A.H, params={"workflow": "W16"})  # results have their own store and way in
    assert results.status_code == 200 and results.json()["items"] == []


def test_an_observation_waits_for_a_second_place(client):
    def seen(mark: str, *places: dict):
        return client.post(f"{A.RES}/signals", headers={**A.H, "Idempotency-Key": f"entry-seen-{mark}"}, json={
            "brand_id": A.B, "trigger": "manual_observation", "sources": list(places), "audience": [], "note": None,
            "signals": [{"signal_id": f"seen-{mark}", "source_id": places[0]["source_id"], "kind": "community_question", "topic": f"Rye starter {mark}", "claim": "Asked in three classes",
                         "observed_at": SEEN, "expires_at": "2099-01-09T00:00:00.000Z", "risk": "low", "urgency": "medium", "synthetic": False,
                         "evidence": [{"evidence_ref": p["authorization_ref"], "source_id": p["source_id"], "stance": "supports", "synthetic": False} for p in places]}]})

    one = seen("one", place("class", "class-list.pdf"))
    assert one.status_code == 202, one.text
    assert (one.json()["status"], one.json()["failure_code"], one.json()["approval_id"]) == ("HELD", "PENDING_EVIDENCE", None)
    two = seen("two", place("class", "class-list.pdf"), place("till", "till.csv"))
    assert two.status_code == 202 and two.json()["approval_id"] and two.json()["queued"] == 1, two.text

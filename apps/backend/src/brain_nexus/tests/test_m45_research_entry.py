"""Mission 45: what the plain form of the research page sends (apps/frontend/src/lib/research-entry.ts) is accepted as the client's own
export, a missing figure stays missing, and an observation counts only when two places say so."""

from __future__ import annotations

from brain_nexus.tests import test_research_api as A

client = A.client

SEEN = "2026-12-10T00:00:00.000Z"


def place(name: str, proof: str, category: str = "manual_research") -> dict:
    return {"source_id": name, "category": category, "connector_id": "manual_import", "method": "manual_upload", "authorization": "owner_export", "authorization_ref": proof}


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

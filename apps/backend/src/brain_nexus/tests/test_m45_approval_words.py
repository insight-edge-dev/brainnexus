"""Mission 45: who decides about a working step reads what it is about, not only its name. The text is the stored one the decision is bound to."""

from __future__ import annotations

import hashlib
import json

from brain_nexus.core import approval_subjects as S
from brain_nexus.tests import test_research_api as A
from brain_nexus.tests.test_m45_research_entry import figure, place

client = A.client
AT = "2026-11-{}T00:00:00.000Z".format


def test_a_working_step_says_what_was_found_and_what_an_approval_does(client):
    r = client.post(f"{A.RES}/backfills", headers={**A.H, "Idempotency-Key": "words-1"}, json={
        "brand_id": A.B, "trigger": "missing_coverage", "demand_window_start_at": AT("02"), "demand_window_end_at": AT("16"),
        "content_window_start_at": None, "content_window_end_at": None, "note": None, "sources": [place("shop-till", "bookings.csv", "search_demand")],
        "records": [figure("words-1", AT("02"), AT("09"), 118.0), figure("words-2", AT("09"), AT("16"), None)]})
    assert r.status_code == 202 and r.json()["approval_id"], r.text
    aid = r.json()["approval_id"]
    of = lambda who: [i for i in client.get("/sandbox/v1/approvals", headers=who, params={"limit": 100, "order": "newest"}).json().get("items", [])  # noqa: E731
                      if i["approval_id"] == aid]
    one = of(A.H_APP)[0]
    words = one["about"]["words"]
    assert one["group"] == "working_step" and "Records: 1 usable, 1 missing" in words
    assert words.split("\n")[-1].startswith("Approve to make the evidence searchable for this brand; reject to discard it.")
    card = client.get(f"/sandbox/v1/work/decisions/{aid}", headers=A.H_APP).json()
    assert card["text"] == words and hashlib.sha256(card["text"].encode()).hexdigest() == card["bound_to"]["asset_hash"] == one["asset_hash"]
    assert next(p for p in card["evidence"] if p["key"] == "words")["state"] == "warn"  # it is there to be read, nobody checked it
    assert not of(A.H_OT)  # another client
    assert all(i["about"]["words"] is None for i in of(A.H_CL))  # a reader of the client does not decide
    assert client.get(f"/sandbox/v1/work/decisions/{aid}", headers=A.H_CL).status_code == 403
    assert client.get(f"/sandbox/v1/work/decisions/{aid}", headers=A.H_OT).status_code == 404


def test_the_report_for_the_client_is_read_as_sentences_and_a_missing_figure_is_not_nought():
    view = {"window_days": 30, "as_of": "2026-12-27T00:00:00.000Z", "excluded": ["failure messages", "other brands"], "measures": [
        {"label": "Pieces approved", "value": 0, "unit": "count", "missing_reason": None},
        {"label": "Pieces published", "value": None, "unit": "count", "missing_reason": "nothing was published"}]}
    said = S._words(json.dumps(view), "W19").split("\n")
    assert said[1:3] == ["- Pieces approved: 0 count", "- Pieces published: not known (nothing was published)"]
    assert "Left out: failure messages, other brands." in said and said[-1].startswith("Approve: the people of the client see exactly these figures.")
    assert S._words("not data", "W19") == "not data"


def test_what_a_supplier_costs_stays_out_of_an_older_usage_record():
    old = "Usage metering for brand b.\nCost DNA: 12.50 INR reconciled.\nApprove to accept this evidence record."
    assert S._words(old, "W29") == "Usage metering for brand b.\nApprove to accept this evidence record."


def test_a_long_text_is_cut_in_the_middle_and_says_so():
    long = "Start\n" + "x" * 6000 + "\nApprove to keep it; reject to discard it."
    short = S._short(long)
    assert len(short) < 4000 and short.startswith("Start") and short.endswith("Approve to keep it; reject to discard it.") and "shortened here" in short
    assert S._short("Start") == "Start"

"""Mission 46: the list of the Content Studio is one light statement however many orders there are, the newest first, with what was
decided since; and one stand-in draft asks the database a bounded number of questions (throwaway database, no network)."""

from __future__ import annotations

import json
import uuid
from collections import Counter
from contextlib import contextmanager

from sqlalchemy import event, text

from brain_nexus.sandbox.api_state import ApiState
from brain_nexus.tests.conftest import B1, B2, B3, T1, T2
from brain_nexus.tests.test_cb_api import CH2, H1, H2, H2_APP, H_T2, OBJ, P_B2, _idem, client  # noqa: F401

LIST = "/sandbox/v1/content-requests"
BODY = {"brand_id": B2, "property_id": P_B2, "platform": "whatsapp", "channel_id": CH2, "brief": "Topic: Forex risk management\n\n" + OBJ,
        "format": "text", "engine": "central_brain"}
MANY = 300


@contextmanager
def statements(db):
    said: list[str] = []

    def before(_c, _cur, statement, *_):
        said.append(statement)

    event.listen(db.engine, "before_cursor_execute", before)
    try:
        yield said
    finally:
        event.remove(db.engine, "before_cursor_execute", before)


def stored(db, tenant: str, brand: str, n: int, prop: str | None = None) -> list[str]:
    """``n`` finished orders with texts as long as real ones."""
    ids = [uuid.uuid4().hex for _ in range(n)]
    rows = [{"k": i, "r": json.dumps({
        "request_id": i, "tenant_id": tenant, "brand_id": brand, "property_id": prop, "workflow_id": "w", "status": "HELD", "platform": "whatsapp",
        "channel_id": f"{brand}-whatsapp-1", "brief": f"Topic: Order {n_}\n\nA long brief.", "format": "text_post", "created_at": "2026-12-01T10:00:00.000Z",
        "approval": None, "draft": "private text " * 400})} for n_, i in enumerate(ids)]
    with db.scoped(tenant) as c:
        c.execute(text("INSERT INTO studio_records (tenant_id, kind, record_id, brand_id, record) VALUES (:t, 'request', :k, :b, CAST(:r AS json))"),
                  [{**r, "t": tenant, "b": brand} for r in rows])
    return ids


def test_some_hundred_orders_cost_as_many_statements_as_a_few(client, db):  # noqa: F811
    stored(db, T1, B2, 3)
    with statements(db) as few:
        assert client.get(LIST, headers=H2).status_code == 200
    ids = stored(db, T1, B2, MANY)
    with statements(db) as many:
        r = client.get(LIST + "?limit=100", headers=H2)
    assert len(many) == len(few) and sum("studio_records" in s for s in many) == 1
    b = r.json()
    assert b["total"] >= MANY + 3 and b["next_cursor"] == "100"
    assert [i["request_id"] for i in b["items"]] == ids[::-1][:100]  # the newest first, also when there are more than one page has
    assert b["items"][0]["subject"] == f"Order {MANY - 1}"
    assert "private text" not in r.text and len(r.content) < 60_000  # 100 lines, not 100 drafts
    second = client.get(LIST + "?limit=100&cursor=100", headers=H2).json()["items"]
    assert [i["request_id"] for i in second] == ids[::-1][100:200]


def test_the_list_keeps_to_what_an_account_may_see(client, db):  # noqa: F811
    mine, other = stored(db, T1, B2, 2, P_B2), stored(db, T1, B1, 2)
    foreign = stored(db, T2, B3, 2)
    for h, sees, never in ((H2, mine, other + foreign), (H1, other, mine + foreign), (H_T2, foreign, mine + other)):
        got = client.get(LIST + "?limit=100", headers=h).json()
        ids = [i["request_id"] for i in got["items"]]
        assert ids[:2] == sees[::-1] and not set(ids) & set(never)
    state = ApiState(db)
    whole = state.request_lines(T1, None, None, None, 100, 0)
    some = state.request_lines(T1, None, {B1}, set(), 100, 0)  # a person with chosen brands of the client
    part = state.request_lines(T1, None, set(), {P_B2}, 100, 0)  # … and with one property alone
    assert whole[1] > some[1] > 0 and {x["brand_id"] for x in some[0]} == {B1}
    assert {x["property_id"] for x in part[0]} == {P_B2}
    assert state.request_lines(T1, None, set(), set(), 100, 0) == ([], 0)


def test_the_list_and_the_order_say_what_was_decided(client):  # noqa: F811
    made = client.post(LIST, headers={**H2, **_idem()}, json=BODY).json()
    one = client.get(f"{LIST}/{made['request_id']}", headers=H2).json()
    line = client.get(LIST, headers=H2).json()["items"][0]
    assert line["request_id"] == made["request_id"] and line["subject"] == "Forex risk management" and line["engine"] == "central_brain"
    assert line["status"] == one["status"] == "APPROVAL_PENDING" and line["approval_id"] == one["approval"]["approval_id"]
    r = client.post(f"/sandbox/v1/approvals/{line['approval_id']}/decision", headers={**H2_APP, **_idem()},
                    json={"decision": "reject", "asset_hash": one["approval"]["asset_hash"], "note": "shorter"})
    assert r.status_code == 200, r.text
    assert client.get(LIST, headers=H2).json()["items"][0]["status"] == "REJECTED"
    one = client.get(f"{LIST}/{made['request_id']}", headers=H2).json()
    assert one["status"] == one["approval"]["status"] == "REJECTED"


def test_one_draft_asks_the_database_a_bounded_number_of_questions(client, db, capsys):  # noqa: F811
    """Measured: 552 statements in 133 transactions before, 445 in 115 now. Every one is a round trip, so a busy computer feels each of them."""
    begun: list[int] = []
    client.post(LIST, headers={**H2, **_idem()}, json=BODY)

    def began(_c):
        begun.append(1)

    event.listen(db.engine, "begin", began)
    try:
        with statements(db) as said:
            r = client.post(LIST, headers={**H2, **_idem()}, json=BODY)
    finally:
        event.remove(db.engine, "begin", began)
    with capsys.disabled():
        print("\nSTATEMENTS", len(said), "TRANSACTIONS", len(begun))
        for s, n in Counter(" ".join(s.split())[:150] for s in said).most_common(60):  # what is asked most often, to find what is asked twice
            print(f"{n:4} {s}")
    assert r.status_code == 202 and r.json()["status"] == "APPROVAL_PENDING"
    assert sum("INSERT INTO knowledge_references" in s for s in said) <= 5  # one for the plan and one for each step
    assert len(said) <= 470 and len(begun) <= 120, (len(said), len(begun))

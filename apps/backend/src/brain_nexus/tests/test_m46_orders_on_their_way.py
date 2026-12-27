"""A cost report is asked for while an order is still on its way to the provider (found by the browser journey, M46)."""

import contextlib
import uuid
from datetime import UTC, datetime

import pytest

from brain_nexus.core.commercial import orders


class Conn:
    def __init__(self):
        self.written = []

    def execute(self, sql, params):
        if "INSERT" in str(sql):
            self.written.append(params["k"])
        return []


def order(state: str) -> dict:
    now = datetime(2026, 12, 27, tzinfo=UTC)
    return {"request_id": uuid.uuid4(), "tenant_id": "t", "brand_id": "b", "provider_id": "p", "operation": "video", "model_id": "m",
            "idempotency_key": "k", "correlation_id": "c", "reservation_id": None, "state": state, "charge_status": "UNKNOWN",
            "attempts": 1, "error_kind": None, "input_units": None, "output_units": None, "cost_microcredits": None, "credits_used": None,
            "synthetic": False, "created_at": now, "updated_at": now, "started_at": now}


@pytest.fixture
def rate(monkeypatch):
    card = {"rate_card_id": "r", "version": 1, "unit": "request", "currency": "INR", "rate_per_unit": "2", "synthetic": True}
    monkeypatch.setattr(orders, "staging_of", lambda *a: {})
    monkeypatch.setattr(orders, "as_operator", lambda conn: contextlib.nullcontext())
    monkeypatch.setattr(orders, "evidence", lambda conn, table, provider=None: [card])
    monkeypatch.setattr(orders.um, "select_fx", lambda *a: None)
    monkeypatch.setattr(orders.um, "select_rate", lambda cards, provider, meter, at: card if meter == "requests" else None)


@pytest.mark.parametrize("state", ["PENDING", "SENT"])
def test_an_order_on_its_way_does_not_break_the_report_and_gets_no_price_yet(rate, state):
    conn = Conn()
    orders.lock_prices(conn, order(state))
    assert conn.written == []


def test_an_ended_order_beside_it_still_gets_its_price(rate):
    conn = Conn()
    orders.lock_prices(conn, order("SENT"), order("SUCCEEDED"))
    assert conn.written == ["RATE"]

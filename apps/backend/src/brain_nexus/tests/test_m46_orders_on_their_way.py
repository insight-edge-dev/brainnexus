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


@pytest.fixture
def exchange(rate, monkeypatch):
    asked = []
    monkeypatch.setattr(orders.um, "select_fx", lambda rates, currency, at: asked.append(at) or {"fx_id": "f", "rate": "80", "synthetic": True})
    return asked


def test_an_order_that_has_not_gone_out_gets_no_exchange_rate_yet(exchange):
    """Its day is not known: a lock of today would stay when it goes out tomorrow."""
    conn, o = Conn(), {**order("PENDING"), "started_at": None}
    orders.lock_prices(conn, o)
    assert conn.written == [] and exchange == []
    orders.lock_prices(conn, {**o, "state": "SENT", "started_at": datetime(2026, 12, 28, 9, tzinfo=UTC)})
    assert conn.written == ["FX"] and exchange[0].startswith("2026-12-28T09")  # the day it went out, not the day it was made


def test_an_old_order_without_a_time_of_sending_keeps_the_day_it_was_made(exchange):
    conn = Conn()
    orders.lock_prices(conn, {**order("SUCCEEDED"), "started_at": None})
    assert conn.written == ["FX", "RATE"] and exchange[0].startswith("2026-12-27")


def test_an_unclear_order_is_priced_by_rate_only_when_a_person_has_settled_it(exchange):
    """Priced before, the part that was known then would stay the final cost for good."""
    conn, o = Conn(), {**order("UNCERTAIN"), "input_units": 5}
    orders.lock_prices(conn, o)
    assert conn.written == ["FX"]
    orders.lock_prices(conn, {**o, "state": "RECONCILED", "charge_status": "CHARGED"})
    assert "RATE" in conn.written


@pytest.mark.parametrize("state", ["PENDING", "SENT"])
def test_the_gateway_writes_no_usage_line_before_the_end(state):
    class One(Conn):
        def execute(self, sql, params):
            super().execute(sql, params)
            row = order(state)
            return type("R", (), {"mappings": lambda self: self, "first": lambda self: row})()

    conn = One()
    assert orders.write(conn, uuid.uuid4()) == 0 and conn.written == []

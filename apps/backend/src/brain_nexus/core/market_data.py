"""Market data behind one interface (Mission 47, PROPOSED ADR-0081; beyond RC4, pre-T00).

**No supplier is connected and none was signed up for.** ``connect`` is the one place where a licensed source is plugged in; ``LicensedFeed``
is the shape such a source fills: its own request (``fetch``) and the names of its fields. Before a price of it counts, the platform records the
source (``core.finance_records``, kind ``market_data``): the licence, the right to show the price to the public and what it covers.

``TestSource`` answers for instruments that begin with ``TEST-`` only, always with the same number, and every answer is stamped ``test``. It is
no market price. A signal with it is held, and the database refuses to call it eligible (migration 0130).

``problems`` is the whole judgement of a price: missing, test, not licensed, no right to show it, not covered, another instrument, from the
future, too old. Each of them holds the signal. Nothing here estimates, fills a gap or keeps an old price going.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

# How old a price may be, in seconds; PROPOSED. A kind of instrument is data: a record of the kind ``asset_class`` adds one or changes its limit.
FRESH_S = {"crypto": 120, "forex": 120, "indices": 300, "equities": 900, "commodities": 900, "derivatives": 300, "binary_options": 60, "bonds": 3600, "funds": 86400}
AHEAD_S = 5  # clocks differ a little
TEST_PREFIX = "TEST-"
SENTENCE = {
    "MARKET_DATA_MISSING": "There is no current market price for this instrument. No licensed source is connected that covers it.",
    "MARKET_DATA_TEST": "The price comes from the test source. It is no market price, so nothing with it goes out.",
    "MARKET_DATA_NOT_AUTHORIZED": "The licence of this source of market data is not on record, or it is over.",
    "MARKET_DATA_NO_RIGHT_TO_SHOW": "The licence of this source does not say that its prices may be shown to the public.",
    "MARKET_DATA_NOT_COVERED": "The licence of this source does not cover this kind of instrument or this exchange.",
    "MARKET_DATA_OTHER": "The price is for another instrument, exchange or currency.",
    "MARKET_DATA_AHEAD": "The time of the price lies in the future. Its source or a clock is wrong.",
    "MARKET_DATA_OLD": "The market price is too old for this kind of instrument."}


class MarketDataError(Exception):
    """The source gave no usable answer. The caller holds the signal; nothing is guessed."""


@dataclass(frozen=True)
class Ask:
    instrument: str
    asset_class: str
    exchange: str
    currency: str


@dataclass(frozen=True)
class Quote:
    source_key: str
    provider: str
    instrument: str
    asset_class: str
    exchange: str
    currency: str
    price: Decimal
    exchange_time: datetime  # when the exchange made it
    received_at: datetime    # when this server got it
    test: bool

    def as_dict(self) -> dict[str, Any]:
        return {"source_key": self.source_key, "provider": self.provider, "instrument": self.instrument, "asset_class": self.asset_class, "exchange": self.exchange,
                "currency": self.currency, "price": format(self.price, "f"), "exchange_time": self.exchange_time.isoformat(), "received_at": self.received_at.isoformat(), "test": self.test}


def quote_of(v: Mapping[str, Any]) -> Quote:
    return Quote(**{**{k: v[k] for k in ("source_key", "provider", "instrument", "asset_class", "exchange", "currency")}, "price": Decimal(v["price"]), "test": v["test"] is not False,
                    "exchange_time": datetime.fromisoformat(v["exchange_time"]), "received_at": datetime.fromisoformat(v["received_at"])})


class MarketDataSource(Protocol):
    source_key: str  # the name of its record (``finance_records.subject_key``)
    test: bool

    def covers(self, ask: Ask) -> bool: ...

    def quote(self, ask: Ask) -> Quote: ...


class TestSource:
    """A number that is no price, for trying the workflow. ``test`` cannot be switched off."""
    __test__ = False  # no test class
    source_key, test = "test-source", True
    VALUE = Decimal("100")

    def covers(self, ask: Ask) -> bool:
        return ask.instrument.startswith(TEST_PREFIX)

    def quote(self, ask: Ask) -> Quote:
        now = datetime.now(timezone.utc)
        return Quote(self.source_key, "Test source, no market price", ask.instrument, ask.asset_class, ask.exchange, ask.currency, self.VALUE, now, now, True)


@dataclass(frozen=True)
class LicensedFeed:
    """The shape of a real source. ``fetch`` makes the one request of the supplier's own interface and returns its answer; ``fields`` names where the
    values stand. The reading is strict: a missing value, a time without its zone or a price that is not above zero is no answer."""
    source_key: str
    provider: str
    instruments: Mapping[str, Mapping[str, str]]  # our name: {"asset_class", "exchange", "currency", "symbol": the supplier's name}
    fetch: Callable[[str], Mapping[str, Any]]
    fields: Mapping[str, str]  # price, exchange_time, symbol, currency
    test: bool = False

    def covers(self, ask: Ask) -> bool:
        return ask.instrument in self.instruments

    def quote(self, ask: Ask) -> Quote:
        known = self.instruments[ask.instrument]
        try:
            raw = self.fetch(known["symbol"])
            got = {k: raw[f] for k, f in self.fields.items()}
            if isinstance(got["price"], float):  # a float is not the number the exchange sent
                raise ValueError("the price has to arrive as text or a whole number")
            price, at = Decimal(str(got["price"])), datetime.fromisoformat(str(got["exchange_time"]).replace("Z", "+00:00"))
        except (KeyError, ValueError, InvalidOperation, TypeError, OSError) as e:
            raise MarketDataError(f"no usable answer ({type(e).__name__})") from None
        if not price.is_finite() or price <= 0 or at.tzinfo is None or str(got.get("symbol")) != known["symbol"] or got.get("currency", known["currency"]) != known["currency"]:
            raise MarketDataError("the answer is not a price of this instrument with its time")
        return Quote(self.source_key, self.provider, ask.instrument, known["asset_class"], known["exchange"], known["currency"], price, at, datetime.now(timezone.utc), self.test)


_SOURCES: dict[str, MarketDataSource] = {}


def connect(source: MarketDataSource) -> None:
    """Plug in a licensed source when the program starts. Nothing in this release calls it: which supplier, is the owner's decision."""
    _SOURCES[source.source_key] = source


def connected() -> list[str]:
    return sorted(_SOURCES)


def look_up(ask: Ask) -> Quote | None:
    """A price now, or ``None``. The test source answers for its own instruments only, never in place of a real one."""
    for s in (TestSource(), *(_SOURCES[k] for k in sorted(_SOURCES))):
        if s.covers(ask):
            try:
                return s.quote(ask)
            except MarketDataError:
                return None
    return None


def problems(q: Quote | None, ask: Ask, record: Mapping[str, Any] | None, now: datetime, fresh_s: Mapping[str, int] = FRESH_S) -> list[str]:
    """``record``: what is on record for the source of this price now; ``None``: nothing is. A kind without a limit accepts no price."""
    if q is None:
        return ["MARKET_DATA_MISSING"]
    codes = ["MARKET_DATA_TEST"] if q.test else []
    if not q.test:
        if record is None:
            codes.append("MARKET_DATA_NOT_AUTHORIZED")
        else:
            if record.get("may_show") != "yes":
                codes.append("MARKET_DATA_NO_RIGHT_TO_SHOW")
            if q.asset_class not in record.get("asset_classes", ()) or q.exchange not in record.get("exchanges", ()):
                codes.append("MARKET_DATA_NOT_COVERED")
    if (q.instrument, q.asset_class, q.exchange, q.currency) != (ask.instrument, ask.asset_class, ask.exchange, ask.currency):
        codes.append("MARKET_DATA_OTHER")
    if max(q.exchange_time, q.received_at) > now + timedelta(seconds=AHEAD_S):
        codes.append("MARKET_DATA_AHEAD")
    elif now - q.exchange_time > timedelta(seconds=fresh_s.get(ask.asset_class, 0)):
        codes.append("MARKET_DATA_OLD")
    return codes


__all__ = ["Ask", "FRESH_S", "LicensedFeed", "MarketDataError", "MarketDataSource", "Quote", "SENTENCE", "TEST_PREFIX", "TestSource", "connect", "connected", "look_up", "problems", "quote_of"]

"""Source connector port for historical backfill (W02) and live signal monitoring (W03) (PROTOTYPE, sandbox).

A source connector *reads* research data (search demand, platform history, news, community questions). In the
sandbox nothing is fetched from the network. Three adapter kinds exist, and they are kept strictly apart:

* ``manual``    -- ``ManualImportAdapter``: returns only records the caller supplied as manual exports, each with
  an evidence reference. Not synthetic (it is the owner's own export), never enriched or extrapolated.
* ``mock``      -- ``SyntheticFixtureAdapter``: deterministic, labelled ``synthetic: true``. It returns only the
  caller's synthetic records and can *simulate* connector outcomes (delayed, unavailable, failed, rate limited,
  transient) so the bounded-retry and "delayed/unavailable/failed is never zero" gates can be tested.
* ``real``      -- ``DisabledRealSourceAdapter``: construction raises ``RealConnectorDisabled``. Real connector
  entitlement and pricing are unknown (owner decision), so a real connector is refused before construction:
  the gateway first requires an APPROVED entry in the provider gateway registry (``provider_gateway``: the single
  zero-spend authority; none exists for any source connector), then would still only build the disabled stub.

Gate rules enforced here (deterministic, never an LLM):
* methods ``scrape`` and ``rank_check`` are never admitted (no scraping, no unauthorized automated rank checks);
* a paid connector is never assumed: a real connector without provider-gateway approval is REFUSED;
* a real connector without its approved record (``core.connector_records``: what it may do, terms, until when) is REFUSED;
* retries are bounded (``MAX_ATTEMPTS``); rate limits get a bounded backoff *schedule* (recorded, not slept);
* a delayed / unavailable / failed / rate-limited / refused fetch returns NO records and an explicit outcome:
  it is never reported as zero;
* nothing secret is logged: results carry connector ids and outcomes only (no credentials, no env values).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict

from brain_nexus.connectors.provider_gateway import APPROVED_DECISIONS, DEFAULT_REGISTRY

MAX_ATTEMPTS = 3
BACKOFF_S = (2, 4, 8)  # bounded exponential backoff schedule (recorded, never slept in the sandbox)
FORBIDDEN_METHODS = frozenset({"scrape", "rank_check"})
Outcome = Literal["FETCHED", "DELAYED", "UNAVAILABLE", "FAILED", "RATE_LIMITED", "REFUSED"]
Simulate = Literal["ok", "delayed", "unavailable", "failed", "rate_limited", "transient"]


class RealConnectorDisabled(RuntimeError):
    """Raised by every real source connector stub. Real connectors ship disabled."""


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FetchRequest(_M):
    connector_id: str
    source_id: str
    method: Literal["export", "manual_upload", "api", "webhook", "scrape", "rank_check"]
    window_start_at: str
    window_end_at: str
    records: tuple[dict[str, Any], ...] = ()  # caller-supplied manual or synthetic records (data, never fetched)
    simulate: Simulate = "ok"  # honoured by the synthetic fixture adapter only


class FetchResult(_M):
    connector_id: str
    source_id: str
    kind: Literal["manual", "mock", "real"] | None
    outcome: Outcome
    attempts: int
    backoff_s: tuple[int, ...] = ()
    records: tuple[dict[str, Any], ...] = ()
    record_count: int | None  # None when nothing was fetched: never 0 for a failed/delayed fetch
    synthetic: bool
    reason: str
    manifest_sha256: str


@dataclass(frozen=True)
class ConnectorSpec:
    connector_id: str
    kind: Literal["manual", "mock", "real"]
    provider_category: str
    entitlement: Literal["OWNER_EXPORT", "SYNTHETIC", "UNKNOWN_PENDING_OWNER"]
    paid: bool | None  # None: unknown (never assumed free or paid)
    env_var_names: tuple[str, ...] = ()  # names only, for the readiness matrix; values never read here


# Registry data. Real connectors are listed so the API-readiness matrix can name what W02/W03 will need later;
# each has UNKNOWN entitlement and no provider-gateway approval, so every one is refused.
CONNECTORS: dict[str, ConnectorSpec] = {
    "manual_import": ConnectorSpec("manual_import", "manual", "owner manual export", "OWNER_EXPORT", False),
    "synthetic_fixture": ConnectorSpec("synthetic_fixture", "mock", "synthetic test fixture", "SYNTHETIC", False),
    "search_trends_api": ConnectorSpec("search_trends_api", "real", "search demand / trends", "UNKNOWN_PENDING_OWNER",
                                       None, ("BN_SEARCH_TRENDS_API_KEY_REF",)),
    "youtube_data_api": ConnectorSpec("youtube_data_api", "real", "platform history (YouTube)",
                                      "UNKNOWN_PENDING_OWNER", None, ("BN_YOUTUBE_DATA_API_KEY_REF",)),
    "whatsapp_channel_export": ConnectorSpec("whatsapp_channel_export", "real", "platform history (WhatsApp)",
                                             "UNKNOWN_PENDING_OWNER", None, ("BN_WHATSAPP_EXPORT_TOKEN_REF",)),
    "news_feed_api": ConnectorSpec("news_feed_api", "real", "news / events feed", "UNKNOWN_PENDING_OWNER", None,
                                   ("BN_NEWS_FEED_API_KEY_REF",)),
    "community_qa_api": ConnectorSpec("community_qa_api", "real", "community questions", "UNKNOWN_PENDING_OWNER",
                                      None, ("BN_COMMUNITY_QA_API_KEY_REF",)),
    "telegram_bot_api": ConnectorSpec("telegram_bot_api", "real", "Telegram (reporting-only)", "UNKNOWN_PENDING_OWNER",
                                      None, ("BN_TELEGRAM_BOT_TOKEN_REF",)),
    # Mission 45 (T07): official Google figures of the client's own sites and accounts (``search_sources``). Each needs an approved
    # registry entry, a registered right, an allowed address and a connected account before anything is sent.
    **{k: ConnectorSpec(k, "real", c, "UNKNOWN_PENDING_OWNER", None) for k, c in (
        ("google_search_console", "own search results"), ("google_url_inspection", "index state of own pages"),
        ("google_rich_results", "rich results of own pages"), ("google_pagespeed", "speed and quality of own pages"),
        ("google_trends", "search interest over time"), ("google_keyword_figures", "monthly searches of keywords"))},
    "serp_rank_api": ConnectorSpec("serp_rank_api", "real", "search rank checks", "UNKNOWN_PENDING_OWNER", None,
                                   ("BN_SERP_RANK_API_KEY_REF",)),
    # Mission 45 (T07): what a client's own website and a keyword supplier could report. Listed so that the page says they are
    # missing; refused like every other real one until an owner has an account, a written permission and a spending limit.
    "search_console_api": ConnectorSpec("search_console_api", "real", "own website: searches and clicks", "UNKNOWN_PENDING_OWNER",
                                        None, ("BN_SEARCH_CONSOLE_CREDENTIAL_REF",)),
    "url_inspection_api": ConnectorSpec("url_inspection_api", "real", "own website: is a page in the index", "UNKNOWN_PENDING_OWNER",
                                        None, ("BN_SEARCH_CONSOLE_CREDENTIAL_REF",)),
    "keyword_data_api": ConnectorSpec("keyword_data_api", "real", "keyword figures", "UNKNOWN_PENDING_OWNER", None,
                                      ("BN_KEYWORD_DATA_API_KEY_REF",)),
    "site_speed_check": ConnectorSpec("site_speed_check", "real", "own website: speed and accessibility", "UNKNOWN_PENDING_OWNER",
                                      None, ("BN_SITE_SPEED_API_KEY_REF",)),
    "rich_results_check": ConnectorSpec("rich_results_check", "real", "own website: structured data", "UNKNOWN_PENDING_OWNER",
                                        None, ("BN_RICH_RESULTS_CREDENTIAL_REF",)),
}


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


class SourceConnectorPort(Protocol):
    connector_id: str
    kind: str
    synthetic: bool

    def fetch(self, req: FetchRequest, attempt: int) -> tuple[Outcome, tuple[dict[str, Any], ...], str]: ...


class ManualImportAdapter:
    """The owner's own manual export: returns exactly the supplied records (no enrichment). Not synthetic."""

    connector_id, kind, synthetic = "manual_import", "manual", False

    def fetch(self, req: FetchRequest, attempt: int) -> tuple[Outcome, tuple[dict[str, Any], ...], str]:
        recs = tuple(r for r in req.records if not r.get("synthetic"))
        return "FETCHED", recs, f"{len(recs)} manually exported record(s) accepted as supplied"


class SyntheticFixtureAdapter:
    """Deterministic synthetic fixture. Returns only the caller's synthetic records; simulates outcomes."""

    connector_id, kind, synthetic = "synthetic_fixture", "mock", True

    def fetch(self, req: FetchRequest, attempt: int) -> tuple[Outcome, tuple[dict[str, Any], ...], str]:
        sim = req.simulate
        if sim == "transient" and attempt == 1:
            return "FAILED", (), "synthetic transient failure on the first attempt"
        if sim in ("ok", "transient"):
            recs = tuple(r for r in req.records if r.get("synthetic"))
            return "FETCHED", recs, f"{len(recs)} synthetic record(s) (labelled synthetic)"
        return {"delayed": ("DELAYED", (), "source data not yet available for the window (delayed)"),
                "unavailable": ("UNAVAILABLE", (), "source unavailable"),
                "failed": ("FAILED", (), "synthetic connector failure"),
                "rate_limited": ("RATE_LIMITED", (), "rate limited by the source")}[sim]  # type: ignore[return-value]


class DisabledRealSourceAdapter:
    """Stub for a real source connector. Construction itself raises."""

    kind, synthetic = "real", False

    def __init__(self, connector_id: str):
        raise RealConnectorDisabled(f"real source connector {connector_id!r} is disabled (entitlement unknown; "
                                    "no approved provider-gateway entry or spend cap)")

    def fetch(self, req: FetchRequest, attempt: int):  # pragma: no cover
        raise RealConnectorDisabled("unreachable")


@dataclass(frozen=True)
class Admission:
    admitted: bool
    code: str
    reason: str
    spec: ConnectorSpec | None


@dataclass
class SourceConnectorGateway:
    """The single admission and fetch path for source connectors (deterministic; no network)."""

    connectors: dict[str, ConnectorSpec] = field(default_factory=lambda: dict(CONNECTORS))
    real_adapter_constructions: int = 0  # must stay 0 in the sandbox
    registry: Mapping[str, Any] = field(default_factory=lambda: DEFAULT_REGISTRY)
    # connector_id -> the adapter of an approved connector (Mission 45); without one a real connector stays disabled
    real_adapters: Mapping[str, SourceConnectorPort] = field(default_factory=dict)
    # (connector, "read") -> why its approved record does not allow that (Mission 46, T07); nobody who can say so means no
    record: Callable[[str, str], tuple[str, str] | None] | None = None

    def admit(self, connector_id: str, method: str) -> Admission:
        spec = self.connectors.get(connector_id)
        if method in FORBIDDEN_METHODS:
            return Admission(False, "METHOD_FORBIDDEN",
                             f"method {method!r} is never admitted (no scraping or unauthorized automated rank checks)",
                             spec)
        if spec is None:
            return Admission(False, "UNKNOWN_CONNECTOR", f"connector {connector_id!r} is not registered", None)
        if spec.kind == "real":
            pg = self.registry.get(connector_id)
            if pg is None or pg.decision not in APPROVED_DECISIONS:
                return Admission(False, "PROVIDER_NOT_APPROVED",
                                 f"{spec.provider_category}: entitlement {spec.entitlement}; no approved provider-gateway"
                                 " entry or spend cap (paid usage is never assumed); route to W04 manual evidence", spec)
            if connector_id not in self.real_adapters:
                return Admission(False, "REAL_CONNECTOR_DISABLED", "real source connectors ship disabled", spec)
            no = self.record(connector_id, "read") if self.record else ("CONNECTOR_NOT_APPROVED", "no approved record says what this connector may do")
            if no is not None:
                return Admission(False, *no, spec)
        if spec.kind == "manual" and method not in ("export", "manual_upload"):
            return Admission(False, "METHOD_MISMATCH", "manual import accepts exports and manual uploads only", spec)
        return Admission(True, "ADMITTED", f"{spec.kind} connector ({spec.provider_category})", spec)

    def _adapter(self, spec: ConnectorSpec) -> SourceConnectorPort:
        if spec.kind == "manual":
            return ManualImportAdapter()
        if spec.kind == "mock":
            return SyntheticFixtureAdapter()
        if spec.connector_id in self.real_adapters:  # admitted: approved in the registry
            return self.real_adapters[spec.connector_id]
        self.real_adapter_constructions += 1
        return DisabledRealSourceAdapter(spec.connector_id)  # raises

    def fetch(self, req: FetchRequest, max_attempts: int = MAX_ATTEMPTS) -> FetchResult:
        max_attempts = max(1, min(max_attempts, MAX_ATTEMPTS))  # bounded: never above MAX_ATTEMPTS
        adm = self.admit(req.connector_id, req.method)
        base = {"connector_id": req.connector_id, "source_id": req.source_id,
                "kind": adm.spec.kind if adm.spec else None}
        if not adm.admitted:
            return self._result(base, "REFUSED", 0, (), (), False, f"{adm.code}: {adm.reason}")
        assert adm.spec is not None
        try:
            adapter = self._adapter(adm.spec)
        except RealConnectorDisabled as e:  # defence in depth: admit() already refuses real connectors
            return self._result(base, "REFUSED", 0, (), (), False, f"REAL_CONNECTOR_DISABLED: {e}")
        backoff: list[int] = []
        outcome: Outcome = "FAILED"
        recs: tuple[dict[str, Any], ...] = ()
        reason = ""
        attempt = 0
        for attempt in range(1, max_attempts + 1):
            outcome, recs, reason = adapter.fetch(req, attempt)
            if outcome in ("FETCHED", "DELAYED", "UNAVAILABLE"):
                break  # terminal for this run: delayed/unavailable is reported, not retried blindly
            if attempt < max_attempts:
                backoff.append(BACKOFF_S[attempt - 1])
        if outcome != "FETCHED":
            reason = f"{reason} after {attempt} attempt(s) (bounded at {max_attempts}); not zero: no data"
        return self._result(base, outcome, attempt, tuple(backoff), recs, adapter.synthetic, reason)

    @staticmethod
    def _result(base: dict[str, Any], outcome: Outcome, attempts: int, backoff: tuple[int, ...],
                recs: tuple[dict[str, Any], ...], synthetic: bool, reason: str) -> FetchResult:
        body = {**base, "outcome": outcome, "attempts": attempts, "backoff_s": backoff, "records": recs,
                "record_count": len(recs) if outcome == "FETCHED" else None, "synthetic": synthetic, "reason": reason}
        return FetchResult(**body, manifest_sha256=_digest(body))


def readiness_rows() -> list[dict[str, Any]]:
    """Connector readiness for the API-integration matrix (names only; never a secret value)."""
    return [{"connector_id": s.connector_id, "kind": s.kind, "provider_category": s.provider_category,
             "entitlement": s.entitlement, "paid": s.paid, "env_var_names": list(s.env_var_names),
             "admitted_now": SourceConnectorGateway().admit(s.connector_id,
                                                            "export" if s.kind == "manual" else "api").admitted}
            for s in CONNECTORS.values()]


__all__ = ["SourceConnectorGateway", "FetchRequest", "FetchResult", "ConnectorSpec", "CONNECTORS",
           "RealConnectorDisabled", "DisabledRealSourceAdapter", "ManualImportAdapter", "SyntheticFixtureAdapter",
           "MAX_ATTEMPTS", "FORBIDDEN_METHODS", "readiness_rows"]

"""Trading signals of a client: written, checked, approved, published, ended, corrected, recalled (Mission 47, PROPOSED ADR-0081; migration
0130; beyond RC4, pre-T00). Nothing is ever changed: each step is one more row, a correction is a new version.

Today every signal ends as HELD: part 6 of the amendment is not accepted, no licensed source of market data is connected, and no country is on
record. The database keeps the last two locks itself (``eligible`` and ``published`` need the acceptance and a price that is no test).

For the ways out: ``publish_refusal`` is asked by the publishing gate right before a send and asks everything again, with a new market price.
``mark_published`` records the receipt afterwards. Both work on the caller's transaction.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import finance_records, market_data
from brain_nexus.core import financial_eligibility as E
from brain_nexus.core import signal_values as S
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, is_platform_admin, require_whole_brand, row
from brain_nexus.core.content_items import AUTHOR_ROLES
from brain_nexus.core.finance_records import REVIEWER, key_of, named_person, refused
from brain_nexus.core.piece_store import PieceStore
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.infra.db import Database

HELD, OVER = "TRADING_SIGNAL_HELD", "TRADING_SIGNAL_OVER"
GATE_SENTENCE = {HELD: "this is a trading signal, and something it needs before it may go out is missing; the page of the signals names it",
                 OVER: "this trading signal has ended, was corrected or was recalled"}
STATES = {"draft": "Draft", "checked": "Checked", "held": "Held", "eligible": "May go out", "published": "Published", "expired": "Ended", "corrected": "Replaced by a correction", "recalled": "Recalled"}
_SAID = {"SIGNAL_SAME_PERSON": "you wrote this signal yourself; another person approves it", "SIGNAL_NOT_CURRENT": "a newer version exists; load the page again",
         "SIGNAL_ENDED": "the time of this signal is over", "SIGNAL_STEP": "this step is not possible any more; load the page again",
         "SIGNAL_VERSION": "somebody else changed this signal in between; load the page again"}
_COLS = tuple(S.SignalIn.model_fields)


def _values(r: Any) -> dict[str, Any]:
    v = {k: r[k] for k in _COLS}
    return {**v, **{k: format(v[k], "f") for k in ("entry_low", "entry_high", "stop_loss")}, "targets": [format(Decimal(t), "f") for t in v["targets"]], "countries": list(v["countries"])}


def _state(events: list[dict[str, Any]], expires_at: datetime, now: datetime) -> str:
    last = next((e["event"] for e in reversed(events) if e["event"] != "approved"), "draft")
    return "expired" if last not in ("corrected", "recalled") and expires_at <= now else last


def _events(conn: Connection, signal_id: Any, version: int) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text("SELECT * FROM trading_signal_events WHERE signal_id = :s AND version = :v ORDER BY seq"), {"s": signal_id, "v": version}).mappings()]


def _compliance(conn: Connection, tenant: str, brand: str, sha: str) -> bool:
    """The separate compliance check about exactly this text (governance part). Without that part it has passed nothing."""
    try:
        from brain_nexus.core import ai_governance
    except ImportError:
        return False
    ask = getattr(ai_governance, "compliance_passed", None)
    return bool(ask and ask(conn, tenant_id=tenant, brand_id=brand, asset_sha256=sha) is True)


def _attribution(conn: Connection, quote: market_data.Quote | None) -> str | None:
    """The words the licence of the source asks for beside a price."""
    return (finance_records.data_source(conn, quote.source_key) or {}).get("attribution") if quote and not quote.test else None


def _last_quote(events: list[dict[str, Any]]) -> market_data.Quote | None:
    q = next((e["quote"] for e in reversed(events) if e["event"] == "checked"), None)
    return market_data.quote_of(q) if q else None


def _pieces(conn: Connection, r: Any, quote: market_data.Quote | None, events: list[dict[str, Any]]) -> dict[str, E.Piece]:
    """What would go out in each language, with everything that was decided about it."""
    v, out, beside = _values(r), {}, _attribution(conn, quote)
    approvals = tuple({"asset_sha256": a, "qualification_stated": e["qualification_stated"], "valid_until": e["valid_until"]} for e in events if e["event"] == "approved" for a in e["assets"])
    for code in sorted(v["texts"]):
        words = S.render(v, code, E.notice(conn, r["tenant_id"], r["brand_id"], code), beside)
        out[code] = E.Piece(r["tenant_id"], r["brand_id"], v["platform"], code, tuple(v["countries"]), words, signal=v, quote=quote, responsible=v["responsible"],
                            compliance_passed=_compliance(conn, r["tenant_id"], r["brand_id"], S.fingerprint(words)), approvals=approvals)
    return out


def _ask(conn: Connection, pieces: dict[str, E.Piece]) -> tuple[list[E.Reason], str | None]:
    answers = [E.eligible(conn, p) for p in pieces.values()]
    return list(dict.fromkeys(r for a in answers for r in a.reasons)), answers[0].acceptance


def _mark(r: E.Reason) -> str:
    return r.code + (f":{r.country}" if r.country else "")


def reasons(codes: list[str]) -> list[dict[str, Any]]:
    return [E.Reason(c.partition(":")[0], c.partition(":")[2] or None).as_dict() for c in codes]


def _add(conn: Connection, r: Any, event: str, actor: str, key: str, **more: Any) -> None:
    v = {"codes": [], "quote": None, "assets": [], "acceptance": None, "receipt": None, "person_name": None, "qualification_stated": None, "valid_until": None, "reason": None, **more}
    conn.execute(text("INSERT INTO trading_signal_events (signal_id, version, tenant_id, brand_id, event, codes, quote, assets, acceptance, receipt, person_name, qualification_stated, valid_until,"
                      " reason, actor_id, actor_key) VALUES (:s, :n, :t, :b, :e, :codes, CAST(:quote AS jsonb), :assets, :acceptance, :receipt, :person_name, :qualification_stated, :valid_until, :reason, :a, :k)"),
                 {**v, "quote": json.dumps(v["quote"]) if v["quote"] else None, "s": r["signal_id"], "n": r["version"], "t": r["tenant_id"], "b": r["brand_id"], "e": event, "a": actor, "k": key})


# ---- for the ways out --------------------------------------------------------------------------------------------------------------------
def publish_refusal(conn: Connection, tenant: str, brand: str | None, platform: str, asset_sha256: str) -> str | None:
    """Why this file may not go out as a signal now; ``None``: it is no recorded signal, or everything it needs is there. It never allows more
    than the rest of the gate does."""
    if not brand:
        return None
    was = conn.execute(text("SELECT coalesce(current_setting('app.brand_id', true), '')")).scalar_one()
    put = text("SELECT set_config('app.brand_id', :b, true)")
    conn.execute(put, {"b": brand})
    try:
        r = conn.execute(text("SELECT s.*, (SELECT max(x.version) FROM trading_signals x WHERE x.signal_id = s.signal_id) AS newest FROM trading_signals s JOIN trading_signal_events e USING (signal_id, version)"
                              " WHERE s.tenant_id = :t AND s.brand_id = :b AND e.assets @> ARRAY[:h]::text[] ORDER BY e.seq DESC LIMIT 1"), {"t": tenant, "b": brand, "h": asset_sha256}).mappings().first()
        if r is None:
            return None
        events = _events(conn, r["signal_id"], r["version"])
        state = _state(events, r["expires_at"], datetime.now(timezone.utc))
        if r["newest"] != r["version"] or state in ("expired", "corrected", "recalled"):
            return OVER
        if state not in ("eligible", "published") or r["platform"] != platform:
            return HELD
        mine = {k: p for k, p in _pieces(conn, r, market_data.look_up(S.ask_of(r)), events).items() if S.fingerprint(p.text) == asset_sha256}
        return HELD if not mine or _ask(conn, mine)[0] else None
    finally:
        if not conn.invalidated and conn.in_transaction():
            conn.execute(put, {"b": was})


def mark_published(conn: Connection, *, signal_id: Any, version: int, asset_sha256: str, receipt: str, actor_id: str) -> None:
    """After the platform confirmed the post: what happened is recorded, with its receipt. ``conn`` is in the scope of the brand."""
    r = conn.execute(text("SELECT * FROM trading_signals WHERE signal_id = :s AND version = :v"), {"s": signal_id, "v": version}).mappings().one()
    ok = next(e for e in reversed(_events(conn, signal_id, version)) if e["event"] == "eligible")
    if asset_sha256 not in ok["assets"]:
        raise ValueError("this is not the text that was allowed to go out")
    _add(conn, r, "published", actor_id, f"actor:{actor_id}", receipt=receipt, assets=[asset_sha256], acceptance=ok["acceptance"])


# ---- for people --------------------------------------------------------------------------------------------------------------------------
class TradingSignals:
    def __init__(self, db: Database, settings: Any):
        self.db, self.store = db, PieceStore(db, settings)

    def _own(self, p: Principal, roles: frozenset[str], brand_id: str | None) -> tuple[str, str]:
        self.store.require(p, roles)
        require_whole_brand(p)
        return self.store.brand(p, brand_id)

    def _row(self, conn: Connection, tid: str, brand: str, signal_id: uuid.UUID, version: int | None = None) -> Any:
        r = conn.execute(text("SELECT * FROM trading_signals WHERE signal_id = :s AND tenant_id = :t AND brand_id = :b ORDER BY version DESC LIMIT 1"), {"s": signal_id, "t": tid, "b": brand}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "this signal was not found")
        if version is not None and r["version"] != version:
            raise ClientError(409, "SIGNAL_NOT_CURRENT", _SAID["SIGNAL_NOT_CURRENT"])
        return r

    def _shown(self, conn: Connection, r: Any, p: Principal, me: str, now: datetime) -> dict[str, Any]:
        events = _events(conn, r["signal_id"], r["version"])
        state = _state(events, r["expires_at"], now)
        checked = next((e for e in reversed(events) if e["event"] == "checked"), None)
        held = next((e for e in reversed(events) if e["event"] in ("held", "eligible")), None)
        open_ = state in ("draft", "checked", "held", "eligible")
        writes = self.store.may(p, AUTHOR_ROLES) is None
        price = None if checked is None or checked["quote"] is None else {"price": checked["quote"]["price"], "exchange_time": checked["quote"]["exchange_time"], "test": checked["quote"]["test"] is not False}
        v = _values(r)
        words = {c: x.text for c, x in _pieces(conn, r, _last_quote(events), []).items()}
        return row({"signal_id": r["signal_id"], "version": r["version"], "state": state, "state_label": STATES[state], **v, "risk_reward": list(r["risk_reward"]), "written_at": r["created_at"],
                    "written_by_you": r["written_key"] == me, "price": price, "reasons": reasons(held["codes"]) if held and state == "held" else [],
                    "words": [{"language": c, "text": t, "sha256": S.fingerprint(t)} for c, t in words.items()],
                    "history": [row({"event": e["event"], "label": "Approved by a qualified person" if e["event"] == "approved" else STATES[e["event"]], "at": e["created_at"], "person": e["person_name"], "reason": e["reason"],
                                     "receipt": e["receipt"]}) for e in events],
                    "may_check": writes and open_, "may_correct": writes and state not in ("corrected", "recalled"), "may_recall": (writes or REVIEWER in p.roles and not is_platform_admin(p)) and state not in ("corrected", "recalled"),
                    "may_approve": open_ and state != "draft" and self.store.may(p, frozenset({REVIEWER})) is None and r["written_key"] != me})

    def view(self, p: Principal, brand_id: str | None = None, tenant_id: str | None = None) -> dict[str, Any]:
        tid, brand = self.store.brand(p, brand_id, tenant_id)
        now = datetime.now(timezone.utc)
        with self.db.scoped(tid, brand) as conn:
            me = key_of(conn, p)
            rows = conn.execute(text("SELECT DISTINCT ON (signal_id) * FROM trading_signals WHERE tenant_id = :t AND brand_id = :b ORDER BY signal_id, version DESC"), {"t": tid, "b": brand}).mappings().all()
            items = [self._shown(conn, r, p, me, now) for r in sorted(rows, key=lambda r: -r["seq"])[:100]]
            why = self.store.may(p, AUTHOR_ROLES)
            kinds = sorted(finance_records.freshness(conn, now))
        return {"brand_id": brand, "items": items, "may_write": why is None, "why_not": why, "asset_classes": kinds, "real_data": bool(market_data.connected())}

    def _insert(self, conn: Connection, p: Principal, tid: str, brand: str, signal_id: uuid.UUID, version: int, body: S.SignalIn) -> Any:
        v = body.model_dump()
        if secret_kinds(json.dumps(v, default=str, ensure_ascii=False)):
            raise ClientError(422, "SECRET_REFUSED", "this contains something that looks like a password or key")
        fresh = finance_records.freshness(conn)
        if v["asset_class"] not in fresh:
            raise ClientError(422, "SIGNAL_WRONG", "this kind of instrument is not known")
        if (codes := S.value_problems(v, datetime.now(timezone.utc), fresh)):
            raise ClientError(422, "SIGNAL_WRONG", " ".join(S.SENTENCE[c] for c in codes), {"codes": codes})
        cast = {"texts": "CAST(:texts AS jsonb)", "sources": "CAST(:sources AS jsonb)", "targets": "CAST(:targets AS numeric[])",
                **{k: f"CAST(:{k} AS numeric)" for k in ("entry_low", "entry_high", "stop_loss")}}
        conn.execute(text(f"INSERT INTO trading_signals (signal_id, version, tenant_id, brand_id, {', '.join(_COLS)}, risk_reward, content_sha256, written_by, written_key)"
                          f" VALUES (:sid, :ver, :t, :b, {', '.join(cast.get(k, ':' + k) for k in _COLS)}, :rr, :sha, :a, :me)"),
                     {**v, "texts": json.dumps(v["texts"], ensure_ascii=False), "sources": json.dumps(v["sources"], default=str, ensure_ascii=False), "sid": signal_id, "ver": version, "t": tid, "b": brand,
                      "rr": S.ratios(v), "sha": S.content_sha(v), "a": p.actor_id, "me": key_of(conn, p)})
        self.store.audit(conn, p, tid, brand, "trading_signal.written", str(signal_id), {"version": version, "content_sha256": S.content_sha(v)})
        return self._row(conn, tid, brand, signal_id)

    def _one(self, p: Principal, tid: str, brand: str, signal_id: uuid.UUID) -> dict[str, Any]:
        with self.db.scoped(tid, brand) as conn:
            return self._shown(conn, self._row(conn, tid, brand, signal_id), p, key_of(conn, p), datetime.now(timezone.utc))

    def create(self, p: Principal, body: S.SignalIn, brand_id: str | None = None) -> dict[str, Any]:
        tid, brand = self._own(p, AUTHOR_ROLES, brand_id)
        sid = uuid.uuid4()
        self._try(lambda conn: self._insert(conn, p, tid, brand, sid, 1, body), tid, brand)
        return self.check(p, sid, 1, brand)

    def _try(self, fn: Any, tid: str, brand: str) -> Any:
        try:
            with self.db.scoped(tid, brand) as conn:
                return fn(conn)
        except DBAPIError as e:
            raise refused(e, _SAID) from None

    def check(self, p: Principal, signal_id: uuid.UUID, version: int, brand_id: str | None = None) -> dict[str, Any]:
        """Ask everything again, with a new market price: the signal may go out, or it is held with every reason."""
        tid, brand = self._own(p, AUTHOR_ROLES, brand_id)
        with self.db.scoped(tid, brand) as conn:
            quote = market_data.look_up(S.ask_of(self._row(conn, tid, brand, signal_id, version)))

        def go(conn: Connection) -> None:
            r, me = self._row(conn, tid, brand, signal_id, version), key_of(conn, p)
            events = _events(conn, signal_id, version)
            state = _state(events, r["expires_at"], datetime.now(timezone.utc))
            if state == "expired":
                if not any(e["event"] == "expired" for e in events):
                    _add(conn, r, "expired", p.actor_id, me)
                return
            pieces = _pieces(conn, r, quote, events)
            found, acceptance = _ask(conn, pieces)
            codes, assets = [_mark(x) for x in found], [S.fingerprint(x.text) for x in pieces.values()]
            _add(conn, r, "checked", p.actor_id, me, codes=codes, quote=quote.as_dict() if quote else None, assets=assets)
            _add(conn, r, "held" if found else "eligible", p.actor_id, me, codes=codes, assets=assets, acceptance=None if found else acceptance)
            self.store.audit(conn, p, tid, brand, "trading_signal.held" if found else "trading_signal.eligible", str(signal_id), {"version": version, "codes": codes, "assets": assets})

        self._try(go, tid, brand)
        return self._one(p, tid, brand, signal_id)

    def approve(self, p: Principal, signal_id: uuid.UUID, version: int, *, full_name: str, qualification_stated: str, words_sha256: list[str], brand_id: str | None = None) -> dict[str, Any]:
        """A qualified person, not the writer, about exactly the words that were shown. What the person states about the qualification is kept as stated."""
        tid, brand = self._own(p, frozenset({REVIEWER}), brand_id)
        name = named_person(p, full_name)

        def go(conn: Connection) -> None:
            r = self._row(conn, tid, brand, signal_id, version)
            now_ = sorted(S.fingerprint(x.text) for x in _pieces(conn, r, _last_quote(_events(conn, signal_id, version)), []).values())
            if sorted(words_sha256) != now_:
                raise ClientError(409, "SIGNAL_OTHER_WORDS", "the words changed since the page was loaded; load it again")
            _add(conn, r, "approved", p.actor_id, key_of(conn, p), assets=now_, person_name=name, qualification_stated=qualification_stated, valid_until=r["expires_at"])
            self.store.audit(conn, p, tid, brand, "trading_signal.approved", str(signal_id), {"version": version, "assets": now_})

        self._try(go, tid, brand)
        return self._one(p, tid, brand, signal_id)

    def correct(self, p: Principal, signal_id: uuid.UUID, version: int, body: S.SignalIn, *, reason: str, brand_id: str | None = None) -> dict[str, Any]:
        """The old version stops counting at once and a new one takes its place. What was posted already is corrected at the platform by a person."""
        tid, brand = self._own(p, AUTHOR_ROLES, brand_id)

        def go(conn: Connection) -> None:
            r = self._row(conn, tid, brand, signal_id, version)
            _add(conn, r, "corrected", p.actor_id, key_of(conn, p), reason=reason)
            self._insert(conn, p, tid, brand, signal_id, version + 1, body)
            self.store.audit(conn, p, tid, brand, "trading_signal.corrected", str(signal_id), {"version": version, "reason": reason})

        self._try(go, tid, brand)
        return self.check(p, signal_id, version + 1, brand)

    def recall(self, p: Principal, signal_id: uuid.UUID, version: int, *, reason: str, brand_id: str | None = None) -> dict[str, Any]:
        tid, brand = self._own(p, AUTHOR_ROLES | {REVIEWER}, brand_id)

        def go(conn: Connection) -> None:
            _add(conn, self._row(conn, tid, brand, signal_id, version), "recalled", p.actor_id, key_of(conn, p), reason=reason)
            self.store.audit(conn, p, tid, brand, "trading_signal.recalled", str(signal_id), {"version": version, "reason": reason})

        self._try(go, tid, brand)
        return self._one(p, tid, brand, signal_id)


__all__ = ["GATE_SENTENCE", "HELD", "OVER", "STATES", "TradingSignals", "mark_published", "publish_refusal", "reasons"]

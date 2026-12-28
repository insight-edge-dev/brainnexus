"""Google figures of a brand (Mission 45, T07): the registered right, the quota, how fresh the figures are, the cursor and the health of
each connection, and the rows themselves.

Two ways in: a person uploads the file Google gave them (works today), or the connector asks Google. The second is switched off as
shipped and needs everything in ``needs()`` at once. One person registers what the brand may read, another one confirms it before
anything is asked. A withdrawn or ended right stops both ways, and withdrawing removes the figures. A failure is stored as a failure
with a sentence; it never looks like a zero.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.connectors.egress import EgressFetcher, db_kill_switch, load_policies
from brain_nexus.connectors.provider_gateway import APPROVED_DECISIONS, DEFAULT_REGISTRY
from brain_nexus.connectors.search_sources import COUNTRIES, SOURCES, Ask, GoogleAdapter, Row, Source, SourceProblem, clean_subject, own_page, read_export
from brain_nexus.connectors.source_connectors import FetchRequest, SourceConnectorGateway
from brain_nexus.core import connector_records as CR
from brain_nexus.core.authz import WHOLE_BRAND, Principal, property_in_scope
from brain_nexus.core.clients import row
from brain_nexus.core.content_items import ContentError
from brain_nexus.core.piece_store import TEAM, PieceStore, uid
from brain_nexus.publishing.platforms.credentials import CredentialResolver, NoVaultResolver

DECIDE = frozenset({"tenant_admin", "brand_editor"})
RIGHTS = {"own_site": "The site belongs to this client.", "own_account": "The account belongs to this client.",
          "public_figures": "The figures are public and may be used."}
FIRST_DAYS = 28   # how far back the first request goes
LAG_DAYS = 3      # Google shows a day only after about three days
BUSY = timedelta(minutes=3)
_CONN = ("connection_id, brand_id, connector_id, site, rights, rights_note, registered_by, state, decided_by, decided_at, expires_on, daily_quota,"
         " used_on, used_today, fresh_for_hours, cursor_day, last_success_at, last_outcome, failures, not_before, created_at")


@dataclass
class Ways:
    """What a real request needs. As shipped every part says no; tests give stand-ins."""

    registry: Any = None
    fetcher: Callable[[Any], EgressFetcher] | None = None
    resolver: CredentialResolver | None = None


def access_ref(source: str, tenant: str, brand: str, what: str = "token") -> str:
    """The name under which the vault keeps the access. Only the name is ever known here."""
    who = hashlib.sha256(f"{tenant}/{brand}".encode()).hexdigest()[:24]
    return f"vault://connectors/{source}/{who}/{what}"


class SearchFigures(PieceStore):
    def __init__(self, db: Any, settings: Any, ways: Ways | None = None):
        super().__init__(db, settings)
        self.ways = ways or Ways()

    @staticmethod
    def may(p: Principal, roles: frozenset[str] = TEAM, *, person: bool = True) -> str | None:
        """Mission 46: a site and its search figures belong to the whole brand. Somebody limited to one property reads them."""
        return PieceStore.may(p, roles, person=person) or (None if property_in_scope(p, None) else WHOLE_BRAND)

    def require(self, p: Principal, roles: frozenset[str] = TEAM) -> None:
        if self.may(p, roles) == WHOLE_BRAND:
            raise ContentError(403, "SCOPE_DENIED", WHOLE_BRAND)
        super().require(p, roles)

    # ---- what has to be there -------------------------------------------------------------------------------------------------
    def _fetcher(self) -> EgressFetcher:
        if self.ways.fetcher:
            return self.ways.fetcher(self.db)
        return EgressFetcher(load_policies(), kill_switch=db_kill_switch(self.db), record=CR.asker(self.db))

    def _access(self, s: Source, tid: str, brand: str) -> dict[str, str]:
        found = self.ways.resolver or NoVaultResolver()
        names = ("token", "developer_token") if s.key == "google_keyword_figures" else ("token",)
        got = {n: found.resolve(access_ref(s.key, tid, brand, n)) for n in names}
        return {k: v for k, v in got.items() if v} if all(got.values()) else {}

    def needs(self, s: Source, tid: str, brand: str) -> list[dict[str, Any]]:
        """Everything a request to Google needs, whether it is there, and who can give it."""
        if s.host is None:
            return [{"what": "An interface of Google that everybody may use.", "who": s.owner, "ok": False}]
        spec = (self.ways.registry if self.ways.registry is not None else DEFAULT_REGISTRY).get(s.key)
        f = self._fetcher()
        policy = f.policies.get(s.key)
        return [
            {"what": "The owner of this installation has approved the connection.", "who": "The owner", "ok": spec is not None and spec.decision in APPROVED_DECISIONS},
            {"what": "An approved record says what this connection may read, under which terms and until when.", "who": "Two platform administrators",
             "ok": CR.asker(self.db)(s.key, "read") is None},
            {"what": "Requests to the internet are switched on for connectors.", "who": "The person who runs this installation", "ok": f._enabled()},
            {"what": f"{s.host} is on the list of allowed addresses.", "who": "The person who runs this installation",
             "ok": bool(policy and policy.allowed(s.host, brand))},
            {"what": s.access, "who": s.owner, "ok": bool(self._access(s, tid, brand))},
            {"what": "Nobody has stopped the connection.", "who": "A platform administrator", "ok": not f.kill_switch(s.key)}]

    # ---- reading ----------------------------------------------------------------------------------------------------------------------
    def view(self, p: Principal, brand_id: str | None, tenant_id: str | None = None) -> dict[str, Any]:
        tid, brand = self.brand(p, brand_id, tenant_id)
        with self.db.scoped(tid, brand) as conn:
            return self._view(conn, p, tid, brand)

    def _view(self, conn: Connection, p: Principal, tid: str, brand: str) -> dict[str, Any]:
        have: dict[str, list[dict[str, Any]]] = {}
        for r in conn.execute(text(f"SELECT {_CONN} FROM search_connectors WHERE tenant_id = :t AND brand_id = :b AND state <> 'withdrawn' ORDER BY"
                                   " created_at"), {"t": tid, "b": brand}).mappings():
            have.setdefault(r["connector_id"], []).append(self._one(conn, p, tid, dict(r)))
        why, decide = self.may(p, TEAM), self.may(p, DECIDE)
        return {"brand_id": brand, "sources": [{
            "key": s.key, "label": s.label, "what": s.what, "subject": s.subject, "unit": s.unit, "note": s.note, "export": s.export,
            "rights": [{"key": k, "label": RIGHTS[k]} for k in s.rights], "needs": self.needs(s, tid, brand), "default_daily": s.daily,
            "default_fresh_hours": s.fresh_hours, "connections": have.get(s.key, [])} for s in SOURCES.values()],
            "countries": [{"key": k, "label": v[0]} for k, v in COUNTRIES.items()],
            "can_change": why is None, "why_not": why, "can_decide": decide is None}

    def _one(self, conn: Connection, p: Principal, tid: str, c: dict[str, Any]) -> dict[str, Any]:
        now, today = datetime.now(timezone.utc), datetime.now(timezone.utc).date()
        runs = [{**row(r), "run_id": str(r["run_id"])} for r in conn.execute(text(
            "SELECT run_id, kind, outcome, message, rows_received, rows_new, requests, period_start, period_end, source_name, exported_on, synthetic,"
            " started_by, created_at, deleted_at FROM search_runs WHERE tenant_id = :t AND connection_id = :c ORDER BY created_at DESC LIMIT 10"),
            {"t": tid, "c": c["connection_id"]}).mappings()]
        total = conn.execute(text("SELECT count(*), max(observed_on) FROM search_observations WHERE tenant_id = :t AND connection_id = :c"),
                             {"t": tid, "c": c["connection_id"]}).one()
        ended = c["expires_on"] is not None and c["expires_on"] < today
        newest = c["last_success_at"] and max([c["last_success_at"]])
        fresh = bool(newest and now - newest < timedelta(hours=c["fresh_for_hours"]))
        mine = self.key(conn, tid, p) == self._key_of(conn, tid, c["registered_by"]) or p.actor_id == c["registered_by"]
        health = ("The right has ended." if ended else "Nothing has arrived yet." if not newest and not c["last_outcome"] else
                  f"The last try failed {c['failures']} time{'' if c['failures'] == 1 else 's'} in a row." if c["failures"] else
                  "The figures are up to date." if fresh else "The figures are older than you want them.")
        out = row({k: c[k] for k in ("site", "rights", "rights_note", "registered_by", "state", "decided_by", "decided_at", "expires_on", "daily_quota",
                                     "fresh_for_hours", "cursor_day", "last_success_at", "last_outcome", "failures", "not_before", "created_at")})
        return {**out, "connection_id": str(c["connection_id"]), "used_today": c["used_today"] if c["used_on"] == today else 0, "ended": ended,
                "fresh": fresh, "health": health, "rows": total[0], "newest_day": total[1].isoformat() if total[1] else None, "runs": runs,
                "confirm_blocked": None if c["state"] != "registered" else self.may(p, DECIDE) or ("Another person confirms it." if mine else None)}

    def _key_of(self, conn: Connection, tid: str, actor: str) -> str | None:
        from brain_nexus.core.approval_decision import human_key

        return human_key(conn, tid, actor)

    def figures(self, p: Principal, connection_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        """The newest rows of a connection, the most useful first."""
        tid, brand = self._where(p, connection_id, tenant_id)
        with self.db.scoped(tid, brand) as conn:
            c = self._load(conn, tid, connection_id)
            rows = [dict(r) for r in conn.execute(text(
                "SELECT o.kind, o.observed_on, o.subject, o.figures, o.synthetic, r.kind AS way, r.source_name FROM search_observations o JOIN search_runs r"
                " ON r.tenant_id = o.tenant_id AND r.run_id = o.run_id WHERE o.tenant_id = :t AND o.connection_id = :c ORDER BY o.observed_on DESC,"
                " (o.figures->>'clicks')::numeric DESC NULLS LAST, (o.figures->>'impressions')::numeric DESC NULLS LAST,"
                " o.subject::text LIMIT 200"), {"t": tid, "c": c["connection_id"]}).mappings()]
        return {"connection_id": str(c["connection_id"]), "source": c["connector_id"], "site": c["site"], "rows": [{
            "kind": r["kind"], "observed_on": row(r)["observed_on"], "subject": r["subject"], "figures": r["figures"], "practice": r["synthetic"],
            "from_file": r["source_name"] if r["way"] == "upload" else None} for r in rows]}

    def _where(self, p: Principal, connection_id: str, tenant_id: str | None = None) -> tuple[str, str]:
        i = uid(connection_id, "connection")
        (tid, own), = self.center.scopes(p, tenant_id)
        self.center._audit(p, "platform.content.viewed", {"client": tid, "part": "search figures"})
        with self.db.scoped(tid) as conn:
            brands = [own] if own else list(self.center._names(conn, tid, None)[1])
        for b in brands:
            with self.db.scoped(tid, b) as conn:
                if conn.execute(text("SELECT 1 FROM search_connectors WHERE tenant_id = :t AND connection_id = :c"), {"t": tid, "c": i}).first():
                    return tid, b
        raise ContentError(404, "NOT_FOUND", "connection not found")

    @staticmethod
    def _load(conn: Connection, tid: str, connection_id: Any, *, lock: bool = False) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {_CONN} FROM search_connectors WHERE tenant_id = :t AND connection_id = :c" + (" FOR UPDATE" if lock else "")),
                         {"t": tid, "c": uid(connection_id, "connection")}).mappings().first()
        if r is None:
            raise ContentError(404, "NOT_FOUND", "connection not found")
        return dict(r)

    # ---- the right --------------------------------------------------------------------------------------------------------------------
    def register(self, p: Principal, brand_id: str, source: str, subject: str, *, rights: str, rights_note: str, expires_on: date | None,
                 daily_quota: int | None, fresh_for_hours: int | None) -> dict[str, Any]:
        self.require(p, TEAM)
        tid, brand = self.brand(p, brand_id)
        s = SOURCES.get(source)
        if s is None or rights not in s.rights:
            raise ContentError(422, "VALIDATION_FAILED", "Choose one of the listed sources and its right.")
        try:
            site = clean_subject(s, subject)
        except SourceProblem as e:
            raise ContentError(422, e.code, e.message) from None
        if expires_on and expires_on < datetime.now(timezone.utc).date():
            raise ContentError(422, "VALIDATION_FAILED", "The end of the right lies in the past.")
        with self.db.scoped(tid, brand) as conn:
            i = uuid.uuid4()
            try:
                with conn.begin_nested():
                    conn.execute(text(
                        "INSERT INTO search_connectors (connection_id, tenant_id, brand_id, connector_id, site, rights, rights_note, registered_by,"
                        " expires_on, daily_quota, fresh_for_hours) VALUES (:i, :t, :b, :c, :s, :r, :n, :by, :e, :q, :f)"),
                        {"i": i, "t": tid, "b": brand, "c": s.key, "s": site, "r": rights, "n": rights_note.strip(), "by": p.actor_id, "e": expires_on,
                         "q": daily_quota or s.daily, "f": fresh_for_hours or s.fresh_hours})
            except IntegrityError:
                raise ContentError(409, "ALREADY_CONNECTED", "This is in the list already.") from None
            self.audit(conn, p, tid, brand, "search.right_registered", str(i), {"source": s.key, "site": site, "rights": rights})
            return self._view(conn, p, tid, brand)

    def decide(self, p: Principal, connection_id: str, confirm: bool, note: str) -> dict[str, Any]:
        """Confirm the right (another person), or withdraw it. Withdrawing removes the figures; the list of what was done stays."""
        self.require(p, DECIDE if confirm else TEAM)
        tid, brand = self._where(p, connection_id)
        with self.db.scoped(tid, brand) as conn:
            c = self._load(conn, tid, connection_id, lock=True)
            if c["state"] == "withdrawn" or confirm and c["state"] != "registered":
                raise ContentError(409, "ALREADY_DECIDED", "Somebody decided this already.")
            if confirm and (p.actor_id == c["registered_by"] or self.key(conn, tid, p) == self._key_of(conn, tid, c["registered_by"])):
                raise ContentError(409, "SECOND_PERSON", "Another person confirms the right.")
            conn.execute(text("UPDATE search_connectors SET state = :s, decided_by = :by, decided_at = clock_timestamp() WHERE tenant_id = :t AND"
                              " connection_id = :c"), {"s": "confirmed" if confirm else "withdrawn", "by": p.actor_id, "t": tid, "c": c["connection_id"]})
            gone = 0 if confirm else conn.execute(text("DELETE FROM search_observations WHERE tenant_id = :t AND connection_id = :c"),
                                                  {"t": tid, "c": c["connection_id"]}).rowcount
            self.audit(conn, p, tid, brand, "search.right_confirmed" if confirm else "search.right_withdrawn", connection_id, {"note": note, "rows_removed": gone})
            return self._view(conn, p, tid, brand)

    @staticmethod
    def _usable(c: dict[str, Any]) -> None:
        if c["state"] == "withdrawn":
            raise ContentError(409, "RIGHT_WITHDRAWN", "The right was withdrawn.")
        if c["expires_on"] and c["expires_on"] < datetime.now(timezone.utc).date():
            raise ContentError(409, "RIGHT_ENDED", "The right has ended. Register it again before new figures come in.")

    # ---- the file ----------------------------------------------------------------------------------------------------------------------
    def upload(self, p: Principal, connection_id: str, name: str, data: bytes, exported_on: date) -> dict[str, Any]:
        self.require(p, TEAM)
        tid, brand = self._where(p, connection_id)
        now = datetime.now(timezone.utc)
        if exported_on > now.date() + timedelta(days=1):
            raise ContentError(422, "DATE_WRONG", "The day of the export lies in the future.")
        with self.db.scoped(tid, brand) as conn:
            c = self._load(conn, tid, connection_id, lock=True)
            self._usable(c)
            try:
                got = read_export(c["connector_id"], name, data, c["site"], exported_on)
            except SourceProblem as e:
                raise ContentError(422, e.code, e.message) from None
            sha = hashlib.sha256(data).hexdigest()
            if conn.execute(text("SELECT 1 FROM search_runs WHERE tenant_id = :t AND connection_id = :c AND source_sha256 = :s AND deleted_at IS NULL"),
                            {"t": tid, "c": c["connection_id"], "s": sha}).first():
                raise ContentError(409, "FILE_KNOWN", "This file is there already.")
            i, n = uuid.uuid4(), len(got.rows)
            conn.execute(text(
                "INSERT INTO search_runs (run_id, connection_id, tenant_id, brand_id, kind, outcome, message, rows_received, rows_new, period_start,"
                " period_end, source_name, source_sha256, exported_on, synthetic, started_by) VALUES (:i, :c, :t, :b, 'upload', 'RECEIVED', :m, :n, :new,"
                " :ps, :pe, :sn, :sh, :e, false, :by)"),
                {"i": i, "c": c["connection_id"], "t": tid, "b": brand, "m": f"{n} row{'' if n == 1 else 's'} read from the file. {got.note or ''}".strip()[:500],
                 "n": n, "new": self._new(conn, tid, c, got.rows), "ps": got.start, "pe": got.end, "sn": name[-200:], "sh": sha, "e": exported_on, "by": p.actor_id})
            self._keep(conn, tid, brand, c, i, got.rows, synthetic=False)
            conn.execute(text("UPDATE search_connectors SET last_success_at = :at, last_outcome = 'RECEIVED', failures = 0 WHERE tenant_id = :t AND"
                              " connection_id = :c"), {"at": min(now, datetime.combine(exported_on, datetime.max.time(), timezone.utc)) if not c[
                                  "last_success_at"] or c["last_success_at"].date() <= exported_on else c["last_success_at"], "t": tid, "c": c["connection_id"]})
            self.audit(conn, p, tid, brand, "search.file_uploaded", connection_id, {"file_sha256": sha, "rows": n, "exported_on": exported_on.isoformat()})
            return self._view(conn, p, tid, brand)

    @staticmethod
    def _new(conn: Connection, tid: str, c: dict[str, Any], rows: list[Row]) -> int:
        keys = {r.key(c["connector_id"]) for r in rows}
        known = conn.execute(text("SELECT count(*) FROM search_observations WHERE tenant_id = :t AND connection_id = :c AND row_key = ANY(:k)"),
                             {"t": tid, "c": c["connection_id"], "k": list(keys)}).scalar_one()
        return len(keys) - int(known)

    @staticmethod
    def _keep(conn: Connection, tid: str, brand: str, c: dict[str, Any], run_id: uuid.UUID, rows: list[Row], *, synthetic: bool) -> None:
        if rows:
            conn.execute(text(
                "INSERT INTO search_observations (observation_id, run_id, connection_id, tenant_id, brand_id, kind, observed_on, subject, figures, row_key,"
                " synthetic) VALUES (:i, :r, :c, :t, :b, :k, :o, CAST(:s AS jsonb), CAST(:f AS jsonb), :rk, :sy) ON CONFLICT (tenant_id, connection_id,"
                " row_key) DO NOTHING"),
                [{"i": uuid.uuid4(), "r": run_id, "c": c["connection_id"], "t": tid, "b": brand, "k": x.kind, "o": x.observed_on,
                  "s": json.dumps(x.subject, ensure_ascii=False), "f": json.dumps(x.figures, ensure_ascii=False), "rk": x.key(c["connector_id"]),
                  "sy": synthetic} for x in rows])

    def delete_upload(self, p: Principal, connection_id: str, run_id: str) -> dict[str, Any]:
        """A wrong file: its rows go, the line in the history stays with who removed it."""
        self.require(p, TEAM)
        tid, brand = self._where(p, connection_id)
        with self.db.scoped(tid, brand) as conn:
            c = self._load(conn, tid, connection_id, lock=True)
            n = conn.execute(text("UPDATE search_runs SET deleted_by = :by, deleted_at = clock_timestamp() WHERE tenant_id = :t AND connection_id = :c AND"
                                  " run_id = :r AND kind = 'upload' AND deleted_at IS NULL"),
                             {"by": p.actor_id, "t": tid, "c": c["connection_id"], "r": uid(run_id, "file")}).rowcount
            if not n:
                raise ContentError(404, "NOT_FOUND", "file not found")
            gone = conn.execute(text("DELETE FROM search_observations WHERE tenant_id = :t AND run_id = :r"), {"t": tid, "r": uid(run_id)}).rowcount
            self.audit(conn, p, tid, brand, "search.file_removed", connection_id, {"run_id": run_id, "rows_removed": gone})
            return self._view(conn, p, tid, brand)

    # ---- asking Google ------------------------------------------------------------------------------------------------------------------
    def _asks(self, conn: Connection, tid: str, s: Source, c: dict[str, Any], pages: list[str], terms: list[str], country: str, language: str) -> list[Ask]:
        if s.unit == "day":
            last = datetime.now(timezone.utc).date() - timedelta(days=LAG_DAYS)
            first = c["cursor_day"] + timedelta(days=1) if c["cursor_day"] else last - timedelta(days=FIRST_DAYS - 1)
            return [Ask(day=first + timedelta(days=n)) for n in range((last - first).days + 1)]
        if s.unit == "terms":
            words = tuple(dict.fromkeys(t.strip() for t in terms if t.strip()))
            if not words:
                raise ContentError(422, "TERMS_MISSING", "Write at least one keyword.")
            return [Ask(terms=words[:50], country=country, language=language)]
        try:
            asked = [own_page(c["site"], x) for x in pages]
        except SourceProblem as e:
            raise ContentError(422, e.code, e.message) from None
        if not asked and not c["site"].startswith("sc-domain:"):
            asked = [c["site"]]
        if not asked:
            raise ContentError(422, "PAGES_MISSING", "Write the address of at least one page.")
        return [Ask(page=x) for x in dict.fromkeys(asked)]

    def fetch(self, p: Principal, connection_id: str, *, pages: list[str], terms: list[str], country: str, language: str) -> dict[str, Any]:
        """Ask Google now. Nothing is sent unless the right is confirmed, every need is there, quota is left and the figures are old."""
        self.require(p, TEAM)
        tid, brand = self._where(p, connection_id)
        now = datetime.now(timezone.utc)
        with self.db.scoped(tid, brand) as conn:
            c = self._load(conn, tid, connection_id, lock=True)
            s = SOURCES[c["connector_id"]]
            self._usable(c)
            if c["state"] != "confirmed":
                raise ContentError(409, "RIGHT_NOT_CONFIRMED", "Another person has to confirm the right first.")
            if missing := next((n for n in self.needs(s, tid, brand) if not n["ok"]), None):
                raise ContentError(409, "CONNECTOR_OFF", f"Nothing was asked. Missing: {missing['what']} Who can change it: {missing['who']}.")
            if c["not_before"] and c["not_before"] > now:
                raise ContentError(409, "WAIT", f"The next try is possible at {c['not_before']:%Y-%m-%d %H:%M} UTC.")
            asks = self._asks(conn, tid, s, c, pages, terms, country, language)
            if not asks or s.unit != "terms" and s.unit != "page" and c["last_success_at"] and now - c["last_success_at"] < timedelta(hours=1):
                raise ContentError(409, "STILL_FRESH", "Google has nothing newer yet.")
            left = c["daily_quota"] - (c["used_today"] if c["used_on"] == now.date() else 0)
            if left <= 0:
                raise ContentError(409, "QUOTA_USED", f"The {c['daily_quota']} requests of today are used. Tomorrow there are new ones.")
            asks = asks[:left]
            conn.execute(text("UPDATE search_connectors SET used_on = :d, used_today = :u, not_before = :n WHERE tenant_id = :t AND connection_id = :c"),
                         {"d": now.date(), "u": c["daily_quota"] - left + len(asks), "n": now + BUSY, "t": tid, "c": c["connection_id"]})
            access = self._access(s, tid, brand)
        got, code, said, asked, synthetic, cursor = [], "RECEIVED", "", 0, False, c["cursor_day"]
        failed = "SOURCE_FAILED"
        try:
            fetcher = self._fetcher()
            for ask in asks:
                adapter = GoogleAdapter(s.key, c["site"], ask, access, fetcher, brand_id=brand, seen=now.date())
                gate = SourceConnectorGateway(registry=self.ways.registry if self.ways.registry is not None else DEFAULT_REGISTRY, real_adapters={s.key: adapter},
                                              record=CR.asker(self.db))
                window = (ask.day or now.date()).isoformat()
                r = gate.fetch(FetchRequest(connector_id=s.key, source_id=str(c["connection_id"]), method="api", window_start_at=window, window_end_at=window), max_attempts=1)
                asked, synthetic = asked + 1, synthetic or adapter.synthetic
                if r.outcome != "FETCHED":
                    code, said = adapter.code if adapter.code != "NOT_ASKED" else "REFUSED", r.reason.split(" after 1 attempt")[0]
                    break
                got += [x["row"] for x in r.records]
                cursor = ask.day or cursor
            failed = code
        finally:
            # also after an unexpected error: what arrived is kept, the failure is on record and the connection is not stuck
            with self.db.scoped(tid, brand) as conn:
                out = self._finish(conn, p, tid, brand, c, got, "RECEIVED" if failed == "RECEIVED" else failed, said, asked, synthetic, cursor)
        return out

    def _finish(self, conn: Connection, p: Principal, tid: str, brand: str, c: dict[str, Any], rows: list[Row], code: str, said: str, asked: int,
                synthetic: bool, cursor: date | None) -> dict[str, Any]:
        from brain_nexus.sandbox.knowledge_collectors import backoff

        ok, now = code == "RECEIVED", datetime.now(timezone.utc)
        have = self._load(conn, tid, c["connection_id"], lock=True)
        if have["state"] == "withdrawn":  # the right ended while Google answered
            rows, ok, code, said = [], False, "RIGHT_WITHDRAWN", "The right was withdrawn meanwhile, so nothing was kept."
        i, days = uuid.uuid4(), [r.observed_on for r in rows]
        arrived = ok or bool(rows)
        message = (f"{len(rows)} row{'' if len(rows) == 1 else 's'} received." if arrived else "") + (f" Then it stopped: {said}" if not ok and arrived else "" if ok else said)
        conn.execute(text(
            "INSERT INTO search_runs (run_id, connection_id, tenant_id, brand_id, kind, outcome, message, rows_received, rows_new, requests, period_start,"
            " period_end, synthetic, started_by) VALUES (:i, :c, :t, :b, 'fetch', :o, :m, :n, :new, :a, :ps, :pe, :sy, :by)"),
            {"i": i, "c": c["connection_id"], "t": tid, "b": brand, "o": code, "m": (message or "Something went wrong here before an answer was read.")[:500],
             "n": len(rows) if arrived else None, "new": self._new(conn, tid, c, rows) if arrived else None, "a": asked, "ps": min(days) if days else None,
             "pe": max(days) if days else None, "sy": synthetic, "by": p.actor_id})
        self._keep(conn, tid, brand, c, i, rows, synthetic=synthetic)
        failures = 0 if ok else have["failures"] + 1
        conn.execute(text("UPDATE search_connectors SET last_outcome = :o, failures = :f, not_before = :n, cursor_day = :cd, last_success_at = CASE WHEN"
                          " :ok THEN clock_timestamp() ELSE last_success_at END WHERE tenant_id = :t AND connection_id = :c"),
                     {"o": code, "f": failures, "n": None if ok else now + backoff(failures), "cd": cursor, "ok": ok, "t": tid, "c": c["connection_id"]})
        self.audit(conn, p, tid, brand, "search.figures_fetched" if ok else "search.fetch_failed", str(c["connection_id"]),
                   {"outcome": code, "requests": asked, "rows": len(rows), "synthetic": synthetic})
        return self._view(conn, p, tid, brand)


__all__ = ["DECIDE", "SearchFigures", "Ways", "access_ref"]

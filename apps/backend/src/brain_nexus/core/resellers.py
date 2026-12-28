"""Own branding for resellers (Mission 45, CA44-V4C24; sandbox, pre-T00). Migration 0111.

A platform administrator records who a reseller is, how the application looks for the people of its clients (name, logo, two colours), the
sender for later, and which client belongs to it from when until when. Nothing is filled in; a client without an assignment sees what it
always saw. The database lets a client read only the look of the reseller it is assigned to (0111).

The logo is an approved logo from the brand assets of the reseller's own client account, and the right to use it is worked out at every look:
when it is taken back or runs out, the written name stands alone at once. The sender is a record: no code sends with it. An assignment is
about the look only. It opens no data of the client to the reseller.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core.access_scope import whole_client
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.contracts import utc_now_ms
from brain_nexus.media.creative.palette import contrast
from brain_nexus.media.creative.references import usable
from brain_nexus.media.rights_records import effective

LIGHTEST = "#233544"  # --surface-lifted, the lightest ground a text stands on (frontend app/globals.css)
ON_BUTTON = "#061c25"  # --on-primary, the text on a button of the main colour
READABLE = 4.5
LOGO = ("SELECT reference_id, title, asset_sha256, verdict, expires_on, archived_at IS NOT NULL AS archived, measured FROM creative_references"
        " WHERE tenant_id = :t AND brand_id = :b AND kind = 'logo'")
OWN = ("SELECT l.reseller_id, l.version, l.shown_name, l.button_colour, l.accent_colour, l.logo_sha256 FROM reseller_clients c JOIN reseller_looks l"
       " ON l.reseller_id = c.reseller_id WHERE c.client_tenant_id = :t ORDER BY l.version DESC LIMIT 1")


def _today() -> date:
    return utc_now_ms().date()


def _held(conn: Connection, tenant: str, brand: str, ref: Any) -> str:
    """Why this logo is not shown; "" when it may be. The claim of the transaction is the logo's own brand."""
    if ref is None:
        return "this logo is not there any more"
    if why := usable(dict(ref), _today()):
        return why
    if ref["verdict"] != "approved":
        return "it was not approved"
    if not ref["asset_sha256"]:
        return "it has no file"
    if effective(conn, tenant, brand, ref["asset_sha256"])["status"] != "CLEARED":
        return "the right to use this file is not cleared"
    return ""


def _source(conn: Connection, reseller: Any, version: int) -> dict[str, Any] | None:
    """Where the logo of a look lies, with the reason that holds it. Leaves the claim on the logo's brand."""
    claim(conn, operator_tenant(), platform=True)
    r = conn.execute(text("SELECT s.home_tenant_id AS tenant, d.home_brand_id AS brand, d.reference_id, l.logo_sha256 AS sha FROM reseller_look_records d"
                          " JOIN resellers s ON s.reseller_id = d.reseller_id JOIN reseller_looks l ON l.reseller_id = d.reseller_id AND"
                          " l.version = d.version WHERE d.reseller_id = :r AND d.version = :v AND d.reference_id IS NOT NULL"),
                     {"r": reseller, "v": version}).mappings().first()
    if r is None or r["tenant"] is None:
        return None
    claim(conn, r["tenant"], r["brand"])
    ref = conn.execute(text(f"{LOGO} AND reference_id = :i"), {"t": r["tenant"], "b": r["brand"], "i": r["reference_id"]}).mappings().first()
    held = _held(conn, r["tenant"], r["brand"], ref)
    if ref is not None and not held and ref["asset_sha256"] != r["sha"]:
        held = "the file behind it was changed"
    reads = ((ref["measured"] or {}).get("logo") or {}).get("reads_on") or {} if ref is not None else {}
    return {**r, "title": ref["title"] if ref is not None else None, "held": held or None, "on_dark": reads.get("dark") is True}


def own_look(db: Any, tenant: str) -> dict[str, Any] | None:
    """How the application looks for the people of this client; None: as always. Names nobody: no reseller, no source, no other client.
    The logo lies in another account, so somebody with chosen brands would not find it: the look is the same for everybody (``whole_client``)."""
    if tenant == operator_tenant():
        return None
    with whole_client(), db.scoped(tenant) as conn:
        r = conn.execute(text(OWN), {"t": tenant}).mappings().first()
        if r is None:
            return None
        logo = _source(conn, r["reseller_id"], r["version"]) if r["logo_sha256"] else None
    shown = logo if logo and not logo["held"] else None
    return {"name": r["shown_name"], "button_colour": r["button_colour"], "accent_colour": r["accent_colour"],
            "logo": {"version": r["version"], "on_dark": shown["on_dark"]} if shown else None}


def own_logo(db: Any, tenant: str) -> tuple[str, str, str]:
    """(tenant, brand, sha256) of the logo this client sees; for the server that reads the file, never for an answer."""
    with whole_client(), db.scoped(tenant) as conn:
        r = conn.execute(text(OWN), {"t": tenant}).mappings().first() if tenant != operator_tenant() else None
        logo = _source(conn, r["reseller_id"], r["version"]) if r and r["logo_sha256"] else None
    if logo is None or logo["held"]:
        raise ClientError(404, "NOT_FOUND", "there is no logo")
    return logo["tenant"], logo["brand"], logo["sha"]


class Resellers:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.store = db, settings, ClientStore(db, settings)

    # ---- reading ---------------------------------------------------------------------------------------------------
    @staticmethod
    def _clients(conn: Connection) -> dict[str, str]:
        claim(conn, operator_tenant(), platform=True)
        out: dict[str, str] = {}
        while True:  # the directory answers with at most 200 at a time
            got = conn.execute(text("SELECT tenant_id, name, display_name FROM platform_client_directory(:op, NULL, NULL, 200, :o)"),
                               {"op": operator_tenant(), "o": len(out)}).mappings().all()
            out |= {r["tenant_id"]: r["display_name"] or r["name"] for r in got}
            if len(got) < 200:
                return out

    def _view(self, conn: Connection) -> dict[str, Any]:
        names, today = self._clients(conn), _today()
        op = {"t": operator_tenant()}
        # nobody else reads these rows: the claim is the operator's here, and the look and the clients are read before it moves to a logo
        found = [row(r) for r in conn.execute(text(
            "SELECT s.reseller_id, s.name, s.home_tenant_id, s.note, s.actor_id, s.at AS recorded_at, l.version, l.shown_name, l.button_colour,"
            " l.accent_colour, l.logo_sha256, l.at AS look_at, d.sender_name, d.sender_address, d.home_brand_id, d.reference_id, d.note AS look_note, d.actor_id AS look_by"
            " FROM resellers s LEFT JOIN LATERAL (SELECT * FROM reseller_looks x WHERE x.reseller_id = s.reseller_id ORDER BY x.version DESC LIMIT 1) l"
            " ON true LEFT JOIN reseller_look_records d ON d.reseller_id = l.reseller_id AND d.version = l.version WHERE s.tenant_id = :t"
            " ORDER BY s.seq"), op).mappings()]
        given: dict[str, list[dict[str, Any]]] = {}
        for r in conn.execute(text(
                "SELECT c.*, a.note, a.actor_id AS assigned_by, e.note AS ended_because, e.actor_id AS ended_by FROM reseller_clients c"
                " LEFT JOIN reseller_client_notes a ON a.assignment_id = c.assignment_id AND a.event = 'assigned'"
                " LEFT JOIN reseller_client_notes e ON e.assignment_id = c.assignment_id AND e.event = 'ended'"
                " WHERE c.tenant_id = :t ORDER BY c.seq DESC LIMIT 2000"), op).mappings():
            state = ("ended" if r["ended_at"] else "over" if r["ends_on"] and r["ends_on"] < today else
                     "planned" if r["starts_on"] > today else "in_force")
            c = row(r)
            given.setdefault(str(r["reseller_id"]), []).append(
                {"assignment_id": str(r["assignment_id"]), "tenant_id": r["client_tenant_id"], "client": names.get(r["client_tenant_id"], r["client_tenant_id"]),
                 "starts_on": r["starts_on"].isoformat(), "ends_on": r["ends_on"].isoformat() if r["ends_on"] else None, "state": state, "note": r["note"],
                 "assigned_by": r["assigned_by"], "ended_at": c["ended_at"], "ended_because": r["ended_because"], "ended_by": r["ended_by"]})
        out = []
        for r in found:
            logo = _source(conn, r["reseller_id"], r["version"]) if r["reference_id"] else None
            out.append({
                "reseller_id": str(r["reseller_id"]), "name": r["name"], "home_tenant_id": r["home_tenant_id"], "home": names.get(r["home_tenant_id"]),
                "note": r["note"], "recorded_by": r["actor_id"], "recorded_at": r["recorded_at"], "clients": given.get(str(r["reseller_id"]), []),
                "look": None if r["version"] is None else {
                    "version": r["version"], "shown_name": r["shown_name"], "button_colour": r["button_colour"], "accent_colour": r["accent_colour"],
                    "logo": None if logo is None else {"brand_id": logo["brand"], "reference_id": str(logo["reference_id"]), "title": logo["title"] or "Logo",
                                                       "held_because": logo["held"]},
                    "sender_name": r["sender_name"], "sender_address": r["sender_address"], "note": r["look_note"], "recorded_by": r["look_by"],
                    "recorded_at": r["look_at"]}})
        return {"resellers": out, "clients": [{"tenant_id": t, "name": n} for t, n in sorted(names.items(), key=lambda x: x[1].casefold())]}

    def view(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            return self._view(conn)

    def logos(self, p: Principal, reseller_id: str) -> list[dict[str, Any]]:
        """The logos of the reseller's own client account, each with the reason when it may not be used."""
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            home = self._one(conn, reseller_id)["home_tenant_id"]
            if home is None:
                return []
            claim(conn, home)
            brands = conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id = :t ORDER BY name, brand_id"), {"t": home}).mappings().all()
            out = []
            for b in brands:
                claim(conn, home, b["brand_id"])
                for r in conn.execute(text(f"{LOGO} AND archived_at IS NULL ORDER BY created_at DESC LIMIT 20"), {"t": home, "b": b["brand_id"]}).mappings().all():
                    out.append({"brand_id": b["brand_id"], "brand": b["name"], "reference_id": str(r["reference_id"]), "title": r["title"],
                                "held_because": _held(conn, home, b["brand_id"], r) or None})
            return out

    # ---- recording -------------------------------------------------------------------------------------------------
    @staticmethod
    def _one(conn: Connection, reseller_id: str) -> dict[str, Any]:
        claim(conn, operator_tenant(), platform=True)
        r = conn.execute(text("SELECT reseller_id, name, home_tenant_id FROM resellers WHERE reseller_id = :r"), {"r": uuid.UUID(reseller_id)}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "there is no such reseller")
        return dict(r)

    def _client(self, conn: Connection, tenant_id: str) -> dict[str, str]:
        names = self._clients(conn)
        if tenant_id not in names:
            raise ClientError(404, "NOT_FOUND", "there is no such client")
        return names

    def _said(self, conn: Connection, p: Principal, what: str, ref: Any, detail: dict[str, Any]) -> dict[str, Any]:
        self.store._audit(conn, operator_tenant(), p.actor_id, f"platform.reseller.{what}", str(ref), detail)
        return self._view(conn)

    def record(self, p: Principal, *, name: str, home_tenant_id: str | None, note: str) -> dict[str, Any]:
        require_platform_admin(p)
        self.store.ensure_operator()
        rid = uuid.uuid4()
        with self.db.scoped(operator_tenant()) as conn:
            if home_tenant_id is not None:
                self._client(conn, home_tenant_id)
            claim(conn, operator_tenant(), platform=True)
            try:
                with conn.begin_nested():
                    conn.execute(text("INSERT INTO resellers (reseller_id, tenant_id, name, home_tenant_id, note, actor_id) VALUES (:r, :t, :n, :h, :w, :by)"),
                                 {"r": rid, "t": operator_tenant(), "n": name.strip(), "h": home_tenant_id, "w": note.strip(), "by": p.actor_id})
            except IntegrityError:
                raise ClientError(409, "RESELLER_NAME_TAKEN", "a reseller with this name is recorded already") from None
            return self._said(conn, p, "recorded", rid, {"name": name, "home": home_tenant_id, "note": note})

    def set_look(self, p: Principal, reseller_id: str, *, shown_name: str, button_colour: str | None, accent_colour: str | None,
                 logo: dict[str, str] | None, sender_name: str | None, sender_address: str | None, expected_version: int, note: str) -> dict[str, Any]:
        """A new version of what the people of its clients see. The version before stays in the records."""
        require_platform_admin(p)
        button, accent = (c.lower() if c else None for c in (button_colour, accent_colour))
        if button and contrast(ON_BUTTON, button) < READABLE:
            raise ClientError(422, "LOOK_COLOUR_NOT_READABLE", "the text on a button cannot be read on this colour: take a lighter one", {"field": "button_colour"})
        if accent and contrast(accent, LIGHTEST) < READABLE:
            raise ClientError(422, "LOOK_COLOUR_NOT_READABLE", "links in this colour cannot be read on the dark pages: take a lighter one", {"field": "accent_colour"})
        with self.db.scoped(operator_tenant()) as conn:
            it = self._one(conn, reseller_id)
            rid, home = it["reseller_id"], it["home_tenant_id"]
            others = {n.strip().casefold() for t, n in self._clients(conn).items() if t != home}
            if {shown_name.strip().casefold(), (sender_name or "").strip().casefold()} & others:
                raise ClientError(422, "LOOK_NAMES_ANOTHER_CLIENT", "this is the name of another client of the platform")
            sha = None
            if logo is not None:
                if home is None:
                    raise ClientError(422, "LOOK_LOGO_NOT_CLEARED", "a logo comes from the brand assets of the reseller's own client account; none is recorded")
                claim(conn, home, logo["brand_id"])
                ref = conn.execute(text(f"{LOGO} AND reference_id = :i"), {"t": home, "b": logo["brand_id"], "i": uuid.UUID(logo["reference_id"])}).mappings().first()
                if ref is None:
                    raise ClientError(404, "NOT_FOUND", "there is no such logo")
                if why := _held(conn, home, logo["brand_id"], ref):
                    raise ClientError(422, "LOOK_LOGO_NOT_CLEARED", f"this logo cannot be used: {why}", {"because": why})
                sha = ref["asset_sha256"]
            claim(conn, operator_tenant(), platform=True)
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"reseller-look:{rid}"})
            now = conn.execute(text("SELECT coalesce(max(version), 0) FROM reseller_looks WHERE reseller_id = :r"), {"r": rid}).scalar_one()
            if now != expected_version:
                raise ClientError(409, "RESELLER_LOOK_MOVED_ON", "somebody changed this look in the meantime", {"version": now})
            conn.execute(text("INSERT INTO reseller_looks (reseller_id, version, tenant_id, shown_name, button_colour, accent_colour, logo_sha256)"
                              " VALUES (:r, :v, :t, :n, :b, :a, :s)"),
                         {"r": rid, "v": now + 1, "t": operator_tenant(), "n": shown_name.strip(), "b": button, "a": accent, "s": sha})
            conn.execute(text("INSERT INTO reseller_look_records (reseller_id, version, tenant_id, sender_name, sender_address, home_brand_id, reference_id, note,"
                              " actor_id) VALUES (:r, :v, :t, :sn, :sa, :hb, :i, :w, :by)"),
                         {"r": rid, "v": now + 1, "t": operator_tenant(), "sn": (sender_name or "").strip() or None, "sa": (sender_address or "").strip() or None,
                          "hb": logo["brand_id"] if logo else None, "i": uuid.UUID(logo["reference_id"]) if logo else None, "w": note.strip(), "by": p.actor_id})
            return self._said(conn, p, "look", rid, {"version": now + 1, "shown_name": shown_name, "logo": sha, "note": note})

    def assign(self, p: Principal, reseller_id: str, *, tenant_id: str, starts_on: date, ends_on: date | None, note: str) -> dict[str, Any]:
        require_platform_admin(p)
        if ends_on is not None and ends_on < max(starts_on, _today()):
            raise ClientError(422, "VALIDATION_FAILED", "the last day lies before the first one, or in the past")
        aid = uuid.uuid4()
        with self.db.scoped(operator_tenant()) as conn:
            it = self._one(conn, reseller_id)
            self._client(conn, tenant_id)
            try:
                with conn.begin_nested():
                    conn.execute(text("INSERT INTO reseller_clients (assignment_id, tenant_id, client_tenant_id, reseller_id, starts_on, ends_on)"
                                      " VALUES (:a, :t, :c, :r, :s, :e)"),
                                 {"a": aid, "t": operator_tenant(), "c": tenant_id, "r": it["reseller_id"], "s": starts_on, "e": ends_on})
            except IntegrityError:
                raise ClientError(409, "CLIENT_HAS_RESELLER", "this client belongs to a reseller in that time; end that first") from None
            self._note(conn, p, aid, "assigned", note)
            return self._said(conn, p, "client_assigned", it["reseller_id"], {"client": tenant_id, "from": str(starts_on), "until": str(ends_on or ""), "note": note})

    def end(self, p: Principal, reseller_id: str, assignment_id: str, *, note: str) -> dict[str, Any]:
        """At once: the people of the client see the application as it always was."""
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            it, aid = self._one(conn, reseller_id), uuid.UUID(assignment_id)
            r = conn.execute(text("SELECT client_tenant_id, ended_at FROM reseller_clients WHERE assignment_id = :a AND reseller_id = :r FOR UPDATE"),
                             {"a": aid, "r": it["reseller_id"]}).mappings().first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "there is no such assignment")
            if r["ended_at"] is not None:
                raise ClientError(409, "RESELLER_CLIENT_ENDED", "this assignment was ended already")
            conn.execute(text("UPDATE reseller_clients SET ended_at = clock_timestamp() WHERE assignment_id = :a"), {"a": aid})
            self._note(conn, p, aid, "ended", note)
            return self._said(conn, p, "client_ended", it["reseller_id"], {"client": r["client_tenant_id"], "note": note})

    @staticmethod
    def _note(conn: Connection, p: Principal, aid: uuid.UUID, event: str, note: str) -> None:
        conn.execute(text("INSERT INTO reseller_client_notes (assignment_id, tenant_id, event, note, actor_id) VALUES (:a, :t, :e, :n, :by)"),
                     {"a": aid, "t": operator_tenant(), "e": event, "n": note.strip(), "by": p.actor_id})


__all__ = ["Resellers", "own_logo", "own_look"]

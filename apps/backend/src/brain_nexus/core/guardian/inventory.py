"""Inventory of what ends or must be renewed (Mission 45, T25; sandbox, pre-T00). Migration 0069.

A person enters each entry with its owner, the real end date and a proof. A date is never guessed: an unknown one is stored
as unknown and shown as a warning. A later end date needs a new proof (``renew``), so a notice stays until then. A secret is
named (the setting or the vault reference), never entered: text that looks like one is refused.

What an entry blocks after its end is stored beside it with the first blocked day (``guardian_asset_blocks``), so it takes
effect by the date, also when no check runs. ``blocked`` is the one question the gates ask.

Who: a platform administrator for the platform's own entries (they may block everybody), a client's administrator for the
client's (they block that client only). Nothing here buys, renews or pays anything.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import (ClientError, ClientStore, is_platform_admin, operator_tenant, require_client_admin, row)
from brain_nexus.core.guardian import SYSTEM
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.redaction import redact

SOURCE = "renewal"
STEPS = (1, 3, 7, 15, 30)  # days before the end, each with its own notice
RAN_OUT = "DEPENDENCY_RAN_OUT"
FIELDS = ("vendor", "owner_name", "secret_name", "auto_renew", "payment", "blocks_level", "blocks_key")
EVERYONE = ("global", "platform", "provider")
CLIENT_LEVELS = ("tenant", "brand", "platform", "provider", "destination")
SECRET_NAME = re.compile(r"^([A-Z][A-Z0-9_]{2,79}|vault://[A-Za-z0-9/_.-]{3,200})$")

# What this installation can depend on. The name of a setting, never its value.
KNOWN: tuple[dict[str, Any], ...] = (
    {"kind": "provider_subscription", "name": "OpenAI account", "secret_name": "OPENAI_API_KEY", "blocks": ("provider", "openai")},
    {"kind": "provider_subscription", "name": "ElevenLabs plan", "secret_name": "ELEVENLABS_API_KEY", "blocks": ("provider", "elevenlabs")},
    {"kind": "provider_subscription", "name": "HeyGen plan", "secret_name": "HEYGEN_API_KEY", "blocks": ("provider", "heygen")},
    {"kind": "storage", "name": "Cloudinary media storage", "secret_name": "CLOUDINARY_API_SECRET", "blocks": None},
    {"kind": "credential", "name": "Google client for YouTube", "secret_name": "GOOGLE_CLIENT_SECRET", "blocks": ("platform", "youtube")},
    {"kind": "credential", "name": "Key of the token vault", "secret_name": "BN_YOUTUBE_TOKEN_KEY", "blocks": None},
    {"kind": "credential", "name": "Key of the audit chain", "secret_name": "BN_PROTO_AUDIT_HMAC_KEY", "blocks": None},
    {"kind": "host", "name": "Application server", "secret_name": None, "blocks": None},
    {"kind": "host", "name": "Database server", "secret_name": None, "blocks": None},
    {"kind": "host", "name": "Server of the independent watchdog", "secret_name": None, "blocks": None},
    {"kind": "domain", "name": "Domain of the application", "secret_name": None, "blocks": None},
    {"kind": "dns_cdn", "name": "Name service of the domain", "secret_name": None, "blocks": None},
    {"kind": "certificate", "name": "Certificate of the application address", "secret_name": None, "blocks": None},
    {"kind": "storage", "name": "Object storage", "secret_name": None, "blocks": None},
    {"kind": "backup", "name": "Backup storage away from the server", "secret_name": None, "blocks": None},
    {"kind": "notification", "name": "Receiver of the alerts", "secret_name": None, "blocks": None},
    {"kind": "sign_in_grant", "name": "Sign-in service", "secret_name": None, "blocks": None},
)


def today(now: datetime | None = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()


def status_of(a: dict[str, Any], day: date) -> tuple[str, int | None]:
    """(status, days left). ``ends_on`` is the last day it works."""
    if a["end_known"] == "unknown":
        return "unknown", None
    if a["end_known"] == "no_end":
        return ("payment_failing" if a["payment"] == "failing" else "no_end"), None
    end = a["ends_on"] if isinstance(a["ends_on"], date) else date.fromisoformat(a["ends_on"])
    left = (end - day).days
    if left < 0:
        return "ran_out", left
    if a["payment"] == "failing":
        return "payment_failing", left
    return ("ends_soon" if left <= STEPS[-1] else "ok"), left


def finding(a: dict[str, Any], day: date) -> AL.Finding | None:
    """The notice of one entry today, or none."""
    status, left = status_of(a, day)
    if status in ("ok", "no_end"):
        return None
    name, what = a["name"], a["kind"].replace("_", " ")
    own = f"Owner: {a['owner_name']}."
    renew = {"yes": "Automatic renewal is set, but that is no proof that it happened.", "no": "It does not renew by itself.",
             "unknown": "Nobody recorded whether it renews by itself."}[a["auto_renew"]]
    act = "Renew it with the vendor, then record the new end date with its proof."
    stop = "What depends on it is stopped." if a["blocks_level"] else ""
    if status == "ran_out":
        sev, level, title = "critical", "ran_out", f"{name} ran out on {a['ends_on']}"
        detail = " ".join(x for x in (f"This {what} ended {-left} day(s) ago.", stop, own) if x)
    elif status == "payment_failing":
        sev, level, title = "critical", "payment_failing", f"The payment for {name} fails"
        detail, act = f"It was recorded as failing. {own}", "Correct the payment with the vendor, then change the entry."
    elif status == "unknown":
        sev, level, title = "warning", "unknown", f"Nobody knows when {name} ends"
        detail, act = f"This {what} has no end date in the inventory. {own}", "Look it up in the contract and record it with its proof."
    else:
        step = next(s for s in STEPS if left <= s)
        sev, level = ("critical" if step <= 3 else "warning"), f"{step}d"
        title = f"{name} ends " + ("today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days")
        detail = f"This {what} works until {a['ends_on']}. {renew} {own}"
    return AL.Finding(SOURCE, f"renewal.{status}", f"renewal:{a['asset_id']}", sev, title, detail, act,
                      "/platform/guardian/renewals", "guardian_asset", str(a["asset_id"]), a["brand_id"], level)


def blocked(conn: Connection, tenant: str, brand: str | None, *, platform: str | None = None, provider: str | None = None,
            destinations: list[str] | None = None, day: date | None = None) -> str | None:
    """The code of a refusal when something this work depends on ran out; ``None`` = go on. Asked inside the caller's
    transaction, under the client's own claim."""
    return RAN_OUT if conn.execute(text(
        "SELECT 1 FROM guardian_asset_blocks WHERE starts_on <= :d AND (tenant_id = :t OR everyone) AND"
        " ((level = 'global') OR (level = 'tenant' AND key = :t) OR (level = 'brand' AND key = :b) OR"
        " (level = 'platform' AND key = :pl) OR (level = 'provider' AND key = :pr) OR"
        " (level = 'destination' AND key = ANY(:u))) LIMIT 1"),
        {"d": day or today(), "t": tenant, "b": brand, "pl": platform, "pr": provider, "u": destinations or []}).first() else None


class Inventory:
    def __init__(self, db: Any, settings: Any):
        self.db, self.store = db, ClientStore(db, settings)

    # ---- who -------------------------------------------------------------------------------------------------
    def _tenant(self, p: Principal, tenant_id: str | None, *, write: bool) -> str:
        t = tenant_id or (operator_tenant() if is_platform_admin(p) else p.scope.tenant_id)
        if is_platform_admin(p):
            return t
        if t != p.scope.tenant_id:
            raise ClientError(403, "SCOPE_DENIED", "client is outside the authenticated scope")
        if write:
            require_client_admin(p, t)
        return t

    # ---- values ----------------------------------------------------------------------------------------------
    @staticmethod
    def _clean(v: dict[str, Any]) -> dict[str, Any]:
        for k in ("name", "vendor", "owner_name", "proof"):
            if v.get(k) and redact(v[k]) != v[k]:
                raise ClientError(422, "SECRET_REFUSED", f"{k} looks like it contains a key or a password; enter only its name")
        if v.get("secret_name") and (not SECRET_NAME.match(v["secret_name"]) or redact(v["secret_name"]) != v["secret_name"]):
            raise ClientError(422, "SECRET_REFUSED", "enter the name of the setting or the vault reference, never the key itself")
        return v

    def _blocks(self, conn: Connection, tenant: str, level: str | None, key: str | None) -> tuple[str | None, str | None]:
        if level is None:
            return None, None
        if level not in (EVERYONE if tenant == operator_tenant() else CLIENT_LEVELS):
            raise ClientError(422, "VALIDATION_FAILED", "this entry cannot block that: the platform's entries block everything, a"
                              " platform or a provider for everybody; a client's entries block that client only")
        key = "*" if level == "global" else tenant if level == "tenant" else (key or "").strip()
        if not key:
            raise ClientError(422, "VALIDATION_FAILED", "say what it blocks")
        if level == "brand" and conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b"),
                                             {"t": tenant, "b": key}).first() is None:
            raise ClientError(404, "NOT_FOUND", "brand not found")
        return level, key

    @staticmethod
    def _end(end_known: str, ends_on: date | None, proof_on: date) -> None:
        if (end_known == "date") != (ends_on is not None):
            raise ClientError(422, "VALIDATION_FAILED", "give the end date, or say that there is none or that nobody knows it")
        if proof_on > today() + timedelta(days=1):
            raise ClientError(422, "VALIDATION_FAILED", "the proof cannot be of a later day")

    @staticmethod
    def _block_row(conn: Connection, a: dict[str, Any], *, insert: bool = False) -> None:
        end = a["ends_on"] if a["end_known"] == "date" and a["retired_at"] is None else None
        v = {"a": a["asset_id"], "t": a["tenant_id"], "l": a["blocks_level"] or "tenant", "k": a["blocks_key"] or a["tenant_id"],
             "s": end + timedelta(days=1) if end is not None and a["blocks_level"] else None,
             "e": a["tenant_id"] == operator_tenant() and a["blocks_level"] is not None}
        if insert:
            conn.execute(text("INSERT INTO guardian_asset_blocks (asset_id, tenant_id, level, key, everyone, starts_on)"
                              " VALUES (:a, :t, :l, :k, :e, :s)"), v)
        else:
            conn.execute(text("UPDATE guardian_asset_blocks SET level=:l, key=:k, everyone=:e, starts_on=:s,"
                              " updated_at=clock_timestamp() WHERE asset_id=:a"), v)

    def _event(self, conn: Connection, a: dict[str, Any], event: str, actor: str, detail: dict[str, Any]) -> None:
        conn.execute(text("INSERT INTO guardian_asset_events (tenant_id, asset_id, event, detail, actor) VALUES (:t, :a, :e,"
                          " CAST(:d AS jsonb), :by)"), {"t": a["tenant_id"], "a": a["asset_id"], "e": event, "by": actor,
                                                       "d": json.dumps(detail, default=str)})
        self.store._audit(conn, a["tenant_id"], actor, f"guardian.asset_{event}", str(a["asset_id"]),
                          json.loads(json.dumps({"name": a["name"], "kind": a["kind"], **detail}, default=str)))

    def _judge(self, conn: Connection, a: dict[str, Any], actor: str) -> None:
        f = finding(a, today()) if a["retired_at"] is None else None
        if f is None:
            AL.resolve(conn, a["tenant_id"], f"renewal:{a['asset_id']}", "the entry has a new end date with its proof"
                       if a["retired_at"] is None else "the entry was taken out of use", actor)
        else:
            AL.raise_alert(conn, a["tenant_id"], f)

    def _row(self, conn: Connection, tenant: str, asset_id: str, *, version: int | None = None) -> dict[str, Any]:
        r = conn.execute(text("SELECT * FROM guardian_assets WHERE tenant_id=:t AND asset_id=:a FOR UPDATE"),
                         {"t": tenant, "a": uuid.UUID(asset_id)}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "entry not found")
        if version is not None and r["retired_at"] is not None:
            raise ClientError(409, "RETIRED", "this entry is out of use")
        if version is not None and int(r["version"]) != version:
            raise ClientError(409, "VERSION_CONFLICT", "somebody changed this entry; load it again")
        return dict(r)

    # ---- actions ---------------------------------------------------------------------------------------------
    def add(self, p: Principal, tenant_id: str | None, body: dict[str, Any]) -> dict[str, Any]:
        t = self._tenant(p, tenant_id, write=True)
        v = self._clean({**body, "brand_id": body.get("brand_id")})
        self._end(v["end_known"], v.get("ends_on"), v["proof_on"])
        if t == operator_tenant():
            self.store.ensure_operator()
        with self.db.scoped(t) as conn:
            lv, key = self._blocks(conn, t, v.get("blocks_level"), v.get("blocks_key"))
            if v["brand_id"] and conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b"),
                                              {"t": t, "b": v["brand_id"]}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            try:
                with conn.begin_nested():
                    a = dict(conn.execute(text(
                        "INSERT INTO guardian_assets (tenant_id, brand_id, kind, name, vendor, owner_name, secret_name, end_known,"
                        " ends_on, auto_renew, payment, proof, proof_on, blocks_level, blocks_key, created_by) VALUES (:t, :b, :k,"
                        " :n, :v, :o, :sn, :ek, :eo, :ar, :py, :pr, :po, :bl, :bk, :by) RETURNING *"),
                        {"t": t, "b": v["brand_id"], "k": v["kind"], "n": v["name"].strip(), "v": v.get("vendor"),
                         "o": v["owner_name"].strip(), "sn": v.get("secret_name"), "ek": v["end_known"], "eo": v.get("ends_on"),
                         "ar": v.get("auto_renew", "unknown"), "py": v.get("payment", "unknown"), "pr": v["proof"].strip(),
                         "po": v["proof_on"], "bl": lv, "bk": key, "by": p.actor_id}).mappings().one())
            except IntegrityError:
                raise ClientError(409, "ALREADY_THERE", "the inventory has an entry of this kind and name") from None
            self._block_row(conn, a, insert=True)
            self._event(conn, a, "added", p.actor_id, {"end_known": a["end_known"], "ends_on": a["ends_on"], "proof": a["proof"],
                                                       "proof_on": a["proof_on"]})
            self._judge(conn, a, p.actor_id)
            return self.view(a)

    def change(self, p: Principal, tenant_id: str | None, asset_id: str, body: dict[str, Any], version: int) -> dict[str, Any]:
        """Everything but the end date."""
        t = self._tenant(p, tenant_id, write=True)
        v = self._clean({k: body[k] for k in FIELDS if k in body})
        with self.db.scoped(t) as conn:
            a = self._row(conn, t, asset_id, version=version)
            new = {k: v.get(k, a[k]) for k in FIELDS}
            if status_of(a, today())[0] == "ran_out" and (new["blocks_level"], new["blocks_key"]) != (a["blocks_level"], a["blocks_key"]):
                raise ClientError(409, "RAN_OUT", "this entry ran out: record its renewal first, then change what it blocks")
            new["blocks_level"], new["blocks_key"] = self._blocks(conn, t, new["blocks_level"], new["blocks_key"])
            a = dict(conn.execute(text(
                "UPDATE guardian_assets SET " + ", ".join(f"{k}=:{k}" for k in FIELDS) + ", version=version+1,"
                " updated_at=clock_timestamp() WHERE asset_id=:a RETURNING *"), {**new, "a": a["asset_id"]}).mappings().one())
            self._block_row(conn, a)
            self._event(conn, a, "changed", p.actor_id, {k: a[k] for k in v})
            self._judge(conn, a, p.actor_id)
            return self.view(a)

    def renew(self, p: Principal, tenant_id: str | None, asset_id: str, *, end_known: str, ends_on: date | None, proof: str,
              proof_on: date, version: int) -> dict[str, Any]:
        """Record what the contract, the vendor's page or the invoice says now. The one way to move the end date."""
        t = self._tenant(p, tenant_id, write=True)
        self._clean({"proof": proof})
        self._end(end_known, ends_on, proof_on)
        with self.db.scoped(t) as conn:
            a = self._row(conn, t, asset_id, version=version)
            if status_of(a, today())[0] == "ran_out" and end_known == "unknown":
                raise ClientError(409, "RAN_OUT", "this entry ran out: only a new end date with its proof ends that")
            return self.view(self._moved(conn, a, end_known, ends_on, proof.strip(), proof_on, p.actor_id))

    def _moved(self, conn: Connection, a: dict[str, Any], end_known: str, ends_on: date | None, proof: str, proof_on: date,
               actor: str) -> dict[str, Any]:
        before = {"end_known": a["end_known"], "ends_on": a["ends_on"], "proof": a["proof"]}
        later = end_known == "no_end" or (ends_on is not None and (a["ends_on"] is None or ends_on > a["ends_on"]))
        a = dict(conn.execute(text(
            "UPDATE guardian_assets SET end_known=:k, ends_on=:e, proof=:p, proof_on=:po, payment = CASE WHEN :later AND payment ="
            " 'failing' THEN 'ok' ELSE payment END, version=version+1, updated_at=clock_timestamp() WHERE asset_id=:a RETURNING *"),
            {"k": end_known, "e": ends_on, "p": proof, "po": proof_on, "later": later, "a": a["asset_id"]}).mappings().one())
        self._block_row(conn, a)
        self._event(conn, a, "renewed" if later else "changed", actor,
                    {"before": before, "end_known": end_known, "ends_on": ends_on, "proof": proof, "proof_on": proof_on})
        self._judge(conn, a, actor)
        return a

    def retire(self, p: Principal, tenant_id: str | None, asset_id: str, reason: str, version: int) -> dict[str, Any]:
        t = self._tenant(p, tenant_id, write=True)
        self._clean({"proof": reason})
        with self.db.scoped(t) as conn:
            a = self._row(conn, t, asset_id, version=version)
            a = dict(conn.execute(text("UPDATE guardian_assets SET retired_at=clock_timestamp(), version=version+1,"
                                       " updated_at=clock_timestamp() WHERE asset_id=:a RETURNING *"),
                                  {"a": a["asset_id"]}).mappings().one())
            self._block_row(conn, a)
            self._event(conn, a, "retired", p.actor_id, {"reason": reason})
            self._judge(conn, a, p.actor_id)
            return self.view(a)

    # ---- reads -----------------------------------------------------------------------------------------------
    @staticmethod
    def view(a: dict[str, Any], day: date | None = None) -> dict[str, Any]:
        status, left = status_of(a, day or today())
        return {**row(a), "status": "retired" if a["retired_at"] is not None else status, "days_left": left,
                "blocks_now": bool(status == "ran_out" and a["blocks_level"] and a["retired_at"] is None)}

    def _own(self, tenant: str) -> list[dict[str, Any]]:
        with self.db.scoped(tenant) as conn:
            return [dict(r) for r in conn.execute(text(
                "SELECT * FROM guardian_assets WHERE tenant_id=:t AND retired_at IS NULL ORDER BY ends_on NULLS FIRST, name"
                " LIMIT 1000"), {"t": tenant}).mappings()]

    def list(self, p: Principal, tenant_id: str | None = None) -> dict[str, Any]:
        """A platform administrator without a named client gets the platform's own entries and those of every client."""
        t = self._tenant(p, tenant_id, write=False)
        everybody = is_platform_admin(p) and tenant_id is None
        items = [a for x in ([operator_tenant(), *self.store.tenant_ids()] if everybody else [t]) for a in self._own(x)]
        if p.scope.brand_id is not None:
            items = [a for a in items if a["brand_id"] in (None, p.scope.brand_id)]
        have = {(a["kind"], a["name"].strip().lower()) for a in items} | {a["secret_name"] for a in items if a["secret_name"]}
        missing = [{"kind": k["kind"], "name": k["name"], "secret_name": k["secret_name"],
                    "blocks_level": k["blocks"][0] if k["blocks"] else None, "blocks_key": k["blocks"][1] if k["blocks"] else None}
                   for k in KNOWN if (k["kind"], k["name"].lower()) not in have and (k["secret_name"] not in have or not k["secret_name"])
                   ] if t == operator_tenant() else []
        out = [self.view(a) for a in items]
        order = {"ran_out": 0, "payment_failing": 1, "ends_soon": 2, "unknown": 3}
        out.sort(key=lambda a: (order.get(a["status"], 4), a["days_left"] if a["days_left"] is not None else 10**6, a["name"]))
        return {"items": out, "not_listed": missing, "steps": sorted(STEPS, reverse=True)}

    def history(self, p: Principal, tenant_id: str | None, asset_id: str) -> dict[str, Any]:
        t = self._tenant(p, tenant_id, write=False)
        with self.db.scoped(t) as conn:
            a = conn.execute(text("SELECT * FROM guardian_assets WHERE tenant_id=:t AND asset_id=:a"),
                             {"t": t, "a": uuid.UUID(asset_id)}).mappings().first()
            if a is None or (p.scope.brand_id and a["brand_id"] not in (None, p.scope.brand_id)):
                raise ClientError(404, "NOT_FOUND", "entry not found")
            ev = [row(e) for e in conn.execute(text("SELECT event, detail, actor, at FROM guardian_asset_events WHERE tenant_id=:t"
                                                    " AND asset_id=:a ORDER BY seq DESC LIMIT 200"),
                                               {"t": t, "a": uuid.UUID(asset_id)}).mappings()]
        return {**self.view(dict(a)), "events": ev}

    # ---- the daily check -------------------------------------------------------------------------------------
    def check(self, tenant: str, now: datetime | None = None) -> dict[str, int]:
        """Every entry of one client. A certificate whose end was measured at its address since takes that date."""
        day = today(now)
        with self.db.scoped(tenant) as conn:
            items = [dict(r) for r in conn.execute(text("SELECT * FROM guardian_assets WHERE tenant_id=:t AND retired_at IS NULL"
                                                        " FOR UPDATE"), {"t": tenant}).mappings()]
            for i, a in enumerate(items):
                if a["kind"] == "certificate" and (m := self._measured(conn, tenant, a)) is not None and (
                        a["ends_on"] is None or m > a["ends_on"]):
                    items[i] = self._moved(conn, a, "date", m, "measured at the address itself", day, SYSTEM)
            return AL.settle(conn, tenant, SOURCE, [f for a in items if (f := finding(a, day)) is not None],
                             how="the entry no longer needs a notice")

    @staticmethod
    def _measured(conn: Connection, tenant: str, a: dict[str, Any]) -> date | None:
        """The certificate of the address the entry is named after (``name`` is a host name)."""
        v = conn.execute(text(
            "SELECT certificate_ends_at FROM guardian_destination_checks WHERE tenant_id=:t AND result='healthy' AND NOT stand_in"
            " AND certificate_ends_at IS NOT NULL AND final_host = lower(:h) ORDER BY seq DESC LIMIT 1"),
            {"t": tenant, "h": a["name"].strip()}).scalar()
        return v.astimezone(timezone.utc).date() if v is not None else None


__all__ = ["Inventory", "KNOWN", "RAN_OUT", "blocked", "finding", "status_of"]

"""Two people open real AI content on a server, in the application (Mission 45, PROPOSED ADR-0078; beyond RC4, pre-T00). Migration 0125.

* A **Super Admin** approves: this server, the most for each provider and for all together, the confirmed price list, an end date.
* A **reviewer** (role financial reviewer or release reviewer in the platform's own organization, never the same person) compares the prices with
  the pages of the providers and confirms exactly this approval, or does not.
* Either of them, or any Super Admin, **ends** it at once.

It is in force only while both are there, for the same values, not ended and not over, with the same price list and the same ``SAFEGUARDS``. The
database decides that (``generation_activation_problems``), at each question about money and again at each order. It approves no budget of a client
and orders nothing. A normal update of the application keeps it.

``SAFEGUARDS`` is raised by hand when the rules about money change so much that people have to look again. A test pins the content of
``SAFEGUARD_FILES`` to it, so that nobody changes them without deciding this.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

SAFEGUARDS = 1
SAFEGUARD_FILES = ("migrations/versions/0062_client_spending.py", "migrations/versions/0125_generation_activation.py",
                   "migrations/versions/0128_spending_budgets.py", "src/brain_nexus/config/generation_worker.py", "src/brain_nexus/connectors/client_spend.py",
                   "src/brain_nexus/core/generation_activation.py", "src/brain_nexus/core/provider_prices.py", "src/brain_nexus/core/spending_budgets.py",
                   "src/brain_nexus/media/client_spending.py")
MAX_DAYS = 3660  # an end date is a choice (PROPOSED ADR-0079); this is only the longest one the form takes
MAX_PROVIDER, MAX_TOTAL = 500_000_000, 1_500_000_000  # the database refuses more (0125)
PROVIDERS = ("openai", "elevenlabs", "heygen")
REVIEWER_ROLES = frozenset({"financial_reviewer", "release_reviewer"})
PAGES = {"openai": "https://developers.openai.com/api/docs/pricing", "elevenlabs": "https://elevenlabs.io/pricing/api",
         "heygen": "https://www.heygen.com/api-pricing"}
OWNER_STATEMENT = ("I approve that this server orders real AI content from OpenAI, ElevenLabs and HeyGen up to these amounts. I know that every "
                   "order costs money, that each client still needs its own budget, and that another person has to confirm this.")
REVIEW_STATEMENT = ("I am not the person who approved this. I wrote neither this software nor the price list. I have checked every point above "
                    "myself, and I confirm this approval.")
CHECKS = (
    ("prices", "I compared every price in the list with the page of the provider or its account, and none is lower than the real price."),
    ("ceilings", "The amounts are what the owner really wants to spend at most, and the person who approved them is allowed to decide that."),
    ("clients", "I know that a client orders nothing without its own budget, and that every order is reserved before it is sent."),
    ("stop", "I know where this can be ended at once, and whom I tell when something looks wrong."),
)


def _over(a: Mapping[str, Any], now: datetime) -> bool:
    return a["expires_at"] is not None and a["expires_at"] <= now


def server(settings: Any) -> str | None:
    """``staging`` or ``production``; ``None`` on a development computer and in tests. Any doubt is a server that nobody opened."""
    from brain_nexus.config.environment import DEPLOYED, ConfigError, canonical_env

    try:
        names = [canonical_env(x) for x in (os.environ.get("BN_ENV"), settings.env)]
    except ConfigError:
        return "unknown"
    return next((n for n in names if n in DEPLOYED), None)


def price_list(environ: Mapping[str, str] | None = None) -> str | None:
    """The digest of the price list this program reads, as the gateway names it. ``None``: there is none."""
    from brain_nexus.connectors.provider_setup import provider_config_path

    try:
        return hashlib.sha256(provider_config_path(environ).read_bytes()).hexdigest()
    except OSError:
        return None


def claim(conn: Connection, settings: Any, config_sha256: str | None) -> str | None:
    """Tell the database for this transaction which server asks and with which price list. Without it the limits of a development computer apply."""
    from brain_nexus.core.clients import operator_tenant

    env = server(settings)
    conn.execute(text("SELECT set_config('app.generation_server', :v, true), set_config('app.price_list', :c, true),"
                      " set_config('app.price_providers', '', true)"),
                 {"v": f"{env}|{SAFEGUARDS}|{config_sha256 or ''}|{operator_tenant()}" if env else "", "c": config_sha256 or ""})
    return env


def state(conn: Connection, settings: Any, config_sha256: str | None) -> dict[str, Any]:
    """``why``: every reason why this server makes no real content now; the ceilings of the approval in force. Asks as whoever asks."""
    claim(conn, settings, config_sha256)
    return dict(conn.execute(text("SELECT * FROM generation_activation_problems()")).mappings().one())


def _name(v: str) -> str:
    return " ".join(v.split())


class GenerationActivation:
    """``gateway``: how the configured gateway is made; it is asked for the price list, never for an order."""

    def __init__(self, svc: Any, gateway: Any = None):
        from brain_nexus.core.clients import ClientStore

        self.svc, self.db, self.settings, self._gateway = svc, svc.db, svc.settings, gateway
        self._clients = ClientStore(svc.db, svc.settings)

    def gateway(self) -> Any:
        from brain_nexus.connectors.provider_gateway import ProviderGateway
        from brain_nexus.connectors.provider_setup import configure_gateway

        return self._gateway() if self._gateway is not None else configure_gateway(ProviderGateway(self.db, self.settings))

    # ---- who -------------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _part(p: Any) -> str:
        """``owner`` or ``reviewer``; everybody else is refused before anything is read."""
        from brain_nexus.core.clients import ClientError, is_platform_admin, operator_tenant

        if is_platform_admin(p):
            return "owner"
        if p.human and p.scope.tenant_id == operator_tenant() and p.scope.brand_id is None and p.roles & REVIEWER_ROLES:
            return "reviewer"
        raise ClientError(403, "PLATFORM_ONLY", "only the Super Admin and the reviewer of this server decide about real AI content")

    def _here(self) -> str:
        """The server this is about. An approval counts from a person only: never from a program that an AI or test session started."""
        from brain_nexus.core.clients import ClientError
        from brain_nexus.core.human_session import is_agent_session

        env = server(self.settings)
        if env not in ("staging", "production"):
            raise ClientError(409, "ACTIVATION_NOT_A_SERVER", "this is for a server; on this computer the development rules apply")
        if is_agent_session(os.environ):
            raise ClientError(409, "AGENT_OR_CI_SESSION", "the program was started by an AI or test session, in which nobody approves anything")
        return env

    @staticmethod
    def _role(p: Any, part: str) -> str:
        return "platform_admin" if part == "owner" else sorted(p.roles & REVIEWER_ROLES)[0]

    # ---- reading ---------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _rows(conn: Connection, env: str | None) -> list[dict[str, Any]]:
        from brain_nexus.core.clients import operator_tenant

        return [dict(r) for r in conn.execute(text("SELECT * FROM generation_activations WHERE tenant_id=:t AND (kind='END' OR environment=:e)"
                                                   " ORDER BY seq DESC LIMIT 200"), {"t": operator_tenant(), "e": env}).mappings()]

    @staticmethod
    def _record(a: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
        c = next((x for x in rows if x["approval_seq"] == a["seq"]), None)
        return {"seq": a["seq"], **{f"{k}_microcredits": a[f"{k}_microcredits"] for k in (*PROVIDERS, "total")}, "expires_at": a["expires_at"],
                "approved_by": a["human_name"], "approved_at": a["created_at"], "confirmed_by": c["human_name"] if c else None,
                "confirmed_at": c["created_at"] if c else None}

    @staticmethod
    def _prices(gw: Any) -> list[dict[str, Any]]:
        from brain_nexus.connectors.model_routing import rate_known

        def usd(v: int | None) -> str | None:
            return None if v is None else f"{v / 1_000_000:.6f}".rstrip("0").ljust(4, "0")
        return [{"provider_id": r.provider_id, "model": r.model_id, "unit": r.unit.replace("_", " "),
                 "usd_in": usd(r.input_microcredits_per_unit), "usd_out": usd(r.output_microcredits_per_unit), "page": PAGES[r.provider_id]}
                for _k, r in sorted(gw.rates.items()) if r.provider_id in PAGES and rate_known(r) and r.source == "OWNER_VERIFIED"]

    def view(self, p: Any) -> dict[str, Any]:
        from brain_nexus.agents.central_brain import production_b9c_handover as HO
        from brain_nexus.connectors import client_spend as cs
        from brain_nexus.core.approval_decision import human_key
        from brain_nexus.core.clients import operator_tenant
        from brain_nexus.media import provider_accounts as pa

        part, env, gw = self._part(p), server(self.settings), self.gateway()
        now, prices = datetime.now(timezone.utc), self._prices(gw)
        with self.db.scoped(operator_tenant()) as conn:
            st = state(conn, self.settings, gw.provider_config_sha256)
            used = dict(conn.execute(text("SELECT * FROM generation_activation_used()")).mappings().one())
            rows = self._rows(conn, env)
            me = human_key(conn, operator_tenant(), p.actor_id, p.user_id)
        last = next((x for x in rows if x["kind"] == "END"), None)
        after = last["seq"] if last else 0
        newest = next((x for x in rows if x["kind"] == "OWNER_APPROVE" and x["seq"] > after), None)
        waiting = newest if newest and not _over(newest, now) and not any(x["approval_seq"] == newest["seq"] for x in rows) else None
        held = next((x for x in rows if x["seq"] == st["approval"]), None)
        codes = list(st["why"]) if env else ["ACTIVATION_NOT_A_SERVER"]
        if env and (os.environ.get(cs.SWITCH) or "").strip() != "1":
            codes.append("CLIENT_SPENDING_OFF")
        if env and not HO.generation_ready():
            codes.append("GENERATION_WORKER_REQUIRED")
        if env and not prices:
            codes.append("CLIENT_PRICES_NOT_CONFIRMED")
        no = None
        if part == "reviewer" and waiting is not None and (waiting["user_id"] == me or waiting["actor_id"].lower() == p.actor_id.lower()):
            no = "You approved this yourself. Another person has to confirm it."
        if waiting is not None and (waiting["config_sha256"] != gw.provider_config_sha256 or waiting["safeguards"] != SAFEGUARDS):
            no = "The prices or the rules changed after this approval. The Super Admin has to approve again."
        facts = pa.load()
        return {"server": env is not None, "environment": env, "organization": operator_tenant(), "open": not codes, "you": part, "missing": [cs.problem(c) for c in codes],
                "in_force": self._record(held, rows) if held and not st["why"] else None, "waiting": self._record(waiting, rows) if waiting else None,
                "ended": {"by": last["human_name"], "at": last["created_at"], "reason": last["statement"]} if last and not held and not waiting else None,
                "prices": prices, "config_sha256": gw.provider_config_sha256,
                "used": {f"{k}_microcredits": int(used[k]) for k in (*PROVIDERS, "total")},
                "most": {"provider_microcredits": MAX_PROVIDER, "total_microcredits": MAX_TOTAL, "days": MAX_DAYS},
                "owner_statement": OWNER_STATEMENT, "review_statement": REVIEW_STATEMENT, "checks": [{"id": i, "text": t} for i, t in CHECKS],
                "may_approve": part == "owner" and env is not None and bool(prices), "may_confirm": part == "reviewer" and waiting is not None and no is None,
                "may_end": bool(newest) or held is not None, "why_not": no,
                "accounts_read_at": facts.read_at if facts else None, "accounts_fresh": bool(facts and now - pa.MAX_AGE <= facts.read_at)}

    # ---- the two people ----------------------------------------------------------------------------------------------------------
    def _add(self, p: Any, part: str, kind: str, name: str, statement: str, event: str, **v: Any) -> None:
        from brain_nexus.core.approval_decision import human_key
        from brain_nexus.core.clients import ClientError, operator_tenant

        op = operator_tenant()
        self._clients.ensure_operator()
        row = {"tenant_id": op, "kind": kind, "actor_id": p.actor_id, "human_name": _name(name), "human_role": self._role(p, part),
               "statement": statement, **v}
        try:
            with self.db.scoped(op) as conn:
                row["user_id"] = human_key(conn, op, p.actor_id, p.user_id)
                sql = ", ".join(f"CAST(:{k} AS jsonb)" if k == "checks" else f":{k}" for k in row)
                seq = conn.execute(text(f"INSERT INTO generation_activations ({', '.join(row)}) VALUES ({sql}) RETURNING seq"), row).scalar_one()
                self._clients._audit(conn, op, p.actor_id, f"generation_activation.{event}", str(seq), {
                    "seq": seq, **{k: x.isoformat() if isinstance(x, datetime) else x for k, x in v.items() if k != "checks"}, "name": row["human_name"]})
        except DBAPIError as e:
            said = str(getattr(e, "orig", e))
            for code, words in (("ACTIVATION_SAME_PERSON", "you approved this yourself, or the name is the same; another person has to confirm it"),
                                ("ACTIVATION_NOT_OPEN", "this approval was ended, replaced or already confirmed; load the page again")):
                if code in said or (code == "ACTIVATION_NOT_OPEN" and "confirmed_once" in said):
                    raise ClientError(409, code, words) from None
            if getattr(getattr(e, "orig", None), "sqlstate", None) == "23514":
                raise ClientError(409, "ACTIVATION_NOT_POSSIBLE", "the database refused these values") from None
            raise

    @staticmethod
    def _said(full_name: str, accept: bool) -> None:
        from brain_nexus.connectors.activation_b91 import valid_full_name
        from brain_nexus.core.clients import ClientError

        if not accept:
            raise ClientError(422, "CONFIRMATION_REQUIRED", "read the sentence and confirm it")
        if not valid_full_name(full_name):
            raise ClientError(422, "FULL_NAME_REQUIRED", "give your first and last name")

    def approve(self, p: Any, *, openai_microcredits: int, elevenlabs_microcredits: int, heygen_microcredits: int, total_microcredits: int,
                days: int | None = None, config_sha256: str, full_name: str, accept: bool) -> dict[str, Any]:
        """The Super Admin's half. An approval in force stays in force until the new one is confirmed."""
        from brain_nexus.core.clients import ClientError

        part = self._part(p)
        if part != "owner":
            raise ClientError(403, "PLATFORM_ADMIN_REQUIRED", "only the Super Admin approves this")
        env = self._here()
        self._said(full_name, accept)
        each = (openai_microcredits, elevenlabs_microcredits, heygen_microcredits)
        if min(each) < 0 or max(each) < 1 or max(each) > min(MAX_PROVIDER, total_microcredits) or total_microcredits > MAX_TOTAL:
            raise ClientError(422, "ACTIVATION_LIMIT_INVALID", f"at most USD {MAX_PROVIDER // 1_000_000} for one provider and USD "
                              f"{MAX_TOTAL // 1_000_000} for all; no provider can have more than all together")
        if days is not None and not 1 <= days <= MAX_DAYS:
            raise ClientError(422, "VALIDATION_FAILED", f"it ends after 1 to {MAX_DAYS} days, or has no end")
        gw = self.gateway()
        if gw.provider_config_sha256 is None or not self._prices(gw):
            raise ClientError(409, "CLIENT_PRICES_NOT_CONFIRMED", "there is no confirmed price list on this server yet")
        if gw.provider_config_sha256 != config_sha256:
            raise ClientError(409, "ACTIVATION_PRICES_CHANGED", "the price list changed since this page was opened; load it again")
        self._add(p, part, "OWNER_APPROVE", full_name, OWNER_STATEMENT, "approved", environment=env, openai_microcredits=openai_microcredits,
                  elevenlabs_microcredits=elevenlabs_microcredits, heygen_microcredits=heygen_microcredits, total_microcredits=total_microcredits,
                  config_sha256=config_sha256, safeguards=SAFEGUARDS,
                  expires_at=None if days is None else datetime.now(timezone.utc) + timedelta(days=days, minutes=-1))
        return self.view(p)

    def confirm(self, p: Any, *, approval_seq: int, checks: list[str], full_name: str, accept: bool) -> dict[str, Any]:
        """The reviewer's half: exactly what the Super Admin approved, every point of the list."""
        from brain_nexus.core.clients import ClientError, operator_tenant

        part = self._part(p)
        if part != "reviewer":
            raise ClientError(403, "ACTIVATION_REVIEWER_REQUIRED", "the confirmation comes from the reviewer, not from a Super Admin")
        env = self._here()
        self._said(full_name, accept)
        if set(checks) != {i for i, _t in CHECKS}:
            raise ClientError(422, "ACTIVATION_CHECKS_REQUIRED", "every point has to be checked")
        gw = self.gateway()
        with self.db.scoped(operator_tenant()) as conn:
            a = next((x for x in self._rows(conn, env) if x["seq"] == approval_seq and x["kind"] == "OWNER_APPROVE"), None)
        if a is None:
            raise ClientError(404, "NOT_FOUND", "this approval does not exist")
        if a["config_sha256"] != gw.provider_config_sha256 or a["safeguards"] != SAFEGUARDS or _over(a, datetime.now(timezone.utc)):
            raise ClientError(409, "ACTIVATION_NOT_OPEN", "the prices or the rules changed after this approval, or it is over; the Super Admin has "
                                                          "to approve again")
        self._add(p, part, "REVIEW_CONFIRM", full_name, REVIEW_STATEMENT, "confirmed", approval_seq=a["seq"], checks=json.dumps(
            [{"id": i, "text": t} for i, t in CHECKS]), **{k: a[k] for k in ("environment", *(f"{x}_microcredits" for x in (*PROVIDERS, "total")),
                                                                             "config_sha256", "safeguards", "expires_at")})
        return self.view(p)

    def end(self, p: Any, *, reason: str) -> dict[str, Any]:
        """At once, for everything recorded so far. Always possible for the Super Admin and the reviewer."""
        from brain_nexus.core.clients import ClientError
        from brain_nexus.core.redaction import redact

        part = self._part(p)
        if redact(reason) != reason:
            raise ClientError(422, "SECRET_REFUSED", "the reason looks like it contains a key or a password")
        self._add(p, part, "END", p.actor_id, reason.strip(), "ended")
        return self.view(p)


__all__ = ["CHECKS", "GenerationActivation", "MAX_DAYS", "MAX_PROVIDER", "MAX_TOTAL", "OWNER_STATEMENT", "REVIEWER_ROLES", "REVIEW_STATEMENT",
           "SAFEGUARDS", "SAFEGUARD_FILES", "claim", "price_list", "server", "state"]

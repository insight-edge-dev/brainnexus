"""Who allows a client's money for real AI content, what one piece can cost, and its start (Mission 45, PROPOSED ADR-0076;
beyond RC4; sandbox, pre-T00).

* **Budgets** (``allow``, ``end``): the Super Admin or the client's billing approver allows a client, or one brand of it, so
  much from one provider in each day, week or month, with or without an end date. Every record is kept and audited.
* **Standing approvals** (``allow`` with an automation): one automation, one total, an end date. Without one an automation
  only simulates.
* **Offer and start** (``offer``, ``start``): what a piece may cost at most and what is missing, before anybody confirms. The
  person confirms exactly this amount; a different figure is refused. Only the generation worker orders anything.

A person proves to be one: on a server by their sign-in, on a development installation (where a program can sign in as well)
with a code that ``./dev.sh paid-starts code`` shows at their own terminal (``new_code``). A program that an AI or CI session
started allows and starts nothing (``client_spend.closed``). The database decides about all money; nothing here can raise a
limit. Money is counted in microcredits; one is USD 0.000001 (PROPOSED, ``activation_b91``).
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.connectors import activation_b91 as act
from brain_nexus.connectors import client_spend as cs
from brain_nexus.core import provider_prices
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import (
    CLIENT_ADMIN_ROLE,
    PLATFORM_ADMIN_ROLE,
    ClientError,
    ClientStore,
    is_client_person,
    is_platform_admin,
    row,
    target_tenant,
)
from brain_nexus.core.contracts import Scope
from brain_nexus.core.generation_activation import claim

APPROVER_ROLE = "billing_approver"
CODE_HOURS = 12
CODE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # none that look alike
STUDIO = "the Super Admin or the client, in the Avatar & Voice Studio"


def usd(microcredits: int) -> str:
    from brain_nexus.media.benchmark.costs import usd as as_usd

    return as_usd(int(microcredits))


def _hash(code: str) -> str:
    return hashlib.sha256("".join(code.split()).replace("-", "").upper().encode()).hexdigest()


def new_code(db: Any, tenant_id: str, actor_id: str, human_name: str) -> tuple[str, datetime]:
    """A new code for one person of one client; only its hash is stored. Called by the terminal command, never by the API."""
    code = "".join(secrets.choice(CODE_LETTERS) for _ in range(12))
    until = datetime.now(timezone.utc) + timedelta(hours=CODE_HOURS) - timedelta(minutes=1)
    with db.scoped(tenant_id) as conn:
        conn.execute(text("INSERT INTO paid_start_codes (tenant_id, actor_id, human_name, code_sha256, expires_at)"
                          " VALUES (:t, :a, :n, :h, :u)"),
                     {"t": tenant_id, "a": actor_id, "n": " ".join(human_name.split()), "h": _hash(code), "u": until})
    return "-".join(code[i:i + 4] for i in (0, 4, 8)), until


@dataclass(frozen=True)
class Confirmed:
    """A start that a person confirmed and that was checked; only ``start`` sets money aside (the database checks again)."""

    who: Principal
    body: Any
    idem: str
    paid: Any

    def start(self, coordinator: Any, correlation_id: str) -> tuple[bool, dict[str, Any]]:
        return coordinator.start(self.who, self.body, self.idem, correlation_id, durable=True, paid=self.paid)


class ClientSpending:
    """``gateway``: how the configured gateway is made (tests give their own); it is asked for prices, never for an order."""

    def __init__(self, svc: Any, gateway: Any = None):
        self.svc, self.db, self.settings = svc, svc.db, svc.settings
        self._gateway = gateway
        self._clients = ClientStore(svc.db, svc.settings)

    def gateway(self) -> Any:
        if self._gateway is not None:
            return self._gateway()
        from brain_nexus.connectors.provider_gateway import ProviderGateway
        from brain_nexus.connectors.provider_setup import configure_gateway

        return configure_gateway(ProviderGateway(self.db, self.settings))

    # ---- who may -------------------------------------------------------------------------------------------------------------
    def _scope(self, p: Principal, tenant_id: str | None, brand_id: str | None = None) -> tuple[str, str | None]:
        if is_client(p) or not p.human:
            raise ClientError(403, "FORBIDDEN", "only the client's own team and the Super Admin see its spending")
        t = target_tenant(p, tenant_id)
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        with self.db.scoped(t, b) as conn:
            q = "SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t" if b else "SELECT 1 FROM tenants WHERE tenant_id=:t"
            if conn.execute(text(q), {"b": b, "t": t}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found" if b else "client not found")
        return t, b

    @staticmethod
    def _approver(p: Principal) -> str | None:
        if is_platform_admin(p):
            return PLATFORM_ADMIN_ROLE
        return APPROVER_ROLE if p.human and not is_client(p) and p.scope.brand_id is None and APPROVER_ROLE in p.roles else None

    @classmethod
    def may_approve(cls, p: Principal) -> bool:
        """Does this person decide about the client's money for real content?"""
        return cls._approver(p) is not None

    def _may_approve(self, p: Principal) -> str:
        if (role := self._approver(p)) is None:
            raise ClientError(403, "CLIENT_APPROVER_REQUIRED", "only the Super Admin or a billing approver of the whole client can "
                                                               "allow or end spending")
        return role

    def _person(self, p: Principal, code: str | None, full_name: str | None = None) -> str:
        """``SIGNED_IN`` or ``TERMINAL_CODE``. A code belongs to one person of one client and expires."""
        if not p.human:
            raise ClientError(403, "HUMAN_OPERATOR_REQUIRED", cs.details(["HUMAN_OPERATOR_REQUIRED"]))
        if cs.deployed(self.settings):
            return "SIGNED_IN"
        if not code:
            raise ClientError(409, "START_CODE_REQUIRED", cs.details(["START_CODE_REQUIRED"]), {"command": self.command(p)})
        with self.db.scoped(p.scope.tenant_id) as conn:
            r = conn.execute(text("SELECT code_sha256, human_name FROM paid_start_codes WHERE tenant_id=:t AND actor_id=:a AND"
                                  " expires_at > now() ORDER BY seq DESC LIMIT 1"),
                             {"t": p.scope.tenant_id, "a": p.actor_id}).first()
        if r is None or not secrets.compare_digest(r[0], _hash(code)) or (
                full_name is not None and act.norm_name(full_name) != act.norm_name(r[1])):
            raise ClientError(409, "START_CODE_INVALID", cs.details(["START_CODE_INVALID"]), {"command": self.command(p)})
        return "TERMINAL_CODE"

    @staticmethod
    def command(p: Principal) -> str:
        return f"./dev.sh paid-starts code --client {p.scope.tenant_id} --person {p.actor_id}"

    # ---- what is recorded ------------------------------------------------------------------------------------------------------
    def overview(self, p: Principal, tenant_id: str | None) -> dict[str, Any]:
        t, b = self._scope(p, tenant_id)
        gw, now = self.gateway(), datetime.now(timezone.utc)
        with self.db.scoped(t, b) as conn:
            rows = [dict(r) for r in conn.execute(text(
                "SELECT DISTINCT ON (coalesce(brand_id, ''), provider_id, automation_id) * FROM client_spend_approvals WHERE"
                " tenant_id=:t ORDER BY coalesce(brand_id, ''), provider_id, automation_id, seq DESC"), {"t": t}).mappings()]
            items = [self._view(conn, r, gw.provider_config_sha256, now) for r in rows]
            no = cs.closed(None, self.settings, conn, gw.provider_config_sha256)
            walls = cs.ceilings(conn, self.settings, gw.provider_config_sha256)
            names = {str(x["automation_id"]): x["name"] for x in conn.execute(text(
                "SELECT automation_id, name FROM automations WHERE tenant_id=:t"), {"t": t}).mappings()}
            runs = [row(r) for r in conn.execute(text(
                "SELECT r.execution_id, r.brand_id, r.origin, r.started_by, r.max_microcredits, r.created_at, e.created_at AS"
                " ended_at, x.objective->>'topic' AS topic, coalesce((SELECT sum(l.amount_microcredits) FROM client_spend_ledger l"
                " WHERE l.execution_id = r.execution_id AND l.kind = 'reserve'), 0)::bigint AS reserved_microcredits"
                " FROM client_paid_runs r LEFT JOIN client_paid_run_ends e USING (execution_id) JOIN brain_executions x"
                " USING (execution_id) WHERE r.tenant_id=:t ORDER BY r.created_at DESC LIMIT 20"), {"t": t}).mappings()]
        for x in items:
            x["automation_name"] = names.get(x["automation_id"] or "")
        if is_client_person(p) and not self.may_approve(p):  # whether real pieces are possible, and no amount
            live = [x for x in items if x["state"] == "in_force"]
            return {"tenant_id": t, "open": no is None, "closed_because": cs.problem(no) if no else None, "may_approve": False,
                    "code_needed": not cs.deployed(self.settings), "command": None, "budgets": [], "standing": [], "runs": [],
                    "automations": [], "owner_limits": None,
                    "in_force": {"budget": any(x["automation_id"] is None for x in live),
                                 "standing": sum(x["automation_id"] is not None for x in live)}}
        return {"tenant_id": t, "open": no is None, "closed_because": cs.problem(no) if no else None,
                "may_approve": self._approver(p) is not None, "code_needed": not cs.deployed(self.settings),
                "command": None if cs.deployed(self.settings) else self.command(p),
                "budgets": [x for x in items if x["automation_id"] is None],
                "standing": [x for x in items if x["automation_id"] is not None], "runs": runs,
                "automations": [{"automation_id": k, "name": v} for k, v in sorted(names.items(), key=lambda kv: kv[1])],
                "owner_limits": {"by_provider": {k: walls[k] for k in cs.PROVIDERS}, "total_microcredits": walls["total"],
                                 "note": "For the whole installation: all clients together, everything it ever ordered. "
                                         + ("Only a new approval of the Super Admin that the reviewer confirms changes them." if cs.deployed(self.settings)
                                            else "Nothing on this page raises them.")}}

    def _view(self, conn: Connection, r: dict[str, Any], config: str | None, now: datetime) -> dict[str, Any]:
        spent, reserved, unclear, held = conn.execute(text("SELECT * FROM client_spend_used(:b, :p, :d, :s)"), {
            "b": r["brand_id"], "p": r["provider_id"], "d": r["period"],
            "s": r["seq"] if r["automation_id"] else None}).one()
        used = int(spent) + int(reserved) + int(unclear) + int(held)
        claim(conn, self.settings, config)
        state = "ended" if r["kind"] == "END" else "expired" if r["expires_at"] is not None and r["expires_at"] <= now else \
            "prices_changed" if r["config_sha256"] != config and not provider_prices.accepted(conn, r["provider_id"], config, r["config_sha256"]) else "used_up" if used >= r["max_microcredits"] else "in_force"
        return {**{k: row(r)[k] for k in ("seq", "brand_id", "provider_id", "automation_id", "period", "max_microcredits",
                                          "per_run_max_microcredits", "human_name", "human_role", "reason", "expires_at",
                                          "created_at")},
                "state": state, "spent_microcredits": int(spent), "reserved_microcredits": int(reserved),
                "unclear_microcredits": int(unclear), "held_microcredits": int(held),
                "left_microcredits": max(0, int(r["max_microcredits"] or 0) - used) if r["kind"] == "APPROVE" else 0}

    def allow(self, p: Principal, tenant_id: str | None, *, brand_id: str | None, provider_id: str | None = None,
              automation_id: str | None = None, period: str, max_microcredits: int, per_run_max_microcredits: int,
              days: int | None = None, full_name: str, reason: str, code: str | None) -> dict[str, Any]:
        """A budget (``provider_id``) or a standing approval (``automation_id``); it replaces the one in force for the same
        scope. What was spent in the period keeps counting."""
        t, b = self._scope(p, tenant_id, brand_id)
        role = self._may_approve(p)
        gw = self.gateway()
        walls = self._open(gw, t)
        if (provider_id is None) == (automation_id is None) or (automation_id is not None and b is None):
            raise ClientError(422, "VALIDATION_FAILED", "name a provider, or one automation with its brand")
        if (period == "total") != (automation_id is not None):
            raise ClientError(422, "VALIDATION_FAILED", "a budget counts by day, week or month; a standing approval is one total")
        cap = walls[provider_id or "total"]
        if not 0 < per_run_max_microcredits <= max_microcredits <= cap:
            raise ClientError(422, "CLIENT_LIMIT_INVALID", f"the amount for one piece is at most the whole amount, and that is at "
                                                           f"most USD {usd(cap)}: the owner's limit")
        if days is not None and not 1 <= days <= cs.MAX_DAYS:
            raise ClientError(422, "VALIDATION_FAILED", f"an approval ends after 1 to {cs.MAX_DAYS} days, or has no end")
        if not act.valid_full_name(full_name):
            raise ClientError(422, "FULL_NAME_REQUIRED", "give your first and last name")
        attestation = self._person(p, code, full_name)
        prices, _ = self._prices(gw)
        need = {provider_id} if provider_id else set(cs.PROVIDERS)
        have = {self._provider(e) for e in prices}
        if gw.provider_config_sha256 is None or (provider_id and not need <= have) or not have:
            raise ClientError(409, "CLIENT_PRICES_NOT_CONFIRMED", cs.details(["CLIENT_PRICES_NOT_CONFIRMED"]))
        if automation_id is not None:
            self._automation(t, str(b), automation_id)
        return self._record(p, t, b, role, "APPROVE", provider_id, automation_id, full_name, reason, period=period,
                            most=max_microcredits, run=per_run_max_microcredits, config=gw.provider_config_sha256, how=attestation,
                            until=None if days is None else datetime.now(timezone.utc) + timedelta(days=days, minutes=-1))

    def _open(self, gw: Any, tenant: str) -> dict[str, int]:
        """The ceilings of this installation; refused where nothing may be spent."""
        with self.db.scoped(tenant) as conn:
            if (no := cs.closed(None, self.settings, conn, gw.provider_config_sha256)) is not None:
                raise ClientError(409, no, cs.details([no]))
            return cs.ceilings(conn, self.settings, gw.provider_config_sha256)

    def end(self, p: Principal, tenant_id: str | None, seq: int, *, reason: str) -> dict[str, Any]:
        """Stop a budget or a standing approval at once. Always possible, also where nothing may be started."""
        t, _ = self._scope(p, tenant_id)
        role = self._may_approve(p)
        with self.db.scoped(t) as conn:
            r = conn.execute(text("SELECT * FROM client_spend_approvals WHERE tenant_id=:t AND seq=:s"),
                             {"t": t, "s": seq}).mappings().first()
            newer = r is not None and conn.execute(text(
                "SELECT 1 FROM client_spend_approvals WHERE tenant_id=:t AND seq > :s AND brand_id IS NOT DISTINCT FROM :b AND"
                " provider_id IS NOT DISTINCT FROM :p AND automation_id IS NOT DISTINCT FROM :a LIMIT 1"),
                {"t": t, "s": seq, "b": r["brand_id"], "p": r["provider_id"], "a": r["automation_id"]}).first() is not None
        if r is None:
            raise ClientError(404, "NOT_FOUND", "this approval does not exist")
        if newer or r["kind"] == "END":
            raise ClientError(409, "CLIENT_APPROVAL_REPLACED", "this approval was already ended or replaced; load the page again")
        return self._record(p, t, r["brand_id"], role, "END", r["provider_id"], r["automation_id"], p.actor_id, reason)

    def _record(self, p: Principal, t: str, b: str | None, role: str, kind: str, provider: str | None, automation: str | None,
                name: str, reason: str, *, period: str | None = None, most: int | None = None, run: int | None = None,
                config: str | None = None, how: str | None = None, until: datetime | None = None) -> dict[str, Any]:
        with self.db.scoped(t, b) as conn:
            claim(conn, self.settings, config)  # the database holds a budget to the ceilings of this server
            r = dict(conn.execute(text(
                "INSERT INTO client_spend_approvals (tenant_id, brand_id, provider_id, automation_id, kind, period,"
                " max_microcredits, per_run_max_microcredits, config_sha256, actor_id, human_name, human_role, human, attestation,"
                " reason, expires_at) VALUES (:t, :b, :p, :a, :k, :d, :m, :r, :c, :w, :n, :o, true, :h, :y, :u) RETURNING *"),
                {"t": t, "b": b, "p": provider, "a": automation, "k": kind, "d": period, "m": most, "r": run, "c": config,
                 "w": p.actor_id, "n": " ".join(name.split()), "o": role, "h": how, "y": reason.strip(), "u": until}
            ).mappings().one())
            self._clients._audit_both(conn, p, t, f"client_spending.{'allowed' if kind == 'APPROVE' else 'ended'}", {
                "seq": r["seq"], "provider_id": provider, "automation_id": automation, "period": period, "max_microcredits": most,
                "per_run_max_microcredits": run, "reason": reason.strip(), "attestation": how}, brand=b)
            return self._view(conn, r, config, datetime.now(timezone.utc))

    def _automation(self, t: str, b: str, automation_id: str) -> None:
        with self.db.scoped(t, b) as conn:
            if conn.execute(text("SELECT 1 FROM automations WHERE tenant_id=:t AND brand_id=:b AND CAST(automation_id AS text)=:a"),
                            {"t": t, "b": b, "a": automation_id}).first() is None:
                raise ClientError(404, "NOT_FOUND", "this brand has no such automation")

    # ---- what one piece can cost -------------------------------------------------------------------------------------------------
    @staticmethod
    def _prices(gw: Any) -> tuple[dict[str, int], int]:
        from brain_nexus.media.benchmark.real import confirmed_prices

        return confirmed_prices(gw)

    @staticmethod
    def _provider(engine: str) -> str:
        from brain_nexus.media.benchmark.pieces import PROVIDER

        return PROVIDER[engine]

    @staticmethod
    def _spoken(gw: Any, characters: int) -> int | None:
        """The most so many characters cost with a HeyGen voice; ``None`` while nobody confirmed that price."""
        from brain_nexus.connectors.provider_gateway import estimate_request
        from brain_nexus.connectors.provider_types import Operation, ProviderRequest

        return estimate_request(gw, ProviderRequest(
            idempotency_key="maximum-heygen-speech", correlation_id="client-spending", tenant_id="t", brand_id="b",
            provider_id="heygen", operation=Operation.SPEECH, input_texts=("x" * characters,), max_output_units=characters,
            options={"media_purpose": "narration"}))

    @staticmethod
    def _drawn(gw: Any, engine: str, seconds: int = 0) -> int | None:
        """The most one picture or one scene of the second engine costs; ``None`` while nobody confirmed that price."""
        from brain_nexus.connectors.adapters.elevenlabs_flows import PICTURE_ASPECT
        from brain_nexus.connectors.provider_gateway import estimate_request
        from brain_nexus.media import clip_tasks as ct
        from brain_nexus.media import provider_tasks as pt
        from brain_nexus.media.generation import QUALITY

        about = {"tenant_id": "t", "brand_id": "b", "correlation_id": "client-spending", "run_id": None, "provider_id": "elevenlabs"}
        if engine == "elevenlabs_clip":
            n = ct.ClipNeed(need_id="roll:maximum", role="b_roll", text="maximum", seconds=max(5, seconds - 1))
            tasks = [ct.prepare_clip(n, increment=1, **about)[0]]
        else:
            tasks = [pt.prepare_image(pt.ImageTask(task_id="maximum", brief="x", width=w, height=h, quality=QUALITY), **about)  # type: ignore[arg-type]
                     for w, h in (map(int, s.split("x")) for s in PICTURE_ASPECT)]
        each = [estimate_request(gw, t.request) if t.request is not None else None for t in tasks]
        return None if None in each else max(each)  # type: ignore[type-var]

    def _makers(self, p: Principal, body: Any) -> dict[str, str]:
        """Who writes the script and makes the pictures and the moving scenes of this piece (engine of ``orders_of`` -> chosen second engine)."""
        from brain_nexus.media import provider_pipeline as pp

        s = body.studio
        sel, _why = pp.resolve_safe(body.brand_id, body.automation_id, tenant_id=p.scope.tenant_id, db=self.db, language=body.language or "en",
                                    content_type=body.pipeline, account_id=s.account_id if s else None,
                                    steps=pp.PipelineOverride.model_validate(s.preferences) if s and s.preferences else None)
        return {**({"openai_text": sel.script} if sel.script != "openai_text" else {}),
                **({"openai_image": sel.pictures} if sel.pictures != "openai_image" else {}),
                **({"video_1": sel.broll} if sel.broll == "elevenlabs_clip" else {})}

    def highest(self, gw: Any, format_key: str, narrator: str = "elevenlabs", makers: Mapping[str, str] | None = None,
                checks: int = 0) -> tuple[dict[str, int], list[str]]:
        """``({provider: most microcredits}, problems)`` of one piece, from its fixed maximum and the confirmed prices only.
        ``checks``: requests of the AI agents that check the finished piece (``ai_governance.requests_of``)."""
        from brain_nexus.media.benchmark.costs import orders_of
        from brain_nexus.media.piece_limits import MOST

        prices, step = self._prices(gw)
        # a presenter clip is counted with the dearer engine, whichever is chosen later
        engine = max(("avatar_6", "avatar_3"), key=lambda e: prices.get(e, 0))
        out: dict[str, int] = {}
        missing: list[str] = []
        for o in orders_of(SimpleNamespace(most=MOST[format_key], presenter_engine=engine), prices, step):  # type: ignore[arg-type]
            if (makers or {}).get(o["engine"]) == "own_script":  # our own rules: no request, no money
                continue
            prov, total = self._provider(o["engine"]), int(o["total"]) if o["engine"] in prices else None
            planned = int(o["total"])
            if o["engine"] == "elevenlabs" and narrator == "heygen":
                prov, total = "heygen", self._spoken(gw, MOST[format_key].speech_characters)
                planned = total or 0
            if (second := (makers or {}).get(o["engine"])) is not None:
                m = MOST[format_key]  # its own seconds: the billing step in ``units`` is HeyGen's
                one = self._drawn(gw, second, m.scene_seconds // m.scenes if m.scenes else 0)
                prov, total = "elevenlabs", None if one is None else one * o["requests"]
                planned = total or 0
            if total is None and f"CLIENT_PRICES_NOT_CONFIRMED:{prov}" not in missing:
                missing.append(f"CLIENT_PRICES_NOT_CONFIRMED:{prov}")
            out[prov] = out.get(prov, 0) + planned
        if checks:
            from brain_nexus.media.benchmark.costs import PRICES

            prov = self._provider("openai_text")
            out[prov] = out.get(prov, 0) + checks * int(prices.get("openai_text", PRICES["openai_text"]["upper"]))
            if "openai_text" not in prices and f"CLIENT_PRICES_NOT_CONFIRMED:{prov}" not in missing:
                missing.append(f"CLIENT_PRICES_NOT_CONFIRMED:{prov}")
        if gw.provider_config_sha256 is None and not missing:
            missing.append("CLIENT_PRICES_NOT_CONFIRMED")
        return out, missing

    def _people(self, gw: Any, p: Principal, body: Any, format_key: str) -> tuple[list[dict[str, Any]], str]:
        """``(problems, narrator)``: would voice, presenter and account be refused later? Asked now, so that no script is paid
        for such a piece."""
        from brain_nexus.media import provider_accounts as pa
        from brain_nexus.media.piece_limits import MOST
        from brain_nexus.media.provider_pipeline import PipelineOverride
        from brain_nexus.media.studio_choice import Ask, Studio

        most, s = MOST[format_key], body.studio
        if not most.speeches and not most.clips and not most.motion:
            return [], "elevenlabs"
        voices, out, narrator = [], [], "elevenlabs"
        if most.speeches:
            ask = Ask(content_format=body.pipeline, language=body.narration_language or body.language or "en", simulated=False,
                      category=s.category if s else None, audience=s.audience if s else None, account_id=s.account_id if s else None,
                      automation_id=body.automation_id, presenter=True if most.clips else s.presenter if s else None)
            steps = PipelineOverride.model_validate(s.preferences) if s and s.preferences else None
            try:
                studio = Studio(self.db, self.settings)
                if s and s.selection_id:  # a kept choice: exactly these people, judged as they are allowed today
                    kept = studio.get(p.scope.tenant_id, body.brand_id, s.selection_id)
                    if kept["brand_id"] != body.brand_id:
                        raise ClientError(404, "NOT_FOUND", "the kept choice belongs to another brand")
                    if kept["simulated"]:
                        raise ClientError(409, "CHOICE_WAS_SIMULATED", "the kept choice of presenter and voice was made for a "
                                                                       "simulated run; make the choice again for the real piece")
                    who, voice = ((kept["result"].get(k) or {}).get("person_id") for k in ("avatar", "voice"))
                    steps = PipelineOverride(mode="manual", avatar=who, voices={ask.language: voice} if voice else {})
                got = studio.propose(p, tenant_id=None, brand_id=body.brand_id, ask=ask, steps=steps)
            except ClientError as e:
                return [{"code": e.code, "provider_id": None, "detail": e.message, "who": STUDIO}], narrator
            if got["narration"] == "heygen" and not most.clips:  # with a presenter the two voices would mix: stays closed
                narrator = "heygen"
                out += self._heygen_voice(p, body.brand_id, ask.language)
            for kind in (*(("voice",) if narrator == "elevenlabs" else ()), *(("avatar",) if most.clips else ())):
                if got.get(kind) is None:
                    no = "; ".join(f"{x['name'] or x['person_id']}: {x['reason']}" for x in got["passed_over"] if x["kind"] == kind)
                    out.append({"code": "NOBODY_CAN_BE_CHOSEN", "provider_id": None, "who": STUDIO, "detail":
                                f"no {'presenter' if kind == 'avatar' else 'voice'} can be used for this piece"
                                + (f" ({no[:240]})" if no else "")})
            voices = [got["voice"]["person_id"]] if got.get("voice") else []
        needs = [x for x, n in ((narrator, most.speeches), ("heygen", most.clips or most.scenes or most.motion)) if n]
        facts = (getattr(gw, "account_facts", None) or pa.load)()
        return out + [{"code": c, "provider_id": prov, "detail": why, "who": cs.OWNER}
                      for c, prov, why in pa.problems(facts, list(dict.fromkeys(needs)), voice_ids=voices)], narrator

    @staticmethod
    def _visual_account(gw: Any, format_key: str, makers: Mapping[str, str], known: set[tuple[str, str | None]]) -> list[dict[str, Any]]:
        """Pictures or scenes of the second engine: the account of ElevenLabs has to allow them."""
        from brain_nexus.media import provider_accounts as pa
        from brain_nexus.media.piece_limits import MOST

        most = MOST[format_key]
        if not (("openai_image" in makers and most.pictures) or ("video_1" in makers and most.scenes)):
            return []
        facts = (getattr(gw, "account_facts", None) or pa.load)()
        small = pa.too_small_for_pictures(facts)
        return [{"code": c, "provider_id": prov, "detail": why, "who": cs.OWNER}
                for c, prov, why in [*pa.problems(facts, ["elevenlabs"]), *([small] if small else [])] if (c, prov) not in known]

    def _heygen_voice(self, p: Principal, brand: str, language: str) -> list[dict[str, Any]]:
        """A HeyGen voice speaks only where a recorded consent names it for this brand."""
        from brain_nexus.media.clip_tasks import heygen_speech
        from brain_nexus.media.studio_library import in_force

        t = p.scope.tenant_id
        got = heygen_speech(task_id="offer", text="x", language=language, voice_id=None, avatars=in_force(self.db, t, brand)[0],
                            tenant_id=t, brand_id=brand, correlation_id="client-spending", run_id=None)
        return [] if got.request is not None else [{"code": "VOICE_CONSENT_MISSING", "provider_id": "heygen", "who": STUDIO,
                                                    "detail": "no recorded right names a HeyGen voice for this brand"}]

    def offer(self, p: Principal, body: Any) -> dict[str, Any]:
        """What this piece may cost at most, and everything that keeps it from being made for real. Reads only."""
        t, b, who = self._starter(p, body.brand_id)
        out = self._offer(who, t, b, body)[0]
        if not is_client_person(p):
            return out
        out |= {"missing": self._plainly(out["missing"]), "by_provider": []}  # the one sum that is confirmed, not what each supplier takes
        if any(x["code"] == "PAID_START_NOT_ALLOWED" for x in out["missing"]) and not self.may_approve(p):
            out["max_microcredits"] = out["max_usd"] = None  # this person confirms nothing
        return out

    @staticmethod
    def _plainly(missing: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The reasons as the people of a client read them: a presenter who was passed over is named, a supplier's price is not."""
        from brain_nexus.sandbox.studio_for_client import said

        return [{**x, "detail": said(x["detail"])} for x in missing]

    def for_piece(self, p: Principal, tenant_id: str, body: Any) -> dict[str, Any]:
        """The same for a client whose run the caller already may see (``media.provider_hold``)."""
        t, b = self._scope(p, tenant_id, body.brand_id)
        return self._offer(replace(p, scope=Scope(tenant_id=t, brand_id=str(b), property_id=None)), t, str(b), body)[0]

    def _starter(self, p: Principal, brand_id: str) -> tuple[str, str, Principal]:
        t, b = self._scope(p, None if not is_platform_admin(p) else p.scope.tenant_id, brand_id)
        return t, str(b), replace(p, scope=Scope(tenant_id=t, brand_id=b, property_id=p.scope.property_id))

    def _checks(self, t: str, b: str) -> int:
        from brain_nexus.core.ai_governance import requests_of

        with self.db.scoped(t, b) as conn:
            return requests_of(conn, t, b)

    def _offer(self, who: Principal, t: str, b: str, body: Any, automation: str | None = None
               ) -> tuple[dict[str, Any], dict[str, int], str | None]:
        from brain_nexus.agents.central_brain import production_b9c_handover as HO
        from brain_nexus.media.creative import language as lang
        from brain_nexus.media.creative.brief import notice_for

        lang.fresh()
        fmt = self._format(body)
        gw = self.gateway()
        people, narrator = self._people(gw, who, body, fmt)
        makers = self._makers(who, body)
        planned, codes = self.highest(gw, fmt, narrator, makers, self._checks(t, b))
        if automation is None and (not who.human or HO.delegation(who) is None):
            codes.append("PAID_START_NOT_ALLOWED")
        with self.db.scoped(t, b) as conn:
            if (no := cs.closed(None, self.settings, conn, gw.provider_config_sha256)) is not None:
                codes.insert(0, no)
            codes += [c for c in cs.run_problems(conn, self.settings, planned, gw.provider_config_sha256, automation, body.pipeline, body.property_id)
                      if c not in codes]
        if not HO.generation_ready():
            codes.append("GENERATION_WORKER_REQUIRED")
        kind, sentence = notice_for("general", body.topic or "")  # words only carry the financial notice, no other
        with lang.for_brand(t, b):
            draft = lang.draft(body.language or "en", sentence)
        if draft and cs.deployed(self.settings) and (fmt != "text_only" or kind == "finance"):
            codes.append("WORDING_NOT_APPROVED")  # only a first look: ``generation.open_order`` asks again with the finished words
        # prices nobody confirmed cannot have changed: say it once
        if any(c.startswith("CLIENT_PRICES_NOT_CONFIRMED") for c in codes):
            codes = [c for c in codes if not c.startswith("CLIENT_PRICES_CHANGED")]
        out = [cs.problem(c) for c in dict.fromkeys(codes)]
        out += people + self._visual_account(gw, fmt, makers, {(x["code"], x["provider_id"]) for x in people})
        whole = sum(planned.values())
        return {"possible": not out, "missing": out, "format": fmt, "max_microcredits": whole, "max_usd": usd(whole),
                "by_provider": [{"provider_id": k, "max_microcredits": v, "max_usd": usd(v)} for k, v in sorted(planned.items())],
                "code_needed": not cs.deployed(self.settings), "command": None if cs.deployed(self.settings) else self.command(who)
                }, planned, gw.provider_config_sha256

    # ---- the start ---------------------------------------------------------------------------------------------------------------
    def start(self, p: Principal, body: Any, coordinator: Any, idem: str, correlation_id: str, **confirmed: Any
              ) -> tuple[bool, dict[str, Any]]:
        """A person's confirmed start. The same key again returns the run it made and sets no money aside twice."""
        return self.check(p, body, idem, **confirmed).start(coordinator, correlation_id)

    def check(self, p: Principal, body: Any, idem: str, *, max_microcredits: int, confirm: bool, code: str | None) -> Confirmed:
        """Everything that can refuse a confirmed start, before anything is changed."""
        from brain_nexus.agents.central_brain.production_b9c import PaidStart

        t, b, who = self._starter(p, body.brand_id)
        if not confirm:
            raise ClientError(409, "CONFIRM_SPEND_REQUIRED", "confirm that this piece may cost money")
        self._open(self.gateway(), t)
        attestation = self._person(who, code)
        body = body.model_copy(update={"ai_mode": "real", "ai_scope": "script", "max_microcredits": max_microcredits})
        if self._known(t, idem):  # a repeat: its money is already set aside, an offer would count it twice
            gw, fmt = self.gateway(), self._format(body)
            planned, config = self.highest(gw, fmt, self._people(gw, who, body, fmt)[1], self._makers(who, body), self._checks(t, b))[0], gw.provider_config_sha256
        else:
            offer, planned, config = self._offer(who, t, b, body)
            if is_client_person(p):
                offer["missing"] = self._plainly(offer["missing"])
            if offer["missing"]:
                raise ClientError(409, "CLIENT_RUN_NOT_POSSIBLE", "; ".join(x["detail"] for x in offer["missing"])[:600],
                                  {"missing": offer["missing"]})
            if offer["max_microcredits"] != max_microcredits:
                raise ClientError(409, "CLIENT_FIGURE_CHANGED", f"the highest cost is now USD {offer['max_usd']}; look at it and "
                                                                "confirm again", {"max_microcredits": offer["max_microcredits"]})
        return Confirmed(who, body, idem, PaidStart(planned, config, attestation))

    @staticmethod
    def _format(body: Any) -> str:
        from brain_nexus.agents.central_brain.production_design import FORMAT

        if body.text_only:
            return "text_only"
        return (body.design.format if body.design else None) or FORMAT[body.pipeline][0]

    def _known(self, tenant: str, idem: str) -> bool:
        with self.db.scoped(tenant) as conn:
            return conn.execute(text("SELECT 1 FROM brain_executions WHERE tenant_id=:t AND idempotency_key=:k"),
                                {"t": tenant, "k": f"production-b9c:{idem}"}).first() is not None

    def for_automation(self, runner: Principal, body: Any, trigger: str) -> tuple[Any, list[dict[str, Any]]]:
        """``(PaidStart | None, why it is simulated)`` for a run of an automation. Only a standing approval in force makes it
        real; a test of a workflow and a run that a person starts by hand never are. ``runner``: the brand's automation identity, which can order nothing itself."""
        return self.automatic(runner, body, trigger)[:2]

    def automatic(self, runner: Principal, body: Any, trigger: str) -> tuple[Any, list[dict[str, Any]], dict[str, int]]:
        """The same with the most this piece may order (provider -> microcredits), which a run that waits for a budget needs later."""
        from brain_nexus.agents.central_brain.production_b9c import PaidStart

        t, b, a = runner.scope.tenant_id, str(runner.scope.brand_id), body.automation_id
        if a is None or trigger == "test":
            return None, [], {}
        with self.db.scoped(t, b) as conn:
            last = conn.execute(text("SELECT kind FROM client_spend_approvals WHERE tenant_id=:t AND brand_id=:b AND"
                                     " automation_id=:a ORDER BY seq DESC LIMIT 1"), {"t": t, "b": b, "a": a}).scalar()
        if last is None:
            return None, [cs.problem("CLIENT_STANDING_MISSING")], {}
        if last != "APPROVE":
            return None, [cs.problem("CLIENT_STANDING_ENDED")], {}
        if trigger == "manual":  # nobody confirmed a price for it; a person makes a real piece under "Create content"
            return None, [cs.problem("CLIENT_STANDING_NOT_BY_HAND")], {}
        offer, planned, config = self._offer(runner, t, b, body, a)
        if offer["missing"]:
            return None, offer["missing"], planned
        return PaidStart(planned, config, "STANDING_APPROVAL", a), [], planned


__all__ = ["APPROVER_ROLE", "CODE_HOURS", "ClientSpending", "new_code", "usd"]

"""A client's normal spending for real AI content (Mission 45, PROPOSED ADR-0076; beyond RC4, pre-T00).

The third purpose beside the staging evaluation (``activation_b91``) and the owner's development test (``development_mode``).
A real production run of a client may order from a provider only while

* it is switched on here (``BN_CLIENT_SPENDING_ENABLED=1``; off by default): on a local development installation, or on a server
  where two people opened it (``core.generation_activation``, PROPOSED ADR-0078);
* the program was not started by an AI or CI session;
* the run is recorded in ``client_paid_runs`` with the most it may order: started by a person who confirmed that amount, or by
  an automation with a standing approval; its orders are then placed in the name of the person who gave that approval;
* a named person's budget for this client (and brand) and provider has room in its day, week or month.

The database decides about all money (migration 0062), once before and once inside each reservation, one order at a time in the
installation. The outer limit for everything the installation ever orders: on a development computer the owner's written ceilings (USD 10
for a provider, USD 40 together, tests included), on a server the ceilings the two people approved (migration 0125). The limits for one
request and one run are those of ``activation_b91.proposed_budget``. Nothing here approves, starts or raises.
"""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.connectors import activation_b91 as act
from brain_nexus.core.human_session import is_agent_session

MODE = "client"
PURPOSE = "client_production"
SWITCH = "BN_CLIENT_SPENDING_ENABLED"
PROVIDERS = ("openai", "elevenlabs", "heygen")
PERIODS = ("day", "week", "month")
MAX_DAYS = 3660  # an end date is a choice (PROPOSED ADR-0079); this is only the longest one a form takes
DEVELOPMENT_TOTAL = 40_000_000  # held by the database (0061, 0062)
APPROVER = "the Super Admin or the client's billing approver, on the page Spending approvals"
OWNER = "the owner of this installation"
ADMIN = "the Super Admin, on the page Spending approvals"
MONEY = frozenset({"CLIENT_BUDGET_USED_UP", "CLIENT_RUN_ABOVE_BUDGET", "CLIENT_RUN_LIMIT", "CLIENT_STANDING_USED_UP",
                   "CLIENT_STANDING_RUN_LIMIT", "OWNER_PROVIDER_LIMIT", "OWNER_TOTAL_LIMIT"})
BUDGETS = "the Super Admin, on the page Budgets"
# the budgets of the Super Admin (Mission 47, migration 0128): LIMIT_<what it is for>_<why>
_LIMITED = {"GLOBAL": "all real content together", "PROVIDER": "this provider", "CLIENT": "this client", "BRAND": "this brand",
            "PROPERTY": "this channel or page of the brand", "AUTOMATION": "this automation", "WORKFLOW": "this kind of piece",
            "TASK": "this piece"}
_LIMIT_WHY = {"PAUSED": "spending for {0} is paused", "EXPIRED": "the end date of the budget for {0} has passed",
              "USED_UP": "the budget for {0} has not enough left in this period", "PIECE": "one piece can cost more than the budget for {0} allows",
              "VIDEO": "one video can cost more than the budget for {0} allows",
              "RUN": "one automatic run can cost more than the budget for {0} allows"}
# code -> (what is missing, in plain words; who can give it)
TEXTS: dict[str, tuple[str, str]] = {
    "CLIENT_SPENDING_OFF": ("real AI content for clients is switched off on this installation", OWNER),
    "CLIENT_SPENDING_NOT_HERE": ("real AI content is not released for this environment", OWNER),
    "ACTIVATION_NOT_A_SERVER": ("this is a development computer: its own rules apply", OWNER),
    "ACTIVATION_MISSING": ("nobody has opened real AI content on this server yet", ADMIN),
    "ACTIVATION_NOT_CONFIRMED": ("the approval of the Super Admin waits for the second person", "the reviewer, on the page Spending approvals"),
    "ACTIVATION_ENDED": ("real AI content was ended on this server", ADMIN + "; the reviewer confirms it again"),
    "ACTIVATION_EXPIRED": ("the end date of the approval for this server has passed", ADMIN + "; the reviewer confirms it again"),
    "ACTIVATION_PRICES_CHANGED": ("the price list changed after this server was approved", ADMIN + "; the reviewer confirms it again"),
    "ACTIVATION_SAFEGUARDS_CHANGED": ("the rules about money in the program changed after this server was approved",
                                      ADMIN + "; the reviewer confirms it again"),
    "ACTIVATION_RELEASE_NOT_PASSED": ("no release has passed both checks (test server and independent check) on this production server",
                                      "the people who are named for the checks, on the page Releases"),
    "AGENT_OR_CI_SESSION": ("the program was started by an AI or test session, which may never spend money",
                            "a person who starts the program from their own terminal"),
    "HUMAN_OPERATOR_REQUIRED": ("only a person can start paid work", "a signed-in person"),
    "PAID_START_NOT_ALLOWED": ("your role does not include starting paid work",
                               "the client's administrator, who gives the role editor or publisher"),
    "START_CODE_REQUIRED": ("on a development installation a person proves to be one with a code from their own terminal",
                            "you: ./dev.sh paid-starts code"),
    "START_CODE_INVALID": ("this code is wrong, belongs to somebody else or is no longer valid", "you: ./dev.sh paid-starts code"),
    "CLIENT_BUDGET_MISSING": ("nobody has approved a budget for this client", APPROVER),
    "CLIENT_BUDGET_ENDED": ("the budget of this client was ended", APPROVER),
    "CLIENT_BUDGET_EXPIRED": ("the end date of the budget has passed", APPROVER),
    "CLIENT_BUDGET_USED_UP": ("not enough is left of the client's budget in this period", APPROVER),
    "CLIENT_RUN_ABOVE_BUDGET": ("this piece can cost more than the budget allows for one piece", APPROVER),
    "CLIENT_PRICES_CHANGED": ("the prices or models changed after the budget was approved; it has to be approved again", APPROVER),
    "CLIENT_PRICES_NOT_CONFIRMED": ("the prices of this provider are not confirmed, so the highest cost is not known", OWNER),
    "CLIENT_CHARGE_UNCLEAR": ("an earlier order may have been charged without a clear answer; until that is settled nothing more "
                              "is ordered from this provider", "the billing approver, who reconciles the order"),
    "CLIENT_COST_ABOVE_RESERVED": ("an order cost more than was reserved for it; the budget has to be approved again", APPROVER),
    "CLIENT_RUN_LIMIT": ("the piece would cost more than the amount that was confirmed", "nobody: start a new piece"),
    "CLIENT_RUN_NOT_APPROVED": ("this run was not confirmed as a paid run", "the person who starts it"),
    "CLIENT_RUN_UNKNOWN": ("this run was already confirmed or does not exist", "the person who starts it"),
    "CLIENT_RUN_ENDED": ("this run has ended and orders nothing more", "nobody: start a new piece"),
    "CLIENT_RUN_NOT_STARTED_BY": ("the order is not in the name of the person who answers for this run", "nobody"),
    "CLIENT_PLAN_INVALID": ("the highest cost of this piece could not be worked out", OWNER),
    "CLIENT_STANDING_MISSING": ("this automation has no standing approval for paid pieces", APPROVER),
    "CLIENT_STANDING_ENDED": ("the standing approval of this automation was ended or replaced", APPROVER),
    "CLIENT_STANDING_EXPIRED": ("the end date of the standing approval has passed", APPROVER),
    "CLIENT_STANDING_USED_UP": ("not enough is left of the standing approval of this automation", APPROVER),
    "CLIENT_STANDING_NOT_BY_HAND": ("a standing approval is for scheduled runs; a run that is started by hand is simulated",
                                    "you: start a real piece under Create content"),
    "CLIENT_STANDING_RUN_LIMIT": ("one piece can cost more than the standing approval allows", APPROVER),
    "WORDING_NOT_APPROVED": ("the financial notice every page must show has no approved wording in the language of this piece; it "
                             "may be used for tests only", "a named financial reviewer, who approves the wording"),
    "GENERATION_WORKER_REQUIRED": ("the program that makes real content is not running", OWNER),
    "OWNER_PROVIDER_LIMIT": ("the owner's limit for this provider would be passed", OWNER),
    "OWNER_TOTAL_LIMIT": ("the owner's limit for all providers together would be passed", OWNER),
    **{f"LIMIT_{k}_{w}": (say.format(of), BUDGETS) for k, of in _LIMITED.items() for w, say in _LIMIT_WHY.items()},
    "LIMIT_GLOBAL_STOPPED": ("all paid orders are stopped (emergency stop)", BUDGETS),
    "LIMIT_PROVIDER_STOPPED": ("orders from this provider are stopped (emergency stop)", BUDGETS),
    "LIMIT_PRICE_ABOVE": ("a price of this provider is higher than the most that was approved for it", BUDGETS),
    "LIMIT_PRICE_UNKNOWN": ("a price of this provider is new and nobody has approved the most for it", BUDGETS),
    "LIMIT_PRICE_COST": ("an order of this provider cost more than expected; somebody has to look at it", BUDGETS),
}
MONEY = MONEY | {k for k in TEXTS if k.startswith("LIMIT_")}
NAMES = {"openai": "OpenAI", "elevenlabs": "ElevenLabs", "heygen": "HeyGen", "cloudinary": "Cloudinary"}


def problem(code: str) -> dict[str, Any]:
    """``CODE`` or ``CODE:provider`` in plain words, with who can remove it."""
    bare, _, prov = code.partition(":")
    what, who = TEXTS.get(bare, (bare, OWNER))
    return {"code": bare, "provider_id": prov or None, "detail": f"{NAMES[prov]}: {what}" if prov in NAMES else what, "who": who}


# ---- where it exists at all -------------------------------------------------------------------------------------------------
def deployed(settings: Any) -> bool:
    from brain_nexus.core import generation_activation as ga

    return ga.server(settings) is not None


def closed(environ: Mapping[str, str] | None, settings: Any, conn: Connection, config_sha256: str | None) -> str | None:
    """``None`` only where client spending is switched on and allowed, in a program that no AI or CI session started. From here on the
    questions of this transaction are asked for this server (``generation_activation.claim``)."""
    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.core import generation_activation as ga

    env = os.environ if environ is None else environ
    if (env.get(SWITCH) or "").strip() != "1":
        return "CLIENT_SPENDING_OFF"
    if deployed(settings):
        if why := ga.state(conn, settings, config_sha256)["why"]:
            return str(why[0])
    elif dev.environment_problem(env, settings) is not None:
        return "CLIENT_SPENDING_NOT_HERE"
    return "AGENT_OR_CI_SESSION" if is_agent_session(env) else None


# ---- the gateway's questions (inside its own transaction) --------------------------------------------------------------------
def for_run(gateway: Any, run_id: str) -> Any:
    """The same gateway (same counters, limits, adapters and locks), bound to one paid run: only the client's own spending
    decides about its orders, never a staging record or a development authorization."""
    gw = copy.copy(gateway)
    gw.paid_run = str(uuid.UUID(str(run_id)))
    return gw


def ceilings(conn: Connection, settings: Any, config_sha256: str | None) -> dict[str, int]:
    """The most of each provider and of all together (``total``) that this installation may ever order: what the two people of this server
    approved, nothing while they have not; on a development computer the owner's written ceilings."""
    from brain_nexus.core import generation_activation as ga

    if not deployed(settings):
        return {**{p: act.proposed_budget(p).max_microcredits for p in PROVIDERS}, "total": DEVELOPMENT_TOTAL}
    now = ga.state(conn, settings, config_sha256)
    return {k: 0 if now["why"] else int(now[k]) for k in (*PROVIDERS, "total")}


def limit_of(conn: Connection, gateway: Any, provider_id: str) -> dict[str, Any]:
    """The ceilings in the shape of the gateway's approved limit; the money left is asked from the database. A server that is not open keeps the
    small amounts of a development computer here: ``order_problems`` then says why nothing is ordered."""
    b = act.proposed_budget(provider_id)
    most, day = b.max_microcredits, b.daily_max_microcredits
    if deployed(gateway.settings) and (cap := ceilings(conn, gateway.settings, gateway.provider_config_sha256)[provider_id]):
        most = day = cap  # a day is limited by the client's own budget
    return {"max_microcredits": most, "per_request_max_microcredits": b.per_request_max_microcredits,
            "per_run_max_microcredits": b.per_run_max_microcredits, "daily_max_microcredits": day,
            "purpose": PURPOSE, "mode": MODE}


def paid_run(conn: Connection, run_id: str) -> dict[str, Any] | None:
    try:
        rid = uuid.UUID(str(run_id))
    except ValueError:
        return None
    row = conn.execute(text("SELECT * FROM client_paid_runs WHERE execution_id=:e"), {"e": rid}).mappings().first()
    return dict(row) if row else None


def order_problems(conn: Connection, gateway: Any, principal: Any, provider_id: str, amount: int) -> list[str]:
    """Every reason why this run may not order ``amount`` from this provider now; read-only."""
    if (why := closed(gateway._env(), gateway.settings, conn, gateway.provider_config_sha256)) is not None:
        return [why]
    run = paid_run(conn, gateway.paid_run)
    if run is None:
        return ["CLIENT_RUN_NOT_APPROVED"]
    asks(conn, gateway)
    out = list(conn.execute(text("SELECT client_spend_problems(:e, :p, :a, :c)"), {
        "e": run["execution_id"], "p": provider_id, "a": amount, "c": gateway.provider_config_sha256}).scalar_one())
    if act.norm_name(principal.actor_id) != act.norm_name(run["started_by"]) or not principal.human:
        out.append("CLIENT_RUN_NOT_STARTED_BY")
    return out


def asks(conn: Connection, gateway: Any) -> None:
    """Tell the database who asks and with which prices, before it decides about an order of this gateway."""
    from brain_nexus.core import generation_activation as ga
    from brain_nexus.core import provider_prices

    ga.claim(conn, gateway.settings, gateway.provider_config_sha256)
    provider_prices.seen(conn, gateway.provider_config_sha256)


def development_lock(conn: Connection) -> None:
    """The lock of ``development_mode``: tests and client content share the owner's ceilings, so they wait for each other."""
    conn.execute(text("SELECT development_lock()"))


def book(conn: Connection, gateway: Any, reservation_id: uuid.UUID) -> str | None:
    """Enter a reservation into the client's ledger; the database checks every limit once more. ``None`` = booked."""
    asks(conn, gateway)
    return conn.execute(text("SELECT client_spend_book(:e, :r, :c)"), {
        "e": uuid.UUID(gateway.paid_run), "r": reservation_id, "c": gateway.provider_config_sha256}).scalar_one()


def ended(conn: Connection, gateway: Any, provider_id: str) -> str | None:
    """Asked before every attempt: may this already reserved order still be sent?"""
    if (why := closed(gateway._env(), gateway.settings, conn, gateway.provider_config_sha256)) is not None:
        return why
    asks(conn, gateway)
    return next(iter(conn.execute(text("SELECT client_spend_problems(:e, :p, 0, :c)"), {
        "e": uuid.UUID(gateway.paid_run), "p": provider_id, "c": gateway.provider_config_sha256}).scalar_one()), None)


# ---- runs ----------------------------------------------------------------------------------------------------------------------
def run_problems(conn: Connection, settings: Any, planned: Mapping[str, int], config_sha256: str | None, automation_id: str | None = None,
                 kind: str | None = None, property_id: str | None = None) -> list[str]:
    """``kind``: the kind of piece (``pipeline``), for a budget of that kind; ``property_id``: the property it is made for."""
    import json

    from brain_nexus.core import generation_activation as ga
    from brain_nexus.core import provider_prices

    ga.claim(conn, settings, config_sha256)
    provider_prices.seen(conn, config_sha256)
    return list(conn.execute(text("SELECT client_spend_run_problems(:a, CAST(:p AS jsonb), :c, :k, :r)"), {
        "a": automation_id, "p": json.dumps(dict(planned)), "c": config_sha256, "k": kind, "r": property_id}).scalar_one())


def open_run(conn: Connection, settings: Any, run_id: str, *, actor_id: str, attestation: str, planned: Mapping[str, int],
             config_sha256: str | None, automation_id: str | None = None) -> list[str]:
    """Record the paid run; the database counts what every other open run may still order. Empty = it may order."""
    import json

    from brain_nexus.core import generation_activation as ga
    from brain_nexus.core import provider_prices

    ga.claim(conn, settings, config_sha256)
    provider_prices.seen(conn, config_sha256)
    return list(conn.execute(text("SELECT client_spend_open_run(:e, :w, :t, :a, CAST(:p AS jsonb), :c)"), {
        "e": uuid.UUID(str(run_id)), "w": actor_id, "t": attestation, "a": automation_id, "p": json.dumps(dict(planned)),
        "c": config_sha256}).scalar_one())


def end_run(db: Any, tenant_id: str, brand_id: str, run_id: str) -> None:
    """The run orders nothing more; what it did not use is free again. No effect on any other run."""
    with db.scoped(tenant_id, brand_id) as conn:
        conn.execute(text("SELECT client_spend_end_run(:e)"), {"e": uuid.UUID(str(run_id))})


def in_force(conn: Connection, tenant_id: str) -> bool:
    """Has a named person allowed this client's money, and does it still count? (What is left of it is asked at each order.)"""
    return bool(conn.execute(text(
        "SELECT bool_or(kind = 'APPROVE' AND (expires_at IS NULL OR expires_at > now())) FROM (SELECT DISTINCT ON (coalesce(brand_id, ''), provider_id,"
        " automation_id) kind, expires_at FROM client_spend_approvals WHERE tenant_id=:t ORDER BY coalesce(brand_id, ''),"
        " provider_id, automation_id, seq DESC) x"), {"t": tenant_id}).scalar())


def details(codes: Sequence[str]) -> str:
    return "; ".join(problem(c)["detail"] for c in codes)


__all__ = ["MAX_DAYS", "MODE", "MONEY", "PERIODS", "PROVIDERS", "PURPOSE", "SWITCH", "TEXTS", "asks", "book", "ceilings", "closed", "deployed",
           "details", "development_lock", "end_run", "ended", "for_run", "in_force", "limit_of", "open_run", "order_problems", "paid_run",
           "problem", "run_problems"]

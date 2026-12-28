"""Development testing mode: paid tests on this installation on the owner's word alone (PROPOSED ADR-0072).

Three modes, decided here and in the database, never by a request:

1. ``development``  a named owner, at a terminal, authorizes a strictly capped test; the owner may also be the operator.
   Only with ``BN_ENV=development`` on a local installation, only for a client the DATABASE marks as an internal test
   client, only for requests of the named operator (a person, never a schedule or an event).
2. ``staging``      unchanged: ``activation_b91`` with an independent billing approver, a separate operator and a GO.
3. production       unchanged: HOLD (T19 -> T47 -> T50 -> T51) and the independent billing approval.

Nothing leads from 1 to 2 or 3: a development record is read only in the development environment, it is another table
with another purpose, and its outputs are test material that the publish gate refuses.

The owner's written test budget of 2026-12-26 is the limit: USD 10 for each provider (HyperFrames is paid from the HeyGen
wallet and shares its 10) and USD 40 together, spent, reserved and unclear amounts of the whole installation for ever. No
authorization above it is recorded here, and the database counts every order ever made against the recorded limit. Migration
0050 holds the older, higher figures (15 and 45) as an outer wall. A new authorization never resets the money. The mode stops itself (``STOPS``); after a
stop only a new typed authorization of the owner starts it again. The rates are verified by the owner only: the
independent verification stays PENDING, and nothing made in this mode is evidence for a gate or an acceptance.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import os
import uuid
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.connectors import activation_b91 as act

MODE = "development"
PURPOSE = "development_test"
LABEL = "development test, not approved for publication"
RATES = "OWNER_VERIFIED_INDEPENDENT_PENDING"
PROVIDERS = ("openai", "elevenlabs", "heygen", "cloudinary")
PROVIDER_CAP, TOTAL_CAP, STORAGE_CAP = 10_000_000, 40_000_000, 2_000_000_000  # docs/approvals/M44_OWNER_TEST_BUDGET_2026-12-26.md
MAX_FAILURES = 3
OUTPUT_CODE = "DEVELOPMENT_TEST_OUTPUT"  # the publish gate's refusal
STOPS = {
    "CAP_REACHED": "a spending or request limit was reached",
    "UNCERTAIN_CHARGE": "a provider may have charged for an order without a clear answer",
    "PROVIDER_FAILURES": "a provider failed three times in a row",
    "COST_ABOVE_RESERVED": "an order cost more than the amount reserved for it",
    "CONFIG_CHANGED": "the prices or models changed after the owner confirmed them",
    "ACCOUNT_MISMATCH": "the provider account no longer matches what the owner confirmed (plan or balance)",
    "BENCHMARK_FINISHED": "the test stage is finished",
    "STOPPED_BY_PERSON": "a person stopped the test",
}
CAP_CODES = frozenset({"DEVELOPMENT_REQUESTS_USED", "DEVELOPMENT_RUN_LIMIT", "DEVELOPMENT_DAY_LIMIT",
                       "DEVELOPMENT_PROVIDER_LIMIT", "DEVELOPMENT_TOTAL_LIMIT", "DEVELOPMENT_STORAGE_LIMIT"})
TEXTS = {
    "DEVELOPMENT_NOT_AUTHORIZED": "the owner has not authorized development testing for this provider",
    "DEVELOPMENT_CLIENT_NOT_INTERNAL": "development testing is for internal test clients only",
    "DEVELOPMENT_REVOKED": "the authorization was withdrawn",
    "DEVELOPMENT_SUPERSEDED": "a newer authorization replaced this one",
    "DEVELOPMENT_STOPPED": "development testing stopped itself or was stopped; the owner has to authorize it again",
    "DEVELOPMENT_EXPIRED": "the authorization has expired; the owner has to authorize it again",
    "DEVELOPMENT_REQUESTS_USED": "the authorized number of orders is used up",
    "DEVELOPMENT_REQUEST_LIMIT": "this order could cost more than the limit for one order",
    "DEVELOPMENT_RUN_LIMIT": "the limit of this test stage would be passed",
    "DEVELOPMENT_DAY_LIMIT": "the limit for one day would be passed",
    "DEVELOPMENT_PROVIDER_LIMIT": "the limit for this provider would be passed",
    "DEVELOPMENT_TOTAL_LIMIT": "the limit for all development tests together would be passed",
    "DEVELOPMENT_STORAGE_LIMIT": "the storage limit for development tests would be passed",
    "DEVELOPMENT_CONFIG_CHANGED": "the provider configuration changed after the owner confirmed it",
    "DEVELOPMENT_MODEL_NOT_ALLOWED": "the owner did not authorize this model",
    "DEVELOPMENT_PERSON_REQUIRED": "a development test is started by the named operator, never by a schedule or an event",
    "DEVELOPMENT_ACCOUNT_MISMATCH": "the provider account changed since the owner's authorization",
}
# reading stored test files needs no money: a finished or stopped test stays viewable until it expires or is withdrawn
READ_CODES = frozenset({"DEVELOPMENT_NOT_AUTHORIZED", "DEVELOPMENT_CLIENT_NOT_INTERNAL", "DEVELOPMENT_REVOKED",
                        "DEVELOPMENT_SUPERSEDED", "DEVELOPMENT_EXPIRED", "DEVELOPMENT_CONFIG_CHANGED"})
_person: contextvars.ContextVar[str | None] = contextvars.ContextVar("development_person", default=None)


# ---- where the mode exists at all -------------------------------------------------------------------------------------
def environment_problem(environ: Mapping[str, str] | None, settings: Any) -> str | None:
    """``None`` only on a local development installation. Unset, staging and production settings all refuse."""
    from brain_nexus.config.environment import DEPLOYED, DEVELOPMENT, ConfigError, canonical_env, image_profile
    from brain_nexus.config.settings import LOOPBACK

    env = os.environ if environ is None else environ
    try:
        if not env.get("BN_ENV") or canonical_env(env.get("BN_ENV")) != DEVELOPMENT:
            return "BN_ENV is not development"
        if canonical_env(settings.env) in DEPLOYED:
            return "the settings are those of staging or production"
    except ConfigError:
        return "BN_ENV is not development"
    if image_profile() == "production":
        return "this is a production image"
    if str(settings.pg_host).strip("[]") not in LOOPBACK:
        return "the database is not on this computer"
    return None


@contextlib.contextmanager
def started_by(actor_id: str, human: bool) -> Iterator[None]:
    """The person who started what runs inside; a storage upload carries no principal of its own."""
    tok = _person.set(actor_id if human else None)
    try:
        yield
    finally:
        _person.reset(tok)


# ---- reads --------------------------------------------------------------------------------------------------------------
def current(conn: Connection, tenant_id: str, provider_id: str, *, environ: Mapping[str, str] | None, settings: Any
            ) -> dict[str, Any] | None:
    """The authorization that decides for this provider, valid or not; ``None``: the staging rules decide (always so
    outside a development installation, and whenever an independent billing approval is in force)."""
    if environment_problem(environ, settings) is not None or act.billing_limit(conn, tenant_id, provider_id) is not None:
        return None
    row = conn.execute(text("SELECT * FROM development_authorizations WHERE tenant_id=:t AND provider_id=:p AND"
                            " kind='AUTHORIZE' ORDER BY seq DESC LIMIT 1"),
                       {"t": tenant_id, "p": provider_id}).mappings().first()
    return dict(row) if row else None


def live_providers(db: Any, settings: Any, tenant_id: str, *, environ: Mapping[str, str] | None = None) -> list[str]:
    """The providers that this client's development authorization covers at this moment; read-only."""
    with db.scoped(tenant_id) as conn:
        rows = [(p, current(conn, tenant_id, p, environ=environ, settings=settings)) for p in PROVIDERS]
        return [p for p, a in rows if a is not None and not database_problems(conn, a)]


def limit_of(a: Mapping[str, Any]) -> dict[str, Any]:
    """The authorization in the shape of the gateway's approved limit."""
    return {"max_microcredits": int(a["max_microcredits"]),
            "per_request_max_microcredits": int(a["per_request_max_microcredits"]),
            "per_run_max_microcredits": int(a["per_run_max_microcredits"]),
            "daily_max_microcredits": int(a["daily_max_microcredits"]), "purpose": PURPOSE,
            "requested_by": a["operator_actor_id"], "approved_by": a["actor_id"], "mode": MODE, "seq": int(a["seq"])}


def run_key(tenant_id: str, run_id: str | None) -> str:
    return hashlib.sha256(f"{tenant_id}\n{run_id or ''}".encode()).hexdigest()[:32]


def committed(conn: Connection, provider_id: str | None = None, *, tenant_id: str = "", run_id: str | None = None,
              today: bool = False) -> int:
    """What development tests of the whole installation have spent or reserved."""
    return sum(conn.execute(text(
        "SELECT spent, reserved FROM development_used(:p, :r, CASE WHEN :d THEN date_trunc('day', clock_timestamp()) END)"),
        {"p": provider_id, "r": run_key(tenant_id, run_id) if run_id else None, "d": today}).one())


def stored_bytes(conn: Connection) -> int:
    return int(conn.execute(text("SELECT development_stored_bytes()")).scalar_one())


def is_internal(conn: Connection, tenant_id: str) -> bool:
    return bool(conn.execute(text("SELECT is_internal_test_client(:t)"), {"t": tenant_id}).scalar_one())


def used_requests(conn: Connection, a: Mapping[str, Any]) -> int:
    return int(conn.execute(text("SELECT count(*) FROM development_ledger WHERE authorization_seq=:s AND kind IN"
                                 " ('reserve', 'upload')"), {"s": a["seq"]}).scalar_one())


def database_problems(conn: Connection, a: Mapping[str, Any], *, amount: int = 0, run_id: str | None = None,
                      nbytes: int = 0) -> list[str]:
    return list(conn.execute(text("SELECT development_problems(:s, :a, :r, :b)"), {
        "s": a["seq"], "a": amount, "r": run_key(a["tenant_id"], run_id), "b": nbytes}).scalar_one())


def account_view(facts: Any) -> dict[str, Any]:
    """What an authorization remembers of the accounts: plan, billing and balance, never an account id."""
    if facts is None:
        return {}
    e, h = facts.elevenlabs, facts.heygen
    return {"read_at": facts.read_at.isoformat(),
            "elevenlabs": {"plan": e.plan, "status": e.status} if e else None,
            "heygen": {"billing": h.billing, "plan": h.plan, "currency": h.currency, "balance": h.balance} if h else None}


def account_problem(conn: Connection, a: Mapping[str, Any], facts: Any) -> str | None:
    """A newer reading of the account that contradicts the one of the authorization."""
    then, now = dict(a["account_facts"] or {}), account_view(facts)
    prov = a["provider_id"]
    was, now_is = then.get(prov), now.get(prov)
    if not was or not now or datetime.fromisoformat(now["read_at"]) <= datetime.fromisoformat(then["read_at"]):
        return None
    if now_is is None:
        return "the newer reading has no answer from this account"
    if diff := [k for k in was if k != "balance" and was[k] != now_is[k]]:
        return f"changed: {', '.join(diff)}"
    if was.get("balance") is None or now_is.get("balance") is None:
        return None
    ours = sum(conn.execute(text("SELECT spent, reserved FROM development_used(:p, NULL, CAST(:s AS timestamptz))"),
                            {"p": prov, "s": then["read_at"]}).one())
    if now_is["balance"] < was["balance"] - ours / 1_000_000 - 0.01:
        return "the balance fell by more than these tests can have cost"
    return None


def problems(conn: Connection, a: Mapping[str, Any], *, config_sha256: str | None, model_ids: Sequence[str | None],
             actor_id: str | None, human: bool, amount: int = 0, run_id: str | None = None, nbytes: int = 0,
             facts: Any = None) -> list[dict[str, str]]:
    """Every reason why this authorization does not cover the order, as ``{"code", "detail"}``; read-only."""
    out = [{"code": c, "detail": TEXTS.get(c, c)} for c in database_problems(conn, a, amount=amount, run_id=run_id,
                                                                              nbytes=nbytes)]

    def miss(code: str, more: str = "") -> None:
        out.append({"code": code, "detail": TEXTS[code] + (f" ({more})" if more else "")})

    if not config_sha256 or a["config_sha256"] != config_sha256:
        miss("DEVELOPMENT_CONFIG_CHANGED")
    for m in model_ids:
        if not m or m not in (a["allowed_models"] or []):
            miss("DEVELOPMENT_MODEL_NOT_ALLOWED", m or "no model chosen")
    if not human or act.norm_name(actor_id) != act.norm_name(a["operator_actor_id"]):
        miss("DEVELOPMENT_PERSON_REQUIRED")
    if (why := account_problem(conn, a, facts)) is not None:
        miss("DEVELOPMENT_ACCOUNT_MISMATCH", why)
    return out


def facts_of(gateway: Any = None) -> Any:
    from brain_nexus.media import provider_accounts as pa

    return (getattr(gateway, "account_facts", None) or pa.load)()


# ---- the money (called by the gateway inside its own transaction) -----------------------------------------------------
def lock(conn: Connection) -> None:
    """One development order at a time in the installation; taken before the account row, never after it."""
    conn.execute(text("SELECT development_lock()"))


def book(conn: Connection, a: Mapping[str, Any], reservation_id: uuid.UUID, run_id: str | None) -> str | None:
    """Enter a reservation into the ledger; the database checks every limit once more. ``None`` = booked."""
    return conn.execute(text("SELECT development_book(:s, :r, :k)"), {
        "s": a["seq"], "r": reservation_id, "k": run_key(a["tenant_id"], run_id)}).scalar_one()


def book_upload(conn: Connection, a: Mapping[str, Any], nbytes: int) -> str | None:
    return conn.execute(text("SELECT development_book_upload(:s, :b)"), {"s": a["seq"], "b": nbytes}).scalar_one()


def uploader_problem(a: Mapping[str, Any]) -> str | None:
    who = _person.get()
    return None if who is not None and act.norm_name(who) == act.norm_name(a["operator_actor_id"]) \
        else "DEVELOPMENT_PERSON_REQUIRED"


def authorization_of(conn: Connection, reservation_id: uuid.UUID) -> dict[str, Any] | None:
    """The authorization a reservation was made under; ``None``: not a development order."""
    row = conn.execute(text("SELECT a.* FROM development_ledger l JOIN development_authorizations a ON"
                            " a.seq = l.authorization_seq WHERE l.reservation_id=:r AND l.kind='reserve'"),
                       {"r": reservation_id}).mappings().first()
    return dict(row) if row else None


def ended(conn: Connection, reservation_id: uuid.UUID) -> str | None:
    """Asked before every attempt: may this already reserved order still be sent?"""
    a = authorization_of(conn, reservation_id)
    if a is None:
        return None
    # its own booking counts in the limits, so only what ends an authorization is looked at
    return next((c for c in database_problems(conn, a) if c not in CAP_CODES), None)


# ---- stopping -----------------------------------------------------------------------------------------------------------
def stop(conn: Connection, code: str, *, provider_id: str | None = None, detail: str = "") -> int:
    """One stop ends every authorization of the installation recorded before it."""
    from brain_nexus.connectors import gateway_policy as gp

    return int(conn.execute(text(
        "INSERT INTO development_shutdowns (tenant_id, code, provider_id, detail) VALUES (current_setting('app.tenant_id'),"
        " :c, :p, :d) RETURNING seq"), {"c": code, "p": provider_id, "d": gp.safe_text(detail)[:300]}).scalar_one())


def stop_for(codes: Sequence[str]) -> str | None:
    """The automatic stop a refused order causes, if any."""
    if set(codes) & CAP_CODES:
        return "CAP_REACHED"
    if "DEVELOPMENT_CONFIG_CHANGED" in codes:
        return "CONFIG_CHANGED"
    return "ACCOUNT_MISMATCH" if "DEVELOPMENT_ACCOUNT_MISMATCH" in codes else None


def failures_in_a_row(conn: Connection, tenant_id: str, a: Mapping[str, Any]) -> int:
    n = 0
    for state, attempts in conn.execute(text(
            "SELECT p.state, p.attempts FROM provider_requests p JOIN development_ledger l ON l.reservation_id ="
            " p.reservation_id AND l.kind='reserve' WHERE p.tenant_id=:t AND l.authorization_seq=:s AND p.state NOT IN"
            " ('PENDING', 'SENT') ORDER BY l.seq DESC LIMIT 10"), {"t": tenant_id, "s": a["seq"]}):
        if state != "FAILED_NOT_CHARGED":
            break
        n += int(attempts)
    return n


def _audit(conn: Connection, settings: Any, p: Any, event: str, key: str, detail: dict[str, Any]) -> None:
    from brain_nexus.connectors import staging_usage as su
    from brain_nexus.core.contracts import EventStatus

    su._audit(conn, settings, p, f"development_testing.{event}", key, EventStatus.accepted, {"mode": MODE, **detail})


def stop_now(db: Any, settings: Any, p: Any, code: str, *, detail: str = "") -> int:
    """Stop in a transaction of its own, with an audit record. Everyone signed in to the client may stop, except somebody limited to
    one property: it stops the real tests of all of them."""
    from brain_nexus.core.clients import require_whole_brand

    require_whole_brand(p)
    with db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        seq = stop(conn, code, detail=detail)
        _audit(conn, settings, p, "stopped", f"development-stop:{seq}", {"code": code, "detail": detail[:300]})
    return seq


def covers(db: Any, settings: Any, p: Any, orders: Mapping[str, int], *, environ: Mapping[str, str] | None) -> bool:
    """Did the owner authorize, for every provider named, at least this many orders? (the small and the full stage in one
    decision: the end of the small stage then leaves the authorization open)"""
    t = p.scope.tenant_id
    with db.scoped(t, p.scope.brand_id) as conn:
        rows = {k: current(conn, t, k, environ=environ, settings=settings) for k in orders}
        return bool(rows) and all(a is not None and not database_problems(conn, a) and int(a["max_requests"]) >= orders[k]
                                  for k, a in rows.items())


def finish(db: Any, settings: Any, p: Any, *, environ: Mapping[str, str] | None, detail: str) -> bool:
    """The end of the authorized test ends the authorization; nothing happens when no development test was running."""
    t = p.scope.tenant_id
    with db.scoped(t, p.scope.brand_id) as conn:
        live = [a for prov in PROVIDERS if (a := current(conn, t, prov, environ=environ, settings=settings)) is not None
                and "DEVELOPMENT_STOPPED" not in database_problems(conn, a)]
    if live:
        stop_now(db, settings, p, "BENCHMARK_FINISHED", detail=detail)
    return bool(live)


# ---- the owner's authorization ------------------------------------------------------------------------------------------
def authorize(db: Any, settings: Any, p: Any, h: act.Human, *, environ: Mapping[str, str] | None, operator_actor_id: str,
              operator_name: str, limits: Mapping[str, Mapping[str, int]], models: Mapping[str, Sequence[str]],
              config_sha256: Mapping[str, str], expires_at: datetime, evidence_ref: str, facts: Any) -> dict[str, int]:
    """One typed decision of the named owner for all providers in ``limits`` (records ``development_authorizations``).

    The caller has shown the sentence at an interactive terminal (``openai_activation.confirm``; an AI or CI session is
    refused there). ``limits``: total, per_request, per_run, daily, requests and, for the store, bytes."""
    if (why := environment_problem(environ, settings)) is not None:
        raise act.ActivationError("DEVELOPMENT_ENVIRONMENT_REQUIRED", f"development testing is closed here: {why}")
    act._check_human(p, h, act.OWNER_ROLES)
    if h.attestation != "TTY_TYPED_PHRASE":
        raise act.ActivationError("HUMAN_REQUIRED", "the owner types this authorization at a terminal")
    if not act.valid_full_name(operator_name) or not (operator_actor_id or "").strip():
        raise act.ActivationError("OPERATOR_REQUIRED", "the operator's actor id and full name are required")
    if not limits or set(limits) - set(PROVIDERS):
        raise act.ActivationError("PROVIDER_NOT_ALLOWLISTED", "unknown provider")
    for prov, x in limits.items():
        for v in (x["total"], x["per_request"], x["per_run"], x["daily"], x["requests"]):
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                raise act.ActivationError("LIMIT_INVALID", f"{prov}: every limit is a whole number")
        if x["total"] > (0 if prov == "cloudinary" else PROVIDER_CAP):
            raise act.ActivationError("LIMIT_ABOVE_PROPOSAL", f"{prov}: at most {PROVIDER_CAP} microcredits; a higher "
                                      "limit needs a reviewed change of the code and the database")
    ref, exp = act._clean(evidence_ref, "evidence reference"), act._expiry(db, p, expires_at, act.MAX_EXPIRY)
    group, out, t = uuid.uuid4(), {}, p.scope.tenant_id
    with db.scoped(t) as conn:
        if not conn.execute(text("SELECT is_internal_test_client(:t)"), {"t": t}).scalar_one():
            raise act.ActivationError("DEVELOPMENT_CLIENT_NOT_INTERNAL", TEXTS["DEVELOPMENT_CLIENT_NOT_INTERNAL"])
        lock(conn)
        for prov, x in limits.items():
            row = {"g": group, "t": t, "p": prov, "a": h.actor_id, "n": " ".join(h.full_name.split()), "r": h.role,
                   "oa": operator_actor_id.strip(), "on": " ".join(operator_name.split()), "m": sorted(set(models[prov])),
                   "c": config_sha256[prov], "v": RATES, "mx": x["total"], "pr": x["per_request"], "ru": x["per_run"],
                   "d": x["daily"], "q": x["requests"], "b": x.get("bytes"), "f": json.dumps(account_view(facts)),
                   "e": ref, "x": exp}
            out[prov] = int(conn.execute(text(
                "INSERT INTO development_authorizations (authorization_id, tenant_id, provider_id, kind, environment, actor_id,"
                " human_name, human_role, human, attestation, operator_actor_id, operator_name, allowed_models, config_sha256,"
                " rate_verification, max_microcredits, per_request_max_microcredits, per_run_max_microcredits,"
                " daily_max_microcredits, max_requests, max_bytes, account_facts, evidence_ref, expires_at) VALUES (:g, :t, :p,"
                " 'AUTHORIZE', 'development', :a, :n, :r, true, 'TTY_TYPED_PHRASE', :oa, :on, :m, :c, :v, :mx, :pr, :ru, :d,"
                " :q, :b, CAST(:f AS jsonb), :e, :x) RETURNING seq"), row).scalar_one())
        _audit(conn, settings, p, "authorized", f"development-authorization:{group}", {
            "authorization_id": str(group), "owner": h.actor_id, "operator": operator_actor_id, "limits": {
                k: dict(v) for k, v in limits.items()}, "models": {k: sorted(set(models[k])) for k in limits},
            "expires_at": exp.isoformat(), "rate_verification": RATES, "evidence_ref": ref})
    return out


def revoke(db: Any, settings: Any, p: Any, *, reason: str) -> None:
    """Withdraw every development authorization of this client. Everyone signed in to the client may; never refused."""
    why = act._clean(reason, "reason")
    with db.scoped(p.scope.tenant_id) as conn:
        for prov in PROVIDERS:
            conn.execute(text(
                "INSERT INTO development_authorizations (authorization_id, tenant_id, provider_id, kind, environment, actor_id,"
                " human_name, human_role, human, evidence_ref) VALUES (:g, :t, :p, 'REVOKE', 'development', :a, :a, :r,"
                " :h, :e)"),
                {"g": uuid.uuid4(), "t": p.scope.tenant_id, "p": prov, "a": p.actor_id[:120],
                 "r": (sorted(p.roles) or ["system"])[0][:64], "h": bool(p.human), "e": why})
        _audit(conn, settings, p, "revoked", f"development-revoke:{uuid.uuid4()}", {"reason": why})


# ---- outputs -------------------------------------------------------------------------------------------------------------
def is_test_output(conn: Connection, tenant_id: str, brand_id: str | None, sha256: str | None,
                   execution_ids: Sequence[str] = ()) -> bool:
    """Was this file, a file it was made from, or this run made with provider media of an internal test client? Real
    provider media of such a client are always test material, whatever later decision exists."""
    if conn.execute(text("SELECT 1 FROM internal_test_clients WHERE tenant_id=:t"), {"t": tenant_id}).first() is None:
        return False
    if execution_ids and conn.execute(text("SELECT 1 FROM provider_request_links WHERE tenant_id=:t AND brand_id=:b AND"
                                           " execution_id = ANY(:e) LIMIT 1"), {
            "t": tenant_id, "b": brand_id, "e": list(execution_ids)}).first() is not None:
        return True
    seen: set[str] = set()
    todo = [sha256] if sha256 else []
    while todo:
        rows = conn.execute(text("SELECT source, synthetic, provenance FROM media_assets WHERE tenant_id=:t AND"
                                 " brand_id=:b AND sha256 = ANY(:s)"), {"t": tenant_id, "b": brand_id, "s": todo}).all()
        if any(src == "provider_generated" and not syn for src, syn, _p in rows):
            return True
        seen |= set(todo)
        if len(seen) > 2000:  # too long to follow: treated as test material, never as cleared
            return True
        todo = sorted({x for *_r, prov in rows for x in (prov or {}).get("derived_from") or () if len(x) == 64} - seen)
    return False


def publication_blocked(conn: Connection, tenant_id: str, brand_id: str | None, sha256: str, approval_id: Any) -> bool:
    """The publish gate's question: an approval may name the text of a run, so the run's own provider orders count too."""
    if conn.execute(text("SELECT 1 FROM internal_test_clients WHERE tenant_id=:t"), {"t": tenant_id}).first() is None:
        return False
    runs = [] if approval_id is None else [str(x) for x in conn.execute(text(
        "SELECT execution_id FROM brain_executions WHERE tenant_id=:t AND brand_id=:b AND (approval_id = CAST(:a AS uuid)"
        " OR result->'state'->>'approval_id' = CAST(:a AS text) OR result->'state'->'w16'->>'approval_id' = CAST(:a AS text))"),
        {"t": tenant_id, "b": brand_id, "a": str(approval_id)}).scalars()]
    return is_test_output(conn, tenant_id, brand_id, sha256, runs)


# ---- what the dashboards show ----------------------------------------------------------------------------------------------
def status(db: Any, settings: Any, tenant_id: str, *, environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Mode, limits, spent, reserved, left, and why it stopped. The money is that of the whole installation."""
    closed = environment_problem(environ, settings)
    with db.scoped(tenant_id) as conn:
        internal = bool(conn.execute(text("SELECT is_internal_test_client(:t)"), {"t": tenant_id}).scalar_one())
        staging = [p for p in PROVIDERS if act.billing_limit(conn, tenant_id, p) is not None]
        sums = {p: tuple(conn.execute(text("SELECT spent, reserved FROM development_used(:p, NULL, NULL)"), {"p": p}).one())
                for p in PROVIDERS}
        last = conn.execute(text("SELECT * FROM development_last_stop() WHERE seq IS NOT NULL")).mappings().first()
        rows, stopped, any_auth = [], None, False
        for p in PROVIDERS:
            a = current(conn, tenant_id, p, environ=environ, settings=settings)
            any_auth |= a is not None
            spent, reserved = sums.get(p, (0, 0))
            cap = 0 if p == "cloudinary" else PROVIDER_CAP if a is None else min(int(a["max_microcredits"]), PROVIDER_CAP)
            codes = ["DEVELOPMENT_NOT_AUTHORIZED"] if a is None else database_problems(conn, a)
            if a is not None and last is not None and last["seq"] > a["seq"]:
                stopped = {"code": last["code"], "reason": STOPS[last["code"]], "provider_id": last["provider_id"],
                           "detail": last["detail"], "stopped_at": last["created_at"]}
            rows.append({"provider_id": p, "ready": not codes, "reasons": [
                {"code": c, "message": TEXTS.get(c, c)} for c in codes], "limit_microcredits": cap,
                "spent_microcredits": spent, "reserved_microcredits": reserved,
                "remaining_microcredits": max(0, cap - spent - reserved),
                "per_request_microcredits": int(a["per_request_max_microcredits"]) if a else None,
                "per_run_microcredits": int(a["per_run_max_microcredits"]) if a else None,
                "daily_microcredits": int(a["daily_max_microcredits"]) if a else None,
                "requests_used": used_requests(conn, a) if a else 0, "max_requests": int(a["max_requests"]) if a else None,
                "expires_at": a["expires_at"] if a else None, "operator": a["operator_name"] if a else None,
                "authorized_by": a["human_name"] if a else None})
    spent, reserved = (sum(x[i] for x in sums.values()) for i in (0, 1))
    return {"mode": "staging" if staging else MODE if any_auth else "none",
            "ready": any(r["ready"] and r["provider_id"] != "cloudinary" for r in rows),
            "available_here": closed is None and internal, "closed_because": closed or (
                None if internal else TEXTS["DEVELOPMENT_CLIENT_NOT_INTERNAL"]),
            "providers": rows, "total_limit_microcredits": TOTAL_CAP, "total_spent_microcredits": spent,
            "total_reserved_microcredits": reserved,
            "total_remaining_microcredits": max(0, TOTAL_CAP - spent - reserved), "stopped": stopped,
            "label": LABEL, "rate_verification": RATES, "counts_as_gate_evidence": False,
            "read_at": datetime.now(timezone.utc)}


__all__ = ["CAP_CODES", "LABEL", "MODE", "OUTPUT_CODE", "PROVIDERS", "PROVIDER_CAP", "READ_CODES", "STOPS", "TOTAL_CAP",
           "authorize", "book", "book_upload", "committed", "current", "ended", "environment_problem", "facts_of",
           "failures_in_a_row", "finish", "is_test_output", "limit_of", "lock", "problems", "publication_blocked", "revoke",
           "started_by", "status", "stop", "stop_for", "stop_now", "used_requests"]

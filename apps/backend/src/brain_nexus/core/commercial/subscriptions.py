"""One live subscription per client: its state, its periods and what it allows (T38, contract K21; migration 0065).

draft      agreed, waits for the first payment          trial      a period without a price
active     works                                        grace      a payment is late; work goes on until ``grace_until``
suspended  a payment stayed away, or a person stopped it; no new work until it is paid or a person restores it
expired    over; no new work, unless a person decided that the client goes on without a subscription

Time does the rest: ``advance`` records every step that is due, at the moment it was due and in one order, whenever somebody
looks or starts work. The result is therefore the same however late it runs, and no clock process is needed. Terms, price
version and the credits of each kind of piece are kept as agreed until the next period.

A client that never had a subscription works under its own limits as before. Nothing here takes money: a payment can only
come through ``payments``, and there only from the stand-in gateway.
"""

from __future__ import annotations

import calendar
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.config.settings import load_settings
from brain_nexus.core.access_scope import whole_client
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import PLAN_LIMIT_MAX, ClientError, ClientStore, _json, require_platform_admin, row
from brain_nexus.core.commercial import invoices, prices, wallet, work_exceptions
from brain_nexus.core.commercial.common import ARTICLE, PIPELINES, audit_both, client_of, known_client, now_utc, sees_documents, words
from brain_nexus.core.notifications import notify

CLOCK = "system:subscription-clock"
WORKS = ("trial", "active", "grace")
COLS = ("subscription_id, tenant_id, plan_id, plan_version, terms, charges, price_version, billing_period, state, period_no, anchor,"
        " period_start, period_end, grace_until, payment_needed, ends_at_period_end, after_end, next_plan, add_ons, simulated, version,"
        " created_by, created_at, updated_at")
LIMIT_TEXT = {"max_brands": "brands", "max_accounts": "accounts", "max_automations": "automations",
              "max_concurrent_runs": "pieces at the same time"}
REFUSED = {"draft": ("SUBSCRIPTION_NOT_STARTED", "the subscription waits for its first payment: no new work can start"),
           "suspended": ("SUBSCRIPTION_SUSPENDED", "the subscription is suspended: no new work can start until it is paid or restored"),
           "expired": ("SUBSCRIPTION_ENDED", "the subscription has ended: no new work can start. Ask the platform team for a new subscription, or for"
                                             " permission to work without one for a while"),
           "none": ("SUBSCRIPTION_MISSING", "there is no subscription, so no new paid work can start. Ask the platform team to start one, or to allow"
                                            " work without one for a while. Everything that exists can still be read and exported")}


def period_after(start: datetime, period: str, anchor: datetime) -> datetime:
    """One month or year later, on the day of the anchor (or the last day of a shorter month)."""
    m = start.month - 1 + (1 if period == "month" else 12)
    y, m = start.year + m // 12, m % 12 + 1
    return start.replace(year=y, month=m, day=min(anchor.day, calendar.monthrange(y, m)[1]))


def price_of(sub: dict[str, Any]) -> int | None:
    return sub["terms"][f"price_{sub['billing_period']}_paisa"]


def _latest(conn: Connection, tenant: str, *, lock: bool = False) -> dict[str, Any] | None:
    r = conn.execute(text(f"SELECT {COLS} FROM client_subscriptions WHERE tenant_id=:t ORDER BY (state <> 'expired') DESC,"
                          " created_at DESC LIMIT 1" + (" FOR UPDATE" if lock else "")), {"t": tenant}).mappings().first()
    return dict(r) if r else None


def _event(conn: Connection, sub: dict[str, Any], event: str, was: str | None, at: datetime, actor: str, detail: dict[str, Any]) -> None:
    conn.execute(text("INSERT INTO client_subscription_events (tenant_id, subscription_id, version, event, from_state, to_state,"
                      " happened_at, detail, actor_id) VALUES (:t, :s, :v, :e, :f, :to, :at, CAST(:d AS jsonb), :a)"),
                 {"t": sub["tenant_id"], "s": sub["subscription_id"], "v": sub["version"], "e": event, "f": was, "to": sub["state"],
                  "at": at, "d": _json(detail), "a": actor})


def _move(conn: Connection, sub: dict[str, Any], event: str, at: datetime, actor: str, detail: dict[str, Any] | None = None,
          settings: Any = None, **new: Any) -> dict[str, Any]:
    cast = {"terms", "charges", "next_plan", "add_ons"}
    sets = ", ".join(f"{k}=CAST(:{k} AS jsonb)" if k in cast else f"{k}=:{k}" for k in new)
    args = {k: (_json(v) if k in cast and v is not None else v) for k, v in new.items()}
    r = conn.execute(text(f"UPDATE client_subscriptions SET {sets + ', ' if sets else ''}version=version+1 WHERE tenant_id=:_t AND"
                          f" subscription_id=:_s AND version=:_v RETURNING {COLS}"),
                     {**args, "_t": sub["tenant_id"], "_s": sub["subscription_id"], "_v": sub["version"]}).mappings().first()
    if r is None:
        raise ClientError(409, "VERSION_CONFLICT", "the subscription changed since it was read")
    out = dict(r)
    _event(conn, out, event, sub["state"], at, actor, detail or {})
    audit_both(conn, settings or load_settings(), out["tenant_id"], actor, f"commercial.subscription_{event}",
               f"subscription:{out['subscription_id']}", {"from": sub["state"], "to": out["state"], **(detail or {})})
    return out


def _limits(conn: Connection, tenant: str, plan_id: str, terms: dict[str, Any], add_ons: list[dict[str, Any]], actor: str) -> None:
    """The limits a plan names, with the add-ons the client keeps. What it already has stays, also above a lower limit."""
    new = {k: min(PLAN_LIMIT_MAX[k], int(v) + sum(int(a["amount"]) for a in add_ons if a["kind"] == k))
           for k, v in (terms.get("limits") or {}).items() if k in PLAN_LIMIT_MAX}
    conn.execute(text("UPDATE tenants SET plan_id=:p, version=version+1, updated_at=now() WHERE tenant_id=:t"), {"p": plan_id, "t": tenant})
    sets = "".join(f", {k}=:{k}" for k in new)
    conn.execute(text(f"UPDATE client_entitlements SET plan_id=:p{sets}, version=version+1, updated_by=:a, updated_at=now() WHERE"
                      " tenant_id=:t"), {**new, "p": plan_id, "a": actor, "t": tenant})


def _credits_end(sub: dict[str, Any], end: datetime) -> datetime | None:
    """Credits that end with their period stay for the days of grace when the client must pay first."""
    if sub["terms"].get("unused_credits") == "stay":
        return None
    return end + timedelta(days=int(sub["terms"]["grace_days"]) if sub["payment_needed"] else 0)


def _give_period(conn: Connection, sub: dict[str, Any], no: int, end: datetime, actor: str) -> None:
    n = int(sub["terms"][f"credits_{sub['billing_period']}_microcredits"])
    if n:
        wallet.give(conn, sub["tenant_id"], n, f"period:{sub['subscription_id']}:{no}", actor, "included",
                    f"credits of the plan, period {no}", _credits_end(sub, end))


def _period_lines(sub: dict[str, Any], effect: dict[str, Any]) -> list[dict[str, Any]] | None:
    """``None``: the price is not decided, so there is no document. An add-on without a price is left out for the same reason."""
    price = price_of(sub)
    if price is None:
        return None
    word = "month" if sub["billing_period"] == "month" else "year"
    lines = [{"text": f"{sub['terms'].get('plan_name') or sub['plan_id']}, one {word}", "quantity": 1, "unit_paisa": price,
              "amount_paisa": price, "effect": effect}]
    for a in sub["add_ons"]:
        if a["kind"] != "credits" and a.get("price_paisa") is not None:
            lines.append({"text": f"{a['name']}, one {word}", "quantity": 1, "unit_paisa": a["price_paisa"], "amount_paisa": a["price_paisa"]})
    return lines if sum(x["amount_paisa"] for x in lines) > 0 else None


def _begin_period(conn: Connection, sub: dict[str, Any], at: datetime, actor: str, event: str, *, paid: bool = False,
                  settings: Any = None) -> dict[str, Any]:
    """The next paid period starts at ``at``: change of plan if one waits, price version of that moment, document, credits."""
    nxt = sub["next_plan"]
    if nxt:
        sub = {**sub, **{k: nxt[k] for k in ("plan_id", "plan_version", "terms", "billing_period")}}
    price = prices.in_force(conn, at)
    if price is None:
        raise ClientError(409, "PRICE_NOT_DECIDED", "no credit price was in force at the start of the period")
    anchor = sub["anchor"] or at
    end = period_after(at, sub["billing_period"], anchor)
    no = sub["period_no"] + 1
    lines = _period_lines(sub, {"kind": "period", "no": no})
    must_pay = sub["payment_needed"] and lines is not None and not paid
    out = _move(conn, sub, event, at, actor, {"period_no": no, "plan_id": sub["plan_id"], "price_version": price["version"],
                                              "document": "none: the price is not decided or zero" if lines is None else "drafted"},
                settings, state="grace" if must_pay else "active", plan_id=sub["plan_id"], plan_version=sub["plan_version"],
                terms=sub["terms"], billing_period=sub["billing_period"], charges=price["charges"], price_version=price["version"],
                period_no=no, anchor=anchor, period_start=at, period_end=end, next_plan=None,
                grace_until=at + timedelta(days=int(sub["terms"]["grace_days"])) if must_pay else None)
    if nxt:
        _limits(conn, sub["tenant_id"], sub["plan_id"], sub["terms"], sub["add_ons"], actor)
    if lines is not None and not paid:
        invoices.draft(conn, sub["tenant_id"], actor, lines, subscription_id=sub["subscription_id"], price_version=price["version"],
                       period_key=f"{sub['subscription_id']}:{no}", period=(at, end))
    if not must_pay:
        _give_period(conn, out, no, end, actor)
    return out


def _due(sub: dict[str, Any], now: datetime) -> str | None:
    if sub["state"] == "grace" and sub["grace_until"] <= now and sub["grace_until"] <= sub["period_end"]:
        return "suspend"
    if sub["state"] in WORKS and sub["period_end"] <= now:
        return "end" if sub["ends_at_period_end"] or sub["state"] == "grace" else "renew"
    if sub["state"] == "suspended" and sub["period_end"] <= now:
        return "end"
    return None


def advance(conn: Connection, tenant: str, now: datetime | None = None) -> dict[str, Any] | None:
    """The subscription as it stands now, with every due step recorded. The transaction is scoped to the client."""
    now = now or now_utc()
    sub = _latest(conn, tenant)
    if sub is not None and sub["state"] != "expired" and conn.execute(
            text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tenant}).scalar() == "archived":
        sub = _move(conn, sub, "expired", now, CLOCK, {"why": "the client was archived"}, state="expired")
    if sub is not None and _due(sub, now):
        conn.execute(text("SELECT 1 FROM client_entitlements WHERE tenant_id=:t FOR UPDATE"), {"t": tenant})  # same order as a new run
        sub = _latest(conn, tenant, lock=True)
        while sub is not None and (step := _due(sub, now)):
            if step == "suspend":
                sub = _move(conn, sub, "suspended", sub["grace_until"], CLOCK, {"why": "no payment within the days of grace"}, state="suspended")
                _tell(conn, sub, "critical", "Subscription suspended", "The payment stayed away. No new work can start until it is paid.")
            elif step == "end":
                sub = _move(conn, sub, "expired", sub["period_end"], CLOCK, {"why": "the period is over"}, state="expired")
                _tell(conn, sub, "warning", "Subscription ended", "The last period is over.")
            else:
                sub = _begin_period(conn, sub, sub["period_end"], CLOCK, "renewed")
                if sub["state"] == "grace":
                    _tell(conn, sub, "warning", "Payment expected", f"Work goes on until {sub['grace_until']:%d %b %Y}.")
    wallet.expire_due(conn, tenant, now)
    return sub


def _tell(conn: Connection, sub: dict[str, Any], severity: str, title: str, detail: str) -> None:
    notify(conn, sub["tenant_id"], f"subscription.{sub['state']}", severity, title, detail, "subscription", str(sub["subscription_id"]),
           dedup_key=f"subscription:{sub['subscription_id']}:{sub['version']}")


# ---- what a subscription allows: asked by the server wherever work starts --------------------------------------------------
def allowed(conn: Connection, tenant: str, now: datetime | None = None) -> dict[str, Any] | None:
    """The live subscription, or ``None`` when the client may work without one: an exception is recorded for it, or it was agreed that work
    goes on after the end. ``ClientError`` when no new work may start; that is the rule for a client without a subscription."""
    sub = advance(conn, tenant, now)
    if sub is not None and sub["state"] in WORKS:
        return sub
    if _without(conn, tenant, sub, now or now_utc()):
        return None
    code, why = REFUSED["none" if sub is None else sub["state"]]
    raise ClientError(403, code, why)


def _without(conn: Connection, tenant: str, sub: dict[str, Any] | None, now: datetime) -> bool:
    """May paid work start although no subscription is running? A subscription that is paused or waits for its payment decides itself."""
    if sub is not None and sub["state"] != "expired":
        return False
    return (sub is not None and sub["after_end"] == "GO_ON") or work_exceptions.in_force(conn, tenant, sub, now)


def check_piece(sub: dict[str, Any], pipeline: str, platform: str | None) -> int:
    """The credits one piece uses, when the plan includes its kind and its platform."""
    t = sub["terms"]
    if t.get("pipelines") is not None and pipeline not in t["pipelines"]:
        raise ClientError(403, "PLAN_KIND_NOT_INCLUDED", f"the plan does not include this kind of content: {(PIPELINES | ARTICLE).get(pipeline, pipeline)}",
                          {"included": t["pipelines"]})
    check_platform(sub, platform)
    if pipeline not in sub["charges"]:
        raise ClientError(409, "CREDIT_PRICE_UNKNOWN", "no credits are agreed for this kind of content")
    return int(sub["charges"][pipeline])


def check_platform(sub: dict[str, Any] | None, platform: str | None) -> None:
    allowed_ones = (sub or {}).get("terms", {}).get("platforms")
    if platform is not None and allowed_ones is not None and platform not in allowed_ones:
        raise ClientError(403, "PLAN_PLATFORM_NOT_INCLUDED", f"the plan does not include {platform}", {"included": allowed_ones})


def hold_piece(conn: Connection, tenant: str, brand: str, key: str, pipeline: str, actor: str, *, work_kind: str,
               platform: str | None = None) -> dict[str, Any] | None:
    """Everything a new piece needs from the subscription: allowed, included, paid with credits. ``None``: no subscription."""
    sub = allowed(conn, tenant)
    if sub is None:
        return None
    sub = with_article(conn, sub)
    n = check_piece(sub, pipeline, platform)
    return wallet.hold(conn, tenant, brand, key, n, actor, work_kind=work_kind, pipeline=pipeline,
                       price_version=sub.get("article_price_version", sub["price_version"]) if pipeline in ARTICLE else sub["price_version"])


def with_article(conn: Connection, sub: dict[str, Any]) -> dict[str, Any]:
    """The subscription with the credits of an article, also when it had no price yet as the period began: the rule of ``work_credits.price_of``.
    Without an approved price nothing is added, and the piece is refused."""
    from brain_nexus.core.commercial import work_credits

    if "article" in sub["charges"]:
        return sub
    try:
        n, version = work_credits.price_of(conn, sub, "article")
    except ClientError:
        return sub
    return {**sub, "charges": {**sub["charges"], "article": n}, "article_price_version": version}


# ---- a payment was verified (called by ``payments`` in its transaction) ------------------------------------------------------
def paid(conn: Connection, settings: Any, tenant: str, inv: dict[str, Any], actor: str) -> None:
    """What the paid lines stand for happens now, once: the document can be paid only once and every grant has a key."""
    sub = _latest(conn, tenant, lock=True)
    if sub is None or sub["subscription_id"] != inv["subscription_id"] or sub["state"] == "expired":
        return  # the money is recorded; what to do about an ended subscription is a person's decision
    now = now_utc()
    for line in inv["lines"]:
        e = line.get("effect") or {}
        if e.get("kind") == "period" and sub["state"] == "draft":
            sub = _begin_period(conn, sub, now, actor, "started", paid=True, settings=settings)
        elif e.get("kind") == "period":
            if e["no"] == sub["period_no"] and sub["state"] in ("grace", "suspended"):
                sub = _move(conn, sub, "restored", now, actor, {"why": "paid", "document": inv["number"]}, settings, state="active",
                            grace_until=None)
            if e["no"] <= sub["period_no"]:
                _give_period(conn, sub, e["no"], inv["period_end"] or sub["period_end"], actor)
        elif e.get("kind") == "add_on":
            sub = _add(conn, settings, sub, e["add_on"], actor, f"addon:{inv['invoice_id']}")


def _add(conn: Connection, settings: Any, sub: dict[str, Any], a: dict[str, Any], actor: str, key: str) -> dict[str, Any]:
    if a["kind"] == "credits":
        wallet.give(conn, sub["tenant_id"], int(a["amount"]), key, actor, "add_on", a["name"], _credits_end(sub, sub["period_end"]))
        return _move(conn, sub, "credits_added", now_utc(), actor, {"add_on": a["add_on_id"], "microcredits": a["amount"]}, settings)
    conn.execute(text(f"UPDATE client_entitlements SET {a['kind']}=least({a['kind']} + :n, :m), version=version+1, updated_by=:a,"
                      " updated_at=now() WHERE tenant_id=:t"), {"n": a["amount"], "m": PLAN_LIMIT_MAX[a["kind"]], "a": actor, "t": sub["tenant_id"]})
    return _move(conn, sub, "limit_added", now_utc(), actor, {"add_on": a["add_on_id"], "limit": a["kind"], "more": a["amount"]}, settings,
                 add_ons=[*sub["add_ons"], a])


# ---- pages --------------------------------------------------------------------------------------------------------------------
def _view(conn: Connection, sub: dict[str, Any] | None, *, client: bool) -> dict[str, Any]:
    if sub is None:
        return {"subscription": None, "history": []}
    s = row(sub)
    t = sub["terms"]
    price = price_of(sub)
    out = {k: s[k] for k in ("subscription_id", "plan_id", "plan_version", "billing_period", "state", "period_no", "period_start",
                             "period_end", "grace_until", "payment_needed", "ends_at_period_end", "after_end", "add_ons", "simulated",
                             "version", "price_version", "created_at")}
    out |= {"plan_name": t.get("plan_name") or sub["plan_id"], "price_paisa": price,
            "credits_per_period_microcredits": t[f"credits_{sub['billing_period']}_microcredits"], "unused_credits": t.get("unused_credits", "end"),
            "grace_days": t["grace_days"], "pipelines": t.get("pipelines"), "platforms": t.get("platforms"),
            "charges": {k: n for k, n in {k: with_article(conn, sub)["charges"].get(k) for k in PIPELINES | ARTICLE}.items() if n or k in PIPELINES}, "terms_status": t.get("status"),
            "offered_add_ons": t.get("add_ons") or [],
            "works": sub["state"] in WORKS,
            "next_plan": sub["next_plan"] and {"plan_id": sub["next_plan"]["plan_id"], "plan_name": sub["next_plan"]["terms"].get("plan_name"),
                                                "billing_period": sub["next_plan"]["billing_period"]}}
    events = [row(e) for e in conn.execute(text("SELECT event, from_state, to_state, happened_at, detail, actor_id, recorded_at FROM"
                                                " client_subscription_events WHERE tenant_id=:t ORDER BY seq DESC LIMIT 100"),
                                           {"t": sub["tenant_id"]}).mappings()]
    keep = ("event", "from_state", "to_state", "happened_at") if client else ("event", "from_state", "to_state", "happened_at", "detail",
                                                                              "actor_id", "recorded_at")
    return {"subscription": out, "history": [{k: e[k] for k in keep} for e in events]}


def view_of(conn: Connection, tenant: str, sub: dict[str, Any] | None, *, client: bool) -> dict[str, Any]:
    """The subscription, the exception from it, and whether new paid work may start."""
    out = _view(conn, sub, client=client)
    may = (sub is not None and sub["state"] in WORKS) or _without(conn, tenant, sub, now_utc())
    if out["subscription"]:
        out["subscription"]["works"] = may
    return {**out, "may_work": may, "exception": work_exceptions.view(conn, tenant, sub, client=client)}


class Subscriptions:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    # ---- the client ------------------------------------------------------------------------------------------------------------
    def mine(self, p: Principal) -> dict[str, Any]:
        """The client's own plan and credits. No supplier cost, no cost basis, no spread, no other client."""
        t = client_of(p)
        # a person of one brand, or of chosen brands (T17), sees the pieces of these only
        chosen = p.brands is not None
        own = p.brands if chosen else frozenset({p.scope.brand_id}) if p.scope.brand_id is not None else None
        with whole_client(), self.db.scoped(t) as conn:  # the credits belong to the whole client; what of it is shown is decided below
            sub = advance(conn, t)
            out = view_of(conn, t, sub, client=True)
            ent = conn.execute(text("SELECT max_brands, max_accounts, max_automations, max_concurrent_runs, credit_allocation_microcredits"
                                    " FROM client_entitlements WHERE tenant_id=:t"), {"t": t}).mappings().first()
            used = {"max_brands": "brands", "max_accounts": "social_accounts", "max_automations": "automations"}
            limits = [{"limit": k, "text": LIMIT_TEXT[k], "allowed": ent[k] if ent else None,
                       "in_use": conn.execute(text(f"SELECT count(*) FROM {used[k]} WHERE tenant_id=:t AND status <> 'archived'"),
                                              {"t": t}).scalar_one() if k in used and not chosen else None} for k in LIMIT_TEXT]
            w = wallet.wallet_view(conn, t, since=sub["period_start"] if sub else None, brands=own)
            price = prices.in_force(conn, now_utc())
        if chosen:  # no total may count what such a person cannot open
            w |= {k: None for k in ("available_microcredits", "held_microcredits", "used_microcredits", "used_this_period_microcredits", "balanced")}
            w["ending"] = []
        docs = sees_documents(p)
        if not docs and out["subscription"]:
            out["subscription"]["price_paisa"], out["history"] = None, []
        return {**out, "limits": limits, "credits": w, "sees_documents": docs, "own_brands_only": own is not None,
                "monthly_credit_limit_microcredits": (ent["credit_allocation_microcredits"] or None) if ent and not (
                    sub and sub["state"] != "expired") else None,
                "credit_price": None if price is None or not docs else {"version": price["version"], "currency": price["currency"],
                                                                        "micropaisa": price["credit_price_micropaisa"], "status": price["status"]},
                "payments_on": False}

    # ---- the platform administrator ----------------------------------------------------------------------------------------------
    def view(self, p: Principal, tenant: str) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            return view_of(conn, tenant, advance(conn, tenant), client=False)

    def overview(self, p: Principal) -> dict[str, Any]:
        """Every client with its subscription and free credits, each read in its own scope."""
        require_platform_admin(p)
        store, items = ClientStore(self.db, self.settings), []
        for tid in store.tenant_ids():
            with self.db.scoped(tid) as conn:
                t = conn.execute(text("SELECT coalesce(display_name, name) AS name, status FROM tenants WHERE tenant_id=:t"), {"t": tid}).mappings().one()
                sub = advance(conn, tid)
                whole = view_of(conn, tid, sub, client=False)
                v = whole["subscription"]
                w = wallet.wallet_view(conn, tid, since=sub["period_start"] if sub else None, limit=0)
                open_docs = conn.execute(text(
                    "SELECT count(*) FILTER (WHERE status='DRAFT'), count(*) FILTER (WHERE status='ISSUED' AND kind='INVOICE' AND NOT"
                    " EXISTS (SELECT 1 FROM client_invoice_events e WHERE e.invoice_id=i.invoice_id AND e.event='paid')) FROM"
                    " client_invoices i WHERE tenant_id=:t"), {"t": tid}).one()
            items.append({"tenant_id": tid, "name": t["name"], "client_status": t["status"], "state": v and v["state"],
                          "plan_name": v and v["plan_name"], "period_end": v and v["period_end"], "works": whole["may_work"],
                          "available_microcredits": w["available_microcredits"], "held_microcredits": w["held_microcredits"],
                          "used_this_period_microcredits": w["used_this_period_microcredits"], "draft_documents": open_docs[0],
                          "unpaid_documents": open_docs[1]})
        store._audit_platform_read(p, "commercial.clients_viewed", {"clients": len(items)})
        return {"items": items}

    def _plan(self, conn: Connection, plan_id: str) -> tuple[dict[str, Any], int]:
        t = prices.terms_of(conn, plan_id)
        if t is None or not t["active"]:
            raise ClientError(422, "PLAN_WITHOUT_TERMS", "this plan has no terms yet, or is switched off; enter its terms first")
        return {**t["terms"], "limits": t["limits"], "plan_name": t["name"], "status": t["status"]}, t["version"]

    def start(self, p: Principal, tenant: str, body: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        why = words(body["reason"], "reason", 5)
        with self.db.scoped(tenant) as conn:
            if known_client(conn, tenant) == "archived":
                raise ClientError(409, "CLIENT_ARCHIVED", "an archived client gets no subscription")
            conn.execute(text("SELECT 1 FROM client_entitlements WHERE tenant_id=:t FOR UPDATE"), {"t": tenant})
            old = advance(conn, tenant)
            if old is not None and old["state"] != "expired":
                raise ClientError(409, "SUBSCRIPTION_EXISTS", "the client has a subscription; change or end it first")
            terms, version = self._plan(conn, body["plan_id"])
            now = conn.execute(text("SELECT clock_timestamp()")).scalar_one()
            price = prices.in_force(conn, now)
            if price is None:
                raise ClientError(409, "PRICE_NOT_DECIDED", "enter what a credit costs first (Prices)")
            if body["with_trial"] and not terms["trial_days"]:
                raise ClientError(422, "NO_TRIAL", "this plan has no trial")
            if body["payment_needed"] and not terms[f"price_{body['billing_period']}_paisa"]:
                raise ClientError(409, "PRICE_NOT_DECIDED", "the price of this plan is not decided, so no payment can be asked for")
            end = now + timedelta(days=terms["trial_days"]) if body["with_trial"] else None
            sid = uuid.uuid4()
            conn.execute(text(
                "INSERT INTO client_subscriptions (subscription_id, tenant_id, plan_id, plan_version, terms, charges, price_version,"
                " billing_period, state, period_start, period_end, payment_needed, created_by) VALUES (:s, :t, :p, :v, CAST(:te AS"
                " jsonb), CAST(:c AS jsonb), :pv, :bp, :st, :ps, :pe, :pn, :a)"),
                {"s": sid, "t": tenant, "p": body["plan_id"], "v": version, "te": _json(terms), "c": _json(price["charges"]),
                 "pv": price["version"], "bp": body["billing_period"], "st": "trial" if end else "draft", "ps": now if end else None,
                 "pe": end, "pn": body["payment_needed"], "a": p.actor_id})
            sub = _latest(conn, tenant, lock=True)
            assert sub is not None
            _event(conn, sub, "agreed", None, now, p.actor_id, {"reason": why})
            audit_both(conn, self.settings, tenant, p.actor_id, "commercial.subscription_agreed", f"subscription:{sid}",
                       {"plan_id": body["plan_id"], "plan_version": version, "trial": bool(end), "reason": why})
            _limits(conn, tenant, body["plan_id"], terms, [], p.actor_id)
            if end:
                if terms["trial_microcredits"]:
                    wallet.give(conn, tenant, terms["trial_microcredits"], f"trial:{sid}", p.actor_id, "trial", "credits of the trial", end)
            elif body["payment_needed"]:
                invoices.draft(conn, tenant, p.actor_id, _period_lines(sub, {"kind": "period", "no": 1}) or [], subscription_id=sid,
                               price_version=price["version"], period_key=f"{sid}:1")
            else:
                sub = _begin_period(conn, sub, now, p.actor_id, "started", settings=self.settings)
            return view_of(conn, tenant, _latest(conn, tenant), client=False)

    def _live(self, conn: Connection, tenant: str, expected: int) -> dict[str, Any]:
        known_client(conn, tenant)
        conn.execute(text("SELECT 1 FROM client_entitlements WHERE tenant_id=:t FOR UPDATE"), {"t": tenant})
        advance(conn, tenant)
        sub = _latest(conn, tenant, lock=True)
        if sub is None:
            raise ClientError(404, "NOT_FOUND", "the client has no subscription")
        if sub["version"] != expected:
            raise ClientError(409, "VERSION_CONFLICT", "the subscription changed since it was read", {"version": sub["version"]})
        return sub

    def change_plan(self, p: Principal, tenant: str, body: dict[str, Any]) -> dict[str, Any]:
        """``now``: the new limits and the additional credits count at once, the new price from the next period (nobody has
        decided how to charge the rest of a period). ``period_end``: everything changes with the next period."""
        require_platform_admin(p)
        why = words(body["reason"], "reason", 5)
        with self.db.scoped(tenant) as conn:
            sub = self._live(conn, tenant, body["expected_version"])
            if sub["state"] not in WORKS:
                raise ClientError(409, "INVALID_TRANSITION", f"a subscription that is {sub['state']} cannot change its plan")
            terms, version = self._plan(conn, body["plan_id"])
            nxt = {"plan_id": body["plan_id"], "plan_version": version, "terms": terms, "billing_period": body["billing_period"]}
            if body["when"] == "period_end":
                sub = _move(conn, sub, "change_planned", now_utc(), p.actor_id, {"plan_id": body["plan_id"], "reason": why}, self.settings, next_plan=nxt)
            else:
                if body["billing_period"] != sub["billing_period"]:
                    raise ClientError(422, "VALIDATION_FAILED", "month or year changes only with the next period")
                key = f"credits_{sub['billing_period']}_microcredits"
                more = int(terms[key]) - int(sub["terms"][key]) if sub["state"] == "active" else 0
                sub = _move(conn, sub, "plan_changed", now_utc(), p.actor_id, {"plan_id": body["plan_id"], "reason": why, "more_microcredits": max(0, more)},
                            self.settings, plan_id=body["plan_id"], plan_version=version, terms=terms, next_plan=None)
                _limits(conn, tenant, body["plan_id"], terms, sub["add_ons"], p.actor_id)
                if more > 0:
                    wallet.give(conn, tenant, more, f"upgrade:{sub['subscription_id']}:{sub['version']}", p.actor_id, "included",
                                "additional credits of the larger plan", _credits_end(sub, sub["period_end"]))
            return view_of(conn, tenant, sub, client=False)

    def act(self, p: Principal, tenant: str, body: dict[str, Any]) -> dict[str, Any]:
        """``end_later`` / ``keep`` (undo it) / ``end_now`` / ``suspend`` / ``restore`` / ``go_on`` / ``stop`` (after the end)."""
        require_platform_admin(p)
        why, what = words(body["reason"], "reason", 5), body["action"]
        with self.db.scoped(tenant) as conn:
            sub = self._live(conn, tenant, body["expected_version"])
            state, now = sub["state"], now_utc()

            def go(event: str, ok: bool, **new: Any) -> dict[str, Any]:
                if not ok:
                    raise ClientError(409, "INVALID_TRANSITION", f"this is not possible while the subscription is {state}")
                return _move(conn, sub, event, now, p.actor_id, {"reason": why}, self.settings, **new)

            after = {"after_end": "GO_ON" if body.get("go_on_without") else "STOP"}
            if what == "end_later":
                sub = go("end_planned", state in ("trial", "active", "grace"), ends_at_period_end=True, next_plan=None, **after)
            elif what == "keep":
                sub = go("end_cancelled", state in ("trial", "active", "grace") and sub["ends_at_period_end"], ends_at_period_end=False)
            elif what == "end_now":
                sub = go("expired", state != "expired", state="expired", **after)
            elif what == "suspend":
                sub = go("suspended", state in ("trial", "active", "grace"), state="suspended")
            elif what == "restore":
                sub = go("restored", state == "suspended", state="active", grace_until=None)
            else:
                sub = go("after_end_changed", state == "expired", after_end="GO_ON" if what == "go_on" else "STOP")
            return view_of(conn, tenant, sub, client=False)

    def add_on(self, p: Principal, tenant: str, body: dict[str, Any]) -> dict[str, Any]:
        """Counts at once, or, when this client pays first and it has a price, when its document is paid."""
        require_platform_admin(p)
        why = words(body["reason"], "reason", 5)
        with self.db.scoped(tenant) as conn:
            sub = self._live(conn, tenant, body["expected_version"])
            if sub["state"] not in WORKS:
                raise ClientError(409, "INVALID_TRANSITION", f"a subscription that is {sub['state']} gets no add-on")
            a = next((x for x in sub["terms"].get("add_ons") or [] if x["add_on_id"] == body["add_on_id"]), None)
            if a is None:
                raise ClientError(404, "NOT_FOUND", "the agreed plan has no such add-on")
            line = None if not a.get("price_paisa") else [{"text": a["name"], "quantity": 1, "unit_paisa": a["price_paisa"], "amount_paisa": a["price_paisa"]}]
            if line and sub["payment_needed"]:
                invoices.draft(conn, tenant, p.actor_id, [{**line[0], "effect": {"kind": "add_on", "add_on": a}}],
                               subscription_id=sub["subscription_id"], price_version=sub["price_version"])
                sub = _move(conn, sub, "add_on_ordered", now_utc(), p.actor_id, {"add_on": a["add_on_id"], "reason": why}, self.settings)
            else:
                if line:
                    invoices.draft(conn, tenant, p.actor_id, line, subscription_id=sub["subscription_id"], price_version=sub["price_version"])
                sub = _add(conn, self.settings, sub, a, p.actor_id, f"addon:{sub['subscription_id']}:{sub['version']}")
            return view_of(conn, tenant, sub, client=False)


__all__ = ["CLOCK", "Subscriptions", "WORKS", "advance", "allowed", "check_piece", "check_platform", "hold_piece", "paid", "period_after", "price_of"]

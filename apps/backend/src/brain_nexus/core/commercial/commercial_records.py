"""What the runs of W31 (plan and payments of a client) and W32 (its separation from others) look at, read from the stored records
(Mission 45; sandbox, pre-T00). Nobody types these facts, and nothing here is changed, billed, exported or deleted.

Each question becomes one ``check``: GOOD, PROBLEM (a person should look), URGENT (a rule was broken) or UNKNOWN (nothing is recorded
about it, which is never good). A person of one brand reads the result, so it names no amount, no document, no other brand and no other
client; the pages of the client's administrator show those.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.config import provisional_defaults as pd
from brain_nexus.core import limit_refusals
from brain_nexus.core.commercial import payments, second, subscriptions, work_exceptions
from brain_nexus.core.commercial.common import as_operator, now_utc
from brain_nexus.core.guardian import connections

GOOD, PROBLEM, URGENT, UNKNOWN = "GOOD", "PROBLEM", "URGENT", "UNKNOWN"
LIMITS = {"max_brands": "brands", "max_accounts": "social_accounts", "max_automations": "automations"}
# a sample of the records that matter most; that every table has its rule at all is tested by test_b96_rls_catalog
PROBED = ("brands", "social_accounts", "client_team_members", "content_index", "approvals", "provider_requests", "client_invoices",
          "client_subscriptions", "payment_events", "credit_reservations", "privacy_requests", "auth_sessions")


def _check(step: int, what: str, state: str, words: str) -> dict[str, Any]:
    return {"step": step, "what": what, "state": state, "text": words}


def _rule(step: int, what: str, broken: int, good: str, bad: str, state: str = URGENT) -> dict[str, Any]:
    return _check(step, what, state if broken else GOOD, f"{broken} {bad}" if broken else good)


def _day(at: datetime) -> str:
    return f"{at:%d %b %Y}"


# ---- W31 ------------------------------------------------------------------------------------------------------------------------
def _plan(conn: Connection, t: dict[str, Any], sub: dict[str, Any] | None) -> list[dict[str, Any]]:
    if sub is None:
        if work_exceptions.in_force(conn, t["t"], None, now_utc()):
            return [_check(1, "subscription", UNKNOWN, "the client has no subscription and works under a recorded exception: no plan limits its work")]
        return [_check(1, "subscription", PROBLEM, "the client has no subscription and no exception: no new paid work can start")]
    works = sub["state"] in subscriptions.WORKS
    if works:
        words = "a payment is late; work goes on until " + _day(sub["grace_until"]) if sub["state"] == "grace" else (
            "it works until " + _day(sub["period_end"]))
    else:
        words = "it has ended and the client works on without one" if sub["state"] == "expired" and sub["after_end"] == "GO_ON" else (
            subscriptions.REFUSED[sub["state"]][1])
    out = [_check(1, "subscription", GOOD if sub["state"] in ("trial", "active") else PROBLEM, words)]
    with as_operator(conn):
        price = conn.execute(text(f"SELECT {second.counts('CREDIT_PRICE')} FROM credit_price_versions e WHERE e.version=:v"),
                             {"v": sub["price_version"]}).scalar()
        terms = conn.execute(text(f"SELECT {second.counts('PLAN_TERMS')} FROM plan_terms e WHERE e.plan_id=:p AND e.version=:v"),
                             {"p": sub["plan_id"], "v": sub["plan_version"]}).scalar()
    out.append(_rule(1, "price and terms", (not price) + (not terms), "the price and the terms of this period count: entered by one person and"
                     " approved by another, or from before that rule", "of the price and the terms of this period do not count"))
    # a stop that lasts less than a minute may only be the order of two writes
    late = conn.execute(text(
        "SELECT count(*) FROM credit_reservations r WHERE tenant_id=:t AND brand_id IS NULL AND (SELECT bool_and(coalesce(s.to_state, '') IN"
        " ('draft', 'suspended', 'expired')) FROM (VALUES (r.created_at), (r.created_at + interval '1 minute')) AS at(moment) LEFT JOIN LATERAL"
        " (SELECT to_state FROM client_subscription_events e WHERE e.tenant_id=:t AND e.recorded_at <= at.moment ORDER BY e.seq DESC LIMIT 1) s"
        " ON true)"), t).scalar_one()
    out.append(_rule(1, "work after a stop", late, "no work was charged while the subscription did not work",
                     "holds of credits came into being while the subscription did not work"))
    kinds = sub["terms"].get("pipelines")
    if kinds is not None and works:
        other = conn.execute(text("SELECT count(*) FROM credit_reservations WHERE tenant_id=:t AND brand_id IS NULL AND unit IS NULL"
                                  " AND created_at >= :s AND pipeline <> ALL(:k)"), {**t, "s": sub["period_start"], "k": list(kinds)}).scalar_one()
        out.append(_rule(1, "kinds of content", other, "every piece of this period is of a kind the plan includes",
                         "pieces of this period are of a kind the plan does not include"))
    ent = conn.execute(text(f"SELECT {', '.join(LIMITS)} FROM client_entitlements WHERE tenant_id=:t"), t).mappings().first()
    over = [subscriptions.LIMIT_TEXT[k] for k, table in LIMITS.items() if ent and ent[k] is not None and conn.execute(text(
        f"SELECT count(*) FROM {table} WHERE tenant_id=:t AND status <> 'archived'"), t).scalar_one() > ent[k]]
    # what a client has stays when its plan becomes smaller; only new ones are refused
    out.append(_check(1, "limits", UNKNOWN if ent is None else PROBLEM if over else GOOD, "no limits are recorded" if ent is None else
                      "more than the plan allows: " + ", ".join(over) if over else "brands, accounts and automations are within the plan"))
    began = sub["period_start"] or sub["created_at"]  # before its first payment a subscription has no period yet
    refused, since = limit_refusals.counted(conn, t["t"], began), _day(began)
    out.append(_check(1, "refused at a limit", GOOD, f"since {since} something new was refused because a limit of the plan was reached: " + ", ".join(
        f"{subscriptions.LIMIT_TEXT[k]} {n} times" for k, n in refused.items()) if refused else
                      f"nothing was refused at a limit of the plan since {since}"))
    return out


def _payments(conn: Connection, t: dict[str, Any], on: bool) -> list[dict[str, Any]]:
    out = [_check(2, "payment provider", PROBLEM, "no real payment provider is chosen: every recorded payment is a stand-in"
                  + ("" if on else ", and payments are switched off"))]
    seen: dict[str, int] = {r[0]: r[1] for r in conn.execute(text("SELECT outcome, count(*) FROM payment_events WHERE tenant_id=:t GROUP BY outcome"), t)}
    odd = sum(n for k, n in seen.items() if k not in ("ACCEPTED", "STILL_WAITING", "IGNORED_TYPE"))
    if not seen:
        out.append(_check(2, "messages about payments", UNKNOWN, "none was received"))
    else:
        out.append(_rule(2, "messages about payments", odd, "every signed message fits its payment (an unsigned one is refused and not kept)",
                         "signed messages did not fit a payment; nothing was changed by them", PROBLEM))
    paid = "EXISTS (SELECT 1 FROM client_invoice_events p WHERE p.invoice_id=i.invoice_id AND p.event='paid')"
    free = conn.execute(text(
        f"SELECT count(*) FROM credit_ledger_entries g JOIN client_invoices i ON i.tenant_id=g.tenant_id AND i.kind='INVOICE' AND NOT {paid} LEFT JOIN"
        " client_subscriptions s ON s.subscription_id=i.subscription_id WHERE g.tenant_id=:t AND g.brand_id IS NULL AND g.kind='grant' AND"
        " (g.idempotency_key = 'addon:' || i.invoice_id OR (s.payment_needed AND g.idempotency_key = 'period:' || i.period_key))"), t).scalar_one()
    out.append(_rule(2, "credits before payment", free, "no credits were given for a document that waits for its payment",
                     "documents gave credits although their payment was never confirmed"))
    lone = conn.execute(text(
        f"SELECT count(*) FROM client_invoices i WHERE tenant_id=:t AND {paid} AND NOT EXISTS (SELECT 1 FROM payment_intents n JOIN payment_events e ON"
        " e.gateway=n.gateway AND e.gateway_ref=n.gateway_ref AND e.outcome='ACCEPTED' WHERE n.invoice_id=i.invoice_id AND n.state='succeeded')"), t).scalar_one()
    out.append(_rule(2, "paid documents", lone, "each paid document has its confirmed payment", "documents count as paid without a confirmed payment"))
    return out


def _documents(conn: Connection, t: dict[str, Any]) -> list[dict[str, Any]]:
    n = conn.execute(text(
        "SELECT count(*) FILTER (WHERE status='ISSUED') AS issued, count(*) FILTER (WHERE status='DRAFT') AS drafts,"
        " count(*) FILTER (WHERE status='ISSUED' AND total_paisa IS NULL) AS no_tax,"
        " count(*) FILTER (WHERE net_paisa <> (SELECT sum((x->>'amount_paisa')::bigint) FROM jsonb_array_elements(lines) x) OR"
        " total_paisa <> net_paisa + tax_paisa) AS wrong,"
        " count(*) FILTER (WHERE status='ISSUED' AND kind='INVOICE' AND net_paisa < (SELECT coalesce(sum(c.net_paisa), 0) FROM client_invoices c"
        " WHERE c.corrects=i.invoice_id AND c.status='ISSUED')) AS over FROM client_invoices i WHERE tenant_id=:t"), t).mappings().one()
    gaps = conn.execute(text("SELECT coalesce(sum(most - n), 0) FROM (SELECT count(*) AS n, max(right(number, 5)::int) AS most FROM client_invoices"
                             " WHERE tenant_id=:t AND number IS NOT NULL GROUP BY left(number, length(number) - 5)) x"), t).scalar_one()
    out = [_check(3, "documents", UNKNOWN, "no document was issued yet")] if not n["issued"] else [
        _rule(3, "documents", n["wrong"] + n["over"] + int(gaps), "every document adds up, no correction exceeds its invoice and no number is missing",
              "documents do not add up, are corrected beyond their amount or are missing in the numbers")]
    if n["no_tax"]:
        out.append(_check(3, "taxes", PROBLEM, "documents were issued before a tax rate was decided"))
    if n["drafts"]:
        out.append(_check(3, "drafts", PROBLEM, "documents wait to be issued"))
    broken = conn.execute(text(
        "SELECT count(*) FROM (SELECT from_state, lag(to_state) OVER (PARTITION BY subscription_id ORDER BY seq) AS was FROM"
        " client_subscription_events WHERE tenant_id=:t) x WHERE was IS NOT NULL AND from_state IS DISTINCT FROM was"), t).scalar_one()
    known = conn.execute(text("SELECT 1 FROM client_subscription_events WHERE tenant_id=:t LIMIT 1"), t).first()
    out.append(_rule(3, "history of the subscription", broken, "every change follows the one before it", "changes do not follow the one before") if known
               else _check(3, "history of the subscription", UNKNOWN, "there is none"))
    return out


def read_w31(db: Any, settings: Any, tenant: str, brand: str, now: datetime | None = None) -> dict[str, Any]:
    t = {"t": tenant}
    with db.scoped(tenant) as conn:
        sub = subscriptions.advance(conn, tenant, now)
        return {"recorded": [*_plan(conn, t, sub), *_payments(conn, t, payments.payments_on()), *_documents(conn, t)]}


# ---- W32 ------------------------------------------------------------------------------------------------------------------------
def _accounts(conn: Connection, t: dict[str, Any]) -> list[dict[str, Any]]:
    rows = conn.execute(text("SELECT account_id, platform, status, approval_required, live_enabled FROM social_accounts WHERE tenant_id=:t"
                             " AND brand_id=:b AND status <> 'archived' ORDER BY platform, account_id"), t).mappings().all()
    if not rows:
        return [_check(1, "accounts", UNKNOWN, "the brand has no account yet")]
    real = {x["account_id"]: x for x in connections.read(conn, t["t"]) if not x["test_connection"]}
    out = []
    for i, r in enumerate(rows, 1):
        link = real.get(r["account_id"])
        ok = link is not None and link["state"] == "ok"
        out.append(_check(1, f"account {i} ({r['platform']})", GOOD if ok else PROBLEM, "connected" if ok else link["text"] if link else
                          "its connection is a stand-in: nothing reaches the platform" if r["status"] == "connected_synthetic" else
                          "it is not connected: it stays held"))
    out.append(_rule(1, "approval before publishing", sum(not r["approval_required"] or r["live_enabled"] for r in rows),
                     "every account asks a person before anything is published", "accounts would publish without asking a person"))
    return out


def _separation(conn: Connection, t: dict[str, Any], credits: dict[str, Any] | None) -> list[dict[str, Any]]:
    foreign = sum(conn.execute(text(f"SELECT count(*) FROM {table} WHERE tenant_id <> :t"), t).scalar_one() for table in PROBED)
    out = [_rule(2, "records of other clients", foreign, f"asked for in {len(PROBED)} kinds of records just now: none can be read",
                 "records of other clients can be read")]
    # one second: the last request and the stop may be written in either order
    late = conn.execute(text(
        "SELECT count(*) FROM auth_sessions a JOIN client_team_members m ON m.tenant_id=a.tenant_id AND m.actor_id=a.actor_id WHERE a.tenant_id=:t"
        " AND m.status='disabled' AND ((a.revoked_at IS NULL AND a.absolute_expires_at > now()) OR a.last_seen_at > m.updated_at + interval '1 second')"),
        t).scalar_one()
    out.append(_rule(2, "people without access any more", late, "nobody whose access was taken away is signed in or came back",
                     "sign-ins of people whose access was taken away are open or were used afterwards"))
    if credits is None:
        out.append(_check(2, "own credits", UNKNOWN, "the client has no credits of its own"))
    else:
        out.append(_check(2, "own credits", GOOD if credits["status"] == "GREEN" else PROBLEM, credits["why"]
                          + "; they are counted for this client alone, so no other client is stopped by it"))
    return out


def _privacy(conn: Connection, t: dict[str, Any], now: datetime) -> list[dict[str, Any]]:
    asked = conn.execute(text("SELECT kind, state, not_before, result FROM privacy_requests WHERE tenant_id=:t"), t).mappings().all()
    taken = [r for r in asked if r["kind"] == "EXPORT" and r["state"] == "done"]
    out = [_rule(3, "exports", sum(not (r["result"] or {}).get("sha256") for r in taken), "each export left a proof of what was in it",
                 "exports have no proof of what was in them", PROBLEM) if taken else _check(3, "exports", UNKNOWN, "the client took no data along yet")]
    held = conn.execute(text("SELECT 1 FROM legal_holds h WHERE tenant_id=:t AND kind='PLACED' AND NOT EXISTS (SELECT 1 FROM legal_holds x WHERE"
                             " x.lifts=h.entry_id) LIMIT 1"), t).first() is not None
    if held:
        out.append(_check(3, "legal hold", PROBLEM, "data of this client must not be deleted now"))
    for r in asked:
        if r["kind"] != "DELETION" or r["state"] not in ("requested", "approved"):
            continue
        due = r["state"] == "approved" and r["not_before"] <= now
        out.append(_check(3, "deletion", PROBLEM, "the client asked for it: nobody decided yet" if r["state"] == "requested" else
                          "the waiting period is over: it can be carried out" if due and not held else "it waits for the end of the legal hold" if due else
                          "it was approved and waits until " + _day(r["not_before"])))
    unknown = conn.execute(text(
        "SELECT count(*) FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='tenant_id' AND NOT a.attisdropped WHERE c.relkind='r'"
        " AND c.relnamespace='public'::regnamespace AND NOT EXISTS (SELECT 1 FROM privacy_rules p WHERE p.table_name=c.relname)")).scalar_one()
    out.append(_rule(3, "what a deletion erases", unknown, "it is decided for every kind of record", "kinds of records have no decision yet", PROBLEM))
    return out


def _rights(conn: Connection, t: dict[str, Any]) -> dict[str, Any]:
    n = conn.execute(text("SELECT count(*) AS files, count(*) FILTER (WHERE license_status NOT IN ('CLEARED', 'SYNTHETIC')) AS open FROM media_assets"
                          " WHERE tenant_id=:t AND brand_id=:b"), t).mappings().one()
    if not n["files"]:
        return _check(3, "rights of files", UNKNOWN, "the brand has no files yet")
    return _rule(3, "rights of files", n["open"], "the rights of every file of this brand are known",
                 "files of this brand have no cleared right: whether they may be handed on is not known", PROBLEM)


def read_w32(db: Any, settings: Any, tenant: str, brand: str, now: datetime | None = None) -> dict[str, Any]:
    from brain_nexus.agents.central_brain import credit_client

    now, t = now or now_utc(), {"t": tenant, "b": brand}
    credits = credit_client.health(db, tenant, pd.LOW_RUNWAY_DAYS, now)
    with db.scoped(tenant) as conn:
        whole = [*_separation(conn, t, credits), *_privacy(conn, t, now)]
    with db.scoped(tenant, brand) as conn:
        return {"recorded": [*_accounts(conn, t), *whole, _rights(conn, t)]}


READ: dict[str, Callable[..., dict[str, Any]]] = {"W31": read_w31, "W32": read_w32}
__all__ = ["GOOD", "PROBLEM", "PROBED", "READ", "UNKNOWN", "URGENT", "read_w31", "read_w32"]

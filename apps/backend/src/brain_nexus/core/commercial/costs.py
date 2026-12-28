"""What the suppliers cost, for the platform administrator only (T29 to T31, T46; migration 0065).

``Orders`` reads every order of every client in the client's own scope and tells for whom and for what it was: client, brand,
platform, workflow, role, kind of content, piece, attempt. ``Costs`` adds up, and never mixes what is known with what is not:
reconciled, measured, estimated and unknown stay apart, an order without an exchange rate has no rupees, and simulated orders
are only counted. What a person enters (rates, shared costs, invoices of providers) is in ``books``.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, require_platform_admin
from brain_nexus.core.commercial import orders
from brain_nexus.core.commercial.common import ARTICLE, GATEWAY_CURRENCY, PIPELINES, half_up, words
from brain_nexus.core.contracts import format_utc

CLASSES = ("reconciled", "measured", "estimated", "unknown", "not_charged", "simulated")
GROUPS = {"provider": "provider_id", "client": "tenant_id", "brand": "brand_id", "platform": "platform", "role": "role_id",
          "department": "department", "workflow": "workflow_id", "format": "format", "piece": "content_id", "attempt": "attempt",
          "operation": "operation", "model": "model_id", "day": "day", "part": "part", "file": "asset_sha256"}
NAMES = {"client": "client_name", "brand": "brand_name", "role": "role_name", "workflow": "workflow_name", "piece": "content_title", "file": "content_title"}
DELIVERED = ("COMPLETED", "COMPLETED_WITH_HOLDS", "AWAITING_EVIDENCE", "AWAITING_REVIEW", "AWAITING_APPROVAL")
UNCLEAR = ("UNCERTAIN", "SENT", "PENDING")
IST = timezone(timedelta(hours=5, minutes=30))
MAX_DAYS, MAX_ORDERS = 400, 20_000


def window(start: date | None, end: date | None) -> tuple[datetime, datetime]:
    """Whole days in India, the end not included. Without dates: the last thirty days."""
    last = end or datetime.now(IST).date()
    first = start or last - timedelta(days=29)
    if last < first or (last - first).days > MAX_DAYS:
        raise ClientError(422, "VALIDATION_FAILED", f"choose a period of 1 to {MAX_DAYS} days")
    return datetime(first.year, first.month, first.day, tzinfo=IST), datetime(last.year, last.month, last.day, tzinfo=IST) + timedelta(days=1)


def _delivered(run_status: str | None, decision: str | None, passed: bool | None) -> bool:
    """A piece is there when it waits for its decision or was approved; a run held before that made nothing."""
    return run_status in DELIVERED and decision != "REJECTED" and (run_status != "COMPLETED_WITH_HOLDS" or bool(passed))


def _names() -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """Of the pinned registry: name and department of every role, and the name of every workflow."""
    from brain_nexus.agents.central_brain.service import default_registry

    reg = default_registry()
    return {k: (a.name, a.department) for k, a in reg.agents.items()}, {k: w.name for k, w in reg.workflows.items()}


class Orders:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.store = db, settings, ClientStore(db, settings)

    def of_client(self, tenant: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
        """Every order of one client in the period, newest first, with everything that is stored about it."""
        orders.catch_up(self.db, tenant)
        with self.db.scoped(tenant) as conn:
            name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"), {"t": tenant}).scalar()
            got = [dict(r) for r in conn.execute(text(
                f"SELECT {orders.ORDER_COLS} FROM provider_requests WHERE tenant_id=:t AND created_at >= :s AND created_at < :e"
                " ORDER BY created_at DESC LIMIT :n"), {"t": tenant, "s": start, "e": end, "n": MAX_ORDERS}).mappings()]
            if not got:
                return []
            real = [o for o in got if not o["synthetic"]]
            orders.lock_prices(conn, *real)  # evidence that a person entered for the time of the order counts from now on
            staging = orders.staging_of(conn, tenant, [o["idempotency_key"] for o in real])
            locks: dict[Any, dict[str, Any]] = {}
            for x in conn.execute(text("SELECT request_id, kind, ref, currency, rate, amount_micro, example FROM usage_price_locks WHERE"
                                       " tenant_id=:t AND request_id = ANY(:r)"), {"t": tenant, "r": [o["request_id"] for o in real]}).mappings():
                locks.setdefault(x["request_id"], {})[x["kind"]] = dict(x)
            lines = {r.request_id: r for r in conn.execute(text(
                "SELECT request_id, max(execution_id) AS run, max(role_id) AS role, max(step_id) AS step, max(provider_account_ref) AS account, max(asset_sha256) AS asset FROM usage_records WHERE tenant_id=:t"
                " AND recorded_by=:by AND request_id = ANY(:r) GROUP BY request_id"),
                {"t": tenant, "by": orders.RECORDER, "r": [str(o["request_id"]) for o in got]})}
            brands = {r[0]: r[1] for r in conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t"), {"t": tenant})}
        links: dict[str, Any] = {}
        for b in {o["brand_id"] for o in got if o["brand_id"]}:
            with self.db.scoped(tenant, b) as conn:
                for x in conn.execute(text(
                        "SELECT request_key, nullif(max(execution_id), '') AS run, max(role) AS part, max(need_id) AS need, max(asset_sha256) AS"
                        " asset FROM provider_request_links WHERE tenant_id=:t AND brand_id=:b AND request_key = ANY(:k) GROUP BY request_key"),
                        {"t": tenant, "b": b, "k": [o["idempotency_key"] for o in got if o["brand_id"] == b]}).mappings():
                    links[x["request_key"]] = dict(x)
        runs = {o["request_id"]: (links.get(o["idempotency_key"]) or {}).get("run") or getattr(lines.get(str(o["request_id"])), "run", None)
                or orders.run_and_step(o)[0] for o in got}
        with self.db.scoped(tenant) as conn:
            pieces = self._pieces(conn, tenant, sorted({r for r in runs.values() if r}))
        (people, flows), seen, out = _names(), {}, []  # type: ignore[var-annotated]
        for o in reversed(got):  # oldest first: the attempts of one part are counted in their order
            link, run, line = links.get(o["idempotency_key"]) or {}, runs[o["request_id"]], lines.get(str(o["request_id"]))
            piece, role = pieces.get(run or "") or {}, line.role if line else None
            same = (run, link.get("need") or (line.step if line else None), o["operation"])
            seen[same] = seen.get(same, 0) + 1
            klass, micro = orders.cost(o, staging.get(o["idempotency_key"]))
            who, department = people.get(role or "", (None, None))
            out.append({
                "request_id": str(o["request_id"]), "tenant_id": tenant, "client_name": name, "brand_id": o["brand_id"],
                "brand_name": brands.get(o["brand_id"]), "provider_id": o["provider_id"], "account": line.account if line else None,
                "operation": o["operation"], "model_id": o["model_id"],
                "state": o["state"], "attempt": seen[same] if run and same[1] else None, "tries": o["attempts"], "part": link.get("part"),
                "asset_sha256": link.get("asset") or (line.asset if line else None),  # the file the order made, once it is stored
                "role_id": role, "role_name": who, "department": department, "workflow_id": piece.get("workflow"),
                "workflow_name": flows.get(piece.get("workflow") or ""), "execution_id": run,
                "content_id": piece.get("content_id"), "content_title": piece.get("title"), "platform": piece.get("platform"),
                "format": piece.get("format"), "delivered": piece.get("delivered"), "decision": piece.get("decision"),
                "checked": piece.get("checked"), "input_units": o["input_units"], "output_units": o["output_units"],
                "provider_credits": o["credits_used"], "day": o["created_at"].astimezone(IST).date().isoformat(),
                "created_at": format_utc(o["created_at"]),
                "seconds": round((o["updated_at"] - o["created_at"]).total_seconds(), 1) if o["state"] == "SUCCEEDED" else None,
                "synthetic": bool(o["synthetic"]), "cost": orders.money(klass, micro, locks.get(o["request_id"]) or {})})
        return out[::-1]

    @staticmethod
    def _pieces(conn: Connection, tenant: str, runs: list[str]) -> dict[str, dict[str, Any]]:
        """What each run made: its place in the content list, its workflow, what the checks and the people said."""
        if not runs:
            return {}
        # a piece goes on in the version that a person edited: what that one became counts for the orders of the first
        now = {r["run"]: r["now"] for r in conn.execute(text(
            "WITH RECURSIVE v AS (SELECT r AS run, r AS now, 0 AS n FROM unnest(CAST(:r AS text[])) r UNION ALL SELECT v.run,"
            " e.execution_id::text, v.n + 1 FROM v JOIN brain_executions e ON e.tenant_id=:t AND"
            " e.objective->'manual_edit'->>'source_run_id' = v.now) SELECT DISTINCT ON (run) run, now FROM v WHERE n > 0 ORDER BY run, n DESC"),
            {"t": tenant, "r": runs}).mappings()}
        out = {}
        for r in conn.execute(text(
                "SELECT e.execution_id, e.spec_workflow_id, e.objective->>'kind' AS kind, e.objective->>'pipeline' AS pipeline,"
                " e.result->>'run_status' AS run_status, e.result->'state'->>'title' AS title, a.decision, (SELECT s->>'status' FROM"
                " jsonb_array_elements(CASE jsonb_typeof(e.result->'stages') WHEN 'array' THEN e.result->'stages' ELSE '[]' END) s"
                " WHERE s->>'key'='evaluation' LIMIT 1) AS checked,"
                " jsonb_path_exists(e.result, '$.stages[*] ? (@.key == \"approval\" && @.status == \"PASS\")') AS passed FROM brain_executions e LEFT JOIN approvals a ON a.tenant_id=e.tenant_id"
                " AND a.approval_id::text = e.result->'state'->>'approval_id' WHERE e.tenant_id=:t AND e.execution_id::text = ANY(:r)"),
                {"t": tenant, "r": [*runs, *now.values()]}).mappings():
            made = r["kind"] == "production_run_b9c"
            out[str(r["execution_id"])] = {
                "workflow": r["spec_workflow_id"], "format": r["pipeline"], "title": r["title"], "platform": None, "decision": r["decision"],
                "checked": r["checked"], "delivered": _delivered(r["run_status"], r["decision"], r["passed"]) if made else None,
                "content_id": f"pr-{r['execution_id']}" if made else None}
        for run, last in now.items():
            if run in out and last in out:
                out[run] |= {k: out[last][k] for k in ("title", "decision", "delivered")}
        for r in conn.execute(text(  # a piece that an automation made is listed under the automation's first run
                "SELECT r.detail->'result'->>'run_id' AS run, o.run_id AS root FROM automation_runs r JOIN automation_runs o ON"
                " o.tenant_id=r.tenant_id AND o.idempotency_key = split_part(split_part(r.idempotency_key, ':retry:', 1), ':auto:', 1)"
                " WHERE r.tenant_id=:t AND (r.detail->'result'->>'run_id') = ANY(:r)"), {"t": tenant, "r": runs}).mappings():
            if r["run"] in out:
                out[r["run"]]["content_id"] = f"ar-{r['root']}"
        listed = {r["content_id"]: r for r in conn.execute(text(
            "SELECT content_id, platform, format, title FROM content_index WHERE tenant_id=:t AND content_id = ANY(:c)"),
            {"t": tenant, "c": [x["content_id"] for x in out.values() if x["content_id"]]}).mappings()}
        for x in out.values():
            i = listed.get(x["content_id"])
            if i:
                x |= {"platform": i["platform"], "format": i["format"] or x["format"], "title": i["title"] or x["title"]}
            x["format"] = (PIPELINES | ARTICLE).get(x["format"] or "", x["format"])
        return out

    def all(self, start: datetime, end: datetime, tenant: str | None = None) -> list[dict[str, Any]]:
        ids = self.store.tenant_ids()
        if tenant is not None and tenant not in ids:
            raise ClientError(404, "NOT_FOUND", "client not found")
        return [o for t in ([tenant] if tenant else ids) for o in self.of_client(t, start, end)]


def add_up(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Per class: how many orders, the money, and how many have no rupees because no exchange rate was entered. A total exists
    only when every real order in it has an amount."""
    classes = {c: {"orders": 0, "usd_micro": 0, "inr_micropaisa": 0, "without_inr": 0} for c in CLASSES}
    for o in items:
        m, c = o["cost"], classes[o["cost"]["class"]]
        c["orders"] += 1
        if m["currency"] == GATEWAY_CURRENCY and m["micro"] is not None:
            c["usd_micro"] += m["micro"]
        if m["inr_micropaisa"] is not None:
            c["inr_micropaisa"] += m["inr_micropaisa"]
        elif m["class"] != "simulated":
            c["without_inr"] += 1
    real = [o["cost"] for o in items if not o["synthetic"]]
    inr, usd = [m["inr_micropaisa"] for m in real], [m["micro"] if m["currency"] == GATEWAY_CURRENCY else None for m in real]
    return {"orders": len(items), "real_orders": len(real), "failed_orders": sum(o["state"] == "FAILED_NOT_CHARGED" for o in items),
            "unclear_orders": sum(o["state"] in UNCLEAR for o in items), "classes": classes,
            "total_inr_micropaisa": sum(inr) if real and None not in inr else None,
            "total_usd_micro": sum(usd) if real and None not in usd else None, "examples": any(m["example"] for m in real)}


def _mean(values: list[int | None], over: int) -> int | None:
    return half_up(Decimal(sum(values)) / over) if over and None not in values else None  # type: ignore[arg-type]


class Costs:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.orders = db, settings, Orders(db, settings)

    def report(self, p: Principal, *, start: date | None, end: date | None, group: str, tenant: str | None = None,
               provider: str | None = None, value: str | None = None) -> dict[str, Any]:
        """Totals and groups. With ``value``: also the single orders of that group (``""``: those without one)."""
        from brain_nexus.core.commercial.books import Books

        require_platform_admin(p)
        if group not in GROUPS:
            raise ClientError(422, "VALIDATION_FAILED", "unknown grouping")
        s, e = window(start, end)
        items = [o for o in self.orders.all(s, e, tenant) if provider in (None, o["provider_id"])]
        self.orders.store.ensure_operator()
        self.orders.store._audit_platform_read(p, "commercial.costs_viewed", {"group": group, "client": tenant, "orders": len(items)})
        key, groups, pieces = GROUPS[group], {}, {}  # type: ignore[var-annotated]
        for o in items:
            groups.setdefault(o[key], []).append(o)
            if o["content_id"] and not o["synthetic"]:
                pieces.setdefault(o["content_id"], []).append(o)
        rows = [{"value": None if v is None else str(v), "name": g[0][NAMES[group]] if group in NAMES else None,
                 "client_name": g[0]["client_name"] if group in ("brand", "piece", "file") else None, **add_up(g)} for v, g in groups.items()]
        rows.sort(key=lambda r: (-r["real_orders"], -(r["total_usd_micro"] or 0), str(r["value"])))
        done = sum(any(o["delivered"] for o in g) for g in pieces.values())
        shown = None if value is None else [o for o in items if str("" if o[key] is None else o[key]) == value]
        return {"start": s.date().isoformat(), "end": (e - timedelta(days=1)).date().isoformat(), "group": group, "totals": add_up(items),
                "groups": rows[:500], "group_count": len(rows), "orders": None if shown is None else shown[:500],
                "order_count": None if shown is None else len(shown),
                # what was spent on pieces that never arrived is part of what a delivered one costs
                "pieces": {"with_real_orders": len(pieces), "delivered": done, "inr_micropaisa_per_delivered": _mean(
                    [o["cost"]["inr_micropaisa"] for g in pieces.values() for o in g], done)},
                "adjustments": Books(self.db, self.settings).adjustments(s, e) if tenant is None else [],
                "beside_the_price": Books(self.db, self.settings).beside_the_price(s, e) if tenant is None else []}

    def cancel_order(self, p: Principal, gateway: Any, tenant: str, request_id: str, reason: str) -> dict[str, str]:
        """Only an order that never went out gives its amount back. One that did, or that nobody can tell, stays reserved."""
        require_platform_admin(p)
        why = words(reason, "reason", 5)
        try:
            rid = uuid.UUID(request_id)
        except ValueError:
            raise ClientError(404, "NOT_FOUND", "there is no such order") from None
        if tenant not in self.orders.store.tenant_ids():
            raise ClientError(404, "NOT_FOUND", "client not found")
        r = gateway.cancel_unsent(p, tenant, rid, why)
        if r == "NOT_FOUND":
            raise ClientError(404, "NOT_FOUND", "there is no such order")
        if r != "CANCELLED":
            raise ClientError(409, *{
                "STARTED": ("ORDER_STARTED", "the order went out or may have; its amount stays reserved until evidence settles it"),
                "SHARED": ("ORDER_STARTED", "another order used the same reservation; it ends with the step it belongs to"),
                "ENDED": ("ALREADY_CLOSED", "this order has ended already")}[r])
        return {"state": r}

    def compare(self, p: Principal, *, start: date | None, end: date | None) -> dict[str, Any]:
        """Equal work side by side (T46): the same part of a piece, made by different engines. Real orders only. Quality is what
        the checks of the application and the people said about the pieces; a number from few orders is marked as such."""
        require_platform_admin(p)
        s, e = window(start, end)
        items = [o for o in self.orders.all(s, e) if not o["synthetic"]]
        self.orders.store.ensure_operator()
        self.orders.store._audit_platform_read(p, "commercial.engines_compared", {"orders": len(items)})
        work: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = {}
        for o in items:
            work.setdefault((o["operation"], o["part"] or o["format"] or ""), {}).setdefault(
                f"{o['provider_id']}: {o['model_id'] or 'model not named'}", []).append(o)
        out = []
        for (operation, part), engines in sorted(work.items()):
            rows = []
            for engine, g in sorted(engines.items()):
                ok = [o for o in g if o["state"] in ("SUCCEEDED", "RECONCILED") and o["cost"]["class"] != "not_charged"]
                runs = {o["execution_id"]: o for o in g if o["execution_id"]}
                secs = sorted(o["seconds"] for o in ok if o["seconds"] is not None)
                rows.append({
                    "engine": engine, "orders": len(g), "succeeded": len(ok), "failed": sum(o["state"] == "FAILED_NOT_CHARGED" for o in g),
                    "unclear": sum(o["state"] in UNCLEAR for o in g), "repeats": sum((o["attempt"] or 1) > 1 for o in g), "pieces": len(runs),
                    "pieces_accepted": sum(o["decision"] == "GO" for o in runs.values()),
                    "pieces_refused": sum(o["decision"] not in (None, "GO", "PENDING") for o in runs.values()),
                    "checks_passed": sum(o["checked"] == "PASS" for o in runs.values()),
                    "checks_failed": sum(o["checked"] in ("HELD", "FAILED") for o in runs.values()),
                    "usd_micro_per_success": _mean([o["cost"]["micro"] if o["cost"]["currency"] == GATEWAY_CURRENCY else None for o in g], len(ok)),
                    "inr_micropaisa_per_success": _mean([o["cost"]["inr_micropaisa"] for o in g], len(ok)),
                    "cost_classes": sorted({o["cost"]["class"] for o in g}), "median_seconds": secs[len(secs) // 2] if secs else None,
                    "few": len(ok) < 10})
            out.append({"operation": operation, "part": part or None, "engines": rows, "comparable": len(rows) > 1})
        return {"start": s.date().isoformat(), "end": (e - timedelta(days=1)).date().isoformat(), "items": out}


__all__ = ["CLASSES", "Costs", "GROUPS", "IST", "Orders", "add_up", "window"]

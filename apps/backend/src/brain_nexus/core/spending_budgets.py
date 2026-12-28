"""The budgets of the Super Admin (Mission 47, PROPOSED ADR-0079; beyond RC4; sandbox, pre-T00). Migration 0128.

A budget covers the whole installation, one provider, one client, one brand, one property, one automation, one kind of piece or one single piece,
for each day, week (from Monday) or month of UTC, or from one date to another. Beside the amount it can hold the most for one piece, for one video and
for one automatic run. It only restricts: a client still needs its own approved budget (``media.client_spending``), and the ceilings of the
owner or of the two people of a server stay above everything. Where nobody set a budget the page says "not set" and exactly those rules hold.

* **More money** (a first amount, a higher one, a later end, a pause that ends, a budget that is removed) is a decision of a named Super Admin
  with a reason and the amount typed again. A program that an AI or test session started decides nothing. The database reads from the line before
  whether a line lets more money out; this module cannot say otherwise.
* **Less money and a pause** work at once.
* Every line is kept. An amount is changed by a new line, never by an update.
* **Reached**: the database refuses the next order. An automation of that scope waits (``wait``) with a plain reason and goes on by itself when a
  new period begins or a person raises the amount (``check``, every few minutes and after each change). An order that was sent is finished and booked.
* **Emergency stop**: everything or one provider, at once with a reason. Only a named Super Admin lifts it, by typing the word.
* **Prices**: ``core.provider_prices``. A provider whose price is above its approved maximum, new or higher on the bill than expected is held.
* **Warnings**: once for each chosen percentage, period and amount, as one alert of the Guardian.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant, require_platform_admin, row

SCOPES = ("global", "provider", "client", "brand", "property", "automation", "workflow", "task")
PERIODS = ("day", "week", "month")  # these begin again by themselves; "custom" is from one date to another, "once" one single piece
PROVIDERS = ("openai", "elevenlabs", "heygen", "cloudinary")
TARGETS = ("provider_id", "client_id", "client_brand_id", "client_property_id", "automation_id", "workflow_kind", "task_id")
MOSTS = ("per_piece_max_microcredits", "per_video_max_microcredits", "per_run_max_microcredits")
KINDS = {"whatsapp": "WhatsApp updates", "shorts": "Short videos", "longform": "Long videos", "static": "Pictures", "carousel": "Carousels",
         "article": "Articles"}
EACH = {"day": "each day", "week": "each week", "month": "each month", "custom": "from its first to its last day", "once": "for this piece"}
WAIT = "BUDGET_WAIT"
WAITING = ("This piece waits because a spending limit is reached. It goes on by itself when a new period begins or when somebody raises the limit. "
           "Nothing was ordered for it.")
SOURCE = "budget"
LINK = "/platform/budgets"
# reasons that end by themselves or by a change of a limit: an automation waits for them; everything else needs somebody to put something right
_PASSES = frozenset({"CLIENT_BUDGET_USED_UP"})
_COLS = ("seq", "scope", *TARGETS, "period", "starts_at", "kind", "version", "max_microcredits", *MOSTS, "warn_percents", "ends_at", "paused", "loosens", "human_name", "reason", "created_at")


def waits_for_money(codes: Iterable[str]) -> bool:
    """Is a limit the only thing that is missing?"""
    bare = [c.partition(":")[0] for c in codes]
    return bool(bare) and all(c.startswith("LIMIT_") or c in _PASSES for c in bare)


def order_problems(conn: Connection, provider_id: str, amount: int) -> list[str]:
    """For a real order that no client pays for (tests of the owner, evaluation): the budgets of the installation and of the provider."""
    return list(conn.execute(text("SELECT spending_order_problems(:p, :a)"), {"p": provider_id, "a": amount}).scalar_one())


def period_of(period: str, now: datetime | None = None) -> tuple[datetime, datetime]:
    """The day, week or month of UTC that ``now`` is in; the same as in the database."""
    at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start = datetime.combine(at.date(), time(), timezone.utc)
    if period == "week":
        start -= timedelta(days=start.weekday())
        return start, start + timedelta(days=7)
    if period == "month":
        start = start.replace(day=1)
        return start, (start + timedelta(days=32)).replace(day=1)
    return start, start + timedelta(days=1)


def _usd(v: int) -> str:
    from brain_nexus.media.client_spending import usd

    s = usd(v)
    return s[:-2] if s.endswith("00") else s


class SpendingBudgets:
    """``start``: how a waiting run is handed to the workers (tests give their own)."""

    def __init__(self, db: Any, settings: Any, start: Callable[[str, str], Any] | None = None):
        self.db, self.settings, self._start = db, settings, start
        self._clients = ClientStore(db, settings)

    # ---- who ---------------------------------------------------------------------------------------------------------------------
    def _spending(self) -> Any:
        from types import SimpleNamespace

        from brain_nexus.media.client_spending import ClientSpending

        return ClientSpending(SimpleNamespace(db=self.db, settings=self.settings))

    def _claim(self, conn: Connection) -> None:
        """The platform's own organization, and which server asks."""
        from brain_nexus.core import generation_activation as ga

        claim(conn, operator_tenant(), platform=True)
        ga.claim(conn, self.settings, ga.price_list())

    def _ceilings(self, conn: Connection) -> dict[str, int]:
        from brain_nexus.connectors import client_spend as cs
        from brain_nexus.core import generation_activation as ga

        walls = cs.ceilings(conn, self.settings, ga.price_list())
        # nobody approved an amount for Cloudinary: a budget for it is held to what the others have, and gives it nothing
        return {**walls, "cloudinary": walls["total"] if cs.deployed(self.settings) else walls["openai"]}

    def _decides(self, p: Principal, full_name: str | None, code: str | None) -> str:
        """More money comes from a person only: never from a program that an AI or test session started."""
        from brain_nexus.connectors import client_spend as cs
        from brain_nexus.connectors.activation_b91 import valid_full_name
        from brain_nexus.core.human_session import is_agent_session

        if is_agent_session(os.environ):
            raise ClientError(409, "AGENT_OR_CI_SESSION", cs.details(["AGENT_OR_CI_SESSION"]))
        if not full_name or not valid_full_name(full_name):
            raise ClientError(422, "FULL_NAME_REQUIRED", "give your first and last name")
        return str(self._spending()._person(p, code, full_name))

    @staticmethod
    def _reason(reason: str) -> str:
        from brain_nexus.core.redaction import redact

        said = " ".join(reason.split())
        if len(said) < 3:
            raise ClientError(422, "REASON_REQUIRED", "say in a few words why")
        if redact(said) != said:
            raise ClientError(422, "SECRET_REFUSED", "the reason looks like it contains a key or a password")
        return said

    # ---- reading -------------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _newest(conn: Connection) -> list[dict[str, Any]]:
        return [dict(r) for r in conn.execute(text("SELECT DISTINCT ON (scope_key, period) * FROM spending_budgets WHERE tenant_id=:t"
                                                   " ORDER BY scope_key, period, seq DESC"), {"t": operator_tenant()}).mappings()]

    def _state(self, conn: Connection) -> list[dict[str, Any]]:
        """Every budget that is not removed, with its figures of this period."""
        figures = {int(r["seq"]): dict(r) for r in conn.execute(text("SELECT * FROM spending_budgets_state()")).mappings()}
        now, out = datetime.now(timezone.utc), []
        for b in self._newest(conn):
            f = figures.get(int(b["seq"]))
            if b["kind"] == "END" or f is None:
                continue
            used = int(f["spent"]) + int(f["reserved"]) + int(f["unclear"])
            left = max(0, int(b["max_microcredits"]) - used - int(f["held"]))
            state = "paused" if b["paused"] else "over" if b["ends_at"] and b["ends_at"] <= now else "planned" if b["starts_at"] and b["starts_at"] > now \
                else "reached" if left == 0 else "active"
            out.append({**b, **{k: int(f[k]) for k in ("spent", "reserved", "unclear", "held")}, "used": used, "left": left, "state": state,
                        "period_start": f["period_start"], "period_end": f["period_end"]})
        return out

    def _names(self) -> dict[str, Any]:
        """Clients, brands, properties, automations and open pieces a budget can be for, by name."""
        clients: list[dict[str, Any]] = []
        for t in self._clients.tenant_ids():
            with self.db.scoped(t) as conn:
                name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"), {"t": t}).scalar()
                brands = [dict(r) for r in conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t ORDER BY name"), {"t": t}).mappings()]
                autos = [dict(r) for r in conn.execute(text(
                    "SELECT CAST(automation_id AS text) AS automation_id, brand_id, name FROM automations WHERE tenant_id=:t AND status <> 'archived'"
                    " ORDER BY name"), {"t": t}).mappings()]
                props = [dict(r) for r in conn.execute(text("SELECT property_id, brand_id, slug FROM properties WHERE tenant_id=:t ORDER BY slug"), {"t": t}).mappings()]
                pieces = [dict(r) for r in conn.execute(text(
                    "SELECT CAST(r.execution_id AS text) AS task_id, r.brand_id, coalesce(nullif(x.objective->>'topic', ''), 'a piece without a title') AS name"
                    " FROM client_paid_runs r JOIN brain_executions x USING (execution_id) LEFT JOIN client_paid_run_ends e USING (execution_id)"
                    " WHERE r.tenant_id=:t AND (e.execution_id IS NULL OR r.created_at > clock_timestamp() - interval '31 days') ORDER BY r.created_at DESC"
                    " LIMIT 100"), {"t": t}).mappings()]
            clients.append({"client_id": t, "name": name or t, "brands": [{**b, "name": b["name"] or b["brand_id"],
                            "automations": [{k: a[k] for k in ("automation_id", "name")} for a in autos if a["brand_id"] == b["brand_id"]],
                            "properties": [{"property_id": x["property_id"], "name": x["slug"]} for x in props if x["brand_id"] == b["brand_id"]],
                            "pieces": [{"task_id": x["task_id"], "name": str(x["name"])[:80]} for x in pieces if x["brand_id"] == b["brand_id"]]}
                                                                          for b in brands]})
        return {"clients": sorted(clients, key=lambda c: str(c["name"]).lower())}

    @staticmethod
    def _label(b: Mapping[str, Any], names: Mapping[str, Any]) -> str:
        """What the budget is for, as a person reads it."""
        from brain_nexus.connectors.client_spend import NAMES

        if b["scope"] == "global":
            return "Everything together"
        if b["scope"] == "provider":
            return NAMES[b["provider_id"]]
        if b["scope"] == "workflow":
            return KINDS[b["workflow_kind"]]
        c = next((x for x in names["clients"] if x["client_id"] == b["client_id"]), None)
        br = next((x for x in (c or {}).get("brands", []) if x["brand_id"] == b["client_brand_id"]), None)
        au = next((x for x in (br or {}).get("automations", []) if x["automation_id"] == b["automation_id"]), None)
        pr = next((x for x in (br or {}).get("properties", []) if x["property_id"] == b.get("client_property_id")), None)
        pi = next((x for x in (br or {}).get("pieces", []) if x["task_id"] == b.get("task_id")), None)
        parts = [c["name"] if c else b["client_id"], *([br["name"] if br else b["client_brand_id"]] if b["client_brand_id"] else []),
                 *([au["name"] if au else "an automation that no longer exists"] if b["automation_id"] else []),
                 *([pr["name"] if pr else "a property that no longer exists"] if b.get("client_property_id") else []),
                 *([pi["name"] if pi else "an earlier piece"] if b.get("task_id") else [])]
        return " · ".join(str(x) for x in parts)

    def _shown(self, b: Mapping[str, Any], names: Mapping[str, Any]) -> dict[str, Any]:
        r = row({k: b[k] for k in _COLS if k not in ("kind", "loosens")})
        return {**r, "warn_percents": list(b["warn_percents"]), "label": self._label(b, names), "state": b["state"],
                "period_start": b["period_start"], "period_end": b["period_end"], "spent_microcredits": b["spent"],
                "reserved_microcredits": b["reserved"], "unclear_microcredits": b["unclear"], "held_microcredits": b["held"],
                "left_microcredits": b["left"], "used_percent": min(999, b["used"] * 100 // int(b["max_microcredits"]))}

    def view(self, p: Principal) -> dict[str, Any]:
        from brain_nexus.connectors import client_spend as cs
        from brain_nexus.core.human_session import is_agent_session

        require_platform_admin(p)
        self._clients.ensure_operator()
        names = self._names()
        with self.db.scoped(operator_tenant()) as conn:
            self._claim(conn)
            walls = self._ceilings(conn)
            budgets = self._state(conn)
            totals = {}
            for d in PERIODS:
                rows = [dict(r) for r in conn.execute(text("SELECT * FROM spending_totals(:d)"), {"d": d}).mappings()]
                start, end = period_of(d)
                totals[d] = {"period": d, "period_start": start, "period_end": end, **self._sum(rows),
                             "providers": [{"id": x, "name": cs.NAMES[x], **self._sum(r for r in rows if r["provider_id"] == x)} for x in PROVIDERS],
                             "clients": [{"id": c["client_id"], "name": c["name"], **self._sum(r for r in rows if r["client_id"] == c["client_id"])}
                                         for c in names["clients"] if any(r["client_id"] == c["client_id"] for r in rows)],
                             "workflows": [{"id": k, "name": n, **self._sum(r for r in rows if r["workflow_kind"] == k)} for k, n in KINDS.items()
                                           if any(r["workflow_kind"] == k for r in rows)],
                             "tests": self._sum(r for r in rows if r["client_id"] is None)}
            stops = self.stops(conn)
            waits = [dict(r) for r in conn.execute(text("SELECT * FROM spending_budget_waits WHERE tenant_id=:t AND ended_at IS NULL ORDER BY since"
                                                        " LIMIT 100"), {"t": operator_tenant()}).mappings()]
        have = {b["scope_key"] for b in budgets}
        agent = is_agent_session(os.environ)
        return {"now": datetime.now(timezone.utc), "totals": [totals[d] for d in PERIODS],
                "ceilings": {**{f"{x}_microcredits": walls[x] for x in cs.PROVIDERS}, "total_microcredits": walls["total"]},
                "stops": [{"provider_id": k, "name": cs.NAMES[k] if k else "Everything", "by": v["human_name"], "at": v["created_at"], "reason": v["reason"]}
                          for k, v in sorted(stops.items(), key=lambda kv: kv[0] or "")],
                "server": cs.deployed(self.settings), "budgets": [self._shown(b, names) for b in budgets],
                "not_set": [n for k, n in (("global:*", "Everything together"), *((f"provider:{x}", cs.NAMES[x]) for x in PROVIDERS)) if k not in have],
                "waiting": [{"client": self._label({**w, "scope": "automation"}, names), "kind": KINDS[w["workflow_kind"]], "since": w["since"],
                             "reasons": [cs.problem(c)["detail"] for c in w["codes"]]} for w in waits],
                "options": {**names, "workflows": [{"id": k, "name": n} for k, n in KINDS.items()],
                            "providers": [{"id": x, "name": cs.NAMES[x]} for x in PROVIDERS]},
                "may_raise": not agent, "why_not": cs.details(["AGENT_OR_CI_SESSION"]) if agent else None,
                "code_needed": not cs.deployed(self.settings),
                "command": None if cs.deployed(self.settings) else self._spending().command(p)}

    @staticmethod
    def _sum(rows: Iterable[Mapping[str, Any]]) -> dict[str, int]:
        got = list(rows)
        return {f"{k}_microcredits": sum(int(r[k]) for r in got) for k in ("spent", "reserved", "unclear", "held")}

    @staticmethod
    def stops(conn: Connection) -> dict[str | None, dict[str, Any]]:
        """What is stopped now: a provider, or everything (``None``)."""
        return {r["provider_id"]: dict(r) for r in conn.execute(text(
            "SELECT DISTINCT ON (coalesce(provider_id, '')) * FROM spending_stops WHERE tenant_id=:t ORDER BY coalesce(provider_id, ''), seq DESC"),
            {"t": operator_tenant()}).mappings() if r["kind"] == "STOP"}

    def history(self, p: Principal, before: int | None = None, limit: int = 50) -> dict[str, Any]:
        """Every decision, the newest first, with the amount it replaced."""
        require_platform_admin(p)
        names, n = self._names(), max(1, min(200, limit))
        with self.db.scoped(operator_tenant()) as conn:
            self._claim(conn)
            rows = [dict(r) for r in conn.execute(text(
                "SELECT * FROM (SELECT b.*, lag(max_microcredits) OVER w AS old_max, lag(per_piece_max_microcredits) OVER w AS old_piece,"
                " lag(per_video_max_microcredits) OVER w AS old_video, lag(per_run_max_microcredits) OVER w AS old_run, lag(starts_at) OVER w AS old_starts,"
                " lag(warn_percents) OVER w AS old_warn, lag(ends_at) OVER w AS old_ends, lag(paused) OVER w AS old_paused, lag(kind) OVER w AS old_kind"
                " FROM spending_budgets b WHERE tenant_id=:t WINDOW w AS (PARTITION BY scope_key, period ORDER BY seq)) x"
                " WHERE CAST(:s AS bigint) IS NULL OR seq < :s ORDER BY seq DESC LIMIT :n"),
                {"t": operator_tenant(), "s": before, "n": n + 1}).mappings()]
        items = []
        for r in rows[:n]:
            was = r["old_kind"] not in (None, "END")
            items.append({"seq": r["seq"], "label": self._label(r, names), "scope": r["scope"], "period": r["period"], "version": r["version"],
                          "change": self._change(r, was), "more_money": r["loosens"], "human_name": r["human_name"], "reason": r["reason"],
                          "created_at": r["created_at"],
                          "before": self._values(*(r[f"old_{k}"] for k in ("max", "piece", "video", "run", "warn", "starts", "ends", "paused"))) if was else None,
                          "after": None if r["kind"] == "END" else self._values(r["max_microcredits"], *(r[k] for k in MOSTS), r["warn_percents"],
                                                                                r["starts_at"], r["ends_at"], r["paused"])})
        return {"items": items, "next_before": rows[n - 1]["seq"] if len(rows) > n else None}

    def other_decisions(self, p: Principal) -> dict[str, Any]:
        """The emergency stops and the approved maximums of prices, the newest first."""
        from brain_nexus.connectors.client_spend import NAMES

        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            self._claim(conn)
            rows = [dict(r) for r in conn.execute(text(
                "SELECT * FROM (SELECT provider_id, CASE kind WHEN 'STOP' THEN 'stopped' ELSE 'released' END AS change, human_name, reason, created_at,"
                " NULL::smallint AS tolerance_percent FROM spending_stops WHERE tenant_id=:t UNION ALL SELECT provider_id,"
                " CASE kind WHEN 'SET' THEN 'prices_set' ELSE 'prices_removed' END, human_name, reason, created_at, tolerance_percent"
                " FROM provider_price_ceilings WHERE tenant_id=:t) x ORDER BY created_at DESC LIMIT 200"), {"t": operator_tenant()}).mappings()]
        return {"items": [{**r, "name": NAMES[r["provider_id"]] if r["provider_id"] else "Everything"} for r in rows]}

    @staticmethod
    def _change(r: Mapping[str, Any], was: bool) -> str:
        if r["kind"] != "SET":
            return {"PAUSE": "paused", "RESUME": "continued", "END": "removed"}[r["kind"]]
        if not was:
            return "set"
        a, b = int(r["max_microcredits"]), int(r["old_max"])
        return "raised" if a > b else "lowered" if a < b else "changed"

    @staticmethod
    def _values(most: int, piece: int | None, video: int | None, run: int | None, warn: Sequence[int], starts: datetime | None, ends: datetime | None,
                paused: bool) -> dict[str, Any]:
        return {"max_microcredits": most, "per_piece_max_microcredits": piece, "per_video_max_microcredits": video, "per_run_max_microcredits": run,
                "warn_percents": list(warn), "starts_at": starts, "ends_at": ends, "paused": paused}

    def periods(self, p: Principal, seq: int, count: int = 12) -> dict[str, Any]:
        """This period and the ones before it: the amount at that time, and what was used."""
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            self._claim(conn)
            self._one(conn, seq)
            rows = [dict(r) for r in conn.execute(text("SELECT * FROM spending_budget_periods(:s, :n)"), {"s": seq, "n": count}).mappings()]
        return {"items": [{"period_start": r["period_start"], "period_end": r["period_end"], "max_microcredits": r["max_microcredits"],
                           "used_microcredits": int(r["used"])} for r in rows]}

    @staticmethod
    def _one(conn: Connection, seq: int) -> dict[str, Any]:
        r = conn.execute(text("SELECT * FROM spending_budgets WHERE tenant_id=:t AND seq=:s"), {"t": operator_tenant(), "s": seq}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "this budget does not exist")
        return dict(r)

    # ---- deciding -------------------------------------------------------------------------------------------------------------------
    def _target(self, scope: str, provider_id: str | None, client_id: str | None, brand_id: str | None, property_id: str | None,
                automation_id: str | None, workflow_kind: str | None, task_id: str | None) -> dict[str, Any]:
        """Exactly what the scope needs, and it exists."""
        t = {"provider_id": provider_id, "client_id": client_id, "client_brand_id": brand_id, "client_property_id": property_id,
             "automation_id": automation_id, "workflow_kind": workflow_kind, "task_id": task_id}
        need = {"global": (), "provider": ("provider_id",), "client": ("client_id",), "brand": ("client_id", "client_brand_id"),
                "property": ("client_id", "client_brand_id", "client_property_id"), "task": ("client_id", "client_brand_id", "task_id"),
                "automation": ("client_id", "client_brand_id", "automation_id"), "workflow": ("workflow_kind",)}[scope]
        if {k for k, v in t.items() if v is not None} != set(need):
            raise ClientError(422, "VALIDATION_FAILED", "choose what this budget is for")
        if client_id is not None:
            if client_id not in self._clients.tenant_ids():
                raise ClientError(404, "NOT_FOUND", "client not found")
            with self.db.scoped(client_id) as conn:
                if brand_id is not None and conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b"),
                                                         {"t": client_id, "b": brand_id}).first() is None:
                    raise ClientError(404, "NOT_FOUND", "this client has no such brand")
                if automation_id is not None and conn.execute(text(
                        "SELECT 1 FROM automations WHERE tenant_id=:t AND brand_id=:b AND CAST(automation_id AS text)=:a"),
                        {"t": client_id, "b": brand_id, "a": automation_id}).first() is None:
                    raise ClientError(404, "NOT_FOUND", "this brand has no such automation")
                for found, sql in ((property_id, "SELECT 1 FROM properties WHERE tenant_id=:t AND brand_id=:b AND property_id=:x"),
                                   (task_id, "SELECT 1 FROM client_paid_runs WHERE tenant_id=:t AND brand_id=:b AND CAST(execution_id AS text)=:x")):
                    if found is not None and conn.execute(text(sql), {"t": client_id, "b": brand_id, "x": found}).first() is None:
                        raise ClientError(404, "NOT_FOUND", "this brand has no such property or piece")
        return t

    def set(self, p: Principal, *, scope: str, period: str, max_microcredits: int, per_piece_max_microcredits: int | None = None,
            per_video_max_microcredits: int | None = None, per_run_max_microcredits: int | None = None, warn_percents: Sequence[int] = (),
            starts_on: date | None = None, ends_on: date | None = None, version: int, reason: str, provider_id: str | None = None,
            client_id: str | None = None, brand_id: str | None = None, property_id: str | None = None, automation_id: str | None = None,
            workflow_kind: str | None = None, task_id: str | None = None,
            full_name: str | None = None, confirmation: str | None = None, code: str | None = None) -> dict[str, Any]:
        """A new amount for one scope and period. ``version``: the line the person saw (0: there is no budget now)."""
        require_platform_admin(p)
        why = self._reason(reason)
        target = self._target(scope, provider_id, client_id, brand_id, property_id, automation_id, workflow_kind, task_id)
        mosts = dict(zip(MOSTS, (per_piece_max_microcredits, per_video_max_microcredits, per_run_max_microcredits), strict=True))
        if any(v is not None and v > max_microcredits for v in mosts.values()):
            raise ClientError(422, "SPENDING_BUDGET_INVALID", "the amount for one piece, video or run is at most the whole amount")
        if (period == "once") != (scope == "task"):
            raise ClientError(422, "SPENDING_BUDGET_INVALID", "one single piece has one amount, everything else a period")
        if (period == "custom") != (starts_on is not None) or (period == "custom" and (ends_on is None or starts_on is None or ends_on < starts_on)):
            raise ClientError(422, "SPENDING_BUDGET_INVALID", "give the first and the last day")
        starts = datetime.combine(starts_on, time(), timezone.utc) if starts_on else None
        ends = datetime.combine(ends_on + timedelta(days=1), time(), timezone.utc) if ends_on else None  # the day itself still counts
        if ends is not None and ends <= datetime.now(timezone.utc):
            raise ClientError(422, "SPENDING_BUDGET_INVALID", "the end date has passed")
        self._clients.ensure_operator()
        with self.db.scoped(operator_tenant()) as conn:
            self._claim(conn)
            old = next((b for b in self._newest(conn) if b["scope"] == scope and b["period"] == period and all(b[k] == v for k, v in target.items())), None)
            cap = self._ceilings(conn)[provider_id or "total"]
        live = old if old is not None and old["kind"] != "END" else None
        self._same(live, version)
        more = live is None or max_microcredits > live["max_microcredits"] or \
            any((v or 10**12) > (live[k] or 10**12) for k, v in mosts.items()) or (starts is not None and starts > live["starts_at"]) or \
            (live["ends_at"] is not None and (ends is None or ends > live["ends_at"]))
        how = None
        if more:
            how = self._decides(p, full_name, code)
            if self._typed(confirmation) != max_microcredits:
                raise ClientError(422, "CONFIRMATION_REQUIRED", f"type the amount again to confirm it: {_usd(max_microcredits)}")
        if (live is None or max_microcredits > live["max_microcredits"]) and max_microcredits > cap:
            raise ClientError(422, "SPENDING_BUDGET_ABOVE_CEILING", f"at most USD {_usd(cap)}: the approved limit of this installation. A budget never "
                                                                    "raises it" if cap else "nobody has opened real AI content on this server yet, so there "
                                                                    "is nothing to allow")
        return self._add(p, "SET", target | {"scope": scope, "period": period}, int(old["version"]) if old else 0, why, full_name, how, confirmation if more else None,
                         max_microcredits=max_microcredits, **mosts, starts_at=starts, warn_percents=sorted(set(warn_percents)),
                         ends_at=ends)

    @staticmethod
    def _typed(v: str | None) -> int | None:
        try:
            d = Decimal((v or "").strip().replace("USD", "").replace("$", "").strip()) * 1_000_000
            return int(d) if d == d.to_integral_value() else None
        except (InvalidOperation, ValueError, OverflowError):
            return None

    @staticmethod
    def _same(old: Mapping[str, Any] | None, version: int) -> None:
        if (int(old["version"]) if old else 0) != version:
            raise ClientError(409, "SPENDING_BUDGET_CHANGED", "somebody changed this budget meanwhile; load the page again")

    def pause(self, p: Principal, seq: int, *, reason: str) -> dict[str, Any]:
        """At once. Only a person ends it: a new period does not."""
        return self._step(p, seq, "PAUSE", reason)

    def resume(self, p: Principal, seq: int, *, reason: str, full_name: str, confirmation: str, code: str | None = None) -> dict[str, Any]:
        return self._step(p, seq, "RESUME", reason, full_name, confirmation, code)

    def end(self, p: Principal, seq: int, *, reason: str, full_name: str, confirmation: str, code: str | None = None) -> dict[str, Any]:
        """Remove the limit: from then on only what stands above it and beside it counts."""
        return self._step(p, seq, "END", reason, full_name, confirmation, code)

    def _step(self, p: Principal, seq: int, kind: str, reason: str, full_name: str | None = None, confirmation: str | None = None,
              code: str | None = None) -> dict[str, Any]:
        require_platform_admin(p)
        why, how = self._reason(reason), None
        with self.db.scoped(operator_tenant()) as conn:
            self._claim(conn)
            b = self._one(conn, seq)
        if kind != "PAUSE":
            how, word = self._decides(p, full_name, code), "CONTINUE" if kind == "RESUME" else "REMOVE"
            if (confirmation or "").strip().upper() != word:
                raise ClientError(422, "CONFIRMATION_REQUIRED", f"type {word} to confirm it")
        return self._add(p, kind, {k: b[k] for k in ("scope", "period", "starts_at", "ends_at", *TARGETS)}, int(b["version"]), why, full_name, how, confirmation,
                         max_microcredits=b["max_microcredits"])  # the database takes every value from the line before

    def _add(self, p: Principal, kind: str, target: dict[str, Any], version: int, reason: str, full_name: str | None, how: str | None,
             confirmation: str | None, **values: Any) -> dict[str, Any]:
        self._write(p, "spending_budgets", {"kind": kind, **target, "version": version + 1, **values}, reason, full_name, how, confirmation, "spending_budget." + {
            "SET": "set", "PAUSE": "paused", "RESUME": "continued", "END": "removed"}[kind], None)
        self.check()  # the alert goes, and what waited for this goes on, at once
        return self.view(p)

    def _write(self, p: Principal, table: str, values: dict[str, Any], reason: str, full_name: str | None, how: str | None, confirmation: str | None,
               event: str, subject: str | None) -> None:
        """One new line of a decision, with the person, and the same in the audit trail."""
        v = {"tenant_id": operator_tenant(), **values, "attestation": how, "confirmation": confirmation.strip()[:60] if how and confirmation else None,
             "actor_id": p.actor_id, "human_name": " ".join((full_name or p.actor_id).split())[:128], "human_role": "platform_admin", "human": bool(p.human),
             "reason": reason}
        try:
            with self.db.scoped(operator_tenant()) as conn:
                self._claim(conn)
                sql = ", ".join(f"CAST(:{k} AS jsonb)" if k == "lines" else f":{k}" for k in v)
                r = dict(conn.execute(text(f"INSERT INTO {table} ({', '.join(v)}) VALUES ({sql}) RETURNING *"), v).mappings().one())
                self._clients._audit(conn, operator_tenant(), p.actor_id, event, subject or r["scope_key"], {
                    k: list(x) if isinstance(x, (list, tuple)) else row({k: x})[k] for k, x in r.items() if k not in ("tenant_id", "confirmation", "human")})
        except DBAPIError as e:
            raise self._refused(e) from None

    # ---- the emergency stop -----------------------------------------------------------------------------------------------------------
    def stop(self, p: Principal, provider_id: str | None, *, reason: str) -> dict[str, Any]:
        """At once. Also in a program that an AI or test session started: less money never needs a proof."""
        require_platform_admin(p)
        self._clients.ensure_operator()
        self._write(p, "spending_stops", {"provider_id": provider_id, "kind": "STOP"}, self._reason(reason), None, None, None, "spending_stop.stopped",
                    provider_id or "everything")
        self.check()
        return self.view(p)

    def release(self, p: Principal, provider_id: str | None, *, reason: str, full_name: str, confirmation: str, code: str | None = None) -> dict[str, Any]:
        require_platform_admin(p)
        why, how = self._reason(reason), self._decides(p, full_name, code)
        if (confirmation or "").strip().upper() != "RELEASE":
            raise ClientError(422, "CONFIRMATION_REQUIRED", "type RELEASE to confirm it")
        self._write(p, "spending_stops", {"provider_id": provider_id, "kind": "RELEASE"}, why, full_name, how, confirmation, "spending_stop.released",
                    provider_id or "everything")
        self.check()
        return self.view(p)

    @staticmethod
    def _refused(e: DBAPIError) -> Exception:
        said = str(getattr(e, "orig", e))
        for mark, code, words in (
                ("SPENDING_BUDGET_CHANGED", "SPENDING_BUDGET_CHANGED", "somebody changed this budget meanwhile; load the page again"),
                ("_version_key", "SPENDING_BUDGET_CHANGED", "somebody changed this budget meanwhile; load the page again"),
                ("SPENDING_BUDGET_ABOVE_CEILING", "SPENDING_BUDGET_ABOVE_CEILING", "this is more than the approved limit of this installation"),
                ("SPENDING_BUDGET_ENDS_IN_THE_PAST", "SPENDING_BUDGET_INVALID", "the end date has passed"),
                ("spending_budgets_confirmed", "CONFIRMATION_REQUIRED", "this lets more money out: a person has to confirm it")):
            if mark in said:
                return ClientError(409, code, words)
        if getattr(getattr(e, "orig", None), "sqlstate", None) == "23514":
            return ClientError(422, "SPENDING_BUDGET_INVALID", "the database refused these values")
        return e

    # ---- a run of an automation that waits -----------------------------------------------------------------------------------------------
    def wait(self, run: Mapping[str, Any], kind: str, planned: Mapping[str, int], codes: Sequence[str]) -> None:
        """Remember what the run needs, so that it goes on when there is room. Once for each run."""
        self._clients.ensure_operator()
        with self.db.scoped(operator_tenant()) as conn:
            self._claim(conn)
            conn.execute(text(
                "INSERT INTO spending_budget_waits (tenant_id, run_id, client_id, client_brand_id, client_property_id, automation_id, workflow_kind, planned,"
                " codes) VALUES (:t, :r, :c, :b, :y, :a, :k, CAST(:p AS jsonb), :o) ON CONFLICT (run_id) WHERE ended_at IS NULL DO NOTHING"),
                {"t": operator_tenant(), "r": uuid.UUID(str(run["run_id"])), "c": run["tenant_id"], "b": run["brand_id"], "y": run.get("property_id"), "a": str(run["automation_id"]),
                 "k": kind, "p": json.dumps(dict(planned)), "o": list(codes)})

    def _still(self, w: Mapping[str, Any], more: Mapping[str, int]) -> list[str]:
        """What still keeps this run waiting; ``more``: what runs that were let go in the same moment may order."""
        from brain_nexus.connectors import client_spend as cs
        from brain_nexus.core import generation_activation as ga

        planned = {k: int(v) + more.get(k, 0) for k, v in w["planned"].items()}
        with self.db.scoped(w["client_id"], w["client_brand_id"]) as conn:
            codes = cs.run_problems(conn, self.settings, planned, ga.price_list(), w["automation_id"], w["workflow_kind"],
                                    w["client_property_id"])
        return codes if waits_for_money(codes) else []  # something else is missing as well: the run says so itself

    def _ended(self, w: Mapping[str, Any], how: str) -> None:
        with self.db.scoped(operator_tenant()) as conn:
            self._claim(conn)
            conn.execute(text("UPDATE spending_budget_waits SET ended_at=clock_timestamp(), how=:h WHERE seq=:s AND ended_at IS NULL"),
                         {"h": how, "s": w["seq"]})

    def _go_on(self) -> tuple[int, list[tuple[dict[str, Any], list[str]]]]:
        """Hand every waiting run on that has room again. Returns how many, and who still waits with the reasons."""
        from brain_nexus.workflows.automation.runs import start_run_workflow

        with self.db.scoped(operator_tenant()) as conn:
            self._claim(conn)
            waits = [dict(r) for r in conn.execute(text("SELECT * FROM spending_budget_waits WHERE tenant_id=:t AND ended_at IS NULL ORDER BY since"
                                                        " LIMIT 500"), {"t": operator_tenant()}).mappings()]
        gone, more, still = 0, dict[str, int](), []
        for w in waits:
            with self.db.scoped(w["client_id"], w["client_brand_id"]) as conn:
                now = conn.execute(text("SELECT status, error_code FROM automation_runs WHERE tenant_id=:t AND run_id=:r"),
                                   {"t": w["client_id"], "r": w["run_id"]}).first()
            if now is None or now[0] not in ("queued", "running"):
                self._ended(w, "the run ended without it")
                continue
            if now[0] == "running" or now[1] != WAIT:  # it is being asked in this moment, or it waits for a person now
                continue
            if codes := self._still(w, more):
                still.append((w, codes))
                continue
            with self.db.scoped(w["client_id"], w["client_brand_id"]) as conn:
                mine = conn.execute(text("UPDATE automation_runs SET error_code=NULL WHERE tenant_id=:t AND run_id=:r AND status='queued' AND"
                                         " error_code=:e RETURNING run_id"), {"t": w["client_id"], "r": w["run_id"], "e": WAIT}).first()
            if mine is None:
                continue
            self._ended(w, "there is room in the budget again")
            for k, v in w["planned"].items():
                more[k] = more.get(k, 0) + int(v)
            gone += 1
            (self._start or start_run_workflow)(w["client_id"], str(w["run_id"]))  # without Temporal the scheduler's next pass takes it
        return gone, still

    # ---- the regular look ---------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _covers(b: Mapping[str, Any], w: Mapping[str, Any]) -> bool:
        return {"global": True, "provider": b["provider_id"] in w["planned"], "client": b["client_id"] == w["client_id"],
                "brand": b["client_brand_id"] == w["client_brand_id"], "automation": b["automation_id"] == w["automation_id"], "task": False,
                "property": b["client_property_id"] is not None and b["client_property_id"] == w["client_property_id"],
                "workflow": b["workflow_kind"] == w["workflow_kind"]}[b["scope"]]

    def check(self) -> dict[str, int]:
        """Warnings, the one alert of a reached limit, and what may go on. Called by the Guardian and after each change of a budget."""
        from brain_nexus.core.guardian import alerts as AL

        gone, still = self._go_on()
        said: list[tuple[dict[str, Any], int, bool, int]] = []
        with self.db.scoped(operator_tenant()) as conn:
            self._claim(conn)
            for b in self._state(conn):
                stopped = {c.partition(":")[0].rpartition("_")[2] for w, codes in still if self._covers(b, w) for c in codes
                           if c.startswith(f"LIMIT_{b['scope'].upper()}_") and c.partition(":")[2] in ("", b["provider_id"] or "")}
                pct = b["used"] * 100 // int(b["max_microcredits"])
                full = pct >= 100 or (b["state"] in ("active", "reached") and "UP" in stopped)
                if b["state"] in ("active", "reached"):
                    for n in [x for x in b["warn_percents"] if pct >= x] + ([100] if full else []):
                        conn.execute(text("INSERT INTO spending_budget_notices (tenant_id, budget_seq, period_start, percent, used_microcredits)"
                                          " VALUES (:t, :s, :d, :n, :u) ON CONFLICT DO NOTHING"),
                                     {"t": operator_tenant(), "s": b["amount_seq"], "d": b["period_start"], "n": n, "u": b["used"]})
                top = conn.execute(text("SELECT max(percent) FROM spending_budget_notices WHERE budget_seq=:s AND period_start=:d"),
                                   {"s": b["amount_seq"], "d": b["period_start"]}).scalar()
                single = bool(stopped & {"PIECE", "VIDEO", "RUN"})
                if b["paused"] or (b["state"] != "over" and top is None and not single):
                    continue  # a person paused it and knows; or there is nothing to say
                said.append((b, int(top or 0), single, sum(self._covers(b, w) for w, _c in still)))
        names = self._names() if said else {"clients": []}
        found = [self._finding(b, self._label(b, names), *rest) for b, *rest in said]
        with self.db.scoped(operator_tenant()) as conn:
            self._claim(conn)
            found += self._stopped_and_prices(conn)
            AL.settle(conn, operator_tenant(), SOURCE, found, how="a new period began or the budget was changed")
        return {"resumed": gone, "waiting": len(still), "alerts": len(found)}

    def _stopped_and_prices(self, conn: Connection) -> list[Any]:
        """One alert for each emergency stop and for each provider that its prices hold or make wait."""
        from brain_nexus.connectors.client_spend import NAMES
        from brain_nexus.core.guardian import alerts as AL
        from brain_nexus.core.provider_prices import HOLDS, ProviderMoney

        out = []
        for k, v in self.stops(conn).items():
            of = NAMES[k] if k else "everything"
            out.append(AL.Finding(SOURCE, "budget.stopped", f"budget:stop:{k or 'all'}", "warning", f"Emergency stop: {of}",
                                  f"{v['human_name']} stopped all new paid orders ({of}): {v['reason']}. What was sent is finished.",
                                  "Lift it on the page Budgets when the reason is gone.", LINK, "spending_stop", k or "all", None, "stop"))
        for k, st in ProviderMoney(self).states(conn).items():
            if st["state"] in (*HOLDS, "waits"):
                moved = [f"{x['model_id']}, {x['name']}: USD {_usd(x['before_microcredits'])} to USD {_usd(x['microcredits'])}" for x in st["lines"]
                         if x["before_microcredits"] is not None][:5]
                out.append(AL.Finding(SOURCE, "budget.price", f"budget:price:{k}", "critical" if st["state"] in HOLDS else "warning",
                                      f"Prices of {NAMES[k]}: orders wait", " ".join([st["words"], *moved]), "Look at the prices on the page Budgets.", LINK,
                                      "provider_price", k, None, st["state"]))
        return out

    @staticmethod
    def _finding(b: Mapping[str, Any], label: str, top: int, piece: bool, waiting: int) -> Any:
        from brain_nexus.core.guardian import alerts as AL

        each, until = EACH[b["period"]], b["period_end"].strftime("%d %B %Y, %H:%M UTC") if b["period_end"] else "when the piece is ready"
        amounts = f"USD {_usd(b['used'])} of USD {_usd(b['max_microcredits'])} is used" + (f" {each.replace('each', 'this')}." if b["period"] in PERIODS else ".")
        hold = f" {waiting} automatic {'piece waits' if waiting == 1 else 'pieces wait'} and will go on by itself." if waiting else ""
        fp = f"budget:{b['scope_key']}:{b['period']}:" + ("over" if b["state"] == "over" else f"{b['period_start']:%Y-%m-%d}")
        if b["state"] == "over":
            level, severity, title, detail = "over", "critical", f"Budget ended: {label}, {each}", \
                "Its end date has passed. Nothing more is ordered in it until somebody sets it again or removes it." + hold
        elif top >= 100:
            level, severity, title, detail = "100", "critical", f"Limit reached: {label}, {each}", \
                f"{amounts} No new order is made in it until the period ends ({until}) or somebody raises the amount.{hold}"
        elif piece:
            level, severity, title, detail = "piece", "warning", f"One piece costs more than allowed: {label}", \
                f"The highest cost of a piece is above the amount for one piece, video or run in this budget.{hold}"
        else:
            level, severity, title, detail = str(top), "warning", f"{top} % used: {label}, {each}", f"{amounts} The period ends {until}."
        return AL.Finding(SOURCE, "budget.reached" if severity == "critical" else "budget.warning", fp, severity, title[:200],
                          detail, "Look at the page Budgets.", LINK, "spending_budget", b["scope_key"], None, level)


__all__ = ["EACH", "KINDS", "PERIODS", "PROVIDERS", "SCOPES", "SOURCE", "SpendingBudgets", "WAIT", "WAITING", "order_problems", "period_of", "waits_for_money"]

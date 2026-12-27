"""What happens with a plan (Mission 45, CA44-O01/O02; migration 0101; PROPOSED; sandbox).

* a step of the approved strategy is **done**, with what shows it, and may be taken up again;
* two priorities that stand against each other are a **question** with its reason, until another person decides or it is taken back;
* the list of a brand is **kept** once a day, and again when somebody asks for it and something changed;
* three **ways** to do a plan (as planned, as much as this brand really finishes, or later) with what each one costs in pieces or days. A
  person keeps one of them as the forecast, and what really came stands beside it.

Every number is counted from stored records. What nobody measured is said as not measured, and nothing here starts work.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import uuid
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import work_control
from brain_nexus.core.authz import CLIENT_ROLES, Principal
from brain_nexus.core.clients import ClientError, is_platform_admin, row, target_tenant
from brain_nexus.core.separation import is_same_person

SYSTEM = "system:daily-plan"
WINDOW, SHORTEST = 28, 7  # days that are counted, and the fewest a brand must exist to be measured (PROPOSED)
FAR = 730  # a way that would take longer than this is no plan
DAYS_SHOWN, ENDED_SHOWN, FORECASTS_SHOWN = 14, 30, 10
PIECES = text(
    "SELECT DISTINCT ON (a.approval_id) a.approval_id, coalesce(p.kind, 'unknown') AS kind, (SELECT coalesce(max(s.created_at), a.created_at) FROM"
    " approval_signoffs s WHERE s.tenant_id = a.tenant_id AND s.approval_id = a.approval_id AND s.content_version = a.content_version) AS at"
    " FROM approvals a JOIN brain_executions e ON e.tenant_id = a.tenant_id AND e.brand_id = a.brand_id AND e.result->'state'->>'approval_id' ="
    " a.approval_id::text LEFT JOIN properties p ON p.property_id = e.property_id AND p.tenant_id = e.tenant_id WHERE a.tenant_id = :t AND a.brand_id = :b"
    " AND a.decision = 'GO' AND e.objective->>'kind' = 'production_run_b9c' AND NOT (e.objective ? 'test') ORDER BY a.approval_id, e.created_at DESC")


def today() -> date:
    return datetime.now(timezone.utc).date()


def step_ref(brand: str, step: Mapping[str, Any]) -> str:
    """A step is what it says: the same words with the same day are the same step, also in the next version."""
    return "step:" + hashlib.sha256(json.dumps([brand, step["goal"], step["title"], str(step["due"])]).encode()).hexdigest()[:24]


def finished_steps(conn: Connection, tenant: str, brand: str) -> dict[str, dict[str, Any]]:
    return {r["step_ref"]: {"at": row(r)["at"], "by": r["actor_id"], "evidence": r["evidence"], "result": r["result"]} for r in conn.execute(text(
        "SELECT DISTINCT ON (step_ref) step_ref, event, at, actor_id, evidence, result FROM plan_step_events WHERE tenant_id = :t AND brand_id = :b"
        " ORDER BY step_ref, seq DESC"), {"t": tenant, "b": brand}).mappings() if r["event"] == "done"}


# ==== questions between two priorities ================================================================================
_ASKED = ("SELECT q.question_id, q.brand_id, q.other_brand_id, q.first_ref, q.first_title, q.second_ref, q.second_title, q.question, q.evidence, q.opened_by,"
          " q.opened_at, e.outcome, e.reason, e.decided_by, e.decided_at FROM priority_questions q LEFT JOIN priority_question_ends e USING (question_id)"
          " WHERE q.tenant_id = :t")


def _asked(conn: Connection, tenant: str) -> list[dict[str, Any]]:
    return [row(r) for r in conn.execute(text(_ASKED + " ORDER BY q.opened_at, q.question_id"), {"t": tenant}).mappings()]


def with_questions(conn: Connection, tenant: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Names an open question at both priorities, and at the second one what was decided. Only priorities of this list are named."""
    here = {x["ref"]: x for x in items}
    for q in _asked(conn, tenant):
        pair = [here.get(q["first_ref"]), here.get(q["second_ref"])]
        if q["outcome"] is None:
            for x, other in ((pair[0], pair[1]), (pair[1], pair[0])):
                if x is not None:
                    x["question_id"] = q["question_id"]
                    x["conflicts"].append({
                        "text": f"An open question stands against it: {q['question']}" + (f" The other side is \u201c{other['title']}\u201d." if other else ""),
                        "evidence": f"the question of {q['opened_by']}, {q['opened_at'][:10]}: {q['evidence']}"})
        elif q["outcome"] in ("first", "second") and all(pair):
            a, b = pair if q["outcome"] == "first" else pair[::-1]
            assert a is not None and b is not None
            b["behind"] = a["ref"]  # the newest decision about a priority counts
            a["behind"] = None if a.get("behind") == b["ref"] else a.get("behind")
    return items


def named(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """For people: the title of what comes before, not its reference."""
    names = {x["ref"]: x["title"] for x in items}
    return [{**x, "behind": names.get(x["behind"])} for x in items]


def in_decided_order(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A priority that comes second by a decision stands right after the one before it, if it stood above it."""
    for x in [x for x in items if x.get("behind")]:
        first = next((n for n, y in enumerate(items) if y["ref"] == x["behind"]), None)
        now = items.index(x)
        if first is not None and now < first:
            items.insert(first, items.pop(now))
    return items


# ==== what a brand really finishes, and the ways to do a plan =========================================================
def _count(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    return [{"kind": r["kind"], "day": r["at"].astimezone(timezone.utc).date()} for r in conn.execute(PIECES, {"t": tenant, "b": brand}).mappings()]


def measured(conn: Connection, tenant: str, brand: str, pieces: list[dict[str, Any]], day: date) -> dict[str, Any]:
    """Approved pieces of the last days, also per kind of page. ``per_week`` is empty when there is nothing to measure."""
    since = conn.execute(text("SELECT created_at FROM brands WHERE tenant_id = :t AND brand_id = :b"), {"t": tenant, "b": brand}).scalar_one()
    days = min(WINDOW, (day - since.astimezone(timezone.utc).date()).days + 1)
    got = [p for p in pieces if day - timedelta(days=days) < p["day"] <= day]
    why = (f"This brand is here for {days} day(s) only; it is measured after {SHORTEST}." if days < SHORTEST else
           f"No piece was approved in the last {days} days, so nobody knows how many this brand can finish." if not got else None)
    return {"days": days, "pieces": len(got), "per_week": None if why else round(len(got) / days * 7, 1), "why_not": why,
            "branded": sum(p["kind"] == "branded" for p in got), "other": sum(p["kind"] not in ("branded", "unknown") for p in got),
            "unknown": sum(p["kind"] == "unknown" for p in got)}


def _fitted(channels: list[dict[str, Any]], total: int) -> list[dict[str, Any]]:
    """The same platforms with ``total`` pieces a week, shared as in the plan (largest remainder)."""
    whole = sum(c["posts_per_week"] for c in channels)
    exact = [c["posts_per_week"] * total / whole for c in channels]
    out = [math.floor(x) for x in exact]
    for n in sorted(range(len(exact)), key=lambda i: (out[i] - exact[i], i))[:total - sum(out)]:
        out[n] += 1
    return [{**c, "posts_per_week": n} for c, n in zip(channels, out, strict=True)]


def ways(payload: Mapping[str, Any], m: Mapping[str, Any], first: date, last: date) -> list[dict[str, Any]]:
    """As planned, as much as was measured, or later. Without a measured number only the plan itself, without a word whether it fits."""
    channels = list(payload["channels"])
    need, days, rate = sum(c["posts_per_week"] for c in channels), (last - first).days + 1, m["per_week"]
    whole = round(need * days / 7)
    fits = None if rate is None else rate >= need
    out = [{"way": "as_planned", "per_week": float(need), "pieces": whole, "last_day": last.isoformat(), "fits": fits, "channels": channels, "gives_up": (
        m["why_not"] if fits is None else "Nothing: this brand has finished as many pieces a week." if fits else
        f"This brand has finished {rate:g} a week. Up to {max(0, whole - math.floor(rate * days / 7))} of the {whole} pieces would be missing, or other work waits.")}]
    if fits is not False or rate is None:
        return out
    total, can = math.floor(rate), math.floor(rate * days / 7)
    out.append({"way": "as_measured", "per_week": rate, "pieces": can, "last_day": last.isoformat(), "fits": True,
                "channels": _fitted(channels, total) if total else [], "gives_up": f"{whole - can} pieces fewer until the same day."})
    longer = math.ceil(whole / rate * 7)
    if longer <= FAR:
        out.append({"way": "later", "per_week": rate, "pieces": whole, "last_day": (first + timedelta(days=longer - 1)).isoformat(), "fits": True,
                    "channels": _fitted(channels, total) if total else [], "gives_up": f"All pieces, but {longer - days} days later."})
    return out


def balance(payload: Mapping[str, Any], m: Mapping[str, Any]) -> dict[str, Any]:
    """How many pieces were for pages with the brand's name, against the share the plan wants."""
    known, want = m["branded"] + m["other"], payload.get("branded_share")
    share = round(100 * m["branded"] / known) if known else None
    return {"wanted": want, "measured": share, "pieces": known, "unknown": m["unknown"],
            "far_off": want is not None and share is not None and known >= 5 and abs(want - share) > 20}  # PROPOSED values


# ==== the records =====================================================================================================
class PlanRecords:
    def __init__(self, db: Any, settings: Any):
        from brain_nexus.core.content_strategy import ContentStrategies
        from brain_nexus.core.priorities import PriorityList

        self.db, self.settings, self.strategies, self.list = db, settings, ContentStrategies(db, settings), PriorityList(db, settings)

    def _audit(self, conn: Connection, p: Principal | None, t: str, what: str, ref: str, detail: dict[str, Any]) -> None:
        from brain_nexus.core.taxonomy import audit_event

        audit_event(conn, self.settings, tenant=t, actor=p.actor_id if p else SYSTEM, event_type=f"plan.{what}", ref=ref, detail=detail)

    @staticmethod
    def _worker(p: Principal) -> None:
        from brain_nexus.core.work_people import WORK_ROLES

        if not p.human or p.roles & CLIENT_ROLES or not (is_platform_admin(p) or p.roles & WORK_ROLES):
            raise ClientError(403, "FORBIDDEN", "only people of the team record what happens with a plan")

    # ---- a step is done ----
    def mark(self, p: Principal, tenant_id: str | None, brand: str, ref: str, *, done: bool, evidence: str, result: float | None) -> dict[str, Any]:
        from brain_nexus.core.content_strategy import in_force, steps_of

        self._worker(p)
        t = self.strategies._scope(p, tenant_id, brand)
        with self.db.scoped(t, brand) as conn:
            now = in_force(conn, t, brand)
            steps = with_questions(conn, t, steps_of(conn, t, brand, now, today())) if now else []
            s = next((x for x in steps if x["ref"] == ref), None)
            if now is None or s is None:
                raise ClientError(404, "STEP_NOT_FOUND", "this step is not in the plan that is in force; load the page again")
            if not self.strategies.may_mark(p, s):
                raise ClientError(403, "FORBIDDEN", "a step is closed by the person who does it or by somebody who writes the plan")
            work_control.require_running(conn, t, brand)
            if (s["done"] is not None) == done:
                raise ClientError(409, "STEP_STATE", "this step is done already" if done else "this step is open already")
            if done and s["waits_for"]:
                raise ClientError(409, "STEP_WAITS", f"\u201c{s['waits_for'][0]}\u201d comes first and is not done yet")
            if done and s.get("question_id"):
                raise ClientError(409, "STEP_QUESTIONED", "an open question stands against this step; it is decided first")
            if not done and (later := [x["title"] for x in steps if x["done"] and s["title"] in x["after"]]):
                raise ClientError(409, "STEP_NEEDED", f"\u201c{later[0]}\u201d was done after it; take that one up again first")
            conn.execute(text("INSERT INTO plan_step_events (tenant_id, brand_id, strategy_id, step_ref, title, goal, due, event, evidence, result, actor_id)"
                              " VALUES (:t, :b, :i, :r, :x, :g, :d, :e, :w, :n, :a)"),
                         {"t": t, "b": brand, "i": now["strategy_id"], "r": ref, "x": s["title"], "g": s["goal"], "d": date.fromisoformat(s["due"]),
                          "e": "done" if done else "reopened", "w": evidence, "n": result if done else None, "a": p.actor_id})
            self._audit(conn, p, t, "step_done" if done else "step_reopened", ref, {"brand_id": brand, "title": s["title"], "result": result})
            return {**next(x for x in named(with_questions(conn, t, steps_of(conn, t, brand, now, today()))) if x["ref"] == ref), "can_mark": True}

    # ---- questions ----
    def _visible(self, conn: Connection, p: Principal, t: str) -> dict[str, dict[str, Any]]:
        return {x["ref"]: x for x in self.list._client(conn, p, t, p.scope.brand_id, today())[0]}

    def questions(self, p: Principal, tenant_id: str | None) -> dict[str, Any]:
        self._worker(p)
        t = target_tenant(p, tenant_id)
        with self.db.scoped(t) as conn:
            seen, rows = self._visible(conn, p, t), _asked(conn, t)
            if p.scope.brand_id is not None:
                rows = [q for q in rows if q["brand_id"] == p.scope.brand_id]
            brands = set(conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id = :t"), {"t": t}).scalars())
            out = [self._question(conn, p, t, q, seen, brands) for q in rows]
        open_ = [q for q in out if q["outcome"] is None]
        return {"open": open_, "ended": [q for q in reversed(out) if q["outcome"] is not None][:ENDED_SHOWN], "can_ask": True}

    def _question(self, conn: Connection, p: Principal, t: str, q: dict[str, Any], seen: dict[str, dict[str, Any]], brands: set[str]) -> dict[str, Any]:
        hidden = q["other_brand_id"] not in brands or p.scope.brand_id not in (None, q["other_brand_id"])
        mine = is_same_person(conn, t, p, q["opened_by"])
        owners = {seen[r]["owner"] for r in (q["first_ref"], q["second_ref"]) if r in seen and seen[r]["owner"]}
        concerned = is_same_person(conn, t, p, *owners) if owners else False
        open_ = q["outcome"] is None
        decide = open_ and self.strategies.may_decide(p) and not mine and not concerned and not hidden
        return {**{k: q[k] for k in ("question_id", "brand_id", "question", "evidence", "opened_by", "opened_at", "outcome", "reason", "decided_by", "decided_at")},
                "first": q["first_title"], "second": "a priority of a brand you do not see" if hidden else q["second_title"],
                "gone": [q[f"{k}_title"] for k in ("first", "second") if q[f"{k}_ref"] not in seen and not (k == "second" and hidden)],
                "can": {"decide": decide, "take_back": open_ and q["opened_by"] == p.actor_id},
                "waits_for": None if not open_ or decide else "an approver who did not ask and does neither of the two"}

    def ask(self, p: Principal, tenant_id: str | None, first: str, second: str, question: str, evidence: str) -> dict[str, Any]:
        self._worker(p)
        t = target_tenant(p, tenant_id)
        if first == second:
            raise ClientError(422, "VALIDATION_FAILED", "a question needs two different priorities")
        with self.db.scoped(t) as conn:
            seen = self._visible(conn, p, t)
            a, b = seen.get(first), seen.get(second)
            if a is None or b is None:
                raise ClientError(404, "PRIORITY_NOT_FOUND", "one of the two is not in the list any more; load the page again")
            if any({q["first_ref"], q["second_ref"]} == {first, second} and q["outcome"] is None for q in _asked(conn, t)):
                raise ClientError(409, "QUESTION_OPEN", "there is an open question about these two already")
            qid = conn.execute(text("INSERT INTO priority_questions (tenant_id, brand_id, other_brand_id, first_ref, first_title, second_ref, second_title, question,"
                                    " evidence, opened_by) VALUES (:t, :b, :o, :f, :ft, :s, :st, :q, :e, :a) RETURNING question_id"),
                               {"t": t, "b": a["brand_id"], "o": b["brand_id"], "f": first, "ft": a["title"], "s": second, "st": b["title"], "q": question,
                                "e": evidence, "a": p.actor_id}).scalar_one()
            self._audit(conn, p, t, "question_asked", str(qid), {"brand_id": a["brand_id"], "first": first, "second": second})
        return self.questions(p, tenant_id)

    def end(self, p: Principal, tenant_id: str | None, question_id: str, outcome: str, reason: str) -> dict[str, Any]:
        self._worker(p)
        t = target_tenant(p, tenant_id)
        q = next((x for x in self.questions(p, tenant_id)["open"] if x["question_id"] == question_id), None)
        if q is None:
            raise ClientError(404, "QUESTION_NOT_FOUND", "there is no such open question")
        if not q["can"]["take_back" if outcome == "withdrawn" else "decide"]:
            raise ClientError(403, "NOT_YOURS", "the person who asked takes the question back; an approver who did not ask and does neither of the two decides it")
        with self.db.scoped(t) as conn:
            conn.execute(text("INSERT INTO priority_question_ends (question_id, tenant_id, brand_id, outcome, reason, decided_by) VALUES (CAST(:q AS uuid), :t, :b, :o,"
                              " :r, :a)"), {"q": question_id, "t": t, "b": q["brand_id"], "o": outcome, "r": reason, "a": p.actor_id})
            self._audit(conn, p, t, "question_ended", question_id, {"brand_id": q["brand_id"], "outcome": outcome})
        return self.questions(p, tenant_id)

    # ---- the plan of a day ----
    def _keep(self, conn: Connection, p: Principal | None, t: str, brand: str, day: date) -> bool:
        """Writes what stands on the list of the brand now; nothing when it is the same as before or when there is nothing to do."""
        from brain_nexus.core.content_strategy import NEAR

        until = (day + NEAR).isoformat()
        items = [{k: x[k] for k in ("ref", "kind", "title", "goal", "owner", "owner_name", "due", "state", "gaps", "waits_for", "conflicts", "metric", "target")}
                 for x in self.list.ordered(self.list._client(conn, p, t, brand, day)[0])
                 if x["gaps"] or x["conflicts"] or x["state"] == "stopped" or (x["due"] and x["due"] <= until)]
        sha = hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"daily-plan:{t}:{brand}"})
        last = conn.execute(text("SELECT version, items_sha256 FROM daily_plans WHERE tenant_id = :t AND brand_id = :b AND day = :d ORDER BY version DESC LIMIT 1"),
                            {"t": t, "b": brand, "d": day}).first()
        if (last is None and not items) or (last is not None and (p is None or last[1] == sha)):
            return False
        n = last[0] + 1 if last else 1
        conn.execute(text("INSERT INTO daily_plans (tenant_id, brand_id, day, version, items, items_sha256, kept_by) VALUES (:t, :b, :d, :n, CAST(:i AS jsonb), :h, :a)"),
                     {"t": t, "b": brand, "d": day, "n": n, "i": json.dumps(items), "h": sha, "a": p.actor_id if p else SYSTEM})
        self._audit(conn, p, t, "day_kept", f"{brand}:{day.isoformat()}:{n}", {"brand_id": brand, "items": len(items), "sha256": sha})
        return True

    def keep_day(self, p: Principal, tenant_id: str | None, brand: str) -> dict[str, Any]:
        self._worker(p)
        t = self.strategies._scope(p, tenant_id, brand)
        with self.db.scoped(t) as conn:
            new = self._keep(conn, p, t, brand, today())
        return {**self.days(p, tenant_id, brand), "kept": new}

    def days(self, p: Principal, tenant_id: str | None, brand: str) -> dict[str, Any]:
        self._worker(p)
        t = self.strategies._scope(p, tenant_id, brand)
        with self.db.scoped(t, brand) as conn:
            rows = [row(r) | {"items": r["items"]} for r in conn.execute(text(
                "SELECT DISTINCT ON (day) day, version, items, kept_by, kept_at FROM daily_plans WHERE tenant_id = :t AND brand_id = :b ORDER BY day DESC, version DESC"
                " LIMIT :n"), {"t": t, "b": brand, "n": DAYS_SHOWN}).mappings()]
            wanted: dict[str, set[str]] = {}  # every step the day began with or got later
            for d, r in conn.execute(text("SELECT DISTINCT day, i->>'ref' FROM daily_plans, jsonb_array_elements(items) i WHERE tenant_id = :t AND brand_id = :b AND"
                                          " i->>'kind' = 'step' AND day = ANY(:d)"), {"t": t, "b": brand, "d": [date.fromisoformat(x["day"]) for x in rows]}):
                wanted.setdefault(d.isoformat(), set()).add(r)
            events = [dict(e) for e in conn.execute(text("SELECT step_ref, event, at FROM plan_step_events WHERE tenant_id = :t AND brand_id = :b ORDER BY seq"),
                                                    {"t": t, "b": brand}).mappings()]
        for r in rows:
            end: dict[str, str] = {}
            for e in events:
                if e["at"].astimezone(timezone.utc).date().isoformat() <= r["day"]:
                    end[e["step_ref"]] = e["event"]
            refs = wanted.get(r["day"], set())
            r["steps"], r["done"] = len(refs), sum(end.get(x) == "done" for x in refs)
        return {"brand_id": brand, "today": today().isoformat(), "days": rows, "kept": None}

    def keep_all(self, day: date | None = None) -> dict[str, int]:
        """Once a day for every brand of every active client. A brand that fails is counted and does not stop the others."""
        from brain_nexus.core.clients import ClientStore

        out, day = {"brands": 0, "kept": 0, "failed": 0}, day or today()
        for t in ClientStore(self.db, self.settings).tenant_ids():
            with self.db.scoped(t) as conn:
                brands = conn.execute(text(
                    "SELECT b.brand_id FROM brands b JOIN tenants c ON c.tenant_id = b.tenant_id WHERE b.tenant_id = :t AND c.status = 'active' AND NOT EXISTS (SELECT 1"
                    " FROM daily_plans d WHERE d.tenant_id = b.tenant_id AND d.brand_id = b.brand_id AND d.day = :d) ORDER BY 1"), {"t": t, "d": day}).scalars().all()
            for b in brands:
                out["brands"] += 1
                try:
                    with self.db.scoped(t) as conn:
                        out["kept"] += self._keep(conn, None, t, str(b), day)
                except Exception:  # noqa: BLE001 - counted; the next pass tries again
                    out["failed"] += 1
                    logging.getLogger("brain_nexus.plans").exception("daily plan not kept", extra={"event": "daily_plan_failed"})
        return out

    # ---- the ways to do a plan, and the forecast ----
    def _of(self, conn: Connection, t: str, brand: str, strategy_id: str | None) -> dict[str, Any] | None:
        """The version that is written or waits, else the one in force; or the one that is named."""
        from brain_nexus.core.content_strategy import COLUMNS, in_force

        if strategy_id is not None:
            try:
                r = conn.execute(text(f"SELECT {COLUMNS} FROM content_strategies WHERE tenant_id = :t AND brand_id = :b AND strategy_id = :i"),
                                 {"t": t, "b": brand, "i": uuid.UUID(strategy_id)}).mappings().first()
            except ValueError:
                r = None
            if r is None:
                raise ClientError(404, "NOT_FOUND", "strategy version not found")
            return dict(r)
        r = conn.execute(text(f"SELECT {COLUMNS} FROM content_strategies WHERE tenant_id = :t AND brand_id = :b AND status IN ('DRAFT', 'SUBMITTED') ORDER BY version DESC"
                              " LIMIT 1"), {"t": t, "b": brand}).mappings().first()
        if r is not None:
            return dict(r)
        now = in_force(conn, t, brand)
        return self._of(conn, t, brand, str(now["strategy_id"])) if now else None

    def scenarios(self, p: Principal, tenant_id: str | None, brand: str, strategy_id: str | None = None) -> dict[str, Any]:
        self._worker(p)
        t, day = self.strategies._scope(p, tenant_id, brand), today()
        with self.db.scoped(t, brand) as conn:
            pieces = _count(conn, t, brand)
            m, s = measured(conn, t, brand, pieces, day), self._of(conn, t, brand, strategy_id)
            kept = [row(r) for r in conn.execute(text(
                "SELECT f.forecast_id, s.version AS strategy_version, f.way, f.pieces, f.first_day, f.last_day, f.reason, f.kept_by, f.kept_at FROM plan_forecasts f JOIN"
                " content_strategies s USING (strategy_id) WHERE f.tenant_id = :t AND f.brand_id = :b ORDER BY f.kept_at DESC LIMIT :n"),
                {"t": t, "b": brand, "n": FORECASTS_SHOWN}).mappings()]
        for f in kept:
            first, last = date.fromisoformat(f["first_day"]), date.fromisoformat(f["last_day"])
            f["came"] = sum(first <= x["day"] <= min(last, day) for x in pieces)
            f["expected_by_now"] = round(f["pieces"] * min(1.0, max(0, (day - first).days + 1) / ((last - first).days + 1)))
            f["over"] = last < day
        out: dict[str, Any] = {"brand_id": brand, "strategy_id": None, "version": None, "first_day": None, "last_day": None, "measured": m, "ways": [],
                               "balance": balance({}, m), "forecasts": kept, "can_keep": self.strategies.may_write(p)}
        if s is None:
            return out
        due = [date.fromisoformat(x["due"]) for x in s["payload"].get("steps") or []]
        first = max(day, s["valid_from"] or day)
        last = max(first, s["valid_to"] or max(due, default=first + timedelta(days=WINDOW - 1)))
        return {**out, "strategy_id": str(s["strategy_id"]), "version": s["version"], "first_day": first.isoformat(), "last_day": last.isoformat(),
                "ways": ways(s["payload"], m, first, last), "balance": balance(s["payload"], m)}

    def keep_forecast(self, p: Principal, tenant_id: str | None, brand: str, strategy_id: str, way: str, reason: str) -> dict[str, Any]:
        if not self.strategies.may_write(p):
            raise ClientError(403, "FORBIDDEN", "a forecast is kept by the people who write the strategy")
        now = self.scenarios(p, tenant_id, brand, strategy_id)
        w = next((x for x in now["ways"] if x["way"] == way), None)
        if w is None:
            raise ClientError(409, "WAY_NOT_POSSIBLE", "this way is not possible with the numbers of today; load the page again")
        t = target_tenant(p, tenant_id)
        with self.db.scoped(t, brand) as conn:
            fid = conn.execute(text("INSERT INTO plan_forecasts (tenant_id, brand_id, strategy_id, way, pieces, first_day, last_day, measured, reason, kept_by) VALUES (:t, :b,"
                                    " CAST(:i AS uuid), :w, :n, :f, :l, CAST(:m AS jsonb), :r, :a) RETURNING forecast_id"),
                               {"t": t, "b": brand, "i": strategy_id, "w": way, "n": w["pieces"], "f": date.fromisoformat(now["first_day"]),
                                "l": date.fromisoformat(w["last_day"]), "m": json.dumps(now["measured"]), "r": reason, "a": p.actor_id}).scalar_one()
            self._audit(conn, p, t, "forecast_kept", str(fid), {"brand_id": brand, "way": way, "pieces": w["pieces"], "until": w["last_day"]})
        return self.scenarios(p, tenant_id, brand, strategy_id)


__all__ = ["PlanRecords", "balance", "finished_steps", "in_decided_order", "measured", "named", "step_ref", "ways", "with_questions"]

"""What was recorded and approved earlier counts in the next calculation (Mission 45, abilities C001 to C006).

A person enters figures and observed signals, a second person approves them. Until now that was the end of them: the next
calculation began with nothing. Now the approved entries of the same brand join it. Rules:

* only entries a run found usable, and only of runs a person approved (GO); never those that are for reporting only;
* a newer entry about the same source, figure and period replaces the older one, both are never counted and never averaged;
* practice entries stay marked as practice, as before;
* figures of different regions, or of a day, a week and a month, are never put into one average;
* an observed signal counts again only while it has not run out;
* a call to buy or sell never counts, also one that was approved before this was checked;
* only what AI may read today (TR15-01): a place without an answer counts as one that AI may not read, also when a person approved the
  entry before that question existed, and a later no for a source of the same name holds for it too.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.skills_analytics import parse_ts
from brain_nexus.agents.central_brain.trade_calls import is_trade_call

MAX_RUNS = 100
MAX_KEPT = 1000
_APPROVED = text(
    "SELECT e.execution_id, e.approval_id, a.decided_at, e.spec_workflow_id AS workflow, e.result, e.created_at FROM brain_executions e JOIN approvals a ON a.tenant_id = e.tenant_id AND"
    " a.brand_id = e.brand_id AND a.approval_id = e.approval_id AND a.decision = 'GO' WHERE e.tenant_id = :t AND e.brand_id = :b AND e.spec_workflow_id = :w"
    " AND e.objective -> 'research' ->> 'workflow' = :w AND (CAST(:r AS uuid) IS NULL OR e.execution_id = CAST(:r AS uuid)) ORDER BY e.created_at DESC, e.execution_id LIMIT :n")

_REFUSED = text("SELECT name, CAST(source_id AS text) FROM research_sources WHERE tenant_id = :t AND brand_id = :b AND ai_use = 'refused'")


def approved_runs(db: Any, tenant: str, brand: str, workflow: str, run_id: str | None = None) -> list[dict[str, Any]]:
    with db.scoped(tenant, brand) as conn:
        return approved_in(conn, tenant, brand, workflow, run_id)


def approved_in(conn: Any, tenant: str, brand: str, workflow: str, run_id: str | None = None) -> list[dict[str, Any]]:
    runs = [dict(r) for r in conn.execute(_APPROVED, {"t": tenant, "b": brand, "w": workflow, "n": MAX_RUNS, "r": run_id}).mappings()]
    if runs:
        no = {place_key(x) for r in conn.execute(_REFUSED, {"t": tenant, "b": brand}) for x in r} - {""}
        for r in runs:
            r["refused_today"] = no
    return runs


def place_key(name: Any) -> str:
    """The name of a place as the entry form writes it ("Town paper" is "town-paper")."""
    plain = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:80].rstrip("-")


def no_ai(run: dict[str, Any], places: Iterable[str]) -> str | None:
    """``refused`` or ``unknown`` when AI may not read one of these places of a run today, otherwise None. Practice needs no answer."""
    rows = {str(s.get("source_id")): s for s in (run["result"] or {}).get("sources") or []}
    said = ["refused" if place_key(p) in run.get("refused_today", ()) else "allowed" if (s := rows.get(p) or {}).get("synthetic") else
            s.get("ai_use") or "unknown" for p in places]
    return "refused" if "refused" in said else None if said and set(said) == {"allowed"} else "unknown"


def places_of(o: dict[str, Any], c: dict[str, Any]) -> set[str]:
    """Every place an observation rests on: where it was seen, through what else it came in, and what supports it."""
    return {str(r["source_id"]) for r in o.get("source_refs") or [] if r.get("source_id")} | {str(c["source_id"])} | {
        str(e["source_id"]) for e in c.get("evidence") or [] if e.get("stance") == "supports" and e.get("source_id")}


def not_read(w02: list[dict[str, Any]], w03: list[dict[str, Any]], now: str) -> list[dict[str, str]]:
    """The places of approved entries that would count if AI might read them, each once, with why it may not. What ran out, or was
    entered again with an answer since, is not named."""
    figures, signals = {period_key(x) for x in records_of(w02)}, {(s["topic"].strip().lower(), s["source_id"]) for s in signals_of(w03)}
    out: dict[str, str] = {}
    for r in (*w02, *w03):
        res = r["result"] or {}
        held = {str(x["source_id"]) for x in res.get("records") or [] if x.get("usable") and x.get("value") is not None and period_key(x) not in figures}
        for c in res.get("candidates") or []:
            if c.get("status") == "CANDIDATE" and c["expires_at"] > now and (c["topic"].strip().lower(), c["source_id"]) not in signals:
                held |= places_of({}, c)
        for p in held:
            if (why := no_ai(r, [p])) is not None and out.get(p) != "refused":
                out[p] = why
    return [{"source_id": p, "ai_use": w} for p, w in sorted(out.items())]


def period_key(x: Any) -> tuple[str, ...]:
    g = x.get if isinstance(x, dict) else lambda k: getattr(x, k)
    return (*(str(g(k)) for k in ("source_id", "kind", "metric", "unit", "period_start_at", "period_end_at", "synthetic")), region_key(g("region")))


def region_key(region: str | None) -> str:
    return " ".join((region or "").split()).casefold()


def covers(start_at: str, end_at: str) -> str:
    """How much time a figure covers: a day, a week, a month, or so many days."""
    days = (parse_ts(end_at) - parse_ts(start_at)).total_seconds() / 86400
    return "day" if days <= 1.5 else "week" if 6.5 <= days <= 7.5 else "month" if 27 <= days <= 32 else f"{round(days)} days"


def records_of(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The usable figures of approved runs (newest run first), one per source, figure and period."""
    out: dict[tuple[str, ...], dict[str, Any]] = {}
    for r in runs:
        res = r["result"] or {}
        reg = res.get("evidence_registry") or {}
        may = {*(reg.get("searchable_after_approval") or []), *(reg.get("synthetic_labelled") or [])}
        for x in res.get("records") or []:
            if x.get("usable") and x.get("value") is not None and x["record_id"] in may and len(out) < MAX_KEPT and no_ai(r, [str(x["source_id"])]) is None:
                out.setdefault(period_key(x), {**x, "run_id": str(r["execution_id"])})
    return sorted(out.values(), key=lambda x: (x["source_id"], x["metric"], x["period_start_at"]))


def signals_of(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The signals approved runs accepted: who observed which subject, and until when that holds."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for r in runs:
        for c in (r["result"] or {}).get("candidates") or []:
            if (c.get("status") == "CANDIDATE" and len(out) < MAX_KEPT and not is_trade_call(c["topic"], c.get("claim"))
                    and no_ai(r, places_of({}, c)) is None):
                out.setdefault((c["topic"].strip().lower(), c["source_id"]), {
                    **{k: c[k] for k in ("topic", "source_id", "observed_at", "expires_at", "synthetic")}, "run_id": str(r["execution_id"])})
    return list(out.values())


def wanted_now(runs: list[dict[str, Any]], now: str) -> list[dict[str, Any]]:
    """Subjects people found in demand: checked by two sources, approved by a person, not run out. Practice is left out, as
    practice figures never decide a subject."""
    out: dict[str, dict[str, Any]] = {}
    for r in runs:
        res = r["result"] or {}
        seen = {c.get("signal_id"): c for c in res.get("candidates") or []}
        for o in res.get("opportunities") or []:
            c = seen.get(o.get("signal_id"))
            if c is None or is_trade_call(o["topic"]) or is_trade_call(c.get("topic"), c.get("claim")) or no_ai(r, places_of(o, c)) is not None:
                continue
            if not o.get("synthetic") and o["expires_at"] > now and o["topic"].strip().lower() not in out:
                out[o["topic"].strip().lower()] = {"topic": o["topic"], "score": round(min(1.0, max(0.0, float(o["score"]))), 4),
                                                   "expires_at": o["expires_at"], "run_id": str(r["execution_id"])}
    return list(out.values())


def with_history(records: tuple[Any, ...], history: tuple[Any, ...], start_at: str, end_at: str) -> tuple[Any, ...]:
    """The figures of this run and the earlier ones of its time window that it does not replace."""
    own = {period_key(x) for x in records if x.usable}
    return (*records, *(x for x in history if x.period_start_at >= start_at and x.period_end_at <= end_at and period_key(x) not in own))


def series(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: dict[tuple[str, ...], dict[str, Any]] = {}
    for x in records:
        span, region = covers(x["period_start_at"], x["period_end_at"]), x.get("region")
        k = (x["source_id"], x["metric"], x["unit"], x["kind"], str(x["synthetic"]), span, region_key(region))
        s = out.setdefault(k, {"source_id": x["source_id"], "metric": x["metric"], "unit": x["unit"], "kind": x["kind"], "practice": bool(x["synthetic"]),
                               "covers": span, "region": region, "points": []})
        s["points"].append({"start_at": x["period_start_at"], "end_at": x["period_end_at"], "value": x["value"], "run_id": x["run_id"]})
    return list(out.values())


def view(db: Any, tenant: str, brand: str, now: str) -> dict[str, Any]:
    from brain_nexus.agents.central_brain import signal_piece

    w02, w03 = approved_runs(db, tenant, brand, "W02"), approved_runs(db, tenant, brand, "W03")
    return {"brand_id": brand, "approved_runs": len(w02) + len(w03), "series": series(records_of(w02)),
            "signals": [{**{k: s[k] for k in ("topic", "source_id", "observed_at", "expires_at", "run_id")}, "practice": bool(s["synthetic"]),
                         "in_force": s["expires_at"] > now} for s in signals_of(w03)],
            "pieces": signal_piece.offers(db, tenant, w03, now), "held_back": not_read(w02, w03, now)}

"""What a published piece did after 7 and after 30 days, and what a person concludes from it (Mission 45, TR13-06).

The days count from the confirmed publication; without one there is nothing to look back at and the page says so. The figures are the
stored ones of ``youtube.performance`` and of the registered journeys; this module measures nothing itself.

* **Starting figures**: the middle value of the comparable pieces of the same channel that went out before this one, over as many days.
  Without such pieces there are none, and the review says so.
* **Finding, next step, person and date** are written by a person. Nothing changes by itself: the next step is done where it belongs
  (a planned comparison, a proposal in the Learning Center, the next order).
* **Limits** are added by the application and cannot be left out. Words that promise a result are refused.
* **More pieces like this** is a step only while the measured work of the brand leaves room for them: a capacity nobody measured, and
  work that waits or was begun late, both refuse it. What was measured then stays in the review.
* A review keeps the figures it was written about. A correction is a new version. Practice stays marked as practice.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import brand_places
from brain_nexus.core.authz import Principal, is_client, property_in_scope
from brain_nexus.core.clients import ClientError, ClientStore, row
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.work_people import WORK_ROLES, names, people
from brain_nexus.infra.db import Database
from brain_nexus.publishing.progress import called_back
from brain_nexus.publishing.youtube.performance import ENOUGH, METRICS, STATES, PiecePerformance

DAYS = (7, 30)
WRITE = frozenset({"publisher", "brand_editor", "tenant_admin"})
NEXT = {"go_on": "Go on as planned", "compare": "Plan a comparison", "change": "Change something in the next piece",
        "stop": "Make no more pieces like this", "wait": "Wait for more pieces",
        "more": "Make more pieces like this"}
CAPACITY_HOURS = 72
PROMISE = re.compile(r"\b(guarant\w*|risk[- ]free|(?:will|must) (?:surely|certainly|definitely|always)|(?:always|never) (?:works?|fails?)|sure to|"
                     r"certain to|bound to|proven to|100 ?%)", re.I)
NOT_WHY = "One piece differs from another in more than one thing. The figures show what happened, not why, and promise nothing for the next piece."
NOT_YOURS = "This piece does not belong to your property. Somebody of its property or of the whole brand writes its look back."
NO_PLATFORM = "This platform gives no figures here. Only counted visits and results can be shown."


def limits_of(x: dict[str, Any]) -> list[str]:
    """What a reader has to know before trusting the figures of one look back. Never empty."""
    out = []
    if x["synthetic"]:
        out.append("This was a practice publication. Nobody outside saw it, so no figure says anything about real people.")
    if x["state"] == "no_platform_figures":
        out.append(NO_PLATFORM)
    if x["state"] == "measured" and (missing := sum(v is None for v in x["metrics"].values())):
        out.append(f"{missing} of {len(x['metrics'])} figures were not reported by the platform. Not reported is not zero.")
    n = x["baseline"]["pieces"]
    if not n:
        out.append("There are no starting figures: no comparable piece was measured before this one.")
    elif n < ENOUGH:
        out.append(f"The starting figures rest on {n} earlier {'piece' if n == 1 else 'pieces'}; it takes {ENOUGH} for a fair middle value.")
    if not x["results"]:
        out.append("No visit or result was counted for this piece in these days. That can also mean that nothing was set up to count them.")
    return [*out, NOT_WHY]


def room(c: dict[str, Any]) -> str:
    """``not_measured``: nothing was finished in these hours, so nobody knows. ``full``: something waits or was begun late."""
    return "not_measured" if not c["finished"] or c["hours_per_piece"] is None else "full" if c["waiting"] or c["late"] else "room"


def capacity_of(conn: Connection, tenant: str, brand: str) -> dict[str, Any]:
    """What the brand really worked off in the last three days, from its stored runs. An unknown figure stays unknown."""
    w = brand_places.view(conn, tenant, brand, CAPACITY_HOURS)
    out = {"hours": CAPACITY_HOURS, "places": w["in_force"], "running": w["running"], "waiting": w["waiting"],
           **{k: sum(x[of] for x in w["windows"]) for k, of in (("came_in", "arrivals"), ("finished", "completed"), ("failed", "failed"), ("late", "sla_misses"))},
           "hours_per_piece": round(1 / w["per_place_hour"], 2) if w["per_place_hour"] else None}
    return {**out, "state": room(out)}


def starting_figures(x: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, Any]:
    before = [y for y in others if y["state"] == "measured" and y["format"] == x["format"] and y["published_at"] < x["published_at"]]
    got = {k: [y["metrics"][k] for y in before if y["metrics"].get(k) is not None] for k in METRICS}
    return {"pieces": len(before), "metrics": {k: median(v) if v else None for k, v in got.items()}}


def _results(conn: Connection, tenant: str, brand: str, job: str, start: datetime, days: int, practice: bool) -> list[dict[str, Any]]:
    """Counted visits and results of these days; what a website reported and what a person recorded stay apart."""
    return [dict(r) for r in conn.execute(text(
        "SELECT CASE WHEN e.synthetic THEN 'practice' WHEN e.recorded_via = 'person' THEN 'by_hand' ELSE 'reported' END AS how,"
        " count(*) FILTER (WHERE e.kind = 'click') AS visits, count(*) FILTER (WHERE e.kind = 'conversion' AND NOT EXISTS (SELECT 1 FROM"
        " counted_visits x WHERE x.takes_back = e.event_id)) AS results FROM counted_visits e WHERE e.tenant_id = :t AND e.brand_id = :b AND"
        " e.job_id = CAST(:j AS uuid) AND e.synthetic = :s AND e.occurred_at >= :a AND e.occurred_at < :z GROUP BY 1 ORDER BY 1"),
        {"t": tenant, "b": brand, "j": job, "s": practice, "a": start, "z": start + timedelta(days=days)}).mappings()]


class LookBack:
    def __init__(self, db: Database, settings: Any, analytics: Any, clock: Callable[[], datetime] | None = None):
        self.db, self.settings, self.clock = db, settings, clock or (lambda: datetime.now(timezone.utc))
        self.videos = PiecePerformance(analytics, self.clock)

    def _others(self, conn: Connection, tenant: str, brand: str, days: int) -> list[dict[str, Any]]:
        """Publications on a platform that gives no figures. Real ones and practice are never shown together."""
        rows = [dict(r) for r in conn.execute(text(
            "SELECT j.job_id::text AS job_id, j.account_id, j.platform, j.format, j.synthetic, j.receipt->>'observed_at' AS seen, coalesce(j.content->>'title', '') AS"
            " title, (SELECT min(e.created_at) FROM publication_job_events e WHERE e.job_id = j.job_id AND e.state = 'PUBLISHED') AS first_out FROM"
            " publication_jobs j WHERE j.tenant_id = :t AND j.brand_id = :b AND j.platform <> 'youtube' AND j.state = 'PUBLISHED' AND j.receipt IS NOT"
            " NULL ORDER BY j.created_at DESC LIMIT 200"), {"t": tenant, "b": brand}).mappings()]
        if any(not r["synthetic"] for r in rows):
            rows = [r for r in rows if not r["synthetic"]]
        back = called_back(conn, tenant, [(brand, r["job_id"]) for r in rows if not r["synthetic"]])
        out = []
        for r in rows:
            at = datetime.fromisoformat(r["seen"].replace("Z", "+00:00")) if r["seen"] else r["first_out"]
            if at is None:
                continue
            last = at.astimezone(timezone.utc).date() + timedelta(days=days - 1)
            state = "withdrawn" if back.get(r["job_id"]) == "WITHDRAWN" else "running" if last >= self.clock().date() else "no_platform_figures"
            out.append({**{k: r[k] for k in ("job_id", "account_id", "platform", "format", "title", "synthetic")}, "video_id": None, "published_at": format_utc(at),
                        "period_start": at.astimezone(timezone.utc).date().isoformat(), "period_end": last.isoformat(), "state": state,
                        "state_text": STATES.get(state, NO_PLATFORM), "metrics": dict.fromkeys(METRICS)})
        return out

    def _pieces(self, conn: Connection, tenant: str, brand: str, days: int) -> list[dict[str, Any]]:
        out = self._others(conn, tenant, brand, days)
        for a in conn.execute(text("SELECT DISTINCT account_id FROM publication_jobs WHERE tenant_id = :t AND brand_id = :b AND platform = 'youtube' AND"
                                   " state = 'PUBLISHED' ORDER BY 1"), {"t": tenant, "b": brand}).scalars().all():
            out += [{**{k: x[k] for k in ("job_id", "video_id", "format", "title", "synthetic", "published_at", "period_start", "period_end", "state", "state_text",
                                          "metrics")}, "account_id": a, "platform": "youtube"} for x in self.videos._pieces(conn, tenant, a, days)[0]]
        for x in out:
            x["title"] = x["title"] or "No title"
            x["baseline"] = starting_figures(x, [y for y in out if y["account_id"] == x["account_id"]])
            x["results"] = _results(conn, tenant, brand, x["job_id"], datetime.fromisoformat(x["published_at"].replace("Z", "+00:00")), days, x["synthetic"])
            x["due_on"] = (date.fromisoformat(x["period_end"]) + timedelta(days=1)).isoformat()
        return out

    def figures(self, conn: Connection, tenant: str, brand: str, days: int) -> list[dict[str, Any]]:
        """The stored figures only, for a reader that writes no look back (core/commercial/client_interface.py)."""
        if days not in DAYS:
            raise ClientError(422, "VALIDATION_FAILED", "days: 7 or 30")
        return self._pieces(conn, tenant, brand, days)

    @staticmethod
    def _other(conn: Connection, p: Principal, tenant: str, brand: str) -> set[str]:
        """The publications that do not belong to the property this person is limited to; for people of the whole brand none."""
        if property_in_scope(p, None):
            return set()
        return {j for j, prop in conn.execute(text("SELECT job_id::text, property_id FROM publication_jobs WHERE tenant_id = :t AND brand_id = :b"),
                                              {"t": tenant, "b": brand}).all() if not property_in_scope(p, prop)}

    def view(self, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
        with self.db.scoped(tenant, brand) as conn:
            called, team = names(conn, tenant), people(conn, tenant, brand, WORK_ROLES)
            written: dict[tuple[str, int], list[dict[str, Any]]] = {}
            for r in conn.execute(text("SELECT job_id::text AS job_id, days, version, figures, limits, finding, next_step, next_text, person, do_by, written_by,"
                                       " written_at FROM published_reviews WHERE tenant_id = :t AND brand_id = :b ORDER BY version DESC"),
                                  {"t": tenant, "b": brand}).mappings():
                x = row(r)
                written.setdefault((x.pop("job_id"), x.pop("days")), []).append({
                    **x, "limits": list(x["limits"]), "do_by": str(r["do_by"]), "next_label": NEXT[x["next_step"]],
                    "person_name": called.get(x["person"], x["person"]), "written_by_name": called.get(x["written_by"], x["written_by"])})
            items, other = [], self._other(conn, p, tenant, brand)
            for d in DAYS:
                for x in self._pieces(conn, tenant, brand, d):
                    had = written.get((x["job_id"], d), [])
                    step = "written" if had else "not_counted" if x["state"] in ("withdrawn", "private") else "not_yet" if x["state"] == "running" else \
                        "figures_missing" if x["state"] == "not_fetched" else "to_write"
                    items.append({**x, "days": d, "step": step, "limits": limits_of(x), "review": had[0] if had else None, "earlier": had[1:],
                                  "version": had[0]["version"] if had else 0, "not_yours": NOT_YOURS if x["job_id"] in other else None})
            capacity = capacity_of(conn, tenant, brand)
        items.sort(key=lambda x: (x["published_at"], x["days"]), reverse=True)
        no = None if p.human and p.roles & WRITE else "An editor, a publisher or an administrator of the client writes the look back."
        return {"brand_id": brand, "days": list(DAYS), "items": items, "practice": any(x["synthetic"] for x in items),
                "next_steps": [{"key": k, "label": v} for k, v in NEXT.items()], "people": [{"actor_id": x["actor_id"], "name": x["name"]} for x in team],
                "capacity": capacity, "may_write": no is None, "why_not": no, "waiting": sum(x["step"] in ("to_write", "figures_missing") for x in items)}

    def write(self, p: Principal, tenant: str, brand: str, *, job_id: str, days: int, expected_version: int, finding: str, next_step: str, next_text: str,
              person: str, do_by: date) -> dict[str, Any]:
        if is_client(p) or not (p.human and p.roles & WRITE):
            raise ClientError(403, "FORBIDDEN", "an editor, a publisher or an administrator of the client writes the look back")
        finding, next_text = finding.strip(), next_text.strip()
        if any(secret_kinds(x) for x in (finding, next_text)):
            raise ClientError(422, "SECRET_REFUSED", "a look back never holds a password or a key")
        if m := PROMISE.search(f"{finding}\n{next_text}"):
            raise ClientError(422, "PROMISE_REFUSED", f'"{m[0]}" promises a result; say what was seen and what is tried next')
        with self.db.scoped(tenant, brand) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('look-back:' || :j || ':' || :d))"), {"j": job_id, "d": str(days)})
            x = next((x for x in self._pieces(conn, tenant, brand, days) if x["job_id"] == job_id), None)
            if x is None:
                raise ClientError(404, "NOT_FOUND", "there is no confirmed publication of this brand with that number")
            if job_id in self._other(conn, p, tenant, brand):
                raise ClientError(403, "SCOPE_DENIED", NOT_YOURS)
            if x["state"] == "running":
                raise ClientError(409, "TOO_EARLY", f"the {days} days are over on {x['due_on']}")
            if x["state"] == "not_fetched":
                raise ClientError(409, "FIGURES_MISSING", "the figures of these days were not fetched yet; fetch them first")
            if x["state"] in ("withdrawn", "private"):
                raise ClientError(409, "NOT_COUNTED", x["state_text"])
            if do_by < self.clock().date():
                raise ClientError(422, "VALIDATION_FAILED", "the day of the next step is over already")
            if person not in {q["actor_id"] for q in people(conn, tenant, brand, WORK_ROLES)}:
                raise ClientError(409, "PERSON_NOT_AVAILABLE", "this person is not an active member of the team of this brand")
            last = conn.execute(text("SELECT coalesce(max(version), 0) FROM published_reviews WHERE tenant_id = :t AND job_id = CAST(:j AS uuid) AND days = :d"),
                                {"t": tenant, "j": job_id, "d": days}).scalar_one()
            if last != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "somebody wrote this in the meantime; look at it again")
            capacity = capacity_of(conn, tenant, brand)
            if next_step == "more" and capacity["state"] == "not_measured":
                raise ClientError(409, "CAPACITY_NOT_MEASURED", f"no work of this brand was finished in the last {CAPACITY_HOURS} hours, so nobody knows whether more can be made")
            if next_step == "more" and capacity["state"] == "full":
                raise ClientError(409, "CAPACITY_FULL", f"{capacity['waiting']} pieces wait and {capacity['late']} were begun late in the last {CAPACITY_HOURS} hours; first work these off")
            figures = {**{k: x[k] for k in ("published_at", "period_start", "period_end", "state", "metrics", "baseline", "results")}, "capacity": capacity}
            conn.execute(text(
                "INSERT INTO published_reviews (tenant_id, brand_id, job_id, days, version, synthetic, figures, limits, finding, next_step, next_text, person, do_by,"
                " written_by) VALUES (:t, :b, CAST(:j AS uuid), :d, :v, :s, CAST(:f AS jsonb), :l, :fi, :n, :nt, :p, :by, :u)"),
                {"t": tenant, "b": brand, "j": job_id, "d": days, "v": last + 1, "s": x["synthetic"], "f": json.dumps(figures), "l": limits_of(x), "fi": finding,
                 "n": next_step, "nt": next_text, "p": person, "by": do_by, "u": p.actor_id})
            ClientStore(self.db, self.settings)._audit(conn, tenant, p.actor_id, "publication.look_back.written", job_id, {"days": days, "version": last + 1}, brand=brand)
        return self.view(p, tenant, brand)


__all__ = ["DAYS", "NEXT", "LookBack", "capacity_of", "limits_of", "room", "starting_figures"]

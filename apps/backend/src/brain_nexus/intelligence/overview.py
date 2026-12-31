"""What was read, what is known and what is missing (Mission 48; PROPOSED ADR-0089): counted now, from the records themselves.

The share that is shown is a share of the pages that the approved sources themselves list. How much there is on the whole internet about a company is not known, so no figure
says it. A part of time without a page is named as such, not filled."""

from __future__ import annotations

import re
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Iterator
from datetime import date, time, timedelta
from itertools import accumulate, islice
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, row
from brain_nexus.core.contracts import format_utc
from brain_nexus.intelligence import rules as R
from brain_nexus.intelligence.jobs import pages_used
from brain_nexus.intelligence.profiles import CiProfileIn, Research, window
from brain_nexus.intelligence.sources import SEARCH_OFF

MEANING = "Shares of the pages that the approved sources list themselves. What stands elsewhere on the internet is not known and not counted."
STATES = ("found", "read", "outside", "skipped", "gone", "failed", "deleted")
IN_FORCE = "f.state='approved' AND f.stale_since IS NULL AND (f.good_until IS NULL OR f.good_until > now())"
FACT = ("f.fact_id, f.kind, f.statement, f.quote, f.subject, f.event_from, f.event_to, f.event_confidence, f.confidence, f.state, f.figures, f.synthetic, CAST(f.also_in AS text[]) AS also_in, d.url, d.title AS page_title,"
        " d.published_at, d.published_confidence, s.name AS source, s.category")
EVENTS = ("launch", "acquisition", "leadership", "funding")
MOST_COMPARED, MOST_PAIRS, MOST_LOOKS = 20_000, 100, 1_000_000  # statements that are compared, pairs that are shown, looks at a pair in one request
JOINED = " FROM ci_facts f JOIN ci_documents d USING (document_id) JOIN ci_sources s ON s.source_id=f.source_id"


def _iso(d: Any) -> str | None:
    return format_utc(d) if d else None


class Overview(Research):
    def _pr(self, conn: Connection) -> dict[str, Any]:
        if (pr := self.profile(conn)) is None:
            raise ClientError(404, "NO_PROFILE", "nobody wrote down yet what this company wants to know")
        return pr

    # ---- how far the reading is --------------------------------------------------------------------------------------------------------
    def coverage(self, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            pr = self._pr(conn)
            lo, hi = window(pr, self.clock())
            sources = []
            for r in conn.execute(text(
                    "SELECT s.source_id, s.name, s.host, s.kind, s.category, s.competitor, s.state, s.listed_all, s.robots, s.last_read_at, s.last_error, s.failures, s.open_again_at, s.max_pages,"
                    + "".join(f" count(d.*) FILTER (WHERE d.state='{x}') AS {x}," for x in STATES) +
                    " count(d.*) FILTER (WHERE d.state='read' AND d.published_at IS NULL) AS undated, count(d.*) FILTER (WHERE d.same_as IS NOT NULL) AS same,"
                    " min(d.published_at) FILTER (WHERE d.state='read') AS first_day, max(d.published_at) FILTER (WHERE d.state='read') AS last_day FROM ci_sources s LEFT JOIN ci_documents d"
                    " ON d.source_id=s.source_id WHERE s.state IN ('approved', 'paused') GROUP BY s.source_id ORDER BY s.name, s.source_id")).mappings():
                s = row(r)
                known = s["found"] + s["read"] + s["failed"]  # pages of the range that may be read; the others are named beside it
                s["read_share"] = round(s["read"] / known, 4) if known and s["listed_all"] else None  # no share while the list itself is not complete
                sources.append(s)
            state = {(r[0], r[1]): (r[2], r[3], r[4]) for r in conn.execute(text(
                "SELECT b.window_start, b.window_end, count(*) FILTER (WHERE b.state='done'), count(*) FILTER (WHERE b.state='failed'), count(*) FROM ci_batches b WHERE b.step='read' AND b.job_id ="
                " (SELECT job_id FROM ci_jobs WHERE kind='history' AND state <> 'cancelled' ORDER BY created_at DESC LIMIT 1) GROUP BY 1, 2"))}
            pages = [r[0] for r in conn.execute(text("SELECT published_at FROM ci_documents WHERE published_at IS NOT NULL AND state='read' ORDER BY published_at")).all()]
            facts = conn.execute(text(f"SELECT f.event_from, count(*) FROM ci_facts f WHERE {IN_FORCE} AND f.event_from IS NOT NULL GROUP BY 1 ORDER BY 1")).all()
            days, upto = [r[0] for r in facts], [0, *accumulate(r[1] for r in facts)]
            parts = []
            for a, z in R.windows(lo, hi, pr["part"]):
                done, failed, total = state.get((a, z), (0, 0, 0))
                n = bisect_left(pages, z) - bisect_left(pages, a)
                end = z.date() + timedelta(days=1 if z.time() != time.min else 0)  # the part that ends now holds today
                parts.append({"from": a.date().isoformat(), "to": (z - (z - a) / 10**9).date().isoformat(), "pages_read": n, "statements": upto[bisect_left(days, end)] - upto[bisect_left(days, a.date())],
                              "work": "not_started" if not total else "failed" if failed else "done" if done == total else "open",
                              "note": "no page with a day in this part of time was found" if total and done == total and not n else None})
            total = {x: sum(s[x] for s in sources) for x in (*STATES, "undated", "same")}
            last = conn.execute(text("SELECT max(finished_at) FROM ci_jobs WHERE state='done'")).scalar()
        listed = [s for s in sources if s["listed_all"]]
        known = sum(s["found"] + s["read"] + s["failed"] for s in listed)
        return {"range": {"from": lo.date().isoformat(), "to": hi.date().isoformat(), "part": pr["part"], "moves_along": pr["history_to"] is None}, "sources": sources, "parts": parts,
                "totals": total, "read_share": round(sum(s["read"] for s in listed) / known, 4) if known else None, "sources_not_listed": len(sources) - len(listed), "meaning": MEANING,
                "last_finished_at": _iso(last)}

    def status(self, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
        """One look: what is open, what waits for a person, what it used this month."""
        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            pr = self.profile(conn)
            facts = {r[0]: r[1] for r in conn.execute(text("SELECT state, count(*) FROM ci_facts GROUP BY 1"))}
            src = {r[0]: r[1] for r in conn.execute(text("SELECT state, count(*) FROM ci_sources GROUP BY 1"))}
            one = row(conn.execute(text(
                "SELECT (SELECT count(*) FROM ci_facts f WHERE f.state='approved' AND (f.stale_since IS NOT NULL OR f.good_until <= now())) AS out_of_date,"
                " (SELECT count(*) FROM ci_documents WHERE state='read') AS pages_read, (SELECT count(*) FROM ci_documents WHERE state='found') AS pages_open,"
                " (SELECT count(*) FROM ci_documents WHERE state='failed') AS pages_failed, (SELECT count(*) FROM ci_gaps WHERE state='open') AS questions_open,"
                " (SELECT count(*) FROM ci_jobs WHERE finished_at IS NULL) AS work_open, (SELECT count(*) FROM ci_sources WHERE state='approved' AND open_again_at > now()) AS sources_waiting,"
                " (SELECT max(collected_at) FROM ci_documents) AS last_read_at")).mappings().one())
            used = pages_used(conn, self.clock())
        s = pr["settings"] if pr else None
        return {**one, "about": s.description if s else None, "profile": pr is not None, "profile_status": pr["status"] if pr else None, "statements": facts, "sources": src, "next_look_at": _iso(pr["next_refresh_at"]) if pr else None,
                "last_look_at": _iso(pr["last_refresh_at"]) if pr else None, "pages_this_month": used, "pages_month": s.pages_month if s else None,
                "search": {"connected": False, "why": SEARCH_OFF[1]}, "way_out": self._way_out()}

    def _way_out(self) -> dict[str, Any]:
        """May the research worker reach websites here? Two administrators record it; this only reads the record."""
        from brain_nexus.core.clients import operator_tenant
        from brain_nexus.core.connector_records import refusal

        with self.db.scoped(operator_tenant()) as conn:
            no = refusal(conn, "company_research", "read")
        return {"open": no is None, "why": no[1] if no else None}

    # ---- what is known -------------------------------------------------------------------------------------------------------------------
    def timeline(self, p: Principal, tenant: str, brand: str, *, date_from: date | None = None, date_to: date | None = None, subject: str | None = None, kind: str | None = None,
                 limit: int = 300) -> dict[str, Any]:
        """Approved statements by the day of what happened. One whose day nobody knows stands apart; it is not put on the day the page was published."""
        self.reader(p, tenant, brand)
        par = {"a": date_from, "z": date_to, "s": subject, "k": kind, "n": limit}
        where = (f"{IN_FORCE} AND (CAST(:s AS text) IS NULL OR lower(f.subject)=lower(:s)) AND (CAST(:k AS text) IS NULL OR f.kind=:k)")
        with self.scope(tenant, brand) as conn:
            dated = [row(r) for r in conn.execute(text(f"SELECT {FACT}{JOINED} WHERE {where} AND f.event_from IS NOT NULL AND (CAST(:a AS date) IS NULL OR f.event_to >= :a) AND"
                                                       " (CAST(:z AS date) IS NULL OR f.event_from <= :z) ORDER BY f.event_from DESC, f.fact_id LIMIT :n"), par).mappings()]
            loose = [row(r) for r in conn.execute(text(f"SELECT {FACT}{JOINED} WHERE {where} AND f.event_from IS NULL ORDER BY d.published_at DESC NULLS LAST, f.fact_id LIMIT 100"), par).mappings()]
        return {"events": dated, "without_a_day": loose, "more": len(dated) == limit}

    def competitors(self, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            s = self._pr(conn)["settings"]
            out = []
            for name in s.competitors:
                par = {"n": name}
                facts = [row(r) for r in conn.execute(text(f"SELECT {FACT}{JOINED} WHERE {IN_FORCE} AND (lower(f.subject)=lower(:n) OR lower(s.competitor)=lower(:n)) ORDER BY f.event_from DESC"
                                                           " NULLS LAST, f.fact_id LIMIT 5"), par).mappings()]
                kinds = {r[0]: r[1] for r in conn.execute(text(f"SELECT f.kind, count(*){JOINED} WHERE {IN_FORCE} AND (lower(f.subject)=lower(:n) OR lower(s.competitor)=lower(:n)) GROUP BY 1"
                                                               " ORDER BY 1"), par)}
                src = [row(r) for r in conn.execute(text("SELECT source_id, name, host, state FROM ci_sources WHERE lower(competitor)=lower(:n) ORDER BY state, name"), par).mappings()]
                wait = conn.execute(text(f"SELECT count(*){JOINED} WHERE f.state='waiting' AND (lower(f.subject)=lower(:n) OR lower(s.competitor)=lower(:n))"), par).scalar_one()
                out.append({"name": name, "statements": sum(kinds.values()), "waiting": wait, "kinds": kinds, "latest": facts, "sources": src,
                            "note": None if any(x["state"] == "approved" for x in src) else "no approved source about this competitor is open"})
        return {"competitors": out}

    def contradictions(self, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
        """Two statements that give another figure for what looks like the same thing at the same time, or another day for the same kind of event of the same name.
        Fixed rules find the pair; which of them is right is for a person."""
        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            rows = [row(r) for r in conn.execute(text(f"SELECT {FACT}{JOINED} WHERE f.state IN ('waiting', 'approved') AND f.stale_since IS NULL AND f.subject IS NOT NULL ORDER BY"
                                                      " f.created_at DESC, f.fact_id LIMIT :n"), {"n": MOST_COMPARED + 1}).mappings()]
        left, looks = len(rows) > MOST_COMPARED, 0

        def differ() -> Iterator[dict[str, Any]]:
            nonlocal left, looks
            seen: set[tuple[str, str]] = set()
            for same in _alike(rows[:MOST_COMPARED]):
                for i, a in enumerate(same):
                    for b in same[i + 1:]:
                        looks += 1
                        if looks > MOST_LOOKS:
                            left = True
                            return
                        k = (a["fact_id"], b["fact_id"]) if a["fact_id"] < b["fact_id"] else (b["fact_id"], a["fact_id"])
                        if k not in seen and (why := _differs(a, b)):
                            seen.add(k)
                            yield {"why": why, "one": a, "other": b}

        pairs = list(islice(differ(), MOST_PAIRS))
        return {"pairs": pairs, "more": left or len(pairs) == MOST_PAIRS}

    def seasons(self, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
        """Months in which the same kind of thing happened in more than one year. A count of what was read, no forecast."""
        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            rows = conn.execute(text(f"SELECT f.kind, f.subject, f.event_from, f.event_to, f.fact_id FROM ci_facts f WHERE {IN_FORCE} AND f.event_confidence IN ('stated', 'derived') AND"
                                     " f.event_to - f.event_from <= 31")).all()
        months: dict[tuple[str, int], dict[str, Any]] = {}
        for kind, subject, a, _z, fid in rows:
            m = months.setdefault((kind, a.month), {"kind": kind, "month": a.month, "years": set(), "statements": 0, "subjects": set(), "fact_ids": []})
            m["years"].add(a.year)
            m["statements"] += 1
            m["fact_ids"].append(str(fid))
            if subject:
                m["subjects"].add(subject)
        out = [{**m, "years": sorted(m["years"]), "subjects": sorted(m["subjects"])[:20], "fact_ids": m["fact_ids"][:50]} for m in months.values() if len(m["years"]) >= 2]
        out.sort(key=lambda m: (-len(m["years"]), m["month"], m["kind"]))
        return {"repeats": out, "years_seen": sorted({r[2].year for r in rows}), "meaning": "How often something was read for the same month of different years. It is no forecast."}

    def topics(self, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
        """How often approved statements name each subject of the profile, by the year of what happened. A count of what was read, no trend and no forecast."""
        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            s: CiProfileIn = self._pr(conn)["settings"]
            got: dict[str, dict[int | None, int]] = {x: {} for x in s.topics}
            for name, year, n in conn.execute(text("SELECT x, CAST(extract(year FROM f.event_from) AS int), count(*) FROM ci_facts f, unnest(f.topics) x WHERE"
                                                   f" {IN_FORCE} AND x = ANY(CAST(:n AS text[])) GROUP BY 1, 2"), {"n": s.topics}).all():
                got[name][year] = n
        return {"topics": [{"topic": x, "statements": sum(c.values()), "without_a_day": c.get(None, 0),
                            "years": [{"year": y, "statements": n} for y, n in sorted((y, n) for y, n in c.items() if y is not None)]} for x, c in got.items()],
                "meaning": "How many approved statements name a subject. It says how much was read, not how much the subject matters."}

    def missing(self, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
        """What the profile asks for and nothing approved answers yet."""
        cov = self.coverage(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            s: CiProfileIn = self._pr(conn)["settings"]
            rows = conn.execute(text(f"SELECT lower(f.statement), lower(coalesce(f.subject, '')), f.topics{JOINED} WHERE {IN_FORCE} LIMIT 20000")).all()
            cats = {r[0] for r in conn.execute(text("SELECT DISTINCT category FROM ci_sources WHERE state='approved'"))}
            open_q = conn.execute(text("SELECT count(*) FROM ci_gaps WHERE state='open'")).scalar_one()

        def quiet(xs: list[str]) -> list[str]:
            return [x for x in xs if not any(re.search(rf"(?<!\w){re.escape(x.lower())}(?!\w)", st) or x.lower() == su or x in (tp or ()) for st, su, tp in rows)]

        return {"topics": quiet(s.topics), "competitors": quiet(s.competitors), "products": quiet(s.products), "people": quiet(s.people), "regulators": quiet(s.regulators),
                "categories_without_source": [x for x in s.categories if x not in cats], "parts_without_page": [x for x in cov["parts"] if x["note"]],
                "parts_not_read": [x for x in cov["parts"] if x["work"] in ("not_started", "open", "failed")], "pages_without_a_day": cov["totals"]["undated"], "questions_open": open_q}


def _same_time(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return bool(a["event_from"] and b["event_from"] and str(a["event_from"]) <= str(b["event_to"]) and str(b["event_from"]) <= str(a["event_to"]))


def _plain(statement: str) -> set[str]:
    """The words of a statement without its days and numbers."""
    return {w for w in R.words(statement) if not any(c.isdigit() for c in w) and w not in R._MONTHS}


def _alike(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Groups in which two statements can differ at all, so that a long history is not compared each with each. Every pair that ``_differs`` finds stands together in one of them:
    the same figure of the same year shares a unit and a word; the same event shares at least nine of ten words, so one of its rarest ones."""
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    plain = {r["fact_id"]: _plain(r["statement"]) for r in rows if r["kind"] in EVENTS and r["event_from"]}
    often = Counter(w for ws in plain.values() for w in ws)
    for r in rows:
        who = (r["subject"].lower(), r["kind"])
        if r["event_from"]:
            years = range(int(str(r["event_from"])[:4]), int(str(r["event_to"])[:4]) + 1)
            for k in {(*who, x["unit"], w, y) for x in r["figures"] for w in x["about"].split() for y in years}:
                groups[k].append(r)
        if ws := plain.get(r["fact_id"]):
            for w in sorted(ws, key=lambda w: (often[w], w))[: len(ws) // 10 + 1]:
                groups[(*who, w)].append(r)
    return [g for g in groups.values() if len(g) > 1]


def _differs(a: dict[str, Any], b: dict[str, Any]) -> str | None:
    if _same_time(a, b):
        for x in a["figures"]:
            for y in b["figures"]:
                wx, wy = set(x["about"].split()), set(y["about"].split())
                if x["unit"] == y["unit"] and wx and len(wx & wy) >= max(1, min(len(wx), len(wy)) // 2 + 1) and abs(x["value"] - y["value"]) > 0.01 * max(abs(x["value"]), abs(y["value"])):
                    return f"another figure for \"{' '.join(sorted(wx & wy))}\": {x['text']} and {y['text']}"
        return None
    if a["kind"] in EVENTS and a["event_from"] and b["event_from"]:
        # the same words but for the days and numbers: one event with two days
        wa, wb = _plain(a["statement"]), _plain(b["statement"])
        if len(wa & wb) >= 0.9 * max(len(wa), len(wb), 1):
            return f"another day for the same event: {a['event_from']} and {b['event_from']}"
    return None


__all__ = ["MEANING", "Overview"]

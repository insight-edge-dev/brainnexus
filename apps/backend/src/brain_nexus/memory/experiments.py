"""Which of two versions works better: a planned comparison with published pieces (Mission 45, blocker RL07; PROPOSED).

A version may only be put forward after a real comparison, and nobody can type one in:

* The **plan** comes first and never changes: one thing that differs, both versions, one figure, the same number of days after
  each publication, the number of pieces, one account and one format. Another person approves it.
* The **groups** are drawn by the system, two by two in a random order, so both versions run at the same time and nobody picks
  which piece gets which. A piece joins before it is published, and only once.
* The **result** is worked out each time from the platform's own stored figures. No field accepts a number. Nothing is said
  before every planned piece has its full days: looking early and stopping at a good moment would make chance look like success.
* **Not at the cost of the rest**: views, time watched and new subscribers are read for the same pieces and days. When the better
  version is clearly worse in one of them, it is not put forward.
* **Putting forward** needs figures of really published pieces and a difference larger than chance. It creates a learning
  proposal; there the usual way applies: evaluation, approval by a second person, activation, and the way back.

Practice publications run through the same steps, are always marked, and can never be put forward.
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import date, datetime, time, timedelta, timezone
from statistics import NormalDist, fmean, variance
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, is_platform_admin, require_whole_brand, row
from brain_nexus.core.separation import is_same_person
from brain_nexus.core.taxonomy import audit_event, uuid_or_422
from brain_nexus.memory.learning_center import APPROVER_ROLES, PROPOSER_ROLES

VARIABLES = {"title": "Title", "opening": "First seconds or first line", "picture": "Cover picture", "ending": "Ending and call to action",
             "length": "Length", "words": "Choice of words", "time": "Time of publication"}
METRICS = {"views": "Views", "estimated_minutes_watched": "Minutes watched", "average_view_duration_seconds": "Average time watched, seconds",
           "likes": "Likes", "comments": "Comments", "shares": "Shares", "subscribers_gained": "New subscribers",
           "clicks": "Clicks on the link of the piece", "conversions": "Orders, sign-ups and other results of the link"}
EVENTS = {"clicks": "click", "conversions": "conversion"}  # counted by the page the piece links to, not by the platform
# Only what the page itself reported (nobody types in a result), without what was taken back. A piece whose measured link was not
# approved on its first day has no figure: nothing counted before is not nought.
_COUNTED = text(
    "SELECT CASE WHEN EXISTS (SELECT 1 FROM registry_entries r JOIN registry_reviews v ON v.entry_id = r.entry_id AND v.decision = 'APPROVED' WHERE"
    " r.tenant_id = :t AND r.brand_id = :b AND r.registry = 'journey' AND r.action = 'RECORD' AND r.value ->> 'job_id' = CAST(:j AS text) AND v.created_at < :f1) THEN"
    " (SELECT count(*) FROM counted_visits e WHERE e.tenant_id = :t AND e.brand_id = :b AND e.job_id = CAST(CAST(:j AS text) AS uuid) AND e.kind = :k AND"
    " e.recorded_via = 'callback' AND e.synthetic = :syn AND e.occurred_at >= :f AND e.occurred_at < :l1 AND NOT EXISTS (SELECT 1 FROM counted_visits x"
    " WHERE x.takes_back = e.event_id)) END")
GUARDS = ("views", "average_view_duration_seconds", "subscribers_gained")  # must not suffer from the better version
FEWEST = 10  # pieces per version; a smaller comparison is not offered
CERTAINTY = 0.95
MAY_JOIN = ("PENDING", "HELD", "FAILED_RETRYABLE")
FIXED = "The plan of a comparison never changes. Stop it and write a new one."


def draw(n: int) -> list[str]:
    """``2n`` places: both versions once in every pair, in a random order."""
    out: list[str] = []
    for _ in range(n):
        out += ["A", "B"] if secrets.randbits(1) else ["B", "A"]
    return out


def interval(a: list[float], b: list[float]) -> tuple[float, float, float] | None:
    """Mean difference B - A with its 95 % interval (Welch); ``None`` when the figures do not vary at all."""
    va, vb = variance(a) / len(a), variance(b) / len(b)
    if va + vb == 0:
        return None
    df = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1))
    z = NormalDist().inv_cdf(0.5 + CERTAINTY / 2)
    t = z + (z ** 3 + z) / (4 * df) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * df ** 2)  # Student's quantile, series in 1/df
    d, half = fmean(b) - fmean(a), t * (va + vb) ** 0.5
    return d, d - half, d + half


def suffers(plan: dict[str, Any], pieces: list[dict[str, Any]], better: str) -> list[str]:
    """The figures in which the better version is worse by more than chance, as far as the platform reported them for enough pieces."""
    out = []
    for m in GUARDS:
        got = {k: [p["others"][m] for p in pieces if p["arm"] == k and p.get("others", {}).get(m) is not None] for k in ("A", "B")}
        if m == plan["metric"] or min(map(len, got.values())) < plan["pieces_per_version"]:
            continue
        span = interval(got["A"], got["B"])
        if span and (span[2] < 0 if better == "B" else span[1] > 0):
            out.append(m)
    return out


def outcome(plan: dict[str, Any], pieces: list[dict[str, Any]]) -> dict[str, Any]:
    """What the figures say. ``pieces``: one entry per joined piece with ``arm``, ``value`` (None: not there yet), ``practice``."""
    n = plan["pieces_per_version"]
    got = {k: [p["value"] for p in pieces if p["arm"] == k and p["value"] is not None] for k in ("A", "B")}
    practice = any(p["practice"] for p in pieces)
    out: dict[str, Any] = {"measured_a": len(got["A"]), "measured_b": len(got["B"]), "needed": n, "practice": practice, "mean_a": None, "mean_b": None,
                           "difference": None, "low": None, "high": None, "better": None, "worse_in": [], "may_be_put_forward": False}
    if min(map(len, got.values())) < n:
        return {**out, "state": "collecting", "text": f"{len(got['A'])} and {len(got['B'])} of {n} pieces have their full {plan['window_days']} days. Nothing is"
                                                      " said before all have."}
    span = interval(got["A"], got["B"])
    out.update(mean_a=round(fmean(got["A"]), 4), mean_b=round(fmean(got["B"]), 4), difference=round(fmean(got["B"]) - fmean(got["A"]), 4))
    if span is None or span[1] <= 0 <= span[2]:
        return {**out, "state": "no_difference", "low": span and round(span[1], 4), "high": span and round(span[2], 4),
                "text": "The difference is not larger than chance. Neither version can be put forward."}
    better = "B" if span[0] > 0 else "A"
    if lost := suffers(plan, pieces, better):
        return {**out, "state": "difference", "low": round(span[1], 4), "high": round(span[2], 4), "better": better, "worse_in": lost,
                "text": f"Version {better} did better on this figure, but clearly worse in: {', '.join(METRICS[m] for m in lost)}. It cannot be put forward."}
    return {**out, "state": "difference", "low": round(span[1], 4), "high": round(span[2], 4), "better": better, "may_be_put_forward": not practice,
            "text": f"Version {better} did better on this figure, for this account and format, in this time." + (
                " These are practice publications: it cannot be put forward." if practice else " It says nothing about why, or about other accounts.")}


class Experiments:
    def __init__(self, center: Any, clock: Any = None, brain: Any = None):
        self.center, self.db, self.settings, self.brain = center, center.db, center.settings, brain
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    # ---- who ---------------------------------------------------------------------------------------------------------------------------
    def _scope(self, p: Principal, tenant_id: str | None, brand_id: str, *, write: bool = False, approve: bool = False) -> tuple[str, str]:
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "the Learning Center is internal")
        tenant, brand = self.center._scope(p, "brand", tenant_id, brand_id)
        if (write or approve) and not p.human:
            raise ClientError(403, "FORBIDDEN", "a person is needed")
        if approve and not (p.roles & APPROVER_ROLES or is_platform_admin(p)):
            raise ClientError(403, "APPROVER_REQUIRED", "role 'tenant_admin' or 'sandbox_approver' required")
        if write and not p.roles & PROPOSER_ROLES:
            raise ClientError(403, "FORBIDDEN", "an internal proposer role is required")
        if write or approve:
            require_whole_brand(p)
        return tenant, brand

    def _load(self, conn: Any, experiment_id: str) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        e = uuid_or_422(experiment_id, "experiment_id")
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('experiment:' || :e))"), {"e": e})
        r = conn.execute(text("SELECT * FROM brand_experiments WHERE experiment_id = CAST(:e AS uuid)"), {"e": e}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "comparison not found")
        ev = {x["kind"]: row(x) for x in conn.execute(text("SELECT kind, note, detail, actor_id, created_at FROM brand_experiment_events WHERE experiment_id ="
                                                          " CAST(:e AS uuid)"), {"e": e}).mappings()}
        return row(r), ev

    def _event(self, conn: Any, p: Principal, plan: dict[str, Any], kind: str, note: str, detail: dict[str, Any] | None = None) -> None:
        conn.execute(text("INSERT INTO brand_experiment_events (event_id, experiment_id, tenant_id, brand_id, kind, note, detail, actor_id) VALUES (:i, :e, :t,"
                          " :b, :k, :n, CAST(:d AS jsonb), :a)"), {"i": uuid.uuid4(), "e": plan["experiment_id"], "t": plan["tenant_id"], "b": plan["brand_id"],
                                                                   "k": kind, "n": note.strip(), "d": json.dumps(detail or {}), "a": p.actor_id})
        self._audit(conn, p, plan, kind, detail)

    def _audit(self, conn: Any, p: Principal, plan: dict[str, Any], what: str, detail: dict[str, Any] | None = None) -> None:
        audit_event(conn, self.settings, tenant=plan["tenant_id"], brand=plan["brand_id"], actor=p.actor_id, event_type=f"experiment.{what}",
                    ref=str(plan["experiment_id"]), detail={"experiment_id": str(plan["experiment_id"]), **(detail or {})})

    # ---- what it says -----------------------------------------------------------------------------------------------------------------
    def _pieces(self, conn: Any, plan: dict[str, Any]) -> list[dict[str, Any]]:
        """Every joined piece with the figure of exactly the planned days after its publication, from the platform's own report."""
        rows = conn.execute(text(
            "SELECT p.place, p.arm, p.job_id, p.attached_at, j.state, j.synthetic, j.platform_ref, j.content ->> 'title' AS title, (SELECT min(e.created_at)"
            " FROM publication_job_events e WHERE e.job_id = j.job_id AND e.state = 'PUBLISHED') AS published_at FROM brand_experiment_pieces p JOIN"
            " publication_jobs j ON j.job_id = p.job_id WHERE p.experiment_id = CAST(:e AS uuid) ORDER BY p.place"), {"e": plan["experiment_id"]}).mappings().all()
        out = []
        for r in rows:
            at: datetime | None = r["published_at"]
            first: date | None = at.astimezone(timezone.utc).date() if at and r["state"] == "PUBLISHED" and at >= r["attached_at"] else None
            last = first + timedelta(days=plan["window_days"] - 1) if first else None
            value, others, left = None, {}, None
            if first and last and last < self.clock().date():
                seen = conn.execute(text(
                    "SELECT s.metrics FROM youtube_analytics_snapshots s JOIN youtube_connections c ON c.connection_id = s.connection_id WHERE s.video_id ="
                    " :v AND c.account_id = :a AND s.level = 'video' AND s.source = 'analytics_api' AND s.synthetic = :syn AND s.period_start = :f AND"
                    " s.period_end = :l ORDER BY s.revision DESC LIMIT 1"), {"v": r["platform_ref"], "a": plan["account_id"], "syn": r["synthetic"],
                                                                              "f": first, "l": last}).scalar() or {}
                value = seen.get(plan["metric"])
                others = {m: float(seen[m]) for m in GUARDS if seen.get(m) is not None}
                left = seen.get("subscribers_lost")
            if first and last and last < self.clock().date() and plan["metric"] in EVENTS:
                f = datetime.combine(first, time.min, timezone.utc)
                value = conn.execute(_COUNTED, {"t": plan["tenant_id"], "b": plan["brand_id"], "j": str(r["job_id"]), "k": EVENTS[plan["metric"]], "syn": r["synthetic"],
                                                "f": f, "f1": f + timedelta(days=1), "l1": f + timedelta(days=plan["window_days"])}).scalar()
            out.append({"place": r["place"], "arm": r["arm"], "job_id": str(r["job_id"]), "title": r["title"], "state": r["state"], "practice": r["synthetic"],
                        "published_on": first and first.isoformat(), "counts_through": last and last.isoformat(), "value": None if value is None else float(value), "others": others,
                        "left": None if left is None else float(left)})
        return out

    def _action_test(self, plan: dict[str, Any], pieces: list[dict[str, Any]]) -> dict[str, Any] | None:
        """Two calls to action compared by results on the client's own page: the experimentation role looks at people who left
        too (A39, C128, W18), in the step engine with its tools and limits. ``None``: another kind of comparison."""
        from brain_nexus.agents.central_brain.skills_m45_action_test import METRIC, VARIABLE
        from brain_nexus.media.render.capability_runtime import run_media_capability

        if (plan["variable"], plan["metric"]) != (VARIABLE, METRIC):
            return None
        run = run_media_capability(
            registry=self.brain.registry, gateway=self.brain.gateway, tenant_id=plan["tenant_id"], brand_id=plan["brand_id"],
            correlation_id=str(plan["experiment_id"]), role_id="A39", capability_id="C128", workflow_id="W18", inputs={
                "experiment_id": str(plan["experiment_id"]), "variable": plan["variable"], "metric": plan["metric"], "window_days": plan["window_days"],
                "pieces_per_version": plan["pieces_per_version"], "pieces": [
                    {"place": p["place"], "arm": p["arm"], "counted_days": plan["window_days"], "results": p["value"], "left": p["left"],
                     "practice": p["practice"]} for p in pieces]}) if self.brain else {"status": "NOT_RUN"}
        if run["status"] != "COMPLETED":
            return {"state": "NOT_CHECKED", "text": "The check of the call to action did not run, so nothing is put forward.", "may_be_put_forward": False}
        return {k: run["output"][k] for k in ("state", "text", "may_be_put_forward")}

    def _present(self, conn: Any, plan: dict[str, Any], ev: dict[str, dict[str, Any]]) -> dict[str, Any]:
        pieces = self._pieces(conn, plan)
        said, action = outcome(plan, pieces), self._action_test(plan, pieces)
        if action is not None and not action["may_be_put_forward"]:
            said = {**said, "may_be_put_forward": False}
        state = "put_forward" if "promoted" in ev else "stopped" if "stopped" in ev else "waiting_for_approval" if "approved" not in ev else said["state"]
        running = "approved" in ev and not {"stopped", "promoted"} & set(ev) and len(pieces) < len(plan["arms"])
        return {**{k: plan[k] for k in ("tenant_id", "brand_id", "account_id", "format", "question", "variable", "version_a", "version_b", "metric",
                                        "window_days", "pieces_per_version", "created_by", "created_at")},
                "experiment_id": str(plan["experiment_id"]), "variable_label": VARIABLES.get(plan["variable"], plan["variable"]),
                "metric_label": METRICS.get(plan["metric"], plan["metric"]), "state": state, "next_version": plan["arms"][len(pieces)] if running else None,
                "pieces": pieces, "action_test": action, "result": {**said, "may_be_put_forward": said["may_be_put_forward"] and state == "difference"},
                "events": [{"kind": k, "note": v["note"], "by": v["actor_id"], "at": v["created_at"]} for k, v in ev.items()],
                "proposal_id": (ev.get("promoted") or {}).get("detail", {}).get("proposal_id")}

    def view(self, p: Principal, brand_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        tenant, brand = self._scope(p, tenant_id, brand_id)
        with self.db.scoped(tenant, brand) as conn:
            ids = conn.execute(text("SELECT experiment_id FROM brand_experiments WHERE tenant_id = :t AND brand_id = :b ORDER BY created_at DESC LIMIT 50"),
                               {"t": tenant, "b": brand}).scalars().all()
            items = [self._present(conn, *self._load(conn, str(i))) for i in ids]
            free = [{"job_id": str(r["job_id"]), "account_id": r["account_id"], "format": r["format"], "title": r["title"], "practice": r["synthetic"]}
                    for r in conn.execute(text(
                        "SELECT j.job_id, j.account_id, j.format, j.content ->> 'title' AS title, j.synthetic FROM publication_jobs j WHERE j.tenant_id = :t AND"
                        " j.brand_id = :b AND j.platform = 'youtube' AND j.platform_ref IS NULL AND j.state = ANY(:s) AND NOT EXISTS (SELECT 1 FROM"
                        " brand_experiment_pieces x WHERE x.job_id = j.job_id) ORDER BY j.created_at DESC LIMIT 100"),
                        {"t": tenant, "b": brand, "s": list(MAY_JOIN)}).mappings()]
            accounts = [{"account_id": r[0], "name": r[1]} for r in conn.execute(text(
                "SELECT account_id, coalesce(display_name, handle) FROM social_accounts WHERE tenant_id = :t AND brand_id = :b AND platform = 'youtube' ORDER BY 2"),
                {"t": tenant, "b": brand})]
        return {"tenant_id": tenant, "brand_id": brand, "items": items, "can_join": free, "accounts": accounts,
                "variables": [{"key": k, "label": v} for k, v in VARIABLES.items()], "metrics": [{"key": k, "label": v} for k, v in METRICS.items()],
                "fewest_pieces": FEWEST}

    def _after(self, tenant: str, brand: str, experiment_id: str) -> dict[str, Any]:
        with self.db.scoped(tenant, brand) as conn:
            return self._present(conn, *self._load(conn, experiment_id))

    # ---- what a person does -----------------------------------------------------------------------------------------------------------
    def create(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        from brain_nexus.agents.central_brain.brand_voice import screen

        tenant, brand = self._scope(p, body.get("tenant_id"), body["brand_id"], write=True)
        if body["variable"] not in VARIABLES or body["metric"] not in METRICS:
            raise ClientError(422, "VALIDATION_FAILED", "unknown thing to compare or unknown figure")
        if body["pieces_per_version"] < FEWEST:
            raise ClientError(422, "TOO_FEW_PIECES", f"With fewer than {FEWEST} pieces per version chance decides. Plan at least {FEWEST}.")
        said = {k: " ".join(str(body[k]).split()) for k in ("question", "version_a", "version_b")}
        if said["version_a"].lower() == said["version_b"].lower():
            raise ClientError(422, "SAME_VERSION", "both versions say the same")
        for k in ("version_a", "version_b"):
            kept, no = screen("proposal", said[k])
            if no or not kept:
                raise ClientError(422, "NOT_LEARNABLE", (no[0]["why"] if no else "the sentence is too short") + "; describe only how a piece is made")
        eid = str(uuid.uuid4())
        with self.db.scoped(tenant, brand) as conn:
            if conn.execute(text("SELECT 1 FROM social_accounts WHERE account_id = :a AND tenant_id = :t AND brand_id = :b AND platform = 'youtube'"),
                            {"a": body["account_id"], "t": tenant, "b": brand}).first() is None:
                raise ClientError(404, "NOT_FOUND", "this brand has no such YouTube account")
            conn.execute(text(
                "INSERT INTO brand_experiments (experiment_id, tenant_id, brand_id, account_id, format, question, variable, version_a, version_b, metric,"
                " window_days, pieces_per_version, arms, created_by) VALUES (:e, :t, :b, :ac, :f, :q, :v, :va, :vb, :m, :w, :n, :o, :a)"),
                {"e": eid, "t": tenant, "b": brand, "ac": body["account_id"], "f": body["format"], "q": said["question"], "v": body["variable"],
                 "va": said["version_a"], "vb": said["version_b"], "m": body["metric"], "w": body["window_days"], "n": body["pieces_per_version"],
                 "o": draw(body["pieces_per_version"]), "a": p.actor_id})
            self._audit(conn, p, {"experiment_id": eid, "tenant_id": tenant, "brand_id": brand}, "planned", {"metric": body["metric"]})
        return self._after(tenant, brand, eid)

    def approve(self, p: Principal, experiment_id: str, body: dict[str, Any]) -> dict[str, Any]:
        tenant, brand = self._scope(p, body.get("tenant_id"), body["brand_id"], approve=True)
        with self.db.scoped(tenant, brand) as conn:
            plan, ev = self._load(conn, experiment_id)
            if ev:
                raise ClientError(409, "INVALID_STATE", FIXED)
            if is_same_person(conn, tenant, p, plan["created_by"]):
                raise ClientError(403, "SECOND_PERSON_REQUIRED", "Another person has to approve the plan.")
            self._event(conn, p, plan, "approved", body["note"])
        return self._after(tenant, brand, experiment_id)

    def stop(self, p: Principal, experiment_id: str, body: dict[str, Any]) -> dict[str, Any]:
        tenant, brand = self._scope(p, body.get("tenant_id"), body["brand_id"], write=True)
        with self.db.scoped(tenant, brand) as conn:
            plan, ev = self._load(conn, experiment_id)
            if {"stopped", "promoted"} & set(ev):
                raise ClientError(409, "INVALID_STATE", "this comparison has ended")
            self._event(conn, p, plan, "stopped", body["note"])
        return self._after(tenant, brand, experiment_id)

    def join(self, p: Principal, experiment_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """A prepared publication takes the next place; its version was drawn when the plan was written."""
        tenant, brand = self._scope(p, body.get("tenant_id"), body["brand_id"], write=True)
        job = uuid_or_422(body["job_id"], "job_id")
        try:
            with self.db.scoped(tenant, brand) as conn:
                plan, ev = self._load(conn, experiment_id)
                if "approved" not in ev:
                    raise ClientError(409, "NOT_APPROVED", "Another person approves the plan first.")
                if {"stopped", "promoted"} & set(ev):
                    raise ClientError(409, "INVALID_STATE", "this comparison has ended")
                place = 1 + conn.execute(text("SELECT count(*) FROM brand_experiment_pieces WHERE experiment_id = CAST(:e AS uuid)"),
                                         {"e": plan["experiment_id"]}).scalar_one()
                if place > len(plan["arms"]):
                    raise ClientError(409, "ALL_PLACES_TAKEN", "all planned pieces have joined")
                j = conn.execute(text("SELECT account_id, format, state, platform_ref FROM publication_jobs WHERE job_id = CAST(:j AS uuid) FOR UPDATE"),
                                 {"j": job}).mappings().first()
                if j is None:
                    raise ClientError(404, "NOT_FOUND", "publication not found in this brand")
                if (j["account_id"], j["format"]) != (plan["account_id"], plan["format"]):
                    raise ClientError(409, "NOT_COMPARABLE", "The piece belongs to another account or format, so the two versions would not be comparable.")
                if j["platform_ref"] or j["state"] not in MAY_JOIN:
                    raise ClientError(409, "ALREADY_PUBLISHED", "Only a piece that is not published yet can join; otherwise good results could be picked afterwards.")
                conn.execute(text("INSERT INTO brand_experiment_pieces (experiment_id, place, arm, tenant_id, brand_id, job_id, attached_by) VALUES (:e, :p, :r, :t,"
                                  " :b, CAST(:j AS uuid), :a)"), {"e": plan["experiment_id"], "p": place, "r": plan["arms"][place - 1], "t": tenant, "b": brand,
                                                                  "j": job, "a": p.actor_id})
                self._audit(conn, p, plan, "piece_joined", {"job_id": job, "place": place, "version": plan["arms"][place - 1]})
        except IntegrityError as e:
            if "job_id" in str(e.orig):
                raise ClientError(409, "ALREADY_IN_A_COMPARISON", "this piece already belongs to a comparison") from None
            raise
        return self._after(tenant, brand, experiment_id)

    def promote(self, p: Principal, experiment_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Puts the better version forward as a learning proposal. Refused unless the figures carry it, whoever asks."""
        from brain_nexus.memory.feedback_learning import guidance_of
        from brain_nexus.memory.active_learning import MAX_GUIDANCE

        tenant, brand = self._scope(p, body.get("tenant_id"), body["brand_id"], write=True)
        with self.db.scoped(tenant, brand) as conn:
            plan, ev = self._load(conn, experiment_id)
            now = self._present(conn, plan, ev)
            r = now["result"]
            if not r["may_be_put_forward"]:
                code = "ALREADY_PUT_FORWARD" if "promoted" in ev else "PRACTICE_ONLY" if r["practice"] and r["state"] == "difference" else "NOT_PROVEN"
                raise ClientError(409, code, {"stopped": "This comparison was stopped before it ended.", "waiting_for_approval": "The plan is not approved yet."}
                                  .get(now["state"], (now["action_test"] or r)["text"]))
            target = f"experiment:{plan['variable']}"
            have, base = guidance_of(conn, tenant, brand, target)
        if len(have) >= MAX_GUIDANCE:
            raise ClientError(409, "TOO_MUCH_GUIDANCE", f"{MAX_GUIDANCE} sentences of guidance are active for this part; roll one version back first")
        wording = plan["version_a" if r["better"] == "A" else "version_b"]
        source = {"kind": "experiment", "experiment_id": str(plan["experiment_id"]), "metric": plan["metric"], "window_days": plan["window_days"],
                  "pieces": 2 * plan["pieces_per_version"], "difference": r["difference"], "low": r["low"], "high": r["high"], "adds": wording, "builds_on": base,
                  "evidence_synthetic_only": False}
        out, _ = self.center._create(p, {
            "scope_level": "brand", "tenant_id": tenant, "brand_id": brand, "kind": "strategy", "target_key": target,
            "payload": {"topic_mix": {"other": 1.0}, "brief_guidance": [*[h for h in have if h.lower() != wording.lower()], wording]},
            "rationale": f"{plan['question']} {r['text']} {METRICS[plan['metric']]}: {r['mean_a']} (A) and {r['mean_b']} (B), difference {r['difference']},"
                         f" 95 % interval {r['low']} to {r['high']}."}, source)
        with self.db.scoped(tenant, brand) as conn:
            plan, ev = self._load(conn, experiment_id)
            if "promoted" not in ev:
                self._event(conn, p, plan, "promoted", body["note"], {"proposal_id": out["proposal_id"]})
        return self._after(tenant, brand, experiment_id)


__all__ = ["Experiments", "FEWEST", "METRICS", "VARIABLES", "draw", "interval", "outcome"]

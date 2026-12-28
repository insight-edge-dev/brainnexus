"""Mission 43 (RC4 T18; operator OP-15; sandbox, pre-T00): shadow comparison, canary and drift alarms for learning.

Offline and deterministic, with no model and no provider call:

* **Shadow comparison** scores the live baseline and a candidate version on the same cases side by side and stores both
  results. Cases come from the synthetic benchmark or from the brand's own recorded knowledge references (an item a
  step cited is worth more than one it was only given). Nothing is served from the candidate.
* **Canary**: for an APPROVED retrieval weighting, an independent human may start a bounded share (1-50 %) of the
  brand's retrievals on the candidate. The share is a stable hash of the query, every result names the arm in
  ``weights_source``, and the canary ends as PASSED, FAILED or STOPPED. A regression ends it at once. A canary never
  activates a version: a human still activates it in the Learning Center.
* **Drift detection** compares a recent window of recorded values with the window before it and stores an alert record.
  An alert changes nothing by itself; a window with too little data is reported as insufficient, never as "no drift".
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, require_whole_brand, row
from brain_nexus.core.separation import SELF_APPROVAL, is_same_person
from brain_nexus.core.taxonomy import uuid_or_422
from brain_nexus.memory import learning_center as LC
from brain_nexus.memory.category_knowledge import LEVELS, check_weights, score

VERSION = "m43-learning-guard-v1"
EPS = 1e-9
GOLD = {"cited": 3, "provided": 1, "context": 0}  # recorded references: what the steps did with the item
MAX_RECORDED_CASES = 200
PSI_WARNING, PSI_CRITICAL = 0.10, 0.25  # population stability index, the customary bands
SHIFT_WARNING, SHIFT_CRITICAL = 0.5, 1.0  # difference of means in reference standard deviations
MIN_DRIFT_SAMPLES = 20
LABEL = "sandbox learning guard: records and alerts only, never an automatic promotion"


# ---- pure ------------------------------------------------------------------------------------------------------------
def rank_quality(candidates: Sequence[Mapping[str, Any]], weights: dict[str, float], k: int = 3) -> float:
    """nDCG@k of one case under ``weights`` (1.0 = ideal order)."""
    order = {lv: i for i, lv in enumerate(LEVELS)}
    ranked = sorted(candidates, key=lambda c: (-score(c["level"], c["relevance"], c["freshness"], weights),
                                               order[c["level"]], c["id"]))
    gain = lambda gs: sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(gs[:k]))  # noqa: E731
    ideal = gain(sorted((c["gold"] for c in ranked), reverse=True))
    return round(gain([c["gold"] for c in ranked]) / ideal, 6) if ideal else 0.0


def template_quality(template: str) -> float:
    """A deterministic rubric for a prompt template: the share of brief fields it names and a workable length."""
    import string

    fields = {f for _, f, _, _ in string.Formatter().parse(template) if f}
    named = len(fields & LC.TEMPLATE_FIELDS) / len(LC.TEMPLATE_FIELDS)
    return round(0.8 * named + 0.2 * (1.0 if 40 <= len(template) <= 2000 else 0.0), 6)


def compare(baseline: Sequence[float], candidate: Sequence[float], *, max_regression: float = 0.0,
            min_cases: int = 1) -> dict[str, Any]:
    n = min(len(baseline), len(candidate))
    if n < min_cases:
        return {"verdict": "insufficient_data", "cases": n, "required": min_cases, "delta": None}
    d = [round(c - b, 6) for b, c in zip(baseline, candidate, strict=True)]
    delta = round(sum(d) / n, 6)
    return {"verdict": "regression" if delta < -max_regression - EPS else "no_regression", "cases": n, "delta": delta,
            "better": sum(1 for x in d if x > EPS), "worse": sum(1 for x in d if x < -EPS),
            "equal": sum(1 for x in d if abs(x) <= EPS), "worst_case_delta": min(d)}


def unit_hash(canary_id: str, unit: str) -> str:
    return hashlib.sha256(f"{canary_id}:{unit}".encode("utf-8")).hexdigest()


def arm_of(canary_id: str, unit: str, percent: int) -> str:
    """Stable: the same unit always meets the same arm of a canary."""
    return "canary" if int(unit_hash(canary_id, unit)[:8], 16) % 100 < percent else "baseline"


def canary_verdict(samples: Mapping[str, Sequence[float]], min_samples: int, max_regression: float) -> dict[str, Any]:
    base, cand = list(samples.get("baseline") or []), list(samples.get("canary") or [])
    out: dict[str, Any] = {"baseline_samples": len(base), "canary_samples": len(cand), "min_samples": min_samples,
                           "max_regression": max_regression}
    if min(len(base), len(cand)) < min_samples:
        return {**out, "verdict": "insufficient_data", "delta": None}
    delta = round(statistics.fmean(cand) - statistics.fmean(base), 6)
    return {**out, "delta": delta, "verdict": "regression" if delta < -max_regression - EPS else "no_regression"}


def psi(reference: Mapping[str, int], current: Mapping[str, int]) -> float:
    """Population stability index over categories; half a count stands in for an unseen one."""
    keys = set(reference) | set(current)
    r, c = sum(reference.values()) + 0.5 * len(keys), sum(current.values()) + 0.5 * len(keys)
    return round(sum(((current.get(k, 0) + 0.5) / c - (reference.get(k, 0) + 0.5) / r)
                     * math.log(((current.get(k, 0) + 0.5) / c) / ((reference.get(k, 0) + 0.5) / r)) for k in keys), 6)


def drift(reference: Sequence[Any], current: Sequence[Any], *, min_samples: int = MIN_DRIFT_SAMPLES) -> dict[str, Any]:
    """Numbers: the shift of the mean in reference standard deviations. Labels: the population stability index."""
    n = {"reference_samples": len(reference), "current_samples": len(current), "min_samples": min_samples}
    if min(len(reference), len(current)) < min_samples:
        return {**n, "state": "insufficient_data", "severity": None}
    if all(isinstance(v, int | float) and not isinstance(v, bool) for v in [*reference, *current]):
        mr, mc = statistics.fmean(reference), statistics.fmean(current)
        spread = max(statistics.pstdev(reference), 0.05 * abs(mr), 1e-6)
        stat, warn, crit, method = abs(mc - mr) / spread, SHIFT_WARNING, SHIFT_CRITICAL, "standardized_mean_shift"
        ref, cur = {"mean": round(mr, 6), "n": len(reference)}, {"mean": round(mc, 6), "n": len(current)}
    else:
        a, b = Counter(map(str, reference)), Counter(map(str, current))
        stat, warn, crit, method = psi(a, b), PSI_WARNING, PSI_CRITICAL, "population_stability_index"
        ref, cur = {"top": dict(a.most_common(10)), "n": len(reference)}, {"top": dict(b.most_common(10)), "n": len(current)}
    severity = "critical" if stat >= crit else "warning" if stat >= warn else None
    return {**n, "state": "drift" if severity else "stable", "severity": severity, "method": method,
            "statistic": round(stat, 6), "threshold": crit if severity == "critical" else warn, "reference": ref,
            "current": cur}


# ---- live weights with a running canary (read by the composer) ---------------------------------------------------------
def serving_weights(db: Any, tenant: str, brand: str, unit: str) -> tuple[dict[str, float], str]:
    """The brand's live weights, or the candidate's for the share of units a RUNNING canary covers."""
    with db.scoped(tenant, brand) as conn:
        own = LC.brand_version(conn, tenant, brand)
        r = conn.execute(text(
            "SELECT c.canary_id, c.percent, p.payload, p.payload_sha256, p.version, p.status FROM learning_canaries c"
            " JOIN learning_proposals p ON p.proposal_id = c.proposal_id AND p.tenant_id = c.tenant_id WHERE"
            " c.tenant_id=:t AND c.brand_id=:b AND c.status='RUNNING'"), {"t": tenant, "b": brand}).mappings().first()
    weights, source = LC.weights_from(db, own)
    if r is None or r["status"] != "APPROVED" or LC._sha(r["payload"]) != r["payload_sha256"]:
        return weights, source
    cid = str(r["canary_id"])
    if arm_of(cid, unit, r["percent"]) == "baseline":
        return weights, source
    try:
        return check_weights(r["payload"].get("weights")), f"canary:{cid}:v{r['version']}"
    except ValueError:
        return weights, source


@dataclass
class LearningGuard:
    db: Any
    settings: Any

    def __post_init__(self) -> None:
        self.lc = LC.LearningCenter(self.db, self.settings)

    def _internal(self, p: Principal, body: Mapping[str, Any], *, propose: bool = False) -> tuple[str, str | None, bool]:
        if is_client(p) or (propose and not p.roles & LC.PROPOSER_ROLES):
            raise ClientError(403, "FORBIDDEN", "the Learning Center is internal")
        level = body.get("scope_level") or "brand"
        tenant, brand = self.lc._scope(p, level, body.get("tenant_id"), body.get("brand_id"))
        return tenant, brand, level == "shared"

    def _proposal(self, conn: Any, pid: str) -> dict[str, Any]:
        cur = self.lc._load(conn, uuid_or_422(pid, "proposal_id"))
        if LC._sha(cur["payload"]) != cur["payload_sha256"]:
            raise ClientError(409, "INTEGRITY_FAILED", "the stored proposal fails its integrity check")
        return cur

    def _baseline(self, conn: Any, tenant: str, brand: str | None, kind: str, target: str) -> tuple[Any, str]:
        if kind == "retrieval_weighting":
            return LC.active_weights(self.db, tenant, brand) if brand else (self.lc._shared_baseline(conn), "shared")
        r = conn.execute(text(
            "SELECT proposal_id, version, payload, payload_sha256 FROM learning_proposals WHERE tenant_id=:t AND brand_id"
            " IS NOT DISTINCT FROM :b AND kind=:k AND target_key=:tk AND status='ACTIVE'"),
            {"t": tenant, "b": brand, "k": kind, "tk": target}).mappings().first()
        if r is None or LC._sha(r["payload"]) != r["payload_sha256"]:
            return None, "none"
        return r["payload"], f"learning:{r['proposal_id']}:v{r['version']}"

    # ---- cases ------------------------------------------------------------------------------------------------
    def _recorded(self, conn: Any, tenant: str, brand: str | None) -> list[dict[str, Any]]:
        """One case per step whose references hold at least one cited and one uncited item with a known relevance."""
        rows = conn.execute(text(
            "SELECT execution_id::text AS e, item_ref, min(level) AS level, max(freshness) AS freshness,"
            " min(distance) AS distance, bool_or(usage='cited') AS cited, bool_or(usage='provided') AS provided"
            " FROM knowledge_references WHERE tenant_id=:t AND brand_id=:b AND distance IS NOT NULL GROUP BY 1, 2"
            " ORDER BY 1, 2 LIMIT 5000"), {"t": tenant, "b": brand}).mappings().all() if brand else []
        by: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            by.setdefault(r["e"], []).append({
                "id": r["item_ref"], "level": r["level"], "relevance": round(1.0 - float(r["distance"]), 6),
                "freshness": r["freshness"] or "unknown",
                "gold": GOLD["cited" if r["cited"] else "provided" if r["provided"] else "context"]})
        cases = [{"case_id": e, "candidates": c} for e, c in by.items() if len({x["gold"] for x in c}) > 1]
        return cases[:MAX_RECORDED_CASES]

    # ---- shadow comparison ----------------------------------------------------------------------------------------
    def shadow(self, p: Principal, body: Mapping[str, Any]) -> dict[str, Any]:
        tenant, brand, shared = self._internal(p, body, propose=True)
        corpus = body.get("corpus") or "benchmark"
        with self.lc._tx(tenant, brand, platform=shared) as conn:
            cur = self._proposal(conn, body["proposal_id"])
            if cur["status"] in ("HELD", "REJECTED", "ROLLED_BACK"):
                raise ClientError(409, "INVALID_STATE", f"proposal is {cur['status']}")
            base, ref = self._baseline(conn, tenant, brand, cur["kind"], cur["target_key"])
            minimum = 1
            if cur["kind"] == "retrieval_weighting":
                recorded = corpus == "recorded_references"
                cases = self._recorded(conn, tenant, brand) if recorded else LC.BENCHMARK["cases"]
                cid, minimum = ("recorded-references-v1", 3) if recorded else (LC.BENCHMARK_ID, 1)
                b = [rank_quality(c["candidates"], base) for c in cases]
                c_ = [rank_quality(c["candidates"], cur["payload"]["weights"]) for c in cases]
                metric = "ndcg_at_3"
            elif cur["kind"] == "prompt_template" and corpus == "benchmark":
                cases, cid, metric = list(LC.PROMPT_SAMPLES), "m41-prompt-samples", "template_rubric"
                c_ = [template_quality(cur["payload"]["template"])] * len(cases)
                b = [template_quality(base["template"])] * len(cases) if base else []
                c_ = c_ if base else []
            else:  # a topic mix has no offline ground truth: that is said, not guessed
                raise ClientError(422, "SHADOW_UNSUPPORTED", "no offline comparison exists for this kind and corpus")
            result = compare(b, c_, min_cases=minimum)
            mean = lambda xs: round(statistics.fmean(xs), 6) if xs else None  # noqa: E731
            res = conn.execute(text(
                "INSERT INTO learning_shadow_runs (tenant_id, scope_level, brand_id, proposal_id, baseline_ref, corpus_id,"
                " corpus_sha256, case_count, baseline_metrics, candidate_metrics, comparison, verdict, created_by) VALUES"
                " (:t, :sl, :b, :p, :ref, :cid, :sha, :n, CAST(:bm AS jsonb), CAST(:cm AS jsonb), CAST(:c AS jsonb), :v, :a)"
                " RETURNING *"), {"t": tenant, "sl": "shared" if shared else "brand", "b": brand, "p": cur["proposal_id"],
                                  "ref": ref, "cid": cid, "sha": LC._sha(cases), "n": len(cases),
                                  "bm": json.dumps({metric: mean(b)}), "cm": json.dumps({metric: mean(c_)}),
                                  "c": json.dumps({**result, "metric": metric}), "v": result["verdict"],
                                  "a": p.actor_id}).mappings().one()
            out = row(res)
            self.lc._audit(conn, p, tenant, brand, "learning.shadow_compared", str(cur["proposal_id"]),
                           {"shadow_id": str(out["shadow_id"]), "verdict": out["verdict"], "corpus_id": cid})
        return {**out, "label": LABEL}

    def shadows(self, p: Principal, body: Mapping[str, Any]) -> list[dict[str, Any]]:
        tenant, brand, _ = self._internal(p, body)
        with self.db.scoped(tenant, brand) as conn:
            return [{**row(r), "label": LABEL} for r in conn.execute(text(
                "SELECT * FROM learning_shadow_runs WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM :b ORDER BY"
                " created_at DESC LIMIT 100"), {"t": tenant, "b": brand}).mappings()]

    # ---- canary ---------------------------------------------------------------------------------------------------
    def start_canary(self, p: Principal, body: Mapping[str, Any]) -> dict[str, Any]:
        """Only a human approver, only an APPROVED weighting of one brand, only after a shadow run without a
        regression against the version that is live now."""
        self.lc._approver(p, "brand")
        tenant, brand, shared = self._internal(p, body)
        if shared:
            raise ClientError(422, "CANARY_UNSUPPORTED", "a canary covers one brand")
        with self.lc._tx(tenant, brand) as conn:
            cur = self._proposal(conn, body["proposal_id"])
            if cur["kind"] != "retrieval_weighting":
                raise ClientError(422, "CANARY_UNSUPPORTED", "only a retrieval weighting is served by a canary")
            if cur["status"] != "APPROVED":
                raise ClientError(409, "APPROVAL_REQUIRED", "only an APPROVED proposal can run as a canary")
            if is_same_person(conn, tenant, p, cur["proposed_by"]):
                raise ClientError(403, SELF_APPROVAL, "the proposer cannot start the canary of its own proposal")
            _, ref = self._baseline(conn, tenant, brand, cur["kind"], cur["target_key"])
            last = conn.execute(text("SELECT verdict, baseline_ref FROM learning_shadow_runs WHERE proposal_id=:p"
                                     " ORDER BY created_at DESC LIMIT 1"), {"p": cur["proposal_id"]}).first()
            if last is None or tuple(last) != ("no_regression", ref):
                raise ClientError(409, "SHADOW_REQUIRED", "a shadow comparison without a regression against the live"
                                                          " version comes first")
            try:
                with conn.begin_nested():
                    out = row(conn.execute(text(
                        "INSERT INTO learning_canaries (tenant_id, scope_level, brand_id, proposal_id, baseline_ref,"
                        " percent, min_samples, max_regression, started_by) VALUES (:t, 'brand', :b, :p, :ref, :pc, :m,"
                        " :mr, :a) RETURNING *"), {"t": tenant, "b": brand, "p": cur["proposal_id"], "ref": ref,
                                                   "pc": body["percent"], "m": body["min_samples"],
                                                   "mr": body["max_regression"], "a": p.actor_id}).mappings().one())
            except IntegrityError:
                raise ClientError(409, "CANARY_RUNNING", "this brand already has a running canary") from None
            self.lc._audit(conn, p, tenant, brand, "learning.canary_started", str(cur["proposal_id"]),
                           {"canary_id": str(out["canary_id"]), "percent": out["percent"]})
        return self._canary_out(out, {})

    def _canary_out(self, r: dict[str, Any], samples: Mapping[str, Sequence[float]]) -> dict[str, Any]:
        now = canary_verdict(samples, r["min_samples"], r["max_regression"])
        return {**r, "progress": now, "activates_anything": False, "label": LABEL}

    def _samples(self, conn: Any, canary_id: str) -> dict[str, list[float]]:
        out: dict[str, list[float]] = {"baseline": [], "canary": []}
        for a, q in conn.execute(text("SELECT arm, quality FROM learning_canary_samples WHERE canary_id=:c ORDER BY"
                                      " created_at, sample_id"), {"c": canary_id}):
            out[a].append(float(q))
        return out

    def _canary(self, conn: Any, canary_id: str) -> dict[str, Any]:
        r = conn.execute(text("SELECT * FROM learning_canaries WHERE canary_id=:c FOR UPDATE"),
                         {"c": uuid_or_422(canary_id, "canary_id")}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "canary not found")
        return row(r)

    def canaries(self, p: Principal, body: Mapping[str, Any]) -> list[dict[str, Any]]:
        tenant, brand, _ = self._internal(p, body)
        with self.db.scoped(tenant, brand) as conn:
            rows = [row(r) for r in conn.execute(text(
                "SELECT * FROM learning_canaries WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM :b ORDER BY"
                " started_at DESC LIMIT 100"), {"t": tenant, "b": brand}).mappings()]
            return [self._canary_out(r, self._samples(conn, r["canary_id"])) for r in rows]

    def add_samples(self, p: Principal, canary_id: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """Quality observations (0-1) by unit; the server decides the arm. Enough samples of a regression end the
        canary as FAILED, enough without one as PASSED. Neither activates anything."""
        tenant, brand, _ = self._internal(p, body, propose=True)
        require_whole_brand(p)
        with self.lc._tx(tenant, brand) as conn:
            cur = self._canary(conn, canary_id)
            if cur["status"] != "RUNNING":
                raise ClientError(409, "CANARY_ENDED", f"the canary is {cur['status']}")
            cid = str(cur["canary_id"])
            for s in body["samples"]:
                conn.execute(text(
                    "INSERT INTO learning_canary_samples (tenant_id, scope_level, brand_id, canary_id, arm, unit_sha256,"
                    " quality, detail) VALUES (:t, 'brand', :b, :c, :arm, :u, :q, CAST(:d AS jsonb))"
                    " ON CONFLICT (canary_id, unit_sha256) DO NOTHING"),
                    {"t": tenant, "b": brand, "c": cid, "arm": arm_of(cid, s["unit"], cur["percent"]),
                     "u": unit_hash(cid, s["unit"]), "q": s["quality"], "d": json.dumps({"by": p.actor_id})})
            samples = self._samples(conn, cid)
            v = canary_verdict(samples, cur["min_samples"], cur["max_regression"])
            if v["verdict"] != "insufficient_data":
                failed = v["verdict"] == "regression"
                cur = self._end(conn, p, tenant, brand, cid, "FAILED" if failed else "PASSED", v, "system:canary",
                                "quality regressed beyond the limit" if failed else
                                "no regression in either arm; a human may now activate the version")
        return self._canary_out(cur, samples)

    def _end(self, conn: Any, p: Principal, tenant: str, brand: str | None, cid: str, status: str, verdict: dict[str, Any],
             by: str, reason: str) -> dict[str, Any]:
        out = row(conn.execute(text(
            "UPDATE learning_canaries SET status=:s, verdict=CAST(:v AS jsonb), ended_by=:a, ended_at=now(), end_reason=:r"
            " WHERE canary_id=:c RETURNING *"), {"s": status, "v": json.dumps(verdict), "a": by, "r": reason, "c": cid}
            ).mappings().one())
        self.lc._audit(conn, p, tenant, brand, f"learning.canary_{status.lower()}", str(out["proposal_id"]),
                       {"canary_id": cid, "status": status, "delta": verdict.get("delta")})
        return out

    def stop_canary(self, p: Principal, canary_id: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """Any internal proposer of the brand may stop one: stopping only returns to the live version."""
        tenant, brand, _ = self._internal(p, body, propose=True)
        require_whole_brand(p)
        with self.lc._tx(tenant, brand) as conn:
            cur = self._canary(conn, canary_id)
            if cur["status"] != "RUNNING":
                raise ClientError(409, "CANARY_ENDED", f"the canary is {cur['status']}")
            samples = self._samples(conn, str(cur["canary_id"]))
            v = canary_verdict(samples, cur["min_samples"], cur["max_regression"])
            out = self._end(conn, p, tenant, brand, str(cur["canary_id"]), "STOPPED", v, p.actor_id, body["reason"])
        return self._canary_out(out, samples)

    # ---- drift ------------------------------------------------------------------------------------------------------
    def _windows(self, conn: Any, tenant: str, brand: str | None, start: datetime, mid: datetime, end: datetime
                 ) -> dict[str, tuple[list[Any], list[Any]]]:
        """The recorded values of each metric, split at ``mid``."""
        b = {"t": tenant, "b": brand, "s": start, "e": end}
        sql = {
            "retrieval.relevance": "SELECT created_at, 1.0 - distance FROM knowledge_references WHERE tenant_id=:t AND"
                                   " brand_id=:b AND distance IS NOT NULL AND usage='context' AND created_at>=:s AND"
                                   " created_at<:e",
            "retrieval.level_mix": "SELECT created_at, level FROM knowledge_references WHERE tenant_id=:t AND brand_id=:b"
                                   " AND usage <> 'context' AND created_at>=:s AND created_at<:e",
            "retrieval.freshness_mix": "SELECT created_at, freshness FROM knowledge_references WHERE tenant_id=:t AND"
                                       " brand_id=:b AND freshness IS NOT NULL AND created_at>=:s AND created_at<:e",
            "brain.outcome_mix": "SELECT created_at, status FROM brain_executions WHERE tenant_id=:t AND brand_id=:b AND"
                                 " status IN ('PREPARED','HELD','FAILED','AWAITING_APPROVAL','REJECTED') AND"
                                 " created_at>=:s AND created_at<:e"}
        out = {}
        for k, q in sql.items():
            rows = conn.execute(text(q), b).all()
            num = k == "retrieval.relevance"
            vals = [(at, float(v) if num else str(v)) for at, v in rows]
            out[k] = ([v for at, v in vals if at < mid], [v for at, v in vals if at >= mid])
        return out

    def scan(self, p: Principal, body: Mapping[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
        """Compare the last ``window_days`` with as many days before them; one alert per metric and end day."""
        tenant, brand, shared = self._internal(p, body, propose=True)
        if shared:
            raise ClientError(422, "VALIDATION_FAILED", "drift is measured per brand")
        now = now or datetime.now(timezone.utc)
        days = int(body.get("window_days") or 7)
        with self.lc._tx(tenant, brand) as conn:
            mid = now - timedelta(days=days)
            data = self._windows(conn, tenant, brand, mid - timedelta(days=days), mid, now)
            checks, alerts = [], []
            for key, (ref, cur) in data.items():
                r = {"metric_key": key, **drift(ref, cur)}
                checks.append(r)
                if r["severity"] is None:
                    continue
                w = f"{days}d:{now.date().isoformat()}"
                conn.execute(text(
                    "INSERT INTO drift_alerts (tenant_id, scope_level, brand_id, metric_key, method, reference, current,"
                    " statistic, threshold, severity, window_key, created_by) VALUES (:t, 'brand', :b, :k, :m, CAST(:r AS"
                    " jsonb), CAST(:c AS jsonb), :s, :th, :sev, :w, :a) ON CONFLICT ON CONSTRAINT drift_alerts_once DO"
                    " NOTHING"), {"t": tenant, "b": brand, "k": key, "m": r["method"], "r": json.dumps(r["reference"]),
                                  "c": json.dumps(r["current"]), "s": r["statistic"], "th": r["threshold"],
                                  "sev": r["severity"], "w": w, "a": p.actor_id})
                alerts.append(row(conn.execute(text(
                    "SELECT * FROM drift_alerts WHERE tenant_id=:t AND brand_id=:b AND metric_key=:k AND window_key=:w"),
                    {"t": tenant, "b": brand, "k": key, "w": w}).mappings().one()))
            if alerts:
                self.lc._audit(conn, p, tenant, brand, "learning.drift_detected", str(alerts[0]["alert_id"]),
                               {"metrics": [a["metric_key"] for a in alerts]})
        return {"tenant_id": tenant, "brand_id": brand, "window_days": days, "checks": checks, "alerts": alerts,
                "automatic_action": False, "label": LABEL}

    def alerts(self, p: Principal, body: Mapping[str, Any]) -> list[dict[str, Any]]:
        tenant, brand, _ = self._internal(p, body)
        with self.db.scoped(tenant, brand) as conn:
            return [row(r) for r in conn.execute(text(
                "SELECT * FROM drift_alerts WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM :b ORDER BY created_at DESC"
                " LIMIT 200"), {"t": tenant, "b": brand}).mappings()]

    def acknowledge(self, p: Principal, alert_id: str, body: Mapping[str, Any]) -> dict[str, Any]:
        tenant, brand, _ = self._internal(p, body, propose=True)
        require_whole_brand(p)
        if not p.human:
            raise ClientError(403, "HUMAN_REQUIRED", "a person acknowledges an alert")
        with self.lc._tx(tenant, brand) as conn:
            r = conn.execute(text(
                "UPDATE drift_alerts SET status='ACKNOWLEDGED', acknowledged_by=:a, acknowledged_at=now(), note=:n WHERE"
                " alert_id=:i AND status='OPEN' RETURNING *"), {"a": p.actor_id, "n": body.get("note"),
                                                                "i": uuid_or_422(alert_id, "alert_id")}).mappings().first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "no open alert with this id")
            self.lc._audit(conn, p, tenant, brand, "learning.drift_acknowledged", str(r["alert_id"]),
                           {"metric_key": r["metric_key"]})
        return row(r)


__all__ = ["LearningGuard", "arm_of", "canary_verdict", "compare", "drift", "psi", "rank_quality", "serving_weights",
           "template_quality"]

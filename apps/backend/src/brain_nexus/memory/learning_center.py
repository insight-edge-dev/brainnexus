"""Mission 41 Lane D (operator-approved beyond RC4; OP-15): the Learning Center (sandbox, pre-T00).

Controlled learning only: versioned proposals, synthetic offline evaluation, independent human promotion, rollback.
No fine-tuning (``fine_tuning`` is pinned false in the table), no automatic application (``auto_apply`` pinned false),
no cross-client learning: a brand proposal is stored, evaluated and activated inside its own (tenant, brand) RLS scope;
a shared (platform) proposal belongs to the operator tenant, is written only by a platform admin and is evaluated on
the platform's own synthetic benchmark (never on client data).

Kinds (data, never code): ``retrieval_weighting`` (the composer's weights; consumed by ``KnowledgeComposer``),
``prompt_template`` (template text) and ``strategy`` (topics, cadence, formats, opening, writing guidance; Mission 44:
an ACTIVE brand strategy steers that brand's next pieces, see ``memory.active_learning``). ``prompt_template``
steers nothing: agent prompts stay under prompt-registry governance. The pages no longer offer it (defect D-17); versions
already recorded stay readable, and the change-control and shadow checks still accept the kind.

Status machine (enforced by code AND the ``learning_proposals_guard`` trigger):
PROPOSED -> EVALUATED (synthetic benchmark; metrics recorded; ``counts_as_evidence`` pinned false) -> APPROVED
(a human approver who is not the proposer) -> ACTIVE (supersedes the previous ACTIVE version) -> ROLLED_BACK (the
previous version becomes ACTIVE again; with none, the code defaults apply). REJECTED is final.
Existing PROPOSED-only ``memory_proposals`` rows can seed a strategy proposal; the memory row stays as it is.

Mission 41 lane H (RC4 QA501-Q07-05, QA501-Q09-02, T18; migration 0045): change control on the same path, see
``memory.change_control``. A proposal records the ACTIVE version it was made against and its input lineage; the
evaluation is a sandbox replay with a live-state digest taken before and after; a stale or poisoned proposal is HELD
(final; corrected only by a new proposal that references it); the approval is the independent recheck record bound to
the replay; activation refuses a recheck that does not match the replay and holds a proposal whose base went stale.
``health_check`` opens one bounded self-heal repair proposal (proposed by ``system:self-heal``) on a faulty ACTIVE
version; it never changes the live version, authority, permissions or caps, and only an independent human promotes it.

Mission 41 Lane G (operator-approved beyond RC4; journey finding 7): an independently approved (GO) W16 metric report
or W18 optimization proposal of the caller's own brand seeds a strategy proposal (``from_execution_proposal``). The
citation (execution, workflow, verdict, decision, and the knowledge references recorded for the execution and the
content it measured) is built by deterministic code and covered by the payload hash; a request body can never supply
it. It is a proposal only: the synthetic evaluation, an independent human approval and rollback still apply.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import string
import uuid
from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import (ClientError, claim, is_platform_admin, operator_tenant, require_platform_admin,
                                      require_whole_brand, row)
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.separation import SELF_APPROVAL, among, own_accounts, sign_ins, signed_in, verdict
from brain_nexus.core.taxonomy import LABEL, audit_event, brand_principal, uuid_or_422
from brain_nexus.infra.db import Database
from brain_nexus.memory import change_control as cc
from brain_nexus.memory.active_learning import HOOK_STYLES, MAX_GUIDANCE
from brain_nexus.memory.category_knowledge import DEFAULT_WEIGHTS, LEVELS, check_weights, score

KINDS = ("retrieval_weighting", "prompt_template", "strategy")
BENCHMARK_ID = "m41-ld-synthetic-v1"
PROPOSER_ROLES = frozenset({"tenant_admin", "brand_editor", "publisher", "sandbox_approver", "platform_admin"})
APPROVER_ROLES = frozenset({"tenant_admin", "sandbox_approver"})
TEMPLATE_FIELDS = frozenset({"topic", "audience", "platform", "niche"})
_TARGET = re.compile(r"^[a-z][a-z0-9_.:-]{1,99}$")
_TOPIC_KEY = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")  # snake_case: topic keys travel on the wire
COLS = ("proposal_id, tenant_id, scope_level, brand_id, node_id, kind, target_key, version, payload, payload_sha256,"
        " rationale, status, proposed_by, proposed_at, evaluation, evaluated_by, evaluated_at, evaluation_synthetic,"
        " counts_as_evidence, approved_by, approved_at, activated_by, activated_at, previous_proposal_id,"
        " superseded_at, rolled_back_by, rolled_back_at, rollback_reason, rejected_by, rejected_at, reject_reason,"
        " source_memory_proposal_id, auto_apply, fine_tuning,"
        # Mission 41 lane H (0045): change-control record
        " base_proposal_id, corrects_proposal_id, origin, lineage, hold, held_by, held_at, recheck")
SIGN_IN = "proposed_by_user AS proposer_sign_in"  # to compare the person; ``_present`` takes it out, it is never served
OPEN_STATUSES = ("PROPOSED", "EVALUATED", "APPROVED")

# The synthetic offline benchmark (platform-curated, deterministic, never client data). Gold grades 0-3.
BENCHMARK: dict[str, Any] = {
    "benchmark_id": BENCHMARK_ID, "synthetic": True,
    "cases": [
        {"case_id": "fresh-brand-vs-stale-shared", "candidates": [
            {"id": "a", "level": "brand", "relevance": 0.82, "freshness": "fresh", "gold": 3},
            {"id": "b", "level": "shared", "relevance": 0.90, "freshness": "stale", "gold": 1},
            {"id": "c", "level": "client", "relevance": 0.76, "freshness": "fresh", "gold": 2},
            {"id": "d", "level": "shared", "relevance": 0.42, "freshness": "fresh", "gold": 0},
            {"id": "e", "level": "brand", "relevance": 0.31, "freshness": "aging", "gold": 0}]},
        {"case_id": "niche-shared-best", "candidates": [
            {"id": "a", "level": "shared", "relevance": 0.88, "freshness": "fresh", "gold": 3},
            {"id": "b", "level": "brand", "relevance": 0.55, "freshness": "stale", "gold": 1},
            {"id": "c", "level": "client", "relevance": 0.61, "freshness": "aging", "gold": 2},
            {"id": "d", "level": "client", "relevance": 0.20, "freshness": "fresh", "gold": 0}]},
        {"case_id": "client-insight-best", "candidates": [
            {"id": "a", "level": "client", "relevance": 0.79, "freshness": "fresh", "gold": 3},
            {"id": "b", "level": "shared", "relevance": 0.81, "freshness": "aging", "gold": 1},
            {"id": "c", "level": "brand", "relevance": 0.64, "freshness": "fresh", "gold": 2},
            {"id": "d", "level": "shared", "relevance": 0.35, "freshness": "stale", "gold": 0},
            {"id": "e", "level": "brand", "relevance": 0.15, "freshness": "unknown", "gold": 0}]},
    ]}
# Mission 41 Lane G (journey finding 7): the executions that may seed a proposal, and what their result must be
SOURCE_RESULTS = {"W16": "metric_report", "W18": "optimization_proposal"}
FROM_EXECUTION_TARGET = "strategy:topic_mix"
MAX_CITED_REFERENCES = 50
PROMPT_SAMPLES = ({"topic": "first 5k training plan", "audience": "beginners", "platform": "youtube",
                   "niche": "Couch to 5K"},
                  {"topic": "currency pairs explained", "audience": "new learners", "platform": "whatsapp",
                   "niche": "Forex education for beginners"},
                  {"topic": "weekly vegan prep", "audience": "busy parents", "platform": "youtube",
                   "niche": "Vegan meal prep"})


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def benchmark_sha256() -> str:
    return _sha(BENCHMARK)


def _uuids(values: Any) -> list[str]:
    """Mission 41 Lane G: the well-formed execution ids of ``values`` (anything else is not lineage)."""
    out = []
    for v in values or ():
        try:
            out.append(str(uuid.UUID(str(v))))
        except (ValueError, TypeError, AttributeError):
            continue
    return list(dict.fromkeys(out))


def _citing(conn: Any, tenant: str, brand: str, execution_id: str) -> dict[str, Any] | None:
    """Mission 41 Lane G: the brand's strategy proposal that already cites ``execution_id`` (the first version)."""
    r = conn.execute(text(
        f"SELECT {COLS}, {SIGN_IN} FROM learning_proposals WHERE tenant_id=:t AND brand_id=:b AND scope_level='brand'"
        " AND kind='strategy' AND coalesce(payload->'source'->>'execution_id', payload->'source'->>'experiment_id') = :e ORDER BY version LIMIT 1"),
        {"t": tenant, "b": brand, "e": execution_id}).mappings().first()
    return row(r) if r is not None else None


def _target_lock(conn: Any, tenant: str, brand: str | None, kind: str, target: str) -> None:
    """Mission 41 lane H: serialize promotion, rollback and self-heal detection of one target (transaction-scoped)."""
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                 {"k": f"learning-target:{tenant}:{brand or ''}:{kind}:{target}"})


def _user_sha(user_id: str) -> str:
    """The IdP user of a self-heal trigger, compared at approval; stored and served only as this digest."""
    return hashlib.sha256(f"user:{user_id}".encode("utf-8")).hexdigest()


def _change_control(r: dict[str, Any]) -> dict[str, Any]:
    """Mission 41 lane H: the change-control state of one version, for people (labels, never decisions)."""
    st, ev, hold, rc = r.get("status"), r.get("evaluation") or {}, r.get("hold") or {}, r.get("recheck") or {}
    replay = ev.get("replay") or {}
    nxt = {"PROPOSED": "test it (evaluate)",
           "EVALUATED": ("another person approves it, never the one who proposed it" if ev.get("passed") else
                         "a new proposal that corrects the payload, or reject"),
           "APPROVED": "put it in use (activate)", "ACTIVE": "live; a rollback restores the previous version",
           "HELD": "held (final): corrected only by a new proposal that references it"}.get(st, "history")
    return {"origin": r.get("origin") or "human", "replayed": bool(replay),
            "replay_sha256": ev.get("replay_sha256"),
            "live_state_unchanged": replay.get("live_state_unchanged") if replay else None,
            "replay_wrote_live_state": replay.get("writes_live_state") if replay else None,
            "concurrent_change": replay.get("concurrent_change") if replay else None,
            "held": st == "HELD", "hold_stage": hold.get("stage"),
            "hold_codes": sorted({x.get("code") for x in hold.get("reasons") or [] if x.get("code")}),
            "rechecked": bool(rc), "recheck_verifier": rc.get("verifier"),
            "corrects_proposal_id": r.get("corrects_proposal_id"), "next_step": nxt,
            "label": "sandbox change control: nothing goes live without an independent human recheck and promotion"}


# ---- deterministic evaluation (pure) --------------------------------------------------------------------------------
def _ranking_metrics(weights: dict[str, float], k: int = 3) -> dict[str, float]:
    ndcg, prec, mrr = [], [], []
    for case in BENCHMARK["cases"]:
        order = {lv: i for i, lv in enumerate(LEVELS)}
        ranked = sorted(case["candidates"], key=lambda c: (-score(c["level"], c["relevance"], c["freshness"],
                                                                  weights), order[c["level"]], c["id"]))
        gains = [c["gold"] for c in ranked]
        dcg = sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(gains[:k]))
        ideal = sorted(gains, reverse=True)
        idcg = sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(ideal[:k]))
        ndcg.append(dcg / idcg if idcg else 0.0)
        prec.append(sum(1 for g in gains[:k] if g >= 2) / k)
        first = next((i for i, g in enumerate(gains) if g >= 2), None)
        mrr.append(1.0 / (first + 1) if first is not None else 0.0)
    n = len(BENCHMARK["cases"])
    return {"ndcg_at_3": round(sum(ndcg) / n, 6), "precision_at_3": round(sum(prec) / n, 6),
            "mrr": round(sum(mrr) / n, 6)}


def _production_learning(payload: dict[str, Any]) -> dict[str, Any]:
    """Mission 44: what a strategy may teach the next production besides topics. Present only when proposed, so an
    older payload keeps its content and hash."""
    from brain_nexus.workflows.automation.definition import FORMAT_PIPELINE

    out: dict[str, Any] = {}
    prefs = payload.get("topic_preferences")
    if prefs is not None and (not isinstance(prefs, dict) or set(prefs) - {"reinforce", "avoid"} or not all(
            isinstance(v, list) and len(v) <= 12 and all(isinstance(x, str) and 2 <= len(x) <= 120 for x in v)
            for v in prefs.values())):
        raise ClientError(422, "VALIDATION_FAILED", "topic_preferences holds the lists reinforce and avoid, each with"
                                                    " at most 12 topics of 2-120 characters")
    mix = payload.get("format_mix")
    if mix is not None:
        if not isinstance(mix, dict) or not 1 <= len(mix) <= len(FORMAT_PIPELINE) or set(mix) - set(FORMAT_PIPELINE):
            raise ClientError(422, "VALIDATION_FAILED", "format_mix maps content formats to shares: "
                                                        + ", ".join(sorted(FORMAT_PIPELINE)))
        out["format_mix"] = mix
    hook = payload.get("hook_style")
    if hook is not None:
        if hook not in HOOK_STYLES:
            raise ClientError(422, "VALIDATION_FAILED", "hook_style must be one of " + ", ".join(HOOK_STYLES))
        out["hook_style"] = hook
    lang = payload.get("language")
    if lang is not None:  # the cohort the finding comes from: it teaches runs in this language only
        if lang not in ("en", "hi"):
            raise ClientError(422, "VALIDATION_FAILED", "language must be en or hi")
        out["language"] = lang
    tips = payload.get("brief_guidance")
    if tips is not None:
        if not isinstance(tips, list) or not 1 <= len(tips) <= MAX_GUIDANCE or not all(
                isinstance(t, str) and 5 <= len(t.strip()) <= 300 for t in tips):
            raise ClientError(422, "VALIDATION_FAILED",
                              f"brief_guidance is a list of at most {MAX_GUIDANCE} texts of 5-300 characters")
        out["brief_guidance"] = [" ".join(t.split()) for t in tips]
    return out


def validate_payload(kind: str, payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ClientError(422, "VALIDATION_FAILED", "payload must be an object")
    texts = json.dumps(payload)
    if secret_kinds(texts):
        raise ClientError(422, "SECRET_REFUSED", "the payload looks like it contains a credential")
    if kind == "retrieval_weighting":
        try:
            return {"weights": check_weights(payload.get("weights"))}
        except ValueError as e:
            raise ClientError(422, "VALIDATION_FAILED", str(e)) from None
    if kind == "prompt_template":
        t = payload.get("template")
        if not isinstance(t, str) or not 20 <= len(t) <= 4000:
            raise ClientError(422, "VALIDATION_FAILED", "template must be text of 20-4000 characters")
        return {"template": t}
    if kind == "strategy":
        mix = payload.get("topic_mix")
        if not isinstance(mix, dict) or not 1 <= len(mix) <= 12:
            raise ClientError(422, "VALIDATION_FAILED", "topic_mix must map 1-12 topic keys to shares")
        if not all(isinstance(k, str) and len(k) <= 40 and _TOPIC_KEY.match(k) for k in mix):
            raise ClientError(422, "VALIDATION_FAILED", "topic keys must be snake_case (a-z, 0-9, single underscores)")
        cadence = payload.get("cadence_per_week")
        if cadence is not None and (isinstance(cadence, bool) or not isinstance(cadence, int) or not 1 <= cadence <= 21):
            raise ClientError(422, "VALIDATION_FAILED", "cadence_per_week must be an integer 1-21")
        notes = payload.get("notes")
        if notes is not None and (not isinstance(notes, str) or len(notes) > 1000):
            raise ClientError(422, "VALIDATION_FAILED", "notes must be text of at most 1000 characters")
        out = {"topic_mix": mix, "cadence_per_week": cadence, "notes": notes}
        if payload.get("topic_preferences") is not None:
            out["topic_preferences"] = payload["topic_preferences"]
        return {**out, **_production_learning(payload)}
    raise ClientError(422, "VALIDATION_FAILED", "kind must be one of " + ", ".join(KINDS))


def evaluate_payload(kind: str, payload: dict[str, Any], baseline: dict[str, float]) -> dict[str, Any]:
    """The synthetic offline evaluation. Deterministic; the result is labelled synthetic and never evidence."""
    from brain_nexus.sandbox.intelligence_collect import instruction_like_text

    checks: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {}
    if kind == "retrieval_weighting":
        base, prop = _ranking_metrics(baseline), _ranking_metrics(payload["weights"])
        metrics = {"baseline": base, "proposed": prop,
                   "delta": {k: round(prop[k] - base[k], 6) for k in base}}
        checks.append({"check": "weights_complete_and_bounded", "passed": True})
        checks.append({"check": "no_metric_regression", "passed": all(prop[k] >= base[k] - 1e-9 for k in base)})
    elif kind == "prompt_template":
        t = payload["template"]
        fields = {f for _, f, _, _ in string.Formatter().parse(t) if f}
        checks.append({"check": "has_topic_placeholder", "passed": "topic" in fields})
        checks.append({"check": "only_known_placeholders", "passed": fields <= TEMPLATE_FIELDS,
                       "unknown": sorted(fields - TEMPLATE_FIELDS)})
        checks.append({"check": "not_instruction_like", "passed": not instruction_like_text(t)})
        rendered = []
        ok = fields <= TEMPLATE_FIELDS
        for s in PROMPT_SAMPLES:
            try:
                rendered.append(len(t.format(**s)) if ok else None)
            except (KeyError, ValueError, IndexError):
                rendered.append(None)
        checks.append({"check": "renders_on_synthetic_samples", "passed": all(r is not None for r in rendered)})
        metrics = {"rendered_lengths": rendered, "placeholders": sorted(fields)}
    else:
        mix = payload["topic_mix"]
        vals = list(mix.values())
        numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 for v in vals)
        checks.append({"check": "shares_between_0_and_1", "passed": numeric})
        checks.append({"check": "shares_sum_to_1", "passed": numeric and abs(sum(vals) - 1.0) <= 1e-3})
        shares = list((payload.get("format_mix") or {}).values())
        if shares:
            ok = all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 for v in shares)
            checks.append({"check": "format_shares_sum_to_1", "passed": ok and abs(sum(shares) - 1.0) <= 1e-3})
        checks.append({"check": "topic_keys", "passed": all(_TOPIC_KEY.match(k or "") for k in mix)})
        checks.append({"check": "not_instruction_like",
                       "passed": not instruction_like_text(json.dumps(payload, ensure_ascii=False))})
        metrics = {"topics": len(mix), "max_share": max(vals) if numeric and vals else None}
    return {"benchmark_id": BENCHMARK_ID, "benchmark_sha256": benchmark_sha256(), "synthetic": True,
            "counts_as_evidence": False, "method": "deterministic offline evaluation on a synthetic benchmark",
            "metrics": metrics, "checks": checks, "passed": all(c["passed"] for c in checks)}


# ---- active weights (consumed by the composer) -----------------------------------------------------------------------
def active_weights(db: Database, tenant_id: str, brand_id: str) -> tuple[dict[str, float], str]:
    """Brand ACTIVE version, else the platform's shared ACTIVE version, else the code defaults."""
    with db.scoped(tenant_id, brand_id) as conn:
        own = brand_version(conn, tenant_id, brand_id)
    return weights_from(db, own)


def brand_version(conn: Connection, tenant_id: str, brand_id: str) -> Any:
    """The brand's own ACTIVE weights as they are stored, or None. The transaction must hold the (tenant, brand) claim."""
    return conn.execute(text("SELECT proposal_id, version, payload, payload_sha256 FROM learning_proposals WHERE"
                              " tenant_id=:t AND brand_id=:b AND scope_level='brand' AND kind='retrieval_weighting'"
                              " AND target_key='composer.weights' AND status='ACTIVE'"),
                         {"t": tenant_id, "b": brand_id}).mappings().first()


def weights_from(db: Database, r: Any) -> tuple[dict[str, float], str]:
    """``r``: what ``brand_version`` found; without one the platform's shared version counts."""
    if r is None:
        with db.scoped(operator_tenant()) as conn:
            r = conn.execute(text("SELECT proposal_id, version, payload, payload_sha256 FROM learning_proposals WHERE"
                                  " tenant_id=:t AND scope_level='shared' AND kind='retrieval_weighting' AND"
                                  " target_key='composer.weights' AND status='ACTIVE'"),
                             {"t": operator_tenant()}).mappings().first()
        scope = "shared"
    else:
        scope = "brand"
    if r is None:
        return dict(DEFAULT_WEIGHTS), "default"
    if _sha(r["payload"]) != r["payload_sha256"]:  # Mission 41 lane H: a stored version that fails its integrity
        return dict(DEFAULT_WEIGHTS), "default (stored version failed its integrity check)"  # check is never used
    try:
        return check_weights((r["payload"] or {}).get("weights")), f"learning:{scope}:{r['proposal_id']}:v{r['version']}"
    except ValueError:  # never trust a malformed stored version: fall back to defaults (reported)
        return dict(DEFAULT_WEIGHTS), "default (stored version invalid)"


@dataclass
class LearningCenter:
    db: Database
    settings: Settings

    # ---- scope ------------------------------------------------------------------------------------------------
    def _scope(self, p: Principal, scope_level: str, tenant_id: str | None, brand_id: str | None
               ) -> tuple[str, str | None]:
        if scope_level == "shared":
            require_platform_admin(p)
            return operator_tenant(), None
        if scope_level != "brand" or not brand_id:
            raise ClientError(422, "VALIDATION_FAILED", "scope_level is 'brand' (with brand_id) or 'shared'")
        tid = tenant_id or p.scope.tenant_id
        if is_platform_admin(p):
            return tid, brand_id
        brand_principal(p, tid, brand_id)
        return tid, brand_id

    @contextmanager
    def _tx(self, tenant: str, brand: str | None, *, platform: bool = False) -> Iterator[Any]:
        with self.db.scoped(tenant, brand) as conn:
            if platform:
                claim(conn, tenant, brand, platform=True)
            yield conn

    def _audit(self, conn: Any, p: Principal, tenant: str, brand: str | None, event: str, pid: str,
               detail: dict[str, Any]) -> None:
        audit_event(conn, self.settings, tenant=tenant, actor=p.actor_id, event_type=event, ref=pid, detail=detail,
                    brand=brand)

    def _load(self, conn: Any, pid: str) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {COLS}, {SIGN_IN} FROM learning_proposals WHERE proposal_id=:p FOR UPDATE"),
                         {"p": pid}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "learning proposal not found")
        return row(r)

    def _approver(self, p: Principal, scope_level: str) -> None:
        if is_client(p) or not p.human or p.actor_id.startswith("system:"):  # lane H: a system: actor never decides
            raise ClientError(403, "HUMAN_REQUIRED", "a human internal approver is required")
        if scope_level == "shared":
            require_platform_admin(p)
        elif not (p.roles & APPROVER_ROLES or is_platform_admin(p)):
            raise ClientError(403, "APPROVER_REQUIRED", "role 'tenant_admin' or 'sandbox_approver' required")
        require_whole_brand(p)

    # ---- create / read ------------------------------------------------------------------------------------------
    def create(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        return self._create(p, body)[0]

    def _create(self, p: Principal, body: dict[str, Any], source: dict[str, Any] | None = None
                ) -> tuple[dict[str, Any], bool]:
        """``source``: the server-built citation of :meth:`from_execution_proposal` (never taken from ``body``: the
        payload validation keeps only the kind's own keys, so a request cannot forge one). With a source, the check
        for a proposal that already cites the execution runs under a transaction lock in the inserting transaction,
        so concurrent requests create one proposal; it is returned with ``False``."""
        if is_client(p) or not (p.roles & PROPOSER_ROLES):
            raise ClientError(403, "FORBIDDEN", "an internal proposer role is required")
        scope_level = body.get("scope_level", "brand")
        tenant, brand = self._scope(p, scope_level, body.get("tenant_id"), body.get("brand_id"))
        kind = body["kind"]
        if kind not in KINDS:
            raise ClientError(422, "VALIDATION_FAILED", "kind must be one of " + ", ".join(KINDS))
        target = body.get("target_key") or ("composer.weights" if kind == "retrieval_weighting" else "")
        if not _TARGET.match(target):
            raise ClientError(422, "VALIDATION_FAILED", "target_key must be a lowercase key (e.g. prompt:w12.brief)")
        if kind == "retrieval_weighting" and target != "composer.weights":
            raise ClientError(422, "VALIDATION_FAILED", "retrieval_weighting targets 'composer.weights'")
        payload = validate_payload(kind, body.get("payload"))
        if source is not None:
            payload["source"] = source
        rationale = (body.get("rationale") or "").strip()
        if not 3 <= len(rationale) <= 2000:
            raise ClientError(422, "VALIDATION_FAILED", "rationale must be 3-2000 characters")
        node = uuid_or_422(body["node_id"], "node_id") if body.get("node_id") else None
        try:  # Mission 41 lane H: the input lineage the proposer declares (checked again at every replay)
            lineage = cc.check_lineage_input(body.get("lineage"))
        except ValueError as e:
            raise ClientError(422, "VALIDATION_FAILED", str(e)) from None
        corrects = uuid_or_422(body["corrects_proposal_id"], "corrects_proposal_id") \
            if body.get("corrects_proposal_id") else None
        mp = body.get("source_memory_proposal_id")
        if mp:
            lineage = [{"kind": "memory_proposal", "id": str(mp)}] + [x for x in lineage if x["id"] != str(mp)]
        with self._tx(tenant, brand, platform=scope_level == "shared") as conn:
            if brand is not None and conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                                                  {"b": brand, "t": tenant}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            one = (source or {}).get("execution_id") or (source or {}).get("experiment_id")
            if one is not None:  # Mission 41 Lane G (journey finding 7): one proposal per source execution; Mission 45: or comparison
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('learning-from-execution:' || :t || ':'"
                                  " || :e))"), {"t": tenant, "e": one})
                have = _citing(conn, tenant, brand, one)
                if have is not None:
                    return self._present(conn, p, have)[0], False
            if corrects is not None:  # correction lineage: only a HELD proposal of the same scope, kind and target
                held = conn.execute(text(
                    "SELECT status, kind, target_key FROM learning_proposals WHERE proposal_id=:p AND tenant_id=:t"
                    " AND brand_id IS NOT DISTINCT FROM :b"), {"p": corrects, "t": tenant, "b": brand}).first()
                if held is None:  # RLS: another client's or brand's proposal is simply absent
                    raise ClientError(404, "NOT_FOUND", "the proposal to correct was not found in this scope")
                if held[0] != "HELD" or (held[1], held[2]) != (kind, target):
                    raise ClientError(409, "CORRECTION_INVALID", "a correction references a HELD proposal of the same"
                                      " kind and target", {"status": held[0]})
                lineage = lineage + [{"kind": "held_proposal", "id": corrects}]
            pid = self._insert(conn, tenant=tenant, brand=brand, scope_level=scope_level, node=node, kind=kind,
                               target=target, payload=payload, rationale=rationale, actor=p.actor_id, user=p.user_id,
                               source_mp=mp, origin="memory" if mp else "human", lineage=lineage, corrects=corrects)
            self._audit(conn, p, tenant, brand, "learning.proposal_created", pid,
                        {"proposal_id": pid, "kind": kind, "target_key": target, "scope_level": scope_level,
                         **self._created_detail(conn, pid),
                         **({"source_execution_id": source["execution_id"],  # Mission 41 Lane G
                             "source_workflow": source["workflow"]} if source and "execution_id" in source else {}),
                         **({"experiment_id": source["experiment_id"]} if source and source.get("kind") == "experiment" else {}),
                         **({"feedback_insights": source["insights"]} if source and source.get("kind") == "feedback" else {})})
            return self._present(conn, p, self._load(conn, pid))[0], True

    def _insert(self, conn: Any, *, tenant: str, brand: str | None, scope_level: str, node: str | None, kind: str,
                target: str, payload: dict[str, Any], rationale: str, actor: str, user: str | None,
                source_mp: Any, origin: str, lineage: list[dict[str, Any]], corrects: str | None) -> str:
        """One new version row; ``base_proposal_id`` is the ACTIVE version of the target at this moment."""
        ver = int(conn.execute(text(
            "SELECT coalesce(max(version), 0) FROM learning_proposals WHERE tenant_id=:t AND brand_id IS NOT"
            " DISTINCT FROM :b AND kind=:k AND target_key=:tk"), {"t": tenant, "b": brand, "k": kind,
                                                                  "tk": target}).scalar_one()) + 1
        base = cc.current_active(conn, tenant, brand, kind, target)
        try:
            with conn.begin_nested():
                return str(conn.execute(text(
                    "INSERT INTO learning_proposals (tenant_id, scope_level, brand_id, node_id, kind, target_key,"
                    " version, payload, payload_sha256, rationale, proposed_by, proposed_by_user,"
                    " source_memory_proposal_id, base_proposal_id, corrects_proposal_id, origin, lineage)"
                    " VALUES (:t, :sl, :b, :n, :k, :tk, :v, CAST(:pl AS jsonb), :sha, :r, :a, :u, :mp, :base, :cor,"
                    " :o, CAST(:lin AS jsonb)) RETURNING proposal_id"),
                    {"t": tenant, "sl": scope_level, "b": brand, "n": node, "k": kind, "tk": target, "v": ver,
                     "pl": json.dumps(payload), "sha": _sha(payload), "r": rationale, "a": actor, "u": user,
                     "mp": source_mp, "base": base["proposal_id"] if base else None, "cor": corrects, "o": origin,
                     "lin": json.dumps(lineage)}).scalar_one())
        except IntegrityError:
            raise ClientError(409, "VERSION_CONFLICT", "another version was created concurrently") from None

    @staticmethod
    def _created_detail(conn: Any, pid: str) -> dict[str, Any]:
        r = conn.execute(text("SELECT version, base_proposal_id, corrects_proposal_id, origin, lineage FROM"
                              " learning_proposals WHERE proposal_id=:p"), {"p": pid}).mappings().one()
        return {"version": int(r["version"]), "origin": r["origin"],
                "base_proposal_id": str(r["base_proposal_id"]) if r["base_proposal_id"] else None,
                "corrects_proposal_id": str(r["corrects_proposal_id"]) if r["corrects_proposal_id"] else None,
                "lineage": [{"kind": x.get("kind"), "id": x.get("id")} for x in (r["lineage"] or [])]}

    def list(self, p: Principal, *, scope_level: str = "brand", tenant_id: str | None = None,
             brand_id: str | None = None) -> dict[str, Any]:
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "the Learning Center is internal")
        tenant, brand = self._scope(p, scope_level, tenant_id, brand_id)
        with self.db.scoped(tenant, brand) as conn:
            rows = [row(r) for r in conn.execute(text(
                f"SELECT {COLS}, {SIGN_IN} FROM learning_proposals WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM :b"
                " ORDER BY kind, target_key, version DESC LIMIT 300"), {"t": tenant, "b": brand}).mappings()]
            shown = self._present(conn, p, *rows)
        weights, source = active_weights(self.db, tenant, brand) if brand else (None, None)
        return {"scope_level": scope_level, "tenant_id": tenant, "brand_id": brand,
                "proposals": shown, "active_weights": weights,
                "active_weights_source": source, "benchmark_id": BENCHMARK_ID, "label": LABEL,
                "fine_tuning": False, "cross_client_learning": False}

    def get(self, p: Principal, proposal_id: str, *, scope_level: str = "brand", tenant_id: str | None = None,
            brand_id: str | None = None) -> dict[str, Any]:
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "the Learning Center is internal")
        tenant, brand = self._scope(p, scope_level, tenant_id, brand_id)
        pid = uuid_or_422(proposal_id, "proposal_id")
        with self.db.scoped(tenant, brand) as conn:
            r = conn.execute(text(f"SELECT {COLS}, {SIGN_IN} FROM learning_proposals WHERE proposal_id=:p"),
                             {"p": pid}).mappings().first()
            if r is None:  # RLS: another client's or brand's proposal is simply absent
                raise ClientError(404, "NOT_FOUND", "learning proposal not found")
            return self._present(conn, p, row(r))[0]

    def _present(self, conn: Any, p: Principal, *rows: dict[str, Any]) -> list[dict[str, Any]]:
        """As served, with who may approve. The recorded sign-in of the proposer is compared here and never served."""
        asked = [r for r in rows if self._why_not(p, r, ()) is None]
        mine: frozenset[tuple[str, bool]] = frozenset()
        if asked:
            p = signed_in(self.db, p)
            mine = self._mine(conn, p, asked[0]["tenant_id"], [x for r in asked for x in self._people(r)])
        return [{**{k: v for k, v in r.items() if k != "proposer_sign_in"},
                 "evaluation_label": "synthetic offline evaluation; not evidence" if r.get("evaluation") else "not evaluated",
                 "change_control": _change_control(r), **verdict(self._why_not(p, r, mine))} for r in rows]

    # ---- transitions ----------------------------------------------------------------------------------------
    def _transition(self, p: Principal, proposal_id: str, body: dict[str, Any], action: str) -> dict[str, Any]:
        scope_level = body.get("scope_level", "brand")
        tenant, brand = self._scope(p, scope_level, body.get("tenant_id"), body.get("brand_id"))
        pid = uuid_or_422(proposal_id, "proposal_id")
        keep = ("restored", "superseded", "hold_codes", "replay_sha256", "recheck_verifier")
        with self._tx(tenant, brand, platform=scope_level == "shared") as conn:
            if action in ("activated", "rolled_back"):  # lane H: one promotion / rollback of a target at a time;
                t = conn.execute(text("SELECT kind, target_key FROM learning_proposals WHERE proposal_id=:p"),
                                 {"p": pid}).first()  # the target lock comes before any row lock (no deadlock)
                if t is not None:
                    _target_lock(conn, tenant, brand, t[0], t[1])
            cur = self._load(conn, pid)
            out = getattr(self, f"_do_{action}")(conn, p, cur, body, tenant, brand)
            self._audit(conn, p, tenant, brand, f"learning.proposal_{action}", pid,
                        {"proposal_id": pid, "status": out["status"], **{k: v for k, v in out.items() if k in keep}})
            res = self._present(conn, p, self._load(conn, pid))[0]
            res.update({k: v for k, v in out.items() if k in ("restored", "superseded")})
        return res

    # ---- Mission 41 lane H: change control (stale / poisoned -> HELD, final) ----------------------------------
    @staticmethod
    def _hold(conn: Any, p: Principal, cur: dict[str, Any], stage: str, reasons: list[dict[str, Any]],
              verdicts: list[dict[str, Any]], extra_sql: str = "", extra: dict[str, Any] | None = None
              ) -> dict[str, Any]:
        """Record the HOLD (final) with its reasons and the lineage verdicts. Nothing else is written: no trust
        setting, no live version, no input record. The correction is a NEW proposal that references this one."""
        hold = {"stage": stage, "reasons": reasons, "lineage": verdicts,
                "base_proposal_id": str(cur["base_proposal_id"]) if cur.get("base_proposal_id") else None,
                "correction": "only a new proposal that references this one (corrects_proposal_id); its own lineage"
                              " is checked again", "trust_rewritten": False}
        conn.execute(text(f"UPDATE learning_proposals SET status='HELD', hold=CAST(:h AS jsonb), held_by=:a,"
                          f" held_at=now(){extra_sql} WHERE proposal_id=:p"),
                     {"h": json.dumps(hold), "a": p.actor_id, "p": cur["proposal_id"], **(extra or {})})
        return {"status": "HELD", "hold_codes": sorted({x["code"] for x in reasons})}

    @staticmethod
    def _reasons(stale: dict[str, Any] | None, verdicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = [stale] if stale else []
        out += [{"code": v["code"], "kind": v["kind"], "id": v["id"], "detail": v["reason"]}
                for v in verdicts if v["verdict"] == "held"]
        return out

    def evaluate(self, p: Principal, proposal_id: str, body: dict[str, Any]) -> dict[str, Any]:
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "the Learning Center is internal")
        return self._transition(p, proposal_id, body, "evaluated")

    def _do_evaluated(self, conn: Any, p: Principal, cur: dict[str, Any], body: dict[str, Any], tenant: str,
                      brand: str | None) -> dict[str, Any]:
        if cur["status"] not in ("PROPOSED", "EVALUATED"):
            raise ClientError(409, "INVALID_STATE", f"proposal is {cur['status']}")
        # Mission 41 lane H: the evaluation is a sandbox replay. It reads the scope and computes; the only row it
        # writes is this proposal's own record, after the replay. Its isolation is enforced by this transaction's own
        # write counters on the live-state tables (another session's writes never count) and recorded with the
        # live-state digest (ACTIVE versions + trust settings) taken before and after.
        before, w0 = cc.live_digest(conn, tenant, brand), cc.own_writes(conn, cc.LIVE_TABLES)
        baseline = (active_weights(self.db, tenant, brand)[0] if brand else self._shared_baseline(conn))
        ev = evaluate_payload(cur["kind"], cur["payload"], baseline)
        stale = cc.stale_problem(conn, cur, tenant, brand)
        verdicts = cc.lineage_checks(conn, tenant, brand, cur.get("lineage") or [])
        after, w1 = cc.live_digest(conn, tenant, brand), cc.own_writes(conn, cc.LIVE_TABLES)
        writes = cc.writes_between(w0, w1)
        unchanged = before["digest"] == after["digest"]
        wrote = bool(writes) if writes is not None else not unchanged  # no counters: the strict digest decides
        replay = {"mode": "sandbox_replay", "writes_live_state": wrote, "own_writes": writes,
                  "base_proposal_id": str(cur["base_proposal_id"]) if cur.get("base_proposal_id") else None,
                  "stale": stale, "lineage": verdicts, "live_state_before": before, "live_state_after": after,
                  "live_state_unchanged": unchanged, "concurrent_change": not unchanged and not wrote}
        ev["replay"] = replay
        ev["replay_sha256"] = cc.sha({"payload_sha256": cur["payload_sha256"], "replay": replay,
                                      "result": {k: ev[k] for k in ("benchmark_sha256", "metrics", "checks", "passed")}})
        ev["evaluated_at"] = format_utc(datetime.now(timezone.utc))
        if wrote:  # never expected: the replay is read-only; nothing is kept (the transaction rolls back)
            raise ClientError(409, "REPLAY_NOT_ISOLATED", "the replay wrote live state; nothing was kept",
                              {"own_writes": writes})
        reasons = self._reasons(stale, verdicts)
        if reasons:  # STALE or POISONED: HELD (final) with the replay recorded as its evidence
            out = self._hold(conn, p, cur, "replay", reasons, verdicts,
                             ", evaluation=CAST(:e AS jsonb), evaluated_by=:ev, evaluated_at=now()",
                             {"e": json.dumps(ev), "ev": p.actor_id})
            return {**out, "replay_sha256": ev["replay_sha256"]}
        conn.execute(text("UPDATE learning_proposals SET status='EVALUATED', evaluation=CAST(:e AS jsonb),"
                          " evaluated_by=:a, evaluated_at=now() WHERE proposal_id=:p"),
                     {"e": json.dumps(ev), "a": p.actor_id, "p": cur["proposal_id"]})
        return {"status": "EVALUATED", "replay_sha256": ev["replay_sha256"]}

    def _shared_baseline(self, conn: Any) -> dict[str, float]:
        r = conn.execute(text("SELECT payload, payload_sha256 FROM learning_proposals WHERE tenant_id=:t AND"
                              " scope_level='shared' AND kind='retrieval_weighting' AND status='ACTIVE'"),
                         {"t": operator_tenant()}).first()
        if r is not None and _sha(r[0]) != r[1]:  # lane H: a version that fails its integrity check is never used
            return dict(DEFAULT_WEIGHTS)
        try:
            return check_weights((r[0] or {}).get("weights")) if r else dict(DEFAULT_WEIGHTS)
        except ValueError:
            return dict(DEFAULT_WEIGHTS)

    def approve(self, p: Principal, proposal_id: str, body: dict[str, Any]) -> dict[str, Any]:
        self._approver(p, body.get("scope_level", "brand"))
        return self._transition(signed_in(self.db, p), proposal_id, body, "approved")

    @staticmethod
    def _fault(r: dict[str, Any]) -> dict[str, Any]:
        if r.get("origin") != "self_heal":
            return {}
        return next((x for x in r.get("lineage") or [] if x.get("kind") == "self_heal_fault"), {})

    @classmethod
    def _people(cls, r: dict[str, Any]) -> list[tuple[str | None, bool]]:
        """Whose own work it is: the proposer and (lane H) the human who triggered the self-heal, each with whether the sign-in was
        recorded with the proposal."""
        fault = cls._fault(r)
        return [(r["proposed_by"], r.get("proposer_sign_in") is not None),
                (fault.get("triggered_by"), fault.get("triggered_by_user_sha256") is not None)]

    def _mine(self, conn: Any, p: Principal, tenant: str, people: Iterable[tuple[str | None, bool]]) -> frozenset[tuple[str, bool]]:
        """Which of ``people`` are this person. Without a recorded sign-in, an account that is not in the client's team list is looked
        for among the platform's own people. One question for a whole page, two when there is such an account."""
        named = {(a, stored) for a, stored in people if a}
        users = sign_ins(conn, tenant, {a for a, _ in named} | {p.actor_id})
        mine = among(p, {a for a, _ in named}, users)
        rest = {a for a, stored in named if not stored} - mine - users.keys()
        staff: frozenset[str] = frozenset()
        if rest and p.user_id is not None and tenant != operator_tenant():
            with self.db.scoped(operator_tenant()) as own:
                staff = own_accounts(own, operator_tenant(), p, rest)
        return frozenset((a, stored) for a, stored in named if a in mine or (not stored and a in staff))

    def _why_not(self, p: Principal, r: dict[str, Any], mine: Collection[tuple[str, bool]]) -> str | None:
        """Why this person may not approve the proposal (None: may): the list and the decision ask the same."""
        if r["status"] != "EVALUATED":
            return "NOT_OPEN"
        try:
            self._approver(p, r["scope_level"])
        except ClientError:
            return "ROLE"
        ev = r.get("evaluation") or {}
        return self._own(p, r, mine) or (None if ev.get("passed") and ev.get("replay_sha256") else "NOT_READY")

    @classmethod
    def _own(cls, p: Principal, r: dict[str, Any], mine: Collection[tuple[str, bool]]) -> str | None:
        proposer, trigger = cls._people(r)
        if proposer in mine or (p.user_id is not None and p.user_id == r.get("proposer_sign_in")):
            return "OWN_WORK"
        if trigger in mine or (p.user_id is not None and cls._fault(r).get("triggered_by_user_sha256") == _user_sha(p.user_id)):
            return "STARTED_REPAIR"
        return None

    def _do_approved(self, conn: Any, p: Principal, cur: dict[str, Any], body: dict[str, Any], tenant: str,
                     brand: str | None) -> dict[str, Any]:
        # the human identity is compared too: another actor id of the same person is still the proposer
        own = self._own(p, cur, self._mine(conn, p, tenant, self._people(cur)))
        if own is not None:  # lane H: nor the human who triggered the self-heal detection
            raise ClientError(403, SELF_APPROVAL, "the proposer cannot approve its own proposal" if own == "OWN_WORK" else
                              "the human who triggered a self-heal cannot approve its repair")
        if cur["status"] != "EVALUATED":
            raise ClientError(409, "EVALUATION_REQUIRED", "only an EVALUATED proposal can be approved")
        ev = cur.get("evaluation") or {}
        if not ev.get("passed"):
            raise ClientError(409, "EVALUATION_FAILED", "the synthetic evaluation did not pass every check")
        if not ev.get("replay_sha256"):  # an evaluation recorded before 0045 carries no sandbox replay
            raise ClientError(409, "REPLAY_REQUIRED", "evaluate again: the approval rechecks a sandbox replay")
        # the independent recheck: the stale and lineage checks run again, now, by the approving human
        stale = cc.stale_problem(conn, cur, tenant, brand)
        verdicts = cc.lineage_checks(conn, tenant, brand, cur.get("lineage") or [])
        reasons = self._reasons(stale, verdicts)
        if reasons:
            return self._hold(conn, p, cur, "recheck", reasons, verdicts)
        fault = next((x for x in cur.get("lineage") or [] if x.get("kind") == "self_heal_fault"), None)
        recheck = {"verifier": p.actor_id, "verifier_human": True,
                   "independent_of": [x for x in (cur["proposed_by"], (fault or {}).get("triggered_by")) if x],
                   "replay_sha256": ev["replay_sha256"], "base_proposal_id": cur.get("base_proposal_id"),
                   "checks": {"stale_base": "passed", "lineage": "passed", "evaluation": "passed"},
                   "lineage": verdicts, "rechecked_at": cc.now_utc(),
                   "method": "deterministic re-run of the stale-base and lineage checks, recorded by an independent"
                             " human approver (never the proposer, never an AI or system actor)"}
        conn.execute(text("UPDATE learning_proposals SET status='APPROVED', approved_by=:a, approved_by_user=:u,"
                          " approved_at=now(), recheck=CAST(:rc AS jsonb) WHERE proposal_id=:p"),
                     {"a": p.actor_id, "u": p.user_id, "rc": json.dumps(recheck), "p": cur["proposal_id"]})
        return {"status": "APPROVED", "replay_sha256": ev["replay_sha256"], "recheck_verifier": p.actor_id}

    def activate(self, p: Principal, proposal_id: str, body: dict[str, Any]) -> dict[str, Any]:
        self._approver(p, body.get("scope_level", "brand"))
        return self._transition(p, proposal_id, body, "activated")

    def _do_activated(self, conn: Any, p: Principal, cur: dict[str, Any], body: dict[str, Any], tenant: str,
                      brand: str | None) -> dict[str, Any]:
        if cur["status"] != "APPROVED":
            raise ClientError(409, "APPROVAL_REQUIRED", "only an APPROVED proposal can be activated")
        # Mission 41 lane H: promotion needs the recheck bound to the replay it approved, a base that is still the
        # ACTIVE version (else HELD: another version was promoted since) and inputs that are all still trusted (else
        # HELD: an input was quarantined, revoked or rejected after the recheck)
        rc, ev = cur.get("recheck") or {}, cur.get("evaluation") or {}
        if not rc.get("replay_sha256") or rc.get("replay_sha256") != ev.get("replay_sha256"):
            raise ClientError(409, "RECHECK_MISMATCH", "the independent recheck is not bound to this replay")
        stale = cc.stale_problem(conn, cur, tenant, brand)
        verdicts = cc.lineage_checks(conn, tenant, brand, cur.get("lineage") or [])
        if reasons := self._reasons(stale, verdicts):
            return self._hold(conn, p, cur, "promotion", reasons, verdicts)
        prev = conn.execute(text(
            "SELECT proposal_id FROM learning_proposals WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM :b AND"
            " kind=:k AND target_key=:tk AND status='ACTIVE' FOR UPDATE"),
            {"t": tenant, "b": brand, "k": cur["kind"], "tk": cur["target_key"]}).first()
        if prev is not None:
            conn.execute(text("UPDATE learning_proposals SET status='SUPERSEDED', superseded_at=now()"
                              " WHERE proposal_id=:p"), {"p": prev[0]})
        conn.execute(text("UPDATE learning_proposals SET status='ACTIVE', activated_by=:a, activated_at=now(),"
                          " previous_proposal_id=:prev WHERE proposal_id=:p"),
                     {"a": p.actor_id, "prev": prev[0] if prev else None, "p": cur["proposal_id"]})
        return {"status": "ACTIVE", "superseded": str(prev[0]) if prev else None}

    def rollback(self, p: Principal, proposal_id: str, body: dict[str, Any]) -> dict[str, Any]:
        self._approver(p, body.get("scope_level", "brand"))
        return self._transition(p, proposal_id, body, "rolled_back")

    def _do_rolled_back(self, conn: Any, p: Principal, cur: dict[str, Any], body: dict[str, Any], tenant: str,
                        brand: str | None) -> dict[str, Any]:
        reason = (body.get("reason") or "").strip()
        if len(reason) < 3:
            raise ClientError(422, "VALIDATION_FAILED", "a rollback reason (3-500 characters) is required")
        if cur["status"] != "ACTIVE":
            raise ClientError(409, "INVALID_STATE", "only the ACTIVE version can be rolled back")
        conn.execute(text("UPDATE learning_proposals SET status='ROLLED_BACK', rolled_back_by=:a, rolled_back_at=now(),"
                          " rollback_reason=:r WHERE proposal_id=:p"),
                     {"a": p.actor_id, "r": reason, "p": cur["proposal_id"]})
        restored = None
        # Mission 45 (QA501-Q07-03): the older version comes back only if everything it was built on still stands. Knowledge that
        # was withdrawn, quarantined or rejected in the meantime stays so; then the standard settings apply.
        prev = conn.execute(text("SELECT lineage FROM learning_proposals WHERE proposal_id=:p"), {"p": cur.get("previous_proposal_id")}).first()
        lost = [v["code"] for v in cc.lineage_checks(conn, tenant, brand, (prev[0] if prev else None) or []) if v["verdict"] == "held"]
        if prev and not lost:
            r = conn.execute(text("UPDATE learning_proposals SET status='ACTIVE' WHERE proposal_id=:p AND"
                                  " status='SUPERSEDED' RETURNING proposal_id"), {"p": cur["previous_proposal_id"]}
                             ).first()
            restored = str(r[0]) if r else None
        return {"status": "ROLLED_BACK", "restored": restored, **({"hold_codes": sorted(set(lost))} if lost else {})}

    def reject(self, p: Principal, proposal_id: str, body: dict[str, Any]) -> dict[str, Any]:
        self._approver(p, body.get("scope_level", "brand"))
        return self._transition(p, proposal_id, body, "rejected")

    def _do_rejected(self, conn: Any, p: Principal, cur: dict[str, Any], body: dict[str, Any], tenant: str,
                     brand: str | None) -> dict[str, Any]:
        if cur["status"] not in ("PROPOSED", "EVALUATED", "APPROVED"):
            raise ClientError(409, "INVALID_STATE", f"proposal is {cur['status']}")
        conn.execute(text("UPDATE learning_proposals SET status='REJECTED', rejected_by=:a, rejected_at=now(),"
                          " reject_reason=:r WHERE proposal_id=:p"),
                     {"a": p.actor_id, "r": (body.get("reason") or "")[:500] or None, "p": cur["proposal_id"]})
        return {"status": "REJECTED"}

    # ---- reuse the existing PROPOSED-only memory proposals --------------------------------------------------
    def from_memory_proposal(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        tenant = body.get("tenant_id") or p.scope.tenant_id
        brand = body["brand_id"]
        if not is_platform_admin(p):
            brand_principal(p, tenant, brand)
        mpid = uuid_or_422(body["memory_proposal_id"], "memory_proposal_id")
        with self.db.scoped(tenant, brand) as conn:
            mp = conn.execute(text("SELECT proposal_id, kind, title, evidence, status FROM memory_proposals WHERE"
                                   " proposal_id=:p AND tenant_id=:t AND brand_id=:b"),
                              {"p": mpid, "t": tenant, "b": brand}).mappings().first()
        if mp is None:
            raise ClientError(404, "NOT_FOUND", "memory proposal not found for this brand")
        if mp["kind"] not in ("reinforce_topic", "avoid_topic"):
            raise ClientError(422, "NOT_CONVERTIBLE", "only reinforce_topic / avoid_topic proposals seed a strategy")
        topic = str((mp["evidence"] or {}).get("topic") or mp["title"])[:120]
        slug = re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", topic.lower())).strip("_")[:36].strip("_") or "topic"
        if not slug[0].isalpha():
            slug = "t_" + slug
        if slug == "other":
            slug = "topic_other"
        share = 0.4 if mp["kind"] == "reinforce_topic" else 0.0
        payload = {"topic_mix": {slug: share, "other": round(1.0 - share, 6)},
                   "topic_preferences": {"reinforce" if mp["kind"] == "reinforce_topic" else "avoid": [topic]},
                   "notes": f"seeded from memory proposal {mpid} ({mp['kind']}); the memory proposal stays PROPOSED"}
        return self.create(p, {"scope_level": "brand", "tenant_id": tenant, "brand_id": brand, "kind": "strategy",
                               "target_key": "strategy:topic_preferences", "payload": payload,
                               "rationale": f"memory proposal: {mp['title']}"[:2000],
                               "source_memory_proposal_id": mpid})

    # ---- Mission 41 Lane G (journey finding 7): W16 / W18 output -> a strategy proposal ------------------------
    def from_execution_proposal(self, p: Principal, body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """A strategy proposal from an independently approved W16 metric report or W18 optimization proposal of the
        caller's own brand. Returns ``(proposal, created)``; a second request for the same execution returns the
        proposal that already cites it (``created`` False), whatever its status.

        Refusals: another client's or brand's execution (and an unknown id) 404 ``NOT_FOUND`` (RLS: absent); another
        workflow 422 ``NOT_CONVERTIBLE``; a W16/W18 without its report (HELD, insufficient evidence, failed) 409
        ``NOT_CONVERTIBLE``; a result not decided GO by its independent approver 409 ``SOURCE_NOT_APPROVED``.

        The proposed change (``topic_mix``, ``cadence_per_week``, ``notes``) is the human proposer's; the citation is
        deterministic. Nothing is applied: the proposal starts PROPOSED and goes through the synthetic evaluation, an
        independent human approval (never the proposer) and activation, with rollback. No cross-client learning: every
        read is under the caller's own (tenant, brand) RLS scope."""
        if is_client(p) or not (p.roles & PROPOSER_ROLES):
            raise ClientError(403, "FORBIDDEN", "an internal proposer role is required")
        tenant = body.get("tenant_id") or p.scope.tenant_id
        brand = body["brand_id"]
        if not is_platform_admin(p):
            brand_principal(p, tenant, brand)
        eid = uuid_or_422(body["execution_id"], "execution_id")
        with self.db.scoped(tenant, brand) as conn:
            ex = conn.execute(text(
                "SELECT execution_id, spec_workflow_id, status, result, approval_id FROM brain_executions"
                " WHERE execution_id=:e AND tenant_id=:t AND brand_id=:b"),
                {"e": eid, "t": tenant, "b": brand}).mappings().first()
            if ex is None:  # RLS: another client's or brand's execution is simply absent
                raise ClientError(404, "NOT_FOUND", "execution not found in this brand")
            wf, res = ex["spec_workflow_id"], dict(ex["result"] or {})
            if wf not in SOURCE_RESULTS:
                raise ClientError(422, "NOT_CONVERTIBLE", "only a W16 metric report or a W18 optimization proposal "
                                                          f"seeds a Learning Center proposal (this is {wf})")
            if res.get("kind") != SOURCE_RESULTS[wf] or res.get("insufficient_evidence") or not ex["approval_id"]:
                raise ClientError(409, "NOT_CONVERTIBLE", f"this {wf} execution has no usable {SOURCE_RESULTS[wf]} "
                                                          f"(status {ex['status']})")
            appr = conn.execute(text("SELECT approval_id, decision, approver_id FROM approvals WHERE approval_id=:a"),
                                {"a": ex["approval_id"]}).mappings().first()
            if appr is None or appr["decision"] != "GO":
                raise ClientError(409, "SOURCE_NOT_APPROVED", f"the {SOURCE_RESULTS[wf]} needs its independent GO "
                                  f"before it can seed a proposal (decision {(appr or {}).get('decision') or 'none'})")
            record = res.get("experiment_record") or {}
            if record.get("outcome") == "GUARDRAIL_BREACH":  # RC4 T059: such a change is never promoted
                raise ClientError(409, "GUARDRAIL_BREACH", "a guardrail got worse while the target improved: the change"
                                  " is held and teaches nothing", {"reasons": list(record.get("reasons") or [])[:6]})
            have = _citing(conn, tenant, brand, eid)
            if have is not None:  # idempotent (the inserting transaction re-checks under a lock)
                return self._present(conn, p, have)[0], False
            sources = _uuids(res.get("source_execution_ids"))[:20] if wf == "W18" else []
            measured = _uuids(r[0] for r in conn.execute(text(
                "SELECT DISTINCT result->'state'->'run'->>'execution_id' FROM brain_executions WHERE tenant_id=:t"
                " AND brand_id=:b AND objective->>'kind' = 'production_run_b9c'"
                " AND result->'state'->'w16'->>'execution_id' = ANY(CAST(:ids AS text[]))"
                " AND result->'state'->'run'->>'execution_id' IS NOT NULL LIMIT 20"),
                {"t": tenant, "b": brand, "ids": [eid, *sources]}))
            chain = _uuids([eid, *sources, *measured])  # the executions whose references are cited
            refs = [row(r) for r in conn.execute(text(
                "SELECT reference_id, execution_id, step_id, usage, level, item_ref, synthetic"
                " FROM knowledge_references WHERE tenant_id=:t AND brand_id=:b"
                " AND execution_id = ANY(CAST(:ids AS uuid[])) ORDER BY created_at, step_id, item_ref LIMIT 500"),
                {"t": tenant, "b": brand, "ids": chain}).mappings()]
        counts: dict[str, int] = {}
        for r in refs:
            counts[r["level"]] = counts.get(r["level"], 0) + 1
        verdict = res.get("verdict") if wf == "W16" else res.get("data_status")
        source = {
            "execution_id": eid, "workflow": wf, "result_kind": SOURCE_RESULTS[wf], "verdict": verdict,
            "evidence_synthetic_only": bool(res.get("evidence_synthetic_only")),
            "result_synthetic": bool(res.get("synthetic", True)),
            "window_start_at": res.get("window_start_at"), "window_end_at": res.get("window_end_at"),
            "approval": {"approval_id": str(appr["approval_id"]), "decision": appr["decision"],
                         "approver_id": appr["approver_id"]},
            "source_execution_ids": sources, "measured_content_execution_ids": measured,
            "knowledge_references": [{"reference_id": str(r["reference_id"]), "execution_id": str(r["execution_id"]),
                                      "step_id": r["step_id"], "usage": r["usage"], "level": r["level"],
                                      "item_ref": r["item_ref"], "synthetic": bool(r["synthetic"])}
                                     for r in refs[:MAX_CITED_REFERENCES]],
            "knowledge_reference_counts": counts, "knowledge_references_total": len(refs),
            "method": "deterministic citation of the recorded execution and its lineage (no model)"}
        label = ("synthetic observations only" if source["evidence_synthetic_only"] else
                 "caller-recorded observations" if wf == "W16" else "from its approved source report(s)")
        if source["result_synthetic"]:
            label += "; a sandbox result, never evidence"
        used = ("; knowledge references used: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
                if counts else "; no knowledge reference was recorded for it or the content it measured")
        rationale = (f"From {wf} {SOURCE_RESULTS[wf].replace('_', ' ')} {eid} ({'verdict' if wf == 'W16' else 'data'}"
                     f" {verdict}, {label}; independent decision {appr['decision']} by {appr['approver_id']}){used}.")
        note = (body.get("note") or "").strip()
        if note:
            rationale = f"{rationale} Proposer's note: {note}"[:2000]
        payload = {"topic_mix": body.get("topic_mix"), "cadence_per_week": body.get("cadence_per_week"),
                   "notes": body.get("notes"),
                   **{k: body[k] for k in ("format_mix", "hook_style", "brief_guidance", "language")
                      if body.get(k) is not None}}
        return self._create(p, {"scope_level": "brand", "tenant_id": tenant, "brand_id": brand, "kind": "strategy",
                                "target_key": FROM_EXECUTION_TARGET, "payload": payload, "rationale": rationale},
                            source)

    # ---- Mission 41 lane H: self-heal detection (RC4 QA501-Q09-02) --------------------------------------------
    def health_check(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        """Deterministic health of the ACTIVE version of one target. On a fault, open ONE bounded repair proposal
        (per faulty base) proposed by ``system:self-heal``: the newest earlier version that passes every check, or
        the code defaults. Nothing goes live: the repair follows replay -> independent recheck -> promotion, and
        the incident is CLOSED only when an independently rechecked repair is ACTIVE and healthy."""
        if is_client(p) or not (p.roles & PROPOSER_ROLES):
            raise ClientError(403, "FORBIDDEN", "an internal proposer role is required")
        scope_level = body.get("scope_level", "brand")
        tenant, brand = self._scope(p, scope_level, body.get("tenant_id"), body.get("brand_id"))
        kind = body.get("kind")
        if kind not in KINDS:
            raise ClientError(422, "VALIDATION_FAILED", "kind must be one of " + ", ".join(KINDS))
        target = body.get("target_key") or ("composer.weights" if kind == "retrieval_weighting" else "")
        if not _TARGET.match(target):
            raise ClientError(422, "VALIDATION_FAILED", "target_key must be a lowercase key (e.g. prompt:w12.brief)")
        created, repair, problems, note = False, None, [], None
        with self._tx(tenant, brand, platform=scope_level == "shared") as conn:
            if brand is not None and conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                                                  {"b": brand, "t": tenant}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            _target_lock(conn, tenant, brand, kind, target)  # one detection / promotion of a target at a time
            watched = cc.LIVE_TABLES + cc.AUTHORITY_TABLES
            auth_before, live_before = cc.authority_digest(conn, tenant), cc.live_digest(conn, tenant, brand)
            w0 = cc.own_writes(conn, watched)
            active = cc.current_active(conn, tenant, brand, kind, target)
            if active is None:
                incident = "NO_ACTIVE_VERSION"
                note = "no ACTIVE version: the code defaults apply; nothing to check"
            else:
                problems = cc.health_problems(kind, active, HEALTH_BASELINE)
                repairs = [row(r) for r in conn.execute(text(
                    f"SELECT {COLS}, {SIGN_IN} FROM learning_proposals WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM :b"
                    " AND kind=:k AND target_key=:tk AND origin='self_heal' AND base_proposal_id=:base"
                    " ORDER BY version"), {"t": tenant, "b": brand, "k": kind, "tk": target,
                                           "base": active["proposal_id"]}).mappings()]
                if not problems:
                    rc = conn.execute(text("SELECT recheck FROM learning_proposals WHERE proposal_id=:p"),
                                      {"p": active["proposal_id"]}).scalar()
                    incident = "CLOSED" if active.get("origin") == "self_heal" and rc else "HEALTHY"
                    if incident == "CLOSED":
                        note = (f"the self-heal repair is ACTIVE, healthy and was independently rechecked by"
                                f" {rc.get('verifier')}")
                else:
                    open_ = next((r for r in repairs if r["status"] in OPEN_STATUSES), None)
                    if open_ is not None:
                        incident, repair = "REPAIR_PROPOSED", open_
                    elif repairs:
                        incident = "OPEN"
                        note = (f"the repair for this fault is {repairs[-1]['status']}: a human proposal is required"
                                " (no second automatic repair)")
                    else:
                        plan = cc.plan_repair(conn, kind, active, HEALTH_BASELINE)
                        if plan.payload is None:
                            incident = "OPEN"
                            note = "no healthy earlier version and no code defaults: a human proposal is required"
                        else:
                            fault = {"kind": "self_heal_fault", "id": None,
                                     "faults": [x["code"] for x in problems],
                                     "active_proposal_id": str(active["proposal_id"]),
                                     "active_version": int(active["version"]),
                                     "triggered_by": p.actor_id,
                                     "triggered_by_user_sha256": _user_sha(p.user_id) if p.user_id else None,
                                     "detected_at": cc.now_utc()}
                            pid = self._insert(
                                conn, tenant=tenant, brand=brand, scope_level=scope_level, node=None, kind=kind,
                                target=target, payload=validate_payload(kind, plan.payload),
                                rationale=(f"bounded self-heal repair of version {active['version']}"
                                           f" ({', '.join(x['code'] for x in problems)}): restores "
                                           f"{plan.source['kind']}"
                                           + (f" {plan.source['id']}" if plan.source.get("id") else "")),
                                actor=cc.SELF_HEAL_ACTOR, user=None, source_mp=None, origin="self_heal",
                                lineage=[fault, plan.source], corrects=None)
                            audit_event(conn, self.settings, tenant=tenant, actor=cc.SELF_HEAL_ACTOR,
                                        event_type="learning.self_heal_repair_proposed", ref=pid, brand=brand,
                                        detail={"proposal_id": pid, "faults": fault["faults"],
                                                "active_proposal_id": fault["active_proposal_id"],
                                                "source": plan.source, "triggered_by": p.actor_id})
                            created, incident = True, "REPAIR_PROPOSED"
                            repair = row(conn.execute(text(f"SELECT {COLS}, {SIGN_IN} FROM learning_proposals WHERE"
                                                           " proposal_id=:p"), {"p": pid}).mappings().one())
            w1 = cc.own_writes(conn, watched)
            auth_after, live_after = cc.authority_digest(conn, tenant), cc.live_digest(conn, tenant, brand)
            writes = cc.writes_between(w0, w1)
            live_same, auth_same = live_after["digest"] == live_before["digest"], auth_after == auth_before
            # the only write allowed: the one PROPOSED repair row (its audit row is in audit_log, not watched)
            allowed = {"learning_proposals": {"inserted": 1, "updated": 0, "deleted": 0}} if created else {}
            shown = self._present(conn, p, repair)[0] if repair else None
            wrote = writes != allowed if writes is not None else not (live_same and auth_same)
            if wrote:  # never expected: nothing is kept (the transaction rolls back, the repair row included)
                raise ClientError(409, "SELF_HEAL_NOT_ISOLATED", "the self-heal wrote live state or authority;"
                                  " nothing was kept", {"own_writes": writes})
        return {"scope_level": scope_level, "tenant_id": tenant, "brand_id": brand, "kind": kind,
                "target_key": target, "incident": incident, "note": note,
                "active_proposal_id": str(active["proposal_id"]) if active else None,
                "active_version": int(active["version"]) if active else None,
                "problems": problems, "repair": shown, "repair_created": created,
                "isolation": {"live_state_unchanged": live_same, "authority_unchanged": auth_same,
                              "concurrent_change": not (live_same and auth_same),
                              "live_state_sha256": live_after["digest"], "authority_sha256": auth_after,
                              "own_writes": writes,
                              "writes": (["learning_proposals: one PROPOSED repair row", "audit_log: one row"]
                                         if created else []),
                              "live_patch_applied": False},
                "checked_at": cc.now_utc(), "label": "deterministic health check; a repair is a proposal only"}


HEALTH_BASELINE = dict(DEFAULT_WEIGHTS)  # the benchmark floor of a stored version: the code defaults


__all__ = ["BENCHMARK", "BENCHMARK_ID", "FROM_EXECUTION_TARGET", "HEALTH_BASELINE", "KINDS", "LearningCenter",
           "SOURCE_RESULTS", "active_weights", "benchmark_sha256", "evaluate_payload", "validate_payload"]

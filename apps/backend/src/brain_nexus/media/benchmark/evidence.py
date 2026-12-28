"""Per-deliverable benchmark evidence records (Mission 41 Lane E, operator-approved beyond RC4).

One record per provider sample and per deliverable of a benchmark run (of a real run: per piece, ``pieces``, with every
order it placed), with every field the
benchmark evidence requires, assembled READ-ONLY from the authoritative tables (no migration, no copy):

* the run's Central Brain execution (``brain_executions``: plan, step views) and the definition;
* content identity: the Content Command Center view of the production run (``core.content_items.ContentCenter``);
* client / brand: ``tenants`` + ``brands``;
* research evidence: the approved knowledge items the copy is derived from + the stored brief's research block;
* creative brief: ``creative_briefs``; quality + revision history: ``creative_qc_reports`` (append-only);
* provider, request/job id, usage, reconciled cost: ``provider_requests`` + ``staging_usage_records``;
* asset hash, store identity, technical metadata, preview availability: ``media_assets`` +
  ``media_storage_objects`` through ``media.artifacts.access_state`` (the authorized media-proxy rule).

A field without a real value reads ``not reported (mock provider)`` in a mock run (``not reported`` in a live run),
never zero. Human acceptance is always ``PENDING``: code never records it. A synthetic record is never evidence of a
real run (``evidence_class``)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from brain_nexus.core.contracts import format_utc
from brain_nexus.media.benchmark import LABEL, NOT_REPORTED_MOCK
from brain_nexus.media.benchmark.definition import definition
from brain_nexus.media.benchmark.pieces import BY_ID, SAMPLE_ID

NOT_REPORTED = "not reported"
NOT_APPLICABLE = "not applicable"


def _nr(mock: bool, why: str | None = None) -> str:
    base = NOT_REPORTED_MOCK if mock else NOT_REPORTED
    return f"{base}: {why}" if why else base


def _preview(svc: Any, t: str, b: str, sha: str | None, mock: bool) -> dict[str, Any]:
    from brain_nexus.media import artifacts as art

    if not sha:
        return {"available": False, "reason": _nr(mock, "no stored output")}
    try:
        a = art.access_state(svc.db, t, b, sha)
    except art.AccessRefused as e:
        return {"available": False, "reason": f"{e.code}: {e.message}"[:200], "asset_sha256": sha}
    return {"available": True, "asset_sha256": sha, "mime_type": a.get("mime_type"),
            "path": f"/sandbox/v1/creative/assets/{sha}/preview?brand_id={b}",
            "access": "authorized media proxy (scope + lifecycle + revocation re-checked per read)",
            "synthetic": bool(a.get("synthetic")), "_asset": a}


def _store_identity(prev: dict[str, Any], mock: bool, backend: str) -> dict[str, Any] | str:
    a = prev.get("_asset") or {}
    obj = a.get("storage_object")
    if obj:
        return {"provider": obj.get("provider"), "public_id": obj.get("public_id"), "version": obj.get("version"),
                "resource_type": obj.get("resource_type"), "delivery_type": obj.get("delivery_type"),
                "note": "identity = public id + version (a delivery URL is short-lived and never stored)"}
    if not a:
        return _nr(mock, "no registered output")
    return _nr(mock, f"stored on the {a.get('backend') or backend} media store (Cloudinary not selected)")


def _technical(a: dict[str, Any] | None, mock: bool) -> dict[str, Any] | str:
    if not a:
        return _nr(mock, "no registered output")
    return {k: a.get(k) for k in ("mime_type", "byte_size", "width", "height", "duration_ms", "license_status",
                                  "rights_status", "state")}


def _provider_rows(svc: Any, t: str, b: str, key: str | None) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    if not key:
        return None, []
    with svc.db.scoped(t, b) as conn:
        pr = conn.execute(text(
            "SELECT request_id, provider_id, operation, model_id, state, charge_status, attempts, error_kind,"
            " provider_request_ref, input_units, output_units, cost_microcredits, synthetic, created_at"
            " FROM provider_requests WHERE tenant_id=:t AND idempotency_key=:k"), {"t": t, "k": key}).mappings().first()
        us = conn.execute(text(
            "SELECT seq, kind, estimate_microcredits, cost_microcredits, cost_status, charge_status,"
            " variance_microcredits, reason, actor_id, evidence_ref, synthetic, created_at FROM staging_usage_records"
            " WHERE tenant_id=:t AND request_key=:k ORDER BY seq"), {"t": t, "k": key}).mappings().all()
    return (dict(pr) if pr else None), [dict(u) for u in us]


def _usage(pr: dict[str, Any] | None, usage: list[dict[str, Any]], mock: bool) -> tuple[Any, Any, Any]:
    """(provider request id, usage, reconciled cost). A synthetic row never reports a real value."""
    if pr is None:
        return _nr(mock, "no provider request"), _nr(mock, "no provider request"), _nr(mock, "no provider request")
    if pr["synthetic"]:
        return NOT_REPORTED_MOCK, NOT_REPORTED_MOCK, NOT_REPORTED_MOCK
    ref = pr["provider_request_ref"] or NOT_REPORTED
    u = {"input_units": pr["input_units"], "output_units": pr["output_units"], "state": pr["state"],
         "charge_status": pr["charge_status"], "attempts": int(pr["attempts"])}
    rec = [x for x in usage if x["kind"] in ("SETTLED", "RECONCILED", "CORRECTION")]
    if pr["state"] == "UNCERTAIN":
        cost: Any = {"status": "RECONCILIATION_REQUIRED", "note": "the billing approver reconciles with provider "
                                                                   "evidence; never retried"}
    elif rec:
        last = rec[-1]
        cost = {"status": last["kind"], "cost_microcredits": last["cost_microcredits"],
                "cost_status": last["cost_status"], "variance_microcredits": last["variance_microcredits"],
                "evidence_ref": last["evidence_ref"]}
    elif pr["cost_microcredits"] is not None:
        cost = {"status": "PROVIDER_REPORTED_NOT_RECONCILED", "cost_microcredits": pr["cost_microcredits"]}
    else:
        cost = NOT_REPORTED
    return ref, u, cost


def _ledger(usage: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"seq": int(x["seq"]), "kind": x["kind"], "estimate_microcredits": x["estimate_microcredits"],
             "cost_microcredits": x["cost_microcredits"], "charge_status": x["charge_status"],
             "synthetic": bool(x["synthetic"])} for x in usage][:20]


def _brief_row(svc: Any, t: str, b: str, brief_id: str | None) -> dict[str, Any] | None:
    if not brief_id:
        return None
    with svc.db.scoped(t, b) as conn:
        r = conn.execute(text(
            "SELECT brief_id, batch_id, format_key, platform, topic_key, layout_family, brief_sha256, status,"
            " synthetic, brief->'research_base' AS research, brief->'evidence' AS evidence"
            " FROM creative_briefs WHERE tenant_id=:t AND brand_id=:b AND brief_id=:i"),
            {"t": t, "b": b, "i": brief_id}).mappings().first()
    return dict(r) if r else None


def _qc_rows(svc: Any, t: str, b: str, brief_id: str | None) -> list[dict[str, Any]]:
    if not brief_id:
        return []
    with svc.db.scoped(t, b) as conn:
        rows = conn.execute(text(
            "SELECT report_id, verdict, score, attempts, synthetic, human_acceptance, created_by, created_at,"
            " report->'repair'->>'kind' AS repair_kind, report->'qc'->'reasons' AS reasons"
            " FROM creative_qc_reports WHERE tenant_id=:t AND brand_id=:b AND brief_id=:i"
            " ORDER BY created_at, report_id"), {"t": t, "b": b, "i": brief_id}).mappings().all()
    return [{"report_id": r["report_id"], "verdict": r["verdict"],
             "score": float(r["score"]) if r["score"] is not None else None, "attempts": int(r["attempts"]),
             "kind": r["repair_kind"] or "production", "synthetic": bool(r["synthetic"]),
             "human_acceptance": "PENDING", "created_at": format_utc(r["created_at"]),
             "reasons": list(r["reasons"] or [])[:3]} for r in rows]


def _content(svc: Any, p: Any, t: str, content_id: str | None, mock: bool) -> dict[str, Any] | str:
    from brain_nexus.core.content_items import ContentCenter, ContentError

    if not content_id:
        return _nr(mock, "no production run (content identity) was created")
    try:
        c = ContentCenter(svc.db, svc.settings).get(p, content_id, tenant_id=t)
    except ContentError as e:
        return f"{NOT_REPORTED}: {e.code}"
    return {"content_id": content_id, "title": c.get("title"), "status": c.get("selected_status"),
            "status_reason": str(c.get("selected_status_reason") or "")[:240], "versions": len(c.get("versions") or []),
            "knowledge_references": c.get("knowledge_references"), "live_publishing": c.get("live_publishing"),
            "view": f"/content?item={content_id}"}


def _names(svc: Any, t: str, b: str) -> dict[str, Any]:
    with svc.db.scoped(t, b) as conn:
        tn = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"),
                          {"t": t}).scalar()
        bn = conn.execute(text("SELECT name FROM brands WHERE tenant_id=:t AND brand_id=:b"),
                          {"t": t, "b": b}).scalar()
    return {"tenant_id": t, "client_name": tn, "brand_id": b, "brand_name": bn}


def build(svc: Any, p: Any, run: dict[str, Any]) -> dict[str, Any]:
    """Evidence of one benchmark run view (``BenchmarkRunner.view``), in the caller's scope."""
    d = definition()
    t, b = run["tenant_id"], run["brand_id"]
    mock = run.get("mode") != "live"
    plan = run.get("plan") or {}
    providers = plan.get("providers") or {}
    backend = str(plan.get("media_store") or "local")
    client = _names(svc, t, b)
    items: list[dict[str, Any]] = []
    for s in run.get("samples") or []:
        sid = s.get("sample_id")
        speech = sid == SAMPLE_ID  # the Hindi speech of a real run; otherwise a synthetic sample of a mock run
        sd = None if speech else d.sample(str(sid))
        did = None if sd is None else sd.deliverable_id
        clip = s.get("op") == "presenter"
        primary = s.get("primary_sha256") or s.get("asset_sha256") or next((a.get("sha256") for a in s.get("assets") or []), None)
        prev = _preview(svc, t, b, primary, mock)
        pr, usage = _provider_rows(svc, t, b, s.get("request_key"))
        ref, use, cost = _usage(pr, usage, mock)
        a = prev.get("_asset")
        items.append({
            "item_id": sid, "kind": "sample", "deliverable_id": s.get("deliverable_id"), "op": s.get("op"),
            "title": s.get("title") if sd is None else sd.note[:160], "client": client,
            "content_identity": f"{NOT_APPLICABLE}: a provider sample" + (f" of {did} (its content identity is the "
                                "deliverable's production run)" if did else ", not a finished piece"),
            "research_evidence": {"approved_knowledge": list(d.deliverable(did).knowledge_refs) if did else [], "source": "the approved brand knowledge the sample text is "
                                                             "derived from (no market data, no invented number)"},
            "creative_brief": f"{NOT_APPLICABLE}: the sample text is fixed by the versioned definition "
                              f"({d.version})",
            "provider": {"provider_id": s.get("provider_id"), "model_id": s.get("model_id") or (
                pr or {}).get("model_id") or _nr(mock), "role": "narration" if sd is None else sd.role},
            "generation_status": s.get("status"), "generation_reason": str(s.get("reason") or "")[:240],
            "provider_request_id": ref,
            "provider_job_id": ref if clip else NOT_APPLICABLE,
            "gateway_request_id": s.get("request_id") or _nr(mock, "not sent"),
            "usage": use, "reconciled_cost": cost, "ledger": _ledger(usage),
            "asset_sha256": primary or _nr(mock, "no stored output"),
            "cloudinary_asset_id": _store_identity(prev, mock, backend),
            "technical_validation": (s.get("validation") if s.get("op") == "composed_video" and s.get("validation")
                                     else _technical(a, mock)),
            "quality_assessment": (f"{NOT_APPLICABLE}: provider samples are checked by the composition (L4) and "
                                   "the deliverables' QC") if sid != "L4" else {
                "status": s.get("status"), "validation": s.get("validation"),
                "note": "composer validation (decode, frame, duration, captions); the presenter Short D10 is QC'd "
                        "as a deliverable"},
            "revision_history": [],
            "dashboard_preview": {k: v for k, v in prev.items() if k != "_asset"},
            "human_acceptance": "PENDING", "synthetic": bool(s.get("synthetic", True)),
            "evidence_class": "SYNTHETIC (mock provider): never real evidence" if s.get("synthetic", True) else
            _nr(False, "no file was made") if not primary else "REAL provider output: pending reconciliation review and independent human acceptance"})
    for v in run.get("deliverables") or []:
        did = v.get("deliverable_id")
        dl = d.deliverable(did) if mock else BY_ID[str(did)]
        br = v.get("brief") or {}
        row = _brief_row(svc, t, b, br.get("brief_id"))
        hist = _qc_rows(svc, t, b, br.get("brief_id"))
        primary = v.get("primary_sha256")
        prev = _preview(svc, t, b, primary, mock)
        a = prev.get("_asset")
        content = v.get("content") or {}
        ci = _content(svc, p, t, content.get("content_id"), mock) if content.get("content_id") else \
            _nr(mock, content.get("error_code") or "no production run")
        tech = [c for c in v.get("failed_checks") or [] if c.get("criterion") == "technical_platform"]
        crit = {c.get("key"): c for c in v.get("criteria") or []}
        items.append({
            "item_id": did, "kind": "deliverable", "deliverable_id": did, "op": dl.category, "title": dl.title,
            "client": client,
            "content_identity": ci,
            "production_run": {k: content.get(k) for k in ("production_run_id", "status", "run_status",
                                                           "workflow_id", "held_stages", "shared_with")},
            "research_evidence": {
                "approved_knowledge": list(dl.knowledge_refs if mock else dl.knowledge),
                "script_sources": (v.get("script") or {}).get("sources") or [],
                "brief_research": (row or {}).get("research") or _nr(mock, "the brief stored no research block"),
                "brief_evidence_refs": [{k: e.get(k) for k in ("kind", "ref_id", "title", "synthetic", "used_for")}
                                        for e in ((row or {}).get("evidence") or []) if isinstance(e, dict)][:12],
                "knowledge_references_used_by_run": ci.get("knowledge_references") if isinstance(ci, dict) and
                ci.get("knowledge_references") is not None else _nr(mock, "the run recorded no knowledge count")},
            "creative_brief": {k: (row or {}).get(k) for k in ("brief_id", "batch_id", "brief_sha256", "layout_family",
                                                               "status", "topic_key")} if row else
            _nr(mock, v.get("error_code") or "no brief"),
            "provider": {"orders": v.get("orders") or [], "script": v.get("script")} if not mock else {"steps": [{"step": st.step, "provider_id": providers.get(st.role) if st.role in providers
                                    else ("local" if st.role in ("local", "copy", "qc") else st.role)}
                                   for st in dl.steps], "advisory": v.get("advisory")},
            "missing_assets": v.get("missing_assets") or [],
            "generation_status": v.get("status"),
            "provider_request_id": NOT_REPORTED_MOCK if mock else _nr(False, "see the deliverable's provider steps"),
            "provider_job_id": NOT_REPORTED_MOCK if mock else NOT_REPORTED,
            "usage": NOT_REPORTED_MOCK if mock else NOT_REPORTED,
            "reconciled_cost": NOT_REPORTED_MOCK if mock else NOT_REPORTED,
            "asset_sha256": primary or _nr(mock, "no stored output"),
            "cloudinary_asset_id": _store_identity(prev, mock, backend),
            "technical_validation": {"criterion_score": (crit.get("technical_platform") or {}).get("score"),
                                     "failed_checks": tech[:6], "asset": _technical(a, mock)},
            "quality_assessment": {"report_id": v.get("report_id"), "verdict": v.get("verdict"),
                                   "score": v.get("score"), "pass_score": v.get("pass_score"),
                                   "criteria": v.get("criteria") or [], "mandatory_holds": v.get("mandatory_holds"),
                                   "reasons": v.get("qc_reasons")} if v.get("report_id") else
            {"verdict": v.get("verdict"), "validation": v.get("validation"),
             "note": "a composed video: decode, frame, duration and captions are checked; a person judges the rest"}
            if v.get("validation") else
            _nr(mock, v.get("error_code") or "no QC report"),
            "revision_history": hist, "repair": v.get("repair"),
            "dashboard_preview": {k: x for k, x in prev.items() if k != "_asset"},
            "human_acceptance": "PENDING", "synthetic": bool(v.get("synthetic", True)),
            "evidence_class": "SYNTHETIC (mock provider): never real evidence" if v.get("synthetic", True) else
            "pending independent human acceptance"})
    return {"label": LABEL, "run_id": run["run_id"], "stage": run.get("stage"), "mode": run.get("mode"),
            "status": run.get("status"), "definition_sha256": run.get("definition_sha256"),
            "definition_version": run.get("definition_version"), "items": items,
            "not_reported": NOT_REPORTED_MOCK if mock else NOT_REPORTED, "human_acceptance": "PENDING",
            "publish": "BLOCKED", "synthetic": mock,
            "note": "assembled read-only from the authoritative tables; a synthetic record never satisfies a gate"}


__all__ = ["NOT_APPLICABLE", "NOT_REPORTED", "build"]

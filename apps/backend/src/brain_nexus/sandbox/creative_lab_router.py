"""/sandbox/v1/creative/lab: structured creative briefs, the Creative DNA library, professional composition, the QC
rubric and bounded repair (Mission 41 Lane C, operator-approved beyond RC4: OP-07, OP-11, OP-13, OP-16; sandbox,
pre-T00).

Internal principals only (a client principal is refused by ``svc.principal``); every call is brand scoped and every
row sits under FORCE RLS; writes need the publisher or brand_editor role and an executable client. Providers are the
mock provider through the provider gateway only; every output is SYNTHETIC. Nothing is published
(``publish: BLOCKED``), approved (``approval_effect: NONE``) or accepted: a QC pass reads
``QC_PASSED_PENDING_HUMAN_REVIEW`` and ``human_acceptance`` is always ``NOT_ACCEPTED`` (human acceptance is a separate,
independent step this lane never records).

* ``GET  /formats``                    creative formats per platform (a disabled platform is listed as refused),
                                       playbook topics, verified calculation kinds, the rubric and the repair limits
* ``POST /briefs``                     one batch (1..12 items) of structured briefs (``bn.creative_brief.v2``):
                                       research evidence from the intelligence hub and Creative DNA hints (ACTIVE
                                       profiles only) when present; stored append-only
* ``GET  /briefs`` · ``/briefs/{id}``  stored briefs (digest re-verified on read) with their latest QC verdict
* ``POST /dna/analyze``                Creative DNA profiles from the brand's ELIGIBLE references (stored metadata
                                       only; no fetch)
* ``GET  /dna``                        the library with each profile's read-time status (revocation wins)
* ``POST /productions``                render one brief (``media.creative.produce``; in-process in dev, a
                                       ``creative_render`` media job in queue mode), register every output in
                                       ``media_assets``, run QC (+ the mock AI evaluation, advisory, weight 0), store
                                       the report
* ``GET  /qc`` · ``/qc/{id}``          QC reports (digest re-verified on read) with the brief's report history
* ``POST /qc/{id}/repair``             bounded, component-first repair of a REPAIR_REQUIRED report: per ITEM at most
                                       ``repair.MAX_ATTEMPTS`` attempts and ``repair.BUDGET_UNITS`` render units,
                                       reserved before each attempt; HELD when the quality stays unacceptable

Media bytes go through the configured media store (local, S3 or Cloudinary behind its activation records); previews
use ``GET /sandbox/v1/creative/assets/{sha}/preview`` (registered, authorized assets only).
"""

from __future__ import annotations

import json
import re
import threading
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import text

from brain_nexus.agents.central_brain import intelligence_hub
from brain_nexus.core import brand_basics
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.core.contracts import format_utc, utc_now_ms
from brain_nexus.core.service_names import ServiceId
from brain_nexus.media import asset_roles
from brain_nexus.media.creative.brief import Background, SceneDirection
from brain_nexus.media.creative.dataset import DataRequest
from brain_nexus.media.creative.qc import CreativeQcReport
from brain_nexus.media.creative.repair import NewAssetRequest
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
LABEL = "Mission 41 Lane C (operator-approved beyond RC4)"
BRIEF_ID = r"^bf-[0-9a-f]{16}$"
BATCH_ID = r"^bt-[0-9a-f]{16}$"
REPORT_ID = r"^qc-[0-9a-f]{16}$"
Aspect = Literal["1:1", "4:5", "9:16", "16:9"]
VerdictName = Literal["QC_PASSED_PENDING_HUMAN_REVIEW", "REPAIR_REQUIRED", "HELD"]


# ---- request bodies -------------------------------------------------------------------------------------------
class CreativeLabCopy(BaseModel):
    """Caller copy (an approved script); checked by the same compliance rules and claim ledger as the playbook."""
    model_config = ConfigDict(extra="forbid")
    script_ref: str = Field(min_length=1, max_length=120)
    headline: str = Field(default="", max_length=140)
    highlight: str = Field(default="", max_length=60)
    hook: str = Field(default="", max_length=160)
    key_message: str = Field(default="", max_length=240)
    points: list[str] = Field(default_factory=list, max_length=8)
    myth: str = Field(default="", max_length=160)
    fact: str = Field(default="", max_length=200)
    takeaway: str = Field(default="", max_length=160)
    exact: bool = Field(default=False, description="a finished script: only these words, no sandbox playbook text")
    pictures: list[Annotated[str, Field(min_length=8, max_length=300)]] = Field(
        default_factory=list, max_length=10, description="what each scene's picture shows: opening, one per point, closing")
    sources: list[str] = Field(default_factory=list, max_length=3,
                               description="names of the sources the script rests on (shown on the page)")
    place: str = Field(default="", max_length=300, description="the one place the piece plays in, in English")
    scenes: list[SceneDirection] = Field(default_factory=list, max_length=10,
                                         description="what carries each scene: opening, one per point, closing")
    background: Background = Field(default="auto", description="what stands behind the presenter and the words")


class CreativeLabItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(min_length=3, max_length=120)
    topic_key: str | None = Field(default=None, max_length=40)
    format_key: str = Field(min_length=3, max_length=40)
    platform: Literal["youtube", "whatsapp"]
    aspect: Aspect | None = None
    units: int | None = Field(default=None, ge=1, le=24)
    calc_kind: str | None = Field(default=None, max_length=40)
    calc_inputs: dict[str, float] | None = Field(default=None, max_length=8)
    copy_override: CreativeLabCopy | None = None
    artwork_led: bool = Field(default=False, description="use a layout that shows the picture large")
    category: Literal["finance", "education", "technology", "healthcare", "real_estate", "general"] | None = Field(
        default=None, description="decides the notice on every page (empty: the industry of the brand's primary niche);"
                                  " financial words bring the finance rules back")
    dataset: DataRequest | None = Field(default=None, description="supplied figures with their source and date")
    language: Literal["en", "hi"] = Field(default="en", description="language of the piece; Hindi needs its own copy "
                                                                   "(copy_override), nothing is translated")


_INDUSTRY = (("financ", "finance"), ("educat", "education"), ("tech", "technology"), ("health", "healthcare"),
             ("medic", "healthcare"), ("real estate", "real_estate"), ("property", "real_estate"))


def brand_category(db: Any, tenant: str, brand: str) -> str:
    """The subject area of a brand: the industry its primary niche belongs to. A brand without a niche gets the finance
    rules, the strictest ones."""
    with db.scoped(tenant, brand) as conn:
        name = conn.execute(text(
            "WITH RECURSIVE up AS (SELECT n.node_id, n.parent_id, n.name, 0 AS d FROM taxonomy_nodes n WHERE n.node_id ="
            " (SELECT s.node_id FROM brand_niche_selections s WHERE s.tenant_id=:t AND s.brand_id=:b AND"
            " s.status='active' ORDER BY s.is_primary DESC, s.selected_at LIMIT 1)"
            " UNION ALL SELECT n.node_id, n.parent_id, n.name, up.d + 1 FROM up JOIN taxonomy_nodes n"
            " ON n.node_id = up.parent_id WHERE up.d < 10) SELECT name FROM up WHERE parent_id IS NULL LIMIT 1"),
            {"t": tenant, "b": brand}).scalar()
    if not name:
        return "finance"
    return next((c for word, c in _INDUSTRY if word in str(name).lower()), "general")


class CreativeLabBatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = Field(default=None, max_length=128)
    seed: str = Field(min_length=1, max_length=80)
    items: list[CreativeLabItem] = Field(min_length=1, max_length=12)
    use_research: bool = True
    use_dna: bool = True
    use_references: bool = True


class CreativeLabDnaBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = Field(default=None, max_length=128)
    limit: int = Field(default=40, ge=1, le=200)


class CreativeLabProviderMedia(BaseModel):
    """Stored provider media to use instead of the sandbox placeholders (Mission 42). Only this brand's own assets with
    a recorded successful provider request are accepted; nothing is generated or paid for by this request."""

    model_config = ConfigDict(extra="forbid")
    artwork_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$", description="one picture for the "
                                                                                              "whole piece")
    artwork: dict[str, str] = Field(default_factory=dict, max_length=24, description="unit id -> its own picture")
    narration: dict[str, str] = Field(default_factory=dict, max_length=24, description="unit id -> speech asset")
    presenter: dict[str, str] = Field(default_factory=dict, max_length=24, description="unit id -> avatar clip")
    b_roll: dict[str, str] = Field(default_factory=dict, max_length=24, description="unit id -> generated scene")
    motion: dict[str, str] = Field(default_factory=dict, max_length=24, description="unit id -> motion graphic")

    @field_validator("artwork", "narration", "presenter", "b_roll", "motion")
    @classmethod
    def _refs(cls, v: dict[str, str]) -> dict[str, str]:
        if any(not re.fullmatch(r"u[0-9]{2}", k) or not re.fullmatch(r"[0-9a-f]{64}", x) for k, x in v.items()):
            raise ValueError("maps a unit id (u01..) to a sha256 hex digest")
        return v

    def wanted(self) -> list[tuple[str, str | None, str]]:
        art: list[tuple[str, str | None, str]] = [("artwork", None, self.artwork_sha256)] if self.artwork_sha256 else []
        return [*art, *(("artwork", u, s) for u, s in sorted(self.artwork.items())),
                *(("narration", u, s) for u, s in sorted(self.narration.items())),
                *((role, u, s) for role in ("presenter", "b_roll", "motion") for u, s in sorted(getattr(self, role).items()))]


class CreativeLabProviderAsset(BaseModel):
    asset_sha256: str
    role: Literal["artwork", "narration", "presenter"]
    mime_type: str
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    label: str
    provider_id: ServiceId
    model_id: ServiceId | None = None
    receipt: str  # the recorded successful provider request
    license_status: str  # as stored: a provider licence is UNKNOWN; the human decision is ``rights``
    rights: Literal["UNDECIDED", "CLEARED", "RESTRICTED", "REVOKED"]
    rights_uses: list[str]
    rights_expires_at: str | None = None
    created_at: str


class CreativeLabProviderMediaList(BaseModel):
    label: str
    items: list[CreativeLabProviderAsset]


class CreativeLabProductionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = Field(default=None, max_length=128)
    brief_id: str = Field(pattern=BRIEF_ID)
    aspects: list[Aspect] = Field(default_factory=list, max_length=4)
    scale: int = Field(default=1, ge=1, le=4, description="1 = platform size; 2..4 = preview at 1/scale (QC holds "
                                                         "a preview as not deliverable)")
    burn_in: bool = True
    request_artwork: bool = True
    ai_advisory: bool = True
    provider_media: CreativeLabProviderMedia | None = None
    require_real: bool = Field(default=False, description="no stand-in: a missing picture, speech or clip refuses the "
                                                          "piece with REAL_ASSET_MISSING and nothing is rendered")


class CreativeLabRepairBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = Field(default=None, max_length=128)
    ai_advisory: bool = True


# ---- responses ------------------------------------------------------------------------------------------------
class CreativeLabFormatsOut(BaseModel):
    label: str
    formats: list[dict[str, Any]]
    refused: list[dict[str, str]]
    topics: list[dict[str, Any]]
    calculations: list[str]
    rubric: list[dict[str, Any]]
    mandatory_overrides: list[str]
    pass_score: float
    repair_limits: dict[str, int]
    synthetic: bool = True


class CreativeLabBriefSummary(BaseModel):
    brief_id: str
    batch_id: str
    slot: int
    format_key: str
    platform: str
    topic_key: str
    layout_family: str
    brief_sha256: str
    status: str
    approval_effect: str
    synthetic: bool
    created_by: str
    created_at: str
    latest_report_id: str | None = None
    latest_verdict: str | None = None
    latest_score: float | None = None


class CreativeLabBatchOut(BaseModel):
    label: str
    batch_id: str
    seed: str
    briefs: list[dict[str, Any]]  # bn.creative_brief.v2 documents
    stored: list[str]
    existing: list[str]
    design_duplicates: list[dict[str, Any]]
    copy_duplicates: list[dict[str, str]]
    variation: dict[str, int]
    threshold: float
    research: dict[str, Any]
    dna: dict[str, Any]
    status: Literal["BRIEF_READY_PENDING_HUMAN_REVIEW"] = "BRIEF_READY_PENDING_HUMAN_REVIEW"
    approval_effect: Literal["NONE"] = "NONE"
    synthetic: bool = True


class CreativeLabBriefList(BaseModel):
    label: str
    items: list[CreativeLabBriefSummary]
    synthetic: bool = True


class CreativeLabQcSummary(BaseModel):
    report_id: str
    brief_id: str
    job_id: str | None = None
    verdict: str
    score: float | None = None
    attempts: int
    human_acceptance: Literal["NOT_ACCEPTED"] = "NOT_ACCEPTED"
    synthetic: bool
    created_by: str
    created_at: str
    repair_kind: str | None = None
    repair_of: str | None = None
    strategy: str | None = None


class CreativeLabBriefOut(BaseModel):
    label: str
    summary: CreativeLabBriefSummary
    brief: dict[str, Any]
    integrity: Literal["VERIFIED"] = "VERIFIED"
    reports: list[CreativeLabQcSummary]


class CreativeLabQcList(BaseModel):
    label: str
    items: list[CreativeLabQcSummary]
    synthetic: bool = True


class CreativeLabQcOut(BaseModel):
    label: str
    summary: CreativeLabQcSummary
    qc: CreativeQcReport
    production: dict[str, Any]
    repair: dict[str, Any] | None = None
    integrity: Literal["VERIFIED"] = "VERIFIED"
    latest_for_brief: bool
    history: list[CreativeLabQcSummary]
    asset_requests: list[NewAssetRequest] = Field(default_factory=list, description="new provider assets a defect "
                                                  "needs; requested only, nothing was sent or paid for")
    asset_requests_refused: list[str] = Field(default_factory=list, description="checks whose new asset would exceed "
                                                                                "the limit per item")
    publish: Literal["BLOCKED"] = "BLOCKED"
    approval_effect: Literal["NONE"] = "NONE"


class CreativeLabProductionOut(CreativeLabQcOut):
    registered_assets: int


class CreativeLabRepairOut(BaseModel):
    label: str
    final: CreativeLabQcOut
    attempts: list[CreativeLabQcSummary]
    history: list[dict[str, Any]]
    reserved_units: int
    prior_units: int
    budget_units: int
    attempts_used: int
    max_attempts: int
    registered_assets: int
    publish: Literal["BLOCKED"] = "BLOCKED"
    approval_effect: Literal["NONE"] = "NONE"


class CreativeLabDnaAnalyzeOut(BaseModel):
    label: str
    analyzer: str
    references: int
    stored: list[str]
    existing: list[str]
    ineligible: list[dict[str, Any]]
    fetch: str
    synthetic: bool = True


class CreativeLabDnaLibrary(BaseModel):
    label: str
    analyzer: str
    dimensions: list[str]
    profiles: list[dict[str, Any]]
    active: int
    hints: dict[str, Any]
    fetch: str = "none (stored metadata only)"
    synthetic: bool = True


def _ed(v: Any) -> Any:
    return json.loads(v) if isinstance(v, (str, bytes)) else v


def _canon(o: Any) -> str:
    return json.dumps(o, sort_keys=True, separators=(",", ":"), default=str)


def build_creative_lab_router(svc: SandboxService) -> APIRouter:
    from brain_nexus.media import artifacts as art_access
    from brain_nexus.media import media_jobs as mj

    # Mission 43: a platform administrator may read one client's brand here (GET only, audited; core/client_read.py)
    r = APIRouter(prefix="/sandbox/v1/creative/lab", dependencies=[Depends(client_scope)])
    locks: dict[str, threading.Lock] = {}
    locks_guard = threading.Lock()

    def scope(authorization: str | None, brand_id: str | None, *, write: bool = False) -> tuple[Principal, str]:
        p = svc.principal(authorization)  # a client principal is refused
        if write and not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "creative production needs the publisher or brand_editor role")
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return p, b

    def store() -> Any:
        from brain_nexus.media.store import MediaStoreError

        def owner_check(t: str, b: str, sha: str) -> None:  # DB/RLS ownership + lifecycle before a provider read
            try:
                art_access.access_state(svc.db, t, b, sha)
            except art_access.AccessRefused as e:
                raise SandboxError(e.status, e.code, e.message) from e

        try:  # Mission 41 lane B: Cloudinary is governed by the live activation records (database)
            st = mj.job_store(db=svc.db, owner_check=owner_check)
        except (MediaStoreError, ValueError) as e:
            code = getattr(e, "code", None)
            raise SandboxError(503, code if code == "CLOUDINARY_NOT_AUTHORIZED" else "MEDIA_STORE_NOT_CONFIGURED",
                               str(e)[:300], details={"codes": list(e.codes)} if getattr(e, "codes", ()) else None
                               ) from e
        if st is None:
            raise SandboxError(503, "MEDIA_STORE_NOT_CONFIGURED", "BN_MEDIA_STORE_DIR is not set (store disabled)")
        return st

    def gateway() -> Any:
        from brain_nexus.connectors.provider_gateway import ProviderGateway
        from brain_nexus.connectors.provider_setup import configure_gateway

        # Same registration as the media router: every real-mode gate still applies; this lane only ever asks for
        # the mock provider (``provider_tasks.prepare_image(provider_id="mock")``, ``StageAI(mode="mock")``).
        return configure_gateway(ProviderGateway(svc.db, svc.settings))

    # ---- rows ---------------------------------------------------------------------------------------------------
    def brief_summary(m: Any) -> dict[str, Any]:
        return {"brief_id": m["brief_id"], "batch_id": m["batch_id"], "slot": int(m["slot"]),
                "format_key": m["format_key"], "platform": m["platform"], "topic_key": m["topic_key"],
                "layout_family": m["layout_family"], "brief_sha256": m["brief_sha256"], "status": m["status"],
                "approval_effect": m["approval_effect"], "synthetic": bool(m["synthetic"]),
                "created_by": m["created_by"], "created_at": format_utc(m["created_at"]),
                "latest_report_id": m.get("latest_report_id"), "latest_verdict": m.get("latest_verdict"),
                "latest_score": float(m["latest_score"]) if m.get("latest_score") is not None else None}

    def qc_summary(m: Any) -> dict[str, Any]:
        rep = _ed(m["repair"]) if m.get("repair") is not None else None
        return {"report_id": m["report_id"], "brief_id": m["brief_id"],
                "job_id": str(m["job_id"]) if m.get("job_id") else None, "verdict": m["verdict"],
                "score": float(m["score"]) if m.get("score") is not None else None, "attempts": int(m["attempts"]),
                "human_acceptance": m["human_acceptance"], "synthetic": bool(m["synthetic"]),
                "created_by": m["created_by"], "created_at": format_utc(m["created_at"]),
                "repair_kind": (rep or {}).get("kind"), "repair_of": (rep or {}).get("of_report_id"),
                "strategy": (rep or {}).get("strategy")}

    _BRIEF_COLS = ("b.brief_id, b.batch_id, b.slot, b.format_key, b.platform, b.topic_key, b.layout_family, "
                   "b.brief_sha256, b.status, b.approval_effect, b.synthetic, b.created_by, b.created_at")
    _QC_COLS = ("report_id, brief_id, job_id, verdict, score, attempts, human_acceptance, synthetic, created_by, "
                "created_at, report->'repair' AS repair")

    def load_brief(t: str, b: str, brief_id: str) -> tuple[Any, dict[str, Any]]:
        from brain_nexus.media.creative.brief import StructuredCreativeBrief, brief_digest

        with svc.db.scoped(t, b) as conn:
            row = conn.execute(text(
                f"SELECT {_BRIEF_COLS}, b.brief FROM creative_briefs b "
                "WHERE b.tenant_id=:t AND b.brand_id=:b AND b.brief_id=:i"),
                {"t": t, "b": b, "i": brief_id}).mappings().first()
        if row is None:
            raise SandboxError(404, "NOT_FOUND", "creative brief not found")
        try:
            brief = StructuredCreativeBrief.model_validate(_ed(row["brief"]))
        except ValidationError as e:
            raise SandboxError(409, "BRIEF_INTEGRITY_FAILED", "the stored brief no longer validates") from e
        if brief_digest(brief) != row["brief_sha256"] or brief.brief_sha256 != row["brief_sha256"] or (
                brief.tenant_id, brief.brand_id, brief.brief_id) != (t, b, brief_id):
            raise SandboxError(409, "BRIEF_INTEGRITY_FAILED", "the stored brief's digest or scope does not match")
        return brief, dict(row)

    def reports_of(t: str, b: str, brief_id: str) -> list[dict[str, Any]]:
        with svc.db.scoped(t, b) as conn:
            rows = conn.execute(text(
                f"SELECT {_QC_COLS} FROM creative_qc_reports WHERE tenant_id=:t AND brand_id=:b AND brief_id=:i "
                "ORDER BY created_at, report_id"), {"t": t, "b": b, "i": brief_id}).mappings().all()
        return [qc_summary(x) for x in rows]

    def load_report(t: str, b: str, report_id: str) -> tuple[dict[str, Any], Any, dict[str, Any]]:
        from brain_nexus.media.creative import qc

        with svc.db.scoped(t, b) as conn:
            row = conn.execute(text(
                f"SELECT {_QC_COLS}, report, report_sha256 FROM creative_qc_reports "
                "WHERE tenant_id=:t AND brand_id=:b AND report_id=:i"),
                {"t": t, "b": b, "i": report_id}).mappings().first()
        if row is None:
            raise SandboxError(404, "NOT_FOUND", "QC report not found")
        doc = _ed(row["report"])
        try:
            rep = qc.CreativeQcReport.model_validate(doc.get("qc") or {})
        except ValidationError as e:
            raise SandboxError(409, "REPORT_INTEGRITY_FAILED", "the stored QC report no longer validates") from e
        if qc.report_digest(rep) != row["report_sha256"] or rep.report_sha256 != row["report_sha256"] or (
                rep.tenant_id, rep.brand_id, rep.report_id) != (t, b, report_id):
            raise SandboxError(409, "REPORT_INTEGRITY_FAILED", "the stored QC report's digest or scope does not match")
        return doc, rep, dict(row)

    def new_assets(t: str, b: str, rep: Any, production: dict[str, Any]) -> tuple[Any, Any]:
        """What only a new provider asset would fix. Every asset that already replaced another one of the same unit
        counts against the limit of the item."""
        from brain_nexus.media.creative import repair as rp

        if not production.get("provider_inputs"):
            return (), ()
        brief, _ = load_brief(t, b, rep.brief_id)
        with svc.db.scoped(t, b) as conn:
            rows = conn.execute(text(
                "SELECT report->'production'->'provider_inputs', report->'repair' FROM creative_qc_reports WHERE "
                "tenant_id=:t AND brand_id=:b AND brief_id=:i ORDER BY created_at, report_id"),
                {"t": t, "b": b, "i": rep.brief_id}).all()
        used = {(i["role"], i.get("unit_id"), i["asset_sha256"]) for x in rows for i in _ed(x[0]) or []}
        tried = [r for x in rows if (r := _ed(x[1])) and r.get("kind") == "attempt"]
        return rp.asset_requests(brief, production, rep, history=tried,
                                 prior_requests=len(used) - len({u[:2] for u in used}))

    def qc_out(t: str, b: str, report_id: str) -> dict[str, Any]:
        doc, rep, row = load_report(t, b, report_id)
        hist = reports_of(t, b, rep.brief_id)
        asks, refused = new_assets(t, b, rep, doc.get("production") or {})
        return {"label": LABEL, "summary": qc_summary(row), "qc": rep, "production": doc.get("production") or {},
                "repair": doc.get("repair"), "latest_for_brief": bool(hist) and hist[-1]["report_id"] == report_id,
                "history": hist, "asset_requests": list(asks), "asset_requests_refused": list(refused)}

    def store_report(p: Principal, b: str, rep: Any, production: dict[str, Any], repair: dict[str, Any] | None
                     ) -> None:
        job = (production.get("media_job") or {}).get("job_id")
        doc = {"qc": rep.model_dump(mode="json"), "production": production, "repair": repair}
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            conn.execute(text(
                "INSERT INTO creative_qc_reports (report_id, tenant_id, brand_id, brief_id, job_id, verdict, score, "
                "attempts, report, report_sha256, synthetic, created_by) VALUES (:r, :t, :b, :i, CAST(:j AS uuid), "
                ":v, :s, :a, CAST(:doc AS jsonb), :sha, :syn, :by) "
                "ON CONFLICT (tenant_id, brand_id, report_id) DO NOTHING"),
                {"r": rep.report_id, "t": p.scope.tenant_id, "b": b, "i": rep.brief_id, "j": str(job) if job else None,
                 "v": rep.verdict, "s": rep.score, "a": rep.attempt, "doc": _canon(doc), "sha": rep.report_sha256,
                 "syn": rep.synthetic, "by": p.actor_id[:200]})

    # ---- QC context (deterministic, from stored rows) -------------------------------------------------------------
    def qc_context(t: str, b: str, brief: Any) -> dict[str, Any]:
        from brain_nexus.media.creative import dna, qc
        from brain_nexus.media.creative.design import near_duplicates

        with svc.db.scoped(t, b) as conn:
            batch = conn.execute(text(
                "SELECT brief_id, slot, brief->'design_fingerprint' AS fp FROM creative_briefs "
                "WHERE tenant_id=:t AND brand_id=:b AND batch_id=:bt ORDER BY slot, brief_id"),
                {"t": t, "b": b, "bt": brief.batch_id}).mappings().all()
            others = [x["brief_id"] for x in batch if x["brief_id"] != brief.brief_id]
            peers = conn.execute(text(
                "SELECT DISTINCT ON (brief_id) brief_id, report->'production' AS production FROM creative_qc_reports "
                "WHERE tenant_id=:t AND brand_id=:b AND brief_id = ANY(:ids) "
                "ORDER BY brief_id, created_at DESC, report_id DESC"),
                {"t": t, "b": b, "ids": others}).mappings().all() if others else []
        dups = near_duplicates([dict(_ed(x["fp"]) or {}) for x in batch])
        flagged = {batch[int(x["b"])]["brief_id"] for x in dups}  # the later item of a near-duplicate pair
        hashes: dict[str, str] = {}
        for x in peers:
            for tid, _k, _m, _v, rec in qc.surfaces(_ed(x["production"]) or {}):
                if rec.get("dhash"):
                    hashes[f"{x['brief_id']}:{tid}"] = str(rec["dhash"])
        return {"peer_hashes": hashes, "batch_duplicates": flagged,
                "dna_profiles": dna.stored_profiles(svc.db, t, b)}

    def evaluate(p: Principal, b: str, brief: Any, production: dict[str, Any], *, attempt: int, ai_advisory: bool,
                 gw: Any, ctx: dict[str, Any]) -> Any:
        from brain_nexus.media.creative import qc

        ai = None
        if ai_advisory:
            from brain_nexus.agents.central_brain.production_b9c_ai import StageAI

            ai = StageAI(gw, p, p.scope, run_id=f"creative-qc-{brief.brief_id}-{attempt}", mode="mock")
        return qc.evaluate(brief, production, tenant_id=p.scope.tenant_id, brand_id=b, attempt=attempt,
                           peer_hashes=ctx["peer_hashes"], dna_profiles=ctx["dna_profiles"],
                           batch_duplicates=ctx["batch_duplicates"], ai=ai)

    def behind(p: Principal, b: str, brief: Any) -> Principal:
        """Who answers for real provider media: the signed-in person; when a worker carries out a running real production
        run, the named person who started it, read from the run this brief belongs to (never named by the caller)."""
        from brain_nexus.core.approval_decision import is_workload
        from brain_nexus.media import generation as gen

        run = str(brief.messaging.copy_ref or "").removeprefix("script:production-run:")
        if p.human or not is_workload(p) or run == str(brief.messaging.copy_ref or ""):
            return p
        try:
            return gen.starter_of_run(svc.db, svc.settings, p.scope.tenant_id, b, run)
        except gen.GenerationRefused:
            return p

    def provider_inputs(p: Principal, b: str, st: Any, wanted: list[tuple[str, str | None, str]]) -> list[Any]:
        from brain_nexus.media.creative import provider_media as pm

        if wanted and not p.human:  # real (non-synthetic) outputs are registered by a person only
            raise SandboxError(403, "HUMAN_OPERATOR_REQUIRED", "using provider media needs a signed-in person")
        try:
            return pm.authorize(svc.db, st, p.scope.tenant_id, b, wanted) if wanted else []
        except pm.ProviderMediaRefused as e:
            status = e.details.get("status") or (404 if e.code == "INPUT_ASSET_NOT_FOUND" else 422)
            raise SandboxError(status, e.code, e.message[:400]) from e

    def render(p: Principal, b: str, request: Request, st: Any, brief: Any, *, artwork: dict[str, Any] | None,
               idempotency_key: str | None, repair_of: str | None = None, **kw: Any) -> tuple[dict[str, Any], int]:
        from brain_nexus.media.creative import finance as fin
        from brain_nexus.media.creative import produce as cp
        from brain_nexus.media.creative.references import logo_for
        from brain_nexus.media.render import remote
        from brain_nexus.media.render.pipelines import RenderContext

        ctx = RenderContext(store=st, tenant_id=p.scope.tenant_id, brand_id=b, as_of=format_utc(utc_now_ms()),
                            recorded_by=p.actor_id[:120],
                            correlation_id=getattr(request.state, "correlation_id", "missing-correlation-id"))
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            name = conn.execute(text("SELECT name FROM brands WHERE tenant_id=:t AND brand_id=:b"), {"t": p.scope.tenant_id, "b": b}).scalar()
        try:
            res = cp.dispatch(ctx, brief, artwork_results=artwork, idempotency_key=idempotency_key,
                              repair_of=repair_of, brand_name=str(name or ""),
                              brand_logo=logo_for(svc.db, p.scope.tenant_id, b, utc_now_ms().date()), **kw)
        except cp.CreativeProductionError as e:
            code = {"RENDERER_UNAVAILABLE": 503, "INPUT_ASSET_NOT_FOUND": 404}.get(e.code, 422)
            raise SandboxError(code, e.code, str(e)[:400], details=getattr(e, "details", None) or None) from e
        except fin.CalculationRefused as e:
            raise SandboxError(422, e.code, e.message[:400]) from e
        except (mj.MediaJobError, mj.MediaJobUnavailable) as e:
            raise SandboxError(e.status, e.code, str(e)[:400]) from e
        except remote.MediaJobFailed as e:  # the media job FAILED / was CANCELLED on the worker
            code = 503 if e.code in ("RENDERER_UNAVAILABLE", "WORKER_SHUTDOWN") else 422
            raise SandboxError(code, e.code, str(e.detail)[:400], details={"job_id": e.job_id}) from e
        job = res.pop("_media_job", None)  # queue mode: kept as a wire-safe record (no leading underscore key)
        if isinstance(job, dict):
            res["media_job"] = {k: (str(v) if v is not None and k == "job_id" else v) for k, v in job.items()}
        shas = [a["asset_sha256"] for a in res.get("assets", []) if a.get("asset_sha256")]
        who = behind(p, b, brief) if kw.get("provider_inputs") else p
        n = mj.register_outputs(svc.db, st, p.scope.tenant_id, b, shas, actor_id=who.actor_id, actor_human=who.human,
                                roles=asset_roles.roles_of(res.get("assets", [])), run=getattr(request.state, "correlation_id", None))
        return res, n

    # ---- endpoints ----------------------------------------------------------------------------------------------
    @r.get("/formats", response_model=CreativeLabFormatsOut)
    def formats(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        from brain_nexus.media.creative import finance as fin
        from brain_nexus.media.creative import playbook, qc
        from brain_nexus.media.creative import repair as rp
        from brain_nexus.media.creative.formats import FORMATS, FormatRefused, resolve

        ok, refused = [], []
        for f in FORMATS.values():
            for platform in sorted(f.base):
                try:
                    _fmt, spec = resolve(f.key, platform)
                except FormatRefused as e:  # a disabled platform provably denies
                    refused.append({"format": f.key, "platform": platform, "code": e.code})
                    continue
                ok.append({**f.model_dump(mode="json"), "platform": platform, "base_format": f.base[platform],
                           "min_duration_ms": getattr(spec, "min_duration_ms", None),
                           "max_duration_ms": getattr(spec, "max_duration_ms", None)})
        topics = [{"key": t.key, "label": t.label, "calculation": t.calc[0] if t.calc else None,
                   "copy_status": playbook.STATUS} for t in playbook.TOPICS.values()]
        return {"label": LABEL, "formats": ok, "refused": refused, "topics": topics, "calculations": list(fin.KINDS),
                "rubric": [{"key": k, "label": lab, "weight": w} for k, lab, w in qc.RUBRIC],
                "mandatory_overrides": sorted(qc.MANDATORY), "pass_score": qc.PASS_SCORE,
                "repair_limits": {"max_attempts": rp.MAX_ATTEMPTS, "budget_units": rp.BUDGET_UNITS,
                                  "max_new_assets": rp.MAX_NEW_ASSETS}}

    @r.post("/briefs", response_model=CreativeLabBatchOut)
    def create_briefs(body: CreativeLabBatchBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        from brain_nexus.media.creative import dna, references
        from brain_nexus.media.creative.brief import BriefRefused, BriefRequest, build_batch

        p, b = scope(authorization, body.brand_id, write=True)
        t = p.scope.tenant_id
        svc.require_client_executable(t)  # suspended clients start nothing
        try:
            own = brand_category(svc.db, t, b) if any(i.category is None for i in body.items) else None
            reqs = []
            for i in body.items:
                d = {**i.model_dump(mode="json"), "category": i.category or own}
                if d.get("copy_override") and not d["copy_override"].get("pictures"):
                    d["copy_override"].pop("pictures", None)  # not set: the brief keeps the digest it always had
                reqs.append(BriefRequest.model_validate(d))
        except ValidationError as e:
            raise SandboxError(422, "VALIDATION_FAILED", "invalid brief item",
                               details={"errors": [str(x.get("msg", "invalid"))[:200] for x in e.errors()][:16]}
                               ) from e
        research_used: list[str] = []

        def research_for(topic: str) -> dict[str, Any] | None:
            res = intelligence_hub.creative_brief_inputs(svc.db, t, b, topic)  # stored research rows only (no fetch)
            if res.get("evidence_items") or (res.get("research_context") or {}).get("trends"):
                research_used.append(topic)
                return res
            return None

        waiting = intelligence_hub.waiting_sources(svc.db, t, b) if body.use_research else 0  # left out until a person says that AI may read them
        hints: dict[str, Any] = {}
        if body.use_dna:
            prof = dna.active_profiles(svc.db, t, b)  # ACTIVE only: a revoked source never informs a brief
            hints = dna.hints(prof) if prof else {}
        with svc.db.scoped(t, b) as conn:
            colours = brand_basics.look(conn, t, b)
        try:
            plan = build_batch(tenant_id=t, brand_id=b, requests=reqs, seed=body.seed,
                               research_for=research_for if body.use_research else None, dna_hints=hints or None,
                               colours=colours or None)
            if body.use_references:  # approved references of the brand; a brief that exists keeps the guide it was made with
                of = references.guide_for(svc.db, t, b, [x.brief_id for x in plan.briefs], utc_now_ms().date())
                if any(of(x.brief_id, x.format_kind) is not None for x in plan.briefs):
                    plan = build_batch(tenant_id=t, brand_id=b, requests=reqs, seed=body.seed, guide_for=of,
                                       research_for=research_for if body.use_research else None, dna_hints=hints or None,
                                       colours=colours or None)
        except BriefRefused as e:
            raise SandboxError(422, e.code, e.message[:400], details=e.details or None) from e
        stored, existing, changed = [], [], []
        with svc.db.scoped(t, b) as conn:
            for br in plan.briefs:
                prior = conn.execute(text(
                    "SELECT brief_sha256 FROM creative_briefs WHERE tenant_id=:t AND brand_id=:b AND brief_id=:i"),
                    {"t": t, "b": b, "i": br.brief_id}).first()
                if prior is not None:
                    (existing if prior[0] == br.brief_sha256 else changed).append(br.brief_id)
                    continue
                conn.execute(text(
                    "INSERT INTO creative_briefs (brief_id, tenant_id, brand_id, batch_id, slot, format_key, platform, "
                    "topic_key, layout_family, brief, brief_sha256, status, approval_effect, synthetic, created_by) "
                    "VALUES (:i, :t, :b, :bt, :s, :f, :pl, :tk, :lf, CAST(:doc AS jsonb), :sha, :st, 'NONE', :syn, "
                    ":by) ON CONFLICT (tenant_id, brand_id, brief_id) DO NOTHING"),
                    {"i": br.brief_id, "t": t, "b": b, "bt": br.batch_id, "s": br.slot, "f": br.format_key,
                     "pl": br.platform, "tk": br.topic_key, "lf": br.visual.design.layout_family,
                     "doc": _canon(br.model_dump(mode="json")), "sha": br.brief_sha256, "st": br.status,
                     "syn": br.synthetic, "by": p.actor_id[:200]})
                stored.append(br.brief_id)
            if changed:  # same seed and items, different research or Creative DNA since: never overwrite history
                raise SandboxError(409, "BRIEF_CONFLICT", "this seed and these items already produced different "
                                   "briefs (research or Creative DNA changed since); use a new seed",
                                   details={"brief_ids": changed[:12]})
        return {"label": LABEL, "batch_id": plan.batch_id, "seed": plan.seed,
                "briefs": [x.model_dump(mode="json") for x in plan.briefs], "stored": stored, "existing": existing,
                "design_duplicates": [d.model_dump(mode="json") for d in plan.design_duplicates],
                "copy_duplicates": list(plan.copy_duplicates), "variation": plan.variation,
                "threshold": plan.threshold,
                "research": {"requested": body.use_research, "topics_with_evidence": sorted(set(research_used)),
                             "fetch": "none (stored research rows only)", "sources_waiting": waiting},
                "dna": {"requested": body.use_dna, "preferred_families": list(hints.get("preferred_families") or []),
                        "refs": list(hints.get("refs") or []), "profiles": list(hints.get("profiles") or [])}}

    @r.get("/briefs", response_model=CreativeLabBriefList)
    def list_briefs(brand_id: str | None = Query(default=None, max_length=128),
                    batch_id: str | None = Query(default=None, pattern=BATCH_ID),
                    limit: int = Query(default=100, ge=1, le=500),
                    authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            rows = conn.execute(text(
                f"SELECT {_BRIEF_COLS}, q.report_id AS latest_report_id, q.verdict AS latest_verdict, "
                "q.score AS latest_score FROM creative_briefs b LEFT JOIN LATERAL (SELECT report_id, verdict, score "
                "FROM creative_qc_reports x WHERE x.tenant_id = b.tenant_id AND x.brand_id = b.brand_id AND "
                "x.brief_id = b.brief_id ORDER BY x.created_at DESC, x.report_id DESC LIMIT 1) q ON true "
                "WHERE b.tenant_id=:t AND b.brand_id=:b" + (" AND b.batch_id=:bt" if batch_id else "") +
                " ORDER BY (SELECT min(y.created_at) FROM creative_briefs y WHERE y.tenant_id = b.tenant_id AND "
                "y.brand_id = b.brand_id AND y.batch_id = b.batch_id) DESC, b.batch_id, b.slot LIMIT :lim"),
                {"t": p.scope.tenant_id, "b": b, "lim": limit, **({"bt": batch_id} if batch_id else {})}
            ).mappings().all()
        return {"label": LABEL, "items": [brief_summary(x) for x in rows]}

    @r.get("/briefs/{brief_id}", response_model=CreativeLabBriefOut)
    def get_brief(brief_id: str = Path(pattern=BRIEF_ID), brand_id: str | None = Query(default=None, max_length=128),
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        brief, row = load_brief(p.scope.tenant_id, b, brief_id)
        reps = reports_of(p.scope.tenant_id, b, brief_id)
        last = reps[-1] if reps else None
        summary = brief_summary({**row, "latest_report_id": last["report_id"] if last else None,
                                 "latest_verdict": last["verdict"] if last else None,
                                 "latest_score": last["score"] if last else None})
        return {"label": LABEL, "summary": summary, "brief": brief.model_dump(mode="json"), "reports": reps}

    @r.post("/dna/analyze", response_model=CreativeLabDnaAnalyzeOut)
    def dna_analyze(body: CreativeLabDnaBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        from brain_nexus.media.creative import dna

        p, b = scope(authorization, body.brand_id, write=True)
        svc.require_client_executable(p.scope.tenant_id)
        res = dna.analyse_brand(svc.db, p.scope.tenant_id, b, created_by=p.actor_id, limit=body.limit)
        return {**res, "label": LABEL}

    @r.get("/dna", response_model=CreativeLabDnaLibrary)
    def dna_library(brand_id: str | None = Query(default=None, max_length=128),
                    authorization: str | None = Header(default=None)) -> dict[str, Any]:
        from brain_nexus.media.creative import dna

        p, b = scope(authorization, brand_id)
        lib = dna.library(svc.db, p.scope.tenant_id, b)
        act = dna.active_profiles(svc.db, p.scope.tenant_id, b)
        return {"label": LABEL, "analyzer": dna.ANALYZER, "dimensions": list(dna.DIMENSIONS), "profiles": lib,
                "active": sum(1 for x in lib if x["usable"]), "hints": dna.hints(act) if act else {}}

    @r.get("/provider-media", response_model=CreativeLabProviderMediaList)
    def provider_media(brand_id: str | None = Query(default=None, max_length=128),
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """This brand's stored provider media a production may use (recorded provider request, ACTIVE, not held)."""
        from brain_nexus.media.creative import provider_media as pm

        p, b = scope(authorization, brand_id)
        items = pm.available(svc.db, store(), p.scope.tenant_id, b)
        return {"label": LABEL, "items": [{**x, "created_at": format_utc(x["created_at"])} for x in items]}

    @r.post("/productions", response_model=CreativeLabProductionOut)
    def produce(body: CreativeLabProductionBody, request: Request,
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        from brain_nexus.media.creative import artwork as art
        from brain_nexus.media.creative import produce as cp

        p, b = scope(authorization, body.brand_id, write=True)
        t = p.scope.tenant_id
        svc.require_client_executable(t)  # suspended clients start nothing
        brief, _row = load_brief(t, b, body.brief_id)
        bad = [a for a in body.aspects if a not in brief.visual.aspects]
        if bad:
            raise SandboxError(422, "ASPECT_NOT_SUPPORTED", f"{brief.format_key} renders {list(brief.visual.aspects)}")
        if brief.format_kind == "video" and len(body.aspects) > 1:
            raise SandboxError(422, "VALIDATION_FAILED", "a video production renders one aspect per request")
        st = store()
        given = provider_inputs(behind(p, b, brief), b, st, body.provider_media.wanted() if body.provider_media else [])
        ask = body.request_artwork and not body.require_real and not any(i.role == "artwork" for i in given)
        gw = gateway() if (ask or body.ai_advisory) else None
        artwork = None
        if ask and brief.format_kind != "text":
            asp = (body.aspects or list(brief.visual.aspects))[0]
            w, h = cp.frame_for(brief, asp, thumbnail=brief.format_kind == "thumbnail")
            artwork = art.request_artwork(gw, p, tenant_id=t, brand_id=b,
                                          correlation_id=getattr(request.state, "correlation_id",
                                                                 "missing-correlation-id"),
                                          task_id=f"{brief.brief_id}-art", prompt=brief.visual.artwork.prompt,
                                          width=w, height=h)
        res, n = render(p, b, request, st, brief, artwork=artwork,
                        idempotency_key=request.headers.get("Idempotency-Key"),
                        aspects=tuple(body.aspects) or None, scale=body.scale, burn_in=body.burn_in,
                        provider_inputs=given, **({"require_real": True} if body.require_real else {}))
        rep = evaluate(p, b, brief, res, attempt=0, ai_advisory=body.ai_advisory, gw=gw, ctx=qc_context(t, b, brief))
        store_report(p, b, rep, res, None)
        return {**qc_out(t, b, rep.report_id), "registered_assets": n}

    @r.get("/qc", response_model=CreativeLabQcList)
    def list_qc(brand_id: str | None = Query(default=None, max_length=128),
                brief_id: str | None = Query(default=None, pattern=BRIEF_ID),
                verdict: VerdictName | None = Query(default=None),
                limit: int = Query(default=100, ge=1, le=500),
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        where = " AND brief_id=:i" if brief_id else ""
        where += " AND verdict=:v" if verdict else ""
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            rows = conn.execute(text(
                f"SELECT {_QC_COLS} FROM creative_qc_reports WHERE tenant_id=:t AND brand_id=:b{where} "
                "ORDER BY created_at DESC, report_id DESC LIMIT :lim"),
                {"t": p.scope.tenant_id, "b": b, "lim": limit, **({"i": brief_id} if brief_id else {}),
                 **({"v": verdict} if verdict else {})}).mappings().all()
        return {"label": LABEL, "items": [qc_summary(x) for x in rows]}

    @r.get("/qc/{report_id}", response_model=CreativeLabQcOut)
    def get_qc(report_id: str = Path(pattern=REPORT_ID), brand_id: str | None = Query(default=None, max_length=128),
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        return qc_out(p.scope.tenant_id, b, report_id)

    @r.post("/qc/{report_id}/repair", response_model=CreativeLabRepairOut)
    def repair_item(body: CreativeLabRepairBody, request: Request, report_id: str = Path(pattern=REPORT_ID),
                    authorization: str | None = Header(default=None)) -> dict[str, Any]:
        from brain_nexus.media.creative import repair as rp

        p, b = scope(authorization, body.brand_id, write=True)
        t = p.scope.tenant_id
        svc.require_client_executable(t)
        doc, rep, _row = load_report(t, b, report_id)
        if rep.verdict != "REPAIR_REQUIRED":
            raise SandboxError(409, "NOT_REPAIRABLE", f"the report's verdict is {rep.verdict}: only REPAIR_REQUIRED "
                               "is repaired (HELD stays held; a QC pass still needs independent human acceptance)")
        hist = reports_of(t, b, rep.brief_id)
        if hist and hist[-1]["report_id"] != report_id:
            raise SandboxError(409, "REPORT_SUPERSEDED", "a newer QC report exists for this brief",
                               details={"latest_report_id": hist[-1]["report_id"]})
        brief, _ = load_brief(t, b, rep.brief_id)
        if brief.brief_sha256 != rep.brief_sha256:
            raise SandboxError(409, "BRIEF_INTEGRITY_FAILED", "the report was made for another brief digest")
        key = f"{t}|{b}|{rep.brief_id}"
        with locks_guard:
            lock = locks.setdefault(key, threading.Lock())
        if not lock.acquire(blocking=False):
            raise SandboxError(409, "REPAIR_IN_PROGRESS", "a repair of this item is already running")
        try:
            with svc.db.scoped(t, b) as conn:  # the limits are per ITEM (every earlier repair run of the brief)
                prior = [_ed(x[0]) for x in conn.execute(text(
                    "SELECT report->'repair' FROM creative_qc_reports WHERE tenant_id=:t AND brand_id=:b AND "
                    "brief_id=:i AND report->'repair'->>'kind' = 'attempt' ORDER BY created_at, report_id"),
                    {"t": t, "b": b, "i": rep.brief_id}).all()]
            prior_units = sum(int(x.get("cost_units") or 0) for x in prior)
            st = store()
            gw = gateway() if body.ai_advisory else None
            ctx = qc_context(t, b, brief)
            production = doc.get("production") or {}
            artwork = (production.get("artwork") or {}).get("gateway")  # reused: a repair sends nothing new
            given = provider_inputs(behind(p, b, brief), b, st, [
                (i["role"], i.get("unit_id"), i["asset_sha256"]) for i in production.get("provider_inputs") or []])  # again
            timed = {i["asset_sha256"]: i.get("words") for i in production.get("provider_inputs") or []}
            given = [type(i).model_validate({**i.model_dump(), "words": timed[i.asset_sha256]})
                     if timed.get(i.asset_sha256) else i for i in given]  # the provider's word times stay with it
            registered = 0
            attempt_ids: list[str] = []

            def do_render(kw: dict[str, Any], attempt: int) -> dict[str, Any]:
                nonlocal registered
                res, n = render(p, b, request, st, brief, artwork=artwork if isinstance(artwork, dict) else None,
                                idempotency_key=f"{report_id}:repair:{attempt}", repair_of=report_id,
                                provider_inputs=given, **kw,
                                **({"require_real": True} if production.get("require_real") else {}))
                registered += n
                return res

            def do_eval(prod: dict[str, Any], attempt: int) -> Any:
                return evaluate(p, b, brief, prod, attempt=attempt, ai_advisory=body.ai_advisory, gw=gw, ctx=ctx)

            def recorded(entry: dict[str, Any], prod: dict[str, Any], new_r: Any) -> None:
                # every attempt is its own append-only row, stored before the next attempt starts
                store_report(p, b, new_r, prod, {"kind": "attempt", "of_report_id": report_id, **entry})
                attempt_ids.append(new_r.report_id)

            out = rp.run(brief, production, rep, render=do_render, evaluate=do_eval, prior_attempts=len(prior),
                         prior_units=prior_units, prior_history=tuple(prior), on_attempt=recorded)
            if out.final.report_id not in attempt_ids:  # HELD by the limits: recorded as its own row
                reason = out.final.reasons[-1] if out.final.reasons else ""
                store_report(p, b, out.final, out.production, {"kind": "final_hold", "of_report_id": report_id,
                                                               "reason": reason})
        finally:
            lock.release()
        rows = reports_of(t, b, rep.brief_id)
        return {"label": LABEL, "final": qc_out(t, b, out.final.report_id),
                "attempts": [x for x in rows if x["report_id"] in set(attempt_ids)],
                "history": list(out.history),
                "reserved_units": out.reserved_units, "prior_units": out.prior_units,
                "budget_units": out.budget_units, "attempts_used": out.attempts_used,
                "max_attempts": out.max_attempts, "registered_assets": registered}

    return r


__all__ = ["build_creative_lab_router"]

"""Client demonstration over the existing sandbox API (Batch 8 lane F; sandbox, pre-T00).

A configurable SYNTHETIC demo brand (``apps/backend/config/demo/demo_brand.example.json``; never an approved brand,
voice, palette, price, permission or policy) is seeded idempotently (:func:`seed_demo`: INSERT ... ON CONFLICT DO
NOTHING plus the existing memory review path; nothing is ever updated, deleted or reset). :class:`DemoRunner` drives
the Batch 7 scenario runner for that brand and adds:

* stage 1 ``login``: unauthenticated and unknown-token requests are refused (401); the requester and the synthetic
  approver are distinct dev-token principals. OIDC sign-in is used only when ``/auth/v1/status`` reports it
  configured; otherwise the stage records the skip and its reason (dev tokens).
* per-run topic/date selection from the config, so a re-run never collides with an active calendar entry
  (the calendar keeps one active entry per channel topic and slot); exhausted topics are reported, not forced.
* ``demo_manifest.json``: every rendered/preview media file (relative path, MIME type, bytes, sha256) for the
  frontend ``/demo`` page, all ``synthetic: true``, ``publish: BLOCKED``.

Stage numbering in a demo report: 1 login, then the 13 runner stages as 2..14. Holds stay holds; nothing here
publishes, spends or calls a real provider.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import create_engine, text

from brain_nexus.core.property_gate import ALL_ON
from brain_nexus.scenarios.api import Api, ApiError, Identity
from brain_nexus.scenarios.records import ScenarioReport, StageRecord, StageStatus
from brain_nexus.scenarios.runner import SCENARIOS, STAGES, ScenarioRunner

_HERE = Path(__file__).resolve()  # image layout (/app/src/brain_nexus/...) has no parents[5] (B9-6 finding)
REPO_ROOT = _HERE.parents[5] if _HERE.parents[4].name == "apps" else _HERE.parents[3]
EXAMPLE_CONFIG = REPO_ROOT / "apps" / "backend" / "config" / "demo" / "demo_brand.example.json"
LOCAL_CONFIG = REPO_ROOT / ".local" / "demo" / "demo_brand.json"
DEFAULT_RUNS_DIR = REPO_ROOT / ".local" / "demo" / "runs"
CONFIG_ENV, RUNS_ENV = "BN_DEMO_CONFIG", "BN_DEMO_RUNS_DIR"
SOURCE_REF = "synthetic:b8f-demo (not client data)"
DEMO_STAGES = ("login", *STAGES)
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".mp4": "video/mp4", ".wav": "audio/wav",
        ".svg": "image/svg+xml", ".srt": "application/x-subrip", ".vtt": "text/vtt", ".json": "application/json",
        ".md": "text/markdown", ".txt": "text/plain"}


class KnowledgeNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=20, max_length=2000)


class DemoBrand(BaseModel):
    """The demo brand profile. Validation fails closed unless it is explicitly synthetic and not approved."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    comment: str = Field(default="", alias="_comment")
    schema_id: str = Field(alias="schema", pattern=r"^bn\.demo_brand\.v1$")
    synthetic: bool
    approval_status: str
    tenant_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,62}$")
    tenant_name: str
    brand_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,62}$")
    brand_name: str
    property_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,62}$")
    property_slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,62}$")
    voice_note: str = ""
    palette_note: str = ""
    category: str = "forex"
    planned_date_offset_days: int = Field(default=160, ge=30, le=330)
    topics: list[str] = Field(min_length=1, max_length=40)
    knowledge: list[KnowledgeNote] = Field(min_length=1, max_length=20)

    @field_validator("synthetic")
    @classmethod
    def _synthetic(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("the demo brand must be synthetic: true (no real brand data in the demo)")
        return v

    @field_validator("approval_status")
    @classmethod
    def _not_approved(cls, v: str) -> str:
        if not v.startswith("NOT_APPROVED"):
            raise ValueError("the demo brand cannot claim an approval (approval_status must start NOT_APPROVED)")
        return v

    @field_validator("brand_name", "tenant_name")
    @classmethod
    def _labelled(cls, v: str) -> str:
        if "synthetic" not in v.lower():
            raise ValueError("demo names must be labelled SYNTHETIC")
        return v


def config_path(explicit: str | Path | None = None) -> Path:
    if explicit:
        return Path(explicit)
    if os.environ.get(CONFIG_ENV):
        return Path(os.environ[CONFIG_ENV])
    return LOCAL_CONFIG if LOCAL_CONFIG.is_file() else EXAMPLE_CONFIG


def load_config(path: str | Path | None = None) -> DemoBrand:
    p = config_path(path)
    return DemoBrand.model_validate(json.loads(p.read_text(encoding="utf-8")))


def runs_dir() -> Path:
    return Path(os.environ[RUNS_ENV]) if os.environ.get(RUNS_ENV) else DEFAULT_RUNS_DIR


# ---- seed --------------------------------------------------------------------------------------------------------
def _counts(c: Any, cfg: DemoBrand) -> dict[str, int]:
    q = {"tenants": "SELECT count(*) FROM tenants WHERE tenant_id=:t",
         "brands": "SELECT count(*) FROM brands WHERE brand_id=:b",
         "properties": "SELECT count(*) FROM properties WHERE property_id=:p",
         "knowledge_items": "SELECT count(*) FROM memory_items WHERE brand_id=:b AND kind='knowledge'",
         "seeded_chunks": "SELECT count(*) FROM memory_chunks WHERE brand_id=:b AND source_ref LIKE :s",
         # memory_chunks is append-only: the review outcome lives in memory_chunk_reviews
         "approved_chunks": "SELECT count(DISTINCT r.chunk_id) FROM memory_chunk_reviews r JOIN memory_chunks c"
                            " ON c.chunk_id=r.chunk_id WHERE c.brand_id=:b AND c.source_ref LIKE :s"
                            " AND r.decision='APPROVED'"}
    args = {"t": cfg.tenant_id, "b": cfg.brand_id, "p": cfg.property_id, "s": f"{SOURCE_REF}%"}
    return {k: int(c.execute(text(v), args).scalar_one()) for k, v in q.items()}


def demo_tags(cfg: DemoBrand) -> tuple[str, ...]:
    from brain_nexus.scenarios.inprocess import memory_tags

    return tuple(dict.fromkeys(t for topic in cfg.topics for t in memory_tags(topic)))


def seed_demo(settings: Any, db: Any, cfg: DemoBrand, *, allow_persistent_sandbox: bool = False) -> dict[str, Any]:
    """Idempotent, additive-only seed of the demo brand (never updates, deletes or resets anything)."""
    from brain_nexus.agents.central_brain import seed_knowledge as seed
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.commercial import work_exceptions
    from brain_nexus.core.contracts import Scope
    from brain_nexus.memory.brand_memory import BrandMemory
    from brain_nexus.memory.intelligence import MemoryIntelligence
    from brain_nexus.scenarios.inprocess import assert_target_allowed

    assert_target_allowed(settings, allow_persistent_sandbox=allow_persistent_sandbox)
    eng = create_engine(settings.admin_dsn(settings.db.name))
    try:
        with eng.begin() as c:
            before = _counts(c, cfg)
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :n) ON CONFLICT (tenant_id) DO NOTHING"),
                      {"t": cfg.tenant_id, "n": cfg.tenant_name})
            work_exceptions.seeded(c, cfg.tenant_id)
            c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, :n)"
                           " ON CONFLICT (brand_id) DO NOTHING"),
                      {"b": cfg.brand_id, "t": cfg.tenant_id, "n": cfg.brand_name})
            c.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class, status, switches)"
                           " VALUES (:p, :t, :b, :s, 'STANDARD', 'active', CAST(:on AS jsonb)) ON CONFLICT (property_id) DO NOTHING"),
                      {"p": cfg.property_id, "t": cfg.tenant_id, "b": cfg.brand_id, "s": cfg.property_slug,
                       "on": ALL_ON})
            owner = c.execute(text("SELECT tenant_id FROM brands WHERE brand_id=:b"), {"b": cfg.brand_id}).scalar_one()
        if owner != cfg.tenant_id:
            raise ValueError(f"brand {cfg.brand_id} already exists in another tenant: refused")
        scope = Scope(tenant_id=cfg.tenant_id, brand_id=cfg.brand_id, property_id=None)
        if before["knowledge_items"] == 0:
            ed = Principal(actor_id=f"demo-seed-editor-{cfg.brand_id}", roles=frozenset({"brand_editor"}),
                           scope=scope, human=True)
            mem = BrandMemory(db)
            for kind, title, content, tags in seed.ITEMS:
                mem.add_knowledge(ed, cfg.brand_id, kind=kind, title=title, content=content,
                                  source_ref=seed.SOURCE_REF, tags=tags)
            for n in cfg.knowledge:
                mem.add_knowledge(ed, cfg.brand_id, kind="knowledge", title=n.title, content=n.content,
                                  source_ref=SOURCE_REF, tags=seed.FOREX_TAGS)
        if before["seeded_chunks"] == 0:
            # Existing review path: a writer without the editor role ingests (PENDING); a distinct editor reviews.
            # Both are SYNTHETIC seed principals (a sandbox memory review, never a release/gate approval).
            writer = Principal(actor_id=f"demo-seed-writer-{cfg.brand_id}", roles=frozenset({"viewer"}), scope=scope,
                               human=True)
            reviewer = Principal(actor_id=f"demo-seed-reviewer-{cfg.brand_id}", roles=frozenset({"brand_editor"}),
                                 scope=scope, human=True)
            mi = MemoryIntelligence(db, settings)
            tags = demo_tags(cfg)
            for i, n in enumerate(cfg.knowledge):
                ing = mi.ingest(writer, cfg.brand_id, f"{n.title}. {n.content}", source_kind="brand_document",
                                source_ref=f"{SOURCE_REF}#{i}", origin="human", domain="financial", tags=tags)
                for cid in ing.chunk_ids:
                    mi.review(reviewer, cfg.brand_id, cid, "APPROVED",
                              "B8-F demo seed: synthetic sandbox memory review (not a release approval)")
        with eng.connect() as c:
            after = _counts(c, cfg)
    finally:
        eng.dispose()
    return {"database": settings.db.name, "brand_id": cfg.brand_id, "brand_name": cfg.brand_name,
            "tenant_id": cfg.tenant_id, "property_id": cfg.property_id, "before": before, "after": after,
            "created": {k: after[k] - before[k] for k in after}, "synthetic": True,
            "approval_status": cfg.approval_status}


def brand_seeded(settings: Any, cfg: DemoBrand) -> bool:
    eng = create_engine(settings.admin_dsn(settings.db.name))
    try:
        with eng.connect() as c:
            n = _counts(c, cfg)
    finally:
        eng.dispose()
    return n["brands"] == 1 and n["properties"] == 1 and n["knowledge_items"] > 0


def demo_principals(cfg: DemoBrand, tag: str):
    """Random in-memory dev tokens: requester (publisher + brand_editor), a DIFFERENT synthetic approver
    (sandbox_approver, human false) and an operator (used only to show W16 self-decision refusal)."""
    import secrets

    from brain_nexus.scenarios.inprocess import Principals

    a, b, o = (secrets.token_urlsafe(32) for _ in range(3))
    t, br, pr = cfg.tenant_id, cfg.brand_id, cfg.property_id
    table = {
        a: {"actor_id": f"demo-requester-{tag}", "roles": ["publisher", "brand_editor"], "tenant_id": t,
            "brand_id": br, "property_id": pr},
        b: {"actor_id": f"demo-synthetic-approver-{tag}", "roles": ["sandbox_approver"], "human": False,
            "tenant_id": t, "brand_id": br, "property_id": None},
        o: {"actor_id": f"demo-operator-{tag}", "roles": ["publisher", "sandbox_approver"], "tenant_id": t,
            "brand_id": br, "property_id": pr},
    }
    return Principals(Identity("requester", a), Identity("synthetic-approver", b), Identity("operator", o), table)


# ---- runner ------------------------------------------------------------------------------------------------------
def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


class DemoRunner(ScenarioRunner):
    def __init__(self, api: Api, *, cfg: DemoBrand, author: Identity, approver: Identity, out_dir: Path,
                 operator: Identity | None = None, run_tag: str | None = None, run_id: str = ""):
        super().__init__(api, author=author, approver=approver, operator=operator, brand_id=cfg.brand_id,
                         property_id=cfg.property_id, out_dir=out_dir, topic=cfg.topics[0], run_tag=run_tag)
        self.cfg, self.run_id = cfg, run_id or self.run_tag
        self._login: StageRecord | None = None

    def _category_fallback(self) -> dict[str, Any] | None:
        """Mission 41 Lane G (journey finding 11): the synthetic demo brand's category as its config declares it,
        used only when the taxonomy holds nothing for the demo brand. A config that does not name a category
        explicitly gets none (the model's field default is not a declaration), so the run HOLDs honestly."""
        if "category" not in self.cfg.model_fields_set or not self.cfg.category.strip():
            return None
        return {"value": self.cfg.category.strip()[:40], "source": "demo_config", "node_id": None,
                "path_label": None, "note": "declared by the synthetic demo brand config (not a taxonomy record)"}

    # ---- stage 1: login ----------------------------------------------------------------------------------------
    def login(self) -> StageRecord:
        rec = StageRecord(index=1, name="login")
        try:
            st, auth = self.api.get("/auth/v1/status", None)
            auth = self.api.ok(st, auth, 200)
            anon, _ = self.api.get("/sandbox/v1/context", None)
            bad, _ = self.api.get("/sandbox/v1/context", Identity("unknown", "x" * 40))
            if anon != 401 or bad != 401:
                raise ApiError(f"anonymous ({anon}) / unknown-token ({bad}) requests must be refused 401")
            self.check_identities()  # distinct principals; approver holds sandbox_approver; requester does not
            oidc = auth.get("oidc")
            rec.evidence = {"oidc": oidc, "oidc_reason": auth.get("reason"),
                            "login_available": auth.get("login_available"),
                            "dev_tokens_allowed": auth.get("dev_tokens_allowed"),
                            "unauthenticated": anon, "unknown_token": bad, "actors": dict(self._actors),
                            "method": "dev_token"}
            skip = ("OIDC sign-in skipped: " + (auth.get("reason") or "not configured")) if oidc != "CONFIGURED" else \
                "OIDC configured: interactive browser sign-in is shown on /session; the scripted demo uses dev tokens"
            rec.status = StageStatus.PASS
            rec.reason = (f"dev-token principals {self._actors['author']} (requester) and {self._actors['approver']} "
                          f"(synthetic approver, a different principal); anonymous/unknown token refused 401; {skip}")
        except (ApiError, ValueError) as e:
            rec.status, rec.reason = StageStatus.FAILED, str(e)
        return rec

    # ---- topic / slot selection ---------------------------------------------------------------------------------
    def _choose(self, key: str) -> tuple[str, date] | None:
        from brain_nexus.publishing.calendar import topic_key

        spec = SCENARIOS[key]
        channel = f"{self.brand_id}-{spec.platform}-{spec.channel_no}"
        st, body = self.api.get("/sandbox/v1/calendar/entries", self.author,
                                {"channel_id": channel, "brand_id": self.brand_id, "include_inactive": "false"})
        rows = self.api.ok(st, body, 200)["items"]
        keys = {r["topic_key"] for r in rows}
        slots = {(r["planned_date"], r["slot_local"]) for r in rows}
        topic = next((t for t in self.cfg.topics if topic_key(t) not in keys), None)
        if topic is None:
            return None
        d = date.today() + timedelta(days=self.cfg.planned_date_offset_days)
        # the runner's negative check also probes d + 1 (refused before insert), so only d must be free
        while (d.isoformat(), spec.slot) in slots:
            d += timedelta(days=2)
        return topic, d

    def run(self, key: str) -> ScenarioReport:
        if self._login is None:
            self._login = self.login()
        login = StageRecord(**{**self._login.__dict__, "evidence": dict(self._login.evidence)})
        choice = self._choose(key) if login.status is StageStatus.PASS else None
        if choice is None:
            spec = SCENARIOS[key]
            rep = ScenarioReport(scenario=key, title=spec.title, workflow_id=spec.workflow_id, brand_id=self.brand_id,
                                 channel_id=f"{self.brand_id}-{spec.platform}-{spec.channel_no}")
            why = ("needs a successful login" if login.status is not StageStatus.PASS else
                   "DEMO_TOPICS_EXHAUSTED: every configured topic already has an active entry on this channel; "
                   "add topics to the demo config (nothing was cancelled or deleted)")
            rep.stages = [login] + [StageRecord(index=i + 2, name=n, status=StageStatus.BLOCKED, reason=why)
                                    for i, n in enumerate(STAGES)]
            self._write(rep)
            return rep
        self.topic, self.planned_date = choice
        rep = super().run(key)
        for s in rep.stages:
            s.index += 1
        rep.stages.insert(0, login)
        rep.observations.append(f"Demo brand {self.cfg.brand_name} ({self.cfg.approval_status}); topic "
                                f"'{self.topic}' planned {self.planned_date.isoformat()}.")
        self._write(rep)
        return rep

    def _write(self, rep: ScenarioReport) -> None:
        d = self.out_dir / rep.scenario
        d.mkdir(parents=True, exist_ok=True)
        data = rep.as_dict() | {"demo": {"run_id": self.run_id, "brand_name": self.cfg.brand_name,
                                         "approval_status": self.cfg.approval_status, "topic": self.topic,
                                         "stage_numbering": "1 login, 2..14 runner stages"}}
        (d / "report.json").write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        (d / "report.md").write_text(rep.markdown(), encoding="utf-8")

    def media_files(self, key: str) -> list[dict[str, Any]]:
        mdir = self.out_dir / key / "artifacts" / "media"
        out = []
        for f in sorted(mdir.glob("*")) if mdir.is_dir() else []:
            if f.is_file() and f.suffix.lower() in MIME:
                out.append({"path": f.relative_to(self.out_dir).as_posix(), "mime_type": MIME[f.suffix.lower()],
                            "bytes": f.stat().st_size, "sha256": _sha(f), "synthetic": True, "publish": "BLOCKED"})
        return out

    def run_all(self, keys: list[str]) -> list[ScenarioReport]:
        reports = [self.run(k) for k in keys]
        self.out_dir.mkdir(parents=True, exist_ok=True)
        lines = [f"# BRAIN NEXUS demonstration run `{self.run_id}` ({self.cfg.brand_name}; synthetic sandbox)", "",
                 "Nothing was published, spent or sent to a real provider. Approvals are SANDBOX_SYNTHETIC; "
                 "analytics are recorded synthetic observations; holds are reported as holds.", "",
                 "| Scenario | Workflow | Outcome | " + " | ".join(str(i) for i in range(1, 15)) + " | Negatives |",
                 "|---|---|---|" + "---|" * 14 + "---|"]
        for r in reports:
            cells = " | ".join(s.status.value for s in r.stages)
            neg = ("PASS" if all(n.passed for n in r.negatives) else "FAIL") if r.negatives else "-"
            lines.append(f"| [{r.scenario}]({r.scenario}/report.md) | {r.workflow_id} | {r.outcome} | {cells} | {neg} |")
        lines += ["", "Stages: " + "; ".join(f"{i} {n}" for i, n in enumerate(DEMO_STAGES, start=1)), ""]
        (self.out_dir / "index.md").write_text("\n".join(lines), encoding="utf-8")
        manifest = {
            "schema": "bn.demo_run.v1", "run_id": self.run_id, "brand_id": self.cfg.brand_id,
            "brand_name": self.cfg.brand_name, "approval_status": self.cfg.approval_status,
            "stages": list(DEMO_STAGES),
            "scenarios": [{"scenario": r.scenario, "title": r.title, "workflow_id": r.workflow_id,
                           "channel_id": r.channel_id, "outcome": r.outcome,
                           "stages": [{"index": s.index, "name": s.name, "status": s.status.value,
                                       "reason": s.reason[:600]} for s in r.stages],
                           "negatives": [{"name": n.name, "passed": n.passed} for n in r.negatives],
                           "media": self.media_files(r.scenario),
                           "report": f"{r.scenario}/report.md"} for r in reports],
            "synthetic": True, "real_publication": False, "real_spend": False, "real_provider_calls": False}
        (self.out_dir / "demo_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        (self.out_dir / "summary.json").write_text(json.dumps(
            {"scenarios": [{"scenario": r.scenario, "workflow_id": r.workflow_id, "outcome": r.outcome,
                            "stages": {s.index: s.status.value for s in r.stages},
                            "negatives_passed": bool(r.negatives) and all(n.passed for n in r.negatives)}
                           for r in reports], "synthetic": True}, indent=2), encoding="utf-8")
        return reports

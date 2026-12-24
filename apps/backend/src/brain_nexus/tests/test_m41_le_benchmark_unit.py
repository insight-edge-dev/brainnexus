"""Mission 41 Lane E (operator-approved beyond RC4, DB-free): the typed benchmark definition, the maximum-cost plan
(ESTIMATED / PENDING_OWNER, conflicts with the proposed limits never hidden), the provider readiness matrix (5 x 15,
every cell backed by a tool output, a code path or PENDING_OWNER / HELD; no value or identifier survives the
reduction) and the human-only guards of ``scripts/benchmark_m41.py``. No database, no network, no provider.
"""

from __future__ import annotations

import importlib.util
import io
import json
import re
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from brain_nexus.connectors import activation_b91 as act
from brain_nexus.media import video_tasks as vt
from brain_nexus.media.benchmark import LABEL, NOT_REPORTED_MOCK, costs
from brain_nexus.media.benchmark import readiness as rd
from brain_nexus.media.benchmark.definition import (
    NARRATION_SAMPLE_MAX_CHARS,
    PRESENTER_SCRIPT_MAX_CHARS,
    definition,
    digest,
)

BACKEND = Path(__file__).resolve().parents[3]
REPO = BACKEND.parents[1]
TESTS = Path(__file__).resolve().parent
LIVE = {"text": "openai", "narration": "elevenlabs", "presenter": "heygen"}


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"m41le_{name}", BACKEND / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _emitted(fn, *a) -> tuple[int, list[dict]]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = fn(*a)
    return code, [json.loads(x) for x in buf.getvalue().splitlines() if x.startswith("{")]


# ---- definition ------------------------------------------------------------------------------------------------
def test_definition_has_the_twelve_deliverables_of_the_benchmark():
    d = definition()
    assert d.schema_id == "bn.benchmark.m41.v1" and len(d.definition_sha256) == 64
    assert d.definition_sha256 == digest(d) == definition().definition_sha256  # stable, versioned
    cats = [x.category for x in d.deliverables]
    assert [x.deliverable_id for x in d.deliverables] == [f"D{i:02d}" for i in range(1, 13)]
    assert cats.count("static_graphic") == 3 and cats.count("youtube_thumbnail") == 2
    for one in ("financial_infographic", "carousel", "motion_graphic", "faceless_short", "presenter_short",
                "hybrid_short", "longform"):
        assert cats.count(one) == 1, one
    for x in d.deliverables:
        assert x.platform in ("whatsapp", "youtube") and x.aspect and x.format_key and x.workflow_id
        assert x.steps and all(s.role for s in x.steps) and x.knowledge_refs and x.brief.topic
        assert x.compliance["financial"] is True and "FINANCE_DISCLAIMER" in x.compliance["disclaimer"]
        if x.kind == "video":
            assert x.min_duration_ms and x.max_duration_ms and x.min_duration_ms < x.max_duration_ms
        if x.kind == "thumbnail":
            assert x.content_of in ("D09", "D12") and d.deliverable(x.content_of).kind == "video"
    # an active topic is unique per calendar channel (production pipeline): only a thumbnail shares its video's
    seen: dict[tuple[str, str], str] = {}
    from brain_nexus.publishing.calendar import topic_key

    for x in d.deliverables:
        key = (x.production_pipeline, topic_key(x.production_topic))
        if key in seen:
            assert x.content_of == seen[key] or d.deliverable(seen[key]).content_of == x.deliverable_id, (x, key)
        seen.setdefault(key, x.deliverable_id)


def test_every_copy_sentence_passes_the_claim_ledger_whatever_the_seed_puts_on_screen():
    """The brief builder runs the deterministic policy and claim ledger on the text the seed-chosen layout and hook
    show (a myth only appears in a myth/fact unit or a myth hook). Every text of the topic the builder resolves (this
    copy + the playbook structure it keeps) must pass on its own, so no seed can refuse a brief; a debunked myth is
    still typed by its words (the gate is not weakened for it)."""
    import dataclasses

    from brain_nexus.agents.central_brain import compliance as cp
    from brain_nexus.media.creative import brief as cb

    def texts(v):
        if isinstance(v, str):
            yield v
        elif isinstance(v, dict):
            for one in v.values():
                yield from texts(one)
        elif isinstance(v, (list, tuple)):
            for one in v:
                yield from texts(one)
        elif dataclasses.is_dataclass(v):
            for f in dataclasses.fields(v):
                yield from texts(getattr(v, f.name))

    flagged, seen = [], 0
    for x in definition().deliverables:
        topic = cb._resolve_topic(cb.BriefRequest(**x.brief.item()))
        for f in dataclasses.fields(topic):
            if f.name in ("key", "match", "objective", "audience_level"):  # identifiers, never shown
                continue
            for s in (s for t in texts(getattr(topic, f.name)) for s in cp.split_sentences(t)):
                seen += 1
                policy = [p.rule for p in cp.content_policy(s + "\n" + cp.FINANCE_DISCLAIMER, financial=True,
                                                            max_chars=10_000) if p.severity in ("BLOCK", "HOLD")]
                if cp._kind(s) in ("PREDICTIVE", "REGULATED") or policy:
                    flagged.append((x.deliverable_id, f.name, s, policy))
    assert seen > 100 and flagged == []
    # the same rules still refuse the myth version 2026-12-24.1 carried ("always" is typed PREDICTIVE)
    assert [c.status for c in cp.claim_ledger("A stop-loss always fills at the exact level.")] == ["PROHIBITED"]


def test_stages_samples_and_bounds():
    d = definition()
    first, full = d.stage("first"), d.stage("full")
    assert first.deliverables == ("D01", "D10") and first.samples == ("L1", "L2", "L3", "L4")
    assert first.live == "DEFINED" and full.live == "NOT_DEFINED" and len(full.deliverables) == 12
    assert [s.live_provider for s in d.samples] == ["openai", "elevenlabs", "heygen", None]
    l2, l3 = d.sample("L2"), d.sample("L3")
    assert len(l2.text) <= NARRATION_SAMPLE_MAX_CHARS == 600 and len(l3.text) <= PRESENTER_SCRIPT_MAX_CHARS
    # the presenter script is bounded so its billable bound is ONE 60 s increment (never truncated)
    assert vt.duration_bound_s(l3.text, billing_increment_s=60) == 60
    assert vt.duration_bound_s("word " * 120, billing_increment_s=60) > 60  # a longer script would bill more
    # the composed video places the presenter clip on its presenter section
    secs = d.composed_script["sections"]
    assert secs[l3.section_index]["kind"] == "presenter" and secs[l2.section_index]["text"] == l2.text
    text = json.dumps(d.model_dump(mode="json")).lower()
    for banned in ("guarantee", "risk-free", "profit target", "returns of", "% return", "get rich"):
        assert banned not in text  # educational: no performance promise, no invented result


# ---- maximum cost per operation -------------------------------------------------------------------------------------
def test_first_stage_live_plan_states_every_maximum_and_the_conflicts():
    p = costs.stage_plan("first", LIVE, backend="cloudinary", live_scope=True)
    lines = {(x["item"], x["step"]): x for x in p["lines"]}
    assert lines[("L1", "artwork")]["label"] == "PENDING_OWNER"  # no OWNER_VERIFIED per-image ceiling
    n = lines[("L2", "narration")]
    assert n["label"] == "ESTIMATED" and n["max_microcredits"] == 48_000  # 600 chars x USD 0.08 / 1K (AI-read)
    h = lines[("L3", "presenter")]
    assert h["label"] == "ESTIMATED" and h["max_usd_low"] == "3.0000" and h["max_usd_high"] == "6.0000"
    assert h["max_microcredits"] == 6_000_000  # ONE 60 s increment at the USD 6 / min planning ceiling
    assert lines[("L4", "composition")]["label"] == "NONE"
    assert all(lines[(i, "store")]["label"] == "PENDING_OWNER" for i in ("L1", "L2", "L3", "L4"))
    assert p["stage_maximum"].startswith("PENDING_OWNER")
    codes = {c["code"] for c in p["conflicts"]}
    assert {"ESTIMATE_ABOVE_PROPOSED_PER_REQUEST_LIMIT", "ESTIMATE_ABOVE_PROPOSED_TOTAL_LIMIT",
            "ESTIMATE_ABOVE_M40_PLAN_CAP"} <= codes  # the HeyGen worst case vs the proposal: never hidden
    # at the planning ceiling even ONE second of HeyGen output exceeds the proposed per-request limit
    assert act.PROPOSED_BUDGET.per_request_max_microcredits < h["max_microcredits"] // 60
    # Mission 43 (D5): only finished files are uploaded, one GO request each, and the stage fits one GO
    assert p["store_uploads"] == {"planned_uploads": costs.STAGE_STORE_UPLOADS["first"],
                                  "go_max_requests": act.GO_MAX_REQUESTS, "fits_one_go": True,
                                  "basis": p["store_uploads"]["basis"]}
    stage = definition().stage("first")
    assert sorted(costs.FIRST_STAGE_FINALS) == sorted([*stage.deliverables, "L4"])  # L1-L3 are inputs: never uploaded
    assert costs.STAGE_STORE_UPLOADS["first"] == sum(costs.FIRST_STAGE_FINALS.values()) <= act.GO_MAX_REQUESTS == 10
    assert "ESTIMATED" in p["store_uploads"]["basis"]
    assert {i: lines[(i, "store")]["units"]["uploads"] for i in ("L1", "L2", "L3", "L4")} == {
        "L1": 0, "L2": 0, "L3": 0, "L4": costs.FIRST_STAGE_FINALS["L4"]}
    assert not [c for c in p["conflicts"] if c["code"] == "STAGE_UPLOADS_ABOVE_GO_MAX_REQUESTS"]
    # a stage that would not fit is still stated, never hidden
    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(costs.STAGE_STORE_UPLOADS, "first", act.GO_MAX_REQUESTS + 1)
        store = costs.store_conflicts("first", "cloudinary")
        assert [c["code"] for c in store] == ["STAGE_UPLOADS_ABOVE_GO_MAX_REQUESTS"]
        assert store[0]["provider_id"] == "cloudinary" and "CLOUDINARY_GO_UPLOADS_INSUFFICIENT" in store[0]["detail"]
    # a local store has no upload ceiling; the full stage has no live definition
    assert costs.stage_plan("first", LIVE, backend="local", live_scope=True)["store_uploads"] is None
    assert costs.store_uploads("full", "cloudinary")["planned_uploads"] is None
    assert costs.store_conflicts("full", "cloudinary") == []


def test_mock_plan_spends_nothing_and_says_so():
    p = costs.stage_plan("first", {"text": "mock", "narration": "mock", "presenter": "mock"}, backend="local",
                         live_scope=False)
    assert p["stage_maximum"].startswith("NONE / SYNTHETIC")
    assert p["estimated_known_usd_low"] is None and p["estimated_known_usd_high"] is None  # not reported, not 0
    assert not p["pending_owner"]


# ---- the media store's write decision ------------------------------------------------------------------------------
def test_the_store_write_decision_is_the_cloudinary_store_s_own(tmp_path):
    from brain_nexus.media.benchmark.runner import store_write_codes
    from brain_nexus.media.cloudinary_store import CloudinaryNotAuthorized
    from brain_nexus.media.store import LocalAssetStore

    class Gov:
        def __init__(self, codes):
            self.codes, self.asked = codes, []

        def require(self, tenant_id, op):
            self.asked.append((tenant_id, op))
            if self.codes:
                raise CloudinaryNotAuthorized(self.codes)

    class Store:
        backend = "cloudinary"

        def __init__(self, gov):
            self.gov, self.settings = gov, type("S", (), {"allowed_tenants": ("tenant-a",)})()

    g = Gov(["HUMAN_GO_MISSING", "OWNER_VERIFICATION_PENDING"])
    assert store_write_codes(Store(g), "tenant-a") == ["HUMAN_GO_MISSING", "OWNER_VERIFICATION_PENDING"]
    assert g.asked == [("tenant-a", "write")]
    assert store_write_codes(Store(Gov([])), "tenant-a") == []
    assert store_write_codes(Store(Gov([])), "tenant-b") == ["TENANT_NOT_ALLOWLISTED"]
    # another backend has no Cloudinary decision (a live run refuses it as CLOUDINARY_NOT_SELECTED)
    assert store_write_codes(LocalAssetStore(tmp_path), "tenant-a") == []
    assert store_write_codes(None, "tenant-a") == []


# ---- readiness matrix ------------------------------------------------------------------------------------------------
RAW_SECRETISH = {
    "ready": False, "network_calls": 0,
    "checks": [{"check": "api_key", "status": "MISSING", "codes": ["API_KEY_MISSING"], "value": "sk-test-SECRETVALUE"},
               {"check": "consent", "status": "PENDING_OWNER", "code": "CONSENT_MISSING",
                "avatar_id": "look_PRIVATE_ID", "account_id": "acct-PRIVATE"}],
    "missing": [{"code": "PURCHASE_PENDING", "detail": "wallet acct-PRIVATE"}, "RATE_PENDING_OWNER"],
    "voice_id": "voice-PRIVATE", "project_id": "proj-PRIVATE",
}


def test_reduce_tool_keeps_codes_and_presence_only():
    out = json.dumps([rd.reduce_tool("heygen", RAW_SECRETISH),
                      rd.reduce_tool("youtube", {"status": "NOT_READY", "project_id": "proj-PRIVATE",
                                                 "credentials": {"GOOGLE_CLIENT_ID": "present",
                                                                 "YOUTUBE_REFRESH_TOKEN": "tok-PRIVATE"},
                                                 "reasons": [{"code": "NO_CHANNEL", "detail": "acct-PRIVATE"}]}),
                      rd.reduce_tool("cloudinary", {"ready": False, "credentials": {
                          "CLOUDINARY_API_KEY": {"present": True, "source": "env", "value": "SECRETVALUE"}},
                          "blockers": ["CONFIG_MISSING"], "backend_selected": "acct-PRIVATE"})])
    assert "PRIVATE" not in out and "SECRETVALUE" not in out and "sk-test" not in out
    assert "API_KEY_MISSING" in out and "PURCHASE_PENDING" in out and "CONFIG_MISSING" in out
    assert '"YOUTUBE_REFRESH_TOKEN": "absent"' in out  # a non-"present" value reads absent, never echoed


def _paths(cell: dict) -> tuple[list[str], list[str]]:
    txt = " ".join(str(cell.get(k) or "") for k in ("source", "tool"))
    files = [p.rstrip(".,;") for p in re.findall(r"(?:apps|docs)/[A-Za-z0-9_./-]+", txt)]
    return files, re.findall(r"test_[a-z0-9_]+\.py", txt)


def test_matrix_is_five_by_fifteen_and_every_cell_is_backed():
    m = rd.matrix({p: rd.reduce_tool(p, {}) for p in rd.PROVIDERS},
                  plan=costs.stage_plan("first", LIVE, backend="cloudinary", live_scope=True))
    assert m["providers"] == ["openai", "elevenlabs", "heygen", "cloudinary", "youtube"] and len(m["checks"]) == 15
    assert m["label"] == LABEL and m["network_calls"] == 0 and m["ready_for_live_first_stage"] is False
    for row in m["rows"]:
        assert [c["check"] for c in row["cells"]] == [k for k, _ in rd.CHECKS]
        for c in row["cells"]:
            assert c["status"] in rd.STATUSES and c["detail"]
            if c["status"] in ("READY", "MISSING", "IMPLEMENTED"):  # backed by a tool output or a code path
                assert c.get("source") or c.get("tool"), (row["provider_id"], c["check"])
            files, tests = _paths(c)
            assert all((REPO / f).exists() for f in files), (row["provider_id"], c["check"], files)
            assert all((TESTS / t).is_file() for t in tests), (row["provider_id"], c["check"], tests)
        cred = row["cells"][0]
        assert cred["check"] == "credential_presence" and cred["recorded_presence"]["source"] == rd.NAMES_ONLY_RECORD
    cells = {(r["provider_id"], c["check"]): c for r in m["rows"] for c in r["cells"]}
    assert cells[("heygen", "budget_configuration")]["status"] == "HELD"  # the conflict, stated
    assert "CONFLICT" in cells[("heygen", "budget_configuration")]["detail"]
    assert cells[("youtube", "permissions")]["status"] == "HELD"  # never uploads, no OAuth by the AI
    assert cells[("heygen", "external_audio_compatibility")]["status"] == "HELD"
    assert cells[("openai", "maximum_possible_charge")]["value"]["label"] == "PENDING_OWNER"
    # with every activation record present (the API overlay) the permissions cell reads READY, nothing else moves
    live = rd.matrix({}, live_records={p: {k: True for k in act.KINDS} for p in rd.FIRST_STAGE_PROVIDERS})
    assert {r["provider_id"]: r["cells"][5]["status"] for r in live["rows"]}["heygen"] == "READY"
    assert live["ready_for_live_first_stage"] is False  # consents, rates, budget conflict: still blocking


def test_a_ready_cell_needs_every_named_check_to_pass():
    def pricing(*checks: dict) -> dict:
        m = rd.matrix({"openai": {"checks": list(checks)}})
        return next(c for r in m["rows"] if r["provider_id"] == "openai" for c in r["cells"]
                    if c["check"] == "current_pricing")

    ok = {"check": "pricing", "status": "PASS", "codes": []}
    # docs-read prices: the tool's pricing check passes while the owner has verified no rate -> never READY
    held = pricing(ok, {"check": "owner_verification", "status": "FAIL", "codes": ["OWNER_VERIFICATION_PENDING"]})
    assert held["status"] == "PENDING_OWNER" and held["codes"] == ["OWNER_VERIFICATION_PENDING"]
    # a check that did not pass blocks the cell even when the tool gives no code
    assert pricing(ok, {"check": "owner_verification", "status": "NOT_CHECKED", "codes": []})["status"] == \
        "PENDING_OWNER"
    assert pricing(ok, {"check": "owner_verification", "status": "PASS", "codes": []})["status"] == "READY"


def test_committed_matrix_is_consistent_and_names_only():
    path = REPO / "docs" / "sandbox" / "M41_PROVIDER_READINESS.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    again = rd.matrix(saved["tools_reduced"], plan={"lines": saved["plan_lines"]},
                      generated_on=saved["generated_on"])
    assert saved["rows"] == again["rows"] and saved["counts"] == again["counts"]
    assert saved["network_calls"] == 0 and saved["ready_for_live_first_stage"] is False
    assert sum(saved["counts"].values()) == 75 and saved["definition"]["definition_sha256"] == digest(definition())
    raw = path.read_text(encoding="utf-8")
    for pattern in (r"sk-[A-Za-z0-9]{8,}", r"cloudinary://", r"https?://[^\s\"]*\?", r"[A-Za-z0-9]{32,}"):
        hits = [h for h in re.findall(pattern, raw) if not re.fullmatch(r"[0-9a-f]{64}", h)]
        assert hits == [], (pattern, hits[:3])


def test_generator_reduces_tool_outputs_offline(monkeypatch, tmp_path):
    gen = _load("m41_provider_readiness")
    monkeypatch.setattr(gen, "run_tool", lambda prov: RAW_SECRETISH)
    monkeypatch.setattr(gen, "youtube_readiness", lambda: {"status": "NOT_READY", "credentials": {}})
    out = tmp_path / "m.json"
    code, lines = _emitted(gen.main, ["--out", str(out)])
    assert code == 0 and lines[-1]["network_calls"] == 0 and out.is_file()
    data = out.read_text(encoding="utf-8")
    assert "PRIVATE" not in data and "SECRETVALUE" not in data and json.loads(data)["counts"]
    code, lines = _emitted(gen.main, ["--out", str(out), "--check"])
    assert code == 0 and lines[-1]["check"] == "UNCHANGED"


# ---- CLI guards ------------------------------------------------------------------------------------------------
def test_cli_plan_is_offline(monkeypatch):
    cli = _load("benchmark_m41")
    code, lines = _emitted(cli.main, ["plan", "--stage", "first", "--mode", "live"])
    assert code == 0 and lines[0]["event"] == "plan" and lines[0]["network_calls"] == 0
    assert lines[0]["definition_sha256"] == digest(definition())
    assert lines[0]["stage_maximum"].startswith("PENDING_OWNER")


def test_cli_live_run_is_refused_for_an_ai_session_before_any_database_access(monkeypatch):
    cli = _load("benchmark_m41")
    monkeypatch.setenv("CLAUDECODE", "1")

    def no_db(*_a, **_k):
        raise AssertionError("no database access before the human guard")

    monkeypatch.setattr(cli, "_client", no_db)
    code, lines = _emitted(cli.main, ["run", "--tenant", "tenant-x", "--brand", "brand-x", "--mode", "live",
                                      "--stage", "full"])
    assert code == 2 and lines[-1]["event"] == "refused" and lines[-1]["network_calls"] == 0
    assert set(lines[-1]["codes"]) == {"AGENT_OR_CI_SESSION", "OPERATOR_ID_REQUIRED", "CONFIRM_SPEND_REQUIRED",
                                       "MAX_MICROCREDITS_REQUIRED", "LIVE_STAGE_NOT_DEFINED"}


@pytest.mark.parametrize("env,code", [({"GITHUB_ACTIONS": "true"}, "AGENT_OR_CI_SESSION"),
                                      ({}, "INTERACTIVE_TERMINAL_REQUIRED")])
def test_human_guard(env, code):
    cli = _load("benchmark_m41")
    assert cli.human_guard(env, io.StringIO(), io.StringIO()) == code


def test_not_reported_wording():
    assert NOT_REPORTED_MOCK == "not reported (mock provider)" and "operator-approved beyond RC4" in LABEL


def test_the_paid_picture_goes_into_its_own_graphic_only_and_a_mock_never_does():
    from brain_nexus.media.benchmark.runner import _sample_picture
    from brain_nexus.media.creative.brief import ARTWORK_LED, BriefRequest, build_batch

    d = definition()

    def l1(**kw):
        a = {"role": "provider_artwork_image", "sha256": "a" * 64, "synthetic": False, **kw}
        return {"L1": {"status": "SUCCEEDED", "assets": [a]}}

    assert _sample_picture(d, "D01", l1()) == "a" * 64
    assert _sample_picture(d, "D10", l1()) is None and _sample_picture(d, "D01", {}) is None
    assert _sample_picture(d, "D01", l1(synthetic=True)) is None
    assert _sample_picture(d, "D01", {"L1": {**l1()["L1"], "status": "FAILED"}}) is None
    # the graphic that receives it shows the picture large; every other item keeps its own layout rule
    assert [x.deliverable_id for x in d.deliverables if x.brief.item().get("artwork_led")] == ["D01"]
    brief = build_batch(tenant_id="t", brand_id="b", requests=[BriefRequest(**d.deliverable("D01").brief.item())],
                        seed="s").briefs[0]
    assert brief.visual.design.layout_family in ARTWORK_LED

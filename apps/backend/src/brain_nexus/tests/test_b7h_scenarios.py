"""Batch 7 lane H: four end-to-end product scenarios over the existing sandbox API (DB-backed; disposable DB and
throwaway Temporal via ``./dev.sh test backend``; brand-b7h inserted here).

WhatsApp educational W06, YouTube Shorts W09, YouTube long-form W08 and static creative W10 each chain 13 stages
(brand selection -> W02/W03 + memory search -> Central Brain plan -> mock-provider draft -> UNVERIFIED claims ->
compliance -> creative specs -> preview rendering -> independent synthetic approval -> W14 preparation -> synthetic
receipt -> W16 synthetic observations -> W18). Gates are never weakened: rendering is HELD until Lane C (full render),
W18 is HELD because synthetic-only evidence cannot drive optimization. Every scenario also proves that unauthorized
financial content is blocked, real publishing is refused and spending is refused, and the database confirms zero
publish records, zero provider requests and only synthetic mock reservations. Artifacts go to ``tmp_path``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess, render_adapter
from brain_nexus.scenarios.api import Api, Identity
from brain_nexus.scenarios.records import StageStatus
from brain_nexus.scenarios.runner import SCENARIOS, ScenarioRunner
from brain_nexus.tests.conftest import T1

B, P = "brand-b7h", "prop-b7h-std"
TAG = "t7h"
PASS_STAGES = (1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12)


@pytest.fixture(scope="module")
def principals():
    return inprocess.principals(T1, B, P, TAG)


@pytest.fixture(scope="module")
def client(db, settings, admin_engine, principals):
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=B, property_id=P)
    with inprocess.build_client(settings, db, principals.table) as c:
        yield c


@pytest.fixture(scope="module")
def out_dir(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("b7h-scenarios")


@pytest.fixture(scope="module")
def reports(client, principals, out_dir):
    runner = ScenarioRunner(Api(client), author=principals.author, approver=principals.approver,
                            operator=principals.operator, brand_id=B, property_id=P, out_dir=out_dir, run_tag=TAG)
    return {r.scenario: r for r in runner.run_all(list(SCENARIOS))}


@pytest.mark.parametrize("key", list(SCENARIOS))
def test_scenario_stages_pass_or_hold_with_reason(reports, key):
    rep = reports[key]
    st = {s.index: s for s in rep.stages}
    assert len(st) == 13 and rep.workflow_id == SCENARIOS[key].workflow_id
    failed = {i: (s.status.value, s.reason) for i, s in st.items() if s.status is not StageStatus.PASS
              and i in PASS_STAGES}
    assert not failed, failed
    assert st[3].evidence["spec_workflow_id"] == rep.workflow_id and st[3].evidence["spend"]["provider"] == "mock"
    assert st[5].evidence["all_unverified"] is True
    assert st[9].evidence["approver_kind"] == "SANDBOX_SYNTHETIC" and st[9].evidence["early_schedule"] == "NOT_APPROVED"
    assert st[9].evidence["requester_attempt"][0] == 403 and st[9].evidence["wrong_hash"] == "ASSET_HASH_MISMATCH"
    assert st[10].evidence["publish_state"] == "NOT_PUBLISHED" and "A29" in st[10].evidence["blocked_by_policy"]
    assert st[11].evidence["receipt"]["delivery"] == "SANDBOX_NO_EXTERNAL_CALL"
    assert st[12].evidence["verdict"] == "SYNTHETIC_ONLY" and st[12].evidence["self_decision"] == "SELF_APPROVAL"
    # stage 8: Lane C real rendering; PASS only if clean, an honest QA issue is HELD with its reason
    ev8 = st[8].evidence
    assert ev8["full_render"] is True and ev8["checks"]["sha256_verified"] is True, st[8].reason
    assert all(b["publish"] == "BLOCKED" and b["real_media_verified"] for b in ev8["bundles"])
    if ev8["issues"]:
        assert st[8].status is StageStatus.HELD and st[8].reason.startswith(render_adapter.ISSUES), st[8].reason
    else:
        assert st[8].status is StageStatus.PASS, st[8].reason
    # Lane F: memory evidence in the plan context; claim support only from human-APPROVED, non-model chunks
    ret = st[3].evidence["retrieval"]
    assert ret["memory_evidence"]["present"] and ret["memory_evidence"]["origin"].startswith("db:memory_chunks"), ret
    if rep.workflow_id in ("W09", "W08"):  # Lane F finalize summary (W12/W09/W08 only)
        res = ret["result_memory_evidence"]
        assert res["present"] and res["claim_support_ids"], res
        sup = [i for i in res["items"] if i["usage"] == "claim_support"]
        assert sup and all(i["origin"] == "human" and f"mem:{i['chunk_id']}" in res["claim_support_ids"]
                           for i in sup)
        assert all(i["usage"] != "claim_support" for i in res["items"] if i["origin"] == "model")
    # stage 13: W18 refuses synthetic-only evidence; nothing applied
    assert st[13].status is StageStatus.HELD and "synthetic" in st[13].reason, st[13].reason
    assert st[13].evidence["applied"] is False
    assert rep.outcome == "COMPLETED_WITH_HOLDS"
    assert (st[3].evidence["retrieval"]["brain_memory_linked"]) is True


@pytest.mark.parametrize("key", list(SCENARIOS))
def test_negative_checks_hold_in_every_scenario(reports, key):
    neg = {n.name: n for n in reports[key].negatives}
    assert set(neg) == {"unauthorized_financial_content_blocked", "real_publishing_refused", "spending_refused"}
    assert all(n.passed for n in neg.values()), {k: n.detail for k, n in neg.items() if not n.passed}
    fin = neg["unauthorized_financial_content_blocked"].detail
    assert fin["guaranteed_return_objective"]["status"] == "DENIED" and fin["signal_entry"] == [422, "POLICY_BLOCKED"]
    assert neg["spending_refused"].detail["openai_task"]["sent"] is False
    assert neg["real_publishing_refused"].detail["live_publishing"] is False


def test_artifacts_are_written_to_disk(reports, out_dir):
    expect = {
        "whatsapp": ["content.md", "message.txt", "media/whatsapp_static_creative.png", "render.json"],
        "shorts": ["content.md", "script.txt", "description.txt", "media/captions.srt", "media/captions.vtt",
                   "media/storyboard_preview.svg", "media/composition_manifest.json", "media/short_video.mp4",
                   "media/cover_thumbnail_9x16.jpg"],
        "longform": ["script.txt", "media/captions.srt", "media/captions.vtt", "media/storyboard_preview.svg",
                     "media/longform_video.mp4", "media/cover_thumbnail_16x9.jpg"],
        "static": ["content.md", "slides.md", "media/w10_slide_1.png", "media/layout_previews.json"],
    }
    for key, names in expect.items():
        d = out_dir / key
        for n in names:
            f = d / "artifacts" / n
            assert f.is_file() and f.stat().st_size > 0, f
        for n in ("claims.json", "compliance.json", "creative_spec.json", "approval.json", "schedule.json",
                  "receipt.json", "performance.json", "optimization.json", "research.json", "plan.json"):
            assert (d / "artifacts" / n).is_file(), (key, n)
        rep = json.loads((d / "report.json").read_text(encoding="utf-8"))
        assert rep["synthetic"] is True and rep["real_publication"] is False and len(rep["stages"]) == 13
        assert "| 8 | media rendering |" in (d / "report.md").read_text(encoding="utf-8")
        for s in reports[key].stages:  # every listed artifact exists
            assert all((d / a).is_file() for a in s.artifacts), (key, s.index)
    sh = out_dir / "shorts" / "artifacts"
    assert (sh / "media" / "captions.vtt").read_text(encoding="utf-8").startswith("WEBVTT")
    assert (sh / "media" / "storyboard_preview.svg").read_text(encoding="utf-8").startswith("<svg")
    assert (sh / "media" / "short_video.mp4").read_bytes()[4:8] == b"ftyp"
    assert (out_dir / "whatsapp" / "artifacts" / "media" / "whatsapp_static_creative.png").read_bytes()[:8] == \
        b"\x89PNG\r\n\x1a\n"
    assert "Not financial advice" in (out_dir / "whatsapp" / "artifacts" / "content.md").read_text(encoding="utf-8")
    assert "Chapters:" in (out_dir / "longform" / "artifacts" / "script.txt").read_text(encoding="utf-8")
    idx = (out_dir / "index.md").read_text(encoding="utf-8")
    assert all(f"[{k}]" in idx for k in SCENARIOS)


def test_database_confirms_no_publication_no_provider_request_no_real_spend(reports, admin_engine):
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM publish_records WHERE brand_id=:b"), {"b": B}).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM provider_requests WHERE brand_id=:b"), {"b": B}).scalar_one() == 0
        res = c.execute(text("SELECT provider_id, synthetic FROM spend_reservations WHERE brand_id=:b"),
                        {"b": B}).all()
        assert res and all(r[0] == "mock" and r[1] is True for r in res)
        appr = c.execute(text("SELECT decision, approver_kind, approver_human, source, synthetic, author_id,"
                              " approver_id FROM approvals WHERE brand_id=:b"), {"b": B}).mappings().all()
        decided = [a for a in appr if a["decision"] == "GO"]
        assert len(decided) >= 8  # 4 content + 4 W16 reports
        assert all(a["approver_kind"] == "SANDBOX_SYNTHETIC" and a["approver_human"] is False and a["synthetic"]
                   and a["source"] != "PRIVATE_ACTUAL" and a["approver_id"] != a["author_id"] for a in decided)
        assert c.execute(text("SELECT count(*) FROM schedule_intents WHERE brand_id=:b AND"
                              " publish_state<>'NOT_PUBLISHED'"), {"b": B}).scalar_one() == 0


def test_runner_refuses_self_approval_identities(client, principals, tmp_path):
    api = Api(client)
    same = ScenarioRunner(api, author=principals.author, approver=principals.author, brand_id=B, property_id=P,
                          out_dir=tmp_path)
    with pytest.raises(ValueError, match="sandbox_approver|requester"):
        same.check_identities()
    both = ScenarioRunner(api, author=principals.operator, approver=principals.approver, brand_id=B, property_id=P,
                          out_dir=tmp_path)
    with pytest.raises(ValueError, match="must not hold sandbox_approver"):
        both.check_identities()
    assert "token" not in repr(principals.author).replace("token=<redacted>", "")


def test_script_in_process_run_and_persistent_refusal(settings, db, admin_engine, tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
    import run_scenarios

    rc = run_scenarios.main(["--out", str(tmp_path / "out"), "--scenario", "static", "--tenant-id", T1],
                            settings=settings, db=db)
    assert rc == 0
    summary = json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))
    assert [s["scenario"] for s in summary["scenarios"]] == ["static"] and summary["scenarios"][0]["negatives_passed"]
    assert (tmp_path / "out" / "static" / "artifacts" / "slides.md").is_file()

    persistent = settings.model_copy(update={"db": inprocess.SANDBOX_DB}) if hasattr(settings, "model_copy") else None
    if persistent is None:
        import dataclasses

        persistent = dataclasses.replace(settings, db=inprocess.SANDBOX_DB)
    assert run_scenarios.main(["--out", str(tmp_path / "refused")], settings=persistent) == run_scenarios.EXIT_REFUSED
    assert not (tmp_path / "refused").exists()
    with pytest.raises(inprocess.PersistentDatabaseRefused):
        inprocess.assert_target_allowed(persistent, allow_persistent_sandbox=False)
    inprocess.assert_target_allowed(persistent, allow_persistent_sandbox=True)  # explicit opt-in only
    # a remote backend always needs the explicit flag (it cannot be proven disposable); no request is made
    assert run_scenarios.main(["--out", str(tmp_path / "remote"), "--base-url", "http://127.0.0.1:9",
                               "--brand-id", B]) == run_scenarios.EXIT_REFUSED
    monkeypatch.delenv("BN_SCENARIO_REQUESTER_TOKEN", raising=False)
    assert run_scenarios.main(["--out", str(tmp_path / "remote"), "--base-url", "http://127.0.0.1:9",
                               "--brand-id", B, "--allow-persistent-sandbox"]) == run_scenarios.EXIT_REFUSED

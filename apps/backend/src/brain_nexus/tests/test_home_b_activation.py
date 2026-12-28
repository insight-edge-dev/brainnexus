"""Home lane B (2026-12-21): activation-readiness pieces that need no database (no network, no key, no spend).

Script gate (Central Brain script -> presenter), chunking (<= 5,000 chars, never truncated), catalog shape
validation + git-ignored cache + consent-aware selection view, the labelled mock catalog, the W09 short_presenter
consent use, the human-run catalog command's offline half, and the W08/W09 hook refusing a blocked script.
"""

from __future__ import annotations

import json
import socket
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from brain_nexus.media import presenter_catalog as pc
from brain_nexus.media.presenter_script import chunk_limit, chunk_script, presenter_script_gate
from brain_nexus.media.video_tasks import AvatarConsent, AvatarVideoTask, consent_problem, duration_bound_s
from brain_nexus.tests.wire_rules import wire_errors

TODAY = date(2026, 12, 21)
OK_REVIEW = "HOLD_FOR_HUMAN_APPROVAL"
INFO = [{"rule": "content_policy", "severity": "INFO", "detail": "none"}]


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def deny(self, address, *a, **k):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", deny)


def report(*verdicts, effect="NONE"):
    return {"claims": [{"verdict": v} for v in verdicts], "report_sha256": "f" * 64, "decision_effect": effect}


def consent(**kw):
    base = dict(avatar_id="look_abc", consent_ref="consent-test-only", subject="self", recorded_by="Owner Name",
                brands=("brand-a",), voice_ids=("voice_xyz",), expires_on=TODAY + timedelta(days=30),
                allowed_uses=("presenter_segment", "long_form_intro"))
    base.update(kw)
    return AvatarConsent(**base)


# ---- script gate --------------------------------------------------------------------------------------------------
def test_gate_ready_for_a_validated_reviewed_script_and_counts_pending_claims():
    s = "Diversification spreads risk. Markets move. Educational content only, not advice."
    g = presenter_script_gate(s, claims_report=report("SUPPORTED", "UNVERIFIED", "UNSUPPORTED"), validated_text=s,
                              policy_findings=INFO, review_decision=OK_REVIEW)
    assert g["decision"] == "READY" and g["reasons"] == [] and g["chunks"] == [s]
    assert g["claims_pending_human"] == 2 and g["source"] == "central_brain_script_stage"


@pytest.mark.parametrize("kw,code", [
    ({"claims_report": None}, "SCRIPT_UNVALIDATED"),
    ({"validated_text": "some other text"}, "SCRIPT_UNVALIDATED"),
    ({"claims_report": report("PROHIBITED")}, "SCRIPT_BLOCKED"),
    ({"claims_report": report("CONTRADICTED", "SUPPORTED")}, "SCRIPT_BLOCKED"),
    ({"policy_findings": [{"severity": "BLOCK", "rule": "no_guaranteed_outcomes"}]}, "SCRIPT_BLOCKED"),
    ({"policy_findings": None}, "SCRIPT_UNVALIDATED"),
    ({"review_decision": None}, "SCRIPT_UNREVIEWED"),
    ({"review_decision": "REJECT"}, "SCRIPT_UNREVIEWED"),
])
def test_gate_refuses_unvalidated_blocked_or_unreviewed_scripts(kw, code):
    s = "A short script. Educational content only, not advice."
    args = {"claims_report": report("UNVERIFIED"), "validated_text": s, "policy_findings": INFO,
            "review_decision": OK_REVIEW, **kw}
    g = presenter_script_gate(s, **args)
    assert g["decision"] == "REFUSED" and g["chunks"] == []
    assert any(r.startswith(code) for r in g["reasons"]), g["reasons"]


def test_gate_refuses_an_empty_script():
    g = presenter_script_gate("   ", claims_report=report(), validated_text="", policy_findings=INFO,
                              review_decision=OK_REVIEW)
    assert g["decision"] == "REFUSED" and any(r.startswith("SCRIPT_EMPTY") for r in g["reasons"])


def test_chunks_fit_heygen_and_the_clip_ceiling_and_nothing_is_truncated():
    limit = chunk_limit()
    assert limit <= 5000 and duration_bound_s("x" * limit) <= 300 and duration_bound_s("x" * (limit + 8)) > 300
    sents = [f"Sentence number {i} explains one idea about saving and risk." for i in range(120)]
    text = " ".join(sents)
    chunks = chunk_script(text, limit)
    assert len(chunks) >= 2 and all(len(c) <= limit for c in chunks)
    assert " ".join(chunks) == text  # every character kept, sentence boundaries respected
    assert all(c.endswith(".") for c in chunks)
    long_word = "y" * (limit * 2 + 5)
    assert [len(c) for c in chunk_script(long_word, limit)] == [limit, limit, 5]
    assert all(len(c) <= 100 for c in chunk_script("word " * 500, 100))


def test_gate_refuses_too_many_chunks_instead_of_truncating():
    text = " ".join(f"Sentence {i} is about long term saving habits and risk." for i in range(400))
    g = presenter_script_gate(text, claims_report=report(), validated_text=text, policy_findings=INFO,
                              review_decision=OK_REVIEW, max_clips=1)
    assert g["decision"] == "REFUSED" and any(r.startswith("SCRIPT_TOO_LONG") for r in g["reasons"])
    assert g["chunks"] == [] and g["chars"] == len(text)


# ---- W09 shorts: consent must name short_presenter ------------------------------------------------------------------
def test_short_presenter_needs_a_consent_naming_that_use():
    t = AvatarVideoTask(task_id="s1", script="Hi.", avatar_id="look_abc", voice_id="voice_xyz", aspect_ratio="9:16",
                        use="short_presenter")
    prob = consent_problem(t, "brand-a", {"look_abc": consent()}, as_of=TODAY)
    assert prob is not None and prob[0].startswith("AVATAR_USE_NOT_COVERED")
    ok = consent(allowed_uses=("short_presenter",))
    assert consent_problem(t, "brand-a", {"look_abc": ok}, as_of=TODAY) is None


# ---- catalog -------------------------------------------------------------------------------------------------------
AV = {"avatar_id": "look_abc", "name": "Studio Look", "avatar_type": "digital_twin", "gender": None,
      "default_voice_id": "voice_xyz", "supported_api_engines": ["avatar_iv"], "preferred_orientation": "landscape",
      "status": "ready"}
AV2 = {**AV, "avatar_id": "look_other", "name": "Other look"}
VO = {"voice_id": "voice_xyz", "name": "Calm", "language": "English", "gender": None, "mode": "tts",
      "status": "ready", "locale": "en-US"}


@pytest.mark.parametrize("kind,row", [
    ("avatars", {**AV, "extra_field": 1}),
    ("avatars", {**AV, "avatar_id": "bad id!"}),
    ("avatars", {**AV, "supported_api_engines": "avatar_iv"}),
    ("avatars", {**AV, "name": 5}),
    ("voices", {**VO, "voice_id": None}),
    ("voices", {**VO, "locale": "<script>"}),
    ("wallet", {"billing_type": "pay_as_you_go", "remaining_balance": -1, "currency": "USD"}),
    ("wallet", {"billing_type": "pay_as_you_go", "remaining_balance": True, "currency": "USD"}),
])
def test_catalog_shape_validation_fails_closed(kind, row):
    with pytest.raises(pc.CatalogError):
        pc.validate_rows(kind, [row])


def test_catalog_rejects_duplicates_and_unknown_kinds():
    with pytest.raises(pc.CatalogError):
        pc.validate_rows("avatars", [AV, AV])
    with pytest.raises(pc.CatalogError):
        pc.validate_rows("models", [])


def test_catalog_cache_round_trip_and_consent_aware_selection(tmp_path):
    path = tmp_path / ".local" / "heygen_catalog.json"
    assert pc.load_cache(path) is None
    s1 = pc.write_cache("avatars", [AV, AV2], scope="private", path=path)
    s2 = pc.write_cache("voices", [VO], scope="private", path=path)
    pc.write_cache("wallet", [{"billing_type": "pay_as_you_go", "remaining_balance": 5.0, "currency": "USD"}],
                   scope=None, path=path)
    assert s1["count"] == 2 and s2["count"] == 1 and "items" not in s1
    cache = pc.load_cache(path)
    assert cache["synthetic"] is False and len(cache["avatars"]["items"]) == 2 and cache["voices"]["items"][0] == VO
    v = pc.catalog_view(cache, {"look_abc": consent()}, brand_id="brand-a", use="long_form_intro", today=TODAY)
    by = {a["avatar_id"]: a for a in v["avatars"]}
    assert wire_errors(v) == [] and set(v["fetched"]) == {"avatars", "voices", "wallet"}  # otherwise the page refuses the answer
    assert v["state"] == "CACHED" and v["synthetic"] is False and v["wallet"]["remaining_balance"] == 5.0
    assert by["look_abc"]["selectable"] is True and by["look_abc"]["approved_voice_ids"] == ["voice_xyz"]
    assert by["look_other"]["selectable"] is False and by["look_other"]["consent"]["status"] == "MISSING"
    assert by["look_other"]["blocked_reason"].startswith("AVATAR_CONSENT_MISSING")
    # the same avatar is blocked for another brand, another use, after expiry, or with an AI recorder
    for kw, status in ((dict(brand_id="brand-b", use="long_form_intro", today=TODAY), "BRAND_NOT_COVERED"),
                       (dict(brand_id="brand-a", use="short_presenter", today=TODAY), "USE_NOT_COVERED"),
                       (dict(brand_id="brand-a", use="long_form_intro", today=TODAY + timedelta(days=31)),
                        "EXPIRED")):
        a = next(x for x in pc.catalog_view(cache, {"look_abc": consent()}, **kw)["avatars"]
                 if x["avatar_id"] == "look_abc")
        assert a["selectable"] is False and a["consent"]["status"] == status and a["approved_voice_ids"] == []
    ai = consent(recorded_by="Owner Name").model_copy(update={"recorded_by": "claude-agent"})
    a = pc.catalog_view(cache, {"look_abc": ai}, brand_id="brand-a", use="long_form_intro", today=TODAY)["avatars"][0]
    assert a["consent"]["status"] == "RECORDER_INVALID" and a["selectable"] is False


def test_invalid_cache_fails_closed_and_is_replaced_not_merged(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"schema": pc.SCHEMA, "synthetic": True, "avatars": {}}), encoding="utf-8")
    with pytest.raises(pc.CatalogError):
        pc.load_cache(path)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(pc.CatalogError):
        pc.load_cache(path)
    pc.write_cache("voices", [VO], scope="public", path=path)
    assert set(pc.load_cache(path)) == {"schema", "provider_id", "synthetic", "voices"}


def test_unavailable_and_mock_catalogs_are_labelled():
    v = pc.catalog_view(None, {}, brand_id="brand-a", use="short_presenter")
    assert v["state"] == "UNAVAILABLE" and v["avatars"] == [] and "human" in v["note"]
    m = pc.mock_catalog(use="short_presenter")
    assert m["state"] == "MOCK" and m["synthetic"] is True and m["source"] == "mock"
    assert [a["avatar_id"] for a in m["avatars"]] == ["mock-avatar"] and "MOCK CATALOG" in m["note"]
    with pytest.raises(pc.CatalogError):
        pc.mock_catalog(use="ad_spot")


def test_human_run_catalog_command_validates_then_caches_offline_half(tmp_path, capsys):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
    import heygen_tool

    path = tmp_path / "cat.json"
    assert heygen_tool.finish_catalog("avatars", [{**AV, "bogus": 1}], scope="private", cache=True, path=path) == 2
    assert not path.exists() and "CATALOG_SHAPE_INVALID" in capsys.readouterr().out
    assert heygen_tool.finish_catalog("avatars", [AV], scope="private", cache=False, path=path) == 0
    assert not path.exists()
    assert heygen_tool.finish_catalog("avatars", [AV], scope="private", cache=True, path=path) == 0
    got = pc.load_cache(path)["avatars"]["items"]
    assert [{k: a[k] for k in AV} for a in got] == [AV]
    # one unusable row is left out and counted, it never costs the list (Mission 44)
    assert heygen_tool.finish_catalog("avatars", [AV, {**AV, "bogus": 1}], scope="private", cache=True, path=path) == 0
    assert len(pc.load_cache(path)["avatars"]["items"]) == 1 and '"skipped": 1' in capsys.readouterr().out
    # the real read itself stays human-only: the guard refuses a non-interactive caller before any client exists
    args = heygen_tool.build_parser().parse_args(["catalog", "avatars"])
    assert heygen_tool.cmd_catalog(args) == 2
    assert "refused" in capsys.readouterr().out


# ---- W08/W09 hook: a blocked script never reaches the presenter endpoint ---------------------------------------
@pytest.mark.parametrize("key", ["shorts", "longform"])
def test_hook_refuses_a_blocked_script_without_calling_the_endpoint(tmp_path, key):
    from brain_nexus.agents.central_brain.production_b9c import presenter_segment_b

    (tmp_path / "artifacts").mkdir()
    (tmp_path / "artifacts" / "compliance.json").write_text(json.dumps({"review": {"decision": OK_REVIEW}}))
    calls = []
    api = SimpleNamespace(post=lambda *a, **k: calls.append(a) or (200, {}))
    ctx = SimpleNamespace(spec=SimpleNamespace(key=key), st={"dir": tmp_path}, api=api, who=None,
                          runner=SimpleNamespace(brand_id="brand-a", run_tag="abcd1234"),
                          _payload=lambda: "This fund has guaranteed returns of 20% every year. Buy now.",
                          _kn_full=lambda: [], _steps=lambda: {})
    ev: dict = {}
    presenter_segment_b(ctx, ev)
    seg = ev["presenter_segment"]
    assert seg["status"] == "REFUSED" and calls == [] and seg["clips"] == []
    assert any(r.startswith("SCRIPT_BLOCKED") for r in seg["script_gate"]["reasons"])
    assert seg["workflow_id"] == ("W09" if key == "shorts" else "W08") and seg["publish"] == "BLOCKED"


def test_hook_refuses_when_the_review_artifact_is_absent(tmp_path):
    from brain_nexus.agents.central_brain.production_b9c import presenter_segment_b

    calls = []
    ctx = SimpleNamespace(spec=SimpleNamespace(key="longform"), st={"dir": tmp_path},
                          api=SimpleNamespace(post=lambda *a, **k: calls.append(a) or (200, {})), who=None,
                          runner=SimpleNamespace(brand_id="brand-a", run_tag="abcd1234"),
                          _payload=lambda: "Saving early helps. Educational content only, not advice.",
                          _kn_full=lambda: [], _steps=lambda: {})
    ev: dict = {}
    presenter_segment_b(ctx, ev)
    assert ev["presenter_segment"]["status"] == "REFUSED" and calls == []
    assert any(r.startswith("SCRIPT_UNREVIEWED") for r in ev["presenter_segment"]["script_gate"]["reasons"])

"""Batch 8 lane F: client demonstration (DB-backed; disposable DB + throwaway Temporal via ``./dev.sh test backend``).

The SYNTHETIC demo brand config validates fail-closed; ``demo_init`` is idempotent and additive; ``demo_run`` drives
the existing API end to end (1 login .. 14 optimization) for the W10 carousel and WhatsApp W06 scenarios, rotates
topics on re-run instead of colliding with active calendar entries, writes a manifest of rendered media, and leaves
zero publish records, zero provider requests and only synthetic mock reservations. Artifacts go to ``tmp_path``.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from brain_nexus.scenarios import demo, inprocess
from brain_nexus.scenarios.runner import SCENARIOS
from brain_nexus.tests.conftest import T1

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import demo_init  # noqa: E402
import demo_run  # noqa: E402

BRAND = "brand-b8f-demo"


def _cfg_file(tmp: Path, **over) -> Path:
    raw = json.loads(demo.EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    raw.update({"tenant_id": T1, "brand_id": BRAND, "property_id": "prop-b8f-demo", "property_slug": "b8f-demo-std",
                **over})
    p = tmp / f"demo_{abs(hash(json.dumps(over, sort_keys=True)))}.json"
    p.write_text(json.dumps(raw), encoding="utf-8")
    return p


@pytest.fixture(scope="module")
def cfg_path(tmp_path_factory) -> Path:
    return _cfg_file(tmp_path_factory.mktemp("b8f-cfg"))


def test_example_config_is_synthetic_labelled_and_not_approved():
    cfg = demo.load_config(demo.EXAMPLE_CONFIG)
    assert cfg.synthetic is True and cfg.approval_status.startswith("NOT_APPROVED")
    assert "SYNTHETIC" in cfg.brand_name and len(cfg.topics) >= 5
    assert "NOT an approved brand profile" in cfg.comment


@pytest.mark.parametrize("over, match", [({"synthetic": False}, "synthetic"),
                                         ({"approval_status": "APPROVED"}, "approval"),
                                         ({"brand_name": "Acme Markets"}, "SYNTHETIC"),
                                         ({"unexpected": 1}, "Extra")])
def test_config_fails_closed(tmp_path, over, match):
    with pytest.raises(ValidationError, match=match):
        demo.load_config(_cfg_file(tmp_path, **over))


def test_demo_init_is_idempotent_additive_and_refuses_persistent(settings, db, admin_engine, cfg_path, capsys):
    assert demo_init.main(["--config", str(cfg_path)], settings=settings, db=db) == 0
    first = json.loads(capsys.readouterr().out.split("\ndemo brand ready")[0])
    assert first["after"]["brands"] == 1 and first["after"]["knowledge_items"] > 0
    assert first["after"]["approved_chunks"] > 0 and first["synthetic"] is True
    assert demo_init.main(["--config", str(cfg_path)], settings=settings, db=db) == 0
    second = json.loads(capsys.readouterr().out.split("\ndemo brand ready")[0])
    assert all(v == 0 for v in second["created"].values()) and second["after"] == first["after"]
    with admin_engine.connect() as c:
        name = c.execute(text("SELECT name FROM brands WHERE brand_id=:b"), {"b": BRAND}).scalar_one()
    assert name == "Demo Brand (SYNTHETIC)"
    persistent = dataclasses.replace(settings, db=inprocess.SANDBOX_DB)
    assert demo_init.main(["--config", str(cfg_path)], settings=persistent) == demo_init.EXIT_REFUSED
    assert demo_run.main(["--config", str(cfg_path), "--out", "unused"], settings=persistent) == \
        demo_run.EXIT_REFUSED


def test_demo_run_refuses_an_unseeded_brand(settings, db, tmp_path):
    other = _cfg_file(tmp_path, brand_id="brand-b8f-unseeded", property_id="prop-b8f-unseeded")
    assert demo_run.main(["--config", str(other), "--out", str(tmp_path / "x")], settings=settings, db=db) == \
        demo_run.EXIT_REFUSED
    assert not (tmp_path / "x").exists()


@pytest.fixture(scope="module")
def runs(settings, db, cfg_path, tmp_path_factory):
    assert demo_init.main(["--config", str(cfg_path)], settings=settings, db=db) == 0
    base = tmp_path_factory.mktemp("b8f-runs")
    rc1 = demo_run.main(["--config", str(cfg_path), "--scenario", "carousel", "--out", str(base / "r1")],
                        settings=settings, db=db)
    rc2 = demo_run.main(["--config", str(cfg_path), "--scenario", "carousel", "--out", str(base / "r2")],
                        settings=settings, db=db)
    rc3 = demo_run.main(["--config", str(cfg_path), "--scenario", "whatsapp", "--out", str(base / "r3")],
                        settings=settings, db=db)
    load = lambda r: json.loads((base / r / "demo_manifest.json").read_text(encoding="utf-8"))  # noqa: E731
    return {"rc": (rc1, rc2, rc3), "base": base, "m": {r: load(r) for r in ("r1", "r2", "r3")}}


def test_demo_run_executes_all_fourteen_stages_honestly(runs):
    assert runs["rc"] == (0, 0, 0)
    for r, key in (("r1", "carousel"), ("r3", "whatsapp")):
        m = runs["m"][r]
        assert m["synthetic"] is True and m["real_publication"] is False and m["real_spend"] is False
        assert m["brand_name"] == "Demo Brand (SYNTHETIC)" and len(m["stages"]) == 14
        sc = m["scenarios"][0]
        assert sc["scenario"] == key and sc["workflow_id"] == SCENARIOS[key].workflow_id
        st = {s["index"]: s for s in sc["stages"]}
        assert [st[i]["name"] for i in (1, 2, 10, 13, 14)] == [
            "login", "brand and property selection", "independent approval", "recorded performance",
            "optimization proposal"]
        failed = {i: s for i, s in st.items() if s["status"] == "FAILED"}
        assert not failed, failed
        for i in (1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13):
            assert st[i]["status"] == "PASS", (key, i, st[i])
        assert st[9]["status"] in ("PASS", "HELD")  # rendering: an honest QA hold is HELD with its reason
        assert st[14]["status"] == "HELD" and "synthetic" in st[14]["reason"]  # W18 refuses synthetic evidence
        assert "OIDC" in st[1]["reason"] and "401" in st[1]["reason"]
        assert all(n["passed"] for n in sc["negatives"]) and len(sc["negatives"]) == 3
        pngs = [f for f in sc["media"] if f["mime_type"] == "image/png"]
        assert pngs and all(f["publish"] == "BLOCKED" and f["synthetic"] for f in sc["media"])
        for f in sc["media"]:
            assert (runs["base"] / r / f["path"]).is_file()


def test_demo_run_approval_is_independent_and_self_approval_refused(runs):
    rep = json.loads((runs["base"] / "r1" / "carousel" / "report.json").read_text(encoding="utf-8"))
    st = {s["index"]: s for s in rep["stages"]}
    ev = st[10]["evidence"]
    assert ev["requester_attempt"][0] == 403 and ev["approver_kind"] == "SANDBOX_SYNTHETIC"
    assert ev["approver_id"].startswith("demo-synthetic-approver-") and ev["early_schedule"] == "NOT_APPROVED"
    assert st[1]["evidence"]["actors"]["author"] != st[1]["evidence"]["actors"]["approver"]
    assert st[1]["evidence"]["unauthenticated"] == 401 and st[1]["evidence"]["unknown_token"] == 401
    assert st[12]["evidence"]["receipt"]["delivery"] == "SANDBOX_NO_EXTERNAL_CALL"
    assert st[13]["evidence"]["verdict"] == "SYNTHETIC_ONLY" and st[13]["evidence"]["self_decision"] == "SELF_APPROVAL"
    assert rep["demo"]["approval_status"].startswith("NOT_APPROVED")


def test_demo_rerun_rotates_topic_instead_of_colliding(runs):
    t1 = json.loads((runs["base"] / "r1" / "carousel" / "report.json").read_text(encoding="utf-8"))["demo"]["topic"]
    t2 = json.loads((runs["base"] / "r2" / "carousel" / "report.json").read_text(encoding="utf-8"))["demo"]["topic"]
    assert t1 != t2 and runs["m"]["r2"]["scenarios"][0]["outcome"] != "FAILED"
    assert (runs["base"] / "r1" / "index.md").read_text(encoding="utf-8").count("| [carousel]") == 1


def test_demo_database_confirms_no_publication_no_provider_request_no_real_spend(runs, admin_engine):
    with admin_engine.connect() as c:
        q = lambda s: c.execute(text(s), {"b": BRAND}).scalar_one()  # noqa: E731
        assert q("SELECT count(*) FROM publish_records WHERE brand_id=:b") == 0
        assert q("SELECT count(*) FROM provider_requests WHERE brand_id=:b") == 0
        assert q("SELECT count(*) FROM spend_reservations WHERE brand_id=:b AND (provider_id<>'mock' OR NOT synthetic)") == 0
        assert q("SELECT count(*) FROM schedule_intents WHERE brand_id=:b AND publish_state<>'NOT_PUBLISHED'") == 0
        assert q("SELECT count(*) FROM approvals WHERE brand_id=:b AND decision='GO' AND (approver_human"
                 " OR approver_kind<>'SANDBOX_SYNTHETIC' OR approver_id=author_id)") == 0

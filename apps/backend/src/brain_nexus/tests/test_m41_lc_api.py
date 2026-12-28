"""Mission 41 Lane C (operator-approved beyond RC4): /sandbox/v1/creative/lab end to end.

Briefs (batch variation, append-only storage, digest re-verified on read), Creative DNA analysis from eligible stored
references, production with the local renderer (output registration, preview), QC with the mock AI evaluation
(advisory), bounded repair with per-item limits, and the isolation rules: role, client principal, other brand and
other tenant (API scope and FORCE RLS). Throwaway database of ``./dev.sh test backend``; mock providers only; no
network; nothing published or accepted; renders are small.
"""

from __future__ import annotations

import json
import re
import secrets
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.media.creative import render as R
from brain_nexus.tests.conftest import TOKEN_TABLE, TOKENS
from brain_nexus.tests.test_m41_lc_0044_migration import drop_creative_rows

L = "/sandbox/v1/creative/lab"
TN, BR, BR2 = "tenant-m41lc-api", "brand-m41lc-api", "brand-m41lc-api2"
ED, VIEW, CLIENT, OTHER_BRAND = (secrets.token_urlsafe(32) for _ in range(4))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-m41lc-editor", "roles": ["brand_editor"], "tenant_id": TN, "brand_id": BR},
    VIEW: {"actor_id": "actor-m41lc-viewer", "roles": ["sandbox_approver"], "tenant_id": TN, "brand_id": BR},
    CLIENT: {"actor_id": "actor-m41lc-client", "roles": ["client_viewer"], "tenant_id": TN, "brand_id": BR},
    OTHER_BRAND: {"actor_id": "actor-m41lc-b2", "roles": ["brand_editor"], "tenant_id": TN, "brand_id": BR2},
}
needs_renderer = pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is not installed")
ITEMS = [{"topic": "Inflation and your savings", "format_key": "social_static", "platform": "whatsapp"},
         {"topic": "SIP compounding basics", "format_key": "carousel", "platform": "whatsapp", "units": 3},
         {"topic": "Why a SIP rewards starting early", "format_key": "financial_infographic",
          "platform": "whatsapp"}]


def _h(tok: str = ED) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


_SNAKE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")
_TS_KEY = re.compile(r"(_at|_until)$")
_UTC_MS_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def _wire(v, p: str = "$") -> list[str]:
    """The console's wire rules (apps/frontend/src/contracts/validate.ts): every key snake_case at any depth, every
    *_at / *_until value a UTC ms-Z timestamp. The creative lab console validates every response with them."""
    errs: list[str] = []
    if isinstance(v, list):
        for i, x in enumerate(v):
            errs += _wire(x, f"{p}[{i}]")
    elif isinstance(v, dict):
        for k, x in v.items():
            q = f"{p}.{k}"
            if not _SNAKE.match(k):
                errs.append(f"{q}: key")
            if _TS_KEY.search(k) and x is not None and not (isinstance(x, str) and _UTC_MS_Z.match(x)):
                errs.append(f"{q}: timestamp {x!r}")
            errs += _wire(x, q)
    return errs


def _ok(r, status: int = 200) -> dict:
    assert r.status_code == status, r.text
    body = r.json()
    assert _wire(body) == [], _wire(body)[:5]
    return body


@pytest.fixture(scope="module")
def world(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants VALUES (:t, 'Tenant M41 LC api') ON CONFLICT DO NOTHING"), {"t": TN})
        c.execute(text("INSERT INTO brands VALUES (:a, :t, 'Brand M41 LC api'), (:b, :t, 'Brand M41 LC api 2') "
                       "ON CONFLICT DO NOTHING"), {"a": BR, "b": BR2, "t": TN})
    yield
    drop_creative_rows(admin_engine, [TN])


@pytest.fixture
def api(world, db, settings, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator

    monkeypatch.setenv("BN_MEDIA_STORE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("BN_MEDIA_SCRATCH_DIR", str(tmp_path / "scratch"))
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _batch(api, seed: str, items=ITEMS, tok: str = ED, **kw):
    return api.post(f"{L}/briefs", headers=_h(tok), json={"seed": seed, "items": items, **kw})


def test_formats_rubric_and_limits(api):
    body = _ok(api.get(f"{L}/formats", headers=_h(VIEW)))
    keys = {(f["key"], f["platform"]) for f in body["formats"]}
    assert {("social_static", "whatsapp"), ("faceless_short", "youtube"), ("carousel", "whatsapp")} <= keys
    assert {x["key"]: x["weight"] for x in body["rubric"]}["financial_accuracy"] == 20
    assert sum(x["weight"] for x in body["rubric"]) == 100
    assert body["mandatory_overrides"] == ["authorization", "compliance", "financial_accuracy", "rights"]
    assert body["repair_limits"] == {"max_attempts": 3, "budget_units": 30, "max_new_assets": 2} and body["synthetic"] is True
    assert all(t["copy_status"].startswith("SANDBOX_TEXT_PENDING") for t in body["topics"])


def test_brief_batch_is_varied_stored_append_only_and_scoped(api, db, admin_engine):
    seed = "api-seed-1"  # this seed plans three different layout families for ITEMS (deterministic planner)
    out = _ok(_batch(api, seed))
    assert len(out["stored"]) == 3 and out["existing"] == [] and out["approval_effect"] == "NONE"
    assert out["status"] == "BRIEF_READY_PENDING_HUMAN_REVIEW" and out["design_duplicates"] == []
    assert out["variation"]["layout_families"] == 3  # three items, three different layout families
    assert out["research"]["fetch"].startswith("none") and out["dna"]["requested"] is True
    for b in out["briefs"]:
        assert b["synthetic"] is True and b["human_review"] == "REQUIRED" and b["brief_sha256"]
    again = _batch(api, seed)  # idempotent: the same seed and items are the same briefs
    assert again.status_code == 200 and again.json()["stored"] == [] and len(again.json()["existing"]) == 3
    bid = out["stored"][0]
    one = _ok(api.get(f"{L}/briefs/{bid}", headers=_h(VIEW)))
    assert one["integrity"] == "VERIFIED" and one["brief"]["brief_id"] == bid and one["reports"] == []
    listed = _ok(api.get(f"{L}/briefs", params={"batch_id": out["batch_id"]}, headers=_h(VIEW)))["items"]
    assert [x["slot"] for x in listed] == [0, 1, 2] and all(x["latest_verdict"] is None for x in listed)
    # isolation: role, client principal, another brand of the same tenant, another tenant
    assert _batch(api, "x", tok=VIEW).status_code == 403
    assert api.get(f"{L}/briefs/{bid}", headers=_h(CLIENT)).status_code == 403
    assert api.get(f"{L}/briefs/{bid}", headers=_h(OTHER_BRAND)).status_code == 404
    assert api.get(f"{L}/briefs/{bid}", params={"brand_id": BR}, headers=_h(OTHER_BRAND)).status_code == 403
    t2 = {"Authorization": f"Bearer {TOKENS['publisher_t2']}"}
    assert api.get(f"{L}/briefs/{bid}", headers=t2).status_code == 404
    assert api.get(f"{L}/briefs", params={"brand_id": BR}, headers=t2).status_code == 403
    for t, b, n in ((TN, BR2, 0), ("tenant-b", BR, 0), (TN, BR, 1)):  # the app role under FORCE RLS
        with db.scoped(t, b) as c:
            assert c.execute(text("SELECT count(*) FROM creative_briefs WHERE brief_id = :i"),
                             {"i": bid}).scalar() == n
    with admin_engine.begin() as c, pytest.raises(Exception, match="append-only"):
        c.execute(text("UPDATE creative_briefs SET status = status WHERE brief_id = :i"), {"i": bid})
    bad = _batch(api, "bad", items=[{"topic": "Hot stock tips", "format_key": "social_static",
                                     "platform": "whatsapp"}])
    assert bad.status_code == 422 and bad.json()["error_code"] == "TOPIC_NOT_IN_PLAYBOOK"
    refused = _batch(api, "bad2", items=[{**ITEMS[0], "format_key": "faceless_short"}])  # YouTube-only format
    assert refused.status_code == 422 and refused.json()["error_code"] == "PLATFORM_NOT_SUPPORTED_FOR_FORMAT"


def _research_item(admin_engine, basis: str | None = "client_supplied") -> str:
    sid, iid = str(uuid.uuid4()), str(uuid.uuid4())
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO research_sources (source_id, tenant_id, brand_id, source_type, name, collector, "
                       "permission_basis, ai_use, ai_use_by, ai_use_at) VALUES (:s, :t, :b, 'manual_entry', 'M41 LC api source', 'manual', :pb,"
                   " 'allowed', 'a test person', now())"),
                  {"s": sid, "t": TN, "b": BR, "pb": basis})
        c.execute(text("INSERT INTO research_items (item_id, tenant_id, brand_id, source_id, item_type, title, "
                       "content, extracted_data, processing_status, synthetic, collected_at) VALUES (:i, :t, :b, :s, "
                       "'article', '5 habits of patient savers', 'Zentrix ladder method in seven violet rungs', "
                       "CAST(:ed AS jsonb), 'normalized', true, now())"),
                  {"i": iid, "t": TN, "b": BR, "s": sid,
                   "ed": json.dumps({"creative": {"composition": "grid", "storytelling": "listicle"}})})
    return iid


def test_creative_dna_library_from_eligible_references_only(api, admin_engine):
    ok = _research_item(admin_engine)
    _research_item(admin_engine, basis=None)  # no permission basis: never analysed
    res = _ok(api.post(f"{L}/dna/analyze", headers=_h(), json={}))
    assert len(res["stored"]) >= 1 and res["fetch"].startswith("none")
    assert any("no permission basis" in " ".join(x["reasons"]) for x in res["ineligible"])
    lib = _ok(api.get(f"{L}/dna", headers=_h(VIEW)))
    mine = [p for p in lib["profiles"] if p["reference_id"] == f"research:{ok}"]
    assert mine and mine[0]["status"] == "ACTIVE" and len(lib["dimensions"]) == 12
    assert "zentrix" not in json.dumps(lib).lower()  # reference text is measured, never stored
    assert api.post(f"{L}/dna/analyze", headers=_h(VIEW), json={}).status_code == 403
    assert api.get(f"{L}/dna", headers=_h(OTHER_BRAND)).json()["profiles"] == []
    b = _batch(api, f"dna-{uuid.uuid4().hex[:6]}", items=ITEMS[:2]).json()
    assert b["dna"]["profiles"] and all(any(e["kind"] == "creative_dna" for e in x["evidence"]) for x in b["briefs"])


@needs_renderer
def test_production_qc_and_bounded_repair_end_to_end(api, admin_engine):
    out = _batch(api, f"prod-{uuid.uuid4().hex[:8]}", items=[ITEMS[0]], use_dna=False).json()
    bid = out["stored"][0]
    prod = _ok(api.post(f"{L}/productions", headers=_h(), json={"brief_id": bid, "scale": 4}))
    qc0 = prod["qc"]
    assert prod["registered_assets"] >= 6 and prod["publish"] == "BLOCKED" and prod["approval_effect"] == "NONE"
    assert qc0["verdict"] == "REPAIR_REQUIRED" and qc0["human_acceptance"] == "NOT_ACCEPTED"
    assert any(c["check_id"] == "T-SCALE" and not c["passed"] for c in qc0["checks"])  # a 1/4 preview
    assert "ADVISORY" in qc0["advisory"]["label"] and qc0["advisory"]["synthetic"] is True
    assert qc0["advisory"]["kind"] in ("mock", "deterministic")
    art = prod["production"]["artwork"]
    assert art["used_in_render"] is False and art["gateway"]["provider_id"] == "mock"
    assert prod["integrity"] == "VERIFIED" and prod["latest_for_brief"] is True
    primary = prod["production"]["primary_sha256"]
    pv = api.get(f"/sandbox/v1/creative/assets/{primary}/preview", params={"brand_id": BR}, headers=_h(VIEW))
    assert pv.status_code == 200 and pv.headers["content-type"].startswith("image/png")
    assert api.get(f"/sandbox/v1/creative/assets/{primary}/preview", headers=_h(OTHER_BRAND)).status_code == 404
    assert api.post(f"{L}/productions", headers=_h(VIEW), json={"brief_id": bid}).status_code == 403
    assert api.post(f"{L}/productions", headers=_h(OTHER_BRAND), json={"brief_id": bid}).status_code == 404
    assert api.post(f"{L}/productions", headers=_h(), json={"brief_id": bid, "aspects": ["9:16", "1:1", "4:5",
                                                                                         "16:9", "1:1"]}
                    ).status_code == 422
    rid = qc0["report_id"]
    rep = _ok(api.post(f"{L}/qc/{rid}/repair", headers=_h(), json={}))
    final = rep["final"]["qc"]
    assert final["verdict"] in ("QC_PASSED_PENDING_HUMAN_REVIEW", "HELD") and final["human_acceptance"] == "NOT_ACCEPTED"
    assert rep["attempts_used"] >= 1 and rep["history"][0]["strategy"] == "full_regeneration"
    assert rep["reserved_units"] <= rep["budget_units"] == 30 and rep["max_attempts"] == 3
    assert any(c["check_id"] == "T-SCALE" and c["passed"] for c in final["checks"])  # rendered at platform size
    assert all(a["repair_of"] == rid and a["repair_kind"] == "attempt" for a in rep["attempts"])
    hist = _ok(api.get(f"{L}/qc", params={"brief_id": bid}, headers=_h(VIEW)))["items"]
    assert len(hist) >= 2 and {x["human_acceptance"] for x in hist} == {"NOT_ACCEPTED"}
    again = api.post(f"{L}/qc/{rid}/repair", headers=_h(), json={})
    assert again.status_code == 409 and again.json()["error_code"] == "REPORT_SUPERSEDED"
    got = _ok(api.get(f"{L}/qc/{rep['final']['summary']['report_id']}", headers=_h(VIEW)))
    assert got["integrity"] == "VERIFIED" and got["latest_for_brief"]
    assert api.get(f"{L}/qc/{rid}", headers=_h(OTHER_BRAND)).status_code == 404
    listed = api.get(f"{L}/briefs", params={"batch_id": out["batch_id"]}, headers=_h(VIEW)).json()["items"]
    assert listed[0]["latest_verdict"] == final["verdict"]
    with admin_engine.begin() as c:
        row = c.execute(text("SELECT human_acceptance, synthetic FROM creative_qc_reports WHERE report_id = :r"),
                        {"r": rid}).one()
        assert tuple(row) == ("NOT_ACCEPTED", True)
    with admin_engine.begin() as c, pytest.raises(Exception, match="human_acceptance|check"):
        c.execute(text("SET LOCAL session_replication_role = replica"))  # even past the append-only trigger
        c.execute(text("UPDATE creative_qc_reports SET human_acceptance = 'ACCEPTED' WHERE report_id = :r"),
                  {"r": rid})


@needs_renderer
def test_queue_mode_job_record_is_wire_safe_and_stored(api, admin_engine, monkeypatch):
    """In queue mode ``remote.run_job`` marks the result with ``_media_job`` (a leading underscore breaks the console's
    snake_case wire rule): the API keeps it as ``media_job`` and stores the job id with the report."""
    from brain_nexus.media.creative import produce as P

    job_id = uuid.uuid4()
    real = P.produce_brief

    def queued(ctx, brief, *, artwork_results=None, idempotency_key=None, repair_of=None, **kw):
        res = real(ctx, brief, artwork_results=artwork_results, **kw)
        return {**res, "_media_job": {"job_id": job_id, "attempt": 1, "worker_identity": "media-worker-test",
                                      "reused_output": False, "output_sha256": "0" * 64}}

    monkeypatch.setattr(P, "dispatch", queued)
    bid = _batch(api, f"queue-{uuid.uuid4().hex[:8]}", items=[ITEMS[0]], use_dna=False).json()["stored"][0]
    prod = _ok(api.post(f"{L}/productions", headers=_h(), json={"brief_id": bid, "scale": 4, "ai_advisory": False}))
    assert "_media_job" not in prod["production"]
    assert prod["production"]["media_job"]["job_id"] == str(job_id) and prod["summary"]["job_id"] == str(job_id)
    with admin_engine.begin() as c:
        stored = c.execute(text("SELECT job_id, (report->'production'->'_media_job') IS NOT NULL FROM creative_qc_reports "
                                "WHERE report_id = :r"), {"r": prod["qc"]["report_id"]}).one()
    assert (str(stored[0]), stored[1]) == (str(job_id), False)


def test_the_subject_area_of_a_brand_is_the_industry_of_its_primary_niche(api, db, admin_engine):
    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.sandbox.creative_lab_router import brand_category

    assert brand_category(db, TN, BR) == "finance"  # no niche recorded: the strictest rules
    top, low = uuid.uuid4(), uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants VALUES (:t, 'Platform operator') ON CONFLICT DO NOTHING"),
                  {"t": operator_tenant()})
        for nid, parent, level, name in ((top, None, "industry", "Food LC api"), (low, top, "category", "Bread LC api")):
            c.execute(text("INSERT INTO taxonomy_nodes (node_id, tenant_id, parent_id, level, slug, name, created_by,"
                           " updated_by) VALUES (:n, :t, :p, :l, :s, :name, 'lc', 'lc')"),
                      {"n": nid, "t": operator_tenant(), "p": parent, "l": level, "s": f"lc-{nid.hex[:8]}", "name": name})
        c.execute(text("INSERT INTO brand_niche_selections (tenant_id, brand_id, node_id, is_primary, selected_by)"
                       " VALUES (:t, :b, :n, true, 'lc')"), {"t": TN, "b": BR2, "n": low})
    try:
        assert brand_category(db, TN, BR2) == "general"
        with admin_engine.begin() as c:
            c.execute(text("UPDATE taxonomy_nodes SET name = 'Health LC api', version = version + 1 WHERE node_id = :n"), {"n": top})
        assert brand_category(db, TN, BR2) == "healthcare"
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))  # append-only rows, test clean-up
            c.execute(text("DELETE FROM brand_niche_selections WHERE brand_id = :b"), {"b": BR2})
            c.execute(text("DELETE FROM taxonomy_nodes WHERE node_id IN (:a, :b)"), {"a": low, "b": top})


def test_a_suspended_client_starts_nothing(api, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("UPDATE tenants SET status = 'suspended' WHERE tenant_id = :t"), {"t": TN})
    try:
        r = _batch(api, "suspended")
        assert r.status_code == 403 and r.json()["error_code"] == "CLIENT_SUSPENDED"
        assert api.get(f"{L}/briefs", headers=_h(VIEW)).status_code == 200  # history stays readable
    finally:
        with admin_engine.begin() as c:
            c.execute(text("UPDATE tenants SET status = 'active' WHERE tenant_id = :t"), {"t": TN})

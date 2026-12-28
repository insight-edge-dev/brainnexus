"""Mission 41 Lane E (operator-approved beyond RC4, DB): /sandbox/v1/benchmark end to end in MOCK mode.

Throwaway database of ``./dev.sh test backend``; mock providers only (the gateway has no real adapter); no network;
nothing published, approved or accepted. A run goes through the product pipeline itself: the provider samples
through the provider gateway (mock), the composer's presenter Short over the stored samples, one Central Brain
production run per deliverable (the Content Command Center identity), the creative-lab brief batch, production, QC
and one call of the bounded repair, all on the configured media store. Every output is ``synthetic: true``; human
acceptance is PENDING; a field without a real value reads "not reported (mock provider)", never zero.

Covers: the definition and plan endpoints; the first stage (D01 + D10 and the samples L1..L4) with preview playback
through the authorized media proxy, the Content Command Center items and the QC reports; an idempotent replay (the
same run, nothing executed again); the full stage (all twelve deliverables); the evidence records; the console wire
rules; role, client, brand and tenant isolation (API scope and FORCE RLS). Set ``BN_M41LE_SUMMARY`` to a file path to
write a per-deliverable summary of the runs (verdicts, scores, durations; synthetic) for the lane report.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from brain_nexus.media import asset_roles
from brain_nexus.core.service_names import NAMES
from brain_nexus.media.benchmark import NOT_REPORTED_MOCK
from brain_nexus.media.benchmark import readiness as rd
from brain_nexus.media.benchmark.definition import definition
from brain_nexus.media.creative import render as R
from brain_nexus.sandbox import benchmark_router
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import TOKEN_TABLE
from brain_nexus.tests.test_m41_lc_0044_migration import drop_creative_rows

B = "/sandbox/v1/benchmark"
TN, TN2 = "tenant-m41le-api", "tenant-m41le-api2"
BR, BR_FULL, BR_OTHER, BR_T2 = "brand-m41le-first", "brand-m41le-full", "brand-m41le-other", "brand-m41le-t2"
ED, ED_FULL, VIEW, CLIENT, OTHER, T2ED, ADMIN, STAFF = (secrets.token_urlsafe(32) for _ in range(8))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "m41le-editor", "roles": ["publisher", "brand_editor"], "tenant_id": TN, "brand_id": BR,
         "human": True},
    ED_FULL: {"actor_id": "m41le-editor-full", "roles": ["publisher", "brand_editor"], "tenant_id": TN,
              "brand_id": BR_FULL, "human": True},
    VIEW: {"actor_id": "m41le-viewer", "roles": ["sandbox_approver"], "tenant_id": TN, "brand_id": BR},
    CLIENT: {"actor_id": "m41le-client", "roles": ["client_viewer"], "tenant_id": TN, "brand_id": BR},
    OTHER: {"actor_id": "m41le-other", "roles": ["publisher", "brand_editor"], "tenant_id": TN, "brand_id": BR_OTHER},
    T2ED: {"actor_id": "m41le-t2", "roles": ["publisher", "brand_editor"], "tenant_id": TN2, "brand_id": BR_T2},
    ADMIN: {"actor_id": "m41le-admin", "roles": ["tenant_admin"], "tenant_id": TN},
    STAFF: {"actor_id": "m41le-staff", "roles": ["platform_admin"], "tenant_id": "platform-operator"},
}
needs_renderer = pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is not installed")
_SNAKE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")
_TS_KEY = re.compile(r"(_at|_until)$")
_UTC_MS_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
SUMMARY: dict[str, object] = {}
# The finished files each deliverable of the simulated run may hand to the managed store (Mission 43, D5). The real stage is
# planned by piece (``costs.finals_of``, checked in test_m44_real_benchmark*).
FINALS = {"D01": 1, "D02": 1, "D03": 1, "D04": 1, "D05": 4, "D06": 1, "D07": 1, "D08": 2, "D09": 2, "D10": 2, "D11": 2,
          "D12": 2}


def _wire(v, p: str = "$") -> list[str]:
    """The console's wire rules (apps/frontend/src/contracts/validate.ts): every key snake_case at any depth, every
    *_at / *_until value a UTC ms-Z timestamp."""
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


def _h(tok: str = ED, idem: str | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {tok}"}
    if idem:
        h["Idempotency-Key"] = idem
    return h


def _ok(r, status: int = 200) -> dict:
    assert r.status_code == status, r.text[:2000]
    body = r.json()
    assert _wire(body) == [], _wire(body)[:5]
    return body


@pytest.fixture(scope="module")
def api(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m41le-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m41le-media")))
    mp.setenv("BN_MEDIA_SCRATCH_DIR", str(tmp_path_factory.mktemp("m41le-scratch")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m41le-cfg") / "absent.json"))
    mp.setenv("BN_PROVIDER_PIPELINES", str(tmp_path_factory.mktemp("m41le-pipe") / "absent.json"))
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants VALUES (:a, 'Tenant M41 LE api'), (:b, 'Tenant M41 LE api two') "
                       "ON CONFLICT DO NOTHING"), {"a": TN, "b": TN2})
        c.execute(text("INSERT INTO brands VALUES (:o, :t, 'Brand M41 LE other') ON CONFLICT DO NOTHING"),
                  {"o": BR_OTHER, "t": TN})
    for t, b in ((TN, BR), (TN, BR_FULL), (TN2, BR_T2)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=f"{b}-p1")
    for topic in sorted({x.production_topic for x in definition().deliverables} - {inprocess.DEFAULT_TOPIC}):
        inprocess.seed_memory(settings, db, tenant_id=TN, brand_id=BR_FULL, topic=topic)
    with inprocess.build_client(settings, db, TABLE) as c:
        yield c
    mp.undo()
    drop_creative_rows(admin_engine, [TN, TN2])
    out = os.environ.get("BN_M41LE_SUMMARY")
    if out and SUMMARY:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(SUMMARY, indent=2, sort_keys=True), encoding="utf-8")


def _summary(view: dict, ev: dict) -> dict:
    """Per-item facts of a run (synthetic; for the lane report). Defensive: written before the strict assertions."""
    items = {i.get("item_id"): i for i in (ev or {}).get("items") or []}

    def prev(i: str) -> object:
        return ((items.get(i) or {}).get("dashboard_preview") or {}).get("available")

    out = {"run_id": view.get("run_id"), "stage": view.get("stage"), "mode": view.get("mode"),
           "status": view.get("status"), "synthetic": view.get("synthetic"), "failure": view.get("failure"),
           "result": view.get("result"), "samples": {}, "deliverables": {}}
    for s in view.get("samples") or []:
        out["samples"][s.get("sample_id")] = {
            "op": s.get("op"), "status": s.get("status"), "reason": s.get("reason"),
            "provider_id": s.get("provider_id"), "synthetic": s.get("synthetic"),
            "validation": (s.get("validation") or {}).get("verdict"), "duration_ms": s.get("duration_ms"),
            "error_code": s.get("error_code"), "message": s.get("message"),
            "roles": sorted({str(a.get("role")) for a in s.get("assets") or []}), "preview": prev(s.get("sample_id"))}
    for d in view.get("deliverables") or []:
        held = (d.get("content") or {}).get("held_stages") or []
        out["deliverables"][d.get("deliverable_id")] = {
            "format_key": d.get("format_key"), "status": d.get("status"), "stage": d.get("stage"),
            "error_code": d.get("error_code"), "message": d.get("message"), "verdict": d.get("verdict"),
            "score": d.get("score"), "pass_score": d.get("pass_score"), "attempts": d.get("attempts"),
            "repair": d.get("repair"), "layout_family": (d.get("brief") or {}).get("layout_family"),
            "assets": len(d.get("assets") or []), "roles": sorted({str(a.get("role")) for a in d.get("assets") or []}),
            "mandatory_holds": d.get("mandatory_holds"),
            "failed_checks": [f"{c.get('check_id')}:{c.get('severity')}" for c in d.get("failed_checks") or []],
            "content_id": (d.get("content") or {}).get("content_id"),
            "content_status": (d.get("content") or {}).get("run_status") or (d.get("content") or {}).get("status"),
            "held_stages": [f"{h.get('index')}:{h.get('status')}:{str(h.get('reason'))[:120]}" for h in held],
            "artwork": d.get("artwork"), "synthetic": d.get("synthetic"), "preview": prev(d.get("deliverable_id"))}
    return out


def stored_objects(tenant: str, brand: str) -> int:
    """Objects in the brand's local media store (content addressed): with Cloudinary selected, each is one upload,
    i.e. one Cloudinary GO request."""
    root = Path(os.environ["BN_MEDIA_STORE_DIR"]) / tenant / brand / "objects"
    return sum(1 for f in root.rglob("*") if f.is_file()) if root.is_dir() else 0


def _run(api, tok: str, brand: str, stage: str, idem: str, *, key: str | None = None, **kw) -> dict:
    """Start a mock run; with ``key`` the run's facts go to SUMMARY first, then the status and wire rules are
    asserted."""
    r = api.post(f"{B}/runs", headers=_h(tok, idem), json={"brand_id": brand, "stage": stage, "mode": "mock", **kw})
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if key is not None and body.get("run_id"):
        err: Exception | None = None
        try:
            ev = api.get(f"{B}/runs/{body['run_id']}/evidence", headers=_h(tok))
            ev_status, ev_body = ev.status_code, (ev.json() if ev.status_code == 200 else {})
        except Exception as e:  # noqa: BLE001 - recorded in the summary, then re-raised below (never hidden)
            ev_status, ev_body, err = None, {}, e
        SUMMARY[key] = {**_summary(body, ev_body),
                        "stored_objects_after_run": stored_objects(TN if tok != T2ED else TN2, brand),
                        "evidence_http_status": ev_status, "wire_errors": _wire(body)[:20],
                        "evidence_wire_errors": _wire(ev_body)[:20] if ev_status == 200 else None,
                        "evidence_error": None if err is None else f"{type(err).__name__}: {err}"[:300]}
        if err is not None:
            raise err
    assert r.status_code == 202, r.text[:2000]
    assert _wire(body) == [], _wire(body)[:5]
    return body


def test_definition_and_plan(api):
    d = _ok(api.get(f"{B}/definition", headers=_h(VIEW)))
    assert len(d["deliverables"]) == 12 and d["definition_sha256"] == definition().definition_sha256
    assert all(s["live_provider"] is None for s in d["samples"])  # a client's people do not read who would make a sample
    assert {s["live_provider"] for s in _ok(api.get(f"{B}/definition", headers=_h(STAFF)))["samples"]} >= {"openai", "elevenlabs", "heygen"}
    said = _ok(api.get(f"{B}/plan", headers=_h(VIEW), params={"stage": "first", "mode": "live"}))
    assert said["providers"] == {"text": "text and picture service", "narration": "voice service", "presenter": "presenter service"}
    assert said["media_store"] == "media storage" and not NAMES.search(str(said))
    live = _ok(api.get(f"{B}/plan", headers=_h(STAFF), params={"stage": "first", "mode": "live"}))
    assert live["providers"] == {"text": "openai", "narration": "elevenlabs", "presenter": "heygen"}
    assert live["media_store"] == "cloudinary" and live["stage"] == "smoke"  # "first" is its old name
    assert "--mode live" in live["live_command"] and "--confirm-spend" in live["live_command"]
    assert live["fits"] and live["conflicts"] == [] and "avatar_6" in live["stage_maximum"]  # a price to confirm is named
    assert "price:avatar_6" in live["pending_owner"] and live["left_out"] == []
    mock = _ok(api.get(f"{B}/plan", headers=_h(VIEW), params={"stage": "full", "mode": "mock"}))
    assert mock["stage_maximum"].startswith("NONE / SYNTHETIC") and mock["live_command"] is None
    assert api.get(f"{B}/plan", headers=_h(CLIENT)).status_code == 403  # internal principals only


@needs_renderer
def test_first_stage_mock_run_end_to_end(api, admin_engine):
    idem = f"m41le-first-{uuid.uuid4().hex[:8]}"
    v = _run(api, ED, BR, "first", idem, key="first")
    assert v["status"] == "PREPARED", (v["failure"], v["result"])
    # Mission 43 (D5): many objects are stored, only the finished files would go to the managed store. The live
    # preflight's upload bound (one Cloudinary GO request per file) is checked against what each output really produced.
    # Outputs are L4 and the deliverables (BenchmarkRunner._store_finals); L1-L3 are inputs of them and never uploaded.
    finals = {k: len(asset_roles.finals_of(x["assets"]))
              for k, x in [*((x["sample_id"], x) for x in v["samples"] if x["sample_id"] == "L4"),
                           *((x["deliverable_id"], x) for x in v["deliverables"])]}
    assert finals["L4"] == FINALS["D10"] and all(n <= FINALS[k] for k, n in finals.items() if k != "L4"), finals
    assert stored_objects(TN, BR) > 40 and v["result"]["managed_store"] is None  # a local store: nothing is uploaded
    assert v["synthetic"] is True and v["human_acceptance"] == "PENDING" and v["publish"] == "BLOCKED"
    assert v["approval_effect"] == "NONE" and v["definition_sha256"] == definition().definition_sha256
    assert v["plan"]["providers"]["narration"] == "mock" and v["plan"]["costs"]["stage_maximum"].startswith("NONE")
    s = {x["sample_id"]: x for x in v["samples"]}
    assert [s[k]["status"] for k in ("L1", "L2", "L3")] == ["SUCCEEDED"] * 3
    assert all(s[k]["synthetic"] is True and s[k]["provider_id"] == "mock" for k in ("L1", "L2", "L3"))
    assert s["L1"]["provider_request_ref"] == NOT_REPORTED_MOCK
    assert {a["role"] for a in s["L2"]["assets"]} == {"narration_placeholder"}
    assert "presenter_placeholder" in {a["role"] for a in s["L3"]["assets"]}
    composed = s["L4"]
    assert composed["status"] in ("PRODUCED", "PRODUCED_WITH_FLAGS"), composed
    assert composed["primary_sha256"] and composed["synthetic"] is True and composed["validation"]["verdict"]
    assert composed["inputs"]["presenter_clip"] == next(a["sha256"] for a in s["L3"]["assets"]
                                                        if a["role"] == "presenter_placeholder")
    # dashboard playback through the authorized media proxy (scope + lifecycle re-checked per read)
    pv = api.get(f"/sandbox/v1/creative/assets/{composed['primary_sha256']}/preview", headers=_h(),
                 params={"brand_id": BR})
    assert pv.status_code == 200 and pv.headers["content-type"].startswith("video/") and len(pv.content) > 1000
    assert api.get(f"/sandbox/v1/creative/assets/{composed['primary_sha256']}/preview", headers=_h(OTHER),
                   params={"brand_id": BR_OTHER}).status_code == 404
    dl = {x["deliverable_id"]: x for x in v["deliverables"]}
    assert set(dl) == {"D01", "D10"}
    for did, x in dl.items():
        assert x["status"] == "PRODUCED", x
        assert x["verdict"] in ("QC_PASSED_PENDING_HUMAN_REVIEW", "REPAIR_REQUIRED", "HELD"), x
        assert x["synthetic"] is True and x["human_acceptance"] == "PENDING" and x["report_id"]
        assert x["brief"]["brief_id"] and x["content"]["content_id"].startswith("pr-")
        # visible in the Content Command Center and the QC / output view
        assert api.get(f"/sandbox/v1/content/items/{x['content']['content_id']}", headers=_h()).status_code == 200
        assert api.get(f"/sandbox/v1/creative/lab/qc/{x['report_id']}", headers=_h()).status_code == 200
    assert dl["D01"]["format_key"] == "social_static" and dl["D10"]["format_key"] == "presenter_short"
    assert dl["D01"]["artwork"]["provider_id"] == "mock" and dl["D01"]["artwork"]["used_in_render"] is False
    assert dl["D10"]["artwork"]["decision"] == "NOT_SENT"  # the presenter Short has no artwork step

    # replay: the same run, nothing executed again
    n_exec = admin_count(admin_engine, "brain_executions", TN)
    again = _ok(api.post(f"{B}/runs", headers=_h(ED, idem), json={"brand_id": BR, "stage": "first", "mode": "mock"}))
    assert again["run_id"] == v["run_id"] and again["status"] == "PREPARED"
    assert admin_count(admin_engine, "brain_executions", TN) == n_exec
    conflict = api.post(f"{B}/runs", headers=_h(ED, idem), json={"brand_id": BR, "stage": "first", "mode": "mock",
                                                                 "scale": 2})
    assert conflict.status_code == 409 and conflict.json()["error_code"] == "IDEMPOTENCY_CONFLICT"

    runs = _ok(api.get(f"{B}/runs", headers=_h()))
    mine = next(x for x in runs["items"] if x["run_id"] == v["run_id"])
    assert mine["completed"] == 2 and mine["deliverables"] == 2 and mine["synthetic"] is True
    ev = _ok(api.get(f"{B}/runs/{v['run_id']}/evidence", headers=_h()))
    assert ev["human_acceptance"] == "PENDING" and ev["synthetic"] is True and ev["not_reported"] == NOT_REPORTED_MOCK
    items = {i["item_id"]: i for i in ev["items"]}
    assert set(items) == {"L1", "L2", "L3", "L4", "D01", "D10"}
    fields = ("content_identity", "client", "research_evidence", "creative_brief", "provider", "generation_status",
              "provider_request_id", "provider_job_id", "usage", "reconciled_cost", "asset_sha256",
              "cloudinary_asset_id", "technical_validation", "quality_assessment", "revision_history",
              "dashboard_preview", "human_acceptance")
    for i in items.values():
        assert all(f in i for f in fields), (i["item_id"], [f for f in fields if f not in i])
        assert i["human_acceptance"] == "PENDING" and i["synthetic"] is True
        assert i["evidence_class"].startswith("SYNTHETIC")
        assert i["client"]["tenant_id"] == TN and i["client"]["brand_id"] == BR
        for f in ("usage", "reconciled_cost"):  # never a zero for a missing value
            assert i[f] != 0 and (isinstance(i[f], str) and i[f].startswith("not reported")), (i["item_id"], f)
    for did in ("D01", "D10"):
        i = items[did]
        assert i["content_identity"]["content_id"].startswith("pr-") and i["creative_brief"]["brief_sha256"]
        assert i["quality_assessment"]["verdict"] and i["revision_history"]
        assert i["dashboard_preview"]["available"] is True
        assert i["cloudinary_asset_id"].startswith(NOT_REPORTED_MOCK)  # local store in the test: never invented
        assert i["research_evidence"]["approved_knowledge"]
    assert items["L4"]["dashboard_preview"]["available"] is True and items["L1"]["asset_sha256"].startswith(
        NOT_REPORTED_MOCK)


@needs_renderer
def test_full_stage_mock_run_produces_all_twelve(api):
    v = _run(api, ED_FULL, BR_FULL, "full", f"m41le-full-{uuid.uuid4().hex[:8]}", key="full")
    assert v["status"] == "PREPARED", (v["failure"], v["result"])
    dl = {x["deliverable_id"]: x for x in v["deliverables"]}
    assert sorted(dl) == [f"D{i:02d}" for i in range(1, 13)]
    for did, x in dl.items():
        assert x["status"] == "PRODUCED", (did, x.get("error_code"), x.get("message"))
        assert x["synthetic"] is True and x["human_acceptance"] == "PENDING" and x["assets"], did
        assert x["content"]["content_id"], did
    assert dl["D06"]["content"]["shared_with"] == "D12" and dl["D07"]["content"]["shared_with"] == "D09"
    statics = [dl[k]["brief"]["layout_family"] for k in ("D01", "D02", "D03")]
    assert len(set(statics)) == 3, statics  # three different layout families
    assert all(len(asset_roles.finals_of(x["assets"])) <= FINALS[k] for k, x in dl.items())  # the upload bound holds
    ev = _ok(api.get(f"{B}/runs/{v['run_id']}/evidence", headers=_h(ED_FULL)))
    assert len([i for i in ev["items"] if i["kind"] == "deliverable"]) == 12


def admin_count(engine, table: str, tenant: str) -> int:
    with engine.connect() as c:
        return int(c.execute(text(f"SELECT count(*) FROM {table} WHERE tenant_id=:t"), {"t": tenant}).scalar_one())


def test_roles_scope_and_isolation(api, db, monkeypatch, tmp_path):
    # a run created without rendering (no samples, one static deliverable) for the isolation checks
    v = _run(api, ED, BR, "full", f"m41le-iso-{uuid.uuid4().hex[:8]}", samples=False, deliverables=["D02"], scale=4,
             repair=False, key="isolation")
    rid = v["run_id"]
    d02 = next(x for x in v["deliverables"] if x["deliverable_id"] == "D02")  # its brief passes for any run seed
    assert d02["status"] == "PRODUCED", (d02.get("stage"), d02.get("error_code"), d02.get("message"))
    assert api.post(f"{B}/runs", headers=_h(VIEW, "m41le-v"), json={"brand_id": BR}).status_code == 403  # role
    assert api.get(f"{B}/runs/{rid}", headers=_h(CLIENT)).status_code == 403  # client principals: internal only
    assert api.post(f"{B}/runs", headers=_h(ED), json={"brand_id": BR}).json()["error_code"] == \
        "IDEMPOTENCY_KEY_REQUIRED"
    assert api.post(f"{B}/runs", headers=_h(ED, "m41le-x"), json={"brand_id": BR_OTHER}).json()["error_code"] == \
        "SCOPE_DENIED"
    bad = api.post(f"{B}/runs", headers=_h(ED, "m41le-y"), json={"brand_id": BR, "deliverables": ["D02"]})
    assert bad.status_code == 422 and bad.json()["error_code"] == "DELIVERABLE_NOT_IN_STAGE"  # D02: full stage only
    assert api.post(f"{B}/runs", headers=_h(ED, "m41le-z"), json={"brand_id": BR, "scale": 9}).status_code == 422
    # another brand of the same client and another client: not found (never a leak)
    for tok in (OTHER, T2ED):
        assert api.get(f"{B}/runs/{rid}", headers=_h(tok)).status_code == 404
        assert api.get(f"{B}/runs/{rid}/evidence", headers=_h(tok)).status_code == 404
        assert all(x["run_id"] != rid for x in _ok(api.get(f"{B}/runs", headers=_h(tok)))["items"])
    # a tenant-wide reader of the same client sees it; the viewer can read
    assert _ok(api.get(f"{B}/runs/{rid}", headers=_h(VIEW)))["run_id"] == rid
    assert _ok(api.get(f"{B}/runs/{rid}", headers=_h(ADMIN)))["brand_id"] == BR
    # FORCE RLS: the other tenant's database scope does not see the execution row at all
    with db.scoped(TN2, BR_T2) as conn:
        assert conn.execute(text("SELECT count(*) FROM brain_executions WHERE execution_id::text=:e"),
                            {"e": rid}).scalar_one() == 0
    with db.scoped(TN, BR) as conn:
        assert conn.execute(text("SELECT count(*) FROM brain_executions WHERE execution_id::text=:e"),
                            {"e": rid}).scalar_one() == 1
    r = api.get(f"{B}/readiness", headers=_h(VIEW))
    body = _ok(r)
    assert len(body["rows"]) == 5 and all(len(x["cells"]) == 15 for x in body["rows"])
    assert body["network_calls"] == 0 and body["ready_for_live_first_stage"] is False
    rec = {x["provider_id"]: x for x in body["activation_records"]}  # presence only (a list: ids are values)
    assert set(rec) == {"openai", "elevenlabs", "heygen", "cloudinary"}
    assert rec["heygen"] == {"provider_id": "heygen", "owner_verify": False, "provider_approve": False,
                             "billing_approve": False, "go": False}
    # the committed matrix records the machine that generated it, so only machine-independent facts are pinned on it
    cells = [(x["provider_id"], c["check"], c["status"]) for x in body["rows"] for c in x["cells"]]
    assert {c["status"]: c["count"] for c in body["counts"]} == \
        {s: sum(1 for c in cells if c[2] == s) for s in rd.STATUSES}
    assert {p: s for p, k, s in cells if k == "permissions" and p in rd.FIRST_STAGE_PROVIDERS} == \
        {p: "MISSING" for p in rd.FIRST_STAGE_PROVIDERS}  # this client has no activation record
    assert all(set(x) == {"provider_id", "owner_verify", "provider_approve", "billing_approve", "go"} and
               all(isinstance(x[k], bool) for k in x if k != "provider_id") for x in body["activation_records"])
    # exact counts on matrices this test controls: no credential -> nothing READY; credentials alone authorize nothing
    saved = tmp_path / "readiness.json"
    monkeypatch.setattr(benchmark_router, "READINESS_FILE", (str(saved),))

    def ready(raw: dict) -> set[tuple[str, str]]:
        saved.write_text(json.dumps({"tools_reduced": {p: rd.reduce_tool(p, raw.get(p, {})) for p in rd.PROVIDERS}}),
                         encoding="utf-8")
        m = _ok(api.get(f"{B}/readiness", headers=_h(VIEW)))
        assert m["available"] is True and m["ready_for_live_first_stage"] is False and m["network_calls"] == 0
        found = {(x["provider_id"], c["check"]) for x in m["rows"] for c in x["cells"] if c["status"] == "READY"}
        assert {c["status"]: c["count"] for c in m["counts"]}["READY"] == len(found)
        return found

    assert ready({}) == set()
    key = {"checks": [{"check": "api_key", "status": "PASS"}]}
    names = {"cloudinary": ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"),
             "youtube": ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "YOUTUBE_API_KEY", "BN_YOUTUBE_TOKEN_KEY")}
    assert ready({"openai": key, "elevenlabs": key, "heygen": key,
                  "cloudinary": {"credentials": {n: {"present": True} for n in names["cloudinary"]}},
                  "youtube": {"credentials": {n: "present" for n in names["youtube"]}}}) == \
        {(p, "credential_presence") for p in rd.PROVIDERS}

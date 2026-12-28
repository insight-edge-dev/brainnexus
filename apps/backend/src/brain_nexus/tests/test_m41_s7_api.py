"""Mission 41 S7: the remaining RC4 A28 / A38 placements over the sandbox API (DB-backed; sandbox, pre-T00).

Brands of its own, inserted here: ``brand-s7-media`` holds the synthetic seed pack, the synthetic visual style and the
S6A fuller synthetic knowledge items (every W08 / W09 / W10 / W12 plan can reach a pending human approval);
``brand-s7-article`` holds the synthetic seed pack (W11); ``brand-s7-evidence`` (W04), ``brand-s7-seo`` (W13) and
``brand-s7-analytics`` (W16 / W17 / W18) hold nothing. Each S7 format variant selects exactly one step's variant
capability and runs through the real service (context, planner, plan validation, StepEngine gates, synthetic
receipts, finalizer, approval request): the media formats over ``POST /sandbox/v1/brain/executions``, the others
through the ``variant`` field of their typed endpoint. The full execution view shows the variant step, its exact RC4
roleMapping, its tools and its synthetic receipt. A variant used anywhere else is held before planning (no plan, no
approval row); the studio refuses the formats; an endpoint refuses another workflow's variant (422). Nothing is
fetched, uploaded, published, or approved on anyone's behalf (W18 sources are approved by an independent approver).
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain import seed_knowledge as seed
from brain_nexus.agents.central_brain.m41_s7_formats import BY_FORMAT
from brain_nexus.agents.central_brain.skills_m41_s7 import MAX_DESCRIPTORS, WA_DIAGNOSTICS, YT_DIAGNOSTICS
from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, principal
from brain_nexus.tests.test_cb_b6f_pipeline import DATA
from brain_nexus.tests.test_m40r_s6a_creative_api import FULLER
from brain_nexus.tests.wire_rules import wire_errors

BM, BA, BE, BS, BN = ("brand-s7-media", "brand-s7-article", "brand-s7-evidence", "brand-s7-seo",
                      "brand-s7-analytics")
PUB_M, PUB_A, PUB_E, ED_S, ED_N, AP_N = (secrets.token_urlsafe(32) for _ in range(6))
TABLE = {
    **TOKEN_TABLE,
    PUB_M: {"actor_id": "actor-s7-pub-media", "roles": ["publisher"], "tenant_id": T1, "brand_id": BM},
    PUB_A: {"actor_id": "actor-s7-pub-article", "roles": ["publisher"], "tenant_id": T1, "brand_id": BA},
    PUB_E: {"actor_id": "actor-s7-pub-evidence", "roles": ["publisher"], "tenant_id": T1, "brand_id": BE},
    ED_S: {"actor_id": "actor-s7-editor-seo", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": BS},
    ED_N: {"actor_id": "actor-s7-editor-analytics", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": BN},
    AP_N: {"actor_id": "actor-s7-approver-analytics", "roles": ["sandbox_approver"], "tenant_id": T1,
           "brand_id": BN},
}
HM, HA, HE, HS, HN, HN_APP = ({"Authorization": f"Bearer {t}"} for t in (PUB_M, PUB_A, PUB_E, ED_S, ED_N, AP_N))
OBJ = "Create an educational explainer on basic risk management in forex trading"
SRC = "manual:s7-test (synthetic; not client data)"
DEFAULT = {"W08": ["C058", "C022", "C052", "C031", "C056", "C027", "C039"],
           "W09": ["C021", "C022", "C051", "C031", "C056", "C027", "C039"],
           "W10": ["C023", "C026", "C024", "C033", "C036", "C034"],
           "W12": ["C018", "C096", "C036", "C034"]}
DAY = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def _z(days_ago: int, hour: int = 0) -> str:
    return (DAY - timedelta(days=days_ago) + timedelta(hours=hour)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


R0, R1, RC = _z(9), _z(2), _z(16)  # current window R0..R1 (ends two days ago), comparison window RC..R0


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        for b in (BM, BA, BE, BS, BN):
            c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand S7 (Mission 41 placement tests)') "
                           "ON CONFLICT DO NOTHING"), {"b": b, "t": T1})
    mem = BrandMemory(db)
    ed = principal(actor=f"editor-{BM}", roles=("brand_editor",), brand=BM, prop=None, human=True)
    for kind, title, content, tags in seed.ITEMS + seed.VISUAL_ITEMS:
        mem.add_knowledge(ed, BM, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
    for title, content in FULLER:
        mem.add_knowledge(ed, BM, kind="knowledge", title=title, content=content, source_ref=SRC, tags=seed.FOREX_TAGS)
    eda = principal(actor=f"editor-{BA}", roles=("brand_editor",), brand=BA, prop=None, human=True)
    for kind, title, content, tags in seed.ITEMS:
        mem.add_knowledge(eda, BA, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _view(client, execution_id: str, headers) -> dict:
    g = client.get(f"/sandbox/v1/brain/executions/{execution_id}", headers=headers)
    assert g.status_code == 200, g.text
    return g.json()


def _brain(client, platform: str, fmt: str, headers=HM, brand=BM) -> dict:
    r = client.post("/sandbox/v1/brain/executions", headers={**headers, **_idem()},
                    json={"objective": OBJ, "brand_id": brand, "platform": platform,
                          "channel_id": f"{brand}-{platform}-1", "format": fmt})
    assert r.status_code == 202, r.text
    return _view(client, r.json()["execution_id"], headers)


def _variant_output(x: dict, fmt: str) -> dict:
    """The variant step of a run's full view: the plan step names the exact RC4 roleMapping and rejects the default
    capability, the step ran with its capability, every step stayed inside its tool allowlist, the variant step's
    receipts are synthetic and nothing publishes. Returns the variant step's output."""
    v = BY_FORMAT[fmt]
    assert x["spec_workflow_id"] == v.workflow_id and x["objective"]["format"] == fmt, (fmt, x["spec_workflow_id"])
    plan = {p["step_id"]: p for p in x["plan"]["steps"]}
    ps = next(p for p in x["plan"]["steps"] if p["workflow_step_index"] == v.step)
    assert (ps["role_id"], ps["capability_id"], ps["disposition"]) == (v.role_id, v.capability_id, "EXECUTE")
    assert any(f"exact spec mapping ({v.role_id}, {v.capability_id}, {v.workflow_id})" in b
               for b in ps["routing"]["selected_because"])
    assert any(r["capability_id"] == v.default_capability_id for r in ps["routing"]["rejected"])
    step = next(s for s in x["steps"] if s["step_id"] == ps["step_id"])
    assert (step["role_id"], step["capability_id"]) == (v.role_id, v.capability_id)
    for s in x["steps"]:
        assert set(s["tools_used"]) <= set(plan[s["step_id"]]["allowed_tools"]), s["step_id"]
    ev = [e for e in x["events"] if e["kind"] == "step" and e["step_id"] == step["step_id"]]
    assert ev and all(e["payload"]["evidence"]["synthetic"] is True for e in ev)  # synthetic receipt, never real
    assert not any(p["role_id"] == "A29" and p["disposition"] == "EXECUTE" for p in x["plan"]["steps"])
    return step["output"]


def _approvals(admin_engine, execution_id: str) -> int:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM approvals WHERE subject_ref LIKE :s"),
                         {"s": f"brain:{execution_id}%"}).scalar_one()


def _no_publication(admin_engine, brand: str) -> None:
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM publish_records WHERE brand_id=:b"), {"b": brand}).scalar_one() == 0


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "S7 test"})


def _media_run(client, platform: str, fmt: str) -> tuple[dict, dict]:
    v = BY_FORMAT[fmt]
    x = _brain(client, platform, fmt)
    assert x["status"] == "AWAITING_APPROVAL" and x["approval_id"], (fmt, x["status"], x.get("failure"))
    want = [v.capability_id if i == v.step - 1 else c for i, c in enumerate(DEFAULT[v.workflow_id])]
    assert [s["capability_id"] for s in x["steps"]] == want, fmt
    out = _variant_output(x, fmt)
    res = x["result"]
    assert res["synthetic"] is True and res["approval_level"] == "L4_qualified_human"  # forex: regulated
    return x, out


# ---- W09 / W08 step 6: A28 C036 platform-format adaptation -------------------------------------------------------
def _adaptation(client, fmt: str, placement: str, unavailable: set[str]) -> tuple[dict, dict]:
    x, out = _media_run(client, "youtube", fmt)
    a = out["adaptation"]
    assert a["placement"] == placement and all(a["checks"].values()) and set(a["unavailable_options"]) == unavailable
    assert "no approved destination" in a["cta_route"] and "http" not in out["payload"]
    media = x["result"]["media"]
    assert out["assets"]["render_manifest"] == media["assets"]["render_manifest"]  # bound to this run's render
    review = x["steps"][6]["output"]
    assert review["asset_sha256"] == out["payload_sha256"] == hashlib.sha256(
        x["result"]["payload"].encode("utf-8")).hexdigest()  # the human approves the adapted package's exact hash
    assert review["decision"] == "HOLD_FOR_HUMAN_APPROVAL"
    fv = media["format_variant"]
    assert (fv["format"], fv["capability_id"], fv["variant_of"], fv["step"]) == (fmt, "C036", "C027", 6)
    assert fv["checks"] == a["checks"] and fv["placement"] == placement
    return x, out


def test_w09_platform_adaptation_runs_to_approval(client, admin_engine):
    x, out = _adaptation(client, "short_video_platform_adaptation", "youtube_shorts", {"link_direction"})
    assert 0 < out["adaptation"]["duration_s"] <= 60 and out["adaptation"]["profile_id"]
    _no_publication(admin_engine, BM)


def test_w08_platform_adaptation_runs_to_approval(client, admin_engine):
    x, out = _adaptation(client, "long_video_platform_adaptation", "youtube_long_form",
                         {"playlist", "end_screen", "language_metadata"})
    assert out["adaptation"]["duration_s"] > 60 and x["result"]["media"]["duration_s"] > 60
    assert all(str(o).startswith(("UNVERIFIED", "captions language")) for o in
               out["adaptation"]["unavailable_options"].values())
    _no_publication(admin_engine, BM)


# ---- W10 step 5 / W12 step 3: A28 C027 keyword metadata ------------------------------------------------------------
def _descriptors_ok(out: dict) -> None:
    rep = out["descriptor_report"]
    assert out["descriptors"] and len(out["descriptors"]) <= MAX_DESCRIPTORS and rep["limit"] == MAX_DESCRIPTORS
    assert rep["placement"]["inserted"] is False  # internal search keywords, never inserted into the copy
    assert all(out["checks"][k] for k in out["checks"] if k.startswith("keyword_"))
    assert "#" not in out["payload"]


@pytest.mark.parametrize(("platform", "fmt", "base"), [("whatsapp", "carousel_keyword_metadata", "carousel"),
                                                       ("youtube", "static_post_keyword_metadata", "static_post")])
def test_w10_keyword_metadata_runs_to_approval(client, admin_engine, platform, fmt, base):
    x, out = _media_run(client, platform, fmt)
    _descriptors_ok(out)
    assert out["field_availability"]["hashtags"] == "NOT_USED" and out["manifest"]["format"] == base
    media = x["result"]["media"]
    assert media["format"] == base and x["steps"][5]["output"]["asset_sha256"] == out["payload_sha256"]
    assert x["steps"][5]["output"]["decision"] == "HOLD_FOR_HUMAN_APPROVAL"
    fv = media["format_variant"]
    assert (fv["format"], fv["capability_id"], fv["variant_of"], fv["step"], fv["descriptors"]) == (
        fmt, "C027", "C036", 5, out["descriptors"])
    _no_publication(admin_engine, BM)


def test_w10_whatsapp_static_post_variant_ends_like_its_default(client):
    # The variant changes nothing before step 5: on WhatsApp static posts it ends exactly like the default format
    # (both statuses and every step status match, whatever the WhatsApp format limit decides for the caption).
    var, dflt = _brain(client, "whatsapp", "static_post_keyword_metadata"), _brain(client, "whatsapp", "static_post")
    assert var["status"] == dflt["status"], (var["status"], dflt["status"])
    assert [s["status"] for s in var["steps"]] == [s["status"] for s in dflt["steps"]]
    assert [s["capability_id"] for s in var["plan"]["steps"]] == ["C023", "C026", "C024", "C033", "C027", "C034"]
    assert [s["capability_id"] for s in dflt["plan"]["steps"]] == DEFAULT["W10"]


def test_w12_keyword_metadata_runs_to_approval(client, admin_engine):
    fmt = "message_keyword_metadata"
    x = _brain(client, "whatsapp", fmt)
    assert x["status"] == "AWAITING_APPROVAL" and x["approval_id"], (x["status"], x.get("failure"))
    assert [s["capability_id"] for s in x["steps"]] == ["C018", "C096", "C027", "C034"]
    out = _variant_output(x, fmt)
    _descriptors_ok(out)
    assert out["descriptor_report"]["fields"] == {"text": "AVAILABLE", "hashtags": "NOT_USED", "links": "NOT_USED"}
    assert x["steps"][3]["output"]["asset_sha256"] == out["payload_sha256"]  # the review binds the same payload
    assert "Not financial advice" in x["result"]["payload"] and x["result"]["synthetic"] is True
    dispositions = {p["role_id"]: p["disposition"] for p in x["plan"]["steps"]}
    assert dispositions.get("A29") in (None, "BLOCKED_BY_POLICY")  # live publishing OFF: never executes
    _no_publication(admin_engine, BM)


# ---- W11 step 6: A28 C027 article keyword metadata ----------------------------------------------------------------
ARTICLE = {"brand_id": BA, "title": "Forex risk management basics: stop-loss and position size",
           "purpose": "A beginner reference on how risk per trade, stop-loss orders and position size limit losses.",
           "audience": "beginner traders", "primary_keyword": "risk management", "secondary_keywords": ["stop-loss"],
           "sections": ["Risk per trade", "Stop-loss orders", "Position size"],
           "research_notes": [{"note_id": "n1", "text": "Readers ask how a stop-loss order limits a loss.",
                               "source_ref": "reader inbox (synthetic)"}],
           "distribution_platforms": ["whatsapp"]}


def test_w11_keyword_metadata_runs_to_approval(client, admin_engine):
    r = client.post("/sandbox/v1/articles", headers={**HA, **_idem()},
                    json={**ARTICLE, "variant": "article_keyword_metadata"})
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["approval_id"] and out["spec_workflow_id"] == "W11", out
    assert out["published"] is False and out["website_publishing_enabled"] is False
    assert out["distribution"] and all(e["descriptor_placement"]["inserted"] is False for e in out["distribution"])
    x = _view(client, out["execution_id"], HA)
    assert [s["capability_id"] for s in x["steps"]] == ["C014", "C065", "C038", "C066", "C067", "C027", "O41"]
    dist = _variant_output(x, "article_keyword_metadata")
    assert dist["entries"] == out["distribution"] and dist["scheduled"] == 0
    for e in dist["entries"]:
        assert e["descriptors"] and set(e["descriptors"]) <= {"risk management", "stop-loss"} and "#" not in e["text"]
    assert all(dist["checks"].values()) and dist["plan_id"] == f"dist-{dist['plan_sha256'][:16]}"
    assert x["steps"][6]["output"]["hashes"]["distribution"] == dist["plan_sha256"]  # the record binds the new hash
    bad = client.post("/sandbox/v1/articles", headers={**HA, **_idem()}, json={**ARTICLE, "variant": "keyword_metadata"})
    assert bad.status_code == 422
    _no_publication(admin_engine, BA)


# ---- W13 step 6: A38 C048 metric definitions -----------------------------------------------------------------------
GSC = [{"key": "q1", "window": "before", "clicks": 10, "impressions": 200, "source": "search_console_export"},
       {"key": "q1", "window": "after", "clicks": 14, "impressions": 210, "source": "search_console_export"}]


def _seo(client, **over) -> dict:
    r = client.post("/sandbox/v1/seo-diagnostics/runs", headers={**HS, **_idem()},
                    json={**DATA["W13"], "brand_id": BS, "search_console_rows": GSC, **over})
    assert r.status_code == 202, r.text
    out = r.json()
    assert wire_errors(out) == [] and out["spec_workflow_id"] == "W13" and out["published"] is False, out
    return out


def test_w13_metric_definitions_over_the_api(client, admin_engine):
    out = _seo(client, variant="followup_metric_definitions")
    assert out["status"] == "HELD" and out["failure_code"] == "HUMAN_GATE_HELD" and out["approval_id"] is None, out
    assert [s["capability_id"] for s in out["steps"]] == ["C064", "C068", "C070", "C077", "O41", "C048"]
    s6 = out["steps"][5]
    assert s6["holds"] == [] and any("attribution uncertainty" in f for f in s6["findings"])
    x = _view(client, out["execution_id"], HS)
    ev = _variant_output(x, "followup_metric_definitions")
    defs = {r["metric_definition"]: r for r in ev["rows"] if "metric_definition" in r}
    assert set(defs) == {"clicks", "impressions", "ctr", "clicks_delta", "qualified_visits"}
    assert defs["ctr"]["denominator"] == "impressions" and defs["qualified_visits"]["status"] == "NOT_REPORTED"
    assert ev["prior_sha256"] == x["steps"][4]["output"]["sha256"]  # chained to step 5
    held = _seo(client, variant="followup_metric_definitions", search_console_rows=[
        *GSC, {"key": "q3", "window": "after", "clicks": 30, "impressions": 20, "source": "synthetic"}])
    assert any("clicks 30 exceed impressions 20" in h for h in held["steps"][5]["holds"])
    default = _seo(client)
    assert default["steps"][5]["capability_id"] == "C079" and default["status"] == "HELD"
    assert client.post("/sandbox/v1/seo-diagnostics/runs", headers={**HS, **_idem()},
                       json={**DATA["W13"], "brand_id": BS, "variant": "funnel_metric_definitions"}).status_code == 422
    _no_publication(admin_engine, BS)


# ---- W16 / W17 / W18 (analytics) -------------------------------------------------------------------------------------
def _obs(oid: str, value: float, start: str = R0, end: str = R1, website: bool = False) -> dict:
    observed = (datetime.strptime(end, "%Y-%m-%dT%H:%M:%S.000Z") + timedelta(days=1)).strftime(
        "%Y-%m-%dT%H:%M:%S.000Z")
    base = {"observation_id": oid, "platform": "whatsapp", "channel_id": f"{BN}-whatsapp-1", "metric": "views",
            "value": value, "unit": "count", "measure_class": "native", "window_start_at": start,
            "window_end_at": end, "observed_at": observed, "source": "recorded_export",
            "evidence_ref": f"export:{oid}", "synthetic": False, "missing_reason": None}
    if website:
        base.update(platform="website", channel_id=f"{BN}-website", metric="qualified_visits",
                    measure_class="first_party", source="manual_evidence", evidence_ref=f"manual:{oid}")
    return base


def _ana(client, path: str, **body) -> dict:
    r = client.post(f"/sandbox/v1/analytics/{path}", headers={**HN, **_idem()}, json=body)
    assert r.status_code == 202, r.text
    out = r.json()
    assert wire_errors(out) == [] and out["published"] is False and out["applied"] is False, out
    return out


def _w16(client, website: bool = True, start: str = R0, end: str = R1, variant="first_party_interaction_facts"):
    t = uuid.uuid4().hex[:8]  # fresh observation ids per run
    obs = [_obs(f"v-{t}", 150, start, end), *([_obs(f"w-{t}", 120, start, end, website=True)] if website else [])]
    return _ana(client, "metrics", window_start_at=start, window_end_at=end, observations=obs,
                **({"variant": variant} if variant else {}))


def test_w16_first_party_interaction_over_the_api(client, admin_engine):
    out = _w16(client)
    assert out["status"] == "AWAITING_APPROVAL" and out["approval_id"] and out["spec_workflow_id"] == "W16", out
    assert any(f["platform"] == "website" for f in out["report"]["facts"])
    x = _view(client, out["execution_id"], HN)
    assert [s["capability_id"] for s in x["steps"]] == ["C046", "C045", "C127", "C047", "C035", "C050"]
    facts = _variant_output(x, "first_party_interaction_facts")
    fp = [d for d in facts["definitions"] if d["metric"] == "qualified_visits"]
    assert fp and all("website scope PENDING" in d["interaction"]["scope"] for d in fp)
    assert facts["by_class"]["first_party"] == 1
    native = _w16(client, website=False)  # no first-party observation: nothing classified, never inferred
    assert native["status"] == "HELD" and native["approval_id"] is None, native
    nx = _view(client, native["execution_id"], HN)
    assert [s["status"] for s in nx["steps"]][-1] == "HELD" and nx["steps"][-1]["capability_id"] == "C127"
    assert _approvals(admin_engine, native["execution_id"]) == 0
    default = _w16(client, variant=None)
    assert default["status"] == "AWAITING_APPROVAL"
    assert [s["capability_id"] for s in _view(client, default["execution_id"], HN)["steps"]][2] == "C048"
    bad = client.post("/sandbox/v1/analytics/metrics", headers={**HN, **_idem()},
                      json={"window_start_at": R0, "window_end_at": R1, "observations": [_obs("b1", 1)],
                            "variant": "funnel_metric_definitions"})
    assert bad.status_code == 422  # another workflow's variant
    _no_publication(admin_engine, BN)


def _events() -> list[dict]:
    t = uuid.uuid4().hex[:8]  # fresh ids: W17 ignores replayed event ids across runs

    def ev(eid: str, kind: str, hour: int) -> dict:
        return {"event_id": eid, "kind": kind, "occurred_at": _z(8, hour), "source": "manual_evidence",
                "evidence_ref": f"manual:{eid}", "synthetic": False, "consent": "granted", "link_tag": "yt-short-7",
                "origin_platform": "youtube", "content_ref": "short-7"}

    return [ev(f"c-{t}", "click", 10), ev(f"o-{t}", "verified_outcome", 12)]


def test_w17_funnel_definitions_over_the_api(client, admin_engine):
    out = _ana(client, "attribution", window_start_at=R0, window_end_at=R1, events=_events(),
               variant="funnel_metric_definitions")
    assert out["status"] == "AWAITING_APPROVAL" and out["approval_id"] and out["spec_workflow_id"] == "W17", out
    funnels = out["report"]["funnels"]
    assert funnels and all(f["definitions"]["zero_denominator"] == "ratio undefined (null), never 0" for f in funnels)
    assert all(f["definitions"]["refresh"]["window_end_at"] == R1 and f["definitions"]["refresh"]["age_days"] is not None
               for f in funnels if f["period"] == "current")
    x = _view(client, out["execution_id"], HN)
    rec = _variant_output(x, "funnel_metric_definitions")
    assert rec["funnels"] == funnels and rec["prior_sha256"] == x["steps"][1]["output"]["sha256"]
    default = _ana(client, "attribution", window_start_at=R0, window_end_at=R1, events=_events())
    assert default["status"] == "AWAITING_APPROVAL"
    assert all("definitions" not in f for f in default["report"]["funnels"])
    assert [s["capability_id"] for s in _view(client, default["execution_id"], HN)["steps"]][2] == "C127"
    bad = client.post("/sandbox/v1/analytics/attribution", headers={**HN, **_idem()},
                      json={"window_start_at": R0, "window_end_at": R1, "events": _events(),
                            "variant": "first_party_interaction_facts"})
    assert bad.status_code == 422
    _no_publication(admin_engine, BN)


def test_w18_first_party_interaction_over_the_api(client, admin_engine):
    prev, cur = _w16(client, start=RC, end=R0), _w16(client)
    for src in (prev, cur):  # an independent approver approves the sources (the requester never can)
        assert src["status"] == "AWAITING_APPROVAL", src
        assert _decide(client, src["approval_id"], HN_APP).status_code == 200
    out = _ana(client, "optimizations", source_execution_ids=[cur["execution_id"], prev["execution_id"]],
               variant="first_party_interaction_signal")
    assert out["status"] == "AWAITING_APPROVAL" and out["approval_id"] and out["spec_workflow_id"] == "W18", out
    assert out["proposal_status"] == "PENDING" and out["data_status"] == "COMPARABLE", out
    x = _view(client, out["execution_id"], HN)
    assert [s["capability_id"] for s in x["steps"]] == ["C127", "C050", "O04", "C049", "C044", "O40", "C035"]
    sig = _variant_output(x, "first_party_interaction_signal")
    web = [s for s in sig["signals"] if s["platform"] == "website"]
    assert sig["decision"] == "DIAGNOSED" and web and all(s["interaction"]["sample_ok"] and s["interaction"]["fresh"]
                                                          for s in web)
    assert all("outside first-party" in s["interaction_scope"] for s in sig["signals"] if s["platform"] != "website")
    native = _w16(client, website=False, variant=None)  # an approved source without any first-party fact
    assert _decide(client, native["approval_id"], HN_APP).status_code == 200
    refused = _ana(client, "optimizations", source_execution_ids=[native["execution_id"]],
                   variant="first_party_interaction_signal")
    assert refused["status"] == "HELD" and refused["approval_id"] is None, refused
    rx = _view(client, refused["execution_id"], HN)
    assert len(rx["steps"]) == 1 and rx["steps"][0]["output"]["decision"] == "REFUSED"
    assert "no usable first-party (website) fact" in rx["steps"][0]["output"]["refusals"][0]
    assert _approvals(admin_engine, refused["execution_id"]) == 0
    _no_publication(admin_engine, BN)


# ---- W04 step 3: A38 C062 (YouTube) / C103 (WhatsApp) diagnostics ------------------------------------------------
NOW = datetime.now(timezone.utc).replace(microsecond=0)
E0, E1 = (NOW - timedelta(days=9)).date().isoformat(), (NOW - timedelta(days=3)).date().isoformat()
READ = (NOW - timedelta(days=2)).strftime("%Y-%m-%dT%H:%MZ")


def _evidence_body(platform: str, variant: str | None, observations: list[tuple[str, float]], method: str) -> dict:
    body = {"brand_id": BE, "channel_id": f"{BE}-{platform}-1", "access_reason": "connector_missing",
            "method": method, "collector_role": "account_owner", "purposes": ["reporting"],
            "source_description": "Channel insights screen, read by the channel owner", "window_start": E0,
            "window_end": E1, "observations": [{"metric": m, "value": v, "window_start": E0, "window_end": E1,
                                                "observed_at": READ} for m, v in observations]}
    return {**body, **({"variant": variant} if variant else {})}


def _evidence(client, body: dict) -> dict:
    r = client.post("/sandbox/v1/evidence/manual", headers={**HE, **_idem()}, json=body)
    assert r.status_code == 202, r.text
    return r.json()


def test_w04_diagnostics_over_the_api(client, admin_engine):
    for platform, variant, cap, method, obs, extra in (
            ("youtube", "youtube_search_diagnostics", "C062", "native_ui_export",
             [("views", 1520), ("impressions", 5000), ("impression_ctr", 0.04)], {m for m, _, _ in YT_DIAGNOSTICS}),
            ("whatsapp", "whatsapp_channel_performance", "C103", "native_ui_reading", [("views", 900), ("reactions", 40)],
             {m for m, _, _ in WA_DIAGNOSTICS})):
        out = _evidence(client, _evidence_body(platform, variant, obs, method))
        assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W04", out
        assert out["permission_decision"] == "ALLOW" and out["published"] is False
        # the snapshot keeps the filed registry metrics only (never a diagnostic measure)
        assert {e["metric"] for e in out["entries"]} == {m for m, _ in obs} and not extra & {
            e["metric"] for e in out["entries"]}
        x = _view(client, out["execution_id"], HE)
        assert [s["capability_id"] for s in x["steps"]] == ["C046", "C047", cap, "C035"]
        cov = _variant_output(x, variant)
        added = [r for r in cov["rows"] if r["definition"].get("diagnostic")]
        assert {r["metric"] for r in added} == extra
        assert all(r["status"] == "NOT_REQUESTED" and r["value"] is None and r["obs_ids"] == [] for r in added)
        assert all(cov["checks"].values()) and x["steps"][3]["output"]["hashes"]["coverage"] == cov["coverage_sha256"]
        default = _evidence(client, _evidence_body(platform, None, obs, method))
        assert default["status"] == "AWAITING_APPROVAL" and default["entries"] == out["entries"]
        assert [s["capability_id"] for s in _view(client, default["execution_id"], HE)["steps"]][2] == "C048"
    held = _evidence(client, _evidence_body("youtube", "youtube_search_diagnostics", [("impression_ctr", 0.04)],
                                            "native_ui_export"))  # a rate without its denominator
    assert held["status"] == "HELD" and held["approval_id"] is None, held
    assert _approvals(admin_engine, held["execution_id"]) == 0
    wrong = _evidence(client, _evidence_body("whatsapp", "youtube_search_diagnostics", [("views", 900)],
                                             "native_ui_reading"))  # a YouTube variant on a WhatsApp channel
    assert wrong["status"] == "HELD" and wrong["failure_code"] == "NO_EXECUTABLE_WORKFLOW", wrong
    assert "runs only as W04 step 3 (A38 C062) on youtube" in wrong["failure_message"]
    assert _approvals(admin_engine, wrong["execution_id"]) == 0
    bad = client.post("/sandbox/v1/evidence/manual", headers={**HE, **_idem()},
                      json=_evidence_body("youtube", "first_party_interaction_facts", [("views", 1)], "native_ui_export"))
    assert bad.status_code == 422
    _no_publication(admin_engine, BE)


# ---- negatives ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("platform", "fmt"), [("whatsapp", "short_video_platform_adaptation"),
                                               ("youtube", "message_keyword_metadata"),
                                               ("whatsapp", "article_keyword_metadata"),
                                               ("youtube", "youtube_search_diagnostics"),
                                               ("whatsapp", "funnel_metric_definitions")])
def test_s7_variant_format_elsewhere_holds_before_planning(client, admin_engine, platform, fmt):
    x = _brain(client, platform, fmt)
    v = BY_FORMAT[fmt]
    assert x["status"] == "HELD" and x["failure"]["code"] == "NO_EXECUTABLE_WORKFLOW", x
    assert x["failure"]["failure_class"] == "POLICY_HOLD"
    assert f"format {fmt!r} runs only as {v.workflow_id} step {v.step} ({v.role_id} {v.capability_id})" in \
        x["failure"]["message"]
    assert x["plan"] is None and x["steps"] == [] and x["approval_id"] is None
    assert _approvals(admin_engine, x["execution_id"]) == 0  # nothing was planned, so no approval request exists


@pytest.mark.parametrize(("platform", "fmt"), [("whatsapp", "carousel_keyword_metadata"),
                                               ("youtube", "youtube_search_diagnostics")])
def test_studio_refuses_s7_formats(client, platform, fmt):
    body = {"brand_id": BM, "platform": platform, "channel_id": f"{BM}-{platform}-2", "format": fmt,
            "brief": "Topic: Forex risk management\n\n" + OBJ, "engine": "central_brain"}
    r = client.post("/sandbox/v1/content-requests", headers={**HM, **_idem()}, json=body)
    assert r.status_code == 422 and r.json()["error_code"] == "FORMAT_UNSUPPORTED", r.text
    assert BY_FORMAT[fmt].entry in r.json()["message"]

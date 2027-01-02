"""Batch 9 lane 2: A33 C101 WhatsApp invite (W15 step 1 format ``whatsapp_invite``), the google_seo isolation
(deny-state) proof, and the registry counts.

Pure tests: no Postgres, no Temporal, no network, no provider. Fixtures are synthetic.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import socket
from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain import b6f_pipeline as bp
from brain_nexus.agents.central_brain import skills_b9b_journey as sj
from brain_nexus.agents.central_brain.b6f_params import B6FParams
from brain_nexus.agents.central_brain.planner import B6F_PLATFORM, STEP_CAPABILITY, Planner
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.test_cb_b6f_pipeline import DATA, B, FakeRT, T, _ctx, _req, _run
from brain_nexus.tests.test_cb_b8e_capabilities import _run_variant

SCOPE = {"tenant_id": T, "brand_id": B, "property_id": None}
POST = hashlib.sha256(b"synthetic approved post").hexdigest()
AID = "11111111-1111-4111-8111-111111111111"
URL = "https://whatsapp.com/channel/0029SyntheticChannel"


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _invite(**over):
    d = {"invite_id": "i1", "stage_id": "s1", "post_approval_id": AID, "post_sha256": POST,
         "destination_url": URL, "origin_platform": "youtube", "origin_surface": "video description",
         "promise": "Get our daily digest of new explainers in the channel.", "promise_kind": "daily_digest"}
    d.update(over)
    return d


def _inp(invites=None, verified=True, active=True, links=True, available=True):
    return {"scope": SCOPE, "stages": [{"stage_id": "s1", "asset_ref": "a1"}],
            "invites": invites if invites is not None else [_invite()],
            "post_approvals": {AID: {"verified": verified, "reason": "GO" if verified else "APPROVAL_NOT_FOUND"}},
            "active_destinations": {URL: "entry-d1"} if active else {},
            "link_rules": {"youtube": {"entry_id": "entry-l1", "links_allowed": links}} if links is not None else {},
            "registry_available": available}


def _h(inp):
    impl = sj.B9B_JOURNEY_IMPLEMENTATIONS[0]
    out = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inp)).output
    assert out.synthetic is True and out.applied is False and out.published is False and out.capability_id == "C101"
    return out


def _decision(out):
    return next(r for r in out.rows if r.get("stage_id") == "s1")["invites"][0]


# ---- C101 handler ---------------------------------------------------------------------------------------------
def test_c101_ready_only_with_verified_approval_and_active_registry():
    out = _h(_inp())
    d = _decision(out)
    assert d["decision"] == "READY_FOR_HUMAN_REVIEW" and d["destination_entry"] == "entry-d1"
    assert d["sent"] is False and d["posted"] is False and d["applied"] is False and d["utm"].startswith("NOT_APPLIED")
    assert out.status == "SANDBOX_CALCULATED" and out.independent_human_review_required is True
    metrics = d["metrics"]
    assert metrics["permitted_tagged_arrivals"]["value"] is None  # never a fabricated zero
    assert metrics["followers_aggregate"]["status"] == "UNAVAILABLE"
    assert all("stage_id" in r for r in out.rows)  # W15 step 2 reads the journey rows unchanged


def test_c101_holds_fail_closed_by_default():
    for inp, why in ((_inp(verified=False), "post approval not verified"),
                     (_inp(active=False), "no ACTIVE destination"),
                     (_inp(links=None), "link rules for youtube unknown"),
                     (_inp(available=False), "registry unavailable")):
        out = _h(inp)
        d = _decision(out)
        assert d["decision"] == "HELD" and out.status == "HELD" and any(why in h for h in out.holds), why
    out = _h(_inp(invites=[]))
    assert out.status == "HELD" and "no invite requested" in out.holds


@pytest.mark.parametrize("over,why", [
    ({"requires_join_to_access": True}, "forced join"),
    ({"promise": "Join to unlock the full daily digest."}, "forced join"),
    ({"delivery": "direct_message"}, "direct messages"),
    ({"promise": "We will DM you our daily digest."}, "direct messages"),
    ({"incentive": "free e-book"}, "fabricated-benefit"),
    ({"promise": "Guaranteed profits in our daily digest."}, "deceptive wording"),
    ({"promise": "Daily buy signals: buy now before it rises."}, "prohibited financial wording"),
    ({"promise": "Our channel is great."}, "does not state the declared daily_digest"),
    ({"origin_platform": "instagram"}, "disabled"),
    ({"origin_platform": "telegram"}, "disabled"),
    ({"origin_platform": "x"}, "disabled"),
    ({"origin_platform": "facebook"}, "disabled"),
    ({"destination_url": "http://whatsapp.com/channel/abc"}, "not an https whatsapp.com/channel/ link"),
    ({"destination_url": "https://evil.example/channel/abc"}, "not an https whatsapp.com/channel/ link"),
    ({"stage_id": "nope"}, "not an acceptable journey stage"),
])
def test_c101_refuses_forced_join_dm_incentive_and_disabled_origins(over, why):
    out = _h(_inp(invites=[_invite(**over)]))
    rows = [r for r in out.rows if r.get("stage_id") == "s1"][0]["invites"]
    assert out.status in ("NOT_GREEN", "HELD") and any(why in f for f in out.findings), out.findings
    if over.get("stage_id") != "nope":
        assert rows[0]["decision"] == "REFUSED"


def test_c101_links_not_allowed_refused():
    out = _h(_inp(links=False))
    assert _decision(out)["decision"] == "REFUSED"


class _Conn:
    def __init__(self, row):
        self.row, self.sql = row, []

    def execute(self, stmt, params=None):
        self.sql.append((str(stmt), params))
        row = self.row
        return SimpleNamespace(mappings=lambda: SimpleNamespace(first=lambda: row))


GOOD = {"asset_sha256": POST, "author_id": "user:author", "approver_id": "user:approver", "approver_role": "release_human",
        "approver_human": True, "decision": "GO", "source": "PRIVATE_ACTUAL", "synthetic": False, "live": True}


@pytest.mark.parametrize("over,reason", [
    (None, "APPROVAL_NOT_FOUND"), ({"synthetic": True}, "SYNTHETIC_APPROVAL"),
    ({"source": "SYNTHETIC"}, "SYNTHETIC_APPROVAL"), ({"approver_human": False}, "APPROVER_NOT_NAMED_HUMAN"),
    ({"approver_id": "user:ops"}, "SELF_APPROVAL"), ({"approver_id": "user:author"}, "SELF_APPROVAL"),
    ({"decision": "PENDING"}, "APPROVAL_NOT_GO"), ({"asset_sha256": "0" * 64}, "POST_HASH_MISMATCH"),
    ({"live": False}, "APPROVAL_EXPIRED"),
])
def test_c101_post_approval_lookup_fails_closed(over, reason):
    conn = _Conn(None if over is None else {**GOOD, **over})
    r = bp._b9b_approval(conn, AID, POST, "user:ops", T, B)
    assert r == {"verified": False, "reason": r["reason"]} and r["reason"].startswith(reason)
    sql, params = conn.sql[0]
    assert "tenant_id = :t AND brand_id = :b" in sql and params == {"a": AID, "t": T, "b": B}
    assert bp._b9b_approval(_Conn(GOOD), AID, POST, "user:ops", T, B)["verified"] is True


def test_c101_invite_facts_need_scope_and_fail_closed():
    req = SimpleNamespace(brand_id=None)
    assert bp.b9b_invite_facts(SimpleNamespace(), None, req, [_invite()])["registry_available"] is False

    class Boom:
        def scoped(self, *a, **k):
            raise RuntimeError("db down")

    p = SimpleNamespace(actor_id="user:ops", scope=SimpleNamespace(tenant_id=T))
    f = bp.b9b_invite_facts(SimpleNamespace(db=Boom()), p, SimpleNamespace(brand_id=B), [_invite()])
    assert f["registry_available"] is False and f["post_approvals"][AID]["verified"] is False


def test_c101_routes_only_for_its_format_and_full_plan_holds(reg):
    planner = Planner(reg)
    assert planner.route("W15", 1, "A33", "journey", "whatsapp_invite").capability_id == "C101"
    assert planner.route("W15", 1, "A33", "journey", "w15").capability_id == STEP_CAPABILITY[("W15", 1)] == "C043"
    data = {**DATA["W15"], "invites": [_invite()]}
    plan, prior, st, fields, brain, ctx = _run_variant(reg, "W15", data, "whatsapp_invite")
    assert [s.capability_id for s in plan.steps][0] == "C101"
    facts = ctx.get("invite_facts").value  # FakeBrain has no tenant scope here: nothing verified
    assert facts["registry_available"] is False and st == "HELD" and brain.inserts == []
    first = prior[plan.steps[0].step_id]
    assert first["status"] == "HELD" and any("not verified" in h for h in first["holds"])
    assert fields["result"]["published"] is False
    with pytest.raises(ValueError):
        B6FParams.model_validate({"workflow": "W15", "w15": {**DATA["W15"], "variant": "telegram_invite"}})
    with pytest.raises(ValueError):  # the caller cannot assert the approval or the registry state
        B6FParams.model_validate({"workflow": "W15", "w15": {**DATA["W15"],
                                                             "invites": [{**_invite(), "verified": True}]}})


def test_new_pairs_are_mapped_tested_and_counts(reg):
    c = reg.counts()
    assert c["executable_capabilities"] == c["implemented_capabilities"] == 142  # +1: A39 C128 (M45); 135 + C019 + C101 (B9 lane 2) + 4 (fm-1)
    assert c["executable"] == 64  # fm-1: A07 A30 A31 via supporting proposals; A32 still has no reachable step
    for role, cap, wf in (("A16", "C019", "W11"), ("A33", "C101", "W15")):
        impl = reg.implementation(role, cap, wf)
        assert impl is not None and reg.executable_pair(role, cap) and not impl.uses_provider
        assert (role, cap, wf) in reg.mappings and set(impl.tools) <= set(reg.agents[role].allowed_tools)
    for st in reg.workflows["W15"].steps:  # disabled platforms never route, whatever the format
        for fmt in (None, "w15", "whatsapp_invite"):
            d = Planner(reg).route("W15", st.index, st.owner_id, B6F_PLATFORM["W15"], fmt)
            if d.capability_id:
                assert reg.capabilities[d.capability_id].platform not in ("Instagram", "Facebook", "X", "Telegram")


# ---- google_seo isolation (deny-state) proof --------------------------------------------------------------------
# docs/h0/REQUIREMENTS_APPLICABILITY.json "rule": "Disabled/excluded routes are NOT removed: they require approved
# isolation evidence (deny-state proof)"; scope_basis: "SEO/X/IG/Telegram OFF"; TICKET_MAPPING google_seo rows are
# PROPOSED_DISABLED_ISOLATION_PROOF_REQUIRED. The proof below is engineering evidence only (approval stays pending).
NET_MODULES = ("httpx", "requests", "urllib.request", "socket", "openai", "aiohttp", "http.client",
               "brain_nexus.connectors")


def _seo_impls(reg):
    return [i for i in IMPLEMENTATIONS if reg.capabilities.get(i.capability_id) is not None
            and reg.capabilities[i.capability_id].platform == "Google / Search"]


def test_google_seo_handlers_import_no_network_or_provider_module(reg):
    impls = _seo_impls(reg)
    assert {i.capability_id for i in impls} >= {"C064", "C065", "C066", "C067", "C068", "C069", "C070", "C071",
                                                "C072", "C073", "C074", "C075", "C076", "C077", "C078", "C079"}
    for i in impls:
        assert i.uses_provider is False, i.capability_id
        h = getattr(i.handler, "__wrapped__", i.handler)
        tree = ast.parse(inspect.getsource(inspect.getmodule(h)))
        names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        names |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        bad = {m for m in names if any(m == x or m.startswith(x + ".") for x in NET_MODULES)}
        assert not bad, (i.capability_id, bad)


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network egress attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.mark.parametrize("fmt", [None, "cannibalization", "sitemap", "structured_data", "page_experience",
                                 "image_seo", "video_seo", "content_freshness"])
def test_google_seo_w13_runs_without_egress_on_caller_data_only(reg, no_network, fmt):
    data = DATA["W13"]
    if fmt is None:  # the default W13 plan (Batch 6 pins)
        plan, prior, st, fields, brain = _run(reg, "W13")
        ctx = _ctx(reg, _req("W13"))
    else:
        plan, prior, st, fields, brain, ctx = _run_variant(reg, "W13", data, fmt)
    for s in plan.steps:
        out = prior[s.step_id]
        assert out["applied"] is False and out["published"] is False and out["synthetic"] is True
        blob = repr(out["rows"]).lower()
        assert "'submitted': true" not in blob and "'fetched': true" not in blob and "'deployed': true" not in blob
    assert st == "HELD" and brain.inserts == [] and fields["result"]["published"] is False
    assert ctx.scope.tenant_id == T and ctx.scope.brand_id == B  # scope comes from the context, never the request
    with pytest.raises(ValueError):  # caller data cannot carry another tenant/brand
        B6FParams.model_validate({"workflow": "W13", "w13": {**data, "tenant_id": "tenant-b"}})


def test_google_seo_publish_route_denied_before_any_db_use():
    from brain_nexus.config.settings import PlatformPolicy
    from brain_nexus.core.contracts import PublishRequest, Route, Scope
    from brain_nexus.publishing.gate import PublishGate

    pol = PlatformPolicy()
    assert "google_seo" in pol.known and "google_seo" not in pol.in_planning_scope
    assert pol.live_publishing_enabled is False

    class NoDB:
        def execute(self, *a, **k):
            raise AssertionError("the platform check must deny before any database access")

    gate = PublishGate(db=None, settings=SimpleNamespace(platforms=pol))  # type: ignore[arg-type]
    for platform in ("google_seo", "website", "instagram", "x"):  # Telegram and Facebook: their switch stands in the database (Mission 48, test_publishing)
        req = PublishRequest(route=Route(scope=Scope(tenant_id=T, brand_id=B, property_id="p1"), platform=platform,
                                         account_id="acct", format="page"), asset_sha256=POST, idempotency_key="k1",
                             config_generation=1, mode="sandbox", author_id="user:author")
        out = gate._evaluate(NoDB(), SimpleNamespace(scope=req.route.scope, actor_id="user:ops"), req)  # type: ignore[arg-type]
        assert out.decision.value == "DENY" and out.reason == "PLATFORM_DISABLED", platform

"""Mission 41 lane F: three client organisations, one complete product journey each (sandbox, pre-T00; DB + Temporal).

Operator-approved product scope beyond RC4 (``docs/sandbox/PRODUCT_REQUIREMENTS_OPERATOR.md``: dual dashboards, the
Content Command Center, category intelligence with three knowledge levels and per-execution references, the media
store, the Learning Center, server-side isolation). RC4 stays the minimum and every RC4 gate still applies.

It extends the Mission 38 three-client demonstration (``test_m38_e2e_three_clients``: the real core worker factory in
this process, the separate media worker OS process, its automation, wait and Temporal-teardown helpers) with the
Mission 41 surfaces. Three synthetic client organisations with independent niches -- Forex education, Real estate (a
branch the Super Admin adds to the taxonomy through the API) and Home workouts (the seed's health & fitness industry)
-- each with its own users, brands, competitors, research sources, knowledge at three levels, automation, content,
media, approvals and performance observations. Everything is driven through the product APIs and the workers
(``BN_TEMPORAL_DISPATCH=queue``: every render runs as a durable media job on the media worker); the SQL here only
reads evidence.

The steps run in file order and share the journey record ``J``: a step whose prerequisite failed fails (never
skips). Mock provider only; zero real provider requests and zero publications are asserted from the database.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.media.render import engine
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.scenarios import inprocess
from brain_nexus.scenarios.runner import SCENARIOS
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.test_m37_a2_distributed_workers import MediaWorkerProcess
from brain_nexus.tests.test_m38_e2e_three_clients import (RealCoreWorker, _activate, _count, _fires, _ok, _run_failure,
                                                          _temporal_brain_state, _wait, cleanup_temporal)
from brain_nexus.workflows import knowledge_schedules as KS
from brain_nexus.workflows.automation import temporal_schedules as TS

pytestmark = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")

UTC = timezone.utc
W = S.world("m41j", 3)
P, CL, K, IH = ("/sandbox/v1/platform", "/sandbox/v1/clients", "/sandbox/v1/category-knowledge",
                "/sandbox/v1/intelligence")
CONTENT = "/sandbox/v1/content"
SUFFIX = uuid.uuid4().hex[:10]
QUEUES = {"BN_TEMPORAL_CORE_QUEUE": f"proto-core-m41lf-{SUFFIX}",
          "BN_TEMPORAL_MEDIA_QUEUE": f"proto-media-m41lf-{SUFFIX}"}
RE_INDUSTRY = "real-estate"
RE_NICHE = "real-estate/residential-property/home-buying/first-time-home-buyers"
FEEDBACK = "Open with the single most useful first step for a beginner and keep the call to action educational."
PIPELINE = "shorts"  # W09: category knowledge joins the steps' inputs, so per-step references are recorded


@dataclass(frozen=True)
class Company:
    key: str
    cid: str
    label: str
    root: str  # the taxonomy subtree the Super Admin authorizes
    niche: str  # the niche the client selects for its brand
    # the production topic: its W09 Shorts cover headline must wrap into at most 3 lines of 16 characters (1080 px
    # frame minus the safe zone at 96 px), else no cover variant is eligible and the cover check HOLDs the run
    topic: str
    # its automation's topics: not the production topic (one calendar entry per topic and channel) and short enough
    # for the W10 cover headline ("<topic>: a visual guide" must stay within 60 characters, else the copy check HOLDs)
    rotation: tuple[str, ...]
    facts: tuple[tuple[str, str], ...]
    research_topics: tuple[str, ...]
    competitor: str
    template: str  # its own automation format
    platform: str
    fmt: str

    @property
    def brand(self) -> str:
        return f"{self.cid}-one"

    @property
    def spare(self) -> str:
        return f"{self.cid}-two"


COMPANIES = (
    Company("forex", W.clients[0], "Forex education", S.FOREX, S.FOREX_BEGINNERS,
            "Position sizing basics for forex beginners",
            ("Stop-loss discipline for forex beginners", "Why leverage magnifies forex losses"),
            (("Risk per trade", "Risk management means deciding in advance how much of your account you are prepared "
                                "to lose on a single trade, and writing that limit down before you open a position."),
             ("Placing a stop-loss", "A stop-loss order closes a position at a pre-set level to limit a loss. Place it "
                                     "where your trade idea is proven wrong, not where it feels comfortable."),
             ("Sizing each position", "Position sizing links the distance to your stop-loss with the amount you are "
                                      "willing to risk, so every trade risks a similar, planned share of the account."),
             ("Leverage in practice", "Leverage increases both potential gains and potential losses. A small move "
                                      "against a highly leveraged position can remove a large share of the account.")),
            ("position_sizing", "stop_loss_orders", "leverage_risk"), "Pip Academy (synthetic competitor)",
            "static_graphic", "whatsapp", "static_graphic"),
    Company("realestate", W.clients[1], "Real estate", RE_INDUSTRY, RE_NICHE,
            "Down payment basics for home buyers",
            ("Mortgage pre-approval basics", "Closing costs explained"),
            (("Saving for a down payment", "A down payment is the share of a home's price paid upfront in cash; a "
                                           "larger down payment lowers the loan amount first-time buyers borrow."),
             ("Mortgage pre-approval", "A mortgage pre-approval is a lender's conditional statement of how much it may "
                                       "lend, based on income, debts and credit history, so buyers search in a "
                                       "realistic price range."),
             ("Budgeting for closing costs", "Closing costs are the fees paid when a home purchase completes, such as "
                                             "legal, valuation and registration fees; buyers budget for them "
                                             "separately from the down payment."),
             ("Inspecting before buying", "A home inspection checks the structure, roof, wiring and plumbing before "
                                          "purchase so a buyer can renegotiate or walk away if serious defects are "
                                          "found.")),
            ("down_payment", "mortgage_pre_approval", "closing_costs"), "Starter Homes Hub (synthetic competitor)",
            "carousel", "whatsapp", "carousel"),
    Company("fitness", W.clients[2], "Home workouts", S.FITNESS, S.HOME_WORKOUTS,
            "Bodyweight squat basics for home workouts",
            ("Warming up before a home workout", "Rest days for home workouts"),
            (("Warming up at home", "A short warm-up of easy movement such as marching on the spot raises body "
                                    "temperature and prepares the joints before a home workout session."),
             ("The bodyweight squat", "A bodyweight squat keeps the feet about hip-width apart, the chest up and the "
                                      "knees tracking over the toes while the hips move back and down."),
             ("Progressing safely", "Progress in home workouts by adding a few repetitions or a slower tempo each week "
                                    "rather than jumping straight to much harder variations."),
             ("Rest between sessions", "Rest days let muscles recover; many beginner home workout plans alternate "
                                       "training days with lighter activity days.")),
            ("bodyweight_squat", "warm_up_routine", "rest_days"), "Living Room Fit (synthetic competitor)",
            "youtube_short", "youtube", "youtube_short"),
)
BY_CID = {co.cid: co for co in COMPANIES}
SUSPENDED = COMPANIES[2]  # suspended at the end of the journey (its schedules must stop; the others keep running)


def _add(key: str, spec: dict) -> None:
    t = secrets.token_urlsafe(32)
    W.tok[key] = t
    W.table[t] = spec


for _co in COMPANIES:
    _b = _co.brand
    _add(f"{_b}:writer", {"actor_id": f"{_b}-writer", "roles": ["viewer"], "tenant_id": _co.cid, "brand_id": _b,
                          "human": True})
    _add(f"{_b}:reviewer", {"actor_id": f"{_b}-reviewer", "roles": ["brand_editor"], "tenant_id": _co.cid,
                            "brand_id": _b, "human": True})
    _add(f"{_b}:approver", {"actor_id": f"{_b}-approver", "roles": ["sandbox_approver"], "tenant_id": _co.cid,
                            "brand_id": _b, "human": True})
    # the brand editor's own person holding an approver role (same actor id): separation of duties must refuse it
    _add(f"{_b}:editor-approver", {"actor_id": f"{_b}-editor", "roles": ["sandbox_approver"], "tenant_id": _co.cid,
                                   "brand_id": _b, "human": True})

J: dict = {"temporal_schedule_ids": [], "proven": {co.cid: [] for co in COMPANIES}}


# ---- helpers ---------------------------------------------------------------------------------------------------------
def h(key: str, idem: bool = False) -> dict[str, str]:
    return W.h(key, idem=idem)


def need(*keys: str) -> None:
    missing = [k for k in keys if k not in J]
    assert not missing, f"a prerequisite journey step did not complete: {missing}"


def proven(co: Company, step: str) -> None:
    J["proven"][co.cid].append(step)


def _ms(dt: datetime) -> str:
    dt = dt.astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _item(c, who: str, cid: str, **params) -> dict:
    return _ok(c.get(f"{CONTENT}/items/{cid}", headers=h(who), params=params))


def _list(c, who: str, **params) -> dict:
    return _ok(c.get(f"{CONTENT}/items", headers=h(who), params={"limit": 100, **params}))


def _act(c, who: str, cid: str, action: str, body: dict, **params):
    return c.post(f"{CONTENT}/items/{cid}/{action}", headers=h(who, idem=True), json=body, params=params)


def _stages(v: dict) -> dict[int, dict]:
    return {s["index"]: s for s in v.get("stages") or []}


def _bad_stages(v: dict) -> list[str]:
    return [f"{s['index']}:{s['key']}:{s['status']}:{(s.get('reason') or '')[:200]}" for s in v.get("stages") or []
            if s["status"] not in ("PASS", "NOT_APPLICABLE", "PENDING", "WAITING")]


def _ks_runs(c, co: Company, sid: str) -> list[dict]:
    return _ok(c.get(f"{CL}/{co.cid}/knowledge-sources/{sid}/runs", headers=h(f"{co.cid}:admin1")))["runs"]


def _obs(co: Company, platform: str) -> list[dict]:
    t = date.today()
    iso = lambda d: f"{d.isoformat()}T00:00:00.000Z"  # noqa: E731
    return [{"observation_id": f"o-m41lf-{co.key}-{m}-{uuid.uuid4().hex[:6]}", "platform": platform, "metric": m,
             "value": v, "unit": "count", "measure_class": "native", "window_start_at": iso(t - timedelta(days=8)),
             "window_end_at": iso(t - timedelta(days=1)), "observed_at": iso(t), "source": "synthetic",
             "evidence_ref": f"synthetic:m41lf:{co.key}:{m}", "synthetic": True}
            for m, v in (("views", 120.0), ("shares", 6.0))]


def _decide_approval(c, who: str, approval_id: str) -> dict:
    items = _ok(c.get("/sandbox/v1/approvals", headers=h(who)))["items"]
    item = next(i for i in items if i["approval_id"] == approval_id)
    return _ok(c.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers=h(who, idem=True),
                      json={"decision": "approve", "asset_hash": item["asset_hash"],
                            "note": "M41 LF independent synthetic reviewer"}))


def _automation_dump(c, co: Company, sid: str):
    hd = h(f"{co.brand}:editor")

    def dump():
        fires = _fires(c, co.cid, co.brand, sid, hd)
        return {"fires": [(x["slot"], x["outcome"], x["reason"], x["run_status"]) for x in fires[:5]],
                "failed_runs": [_run_failure(c, co.cid, co.brand, x["run_id"], hd) for x in fires[:5]
                                if x["outcome"] == "failed" and x["run_id"]][:1],
                "central_brain_workflows": _temporal_brain_state()}
    return dump


def _pause_schedule(c, co: Company, sid: str, version: int) -> dict:
    """Bound the load: after its first automatic run the schedule is paused through the API (synced to Temporal)."""
    hd = h(f"{co.brand}:editor")
    for _ in range(3):
        r = c.post(f"/sandbox/v1/automations/schedules/{sid}/status", headers=hd,
                   json={"status": "paused", "expected_version": version})
        if r.status_code == 409 and r.json().get("error_code") == "VERSION_CONFLICT":
            version = r.json()["details"]["version"]
            continue
        return _ok(r)
    raise AssertionError("the schedule kept changing while it was being paused")


# ---- fixtures --------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def env(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("m41lf")
    for k, v in {**QUEUES, "BN_TEMPORAL_DISPATCH": "queue", "BN_AUTOMATION_TEMPORAL_SYNC": "1",
                 "BN_KNOWLEDGE_TEMPORAL_SYNC": "1", "BN_PRODUCTION_RUNS_DIR": str(root / "runs"),
                 "BN_MEDIA_STORE_DIR": str(root / "store"), "BN_MEDIA_SCRATCH_DIR": str(root / "scratch"),
                 "BN_MEDIA_JOB_START_WAIT_S": "180", "BN_WORKER_MAX_SCHEDULER_FIRES": "4",
                 "BN_PROVIDER_CONFIG": str(root / "absent-provider-config.json")}.items():
        mp.setenv(k, v)
    yield root
    mp.undo()


@pytest.fixture(scope="module")
def c(db, settings, env):
    with inprocess.build_client(settings, db, W.table) as client:
        yield client


@pytest.fixture(scope="module")
def workers(env, c):
    """The real core worker (this process, its own loop) and the media worker OS process for the whole journey: in
    queue mode every Central Brain execution, schedule fire and render runs on them."""
    media = MediaWorkerProcess(QUEUES, env / "scratch", env / "media.status.json",
                               BN_MEDIA_STORE_DIR=str(env / "store"))
    media.start()
    core = RealCoreWorker()
    try:
        core.__enter__()
        yield {"media": media, "core": core}
    finally:
        try:
            core.__exit__(None, None, None)
        finally:
            media.stop()
            print("m41 lf temporal teardown:",
                  cleanup_temporal(J["temporal_schedule_ids"], QUEUES["BN_TEMPORAL_CORE_QUEUE"], "m41 lf teardown"))


@pytest.fixture(scope="module")
def baseline(admin_engine):
    return {"real": _count(admin_engine, "SELECT count(*) FROM provider_requests WHERE provider_id <> 'mock'"),
            "published": _count(admin_engine, "SELECT count(*) FROM publish_records"),
            "started": datetime.now(UTC)}


# ---- 1. the Super Admin creates each client organisation -------------------------------------------------------------
def test_01_the_super_admin_creates_each_client_organisation(c, workers, baseline):
    nodes = S.seed(c, W)
    if RE_NICHE not in nodes:  # the seed has no real estate industry: the Super Admin adds the branch (API, no SQL)
        parent, path = None, ""
        for level, slug, name, kw in (
                ("industry", "real-estate", "Real Estate", ["property", "housing"]),
                ("category", "residential-property", "Residential property", ["homes", "residential"]),
                ("subcategory", "home-buying", "Home buying", ["buying a home", "mortgage"]),
                ("niche", "first-time-home-buyers", "First-time home buyers",
                 ["down payment", "mortgage pre-approval", "closing costs", "home inspection"])):
            path = f"{path}/{slug}" if path else slug
            if path in nodes:
                parent = nodes[path]["node_id"]
                continue
            parent = _ok(c.post(f"{P}/taxonomy/nodes", headers=h("padmin1"), json={
                "level": level, "slug": slug, "name": name, "parent_id": parent, "keywords": kw}), 201)["node_id"]
    r = c.post(f"{P}/taxonomy/nodes", headers=h(f"{COMPANIES[1].cid}:admin1"),
               json={"level": "industry", "slug": "intruder", "name": "Intruder", "parent_id": None})
    assert r.status_code == 403, r.text  # only the Super Admin edits the taxonomy
    J["nodes"] = S.nodes_by_path(c, W)
    for co in COMPANIES:
        assert co.root in J["nodes"] and co.niche in J["nodes"], co
    for co in COMPANIES:
        created = _ok(c.post(f"{P}/clients", headers=h("padmin1"), json={
            "tenant_id": co.cid, "display_name": f"{co.label} Co (synthetic, Mission 41 LF)"}), 201)
        assert created["tenant_id"] == co.cid
        act = _ok(c.post(f"{P}/clients/{co.cid}/status", headers=h("padmin1"), json={
            "status": "active", "reason": "Mission 41 LF onboarding", "expected_version": created["version"]}))
        assert act["status"] == "active"
        proven(co, "1 created by the Super Admin")
    # only a platform administrator creates client organisations or lists every client
    r = c.post(f"{P}/clients", headers=h(f"{COMPANIES[0].cid}:admin1"),
               json={"tenant_id": f"{W.prefix}-intruder", "display_name": "Intruder"})
    assert r.status_code == 403, r.text
    assert c.get(f"{P}/clients", headers=h(f"{COMPANIES[0].cid}:admin1")).status_code == 403
    listed = {x["tenant_id"] for x in _ok(c.get(f"{P}/clients", headers=h("padmin1"),
                                                params={"q": W.prefix, "limit": 50}))["items"]}
    assert {co.cid for co in COMPANIES} <= listed, listed
    J["clients"] = True


# ---- 2. each client gets its own private workspace -------------------------------------------------------------------
def test_02_each_client_has_its_own_private_workspace(c, workers):
    need("clients")
    sa = _ok(c.get("/sandbox/v1/portal/me", headers=h("padmin1")))
    assert sa["portal"] == "super_admin" and sa["platform_role"] == "platform_admin" and sa["client_role"] is None
    assert "content.read_all_clients" in sa["permissions"]
    for co in COMPANIES:
        me = _ok(c.get("/sandbox/v1/portal/me", headers=h(f"{co.cid}:admin1")))
        assert (me["portal"], me["client_role"], me["platform_role"], me["tenant_id"]) == \
            ("client", "client_admin", None, co.cid), me
        assert "content.read_all_clients" not in me["permissions"]
        v = _ok(c.get("/sandbox/v1/portal/me", headers=h(f"{co.cid}:viewer")))
        assert (v["portal"], v["client_role"], v["permissions"]) == ("client", "client_viewer", ["content.read"])
        own = _ok(c.get(f"{CL}/{co.cid}", headers=h(f"{co.cid}:admin1")))
        assert own["tenant_id"] == co.cid
        for other in COMPANIES:
            if other is not co:
                r = c.get(f"{CL}/{other.cid}", headers=h(f"{co.cid}:admin1"))
                assert r.status_code in (403, 404) and other.label not in r.text, (co.cid, other.cid, r.text)
        proven(co, "2 private workspace (/portal/me, own client only)")
    J["portal"] = True


# ---- 3. taxonomy authorization, brands and niches --------------------------------------------------------------------
def test_03_the_super_admin_authorizes_taxonomy_and_each_client_picks_its_niche_and_brands(c, workers):
    need("portal", "nodes")
    nodes = J["nodes"]
    for co in COMPANIES:
        root, niche = nodes[co.root]["node_id"], nodes[co.niche]["node_id"]
        r = c.post(f"{P}/clients/{co.cid}/taxonomy", headers=h(f"{co.cid}:admin1"), json={"node_id": root})
        assert r.status_code == 403, r.text  # a client never authorizes itself
        au = _ok(c.post(f"{P}/clients/{co.cid}/taxonomy", headers=h("padmin1"),
                        json={"node_id": root, "reason": f"{co.label} subscription (synthetic)"}), 201)
        assert au["created"] is True and au["tenant_id"] == co.cid
        for b, name in ((co.brand, f"{co.label} brand one"), (co.spare, f"{co.label} brand two")):
            _ok(c.post(f"{CL}/{co.cid}/brands", headers=h(f"{co.cid}:admin1"), json={
                "brand_id": b, "name": name, "settings": {"tone": "calm and educational", "language": "en",
                                                          "timezone": "UTC", "approval_policy": "single_independent"}}),
                201)
        sel = _ok(c.put(f"{CL}/{co.cid}/brands/{co.brand}/niches", headers=h(f"{co.cid}:admin1"),
                        json={"node_ids": [niche], "primary_node_id": niche}))
        assert [(s["node_id"], s["is_primary"], s["usable"]) for s in sel["selections"]] == [(niche, True, True)]
        for other in COMPANIES:  # another client's niche lies outside this client's authorized taxonomy
            if other is co:
                continue
            foreign = nodes[other.niche]["node_id"]
            r = c.put(f"{CL}/{co.cid}/brands/{co.spare}/niches", headers=h(f"{co.cid}:admin1"),
                      json={"node_ids": [foreign], "primary_node_id": foreign})
            assert r.status_code == 403 and r.json()["error_code"] == "NICHE_NOT_AUTHORIZED", r.text
            assert c.get(f"{CL}/{other.cid}/taxonomy", headers=h(f"{co.cid}:admin1")).status_code == 403
        tax = _ok(c.get(f"{CL}/{co.cid}/taxonomy", headers=h(f"{co.cid}:admin1")))
        assert {a["node_id"] for a in tax["authorizations"]} == {root}
        visible = {n["node_id"] for n in tax["nodes"]}
        assert niche in visible and not visible & {nodes[o.niche]["node_id"] for o in COMPANIES if o is not co}
        proven(co, "3 taxonomy authorized by the Super Admin; brands and niche chosen by the client")
    J["taxonomy"] = True


# ---- 4. competitors and sources, each with a permission basis --------------------------------------------------------
def test_04_competitors_and_sources_are_registered_with_a_permission_basis(c, workers):
    need("taxonomy")
    J["research"], J["ksrc"] = {}, {}
    nodes = J["nodes"]
    for co in COMPANIES:
        b, ed = co.brand, h(f"{co.brand}:editor")
        comp = _ok(c.post(f"{IH}/competitors", headers=ed, params={"brand_id": b}, json={
            "name": co.competitor, "description": f"Synthetic {co.label.lower()} competitor (Mission 41 LF)",
            "category": co.key, "tags": list(co.research_topics)}), 201)
        src = _ok(c.post(f"{IH}/sources", headers=ed, params={"brand_id": b}, json={"ai_use": "allowed",
            "source_type": "manual_entry", "name": f"{co.competitor} posts (client supplied)",
            "competitor_ids": [comp["competitor_id"]], "permission_basis": "client_supplied",
            "backfill_days": 14}), 201)
        assert src["permission_basis"] == "client_supplied"
        # a client viewer cannot register sources
        assert c.post(f"{IH}/sources", headers=h(f"{co.brand}:viewer"), params={"brand_id": b}, json={"ai_use": "allowed",
            "source_type": "manual_entry", "name": "viewer source", "permission_basis": "client_supplied"}
        ).status_code == 403
        # the taxonomy-aware knowledge source of the client (fixture collector; real collectors ship disabled),
        # synced to its own Temporal Schedule (sandbox cadence 30 s)
        ks = _ok(c.post(f"{CL}/{co.cid}/knowledge-sources", headers=h(f"{co.cid}:admin1"), json={"ai_use": "allowed",
            "node_id": nodes[co.niche]["node_id"], "name": f"{co.label} audience questions archive (client supplied)",
            "permission_basis": "client_supplied", "backfill_days": 3}), 201)
        assert (ks["level"], ks["collector"], ks["permission_basis"]) == ("client", "fixture", "client_supplied"), ks
        J["temporal_schedule_ids"].append(KS.temporal_schedule_id(co.cid, ks["source_id"]))
        # a knowledge source needs a permission basis
        r = c.post(f"{CL}/{co.cid}/knowledge-sources", headers=h(f"{co.cid}:admin1"),
                   json={"ai_use": "allowed", "node_id": nodes[co.niche]["node_id"], "name": "no basis"})
        assert r.status_code == 422, r.text
        J["research"][co.cid] = {"competitor": comp, "source": src}
        J["ksrc"][co.cid] = ks
        proven(co, "4 competitor, research source and knowledge source registered with a permission basis")


# ---- 5. historical research ------------------------------------------------------------------------------------------
def test_05_historical_research_is_ingested(c, workers):
    need("research", "ksrc")
    now = datetime.now(UTC)
    for co in COMPANIES:
        ks = J["ksrc"][co.cid]
        run = _ok(c.post(f"{CL}/{co.cid}/knowledge-sources/{ks['source_id']}/collect",
                         headers=h(f"{co.cid}:admin1", idem=True), json={"mode": "backfill"}))
        assert (run["status"], run["mode"], run["trigger"], run["synthetic"]) == \
            ("completed", "backfill", "api", True), run
        assert run["new_count"] + run["duplicate_count"] >= 1, run
        items = _ok(c.get(f"{CL}/{co.cid}/client-intelligence", headers=h(f"{co.cid}:admin1")))["items"]
        assert items and all(i["review_state"] == "unreviewed" and i["synthetic"] for i in items), items[:2]
        assert {i["node_id"] for i in items} == {J["nodes"][co.niche]["node_id"]}, [i["node_path"] for i in items]
        # the analyst records the competitor's recent posts on the research source (dated in the past week)
        rs = J["research"][co.cid]
        rec = []
        for n in range(6):
            t = co.research_topics[n % len(co.research_topics)]
            rec.append(_ok(c.post(f"{IH}/items", headers=h(f"{co.brand}:editor"), params={"brand_id": co.brand}, json={
                "item_type": "social_post", "title": f"{co.competitor}: {t.replace('_', ' ')} explained ({n})",
                "content": f"A synthetic post about {t.replace('_', ' ')} for {co.label.lower()} audiences.",
                "published_at": (now - timedelta(days=1 + n % 5, hours=n)).isoformat(),
                "source_id": rs["source"]["source_id"], "competitor_id": rs["competitor"]["competitor_id"],
                "tags": [t], "extracted_data": {"topics": [t]}, "synthetic": True}), 201))
        J["research"][co.cid]["items"] = rec
        proven(co, "5 historical research ingested (fixture backfill of the knowledge source; dated research items)")
    J["historical"] = True


# ---- 6/7. knowledge at three levels; scheduled collection on its own -------------------------------------------------
def test_06_knowledge_is_processed_and_stored_at_the_right_level(c, workers):
    need("historical")
    nodes = J["nodes"]
    J["shared"] = {}
    for co in COMPANIES:
        b = co.brand
        # brand memory (per brand): knowledge items + documents whose chunks an independent reviewer approves
        for i, (title, content) in enumerate(co.facts):
            _ok(c.post("/sandbox/v1/knowledge/items", headers=h(f"{b}:editor"), json={
                "brand_id": b, "kind": "knowledge", "title": title, "content": content,
                "source_ref": f"synthetic:m41lf:{b}#{i}", "topic": co.topic}), 201)
            doc = _ok(c.post("/sandbox/v1/knowledge/documents", headers=h(f"{b}:writer"), json={
                "brand_id": b, "title": title, "content": content, "source_ref": f"synthetic:m41lf:{b}:doc#{i}",
                "domain": "general", "topic": co.topic}), 201)
            for chunk in doc["chunk_ids"]:
                _ok(c.post(f"/sandbox/v1/knowledge/chunks/{chunk}/review", headers=h(f"{b}:reviewer"),
                           json={"brand_id": b, "decision": "APPROVED", "note": "independent synthetic review"}))
        # shared approved knowledge (platform level): one platform admin adds it, another approves it
        src = _ok(c.post(f"{P}/knowledge/sources", headers=h("padmin1"), json={"ai_use": "allowed",
            "node_id": nodes[co.niche]["node_id"], "name": f"{co.label} curated guide (licensed, synthetic)",
            "collector": "manual", "permission_basis": "licensed", "compliance_notes": "synthetic licence"}), 201)
        sh = _ok(c.post(f"{P}/knowledge/shared", headers=h("padmin1"), json={
            "source_id": src["source_id"], "node_id": nodes[co.niche]["node_id"], "title": f"{co.topic} (curated)",
            "content": f"{co.facts[0][1]} {co.facts[2][1]}", "synthetic": True}), 201)
        r = c.post(f"{P}/knowledge/shared/{sh['item_id']}/review", headers=h("padmin1"),
                   json={"decision": "approve", "note": "self"})
        assert r.status_code == 403 and r.json()["error_code"] == "SELF_APPROVAL", r.text
        _ok(c.post(f"{P}/knowledge/shared/{sh['item_id']}/review", headers=h("padmin2"),
                   json={"decision": "approve", "note": "independent platform review"}))
        J["shared"][co.cid] = sh
        # private client intelligence: the collector cannot review its own items; another client admin approves
        items = _ok(c.get(f"{CL}/{co.cid}/client-intelligence", headers=h(f"{co.cid}:admin1")))["items"]
        r = c.post(f"{CL}/{co.cid}/client-intelligence/{items[0]['item_id']}/review", headers=h(f"{co.cid}:admin1"),
                   json={"decision": "approve", "note": "self"})
        assert r.status_code == 403 and r.json()["error_code"] == "SELF_APPROVAL", r.text
        for it in items:
            out = _ok(c.post(f"{CL}/{co.cid}/client-intelligence/{it['item_id']}/review",
                             headers=h(f"{co.cid}:admin2"), json={"decision": "approve", "note": "independent"}))
            assert out["review_state"] == "approved"
        g = _ok(c.post(f"{CL}/{co.cid}/brands/{b}/knowledge-grants", headers=h(f"{co.cid}:admin1"), json={
            "node_id": nodes[co.niche]["node_id"], "reason": "brand one uses the client's niche intelligence"}), 201)
        assert g["created"] is True and g["brand_id"] == b
    for co in COMPANIES:
        # the client sees the shared knowledge of its own authorized taxonomy only
        sk = _ok(c.get(f"{CL}/{co.cid}/shared-knowledge", headers=h(f"{co.cid}:admin1")))["items"]
        ids = {i["item_id"] for i in sk}
        assert J["shared"][co.cid]["item_id"] in ids
        assert not ids & {J["shared"][o.cid]["item_id"] for o in COMPANIES if o is not co}
        # the one composer returns every level for the brand, nothing of another client
        comp = _ok(c.post(f"{K}/compose", headers=h(f"{co.brand}:editor"), json={
            "tenant_id": co.cid, "brand_id": co.brand, "query": co.topic, "k": 30}))
        levels = {i["level"] for i in comp["items"]}
        assert levels == {"shared", "client", "brand"}, [(i["level"], i.get("title")) for i in comp["items"]]
        blob = json.dumps(comp)
        for other in COMPANIES:
            if other is not co:
                assert other.cid not in blob and other.facts[0][1][:60] not in blob, (co.cid, other.cid)
        proven(co, "7 knowledge stored at shared / client / brand level (independent reviews; composer returns all "
                   "three, nothing of another client)")
    J["knowledge"] = True


def test_07_scheduled_research_collection_runs_on_its_own(c, workers):
    need("ksrc", "knowledge")
    J["ksched"] = {}
    for co in COMPANIES:
        ks = _ok(c.post(f"{CL}/{co.cid}/knowledge-sources", headers=h(f"{co.cid}:admin1"), json={"ai_use": "allowed",
            "node_id": J["nodes"][co.niche]["node_id"], "name": f"{co.label} audience questions feed (client supplied)",
            "permission_basis": "client_supplied", "backfill_days": 2, "sandbox_interval_seconds": 30}), 201)
        assert ks["schedule_state"] == "synced", ks
        J["temporal_schedule_ids"].append(KS.temporal_schedule_id(co.cid, ks["source_id"]))
        st = _ok(c.get(f"{CL}/{co.cid}/knowledge-sources/{ks['source_id']}/schedule", headers=h(f"{co.cid}:admin1")))
        assert (st["desired_state"], st["recorded_state"], st["interval_seconds"], st["sync_enabled"]) == \
            ("active", "synced", 30, True), st
        assert st["temporal"]["state"] == "present"
        assert st["temporal_schedule_id"] == KS.temporal_schedule_id(co.cid, ks["source_id"])
        J["ksched"][co.cid] = ks
    for co in COMPANIES:
        sid = J["ksched"][co.cid]["source_id"]
        fired = _wait(lambda: [r for r in _ks_runs(c, co, sid) if r["trigger"] == "schedule"
                               and r["status"] in ("completed", "failed")],
                      f"a scheduled knowledge collection for {co.cid}", 300,
                      dump=lambda: [(r["trigger"], r["status"], r["mode"]) for r in _ks_runs(c, co, sid)[:5]])
        run = fired[-1]
        assert (run["status"], run["actor_id"], run["synthetic"]) == ("completed", KS.SYSTEM_ACTOR, True), run
        assert run["temporal_workflow_id"].startswith(KS.temporal_schedule_id(co.cid, sid))
        assert {r["trigger"] for r in _ks_runs(c, co, sid)} == {"schedule"}  # nobody triggered it by hand
        proven(co, "6 scheduled collection ran on its own (Temporal Schedule, system actor, no manual trigger)")
    J["scheduled_collection"] = True


# ---- 9 (research side). opportunities and the creative brief ---------------------------------------------------------
def test_08_opportunities_are_identified_and_a_brief_is_generated_and_reviewed(c, workers):
    need("historical")
    J["brief"] = {}
    for co in COMPANIES:
        b, ed = co.brand, h(f"{co.brand}:editor")
        _ok(c.post(f"{IH}/analysis/run", headers=ed, params={"brand_id": b}, json={"window_days": 7}))
        opp = _ok(c.get(f"{IH}/opportunities", headers=ed, params={"brand_id": b, "window_days": 14}))
        topics = [o["topic"] for o in opp["opportunities"]]
        assert topics and set(topics) <= set(co.research_topics), (co.cid, topics)
        assert all(o["evidence_item_ids"] and o["synthetic"] for o in opp["opportunities"])
        assert opp["own_coverage_basis"] == "not_reported"  # no own_property source: never reported as zero
        for other in COMPANIES:
            if other is not co:
                assert not set(topics) & set(other.research_topics)
        brief = _ok(c.post(f"{IH}/briefs/generate", headers=ed, params={"brand_id": b},
                           json={"brief_type": "weekly", "title": f"{co.label}: weekly intelligence brief"}), 201)
        assert brief["status"] == "generated" and brief["synthetic"] is True and brief["sections"]
        r = c.post(f"{IH}/briefs/{brief['brief_id']}/review", headers=h(f"{co.brand}:viewer"), params={"brand_id": b},
                   json={"decision": "reviewed", "note": "viewer"})
        assert r.status_code == 403, r.text
        rev = _ok(c.post(f"{IH}/briefs/{brief['brief_id']}/review", headers=h(f"{co.brand}:reviewer"),
                         params={"brand_id": b}, json={"decision": "reviewed", "note": "independent human review"}))
        assert rev["status"] == "reviewed"
        J["brief"][co.cid] = {"opportunities": topics, "brief_id": brief["brief_id"]}
        proven(co, "9a opportunities identified from its own research; weekly brief generated and human-reviewed")


# ---- 10. automation: Temporal fires on its own, renders on the media worker ------------------------------------------
def test_09_each_client_automation_fires_on_its_own_and_renders_on_the_media_worker(c, workers, admin_engine):
    need("knowledge")
    media = workers["media"]
    J["automation"] = {}
    started = datetime.now(UTC)
    for co in COMPANIES:
        acc = _ok(c.post("/sandbox/v1/accounts", headers=h(f"{co.cid}:admin1"), json={
            "brand_id": co.brand, "platform": co.platform, "handle": f"{co.brand}-{co.platform}-1",
            "display_name": f"{co.label} {co.platform}", "timezone": "UTC", "approved_formats": [co.fmt],
            "credential_ref": f"vault://bn/{co.cid}/{co.brand}/{co.platform}1"}), 201)
        auto = _activate(c, co.cid, co.brand, co.template, acc["account_id"], author=h(f"{co.brand}:editor"),
                         approver=h(f"{co.brand}:approver"), rotation=list(co.rotation),
                         name=f"{co.label} weekly {co.fmt}")
        s = _ok(c.post(f"/sandbox/v1/automations/{auto['automation_id']}/schedules", headers=h(f"{co.brand}:editor"),
                       json={"kind": "sandbox_interval", "spec": {"every_seconds": 30}, "timezone": "UTC",
                             "account_id": acc["account_id"]}), 201)
        assert s["temporal_state"] == "synced" and s["synthetic"] is True, s
        J["temporal_schedule_ids"].append(TS.temporal_schedule_id(co.cid, s["schedule_id"]))
        J["automation"][co.cid] = {"automation": auto, "schedule": s, "account": acc}
    for co in COMPANIES:
        sid = J["automation"][co.cid]["schedule"]["schedule_id"]
        hd = h(f"{co.brand}:editor")
        hit = _wait(lambda: [x for x in _fires(c, co.cid, co.brand, sid, hd)
                             if x["source"] == "temporal" and x["outcome"] == "executed"],
                    f"an automatic fire for {co.cid}", 900, dump=_automation_dump(c, co, sid))[0]
        _pause_schedule(c, co, sid, J["automation"][co.cid]["schedule"]["version"])
        det = _ok(c.get(f"/sandbox/v1/automations/runs/{hit['run_id']}", headers=hd))
        bad = [f"{x['stage']}:{x.get('production_status')}:{(x.get('reason') or '')[:160]}"
               for x in det["stages"] if x["status"] not in ("succeeded", "skipped")]
        assert hit["run_status"] == "awaiting_approval", (co.cid, bad[:4])
        assert hit["workflow_id"].startswith(TS.temporal_schedule_id(co.cid, sid))
        J["automation"][co.cid].update(fire=hit, run=det)
    # every schedule is paused now; a fire that had already started before its pause finishes on its own (bounded)
    tenants = [co.cid for co in COMPANIES]
    _wait(lambda: _count(admin_engine, "SELECT count(*) FROM automation_runs WHERE tenant_id = ANY(:t) AND status IN"
                         " ('queued', 'running')", t=tenants) == 0, "in-flight automation runs to finish", 600)
    for co in COMPANIES:
        def settled(co=co):
            with admin_engine.begin() as conn:
                rows = conn.execute(text(
                    "SELECT state, worker_identity, synthetic, publish_status FROM media_jobs WHERE tenant_id=:t AND"
                    " brand_id=:b AND created_at >= :s"), {"t": co.cid, "b": co.brand, "s": started}).mappings().all()
            return rows if rows and all(r["state"] in ("SUCCEEDED", "FAILED", "CANCELLED") for r in rows) else None
        jobs = _wait(settled, f"the media jobs of {co.cid} to settle", 600)
        assert all(j["state"] == "SUCCEEDED" for j in jobs), jobs
        assert all(str(j["worker_identity"]).startswith(f"media:{media.pid}@") for j in jobs), jobs
        assert all(j["synthetic"] and j["publish_status"] == "BLOCKED" for j in jobs), jobs
        ar = f"ar-{J['automation'][co.cid]['fire']['run_id']}"
        d = _item(c, f"{co.cid}:admin1", ar)
        assert d["origin"] == "automation" and d["status"] == "awaiting_approval", (d["status"], d["status_reason"])
        assert d["assets"] and all(a["synthetic"] for a in d["assets"])
        J["automation"][co.cid]["content_id"] = ar
        proven(co, f"10a automation ({co.template}) fired on its own via Temporal and rendered on the media worker")
    assert _count(admin_engine, "SELECT count(*) FROM automation_runs WHERE tenant_id = ANY(:t) AND trigger <> "
                  "'schedule'", t=[co.cid for co in COMPANIES]) == 0
    J["automations"] = True


# ---- 8/9/10. the Central Brain production run: knowledge references, brief, media worker, store ----------------------
def _ended(c, co, accepted):
    """A run is accepted at once and carried out by the core worker (Mission 44): its answer once it has ended or waits."""
    def look():
        v = _ok(c.get(f"/sandbox/v1/production/runs/{accepted['run_id']}", headers=h(f"{co.brand}:editor")))
        return v if v["run_status"] not in ("QUEUED", "RUNNING") else None
    return _wait(look, f"the production run of {co.cid} to end", 600)


def test_10_the_central_brain_uses_the_knowledge_and_records_its_references(c, workers, admin_engine, env):
    need("knowledge")
    media = workers["media"]
    store = LocalAssetStore(str(env / "store"))
    J["runs"] = {}
    for i, co in enumerate(COMPANIES):
        started = datetime.now(UTC)
        r = c.post("/sandbox/v1/production/runs", headers=h(f"{co.brand}:editor", idem=True), json={
            "brand_id": co.brand, "pipeline": PIPELINE, "topic": co.topic,
            "planned_date": (date.today() + timedelta(days=230 + i)).isoformat()})
        assert r.status_code == 202, r.text
        v = _ended(c, co, r.json())
        assert v["run_status"] == "AWAITING_APPROVAL", (co.cid, _bad_stages(v))
        st = _stages(v)
        assert st[2]["status"] == "PASS" and st[4]["status"] == "PASS", (st[2]["reason"], st[4]["reason"])
        eid = (st[5].get("provenance") or {}).get("execution_id")
        assert eid, st[5]
        # "why this topic": the execution's recorded references, at every knowledge level
        why = _ok(c.get(f"{K}/executions/{eid}/why", headers=h(f"{co.brand}:editor"), params={"brand_id": co.brand}))
        assert why["workflow_id"] == SCENARIOS[PIPELINE].workflow_id, why["workflow_id"]
        assert (why["topic"] or "").casefold() == co.topic.casefold(), why["topic"]  # the normalized objective
        # W09 has no editorial-brief (C018) step: the brain selected nothing itself, and the rationale says so
        assert why["selected"] is None and "No editorial brief step ran" in why["rationale"], why["rationale"]
        ctx = {x["level"] for x in why["references"] if x["usage"] == "context"}
        used = {x["level"] for x in why["references"] if x["usage"] in ("provided", "cited")}
        assert ctx == {"shared", "client", "brand"}, ctx
        assert used == {"shared", "client", "brand"}, (used, why["counts"])
        assert "Knowledge used by the steps" in why["rationale"], why["rationale"]
        assert all(x["title"] is None for x in why["references"] if x["level"] == "shared")  # never another's text
        for other in COMPANIES:
            if other is not co:
                assert other.cid not in json.dumps(why), (co.cid, other.cid)
                r = c.get(f"{K}/executions/{eid}/why", headers=h(f"{other.brand}:editor"),
                          params={"brand_id": other.brand})
                assert r.status_code == 404 and r.json()["error_code"] == "NOT_FOUND", r.text
        with admin_engine.connect() as conn:
            refs = conn.execute(text("SELECT count(*) FILTER (WHERE tenant_id <> :t OR brand_id <> :b), count(*)"
                                     " FROM knowledge_references WHERE execution_id = :e"),
                                {"t": co.cid, "b": co.brand, "e": uuid.UUID(eid)}).one()
            jobs = conn.execute(text("SELECT state, worker_identity, synthetic FROM media_jobs WHERE tenant_id=:t AND"
                                     " brand_id=:b AND created_at >= :s"),
                                {"t": co.cid, "b": co.brand, "s": started}).mappings().all()
        assert refs[0] == 0 and refs[1] == len(why["references"]), refs
        # production rendered on the media worker process (durable media jobs), never in this process
        assert jobs and all(j["state"] == "SUCCEEDED" and j["synthetic"] for j in jobs), jobs
        assert all(str(j["worker_identity"]).startswith(f"media:{media.pid}@") for j in jobs), jobs
        cid = f"pr-{v['run_id']}"
        d = _item(c, f"{co.cid}:admin1", cid)
        assert d["status"] == "awaiting_approval" and d["assets"], (d["status"], d["status_reason"])
        # the media is stored through the store abstraction (local backend here), hash-verified
        stored = []
        for a in d["assets"]:
            try:
                data = store.get(co.cid, co.brand, a["sha256"])
            except Exception:  # noqa: BLE001 - not every recorded asset is a stored object (e.g. run artifacts)
                continue
            assert hashlib.sha256(data).hexdigest() == a["sha256"]
            stored.append(a["sha256"])
        assert stored, [(a["kind"], a["mime_type"]) for a in d["assets"]]
        J["runs"][co.cid] = {"run": v, "execution_id": eid, "content_id": cid, "why": why, "stored": stored}
        proven(co, "8 Central Brain used shared + client + brand knowledge; per-step references and /why recorded")
        proven(co, f"9b opportunity discovery + content strategy stages ({PIPELINE} run)")
        proven(co, "10b production rendered on the media worker; media stored through the store abstraction")
        # the standard pipeline (W06) has the editorial brief: its "why this topic" names the selected idea and why,
        # from the execution's own recorded references (context at all three levels)
        r6 = c.post("/sandbox/v1/production/runs", headers=h(f"{co.brand}:editor", idem=True), json={
            "brand_id": co.brand, "pipeline": "whatsapp", "topic": co.topic,
            "planned_date": (date.today() + timedelta(days=260 + i)).isoformat()})
        assert r6.status_code == 202, r6.text
        v6 = _ended(c, co, r6.json())
        assert v6["run_status"] == "AWAITING_APPROVAL", (co.cid, _bad_stages(v6))
        e6 = (_stages(v6)[5].get("provenance") or {}).get("execution_id")
        w6 = _ok(c.get(f"{K}/executions/{e6}/why", headers=h(f"{co.brand}:editor"), params={"brand_id": co.brand}))
        assert w6["workflow_id"] == "W06" and w6["selected"] and w6["selected"]["idea_id"], w6["selected"]
        assert w6["selected"]["selection_reason"] and "The editorial brief selected" in w6["rationale"], w6["rationale"]
        assert {x["level"] for x in w6["references"] if x["usage"] == "context"} == {"shared", "client", "brand"}
        assert "Knowledge used by the steps" in w6["rationale"], w6["rationale"]
        for other in COMPANIES:
            if other is not co:
                assert other.cid not in json.dumps(w6), (co.cid, other.cid)
        J["runs"][co.cid]["w06"] = {"execution_id": e6, "content_id": f"pr-{v6['run_id']}"}
        proven(co, "8b W06 run: 'why this topic' names the editorial brief's selected idea and its reason")


# ---- 11. both dashboards ---------------------------------------------------------------------------------------------
def test_11_content_appears_in_the_super_admin_dashboard_and_only_in_its_own_client_portal(c, workers):
    need("runs", "automations")
    ours = {co.cid: {J["runs"][co.cid]["content_id"], J["automation"][co.cid]["content_id"]} for co in COMPANIES}
    allc = _list(c, "padmin1")
    by = {i["content_id"]: i for i in allc["items"]}
    for co in COMPANIES:
        assert ours[co.cid] <= set(by), (co.cid, sorted(by)[:10])
        assert all(by[x]["tenant_id"] == co.cid and by[x]["client_name"] for x in ours[co.cid])
    ov = _ok(c.get(f"{CONTENT}/overview", headers=h("padmin1")))
    assert {co.cid for co in COMPANIES} <= {x["tenant_id"] for x in ov["clients"]}
    for co in COMPANIES:
        mine = {i["content_id"] for i in _list(c, f"{co.cid}:admin1")["items"]}
        assert ours[co.cid] <= mine
        others = set().union(*(ours[o.cid] for o in COMPANIES if o is not co))
        assert not mine & others, (co.cid, mine & others)
        viewer = {i["content_id"] for i in _list(c, f"{co.cid}:viewer")["items"]}
        assert ours[co.cid] <= viewer and not viewer & others
        assert _ok(c.get(f"{CONTENT}/overview", headers=h(f"{co.cid}:viewer")))["clients"] == []
        for x in others:
            r = c.get(f"{CONTENT}/items/{x}", headers=h(f"{co.cid}:admin1"))
            assert r.status_code == 404 and r.json()["error_code"] == "NOT_FOUND", r.text
        other = next(o for o in COMPANIES if o is not co)
        r = c.get(f"{CONTENT}/items", headers=h(f"{co.cid}:admin1"), params={"tenant_id": other.cid})
        assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED", r.text
        proven(co, "11 content in the Super Admin dashboard (all clients) and only in its own client portal")


# ---- 12/13. preview, revision, independent approval, scheduling ------------------------------------------------------
def test_12_preview_revision_and_independent_approval(c, workers):
    need("runs")
    for co in COMPANIES:
        cid = J["runs"][co.cid]["content_id"]
        d = _item(c, f"{co.cid}:viewer", cid)
        sha = next(a["sha256"] for a in d["assets"] if a["previewable"])
        pv = c.get(f"{CONTENT}/items/{cid}/media/{sha}/preview", headers=h(f"{co.cid}:viewer"))
        assert pv.status_code == 200 and hashlib.sha256(pv.content).hexdigest() == sha
        assert pv.headers["x-content-sha256"] == sha and pv.headers["x-synthetic"] == "true"
        assert pv.headers["cache-control"] == "private, no-store"
        for other in COMPANIES:
            if other is not co:
                assert c.get(f"{CONTENT}/items/{cid}/media/{sha}/preview",
                             headers=h(f"{other.cid}:admin1")).status_code == 404
        acts = _item(c, f"{co.brand}:approver", cid)["actions"]
        assert acts["approve"]["allowed"] and acts["request_revision"]["allowed"], acts
        body = {"asset_hash": acts["asset_hash"], "content_version": acts["content_version"], "expected_version": 1}
        # nobody but an independent approver of the client decides
        r = _act(c, f"{co.brand}:editor-approver", cid, "approve", body)
        assert r.status_code == 409 and r.json()["error_code"] == "SELF_APPROVAL", r.text
        r = _act(c, f"{co.cid}:viewer", cid, "approve", body)
        assert r.status_code == 403 and r.json()["error_code"] == "FORBIDDEN", r.text
        r = _act(c, "padmin1", cid, "approve", body, tenant_id=co.cid)
        assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED", r.text
        # the approver asks for a revision; the client's writer regenerates (version 2)
        out = _ok(_act(c, f"{co.brand}:approver", cid, "revision", {**body, "feedback": FEEDBACK}))
        assert out["outcome"] == "REVISION_REQUESTED" and out["item"]["status"] == "revision_required"
        regen = _ok(_act(c, f"{co.brand}:editor", cid, "regenerate", {"expected_version": 1, "feedback": FEEDBACK}))
        assert regen["outcome"] == "REGENERATED" and regen["new_version"] == 2, regen
        new_run = regen["production_run_id"]
        _ended(c, co, {"run_id": new_run})
        again = _item(c, f"{co.brand}:editor", cid)
        assert again["status"] == "awaiting_approval", (again["status"], again["status_reason"])
        acts = _item(c, f"{co.brand}:approver", cid)["actions"]
        body = {"asset_hash": acts["asset_hash"], "content_version": acts["content_version"], "expected_version": 2,
                "note": "M41 LF independent synthetic approver"}
        r = _act(c, f"{co.brand}:editor-approver", cid, "approve", body)
        assert r.status_code == 409 and r.json()["error_code"] == "SELF_APPROVAL", r.text
        ok = _ok(_act(c, f"{co.brand}:approver", cid, "approve", body))
        assert ok["approval_decision"] == "GO" and ok["item"]["status"] == "approved", ok["item"]["status"]
        J["runs"][co.cid]["run_v2"] = new_run
        proven(co, "12 previewed (hash-verified), revision requested, regenerated (v2), approved by an independent "
                   "approver (self-approval, viewer and Super Admin refused)")


def test_13_approved_content_is_scheduled_and_publication_stays_held(c, workers, admin_engine):
    need("runs")
    for co in COMPANIES:
        v2 = J["runs"][co.cid].get("run_v2")
        assert v2, f"{co.cid}: no approved version 2 (step 12 did not complete)"
        cid = J["runs"][co.cid]["content_id"]
        res = _item(c, f"{co.brand}:editor", cid)["actions"]["resume"]
        assert res["allowed"] and res["run_id"] == v2, res
        assert not _item(c, f"{co.brand}:approver", cid)["actions"]["resume"]["allowed"]
        adv = _ok(c.post(f"/sandbox/v1/production/runs/{v2}/advance", headers=h(f"{co.brand}:editor"), json={}))
        assert adv["run_status"] == "AWAITING_EVIDENCE", (adv["run_status"], _bad_stages(adv))
        after = _item(c, f"{co.cid}:admin1", cid)
        assert after["status"] == "scheduled" and after["scheduled_at"], (after["status"], after["status_reason"])
        assert after["published_at"] is None and "nothing is published" in after["status_reason"]
        assert after["schedule"]["state"] == "PREPARED" and after["schedule"]["publish_state"] == "NOT_PUBLISHED"
        assert after["publication"]["verified"] == []
        pub = _ok(c.get(f"{CONTENT}/published", headers=h(f"{co.cid}:admin1")))
        assert pub["items"] == [] and pub["total"] == 0 and pub["live_publishing"] == "OFF"
        assert pub["not_publications"]["prepared_schedules"] >= 1
        proven(co, "13 approved version scheduled (schedule intent PREPARED)")
        proven(co, "14 publication HELD: live publishing OFF, Published Library empty (no fake receipt)")
    sa = _ok(c.get(f"{CONTENT}/published", headers=h("padmin1")))
    assert not {i["content_id"] for i in sa["items"]} & {J["runs"][co.cid]["content_id"] for co in COMPANIES}
    with admin_engine.connect() as conn:
        q = lambda s: conn.execute(text(s), {"t": [co.cid for co in COMPANIES]}).scalar_one()  # noqa: E731
        assert q("SELECT count(*) FROM publish_records WHERE tenant_id = ANY(:t)") == 0
        assert q("SELECT count(*) FROM publication_jobs WHERE tenant_id = ANY(:t) AND NOT synthetic") == 0
        assert q("SELECT count(*) FROM schedule_intents WHERE tenant_id = ANY(:t)"
                 " AND publish_state <> 'NOT_PUBLISHED'") == 0
        assert q("SELECT count(*) FROM schedule_intents WHERE tenant_id = ANY(:t)") >= len(COMPANIES)
    J["scheduled"] = True


# ---- 15. performance -> Learning Center proposal (independently approved) --------------------------------------------
def test_14_synthetic_performance_feeds_a_learning_center_proposal(c, workers):
    need("scheduled")
    for co in COMPANIES:
        rid, b, ed = J["runs"][co.cid]["run_v2"], co.brand, h(f"{co.brand}:editor")
        after_obs = _ok(c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=ed,
                               json={"observations": _obs(co, SCENARIOS[PIPELINE].platform)}))
        assert after_obs["run_status"] == "AWAITING_REVIEW", (after_obs["run_status"], _bad_stages(after_obs))
        _decide_approval(c, f"{b}:approver", after_obs["waiting_for"]["approval_id"])
        fin = _ok(c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=ed, json={}))
        st = _stages(fin)
        w16 = st[18]["evidence"]
        assert st[18]["status"] == "PASS" and w16["verdict"] == "SYNTHETIC_ONLY", st[18]
        assert w16["synthetic_observations"] == 2 and w16["report_decision"] == "GO"
        assert st[19]["status"] == "HELD" and "synthetic" in st[19]["reason"].lower()  # never applied
        assert fin["run_status"] == "COMPLETED_WITH_HOLDS" and fin["published"] is False
        item = _item(c, f"{co.cid}:admin1", J["runs"][co.cid]["content_id"])
        assert item["status"] == "scheduled" and item["published_at"] is None, (item["status"], item["status_reason"])
        # a human turns the (synthetic) performance evidence into a versioned Learning Center proposal
        a, bb = co.research_topics[0], co.research_topics[1]
        prop = _ok(c.post("/sandbox/v1/learning/proposals", headers=ed, json={
            "scope_level": "brand", "tenant_id": co.cid, "brand_id": b, "kind": "strategy",
            "target_key": "strategy:topic_mix",
            "payload": {"topic_mix": {a: 0.5, bb: 0.3, "other": 0.2}, "cadence_per_week": 3,
                        "notes": f"from W16 report {w16['execution_id']} (synthetic observations only)"},
            "rationale": f"W16 report {w16['execution_id']}: verdict {w16['verdict']} on "
                         f"{w16['synthetic_observations']} synthetic observations of run {rid}"}), 201)
        pid, scope = prop["proposal_id"], {"scope_level": "brand", "tenant_id": co.cid, "brand_id": b}
        assert prop["status"] == "PROPOSED"
        r = c.post(f"/sandbox/v1/learning/proposals/{pid}/approve", headers=h(f"{b}:approver"), json=scope)
        assert r.status_code == 409 and r.json()["error_code"] == "EVALUATION_REQUIRED", r.text
        ev = _ok(c.post(f"/sandbox/v1/learning/proposals/{pid}/evaluate", headers=ed, json=scope))
        assert ev["status"] == "EVALUATED" and ev["evaluation"]["passed"] is True
        assert ev["evaluation"]["counts_as_evidence"] is False and ev["evaluation"]["synthetic"] is True
        r = c.post(f"/sandbox/v1/learning/proposals/{pid}/approve", headers=ed, json=scope)
        assert r.status_code == 403 and r.json()["error_code"] == "APPROVER_REQUIRED", r.text
        r = c.post(f"/sandbox/v1/learning/proposals/{pid}/approve", headers=h(f"{b}:editor-approver"), json=scope)
        assert r.status_code == 403 and r.json()["error_code"] == "SELF_APPROVAL", r.text
        for other in COMPANIES:
            if other is not co:
                r = c.post(f"/sandbox/v1/learning/proposals/{pid}/approve", headers=h(f"{other.brand}:approver"),
                           json={**scope, "tenant_id": other.cid, "brand_id": other.brand})
                assert r.status_code == 404, r.text
        ap = _ok(c.post(f"/sandbox/v1/learning/proposals/{pid}/approve", headers=h(f"{b}:approver"), json=scope))
        assert ap["status"] == "APPROVED"
        act = _ok(c.post(f"/sandbox/v1/learning/proposals/{pid}/activate", headers=h(f"{b}:approver"), json=scope))
        assert act["status"] == "ACTIVE"
        J["runs"][co.cid]["learning"] = pid
        proven(co, "15 synthetic observations -> W16 (independently decided) -> W18 advisory (HELD) -> Learning "
                   "Center strategy proposal evaluated, independently approved and activated")
    J["learning"] = True


# ---- 15b. Mission 41 Lane G (journey finding 7): the approved W16 report seeds a proposal that cites it --------------
def test_14b_the_approved_w16_report_seeds_a_learning_proposal_citing_its_knowledge(c, workers, admin_engine):
    """Mission 41 Lane G (operator-approved beyond RC4; journey finding 7): one action turns the run's independently
    approved W16 report into a Learning Center proposal that cites the report, the content it measured and the
    knowledge references recorded for that content (built by the server); a repeat returns the same proposal and
    another client gets 404. It stays PROPOSED: nothing applies by itself."""
    need("learning")
    path = "/sandbox/v1/learning/proposals/from-execution"
    for co in COMPANIES:
        rid, b, ed = J["runs"][co.cid]["run_v2"], co.brand, h(f"{co.brand}:editor")
        st = _stages(_ok(c.get(f"/sandbox/v1/production/runs/{rid}", headers=ed)))
        w16, content = st[18]["evidence"].get("execution_id"), (st[5].get("provenance") or {}).get("execution_id")
        assert w16 and content, (st[18]["evidence"], st[5].get("provenance"))
        a, bb = co.research_topics[0], co.research_topics[1]
        body = {"tenant_id": co.cid, "brand_id": b, "execution_id": w16, "topic_mix": {a: 0.6, bb: 0.25, "other": 0.15},
                "note": "seeded from the run's independently approved W16 report"}
        p = _ok(c.post(path, headers=ed, json=body), 201)
        src = p["payload"]["source"]
        assert (src["execution_id"], src["workflow"], src["verdict"], src["approval"]["decision"]) == (
            w16, "W16", "SYNTHETIC_ONLY", "GO"), src
        assert src["measured_content_execution_ids"] == [content], src
        with admin_engine.connect() as conn:
            n, levels = conn.execute(text(
                "SELECT count(*), coalesce(array_agg(DISTINCT level), '{}') FROM knowledge_references"
                " WHERE tenant_id = :t AND brand_id = :b AND execution_id = ANY(:e)"),
                {"t": co.cid, "b": b, "e": [uuid.UUID(w16), uuid.UUID(content)]}).one()
        assert n > 0 and src["knowledge_references_total"] == n, (n, src["knowledge_references_total"])
        assert set(src["knowledge_reference_counts"]) == set(levels), (src["knowledge_reference_counts"], levels)
        assert {r["execution_id"] for r in src["knowledge_references"]} <= {w16, content}
        assert (p["status"], p["auto_apply"], p["fine_tuning"], p["counts_as_evidence"]) == (
            "PROPOSED", False, False, False), p
        again = c.post(path, headers=ed, json=body)
        assert again.status_code == 200 and again.json()["proposal_id"] == p["proposal_id"], again.text
        for other in COMPANIES:
            if other is not co:
                assert other.cid not in json.dumps(p), (co.cid, other.cid)
                r = c.post(path, headers=h(f"{other.brand}:editor"),
                           json={**body, "tenant_id": other.cid, "brand_id": other.brand})
                assert r.status_code == 404 and r.json()["error_code"] == "NOT_FOUND", r.text
        proven(co, "15b the approved W16 report seeded a Learning Center proposal citing the report, the content it "
                   "measured and that content's knowledge references (Lane G, finding 7)")


# ---- isolation drill: a suspended client's schedules stop, the others keep running -----------------------------------
def test_15_a_suspended_clients_scheduled_collection_stops_while_the_others_run(c, workers, admin_engine):
    need("scheduled_collection", "ksched")
    co = SUSPENDED
    cur = _ok(c.get(f"{CL}/{co.cid}", headers=h("padmin1")))
    _ok(c.post(f"{P}/clients/{co.cid}/status", headers=h("padmin1"), json={
        "status": "suspended", "reason": "Mission 41 LF suspension drill", "expected_version": cur["version"]}))
    at = datetime.now(UTC)
    # Mission 41 Lane G (finding 8): the suspension paused the client's own schedule on Temporal at once (the loop
    # below reuses ``sid`` for the other clients; the suspended client's source id is read again after it)
    tsid = KS.temporal_schedule_id(co.cid, J["ksched"][co.cid]["source_id"])
    paused, actions_at_suspension = _temporal_schedule_state(tsid)
    assert paused is True, tsid
    time.sleep(1)

    def after(r):
        return datetime.fromisoformat(str(r["started_at"]).replace("Z", "+00:00")) > at

    for other in COMPANIES:
        if other is co:
            continue
        sid = J["ksched"][other.cid]["source_id"]
        got = _wait(lambda: [r for r in _ks_runs(c, other, sid) if r["trigger"] == "schedule" and after(r)
                             and r["status"] == "completed"], f"{other.cid} collecting after the suspension", 300)
        assert got
    # the suspended client's own schedule stayed paused (Temporal started nothing) and collected nothing; before
    # Mission 41 Lane G it kept firing and only the fire-time refusal stopped the collection (still in place)
    sid = J["ksched"][co.cid]["source_id"]
    time.sleep(35)
    paused, actions = _temporal_schedule_state(tsid)
    assert paused is True and actions == actions_at_suspension, (paused, actions, actions_at_suspension)
    assert not [r for r in _ks_runs(c, co, sid) if after(r)], [(r["trigger"], r["status"], r["started_at"])
                                                               for r in _ks_runs(c, co, sid)[:4]]
    assert _count(admin_engine, "SELECT count(*) FROM knowledge_collection_runs WHERE tenant_id=:t AND started_at > :s",
                  t=co.cid, s=at) == 0
    proven(co, "isolation drill: suspended -> its Temporal schedule is paused and collects nothing while the other "
               "clients collect")


def _temporal_schedule_state(tsid: str) -> tuple[bool, int]:
    """(paused, number of actions Temporal has taken): counted by Temporal itself, no clock comparison."""
    import asyncio

    from brain_nexus.workflows.worker import connect

    async def go():
        cl = await connect()
        d = await cl.get_schedule_handle(tsid).describe()
        return bool(d.schedule.state.paused), int(d.info.num_actions)
    return asyncio.run(go())


# ---- nothing real, nothing published; the journey record -------------------------------------------------------------
def test_16_nothing_real_was_called_and_nothing_was_published(c, workers, admin_engine, baseline):
    tenants = [co.cid for co in COMPANIES]
    real = "SELECT count(*) FROM provider_requests WHERE provider_id <> 'mock'"
    assert _count(admin_engine, real) == baseline["real"]
    assert _count(admin_engine, "SELECT count(*) FROM provider_requests WHERE provider_id <> 'mock'"
                  " AND tenant_id = ANY(:t)", t=tenants) == 0
    assert _count(admin_engine, "SELECT count(*) FROM publish_records") == baseline["published"]
    assert _count(admin_engine, "SELECT count(*) FROM publish_records WHERE tenant_id = ANY(:t)", t=tenants) == 0
    with admin_engine.connect() as conn:
        usage = {r[0]: r[1] for r in conn.execute(text(
            "SELECT tenant_id, count(*) FROM provider_requests WHERE tenant_id = ANY(:t) GROUP BY tenant_id"),
            {"t": tenants})}
        mixed = conn.execute(text(
            "SELECT count(*) FROM brain_executions e JOIN brands b ON b.brand_id = e.brand_id"
            " WHERE e.tenant_id = ANY(:t) AND b.tenant_id <> e.tenant_id"), {"t": tenants}).scalar_one()
    assert mixed == 0
    assert set(usage) == set(tenants), usage  # each client has its own (mock) usage records
    print("m41 lf journey proven steps:", json.dumps(J["proven"], indent=1))

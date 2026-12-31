"""Mission 41 lane F: the cross-client isolation matrix (sandbox, pre-T00; operator-approved scope beyond RC4).

Every Mission 41 surface is checked at four layers, table-driven (a future surface is one more row):

* **API** (``API_ROWS``): another client's principal gets the existing refusal code (403 for another client's path,
  404 for another client's record addressed through its own scope, the promotion consent / withdraw routes included
  since Mission 41 Lane G finding 3) and the body never carries the owner's canary or record ids. Every read
  refusal has an owner control (the owner's request for the same record answers 200), so no refusal is vacuous,
  and some controls must return the canary, so the leak check is meaningful. Rows with an ``oracle`` also prove
  that the owner's id is answered exactly like an id that names nothing.
* **Database** (``DB_ROWS``): the application role under FORCE RLS returns zero rows of the other client (and of
  another brand of the same client where the policy is brand-scoped), with an owner control count above zero.
* **Workflow**: a schedule fire addressed to client B never runs client A's schedule or source (automation, research
  and knowledge fire activities); a suspended client's fires are refused while the other clients keep collecting.
* **Media delivery**: another client's asset hash is refused before any store read (local store spied; Cloudinary
  through the signature-verifying fake transport, never the network), and no delivery URL is persisted.

Three synthetic clients are created through the platform API (never SQL); the SQL here only reads evidence (and
removes this module's Cloudinary rows at the end, as the lane B modules do). Mock providers only.
"""

from __future__ import annotations

import hashlib
import io
import itertools
import json
import re
import secrets
import shutil
import time
import uuid
import zipfile
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from typing import Any

import pytest
from sqlalchemy import text

from brain_nexus.connectors import activation_b91 as act
from brain_nexus.core.service_names import NAMES
from brain_nexus.media import cloudinary_store as cs
from brain_nexus.media import rights_records
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.m45_content_support import asset as content_asset
from brain_nexus.tests.cloudinary_fake import CLOUD, ENV, KEY, SECRET, FakeCloudinary
from brain_nexus.tests.test_m38_e2e_three_clients import _activate
from brain_nexus.tests.test_m41_lb_0041_migration import drop_cloudinary_rows
from brain_nexus.tests.test_m41_lb_cloudinary_db import _people, activate, principal, store_settings
from brain_nexus.tests.test_m41_lb_cloudinary_store import png
from brain_nexus.workflows import knowledge_schedules as KS
from brain_nexus.workflows import research_schedules as R
from brain_nexus.workflows.automation import schedule as AS
from brain_nexus.workflows.automation import temporal_schedules as TS
from brain_nexus.workflows.automation.store import AutomationStore

UTC = timezone.utc
W = S.world("m41iso", 3)
A, B, CS = W.clients  # A: the owner of every probed record; B: the other client; CS: suspended in the drill
P, CL, K, IH = ("/sandbox/v1/platform", "/sandbox/v1/clients", "/sandbox/v1/category-knowledge",
                "/sandbox/v1/intelligence")
CONTENT, LEARN, CREATIVE, AUTO = ("/sandbox/v1/content", "/sandbox/v1/learning", "/sandbox/v1/creative",
                                  "/sandbox/v1/automations")
MARK = {t: f"ISOMARK{secrets.token_hex(4)}" for t in W.clients}  # canary: never in another client's response
ROOT = {A: S.FOREX, B: S.FITNESS, CS: S.BAKING}
NICHE = {A: S.FOREX_BEGINNERS, B: S.HOME_WORKOUTS, CS: S.SOURDOUGH}
# different topics: deterministic synthetic renders of one topic are byte-identical across clients
TOPIC = {A: "Position sizing basics for forex beginners", B: "Bodyweight squat basics for home workouts",
         CS: "Feeding a sourdough starter"}


def _add(key: str, spec: dict) -> None:
    t = secrets.token_urlsafe(32)
    W.tok[key] = t
    W.table[t] = spec


# brand memory of each content brand (W06 needs approved knowledge for its topic), reviewed independently
FACTS = {
    A: (("Risk per trade", "Risk management means deciding in advance how much of your account you are prepared "
                           "to lose on a single trade, and writing that limit down before you open a position."),
        ("Placing a stop-loss", "A stop-loss order closes a position at a pre-set level to limit a loss. Place it "
                                "where your trade idea is proven wrong, not where it feels comfortable."),
        ("Sizing each position", "Position sizing links the distance to your stop-loss with the amount you are "
                                 "willing to risk, so every trade risks a similar, planned share of the account."),
        ("Leverage in practice", "Leverage increases both potential gains and potential losses. A small move against "
                                 "a highly leveraged position can remove a large share of the account.")),
    B: (("Warming up at home", "A short warm-up of easy movement such as marching on the spot raises body "
                               "temperature and prepares the joints before a home workout session."),
        ("The bodyweight squat", "A bodyweight squat keeps the feet about hip-width apart, the chest up and the "
                                 "knees tracking over the toes while the hips move back and down."),
        ("Progressing safely", "Progress in home workouts by adding a few repetitions or a slower tempo each week "
                               "rather than jumping straight to much harder variations."),
        ("Rest between sessions", "Rest days let muscles recover; many beginner home workout plans alternate "
                                  "training days with lighter activity days.")),
}

for _t in W.clients:
    for _b in (f"{_t}-one", f"{_t}-two"):
        _add(f"{_b}:approver", {"actor_id": f"{_b}-approver", "roles": ["sandbox_approver"], "tenant_id": _t,
                                "brand_id": _b, "human": True})
    _add(f"{_t}-one:writer", {"actor_id": f"{_t}-one-writer", "roles": ["viewer"], "tenant_id": _t,
                              "brand_id": f"{_t}-one", "human": True})
    _add(f"{_t}-one:reviewer", {"actor_id": f"{_t}-one-reviewer", "roles": ["brand_editor"], "tenant_id": _t,
                                "brand_id": f"{_t}-one", "human": True})


def h(key: str, idem: bool = False) -> dict[str, str]:
    return W.h(key, idem=idem)


def _ok(r, code: int = 200) -> Any:
    assert r.status_code == code, f"{r.status_code} {r.text[:1500]}"
    return r.json()


def _ms(dt: datetime) -> str:
    dt = dt.astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _slot(now: datetime | None = None) -> datetime:
    """The latest legitimate 30 s sandbox slot (the automation fire's slot policy accepts it as on time)."""
    now = now or datetime.now(UTC)
    slots = AS.slots_between("sandbox_interval", {"every_seconds": 30}, "UTC", now - timedelta(minutes=2), now)
    assert slots, "no 30 s slot in the last two minutes"
    return slots[-1]


# ---- the synthetic world (product APIs only) -------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("m41iso")
    for k, v in {"BN_PRODUCTION_RUNS_DIR": str(root / "runs"), STORE_ENV: str(root / "store"),
                 "BN_PROVIDER_CONFIG": str(root / "absent-provider-config.json")}.items():
        mp.setenv(k, v)
    for k in ("BN_TEMPORAL_DISPATCH", "BN_AUTOMATION_TEMPORAL_SYNC", "BN_KNOWLEDGE_TEMPORAL_SYNC",
              "BN_RESEARCH_TEMPORAL_SYNC", "BN_MEDIA_STORE_BACKEND"):
        mp.delenv(k, raising=False)  # in-process, no Temporal Schedule is created by this module
    with inprocess.build_client(settings, db, W.table) as client:
        client.store_root = root / "store"
        yield client
    mp.undo()


def _brand_memory(c, t: str) -> None:
    b = f"{t}-one"
    for i, (title, content) in enumerate(FACTS[t]):
        _ok(c.post("/sandbox/v1/knowledge/items", headers=h(f"{b}:editor"), json={
            "brand_id": b, "kind": "knowledge", "title": title, "content": content,
            "source_ref": f"synthetic:m41iso:{b}#{i}", "topic": TOPIC[t]}), 201)
        doc = _ok(c.post("/sandbox/v1/knowledge/documents", headers=h(f"{b}:writer"), json={
            "brand_id": b, "title": title, "content": content, "source_ref": f"synthetic:m41iso:{b}:doc#{i}",
            "domain": "general", "topic": TOPIC[t]}), 201)
        for chunk in doc["chunk_ids"]:
            _ok(c.post(f"/sandbox/v1/knowledge/chunks/{chunk}/review", headers=h(f"{b}:reviewer"),
                       json={"brand_id": b, "decision": "APPROVED", "note": "independent synthetic review"}))


def _content_run(c, t: str) -> dict:
    b = f"{t}-one"
    _brand_memory(c, t)
    r = c.post("/sandbox/v1/production/runs", headers=h(f"{b}:editor", idem=True), json={
        "brand_id": b, "pipeline": "whatsapp", "topic": TOPIC[t],
        "planned_date": (date.today() + timedelta(days=260)).isoformat()})
    assert r.status_code == 202, r.text
    v = r.json()
    assert v["run_status"] == "AWAITING_APPROVAL", [(s["index"], s["status"], (s.get("reason") or "")[:160])
                                                   for s in v["stages"]]
    eid = next(s for s in v["stages"] if s["key"] == "agent_delegation")["provenance"]["execution_id"]
    return {"run": v["run_id"], "cid": f"pr-{v['run_id']}", "eid": eid}


def _build(c, db, settings, t: str, nodes: dict, *, full: bool) -> dict:
    b1 = f"{t}-one"
    ed, adm, adm2, appr = f"{b1}:editor", f"{t}:admin1", f"{t}:admin2", f"{b1}:approver"
    root, niche = nodes[ROOT[t]]["node_id"], nodes[NICHE[t]]["node_id"]
    m = MARK[t]
    x: dict = {"brand": b1, "root": root, "niche": niche}
    x["auth"] = _ok(c.post(f"{P}/clients/{t}/taxonomy", headers=h("padmin1"),
                           json={"node_id": root, "reason": "isolation matrix subscription"}), 201)["authorization_id"]
    _ok(c.put(f"{CL}/{t}/brands/{b1}/niches", headers=h(adm), json={"node_ids": [niche], "primary_node_id": niche}))
    x["ks"] = _ok(c.post(f"{CL}/{t}/knowledge-sources", headers=h(adm), json={"ai_use": "allowed",
        "node_id": niche, "name": f"{m} knowledge source", "permission_basis": "client_supplied",
        "backfill_days": 3}), 201)["source_id"]
    hb = {"brand_id": b1}
    x["fsrc"] = _ok(c.post(f"{IH}/sources", headers=h(ed), params=hb, json={"ai_use": "allowed",
        "source_type": "youtube_channel", "name": f"{m} fixture channel", "permission_basis": "public_api_terms"}),
        201)["source_id"]
    acc = _ok(c.post("/sandbox/v1/accounts", headers=h(adm), json={
        "brand_id": b1, "platform": "whatsapp", "handle": f"{b1}-wa-1", "display_name": f"{t} whatsapp",
        "timezone": "UTC", "approved_formats": ["whatsapp_text"], "credential_ref": f"vault://bn/{t}/{b1}/wa1"}), 201)
    auto = _activate(c, t, b1, "whatsapp_educational", acc["account_id"], author=h(ed), approver=h(appr),
                     rotation=[TOPIC[t]], name=f"{m} automation")
    sch = _ok(c.post(f"{AUTO}/{auto['automation_id']}/schedules", headers=h(ed), json={
        "kind": "sandbox_interval", "spec": {"every_seconds": 30}, "timezone": "UTC",
        "account_id": acc["account_id"]}), 201)
    x.update(account=acc["account_id"], aid=auto["automation_id"], aver=auto["version"], sid=sch["schedule_id"],
             sver=sch["version"])
    if not full:
        return x
    # knowledge at the client level: a fixture backfill, a private note independently approved, a brand grant
    x["krun"] = _ok(c.post(f"{CL}/{t}/knowledge-sources/{x['ks']}/collect", headers=h(adm, idem=True),
                           json={"mode": "backfill"}))["run_id"]
    x["ci"] = _ok(c.post(f"{CL}/{t}/client-intelligence", headers=h(adm), json={"ai_use": "allowed",
        "title": f"{m} private client note", "content": f"{TOPIC[t]}. {m} synthetic private intelligence of this client only: {TOPIC[t]}.",
        "node_id": niche, "source_label": "client team (synthetic)", "permission_basis": "client_supplied",
        "synthetic": True}), 201)["item_id"]
    _ok(c.post(f"{CL}/{t}/client-intelligence/{x['ci']}/review", headers=h(adm2),
               json={"decision": "approve", "note": "independent client review"}))
    x["grant"] = _ok(c.post(f"{CL}/{t}/brands/{b1}/knowledge-grants", headers=h(adm), json={
        "node_id": niche, "reason": "brand one uses the client's niche intelligence"}), 201)["grant_id"]
    x["promo"] = _ok(c.post(f"{CL}/{t}/promotions", headers=h(adm),
                            json={"client_item_id": x["ci"], "node_id": niche}), 201)["promotion_id"]
    # content (W06 in-process): the Central Brain records the knowledge it was given
    x.update(_content_run(c, t))
    why = _ok(c.get(f"{K}/executions/{x['eid']}/why", headers=h(ed), params={"brand_id": b1}))
    assert why["references"], why  # knowledge_references rows exist for this execution
    d = _ok(c.get(f"{CONTENT}/items/{x['cid']}", headers=h(appr)))
    x["shas"] = [a["sha256"] for a in d["assets"]]
    x["sha"] = next(a["sha256"] for a in d["assets"] if a["previewable"])
    x["hash"], x["cver"] = d["actions"]["asset_hash"], d["actions"]["content_version"]
    x["status"] = d["status"]
    # the Learning Center: a brand-scope strategy proposal
    x["pid"] = _ok(c.post(f"{LEARN}/proposals", headers=h(ed), json={
        "scope_level": "brand", "tenant_id": t, "brand_id": b1, "kind": "strategy", "target_key": "strategy:topic_mix",
        "payload": {"topic_mix": {"education": 0.6, "other": 0.4}, "cadence_per_week": 3,
                    "notes": f"{m} synthetic isolation proposal"},
        "rationale": f"{m} synthetic isolation matrix proposal"}), 201)["proposal_id"]
    # research (Intelligence Hub): competitor, manual source + collection, research item, brief
    x["comp"] = _ok(c.post(f"{IH}/competitors", headers=h(ed), params=hb, json={
        "name": f"{m} competitor", "description": "synthetic competitor", "category": "isolation"}), 201
                    )["competitor_id"]
    x["msrc"] = _ok(c.post(f"{IH}/sources", headers=h(ed), params=hb, json={"ai_use": "allowed",
        "source_type": "manual_entry", "name": f"{m} manual source", "competitor_ids": [x["comp"]],
        "permission_basis": "client_supplied"}), 201)["source_id"]
    now = datetime.now(UTC)
    x["col"] = _ok(c.post(f"{IH}/sources/{x['msrc']}/collect", headers=h(ed), params=hb, json={
        "mode": "manual", "entries": [{"title": f"{m} manual entry", "content": "synthetic manual entry",
                                       "published_at": _ms(now - timedelta(days=1)), "synthetic": True}]})
                   )["collection_id"]
    x["item"] = _ok(c.post(f"{IH}/items", headers=h(ed), params=hb, json={
        "item_type": "social_post", "title": f"{m} research item", "content": "synthetic research item",
        "published_at": (now - timedelta(days=2)).isoformat(), "source_id": x["msrc"], "competitor_id": x["comp"],
        "tags": ["isolation"], "extracted_data": {"topics": ["isolation_topic"]}, "synthetic": True}), 201)["item_id"]
    x["brief"] = _ok(c.post(f"{IH}/briefs/generate", headers=h(ed), params=hb,
                            json={"brief_type": "weekly", "title": f"{m} weekly brief"}), 201)["brief_id"]
    # media (local store): a creative upload carrying the canary in its label
    up = c.post(f"{CREATIVE}/assets", headers=h(ed), content=png(m, 3, 3), params={"label": f"{m} upload"})
    x["csha"] = _ok(up, 201)["sha256"]
    # one automation fire of the client's own schedule (the activity path, no executor: the run stays queued)
    out = AutomationStore(db, settings).fire(t, x["sid"], _slot(), source="temporal", workflow_id=f"iso-{t}")
    assert out["outcome"] == "queued", out
    x["arun"] = out["run_id"]
    return x


@pytest.fixture(scope="module")
def world(c, db, settings, admin_engine):
    nodes = S.seed(c, W)
    S.onboard(c, W)
    X: dict = {"nodes": nodes}
    for t in (A, B):
        X[t] = _build(c, db, settings, t, nodes, full=True)
    X[CS] = _build(c, db, settings, CS, nodes, full=False)
    a, b = X[A], X[B]
    assert set(a["shas"]).isdisjoint(b["shas"]), "the two clients' renders must differ for the media rows"
    # a revision request on A's item (content_revisions row whose feedback carries the canary)
    _ok(c.post(f"{CONTENT}/items/{a['cid']}/revision", headers=h(f"{A}-one:approver", idem=True), json={
        "asset_hash": a["hash"], "content_version": a["cver"], "expected_version": 1,
        "feedback": f"{MARK[A]} please shorten the opening line"}))
    a["status"] = _ok(c.get(f"{CONTENT}/items/{a['cid']}", headers=h(f"{A}:admin1")))["status"]
    X["F"] = _flat(X)
    yield X
    drop_cloudinary_rows(admin_engine, list(W.clients))


def _flat(X: dict) -> dict[str, Any]:
    """Placeholders for the tables below: ``{A}``, ``{B1}`` (brand one of B), ``{a_<key>}`` (A's records)."""
    f: dict[str, Any] = {"A": A, "B": B, "A1": f"{A}-one", "A2": f"{A}-two", "B1": f"{B}-one", "B2": f"{B}-two"}
    for who, t in (("a", A), ("b", B)):
        for k, v in X[t].items():
            if isinstance(v, (str, int)):
                f[f"{who}_{k}"] = v
    return f


def _fmt(v: Any, F: dict[str, Any]) -> Any:
    if isinstance(v, str):
        m = re.fullmatch(r"\{(\w+)\}", v)
        return F[m.group(1)] if m else v.format(**F)
    if isinstance(v, dict):
        return {k: _fmt(x, F) for k, x in v.items()}
    if isinstance(v, list):
        return [_fmt(x, F) for x in v]
    return v


def _owner_ids(X: dict) -> set[str]:
    a = X[A]
    keys = ("cid", "run", "eid", "sha", "ks", "krun", "ci", "grant", "promo", "pid", "auth", "comp", "msrc", "fsrc",
            "col", "item", "brief", "aid", "sid", "arun", "account", "csha")
    return {str(a[k]) for k in keys if a.get(k)} | {str(s) for s in a.get("shas", [])}


def _no_leak(X: dict, sent: str, body: str, where: str) -> None:
    assert MARK[A] not in body, f"{where}: the owner's canary leaked: {body[:400]}"
    leaked = sorted(i for i in _owner_ids(X) if i not in sent and i in body)
    assert not leaked, f"{where}: owner record ids leaked: {leaked} in {body[:400]}"


# ---- API layer -------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ApiRow:
    id: str
    method: str
    path: str
    who: str
    status: int  # 200: a listing of the caller's own scope (it must carry nothing of the owner)
    codes: tuple[str, ...] = ()
    params: dict = field(default_factory=dict)
    body: dict | None = None
    idem: bool = False
    owner: str | None = None  # read rows: the same request by the owner answers 200 (the refusal is not vacuous)
    owner_path: str | None = None
    owner_params: dict | None = None
    canary: bool = False  # the owner's answer carries the canary (the leak check is meaningful)
    oracle: str | None = None  # this owner id is answered exactly like a random id (no existence oracle)


SD, NF, PAR = ("SCOPE_DENIED",), ("NOT_FOUND",), ("PLATFORM_ADMIN_REQUIRED",)
NA, SNF = ("NICHE_NOT_AUTHORIZED",), ("SCHEDULE_NOT_FOUND",)
# Mission 41 Lane G (finding 3): the promotion consent / withdraw routes answered 409 INVALID_STATE for another
# client's (or an unknown) promotion id; they now answer 404 NOT_FOUND like every other record addressed through the
# caller's own scope (still no leak, no existence oracle: checked). 409 INVALID_STATE stays for the caller's own
# closed promotions (tests/test_m41_lg_journey_fixes.py).
API_ROWS: tuple[ApiRow, ...] = (
    # content items, previews and downloads (the Content Command Center)
    ApiRow("content/item", "GET", f"{CONTENT}/items/{{a_cid}}", "{B}:admin1", 404, NF, owner="{A}:admin1",
           oracle="a_cid"),
    ApiRow("content/preview", "GET", f"{CONTENT}/items/{{a_cid}}/media/{{a_sha}}/preview", "{B}:viewer", 404, NF,
           owner="{A}:viewer", oracle="a_cid"),
    ApiRow("content/download", "GET", f"{CONTENT}/items/{{a_cid}}/media/{{a_sha}}/download", "{B1}:editor", 404, NF,
           owner="{A1}:editor", oracle="a_cid"),
    ApiRow("content/own-item-other-hash", "GET", f"{CONTENT}/items/{{b_cid}}/media/{{a_sha}}/download",
           "{B1}:editor", 404, NF, oracle="a_sha", owner="{A1}:editor",
           owner_path=f"{CONTENT}/items/{{a_cid}}/media/{{a_sha}}/download"),
    ApiRow("content/list-other-client", "GET", f"{CONTENT}/items", "{B}:admin1", 403, SD,
           params={"tenant_id": "{A}"}, owner="padmin1"),
    ApiRow("content/list-own", "GET", f"{CONTENT}/items", "{B}:admin1", 200, params={"limit": 100}),
    ApiRow("content/published-other-client", "GET", f"{CONTENT}/published", "{B}:admin1", 403, SD,
           params={"tenant_id": "{A}"}, owner="padmin1"),
    ApiRow("content/overview", "GET", f"{CONTENT}/overview", "{B}:admin1", 200),
    ApiRow("content/approve", "POST", f"{CONTENT}/items/{{a_cid}}/approve", "{B1}:approver", 404, NF, idem=True,
           body={"asset_hash": "{a_hash}", "content_version": "{a_cver}", "expected_version": 1}, oracle="a_cid"),
    ApiRow("content/revision", "POST", f"{CONTENT}/items/{{a_cid}}/revision", "{B1}:approver", 404, NF, idem=True,
           body={"asset_hash": "{a_hash}", "content_version": "{a_cver}", "expected_version": 1,
                 "feedback": "cross-client revision attempt"}, oracle="a_cid"),
    ApiRow("content/regenerate", "POST", f"{CONTENT}/items/{{a_cid}}/regenerate", "{B1}:editor", 404, NF, idem=True,
           body={"expected_version": 1, "feedback": "cross-client regenerate attempt"}, oracle="a_cid"),
    # portal and client workspace
    ApiRow("portal/me", "GET", "/sandbox/v1/portal/me", "{B}:admin1", 200),
    ApiRow("portal/other-client", "GET", f"{CL}/{{A}}", "{B}:admin1", 403, SD, owner="{A}:admin1"),
    # taxonomy authorizations
    ApiRow("taxonomy/client-view", "GET", f"{CL}/{{A}}/taxonomy", "{B}:admin1", 403, SD, owner="{A}:admin1"),
    ApiRow("taxonomy/revoke", "POST", f"{P}/clients/{{A}}/taxonomy/{{a_auth}}/revoke", "{B}:admin1", 403, PAR,
           body={"reason": "cross-client revoke attempt"}),
    ApiRow("taxonomy/authorize", "POST", f"{P}/clients/{{A}}/taxonomy", "{B}:admin1", 403, PAR,
           body={"node_id": "{b_root}", "reason": "cross-client authorize attempt"}),
    ApiRow("taxonomy/platform-matrix", "GET", f"{P}/taxonomy/authorizations", "{B}:admin1", 403, PAR,
           owner="padmin1"),
    # brand niches
    ApiRow("niches/other-client", "GET", f"{CL}/{{A}}/brands/{{A1}}/niches", "{B}:admin1", 403, SD,
           owner="{A}:admin1"),
    ApiRow("niches/set-other-client", "PUT", f"{CL}/{{A}}/brands/{{A1}}/niches", "{B}:admin1", 403, SD,
           body={"node_ids": ["{b_niche}"], "primary_node_id": "{b_niche}"}),
    ApiRow("niches/other-brand-own-path", "GET", f"{CL}/{{B}}/brands/{{A1}}/niches", "{B}:admin1", 404, NF,
           owner="{A}:admin1", owner_path=f"{CL}/{{A}}/brands/{{A1}}/niches"),
    # knowledge grants
    ApiRow("grants/other-client", "GET", f"{CL}/{{A}}/brands/{{A1}}/knowledge-grants", "{B}:admin1", 403, SD,
           owner="{A}:admin1"),
    ApiRow("grants/revoke-other-client", "POST", f"{CL}/{{A}}/brands/{{A1}}/knowledge-grants/{{a_grant}}/revoke",
           "{B}:admin1", 403, SD, body={"reason": "cross-client revoke attempt"}),
    ApiRow("grants/revoke-other-id", "POST", f"{CL}/{{B}}/brands/{{B1}}/knowledge-grants/{{a_grant}}/revoke",
           "{B}:admin1", 404, NF, body={"reason": "cross-client revoke attempt"}, oracle="a_grant"),
    ApiRow("grants/grant-foreign-niche", "POST", f"{CL}/{{B}}/brands/{{B1}}/knowledge-grants", "{B}:admin1", 403, NA,
           body={"node_id": "{a_niche}", "reason": "cross-client niche grant attempt"}),
    # client intelligence (private client level)
    ApiRow("client-intel/other-client", "GET", f"{CL}/{{A}}/client-intelligence", "{B}:admin1", 403, SD,
           owner="{A}:admin1", canary=True),
    ApiRow("client-intel/list-own", "GET", f"{CL}/{{B}}/client-intelligence", "{B}:admin1", 200),
    ApiRow("client-intel/review-other-id", "POST", f"{CL}/{{B}}/client-intelligence/{{a_ci}}/review", "{B}:admin2",
           404, NF, body={"decision": "reject", "note": "cross-client review attempt"}, oracle="a_ci"),
    ApiRow("client-intel/revoke-other-client", "POST", f"{CL}/{{A}}/client-intelligence/{{a_ci}}/revoke",
           "{B}:admin1", 403, SD, body={"reason": "cross-client revoke attempt"}),
    ApiRow("client-intel/revoke-other-id", "POST", f"{CL}/{{B}}/client-intelligence/{{a_ci}}/revoke", "{B}:admin1",
           404, NF, body={"reason": "cross-client revoke attempt"}, oracle="a_ci"),
    ApiRow("client-intel/add-foreign-niche", "POST", f"{CL}/{{B}}/client-intelligence", "{B}:admin1", 403, NA,
           body={"title": "foreign niche note", "content": "synthetic", "node_id": "{a_niche}", "synthetic": True}),
    ApiRow("shared-knowledge/other-client", "GET", f"{CL}/{{A}}/shared-knowledge", "{B}:admin1", 403, SD,
           owner="{A}:admin1"),
    ApiRow("shared-knowledge/list-own", "GET", f"{CL}/{{B}}/shared-knowledge", "{B}:admin1", 200),
    ApiRow("shared-knowledge/platform", "GET", f"{P}/knowledge/shared", "{B}:admin1", 403, PAR, owner="padmin1"),
    # promotions (client -> shared, with consent)
    ApiRow("promotions/other-client", "GET", f"{CL}/{{A}}/promotions", "{B}:admin1", 403, SD, owner="{A}:admin1",
           canary=True),
    ApiRow("promotions/consent-other-client", "POST", f"{CL}/{{A}}/promotions/{{a_promo}}/consent", "{B}:admin1",
           403, SD, body={"statement": "We consent to sharing this synthetic item."}),
    ApiRow("promotions/consent-other-id", "POST", f"{CL}/{{B}}/promotions/{{a_promo}}/consent", "{B}:admin1", 404, NF,
           body={"statement": "We consent to sharing this synthetic item."}, oracle="a_promo"),
    ApiRow("promotions/withdraw-other-id", "POST", f"{CL}/{{B}}/promotions/{{a_promo}}/withdraw", "{B}:admin1", 404,
           NF, oracle="a_promo"),
    ApiRow("promotions/propose-other-item", "POST", f"{CL}/{{B}}/promotions", "{B}:admin1", 404, NF,
           body={"client_item_id": "{a_ci}", "node_id": "{a_niche}"}, oracle="a_ci"),
    ApiRow("promotions/platform-queue", "GET", f"{P}/knowledge/promotions", "{B}:admin1", 403, PAR,
           owner="padmin1"),
    # per-execution knowledge references and "why this topic"
    ApiRow("why/other-execution-own-brand", "GET", f"{K}/executions/{{a_eid}}/why", "{B1}:editor", 404, NF,
           params={"brand_id": "{B1}"}, owner="{A1}:editor", owner_params={"brand_id": "{A1}"}, canary=True,
           oracle="a_eid"),
    ApiRow("why/other-brand", "GET", f"{K}/executions/{{a_eid}}/why", "{B1}:editor", 403, SD,
           params={"brand_id": "{A1}"}, owner="{A1}:editor"),
    ApiRow("why/other-client", "GET", f"{K}/executions/{{a_eid}}/why", "{B}:admin1", 403, SD,
           params={"brand_id": "{A1}", "tenant_id": "{A}"}, owner="{A1}:editor", owner_params={"brand_id": "{A1}"}),
    ApiRow("compose/other-client", "POST", f"{K}/compose", "{B}:admin1", 403, SD,
           body={"tenant_id": "{A}", "brand_id": "{A1}", "query": "position sizing", "k": 8}),
    # Learning Center proposals
    ApiRow("learning/list-other-client", "GET", f"{LEARN}/proposals", "{B1}:approver", 403, SD,
           params={"tenant_id": "{A}", "brand_id": "{A1}"}, owner="{A1}:approver", canary=True),
    ApiRow("learning/get-other-id", "GET", f"{LEARN}/proposals/{{a_pid}}", "{B1}:approver", 404, NF,
           params={"tenant_id": "{B}", "brand_id": "{B1}"}, owner="{A1}:approver",
           owner_params={"tenant_id": "{A}", "brand_id": "{A1}"}, canary=True, oracle="a_pid"),
    ApiRow("learning/evaluate-other-id", "POST", f"{LEARN}/proposals/{{a_pid}}/evaluate", "{B1}:editor", 404, NF,
           body={"scope_level": "brand", "tenant_id": "{B}", "brand_id": "{B1}"}, oracle="a_pid"),
    ApiRow("learning/approve-other-client", "POST", f"{LEARN}/proposals/{{a_pid}}/approve", "{B1}:approver", 403, SD,
           body={"scope_level": "brand", "tenant_id": "{A}", "brand_id": "{A1}"}),
    ApiRow("learning/reject-other-id", "POST", f"{LEARN}/proposals/{{a_pid}}/reject", "{B1}:approver", 404, NF,
           body={"scope_level": "brand", "tenant_id": "{B}", "brand_id": "{B1}", "reason": "cross-client"},
           oracle="a_pid"),
    # media storage objects (creative assets API, local store)
    ApiRow("media/asset", "GET", f"{CREATIVE}/assets/{{a_csha}}", "{B1}:editor", 404, NF, owner="{A1}:editor",
           canary=True, oracle="a_csha"),
    ApiRow("media/download", "GET", f"{CREATIVE}/assets/{{a_csha}}/download", "{B1}:editor", 404, NF,
           owner="{A1}:editor", oracle="a_csha"),
    ApiRow("media/preview", "GET", f"{CREATIVE}/assets/{{a_csha}}/preview", "{B1}:editor", 404, NF,
           owner="{A1}:editor", oracle="a_csha"),
    ApiRow("media/list-other-brand", "GET", f"{CREATIVE}/assets", "{B1}:editor", 403, SD,
           params={"brand_id": "{A1}"}, owner="{A1}:editor"),
    ApiRow("media/list-own", "GET", f"{CREATIVE}/assets", "{B1}:editor", 200),
    # research sources, items and collections (Intelligence Hub)
    ApiRow("research/source", "GET", f"{IH}/sources/{{a_msrc}}", "{B1}:editor", 404, NF, params={"brand_id": "{B1}"},
           owner="{A1}:editor", owner_params={"brand_id": "{A1}"}, canary=True, oracle="a_msrc"),
    ApiRow("research/sources-other-brand", "GET", f"{IH}/sources", "{B1}:editor", 403, SD,
           params={"brand_id": "{A1}"}, owner="{A1}:editor", canary=True),
    ApiRow("research/sources-own", "GET", f"{IH}/sources", "{B1}:editor", 200, params={"brand_id": "{B1}"}),
    ApiRow("research/item", "GET", f"{IH}/items/{{a_item}}", "{B1}:editor", 404, NF, params={"brand_id": "{B1}"},
           owner="{A1}:editor", owner_params={"brand_id": "{A1}"}, canary=True, oracle="a_item"),
    ApiRow("research/items-own", "GET", f"{IH}/items", "{B1}:editor", 200, params={"brand_id": "{B1}"}),
    ApiRow("research/collection", "GET", f"{IH}/collections/{{a_col}}", "{B1}:editor", 404, NF,
           params={"brand_id": "{B1}"}, owner="{A1}:editor", owner_params={"brand_id": "{A1}"}, oracle="a_col"),
    ApiRow("research/collections-own", "GET", f"{IH}/collections", "{B1}:editor", 200, params={"brand_id": "{B1}"}),
    ApiRow("research/competitor", "GET", f"{IH}/competitors/{{a_comp}}", "{B1}:editor", 404, NF,
           params={"brand_id": "{B1}"}, owner="{A1}:editor", owner_params={"brand_id": "{A1}"}, canary=True,
           oracle="a_comp"),
    ApiRow("research/competitors-other-brand", "GET", f"{IH}/competitors", "{B1}:editor", 403, SD,
           params={"brand_id": "{A1}"}, owner="{A1}:editor"),
    ApiRow("research/collect", "POST", f"{IH}/sources/{{a_fsrc}}/collect", "{B1}:editor", 404, NF,
           params={"brand_id": "{B1}"}, body={"mode": "incremental"}, oracle="a_fsrc"),
    ApiRow("research/schedule", "GET", f"{IH}/sources/{{a_fsrc}}/schedule", "{B1}:editor", 404, NF,
           params={"brand_id": "{B1}"}, owner="{A1}:editor", owner_params={"brand_id": "{A1}"}, oracle="a_fsrc"),
    ApiRow("research/brief-review", "POST", f"{IH}/briefs/{{a_brief}}/review", "{B1}:editor", 404, NF,
           params={"brand_id": "{B1}"}, body={"decision": "rejected", "note": "cross-client review attempt"},
           oracle="a_brief"),
    ApiRow("research/briefs-other-brand", "GET", f"{IH}/briefs", "{B1}:editor", 403, SD, params={"brand_id": "{A1}"},
           owner="{A1}:editor"),
    ApiRow("research/opportunities-other-brand", "GET", f"{IH}/opportunities", "{B1}:editor", 403, SD,
           params={"brand_id": "{A1}"}, owner="{A1}:editor"),
    # taxonomy-aware knowledge sources, runs and their schedules
    ApiRow("knowledge-sources/other-client", "GET", f"{CL}/{{A}}/knowledge-sources", "{B}:admin1", 403, SD,
           owner="{A}:admin1", canary=True),
    ApiRow("knowledge-sources/other-id", "GET", f"{CL}/{{B}}/knowledge-sources/{{a_ks}}", "{B}:admin1", 404, NF,
           owner="{A}:admin1", owner_path=f"{CL}/{{A}}/knowledge-sources/{{a_ks}}", canary=True, oracle="a_ks"),
    ApiRow("knowledge-sources/runs", "GET", f"{CL}/{{B}}/knowledge-sources/{{a_ks}}/runs", "{B}:admin1", 404, NF,
           owner="{A}:admin1", owner_path=f"{CL}/{{A}}/knowledge-sources/{{a_ks}}/runs", oracle="a_ks"),
    ApiRow("knowledge-sources/schedule", "GET", f"{CL}/{{B}}/knowledge-sources/{{a_ks}}/schedule", "{B}:admin1", 404,
           NF, owner="{A}:admin1", owner_path=f"{CL}/{{A}}/knowledge-sources/{{a_ks}}/schedule", oracle="a_ks"),
    ApiRow("knowledge-sources/collect-other-id", "POST", f"{CL}/{{B}}/knowledge-sources/{{a_ks}}/collect",
           "{B}:admin1", 404, NF, body={"mode": "backfill"}, oracle="a_ks"),
    ApiRow("knowledge-sources/collect-other-client", "POST", f"{CL}/{{A}}/knowledge-sources/{{a_ks}}/collect",
           "{B}:admin1", 403, SD, body={"mode": "backfill"}),
    ApiRow("knowledge-sources/status-other-id", "POST", f"{CL}/{{B}}/knowledge-sources/{{a_ks}}/status",
           "{B}:admin1", 404, NF, body={"status": "paused"}, oracle="a_ks"),
    ApiRow("knowledge-sources/create-foreign-niche", "POST", f"{CL}/{{B}}/knowledge-sources", "{B}:admin1", 403, NA,
           body={"node_id": "{a_niche}", "name": "foreign niche source", "permission_basis": "client_supplied"}),
    ApiRow("knowledge-sources/list-own", "GET", f"{CL}/{{B}}/knowledge-sources", "{B}:admin1", 200),
    # automations, schedules, fires and runs
    ApiRow("automations/get", "GET", f"{AUTO}/{{a_aid}}", "{B}:admin1", 404, NF, owner="{A}:admin1", canary=True,
           oracle="a_aid"),
    ApiRow("automations/list-other-client", "GET", AUTO, "{B}:admin1", 403, SD, params={"tenant_id": "{A}"},
           owner="padmin1", canary=True),
    ApiRow("automations/list-own", "GET", AUTO, "{B}:admin1", 200),
    ApiRow("automations/schedule", "GET", f"{AUTO}/schedules/{{a_sid}}", "{B}:admin1", 404, SNF,
           owner="{A}:admin1", oracle="a_sid"),
    ApiRow("automations/fires", "GET", f"{AUTO}/schedules/{{a_sid}}/fires", "{B}:admin1", 404, SNF,
           owner="{A}:admin1", oracle="a_sid"),
    ApiRow("automations/run", "GET", f"{AUTO}/runs/{{a_arun}}", "{B}:admin1", 404, ("RUN_NOT_FOUND",),
           owner="{A}:admin1", oracle="a_arun"),
    ApiRow("automations/schedule-status", "POST", f"{AUTO}/schedules/{{a_sid}}/status", "{B1}:editor", 404, NF,
           body={"status": "paused", "expected_version": "{a_sver}"}, oracle="a_sid"),
    ApiRow("automations/trigger", "POST", f"{AUTO}/schedules/{{a_sid}}/trigger", "{B1}:editor", 404, SNF,
           idem=True, oracle="a_sid"),
    ApiRow("automations/status", "POST", f"{AUTO}/{{a_aid}}/status", "{B1}:editor", 404, NF,
           body={"status": "paused", "expected_version": "{a_aver}"}, oracle="a_aid"),
)


def _send(c, method: str, path: str, who: str, params: dict, body: dict | None, idem: bool):
    hd = h(who, idem=idem)
    if body is None and method == "POST":
        return c.post(path, headers=hd, params=params)
    return c.request(method, path, headers=hd, params=params, json=body)


def _random_like(v: Any) -> Any:
    """An id of the same shape that names nothing (content ids, sha-256 hashes, uuids)."""
    s = str(v)
    if s[:3] in ("pr-", "ar-"):
        return s[:3] + str(uuid.uuid4())
    if re.fullmatch(r"[0-9a-f]{64}", s):
        return secrets.token_hex(32)
    uuid.UUID(s)  # every other probed id is a uuid
    return str(uuid.uuid4())


@pytest.mark.parametrize("row", API_ROWS, ids=[r.id for r in API_ROWS])
def test_api_matrix(c, world, row: ApiRow):
    F = world["F"]
    path, who, params = _fmt(row.path, F), _fmt(row.who, F), _fmt(row.params, F)
    body = _fmt(row.body, F) if row.body is not None else None
    r = _send(c, row.method, path, who, params, body, row.idem)
    sent = path + json.dumps(params) + json.dumps(body)
    if row.status == 200:  # a listing of the caller's own scope
        assert r.status_code == 200, (row.id, r.status_code, r.text[:400])
    else:
        assert r.status_code == row.status, (row.id, r.status_code, r.text[:400])
        assert r.json().get("error_code") in row.codes, (row.id, r.text[:400])
    _no_leak(world, sent, r.text, row.id)
    if row.oracle:  # another client's id and an id that names nothing get the very same answer
        G = {**F, row.oracle: _random_like(F[row.oracle])}
        g_body = _fmt(row.body, G) if row.body is not None else None
        g = _send(c, row.method, _fmt(row.path, G), who, _fmt(row.params, G), g_body, row.idem)
        assert (g.status_code, g.json().get("error_code")) == (r.status_code, r.json().get("error_code")), \
            (row.id, "existence oracle", g.status_code, g.text[:300], r.status_code, r.text[:300])
    if row.owner:
        own = _send(c, row.method, _fmt(row.owner_path or row.path, F), _fmt(row.owner, F),
                    _fmt(row.owner_params if row.owner_params is not None else row.params, F), body, False)
        assert own.status_code == 200, (row.id, "owner control", own.status_code, own.text[:400])
        if row.canary:
            assert MARK[A] in own.text, (row.id, "the owner's answer should carry the canary", own.text[:400])


def test_api_portal_and_listings_stay_in_the_callers_client(c, world):
    me = _ok(c.get("/sandbox/v1/portal/me", headers=h(f"{B}:admin1")))
    assert (me["portal"], me["tenant_id"], me["client_role"]) == ("client", B, "client_admin")
    assert _ok(c.get(f"{CONTENT}/overview", headers=h(f"{B}:admin1")))["clients"] == []
    mine = {i["content_id"] for i in _ok(c.get(f"{CONTENT}/items", headers=h(f"{B}:admin1"),
                                               params={"limit": 100}))["items"]}
    assert world[B]["cid"] in mine and world[A]["cid"] not in mine
    for t in (A, B):  # the Super Admin dashboard sees every client (it names the client it filters on)
        sa = _ok(c.get(f"{CONTENT}/items", headers=h("padmin1"), params={"limit": 100, "tenant_id": t}))["items"]
        assert world[t]["cid"] in {i["content_id"] for i in sa} and {i["tenant_id"] for i in sa} == {t}
    ov = _ok(c.get(f"{CONTENT}/overview", headers=h("padmin1")))
    assert {A, B} <= {x["tenant_id"] for x in ov["clients"]}


def test_api_refusals_changed_nothing_of_the_owner(c, world):
    """Every mutation row above was refused without a side effect on the owner's records."""
    a, adm, ed = world[A], h(f"{A}:admin1"), h(f"{A}-one:editor")
    tax = _ok(c.get(f"{CL}/{A}/taxonomy", headers=adm))
    assert {x["authorization_id"] for x in tax["authorizations"]} == {a["auth"]}
    niches = _ok(c.get(f"{CL}/{A}/brands/{A}-one/niches", headers=adm))
    assert [(s["node_id"], s["is_primary"]) for s in niches["selections"]] == [(a["niche"], True)]
    grants = _ok(c.get(f"{CL}/{A}/brands/{A}-one/knowledge-grants", headers=adm))
    assert [(g["grant_id"], g["status"]) for g in grants["grants"]] == [(a["grant"], "active")]
    item = next(i for i in _ok(c.get(f"{CL}/{A}/client-intelligence", headers=adm))["items"] if i["item_id"] == a["ci"])
    assert (item["status"], item["review_state"]) == ("active", "approved")
    promo = next(p for p in _ok(c.get(f"{CL}/{A}/promotions", headers=adm))["promotions"]
                 if p["promotion_id"] == a["promo"])
    assert promo["status"] == "proposed"
    prop = _ok(c.get(f"{LEARN}/proposals/{a['pid']}", headers=ed, params={"tenant_id": A, "brand_id": f"{A}-one"}))
    assert prop["status"] == "PROPOSED"
    ks = _ok(c.get(f"{CL}/{A}/knowledge-sources/{a['ks']}", headers=adm))
    assert ks["status"] == "active"
    sch = _ok(c.get(f"{AUTO}/schedules/{a['sid']}", headers=adm))["schedule"]
    assert (sch["status"], sch["version"]) == ("active", a["sver"]), sch
    auto = _ok(c.get(f"{AUTO}/{a['aid']}", headers=adm))
    assert (auto["status"], auto["version"]) == ("active", a["aver"]), auto
    d = _ok(c.get(f"{CONTENT}/items/{a['cid']}", headers=adm))
    assert d["status"] == a["status"] and len(d["versions"]) == 1, (d["status"], len(d["versions"]))
    brief = next(b for b in _ok(c.get(f"{IH}/briefs", headers=ed, params={"brand_id": f"{A}-one"}))
                 if b["brief_id"] == a["brief"])
    assert brief["status"] == "generated"


# ---- which services stand behind the platform is not told to a client (Mission 45) -----------------------------------
# Where a client's own answer may hold such a name, and why. The key is the route; the second part is where in the answer.
_SENT_BACK = "the key of a choice: the page words it itself and sends it back as it is"
SERVICE_NAMED: dict[str, tuple[str, str]] = {
    "/sandbox/v1/automations/catalog": (r"\.providers\[\]|\.nodes\[\]\.config_schema\.properties\.(engine|provider)\.enum\[\]", _SENT_BACK),
    "/sandbox/v1/owner-toggles": (r"\.scopes\[\]\.scope\.scope_key", _SENT_BACK),
    "/sandbox/v1/studio/preferences": (r"\.settings\[\]\.(value|inherited)", _SENT_BACK)}
SERVICE_ROWS = (("openai", "image"), ("elevenlabs", "speech"), ("heygen", "video"))


def _named_in(v: Any, at: str = "") -> list[tuple[str, str]]:
    """(place, value) of everything in an answer that names a service. A place says the keys; positions in a list do not matter."""
    if isinstance(v, dict):
        return [y for k, x in v.items() for y in ([(f"{at}.{k}", k)] if NAMES.search(str(k)) else []) + _named_in(x, f"{at}.{k}")]
    if isinstance(v, list):
        return [y for x in v for y in _named_in(x, f"{at}[]")]
    return [(at, v[:160])] if isinstance(v, str) and NAMES.search(v) else []


@pytest.fixture
def signed_in(c, world, admin_engine):
    """Client A's people as signed-in people, with work of the real services on record: orders, a clip and a picture."""
    svc, b1, made = c.app.state.sandbox, f"{A}-one", []
    with admin_engine.begin() as conn:
        for p, op in SERVICE_ROWS:
            made.append(uuid.uuid4())
            conn.execute(text("INSERT INTO provider_requests (request_id, tenant_id, brand_id, provider_id, operation, model_id, idempotency_key, correlation_id, state,"
                              " charge_status, attempts, synthetic) VALUES (:r, :t, :b, :p, :o, :m, :k, :c, 'SUCCEEDED', 'NONE', 1, false)"),
                         {"r": made[-1], "t": A, "b": b1, "p": p, "o": op, "m": f"{p}-model", "k": f"names-{p}", "c": f"prod-{world[A]['run'][:8]}"})
        clip = uuid.uuid4()
        conn.execute(text("INSERT INTO video_jobs (job_id, tenant_id, brand_id, provider_id, idempotency_key, attempt, state, task_id, correlation_id, spec_sha256,"
                          " script_sha256, script_chars, avatar_id, voice_id, settings, bound_seconds, synthetic, created_by, failure_code, hold_reason) VALUES"
                          " (:j, :t, :b, 'heygen', 'names-clip-1', 1, 'FAILED', 'clip', 'names', :h, :h, 9, 'look', 'voice', '{}', 5, false, 'names',"
                          " 'PROVIDER_FAILED', 'HeyGen refused the clip')"), {"j": clip, "t": A, "b": b1, "h": "a" * 64})
    sha = content_asset(admin_engine, mime="image/png", brand=b1, tenant=A)
    mp = pytest.MonkeyPatch()
    known = svc.authn.authenticate
    mp.setattr(svc.authn, "authenticate", lambda a: replace(known(a), session_id="names"))
    yield {"clip": str(clip), "sha": sha}
    mp.undo()
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("DELETE FROM provider_requests WHERE request_id = ANY(:r)"), {"r": made})
        conn.execute(text("DELETE FROM video_jobs WHERE job_id = :j"), {"j": clip})
        for t in ("media_rights_decisions", "media_asset_scopes", "media_assets"):
            conn.execute(text(f"DELETE FROM {t} WHERE asset_id IN (SELECT asset_id FROM media_assets WHERE sha256 = :s)"), {"s": sha})


def test_a_clients_answers_and_downloads_name_no_service_behind_them(c, world, signed_in):
    """Every reading route and every download, asked by the client's administrator and an editor who are signed in."""
    a, b1 = world[A], f"{A}-one"
    ids = {"tenant_id": [A], "brand_id": [b1], "account_id": [a["account"]], "content_id": [a["cid"]], "job_id": [signed_in["clip"]], "run_id": [a["run"], a["arun"], a["krun"]],
           "sha": [signed_in["sha"], a["sha"], a["csha"]], "execution_id": [a["eid"]], "source_id": [a["ks"], a["fsrc"], a["msrc"]], "automation_id": [a["aid"]], "version": [a["aver"]],
           "schedule_id": [a["sid"]], "property_id": [f"{b1}-main"], "actor_id": [f"{b1}-editor"], "item_id": [a["item"], a["cid"]], "competitor_id": [a["comp"]], "platform": ["youtube", "whatsapp"],
           "brief_id": [a["brief"]], "collection_id": [a["col"]], "proposal_id": [a["pid"]], "kind": ["production", "automation"], "provider_id": [p for p, _ in SERVICE_ROWS], "node_id": [a["niche"]]}
    answered, wrong = set(), {}

    def asked(send: Any) -> Any:
        """An answer, not "too many requests": the walk waits as long as it is told to."""
        for _ in range(20):
            r = send()
            if r.status_code != 429:
                return r
            time.sleep(min(float(r.headers.get("retry-after", "1")), 30))
        raise AssertionError("too many requests")

    def look(route: str, r: Any) -> None:
        kind = r.headers.get("content-type", "")
        if r.status_code == 200:
            answered.add(route)
        if "json" in kind:
            found = _named_in(r.json())
        elif "zip" in kind:
            z = zipfile.ZipFile(io.BytesIO(r.content))
            found = [(n, hit[0].decode()) for n in z.namelist() if not n.startswith("files/") and (hit := re.search(rb"(?i).{0,60}(heygen|elevenlabs|openai|cloudinary|hyperframes).{0,60}", z.read(n)))]
        else:
            found = [("text", x[:160]) for x in (r.text.splitlines() if kind.startswith("text/") else []) if NAMES.search(x)]
        where, _why = SERVICE_NAMED.get(route, ("$^", ""))
        for at, value in found:
            if not re.fullmatch(where, at):
                wrong.setdefault((route, at), (r.status_code, value))

    for route, ops in sorted(c.app.openapi()["paths"].items()):
        if "get" not in ops or not route.startswith("/sandbox/v1/") or route.endswith(("/stream", "/live")):
            continue
        names = re.findall(r"\{(\w+)\}", route)
        for values in itertools.product(*(ids.get(n, []) for n in names)):
            for who in (f"{A}:admin1", f"{b1}:editor"):
                q = {"brand_id": b1, "what": "properties", "month": date.today().strftime("%Y-%m")}
                url = route.format(**dict(zip(names, values, strict=True)))
                look(route, asked(lambda url=url, who=who, q=q: c.get(url, headers=h(who), params=q)))
    for what in ("content", "figures"):
        look("export", asked(lambda what=what: c.get(f"{CL}/{A}/export", headers=h(f"{A}:admin1"), params={"what": what, "month": date.today().strftime("%Y-%m")})))
    taken = asked(lambda: c.post("/sandbox/v1/my-data/export", headers=h(f"{A}:admin1", idem=True), json={"with_files": False}))
    look("/sandbox/v1/my-data/export", taken)
    said = "\n".join(f"{k[0]} | {k[1]} | {v}" for k, v in sorted(wrong.items()))
    assert not wrong, f"{len(answered)} routes answered; taking the data along: {taken.status_code} {taken.text[:200] if taken.status_code != 200 else str()}\n{said}"
    assert taken.status_code == 200, taken.text[:300]
    assert {"/sandbox/v1/content/items/{content_id}", "/sandbox/v1/creative/video/presenter/jobs/{job_id}", "/sandbox/v1/creative/assets/{sha}/lifecycle", "/sandbox/v1/media/library/assets/{sha}",
            "/sandbox/v1/clients/{tenant_id}/export", "export", "/sandbox/v1/my-data/export"} <= answered, sorted(answered)


# ---- database layer (application role, FORCE RLS) --------------------------------------------------------------------
@dataclass(frozen=True)
class DbRow:
    table: str
    owner: tuple[str, str | None]  # the scope in which the owner's rows are visible (control count > 0)
    hidden: tuple[tuple[str, str | None], ...]  # scopes that must see none of the owner's rows


OTHER = (("B", None), ("B", "B1"))
BRAND_HIDDEN = (*OTHER, ("A", "A2"), ("A", None))
DB_ROWS: tuple[DbRow, ...] = (
    DbRow("client_taxonomy_authorizations", ("A", None), OTHER),
    DbRow("brand_niche_selections", ("A", "A1"), BRAND_HIDDEN),
    DbRow("brand_knowledge_grants", ("A", None), (*OTHER, ("A", "A2"))),
    DbRow("client_intelligence_items", ("A", None), (*OTHER, ("A", "A2"))),
    DbRow("knowledge_promotions", ("A", None), OTHER),
    DbRow("knowledge_sources", ("A", None), OTHER),
    DbRow("knowledge_collection_runs", ("A", None), OTHER),
    DbRow("knowledge_references", ("A", "A1"), BRAND_HIDDEN),
    DbRow("learning_proposals", ("A", "A1"), BRAND_HIDDEN),
    DbRow("content_revisions", ("A", "A1"), BRAND_HIDDEN),
    DbRow("brain_executions", ("A", None), OTHER),
    DbRow("competitors", ("A", "A1"), BRAND_HIDDEN),
    DbRow("research_sources", ("A", "A1"), BRAND_HIDDEN),
    DbRow("research_collections", ("A", "A1"), BRAND_HIDDEN),
    DbRow("research_items", ("A", "A1"), BRAND_HIDDEN),
    DbRow("research_raw_evidence", ("A", "A1"), BRAND_HIDDEN),
    DbRow("intelligence_briefs", ("A", "A1"), BRAND_HIDDEN),
    DbRow("automations", ("A", None), OTHER),
    DbRow("automation_versions", ("A", None), OTHER),
    DbRow("automation_schedules", ("A", None), OTHER),
    DbRow("automation_schedule_fires", ("A", None), OTHER),
    DbRow("automation_runs", ("A", None), OTHER),
)


def _scope(s: tuple[str, str | None]) -> tuple[str, str | None]:
    t = {"A": A, "B": B}[s[0]]
    return t, (None if s[1] is None else f"{t}-{'one' if s[1].endswith('1') else 'two'}")


def _count(db, scope: tuple[str, str | None], table: str) -> int:
    t, b = _scope(scope)
    with db.scoped(t, b) as conn:
        return conn.execute(text(f"SELECT count(*) FROM {table} WHERE tenant_id = :a"), {"a": A}).scalar_one()


@pytest.mark.parametrize("row", DB_ROWS, ids=[r.table for r in DB_ROWS])
def test_db_matrix(world, db, admin_engine, row: DbRow):
    with admin_engine.connect() as conn:
        flags = conn.execute(text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname=:t"
                                  " AND relkind='r'"), {"t": row.table}).one()
    assert tuple(flags) == (True, True), (row.table, "ENABLE + FORCE RLS expected", tuple(flags))
    assert _count(db, row.owner, row.table) > 0, (row.table, "owner control: the owner's rows exist and are visible")
    for s in row.hidden:
        assert _count(db, s, row.table) == 0, (row.table, s, "another scope sees the owner's rows")


def test_db_another_client_cannot_write_into_the_owners_references(world, db):
    """Client B's session cannot record a reference on client A's execution. Observed: the brand-ownership trigger
    (``m41ld_brand_of_tenant``, SQLSTATE 23503) refuses first -- under B's claims A's brand is invisible -- ahead of
    the RLS WITH CHECK (42501); either is a database refusal, never an unrelated constraint. Lane D covers the
    append-only grants and the cross-brand write inside one client (``test_m41ld_brain_refs``)."""
    from sqlalchemy.exc import DBAPIError

    for tenant, brand in ((B, f"{B}-one"), (B, None)):
        with pytest.raises(DBAPIError) as e:
            with db.scoped(tenant, brand) as conn:
                conn.execute(text(
                    "INSERT INTO knowledge_references (tenant_id, brand_id, execution_id, step_id, usage, purpose,"
                    " level, item_ref, item_id, claim_support, synthetic, composer_version) VALUES (:a, :ab, :e,"
                    " 'iso-probe', 'context', 'planning_context', 'client', 'kn:client:iso-probe', 'iso-probe', false,"
                    " true, 'iso-probe')"), {"a": A, "ab": f"{A}-one", "e": uuid.UUID(world[A]["eid"])})
        code, msg = e.value.orig.sqlstate, str(e.value.orig)
        assert (code == "23503" and "is not a brand of tenant" in msg) or \
            (code == "42501" and "row-level security" in msg), (tenant, brand, code, msg)
    with db.scoped(A, f"{A}-one") as conn:  # nothing was written for the owner
        assert conn.execute(text("SELECT count(*) FROM knowledge_references WHERE step_id = 'iso-probe'")
                            ).scalar_one() == 0


# ---- workflow layer --------------------------------------------------------------------------------------------------
def test_workflow_a_fire_addressed_to_another_client_never_runs_the_owners_work(world, db, settings, admin_engine):
    a = world[A]
    store = AutomationStore(db, settings)

    def n(sql: str, **kw) -> int:
        with admin_engine.connect() as conn:
            return conn.execute(text(sql), kw).scalar_one()

    runs = n("SELECT count(*) FROM automation_runs WHERE tenant_id = ANY(:t)", t=[A, B])
    out = store.fire(B, a["sid"], _slot(), source="temporal", workflow_id="iso-cross")
    assert (out["outcome"], out["reason"], out["run_id"]) == ("refused", "SCHEDULE_NOT_FOUND", None), out
    assert n("SELECT count(*) FROM automation_runs WHERE tenant_id = ANY(:t)", t=[A, B]) == runs
    # the Temporal Schedule ids are tenant-bound: A's id never parses as one of B's schedules
    assert TS.parse_temporal_schedule_id(TS.temporal_schedule_id(A, a["sid"]), B) is None
    assert TS.parse_temporal_schedule_id(TS.temporal_schedule_id(A, a["sid"]), A) == a["sid"]
    assert R.parse_temporal_schedule_id(R.temporal_schedule_id(A, a["fsrc"]), B) is None
    # research fire: B's tenant with A's source (under B's brand, and naming A's brand) collects nothing
    cols = n("SELECT count(*) FROM research_collections WHERE tenant_id = ANY(:t)", t=[A, B])
    racts = R.ResearchSchedulerActivities(lambda: db)
    for brand in (f"{B}-one", f"{A}-one"):
        res = racts.fire(R.ResearchFireRequest(tenant_id=B, brand_id=brand, source_id=a["fsrc"],
                                               slot="2026-12-24T09:00:00Z", workflow_id="iso-cross-research"))
        assert (res.outcome, res.reason) == ("refused", "NOT_FOUND"), (brand, res)
    assert n("SELECT count(*) FROM research_collections WHERE tenant_id = ANY(:t)", t=[A, B]) == cols
    # knowledge fire: B's tenant with A's source collects nothing
    kruns = n("SELECT count(*) FROM knowledge_collection_runs WHERE tenant_id = ANY(:t)", t=[A, B])
    kacts = KS.KnowledgeSchedulerActivities(lambda: db)
    res = kacts.fire(KS.KnowledgeFireRequest(tenant_id=B, level="client", source_id=a["ks"],
                                             slot="2026-12-24T09:00:00Z", workflow_id="iso-cross-knowledge"))
    assert (res.outcome, res.reason, res.run_id) == ("refused", "NOT_FOUND", None), res
    assert n("SELECT count(*) FROM knowledge_collection_runs WHERE tenant_id = ANY(:t)", t=[A, B]) == kruns
    # control: the owner's own fires do run its own work
    own = racts.fire(R.ResearchFireRequest(tenant_id=A, brand_id=f"{A}-one", source_id=a["fsrc"],
                                           slot="2026-12-24T09:00:00Z", workflow_id="iso-own-research"))
    assert own.outcome == "collected", own
    with admin_engine.connect() as conn:
        got = conn.execute(text("SELECT tenant_id, brand_id, trigger FROM research_collections"
                                " WHERE collection_id = :c"), {"c": uuid.UUID(own.collection_id)}).one()
    assert tuple(got) == (A, f"{A}-one", "schedule")


# ---- media delivery --------------------------------------------------------------------------------------------------
@pytest.fixture
def spy(monkeypatch):
    calls: list[tuple[str, str, str, str]] = []
    head, get = LocalAssetStore.head, LocalAssetStore.get

    def spy_head(self, tenant_id, brand_id, sha):
        calls.append(("head", tenant_id, brand_id, sha))
        return head(self, tenant_id, brand_id, sha)

    def spy_get(self, tenant_id, brand_id, sha):
        calls.append(("get", tenant_id, brand_id, sha))
        return get(self, tenant_id, brand_id, sha)

    monkeypatch.setattr(LocalAssetStore, "head", spy_head)
    monkeypatch.setattr(LocalAssetStore, "get", spy_get)
    return calls


def test_media_local_another_clients_hash_is_refused_before_any_store_read(c, world, spy):
    a, b = world[A], world[B]
    for who, cid in ((f"{B}:viewer", a["cid"]), (f"{B}-one:editor", a["cid"]), (f"{B}-one:editor", b["cid"])):
        for kind in ("preview", "download"):
            r = c.get(f"{CONTENT}/items/{cid}/media/{a['sha']}/{kind}", headers=h(who))
            assert r.status_code == 404 and r.json()["error_code"] == "NOT_FOUND", (who, cid, kind, r.text)
            assert MARK[A] not in r.text
    assert spy == [], spy  # the Content Command Center refuses by item ownership before any store call
    for suffix in ("", "/download", "/preview"):
        r = c.get(f"{CREATIVE}/assets/{a['csha']}{suffix}", headers=h(f"{B}-one:editor"))
        assert r.status_code == 404, (suffix, r.text)
    # the creative-asset reads are namespaced by the caller's own tenant and brand: A's objects are never touched
    assert spy and all(x[1] == B and x[2] == f"{B}-one" for x in spy), spy
    # controls: the owner's reads go to the owner's namespace only and serve hash-verified bytes
    spy.clear()
    r = c.get(f"{CONTENT}/items/{a['cid']}/media/{a['sha']}/preview", headers=h(f"{A}:viewer"))
    assert r.status_code == 200 and hashlib.sha256(r.content).hexdigest() == a["sha"]
    assert r.headers["cache-control"] == "private, no-store" and r.headers["x-content-sha256"] == a["sha"]
    r = c.get(f"{CREATIVE}/assets/{a['csha']}/download", headers=h(f"{A}-one:editor"))
    assert r.status_code == 200 and hashlib.sha256(r.content).hexdigest() == a["csha"]
    assert spy and all(x[1] == A and x[2] == f"{A}-one" for x in spy), spy


@pytest.fixture
def cloudinary(db, settings, world, monkeypatch, tmp_path):
    """The Cloudinary store through the signature-verifying fake transport (never the network; placeholder
    credentials), activated for client A only by the human activation records; revoked when the test ends."""
    s, fake = store_settings(allowed_tenants=[A, B]), FakeCloudinary(now=time.time)
    cfg = tmp_path / "cloudinary_store.json"
    cfg.write_text(json.dumps(s.model_dump(mode="json", by_alias=True)), encoding="utf-8")
    monkeypatch.setattr(cs, "_shared_transport", fake.transport)
    root = tmp_path / "store"
    for k, v in {"BN_MEDIA_STORE_BACKEND": "cloudinary", STORE_ENV: str(root), cs.CONFIG_ENV: str(cfg),
                 **ENV}.items():
        monkeypatch.setenv(k, v)
    activate(db, settings, s, go=2, tenant=A)
    try:
        yield {"fake": fake, "root": root}
    finally:
        act.revoke(db, settings, _people(A)[0], provider_id=cs.PROVIDER_ID, what="ALL", reason="m41 lf teardown")


def _keep_managed(c, db, sha: str, editor: dict, root) -> None:
    """Mission 43 (D5): an upload stays on local storage. A person keeps it as a reusable asset (cleared rights): that is
    one upload to the managed store. The local copy is then removed, so that reads must come from the managed store."""
    approver = principal(actor=f"m43-approver-{A}", roles=("sandbox_approver",), tenant=A, brand=f"{A}-one", prop=None,
                         human=True)
    rights_records.decide(db, approver, f"{A}-one", sha, decision="CLEARED", uses=["youtube"],
                          evidence_ref="licence:m43-matrix", licensor="Test", expires_at=None, reason="own artwork")
    r = c.post(f"/sandbox/v1/media/library/assets/{sha}/reusable", headers=editor, json={})
    assert r.status_code == 200 and r.json()["tier"] == "MANAGED", r.text
    (root / A / f"{A}-one" / "objects" / sha[:2] / sha).unlink()


def test_media_cloudinary_another_clients_hash_is_refused_before_any_provider_request(c, world, db, admin_engine,
                                                                                       cloudinary):
    fake, root = cloudinary["fake"], cloudinary["root"]
    a, b = world[A], world[B]
    ea, eb = h(f"{A}-one:editor"), h(f"{B}-one:editor")
    data = png(f"{MARK[A]} cloud", 4, 4)
    up = c.post(f"{CREATIVE}/assets", headers=ea, content=data, params={"label": f"{MARK[A]} cloudinary upload"})
    sha = _ok(up, 201)["sha256"]
    assert fake.calls == [], fake.calls  # a plain upload is a working file: it stays on local storage
    _keep_managed(c, db, sha, ea, root)
    assert any(x[0] == "POST" for x in fake.calls), fake.calls  # the upload went to the fake, nowhere else
    lc = _ok(c.get(f"{CREATIVE}/assets/{sha}/lifecycle", headers=ea))  # registered: PostgreSQL is authoritative
    so = lc["asset"]["storage_object"]
    assert so["provider"] == "media storage" and so["public_id"] == f"bn/test/{A}/{A}-one/{sha}"
    n = len(fake.calls)
    for suffix in ("", "/download", "/preview", "/lifecycle"):
        r = c.get(f"{CREATIVE}/assets/{sha}{suffix}", headers=eb)
        assert r.status_code == 404, (suffix, r.text)
        assert MARK[A] not in r.text and so["public_id"] not in r.text
    for who, cid in ((f"{B}-one:editor", a["cid"]), (f"{B}-one:editor", b["cid"])):
        r = c.get(f"{CONTENT}/items/{cid}/media/{a['sha']}/download", headers=h(who))
        assert r.status_code == 404 and r.json()["error_code"] == "NOT_FOUND", (cid, r.text)
    assert len(fake.calls) == n, fake.calls[n:]  # refused by database ownership before any Cloudinary request
    # control: the owner's download (cache dropped) is one authorized provider read of the owner's object
    shutil.rmtree(root / "_cloudinary" / A / f"{A}-one" / "cache", ignore_errors=True)
    dl = c.get(f"{CREATIVE}/assets/{sha}/download", headers=ea)
    assert dl.status_code == 200 and dl.content == data and dl.headers["x-content-sha256"] == sha
    assert fake.calls[n:] == [("GET", "image/download")], fake.calls[n:]
    # the database holds the identity (never a delivery URL), visible to the owner's brand only
    with db.scoped(A, f"{A}-one") as conn:
        rows = [dict(r) for r in conn.execute(text("SELECT * FROM media_storage_objects WHERE sha256 = :s"),
                                              {"s": sha}).mappings()]
    assert len(rows) == 1 and rows[0]["public_id"] == f"bn/test/{A}/{A}-one/{sha}", rows
    assert rows[0]["provider"] == "cloudinary"  # the record keeps the service; a client reads what it does (Mission 45)
    blob = json.dumps(rows, default=str)
    for leak in ("http://", "https://", "signature", "expires_at", "api_key", SECRET, KEY, CLOUD):
        assert leak not in blob, leak
    for t, br in ((B, f"{B}-one"), (B, None), (A, f"{A}-two")):
        with db.scoped(t, br) as conn:
            for table in ("media_storage_objects", "media_assets"):
                got = conn.execute(text(f"SELECT count(*) FROM {table} WHERE sha256 = :s"), {"s": sha}).scalar_one()
                assert got == 0, (table, t, br)
    with db.scoped(A, f"{A}-one") as conn:
        assert conn.execute(text("SELECT count(*) FROM media_assets WHERE sha256 = :s"), {"s": sha}).scalar_one() == 1


# ---- Mission 41 Lane G (finding 13): the Content Command Center reads Cloudinary under the live activation records ---
@pytest.fixture
def cloudinary_unactivated(db, settings, world, monkeypatch, tmp_path):
    """The Cloudinary store through the signature-verifying fake transport (placeholder credentials, never the
    network), with NO activation record: the test activates client A itself and every activation is revoked at the
    end."""
    s, fake = store_settings(allowed_tenants=[A, B]), FakeCloudinary(now=time.time)
    cfg = tmp_path / "cloudinary_store.json"
    cfg.write_text(json.dumps(s.model_dump(mode="json", by_alias=True)), encoding="utf-8")
    root = tmp_path / "store"
    box = {"fake": fake, "root": root, "settings": s, "activated": False}

    def configure() -> None:
        monkeypatch.setattr(cs, "_shared_transport", fake.transport)
        for k, v in {"BN_MEDIA_STORE_BACKEND": "cloudinary", STORE_ENV: str(root), cs.CONFIG_ENV: str(cfg),
                     **ENV}.items():
            monkeypatch.setenv(k, v)

    box["configure"] = configure
    try:
        yield box
    finally:
        if box["activated"]:
            act.revoke(db, settings, _people(A)[0], provider_id=cs.PROVIDER_ID, what="ALL", reason="m41 lg teardown")


def test_media_cloudinary_owner_preview_is_governed_by_the_live_activation_records(c, world, db, settings,
                                                                                  cloudinary_unactivated):
    """Finding 13: the Content Command Center's preview/download built its Cloudinary store without the database,
    so it was governed by a grant file, not by the activation records the creative-asset routes use. Now both
    surfaces answer the same records: refused without them (503 CLOUDINARY_NOT_AUTHORIZED, no provider request),
    the owner's preview through Cloudinary works with them (one signed download, hash-verified), another client is
    refused by ownership before any provider request, and no delivery URL, signature or expiry is persisted."""
    box = cloudinary_unactivated
    fake, root = box["fake"], box["root"]
    a, b = world[A], world[B]
    owner, ea = h(f"{A}:viewer"), h(f"{A}-one:editor")
    preview = f"{CONTENT}/items/{a['cid']}/media/{a['sha']}/preview"
    # the owner's bytes as the local store / run artifact serve them today (hash-verified)
    local = c.get(preview, headers=owner)
    assert local.status_code == 200 and hashlib.sha256(local.content).hexdigest() == a["sha"], local.text[:300]
    data = local.content
    box["configure"]()  # BN_MEDIA_STORE_BACKEND=cloudinary from here on

    def both_refused(where: str) -> None:
        for r in (c.get(preview, headers=owner),
                  c.get(f"{CONTENT}/items/{a['cid']}/media/{a['sha']}/download", headers=owner),
                  c.get(f"{CREATIVE}/assets/{a['sha']}/download", headers=ea)):
            assert r.status_code == 503 and r.json()["error_code"] == "CLOUDINARY_NOT_AUTHORIZED", (where, r.text)
            assert r.json()["details"]["codes"], (where, r.text)

    both_refused("no activation record")
    assert fake.calls == [], fake.calls  # refused before any provider request
    # the human activation records (owner verification, provider + billing approval, GO) for client A only
    activate(db, settings, box["settings"], go=3, tenant=A)
    box["activated"] = True
    up = c.post(f"{CREATIVE}/assets", headers=ea, content=data, params={"label": "LG content asset in Cloudinary"})
    assert _ok(up, 201)["sha256"] == a["sha"]
    _keep_managed(c, db, a["sha"], ea, root)
    assert [x[0] for x in fake.calls] == ["POST"], fake.calls  # the upload went to the fake, nowhere else
    shutil.rmtree(root / "_cloudinary" / A / f"{A}-one" / "cache", ignore_errors=True)  # force a provider read
    n = len(fake.calls)
    r = c.get(preview, headers=owner)
    assert r.status_code == 200, r.text[:500]
    assert r.content == data and hashlib.sha256(r.content).hexdigest() == a["sha"]
    assert r.headers["x-content-sha256"] == a["sha"] and r.headers["cache-control"] == "private, no-store"
    got = fake.calls[n:]
    assert len(got) == 1 and got[0][0] == "GET" and got[0][1].endswith("/download"), got  # one signed read
    for k, v in r.headers.items():
        assert "cloudinary" not in v.lower() and CLOUD not in v and KEY not in v, (k, v)
    # another client: refused by item ownership before any provider request (its own item, or the owner's)
    n = len(fake.calls)
    for who, cid in ((f"{B}:viewer", a["cid"]), (f"{B}-one:editor", a["cid"]), (f"{B}-one:editor", b["cid"])):
        for kind in ("preview", "download"):
            rr = c.get(f"{CONTENT}/items/{cid}/media/{a['sha']}/{kind}", headers=h(who))
            assert rr.status_code == 404 and rr.json()["error_code"] == "NOT_FOUND", (who, cid, kind, rr.text)
            assert MARK[A] not in rr.text
    assert fake.calls[n:] == [], fake.calls[n:]
    # the database holds the identity, never a delivery URL, a signature or a URL expiry. In media_assets,
    # ``expires_at`` is the asset's retention date (a column) and the provenance licence expiry (a JSON key), neither
    # a delivery URL parameter, so that row is checked for URL material only
    with db.scoped(A, f"{A}-one") as conn:
        objs = [dict(x) for x in conn.execute(text("SELECT * FROM media_storage_objects WHERE sha256 = :s"),
                                              {"s": a["sha"]}).mappings()]
        assets = [dict(x) for x in conn.execute(text("SELECT * FROM media_assets WHERE sha256 = :s"),
                                                {"s": a["sha"]}).mappings()]
    assert len(objs) == 1 and objs[0]["public_id"] == f"bn/test/{A}/{A}-one/{a['sha']}", objs
    assert len(assets) == 1, assets
    blob = json.dumps(objs, default=str)
    for leak in ("http://", "https://", "signature", "expires_at", "api_key", SECRET, KEY, CLOUD):
        assert leak not in blob, leak
    blob = json.dumps(assets, default=str)
    for leak in ("http://", "https://", "signature", "expires_at=", "api_key", SECRET, KEY, CLOUD):
        assert leak not in blob, leak
    # revoking the records refuses both surfaces again, before any provider request
    act.revoke(db, settings, _people(A)[0], provider_id=cs.PROVIDER_ID, what="ALL", reason="m41 lg drill")
    box["activated"] = False
    n = len(fake.calls)
    both_refused("activation revoked")
    assert fake.calls[n:] == [], fake.calls[n:]


# ---- defect (Mission 41 lane F): a suspended client's collections must be refused ------------------------------------
def test_a_suspended_clients_collection_fires_are_refused_while_other_clients_collect(c, world, db, settings,
                                                                                    admin_engine):
    """Mission 37 rule "a suspended client starts nothing": the automation scheduler already refuses
    (CLIENT_SUSPENDED); the research (Intelligence Hub) and taxonomy-aware knowledge collections must as well, on
    their Temporal fires and on the API. The other clients keep collecting; reactivation restores collection."""
    x, a = world[CS], world[A]
    kacts, racts = KS.KnowledgeSchedulerActivities(lambda: db), R.ResearchSchedulerActivities(lambda: db)
    # a fresh source of the control client (no earlier run, so no minimum-interval refusal)
    a_ks = _ok(c.post(f"{CL}/{A}/knowledge-sources", headers=h(f"{A}:admin1"), json={"ai_use": "allowed",
        "node_id": a["niche"], "name": "suspension drill control source", "permission_basis": "client_supplied",
        "backfill_days": 2}), 201)["source_id"]

    def kfire(t: str, sid: str, slot: str):
        return kacts.fire(KS.KnowledgeFireRequest(tenant_id=t, level="client", source_id=sid, slot=slot,
                                                  workflow_id=f"{KS.temporal_schedule_id(t, sid)}-{slot}"))

    def rfire(t: str, sid: str, slot: str):
        return racts.fire(R.ResearchFireRequest(tenant_id=t, brand_id=f"{t}-one", source_id=sid, slot=slot,
                                                workflow_id=f"{R.temporal_schedule_id(t, sid)}-{slot}"))

    def n(table: str, t: str) -> int:
        with admin_engine.connect() as conn:
            return conn.execute(text(f"SELECT count(*) FROM {table} WHERE tenant_id = :t"), {"t": t}).scalar_one()

    cur = _ok(c.get(f"{CL}/{CS}", headers=h("padmin1")))
    _ok(c.post(f"{P}/clients/{CS}/status", headers=h("padmin1"), json={
        "status": "suspended", "reason": "Mission 41 LF isolation drill", "expected_version": cur["version"]}))
    before = {t: n(t, CS) for t in ("knowledge_collection_runs", "research_collections", "automation_runs")}
    k = kfire(CS, x["ks"], "2026-12-24T08:00:00Z")
    rr = rfire(CS, x["fsrc"], "2026-12-24T08:00:00Z")
    auto = AutomationStore(db, settings).fire(CS, x["sid"], _slot(), source="temporal", workflow_id="iso-suspended")
    k_api = c.post(f"{CL}/{CS}/knowledge-sources/{x['ks']}/collect", headers=h(f"{CS}:admin1", idem=True),
                   json={"mode": "backfill"})
    r_api = c.post(f"{IH}/sources/{x['fsrc']}/collect", headers=h(f"{CS}-one:editor"),
                   params={"brand_id": f"{CS}-one"}, json={"mode": "backfill"})
    # every path is observed before anything is asserted (one run shows the whole picture)
    got = {"knowledge fire": (k.outcome, k.reason, k.run_id), "research fire": (rr.outcome, rr.reason),
           "automation fire": (auto["outcome"], auto["reason"], auto["run_id"]),
           "knowledge API": (k_api.status_code, k_api.json().get("error_code")),
           "research API": (r_api.status_code, r_api.json().get("error_code")),
           "new rows": {t: n(t, CS) - before[t] for t in before}}
    assert got == {"knowledge fire": ("refused", "CLIENT_SUSPENDED", None),
                   "research fire": ("refused", "CLIENT_SUSPENDED"),
                   "automation fire": ("skipped", "CLIENT_SUSPENDED", None),
                   "knowledge API": (403, "CLIENT_SUSPENDED"), "research API": (403, "CLIENT_SUSPENDED"),
                   "new rows": {t: 0 for t in before}}, got  # nothing new for the suspended client
    # the other clients keep collecting meanwhile
    assert kfire(A, a_ks, "2026-12-24T08:00:00Z").outcome == "collected"
    assert rfire(A, a["fsrc"], "2026-12-24T08:00:00Z").outcome == "collected"
    # reactivation restores collection (the refusal was the suspension, nothing else)
    cur = _ok(c.get(f"{CL}/{CS}", headers=h("padmin1")))
    _ok(c.post(f"{P}/clients/{CS}/status", headers=h("padmin1"), json={
        "status": "active", "reason": "Mission 41 LF drill over", "expected_version": cur["version"]}))
    assert kfire(CS, x["ks"], "2026-12-24T08:30:00Z").outcome == "collected"
    assert rfire(CS, x["fsrc"], "2026-12-24T08:30:00Z").outcome == "collected"

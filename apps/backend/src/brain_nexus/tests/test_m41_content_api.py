"""Mission 41 lane A: the Content Command Center API (DB-backed; disposable DB + throwaway Temporal via
``./dev.sh test backend``; sandbox, pre-T00; operator-approved product scope beyond RC4, OP-02/OP-03/OP-04).

Real mock-mode WhatsApp production runs in two clients are read back as content items. Covers the lifecycle derived
from the authoritative records (awaiting approval -> approved -> scheduled; never published without a verified
receipt; a held run is held with its reason), tenant / brand isolation of items and media (404, never a leak), the
platform administrator's audited cross-client read (read-only: separation of duties), client viewers (read-only, no
supplier costs), decisions through the one approval path (self-approval, stale version, wrong hash and replay),
a revision request with feedback, and a regeneration that becomes version 2 of the same item after the superseded
version's calendar entry is released. Media previews and downloads serve hash-verified bytes with Range support.
No provider request and no publication happens.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import secrets
import uuid
import zipfile
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2

OP = "platform-operator"
BA, PA = "brand-m41-a", "prop-m41-a"
BA2, PA2 = "brand-m41-a2", "prop-m41-a2"
BB, PB = "brand-m41-b", "prop-m41-b"
HELD_TOPIC = "Budgeting basics part 1"  # the approved knowledge does not support it: the run holds (stage 5)
FEEDBACK = "Shorten the hook and state the risk rule in the first line."

# production runs read per-brand memory: their requesters hold brand-scoped memberships (as in every run test)
_SPECS: dict[str, dict] = {
    "a_author": {"actor_id": "m41-a-author", "roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA},
    "a_writer": {"actor_id": "m41-a-writer", "roles": ["publisher", "brand_editor"], "tenant_id": T1},
    # the same person holding an approver role: separation of duties is decided by identity, not by role
    "a_author_approver": {"actor_id": "m41-a-author", "roles": ["sandbox_approver"], "tenant_id": T1},
    "a_approver": {"actor_id": "m41-a-approver", "roles": ["sandbox_approver"], "tenant_id": T1},
    "a_viewer": {"actor_id": "m41-a-viewer", "roles": ["client_viewer"], "tenant_id": T1},
    "a_admin": {"actor_id": "m41-a-admin", "roles": ["tenant_admin"], "tenant_id": T1},
    "a2_editor": {"actor_id": "m41-a2-editor", "roles": ["publisher", "brand_editor"], "tenant_id": T1,
                  "brand_id": BA2},
    "b_author": {"actor_id": "m41-b-author", "roles": ["publisher", "brand_editor"], "tenant_id": T2, "brand_id": BB},
    "padmin": {"actor_id": "m41-platform-admin", "roles": ["platform_admin"], "tenant_id": OP},
    "pop": {"actor_id": "m41-platform-operator", "roles": ["publisher"], "tenant_id": OP},
}
TOK = {k: secrets.token_urlsafe(32) for k in _SPECS}
TABLE = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in _SPECS.items()}
MS_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
SNAKE = re.compile(r"^[a-z][a-z0-9_]*$")


def H(who: str, idem: str | None = None, **extra: str) -> dict[str, str]:
    h = {"Authorization": f"Bearer {TOK[who]}", **extra}
    if idem:
        h["Idempotency-Key"] = idem
    return h


def U(path: str) -> str:
    return f"/sandbox/v1{path}"


@pytest.fixture(scope="module")
def env(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m41-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m41-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m41-cfg") / "absent.json"))
    for t, b, p in ((T1, BA, PA), (T1, BA2, PA2), (T2, BB, PB)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=p)
    with inprocess.build_client(settings, db, TABLE) as c:
        yield c
    mp.undo()


def _start(c, who: str, brand: str, prop: str, key: str, *, topic: str | None = None, days: int = 300) -> dict:
    body = {"brand_id": brand, "property_id": prop, "pipeline": "whatsapp",
            "planned_date": (date.today() + timedelta(days=days)).isoformat()}
    if topic:
        body["topic"] = topic
    r = c.post(U("/production/runs"), headers=H(who, f"m41-la-{key}-{uuid.uuid4().hex[:8]}"), json=body)
    assert r.status_code == 202, r.text
    return r.json()


def _stages(v: dict) -> list[tuple]:
    return [(s["index"], s["status"], (s.get("reason") or "")[:160]) for s in v["stages"]]


@pytest.fixture(scope="module")
def runs(env):
    c = env
    out = {"a": _start(c, "a_author", BA, PA, "a"),
           "rev": _start(c, "a2_editor", BA2, PA2, "rev"),
           "held": _start(c, "a_author", BA, PA, "held", topic=HELD_TOPIC, days=304),
           # another supported topic: deterministic synthetic renders of one topic are byte-identical
           "b": _start(c, "b_author", BB, PB, "b", topic="Position sizing basics for forex beginners")}
    for k in ("a", "rev", "b"):
        assert out[k]["run_status"] == "AWAITING_APPROVAL", (k, _stages(out[k]))
    assert out["held"]["status"] == "HELD", _stages(out["held"])
    return {k: {"run": v, "cid": f"pr-{v['run_id']}"} for k, v in out.items()}


def _item(c, who: str, cid: str, **params) -> dict:
    r = c.get(U(f"/content/items/{cid}"), headers=H(who), params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _list(c, who: str, **params) -> dict:
    r = c.get(U("/content/items"), headers=H(who), params={"limit": 100, **params})
    assert r.status_code == 200, r.text
    return r.json()


def _wire(v, path="$"):
    """Every key snake_case; every *_at and *_until value a UTC millisecond timestamp or null (the BFF's wire rule)."""
    if isinstance(v, dict):
        for k, x in v.items():
            assert SNAKE.match(k), f"{path}.{k}"
            if k.endswith(("_at", "_until")) and x is not None:
                assert isinstance(x, str) and MS_Z.match(x), (f"{path}.{k}", x)
            _wire(x, f"{path}.{k}")
    elif isinstance(v, list):
        for i, x in enumerate(v):
            _wire(x, f"{path}[{i}]")


def _audits(db, kind: str) -> int:
    with db.scoped(OP) as conn:
        return conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event::text LIKE :k"),
                            {"t": OP, "k": f"%{kind}%"}).scalar_one()


# ---- portals ----------------------------------------------------------------------------------------------------
def test_portal_me_separates_the_super_admin_and_client_portals(env):
    c = env
    me = lambda who: c.get(U("/portal/me"), headers=H(who)).json()  # noqa: E731
    a = me("padmin")
    assert a["portal"] == "super_admin" and a["platform_role"] == "platform_admin" and a["client_role"] is None
    assert {"clients.manage", "content.read_all_clients", "costs.supplier"} <= set(a["permissions"])
    o = me("pop")
    assert o["portal"] == "super_admin" and o["platform_role"] == "platform_operator"
    assert "content.read_all_clients" not in o["permissions"] and o["notes"]
    v = me("a_viewer")
    assert v["portal"] == "client" and v["client_role"] == "client_viewer" and v["permissions"] == ["content.read"]
    assert v["platform_role"] is None and any("read-only" in n for n in v["notes"])
    ad = me("a_admin")
    assert ad["client_role"] == "client_admin" and {"team.manage", "costs.supplier"} <= set(ad["permissions"])
    assert "content.regenerate" not in ad["permissions"]  # a regeneration plans a calendar entry: writer roles
    au = me("a_author")
    assert au["client_role"] == "editor" and "content.regenerate" in au["permissions"]
    assert "content.decide" not in au["permissions"] and "costs.supplier" not in au["permissions"]
    assert me("a_approver")["client_role"] == "approver" and "content.decide" in me("a_approver")["permissions"]
    assert c.get(U("/portal/me")).status_code == 401


# ---- list + lifecycle ---------------------------------------------------------------------------------------------
def test_production_runs_are_content_items_with_a_derived_status(env, runs):
    c = env
    got = _list(c, "a_admin")  # a tenant-wide member reads every brand of its client
    by = {i["content_id"]: i for i in got["items"]}
    a, rev, held = (by[runs[k]["cid"]] for k in ("a", "rev", "held"))
    assert runs["b"]["cid"] not in by  # another client's item is never listed
    assert a["status"] == "awaiting_approval" and a["required_action"] and a["version"] == 1
    assert a["format"] == "whatsapp" and a["platform"] == "whatsapp" and a["origin"] == "manual"
    assert a["destination"]["kind"] == "channel" and a["destination"]["platform"] == "whatsapp"
    assert a["scheduled_at"] is None and a["published_at"] is None and a["approval_decision"] == "PENDING"
    assert a["synthetic"] is True and a["asset_count"] >= 1 and a["real_asset_count"] == 0
    assert a["client_name"] is None  # only a platform administrator sees client names
    assert rev["brand_id"] == BA2 and rev["status"] == "awaiting_approval"
    assert held["status"] == "held" and held["status_reason"], held
    counts = {s["status"]: s["count"] for s in got["status_counts"]}
    assert sum(counts.values()) == got["total"] and counts["held"] >= 1 and counts["awaiting_approval"] >= 2
    assert {BA, BA2} <= {f["id"] for f in got["facets"]["brands"]}
    assert got["live_publishing"] == "OFF"
    # filters and pagination
    only_held = _list(c, "a_admin", status="held")["items"]
    assert only_held and all(i["status"] == "held" for i in only_held)
    assert {i["content_id"] for i in _list(c, "a_admin", brand_id=BA2)["items"]} == {runs["rev"]["cid"]}
    assert runs["held"]["cid"] in {i["content_id"] for i in _list(c, "a_admin", q="budgeting")["items"]}
    page = _list(c, "a_admin", limit=1)
    assert len(page["items"]) == 1 and page["total"] >= 3
    future = (date.today() + timedelta(days=2)).isoformat()
    assert not {i["content_id"] for i in _list(c, "a_admin", created_from=future)["items"]} & set(by)
    for bad in ({"status": "posted"}, {"limit": 0}, {"created_from": "yesterday"}, {"q": "x" * 201}):
        assert c.get(U("/content/items"), headers=H("a_admin"), params=bad).status_code == 422, bad


def test_lists_and_overview_say_who_may_decide(env, runs):
    """Mission 45: the pages offer a decision only where the server says that this account may take it."""
    c, cid = env, runs["a"]["cid"]
    for who, may in (("a_admin", False), ("a_approver", True), ("a_author_approver", False), ("a_viewer", False), ("padmin", False)):
        place = {"tenant_id": T1} if who == "padmin" else {}
        it = next(i for i in _list(c, who, status="awaiting_approval", **place)["items"] if i["content_id"] == cid)
        assert it["may_decide"] is may is _item(c, who, cid, **place)["actions"]["approve"]["allowed"], who
        r = c.get(U("/command-overview"), headers=H(who), params={"days": 7, "brand_id": BA, **place})  # one brand: the list is short
        assert r.status_code == 200, r.text
        o = r.json()
        # the author holds the role: they may decide about other pieces, not about this one
        assert o["deciding"]["may_decide"] is (who in ("a_approver", "a_author_approver")), who
        assert o["deciding"]["roles"] == ["sandbox_approver", "financial_reviewer"]
        assert (o["deciding"]["people"] is None) is (who == "a_viewer"), who
        assert {d["may_decide"] for d in o["decisions"] if d["content_id"] == cid} == {may}, who
        assert not any(d["may_decide"] for d in o["decisions"] if d["status"] != "awaiting_approval")
    r = c.get(U("/command-overview"), headers=H("padmin"), params={"days": 7})
    assert r.json()["deciding"] == {"may_decide": False, "roles": ["sandbox_approver", "financial_reviewer"], "people": None}
    held = next(i for i in _list(c, "a_approver", status="held")["items"])
    assert held["may_decide"] is False


def test_a_capped_read_says_that_its_totals_are_not_complete(env, runs, monkeypatch):
    """Mission 42, 43: while the search index has a backlog, list and overview both say that records are missing."""
    from brain_nexus.core import content_index as ci

    c = env
    full = _list(c, "a_admin")
    ov = lambda: c.get(U("/content/overview"), headers=H("a_admin")).json()  # noqa: E731
    assert full["truncated"] is False and ov()["truncated"] is False
    monkeypatch.setattr(ci, "MAX_BATCHES", 0)  # nothing is brought up to date by these reads
    assert _list(c, "a_admin")["truncated"] is False  # and nothing has changed
    with env.app.state.sandbox.db.scoped(T1) as conn:
        conn.execute(text("INSERT INTO content_index_dirty (tenant_id, kind, ref) VALUES (:t, 'run', :r)"),
                     {"t": T1, "r": runs["a"]["run"]["run_id"]})
    cut = _list(c, "a_admin")
    assert cut["truncated"] is True and ov()["truncated"] is True
    assert cut["total"] == full["total"]
    assert _item(c, "a_admin", runs["a"]["cid"])["content_id"] == runs["a"]["cid"]  # an item is read by its own id


def test_detail_carries_the_timeline_assets_script_and_an_honest_publication(env, runs):
    c = env
    d = _item(c, "a_author", runs["a"]["cid"])
    _wire(d)
    assert d["selected_version"] == 1 and [v["origin"] for v in d["versions"]] == ["manual"]
    phases = {p["key"]: p for p in d["timeline"]}
    assert {"research", "planning", "generation", "rendering", "quality_review", "approval", "scheduling",
            "publication", "performance"} <= set(phases)
    assert phases["research"]["status"] == "PASS" and phases["approval"]["status"] == "WAITING"
    assert phases["publication"]["status"] == "NOT_APPLICABLE" and "OFF" in phases["publication"]["reason"]
    assert d["assets"] and all(re.fullmatch(r"[0-9a-f]{64}", x["sha256"]) for x in d["assets"])
    assert all(x["synthetic"] for x in d["assets"])
    assert d["script"] and d["quality"] is not None
    assert d["approval"]["decision"] == "PENDING" and d["schedule"] is None
    assert d["publication"]["verified"] == [] and d["live_publishing"] == "OFF" and d["publication_note"]
    acts = d["actions"]
    assert not acts["approve"]["allowed"]  # the author lacks the approver role (and is the requester)
    assert not acts["regenerate"]["allowed"] and "Awaiting approval" in acts["regenerate"]["reason"]
    assert not acts["resume"]["allowed"] and "independent approval" in acts["resume"]["reason"]
    assert acts["expected_version"] == 1 and acts["asset_hash"]
    assert d["costs"] is None and d["costs_visible"] is False  # supplier costs: internal cost roles only
    admin = _item(c, "a_admin", runs["a"]["cid"])
    assert admin["costs_visible"] is True and admin["costs"]["real_spend_authorized"] is False
    assert admin["costs"]["real_requests"] in (None, 0)
    assert c.get(U(f"/content/items/{runs['a']['cid']}"), headers=H("a_author"),
                 params={"version": 2}).status_code == 404
    assert c.get(U(f"/content/items/{runs['a']['cid']}"), headers=H("a_author"),
                 params={"version": 0}).status_code == 422


# ---- isolation ----------------------------------------------------------------------------------------------------
def test_another_clients_items_and_media_are_not_found(env, runs):
    c = env
    a_cid, b_cid = runs["a"]["cid"], runs["b"]["cid"]
    a_assets = [x["sha256"] for x in _item(c, "a_author", a_cid)["assets"]]
    b_assets = [x["sha256"] for x in _item(c, "b_author", b_cid)["assets"]]
    sha = a_assets[0]
    for path in (f"/content/items/{a_cid}", f"/content/items/{a_cid}/media/{sha}/preview",
                 f"/content/items/{a_cid}/media/{sha}/download"):
        r = c.get(U(path), headers=H("b_author"))
        assert r.status_code == 404 and r.json()["error_code"] == "NOT_FOUND", (path, r.text)
    assert c.get(U(f"/content/items/{b_cid}"), headers=H("a_author")).status_code == 404
    # ownership is by item, never by hash: an asset hash the caller's own item does not record is not found
    # (deterministic synthetic renders of the same topic can be byte-identical across clients: those hashes are
    # recorded on the caller's own item and are served from it)
    a_only, b_only = set(a_assets) - set(b_assets), set(b_assets) - set(a_assets)
    assert a_only and b_only, (a_assets, b_assets)
    for x in a_only:
        r = c.get(U(f"/content/items/{b_cid}/media/{x}/download"), headers=H("b_author"))
        assert r.status_code == 404, (x, r.text)
    for x in b_only:
        r = c.get(U(f"/content/items/{a_cid}/media/{x}/download"), headers=H("a_author"))
        assert r.status_code == 404, (x, r.text)
    r = c.get(U("/content/items"), headers=H("b_author"), params={"tenant_id": T1})
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    assert a_cid not in {i["content_id"] for i in _list(c, "b_author")["items"]}
    for bad in ("pr-123", "xx-" + str(uuid.uuid4()), f"pr-{uuid.uuid4()}", f"ar-{uuid.uuid4()}"):
        assert c.get(U(f"/content/items/{bad}"), headers=H("a_author")).status_code == 404, bad
    r = c.post(U(f"/content/items/{a_cid}/approve"), headers=H("b_author", f"m41-x-{uuid.uuid4()}"),
               json={"asset_hash": "0" * 64, "expected_version": 1})
    assert r.status_code == 404


def test_a_brand_scoped_member_sees_only_its_brand(env, runs):
    c = env
    ids = {i["content_id"] for i in _list(c, "a2_editor")["items"]}
    assert runs["rev"]["cid"] in ids and not ids & {runs["a"]["cid"], runs["held"]["cid"]}
    ids = {i["content_id"] for i in _list(c, "a_author")["items"]}
    assert {runs["a"]["cid"], runs["held"]["cid"]} <= ids and runs["rev"]["cid"] not in ids
    assert c.get(U(f"/content/items/{runs['rev']['cid']}"), headers=H("a_author")).status_code == 404
    assert c.get(U(f"/content/items/{runs['a']['cid']}"), headers=H("a2_editor")).status_code == 404
    r = c.get(U("/content/items"), headers=H("a2_editor"), params={"brand_id": BA})
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"


def test_a_client_viewer_reads_without_supplier_costs_and_cannot_act(env, runs):
    c = env
    cid = runs["a"]["cid"]
    d = _item(c, "a_viewer", cid)
    assert d["costs"] is None and d["costs_visible"] is False and d["links"]["production_run"] is None
    for k in ("approve", "reject", "request_revision", "regenerate", "retry_automation", "resume"):
        assert d["actions"][k]["allowed"] is False and d["actions"][k]["reason"], k
    r = c.post(U(f"/content/items/{cid}/approve"), headers=H("a_viewer", f"m41-v-{uuid.uuid4()}"),
               json={"asset_hash": d["actions"]["asset_hash"], "expected_version": 1})
    assert r.status_code == 403 and r.json()["error_code"] == "FORBIDDEN"
    sha = next(x["sha256"] for x in d["assets"] if x["previewable"])
    assert c.get(U(f"/content/items/{cid}/media/{sha}/preview"), headers=H("a_viewer")).status_code == 200
    assert c.get(U("/content/published"), headers=H("a_viewer")).status_code == 200
    assert c.get(U("/content/overview"), headers=H("a_viewer")).json()["clients"] == []


def test_media_preview_and_download_serve_hash_verified_bytes_with_ranges(env, runs):
    c = env
    cid = runs["a"]["cid"]
    asset = next(x for x in _item(c, "a_author", cid)["assets"] if x["previewable"])
    sha = asset["sha256"]
    r = c.get(U(f"/content/items/{cid}/media/{sha}/preview"), headers=H("a_author"))
    assert r.status_code == 200, r.text
    assert hashlib.sha256(r.content).hexdigest() == sha and r.headers["x-content-sha256"] == sha
    assert r.headers["x-synthetic"] == "true" and r.headers["cache-control"] == "private, no-store"
    assert r.headers["content-disposition"] == "inline" and r.headers["accept-ranges"] == "bytes"
    assert r.headers["content-type"].split(";")[0] == asset["mime_type"]
    part = c.get(U(f"/content/items/{cid}/media/{sha}/preview"), headers=H("a_author", Range="bytes=0-9"))
    assert part.status_code == 206 and part.content == r.content[:10]
    assert part.headers["content-range"] == f"bytes 0-9/{len(r.content)}"
    far = c.get(U(f"/content/items/{cid}/media/{sha}/preview"),
                headers=H("a_author", Range=f"bytes={len(r.content) + 10}-"))
    assert far.status_code == 416
    dl = c.get(U(f"/content/items/{cid}/media/{sha}/download"), headers=H("a_author"))
    assert dl.status_code == 200 and dl.content == r.content
    assert dl.headers["content-disposition"].startswith('attachment; filename="')
    assert c.get(U(f"/content/items/{cid}/media/{'0' * 64}/preview"), headers=H("a_author")).status_code == 404
    assert c.get(U(f"/content/items/{cid}/media/not-a-hash/preview"), headers=H("a_author")).status_code == 404


# ---- lifecycle, facts, text and package (Mission 43) ------------------------------------------------------------------
def _life(c, who: str, item: str, **params) -> dict:
    r = c.get(U(f"/content/lifecycle/{item}"), headers=H(who), params=params)
    assert r.status_code == 200, r.text
    _wire(r.json())
    return r.json()


def test_the_lifecycle_says_where_an_item_is_and_opens_its_outputs(env, runs):
    c, cid = env, runs["a"]["cid"]
    v = _life(c, "a_author", cid)
    by = {p["key"]: p for p in v["phases"]}
    item = _item(c, "a_author", cid)
    assert v["status"] == item["status"] == "awaiting_approval" == v["current"] and v["stopped"] is None
    assert by["requested"]["state"] == "done" and by["awaiting_approval"]["state"] == "current"
    assert all(by[k]["state"] == "not_started" for k in ("approved", "publishing", "published", "performance", "learning"))
    shas = {x["sha256"] for x in item["assets"]}
    opened = {s for p in v["phases"] for o in p["outputs"] for s in o["assets"]}
    assert opened and opened <= shas
    assert {"script"} <= {o["kind"] for o in by["generating"]["outputs"]}
    assert {o["kind"] for o in by["quality_review"]["outputs"]} >= {"quality"}
    held = _life(c, "a_author", runs["held"]["cid"])
    assert held["stopped"] == "held" and held["reason"]
    assert next(p for p in held["phases"] if p["key"] == held["current"])["state"] == "held"
    viewer = _life(c, "a_viewer", cid)
    assert viewer["current"] == v["current"]
    assert "research" not in {o["kind"] for p in viewer["phases"] for o in p["outputs"]}


def test_about_reports_only_what_the_records_say(env, runs):
    c, cid = env, runs["a"]["cid"]
    d = _item(c, "a_author", cid)
    a = d["about"]
    assert a["category"] is None  # the brand chose none: not reported
    assert a["generation"] == "simulated" and a["internal"]["providers"]
    assert not any(x["kind"] == "real" for x in a["internal"]["providers"])
    assert a["internal"]["agents"] and all(x["role_id"] for x in a["internal"]["agents"])
    team = a["internal"]["agents"]
    assert all(x["role"] and x["role"] != x["role_id"] for x in team)  # the page shows names, not numbers
    assert all(bool(x["capability"]) == bool(x["capability_id"]) for x in team) and any(x["capability"] for x in team)  # a held step has no work to name
    n = sum(x["files"] for x in a["rights"]["by_status"]) + a["rights"]["not_in_library"]
    assert n == len([x for x in d["assets"] if x["version"] == 1])
    assert d["links"]["execution"] == f"/executions/production/{runs['a']['run']['run_id']}"
    v = _item(c, "a_viewer", cid)
    assert v["about"]["internal"] is None and v["about"]["generation"] == "simulated"
    assert v["links"]["execution"] is None


def test_a_text_file_opens_as_text_and_a_version_downloads_as_one_archive(env, runs):
    c, cid = env, runs["a"]["cid"]
    d = _item(c, "a_author", cid)
    kinds = {x["sha256"]: x["mime_type"] or "" for x in d["assets"]}
    texts = [s for s, m in kinds.items() if m.startswith("text/") or m == "application/json"]
    image = next(s for s, m in kinds.items() if m.startswith("image/"))
    r = c.get(U(f"/content/items/{cid}/media/{image}/text"), headers=H("a_author"))
    assert r.status_code == 415 and r.json()["error_code"] == "NOT_PREVIEWABLE"
    for s in texts:
        r = c.get(U(f"/content/items/{cid}/media/{s}/text"), headers=H("a_author"))
        assert r.status_code == 200 and r.json()["text"] and r.json()["truncated"] is False, r.text
    for who in ("a_author", "a_viewer"):
        r = c.get(U(f"/content/items/{cid}/package/download"), headers=H(who))
        assert r.status_code == 200 and r.headers["content-type"] == "application/zip", r.text
        assert r.headers["content-disposition"].startswith("attachment")
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            listed = json.loads(z.read("contents.json"))
            assert {x["sha256"] for x in listed["files"]} | {x["sha256"] for x in listed["left_out"]} == set(kinds)
            assert listed["files"] and listed["published"] is False
            for x in listed["files"]:
                assert hashlib.sha256(z.read(x["file"])).hexdigest() == x["sha256"]
            assert z.read("script.txt").decode() == d["script"]["text"]
    assert c.get(U(f"/content/items/{cid}/package/download"), headers=H("a_author"),
                 params={"version": 9}).status_code == 404


def test_another_client_gets_none_of_it(env, runs, db):
    c, cid = env, runs["a"]["cid"]
    sha = _item(c, "a_author", cid)["assets"][0]["sha256"]
    paths = (f"/content/lifecycle/{cid}", f"/content/items/{cid}/package/download", f"/content/items/{cid}/media/{sha}/text")
    for path in paths:
        for who in ("b_author", "a2_editor"):  # another client; another brand of the same client
            r = c.get(U(path), headers=H(who))
            assert r.status_code == 404 and r.json()["error_code"] == "NOT_FOUND", (who, path, r.text)
        assert c.get(U(path), headers=H("b_author"), params={"tenant_id": T1}).status_code == 403, path
        assert c.get(U(path), headers=H("padmin")).status_code == 422, path
        assert c.get(U(path)).status_code == 401, path
    for bad in ("pr-1", f"pr-{uuid.uuid4()}", "rq-1", f"rq-{uuid.uuid4()}", "zz"):
        assert c.get(U(f"/content/lifecycle/{bad}"), headers=H("a_author")).status_code == 404, bad
    viewed, media = _audits(db, "platform.content.viewed"), _audits(db, "platform.content.media_accessed")
    assert _life(c, "padmin", cid, tenant_id=T1)["tenant_id"] == T1
    assert c.get(U(f"/content/items/{cid}/package/download"), headers=H("padmin"), params={"tenant_id": T1}
                 ).status_code == 200
    assert _audits(db, "platform.content.viewed") >= viewed + 2
    assert _audits(db, "platform.content.media_accessed") > media


# ---- platform administrator ---------------------------------------------------------------------------------------
def test_the_platform_admin_reads_every_client_audited_but_never_acts(env, runs, db):
    c = env
    listed, viewed, media = (_audits(db, k) for k in ("platform.content.listed", "platform.content.viewed",
                                                      "platform.content.media_accessed"))
    got = _list(c, "padmin")
    by = {i["content_id"]: i for i in got["items"]}
    assert {runs["a"]["cid"], runs["b"]["cid"]} <= set(by)
    assert by[runs["a"]["cid"]]["tenant_id"] == T1 and by[runs["b"]["cid"]]["tenant_id"] == T2
    assert by[runs["a"]["cid"]]["client_name"] and by[runs["b"]["cid"]]["client_name"]
    assert {T1, T2} <= {f["id"] for f in got["facets"]["clients"]}
    assert {i["content_id"] for i in _list(c, "padmin", tenant_id=T2)["items"]} >= {runs["b"]["cid"]}
    assert runs["a"]["cid"] not in {i["content_id"] for i in _list(c, "padmin", tenant_id=T2)["items"]}
    r = c.get(U(f"/content/items/{runs['a']['cid']}"), headers=H("padmin"))
    assert r.status_code == 422  # a platform administrator names the client
    d = _item(c, "padmin", runs["a"]["cid"], tenant_id=T1)
    assert d["client_name"] and d["costs_visible"] is True and d["links"]["production_run"] is None
    assert not d["actions"]["approve"]["allowed"] and "platform administrator" in d["actions"]["approve"]["reason"]
    sha = next(x["sha256"] for x in d["assets"] if x["previewable"])
    assert c.get(U(f"/content/items/{runs['a']['cid']}/media/{sha}/preview"), headers=H("padmin"),
                 params={"tenant_id": T1}).status_code == 200
    r = c.post(U(f"/content/items/{runs['a']['cid']}/approve"), headers=H("padmin", f"m41-p-{uuid.uuid4()}"),
               params={"tenant_id": T1}, json={"asset_hash": d["actions"]["asset_hash"], "expected_version": 1})
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    ov = c.get(U("/content/overview"), headers=H("padmin")).json()
    assert {T1, T2} <= {x["tenant_id"] for x in ov["clients"]}
    assert _audits(db, "platform.content.listed") >= listed + 3
    assert _audits(db, "platform.content.viewed") >= viewed + 1
    assert _audits(db, "platform.content.media_accessed") >= media + 1
    # a platform operator (not an administrator) reads the operator tenant only
    r = c.get(U("/content/items"), headers=H("pop"), params={"tenant_id": T1})
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    assert not {i["content_id"] for i in _list(c, "pop")["items"]} & {runs["a"]["cid"], runs["b"]["cid"]}


# ---- decisions ------------------------------------------------------------------------------------------------------
def _decision(c, who: str, cid: str, action: str, body: dict, idem: str | None = None):
    return c.post(U(f"/content/items/{cid}/{action}"), headers=H(who, idem or f"m41-d-{uuid.uuid4()}"), json=body)


def test_decisions_use_the_one_approval_path_and_scheduled_is_not_published(env, runs):
    c = env
    cid, rid = runs["a"]["cid"], runs["a"]["run"]["run_id"]
    d = _item(c, "a_approver", cid)
    acts = d["actions"]
    assert acts["approve"]["allowed"] and not acts["resume"]["allowed"], acts
    good = {"asset_hash": acts["asset_hash"], "content_version": acts["content_version"], "expected_version": 1,
            "note": "M41 LA synthetic approver"}
    r = c.post(U(f"/content/items/{cid}/approve"), headers=H("a_approver"), json=good)
    assert r.status_code == 400 and r.json()["error_code"] == "IDEMPOTENCY_KEY_REQUIRED"
    r = _decision(c, "a_author_approver", cid, "approve", good)
    assert r.status_code == 409 and r.json()["error_code"] == "SELF_APPROVAL", r.text
    r = _decision(c, "a_author", cid, "approve", good)
    assert r.status_code == 403, r.text
    r = _decision(c, "a_approver", cid, "approve", {**good, "expected_version": 2})
    assert r.status_code == 409 and r.json()["error_code"] == "VERSION_CHANGED"
    r = _decision(c, "a_approver", cid, "approve", {**good, "asset_hash": "f" * 64})
    assert r.status_code == 409 and r.json()["error_code"] == "ASSET_HASH_MISMATCH"
    key = f"m41-go-{uuid.uuid4()}"
    r = _decision(c, "a_approver", cid, "approve", good, key)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["approval_decision"] == "GO" and out["item"]["status"] == "approved"
    assert out["item"]["required_action"] and out["item"]["published_at"] is None
    replay = _decision(c, "a_approver", cid, "approve", good, key)
    assert replay.status_code == 200 and replay.json() == out
    r = _decision(c, "a_approver", cid, "approve", good)
    assert r.status_code == 409 and r.json()["error_code"] == "ALREADY_DECIDED"
    # only the requester resumes the run (the existing production advance path)
    assert not _item(c, "a_approver", cid)["actions"]["resume"]["allowed"]
    res = _item(c, "a_author", cid)["actions"]["resume"]
    assert res["allowed"] and res["run_id"] == rid
    adv = c.post(U(f"/production/runs/{rid}/advance"), headers=H("a_author"), json={})
    assert adv.status_code == 200, adv.text
    after = _item(c, "a_author", cid)
    assert after["status"] == "scheduled", (after["status"], after["status_reason"])
    assert after["scheduled_at"] and after["published_at"] is None and "nothing is published" in after["status_reason"]
    assert after["schedule"]["state"] == "PREPARED" and after["schedule"]["publish_state"] == "NOT_PUBLISHED"
    assert after["publication"]["verified"] == []
    phases = {p["key"]: p for p in after["timeline"]}
    assert phases["scheduling"]["status"] == "PASS" and phases["publication"]["status"] != "PASS"
    assert phases["approval"]["status"] == "PASS"


def test_the_published_library_lists_verified_receipts_only(env, runs):
    c = env
    pub = c.get(U("/content/published"), headers=H("a_author")).json()
    assert pub["items"] == [] and pub["total"] == 0 and pub["live_publishing"] == "OFF"
    assert pub["not_publications"]["prepared_schedules"] >= 1 and pub["explanation"] and pub["rule"]
    ov = c.get(U("/content/overview"), headers=H("a_admin")).json()
    _wire(ov)
    counts = {s["status"]: s["count"] for s in ov["status_counts"]}
    assert ov["published_verified"] == counts["published"] == 0
    assert counts["scheduled"] >= 1 and ov["pending_approvals"] >= 1 and ov["items"] >= 3
    assert ov["performance"]["reported"] is False and ov["performance"]["views"] is None


def test_a_revision_request_then_a_regeneration_becomes_version_two(env, runs, admin_engine):
    c = env
    cid, rid = runs["rev"]["cid"], runs["rev"]["run"]["run_id"]
    acts = _item(c, "a_approver", cid)["actions"]
    body = {"asset_hash": acts["asset_hash"], "content_version": acts["content_version"], "expected_version": 1,
            "feedback": FEEDBACK}
    assert _decision(c, "a_approver", cid, "revision", {**body, "feedback": "no"}).status_code == 422
    r = _decision(c, "a_approver", cid, "revision", body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["outcome"] == "REVISION_REQUESTED" and out["approval_decision"] == "REJECTED"
    item = out["item"]
    assert item["status"] == "revision_required" and item["status_reason"] == FEEDBACK
    assert [x["kind"] for x in item["revisions"]] == ["revision_requested"]
    assert item["revisions"][0]["feedback"] == FEEDBACK
    assert item["actions"]["regenerate"]["allowed"] is False  # the approver lacks the writer roles
    # who may regenerate: the client's writers only, in scope, at the current version
    regen = {"expected_version": 1, "feedback": FEEDBACK}
    r = _decision(c, "a_approver", cid, "regenerate", regen)
    assert r.status_code == 403 and r.json()["error_code"] == "FORBIDDEN"
    assert _decision(c, "a_viewer", cid, "regenerate", regen).status_code == 403
    assert _decision(c, "b_author", cid, "regenerate", regen).status_code == 404
    r = _decision(c, "a_writer", cid, "regenerate", regen)  # a tenant-wide writer: brand memory is per brand
    assert r.status_code == 403 and "scoped to brand" in r.json()["message"], r.text
    r = _decision(c, "a2_editor", cid, "regenerate", {"expected_version": 2})
    assert r.status_code == 409 and r.json()["error_code"] == "VERSION_CHANGED"
    key = f"m41-regen-{uuid.uuid4()}"
    r = _decision(c, "a2_editor", cid, "regenerate", regen, key)
    assert r.status_code == 200, r.text
    out = r.json()
    new = out["production_run_id"]
    assert out["outcome"] == "REGENERATED" and out["new_version"] == 2 and new and new != rid
    item = out["item"]
    assert item["version"] == 2 and [v["origin"] for v in item["versions"]] == ["manual", "regeneration"]
    assert item["status"] == "awaiting_approval", (item["status"], item["status_reason"])
    assert item["production_run_id"] == new and item["versions"][0]["status"] == "revision_required"
    assert [x["kind"] for x in item["revisions"]] == ["revision_requested", "regeneration"]
    assert _decision(c, "a2_editor", cid, "regenerate", regen, key).json() == out  # replay: no third version
    r = _decision(c, "a2_editor", cid, "regenerate", regen)
    assert r.status_code == 409 and r.json()["error_code"] == "VERSION_CHANGED"
    r = _decision(c, "a2_editor", cid, "regenerate", {"expected_version": 2})
    assert r.status_code == 409 and r.json()["error_code"] == "NOT_REGENERABLE"
    # the new run is part of this item, never an item of its own: its address leads to the item it belongs to
    led = c.get(U(f"/content/items/pr-{new}"), headers=H("a_admin"))
    assert led.status_code == 200 and led.json()["content_id"] == cid and led.json()["version"] == 2, led.text
    assert c.get(U(f"/content/items/pr-{new}"), headers=H("b_author")).status_code == 404
    ids = [i["content_id"] for i in _list(c, "a_admin")["items"]]
    assert ids.count(cid) == 1 and f"pr-{new}" not in ids
    v1 = _item(c, "a_admin", cid, version=1)
    assert v1["selected_version"] == 1 and v1["selected_status"] == "revision_required"
    assert {x["version"] for x in v1["assets"]} == {1, 2}
    with admin_engine.connect() as conn:
        entry = conn.execute(text("SELECT result->'state'->'entry'->>'entry_id' FROM brain_executions"
                                  " WHERE execution_id=:e"), {"e": uuid.UUID(rid)}).scalar_one()
        status = conn.execute(text("SELECT status FROM content_calendar_entries WHERE entry_id=:e"),
                              {"e": uuid.UUID(entry)}).scalar_one()
        rows = conn.execute(text("SELECT kind, source_version, new_run_id, requested_by, synthetic FROM"
                                 " content_revisions WHERE content_id=:c ORDER BY created_at"), {"c": cid}).all()
    assert status == "CANCELLED"  # the superseded version's entry was released through the calendar cancel path
    assert [(r[0], r[1]) for r in rows] == [("revision_requested", 1), ("regeneration", 1)]
    assert str(rows[1][2]) == new and rows[1][3] == "m41-a2-editor" and all(r[4] for r in rows)


def test_a_held_item_offers_regeneration_to_writers_only(env, runs):
    c = env
    cid = runs["held"]["cid"]
    d = _item(c, "a_author", cid)
    assert d["status"] == "held" and d["actions"]["regenerate"]["allowed"] is True
    assert any(p["status"] in ("HELD", "BLOCKED") for p in d["timeline"])
    admin = _item(c, "a_admin", cid)["actions"]["regenerate"]
    assert admin["allowed"] is False and "Publisher or Editor" in admin["reason"]
    wide = _item(c, "a_writer", cid)["actions"]["regenerate"]
    assert wide["allowed"] is False and f"scoped to brand {BA}" in wide["reason"]


def test_automation_runs_are_items_with_their_retry_chain(env, runs, admin_engine):
    """Synthetic automation runs (rows inserted directly: the scheduler and its worker are covered by their own
    suites) become ``ar-`` items: a retry is version 2 of its root, never an item of its own; a held run explains its
    code and offers the existing retry path to the client's authors only."""
    c = env
    aid, root, retry, held = (uuid.uuid4() for _ in range(4))
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id, status,"
                          " created_by) VALUES (:a, :t, :b, 'M41 weekly tips', 'whatsapp-daily-tip', 'active',"
                          " 'm41-a-author')"), {"a": aid, "t": T1, "b": BA})
        for rid, key, status, attempt, err in (
                (root, f"m41-la-auto-{root}", "failed", 1, "VALIDATION_FAILED"),
                (retry, f"m41-la-auto-{root}:retry:1", "queued", 2, None),
                (held, f"m41-la-auto-{held}", "held", 1, "CLIENT_SPEND_LIMIT_EXCEEDED")):
            conn.execute(text(
                "INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger,"
                " idempotency_key, status, attempt, error_code, detail, created_by)"
                " VALUES (:r, :t, :b, :a, 1, 'manual', :k, :s, :n, :e,"
                " CAST(:d AS jsonb), 'm41-a-author')"),
                {"r": rid, "t": T1, "b": BA, "a": aid, "k": key, "s": status, "n": attempt, "e": err,
                 "d": '{"plan": {"pipeline": "whatsapp", "topic_hint": "Weekly risk tip"}}'})
    by = {i["content_id"]: i for i in _list(c, "a_author", automation_id=str(aid))["items"]}
    assert set(by) == {f"ar-{root}", f"ar-{held}"}, sorted(by)
    chain = by[f"ar-{root}"]
    assert chain["versions_count"] == 2 and chain["status"] == "planning" and chain["format"] == "whatsapp"
    assert chain["automation"]["name"] == "M41 weekly tips" and chain["automation"]["attempt"] == 2
    assert chain["origin"] == "automation" and chain["production_run_id"] is None
    h = by[f"ar-{held}"]
    assert h["status"] == "held" and h["status_reason"].startswith("CLIENT_SPEND_LIMIT_EXCEEDED: ")
    d = _item(c, "a_author", f"ar-{chain['content_id'][3:]}")
    assert [v["origin"] for v in d["versions"]] == ["automation", "retry"]
    assert [v["status"] for v in d["versions"]] == ["failed", "planning"]
    assert d["versions"][0]["status_reason"].startswith("VALIDATION_FAILED: ")
    assert d["script"] is None and d["assets"] == [] and d["links"]["automation"] == "/automations"
    assert c.get(U(f"/content/items/ar-{retry}"), headers=H("a_author")).status_code == 404  # never its own item
    hd = _item(c, "a_author", f"ar-{held}")
    assert hd["retry"]["retryable"] is True and hd["retry"]["attempt"] == 1 and hd["retry"]["max_attempts"] >= 2
    assert hd["actions"]["retry_automation"] == {"allowed": True, "reason": None, "run_id": str(held)}
    assert not _item(c, "a_viewer", f"ar-{held}")["actions"]["retry_automation"]["allowed"]
    assert not _item(c, "a_approver", f"ar-{held}")["actions"]["retry_automation"]["allowed"]
    assert c.get(U(f"/content/items/ar-{held}"), headers=H("b_author")).status_code == 404
    assert c.get(U(f"/content/items/ar-{held}"), headers=H("a2_editor")).status_code == 404
    assert {"id": str(aid), "label": "M41 weekly tips"} in _list(c, "a_author")["facets"]["automations"]


def test_the_short_reading_of_a_piece_says_the_same_as_the_full_one(env, runs, db, settings):
    """Mission 45: the list of what is on hold reads less of each piece, never something else."""
    from sqlalchemy import event

    from brain_nexus.core.authz import Principal
    from brain_nexus.core.content_items import ContentCenter
    from brain_nexus.core.contracts import Scope
    from brain_nexus.core.work_holds import WHY, holds

    center, seen = ContentCenter(db, settings), set()
    who = Principal(actor_id="m41-a-admin", roles=frozenset({"tenant_admin"}), human=True,
                    scope=Scope(tenant_id=T1, brand_id=None, property_id=None))
    items = _list(env, "a_admin")["items"]
    ids = [i["content_id"] for i in items]
    for brand in (None, BA, BA2):
        full, short = center.summaries(who, T1, ids, brand=brand), center.standing(who, T1, ids, brand=brand)
        assert short and short == {c: {k: full[c][k] for k in short[c]} for c in full}
        seen |= {x["status"] for x in short.values()}
    assert {"held", "awaiting_approval"} <= seen and any(i["origin"] == "automation" for i in items)
    asked: list[str] = []
    note = lambda _c, _cur, sql, *_a: asked.append(sql)  # noqa: E731
    counts = []
    event.listen(db.engine, "before_cursor_execute", note)
    try:
        for brand in (BA, None):
            asked.clear()
            out = holds(db, settings, who, brand_id=brand)
            counts.append(len(asked))
    finally:
        event.remove(db.engine, "before_cursor_execute", note)
    want = {i["content_id"] for i in items if i["status"] in WHY}
    assert {x["content_id"] for x in out["items"]} == want and out["total"] == len(want) and out["complete"] is True
    # one reading for all pieces of a client: more pieces, but at most the few questions of one brand more
    assert max(counts) < 40 and not any("provider_request_links" in q or "media_assets" in q for q in asked), counts


def test_nothing_was_published_and_no_real_provider_was_called(env, runs, admin_engine):
    with admin_engine.connect() as conn:
        q = lambda s: conn.execute(text(s), {"b": [BA, BA2, BB]}).scalar_one()  # noqa: E731
        assert q("SELECT count(*) FROM publish_records WHERE brand_id = ANY(:b)") == 0
        assert q("SELECT count(*) FROM publication_jobs WHERE brand_id = ANY(:b) AND NOT synthetic") == 0
        assert q("SELECT count(*) FROM provider_requests WHERE brand_id = ANY(:b) AND provider_id <> 'mock'") == 0
        assert q("SELECT count(*) FROM schedule_intents WHERE brand_id = ANY(:b)"
                 " AND publish_state <> 'NOT_PUBLISHED'") == 0
        assert q("SELECT count(*) FROM content_revisions WHERE brand_id = ANY(:b) AND NOT synthetic") == 0

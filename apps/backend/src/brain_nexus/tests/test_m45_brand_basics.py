"""Mission 45 (T16): what a brand still needs, its own colours in new pieces, and two clients side by side: one is suspended,
the other one goes on, and neither ever reads the other. API over a throwaway DB; everything is synthetic."""

from __future__ import annotations

import secrets
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.core import brand_basics
from brain_nexus.media.composer.brand import resolve_style
from brain_nexus.media.creative.palette import contrast
from brain_nexus.scenarios import inprocess

A, B = "m45bas", "m45bat"
TOK = {"padmin": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m45bas-padmin", "roles": ["platform_admin"], "tenant_id": "platform-operator", "human": True}}
for _cid in (A, B):
    for _k, _spec in {"admin": {"roles": ["tenant_admin"]}, "author": {"roles": ["brand_editor", "publisher"], "brand_id": f"{_cid}-one"},
                      "approver": {"roles": ["sandbox_approver"], "brand_id": f"{_cid}-one"},
                      "viewer": {"roles": ["client_viewer"], "brand_id": f"{_cid}-one"}}.items():
        TOK[f"{_cid}:{_k}"] = _t = secrets.token_urlsafe(32)
        TABLE[_t] = {"actor_id": f"{_cid}-{_k}", "tenant_id": _cid, "human": True, **_spec}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:700]}"
    return r.json()


def cl(cid: str) -> str:
    return f"/sandbox/v1/clients/{cid}"


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m45bas-runs")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


def _automation(c, cid: str) -> str:
    acc = ok(c.post("/sandbox/v1/accounts", headers=H(f"{cid}:admin"), json={
        "brand_id": f"{cid}-one", "platform": "whatsapp", "handle": f"{cid}-wa", "display_name": "Channel", "timezone": "UTC",
        "approved_formats": ["whatsapp_text"], "credential_ref": f"vault://bn/{cid}/wa"}), 201)
    aid = ok(c.post("/sandbox/v1/automations", headers=H(f"{cid}:author"), json={
        "brand_id": f"{cid}-one", "name": "Weekly", "template_id": "whatsapp_educational",
        "settings": {"account_ids": [acc["account_id"]], "topic_rotation": ["One topic", "Two topic"]}}), 201)["automation_id"]
    ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/validate", headers=H(f"{cid}:author")))
    ap = ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/approve", headers=H(f"{cid}:approver"), json={"note": "independent synthetic review"}))
    ok(c.post(f"/sandbox/v1/automations/{aid}/status", headers=H(f"{cid}:author"), json={"status": "active", "expected_version": ap["version"]}))
    return aid


@pytest.fixture(scope="module")
def world(c):
    for cid in (A, B):
        cr = ok(c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"M45 {cid} (synthetic)", "max_brands": 3, "max_automations": 5,
            "brands": [{"brand_id": f"{cid}-one", "name": "One"}]}), 201)
        ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                  json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
    return {}


def basics(c, cid: str = A, who: str = "admin") -> dict[str, dict]:
    r = ok(c.get(f"{cl(cid)}/brands/{cid}-one/basics", headers=H(f"{cid}:{who}")))
    out = {i["key"]: i for i in r["items"]}
    assert len(out) == len(r["items"]) and r["ready"] == sum(i["state"] == "set" for i in r["items"])
    return out


def save(c, cid: str = A, **settings):
    url = f"{cl(cid)}/brands/{cid}-one"
    v = ok(c.get(url, headers=H(f"{cid}:admin")))["version"]
    return c.patch(url, headers=H(f"{cid}:admin"), json={"expected_version": v, "settings": settings})


def briefs(c, seed: str) -> list[dict]:
    r = ok(c.post("/sandbox/v1/creative/lab/briefs", headers=H(f"{A}:author"), json={
        "seed": seed, "use_dna": False, "use_research": False,
        "items": [{"topic": "Inflation and your savings", "format_key": "social_static", "platform": "whatsapp"}]}))
    return r["briefs"]


def test_a_new_brand_says_what_is_open_and_what_applies_until_then(c, world):
    b = basics(c)
    assert {k for k, i in b.items() if i["state"] == "open"} == {"audience", "niche", "pillars", "strategy", "workflows", "schedule"}
    assert {k for k, i in b.items() if i["state"] == "standard"} == {"voice", "look", "approval", "logo", "presenter"}
    assert all(i["detail"] for i in b.values()) and basics(c, who="viewer") == b


def test_what_is_saved_is_what_it_shows_and_wrong_values_are_refused(c, world):
    for bad in ({"color_primary": "blue"}, {"color_text": "#12"}, {"color_primary": "#1234567"}, {"color_logo": "#112233"}):
        assert save(c, **bad).status_code == 422, bad
    ok(save(c, audience="People with a first job", tone="calm", content_pillars=["saving", "budgets"], approval_policy="dual_independent",
            color_primary="#0b5a3c", color_background="#FFFFFF"))
    b = basics(c)
    assert {k for k, i in b.items() if i["state"] == "set"} == {"audience", "voice", "pillars", "look", "approval"}
    assert "People with a first job" in b["audience"]["detail"] and "saving, budgets" in b["pillars"]["detail"]
    assert "Two different people" in b["approval"]["detail"] and "#0B5A3C" in b["look"]["detail"]
    ok(save(c, audience=""))
    assert basics(c)["audience"]["state"] == "open"  # taken back: open again, nothing is made up


def test_new_pieces_carry_the_brands_own_colours_and_stay_readable(c, world, db):
    with db.scoped(A, f"{A}-one") as conn:
        assert brand_basics.look(conn, A, f"{A}-one") == {"primary": "#0B5A3C", "background": "#FFFFFF"}
    ok(save(c, color_primary="", color_background=""))
    plain = briefs(c, "m45-look")[0]["visual"]["palette"]
    ok(save(c, color_primary="#0B5A3C", color_accent="#C2410C"))
    own = briefs(c, "m45-look-own")[0]["visual"]["palette"]
    assert own["primary"] != plain["primary"] and own["primary"].startswith("#")
    style = resolve_style(f"{A}-one", colours={"primary": "#0B5A3C", "text": "#EEEEEE", "background": "#FFFFFF"})
    assert style.palette["primary"] == "#0B5A3C" and contrast(style.palette["text"], "#FFFFFF") >= 4.5  # unreadable words are corrected
    assert style.findings and style.brand_approved is False  # choosing a colour approves nothing


def test_two_clients_side_by_side_and_one_is_suspended(c, world, db):
    runs = {cid: _automation(c, cid) for cid in (A, B)}
    assert basics(c)["workflows"]["state"] == "set" and "1 working" in basics(c)["workflows"]["detail"]
    for path in ("/brands/{o}-one/basics", "/launch", "/properties/{o}-one-main", "/properties/{o}-one-main/dry-run", "/export?what=properties"):
        r = c.get(cl(B) + path.format(o=B), headers=H(f"{A}:admin"))
        assert r.status_code in (403, 404) and "One" not in r.text, (path, r.text[:200])
    assert c.get(f"{cl(A)}/brands/{B}-one/basics", headers=H(f"{A}:admin")).status_code == 404  # the other brand under the own address
    before = basics(c, B)
    v = ok(c.get(cl(A), headers=H("padmin")))["version"]
    ok(c.post(f"/sandbox/v1/platform/clients/{A}/status", headers=H("padmin"), json={"status": "suspended", "reason": "test", "expected_version": v}))
    stopped = c.post(f"/sandbox/v1/automations/{runs[A]}/runs", headers=H(f"{A}:author"), json={"trigger": "manual"})
    assert (stopped.status_code, stopped.json()["error_code"]) == (403, "CLIENT_SUSPENDED")
    assert ok(c.post(f"/sandbox/v1/automations/{runs[B]}/runs", headers=H(f"{B}:author"), json={"trigger": "manual"}), 202)
    assert basics(c, B) == before
    assert basics(c)["voice"]["state"] == "set"  # a suspended client keeps its records and may still read them
    with db.scoped(B) as conn:
        assert conn.execute(text("SELECT count(*) FROM automation_runs WHERE automation_id=:a"), {"a": runs[B]}).scalar_one() == 1

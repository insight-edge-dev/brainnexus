"""The whole map of places (Mission 46, QA501-Q03-04): seven properties on seven platforms, each of the 49 places listed also when it is off, every
format checked against its platform, and a platform that is off refuses at every door. API over a throwaway database; all names are made up."""

from __future__ import annotations

import secrets
import uuid
from collections import Counter

import pytest
from sqlalchemy import text

from brain_nexus.core import places as PL
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Decision, PublishMode, PublishRequest, Route, Scope
from brain_nexus.core.properties import FORMATS
from brain_nexus.publishing.engine.registry import AdapterRegistry
from brain_nexus.publishing.gate import PublishGate
from brain_nexus.publishing.platforms.adapters import adapter_for
from brain_nexus.publishing.platforms.descriptors import DESCRIPTORS, PlatformDenied
from brain_nexus.scenarios import inprocess

A, B = "m46pl", "m46pm"
ONE, TWO = f"{A}-one", f"{A}-two"
CL = f"/sandbox/v1/clients/{A}"
OFF = [(p, f.key) for p in PL.PLATFORMS if DESCRIPTORS[p].state != "ENABLED_PLANNING" for f in PL.FORMATS_OF[p]]
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "admin", "boss", "two", "viewer", "other")}
TABLE = {TOK["padmin"]: {"actor_id": "m46pl-padmin", "roles": ["platform_admin"], "tenant_id": "platform-operator", "human": True},
         TOK["admin"]: {"actor_id": "m46pl-admin", "roles": ["tenant_admin"], "tenant_id": A, "human": True},
         TOK["boss"]: {"actor_id": "m46pl-boss", "roles": ["tenant_admin"], "tenant_id": A, "human": True},
         TOK["two"]: {"actor_id": "m46pl-two", "roles": ["brand_editor"], "tenant_id": A, "brand_id": TWO, "human": True},
         TOK["viewer"]: {"actor_id": "m46pl-viewer", "roles": ["client_viewer"], "tenant_id": A, "brand_id": ONE, "human": True},
         TOK["other"]: {"actor_id": "m46pm-admin", "roles": ["tenant_admin"], "tenant_id": B, "human": True}}


def H(who: str = "admin") -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m46-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:700]}"
    return r.json()


def no(r, status: int, code: str):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:700]
    return r.json()


# ---- the list of formats --------------------------------------------------------------------------------------------------------------
def test_every_format_has_a_platform_and_the_missing_ones_are_there():
    assert set(PL.FORMATS_OF) == set(PL.PLATFORMS) and len(PL.PLATFORMS) == 7
    assert set(FORMATS) == {f.key for p in PL.PLATFORMS for f in PL.FORMATS_OF[p]}
    assert {"poll", "thread", "story", "live", "community", "document"} <= set(FORMATS)
    for p, fs in PL.FORMATS_OF.items():
        assert len({f.key for f in fs}) == len(fs) and len({f.label for f in fs}) == len(fs), p
        assert all(PL.format_of(p, x).sent for f in fs for x in f.as_formats), p  # what goes out inside another one needs a sender there
        assert not (any(f.possible for f in fs) and PL.off_code(p)), p
    assert PL.KIND["google_seo"] == "search" and {k for p, k in PL.KIND.items() if p != "google_seo"} == {"posting"}
    assert (DESCRIPTORS["whatsapp"].planning_channel_count, DESCRIPTORS["youtube"].planning_channel_count) == (7, 3)  # the ten planned ones
    assert sum(DESCRIPTORS[p].planning_channel_count for p in PL.PLATFORMS) == 10


def test_what_is_called_sendable_is_what_the_senders_take():
    from brain_nexus.publishing.routes import ROUTES
    from brain_nexus.publishing.whatsapp.adapter import FORMAT

    assert [f.key for f in PL.FORMATS_OF["whatsapp"] if f.sent] == [FORMAT]
    assert [f.key for f in PL.FORMATS_OF["youtube"] if f.sent] == ["short_video", "long_video"]
    for p in ("telegram", "facebook"):
        assert {f.key for f in PL.FORMATS_OF[p] if f.sent} == set(ROUTES[p].formats)


@pytest.mark.parametrize(("platform", "fmt", "code"), [
    ("whatsapp", "thread", "FORMAT_NOT_OF_PLATFORM"), ("whatsapp", "long_video", "FORMAT_NOT_OF_PLATFORM"), ("youtube", "channel_update", "FORMAT_NOT_OF_PLATFORM"),
    ("youtube", "story", "FORMAT_NOT_OF_PLATFORM"), ("x", "article", "FORMAT_NOT_OF_PLATFORM"), ("google_seo", "text_post", "FORMAT_NOT_OF_PLATFORM"),
    ("facebook", "document", "FORMAT_NOT_OF_PLATFORM"), ("website", "article", "PLATFORM_UNKNOWN"), ("myspace", "poll", "PLATFORM_UNKNOWN")])
def test_a_format_of_another_platform_is_never_registered(platform, fmt, code):
    for on in (False, True):
        assert PL.refusal(platform, fmt, "publish", on)[:2] == (422, code)


def test_a_known_format_without_a_sender_can_be_listed_but_not_switched_on():
    for fmt in ("community", "live"):
        assert PL.refusal("youtube", fmt, "publish", False) is None
        assert PL.refusal("youtube", fmt, "publish", True)[:2] == (409, "NO_SENDER")
    for p in ("whatsapp", "youtube"):
        for f in PL.FORMATS_OF[p]:
            assert (PL.refusal(p, f.key, "publish", True) is None) is f.possible


# ---- off means off, at every door ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("platform", "fmt"), OFF)
def test_a_platform_that_is_off_refuses_every_format_at_every_door(platform, fmt, db, settings):
    assert PL.refusal(platform, fmt, "publish", True)[:2] == (409, "PLATFORM_DISABLED")
    reg, built = AdapterRegistry(), []
    for door in (lambda: reg.register(platform, lambda: built.append(1)), lambda: reg.resolve(platform), lambda: adapter_for(platform)):
        with pytest.raises(PlatformDenied) as e:
            door()
        assert e.value.code == "PLATFORM_DISABLED"
    reg._factories[platform] = lambda: built.append(1)  # even a sender that somebody put there by force is never reached
    with pytest.raises(PlatformDenied):
        reg.resolve(platform)
    assert not built and platform not in settings.platforms.in_planning_scope
    gate = PublishGate(db, settings)
    who = Principal(actor_id="m46-poster", roles=frozenset({"publisher"}), human=True, scope=Scope(tenant_id=A, brand_id=ONE, property_id=None))
    for mode in PublishMode:
        req = PublishRequest.model_construct(asset_sha256="a" * 64, approval_id=None, idempotency_key="k", mode=mode, destinations=(), author_id="x", evidence=None,
                                             route=Route(scope=Scope(tenant_id=A, brand_id=ONE, property_id=f"{ONE}-main"), platform=platform, account_id="acc", format=fmt))
        with db.scoped(A, ONE) as conn:
            for out in (gate._evaluate(conn, who, req), gate.open_manual_release(conn, who, req, uuid.uuid4())):
                assert (out.decision, out.reason) == (Decision.DENY, "PLATFORM_DISABLED")
    assert not gate.delivery.deliveries


# ---- the map ---------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, as_in_production):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m46pl-runs")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, TABLE) as client:
        for cid, brands in ((A, (ONE, TWO)), (B, (f"{B}-one",))):
            cr = ok(client.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
                "tenant_id": cid, "display_name": f"M46 {cid} (synthetic)", "max_brands": 4, "max_automations": 2,
                "brands": [{"brand_id": b, "name": b} for b in brands]}), 201)
            ok(client.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"), json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
        yield client
    mp.undo()


def the_map(c, who="admin", query="") -> dict:
    return ok(c.get(f"{CL}/places{query}", headers=H(who)))


def states(m: dict) -> dict[str, int]:
    return dict(Counter(x["state"] for x in m["cells"]))


def add(c, brand: str, name: str) -> str:
    return ok(c.post(f"{CL}/brands/{brand}/properties", headers=H(), json={"name": name}), 201)["property_id"]


def route(c, pid: str, **body):
    return c.put(f"{CL}/properties/{pid}/routes", headers=H(), json={"action": "publish", **body})


@pytest.fixture(scope="module")
def seven(c) -> list[str]:
    have = [p["property_id"] for p in the_map(c)["properties"]]
    have += [add(c, ONE if n % 2 else TWO, f"Page number {n}") for n in range(7 - len(have))]
    return have


def test_seven_properties_on_seven_platforms_are_49_places_also_when_everything_is_off(c, seven):
    m = the_map(c)
    assert (len(m["properties"]), len(m["platforms"]), len(m["cells"])) == (7, 7, 49)
    assert {(x["property_id"], x["platform"]) for x in m["cells"]} == {(p, q) for p in seven for q in PL.PLATFORMS}
    assert states(m) == {"PLATFORM_OFF": 35, "NO_ACCOUNT": 14}  # nothing is guessed: no account, no way out
    on = {p["platform"]: p for p in m["platforms"] if p["on"]}
    assert set(on) == {"whatsapp", "youtube"} and sum(p["planned"] for p in m["platforms"]) == 10
    for p in m["platforms"]:
        assert (p["why_off"] is None) is p["on"] and [f["key"] for f in p["formats"]] == [f.key for f in PL.FORMATS_OF[p["platform"]]]
        assert p["on"] or not any(f["possible"] for f in p["formats"])


def test_everybody_sees_the_places_of_the_own_brand_only(c, seven):
    all_of = the_map(c)
    for who, brand in (("two", TWO), ("viewer", ONE)):
        m = the_map(c, who)
        assert {p["brand_id"] for p in m["properties"]} == {brand} and len(m["cells"]) == 7 * len(m["properties"])
        assert 0 < len(m["properties"]) < len(all_of["properties"])
    assert {p["brand_id"] for p in the_map(c, query=f"?brand_id={TWO}")["properties"]} == {TWO}
    no(c.get(f"{CL}/places?brand_id={ONE}", headers=H("two")), 403, "SCOPE_DENIED")
    assert c.get(f"{CL}/places", headers=H("other")).status_code in (403, 404)


def test_one_way_out_shows_in_exactly_one_place_and_never_serves_two_properties(c, seven, admin_engine):
    one = [p["property_id"] for p in the_map(c)["properties"] if p["brand_id"] == ONE][:2]
    acc = ok(c.post("/sandbox/v1/accounts", headers=H(), json={"brand_id": ONE, "platform": "whatsapp", "handle": "m46pl-wa", "display_name": "Example channel",
                                                             "timezone": "UTC", "credential_ref": f"vault://bn/{A}/wa"}), 201)["account_id"]
    no(route(c, one[0], platform="whatsapp", account_id=acc, format="thread"), 422, "FORMAT_NOT_OF_PLATFORM")
    no(route(c, one[0], platform="youtube", account_id=acc, format="short_video"), 404, "ACCOUNT_NOT_FOUND")  # the account is on another platform
    for platform, fmt in OFF:
        no(route(c, one[0], platform=platform, account_id=acc, format=fmt, mode="manual"), 409, "PLATFORM_DISABLED")
        no(route(c, one[0], platform=platform, account_id=acc, format=fmt), 404, "ACCOUNT_NOT_FOUND")  # no account is guessed there either
    ok(route(c, one[0], platform="whatsapp", account_id=acc, format="channel_update"))
    ok(route(c, one[1], platform="whatsapp", account_id=acc, format="poll"))

    def cells(state):
        return {(x["property_id"], x["platform"]): [w["format"] for w in x["ways"]] for x in the_map(c)["cells"] if x["state"] == state}

    assert cells("OFF") == {(one[0], "whatsapp"): ["channel_update"], (one[1], "whatsapp"): ["poll"]}
    with admin_engine.begin() as cn:  # connected, and both permissions confirmed: test_m45_properties shows how people do that
        cn.execute(text("UPDATE social_accounts SET status='connected_synthetic' WHERE account_id=:a"), {"a": acc})
        cn.execute(text("UPDATE property_routes SET evidence_state='verified', evidence_ref='folder', evidence_by='m46pl-boss', evidence_at=now(), version=version+1"
                        " WHERE account_id=:a"), {"a": acc})
    ok(route(c, one[0], platform="whatsapp", account_id=acc, format="channel_update", mode="manual", expected_version=1))
    assert cells("MANUAL") == {(one[0], "whatsapp"): ["channel_update"]} and set(cells("OFF")) == {(one[1], "whatsapp")}
    # a poll goes out as a channel update: the same posts of the same account
    no(route(c, one[1], platform="whatsapp", account_id=acc, format="poll", mode="manual", expected_version=1), 409, "ROUTE_COLLISION")
    ok(route(c, one[0], platform="whatsapp", account_id=acc, format="channel_update", mode="off", expected_version=2))
    ok(route(c, one[1], platform="whatsapp", account_id=acc, format="poll", mode="manual", expected_version=1))
    assert states(the_map(c)) == {"PLATFORM_OFF": 35, "NO_ACCOUNT": 12, "OFF": 1, "MANUAL": 1}


def test_a_way_out_from_before_can_always_be_switched_off(c, seven, admin_engine):
    pid = seven[0]
    brand = next(p["brand_id"] for p in the_map(c)["properties"] if p["property_id"] == pid)
    acc = ok(c.post("/sandbox/v1/accounts", headers=H(), json={"brand_id": brand, "platform": "youtube", "handle": "m46pl-yt", "display_name": "Example videos",
                                                             "timezone": "UTC", "credential_ref": f"vault://bn/{A}/yt"}), 201)["account_id"]
    with admin_engine.begin() as cn:
        cn.execute(text("INSERT INTO property_routes (tenant_id, brand_id, property_id, platform, account_id, format, action, mode, evidence_state, evidence_ref,"
                        " evidence_by, evidence_at, created_by, updated_by) VALUES (:t, :b, :p, 'youtube', :a, 'carousel', 'publish', 'manual', 'verified', 'x', 'y', now(),"
                        " 'm46', 'm46')"), {"t": A, "b": brand, "p": pid, "a": acc})
    no(route(c, pid, platform="youtube", account_id=acc, format="carousel", mode="automatic", expected_version=0), 422, "FORMAT_NOT_OF_PLATFORM")
    got = ok(route(c, pid, platform="youtube", account_id=acc, format="carousel", mode="off", expected_version=0))
    assert [r["mode"] for r in got["routes"] if r["format"] == "carousel"] == ["off"]

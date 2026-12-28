"""Mission 45 (CA44-V4C24): own branding for resellers. A platform administrator records who one is, how the application looks for the people of
its clients and which client belongs to it; nothing is filled in. A client reads its own look only: proved through the application and once more
with the plain rules of the database. The logo is an approved one with a cleared right, and it is gone as soon as the right is."""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.contracts import utc_now_ms
from brain_nexus.infra import bootstrap
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m45_logo import picture

URL = "/sandbox/v1/platform/resellers"
ME, LOGO = "/sandbox/v1/portal/me", "/sandbox/v1/portal/look/preview"
WHY = "Agreed with the owner in a test"
TABLES = ("reseller_client_notes", "reseller_clients", "reseller_look_records", "reseller_looks", "resellers")


def clean(engine):
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        if c.execute(text("SELECT to_regclass('resellers')")).scalar() is not None:
            for t in TABLES:
                c.execute(text(f"DELETE FROM {t}"))


@pytest.fixture(scope="module")
def env(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("reseller-media")))
    w = S.world("m45resell", 4)  # the reseller's own account, two clients, and one that has nothing to do with it
    w.table[w.tok[f"{w.clients[2]}:viewer"]]["rostered"] = True  # what the team list says about this person counts, as behind a real sign-in
    clean(admin_engine)
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(w.table)))
    S.onboard(c, w)
    yield c, w
    clean(admin_engine)
    mp.undo()


@pytest.fixture(autouse=True)
def fresh(env, admin_engine):
    clean(admin_engine)


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:900]}"
    return r.json()


def refused(r, status, code):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:500]


def day(n=0):
    return (utc_now_ms().date() + timedelta(days=n)).isoformat()


def look_of(env, who):
    c, w = env
    return ok(c.get(ME, headers=w.h(who)))["look"]


def reseller(env, name="Fixture Agency", home=None):
    c, w = env
    return ok(c.post(URL, headers=w.h("padmin1"), json={"name": name, "home_tenant_id": home, "note": WHY}), 201)["resellers"][-1]["reseller_id"]


def paint(env, rid, code=201, **kw):
    c, w = env
    return c.post(f"{URL}/{rid}/looks", headers=w.h("padmin1"), json={"shown_name": "Fixture Agency", "expected_version": 0, "note": WHY, **kw})


def give(env, rid, tenant, **kw):
    c, w = env
    return c.post(f"{URL}/{rid}/clients", headers=w.h("padmin1"), json={"tenant_id": tenant, "starts_on": day(), "note": WHY, **kw})


def logo(env, home, ink="#F2F6FA"):
    """An approved logo with a cleared right, made by three people of the reseller's own account."""
    c, w = env
    b = f"{home}-one"
    r = ok(c.post("/sandbox/v1/creative/references/logo", headers={**w.h(f"{b}:editor"), "content-type": "application/octet-stream"}, content=picture(ink=ink),
                  params={"brand_id": b, "rights": "own", "rights_confirmed": "true"}), 201)
    return b, r["reference_id"], r["asset_sha256"]


def rights(env, home, b, sha, decision="CLEARED"):
    c, w = env
    more = {"uses": ["whatsapp"], "evidence_ref": "vault:rights/m45resell", "licensor": "the agency"} if decision == "CLEARED" else {}
    return ok(c.post(f"/sandbox/v1/creative/assets/{sha}/rights", headers=w.h(f"{home}:approver"), json={
        "brand_id": b, "decision": decision, "reason": "own picture of the agency", **more}))


def test_nothing_is_filled_in_and_only_an_administrator_of_the_platform_records(env, admin_engine):
    c, w = env
    a = w.clients[0]
    with admin_engine.connect() as conn:
        assert [conn.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in TABLES] == [0] * 5
    board = ok(c.get(URL, headers=w.h("padmin1")))
    assert board["resellers"] == [] and set(w.clients) <= {x["tenant_id"] for x in board["clients"]}
    assert look_of(env, "padmin1") is None and look_of(env, f"{a}:admin1") is None and look_of(env, f"{a}:viewer") is None
    assert c.get(LOGO, headers=w.h(f"{a}:viewer")).status_code == 404
    for who in ("pbot", f"{a}:admin1", f"{a}:viewer"):  # a program, a client's administrator, a reader
        assert c.get(URL, headers=w.h(who)).status_code == 403
        assert c.post(URL, headers=w.h(who), json={"name": "Mine", "note": WHY}).status_code == 403


def test_the_people_of_an_assigned_client_see_the_name_and_colours_and_nobody_else_does(env):
    c, w = env
    _home, one, two, other = w.clients
    rid = reseller(env)
    ok(paint(env, rid, button_colour="#F2C14E", accent_colour="#F2C14E", sender_name="Fixture Agency", sender_address="hello@agency.example"), 201)
    assert look_of(env, f"{one}:admin1") is None  # a look alone changes nothing for anybody
    ok(give(env, rid, one), 201)
    ok(give(env, rid, two, starts_on=day(3)), 201)
    want = {"name": "Fixture Agency", "button_colour": "#f2c14e", "accent_colour": "#f2c14e", "logo": None}
    assert look_of(env, f"{one}:admin1") == want == look_of(env, f"{one}-two:viewer")
    for who in (f"{two}:admin1", f"{other}:admin1", "padmin1"):  # starts later, not assigned, the platform's own team
        assert look_of(env, who) is None
    me = json.dumps(ok(c.get(ME, headers=w.h(f"{one}:admin1"))))
    assert not [x for x in (rid, two, other, _home, "agency.example", WHY) if x in me]  # no trace of anybody else, and not of the sender
    r = ok(c.get(URL, headers=w.h("padmin2")))["resellers"][0]
    assert r["look"]["sender_address"] == "hello@agency.example"
    assert {(x["tenant_id"], x["state"]) for x in r["clients"]} == {(one, "in_force"), (two, "planned")}
    # ended: at once as before, and the record stays with the person and the reason
    aid = next(x["assignment_id"] for x in r["clients"] if x["tenant_id"] == one)
    end = f"{URL}/{rid}/clients/{aid}/end"
    ended = ok(c.post(end, headers=w.h("padmin2"), json={"note": "The contract has ended"}))["resellers"][0]["clients"]
    x = next(x for x in ended if x["assignment_id"] == aid)
    assert (x["state"], x["ended_by"], x["ended_because"]) == ("ended", w.table[w.tok["padmin2"]]["actor_id"], "The contract has ended")
    assert look_of(env, f"{one}:admin1") is None
    refused(c.post(end, headers=w.h("padmin2"), json={"note": "The contract has ended"}), 409, "RESELLER_CLIENT_ENDED")


def test_a_client_has_one_reseller_at_a_time_and_a_look_is_not_overwritten_by_an_old_page(env):
    c, w = env
    one = w.clients[1]
    first, second = reseller(env), reseller(env, "Second Agency")
    refused(c.post(URL, headers=w.h("padmin1"), json={"name": " fixture agency ", "note": WHY}), 409, "RESELLER_NAME_TAKEN")
    ok(give(env, first, one, ends_on=day(5)), 201)
    refused(give(env, second, one, starts_on=day(5)), 409, "CLIENT_HAS_RESELLER")
    ok(give(env, second, one, starts_on=day(6)), 201)  # the day after the last one
    refused(give(env, first, one, starts_on=day(-9), ends_on=day(-1)), 422, "VALIDATION_FAILED")
    assert give(env, first, operator_tenant()).status_code == 404 == give(env, first, "nobody").status_code
    ok(paint(env, first), 201)
    refused(paint(env, first), 409, "RESELLER_LOOK_MOVED_ON")
    ok(paint(env, first, expected_version=1, shown_name="New Name"), 201)
    assert look_of(env, f"{one}:admin1")["name"] == "New Name"


def test_a_colour_nobody_can_read_and_the_name_of_another_client_are_refused(env):
    c, w = env
    home = w.clients[0]
    rid = reseller(env, home=home)
    refused(paint(env, rid, button_colour="#101010"), 422, "LOOK_COLOUR_NOT_READABLE")
    refused(paint(env, rid, accent_colour="#203080"), 422, "LOOK_COLOUR_NOT_READABLE")
    names = {x["tenant_id"]: x["name"] for x in ok(c.get(URL, headers=w.h("padmin1")))["clients"]}
    with_name = {t: names[t][:40].strip() for t in w.clients}
    if with_name[w.clients[1]] == names[w.clients[1]]:
        refused(paint(env, rid, shown_name=names[w.clients[1]]), 422, "LOOK_NAMES_ANOTHER_CLIENT")
    refused(paint(env, rid, sender_name=names[w.clients[1]]), 422, "LOOK_NAMES_ANOTHER_CLIENT")
    assert paint(env, rid, sender_address="not an address").status_code == 422
    assert ok(c.get(URL, headers=w.h("padmin1")))["resellers"][0]["look"] is None


def test_the_logo_is_approved_and_cleared_and_goes_with_its_right(env):
    c, w = env
    home, one, _two, other = w.clients
    rid, b_other = reseller(env, home=home), f"{other}-one"
    b, ref, sha = logo(env, home)
    pick = {"brand_id": b, "reference_id": ref}

    def offered():
        return {x["reference_id"]: x["held_because"] for x in ok(c.get(f"{URL}/{rid}/logos", headers=w.h("padmin1")))["logos"]}

    assert offered() == {ref: "waits for a decision"}
    refused(paint(env, rid, logo=pick), 422, "LOOK_LOGO_NOT_CLEARED")
    ok(c.post(f"/sandbox/v1/creative/references/{ref}/decision", headers=w.h(f"{home}:approver"), json={"brand_id": b, "verdict": "approved", "reason": "our logo"}))
    assert offered() == {ref: "the right to use this file is not cleared"}
    refused(paint(env, rid, logo=pick), 422, "LOOK_LOGO_NOT_CLEARED")
    rights(env, home, b, sha)
    assert offered() == {ref: None}
    # a logo of somebody else is not found, whoever names it
    _b, foreign, _s = logo(env, other)
    assert paint(env, rid, logo={"brand_id": b_other, "reference_id": foreign}).status_code == 404
    ok(paint(env, rid, logo=pick), 201)
    ok(give(env, rid, one), 201)
    got = look_of(env, f"{one}:viewer")
    assert got["logo"] == {"version": 1, "on_dark": True}
    r = c.get(LOGO, headers=w.h(f"{one}:viewer"))
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG" and r.headers["cache-control"] == "private, no-store"
    assert not [x for x in (home, b, ref) if x in str(r.headers)]
    assert c.get(LOGO, headers=w.h(f"{other}:viewer")).status_code == 404 == c.get(LOGO, headers=w.h("padmin1")).status_code
    # the way to the file itself stays closed to the client
    assert c.get(f"/sandbox/v1/creative/assets/{sha}/preview", headers=w.h(f"{one}-one:editor"), params={"brand_id": b}).status_code in (403, 404)
    # the right is taken back: the name stands alone at once, and the administrator reads why
    rights(env, home, b, sha, "REVOKED")
    assert look_of(env, f"{one}:viewer") == {**got, "logo": None}
    assert c.get(LOGO, headers=w.h(f"{one}:viewer")).status_code == 404
    assert ok(c.get(URL, headers=w.h("padmin1")))["resellers"][0]["look"]["logo"]["held_because"] == "the right to use this file is not cleared"


def test_a_person_with_chosen_brands_sees_the_same_logo_as_everybody_else(env):
    c, w = env
    home, _one, two, _other = w.clients
    b, ref, sha = logo(env, home, ink="#EAF0F6")  # another file than in the test before
    ok(c.post(f"/sandbox/v1/creative/references/{ref}/decision", headers=w.h(f"{home}:approver"), json={"brand_id": b, "verdict": "approved", "reason": "our logo"}))
    rights(env, home, b, sha)
    rid = reseller(env, home=home)
    ok(paint(env, rid, logo={"brand_id": b, "reference_id": ref}), 201)
    ok(give(env, rid, two), 201)
    who, team = f"{two}:viewer", f"/sandbox/v1/clients/{two}/team"
    ok(c.post(team, headers=w.h(f"{two}:admin1"), json={"actor_id": f"{two}-viewer", "display_name": "Reader", "roles": ["client_viewer"], "choose_access": True}), 201)
    v = ok(c.get(f"{team}/{two}-viewer/access", headers=w.h(f"{two}:admin1")))["version"]
    ok(c.put(f"{team}/{two}-viewer/access", headers=w.h(f"{two}:admin1"), json={
        "expected_version": v, "reason": "only this brand", "grants": [{"brand_id": f"{two}-one", "role": "viewer"}]}))
    assert look_of(env, who) == look_of(env, f"{two}:admin1") and look_of(env, who)["logo"] == {"version": 1, "on_dark": True}
    r = c.get(LOGO, headers=w.h(who))
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert ok(c.get(ME, headers=w.h(who)))["brand_id"] == f"{two}-one"  # the choice is in force
    # the look opens nothing: the brand assets of the agency stay closed, and so does the other brand of the own client
    assert c.get("/sandbox/v1/creative/references", headers=w.h(who), params={"brand_id": b}).status_code in (403, 404)
    assert c.get("/sandbox/v1/creative/references", headers=w.h(who), params={"brand_id": f"{two}-two"}).status_code in (403, 404)


def test_an_assignment_opens_no_data_of_the_client_to_the_reseller(env):
    c, w = env
    home, one = w.clients[:2]
    ok(give(env, reseller(env, home=home), one), 201)
    boss = w.h(f"{home}:admin1")
    assert c.get(f"/sandbox/v1/platform/clients/{one}", headers=boss).status_code in (403, 404)
    assert c.get("/sandbox/v1/content/items", headers=boss, params={"tenant_id": one}).status_code in (403, 404)


def test_the_database_itself_shows_a_client_only_its_own_reseller_and_lets_nobody_else_write(env, db):
    c, w = env
    _home, one, two, other = w.clients
    mine, theirs = reseller(env), reseller(env, "Second Agency")
    for rid, t in ((mine, one), (theirs, two)):
        ok(paint(env, rid, shown_name=f"Agency of {rid[:4]}"), 201)
        ok(give(env, rid, t), 201)

    def seen(tenant):
        with db.scoped(tenant) as conn:
            return {t: {str(x) for x in conn.execute(text(f"SELECT {'assignment_id' if t == 'reseller_client_notes' else 'reseller_id'} FROM {t}")).scalars()} for t in TABLES}

    nothing = {t: set() for t in TABLES}
    assert seen(one) == {**nothing, "reseller_clients": {mine}, "reseller_looks": {mine}}
    assert seen(two) == {**nothing, "reseller_clients": {theirs}, "reseller_looks": {theirs}}
    assert seen(other) == nothing
    assert seen(operator_tenant())["resellers"] == {mine, theirs}
    row = "INSERT INTO reseller_clients (tenant_id, client_tenant_id, reseller_id, starts_on) VALUES (:t, :c, :r, current_date)"
    for claim, admin in ((one, "on"), (operator_tenant(), "")):  # a client, even with the word of an administrator; the operator without it
        with pytest.raises(DBAPIError, match="row-level security"), db.scoped(claim) as conn:
            conn.execute(text("SELECT set_config('app.platform_admin', :a, true)"), {"a": admin})
            conn.execute(text(row), {"t": operator_tenant(), "c": other, "r": mine})
    with db.scoped(one) as conn:  # the client cannot end it either: no row is touched
        assert conn.execute(text("UPDATE reseller_clients SET ended_at = now()")).rowcount == 0
    for sql in ("UPDATE reseller_looks SET shown_name = 'other'", "DELETE FROM reseller_clients", "UPDATE reseller_clients SET starts_on = current_date"):
        with pytest.raises(DBAPIError, match="permission denied"), db.scoped(operator_tenant()) as conn:
            conn.execute(text("SELECT set_config('app.platform_admin', 'on', true)"))
            conn.execute(text(sql))


def test_the_way_back_is_refused_while_a_reseller_is_recorded(env, settings, admin_engine):
    drop_m44_rows(admin_engine)
    reseller(env)
    with pytest.raises(DBAPIError, match="RESELLERS_PRESENT"):
        _alembic("downgrade", "0111_resellers-1")
    clean(admin_engine)
    try:
        _alembic("downgrade", "0111_resellers-1")
        with admin_engine.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('resellers'), to_regproc('reseller_client_rules')")).one() == (None, None)
            assert conn.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name LIKE 'reseller%'")).scalar() == 0
        _alembic("upgrade", "0111_resellers")
        with admin_engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name LIKE 'reseller%' AND rule = 'KEEP'")).scalar() == 5
            assert conn.execute(text("SELECT count(*) FROM resellers")).scalar() == 0
    finally:
        bootstrap.migrate(settings)
    assert uuid.UUID(reseller(env))

"""Mission 45 (T17, T42): a person works with chosen brands or single properties of a client. API over a throwaway DB.

The person's token is judged by the client's team list on every request, exactly like a session (``rostered``). Everything is
synthetic."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import access_grants, work_people
from brain_nexus.scenarios import inprocess

OP, A, B = "platform-operator", "m45x", "m45y"
ONE, TWO, THREE = f"{A}-one", f"{A}-two", f"{A}-three"
PEOPLE = {"pat": ["brand_editor", "publisher"], "kim": ["client_viewer"], "sam": ["sandbox_approver", "brand_editor"]}
# accounts somebody made for the client that nobody entered in its team list
NO_ENTRY = {"ned": {"roles": ["brand_editor", "publisher"]}, "nil": {"roles": ["client_viewer"]}, "noor": {"roles": ["tenant_admin"]},
            "nia": {"roles": ["brand_editor"], "brand_id": f"{A}-one"}}
TOK: dict[str, str] = {"padmin": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m45x-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True}}
for _cid in (A, B):
    for _k, _spec in {"admin": {"roles": ["tenant_admin"]}, "boss": {"roles": ["tenant_admin"]},
                      **{n: {"roles": r, "rostered": True} for n, r in PEOPLE.items()},
                      **{n: {**s, "rostered": True} for n, s in NO_ENTRY.items() if _cid == A}}.items():
        TOK[f"{_cid}:{_k}"] = _t = secrets.token_urlsafe(32)
        TABLE[_t] = {"actor_id": f"{_cid}-{_k}", "tenant_id": _cid, "human": True, **_spec}
CL = f"/sandbox/v1/clients/{A}"


def H(who: str, brand: str | None = None, prop: str | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {TOK[who if ':' in who or who == 'padmin' else f'{A}:{who}']}", "Idempotency-Key": f"m45-{uuid.uuid4()}"}
    return {**h, **({"X-BN-Brand": brand} if brand else {}), **({"X-BN-Property": prop} if prop else {})}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:600]}"
    return r.json()


def no(r, status: int, code: str):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:600]
    return r.json()


@pytest.fixture(scope="module", autouse=True)
def no_neighbouring_page_left(admin_engine):
    """The guard of 0104 asks before those of the older migrations; what this file made does not stand in the way of their own tests."""
    yield
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE properties SET kind = 'generic' WHERE kind = 'adjacent'"))


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m45x-runs")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def world(c, admin_engine):
    for cid in (A, B):
        cr = ok(c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"M45 {cid} (synthetic)", "max_brands": 9, "max_automations": 9,
            "brands": [{"brand_id": f"{cid}-{n}", "name": n.title()} for n in ("one", "two", "three")]}), 201)
        ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                  json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
        for n, roles in PEOPLE.items():
            m = ok(c.post(f"/sandbox/v1/clients/{cid}/team", headers=H(f"{cid}:admin"), json={
                "actor_id": f"{cid}-{n}", "display_name": n.title(), "roles": roles, "choose_access": True}), 201)
            assert m["access_mode"] == "selected" and m["include_new_brands"] is False
    with admin_engine.begin() as conn:  # one open approval per brand: what totals and lists are made of
        for b in (ONE, TWO, THREE):
            conn.execute(text(
                "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id, risk_class,"
                " level, decision, source, synthetic) VALUES (:a, :t, :b, :p, 'M45 piece', :h, 'm45x-author', 'standard',"
                " 'sandbox_review', 'PENDING', 'SYNTHETIC', true)"),
                {"a": uuid.uuid4(), "t": A, "b": b, "p": f"{b}-main", "h": secrets.token_hex(32)})


def access(c, who: str) -> dict:
    return ok(c.get(f"{CL}/team/{A}-{who}/access", headers=H("admin")))


def give(c, who: str, *grants, code=200, by="admin", **over):
    body = {"expected_version": access(c, who)["version"], "reason": "agreed with the client",
            "grants": [{"brand_id": g[0], "role": g[1], **(g[2] if len(g) > 2 else {})} for g in grants], **over}
    r = c.put(f"{CL}/team/{A}-{who}/access", headers=H(by), json=body)
    return ok(r) if code == 200 else r


def brands_seen(c, who: str) -> set[str]:
    return {b["brand_id"] for b in ok(c.get(f"{CL}/launch", headers=H(who)))["brands"]}


# ---- nothing by default ----------------------------------------------------------------------------------------------
def test_a_new_person_with_chosen_access_sees_nothing_until_somebody_gives_it(c, world):
    for path in (f"{CL}/launch", f"{CL}/properties", "/sandbox/v1/approvals", "/sandbox/v1/content/items", f"{CL}/analytics"):
        no(c.get(path, headers=H("pat")), 403, "ACCESS_NONE")


def test_an_account_that_is_not_in_the_team_list_has_no_more_than_chosen_access(c, world):
    for who in ("ned", "nil"):  # for the whole client, but no administrator: nobody has chosen a brand for them
        for path in (f"{CL}/launch", f"{CL}/properties", "/sandbox/v1/approvals", "/sandbox/v1/content/items", "/sandbox/v1/accounts",
                     f"{CL}/analytics", f"{CL}/export?what=content", f"{CL}/brands/{ONE}", "/sandbox/v1/automations", "/sandbox/v1/context"):
            no(c.get(path, headers=H(who)), 403, "ACCESS_NONE")
            no(c.get(path, headers=H(who, ONE)), 403, "ACCESS_NONE")  # naming a brand opens none
        no(c.post(f"{CL}/brands/{ONE}/properties", headers=H(who, ONE), json={"name": "Another page"}), 403, "ACCESS_NONE")
    assert brands_seen(c, "noor") == {ONE, TWO, THREE}  # an administrator works for the whole client, as in the list
    assert brands_seen(c, "nia") == {ONE}  # an account for one brand works for that brand and no other
    no(c.get(f"{CL}/brands/{TWO}", headers=H("nia")), 403, "SCOPE_DENIED")
    # entered in the team list, the person sees what is chosen there
    ok(c.post(f"{CL}/team", headers=H("admin"), json={"actor_id": f"{A}-ned", "display_name": "Ned", "roles": NO_ENTRY["ned"]["roles"], "choose_access": True}), 201)
    no(c.get(f"{CL}/launch", headers=H("ned")), 403, "ACCESS_NONE")
    give(c, "ned", (TWO, "viewer"))
    assert brands_seen(c, "ned") == {TWO}


def test_background_work_and_the_list_of_people_follow_the_same_rule(world, db, admin_engine):
    people_ = {"wide": (None, ["brand_editor"], True), "head": (None, ["tenant_admin"], True), "one": (ONE, ["brand_editor"], True),
               "gone": (ONE, ["brand_editor"], False)}
    with admin_engine.begin() as conn:
        for n, (brand, roles, active) in people_.items():
            conn.execute(text("WITH u AS (INSERT INTO users (issuer, subject) VALUES ('https://m45x.example', :a) RETURNING user_id) INSERT INTO"
                              " tenant_memberships (user_id, tenant_id, brand_id, actor_id, roles, kind, human, created_by, active, revoked_at)"
                              " SELECT user_id, :t, :b, :a, :r, 'internal', true, 'm45x', :on, CASE WHEN :on THEN NULL ELSE now() END FROM u"),
                         {"a": f"{A}-m-{n}", "t": A, "b": brand, "r": roles, "on": active})
    with db.scoped(A) as conn:
        may = {(n, b): access_grants.still_has_brand(conn, A, f"{A}-m-{n}", b) for n in people_ for b in (ONE, TWO)}
        assert {k for k, v in may.items() if v} == {("head", ONE), ("head", TWO), ("one", ONE)}
        assert access_grants.still_has_brand(conn, A, "system:clock", ONE)  # no person, no account: not limited here
        names = {b: {x["actor_id"] for x in work_people.people(conn, A, b, frozenset({"brand_editor", "tenant_admin"}))} for b in (ONE, TWO)}
    mine = {f"{A}-m-{n}" for n in people_}
    assert (names[ONE] & mine, names[TWO] & mine) == ({f"{A}-m-head", f"{A}-m-one"}, {f"{A}-m-head"})


def test_a_subset_is_all_the_person_can_open_list_count_and_download(c, world):
    give(c, "pat", (ONE, "editor"), (TWO, "analyst"))
    assert brands_seen(c, "pat") == {ONE, TWO} and brands_seen(c, "admin") == {ONE, TWO, THREE}
    props = ok(c.get(f"{CL}/properties", headers=H("pat")))
    assert {p["brand_id"] for p in props["items"]} == {ONE, TWO} and props["total"] == 2
    # by address, with the brand in the path, the query or the page's header
    no(c.get(f"{CL}/brands/{THREE}", headers=H("pat")), 403, "SCOPE_DENIED")
    no(c.get(f"{CL}/properties?brand_id={THREE}", headers=H("pat")), 403, "SCOPE_DENIED")
    no(c.get(f"{CL}/properties/{THREE}-main", headers=H("pat")), 404, "PROPERTY_NOT_FOUND")
    no(c.get(f"{CL}/properties/{THREE}-main", headers=H("pat", ONE)), 404, "PROPERTY_NOT_FOUND")
    assert c.get(f"/sandbox/v1/content/items?brand_id={THREE}", headers=H("pat")).status_code == 403
    ok(c.get(f"{CL}/properties/{ONE}-main", headers=H("pat")))
    # lists and totals: the third brand is not counted either
    ap = ok(c.get("/sandbox/v1/approvals", headers=H("pat")))["items"]
    assert {a["brand_id"] for a in ap if a.get("brand_id")} <= {ONE, TWO} and THREE not in str(ap)
    assert {(a["brand_id"], a["brand_name"]) for a in ap} == {(ONE, "One"), (TWO, "Two")} and all(a["property_name"] for a in ap)
    fig = ok(c.get(f"{CL}/analytics", headers=H("pat")))
    assert {b["brand_id"] for b in fig["brands"]} == {ONE, TWO} and fig["totals"]["approvals_pending"] == 2
    assert ok(c.get(f"{CL}/analytics", headers=H("admin")))["totals"]["approvals_pending"] == 3
    # the download holds the same, and is recorded
    r = c.get(f"{CL}/export?what=figures", headers=H("pat"))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    assert "Three" not in r.text and "One" in r.text and "Two" in r.text
    no(c.get(f"{CL}/export?what=content&brand_id={THREE}", headers=H("pat")), 403, "SCOPE_DENIED")
    assert "Three" not in c.get(f"{CL}/export?what=properties", headers=H("pat")).text
    # figures of the whole client stay out of a part of it
    u = ok(c.get(f"{CL}/usage", headers=H("pat")))
    assert u["spend_limit_microcredits"] is None and u["credit_allocation_microcredits"] is None and u["limits_withheld"] is True
    assert ok(c.get(f"{CL}/usage", headers=H("admin")))["limits_withheld"] is False


def test_every_role_does_only_its_own_things(c, world):
    give(c, "pat", (ONE, "editor"), (TWO, "viewer"))
    new = {"url": "https://example.com/start", "label": "Start", "purpose": "website"}
    ok(c.post(f"{CL}/properties/{ONE}-main/destinations", headers=H("pat", ONE), json=new), 201)
    # a viewer of the second brand proposes nothing there, whatever the page says is open
    no(c.post(f"{CL}/properties/{TWO}-main/destinations", headers=H("pat", TWO), json=new), 403, "FORBIDDEN")
    no(c.post(f"{CL}/properties/{TWO}-main/destinations", headers=H("pat", ONE), json=new), 403, "FORBIDDEN")
    no(c.post(f"{CL}/properties/{THREE}-main/destinations", headers=H("pat", THREE), json=new), 403, "SCOPE_DENIED")
    # the address names a record: its brand counts, also when the page says nothing
    ok(c.post(f"{CL}/properties/{ONE}-main/destinations", headers=H("pat"), json={**new, "url": "https://example.com/two"}), 201)
    acc = {"brand_id": ONE, "platform": "whatsapp", "handle": "m45x-wa", "display_name": "x", "timezone": "UTC",
           "approved_formats": ["whatsapp_text"], "credential_ref": f"vault://bn/{A}/wa"}
    no(c.post("/sandbox/v1/accounts", headers=H("pat"), json=acc), 422, "BRAND_REQUIRED")
    assert c.post("/sandbox/v1/accounts", headers=H("pat", ONE), json={**acc, "brand_id": TWO}).status_code == 403
    # looking only: no figures and no files
    no(c.get(f"{CL}/analytics?brand_id={TWO}", headers=H("pat", TWO)), 403, "ANALYST_REQUIRED")
    no(c.get(f"{CL}/export?what=properties&brand_id={TWO}", headers=H("pat", TWO)), 403, "ANALYST_REQUIRED")
    no(c.get(f"{CL}/usage", headers=H("pat", TWO)), 403, "ANALYST_REQUIRED")
    # nobody of them administers anything
    assert c.put(f"{CL}/team/{A}-kim/access", headers=H("pat", ONE), json={}).status_code in (403, 422)
    no(c.get(f"{CL}/team/{A}-kim/access", headers=H("pat", ONE)), 403, "CLIENT_ADMIN_REQUIRED")
    assert ok(c.get(f"{CL}/team/{A}-pat/access", headers=H("pat", ONE)))["access_mode"] == "selected"  # own access: yes


def test_a_single_property_is_less_than_its_brand(c, world):
    second = ok(c.post(f"{CL}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Second page", "kind": "generic"}), 201)["property_id"]
    give(c, "sam", (ONE, "approver", {"property_id": f"{ONE}-main"}))
    assert [p["property_id"] for p in ok(c.get(f"{CL}/properties", headers=H("sam")))["items"]] == [f"{ONE}-main"]
    no(c.get(f"{CL}/properties/{second}", headers=H("sam")), 403, "SCOPE_DENIED")
    no(c.get(f"{CL}/properties", headers=H("sam", ONE, second)), 403, "SCOPE_DENIED")
    assert brands_seen(c, "sam") == {ONE}
    no(c.post(f"{CL}/properties/{ONE}-main/destinations", headers=H("sam", ONE), json={
        "url": "https://example.com/x", "label": "X", "purpose": "other"}), 403, "PROPERTY_ACCESS_ONLY")
    no(give(c, "sam", (ONE, "editor", {"property_id": f"{ONE}-main"}), code=0), 422, "PROPERTY_ROLE_NOT_ALLOWED")
    no(give(c, "sam", (TWO, "viewer", {"property_id": f"{ONE}-main"}), code=0), 404, "NOT_FOUND")
    no(give(c, "sam", (ONE, "viewer"), (ONE, "viewer", {"property_id": f"{ONE}-main"}), code=0), 422, "VALIDATION_FAILED")
    # a page about a neighbouring subject (TR01-01) is given on its own like every other one
    near = ok(c.post(f"{CL}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Near by", "kind": "adjacent"}), 201)["property_id"]
    give(c, "sam", (ONE, "viewer", {"property_id": near}))
    assert [(p["property_id"], p["kind"]) for p in ok(c.get(f"{CL}/properties", headers=H("sam")))["items"]] == [(near, "adjacent")]
    no(c.get(f"{CL}/properties/{ONE}-main", headers=H("sam")), 403, "SCOPE_DENIED")


def test_an_approver_counts_only_where_their_access_is(c, world):
    """Mission 46: one approval of the first page of each brand is open. Sam decides the team's only approvals."""
    other = ok(c.post(f"{CL}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Quiet page", "kind": "generic"}), 201)["property_id"]
    told = lambda who="admin": ok(c.get("/sandbox/v1/approvals?limit=100", headers=H(who)))["deciding"]["people"]  # noqa: E731
    give(c, "sam", (ONE, "approver"))
    whole = told()
    give(c, "sam", (ONE, "approver", {"property_id": other}))  # nothing of this page waits
    assert told() == whole - 1
    give(c, "sam", (ONE, "viewer", {"property_id": f"{ONE}-main"}))  # reads it, decides nothing
    assert told() == whole - 1
    give(c, "sam", (ONE, "approver", {"property_id": f"{ONE}-main"}))
    assert told() == whole
    assert told("sam") is None  # with chosen access they do not see the whole team: no number instead of a wrong one


# ---- end and withdrawal ----------------------------------------------------------------------------------------------
def test_a_withdrawal_counts_from_the_next_request_of_the_open_session(c, world, db):
    now = give(c, "pat", (ONE, "editor"), (TWO, "editor"))
    ok(c.get(f"{CL}/brands/{TWO}", headers=H("pat")))
    with db.scoped(A) as conn:
        assert access_grants.still_has_brand(conn, A, f"{A}-pat", TWO)
    two = next(g for g in now["grants"] if g["brand_id"] == TWO and g["state"] == "active")
    out = ok(c.post(f"{CL}/team/{A}-pat/access/{two['grant_id']}/withdraw", headers=H("admin"), json={"reason": "left the project"}))
    assert next(g for g in out["grants"] if g["grant_id"] == two["grant_id"])["state"] == "withdrawn"
    no(c.get(f"{CL}/brands/{TWO}", headers=H("pat")), 403, "SCOPE_DENIED")
    assert brands_seen(c, "pat") == {ONE}
    with db.scoped(A) as conn:  # work this person started stops too
        assert not access_grants.still_has_brand(conn, A, f"{A}-pat", TWO)
        assert access_grants.still_has_brand(conn, A, f"{A}-pat", ONE)
    # the page still names the brand that was withdrawn: a list falls back to what is left, a change is refused
    assert {p["brand_id"] for p in ok(c.get(f"{CL}/properties", headers=H("pat", TWO)))["items"]} == {ONE}
    no(c.post(f"{CL}/properties/{TWO}-main/destinations", headers=H("pat", TWO), json={
        "url": "https://example.com/y", "label": "Y", "purpose": "other"}), 403, "SCOPE_DENIED")
    no(c.post(f"{CL}/team/{A}-pat/access/{two['grant_id']}/withdraw", headers=H("admin"), json={"reason": "again"}), 409,
       "ALREADY_WITHDRAWN")


def test_an_end_date_ends_it_without_anybody_doing_anything(c, world, db, monkeypatch):
    soon = datetime.now(timezone.utc) + timedelta(seconds=2)
    give(c, "kim", (ONE, "viewer", {"expires_at": soon.isoformat()}), (TWO, "viewer"))
    assert brands_seen(c, "kim") == {ONE, TWO}
    with db.scoped(A) as conn:
        conn.execute(text("SELECT pg_sleep(greatest(0, extract(epoch FROM CAST(:x AS timestamptz) - clock_timestamp())) + 0.2)"), {"x": soon})
    assert brands_seen(c, "kim") == {TWO}
    no(c.get(f"{CL}/brands/{ONE}", headers=H("kim")), 403, "SCOPE_DENIED")
    assert {g["brand_id"]: g["state"] for g in access(c, "kim")["grants"] if not g["revoked_at"]} == {ONE: "ended", TWO: "active"}
    # the end of all access
    soon = datetime.now(timezone.utc) + timedelta(seconds=2)
    give(c, "kim", (TWO, "viewer"), access_expires_at=soon.isoformat())
    with db.scoped(A) as conn:
        conn.execute(text("SELECT pg_sleep(greatest(0, extract(epoch FROM CAST(:x AS timestamptz) - clock_timestamp())) + 0.2)"), {"x": soon})
        assert not access_grants.still_has_brand(conn, A, f"{A}-kim", TWO)
    no(c.get(f"{CL}/launch", headers=H("kim")), 403, "ACCESS_EXPIRED")
    no(give(c, "kim", (TWO, "viewer", {"expires_at": "2020-01-01T00:00:00+00:00"}), code=0), 422, "END_IN_THE_PAST")


# ---- new brands ------------------------------------------------------------------------------------------------------
def test_a_new_brand_is_closed_unless_an_administrator_switched_it_on_for_the_person(c, world, admin_engine):
    give(c, "pat", (ONE, "editor"))
    give(c, "sam", (ONE, "approver"), include_new_brands=True, include_role="approver")
    ok(c.post(f"{CL}/brands", headers=H("admin"), json={"brand_id": f"{A}-new", "name": "New"}), 201)
    no(c.get(f"{CL}/brands/{A}-new", headers=H("pat")), 403, "SCOPE_DENIED")
    assert brands_seen(c, "pat") == {ONE} and brands_seen(c, "sam") == {ONE, f"{A}-new"}
    g = next(g for g in access(c, "sam")["grants"] if g["brand_id"] == f"{A}-new")
    assert (g["source"], g["role"], g["created_by"]) == ("new_brand", "approver", f"{A}-admin")
    with admin_engine.connect() as conn:
        d = conn.execute(text("SELECT event->'detail' FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type' ="
                              " 'team.access_changed' ORDER BY chain_index DESC LIMIT 1"), {"t": A}).scalar_one()
    assert d["include_new_brands"] is True and d["member"] == f"{A}-sam"


# ---- who may change it, and two at once ------------------------------------------------------------------------------
def test_only_an_administrator_of_this_client_changes_access_and_never_their_own(c, world):
    v = access(c, "pat")["version"]
    body = {"expected_version": v, "grants": [{"brand_id": ONE, "role": "viewer"}], "reason": "test"}
    for who, code in ((f"{B}:admin", "SCOPE_DENIED"), (f"{B}:pat", None)):
        r = c.put(f"{CL}/team/{A}-pat/access", headers=H(who), json=body)
        assert r.status_code == 403 and code in (None, r.json()["error_code"]), r.text
        assert c.get(f"{CL}/properties", headers=H(who)).status_code == 403
        assert c.get(f"{CL}/export?what=properties", headers=H(who)).status_code == 403
    no(give(c, "pat", (ONE, "approver"), code=0), 409, "ROLE_NOT_HELD")  # a grant never gives a power the team role lacks
    no(give(c, "pat", (f"{B}-one", "viewer"), code=0), 404, "NOT_FOUND")
    ok(c.post(f"{CL}/team", headers=H("admin"), json={"actor_id": f"{A}-boss", "display_name": "Boss", "roles": ["tenant_admin"]}), 201)
    no(c.put(f"{CL}/team/{A}-boss/access", headers=H("boss"), json=body), 403, "SELF_ESCALATION")
    no(c.put(f"{CL}/team/{A}-boss/access", headers=H("admin"), json={**body, "expected_version": access(c, "boss")["version"]}), 409,
       "ADMIN_SEES_EVERYTHING")
    # two administrators read the same version; the second one is told
    ok(c.put(f"{CL}/team/{A}-pat/access", headers=H("admin"), json=body))
    no(c.put(f"{CL}/team/{A}-pat/access", headers=H("boss"), json={**body, "grants": []}), 409, "VERSION_CONFLICT")
    assert brands_seen(c, "pat") == {ONE}


def test_a_platform_administrator_may_change_it_and_both_chains_say_so(c, world, admin_engine):
    give(c, "pat", (TWO, "editor"), by="padmin")
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'actor_id' = 'm45x-padmin'"
                                 " AND event->'envelope'->>'event_type' = 'team.access_changed'"), {"t": OP}).scalar_one() >= 1


# ---- the database itself ----------------------------------------------------------------------------------------------
def test_every_table_with_a_brand_carries_the_access_policy(admin_engine):
    """A later migration that adds a table with ``brand_id`` ends with ``SELECT apply_access_scope()``."""
    with admin_engine.connect() as conn:
        bare = conn.execute(text(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid"
            " AND a.attname='brand_id' AND NOT a.attisdropped WHERE n.nspname='public' AND c.relkind IN ('r','p') AND c.relrowsecurity"
            " AND NOT EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid AND p.polname='access_scope')")).scalars().all()
    assert bare == []


def test_a_selection_for_the_whole_client_is_not_shown_to_a_person_with_chosen_brands(c, world, db, admin_engine):
    from brain_nexus.core.access_scope import READING, Reading

    with admin_engine.begin() as conn:
        if conn.execute(text("SELECT to_regclass('studio_receipts')")).scalar() is None:
            pytest.skip("the selections of the Client Studio (0070) are not in this chain")
        conn.execute(text("INSERT INTO studio_receipts (tenant_id, receipt_id, reference, receipt_sha256, receipt, draft, issued_at, imported_by) VALUES"
                          " (:t, gen_random_uuid(), 'Made-up selection', repeat('a', 64), '{}', '{}', now(), 'somebody')"), {"t": A})

    def seen() -> int:
        with db.scoped(A) as conn:
            return conn.execute(text("SELECT count(*) FROM studio_receipts")).scalar_one()

    assert seen() == 1
    tok = READING.set(Reading(frozenset({ONE, TWO}), frozenset(), frozenset({ONE, TWO})))
    try:
        assert seen() == 0
    finally:
        READING.reset(tok)


def test_a_grant_is_never_deleted_or_rewritten(c, world, db):
    give(c, "pat", (ONE, "viewer"))
    for sql in ("DELETE FROM member_access_grants", "UPDATE member_access_grants SET role='full'",
                "UPDATE member_access_grants SET revoked_at=NULL, revoked_by=NULL"):
        with pytest.raises(DBAPIError), db.scoped(A) as conn:
            conn.execute(text(sql))
    with db.scoped(B) as conn:
        assert conn.execute(text("SELECT count(*) FROM member_access_grants WHERE tenant_id=:t"), {"t": A}).scalar_one() == 0


def test_the_audit_chain_stays_whole_when_a_person_with_chosen_brands_downloads(c, world, settings, admin_engine):
    from brain_nexus.core import audit

    give(c, "pat", (ONE, "analyst"))
    assert c.get(f"{CL}/export?what=figures", headers=H("pat")).status_code == 200
    with admin_engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(text("SELECT tenant_id, chain_index, event, prev_hash, record_hash, key_id FROM audit_log"
                                                   " WHERE tenant_id=:t ORDER BY chain_index"), {"t": A}).mappings()]
    assert rows[-1]["event"]["envelope"]["event_type"] == "client.exported"
    assert audit.verify_chain(rows, settings.audit_hmac_key)[0]


def test_an_invited_person_can_start_with_nothing(c, world):
    ok(c.post(f"{CL}/invitations", headers=H("admin"), json={"actor_id": f"{A}-guest", "display_name": "Guest", "roles": ["client_viewer"],
                                                             "email": "guest@example.com", "choose_access": True}), 201)
    a = access(c, "guest")
    assert a["access_mode"] == "selected" and a["grants"] == [] and a["status"] == "invited"
    give(c, "guest", (TWO, "analyst"))
    assert [g["brand_id"] for g in access(c, "guest")["grants"]] == [TWO]

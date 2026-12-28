"""Mission 45: the path from all clients to one request of a provider, and the list of what is on hold (API over a throwaway DB,
mock providers): the numbers come from stored work, a client sees only its own, nothing unknown is good, a stop is seen from
above, and the advice follows from the worst state."""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.work_holds import clear
from brain_nexus.core.work_map import KEYS, STATES, advise, state_of
from brain_nexus.core.work_streams import roles
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.wire import wire_errors

OP = "platform-operator"
BA, PA, BB, PB, BC, PC = "brand-m45w-a", "prop-m45w-a", "brand-m45w-b", "prop-m45w-b", "brand-m45w-c", "prop-m45w-c"
SPECS = {
    "padmin": {"actor_id": "m45w-padmin", "roles": ["platform_admin"], "tenant_id": OP},
    "admin": {"actor_id": "m45w-admin", "roles": ["tenant_admin"], "tenant_id": T1},
    "author": {"actor_id": "m45w-author", "roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA},
    "approver": {"actor_id": "m45w-approver", "roles": ["sandbox_approver"], "tenant_id": T1},
    "viewer": {"actor_id": "m45w-viewer", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": BA},
    "other": {"actor_id": "m45w-other", "roles": ["publisher", "brand_editor"], "tenant_id": T2, "brand_id": BB},
}
TOK = {k: secrets.token_urlsafe(32) for k in SPECS}
TABLE = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in SPECS.items()}
M, HOLDS = "/sandbox/v1/work/map", "/sandbox/v1/work/holds"
WRITER = roles()["whatsapp"][0]  # the role in charge of a text for the channel


def H(who):
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45w-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        mp.setenv(k, str(tmp_path_factory.mktemp(k.lower())))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m45w-cfg") / "absent.json"))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    for t, b, p in ((T1, BA, PA), (T1, BC, PC), (T2, BB, PB)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=p)
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, brand_id, created_by, updated_by)"
                          " VALUES (:t, 'm45w-author', 'Asha', :r, :b, 'm45w', 'm45w')"),
                     {"t": T1, "r": SPECS["author"]["roles"], "b": BA})
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:900]}"
    return r.json()


def see(c, who, **at):
    return ok(c.get(M, headers=H(who), params=at))


def child(node, ref):
    return next(x for x in node["children"] if x["id"] == ref)


@pytest.fixture(scope="module")
def piece(c):
    run = ok(c.post("/sandbox/v1/production/runs", headers=H("author"), json={
        "brand_id": BA, "property_id": PA, "pipeline": "whatsapp", "topic": "How a map of all work helps",
        "planned_date": (date.today() + timedelta(days=431)).isoformat()}), 202)
    return f"pr-{run['run_id']}"


def test_the_path_goes_from_all_clients_to_one_piece(c, piece):
    top = see(c, "padmin")
    assert [x["level"] for x in top["path"]] == ["agency"] and top["below"] == "client" and OP not in {x["id"] for x in top["children"]}
    assert top["platforms"] and top["plan"] is None
    mine = child(top, T1)
    assert mine["counts"]["decision"] >= 1 and mine["last_news"]
    at, seen = {"tenant_id": T1}, []
    for key, ref in (("brand_id", BA), ("property_id", PA), ("platform", "whatsapp"), ("role", WRITER), ("automation_id", "-")):
        node = see(c, "padmin", **at)
        seen.append(node["below"])
        assert child(node, ref)["counts"]["decision"] >= 1, (key, node["children"])
        at[key] = ref
    assert seen == ["brand", "property", "platform", "role", "automation"]
    leaf = see(c, "padmin", **at)
    assert leaf["below"] == "piece" and child(leaf, piece)["state"] == "decision"
    assert [x["level"] for x in leaf["path"]] == ["agency", "client", "brand", "property", "platform", "role", "automation"]
    one = see(c, "padmin", tenant_id=T1, content_id=piece)
    assert [x["level"] for x in one["path"]][-1] == "piece" and len(one["path"]) == 8 and one["path"][5]["id"] == WRITER
    assert one["piece"]["steps"] and one["piece"]["approval_id"] and one["piece"]["requests"] is not None
    assert one["state"] == "decision" and one["advice"]["may_go_on"]
    assert {"part": "Started by", "who": "Asha"} in one["piece"]["people"]


# what the page leaves unchecked, because it never shows it as it stands (``STEP_OUTPUT`` in lib/sandbox-client.ts)
UNREAD = re.compile(r"\.steps\[\d+\]\.output\b|\.result\.(counts|invariants|ai|waiting_for)\b|\.audience\.by_signal\b"
                    r"|\.result\.stages\[\d+\]\.(evidence|provenance|media)\b")


def test_the_list_of_runs_can_be_read_when_it_holds_a_made_piece(c, piece):
    got = ok(c.get("/sandbox/v1/brain/executions?limit=50", headers=H("author")))
    run = next(x for x in got["items"] if x["execution_id"] == piece.removeprefix("pr-"))
    assert run["result"] is None and run["steps"] == [] and run["status"]  # a line of the list is light; the record has it all
    assert [e for e in wire_errors(got) if not UNREAD.search(e.split(":")[0])] == []
    one = ok(c.get(f"/sandbox/v1/brain/executions/{run['execution_id']}", headers=H("author")))
    assert one["result"]["stages"] and "state" not in one["result"]  # what it keeps to be resumed is not for a page
    assert [e for e in wire_errors({**got, "items": [one]}) if not UNREAD.search(e.split(":")[0])] == []


def test_a_client_sees_its_own_part_only(c, piece):
    assert c.get(M, headers=H("other"), params={"tenant_id": T1}).status_code == 404
    assert c.get(M, headers=H("other"), params={"content_id": piece}).status_code == 404
    assert c.get(M, headers=H("author"), params={"brand_id": BC}).status_code == 404
    assert c.get(M).status_code == 401
    whole, own = see(c, "admin"), see(c, "author")
    assert [x["level"] for x in whole["path"]] == ["client"] and {BA, BC} <= {x["id"] for x in whole["children"]}
    assert [x["id"] for x in own["path"]] == [T1, BA] and BC not in str(own) and BB not in str(whole)
    v = see(c, "viewer", content_id=piece)
    assert v["piece"]["requests"] is None and v["piece"]["people"] is None and v["piece"]["approval_id"] is None and not v["piece"]["costs_visible"]
    assert see(c, "viewer")["money"] is None
    assert see(c, "admin", brand_id=BC)["state"] == "empty"  # nothing recorded is not "in order"


def test_no_news_and_a_failure_are_seen_from_above(c, db, piece):
    """The state of a level is read from the index of stored pieces; ages and failures are set there for this test."""
    with db.scoped(T1) as conn:
        keep = conn.execute(text("SELECT status, updated_at FROM content_index WHERE content_id=:c"), {"c": piece}).one()

        def put(status, age):
            conn.execute(text("UPDATE content_index SET status=:s, updated_at=now() - CAST(:a AS interval) WHERE content_id=:c"),
                         {"s": status, "a": age, "c": piece})

        put("generating", "2 hours")
    try:
        n = see(c, "admin", brand_id=BA)
        assert n["state"] == "unknown" and n["counts"]["silent"] == 1 and not n["advice"]["may_go_on"]
        with db.scoped(T1) as conn:
            conn.execute(text("UPDATE content_index SET status='failed' WHERE content_id=:c"), {"c": piece})
        assert child(see(c, "padmin"), T1)["state"] == "wrong"
        assert child(see(c, "admin"), BA)["state"] == "wrong" and see(c, "admin")["advice"]["headline"].startswith("Look")
    finally:
        with db.scoped(T1) as conn:
            conn.execute(text("UPDATE content_index SET status=:s, updated_at=:u WHERE content_id=:c"),
                         {"s": keep[0], "u": keep[1], "c": piece})


def test_a_stop_is_seen_on_every_level(c, piece):
    ref = ok(c.post("/sandbox/v1/work/stops", headers=H("padmin"), json={
        "level": "brand", "tenant_id": T1, "brand_id": BA, "reason": "the client asked us to wait", "confirm": BA}), 201)["pause_id"]
    try:
        n = see(c, "admin", brand_id=BA)
        assert n["state"] == "stopped" and n["stop"]["level"] == "brand" and not n["advice"]["may_go_on"]
        assert child(see(c, "admin"), BA)["state"] == "stopped" and child(see(c, "padmin"), T1)["state"] == "stopped"
        assert "client asked" not in str(see(c, "viewer")["stop"])
        assert see(c, "admin", brand_id=BC)["state"] == "empty"
    finally:
        ok(c.post(f"/sandbox/v1/work/stops/{ref}/end", headers=H("padmin"), json={"reason": "the client is ready again"}))
    assert see(c, "admin", brand_id=BA)["stop"] is None


def test_looking_is_recorded_but_does_not_push_out_what_was_done(c, admin_engine):
    see(c, "padmin")
    with admin_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM audit_log WHERE event->'envelope'->>'event_type'='platform.map.viewed'")).scalar()
    recent = ok(c.get("/sandbox/v1/platform/overview", headers=H("padmin")))["recent_audit"]
    assert recent and not [e for e in recent if e["event_type"].endswith(("viewed", "listed"))]


def test_a_suspended_client_takes_no_part_and_is_never_in_order(c):
    at = f"/sandbox/v1/clients/{T2}"

    def to(status):
        ok(c.post(f"/sandbox/v1/platform/clients/{T2}/status", headers=H("padmin"), json={
            "status": status, "reason": "agreed with the client", "expected_version": ok(c.get(at, headers=H("padmin")))["version"]}))

    before = see(c, "padmin")
    assert child(before, T2)["standing"] is None
    to("suspended")
    try:
        top = see(c, "padmin")
        last = [x["standing"] is not None for x in top["children"]]
        assert last == sorted(last)  # they stand at the end
        assert child(top, T2)["standing"] == "suspended" and child(top, T2)["state"] == "stopped"
        assert top["state"] == before["state"]  # what was agreed is no trouble of the other clients
        own = see(c, "padmin", tenant_id=T2)
        assert own["state"] == "stopped" and own["stop"]["level"] == "suspended" and not own["advice"]["may_go_on"]
        assert "suspended" in own["advice"]["headline"]
    finally:
        to("active")
    assert child(see(c, "padmin"), T2)["standing"] is None


def test_an_open_alert_is_seen_on_its_place_and_above_until_the_trouble_is_gone(c, db, piece):
    f = AL.Finding("work_check", "m45w.fault", "m45w:fault", "critical", "Orders of this brand fail", "Three orders failed.",
                   "Look at the provider.", "/platform/guardian/providers", brand_id=BA)
    with db.scoped(T1) as conn:
        ref = AL.raise_alert(conn, T1, f)
        assert AL.raise_alert(conn, T1, f) == ref  # the same trouble again is no second alert
    n = see(c, "admin", brand_id=BA)
    assert n["state"] == "wrong" and not n["advice"]["may_go_on"] and "alert" in n["advice"]["headline"]
    mine = [a for a in n["alerts"]["items"] if a["ref"] == ref]
    assert len(mine) == 1 and mine[0]["link"] is None and n["alerts"]["serious"] >= 1  # no link to a page it may not open
    whole, top = see(c, "admin"), see(c, "padmin")
    assert child(whole, BA)["state"] == "wrong" and child(whole, BC)["state"] == "empty" and child(top, T1)["state"] == "wrong"
    assert next(a for a in top["alerts"]["items"] if a["ref"] == ref)["link"] == "/platform/guardian/providers"
    assert ref not in str(see(c, "admin", brand_id=BC)["alerts"]) and ref not in str(see(c, "other"))
    assert see(c, "viewer")["alerts"] is None and ref not in str(see(c, "viewer"))
    with db.scoped(T1) as conn:
        AL.seen(conn, T1, ref, "m45w-admin")
    assert see(c, "admin", brand_id=BA)["state"] == "wrong"  # seen is not gone
    with db.scoped(T1) as conn:
        AL.settle(conn, T1, "work_check", [])
    after = see(c, "admin", brand_id=BA)
    assert after["state"] == "decision" and ref not in str(after["alerts"])


def test_the_figures_of_the_platform_say_what_they_count(c, db, piece):
    F = "/sandbox/v1/work/figures"
    for who in ("admin", "author", "viewer", "other"):
        assert c.get(F, headers=H(who)).status_code == 403
    a = ok(c.get(F, headers=H("padmin")))
    before = {x["key"]: x["value"] for x in a["figures"]}
    assert all(x["meaning"] and x["href"].startswith("/") for x in a["figures"]) and a["complete"] and before["schedules"] is not None
    with db.scoped(T1) as conn:
        ref = AL.raise_alert(conn, T1, AL.Finding("work_check", "m45w.fault", "m45w:figure", "warning", "One more trouble", brand_id=BA))
        conn.execute(text("UPDATE content_index SET status='failed' WHERE content_id=:c"), {"c": piece})
    try:
        after = {x["key"]: x for x in ok(c.get(F, headers=H("padmin")))["figures"]}
        assert after["alerts"]["value"] == before["alerts"] + 1 and after["alerts"]["needs_somebody"], ref
        assert after["stopped"]["value"] == before["stopped"] + 1
    finally:
        with db.scoped(T1) as conn:
            conn.execute(text("UPDATE content_index SET status='awaiting_approval' WHERE content_id=:c"), {"c": piece})
            AL.settle(conn, T1, "work_check", [])


def test_the_list_of_what_is_on_hold(c, piece):
    it = ok(c.get(f"/sandbox/v1/content/items/{piece}", headers=H("author")))
    ok(c.post(f"/sandbox/v1/content/items/{piece}/revision", headers=H("approver"), json={
        "asset_hash": it["approval"]["asset_hash"], "content_version": it["approval"]["content_version"],
        "expected_version": it["versions_count"], "feedback": "the opening is too long for a phone"}))
    for who in ("padmin", "author", "approver"):
        got = ok(c.get(HOLDS, headers=H(who)))
        row = next(x for x in got["items"] if x["content_id"] == piece)
        assert row["status"] == "revision_required" and row["reason"] and row["since"] and row["assignment"] is None, row
    assert c.get(HOLDS, headers=H("viewer")).status_code == 403
    assert piece not in c.get(HOLDS, headers=H("other")).text
    assert c.get(HOLDS, headers=H("other"), params={"tenant_id": T1}).status_code == 404
    given = ok(c.post("/sandbox/v1/work/assignments", headers=H("author"), json={
        "kind": "hold", "ref": piece, "assignee": "m45w-author", "note": "I write it again"}))["current"]
    row = next(x for x in ok(c.get(HOLDS, headers=H("author")))["items"] if x["content_id"] == piece)
    assert row["assignment"]["assignment_id"] == given["assignment_id"]


def test_the_reason_of_a_hold_is_in_words_for_people():
    for code in ("TOPIC_ALREADY_PLANNED", "CATEGORY_NOT_ON_RECORD", "CALENDAR_CONFLICT", "ILLEGAL_TRANSITION"):
        for lead in ("", "HTTP 409 ", "HTTP 409 (expected (200, 201)) "):
            why, nxt = clear(f"{lead}{code}: raw words", "x")
            assert code not in why and "HTTP" not in why and "raw" not in why and nxt, (lead, why)
    assert clear("claim c1 unsupported; claim c2 unsupported", None)[0].startswith("2 statements")
    assert clear("copy checks failing: ['too_long', 'no_source']", None)[0] == "The check of the words found: too long, no source."
    assert clear("expectation failed: raw words", "regenerate")[0].startswith("The run checked its own result")
    # an unknown reason is not hidden, and an unknown action is not replaced
    assert clear("the opening is too long", "ask the author") == ("The opening is too long", "ask the author")
    assert clear("HTTP 500 SOMETHING_NEW: the disk is full", None) == ("The disk is full", None)
    assert clear("", None) == ("", None)


def test_the_worst_thing_decides():
    def n(**k):
        return {**dict.fromkeys(KEYS, 0), **k}

    assert state_of(n()) == "empty" and state_of(n(published=3)) == "ok" and state_of(n(working=1, published=3)) == "working"
    assert state_of(n(published=3), complete=False) == "unknown" and state_of(n(silent=1, decision=4)) == "unknown"
    assert state_of(n(wrong=1, silent=1)) == "wrong" and state_of(n(published=9), stopped=True) == "stopped"
    assert [s for s in STATES if advise(s)["may_go_on"]] == ["decision", "working", "ok"]

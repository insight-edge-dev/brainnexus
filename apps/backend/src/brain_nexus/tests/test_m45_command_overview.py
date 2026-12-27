"""Mission 45: the command overview and the activity history count stored records only, and never across clients (throwaway DB)."""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, operator_tenant
from brain_nexus.core.command_overview import CommandOverview
from brain_nexus.core.content_items import ContentCenter
from brain_nexus.core.contracts import RFC3339_PATTERN, Scope

A, B = "tenant-m45-over-a", "tenant-m45-over-b"
A1, A2, B1 = "brand-m45-over-a1", "brand-m45-over-a2", "brand-m45-over-b1"
NOW = datetime.now(timezone.utc)
RUN = text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id,"
           " idempotency_key, request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, result,"
           " created_at, updated_at) VALUES (:e, :t, :b, NULL, 'm45-author', 'c', :k, :h, :w, 'PROD', :st,"
           " CAST(:o AS jsonb), CAST(:r AS jsonb), :at, :at)")


def who(tenant: str, brand: str | None = None, *roles: str) -> Principal:
    return Principal(actor_id=f"person-of-{tenant}", roles=frozenset(roles or ("tenant_admin",)), human=True,
                     scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))


def run(tenant: str, brand: str, status: str, hours_ago: float, *, pipeline: str = "static") -> dict:
    e = uuid.uuid4()
    return {"e": e, "t": tenant, "b": brand, "k": f"m45-{e}", "h": "0" * 64, "w": f"m45-{e}", "st": status,
            "o": json.dumps({"kind": "production_run_b9c", "pipeline": pipeline, "topic": f"{status} {hours_ago}"}),
            "r": json.dumps({"run_status": "RUNNING", "stages": [], "state": {}}), "at": NOW - timedelta(hours=hours_ago)}


@pytest.fixture(scope="module")
def overview(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:a, 'Overview one'), (:b, 'Overview two')"), {"a": A, "b": B})
        c.execute(text("INSERT INTO brands VALUES (:x, :a, 'One'), (:y, :a, 'Two'), (:z, :b, 'Three')"),
                  {"x": A1, "y": A2, "z": B1, "a": A, "b": B})
        c.execute(RUN, [run(A, A1, "RUNNING", 1), run(A, A1, "FAILED", 2), run(A, A2, "RUNNING", 50, pipeline="shorts"),
                        run(A, A1, "FAILED", 24 * 9), run(B, B1, "FAILED", 4)])
        c.execute(text("INSERT INTO social_accounts (account_id, tenant_id, brand_id, platform, handle, display_name, created_by)"
                       " VALUES ('acc-m45-over-a', :t, :b, 'instagram', '@one', 'One', 'm45')"), {"t": A, "b": A1})
        c.execute(text("INSERT INTO brand_takeovers (tenant_id, brand_id, active, taken_by, reason, taken_at) VALUES"
                       " (:t, :b, true, 'm45-person', 'by hand', now())"), {"t": A, "b": A2})
    return CommandOverview(ContentCenter(db, settings))


def times(v, key=""):
    """Every time of an answer, by its name or by its look."""
    if isinstance(v, dict):
        return [t for k, x in v.items() for t in times(x, k)]
    if isinstance(v, list):
        return [t for x in v for t in times(x, key)]
    return [v] if v and (key.endswith("_at") or key in ("at", "since", "from", "to", "buckets")) else []


def test_every_time_has_the_form_the_application_accepts(overview):
    found = times(overview.read(who(A), days=1)) + times(overview.activity(who(A)))
    assert len(found) > 24 and all(re.fullmatch(RFC3339_PATTERN, t) for t in found), found


def test_the_figures_are_the_stored_pieces_of_the_period_and_of_the_one_before(overview):
    o = overview.read(who(A), days=7)
    assert (o["made"]["value"], o["made"]["before"]) == (3, 1)
    assert sum(o["made"]["series"]) == 3 and sum(o["made"]["series_before"]) == 1 and len(o["buckets"]) == 7
    assert (o["now"]["running"], o["now"]["silent"], o["now"]["stuck"], o["now"]["manual"]) == (1, 1, 2, 1)
    assert o["health"] == {"value": 0.0, "before": 0.0, "good": 0, "ended": 1}
    assert o["reach"]["value"] is None and o["reach"]["reason"]  # nobody measured it: not 0
    day = overview.read(who(A), days=1)
    assert day["bucket"] == "hour" and len(day["made"]["series"]) == 24 and day["made"]["value"] == 2


def test_a_cancelled_piece_is_not_counted_as_made(overview, admin_engine):
    overview.read(who(B))
    with admin_engine.begin() as c:
        c.execute(text("UPDATE content_index SET status = 'cancelled' WHERE tenant_id = :t"), {"t": B})
    o = overview.read(who(B))
    assert (o["made"]["value"], o["health"]["value"], o["now"]["stuck"], o["decisions"]) == (0, None, 0, [])


def test_nothing_finished_means_no_health_figure(overview):
    o = overview.read(who(A), days=7, brand_id=A2)
    assert o["health"]["value"] is None and o["brands"][0]["health"] is None
    assert o["brands"][0]["manual_by"] == "m45-person"


def test_channels_and_what_waits_for_a_person(overview):
    o = overview.read(who(A), days=7)
    ch = {c["platform"]: c for c in o["channels"]}
    assert ch["instagram"]["accounts"] == 1 and ch["telegram"] == {"platform": "telegram", "accounts": 0, "active": 0, "stuck": 0, "made": 0}
    assert ch["youtube"]["made"] == 1 and ch["whatsapp"]["stuck"] == 2
    assert [d["level"] for d in o["decisions"]] == ["high", "high"] and o["decisions_total"] == 2
    assert {d["tenant_id"] for d in o["decisions"]} == {A}


def test_a_client_never_sees_another_client(overview):
    for tenant, brands in ((A, {A1, A2}), (B, {B1})):
        assert {b["brand_id"] for b in overview.read(who(tenant))["brands"]} == brands
    with pytest.raises(ClientError) as e:
        overview.read(who(A), tenant_id=B)
    assert e.value.status in (403, 404)
    with pytest.raises(ClientError) as e:
        overview.read(who(A), brand_id=B1)
    assert e.value.status == 404
    with pytest.raises(ClientError) as e:  # an account of one brand does not read its neighbour
        overview.read(who(A, A1), brand_id=A2)
    assert e.value.status == 404
    assert {b["brand_id"] for b in overview.read(who(A, A1))["brands"]} == {A1}


def test_the_platform_administrator_reads_all_or_one_and_the_read_is_recorded(overview, admin_engine):
    boss = who(operator_tenant(), None, "platform_admin")
    every = overview.read(boss)
    assert {A, B} <= {b["tenant_id"] for b in overview.read(boss, tenant_id=A)["brands"]} | {b["tenant_id"] for b in every["brands"]} | {B}
    assert {b["tenant_id"] for b in overview.read(boss, tenant_id=B)["brands"]} == {B}
    with pytest.raises(ClientError) as e:
        overview.read(boss, brand_id=A1)
    assert e.value.code == "CLIENT_REQUIRED"
    with admin_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id = :o AND event->'envelope'->>'event_type' ="
                           " 'platform.command_overview.viewed'"), {"o": operator_tenant()}).scalar_one()
    assert n >= 3


def test_the_universe_goes_down_one_level_at_a_time(overview):
    boss = who(operator_tenant(), None, "platform_admin")
    top = overview.universe(boss)
    assert top["level"] == "client" and [x["kind"] for x in top["path"]] == ["all"]
    assert {A, B} <= {x["id"] for x in top["parts"]}
    brands = overview.universe(boss, tenant_id=A)
    assert brands["level"] == "brand" and {x["id"] for x in brands["parts"]} == {A1, A2} and brands["parts"][0]["id"] == A1
    one = overview.universe(who(A), brand_id=A1)  # a client's people start at their own organization
    assert [x["kind"] for x in one["path"]] == ["client", "brand"] and one["level"] == "channel"
    ch = {x["id"]: x for x in one["parts"]}
    assert ch["instagram"]["accounts"] == 1 and ch["telegram"]["made"] == 0 and "other" not in ch
    assert (ch["whatsapp"]["stuck"], ch["whatsapp"]["running"], ch["whatsapp"]["made"]) == (2, 1, 2)
    pieces = overview.universe(who(A), brand_id=A1, channel="whatsapp")
    assert pieces["level"] == "piece" and pieces["total"] == 3 == len(pieces["parts"])
    assert {x["status"] for x in pieces["parts"]} >= {"failed"} and all(x["id"].startswith("pr-") for x in pieces["parts"])
    for o in (top, brands, one, pieces):
        assert all(re.fullmatch(RFC3339_PATTERN, x["at"]) for x in o["parts"] if x["at"])


def test_no_client_and_no_brand_is_left_out_of_the_universe(overview, monkeypatch):
    """Only the pieces around a channel are cut (the content page has them all); the page shows clients and brands as complete."""
    from brain_nexus.core import command_overview

    monkeypatch.setattr(command_overview, "PIECES", 1)
    boss = who(operator_tenant(), None, "platform_admin")
    for o in (overview.universe(boss), overview.universe(boss, tenant_id=A)):
        assert len(o["parts"]) == o["total"] >= 2
    pieces = overview.universe(who(A), brand_id=A1, channel="whatsapp")
    assert (len(pieces["parts"]), pieces["total"]) == (1, 3)


def test_the_universe_never_leaves_the_own_organization(overview):
    assert {x["tenant_id"] for x in overview.universe(who(B))["parts"]} == {B}
    for q in ({"tenant_id": A}, {"brand_id": A1}, {"brand_id": A1, "channel": "whatsapp"}):
        with pytest.raises(ClientError) as e:
            overview.universe(who(B), **q)
        assert e.value.status in (403, 404)
    with pytest.raises(ClientError) as e:
        overview.universe(who(A, A1), brand_id=A2)
    assert e.value.status == 404
    for q in ({"channel": "whatsapp"}, {"brand_id": A1, "channel": "fax"}, {"days": 3}):
        with pytest.raises(ClientError) as e:
            overview.universe(who(A), **q)
        assert e.value.status == 422


@pytest.mark.parametrize("days", [0, 2, 90])
def test_only_the_three_periods(overview, days):
    with pytest.raises(ClientError) as e:
        overview.read(who(A), days=days)
    assert e.value.status == 422


def test_activity_names_person_and_time_and_stays_in_the_organization(overview, settings, admin_engine):
    from brain_nexus.core import audit

    def write(tenant: str, brand: str, actor: str, kind: str) -> None:
        with overview.db.scoped(tenant, brand) as c:
            audit.append(c, settings.audit_hmac_key, settings.audit_key_id, audit.audit_envelope(
                tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=kind, task_id="T05",
                correlation_id="m45", idempotency_key=str(uuid.uuid4()), payload_ref="brand:x"))

    write(A, A1, "asha", "approval.decided")
    write(A, A1, "asha", "content.item_viewed")  # a read is not an action
    write(A, A2, "ravi", "client.brand_renamed")
    write(B, B1, "zoe", "approval.decided")
    write(A, A1, "worker", "provider.reserved")  # the machinery about itself: never for a client
    with admin_engine.begin() as c:  # "ravi" of the other client is somebody else
        for t, name in ((A, "Ravi of One"), (B, "Ravi of Two")):
            c.execute(text("INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, created_by, updated_by) VALUES"
                           " (:t, 'ravi', :n, ARRAY['viewer'], 'm45', 'm45')"), {"t": t, "n": name})
    got = overview.activity(who(A))
    assert [i["actor_name"] for i in got["items"]] == ["Ravi of One", None]
    assert [(i["actor_id"], i["action"]) for i in got["items"]] == [("ravi", "client.brand_renamed"), ("asha", "approval.decided")]
    assert got["total"] == 2 and got["people"] == [{"actor_id": "asha", "name": None}, {"actor_id": "ravi", "name": "Ravi of One"}] and got["items"][0]["at"]
    assert [i["actor_id"] for i in overview.activity(who(A), actor="asha")["items"]] == ["asha"]
    assert [i["actor_id"] for i in overview.activity(who(A, A2))["items"]] == ["ravi"]
    with pytest.raises(ClientError):
        overview.activity(who(A), tenant_id=B)
    every = overview.activity(who(operator_tenant(), None, "platform_admin"))
    ids = lambda r: {x["actor_id"] for x in r["people"]}  # noqa: E731
    assert {"asha", "ravi", "zoe"} <= ids(every) and "worker" not in ids(every)
    assert "worker" in ids(overview.activity(who(operator_tenant(), None, "platform_admin"), technical=True))
    assert "worker" not in ids(overview.activity(who(A), technical=True))
    assert overview.activity(who(A), limit=1, offset=1)["items"][0]["actor_id"] == "asha"


def test_a_renamed_brand_keeps_its_id_and_everything_made_under_it(overview, settings, admin_engine):
    from brain_nexus.core.clients import ClientStore

    def made() -> int:
        with admin_engine.connect() as c:
            return c.execute(text("SELECT count(*) FROM brain_executions WHERE brand_id = :b"), {"b": A1}).scalar_one()

    clients, pieces = ClientStore(overview.db, settings), made()
    before = {x["id"]: x for x in overview.universe(who(A))["parts"]}[A1]
    seen = clients.brand(who(A), A, A1)
    for stranger in (who(B), who(A, A1, "brand_editor")):  # another client, and a person without the right
        with pytest.raises(ClientError) as e:
            clients.update_brand(stranger, A, A1, {"name": "Taken over", "expected_version": seen["version"]})
        assert e.value.status in (403, 404)
    saved = clients.update_brand(who(A), A, A1, {"name": "One, renamed", "expected_version": seen["version"]})
    assert (saved["brand_id"], saved["name"], saved["version"]) == (A1, "One, renamed", seen["version"] + 1)
    with pytest.raises(ClientError) as e:  # a second person who still sees the old name
        clients.update_brand(who(A), A, A1, {"name": "Again", "expected_version": seen["version"]})
    assert e.value.status == 409
    after = {x["id"]: x for x in overview.universe(who(A))["parts"]}[A1]
    assert after == {**before, "name": "One, renamed"}
    with admin_engine.connect() as c:
        kept = c.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id = :t AND event->'envelope'->>'event_type' ="
                              " 'client.brand_updated'"), {"t": A}).scalar_one()
    assert made() == pieces > 0 and kept == 1

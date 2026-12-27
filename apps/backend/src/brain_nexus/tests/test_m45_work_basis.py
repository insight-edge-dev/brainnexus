"""Mission 45, T44: beside the map of the work stands what the work rests on: search figures, which piece leads to which, links,
channels and rules. Nothing recorded and nothing but a stand-in is "not known", and another client changes none of it (throwaway
database, everything synthetic)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.tests.test_m45_guardian_db import H, approve, c, ok, people, q, two_clients  # noqa: F401

A, B = "m45wa", "m45wb"
people(A, B)
M = "/sandbox/v1/work/map"
ONE = f"{A}-one"


@pytest.fixture(scope="module")
def world(c, admin_engine):  # noqa: F811
    yield two_clients(c, A, B)
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("search_connectors", "content_relations", "policy_versions", "youtube_connections"):
            x.execute(text(f"DELETE FROM {t} WHERE tenant_id IN (:a, :b)"), {"a": A, "b": B})
        x.execute(text("DELETE FROM social_accounts WHERE account_id='m45wa-yt'"))


def basis(c, who: str, **at) -> dict[str, dict]:  # noqa: F811
    return {x["key"]: x for x in ok(c.get(M, headers=H(who), params=at))["basis"]}


def test_nothing_recorded_is_not_known_and_changes_nothing_about_the_work(c, world):  # noqa: F811
    m = ok(c.get(M, headers=H(f"{A}:admin")))
    b = {x["key"]: x for x in m["basis"]}
    assert set(b) == {"search", "relations", "links", "channels", "rules"} and {x["state"] for x in b.values()} == {"unknown"}
    assert all(x["text"].endswith(".") and x["at"] is None for x in b.values())
    assert m["state"] == "empty"  # no piece of work: the missing records are no trouble of the work
    assert ok(c.get(M, headers=H("one")))["basis"] is None  # over all clients there is no one answer
    assert ok(c.get(M, headers=H(f"{A}:viewer")))["basis"] is None
    assert basis(c, "one", tenant_id=A)["links"]["link"] == "/platform/guardian/links" and b["links"]["link"] == "/workspace/watch/links"


def test_each_state_follows_its_own_records_and_the_other_client_stays_as_it_was(c, world, db, admin_engine):  # noqa: F811
    row = lambda k: basis(c, f"{A}:admin", brand_id=ONE)[k]  # noqa: E731
    # search figures: recent, then a right that has ended
    q(admin_engine, "INSERT INTO search_connectors (connection_id, tenant_id, brand_id, connector_id, site, rights, rights_note, registered_by, state,"
      " decided_by, decided_at, daily_quota, fresh_for_hours, last_success_at) VALUES (gen_random_uuid(), :t, :b, 'google_search_console', 'https://m45wa.test/',"
      " 'own_site', 'The site is ours', 'm45w-1', 'confirmed', 'm45w-2', now(), 10, 48, now())", t=A, b=ONE)
    assert row("search")["state"] == "good" and row("search")["at"]
    q(admin_engine, "UPDATE search_connectors SET last_success_at = now() - interval '3 days' WHERE tenant_id=:t", t=A)
    assert row("search")["state"] == "unknown"
    q(admin_engine, "UPDATE search_connectors SET expires_on = current_date - 2 WHERE tenant_id=:t", t=A)
    assert row("search")["state"] == "attention" and "1 right has ended" in row("search")["text"]
    # which piece leads to which: a proposal waits for a person
    first, second = f"pr-{uuid.uuid4()}", f"pr-{uuid.uuid4()}"
    q(admin_engine, "INSERT INTO content_relations (relation_id, tenant_id, brand_id, from_content, to_content, kind, source, reason, created_by)"
      " VALUES (gen_random_uuid(), :t, :b, :f, :o, 'article', 'planner', 'The same subject', 'm45w')", t=A, b=ONE, f=first, o=second)
    assert row("relations")["state"] == "attention" and "1 proposal waits" in row("relations")["text"]
    q(admin_engine, "UPDATE content_relations SET state='accepted', decided_by='m45w-2', decided_at=now() WHERE tenant_id=:t", t=A)
    assert (row("relations")["state"], row("relations")["text"]) == ("good", "1 accepted relation.")
    # links: approved is not checked, a stand-in is no check, and a broken one is said with what waits for it
    url = f"https://basis-{uuid.uuid4().hex[:8]}.test/"
    approve(db, A, url)
    checked = lambda result, stand_in: q(  # noqa: E731
        admin_engine, "INSERT INTO guardian_destination_checks (tenant_id, brand_id, url, result, code, stand_in, checked_by) VALUES (:t, :b, :u, :r,"
        " 'HTTP_200', :s, 'm45w')", t=A, b=ONE, u=url, r=result, s=stand_in)
    assert row("links")["state"] == "unknown"
    checked("healthy", True)
    assert row("links")["state"] == "unknown"
    checked("healthy", False)
    assert row("links")["state"] == "good" and row("links")["at"]
    checked("unhealthy", False)
    assert row("links")["state"] == "attention" and "posts with it wait" in row("links")["text"]
    # channels: a connection for practice says nothing about a real one
    q(admin_engine, "INSERT INTO social_accounts (account_id, tenant_id, brand_id, platform, handle, display_name, status, created_by) VALUES"
      " ('m45wa-yt', :t, :b, 'youtube', 'm45wa-yt', 'Channel', 'draft', 'm45w')", t=A, b=ONE)
    q(admin_engine, "INSERT INTO youtube_connections (connection_id, tenant_id, brand_id, account_id, youtube_channel_id, status, granted_scopes, synthetic,"
      " transport, connected_by) VALUES (gen_random_uuid(), :t, :b, 'm45wa-yt', :c, 'connected', '{}', true, 'mock', 'm45w')", t=A, b=ONE, c="UC" + "w" * 22)
    assert row("channels")["state"] == "unknown" and "practice" in row("channels")["text"]
    q(admin_engine, "UPDATE youtube_connections SET status='needs_reauth' WHERE tenant_id=:t", t=A)
    assert row("channels")["state"] == "attention"
    # rules: their age is a date
    q(admin_engine, "INSERT INTO policy_versions (policy_id, tenant_id, brand_id, version, policy_sha256, change_kind, summary, rules, change, created_by)"
      " VALUES (gen_random_uuid(), :t, :b, 1, repeat('a', 64), 'manual_review', 'First rules', '{}', '{}', 'm45w')", t=A, b=ONE)
    assert row("rules")["state"] == "good" and row("rules")["at"]
    assert {x["state"] for x in basis(c, f"{B}:admin").values()} == {"unknown"}

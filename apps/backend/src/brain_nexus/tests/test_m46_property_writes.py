"""Mission 46: somebody whose access is limited to one property changes only what belongs to it. A publication or an entry of the calendar
that belongs to no property is for people of the whole brand, and so is what is set for the brand as a whole. API over a throwaway DB;
everything is synthetic."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess

A = "m46pw"
ONE = f"{A}-one"
MAIN, S = f"{ONE}-main", "/sandbox/v1"
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "admin", "whole", "page")}
TABLE = {
    TOK["padmin"]: {"actor_id": "m46pw-padmin", "roles": ["platform_admin"], "tenant_id": "platform-operator", "human": True},
    TOK["admin"]: {"actor_id": "m46pw-admin", "roles": ["tenant_admin"], "tenant_id": A, "human": True},
    TOK["whole"]: {"actor_id": "m46pw-whole", "roles": ["publisher", "brand_editor"], "tenant_id": A, "brand_id": ONE, "human": True},
    TOK["page"]: {"actor_id": "m46pw-page", "roles": ["publisher", "brand_editor"], "tenant_id": A, "brand_id": ONE, "property_id": MAIN, "human": True}}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m46pw-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:700]}"
    return r.json()


def said(r) -> tuple[int, str | None]:
    return r.status_code, r.json().get("error_code")


NOT_THEIRS = (403, "SCOPE_DENIED")


@pytest.fixture(scope="module")
def c(db, settings):
    with inprocess.build_client(settings, db, TABLE) as client:
        cr = ok(client.post(f"{S}/platform/clients", headers=H("padmin"), json={
            "tenant_id": A, "display_name": f"{A} (synthetic)", "max_brands": 4, "max_accounts": 200, "brands": [{"brand_id": ONE, "name": ONE}]}), 201)
        ok(client.post(f"{S}/platform/clients/{A}/status", headers=H("padmin"),
                       json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
        yield client


@pytest.fixture(scope="module")
def second(c):
    return ok(c.post(f"{S}/clients/{A}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Second page", "kind": "branded"}), 201)["property_id"]


def account(c, prop: str | None, platform="youtube") -> str:
    return ok(c.post(f"{S}/accounts", headers=H("admin"), json={"brand_id": ONE, "platform": platform, "handle": f"@{uuid.uuid4().hex[:8]}",
                                                               "display_name": "A channel", "property_id": prop}), 201)["account_id"]


# ---- publications ------------------------------------------------------------------------------------------------
@pytest.fixture
def job(c, admin_engine):
    made = []

    def make(prop: str | None, state="PENDING") -> str:
        j = uuid.uuid4()
        sha = hashlib.sha256(j.bytes).hexdigest()
        with admin_engine.begin() as x:
            x.execute(text("INSERT INTO publication_jobs (job_id, tenant_id, brand_id, property_id, platform, account_id, idempotency_key, billable_key,"
                           " request_sha256, asset_sha256, content_version, format, content, state, automated, created_by) VALUES (:j, :t, :b, :p,"
                           " 'youtube', :a, :k, :s, :s, :s, 1, 'short_video', '{}', :st, false, 'test')"),
                      {"j": j, "t": A, "b": ONE, "p": prop, "a": account(c, prop), "k": f"m46pw-{j}", "s": sha, "st": state})
        made.append(str(j))
        return str(j)

    yield make
    with admin_engine.begin() as x:  # nothing of it waits for a worker
        x.execute(text("UPDATE publication_jobs SET state='CANCELLED' WHERE job_id::text = ANY(:j) AND state NOT IN ('CANCELLED')"), {"j": made})


def steps(c, j: str, who: str) -> dict[str, tuple[int, str | None]]:
    at, why = f"{S}/publishing/jobs/{j}", {"reason": "synthetic test"}
    later = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    calls = {"history": lambda: c.get(f"{at}/history", headers=H(who)), "read": lambda: c.get(at, headers=H(who)),
             "move": lambda: c.post(f"{at}/reschedule", headers=H(who), json={"not_before": later}),
             "unknown": lambda: c.post(f"{at}/hold", headers=H(who), json=why),
             "settle": lambda: c.post(f"{at}/resolve", headers=H(who), json={"published": False, **why}),
             "check": lambda: c.post(f"{at}/reconcile", headers=H(who)),
             "start": lambda: c.post(f"{at}/start", headers=H(who)), "send": lambda: c.post(f"{at}/execute", headers=H(who)),
             "cancel": lambda: c.post(f"{at}/cancel", headers=H(who), json=why)}
    return {k: said(f()) for k, f in calls.items()}


def test_no_step_on_a_publication_of_another_property_or_of_none(c, second, job, admin_engine):
    for prop in (second, None):
        j = job(prop)
        assert set(steps(c, j, "page").values()) == {NOT_THEIRS}, prop
        with admin_engine.connect() as x:
            assert x.execute(text("SELECT state, not_before FROM publication_jobs WHERE job_id=CAST(:j AS uuid)"), {"j": j}).one() == ("PENDING", None)
        assert ok(c.post(f"{S}/publishing/jobs/{j}/cancel", headers=H("whole"), json={"reason": "synthetic test"}))["state"] == "CANCELLED"
    j = job(MAIN)
    assert NOT_THEIRS not in steps(c, j, "page").values()


def test_the_list_of_publications_shows_those_of_the_own_property(c, second, job):
    mine, theirs, nobodys = job(MAIN), job(second), job(None)

    def seen(who: str) -> set[str]:
        return {x["job_id"] for x in ok(c.get(f"{S}/publishing/jobs", headers=H(who), params={"limit": 500}))["items"]} & {mine, theirs, nobodys}

    assert seen("page") == {mine}
    assert seen("whole") == {mine, theirs, nobodys}


def test_nothing_is_planned_through_an_account_of_another_property_or_of_none(c, second):
    def plan(prop: str | None) -> tuple[int, str | None]:
        return said(c.post(f"{S}/publishing/jobs", headers=H("page"), json={"account_id": account(c, prop), "asset_sha256": "a" * 64, "format": "short_video",
                                                                           "content": {"title": "A synthetic title"}}))

    assert plan(second) == NOT_THEIRS and plan(None) == NOT_THEIRS
    assert plan(MAIN) != NOT_THEIRS

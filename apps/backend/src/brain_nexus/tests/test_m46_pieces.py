"""Mission 46: a piece that is made belongs to the property of its production run. Somebody limited to one property changes their own
pieces and hands out the work about them; one of another property they do not find, one of the whole brand they only read. API over a
throwaway DB with mock providers; everything is synthetic."""

from __future__ import annotations

import secrets
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.core.authz import OTHER_PROPERTY, WHOLE_BRAND
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1

ONE, MAIN, SECOND, S = "brand-m46pc", "prop-m46pc-main", "prop-m46pc-second", "/sandbox/v1"
SPECS = {"whole": None, "page": MAIN}
TOK = {k: secrets.token_urlsafe(32) for k in SPECS}
TABLE = {TOK[k]: {"actor_id": f"m46pc-{k}", "roles": ["publisher", "brand_editor", "sandbox_approver"], "tenant_id": T1, "brand_id": ONE, "property_id": prop, "human": True}
         for k, prop in SPECS.items()}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m46pc-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:900]}"
    return r.json()


def said(r) -> tuple[int, str | None, str | None]:
    return (r.status_code, None, None) if r.status_code < 400 else (r.status_code, r.json()["error_code"], r.json()["message"])


@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        mp.setenv(k, str(tmp_path_factory.mktemp(k.lower())))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m46pc-cfg") / "absent.json"))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=ONE, property_id=MAIN)
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class, name) VALUES (:p, :t, :b, :p, 'STANDARD', :p)"),
                     {"p": SECOND, "t": T1, "b": ONE})
        for k in SPECS:
            conn.execute(text("INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, brand_id, created_by, updated_by) VALUES"
                              " (:t, :a, :a, :r, :b, 'm46pc', 'm46pc') ON CONFLICT DO NOTHING"),
                         {"t": T1, "a": f"m46pc-{k}", "r": ["publisher", "brand_editor", "sandbox_approver"], "b": ONE})
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


DAYS = iter(range(610, 700))


def made(c, prop: str | None, topic: str) -> tuple[str, str]:
    run = ok(c.post(f"{S}/production/runs", headers=H("whole"), json={"brand_id": ONE, "property_id": prop, "pipeline": "whatsapp", "topic": topic,
                                                                     "planned_date": (date.today() + timedelta(days=next(DAYS))).isoformat()}), 202)
    assert run["run_status"] == "AWAITING_APPROVAL", [(s["key"], s["status"], s["reason"][:90]) for s in run["stages"]]
    cid = f"pr-{run['run_id']}"
    return cid, ok(c.get(f"{S}/content/items/{cid}", headers=H("whole")))["approval_id"]


def changes(c, cid: str, approval: str, who: str) -> dict[str, tuple[int, str | None, str | None]]:
    p, i, why = f"{S}/work/pieces/{cid}", f"{S}/content/items/{cid}", "a synthetic reason"
    calls = {"take": (f"{p}/take", {"expected_version": 1, "reason": why}),
             "evidence": (f"{p}/evidence", {"fence": 1, "source": "A yearly report", "url": None, "note": None}),
             "pass on": (f"{p}/reassign", {"fence": 1, "to": "m46pc-whole", "reason": why}),
             "hand back": (f"{p}/hand-back", {"fence": 1, "outcome": "go_on", "note": why}),
             "archive": (f"{i}/archive", {"expected_version": 1}), "a new version": (f"{i}/regenerate", {"expected_version": 1}),
             "give the decision": (f"{S}/work/assignments", {"kind": "approval", "ref": approval, "assignee": "m46pc-whole", "replaces": None}),
             "give the piece": (f"{S}/work/assignments", {"kind": "hold", "ref": cid, "assignee": "m46pc-whole", "replaces": None})}
    return {k: said(c.post(path, headers=H(who), json=body)) for k, (path, body) in calls.items()}


def test_a_piece_of_the_whole_brand_is_read_and_not_changed(c):
    cid, approval = made(c, None, "Position sizing in calm markets")
    seen = ok(c.get(f"{S}/work/pieces/{cid}", headers=H("page")))
    assert {x["reason"] for x in seen["actions"].values()} == {WHOLE_BRAND}
    done = changes(c, cid, approval, "page")
    assert set(done.values()) == {(403, "SCOPE_DENIED", WHOLE_BRAND)}, done
    assert ok(c.get(f"{S}/work/pieces/{cid}", headers=H("whole")))["events"] == []
    done = changes(c, cid, approval, "whole")
    assert done["take"][0] == 200 and "SCOPE_DENIED" not in {x[1] for x in done.values()}, done


def test_a_piece_of_another_property_is_not_found_and_its_work_not_given_away(c):
    cid, approval = made(c, SECOND, "Stop orders in plain words")
    assert c.get(f"{S}/work/pieces/{cid}", headers=H("page")).status_code == 404
    done = changes(c, cid, approval, "page")
    work = {k: done.pop(k) for k in ("give the decision", "give the piece")}
    assert {x[:2] for x in done.values()} == {(404, "NOT_FOUND")}, done
    assert set(work.values()) == {(403, "SCOPE_DENIED", OTHER_PROPERTY)}, work
    assert ok(c.get(f"{S}/work/assignments", headers=H("whole"), params={"kind": "approval", "ref": approval}))["current"] is None


def test_the_own_piece_is_changed_as_before(c):
    cid, approval = made(c, MAIN, "What a benchmark is")
    done = changes(c, cid, approval, "page")
    assert done["take"][0] == done["evidence"][0] == done["give the decision"][0] == 200, done
    assert "SCOPE_DENIED" not in {x[1] for x in done.values()}, done

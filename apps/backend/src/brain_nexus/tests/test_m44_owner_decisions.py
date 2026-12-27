"""Mission 44: the owner decision register (migration 0052). Nothing is decided in advance, only a human platform
administrator records, rows never change, and a record has no effect of its own."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core import owner_decisions as OD
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.clients import claim, operator_tenant
from brain_nexus.tests import m41ld_support as S

URL = "/sandbox/v1/platform/decisions"
IDS_SHA256 = "0c0645cfeeeba487c045aef2872b9ab987295f927c88352db9153b78d73bd6c1"
EFFECTS = ("provider_activations", "provider_requests", "approvals", "publication_jobs", "cost_ledger", "kill_switches")


@pytest.fixture(scope="module")
def env(db, settings, admin_engine):
    w = S.world("m44dec")
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(w.table)))
    S.onboard(c, w)
    yield c, w
    with admin_engine.begin() as conn:  # the 0052 downgrade refuses while decisions exist
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("DELETE FROM owner_decisions"))


def listing(c, w):
    r = c.get(URL, headers=w.h("padmin1"))
    assert r.status_code == 200, r.text
    return r.json()


def one(c, w, item_id):
    return next(i for i in listing(c, w)["items"] if i["item_id"] == item_id)


def send(c, w, item, *, who="padmin1", **kw):
    body = {"outcome": "recommendation", "note": "agreed in the meeting", "person_name": "Test Person",
            "item_sha256": item["item_sha256"], "replaces": (item["decision"] or {}).get("decision_id"), **kw}
    return c.post(f"{URL}/{item['item_id']}", headers=w.h(who), json=body)


def test_the_list_is_complete_and_nothing_is_decided_in_advance(env):
    c, w = env
    d = listing(c, w)
    assert d["decided"] == 0 and d["effect"] == "NONE" and all(i["decision"] is None and not i["earlier"] for i in d["items"])
    assert {i["group"] for i in d["items"]} == {g["key"] for g in d["groups"]}
    assert len({i["item_id"] for i in d["items"]}) == len(d["items"]) == d["open"] + 1  # the terminal decision is not ours
    assert [i["item_id"] for i in d["items"] if not i["recordable"]] == ["M44-DEV-TEST"]
    assert all(i[k].strip() for i in d["items"] for k in ("title", "question", "recommendation", "effect", "where"))


def test_the_29_open_rc4_placements_keep_their_ids():
    src = next((p / "docs/sandbox/RC4_PLACEMENT_DECISIONS.json" for p in Path(__file__).resolve().parents
                if (p / "docs/sandbox/RC4_PLACEMENT_DECISIONS.json").is_file()), None)
    if src is None:
        pytest.skip("the documents are not part of this installation")
    want = sorted(x["triple"] for x in json.loads(src.read_text(encoding="utf-8"))["decisions"])
    have = sorted(r for i in OD.register()["items"] if i["group"] == "placements" for r in i["refs"])
    assert have == want and len(have) == 29


def test_every_decision_taken_over_is_listed_with_its_person_or_the_words_not_named(env):
    """V4C30: numbers only, nobody named in advance; a named person and a date come from a record and stay."""
    c, w = env
    got = c.get(f"{URL}/inherited", headers=w.h("padmin1"))
    assert got.status_code == 200, got.text
    d = got.json()
    ids = [i["item_id"] for i in d["items"]]
    assert len(set(ids)) == len(ids) == d["total"] == 53
    assert [sum(i["set"] == s for i in d["items"]) for s in ("inherited", "founder", "team")] == [33, 10, 10]
    # the whole list in one number: a decision that is dropped, added or renamed changes it
    assert hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest() == IDS_SHA256
    assert all(i["owner_name"] is None and i["decided_at"] is None for i in d["items"])
    assert (d["open"], d["not_named"]) == (37, 37) and sum(i["state"] == "fixed" for i in d["items"]) == 16
    i = next(x for x in d["items"] if x["item_id"] == "DC07-02")
    body = {"outcome": "later", "note": "will be decided with the servers", "person_name": "Test Person", "item_sha256": i["item_sha256"], "replaces": None}
    named = c.post(f"{URL}/inherited/DC07-02", headers=w.h("padmin1"), json=body)
    assert named.status_code == 201, named.text
    n = named.json()
    assert (n["owner_name"], n["state"], n["decided_at"]) == ("Test Person", "open", None) and n["named_at"]
    done = c.post(f"{URL}/inherited/DC07-02", headers=w.h("padmin2"),
                  json={**body, "outcome": "recommendation", "replaces": n["decision"]["decision_id"]}).json()
    assert done["state"] == "decided" and done["decided_at"] and len(done["earlier"]) == 1
    after = c.get(f"{URL}/inherited", headers=w.h("padmin1")).json()
    assert (after["open"], after["not_named"]) == (36, 36) and listing(c, w)["decided"] == 0  # the other list is not touched
    fixed = next(x for x in after["items"] if x["state"] == "fixed")
    r = c.post(f"{URL}/inherited/{fixed['item_id']}", headers=w.h("padmin1"), json={**body, "item_sha256": fixed["item_sha256"]})
    assert (r.status_code, r.json()["error_code"]) == (409, "DECIDED_ELSEWHERE")
    assert c.post(f"{URL}/inherited/BRAND-KIT", headers=w.h("padmin1"), json=body).status_code == 404
    assert c.post(f"{URL}/DC07-01", headers=w.h("padmin1"), json=body).status_code == 404
    for who in (f"{w.clients[0]}:admin1", "pbot"):
        assert c.get(f"{URL}/inherited", headers=w.h(who)).status_code == 403
        assert c.post(f"{URL}/inherited/DC07-01", headers=w.h(who), json=body).status_code == 403


def test_no_decision_of_the_private_specification_is_missing():
    """Runs where the specification is present (``BN_SPECIFICATION_DIR``); its text never comes into the repository."""
    root = os.environ.get("BN_SPECIFICATION_DIR")
    if not root:
        pytest.skip("the private specification is not on this computer")
    names = {"decisionClosure.json": None, "FOUNDER_DECISIONS_V501.json": None, "TEAM_REQUIREMENTS_TREE_RC3.json": "teamDecisions"}
    want = {}
    for name, key in names.items():
        found = {hashlib.sha256(p.read_bytes()).hexdigest(): p for p in Path(root).rglob(name)}
        assert len(found) == 1, (name, len(found))
        d = json.loads(next(iter(found.values())).read_text(encoding="utf-8"))
        want |= {x["id"]: x["status"].startswith("LOCKED") for x in (d[key] if key else d)}
    assert {k: v["fixed"] for k, v in OD.inherited().items()} == want


def test_a_decision_is_recorded_audited_and_replaced_without_changing_the_first(env, admin_engine):
    c, w = env
    q = {t: f"SELECT count(*) FROM {t}" for t in EFFECTS}
    with admin_engine.connect() as conn:
        there = {t for t in EFFECTS if conn.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar()}
        before = {t: conn.execute(text(q[t])).scalar_one() for t in there}
    assert there
    first = send(c, w, one(c, w, "RC4-THINK-TANK"), outcome="later", note="  after   the tests ")
    assert first.status_code == 201, first.text
    d1 = first.json()["decision"]
    assert (d1["outcome"], d1["note"], d1["person_name"], d1["same_wording"]) == ("later", "after the tests", "Test Person", True)
    assert d1["decided_by"] == w.spec("padmin1")["actor_id"] and d1["replaces"] is None
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", d1["decided_at"])  # the wire contract
    assert listing(c, w)["decided"] == 0  # "later" keeps the question open
    second = send(c, w, one(c, w, "RC4-THINK-TANK"), who="padmin2", outcome="other", note="two more formats")
    assert second.status_code == 201, second.text
    v = second.json()
    assert v["decision"]["replaces"] == d1["decision_id"] and [e["decision_id"] for e in v["earlier"]] == [d1["decision_id"]]
    assert v["earlier"][0]["note"] == "after the tests" and listing(c, w)["decided"] == 1
    with admin_engine.connect() as conn:
        seen = conn.execute(text("SELECT event->'detail' FROM audit_log WHERE tenant_id=:t AND"
                                 " event->'envelope'->>'event_type'='owner_decision.recorded' ORDER BY chain_index DESC"
                                 " LIMIT 2"), {"t": operator_tenant()}).scalars().all()
        assert [x["outcome"] for x in seen] == ["other", "later"] and all(x["effect"] == "NONE" for x in seen)
        assert before == {t: conn.execute(text(q[t])).scalar_one() for t in there}  # no effect anywhere else


def test_stale_pages_and_changed_wording_are_refused(env):
    c, w = env
    i = one(c, w, "BRAND-KIT")
    assert send(c, w, i).status_code == 201
    assert send(c, w, i).json()["error_code"] == "VERSION_CONFLICT"
    r = send(c, w, one(c, w, "BRAND-KIT"), item_sha256="0" * 64)
    assert r.status_code == 409 and r.json()["error_code"] == "WORDING_CHANGED"


def test_what_cannot_be_recorded(env):
    c, w = env
    dev, ok = one(c, w, "M44-DEV-TEST"), one(c, w, "TRADING-DIAGRAMS")
    assert send(c, w, dev).json()["error_code"] == "DECIDED_ELSEWHERE"
    assert send(c, w, {**ok, "item_id": "NOT-ON-THE-LIST"}).status_code == 404
    assert send(c, w, ok, note="  .  ").status_code == 422
    assert send(c, w, ok, outcome="approved").status_code == 422
    r = send(c, w, ok, note="use sk-proj-" + "A1b2" * 12)
    assert r.status_code == 422 and "sk-proj" not in r.text
    assert one(c, w, "TRADING-DIAGRAMS")["decision"] is None


def test_only_a_human_platform_administrator_reads_or_records(env):
    c, w = env
    ok = one(c, w, "TRADING-DIAGRAMS")
    for who in [k for k in w.tok if not k.startswith("padmin")]:
        assert c.get(URL, headers=w.h(who)).status_code == 403, who
        assert send(c, w, ok, who=who).status_code == 403, who
    assert c.get(URL).status_code == 401


def test_the_database_keeps_rows_unchanged_and_hidden_from_clients(env, db, admin_engine):
    c, w = env
    if one(c, w, "GOV-PEOPLE")["decision"] is None:
        assert send(c, w, one(c, w, "GOV-PEOPLE")).status_code == 201
    count = text("SELECT count(*) FROM owner_decisions")
    with db.scoped(operator_tenant()) as conn:
        assert conn.execute(count).scalar_one() == 0  # the operator's tenant alone is not enough
        claim(conn, operator_tenant(), platform=True)
        assert conn.execute(count).scalar_one() >= 1
        claim(conn, w.clients[0], platform=True)
        assert conn.execute(count).scalar_one() == 0
    for sql in ("UPDATE owner_decisions SET note='changed'", "DELETE FROM owner_decisions", "TRUNCATE owner_decisions"):
        with pytest.raises(DBAPIError), admin_engine.begin() as conn:
            conn.execute(text(sql))

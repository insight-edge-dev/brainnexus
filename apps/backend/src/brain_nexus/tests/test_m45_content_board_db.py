"""Mission 45: the Content Command Center from the idea to what was learned, its archive and the sources of a piece (throwaway
database). Runs are inserted directly: the point is what the pages read and what a person may do, never a real provider."""

from __future__ import annotations

import json
import secrets
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain.production_b9c import STAGES
from brain_nexus.core.clients import operator_tenant
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.test_m43_content_index import RUN, run

A1, A2, B1 = "brand-m45cb-a1", "brand-m45cb-a2", "brand-m45cb-b1"
WHO = {
    "editor": {"roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": A1},
    "editor2": {"roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": A2},
    "boss": {"roles": ["tenant_admin"], "tenant_id": T1},
    "approver": {"roles": ["sandbox_approver"], "tenant_id": T1},
    "viewer": {"roles": ["client_viewer"], "tenant_id": T1},
    "robot": {"roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": A1, "human": False},
    "other": {"roles": ["publisher", "brand_editor"], "tenant_id": T2, "brand_id": B1},
    "super": {"roles": ["platform_admin"], "tenant_id": operator_tenant()},
}
TOK = {k: secrets.token_urlsafe(32) for k in WHO}
TABLE = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, "actor_id": f"m45cb-{k}", **v} for k, v in WHO.items()}
C = "/sandbox/v1/content"


def h(who: str, key: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": key or f"m45cb-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def api(db, settings, admin_engine):
    for t, b in ((T1, A1), (T1, A2), (T2, B1)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=f"prop-{b}")
    with inprocess.build_client(settings, db, TABLE) as c:
        yield c
    with admin_engine.begin() as conn:  # the downgrades of 0078 and 0048 refuse while these rows exist
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("content_archive_events", "client_content_requests", "knowledge_references"):
            conn.execute(text(f"DELETE FROM {t} WHERE brand_id = ANY(:b)"), {"b": [A1, A2, B1]})


def put(engine, tenant: str, brand: str, topic: str, *, passed: int = 0, status: str = "RUNNING") -> str:
    row = run(tenant, brand, 1, topic=topic, status=status,
              stages=[{"index": i, "key": k, "name": n, "status": "PASS"} for i, k, n in STAGES if i <= passed])
    with engine.begin() as c:
        c.execute(RUN, row)
        c.execute(text("UPDATE brain_executions SET updated_at = now() WHERE execution_id = :e"), {"e": row["e"]})
    return f"pr-{row['e']}"


def get(api, who: str, path: str, **q):
    r = api.get(f"{C}/{path}", params=q, headers=h(who))
    assert r.status_code == 200, r.text
    return r.json()


def act(api, who: str, cid: str, what: str, *, version: int = 1, reason: str | None = None, key: str | None = None, **q):
    return api.post(f"{C}/items/{cid}/{what}", json={"expected_version": version, "reason": reason}, params=q, headers=h(who, key))


def test_the_board_shows_every_step_from_the_idea_on(api, admin_engine):
    asked = api.post(f"{C}/requests", json={"brand_id": A1, "topic": "Board idea about gold", "format": "static"}, headers=h("approver"))
    assert asked.status_code in (200, 201), asked.text
    plan = put(admin_engine, T1, A1, "Board planning", passed=2)
    made = put(admin_engine, T1, A2, "Board rendering", passed=13)
    hidden = put(admin_engine, T2, B1, "Board other client", passed=2)
    b = get(api, "boss", "board", q="Board")
    assert [i["topic"] for i in b["ideas"]] == ["Board idea about gold"] and b["ideas_count"] == 1
    assert b["ideas"][0]["client_name"] is None
    cols = {c["phase"]: c for c in b["columns"]}
    assert list(cols)[0] == "requested" and list(cols)[-2:] == ["performance", "learning"] and len(cols) == 13
    assert [i["content_id"] for i in cols["planning"]["items"]] == [plan] and cols["planning"]["count"] == 1
    assert [i["content_id"] for i in cols["rendering"]["items"]] == [made]
    assert hidden not in json.dumps(b) and b["total"] == 2
    # the list tells the same step, and a card limit never changes a count
    assert [i["content_id"] for i in get(api, "boss", "items", phase="planning", q="Board")["items"]] == [plan]
    for n in range(3):
        put(admin_engine, T1, A1, f"Board more {n}", passed=2)
    more = {c["phase"]: c for c in get(api, "boss", "board", q="Board", per_phase=2)["columns"]}
    assert more["planning"]["count"] == 4 and len(more["planning"]["items"]) == 2
    # scope: a brand's member, another client, and the platform with the client's name
    one = get(api, "editor2", "board", q="Board")
    assert one["total"] == 1 and one["ideas_count"] == 0
    assert get(api, "other", "board", q="Board")["total"] == 1
    every = get(api, "super", "board", q="Board", tenant_id=T1)
    assert every["total"] == 5 and every["ideas"][0]["client_name"]
    assert api.get(f"{C}/board", params={"brand_id": A1}, headers=h("editor2")).status_code == 403
    # a filter that no request can match leaves no idea
    assert get(api, "boss", "board", q="Board", origin="UPLOADED")["ideas_count"] == 0
    assert get(api, "boss", "board", q="Board", platform="whatsapp")["ideas_count"] == 1
    assert get(api, "boss", "board", q="Board", platform="youtube")["ideas_count"] == 0


def test_the_archive_hides_and_brings_back_and_deletes_nothing(api, admin_engine):
    cid = put(admin_engine, T1, A1, "Archive me", passed=5, status="FAILED")
    listed = lambda **q: [i["content_id"] for i in get(api, "boss", "items", q="Archive me", **q)["items"]]  # noqa: E731
    assert listed() == [cid] and listed(archived="true") == []
    item = get(api, "editor", f"items/{cid}")
    assert item["actions"]["archive"]["allowed"] and not item["actions"]["restore"]["allowed"]
    key = f"m45cb-{uuid.uuid4()}"
    done = act(api, "editor", cid, "archive", reason="A newer piece replaced it", key=key)
    assert done.status_code == 200, done.text
    got = done.json()
    assert got["outcome"] == "ARCHIVED" and got["item"]["archived"] is True and got["item"]["archived_by"] == "m45cb-editor"
    assert got["item"]["archive_reason"] == "A newer piece replaced it"
    assert act(api, "editor", cid, "archive", reason="A newer piece replaced it", key=key).json() == got  # the same answer, once
    assert listed() == [] and listed(archived="true") == [cid]
    assert get(api, "boss", "items", q="Archive me")["archived_count"] == 1
    assert get(api, "boss", "board", q="Archive me")["total"] == 0
    regen = got["item"]["actions"]["regenerate"]
    assert regen["allowed"] is False and "archive" in regen["reason"]
    assert api.post(f"{C}/items/{cid}/regenerate", json={"expected_version": 1}, headers=h("editor")).status_code == 409
    again = act(api, "editor", cid, "archive")
    assert again.status_code == 409 and again.json()["error_code"] == "ARCHIVE_NOT_POSSIBLE"
    assert act(api, "boss", cid, "restore").status_code == 200
    assert listed() == [cid] and listed(archived="true") == []
    with admin_engine.connect() as c:
        rows = c.execute(text("SELECT event, actor_id FROM content_archive_events WHERE content_id=:c ORDER BY seq"), {"c": cid}).all()
    assert [tuple(r) for r in rows] == [("archive", "m45cb-editor"), ("restore", "m45cb-boss")]


def test_an_archived_piece_is_back_as_soon_as_somebody_works_on_it(api, admin_engine):
    cid = put(admin_engine, T1, A1, "Archive returns", passed=5, status="FAILED")
    assert act(api, "editor", cid, "archive").status_code == 200
    with admin_engine.begin() as c:
        c.execute(text("UPDATE brain_executions SET status='RUNNING', updated_at=now() WHERE execution_id=:e"), {"e": cid[3:]})
    got = get(api, "boss", "items", q="Archive returns")
    assert [i["content_id"] for i in got["items"]] == [cid] and got["archived_count"] == 0


def test_who_may_not_archive_and_what_can_not_be_archived(api, admin_engine):
    cid = put(admin_engine, T1, A1, "Archive refused", passed=5, status="FAILED")
    for who, code in (("viewer", 403), ("approver", 403), ("robot", 403), ("editor2", 404), ("other", 404)):
        assert act(api, who, cid, "archive").status_code == code, who
    r = act(api, "super", cid, "archive", tenant_id=T1)
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    assert act(api, "editor", cid, "archive", version=2).status_code == 409
    assert act(api, "editor", cid, "restore").status_code == 409  # it is not in the archive
    assert act(api, "editor", cid, "archive", reason="x").status_code == 422
    busy = put(admin_engine, T1, A1, "Archive busy", passed=5)
    r = act(api, "editor", busy, "archive")
    assert r.status_code == 409 and r.json()["error_code"] == "ARCHIVE_NOT_POSSIBLE"
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM content_archive_events WHERE content_id = ANY(:c)"), {"c": [cid, busy]}).scalar() == 0


def test_archive_records_stay_in_their_brand_and_never_change(api, db, admin_engine):
    cid = put(admin_engine, T1, A1, "Archive record", passed=5, status="FAILED")
    assert act(api, "editor", cid, "archive").status_code == 200
    count = "SELECT count(*) FROM content_archive_events WHERE content_id = :c"
    for t, b, n in ((T1, A1, 1), (T1, A2, 0), (T2, B1, 0)):
        with db.scoped(t, b) as c:
            assert c.execute(text(count), {"c": cid}).scalar() == n
    row = ("INSERT INTO content_archive_events (tenant_id, brand_id, content_id, event, content_version, actor_id, actor_human)"
           " VALUES (:t, :b, :c, 'restore', 1, 'x', :h)")
    for sql, args in (("DELETE FROM content_archive_events WHERE content_id = :c", {"c": cid}),
                      (row, {"t": T1, "b": A2, "c": cid, "h": True}), (row, {"t": T1, "b": A1, "c": cid, "h": False})):
        with pytest.raises(DBAPIError), db.scoped(T1, A1) as c:
            c.execute(text(sql), args)


def test_a_piece_names_the_sources_it_was_made_from(api, admin_engine):
    cid = put(admin_engine, T1, A1, "Piece with sources", passed=15, status="FAILED")
    ref = {"t": T1, "b": A1, "e": cid[3:]}
    with admin_engine.begin() as c:
        for step, role, usage in (("s1", "C04", "provided"), ("s2", "C09", "cited")):
            c.execute(text(
                "INSERT INTO knowledge_references (tenant_id, brand_id, execution_id, step_id, role_id, usage, purpose, level,"
                " item_ref, item_id, title, source_label, source_kind, permission_basis, freshness, claim_support, synthetic,"
                " composer_version) VALUES (:t, :b, CAST(:e AS uuid), :s, :r, :u, 'claims', 'brand', 'memory:1', 'memory-1',"
                " 'Fees of the plan', 'Price list', 'client_document', 'client_owned', 'fresh', :claim, true, 'v1')"),
                {**ref, "s": step, "r": role, "u": usage, "claim": usage == "cited"})
    src, = get(api, "editor", f"items/{cid}")["about"]["internal"]["research"]
    assert src["title"] == "Fees of the plan" and src["usage"] == "cited" and src["supports_claims"] is True
    assert src["used_by"] == ["C04", "C09"] and src["used_at"] and src["synthetic"] is True
    assert get(api, "viewer", f"items/{cid}")["about"]["internal"] is None  # a client viewer sees that there are sources, not which

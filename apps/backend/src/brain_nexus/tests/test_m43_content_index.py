"""Mission 43 lane D: the Content Command Center filters, counts and pages in the database (throwaway DB).

Records are inserted directly: what a real run writes is covered by ``test_m41_content_api``. The point here is the
index: complete for any number of records, kept up to date by the source tables' triggers, and never across clients.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, text

from brain_nexus.agents.central_brain.production_b9c import STAGES
from brain_nexus.core import content_index
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.content_items import ContentCenter
from brain_nexus.core.contracts import Scope

A, B = "tenant-m43-index-a", "tenant-m43-index-b"
A1, A2, B1 = "brand-m43-index-a1", "brand-m43-index-a2", "brand-m43-index-b1"
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
RUN = text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id,"
           " idempotency_key, request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, result,"
           " created_at, updated_at) VALUES (:e, :t, :b, NULL, 'm43-author', 'c', :k, :h, :w, 'PROD', :st,"
           " CAST(:o AS jsonb), CAST(:r AS jsonb), :at, :at)")


def who(tenant: str, brand: str | None = None, role: str = "tenant_admin") -> Principal:
    return Principal(actor_id=f"m43-{role}", roles=frozenset({role}), human=True,
                     scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))


def run(tenant: str, brand: str, n: int, *, key: str | None = None, status: str = "RUNNING", topic: str | None = None,
        state: dict | None = None, stages: list | None = None) -> dict:
    e = uuid.uuid4()
    return {"e": e, "t": tenant, "b": brand, "k": key or f"m43-{e}", "h": "0" * 64, "w": f"m43-{e}", "st": status,
            "o": json.dumps({"kind": "production_run_b9c", "pipeline": "static" if n % 2 else "shorts",
                             "topic": topic or f"Topic {n:04d}"}),
            "r": json.dumps({"run_status": "RUNNING", "stages": stages or [], "state": state or {}}),
            "at": T0 + timedelta(minutes=n)}


@pytest.fixture(scope="module")
def center(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:a, 'Index one'), (:b, 'Index two')"),
                  {"a": A, "b": B})
        c.execute(text("INSERT INTO brands VALUES (:x, :a, 'One'), (:y, :a, 'Two'), (:z, :b, 'Three')"),
                  {"x": A1, "y": A2, "z": B1, "a": A, "b": B})
    return ContentCenter(db, settings)


@pytest.fixture(scope="module")
def many(center, admin_engine):
    rows = [run(A, A1 if n < 900 else A2, n, status="FAILED" if n % 10 == 0 else "RUNNING") for n in range(1000)]
    with admin_engine.begin() as c:
        c.execute(RUN, rows + [run(B, B1, n) for n in range(3)])
    return rows


def waiting(engine, tenant: str) -> int:
    with engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM content_index_dirty WHERE tenant_id = :t"), {"t": tenant}
                         ).scalar_one()


def test_a_first_build_larger_than_one_read_is_reported_and_continues(center, many, admin_engine, monkeypatch):
    monkeypatch.setattr(content_index, "BATCH", 300)
    monkeypatch.setattr(content_index, "MAX_BATCHES", 1)
    p = who(A)
    first = center.list(p, limit=5)
    assert first["truncated"] is True and first["total"] == 300  # incomplete, and it says so
    assert [i["topic"] for i in first["items"]] == [f"Topic {n:04d}" for n in range(999, 994, -1)]  # newest first
    assert center.overview(p)["truncated"] is True
    while center.list(p, limit=1)["truncated"]:
        pass
    assert waiting(admin_engine, A) == 0


def test_every_record_is_reachable_and_counted(center, many):
    p = who(A)
    got = center.list(p, limit=100)
    assert got["total"] == 1000 and got["truncated"] is False
    seen = [i["content_id"] for off in range(0, 1000, 100) for i in center.list(p, limit=100, offset=off)["items"]]
    assert seen == [f"pr-{r['e']}" for r in reversed(many)]
    assert center.list(p, limit=10, offset=1000)["items"] == []
    counts = {s["status"]: s["count"] for s in got["status_counts"]}
    assert counts["failed"] == 100 and sum(counts.values()) == 1000
    failed = center.list(p, status=["failed"], limit=2)
    assert failed["total"] == 100 and {s["status"]: s["count"] for s in failed["status_counts"]} == counts
    ov = center.overview(p)
    assert ov["items"] == 1000 and {s["status"]: s["count"] for s in ov["status_counts"]} == counts


def test_filters_run_in_the_database(center, many):
    p = who(A)
    assert center.list(p, brand_id=A2)["total"] == 100
    assert center.list(p, fmt="static")["total"] == 500 and center.list(p, platform="youtube")["total"] == 500
    assert [i["topic"] for i in center.list(p, q="TOPIC 0007")["items"]] == ["Topic 0007"]
    assert center.list(p, q="100%")["total"] == 0  # a search term is text, never a pattern
    day = center.list(p, created_from=T0 + timedelta(minutes=10), created_to=T0 + timedelta(minutes=20))
    assert [i["topic"] for i in day["items"]] == [f"Topic {n:04d}" for n in range(19, 9, -1)]
    # the filter choices stay those of the whole scope
    f = center.list(p, q="Topic 0007")["facets"]
    assert {b["id"]: b["label"] for b in f["brands"]} == {A1: "One", A2: "Two"} and len(f["formats"]) == 2


def test_an_up_to_date_client_is_read_in_one_transaction_and_an_error_leaves_none_open(center, many, monkeypatch):
    """Finding a client's index up to date and reading it is one unit of work; an error on the way gives the connection back."""
    p, begun, asked = who(B), [], []
    center.list(p)  # up to date from here on
    engine = center.db.engine
    begin, sent = (lambda _c: begun.append(1)), (lambda _c, _cur, statement, *_: asked.append(statement))
    event.listen(engine, "begin", begin)
    event.listen(engine, "before_cursor_execute", sent)
    try:
        none = center.list(p, q="no piece has these words")
    finally:
        event.remove(engine, "begin", begin)
        event.remove(engine, "before_cursor_execute", sent)
    assert none["items"] == [] and none["total"] == 0 and len(begun) == 1
    assert not [s for s in asked if "ORDER BY updated_at" in s]  # nothing counted: no page is asked for
    held = engine.pool.checkedout()

    def broken(*_a, **_k):
        raise RuntimeError("broken on purpose")

    monkeypatch.setattr(content_index, "search", broken)
    with pytest.raises(RuntimeError, match="on purpose") as failed:
        center.list(p)
    assert engine.pool.checkedout() == held and failed.value  # given back although the error is still being looked at


def test_scope_is_kept(center, many):
    assert center.list(who(A, A2))["total"] == 100
    other = center.list(who(B))
    assert other["total"] == 3 and {i["tenant_id"] for i in other["items"]} == {B}
    assert {c["id"] for c in other["facets"]["clients"]} == {B}
    admin = who(operator_tenant(), role="platform_admin")
    both = center.list(admin, q="Topic 000", limit=100)
    mine = [i for i in both["items"] if i["tenant_id"] in (A, B)]
    assert len([i for i in mine if i["tenant_id"] == B]) == 3 and len(mine) == 13
    stamps = [i["updated_at"] for i in both["items"]]
    assert stamps == sorted(stamps, reverse=True)  # merged across clients
    assert {i["client_name"] for i in mine} == {"Index one", "Index two"}


def test_a_changed_record_changes_the_list(center, many, admin_engine):
    """An approval, its decision, and a schedule reach the item through the records' triggers."""
    p, aid, iid = who(B), uuid.uuid4(), uuid.uuid4()
    row = run(B, B1, 50, topic="Approval item", state={"approval_id": str(aid), "schedule": {"intent_id": str(iid)}},
              stages=[{"index": i, "key": k, "name": n, "status": "PASS"} for i, k, n in STAGES if i < 16])  # all made
    shown = lambda: center.list(p, q="Approval item")["items"][0]  # noqa: E731
    status = lambda: shown()["status"]  # noqa: E731
    with admin_engine.begin() as c:
        c.execute(RUN, row)
    assert "is being created" in shown()["status_reason"]  # everything is made, no approval record yet
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, asset_sha256, author_id,"
                       " risk_class, level, decision, source, synthetic) VALUES (:a, :t, :b, 'm43', :h, 'm43-author',"
                       " 'standard', 'sandbox_review', 'PENDING', 'SYNTHETIC', true)"),
                  {"a": aid, "t": B, "b": B1, "h": "b" * 64})
    assert status() == "awaiting_approval" and "independent approver" in shown()["status_reason"]
    assert center.list(p, status=["awaiting_approval"])["total"] == 1
    with admin_engine.begin() as c:
        c.execute(text("UPDATE brain_executions SET status = 'FAILED' WHERE execution_id = :e"), {"e": row["e"]})
    assert status() == "failed" and center.list(p, status=["awaiting_approval"])["total"] == 0
    assert waiting(admin_engine, B) == 0


def test_a_run_moves_to_the_automation_run_that_started_it(center, many, admin_engine):
    p, auto, root, retry = who(B), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    row = run(B, B1, 60, topic="Automated item")
    with admin_engine.begin() as c:
        c.execute(RUN, row)
    assert [i["content_id"] for i in center.list(p, q="Automated item")["items"]] == [f"pr-{row['e']}"]
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id, status,"
                       " created_by) VALUES (:a, :t, :b, 'M43 daily', 'whatsapp-daily-tip', 'active', 'm43')"),
                  {"a": auto, "t": B, "b": B1})
        for rid, key, n, detail in ((root, f"m43-auto-{root}", 1, {}),
                                    (retry, f"m43-auto-{root}:retry:1", 2, {"result": {"run_id": str(row["e"])}})):
            c.execute(text("INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id,"
                           " automation_version, trigger, idempotency_key, status, attempt, detail, created_by) VALUES"
                           " (:r, :t, :b, :a, 1, 'manual', :k, 'running', :n, CAST(:d AS jsonb), 'm43')"),
                      {"r": rid, "t": B, "b": B1, "a": auto, "k": key, "n": n, "d": json.dumps(detail)})
    got = center.list(p, automation_id=str(auto))
    assert [(i["content_id"], i["versions_count"]) for i in got["items"]] == [(f"ar-{root}", 2)]  # one item, no copies
    assert center.list(p, q="Automated item")["total"] == 1
    assert {"id": str(auto), "label": "M43 daily"} in got["facets"]["automations"]
    # a record whose result names no real run never hides the client's list
    odd = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version,"
                       " trigger, idempotency_key, status, attempt, detail, created_by) SELECT :r, tenant_id, brand_id,"
                       " automation_id, 1, 'manual', :k, 'failed', 1, CAST(:d AS jsonb), 'm43' FROM automation_runs"
                       " WHERE run_id = :s"), {"r": odd, "k": f"m43-odd-{odd}", "s": root,
                                               "d": json.dumps({"result": {"run_id": "not-a-run"}})})
    assert center.list(p, automation_id=str(auto))["total"] == 2
    with admin_engine.begin() as c:
        c.execute(text("DELETE FROM automation_runs WHERE run_id = :r"), {"r": odd})
    # a later change of the production run alone is traced back to the same item
    with admin_engine.begin() as c:
        c.execute(text("UPDATE brain_executions SET status = 'FAILED' WHERE execution_id = :e"), {"e": row["e"]})
    assert [(i["content_id"], i["status"]) for i in center.list(p, automation_id=str(auto))["items"]] == [
        (f"ar-{root}", "failed")]


def test_a_regeneration_is_a_version_and_not_a_second_item(center, many, admin_engine):
    p = who(B)
    one = run(B, B1, 70, topic="Original item")
    with admin_engine.begin() as c:
        c.execute(RUN, one)
    assert center.list(p, q="Original item")["total"] == 1
    two = run(B, B1, 71, topic="Original item")
    with admin_engine.begin() as c:
        c.execute(RUN, two)
        c.execute(text("INSERT INTO content_revisions (revision_id, tenant_id, brand_id, content_id, kind,"
                       " source_run_id, source_version, new_run_id, feedback, requested_by, requested_human, synthetic)"
                       " VALUES (:i, :t, :b, :c, 'regeneration', :s, 1, :n, 'A shorter hook, please.', 'm43', true,"
                       " true)"), {"i": uuid.uuid4(), "t": B, "b": B1, "c": f"pr-{one['e']}", "s": one["e"],
                                   "n": two["e"]})
    got = center.list(p, q="Original item")
    assert [(i["content_id"], i["versions_count"]) for i in got["items"]] == [(f"pr-{one['e']}", 2)]
    assert got["total"] == 1


HOLD = "tenant-m43-hold-"


@pytest.fixture
def clients(center, admin_engine):
    """``clients(names, held)``: clients with that many failed runs each, older than anything else here, their times in turn."""
    def make(names: list[str], held: int, stages: list | None = None) -> list[dict]:
        rows = [{**run(HOLD + x, f"brand-m43-hold-{x}", n, status="FAILED", stages=stages), "at": T0 - timedelta(days=900) + timedelta(minutes=n, seconds=i)}
                for i, x in enumerate(names) for n in range(held)]
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :n)"), [{"t": HOLD + x, "n": f"Client {x}"} for x in names])
            c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Hold')"), [{"b": f"brand-m43-hold-{x}", "t": HOLD + x} for x in names])
            if rows:
                c.execute(RUN, rows)
        return rows

    yield make
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("content_index", "content_index_dirty", "brain_executions", "brands", "tenants"):
            c.execute(text(f"DELETE FROM {t} WHERE tenant_id LIKE :t"), {"t": HOLD + "%"})


def test_what_is_on_hold_with_all_clients_reads_only_the_pieces_it_lists(center, many, clients, db, settings, monkeypatch):
    """Mission 45: the platform administrator's list. A client with nothing on hold costs one short transaction, and the pieces
    behind the end of the list are counted but not opened."""
    from brain_nexus.core import work_holds

    p, opened, asked = who(operator_tenant(), role="platform_admin"), [], []
    rows = clients([f"{i:02d}" for i in range(5)], 8)
    monkeypatch.setattr(work_holds, "LIMIT", 30)
    standing = ContentCenter.standing
    monkeypatch.setattr(ContentCenter, "standing", lambda self, p, tid, ids, **k: opened.extend(ids) or standing(self, p, tid, ids, **k))
    work_holds.holds(db, settings, p)  # brings the index of every client up to date
    opened.clear()
    got = work_holds.holds(db, settings, p)
    oldest = [f"pr-{r['e']}" for r in sorted(rows, key=lambda r: r["at"])[:30]]
    assert [x["content_id"] for x in got["items"]] == oldest and sorted(opened) == sorted(oldest)
    assert got["total"] >= 40 and got["complete"] is False  # it says that there are more
    assert {x["client_name"] for x in got["items"]} == {f"Client {i:02d}" for i in range(5)}

    def questions() -> int:
        asked.clear()
        note = lambda _c, _cur, sql, *_a: asked.append(sql)  # noqa: E731
        event.listen(db.engine, "before_cursor_execute", note)
        try:
            assert [x["content_id"] for x in work_holds.holds(db, settings, p)["items"]] == oldest
        finally:
            event.remove(db.engine, "before_cursor_execute", note)
        return len(asked)

    before = questions()
    clients([f"empty-{i}" for i in range(10)], 0)
    assert questions() - before <= 3 * 10  # the scope, what changed, what is on hold

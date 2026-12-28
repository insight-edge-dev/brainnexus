"""Mission 45 (blocker RL08, corrected behaviour IR10-A): approvals and rights that ended, the posts that depend on them, and an
incident that never touches a delivery (throwaway database, everything synthetic, nothing is sent)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.guardian import checks as CH
from brain_nexus.core.guardian import endings as EN
from brain_nexus.core.guardian import incidents as INC
from brain_nexus.media import rights_records as RR
from brain_nexus.tests.test_m45_guardian_db import (G, H, Switch, c, incident, no, ok, open_alerts, people, publish, q,
                                                    two_clients)  # noqa: F401

NOW = datetime.now(timezone.utc)
A, B = "m45i", "m45j"
people(A, B)
PAST, SOON = NOW - timedelta(hours=2), NOW + timedelta(days=3)


@pytest.fixture(scope="module")
def world(c):  # noqa: F811
    return two_clients(c, A, B)


@pytest.fixture(scope="module")
def sweep(db, settings, c, world):  # noqa: F811
    return CH.Checks(db, settings).endings


@pytest.fixture(autouse=True)
def clean(admin_engine, world):
    yield
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("guardian_end_items", "guardian_endings", "guardian_alert_events", "guardian_alerts", "publication_job_events",
                  "publication_jobs", "approvals", "media_rights_decisions", "media_assets"):
            x.execute(text(f"DELETE FROM {t} WHERE tenant_id IN (:a, :b)" if t != "approvals" else
                           "DELETE FROM approvals WHERE author_id = 'm45e'"), {} if t == "approvals" else dict(zip("ab", world, strict=True)))


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def approval(admin_engine, cid: str, expires: datetime | None, asset: str) -> uuid.UUID:
    i = uuid.uuid4()
    q(admin_engine, "INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, asset_sha256, author_id, approver_id, approver_role,"
      " approver_human, risk_class, level, decision, source, synthetic, expires_at) VALUES (:i, :t, :b, 'piece', :h, 'm45e', 'm45e-2',"
      " 'sandbox_approver', true, 'standard', 'L3_human', 'GO', 'SANDBOX', true, :x)", i=i, t=cid, b=f"{cid}-one", h=asset, x=expires)
    return i


def picture(admin_engine, cid: str, name: str) -> str:
    """A real picture that a person added."""
    q(admin_engine, "INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, byte_size, source, license_status,"
      " synthetic, provenance, rights_status, retention_days, expires_at, registered_by, registered_human) VALUES (:i, :t, :b, :s, 'local',"
      " :s, 10, 'manual_upload', 'PENDING', false, CAST(:p AS jsonb), 'BLOCKED', 365, now() + interval '365 days', 'm45e', true)",
      i=uuid.uuid4(), t=cid, b=f"{cid}-one", s=sha(name), p=json.dumps({"source": "manual_upload", "synthetic": False, "derived_from": []}))
    return sha(name)


def right(admin_engine, cid: str, s: str, decision: str, expires: datetime | None = None) -> None:
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))  # an end in the past cannot be entered by the ordinary way
        x.execute(text(
            "INSERT INTO media_rights_decisions (decision_id, asset_id, tenant_id, brand_id, sha256, decision, uses, evidence_ref,"
            " expires_at, reason, decided_by, actor_human, created_at) SELECT :d, asset_id, tenant_id, brand_id, sha256, :dec, :u, :e, :x,"
            " 'test', 'm45e-2', true, :at FROM media_assets WHERE tenant_id=:t AND sha256=:s"),
            {"d": uuid.uuid4(), "dec": decision, "u": ["whatsapp", "youtube"] if decision == "CLEARED" else [], "x": expires, "t": cid, "s": s,
             "e": "contract-7" if decision == "CLEARED" else None, "at": NOW - timedelta(days=9) if decision == "CLEARED" and expires and
             expires < NOW else datetime.now(timezone.utc)})


def job(admin_engine, world, cid: str, state: str, *, file: str | None = None, ap: uuid.UUID | None = None, synthetic=True) -> str:  # noqa: F811
    j, body = uuid.uuid4(), {"text": f"post {uuid.uuid4()}", "files": [{"sha256": file}] if file else []}
    sent = state == "PUBLISHED"
    q(admin_engine, "INSERT INTO publication_jobs (job_id, tenant_id, brand_id, platform, account_id, idempotency_key, billable_key,"
      " request_sha256, asset_sha256, content_version, format, content, approval_id, state, platform_ref, receipt, automated, synthetic,"
      " created_by) VALUES (:j, :t, :b, 'whatsapp', :a, :k, :h1, :h2, :h, 1, 'whatsapp_text', CAST(:c AS jsonb), :ap, :s, :ref,"
      " CAST(:r AS jsonb), false, :syn, 'm45e')", j=j, t=cid, b=f"{cid}-one", a=world[cid]["account"], k=f"m45e-{j}", h1=sha(f"1{j}"),
      h2=sha(f"2{j}"), h=sha(body["text"]), c=json.dumps(body), ap=ap, s=state, ref=f"ref-{j}" if sent else None,
      r=json.dumps({"id": str(j)}) if sent else None, syn=synthetic)
    return str(j)


def now_of(admin_engine, j: str) -> dict:
    return dict(q(admin_engine, "SELECT * FROM publication_jobs WHERE job_id=:j", j=uuid.UUID(j))[0])


def test_a_post_whose_approval_ended_waits_once_and_others_go_on(world, sweep, admin_engine, db):  # noqa: F811
    old = job(admin_engine, world, A, "PENDING", ap=approval(admin_engine, A, PAST, sha("x")))
    good = job(admin_engine, world, A, "PENDING", ap=approval(admin_engine, A, SOON, sha("y")))
    other = job(admin_engine, world, B, "PENDING", ap=approval(admin_engine, B, PAST, sha("x")))
    assert sweep.sweep(A, f"{A}-one") == {"jobs": 2, "held": 1}
    assert [(now_of(admin_engine, j)["state"], now_of(admin_engine, j)["last_code"]) for j in (old, good, other)] == [
        ("HELD", "APPROVAL_EXPIRED"), ("PENDING", None), ("PENDING", None)]
    before = now_of(admin_engine, old)
    for _ in range(3):  # a restart, a replay
        assert sweep.sweep(A, f"{A}-one")["held"] == 0
    assert now_of(admin_engine, old) == before
    assert q(admin_engine, "SELECT count(*) AS n FROM guardian_endings WHERE tenant_id=:t", t=A)[0]["n"] == 1
    assert q(admin_engine, "SELECT count(*) AS n FROM publication_job_events WHERE job_id=:j AND event='held'", j=uuid.UUID(old))[0]["n"] == 1
    assert [a["kind"] for a in open_alerts(db, A, "ending")] == ["ending.posts_wait"] and not open_alerts(db, B, "ending")


def test_a_right_that_ended_holds_what_waits_and_lists_what_is_public(c, world, sweep, admin_engine, db):  # noqa: F811
    pic, fine, back = (picture(admin_engine, A, n) for n in ("ended", "fine", "taken back"))
    right(admin_engine, A, pic, "CLEARED", PAST)
    right(admin_engine, A, fine, "CLEARED", SOON)
    right(admin_engine, A, back, "CLEARED", SOON)
    right(admin_engine, A, back, "REVOKED")
    waits, good = job(admin_engine, world, A, "PENDING", file=pic), job(admin_engine, world, A, "PENDING", file=fine)
    public, unknown = job(admin_engine, world, A, "PUBLISHED", file=back, synthetic=False), job(admin_engine, world, A, "RECONCILE_REQUIRED", file=pic, synthetic=False)
    practice = job(admin_engine, world, A, "PUBLISHED", file=pic)
    before = [now_of(admin_engine, j) for j in (public, unknown, practice, good)]
    for _ in range(2):
        sweep.sweep(A, f"{A}-one")
    assert (now_of(admin_engine, waits)["state"], now_of(admin_engine, waits)["last_code"]) == ("HELD", "RIGHTS_ENDED")
    assert [now_of(admin_engine, j) for j in (public, unknown, practice, good)] == before  # a delivery and its receipt never change
    d = ok(c.get(f"{G}/endings", headers=H(f"{A}:author")))
    assert {(i["job_id"], i["todo"], i["why"]) for i in d["items"]} == {(public, "take_down_or_renew", "revoked"), (unknown, "find_out", "expired")}
    assert [w["job_id"] for w in d["waiting"]] == [waits]
    other = ok(c.get(f"{G}/endings", headers=H(f"{B}:author")))
    assert other["items"] == [] and other["waiting"] == []
    no(c.get(f"{G}/endings?tenant_id={A}", headers=H(f"{B}:author")), 403, "SCOPE_DENIED")
    assert sorted(a["severity"] for a in open_alerts(db, A, "ending")) == ["critical", "critical", "warning"]

    i = next(x["item_id"] for x in d["items"] if x["job_id"] == public)
    at, say = f"{G}/endings/{i}", {"tenant_id": A, "outcome": "renewed", "note": "the contract was renewed", "observed_at": datetime.now(timezone.utc).isoformat()}
    no(c.post(f"{at}/confirm", headers=H(f"{A}:admin"), json={"tenant_id": A}), 409, "WRONG_STATE")
    no(c.post(f"{at}/report", headers=H(f"{B}:admin"), json=say), 403, "SCOPE_DENIED")
    no(c.post(f"{at}/report", headers=H(f"{B}:admin"), json={**say, "tenant_id": B}), 404, "NOT_FOUND")
    no(c.post(f"{at}/report", headers=H(f"{A}:approver"), json=say), 403, "ROLE_REQUIRED")
    no(c.post(f"{at}/report", headers=H(f"{A}:admin"), json={**say, "observed_at": SOON.isoformat()}), 422, "VALIDATION_FAILED")
    assert ok(c.post(f"{at}/report", headers=H(f"{A}:admin"), json=say))["state"] == "reported"
    no(c.post(f"{at}/confirm", headers=H(f"{A}:admin"), json={"tenant_id": A}), 403, "SECOND_PERSON_REQUIRED")
    no(c.post(f"{at}/confirm", headers=H(f"{A}:approver"), json={"tenant_id": A}), 409, "RIGHTS_ENDED")  # nobody recorded a renewal
    ok(c.post(f"{at}/report", headers=H(f"{A}:admin"), json={**say, "outcome": "taken_down", "note": "I deleted the post"}))
    assert ok(c.post(f"{at}/confirm", headers=H(f"{A}:approver"), json={"tenant_id": A}))["state"] == "settled"
    no(c.post(f"{at}/report", headers=H(f"{A}:admin"), json=say), 409, "WRONG_STATE")
    sweep.sweep(A, f"{A}-one")  # it does not come back
    assert {x["state"] for x in ok(c.get(f"{G}/endings", headers=H("one")))["items"]} == {"settled", "open"}
    assert now_of(admin_engine, public) == before[0]
    with pytest.raises(DBAPIError), db.scoped(A) as conn:
        conn.execute(text("UPDATE guardian_end_items SET state='open' WHERE item_id=:i"), {"i": i})


def test_the_gate_refuses_an_ended_right_also_when_no_sweep_ran(world, admin_engine, db):  # noqa: F811
    pic = picture(admin_engine, A, "gate")
    body = [{"files": [{"sha256": pic}]}]

    def ask(cid: str):
        with db.scoped(cid, f"{cid}-one") as conn:
            return EN.rights_refusal(conn, cid, f"{cid}-one", body, sha("post"))
    right(admin_engine, A, pic, "CLEARED", SOON)
    assert ask(A) is None
    right(admin_engine, A, pic, "RESTRICTED")
    assert ask(A) == "RIGHTS_ENDED" and ask(B) is None
    right(admin_engine, A, pic, "CLEARED", SOON)  # renewed
    assert ask(A) is None


def test_the_publish_gate_asks_about_rights(world, admin_engine, db, settings):  # noqa: F811
    pic = picture(admin_engine, A, "asked")
    right(admin_engine, A, pic, "REVOKED")
    assert publish(db, settings, admin_engine, world, A, f"picture {pic}") == ("HOLD", "RIGHTS_ENDED")
    assert publish(db, settings, admin_engine, world, A, "no picture") == ("ALLOW", "SANDBOX_DELIVERED")


@pytest.mark.parametrize("record", [{"provider_id": "openai"}, {"source": "somewhere"}, [], "text", None, {"source": "manual_upload", "derived_from": 7}])
def test_a_record_of_origin_that_cannot_be_read_refuses_and_never_breaks_or_permits(world, sweep, admin_engine, db, settings, record):  # noqa: F811
    pic = picture(admin_engine, A, "unreadable")
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE media_assets SET provenance = CAST(:p AS jsonb) WHERE sha256=:s"), {"p": json.dumps(record), "s": pic})
    right(admin_engine, A, pic, "CLEARED", SOON)  # a person cleared it: that alone does not make the record readable
    with db.scoped(A, f"{A}-one") as conn:
        got = RR.effective(conn, A, f"{A}-one", pic)
    assert (got["status"], got["uses"], got["reasons"][0]) == ("BLOCKED", [], RR.UNREADABLE)
    assert publish(db, settings, admin_engine, world, A, f"picture {pic}") == ("HOLD", "RIGHTS_UNREADABLE")
    assert publish(db, settings, admin_engine, world, A, "no picture beside it") == ("ALLOW", "SANDBOX_DELIVERED")
    right(admin_engine, A, pic, "REVOKED")
    waits = job(admin_engine, world, A, "PENDING", file=pic)
    sweep.sweep(A, f"{A}-one")
    assert (now_of(admin_engine, waits)["state"], now_of(admin_engine, waits)["last_code"]) == ("HELD", "RIGHTS_ENDED")


def test_a_brand_that_fails_is_counted_and_the_others_are_swept(world, sweep, admin_engine, db, monkeypatch):  # noqa: F811
    late = job(admin_engine, world, B, "PENDING", ap=approval(admin_engine, B, PAST, sha("z")))
    real = type(sweep).sweep
    monkeypatch.setattr(type(sweep), "sweep", lambda self, t, b: 1 / 0 if t == A else real(self, t, b))
    assert sweep.run()["failed"] == 1 and now_of(admin_engine, late)["state"] == "HELD"
    assert sweep.last()["failed"] == 1 and sweep.last(NOW + timedelta(hours=1))["running"] is False
    monkeypatch.undo()
    assert sweep.run()["failed"] == 0


def test_an_incident_never_opens_a_delivery_again(c, world, admin_engine, db, settings, monkeypatch):  # noqa: F811
    """IR10-A: stopping, closing and letting work go on leave a delivery and its receipt as they are; nothing is sent twice."""
    if importlib.util.find_spec("brain_nexus.core.work_control") is None:  # the CONTROL lane's switch is not merged here yet
        sw = Switch()
        monkeypatch.setattr(INC, "_switch", lambda: sw)
    done = job(admin_engine, world, A, "PUBLISHED", synthetic=False)
    assert publish(db, settings, admin_engine, world, A, "sent before the incident") == ("ALLOW", "SANDBOX_DELIVERED")

    def deliveries():
        return (now_of(admin_engine, done), q(admin_engine, "SELECT * FROM publish_records WHERE tenant_id=:t ORDER BY idempotency_key", t=A),
                q(admin_engine, "SELECT count(*) AS n FROM publication_job_events WHERE tenant_id=:t", t=A)[0]["n"])
    before = deliveries()
    i = ok(c.post(f"{G}/incidents", headers=H("one"), json=incident(scope_key=f"{A}-one", tenant_id=A)), 201)["incident_id"]
    at, act = f"{G}/incidents/{i}", {"tenant_id": A, "reason": "to be sure of it"}
    ok(c.post(f"{at}/freeze", headers=H("one"), json=act))
    ok(c.post(f"{at}/repair", headers=H("one"), json={"tenant_id": A, "repair": "The cause is gone now.", "proof": "seen today", "cause": "other"}))
    assert ok(c.post(f"{at}/close", headers=H("two"), json=act))["work_stopped"] is True
    assert ok(c.post(f"{at}/release", headers=H("two"), json=act))["work_stopped"] is False
    assert deliveries() == before

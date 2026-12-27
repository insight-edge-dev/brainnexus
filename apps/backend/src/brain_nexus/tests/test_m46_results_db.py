"""What a journey rests on and what of it is read from the database (Mission 46). As in ``test_m45_conversions``: rows in the throwaway
database, a key made here, no website, nothing leaves the process."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.publishing import conversions as C
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m45_conversions import B, B2, KEY_REF, NOW, PAGE, entry, event, http, journey, piece, ready, send, visit  # noqa: F401


def change(admin_engine, sql, **a):
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(sql), a)


def by_hand(db, name, v, kind, at, clock, **kw):
    p = Principal(actor_id="actor-m46-hand", roles=frozenset({"publisher"}), human=True, scope=Scope(tenant_id=T1, brand_id=B, property_id=None))
    return C.Conversions(db, {}, clock=lambda: clock).record(p, B, journey=name, visit=v, kind=kind, occurred_at=at, evidence_ref="shop export", **kw)


def test_a_piece_whose_approval_fell_counts_nothing_new_and_gives_back(http, ready, admin_engine):  # noqa: F811
    job, aid = piece(admin_engine, real=True), uuid.uuid4()
    change(admin_engine, "INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, author_id, approver_human, risk_class, level, decision,"
           " source, synthetic, expires_at) VALUES (:a, :t, :b, 'test', 'author', true, 'standard', 'L3', 'GO', 'TEST', false, now() - interval '1 day')",
           a=aid, t=T1, b=B)
    change(admin_engine, "UPDATE publication_jobs SET approval_id=:a WHERE job_id=:j", a=aid, j=job)
    try:
        entry(http, "journey", "approval-falls", journey(job))  # that its last day passed after the publication changes nothing
        v = visit()
        sale = event("approval-falls", v, "conversion", NOW())
        assert send(http, event("approval-falls", v)).json()["counted"] is True and send(http, sale).json()["counted"] is True
        change(admin_engine, "UPDATE approvals SET decision='REVOKED' WHERE approval_id=:a", a=aid)
        assert send(http, event("approval-falls")).json()["error_code"] == "PIECE_WITHDRAWN"
        assert entry(http, "journey", "approval-falls-2", journey(job), code=409)["error_code"] == "PIECE_WITHDRAWN"
        assert send(http, event("approval-falls", v, "reversal", NOW(), sale["event_id"])).json()["counted"] is True
    finally:
        change(admin_engine, "DELETE FROM approvals WHERE approval_id=:a", a=aid)


def test_a_private_video_and_a_post_nobody_has_seen_yet(http, ready, admin_engine):  # noqa: F811
    job = piece(admin_engine, real=True)
    seen = NOW() - timedelta(hours=2)
    receipt = "UPDATE publication_jobs SET receipt = receipt || jsonb_build_object(CAST(:k AS text), CAST(:v AS text)) WHERE job_id=:j"
    change(admin_engine, receipt, k="observed_at", v=seen.isoformat(), j=job)
    entry(http, "journey", "seen-late", journey(job))
    assert send(http, event("seen-late", at=seen - timedelta(minutes=5))).json()["error_code"] == "EVENT_TIME"
    assert send(http, event("seen-late", at=seen + timedelta(minutes=5))).json()["counted"] is True
    change(admin_engine, receipt, k="privacy_status", v="private", j=job)
    assert send(http, event("seen-late")).json()["error_code"] == "PIECE_NOT_PUBLISHED"
    opened, e = NOW() - timedelta(hours=1), uuid.uuid4()  # two people recorded since when everybody can see it
    change(admin_engine, "INSERT INTO registry_entries (entry_id, tenant_id, brand_id, registry, subject_key, action, value, author_id, author_role, author_human,"
           " synthetic, entry_sha256) VALUES (:e, :t, :b, 'made_public', :j, 'RECORD', jsonb_build_object('url', 'https://youtu.be/x', 'public_at',"
           " CAST(:at AS text)), 'a', 'publisher', true, false, repeat('0', 64))", e=e, t=T1, b=B, j=job, at=opened.isoformat())
    assert send(http, event("seen-late")).json()["error_code"] == "PIECE_NOT_PUBLISHED"  # one person alone changes nothing
    change(admin_engine, "INSERT INTO registry_reviews (review_id, tenant_id, brand_id, entry_id, decision, reviewer_id, reviewer_role, reviewer_human,"
           " synthetic) VALUES (gen_random_uuid(), :t, :b, :e, 'APPROVED', 'b', 'sandbox_approver', true, false)", t=T1, b=B, e=e)
    assert send(http, event("seen-late", at=opened - timedelta(minutes=5))).json()["error_code"] == "EVENT_TIME"
    assert send(http, event("seen-late")).json()["counted"] is True


def test_a_source_of_another_page_reports_for_no_journey_of_this_one(http, ready, admin_engine):  # noqa: F811
    other = "https://shop.example/another"
    entry(http, "destination", other, {"regulated": False})
    entry(http, "callback_source", "other-page", {"provider": "own-website", "provider_account": "other-page.example", "destination": other,
                                                  "key_ref": KEY_REF})
    got = entry(http, "journey", "wrong-page", journey(ready["course-real"], source="other-page"), code=409)
    assert got["error_code"] == "SOURCE_OF_ANOTHER_PAGE"


def test_a_click_of_the_piece_before_gives_no_result_to_the_next_one(http, ready, admin_engine):  # noqa: F811
    v = visit()
    entry(http, "journey", "piece-changes", journey(piece(admin_engine, real=True)))
    assert send(http, event("piece-changes", v)).json()["counted"] is True
    entry(http, "journey", "piece-changes", journey(piece(admin_engine, real=True)))
    assert send(http, event("piece-changes", v, "conversion", NOW())).json()["error_code"] == "ORDER"


def test_a_result_is_taken_back_long_after_and_only_with_its_stored_facts(http, ready, db, admin_engine):  # noqa: F811
    job = piece(admin_engine, real=True)
    entry(http, "journey", "refunds", journey(job, source=None))
    now = datetime.now(timezone.utc)
    v, w = visit(), visit()
    for x in (v, w):
        by_hand(db, "refunds", x, "click", now - timedelta(hours=1), now)
        by_hand(db, "refunds", x, "conversion", now, now)
    entry(http, "journey", "refunds", action="REVOKE")
    later = now + timedelta(days=400)  # the age of the result does not matter, only how late the refund is reported
    with pytest.raises(C.ConversionError) as no:
        by_hand(db, "refunds", v, "reversal", later - timedelta(days=181), later, reverses=f"refunds/{v}/conversion")
    assert no.value.code == "EVENT_TIME"
    with pytest.raises(C.ConversionError) as no:
        by_hand(db, "refunds", v, "reversal", now - timedelta(minutes=1), now, reverses=f"refunds/{v}/conversion")
    assert no.value.code == "ORDER"
    got = by_hand(db, "refunds", v, "reversal", later - timedelta(days=179), later, reverses=f"refunds/{v}/conversion")
    assert (got["counted"], got["practice"]) == (True, False)
    with db.scoped(T1, B) as conn:
        same = conn.execute(text("SELECT count(DISTINCT (journey_entry_id, job_id, destination, consent_ref, synthetic)), count(*) FROM conversion_events"
                                 " WHERE visit=:v"), {"v": v}).one()
        kept = conn.execute(text("SELECT r.registry, e.reverses IS NULL FROM conversion_events e JOIN registry_entries r ON r.entry_id::text = e.consent_ref"
                                 " WHERE e.visit=:v AND e.kind='click'"), {"v": v}).one()
    assert same == (1, 3) and kept == ("consent", True)  # it names the very entry of the consent


def test_an_account_of_a_provider_stays_with_its_first_brand(http, ready, db):  # noqa: F811
    name = f"acc-{uuid.uuid4().hex[:8]}.example"

    def bind(brand, provider="own-website"):
        with db.scoped(T1, brand) as conn:
            return C.bind_account(conn, T1, brand, provider, name)

    assert (bind(B), bind(B), bind(B2), bind(B), bind(B2, "another-provider")) == (True, True, False, True, True)


def test_a_repeated_report_stays_one_when_its_journey_is_recorded_later(http, ready, admin_engine):  # noqa: F811
    e = event("named-later", kind="conversion")
    first = send(http, e).json()
    entry(http, "journey", "named-later", journey(piece(admin_engine, real=True)))
    again = send(http, e).json()
    assert (first["origin"], again["origin"], again["duplicate"], again["event_id"]) == ("unknown", "unknown", True, first["event_id"])

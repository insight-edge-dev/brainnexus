"""Mission 45: regulated content is approved for publication only with the signature of a financial reviewer, by the same rule
the release by hand asks; an older approval without it can be opened again for that review without making the piece again."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.core import approval_decision as AD
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    S.wipe(admin_engine)


def regulated(engine, piece):
    """What a run stores for trading, health and the other subjects of the policy; the client itself is not marked."""
    with engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE approvals SET risk_class='regulated', level='L4_qualified_human' WHERE approval_id=:a"),
                  {"a": uuid.UUID(piece["approval"])})
    return piece


def stored(db, piece):
    """(decision, kind, version, does a release still miss the financial review, may it be used)"""
    with db.scoped(T1, S.A) as conn:
        row = AD.load(conn, piece["approval"])
        return (row["decision"], row["approver_kind"], row["content_version"], AD.needs_financial(AD.state(conn, row)),
                AD.publish_authorization(conn, row, None))


def ask(c, who, piece, version=1, **kw):
    return S.call(c, who, f"approvals/{piece['approval']}/financial-review",
                  {"expected_content_version": version, "reason": "The release needs this review."}, **kw)


def test_one_content_approver_does_not_complete_a_regulated_piece_for_publication(c, db, admin_engine):
    p = regulated(admin_engine, S.finished(admin_engine))
    assert S.approve(c, "approver", p)["approval_decision"] == "PENDING"
    assert stored(db, p) == ("PENDING", None, 1, True, "APPROVAL_NOT_GO")
    req = S.call(c, "maker", f"approvals/{p['approval']}/signoffs")["requirement"]
    assert req["financial_review_required"] and not req["satisfied"] and req["missing"] == ["a financial_reviewer sign-off"]
    card = S.call(c, "second", f"work/decisions/{p['approval']}")
    assert card["state"] == "open" and card["signatures"]["missing"] == ["the signature of a financial reviewer"]
    assert "waits for a financial reviewer" in card["state_reason"]
    assert [x["actor_id"] for x in card["owner"]["people"]] == []  # nobody of this team has the role: nobody else is offered
    mine = S.call(c, "approver", f"work/decisions/{p['approval']}")
    assert {o["reason"] for o in mine["options"] if o["key"] in ("approve", "approve_for_publication")} == {
        "You have signed this version already. Another person has to sign as well."}
    # the open approval is one for publication: another content approver neither completes nor ends it as a rehearsal
    assert next(o for o in card["options"] if o["key"] == "approve")["allowed"] is False
    S.approve(c, "second", p, publication=False, code=409, error="PUBLICATION_REVIEW_OPEN")
    assert S.approve(c, "second", p)["approval_decision"] == "PENDING"
    # the reviewer of another client does not even see it
    S.call(c, "finance_other", f"approvals/{p['approval']}/decision", {
        "decision": "approve", "asset_hash": p["asset"], "for_publication": True}, code=404)
    assert stored(db, p)[0] == "PENDING"
    assert S.approve(c, "finance", p)["approval_decision"] == "GO"
    assert stored(db, p) == ("GO", AD.PUBLICATION_KIND, 1, False, None)


def test_everything_else_is_decided_as_before(c, db, admin_engine):
    plain, trial, refused = S.finished(admin_engine), regulated(admin_engine, S.finished(admin_engine)), regulated(admin_engine, S.finished(admin_engine))
    assert S.approve(c, "approver", plain)["approval_decision"] == "GO"
    assert S.approve(c, "approver", trial, publication=False)["approval_decision"] == "GO"
    assert stored(db, trial)[:2] == ("GO", "SANDBOX_SYNTHETIC") and stored(db, trial)[3]
    S.approve(c, "approver", refused)
    S.call(c, "finance", f"approvals/{refused['approval']}/decision", {"decision": "reject", "asset_hash": refused["asset"], "note": "The figures are wrong."})
    assert stored(db, refused)[0] == "REJECTED"


def test_an_older_approval_keeps_its_state_until_a_person_asks_for_the_missing_review(c, db, admin_engine):
    p = S.finished(admin_engine)
    S.approve(c, "approver", p)
    regulated(admin_engine, p)  # approved before the approval asked for this
    before = stored(db, p)
    assert before == ("GO", AD.PUBLICATION_KIND, 1, True, None)
    assert S.call(c, "maker", f"approvals/{p['approval']}/signoffs")["requirement"]["publication_missing"] == ["the sign-off of a financial reviewer"]
    assert stored(db, p) == before  # reading changes nothing
    for who, code in (("viewer", 403), ("bot", 403), ("stranger", 404), ("finance_other", 404), ("neighbour", 403)):
        ask(c, who, p, code=code)
    ask(c, "maker", p, 2, code=409, error="VERSION_CONFLICT")
    assert stored(db, p) == before
    key = uuid.uuid4().hex
    out = ask(c, "maker", p, key=key)
    assert out == ask(c, "maker", p, key=key) and (out["decision"], out["content_version"], out["signatures_kept"]) == ("PENDING", 1, True)
    assert stored(db, p) == ("PENDING", None, 1, True, "APPROVAL_NOT_GO")  # nothing is approved by asking
    ask(c, "maker", p, code=409, error="NOT_APPROVED")
    S.call(c, "finance_other", f"approvals/{p['approval']}/decision", {
        "decision": "approve", "asset_hash": p["asset"], "for_publication": True}, code=404)
    S.approve(c, "approver", p, code=409, error="DUPLICATE_APPROVER")
    assert S.approve(c, "finance", p)["approval_decision"] == "GO"
    assert stored(db, p) == ("GO", AD.PUBLICATION_KIND, 1, False, None)
    ask(c, "maker", p, code=409, error="NOTHING_MISSING")
    with admin_engine.connect() as x:
        assert x.execute(text("SELECT count(*) FROM brain_executions WHERE result->'state'->>'approval_id' = :a"), {"a": p["approval"]}).scalar() == 1


def test_somebody_limited_to_a_property_asks_and_records_changes_only_for_pieces_of_that_property(c, db, admin_engine):
    """Mission 46: as for the decision, also when the approval names no property: then that of its piece counts."""
    pieces = {k: S.finished(admin_engine, k.title(), prop=prop) for k, prop in (
        ("mine", S.PROP), ("mine unnamed", S.PROP), ("other", S.PROP2), ("other unnamed", S.PROP2), ("whole brand", None))}
    for p in pieces.values():
        S.approve(c, "approver", p)
        regulated(admin_engine, p)
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE approvals SET property_id = NULL WHERE approval_id::text = ANY(:a)"), {"a": [p["approval"] for k, p in pieces.items() if "unnamed" in k]})
    change = lambda who, p, **kw: S.call(c, who, f"approvals/{p['approval']}/revision", {  # noqa: E731
        "asset_hash": "cd" * 32, "expected_content_version": 1, "reason": "a word was changed"}, **kw)
    for k in ("other", "other unnamed", "whole brand"):
        p, before = pieces[k], stored(db, pieces[k])
        ask(c, "mate", p, code=403, error="SCOPE_DENIED")
        change("mate", p, code=403, error="SCOPE_DENIED")
        assert stored(db, p) == before and before[0] == "GO", k
        if k != "other":  # still read, with the reason; an approval that names another property is not read either
            assert "whole brand decides" in S.call(c, "mate", f"approvals/{p['approval']}/signoffs")["not_yours"], k
        assert S.call(c, "maker", f"approvals/{p['approval']}/signoffs")["not_yours"] is None
        assert ask(c, "maker", p)["decision"] == change("maker", p)["decision"] == "PENDING"  # nothing changes for people of the whole brand
    for k in ("mine", "mine unnamed"):
        assert S.call(c, "mate", f"approvals/{pieces[k]['approval']}/signoffs")["not_yours"] is None
        assert ask(c, "mate", pieces[k])["decision"] == change("mate", pieces[k])["decision"] == "PENDING", k


def test_the_signatures_of_a_rehearsal_do_not_count_for_the_publication(c, db, admin_engine):
    p = regulated(admin_engine, S.finished(admin_engine))
    S.approve(c, "approver", p, publication=False)
    out = ask(c, "approver", p)
    assert (out["content_version"], out["signatures_kept"]) == (2, False)
    assert S.call(c, "maker", f"approvals/{p['approval']}/signoffs")["requirement"]["collected"] == 0
    assert S.approve(c, "approver", p)["approval_decision"] == "PENDING"
    assert S.approve(c, "finance", p)["approval_decision"] == "GO"
    assert stored(db, p) == ("GO", AD.PUBLICATION_KIND, 2, False, None)


def test_only_the_approval_of_a_piece_is_opened_again(c, admin_engine):
    aid = uuid.uuid4()
    with admin_engine.begin() as x:
        x.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, asset_sha256, author_id, risk_class, level, decision,"
                       " source, synthetic) VALUES (:a, :t, :b, 'brain:other work', :h, 'agent:A15', 'regulated', 'L4', 'GO', 'SYNTHETIC', true)"),
                  {"a": aid, "t": T1, "b": S.A, "h": "ab" * 32})
    ask(c, "maker", {"approval": str(aid)}, code=409, error="NOT_A_PIECE")

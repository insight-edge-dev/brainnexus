"""Mission 45, blocker COV-02: the chain from the exact approved piece to its receipt, for both platforms with a release by hand.
Every link names the one before it, and a step in the wrong order, for another client or brand, for another file or words, or for
another version of the piece is refused and changes nothing.

The chain runs with a staging configuration on the throwaway database. An independent real receipt of a platform (gates T19, T47,
T51) is an outside part and is not shown here.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core import approval_decision as AD
from brain_nexus.core.contracts import Scope
from brain_nexus.core.guardian import destinations as GD
from brain_nexus.publishing.registries.store import RegistryStore
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m45_youtube_release as YR
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import record_look
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m45_guardian_unit import NOTICE, PAGE, Page, public
from brain_nexus.tests.test_m45_youtube_release import yt  # noqa: F401 (fixture)

STATES = ("REQUESTED", "REVIEWED", "GO", "PLACED")


@pytest.fixture(params=["whatsapp", "youtube"])
def way(request, yt, admin_engine):  # noqa: F811
    """One platform: how a piece is planned, asked for and posted."""
    if request.param == "youtube":
        return {"env": yt, "rel": yt["rel"], "job": lambda: YR.planned(yt, admin_engine)[0], "channel": YR.CHANNEL,
                "link": lambda: f"https://www.youtube.com/watch?v={YR.vid()}", "visibility": "private"}
    return {"env": yt, "rel": yt["rel"], "job": lambda: R.item(yt, admin_engine)[0], "channel": R.CHANNEL,
            "link": lambda: f"{R.CHANNEL}/{uuid.uuid4().int % 10**9}", "visibility": None}


def ask(way, job):
    return way["rel"].request(who("publisher"), job, channel_url=way["channel"], reason="the chain")["release_id"]


def step(way, kind, rid, job, person=None, **over):
    rel, seen = way["rel"], {**R.shown(way["rel"], job), **{k: v for k, v in over.items() if k in ("asset_sha256", "content_sha256")}}
    if kind == "review":
        return rel.review(person or who("reviewer"), rid, **seen, **R.EV, reason="reviewed")
    if kind == "go":
        return rel.go(person or who("go"), rid, **seen, **R.EV, reason="GO for one")
    if kind == "place":
        return rel.place(person or who("publisher"), rid, **seen, reason="posting now")
    return rel.receipt(person or who("publisher"), rid, placement_url=over.get("link") or way["link"](), observed_at=datetime.now(timezone.utc),
                       asset_sha256=seen["asset_sha256"], note="seen on the channel", visibility=way["visibility"])


def upto(way, job, state):
    rid = ask(way, job)
    for kind, reached in (("review", "REVIEWED"), ("go", "GO"), ("place", "PLACED")):
        if STATES.index(reached) <= STATES.index(state):
            step(way, kind, rid, job)
    return rid


def stand(admin_engine, rid, job):
    """Everything a refused step could have changed."""
    with admin_engine.connect() as c:
        return (tuple(c.execute(text("SELECT state, outcome, placement_url FROM manual_releases WHERE release_id=:r"), {"r": rid}).one()),
                tuple(c.execute(text("SELECT state, version, platform_ref, receipt FROM publication_jobs WHERE job_id=:j"), {"j": job}).one()),
                c.execute(text("SELECT count(*) FROM manual_release_decisions WHERE release_id=:r"), {"r": rid}).scalar_one(),
                c.execute(text("SELECT count(*) FROM publish_records WHERE idempotency_key=:k"), {"k": f"release:{rid}"}).scalar_one())


def test_every_link_names_the_one_before_it(way, admin_engine):
    job = way["job"]()
    rid = upto(way, job, "PLACED")
    link = way["link"]()
    assert step(way, "receipt", rid, job, link=link)["outcome"] == "PUBLISHED"
    with admin_engine.connect() as c:
        x = c.execute(text(
            "SELECT e.execution_id, a.asset_sha256 AS approved, a.content_version AS av, a.subject_ref, s.asset_sha256 AS signed,"
            " s.content_version AS sv, j.asset_sha256 AS planned, j.content_version AS jv, j.receipt, r.asset_sha256 AS released,"
            " r.approval_id = a.approval_id AS same_approval, r.placement_url, p.asset_sha256 AS gated, p.delivery_ref, p.synthetic,"
            " ARRAY[e.tenant_id, a.tenant_id, s.tenant_id, j.tenant_id, r.tenant_id, p.tenant_id] AS clients,"
            " ARRAY[e.brand_id, a.brand_id, s.brand_id, j.brand_id, r.brand_id, p.brand_id] AS brands"
            " FROM publication_jobs j JOIN approvals a ON a.approval_id = j.approval_id JOIN brain_executions e ON e.result->'state'->>'approval_id' = a.approval_id::text"
            " JOIN approval_signoffs s ON s.approval_id = a.approval_id AND s.decision = 'approve'"
            " JOIN manual_releases r ON r.job_id = j.job_id JOIN publish_records p ON p.idempotency_key = 'release:' || r.release_id"
            " WHERE j.job_id = :j"), {"j": job}).mappings().one()
        steps = c.execute(text("SELECT kind, human_key FROM manual_release_decisions WHERE release_id=:r ORDER BY created_at"), {"r": rid}).all()
    assert str(x["execution_id"]) in x["subject_ref"]
    assert len({x["approved"], x["signed"], x["planned"], x["released"], x["gated"], x["receipt"]["asset_sha256"]}) == 1
    assert x["av"] == x["sv"] == x["jv"] and x["same_approval"] and x["receipt"]["release_id"] == str(rid)
    assert x["placement_url"] == x["delivery_ref"] == x["receipt"]["placement_url"] and x["synthetic"] is False
    assert set(x["clients"]) == {T1} and set(x["brands"]) == {R.B}
    assert [k for k, _ in steps] == ["REQUEST", "REVIEW", "GO", "PLACE", "RECEIPT"]
    by = dict(map(tuple, steps))
    assert by["REQUEST"] == by["PLACE"] == by["RECEIPT"] and len({by["REQUEST"], by["REVIEW"], by["GO"]}) == 3


@pytest.mark.parametrize("state", STATES)
def test_a_step_in_the_wrong_order_is_refused(way, admin_engine, state):
    job = way["job"]()
    rid, right = upto(way, job, state), {"REQUESTED": "review", "REVIEWED": "go", "GO": "place", "PLACED": "receipt"}[state]
    before = stand(admin_engine, rid, job)
    for kind in ("review", "go", "place", "receipt"):
        if kind != right:
            R.refused(step, "RELEASE_STATE", way, kind, rid, job)
    assert stand(admin_engine, rid, job) == before
    if state == "PLACED":
        step(way, "receipt", rid, job)
        done = stand(admin_engine, rid, job)
        for kind in ("review", "go", "place", "receipt"):
            R.refused(step, "RELEASE_STATE", way, kind, rid, job)
        assert stand(admin_engine, rid, job) == done


@pytest.mark.parametrize("state", STATES)
def test_another_client_or_brand_never_takes_a_step(way, admin_engine, state):
    job = way["job"]()
    rid = upto(way, job, state)
    kind = {"REQUESTED": "review", "REVIEWED": "go", "GO": "place", "PLACED": "receipt"}[state]
    name = {"review": "reviewer", "go": "go"}.get(kind, "publisher")
    before = stand(admin_engine, rid, job)
    for scope in (Scope(tenant_id=R.OTHER, brand_id=None, property_id=None), Scope(tenant_id=T1, brand_id="brand-a1", property_id=None)):
        e = R.refused(step, "NOT_FOUND", way, kind, rid, job, person=who(name, scope=scope))
        assert R.B not in str(e) and T1 not in str(e)
    assert stand(admin_engine, rid, job) == before


@pytest.mark.parametrize("state", STATES)
def test_another_file_or_other_words_are_refused_at_every_step(way, admin_engine, state):
    job = way["job"]()
    rid = upto(way, job, state)
    kind = {"REQUESTED": "review", "REVIEWED": "go", "GO": "place", "PLACED": "receipt"}[state]
    before = stand(admin_engine, rid, job)
    if kind == "receipt":
        R.refused(step, "ASSET_HASH_MISMATCH", way, kind, rid, job, asset_sha256="0" * 64)
    else:
        for field in ("asset_sha256", "content_sha256"):
            R.refused(step, "CONTENT_CHANGED", way, kind, rid, job, **{field: "0" * 64})
    assert stand(admin_engine, rid, job) == before


def test_a_job_that_names_another_version_of_the_piece_is_not_released(way, admin_engine):
    j = way["env"]["s"].engine.get(who("publisher"), way["job"]())
    _, other = way["env"]["s"].engine.submit(
        who("publisher"), idempotency_key=f"k-{uuid.uuid4()}", account_id=j["account_id"], asset_sha256=j["asset_sha256"], fmt=j["format"],
        content=j["content"], content_version=j["content_version"] + 1, approval_id=j["approval_id"])
    R.refused(ask, "CONTENT_VERSION_MISMATCH", way, other["job_id"])
    assert ask(way, j["job_id"])  # the approved version itself


@pytest.mark.parametrize("state", STATES[:3])
def test_a_new_version_of_the_piece_ends_the_release_of_the_old_one(way, db, admin_engine, state):
    job = way["job"]()
    rid, seen = upto(way, job, state), R.shown(way["rel"], job)
    kind = {"REQUESTED": "review", "REVIEWED": "go", "GO": "place"}[state]
    j = way["env"]["s"].engine.get(who("publisher"), job)
    with db.scoped(T1, R.B) as c:
        row = AD.load(c, j["approval_id"], lock=True)
        AD.revise_content(c, who("author", "brand_editor"), row, new_hash="d" * 64, expected_version=row["content_version"], reason="new words")
    before = stand(admin_engine, rid, job)
    call = {"review": way["rel"].review, "go": way["rel"].go, "place": way["rel"].place}[kind]
    name = {"review": "reviewer", "go": "go", "place": "publisher"}[kind]
    R.refused(call, "CONTENT_VERSION_MISMATCH", who(name), rid, **seen, **({} if kind == "place" else R.EV), reason="the old version")
    assert stand(admin_engine, rid, job) == before


def test_the_receipt_of_one_piece_never_closes_another(way, admin_engine):
    one = way["job"]()
    link = way["link"]()
    step(way, "receipt", upto(way, one, "PLACED"), one, link=link)
    two = way["job"]()
    rid = upto(way, two, "PLACED")
    before = stand(admin_engine, rid, two)
    R.refused(step, "LINK_ALREADY_USED", way, "receipt", rid, two, link=link)
    sha = way["env"]["s"].engine.get(who("publisher"), one)["asset_sha256"]
    R.refused(step, "ASSET_HASH_MISMATCH", way, "receipt", rid, two, asset_sha256=sha)
    assert stand(admin_engine, rid, two) == before


def works(db, monkeypatch, page):
    """The check of links (T26) asked the page, over a stand-in for the network, and it answered."""
    monkeypatch.setenv(GD.ENABLED_ENV, "1")
    monkeypatch.setattr(Page, "certificate_ends_at", datetime.now(timezone.utc) + timedelta(days=60))
    seen = GD.Destinations(db, transport=Page({page: PAGE}), resolver=public).check_one(T1, R.B, page)
    assert seen["result"] == "healthy", seen


def test_a_link_goes_out_only_to_a_registered_page(yt, db, admin_engine, monkeypatch):  # noqa: F811
    """A text that links to an unknown page is no job. A page nobody checked is refused before a release takes the one place of the
    installation. A page taken back later stops the post at the last step."""
    way = {"env": yt, "rel": yt["rel"], "channel": R.CHANNEL}
    page = f"https://shop.example/{uuid.uuid4().hex}"
    words = f"Read more: {page}"
    assert R.refused(R.item, "DESTINATION_NOT_REGISTERED", yt, admin_engine, words=words).details == {"links": [page]}
    pages = RegistryStore(db)
    entry = pages.record(who("author", "brand_editor"), R.B, "destination", page, {"regulated": False, "notice": NOTICE})
    R.refused(R.item, "DESTINATION_NOT_REGISTERED", yt, admin_engine, words=words)  # recorded, not approved yet
    pages.review(who("approver", "sandbox_approver"), R.B, entry["entry_id"], "APPROVED")
    job = R.item(yt, admin_engine, words=words)[0]
    n = R.releases(admin_engine)
    assert "was not checked" in str(R.refused(ask, "DESTINATION_NOT_CHECKED", way, job)) and R.releases(admin_engine) == n
    works(db, monkeypatch, page)
    record_look(admin_engine, T1, R.B, page)
    rid, seen = upto(way, job, "GO"), R.shown(way["rel"], job)
    pages.revoke(who("author", "brand_editor"), R.B, "destination", page)
    before = stand(admin_engine, rid, job)
    R.refused(way["rel"].place, "DESTINATION_NOT_REGISTERED", who("publisher"), rid, **seen, reason="posting now")
    assert stand(admin_engine, rid, job) == before


def test_a_platform_whose_rule_forbids_links_gets_none(yt, db, admin_engine, monkeypatch):  # noqa: F811
    """T049: the rule counts after another person approved it, for its own platform only, and one person alone does not lift it."""
    way = {"env": yt, "rel": yt["rel"], "channel": R.CHANNEL}
    pages, page = RegistryStore(db), f"https://shop.example/{uuid.uuid4().hex}"
    author, approver = who("author", "brand_editor"), who("approver", "sandbox_approver")

    def rule(platform, allowed):
        e = pages.record(author, R.B, "link_rule", platform, {"links_allowed": allowed})
        return lambda: pages.review(approver, R.B, e["entry_id"], "APPROVED")

    pages.review(approver, R.B, pages.record(author, R.B, "destination", page, {"regulated": False, "notice": NOTICE})["entry_id"], "APPROVED")
    works(db, monkeypatch, page)
    record_look(admin_engine, T1, R.B, page)
    rule("youtube", False)()
    job = R.item(yt, admin_engine, words=f"Read more: {page}")[0]
    rid, seen = upto(way, job, "GO"), R.shown(way["rel"], job)
    try:
        approve = rule("whatsapp", False)
        assert R.item(yt, admin_engine, words=f"Read this: {page}")  # not approved yet: nothing changed
        approve()
        before = stand(admin_engine, rid, job)
        R.refused(way["rel"].place, "LINKS_NOT_ALLOWED", who("publisher"), rid, **seen, reason="posting now")
        assert stand(admin_engine, rid, job) == before
        R.refused(R.item, "LINKS_NOT_ALLOWED", yt, admin_engine, words=f"And this: {page}")
        assert R.item(yt, admin_engine)  # a text without a link goes its way
        pages.revoke(author, R.B, "link_rule", "whatsapp")
        R.refused(R.item, "LINKS_NOT_ALLOWED", yt, admin_engine, words=f"Once more: {page}")
    finally:
        for platform in ("whatsapp", "youtube"):
            rule(platform, True)()
    assert R.item(yt, admin_engine, words=f"At last: {page}")

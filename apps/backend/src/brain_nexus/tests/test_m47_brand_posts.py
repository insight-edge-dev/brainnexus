"""A post about the whole brand (the overview of a week, the news of a day) names no property, and a release is always for one property. It goes out
under the property its channel is given to (Mission 47). Staging settings on the throwaway database; nothing is posted."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core import approval_decision as AD
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.core.release_records import NEEDED, live_refusal
from brain_nexus.publishing import manual_release as MR
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.whatsapp import config as wc
from brain_nexus.publishing.whatsapp import from_approved as FA
from brain_nexus.publishing.whatsapp.mock_transport import MockGatewayTransport
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests import test_m39_wa_api as WA
from brain_nexus.tests.conftest import B3, T1, T2
from brain_nexus.tests.m44_support import cleared_build
from brain_nexus.tests.test_m44_manual_release import CHANNEL, EV, OPEN_ENV
from brain_nexus.tests.test_m45_own_posts import ask, c, decide, empty, overview, public  # noqa: F401


def who(name: str, *roles: str) -> Principal:
    """The people of the pages of posts, signed in, for a release."""
    actor = f"m45c-{name}"
    return Principal(actor_id=actor, roles=frozenset(roles), human=True, user_id=str(uuid.uuid5(uuid.NAMESPACE_DNS, actor)), session_id=f"s-{name}",
                     scope=Scope(tenant_id=T1, brand_id=S.A, property_id=None))


@pytest.fixture()
def server(db, settings, admin_engine):
    s = build_services(db, replace(settings, env="staging"), assets=WA.DictAssets(), whatsapp_transport=MockGatewayTransport(),
                       whatsapp_config=wc.load_whatsapp_config({"BN_ENV": "test"}.get))
    s.release.environ = OPEN_ENV
    maker = str(who("maker").user_id)
    with admin_engine.begin() as x:  # whoever wrote the post is a person the team list knows
        x.execute(text("INSERT INTO users (user_id, issuer, subject) VALUES (CAST(:u AS uuid), 'https://idp.m47bp.test', :u)"), {"u": maker})
        x.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, created_by) VALUES (CAST(:u AS uuid), :t, 'm45c-maker',"
                       " ARRAY['publisher'], 'internal', 'm47')"), {"u": maker, "t": T1})
    with cleared_build(admin_engine, T1, S.A, [(S.PROP, "whatsapp")]):
        yield s
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("manual_release_decisions", "manual_releases"):
            x.execute(text(f"DELETE FROM {t}"))
        x.execute(text("DELETE FROM guardian_destination_checks WHERE checked_by = 'm47bp'"))
        x.execute(text("DELETE FROM publish_records WHERE brand_id = ANY(:b)"), {"b": [S.A, S.B2]})
        x.execute(text("DELETE FROM property_routes WHERE account_id LIKE 'm47bp-%'"))
        x.execute(text("DELETE FROM tenant_memberships WHERE user_id = CAST(:u AS uuid)"), {"u": maker})
        x.execute(text("DELETE FROM users WHERE user_id = CAST(:u AS uuid)"), {"u": maker})


def approved(c, admin_engine) -> str:  # noqa: F811
    """The approval of an overview; it names no property."""
    pieces = [public(admin_engine, t) for t in ("Set the limit first", "Look every week")]
    post, = ask(c, overview(c, *pieces)["posts"][0])["posts"]
    assert decide(c, "approver", post)["decision"] == "GO"
    aid = post["approval"]["approval_id"]
    with admin_engine.begin() as x:
        for piece in pieces:  # the links of the overview answered; made up
            x.execute(text("INSERT INTO guardian_destination_checks (tenant_id, brand_id, url, result, code, stand_in, checked_by) VALUES (:t, :b, :u, 'healthy',"
                           " 'HTTP_200', false, 'm47bp')"), {"t": T1, "b": S.A, "u": piece["link"]})
        assert x.execute(text("SELECT property_id FROM approvals WHERE approval_id = CAST(:a AS uuid)"), {"a": aid}).scalar() is None
    return aid


def channel(admin_engine, prop, brand=S.A, tenant=T1) -> str:
    return WA._wa_account(admin_engine, f"m47bp-{uuid.uuid4().hex[:8]}", tenant=tenant, brand=brand, prop=prop)


def plan(server, aid: str, account: str) -> dict:
    return FA.plan(server.engine, who("editor", "publisher"), approval_id=aid, account_id=account, idempotency_key=f"m47bp-{uuid.uuid4()}")[1]


def refused(code: str, fn, *a, **kw) -> str:
    with pytest.raises((MR.ReleaseError, EngineError)) as e:
        fn(*a, **kw)
    assert e.value.code == code, (e.value.code, str(e.value))
    return str(e.value)


def test_a_release_is_never_for_a_whole_brand(server, db):
    with db.scoped(T1, S.A) as conn:
        assert live_refusal(conn, "staging", T1, S.A, S.PROP, "whatsapp") is None
        assert live_refusal(conn, "staging", T1, S.A, None, "whatsapp") == NEEDED


def test_it_goes_out_under_the_property_its_channel_is_given_to(c, server, admin_engine):  # noqa: F811
    rel, aid = server.release, approved(c, admin_engine)
    job = plan(server, aid, channel(admin_engine, S.PROP))
    assert job["property_id"] == S.PROP
    pack = rel.package(who("editor", "publisher"), job["job_id"])[0]
    seen = {k: pack[k] for k in ("asset_sha256", "content_sha256")}
    rid = rel.request(who("editor", "publisher"), job["job_id"], channel_url=CHANNEL, reason="the overview of the week")["release_id"]
    rel.review(who("second", "release_reviewer"), rid, **seen, **EV, reason="reviewed")
    rel.go(who("boss", "release_human"), rid, **seen, **EV, reason="GO for one post")
    rel.place(who("editor", "publisher"), rid, **seen, reason="posting now")
    rel.receipt(who("editor", "publisher"), rid, placement_url=f"{CHANNEL}/123456", observed_at=datetime.now(timezone.utc), asset_sha256=seen["asset_sha256"],
                note="test: nothing was posted")
    with admin_engine.connect() as x:
        assert x.execute(text("SELECT property_id FROM publish_records WHERE idempotency_key = :k"), {"k": f"release:{rid}"}).scalars().all() == [S.PROP]
        kept = x.execute(text("SELECT property_id, state, receipt IS NOT NULL FROM publication_jobs WHERE job_id = CAST(:j AS uuid)"), {"j": job["job_id"]}).one()
    assert tuple(kept) == (S.PROP, "PUBLISHED", True)


def test_a_channel_of_a_property_without_a_cleared_build_stays_closed(c, server, admin_engine):  # noqa: F811
    aid = approved(c, admin_engine)
    job = plan(server, aid, channel(admin_engine, S.PROP2))
    rel, pack = server.release, server.release.package(who("editor", "publisher"), job["job_id"])[0]
    seen = {k: pack[k] for k in ("asset_sha256", "content_sha256")}
    rid = rel.request(who("editor", "publisher"), job["job_id"], channel_url=CHANNEL, reason="the overview of the week")["release_id"]
    rel.review(who("second", "release_reviewer"), rid, **seen, **EV, reason="reviewed")
    rel.go(who("boss", "release_human"), rid, **seen, **EV, reason="GO for one post")
    refused(NEEDED, rel.place, who("editor", "publisher"), rid, **seen, reason="posting now")


def jobs(admin_engine) -> int:
    with admin_engine.connect() as x:
        return x.execute(text("SELECT count(*) FROM publication_jobs WHERE account_id LIKE 'm47bp-%'")).scalar_one()


def test_without_exactly_one_property_it_waits_and_says_where_to_choose_one(c, server, admin_engine):  # noqa: F811
    aid, account, before = approved(c, admin_engine), channel(admin_engine, None), jobs(admin_engine)
    said = refused("PROPERTY_NOT_CHOSEN", plan, server, aid, account)
    assert "workspace under Accounts" in said
    with admin_engine.begin() as x:  # two properties use this channel: none of them is taken by itself
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for prop, fmt in ((S.PROP, "channel_update"), (S.PROP2, "poll")):
            x.execute(text("INSERT INTO property_routes (tenant_id, brand_id, property_id, platform, account_id, format, action, mode, evidence_state,"
                           " evidence_ref, evidence_by, evidence_at, created_by, updated_by) VALUES (:t, :b, :p, 'whatsapp', :a, :f, 'publish', 'manual', 'verified',"
                           " 'made up', 'two', now(), 'one', 'one')"), {"t": T1, "b": S.A, "p": prop, "a": account, "f": fmt})
    refused("PROPERTY_NOT_CHOSEN", plan, server, aid, account)
    assert jobs(admin_engine) == before


def test_another_brand_and_a_piece_of_another_property_never_use_it(c, server, admin_engine):  # noqa: F811
    aid, before = approved(c, admin_engine), jobs(admin_engine)
    refused("WRONG_CHANNEL", plan, server, aid, channel(admin_engine, "prop-m45c-n", brand=S.B2))
    piece = S.finished(admin_engine, "A piece of one property", prop=S.PROP)
    refused("WRONG_CHANNEL", plan, server, piece["approval"], channel(admin_engine, S.PROP2))
    assert jobs(admin_engine) == before


def test_the_channel_of_another_client_is_never_used(c, server, admin_engine):  # noqa: F811
    aid, before = approved(c, admin_engine), jobs(admin_engine)
    foreign = channel(admin_engine, None, brand=B3, tenant=T2)
    said = refused("WRONG_CHANNEL", plan, server, aid, foreign)
    assert said == refused("WRONG_CHANNEL", plan, server, aid, "m47bp-nobody")  # not even that it exists is told
    with admin_engine.begin() as x:  # also not when a row of this client points at it
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("INSERT INTO property_routes (tenant_id, brand_id, property_id, platform, account_id, format, action, mode, evidence_state,"
                       " evidence_ref, evidence_by, evidence_at, created_by, updated_by) VALUES (:t, :b, :p, 'whatsapp', :a, 'channel_update', 'publish', 'manual',"
                       " 'verified', 'made up', 'two', now(), 'one', 'one')"), {"t": T1, "b": S.A, "p": S.PROP, "a": foreign})
    refused("WRONG_CHANNEL", plan, server, aid, foreign)
    assert jobs(admin_engine) == before


def test_the_rules_of_a_regulated_property_count_as_well(c, server, db, admin_engine):  # noqa: F811
    aid = approved(c, admin_engine)
    with admin_engine.begin() as x:
        x.execute(text("UPDATE properties SET risk_class = 'REGULATED' WHERE property_id = :p"), {"p": S.PROP2})
    try:
        with db.scoped(T1, S.A) as conn:
            row = AD.load(conn, aid)
            assert AD.publish_authorization(conn, row, row["asset_sha256"]) is None  # alone it would be enough: asked for before the property was regulated
            mine, why = AD.under(conn, row, S.PROP2, row["asset_sha256"])
            assert AD.requirement(conn, mine).regulated_content and not AD.requirement(conn, row).regulated_content
            assert AD.under(conn, {**row, "property_id": S.PROP}, S.PROP2, row["asset_sha256"])[1] == "APPROVAL_OF_OTHER_PROPERTY"
    finally:
        with admin_engine.begin() as x:
            x.execute(text("UPDATE properties SET risk_class = 'STANDARD' WHERE property_id = :p"), {"p": S.PROP2})
    with admin_engine.begin() as x:  # a property that was set up in the product and is regulated: two people, one of them for finance
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class, carried_over) VALUES ('prop-m47bp', :t, :b, 'prop-m47bp',"
                       " 'REGULATED', false)"), {"t": T1, "b": S.A})
    try:
        with db.scoped(T1, S.A) as conn:
            row = AD.load(conn, aid)
            assert AD.under(conn, row, "prop-m47bp", row["asset_sha256"])[1] == "INDEPENDENT_APPROVAL_INCOMPLETE"
            asked = AD.requirement(conn, {**row, "risk_class": "regulated"})  # and whoever approves it hears that before
            assert (asked.min_signers, asked.financial_required) == (2, True)
        account = channel(admin_engine, "prop-m47bp")
        refused("APPROVAL_NOT_VALID", plan, server, aid, account)
    finally:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM social_accounts WHERE property_id = 'prop-m47bp'"))
            x.execute(text("DELETE FROM properties WHERE property_id = 'prop-m47bp'"))

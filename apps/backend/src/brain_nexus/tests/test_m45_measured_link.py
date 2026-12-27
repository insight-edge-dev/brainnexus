"""Mission 45: a real piece leads to a registered page, or says why it does not. Fixed rules, no model. Throwaway database."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import production_script as PS
from brain_nexus.agents.central_brain.production_package import _limits
from brain_nexus.core.guardian import destinations as GD
from brain_nexus.publishing import destinations, measured_link as ML
from brain_nexus.publishing.registries.store import RegistryError, validate
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m45_guardian_unit import PAGE, Page, public

RUN = "1234abcd-0000-4000-8000-000000000001"
SCRIPT = {"title": "One idea", "hook": "What comes first?", "key_message": "A calm habit helps.", "closing": "Read it again.",
          "points": [{"heading": "Begin", "text": "Write it down."}], "language": "en", "notice": "For education only."}


@pytest.fixture
def brand(db, admin_engine):
    b = f"brand-m45link-{uuid.uuid4().hex[:8]}"
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M45 link (tests)')"), {"b": b, "t": T1})

    def entry(registry, subject, value, *, decision="APPROVED", action="RECORD"):
        e = uuid.uuid4()
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO registry_entries (entry_id, tenant_id, brand_id, registry, subject_key, action, value, author_id, author_role,"
                           " author_human, synthetic, entry_sha256) VALUES (:e, :t, :b, :r, :s, :a, CAST(:v AS jsonb), 'ed', 'brand_editor', true, false, :h)"),
                      {"e": e, "t": T1, "b": b, "r": registry, "s": subject, "a": action, "v": json.dumps(value), "h": uuid.uuid4().hex * 2})
            if decision:
                c.execute(text("INSERT INTO registry_reviews (review_id, entry_id, tenant_id, brand_id, decision, reviewer_id, reviewer_role, reviewer_human, synthetic)"
                               " VALUES (gen_random_uuid(), :e, :t, :b, :d, 'ap', 'sandbox_approver', true, false)"), {"e": e, "t": T1, "b": b, "d": decision})

    def words(platform="whatsapp", topic="What a stop loss is for", prop=None, **change):
        ctx = SimpleNamespace(co=SimpleNamespace(svc=SimpleNamespace(db=db)), p=SimpleNamespace(scope=SimpleNamespace(tenant_id=T1)),
                              runner=SimpleNamespace(brand_id=b, property_id=prop, out_dir=SimpleNamespace(name=RUN)), req={"topic": topic})
        return PS._linked(ctx, {**SCRIPT, **change}, platform)

    return SimpleNamespace(id=b, entry=entry, words=words)


def test_the_text_gets_the_link_of_this_piece_before_its_hash_is_made(brand):
    page = "https://shop.example/course?id=2"
    brand.entry("destination", page, {"regulated": False})
    s = brand.words()
    link = f"{page}&utm_source=whatsapp&utm_medium=post&utm_content=piece-1234abcd0000"
    assert s["link"] == {"code": "ADDED", "text": ML.TEXT["ADDED"], "page": page} and s["cta"] == f"Read more: {link}"
    body = PS.text_of(s)
    assert body.index(link) < body.index("For education only.") and link in PS.description(s, [])
    assert s["sha256"] == __import__("hashlib").sha256(body.encode()).hexdigest() != brand.words(title="Another idea")["sha256"]
    assert destinations.norm(destinations.links(body)[0]) == destinations.norm(page)  # for the gate it is the registered page
    assert link not in PS.outgoing(s, [], video=False) and link not in PS.outgoing(s, [], video=True)  # a person edits it as a field of its own
    assert brand.words(language="hi")["cta"].startswith("और पढ़ें: https://")
    again = brand.words(cta="Read more: https://old.example", link={"code": "ADDED"}, sha256="0" * 64)
    assert "old.example" not in PS.text_of(again)  # the words of an earlier try get the link of this piece


def test_without_a_page_nothing_is_added_and_the_reason_is_said(brand):
    plain = PS.text_of(SCRIPT)
    s = brand.words()
    assert s["link"]["code"] == "NO_PAGE" and "Record one under" in s["link"]["text"] and PS.text_of(s) == plain and "cta" not in s
    brand.entry("destination", "https://shop.example/waiting", {"regulated": False}, decision=None)
    brand.entry("destination", "https://shop.example/refused", {"regulated": False}, decision="REJECTED")
    assert brand.words()["link"]["code"] == "NO_PAGE"
    brand.entry("destination", "https://bank.example/open", {"regulated": True})
    assert brand.words()["link"]["code"] == "ONLY_REGULATED"
    brand.entry("destination", "https://shop.example/a", {"regulated": False})
    assert brand.words()["link"]["code"] == "ADDED"
    brand.entry("destination", "https://shop.example/a", {}, decision=None, action="REVOKE")
    assert brand.words()["link"]["code"] == "ONLY_REGULATED"  # a withdrawn page counts at once


def test_the_page_for_the_topic_goes_first(brand):
    brand.entry("destination", "https://shop.example/bread", {"regulated": False, "purpose": "sourdough bread baking"})
    assert brand.words()["link"]["code"] == "NOT_FITTING"
    brand.entry("destination", "https://shop.example/risk", {"regulated": False, "purpose": "stop loss course"})
    brand.entry("destination", "https://shop.example/home", {"regulated": False})
    assert brand.words()["link"]["page"].endswith("/risk")
    assert brand.words(topic="Baking sourdough bread")["link"]["page"].endswith("/bread")
    assert brand.words(topic="Gardening in spring")["link"]["page"].endswith("/home")


def test_a_property_with_its_own_pages_gets_no_other(brand, db, admin_engine):
    """The publish gate accepts only the property's own approved pages, so the text never leads to another one."""
    brand.entry("destination", "https://shop.example/brand", {"regulated": False})
    new, old = (f"prop-m45link-{uuid.uuid4().hex[:8]}" for _ in range(2))
    with admin_engine.begin() as c:
        for p, before in ((new, False), (old, True)):
            c.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class, carried_over) VALUES (:p, :t, :b, :p, 'STANDARD', :c)"),
                      {"p": p, "t": T1, "b": brand.id, "c": before})
    assert brand.words(prop=new)["link"]["code"] == "OTHER_PROPERTY" and "cta" not in brand.words(prop=new)
    assert brand.words(prop=old)["link"]["page"].endswith("/brand")
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO property_destinations (tenant_id, brand_id, property_id, url, label, purpose, state, proposed_by, decided_by, decided_at)"
                       " VALUES (:t, :b, :p, 'https://shop.example/own', 'Own page', 'shop', 'approved', 'ed', 'ap', now())"),
                  {"t": T1, "b": brand.id, "p": new})
    s = brand.words(prop=new)
    with db.scoped(T1, brand.id) as conn:
        assert s["link"]["page"].endswith("/own") and destinations.unregistered(conn, T1, brand.id, destinations.links(PS.text_of(s)), new) == []
    assert "https://shop.example/own" in GD.Destinations(db).approved(T1, brand.id)  # so the check of links asks it too


def test_the_check_of_the_page_counts_for_the_link_of_the_piece(brand, db, monkeypatch):
    """The link carries tags, the check is about the registered page: otherwise no real piece with a link could go out."""
    page = "https://shop.example/course?unit=1"
    brand.entry("destination", page, {"regulated": False})
    found = GD.links_in(PS.text_of(brand.words()))
    assert len(found) == 1 and "utm_content=" in found[0]

    def refused(links):
        with db.scoped(T1, brand.id) as conn:
            return GD.refusal(conn, T1, brand.id, links)

    assert refused(found) == GD.UNCHECKED
    monkeypatch.setenv(GD.ENABLED_ENV, "1")
    ask = lambda answer: GD.Destinations(db, transport=Page({page: answer}), resolver=public).check_one(T1, brand.id, page)  # noqa: E731
    assert ask(PAGE)["result"] == "healthy" and refused(found) is None
    assert refused([found[0].replace("unit=1", "unit=2")]) == GD.UNCHECKED  # another page of the same shop
    ask((500, {}, b""))
    assert refused(found) == GD.UNHEALTHY


def test_a_brand_switches_it_off_per_platform(brand):
    brand.entry("destination", "https://shop.example/a", {"regulated": False})
    brand.entry("link_rule", "whatsapp", {"links_allowed": False})
    assert brand.words()["link"]["code"] == "SWITCHED_OFF" and "cta" not in brand.words()
    assert brand.words("youtube")["link"]["code"] == "ADDED"
    brand.entry("link_rule", "whatsapp", {"links_allowed": True})
    assert brand.words()["link"]["code"] == "ADDED"


@pytest.mark.parametrize(("platform", "limit"), [("whatsapp", "whatsapp_text_max"), ("youtube", "youtube_description_max")])
def test_a_text_that_would_be_too_long_stays_without_it(brand, platform, limit):
    brand.entry("destination", "https://shop.example/a", {"regulated": False})
    most = _limits()[limit]
    s = brand.words(platform, key_message="a" * (most - 150))
    size = len(PS.text_of(s) if platform == "whatsapp" else PS.description(s, []))
    assert s["link"]["code"] == "TOO_LONG" and "cta" not in s and size <= most
    assert brand.words(platform, key_message="a" * (most - 500))["link"]["code"] == "ADDED"


def test_the_added_link_is_no_statement_that_needs_a_source(brand):
    from brain_nexus.agents.central_brain.claims_b8b import run_claims_pipeline

    def unsupported(s):
        ev = [{"item_id": "m1", "text": " ".join([s["title"], s["hook"], s["key_message"], s["closing"], "Begin. Write it down.", s["notice"]]),
               "source_ref": "x", "origin": "human", "approval": "APPROVED", "store": "memory_items"}]
        r = run_claims_pipeline(SimpleNamespace(binding=None, handle=None, step=None), {"text": PS.stated(s, PS.text_of(s)), "evidence": ev},
                                role_id="A16", capability_id="C038").model_dump(mode="json")
        return sum(c["verdict"] == "UNSUPPORTED" for c in r["claims"])

    plain = unsupported(brand.words())
    brand.entry("destination", "https://shop.example/a", {"regulated": False})
    s = brand.words()
    assert s["link"]["code"] == "ADDED" and unsupported(s) == plain and s["cta"] in PS.text_of(s)
    assert s["cta"] not in PS.stated(s, PS.text_of(s))
    by_hand = {**s, "cta": "Every reader doubles the account: https://shop.example/a", "link": None}
    assert unsupported(by_hand) == unsupported({**by_hand, "link": s["link"], "edited_by": "a-person"}) == plain + 1  # a person's words are compared as before


def test_the_purpose_of_a_page_is_checked():
    assert validate("destination", "https://a.example", "RECORD", {"regulated": False}) == {"regulated": False}  # older entries keep their hash
    assert validate("destination", "https://a.example", "RECORD", {"purpose": "  risk course "})["purpose"] == "risk course"
    for bad in ("x", "y" * 201, 5):
        with pytest.raises(RegistryError):
            validate("destination", "https://a.example", "RECORD", {"purpose": bad})

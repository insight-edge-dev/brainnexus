"""Mission 48 (PROPOSED ADR-0089): every field of the profile does what its name says, on the server. Invented pages; no request leaves the machine and nothing is paid."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from brain_nexus.intelligence.by_model import ModelReading
from brain_nexus.intelligence.facts import Facts
from brain_nexus.intelligence.ideas import Ideas
from brain_nexus.intelligence.jobs import Jobs
from brain_nexus.intelligence.overview import Overview
from brain_nexus.intelligence.profiles import Profiles
from brain_nexus.intelligence.questions import Questions
from brain_nexus.intelligence.sources import Sources, judge
from brain_nexus.tests import m48_company as C
from brain_nexus.tests import m48_web as M
from brain_nexus.tests.m48_company import YES, profile, reader, refused, rows, run

X = C.of("m48cp")
A, ONE, W, approve_source, c = X.A, X.ONE, X.W, X.approve_source, X.c

ALL = ["find_sources", "read_history", "look_again", "model_reading", "suggest_topics"]


def test_what_the_company_does_and_where_makes_an_address_fit_better(c):
    s = profile(c, topics=[], industry="Adult education", sub_industries=["Evening courses"], regions=["Goa"], leave_out_domains=["Gossip.example.net"])
    plain = judge("https://a.example.org/", "A page", "about nothing", s)[0]
    points, why, _, _ = judge("https://a.example.org/", "Evening courses in Goa", "", s)
    assert points == plain + 20 and why == ["names the industry: Evening courses", "names a region: Goa"]
    assert judge("https://www.gossip.example.net/x", "Adult education", "", s)[0] == judge("https://old.gossip.example.net/", "Adult education", "", s)[0] == 0
    assert judge("https://notgossip.example.net/", "Adult education", "", s)[0] > 0  # another domain that only ends in the same letters
    with pytest.raises(ValidationError, match="left out at the same time"):
        profile(c, leave_out_domains=["example.com"])  # the company's own site stands below it
    with pytest.raises(ValidationError, match="only a name"):
        profile(c, leave_out_domains=["https://gossip.example.net/"])
    with pytest.raises(ValidationError, match="credential"):
        profile(c, description="our key is sk-proj-" + "a1B2" * 12)


def test_a_field_left_out_and_a_use_switched_off_stop_what_is_open(c, db, settings):
    web, ed, ad = M.Web(M.harbour(), M.riverbank()), W.p(f"{ONE}:editor"), W.p(f"{A}:admin1")
    P, S, J = Profiles(db, settings), Sources(db, settings), Jobs(db, settings)
    about = {"description": "A school at the harbour.", "industry": "Adult education", "audience": ["people who start to save"]}
    P.save(ed, A, ONE, profile(c, **about, leave_out_domains=[M.REG], uses=[x for x in ALL if x not in ("find_sources", "suggest_topics", "model_reading")]))
    kept = P.read(ed, A, ONE)["profile"]["settings"]
    assert {k: kept[k] for k in about} == about
    S.decide(ad, A, ONE, S.from_profile(ed, A, ONE)[0], YES)
    rival = approve_source(db, settings, ONE, f"https://{M.RIVAL}/", category="competitor", competitor="Riverbank Academy", permission_basis="public_api_terms")
    refused("DOMAIN_LEFT_OUT", S.propose, ed, A, ONE, {"url": f"https://{M.REG}/", "kind": "website"})
    refused("USE_OFF", J.start, ed, A, ONE, "discovery")

    # nothing new is looked for while that is off: the pages name a feed and two other sites
    J.start(ed, A, ONE, "history")
    run(reader(db, settings, web), A)
    assert S.listing(ed, A, ONE, state="candidate") | {"sources": 0} == S.listing(ed, A, ONE, state="candidate") | {"sources": 0, "total": 0}

    # subjects and the model are off as well, and say so
    F = Facts(db, settings)
    facts = F.listing(ed, A, ONE, state="waiting", limit=200)
    F.decide(ad, A, ONE, [f["fact_id"] for f in facts["facts"] if "course number" in f["statement"]], "approve", None)
    off = Ideas(db, settings).listing(ed, A, ONE)
    assert off["ideas"] == [] and "switched off" in off["closed_because"]
    refused("USE_OFF", Ideas(db, settings).take, ed, A, ONE, ["topic:risk"])
    page = rows(db, A, ONE, "SELECT document_id FROM ci_documents WHERE state='read' LIMIT 1")[0]["document_id"]
    refused("USE_OFF", ModelReading(db, settings).order, ed, A, ONE, [str(page)], max_microcredits=0)
    assert "switched off" in ModelReading(db, settings).listing(ed, A, ONE)["closed_because"]

    # switched on: the idea names for whom it is, and the queue keeps it
    P.save(ed, A, ONE, profile(c, **about))
    ideas = Ideas(db, settings).listing(ed, A, ONE)
    assert ideas["audience"] == about["audience"] and ideas["closed_because"] is None
    risk = next(x for x in ideas["ideas"] if x["kind"] == "topic")
    assert Ideas(db, settings).take(ed, A, ONE, [risk["key"]])["added"]
    assert rows(db, A, ONE, "SELECT detail FROM topic_queue")[0]["detail"]["audience"] == about["audience"]

    # the count of each subject by year, and the lists that say how long they are
    counted = Overview(db, settings).topics(ed, A, ONE)["topics"]
    years = {y["year"]: y["statements"] for y in counted[0]["years"]}
    assert counted[0]["topic"] == "risk" and min(years) >= 2018 and sum(years.values()) + counted[0]["without_a_day"] == counted[0]["statements"] > 0
    assert F.listing(ed, A, ONE, topic="risk", state="approved", limit=1)["total"] == counted[0]["statements"]
    one = facts["facts"][0]
    assert [f["fact_id"] for f in F.listing(ed, A, ONE, fact_id=one["fact_id"])["facts"]] == [one["fact_id"]]
    assert {f["document_id"] for f in F.listing(ed, A, ONE, document_id=one["document_id"])["facts"]} == {one["document_id"]}
    assert S.listing(ed, A, ONE, category="competitor", limit=1)["total"] == 1

    # the answer for AI can change: a no holds at once, a yes needs somebody else than the person who proposed the address
    own = S.listing(ed, A, ONE, category="company")["sources"][0]
    S.ai(ed, A, ONE, own["source_id"], "refused", "the owner took it back")
    assert Ideas(db, settings).listing(ed, A, ONE)["ideas"] == [] and S.listing(ed, A, ONE, category="company")["sources"][0]["ai_use"] == "refused"
    refused("SELF_APPROVAL", S.ai, ed, A, ONE, own["source_id"], "allowed", "I think so")
    S.ai(ad, A, ONE, own["source_id"], "allowed", "the contract says so")
    assert Ideas(db, settings).listing(ed, A, ONE)["ideas"]

    # an address that is approved and then left out: its reading ends now, and nobody opens it again by mistake
    job = J.start(ed, A, ONE, "refresh")
    assert J.batches(ed, A, ONE, job["job_id"], limit=1)["total"] == job["parts_total"] > 1
    P.save(ed, A, ONE, profile(c, **about, leave_out_domains=[M.RIVAL], uses=[x for x in ALL if x != "look_again"]))
    assert S.one(ed, A, ONE, rival["source_id"])["state"] == "paused"
    refused("DOMAIN_LEFT_OUT", S.change, ad, A, ONE, rival["source_id"], "go_on", "by mistake")
    assert J.batches(ed, A, ONE, job["job_id"])["job"]["state"] == "paused"
    refused("USE_OFF", J.change, ed, A, ONE, job["job_id"], "go_on", "by mistake")
    refused("USE_OFF", J.start, ed, A, ONE, "reread")
    before = len(web.asked)
    run(reader(db, settings, web), A)
    assert len(web.asked) == before
    last = rows(db, A, ONE, "SELECT event->'detail' AS d FROM audit_log WHERE event->'envelope'->>'event_type'='client.research.profile_saved' ORDER BY chain_index DESC LIMIT 1")[0]["d"]
    assert (last["work_paused"], last["sources_paused"]) == (1, 1)


def test_an_older_profile_still_reads_and_only_people_of_the_brand_are_offered_the_question(c, db, settings):
    # a version that was saved before these fields existed
    old = {k: v for k, v in profile(c).model_dump(mode="json").items() if k not in ("description", "industry", "sub_industries", "audience", "leave_out_domains", "uses")}
    assert profile(c).model_validate(old).uses == ALL
    assert Questions(db, settings).gaps(W.p(f"{ONE}:editor"), A, ONE)["may_ask"]
    assert not Questions(db, settings).gaps(W.p("padmin1"), A, ONE)["may_ask"]

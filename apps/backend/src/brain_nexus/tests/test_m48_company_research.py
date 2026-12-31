"""Mission 48 (PROPOSED ADR-0089): the public story of a company, read over years. The path of the directive, 7.17, on a real database and a real worker loop.

Every page is invented and answers from memory (``m48_web``); no request leaves the machine and no model is asked."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import ClientError
from brain_nexus.intelligence.facts import Facts
from brain_nexus.intelligence.jobs import Jobs
from brain_nexus.intelligence.profiles import CiProfileIn, Profiles
from brain_nexus.intelligence.reader import Reader
from brain_nexus.intelligence.sources import Sources
from brain_nexus.memory.category_knowledge import CategoryKnowledgeAdapter
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m48_web as M

UTC = timezone.utc
W = S.world("m48ci")
A, B = W.clients
ONE, TWO, OTHER = f"{A}-one", f"{A}-two", f"{B}-one"
YES = {"decision": "approve", "terms_url": "https://harbour-school.example.com/terms", "terms_read": True, "permission_basis": "own_property", "ai_use": "allowed", "full_text": True,
       "min_delay_ms": 0}


@pytest.fixture(scope="module")
def c(db, settings):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    before = os.environ.get("BN_TEMPORAL_DISPATCH")
    os.environ["BN_TEMPORAL_DISPATCH"] = "queue"
    try:
        with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
            S.onboard(client, W)
            nodes = S.seed(client, W)
            for t in (A, B):
                r = client.post(f"/sandbox/v1/platform/clients/{t}/taxonomy", headers=W.h("padmin1"), json={"node_id": nodes[S.FOREX]["node_id"]})
                assert r.status_code == 201, r.text
            client.node = nodes[S.FOREX]["node_id"]
            yield client
    finally:
        os.environ.pop("BN_TEMPORAL_DISPATCH") if before is None else os.environ.update(BN_TEMPORAL_DISPATCH=before)


def profile(c, **more):
    return CiProfileIn(**{"history_from": "2018-01-01", "website": f"https://{M.OWN}/", "names": ["Harbour School"], "competitors": ["Riverbank Academy"], "topics": ["risk"],
                        "regulators": ["Example Conduct Authority"], "node_id": c.node, "part": "year", "depth": 1, **more})


def refused(code, fn, *a, **k):
    with pytest.raises(ClientError) as e:
        fn(*a, **k)
    assert e.value.code == code, e.value
    return e.value


def reader(db, settings, web, **more):
    return Reader(db, settings, egress=web.way(), isolation="inline", sleep=lambda _s: None, **more)


def run(r, tenant=None, rounds=200):
    """The worker: what is due, then every waiting part, until nothing is left."""
    out = []
    for _ in range(rounds):
        r.due()
        todo = [w for w in r.waiting(50) if tenant is None or w[0] == tenant]
        if not todo:
            r.due()
            return out
        out += [r.work(*w) for w in todo]
    raise AssertionError("the work does not end")


def rows(db, tenant, brand, sql, **par):
    with db.scoped(tenant, brand) as conn:
        return [dict(x) for x in conn.execute(text(sql), par).mappings()]


def approve_source(db, settings, brand, url, kind="website", by=f"{ONE}:editor", **more):
    s = Sources(db, settings)
    src = s.propose(W.p(by), A, brand, {"url": url, "kind": kind, "why": "the site itself", **{k: v for k, v in more.items() if k in ("category", "competitor", "name")}})
    return s.decide(W.p(f"{A}:admin1"), A, brand, src["source_id"], {**YES, **{k: v for k, v in more.items() if k not in ("category", "competitor", "name")}})


def test_a_history_from_2018_is_read_in_years_reviewed_and_used(c, db, settings):
    web, ed, ad = M.Web(M.harbour(), M.riverbank()), W.p(f"{ONE}:editor"), W.p(f"{A}:admin1")
    refused("NO_PROFILE", Jobs(db, settings).start, ed, A, ONE, "history")
    saved = Profiles(db, settings).save(ed, A, ONE, profile(c))["profile"]
    assert saved["range"]["from"] == "2018-01-01" and saved["range"]["moves_along"] and saved["range"]["parts"] == datetime.now(UTC).year - 2017
    refused("NO_SOURCE", Jobs(db, settings).start, ed, A, ONE, "history")

    # the own site is only a candidate until another person approved it
    S1 = Sources(db, settings)
    sid = S1.from_profile(ed, A, ONE)[0]
    refused("SELF_APPROVAL", S1.decide, ed, A, ONE, sid, YES)
    refused("COMPLIANCE_REQUIRED", S1.decide, ad, A, ONE, sid, {"decision": "approve"})
    refused("NO_SOURCE", Jobs(db, settings).start, ed, A, ONE, "history")
    assert S1.decide(ad, A, ONE, sid, YES)["state"] == "approved"
    rival = approve_source(db, settings, ONE, f"https://{M.RIVAL}/", category="competitor", competitor="Riverbank Academy", permission_basis="public_api_terms")

    j = Jobs(db, settings).start(ed, A, ONE, "history", idempotency_key="history-2018-1")
    assert j["parts_total"] == 2 * (saved["range"]["parts"] + 2) and j["parts"] == {"waiting": j["parts_total"]}
    assert Jobs(db, settings).start(ed, A, ONE, "history", idempotency_key="history-2018-1")["duplicate"]
    refused("WORK_OPEN", Jobs(db, settings).start, ed, A, ONE, "history")

    # two parts, then the worker "dies" in the middle of the third: another one goes on, nothing is read twice
    first = reader(db, settings, web, name="one")
    first.work(*first.waiting(1)[0])
    b = first.waiting(1)[0]
    assert first.claim(*b, "one") is not None and reader(db, settings, web, name="two").claim(*b, "two") is None
    with db.scoped(A, ONE) as conn:
        conn.execute(text("UPDATE ci_batches SET lease_until = now() - interval '1 second' WHERE batch_id=:b"), {"b": b[2]})
    before = len(web.asked)
    run(reader(db, settings, web, name="two"), A)
    pages = [u for u in web.asked[before:] if "/news/" in u]
    assert len(pages) == len(set(pages))

    done = Jobs(db, settings).listing(ed, A, ONE)["jobs"][0]
    assert (done["state"], done["parts"]) == ("done", {"done": done["parts_total"]}), done
    docs = {d["url"]: d for d in rows(db, A, ONE, "SELECT url, state, state_why, published_at, published_confidence, published_how, discovered_at, collected_at, version FROM ci_documents")}
    assert docs[f"https://{M.OWN}/news/2018/03/04/story-2018.html"]["state"] == "read"
    assert docs[f"https://{M.OWN}/news/2017/03/04/story-2017.html"]["state"] == "outside"  # before the first day
    assert not any("2017" in u for u in web.asked)  # its address says the day, so it is not even asked for
    assert (docs[f"https://{M.OWN}/private/plan.html"]["state_why"]) == "ROBOTS_DISALLOWED" and not any("/private/" in u for u in web.asked)
    about = docs[f"https://{M.OWN}/about.html"]
    assert (about["state"], about["published_at"], about["published_confidence"]) == ("read", None, "unknown")
    assert docs[f"https://{M.RIVAL}/press/copy.html"]["state_why"] in ("SAME_TEXT", None)

    # found on the way: a feed of the page and the authority it links to; nothing of them was read
    found = {x["host"]: x for x in S1.listing(ed, A, ONE, state="candidate")["sources"]}
    assert found[M.REG]["found_by"] == "page_link" and "Example Conduct Authority" in found[M.REG]["evidence"] and "nothing.example.net" not in found
    assert any(x["found_by"] == "feed_link" for x in found.values())
    assert not any(M.REG in u for u in web.asked)

    # nothing is used before a person approved it
    F1, ask = Facts(db, settings), lambda q, brand=ONE, tenant=A, who=None: (CategoryKnowledgeAdapter(db, settings).context_value(
        W.p(who or f"{brand}:editor"), brand, topic=q, keywords=(), objective_text=q) or {"items": []})["items"]
    q = "when did Harbour School launch course number 8"
    assert ask(q) == []
    facts = F1.listing(ed, A, ONE, state="waiting", limit=200)
    launch = next(f for f in facts["facts"] if "course number 8 " in f["statement"])
    assert (launch["kind"], launch["event_from"], launch["event_confidence"]) == ("launch", "2018-03-04", "stated") and launch["proposed_by"].startswith("system:")
    assert launch["url"].endswith("story-2018.html") and launch["quote"] == launch["statement"]
    deal = next(f for f in facts["facts"] if f["kind"] == "acquisition")
    assert (deal["subject"], deal["event_from"], deal["event_to"], deal["event_confidence"]) == ("Riverbank Academy", "2021-06-01", "2021-06-30", "derived")
    assert sum("acquired Blue Dock" in f["statement"] for f in facts["facts"]) == 1  # the copied page gives no second one
    out = F1.decide(ad, A, ONE, [launch["fact_id"], deal["fact_id"], "00000000-0000-0000-0000-000000000000"], "approve", None)
    assert out["decided"] == 2 and out["results"][2]["why"] == "NOT_FOUND"
    hit = ask(q)
    assert hit and "4 March 2018" in hit[0]["content"] and hit[0]["provenance"]["source_label"] == M.OWN
    assert ask(q, TWO) == [] and ask(q, OTHER, B) == []  # another brand, another client
    refused("SCOPE_DENIED", F1.listing, W.p(f"{OTHER}:editor"), A, ONE)
    assert rows(db, B, OTHER, "SELECT 1 FROM ci_facts") == rows(db, A, TWO, "SELECT 1 FROM ci_facts") == []

    # the source is revoked: its statements leave the store at once
    S1.change(ad, A, ONE, rival["source_id"], "revoke", "the owner asked us")
    assert not any("Blue Dock" in x["content"] for x in ask("who acquired Blue Dock Media"))
    assert {f["state"] for f in F1.listing(ed, A, ONE, source_id=rival["source_id"])["facts"]} == {"revoked"}
    F1.revoke(ad, A, ONE, launch["fact_id"], "it was wrong")
    assert ask(q) == []
    assert timedelta(0) < datetime.now(UTC) - about["discovered_at"] < timedelta(hours=1)

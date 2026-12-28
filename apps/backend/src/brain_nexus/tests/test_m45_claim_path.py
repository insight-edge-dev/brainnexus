"""Mission 45: one piece from its claims to its results. The claim goes its real way over the API; the run, the publication and the
figures are rows a test wrote (no provider was asked, nothing was published)."""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.memory.claims import CHECKS
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m41_content_api import _wire

SAID = "Whole flour in m45 path bread has 12 grams of fibre."
SOURCES = [{"title": "Table of foods", "url": "https://foods.example/flour", "quote": "Whole flour in m45 path bread: 12 grams of fibre."},
           {"title": "Handbook of baking", "url": "https://baking.example/fibre", "quote": "It has 12 grams of fibre."}]
VIDEO = "m45path0001"


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("visit_events", "youtube_analytics_snapshots", "content_revisions", "knowledge_references", "brand_claim_decisions", "brand_claims"):
            x.execute(text(f"DELETE FROM {t} WHERE brand_id = :b"), {"b": S.A})
    S.wipe(admin_engine)


def path(c, piece, who="maker", **kw):
    return S.call(c, who, f"content/items/{piece['id']}/path", **kw)


def put(engine, sql: str, **a) -> None:
    with engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text(sql), a)


def used(engine, piece, item: str, *, level="brand", usage="cited", title="x", source=None) -> None:
    put(engine, "INSERT INTO knowledge_references (tenant_id, brand_id, execution_id, step_id, role_id, usage, purpose, level, item_ref, item_id, title, source_label,"
                " claim_support, synthetic, composer_version) VALUES (:t, :b, :e, :s, 'A15', :u, 'role_context', :l, :r, :i, :ti, :so, true, false, 'v1')",
        t=T1, b=S.A, e=piece["run"], s=f"s-{uuid.uuid4().hex[:8]}", u=usage, l=level, r=f"{level}:{item}", i=item, ti=title, so=source)


def claim(c) -> dict:
    one = S.call(c, "maker", "claims", {"brand_id": S.A, "statement": SAID, "kind": "fact", "topic": "m45 path bread", "sources": SOURCES}, code=201)
    return S.call(c, "editor", f"claims/{one['claim_id']}/decision", {"brand_id": S.A, "decision": "supported", "note": "read both", "checked": list(CHECKS)})


def test_a_piece_without_any_record_names_every_missing_step(c, admin_engine):
    v = path(c, S.finished(admin_engine))
    assert [m["step"] for m in v["missing"]] == ["claims", "sources", "publications", "figures", "follow_ups"]  # the run itself is there
    assert (v["claims"], v["other_knowledge"], v["publications"]) == ([], [], []) and v["versions"][0]["decision"] == "PENDING"


def test_the_whole_path_of_one_piece(c, admin_engine):
    k = claim(c)
    one, two = S.finished(admin_engine, "First version", pipeline="shorts"), S.finished(admin_engine, "Second version", pipeline="shorts")
    S.approve(c, "approver", one)  # before there is a second version: a decision is always about the newest one
    put(admin_engine, "INSERT INTO content_revisions (revision_id, tenant_id, brand_id, content_id, kind, source_run_id, source_version, new_run_id, requested_by,"
                      " requested_human) VALUES (:i, :t, :b, :c, 'regeneration', :o, 1, :n, 'm45c-maker', true)",
        i=uuid.uuid4(), t=T1, b=S.A, c=one["id"], o=one["run"], n=two["run"])
    used(admin_engine, one, k["chunk_id"], title=SAID)
    used(admin_engine, two, k["chunk_id"], title=SAID)
    used(admin_engine, two, "n-1", level="shared", usage="provided", title="How dough rises", source="Shared handbook")
    used(admin_engine, two, "n-2", level="shared", usage="context", title="Only for the plan")
    ref = {"job": S.job(admin_engine, two, ref=VIDEO), "practice": S.job(admin_engine, one, ref="m45path0002", synthetic=True, state="PENDING")}
    put(admin_engine, "INSERT INTO publication_job_events (tenant_id, brand_id, job_id, event, state, actor_id) VALUES (:t, :b, :j, 'published', 'PUBLISHED', 'm45c')",
        t=T1, b=S.A, j=ref["job"])
    for n, (views, syn, last, rev) in enumerate(((5, False, "2026-12-07", 1), (90, False, "2026-12-14", 1), (120, False, "2026-12-14", 2), (9999, True, "2026-12-20", 1))):
        put(admin_engine, "INSERT INTO youtube_analytics_snapshots (snapshot_id, tenant_id, brand_id, connection_id, youtube_channel_id, level, video_id, source, period_start,"
                          " period_end, metrics, availability, content_sha256, synthetic, created_by, revision) VALUES (:i, :t, :b, :k, :ch, 'video', :v, 'analytics_api',"
                          " '2026-12-01', CAST(:l AS date), CAST(:m AS jsonb), '{}', :h, :s, 'm45c', :r)",
            i=uuid.uuid4(), t=T1, b=S.A, k=uuid.UUID(int=7), ch="UC" + "m" * 22, v=VIDEO, l=last, m=json.dumps({"views": views, "likes": 4}),
            h=hashlib.sha256(f"{n}".encode()).hexdigest(), s=syn, r=rev)
    ids = [uuid.uuid4() for _ in range(4)]
    for n, (kind, back) in enumerate((("click", None), ("conversion", None), ("conversion", None), ("reversal", ids[1]))):
        put(admin_engine, "INSERT INTO visit_events (event_id, tenant_id, brand_id, journey, journey_entry_id, job_id, destination, consent_entry, recorded_via, provider,"
                          " account_name, report_key, visit, kind, takes_back, occurred_at, synthetic, recorded_by, body_sha256) VALUES (:i, :t, :b, 'm45c-link', :e, :j,"
                          " 'https://shop.example/', 'c-1', 'callback', 'm45c', 'm45c', :n, :n, :k, :r, now(), false, 'm45c', :h)",
            i=ids[n], t=T1, b=S.A, e=uuid.UUID(int=8), j=ref["job"], n=f"m45c-visit-{n}", k=kind, r=back, h="c" * 64)

    after = S.finished(admin_engine, "The long film", pipeline="longform")
    S.call(c, "maker", f"content/items/{one['id']}/related", {"to_content": after["id"], "kind": "long_version", "reason": "same subject, more time"})

    v = path(c, one)
    got, = v["claims"]
    assert got["claim"]["statement"] == SAID and got["cited"] and got["versions"] == [1, 2]
    assert (got["claim"]["state"], got["claim"]["entered_by"], got["claim"]["confirmed_by"]) == ("in_use", "m45c-maker", ["m45c-editor"])
    assert [s["url"] for s in got["claim"]["sources"]] == [s["url"] for s in SOURCES]
    assert [(x["title"], x["source"], x["cited"]) for x in v["other_knowledge"]] == [("How dough rises", "Shared handbook", False)]  # what only the plan saw is not named
    assert [(x["version"], x["execution_id"], x["decision"]) for x in v["versions"]] == [(1, str(one["run"]), "GO"), (2, str(two["run"]), "PENDING")]
    assert v["versions"][0]["passport_version"] == 1 and v["versions"][0]["decided_by"] == "m45c-approver"
    pub = {x["job_id"]: x for x in v["publications"]}
    out, held = pub[ref["job"]], pub[ref["practice"]]
    assert (out["version"], out["state"], out["practice"], out["exact"]) == (2, "PUBLISHED", False, True) and out["published_at"] and (held["version"], held["practice"], held["figures"]) == (1, True, None)
    # the newest reading of the same kind, never the practice one
    assert (out["figures"]["to_day"], out["figures"]["values"][0]) == ("2026-12-14", {"label": "Views", "value": 120.0}) and out["figures"]["practice"] is False
    assert [(x["how"], x["clicks"], x["results"]) for x in out["link_results"]] == [("reported", 1, 1)]  # one of two was taken back
    nxt, = v["follow_ups"]
    assert (nxt["direction"], nxt["state"], nxt["content_id"], nxt["title"], nxt["link"]) == ("to", "accepted", after["id"], "The long film", None)  # not public: no address
    back = path(c, after)
    assert [(x["direction"], x["content_id"]) for x in back["follow_ups"]] == [("from", one["id"])] and "follow_ups" in [m["step"] for m in back["missing"]]
    assert v["missing"] == []
    _wire(v)  # what the page may show
    # a doubt about the claim shows here at once
    S.call(c, "approver", f"claims/{k['claim_id']}/decision", {"brand_id": S.A, "decision": "challenged", "note": "a newer table exists", "checked": []})
    now, = path(c, one)["claims"]
    assert now["claim"]["state"] == "challenged" and "Doubted" in now["claim"]["state_text"]


def test_an_entry_keeps_the_newest_title_that_was_recorded(c, admin_engine):
    """A later step may use the same entry without writing its title or source down; the page still names it."""
    p = S.finished(admin_engine)
    named, bare = f"m45c-{uuid.uuid4().hex[:8]}", f"m45c-{uuid.uuid4().hex[:8]}"
    for title, source in (("Old name", "Old shelf"), ("How dough rises", "Shared handbook"), (None, None), ("  ", " ")):
        used(admin_engine, p, named, level="shared", title=title, source=source)
    used(admin_engine, p, bare, level="shared", title=None)
    got = {x["title"]: x["source"] for x in path(c, p)["other_knowledge"]}
    assert got == {"How dough rises": "Shared handbook", "Entry without a title": None}


def test_only_the_team_of_the_brand_reads_it(c, admin_engine):
    p = S.finished(admin_engine)
    path(c, p, "viewer", code=403, error="FORBIDDEN")
    for who in ("neighbour", "stranger"):
        path(c, p, who, code=404)
    path(c, {"id": f"pr-{uuid.uuid4()}"}, code=404)
    assert path(c, p, "padmin", tenant_id=T1)["content_id"] == p["id"]

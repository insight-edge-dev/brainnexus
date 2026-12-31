"""Mission 48 (PROPOSED ADR-0089): the edges of the company research: the first and the last second of a range, a redirect nobody approved, a file that cannot be read, an entry that
cannot be stored, two orders in one moment, and a very large history. Invented pages from memory; nothing leaves the machine and nothing is paid."""

from __future__ import annotations

import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.store import BrainStore
from brain_nexus.connectors import egress as eg
from brain_nexus.core.clients import ClientError
from brain_nexus.intelligence.by_model import ModelReading
from brain_nexus.intelligence.facts import Facts
from brain_nexus.intelligence.ideas import Ideas
from brain_nexus.intelligence.jobs import Jobs
from brain_nexus.intelligence.keeping import Pages
from brain_nexus.intelligence.overview import MOST_COMPARED, Overview
from brain_nexus.intelligence.profiles import Profiles
from brain_nexus.intelligence.questions import Questions
from brain_nexus.memory import embeddings
from brain_nexus.tests import m48_company as C
from brain_nexus.tests import m48_web as M
from brain_nexus.tests.m48_company import profile, reader, refused, rows, run

X = C.of("m48ce")
A, ONE, TWO, W, c, approve_source = X.A, X.ONE, X.TWO, X.W, X.c, X.approve_source

UTC = timezone.utc
HOST = "paper.example.com"
SEATS = "Harbour School opened its room number {n} for new people."


@pytest.fixture
def web(c, db, settings):
    """One approved paper for the first brand, with its pages; read once."""
    if not rows(db, A, ONE, "SELECT 1 FROM ci_profiles"):
        Profiles(db, settings).save(W.p(f"{ONE}:editor"), A, ONE, profile(c, website=None, history_from="2020-01-01", history_to="2020-12-31"))
        approve_source(db, settings, ONE, f"https://{HOST}/", permission_basis="public_api_terms")

    def read(pages, **raw):
        w = M.Web(M.site(HOST, {"/": M.page("Paper", None, "The front page of the paper of the harbour town."), **pages}, sitemap={"/": None, **dict.fromkeys(pages), **dict.fromkeys(raw.get("raw", {}))}))
        w.pages |= {f"https://{HOST}{p}": v for p, v in raw.get("raw", {}).items()}
        Jobs(db, settings).start(W.p(f"{ONE}:editor"), A, ONE, "history")
        run(reader(db, settings, w), A)
        assert Jobs(db, settings).listing(W.p(f"{ONE}:editor"), A, ONE)["jobs"][0]["state"] == "done"
        return w
    return read


def states(db):
    return {d["url"].removeprefix(f"https://{HOST}"): (d["state"], d["state_why"]) for d in rows(db, A, ONE, "SELECT url, state, state_why FROM ci_documents")}


def test_the_first_and_the_last_second_of_the_range_belong_to_it_in_the_time_of_the_reader(web, db):
    days = {"/before.html": "2019-12-31T23:59:59Z", "/first.html": "2020-01-01T00:00:00Z", "/last.html": "2020-12-31T23:59:59Z", "/after.html": "2021-01-02T00:00:00Z",
            # 1 January there, still 31 December in the time everything is kept in
            "/east.html": "2020-01-01T04:00:00+05:30", "/leap.html": "2020-02-29"}
    web({p: M.page(p, d, SEATS.format(n=i + 10)) for i, (p, d) in enumerate(days.items())})
    got = {p: s for p, (s, _why) in states(db).items() if p in days}
    assert got == {"/before.html": "outside", "/first.html": "read", "/last.html": "read", "/after.html": "outside", "/east.html": "outside", "/leap.html": "read"}
    at = {r["url"].rsplit("/", 1)[1]: r["published_at"] for r in rows(db, A, ONE, "SELECT url, published_at FROM ci_documents WHERE state='read' AND published_at IS NOT NULL")}
    assert at["first.html"] == datetime(2020, 1, 1, tzinfo=UTC) and at["leap.html"].date() == date(2020, 2, 29)


def test_a_redirect_to_an_address_nobody_approved_is_not_followed(web, db):
    class Turning(M.Web):
        def request(self, *, host, path, headers, **kw):
            if path in ("/away.html", "/inside.html"):
                self.asked.append(f"https://{host}{path}")
                return eg.RawResponse(302, {"location": "https://elsewhere.example.net/x" if path == "/away.html" else "https://10.0.0.7/secret"}, b"")
            return super().request(host=host, path=path, headers=headers, **kw)

    before, M.Web = M.Web, Turning
    try:
        w = web({"/away.html": M.page("Away", "2020-05-01", SEATS.format(n=31)), "/inside.html": M.page("Inside", "2020-05-02", SEATS.format(n=32))})
    finally:
        M.Web = before
    got = states(db)
    assert got["/away.html"][0] in ("failed", "skipped") and got["/inside.html"][0] in ("failed", "skipped") and all(got[p][1] for p in ("/away.html", "/inside.html")), got
    assert any(u.endswith("/away.html") for u in w.asked) and not any("elsewhere" in u or "10.0.0.7" in u for u in w.asked)
    assert not rows(db, A, ONE, "SELECT 1 FROM ci_facts WHERE statement LIKE '%number 31 %' OR statement LIKE '%number 32 %'")


def test_a_file_that_cannot_be_read_is_named_and_the_others_are_read(web, db):
    web({"/good.html": M.page("Good", "2020-06-01", SEATS.format(n=41))},
        raw={"/broken.pdf": (200, "application/pdf", b"%PDF-1.7\nthis is no document\n%%EOF"), "/empty.html": (200, "text/html", b"<html><body></body></html>"),
             "/half.docx": (200, "application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"PK\x03\x04 cut off")})
    got = states(db)
    assert got["/good.html"] == ("read", None)
    for p in ("/broken.pdf", "/empty.html", "/half.docx"):
        assert got[p][0] in ("skipped", "failed") and got[p][1], (p, got[p])


def test_when_the_entry_cannot_be_stored_the_statement_still_waits_and_can_be_approved_later(web, db, settings, monkeypatch):
    web({"/later.html": M.page("Later", "2020-07-01", "Harbour School launched its course number 51 on 1 July 2020 for new people.")})
    F, ad = Facts(db, settings), W.p(f"{A}:admin1")
    fid = next(f["fact_id"] for f in F.listing(ad, A, ONE, state="waiting", limit=200)["facts"] if "number 51 " in f["statement"])
    entries = lambda: rows(db, A, ONE, "SELECT count(*) AS n FROM client_intelligence_items")[0]["n"]  # noqa: E731
    n = entries()

    def down(*_a, **_k):
        raise RuntimeError("no vector")

    with monkeypatch.context() as m:
        m.setattr(embeddings.SyntheticHashingEmbedder, "embed", down)
        with pytest.raises(RuntimeError, match="no vector"):
            F.decide(ad, A, ONE, [fid], "approve", None)
    assert next(f for f in F.listing(ad, A, ONE, fact_id=fid)["facts"])["state"] == "waiting" and entries() == n
    assert F.decide(ad, A, ONE, [fid], "approve", None)["decided"] == 1 and entries() == n + 1


def test_two_orders_in_one_moment_are_one_order_and_the_money_of_the_other_is_free(web, db, settings, monkeypatch):
    from brain_nexus.core import generation_activation as ga

    web({"/paid.html": M.page("Paid", "2020-08-01", SEATS.format(n=61))})
    ed = W.p(f"{ONE}:editor")
    page = next(p["document_id"] for p in Pages(db, settings).listing(ed, A, ONE, state="read")["pages"] if p["url"].endswith("paid.html"))
    with db.scoped(A, ONE) as conn:
        s = Profiles.profile(conn)["settings"]
    Profiles(db, settings).save(ed, A, ONE, s.model_copy(update={"money_month_microcredits": 500_000}))
    monkeypatch.setattr(ga, "server", lambda _s: "staging")
    both, opened, closed, lock = threading.Barrier(2, timeout=30), [], [], threading.Lock()

    class At(ModelReading):
        def _open(self, p, tenant, brand, ids, most, code):  # both have asked, neither has written down its order
            # the books of the money have their own tests; here is only who may go on
            key = f"edge:{secrets.token_hex(8)}"
            made, _ = BrainStore(self.db, self.settings).create(tenant_id=tenant, brand_id=brand, property_id=None, actor_id=p.actor_id, correlation_id=key, idempotency_key=key,
                                                                request_sha256="0" * 64, objective={"kind": "company_reading"})
            run = str(made["execution_id"])
            with lock:
                opened.append(run)
            both.wait()
            return run

        def _close(self, tenant, brand, run):
            with lock:
                closed.append(run)

    out = []

    def order():
        try:
            out.append(At(db, settings).order(ed, A, ONE, [page], max_microcredits=100_000)["state"])
        except ClientError as e:
            out.append(e.code)

    ts = [threading.Thread(target=order) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    left = rows(db, A, ONE, "SELECT CAST(execution_id AS text) AS e FROM ci_model_orders WHERE finished_at IS NULL")
    assert sorted(out) == ["WORK_OPEN", "waiting"] and len(left) == 1 and {left[0]["e"], *closed} == set(opened) and len(closed) == 1
    refused("WORK_OPEN", ModelReading(db, settings).order, ed, A, ONE, [page], max_microcredits=100_000)


def test_every_view_of_a_very_large_history_answers_and_its_numbers_are_whole(c, db, settings, admin_engine):
    """60,000 pages and 24,000 statements of nine years, written directly: this is about the views, not about the reading."""
    ed, many, said = W.p(f"{TWO}:editor"), 60_000, 24_000
    Profiles(db, settings).save(ed, A, TWO, profile(c, website=None, part="month"))
    sid = approve_source(db, settings, TWO, f"https://{HOST}/", by=f"{TWO}:editor", permission_basis="public_api_terms", category="competitor", competitor="Riverbank Academy")["source_id"]
    par = {"t": A, "b": TWO, "s": sid, "n": many, "f": said}
    def seen():  # as the database does it by itself on a server
        with admin_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text("ANALYZE ci_documents, ci_document_versions, ci_facts"))

    with db.scoped(A, TWO) as conn:
        conn.execute(text(
            "INSERT INTO ci_documents (tenant_id, brand_id, source_id, url, url_key, state, title, version, published_at, published_confidence, collected_at) SELECT :t, :b, CAST(:s AS uuid),"
            f" 'https://{HOST}/n/' || i, encode(sha256(CAST('u' || i AS bytea)), 'hex'), 'read', 'Page ' || i, 1, timestamptz '2018-01-01 00:00Z' + i * interval '75 minutes', 'stated', now()"
            " FROM generate_series(1, :n) i"), par)
    seen()
    with db.scoped(A, TWO) as conn:
        conn.execute(text(
            "INSERT INTO ci_document_versions (tenant_id, brand_id, document_id, version, text, text_sha256, fingerprint, media, bytes, language, reader) SELECT tenant_id, brand_id, document_id,"
            " 1, 'The words of ' || url, url_key, left(url_key, 16), 'text/html', 40, 'en', 'html-1' FROM ci_documents WHERE brand_id=:b"), par)
    seen()
    with db.scoped(A, TWO) as conn:
        # one kind and one name for all of them, and the same words: the worst case for everything that compares
        conn.execute(text(
            "INSERT INTO ci_facts (tenant_id, brand_id, document_id, document_version, source_id, kind, statement, quote, quote_start, fact_key, event_from, event_to, event_confidence, subject,"
            " topics, figures, confidence, extracted_by, state, proposed_by, decided_by, decided_at, created_at) SELECT :t, :b, document_id, 1, source_id, 'result',"
            " 'Revenue of Riverbank Academy grew ' || (row_number() OVER ()) % 7 || '% in this month.', 'Revenue of Riverbank Academy grew', 0, url_key, CAST(published_at AS date),"
            " CAST(published_at AS date), 'stated', 'Riverbank Academy', '{risk}', CAST('[{\"text\": \"7%\", \"unit\": \"%\", \"value\": 7, \"about\": \"grew month revenue\"}]' AS jsonb), 60,"
            " 'test', 'approved', 'system:test', 'a-person', now(), now() FROM ci_documents WHERE brand_id=:b ORDER BY url_key LIMIT :f"), par)
    seen()
    O, P, F, took = Overview(db, settings), Pages(db, settings), Facts(db, settings), {}

    def timed(name, fn, *a, **k):
        t = time.perf_counter()
        r = fn(ed, A, TWO, *a, **k)
        took[name] = round(time.perf_counter() - t, 2)
        return r

    cov = timed("coverage", O.coverage)
    assert sum(p["pages_read"] for p in cov["parts"]) == rows(db, A, TWO, "SELECT count(*) AS n FROM ci_documents WHERE published_at < now()")[0]["n"] and len(cov["parts"]) >= 100
    assert sum(p["statements"] for p in cov["parts"]) == rows(db, A, TWO, "SELECT count(*) AS n FROM ci_facts WHERE event_from <= CAST(now() AS date)")[0]["n"]
    rival = next(x for x in timed("competitors", O.competitors)["competitors"] if x["name"] == "Riverbank Academy")
    assert (rival["statements"], rival["kinds"], len(rival["latest"])) == (said, {"result": said}, 5)
    twice = timed("contradictions", O.contradictions)
    assert twice["pairs"] == [] and twice["more"] and said > MOST_COMPARED  # nothing differs, and it says that not everything was compared
    assert next(x for x in timed("topics", O.topics)["topics"] if x["topic"] == "risk")["statements"] == said
    assert "Riverbank Academy" not in timed("missing", O.missing)["competitors"]
    assert timed("statements", F.listing, state="approved", limit=50)["total"] == said and timed("words", F.listing, q="revenue", limit=50)["total"] == said
    assert timed("pages", P.listing, state="read", limit=50)["total"] == many
    timed("status", O.status), timed("timeline", O.timeline), timed("seasons", O.seasons), timed("ideas", Ideas(db, settings).listing), timed("ask", Questions(db, settings).ask, "how did the revenue of Riverbank Academy grow", keep_gap=False)
    print(f"\n{many} pages, {said} statements, seconds: {took}")
    assert max(took.values()) < 8, took


def test_what_happened_today_counts_today(c, db, settings):
    ed, today = W.p(f"{TWO}:editor"), datetime.now(UTC).date()
    parts = Overview(db, settings).coverage(ed, A, TWO)["parts"]
    with db.scoped(A, TWO) as conn:
        conn.execute(text("UPDATE ci_facts SET event_from=:d, event_to=:d WHERE fact_id=(SELECT fact_id FROM ci_facts WHERE event_from < :m ORDER BY fact_id LIMIT 1)"),
                     {"d": today, "m": today - timedelta(days=62)})
    assert Overview(db, settings).coverage(ed, A, TWO)["parts"][-1]["statements"] == parts[-1]["statements"] + 1

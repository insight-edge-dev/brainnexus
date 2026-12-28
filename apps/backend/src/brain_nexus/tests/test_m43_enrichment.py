"""Mission 43: deterministic enrichment and the source collectors without a database (pure; no network).

Every fetch uses an injected transport, or the loopback test mode against a server inside this process.
"""

from __future__ import annotations

import http.server
import io
import threading
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.connectors import egress as eg
from brain_nexus.memory import enrichment as E
from brain_nexus.memory.embeddings import SyntheticHashingEmbedder, cosine_distance
from brain_nexus.sandbox import knowledge_acquisition as KA
from brain_nexus.sandbox import knowledge_collectors as KC

UTC = timezone.utc
NOW = datetime(2026, 12, 20, 12, tzinfo=UTC)
SINCE = NOW - timedelta(days=30)
HOST = "www.example.com"
NODE = {"name": "Sourdough", "slug": "sourdough", "keywords": ["starter"], "path_label": "x"}


def index() -> dict:
    def n(i, parent, name, kw):
        return {"node_id": i, "parent_id": parent, "name": name, "keywords": kw, "level": "niche", "status": "active"}
    return {x["node_id"]: x for x in (n("a", None, "Food", []), n("b", "a", "Baking", ["oven spring"]),
                                      n("c", "b", "Sourdough baking", ["starter", "hydration"]),
                                      n("d", "b", "Pastry", ["laminated dough"]))}


# ---- enrichment -------------------------------------------------------------------------------------------------------
def test_topics_come_from_the_taxonomy_and_recurring_phrases():
    v = E.vocabulary(index(), "c")
    assert {"starter", "hydration", "oven_spring", "laminated_dough"} <= set(v)  # node, lineage and siblings
    t = E.topics_of("Feeding a starter", "A starter needs flour. High hydration helps. Cold proof times matter; cold "
                    "proof is slow.", v)
    assert t[0] == "starter" and "hydration" in t and "cold_proof" in t and "laminated_dough" not in t
    assert E.topics_of("Upstarters", "nothing relevant", v, phrases=False) == []  # whole words only
    assert E.vocabulary(index(), None) == {} and E.vocabulary(index(), "zz") == {}


def test_entities_never_contain_contact_data():
    e = E.entities_of("Report", "The Bread Institute said 45% of bakers pay $1,200 in 2026. Mail jo@example.com or "
                      "call +1 555 010 9999. The Bread Institute")
    got = {(x["kind"], x["value"]) for x in e}
    assert ("name", "Bread Institute") in got and ("percentage", "45%") in got and ("money", "$1,200") in got
    assert ("year", "2026") in got and not any("@" in x["value"] or "555" in x["value"] for x in e)


def test_classification_names_what_it_could_not_decide():
    v = E.vocabulary(index(), "c")
    c = E.classify("How to feed a starter", "This is a step by step guide to the starter that you will use for all of "
                   "your bread.", v, ["starter"], "c")
    assert (c["content_type"], c["language"], c["node_match"]) == ("how_to", "en", "assigned_node")
    assert E.classify("Kurz", "nur Worte", v, [], "c")["node_match"] == "not_reported"
    assert E.language_of("xyz") == "not_reported" and E.language_of("\u0928\u092e\u0938\u094d\u0924\u0947 " * 4) == "hi"


def test_near_duplicates_need_both_signals():
    a = "Feed the starter every twelve hours with equal parts flour and water, then keep it at room temperature."
    b = "Feed the starter every twelve hours with equal parts flour and water, then keep it at room temperature today."
    c = "Laminated pastry needs cold butter and long rests between folds to keep every layer separate."
    emb = SyntheticHashingEmbedder()
    d = lambda x, y: cosine_distance(emb.vector(x), emb.vector(y))  # noqa: E731
    assert E.is_near_duplicate(d(a, b), a, b) and not E.is_near_duplicate(d(a, c), a, c)
    assert not E.is_near_duplicate(0.0, a, c)  # a vector collision alone never hides an item


def test_reliability_leaves_missing_data_out_instead_of_counting_zero():
    kw = dict(completed=0, failed=0, approved=0, rejected=0, quarantined=0, stored=0, near_duplicates=0)
    r = E.reliability(**kw)
    assert r["score"] is None and set(r["missing"]) == set(r["components"])
    r = E.reliability(**{**kw, "completed": 3, "failed": 1, "stored": 4})
    assert r["components"]["review_approval"] is None and 0 < r["score"] < 1 and "not reported" in r["basis"]
    assert E.reliability(**{**kw, "completed": 4, "stored": 4, "approved": 4})["score"] == 1.0


# ---- collectors (fake transport) ----------------------------------------------------------------------------------------
class Site:
    """Path -> (status, content type, body). Records every request."""

    def __init__(self, pages: dict):
        self.pages, self.calls = pages, []

    def request(self, **kw):
        self.calls.append(kw["path"])
        status, ctype, body = self.pages.get(kw["path"], (404, "text/plain", b"no"))
        return eg.RawResponse(status, {"content-type": ctype}, body if isinstance(body, bytes) else body.encode())


def collector(kind: str, pages: dict, host: str = HOST):
    site = Site(pages)
    pol = eg.ConnectorEgressPolicy.from_dict(f"knowledge_{kind}", {"hosts": [host], "rate_limit": 100, "content_types": [
        "text/html", "text/plain", "application/json", "application/xml", "application/rss+xml", "application/atom+xml"]})
    f = eg.EgressFetcher({pol.connector_id: pol}, transport=site, resolver=lambda h, p: ["93.184.216.34"], enabled=True)
    return KC.NetworkCollector(kind, f, isolation="inline"), site


def rss(items, nxt=""):
    link = f'<atom:link rel="next" href="{nxt}"/>' if nxt else ""
    return ('<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel><title>T</title>' + link + "".join(
        f"<item><title>{t}</title><link>https://{HOST}/{i}</link><description>&lt;p&gt;{d}&lt;/p&gt;&lt;script&gt;x()"
        f"&lt;/script&gt;</description><pubDate>{p}</pubDate></item>" for i, t, d, p in items) + "</channel></rss>")


def test_rss_backfill_follows_archives_and_increments_oldest_first():
    pages = {"/feed": (200, "application/rss+xml", rss([("3", "Three", "third", "Fri, 18 Dec 2026 10:00:00 GMT"),
                                                        ("2", "Two", "second", "Thu, 10 Dec 2026 10:00:00 GMT")], "/feed?p=2")),
             "/feed?p=2": (200, "application/rss+xml", rss([("1", "One", "first", "Tue, 01 Dec 2026 10:00:00 GMT"),
                                                            ("0", "Old", "old", "Thu, 01 Oct 2026 10:00:00 GMT")]))}
    c, site = collector("rss", pages)
    out = c.fetch({"url": f"https://{HOST}/feed"}, NODE, SINCE, NOW, 20)
    assert [e.title for e in out] == ["One", "Two", "Three"] and out[0].content == "first"  # script dropped
    assert all(e.synthetic for e in out) and c.detail["pages"] == 2 and c.network_calls == 2  # injected transport
    c, site = collector("rss", pages)
    out = c.fetch({"url": f"https://{HOST}/feed"}, NODE, datetime(2026, 12, 10, 10, tzinfo=UTC), NOW, 20)
    assert [e.title for e in out] == ["Three"] and site.calls == ["/feed"]  # the page already reaches the cursor
    c, _ = collector("rss", pages)
    assert [e.title for e in c.fetch({"url": f"https://{HOST}/feed"}, NODE, SINCE, NOW, 1)] == ["One"]  # none skipped


def test_a_feed_never_leaves_its_host_and_dtds_are_refused():
    c, site = collector("rss", {"/feed": (200, "application/xml", rss([("1", "A", "b", "Fri, 18 Dec 2026 10:00:00 GMT")],
                                                                      "https://evil.example.org/feed"))})
    assert len(c.fetch({"url": f"https://{HOST}/feed"}, NODE, SINCE, NOW, 20)) == 1 and site.calls == ["/feed"]
    c, _ = collector("rss", {"/feed": (200, "application/xml", '<!DOCTYPE x [<!ENTITY a "b">]><rss>&a;</rss>')})
    with pytest.raises(KA.CollectorError) as e:
        c.fetch({"url": f"https://{HOST}/feed"}, NODE, SINCE, NOW, 20)
    assert e.value.code == "DTD_REFUSED"
    with pytest.raises(KA.CollectorError) as e:
        c.fetch({"url": "https://other.example.com/feed"}, NODE, SINCE, NOW, 20)
    assert e.value.code == "HOST_NOT_ALLOWLISTED"


ART = "<html><head><title>{t}</title></head><body><nav>Menu</nav><article><p>{b}</p></article></body></html>"
LONG = "A long enough article paragraph about proofing dough in a warm kitchen, with one useful detail. "


def test_website_reads_the_sitemap_inside_the_window_and_obeys_robots():
    sm = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(
        f"<url><loc>https://{HOST}{u}</loc><lastmod>{d}</lastmod></url>" for u, d in (
            ("/blog/new", "2026-12-15"), ("/blog/old", "2025-01-01"), ("/blog/private", "2026-12-16"),
            ("/shop/x", "2026-12-16"))) + "<url><loc>https://evil.example.org/blog/z</loc></url></urlset>")
    pages = {"/robots.txt": (200, "text/plain", f"User-agent: *\nDisallow: /blog/private\nSitemap: https://{HOST}/sm.xml"),
             "/sm.xml": (200, "application/xml", sm), "/blog/": (200, "text/html", ART.format(t="Home", b=LONG)),
             "/blog/new": (200, "text/html", ART.format(t="New", b=LONG + "New."))}
    c, site = collector("website_fetch", pages)
    out = c.fetch({"url": f"https://{HOST}/blog/"}, NODE, SINCE, NOW, 20)
    assert [e.title for e in out] == ["Home", "New"] and "Menu" not in out[0].content
    assert out[0].published_at is None and out[1].published_at.date().isoformat() == "2026-12-15"
    assert site.calls == ["/robots.txt", "/sm.xml", "/blog/", "/blog/new"] and c.position == NOW
    c, site = collector("website_fetch", {**pages, "/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /")})
    with pytest.raises(KA.CollectorError) as e:
        c.fetch({"url": f"https://{HOST}/blog/"}, NODE, SINCE, NOW, 20)
    assert e.value.code == "ROBOTS_DISALLOWED" and site.calls == ["/robots.txt"]
    c, _ = collector("website_fetch", {**pages, "/robots.txt": (503, "text/plain", "")})
    with pytest.raises(KA.CollectorError) as e:  # unreadable robots = no collection
        c.fetch({"url": f"https://{HOST}/blog/"}, NODE, SINCE, NOW, 20)
    assert e.value.code == "ROBOTS_UNAVAILABLE"


def test_public_api_and_youtube_channel():
    pages = {"/v1": (200, "application/json", '{"items":[{"id":7,"title":"T","summary":"<b>S</b> text",'
                                              '"published_at":"2026-12-18T00:00:00Z"}],"next":"/v1?p=2"}'),
             "/v1?p=2": (200, "application/json", '{"items":[{"name":"N","text":"Body","date":"2026-12-02"}, 3]}')}
    c, _ = collector("public_api", pages)
    out = c.fetch({"url": f"https://{HOST}/v1"}, NODE, SINCE, NOW, 20)
    assert [(e.title, e.content) for e in out] == [("N", "Body"), ("T", "S text")]
    c, _ = collector("public_api", {"/v1": (200, "application/json", '{"error": "x"}')})
    with pytest.raises(KA.CollectorError) as e:
        c.fetch({"url": f"https://{HOST}/v1"}, NODE, SINCE, NOW, 20)
    assert e.value.code == "RECORDS_NOT_FOUND"
    cid = "UC" + "a" * 22
    atom = ('<feed xmlns="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/"><entry><id>yt:1</id>'
            '<title>Video</title><link rel="alternate" href="https://www.youtube.com/watch?v=1"/><published>2026-12-17T0'
            '0:00:00+00:00</published><media:group><media:title>Other</media:title><media:description>What we cover'
            '</media:description></media:group></entry></feed>')
    c, site = collector("youtube_channel", {f"/feeds/videos.xml?channel_id={cid}": (200, "text/xml", atom)},
                        "www.youtube.com")
    c.egress.policies["knowledge_youtube_channel"] = eg.ConnectorEgressPolicy.from_dict(
        "knowledge_youtube_channel", {"hosts": ["www.youtube.com"]})
    out = c.fetch({"url": f"https://www.youtube.com/channel/{cid}"}, NODE, SINCE, NOW, 20)
    assert (out[0].title, out[0].content, out[0].external_ref) == ("Video", "What we cover",
                                                                   "https://www.youtube.com/watch?v=1")
    assert "most recent" in c.detail["coverage"]
    for bad in ("https://www.youtube.com/@name", "https://example.com/channel/" + cid):
        with pytest.raises(KA.CollectorError):
            KC.channel_feed_url(bad)


def test_a_real_socket_fetch_over_loopback():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = rss([("1", "Loop", "back", "Fri, 18 Dec 2026 10:00:00 GMT")]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/xml")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        pol = eg.ConnectorEgressPolicy("knowledge_rss", frozenset({"127.0.0.1"}))
        f = eg.EgressFetcher({"knowledge_rss": pol}, resolver=lambda h, p: ["127.0.0.1"], enabled=True,
                             loopback_test_mode=True)
        c = KC.NetworkCollector("rss", f)  # the default isolated parser process
        out = c.fetch({"url": f"http://127.0.0.1:{srv.server_port}/feed"}, NODE, SINCE, NOW, 5)
    finally:
        srv.shutdown()
        srv.server_close()
    assert [e.title for e in out] == ["Loop"] and out[0].synthetic is False


def test_egress_off_keeps_the_disabled_collector(monkeypatch):
    monkeypatch.delenv(eg.ENABLE_ENV, raising=False)
    assert KC.default_egress(None) is None
    for kind in KC.NETWORK_COLLECTORS:
        assert isinstance(KA.collector_for(kind, None, KC.default_egress(None)), KA.DisabledNetworkCollector)
    monkeypatch.setenv(eg.ENABLE_ENV, "1")
    f = KC.default_egress(None)  # enabled, but the shipped allowlist is empty
    with pytest.raises(KA.CollectorError) as e:
        KC.NetworkCollector("rss", eg.EgressFetcher(f.policies, enabled=True)).fetch({"url": f"https://{HOST}/f"}, NODE,
                                                                                     SINCE, NOW, 5)
    assert e.value.code == "NO_POLICY" and e.value.code in KA.NOT_A_FAILURE


# ---- imports ----------------------------------------------------------------------------------------------------------
def docx(paragraphs) -> bytes:
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = "".join(f'<w:p><w:pPr>{f"<w:pStyle w:val={chr(34)}{s}{chr(34)}/>" if s else ""}</w:pPr><w:r><w:t>{t}</w:t></w:r>'
                   "</w:p>" for s, t in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f"<w:document {w}><w:body>{body}</w:body></w:document>")
    return buf.getvalue()


@pytest.mark.parametrize(("name", "data", "titles"), [
    ("notes.md", b"intro\n\n# Feeding\nTwice daily.\n\n## Storing\nIn the fridge.", ["notes", "Feeding", "Storing"]),
    ("notes.txt", b"plain text", ["notes"]),
    ("page.html", b"<html><body><p>Hello</p><script>x</script></body></html>", ["page"]),
    ("rows.csv", b"title,content,date\nA,Body a,2026-12-01\nB,Body b,\n", ["A", "B"]),
    ("export.json", b'{"data":[{"message":"First post. More.","created_time":"2026-12-01T00:00:00+0000"}]}',
     ["First post."]),
    ("doc.docx", docx([("Heading1", "Plan"), ("", "Do it.")]), ["Plan"]),
])
def test_supported_documents(name, data, titles):
    x = KC.extract_document(name, data, max_items=50, isolation="inline")
    assert [e.title for e in x.entries] == titles and x.truncated is False and x.char_count > 0
    assert not any("<" in e.content for e in x.entries)


@pytest.mark.parametrize(("name", "data", "code"), [
    ("a.pdf", b"%PDF-1.7", "UNSUPPORTED_DOCUMENT_TYPE"), ("a", b"x", "UNSUPPORTED_DOCUMENT_TYPE"),
    ("a.txt", b"", "DOCUMENT_EMPTY"), ("a.txt", b"x" * (KC.MAX_IMPORT_BYTES + 1), "DOCUMENT_TOO_LARGE"),
    ("a.docx", b"not a zip", "DOCUMENT_INVALID"), ("a.csv", b"foo,bar\n1,2\n", "RECORDS_NOT_FOUND"),
    ("a.json", b"{", "JSON_INVALID"),
])
def test_unreadable_documents_are_refused_by_name(name, data, code):
    with pytest.raises(KA.CollectorError) as e:
        KC.extract_document(name, data, max_items=5, isolation="inline")
    assert e.value.code == code


def test_a_long_document_is_split_and_reports_truncation():
    x = KC.extract_document("long.txt", ("word " * 200 + "\n\n").encode() * 60, max_items=2, isolation="inline")
    assert len(x.entries) == 2 and x.truncated is True and all(len(e.content) <= KC.MAX_PART for e in x.entries)


def test_backoff_grows_and_is_capped():
    assert KC.backoff(1) == timedelta(minutes=5) and KC.backoff(3) == timedelta(minutes=20)
    assert KC.backoff(99) == timedelta(days=1)

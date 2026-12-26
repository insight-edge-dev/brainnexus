"""Mission 44: the YouTube path over a real socket. The client code that would talk to Google (``transport.exchange``)
talks to a local HTTP server that speaks the documented protocol, so status 308, ranges, multipart captions, cut
connections and redirects are what the code really sees. Nothing leaves this computer; every receipt stays synthetic."""

from __future__ import annotations

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import text

from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.youtube import transport as tr
from brain_nexus.publishing.youtube.config import load_youtube_config
from brain_nexus.publishing.youtube.google_api import GoogleApi, GoogleApiError, classify
from brain_nexus.publishing.youtube.mock_transport import DEFAULT_SCOPES, MockGoogleTransport
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m39_yt_api import (B, CFG, H, THUMB_SHA, VIDEO, VIDEO_SHA, _account, _connect,  # noqa: F401
                                               _content, _submit, env)

SRT = b"1\n00:00:00,000 --> 00:00:02,000\nSynthetic caption\n"
X = "/sandbox/v1/publishing/jobs"


class Wire:
    """Google's host names, served by ``MockGoogleTransport`` behind a local HTTP server."""

    name, synthetic = "mock", True

    def __init__(self, mock: MockGoogleTransport):
        self.mock, self.seen, self.redirect_to, self.cut_answer = mock, [], None, False
        wire = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_a: Any) -> None:
                pass

            def _serve(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                _, host, path = self.path.split("/", 2)
                wire.seen.append((self.command, host, dict(self.headers.items())))
                kind = self.headers.get("Content-Type") or ""
                if wire.redirect_to:
                    self.send_response(302)
                    self.send_header("Location", wire.redirect_to)
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                form = {k: v[-1] for k, v in parse_qs(body.decode()).items()} if "urlencoded" in kind and \
                    host == "oauth2.googleapis.com" else None
                try:
                    r = wire.mock.request(self.command, f"https://{host}/{path}", headers=dict(self.headers.items()),
                                          form=form, body=body,
                                          json_body=json.loads(body) if kind.startswith("application/json") else None)
                except tr.TransportError:  # the simulated loss becomes a real one: the connection just ends
                    self.close_connection = True
                    return self.connection.shutdown(2)
                self.send_response(200 if wire.cut_answer else r.status)  # an error status would be an answer by itself
                for k, v in r.headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(r.body) + (50 if wire.cut_answer else 0)))
                self.end_headers()
                self.wfile.write(r.body)
                if wire.cut_answer:
                    self.close_connection = True

            do_GET = do_POST = do_PUT = _serve

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def request(self, method: str, url: str, **kw: Any) -> tr.TransportResponse:
        u = urlsplit(url)
        assert u.scheme == "https" and u.hostname in tr.ALLOWED_HOSTS
        local = f"http://127.0.0.1:{self.server.server_port}/{u.hostname}{u.path}" + (f"?{u.query}" if u.query else "")
        return tr.exchange(method, local, **{**kw, "timeout_s": 10})


@pytest.fixture()
def wire(env, db, settings):  # noqa: F811
    w = Wire(MockGoogleTransport())
    old, app = env["services"], env["client"].app
    app.state.publishing_services = build_services(db, settings, config=load_youtube_config(CFG.get), transport=w,
                                                   assets=env["assets"])
    yield w
    app.state.publishing_services = old
    w.server.shutdown()
    w.server.server_close()


def _run(env, wire, admin_engine, *, scopes=None, **content):  # noqa: F811
    c, aid = env["client"], _account(admin_engine, f"wire-{uuid.uuid4().hex[:8]}")
    assert _connect(c, wire.mock, aid, scopes=scopes)[1].status_code == 200
    r = _submit(c, aid, content=_content(**content))
    assert r.status_code == 201, r.text
    return r.json()["job_id"], c.post(f"{X}/{r.json()['job_id']}/execute", headers=H).json()


def test_video_thumbnail_and_captions_arrive_complete_over_http(env, wire, admin_engine):  # noqa: F811
    cap = env["assets"].add(SRT)
    _, j = _run(env, wire, admin_engine, scopes=[*DEFAULT_SCOPES, "https://www.googleapis.com/auth/youtube.force-ssl"],
                thumbnail_sha256=THUMB_SHA, thumbnail_mime="image/jpeg", captions_sha256=cap,
                captions_language="en", captions_name="English")
    assert j["state"] == "PUBLISHED", j
    vid = j["platform_ref"]
    v = wire.mock.videos[vid]
    assert v["_sha256"] == VIDEO_SHA and v["status"]["privacyStatus"] == "private"
    assert v["status"]["containsSyntheticMedia"] is True and v["status"]["selfDeclaredMadeForKids"] is False
    assert wire.mock.thumbnails[vid] == 1 and wire.mock.captions[vid][0]["language"] == "en"
    assert (j["receipt"]["thumbnail"], j["receipt"]["captions"], j["receipt"]["synthetic"]) == ("SET", "SET", True)
    puts = [h["Content-Range"] for m, _, h in wire.seen if m == "PUT"]
    assert puts[0].startswith("bytes 0-") and puts[-1].endswith(f"-{len(VIDEO) - 1}/{len(VIDEO)}")


def test_a_cut_connection_continues_and_a_cut_last_answer_never_uploads_twice(env, wire, admin_engine):  # noqa: F811
    wire.mock.fail_chunk_after_store = 1
    _, j = _run(env, wire, admin_engine)
    assert (j["state"], wire.mock.inserted) == ("PUBLISHED", 1)
    wire.mock.fail_final_response, wire.mock.fail_status_queries = 1, 5
    jid, j = _run(env, wire, admin_engine)
    assert j["state"] == "RECONCILE_REQUIRED", j
    wire.mock.fail_status_queries = 0
    j = env["client"].post(f"{X}/{jid}/reconcile", headers=H, json={}).json()
    assert (j["state"], wire.mock.inserted) == ("PUBLISHED", 2)


def test_a_redirect_is_not_followed_and_the_token_stays_here(wire):
    other = Wire(MockGoogleTransport())
    wire.redirect_to = f"http://127.0.0.1:{other.server.server_port}/www.googleapis.com/youtube/v3/channels"
    with pytest.raises(GoogleApiError):
        GoogleApi(wire, "id", "secret").my_channels("token-that-must-not-travel")
    assert len(wire.seen) == 1 and other.seen == []
    other.server.shutdown()
    other.server.server_close()


def test_an_answer_that_breaks_off_is_an_unknown_outcome(wire):
    wire.cut_answer = True
    with pytest.raises(GoogleApiError) as e:
        GoogleApi(wire, "id", "secret").my_channels("t")
    assert e.value.code == "UNKNOWN_OUTCOME"


def test_the_channels_own_daily_limit_waits_instead_of_failing():
    body = {"error": {"code": 400, "errors": [{"reason": "uploadLimitExceeded"}]}}
    assert classify(400, body) == "QUOTA_EXCEEDED"
    assert classify(400, {"error": {"code": 400, "errors": [{"reason": "invalidTitle"}]}}) == "BAD_REQUEST"
    assert classify(400, {"error": "invalid_grant"}) == "INVALID_GRANT" and classify(400, "x") == "BAD_REQUEST"


def test_a_file_with_ai_media_cannot_be_declared_as_free_of_it(env, admin_engine):  # noqa: F811
    aid, sha = _account(admin_engine, f"wire-{uuid.uuid4().hex[:8]}"), uuid.uuid4().hex * 2
    prov = {"source": "provider_generated", "license_status": "PENDING", "synthetic": False, "recorded_by": "x",
            "provider_id": "openai", "request_id": "r-1"}
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, mime_type, byte_size,"
            " source, license_status, synthetic, provenance, rights_status, retention_days, expires_at, registered_by,"
            " registered_human) VALUES (gen_random_uuid(), :t, :b, :s, 'local', :s, 'video/mp4', 10, 'provider_generated',"
            " 'PENDING', false, CAST(:p AS jsonb), 'BLOCKED', 30, now() + interval '30 days', 'x', true)"),
            {"t": T1, "b": B, "s": sha, "p": json.dumps(prov)})
    c = env["client"]
    r = _submit(c, aid, sha=sha, content=_content(contains_synthetic_media=False))
    assert r.status_code == 422 and "SYNTHETIC_MEDIA_NOT_DECLARED" in r.text, r.text
    assert _submit(c, aid, sha=sha).status_code == 201

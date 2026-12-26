"""Mission 39 lane YT: offline unit tests (no database, no network) for the YouTube connector and the engine registry.

Real Google transport refused under test, config readiness by presence only, redirect allowlist, the resumable upload
protocol (chunking, 308/Range, resume after interruption, ambiguous final chunk), documented field names on the wire,
analytics nulls never zero, quota costs, and disabled platforms denied by the adapter registry.
"""

from __future__ import annotations

import hashlib
import os

import pytest

from brain_nexus.publishing.engine.registry import AdapterRegistry
from brain_nexus.publishing.platforms import formats
from brain_nexus.publishing.platforms.descriptors import PlatformDenied
from brain_nexus.publishing.youtube import quota
from brain_nexus.publishing.youtube.adapter import video_body
from brain_nexus.publishing.youtube.analytics import parse_result_table, ANALYTICS_METRICS
from brain_nexus.publishing.youtube.config import CHUNK_QUANTUM, YouTubeConfigError, load_youtube_config
from brain_nexus.publishing.youtube.google_api import GoogleApi, GoogleApiError
from brain_nexus.publishing.youtube.mock_transport import MockGoogleTransport
from brain_nexus.publishing.youtube.transport import RealGoogleTransport, TransportDisabled, real_transport_allowed
from brain_nexus.publishing.youtube.upload import ResumableUploader, UploadInterrupted
from brain_nexus.publishing.platforms.oauth import pkce_pair

U = "https://www.googleapis.com/auth/"


def test_real_transport_is_refused_under_test_even_with_every_flag():
    env = {"BN_PROVIDER_REAL_ENABLED": "1", "BN_ENV": "development"}
    assert real_transport_allowed(False, env)[0] is False
    assert real_transport_allowed(True, {"BN_PROVIDER_REAL_ENABLED": "0"})[0] is False
    assert real_transport_allowed(True, {**env, "PYTEST_CURRENT_TEST": "x"})[0] is False
    assert real_transport_allowed(True, {**env, "BN_ENV": "test"})[0] is False
    t = RealGoogleTransport(True)  # os.environ: BN_ENV=test + pytest -> refused before any socket
    with pytest.raises(TransportDisabled):
        t.request("GET", "https://www.googleapis.com/youtube/v3/channels")
    # even if the switches were on, only allowlisted Google hosts and https are accepted
    t2 = RealGoogleTransport(True, {"BN_PROVIDER_REAL_ENABLED": "1", "BN_ENV": "development"})
    with pytest.raises(TransportDisabled):
        t2.request("GET", "https://evil.example.com/x")
    with pytest.raises(TransportDisabled):
        t2.request("GET", "http://www.googleapis.com/youtube/v3/channels")


def test_config_readiness_reports_presence_only_and_not_ready_when_absent():
    cfg = load_youtube_config({}.get)
    r = cfg.readiness()
    assert r["status"] == "NOT_READY" and r["real_transport_usable"] is False
    codes = {x["code"] for x in r["reasons"]}
    assert {"GOOGLE_CLIENT_ID_ABSENT", "GOOGLE_CLIENT_SECRET_ABSENT", "GOOGLE_REDIRECT_URI_ABSENT",
            "BN_YOUTUBE_TOKEN_KEY_ABSENT", "GOOGLE_PROJECT_ID_ABSENT"} <= codes
    secret = "GOCSPX-" + "s" * 28
    cfg2 = load_youtube_config({"GOOGLE_CLIENT_SECRET": secret, "GOOGLE_CLIENT_ID": "id.apps.googleusercontent.com",
                                "GOOGLE_PROJECT_ID": "brain-nexus-production",
                                "GOOGLE_REDIRECT_URI": "https://app.example.test/cb",
                                "BN_YOUTUBE_TOKEN_KEY": "ab" * 32}.get)
    r2 = cfg2.readiness()
    assert r2["status"] == "READY_FOR_SANDBOX" and r2["credentials"]["GOOGLE_CLIENT_SECRET"] == "present"
    assert secret not in repr(r2) and secret not in repr(cfg2)
    with pytest.raises(YouTubeConfigError) as e:
        load_youtube_config({"BN_YOUTUBE_TOKEN_KEY": "zz"}.get).token_key()
    assert e.value.code == "TOKEN_KEY_INVALID"
    with pytest.raises(YouTubeConfigError):
        load_youtube_config({"BN_YOUTUBE_UPLOAD_CHUNK_BYTES": str(CHUNK_QUANTUM + 1)}.get)


def test_redirect_uri_exact_allowlist():
    cfg = load_youtube_config({"GOOGLE_REDIRECT_URI": "https://app.example.test/cb",
                               "BN_YOUTUBE_REDIRECT_URIS": "http://127.0.0.1:3100/cb"}.get)
    assert cfg.check_redirect("https://app.example.test/cb")
    assert cfg.check_redirect("http://127.0.0.1:3100/cb")
    for bad in ("https://app.example.test/cb/", "https://evil.example/cb", "http://app.example.test/cb",
                "https://user:pw@app.example.test/cb"):
        with pytest.raises(YouTubeConfigError):
            cfg.check_redirect(bad)


def _token(mock: MockGoogleTransport, scopes=None) -> str:
    pk = pkce_pair()
    code = mock.authorize(code_challenge=pk.challenge, scopes=scopes)
    api = GoogleApi(mock, "cid", None)
    ts = api.exchange_code(code=code, verifier=pk.verifier, redirect_uri="https://x.test/cb")
    assert ts.refresh_token and "refresh_token=set" in repr(ts) and ts.access_token not in repr(ts)
    return ts.access_token


def test_mock_oauth_pkce_is_enforced_and_codes_are_single_use():
    mock = MockGoogleTransport()
    pk = pkce_pair()
    code = mock.authorize(code_challenge=pk.challenge)
    api = GoogleApi(mock, "cid", None)
    with pytest.raises(GoogleApiError) as e:
        api.exchange_code(code=code, verifier=pkce_pair().verifier, redirect_uri="https://x.test/cb")
    assert e.value.code == "INVALID_GRANT"
    with pytest.raises(GoogleApiError):  # the code was consumed by the failed attempt too
        api.exchange_code(code=code, verifier=pk.verifier, redirect_uri="https://x.test/cb")
    with pytest.raises(GoogleApiError) as e2:
        GoogleApi(mock, None, None).refresh("x")
    assert e2.value.code == "CLIENT_NOT_CONFIGURED"


def test_resumable_upload_chunks_resume_and_ambiguous_final_chunk():
    mock = MockGoogleTransport()
    tok = _token(mock)
    data = os.urandom(CHUNK_QUANTUM * 2 + 1234)
    up = ResumableUploader(GoogleApi(mock, "cid", None), CHUNK_QUANTUM)
    meta = video_body(formats.YouTubeMetadata(format="long_video", title="t", self_declared_made_for_kids=False,
                                              contains_synthetic_media=True, duration_seconds=600))
    uri = up.init_session(tok, meta, len(data), "video/mp4")
    mock.fail_chunk_after_store = 1
    with pytest.raises(UploadInterrupted) as ui:
        up.send(uri, tok, data, 0)
    assert ui.value.final is False
    st = up.query(uri, tok, len(data))  # documented status query: bytes */TOTAL
    assert st.status == "INCOMPLETE" and st.next_offset == CHUNK_QUANTUM
    mock.fail_final_response = 1
    with pytest.raises(UploadInterrupted) as ui2:
        up.send(uri, tok, data, st.next_offset)
    assert ui2.value.final is True  # the only ambiguous moment
    done = up.query(uri, tok, len(data))
    assert done.status == "COMPLETE" and done.video["id"]
    assert mock.inserted == 1 and mock.videos[done.video["id"]]["_sha256"] == hashlib.sha256(data).hexdigest()
    put_ranges = [c for c in mock.calls if c[0] == "PUT"]
    assert len(put_ranges) >= 4
    mock.expire_sessions = True
    assert up.query(uri, tok, len(data)).status == "EXPIRED"


def test_video_body_uses_only_documented_field_names():
    m = formats.YouTubeMetadata(format="short_video", title="Hi", description="d", tags=["a"], category_id="22",
                                privacy_status="private", self_declared_made_for_kids=False,
                                contains_synthetic_media=True, duration_seconds=30,
                                publish_at="2030-01-01T10:00:00Z")
    b = video_body(m)
    assert set(b["snippet"]) == {"title", "description", "tags", "categoryId"}
    assert set(b["status"]) == {"privacyStatus", "publishAt", "selfDeclaredMadeForKids", "containsSyntheticMedia"}
    assert b["status"]["publishAt"] == "2030-01-01T10:00:00.000Z"


def test_format_check_warns_when_the_synthetic_disclosure_is_undecided():
    m = formats.YouTubeMetadata(format="short_video", title="Hi", self_declared_made_for_kids=False,
                                duration_seconds=30)
    r = formats.validate_youtube(m)
    assert r.verdict == "VALID" and any(i.code == "SYNTHETIC_MEDIA_UNDECLARED" and i.severity == "warning"
                                        for i in r.issues)


def test_analytics_missing_metrics_are_null_never_zero():
    body = {"columnHeaders": [{"name": "views"}, {"name": "likes"}], "rows": [[12, None]]}
    metrics, avail = parse_result_table(body, ANALYTICS_METRICS)
    assert metrics["views"] == 12.0 and metrics["likes"] is None and avail["likes"] == "NOT_REPORTED"
    assert metrics["shares"] is None and avail["shares"] == "NOT_REPORTED"
    assert metrics["thumbnail_impressions"] is None and avail["thumbnail_impressions"] == "REPORTING_API_ONLY"
    empty, avail2 = parse_result_table({"columnHeaders": [], "rows": []}, ANALYTICS_METRICS)
    assert all(v is None for v in empty.values()) and 0 not in empty.values()


def test_quota_costs_match_the_documented_values():
    assert quota.COST == {"videos.insert": 1, "videos.list": 1, "channels.list": 1, "videos.update": 50,
                          "thumbnails.set": 50, "captions.insert": 400}
    assert quota.SOURCE_URL.startswith("https://developers.google.com/youtube/v3/")


@pytest.mark.parametrize("platform,code", [("instagram", "PLATFORM_DISABLED"), ("facebook", "PLATFORM_DISABLED"),
                                           ("x", "PLATFORM_DISABLED"), ("telegram", "PLATFORM_DISABLED"),
                                           ("google_seo", "PLATFORM_DISABLED"), ("website", "WEBSITE_SCOPE_PENDING"),
                                           ("myspace", "UNKNOWN_PLATFORM")])
def test_registry_denies_disabled_platforms_even_with_an_adapter(platform, code):
    reg = AdapterRegistry()
    with pytest.raises(PlatformDenied) as e:
        reg.register(platform, lambda: object())  # type: ignore[arg-type,return-value]
    assert e.value.code == code
    with pytest.raises(PlatformDenied) as e2:
        reg.resolve(platform)
    assert e2.value.code == code


def test_registry_enabled_platform_without_adapter_is_refused():
    with pytest.raises(PlatformDenied) as e:
        AdapterRegistry().resolve("whatsapp")
    assert e.value.code == "NO_ADAPTER"

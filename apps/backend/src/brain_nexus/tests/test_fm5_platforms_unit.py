"""Final mission fm-5-connectors (DB-free): connector descriptors and the deny point, format validation against the
cited official limits, credential-reference rules, OAuth/PKCE preparation (exchange disabled), quota budgeting,
retry/reconcile policy, prepared requests (never sent) and the recorded-import analytics source."""

from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.analytics.platform_imports import RecordedImportAnalytics
from brain_nexus.config.settings import PlatformPolicy
from brain_nexus.publishing.platforms import adapters, credentials as cred, formats, limits, oauth
from brain_nexus.publishing.platforms.descriptors import DESCRIPTORS, ENABLED, PlatformDenied, require_enabled
from brain_nexus.tests.wire_rules import wire_errors

SHA = "a" * 64
DISABLED = ("instagram", "x", "google_seo")
YT = "https://www.googleapis.com/auth/"


def _yt(**kw):
    base = {"format": "short_video", "title": "Weekly market basics", "description": "Educational only.",
            "tags": ["markets", "basics"], "privacy_status": "private", "self_declared_made_for_kids": False,
            "duration_seconds": 45, "mime_type": "video/mp4"}
    return formats.YouTubeMetadata.model_validate({**base, **kw})


# ---- descriptors / deny point ---------------------------------------------------------------------------------
def test_descriptors_cover_every_known_platform_and_only_planning_scope_is_enabled():
    assert set(DESCRIPTORS) == set(PlatformPolicy().known)
    assert ENABLED == PlatformPolicy().in_planning_scope == {"whatsapp", "youtube", "telegram", "facebook"}  # the last two since Mission 48, closed as shipped
    assert DESCRIPTORS["whatsapp"].planning_channel_count == 7 and DESCRIPTORS["youtube"].planning_channel_count == 3
    assert all(d.live_enabled is False for d in DESCRIPTORS.values())
    assert DESCRIPTORS["website"].state == "PENDING_SCOPE" and {p for p in ENABLED if DESCRIPTORS[p].publishing_method == "API_PREPARED_DISABLED"} >= {"telegram", "facebook"}
    assert DESCRIPTORS["whatsapp"].publishing_method == "MANUAL_ADMIN"  # no official Channels API assumed
    assert wire_errors([d.model_dump() for d in DESCRIPTORS.values()]) == []


@pytest.mark.parametrize("platform", DISABLED)
def test_disabled_platforms_deny_at_every_pure_entry_point(platform):
    with pytest.raises(PlatformDenied) as e:
        require_enabled(platform)
    assert e.value.code == "PLATFORM_DISABLED"
    with pytest.raises(PlatformDenied):
        adapters.adapter_for(platform)


@pytest.mark.parametrize("platform", ["telegram", "facebook"])
def test_the_two_new_platforms_send_nothing_from_the_planning_side(platform):
    require_enabled(platform)  # what is closed as shipped stands in the database: ``test_fm5_platforms_api``, ``test_m48_channel_api``
    with pytest.raises(adapters.AdapterRefused) as e:
        adapters.adapter_for(platform).send({})
    assert e.value.code == "LIVE_PUBLISHING_OFF"


def test_website_and_unknown_platforms_deny():
    with pytest.raises(PlatformDenied) as e:
        require_enabled("website")
    assert e.value.code == "WEBSITE_SCOPE_PENDING"
    with pytest.raises(PlatformDenied) as e:
        require_enabled("tiktok")
    assert e.value.code == "UNKNOWN_PLATFORM"


# ---- formats --------------------------------------------------------------------------------------------------
def test_every_verified_limit_cites_an_official_url_and_pending_limits_have_no_value():
    for lim in formats.LIMITS:
        read = "2026-12-31" if lim.platform in ("telegram", "facebook") else "2026-12-28" if lim.platform == "youtube" and lim.field in ("poll_options", "poll_option") \
            else "2026-12-21"
        assert lim.source_url.startswith("https://") and lim.accessed == read, (lim.platform, lim.field)  # the day the source was read
        assert (lim.value is None) == (lim.status == "PENDING")
    assert {(x.platform, x.field) for x in formats.LIMITS if x.status == "PENDING"} == {
        ("whatsapp", "text"), ("whatsapp", "poll_options"),
        ("facebook", "text"), ("facebook", "album")}  # Mission 48: the official pages name none


def test_youtube_valid_metadata():
    assert formats.validate_youtube(_yt()).verdict == "VALID"


@pytest.mark.parametrize("kw,code", [
    ({"title": "x" * 101}, "TOO_LONG"), ({"title": " "}, "REQUIRED"), ({"description": "d" * 5001}, "TOO_LONG"),
    ({"title": "a <b>"}, "FORBIDDEN_CHARACTER"), ({"tags": ["t" * 60] * 9}, "TOO_LONG"),
    ({"duration_seconds": 181}, "TOO_LONG"), ({"duration_seconds": None}, "DURATION_UNKNOWN"),
    ({"self_declared_made_for_kids": None}, "AUDIENCE_UNDECLARED"), ({"mime_type": "image/png"}, "MIME_NOT_ACCEPTED"),
    ({"privacy_status": "public", "publish_at": datetime.now(timezone.utc) + timedelta(days=1)},
     "PUBLISH_AT_NEEDS_PRIVATE"),
    ({"publish_at": datetime.now(timezone.utc) - timedelta(minutes=1)}, "PUBLISH_AT_IN_PAST"),
    ({"file_size_bytes": 256 * 1024 ** 3 + 1}, "TOO_LARGE"),
])
def test_youtube_limits_refuse(kw, code):
    res = formats.validate_youtube(_yt(**kw))
    assert res.verdict == "INVALID" and code in {i.code for i in res.issues if i.severity == "error"}


def test_youtube_tag_length_counts_separators_and_quotes():
    assert formats._tags_len(["a b", "c"]) == 3 + 2 + 1 + 1
    long_video = formats.validate_youtube(_yt(format="long_video", duration_seconds=3600))
    assert long_video.verdict == "VALID"  # the 180 s rule applies to Shorts only
    dup = formats.validate_youtube(_yt(tags=["a", "A"]))
    assert dup.verdict == "VALID" and any(i.code == "TAG_DUPLICATE" for i in dup.issues)


def test_whatsapp_validation_marks_unverified_limits_pending_never_invents_a_number():
    ok = formats.validate_whatsapp(formats.WhatsAppUpdate(text="Daily digest: three verified updates."))
    assert ok.verdict == "VALID_WITH_PENDING_LIMITS"
    assert [i.code for i in ok.issues] == ["LIMIT_PENDING"]
    poll = formats.validate_whatsapp(formats.WhatsAppUpdate(media_type="poll", poll_question="Which topic next?",
                                                            poll_options=["Risk", "Basics"]))
    assert poll.verdict == "VALID_WITH_PENDING_LIMITS"
    for bad, code in (({"text": ""}, "REQUIRED"), ({"media_type": "image", "text": "x"}, "MEDIA_HASH_REQUIRED"),
                      ({"media_type": "poll", "poll_question": "Q", "poll_options": ["a"]}, "POLL_OPTIONS"),
                      ({"media_type": "poll", "poll_question": "Q", "poll_options": ["a", "A"]},
                       "POLL_DUPLICATE_OPTION"),
                      ({"text": "x", "poll_options": ["a", "b"]}, "POLL_FIELDS_WITHOUT_POLL")):
        r = formats.validate_whatsapp(formats.WhatsAppUpdate.model_validate(bad))
        assert r.verdict == "INVALID" and code in {i.code for i in r.issues}


# ---- credential references ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("value", ["ya29.a0AfH6SMBxxxxxxxx", "sk-" + "proj-" + "x" * 24, "GOCSPX-abcdef",
                                   "EAAG" + "x" * 30, "-----BEGIN " + "PRIVATE KEY-----", "Z" * 48,
                                   "vault://bn/yt/ya29.token"])
def test_credential_values_are_refused_and_never_echoed(value):
    with pytest.raises(cred.CredentialRefError) as e:
        cred.validate_ref(value)
    assert e.value.code == "SECRET_VALUE_REFUSED" and value not in e.value.message


def test_credential_reference_rules_and_fail_closed_resolution():
    assert cred.validate_ref("vault://bn/tenant-a/youtube/oauth-client-id") == "vault://bn/tenant-a/youtube/oauth-client-id"
    with pytest.raises(cred.CredentialRefError) as e:
        cred.validate_ref("bn/youtube/client")
    assert e.value.code == "INVALID_CREDENTIAL_REF"
    with pytest.raises(cred.CredentialRefError) as e:
        cred.validate_refs("whatsapp", {"refresh_token": "vault://bn/wa/token"})
    assert e.value.code == "UNKNOWN_CREDENTIAL_KIND"
    refs = {"oauth_client_id": "vault://bn/yt/client-id"}
    st = cred.ref_status("youtube", refs, cred.NoVaultResolver())
    assert [s["status"] for s in st] == ["UNRESOLVED", "NOT_CONFIGURED", "NOT_CONFIGURED"]
    with pytest.raises(cred.CredentialRefError) as e:
        cred.require_credentials("youtube", refs, cred.NoVaultResolver())
    assert e.value.code == "CREDENTIAL_MISSING"


# ---- OAuth -----------------------------------------------------------------------------------------------------
def test_scope_validation_is_least_privilege():
    assert oauth.validate_scopes([YT + "youtube.upload", YT + "youtube.readonly"]) == sorted(
        [YT + "youtube.upload", YT + "youtube.readonly"])
    for bad, code in (([], "SCOPES_REQUIRED"), ([YT + "youtube"], "SCOPE_NOT_LEAST_PRIVILEGE"),
                      ([YT + "yt-analytics-monetary.readonly"], "SCOPE_NOT_LEAST_PRIVILEGE"),
                      (["https://www.googleapis.com/auth/drive"], "SCOPE_UNKNOWN"),
                      ([YT + "youtube.upload", YT + "youtube.upload"], "SCOPES_DUPLICATE")):
        with pytest.raises(oauth.OAuthError) as e:
            oauth.validate_scopes(bad)
        assert e.value.code == code


def test_redirect_uri_rules():
    assert oauth.validate_redirect_uri("https://console.example.test/oauth/callback")
    assert oauth.validate_redirect_uri("http://127.0.0.1:8765/cb")
    for bad in ("http://example.test/cb", "http://127.0.0.1/cb", "https://u:p@example.test/cb",
                "https://example.test/cb#x", "myapp://cb"):
        with pytest.raises(oauth.OAuthError):
            oauth.validate_redirect_uri(bad)


def test_pkce_s256_matches_rfc7636_and_state_is_hashed():
    pk = oauth.pkce_pair()
    assert 43 <= len(pk.verifier) <= 128 and pk.method == "S256"
    expect = base64.urlsafe_b64encode(hashlib.sha256(pk.verifier.encode()).digest()).rstrip(b"=").decode()
    assert pk.challenge == expect and len(pk.challenge) == 43
    s = oauth.new_state()
    assert oauth.state_hash(s) != s and len(oauth.state_hash(s)) == 64
    url = oauth.authorization_url_template(redirect_uri="http://127.0.0.1:8765/cb", scopes=[YT + "youtube.upload"],
                                           state=s, challenge=pk.challenge)
    assert url.startswith(oauth.AUTH_ENDPOINT + "?client_id={client_id}&") and "code_challenge_method=S256" in url
    assert pk.verifier not in url


def test_pkce_verifier_length_bounds():
    with pytest.raises(oauth.OAuthError):
        oauth.challenge_for("short")


def test_token_exchange_is_disabled_and_fails_closed():
    ex = oauth.DisabledTokenExchange()
    assert ex.enabled is False
    with pytest.raises(oauth.OAuthError) as e:
        ex.exchange(code="c", verifier="v" * 43, redirect_uri="http://127.0.0.1:1/cb")
    assert e.value.code == "OAUTH_EXCHANGE_DISABLED" and e.value.status == 409


# ---- quota / retry ----------------------------------------------------------------------------------------------
def test_youtube_quota_uses_documented_defaults_and_pacific_day():
    at = datetime(2026, 12, 22, 7, 30, tzinfo=timezone.utc)  # 23:30 PT on Dec 21
    assert limits.quota_day(at) == "2026-12-21"
    ok = limits.youtube_quota_check([("videos.insert", at)] * 100 + [("videos.update", at)] * 200)
    assert ok["ok"] and ok["days"] == [{"day": "2026-12-21", "units": 10000, "uploads": 100, "fits": True}]
    over = limits.youtube_quota_check([("videos.insert", at)] * 101)
    assert not over["ok"] and over["code"] == "QUOTA_EXCEEDED"
    assert limits.youtube_quota_check([("search.list", at)])["code"] == "UNKNOWN_METHOD"


def test_retry_policy_backs_off_reconciles_unknown_and_stops_terminal():
    pol = limits.RetryPolicy()
    a = pol.decide("RATE_LIMITED", 1, seed="w")
    assert a["action"] == "RETRY" and 30 <= a["delay_seconds"] <= 36 and a == pol.decide("RATE_LIMITED", 1, seed="w")
    assert pol.decide("RATE_LIMITED", 2, seed="w")["delay_seconds"] >= 60
    assert pol.decide("RATE_LIMITED", 3)["action"] == "STOP"
    assert pol.decide("UNKNOWN_OUTCOME", 1)["action"] == "RECONCILE"
    assert pol.decide("PERMISSION_DENIED", 1)["action"] == "STOP"
    assert [limits.classify_http(s) for s in (429, 503, 403, 404, 400, 302)] == [
        "RATE_LIMITED", "TEMPORARY_UNAVAILABLE", "PERMISSION_DENIED", "CHANNEL_NOT_FOUND", "FORMAT_REJECTED",
        "UNKNOWN_OUTCOME"]


# ---- prepared requests / adapters ---------------------------------------------------------------------------------
def test_prepared_youtube_request_is_never_sent_and_wire_safe():
    at = datetime.now(timezone.utc) + timedelta(days=2)
    pr = adapters.prepare_youtube(_yt(publish_at=at), asset_sha256=SHA, channel_id="b-youtube-1")
    assert pr["sent"] is False and pr["send_state"] == "NOT_SENT_LIVE_OFF" and pr["method"] == "videos.insert"
    assert pr["body"]["status"] == {"privacy_status": "private", "publish_at": pr["body"]["status"]["publish_at"],
                                    "self_declared_made_for_kids": False}
    assert wire_errors(pr) == []
    with pytest.raises(adapters.AdapterRefused) as e:
        adapters.adapter_for("youtube").send(pr)
    assert e.value.code == "LIVE_PUBLISHING_OFF"


def test_whatsapp_has_no_api_adapter_only_a_manual_work_order():
    u = formats.WhatsAppUpdate(media_type="poll", poll_question="Next topic?", poll_options=["Risk", "Basics"])
    wo = adapters.prepare_whatsapp_manual(u, asset_sha256=SHA, channel_id="b-whatsapp-1", channel_label="WA 1")
    assert wo["method"] == "manual_admin_work_order" and wo["sent"] is False
    assert any("poll" in s for s in wo["checklist"]) and any("do not post now" in s for s in wo["checklist"])
    with pytest.raises(adapters.AdapterRefused) as e:
        adapters.adapter_for("whatsapp").send(wo)
    assert e.value.code == "NO_OFFICIAL_CHANNELS_API"


def test_mock_adapter_receipts_are_synthetic():
    m = adapters.MockPlatformAdapter()
    assert m.send({"x": 1})["synthetic"] is True and len(m.sent) == 1


# ---- recorded-import analytics source -------------------------------------------------------------------------------
class _FakeStore:
    def __init__(self, rows):
        self.rows = rows

    def imports(self, tenant, brand, *, kind=None, limit=100, channel_id=None):
        return [r for r in self.rows if r["kind"] == kind]


def test_recorded_import_source_reports_none_without_data_and_synthetic_with_it():
    src = RecordedImportAnalytics(_FakeStore([]), "t")
    s = src.snapshot("t", "b", "youtube")
    assert s.coverage == "NONE" and s.metrics == () and s.synthetic is False
    m = {"metric": "views", "value": 10.0, "segment": None, "definition": "synthetic", "synthetic": True}
    rows = [{"kind": "analytics", "platform": "youtube", "channel_id": "b-youtube-1", "rows": [m]},
            {"kind": "analytics", "platform": "youtube", "channel_id": "b-youtube-1", "rows": [m, m]},  # older
            {"kind": "analytics", "platform": "whatsapp", "channel_id": "b-whatsapp-1", "rows": [m]}]
    s = RecordedImportAnalytics(_FakeStore(rows), "t").snapshot("t", "b", "youtube")
    assert s.coverage == "SYNTHETIC" and s.synthetic and len(s.metrics) == 1 and s.metrics[0].segment == "b-youtube-1"
    with pytest.raises(ValueError):
        src.snapshot("other", "b", "youtube")

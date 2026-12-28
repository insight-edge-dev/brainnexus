"""Mission 41 lane B: the Cloudinary media store against a signature-verifying fake (no database, no network).

Every request goes to ``tests/cloudinary_fake.py`` (``httpx.MockTransport``), which checks the documented signature,
timestamp and download-URL expiry like the real service would. Credentials are test placeholders.
"""

from __future__ import annotations

import json
import logging
import pickle
import struct
import zlib
from pathlib import Path

import httpx
import pytest

from brain_nexus.media import cloudinary_store as cs
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import AssetCorrupted, AssetNotFound, StoreScopeError
from brain_nexus.tests.cloudinary_fake import CLOUD, ENV, KEY, SECRET, FakeCloudinary

T, T2, B, B2 = "tenant-a", "tenant-b", "brand-a1", "brand-a2"
SYN = Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True)


def png(tag: str = "a", w: int = 2, h: int = 2) -> bytes:
    def chunk(typ: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + typ + data + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes([len(tag) % 256, 7, 9]) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"tEXt", b"bn\x00" + tag.encode()) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def mp4(n: int, tag: bytes = b"v") -> bytes:
    head = struct.pack(">I", 24) + b"ftypmp42" + b"\x00" * 4 + b"mp42isom"
    return head + (tag * (n - len(head)))[: n - len(head)]


class Clock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


class TestGovernor:
    """Governor double: what the database side (activation records) would answer, and where usage would go."""

    __test__ = False
    source = "TEST"

    def __init__(self, settings: cs.StoreSettings, *, read=(T, T2), write=(T, T2), config_sha: str | None = None):
        self.settings, self.read, self.write = settings, set(read), set(write)
        self.config_sha = config_sha or settings.config_sha256()
        self.lines: list[cs.UsageLine] = []
        self.requires: list[tuple[str, str]] = []
        self.n = 0

    def authorization(self) -> cs.CloudinaryAuthorization:
        return cs.CloudinaryAuthorization("TEST", self.config_sha, frozenset(self.read), frozenset(self.write))

    def require(self, tenant_id: str, op: str) -> None:
        self.requires.append((tenant_id, op))
        if op == "purge" or tenant_id not in (self.write if op == "write" else self.read):
            raise cs.CloudinaryNotAuthorized(["HUMAN_GO_MISSING" if op == "write" else "OWNER_VERIFICATION_PENDING"])

    def begin_upload(self, tenant_id, brand_id, sha256, nbytes, synthetic) -> str:
        self.require(tenant_id, "write")
        self.n += 1
        key = f"cld:up:test-{self.n}"
        self.lines.append(cs.UsageLine(tenant_id, brand_id, key, "RESERVED", "upload", input_units=nbytes,
                                       asset_sha256=sha256, synthetic=synthetic))
        return key

    def record(self, line: cs.UsageLine) -> None:
        self.lines.append(line)

    def kinds(self, meter: str = "upload") -> list[str]:
        return [x.kind for x in self.lines if x.meter == meter]


def settings(**kw) -> cs.StoreSettings:
    base = {"environment": "test", "allowed_tenants": [T, T2], "cost_basis": "OWNER_ATTESTED_FREE_PLAN",
            "backoff_base_s": 0.5, "backoff_max_s": 4.0}
    return cs.StoreSettings.model_validate({**base, **kw})


def make(tmp_path: Path, fake: FakeCloudinary | None = None, *, clock: Clock | None = None, gov=None, sleeps=None,
         owner_check=None, **kw):
    clock = clock or Clock()
    fake = fake or FakeCloudinary(now=clock)
    s = settings(**kw)
    gov = gov or TestGovernor(s)
    st = cs.CloudinaryAssetStore(cs.CloudinaryCredentials.from_env(ENV), s, gov, index_root=tmp_path / "idx",
                                 transport=fake.transport(), clock=clock,
                                 sleep=(sleeps.append if sleeps is not None else (lambda _s: None)),
                                 owner_check=owner_check)
    return st, fake, gov, clock


# ---- signatures (documented test vectors) ----------------------------------------------------------------------------
def test_signature_matches_the_documented_examples():
    # authentication_signatures: secret "abcd"; the documented strings and their SHA-1 signatures
    assert cs.api_signature({"timestamp": "1315060510"}, "abcd") == "a21ad0f63beb4de2e5575204b79ab90bffb02c10"
    p = {"eager": "w_400,h_300,c_pad|w_260,h_200,c_crop", "public_id": "sample_image", "timestamp": "1315060510"}
    assert cs.api_signature(p, "abcd") == "bfd09f95f331f558cbd1320e67aa8d488770583e"
    # file, cloud_name, resource_type and api_key are never signed; empty values are neither sent nor signed
    extra = {**p, "file": "x", "cloud_name": "c", "resource_type": "image", "api_key": "k", "format": ""}
    assert cs.api_signature(extra, "abcd") == "bfd09f95f331f558cbd1320e67aa8d488770583e"
    assert len(cs.api_signature(p, "abcd", "sha256")) == 64
    with pytest.raises(ValueError):
        cs.api_signature(p, "abcd", "md5")
    assert cs.context_value({"b": "x|y", "a": "k=v"}) == "a=k\\=v|b=x\\|y"


# ---- uploads ---------------------------------------------------------------------------------------------------------
def test_signed_upload_is_private_content_addressed_never_overwrites_and_records_usage(tmp_path):
    st, fake, gov, _ = make(tmp_path)
    data = png("one")
    rec = st.put(T, B, data, SYN, label="hero")
    assert not rec.duplicate and rec.info.kind == "image"
    pid = f"bn/test/{T}/{B}/{rec.sha256}"
    (rt, dtype, got_pid), = fake.resources
    assert (rt, dtype, got_pid) == ("image", "authenticated", pid)  # authenticated by default
    signed = fake.seen_signed[-1]
    assert signed["overwrite"] == "false" and signed["public_id"] == pid and signed["type"] == "authenticated"
    assert set(signed) == {"public_id", "type", "overwrite", "timestamp", "context", "signature", "api_key"}
    assert "bn_sha256=" + rec.sha256 in signed["context"] and "tenant" not in signed["context"]
    obj = st.provider_object(T, B, rec.sha256)
    assert obj["version"] > 0 and obj["etag_verified"] and obj["bytes"] == len(data) and obj["synthetic"] is True
    assert st.storage_key(T, B, rec.sha256) == f"image/authenticated/{pid}"
    assert st.to_ref(rec).storage_ref == f"mock://cloudinary/{T}/{B}/{rec.sha256}"  # fake provider = synthetic
    assert gov.kinds() == ["RESERVED", "SETTLED"] and gov.lines[-1].output_units == len(data)
    assert st.head(T, B, rec.sha256).label == "hero" and [a.sha256 for a in st.list(T, B)] == [rec.sha256]
    assert st.get(T, B, rec.sha256) == data and fake.calls.count(("GET", "image/download")) == 0  # read cache
    n = len(fake.calls)
    again = st.put(T, B, data, SYN)  # idempotent by content hash: no request at all
    assert again.duplicate and len(fake.calls) == n and gov.kinds() == ["RESERVED", "SETTLED"]


def test_existing_public_id_is_verified_by_etag_and_a_different_object_is_a_conflict(tmp_path):
    st, fake, gov, _ = make(tmp_path)
    data = png("exists")
    sha = __import__("hashlib").sha256(data).hexdigest()
    pid = st.public_id(T, B, sha)
    fake.put_resource("image", "authenticated", pid, data)  # e.g. the index was lost: Cloudinary already holds it
    rec = st.put(T, B, data, SYN)
    assert st.provider_object(T, B, rec.sha256)["etag_verified"] and fake.uploads_committed == 0
    assert ("GET", f"resources/image/authenticated/{pid}") in fake.calls  # verified by lookup, not trusted

    other = png("tampered")
    sha2 = __import__("hashlib").sha256(other).hexdigest()
    fake.put_resource("image", "authenticated", st.public_id(T, B, sha2), b"\x89PNG not the same bytes")
    with pytest.raises(cs.CloudinaryError) as e:
        st.put(T, B, other, SYN)
    assert e.value.code == "CLOUDINARY_OBJECT_CONFLICT" and e.value.status == 409
    with pytest.raises(AssetNotFound):
        st.head(T, B, sha2)  # nothing indexed; the remote object was never overwritten
    assert fake.resources[("image", "authenticated", st.public_id(T, B, sha2))]["data"] == b"\x89PNG not the same bytes"


def test_timeout_after_commit_is_reconciled_by_lookup_and_never_uploaded_twice(tmp_path):
    st, fake, gov, _ = make(tmp_path)
    fake.faults = ["timeout_after_commit"]
    rec = st.put(T, B, png("uncertain"), SYN)
    assert fake.uploads_committed == 1 and fake.calls.count(("POST", "image/upload")) == 1
    assert gov.kinds() == ["RESERVED", "UNCERTAIN", "RECONCILED"]
    up = json.loads((tmp_path / "idx" / T / B / "uploads" / f"{rec.sha256}.json").read_text())
    assert up["state"] == "COMMITTED" and up["reconciled"] is True


def test_timeout_before_commit_retries_only_after_the_lookup_proves_nothing_was_stored(tmp_path):
    sleeps: list[float] = []
    st, fake, gov, _ = make(tmp_path, sleeps=sleeps)
    fake.faults = ["timeout_before_commit"]
    st.put(T, B, png("retry"), SYN)
    assert fake.calls.count(("POST", "image/upload")) == 2 and fake.uploads_committed == 1
    assert [c for c in fake.calls if c[0] == "GET"][0][1].startswith("resources/image/authenticated/")
    assert gov.kinds() == ["RESERVED", "UNCERTAIN", "SETTLED"] and len(sleeps) == 1


def test_uncertain_outcome_with_failed_lookup_is_reconciled_on_the_next_attempt(tmp_path):
    st, fake, gov, _ = make(tmp_path, max_attempts=1)
    fake.faults = ["timeout_after_commit", "admin_timeout"]
    data = png("later")
    with pytest.raises(cs.CloudinaryError) as e:
        st.put(T, B, data, SYN)
    assert e.value.code == "CLOUDINARY_UPLOAD_UNCERTAIN" and e.value.retryable
    rec = st.put(T, B, data, SYN)  # reconciles first: the earlier attempt had committed
    assert fake.uploads_committed == 1 and fake.calls.count(("POST", "image/upload")) == 1
    assert gov.kinds() == ["RESERVED", "UNCERTAIN", "RECONCILED"] and st.head(T, B, rec.sha256)


@pytest.mark.parametrize("code", ["420", "429"])
def test_rate_limits_back_off_with_retry_after_then_succeed(tmp_path, code):
    sleeps: list[float] = []
    st, fake, gov, _ = make(tmp_path, sleeps=sleeps)
    fake.faults = [code, code]
    st.put(T, B, png("rl" + code), SYN)
    assert fake.calls.count(("POST", "image/upload")) == 3 and len(sleeps) == 2 and all(s >= 2.0 for s in sleeps)
    assert gov.kinds() == ["RESERVED", "SETTLED"]


def test_exhausted_rate_limit_releases_the_reservation(tmp_path):
    st, fake, gov, _ = make(tmp_path, max_attempts=2)
    fake.faults = ["420", "420"]
    with pytest.raises(cs.CloudinaryError) as e:
        st.put(T, B, png("rl-x"), SYN)
    assert e.value.code == "CLOUDINARY_RATE_LIMITED" and e.value.retryable
    assert gov.kinds() == ["RESERVED", "RELEASED"] and not fake.resources


def test_large_video_uses_a_signed_chunked_upload(tmp_path):
    st, fake, gov, _ = make(tmp_path, chunk_size_bytes=6_000_000, chunked_threshold_bytes=6_000_000)
    data = mp4(13_000_000)
    rec = st.put(T, B, data, SYN)
    (uid, seq), = fake.chunks.items()
    assert seq == [(0, 5_999_999, 13_000_000), (6_000_000, 11_999_999, 13_000_000),
                   (12_000_000, 12_999_999, 13_000_000)]
    assert ("video", "authenticated", st.public_id(T, B, rec.sha256)) in fake.resources
    assert fake.resources[("video", "authenticated", st.public_id(T, B, rec.sha256))]["data"] == data
    assert len(fake.seen_signed) == 3 and st.provider_object(T, B, rec.sha256)["resource_type"] == "video"


def test_plan_size_limits_refuse_before_any_request(tmp_path):
    st, fake, gov, _ = make(tmp_path, max_bytes={"image": 50, "video": 1000, "raw": 50})
    with pytest.raises(cs.CloudinaryError) as e:
        st.put(T, B, png("big", 40, 40), SYN)
    assert e.value.code == "ASSET_TOO_LARGE_FOR_PLAN" and fake.calls == [] and gov.lines == []


# ---- authorization -----------------------------------------------------------------------------------------------------
def test_construction_refuses_without_a_valid_activation_and_never_falls_back(tmp_path):
    fake = FakeCloudinary(now=Clock())
    creds = cs.CloudinaryCredentials.from_env(ENV)

    def build(s, gov):
        return cs.CloudinaryAssetStore(creds, s, gov, index_root=tmp_path, transport=fake.transport())

    s = settings()
    for gov, code in ((None, "ACTIVATION_RECORD_MISSING"),
                      (TestGovernor(s, read=()), "NO_AUTHORIZED_TENANT"),
                      (TestGovernor(s, config_sha="0" * 64), "OWNER_VERIFICATION_STALE")):
        with pytest.raises(cs.CloudinaryNotAuthorized) as e:
            build(s, gov)
        assert e.value.code == "CLOUDINARY_NOT_AUTHORIZED" and code in e.value.codes
    pending = cs.StoreSettings(environment="test", allowed_tenants=(T,))  # cost basis PENDING_OWNER by default
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        build(pending, TestGovernor(pending))
    assert e.value.codes == ("COST_BASIS_PENDING_OWNER",)
    priv = settings(delivery_type="private")
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        build(priv, TestGovernor(priv))
    assert e.value.codes == ("PRIVATE_DERIVED_VERSIONS_PUBLIC",)  # docs: derived versions would be public
    with pytest.raises(cs.CloudinaryNotConfigured) as e:
        cs.CloudinaryCredentials.from_env({"CLOUDINARY_CLOUD_NAME": CLOUD})
    assert "CLOUDINARY_API_KEY" in str(e.value) and CLOUD not in str(e.value)
    # the factory never constructs another store instead
    from brain_nexus.media import s3_store

    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps(cs.template_config([T], environment="test")), encoding="utf-8")
    env = {"BN_MEDIA_STORE_BACKEND": "cloudinary", "BN_MEDIA_CLOUDINARY_CONFIG": str(cfg),
           "BN_MEDIA_STORE_DIR": str(tmp_path / "media"), **ENV}
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:  # no grant (database-less) and cost basis pending
        s3_store.store_from_env(str(tmp_path / "media"), env)
    assert fake.calls == []
    with pytest.raises(cs.CloudinaryNotConfigured):
        s3_store.store_from_env(str(tmp_path / "media"), {**env, "BN_MEDIA_CLOUDINARY_CONFIG": str(tmp_path / "no")})
    view = s3_store.store_from_env(str(tmp_path / "media"), env, index_only=True)
    assert type(view.managed) is cs.CloudinaryIndexView and view.list(T, B) == []


def test_cross_tenant_and_cross_brand_access_is_denied_before_any_request(tmp_path):
    denied: list[tuple[str, str, str]] = []

    def owner_check(t, b, sha):
        if (t, b) != (T, B):
            denied.append((t, b, sha))
            raise PermissionError("not registered in this brand")

    st, fake, gov, _ = make(tmp_path, owner_check=owner_check)
    rec = st.put(T, B, png("mine"), SYN)
    (tmp_path / "idx" / T / B / "cache" / rec.sha256[:2] / rec.sha256).unlink()  # force a provider read
    n = len(fake.calls)
    for t, b in ((T, B2), (T2, B)):
        with pytest.raises(AssetNotFound):
            st.get(t, b, rec.sha256)
        with pytest.raises(AssetNotFound):
            st.head(t, b, rec.sha256)
    assert len(fake.calls) == n  # unknown to the other scope: no request
    # a forged index entry in another scope still meets the owner check before any request
    other = tmp_path / "idx" / T / B2
    for kind in ("meta", "objects"):
        src = tmp_path / "idx" / T / B / kind / f"{rec.sha256}.json"
        (other / kind).mkdir(parents=True, exist_ok=True)
        (other / kind / src.name).write_text(src.read_text().replace(B, B2), encoding="utf-8")
    with pytest.raises(PermissionError):
        st.get(T, B2, rec.sha256)
    assert denied and len(fake.calls) == n
    gov.read.discard(T)
    with pytest.raises(cs.CloudinaryNotAuthorized):
        st.get(T, B, rec.sha256)  # authorization revoked: refused before any request
    assert len(fake.calls) == n
    with pytest.raises(StoreScopeError):
        st.put("../x", B, png("bad"), SYN)
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        st.put("tenant-z", B, png("z"), SYN)
    assert e.value.codes == ("TENANT_NOT_ALLOWLISTED",) and len(fake.calls) == n


def test_provider_reads_are_signed_short_lived_and_hash_verified(tmp_path):
    st, fake, gov, clock = make(tmp_path)
    data = png("read")
    rec = st.put(T, B, data, SYN)
    cache = tmp_path / "idx" / T / B / "cache" / rec.sha256[:2] / rec.sha256
    cache.unlink()
    assert st.get(T, B, rec.sha256) == data and cache.is_file()
    dl = fake.seen_signed[-1]
    assert int(dl["expires_at"]) - int(dl["timestamp"]) == cs.SERVER_DOWNLOAD_TTL_S and dl["type"] == "authenticated"
    assert gov.kinds("delivery") == ["SETTLED"] and gov.lines[-1].output_units == len(data)
    cache.unlink()
    fake.faults = ["corrupt_download"]
    with pytest.raises(AssetCorrupted):
        st.get(T, B, rec.sha256)
    assert not cache.exists()  # a corrupted read is never cached or served
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(b"damaged local copy")
    assert st.get(T, B, rec.sha256) == data  # a damaged cache entry is dropped and fetched again


def test_direct_download_urls_are_off_by_default_bounded_expiring_and_never_persisted(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    st, fake, gov, clock = make(tmp_path)
    rec = st.put(T, B, png("url"), SYN)
    with pytest.raises(cs.CloudinaryError) as e:
        st.download_url(T, B, rec.sha256, ttl_s=60)
    assert e.value.code == "DIRECT_URLS_DISABLED"
    st2, fake2, gov2, clock2 = make(tmp_path / "2", direct_download_urls=True, max_download_url_ttl_s=90)
    rec = st2.put(T, B, png("url"), SYN)
    for bad in (0, 91, 301):
        with pytest.raises(cs.CloudinaryError) as e:
            st2.download_url(T, B, rec.sha256, ttl_s=bad)
        assert e.value.code == "TTL_OUT_OF_RANGE"
    with pytest.raises(ValueError):
        settings(max_download_url_ttl_s=301)  # the hard ceiling is 300 s
    out = st2.download_url(T, B, rec.sha256, ttl_s=60)
    assert out["ttl_s"] == 60 and out["persisted"] is False and out["expires_at_epoch"] == int(clock2()) + 60
    assert fake2.fetch(out["url"]).status_code == 200
    clock2.t += 61
    assert fake2.fetch(out["url"]).status_code == 401  # expired
    stored = b"".join(p.read_bytes() for p in (tmp_path / "2").rglob("*") if p.is_file())
    assert out["url"].encode() not in stored and b"signature=" not in stored
    assert out["url"] not in caplog.text and "signature=" not in caplog.text
    assert gov2.kinds("url_issued") == ["SETTLED"]


# ---- retention -----------------------------------------------------------------------------------------------------------
def test_delete_only_forgets_the_index_and_purge_is_an_explicit_admin_delete(tmp_path):
    st, fake, gov, _ = make(tmp_path)
    rec = st.put(T, B, png("gone"), SYN)
    obj = st.provider_object(T, B, rec.sha256)
    assert st.delete(T, B, rec.sha256) is True
    assert ("DELETE", "resources/image/authenticated") not in fake.calls and len(fake.resources) == 1
    with pytest.raises(StoreScopeError):
        st.purge_object(T, B, rec.sha256, {**obj, "public_id": st.public_id(T, B2, rec.sha256)})
    with pytest.raises(cs.CloudinaryNotAuthorized):
        st.purge_object(T, B, rec.sha256, obj)  # the governor refuses purges (needs the operator path)
    gov.require = lambda t, op: None  # the operator path authorized it
    assert st.purge_object(T, B, rec.sha256, obj) == "deleted" and fake.resources == {}
    assert gov.kinds("purge") == ["SETTLED"]
    assert st.purge_object(T, B, rec.sha256, obj) == "not_found"


# ---- database-less workers ---------------------------------------------------------------------------------------------
def test_grant_bounds_database_less_uploads_and_journals_usage(tmp_path):
    clock = Clock()
    s = settings()
    creds = cs.CloudinaryCredentials.from_env(ENV)
    gid = "ab" * 16
    payload = {"schema": cs.GRANT_SCHEMA, "grant_id": gid, "config_sha256": s.config_sha256(),
               "tenants": {T: {"read_until": clock() + 600, "write_until": clock() + 600, "write_tickets": 2}}}
    path = tmp_path / "grant.json"
    cs.write_grant(path, creds, payload)
    gov = cs.GrantGovernor.from_file(path, creds, s, tmp_path / "idx", clock=clock)
    ok = {T: {"read": [], "write": []}}
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:  # Mission 43: a grant alone is not a live permission
        gov.require(T, "write")
    assert e.value.codes == ("GRANT_NOT_CONFIRMED",)
    cs.write_pulse(tmp_path / "idx", gid, clock(), ok)
    fake = FakeCloudinary(now=clock)
    st = cs.CloudinaryAssetStore(creds, s, gov, index_root=tmp_path / "idx", transport=fake.transport(), clock=clock)
    st.put(T, B, png("w1"), SYN)
    st.put(T, B, png("w2"), SYN)
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        st.put(T, B, png("w3"), SYN)
    assert e.value.codes == ("GO_EXHAUSTED",) and fake.uploads_committed == 2
    assert cs.claimed_tickets(tmp_path / "idx", gid, T) == {0, 1}
    lines = [ln for _p, ln in cs.UsageJournal(tmp_path / "idx").lines()]
    assert sorted((ln.request_key, ln.kind) for ln in lines) == [
        (cs.grant_ticket_key(gid, T, 0), "SETTLED"), (cs.grant_ticket_key(gid, T, 1), "SETTLED")]
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        st.put(T2, B, png("other"), SYN)
    assert e.value.codes == ("TENANT_NOT_IN_GRANT",)
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        gov.require(T, "purge")
    assert e.value.codes == ("PURGE_NEEDS_DATABASE",)
    # a stop reaches a worker that already holds the grant: withdrawn, silent and foreign confirmations refuse
    cs.write_pulse(tmp_path / "idx", gid, clock(), {T: {"read": [], "write": ["KILL_SWITCH"]}})
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        gov.require(T, "write")
    assert e.value.codes == ("KILL_SWITCH",)
    gov.require(T, "read")
    cs.write_pulse(tmp_path / "idx", gid, clock() - cs.PULSE_MAX_AGE_S - 1, ok)
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        gov.require(T, "read")
    assert e.value.codes == ("GRANT_NOT_CONFIRMED",)
    cs.write_pulse(tmp_path / "idx", gid, clock() + 3600, ok)  # a date ahead of the clock cannot extend it
    with pytest.raises(cs.CloudinaryNotAuthorized):
        gov.require(T, "write")
    # tampering, a changed config and expiry are refused
    doc = json.loads(path.read_text())
    doc["payload"]["tenants"][T]["write_tickets"] = 99
    path.write_text(json.dumps(doc))
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        cs.GrantGovernor.from_file(path, creds, s, tmp_path / "idx", clock=clock)
    assert e.value.codes == ("GRANT_INVALID",)
    cs.write_grant(path, creds, payload)
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        cs.GrantGovernor.from_file(path, creds, settings(max_attempts=2), tmp_path / "idx", clock=clock)
    assert e.value.codes == ("OWNER_VERIFICATION_STALE",)
    clock.t += 601
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        cs.GrantGovernor.from_file(path, creds, s, tmp_path / "idx", clock=clock)
    assert e.value.codes == ("GRANT_EXPIRED",)
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        cs.GrantGovernor.from_file(tmp_path / "missing.json", creds, s, tmp_path / "idx", clock=clock)
    assert e.value.codes == ("GRANT_MISSING",)


def test_media_job_staging_commits_through_the_same_store_interface(tmp_path):
    from brain_nexus.media.media_job_exec import StagedStore
    from brain_nexus.media.store import LocalAssetStore

    st, fake, gov, _ = make(tmp_path)
    staged = StagedStore(st, LocalAssetStore(tmp_path / "stage"))
    a = staged.put(T, B, png("job-a"), SYN)
    assert fake.calls == []  # nothing reaches Cloudinary before the commit
    assert staged.commit(T, B) == [a.sha256] and st.head(T, B, a.sha256)
    st.write_journal(T, B, "job-1", {"state": "COMMITTED", "outputs": [a.sha256]})
    view = cs.CloudinaryIndexView(tmp_path / "idx", st.settings)  # the credential-free core-worker view
    assert view.read_journal(T, B, "job-1")["outputs"] == [a.sha256]
    assert view.head(T, B, a.sha256).sha256 == a.sha256 and view.storage_key(T, B, a.sha256).startswith("image/")
    assert view.get(T, B, a.sha256) == png("job-a")  # served from the hash-verified cache
    (tmp_path / "idx" / T / B / "cache" / a.sha256[:2] / a.sha256).unlink()
    with pytest.raises(cs.CloudinaryNotConfigured):
        view.get(T, B, a.sha256)
    with pytest.raises(cs.CloudinaryNotConfigured):
        view.put(T, B, png("x"), SYN)


def test_remote_listing_is_prefix_scoped_and_paginated(tmp_path):
    st, fake, gov, _ = make(tmp_path)
    fake.page_size = 2
    shas = [st.put(T, B, png(f"l{i}"), SYN).sha256 for i in range(3)]
    st.put(T, B2, png("other-brand"), SYN)
    out = st.list_remote(T, B)
    assert sorted(r["public_id"].rsplit("/", 1)[1] for r in out["resources"]) == sorted(shas)
    assert out["truncated"] is False
    assert len(st.list_remote(T)["resources"]) == 4
    fake.faults = ["admin_420", "admin_420", "admin_420", "admin_420"]
    with pytest.raises(cs.CloudinaryError) as e:
        st.list_remote(T, B)
    assert e.value.code == "CLOUDINARY_RATE_LIMITED"


# ---- secrets -----------------------------------------------------------------------------------------------------------
def test_credentials_never_appear_in_reprs_errors_logs_or_pickles(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    creds = cs.CloudinaryCredentials.from_env(ENV)
    assert SECRET not in repr(creds) and KEY not in str(creds) and CLOUD not in repr(creds)
    with pytest.raises(TypeError):
        pickle.dumps(creds)
    st, fake, gov, _ = make(tmp_path)
    texts = [repr(st), str(st.__dict__.get("settings"))]
    fake.faults = ["420", "420", "420"]
    try:
        st.put(T, B, png("secret"), SYN)
    except cs.CloudinaryError as e:
        texts += [str(e), repr(e), e.message]
    bad = httpx.MockTransport(lambda r: httpx.Response(401, json={"error": {"message": f"bad key {KEY}"}}))
    st3 = cs.CloudinaryAssetStore(creds, settings(), TestGovernor(settings()), index_root=tmp_path / "3",
                                  transport=bad)
    with pytest.raises(cs.CloudinaryError) as e:
        st3.put(T, B, png("refused"), SYN)
    texts += [str(e.value), e.value.message]
    for p in tmp_path.rglob("*.json"):
        texts.append(p.read_text(encoding="utf-8"))
    blob = "\n".join(texts) + caplog.text
    for value in (SECRET, KEY, CLOUD):
        assert value not in blob


def test_readiness_is_offline_names_only_and_not_ready(tmp_path):
    out = cs.readiness({}, config_path=tmp_path / "missing.json")
    assert out["ready"] is False and out["network_calls"] == 0 and out["real_calls_made"] == 0
    assert {"CREDENTIALS_MISSING", "CONFIG_MISSING", "BACKEND_NOT_SELECTED", "ACTIVATION_NOT_CHECKED"} <= \
        set(out["blockers"])
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps(cs.template_config([T], environment="test")), encoding="utf-8")
    env = {**ENV, "BN_MEDIA_STORE_BACKEND": "cloudinary", "BN_MEDIA_STORE_DIR": str(tmp_path)}
    out = cs.readiness(env, config_path=cfg, db_codes={T: ["HUMAN_GO_MISSING"]})
    assert out["credentials"]["CLOUDINARY_API_SECRET"]["present"] is True
    assert {"COST_BASIS_PENDING_OWNER", "ACTIVATION_INCOMPLETE"} <= set(out["blockers"])
    assert "CREDENTIALS_MISSING" not in out["blockers"] and out["config"]["rate_card"] == "PENDING_OWNER"
    blob = json.dumps(out)
    assert SECRET not in blob and KEY not in blob and CLOUD not in blob
    assert out["doc_sources"] and all(u.startswith("https://cloudinary.com/documentation/") for u in out["doc_sources"])

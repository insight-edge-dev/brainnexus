"""Mission 46: what a client's deletion used to leave outside the database and the media store (throwaway database, invented files).

The files that suppliers were paid for, the state file of an older installation, which brought the client back at the next start, the
older place of the list of voices, and the folders of the outside store's index. Always with a second client beside it."""

from __future__ import annotations

import json
import uuid
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, operator_tenant
from brain_nexus.core.commercial.privacy import PLACES, Privacy
from brain_nexus.core.contracts import Scope
from brain_nexus.media.voice_tasks import CacheEntry, VoiceCache
from brain_nexus.sandbox.api_state import ApiState, forget_client

ONE = Principal("m46dl-one", frozenset({"platform_admin"}), Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None), human=True)
TWO = replace(ONE, actor_id="m46dl-two")
WHY = {"reason": "an example of this test"}


def paid(folder: Path, ref: str | None) -> list[Path]:
    """One paid file with its note, as ``PaidFileStore`` writes them."""
    sha = uuid.uuid4().hex * 2
    p = folder / sha[:2] / sha
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    if ref is None:
        return [p]
    p.with_suffix(".json").write_text(json.dumps({"request_id": ref, "sha256": sha}), encoding="utf-8")
    return [p, p.with_suffix(".json")]


def entry(key: str) -> CacheEntry:
    return CacheEntry(billable_key=key, asset_sha256="ab" * 32, mime_type="audio/mpeg", duration_ms=1, voice_id="v1", model_id="m", language="en",
                      characters=1, recorded_at="2026-12-28T00:00:00Z", synthetic=False)


@pytest.fixture
def two_clients(db, settings, admin_engine, tmp_path, monkeypatch):
    from brain_nexus.config import environment

    monkeypatch.setattr(environment, "REPO_ROOT", tmp_path / "repo")
    monkeypatch.delenv("BN_VOICE_CACHE_DIR", raising=False)
    monkeypatch.setenv("BN_MEDIA_STORE_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(tmp_path / "local" / "providers.json"))
    for d in ("media", "runs", "local"):
        (tmp_path / d).mkdir()
    a, b = (f"m46dl{uuid.uuid4().hex[:8]}" for _ in range(2))
    rid, orders = uuid.uuid4(), {}
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))  # archived, approved and waited for: tested elsewhere
        conn.execute(text("INSERT INTO tenants (tenant_id, name) SELECT :t, 'operator' WHERE NOT EXISTS (SELECT 1 FROM tenants WHERE tenant_id=:t)"), {"t": operator_tenant()})
        for t in (a, b):
            conn.execute(text("INSERT INTO tenants (tenant_id, name, status) VALUES (:t, :t, :s)"), {"t": t, "s": "archived" if t == a else "active"})
            conn.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, 'One')"), {"b": f"{t}-one", "t": t})
            for op in ("image", "video"):
                orders[t, op] = f"ref-{uuid.uuid4().hex}"
                conn.execute(text("INSERT INTO provider_requests (tenant_id, brand_id, provider_id, operation, idempotency_key, correlation_id, state, synthetic,"
                                  " provider_request_ref) VALUES (:t, :b, 'example', :o, :k, :k, 'SUCCEEDED', false, :r)"),
                             {"t": t, "b": f"{t}-one", "o": op, "k": uuid.uuid4().hex, "r": orders[t, op]})
        conn.execute(text("INSERT INTO privacy_requests (request_id, tenant_id, kind, state, reason, requested_by, requested_at, decided_by, decided_at, not_before)"
                          " VALUES (:r, :t, 'DELETION', 'approved', 'example', 'x', now() - interval '20 days', 'y', now() - interval '20 days', now() - interval '1 day')"),
                     {"r": rid, "t": a})
    old = tmp_path / "local" / "sandbox_state.json"
    old.write_text(json.dumps({
        "version": 1, "assets": {}, "requests": {t: {"request_id": t, "tenant_id": t, "brand_id": f"{t}-one"} for t in (a, b)},
        "receipts": {t: {"receipt_id": t, "_tenant_id": t, "brand_id": f"{t}-one"} for t in (a, b)}, "workflows": [{"id": t, "tenant_id": t, "brand_id": f"{t}-one"} for t in (a, b)],
        "idempotency": [{"tenant_id": t, "operation": "op", "key": t, "body_sha256": "a" * 64, "status": 200, "body": {}} for t in (a, b)]}), encoding="utf-8")
    return a, b, str(rid), orders, tmp_path, Privacy(db, replace(settings, sandbox_state_file=str(old))), old


def refused(call, status: int, code: str) -> ClientError:
    with pytest.raises(ClientError) as e:
        call()
    assert (e.value.status, e.value.code) == (status, code), e.value
    return e.value


def rows(admin_engine, t: str) -> int:
    with admin_engine.connect() as conn:
        return conn.execute(text("SELECT (SELECT count(*) FROM studio_records WHERE tenant_id=:t) + (SELECT count(*) FROM api_replays WHERE tenant_id=:t)"), {"t": t}).scalar_one()


def test_a_deletion_takes_the_paid_files_the_old_state_file_and_both_lists_of_voices(two_clients, db, admin_engine):
    a, b, rid, orders, root, desk, old = two_clients
    store = root / "local" / "paid-media"
    mine = paid(store, orders[a, "image"]) + paid(store, orders[a, "video"]) + paid(store, orders[a, "video"])  # a clip and its first picture
    theirs = paid(store, orders[b, "image"])
    voices = root / "repo" / ".local" / "voice_cache"
    for t in (a, b):
        VoiceCache(voices).put(t, f"{t}-one", entry("k"))  # where the list lay before
        (root / "media" / "_cloudinary" / t / f"{t}-one" / "objects").mkdir(parents=True)
    state = ApiState(db, str(old))
    assert state.get("request", a, None, a) and rows(admin_engine, a) == rows(admin_engine, b) == 4
    before = old.read_bytes()

    (root / "local" / "away").mkdir()
    store.rename(root / "local" / "away" / "paid")  # the store of the paid files is not there
    e = refused(lambda: desk.carry_out(ONE, a, rid, a), 503, "FILES_NOT_REACHED")
    assert PLACES["paid"] in e.message and rows(admin_engine, a) == 4 and old.read_bytes() == before
    (root / "local" / "away" / "paid").rename(store)

    desk.carry_out(ONE, a, rid, a)
    assert not any(p.exists() for p in mine) and all(p.is_file() for p in theirs)
    assert not (voices / a).exists() and (voices / b).is_dir()
    assert not (root / "media" / "_cloudinary" / a).exists() and (root / "media" / "_cloudinary" / b).is_dir()
    assert a not in old.read_text(encoding="utf-8") and b in old.read_text(encoding="utf-8")
    assert rows(admin_engine, a) == 0 and rows(admin_engine, b) == 4
    done = next(r for x in desk.overview(ONE)["items"] if x["tenant_id"] == a for r in x["requests"])
    assert done["state"] == "done" and done["result"]["old_state_entries_erased"] == 4
    assert {"place": PLACES["paid"], "records": 2, "found": 2, "not_found": 0, "bytes_not_found": None} in done["result"]["places"]

    old.write_bytes(before)  # an older file is put back, as with a restored backup: the next start takes in the other client only
    again = ApiState(db, str(old))
    assert again.get("request", b, None, b) and rows(admin_engine, a) == 0 and rows(admin_engine, b) == 4
    assert forget_client(str(old), a) == 4 and forget_client(str(old), a) == 0 and forget_client(None, a) == 0


def test_a_paid_file_that_nobody_can_match_is_named_and_the_deletion_is_not_done(two_clients):
    a, b, rid, orders, root, desk, _old = two_clients
    store = root / "local" / "paid-media"
    mine, theirs = paid(store, orders[a, "image"]), paid(store, orders[b, "image"])
    strange = paid(store, "ref-of-nobody") + paid(store, None)
    names = sorted(p.relative_to(store).as_posix() for p in strange)
    for _again in range(2):
        e = refused(lambda: desk.carry_out(ONE, a, rid, a), 409, "FILES_NOT_MATCHED")
        assert e.details == {"files": names} and all(p.is_file() for p in (*strange, *theirs)) and not any(p.exists() for p in mine)
        open_ = next(r for x in desk.overview(ONE)["items"] if x["tenant_id"] == a for r in x["requests"])
        assert open_["state"] == "approved" and open_["result"]["finished"] is False and open_["result"]["files_not_matched"] == names
    seen = desk.mine(Principal("m46dl-c", frozenset({"tenant_admin"}), Scope(tenant_id=a, brand_id=None, property_id=None), human=True))
    assert "files_not_matched" not in str(seen)  # they may be somebody else's
    for p in strange:
        p.unlink()  # a person looked at them
    desk.carry_out(ONE, a, rid, a)
    done = next(r for x in desk.overview(ONE)["items"] if x["tenant_id"] == a for r in x["requests"])
    assert done["state"] == "done" and done["result"]["old_state_entries_erased"] == 4 and "files_not_matched" not in done["result"] and all(p.is_file() for p in theirs)


def test_lost_paid_files_need_two_people(two_clients):
    a, _b, rid, _orders, _root, desk, _old = two_clients
    refused(lambda: desk.carry_out(ONE, a, rid, a), 503, "FILES_NOT_REACHED")
    desk.files_lost(ONE, a, rid, {"person_name": "Example One", **WHY})
    refused(lambda: desk.files_lost(ONE, a, rid, {"person_name": "Example One", **WHY}), 403, "SELF_APPROVAL")
    desk.files_lost(TWO, a, rid, {"person_name": "Example Two", **WHY})
    desk.carry_out(ONE, a, rid, a)
    done = next(r for x in desk.overview(ONE)["items"] if x["tenant_id"] == a for r in x["requests"])
    assert done["state"] == "done" and done["result"]["files_not_found"] == 2 and done["result"]["loss"]


def test_the_list_of_voices_lies_with_the_runs_and_the_older_one_is_still_read(tmp_path, monkeypatch):
    from brain_nexus.config import environment

    monkeypatch.setattr(environment, "REPO_ROOT", tmp_path / "repo")
    monkeypatch.delenv("BN_VOICE_CACHE_DIR", raising=False)
    monkeypatch.delenv("BN_PRODUCTION_RUNS_DIR", raising=False)
    VoiceCache().put("t", "b", entry("old"))
    assert (tmp_path / "repo" / ".local" / "voice_cache" / "t" / "b.json").is_file()
    monkeypatch.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path / "runs"))
    now = VoiceCache()
    assert now.get("t", "b", "old") and now.voices_of("t", "b", "ab" * 32) == {"v1"}
    now.put("t", "b", entry("new"))
    assert set(json.loads((tmp_path / "runs" / "voice_cache" / "t" / "b.json").read_text(encoding="utf-8"))) == {"old", "new"}
    assert now.evict("t", "b", "old") and not VoiceCache().get("t", "b", "old") and VoiceCache().get("t", "b", "new")
    monkeypatch.setenv("BN_VOICE_CACHE_DIR", str(tmp_path / "own"))
    assert VoiceCache().root == tmp_path / "own" and VoiceCache().older is None


def test_a_file_in_the_outside_store_counts_by_its_newest_event(two_clients, admin_engine):
    """The ids of the events are random: only their time says which one is the newest."""
    a, _b, rid, orders, root, desk, _old = two_clients
    paid(root / "local" / "paid-media", orders[a, "image"])
    asset = uuid.uuid4()

    def event(first: str, name: str, state: str) -> None:
        with admin_engine.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text("INSERT INTO media_asset_events (event_id, asset_id, tenant_id, brand_id, event, state_after, actor_id, actor_human) VALUES"
                              " (CAST(:e AS uuid), :a, :t, :b, :n, :s, 'x', true)"), {"e": first + str(uuid.uuid4())[1:], "a": asset, "t": a, "b": f"{a}-one", "n": name, "s": state})

    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, byte_size, mime_type, label, source, license_status,"
                          " synthetic, provenance, rights_status, retention_days, expires_at, registered_by, registered_human) VALUES (:a, :t, :b, :s, 'cloudinary', 'k', 1,"
                          " 'image/png', 'kept', 'manual_upload', 'UNKNOWN', false, '{}', 'BLOCKED', 30, now() + interval '30 days', 'x', true)"),
                     {"a": asset, "t": a, "b": f"{a}-one", "s": "cd" * 32})
    event("f", "REGISTERED", "ACTIVE")
    refused(lambda: desk.carry_out(ONE, a, rid, a), 409, "FILES_ELSEWHERE")
    event("0", "PURGED", "PURGED")
    desk.carry_out(ONE, a, rid, a)


def test_a_media_file_without_its_content_is_named_as_missing(two_clients, admin_engine):
    """The note beside a file is not the file."""
    a, _b, rid, orders, root, desk, _old = two_clients
    paid(root / "local" / "paid-media", orders[a, "image"])
    whole, hollow = "aa" * 32, "bb" * 32
    base = root / "media" / a / f"{a}-one"
    (base / "meta").mkdir(parents=True)
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        for sha in (whole, hollow):
            (base / "meta" / f"{sha}.json").write_text("{}", encoding="utf-8")
            conn.execute(text("INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, byte_size, mime_type, label, source, license_status,"
                              " synthetic, provenance, rights_status, retention_days, expires_at, registered_by, registered_human) VALUES (:a, :t, :b, :s, 'local', 'k', 7,"
                              " 'image/png', 'kept', 'manual_upload', 'UNKNOWN', false, '{}', 'BLOCKED', 30, now() + interval '30 days', 'x', true)"),
                         {"a": uuid.uuid4(), "t": a, "b": f"{a}-one", "s": sha})
    # only notes: that is a storage without its files, so nothing is erased before two people say that they are lost
    assert PLACES["media"] in refused(lambda: desk.carry_out(ONE, a, rid, a), 503, "FILES_NOT_REACHED").message
    (base / "objects" / whole[:2]).mkdir(parents=True)
    (base / "objects" / whole[:2] / whole).write_bytes(b"content")
    desk.carry_out(ONE, a, rid, a)
    done = next(r for x in desk.overview(ONE)["items"] if x["tenant_id"] == a for r in x["requests"])
    assert {"place": PLACES["media"], "records": 2, "found": 1, "not_found": 1, "bytes_not_found": 7, "files": [hollow]} in done["result"]["places"]
    assert done["state"] == "done" and done["result"]["files_not_found"] == 2 and not base.exists()  # and one paid order without its file

"""Mission 45: the repaired deletion of a client over HTTP, disturbed at every moment. Not for the product; throwaway database only."""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.core.commercial import privacy as mod
from brain_nexus.tests.test_m45_commercial_api import CLIENTS, MY, NAMED, TABLE, TOK, WHY, H, X, c, ok, world  # noqa: F401

SAID: list[str] = []
WRONG: list[str] = []
KINDS, WHEN = ("hold", "withdraw", "active again"), ("after the look", "at the files", "at the rows")
IDS = [f"m45zz{i}{j}" for i in range(3) for j in range(3)] + ["m45zzrow", "m45zzcut", "m45zztwo", "m45zzuse", "m45zzgon", "m45zzoff"]
for _i in IDS:
    TOK[f"{_i}:admin"] = f"token-of-{_i}-that-is-long-enough-for-the-reader"
    TABLE[TOK[f"{_i}:admin"]] = {"actor_id": f"{_i}-admin", "tenant_id": _i, "roles": ["tenant_admin"], "human": True}


def say(name: str, got: object, right: bool) -> None:
    SAID.append(f"{'ok   ' if right else 'WRONG'} {name}: {json.dumps(got, default=str)}")
    if not right:
        WRONG.append(name)


@pytest.fixture(scope="module")
def h(c, world):  # noqa: F811
    return TestClient(c.app, raise_server_exceptions=False)  # an error of the server is answered as such


def status(h, cid: str, to: str):
    v = ok(h.get(f"/sandbox/v1/clients/{cid}", headers=H("padmin")))["version"]
    return h.post(f"{CLIENTS}/{cid}/status", headers=H("padmin"), json={"status": to, "reason": "an example of this test", "expected_version": v})


def files(cid: str) -> int:
    f = Path(os.environ["BN_MEDIA_STORE_DIR"]) / cid
    return sum(1 for x in f.rglob("*") if x.is_file()) if f.exists() else 0


def put(cid: str) -> int:
    from brain_nexus.media.rights import Provenance
    from brain_nexus.media.store import LocalAssetStore

    for n in range(3):
        LocalAssetStore(os.environ["BN_MEDIA_STORE_DIR"]).put(cid, f"{cid}-one", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00" + bytes([7 + n]) + b"\x00\x00\x00\x01\x08\x02\x00\x00\x00",
                                                              Provenance(source="manual_upload"), label="x")
    return files(cid)


def ready(h, admin_engine, cid: str) -> str:
    v = ok(h.post(CLIENTS, headers=H("padmin"), json={"tenant_id": cid, "display_name": f"{cid} (synthetic)", "brands": [{"brand_id": f"{cid}-one", "name": "One"}]}), 201)["version"]
    ok(h.post(f"{CLIENTS}/{cid}/status", headers=H("padmin"), json={"status": "active", "reason": "onboarded", "expected_version": v}))
    for n in ("first", "second"):
        ok(h.post(f"/sandbox/v1/clients/{cid}/client-intelligence", headers=H(f"{cid}:admin"), json={"title": n, "content": f"The {n} note of {cid}.", "synthetic": True}), 201)
    ok(h.post(f"{MY}/my-data/deletion", headers=H(f"{cid}:admin"), json=WHY), 201)
    with admin_engine.connect() as conn:
        rid = str(conn.execute(text("SELECT request_id FROM privacy_requests WHERE tenant_id=:t AND state='requested'"), {"t": cid}).scalar_one())
    ok(h.post(f"{X}/clients/{cid}/deletion/{rid}", headers=H("padmin"), json={**WHY, "approve": True, "waiting_days": 7}))
    for to in ("suspended", "archived"):
        ok(status(h, cid, to))
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE privacy_requests SET not_before=now() - interval '1 minute' WHERE request_id=CAST(:r AS uuid)"), {"r": rid})
    return rid


def rows(admin_engine, cid: str) -> int:
    with admin_engine.connect() as conn:
        ts = conn.execute(text("SELECT table_name FROM privacy_rules JOIN information_schema.columns c USING (table_name) WHERE rule='ERASE' AND c.table_schema='public' AND column_name='tenant_id'")).scalars().all()
        return sum(conn.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id=:t"), {"t": cid}).scalar_one() for t in ts)


def record(admin_engine, rid: str) -> dict:
    with admin_engine.connect() as conn:
        r = conn.execute(text("SELECT state, result->>'files_erased' AS files, result->>'finished' AS finished, tenant_id FROM privacy_requests WHERE request_id::text=:r"), {"r": rid}).mappings().one()
        held = conn.execute(text("SELECT count(*) FROM legal_holds WHERE tenant_id=:t AND kind='PLACED'"), {"t": r["tenant_id"]}).scalar_one()
        st = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": r["tenant_id"]}).scalar_one()
    return {"state": r["state"], "files_erased": r["files"], "held": held, "client": st}


def go(h, cid: str, rid: str) -> str:
    r = h.post(f"{X}/clients/{cid}/deletion/{rid}/carry-out", headers=H("padmin"), json={"confirm": cid})
    try:
        return f"{r.status_code} {r.json().get('error_code') or ''}".strip()
    except ValueError:
        return f"{r.status_code} {r.text[:60]}"


def at(monkeypatch, when: str, do) -> None:
    """``do`` once, at that moment of the deletion."""
    done: list[int] = []

    def once() -> None:
        if not done:
            done.append(1)
            do()

    if when == "after the look":
        old = mod.Privacy._problems

        def looked(self, *a, **k):
            out = old(self, *a, **k)
            once()
            return out
        monkeypatch.setattr(mod.Privacy, "_problems", looked)
    elif when == "at the files":
        real = shutil.rmtree

        def gone(*a, **k):
            once()
            return real(*a, **k)
        monkeypatch.setattr(mod.shutil, "rmtree", gone)
    else:
        erase = mod.Privacy._erase

        def erased(conn, rid, table, *, count):
            if not count:
                once()
            return erase(conn, rid, table, count=count)
        monkeypatch.setattr(mod.Privacy, "_erase", staticmethod(erased))


@pytest.mark.parametrize("k", range(3))
@pytest.mark.parametrize("w", range(3))
def test_disturbed(h, admin_engine, monkeypatch, k, w):
    cid = IDS[3 * k + w]
    rid = ready(h, admin_engine, cid)
    had, before, got = put(cid), rows(admin_engine, cid), {}

    def disturb() -> None:
        t0 = time.monotonic()
        if k == 0:
            r = h.post(f"{X}/clients/{cid}/legal-holds", headers=H("padmin2"), json=NAMED)
        elif k == 1:
            r = h.post(f"{MY}/my-data/deletion/{rid}/withdraw", headers=H(f"{cid}:admin"))
        else:
            r = status(h, cid, "active")
        got.update(answer=r.status_code, seconds=round(time.monotonic() - t0, 1), files_then=files(cid))

    t = threading.Thread(target=disturb)

    def start() -> None:
        t.start()
        t.join(4)  # it is answered now, or it waits for the deletion
        got["waited"] = t.is_alive()

    at(monkeypatch, WHEN[w], start)
    got["carry out"] = go(h, cid, rid)
    t.join(40)
    monkeypatch.undo()
    end = {**got, **record(admin_engine, rid), "files": [had, files(cid)], "rows": [before, rows(admin_engine, cid)]}
    whole = files(cid) == had and end["rows"][1] >= before  # nothing was touched
    clean = files(cid) == 0 and end["rows"][1] == 0 and end["state"] == "done"
    halfway = files(cid) == had and end["rows"][1] == 0 and end["state"] == "approved"  # the records are gone, the hold came in time for the files
    right = "500" not in end["carry out"] and (clean if end["carry out"] == "200" else whole or (k == 0 and w == 2 and halfway))
    if k < 2 and got.get("answer") in (200, 201) and not got["waited"]:  # accepted while the deletion had not started: it must stop it
        right = right and whole
    say(f"{KINDS[k]}, {WHEN[w]}", end, right)
    if halfway:
        with admin_engine.connect() as conn:
            hid = str(conn.execute(text("SELECT entry_id FROM legal_holds WHERE tenant_id=:t AND kind='PLACED'"), {"t": cid}).scalar_one())
        blocked = go(h, cid, rid)
        still = files(cid)
        ok(h.post(f"{X}/clients/{cid}/legal-holds", headers=H("padmin"), json={**NAMED, "lifts": hid}), 201)
        last = {"while held": blocked, "files while held": still, "after": go(h, cid, rid), **record(admin_engine, rid), "files": files(cid)}
        say(f"{KINDS[k]}, {WHEN[w]}, then lifted", last, blocked.startswith("409") and still == had and last["after"] == "200" and last["files_erased"] == str(had) and last["files"] == 0)


def test_it_breaks_off(h, admin_engine, monkeypatch):
    for cid, how in (("m45zzrow", "an error between the rows and the files"), ("m45zzgon", "an error after the files, before they are counted"),
                     ("m45zzcut", "the database is cut off in the middle of the rows")):
        rid = ready(h, admin_engine, cid)
        had, before, erase, remove, n = put(cid), rows(admin_engine, cid), mod.Privacy._erase, mod.Privacy._remove, [0]

        def stops(*a, **k):
            raise RuntimeError("the server stops")

        def cut(conn, r, table, *, count):
            if not count:
                n[0] += 1
                if n[0] == 2:
                    pid = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
                    with admin_engine.begin() as other:
                        other.execute(text("SELECT pg_terminate_backend(:p)"), {"p": pid})
            return erase(conn, r, table, count=count)

        def after(folders):
            remove(folders)
            raise RuntimeError("the server stops")

        if cid == "m45zzrow":
            monkeypatch.setattr(mod.Privacy, "_erase_files", stops)
        elif cid == "m45zzgon":
            monkeypatch.setattr(mod.Privacy, "_remove", staticmethod(after))
        else:
            monkeypatch.setattr(mod.Privacy, "_erase", staticmethod(cut))
        first = go(h, cid, rid)
        monkeypatch.undo()
        mid = {"answer": first, **record(admin_engine, rid), "files": [had, files(cid)], "rows": [before, rows(admin_engine, cid)]}
        say(f"{how}, then", mid, mid["state"] == "approved" and (mid["rows"][1] >= before and files(cid) == had if cid == "m45zzcut" else mid["rows"][1] == 0
                                                 and files(cid) == (had if cid == "m45zzrow" else 0)))
        with admin_engine.connect() as conn:
            say(f"{how}, triggers off", conn.execute(text("SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgenabled='D'")).scalar_one(), True)
        again = {"answer": go(h, cid, rid), **record(admin_engine, rid), "files": files(cid), "rows": rows(admin_engine, cid)}
        say(f"{how}, second call", again, again["answer"] == "200" and again["state"] == "done" and again["files"] == again["rows"] == 0 and again["files_erased"] == str(had))


def test_a_file_in_use(h, admin_engine, monkeypatch):
    cid = "m45zzuse"
    rid = ready(h, admin_engine, cid)
    had, before = put(cid), rows(admin_engine, cid)
    one = next(p for p in (Path(os.environ["BN_MEDIA_STORE_DIR"]) / cid).rglob("*") if p.is_file())
    real = shutil.rmtree

    def most(folder, *a, **k):  # every file but one goes
        for p in Path(folder).rglob("*"):
            if p.is_file() and p != one:
                p.unlink()
    monkeypatch.setattr(mod.shutil, "rmtree", most)
    first = {"answer": go(h, cid, rid), **record(admin_engine, rid), "files": [had, files(cid)], "rows": [before, rows(admin_engine, cid)]}
    say("a file in use", first, first["answer"].startswith("503") and first["rows"][1] == 0 and first["state"] == "approved" and files(cid) == 1)
    monkeypatch.setattr(mod.shutil, "rmtree", real)
    again = {"answer": go(h, cid, rid), **record(admin_engine, rid), "files": files(cid), "rows": rows(admin_engine, cid)}
    say("a file in use, second call", again, again["answer"] == "200" and again["files_erased"] == str(had))


def test_the_storage_is_not_there_from_the_beginning(h, admin_engine, monkeypatch, tmp_path):
    from brain_nexus.media.rights import Provenance

    cid = "m45zzoff"
    rid = ready(h, admin_engine, cid)
    had = put(cid)
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, byte_size, mime_type, label, source, license_status, synthetic, provenance,"
                          " rights_status, retention_days, expires_at, registered_by, registered_human) VALUES (gen_random_uuid(), :t, :b, repeat('a', 64), 'local', 'k', 9, 'image/png', 'x',"
                          " 'manual_upload', 'UNKNOWN', false, CAST(:p AS jsonb), 'BLOCKED', 30, now() + interval '30 days', 'x', true)"),
                     {"t": cid, "b": f"{cid}-one", "p": Provenance(source="manual_upload").model_dump_json()})
    before, real = rows(admin_engine, cid), os.environ["BN_MEDIA_STORE_DIR"]
    monkeypatch.setenv("BN_MEDIA_STORE_DIR", str(tmp_path / "not-there"))
    answer = go(h, cid, rid)
    monkeypatch.setenv("BN_MEDIA_STORE_DIR", real)
    end = {"answer": answer, **record(admin_engine, rid), "files": [had, files(cid)], "rows": [before, rows(admin_engine, cid)]}
    say("the storage is not there at the first try, although a file is on record", end, end["state"] == "approved" and answer != "200")


def test_two_at_once(h, admin_engine, monkeypatch):
    cid = "m45zztwo"
    rid = ready(h, admin_engine, cid)
    had, bar, old, seen, got = put(cid), threading.Barrier(2), mod.Privacy._problems, threading.local(), []

    def looked(self, *a, **k):
        out = old(self, *a, **k)
        if not getattr(seen, "yes", False):
            seen.yes = True
            try:
                bar.wait(6)
            except threading.BrokenBarrierError:
                pass
        return out

    monkeypatch.setattr(mod.Privacy, "_problems", looked)
    ts = [threading.Thread(target=lambda: got.append(go(h, cid, rid))) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(90) for t in ts]
    monkeypatch.undo()
    with admin_engine.connect() as conn:
        done = conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type'='privacy.deletion_done'"), {"t": cid}).scalar()
    end = {"answers": sorted(got), "done events": done, **record(admin_engine, rid), "had": had, "files": files(cid), "rows": rows(admin_engine, cid)}
    say("two at once", end, end["answers"][0] == "200" and end["answers"][1][:3] in ("409", "503") and done == 1 and end["files_erased"] == str(had) and end["files"] == end["rows"] == 0)


def test_say_it():
    pytest.fail(f"\nSAID {len(WRONG)} wrong\n" + "\n".join("SAID " + s for s in SAID))

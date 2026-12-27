"""Encrypted copies of a backup away from this computer (Mission 45, owner's directive of 28 December). Everything here is made for the
test: a throwaway key pair, a made-up backup or a dump of the test database, a folder as the disk, a program as the store. Nothing
outside is contacted, and no backup of this computer is read."""

import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from brain_nexus.core.guardian import backups as BK
from brain_nexus.infra import backup_away as A
from brain_nexus.tests.test_b96_restore_verify import _load, _status, dump_dir  # noqa: F401 - a fixture

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
NAME, KEY = "20261228T010203Z", "age1" + "q" * 58
STORE = {"kind": "s3", "address": "https://store.fixture.example/copies", "region": "eu-central-1", "keep_days": 90}
SENDING = {A.SWITCH: "1"}


def backup(tmp_path: Path, name: str = NAME, body: bytes = b"synthetic rows " * 5000) -> A.Records:
    d = tmp_path / "backups" / name
    d.mkdir(parents=True)
    files = {"brain_nexus.dump": b"PGDMP" + body, "expected_status.json": b'{"revision": "0112_restore_holds", "tables": {}}'}
    for f, content in files.items():
        (d / f).write_bytes(content)
    (d / "SHA256SUMS").write_bytes("".join(f"{hashlib.sha256(c).hexdigest()} *./{f}\n" for f, c in files.items()).encode())
    (tmp_path / "backups" / "LATEST").write_bytes(f"{name}\n".encode())
    return A.Records(tmp_path / "backups")


@pytest.fixture
def pair(tmp_path) -> tuple[Path, str]:
    """A key pair that exists only for this test."""
    if shutil.which("age") is None:
        if os.environ.get("CI"):
            pytest.fail("the program age is missing on this test machine")
        pytest.skip("the program age is not installed here")
    f = tmp_path / "owner-key.txt"
    subprocess.run(["age-keygen", "-o", str(f)], check=True, capture_output=True)
    return f, subprocess.run(["age-keygen", "-y", str(f)], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def disk(tmp_path, monkeypatch) -> Path:
    d = tmp_path / "usb"
    d.mkdir()
    monkeypatch.setattr(A, "_volume", lambda p: 2 if "usb" in str(p) else 1)
    return d


def decide(rec: A.Records, key: str | None = None, **to) -> None:
    if key:
        rec.add("key", keys=[key], person="Fixture Owner", reason="for this test")
    if to:
        rec.add("destination", person="Fixture Owner", reason="for this test", **A.check_destination(backups=rec.backups, **to))


def refused(code: str, do, *a, **kw) -> str:
    with pytest.raises(A.Refused) as e:
        do(*a, **kw)
    assert e.value.code == code, str(e.value)
    return str(e.value)


def harm(data: bytes, at: int = -1) -> bytes:
    """One bit is another one. (To write a fixed byte there changes nothing when it is that byte already.)"""
    b = bytearray(data)
    b[at] ^= 1
    return bytes(b)


def kinds(rec: A.Records) -> list[str]:
    return [r["kind"] for r in rec.all()]


class FakeStore:
    """What an S3-compatible store answers, inside this program."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.asked: list[httpx.Request] = []
        self.status: int | None = None
        self.harm = False
        self.transport = httpx.MockTransport(self.answer)

    def answer(self, r: httpx.Request) -> httpx.Response:
        body = r.read()
        self.asked.append(r)
        if self.status:
            return httpx.Response(self.status)
        if r.method == "PUT":
            if r.headers.get("if-none-match") == "*" and r.url.path in self.objects:
                return httpx.Response(412)
            assert hashlib.sha256(body).hexdigest() == r.headers["x-amz-content-sha256"]
            self.objects[r.url.path] = harm(body) if self.harm else body
            return httpx.Response(200)
        got = self.objects.get(r.url.path)
        return httpx.Response(404) if got is None else httpx.Response(200, content=got)


# ---- nothing without a decision ------------------------------------------------------------------------------------------------------
def test_without_a_key_nothing_is_encrypted_and_without_a_destination_nothing_is_sent(tmp_path, disk):
    rec = backup(tmp_path)
    assert "No public key is recorded" in refused("NO_KEY", A.make, rec, env={})
    assert not rec.folder.exists()
    assert "No destination is approved" in refused("NO_DESTINATION", A.send, rec, env=SENDING)
    decide(rec, kind="disk", address=str(disk), region="a drawer", keep_days=30)
    for env in ({}, {A.SWITCH: "0"}, {A.SWITCH: "true"}):
        assert "switched off" in refused("SWITCHED_OFF", A.send, rec, env=env)
        refused("SWITCHED_OFF", A.look, rec, env=env)
    refused("NO_COPY", A.send, rec, env=SENDING)
    rec.add("destination_ended", person="Fixture Owner", reason="for this test")
    refused("NO_DESTINATION", A.send, rec, env=SENDING)
    assert not list(disk.iterdir())


def test_a_private_key_is_never_taken_and_never_repeated():
    private = A.PRIVATE + "1" + "Q" * 58
    for text in (private, private.lower(), f"{KEY}\n{private}"):
        said = refused("PRIVATE_KEY", A.public_keys, text)
        assert private.lower() not in said.lower()
    assert A.public_keys(f"# made for this test\n{KEY}\n") == [KEY]
    for text in ("", KEY[:-1], f"{KEY}\n{KEY}", "ssh-ed25519 AAAA"):
        refused("KEY_INVALID", A.public_keys, text)


def test_what_cannot_be_a_destination(tmp_path, disk):
    rec = backup(tmp_path)
    check = lambda code, **kw: refused(code, A.check_destination, backups=rec.backups, **{**STORE, **kw})  # noqa: E731
    for address in ("http://store.fixture.example/copies", "https://store.fixture.example", "https://name:word@store.fixture.example/copies", "https://127.0.0.1/copies",
                    "https://store.internal/copies", "https://localhost/copies", "https://store.fixture.example/copies?key=1", "https://store.fixture.example/copies/../x"):
        check("ADDRESS_INVALID", address=address)
    for code, kw in (("REGION_MISSING", {"region": ""}), ("KEEP_INVALID", {"keep_days": 0}), ("KIND_UNKNOWN", {"kind": "mail"}),
                     ("DISK_NOT_THERE", {"kind": "disk", "address": str(tmp_path / "not-there")}), ("SAME_DISK", {"kind": "disk", "address": str(tmp_path)})):
        check(code, **kw)
    assert A.check_destination(backups=rec.backups, **STORE)["address"] == STORE["address"]


# ---- a person decides, in a terminal -------------------------------------------------------------------------------------------------
class Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


def command(argv: list[str], env: dict[str, str], answers: list[str] = (), terminal: bool = True, confirms: bool = True) -> tuple[int, str]:
    spec = importlib.util.spec_from_file_location("backup_away_cli", SCRIPTS / "backup_away.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    out, left = (Tty if terminal else io.StringIO)(), list(answers)

    def ask(prompt: str) -> str:
        if prompt == "> ":  # the line that has to be typed exactly
            return out.getvalue().strip().splitlines()[-1].strip() if confirms else "yes"
        return left.pop(0)

    code = cli.main(argv, {"stdin": Tty() if terminal else io.StringIO(), "stdout": out, "environ": env, "input_fn": ask})
    return code, out.getvalue()


def test_only_a_person_in_a_terminal_decides(tmp_path, disk):
    rec = backup(tmp_path)
    env, who = {A.DIR_ENV: str(rec.backups)}, ["Fixture Owner", "for this test"]
    public = tmp_path / "public.txt"
    public.write_text(KEY + "\n", encoding="utf-8")
    to = ["disk", str(disk), "a drawer", "30"]
    for argv in (["key", str(public)], ["destination"], ["stop"]):
        assert "AGENT_OR_CI_SESSION" in command(argv, env | {"CLAUDECODE": "1"}, to + who)[1]
        assert "INTERACTIVE_TERMINAL_REQUIRED" in command(argv, env, to + who, terminal=False)[1]
    code, said = command(["destination"], env, to + who, confirms=False)
    assert code == 3 and "CONFIRMATION_MISMATCH" in said
    code, said = command(["key", str(public)], env, ["Owner", "for this test"])
    assert code == 3 and "FULL_NAME_REQUIRED" in said
    assert rec.all() == []
    assert command(["key", str(public)], env, who)[0] == 0
    assert command(["destination"], env, to + who)[0] == 0
    code, said = command(["status"], env)
    assert code == 0 and "approved by Fixture Owner" in said and "switched off" in said and "No encrypted copy" in said
    assert rec.destination()["person"] == "Fixture Owner" and rec.destination()["reason"] == "for this test"
    code, said = command(["send"], env)
    assert code == 3 and "SWITCHED_OFF" in said
    assert command(["stop"], env, who)[0] == 0
    assert rec.destination() is None and kinds(rec) == ["key", "destination", "destination_ended"] and not list(disk.iterdir())


def test_records_that_were_changed_stop_everything(tmp_path):
    rec = backup(tmp_path)
    decide(rec, KEY, **STORE)
    rec.add("destination_ended", person="Fixture Owner", reason="for this test")
    whole = rec.path.read_bytes()
    lines = whole.splitlines(keepends=True)
    for harmed in (whole.replace(b"copies", b"others"), lines[0] + lines[2], whole[:-20] + b"\n"):
        rec.path.write_bytes(harmed)
        refused("RECORDS_CHANGED", A.send, rec, env=SENDING)
        refused("RECORDS_CHANGED", rec.add, "key", keys=[KEY], person="x", reason="y")
        assert rec.path.read_bytes() == harmed  # nothing is repaired in silence
        assert "were changed" in A.summary(rec.backups, {})["problem"]
    rec.path.write_bytes(whole)
    assert len(rec.all()) == 3


# ---- encrypt, send, read back ----------------------------------------------------------------------------------------------------------
def test_a_copy_is_encrypted_sent_and_compared_and_the_backup_stays_as_it_was(tmp_path, pair, disk):
    rec = backup(tmp_path)
    seen = lambda: {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in rec.backups.rglob("*") if p.is_file()}  # noqa: E731
    before = seen()
    decide(rec, pair[1], kind="disk", address=str(disk), region="a drawer", keep_days=30)
    c = A.make(rec, env={})
    file = rec.folder / f"{NAME}.tar.age"
    data = file.read_bytes()
    assert data.startswith(b"age-encryption.org/v1\n") and b"synthetic rows" not in data and b"brain_nexus.dump" not in data
    assert (c["sha256"], c["bytes"], c["revision"]) == (hashlib.sha256(data).hexdigest(), len(data), "0112_restore_holds")
    assert {h["file"] for h in c["holds"]} == {"brain_nexus.dump", "expected_status.json", "SHA256SUMS"}
    refused("ALREADY_MADE", A.make, rec, env={})
    s = A.send(rec, env=SENDING)
    assert (disk / file.name).read_bytes() == data and [p.name for p in disk.iterdir()] == [file.name]
    days = datetime.fromisoformat(s["keep_until"]) - datetime.now(timezone.utc)
    assert timedelta(days=29, hours=23) < days <= timedelta(days=30)
    refused("ALREADY_SENT", A.send, rec, env=SENDING)
    assert [x["found"] for x in A.look(rec, env=SENDING)] == [True]
    (disk / file.name).write_bytes(harm(data))
    assert [x["found"] for x in A.look(rec, env=SENDING)] == [False]
    assert seen() == before
    assert pair[0].read_text().splitlines()[-1] not in rec.path.read_text()


def test_a_damaged_backup_a_changed_copy_and_another_disk_are_refused(tmp_path, pair, disk, monkeypatch):
    rec = backup(tmp_path)
    decide(rec, pair[1], kind="disk", address=str(disk), region="a drawer", keep_days=30)
    dump = rec.backups / NAME / "brain_nexus.dump"
    good = dump.read_bytes()
    dump.write_bytes(good + b"x")
    refused("BACKUP_DAMAGED", A.make, rec, env={})
    dump.write_bytes(good)
    monkeypatch.setattr(A, "MOST_BYTES", 1000)
    refused("TOO_LARGE", A.make, rec, env={})
    monkeypatch.undo()
    monkeypatch.setattr(A, "_volume", lambda p: 2 if "usb" in str(p) else 1)
    refused("ENCRYPTION_FAILED", A.make, rec, env={A.AGE_ENV: sys.executable})
    assert not list(rec.folder.glob(f"{NAME}*"))
    A.make(rec, env={})
    file = rec.folder / f"{NAME}.tar.age"
    data = file.read_bytes()
    file.write_bytes(harm(data))
    refused("COPY_CHANGED", A.send, rec, env=SENDING)
    file.write_bytes(data)
    (disk / file.name).write_bytes(b"somebody else's file")
    refused("ALREADY_THERE", A.send, rec, env=SENDING)
    assert (disk / file.name).read_bytes() == b"somebody else's file"
    monkeypatch.setattr(A, "_volume", lambda p: 1)
    refused("ANOTHER_DISK", A.send, rec, env=SENDING)
    assert kinds(rec) == ["key", "destination", "copy"]


def test_a_store_gets_each_copy_once_and_its_access_is_never_shown(tmp_path, pair):
    rec, store = backup(tmp_path), FakeStore()
    decide(rec, pair[1], **STORE)
    A.make(rec, env={})
    refused("NO_ACCESS", A.send, rec, env=SENDING, transport=store.transport)
    access = tmp_path / "access.txt"
    access.write_text("access_key_id=FIXTUREID\n", encoding="utf-8")
    env = SENDING | {A.KEY_FILE: str(access)}
    assert "FIXTUREID" not in refused("NO_ACCESS", A.send, rec, env=env, transport=store.transport)
    access.write_text("access_key_id=FIXTUREID\nsecret_access_key=fixture-word\n", encoding="utf-8")
    assert store.asked == []
    store.status = 403
    assert "fixture-word" not in refused("STORE_REFUSED", A.send, rec, env=env, transport=store.transport)
    store.status, store.harm = None, True
    refused("NOT_THE_SAME", A.send, rec, env=env, transport=store.transport)
    assert kinds(rec) == ["key", "destination", "copy"]  # none of these counts as sent
    store.harm = False
    store.objects.clear()
    A.send(rec, env=env, transport=store.transport)
    path = f"/copies/{NAME}.tar.age"
    assert store.objects == {path: (rec.folder / f"{NAME}.tar.age").read_bytes()}
    assert {r.url.host for r in store.asked} == {"store.fixture.example"} and {r.method for r in store.asked} == {"PUT", "GET"}
    assert all("fixture-word" not in str(r.headers) for r in store.asked)
    assert [x["found"] for x in A.look(rec, env=env, transport=store.transport)] == [True]
    store.objects.clear()
    assert [x["found"] for x in A.look(rec, env=env, transport=store.transport)] == [False]
    assert "FIXTUREID" not in rec.path.read_text() and "fixture-word" not in json.dumps(A.summary(rec.backups, env))


def test_a_sending_that_was_cut_off_before_its_record_is_recorded_and_not_sent_again(tmp_path, pair, disk):
    rec = backup(tmp_path)
    decide(rec, pair[1], kind="disk", address=str(disk), region="a drawer", keep_days=30)
    A.make(rec, env={})
    shutil.copy(rec.folder / f"{NAME}.tar.age", disk)
    at = (disk / f"{NAME}.tar.age").stat().st_mtime_ns
    A.send(rec, env=SENDING)
    assert kinds(rec)[-1] == "sent" and (disk / f"{NAME}.tar.age").stat().st_mtime_ns == at


# ---- back again ------------------------------------------------------------------------------------------------------------------------
def test_one_changed_bit_anywhere_and_a_copy_cut_short_are_never_opened(tmp_path, pair):
    rec = backup(tmp_path, body=bytes(200_000))
    decide(rec, pair[1])
    A.make(rec, env={})
    data = (rec.folder / f"{NAME}.tar.age").read_bytes()
    file = tmp_path / f"{NAME}.tar.age"

    def opened(n: int, content: bytes) -> Path:
        file.write_bytes(content)
        (into := tmp_path / f"into-{n}").mkdir()
        return A.unpack(file, pair[0], into, env={})

    assert (opened(0, data) / "brain_nexus.dump").read_bytes() == b"PGDMP" + bytes(200_000)
    places = [-1, -2, -16, -17, -5000, 60, 300, 70_000, 140_000, len(data) // 2]
    for n, at in enumerate(places, 1):
        refused("NOT_OPENED", opened, n, harm(data, at))
    for n, cut in enumerate((1, 16, 5000, len(data) // 2), 100):
        refused("NOT_OPENED", opened, n, data[:-cut])


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker CLI required for the restore")
def test_an_encrypted_copy_comes_back_whole(admin_engine, settings, dump_dir, pair, disk, tmp_path, monkeypatch, capsys):  # noqa: F811
    d, tenant = dump_dir
    rv = _load()
    status = _status(admin_engine, rv, {settings.audit_key_id: settings.audit_hmac_key})
    home = tmp_path / "backups" / NAME
    home.parent.mkdir()
    shutil.move(d, home)
    (home / rv.STATUS_FILE).write_text(json.dumps(status, default=str), encoding="utf-8")
    with (home / "SHA256SUMS").open("a", encoding="utf-8") as f:
        f.write(f"{hashlib.sha256((home / rv.STATUS_FILE).read_bytes()).hexdigest()}  ./{rv.STATUS_FILE}\n")
    (home.parent / "LATEST").write_text(NAME, encoding="ascii")
    rec = A.Records(home.parent)
    decide(rec, pair[1], kind="disk", address=str(disk), region="a drawer", keep_days=30)
    A.make(rec, env={})
    A.send(rec, env=SENDING)
    copy, opened = disk / f"{NAME}.tar.age", tmp_path / "opened"
    opened.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(opened))
    monkeypatch.setenv(A.DIR_ENV, str(home.parent))
    monkeypatch.setenv("BN_PROTO_AUDIT_HMAC_KEY", settings.audit_hmac_key.hex())
    monkeypatch.setenv("BN_PROTO_AUDIT_KEY_ID", settings.audit_key_id)

    other = tmp_path / "other-key.txt"
    subprocess.run(["age-keygen", "-o", str(other)], check=True, capture_output=True)
    assert rv.main(["--encrypted", str(copy), "--identity", str(other), "--record"]) == 1
    assert "could not be opened" in capsys.readouterr().err and kinds(rec)[-1] == "sent"

    rc = rv.main(["--encrypted", str(copy), "--identity", str(pair[0]), "--record", "--json"])
    report = json.loads(capsys.readouterr().out)
    # other tests may leave chains that were harmed on purpose: the copy judges each as the source does, and nothing else differs
    harmed = {t for t, c in status["audit_chains"].items() if not c["valid"]}
    assert tenant not in harmed and all(any(p.startswith(f"audit chain {t}:") for t in harmed) for p in report["problems"]), report["problems"]
    assert rc == (2 if harmed else 0)
    assert report["compared"] == {"tables": len(status["tables"]), "rows": sum(t["rows"] for t in status["tables"].values())}
    assert report["audit_chains"][tenant]["rows"] == 3 and report["audit_chains"][tenant]["mode"] == "hmac"
    assert rec.copies()[0]["returned_ok"] is (rc == 0) and rec.copies()[0]["returned_at"]
    assert not list(opened.iterdir())  # what was opened is gone again

    monkeypatch.setenv(A.DIR_ENV, str(tmp_path / "a new computer"))  # the records are lost, the copy and the key are enough
    assert rv.main(["--encrypted", str(copy), "--identity", str(pair[0]), "--record", "--json"]) == rc
    said = capsys.readouterr()
    assert "the result is not kept" in said.err and json.loads(said.out)["compared"] == report["compared"] and len(kinds(rec)) == 5
    monkeypatch.setenv(A.DIR_ENV, str(home.parent))

    copy.write_bytes(harm(copy.read_bytes()))
    assert rv.main(["--encrypted", str(copy), "--identity", str(pair[0])]) == 1
    assert rv.main(["--encrypted", str(copy), "--identity", str(pair[0]), "--record"]) == 1
    assert not list(opened.iterdir())


# ---- what the Guardian says --------------------------------------------------------------------------------------------------------------
def test_the_answer_about_the_copy_elsewhere(tmp_path):
    rec = backup(tmp_path)
    env = {A.DIR_ENV: str(rec.backups)}
    now = datetime(2026, 12, 28, 6, tzinfo=timezone.utc)
    said = lambda at=now: (lambda x: (x["state"], x["text"]))(BK.judge(BK.read(at, env), at)["backup_away"])  # noqa: E731
    assert said() == ("warning", "The newest backup lies on this computer only.")
    decide(rec, KEY, **STORE)
    rec.add("copy", name=NAME, sha256="0" * 64, bytes=10, holds=[], revision=None, keys=[KEY])
    assert said()[0] == "warning"  # made, but still here only
    rec.add("sent", name=NAME, destination=rec.destination()["n"], sha256="0" * 64, bytes=10, keep_until="2027-03-28T00:00:00Z")
    assert said()[0] == "warning" and "Nobody has opened" in said()[1]
    rec.add("returned", name=NAME, ok=False)
    assert said()[0] == "critical"
    rec.add("returned", name=NAME, ok=True)
    assert said()[0] == "ok"
    assert said(now + timedelta(days=9))[0] == "warning"
    rec.add("looked", name=NAME, found=False)
    assert said()[0] == "critical" and "not found again" in said()[1]
    rec.path.write_bytes(rec.path.read_bytes().replace(b"copies", b"others"))
    assert said()[0] == "critical" and "changed or damaged" in said()[1]

"""An encrypted copy of a backup away from this computer (Mission 45, owner's directive of 28 December; TR21-05, T081).

It extends the backup of ``./dev.sh sandbox backup``; on a server ``infra/deploy/backup/backup.example.sh`` does the same with the same
format. The backups themselves are only read. What this keeps lies in a folder of its own beside them (``<backups>-away``), outside the
database, because a restored database would no longer know its newest copies:

* ``records.jsonl``: who recorded the public key, who approved which destination and when, every copy with its checksum, size and content,
  every sending and every look at it. Lines are only added, and each names the checksum of the line before.
* ``<time>.tar.age``: the encrypted copies.

Rules:

* The format is age v1 (X25519, ChaCha20-Poly1305), written by the ``age`` program. This computer only knows the PUBLIC key, so it cannot
  read a copy again. A private key is refused wherever it is offered.
* Without a recorded key nothing is encrypted. Without an approved destination, or with the switch off, nothing is sent.
* A copy is read back and compared after it was sent. Nothing is ever overwritten, and nothing is deleted here: how long a copy is kept
  is a date for the person who keeps the destination.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import quote, urlsplit

from brain_nexus.infra import deploy_safety

SWITCH, KEY_FILE, DIR_ENV, AGE_ENV = "BN_BACKUP_AWAY_SEND", "BN_BACKUP_AWAY_S3_FILE", "BN_BACKUP_DIR", "BN_AGE_PROGRAM"
ACCESS = ("access_key_id", "secret_access_key")
NAME = re.compile(r"^[0-9]{8}T[0-9]{6}Z$")
PUBLIC = re.compile(r"^age1[02-9ac-hj-np-z]{58}$")
PRIVATE = "AGE-SECRET-KEY-"
BUCKET = re.compile(r"^[a-z0-9][a-z0-9.-]{1,62}$")
MOST_KEYS, MOST_BYTES, ROOM = 3, 5 * 10**9, 5 * 10**9  # one sending to an S3 store holds at most 5 GB; what stays free on this disk
MOST_DAYS = 3650
CHUNK = 1024 * 1024


class Refused(RuntimeError):
    """Nothing was encrypted or sent. ``code`` for the program, the text for the person."""

    def __init__(self, code: str, text: str):
        super().__init__(text)
        self.code = code


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _z(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash(f: BinaryIO) -> str:
    h = hashlib.sha256()
    while chunk := f.read(CHUNK):
        h.update(chunk)
    return h.hexdigest()


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return _hash(f)


def folder(backups: str | Path) -> Path:
    b = Path(backups)
    return b.with_name(b.name + "-away")


# ---- the records ---------------------------------------------------------------------------------------------------------------------
class Records:
    """``records.jsonl``. A line that was changed or taken out in the middle is found, and then nothing is sent any more."""

    def __init__(self, backups: str | Path):
        self.backups, self.folder = Path(backups), folder(backups)
        self.path = self.folder / "records.jsonl"

    def all(self) -> list[dict[str, Any]]:
        try:
            lines = self.path.read_bytes().splitlines()
        except FileNotFoundError:
            return []
        out, before = [], ""
        for i, line in enumerate(lines, 1):
            try:
                r = json.loads(line)
                fits = isinstance(r, dict) and (r["n"], r["before"]) == (i, before)
            except (ValueError, KeyError):
                fits = False
            if not fits:
                raise Refused("RECORDS_CHANGED", f"The records of the copies were changed or damaged at line {i} ({self.path}). Nothing is encrypted or sent until a person has looked at them.")
            before = hashlib.sha256(line).hexdigest()
            out.append(r)
        return out

    def add(self, kind: str, **body: Any) -> dict[str, Any]:
        self.folder.mkdir(parents=True, exist_ok=True)
        lock = self.folder / "records.lock"
        for _ in range(100):
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except (FileExistsError, PermissionError):  # Windows says "permission" while the other one removes it
                time.sleep(0.05)
        else:
            raise Refused("RECORDS_BUSY", f"Another command is writing the records. If none runs, remove {lock} and try again.")
        try:
            have = self.all()
            before = hashlib.sha256(self.path.read_bytes().splitlines()[-1]).hexdigest() if have else ""
            r = {"n": len(have) + 1, "at": _z(now_utc()), "kind": kind, **body, "before": before}
            with self.path.open("ab") as f:
                f.write(json.dumps(r, ensure_ascii=False, sort_keys=True).encode() + b"\n")
                f.flush()
                os.fsync(f.fileno())
            return r
        finally:
            lock.unlink(missing_ok=True)

    # what counts now
    def key(self) -> dict[str, Any] | None:
        return next((r for r in reversed(self.all()) if r["kind"] == "key"), None)

    def destination(self) -> dict[str, Any] | None:
        last = next((r for r in reversed(self.all()) if r["kind"] in ("destination", "destination_ended")), None)
        return last if last and last["kind"] == "destination" else None

    def copies(self) -> list[dict[str, Any]]:
        """Newest first, each with what happened to it since."""
        got: dict[str, dict[str, Any]] = {}
        for r in self.all():
            if r["kind"] == "copy":
                got[r["name"]] = {**{k: r[k] for k in ("name", "sha256", "bytes", "holds", "revision")}, "made_at": r["at"], "sent_at": None, "sent_to": None, "keep_until": None,
                                  "looked_at": None, "found": None, "returned_at": None, "returned_ok": None}
            elif (c := got.get(r.get("name", ""))) is not None:
                if r["kind"] == "sent":
                    c.update(sent_at=r["at"], sent_to=r["destination"], keep_until=r["keep_until"], looked_at=r["at"], found=True)
                elif r["kind"] == "looked":
                    c.update(looked_at=r["at"], found=r["found"])
                elif r["kind"] == "returned":
                    c.update(returned_at=r["at"], returned_ok=r["ok"])
        return sorted(got.values(), key=lambda c: c["name"], reverse=True)


# ---- what a person decides (scripts/backup_away.py asks and confirms) --------------------------------------------------------------------
def public_keys(text: str) -> list[str]:
    """The public keys in a file of ``age-keygen``-style lines. A private key is refused, and never repeated in the refusal."""
    if PRIVATE in text.upper():
        raise Refused("PRIVATE_KEY", "This holds a PRIVATE key. It must never be on this computer or in this program. Nothing was recorded. Give only the line that begins with age1.")
    keys = [x for line in text.splitlines() if (x := line.strip()) and not x.startswith("#")]
    if not 1 <= len(keys) <= MOST_KEYS or len(set(keys)) != len(keys) or not all(PUBLIC.match(k) for k in keys):
        raise Refused("KEY_INVALID", f"Give one to {MOST_KEYS} different public keys, one on each line. Each begins with age1 and has 62 characters.")
    return keys


def _volume(path: Path) -> int:
    return path.stat().st_dev


def check_destination(kind: str, address: str, region: str, keep_days: int, backups: Path) -> dict[str, Any]:
    """The destination as it is recorded, or why it cannot be one. Nothing is contacted."""
    if not 1 <= keep_days <= MOST_DAYS:
        raise Refused("KEEP_INVALID", f"How long a copy is kept: 1 to {MOST_DAYS} days.")
    if not 2 <= len(region.strip()) <= 80:
        raise Refused("REGION_MISSING", "Say where the copies lie: the region of the store, or the place where the disk is kept.")
    if kind == "disk":
        p = Path(address)
        if not p.is_absolute() or not p.is_dir():
            raise Refused("DISK_NOT_THERE", "This folder is not there. Connect the disk and give the full path of a folder on it.")
        if _volume(p) == _volume(backups):
            raise Refused("SAME_DISK", "This folder is on the same disk as the backups. A copy there is lost together with them.")
        return {"destination_kind": kind, "address": str(p.resolve()), "region": region.strip(), "keep_days": keep_days, "volume": _volume(p) if os.name == "nt" else None}
    if kind == "s3":
        u = urlsplit(address)
        bucket, _, prefix = u.path.strip("/").partition("/")
        host = u.hostname or ""
        if (u.scheme != "https" or not host or u.username or u.password or u.query or u.fragment or not BUCKET.match(bucket) or "." not in host
                or re.fullmatch(r"[0-9.]+|.*:.*|.*\.(local|localhost|internal)", host) or prefix and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,100}", prefix) or ".." in prefix):
            raise Refused("ADDRESS_INVALID", "Give the address as https://<host of the store>/<bucket>, without a user name or a key in it.")
        if not re.fullmatch(r"[a-z0-9-]{2,40}", region.strip()):
            raise Refused("REGION_MISSING", "Give the region as the store writes it, for example eu-central-1.")
        return {"destination_kind": kind, "address": address.rstrip("/"), "region": region.strip(), "keep_days": keep_days, "volume": None}
    raise Refused("KIND_UNKNOWN", 'The kind of the destination is "disk" or "s3".')


# ---- encrypt -------------------------------------------------------------------------------------------------------------------------
def age_program(env: dict[str, str] | os._Environ | None = None) -> str:
    e = os.environ if env is None else env
    links = Path(e.get("LOCALAPPDATA") or "/nowhere") / "Microsoft" / "WinGet" / "Links" / "age.exe"
    found = e.get(AGE_ENV) or shutil.which("age") or (str(links) if links.is_file() else None)
    if not found:
        raise Refused("AGE_MISSING", "The program age is not installed (Windows: winget install FiloSottile.age). It writes the encrypted format.")
    return found


def make(rec: Records, name: str | None = None, *, env: dict[str, str] | None = None) -> dict[str, Any]:
    """Encrypt one finished backup, the newest when none is named. Its files go straight into the encryption; no readable copy is written."""
    key = rec.key()
    if key is None:
        raise Refused("NO_KEY", "No public key is recorded, so nothing is encrypted. A person records it: ./dev.sh sandbox away key FILE")
    if name is None:
        try:
            name = (rec.backups / "LATEST").read_text(encoding="ascii")[:64].strip()
        except OSError:
            raise Refused("NO_BACKUP", "There is no finished backup yet: ./dev.sh sandbox backup") from None
    if not NAME.match(name):
        raise Refused("NO_BACKUP", "A backup is named by its time, for example 20261228T010203Z.")
    age, out = age_program(env), rec.folder / f"{name}.tar.age"
    if out.exists() or any(c["name"] == name for c in rec.copies()):
        raise Refused("ALREADY_MADE", f"The backup {name} has an encrypted copy already.")
    try:
        b = deploy_safety.verify_backup_dir(rec.backups / name)
    except deploy_safety.BackupRefused as e:
        raise Refused("BACKUP_DAMAGED", f"The backup is not complete, so it is not copied: {e}") from None
    files = sorted(b.listed) + ["SHA256SUMS"]
    holds = [{"file": f, "bytes": (rec.backups / name / f).stat().st_size} for f in files]
    size = sum(h["bytes"] for h in holds)
    if size > MOST_BYTES:
        raise Refused("TOO_LARGE", f"The backup has {size / 10**9:.1f} GB; one copy holds at most {MOST_BYTES / 10**9:.0f} GB.")
    rec.folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(rec.folder).free < size + ROOM:
        raise Refused("NO_ROOM", f"The copy needs {size / 10**9:.1f} GB, and {ROOM / 10**9:.0f} GB have to stay free on this disk.")
    part = out.with_suffix(".part")
    part.unlink(missing_ok=True)  # the rest of an attempt that stopped
    try:
        p = subprocess.Popen([age, *(x for k in key["keys"] for x in ("-r", k)), "-o", str(part)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert p.stdin is not None and p.stderr is not None
        broken = False
        try:
            with tarfile.open(fileobj=p.stdin, mode="w|", bufsize=CHUNK) as tar:
                for f in files:
                    tar.add(rec.backups / name / f, arcname=f"{name}/{f}", recursive=False)
            p.stdin.close()
        except (BrokenPipeError, OSError):
            broken = True
        said = p.stderr.read().decode(errors="replace")
        if p.wait() != 0 or broken:
            raise Refused("ENCRYPTION_FAILED", f"The program age stopped: {said.strip()[:300] or 'without a word'}")
        with part.open("rb") as f:
            if f.read(22) != b"age-encryption.org/v1\n":
                raise Refused("ENCRYPTION_FAILED", "What the program wrote is not the encrypted format. It was removed.")
        digest, n = sha256(part), part.stat().st_size
        os.rename(part, out)
    finally:
        part.unlink(missing_ok=True)
    return rec.add("copy", name=name, sha256=digest, bytes=n, holds=holds, revision=_revision(rec.backups / name), keys=key["keys"])


def _revision(directory: Path) -> str | None:
    """From the count of rows that is written with the dump; ``None``: the backup is older than that."""
    try:
        return str(json.loads((directory / "expected_status.json").read_bytes())["revision"])[:80]
    except (OSError, ValueError, KeyError, TypeError):
        return None


# ---- send and look -------------------------------------------------------------------------------------------------------------------
class Disk:
    def __init__(self, d: dict[str, Any], backups: Path):
        self.root = Path(d["address"])
        if not self.root.is_dir():
            raise Refused("DISK_NOT_THERE", f"The approved disk is not connected ({self.root}). Nothing was sent.")
        if _volume(self.root) == _volume(backups) or d.get("volume") is not None and _volume(self.root) != d["volume"]:
            raise Refused("ANOTHER_DISK", f"At {self.root} is not the disk that was approved. Nothing was sent.")

    def put(self, name: str, path: Path, digest: str) -> None:
        part, out = self.root / f"{name}.part", self.root / name
        part.unlink(missing_ok=True)
        try:
            with path.open("rb") as a, part.open("xb") as b:
                shutil.copyfileobj(a, b, CHUNK)
                b.flush()
                os.fsync(b.fileno())
            if out.exists():
                raise Refused("ALREADY_THERE", f"{out} exists already. It was not overwritten.")
            os.rename(part, out)
        except OSError as e:
            raise Refused("DISK_FAILED", f"The disk did not take the copy: {type(e).__name__}. Nothing counts as sent.") from None
        finally:
            part.unlink(missing_ok=True)

    def digest(self, name: str) -> str | None:
        try:
            return sha256(self.root / name)
        except FileNotFoundError:
            return None


class Store:
    """An S3-compatible store: one signed PUT that never replaces an object, and a full read back. No list and no delete."""

    def __init__(self, d: dict[str, Any], env: dict[str, str] | os._Environ, transport: Any = None):
        import httpx

        self.d, self.keys = d, self._access(env.get(KEY_FILE))
        self.http = httpx.Client(transport=transport, timeout=httpx.Timeout(60, write=300, read=300), follow_redirects=False)

    @staticmethod
    def _access(path: str | None) -> dict[str, str]:
        """The two lines of the file outside the repository. Its content is never printed, also not in a refusal."""
        got: dict[str, str] = {}
        try:
            for line in Path(path).read_text(encoding="utf-8").splitlines() if path else []:
                k, _, v = line.partition("=")
                got[k.strip().lower()] = v.strip()
        except (OSError, UnicodeDecodeError):
            got = {}
        if not all(got.get(k) for k in ACCESS):
            raise Refused("NO_ACCESS", f"The access to the store is missing: {KEY_FILE} names a file outside the repository with the lines {ACCESS[0]}=... and {ACCESS[1]}=...")
        return got

    def _send(self, method: str, name: str, digest: str, content: Any = None, extra: dict[str, str] | None = None) -> Any:
        import httpx

        from brain_nexus.media.s3_store import sigv4_headers

        url = f"{self.d['address']}/{quote(name)}"
        h = sigv4_headers(method=method, url=url, region=self.d["region"], access_key_id=self.keys[ACCESS[0]], secret_access_key=self.keys[ACCESS[1]], payload_sha256=digest, now=now_utc(), extra=extra)
        try:
            return self.http.send(self.http.build_request(method, url, content=content, headers=h), stream=True)
        except httpx.HTTPError as e:
            raise Refused("STORE_NOT_REACHED", f"The store did not answer: {type(e).__name__}. The copy does not count as sent.") from None

    def put(self, name: str, path: Path, digest: str) -> None:
        with path.open("rb") as f:
            r = self._send("PUT", name, digest, f, {"content-type": "application/octet-stream", "content-length": str(path.stat().st_size), "if-none-match": "*"})
        r.close()
        if r.status_code in (409, 412):
            raise Refused("ALREADY_THERE", f"The store has {name} already. It was not overwritten.")
        if r.status_code not in (200, 201):
            raise Refused("STORE_REFUSED", f"The store refused the copy (answer {r.status_code}).")

    def digest(self, name: str) -> str | None:
        import httpx

        r = self._send("GET", name, hashlib.sha256(b"").hexdigest())
        try:
            if r.status_code == 404:
                return None
            if r.status_code != 200:
                raise Refused("STORE_REFUSED", f"The store refused to show the copy (answer {r.status_code}).")
            h = hashlib.sha256()
            for chunk in r.iter_bytes(CHUNK):
                h.update(chunk)
            return h.hexdigest()
        except httpx.HTTPError as e:
            raise Refused("STORE_NOT_REACHED", f"The store stopped while the copy was read back: {type(e).__name__}.") from None
        finally:
            r.close()


def _open(rec: Records, env: dict[str, str] | os._Environ, transport: Any) -> tuple[dict[str, Any], Disk | Store]:
    d = rec.destination()
    if d is None:
        raise Refused("NO_DESTINATION", "No destination is approved, so nothing is sent. A person approves one: ./dev.sh sandbox away destination")
    if env.get(SWITCH) != "1":
        raise Refused("SWITCHED_OFF", f"Sending is switched off. The person who approved the destination sets {SWITCH}=1.")
    return d, Disk(d, rec.backups) if d["destination_kind"] == "disk" else Store(d, env, transport)


def send(rec: Records, name: str | None = None, *, env: dict[str, str] | None = None, transport: Any = None) -> dict[str, Any]:
    e = os.environ if env is None else env
    d, to = _open(rec, e, transport)
    copies = rec.copies()
    c = next((c for c in copies if name in (None, c["name"])), None)
    if c is None:
        raise Refused("NO_COPY", "There is no encrypted copy to send: ./dev.sh sandbox away make")
    if c["sent_at"] and c["sent_to"] == d["n"]:
        raise Refused("ALREADY_SENT", f"The copy {c['name']} was sent on {c['sent_at'][:10]} already.")
    file = f"{c['name']}.tar.age"
    path = rec.folder / file
    if not path.is_file() or sha256(path) != c["sha256"]:
        raise Refused("COPY_CHANGED", f"The encrypted file {path} is missing or was changed since it was made. It is not sent.")
    try:
        to.put(file, path, c["sha256"])
    except Refused as why:
        if why.code != "ALREADY_THERE" or to.digest(file) != c["sha256"]:  # an earlier sending that nobody recorded is no second one
            raise
    if to.digest(file) != c["sha256"]:
        raise Refused("NOT_THE_SAME", "What came back from the destination is not what was sent. The copy does not count as sent; look at the destination.")
    return rec.add("sent", name=c["name"], destination=d["n"], sha256=c["sha256"], bytes=c["bytes"], keep_until=_z(now_utc() + timedelta(days=d["keep_days"])))


def look(rec: Records, *, env: dict[str, str] | None = None, transport: Any = None) -> list[dict[str, Any]]:
    """Read every copy at the approved destination again and compare it with its record."""
    d, at = _open(rec, os.environ if env is None else env, transport)
    return [rec.add("looked", name=c["name"], found=at.digest(f"{c['name']}.tar.age") == c["sha256"]) for c in rec.copies() if c["sent_to"] == d["n"]]


# ---- back again (scripts/restore_verify.py --encrypted) -----------------------------------------------------------------------------------
def _members(tar: tarfile.TarFile, name: str) -> Iterator[tarfile.TarInfo]:
    for m in tar:
        folder_, _, file = m.name.partition("/")
        if not m.isreg() or folder_ != name or not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", file) or file in (".", ".."):
            raise Refused("COPY_UNKNOWN", "The copy holds something that no backup of this program has. It was not opened.")
        yield m


def unpack(file: Path, identity: Path, into: Path, *, env: dict[str, str] | None = None, run: Callable[..., Any] = subprocess.Popen) -> Path:
    """Decrypt one copy into the empty folder ``into``, with the private key the owner brings for this one command. The program asks for
    its passphrase itself when it has one. Returns the folder of the backup; ``verify_backup_dir`` then reads its checksums."""
    name = file.name.removesuffix(".tar.age")
    if not file.is_file() or not NAME.match(name) or name == file.name:
        raise Refused("NO_COPY", "Give the encrypted file, for example 20261228T010203Z.tar.age.")
    if not identity.is_file():
        raise Refused("NO_IDENTITY", "Give the file with the private key. Its owner brings it for this one command.")
    p = run([age_program(env), "-d", "-i", str(identity), str(file)], stdout=subprocess.PIPE)
    assert p.stdout is not None
    try:
        with tarfile.open(fileobj=p.stdout, mode="r|", bufsize=CHUNK) as tar:
            for m in _members(tar, name):
                tar.extract(m, into, filter="data")
        while p.stdout.read(CHUNK):  # the end of the file is authenticated as well
            pass
        ok = p.wait() == 0
    except (tarfile.TarError, OSError, EOFError):
        ok = False
    finally:
        p.stdout.close()
        p.wait()
    if not ok:
        raise Refused("NOT_OPENED", "The copy could not be opened: the key does not fit, or the file was changed.")
    return into / name


# ---- what the page and the Guardian say -----------------------------------------------------------------------------------------------------
def summary(backups: str | Path | None, env: dict[str, str] | os._Environ | None = None) -> dict[str, Any]:
    """For reading only; never the access to a store."""
    e = os.environ if env is None else env
    out: dict[str, Any] = {"key": None, "destination": None, "sending": e.get(SWITCH) == "1", "copies": [], "problem": None}
    if not backups:
        return out
    rec = Records(backups)
    try:
        k, d = rec.key(), rec.destination()
        out["copies"] = rec.copies()
    except (Refused, OSError) as why:
        return {**out, "problem": str(why) if isinstance(why, Refused) else "The records of the copies cannot be read."}
    if k:
        out["key"] = {"keys": k["keys"], "recorded_by": k["person"], "recorded_at": k["at"]}
    if d:
        out["destination"] = {"n": d["n"], "kind": d["destination_kind"], "address": d["address"], "region": d["region"], "keep_days": d["keep_days"], "approved_by": d["person"], "approved_at": d["at"], "reason": d["reason"]}
    return out


__all__ = ["ACCESS", "KEY_FILE", "Records", "Refused", "SWITCH", "age_program", "check_destination", "folder", "look", "make", "public_keys", "send", "sha256", "summary", "unpack"]

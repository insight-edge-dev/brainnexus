"""Off-host copy of the revocation tombstone ledger (Mission 39 lane I; QA501-Q07-03; sandbox, pre-T00).

The local ledger (``revocation.TombstoneLedger``, ``BN_TOMBSTONE_LEDGER_PATH``) lives outside the database backup set
but on the same host. A host loss takes the database AND that file. This module exports the same HMAC-chained records
to an S3-compatible bucket (or, for local development and tests, a directory), so a restore on a new host can prove
that every tombstone ever written is present before the restored database serves traffic.

Object layout (append-only; an existing key is never overwritten)::

    <prefix>/<key_id>/segments/<first:012d>-<last:012d>.jsonl   the ledger records first..last, byte-identical lines
    <prefix>/<key_id>/heads/<last:012d>.json                    checkpoint after that segment (HMAC-signed)

A head names every segment up to ``last`` with its SHA-256, the MAC of record ``last`` and its own ``head_mac``
(HMAC-SHA256 with the audit key, domain-separated from the record MACs). ``verify()`` (fail closed, ``LedgerError``):

* segments are contiguous from 1 and every record chain-verifies (seq, prev, HMAC, key id) across segment borders;
* every head's signature is valid, its ``last_mac`` equals the record MAC at its seq, and every segment it lists
  still exists with the recorded SHA-256 (an edited, replaced or deleted segment is detected);
* the newest head covers the newest segment (a segment written without its head is reported as ``unsealed``; a head
  newer than the last segment means segments were deleted: truncation);
* ``min_seq`` (from the local ledger or the database tombstone count) must be covered: deleting the newest segment
  AND head together is detectable only against such an independent count, or by bucket object lock (WORM), which
  the deployment must enable (docs/operations/DEPLOYMENT.md).

Writes: ``put_new`` refuses an existing key (directory: ``O_EXCL``; S3: HEAD must be 404 and the PUT carries
``If-None-Match: *`` so a store that supports conditional writes refuses a race). Credentials come from environment
variable NAMES, are held as ``SecretStr`` and never logged; a non-loopback endpoint must be https; tests use a
directory or an ``httpx.MockTransport``, never a real service.

Settings::

    BN_TOMBSTONE_OFFHOST_BACKEND          ""/off (default) | dir | s3
    BN_TOMBSTONE_OFFHOST_DIR              dir backend: a directory on ANOTHER volume / host mount (dev: .local/...)
    BN_TOMBSTONE_OFFHOST_PREFIX           key prefix (default "tombstones")
    BN_TOMBSTONE_S3_ENDPOINT, BN_TOMBSTONE_S3_BUCKET, BN_TOMBSTONE_S3_REGION,
    BN_TOMBSTONE_S3_ACCESS_KEY_ID, BN_TOMBSTONE_S3_SECRET_ACCESS_KEY   s3 backend (secrets: secret manager only)
    BN_TOMBSTONE_OFFHOST_EXPORT_ON_WRITE  1 (default when a backend is set) | 0: export right after each local append
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import re
import stat
import xml.etree.ElementTree as ET  # noqa: S405 - parses only ListObjectsV2 responses of the configured store
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

from brain_nexus.memory.revocation import LEDGER_GENESIS, LedgerError, TombstoneLedger, _canon

BACKEND_ENV = "BN_TOMBSTONE_OFFHOST_BACKEND"
DIR_ENV = "BN_TOMBSTONE_OFFHOST_DIR"
PREFIX_ENV = "BN_TOMBSTONE_OFFHOST_PREFIX"
EXPORT_ON_WRITE_ENV = "BN_TOMBSTONE_OFFHOST_EXPORT_ON_WRITE"
S3_ENV = {"endpoint": "BN_TOMBSTONE_S3_ENDPOINT", "bucket": "BN_TOMBSTONE_S3_BUCKET",
          "region": "BN_TOMBSTONE_S3_REGION", "access_key_id": "BN_TOMBSTONE_S3_ACCESS_KEY_ID",
          "secret_access_key": "BN_TOMBSTONE_S3_SECRET_ACCESS_KEY"}
HEAD_VERSION = "m39.tombstone_offhost_head.v1"
_SEG = re.compile(r"^(\d{12})-(\d{12})\.jsonl$")
_HEAD = re.compile(r"^(\d{12})\.json$")
_PREFIX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")
_KEY_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"
MAX_OBJECT = 64 * 1024 * 1024


class ObjectExists(LedgerError):
    """An append-only key already exists (a concurrent writer, or a replay): nothing was overwritten."""


class OffHostStore(Protocol):
    def put_new(self, key: str, data: bytes) -> None: ...
    def get(self, key: str) -> bytes | None: ...
    def list(self, prefix: str) -> list[str]: ...


def _safe_key(key: str) -> str:
    parts = key.split("/")
    if not key or key.startswith("/") or any(p in ("", ".", "..") for p in parts) or "\\" in key:
        raise LedgerError("invalid off-host ledger key")
    return key


class DirectoryStore:
    """Append-only directory backend (development and tests; in a deployment use a mount of another host/volume).
    Files are created with ``O_EXCL`` and made read-only (0444) after an fsync."""

    backend = "dir"

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def __repr__(self) -> str:
        return f"DirectoryStore({str(self.root)!r})"

    def _path(self, key: str) -> Path:
        p = (self.root / _safe_key(key)).resolve()
        if self.root.resolve() not in p.parents:
            raise LedgerError("off-host ledger key escapes the store root")
        return p

    def put_new(self, key: str, data: bytes) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        except FileExistsError:
            raise ObjectExists(f"off-host ledger object exists: {key}") from None
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.chmod(p, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)

    def get(self, key: str) -> bytes | None:
        p = self._path(key)
        try:
            if p.stat().st_size > MAX_OBJECT:
                raise LedgerError(f"off-host ledger object too large: {key}")
            return p.read_bytes()
        except FileNotFoundError:
            return None

    def list(self, prefix: str) -> list[str]:
        base = self._path(prefix.rstrip("/")) if prefix.strip("/") else self.root
        if not base.is_dir():
            return []
        root = self.root.resolve()
        return sorted(p.resolve().relative_to(root).as_posix() for p in base.rglob("*") if p.is_file())


class S3Store:
    """S3-compatible append-only backend (stdlib SigV4 from ``media/s3_store.py`` + the installed httpx)."""

    backend = "s3"

    def __init__(self, cfg: Any, *, transport: Any = None, timeout_s: float = 10.0, clock: Any = None):
        import httpx

        self.cfg = cfg
        self._client = httpx.Client(transport=transport, timeout=timeout_s, follow_redirects=False)
        self._clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))

    def __repr__(self) -> str:  # never expose credentials
        return f"S3Store(endpoint={self.cfg.endpoint!r}, bucket={self.cfg.bucket!r})"

    @classmethod
    def from_env(cls, env: dict[str, str], **kw: Any) -> S3Store:
        from brain_nexus.media.s3_store import S3Config

        missing = [v for k, v in S3_ENV.items() if k != "region" and not env.get(v)]
        if missing:
            raise LedgerError(f"off-host ledger (s3) not configured: missing {missing}")  # names only
        vals = {k: env[v] for k, v in S3_ENV.items() if env.get(v)}
        try:
            return cls(S3Config(prefix="tombstones", **vals), **kw)
        except ValueError as e:
            raise LedgerError(f"off-host ledger (s3) configuration invalid: {type(e).__name__}") from None

    def _req(self, method: str, key: str = "", *, body: bytes = b"", query: str = "",
             extra: dict[str, str] | None = None) -> Any:
        import httpx

        from brain_nexus.media.s3_store import sigv4_headers

        base = f"{self.cfg.endpoint.rstrip('/')}/{self.cfg.bucket}"
        url = f"{base}/{quote(_safe_key(key), safe='/-_.~')}" if key else base
        if query:
            url += "?" + query
        h = sigv4_headers(method=method, url=url, region=self.cfg.region,
                          access_key_id=self.cfg.access_key_id.get_secret_value(),
                          secret_access_key=self.cfg.secret_access_key.get_secret_value(),
                          payload_sha256=hashlib.sha256(body).hexdigest(), now=self._clock(), extra=extra)
        try:
            r = self._client.request(method, url, content=body if body else None, headers=h)
        except httpx.HTTPError as e:
            raise LedgerError(f"off-host ledger store unreachable: {type(e).__name__}") from None
        if r.status_code >= 500 or r.status_code in (400, 401, 403):
            raise LedgerError(f"off-host ledger store refused {method}: HTTP {r.status_code}")
        return r

    def put_new(self, key: str, data: bytes) -> None:
        if self._req("HEAD", key).status_code != 404:
            raise ObjectExists(f"off-host ledger object exists: {key}")
        r = self._req("PUT", key, body=data, extra={"content-type": "application/octet-stream", "if-none-match": "*"})
        if r.status_code in (409, 412):
            raise ObjectExists(f"off-host ledger object exists: {key}")
        if r.status_code not in (200, 201):
            raise LedgerError(f"off-host ledger PUT failed: HTTP {r.status_code}")
        etag = r.headers.get("etag", "").strip('"')
        if etag and len(etag) == 32 and etag != hashlib.md5(data, usedforsecurity=False).hexdigest():
            raise LedgerError("off-host ledger store ETag does not match the uploaded bytes")

    def get(self, key: str) -> bytes | None:
        r = self._req("GET", key)
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise LedgerError(f"off-host ledger GET failed: HTTP {r.status_code}")
        if len(r.content) > MAX_OBJECT:
            raise LedgerError(f"off-host ledger object too large: {key}")
        return r.content

    def list(self, prefix: str) -> list[str]:
        keys: list[str] = []
        token: str | None = None
        for _ in range(10_000):
            q = "list-type=2&prefix=" + quote(prefix, safe="-_.~")
            if token:
                q += "&continuation-token=" + quote(token, safe="-_.~")
            root = ET.fromstring(self._req("GET", query=q).content)  # noqa: S314 - configured store, bounded
            keys += [c.findtext(f"{_NS}Key") or "" for c in root.iter(f"{_NS}Contents")]
            if (root.findtext(f"{_NS}IsTruncated") or "false") != "true":
                break
            token = root.findtext(f"{_NS}NextContinuationToken")
        return sorted(k for k in keys if k)


def store_from_env(env: dict[str, str] | None = None, **kw: Any) -> OffHostStore | None:
    """The configured off-host store, or None when ``BN_TOMBSTONE_OFFHOST_BACKEND`` is unset/off."""
    e = dict(os.environ if env is None else env)
    backend = (e.get(BACKEND_ENV) or "").strip().lower()
    if backend in ("", "off", "none", "0"):
        return None
    if backend == "dir":
        d = (e.get(DIR_ENV) or "").strip()
        if not d:
            raise LedgerError(f"{BACKEND_ENV}=dir needs {DIR_ENV}")
        return DirectoryStore(d)
    if backend == "s3":
        return S3Store.from_env(e, **kw)
    raise LedgerError(f"{BACKEND_ENV} must be dir, s3 or off")


class OffHostLedger:
    """Verified, append-only off-host copy of one ``TombstoneLedger`` (same HMAC key and key id)."""

    def __init__(self, store: OffHostStore, key: bytes, key_id: str, prefix: str = "tombstones"):
        if not key:
            raise LedgerError("off-host ledger needs an HMAC key")
        if not _KEY_ID.match(key_id or "") or not _PREFIX.match(prefix) or ".." in prefix:
            raise LedgerError("off-host ledger key id or prefix invalid")
        self.store, self.key, self.key_id = store, key, key_id
        self.base = f"{prefix.strip('/')}/{key_id}"
        # Reuses the local ledger's record verification (same MAC construction); the path is never read.
        self._verifier = TombstoneLedger(Path(os.devnull), key, key_id)

    def __repr__(self) -> str:
        return f"OffHostLedger(store={self.store!r}, base={self.base!r})"

    @classmethod
    def from_env(cls, key: bytes | None, key_id: str, env: dict[str, str] | None = None, **kw: Any
                 ) -> OffHostLedger | None:
        e = dict(os.environ if env is None else env)
        store = store_from_env(e, **kw)
        if store is None:
            return None
        if not key:
            raise LedgerError("off-host ledger configured but the audit HMAC key is unavailable")
        return cls(store, key, key_id, (e.get(PREFIX_ENV) or "tombstones").strip())

    # -- signing
    def _head_mac(self, head: dict[str, Any]) -> str:
        body = {k: v for k, v in head.items() if k != "head_mac"}
        return hmac.new(self.key, b"bn-offhost-head\x00" + _canon(body), hashlib.sha256).hexdigest()

    # -- reading
    def _layout(self) -> tuple[list[tuple[int, int, str]], list[tuple[int, str]]]:
        segs, heads = [], []
        for k in self.store.list(self.base + "/"):
            rel = k[len(self.base) + 1:] if k.startswith(self.base + "/") else ""
            d, _, name = rel.partition("/")
            if d == "segments" and (m := _SEG.match(name)):
                segs.append((int(m.group(1)), int(m.group(2)), k))
            elif d == "heads" and (m := _HEAD.match(name)):
                heads.append((int(m.group(1)), k))
            else:
                raise LedgerError(f"unexpected object in the off-host ledger: {rel[:80]}")
        return sorted(segs), sorted(heads)

    def verify(self, *, min_seq: int = 0, strict: bool = True) -> dict[str, Any]:
        """Verify everything (see module doc). Returns a report with the verified records. Raises ``LedgerError``.

        ``strict`` (restore, reconcile): records not yet covered by a signed head are refused. ``export`` verifies
        non-strictly so it can seal a segment whose head write was interrupted."""
        segs, heads = self._layout()
        records: list[dict[str, Any]] = []
        digests: dict[str, str] = {}
        prev, expect = LEDGER_GENESIS, 1
        for first, last, key in segs:
            if first != expect or last < first:
                raise LedgerError(f"off-host ledger segments not contiguous at seq {expect}")
            data = self.store.get(key)
            if data is None:
                raise LedgerError(f"off-host ledger segment vanished: {key.rsplit('/', 1)[-1]}")
            digests[key] = hashlib.sha256(data).hexdigest()
            recs = self._verifier.verify_lines(data.decode("utf-8").splitlines(), first_seq=first, prev=prev,
                                               where=f"segment {first:012d} line")
            if len(recs) != last - first + 1:
                raise LedgerError(f"off-host ledger segment {first:012d} holds the wrong record count")
            records += recs
            prev, expect = recs[-1]["mac"], last + 1
        total = len(records)
        newest_head = 0
        for seq, key in heads:
            raw = self.store.get(key)
            try:
                head = json.loads(raw or b"")
            except ValueError:
                raise LedgerError(f"off-host ledger head {seq:012d} is malformed") from None
            if not isinstance(head, dict) or head.get("v") != HEAD_VERSION or head.get("seq") != seq \
                    or head.get("key_id") != self.key_id:
                raise LedgerError(f"off-host ledger head {seq:012d} is malformed")
            if not hmac.compare_digest(self._head_mac(head), str(head.get("head_mac", ""))):
                raise LedgerError(f"off-host ledger head {seq:012d} signature invalid")
            if seq > total:
                raise LedgerError(f"off-host ledger truncated: head {seq:012d} names records that are missing")
            if not hmac.compare_digest(records[seq - 1]["mac"], str(head.get("last_mac", ""))):
                raise LedgerError(f"off-host ledger head {seq:012d} does not match the records")
            for s in head.get("segments") or []:
                if digests.get(str(s.get("key"))) != s.get("sha256"):
                    raise LedgerError(f"off-host ledger segment changed or missing (named by head {seq:012d})")
            newest_head = max(newest_head, seq)
        if strict and total > newest_head:
            raise LedgerError(f"off-host ledger records {newest_head + 1}..{total} are not covered by a signed head "
                              "(interrupted export: run the export again) or the newest head was deleted")
        if total < min_seq:
            raise LedgerError(f"off-host ledger covers {total} records but at least {min_seq} are expected "
                              "(newest objects deleted or export behind)")
        return {"verified": True, "records": records, "entries": [r["entry"] for r in records], "total": total,
                "segments": len(segs), "heads": len(heads), "sealed_through": newest_head,
                "unsealed": total - newest_head}

    def records(self) -> list[dict[str, Any]]:
        return self.verify()["records"]

    def entries(self) -> list[dict[str, Any]]:
        """Same interface as ``TombstoneLedger.entries``: ``revocation.reconcile_after_restore`` accepts either."""
        return self.verify()["entries"]

    # -- writing
    def export(self, local: TombstoneLedger) -> dict[str, Any]:
        """Append the local ledger's records the off-host copy lacks (one segment + one signed head). Idempotent.

        Refuses (``LedgerError``) when the two chains diverge, or when the off-host copy is AHEAD of the local file
        (the local ledger was lost or rolled back: restore it from the off-host copy first, never overwrite)."""
        if local.key_id != self.key_id:
            raise LedgerError("local and off-host ledgers use different key ids")
        loc = local.records()
        rep = self.verify(strict=False)
        remote = rep["records"]
        if len(remote) > len(loc):
            raise LedgerError(f"off-host ledger is ahead of the local ledger ({len(remote)} > {len(loc)} records)")
        for i, r in enumerate(remote):
            if r["mac"] != loc[i]["mac"]:
                raise LedgerError(f"local and off-host ledgers diverge at seq {i + 1}")
        segs, _ = self._layout()
        if len(loc) == len(remote):
            if rep["unsealed"]:
                self._seal(len(remote), remote[-1]["mac"], [k for _, _, k in segs])
            return {"exported": 0, "total": len(remote), "sealed_through": len(remote)}
        new = loc[len(remote):]
        first, last = new[0]["seq"], new[-1]["seq"]
        seg_key = f"{self.base}/segments/{first:012d}-{last:012d}.jsonl"
        data = ("\n".join(json.dumps(r, sort_keys=True) for r in new) + "\n").encode("utf-8")
        self.store.put_new(seg_key, data)
        self._seal(last, new[-1]["mac"], [*(k for _, _, k in segs), seg_key])
        return {"exported": len(new), "total": last, "sealed_through": last, "segment": seg_key}

    def _seal(self, seq: int, last_mac: str, seg_keys: list[str]) -> None:
        digests = []
        for k in seg_keys:
            data = self.store.get(k)
            if data is None:
                raise LedgerError("off-host ledger segment vanished while sealing")
            digests.append({"key": k, "sha256": hashlib.sha256(data).hexdigest()})
        head = {"v": HEAD_VERSION, "seq": seq, "key_id": self.key_id, "last_mac": last_mac, "segments": digests,
                "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
        head["head_mac"] = self._head_mac(head)
        try:
            self.store.put_new(f"{self.base}/heads/{seq:012d}.json", json.dumps(head, sort_keys=True).encode())
        except ObjectExists:
            pass  # sealed concurrently by an identical export: verify() checks it

    def restore_local(self, path: str | Path) -> int:
        """Re-create a LOST local ledger file from the verified off-host copy (refuses to overwrite a file)."""
        p = Path(path)
        if p.exists():
            raise LedgerError("refusing to overwrite an existing local ledger")
        recs = self.records()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("x", encoding="utf-8") as f:
            f.write("".join(json.dumps(r, sort_keys=True) + "\n" for r in recs))
            f.flush()
            os.fsync(f.fileno())
        return len(recs)


def export_on_write(local: TombstoneLedger, env: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Best-effort export right after a local append (``revocation.publish``). Never raises: a failed export leaves
    the local ledger + DB tombstones in place and is retried by the next write or ``scripts/tombstone_ledger.py``."""
    import logging

    e = dict(os.environ if env is None else env)
    if (e.get(EXPORT_ON_WRITE_ENV) or "1").strip() == "0":
        return None
    try:
        off = OffHostLedger.from_env(local.key, local.key_id, e)
        return off.export(local) if off is not None else None
    except Exception as ex:  # noqa: BLE001 - the revocation itself is already committed
        logging.getLogger("brain_nexus.revocation").warning(
            "off-host tombstone export failed", extra={"event": "tombstone_offhost_export_failed",
                                                       "error_code": type(ex).__name__})
        return {"exported": 0, "error": type(ex).__name__}


def missing_after_reconcile(db: Any, entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ledger tombstones still absent from the database (checked per client/brand under forced RLS). Tombstones of
    a client that the restored database does not contain at all are not listed (``reconcile`` reports them skipped)."""
    from sqlalchemy import text

    by_scope: dict[tuple[str, str], set[str]] = {}
    for e in entries:
        if e.get("type") == "tombstone":
            by_scope.setdefault((e["tenant_id"], e["brand_id"]), set()).add(e["tombstone_id"])
    missing = []
    for (tenant, brand), ids in sorted(by_scope.items()):
        with db.scoped(tenant, brand) as conn:
            if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": tenant}).first() is None:
                continue
            have = {str(r[0]) for r in conn.execute(text(
                "SELECT tombstone_id FROM revocation_tombstones WHERE brand_id=:b"), {"b": brand})}
        missing += [{"tombstone_id": i, "tenant_id": tenant, "brand_id": brand} for i in sorted(ids - have)]
    return missing


def endpoint_is_https_or_loopback(endpoint: str) -> bool:
    u = urlsplit(endpoint)
    return u.scheme == "https" or (u.scheme == "http" and (u.hostname or "") in ("127.0.0.1", "localhost", "::1"))


__all__ = ["BACKEND_ENV", "DirectoryStore", "ObjectExists", "OffHostLedger", "S3Store", "export_on_write",
           "missing_after_reconcile", "store_from_env"]

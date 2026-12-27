"""Deployment and recovery safety checks (B9-6). Pure functions: no database, no network, no secrets.

* ``verify_backup_dir``: a backup directory is usable only if every file listed in ``SHA256SUMS`` verifies, at least
  one non-empty PostgreSQL custom-format dump (``PGDMP`` magic) is listed, and (for pre-migration use) the dump is
  recent. Used by ``scripts/deploy_db.py migrate`` (backup-before-migrate is enforced, not advised) and by
  ``scripts/restore_verify.py``.
* ``verify_linkage``: audit chain structure without the HMAC key (index continuity + prev_hash linkage). It never
  claims HMAC validity; callers report the HMAC check separately.
* ``forward_only``: the target revision must descend from the database's revision (no implicit downgrade, no
  unknown revision such as a database migrated by a newer image).
* ``lock_timeout``: validated ``lock_timeout`` value for migrations (fail fast instead of queueing behind traffic).
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path

DUMP_MAGIC = b"PGDMP"
GENESIS = "0" * 64
DEFAULT_PREMIGRATE_MAX_AGE_MINUTES = 180
DEFAULT_DEPLOYED_LOCK_TIMEOUT = "5s"
_LOCK_TIMEOUT_RE = re.compile(r"^[1-9][0-9]{0,5}(ms|s|min)$")


class BackupRefused(RuntimeError):
    """The backup directory cannot be trusted for migration or restore."""


@dataclass(frozen=True)
class VerifiedBackup:
    directory: Path
    dump: Path
    dump_sha256: str
    files: int
    age_minutes: float
    listed: frozenset[str] = frozenset()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_backup_dir(directory: str | Path, *, max_age_minutes: float | None = None,
                      now: float | None = None) -> VerifiedBackup:
    d = Path(directory)
    sums = d / "SHA256SUMS"
    if not d.is_dir() or not sums.is_file():
        raise BackupRefused(f"BACKUP_MISSING: {d} has no SHA256SUMS")
    listed: dict[str, str] = {}
    for line in sums.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        m = re.match(r"^([0-9a-f]{64}) [ *](.+)$", line.strip())
        if not m:
            raise BackupRefused("BACKUP_CHECKSUM_FORMAT: malformed SHA256SUMS line")
        name = m.group(2).removeprefix("./")
        if "/" in name or "\\" in name or name in ("", ".", ".."):
            raise BackupRefused(f"BACKUP_CHECKSUM_FORMAT: unexpected path {name!r}")
        listed[name] = m.group(1)
    if not listed:
        raise BackupRefused("BACKUP_CHECKSUM_FORMAT: SHA256SUMS lists no file")
    for name, digest in listed.items():
        f = d / name
        if not f.is_file():
            raise BackupRefused(f"BACKUP_FILE_MISSING: {name}")
        if _sha256(f) != digest:
            raise BackupRefused(f"BACKUP_CHECKSUM_MISMATCH: {name}")
    dumps = sorted(d / n for n in listed if n.endswith(".dump"))
    if len(dumps) != 1:
        raise BackupRefused(f"BACKUP_DUMP_COUNT: expected exactly one listed *.dump, found {len(dumps)}")
    dump = dumps[0]
    with dump.open("rb") as f:
        if f.read(len(DUMP_MAGIC)) != DUMP_MAGIC:
            raise BackupRefused("BACKUP_NOT_CUSTOM_FORMAT: dump is not a pg_dump -Fc archive")
    age = ((now if now is not None else time.time()) - dump.stat().st_mtime) / 60.0
    if max_age_minutes is not None and age > max_age_minutes:
        raise BackupRefused(f"BACKUP_STALE: dump is {age:.0f} min old (limit {max_age_minutes:.0f} min)")
    return VerifiedBackup(d, dump, listed[dump.name], len(listed), round(age, 1), frozenset(listed))


def verify_linkage(rows: list[dict]) -> tuple[bool, str]:
    """One tenant's chain ordered by chain_index: continuity and prev_hash linkage only (no key needed)."""
    prev = GENESIS
    for i, r in enumerate(rows, start=1):
        if r["chain_index"] != i:
            return False, f"gap at {i}"
        if r["prev_hash"] != prev:
            return False, f"prev_hash mismatch at {i}"
        prev = r["record_hash"]
    return True, "linkage ok (HMAC not checked: no audit key in this environment)"


def forward_only(current: str | None, head: str, ancestors_of_head: set[str]) -> None:
    """Raise unless migrating ``current`` -> ``head`` is a pure forward move."""
    if current is None or current == head:
        return
    if current not in ancestors_of_head:
        raise RuntimeError(f"MIGRATION_NOT_FORWARD: database revision {current!r} is not an ancestor of head "
                           f"{head!r} (database migrated by another image?); refusing")


def lock_timeout(raw: str | None, *, deployed: bool) -> str | None:
    """Validated lock_timeout for the migration session (None = leave the server default)."""
    value = (raw or "").strip() or (DEFAULT_DEPLOYED_LOCK_TIMEOUT if deployed else "")
    if not value:
        return None
    if not _LOCK_TIMEOUT_RE.match(value):
        raise RuntimeError(f"BN_MIGRATION_LOCK_TIMEOUT must look like 5s, 500ms or 2min (got {value!r})")
    return value


# ---- FM-7: a restore never resurrects revoked trust (QA501-Q07-03) ---------------------------------------------
# A backup taken before a logout/revocation still holds that session as active. After any restore every session
# that is still active in the restored copy is revoked (reason 'revoked'; the 0013 guard trigger only allows the
# revocation columns to change, and a revoked session is immutable), so every user must sign in again through the
# identity provider, which re-applies current membership, account status and MFA. Run as the migration/admin login
# (``deploy_db.py post-restore``); returns per-tenant counts, never tokens or digests.
POST_RESTORE_REVOKE_SQL = (
    "UPDATE auth_sessions SET revoked_at = now(), revoked_reason = 'revoked' "
    "WHERE revoked_at IS NULL RETURNING tenant_id"
)


def revoke_restored_sessions(cursor) -> dict[str, int]:
    """Revoke every still-active session on a DB-API cursor (admin connection). Returns ``{tenant_id: count}``."""
    cursor.execute(POST_RESTORE_REVOKE_SQL)
    counts: dict[str, int] = {}
    for (tenant,) in cursor.fetchall():
        counts[tenant] = counts.get(tenant, 0) + 1
    return counts

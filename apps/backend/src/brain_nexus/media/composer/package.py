"""Downloadable preview packages: a deterministic zip with a manifest and checksums (Mission 39 lane F; sandbox).

Layout::

    manifest.json        bn.preview_package.v1: every file (name, role, mime, bytes, sha256), the production's
                         rights summary, validation verdicts, storyboard digest, synthetic + publish BLOCKED
    CHECKSUMS.sha256     ``<sha256>  <name>`` for every file including manifest.json (sha256sum -c compatible)
    files/<name>         the files themselves

The zip is reproducible (sorted members, fixed 1980-01-01 timestamps, fixed permissions, DEFLATE), so the same inputs
give the same package bytes. ``verify_package`` re-hashes every member against both the manifest and the checksum
file and refuses a package with a missing, extra or altered member. A master larger than ``MAX_INLINE_BYTES`` is listed
by hash only (``inline: false``) and fetched through the backend's signed artifact access instead.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from typing import Any

SCHEMA = "bn.preview_package.v1"
MAX_INLINE_BYTES = 24 * 1024 * 1024
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
_EPOCH = (1980, 1, 1, 0, 0, 0)


class PackageInvalid(ValueError):
    pass


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _info(name: str) -> zipfile.ZipInfo:
    zi = zipfile.ZipInfo(name, date_time=_EPOCH)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = 0o644 << 16
    zi.create_system = 3
    return zi


def build_package(files: list[dict[str, Any]], meta: dict[str, Any]) -> tuple[bytes, dict[str, Any]]:
    """``files``: ``{name, role, mime_type, data | None, sha256, bytes}`` (``data`` None = listed by hash only)."""
    names = [f["name"] for f in files]
    if len(set(names)) != len(names) or not all(_NAME.match(n) for n in names):
        raise PackageInvalid("package file names must be unique and simple (no paths)")
    entries = []
    for f in sorted(files, key=lambda x: x["name"]):
        data = f.get("data")
        inline = data is not None and len(data) <= MAX_INLINE_BYTES
        if data is not None and _sha(data) != f["sha256"]:
            raise PackageInvalid(f"{f['name']}: bytes do not match the recorded sha256")
        entries.append({"name": f["name"], "path": f"files/{f['name']}" if inline else None, "role": f["role"],
                        "mime_type": f.get("mime_type"), "bytes": int(f.get("bytes") or (len(data) if data else 0)),
                        "sha256": f["sha256"], "inline": inline})
    manifest = {"schema": SCHEMA, **meta, "files": entries, "synthetic": bool(meta.get("synthetic", True)),
                "publish": "BLOCKED", "approval_effect": "NONE"}
    mbytes = json.dumps(manifest, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")
    checks = [(_sha(mbytes), "manifest.json")]
    by_name = {f["name"]: f for f in files}
    for e in entries:
        if e["inline"]:
            checks.append((e["sha256"], e["path"]))
    csum = "".join(f"{h}  {n}\n" for h, n in sorted(checks, key=lambda x: x[1])).encode("ascii")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(_info("CHECKSUMS.sha256"), csum)
        for e in entries:
            if e["inline"]:
                z.writestr(_info(e["path"]), by_name[e["name"]]["data"])
        z.writestr(_info("manifest.json"), mbytes)
    return buf.getvalue(), manifest


def verify_package(data: bytes) -> dict[str, Any]:
    """Re-hash every member against the manifest and the checksum file. Raises ``PackageInvalid`` on any mismatch."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise PackageInvalid("not a zip file") from e
    with z:
        members = set(z.namelist())
        if not {"manifest.json", "CHECKSUMS.sha256"} <= members:
            raise PackageInvalid("manifest.json or CHECKSUMS.sha256 missing")
        mbytes = z.read("manifest.json")
        manifest = json.loads(mbytes)
        if manifest.get("schema") != SCHEMA:
            raise PackageInvalid("unknown package schema")
        sums: dict[str, str] = {}
        for line in z.read("CHECKSUMS.sha256").decode("ascii").splitlines():
            h, _, n = line.partition("  ")
            sums[n] = h
        if sums.get("manifest.json") != _sha(mbytes):
            raise PackageInvalid("manifest.json does not match its checksum")
        expected = {"manifest.json", "CHECKSUMS.sha256"} | {e["path"] for e in manifest["files"] if e["inline"]}
        if members != expected:
            raise PackageInvalid(f"unexpected or missing members: {sorted(members ^ expected)[:5]}")
        for e in manifest["files"]:
            if not e["inline"]:
                continue
            b = z.read(e["path"])
            if _sha(b) != e["sha256"] or sums.get(e["path"]) != e["sha256"] or len(b) != e["bytes"]:
                raise PackageInvalid(f"{e['name']}: content does not match the manifest / checksum")
    return {"valid": True, "files": len(manifest["files"]), "inline": sum(1 for e in manifest["files"] if e["inline"]),
            "manifest_sha256": _sha(mbytes)}


__all__ = ["MAX_INLINE_BYTES", "PackageInvalid", "SCHEMA", "build_package", "verify_package"]

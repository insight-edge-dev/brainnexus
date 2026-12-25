"""Where a release comes from (Mission 44, D-16; QA501-Q10-04; ADR-0018 is PROPOSED, so is this format).

``build`` writes down what a working copy consists of: the commit, whether files differ from it, the digests of the API
contract, the schemas and both lockfiles, the migration head, the pinned images, and the list of packages (SBOM). It only
reads files. ``verify`` compares a stored manifest with its own digest, with the working copy and with a detached Ed25519
signature. A manifest without a signature is UNSIGNED and is shown as that: a checksum is not a signature.

The private key never enters this system. Its owner creates and keeps it; ``tools/release/manifest.py sign`` reads it once
from the path the owner gives. Only the public key goes into ``infra/deploy/release/signers.json``, which is empty until the
owner adds one. A valid signature shows who signed these bytes; it approves nothing and opens no gate (T47-T51 stay).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import subprocess
import tomllib
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from brain_nexus.core.contracts import format_utc

FORMAT = "bn-release-manifest/1"
ENV = "BN_RELEASE_MANIFEST"
SIGNERS = "infra/deploy/release/signers.json"
UV, NPM = "apps/backend/uv.lock", "apps/frontend/package-lock.json"
FILES = {"api_contract": "packages/contracts/openapi.json", "backend_lockfile": UV, "frontend_lockfile": NPM}
IMAGES = ("infra/compose/compose.dev.yml", "apps/backend/Dockerfile", "apps/frontend/Dockerfile")
_IMAGE = re.compile(r"^\s*(?:image:|FROM)\s+(?:--platform=\S+\s+)?([\w./:-]+(?:@sha256:[0-9a-f]{64})?)", re.M)


def canonical(v: Any) -> bytes:
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _file(p: Path) -> str:
    """Line ends are not part of a release: a Windows checkout has the same digest as a Linux one."""
    return _sha(p.read_bytes().replace(b"\r\n", b"\n"))


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True, timeout=60).stdout.strip()


def migration_head(versions: Path) -> str:
    seen, below = set(), set()
    for f in versions.glob("[0-9]*.py"):
        s = f.read_text(encoding="utf-8")
        rev = re.search(r'^revision(?:: str)? = "([^"]+)"', s, re.M)
        if rev:
            seen.add(rev[1])
            below |= set(re.findall(r'"([^"]+)"', next(iter(re.findall(r"^down_revision.*$", s, re.M)), "")))
    heads = seen - below
    if len(heads) != 1:
        raise ValueError(f"expected one migration head, found {sorted(heads)}")
    return heads.pop()


def sbom(root: Path) -> dict[str, Any]:
    """The packages both lockfiles pin, in the CycloneDX form other tools read."""
    parts: dict[str, dict[str, Any]] = {}
    for p in tomllib.loads((root / UV).read_text(encoding="utf-8")).get("package", []):
        if "version" in p and "registry" in (p.get("source") or {}):
            ref = f"pkg:pypi/{p['name']}@{p['version']}"
            parts[ref] = {"type": "library", "name": p["name"], "version": p["version"], "purl": ref}
    for path, p in json.loads((root / NPM).read_text(encoding="utf-8")).get("packages", {}).items():
        if path and p.get("version") and not p.get("link"):
            name = path.rpartition("node_modules/")[2]
            ref = f"pkg:npm/{name.replace('@', '%40')}@{p['version']}"
            parts[ref] = {"type": "library", "name": name, "version": p["version"], "purl": ref,
                          **({"scope": "optional"} if p.get("dev") or p.get("optional") else {})}
    return {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1, "components": [parts[k] for k in sorted(parts)]}


def build(root: Path, *, tests: list[dict[str, str]] | None = None, now: datetime | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """(manifest, sbom). ``tests``: reports a person names, each with its digest; none are assumed."""
    bom = sbom(root)
    schemas = sorted((root / "packages/schemas").glob("*.json"))
    images = sorted({m for f in IMAGES if (root / f).is_file() for m in _IMAGE.findall((root / f).read_text(encoding="utf-8"))
                     if "/" in m or ":" in m})
    body: dict[str, Any] = {
        "format": FORMAT, "created_at": format_utc(now or datetime.now(timezone.utc)),
        "source": {"commit": _git(root, "rev-parse", "HEAD"), "tree": _git(root, "rev-parse", "HEAD^{tree}"),
                   "uncommitted_files": len([x for x in _git(root, "status", "--porcelain").splitlines() if x])},
        "digests": {k: _file(root / v) for k, v in FILES.items()},
        "schemas_sha256": _sha(canonical({f.name: _file(f) for f in schemas})),
        "migration_head": migration_head(root / "apps/backend/migrations/versions"),
        "images": [{"image": i.partition("@")[0], "digest": i.partition("@")[2] or None} for i in images],
        "sbom": {"packages": len(bom["components"]), "sha256": _sha(canonical(bom))}, "tests": tests or [],
        "production_authorized": False}
    return {**body, "manifest_sha256": _sha(canonical(body))}, bom


def digest_ok(m: Mapping[str, Any]) -> bool:
    return m.get("manifest_sha256") == _sha(canonical({k: v for k, v in m.items() if k != "manifest_sha256"}))


def signed_bytes(m: Mapping[str, Any], key_id: str, signed_at: str) -> bytes:
    return canonical({"manifest_sha256": m["manifest_sha256"], "commit": m["source"]["commit"], "key_id": key_id, "signed_at": signed_at})


def signature_state(m: Mapping[str, Any], sig: Mapping[str, Any] | None, signers: list[Mapping[str, Any]]) -> tuple[str, str]:
    """(state, plain words). Only VALID means signed; every doubt ends in another state."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.hazmat.primitives.serialization import load_pem_public_key

    if not digest_ok(m):
        return "CHANGED", "the manifest was changed after it was written"
    if not sig:
        return "UNSIGNED", "nobody has signed this release"
    key = next((s for s in signers if s.get("key_id") == sig.get("key_id")), None)
    if key is None:
        return "UNKNOWN_KEY", "it is signed with a key the owner has not registered"
    if key.get("revoked_at"):
        return "REVOKED_KEY", "the key that signed it was withdrawn"
    try:
        pub = load_pem_public_key(str(key["public_key_pem"]).encode())
        if not isinstance(pub, Ed25519PublicKey):
            raise ValueError("not an Ed25519 key")
        pub.verify(base64.b64decode(str(sig["signature"]), validate=True), signed_bytes(m, str(sig["key_id"]), str(sig["signed_at"])))
    except (InvalidSignature, ValueError, KeyError, binascii.Error):
        return "INVALID", "the signature does not fit this manifest"
    return "VALID", f"signed with the registered key {key['key_id']}"


def _read(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def installed() -> dict[str, Any] | None:
    """The manifest this installation was given (``BN_RELEASE_MANIFEST``); None when there is none or it was changed."""
    m = _read(Path(p)) if (p := os.environ.get(ENV)) else None
    return m if isinstance(m, dict) and m.get("format") == FORMAT and digest_ok(m) else None


def status() -> dict[str, Any]:
    """For the administrator's page: what this installation knows of its own origin."""
    p = os.environ.get(ENV)
    m = _read(Path(p)) if p else None
    if not isinstance(m, dict) or m.get("format") != FORMAT:
        return {"state": "NO_MANIFEST", "text": "this installation was started without a release manifest", "manifest": None,
                "signed_at": None, "key_id": None}
    sig = _read(Path(f"{p}.sig"))
    above = Path(__file__).resolve().parents
    listed = _read(Path(os.environ.get("BN_RELEASE_SIGNERS") or above[min(5, len(above) - 1)] / SIGNERS))
    state, words = signature_state(m, sig, (listed or {}).get("signers") or [])
    return {"state": state, "text": words, "manifest": m, "signed_at": (sig or {}).get("signed_at"), "key_id": (sig or {}).get("key_id")}


__all__ = ["ENV", "FORMAT", "SIGNERS", "build", "canonical", "digest_ok", "installed", "migration_head", "sbom",
           "signature_state", "signed_bytes", "status"]

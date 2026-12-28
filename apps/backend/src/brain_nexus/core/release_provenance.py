"""Who built a release, checked and not believed (Mission 47, PROPOSED ADR-0082; QA501-Q10-04; ADR-0018).

A release comes with two files. The **package** says what it is: the commit, the three images by digest, the release manifest and the result of
every fixed check. The **proof** is GitHub's artifact attestation of exactly that package: a signature with a key that lives for ten minutes and that
GitHub gives only to the running workflow. There is no key to keep, to lose or to put into the repository.

``verify`` answers only when all of it is true: the signature and the certificate lead to the pinned authorities (``config/sigstore_trusted_root.json``,
nothing is fetched), the certificate names this repository by its number, this workflow file, the branch ``main``, a runner of GitHub and the commit of the
package, and the signed digest is the digest of the package. Everything else is ``NotTrusted``, and the release is held.

``python -m brain_nexus.core.release_provenance [TRUST]`` does the same for the program on the server, without network and without database: the two files as
JSON on standard input, the answer on standard output. The server keeps its own copy of the trust file.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from brain_nexus.core import release_manifest as RM

FORMAT = "bn-release-package/1"
PREDICATE = "https://slsa.dev/provenance/v1"
IMAGES = ("backend", "frontend", "media")
MAX_AGE = timedelta(days=14)   # a release that nobody installed for two weeks is built and checked again
MAX_BYTES = 2_000_000
PUBLIC_ROOT = "6494e21ea73fa7ee769f85f57d5a3e6a08725eae1e38c755fc3517c9e6bc0b66"   # the pinned public authorities; a proof of any other authority is a rehearsal
CONFIG = Path(__file__).resolve().parents[1] / "config"
_COMMIT, _SHA = re.compile(r"[0-9a-f]{40}"), re.compile(r"[0-9a-f]{64}")
_TRUST = ("name", "issuer", "repository", "repository_id", "owner_id", "workflow", "ref", "triggers", "runner", "images", "trusted_root")
WORDS = {
    "TRUST_UNREADABLE": "this server does not know whose releases it may trust",
    "PACKAGE_UNREADABLE": "the description of the release cannot be read",
    "PACKAGE_INCOMPLETE": "the description of the release is not complete",
    "PROOF_MISSING": "the release has no proof of who built it",
    "PROOF_INVALID": "the proof of who built it is not valid, or it comes from another place than our build",
    "OTHER_PACKAGE": "the proof belongs to another file",
    "OTHER_COMMIT": "the proof belongs to another commit",
    "MANIFEST_CHANGED": "the manifest inside was changed or is of another commit",
    "IMAGES_NOT_FIXED": "a program of the release is not named by an exact digest of our registry",
    "EXPIRED": "the release was built more than 14 days ago; it has to be built and checked again",
}


class NotTrusted(Exception):
    """``code``: one of ``WORDS``. ``detail`` is for the log of the server, never a secret."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {WORDS[code]}")
        self.code, self.detail = code, detail[:300]


def load_trust(path: Path | None = None) -> dict[str, Any]:
    p = path or CONFIG / "release_trust.json"
    try:
        t = json.loads(p.read_text(encoding="utf-8"))
        if set(t) != set(_TRUST) or not all(t.values()) or not isinstance(t["triggers"], list):
            raise ValueError("fields")
        root = p.parent / t["trusted_root"] if isinstance(t["trusted_root"], str) else None
        return {**t, "root": root.read_text(encoding="utf-8") if root else json.dumps(t["trusted_root"])}
    except (OSError, ValueError, TypeError) as e:
        raise NotTrusted("TRUST_UNREADABLE", type(e).__name__) from None


def read_package(raw: str, trust: Mapping[str, Any]) -> dict[str, Any]:
    """The package as a dict; every field that decides anything is there and has its form."""
    try:
        if len(raw) > MAX_BYTES:
            raise ValueError("size")
        p = json.loads(raw)
        if not isinstance(p, dict) or p.get("format") != FORMAT:
            raise ValueError("format")
    except ValueError as e:
        raise NotTrusted("PACKAGE_UNREADABLE", str(e)) from None
    checks, images, m = p.get("checks"), p.get("images"), p.get("manifest")
    if not (isinstance(checks, list) and all(isinstance(c, dict) and {"id", "result", "source"} <= set(c) for c in checks) and isinstance(images, dict)
            and isinstance(m, dict) and p.get("repository") == trust["repository"] and _COMMIT.fullmatch(str(p.get("commit")))
            and _COMMIT.fullmatch(str(p.get("tree")))):
        raise NotTrusted("PACKAGE_INCOMPLETE")
    src = m.get("source") or {}
    if m.get("format") != RM.FORMAT or not RM.digest_ok(m) or src.get("commit") != p["commit"] or src.get("tree") != p["tree"]:
        raise NotTrusted("MANIFEST_CHANGED")
    if set(images) != set(IMAGES) or not all(re.fullmatch(re.escape(f"{trust['images']}{k}") + r"@sha256:[0-9a-f]{64}", str(v)) for k, v in images.items()):
        raise NotTrusted("IMAGES_NOT_FIXED")
    return p


def _policy(trust: Mapping[str, Any]) -> Any:
    from sigstore.verify import policy as P

    repo, flow = f"https://github.com/{trust['repository']}", f"https://github.com/{trust['repository']}/{trust['workflow']}@{trust['ref']}"
    return P.AllOf([
        P.Identity(identity=flow, issuer=trust["issuer"]), P.OIDCIssuerV2(trust["issuer"]), P.OIDCSourceRepositoryURI(repo),
        P.OIDCSourceRepositoryIdentifier(trust["repository_id"]), P.OIDCSourceRepositoryOwnerIdentifier(trust["owner_id"]),
        P.OIDCSourceRepositoryRef(trust["ref"]), P.OIDCBuildSignerURI(flow), P.OIDCBuildConfigURI(flow), P.OIDCRunnerEnvironment(trust["runner"]),
        P.AnyOf([P.OIDCBuildTrigger(x) for x in trust["triggers"]])])


def _said(cert: Any, number: int) -> str:
    """One of GitHub's statements in the certificate (a DER string of less than 128 bytes behind two bytes)."""
    from cryptography.x509 import ObjectIdentifier

    raw = cert.extensions.get_extension_for_oid(ObjectIdentifier(f"1.3.6.1.4.1.57264.1.{number}")).value.value
    return raw[2:].decode() if raw[1] < 128 else raw[2 + (raw[1] & 127):].decode()


def verify(raw: str, bundle: Any, trust: Mapping[str, Any] | None = None, now: datetime | None = None) -> dict[str, Any]:
    """``{package, package_sha256, proof}``, or ``NotTrusted``. Reads nothing but its arguments and the pinned authorities."""
    from sigstore.models import Bundle, TrustedRoot
    from sigstore.verify import Verifier
    from sigstore_models.trustroot.v1 import TrustedRoot as RootFile

    t = trust or load_trust()
    p, sha, at = read_package(raw, t), hashlib.sha256(raw.encode()).hexdigest(), now or datetime.now(timezone.utc)
    if not bundle:
        raise NotTrusted("PROOF_MISSING")
    try:
        root = TrustedRoot(RootFile.from_json(t["root"]))
    except Exception as e:  # noqa: BLE001 - an authority that cannot be read trusts nobody
        raise NotTrusted("TRUST_UNREADABLE", type(e).__name__) from None
    try:
        b = Bundle.from_json(bundle if isinstance(bundle, str) else json.dumps(bundle))
        kind, payload = Verifier(trusted_root=root).verify_dsse(b, _policy(t))
        said = json.loads(payload)
        cert = b.signing_certificate
        commit, config, run = _said(cert, 13), _said(cert, 19), _said(cert, 21)
        signed_at = datetime.fromtimestamp(b.log_entry._inner.integrated_time, timezone.utc) if b.log_entry._inner.integrated_time else cert.not_valid_before_utc
    except Exception as e:  # noqa: BLE001 - whatever is wrong with a proof, it proves nothing
        raise NotTrusted("PROOF_INVALID", f"{type(e).__name__}: {e}") from None
    if kind != "application/vnd.in-toto+json" or said.get("predicateType") != PREDICATE:
        raise NotTrusted("PROOF_INVALID", "another kind of statement")
    if sha not in {(s.get("digest") or {}).get("sha256") for s in said.get("subject") or []}:
        raise NotTrusted("OTHER_PACKAGE")
    if commit != p["commit"] or config != p["commit"]:
        raise NotTrusted("OTHER_COMMIT")
    until = signed_at + MAX_AGE
    if at > until:
        raise NotTrusted("EXPIRED")
    return {"package": p, "package_sha256": sha, "proof": {
        "trust": t["name"], "issuer": t["issuer"], "repository": t["repository"], "workflow": t["workflow"], "ref": t["ref"], "commit": commit, "run": run,
        "real": hashlib.sha256(t["root"].encode()).hexdigest() == PUBLIC_ROOT,
        "signed_at": signed_at.isoformat(), "valid_until": until.isoformat(), "trust_sha256": trust_digest(t)}}


def trust_digest(t: Mapping[str, Any]) -> str:
    return hashlib.sha256(RM.canonical({k: t[k] for k in (*_TRUST[:-1], "root")})).hexdigest()


def main(argv: list[str]) -> int:
    try:
        d = json.load(sys.stdin)
        out = verify(d["package"], d["bundle"], load_trust(Path(argv[1]) if len(argv) > 1 else None))
        print(json.dumps({"trusted": True, "package_sha256": out["package_sha256"], "proof": out["proof"]}))
        return 0
    except NotTrusted as e:
        print(json.dumps({"trusted": False, "code": e.code, "why": WORDS[e.code], "detail": e.detail}))
    except (ValueError, KeyError, TypeError):
        print(json.dumps({"trusted": False, "code": "PACKAGE_UNREADABLE", "why": WORDS["PACKAGE_UNREADABLE"], "detail": ""}))
    return 2


__all__ = ["FORMAT", "IMAGES", "MAX_AGE", "NotTrusted", "WORDS", "load_trust", "read_package", "trust_digest", "verify"]

if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

"""Who built a release (PROPOSED ADR-0082): a real public proof of GitHub, and a throwaway authority for every way to be refused. No network."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from brain_nexus.core import release_provenance as P
from brain_nexus.tests.m47_release import authority, manifest, package, proof

REAL = Path(__file__).with_name("fixtures") / "github_attestation_public.json"


def refused(raw, bundle, trust=None, now=None) -> str:
    with pytest.raises(P.NotTrusted) as e:
        P.verify(raw, bundle, trust or authority()[1], now)
    return e.value.code


def test_a_real_proof_of_github_is_read_with_the_pinned_authorities_and_is_not_ours():
    """An artifact attestation of the public program ``gh``: the same authorities, form and statements our build gets."""
    from sigstore.models import Bundle, TrustedRoot
    from sigstore.verify import Verifier
    from sigstore_models.trustroot.v1 import TrustedRoot as RootFile

    ours = P.load_trust()
    theirs = {**ours, "repository": "cli/cli", "repository_id": "212613049", "owner_id": "59704711", "workflow": ".github/workflows/deployment.yml",
              "ref": "refs/heads/trunk"}
    b = Bundle.from_json(REAL.read_text(encoding="utf-8"))
    v = Verifier(trusted_root=TrustedRoot(RootFile.from_json(ours["root"])))
    kind, payload = v.verify_dsse(b, P._policy(theirs))
    assert kind == "application/vnd.in-toto+json" and json.loads(payload)["predicateType"] == P.PREDICATE
    assert P._said(b.signing_certificate, 13) == P._said(b.signing_certificate, 19) == "2f28d66fec4786d7e0fe6e549407932b73435b81"
    for k, other in (("repository_id", "1"), ("owner_id", "1"), ("workflow", ".github/workflows/x.yml"), ("ref", "refs/heads/x"), ("runner", "self-hosted"),
                     ("triggers", ["push"]), ("issuer", "https://example.invalid")):
        with pytest.raises(Exception):  # noqa: B017 - the library's own error
            v.verify_dsse(b, P._policy({**theirs, k: other}))
    assert refused(package(), REAL.read_text(encoding="utf-8"), ours) == "PROOF_INVALID"


def test_only_our_build_of_exactly_this_release_is_trusted():
    raw = package()
    got = P.verify(raw, proof(raw), authority()[1])
    assert got["package"]["commit"] == "a" * 40 == got["proof"]["commit"] and "REHEARSAL" in got["proof"]["trust"]
    assert refused(raw, proof(raw), P.load_trust()) == "PROOF_INVALID"  # a real server refuses the rehearsal
    assert refused(raw, None) == "PROOF_MISSING" and refused(raw, {}) == "PROOF_MISSING" and refused(raw, {"mediaType": "x"}) == "PROOF_INVALID"
    for k, v in (("repository", "someone/else"), ("repository_id", "1"), ("owner_id", "1"), ("workflow", ".github/workflows/ci.yml"), ("ref", "refs/heads/x"),
                 ("runner", "self-hosted"), ("trigger", "pull_request"), ("issuer", "https://example.invalid"), ("predicate", "https://example.invalid/x")):
        assert refused(raw, proof(raw, **{k: v})) == "PROOF_INVALID", k
    assert refused(raw, proof(raw, digest="0" * 64)) == "OTHER_PACKAGE" == refused(raw + " ", proof(raw))
    assert refused(raw, proof(raw, commit="c" * 40)) == "OTHER_COMMIT" == refused(raw, proof(raw, config_commit="c" * 40))
    now = datetime.now(timezone.utc)
    assert refused(raw, proof(raw, at=now - timedelta(days=15))) == "EXPIRED" and P.verify(raw, proof(raw, at=now - timedelta(days=13)), authority()[1])


def test_a_changed_proof_proves_nothing():
    raw = package()
    for path in (("dsseEnvelope", "signatures", 0, "sig"), ("verificationMaterial", "certificate", "rawBytes"),
                 ("verificationMaterial", "tlogEntries", 0, "inclusionPromise", "signedEntryTimestamp"),
                 ("verificationMaterial", "tlogEntries", 0, "canonicalizedBody"), ("verificationMaterial", "tlogEntries", 0, "inclusionProof", "rootHash")):
        good, other = proof(raw), proof(raw)
        a, b = good, other
        for k in path[:-1]:
            a, b = a[k], b[k]
        a[path[-1]] = b[path[-1]]  # the same part of another valid proof
        assert refused(raw, good) == "PROOF_INVALID", path


def test_the_description_itself_has_to_be_whole():
    for change, code in (({"format": "x"}, "PACKAGE_UNREADABLE"), ({"repository": "someone/else"}, "PACKAGE_INCOMPLETE"), ({"commit": "a" * 39}, "PACKAGE_INCOMPLETE"),
                         ({"checks": "all good"}, "PACKAGE_INCOMPLETE"), ({"checks": [{"id": "tests"}]}, "PACKAGE_INCOMPLETE"), ({"tree": "f" * 40}, "MANIFEST_CHANGED"),
                         ({"manifest": manifest("c" * 40)}, "MANIFEST_CHANGED"), ({"manifest": {**manifest("a" * 40), "release": "x"}}, "MANIFEST_CHANGED"),
                         ({"images": {}}, "IMAGES_NOT_FIXED")):
        raw = package(**change)
        assert refused(raw, proof(raw, commit="a" * 40)) == code, change
    good = json.loads(package())["images"]
    for bad in ("ghcr.io/someone/x@sha256:" + "1" * 64, good["backend"].partition("@")[0] + ":latest", good["backend"] + "0"):
        raw = package(images={**good, "backend": bad})
        assert refused(raw, proof(raw)) == "IMAGES_NOT_FIXED", bad
    assert refused("not json", {"x": 1}) == "PACKAGE_UNREADABLE"


def test_the_program_of_the_server_asks_without_network_or_database(tmp_path):
    a, trust = authority()
    f = tmp_path / "trust.json"
    f.write_text(json.dumps({k: v for k, v in trust.items() if k != "root"}), encoding="utf-8")
    raw = package()

    def ask(given: dict, *args: str):
        r = subprocess.run([sys.executable, "-m", "brain_nexus.core.release_provenance", *args], input=json.dumps(given), capture_output=True, text=True,
                           env={**__import__("os").environ, "PYTHONPATH": str(Path(P.__file__).resolve().parents[2])}, timeout=120)
        return r.returncode, json.loads(r.stdout)

    code, said = ask({"package": raw, "bundle": proof(raw)}, str(f))
    assert code == 0 and said["trusted"] and said["proof"]["commit"] == "a" * 40
    code, said = ask({"package": raw, "bundle": proof(raw)})  # with the trust of a real server
    assert code == 2 and said["code"] == "PROOF_INVALID" and "trusted" in said
    assert ask({"nothing": 1}, str(f))[0] == 2
    f.write_text("{}", encoding="utf-8")
    assert ask({"package": raw, "bundle": proof(raw)}, str(f))[1]["code"] == "TRUST_UNREADABLE"

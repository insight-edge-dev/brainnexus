"""Mission 44, D-16 (QA501-Q10-04): what a release is made of, and that only the owner's key makes it "signed".

The key lives only in this test: it is made here, in memory, and signs nothing real."""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_public_key

from brain_nexus.core import release_manifest as rm

ROOT = Path(__file__).resolve().parents[5]
AT = "2026-12-26T00:00:00.000Z"


@pytest.fixture(scope="module")
def made():
    return rm.build(ROOT)


def signed(m, key, key_id="owner-test"):
    return {"key_id": key_id, "signed_at": AT, "algorithm": "ed25519",
            "signature": base64.b64encode(key.sign(rm.signed_bytes(m, key_id, AT))).decode()}


def listed(key, key_id="owner-test", **more):
    return {"key_id": key_id, "public_key_pem": key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode(), **more}


def test_the_manifest_names_what_the_release_is_made_of(made):
    m, bom = made
    assert len(m["source"]["commit"]) == 40 and set(m["digests"]) == set(rm.FILES) and m["production_authorized"] is False
    assert (ROOT / "apps/backend/migrations/versions" / f"{m['migration_head']}.py").is_file()
    assert m["sbom"]["packages"] == len(bom["components"]) > 100 and any(c["name"] == "fastapi" for c in bom["components"])
    assert m["images"] and rm.digest_ok(m)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", m["created_at"])  # the pages refuse any other form


def test_only_the_registered_key_makes_a_release_signed(made):
    m, _ = made
    owner, other = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    ok = signed(m, owner)
    cases = {
        "UNSIGNED": (m, None, [listed(owner)]), "VALID": (m, ok, [listed(owner)]), "UNKNOWN_KEY": (m, ok, []),
        "REVOKED_KEY": (m, ok, [listed(owner, revoked_at=AT)]), "INVALID": (m, signed(m, other), [listed(owner)]),
        "CHANGED": ({**m, "migration_head": "0001_other"}, ok, [listed(owner)])}
    assert {k: rm.signature_state(*v)[0] for k, v in cases.items()} == {k: k for k in cases}
    later = {**ok, "signed_at": "2027-01-01T00:00:00.000Z"}
    assert rm.signature_state(m, later, [listed(owner)])[0] == "INVALID"  # the time of the signature is signed too


def test_the_installation_says_what_it_knows(made, tmp_path, monkeypatch):
    m, _ = made
    monkeypatch.delenv(rm.ENV, raising=False)
    monkeypatch.delenv("BN_RELEASE_SIGNERS", raising=False)
    assert rm.status()["state"] == "NO_MANIFEST" and rm.installed() is None
    f = tmp_path / "release-manifest.json"
    f.write_text(json.dumps(m), encoding="utf-8")
    monkeypatch.setenv(rm.ENV, str(f))
    assert rm.status()["state"] == "UNSIGNED" and rm.installed()["manifest_sha256"] == m["manifest_sha256"]
    f.write_text(json.dumps({**m, "schemas_sha256": "0" * 64}), encoding="utf-8")
    assert rm.status()["state"] == "CHANGED" and rm.installed() is None


def test_the_registered_keys_are_public_keys_named_by_role_and_open_nothing_for_another(made):
    """The owner registered the first key on 30 December 2026 (before that the list was empty). Only a public part, a role and no name of a person."""
    m, _ = made
    raw = (ROOT / rm.SIGNERS).read_text(encoding="utf-8")
    signers = json.loads(raw)["signers"]
    assert "PRIVATE" not in raw and signers and len({s["key_id"] for s in signers}) == len(signers)
    for s in signers:
        assert set(s) == {"key_id", "public_key_pem", "role_ref", "valid_from", "revoked_at"} and s["role_ref"] == "account owner"
        assert isinstance(load_pem_public_key(s["public_key_pem"].encode()), Ed25519PublicKey)
        at = "2026-12-30T08:00:00Z"
        stranger = Ed25519PrivateKey.generate().sign(rm.signed_bytes(m, s["key_id"], at))  # another key under the name of the owner
        forged = {"key_id": s["key_id"], "signed_at": at, "signature": base64.b64encode(stranger).decode()}
        assert rm.signature_state(m, forged, signers)[0] == "INVALID"

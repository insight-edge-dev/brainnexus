"""REHEARSAL ONLY: an authority of its own that signs like GitHub does, so that the whole check of a proof runs without GitHub (Mission 47, ADR-0082).

It makes a certificate authority, a certificate log and a transparency log with keys that live only in the memory of this process (or in the folder of a
throwaway machine), and writes a trust file whose name says REHEARSAL. A real server trusts ``release_trust.json`` and refuses everything made here; a
test holds that. Nothing is sent to the public log.
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

TYPE = "application/vnd.in-toto+json"
DER, SPKI = serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
NAMES = ("authority", "certificates", "log")


def _b(x: bytes) -> str:
    return base64.b64encode(x).decode()


def _pub(k: ec.EllipticCurvePrivateKey) -> bytes:
    return k.public_key().public_bytes(DER, SPKI)


def _sign(k: ec.EllipticCurvePrivateKey, data: bytes) -> bytes:
    return k.sign(data, ec.ECDSA(hashes.SHA256()))


def _utf8(s: str) -> bytes:
    raw = s.encode()
    return b"\x0c" + (bytes([len(raw)]) if len(raw) < 128 else b"\x81" + bytes([len(raw)])) + raw


class Authority:
    def __init__(self, folder: Path | None = None):
        self.keys: dict[str, ec.EllipticCurvePrivateKey] = {}
        for n in NAMES:
            f = folder / f"{n}.pem" if folder else None
            if f and f.exists():
                k = serialization.load_pem_private_key(f.read_bytes(), None)
                assert isinstance(k, ec.EllipticCurvePrivateKey)
            else:
                k = ec.generate_private_key(ec.SECP256R1())
                if f:
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            self.keys[n] = k
        cert = folder / "authority.crt" if folder else None
        self.ca = x509.load_pem_x509_certificate(cert.read_bytes()) if cert and cert.exists() else self._ca()
        if cert:
            cert.write_bytes(self.ca.public_bytes(serialization.Encoding.PEM))

    def _ca(self) -> x509.Certificate:
        name, now = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "REHEARSAL authority")]), datetime.now(timezone.utc)
        k = self.keys["authority"]
        return (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(days=60)).not_valid_after(now + timedelta(days=60))
                .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(k.public_key()), critical=False).sign(k, hashes.SHA256()))

    def trust(self, real: dict[str, Any]) -> dict[str, Any]:
        """The real trust file with this authority in place of the public one."""
        start = (datetime.now(timezone.utc) - timedelta(days=61)).strftime("%Y-%m-%dT%H:%M:%SZ")

        def log(n: str) -> dict[str, Any]:
            pub = _pub(self.keys[n])
            return {"baseUrl": "https://rehearsal.invalid", "hashAlgorithm": "SHA2_256", "logId": {"keyId": _b(hashlib.sha256(pub).digest())},
                    "publicKey": {"rawBytes": _b(pub), "keyDetails": "PKIX_ECDSA_P256_SHA_256", "validFor": {"start": start}}}

        return {**{k: v for k, v in real.items() if k != "root"}, "name": "REHEARSAL (not a real release)", "trusted_root": {
            "mediaType": "application/vnd.dev.sigstore.trustedroot+json;version=0.1", "tlogs": [log("log")], "ctlogs": [log("certificates")],
            "certificateAuthorities": [{"subject": {"organization": "REHEARSAL", "commonName": "REHEARSAL"}, "uri": "https://rehearsal.invalid",
                                        "certChain": {"certificates": [{"rawBytes": _b(self.ca.public_bytes(DER))}]}, "validFor": {"start": start}}]}}

    def _certificate(self, key: ec.EllipticCurvePrivateKey, claims: dict[int, str], identity: str, at: datetime) -> x509.Certificate:
        b = (x509.CertificateBuilder().subject_name(x509.Name([])).issuer_name(self.ca.subject).public_key(key.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(at - timedelta(minutes=1)).not_valid_after(at + timedelta(minutes=9))
             .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
             .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CODE_SIGNING]), critical=False)
             .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(self.ca.public_key()), critical=False)
             .add_extension(x509.SubjectAlternativeName([x509.UniformResourceIdentifier(identity)]), critical=True))
        for n, v in sorted(claims.items()):
            raw = v.encode() if n < 8 else _utf8(v)
            b = b.add_extension(x509.UnrecognizedExtension(x509.ObjectIdentifier(f"1.3.6.1.4.1.57264.1.{n}"), raw), critical=False)
        k = self.keys["authority"]
        body = b.sign(k, hashes.SHA256()).tbs_certificate_bytes   # what the certificate log signs: everything but its own answer
        ms, issuer = int(at.timestamp() * 1000), hashlib.sha256(_pub(k)).digest()
        said = _sign(self.keys["certificates"], struct.pack("!BBQH", 0, 0, ms, 1) + issuer + len(body).to_bytes(3, "big") + body + b"\x00\x00")
        sct = struct.pack("!B32sQH", 0, hashlib.sha256(_pub(self.keys["certificates"])).digest(), ms, 0) + b"\x04\x03" + struct.pack("!H", len(said)) + said
        one = struct.pack("!H", len(sct)) + sct
        raw = struct.pack("!H", len(one)) + one
        return b.add_extension(x509.UnrecognizedExtension(x509.ObjectIdentifier("1.3.6.1.4.1.11129.2.4.2"),
                                                          b"\x04" + (bytes([len(raw)]) if len(raw) < 128 else b"\x81" + bytes([len(raw)])) + raw),
                               critical=False).sign(k, hashes.SHA256())

    def attest(self, package: str, trust: dict[str, Any], commit: str, *, at: datetime | None = None, digest: str | None = None, **other: str) -> dict[str, Any]:
        """The proof for ``package`` as GitHub would give it. ``other``: statements of the certificate that differ (for the tests that must be refused)."""
        at = (at or datetime.now(timezone.utc)).replace(microsecond=0)
        t = {**trust, **other}
        repo, flow = f"https://github.com/{t['repository']}", f"https://github.com/{t['repository']}/{t['workflow']}@{t['ref']}"
        claims = {1: t["issuer"], 8: t["issuer"], 9: flow, 10: commit, 11: t["runner"], 12: repo, 13: commit, 14: t["ref"], 15: t["repository_id"],
                  17: t["owner_id"], 18: flow, 19: other.get("config_commit", commit), 20: other.get("trigger", t["triggers"][0]), 21: f"{repo}/actions/runs/1/attempts/1"}
        key = ec.generate_private_key(ec.SECP256R1())
        cert = self._certificate(key, claims, flow, at)
        payload = json.dumps({"_type": "https://in-toto.io/Statement/v1", "predicateType": other.get("predicate", "https://slsa.dev/provenance/v1"),
                              "subject": [{"name": "release-package.json", "digest": {"sha256": digest or hashlib.sha256(package.encode()).hexdigest()}}],
                              "predicate": {}}).encode()
        sig = _sign(key, f"DSSEv1 {len(TYPE)} {TYPE} {len(payload)} ".encode() + payload)
        body = json.dumps({"apiVersion": "0.0.1", "kind": "dsse", "spec": {
            "envelopeHash": {"algorithm": "sha256", "value": hashlib.sha256(sig).hexdigest()}, "payloadHash": {"algorithm": "sha256", "value": hashlib.sha256(payload).hexdigest()},
            "signatures": [{"signature": _b(sig), "verifier": _b(cert.public_bytes(serialization.Encoding.PEM))}]}}, separators=(",", ":")).encode()
        log, seconds = self.keys["log"], int(at.timestamp())
        key_id, root = hashlib.sha256(_pub(log)).digest(), hashlib.sha256(b"\x00" + body).digest()   # a log of one entry: the entry is its root
        note = f"rehearsal.invalid - 1\n1\n{_b(root)}\n"
        promise = json.dumps({"body": _b(body), "integratedTime": seconds, "logID": key_id.hex(), "logIndex": 0}, separators=(",", ":"), sort_keys=True).encode()
        return {"mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json", "verificationMaterial": {
            "certificate": {"rawBytes": _b(cert.public_bytes(DER))}, "timestampVerificationData": {}, "tlogEntries": [{
                "logIndex": "0", "logId": {"keyId": _b(key_id)}, "kindVersion": {"kind": "dsse", "version": "0.0.1"}, "integratedTime": str(seconds),
                "inclusionPromise": {"signedEntryTimestamp": _b(_sign(log, promise))}, "canonicalizedBody": _b(body),
                "inclusionProof": {"logIndex": "0", "rootHash": _b(root), "treeSize": "1", "hashes": [],
                                   "checkpoint": {"envelope": f"{note}\n\u2014 rehearsal.invalid {_b(key_id[:4] + _sign(log, note.encode()))}\n"}}}]},
            "dsseEnvelope": {"payload": _b(payload), "payloadType": TYPE, "signatures": [{"sig": _b(sig)}]}}

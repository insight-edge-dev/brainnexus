"""The record that lets ONE server make real AI content for clients (PROPOSED ADR-0076; config/generation_gate.py).

  python tools/release/generation_gate.py new --environment staging --manifest <release-manifest.json> --out gate.json [--days 30]
         [--evidence T19=<file> T47=<file> T50=<file>]                    production needs all three
  python tools/release/generation_gate.py sign gate.json --key <private key file> --key-id <name> --role <role>
  python tools/release/generation_gate.py verify gate.json --environment staging --manifest <release-manifest.json>

Who signs: staging = account_owner and independent_reviewer; production = these two and release_human. Always different people.
Each signs on their own computer with their own key and passes the file on. Before that, the owner registers their PUBLIC keys in
apps/backend/src/brain_nexus/config/generation_gate_signers.json and accepts ADR-0076 in DECISIONS.md, both by a reviewed change:
the server carries this list inside its release, so the record names a release that already holds the keys.

A person makes the key once, outside the repository, and keeps it:
  openssl genpkey -algorithm ed25519 -aes256 -out <folder outside the repository>/gate-key.pem
  openssl pkey -in <...>/gate-key.pem -pubout                             the public half: only this is sent to the owner

Local files only: no network. A record switches nothing on, approves no money and allows no publishing.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/backend/src"))
from brain_nexus.config import generation_gate as gg  # noqa: E402
from brain_nexus.core import release_manifest as rm  # noqa: E402


def _dump(p: Path, v: object) -> None:
    p.write_text(json.dumps(v, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def _utc(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def decision_accepted() -> bool:
    """Does DECISIONS.md itself say that people accepted ADR-0076? This program never says it for them."""
    row = next((x for x in (ROOT / "DECISIONS.md").read_text(encoding="utf-8").splitlines() if x.startswith(f"| {gg.DECISION} |")), "")
    return any(re.match(r"\s*\**ACCEPTED\b", cell) for cell in row.split("|"))


def _manifest(p: Path) -> dict:
    m = json.loads(p.read_text(encoding="utf-8"))
    if m.get("format") != rm.FORMAT or not rm.digest_ok(m) or m["source"]["uncommitted_files"]:
        raise SystemExit("refused: this is no unchanged release manifest of a clean commit (tools/release/manifest.py build)")
    return m


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    n = sub.add_parser("new")
    n.add_argument("--environment", choices=sorted(gg.REQUIRED), required=True)
    n.add_argument("--manifest", type=Path, required=True)
    n.add_argument("--out", type=Path, required=True)
    n.add_argument("--days", type=int, default=30, help=f"at most {gg.MAX_DAYS}")
    n.add_argument("--evidence", nargs="*", default=[], metavar="T19=<file>")
    s = sub.add_parser("sign")
    s.add_argument("record", type=Path)
    s.add_argument("--key", type=Path, required=True)
    s.add_argument("--key-id", required=True)
    s.add_argument("--role", choices=gg.REQUIRED["production"], required=True)
    v = sub.add_parser("verify")
    v.add_argument("record", type=Path)
    v.add_argument("--environment", choices=sorted(gg.REQUIRED), required=True)
    v.add_argument("--manifest", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.do == "new":
        if not decision_accepted():
            print(f"refused: {gg.DECISION} is not ACCEPTED in DECISIONS.md. The owner accepts it after the independent security review")
            return 2
        if not 1 <= a.days <= gg.MAX_DAYS:
            print(f"refused: --days must be 1 to {gg.MAX_DAYS}")
            return 2
        m, evidence = _manifest(a.manifest), []
        for e in a.evidence:
            gate, _, name = e.partition("=")
            f = Path(name)
            if gate not in gg.EVIDENCE["production"] or not name or not f.is_file():
                print(f"refused: {e}: write T19=<file>, T47=<file> or T50=<file>")
                return 2
            evidence.append({"gate": gate, "ref": f.name, "sha256": hashlib.sha256(f.read_bytes()).hexdigest()})
        if gone := [g for g in gg.EVIDENCE[a.environment] if g not in {e["gate"] for e in evidence}]:
            print("refused: evidence is missing for " + ", ".join(gone))
            return 2
        if a.out.exists():
            print(f"refused: {a.out} exists already")
            return 2
        now = datetime.now(timezone.utc)
        _dump(a.out, {"format": gg.FORMAT, "environment": a.environment, "decision": {"id": gg.DECISION, "status": "ACCEPTED"},
                      "release_commit": m["source"]["commit"], "release_manifest_sha256": m["manifest_sha256"], "valid_from": _utc(now),
                      "valid_until": _utc(now + timedelta(days=a.days)), "evidence": evidence, "signatures": []})
        print(f"written: {a.out}, UNSIGNED. It needs: " + ", ".join(gg.REQUIRED[a.environment]) + " (different people)")
        return 0
    record = json.loads(a.record.read_text(encoding="utf-8"))
    if a.do == "sign":
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import load_pem_private_key

        if ROOT in a.key.resolve().parents:
            print("refused: the private key lies inside the repository")
            return 2
        if record.get("format") != gg.FORMAT or a.role not in gg.REQUIRED.get(str(record.get("environment")), ()):
            print("refused: this is no such record, or this role does not sign it")
            return 2
        print("You sign: real AI content for clients may be made on the server\n"
              f"  environment {record['environment']}\n  release     {record['release_commit']}\n"
              f"  from {record['valid_from']} until {record['valid_until']}\n  as          {a.role}")
        raw = a.key.read_bytes()
        key = load_pem_private_key(raw, getpass.getpass("Passphrase of the key: ").encode() if b"ENCRYPTED" in raw else None)
        if not isinstance(key, Ed25519PrivateKey):
            print("refused: this is not an Ed25519 key")
            return 2
        at = _utc(datetime.now(timezone.utc))
        kept = [x for x in record.get("signatures") or [] if x.get("role") != a.role]
        record["signatures"] = [*kept, {"key_id": a.key_id, "role": a.role, "signed_at": at,
                                        "signature": base64.b64encode(key.sign(gg.signed_bytes(record, a.key_id, a.role, at))).decode()}]
        _dump(a.record, record)
        print(f"signed. Signatures now: {', '.join(x['role'] for x in record['signatures'])}")
        return 0
    signers = json.loads(gg.SIGNERS.read_text(encoding="utf-8"))["signers"]
    found = gg.check(record, a.environment, signers=signers, commit=_manifest(a.manifest)["source"]["commit"])
    print("\n".join(found) if found else f"OPEN: this record lets {a.environment} make real content until {record['valid_until']}")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

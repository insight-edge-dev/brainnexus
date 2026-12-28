"""Release manifest: ``build``, ``sign``, ``verify`` (Mission 44, D-16; QA501-Q10-04). Local files only: no network, no push.

  python tools/release/manifest.py build --out <folder> [--specification <its RELEASE_MANIFEST.json>]
         [--open-work <list.csv>] [--test-report <file> ...]
  python tools/release/manifest.py sign <manifest.json> --key <private key file> --key-id <name>
  python tools/release/manifest.py verify <manifest.json>

The owner creates the key once, outside the repository, and keeps it:
  openssl genpkey -algorithm ed25519 -aes256 -out <folder outside the repository>/release-key.pem
  openssl pkey -in <…>/release-key.pem -pubout
and puts only the public key into infra/deploy/release/signers.json. ``sign`` asks for the key's passphrase in the terminal;
it is never an argument, never printed and never stored. ``verify`` ends with 0 only for a valid signature.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/backend/src"))
from brain_nexus.core import release_manifest as rm  # noqa: E402


def _dump(p: Path, v: object) -> None:
    p.write_text(json.dumps(v, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--test-report", type=Path, action="append", default=[])
    b.add_argument("--specification", type=Path, help="RELEASE_MANIFEST.json of the frozen package (private; only number and digest are written)")
    b.add_argument("--open-work", type=Path, help="the private list of open work, CSV (only number, digest and counts are written)")
    s = sub.add_parser("sign")
    s.add_argument("manifest", type=Path)
    s.add_argument("--key", type=Path, required=True)
    s.add_argument("--key-id", required=True)
    v = sub.add_parser("verify")
    v.add_argument("manifest", type=Path)
    a = ap.parse_args(argv)
    if a.do == "build":
        tests = [{"name": f.name, "sha256": hashlib.sha256(f.read_bytes()).hexdigest()} for f in a.test_report]
        try:
            spec = rm.specification(a.specification) if a.specification else None
            work, broken = rm.open_work(a.open_work, ROOT) if a.open_work else (None, [])
        except (OSError, ValueError) as e:
            print(f"refused: {e}")
            return 2
        for x in broken:
            print(f"leads nowhere: {x}")
        m, bom = rm.build(ROOT, tests=tests, spec=spec, work=work)
        a.out.mkdir(parents=True, exist_ok=True)
        _dump(a.out / "release-manifest.json", m)
        _dump(a.out / "sbom.cdx.json", bom)
        print(f"written: {a.out / 'release-manifest.json'} (UNSIGNED), release {m['release']}, commit {m['source']['commit'][:12]},"
              f" {m['source']['uncommitted_files']} file(s) differ from it")
        return 0
    m = json.loads(a.manifest.read_text(encoding="utf-8"))
    side = Path(f"{a.manifest}.sig")
    if a.do == "sign":
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import load_pem_private_key

        if ROOT in a.key.resolve().parents:
            print("refused: the private key lies inside the repository")
            return 2
        if not rm.digest_ok(m) or m["source"]["uncommitted_files"]:
            print("refused: the manifest was changed, or files differ from the commit it names")
            return 2
        raw = a.key.read_bytes()
        key = load_pem_private_key(raw, getpass.getpass("Passphrase of the key: ").encode() if b"ENCRYPTED" in raw else None)
        if not isinstance(key, Ed25519PrivateKey):
            print("refused: this is not an Ed25519 key")
            return 2
        at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        _dump(side, {"key_id": a.key_id, "signed_at": at, "algorithm": "ed25519",
                     "signature": base64.b64encode(key.sign(rm.signed_bytes(m, a.key_id, at))).decode()})
        print(f"written: {side}")
        return 0
    listed = json.loads((ROOT / rm.SIGNERS).read_text(encoding="utf-8"))["signers"]
    state, words = rm.signature_state(m, json.loads(side.read_text(encoding="utf-8")) if side.is_file() else None, listed)
    print(f"{state}: {words}")
    return 0 if state == "VALID" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

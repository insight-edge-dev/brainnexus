"""Off-host revocation tombstone ledger operations (Mission 39 lane I; QA501-Q07-03; sandbox, pre-T00).

  python scripts/tombstone_ledger.py verify  [--min-records N]   # strict verify of the off-host copy (+ local)
  python scripts/tombstone_ledger.py export                      # append the local ledger's new records off-host
  python scripts/tombstone_ledger.py restore-local               # re-create a LOST local ledger from the copy

Reads BN_PROTO_AUDIT_HMAC_KEY / BN_PROTO_AUDIT_KEY_ID (HMAC; never printed), BN_TOMBSTONE_LEDGER_PATH (local) and
BN_TOMBSTONE_OFFHOST_* (memory/revocation_offhost.py). Run ``export`` before each backup (after
``revocation.sync_ledger``) and after an outage of the object store; revocations also export on write.
Prints counts and status words only. Exit 0 ok, 2 invalid/diverged/missing, 1 usage/configuration error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.memory import revocation, revocation_offhost  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=["verify", "export", "restore-local"])
    ap.add_argument("--min-records", type=int, default=0, help="records the copy must cover (independent count)")
    a = ap.parse_args(argv)
    key_hex, key_id = os.environ.get("BN_PROTO_AUDIT_HMAC_KEY"), os.environ.get("BN_PROTO_AUDIT_KEY_ID")
    if not key_hex or not key_id:
        print(json.dumps({"status": "CONFIG_ERROR", "reason": "BN_PROTO_AUDIT_HMAC_KEY/BN_PROTO_AUDIT_KEY_ID unset"}))
        return 1
    try:
        key = bytes.fromhex(key_hex)
        off = revocation_offhost.OffHostLedger.from_env(key, key_id)
    except (ValueError, revocation.LedgerError) as e:
        print(json.dumps({"status": "CONFIG_ERROR", "reason": str(e)}))
        return 1
    if off is None:
        print(json.dumps({"status": "NOT_CONFIGURED", "reason": "BN_TOMBSTONE_OFFHOST_BACKEND is off"}))
        return 1
    lp = (os.environ.get(revocation.LEDGER_ENV) or "").strip()
    local = revocation.TombstoneLedger(Path(lp), key, key_id) if lp else None
    try:
        if a.command == "export":
            if local is None:
                print(json.dumps({"status": "CONFIG_ERROR", "reason": f"{revocation.LEDGER_ENV} unset"}))
                return 1
            print(json.dumps({"status": "EXPORTED", **off.export(local)}))
            return 0
        if a.command == "restore-local":
            if local is None:
                print(json.dumps({"status": "CONFIG_ERROR", "reason": f"{revocation.LEDGER_ENV} unset"}))
                return 1
            print(json.dumps({"status": "RESTORED", "records": off.restore_local(local.path)}))
            return 0
        rep = off.verify(min_seq=a.min_records)
        out = {"status": "VERIFIED", "records": rep["total"], "segments": rep["segments"], "heads": rep["heads"]}
        if local is not None:
            loc = local.records()
            diverged = any(x["mac"] != y["mac"] for x, y in zip(loc, rep["records"]))
            out.update({"local_records": len(loc), "behind_local": max(0, len(loc) - rep["total"]),
                        "ahead_of_local": max(0, rep["total"] - len(loc)), "diverged": diverged})
            if diverged:
                out["status"] = "DIVERGED"
                print(json.dumps(out))
                return 2
        print(json.dumps(out))
        return 0
    except revocation.LedgerError as e:
        print(json.dumps({"status": "INVALID", "reason": str(e)}))
        return 2


if __name__ == "__main__":
    sys.exit(main())

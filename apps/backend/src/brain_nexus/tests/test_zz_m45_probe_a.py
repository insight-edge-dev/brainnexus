"""Temporary: the named pieces of the full stage, with their plan and measurements in the log."""
import base64
import json
import zlib

from brain_nexus.tests import test_m44_real_benchmark_db as T
from brain_nexus.tests.test_m41_le_benchmark_live_db import _no_network, scope  # noqa: F401
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401

FULL = True


def show(root, tag):
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.stat().st_size > 4_000_000:
            continue
        b = p.read_bytes()
        if p.name in ("script.json", "creative_spec.json") or (b[:1] == b"{" and b'"production"' in b and b'"brief_sha256"' in b):
            print("ZZ", tag, p.name, len(b), base64.b64encode(zlib.compress(b, 9)).decode(), flush=True)


def test_probe(owner, tmp_path):  # noqa: F811
    x = owner("probe", only=("D09", "D03", "D08"))
    try:
        v = x.command()
        if FULL:
            x.decide("full")
            v = x.command("full")
    finally:
        show(tmp_path / "runs", "run")
        show(tmp_path / "store", "store")
    d = T.by(v)
    found = [f"{pid}: {h}" for pid, i in d.items() for h in i["mandatory_holds"] if not h.startswith(("R-", "C-WORDING"))]
    print("YY", json.dumps(found, ensure_ascii=False))
    assert not found, "\n".join(found)

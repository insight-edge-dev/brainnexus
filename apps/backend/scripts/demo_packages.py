"""Write complete SYNTHETIC demonstration packages for the six content types (home lane C; sandbox, pre-T00).

    python -I scripts/demo_packages.py --out <dir> [--type whatsapp|shorts|longform|static|carousel|presenter|all]
                                       [--small]

Offline and deterministic: the real local renderers (Pillow + FFmpeg) and the real W08/W09/W10 step handlers run on a
fixed synthetic topic. No database, no API, no gateway: every image / speech / presenter request is prepared and
recorded as NOT_SENT, so zero provider requests, zero network calls and zero spend. Every file is synthetic and
publish BLOCKED; a package is a demonstration, never evidence or an approval.

``--out`` must be outside the repository (and so outside ``.local``). ``--small`` renders videos at 1/4 size (faster;
the PROPOSED profile QA then fails honestly, so those packages are reported incomplete).
Exit code 0 when every requested package is complete, 1 otherwise, 2 on a refused output directory.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("BN_CONFIG_FILES", "0")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.agents.central_brain.production_package import CONTENT_TYPES  # noqa: E402

REPO = Path(__file__).resolve().parents[3]


def refused_out(out: Path, repo: Path = REPO) -> str | None:
    """Why ``out`` is refused (inside the repository / ``.local``), or None."""
    o, r = out.resolve(), repo.resolve()
    if o == r or r in o.parents:
        return "refusing to write inside the repository (including .local); choose an external --out directory"
    if ".local" in o.parts:
        return "refusing to write into a .local directory"
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--type", default="all", choices=[*CONTENT_TYPES, "all"])
    ap.add_argument("--small", action="store_true", help="render videos at 1/4 size (faster; QA fails honestly)")
    a = ap.parse_args(argv)
    why = refused_out(a.out)
    if why:
        print(why, file=sys.stderr)
        return 2
    from brain_nexus.media.render.demo_packages import build_demo_packages

    types = list(CONTENT_TYPES) if a.type == "all" else [a.type]
    idx = build_demo_packages(a.out.resolve(), types, small=a.small)
    for t, p in idx["packages"].items():
        state = "COMPLETE" if p["complete"] else f"INCOMPLETE missing={p['missing']} failing={p['failing']}"
        print(f"{t:10s} {state}  files={p['files']}  provider_tasks_prepared={p['provider_tasks_prepared']}")
    print(json.dumps({"provider_requests_sent": idx["provider_requests_sent"], "network_calls": idx["network_calls"],
                      "published": idx["published"], "synthetic": idx["synthetic"], "out": str(a.out.resolve())}))
    return 0 if idx["all_complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

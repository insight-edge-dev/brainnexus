"""Export deterministic OpenAPI to packages/contracts/openapi.json (PROTOTYPE; the single authoritative copy).

Usage: uv run python scripts/export_openapi.py [--check]
No database connection is made. Keys are sorted so regeneration is byte-stable.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # apps/backend
REPO = ROOT.parents[1]  # monorepo root
sys.path.insert(0, str(ROOT / "src"))

OUT = REPO / "packages" / "contracts" / "openapi.json"


def render() -> str:
    # create_app only builds route metadata here; it never opens a DB connection.
    os.environ.setdefault("BN_ENV", "dev")
    os.environ["BN_CONFIG_FILES"] = "0"  # hermetic: never read a developer's root .env while exporting
    os.environ.setdefault("BN_PROTO_APP_PASSWORD", "export-only-placeholder-not-a-secret")
    os.environ.setdefault("BN_PROTO_DEV_TOKENS", "{}")
    from brain_nexus.app import create_app  # noqa: E402
    from brain_nexus.core.release_manifest import RELEASE  # noqa: E402

    schema = create_app().openapi()
    schema["info"] = {
        "title": "BRAIN NEXUS sandbox prototype API",
        "version": RELEASE,
        "description": (
            "PROTOTYPE /sandbox/v1 contract (docs/sandbox/SANDBOX_API_SURFACE.md). "
            "Not T04 and not the frozen /v501 baseline. Synthetic data and mock providers only."
        ),
    }
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def main() -> int:
    content = render()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != content:
            print("stale: packages/contracts/openapi.json")
            return 1
        print("ok")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(content, encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

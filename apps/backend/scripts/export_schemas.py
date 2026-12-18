"""Export canonical JSON Schemas to packages/schemas/ (PROTOTYPE).

Usage: uv run python scripts/export_schemas.py [--check]
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # apps/backend
REPO = ROOT.parents[1]  # monorepo root
sys.path.insert(0, str(ROOT / "src"))

from brain_nexus.core.contracts import EXPORTED_MODELS, SCHEMA_VERSION  # noqa: E402

OUT = REPO / "packages" / "schemas"


def render() -> dict[str, str]:
    files = {}
    for name, model in EXPORTED_MODELS.items():
        schema = model.model_json_schema(mode="validation")
        schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
        schema["$comment"] = f"PROTOTYPE schema {SCHEMA_VERSION}; generated from brain_nexus.core.contracts; not frozen"
        files[f"{name}.schema.json"] = json.dumps(schema, indent=2, sort_keys=True) + "\n"
    files["VERSION"] = SCHEMA_VERSION + "\n"
    return files


def main() -> int:
    check = "--check" in sys.argv
    OUT.mkdir(exist_ok=True)
    stale = []
    for fname, content in render().items():
        path = OUT / fname
        if check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                stale.append(fname)
        else:
            path.write_text(content, encoding="utf-8", newline="\n")
    if stale:
        print("stale:", ", ".join(stale))
        return 1
    print("ok" if check else f"wrote {len(render())} files to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

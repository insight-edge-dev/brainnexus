"""Regenerate the real-benchmark provider readiness matrix (Mission 41 Lane E, operator-approved beyond RC4).

Offline: runs the existing ``readiness`` tools WITHOUT ``--db`` (no database, no network: each reports
``network_calls: 0``) and the YouTube presence-only config readiness, keeps only check names, statuses, codes and
presence booleans (never a value, an identifier or an account id) and writes the 5 providers x 15 checks matrix.

  apps/backend/.venv/Scripts/python.exe apps/backend/scripts/m41_provider_readiness.py [--out PATH] [--check]

``--check`` compares with the committed file and exits 1 when it differs (nothing is written).
Exit 0 = written / unchanged. The matrix is a plan, not an authorization.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parents[1]
sys.path.insert(0, str(BACKEND / "src"))

DEFAULT_OUT = REPO / "docs" / "sandbox" / "M41_PROVIDER_READINESS.json"
CLI = {"openai": ("staging_eval.py", "readiness"), "elevenlabs": ("elevenlabs_tool.py", "readiness"),
       "heygen": ("heygen_tool.py", "readiness"), "cloudinary": ("cloudinary_tool.py", "readiness")}


def _last_report(stdout: str) -> dict[str, Any] | None:
    found = None
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and ("ready" in obj or "status" in obj):
            found = obj
    return found


def run_tool(provider: str) -> dict[str, Any]:
    script, cmd = CLI[provider]
    p = subprocess.run([sys.executable, str(BACKEND / "scripts" / script), cmd], cwd=str(REPO), capture_output=True,
                       text=True, timeout=180, check=False)
    rep = _last_report(p.stdout)
    if rep is None:
        return {"ready": False, "network_calls": 0, "checks": [],
                "missing": [f"TOOL_OUTPUT_UNREADABLE_EXIT_{p.returncode}"]}
    return rep


def youtube_readiness() -> dict[str, Any]:
    from brain_nexus.publishing.youtube.config import load_youtube_config

    try:
        return load_youtube_config().readiness()
    except Exception as e:  # noqa: BLE001 - a config error is reported by its code only
        return {"status": "NOT_READY", "credentials": {}, "reasons": [{"code": getattr(e, "code", "CONFIG_INVALID")}]}


def build(generated_on: str) -> dict[str, Any]:
    from brain_nexus.media.benchmark import costs, readiness
    from brain_nexus.media.benchmark.definition import definition

    tools = {prov: readiness.reduce_tool(prov, run_tool(prov)) for prov in CLI}
    tools["youtube"] = readiness.reduce_tool("youtube", youtube_readiness())
    d = definition()
    live = {s.role: s.live_provider for s in d.samples if s.live_provider}
    plan = costs.stage_plan("first", live, backend="cloudinary", live_scope=True)
    out = readiness.matrix(tools, plan=plan, generated_on=generated_on)
    out["definition"] = {"version": d.version, "definition_sha256": d.definition_sha256}
    out["first_stage_plan"] = {k: plan[k] for k in ("stage_maximum", "estimated_known_usd_low",
                                                    "estimated_known_usd_high", "pending_owner", "conflicts")}
    out["tools_reduced"] = tools
    out["plan_lines"] = plan["lines"]
    out["generator"] = "apps/backend/scripts/m41_provider_readiness.py (offline: tools without --db)"
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--check", action="store_true", help="compare with the existing file; write nothing")
    args = ap.parse_args(argv)
    out = Path(args.out)
    today = datetime.now(timezone.utc).date().isoformat()
    rep = build(today)
    if args.check:
        try:
            cur = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(json.dumps({"event": "m41-provider-readiness", "check": "MISSING", "path": str(out)}))
            return 1
        same = {k: v for k, v in cur.items() if k != "generated_on"} == \
            {k: v for k, v in rep.items() if k != "generated_on"}
        print(json.dumps({"event": "m41-provider-readiness", "check": "UNCHANGED" if same else "DIFFERS",
                          "network_calls": 0}))
        return 0 if same else 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    shown = out.resolve().relative_to(REPO).as_posix() if out.resolve().is_relative_to(REPO) else out.as_posix()
    print(json.dumps({"event": "m41-provider-readiness", "written": shown, "counts": rep["counts"],
                      "ready_for_live_first_stage": rep["ready_for_live_first_stage"], "network_calls": 0},
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

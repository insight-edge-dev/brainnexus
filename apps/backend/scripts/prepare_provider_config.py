"""Generate the git-ignored OpenAI provider configuration from the verified templates (Batch 9 lane 1). No network.

Writes (never committed; ``.local/`` is git-ignored):

* ``.local/providers.json`` (or ``BN_PROVIDER_CONFIG`` from the runtime environment, or ``--out``): every eligible
  purpose route, the generic (operation, complexity) routes and the per-model rate snapshots, built from
  ``apps/backend/config/providers.example.json`` + ``apps/backend/config/openai_models.example.json``. Every model id
  and rate carries ``source: AI_DOCS_READ`` (read by an AI agent from the official OpenAI docs; see
  ``_generated.sources``): **never routable or admissible** until a named owner runs ``./dev.sh openai owner-verify``.
  ``providers.openai.enabled`` stays ``false``; the registry decision stays NOT approved.
* ``.local/provider_gateway.json`` (``--gateway-out``): gateway settings with NO registry decision override.

Idempotent: an identical existing file is left alone (``UNCHANGED``); a different existing file is never overwritten
without ``--force`` (then it is first copied to ``<name>.bak-<UTC timestamp>``). Never reads or writes ``.env`` and
never reads a secret (the API key stays an env var *name*).

Usage (repository root): ``./dev.sh openai prepare-config [--force]``
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

BACKEND = Path(__file__).resolve().parents[1]
TEMPLATE = BACKEND / "config" / "providers.example.json"
MODELS = BACKEND / "config" / "openai_models.example.json"
VERIFIED_AT = "2026-12-25"  # Mission 44: official pages read again (was 2026-12-21)
GENERATOR = "apps/backend/scripts/prepare_provider_config.py"

# Generic (operation, complexity) -> economical docs-read choice. Never steps up past the purpose's own choice.
GENERIC_ROUTES: dict[tuple[str, str], str] = {
    ("text", "simple"): "gpt-6-luna", ("text", "standard"): "gpt-6-luna", ("text", "complex"): "gpt-6.2-sol",
    ("structured", "simple"): "gpt-6-luna", ("structured", "standard"): "gpt-6-luna",
    ("structured", "complex"): "gpt-6.2-sol",
    ("reasoning", "simple"): "gpt-6.2-sol", ("reasoning", "standard"): "gpt-6.2-sol",
    ("reasoning", "complex"): "gpt-6.2-sol",
    ("embedding", "simple"): "text-embedding-3-small", ("embedding", "standard"): "text-embedding-3-small",
    ("embedding", "complex"): "text-embedding-3-small",
    # Final mission fm-2-ai: speech over the Realtime API (adapter realtime path; /v1/audio/speech models deprecated)
    ("speech", "simple"): "gpt-realtime-2.1-mini", ("speech", "standard"): "gpt-realtime-2.1-mini",
    ("speech", "complex"): "gpt-realtime-2.1-mini",
}
# Mission 44: the image guide now publishes the output cost per size and quality, so each ceiling below is that figure
# plus the longest prompt (``models[IMAGE_MODEL].image_ceilings``, AI_DOCS_READ until the owner verifies it). ``xhigh``
# and ``max`` have no ceiling here, so the gateway refuses them.
IMAGE_MODEL = "gpt-image-2.6-sunburst"
IMAGE_SIZES = ("1024x1024", "1024x1536", "1536x1024")
IMAGE_QUALITIES = ("low", "medium", "high")
IMAGE_SOURCE = "https://developers.openai.com/api/docs/guides/image-generation"


def build_config(template: dict[str, Any], models: dict[str, Any], generated_at: str) -> dict[str, Any]:
    """Pure: the generated provider config (AI_DOCS_READ everywhere, enabled false). Raises on template drift."""
    out = copy.deepcopy(template)
    out["providers"]["openai"]["enabled"] = False
    by_purpose = {p["purpose"]: p for p in models["purposes"]}
    sources: set[str] = set()
    for pr in out.get("purpose_routes", []):
        doc = by_purpose.get(pr["purpose"])
        if doc is None or not doc.get("recommended_model_id") or doc.get("blocker"):
            pr["warnings"] = list(pr.get("warnings") or []) + ([f"BLOCKED: {doc['blocker']}"[:300]]
                                                                if doc and doc.get("blocker") else [])
            continue
        pr.update(model_id=doc["recommended_model_id"], source="AI_DOCS_READ", verified_at=VERIFIED_AT)
        sources.add(doc["source_url"])
    for r in out.get("routes", []):
        m = GENERIC_ROUTES.get((r["operation"], r["complexity"]))
        if m:
            r.update(model_id=m, source="AI_DOCS_READ", verified_at=VERIFIED_AT)
    rates, provenance = [], {}
    for mid in sorted({*GENERIC_ROUTES.values(), *(p["model_id"] for p in out["purpose_routes"] if p.get("model_id"))}):
        m = models["models"].get(mid)
        snap = (m or {}).get("proposed_rate_snapshot")
        if not snap:
            raise ValueError(f"no docs-read rate snapshot for routed model {mid}")
        rates.append({**snap, "source": "AI_DOCS_READ"})
        provenance[mid] = {"source_urls": m["source_urls"], "usd_per_1m": m["usd_per_1m"],
                           "verified_at": m.get("verified_at", VERIFIED_AT), "verification": "AI_DOCS_READ"}
        sources.update(m["source_urls"])
    out["rates"] = rates
    read = {(c["size"], c["quality"]): c["max_microcredits_per_image"]
            for c in (models["models"].get(IMAGE_MODEL) or {}).get("image_ceilings") or []}
    out["image_cost_ceilings"] = [
        {"provider_id": "openai", "model_id": IMAGE_MODEL, "size": s, "quality": q,
         "max_microcredits_per_image": read.get((s, q)),
         "source": "AI_DOCS_READ" if (s, q) in read else "PENDING_OWNER", "source_url": IMAGE_SOURCE}
        for s in IMAGE_SIZES for q in IMAGE_QUALITIES]
    sources.add(IMAGE_SOURCE)
    out["_generated"] = {
        "generator": GENERATOR, "generated_at": generated_at, "verified_at": VERIFIED_AT,
        "verification": "AI_DOCS_READ", "owner_verified": False, "registry_decision": "NOT_APPROVED",
        "provider_enabled": False, "microcredit_usd_proposed": models.get("microcredit_usd_proposed"),
        "rate_provenance": provenance, "sources": sorted(sources),
        "next": "./dev.sh openai owner-verify (named owner, interactive terminal) re-checks the official pages and "
                "turns AI_DOCS_READ into OWNER_VERIFIED; until then nothing is routable or admissible",
        "blocked": {"multimodal_input": "image inputs need an OWNER_VERIFIED image_input_max_units_per_image on the "
                                        "model's rate (vision multiplier for gpt-6-luna / gpt-6.2-sol not "
                                        "published) -> requests with image parts refused (COST_UNKNOWN)"},
        "speech": "gpt-realtime-2.1-mini over the Realtime API (providers.openai.realtime_speech_models); the legacy "
                  "/v1/audio/speech endpoint is OFF (tts-1, tts-1-hd, gpt-4o-mini-tts shut down 2027-01-06)",
    }
    return out


GATEWAY_SETTINGS: dict[str, Any] = {
    "_comment": "Generated by apps/backend/scripts/prepare_provider_config.py (Batch 9 lane 1). No registry decision "
                "override: the provider stays NOT approved until a named owner runs ./dev.sh openai authorize. Never "
                "put a secret here (env var names only).",
    # a detailed picture takes minutes, a presenter clip is polled until it is ready: a shorter wait would turn a paid
    # render into an UNCERTAIN one
    "timeouts": {"openai": {"connect_timeout_s": 5.0, "request_timeout_s": 240.0},
                 "elevenlabs": {"connect_timeout_s": 5.0, "request_timeout_s": 120.0},
                 "heygen": {"connect_timeout_s": 10.0, "request_timeout_s": 1500.0}},
    "total_deadline_s": 1800.0,
    "max_attempts": 3, "max_concurrency": {"openai": 2, "elevenlabs": 2, "heygen": 1},
    "registry_decision_overrides": {},
}


def write_json(path: Path, data: dict[str, Any], *, force: bool, stamp: str) -> str:
    """CREATED | UNCHANGED | EXISTS (refused, no --force) | REPLACED (backup written first)."""
    body = json.dumps(data, indent=2, sort_keys=False) + "\n"
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if _comparable(old) == _comparable(body):
            return "UNCHANGED"
        if not force:
            return "EXISTS"
        backup = path.with_name(f"{path.name}.bak-{stamp}")
        backup.write_text(old, encoding="utf-8")
        path.write_text(body, encoding="utf-8")
        return "REPLACED"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return "CREATED"


def _comparable(body: str) -> Any:
    try:
        d = json.loads(body)
    except ValueError:
        return body
    if isinstance(d, dict) and isinstance(d.get("_generated"), dict):
        d = {**d, "_generated": {k: v for k, v in d["_generated"].items() if k != "generated_at"}}
    return d


def main(argv: list[str] | None = None, *, now: datetime | None = None) -> int:
    from brain_nexus.connectors import gateway_policy as gp
    from brain_nexus.connectors import model_routing as mr
    from brain_nexus.connectors.provider_setup import provider_config_path

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=None, help="provider config path (default BN_PROVIDER_CONFIG or .local/providers.json)")
    ap.add_argument("--gateway-out", default=None, help="gateway settings path (default .local/provider_gateway.json)")
    ap.add_argument("--force", action="store_true", help="replace a different existing file (a backup is kept)")
    args = ap.parse_args(argv)
    ts = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    cfg = build_config(json.loads(TEMPLATE.read_text(encoding="utf-8")),
                       json.loads(MODELS.read_text(encoding="utf-8")), ts)
    # validate with the real loaders before writing anything (fail closed)
    mr.routes_from(cfg), mr.rates_from(cfg), mr.purpose_routes_from(cfg), mr.image_ceilings_from(cfg)
    out = Path(args.out) if args.out else provider_config_path(os.environ)
    gw_out = Path(args.gateway_out) if args.gateway_out else Path(os.environ.get(gp.CONFIG_ENV) or gp.DEFAULT_CONFIG_PATH)
    results = {"providers": (out.name, write_json(out, cfg, force=args.force, stamp=ts)),
               "provider_gateway": (gw_out.name, write_json(gw_out, GATEWAY_SETTINGS, force=args.force, stamp=ts))}
    print(json.dumps({"event": "prepare-config", "files": {k: {"file": f, "result": r} for k, (f, r) in
                                                         results.items()},
                      "verification": "AI_DOCS_READ", "owner_verified": False, "provider_enabled": False,
                      "registry_decision": "NOT_APPROVED", "network_calls": 0,
                      "next": "./dev.sh openai readiness --human"}, sort_keys=True))
    return 2 if any(r == "EXISTS" for _, r in results.values()) else 0


if __name__ == "__main__":
    sys.exit(main())

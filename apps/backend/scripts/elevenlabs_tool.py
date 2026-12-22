"""ElevenLabs narration tooling (Mission 39 lane E, sandbox, pre-T00). Never spends; never prints a secret.

  readiness [--db]          what is still missing before one bounded ElevenLabs staging narration (exit 2 while missing)
  estimate (--chars N | --script-file F) [--usd-per-1k X] [--language en|hi]
                            character accounting, segmentation, duration and cost bound (configured rate, or a
                            planning rate you pass). Zero network.
  prepare-config [--force]  add a DISABLED, PENDING_OWNER elevenlabs section/route/rate to .local/providers.json
                            (backup kept). Not an approval; the owner then fills the rate and runs owner-verify.
  voice-check [--language en|hi]
                            HUMAN ONLY (interactive terminal, no AI/CI marker): free read-only API reads
                            (GET /v1/voices/{id}, GET /v1/models) proving the configured voices exist and the model
                            lists the languages. Real network calls; the AI never runs them.

Human records reuse the guarded activation CLI: ``./dev.sh elevenlabs owner-verify|authorize|billing-approve|go|...``
(``scripts/openai_activation.py --provider elevenlabs``).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

EXIT_OK, EXIT_MISSING = 0, 2
PROVIDER = "elevenlabs"
DOC_SOURCES = ["https://elevenlabs.io/docs/api-reference/text-to-speech/convert",
               "https://elevenlabs.io/docs/models", "https://elevenlabs.io/pricing/api",
               "https://elevenlabs.io/docs/api-reference/voices/get",
               "https://elevenlabs.io/docs/api-reference/models/list"]
# AI-read planning figure (pricing/api, 2026-12-22): "$0.08 per 1K characters" for Multilingual v2. Never a rate.
DOCS_READ_USD_PER_1K = 0.08


def emit(obj: dict[str, Any]) -> None:
    print(json.dumps(obj, sort_keys=True, default=str), flush=True)


def _config_path() -> Path:
    from brain_nexus.connectors.provider_setup import provider_config_path

    return provider_config_path(os.environ)


def _load(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _route(data: dict[str, Any]) -> dict[str, Any] | None:
    return next((r for r in data.get("routes", []) or [] if r.get("provider_id") == PROVIDER
                 and r.get("operation") == "speech"), None)


def _rate(data: dict[str, Any], model: str | None) -> dict[str, Any] | None:
    return next((r for r in data.get("rates", []) or [] if r.get("provider_id") == PROVIDER
                 and r.get("model_id") == model), None)


ACTIONS: dict[str, tuple[int, str, str]] = {
    "PROVIDER_CONFIG_MISSING": (0, "operator (technical)", "./dev.sh elevenlabs prepare-config"),
    "PURCHASE_PENDING": (1, "owner", "choose an ElevenLabs plan with API access (elevenlabs.io); create an API key"),
    "CREDENTIAL_ABSENT": (2, "owner", "put ELEVENLABS_API_KEY in the root .env with an editor (never echoed)"),
    "VOICE_CHECK_PENDING": (3, "owner (human terminal)", "./dev.sh elevenlabs voice-check --language en and --language "
                                                         "hi (free reads: voice exists, model lists the language)"),
    "VOICE_CONSENT_MISSING": (4, "owner", "record voice consent in .local/elevenlabs_voices.json (template "
                                          "apps/backend/config/elevenlabs_voices.example.json) for each voice + brand"),
    "ROUTE_PENDING_OWNER": (5, "owner", "edit .local/providers.json: the elevenlabs speech route model_id "
                                        "(eleven_multilingual_v2), source OWNER_VERIFIED"),
    "RATE_PENDING_OWNER": (5, "owner", "same edit: rate unit 'character', input_microcredits_per_unit = USD per "
                                       "character x 1e6 from YOUR plan's price page; source OWNER_VERIFIED"),
    "MODEL_MISMATCH": (5, "owner", "the routed model must equal providers.elevenlabs.model_id / ELEVENLABS_MODEL_ID"),
    "OWNER_VERIFICATION_PENDING": (6, "owner (account_owner)", "./dev.sh elevenlabs owner-verify --name \"<full name>\" "
                                                               "--actor-id <id> --evidence-ref <ref>"),
    "PROVIDER_APPROVAL_MISSING": (7, "owner (account_owner)", "./dev.sh elevenlabs authorize ... --models "
                                                              "eleven_multilingual_v2"),
    "HUMAN_AUTHORIZATION_MISSING": (7, "owner (account_owner)", "(written by authorize)"),
    "BILLING_APPROVAL_MISSING": (8, "independent billing_approver", "./dev.sh elevenlabs billing-approve ... "
                                 "--max-microcredits <chars x rate> --operator-id <id> --operator-name \"...\""),
    "HUMAN_GO_MISSING": (9, "owner, not the operator", "./dev.sh elevenlabs go ... --max-requests 1 "
                                                       "--max-microcredits <bound>"),
    "REAL_EXECUTION_DISABLED": (10, "operator, run time only", "BN_PROVIDER_REAL_ENABLED=1 for the single run, then unset"),
}


def readiness(env: Any, *, data: dict[str, Any] | None, consents: dict[str, Any], voice_check_done: bool,
              db_codes: list[str] | None) -> dict[str, Any]:
    from brain_nexus.connectors.adapters.elevenlabs_adapter import elevenlabs_config_from

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, code: str, detail: str) -> None:
        checks.append({"check": name, "status": "PASS" if ok else "FAIL", "code": None if ok else code,
                       "detail": detail})

    sec = ((data or {}).get("providers") or {}).get(PROVIDER)
    check("provider_config", sec is not None, "PROVIDER_CONFIG_MISSING", "providers.elevenlabs section in the config")
    cfg = None
    try:
        cfg = elevenlabs_config_from(data or {}, environ=env)
    except ValueError as e:
        checks.append({"check": "provider_config_valid", "status": "FAIL", "code": "PROVIDER_CONFIG_INVALID",
                       "detail": str(e)[:200]})
    key_env = (sec or {}).get("api_key_env") or "ELEVENLABS_API_KEY"
    check("api_key", bool(env.get(key_env)), "CREDENTIAL_ABSENT", f"{key_env} present (boolean only)")
    route = _route(data or {})
    model = route.get("model_id") if route and route.get("source") == "OWNER_VERIFIED" else None
    check("route", bool(model), "ROUTE_PENDING_OWNER", "OWNER_VERIFIED elevenlabs speech route")
    if model and cfg is not None:
        check("model_matches_config", model == cfg.model_id, "MODEL_MISMATCH",
              "routed model equals the adapter model")
    rate = _rate(data or {}, model or (cfg.model_id if cfg else None))
    check("rate", bool(rate) and rate.get("source") == "OWNER_VERIFIED" and rate.get("unit") == "character"
          and isinstance(rate.get("input_microcredits_per_unit"), int), "RATE_PENDING_OWNER",
          "OWNER_VERIFIED per-character rate for the routed model")
    check("adapter_enabled", bool(cfg and cfg.enabled), "OWNER_VERIFICATION_PENDING",
          "providers.elevenlabs.enabled (set by owner-verify)")
    voices = dict(cfg.voice_ids) if cfg else {}
    covered = sorted(lang for lang, v in voices.items() if v in consents)
    check("voice_consent", bool(voices) and set(covered) == set(voices), "VOICE_CONSENT_MISSING",
          f"consent on record for {covered or 'no'} language voice(s) of {sorted(voices)}")
    check("voice_check", voice_check_done, "VOICE_CHECK_PENDING",
          "voice availability + model language check run by a human (free reads)")
    check("real_execution_flag", env.get("BN_PROVIDER_REAL_ENABLED") == "1", "REAL_EXECUTION_DISABLED",
          "BN_PROVIDER_REAL_ENABLED=1 only for the run")
    if db_codes is None:
        checks.append({"check": "activation_records", "status": "NOT_CHECKED", "code": "DB_NOT_CHECKED",
                       "detail": "run with --db for owner-verify / authorize / billing / GO records"})
    else:
        for c in db_codes:
            checks.append({"check": "activation_records", "status": "FAIL", "code": c, "detail": "activation record"})
    missing = sorted({c["code"] for c in checks if c["status"] != "PASS" and c["code"]})
    if "CREDENTIAL_ABSENT" in missing:
        missing.append("PURCHASE_PENDING")
    steps = sorted({ACTIONS[c] for c in missing if c in ACTIONS})
    return {"event": "elevenlabs-readiness", "provider": PROVIDER, "ready": not missing, "checks": checks,
            "missing": missing, "voices": voices, "model_id": cfg.model_id if cfg else None,
            "next_actions": [{"order": o, "who": w, "action": a} for o, w, a in steps], "network_calls": 0}


def estimate(chars: int, *, language: str, usd_per_1k: float | None, data: dict[str, Any] | None,
             env: Any) -> dict[str, Any]:
    from brain_nexus.connectors.adapters.elevenlabs_adapter import elevenlabs_config_from
    from brain_nexus.media.voice_tasks import estimate_duration_s, segment_script

    cfg = elevenlabs_config_from(data or {}, environ=env)
    limit = cfg.char_limit() or 1
    segs = segment_script(["x" * chars], max_chars=limit)
    out: dict[str, Any] = {"event": "elevenlabs-estimate", "characters": chars, "language": language,
                           "model_id": cfg.model_id, "segment_limit": limit, "requests": len(segs),
                           "duration": estimate_duration_s(chars), "billing_unit": "character",
                           "note": "billed per character (pricing/api: per 1K characters); a model multiplier may "
                                   "apply (models API model_rates.character_cost_multiplier)", "network_calls": 0}
    rate = _rate(data or {}, cfg.model_id)
    per = rate.get("input_microcredits_per_unit") if rate else None
    out["configured_rate"] = ({"source": rate.get("source"), "microcredits_per_char": per,
                               "worst_case_microcredits": chars * per, "worst_case_usd": round(chars * per / 1e6, 4)}
                              if isinstance(per, int) else None)
    if usd_per_1k is not None:
        out["planning_rate"] = {"usd_per_1k_chars": usd_per_1k, "usd": round(chars / 1000 * usd_per_1k, 4),
                                "note": "planning only: confirm on YOUR plan's price page"}
    out["docs_read_reference"] = {"usd_per_1k_chars": DOCS_READ_USD_PER_1K, "source": DOC_SOURCES[2],
                                  "read_at": "2026-12-22", "status": "AI_DOCS_READ (never admissible as a rate)"}
    return out


def merge_section(data: dict[str, Any], *, force: bool) -> tuple[dict[str, Any], bool]:
    import copy

    out = copy.deepcopy(data)
    provs = out.setdefault("providers", {})
    if PROVIDER in provs and not force:
        return out, False
    provs[PROVIDER] = {"_comment": "ElevenLabs P07 SCOPE_AFTER_APPROVAL. Disabled until owner-verify. Voice ids are "
                                   "non-secret; every voice still needs a recorded consent.",
                       "enabled": False, "api_key_env": "ELEVENLABS_API_KEY", "model_id": "eleven_multilingual_v2",
                       "output_format": "mp3_44100_128", "max_chars_per_request": 5000}
    out["routes"] = [r for r in out.get("routes", []) or [] if r.get("provider_id") != PROVIDER] + [
        {"provider_id": PROVIDER, "operation": "speech", "complexity": c, "model_id": None, "verified_at": None,
         "source": "PENDING_OWNER"} for c in ("simple", "standard", "complex")]
    out["rates"] = [r for r in out.get("rates", []) or [] if r.get("provider_id") != PROVIDER] + [
        {"provider_id": PROVIDER, "model_id": "eleven_multilingual_v2", "version": "pending-owner",
         "unit": "character", "input_microcredits_per_unit": None, "output_microcredits_per_unit": 0,
         "source": "PENDING_OWNER"}]
    out.setdefault("_generated", {})[PROVIDER] = {
        "added_at": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"), "verification": "PENDING_OWNER",
        "doc_sources": DOC_SOURCES, "docs_read_usd_per_1k_chars": DOCS_READ_USD_PER_1K,
        "note": "plan-specific credit deduction; the owner copies the rate of their own plan"}
    return out, True


def cmd_prepare_config(args: argparse.Namespace) -> int:
    from brain_nexus.connectors import model_routing as mr

    path = _config_path()
    data = _load(path)
    if data is None:
        emit({"event": "refused", "codes": ["PROVIDER_CONFIG_MISSING"], "next": "./dev.sh openai prepare-config "
              "(creates the shared provider config first)", "network_calls": 0})
        return EXIT_MISSING
    new, changed = merge_section(data, force=args.force)
    if not changed:
        emit({"event": "prepare-config", "result": "UNCHANGED (elevenlabs section exists; --force to reset)",
              "network_calls": 0})
        return EXIT_OK
    mr.routes_from(new), mr.rates_from(new)  # fail closed before writing
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path.with_name(f"{path.name}.bak-{stamp}").write_bytes(path.read_bytes())
    path.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
    emit({"event": "prepare-config", "result": "ELEVENLABS_SECTION_ADDED", "provider_enabled": False,
          "route": "PENDING_OWNER", "rate": "PENDING_OWNER", "backup": f"{path.name}.bak-{stamp}",
          "warning": "the config hash changed: any earlier owner verification must be re-done",
          "next": "./dev.sh elevenlabs readiness", "network_calls": 0})
    return EXIT_OK


def _voice_check_marker() -> Path:
    from brain_nexus.config.environment import REPO_ROOT

    return REPO_ROOT / ".local" / "elevenlabs_voice_check.json"


def finish_voice_check(results: dict[str, list[str]], *, path: Path | None = None) -> int:
    """Record the verdict of a HUMAN-run voice check (also used by tests with fake results; no network)."""
    ok = all(not v for v in results.values())
    target = path or _voice_check_marker()
    if ok:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({"checked_at": datetime.now(timezone.utc).isoformat(), "results": results},
                                     indent=1), encoding="utf-8")
    emit({"event": "elevenlabs-voice-check", "ok": ok, "results": results,
          "recorded": str(target.name) if ok else None})
    return EXIT_OK if ok else EXIT_MISSING


def cmd_voice_check(args: argparse.Namespace) -> int:  # pragma: no cover - real network, human only
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from openai_activation import human_guard

    from brain_nexus.connectors.adapters.elevenlabs_adapter import (ElevenLabsClient, elevenlabs_config_from,
                                                                     model_check, voice_check)
    from brain_nexus.connectors.provider_types import ProviderError

    if (why := human_guard(sys.stdin, sys.stdout, os.environ)) is not None:
        emit({"event": "refused", "codes": [why], "reasons": ["voice/model reads are real API calls: a human runs them"],
              "network_calls": 0})
        return EXIT_MISSING
    cfg = elevenlabs_config_from(_load(_config_path()) or {})
    client = ElevenLabsClient(cfg)
    if not client.configured:
        emit({"event": "refused", "codes": ["CREDENTIAL_ABSENT"], "network_calls": 0})
        return EXIT_MISSING
    langs = [args.language] if args.language else sorted(cfg.voice_ids)
    results: dict[str, list[str]] = {}
    try:
        models = client.list_models()
        results["model"] = model_check(models, model_id=cfg.model_id, languages=langs)
        for lang in langs:
            results[f"voice_{lang}"] = voice_check(client.get_voice(cfg.voice_ids[lang]), language=lang,
                                                   model_id=cfg.model_id)
    except ProviderError as e:
        emit({"event": "error", "kind": e.kind.value, "message": e.message})
        return EXIT_MISSING
    return finish_voice_check(results)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--tenant", default="tenant-sandbox")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("readiness")
    r.add_argument("--db", action="store_true")
    e = sub.add_parser("estimate")
    g = e.add_mutually_exclusive_group(required=True)
    g.add_argument("--chars", type=int)
    g.add_argument("--script-file")
    e.add_argument("--language", default="en", choices=["en", "hi"])
    e.add_argument("--usd-per-1k", type=float)
    p = sub.add_parser("prepare-config")
    p.add_argument("--force", action="store_true")
    v = sub.add_parser("voice-check")
    v.add_argument("--language", choices=["en", "hi"])
    return ap


def _db_codes(data: dict[str, Any] | None, tenant: str) -> list[str]:  # pragma: no cover - needs the sandbox DB
    import hashlib

    from brain_nexus.config.settings import load_settings
    from brain_nexus.connectors import activation_b91 as act
    from brain_nexus.infra.db import Database

    settings = load_settings()
    db = Database(settings.app_dsn())
    path = _config_path()
    sha = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    route = _route(data or {})
    with db.scoped(tenant, None) as conn:
        probs = act.activation_problems(conn, tenant, PROVIDER, config_sha256=sha,
                                        model_ids=[route.get("model_id") if route else None])
    return sorted({p["code"] for p in probs})


def main(argv: list[str] | None = None) -> int:
    from brain_nexus.config.environment import bootstrap_environment

    args = build_parser().parse_args(argv)
    bootstrap_environment()
    if args.cmd == "readiness":
        from brain_nexus.media.voice_tasks import load_consents

        data = _load(_config_path())
        try:
            consents = load_consents()
        except ValueError as e:
            emit({"event": "refused", "codes": ["CONSENT_REGISTRY_INVALID"], "reasons": [str(e)[:200]]})
            return EXIT_MISSING
        out = readiness(os.environ, data=data, consents=consents, voice_check_done=_voice_check_marker().is_file(),
                        db_codes=_db_codes(data, args.tenant) if args.db else None)
        emit(out)
        return EXIT_OK if out["ready"] else EXIT_MISSING
    if args.cmd == "estimate":
        chars = args.chars if args.chars is not None else len(Path(args.script_file).read_text(encoding="utf-8"))
        if not 1 <= chars <= 200_000:
            emit({"event": "refused", "codes": ["SCRIPT_LENGTH"], "reasons": ["1..200000 characters"]})
            return EXIT_MISSING
        try:
            emit(estimate(chars, language=args.language, usd_per_1k=args.usd_per_1k, data=_load(_config_path()),
                          env=os.environ))
        except ValueError as e:
            emit({"event": "refused", "codes": ["PROVIDER_CONFIG_INVALID"], "reasons": [str(e)[:200]]})
            return EXIT_MISSING
        return EXIT_OK
    if args.cmd == "prepare-config":
        return cmd_prepare_config(args)
    return cmd_voice_check(args)


if __name__ == "__main__":
    sys.exit(main())

"""HeyGen pilot tooling (2026-12-21 office HeyGen lane, sandbox, pre-T00). Never spends; never prints a secret.

  readiness [--db]          what is still missing before one bounded HeyGen staging render (exit 2 while missing)
  estimate (--chars N | --script-file F) [--speed S] [--increment 60] [--usd-per-minute X] [--clips N]
                            conservative duration + cost bound (configured rate, or a planning rate you pass)
  prepare-config [--force]  add a DISABLED, PENDING_OWNER heygen section/route/rates to .local/providers.json
                            (backup kept). Not an approval; the owner then fills the rates and runs owner-verify.
  catalog avatars|voices|wallet [--public]
                            HUMAN ONLY (interactive terminal, no AI/CI marker): free, read-only HeyGen API reads to
                            choose consented avatars/voices and check the prepaid balance. Real network calls.

Human records reuse the guarded activation CLI: ``./dev.sh heygen owner-verify|authorize|billing-approve|go|...``
(``scripts/openai_activation.py --provider heygen``).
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
PROVIDER = "heygen"
CANDIDATE_ENGINES = ("heygen-avatar-6-turbo", "heygen-avatar-6")  # docs-named; owner picks one and verifies its rate
PRICING_SOURCES = ["https://help.heygen.com/en/articles/10060327-heygen-api-pricing-credits-explained",
                   "https://platform.heygen.com/pricing (sign-in required: per-operation API prices)",
                   "https://developers.heygen.com/docs/usage-limits", "https://developers.heygen.com/docs/service-tier"]


def emit(obj: dict[str, Any]) -> None:
    print(json.dumps(obj, sort_keys=True, default=str), flush=True)


def _repo_root() -> Path:
    from brain_nexus.config.environment import REPO_ROOT

    return REPO_ROOT


def _config_path() -> Path:
    from brain_nexus.connectors.provider_setup import provider_config_path

    return provider_config_path(os.environ)


def _consents_path() -> Path:
    return _repo_root() / ".local" / "heygen_avatars.json"


def _load(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _heygen_rates(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in data.get("rates", []) or [] if r.get("provider_id") == PROVIDER]


def _routed_engine(data: dict[str, Any]) -> str | None:
    for r in data.get("routes", []) or []:
        if r.get("provider_id") == PROVIDER and r.get("operation") == "video" and r.get("source") == "OWNER_VERIFIED":
            return r.get("model_id")
    return None


# ---- readiness -------------------------------------------------------------------------------------------------------
ACTIONS: dict[str, tuple[int, str, str]] = {
    "PROVIDER_CONFIG_MISSING": (0, "operator (technical)", "./dev.sh heygen prepare-config"),
    "PURCHASE_PENDING": (1, "owner", "buy HeyGen API credits (Pay-As-You-Go wallet, $5 minimum) on platform.heygen.com;"
                                     " create an API key there"),
    "CREDENTIAL_ABSENT": (2, "owner", "put HEYGEN_API_KEY in the root .env with an editor (never echoed)"),
    "CONSENT_MISSING": (3, "owner", "choose avatar(s) (./dev.sh heygen catalog avatars) and record consent in "
                                    ".local/heygen_avatars.json (template apps/backend/config/heygen_avatars.example.json)"),
    "ENGINE_PENDING_OWNER": (4, "owner", "edit .local/providers.json: providers.heygen.engine_resolutions + the "
                                         "heygen video route model_id (one engine) and its per-second rate copied "
                                         "from the signed-in pricing page; source OWNER_VERIFIED"),
    "RATE_PENDING_OWNER": (4, "owner", "same edit: rate unit 'second', output_microcredits_per_unit = USD/s x 1e6"),
    "OWNER_VERIFICATION_PENDING": (5, "owner (account_owner)",
                                   "./dev.sh heygen owner-verify --name \"<full name>\" --actor-id <id> --evidence-ref <ref>"),
    "PROVIDER_APPROVAL_MISSING": (6, "owner (account_owner)", "./dev.sh heygen authorize --name ... --actor-id ... "
                                                              "--evidence-ref ... --models <engine>"),
    "HUMAN_AUTHORIZATION_MISSING": (6, "owner (account_owner)", "(written by authorize)"),
    "BILLING_APPROVAL_MISSING": (7, "independent billing_approver", "./dev.sh heygen billing-approve ... "
                                 "--max-microcredits <clip bound x rate> --operator-id <id> --operator-name \"...\""),
    "HUMAN_GO_MISSING": (8, "owner, not the operator", "./dev.sh heygen go ... --operator-id <id> --max-requests 1 "
                                                       "--max-microcredits <bound>"),
    "REAL_EXECUTION_DISABLED": (9, "operator, run time only", "BN_PROVIDER_REAL_ENABLED=1 for the single run, then unset"),
}


def readiness(env: dict[str, str] | os._Environ, *, data: dict[str, Any] | None, consents: dict[str, Any],
              db_codes: list[str] | None) -> dict[str, Any]:
    from brain_nexus.connectors.adapters.heygen_adapter import heygen_config_from

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, code: str, detail: str) -> None:
        checks.append({"check": name, "status": "PASS" if ok else "FAIL", "code": None if ok else code,
                       "detail": detail})

    sec = ((data or {}).get("providers") or {}).get(PROVIDER)
    check("provider_config", sec is not None, "PROVIDER_CONFIG_MISSING", "providers.heygen section in the config")
    cfg = None
    if sec is not None:
        try:
            cfg = heygen_config_from(data or {})
        except ValueError as e:
            checks.append({"check": "provider_config_valid", "status": "FAIL", "code": "PROVIDER_CONFIG_INVALID",
                           "detail": str(e)[:200]})
    key_env = (sec or {}).get("api_key_env") or "HEYGEN_API_KEY"
    check("api_key", bool(env.get(key_env)), "CREDENTIAL_ABSENT", f"{key_env} present (boolean only)")
    engine = _routed_engine(data or {})
    check("engine", bool(engine) and cfg is not None and engine in cfg.engine_resolutions, "ENGINE_PENDING_OWNER",
          "an OWNER_VERIFIED heygen video route whose engine has a pinned resolution")
    rate = next((r for r in _heygen_rates(data or {}) if r.get("model_id") == engine), None)
    check("rate", bool(rate) and rate.get("source") == "OWNER_VERIFIED" and rate.get("unit") == "second"
          and isinstance(rate.get("output_microcredits_per_unit"), int), "RATE_PENDING_OWNER",
          "OWNER_VERIFIED per-second rate for the routed engine")
    check("adapter_enabled", bool(cfg and cfg.enabled), "OWNER_VERIFICATION_PENDING",
          "providers.heygen.enabled (set by owner-verify)")
    check("consent", bool(consents), "CONSENT_MISSING", f"{len(consents)} consented avatar(s) on record")
    real = env.get("BN_PROVIDER_REAL_ENABLED") == "1"
    check("real_execution_flag", real, "REAL_EXECUTION_DISABLED", "BN_PROVIDER_REAL_ENABLED=1 only for the run")
    if db_codes is None:
        checks.append({"check": "activation_records", "status": "NOT_CHECKED", "code": "DB_NOT_CHECKED",
                       "detail": "run with --db for owner-verify / authorize / billing / GO records"})
    else:
        for c in db_codes:
            checks.append({"check": "activation_records", "status": "FAIL", "code": c, "detail": "activation record"})
    missing = sorted({c["code"] for c in checks if c["status"] != "PASS" and c["code"]})
    if "CREDENTIAL_ABSENT" in missing:
        missing.append("PURCHASE_PENDING")
    steps = sorted({(ACTIONS[c][0], ACTIONS[c][1], ACTIONS[c][2]) for c in missing if c in ACTIONS})
    return {"event": "heygen-readiness", "provider": PROVIDER, "ready": not missing, "checks": checks,
            "missing": missing, "next_actions": [{"order": o, "who": w, "action": a} for o, w, a in steps],
            "network_calls": 0}


def _db_codes(data: dict[str, Any] | None, tenant: str) -> list[str]:  # pragma: no cover - needs the sandbox DB
    import hashlib

    from brain_nexus.config.settings import load_settings
    from brain_nexus.connectors import activation_b91 as act
    from brain_nexus.infra.db import Database

    settings = load_settings()
    db = Database(settings.app_dsn())
    path = _config_path()
    sha = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    engine = _routed_engine(data or {})
    with db.scoped(tenant, None) as conn:
        probs = act.activation_problems(conn, tenant, PROVIDER, config_sha256=sha, model_ids=[engine])
    return sorted({p["code"] for p in probs})


# ---- estimate ---------------------------------------------------------------------------------------------------------
def estimate(chars: int, *, speed: float, increment: int, usd_per_minute: float | None, clips: int,
             data: dict[str, Any] | None) -> dict[str, Any]:
    from brain_nexus.media.video_tasks import MIN_CHARS_PER_S, duration_bound_s

    bound = duration_bound_s("x" * chars, speed=speed, billing_increment_s=increment)
    typical = round(chars / 14.0 / speed, 1)  # ~14 chars/s typical narration (planning figure, not a bound)
    out: dict[str, Any] = {"event": "heygen-estimate", "script_chars": chars, "speed": speed,
                           "billing_increment_s": increment, "bound_seconds": bound, "typical_seconds": typical,
                           "assumption": f"bound = ceil(chars / ({MIN_CHARS_PER_S} x speed)) + 3 s, rounded up to the "
                                         "increment; HeyGen bills output duration", "network_calls": 0}
    engine = _routed_engine(data or {})
    rate = next((r for r in _heygen_rates(data or {}) if r.get("model_id") == engine), None)
    if rate and isinstance(rate.get("output_microcredits_per_unit"), int):
        per_s = rate["output_microcredits_per_unit"]
        out["configured_rate"] = {"engine": engine, "source": rate.get("source"), "microcredits_per_s": per_s,
                                  "worst_case_microcredits_per_clip": bound * per_s,
                                  "worst_case_usd_per_clip": round(bound * per_s / 1e6, 4)}
    else:
        out["configured_rate"] = None
    if usd_per_minute is not None:
        per_clip = bound / 60.0 * usd_per_minute
        out["planning_rate"] = {"usd_per_minute": usd_per_minute, "worst_case_usd_per_clip": round(per_clip, 4),
                                "typical_usd_per_clip": round(typical / 60.0 * usd_per_minute, 4),
                                "clips": clips, "worst_case_usd_total": round(per_clip * clips, 2),
                                "note": "planning only: confirm the rate on the signed-in pricing page"}
    return out


# ---- prepare-config ----------------------------------------------------------------------------------------------------
def merge_heygen_section(data: dict[str, Any], *, force: bool) -> tuple[dict[str, Any], bool]:
    import copy

    out = copy.deepcopy(data)
    provs = out.setdefault("providers", {})
    if PROVIDER in provs and not force:
        return out, False
    provs[PROVIDER] = {"_comment": "HeyGen P06 SCOPE_AFTER_APPROVAL. Disabled until owner-verify. engine_resolutions "
                                   "pins ONE resolution per engine; its per-second rate is verified for that resolution.",
                       "enabled": False, "api_key_env": "HEYGEN_API_KEY", "engine_resolutions": {},
                       "billing_increment_s": 60, "poll_interval_s": 10,
                       "download_host_suffixes": ["heygen.ai", "heygen.com"]}
    out["routes"] = [r for r in out.get("routes", []) or [] if r.get("provider_id") != PROVIDER] + [
        {"provider_id": PROVIDER, "operation": "video", "complexity": "standard", "model_id": None,
         "verified_at": None, "source": "PENDING_OWNER"}]
    out["rates"] = [r for r in out.get("rates", []) or [] if r.get("provider_id") != PROVIDER] + [
        {"provider_id": PROVIDER, "model_id": e, "version": "pending-owner", "unit": "second",
         "input_microcredits_per_unit": 0, "output_microcredits_per_unit": None, "source": "PENDING_OWNER"}
        for e in CANDIDATE_ENGINES]
    gen = out.setdefault("_generated", {})
    gen["heygen"] = {"added_at": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"), "verification": "PENDING_OWNER",
                     "pricing_sources": PRICING_SOURCES,
                     "note": "the per-engine price table is only on the signed-in dashboard; nothing is AI-priced"}
    return out, True


def cmd_prepare_config(args: argparse.Namespace) -> int:
    from brain_nexus.connectors import model_routing as mr

    path = _config_path()
    data = _load(path)
    if data is None:
        emit({"event": "refused", "codes": ["PROVIDER_CONFIG_MISSING"], "next": "./dev.sh openai prepare-config "
              "(creates the shared provider config first)", "network_calls": 0})
        return EXIT_MISSING
    new, changed = merge_heygen_section(data, force=args.force)
    if not changed:
        emit({"event": "prepare-config", "result": "UNCHANGED (heygen section exists; --force to reset)",
              "network_calls": 0})
        return EXIT_OK
    mr.routes_from(new), mr.rates_from(new)  # fail closed before writing
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path.with_name(f"{path.name}.bak-{stamp}").write_bytes(path.read_bytes())
    path.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
    emit({"event": "prepare-config", "result": "HEYGEN_SECTION_ADDED", "provider_enabled": False,
          "route": "PENDING_OWNER", "rates": "PENDING_OWNER", "backup": f"{path.name}.bak-{stamp}",
          "warning": "the config hash changed: any earlier owner verification must be re-done",
          "next": "./dev.sh heygen readiness", "network_calls": 0})
    return EXIT_OK


# ---- catalog (human only, free reads) ----------------------------------------------------------------------------------
def cmd_catalog(args: argparse.Namespace) -> int:  # pragma: no cover - real network, human only
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from openai_activation import human_guard

    from brain_nexus.connectors.adapters.heygen_adapter import HeyGenClient, heygen_config_from
    from brain_nexus.connectors.provider_types import ProviderError

    if (why := human_guard(sys.stdin, sys.stdout, os.environ)) is not None:
        emit({"event": "refused", "codes": [why], "reasons": ["catalog reads are real API calls: a human runs them"],
              "network_calls": 0})
        return EXIT_MISSING
    data = _load(_config_path()) or {}
    try:
        client = HeyGenClient(heygen_config_from(data))
    except ValueError:
        emit({"event": "refused", "codes": ["PROVIDER_CONFIG_MISSING"], "next": "./dev.sh heygen prepare-config"})
        return EXIT_MISSING
    if not client.configured:
        emit({"event": "refused", "codes": ["CREDENTIAL_ABSENT"], "network_calls": 0})
        return EXIT_MISSING
    try:
        if args.what == "avatars":
            rows = [vars(a) for a in client.list_avatar_looks(ownership=None if args.public else "private")]
        elif args.what == "voices":
            rows = [vars(v) for v in client.list_voices(voice_type="public" if args.public else "private")]
        else:
            rows = [vars(client.wallet())]
    except ProviderError as e:
        emit({"event": "error", "kind": e.kind.value, "message": e.message})
        return EXIT_MISSING
    emit({"event": f"heygen-catalog-{args.what}", "count": len(rows), "items": rows,
          "note": "free read-only API call; choosing an avatar still requires recorded consent"})
    return EXIT_OK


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
    e.add_argument("--speed", type=float, default=1.0)
    e.add_argument("--increment", type=int, default=60)
    e.add_argument("--usd-per-minute", type=float)
    e.add_argument("--clips", type=int, default=1)
    p = sub.add_parser("prepare-config")
    p.add_argument("--force", action="store_true")
    c = sub.add_parser("catalog")
    c.add_argument("what", choices=["avatars", "voices", "wallet"])
    c.add_argument("--public", action="store_true")
    return ap


def main(argv: list[str] | None = None) -> int:
    from brain_nexus.config.environment import bootstrap_environment

    args = build_parser().parse_args(argv)
    bootstrap_environment()
    if args.cmd == "readiness":
        from brain_nexus.media.video_tasks import load_consents

        data = _load(_config_path())
        try:
            consents = load_consents(_consents_path())
        except ValueError as e:
            emit({"event": "refused", "codes": ["CONSENT_REGISTRY_INVALID"], "reasons": [str(e)[:200]]})
            return EXIT_MISSING
        out = readiness(os.environ, data=data, consents=consents,
                        db_codes=_db_codes(data, args.tenant) if args.db else None)
        emit(out)
        return EXIT_OK if out["ready"] else EXIT_MISSING
    if args.cmd == "estimate":
        chars = args.chars if args.chars is not None else len(Path(args.script_file).read_text(encoding="utf-8"))
        if not 1 <= chars <= 5000:
            emit({"event": "refused", "codes": ["SCRIPT_LENGTH"], "reasons": ["1..5000 characters (HeyGen limit)"]})
            return EXIT_MISSING
        emit(estimate(chars, speed=args.speed, increment=args.increment, usd_per_minute=args.usd_per_minute,
                      clips=args.clips, data=_load(_config_path())))
        return EXIT_OK
    if args.cmd == "prepare-config":
        return cmd_prepare_config(args)
    return cmd_catalog(args)


if __name__ == "__main__":
    sys.exit(main())

"""HeyGen pilot tooling (2026-12-21 office HeyGen lane, sandbox, pre-T00). Never spends; never prints a secret.

  readiness [--db]          what is still missing before one bounded HeyGen staging render (exit 2 while missing)
  estimate (--chars N | --script-file F) [--speed S] [--increment 60] [--usd-per-minute X] [--clips N]
                            conservative duration + cost bound (configured rate, or a planning rate you pass)
  prepare-config [--force]  add a DISABLED, PENDING_OWNER heygen section/route/rates to .local/providers.json
                            (backup kept). Not an approval; the owner then fills the rates and runs owner-verify.
  catalog avatars|voices|wallet [--public]
                            HUMAN ONLY (interactive terminal, no AI/CI marker): free, read-only HeyGen API reads to
                            choose consented avatars/voices and check the prepaid balance. Real network calls.
                            home lane B: the response shapes are validated and cached (git-ignored
                            .local/heygen_catalog.json) for Content Studio selection; ``--no-cache`` prints only.
  catalog-show              offline summary of the cached catalog (zero network).

  smoke-plan --brand B --avatar A --voice V [--usd-per-minute X] [--write]
                            home lane B: PREPARE (never execute) the smallest real smoke test: one clip, the shortest
                            script, its duration + cost bound, the prerequisite checks and the exact human commands.
                            ``--write`` stores the request body in .local/heygen_smoke_request.json. Zero network.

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


# ---- smoke-plan (home lane B) ---------------------------------------------------------------------------------------
SMOKE_SCRIPT = "This is a short test clip for a sandbox check. Educational content only."
SMOKE_TASK_ID = "heygen-smoke-1"


def smoke_plan(*, brand: str, avatar: str, voice: str, usd_per_minute: float | None, data: dict[str, Any] | None,
               consents: dict[str, Any], env: Any) -> dict[str, Any]:
    """The one-clip smoke test, fully specified and gated. Never sends anything."""
    inc = ((data or {}).get("providers", {}).get("heygen", {}) or {}).get("billing_increment_s", 60)
    inc = inc if isinstance(inc, int) and not isinstance(inc, bool) and 1 <= inc <= 60 else 60
    est = estimate(len(SMOKE_SCRIPT), speed=1.0, increment=inc, usd_per_minute=usd_per_minute, clips=1, data=data)
    body = {"brand_id": brand, "provider_id": "heygen", "submit": True, "workflow_id": "W08",
            "video": {"task_id": SMOKE_TASK_ID, "script": SMOKE_SCRIPT, "avatar_id": avatar, "voice_id": voice,
                      "aspect_ratio": "16:9", "use": "presenter_segment"}}
    ready = readiness(env, data=data, consents=consents, db_codes=None)
    bound_usd = (est.get("configured_rate") or {}).get("worst_case_usd_per_clip")
    max_micro = (est.get("configured_rate") or {}).get("worst_case_microcredits_per_clip")
    commands = [
        "./dev.sh sandbox backup",
        "./dev.sh heygen readiness --db            # must be READY except BN_PROVIDER_REAL_ENABLED",
        "./dev.sh heygen smoke-plan --brand <brand> --avatar <avatar_id> --voice <voice_id> --write",
        f"./dev.sh heygen billing-approve ... --max-microcredits {max_micro or '<bound x rate>'} --per-request "
        f"{max_micro or '<bound x rate>'} ...   # independent billing approver",
        f"./dev.sh heygen go ... --max-requests 1 --max-microcredits {max_micro or '<bound x rate>'}   # owner",
        "# operator, ONE request, then immediately unset the flag and restart without it:",
        "BN_PROVIDER_REAL_ENABLED=1 ./dev.sh up",
        "curl -sS -X POST http://127.0.0.1:8000/sandbox/v1/creative/video/presenter "
        "-H \"Authorization: Bearer $BN_SANDBOX_TOKEN\" -H 'Content-Type: application/json' "
        "--data @.local/heygen_smoke_request.json",
        "./dev.sh stop && ./dev.sh up              # flag unset again",
        "curl -sS 'http://127.0.0.1:8000/sandbox/v1/creative/video/presenter/jobs?brand_id=<brand>' "
        "-H \"Authorization: Bearer $BN_SANDBOX_TOKEN\"",
        "./dev.sh heygen reconcile ... --request-key <media:video:...> --actual-microcredits <from the HeyGen wallet>",
    ]
    return {"event": "heygen-smoke-plan", "executed": False, "network_calls": 0, "clips": 1,
            "script_chars": len(SMOKE_SCRIPT), "bound_seconds": est["bound_seconds"],
            "typical_seconds": est["typical_seconds"], "configured_rate": est.get("configured_rate"),
            "planning_rate": est.get("planning_rate"), "worst_case_usd": bound_usd,
            "consent_recorded": avatar in consents, "readiness": {"ready": ready["ready"],
                                                                   "missing": ready.get("missing", [])},
            "request_body": body, "commands": commands,
            "stop": ["./dev.sh heygen kill --reason ...", "./dev.sh heygen revoke --what ALL --reason ..."],
            "note": "PREPARED ONLY. Running it needs the owner purchase, consent, owner-verified rate, billing "
                    "approval and named-human GO; the AI never runs it."}


def cmd_smoke_plan(args: argparse.Namespace) -> int:
    from brain_nexus.media.video_tasks import load_consents

    try:
        consents = load_consents(_consents_path())
    except ValueError:
        consents = {}
    out = smoke_plan(brand=args.brand, avatar=args.avatar, voice=args.voice, usd_per_minute=args.usd_per_minute,
                     data=_load(_config_path()), consents=consents, env=os.environ)
    if args.write:
        target = _repo_root() / ".local" / "heygen_smoke_request.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(out["request_body"], indent=2) + "\n", encoding="utf-8")
        out["written"] = ".local/heygen_smoke_request.json"
    emit(out)
    return EXIT_OK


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
    more = None
    try:
        if args.what == "avatars":
            looks, _bad, more = client.read_avatar_looks(ownership="public" if args.public else "private")
            rows = [vars(a) for a in looks]
        elif args.what == "voices":
            rows = [vars(v) for v in client.list_voices(voice_type="public" if args.public else "private")]
        else:
            rows = [vars(client.wallet())]
    except ProviderError as e:
        emit({"event": "error", "kind": e.kind.value, "message": e.message})
        return EXIT_MISSING
    return finish_catalog(args.what, rows, scope="public" if args.public else "private", cache=not args.no_cache,
                          complete=None if more is None else not more)


def finish_catalog(what: str, rows: list[dict[str, Any]], *, scope: str, cache: bool,
                   path: Path | None = None, complete: bool | None = None) -> int:
    """Validate the response shapes; cache them (git-ignored ``.local/heygen_catalog.json``) unless ``--no-cache``.
    Runs after a HUMAN-run read only; also used by the tests with fake rows (no network)."""
    from brain_nexus.media import presenter_catalog as pc

    try:
        items, skipped = pc.keep_valid(what, rows) if what != "wallet" else (pc.validate_rows(what, rows), 0)
        if rows and not items:
            raise pc.CatalogError("no usable row")
    except pc.CatalogError as e:
        emit({"event": "refused", "codes": ["CATALOG_SHAPE_INVALID"], "reasons": [str(e)[:200]],
              "note": "the response did not match the expected shape; nothing was cached"})
        return EXIT_MISSING
    out: dict[str, Any] = {"event": f"heygen-catalog-{what}", "count": len(items), "skipped": skipped, "items": items,
                           "note": "free read-only API call; choosing an avatar still requires recorded consent"}
    if cache:
        out["cache"] = pc.write_cache(what, items, scope=scope, path=path, complete=complete)
    emit(out)
    return EXIT_OK


def cmd_catalog_show(args: argparse.Namespace) -> int:
    """Offline: summary of the cached catalog (no network, no key)."""
    from brain_nexus.media import presenter_catalog as pc

    try:
        cache = pc.load_cache()
    except pc.CatalogError as e:
        emit({"event": "catalog-show", "state": "INVALID", "reason": str(e)[:200], "network_calls": 0})
        return EXIT_MISSING
    if cache is None:
        emit({"event": "catalog-show", "state": "UNAVAILABLE", "network_calls": 0,
              "next": "a human runs ./dev.sh heygen catalog avatars|voices|wallet"})
        return EXIT_MISSING
    emit({"event": "catalog-show", "state": "CACHED", "network_calls": 0,
          **{k: {"count": len(cache[k]["items"]), "fetched_at": cache[k]["fetched_at"], "scope": cache[k]["scope"]}
             for k in ("avatars", "voices", "wallet") if k in cache}})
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
    s = sub.add_parser("smoke-plan")
    s.add_argument("--brand", required=True)
    s.add_argument("--avatar", required=True)
    s.add_argument("--voice", required=True)
    s.add_argument("--usd-per-minute", type=float)
    s.add_argument("--write", action="store_true")
    c = sub.add_parser("catalog")
    c.add_argument("what", choices=["avatars", "voices", "wallet"])
    c.add_argument("--public", action="store_true")
    c.add_argument("--no-cache", action="store_true", help="print only; do not write .local/heygen_catalog.json")
    sub.add_parser("catalog-show")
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
    if args.cmd == "smoke-plan":
        return cmd_smoke_plan(args)
    if args.cmd == "catalog-show":
        return cmd_catalog_show(args)
    return cmd_catalog(args)


if __name__ == "__main__":
    sys.exit(main())

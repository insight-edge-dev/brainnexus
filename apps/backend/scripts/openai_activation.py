"""Genuine human actions for the first controlled OpenAI staging evaluation (Batch 9 lane 1). No network, no spend.

Each recording command refuses unless (1) it runs in an interactive terminal (stdin AND stdout are TTYs), (2) no
known AI-agent / CI session marker is set, and (3) the human types the exact confirmation phrase printed, which
contains their full name, the action and a fresh random code. A non-interactive agent therefore cannot complete them.
They record the named human (actor id, full name, role), timestamp, scope, evidence reference and expiry in the
append-only ``provider_activation_records`` (+ ``staging_eval_authorizations``), which the gateway checks.

  owner-verify     owner (account_owner): confirm the AI_DOCS_READ model ids/prices in the provider config; the
                   file becomes OWNER_VERIFIED (+ adapter enabled; a backup is kept) and its SHA-256 is recorded.
  authorize        owner (account_owner): provider approval for the staging evaluation + model allow-list + the
                   named-human staging authorization; writes the registry decision override (gateway settings file).
  billing-approve  independent billing_approver (not the authorizer, not the operator): total/request/run/daily
                   limits <= the USD 15 proposal (lower allowed), expiry <= 7 days.
  go               named human (account_owner, not the operator): GO for ONE bounded run (requests, microcredits).
  revoke           anyone: end GO / PROVIDER_APPROVE / BILLING_APPROVE / OWNER_VERIFY / ALL (never blocked).
  kill             anyone: emergency shutdown of the tenant's staging evaluation (resume needs an authorizer).
  status           read-only: the live records.

Identity limit: the terminal attestation proves an interactive human typed the phrase; it is not an authenticated
identity. The authenticated path is OIDC + MFA (Lane 6 / T00). Every record is reviewable in the audit log.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

EXIT_OK, EXIT_REFUSED = 0, 2
PROVIDER = "openai"
# Environment markers of non-human sessions (AI coding agents, CI). Presence refuses every recording command.
AGENT_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_AGENT_SDK", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED",
                 "CURSOR_AGENT", "AIDER_MODEL", "GITHUB_ACTIONS", "CI")


def emit(obj: dict[str, Any]) -> None:
    print(json.dumps(obj, sort_keys=True, default=str), flush=True)


def human_guard(stdin: Any, stdout: Any, environ: dict[str, str] | os._Environ) -> str | None:
    """None when an interactive human terminal is plausible; else a stable refusal code."""
    if any(environ.get(m) for m in AGENT_MARKERS):
        return "AGENT_OR_CI_SESSION"
    try:
        if not (stdin.isatty() and stdout.isatty()):
            return "INTERACTIVE_TERMINAL_REQUIRED"
    except (AttributeError, ValueError, OSError):
        return "INTERACTIVE_TERMINAL_REQUIRED"
    return None


def confirm(action: str, full_name: str, *, stdin: Any, stdout: Any, environ: Any,
            input_fn: Callable[[str], str] = input, code: str | None = None) -> str | None:
    """Print the exact phrase and read it back. None = confirmed; else the refusal code."""
    if (why := human_guard(stdin, stdout, environ)) is not None:
        return why
    code = code or secrets.token_hex(3).upper()
    phrase = f"I {' '.join(full_name.split())} {action} {code}"
    print(f"\nType exactly this line to confirm (anything else cancels):\n\n    {phrase}\n", file=stdout, flush=True)
    try:
        typed = input_fn("> ")
    except EOFError:
        return "CONFIRMATION_NOT_TYPED"
    return None if typed.strip() == phrase else "CONFIRMATION_MISMATCH"


# ---- wiring (DB) -----------------------------------------------------------------------------------------------------
def _db_and_settings():  # pragma: no cover - needs the target database
    from brain_nexus.config.settings import load_settings
    from brain_nexus.infra.db import Database

    settings = load_settings()
    return Database(settings.app_dsn()), settings


def _principal(actor_id: str, role: str, tenant: str, human: bool = True):
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope

    return Principal(actor_id=actor_id, roles=frozenset({role}), scope=Scope(tenant_id=tenant, brand_id=None,
                                                                             property_id=None), human=human)


def _human(args: argparse.Namespace, role: str):
    from brain_nexus.connectors.activation_b91 import Human

    return Human(actor_id=args.actor_id, full_name=" ".join(args.name.split()), role=role,
                 attestation="TTY_TYPED_PHRASE")


def _expires(days: float = 0, hours: float = 0) -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=days, hours=hours)


def _config_path() -> Path:
    from brain_nexus.connectors.provider_setup import provider_config_path

    return provider_config_path(os.environ)


def _gateway_settings_path() -> Path:
    from brain_nexus.connectors import gateway_policy as gp

    return Path(os.environ.get(gp.CONFIG_ENV) or gp.DEFAULT_CONFIG_PATH)


def _backup(path: Path) -> None:
    if path.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path.with_name(f"{path.name}.bak-{stamp}").write_bytes(path.read_bytes())


# ---- pure transforms (tested) ----------------------------------------------------------------------------------------
def verify_config(data: dict[str, Any], *, full_name: str, today: str) -> tuple[dict[str, Any], list[str]]:
    """AI_DOCS_READ -> OWNER_VERIFIED for routes, purpose routes and rates; enable the adapter. Returns the new data
    and the routed model ids. A published image ceiling is verified with the rest; a null one stays UNKNOWN = refused."""
    import copy

    out = copy.deepcopy(data)
    models: set[str] = set()
    for sec in ("routes", "purpose_routes"):
        for r in out.get(sec, []) or []:
            if r.get("source") == "AI_DOCS_READ":
                r.update(source="OWNER_VERIFIED", verified_at=today)
            if r.get("source") == "OWNER_VERIFIED" and r.get("model_id"):
                models.add(r["model_id"])
    for r in out.get("rates", []) or []:
        if r.get("source") == "AI_DOCS_READ":
            r["source"] = "OWNER_VERIFIED"
    for c in out.get("image_cost_ceilings", []) or []:
        if c.get("source") == "AI_DOCS_READ" and c.get("max_microcredits_per_image"):
            c["source"] = "OWNER_VERIFIED"
    out.setdefault("providers", {}).setdefault(PROVIDER, {})["enabled"] = True
    gen = out.setdefault("_generated", {})
    gen.update(owner_verified=True, owner_verified_by=full_name, owner_verified_at=today, provider_enabled=True)
    return out, sorted(models)


def review_table(data: dict[str, Any]) -> list[str]:
    """What the owner must re-check on the official pages before confirming (no secret)."""
    lines = ["Purpose routes (model id, source):"]
    for r in data.get("purpose_routes", []) or []:
        lines.append(f"  {r['purpose']:<28} {r.get('model_id') or '-':<24} {r.get('source')}")
    lines.append("Rates (microcredits per unit; 1 microcredit = USD 0.000001 PROPOSED):")
    for r in data.get("rates", []) or []:
        lines.append(f"  {r['model_id']:<24} unit {r['unit']:<9} in {r['input_microcredits_per_unit']} cached "
                     f"{r.get('cached_input_microcredits_per_unit')} cache-write {r.get('cache_write_microcredits_per_unit')}"
                     f" out {r['output_microcredits_per_unit']}  [{r['source']}]")
    ceil = [c for c in data.get("image_cost_ceilings", []) or [] if c.get("max_microcredits_per_image")]
    if ceil:
        lines.append("Most one picture may cost (microcredits, the prompt included):")
        lines += [f"  {c['model_id']:<24} {c['size']:<10} {c['quality']:<7} {c['max_microcredits_per_image']}  "
                  f"[{c['source']}]" for c in ceil]
    gen = data.get("_generated", {})
    lines.append("Official pages to re-check:")
    lines += [f"  {u}" for u in gen.get("sources", [])]
    return lines


# ---- commands -------------------------------------------------------------------------------------------------------
def cmd_owner_verify_cloudinary(args: argparse.Namespace, io: dict[str, Any]) -> int:
    """Mission 41 lane B: the owner verifies the Cloudinary media store config (delivery type, tenants, cost basis,
    plan limits); its canonical SHA-256 is recorded. Nothing is sent to Cloudinary."""
    from brain_nexus.connectors import activation_b91 as act
    from brain_nexus.media import cloudinary_store as cs

    path = cs.default_config_path(os.environ)
    try:
        s = cs.StoreSettings.load(path)
    except cs.CloudinaryNotConfigured as e:
        emit({"event": "refused", "codes": [e.code], "reasons": [e.message], "network_calls": 0,
              "next": "./dev.sh cloudinary prepare-config --tenant <tenant>"})
        return EXIT_REFUSED
    if probs := cs.settings_problems(s):
        emit({"event": "refused", "codes": probs, "network_calls": 0, "reasons": [
            "edit the store config first: cost_basis needs your decision (OWNER_ATTESTED_FREE_PLAN or a rate card), "
            "private delivery needs strict_transformations_confirmed"]})
        return EXIT_REFUSED
    if args.tenant not in s.allowed_tenants:
        emit({"event": "refused", "codes": ["TENANT_NOT_ALLOWLISTED"], "network_calls": 0})
        return EXIT_REFUSED
    print("\n".join([f"Cloudinary media store config (sha256 {s.config_sha256()}):",
                     f"  environment {s.environment}  public id root {s.public_id_root}  delivery {s.delivery_type}",
                     f"  tenants {list(s.allowed_tenants)}  cost basis {s.cost_basis}  rate card {s.rate_card}",
                     f"  plan limits (bytes) {s.max_bytes}  client URLs {s.direct_download_urls} "
                     f"(ttl <= {s.max_download_url_ttl_s}s)", "Documentation the store follows:"]
                    + [f"  {u}" for u in cs.DOCS]), file=io["stdout"], flush=True)
    if (why := confirm("VERIFY THIS CLOUDINARY MEDIA STORE CONFIG", args.name, **_cio(io))) is not None:
        return _refused(why)
    db, settings = io["db_factory"]()
    p = _principal(args.actor_id, "account_owner", args.tenant)
    seq = act.owner_verify(db, settings, p, _human(args, "account_owner"), provider_id=PROVIDER,
                           config_sha256=s.config_sha256(), models=[cs.CAPABILITY],
                           expires_at=_expires(days=args.expires_days), evidence_ref=args.evidence_ref)
    emit({"event": "owner-verified", "seq": seq, "config_sha256": s.config_sha256(), "models": [cs.CAPABILITY],
          "network_calls": 0})
    return EXIT_OK


def cmd_owner_verify(args: argparse.Namespace, io: dict[str, Any]) -> int:
    from brain_nexus.connectors import activation_b91 as act
    from brain_nexus.connectors import model_routing as mr

    if PROVIDER == "cloudinary":
        return cmd_owner_verify_cloudinary(args, io)

    path = _config_path()
    if not path.is_file():
        emit({"event": "refused", "codes": ["PROVIDER_CONFIG_MISSING"], "next": "./dev.sh openai prepare-config"})
        return EXIT_REFUSED
    data = mr.load_config(path)
    print("\n".join(review_table(data)), file=io["stdout"], flush=True)
    if (why := confirm(f"VERIFY THESE {PROVIDER.upper()} MODEL IDS AND PRICES", args.name, **_cio(io))) is not None:
        return _refused(why)
    today = datetime.now(timezone.utc).date().isoformat()
    new, models = verify_config(data, full_name=" ".join(args.name.split()), today=today)
    mr.routes_from(new), mr.rates_from(new), mr.purpose_routes_from(new)  # fail closed before writing
    _backup(path)
    path.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
    import hashlib

    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    db, settings = io["db_factory"]()
    p = _principal(args.actor_id, "account_owner", args.tenant)
    seq = act.owner_verify(db, settings, p, _human(args, "account_owner"), provider_id=PROVIDER, config_sha256=sha,
                           models=models, expires_at=_expires(days=args.expires_days), evidence_ref=args.evidence_ref)
    emit({"event": "owner-verified", "seq": seq, "config_sha256": sha, "models": models})
    return EXIT_OK


def cmd_authorize(args: argparse.Namespace, io: dict[str, Any]) -> int:
    from brain_nexus.connectors import activation_b91 as act

    models = sorted({m.strip() for m in (args.models or "").split(",") if m.strip()})
    if not models:
        emit({"event": "refused", "codes": ["MODEL_NOT_ALLOWLISTED"], "reasons": ["--models m1,m2 required"]})
        return EXIT_REFUSED
    print(f"Approve provider {PROVIDER} for the STAGING EVALUATION only (production HOLD) with models {models}, "
          f"expiring in {args.expires_days} days.", file=io["stdout"], flush=True)
    if (why := confirm(f"APPROVE {PROVIDER.upper()} FOR STAGING EVALUATION", args.name, **_cio(io))) is not None:
        return _refused(why)
    db, settings = io["db_factory"]()
    p = _principal(args.actor_id, "account_owner", args.tenant)
    seq, auth_seq = act.provider_approve(db, settings, p, _human(args, "account_owner"), provider_id=PROVIDER,
                                         allowed_models=models, expires_at=_expires(days=args.expires_days),
                                         evidence_ref=args.evidence_ref)
    if PROVIDER == "cloudinary":  # the media store is not routed through the provider gateway: no override file
        emit({"event": "provider-approved", "seq": seq, "staging_authorization_seq": auth_seq, "models": models})
        return EXIT_OK
    gpath = _gateway_settings_path()
    cur = json.loads(gpath.read_text(encoding="utf-8")) if gpath.is_file() else {}
    _backup(gpath)
    cur.setdefault("registry_decision_overrides", {})[PROVIDER] = "APPROVED"
    gpath.parent.mkdir(parents=True, exist_ok=True)
    gpath.write_text(json.dumps(cur, indent=2) + "\n", encoding="utf-8")
    emit({"event": "provider-approved", "seq": seq, "staging_authorization_seq": auth_seq, "models": models})
    return EXIT_OK


def cmd_billing_approve(args: argparse.Namespace, io: dict[str, Any]) -> int:
    from brain_nexus.connectors import activation_b91 as act

    b = act.proposed_budget(PROVIDER)
    lim = {"max_microcredits": args.max_microcredits or b.max_microcredits,
           "per_request_max_microcredits": args.per_request or b.per_request_max_microcredits,
           "per_run_max_microcredits": args.per_run or b.per_run_max_microcredits,
           "daily_max_microcredits": args.daily or b.daily_max_microcredits}
    usd = {k: f"{v * float(b.usd_per_microcredit):.2f}" for k, v in lim.items()}
    print(f"Independent billing approval (staging evaluation, NON_BILLABLE), 1 microcredit = USD {b.usd_per_microcredit}"
          f": total USD {usd['max_microcredits']}, per request USD {usd['per_request_max_microcredits']}, per run USD "
          f"{usd['per_run_max_microcredits']}, per day USD {usd['daily_max_microcredits']}; operator "
          f"{args.operator_name} ({args.operator_id}); expires in {args.expires_days} days.", file=io["stdout"],
          flush=True)
    if (why := confirm(f"APPROVE {PROVIDER.upper()} STAGING SPEND UP TO USD {usd['max_microcredits']}", args.name, **_cio(io))) is not None:
        return _refused(why)
    db, settings = io["db_factory"]()
    p = _principal(args.actor_id, "billing_approver", args.tenant)
    seq = act.billing_approve(db, settings, p, _human(args, "billing_approver"), provider_id=PROVIDER,
                              operator_actor_id=args.operator_id, operator_name=args.operator_name, **lim,
                              expires_at=_expires(days=args.expires_days), evidence_ref=args.evidence_ref)
    emit({"event": "billing-approved", "seq": seq, **lim})
    return EXIT_OK


def cmd_go(args: argparse.Namespace, io: dict[str, Any]) -> int:
    from brain_nexus.connectors import activation_b91 as act

    print(f"GO for ONE staging evaluation run by operator {args.operator_id}: at most {args.max_requests} requests and "
          f"{args.max_microcredits} microcredits, expiring in {args.expires_hours} hours. Not a production GO.",
          file=io["stdout"], flush=True)
    if (why := confirm(f"GIVE GO FOR ONE {PROVIDER.upper()} STAGING RUN", args.name, **_cio(io))) is not None:
        return _refused(why)
    db, settings = io["db_factory"]()
    p = _principal(args.actor_id, "account_owner", args.tenant)
    seq = act.go(db, settings, p, _human(args, "account_owner"), provider_id=PROVIDER, operator_actor_id=args.operator_id,
                 max_requests=args.max_requests, max_microcredits=args.max_microcredits,
                 expires_at=_expires(hours=args.expires_hours), evidence_ref=args.evidence_ref)
    emit({"event": "go-recorded", "seq": seq})
    return EXIT_OK


def cmd_revoke(args: argparse.Namespace, io: dict[str, Any]) -> int:
    from brain_nexus.connectors import activation_b91 as act

    db, settings = io["db_factory"]()
    p = _principal(args.actor_id, "operator", args.tenant, human=human_guard(io["stdin"], io["stdout"],
                                                                             io["environ"]) is None)
    seq = act.revoke(db, settings, p, provider_id=PROVIDER, what=args.what, reason=args.reason, auto=not p.human)
    emit({"event": "revoked", "what": args.what, "seq": seq})
    return EXIT_OK


def cmd_kill(args: argparse.Namespace, io: dict[str, Any]) -> int:
    from brain_nexus.connectors import staging_usage as su

    db, settings = io["db_factory"]()
    p = _principal(args.actor_id, "operator", args.tenant, human=False)
    seq = su.shutdown(db, settings, p, reason=args.reason)
    emit({"event": "staging-shutdown", "seq": seq, "resume": "POST /sandbox/v1/staging-eval/resume (authorizer)"})
    return EXIT_OK


def cmd_status(args: argparse.Namespace, io: dict[str, Any]) -> int:
    from brain_nexus.connectors import activation_b91 as act

    db, _ = io["db_factory"]()
    with db.scoped(args.tenant) as conn:
        emit({"event": "activation-status", "tenant_id": args.tenant, "records": act.status(conn, args.tenant, PROVIDER)})
    return EXIT_OK


def _cio(io: dict[str, Any]) -> dict[str, Any]:
    return {k: io[k] for k in ("stdin", "stdout", "environ", "input_fn")}


def _refused(code: str) -> int:
    emit({"event": "refused", "codes": [code], "reasons": [
        "this command records a genuine human decision: run it yourself in an interactive terminal and type the "
        "phrase; AI agents and CI cannot complete it"], "network_calls": 0})
    return EXIT_REFUSED


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--tenant", default="tenant-sandbox")
    # 2026-12-21 office HeyGen lane: the same human-only records for the HeyGen pilot (P06). Default unchanged.
    ap.add_argument("--provider", default="openai",  # M39 lane E: elevenlabs (P07); M41 lane B: cloudinary (OP-12)
                    choices=["openai", "heygen", "elevenlabs", "cloudinary"])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def human(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--name", required=True, help="your full name (as it will be recorded)")
        sp.add_argument("--actor-id", required=True, help="your actor id (as in the identity directory)")
        sp.add_argument("--evidence-ref", required=True, help="non-secret reference to your signed/dated decision")

    ov = sub.add_parser("owner-verify")
    human(ov)
    ov.add_argument("--expires-days", type=float, default=7)
    au = sub.add_parser("authorize")
    human(au)
    au.add_argument("--models", default=None, help="comma-separated allow-list (openai default: the smoke model; "
                                                   "heygen: required, e.g. heygen-avatar-6-turbo)")
    au.add_argument("--expires-days", type=float, default=7)
    ba = sub.add_parser("billing-approve")
    human(ba)
    ba.add_argument("--operator-id", required=True)
    ba.add_argument("--operator-name", required=True)
    ba.add_argument("--max-microcredits", type=int)
    ba.add_argument("--per-request", type=int)
    ba.add_argument("--per-run", type=int)
    ba.add_argument("--daily", type=int)
    ba.add_argument("--expires-days", type=float, default=7)
    g = sub.add_parser("go")
    human(g)
    g.add_argument("--operator-id", required=True)
    g.add_argument("--max-requests", type=int, default=2)
    g.add_argument("--max-microcredits", type=int, default=2000)
    g.add_argument("--expires-hours", type=float, default=24)
    rv = sub.add_parser("revoke")
    rv.add_argument("--what", default="ALL", choices=["ALL", "GO", "PROVIDER_APPROVE", "BILLING_APPROVE",
                                                      "OWNER_VERIFY"])
    rv.add_argument("--reason", required=True)
    rv.add_argument("--actor-id", default="operator-cli")
    k = sub.add_parser("kill")
    k.add_argument("--reason", required=True)
    k.add_argument("--actor-id", default="operator-cli")
    sub.add_parser("status")
    rc = sub.add_parser("reconcile", help="billing approver: settle or release an UNCERTAIN request (fm-2-ai)")
    human(rc)
    rc.add_argument("--request-key", required=True, help="the request idempotency key (from usage-reconciliation)")
    rc.add_argument("--actual-microcredits", type=int, help="actual cost from the OpenAI usage export")
    rc.add_argument("--no-charge", action="store_true", help="the usage export proves no charge")
    return ap


# ---- Final mission fm-2-ai: reconcile an UNCERTAIN request (billing approver, human only, never a retry) ---------
def cmd_reconcile(args: argparse.Namespace, io: dict[str, Any]) -> int:
    if (args.actual_microcredits is None) == (not args.no_charge):
        return _refused("ACTUAL_OR_NO_CHARGE_REQUIRED")
    what = ("NO CHARGE" if args.no_charge else f"ACTUAL COST {args.actual_microcredits} MICROCREDITS")
    print(f"Reconcile UNCERTAIN {PROVIDER} request {args.request_key} as {what}, evidence {args.evidence_ref}. The request "
          "is never re-sent.", file=io["stdout"], flush=True)
    if (why := confirm(f"RECONCILE {PROVIDER.upper()} REQUEST AS {what}", args.name, **_cio(io))) is not None:
        return _refused(why)
    db, settings = io["db_factory"]()
    p = _principal(args.actor_id, "billing_approver", args.tenant)
    gw = (io.get("gateway_factory") or _gateway_for)(db, settings)
    out = gw.reconcile(p, args.request_key, actual_cost_microcredits=None if args.no_charge else
                       args.actual_microcredits, evidence_ref=args.evidence_ref)
    if out.reason != "RECONCILED":
        emit({"event": "refused", "codes": [out.reason], "network_calls": 0})
        return EXIT_REFUSED
    emit({"event": "reconciled", "request_key": args.request_key, "no_charge": bool(args.no_charge),
          "actual_microcredits": args.actual_microcredits, "network_calls": 0})
    return EXIT_OK


def _gateway_for(db: Any, settings: Any):  # pragma: no cover - needs the target database
    from brain_nexus.connectors.provider_gateway import ProviderGateway

    return ProviderGateway(db, settings)


COMMANDS = {"reconcile": cmd_reconcile, "owner-verify": cmd_owner_verify, "authorize": cmd_authorize, "billing-approve": cmd_billing_approve,
            "go": cmd_go, "revoke": cmd_revoke, "kill": cmd_kill, "status": cmd_status}


def main(argv: list[str] | None = None, *, io: dict[str, Any] | None = None) -> int:
    args = build_parser().parse_args(argv)
    global PROVIDER
    PROVIDER = args.provider
    if getattr(args, "cmd", None) == "authorize" and PROVIDER == "cloudinary" and args.models is not None and \
            sorted({m.strip() for m in args.models.split(",") if m.strip()}) != ["cloudinary-media-store"]:
        emit({"event": "refused", "codes": ["MODEL_NOT_ALLOWLISTED"], "network_calls": 0,
              "reasons": ["the Cloudinary media store has one capability: --models cloudinary-media-store"]})
        return EXIT_REFUSED
    if getattr(args, "cmd", None) == "authorize" and args.models is None:
        if PROVIDER != "openai":
            emit({"event": "refused", "codes": ["MODELS_REQUIRED"], "network_calls": 0,
                  "reasons": ["name the engine allow-list explicitly, e.g. --models heygen-avatar-6-turbo"]})
            return EXIT_REFUSED
        args.models = "gpt-6-luna"
    io = {"stdin": sys.stdin, "stdout": sys.stdout, "environ": os.environ, "input_fn": input,
          "db_factory": _db_and_settings, **(io or {})}
    from brain_nexus.connectors.activation_b91 import ActivationError
    from brain_nexus.connectors.staging_usage import StagingUsageError

    try:
        return COMMANDS[args.cmd](args, io)
    except (ActivationError, StagingUsageError) as e:
        emit({"event": "refused", "codes": [e.code], "reasons": [e.message], "network_calls": 0})
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())

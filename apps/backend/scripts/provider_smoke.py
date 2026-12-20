"""OpenAI staging smoke test (batch 5 lane B). PREPARED, NOT RUN. Dry-run by default (no network, no DB).

A live run sends at most TWO minimal requests (one text, one structured) and only through
``ProviderGateway.execute`` (authorization, kill switches, approved cap, reservation, audit). It refuses unless ALL of:

* ``--live`` and ``--confirm-spend`` are both given (``--dry-run`` is the default);
* env ``BN_PROVIDER_REAL_ENABLED=1`` (runtime env, or in development the git-ignored root ``.env`` /
  legacy ``.local/provider.env``, resolved by ``brain_nexus.config.environment``);
* ``BN_ENV`` is not ``test``;
* ``--max-microcredits N`` is given, N > 0, N covers the worst-case cost of both requests, and N is within the
  approved spend limit the gateway reads from the DB (independent ``billing_approver``, ``PRIVATE_ACTUAL``, unexpired);
* the provider config (``BN_PROVIDER_CONFIG``, default ``.local/providers.json``) routes both requests to
  owner-verified model ids with owner-verified rates;
* the credential variable is present (its value is never printed: only "present"/"absent");
* the gateway exposes ``execute`` / ``register_adapter_factory`` (batch 5 lane A contract);
* (batch 6 lane A) the gateway's ``staging_readiness`` reports nothing missing: registry decision APPROVED, a
  named-human ``staging_eval_authorizations`` AUTHORIZE record (unexpired) whose model allow-list contains every
  routed model, an independent billing approval (``spend_limits`` APPROVED by a ``billing_approver`` who is neither
  the requester nor the authorizer) with purpose ``staging_evaluation`` and per-request/per-run/daily limits, and no
  emergency shutdown (``BN_STAGING_EVAL_SHUTDOWN`` / ``staging_eval_controls``). The PROPOSED initial staging cap is
  USD 5.00; the approved cap today is 0, so ``--live`` refuses.

Every refusal is structured: ``{"event": "refused", "codes": [...], "reasons": [...], "network_calls": 0}``.

Output: one JSON object per line with status, usage, request id and worst-case cost only. Never the key, never the
model output text.

Usage (repository root):
  apps/backend/.venv/Scripts/python.exe apps/backend/scripts/provider_smoke.py              # dry run
  apps/backend/.venv/Scripts/python.exe apps/backend/scripts/provider_smoke.py --live --confirm-spend \
      --max-microcredits N --tenant <tenant> --actor <operator-id>                          # NOT AUTHORIZED YET
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brain_nexus.config import environment as cfg_env  # noqa: E402
from brain_nexus.connectors import model_routing  # noqa: E402
from brain_nexus.connectors.adapters.openai_adapter import adapter_config_from  # noqa: E402
from brain_nexus.connectors.provider_types import (  # noqa: E402
    Complexity,
    ContentPart,
    Message,
    Operation,
    ProviderError,
    ProviderRequest,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
PROVIDER = "openai"
EXIT_OK, EXIT_REFUSED, EXIT_FAILED = 0, 2, 3

SMOKE_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}


def emit(obj: dict[str, Any]) -> None:
    print(json.dumps(obj, sort_keys=True), flush=True)


def load_env_file(path: Path) -> list[str]:
    """Load an explicitly named env file into os.environ (existing env wins). Returns the names loaded; never values.
    Uses the central parser (``brain_nexus.config.environment.parse_env_file``)."""
    names: list[str] = []
    for name, value in cfg_env.parse_env_file(path).items():
        if value != "" and not os.environ.get(name):
            os.environ[name] = value
            names.append(name)
    return names


def load_configuration(env_file: str | None) -> tuple[list[str], dict[str, str | None]]:
    """Explicit ``--env-file``: only that file. Otherwise the central layers (runtime > root .env > legacy
    .local/provider.env; files only in development). Returns (names loaded, {name: source}) — never values."""
    if env_file:
        loaded = load_env_file(Path(env_file))
        return loaded, {n: f"--env-file {Path(env_file).name}" for n in loaded}
    before = set(k for k, v in os.environ.items() if v)
    sources = cfg_env.bootstrap_environment()
    loaded = sorted(k for k, v in os.environ.items() if v and k not in before)
    return loaded, {n: sources.source(n) for n in loaded}


def smoke_requests(tenant: str, run_id: str) -> list[ProviderRequest]:
    msg = (Message(role="user", trusted=True, parts=(ContentPart(kind="text", text="Reply with the single word: ok"),)),)
    common = {"tenant_id": tenant, "brand_id": None, "provider_id": PROVIDER, "complexity": Complexity.SIMPLE,
              "messages": msg, "max_output_units": 16, "timeout_s": 30.0, "run_id": run_id}
    return [
        ProviderRequest(idempotency_key=f"smoke-{run_id}-text", correlation_id=f"smoke-{run_id}",
                        operation=Operation.TEXT, **common),
        ProviderRequest(idempotency_key=f"smoke-{run_id}-structured", correlation_id=f"smoke-{run_id}",
                        operation=Operation.STRUCTURED, json_schema=SMOKE_SCHEMA, schema_name="bn_smoke",
                        **{**common, "messages": (Message(role="user", trusted=True, parts=(
                            ContentPart(kind="text", text='Return {"ok": true}.'),)),)}),
    ]


def plan(config_path: Path, tenant: str, run_id: str) -> tuple[list[dict[str, Any]], list[str], int | None, Any]:
    """Validate config and route both requests. Returns (rows, refusals, total worst case, data)."""
    refusals: list[str] = []
    rows: list[dict[str, Any]] = []
    try:
        data = model_routing.load_config(config_path)
        routes, rates = model_routing.routes_from(data), model_routing.rates_from(data)
        adapter_config_from(data, provider_id=PROVIDER)
    except (model_routing.ProviderConfigError, ValueError) as e:
        return rows, [f"config: {e}"], None, None
    total: int | None = 0
    for req in smoke_requests(tenant, run_id):
        row: dict[str, Any] = {"operation": req.operation.value, "complexity": req.complexity.value,
                               "max_output_units": req.max_output_units}
        try:
            routed = model_routing.resolve(req, routes, rates)
            rate = rates[(PROVIDER, routed.model_id or "")]
            wc = model_routing.worst_case_microcredits(routed, rate)
            row.update(model_id=routed.model_id, rate_version=rate.version, rate_source=rate.source,
                       worst_case_microcredits=wc)
            if rate.source != "OWNER_VERIFIED":
                refusals.append(f"{req.operation.value}: rate source {rate.source} is not OWNER_VERIFIED")
            if wc is None:
                refusals.append(f"{req.operation.value}: worst case cannot be bounded")
                total = None
            elif total is not None:
                total += wc
        except ProviderError as e:
            row["refused"] = f"{e.kind.value}: {e.message}"
            refusals.append(f"{req.operation.value}: {e.kind.value}: {e.message}")
            total = None
        rows.append(row)
    return rows, refusals, total, data


PROPOSED_INITIAL_CAP_USD = "5.00"  # PROPOSAL for the owner; never read by any gate (the approved cap is 0)


def refuse(gates: list[tuple[str, str]], **extra: Any) -> int:
    emit({"event": "refused", "codes": [c for c, _ in gates], "reasons": [r for _, r in gates], **extra,
          "network_calls": 0})
    return EXIT_REFUSED


def main(argv: list[str] | None = None, *, gateway_factory: Any = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True, help="default: validate and plan, no network")
    mode.add_argument("--live", action="store_true", help="send the two minimal requests through the gateway")
    ap.add_argument("--confirm-spend", action="store_true")
    ap.add_argument("--max-microcredits", type=int)
    ap.add_argument("--tenant", default="tenant-sandbox")
    ap.add_argument("--actor", default=None, help="operator actor id (live only)")
    ap.add_argument("--env-file", default=None,
                    help="explicit env file (default: the central configuration layers, see docs/operations)")
    args = ap.parse_args(argv)

    loaded, loaded_sources = load_configuration(args.env_file)
    from brain_nexus.connectors.provider_setup import provider_config_path  # noqa: PLC0415

    cfg_path = provider_config_path(os.environ)
    run_id = uuid.uuid4().hex[:12]
    rows, refusals, total, data = plan(cfg_path, args.tenant, run_id)
    key_env = ((data or {}).get("providers", {}).get(PROVIDER, {}) or {}).get("api_key_env") or "OPENAI_API_KEY"
    key_present = bool(os.environ.get(key_env))
    key_source = (loaded_sources.get(key_env) or "runtime") if key_present else None
    real_enabled = os.environ.get("BN_PROVIDER_REAL_ENABLED") == "1"
    emit({"event": "plan", "mode": "live" if args.live else "dry-run", "config_file": cfg_path.name,
          "env_names_loaded": sorted(loaded), "credential_env": key_env,
          "credential": "present" if key_present else "absent", "credential_source": key_source,
          "real_enabled_flag": real_enabled,
          "requests": rows, "worst_case_total_microcredits": total, "refusals": refusals, "network_calls": 0})

    if not args.live:
        emit({"event": "dry-run-complete", "ready_for_live": not refusals and key_present and total is not None,
              "network_calls": 0})
        return EXIT_OK if not refusals else EXIT_REFUSED

    # ---- live: every local gate first, then the DB-held approval through the gateway -------------------------------
    gates: list[tuple[str, str]] = [("ROUTE_OR_PRICE_UNKNOWN", r) for r in refusals]
    if not real_enabled:
        gates.append(("REAL_EXECUTION_DISABLED", "BN_PROVIDER_REAL_ENABLED is not 1"))
    if not args.confirm_spend:
        gates.append(("CONFIRM_SPEND_MISSING", "--confirm-spend not given"))
    if cfg_env.canonical_env(os.environ.get("BN_ENV")) == cfg_env.TEST:
        gates.append(("TEST_ENVIRONMENT", "BN_ENV=test refuses real provider calls"))
    if args.max_microcredits is None or args.max_microcredits <= 0:
        gates.append(("MAX_MICROCREDITS_MISSING", "--max-microcredits N (>0) required"))
    elif total is None or total > args.max_microcredits:
        gates.append(("WORST_CASE_EXCEEDS_MAX", "worst-case cost exceeds --max-microcredits or is unknown"))
    if not key_present:
        gates.append(("CREDENTIAL_ABSENT", f"{key_env} absent"))
    if not args.actor:
        gates.append(("ACTOR_MISSING", "--actor required"))
    if data is not None and not adapter_config_from(data, provider_id=PROVIDER).enabled:
        gates.append(("ADAPTER_DISABLED", f"providers.{PROVIDER}.enabled is false in the provider config"))
    if gates:
        return refuse(gates)

    try:
        gw, principal, scope = (gateway_factory or _gateway)(args.tenant, args.actor)
    except Exception as e:  # noqa: BLE001
        return refuse([("GATEWAY_UNAVAILABLE", f"gateway unavailable: {type(e).__name__}")])
    if not all(hasattr(gw, a) for a in ("execute", "register_adapter_factory")):
        return refuse([("GATEWAY_CONTRACT_MISSING", "gateway execute contract not available (lane A not integrated)")])
    cap = _approved_cap(gw, args.tenant)
    if cap <= 0 or args.max_microcredits > cap:
        return refuse([("NO_APPROVED_SPEND_CAP", "--max-microcredits exceeds the approved spend limit (cap 0 = none)")],
                      approved_cap_microcredits=cap, proposed_initial_cap_usd=PROPOSED_INITIAL_CAP_USD)
    # Batch 6 lane A: named-human authorization, independent billing approval, allow-list, shutdown (DB-held).
    if not callable(getattr(gw, "staging_readiness", None)):
        return refuse([("GATEWAY_CONTRACT_MISSING", "gateway staging_readiness not available")])
    missing = gw.staging_readiness(args.tenant, PROVIDER, [r.get("model_id") for r in rows])
    if missing:
        return refuse([(m["code"], m["detail"]) for m in missing], approved_cap_microcredits=cap)

    from brain_nexus.connectors.adapters.openai_adapter import OpenAIAdapter  # noqa: PLC0415

    adapter_cfg = adapter_config_from(data, provider_id=PROVIDER)
    routes, rates = model_routing.routes_from(data), model_routing.rates_from(data)
    gw.register_adapter_factory(PROVIDER, lambda: OpenAIAdapter(adapter_cfg))
    gw.route_resolver = lambda r: model_routing.resolve(r, routes, rates)
    gw.rates = rates
    # Batch 9 lane 1: the named-human activation records are required (owner verification of THIS file's hash).
    gw.activation_required = True
    gw.provider_config_sha256 = config_sha256(cfg_path)
    rc = EXIT_OK
    results: list[dict[str, Any]] = []  # Batch 8 lane A: persisted as a kind="smoke" evaluation report
    real_before = int(getattr(gw, "real_calls", {}).get(PROVIDER, 0))
    try:
        rc = _run_live(gw, principal, scope, args, run_id, results)
    finally:
        # Batch 9 lane 1: real execution is disabled after the authorized run, whatever happened (GO ended, staging
        # authorization revoked); a new run needs a new named-human authorization and GO.
        _auto_disable(gw, principal, run_id)
    save_smoke_report(args, run_id, results, int(getattr(gw, "real_calls", {}).get(PROVIDER, 0)) - real_before)
    emit_usage_reconciliation(gw, args.tenant, [r.idempotency_key for r in smoke_requests(args.tenant, run_id)])
    return rc


def _run_live(gw: Any, principal: Any, scope: Any, args: Any, run_id: str, results: list[dict[str, Any]]) -> int:
    rc = EXIT_OK
    for req in smoke_requests(args.tenant, run_id):
        outcome = gw.execute(principal, scope, req)
        resp, err = getattr(outcome, "response", None), getattr(outcome, "error", None)
        results.append({"operation": req.operation.value, "ok": resp is not None,
                        "model_id": getattr(resp, "model_id", None),
                        "usage": resp.usage.model_dump() if resp is not None else None,
                        "latency_ms": getattr(resp, "latency_ms", None),
                        "error_kind": getattr(getattr(err, "kind", None), "value", None),
                        "charge": getattr(getattr(err, "charge", None), "value", None),
                        "reason": getattr(outcome, "reason", None),
                        "request_ref": getattr(resp, "provider_request_ref", None)
                        or getattr(err, "provider_request_ref", None),
                        "quality_ok": expected_answer(req, resp)})
        line: dict[str, Any] = {"event": "result", "operation": req.operation.value,
                                "decision": getattr(getattr(outcome, "decision", None), "value", None),
                                "reason": getattr(outcome, "reason", None)}
        if resp is not None:
            line.update(status="ok", request_id=resp.provider_request_ref, model_id=resp.model_id,
                        usage=resp.usage.model_dump(), latency_ms=resp.latency_ms)
        else:
            rc = EXIT_FAILED
            line.update(status="error", error_kind=getattr(getattr(err, "kind", None), "value", None),
                        charge=getattr(getattr(err, "charge", None), "value", None),
                        request_id=getattr(err, "provider_request_ref", None))
        emit(line)
        if rc != EXIT_OK:
            break  # never continue after a failure (uncertain charges are reconciled, not retried)
    return rc


# ---- Batch 9 lane 1: quality check, automatic disable, usage reconciliation -----------------------------------------
def config_sha256(path: Path) -> str | None:
    import hashlib

    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def expected_answer(req: ProviderRequest, resp: Any) -> bool | None:
    """Deterministic quality check of the two smoke prompts (the output text itself is never printed)."""
    if resp is None:
        return None
    if req.operation is Operation.TEXT:
        return (getattr(resp, "output_text", None) or "").strip().strip(".!").casefold() == "ok"
    return getattr(resp, "output_json", None) == {"ok": True}


def _auto_disable(gw: Any, principal: Any, run_id: str) -> None:
    try:
        from brain_nexus.connectors import activation_b91 as act  # noqa: PLC0415

        reason = f"automatic disable after the authorized smoke run {run_id}"
        for what in ("GO", "PROVIDER_APPROVE"):  # PROVIDER_APPROVE also revokes the staging authorization
            act.revoke(gw.db, gw.settings, principal, provider_id=PROVIDER, what=what, reason=reason, auto=True)
        emit({"event": "real-execution-disabled", "revoked": ["GO", "PROVIDER_APPROVE", "staging_authorization"]})
    except Exception as e:  # noqa: BLE001 - never hide a failed disable: the operator must revoke by hand
        emit({"event": "auto-disable-FAILED", "error": type(e).__name__,
              "action": "run ./dev.sh openai revoke --what ALL immediately"})


def emit_usage_reconciliation(gw: Any, tenant: str, request_keys: list[str]) -> None:
    """Per request: the staging usage state (RESERVED/SETTLED/UNCERTAIN/...), estimate, actual cost and variance.
    UNCERTAIN = possibly charged without a result: reconciled by the billing approver against the provider usage
    export, never retried."""
    try:
        from sqlalchemy import text  # noqa: PLC0415

        from brain_nexus.connectors import staging_usage as su  # noqa: PLC0415

        with gw.db.scoped(tenant, None) as conn:
            rows = [dict(r) for r in conn.execute(
                text("SELECT seq, kind, request_key, provider_id, model_id, run_id, brand_id, estimate_microcredits,"
                     " input_units, output_units, cost_microcredits, variance_microcredits, synthetic"
                     " FROM staging_usage_records WHERE tenant_id=:t AND request_key = ANY(:k) ORDER BY seq"),
                {"t": tenant, "k": request_keys}).mappings()]
        eff = su.effective_rows(rows)
        emit({"event": "usage-reconciliation", "billing_scope": su.BILLING_SCOPE,
              "items": [{k: e[k] for k in ("request_key", "model_id", "state", "estimate_microcredits",
                                           "cost_microcredits", "variance_microcredits")} for e in eff],
              "settled_cost_microcredits": sum(e["cost_microcredits"] or 0 for e in eff),
              "needs_provider_export_reconciliation": [e["request_key"] for e in eff if e["state"] == "UNCERTAIN"],
              "next": "billing_approver compares with the OpenAI usage export; differences -> POST "
                      "/sandbox/v1/staging-eval/corrections with evidence"})
    except Exception as e:  # noqa: BLE001
        emit({"event": "usage-reconciliation-failed", "error": type(e).__name__})


def save_smoke_report(args: Any, run_id: str, results: list[dict[str, Any]], real_calls: int) -> None:
    """Batch 8 lane A: write the live smoke outcome into the evaluation report store (BN_STAGING_EVAL_DIR), so it is
    listed by ``GET /sandbox/v1/staging-eval/evaluations`` next to the brain-task reports."""
    from brain_nexus.connectors import staging_eval as se  # noqa: PLC0415

    try:
        rep = se.smoke_report(tenant=args.tenant, actor=args.actor, run_id=run_id,
                              max_microcredits=args.max_microcredits, results=results, real_provider_calls=real_calls)
        se.ReportStore(se.report_dir(os.environ)).save(rep)
        emit({"event": "report", "report_id": rep.report_id, "status": rep.status,
              "cost_microcredits": rep.aggregate.cost_microcredits, "cost_status": rep.aggregate.cost_status,
              "real_provider_calls": real_calls, "evidence_eligible": rep.evidence_eligible})
    except Exception as e:  # noqa: BLE001 - the run already happened; never hide it, never crash on reporting
        emit({"event": "report-failed", "error": type(e).__name__})


# Final mission fm-2-ai: the smoke operator may be an AI session only under an explicit operator identity
# (e.g. ``ai-operator``) that the owner bound into the billing approval and the GO; it is then audited as NOT human.
AI_OPERATOR_PREFIX = "ai-"
_AI_SESSION_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_AGENT_SDK", "CODEX_SANDBOX",
                       "CODEX_SANDBOX_NETWORK_DISABLED", "CURSOR_AGENT", "AIDER_MODEL", "GITHUB_ACTIONS", "CI")


def operator_is_human(actor: str, environ: Any) -> bool:
    if actor.strip().casefold().startswith(AI_OPERATOR_PREFIX):
        return False
    return not any(environ.get(m) for m in _AI_SESSION_MARKERS)


def _gateway(tenant: str, actor: str):  # pragma: no cover - requires the sandbox DB; never run in tests
    from brain_nexus.config.settings import load_settings
    from brain_nexus.connectors.provider_gateway import ProviderGateway
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope
    from brain_nexus.infra.db import Database

    settings = load_settings()
    scope = Scope(tenant_id=tenant, brand_id=None, property_id=None)
    # Final mission fm-2-ai: an AI operator (actor id "ai-..." or an AI/CI session) is never recorded as a human
    principal = Principal(actor_id=actor, roles=frozenset({"operator"}), scope=scope,
                          human=operator_is_human(actor, os.environ))
    gw = ProviderGateway(Database(settings.app_dsn()), settings)
    # Registry decision overrides, timeouts and retry policy come only from the git-ignored local settings file
    # (.local/provider_gateway.json). Without it the decision stays CORE_AFTER_APPROVAL and the gateway refuses.
    from brain_nexus.connectors import gateway_policy as gp

    gw.gateway_settings = gp.load_gateway_settings()
    # Batch 9 lane 1: readiness --db and live runs read the named-human activation records for THIS config file.
    from brain_nexus.connectors.provider_setup import provider_config_path

    gw.activation_required = True
    gw.provider_config_sha256 = config_sha256(provider_config_path(os.environ))
    return gw, principal, scope


def _approved_cap(gw: Any, tenant: str) -> int:
    """The gateway's own approved-cap query (independent billing_approver, PRIVATE_ACTUAL, unexpired)."""
    fn = getattr(gw, "approved_cap", None)
    if callable(fn):
        return int(fn(tenant, PROVIDER))
    with gw.db.scoped(tenant, None) as conn:
        return int(gw._approved_cap(conn, tenant, PROVIDER))


if __name__ == "__main__":
    sys.exit(main())

"""OpenAI staging-evaluation CLI (Batch 7 lane A). PREPARED, NOT RUN. Dry by default: no network, no DB, no spend.

Subcommands (one JSON object per line on stdout; never a key value, never model output text):

* ``readiness``   (Batch 8: consolidated) every requirement of the first controlled evaluation: environment, API key
                  *presence* (boolean only), provider config, model routes, OWNER_VERIFIED pricing, registry decision,
                  budget authorization (approved cap), named-operator authorization, independent billing approval,
                  kill switch / emergency shutdown, the real-execution flag; ``missing[]``; exit 0 ready / 2 not.
                  ``--db`` reads the DB-held gates read-only (otherwise NOT_CHECKED); ``--human`` prints a table.
                  Also: purpose routes, the twelve Central Brain task routes and the installed SDK version.
* ``smoke-plan``  the first two-request smoke evaluation (one TEXT + one STRUCTURED, 16 output units): routes,
                  worst case from OWNER_VERIFIED rates (UNKNOWN otherwise) and an indicative bound from docs-read
                  prices (DOCS_READ_UNVERIFIED, never used by a gate). Never sends.
* ``smoke``       ``--dry-run`` (default) or ``--live``: delegates to ``provider_smoke.py`` and therefore reuses its
                  full refusal logic (flag, --confirm-spend, BN_ENV, credential presence, owner-verified routes and
                  rates, worst case <= N <= approved DB cap, gateway ``staging_readiness``). Exit 2 = refused, with
                  zero network calls. The approved cap is 0 today, so ``--live`` refuses.
* ``evaluate``    plan an evaluation of the brain tasks. ``--live`` checks the local gates and refuses (exit 2):
                  the DB-held gates (named-human authorization, independent billing approval, cap, shutdown) are
                  evaluated by the backend, ``POST /sandbox/v1/staging-eval/evaluations`` with ``mode: "real"``.
                  Mock evaluations run through the backend gateway: the same endpoint with ``mode: "mock"``.

Usage (repository root):
  apps/backend/.venv/Scripts/python.exe apps/backend/scripts/staging_eval.py readiness
  apps/backend/.venv/Scripts/python.exe apps/backend/scripts/staging_eval.py smoke-plan
  apps/backend/.venv/Scripts/python.exe apps/backend/scripts/staging_eval.py smoke --dry-run
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

EXIT_OK, EXIT_REFUSED = 0, 2
SCRIPTS = Path(__file__).resolve().parent


def emit(obj: dict[str, Any]) -> None:
    print(json.dumps(obj, sort_keys=True, default=str), flush=True)


def _provider_smoke():
    spec = importlib.util.spec_from_file_location("bn_provider_smoke", SCRIPTS / "provider_smoke.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _config(env_file: str | None) -> tuple[Any, Any, list[str]]:
    smoke = _provider_smoke()
    loaded, _ = smoke.load_configuration(env_file)
    from brain_nexus.connectors import staging_eval as se

    data, problem = se.load_provider_config(os.environ)
    return data, problem, loaded


def _sdk_version() -> str:
    try:
        import openai

        return str(openai.__version__)
    except Exception:  # noqa: BLE001
        return "NOT_INSTALLED"


def _task_routes(data: Any, tenant: str) -> tuple[list[dict[str, Any]], list[str], list[str | None]]:
    from brain_nexus.agents.central_brain.intelligence import BRAIN_TASKS
    from brain_nexus.agents.central_brain.intelligence.evaluation import TASK_PURPOSE
    from brain_nexus.connectors import staging_eval as se

    rows, refused, models = [], [], []
    for k, s in sorted(BRAIN_TASKS.items()):
        m, why = se.route_for(data, se.probe_request(tenant, None, s.operation, s.complexity, TASK_PURPOSE[k]))
        rows.append({"task_kind": k, "purpose": TASK_PURPOSE[k], "operation": s.operation.value,
                     "complexity": s.complexity.value, "model_id": m, "refused": why})
        models.append(m)
        if why:
            refused.append(f"{k}: {why}")
    return rows, refused, models


class _LocalOnlyGateway:
    """No DB: the approved cap and DB-held gates are unknown here, so they are reported as not satisfied."""

    _factories: dict = {}
    real_calls: dict = {}

    def approved_cap(self, tenant: str, provider: str) -> int:
        return 0

    def staging_readiness(self, tenant: str, provider: str, models: list) -> list[dict[str, str]]:
        return [{"code": "DB_GATES_NOT_CHECKED", "detail": "named-human authorization, independent billing approval,"
                 " staged limits and shutdown are checked by the backend (POST /sandbox/v1/staging-eval/evaluations)"}]


def _db_gateway(tenant: str) -> Any:  # pragma: no cover - needs a database; never used by tests
    """Read-only gateway for the DB-held checks (approved cap, authorization, billing approval, kill switches)."""
    gw, _, _ = _provider_smoke()._gateway(tenant, "readiness-reader")
    return gw


def render_human(rep: dict[str, Any]) -> str:
    """Plain-text table of the consolidated readiness (never a secret)."""
    out = [f"OpenAI staging readiness (tenant {rep['tenant_id']}): "
           + ("READY" if rep["ready"] else "NOT READY") + f"   network calls: {rep['network_calls']}",
           f"  SDK openai {rep['sdk']['installed_version']} (pinned {rep['sdk']['pinned']})"
           f"   API key {rep['credential_env']}: {'present' if rep['api_key_present'] else 'absent'}"
           f"   DB checks: {'yes' if rep['db_checked'] else 'NOT CHECKED (use --db)'}",
           f"  purposes OWNER_VERIFIED: {len(rep['purposes_owner_verified'])}/{rep['purposes_total']}"
           f"   proposed cap USD {rep['proposed_initial_cap_usd']} (approved: {rep['approved_cap_microcredits']})", ""]
    for c in rep["checks"]:
        out.append(f"  [{c['status']:<11}] {c['check']}")
        out.extend(f"                {code}: {d}" for code, d in zip(c["codes"], c["details"], strict=True))
    if rep["missing"]:
        out += ["", f"  missing requirements: {len(rep['missing'])} (codes: "
                + ", ".join(dict.fromkeys(m["code"] for m in rep["missing"])) + ")"]
    acts = rep.get("remaining_human_actions") or []  # Batch 9 lane 1
    if acts:
        out += ["", "  REMAINING ACTIONS (in order; an AI agent cannot perform the human ones):"]
        out += [f"   {i}. [{a['who']}] {a['action']}\n      $ {a['command']}" for i, a in enumerate(acts, 1)]
    return "\n".join(out)


def cmd_readiness(args: argparse.Namespace, gateway: Any = None) -> int:
    """Batch 8 lane A: one consolidated report; exit 0 = every requirement met, 2 = something is missing."""
    from brain_nexus.connectors import model_routing as mr
    from brain_nexus.connectors import staging_eval as se

    data, problem, loaded = _config(args.env_file)
    rows, refused, _ = _task_routes(data, args.tenant)
    if gateway is None and getattr(args, "db", False):
        try:
            gateway = _db_gateway(args.tenant)
        except Exception as e:  # noqa: BLE001
            emit({"event": "refused", "codes": ["DB_UNAVAILABLE"], "reasons": [type(e).__name__], "network_calls": 0})
            return EXIT_REFUSED
    rep = se.consolidated_readiness(data, problem, tenant=args.tenant, environ=os.environ, gateway=gateway)
    rep.update({"config_problem": problem, "env_names_loaded": sorted(loaded),
                "credential": "present" if rep["api_key_present"] else "absent",
                "sdk": {"package": "openai", "installed_version": _sdk_version(), "pinned": "3.63.0"},
                "purposes": mr.purpose_readiness(data), "tasks": rows, "route_refusals": refused})
    if getattr(args, "human", False):
        print(render_human(rep), flush=True)
    else:
        emit(rep)
    return EXIT_OK if rep["ready"] else EXIT_REFUSED


def cmd_smoke_plan(args: argparse.Namespace) -> int:
    from brain_nexus.connectors import staging_eval as se

    data, problem, _ = _config(args.env_file)
    plan = se.smoke_plan(data, problem, args.tenant)
    plan["approved_cap_microcredits"] = "CHECKED_BY_BACKEND (0 today)"
    # Batch 9 lane 1: the exact run command (run by main ONLY after the human records exist). The run sets the
    # real-execution flag for its own process only, writes the report, reconciles usage and then disables itself.
    plan["run_command"] = ("BN_PROVIDER_REAL_ENABLED=1 ./dev.sh openai smoke --live --confirm-spend "
                           "--max-microcredits <N: worst case <= N <= GO max> --actor <billing-approved operator id>")
    plan["after_run"] = ["kind=smoke report in BN_STAGING_EVAL_DIR (connectivity, availability, structured validity, "
                         "expected-answer quality, latency, tokens, actual cost)", "usage-reconciliation event",
                         "GO ended + staging authorization revoked automatically"]
    emit({"event": "smoke-plan", **plan})
    return EXIT_OK if plan["local_checks_pass"] else EXIT_REFUSED


def cmd_smoke(args: argparse.Namespace, rest: list[str]) -> int:
    return int(_provider_smoke().main(rest))


def cmd_evaluate(args: argparse.Namespace) -> int:
    from brain_nexus.agents.central_brain.intelligence import BRAIN_TASKS
    from brain_nexus.connectors import staging_eval as se
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope

    data, problem, _ = _config(args.env_file)
    rows, refused, models = _task_routes(data, args.tenant)
    kinds = args.task or sorted(BRAIN_TASKS)
    unknown = sorted(set(kinds) - set(BRAIN_TASKS))
    if unknown:
        emit({"event": "refused", "codes": ["UNKNOWN_TASK"], "reasons": unknown, "network_calls": 0})
        return EXIT_REFUSED
    rows = [r for r in rows if r["task_kind"] in kinds]
    emit({"event": "evaluation-plan", "mode": "live" if args.live else "plan", "tasks": rows,
          "max_microcredits": args.max_microcredits, "network_calls": 0})
    if not args.live:
        return EXIT_OK
    p = Principal(actor_id=args.actor or "unknown-operator", roles=frozenset({"operator"}),
                  scope=Scope(tenant_id=args.tenant, brand_id=None, property_id=None), human=bool(args.actor))
    gates = se.real_run_refusals(_LocalOnlyGateway(), p, data, problem,
                                 [r["model_id"] for r in rows], [x for x in refused if x.split(":")[0] in kinds],
                                 args.max_microcredits)
    if not args.confirm_spend:
        gates.append(se.GateItem(code="CONFIRM_SPEND_MISSING", detail="--confirm-spend not given"))
    if os.environ.get("BN_PROVIDER_REAL_ENABLED") != "1":
        gates.insert(0, se.GateItem(code="REAL_EXECUTION_DISABLED", detail="BN_PROVIDER_REAL_ENABLED is not 1"))
    emit({"event": "refused", "codes": [g.code for g in gates], "reasons": [g.detail for g in gates],
          "network_calls": 0,
          "next": "after every human step, run the real evaluation through the backend: POST "
                  "/sandbox/v1/staging-eval/evaluations {\"mode\": \"real\", \"max_microcredits\": N}"})
    return EXIT_REFUSED


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--env-file", default=None, help="explicit env file (default: the central configuration layers)")
    ap.add_argument("--tenant", default="tenant-sandbox")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rd = sub.add_parser("readiness", help="consolidated readiness of the first controlled evaluation (exit 0/2)")
    rd.add_argument("--db", action="store_true", help="also read the DB-held gates (read-only; target DB from config)")
    rd.add_argument("--human", action="store_true", help="plain-text table instead of JSON")
    sub.add_parser("smoke-plan")
    sub.add_parser("smoke", help="delegates every further argument to provider_smoke.py", add_help=False)
    ev = sub.add_parser("evaluate")
    ev.add_argument("--task", action="append", help="task kind (repeatable; default all twelve)")
    ev.add_argument("--live", action="store_true")
    ev.add_argument("--confirm-spend", action="store_true")
    ev.add_argument("--max-microcredits", type=int)
    ev.add_argument("--actor", default=None)
    if "smoke" in argv:
        i = argv.index("smoke")
        args = ap.parse_args(argv[: i + 1])
        rest = argv[i + 1:]
        if args.env_file and "--env-file" not in rest:
            rest += ["--env-file", args.env_file]
        if "--tenant" not in rest:
            rest += ["--tenant", args.tenant]
        return cmd_smoke(args, rest)
    args = ap.parse_args(argv)
    return {"readiness": cmd_readiness, "smoke-plan": cmd_smoke_plan, "evaluate": cmd_evaluate}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

"""Cloudinary media store operator tool (Mission 41 lane B, operator OP-12; sandbox, pre-T00).

  readiness [--db]   offline: credential presence by NAME, config, backend selection, activation state (--db reads
                     the records; read-only). network_calls 0. Exit 2 while anything is missing.
  prepare-config     write a DISABLED store config (.local/cloudinary_store.json): cost basis and plan limits stay
                     PENDING_OWNER until the owner edits them; then owner-verify records its hash.
  plan               offline: which local assets a migration WOULD upload (nothing is uploaded).
  grant              database: a bounded, HMAC-bound grant for the database-less media worker (upload tickets are
                     reserved against the live GO). No request to Cloudinary.
  release-grant      database: ingest the worker's usage journal, release unused tickets, remove the grant.
  usage-sync         database: ingest the usage journal of database-less processes (idempotent).
  check              HUMAN ONLY: ONE free read-only Admin API ping (interactive terminal + typed phrase).
  reconcile          HUMAN ONLY: database records vs the Cloudinary listing (read-only Admin API calls; report only).
  purge              HUMAN ONLY: permanently delete ONE PURGE_PENDING asset (Admin API), recorded + audited.

A server (BN_CLOUDINARY_ENABLED=1; the installer calls these: install.example.sh cloudinary / cloudinary-stop / cloudinary-status):
  server-status      database: is the store open, what is used, what is missing. No request to Cloudinary.
  server-activate    HUMAN ONLY: ONE record of a named person (plan without extra cost, limits, end date). What is not given as an option is
                     asked. No request to Cloudinary. A new record replaces the limits of the one before.
  server-stop        HUMAN ONLY: no further upload from now on. Files that lie there stay readable.

The activation records themselves (owner-verify, authorize, billing-approve, go, revoke, kill, status) are the guarded
``scripts/openai_activation.py --provider cloudinary`` commands (``./dev.sh cloudinary owner-verify ...``).
Credential values are never printed: reports carry names, codes and counts only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

EXIT_OK, EXIT_REFUSED = 0, 2


def emit(obj: dict[str, Any], out: Any = None) -> None:
    print(json.dumps(obj, sort_keys=True, default=str), file=out or sys.stdout, flush=True)


def _db():  # pragma: no cover - needs the target database
    from brain_nexus.config.settings import load_settings
    from brain_nexus.infra.db import Database

    settings = load_settings()
    return Database(settings.app_dsn()), settings


def _guard(io: dict[str, Any], action: str, name: str | None) -> str | None:
    """HUMAN ONLY: the same interactive-terminal + typed-phrase guard as the activation records."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("bn_activation_guard", Path(__file__).resolve().parent /
                                                  "openai_activation.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(mod)
    confirm = mod.confirm
    if not name:
        return "FULL_NAME_REQUIRED"
    return confirm(action, name, stdin=io["stdin"], stdout=io["stdout"], environ=io["environ"],
                   input_fn=io["input_fn"])


def _refused(codes: list[str], out: Any, **kw: Any) -> int:
    emit({"event": "refused", "codes": codes, "network_calls": 0, **kw}, out)
    return EXIT_REFUSED


def _settings(env: Any):
    from brain_nexus.media import cloudinary_store as cs

    return cs.settings_from(env)


def _store(env: Any, db: Any, io: dict[str, Any]):
    from brain_nexus.media import cloudinary_store as cs

    from brain_nexus.media import s3_store

    # with the working tier, so that a purge also removes the local working copy
    root = (env.get(cs.STORE_DIR_ENV) or "").strip() or None
    return s3_store.tiered(cs.store_from_env(env, db=db, transport=io.get("transport")), root)


def _ask(io: dict[str, Any], question: str, given: Any, proposal: str = "") -> str:
    if given not in (None, ""):
        return str(given)
    try:
        return io["input_fn"](f"{question}{f' [{proposal}]' if proposal else ''}: ").strip() or proposal
    except EOFError:
        return proposal


def _server(args: argparse.Namespace, io: dict[str, Any], env: Any, out: Any) -> int:
    from brain_nexus.media import cloudinary_store as cs
    from brain_nexus.media import store_activation as sa

    if args.cmd == "server-stop":  # works without the switch and without the keys
        name = _ask(io, "Your full name", args.name)
        reason = _ask(io, "Why", args.reason)
        if (why := _guard(io, "STOP EVERY NEW UPLOAD TO CLOUDINARY", name)) is not None:
            return _refused([why], out, reasons=["HUMAN ONLY: run it yourself in an interactive terminal"])
        db, settings = io["db_factory"]()
        emit({"event": "media-store-stopped", "network_calls": 0, **sa.stop(db, settings, person_name=name, reason=reason, actor_id=args.actor_id,
                                                                            attestation="TTY_TYPED_PHRASE")}, out)
        return EXIT_OK
    on = cs.on_server(env)
    if on:  # what a Super Admin entered on the page Providers counts here too (PROPOSED ADR-0085)
        from brain_nexus.connectors import app_secrets

        app_secrets.install(app_secrets.AppSecrets(*io["db_factory"](), "web", env))
    given = cs.CloudinaryCredentials.given(env)
    account = cs.account_tag(cs.CloudinaryCredentials.of(given)) if any(given.values()) else None
    if args.cmd == "server-status":
        db, _ = io["db_factory"]()
        st = sa.status(db, account)
        ready = on and account is not None and st["open"]
        emit({"event": "media-store-status", "switched_on": on, "keys_present": account is not None, "ready": ready, "network_calls": 0, **st}, out)
        return EXIT_OK if ready else EXIT_REFUSED
    if not on or account is None:
        return _refused(["CLOUDINARY_SWITCHED_OFF" if not on else "CREDENTIALS_MISSING"], out,
                        reasons=["set BN_CLOUDINARY_ENABLED=1 in the form of the server, then make the files again" if not on else
                                 "a Super Admin enters the three Cloudinary keys in the application (Guardian, Providers), or they go into the form of the server"])
    name = _ask(io, "Your full name", args.name)
    uploads = _ask(io, "How many uploads at most until the end date", args.uploads, "5000")
    gb = _ask(io, "How much space at most, in GB", args.gb, "20")
    mb = _ask(io, "The largest single file, in MB (at most 67)", args.file_mb, "60")
    reason = _ask(io, "Why (one sentence)", args.reason, "keep the approved media also at Cloudinary")
    try:
        limits = {"uploads": int(uploads), "total_gb": float(gb), "file_mb": int(mb), "days": int(args.days) if args.days else None}
    except ValueError:
        return _refused(["LIMITS_INVALID"], out, reasons=["write plain numbers"])
    if (why := _guard(io, f"SWITCH ON CLOUDINARY FOR {limits['uploads']} UPLOADS AND {limits['total_gb']:g} GB, AND ITS PLAN COSTS NOTHING EXTRA", name)) is not None:
        return _refused([why], out, reasons=["HUMAN ONLY: run it yourself in an interactive terminal"])
    db, settings = io["db_factory"]()
    st = sa.activate(db, settings, account=account, **limits, no_extra_cost=True, person_name=name, reason=reason, actor_id=args.actor_id,
                     attestation="TTY_TYPED_PHRASE")
    emit({"event": "media-store-activated", "network_calls": 0, **st}, out)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("readiness")
    r.add_argument("--db", action="store_true", help="also read the activation records (read-only)")
    pc = sub.add_parser("prepare-config")
    pc.add_argument("--tenant", action="append", required=True, help="allow-listed tenant (repeatable)")
    pc.add_argument("--environment", default="sandbox")
    pc.add_argument("--force", action="store_true")
    pl = sub.add_parser("plan")
    pl.add_argument("--tenant", required=True)
    pl.add_argument("--brand", required=True)
    g = sub.add_parser("grant")
    g.add_argument("--tenant", required=True)
    g.add_argument("--write-tickets", type=int, default=0)
    g.add_argument("--hours", type=float, default=8)
    g.add_argument("--actor-id", default="operator-cli")
    rg = sub.add_parser("release-grant")
    rg.add_argument("--actor-id", default="operator-cli")
    sub.add_parser("usage-sync")
    c = sub.add_parser("check")
    c.add_argument("--name", help="your full name (typed confirmation)")
    rc = sub.add_parser("reconcile")
    rc.add_argument("--tenant", required=True)
    rc.add_argument("--brand", default=None)
    rc.add_argument("--name", help="your full name (typed confirmation)")
    pu = sub.add_parser("purge")
    pu.add_argument("--tenant", required=True)
    pu.add_argument("--brand", required=True)
    pu.add_argument("--sha", required=True)
    pu.add_argument("--name", required=True, help="your full name (recorded)")
    pu.add_argument("--actor-id", required=True)
    pu.add_argument("--reason", required=True)
    sub.add_parser("server-status")
    for cmd in ("server-activate", "server-stop"):
        s = sub.add_parser(cmd)
        s.add_argument("--name", help="your full name (recorded; asked when missing)")
        s.add_argument("--reason")
        s.add_argument("--actor-id", default="operator-cli")
        if cmd == "server-activate":
            for opt in ("--uploads", "--gb", "--file-mb", "--days"):
                s.add_argument(opt)
    return ap


def main(argv: list[str] | None = None, *, io: dict[str, Any] | None = None) -> int:
    from brain_nexus.media import cloudinary_ops as ops
    from brain_nexus.media import cloudinary_store as cs

    args = build_parser().parse_args(argv)
    io = {"stdin": sys.stdin, "stdout": sys.stdout, "environ": os.environ, "input_fn": input, "db_factory": _db,
          **(io or {})}
    if io.get("bootstrap", True):
        from brain_nexus.config.environment import bootstrap_environment

        sources = bootstrap_environment()
    else:
        sources = None
    env, out = io["environ"], io["stdout"]
    try:
        if args.cmd.startswith("server-"):
            return _server(args, io, env, out)
        if args.cmd == "readiness":
            codes = None
            if args.db:
                try:
                    s = _settings(env)
                except cs.CloudinaryNotConfigured:
                    codes = {}
                else:
                    db, _ = io["db_factory"]()
                    gov = ops.DbGovernor(db, s)
                    codes = {}
                    for t in s.allowed_tenants:
                        with db.scoped(t) as conn:
                            codes[t] = gov.problems(conn, t, "write")
            rep = cs.readiness(env, sources=sources, db_codes=codes)
            emit(rep, out)
            return EXIT_OK if rep["ready"] else EXIT_REFUSED
        if args.cmd == "prepare-config":
            path = cs.default_config_path(env)
            if path.exists() and not args.force:
                return _refused(["CONFIG_EXISTS"], out, reasons=["use --force to replace it (a backup is kept)"])
            data = cs.template_config(sorted(set(args.tenant)), environment=args.environment)
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                path.with_name(path.name + ".bak").write_bytes(path.read_bytes())
            path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            emit({"event": "config-prepared", "config_env": cs.CONFIG_ENV, "config_sha256": cs.StoreSettings
                  .model_validate(data).config_sha256(), "cost_basis": data["cost_basis"],
                  "next": ["edit cost_basis (OWNER_ATTESTED_FREE_PLAN or keep PENDING_OWNER) and the plan limits",
                           "./dev.sh cloudinary owner-verify --tenant <tenant> --name ... --actor-id ... "
                           "--evidence-ref ..."], "network_calls": 0}, out)
            return EXIT_OK
        if args.cmd == "plan":
            from brain_nexus.media.store import LocalAssetStore

            root = (env.get("BN_MEDIA_STORE_DIR") or "").strip()
            if not root:
                return _refused(["MEDIA_STORE_DIR_NOT_SET"], out)
            emit(ops.migration_plan(LocalAssetStore(root), _settings(env), args.tenant, args.brand), out)
            return EXIT_OK
        if args.cmd in ("grant", "release-grant", "usage-sync"):
            s = _settings(env)
            root = cs.index_root_from(env)
            db, _ = io["db_factory"]()
            if args.cmd == "usage-sync":
                emit({"event": "cloudinary-usage-synced", **ops.ingest_usage(db, s, root), "network_calls": 0}, out)
                return EXIT_OK
            creds = cs.CloudinaryCredentials.from_env(env)
            path = cs.grant_path_from(env, root)
            if args.cmd == "grant":
                emit(ops.issue_grant(db, creds, s, path, index_root=root, tenants={args.tenant: args.write_tickets},
                                     hours=args.hours, actor_id=args.actor_id), out)
            else:
                emit(ops.release_grant(db, creds, s, path, root, actor_id=args.actor_id), out)
            return EXIT_OK
        if args.cmd == "check":
            creds = cs.CloudinaryCredentials.from_env(env)  # names only when missing
            _settings(env)  # the verified config must exist and be valid
            if (why := _guard(io, "MAKE ONE FREE READ-ONLY CLOUDINARY PING", args.name)) is not None:
                return _refused([why], out, reasons=["HUMAN ONLY: run it yourself in an interactive terminal"])
            res = cs.admin_ping(creds, transport=io.get("transport"))
            emit({"event": "cloudinary-check", **res}, out)
            return EXIT_OK if res["http_status"] == 200 and res["status"] == "ok" else EXIT_REFUSED
        if args.cmd == "reconcile":
            if (why := _guard(io, "READ THE CLOUDINARY LISTING FOR RECONCILIATION", args.name)) is not None:
                return _refused([why], out, reasons=["HUMAN ONLY: read-only Admin API calls"])
            db, _ = io["db_factory"]()
            st = _store(env, db, io)
            emit(ops.reconcile(db, st, args.tenant, args.brand), out)
            return EXIT_OK
        if args.cmd == "purge":
            if (why := _guard(io, f"PERMANENTLY DELETE CLOUDINARY ASSET {args.sha[:12]}", args.name)) is not None:
                return _refused([why], out, reasons=["HUMAN ONLY: a physical deletion is irreversible"])
            db, app_settings = io["db_factory"]()
            st = _store(env, db, io)
            emit(ops.purge(db, app_settings, st, args.tenant, args.brand, args.sha, actor_id=args.actor_id,
                           human_name=args.name, reason=args.reason), out)
            return EXIT_OK
    except cs.CloudinaryError as e:
        return _refused(list(e.codes) or [e.code], out, reasons=[e.message[:300]])
    except Exception as e:  # noqa: BLE001 - lifecycle refusals carry a code; anything else is named by type only
        code = getattr(e, "code", None) or type(e).__name__
        return _refused([str(code)], out, reasons=[str(getattr(e, "message", ""))[:300]])
    raise AssertionError("unreachable")  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())

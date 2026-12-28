"""Mission 41 Lane E (operator-approved beyond RC4): run the real-provider benchmark through the product pipeline.

  plan   [--stage smoke|full] [--mode live|mock] [--brand B]
         maximum cost per operation (ESTIMATED / PENDING_OWNER) and the conflicts with the proposed limits. Offline:
         no database, no network.
  run    --tenant T --brand B [--property P] [--stage smoke|full] [--mode mock|live] [--deliverables D01,D10]
         [--scale N] [--no-samples] [--no-repair] [--seed-synthetic-brand] [--out FILE] [--allow-persistent-sandbox]
         a benchmark run through the in-process API (the same endpoints, gates, store and QC as production) on the
         BN_ENV database. ``--mode mock`` (default): mock providers only, every output ``synthetic: true``.
         ``--mode live`` is HUMAN ONLY (interactive terminal, no AI/CI marker) and also needs --operator-id (the
         actor named by the GO), --confirm-spend, --max-microcredits N and the owner's consented ids
         (--avatar-id, --narration-voice-id for English, --hindi-voice-id). ``--retake D10=1`` asks for one paid
         replacement of a piece a person rejected. The backend then checks EVERY activation record,
         approved cap and remaining budget before anything is submitted and refuses with every code otherwise.
  clip   --tenant T --brand B --film BRIEF --scene u02 --operator-id ID --confirm-spend --max-microcredits N
         HUMAN ONLY, printed by ``activate-benchmark --missing-clip``: one missing presenter clip, ordered once, and the
         film composed again from stored files. A clip that is there already is used without an order.
  clip   --tenant T --brand B --film BRIEF --again --operator-id ID
         HUMAN ONLY: a finished film composed again from its own stored files, as a new version. It cannot order anything.
  status --tenant T --brand B [--run-id ID] [--evidence] [--allow-persistent-sandbox]
         the brand's benchmark runs, or one run (+ its per-deliverable evidence).

Every refusal is structured: ``{"event": "refused", "codes": [...], "network_calls": 0}`` (exit 2).
Exit 0 = the run ended PREPARED (mock) / was read; 1 = the run ended HELD / FAILED / DENIED; 2 = refused here.
Nothing is approved, published or uploaded to a platform; human acceptance stays PENDING.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import threading
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

EXIT_OK, EXIT_HELD, EXIT_REFUSED = 0, 1, 2
B = "/sandbox/v1/benchmark"
AGENT_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_AGENT_SDK", "CODEX_SANDBOX",
                 "CODEX_SANDBOX_NETWORK_DISABLED", "CURSOR_AGENT", "AIDER_MODEL", "GITHUB_ACTIONS", "CI")


def emit(obj: dict[str, Any]) -> None:
    print(json.dumps(obj, sort_keys=True, default=str), flush=True)


def refused(codes: list[str], **kw: Any) -> int:
    emit({"event": "refused", "codes": sorted(set(codes)), "network_calls": 0, **kw})
    return EXIT_REFUSED


def human_guard(environ: Any = None, stdin: Any = None, stdout: Any = None) -> str | None:
    env = os.environ if environ is None else environ
    if any(env.get(m) for m in AGENT_MARKERS):
        return "AGENT_OR_CI_SESSION"
    try:
        if not ((stdin or sys.stdin).isatty() and (stdout or sys.stdout).isatty()):
            return "INTERACTIVE_TERMINAL_REQUIRED"
    except (AttributeError, ValueError, OSError):
        return "INTERACTIVE_TERMINAL_REQUIRED"
    return None


def cmd_plan(a: argparse.Namespace) -> int:
    from brain_nexus.media import provider_pipeline as pp
    from brain_nexus.media.benchmark import costs
    from brain_nexus.media.benchmark import live as L
    from brain_nexus.media.benchmark.definition import definition

    d = definition()
    if a.mode == "live":
        providers = {s.role: s.live_provider for s in d.samples if s.live_provider}
        backend = "cloudinary"
    else:
        pipe, _ = pp.resolve_safe(a.brand or "")
        providers = {k: v for k, v in L.providers_for(pipe, "mock").items() if k != "presenter_audio"}
        backend = "local"
    plan = costs.stage_plan(a.stage, providers, backend=backend, live_scope=a.mode == "live")
    emit({"event": "plan", "definition_version": d.version, "definition_sha256": d.definition_sha256,
          "network_calls": 0, **plan})
    return EXIT_OK


def _client(a: argparse.Namespace, actor: str, human: bool = True):
    from brain_nexus.config.settings import load_settings
    from brain_nexus.infra.db import Database
    from brain_nexus.scenarios import inprocess

    settings = load_settings()
    inprocess.assert_target_allowed(settings, allow_persistent_sandbox=a.allow_persistent_sandbox)
    db = Database(settings.app_dsn())
    tok = secrets.token_urlsafe(32)
    table = {tok: {"actor_id": actor, "roles": ["publisher", "brand_editor"], "tenant_id": a.tenant,
                   "brand_id": a.brand, "property_id": getattr(a, "property", None), "human": human}}
    return settings, db, tok, table


def _seed(settings: Any, db: Any, a: argparse.Namespace) -> None:
    from brain_nexus.media.benchmark.definition import definition
    from brain_nexus.scenarios import inprocess

    from sqlalchemy import text

    prop = a.property or f"{a.brand}-p1"
    with db.scoped(a.tenant, a.brand) as conn:  # an already seeded brand is left as it is (no duplicate chunks)
        fresh = not conn.execute(text("SELECT count(*) FROM memory_items WHERE brand_id=:b AND kind='knowledge'"),
                                 {"b": a.brand}).scalar_one()
    inprocess.seed_brand(settings, db, tenant_id=a.tenant, brand_id=a.brand, property_id=prop,
                         allow_persistent_sandbox=a.allow_persistent_sandbox)
    if fresh:  # approved memory tagged for every production topic of the benchmark (synthetic seed)
        for topic in sorted({x.production_topic for x in definition().deliverables} - {inprocess.DEFAULT_TOPIC}):
            inprocess.seed_memory(settings, db, tenant_id=a.tenant, brand_id=a.brand, topic=topic)


DASHBOARD = "http://127.0.0.1:3100/benchmark"


def follow(db: Any, settings: Any, a: argparse.Namespace, stop: Any, say: Any, every: float = 5.0) -> None:
    """Tell the person at the terminal what is being made and what it has cost, from the stored records. Never stops a run."""
    from datetime import datetime, timezone

    from brain_nexus.agents.central_brain.store import BrainStore
    from brain_nexus.media.benchmark import pieces as P
    from brain_nexus.media.benchmark import real as R
    from brain_nexus.media.benchmark.runner import KIND

    store, since, told, money = BrainStore(db, settings), datetime.now(timezone.utc), set(), ""
    order = [(p.piece_id, p.title) for p in P.pieces_of(a.stage)]
    while not stop.wait(every):
        try:
            row = next((r for r in store.list(a.tenant, a.brand, limit=5) if (r.get("objective") or {}).get("kind") == KIND
                        and str(r["status"]) == "RUNNING"), None)
            if row is None:
                continue
            for s in row.get("steps") or []:
                name = s.get("deliverable_id") or s.get("sample_id")
                if name and name not in told and s.get("status"):
                    told.add(name)
                    say(f"  {name}: {s['status']}" + (f" ({str(s['reason'])[:200]})" if s.get("reason") else ""))
            if (now := next(((i, t) for i, t in order if i not in told), None)) and f"at {now[0]}" not in told:
                told.add(f"at {now[0]}")
                say(f"  {now[0]} is being made: {now[1]}")
            used = "; ".join(f"{p} {v['requests']} orders, USD {v['microcredits'] / 1_000_000:.2f}"
                             for p, v in sorted(R.spent(db, a.tenant, since).items()))
            if used and used != money:
                money = used
                say(f"  so far: {used}")
        except Exception as e:  # noqa: BLE001 - only the display; the run goes on
            say(f"  (the progress could not be read: {type(e).__name__})")


def cmd_run(a: argparse.Namespace) -> int:
    from brain_nexus.scenarios import inprocess

    if a.mode == "live":
        codes = []
        if (why := human_guard()) is not None:
            codes.append(why)
        if not a.operator_id:
            codes.append("OPERATOR_ID_REQUIRED")
        if not a.confirm_spend:
            codes.append("CONFIRM_SPEND_REQUIRED")
        if not a.max_microcredits:
            codes.append("MAX_MICROCREDITS_REQUIRED")
        if codes:
            return refused(codes, stage=a.stage, mode="live")
    actor = a.operator_id if a.mode == "live" else f"bm41-cli-{uuid.uuid4().hex[:6]}"
    try:
        settings, db, tok, table = _client(a, actor)
    except inprocess.PersistentDatabaseRefused as e:
        return refused(["PERSISTENT_DATABASE_REFUSED"], detail=str(e)[:200])
    stop = threading.Event()
    say = lambda x: print(x, file=sys.stderr, flush=True)  # noqa: E731
    try:
        if a.seed_synthetic_brand:
            _seed(settings, db, a)
        body: dict[str, Any] = {"brand_id": a.brand, "stage": a.stage, "mode": a.mode, "scale": a.scale,
                                "samples": not a.no_samples, "repair": not a.no_repair}
        if a.property:
            body["property_id"] = a.property
        if a.deliverables:
            body["deliverables"] = [x.strip() for x in a.deliverables.split(",") if x.strip()]
        if a.mode == "live":
            body.update(confirm_spend=True, max_microcredits=a.max_microcredits, avatar_id=a.avatar_id,
                        presenter_voice_id=a.presenter_voice_id, narration_voice_id=a.narration_voice_id,
                        hindi_voice_id=a.hindi_voice_id,
                        retakes={k: int(v or 1) for k, _, v in (x.partition("=") for x in a.retake or [])})
        if a.mode == "live":
            say(f"The {'small' if a.stage == 'smoke' else 'full'} stage starts. Keep this window open. To stop all paid orders, in "
                "another window: ./dev.sh activate-benchmark --stop")
            threading.Thread(target=follow, args=(db, settings, a, stop, say), daemon=True).start()
        with inprocess.build_client(settings, db, table) as c:
            r = c.post(f"{B}/runs", json=body, headers={"Authorization": f"Bearer {tok}",
                                                         "Idempotency-Key": a.idempotency_key or str(uuid.uuid4())})
            view = r.json()
            ev = None
            if r.status_code in (200, 202, 409) and view.get("run_id"):
                e = c.get(f"{B}/runs/{view['run_id']}/evidence", headers={"Authorization": f"Bearer {tok}"})
                ev = e.json() if e.status_code == 200 else None
    finally:
        stop.set()
        db.dispose()
    if r.status_code not in (200, 202, 409):
        return refused([str(view.get("error_code") or f"HTTP_{r.status_code}")], detail=view.get("message"))
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({"run": view, "evidence": ev}, indent=2, sort_keys=True, default=str),
                               encoding="utf-8")
    fail = view.get("failure") or {}
    emit({"event": "run", "run_id": view.get("run_id"), "status": view.get("status"), "stage": view.get("stage"),
          "mode": view.get("mode"), "codes": fail.get("codes") or ([fail["code"]] if fail.get("code") else []),
          "network_calls": (view.get("result") or {}).get("network_calls", fail.get("network_calls", 0)),
          "synthetic": view.get("synthetic"), "human_acceptance": "PENDING", "out": a.out})
    for s in view.get("samples") or []:
        emit({"event": "sample", "sample_id": s.get("sample_id"), "provider_id": s.get("provider_id"),
              "status": s.get("status"), "reason": str(s.get("reason") or "")[:160], "synthetic": s.get("synthetic")})
    for d in view.get("deliverables") or []:
        emit({"event": "deliverable", "deliverable_id": d.get("deliverable_id"), "format_key": d.get("format_key"),
              "status": d.get("status"), "verdict": d.get("verdict"), "score": d.get("score"),
              "content_id": (d.get("content") or {}).get("content_id"), "synthetic": d.get("synthetic")})
    if a.mode == "live":
        good = view.get("status") == "PREPARED"
        say(("\nFinished. " if good else "\nNot complete: see the codes above. Finished pieces are kept, and the same command makes "
             "only what is missing. ") + f"Look at the pieces here: {DASHBOARD}\nNothing was published.")
    return EXIT_OK if view.get("status") == "PREPARED" else EXIT_HELD


def cmd_status(a: argparse.Namespace) -> int:
    from brain_nexus.scenarios import inprocess

    try:
        settings, db, tok, table = _client(a, f"bm41-cli-reader-{uuid.uuid4().hex[:6]}")
    except inprocess.PersistentDatabaseRefused as e:
        return refused(["PERSISTENT_DATABASE_REFUSED"], detail=str(e)[:200])
    try:
        with inprocess.build_client(settings, db, table) as c:
            h = {"Authorization": f"Bearer {tok}"}
            if a.run_id:
                r = c.get(f"{B}/runs/{a.run_id}{'/evidence' if a.evidence else ''}", headers=h)
            else:
                r = c.get(f"{B}/runs", headers=h)
    finally:
        db.dispose()
    if r.status_code != 200:
        return refused([str(r.json().get("error_code") or f"HTTP_{r.status_code}")])
    emit({"event": "status", "network_calls": 0, **r.json()})
    return EXIT_OK


def cmd_clip(a: argparse.Namespace) -> int:
    import missing_clip

    return (missing_clip.again if a.again else missing_clip.order)(a, sys.modules[__name__])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("plan")
    pl.add_argument("--stage", choices=("smoke", "full", "first"), default="smoke")
    pl.add_argument("--mode", choices=("live", "mock"), default="live")
    pl.add_argument("--brand", default=None)
    for name in ("run", "status", "clip"):
        s = sub.add_parser(name)
        s.add_argument("--tenant", required=True)
        s.add_argument("--brand", required=True)
        s.add_argument("--property", default=None)
        s.add_argument("--allow-persistent-sandbox", action="store_true")
        if name == "clip":
            s.add_argument("--film", required=True)
            s.add_argument("--scene", default=None)
            s.add_argument("--again", action="store_true", help="compose the finished film again from its stored files; orders nothing")
            s.add_argument("--operator-id", default=None)
            s.add_argument("--confirm-spend", action="store_true")
            s.add_argument("--max-microcredits", type=int, default=None)
            continue
        if name == "status":
            s.add_argument("--run-id", default=None)
            s.add_argument("--evidence", action="store_true")
            continue
        s.add_argument("--stage", choices=("smoke", "full", "first"), default="smoke")
        s.add_argument("--mode", choices=("mock", "live"), default="mock")
        s.add_argument("--deliverables", default=None)
        s.add_argument("--scale", type=int, default=1)
        s.add_argument("--no-samples", action="store_true")
        s.add_argument("--no-repair", action="store_true")
        s.add_argument("--seed-synthetic-brand", action="store_true")
        s.add_argument("--idempotency-key", default=None)
        s.add_argument("--out", default=None)
        s.add_argument("--operator-id", default=None)
        s.add_argument("--confirm-spend", action="store_true")
        s.add_argument("--max-microcredits", type=int, default=None)
        s.add_argument("--avatar-id", default=None)
        s.add_argument("--presenter-voice-id", default=None)
        s.add_argument("--narration-voice-id", default=None, help="English ElevenLabs voice")
        s.add_argument("--hindi-voice-id", default=None, help="Hindi ElevenLabs voice")
        s.add_argument("--retake", action="append", default=None, metavar="PIECE=N", help="make a piece anew")
    a = ap.parse_args(argv)
    if getattr(a, "stage", None) == "first":  # the old name of the smoke stage
        a.stage = "smoke"
    return {"plan": cmd_plan, "run": cmd_run, "status": cmd_status, "clip": cmd_clip}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())

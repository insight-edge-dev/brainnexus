"""The two commands of a person for one missing presenter clip (Mission 45, PROPOSED). ``media.benchmark.missing_clip`` calculates.

  ./dev.sh activate-benchmark --missing-clip FILM --scene u02 --show            reads only: scene, seconds, prices, wallet
  ./dev.sh activate-benchmark --missing-clip FILM --scene u02 --most-usd 0.90   HUMAN ONLY: the owner's typed sentence
  ./dev.sh benchmark clip ...    HUMAN ONLY, printed by the command above: orders the clip once and composes the film again
  ./dev.sh benchmark clip --again ...   HUMAN ONLY: composes a finished film again from its own stored files; it cannot order

The first records one authorization for HeyGen alone: one order, at most the reserved price. The second sends it. Both
refuse an AI or CI session and a pipe. A clip that is there already is used again, without an order.
"""

from __future__ import annotations

import os
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

EXIT_OK, EXIT_HELD, EXIT_REFUSED = 0, 1, 2
LAB = "/sandbox/v1/creative/lab"


def limit_of(typed: str | None) -> int:
    """USD as typed -> microcredits. A limit nobody can mean is 0, which is refused."""
    from brain_nexus.media.benchmark import missing_clip as mc

    if typed is None:
        return mc.MOST_USUAL
    try:
        d = Decimal(typed)
    except InvalidOperation:
        return 0
    return int(d * 1_000_000) if d.is_finite() and 0 < d < 1000 else 0


def money(db: Any, a: dict[str, Any], facts: Any, need: int) -> tuple[list[str], tuple[str, str] | None]:
    """What the tests have used, what the ceilings and the wallet leave, and the reason when this clip does not fit."""
    from sqlalchemy import text

    import activate_benchmark as ab
    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.media.benchmark.costs import usd

    with db.scoped(a["client_id"]) as conn:
        used = {p: dev.committed(conn, p) for p in ("openai", "elevenlabs", "heygen")}
        h = facts.heygen if facts is not None else None
        since = sum(conn.execute(text("SELECT spent, reserved FROM development_used('heygen', NULL, CAST(:s AS timestamptz))"),
                                 {"s": facts.read_at}).one()) if h is not None else 0
    own = min(ab._micro((a.get("limits_usd") or {}).get("heygen")) or 0, dev.PROVIDER_CAP)
    lines = [f"  HeyGen tests so far: USD {usd(used['heygen'])} of USD {usd(own)}; all tests: USD {usd(sum(used.values()))} of USD "
             f"{usd(dev.TOTAL_CAP)}."]
    if used["heygen"] + need > own or sum(used.values()) + need > dev.TOTAL_CAP:
        return lines, ("CEILING_REACHED", "the fixed limit of the development tests does not leave room for this clip")
    if h is None or h.balance is None:
        return lines, ("WALLET_NOT_READ", "nobody has read the HeyGen wallet: ./dev.sh activate-benchmark --read-accounts (free)")
    left = int(h.balance * 1_000_000) - since
    lines.append(f"  HeyGen wallet: USD {usd(max(0, left))} left (read on {facts.read_at:%Y-%m-%d %H:%M} UTC, our later orders taken off); after "
                 f"this order at least USD {usd(max(0, left - need))}.")
    return lines, ("WALLET_TOO_LOW", "the wallet does not cover this clip") if left < need else None


AFTERWARDS = ("  Afterwards, at no cost: the film is composed again on this computer from the stored voices, pictures and clips and",
              "  the new clip, with its cover and captions, and every check runs. The present version is kept. Nothing is published.")


def authorize(a: dict[str, Any], io: dict[str, Any], *, film: str, scene: str, typed_limit: str | None, show: bool) -> int:
    import activate_benchmark as ab
    import openai_activation as cli

    from brain_nexus.connectors import activation_b91 as act
    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.connectors import staging_usage as su
    from brain_nexus.media import provider_accounts as pa
    from brain_nexus.media.benchmark import missing_clip as mc
    from brain_nexus.media.benchmark.costs import usd

    say = lambda *x: print(*x, file=io["stdout"], flush=True)  # noqa: E731
    if not show and (why := cli.human_guard(io["stdin"], io["stdout"], io["environ"])) is not None:
        return cli._refused(why)

    def no(code: str, message: str) -> int:
        say(f"\nNOT POSSIBLE  {message}. Nothing was ordered.")
        cli.emit({"event": "refused", "codes": [code], "reasons": [message], "network_calls": 0})
        return EXIT_REFUSED

    db, settings = io["db_factory"]()
    tenant, brand, ppl = a["client_id"], a["brand_id"], a["people"]
    if (why := dev.environment_problem(io["environ"], settings)) is not None:
        return no("DEVELOPMENT_ENVIRONMENT_REQUIRED", f"development testing is closed here: {why}")
    with db.scoped(tenant) as conn:
        if not dev.is_internal(conn, tenant):
            return no("DEVELOPMENT_CLIENT_NOT_INTERNAL", dev.TEXTS["DEVELOPMENT_CLIENT_NOT_INTERNAL"])
        if act.billing_limit(conn, tenant, mc.PROVIDER) is not None:
            return no("STAGING_APPROVAL_IN_FORCE", "a staging billing approval is in force for this client and decides")
        stopped = su.shutdown_active(conn, tenant, io["environ"])
    prices, step = ab.prices_of(a)
    most, facts = limit_of(typed_limit), pa.load(pa.path_of(io["environ"]))
    try:
        o = mc.offer(db, tenant, brand, brief_id=film, unit_id=scene, prices=prices, step_s=step)
    except mc.ClipRefused as e:
        return no(e.code, e.message)
    more, short = money(db, a, facts, o.reserved)
    say("\n".join([*mc.lines(o, most), *more, *AFTERWARDS]))
    if (wrong := mc.why_not(o, most) or (None if o.have else short)) is not None:
        return no(*wrong)
    if show:
        say("\nOnly shown. Nothing was recorded, nothing was ordered.")
        return EXIT_OK
    if not o.have:
        owner, operator = (" ".join(ppl[k]["full_name"].split()) for k in ("owner", "operator"))
        r = a["rights"]
        say(f"\n  Right to use the presenter and the voice: licence reference {r['licence_reference']}, valid until {r['valid_until']}.")
        if (why := cli.confirm(f"ORDER ONE PRESENTER CLIP FOR SCENE {o.scene_no} FOR AT MOST USD {usd(o.reserved)}", owner,
                               **{k: io[k] for k in ("stdin", "stdout", "environ", "input_fn")})) is not None:
            return cli._refused(why)
        kept = ((ab._read(ab._providers(io["environ"])) or {}).get("_generated") or {}).get("benchmark_facts")
        shas = ab.write_files({**a, "facts": kept} if kept else a, io["environ"])
        model = ab.HEYGEN["avatar_3" if o.task.engine == "presenter_economy" else "avatar_6"][0]
        with db.scoped(tenant) as conn:
            used, today = dev.committed(conn, mc.PROVIDER), dev.committed(conn, mc.PROVIDER, today=True)
        p = cli._principal(ppl["owner"]["actor_id"], "account_owner", tenant)
        dev.authorize(db, settings, p, act.Human(ppl["owner"]["actor_id"], owner, "account_owner", "TTY_TYPED_PHRASE"),
                      environ=io["environ"], operator_actor_id=ppl["operator"]["actor_id"], operator_name=operator,
                      limits={mc.PROVIDER: {"total": used + o.reserved, "per_request": o.reserved, "per_run": o.reserved,
                                            "daily": today + o.reserved, "requests": 1}},
                      models={mc.PROVIDER: [model]}, config_sha256={mc.PROVIDER: shas[mc.PROVIDER]}, expires_at=cli._expires(hours=24),
                      evidence_ref=f"{a['decision_reference']} clip {film} {scene}", facts=facts)
        if stopped == "tenant":  # the owner has just decided again
            su.resume(db, settings, p, reason="the owner authorized one missing presenter clip")
        say("\nRecorded: one order, for 24 hours. Nothing was sent and nothing was paid.")
    line = (f"BN_PROVIDER_REAL_ENABLED=1 BN_MEDIA_STORE_BACKEND=local ./dev.sh benchmark clip --tenant {tenant} --brand {brand} --film "
            f"{film} --scene {scene} --operator-id {ppl['operator']['actor_id']} --confirm-spend --max-microcredits {o.reserved or most}")
    say(f"\nNext, in a new terminal that is closed afterwards.\n\nPowerShell:\n    {ab.powershell(line)}\n\nGit Bash:\n    {line}\n")
    cli.emit({"event": "missing-clip-authorized", "film": film, "scene": scene, "max_usd": usd(o.reserved), "network_calls": 0})
    return EXIT_OK


def compose(a: Any, settings: Any, db: Any, table: Any, tok: str, media: dict[str, Any], aspect: str, emit: Any) -> int:
    """The film from stored files alone, with its cover, captions and checks, as a new version beside the earlier ones."""
    from brain_nexus.media.benchmark import missing_clip as mc
    from brain_nexus.scenarios import inprocess

    body = {"brand_id": a.brand, "brief_id": a.film, "aspects": [aspect], "require_real": True, "request_artwork": False,
            "ai_advisory": False, "provider_media": media}
    with inprocess.build_client(settings, db, table) as c:
        head = lambda: {"Authorization": f"Bearer {tok}", "Idempotency-Key": str(uuid.uuid4())}  # noqa: E731
        r = c.post(f"{LAB}/productions", json=body, headers=head())
        v = r.json()
        if r.status_code == 200 and v["qc"]["verdict"] == "REPAIR_REQUIRED":  # the usual one repair, from stored files
            again = c.post(f"{LAB}/qc/{v['summary']['report_id']}/repair", json={"brand_id": a.brand, "ai_advisory": False},
                           headers=head())
            v = again.json()["final"] if again.status_code == 200 else v
    if r.status_code != 200:
        emit({"event": "film-not-composed", "codes": [v.get("error_code")], "detail": v.get("message"),
              "next": "every file is stored; the same command composes the film without another order"})
        return EXIT_HELD
    emit({"event": "film", "film": a.film, "report_id": v["summary"]["report_id"], "verdict": v["qc"]["verdict"],
          "score": v["qc"].get("score"), "video_sha256": (v["production"].get("video") or {}).get("primary_sha256"),
          "presenter_share": mc.share_of(v["production"]), "human_acceptance": "PENDING", "published": False})
    return EXIT_OK


def again(a: Any, bench: Any) -> int:
    """``./dev.sh benchmark clip --again``: a finished film composed again by the present composer. Nothing can be ordered: real
    providers are switched off for this process, and neither a picture nor an opinion is asked for."""
    from brain_nexus.media.benchmark import missing_clip as mc
    from brain_nexus.scenarios import inprocess

    why = bench.human_guard()
    codes = [c for c, bad in ((why, why is not None), ("OPERATOR_ID_REQUIRED", not a.operator_id),
                              ("NOTHING_IS_ORDERED_HERE", bool(a.scene or a.confirm_spend or a.max_microcredits))) if bad]
    if codes:
        return bench.refused(codes)
    os.environ["BN_PROVIDER_REAL_ENABLED"] = "0"
    try:
        settings, db, tok, table = bench._client(a, a.operator_id)
    except inprocess.PersistentDatabaseRefused as e:
        return bench.refused(["PERSISTENT_DATABASE_REFUSED"], detail=str(e)[:200])
    try:
        try:
            _brief, made = mc.film_of(db, a.tenant, a.brand, a.film)
        except mc.ClipRefused as e:
            return bench.refused([e.code], detail=e.message)
        return compose(a, settings, db, table, tok, mc.stored_media(made), str((made.get("video") or {}).get("aspect") or "9:16"), bench.emit)
    finally:
        db.dispose()


def order(a: Any, bench: Any) -> int:
    """``./dev.sh benchmark clip``: one order at most, then the film again. ``bench``: the ``benchmark_m41`` module."""
    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope
    from brain_nexus.media.benchmark import missing_clip as mc
    from brain_nexus.media.generation import GenerationRefused
    from brain_nexus.scenarios import inprocess

    why = bench.human_guard()
    codes = [c for c, bad in ((why, why is not None), ("SCENE_REQUIRED", not a.scene), ("OPERATOR_ID_REQUIRED", not a.operator_id),
                              ("CONFIRM_SPEND_REQUIRED", not a.confirm_spend),
                              ("MAX_MICROCREDITS_REQUIRED", not a.max_microcredits)) if bad]
    if codes:
        return bench.refused(codes)
    try:
        settings, db, tok, table = bench._client(a, a.operator_id)
    except inprocess.PersistentDatabaseRefused as e:
        return bench.refused(["PERSISTENT_DATABASE_REFUSED"], detail=str(e)[:200])
    who = Principal(actor_id=a.operator_id, roles=frozenset({"publisher", "brand_editor"}), human=True,
                    scope=Scope(tenant_id=a.tenant, brand_id=a.brand, property_id=None))
    try:
        try:
            prices, step = mc.prices_in_force()
            o = mc.offer(db, a.tenant, a.brand, brief_id=a.film, unit_id=a.scene, prices=prices, step_s=step)
            got = mc.order(db, settings, who, o, most=a.max_microcredits)
        except mc.ClipRefused as e:
            if e.code == "CLIP_NOT_READY":  # it was sent: this authorization is used up
                dev.finish(db, settings, who, environ=None, detail="one missing presenter clip")
            bench.emit({"event": "refused", "codes": [e.code], "detail": e.message, "problems": e.problems})
            return EXIT_REFUSED
        except GenerationRefused as e:
            return bench.refused([e.code], detail=str(e)[:300])
        if got["ordered"]:
            dev.finish(db, settings, who, environ=None, detail="one missing presenter clip")
        bench.emit({"event": "clip", "scene": a.scene, **got})
        return compose(a, settings, db, table, tok, mc.media_of(o, got["asset_sha256"]), o.aspect, bench.emit)
    finally:
        db.dispose()

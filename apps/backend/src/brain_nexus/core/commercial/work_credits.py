"""Credits of work that is not a finished piece: a single picture, a voice, a presenter, a generated scene, a media job (T34 to T36,
Mission 45; migration 0091), and of extra work for a piece that is being made or was made.

* Each kind of work has its own unit and its own price in the versions of the credit price (``prices``), entered by one named person
  and approved by another. Where no approved price stands, the order is refused before anything is held or sent; never zero, never a guess.
* The most the order can use is held before it goes out, under the lock of the client's wallet, inside the client's credits and the
  limit of its brand, for the whole order together. What was really made is used when it ends; the rest and what failed come back.
* An order whose outcome nobody knows keeps its hold until the outcome is known.
* Extra work for a piece names the hold of that piece and stays inside the share that was approved for it (``EXTRA``). Without an
  approved share there is no extra work.

A client without a subscription works as before: nothing is held. A stand-in provider makes a test, and a test is free. What belongs to a
piece is in the credits of the piece and is not counted again here.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain import credit_ledger as cl
from brain_nexus.core.clients import ClientError
from brain_nexus.core.commercial import prices, subscriptions, wallet
from brain_nexus.core.commercial.common import EXTRA, WORK_UNITS, now_utc

LARGE_PIXELS = 2 * 1024 * 1024       # a picture with more points than this has the price of a large one
LONGEST_FILM_MS = 600_000            # the longest film a media job makes: held where the order does not say its length
FILM_JOBS = frozenset({"video_render", "presenter_timeline", "presenter_clip", "production_render", "voiced_video", "delivery_transcode"})
FREE_JOBS = frozenset({"media_validation"})  # looks at a file and makes nothing
STILL_OPEN = "UNKNOWN"               # ``made``: nobody knows yet


@dataclass(frozen=True)
class Work:
    """One order. ``base`` names it: the same order asked again holds nothing twice."""

    base: str
    unit: str
    quantity: int


@dataclass(frozen=True)
class Held:
    work: Work
    key: str
    new: bool


def parts(n: int, size: int) -> int:
    """How many started units of ``size``: 61 seconds are two minutes. At least one."""
    return max(1, -(-int(n) // size))


def picture_unit(width: int, height: int) -> str:
    return "picture_large" if width * height > LARGE_PIXELS else "picture"


def of_request(role: str, request: Any) -> Work:
    """What an order to a provider asks for, in our units, from the order itself."""
    if role == "artwork":
        w, _, h = str(request.options.get("size", "")).partition("x")
        size = (int(w), int(h)) if w.isdigit() and h.isdigit() else (LARGE_PIXELS, 2)  # an unknown size holds the higher price
        return Work(f"order:{request.idempotency_key}", picture_unit(*size), int(request.options.get("n") or 1))
    if role == "narration":
        return Work(f"order:{request.idempotency_key}", "voice_text", parts(sum(len(t) for t in request.input_texts), 1000))
    return Work(f"order:{request.idempotency_key}", "presenter_second" if role == "presenter" else "clip_second",
                max(1, int(request.max_output_units or 1)))


def clip_base(brand: str, task_id: str, script_sha256: str) -> str:
    return f"clip:{brand}:{task_id}:{script_sha256[:24]}"


def job_base(idempotency_key: str) -> str:
    return f"job:{idempotency_key}"


def name_of(base: str) -> str:
    return "work:" + hashlib.sha256(base.encode()).hexdigest()[:48]


def price_of(conn: Connection, sub: Mapping[str, Any], unit: str) -> tuple[int, int]:
    """Credits of one unit and the version they come from: what was agreed for the running period, else the version in force (a kind of
    work that had no price when the period began). ``ClientError`` when no approved price stands."""
    if (n := sub["charges"].get(unit)) is not None:
        return int(n), int(sub["price_version"])
    now = prices.in_force(conn, now_utc())
    if now is not None and (n := now["charges"].get(unit)) is not None:
        return int(n), int(now["version"])
    raise ClientError(409, "CREDIT_PRICE_UNKNOWN", f"there is no credit price yet for: {WORK_UNITS.get(unit, unit)}. A platform administrator"
                      " enters it and another one approves it; nothing was held or sent", {"unit": unit})


def piece_hold(conn: Connection, tenant: str, run_id: str | None) -> dict[str, Any] | None:
    """The hold of the piece that a production run makes. ``None``: no such run, or its piece held nothing."""
    from brain_nexus.core.content_items import AUTOMATION_PREFIX

    try:
        run = str(uuid.UUID(run_id or ""))
    except ValueError:
        return None
    key = conn.execute(text("SELECT idempotency_key FROM brain_executions WHERE tenant_id=:t AND execution_id=CAST(:r AS uuid)"),
                       {"t": tenant, "r": run}).scalar()
    if key is not None and key.startswith(AUTOMATION_PREFIX):
        key = conn.execute(text("SELECT idempotency_key FROM automation_runs WHERE tenant_id=:t AND run_id::text=:k"),
                           {"t": tenant, "k": key.removeprefix(AUTOMATION_PREFIX)}).scalar()
    r = conn.execute(text("SELECT reservation_id, amount_microcredits, state, used_by_brand_id FROM credit_reservations WHERE tenant_id=:t"
                          " AND brand_id IS NULL AND idempotency_key=:k"), {"t": tenant, "k": f"run:{key}"}).mappings().first()
    return dict(r) if r else None


def _room_for_extra(conn: Connection, tenant: str, sub: Mapping[str, Any], parent: Mapping[str, Any], wanted: int) -> None:
    """Under the lock of the wallet: the extra work of a piece stays inside the approved share of what the piece holds."""
    if parent["state"] == "RELEASED":
        raise ClientError(409, "PIECE_CREDITS_GIVEN_BACK", "the credits of this piece were given back; nothing more is made for it")
    share, _ = price_of(conn, sub, EXTRA)
    used = int(conn.execute(text("SELECT coalesce(sum(CASE state WHEN 'SETTLED' THEN settled_microcredits WHEN 'RESERVED' THEN"
                                 " amount_microcredits ELSE 0 END), 0) FROM credit_reservations WHERE tenant_id=:t AND parent_reservation_id=:p"),
                            {"t": tenant, "p": parent["reservation_id"]}).scalar_one())
    room = int(parent["amount_microcredits"]) * share // 100 - used
    if wanted > room:
        raise ClientError(402, "PIECE_EXTRA_USED_UP", f"extra work for a piece may use {share} percent of its credits; this order needs more",
                          {"needed": wanted, "available": max(0, room)})


def hold(conn: Connection, tenant: str, brand: str, works: Iterable[Work], actor: str, *, work_kind: str, run_id: str | None = None,
         execution_id: str | None = None) -> list[Held]:
    """Hold everything an order can use, all or nothing (the caller's transaction). ``ClientError``: nothing is held. ``execution_id``: the run
    that asks for the hold itself (W30), written beside the entry."""
    todo = list({w.base: w for w in works}.values())
    sub = subscriptions.allowed(conn, tenant)
    if sub is None or not todo:
        return []
    priced = [(w, *price_of(conn, sub, w.unit)) for w in todo]
    cl.open_wallet(conn, tenant, None, "system:credits")
    cl.get_wallet(conn, tenant, None, lock=True)
    parent = piece_hold(conn, tenant, run_id)
    out: list[Held] = []
    fresh: list[tuple[Work, int, int, str]] = []
    for w, price, version in priced:
        name = name_of(w.base)
        rows = {r.idempotency_key: r.state for r in conn.execute(text(
            "SELECT idempotency_key, state FROM credit_reservations WHERE tenant_id=:t AND idempotency_key LIKE :k"), {"t": tenant, "k": name + ":%"})}
        live = next((k for k, s in rows.items() if s != "RELEASED"), None)
        if live is not None:  # held or used before: the same order again
            out.append(Held(w, live, False))
        else:
            fresh.append((w, price, version, f"{name}:{len(rows) + 1}"))
    if parent is not None and fresh:
        _room_for_extra(conn, tenant, sub, parent, sum(w.quantity * price for w, price, _v, _k in fresh))
    for w, price, version, key in fresh:
        amount = w.quantity * price
        r = cl.reserve(conn, tenant, None, amount, key, actor, execution_id, used_by_brand_id=brand, work_kind=work_kind, pipeline=w.unit, price_version=version,
                       unit=w.unit, quantity=w.quantity, unit_microcredits=price, parent_reservation_id=parent and parent["reservation_id"])
        if r["decision"] != "RESERVED":
            wallet.refuse(conn, tenant, amount, r)
        out.append(Held(w, key, True))
    return out


def needed(conn: Connection, tenant: str, brand: str, works: Iterable[Work], *, run_id: str | None = None) -> dict[str, Any] | None:
    """What an order would hold, for the plan of an order; ``problem`` says why it would be refused. Writes nothing."""
    try:
        sub = subscriptions.allowed(conn, tenant)
        if sub is None:
            return None
        lines = [{"unit": w.unit, "name": WORK_UNITS[w.unit], "quantity": w.quantity, "microcredits": w.quantity * price_of(conn, sub, w.unit)[0]}
                 for w in works]
        total = sum(x["microcredits"] for x in lines)
        if (parent := piece_hold(conn, tenant, run_id)) is not None:
            _room_for_extra(conn, tenant, sub, parent, total)
        problem = None
        if total > wallet.available(conn, tenant):
            problem = {"code": "CLIENT_CREDITS_USED_UP", "detail": "the client's credits are not enough for this order"}
        return {"microcredits": total, "lines": lines, "problem": problem}
    except ClientError as e:
        return {"microcredits": None, "lines": [], "problem": {"code": e.code, "detail": e.message}}


def close(conn: Connection, tenant: str, base: str, made: int, why: str, actor: str = "system:work-end", execution_id: str | None = None) -> dict[str, Any] | None:
    """The order ended: ``made`` units were made (0: none, everything comes back). Once; more than was held is never taken. ``None``: nothing
    is held for it."""
    find = text("SELECT idempotency_key, amount_microcredits, unit_microcredits FROM credit_reservations WHERE tenant_id=:t"
                " AND brand_id IS NULL AND idempotency_key LIKE :k AND state='RESERVED'")
    args = {"t": tenant, "k": name_of(base) + ":%"}
    if conn.execute(find, args).first() is None:  # most work belongs to a piece and holds nothing of its own
        return None
    cl.get_wallet(conn, tenant, None, lock=True)  # the wallet first, like everybody else
    if (r := conn.execute(find, args).first()) is None:
        return None
    if made > 0:
        return cl.settle(conn, tenant, None, r.idempotency_key, min(int(r.amount_microcredits), made * int(r.unit_microcredits)), "accepted", actor,
                         execution_id, reason=why)
    return cl.settle(conn, tenant, None, r.idempotency_key, None, "cancelled", actor, execution_id, reason=why)


# ---- where the work ends -------------------------------------------------------------------------------------------------------
def clip_ended(conn: Connection, job: Mapping[str, Any]) -> None:
    """A presenter clip reached a state (``VideoJobStore.transition``, in its transaction). An uncertain one keeps its hold."""
    base = clip_base(job["brand_id"], job["task_id"], job["script_sha256"])
    if job["state"] == "COMPLETED":
        close(conn, job["tenant_id"], base, parts(job.get("duration_ms") or 1, 1000), "the clip was made")
    elif job["state"] in ("FAILED", "CANCELLED", "REFUSED", "HELD"):
        close(conn, job["tenant_id"], base, 0, "no clip was made")


def _film_ms(x: Any) -> int:
    """The longest length a result names."""
    if isinstance(x, Mapping):
        own = x.get("duration_ms")
        return max([int(own) if isinstance(own, (int, float)) and not isinstance(own, bool) else 0, *(_film_ms(v) for v in x.values())])
    return max((_film_ms(v) for v in x), default=0) if isinstance(x, (list, tuple)) else 0


def job_made(job: Mapping[str, Any]) -> int:
    """How many units a media job that ended made."""
    if job["state"] != "SUCCEEDED":
        return 0
    return parts(_film_ms(job.get("output")), 60_000) if job["job_type"] in FILM_JOBS else 1


def job_ended(conn: Connection, job: Mapping[str, Any]) -> None:
    """A media job ended (``MediaJobStore.finalize``, in its transaction)."""
    n = job_made(job)
    close(conn, job["tenant_id"], job_base(job["idempotency_key"]), n, "the job was finished" if n else "the job made nothing")


def of_job(conn: Connection, tenant: str, brand: str, job_type: str, params: Mapping[str, Any], idempotency_key: str) -> Work | None:
    """What a media job can use at most. ``None``: it makes nothing."""
    if job_type in FREE_JOBS:
        return None
    if job_type not in FILM_JOBS:
        return Work(job_base(idempotency_key), "media_job", 1)
    ms = int(params.get("max_duration_ms") or 0)
    if not ms and (sha := params.get("asset_sha256") or params.get("voice_wav_sha256")):  # the film is as long as what it is made from
        ms = int(conn.execute(text("SELECT max(duration_ms) FROM media_assets WHERE tenant_id=:t AND brand_id=:b AND sha256=:s"),
                              {"t": tenant, "b": brand, "s": sha}).scalar() or 0)
    return Work(job_base(idempotency_key), "film_minute", parts(ms or LONGEST_FILM_MS, 60_000))


class OrderCredits:
    """The credits of one order of real media outside the making of a piece (``media.generation.order``)."""

    def __init__(self, db: Any, tenant: str, brand: str, actor: str, run_id: str | None):
        self.db, self.tenant, self.brand, self.actor, self.run_id = db, tenant, brand, actor, run_id
        self.held: dict[str, Held] = {}

    def works(self, plan: Any) -> dict[str, Work]:
        roles = {n.need_id: n.role for n in plan.needs}
        out: dict[str, Work] = {}
        for k, p in plan.prepared.items():
            if p.request is None or p.status != "PREPARED":
                continue
            role = roles.get(k, "narration")  # ``<need>+voice``: the words a presenter speaks
            w = of_request(role, p.request)
            if role == "presenter":
                from brain_nexus.media.video_tasks import script_sha256

                task = p.detail["task"]
                w = Work(clip_base(self.brand, task.task_id, script_sha256(task.script)), w.unit, w.quantity)
            out[k] = w
        return out

    def needed(self, plan: Any) -> dict[str, Any] | None:
        with self.db.scoped(self.tenant) as conn:
            return needed(conn, self.tenant, self.brand, self.works(plan).values(), run_id=self.run_id)

    def hold(self, plan: Any) -> None:
        works = self.works(plan)
        with self.db.scoped(self.tenant) as conn:
            got = hold(conn, self.tenant, self.brand, works.values(), self.actor, work_kind="generation", run_id=self.run_id)
        by = {h.work.base: h for h in got}
        self.held = {k: by[w.base] for k, w in works.items() if w.base in by}

    def let_go(self) -> None:
        """Nothing was sent."""
        with self.db.scoped(self.tenant) as conn:
            for h in self.held.values():
                if h.new:
                    close(conn, self.tenant, h.work.base, 0, "nothing was ordered", self.actor)

    def close(self, items: Iterable[Any]) -> None:
        """What was made is used, what failed comes back, what nobody knows stays held."""
        if not self.held:
            return
        by = {i.need_id: i for i in items}
        with self.db.scoped(self.tenant) as conn:
            for k, h in self.held.items():
                made = self._made(conn, k, h, by.get(k))
                if made != STILL_OPEN:
                    close(conn, self.tenant, h.work.base, int(made), "what was ordered was made" if made else "it was not made", self.actor)

    def _made(self, conn: Connection, k: str, h: Held, it: Any) -> int | str:
        if it is None:  # the voice of a presenter: only the order itself says what became of it
            state = conn.execute(text("SELECT state FROM provider_requests WHERE tenant_id=:t AND idempotency_key=:k"),
                                 {"t": self.tenant, "k": h.work.base.removeprefix("order:")}).scalar()
            return h.work.quantity if state == "SUCCEEDED" else STILL_OPEN if state in ("PENDING", "SENT", "UNCERTAIN") else 0
        if it.status in ("UNCERTAIN", "RENDERING"):
            return STILL_OPEN
        if it.status != "READY" or (it.replayed and h.new):  # bought before this order: it is not paid again
            return 0
        return min(h.work.quantity, parts(it.duration_ms, 1000)) if h.work.unit.endswith("_second") and it.duration_ms else h.work.quantity


def still_going(conn: Connection, tenant: str, key: str) -> bool:
    """A media job, a clip or an order to a provider that this hold belongs to has not ended."""
    if not key.startswith("work:"):
        return False
    base = key.rsplit(":", 1)[0]
    bases = [job_base(k) for k in conn.execute(text("SELECT idempotency_key FROM media_jobs WHERE tenant_id=:t AND state IN ('QUEUED', 'RUNNING')"),
                                               {"t": tenant}).scalars()]
    bases += [clip_base(*r) for r in conn.execute(text("SELECT brand_id, task_id, script_sha256 FROM video_jobs WHERE tenant_id=:t AND state IN"
                                                       " ('PREPARED', 'SUBMITTED', 'PROCESSING', 'UNCERTAIN')"), {"t": tenant})]
    bases += [f"order:{k}" for k in conn.execute(text("SELECT idempotency_key FROM provider_requests WHERE tenant_id=:t AND state IN ('PENDING',"
                                                      " 'SENT', 'UNCERTAIN')"), {"t": tenant}).scalars()]
    return base in {name_of(b) for b in bases}


def hold_order(db: Any, tenant: str, brand: str, work: Work, actor: str, work_kind: str) -> Held | None:
    with db.scoped(tenant) as conn:
        got = hold(conn, tenant, brand, [work], actor, work_kind=work_kind)
    return got[0] if got else None


def end_order(db: Any, tenant: str, held: Held | None, made: int, why: str) -> None:
    if held is not None:
        with db.scoped(tenant) as conn:
            close(conn, tenant, held.work.base, made, why)


def run_of_brief(conn: Connection, tenant: str, brand: str, brief_id: str) -> str | None:
    """The production run a brief was written for; ``None``: a brief of its own."""
    ref = conn.execute(text("SELECT brief->'messaging'->>'copy_ref' FROM creative_briefs WHERE tenant_id=:t AND brand_id=:b AND brief_id=:i"),
                       {"t": tenant, "b": brand, "i": brief_id}).scalar()
    m = re.fullmatch(r"script:production-run:([0-9a-f-]{36})", str(ref or ""))
    return m.group(1) if m else None


__all__ = ["OrderCredits", "Work", "clip_base", "clip_ended", "close", "end_order", "hold", "hold_order", "job_ended", "needed", "of_job", "of_request", "parts", "picture_unit",
           "piece_hold", "price_of", "run_of_brief", "still_going"]

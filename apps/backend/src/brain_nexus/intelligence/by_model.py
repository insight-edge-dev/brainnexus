"""A model reads chosen pages (Mission 48; PROPOSED ADR-0089): an order of a named person, with a limit, through the provider gateway like every other paid order.

* Off until three things hold: the profile has an amount for it, the client's own budget covers it (``connectors.client_spend``), and the installation is open for real orders.
* On a server the worker that holds the provider keys carries it out (``start_loop``); the API and the research worker never can. Elsewhere a simulated model answers, free of
  charge, and what it says is stored as synthetic.
* Only pages whose source is open, whose words may be kept and that AI may read; never a page that speaks to a program.
* A statement counts only when its words stand in the page. It waits for a person like any other."""

from __future__ import annotations

import hashlib
import logging
import threading
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, row
from brain_nexus.core.contracts import Scope
from brain_nexus.core.taxonomy import uuid_or_422
from brain_nexus.intelligence import facts as F
from brain_nexus.intelligence import rules as R
from brain_nexus.intelligence.profiles import SYSTEM, Research, need_use

LOG = logging.getLogger("brain_nexus.company_research")
LEASE, LOOK_S, MOST_PARTS, TRIES = timedelta(minutes=10), 20.0, 8, 3
ATTRIBUTION = {"role_id": "A15", "capability_id": "C096", "workflow_id": "W12"}
READABLE = ("d.state='read' AND d.same_as IS NULL AND s.state='approved' AND k.status='active' AND k.ai_use='allowed' AND NOT v.flags && ARRAY['instruction_like', 'text_not_kept']"
            " AND v.text <> '(deleted)'")
JOINED = (" FROM ci_documents d JOIN ci_document_versions v ON v.document_id=d.document_id AND v.version=d.version JOIN ci_sources s ON s.source_id=d.source_id"
          " JOIN knowledge_sources k ON k.source_id=s.knowledge_source_id")
COLS = ("order_id, state, cardinality(document_ids) AS pages, cardinality(done_ids) AS pages_done, max_microcredits, spent_microcredits, statements, real, why, ordered_by, created_at,"
        " finished_at")


def parts(body: str, most: int) -> list[str]:
    """Every word of a page in pieces that fit into one request, cut between lines, or inside a line that is too long."""
    out, cur = [], ""
    for line in body.split("\n"):
        for piece in [line[i:i + most] for i in range(0, max(len(line), 1), most)]:
            if cur and len(cur) + len(piece) + 1 > most:
                out.append(cur)
                cur = ""
            cur = f"{cur}\n{piece}" if cur else piece
    return [x for x in [*out, cur] if len(x.strip()) >= 20]


class ModelReading(Research):
    def __init__(self, db: Any, settings: Any, *, ai_factory: Callable[..., Any] | None = None, gateway: Callable[[], Any] | None = None, **more: Any):
        super().__init__(db, settings, **more)
        self.ai_factory, self._gateway = ai_factory, gateway

    def gateway(self) -> Any:
        from brain_nexus.connectors.provider_gateway import ProviderGateway
        from brain_nexus.connectors.provider_setup import configure_gateway

        return self._gateway() if self._gateway else configure_gateway(ProviderGateway(self.db, self.settings))

    def spent(self, conn: Connection) -> int:
        """This month, with what an open order may still use."""
        month = self.clock().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return int(conn.execute(text("SELECT (SELECT coalesce(sum(microcredits), 0) FROM ci_usage WHERE kind='extraction' AND at >= :m) + (SELECT coalesce(sum(greatest(max_microcredits -"
                                     " spent_microcredits, 0)), 0) FROM ci_model_orders WHERE finished_at IS NULL)"), {"m": month}).scalar_one())

    # ---- people ------------------------------------------------------------------------------------------------------------------------
    def listing(self, p: Principal, tenant: str, brand: str, limit: int = 20) -> dict[str, Any]:
        from brain_nexus.core import generation_activation as ga

        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            pr = self.profile(conn)
            rows = [row(r) for r in conn.execute(text(f"SELECT {COLS} FROM ci_model_orders ORDER BY created_at DESC LIMIT :n"), {"n": limit}).mappings()]
            free = conn.execute(text(f"SELECT count(*){JOINED} WHERE {READABLE}")).scalar_one()
            used = self.spent(conn)
            paid = conn.execute(text("SELECT sum(spent_microcredits), sum(cardinality(done_ids)) FROM ci_model_orders WHERE real AND cardinality(done_ids) > 0")).one()
        month = pr["settings"].money_month_microcredits if pr else 0
        real = ga.server(self.settings) is not None
        why = ("reading by a model is switched off in the profile" if pr and "model_reading" not in pr["settings"].uses else "the profile gives no money for this: only the fixed rules read" if real and not month else None)
        return {"orders": rows, "readable_pages": free, "month_microcredits": month, "used_microcredits": used,
                "average_page_microcredits": -(-int(paid[0]) // int(paid[1])) if paid[1] else None, "simulated": not real, "closed_because": why,
                "may_change": self.may_write(p, tenant, brand)}

    def order(self, p: Principal, tenant: str, brand: str, document_ids: list[str], *, max_microcredits: int, idempotency_key: str | None = None, code: str | None = None) -> dict[str, Any]:
        from brain_nexus.core import generation_activation as ga

        self.writer(p, tenant, brand)
        ids = list(dict.fromkeys(uuid_or_422(x, "document_ids") for x in document_ids))
        if not 1 <= len(ids) <= 50:
            raise ClientError(422, "VALIDATION_FAILED", "choose between 1 and 50 pages")
        real = ga.server(self.settings) is not None
        with self.scope(tenant, brand) as conn:
            if idempotency_key and (old := conn.execute(text(f"SELECT {COLS} FROM ci_model_orders WHERE idempotency_key=:k"), {"k": idempotency_key}).mappings().first()):
                return {**row(old), "duplicate": True}
            pr = self.need_profile(conn, lock=True)
            if pr["status"] != "active":
                raise ClientError(409, "PROFILE_PAUSED", f"the research of this company is {pr['status']}")
            need_use(pr["settings"], "model_reading")
            if conn.execute(text("SELECT 1 FROM ci_model_orders WHERE finished_at IS NULL")).first():
                raise ClientError(409, "WORK_OPEN", "a model is reading for this company already")
            good = conn.execute(text(f"SELECT count(*){JOINED} WHERE {READABLE} AND d.document_id = ANY(CAST(:i AS uuid[]))"), {"i": ids}).scalar_one()
            if good != len(ids):
                raise ClientError(409, "PAGE_NOT_READABLE", f"{len(ids) - good} of the chosen pages may not be given to a model (source closed, no permission for AI, words not kept, or the"
                                                            " same text stands in another page)")
            month = pr["settings"].money_month_microcredits
            if real and (max_microcredits <= 0 or self.spent(conn) + max_microcredits > month):
                raise ClientError(409, "MODEL_MONEY_USED_UP", "the amount of the profile for reading by a model does not cover this order in this month")
        run = self._open(p, tenant, brand, ids, max_microcredits, code) if real else None
        try:
            with self.scope(tenant, brand) as conn:
                oid = str(conn.execute(text(
                    "INSERT INTO ci_model_orders (tenant_id, brand_id, document_ids, max_microcredits, real, execution_id, idempotency_key, ordered_by) VALUES (:t, :b, CAST(:i AS uuid[]), :m,"
                    " :r, CAST(:e AS uuid), :k, :a) RETURNING order_id"),
                    {"t": tenant, "b": brand, "i": ids, "m": max_microcredits if real else 0, "r": real, "e": run, "k": idempotency_key, "a": p.actor_id}).scalar_one())
                self.audit(conn, p, tenant, brand, "model_ordered", oid, {"order_id": oid, "pages": len(ids), "max_microcredits": max_microcredits if real else 0, "simulated": not real})
        except Exception as e:
            self._close(tenant, brand, run)  # nothing was ordered: the money that was set aside is free again
            if isinstance(e, IntegrityError) and getattr(e.orig, "sqlstate", None) == "23505":  # somebody else ordered in the same moment
                raise ClientError(409, "WORK_OPEN", "a model is reading for this company already") from e
            raise
        if not real:
            self.work(tenant, brand, oid)
        with self.scope(tenant, brand) as conn:
            return row(conn.execute(text(f"SELECT {COLS} FROM ci_model_orders WHERE order_id=:o"), {"o": oid}).mappings().one())

    def _open(self, p: Principal, tenant: str, brand: str, ids: list[str], most: int, code: str | None) -> str:
        """The money of this order is set aside in the client's own books, in the name of the person who gives it. Refused with the reason, before anything is stored here."""
        from types import SimpleNamespace

        from brain_nexus.agents.central_brain.contracts import ExecutionStatus
        from brain_nexus.agents.central_brain.store import BrainStore
        from brain_nexus.connectors import client_spend as cs
        from brain_nexus.media.client_spending import ClientSpending

        gw, books, key = self.gateway(), BrainStore(self.db, self.settings), f"company-reading:{uuid.uuid4()}"
        how = ClientSpending(SimpleNamespace(db=self.db, settings=self.settings), gw)._person(p, code)
        made, _ = books.create(tenant_id=tenant, brand_id=brand, property_id=None, actor_id=p.actor_id, correlation_id=key, idempotency_key=key,
                               request_sha256=hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest(), objective={"kind": "company_reading", "ai_mode": "real", "pages": len(ids)})
        run = str(made["execution_id"])
        with self.db.scoped(tenant, brand) as conn:
            why = cs.open_run(conn, self.settings, run, actor_id=p.actor_id, attestation=how, planned={"openai": most}, config_sha256=gw.provider_config_sha256)
        if why:
            books.transition(tenant, brand, run, ExecutionStatus.HELD, reason=f"nothing was ordered: {cs.details(why)}"[:400])
            raise ClientError(409, "MODEL_NOT_OPEN", cs.details(why)[:300])
        books.transition(tenant, brand, run, ExecutionStatus.PLANNED, reason="a model may read the chosen pages of the company")
        books.transition(tenant, brand, run, ExecutionStatus.RUNNING, reason="waits for the worker with the provider keys")
        return run

    def cancel(self, p: Principal, tenant: str, brand: str, order_id: str, reason: str) -> dict[str, Any]:
        self.writer(p, tenant, brand)
        oid = uuid_or_422(order_id, "order_id")
        with self.scope(tenant, brand) as conn:
            r = conn.execute(text("UPDATE ci_model_orders SET state='cancelled', finished_at=now(), lease_until=NULL, why=:w WHERE order_id=:o AND finished_at IS NULL RETURNING execution_id"),
                             {"w": reason[:400], "o": oid}).first()
            if r is None:
                raise ClientError(409, "INVALID_STATE", "this order is not open")
            self.audit(conn, p, tenant, brand, "model_cancelled", oid, {"order_id": oid, "reason": reason})
        self._close(tenant, brand, r[0])
        with self.scope(tenant, brand) as conn:
            return row(conn.execute(text(f"SELECT {COLS} FROM ci_model_orders WHERE order_id=:o"), {"o": oid}).mappings().one())

    def _close(self, tenant: str, brand: str, run: Any) -> None:
        if run is None:
            return
        from brain_nexus.agents.central_brain.contracts import ExecutionStatus
        from brain_nexus.agents.central_brain.store import BrainStore
        from brain_nexus.connectors import client_spend as cs

        cs.end_run(self.db, tenant, brand, str(run))
        try:
            BrainStore(self.db, self.settings).transition(tenant, brand, str(run), ExecutionStatus.PREPARED, reason="the pages were read, or the order was ended")
        except ValueError:
            pass  # it had ended already

    # ---- the worker with the keys ---------------------------------------------------------------------------------------------------------
    def waiting(self, limit: int = 5) -> list[tuple[str, str, str]]:
        with self.db.engine.begin() as conn:
            return [(r[0], r[1], str(r[2])) for r in conn.execute(text("SELECT tenant_id, brand_id, order_id FROM ci_model_waiting(:n)"), {"n": limit})]

    def work(self, tenant: str, brand: str, order_id: str) -> str:
        with self.scope(tenant, brand) as conn:
            o = conn.execute(text("UPDATE ci_model_orders SET state='running', lease_until=now() + :l, attempts=attempts + 1 WHERE order_id=:o AND (state='waiting' OR (state='running' AND"
                                  " lease_until < now())) RETURNING *"), {"l": LEASE, "o": order_id}).mappings().first()
            s = self.need_profile(conn)["settings"]
        if o is None:
            return "taken"
        o, why = dict(o), None
        if o["attempts"] > TRIES:
            why = "stopped several times without an end; nothing more is ordered"
        try:
            ai = None if why else self._ai(tenant, brand, o)
            for did in o["document_ids"] if ai else ():
                if did in o["done_ids"]:
                    continue
                if (why := self._page(tenant, brand, s, o, ai, did)) is not None:
                    break
        except Exception as e:  # noqa: BLE001 - whatever went wrong: what was stored stays, and a person sees why it ended
            LOG.warning("a model did not finish reading", extra={"event": "company_model_stopped", "error": type(e).__name__})
            why = f"{type(e).__name__}: {e}"[:400]
        state = "held" if why else "done"
        with self.scope(tenant, brand) as conn:
            conn.execute(text("UPDATE ci_model_orders SET state=:s, why=:w, lease_until=NULL, finished_at=now() WHERE order_id=:o AND finished_at IS NULL"), {"s": state, "w": why, "o": order_id})
            self.audit(conn, None, tenant, brand, "model_finished", str(order_id), {"order_id": str(order_id), "state": state, "why": why}, ok=why is None)
        self._close(tenant, brand, o["execution_id"])
        return state

    def _ai(self, tenant: str, brand: str, o: dict[str, Any]) -> Any:
        from brain_nexus.agents.central_brain.intelligence.company_tasks import COMPANY_FACTS
        from brain_nexus.agents.central_brain.production_b9c_ai import StageAI
        from brain_nexus.connectors import client_spend as cs

        gw, scope = self.gateway(), Scope(tenant_id=tenant, brand_id=brand, property_id=None)
        if o["real"]:
            gw = cs.for_run(gw, str(o["execution_id"]))
        who = Principal(actor_id=o["ordered_by"], roles=frozenset({"publisher"}), human=True, scope=scope)
        ai = (self.ai_factory or StageAI)(gw, who, scope, run_id=str(o["execution_id"] or o["order_id"]), mode="real" if o["real"] else "mock",
                                          max_microcredits=o["max_microcredits"] or None, tasks=frozenset({COMPANY_FACTS}), attribution=ATTRIBUTION)
        if o["real"] and ai.effective_mode != "real":
            raise ClientError(503, "MODEL_NOT_OPEN", ", ".join(sorted({r["code"] for r in ai.refusals}))[:300])
        return ai

    def _page(self, tenant: str, brand: str, s: Any, o: dict[str, Any], ai: Any, did: Any) -> str | None:
        """Every part of one page. None: read, or not to be read any more; otherwise why the order ends here."""
        from brain_nexus.agents.central_brain.intelligence.company_tasks import COMPANY_FACTS, MAX_PAGE, day
        from brain_nexus.agents.central_brain.model_tasks import ModelTaskHeld

        with self.scope(tenant, brand) as conn:
            if conn.execute(text("SELECT state FROM ci_model_orders WHERE order_id=:o"), {"o": o["order_id"]}).scalar() != "running":
                return "ended by a person"
            d = conn.execute(text(f"SELECT d.document_id, d.version, d.title, d.source_id, v.text, v.synthetic{JOINED} WHERE {READABLE} AND d.document_id=:d"), {"d": did}).mappings().first()
        found, model, synthetic, before, stop = [], "none", True, ai.summary()["real_spent_microcredits"], None
        names = tuple(dict.fromkeys(x[:120] for x in (*s.names, *s.competitors, *s.products, *s.people, *s.regulators)))[:60]
        for piece in parts(d["text"], MAX_PAGE)[:MOST_PARTS] if d else ():  # closed in the meantime: not sent
            try:
                got, prov = ai.run(COMPANY_FACTS, {"page": piece, "title": (d["title"] or "")[:300], "names": names})
            except ModelTaskHeld as e:
                stop = f"the model gave no usable answer: {e}"[:400]
                break
            if prov["kind"] == "deterministic" or prov["fallback_used"] or prov["guard_findings"]:
                stop = f"the model gave no usable answer: {prov['fallback_reason'] or 'refused by the output guard'}"[:400]
                break
            model, synthetic = f"{prov['model_id']} {prov['template']}", prov["kind"] != "real"
            for f in got["facts"]:
                at = d["text"].find(f["quote"])
                if at < 0:
                    continue  # across the cut of two parts; the check of the task saw the part only
                a, z = day(f["event_from"]), day(f["event_to"])
                said = R.days_in(f["quote"])
                found.append({"kind": f["kind"], "statement": f["statement"], "quote": f["quote"], "quote_start": at, "key": R.sha(f["statement"]),
                              "day": (a, z, said[2] if said else R.ESTIMATED) if a and z else None, "subject": f["subject"] or None,
                              "topics": [x for x in s.topics if x.lower() in f["quote"].lower()][:24], "entities": [], "relations": [], "figures": F.figures(f["quote"]), "confidence": 60})
        paid = ai.summary()["real_spent_microcredits"] - before
        with self.scope(tenant, brand) as conn:
            n = F.store(conn, tenant, brand, s, source_id=str(d["source_id"]), document_id=str(did), version=d["version"], found=found, by=f"model:{model}"[:120], proposed_by=SYSTEM, held=None,
                        synthetic=synthetic or d["synthetic"], now=self.clock()) if d and found else 0
            conn.execute(text("UPDATE ci_model_orders SET done_ids=CASE WHEN :ok THEN done_ids || CAST(:d AS uuid) ELSE done_ids END, statements=statements + :n, spent_microcredits="
                              "spent_microcredits + :p, lease_until=CASE WHEN state='running' THEN now() + :l END WHERE order_id=:o"),
                         {"ok": stop is None, "d": did, "n": n, "p": paid, "l": LEASE, "o": o["order_id"]})
            conn.execute(text("INSERT INTO ci_usage (tenant_id, brand_id, source_id, kind, requests, microcredits) VALUES (:t, :b, :s, 'extraction', :r, :p)"),
                         {"t": tenant, "b": brand, "s": d["source_id"] if d else None, "r": 1 if d else 0, "p": paid})
        return stop


def start_loop(db: Any, settings: Any, stop: threading.Event, look_s: float = LOOK_S) -> threading.Thread | None:
    """In the worker that holds the provider keys, on a server only."""
    from brain_nexus.core.generation_activation import server

    if db is None or server(settings) is None:
        return None
    me = ModelReading(db, settings)

    def run() -> None:
        while not stop.is_set():
            try:
                for w in me.waiting():
                    me.work(*w)
            except Exception as e:  # noqa: BLE001 - the worker goes on; the order waits
                LOG.warning("orders for company pages were not looked at", extra={"event": "company_model_failed", "error": type(e).__name__})
            stop.wait(look_s)
    t = threading.Thread(target=run, name="company-reading", daemon=True)
    t.start()
    return t


__all__ = ["ModelReading", "parts", "start_loop"]

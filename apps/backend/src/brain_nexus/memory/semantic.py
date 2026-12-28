"""Mission 44 (D-09; operator-approved beyond RC4): search of stored knowledge by meaning, with real embeddings.

Used only when three things hold; otherwise the search by words (``memory.search``) answers and the reason is given:

1. the owner chose a model (``BN_MEMORY_EMBEDDING_PROVIDER``, ``_MODEL_ID``, ``_DIM``) and its space is registered;
2. the knowledge has been indexed in that space (``run_index``: started by a person, in batches, restartable);
3. the question's own vector is stored already, or an authorization allows the one small order it costs.

Every order goes through the provider gateway with its own reservation. A development test is a named person's work, so a
scheduled run asks with stored vectors only. A text is sent once per client and space: its vector is found again by the
hash of the text. Vectors of two spaces are never compared, and no vector of another client is read or reused.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import ai_use
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, operator_tenant, require_platform_admin
from brain_nexus.core.contracts import Scope, format_utc
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.memory import revocation, spaces
from brain_nexus.memory.embeddings import EmbeddingRefused, chunk, vec_literal

MODE = "meaning"
LEVELS = ("shared", "client", "brand")
BATCH, BATCH_CHARS, PASSAGE_CHARS = 64, 60_000, 1500
MAX_BATCHES = 20  # one click; a larger job is continued by the next one
NEAREST = 60
# The cosine of short texts from the documented models lies in this band; below it, nothing is alike. Sandbox values.
COS_LOW, COS_SPAN = 0.15, 0.45
WHY = {
    "NOT_CONFIGURED": "no model for meaning is chosen",
    "NOT_REGISTERED": "the chosen model has not been authorized by the owner yet",
    "NOT_INDEXED": "this knowledge has not been prepared for the search by meaning yet",
    "NOT_AUTHORIZED": "no authorization covers the small order this needs",
    "ORDER_FAILED": "the provider did not answer the question's order",
}


@dataclass(frozen=True)
class Meaning:
    """What the search by meaning can say about one question. ``used`` False: ``code`` and ``reason`` say why not."""

    used: bool
    code: str | None = None
    reason: str | None = None
    space_id: str | None = None
    synthetic: bool = False
    near: dict[tuple[str, str], tuple[float, str]] = field(default_factory=dict)

    def ids(self, level: str) -> list[str]:
        return [i for (lv, i) in self.near if lv == level]

    def closeness(self, level: str, item_id: str, whole: str) -> float | None:
        """0..1, or ``None`` when the item is not indexed or was changed since."""
        hit = self.near.get((level, item_id))
        if hit is None or hit[1] != sha(whole):
            return None
        return max(0.0, min(1.0, (hit[0] - COS_LOW) / COS_SPAN))


def off(code: str, more: str = "") -> Meaning:
    return Meaning(False, code, WHY.get(code, code) + (f" ({more})" if more else ""))


def sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def blend(words: float, meaning: float | None) -> float:
    """An item can be found by either way; both together count most."""
    return words if meaning is None else round(max(words, 0.75 * meaning + 0.25 * words), 6)


def item_text(title: str | None, content: str | None) -> str:
    return f"{(title or '').strip()}\n{(content or '').strip()}".strip()


def passages(title: str | None, content: str | None) -> list[str]:
    head = (title or "").strip()
    return [f"{head}\n{c}".strip() for c in chunk(content or "", PASSAGE_CHARS, 0)] or ([head] if head else [])


# ---- what is possible now -------------------------------------------------------------------------------------------------
def chosen_space(environ: Any = None) -> dict[str, Any] | None:
    s = spaces.configured_space(environ)
    return s if s.get("space_id") else None


def _usable(conn: Connection, s: dict[str, Any]) -> tuple[spaces.EmbeddingSpace | None, str]:
    try:
        return spaces.require_usable(conn, s["space_id"], s["dim"], s["provider"] == "mock"), ""
    except EmbeddingRefused as e:
        return None, e.message


def _gateway(db: Any, settings: Any) -> Any:
    from brain_nexus.connectors.provider_gateway import ProviderGateway
    from brain_nexus.connectors.provider_setup import configure_gateway

    if settings is None:
        from brain_nexus.config.settings import load_settings

        settings = load_settings()
    return configure_gateway(ProviderGateway(db, settings))


def _request(s: dict[str, Any], p: Principal, texts: Sequence[str], key: str, run_id: str) -> Any:
    from brain_nexus.connectors.provider_types import Operation, ProviderRequest

    return ProviderRequest(idempotency_key=key, correlation_id=run_id, tenant_id=p.scope.tenant_id, brand_id=p.scope.brand_id,
                           provider_id=s["provider"], operation=Operation.EMBEDDING, input_texts=tuple(texts),
                           model_id=None if s["provider"] == "mock" else s["model_id"], options={"dimensions": s["dim"]},
                           run_id=run_id)


def order_problem(conn: Connection, gw: Any, p: Principal, s: dict[str, Any], amount: int | None, run_id: str) -> str | None:
    """Would the gateway let this person place this order? Read-only, so that a search never causes a refusal record or an
    automatic stop. The gateway decides again when the order is placed."""
    from brain_nexus.connectors import activation_b91 as act
    from brain_nexus.connectors import development_mode as dev

    if s["provider"] == "mock":
        return None
    if amount is None:
        return "the price of the model is not known"
    a = gw.development(conn, p.scope.tenant_id, s["provider"])
    if a is not None:
        bad = dev.problems(conn, a, config_sha256=gw.provider_config_sha256, model_ids=[s["model_id"]], actor_id=p.actor_id,
                           human=bool(p.human), amount=amount, run_id=run_id)
        return bad[0]["detail"] if bad else None
    if gw.activation_required and act.billing_limit(conn, p.scope.tenant_id, s["provider"]) is not None:
        return None
    return dev.TEXTS["DEVELOPMENT_NOT_AUTHORIZED"]


def _order(gw: Any, p: Principal, s: dict[str, Any], texts: Sequence[str], key: str, run_id: str
           ) -> tuple[list[list[float]], bool, int]:
    from brain_nexus.connectors.development_mode import started_by
    from brain_nexus.connectors.provider_types import ErrorKind, ProviderError

    with started_by(p.actor_id, bool(p.human)):
        out = gw.execute(p, p.scope, _request(s, p, texts, key, run_id))
    if out.response is None:
        raise out.error or ProviderError(ErrorKind.INVALID_REQUEST, f"{out.reason}: no replayable response")
    r = out.response
    vecs = [list(map(float, v)) for v in (r.embeddings or ())]
    if len(vecs) != len(texts) or any(len(v) != s["dim"] for v in vecs):
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "the vectors do not fit the chosen model")
    if bool(r.synthetic) != (s["provider"] == "mock"):
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "test vectors and real vectors are never mixed")
    return vecs, bool(r.synthetic), int(r.usage.cost_microcredits or 0)


# ---- asking --------------------------------------------------------------------------------------------------------------
def look(db: Any, settings: Any, p: Principal, brand_id: str, query: str, *, levels: Sequence[str] = LEVELS, gateway: Any = None,
         environ: Any = None) -> Meaning:
    """The stored items nearest in meaning. ``p`` is narrowed to the brand. Only ids and closeness come back: the caller
    reads the items under its own authorization."""
    s = chosen_space(environ)
    if s is None:
        return off("NOT_CONFIGURED")
    query = query.strip()
    tenant, h = p.scope.tenant_id, sha(query)
    wanted = [(lv, scope) for lv, scope in (("shared", (operator_tenant(), None)), ("client", (tenant, brand_id)),
                                            ("brand_chunk", (tenant, brand_id)), ("brand_item", (tenant, brand_id)))
              if lv.split("_")[0] in levels]
    with db.scoped(tenant, brand_id) as conn:
        space, why = _usable(conn, s)
        if space is None:
            return off("NOT_REGISTERED", why)
    have = False
    for lv, scope in wanted:
        with db.scoped(*scope) as conn:
            have = have or conn.execute(text(
                "SELECT 1 FROM semantic_vectors WHERE tenant_id=:t AND space_id=:s AND level=:l LIMIT 1"),
                {"t": scope[0], "s": s["space_id"], "l": lv}).first() is not None
    if not have:
        return off("NOT_INDEXED")
    with db.scoped(tenant, brand_id) as conn:
        q = conn.execute(text("SELECT CAST(embedding AS text) FROM semantic_queries WHERE tenant_id=:t AND space_id=:s AND"
                              " query_sha256=:h"), {"t": tenant, "s": s["space_id"], "h": h}).scalar()
    if q is None:
        from brain_nexus.connectors.provider_gateway import estimate_request

        gw = gateway or _gateway(db, settings)
        run = f"semantic-query:{h[:24]}"
        req = _request(s, p, [query], f"semq:{s['space_id']}:{h[:40]}", run)
        with db.scoped(tenant, brand_id) as conn:
            if (no := order_problem(conn, gw, p, s, estimate_request(gw, req), run)) is not None:
                return off("NOT_AUTHORIZED", no)
        try:
            vecs, synthetic, _ = _order(gw, p, s, [query], req.idempotency_key, run)
        except Exception as e:  # noqa: BLE001 - the search by words answers; the reason is shown
            return off("ORDER_FAILED", getattr(getattr(e, "kind", None), "value", type(e).__name__))
        q = vec_literal(vecs[0], s["dim"])
        with db.scoped(tenant, brand_id) as conn:
            conn.execute(text("INSERT INTO semantic_queries (tenant_id, space_id, query_sha256, dim, embedding, synthetic) VALUES"
                              " (:t, :s, :h, :d, CAST(:v AS vector), :y) ON CONFLICT DO NOTHING"),
                         {"t": tenant, "s": s["space_id"], "h": h, "d": s["dim"], "v": q, "y": synthetic})
    near: dict[tuple[str, str], tuple[float, str]] = {}
    for lv, scope in wanted:
        with db.scoped(*scope) as conn:
            for iid, dist, ish in conn.execute(text(
                    "SELECT item_id, min(embedding <=> CAST(:q AS vector)) AS d, min(item_sha256) FROM semantic_vectors WHERE"
                    " tenant_id=:t AND space_id=:s AND level=:l AND dim=:dim GROUP BY item_id ORDER BY d, item_id LIMIT :n"),
                    {"q": q, "t": scope[0], "s": s["space_id"], "l": lv, "dim": s["dim"], "n": NEAREST}):
                if 1.0 - float(dist) > COS_LOW:
                    near[(lv, str(iid))] = (1.0 - float(dist), ish)
    return Meaning(True, space_id=s["space_id"], synthetic=space.synthetic, near=near)


# ---- preparing the knowledge ------------------------------------------------------------------------------------------------
_SOURCES = {
    "shared": "SELECT i.item_id, i.title, i.content FROM shared_knowledge_items i WHERE i.tenant_id=:t AND i.status='active'"
              f" AND (i.expires_at IS NULL OR i.expires_at > now()) AND {ai_use.KNOWLEDGE} ORDER BY i.item_id",
    "client": "SELECT i.item_id, i.title, i.content FROM client_intelligence_items i WHERE i.tenant_id=:t AND i.status='active'"
              f" AND (i.expires_at IS NULL OR i.expires_at > now()) AND {ai_use.KNOWLEDGE} ORDER BY i.item_id",
    "brand_chunk": "SELECT c.chunk_id AS item_id, NULL AS title, c.content FROM memory_chunks c WHERE c.tenant_id=:t AND"
                   " c.brand_id=:b AND c.trust='trusted' AND (c.expires_at IS NULL OR c.expires_at > now()) AND NOT EXISTS"
                   " (SELECT 1 FROM memory_revocations v WHERE v.chunk_id = c.chunk_id) AND "
                   + revocation.chunk_not_tombstoned("c") + f" AND {ai_use.PROMOTED} ORDER BY c.chunk_id",
    "brand_item": "SELECT m.item_id, m.title, m.content FROM memory_items m WHERE m.tenant_id=:t AND m.brand_id=:b AND"
                  " m.kind='knowledge' AND m.trust='trusted' AND m.status='active' AND NOT EXISTS (SELECT 1 FROM memory_items n"
                  " WHERE n.supersedes = m.item_id AND n.kind = m.kind) AND (m.expires_at IS NULL OR m.expires_at > now()) AND "
                  + revocation.item_not_tombstoned("m")
                  + " ORDER BY m.item_id",
}


def _levels_of(p: Principal, levels: Sequence[str]) -> list[str]:
    if not levels or set(levels) - set(LEVELS):
        raise ClientError(422, "VALIDATION_FAILED", "levels must name shared, client or brand")
    if not p.human:
        raise ClientError(403, "FORBIDDEN", "a person starts this")
    if "shared" in levels:
        require_platform_admin(p)
        if set(levels) != {"shared"}:
            raise ClientError(422, "VALIDATION_FAILED", "shared knowledge is prepared on its own, by the platform")
        return ["shared"]
    return [x for lv in dict.fromkeys(levels) for x in (("brand_chunk", "brand_item") if lv == "brand" else (lv,))]


def _pending(conn: Connection, tenant: str, brand: str | None, levels: Sequence[str], space_id: str) -> dict[str, Any]:
    """Passages without a vector in this space, and how many have one. Nothing that looks like an instruction or a secret is
    ever sent."""
    from brain_nexus.sandbox.intelligence_collect import instruction_like_text

    todo, ready, left_out = [], 0, 0
    for lv in levels:
        stored = {(str(r[0]), r[1]): r[2] for r in conn.execute(text(
            "SELECT item_id, seq, item_sha256 FROM semantic_vectors WHERE tenant_id=:t AND space_id=:s AND level=:l"),
            {"t": tenant, "s": space_id, "l": lv})}
        for r in conn.execute(text(_SOURCES[lv]), {"t": tenant, "b": brand} if ":b" in _SOURCES[lv] else {"t": tenant}).mappings():
            whole = item_text(r["title"], r["content"])
            if instruction_like_text(whole) or secret_kinds(whole):
                left_out += 1
                continue
            for i, t in enumerate(ps := passages(r["title"], r["content"])):
                if stored.get((str(r["item_id"]), i)) == sha(whole):
                    ready += 1
                else:
                    todo.append({"level": lv, "item_id": str(r["item_id"]), "seq": i, "of": len(ps), "text": t,
                                 "item_sha": sha(whole), "sha": sha(t)})
    return {"todo": todo, "ready": ready, "left_out": left_out}


def _batches(texts: Sequence[str]) -> Iterator[list[str]]:
    cur: list[str] = []
    for t in texts:
        if cur and (len(cur) >= BATCH or sum(map(len, cur)) + len(t) > BATCH_CHARS):
            yield cur
            cur = []
        cur.append(t)
    if cur:
        yield cur


def _known(conn: Connection, tenant: str, space_id: str, hashes: Sequence[str]) -> dict[str, str]:
    """Vectors this client already has for the same text."""
    return {r[0]: r[1] for r in conn.execute(text(
        "SELECT DISTINCT ON (passage_sha256) passage_sha256, CAST(embedding AS text) FROM semantic_vectors WHERE tenant_id=:t AND"
        " space_id=:s AND passage_sha256 = ANY(CAST(:h AS text[])) ORDER BY passage_sha256"),
        {"t": tenant, "s": space_id, "h": list(hashes)})}


def _store(conn: Connection, p: Principal, s: dict[str, Any], rows: Sequence[dict[str, Any]], vec: dict[str, str]) -> int:
    n = 0
    for r in rows:
        if r["sha"] not in vec:
            continue
        brand = p.scope.brand_id if r["level"].startswith("brand") else None
        conn.execute(text(
            "INSERT INTO semantic_vectors (tenant_id, brand_id, level, item_id, seq, item_sha256, passage_sha256, space_id, dim,"
            " embedding, synthetic) VALUES (:t, :b, :l, CAST(:i AS uuid), :q, :ih, :ph, :s, :d, CAST(:v AS vector), :y) ON CONFLICT"
            " (tenant_id, space_id, level, item_id, seq) DO UPDATE SET item_sha256=EXCLUDED.item_sha256,"
            " passage_sha256=EXCLUDED.passage_sha256, embedding=EXCLUDED.embedding, created_at=now()"),
            {"t": p.scope.tenant_id, "b": brand, "l": r["level"], "i": r["item_id"], "q": r["seq"], "ih": r["item_sha"],
             "ph": r["sha"], "s": s["space_id"], "d": s["dim"], "v": vec[r["sha"]], "y": s["provider"] == "mock"})
        conn.execute(text("DELETE FROM semantic_vectors WHERE tenant_id=:t AND space_id=:s AND level=:l AND"
                          " item_id=CAST(:i AS uuid) AND seq >= :n"),
                     {"t": p.scope.tenant_id, "s": s["space_id"], "l": r["level"], "i": r["item_id"], "n": r["of"]})
        n += 1
    return n


def _narrow(p: Principal, brand_id: str | None) -> Principal:
    if p.scope.brand_id == brand_id:
        return p
    if p.scope.brand_id is not None:
        raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
    return replace(p, scope=Scope(tenant_id=p.scope.tenant_id, brand_id=brand_id, property_id=None))


def _last_job(conn: Connection, tenant: str, brand: str | None, space_id: str) -> dict[str, Any] | None:
    r = conn.execute(text(
        "SELECT job_id, levels, space_id, status, attempts, passages, done, reused, batches, estimated_microcredits,"
        " spent_microcredits, reason, started_by, started_at, updated_at, finished_at FROM semantic_index_jobs WHERE tenant_id=:t"
        " AND brand_id IS NOT DISTINCT FROM CAST(:b AS text) AND space_id=:s ORDER BY started_at DESC LIMIT 1"),
        {"t": tenant, "b": brand, "s": space_id}).mappings().first()
    return None if r is None else {**r, "job_id": str(r["job_id"]), "levels": list(r["levels"]), **{
        k: format_utc(r[k]) if r[k] else None for k in ("started_at", "updated_at", "finished_at")}}


def _estimate(gw: Any, p: Principal, s: dict[str, Any], texts: Sequence[str]) -> int | None:
    from brain_nexus.connectors.provider_gateway import estimate_request

    parts = [estimate_request(gw, _request(s, p, b, "estimate:only", "estimate")) for b in _batches(texts)]
    return None if any(x is None for x in parts) else sum(parts)


def _look_at(conn: Connection, gw: Any, p: Principal, s: dict[str, Any], levels: Sequence[str]) -> dict[str, Any]:
    t = p.scope.tenant_id
    have = _pending(conn, t, p.scope.brand_id, levels, s["space_id"])
    known = _known(conn, t, s["space_id"], [r["sha"] for r in have["todo"]])
    send = list(dict.fromkeys(r["text"] for r in have["todo"] if r["sha"] not in known))
    est = _estimate(gw, p, s, send) if send else 0
    # the limit of one order is checked with the largest one, the limits of a stage and a day with the whole
    return {**have, "known": known, "send": send, "estimate": est}


def _refusal(conn: Connection, gw: Any, p: Principal, s: dict[str, Any], at: dict[str, Any]) -> str | None:
    if not at["send"]:
        return None
    return order_problem(conn, gw, p, s, _estimate(gw, p, s, next(_batches(at["send"]))), "estimate")


def state(db: Any, settings: Any, p: Principal, brand_id: str | None, levels: Sequence[str], *, gateway: Any = None,
          environ: Any = None) -> dict[str, Any]:
    """What the page shows: which way the search works now, why, what preparing would send and cost. Sends nothing."""
    lv = _levels_of(p, levels)
    p = _narrow(p, brand_id)
    s = chosen_space(environ)
    base = {"mode": "words", "space_id": None, "model_id": None, "reason": WHY["NOT_CONFIGURED"], "code": "NOT_CONFIGURED",
            "passages_ready": 0, "passages_missing": 0, "items_left_out": 0, "estimated_microcredits": None, "may_start": False,
            "start_refusal": WHY["NOT_CONFIGURED"], "job": None, "test_vectors": False}
    if s is None:
        return base
    gw = gateway or _gateway(db, settings)
    with db.scoped(p.scope.tenant_id, brand_id) as conn:
        space, _ = _usable(conn, s)
        at = _look_at(conn, gw, p, s, lv)
        no = _refusal(conn, gw, p, s, at)
        job = _last_job(conn, p.scope.tenant_id, brand_id, s["space_id"])
    code = None if space is not None and at["ready"] else "NOT_REGISTERED" if space is None else "NOT_INDEXED"
    return {**base, "mode": MODE if code is None else "words", "space_id": s["space_id"], "model_id": s["model_id"], "code": code,
            "reason": WHY[code] if code else None, "passages_ready": at["ready"], "passages_missing": len(at["todo"]),
            "items_left_out": at["left_out"], "estimated_microcredits": at["estimate"],
            "may_start": bool(at["todo"]) and no is None,
            "start_refusal": no if no else None if at["todo"] else "everything is prepared", "job": job,
            "test_vectors": s["provider"] == "mock"}


def run_index(db: Any, settings: Any, p: Principal, brand_id: str | None, levels: Sequence[str], *, max_microcredits: int,
              max_batches: int = MAX_BATCHES, gateway: Any = None, environ: Any = None) -> dict[str, Any]:
    """Prepare what is missing, up to ``max_batches`` orders and ``max_microcredits``. Calling it again goes on where the last
    call ended: a stored vector is never bought again. A person starts every call."""
    from brain_nexus.connectors.provider_gateway import estimate_request

    lv = _levels_of(p, levels)
    s = chosen_space(environ)
    if s is None:
        raise ClientError(409, "NOT_CONFIGURED", WHY["NOT_CONFIGURED"])
    p = _narrow(p, brand_id)
    tenant, gw = p.scope.tenant_id, gateway or _gateway(db, settings)
    with db.scoped(tenant, brand_id) as conn:
        at = _look_at(conn, gw, p, s, lv)
        if (no := _refusal(conn, gw, p, s, at)) is not None:
            raise ClientError(409, "NOT_AUTHORIZED", f"{WHY['NOT_AUTHORIZED']}: {no}")
        if _usable(conn, s)[0] is None:
            if s["provider"] == "mock":
                raise ClientError(409, "NOT_REGISTERED", WHY["NOT_REGISTERED"])
            conn.execute(text("SELECT register_embedding_space(:p, :m, :d)"), {"p": s["provider"], "m": s["model_id"], "d": s["dim"]})
        prev = _last_job(conn, tenant, brand_id, s["space_id"])
        if prev is not None and prev["status"] != "FINISHED":
            job, attempt = prev["job_id"], prev["attempts"] + 1
            conn.execute(text("UPDATE semantic_index_jobs SET status='RUNNING', attempts=:a, reason=NULL, updated_at=now(),"
                              " passages=done+:n WHERE job_id=CAST(:j AS uuid)"), {"j": job, "a": attempt, "n": len(at["todo"])})
        else:
            job, attempt = str(uuid.uuid4()), 1
            conn.execute(text(
                "INSERT INTO semantic_index_jobs (job_id, tenant_id, brand_id, levels, space_id, status, passages,"
                " estimated_microcredits, started_by) VALUES (CAST(:j AS uuid), :t, :b, :l, :s, 'RUNNING', :n, :e, :a)"),
                {"j": job, "t": tenant, "b": brand_id, "l": lv, "s": s["space_id"], "n": len(at["todo"]), "e": at["estimate"],
                 "a": p.actor_id})
        kept = _store(conn, p, s, at["todo"], at["known"])
        conn.execute(text("UPDATE semantic_index_jobs SET done=done+:n, reused=reused+:n WHERE job_id=CAST(:j AS uuid)"),
                     {"j": job, "n": kept})
    status, reason, spent, sent, run = "FINISHED", None, 0, 0, f"semantic-index:{job}"
    for texts in _batches(at["send"]):
        # the attempt is part of the key: an answer that was lost before it was stored is ordered anew, a stored one never
        key = f"semi:{job}:{attempt}:{sha(chr(31).join(texts))[:32]}"
        cost = estimate_request(gw, _request(s, p, texts, key, run))
        if sent >= max_batches:
            status, reason = "PAUSED", "the number of orders for one start is reached; start again to go on"
            break
        if cost is None or spent + cost > max_microcredits:
            status, reason = "PAUSED", "the next order could pass the amount allowed for this start"
            break
        try:
            vecs, _, paid = _order(gw, p, s, texts, key, run)
        except Exception as e:  # noqa: BLE001 - what is stored stays; the reason is recorded and shown
            status, reason = "PAUSED", f"stopped: {getattr(getattr(e, 'kind', None), 'value', type(e).__name__)}: {str(e)[:300]}"
            break
        sent, spent = sent + 1, spent + paid
        vec = {sha(t): vec_literal(v, s["dim"]) for t, v in zip(texts, vecs, strict=True)}
        with db.scoped(tenant, brand_id) as conn:  # stored batch by batch: a crash loses one answer at most
            n = _store(conn, p, s, at["todo"], vec)
            conn.execute(text("UPDATE semantic_index_jobs SET done=done+:n, batches=batches+1, spent_microcredits="
                              "spent_microcredits+:c, updated_at=now() WHERE job_id=CAST(:j AS uuid)"), {"j": job, "n": n, "c": paid})
    with db.scoped(tenant, brand_id) as conn:
        conn.execute(text("UPDATE semantic_index_jobs SET status=CAST(:s AS text), reason=:r, updated_at=now(), finished_at=CASE"
                          " WHEN CAST(:s AS text) = 'FINISHED' THEN now() END WHERE job_id=CAST(:j AS uuid)"),
                     {"j": job, "s": status, "r": reason})
        return _last_job(conn, tenant, brand_id, s["space_id"]) or {}


__all__ = ["LEVELS", "MODE", "Meaning", "blend", "item_text", "look", "off", "passages", "run_index", "sha", "state"]

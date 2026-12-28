"""A real piece that stopped because a provider did not answer: which parts, what is kept, and a person's choice (Mission 45,
T23; beyond RC4, sandbox, pre-T00).

The run has ended and orders nothing more. A person of the client chooses once, and can choose again:

* ``wait``: the same piece is asked for again later, with the same engines;
* ``other_engine``: the same piece with another engine that is approved for this client. Before that choice is recorded the
  other engine is checked: opened by the Super Admin, a recorded right to the voice, the plan of the account, a confirmed
  price and the client's own money for that provider. The result of every check is kept with the decision. An engine that
  fails one of them is not offered as a way around it.

The choice orders and spends nothing. The new try is an ordinary paid start with its highest cost shown and confirmed
(``media.client_spending``); what is already paid for is used again there (``generation.prepare``, ``production_script.unused``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain.run_recovery import may_decide
from brain_nexus.core.authz import Principal, why_not_property
from brain_nexus.core.clients import ClientError, target_tenant
from brain_nexus.core.contracts import Scope

# words of the gateway for "the provider did not answer or refused for the moment". A refused key, an empty account, a refused
# text and an unclear charge are something else: waiting does not help there.
DOWN = re.compile(r"\b(CIRCUIT_OPEN|RETRIES_EXHAUSTED|DEADLINE_EXCEEDED|CONCURRENCY_LIMIT|connect_timeout|server_error|rate_limited)\b")
PART = {"artwork": "picture", "narration": "voice", "presenter": "presenter clip", "b_roll": "background scene",
        "motion": "motion graphic", "script": "script"}
# setting of the studio that names another engine for a part; a part that is missing here has no second engine
SETTING = {"script": "script", "narration": "narration", "artwork": "pictures", "b_roll": "broll"}
CHECK = {"VOICE_CONSENT_MISSING": "right", "CLIENT_PRICES_NOT_CONFIRMED": "price", "CLIENT_PRICES_CHANGED": "price"}
CHECKS = {"engine": "the Super Admin has opened this engine for the client", "right": "a recorded right covers the voice for this brand, or the part needs none",
          "account": "the provider's account allows commercial use", "price": "the price is confirmed",
          "money": "the client's own money for this provider is approved"}
# our own rules ask no provider: what they need is approved knowledge
OWN_CHECKS = {"engine": CHECKS["engine"], "words": "whole approved sentences of the brand fill this format",
              "price": "it costs nothing and uses no provider's account"}
ACCOUNT = re.compile(r"^(ACCOUNT_|PLAN_|PAID_PLAN_|WALLET_|BALANCE_)")
MONEY = re.compile(r"^(CLIENT_|OWNER_|LIMIT_)")


def _stage(row: Mapping[str, Any], n: int) -> dict[str, Any]:
    return next((s for s in (row.get("result") or {}).get("stages") or [] if s.get("index") == n), {})


def read(row: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the run itself recorded; ``None`` when it did not stop for a provider that was away. Pure."""
    if row["status"] not in ("HELD", "FAILED") or (row.get("objective") or {}).get("ai_mode") != "real":
        return None
    script, media = _stage(row, 6), _stage(row, 14).get("evidence") or {}
    items = (media.get("real_media") or {}).get("items") or []
    held = [{"part": PART.get(i["role"], i["role"]), "role": i["role"], "unit_id": i.get("unit_id"), "provider_id": i.get("provider_id"),
             "code": m.group(1).upper() if (m := DOWN.search(str(i.get("reason") or ""))) else None}
            for i in items if i.get("required") and i.get("status") != "READY"]
    ev = script.get("evidence") or {}
    if not items and script.get("status") in ("HELD", "BLOCKED") and (m := DOWN.search(json.dumps(ev.get("model_task") or {}, default=str))):
        held = [{"part": "script", "role": "script", "unit_id": None, "provider_id": ev.get("provider_id"), "code": m.group(1).upper()}]
    first = next((h for h in held if h["code"]), None)
    if first is None or first["provider_id"] is None:
        return None
    kept: dict[str, int] = {"script": 1} if ((row.get("result") or {}).get("state") or {}).get("script") else {}
    for i in items:
        if i.get("status") == "READY":
            k = PART.get(i["role"], i["role"])
            kept[k] = kept.get(k, 0) + 1
    return {"provider_id": first["provider_id"], "role": first["role"], "code": first["code"],
            "words_only": bool(row["objective"].get("text_only")),
            "held": [{k: h[k] for k in ("part", "unit_id", "provider_id")} | {"because": "unavailable" if h["code"] else "not_ordered"}
                     for h in held],
            "kept": [{"part": k, "count": n} for k, n in kept.items()]}


def piece(row: Mapping[str, Any], engine: str | None = None, role: str | None = None, people: str | None = None) -> dict[str, Any]:
    """The same piece as the body of a new paid start (``PaidPiece``), with another engine for one part. ``people``: the choice of
    presenter and voice the run was made with (``people_of``), so that the voices and clips it paid for are the ones of this piece."""
    o = row["objective"]
    out = {k: o[k] for k in ("brand_id", "property_id", "pipeline", "topic", "language", "studio", "design", "text_only") if o.get(k)}
    if people is not None:
        out["studio"] = {**(out.get("studio") or {}), "selection_id": people}
    if engine is not None:
        s = {k: v for k, v in (out.get("studio") or {}).items() if k != "selection_id" or role != "narration"}  # it names the old voice
        out["studio"] = {**s, "preferences": {**(s.get("preferences") or {}), SETTING[str(role)]: engine}}
    return out


def people_of(conn: Connection, row: Mapping[str, Any]) -> str | None:
    """The choice of presenter and voice of an unfinished real run that has paid for one of its voices or clips, also when it was made
    automatically or changed by a person after the start. Made anew it could come out differently, and they would be ordered again."""
    from brain_nexus.media.studio_choice import selection_of

    items = ((_stage(row, 14).get("evidence") or {}).get("real_media") or {}).get("items") or []
    if row["status"] not in ("HELD", "FAILED") or (row.get("objective") or {}).get("ai_mode") != "real" or not any(
            i.get("role") in ("narration", "presenter") and i.get("status") == "READY" for i in items):
        return None
    s = selection_of(conn, str(row["tenant_id"]), str(row["brand_id"]), str(row["execution_id"]))
    return str(s["selection_id"]) if s and s["status"] in ("CHOSEN", "OVERRIDDEN") and not s["simulated"] else None


def _others(found: Mapping[str, Any]) -> list[Any]:
    """The other engines that can make this part at all, of a provider that is not the one that is away. A piece of words only
    has no settings of its own and nothing to pay without the model, so it waits."""
    from brain_nexus.media.provider_routing import ENGINES

    away = (found["provider_id"],) if found["role"] == "script" else ("local", found["provider_id"])
    return [] if found.get("words_only") else [
        e for e in ENGINES if e.role == found["role"] and e.role in SETTING and e.provider_id not in away]


def _last(conn: Connection, run_id: str) -> dict[str, Any] | None:
    r = conn.execute(text("SELECT payload, created_at FROM brain_execution_events WHERE execution_id = CAST(:e AS uuid) AND kind='policy'"
                          " AND payload ? 'provider_choice' ORDER BY seq DESC LIMIT 1"), {"e": run_id}).first()
    return None if r is None else {"choice": r[0]["provider_choice"], "engine": r[0].get("engine"), "by": r[0]["by"],
                                   "at": r[1], "checks": r[0].get("checks") or []}


def other_choices(conn: Connection, row: Mapping[str, Any]) -> dict[str, Any]:
    """What the next try of a piece takes along: the presenter and voice it has paid for, and the other engine a person decided for."""
    found = read(row)
    last = _last(conn, str(row["execution_id"])) if found else None
    other = last["engine"] if last and last["choice"] == "other_engine" else None
    people = people_of(conn, row)
    if other is None and people is None:
        return {}
    return {"studio": piece(row, other, found["role"] if found else None, people)["studio"]}


def view(conn: Connection, p: Principal, row: Mapping[str, Any]) -> dict[str, Any] | None:
    """For the page of the run: ``conn`` is scoped to the client."""
    found = read(row)
    if found is None:
        return None
    from brain_nexus.connectors.client_spend import NAMES

    # the program that orders keeps its own count of failures; what this page can know is whether the provider answered since
    again = conn.execute(text("SELECT max(updated_at) FROM provider_requests WHERE tenant_id=:t AND provider_id=:p AND"
                              " state='SUCCEEDED' AND NOT synthetic AND created_at > :at"),
                         {"t": row["tenant_id"], "p": found["provider_id"], "at": row["updated_at"]}).scalar()
    last = _last(conn, str(row["execution_id"]))
    chosen = last["engine"] if last and last["choice"] == "other_engine" else None
    return {**{k: v for k, v in found.items() if k not in ("role", "words_only")}, "provider": NAMES.get(found["provider_id"], found["provider_id"]),
            "since": row["updated_at"], "answered_since": again, "may_decide": may_decide(p) and why_not_property(p, row["property_id"]) is None, "decision": last,
            "others": [{"engine": e.key, "label": e.label, "provider_id": e.provider_id} for e in _others(found)],
            "piece": piece(row, chosen, found["role"], people_of(conn, row)) if last else None}


class ProviderHold:
    def __init__(self, svc: Any, spending: Any = None):
        from brain_nexus.media.client_spending import ClientSpending

        self.svc, self.spending = svc, spending or ClientSpending(svc)

    def _row(self, p: Principal, tenant_id: str | None, run_id: str) -> dict[str, Any]:
        t = target_tenant(p, tenant_id)
        row = self.svc.brain.store.get(t, p.scope.brand_id, run_id)
        if row is None or (row.get("objective") or {}).get("kind") != "production_run_b9c":
            raise ClientError(404, "EXECUTION_NOT_FOUND", "execution not found")
        if not may_decide(p):
            raise ClientError(403, "FORBIDDEN", "the client's team or a platform administrator decides what happens with this piece")
        if (why := why_not_property(p, row["property_id"])) is not None:  # Mission 46
            raise ClientError(403, "SCOPE_DENIED", why)
        return row

    def checks(self, p: Principal, row: Mapping[str, Any], engine: str, provider: str, role: str) -> list[dict[str, Any]]:
        """Is this engine approved for this client and piece? Reads only; ``ok`` False names what is missing."""
        from brain_nexus.agents.central_brain.production_b9c import ProductionRunCreate
        from brain_nexus.media import provider_pipeline as pp

        with self.svc.db.scoped(row["tenant_id"], row["brand_id"]) as conn:
            people = people_of(conn, row)
        body = ProductionRunCreate.model_validate({**piece(row, engine, role, people), "ai_mode": "real", "ai_scope": "script"})
        s = body.studio
        sel, why = pp.resolve_safe(body.brand_id, None, tenant_id=row["tenant_id"], db=self.svc.db, language=body.language or "en",
                                   content_type=body.pipeline, account_id=s.account_id if s else None, steps=s.preferences if s else None)
        bad: dict[str, list[str]] = {}
        if why or getattr(sel, SETTING[role]) != engine:
            bad["engine"] = [why or "the Super Admin has not opened this engine for the client"]
        else:
            for m in self.spending.for_piece(p, row["tenant_id"], body)["missing"]:
                kind = CHECK.get(m["code"]) or ("account" if ACCOUNT.match(m["code"]) else "money" if MONEY.match(m["code"]) else None)
                # what has nothing to do with this engine (the starter's role, a worker that is off) is said by the offer itself
                if kind and m["provider_id"] in (None, provider) and not (kind == "money" and m["provider_id"] is None):
                    bad.setdefault(kind, []).append(m["detail"])
            if engine == "own_script" and (no := self._own_words(p, row, body)):
                bad["words"] = [no]
        what = OWN_CHECKS if provider == "local" else CHECKS
        order = list(what)
        if "engine" in bad and len(bad) == 1:  # nothing else was looked at
            order = ["engine"]
        return [{"check": k, "ok": k not in bad, "detail": "; ".join(bad[k])[:400] if k in bad else what[k]} for k in order]

    def _own_words(self, p: Principal, row: Mapping[str, Any], body: Any) -> str | None:
        """Would our own rules find enough approved sentences for this piece? The reason when they would not."""
        from brain_nexus.agents.central_brain import production_b9c as pb
        from brain_nexus.agents.central_brain.intelligence import own_script

        who = replace(p, scope=Scope(tenant_id=row["tenant_id"], brand_id=row["brand_id"], property_id=None))
        rows = pb._knowledge(self.svc, who, row["brand_id"], body.topic, body.language or "en")
        try:
            own_script.write({"topic": body.topic[:200], "format": self.spending._format(body), "language": body.language or "en",
                              "knowledge": [{k: r[k] for k in ("item_id", "text")} for r in rows]})
        except ValueError as e:
            return str(e) if isinstance(e, own_script.NotEnough) else "nothing approved is known about this topic"
        return None

    def decide(self, p: Principal, tenant_id: str | None, run_id: str, choice: str, engine: str | None) -> dict[str, Any]:
        row = self._row(p, tenant_id, run_id)
        found = read(row)
        if found is None:
            raise ClientError(409, "INVALID_STATE", "this run did not stop because a provider was unavailable")
        done: list[dict[str, Any]] = []
        if choice == "other_engine":
            e = next((e for e in _others(found) if e.key == engine), None)
            if e is None:
                raise ClientError(422, "ENGINE_CANNOT_MAKE_IT", "no such other engine makes this part")
            done = self.checks(p, row, e.key, e.provider_id, found["role"])
        elif engine is not None:
            raise ClientError(422, "VALIDATION_FAILED", "waiting names no other engine")
        ok = all(c["ok"] for c in done)
        self.svc.brain.store.record(
            row["tenant_id"], row["brand_id"], str(row["execution_id"]), "policy",
            {("provider_choice" if ok else "provider_choice_refused"): choice, "engine": engine, "provider_id": found["provider_id"],
             "by": p.actor_id, "checks": done}, audit_type=f"brain.execution.provider_{'choice' if ok else 'choice_refused'}")
        if not ok:
            raise ClientError(409, "ENGINE_NOT_APPROVED", "; ".join(c["detail"] for c in done if not c["ok"])[:600], {"checks": done})
        with self.svc.db.scoped(row["tenant_id"], row["brand_id"]) as conn:
            return view(conn, p, row)  # type: ignore[return-value]


__all__ = ["CHECKS", "ProviderHold", "other_choices", "people_of", "piece", "read", "view"]

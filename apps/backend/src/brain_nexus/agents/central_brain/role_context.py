"""The knowledge an agent role gets for one task, and the record of it (Mission 45, addendum parts 21 and 22; PROPOSED).

``gather`` reads what the written list of the role (``role_needs``) asks for: knowledge of the industry, the client and the
brand through the one authorized retrieval, the brand's tone, market signals, approved learning, measured results and rules.
``for_stage`` puts it into the input of a production task, ``for_step`` into the context of a plan step, so the model and the
written rules answer from the same facts. Only entries a person approved can carry a statement; market signals stay untrusted
data that no statement may cite. Nothing is kept between two tasks: a withdrawn entry is gone from the next one.

``keep`` stores one Context Passport per task (``run_contexts``, append-only): sources with their version and freshness, the
instruction and prompt version, tone, learning, rules, time, and under which authorization it was read. Texts are kept as
hashes, never as text: the page looks an entry up again under the reader's own rights.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import role_examples, role_needs, wording
from brain_nexus.agents.central_brain.prompt_release import TARGET_OF, TITLES
from brain_nexus.agents.central_brain.intent import STOPWORDS
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.memory.embeddings import normalize

FLOOR = 0.10  # the same relevance floor as ``category_knowledge.MIN_RELEVANCE_TO_GROUND``
MOST = 6  # entries added to one task; its own knowledge comes first
SLOT = 20  # what a model task takes at most
ASKS = ("theme", "focus", "topic", "question", "objective", "brief", "need", "goal", "candidate", "text")


def sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8")).hexdigest()


def agent(role_id: str, tenant: str, brand: str) -> Principal:
    return Principal(actor_id=f"agent:{role_id}", roles=frozenset({"agent"}), scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))


def find(db: Any, settings: Any, tenant: str, brand: str, role_id: str, question: str, levels: tuple[str, ...]) -> dict[str, Any]:
    from brain_nexus.memory.find import find_knowledge

    return find_knowledge(db, settings, agent(role_id, tenant, brand), tenant, brand, question, agent_role=role_id, levels=levels, k=8, approved_only=True)


def _entry(it: dict[str, Any]) -> dict[str, Any]:
    p = it.get("provenance") or {}
    return {"ref": it["item_ref"], "item_id": it["item_id"], "entry_id": it.get("entry_id"), "version": it.get("version"), "level": it["level"],
            "title": it.get("title"), "text": str(it["content"])[:600], "approved": it.get("usage") == "claim_support",
            "relevance": it.get("relevance"), "score": it.get("score"), "distance": it.get("distance"), "freshness": p.get("freshness"),
            "age_days": it.get("age_days"), "trust": it.get("trust"), "why": it.get("why"), "expires_at": p.get("expires_at"), "source_label": p.get("source_label"),
            "source_kind": p.get("source_kind"), "permission_basis": p.get("permission_basis"), "node_id": p.get("node_id"),
            "node_path": p.get("node_path"), "access": p.get("access_basis"), "synthetic": bool(it.get("synthetic", True))}


def _market(db: Any, tenant: str, brand: str, question: str) -> list[dict[str, Any]]:
    """Observed signals and research about the subject: untrusted, never proof of a statement."""
    from brain_nexus.agents.central_brain import intelligence_hub as hub

    out = []
    for i in hub.research_context_for_brand(db, tenant, brand, lookback_days=28):
        if i.key == "active_trends":
            out += [{"ref": f"signal:{t['signal_id']}", "text": f"{t['title']}. {t['description']}"[:400], "kind": "market signal",
                     "synthetic": t["synthetic"]} for t in i.value]
        if i.key == "competitors":
            out += [{"ref": f"competitor:{c['competitor_id']}", "text": f"Competitor {c['name']}: {c['description']}"[:400], "kind": "competitor",
                     "synthetic": False} for c in i.value if c["description"]]
    words = [w for w in question.split() if len(w) > 3][:5]
    for i in hub.evidence_for_topic(db, tenant, brand, words, limit=6) if words else ():
        out += [{"ref": f"research:{e['item_id']}", "text": e["title"][:400], "kind": "research", "synthetic": e["synthetic"]} for e in i.value if e["title"]]
    return out[:10]


def _voice(conn: Any, tenant: str, brand: str, language: str | None = None, property_id: str | None = None, run_id: str | None = None
           ) -> dict[str, Any] | None:
    from brain_nexus.agents.central_brain import brand_voice
    from brain_nexus.core import language_guides

    own, client = brand_voice.settings_of(conn, tenant, brand)
    said = {k: own.get(k) or (client.get(k) if k == "brand_voice" else None) for k in ("tone", "brand_voice", "audience")}
    said = {k: v for k, v in said.items() if v}
    guide, _ = language_guides.for_piece(conn, tenant, brand, language, property_id=property_id, run_id=run_id)
    named = {"guide": {"name": language_guides.name(guide), "version": language_guides.version(guide)}} if guide else {}
    return {"version": sha(said)[:16] if said else None, "parts": sorted(said), **named} if said or guide else None


def _rules(conn: Any, tenant: str, brand: str) -> dict[str, Any] | None:
    r = conn.execute(text("SELECT version, policy_sha256 FROM policy_versions WHERE tenant_id = :t AND brand_id = :b ORDER BY version DESC LIMIT 1"),
                     {"t": tenant, "b": brand}).mappings().first()
    return {"version": r["version"], "sha256": r["policy_sha256"]} if r else None


def _examples(db: Any, role_id: str) -> dict[str, Any] | None:
    """The good and the bad example of the role in their present wording; ``withheld``: a person said that one of them is not right."""
    from brain_nexus.core.role_judgements import withheld

    if role_id not in role_examples.EXAMPLES:
        return None
    return {"sha256": role_examples.digest(role_id), "use": "withheld" if role_id in withheld(db) else "rules"}


def _shown(ctx: dict[str, Any], record: Any) -> dict[str, Any] | None:
    """``given``: a model read them in this task. ``rules``: the step works by written rules, no model was asked."""
    now = ctx.get("examples")
    return {"sha256": record["sha256"], "use": "given"} if isinstance(record, dict) and record.get("sent") else now


def gather(db: Any, settings: Any, tenant: str, brand: str, role_id: str, question: str, *, language: str | None = None,
           run_id: str | None = None, property_id: str | None = None, skip: tuple[str, ...] = ()) -> dict[str, Any]:
    """Everything on the role's list that is stored for this brand; ``missing`` names what is on the list and not there."""
    from brain_nexus.agents.central_brain import intelligence_hub as hub
    from brain_nexus.memory import active_learning, brand_planning

    need, question = role_needs.of(role_id), " ".join(str(question or "").split())[:1000]
    out: dict[str, Any] = {"role_id": role_id, "fetched_at": datetime.now(timezone.utc).isoformat(), "question_sha256": sha(question),
                           "needs": list(need.sources), "entries": [], "market": [], "learning": [], "guidance": [], "results": [], "plans": [], "voice": None,
                           "rules": None, "access": {"read_as": f"agent:{role_id}", "tenant_id": tenant, "brand_id": brand, "grants": [], "niches": []}}
    levels = tuple(role_needs.KNOWLEDGE[s] for s in need.sources if s in role_needs.KNOWLEDGE and s not in skip)
    if levels and question:
        hit = find(db, settings, tenant, brand, role_id, question, levels)
        out["hits"] = [i for i in hit["items"] if (i.get("relevance") or 0.0) >= FLOOR and wording.matches(str(i["content"]), language)]
        out["entries"] = [_entry(i) for i in out["hits"]]
        out["access"].update(grants=[g["grant_id"] for g in hit["grants"]], niches=[n["path_label"] for n in hit["niches"]])
        out.update(search=hit["search"]["mode"], left_out=hit.get("left_out") or {}, screened=len(hit["quarantined"]), ranking=hit["weights_source"])
    if "market" in need.sources:
        out["market"], out["market_waiting"] = _market(db, tenant, brand, question), hub.waiting_sources(db, tenant, brand)
    if "learning" in need.sources and (got := active_learning.active(db, tenant, brand, language)):
        out["learning"] = [{"ref": r["ref"], "version": r.get("version"), "synthetic": r["synthetic"]} for r in got["records"]]
        out["guidance"] = [g["text"] for g in got["guidance"]]
    if "results" in need.sources:
        out["results"] = [{"run_id": x["run_id"], "report_id": x["report_id"], "topic": x["topic"], "metrics": x["metrics"]}
                          for x in active_learning.measured(db, tenant, brand, exclude_run=run_id)["pieces"][:MOST]]
    if "plans" in need.sources and question:
        out["plans"] = brand_planning.for_topic(brand_planning.approved(db, tenant, brand, language), question)
    with db.scoped(tenant, brand) as conn:
        out["voice"] = _voice(conn, tenant, brand, language, property_id, run_id) if "voice" in need.sources else None
        out["rules"] = _rules(conn, tenant, brand) if "rules" in need.sources else None
    out["examples"] = _examples(db, role_id)
    have = {**{s: any(e["level"] == lv for e in out["entries"]) for s, lv in role_needs.KNOWLEDGE.items()},
            **{k: bool(out[k]) for k in ("voice", "market", "learning", "results", "rules", "plans")}}
    out["missing"] = [s for s in need.sources if not have[s] and s not in skip]
    return out


def approved_for(context: dict[str, Any], have: list[dict[str, Any]], most: int = MOST) -> list[dict[str, Any]]:
    """Approved entries of the context that a task does not have yet (by id or by the same words)."""
    ids, said = {str(k.get("item_id")) for k in have}, {normalize(str(k.get("text") or k.get("content") or "")) for k in have}
    out = []
    for e in context["entries"]:
        if e["approved"] and e["ref"] not in ids and e["item_id"] not in ids and normalize(e["text"]) not in said:
            said.add(normalize(e["text"]))
            out.append(e)
    return out[:max(0, min(most, SLOT - len(have)))]


def question_of(inp: dict[str, Any]) -> str:
    return next((str(inp[k])[:1000] for k in ASKS if inp.get(k)), "")


def for_stage(db: Any, settings: Any, tenant: str, brand: str, role_id: str, inp: dict[str, Any], *, language: str | None = None,
              run_id: str | None = None, most: int = MOST) -> tuple[dict[str, Any], dict[str, Any]]:
    """A production task's input with what its role needs, and the context. The task's own knowledge stays in front."""
    ctx = gather(db, settings, tenant, brand, role_id, question_of(inp), language=language, run_id=run_id)
    if "knowledge" in inp:
        have = [dict(k) for k in inp["knowledge"] or []]
        inp = {**inp, "knowledge": [*have, *({"item_id": e["ref"], "text": e["text"]} for e in approved_for(ctx, have, most))]}
        known = {e["ref"] for e in ctx["entries"]}
        ctx["given"] = [str(k["item_id"]) for k in inp["knowledge"] if str(k["item_id"]) in known]
        ctx["own"] = [str(k["item_id"]) for k in inp["knowledge"] if str(k["item_id"]) not in known]
    if ctx["market"] and "signals" in inp:  # what was observed replaces the practice signal
        inp = {**inp, "signals": [{"item_id": m["ref"], "text": m["text"]} for m in ctx["market"]]}
        ctx["market_given"] = True
    if ctx["plans"] and "signals" in inp:  # what people planned and approved, beside what was observed
        inp = {**inp, "signals": [*(inp["signals"] or []), *({"item_id": x["ref"], "text": f"Approved plan of the brand: {x['says']}."} for x in ctx["plans"][:5])][:SLOT]}
        ctx["plans_given"] = True
    return inp, ctx


# ---- the steps of a plan (``category_knowledge.install``) ------------------------------------------------------------------------
def for_step(db: Any, settings: Any, ctx: Any, role_id: str, topic: str | None, keywords: Any) -> tuple[Any, dict[str, Any]]:
    """The context of one plan step with what its own role may read now. The brand's memory is already in it, in its own place
    (``memory_evidence``); the entries of the industry and the client are read again here: one that was withdrawn, or that is
    fed for other agents, is gone, whatever the plan saw."""
    from brain_nexus.agents.central_brain.contracts import ContextItem, ContextStatus, Trust

    asked = " ".join(x for x in (topic or "", " ".join(keywords or ())) if x)
    lang = next((i.value.get("language") for i in ctx.items if isinstance(i.value, dict) and i.key == "objective"), None)
    got = gather(db, settings, ctx.scope.tenant_id, ctx.scope.brand_id, role_id, asked, language=lang,
                 property_id=ctx.scope.property_id, skip=("brand",))
    old = ctx.get("category_knowledge")
    if not (old or got.get("hits")):
        return ctx, got
    items = [{**{k: h.get(k) for k in ("item_ref", "level", "title", "content", "score", "distance", "usage", "found_by", "provenance", "synthetic", "entry_id",
                                       "version")}, "item_id": h["item_ref"]} for h in got.get("hits") or []][:MOST]
    value = {**((old.value if old else None) or {"composer_version": "", "niches": [], "grant_count": 0}), "items": items, "query_sha256": got["question_sha256"]}
    new = ContextItem(key="category_knowledge", status=ContextStatus.AVAILABLE, value=value, source="db:shared_knowledge_items+client_intelligence_items",
                      trust=Trust.UNTRUSTED, ref_ids=tuple(i["item_ref"] for i in items))
    return ctx.model_copy(update={"items": tuple(new if i.key == "category_knowledge" else i for i in ctx.items) if old else (*ctx.items, new)}), got


def _said(obj: Any, key: str) -> Any:
    """The first value of ``key`` anywhere in a step's output."""
    if isinstance(obj, dict):
        if obj.get(key):
            return obj[key]
        obj = list(obj.values())
    if isinstance(obj, list):
        return next((v for x in obj if (v := _said(x, key)) is not None), None)
    return None


def keep_step(db: Any, tenant: str, brand: str, run_id: str, step: Any, workflow: str, ctx: dict[str, Any], given: list[str], own: list[str],
              output: Any) -> None:
    release = _said(output, "prompt_version")
    body = passport({**ctx, "given": given, "own": own}, task=PURPOSE_TEXT.get(step.capability_id or "", "One step of the piece"), output=output,
                    workflow=workflow, prompt={"release": (release or {}).get("version_id") if isinstance(release, dict) else release,
                                               "prompt_sha256": _said(output, "prompt_sha256")}, examples=_said(output, "role_examples"))
    keep(db, tenant, brand, run_id, step.step_id, body, step.capability_id)


PURPOSE_TEXT = {"C018": "Editorial brief", "C096": "Text of the piece", "C021": "Script", "C057": "Script of the short", "C058": "Script of the short",
                "C036": "Form for the platform", "C034": "Check of rules and statements", "C022": "Storyboard", "C023": "Creative direction",
                "C026": "Slides", "C027": "Captions and metadata", "C039": "Quality check"}


# ---- the production stages (``production_b9c_ai.StageAI``) ---------------------------------------------------------------------
def of_stage(ai: Any, stage: str, task_kind: str, inp: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The input of one stage with the context of its role. A runner without a database (a unit test) changes nothing."""
    db, settings = getattr(ai.gateway, "db", None), getattr(ai.gateway, "settings", None)
    if db is None or settings is None or not ai.scope.brand_id or task_kind not in TARGET_OF:
        return inp, None
    # the facts of a script are chosen before it (``facts_for``): what is checked later is exactly what it was given
    return for_stage(db, settings, ai.scope.tenant_id, ai.scope.brand_id, TARGET_OF[task_kind][0], inp, language=getattr(ai, "language", None),
                     run_id=str(ai.run_id), most=0 if stage == "script" else MOST)


def keep_stage(ai: Any, stage: str, task_kind: str, ctx: dict[str, Any] | None, res: Any) -> None:
    if ctx is None:
        return
    from brain_nexus.agents.central_brain.category_knowledge import record

    p, cap, step = res.provenance, TARGET_OF[task_kind][1], f"stage-{stage}"
    body = passport(ctx, task=TITLES.get(task_kind, stage), output=res.output.model_dump(mode="json"), workflow="production",
                    prompt={"template": f"{p.template_id}@{p.template_version}", "template_sha256": p.template_sha256, "prompt_sha256": p.prompt_sha256,
                            "release": (res.record.prompt_version or {}).get("version_id"), "answered_by": p.answer_source}, examples=res.record.role_examples)
    if keep(ai.gateway.db, ai.scope.tenant_id, ai.scope.brand_id, str(ai.run_id), step, body, cap):
        record(ai.gateway.db, ai.scope.tenant_id, ai.scope.brand_id, str(ai.run_id), [
            *references(ctx, body, step=step, capability_id=cap, purpose="role_context"),
            *_own_references(ai.gateway.db, ai.scope.tenant_id, ai.scope.brand_id, body, res.output.model_dump(mode="json"), step, cap)])


def _own_references(db: Any, tenant: str, brand: str, body: dict[str, Any], output: Any, step: str, capability_id: str | None) -> list[dict[str, Any]]:
    """The brand's own notes a stage was given, recorded like those of a plan step (``category_knowledge.candidates``): without
    them the page names fewer sources than the passport."""
    if not body["own"]:
        return []
    blob = json.dumps(output, default=str, ensure_ascii=False)
    with db.scoped(tenant, brand) as conn:
        rows = conn.execute(text("SELECT item_id::text AS ref, title, source_ref FROM memory_items WHERE tenant_id = :t AND brand_id = :b"
                                 " AND item_id::text = ANY(:i) ORDER BY 1"), {"t": tenant, "b": brand, "i": body["own"]}).mappings().all()
    return [{"item_ref": r["ref"], "item_id": r["ref"], "level": "brand", "title": r["title"], "source_label": r["source_ref"], "source_kind": "memory_items",
             "permission_basis": "brand_owned", "claim_support": True, "synthetic": True, "step_id": step, "role_id": body["role_id"],
             "capability_id": capability_id, "purpose": "role_context", "usage": "cited" if f'"{r["ref"]}"' in blob else "provided"} for r in rows]


def facts_for(run: Any, role_id: str = "A15", most: int = 4) -> list[dict[str, str]]:
    """Approved entries of the industry and the client about the topic of a run, beside the brand's own (``_knowledge``)."""
    if not str(run.req.get("topic") or "").strip() or (run.req.get("topic_source") == "knowledge" and not run.st.get("selected_topic")):
        return []
    svc = run.co.svc
    ctx = gather(svc.db, svc.settings, run.p.scope.tenant_id, run.runner.brand_id, role_id, str(run.req["topic"]), language=run.req.get("language"))
    return [{"item_id": e["ref"], "text": e["text"], "source_ref": f"{e['level']} knowledge: {e['source_label'] or 'no source named'}"[:500], "store": "other"}
            for e in approved_for(ctx, run.st.get("knowledge") or [], most) if e["level"] != "brand"]


def nearest_first(points: list[dict[str, Any]], topic: str | None) -> list[dict[str, Any]]:
    """An entry the client fed itself leads when it meets more words of the subject than every note of the brand does; all others keep
    their order. A step reads only the first few points: a document about exactly this subject must not stand behind general notes."""
    words = {w for w in re.findall(r"\w+", (topic or "").lower()) if len(w) >= 4} - STOPWORDS
    own = [str(k.get("source_ref") or "") for k in points]
    fed, industry = [s.startswith("client knowledge:") for s in own], [s.startswith("shared knowledge:") for s in own]
    met = [len(words & set(re.findall(r"\w+", f"{k.get('title') or ''} {k.get('content') or k.get('text') or ''}".lower()))) for k in points]
    best = max((n for n, f, i in zip(met, fed, industry) if not (f or i)), default=0)
    lead = sorted((i for i, f in enumerate(fed) if f and met[i] > best), key=lambda i: -met[i])
    return [points[i] for i in lead] + [k for i, k in enumerate(points) if i not in lead]


def brief(ctx: dict[str, Any]) -> dict[str, Any]:
    """For the record of the stage itself: counts and what is missing; the whole is in ``run_contexts``."""
    return {"role_id": ctx["role_id"], "fetched_at": ctx["fetched_at"], "given": len(ctx.get("given") or ()), "found": len(ctx["entries"]),
            "market": len(ctx["market"]) if ctx.get("market_given") else 0, "missing": ctx["missing"]}


# ---- the record ---------------------------------------------------------------------------------------------------------------
def passport(ctx: dict[str, Any], *, task: str, output: Any, prompt: dict[str, Any], workflow: str, examples: Any = None) -> dict[str, Any]:
    """What is stored: no text of an entry, only what it was, in which version, and whether the output names it."""
    blob = json.dumps(output, default=str, ensure_ascii=False)
    given = set(ctx.get("given") or ())
    entries = [{**{k: e[k] for k in ("ref", "item_id", "entry_id", "version", "level", "freshness", "age_days", "trust", "why", "expires_at", "approved",
                                     "synthetic", "node_path", "access")}, "sha256": sha(e["text"]),
                "use": "named" if e["ref"] in given and f'"{e["ref"]}"' in blob else "given" if e["ref"] in given else "found"} for e in ctx["entries"]]
    return {**{k: ctx.get(k) for k in ("role_id", "fetched_at", "question_sha256", "needs", "missing", "voice", "rules", "learning", "results", "access",
                                       "search", "left_out", "screened", "ranking")},
            "market_waiting": ctx.get("market_waiting") or 0,
            "task": task, "entries": entries, "own": ctx.get("own") or [], "guidance": len(ctx["guidance"]),
            "market": [{"ref": m["ref"], "kind": m["kind"], "synthetic": m["synthetic"], "use": "given" if ctx.get("market_given") else "found"} for m in ctx["market"]],
            "plans": [{**{k: x[k] for k in ("ref", "kind", "title", "says", "source", "approved_by")}, "use": "given" if ctx.get("plans_given") else "found"}
                      for x in ctx.get("plans") or []],
            "prompt": prompt, "workflow": workflow, "examples": _shown(ctx, examples)}


def keep(db: Any, tenant: str, brand: str, run_id: str, step: str, body: dict[str, Any], capability_id: str | None = None) -> bool:
    """One row per task; the same content twice is one row. A run that is not stored (a test without a run) keeps nothing."""
    try:
        uuid.UUID(str(run_id))
    except ValueError:
        return False
    with db.scoped(tenant, brand) as conn:  # the run is asked for in the same statement
        n = conn.execute(text(
            "INSERT INTO run_contexts (context_id, tenant_id, brand_id, execution_id, step_id, role_id, capability_id, body, body_sha256) SELECT"
            " CAST(:i AS uuid), :t, :b, execution_id, :s, :r, CAST(:c AS text), CAST(:j AS jsonb), :h FROM brain_executions"
            " WHERE execution_id = CAST(:e AS uuid) ON CONFLICT (execution_id, step_id, body_sha256) DO NOTHING"),
            {"i": uuid.uuid4(), "t": tenant, "b": brand, "e": run_id, "s": step[:64], "r": body["role_id"], "c": capability_id,
             "j": json.dumps(body, default=str), "h": sha(body)}).rowcount
    return bool(n)


def references(ctx: dict[str, Any], body: dict[str, Any], *, step: str, capability_id: str | None, purpose: str) -> list[dict[str, Any]]:
    """The same use as rows of ``knowledge_references``: a withdrawal finds the piece by them."""
    use = {e["ref"]: e["use"] for e in body["entries"]}
    return [{**e, "item_ref": e["ref"], "step_id": step, "role_id": ctx["role_id"], "capability_id": capability_id, "purpose": purpose,
             "usage": "cited" if use[e["ref"]] == "named" else "provided", "claim_support": e["approved"], "query_sha256": None}
            for e in ctx["entries"] if use[e["ref"]] != "found"]


__all__ = ["agent", "approved_for", "brief", "facts_for", "find", "for_stage", "gather", "keep", "keep_stage", "nearest_first", "of_stage", "passport", "question_of",
           "references", "sha"]

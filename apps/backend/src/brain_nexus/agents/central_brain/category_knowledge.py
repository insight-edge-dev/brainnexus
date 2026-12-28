"""Mission 41 Lane D (operator-approved beyond RC4; OP-08, OP-09): Central Brain use of category knowledge and the
per-execution knowledge references (sandbox, pre-T00).

``install(CentralBrain)`` (called once at the bottom of ``service.py``) wraps four methods, the same additive pattern
as the B7-F / B8-B wrappers there:

* ``__post_init__``: the context engine gets the ``CategoryKnowledgeAdapter`` (the authorization-first composer,
  shared + client levels; brand memory keeps arriving through B7-F ``memory_evidence``). A brand without usable niches
  and grants gets ``None``: its context stays byte-identical.
* ``prepare``: once the run is PLANNED, every knowledge item assembled into its context is recorded in
  ``knowledge_references`` (step ``context``, usage ``context``, purpose ``planning_context``).
* ``build_inputs``: for W12 / W09 / W08 / W06 / W10 (the workflows whose steps take ``topic_knowledge``) the human-approved
  (claim-support) category items join ``topic_knowledge`` after the existing items; the ids found in the step's
  inputs are remembered for the step.
* ``execute_step``: after the step returns, those references are recorded with usage ``cited`` (the id appears in the
  step's output, e.g. a C018 key point) or ``provided`` (in its inputs only), the step's role / capability and purpose.

The table is brand-predicated and append-only; recording is idempotent per (execution, step, item). ``why_this_topic``
serves the references and a deterministic rationale only to principals of that tenant and brand; a shared-level
reference shows its taxonomy node and source label, never another client's data.
"""

from __future__ import annotations

import json
from collections import OrderedDict
from textwrap import shorten
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import brand_voice, breaking_subject, role_context
from brain_nexus.agents.central_brain.contracts import ContextItem, ContextStatus, Trust
from brain_nexus.core.clients import ClientError, row
from brain_nexus.core.taxonomy import LABEL, brand_principal, uuid_or_422
from brain_nexus.memory import active_learning
from brain_nexus.memory.category_knowledge import COMPOSER_VERSION, CategoryKnowledgeAdapter
from brain_nexus.memory.embeddings import normalize

REFERENCE_WORKFLOWS = frozenset({"W12", "W09", "W08", "W06", "W10"})  # W06 / W10: Mission 43
MIN_RELEVANCE_TO_GROUND = 0.10  # same sandbox floor as memory.retrieval.MIN_RELEVANCE (data, not owner policy)
PURPOSE = {"C018": "topic_selection", "C096": "drafting", "C036": "editorial_review", "C034": "claim_review",
           "C057": "claim_review", "C058": "claim_review", "C021": "scripting"}
_PENDING_CAP = 2000


def _ck(ctx: Any) -> dict[str, Any] | None:
    it = ctx.get("category_knowledge")
    return it.value if it is not None and it.value else None


def with_category_knowledge(ctx: Any) -> Any:
    """``ctx`` with the claim-support category items appended to ``topic_knowledge`` (existing items first; equal
    normalized text is not added twice; relevance floor as in B7-F). Unchanged without category knowledge."""
    ck = _ck(ctx)
    if not ck or breaking_subject.nothing_known(ctx):
        return ctx
    pts = []
    for it in ck.get("items", []):
        if it.get("usage") != "claim_support" or it.get("distance") is None:
            continue
        if 1.0 - float(it["distance"]) < MIN_RELEVANCE_TO_GROUND:
            continue
        prov = it.get("provenance") or {}
        where = prov.get("node_path") or it["level"]
        pts.append({"item_id": it["item_ref"], "kind": "knowledge", "title": (it.get("title") or it["item_ref"])[:120],
                    "tags": [], "content": it["content"],
                    "source_ref": f"{it['level']} knowledge: {prov.get('source_label')} ({where})"[:500],
                    "version": 1, "category_level": it["level"]})
    if not pts:
        return ctx
    tk = ctx.get("topic_knowledge")
    existing = list((tk.value or []) if tk else [])
    seen = {normalize(k.get("content") or "") for k in existing}
    vals = existing + [p for p in pts if normalize(p["content"]) not in seen]
    new = ContextItem(key="topic_knowledge", status=ContextStatus.AVAILABLE if vals else ContextStatus.MISSING,
                      value=vals or None, source=(tk.source if tk else "db:memory_items") + "+db:category_knowledge",
                      trust=Trust.TRUSTED, ref_ids=tuple(k["item_id"] for k in vals))
    items = tuple(new if i.key == "topic_knowledge" else i for i in ctx.items) if tk else ctx.items + (new,)
    return ctx.model_copy(update={"items": items})


def topic_first(ctx: Any, topic: str | None) -> Any:
    """Mission 44, D-50: the item a topic was taken from leads the key points of its piece. Its title is the topic; all
    other items keep their order, and a topic that names no item changes nothing."""
    from brain_nexus.agents.central_brain.topic_choice import clean_topic
    from brain_nexus.publishing.calendar import topic_key

    tk, want = ctx.get("topic_knowledge"), topic_key(clean_topic(topic))
    vals = list((tk.value or []) if tk else [])
    lead = [k for k in vals if want and topic_key(clean_topic(k.get("title"))) == want]
    if not lead or vals[:len(lead)] == lead:
        return ctx
    vals = lead + [k for k in vals if k not in lead]
    new = tk.model_copy(update={"value": vals, "ref_ids": tuple(k["item_id"] for k in vals)})
    return ctx.model_copy(update={"items": tuple(new if i.key == "topic_knowledge" else i for i in ctx.items)})


def candidates(ctx: Any) -> dict[str, dict[str, Any]]:
    """Every knowledge item in the context, keyed by the id steps see: category items (``kn:...``), brand memory
    chunks (``mem:...``) and brand knowledge items (``memory_items`` ids)."""
    out: dict[str, dict[str, Any]] = {}
    ck = _ck(ctx)
    for it in (ck or {}).get("items", []):
        prov = it.get("provenance") or {}
        out[it["item_ref"]] = {"level": it["level"], "item_id": it["item_ref"].split(":", 2)[-1],
                               "title": it.get("title"), "node_id": prov.get("node_id"),
                               "node_path": prov.get("node_path"), "source_label": prov.get("source_label"),
                               "source_kind": prov.get("source_kind"), "permission_basis": prov.get("permission_basis"),
                               "freshness": prov.get("freshness"), "synthetic": bool(it.get("synthetic", True)),
                               "claim_support": it.get("usage") == "claim_support", "score": it.get("score"),
                               "distance": it.get("distance"), "query_sha256": ck.get("query_sha256"),
                               "entry_id": it.get("entry_id"), "version": it.get("version")}
    me = ctx.get("memory_evidence")
    for i in ((me.value or {}).get("items") or []) if me else []:
        prov = i.get("provenance") or {}
        out[f"mem:{i['chunk_id']}"] = {
            "level": "brand", "item_id": str(i["chunk_id"]), "title": shorten(i.get("content") or "", 120, placeholder=" …") or None,
            "node_id": None, "node_path": None, "source_label": prov.get("source_ref"),
            "source_kind": prov.get("source_kind"), "permission_basis": "brand_owned", "freshness": None,
            "synthetic": bool(i.get("synthetic", True)), "claim_support": i.get("usage") == "claim_support",
            "score": i.get("score"), "distance": i.get("distance"), "query_sha256": None}
    tk = ctx.get("topic_knowledge")
    for k in (tk.value or []) if tk else []:
        iid = str(k.get("item_id") or "")
        if not iid or iid in out or iid.startswith(("mem:", "kn:")):
            continue
        news = iid.startswith("signal:")  # the approved statement of an observation (``breaking_subject``)
        out[iid] = {"level": "brand", "item_id": iid.split(":")[1] if news else iid, "title": k.get("title"), "node_id": None, "node_path": None,
                    "source_label": k.get("source_ref"), "source_kind": "research_signal" if news else "memory_items",
                    "permission_basis": "brand_owned", "freshness": None,
                    "synthetic": not news,  # not carried on the context item: labelled synthetic; practice news never comes here
                    "claim_support": True, "score": None, "distance": None, "query_sha256": None}
    return out


def _learned(ctx: Any) -> dict[str, Any] | None:
    it = ctx.get("active_learning")
    return it.value if it is not None and it.value else None


def _with_learning(ctx: Any, step: Any, inputs: dict[str, Any]) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Mission 44: the brand's approved hook style for the two script steps, and the learning records this step was
    given (its hook style or its writing guidance), as references. Without active learning nothing changes."""
    learned = _learned(ctx)
    if not learned:
        return inputs, {}
    refs: set[str] = set()
    hook = learned.get("hook_style")
    if hook and step.capability_id in ("C021", "C058") and ("key_points" in inputs or "points" in inputs):
        inputs = {**inputs, "hook_style": hook["style"]}
        refs.add(hook["ref"])
    given = [str(t) for k in ("guidelines", "tone", "brand_style") for t in inputs.get(k) or [] if isinstance(t, str)]
    refs |= {g["ref"] for g in learned.get("guidance") or [] if g["text"] in given}
    rows = active_learning.used_rows({"records": [r for r in learned["records"] if r["ref"] in refs]},
                                     step.step_id, "provided", "active_learning")
    return inputs, {r["item_ref"]: r for r in rows}


def _found(blob: str, cands: dict[str, dict[str, Any]]) -> list[str]:
    return [ref for ref in cands if f'"{ref}"' in blob]


def record(db: Any, tenant_id: str, brand_id: str, execution_id: str, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    said = [{"tenant_id": tenant_id, "brand_id": brand_id, "execution_id": execution_id, "step_id": r["step_id"],
             "role_id": r.get("role_id"), "capability_id": r.get("capability_id"), "usage": r["usage"],
             "purpose": r["purpose"], "level": r["level"], "item_ref": r["item_ref"][:200],
             "item_id": str(r["item_id"])[:200], "title": (r.get("title") or None) and str(r["title"])[:300],
             "node_id": r.get("node_id"), "node_path": (r.get("node_path") or None) and str(r["node_path"])[:600],
             "source_label": (r.get("source_label") or None) and str(r["source_label"])[:200],
             "source_kind": (r.get("source_kind") or None) and str(r["source_kind"])[:64],
             "permission_basis": (r.get("permission_basis") or None) and str(r["permission_basis"])[:64],
             "freshness": r.get("freshness") if r.get("freshness") in ("fresh", "aging", "stale", "unknown") else None,
             "claim_support": bool(r.get("claim_support")), "synthetic": bool(r.get("synthetic", True)),
             "score": r.get("score"), "distance": r.get("distance"), "query_sha256": r.get("query_sha256"),
             "composer_version": COMPOSER_VERSION, "entry_id": r.get("entry_id"),
             "entry_version": r.get("version") if r.get("entry_id") else None} for r in rows]
    cols = ", ".join(said[0])
    with db.scoped(tenant_id, brand_id) as conn:  # Mission 46: one statement, however much a step was given
        return conn.execute(text(
            f"INSERT INTO knowledge_references ({cols}) SELECT {cols}"  # our own column names, no input
            " FROM jsonb_populate_recordset(CAST(NULL AS knowledge_references), CAST(:rows AS jsonb))"
            " ON CONFLICT (execution_id, step_id, item_ref) DO NOTHING"),
            {"rows": json.dumps(said, default=str)}).rowcount or 0


def install(cls: Any) -> None:
    """Wrap ``CentralBrain`` once (idempotent)."""
    if getattr(cls, "_m41ld_installed", False):
        return
    cls._m41ld_installed = True
    post_init_before, prepare_before = cls.__post_init__, cls.prepare
    build_inputs_before, execute_step_before = cls.build_inputs, cls.execute_step

    def _post_init(self: Any) -> None:
        post_init_before(self)
        self.category_knowledge = CategoryKnowledgeAdapter(self.db, self.settings)
        self.context_engine.category_knowledge = self.category_knowledge
        self._m41ld_pending = OrderedDict()

    def _prepare(self: Any, execution_id: str, tenant_id: str, brand_id: str) -> dict[str, Any]:
        out = prepare_before(self, execution_id, tenant_id, brand_id)
        if out.get("status") == "PLANNED":
            from brain_nexus.agents.central_brain.contracts import ExecutionContext

            r = self._row(tenant_id, brand_id, execution_id, events=False)
            ctx = ExecutionContext.model_validate(r["context"])
            cands = candidates(ctx)
            record(self.db, tenant_id, brand_id, execution_id,
                   [{**c, "item_ref": ref, "step_id": "context", "usage": "context", "purpose": "planning_context"}
                    for ref, c in cands.items()]
                   + (active_learning.used_rows(_learned(ctx), "context", "context", "planning_context")
                      if _learned(ctx) else []))
        return out

    def _build_inputs(self: Any, plan: Any, step_id: str, ctx: Any, obj: Any, prior: dict[str, dict[str, Any]],
                      execution_id: str = "") -> dict[str, Any]:
        got = None  # Mission 45: what the role of this step may read, read now
        db = getattr(self, "db", None)  # a step asked without a database keeps the context it was given
        if db is not None and plan.workflow_id in REFERENCE_WORKFLOWS and execution_id and ctx.scope.brand_id:
            ctx, got = role_context.for_step(db, self.settings, ctx, next(s.role_id for s in plan.steps if s.step_id == step_id),
                                             obj.intent.topic, obj.keywords)
        if plan.workflow_id in REFERENCE_WORKFLOWS and _ck(ctx):
            # the brand's own knowledge first (memory_items, then the B7-F approved memory chunks, whose later merge
            # finds them present and adds nothing), category knowledge after it: it supplements brand knowledge in
            # the first key points and never displaces it. Without category knowledge nothing changes here.
            from brain_nexus.agents.central_brain.service import b7f_with_memory_knowledge

            ctx = with_category_knowledge(b7f_with_memory_knowledge(ctx))
            if (tk := ctx.get("topic_knowledge")) is not None and tk.value:  # what the client fed about exactly this subject leads
                vals = role_context.nearest_first(list(tk.value), obj.intent.topic)
                new = tk.model_copy(update={"value": vals, "ref_ids": tuple(k["item_id"] for k in vals)})
                ctx = ctx.model_copy(update={"items": tuple(new if i.key == "topic_knowledge" else i for i in ctx.items)})
            ctx = topic_first(ctx, obj.intent.topic)
        if plan.workflow_id in REFERENCE_WORKFLOWS and (voice := brand_voice.of_context(ctx)) and voice.focus:
            from brain_nexus.agents.central_brain.service import B7F_WORKFLOWS, b7f_with_memory_knowledge

            ctx = brand_voice.focus_first(b7f_with_memory_knowledge(ctx) if plan.workflow_id in B7F_WORKFLOWS else ctx)
        inputs = build_inputs_before(self, plan, step_id, ctx, obj, prior, execution_id)
        step = next(s for s in plan.steps if s.step_id == step_id)
        inputs, learned = _with_learning(ctx, step, inputs)
        inputs = brand_voice.with_voice(ctx, step.capability_id, inputs)  # Mission 45: tone, audience and wishes
        if execution_id:
            cands = candidates(ctx)
            used = _found(json.dumps(inputs, default=str, sort_keys=True), cands)
            pending = getattr(self, "_m41ld_pending", None)
            if pending is not None:
                pending[(str(execution_id), step_id)] = ({**{ref: cands[ref] for ref in used}, **learned}, got, plan)
                while len(pending) > _PENDING_CAP:
                    pending.popitem(last=False)
        return inputs

    def _execute_step(self: Any, execution_id: str, tenant_id: str, brand_id: str, step_id: str, *a: Any,
                      **kw: Any) -> dict[str, Any]:
        out = execute_step_before(self, execution_id, tenant_id, brand_id, step_id, *a, **kw)
        pending = getattr(self, "_m41ld_pending", None)
        used, got, plan = (pending.pop((str(execution_id), step_id), None) if pending is not None else None) or (None,) * 3
        if used or got:
            step = next((s for s in plan.steps if s.step_id == step_id), None)
            blob = json.dumps(out, default=str, sort_keys=True)
            cap = step.capability_id if step is not None else None
            record(self.db, tenant_id, brand_id, execution_id, [
                {**c, "item_ref": ref, "step_id": step_id, "role_id": step.role_id if step else None,
                 "capability_id": cap, "usage": "cited" if f'"{ref}"' in blob else "provided",
                 "purpose": c.get("purpose") or PURPOSE.get(cap or "", "step_input")} for ref, c in (used or {}).items()])
            if got and step is not None:
                mine = {e["ref"] for e in got["entries"]}
                role_context.keep_step(self.db, tenant_id, brand_id, execution_id, step, plan.workflow_id, got,
                                       [r for r in used or {} if r in mine], [r for r in used or {} if r not in mine], out)
        return out

    cls.__post_init__ = _post_init
    cls.prepare = _prepare
    cls.build_inputs = _build_inputs
    cls.execute_step = _execute_step


# ---- "why this topic" ---------------------------------------------------------------------------------------------------
REF_COLS = ("step_id, role_id, capability_id, usage, purpose, level, item_ref, item_id, title, node_id, node_path,"
            " source_label, source_kind, permission_basis, freshness, claim_support, synthetic, score, distance,"
            " composer_version, created_at")


def _influence(choice: dict[str, Any] | None, context: Any) -> dict[str, Any] | None:
    """Mission 44: the approved learning and measured results a run used and what they changed, from the run's own
    record (never recomputed: the brand's learning may have changed since)."""
    learned = next((i.get("value") for i in (context or {}).get("items") or [] if i.get("key") == "active_learning"),
                   None) if isinstance(context, dict) else None
    choice = choice or {}
    records = {r["ref"]: r for r in (learned or {}).get("records") or []}
    records.update({r["ref"]: {**records.get(r["ref"], {}), **r} for r in choice.get("learning_used") or []})
    results = choice.get("results_used") or []
    signals = choice.get("signals_used") or []
    plans = choice.get("plans_used") or []
    if not (records or results or signals or plans or choice.get("synthetic_numbers_ignored")):
        return None
    hook = (learned or {}).get("hook_style")
    changed = []
    if (choice.get("effect") or {}).get("changed") or (choice.get("effect") or {}).get("changed_by_signals") or (choice.get("effect") or {}).get("changed_by_plans"):
        changed.append("topic")
    if hook and hook["style"] != "lesson":
        changed.append("hook")
    if (learned or {}).get("guidance"):
        changed.append("brief")
    return {"learning": [{k: r.get(k) for k in ("ref", "target_key", "uses", "basis", "basis_label", "synthetic")}
                         for r in records.values()],
            "measured_results": results, "signals": signals, "plans": [{k: x[k] for k in ("ref", "kind", "title", "says", "source", "approved_by")} for x in plans],
            "synthetic_numbers_ignored": choice.get("synthetic_numbers_ignored") or 0,
            "effect": choice.get("effect"), "hook_style": hook["style"] if hook else None,
            "writing_guidance": [g["text"] for g in (learned or {}).get("guidance") or []], "changed": changed}


def why_this_topic(db: Any, p: Any, tenant_id: str, brand_id: str, execution_id: str) -> dict[str, Any]:
    """References + a deterministic rationale for one execution. Only principals of this tenant and brand (RLS on
    both tables answers 404 for anything else)."""
    brand_principal(p, tenant_id, brand_id)
    eid = uuid_or_422(execution_id, "execution_id")
    with db.scoped(tenant_id, brand_id) as conn:
        ex = conn.execute(text("SELECT execution_id, status, spec_workflow_id, normalized, steps, created_at,"
                               " result->'state'->>'selected_topic' AS selected_topic, objective->>'topic' AS asked_topic,"
                               " result->'state'->'topic_choice'->>'reason' AS choice_reason,"
                               " (SELECT s->'evidence'->'topic_choice' FROM jsonb_array_elements(CASE WHEN"
                               " jsonb_typeof(result->'stages') = 'array' THEN result->'stages' ELSE '[]' END) s"
                               " WHERE s->>'key' = 'topic_selection' LIMIT 1) AS choice, context,"
                               " result->'state'->'run'->>'execution_id' AS child_id"
                               " FROM brain_executions WHERE execution_id=:e AND tenant_id=:t AND brand_id=:b"),
                          {"e": eid, "t": tenant_id, "b": brand_id}).mappings().first()
        if ex is None:
            raise ClientError(404, "NOT_FOUND", "execution not found in this brand")
        context = ex["context"]
        if ex["child_id"]:  # Mission 44: a production run writes its piece in the execution it delegated to
            context = conn.execute(text("SELECT context FROM brain_executions WHERE execution_id=CAST(:e AS uuid) AND"
                                        " tenant_id=:t AND brand_id=:b"),
                                   {"e": ex["child_id"], "t": tenant_id, "b": brand_id}).scalar() or context
        refs = [row(r) for r in conn.execute(text(
            f"SELECT {REF_COLS} FROM knowledge_references WHERE execution_id=:e AND tenant_id=:t AND brand_id=:b"
            " ORDER BY created_at, step_id, level, item_ref"), {"e": eid, "t": tenant_id, "b": brand_id}).mappings()]
    normalized = ex["normalized"] or {}
    topic = ((normalized.get("intent") or {}).get("topic")) if isinstance(normalized, dict) else None
    # Mission 43: a production run whose topic stored knowledge chose; Mission 45: one that was asked for by name
    topic = topic or ex["selected_topic"] or ex["asked_topic"]
    brief = next((s.get("output") for s in (ex["steps"] or []) if s.get("capability_id") == "C018"
                  and isinstance(s.get("output"), dict)), None)
    selected = None
    if brief:
        idea = next((i for i in brief.get("ideas", []) if i.get("idea_id") == brief.get("selected_idea_id")), None)
        selected = {"idea_id": brief.get("selected_idea_id"), "title": (idea or {}).get("title"),
                    "selection_reason": brief.get("selection_reason")}
    for r in refs:
        if r["level"] == "shared":  # the node and source only: shared content may come from another client
            r["title"] = None
    used = [r for r in refs if r["usage"] in ("cited", "provided")]
    by_level = {lv: sorted({r["node_path"] or r["source_label"] or r["item_ref"] for r in used if r["level"] == lv})
                for lv in ("shared", "client", "brand")}
    parts = [f"The objective's topic is '{topic}'." if topic else "The objective's topic was not recorded."]
    if selected and selected.get("title"):
        parts.append(f"The editorial brief selected '{selected['title']}': {selected.get('selection_reason')}.")
    elif ex["choice_reason"]:
        parts.append(f"Chosen from stored knowledge: {ex['choice_reason']}.")
    elif brief is None:
        parts.append("No editorial brief step ran for this execution (no selection to explain).")
    if used:
        names = {"shared": "shared industry knowledge", "client": "the client's private intelligence",
                 "brand": "brand memory"}
        parts.append("Knowledge used by the steps: " + "; ".join(
            f"{names[lv]} ({len([r for r in used if r['level'] == lv])} reference(s): {', '.join(v[:4])})"
            for lv, v in by_level.items() if v) + ".")
    else:
        parts.append("No step used category knowledge or brand memory (not reported means none was recorded).")
    voice = brand_voice.of_execution({"context": context})
    if voice and voice.get("refs"):
        read = [n for k, n in (("promise", "its promise"), ("rhythm", "how often it posts"), ("series", "its series")) if k in voice["settings"]]
        parts.append(f"The {voice['sources'][next(k for k in ('promise', 'rhythm', 'series') if k in voice['settings'])]}, was read: {', '.join(read)}.")
    influence = _influence(ex["choice"], context)
    if influence and influence["learning"]:
        n, syn = len(influence["learning"]), sum(1 for r in influence["learning"] if r["synthetic"])
        parts.append(f"Approved learning used: {n} version(s)" + (f", {syn} resting on synthetic numbers" if syn else "")
                     + (f"; it shaped the {', '.join(influence['changed'])}" if influence["changed"] else
                        "; it changed nothing in this piece") + ".")
    if influence and influence["effect"]:
        parts.append(f"Effect: {influence['effect']['summary']}.")
    cited = sum(1 for r in refs if r["usage"] == "cited")
    return {"execution_id": eid, "tenant_id": tenant_id, "brand_id": brand_id, "status": ex["status"],
            "workflow_id": ex["spec_workflow_id"], "topic": topic, "selected": selected,
            "rationale": " ".join(parts), "references": refs,
            "counts": {"context": sum(1 for r in refs if r["usage"] == "context"),
                       "provided": sum(1 for r in refs if r["usage"] == "provided"), "cited": cited},
            "influence": influence, "client_voice": brand_voice.for_people(voice), "synthetic": any(r["synthetic"] for r in refs) if refs else None,
            "rationale_method": "deterministic summary of recorded references (no model)", "label": LABEL}


__all__ = ["REFERENCE_WORKFLOWS", "candidates", "install", "record", "why_this_topic", "with_category_knowledge"]

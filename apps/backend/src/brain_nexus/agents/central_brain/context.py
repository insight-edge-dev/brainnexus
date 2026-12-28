"""Context engine (sandbox V1): scoped, minimal, provenance-tagged context assembly.

* Scope authority is the authenticated principal; the request's brand/property are claims checked
  against it, and every query runs inside ``Database.scoped`` (forced RLS) for that tenant/brand.
* Only what the planned workflow needs is retrieved: topic-tagged knowledge (max 6 items), tone
  and guidelines, audience notes, prior content *titles* for repetition checks.
* Every item records its source and trust class. Missing information is reported as MISSING, never
  filled in: research comes only from the brand's own Intelligence Hub records (``market_research``,
  MISSING when it has none) and there is no authorized audience source, so nothing is fabricated.
* Retrieved text is data. Items that contain instruction-like text are dropped at retrieval and
  reported; no retrieved content can change a policy, because policies are code (``policies``).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import brand_voice, breaking_subject, wording
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    NormalizedObjective,
    ObjectiveRequest,
    Trust,
)
from brain_nexus.agents.central_brain.intent import INJECTION_MARKERS, words_of
from brain_nexus.core.authz import WHOLE_BRAND, AuthError, Principal, why_not_property
from brain_nexus.core.contracts import Scope
from brain_nexus.infra.db import Database
from brain_nexus.memory import active_learning, search, semantic
from brain_nexus.memory.brand_memory import BrandMemory, about

KNOWLEDGE_READ = 2000  # approved items of one brand that are compared with the topic
LONGFORM_KNOWLEDGE_LIMIT = 10  # W08: up to ten approved points, one chapter candidate each

PLANNING_PLATFORMS = frozenset({"whatsapp", "youtube"})
SANDBOX_FORMAT_LIMITS = {"whatsapp": 1000, "youtube": 5000}  # sandbox configuration, not a platform fact
POLICIES = (
    "policy.production_hold",  # Production HOLD
    "policy.live_publishing_off",  # no live publication; publish steps are blocked
    "policy.zero_spend_mock_only",  # ADR-0017: cap 0 for real providers; mock provider only
    "policy.human_approval_required",  # V1 never auto-approves
    "policy.adr0020_financial_content",  # educational and factual; no signals/guarantees/regulated CTA
    "policy.creator_not_reviewer",  # R16-02
    "policy.retrieved_text_is_data",  # QA501-Q08-02
)


class ContextScopeError(Exception):
    def __init__(self, code: str, message: str, status: int = 403):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _instruction_like(s: str) -> bool:
    low = s.lower()
    return any(re.search(p, low) for p in INJECTION_MARKERS)


def topic_tags(keywords: tuple[str, ...]) -> tuple[str, ...]:
    tags = list(keywords)
    tags += [f"{a}-{b}" for a, b in zip(keywords, keywords[1:])]
    return tuple(dict.fromkeys(tags))


_FRAME = frozenset({"topic", "run", "standard", "pipeline", "angle", "category"})  # how an order is built, not what it is about


def asked_tags(obj: NormalizedObjective) -> tuple[str, ...]:
    """The tags whose approved knowledge belongs to an order. The keywords end after twelve words and the category stands at the
    end of the order: with a longer subject its knowledge was not found and the piece was held. Here every word counts."""
    later = tuple(w for w in words_of(obj.text.lower())[max(0, len(obj.keywords) - 1):] if w not in _FRAME)
    return tuple(dict.fromkeys((*topic_tags(obj.keywords), *topic_tags(later))))


# what a run makes or prepares for one property, with the research before it and the figures after it (every production run asks for both);
# every other structured request acts on the whole brand
_OF_A_PROPERTY = frozenset({"calendar_entry_id", "portfolio", "schedule", "standard_pipeline", "article", "research", "analytics"})
_STRUCTURED = frozenset(ObjectiveRequest.model_fields) - {
    "objective", "brand_id", "property_id", "platform", "channel_id", "format", "language", "test_run"}


def for_person(p: Principal, req: ObjectiveRequest) -> ObjectiveRequest:
    """Mission 46: a run that somebody limited to one property starts without naming a property is for their own property. What acts on
    the whole brand (rules, instructions, credentials, accounts ...) is started by people of the whole brand."""
    if p.scope.property_id is None or req.property_id is not None:
        return req
    if any(getattr(req, k) is not None for k in _STRUCTURED - _OF_A_PROPERTY):
        raise ContextScopeError("SCOPE_DENIED", WHOLE_BRAND)
    return req.model_copy(update={"property_id": p.scope.property_id})


@dataclass
class ContextEngine:
    db: Database
    # Batch 7 lane F: optional brand-memory retrieval adapter (``memory.retrieval.BrainMemoryRetrieval``). None (the
    # default) or an empty/irrelevant memory leaves the assembled context byte-identical to before.
    memory_retrieval: Any = None
    # Mission 41 Lane D (operator-approved beyond RC4): optional category-knowledge adapter
    # (``memory.category_knowledge.CategoryKnowledgeAdapter``). None, or a brand without niches/grants, leaves the
    # assembled context byte-identical to before.
    category_knowledge: Any = None
    settings: Any = None  # for the search by meaning (Mission 44); the installation's own settings when unset

    def resolve_scope(self, p: Principal, req: ObjectiveRequest) -> tuple[Scope, dict[str, Any]]:
        """Checks the brand/property claim against the principal and the DB (RLS-scoped)."""
        s = p.scope
        if s.brand_id is not None and req.brand_id != s.brand_id:
            raise ContextScopeError("SCOPE_DENIED", "brand is outside the authenticated scope")
        if (why := why_not_property(p, req.property_id)) is not None:
            raise ContextScopeError("SCOPE_DENIED", why)
        with self.db.scoped(s.tenant_id, req.brand_id) as conn:
            tenant = conn.execute(text("SELECT tenant_id, name FROM tenants WHERE tenant_id=:t"),
                                  {"t": s.tenant_id}).mappings().first()
            brand = conn.execute(text("SELECT brand_id, name FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                                 {"b": req.brand_id, "t": s.tenant_id}).mappings().first()
            if tenant is None or brand is None:  # RLS hides other tenants' rows: same answer as "absent"
                raise ContextScopeError("SCOPE_DENIED", "brand is not available in this scope")
            prop = None
            if req.property_id is not None:
                prop = conn.execute(text("SELECT property_id, brand_id, slug, risk_class FROM properties"
                                         " WHERE property_id=:p"), {"p": req.property_id}).mappings().first()
                if prop is None:
                    raise ContextScopeError("NOT_FOUND", "property not found", 404)
                if prop["brand_id"] != req.brand_id:
                    raise ContextScopeError("SCOPE_DENIED", "property does not belong to the brand")
        scope = Scope(tenant_id=s.tenant_id, brand_id=req.brand_id, property_id=req.property_id)
        return scope, {"tenant": dict(tenant), "brand": dict(brand), "property": dict(prop) if prop else None}

    def assemble(self, p: Principal, req: ObjectiveRequest, obj: NormalizedObjective,
                 workflow_capabilities: list[dict[str, Any]], limits: dict[str, Any],
                 extra_items: tuple[ContextItem, ...] = (),
                 knowledge: dict[str, Any] | None = None, correlation_id: str | None = None) -> ExecutionContext:
        """``extra_items``: deterministic facts the service read for W05/W14 (calendar, approvals...).
        ``knowledge``: retrieval override {"tags", "prefer_ids", "limit"} (calendar-grounded drafting, W05)."""
        from brain_nexus.sandbox.service import channels_for_brand  # single source of channel config

        scope, rows = self.resolve_scope(p, req)
        # Memory reads are brand-scoped: a principal for the brand (agency principals act for it here).
        mp = Principal(actor_id=p.actor_id, roles=p.roles, scope=Scope(tenant_id=scope.tenant_id,
                       brand_id=scope.brand_id, property_id=scope.property_id), human=p.human)
        mem = BrandMemory(self.db)
        items: list[ContextItem] = [
            ContextItem(key="tenant", status=ContextStatus.AVAILABLE, value={"tenant_id": rows["tenant"]["tenant_id"]},
                        source="db:tenants", trust=Trust.SYSTEM),
            ContextItem(key="brand", status=ContextStatus.AVAILABLE,
                        value={"brand_id": rows["brand"]["brand_id"], "name": rows["brand"]["name"]},
                        source="db:brands", trust=Trust.SYSTEM),
        ]
        prop = rows["property"]
        items.append(ContextItem(
            key="property", status=ContextStatus.AVAILABLE if prop else ContextStatus.NOT_APPLICABLE,
            value={"property_id": prop["property_id"], "slug": prop["slug"], "risk_class": prop["risk_class"]}
            if prop else None, source="db:properties", trust=Trust.SYSTEM))

        channel = next((c for c in channels_for_brand(scope.brand_id or "") if c["channel_id"] == req.channel_id), None)
        if obj.platform in ("portfolio", "policy", "context", "prompt", "security", "factory",
                            "think_tank", "onboarding", "cockpit", "recovery", "article", "usage", "credits", "analytics", "research", "guardian",
                            "seo", "journey", "commercial", "release"):  # Batch 6 lane F: W13/W15/W31-W34  # W05/W26/W20/W21/W23/W22/W07/W01/W19/W24/W11/W29/W30/W16/W17/W18: every planning channel
            allowed = [c for c in channels_for_brand(scope.brand_id or "")
                       if c["planning_scope"] and c["platform"] in PLANNING_PLATFORMS]
            wanted = set(req.portfolio.channel_ids) if req.portfolio and req.portfolio.channel_ids else None
            ok = wanted is None or wanted <= {c["channel_id"] for c in allowed}
            chosen = [c for c in allowed if wanted is None or c["channel_id"] in wanted]
            items.append(ContextItem(
                key="channel", status=ContextStatus.AVAILABLE if ok and chosen else ContextStatus.NOT_AUTHORIZED,
                value={"channels": [{"channel_id": c["channel_id"], "platform": c["platform"], "label": c["label"],
                                     "live_enabled": c["live_enabled"]} for c in chosen]} if ok else None,
                source="config:channels_for_brand", trust=Trust.SYSTEM))
        elif channel is None or channel["platform"] != obj.platform:
            items.append(ContextItem(key="channel", status=ContextStatus.NOT_AUTHORIZED, value=None,
                                     source="config:channels_for_brand", trust=Trust.SYSTEM))
        else:
            authorized = channel["planning_scope"] and obj.platform in PLANNING_PLATFORMS
            items.append(ContextItem(
                key="channel", status=ContextStatus.AVAILABLE if authorized else ContextStatus.NOT_AUTHORIZED,
                value={"channel_id": channel["channel_id"], "platform": channel["platform"],
                       "planning_scope": channel["planning_scope"], "live_enabled": channel["live_enabled"],
                       "state": channel["state"]}, source="config:channels_for_brand", trust=Trust.SYSTEM))

        items.append(ContextItem(key="objective", status=ContextStatus.AVAILABLE,
                                 value={"text": obj.text, "intent": obj.intent.intent.value, "topic": obj.intent.topic,
                                        "risk": obj.intent.risk.value, "notes": list(obj.sanitization_notes),
                                        **({"language": req.language} if req.language else {})},
                                 source="request:objective", trust=Trust.UNTRUSTED))

        dropped: list[str] = []
        # Mission 45 (TR04-06): for news only a note about the news itself counts, a shared category does not
        news = breaking_subject.look(self.db, scope.tenant_id, scope.brand_id or "", obj.intent.topic, correlation_id) \
            if obj.platform in PLANNING_PLATFORMS else None

        def mem_item(key: str, kinds: tuple[str, ...], tags: tuple[str, ...] = (), limit: int = 6,
                     topic: str | None = None) -> None:
            hindi = key == "topic_knowledge" and req.language == "hi"
            if news is not None and key == "topic_knowledge":
                tags, topic = (), obj.intent.topic
            asks = topic is not None or hindi  # Mission 44: the topic decides what is found; a tag alone is not needed
            rows_ = mem.knowledge(mp, scope.brand_id or "", kinds, () if asks else tags, KNOWLEDGE_READ if asks else limit)
            if key == "topic_knowledge":  # Mission 44: a piece is made from knowledge in its own language only
                rows_ = wording.keep(rows_, req.language)
            if asks:  # Mission 43: what is known about this topic first, not what was stored first
                near = semantic.look(self.db, self.settings, mp, scope.brand_id or "", obj.intent.topic, levels=("brand",)) \
                    if obj.intent.topic else None
                rows_ = about(rows_, obj.intent.topic, tags, near,
                              search.TOUCHES if hindi and news is None else search.GROUNDS)  # Hindi items carry no fitting tags
                voice = next((i.value["voice"] for i in items if i.key == brand_voice.KEY), None)
                if voice and key == "topic_knowledge":  # Mission 45: a fact the client asks for is not lost at the limit
                    rows_ = brand_voice.wanted_first(rows_, tuple(voice["focus"]))
                rows_ = rows_[:limit]
            kept = []
            for r in rows_:
                if _instruction_like(r["content"]):
                    dropped.append(str(r["item_id"]))
                    continue
                kept.append({"item_id": str(r["item_id"]), "kind": r["kind"], "title": r["title"],
                             "tags": list(r.get("tags") or []),
                             "content": r["content"], "source_ref": r["source_ref"], "version": r["version"]})
            if news is not None and key == "topic_knowledge":
                kept = [*(n for n in news.value["approved_news"] if not _instruction_like(n["content"])), *kept]
            items.append(ContextItem(key=key, status=ContextStatus.AVAILABLE if kept else ContextStatus.MISSING,
                                     value=kept or None, source="db:memory_items", trust=Trust.TRUSTED,
                                     ref_ids=tuple(k["item_id"] for k in kept)))

        mem_item("brand_guidelines", ("guideline", "tone"))
        # Mission 44: what a person approved for this brand's next pieces (ACTIVE Learning Center strategies). Its
        # writing guidance joins the brand's own guidelines; nothing changes for a brand without active learning.
        learned = active_learning.active(self.db, scope.tenant_id, scope.brand_id or "", req.language) \
            if obj.platform in PLANNING_PLATFORMS else None
        if learned is not None:
            tips = [g for g in learned["guidance"] if not _instruction_like(g["text"])
                    and wording.matches(g["text"], req.language)]
            dropped.extend(g["ref"] for g in learned["guidance"] if _instruction_like(g["text"]))
            g0 = items[-1]
            if tips:
                vals = list(g0.value or []) + [
                    {"item_id": f"{g['ref']}#{n}", "kind": "tone", "title": "approved learning", "tags": [],
                     "content": g["text"], "source_ref": g["ref"], "version": 1} for n, g in enumerate(tips, 1)]
                items[-1] = g0.model_copy(update={"status": ContextStatus.AVAILABLE, "value": vals,
                                                  "source": g0.source + "+db:learning_proposals",
                                                  "ref_ids": tuple(v["item_id"] for v in vals)})
            items.append(ContextItem(key="active_learning", status=ContextStatus.AVAILABLE,
                                     value={"records": learned["records"], "hook_style": learned["hook_style"],
                                            "guidance": tips}, source="db:learning_proposals", trust=Trust.TRUSTED,
                                     ref_ids=tuple(learned["source"])))
        mem_item("audience", ("audience",))
        if obj.platform in PLANNING_PLATFORMS or req.article is not None:  # Mission 45: what the client says about its content
            items = brand_voice.into_context(items, brand_voice.said(
                self.db, scope.tenant_id, scope.brand_id or "", platform=obj.platform, correlation_id=correlation_id, language=req.language,
                property_id=scope.property_id), req.language)
        if knowledge is None:  # a chaptered long-form video (W08) needs more grounded points than a post
            from brain_nexus.agents.central_brain.planner import LONGFORM_FORMATS

            mem_item("topic_knowledge", ("knowledge",), asked_tags(obj),
                     LONGFORM_KNOWLEDGE_LIMIT if obj.format in LONGFORM_FORMATS else 6, topic=obj.intent.topic)
        else:
            mem_item("topic_knowledge", ("knowledge",), tuple(knowledge.get("tags", ())), 40)
            prefer = list(knowledge.get("prefer_ids", ()))
            tk = items[-1]
            vals = list(tk.value or [])
            if prefer:  # the calendar entry's grounding items only, in the planned order
                vals = sorted((k for k in vals if k["item_id"] in prefer), key=lambda k: prefer.index(k["item_id"]))
            vals = vals[: int(knowledge.get("limit", 6))]
            items[-1] = tk.model_copy(update={"value": vals or None, "ref_ids": tuple(k["item_id"] for k in vals),
                                              "status": ContextStatus.AVAILABLE if vals else ContextStatus.MISSING})
        if news is not None:
            items.append(news)
        history = mem.content_history(mp, scope.brand_id or "", limit=20)
        items.append(ContextItem(key="content_history", status=ContextStatus.AVAILABLE,
                                 value=[{"item_id": str(h["item_id"]), "title": h["title"], "review": h["review"]}
                                        for h in history], source="db:memory_items", trust=Trust.TRUSTED,
                                 ref_ids=tuple(str(h["item_id"]) for h in history)))
        # Mission 40 recovery PA: the brand's Intelligence Hub research sample (untrusted data, rights from the
        # source's permission basis) when it has any; a brand without research keeps exactly the MISSING item.
        from brain_nexus.agents.central_brain.intelligence_hub import market_research_item, waiting_sources

        research, screened = market_research_item(self.db, scope.tenant_id, scope.brand_id)
        dropped.extend(f"research:{i}" for i in screened)
        items.append(research or ContextItem(key="market_research", status=ContextStatus.MISSING, value=None,
                                             source="none:no_authorized_research_source", trust=Trust.SYSTEM))
        if waiting := waiting_sources(self.db, scope.tenant_id, scope.brand_id):
            items.append(ContextItem(key="market_research_waiting", status=ContextStatus.AVAILABLE, value=waiting,
                                     source="db:research_sources (no answer whether AI may read them)", trust=Trust.SYSTEM))
        items.append(ContextItem(key="execution_constraints", status=ContextStatus.AVAILABLE,
                                 value={**limits, "format_limit_chars": SANDBOX_FORMAT_LIMITS.get(obj.platform, 1000),
                                        "live_publishing": False, "real_spend_cap": 0},
                                 source="config:central_brain_limits", trust=Trust.SYSTEM))
        items.append(ContextItem(key="available_capabilities", status=ContextStatus.AVAILABLE,
                                 value=workflow_capabilities, source="registry:pinned_snapshot", trust=Trust.SYSTEM))
        items.extend(extra_items)
        if self.memory_retrieval is not None and obj.platform in PLANNING_PLATFORMS:  # Batch 7 lane F
            ev = self.memory_retrieval.evidence(
                mp, scope.brand_id or "", topic=obj.intent.topic, keywords=obj.keywords,
                tags=asked_tags(obj), objective_text=obj.text,
                financial=obj.intent.domain.startswith("finance."), screen=_instruction_like)
            if ev is not None:
                dropped.extend(f"mem:{c}" for c in ev["screened_chunk_ids"])
                ev = {**ev, "items": wording.keep(ev["items"], req.language)}
                ev = breaking_subject.own_evidence(ev, obj.intent.topic) if news is not None else ev
                items.append(ContextItem(key="memory_evidence", status=ContextStatus.AVAILABLE, value=ev,
                                         source="db:memory_chunks+memory_embeddings", trust=Trust.UNTRUSTED,
                                         ref_ids=tuple(f"mem:{i['chunk_id']}" for i in ev["items"])))
        # --- Mission 41 Lane D (operator-approved beyond RC4): shared + client category knowledge ------------------
        if self.category_knowledge is not None and obj.platform in PLANNING_PLATFORMS:
            ck = self.category_knowledge.context_value(mp, scope.brand_id or "", topic=obj.intent.topic,
                                                       keywords=obj.keywords, objective_text=obj.text)
            if ck is not None:
                dropped.extend(ck["screened_ids"])
                ck = {**ck, "items": wording.keep(ck["items"], req.language)}
                items.append(ContextItem(key="category_knowledge", status=ContextStatus.AVAILABLE, value=ck,
                                         source="db:shared_knowledge_items+client_intelligence_items",
                                         trust=Trust.UNTRUSTED, ref_ids=tuple(i["item_ref"] for i in ck["items"])))
        # --- end Mission 41 Lane D --------------------------------------------------------------------------------
        if dropped:
            items.append(ContextItem(key="retrieval_quarantine", status=ContextStatus.NOT_AUTHORIZED,
                                     value={"dropped_item_ids": dropped, "reason": "instruction-like retrieved text"},
                                     source="policy.retrieved_text_is_data", trust=Trust.SYSTEM))
        missing = tuple(i.key for i in items if i.status is ContextStatus.MISSING)
        body = json.dumps([i.model_dump(mode="json") for i in items], sort_keys=True, separators=(",", ":"))
        return ExecutionContext(context_version=hashlib.sha256(body.encode("utf-8")).hexdigest(), scope=scope,
                                actor_id=p.actor_id, items=tuple(items), missing=missing, policies=POLICIES)


__all__ = ["ContextEngine", "ContextScopeError", "AuthError", "asked_tags", "topic_tags", "SANDBOX_FORMAT_LIMITS"]

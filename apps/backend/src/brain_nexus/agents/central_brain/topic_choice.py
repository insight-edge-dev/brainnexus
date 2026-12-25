"""Mission 43 (operator OP-08, OP-09, OP-15; beyond RC4; sandbox, pre-T00): the topic of a production run chosen from
stored knowledge, deterministically and with every reason recorded.

Opt-in per run (``topic_source = "knowledge"``); by default the requested topic is used exactly as before.

* Candidates are the titles of HUMAN-APPROVED knowledge the brand may read: shared and client items through the
  authorization-first composer (retrieved for the requested topic as theme) and the brand's own approved knowledge. An
  unreviewed or quarantined text never becomes a topic; a competitor's title is never used as the brand's topic (it
  still counts as demand).
* Score = weighted mean of the components that have data: relevance to the theme, freshness, demand (the opportunity
  score of its topics in the brand's category insights), novelty against the brand's history and fit with the ACTIVE,
  human-approved Learning Center strategy. A component without data is ``None`` and does not count.
* Excluded, with the reason: a topic the brand already planned (same words, or a near duplicate), a topic an approved
  strategy avoids, and a title the pipeline's cover cannot hold.
* No model decides here, and no learning changes itself: a strategy counts only after its human approval and activation.
"""

from __future__ import annotations

import hashlib
import re
import textwrap
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import ClientError
from brain_nexus.memory import category_insights, enrichment
from brain_nexus.memory.category_knowledge import FRESHNESS_SCORE, KnowledgeComposer
from brain_nexus.memory.embeddings import SyntheticHashingEmbedder, cosine_distance
from brain_nexus.publishing.calendar import topic_key

VERSION = "m43-topic-choice-v1"
WEIGHTS = {"relevance": 0.3, "freshness": 0.1, "demand": 0.25, "novelty": 0.15, "strategy": 0.2}
HISTORY_LIMIT = 300
SAME_TOPIC_OVERLAP = 0.75  # share of the shorter topic's words found in the other one
PURPOSE = "topic_selection"
_PART = re.compile(r"\s*\((?:part \d+|\d{4}-\d{2}-\d{2})\)\s*$", re.I)


def clean_topic(title: str | None) -> str:
    return re.sub(r"\s+", " ", _PART.sub("", title or "")).strip(" .:-")


def fits(topic: str, pipeline: str) -> bool:
    """The covers' own limits: a Shorts cover holds three lines of 16 characters, a W10 headline 60 characters."""
    if pipeline == "shorts":
        return len(textwrap.wrap(topic, 16, break_long_words=False)) <= 3 and max(map(len, topic.split()), default=0) <= 16
    if pipeline in ("static", "carousel"):
        return len(topic) <= 44
    return len(topic) <= 120


def same_topic(a: str, b: str) -> bool:
    """Same words in any order, or nearly all words of the shorter topic inside the other."""
    x, y = set(topic_key(a).split()), set(topic_key(b).split())
    if not x or not y:
        return a.strip().lower() == b.strip().lower()
    return x == y or (min(len(x), len(y)) >= 2 and len(x & y) / min(len(x), len(y)) >= SAME_TOPIC_OVERLAP)


def history(db: Any, tenant: str, brand: str, exclude_run: str | None = None) -> list[str]:
    """Topics this brand planned (calendar) or chose (production runs), newest first."""
    with db.scoped(tenant, brand) as conn:
        rows = [r[0] for r in conn.execute(text(
            "SELECT topic FROM content_calendar_entries WHERE tenant_id=:t AND brand_id=:b AND status <> 'CANCELLED'"
            " AND NOT test_run ORDER BY created_at DESC LIMIT :l"), {"t": tenant, "b": brand, "l": HISTORY_LIMIT})]
        rows += [r[0] for r in conn.execute(text(
            "SELECT result->'state'->>'selected_topic' FROM brain_executions WHERE tenant_id=:t AND brand_id=:b AND"
            " objective->>'kind' = 'production_run_b9c' AND result->'state'->>'selected_topic' IS NOT NULL"
            " AND NOT (objective ? 'test') AND (CAST(:x AS uuid) IS NULL OR execution_id <> CAST(:x AS uuid)) ORDER BY created_at DESC LIMIT :l"),
            {"t": tenant, "b": brand, "x": exclude_run, "l": HISTORY_LIMIT})]
    return list(dict.fromkeys(t for t in rows if t))


def active_strategy(db: Any, tenant: str, brand: str) -> dict[str, Any] | None:
    """The brand's ACTIVE strategies (human-approved versions; a payload that fails its hash is ignored)."""
    from brain_nexus.memory.learning_center import _sha

    with db.scoped(tenant, brand) as conn:
        rows = conn.execute(text(
            "SELECT proposal_id, version, payload, payload_sha256 FROM learning_proposals WHERE tenant_id=:t AND"
            " brand_id=:b AND scope_level='brand' AND kind='strategy' AND status='ACTIVE' ORDER BY target_key"),
            {"t": tenant, "b": brand}).mappings().all()
    mix: dict[str, float] = {}
    reinforce, avoid, used = [], [], []
    for r in rows:
        if _sha(r["payload"]) != r["payload_sha256"]:
            continue
        used.append(f"learning:brand:{r['proposal_id']}:v{r['version']}")
        for k, v in (r["payload"].get("topic_mix") or {}).items():
            if k != "other" and isinstance(v, int | float) and not isinstance(v, bool):
                mix[k] = max(mix.get(k, 0.0), float(v))
        prefs = r["payload"].get("topic_preferences") or {}
        reinforce += [str(x) for x in prefs.get("reinforce") or []]
        avoid += [str(x) for x in prefs.get("avoid") or []]
    return {"source": used, "mix": mix, "reinforce": reinforce, "avoid": avoid} if used else None


def _words(s: str) -> set[str]:
    return set(topic_key(s.replace("_", " ")).split())


def _strategy_fit(strategy: dict[str, Any] | None, topic: str, slugs: list[str]) -> tuple[float | None, bool]:
    if strategy is None:
        return None, False
    words = _words(topic) | {w for s in slugs for w in _words(s)}
    if any((w := _words(a)) and w <= words for a in strategy["avoid"]):
        return 0.0, True
    top = max(strategy["mix"].values(), default=0.0)
    share = max((v for k, v in strategy["mix"].items() if (w := _words(k)) and w <= words), default=0.0)
    named = any((w := _words(a)) and w <= words for a in strategy["reinforce"])
    return (1.0 if named else round(share / top, 4) if top else 0.0), False


def _brand_rows(memory: Any, p: Any, brand: str) -> list[dict[str, Any]]:
    try:
        rows = memory.knowledge(p, brand, ("knowledge",))
    except Exception:  # noqa: BLE001 - no readable brand knowledge = no brand candidates
        return []
    return [{"item_ref": str(r["item_id"]), "item_id": str(r["item_id"]), "level": "brand", "title": r.get("title"),
             "content": str(r.get("content") or ""), "topics": list(r.get("tags") or []), "freshness": "unknown",
             "provenance": {"source_label": r.get("source_ref"), "source_kind": "memory_items",
                            "permission_basis": "brand_owned"}, "synthetic": True} for r in rows]


def _competitor_items(db: Any, tenant: str, brand: str, refs: list[str]) -> set[str]:
    """Which of ``refs`` came from a source registered as a competitor."""
    from brain_nexus.core.clients import operator_tenant

    out: set[str] = set()
    for level, scope in (("shared", (operator_tenant(), None)), ("client", (tenant, brand))):
        ids = [r.rsplit(":", 1)[-1] for r in refs if r.startswith(f"kn:{level}:")]
        if not ids:
            continue
        with db.scoped(*scope) as conn:
            out |= {f"kn:{level}:{r[0]}" for r in conn.execute(text(
                f"SELECT i.item_id FROM {enrichment.ITEM_TABLE[level]} i JOIN knowledge_sources s ON s.source_id ="
                " i.source_id AND s.tenant_id = i.tenant_id WHERE i.item_id = ANY(CAST(:ids AS uuid[])) AND"
                " s.competitor_label IS NOT NULL"), {"ids": ids})}
    return out


def choose(db: Any, settings: Any, p: Any, tenant: str, brand: str, theme: str, pipeline: str, *,
           memory: Any = None, run_id: str | None = None, min_score: float = 0.0,
           now: datetime | None = None) -> dict[str, Any]:
    """The ranked candidates and the selected one (``selected`` is None when nothing qualifies, with the reason)."""
    now = now or datetime.now(timezone.utc)
    found = KnowledgeComposer(db, settings).compose(p, tenant, brand, theme, k=30, levels=("shared", "client"))
    items = [{**it, "freshness": it["provenance"]["freshness"]} for it in found["items"] if it["claim_support"]]
    items += _brand_rows(memory, p, brand) if memory is not None else []
    rivals = _competitor_items(db, tenant, brand, [it["item_ref"] for it in items])
    try:
        ins = category_insights.insights(db, p, tenant_id=tenant, brand_id=brand, now=now)
        demand = {o["topic"]: float(o["score"]) for o in ins["opportunities"]["opportunities"]}
        rising = {t["topic"] for t in ins["trends"]["topics"] if t["direction"] in ("rising", "new")}
    except ClientError:
        demand, rising = {}, set()
    past, strategy = history(db, tenant, brand, run_id), active_strategy(db, tenant, brand)
    emb = SyntheticHashingEmbedder()
    q = emb.vector(theme)
    past_vec = [(t, emb.vector(t)) for t in past]
    out: dict[str, dict[str, Any]] = {}
    for it in items:
        topic = clean_topic(it.get("title"))
        if len(topic) < 3 or topic_key(topic) in out:
            continue
        slugs = [str(s) for s in it.get("topics") or []]
        clash = next((t for t in past if same_topic(t, topic)), None)
        nearest = min((cosine_distance(emb.vector(topic), v) for _, v in past_vec), default=None)
        fit, avoided = _strategy_fit(strategy, topic, slugs)
        want = max((demand[s] for s in slugs if s in demand), default=None)
        if want is not None and rising & set(slugs):
            want = min(1.0, want + 0.1)
        rel = it["relevance"] if it["level"] != "brand" else 1.0 - cosine_distance(q, emb.vector(f"{topic}\n{it['content']}"))
        comp = {"relevance": round(max(0.0, min(1.0, float(rel))), 4), "freshness": FRESHNESS_SCORE[it["freshness"]]
                if it["freshness"] != "unknown" else None, "demand": round(want, 4) if want is not None else None,
                "novelty": None if nearest is None else round(max(0.0, min(1.0, nearest)), 4), "strategy": fit}
        have = {k: v for k, v in comp.items() if v is not None}
        score = round(sum(WEIGHTS[k] * v for k, v in have.items()) / sum(WEIGHTS[k] for k in have), 4)
        why = ("a competitor's title is never the brand's topic" if it["item_ref"] in rivals else
               f"already planned: '{clash}'" if clash else "an approved strategy avoids this topic" if avoided else
               f"too long for the {pipeline} cover" if not fits(topic, pipeline) else
               f"score below {min_score}" if score < min_score else None)
        out[topic_key(topic)] = {"topic": topic, "item_ref": it["item_ref"], "item_id": it["item_id"],
                                 "level": it["level"], "score": score, "components": comp, "excluded": why,
                                 "topics": slugs[:12], "provenance": it["provenance"],
                                 "synthetic": bool(it.get("synthetic", True)),
                                 "distance": round(1.0 - comp["relevance"], 4), "freshness": it["freshness"]}
    ranked = sorted(out.values(), key=lambda c: (c["excluded"] is not None, -c["score"], c["topic"], c["item_ref"]))
    pick = next((c for c in ranked if c["excluded"] is None), None)
    reason = (f"'{pick['topic']}' scored {pick['score']} from {pick['level']} knowledge "
              f"({', '.join(f'{k} {v}' for k, v in pick['components'].items() if v is not None)})" if pick else
              "no approved knowledge item qualifies as a topic" if ranked else
              "the brand may read no approved knowledge for this theme")
    return {"version": VERSION, "theme": theme, "selected": pick, "reason": reason, "candidates": ranked[:15],
            "candidates_total": len(ranked), "history_considered": len(past), "weights": WEIGHTS,
            "strategy_source": strategy["source"] if strategy else None,
            "query_sha256": hashlib.sha256(theme.encode("utf-8")).hexdigest(),
            "method": "deterministic scoring of approved knowledge (no model)"}


def record_choice(db: Any, tenant: str, brand: str, execution_id: str, choice: dict[str, Any]) -> int:
    """The chosen item is ``cited``, the other scored candidates ``provided`` (append-only knowledge references)."""
    from brain_nexus.agents.central_brain import category_knowledge as ck

    rows = []
    for c in choice["candidates"]:
        prov = c["provenance"]
        rows.append({"step_id": "topic_selection", "usage": "cited" if c is choice["selected"] else "provided",
                     "purpose": PURPOSE, "level": c["level"], "item_ref": c["item_ref"], "item_id": c["item_id"],
                     "title": c["topic"], "node_id": prov.get("node_id"), "node_path": prov.get("node_path"),
                     "source_label": prov.get("source_label"), "source_kind": prov.get("source_kind"),
                     "permission_basis": prov.get("permission_basis"), "freshness": c["freshness"],
                     "claim_support": True, "synthetic": c["synthetic"], "score": c["score"],
                     "distance": c["distance"], "query_sha256": choice["query_sha256"]})
    return ck.record(db, tenant, brand, execution_id, rows)


__all__ = ["VERSION", "WEIGHTS", "active_strategy", "choose", "clean_topic", "fits", "history", "record_choice",
           "same_topic"]

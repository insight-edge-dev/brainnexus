"""Mission 45 (operator-approved beyond RC4; sandbox, pre-T00): the one way to ask for knowledge.

Pages, the Playground and every agent call ``find_knowledge``. It adds nothing to who may read what: the authorization
comes first and lives in ``KnowledgeComposer.compose`` and the row policies. Here are the rest of a usable answer: each hit
with its source, version, trust, age and the reason it was found, no text twice, and no more text than was asked for.
Nothing is cached, so an archived, replaced, deleted, expired or withdrawn entry is gone with the next question.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import format_utc
from brain_nexus.memory.category_knowledge import LEVELS, KnowledgeComposer, _ts

WHERE = {"shared": "shared knowledge of the platform", "client": "knowledge of the client", "brand": "notes of the brand"}
REVIEW = {"approved": "approved", "APPROVED": "approved", "rejected": "not approved", "unreviewed": "not reviewed yet"}
MAX_BUDGET = 60_000


def _why(it: dict[str, Any]) -> str:
    if it.get("always"):
        return f"The guide of {it['provenance']['node_path']} goes along with every question in this subject area. Version {it['version']}, approved."
    words = it.get("found_by") or []
    if words:
        out = "It speaks about " + ", ".join(words[:4])
        out += " and is close in meaning." if it.get("meaning") else "."
    elif it.get("meaning"):
        out = "It is close in meaning to the question."
    else:
        out = "It belongs to the area; none of the words of the question was found in it."
    prov = it["provenance"]
    place = "knowledge of this brand alone" if it["level"] == "client" and it.get("brand_only") else WHERE[it["level"]]
    facts = [place[0].upper() + place[1:]]
    if it.get("version"):
        facts.append(f"version {it['version']}")
    if it["age_days"] is not None:
        facts.append("from today" if it["age_days"] == 0 else f"{it['age_days']} day{'s' if it['age_days'] != 1 else ''} old")
    if (state := REVIEW.get(str(prov.get("review_state")))) is not None:
        facts.append(state)
    return f"{out} {', '.join(facts)}."


def find_knowledge(db: Any, settings: Any, p: Principal, tenant_id: str, brand_id: str, question: str, *,
                   node_id: str | None = None, agent_role: str | None = None, levels: Sequence[str] = LEVELS,
                   min_trust: str | None = None, max_age_days: int | None = None, k: int = 8, char_budget: int = 12_000,
                   clock: Any = None, approved_only: bool = False) -> dict[str, Any]:
    """The answer of ``KnowledgeComposer.compose`` with, per hit, ``age_days``, ``valid_until``, ``why``, ``retrieved_at``."""
    now: datetime = (clock or (lambda: datetime.now(timezone.utc)))()
    budget = max(200, min(int(char_budget), MAX_BUDGET))
    composer = KnowledgeComposer(db, settings, clock=lambda: now)
    out = composer.compose(p, tenant_id, brand_id, question, k=k, levels=tuple(levels), agent_role=agent_role, node_id=node_id,
                           min_trust=min_trust, max_age_days=max_age_days, approved_only=approved_only)
    seen: list[tuple[str, bool]] = []
    kept, used, left = [], 0, {**out["left_out"], "duplicate": 0, "budget": 0}
    for it in sorted(out["items"], key=lambda x: not x.get("always")):  # a guide is never cut by the size limit
        same = re.sub(r"\W+", " ", it["content"].lower()).strip()
        proves = it["usage"] == "claim_support"
        if any(same in s and (p_ or not proves) for s, p_ in seen):  # the same words or a part of them, in an entry that proves as much
            left["duplicate"] += 1
            continue
        size = len(it["content"]) + len(it["title"] or "")
        if used + size > budget:
            left["budget"] += 1
            continue
        seen.append((same, proves))
        used += size
        prov = it["provenance"]
        at = _ts(prov["published_at"]) or _ts(prov["collected_at"])
        it.update(age_days=max(0, (now - at).days) if at else None, valid_until=prov["expires_at"], retrieved_at=format_utc(now))
        it["why"] = _why(it)
        kept.append(it)
    kept.sort(key=lambda x: bool(x.get("always")))
    return {**out, "items": kept, "left_out": left, "used_chars": used, "retrieved_at": format_utc(now),
            "filters": {"node_id": node_id, "agent_role": agent_role, "levels": list(levels), "min_trust": min_trust,
                        "max_age_days": max_age_days, "k": k, "char_budget": budget}}


__all__ = ["find_knowledge"]

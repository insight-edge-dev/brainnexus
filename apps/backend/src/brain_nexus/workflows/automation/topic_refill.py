"""Suggestions when the topic queue of an automation runs low (Mission 48, B-18; PROPOSED beyond RC4; sandbox, pre-T00).

A person sets, for one automation, below how many approved subjects the program looks for new ones and how many it should then have in all. After every start
(also one that found nothing) the program counts. Below the level it takes subjects from the approved notes AI may read, exactly as a run with "the
brand's approved knowledge" would choose them (``topic_choice.choose``), and puts them into the queue with the reason and the note each rests on. They wait for a
person: nothing is approved, ordered or published here. Suggestions that wait already count, so an unanswered queue is not filled further.

What people are told (in-app notices, at most one of each kind per automation and day): new suggestions wait; the queue is low and nothing new was found, and
why; a planned start found no approved subject.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.clients import ClientError
from brain_nexus.workflows.automation import topic_queue as TQ

MOST_NEW, MOST_LOOKS = 25, 6  # suggestions of one go, and how often the notes are searched for them
SAYS = {"relevance": "it fits what this automation is about", "demand": "people ask about it", "novelty": "nothing similar was planned", "strategy": "the approved strategy wants it",
        "performance": "similar pieces did well", "calendar": "an approved event or season is near", "search_words": "it holds an approved search word", "freshness": "the note is recent"}


def _wants(conn: Connection, tenant: str, brand: str, defn: dict[str, Any]) -> dict[str, Any] | None:
    """What the automation takes from the queue: kind of piece, language and the properties of its accounts. ``None``: it takes nothing from there."""
    from brain_nexus.agents.central_brain.brand_voice import language_of
    from brain_nexus.workflows.automation.definition import FORMAT_PIPELINE
    from brain_nexus.workflows.automation.store import AutomationStore

    s = defn.get("settings") or {}
    pipeline = FORMAT_PIPELINE.get(str(s.get("content_format")))
    if pipeline is None or s.get("topic_source") == "knowledge" or not (s.get("topic_source") == "queue" or s.get("topic_rotation")):
        return None
    accounts = sorted(AutomationStore._defn_accounts(defn))
    props = list(conn.execute(text("SELECT DISTINCT property_id FROM social_accounts WHERE tenant_id=:t AND brand_id=:b AND account_id = ANY(:a) AND property_id IS NOT NULL"),
                              {"t": tenant, "b": brand, "a": accounts}).scalars()) if accounts else []
    return {"pipeline": pipeline, "language": TQ.language_tag(s.get("language") or language_of(conn, tenant, brand)), "properties": props or None,
            "bound": s.get("topic_source") != "queue"}


def _suggested(conn: Connection, tenant: str, brand: str, aid: str, bound: bool) -> int:
    return int(conn.execute(text("SELECT count(*) FROM topic_queue WHERE tenant_id=:t AND brand_id=:b AND state='proposed' AND (automation_id=:a"
                                 + ("" if bound else " OR automation_id IS NULL") + ")"), {"t": tenant, "b": brand, "a": uuid.UUID(aid)}).scalar_one())


def left(conn: Connection, tenant: str, brand: str, aid: str, defn: dict[str, Any]) -> dict[str, Any] | None:
    """How many subjects the automation can still make: the approved ones of the queue and, with a list, those of the list that are not planned."""
    w = _wants(conn, tenant, brand, defn)
    if w is None:
        return None
    subjects = {r["topic_key"] for r in TQ.waiting_line(conn, tenant, brand, aid, **w)}
    listed = [" ".join(str(x).split()) for x in (defn.get("settings") or {}).get("topic_rotation") or []]
    if listed:
        out, planned = TQ.struck(conn, tenant, brand, aid), TQ.There(conn, tenant, brand).planned(w["pipeline"])
        subjects |= {k for x in listed if (k := TQ._key(x)) not in out and planned.same_as(x) is None}
    return {"source": "list" if w["bound"] else "queue", "left": len(subjects), "held_back": 0, "suggested": _suggested(conn, tenant, brand, aid, w["bound"])}


def _why(c: dict[str, Any], theme: str) -> str:
    good = [SAYS[k] for k in ("calendar", "search_words", "demand", "strategy", "performance", "relevance", "novelty", "freshness")
            if (v := c["components"].get(k)) is not None and v >= 0.5]
    return f"An approved note is about this. The program chose it because {', '.join(good[:3]) or 'nothing else is left in the notes'}. It looked for: {theme}."[:1000]


def _themes(conn: Connection, tenant: str, brand: str, name: str, defn: dict[str, Any]) -> list[str]:
    s = defn.get("settings") or {}
    niches = conn.execute(text("SELECT n.name FROM brand_niche_selections x JOIN taxonomy_nodes n ON n.node_id = x.node_id WHERE x.tenant_id=:t AND x.brand_id=:b"
                               " AND x.status='active' ORDER BY x.is_primary DESC, n.name LIMIT 3"), {"t": tenant, "b": brand}).scalars().all()
    return [t for t in dict.fromkeys(str(x).strip() for x in (s.get("topic_hint"), *(s.get("content_categories") or [])[:3], *niches, name) if x) if len(t) >= 3]


def _search(db: Any, settings: Any, tenant: str, brand: str, w: dict[str, Any], themes: list[str], known: list[str], need: int) -> tuple[list[dict[str, Any]], str]:
    """Up to ``need`` new subjects from the notes, and why there are not more."""
    from brain_nexus.agents.central_brain import topic_choice
    from brain_nexus.memory.brand_memory import BrandMemory
    from brain_nexus.workflows.automation.runner_identity import runner_principal

    p, found, reason = runner_principal(tenant, brand, "topic-refill"), [], ""
    known, asked, looks = list(known), list(themes), 0
    more = False
    while asked and len(found) < need and looks < MOST_LOOKS:
        theme, looks = asked.pop(0), looks + 1
        try:
            got = topic_choice.choose(db, settings, p, tenant, brand, theme, w["pipeline"], memory=BrandMemory(db), language=w["language"], known=known, most=1000)
        except ClientError as e:
            reason = e.message
            continue
        reason = got["reason"] if got["selected"] is None else reason
        same = topic_choice.Subjects()
        for c in got["candidates"]:
            if c["excluded"] is not None or len(found) >= need or same.same_as(c["topic"]) is not None:
                continue
            same.add(c["topic"])
            known.append(c["topic"])
            ref = c["item_ref"] if ":" in c["item_ref"] else f"kn:brand:{c['item_ref']}"
            plans = [{"ref": x["ref"], "title": x["title"], "says": x["says"]} for x in c["plans"][:3]]
            found.append({"subject": c["topic"], "reason": _why(c, theme), "references": [
                {"ref": ref, "title": c["topic"], "source_label": (c["provenance"] or {}).get("source_label")}, *plans],
                "detail": {"score": c["score"], "components": c["components"], "chosen_by": topic_choice.VERSION}})
        if not asked and not more and len(found) < need:  # the notes hold more than one search returns: ask with the subjects that are open
            more, there = True, topic_choice.Subjects(known)
            asked = [t for t in topic_choice.open_titles(db, tenant, brand, w["pipeline"], w["language"]) if there.same_as(t) is None]
    return found, reason


def refill(db: Any, settings: Any, tenant: str, brand: str, aid: str, *, asked_by: str | None = None, empty: bool = False) -> dict[str, Any]:
    """Look after the queue of one automation. ``asked_by``: a person wants suggestions now, whatever the level says."""
    from brain_nexus.core.notifications import notify

    today = datetime.now(timezone.utc).date().isoformat()
    with db.scoped(tenant, brand) as conn:
        a = conn.execute(text("SELECT a.name, a.topic_level, a.topic_level_to, v.definition FROM automations a JOIN automation_versions v ON v.automation_id=a.automation_id"
                              " AND v.version=coalesce(a.approved_version, a.latest_version) WHERE a.tenant_id=:t AND a.brand_id=:b AND a.automation_id=:a AND a.status <> 'archived'"),
                         {"t": tenant, "b": brand, "a": uuid.UUID(aid)}).mappings().first()
        if a is None:
            raise ClientError(404, "NOT_FOUND", "automation not found")
        w = _wants(conn, tenant, brand, a["definition"])
        if w is None:
            raise ClientError(409, "NO_TOPIC_QUEUE", "This automation does not take its subjects from the topic queue. Choose \u201cThe approved subjects of the topic queue\u201d in its settings first.")
        TQ.tidy(conn, tenant, brand)
        ready, waiting = len(TQ.waiting_line(conn, tenant, brand, aid, **w)), _suggested(conn, tenant, brand, aid, w["bound"])
        level, up_to = a["topic_level"], a["topic_level_to"]
        if empty:
            notify(conn, tenant, "topics.empty", "warning", f"\"{a['name']}\" had no approved subject", TQ.why_none(conn, tenant, brand, aid)[:1].upper()
                   + TQ.why_none(conn, tenant, brand, aid)[1:] + ". Nothing was started. The next planned time takes the first subject that is approved by then.",
                   "automation", aid, brand, dedup_key=f"topics-empty:{aid}:{today}")
        out: dict[str, Any] = {"automation_id": aid, "ready": ready, "waiting": waiting, "level": level, "level_to": up_to, "added": [], "refused": [], "reason": None}
        if asked_by is None and (level is None or ready >= level):
            return out
        need = min(MOST_NEW, max(0, (up_to or 10) - ready - waiting) if asked_by is None or level is not None else 10)
        known, themes = TQ.There(conn, tenant, brand).all_known(w["language"], w["pipeline"]), _themes(conn, tenant, brand, a["name"], a["definition"])
    if need:
        found, why = _search(db, settings, tenant, brand, w, themes, known, need)
        res = TQ.propose(db, tenant, brand, found, "knowledge", asked_by=asked_by, automation_id=aid, pipeline=w["pipeline"], language=w["language"], settings=settings) if found \
            else {"added": [], "refused": []}
        out |= {**res, "waiting": waiting + len(res["added"])}
        if len(res["added"]) < need:
            out["reason"] = why or "The approved notes hold no further subject that is not planned, made or in the queue already."
    else:
        out["reason"] = f"{waiting} {'suggestion waits' if waiting == 1 else 'suggestions wait'} for a decision already."
    if level is not None and ready < level and not out["added"]:  # new suggestions have their own notice
        with db.scoped(tenant, brand) as conn:
            notify(conn, tenant, "topics.low", "warning", f"\"{a['name']}\" has {ready} approved {'subject' if ready == 1 else 'subjects'} left",
                   f"You wanted to know below {level}. {out['reason'] or ''}".strip(), "automation", aid, brand, dedup_key=f"topics-low:{aid}:{today}")
    return out


def after_start(db: Any, settings: Any, tenant: str, brand: str, aid: str, *, empty: bool = False) -> dict[str, Any] | None:
    try:
        return refill(db, settings, tenant, brand, aid, empty=empty)
    except ClientError as e:
        if e.code == "NO_TOPIC_QUEUE":
            return None
        raise


__all__ = ["after_start", "left", "refill"]

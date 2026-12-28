"""Where subjects for new pieces come from, and what an opportunity says about itself (Mission 45, TR01-02).

Twenty engines look for subjects, in four families. They are ways of looking, not twenty agents. This list says of each one what
it looks at and where this application gets that from; an engine without a source is on the list too and says so.

An opportunity says how sure it is, which checks it passed, and what to do with it:

* ``act``: every check passed and it holds now;
* ``prepare``: it is for later, or a check still needs a person;
* ``observe``: a check failed, mostly because too little supports it.

The score decides only the order. It is never asked here, so a high score cannot carry an opportunity over a failed check.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import BrainModel
from brain_nexus.agents.central_brain.research_history import no_ai, places_of

Family = Literal["demand", "audience", "compounding", "conversion"]
Decision = Literal["act", "prepare", "observe"]
Outcome = Literal["passed", "open", "failed"]


@dataclass(frozen=True)
class Engine:
    key: str
    family: Family
    name: str
    meaning: str
    source: str | None  # what it reads today; None: nothing is connected


_OBSERVED = "observations two places confirm"
ENGINES: tuple[Engine, ...] = (
    Engine("evergreen", "demand", "Lasting questions", "what people want to know all year", "the approved knowledge of the brand"),
    Engine("daily", "demand", "Today", "what is current for a day or two", _OBSERVED),
    Engine("weekly", "demand", "This week", "what is current for some days", _OBSERVED),
    Engine("monthly", "demand", "This month", "what is current for some weeks", _OBSERVED),
    Engine("seasonal", "demand", "Seasons and dates", "what comes back every year or is known in advance", _OBSERVED),
    Engine("emerging", "demand", "New interest", "what somebody noticed for the first time", "hints a person enters for a plan"),
    Engine("overlap", "audience", "Neighbouring audiences", "what the audience also cares about", None),
    Engine("general_interest", "audience", "Useful for many", "what helps people who do not know the brand", "wishes a person enters for a plan"),
    Engine("content_gaps", "audience", "Gaps", "what others cover and the brand does not", "collected market research"),
    Engine("audience_questions", "audience", "Questions of the audience", "what people ask", "questions a person enters, for a plan or as an observation"),
    Engine("competitors", "audience", "Other channels", "what other channels publish about", "collected market research"),
    Engine("recommendations", "compounding", "Being recommended", "which pieces platforms show to new people", None),
    Engine("authority", "compounding", "Being quoted", "who names or links the brand", None),
    Engine("revival", "compounding", "Older pieces", "which older pieces are worth renewing", None),
    Engine("referrals", "compounding", "Passed on by people", "what people send to others by themselves", None),
    Engine("circulation", "compounding", "From one platform to the next", "what does well in one place and fits another", None),
    Engine("intent", "conversion", "Close to a decision", "what people look for before they decide", None),
    Engine("next_step", "conversion", "The next step", "which invitation at the end people follow", None),
    Engine("brand_fit", "conversion", "Fitting offer", "which subject fits which offer of the brand", None),
    Engine("results", "conversion", "What brought results", "after which pieces people became customers", None),
)
BY_KEY = {e.key: e for e in ENGINES}
_OF_STREAM = {"evergreen": "evergreen", "breaking_trends": "daily", "weekly_trends": "weekly", "monthly_trends": "monthly", "seasonal": "seasonal",
              "predictive": "seasonal", "underserved_questions": "audience_questions", "general_mass": "general_interest"}
_OF_NOTE = {"audience_question": "audience_questions", "topic_request": "general_interest", "trend_note": "emerging"}


class Gate(BrainModel):
    name: Literal["evidence", "current", "wording", "rights", "repeat", "rules"]
    outcome: Outcome
    why: str


class Observed(BrainModel):
    """A subject that was seen and is only watched: what is missing stands in its checks."""

    topic: str
    engine: str
    confidence: float
    decision: Literal["observe"] = "observe"
    gates: tuple[Gate, ...]
    synthetic: bool = False


def of_stream(stream: str | None) -> str | None:
    return _OF_STREAM.get(stream or "")


def of_note(kind: str | None) -> str:
    """The engine behind a subject of a plan; without a note it came out of the brand's own knowledge."""
    return _OF_NOTE.get(kind or "", "evergreen")


def decide(gates: tuple[Gate, ...], *, later: bool = False) -> Decision:
    if not gates or any(g.outcome == "failed" for g in gates):
        return "observe"
    return "prepare" if later or any(g.outcome == "open" for g in gates) else "act"


def rules_gate(needs_person: bool) -> Gate:
    return Gate(name="rules", outcome="open", why="A qualified person checks it before anything is published.") if needs_person else Gate(
        name="rules", outcome="passed", why="No special rules are known for this subject.")


MARKET_MIN = 3  # so many pieces of others about one subject are more than chance
_SHARED_ENDING = frozenset({"ac", "co", "com", "edu", "gov", "net", "nic", "org", "res"})  # before a country: example.co.in


def site(url: str | None) -> str | None:
    """The website behind an address, without its parts: news.example.org and www.example.org are one publisher."""
    try:
        host = (urlsplit(url or "").hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    parts = host.split(".")
    return ".".join(parts[-3 if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in _SHARED_ENDING else -2:]) or None


def voices(marks: Iterable[Iterable[str]]) -> int:
    """How many independent ones say it. ``marks``: for each what tells who is behind it (its website, its words); two that share
    one mark are one, also through a third."""
    groups: list[set[str]] = []
    for m in marks:
        same = [g for g in groups if g & set(m)]
        groups = [g for g in groups if g not in same] + [set(m).union(*same)]
    return len(groups)


@dataclass(frozen=True)
class NewsBasis:
    """What a subject rests on when it was seen in current news (Mission 46): two independent publishers, or the official source."""

    pieces: int  # those AI may read
    voices: int
    official: bool
    held: int  # nobody said that AI may read them, or somebody said no
    names: tuple[str, ...] = ()

    @property
    def counts(self) -> bool:
        return self.pieces >= MARKET_MIN and (self.voices >= 2 or self.official)


def market_gates(pieces: int, age_days: float, window_days: int, news: NewsBasis | None = None) -> tuple[Gate, ...]:
    """The checks of a subject found in what others publish."""
    if news is not None:
        pieces = news.pieces
    if news is None or pieces < MARKET_MIN:
        why = f"{pieces} pieces of others are about it." if pieces >= MARKET_MIN else f"Only {pieces} of {MARKET_MIN} needed pieces are about it."
    else:
        why = (f"{pieces} pieces of others are about it, seen at {', '.join(news.names)}." if news.counts else
               f"All {pieces} pieces come from one publisher ({', '.join(news.names)}) or say the same words. A second independent one is needed, or the official source.")
    if news is not None and news.held and not news.counts:
        return (Gate(name="evidence", outcome="failed", why=why),
                Gate(name="rights", outcome="failed", why="AI may not read where this was seen, or nobody said that it may."))
    return (
        Gate(name="evidence", outcome="passed" if (pieces >= MARKET_MIN if news is None else news.counts) else "failed", why=why),
        Gate(name="current", outcome="passed" if age_days <= window_days else "failed", why=f"The newest is {age_days:.0f} days old."),
        Gate(name="rights", outcome="passed", why="It only shows the subject. Nothing of the others is copied."),
        Gate(name="rules", outcome="open", why="Approved knowledge about it is needed before a piece can be made."))


def recent(db: Any, tenant: str, brand: str, days: int = 30) -> list[dict[str, Any]]:
    """The finished searches and plans of one brand, the newest first. What a person refused is not among them."""
    with db.scoped(tenant, brand) as conn:
        return [dict(r) for r in conn.execute(text(
            "SELECT e.execution_id, e.spec_workflow_id, e.result FROM brain_executions e LEFT JOIN approvals a ON a.approval_id = e.approval_id"
            " WHERE e.tenant_id = :t AND e.brand_id = :b AND e.spec_workflow_id IN ('W03', 'W05') AND e.result IS NOT NULL"
            " AND coalesce(a.decision, '') <> 'REJECTED' AND e.created_at > now() - make_interval(days => :d)"
            " ORDER BY e.created_at DESC LIMIT 100"), {"t": tenant, "b": brand, "d": days}).mappings()]


def view(rows: list[dict[str, Any]], market: list[dict[str, Any]], now: str) -> dict[str, Any]:
    """``rows``: see ``recent``; ``market``: the subjects of the collected market research. Every engine with what it found, and
    every opportunity once, the newest entry of each."""
    items: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        res, plan = r["result"] or {}, r["spec_workflow_id"] == "W05"
        noted = {} if plan else {c.get("signal_id"): c for c in res.get("candidates") or []}
        for o in (*(res.get("opportunities") or []), *(res.get("observed") or [])):
            if o.get("confidence") is None or not o.get("engine") or (o.get("expires_at") or now) < now:
                continue  # stored before an opportunity said this about itself, or it ran out
            c, decision, gates = noted.get(o.get("signal_id")), o["decision"], o["gates"]
            if c is not None and no_ai(r, places_of(o, c)) is not None:
                decision, gates = "observe", [*gates, {"name": "rights", "outcome": "failed", "why": "AI may not read where this was seen, or nobody said that it may."}]
            items.setdefault((o["engine"], o["topic"].strip().lower()), {
                "topic": o["topic"], "engine": o["engine"], "engine_name": BY_KEY[o["engine"]].name, "confidence": o["confidence"],
                "decision": decision, "gates": gates, "found_by": "plan" if plan else "observation", "run_id": str(r["execution_id"]),
                "expires_at": o.get("expires_at"), "practice": bool(o.get("synthetic"))})
    for o in market:
        items.setdefault((o["engine"], o["label"].strip().lower()), {
            "topic": o["label"], "engine": o["engine"], "engine_name": BY_KEY[o["engine"]].name, "confidence": o["confidence"], "decision": o["decision"],
            "gates": o["gates"], "found_by": "market", "run_id": None, "expires_at": None, "practice": bool(o["synthetic"])})
    order = {"act": 0, "prepare": 1, "observe": 2}
    found = sorted(items.values(), key=lambda x: (order[x["decision"]], -x["confidence"], x["topic"]))
    return {"engines": [{"key": e.key, "family": e.family, "name": e.name, "meaning": e.meaning, "source": e.source,
                         "found": sum(1 for x in found if x["engine"] == e.key)} for e in ENGINES], "items": found}


__all__ = ["BY_KEY", "ENGINES", "Decision", "Engine", "Gate", "NewsBasis", "Observed", "decide", "market_gates", "of_note", "of_stream", "recent", "rules_gate", "site", "view", "voices"]

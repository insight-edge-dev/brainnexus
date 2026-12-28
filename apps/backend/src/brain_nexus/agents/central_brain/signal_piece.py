"""A piece made from one approved observation (Mission 45, abilities C012 and C097; the steps of roles A32 and A06).

An observation counts after two sources and a second person (W03). Until now it only steered which subject comes next. Here a
person makes a piece of it:

* news, or something planned for a date, becomes a short text update for the channel. What was approved is the one statement the
  update may report beside the approved knowledge. It is true until its end date: after that the update can be neither made nor
  approved, and an approval given before stops counting.
* a question people ask becomes a piece that answers it. The question is no proof of anything: every statement still needs
  approved knowledge. Nobody who asked is named: an entry with a mail address, a phone or a card number is refused.

AI reads what a piece is made from. So a person must have said that it may, for every place the observation rests on (TR15-01); an
entry from before that question is not used until it is entered again with the answer.

Nothing here approves, orders or publishes. Practice entries and calls to buy or sell never become a piece.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.agents.central_brain import wording
from brain_nexus.agents.central_brain.research_history import approved_runs, no_ai, places_of
from brain_nexus.agents.central_brain.trade_calls import is_trade_call

Make = Literal["update", "answer"]
MAKES: dict[str, Make] = {"news_event": "update", "scheduled_release": "update", "community_question": "answer"}
KEY = "signal:"  # the key of a content request that came from an observation: signal:<run>:<signal>:<how often>
ENDED = "SIGNAL_RAN_OUT"
TAKEN_BACK, NOT_APPROVED = "NEWS_TAKEN_BACK", "NEWS_NOT_APPROVED"  # why a finished piece may not go out
AI_MAY_NOT = {"unknown": "SIGNAL_NO_AI_ANSWER", "refused": "SIGNAL_AI_REFUSED"}
_NO = {
    "SIGNAL_NOT_FOUND": "This observation was not found among the approved ones of the brand.",
    "SIGNAL_PRACTICE": "This is a practice entry. Nothing is made of it.",
    "SIGNAL_NO_PIECE": "This observation only helps to choose the next subject. No piece is made of it directly.",
    "SIGNAL_TRADE_CALL": "This is a call to buy or sell. Nothing is made of it.",
    "SIGNAL_PERSONAL": "This entry names a person's mail address, phone or card number. Enter the question again without it.",
    "SIGNAL_NO_AI_ANSWER": "Nobody recorded that AI may read where this was seen, so nothing is made of it. Enter it again with that answer and have it approved.",
    "SIGNAL_AI_REFUSED": "AI may not read a place where this was seen, so nothing is made of it.",
}


class SignalRef(BaseModel):
    """Which approved observation a piece is made from. What it says is read from the stored run, never from the caller."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)
    run_id: uuid.UUID
    signal_id: str = Field(min_length=1, max_length=80)


class SignalRefused(Exception):
    def __init__(self, code: str, message: str | None = None):
        super().__init__(message or _NO[code])
        self.code, self.message = code, message or _NO[code]


def now_z() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def day(at: str) -> str:
    t = datetime.fromisoformat(at.replace("Z", "+00:00"))
    return f"{t.day} {t:%B %Y, %H:%M} UTC"


def _personal(*said: str) -> bool:
    from brain_nexus.memory.feed_work import personal

    return bool(personal("\n".join(said)))


def of_run(run: dict[str, Any]) -> list[dict[str, Any]]:
    """The verified observations of one approved run, in the form a piece is made from; ``why_not``: none is made of it."""
    res, out = run["result"] or {}, []
    seen = {c.get("signal_id"): c for c in res.get("candidates") or []}
    for o in res.get("opportunities") or []:  # only what two sources confirmed is there
        c = seen.get(o.get("signal_id"))
        if c is None:
            continue
        places, practice = places_of(o, c), bool(o.get("synthetic") or c.get("synthetic"))
        held = no_ai(run, places)
        make = MAKES.get(str(c.get("kind")))
        why = ("SIGNAL_TRADE_CALL" if is_trade_call(c["topic"], c.get("claim")) else "SIGNAL_NO_PIECE" if make is None else
               "SIGNAL_PRACTICE" if practice else "SIGNAL_PERSONAL" if _personal(c["topic"], c["claim"]) else AI_MAY_NOT.get(held or ""))
        out.append({"run_id": str(run["execution_id"]), "signal_id": str(o["signal_id"]), "kind": str(c["kind"]), "make": make,
                    "topic": str(c["topic"]), "claim": str(c["claim"]), "seen_by": sorted(places), "observed_at": c["observed_at"],
                    "expires_at": o["expires_at"], "practice": practice, "code": why})
    return out


def usable(sig: dict[str, Any], now: str) -> None:
    if sig["code"]:
        raise SignalRefused(sig["code"])
    if sig["expires_at"] <= now:
        raise SignalRefused(ENDED, f"This ran out on {day(sig['expires_at'])}. Enter what is true now and have it approved again.")


def find(db: Any, tenant: str, brand: str, ref: SignalRef) -> dict[str, Any]:
    """The approved observation, whether it still holds or not. Another brand's, or one nobody approved, is not found."""
    for run in approved_runs(db, tenant, brand, "W03", str(ref.run_id)):
        for s in of_run(run):
            if s["signal_id"] == ref.signal_id:
                return s
    raise SignalRefused("SIGNAL_NOT_FOUND")


def for_run(db: Any, tenant: str, brand: str, ref: SignalRef) -> dict[str, Any]:
    """What the production run keeps of it. Refused when it does not hold (any more)."""
    s = find(db, tenant, brand, ref)
    usable(s, now_z())
    return {k: s[k] for k in ("run_id", "signal_id", "make", "topic", "claim", "seen_by", "observed_at", "expires_at")}


def item_ref(s: dict[str, Any]) -> str:
    return f"signal:{s['run_id']}:{s['signal_id']}"


def fact(s: dict[str, Any] | None) -> list[dict[str, str]]:
    """The approved statement of a news update as one entry the words may rest on. A question proves nothing and gives none."""
    if not s or s["make"] != "update":
        return []
    return [{"item_id": item_ref(s), "text": s["claim"], "source_ref": f"approved news, seen at {', '.join(s['seen_by'])}"[:500], "store": "other"}]


def reference(s: dict[str, Any]) -> dict[str, Any]:
    """The same as a source of the piece, so that its page names it."""
    news = s["make"] == "update"
    return {"step_id": "topic_selection", "usage": "cited" if news else "provided", "purpose": "approved_signal", "level": "brand",
            "item_ref": item_ref(s), "item_id": s["run_id"], "title": s["topic"],
            "source_label": f"{'approved news' if news else 'a question people ask'}: {', '.join(s['seen_by'])}"[:200],
            "source_kind": "research_signal", "permission_basis": "brand_owned", "claim_support": news, "synthetic": False}


def ended(objective: dict[str, Any] | None, now: str | None = None) -> str | None:
    """Why a finished piece may not go out any more: the news it reports ran out."""
    s = (objective or {}).get("from_signal")
    if not isinstance(s, dict) or s.get("make") != "update" or str(s.get("expires_at")) > (now or now_z()):
        return None
    return f"The news this piece reports ran out on {day(s['expires_at'])}."


def unapproved(conn: Any, tenant: str, brand: str, objective: dict[str, Any] | None) -> tuple[str, str] | None:
    """The code and the sentence when the news a piece reports is no approved statement: its approval was taken back, or there is
    none on record. Only an approval that is there and holds lets the piece go out."""
    from brain_nexus.memory import revocation

    s = (objective or {}).get("from_signal")
    if not isinstance(s, dict) or s.get("make") != "update":
        return None
    a = conn.execute(text("SELECT a.approval_id, a.decision FROM brain_executions e JOIN approvals a ON a.tenant_id = e.tenant_id AND a.approval_id = e.approval_id"
                          " WHERE e.tenant_id = :t AND e.brand_id = :b AND e.execution_id::text = :r"), {"t": tenant, "b": brand, "r": str(s.get("run_id"))}).first()
    back = a is not None and (a.decision == "REVOKED" or revocation.approval_block(conn, brand, a.approval_id) is not None)
    if back:
        return TAKEN_BACK, "The approval of the news this piece reports was taken back."
    if a is None or a.decision != "GO":
        return NOT_APPROVED, "No approval is recorded for the news this piece reports."
    return None


# ---- the request a person sends -------------------------------------------------------------------------------------------------
def brief(s: dict[str, Any]) -> str:
    """What the request says to the person who answers it and, as a wish about the wording, to the writer."""
    places = ", ".join(s["seen_by"])
    if s["make"] == "update":
        return (f"A short update for the channel, facts only. First what happened, then what it means for the reader; say what is not known yet.\n"
                f"What is reported: {s['claim']}\nSeen at: {places}, on {day(s['observed_at'])}\nHolds until: {day(s['expires_at'])}")
    return (f"People ask this. Answer it from approved knowledge only and name nobody who asked.\nWhat was noticed: {s['claim']}\n"
            f"Seen at: {places}, on {day(s['observed_at'])}")


def language(s: dict[str, Any]) -> str:
    return "hi" if wording.matches(s["topic"], "hi") else "en"


def key(s: dict[str, Any], n: int = 1) -> str:
    return f"{KEY}{s['run_id']}:{s['signal_id']}:{n}"


def of_key(k: str | None) -> SignalRef | None:
    if not k or not k.startswith(KEY):
        return None
    run, _, rest = k[len(KEY):].partition(":")
    try:
        return SignalRef(run_id=uuid.UUID(run), signal_id=rest.rpartition(":")[0])
    except ValueError:
        return None


def requests(conn: Any, tenant: str, sigs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The requests that were sent for these observations, oldest first."""
    if not sigs:
        return []
    starts = [key(s, 0)[:-1] for s in sigs]
    return [dict(r) for r in conn.execute(text(
        "SELECT request_id, state, content_id, idempotency_key, left(idempotency_key, length(idempotency_key) - strpos(reverse(idempotency_key), ':') + 1)"
        " AS start FROM client_content_requests WHERE tenant_id = :t AND left(idempotency_key, length(idempotency_key) -"
        " strpos(reverse(idempotency_key), ':') + 1) = ANY(:s) ORDER BY created_at, request_id"), {"t": tenant, "s": starts}).mappings()]


def offers(db: Any, tenant: str, runs: list[dict[str, Any]], now: str) -> list[dict[str, Any]]:
    """What can be made now of the approved observations: the newest entry about a subject, and what was already asked for."""
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for run in runs:
        for s in of_run(run):
            if s["make"] and s["code"] != "SIGNAL_TRADE_CALL" and s["expires_at"] > now:
                found.setdefault((s["make"], s["topic"].strip().lower()), s)
    with db.scoped(tenant) as conn:
        sent = {r["start"]: r for r in requests(conn, tenant, list(found.values()))}
    keep = ("run_id", "signal_id", "make", "topic", "claim", "seen_by", "observed_at", "expires_at")
    return [{**{k: s[k] for k in keep}, "claim": "" if s["code"] == "SIGNAL_PERSONAL" else s["claim"], "why_not": _NO[s["code"]] if s["code"] else None,
             "request_state": r["state"] if (r := sent.get(key(s, 0)[:-1])) else None, "content_id": r["content_id"] if r else None}
            for s in found.values()][:50]


__all__ = ["AI_MAY_NOT", "ENDED", "KEY", "NOT_APPROVED", "TAKEN_BACK", "SignalRef", "SignalRefused", "brief", "ended", "fact", "find", "for_run", "item_ref", "key", "language",
           "now_z", "of_key", "of_run", "offers", "reference", "requests", "unapproved", "usable"]

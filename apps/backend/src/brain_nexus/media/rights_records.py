"""Human rights decisions on real media, and the effective rights they give (Mission 42; migration 0046; sandbox).

``decide`` records a decision of a human approver who did not register the asset (append-only; the latest counts).
``effective`` computes, on every read, what an asset may be used for: a source asset from its own latest decision; a
rendered asset only when EVERY real source it was made from is cleared (the platforms they share, the earliest expiry).
Nothing is stored on the asset, so a revocation or an expiry takes effect at once, also for finished renders. A cleared
asset still needs the content approval and the publishing gates; nothing here approves or publishes.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text

from brain_nexus.core.contracts import format_utc, utc_now_ms
from brain_nexus.media.rights import DRAFT_WORDING_MARK, Provenance, rights_decision

USES = ("youtube", "whatsapp", "telegram", "facebook")
SOURCES = frozenset({"provider_generated", "manual_upload", "third_party", "brand_template"})
MAX_ASSETS = 2000  # bound of one lineage walk; beyond it the answer is BLOCKED, never a guess
UNREADABLE = "the record of where a file comes from cannot be read"  # first of the reasons, so it is never cut off
Decision = Literal["CLEARED", "RESTRICTED", "REVOKED"]


class RightsRefused(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message[:400]


class Clearance(BaseModel):
    """The latest decision on a source asset, as a worker without a database receives it (server-side only)."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    decision_id: str
    decision: Decision
    uses: tuple[str, ...] = ()
    evidence_ref: str | None = Field(default=None, max_length=201)
    licensor: str | None = None
    expires_at: str | None = None

    def apply(self, prov: Provenance) -> Provenance:
        """The provenance this decision gives (never of a synthetic asset; never written back to the asset)."""
        if prov.synthetic:
            return prov
        if self.decision != "CLEARED":
            return prov.model_copy(update={"license_status": "RESTRICTED"})
        return prov.model_copy(update={"license_status": "CLEARED", "license_evidence_ref": self.evidence_ref,
                                       "licensor": self.licensor, "uses": self.uses, "expires_at": self.expires_at})


def latest(conn: Any, tenant: str, brand: str, shas: Iterable[str]) -> dict[str, Clearance]:
    rows = conn.execute(text(
        "SELECT DISTINCT ON (sha256) sha256, decision_id, decision, uses, evidence_ref, licensor, expires_at"
        " FROM media_rights_decisions WHERE tenant_id=:t AND brand_id=:b AND sha256 = ANY(:s)"
        " ORDER BY sha256, seq DESC"), {"t": tenant, "b": brand, "s": list(shas)}).mappings().all()
    return {r["sha256"]: Clearance(decision_id=str(r["decision_id"]), decision=r["decision"], uses=tuple(r["uses"]),
                                   evidence_ref=r["evidence_ref"], licensor=r["licensor"],
                                   expires_at=format_utc(r["expires_at"]) if r["expires_at"] else None) for r in rows}


def _parents(record: Any) -> tuple[list[str], bool]:
    """What a stored record of origin names as its sources, and whether it could be read."""
    named = record.get("derived_from") if isinstance(record, dict) else None
    if not isinstance(record, dict) or not (named is None or isinstance(named, list) and all(isinstance(x, str) for x in named)):
        return [], False
    return named or [], True


def _provenance(record: Any) -> Provenance | None:
    try:
        return Provenance.model_validate(record)
    except ValidationError:
        return None


def effective(conn: Any, tenant: str, brand: str, sha: str, *, as_of: str | None = None) -> dict[str, Any]:
    """{status, uses, expires_at, reasons, sources}: CLEARED only for the platforms every real source is cleared for."""
    as_of = as_of or format_utc(utc_now_ms())
    seen: dict[str, Any] = {}
    todo, missing = [sha], []
    while todo and len(seen) <= MAX_ASSETS:
        rows = conn.execute(text("SELECT sha256, source, synthetic, provenance FROM media_assets WHERE tenant_id=:t"
                                 " AND brand_id=:b AND sha256 = ANY(:s)"), {"t": tenant, "b": brand, "s": todo}
                            ).mappings().all()
        got = {r["sha256"]: r for r in rows}
        missing += [s for s in todo if s not in got]
        seen.update(got)
        todo = sorted({x for r in rows if r["source"] not in SOURCES
                       for x in _parents(r["provenance"])[0] if len(x) == 64} - seen.keys())
    sources = [r for r in seen.values() if r["source"] in SOURCES]
    reasons: list[str] = []
    if todo:
        reasons.append("too many source assets to check")
    if missing:
        reasons.append(f"{len(missing)} source asset(s) are not registered (rights unknown)")
    # a render with any placeholder is itself stored as synthetic; a shared layer (same bytes as in an earlier sandbox
    # render, e.g. a plain background) may carry the flag without making this render one
    if sha in seen and seen[sha]["synthetic"] or any(r["synthetic"] for r in sources):
        reasons.append("synthetic sandbox media: never publishable")
    if any(DRAFT_WORDING_MARK in _parents(r["provenance"])[0] for r in seen.values()):
        reasons.append("it shows a required sentence in a draft wording: a financial reviewer must approve the wording, "
                       "then the piece is made again")
    if not sources:
        reasons.append("no real source asset with a rights decision")
    have = latest(conn, tenant, brand, [r["sha256"] for r in sources]) if sources else {}
    uses, listed, unreadable = set(USES), [], any(not _parents(r["provenance"])[1] for r in seen.values())
    for r in sorted(sources, key=lambda x: x["sha256"]):
        c = have.get(r["sha256"])
        prov = _provenance(r["provenance"])  # one that cannot be read clears nothing, whatever a person decided
        unreadable = unreadable or prov is None
        prov = c.apply(prov) if c and prov else prov
        ok = {u for u in USES if rights_decision(r["sha256"], prov, use=u, as_of=as_of).publishable}
        uses &= ok
        if not ok:
            why = rights_decision(r["sha256"], prov, use=USES[0], as_of=as_of).reasons
            reasons.append(f"source {r['sha256'][:12]}: {'; '.join(why)}")
        listed.append({"sha256": r["sha256"], "source": r["source"], "decision": c.decision if c else None,
                       "decision_id": c.decision_id if c else None, "uses": sorted(ok),
                       "expires_at": c.expires_at if c else None})
    if unreadable:
        reasons.insert(0, UNREADABLE)
    from brain_nexus.connectors import development_mode as dev

    if dev.is_test_output(conn, tenant, brand, sha):  # PROPOSED ADR-0072: whatever a person cleared
        reasons.insert(0, dev.LABEL)
    if not reasons and not uses:
        reasons.append("the sources are not cleared for a common platform")
    exp = [x["expires_at"] for x in listed if x["expires_at"]]
    return {"status": "BLOCKED" if reasons else "CLEARED", "uses": [] if reasons else sorted(uses),
            "expires_at": min(exp) if exp else None, "reasons": reasons[:20], "sources": listed[:100]}


def decide(db: Any, principal: Any, brand: str, sha: str, *, decision: Decision, uses: Iterable[str],
           evidence_ref: str | None, licensor: str | None, expires_at: Any, reason: str) -> dict[str, Any]:
    from brain_nexus.core.authz import AuthError, authorize_approval
    from brain_nexus.media.artifacts import AccessRefused, access_state

    t = principal.scope.tenant_id
    try:
        a = access_state(db, t, brand, sha)
    except AccessRefused as e:
        raise RightsRefused(e.status, e.code, e.message) from e
    if a["synthetic"] or a["source"] not in SOURCES:
        raise RightsRefused(422, "RIGHTS_NOT_DECIDABLE", "rights are decided on real source media only; a render "
                            "inherits them, and a synthetic asset has none")
    try:  # a human approver, never the person who added the asset
        authorize_approval(principal, operator_id=a["registered_by"])
    except AuthError as e:
        raise RightsRefused(403, "FORBIDDEN", e.message) from e
    uses = tuple(sorted(set(uses))) if decision == "CLEARED" else ()
    if decision == "CLEARED" and (not uses or not evidence_ref):
        raise RightsRefused(422, "RIGHTS_EVIDENCE_REQUIRED", "a clearance needs a licence evidence reference and at "
                            "least one platform")
    if expires_at is not None and expires_at <= utc_now_ms():
        raise RightsRefused(422, "RIGHTS_EXPIRY_PAST", "the licence expiry is in the past")
    did = uuid.uuid4()
    with db.scoped(t, brand) as conn:
        conn.execute(text(
            "INSERT INTO media_rights_decisions (decision_id, asset_id, tenant_id, brand_id, sha256, decision, uses,"
            " evidence_ref, licensor, expires_at, reason, decided_by, decided_by_user, actor_human) VALUES"
            " (:d, :a, :t, :b, :s, :dec, :u, :e, :l, :x, :r, :by, :usr, :h)"),
            {"d": did, "a": uuid.UUID(a["asset_id"]), "t": t, "b": brand, "s": sha, "dec": decision, "u": list(uses),
             "e": evidence_ref, "l": licensor, "x": expires_at, "r": reason, "by": principal.actor_id[:200],
             "usr": principal.user_id, "h": principal.human})
    return view(db, t, brand, sha)


def view(db: Any, tenant: str, brand: str, sha: str) -> dict[str, Any]:
    with db.scoped(tenant, brand) as conn:
        a = conn.execute(text("SELECT source, synthetic, registered_by FROM media_assets WHERE tenant_id=:t AND"
                              " brand_id=:b AND sha256=:s"), {"t": tenant, "b": brand, "s": sha}).mappings().first()
        if a is None:
            raise RightsRefused(404, "NOT_FOUND", "asset is not registered in this brand")
        rows = conn.execute(text(
            "SELECT decision_id, decision, uses, evidence_ref, licensor, expires_at, reason, decided_by, created_at"
            " FROM media_rights_decisions WHERE tenant_id=:t AND brand_id=:b AND sha256=:s"
            " ORDER BY seq DESC LIMIT 100"),
            {"t": tenant, "b": brand, "s": sha}).mappings().all()
        eff = effective(conn, tenant, brand, sha)
    return {"asset_sha256": sha, "source": a["source"], "synthetic": a["synthetic"],
            "registered_by": a["registered_by"], "decidable": a["source"] in SOURCES and not a["synthetic"],
            "effective": eff, "approval_effect": "NONE", "history": [
                {**r, "decision_id": str(r["decision_id"]), "uses": list(r["uses"]),
                 "expires_at": format_utc(r["expires_at"]) if r["expires_at"] else None,
                 "created_at": format_utc(r["created_at"])} for r in rows]}


__all__ = ["Clearance", "RightsRefused", "SOURCES", "UNREADABLE", "USES", "decide", "effective", "latest", "view"]

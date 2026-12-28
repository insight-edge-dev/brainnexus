"""Compliance notices: versions, for each category and language, for everybody or for one brand (Mission 47; migration 0126;
PROPOSED ADR-0084).

A notice is the sentence that must stand on a piece of its category. Each version goes draft -> approved by a named person -> in force ->
replaced. The software brings the first English sentences and Hindi proposals (``media/creative/wording.json``); further versions are written
on the page. **A draft never counts as approved, also not one of the software.**

* A human Super Admin decides, or somebody of the platform's own team with the existing role ``financial_reviewer``. Whoever wrote a version
  on the page does not approve it.
* The qualification of the person is stored as it was stated, never as something that was checked.
* One approval for each version and language, never for each piece. It counts until it is withdrawn or replaced; an end date is possible.
* Append-only and audited; a decision is about the digest of exactly these words for exactly this place. The newest approval of a place is in
  force. A withdrawal, a refusal and the end date count at once, also for finished pieces that are not published yet (``notice_draft``).
* English and Hindi are always on the page. Any other language of ``LANGUAGES`` appears with its first version; one more language is one more
  row there. The words that are never allowed are known for English and Hindi only; in another language the second person has to look.
* The version of a brand comes before the one for everybody.
* Approving a notice approves no piece. What a missing notice means for a piece is decided where the piece is made and released.

Other parts read one function: ``notice_in_force``.
"""

from __future__ import annotations

import json
import re
import uuid
import weakref
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, claim, is_client, is_platform_admin, operator_tenant, row
from brain_nexus.core.commercial.common import now_utc, words
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.taxonomy import audit_event
from brain_nexus.infra.db import Database
from brain_nexus.media.creative import language as lang

REVIEWER = "financial_reviewer"
DAYS, LONGEST = 730, 200
_LATIN = "A-Za-z\u00c0-\u024f"
# code: (name, its letters). A notice with mostly other letters is refused.
LANGUAGES = {"en": ("English", _LATIN), "hi": ("Hindi", "\u0900-\u097f"), "mr": ("Marathi", "\u0900-\u097f"), "bn": ("Bengali", "\u0980-\u09ff"),
             "gu": ("Gujarati", "\u0a80-\u0aff"), "pa": ("Punjabi", "\u0a00-\u0a7f"), "ta": ("Tamil", "\u0b80-\u0bff"), "te": ("Telugu", "\u0c00-\u0c7f"),
             "kn": ("Kannada", "\u0c80-\u0cff"), "ml": ("Malayalam", "\u0d00-\u0d7f"), "ur": ("Urdu", "\u0600-\u06ff"), "ar": ("Arabic", "\u0600-\u06ff"),
             "es": ("Spanish", _LATIN), "fr": ("French", _LATIN), "de": ("German", _LATIN), "pt": ("Portuguese", _LATIN)}
ALWAYS = ("en", "hi")
CATEGORIES = {"financial": "Money and investing", "healthcare": "Health", "real_estate": "Property", "general": "Every other subject",
              "diagram": "Under a drawn diagram"}
ALIAS = {"finance": "financial", "education": "general", "technology": "general"}  # they always shared one sentence
DECISIONS = ("approved", "refused", "withdrawn")
WHY = {"NOTICE_CATEGORY_UNKNOWN": "there is no such category or language", "NOTICE_NOT_WRITTEN": "nobody wrote this notice in this language",
       "NOTICE_NOT_APPROVED": "the notice is a draft; a named person has to approve it", "NOTICE_REFUSED": "a named person refused this wording",
       "NOTICE_WITHDRAWN": "the approval of the notice was withdrawn", "NOTICE_ENDED": "the approval of the notice is over"}
_NO = {"draft": "NOTICE_NOT_APPROVED", "refused": "NOTICE_REFUSED", "withdrawn": "NOTICE_WITHDRAWN", "ended": "NOTICE_ENDED"}
_COLS = ("seq, event_id, for_tenant, for_brand, category, language, version, wording, notice_sha256, event, origin, person_name, qualification_stated, reason,"
         " valid_until, actor_id, actor_role, at, (valid_until IS NULL OR valid_until > now()) AS live")
Place = tuple[str | None, str | None, str, str]  # client, brand, category, language


@dataclass(frozen=True)
class NoticeInForce:
    """``text`` is None exactly when ``reason`` is not."""
    category: str
    language: str
    text: str | None = None
    version: int | None = None
    sha256: str | None = None
    scope: str | None = None  # "brand" | "platform"
    approved_by: str | None = None
    approved_role: str | None = None
    qualification_stated: str | None = None  # as stated by whoever recorded it; never verified
    approved_at: str | None = None
    valid_until: str | None = None
    reason: str | None = None
    detail: str | None = None


def _book(conn: Connection, tenant: str | None, brand: str | None) -> dict[Place, list[dict[str, Any]]]:
    """Every version of the notices for everybody and of one brand, oldest first, each with its state."""
    out: dict[Place, dict[str, dict[str, Any]]] = {}
    last_yes: dict[Place, str] = {}
    for r in conn.execute(text(f"SELECT {_COLS} FROM compliance_notices WHERE tenant_id = :o AND (for_tenant IS NULL OR (for_tenant = :t AND"
                               " for_brand = :b)) ORDER BY seq"), {"o": operator_tenant(), "t": tenant, "b": brand}).mappings():
        place = (r["for_tenant"], r["for_brand"], r["category"], r["language"])
        v = out.setdefault(place, {}).setdefault(r["notice_sha256"], {
            "category": r["category"], "language": r["language"], "version": r["version"], "text": r["wording"], "notice_sha256": r["notice_sha256"],
            "origin": r["origin"], "for_brand": r["for_brand"], "written_by": None if r["origin"] == "built_in" else r["actor_id"],
            "written_at": row(r)["at"], "decision": None})
        if r["event"] != "written":
            v["decision"] = row(r)
        if r["event"] == "approved":
            last_yes[place] = r["notice_sha256"]
    for place, versions in out.items():
        for sha, v in versions.items():
            d = v["decision"]
            v["state"] = ("draft" if d is None else d["event"] if d["event"] != "approved" else "ended" if not d["live"] else
                          "in_force" if last_yes[place] == sha else "replaced")
            v["last"] = last_yes.get(place) == sha  # approved after every other one
    for category, language, words_ in lang.first_texts():  # what the software brings and nobody decided about yet
        place, sha = (None, None, category, language), lang.notice_sha256(category, language, words_)
        versions = out.setdefault(place, {})
        if sha not in versions:
            versions[sha] = {"category": category, "language": language, "version": 1 + max((v["version"] for v in versions.values()), default=0), "text": words_,
                             "notice_sha256": sha, "origin": "built_in", "for_brand": None, "written_by": None, "written_at": None, "decision": None, "state": "draft", "last": False}
    return {k: list(v.values()) for k, v in out.items()}


def _spoken(book: dict[Place, list[dict[str, Any]]]) -> list[str]:
    return [x for x in LANGUAGES if x in ALWAYS or any(place[3] == x for place in book)]


def _fits(wording: str, language: str) -> bool:
    if language in ALWAYS:
        return lang.matches(wording, language)
    letters = [c for c in wording if c.isalpha()]
    return bool(letters) and len(re.findall(f"[{LANGUAGES[language][1]}]", "".join(letters))) >= 0.6 * len(letters)


def _pick(book: dict[Place, list[dict[str, Any]]], tenant: str | None, brand: str | None, category: str, language: str) -> tuple[dict[str, Any] | None, str | None]:
    """The version in force, or what became of the one that was in force last; the state of the newest one if none ever was."""
    newest = None
    for place in (((tenant, brand, category, language),) if brand else ()) + ((None, None, category, language),):
        versions = book.get(place, [])
        if (v := next((x for x in versions if x["state"] == "in_force"), None)) is not None:
            return v, None
        newest = newest or (max(versions, key=lambda x: (x["last"], x["version"]))["state"] if versions else None)
    return None, newest


def notice_in_force(conn: Connection, tenant: str | None, brand: str | None, category: str, language: str) -> NoticeInForce:
    """The notice a piece of this brand has to carry, or the reason why there is none. ``conn`` is in the scope of that client (or of the
    platform). Nothing is raised for a missing notice, and a draft is never handed out."""
    category, language = ALIAS.get(category, category), language.split("-")[0]
    if category not in CATEGORIES or language not in LANGUAGES:
        return NoticeInForce(category, language, reason="NOTICE_CATEGORY_UNKNOWN", detail=WHY["NOTICE_CATEGORY_UNKNOWN"])
    v, state = _pick(_book(conn, tenant, brand), tenant, brand, category, language)
    if v is None:
        code = _NO.get(state or "", "NOTICE_NOT_WRITTEN")
        return NoticeInForce(category, language, reason=code, detail=WHY[code])
    d = v["decision"]
    return NoticeInForce(category, language, v["text"], v["version"], v["notice_sha256"], "brand" if v["for_brand"] else "platform", d["person_name"],
                         d["actor_role"], d["qualification_stated"], d["at"], d["valid_until"])


def in_force(db: Database, tenant: str | None = None, brand: str | None = None) -> list[lang.Notice]:
    with db.scoped(operator_tenant()) as conn:
        book = _book(conn, tenant, brand)
    out = []
    for category in CATEGORIES:
        for language in _spoken(book):
            v, _ = _pick(book, tenant, brand, category, language)
            if v is not None:
                out.append(lang.Notice(category, language, v["text"], v["version"], v["notice_sha256"]))
    return out


def install(db: Database) -> None:
    """From now on this program knows the notices of this database. A database that is gone knows none."""
    ref = weakref.ref(db)

    def ask(tenant: str | None, brand: str | None) -> list[lang.Notice]:
        there = ref()
        return in_force(there, tenant, brand) if there is not None else []

    lang.set_source(ask)


def is_draft(conn: Connection, state: dict[str, Any]) -> bool:
    """Does this run show a required sentence in words that are not approved, or not any more? In the scope of its client."""
    if state.get("draft_wording") or not state.get("notices_used"):
        return bool(state.get("draft_wording"))
    return bool(conn.execute(text("SELECT notice_draft(CAST(:s AS jsonb))"), {"s": json.dumps({"notices_used": state["notices_used"]})}).scalar())


# ---- the page -------------------------------------------------------------------------------------------------------------------------
def _role(p: Principal) -> str:
    """As what this person writes and decides."""
    if p.human and not is_client(p) and p.scope.tenant_id == operator_tenant() and p.scope.brand_id is None:
        if is_platform_admin(p):
            return "platform_admin"
        if REVIEWER in p.roles:
            return REVIEWER
    raise ClientError(403, "FORBIDDEN", "only a Super Admin or a financial reviewer of the platform's team works on the notices")


def view(db: Database, p: Principal, tenant: str | None = None, brand: str | None = None) -> dict[str, Any]:
    """Each category with both languages side by side, the version in force and all others. With a brand: also its own."""
    _role(p)
    _one_place(tenant, brand)
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant())
        book = _book(conn, tenant, brand)
    out = []
    for key, name in CATEGORIES.items():
        sides = []
        for language in _spoken(book):
            v, state = _pick(book, tenant, brand, key, language)
            rows = [x for place in ((tenant, brand), (None, None)) if place[1] or not place[0] for x in reversed(book.get((*place, key, language), []))]
            sides.append({"language": language, "language_name": LANGUAGES[language][0], "in_force": v["notice_sha256"] if v else None, "missing": None if v else WHY[
                _NO.get(state or "", "NOTICE_NOT_WRITTEN")], "versions": [_shown(x) for x in ({y["notice_sha256"]: y for y in rows}).values()]})
        out.append({"category": key, "name": name, "sides": sides})
    return {"categories": out, "missing": sum(1 for c in out for s in c["sides"] if not s["in_force"]), "languages": [{"language": k, "name": n} for k, (n, _) in LANGUAGES.items()], "max_days": DAYS, "longest": LONGEST,
            "tenant_id": tenant, "brand_id": brand}


def _shown(v: dict[str, Any]) -> dict[str, Any]:
    d = v["decision"]
    return {**{k: x for k, x in v.items() if k != "last"}, "decision": {"event_id": d["event_id"], "decision": d["event"], "person_name": d["person_name"], "qualification_stated": d["qualification_stated"],
                              "reason": d["reason"], "valid_until": d["valid_until"], "role": d["actor_role"], "decided_at": d["at"]} if d else None}


def _one_place(tenant: str | None, brand: str | None) -> None:
    if (tenant is None) != (brand is None):
        raise ClientError(422, "VALIDATION_FAILED", "a notice is for everybody or for one brand of one client")


def _lock(conn: Connection) -> None:
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('bn-compliance-notices'))"))  # two people never make the same version


def _add(conn: Connection, v: dict[str, Any], tenant: str | None, event: str, *, actor: str, role: str | None, reason: str, beside: str | None = None,
         person: str | None = None, qualification: str | None = None, days: int | None = None) -> str:
    new = str(uuid.uuid4())
    conn.execute(text(
        "INSERT INTO compliance_notices (event_id, tenant_id, for_tenant, for_brand, category, language, version, wording, notice_sha256, event, origin, beside,"
        " person_name, qualification_stated, reason, valid_until, actor_id, actor_role) VALUES (CAST(:i AS uuid), :o, :t, :b, :c, :l, :v, :w, :k, :e, :g, :s, :n,"
        " :q, :r, :u, :a, :role)"),
        {"i": new, "o": operator_tenant(), "t": tenant if v["for_brand"] else None, "b": v["for_brand"], "c": v["category"], "l": v["language"], "v": v["version"],
         "w": v["text"], "k": v["notice_sha256"], "e": event, "g": v["origin"], "s": beside, "n": person, "q": qualification, "r": reason,
         "u": now_utc() + timedelta(days=days) if days else None, "a": actor, "role": role})
    return new


def write(db: Database, settings: Settings, p: Principal, *, tenant: str | None, brand: str | None, category: str, language: str, wording: str, reason: str) -> str:
    """A new version as a draft; its digest. It changes nothing until another person approves it."""
    from brain_nexus.agents.central_brain.compliance import content_policy

    role = _role(p)
    _one_place(tenant, brand)
    if category not in CATEGORIES or language not in LANGUAGES:
        raise ClientError(422, "VALIDATION_FAILED", "choose one of the categories and languages")
    wording, reason = words(wording, "notice", 5, LONGEST), words(reason, "reason", 5, 1000)
    if any(secret_kinds(x) for x in (wording, reason)):
        raise ClientError(422, "SECRET_REFUSED", "the text looks like a password or a key; do not write one here")
    if not _fits(wording, language):
        raise ClientError(422, "NOTICE_WRONG_LANGUAGE", f"this is not {LANGUAGES[language][0]}")
    if re.search(r"[<>{}\d]", wording):
        raise ClientError(422, "NOTICE_TEXT_REFUSED", "a notice has no figures and no characters such as < or {")
    if [f for f in content_policy(wording, financial=False, max_chars=LONGEST) if f.severity == "BLOCK"] or lang.prohibited(wording):
        raise ClientError(422, "NOTICE_TEXT_REFUSED", "a notice promises nothing and asks nobody to trade")
    sha = lang.notice_sha256(category, language, wording, tenant, brand)
    with db.scoped(operator_tenant()) as conn:
        if brand is not None:
            claim(conn, str(tenant), brand)
            if conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b"), {"t": tenant, "b": brand}).first() is None:
                raise ClientError(404, "NOT_FOUND", "there is no such brand")
        claim(conn, operator_tenant(), platform=True)
        _lock(conn)
        there = _book(conn, tenant, brand).get((tenant, brand, category, language), [])
        if any(x["notice_sha256"] == sha for x in there):
            raise ClientError(409, "NOTICE_ALREADY_THERE", "exactly these words are in the list already; decide about them there")
        v = {"for_brand": brand, "category": category, "language": language, "version": 1 + max((x["version"] for x in there), default=0), "text": wording,
             "notice_sha256": sha, "origin": "page"}
        new = _add(conn, v, tenant, "written", actor=p.actor_id, role=role, reason=reason)
        audit_event(conn, settings, tenant=operator_tenant(), actor=p.actor_id, event_type="compliance_notice.written", ref=new,
                    detail={"category": category, "language": language, "version": v["version"], "notice_sha256": sha, "for_tenant": tenant, "for_brand": brand})
    return sha


def decide(db: Database, settings: Settings, p: Principal, *, tenant: str | None, brand: str | None, notice_sha256: str, decision: str, person_name: str,
           qualification: str, reason: str, days: int | None, after: str | None) -> None:
    """``after``: the decision the person saw on the page (None: there was none)."""
    from brain_nexus.core.separation import is_same_person

    role = _role(p)
    _one_place(tenant, brand)
    person_name, qualification, reason = words(person_name, "name", 3, 120), words(qualification, "qualification", 5, 300), words(reason, "reason", 5, 1000)
    if any(secret_kinds(x) for x in (person_name, qualification, reason)):
        raise ClientError(422, "SECRET_REFUSED", "the text looks like a password or a key; do not write one here")
    if decision not in DECISIONS:
        raise ClientError(422, "VALIDATION_FAILED", "approve, refuse or withdraw")
    if days is not None and (decision != "approved" or not 1 <= days <= DAYS):
        raise ClientError(422, "VALIDATION_FAILED", f"only an approval can have an end, 1 to {DAYS} days from now")
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        _lock(conn)
        book = _book(conn, tenant, brand)
        v = next((x for rows in book.values() for x in rows if x["notice_sha256"] == notice_sha256), None)
        if v is None:
            raise ClientError(409, "WORDING_CHANGED", "this text is not in the list any more; open the page again")
        last = v["decision"]
        if (last["event_id"] if last else None) != after:
            raise ClientError(409, "VERSION_CONFLICT", "someone decided since you opened this page; look at it again")
        if decision == "withdrawn" and v["state"] not in ("in_force", "replaced"):
            raise ClientError(409, "NOTHING_TO_WITHDRAW", "there is no approval that counts now")
        if decision == "approved" and v["written_by"] and is_same_person(conn, operator_tenant(), p, v["written_by"]):
            raise ClientError(403, "SELF_APPROVAL_FORBIDDEN", "you wrote this version; another person has to approve it")
        if v["written_at"] is None:  # a text of the software enters the record with the first decision about it
            _add(conn, v, None, "written", actor="software", role=None, reason="text of the software")
        other, _ = _pick(book, tenant, brand, v["category"], "en")
        beside = (other["text"] if other else lang.built_in()[v["category"]]) if v["language"] != "en" else None
        new = _add(conn, v, tenant, decision, actor=p.actor_id, role=role, reason=reason, beside=beside, person=person_name, qualification=qualification, days=days)
        audit_event(conn, settings, tenant=operator_tenant(), actor=p.actor_id, event_type=f"compliance_notice.{decision}", ref=new,
                    detail={"category": v["category"], "language": v["language"], "version": v["version"], "notice_sha256": notice_sha256, "role": role, "days": days,
                            "for_tenant": tenant if v["for_brand"] else None, "for_brand": v["for_brand"], "replaces": after})
    lang.fresh()


__all__ = ["ALWAYS", "CATEGORIES", "DAYS", "LANGUAGES", "NoticeInForce", "REVIEWER", "WHY", "decide", "in_force", "install", "is_draft", "notice_in_force", "view", "write"]

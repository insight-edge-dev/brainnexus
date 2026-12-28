"""Mission 45 (operator-approved beyond RC4; sandbox, pre-T00): what a brand's people see at its competitors.

It works on the existing ``competitors`` of a brand and adds to them (0080): their addresses, and notes in two kinds that
are never mixed. ``observed``: somebody saw it, on a day, with an address or an entry of the library as evidence.
``concluded``: a person drew it from such observations and names them. Nothing is fetched here: an address is a link for
people, not a permission to collect. A note is withdrawn, never changed.

``study`` puts the notes of a brand together with fixed rules and no AI service: what several competitors do, what nobody was
seen doing, and own steps that follow from the conclusions, each with its evidence. A person can hand the study to the
library; after another person approved it, every agent gets it as context (``purpose`` competitors: never a fact of a piece,
never text to repeat). ``for_context`` gives the open notes to the context of the brand's agents.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Header
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, is_platform_admin, row
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.taxonomy import audit_both, uuid_or_422
from brain_nexus.memory.library import Library
from brain_nexus.sandbox.category_router import STANDARD_ERRORS, UUID_RE
from brain_nexus.sandbox.intelligence_ops_router import guarded, idem
from brain_nexus.sandbox.library_router import LibraryFed

ASPECTS = {"themes": "Themes", "formats": "Formats", "frequency": "How often they publish", "hooks": "First sentences", "titles": "Titles",
           "thumbnails": "Preview pictures", "composition": "Look of the pictures", "structure": "Build of the videos", "education": "How they explain",
           "positioning": "Whom they speak to", "calls_to_action": "What they ask the reader to do", "engagement": "How people react",
           "gaps": "What they leave out", "differentiation": "Where we can be different"}
SITES = {"youtube": r"(www\.|m\.)?youtube\.com|youtu\.be", "instagram": r"(www\.)?instagram\.com", "telegram": r"t\.me|telegram\.me",
         "whatsapp": r"(www\.|chat\.)?whatsapp\.com"}
Aspect = Literal["themes", "formats", "frequency", "hooks", "titles", "thumbnails", "composition", "structure", "education", "positioning",
                 "calls_to_action", "engagement", "gaps", "differentiation"]
BASE = "/sandbox/v1/clients/{tenant_id}/brands/{brand_id}/competitor-book"
Auth = Annotated[str | None, Header()]
NOTE = ("n.note_id, n.competitor_id, n.kind, n.aspect, n.body, n.evidence_url, n.entry_id, n.metric, n.metric_value, n.observed_on, n.based_on,"
        " n.certainty, n.status, n.withdrawn_by, n.withdrawn_at, n.withdrawn_reason, n.synthetic, n.created_by, n.created_at")
STUDY_TAG = "competitor-study"


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class CompetitorAddresses(_In):
    website: str | None = Field(default=None, max_length=2048)
    youtube: str | None = Field(default=None, max_length=2048)
    instagram: str | None = Field(default=None, max_length=2048)
    telegram: str | None = Field(default=None, max_length=2048)
    whatsapp: str | None = Field(default=None, max_length=2048)


class RivalIn(_In):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    addresses: CompetitorAddresses = CompetitorAddresses()
    status: Literal["active", "monitoring", "archived"] = "active"


class RivalNoteIn(_In):
    competitor_id: str = Field(pattern=UUID_RE)
    kind: Literal["observed", "concluded"]
    aspect: Aspect
    body: str = Field(min_length=3, max_length=2000)
    evidence_url: str | None = Field(default=None, max_length=2048)
    entry_id: str | None = Field(default=None, pattern=UUID_RE)
    observed_on: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    metric: str | None = Field(default=None, min_length=1, max_length=80)
    metric_value: float | None = Field(default=None, ge=0, le=1e12)
    based_on: list[Annotated[str, Field(pattern=UUID_RE)]] = Field(default=[], max_length=20)
    certainty: Literal["low", "medium", "high"] | None = None
    synthetic: bool = False


class RivalReason(_In):
    reason: str = Field(min_length=3, max_length=500)


class Rival(_Out):
    competitor_id: str
    name: str
    description: str | None = None
    addresses: CompetitorAddresses
    status: Literal["active", "monitoring", "archived"]
    observed: int
    concluded: int
    last_observed_on: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class RivalNote(_Out):
    note_id: str
    competitor_id: str
    kind: Literal["observed", "concluded"]
    aspect: Aspect
    body: str
    evidence_url: str | None = None
    entry_id: str | None = None
    entry_title: str | None = None
    metric: str | None = None
    metric_value: float | None = None
    observed_on: str | None = None
    based_on: list[str] = []
    certainty: Literal["low", "medium", "high"] | None = None
    holds: bool
    status: Literal["active", "withdrawn"]
    withdrawn_by: str | None = None
    withdrawn_at: str | None = None
    withdrawn_reason: str | None = None
    synthetic: bool
    created_by: str
    created_at: str | None = None


class RivalPattern(_Out):
    aspect: Aspect
    competitors: list[str]
    observations: int
    note_ids: list[str]


class RivalStep(_Out):
    text: str
    why: str
    certainty: Literal["low", "medium", "high"]
    evidence: list[str]


class RivalStudy(_Out):
    made_by: Literal["fixed_rules"] = "fixed_rules"
    enough: bool
    reason: str | None = None
    patterns: list[RivalPattern]
    not_seen: list[str]
    steps: list[RivalStep]
    entry_id: str | None = None
    entry_state: str | None = None


class CompetitorBook(_Out):
    brand_id: str
    competitors: list[Rival]
    notes: list[RivalNote]
    aspects: dict[str, str]
    study: RivalStudy
    may_change: bool


# ---- who ------------------------------------------------------------------------------------------------------------------------
def _open(lib: Library, p: Principal, tenant: str, brand: str, *, write: bool) -> None:
    """Who may: as in the library, for the knowledge of one brand. A read-only account has no such page."""
    if is_client(p):
        raise ClientError(403, "FORBIDDEN", "a read-only account does not see the notes about competitors")
    if write:
        lib._write(p, "client", tenant, brand)
    else:
        lib._read(p, "client", tenant)
        if p.scope.brand_id is not None and p.scope.brand_id != brand:
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
    with lib.db.scoped(tenant) as conn:
        if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"), {"b": brand, "t": tenant}).first() is None:
            raise ClientError(404, "NOT_FOUND", "brand not found")
        if is_platform_admin(p) and not write and p.scope.tenant_id != tenant:
            audit_both(conn, lib.settings, p, tenant, "client.competitors.read", brand, {"brand_id": brand})


def _clean(what: str | None, most: int = 2000) -> str | None:
    s = re.sub(r"[ \t]+", " ", what or "").strip()[:most]
    if s and secret_kinds(s):
        raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a password or key; nothing was stored")
    return s or None


def _address(url: str | None, site: str | None = None) -> str | None:
    """A public web address (https or http), of the named service where one is meant. It is stored, never opened."""
    from brain_nexus.sandbox.knowledge_acquisition import UrlRefused, check_url

    s = _clean(url, 2048)
    if s is None:
        return None
    try:
        host, _ = check_url(s)
    except UrlRefused as e:
        raise ClientError(422, "URL_REFUSED", e.message, {"address": s[:200], "reason": e.code}) from None
    if site in SITES and not re.fullmatch(SITES[site], host.lower()):
        raise ClientError(422, "URL_REFUSED", f"this is not an address of {site.capitalize()}", {"address": s[:200]})
    return s


# ---- reading ----------------------------------------------------------------------------------------------------------------------
def _notes(conn: Connection, tenant: str, brand: str, where: str = "true", par: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Notes with ``holds``: an observation that is not withdrawn, a conclusion of which at least one observation still holds."""
    rows = [row(r) for r in conn.execute(text(
        f"SELECT {NOTE}, e.title AS entry_title, e.status AS entry_status FROM competitor_notes n LEFT JOIN knowledge_entries e ON e.entry_id = n.entry_id"
        f" WHERE n.tenant_id=:t AND n.brand_id=:b AND {where} ORDER BY n.created_at DESC, n.note_id LIMIT 2000"),
        {**(par or {}), "t": tenant, "b": brand}).mappings()]
    for r in rows:
        r["based_on"] = [str(x) for x in r["based_on"] or []]
        r["metric_value"] = float(r["metric_value"]) if r["metric_value"] is not None else None
        gone = r.pop("entry_status") == "deleted" and not r["evidence_url"]  # its only evidence was deleted
        r["holds"] = r["status"] == "active" and not gone
    seen = {r["note_id"] for r in rows if r["kind"] == "observed" and r["holds"]}
    for r in rows:
        if r["kind"] == "concluded":
            r["holds"] = r["holds"] and any(x in seen for x in r["based_on"])
    return rows


def study(competitors: list[dict[str, Any]], notes: list[dict[str, Any]]) -> dict[str, Any]:
    """What the notes say together. Counted, not guessed: a pattern needs two competitors, a step needs a conclusion."""
    names = {c["competitor_id"]: c["name"] for c in competitors if c["status"] != "archived"}
    live = [n for n in notes if n["holds"] and n["competitor_id"] in names]
    seen = [n for n in live if n["kind"] == "observed"]
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for n in seen:
        by[n["aspect"]].append(n)
    patterns = [{"aspect": a, "competitors": sorted({names[n["competitor_id"]] for n in ns}), "observations": len(ns), "note_ids": [n["note_id"] for n in ns]}
                for a, ns in sorted(by.items(), key=lambda x: -len({n["competitor_id"] for n in x[1]})) if len({n["competitor_id"] for n in ns}) > 1]
    at = {n["note_id"]: n for n in seen}
    steps = []
    order = {"differentiation": 0, "gaps": 1}
    sure = {"high": 0, "medium": 1, "low": 2}
    for n in sorted((n for n in live if n["kind"] == "concluded"), key=lambda n: (order.get(n["aspect"], 2), sure[n["certainty"]], n["note_id"])):
        proof = [at[x] for x in n["based_on"] if x in at]
        lead = {"differentiation": "Do this in our own way", "gaps": "Fill this gap with our own material"}.get(n["aspect"], "Answer this with our own idea")
        steps.append({"text": f"{lead}: {n['body']}", "certainty": n["certainty"], "evidence": [x["note_id"] for x in proof],
                      "why": f"Concluded from {len(proof)} observation{'s' if len(proof) != 1 else ''} at {names[n['competitor_id']]}"
                             f" ({', '.join(sorted({ASPECTS[x['aspect']].lower() for x in proof}))})."})
    reason = None if steps else ("Write down what you see first; then what you conclude from it." if not seen else
                                 "There are observations, but nobody has concluded anything from them yet.")
    return {"made_by": "fixed_rules", "enough": bool(steps), "reason": reason, "patterns": patterns, "steps": steps[:12],
            "not_seen": [ASPECTS[a] for a in ASPECTS if a not in by and a not in order]}


def to_text(brand_name: str, competitors: list[dict[str, Any]], notes: list[dict[str, Any]], st: dict[str, Any]) -> str:
    """The study as an entry of the library: seen and concluded stay apart, every line with its evidence."""
    names = {c["competitor_id"]: c["name"] for c in competitors}
    line = lambda s: re.sub(r"\s+", " ", s).strip()  # noqa: E731
    out = [f"# How to use this\nFor planning content of {line(brand_name)}. It says nothing about facts, is not quoted, and nothing of a competitor is repeated or imitated."]
    seen = [n for n in notes if n["holds"] and n["kind"] == "observed" and n["competitor_id"] in names]
    if seen:
        out.append("# Seen\n" + "\n".join(
            f"- {names[n['competitor_id']]}, {ASPECTS[n['aspect']].lower()}: {line(n['body'])}"
            + (f" ({line(n['metric'])}: {n['metric_value']:g})" if n["metric"] else "")
            + f" [seen on {n['observed_on']}; {n['evidence_url'] or 'entry: ' + (n['entry_title'] or 'library')}]" for n in seen[:120]))
    if st["steps"]:
        out.append("# Concluded: our own steps\n" + "\n".join(f"- {line(s['text'])} {s['why']} Certainty: {s['certainty']}." for s in st["steps"]))
    return "\n\n".join(out)


def _book(lib: Library, p: Principal, tenant: str, brand: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    with lib.db.scoped(tenant, brand) as conn:
        notes = _notes(conn, tenant, brand)
        comps = []
        for r in conn.execute(text("SELECT competitor_id, name, description, website_url, metadata, status, created_at, updated_at FROM competitors"
                                   " WHERE tenant_id=:t AND brand_id=:b ORDER BY status = 'archived', name LIMIT 500"), {"t": tenant, "b": brand}).mappings():
            d = row(r)
            mine = [n for n in notes if n["competitor_id"] == str(d["competitor_id"]) and n["holds"]]
            days = [n["observed_on"] for n in mine if n["observed_on"]]
            comps.append({**{k: d[k] for k in ("name", "status", "created_at", "updated_at")}, "competitor_id": str(d["competitor_id"]),
                          "description": d["description"] or None,
                          "addresses": {**{k: v for k, v in ((d["metadata"] or {}).get("addresses") or {}).items() if k in SITES}, "website": d["website_url"]},
                          "observed": sum(n["kind"] == "observed" for n in mine), "concluded": sum(n["kind"] == "concluded" for n in mine),
                          "last_observed_on": max(days) if days else None})
        st = study(comps, notes)
    at = lib._read(p, "client", tenant)
    with lib.scope(at) as conn:
        e = conn.execute(text("SELECT entry_id FROM knowledge_entries WHERE tenant_id=:t AND brand_id=:b AND purpose='competitors' AND status IN"
                              " ('preparing', 'active') ORDER BY created_at LIMIT 1"), {"t": tenant, "b": brand}).scalar()
    st["entry_id"] = str(e) if e else None
    st["entry_state"] = lib.entry(p, "client", tenant, str(e))["state"] if e else None
    return comps, notes, st


def book(lib: Library, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
    _open(lib, p, tenant, brand, write=False)
    comps, notes, st = _book(lib, p, tenant, brand)
    return {"brand_id": brand, "competitors": comps, "notes": notes, "aspects": ASPECTS, "study": st, "may_change": lib._may(p, "client", tenant, brand)}


# ---- writing -----------------------------------------------------------------------------------------------------------------------
def save_competitor(lib: Library, p: Principal, tenant: str, brand: str, d: dict[str, Any], competitor_id: str | None = None) -> dict[str, Any]:
    _open(lib, p, tenant, brand, write=True)
    name = _clean(d["name"], 200)
    if not name:
        raise ClientError(422, "VALIDATION_FAILED", "a competitor needs a name")
    given = {k: _address(v, k) for k, v in d["addresses"].items()}
    par = {"t": tenant, "b": brand, "n": name, "d": _clean(d.get("description")) or "", "u": given.pop("website"), "s": d["status"], "a": p.actor_id,
           "m": json.dumps({"addresses": {k: v for k, v in given.items() if v}})}
    with lib.db.scoped(tenant, brand) as conn:
        twin = conn.execute(text("SELECT competitor_id FROM competitors WHERE tenant_id=:t AND brand_id=:b AND lower(name)=lower(:n)"), par).scalar()
        if twin is not None and str(twin) != competitor_id:
            raise ClientError(409, "ALREADY_THERE", f"{name} is in the list already", {"competitor_id": str(twin)})
        if competitor_id is None:
            cid = str(conn.execute(text("INSERT INTO competitors (tenant_id, brand_id, name, display_name, description, website_url, metadata, status, created_by)"
                                        " VALUES (:t, :b, :n, :n, :d, :u, CAST(:m AS jsonb), :s, :a) RETURNING competitor_id"), par).scalar_one())
        else:
            cid = uuid_or_422(competitor_id, "competitor_id")
            if conn.execute(text("UPDATE competitors SET name=:n, display_name=:n, description=:d, website_url=:u, status=:s, updated_at=now(),"
                                 " metadata = coalesce(metadata, '{}'::jsonb) || CAST(:m AS jsonb) WHERE competitor_id=:i AND tenant_id=:t AND brand_id=:b"),
                            {**par, "i": cid}).rowcount == 0:
                raise ClientError(404, "NOT_FOUND", "this competitor does not exist here")
    with lib.db.scoped(tenant) as conn:
        audit_both(conn, lib.settings, p, tenant, "client.competitors.saved", cid, {"competitor_id": cid, "brand_id": brand, "status": d["status"]})
    return book(lib, p, tenant, brand)


def add_note(lib: Library, p: Principal, tenant: str, brand: str, d: dict[str, Any]) -> dict[str, Any]:
    _open(lib, p, tenant, brand, write=True)
    body, seen = _clean(d["body"]), d["kind"] == "observed"
    if not body or len(body) < 3:
        raise ClientError(422, "VALIDATION_FAILED", "write down what you saw or concluded")
    url = _address(d.get("evidence_url"))
    if seen and not (url or d.get("entry_id")):
        raise ClientError(422, "EVIDENCE_REQUIRED", "an observation needs its evidence: the address, or an entry of the library")
    if seen and not d.get("observed_on"):
        raise ClientError(422, "VALIDATION_FAILED", "say on which day this was seen")
    if seen and (d["based_on"] or d.get("certainty")):
        raise ClientError(422, "VALIDATION_FAILED", "an observation is not based on other notes; write a conclusion instead")
    if not seen and (not d["based_on"] or not d.get("certainty")):
        raise ClientError(422, "BASIS_REQUIRED", "a conclusion names the observations it comes from and how sure it is")
    if (d.get("metric") is None) != (d.get("metric_value") is None) or (d.get("metric") and not seen):
        raise ClientError(422, "VALIDATION_FAILED", "a measured value needs its name and its number, and belongs to an observation")
    with lib.db.scoped(tenant, brand) as conn:
        par = {"t": tenant, "b": brand, "c": d["competitor_id"]}
        if conn.execute(text("SELECT 1 FROM competitors WHERE competitor_id=:c AND tenant_id=:t AND brand_id=:b"), par).first() is None:
            raise ClientError(404, "NOT_FOUND", "this competitor does not exist here")
        if seen and conn.execute(text("SELECT CAST(:d AS date) > current_date + 1"), {"d": _day(d["observed_on"])}).scalar():
            raise ClientError(422, "VALIDATION_FAILED", "this day has not come yet")
        if d.get("entry_id") and conn.execute(text("SELECT 1 FROM knowledge_entries WHERE entry_id=:e AND tenant_id=:t AND status <> 'deleted'"
                                                   " AND (brand_id IS NULL OR brand_id=:b)"), {**par, "e": d["entry_id"]}).first() is None:
            raise ClientError(404, "NOT_FOUND", "this entry of the library does not exist here")  # the row policy hides other brands' entries
        if not seen:
            good = {n["note_id"] for n in _notes(conn, tenant, brand, "n.competitor_id=:c AND n.kind='observed'", par) if n["holds"]}
            if set(d["based_on"]) - good:
                raise ClientError(422, "BASIS_REQUIRED", "a conclusion rests on observations at this competitor that are not withdrawn")
        nid = str(conn.execute(text(
            "INSERT INTO competitor_notes (tenant_id, brand_id, competitor_id, kind, aspect, body, evidence_url, entry_id, metric, metric_value,"
            " observed_on, based_on, certainty, synthetic, created_by) VALUES (:t, :b, :c, :k, :as, :bo, :u, CAST(:e AS uuid), :me, :mv, CAST(:od AS date),"
            " CAST(:ba AS uuid[]), :ce, :sy, :a) RETURNING note_id"),
            {**par, "k": d["kind"], "as": d["aspect"], "bo": body, "u": url, "e": d.get("entry_id"), "me": _clean(d.get("metric"), 80),
             "mv": d.get("metric_value"), "od": d.get("observed_on") if seen else None, "ba": list(dict.fromkeys(d["based_on"])), "ce": d.get("certainty"),
             "sy": d["synthetic"], "a": p.actor_id}).scalar_one())
    with lib.db.scoped(tenant) as conn:
        audit_both(conn, lib.settings, p, tenant, "client.competitors.noted", nid, {"note_id": nid, "brand_id": brand, "kind": d["kind"], "aspect": d["aspect"]})
    return book(lib, p, tenant, brand)


def _day(s: str) -> str:
    from datetime import date

    try:
        return date.fromisoformat(s).isoformat()
    except ValueError:
        raise ClientError(422, "VALIDATION_FAILED", "this is not a day of the calendar") from None


def withdraw(lib: Library, p: Principal, tenant: str, brand: str, note_id: str, reason: str) -> dict[str, Any]:
    _open(lib, p, tenant, brand, write=True)
    with lib.db.scoped(tenant, brand) as conn:
        n = conn.execute(text("UPDATE competitor_notes SET status='withdrawn', withdrawn_by=:a, withdrawn_at=now(), withdrawn_reason=:r WHERE note_id=:n"
                              " AND tenant_id=:t AND brand_id=:b AND status='active'"),
                         {"a": p.actor_id, "r": reason.strip()[:500], "n": uuid_or_422(note_id, "note_id"), "t": tenant, "b": brand}).rowcount
    if not n:
        raise ClientError(404, "NOT_FOUND", "this note does not exist here or was withdrawn already")
    with lib.db.scoped(tenant) as conn:
        audit_both(conn, lib.settings, p, tenant, "client.competitors.withdrawn", note_id, {"note_id": note_id, "brand_id": brand, "reason": reason[:500]})
    return book(lib, p, tenant, brand)


def hand_over(lib: Library, p: Principal, tenant: str, brand: str, *, request_key: str | None = None) -> dict[str, Any]:
    """Put the study into the library, as its next version when there is one. Another person approves it there."""
    _open(lib, p, tenant, brand, write=True)
    comps, notes, st = _book(lib, p, tenant, brand)
    if not st["enough"]:
        raise ClientError(409, "NOT_ENOUGH_YET", st["reason"])
    with lib.db.scoped(tenant) as conn:
        name = conn.execute(text("SELECT name FROM brands WHERE brand_id=:b AND tenant_id=:t"), {"b": brand, "t": tenant}).scalar_one()
    body = to_text(name, comps, notes, st)
    if st["entry_id"]:
        return lib.new_version(p, "client", tenant, st["entry_id"], {"text": body}, request_key=request_key)
    return lib.feed(p, "client", tenant, {"text": body, "title": f"What we see at competitors of {name}", "brand_id": brand, "purpose": "competitors", "study": True,
                                          "tags": [STUDY_TAG], "permission_basis": "client_supplied",
                                          "ai_use": "allowed", "ai_use_note": "the team wrote it and handed it over for the agents",
                                          "synthetic": all(n["synthetic"] for n in notes)}, request_key=request_key)


def for_context(conn: Connection, tenant: str, brand: str, competitor_ids: list[str]) -> dict[str, dict[str, list[str]]]:
    """Per competitor the notes that hold, seen and concluded apart, for the context of the brand's agents."""
    out: dict[str, dict[str, list[str]]] = {c: {"seen": [], "concluded": []} for c in competitor_ids}
    for n in _notes(conn, tenant, brand):
        if n["holds"] and n["competitor_id"] in out:
            to = out[n["competitor_id"]]["seen" if n["kind"] == "observed" else "concluded"]
            if len(to) < 8:
                to.append(f"{ASPECTS[n['aspect']]}: {n['body'][:300]}")
    return out


def build_competitor_book_router(svc: Any) -> APIRouter:
    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.memory.feed_work import work_off

    r = APIRouter(tags=["competitor-book"], responses=STANDARD_ERRORS)

    def lib() -> Library:
        return Library(svc.db, svc.settings)

    @r.get(BASE, response_model=CompetitorBook, operation_id="competitor_book")
    def read(tenant_id: str, brand_id: str, authorization: Auth = None):
        return guarded(book, lib(), svc.principal(authorization, client_ok=True), tenant_id, brand_id)

    @r.post(BASE + "/competitors", response_model=CompetitorBook, status_code=201, operation_id="competitor_book_add")
    def add(tenant_id: str, brand_id: str, body: RivalIn, authorization: Auth = None):
        return guarded(save_competitor, lib(), svc.principal(authorization), tenant_id, brand_id, body.model_dump())

    @r.put(BASE + "/competitors/{competitor_id}", response_model=CompetitorBook, operation_id="competitor_book_edit")
    def edit(tenant_id: str, brand_id: str, competitor_id: str, body: RivalIn, authorization: Auth = None):
        return guarded(save_competitor, lib(), svc.principal(authorization), tenant_id, brand_id, body.model_dump(), competitor_id)

    @r.post(BASE + "/notes", response_model=CompetitorBook, status_code=201, operation_id="competitor_book_note")
    def note(tenant_id: str, brand_id: str, body: RivalNoteIn, authorization: Auth = None):
        return guarded(add_note, lib(), svc.principal(authorization), tenant_id, brand_id, body.model_dump())

    @r.post(BASE + "/notes/{note_id}/withdraw", response_model=CompetitorBook, operation_id="competitor_book_withdraw")
    def take_back(tenant_id: str, brand_id: str, note_id: str, body: RivalReason, authorization: Auth = None):
        return guarded(withdraw, lib(), svc.principal(authorization), tenant_id, brand_id, note_id, body.reason)

    @r.post(BASE + "/study", response_model=LibraryFed, status_code=202, operation_id="competitor_book_study")
    def to_library(tenant_id: str, brand_id: str, tasks: BackgroundTasks, authorization: Auth = None, idempotency_key: Auth = None):
        out = guarded(hand_over, lib(), svc.principal(authorization), tenant_id, brand_id, request_key=idem(idempotency_key))
        job = out.get("job")
        if job and not job.get("finished_at") and load_worker_config().dispatch != "queue":
            tasks.add_task(work_off, svc.db, svc.settings, "client", tenant_id, job["job_id"])
        return out

    return r


__all__ = ["build_competitor_book_router", "for_context", "study"]

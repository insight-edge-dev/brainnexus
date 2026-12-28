"""Registry store (migration 0014_registries). Deterministic code decides who may write and what counts.

* ``record`` / ``revoke``: a human internal author (``brand_editor`` or ``publisher``; client principals are refused
  before this point). A REVOKE applies at once (the safe direction) and needs no review.
* ``review``: a human ``sandbox_approver`` who is not the author (also enforced by a DB trigger).
* ``resolve``: per subject, the latest non-synthetic entry decides. ACTIVE only when it is an APPROVED RECORD;
  PENDING_REVIEW, REJECTED, REVOKED and unknown subjects never count.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Collection, Iterable
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.authz import Principal, property_in_scope
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.separation import is_same_person, own_accounts, verdict
from brain_nexus.infra.db import Database
from brain_nexus.publishing import made_public
from brain_nexus.publishing.registries import growth

Registry = Literal["consent", "destination", "link_rule", "callback_source", "journey", "metric", "visit_rule", "made_public",
                   "next_step", "discovery", "audience", "origin", "platform_rules", "playlist", "page_look"]
REGISTRIES: tuple[str, ...] = ("consent", "destination", "link_rule", "callback_source", "journey", "metric", "visit_rule", "made_public",
                               "next_step", "discovery", "audience", "origin", "platform_rules", "playlist", "page_look")
AUTHOR_ROLES = frozenset({"brand_editor", "publisher"})
REVIEWER_ROLE = "sandbox_approver"
PLATFORM_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{2,59}")


class RegistryError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _https(url: Any) -> bool:
    try:
        u = urlsplit(url if isinstance(url, str) and len(url) <= 500 else "")
    except ValueError:
        return False
    return u.scheme == "https" and bool(u.hostname) and not u.username and not u.password


def _sha(body: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def validate(registry: str, subject_key: str, action: str, value: dict[str, Any]) -> dict[str, Any]:
    """Return the normalized value or raise ``RegistryError(422)``. Keys are fixed per registry; nothing else."""
    if registry not in REGISTRIES:
        raise RegistryError(404, "NOT_FOUND", "unknown registry")
    if registry == "destination":
        if not _https(subject_key):
            raise RegistryError(422, "VALIDATION_FAILED", "a destination subject is an https URL without credentials")
    elif registry == "link_rule" and not PLATFORM_RE.fullmatch(subject_key):
        raise RegistryError(422, "VALIDATION_FAILED", "a link-rule subject is a platform id (lowercase)")
    elif registry in ("callback_source", "journey", "playlist") and not NAME_RE.fullmatch(subject_key):
        raise RegistryError(422, "VALIDATION_FAILED", "a name has 3-60 small letters, digits and hyphens")
    elif registry == "metric" and not _figure(subject_key):
        raise RegistryError(422, "VALIDATION_FAILED", "name a figure this system stores, for example youtube:views")
    elif registry == "visit_rule" and subject_key != "qualified-visit":
        raise RegistryError(422, "VALIDATION_FAILED", "the only definition here is qualified-visit")
    if action == "REVOKE":
        if value:
            raise RegistryError(422, "VALIDATION_FAILED", "a revocation carries no value")
        return {}
    allowed = {"consent": {"basis", "purpose", "pages"}, "destination": {"regulated", "purpose", "languages", "platforms", "replacement", "notice", "forms"}, "link_rule": {"links_allowed"},
               "callback_source": {"provider", "provider_account", "destination", "key_ref"},
               "journey": {"name", "job_id", "destination", "source", "consent", "expires_on"},
               "metric": {"label", "unit", "counts", "window", "source_url", "numerator", "denominator", "refresh", "split_by", "permission"},
               "visit_rule": {"label", "meaning"},
               "next_step": {"purpose", "need", "step", "words", "where", "destination", "notice", "account_id"},
               "discovery": {"account_id", "place", "words", "locale", "found", "position", "seen_on"},
               "audience": {"what_was_seen", "seen_on", "until"},
               "origin": {"job_id", "basis"},
               "platform_rules": {"source_url", "looked_on", "until", "sha256", "follows", "applies_to", "trading_calls"},
               "playlist": {"title", "about", "account_id", "videos"},
               "page_look": {"looked_on", "page_sha256", "device", "notice", "touch", "form", "thanks", "remark"},
               "made_public": {"url", "public_at"}}[registry]
    extra = set(value) - allowed
    if extra:
        raise RegistryError(422, "VALIDATION_FAILED", f"unknown value field(s) {sorted(extra)}")
    if registry in ("callback_source", "journey"):
        return _measured(registry, value)
    if registry == "metric":
        return _meaning(subject_key, value)
    if registry in ("made_public", "next_step", "discovery", "audience", "origin", "platform_rules", "playlist", "page_look"):
        from brain_nexus.core.guardian import page_look
        from brain_nexus.publishing import platform_rules, playlists, result_origin

        try:
            return {"made_public": made_public.value, "next_step": growth.next_step, "discovery": growth.discovery,
                    "audience": growth.audience, "origin": result_origin.value, "platform_rules": platform_rules.value,
                    "playlist": playlists.value, "page_look": page_look.value}[registry](subject_key, value)
        except ValueError as e:
            raise RegistryError(422, "VALIDATION_FAILED", str(e)) from None
    if registry == "visit_rule":  # what the website counts as a qualified visit; every approved entry is a version of its own
        for field, low, high in (("label", 2, 60), ("meaning", 10, 300)):
            if not isinstance(value.get(field), str) or not low <= len(value[field].strip()) <= high:
                raise RegistryError(422, "VALIDATION_FAILED", f"{field} has {low} to {high} characters")
        return {k: value[k].strip() for k in ("label", "meaning")}
    if registry == "consent":
        out = {k: value.get(k) for k in ("basis", "purpose")}
        if not all(isinstance(v, str) and 3 <= len(v.strip()) <= 200 for v in out.values()):
            raise RegistryError(422, "VALIDATION_FAILED", "consent needs a basis and a purpose (3-200 characters)")
        if not isinstance(value.get("pages", False), bool):
            raise RegistryError(422, "VALIDATION_FAILED", "pages is a boolean: the consent also covers which registered pages one visit opens")
        return {**{k: v.strip() for k, v in out.items()}, **({"pages": True} if value.get("pages") else {})}
    if registry == "destination":
        reg = value.get("regulated", False)
        if not isinstance(reg, bool):
            raise RegistryError(422, "VALIDATION_FAILED", "regulated is a boolean")
        why = value.get("purpose")  # Mission 45: what the page is for; the text of a fitting piece leads to it
        if why is not None and not (isinstance(why, str) and 3 <= len(why.strip()) <= 200):
            raise RegistryError(422, "VALIDATION_FAILED", "what the page is for has 3-200 characters")
        try:
            more = growth.page_details(subject_key, value)
        except ValueError as e:
            raise RegistryError(422, "VALIDATION_FAILED", str(e)) from None
        return {"regulated": reg, **({"purpose": why.strip()} if why else {}), **more}
    la = value.get("links_allowed")
    if not isinstance(la, bool):
        raise RegistryError(422, "VALIDATION_FAILED", "links_allowed is a boolean")
    return {"links_allowed": la}


def _figure(subject: str) -> bool:
    from brain_nexus.publishing.youtube.analytics import SNAKE, UNITS

    platform, _, name = subject.partition(":")
    return platform == "youtube" and name in {SNAKE.get(m, m) for m in UNITS}


def _meaning(subject: str, v: dict[str, Any]) -> dict[str, Any]:
    """What a figure counts, in the words of a person who read the platform's own description. The unit is the stored one."""
    from brain_nexus.publishing.youtube.analytics import SNAKE, UNITS

    unit = {SNAKE.get(m, m): u for m, u in UNITS.items()}[subject.partition(":")[2]]
    for field, low, high, optional in (("label", 2, 60, False), ("counts", 10, 300, False), ("window", 3, 100, True)):
        if v.get(field) is None and optional:
            continue
        if not isinstance(v.get(field), str) or not low <= len(v[field].strip()) <= high:
            raise RegistryError(422, "VALIDATION_FAILED", f"{field} has {low} to {high} characters")
    if v.get("unit", unit) != unit:
        raise RegistryError(422, "UNIT_DOES_NOT_FIT", f"this figure is stored in {unit}")
    if not _https(v.get("source_url")):
        raise RegistryError(422, "VALIDATION_FAILED", "give the https address where the platform describes this figure")
    try:
        more = growth.figure_details(unit, v)
    except ValueError as e:
        raise RegistryError(422, "VALIDATION_FAILED", str(e)) from None
    return {"label": v["label"].strip(), "unit": unit, "counts": v["counts"].strip(), "window": (v.get("window") or "").strip() or None,
            "source_url": v["source_url"], **more}


def _measured(registry: str, v: dict[str, Any]) -> dict[str, Any]:
    """The value of a callback source or a journey (Mission 45). A key is named, never given."""
    from brain_nexus.publishing.conversions import KEY_REF

    def need(ok: bool, message: str) -> None:
        if not ok:
            raise RegistryError(422, "VALIDATION_FAILED", message)

    need(_https(v.get("destination")), "the page is an https address without credentials")
    if registry == "callback_source":
        need(isinstance(v.get("provider"), str) and NAME_RE.fullmatch(v["provider"]) is not None, "the provider is a short name such as own-website")
        need(isinstance(v.get("provider_account"), str) and re.fullmatch(r"[A-Za-z0-9._:/-]{1,120}", v["provider_account"]) is not None,
             "the account is the name of the website or shop at the provider")
        need(isinstance(v.get("key_ref"), str) and KEY_REF.fullmatch(v["key_ref"]) is not None,
             "give the NAME of the key on the server, BN_CALLBACK_KEY_…, never the key itself")
        return {k: v[k] for k in ("provider", "provider_account", "destination", "key_ref")}
    need(isinstance(v.get("name"), str) and 1 <= len(v["name"].strip()) <= 120, "a journey needs a name")
    try:
        job, until = str(uuid.UUID(str(v.get("job_id")))), date.fromisoformat(str(v.get("expires_on")))
    except ValueError:
        raise RegistryError(422, "VALIDATION_FAILED", "a journey names one publication and its last day (YYYY-MM-DD)") from None
    need(until <= datetime.now(timezone.utc).date() + timedelta(days=366), "a journey lasts at most one year")
    need(isinstance(v.get("consent"), str) and bool(v["consent"].strip()), "a journey names the recorded consent to measure")
    need(v.get("source") is None or isinstance(v["source"], str) and NAME_RE.fullmatch(v["source"]) is not None, "the source is a registered name")
    return {"name": v["name"].strip(), "job_id": job, "destination": v["destination"], "source": v.get("source"), "consent": v["consent"].strip(),
            "expires_on": until.isoformat()}


def _facts(conn: Any, tenant: str, brand: str, registry: str, subject: str, value: dict[str, Any], bind: bool) -> None:
    """A journey, a source, a next step or a video made public must fit what is published and registered now: when it is recorded and when it is approved."""
    from brain_nexus.publishing import conversions, destinations

    if registry == "journey" and (bad := conversions.refusal(conn, tenant, brand, value, datetime.now(timezone.utc).date())):
        raise RegistryError(409, *bad)
    if registry == "made_public" and (bad := made_public.refusal(conn, tenant, brand, subject, value, datetime.now(timezone.utc))):
        raise RegistryError(409, *bad)
    if registry == "next_step" and (bad := growth.step_refusal(conn, tenant, brand, subject, value)):
        raise RegistryError(409, *bad)
    if registry == "origin":
        from brain_nexus.publishing import result_origin

        if (bad := result_origin.refusal(conn, tenant, brand, subject, value)):
            raise RegistryError(409, *bad)
    if registry == "playlist":
        from brain_nexus.publishing import playlists

        if (bad := playlists.refusal(conn, tenant, brand, value)):
            raise RegistryError(409, *bad)
    if registry == "page_look":
        from brain_nexus.core.guardian import page_look

        if (bad := page_look.refusal(conn, tenant, brand, subject, value)):
            raise RegistryError(409, *bad)
    if registry == "audience" and (bad := growth.account_refusal(conn, tenant, brand, subject)):
        raise RegistryError(409, *bad)
    if registry == "discovery" and (bad := growth.account_refusal(conn, tenant, brand, value["account_id"])):
        raise RegistryError(409, *bad)
    if registry == "destination" and value.get("replacement") and destinations.unregistered(conn, tenant, brand, [value["replacement"]]):
        raise RegistryError(409, destinations.NOT_REGISTERED, "the page that takes its place is not registered and approved itself")
    if registry == "callback_source":
        if destinations.unregistered(conn, tenant, brand, [value["destination"]]):
            raise RegistryError(409, destinations.NOT_REGISTERED, "the page of this source is not registered and approved")
        if bind and not conversions.bind_account(conn, tenant, brand, value["provider"], value["provider_account"]):
            raise RegistryError(409, "ACCOUNT_OF_ANOTHER_BRAND", "another brand already uses this account of the provider")


NOT_YOURS = "this does not belong to your property alone: somebody who works for the whole brand changes it"


def _property(conn: Any, tenant: str, brand: str, registry: str, subject: str, value: dict[str, Any]) -> str | None:
    """The property of the publication, the channel or the piece an entry is about; ``None``: it is about the whole brand."""
    job = subject if registry == "made_public" else value.get("job_id") if registry in ("journey", "origin") else None
    account = subject if registry == "audience" else value.get("account_id") if registry in ("discovery", "playlist") else None
    run = growth._run(conn, tenant, brand, subject) if registry == "next_step" and growth.PIECE.fullmatch(subject) else None
    table, key, ref = (("publication_jobs", "job_id", job) if job else ("social_accounts", "account_id", account) if account else
                       ("brain_executions", "execution_id", str(run["execution_id"]) if run else None))
    if ref is None:
        return None
    return conn.execute(text(f"SELECT property_id FROM {table} WHERE tenant_id=:t AND brand_id=:b AND {key}::text=:r"),
                        {"t": tenant, "b": brand, "r": ref}).scalar()


def theirs(conn: Any, p: Principal, brand: str, registry: str, subject: str, value: dict[str, Any] | None = None) -> bool:
    """May this person change this entry? Somebody limited to a property: only when everything ever recorded under this name, and what
    is recorded now, is about that property. What is about the whole brand is changed by people of the whole brand."""
    if property_in_scope(p, None):
        return True
    t = p.scope.tenant_id
    known = list(conn.execute(text("SELECT value FROM registry_entries WHERE tenant_id=:t AND brand_id=:b AND registry=:r AND subject_key=:s AND"
                                   " action='RECORD' AND NOT synthetic"), {"t": t, "b": brand, "r": registry, "s": subject}).scalars())
    return all(property_in_scope(p, _property(conn, t, brand, registry, subject, v)) for v in [*known, *([value] if value else [])] or [{}])


def _author_role(p: Principal) -> str:
    if not p.human:
        raise RegistryError(403, "FORBIDDEN", "registry entries are made by a human only")
    roles = sorted(p.roles & AUTHOR_ROLES)
    if not roles:
        raise RegistryError(403, "FORBIDDEN", "registry entries need the brand_editor or publisher role")
    return roles[0]


class RegistryStore:
    def __init__(self, db: Database):
        self.db = db

    # ---- writes -----------------------------------------------------------------------------------
    def _insert(self, p: Principal, brand_id: str, registry: str, subject_key: str, action: str,
                value: dict[str, Any], note: str | None, *, synthetic: bool = False,
                author_role: str | None = None) -> dict[str, Any]:
        role = author_role if synthetic and author_role else _author_role(p)
        val = validate(registry, subject_key, action, value)
        eid = uuid.uuid4()
        body = {"entry_id": str(eid), "tenant_id": p.scope.tenant_id, "brand_id": brand_id, "registry": registry,
                "subject_key": subject_key, "action": action, "value": val, "note": note, "author_id": p.actor_id,
                "synthetic": synthetic}
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            if not synthetic and not theirs(conn, p, brand_id, registry, subject_key, val):
                raise RegistryError(403, "SCOPE_DENIED", NOT_YOURS)
            if action == "RECORD" and not synthetic:
                _facts(conn, p.scope.tenant_id, brand_id, registry, subject_key, val, bind=True)
            conn.execute(text(
                "INSERT INTO registry_entries (entry_id, tenant_id, brand_id, registry, subject_key, action, value,"
                " note, author_id, author_role, author_human, synthetic, entry_sha256)"
                " VALUES (:e, :t, :b, :r, :k, :a, CAST(:v AS jsonb), :n, :au, :ar, :h, :s, :sha)"),
                {"e": eid, "t": p.scope.tenant_id, "b": brand_id, "r": registry, "k": subject_key, "a": action,
                 "v": json.dumps(val), "n": note, "au": p.actor_id, "ar": role, "h": p.human, "s": synthetic,
                 "sha": _sha(body)})
        return self.entry(p.scope.tenant_id, brand_id, str(eid))

    def record(self, p: Principal, brand_id: str, registry: str, subject_key: str, value: dict[str, Any],
               note: str | None = None) -> dict[str, Any]:
        return self._insert(p, brand_id, registry, subject_key, "RECORD", value, note)

    def revoke(self, p: Principal, brand_id: str, registry: str, subject_key: str,
               note: str | None = None) -> dict[str, Any]:
        return self._insert(p, brand_id, registry, subject_key, "REVOKE", {}, note)

    @staticmethod
    def _why_not(p: Principal, tenant_id: str, e: dict[str, Any], own: Collection[str], *, synthetic: bool = False) -> str | None:
        """Why this person may not check this entry now, or nothing: asked by the decision and by everything that shows an entry."""
        if p.scope.tenant_id != tenant_id or (not synthetic and (not p.human or REVIEWER_ROLE not in p.roles)):
            return "ROLE"
        if e["author_id"] in own:
            return "OWN_WORK"
        return "NOT_OPEN" if e["action"] != "RECORD" or e["review"] is not None or e["synthetic"] != synthetic else None

    def say(self, p: Principal, tenant_id: str, brand_id: str, shown: Iterable[dict[str, Any] | None]) -> None:
        """Adds to each shown record of an entry (its ``entry_id``) whether this person may check it (``SecondPerson``)."""
        records = [x for x in shown if x]
        if not records:
            return
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(self._SELECT + " WHERE e.entry_id = ANY(:i)"), {"i": [uuid.UUID(str(x["entry_id"])) for x in records]}).mappings()
            known = {e["entry_id"]: e for e in map(self._view, rows)}
            mine = [e for e in known.values() if self._why_not(p, tenant_id, e, ()) is None]
            own = own_accounts(conn, tenant_id, p, {e["author_id"] for e in mine})
            other = {e["entry_id"] for e in mine if not theirs(conn, p, brand_id, e["registry"], e["subject_key"])}
        for x in records:
            e = known.get(str(x["entry_id"]))
            why = "NOT_OPEN" if e is None else self._why_not(p, tenant_id, e, own)
            x.update(verdict("OTHER_PROPERTY" if why is None and str(x["entry_id"]) in other else why))

    def review(self, p: Principal, brand_id: str, entry_id: str, decision: Literal["APPROVED", "REJECTED"],
               note: str | None = None, *, synthetic: bool = False) -> dict[str, Any]:
        if not synthetic and (not p.human or REVIEWER_ROLE not in p.roles):
            raise RegistryError(403, "FORBIDDEN", "a registry review needs a human sandbox_approver")
        e = self.entry(p.scope.tenant_id, brand_id, entry_id)
        if e is None:
            raise RegistryError(404, "NOT_FOUND", "registry entry not found")
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            if not synthetic and not theirs(conn, p, brand_id, e["registry"], e["subject_key"]):
                raise RegistryError(403, "SCOPE_DENIED", NOT_YOURS)
            own = (e["author_id"],) if is_same_person(conn, p.scope.tenant_id, p, e["author_id"]) else ()
        why = self._why_not(p, p.scope.tenant_id, e, own, synthetic=synthetic)
        if why == "OWN_WORK":
            raise RegistryError(409, "SELF_REVIEW", "the author of a registry entry can never review it (R16-02)")
        if e["action"] != "RECORD":
            raise RegistryError(409, "NOT_REVIEWABLE", "a revocation applies at once and is not reviewed")
        if e["review"] is not None:
            raise RegistryError(409, "ALREADY_DECIDED", f"this entry is already {e['review']['decision']}")
        if why is not None:
            raise RegistryError(409, "SYNTHETIC_MISMATCH", "a synthetic entry is reviewed only by a fixture")
        try:
            with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
                if decision == "APPROVED" and not synthetic:
                    _facts(conn, p.scope.tenant_id, brand_id, e["registry"], e["subject_key"], e["value"], bind=False)
                conn.execute(text(
                    "INSERT INTO registry_reviews (review_id, tenant_id, brand_id, entry_id, decision, reviewer_id,"
                    " reviewer_role, reviewer_human, synthetic, note)"
                    " VALUES (:r, :t, :b, :e, :d, :rv, :role, :h, :s, :n)"),
                    {"r": uuid.uuid4(), "t": p.scope.tenant_id, "b": brand_id, "e": uuid.UUID(entry_id),
                     "d": decision, "rv": p.actor_id, "role": REVIEWER_ROLE, "h": p.human, "s": synthetic,
                     "n": note})
        except DBAPIError as ex:  # unique entry_id (a concurrent review) or the guard trigger
            raise RegistryError(409, "ALREADY_DECIDED" if "unique" in str(ex.orig).lower() else "REVIEW_REFUSED",
                                "registry review refused") from None
        return self.entry(p.scope.tenant_id, brand_id, entry_id)  # type: ignore[return-value]

    # ---- reads ------------------------------------------------------------------------------------
    _SELECT = ("SELECT e.entry_id, e.registry, e.subject_key, e.action, e.value, e.note, e.author_id, e.author_role,"
               " e.synthetic, e.entry_sha256, e.created_at, r.decision, r.reviewer_id, r.created_at AS reviewed_at"
               " FROM registry_entries e LEFT JOIN registry_reviews r ON r.entry_id = e.entry_id")

    @staticmethod
    def _view(row: Any) -> dict[str, Any]:
        rv = None if row["decision"] is None else {"decision": row["decision"], "reviewer_id": row["reviewer_id"],
                                                   "reviewed_at": format_utc(row["reviewed_at"])}
        return {"entry_id": str(row["entry_id"]), "registry": row["registry"], "subject_key": row["subject_key"],
                "action": row["action"], "value": dict(row["value"] or {}), "note": row["note"],
                "author_id": row["author_id"], "author_role": row["author_role"], "synthetic": row["synthetic"],
                "entry_sha256": row["entry_sha256"], "created_at": format_utc(row["created_at"]), "review": rv}

    def entry(self, tenant_id: str, brand_id: str, entry_id: str) -> dict[str, Any] | None:
        try:
            eid = uuid.UUID(entry_id)
        except ValueError:
            return None
        with self.db.scoped(tenant_id, brand_id) as conn:
            row = conn.execute(text(self._SELECT + " WHERE e.entry_id = :e"), {"e": eid}).mappings().first()
        return None if row is None else self._view(row)

    def history(self, tenant_id: str, brand_id: str, registry: str, subject_key: str | None = None,
                limit: int = 100) -> list[dict[str, Any]]:
        q = self._SELECT + " WHERE e.registry = :r" + (" AND e.subject_key = :k" if subject_key else "")
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(q + " ORDER BY e.created_at DESC, e.entry_id DESC LIMIT :l"),
                                {"r": registry, "k": subject_key, "l": max(1, min(limit, 500))}).mappings().all()
        out = [self._view(r) for r in rows]
        latest: dict[tuple[str, bool], str] = {}
        for v in out:  # newest first: the first entry per (subject, synthetic) is the current one
            latest.setdefault((v["subject_key"], v["synthetic"]), v["entry_id"])
        for v in out:
            v["current"] = latest[(v["subject_key"], v["synthetic"])] == v["entry_id"]
            v["status"] = status_of(v)
        return out

    def resolve(self, tenant_id: str, brand_id: str, registry: str, keys: list[str]) -> dict[str, dict[str, Any]]:
        """Only ACTIVE (approved, current, non-synthetic) entries; any other subject is absent (deny by default)."""
        if not keys:
            return {}
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(
                self._SELECT + " WHERE e.registry = :r AND e.subject_key = ANY(:k) AND NOT e.synthetic"
                " ORDER BY e.created_at DESC, e.entry_id DESC"), {"r": registry, "k": list(keys)}).mappings().all()
        out: dict[str, dict[str, Any]] = {}
        seen: set[str] = set()
        for r in rows:
            v = self._view(r)
            if v["subject_key"] in seen:
                continue
            seen.add(v["subject_key"])
            if status_of(v) == "ACTIVE":
                out[v["subject_key"]] = v
        return out


def status_of(v: dict[str, Any]) -> str:
    if v["action"] == "REVOKE":
        return "REVOCATION"
    if v.get("current") is False:
        return "SUPERSEDED"
    if v["review"] is None:
        return "PENDING_REVIEW"
    return "ACTIVE" if v["review"]["decision"] == "APPROVED" and not v["synthetic"] else (
        "SYNTHETIC_NOT_COUNTED" if v["review"]["decision"] == "APPROVED" else "REJECTED")


__all__ = ["RegistryStore", "RegistryError", "REGISTRIES", "validate", "status_of"]

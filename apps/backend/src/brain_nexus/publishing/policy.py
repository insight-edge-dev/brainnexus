"""The publishing policy of one channel (Mission 47, PROPOSED ADR-0083): what may go out there at all. Migration 0127, append-only versions.

A named person with the right to give a GO sets it. It says in which languages and categories, on which days and hours of the channel, with what
quality score, how long after its approval, after how many tries, and whether the brand needs a cleared logo first. How often something is wanted
and may go out stays where it was (``format_settings``, the calendar): the page shows both. ``paused`` is the emergency stop of the channel: every
person with a part in releases can set it, only the person who may give a GO takes it back.

``refusal`` is asked with everything else about a piece (``manual_release._check_item``): for an upload of the application, before it and between its
parts, and at every step of a release by hand. Without a policy those keep the rules they had. A standing authorization does nothing without one.
The policy narrows. It opens nothing: approval, rights, GO, trial and limits are asked for as before.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core.authz import NOT_YOUR_PROPERTY, Principal, account_in_scope, property_in_scope
from brain_nexus.core.contracts import format_utc
from brain_nexus.publishing import day_limit

LANGUAGES = ("en", "hi")
RULES = ("languages", "categories", "days", "from_time", "to_time", "min_score", "needs_logo", "max_age_days", "max_attempts")
NO_RULES: dict[str, Any] = {"languages": None, "categories": None, "days": None, "from_time": None, "to_time": None, "min_score": None,
                            "needs_logo": False, "max_age_days": None, "max_attempts": 5}
MISSING = "POLICY_MISSING"
SENTENCE = {
    MISSING: "No publishing policy is set for this channel. Nothing goes out there on a standing permission.",
    "CHANNEL_PAUSED": "Publishing on this channel is stopped.",
    "LANGUAGE_NOT_ALLOWED": "The language of this piece is not one the policy of the channel allows.",
    "CATEGORY_NOT_ALLOWED": "The category of the brand is not one the policy of the channel allows.",
    "OUTSIDE_WINDOW": "The channel publishes only on the days and hours its policy names. It can go then.",
    "SCORE_TOO_LOW": "The quality score of this piece is missing or lower than the policy of the channel asks for.",
    "LOGO_MISSING": "The policy of the channel asks for an approved logo of the brand, and there is none that may be used today.",
    "PIECE_TOO_OLD": "This piece was finished longer ago than the policy of the channel allows. Make a new version.",
    "RETRY_LIMIT": "It was tried as often as the policy of the channel allows. A person looks at it."}
WAITS = frozenset({"OUTSIDE_WINDOW"})


def _error(*a: Any) -> Exception:
    from brain_nexus.publishing.release_platforms import ReleaseError  # it imports the engine, which asks ``routine`` and so this module

    return ReleaseError(*a)


def newest(conn: Connection, tenant: str, account: str) -> dict[str, Any] | None:
    r = conn.execute(text("SELECT * FROM publishing_policies WHERE tenant_id=:t AND account_id=:a ORDER BY version DESC LIMIT 1"),
                     {"t": tenant, "a": account}).mappings().first()
    return dict(r) if r else None


def in_window(p: Mapping[str, Any], at: datetime) -> bool:
    """``at`` on the clock of the channel. The first minute counts, the last does not; hours may go over midnight and then belong to the day they began."""
    clock = at.strftime("%H:%M")
    if p["from_time"] is not None:
        if not day_limit.in_quiet(clock, p["from_time"], p["to_time"]):
            return False
        if p["from_time"] > p["to_time"] and clock < p["to_time"]:
            at -= timedelta(days=1)
    return p["days"] is None or at.isoweekday() in p["days"]


def next_time(p: Mapping[str, Any], at: datetime, zone: Any) -> datetime:
    """The first moment from ``at`` on that lies in the window, in steps of 15 minutes."""
    at = at.astimezone(timezone.utc)
    for _ in range(8 * 24 * 4):
        if in_window(p, at.astimezone(zone)):
            return at
        at = at.replace(minute=at.minute // 15 * 15, second=0, microsecond=0) + timedelta(minutes=15)
    raise ValueError("the policy names no moment")  # refused when it is saved


def _facts(conn: Connection, job: Mapping[str, Any]) -> dict[str, Any]:
    """Of the run this piece came from: its score for publication and when a person approved it, else when it was finished."""
    r = conn.execute(text(
        "SELECT a.created_at AS made, (SELECT max(s.created_at) FROM approval_signoffs s WHERE s.tenant_id=a.tenant_id AND s.approval_id=a.approval_id"
        " AND s.decision='approve') AS approved, (SELECT jsonb_path_query_first(e.result, '$.stages[*].evidence.design.publication_score') FROM"
        " brain_executions e WHERE e.tenant_id=a.tenant_id AND e.brand_id=a.brand_id AND e.objective->>'kind'='production_run_b9c' AND"
        " e.result->'state'->>'approval_id'=a.approval_id::text ORDER BY e.created_at DESC LIMIT 1) AS score FROM approvals a WHERE a.tenant_id=:t"
        " AND a.approval_id=:a"), {"t": job["tenant_id"], "a": job["approval_id"]}).mappings().first()
    return dict(r) if r else {"made": None, "approved": None, "score": None}


def _category(conn: Connection, tenant: str, brand: str) -> Any:
    return conn.execute(text("SELECT node_id FROM brand_niche_selections WHERE tenant_id=:t AND brand_id=:b AND status='active' AND is_primary"),
                        {"t": tenant, "b": brand}).scalar()


def _under_way(conn: Connection, job: Mapping[str, Any]) -> bool:
    """Its first byte left, or a person holds the work order: the hour no longer matters."""
    a = {"t": job["tenant_id"], "j": uuid.UUID(str(job["job_id"]))}
    return conn.execute(text("SELECT 1 FROM application_uploads WHERE tenant_id=:t AND job_id=:j AND state='SENDING' UNION ALL SELECT 1 FROM"
                             " manual_releases WHERE tenant_id=:t AND job_id=:j AND way='by_hand' AND state='PLACED' LIMIT 1"), a).first() is not None


def refusal(conn: Connection, db: Any, job: Mapping[str, Any], *, now: datetime, asked: bool = False) -> str | None:
    """Why the policy of the channel does not let this job out now. ``asked``: people prepare its release for later, so the hour is not asked yet."""
    from brain_nexus.media.creative.references import logo_for
    from brain_nexus.publishing import destinations

    t, b = job["tenant_id"], job["brand_id"]
    p = newest(conn, t, job["account_id"])
    if p is None:
        return None
    if p["state"] == "paused":
        return "CHANNEL_PAUSED"
    if p["languages"] is not None and destinations.language_of(conn, t, job["approval_id"]) not in p["languages"]:
        return "LANGUAGE_NOT_ALLOWED"
    if p["categories"] is not None and _category(conn, t, b) not in p["categories"]:
        return "CATEGORY_NOT_ALLOWED"
    facts = _facts(conn, job)
    if p["min_score"] is not None and not (isinstance(facts["score"], (int, float)) and facts["score"] >= p["min_score"]):
        return "SCORE_TOO_LOW"
    done = facts["approved"] or facts["made"]
    if p["max_age_days"] is not None and (done is None or done + timedelta(days=p["max_age_days"]) < now):
        return "PIECE_TOO_OLD"
    if job["attempts"] > p["max_attempts"] or (job["attempts"] == p["max_attempts"] and job["state"] in ("PENDING", "HELD", "FAILED_RETRYABLE")):
        return "RETRY_LIMIT"
    if p["needs_logo"] and not logo_for(db, t, b, now.date()):
        return "LOGO_MISSING"
    if not asked and not in_window(p, now.astimezone(_zone(conn, t, job["account_id"]))) and not _under_way(conn, job):
        return "OUTSIDE_WINDOW"
    return None


def _zone(conn: Connection, tenant: str, account: str) -> Any:
    return day_limit.zone_of(conn.execute(text("SELECT timezone FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                                          {"t": tenant, "a": account}).scalar())


def _good(rules: Mapping[str, Any]) -> dict[str, Any]:
    """The rules as they are stored; a ``ReleaseError`` in plain words for everything that cannot be meant."""
    def no(words: str) -> None:
        raise _error(422, "VALIDATION_FAILED", words)

    r = {**NO_RULES, **{k: rules[k] for k in RULES if k in rules}}
    for k, most in (("languages", len(LANGUAGES)), ("categories", 50), ("days", 7)):
        if r[k] is not None:
            r[k] = sorted(set(r[k]), key=str)
            if not 1 <= len(r[k]) <= most:
                no("name at least one, or leave it open for all")
    if r["languages"] is not None and not set(r["languages"]) <= set(LANGUAGES):
        no("only English and Hindi are supported")
    if r["days"] is not None and not set(r["days"]) <= set(range(1, 8)):
        no("the days go from 1, Monday, to 7, Sunday")
    if (r["from_time"] is None) != (r["to_time"] is None) or r["from_time"] is not None and r["from_time"] == r["to_time"]:
        no("name a first and a last hour that differ, or neither")
    for k in ("from_time", "to_time"):
        if r[k] is not None:
            try:
                r[k] = time.fromisoformat(r[k]).strftime("%H:%M")
            except ValueError:
                no("write the hours like 09:00")
    return r


class Policies:
    """What people see and set. ``release`` proves the person (``manual_release``)."""

    def __init__(self, release: Any):
        self.release, self.engine, self.db = release, release.engine, release.engine.db

    def _accounts(self, conn: Connection, p: Principal, brand: str | None, account: str | None = None) -> list[dict[str, Any]]:
        rows = conn.execute(text(
            "SELECT account_id, brand_id, property_id, platform, display_name, timezone FROM social_accounts WHERE tenant_id=:t AND status <> 'archived' AND"
            " (CAST(:b AS text) IS NULL OR brand_id=:b) AND (CAST(:a AS text) IS NULL OR account_id=:a) ORDER BY platform, display_name, account_id"),
            {"t": p.scope.tenant_id, "b": p.scope.brand_id or brand, "a": account}).mappings().all()
        return [dict(r) for r in rows if account_in_scope(p, r["account_id"]) and (account is not None or property_in_scope(p, r["property_id"]))]

    def _one(self, conn: Connection, p: Principal, account: str) -> dict[str, Any]:
        got = self._accounts(conn, p, None, account)
        if not got:
            raise _error(404, "NOT_FOUND", "this channel was not found")
        if not property_in_scope(p, got[0]["property_id"]):
            raise _error(403, "SCOPE_DENIED", NOT_YOUR_PROPERTY)
        conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": got[0]["brand_id"]})
        return got[0]

    def _view(self, conn: Connection, a: Mapping[str, Any]) -> dict[str, Any]:
        from brain_nexus.publishing.live_upload import allowed_on

        p = newest(conn, a["tenant_id"], a["account_id"])
        limits = day_limit.current(conn, a["tenant_id"], a["brand_id"], a["account_id"])
        hours = day_limit.posting_times(conn, a["tenant_id"], a["brand_id"], a["account_id"], a["platform"]) or {}
        cat = _category(conn, a["tenant_id"], a["brand_id"])
        names = dict(conn.execute(text("SELECT node_id, name FROM taxonomy_nodes WHERE node_id = ANY(:n)"),
                                  {"n": [*((p or {}).get("categories") or []), *([cat] if cat else [])]}).all())
        open_ = conn.execute(text("SELECT count(*) FROM content_corrections WHERE tenant_id=:t AND brand_id=:b AND state='open' AND (property_id IS NULL OR"
                                  " property_id=:p)"), {"t": a["tenant_id"], "b": a["brand_id"], "p": a["property_id"]}).scalar_one()
        rules = {k: (p or NO_RULES)[k] for k in RULES}
        return {"account_id": a["account_id"], "account_name": a["display_name"], "brand_id": a["brand_id"], "platform": a["platform"],
                "timezone": day_limit.zone_of(a["timezone"]).key, "version": p["version"] if p else 0, "state": p["state"] if p else "none",
                "rules": {**rules, "categories": None if rules["categories"] is None else [str(c) for c in rules["categories"]]},
                "category_names": {str(k): v for k, v in names.items()}, "brand_category": str(cat) if cat else None,
                "reason": p["reason"] if p else None, "set_by": p["set_by"] if p else None, "set_at": format_utc(p["created_at"]) if p else None,
                "limits": [{"format": f, "per_day": r["per_day"], "weekly_target": r["weekly_target"]} for (_, f), r in sorted(limits.items())],
                "min_gap_minutes": hours.get("min_gap_minutes"), "quiet_from": hours.get("quiet_from"), "quiet_to": hours.get("quiet_to"),
                "open_corrections": open_, "publishes": allowed_on(a["platform"]) is not None}

    def view(self, p: Principal, brand: str | None) -> list[dict[str, Any]]:
        self.engine._internal(p)
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id or brand) as conn:
            out = []
            for a in self._accounts(conn, p, brand):
                conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": a["brand_id"]})
                out.append(self._view(conn, {**a, "tenant_id": p.scope.tenant_id}))
            return out

    def save(self, p: Principal, account: str, rules: Mapping[str, Any], *, reason: str, expected_version: int) -> dict[str, Any]:
        """The whole policy, as one new version. It also takes back a stop."""
        key = self.release._person(p, "release_human", None)
        good = _good(rules)
        with self.db.scoped(p.scope.tenant_id) as conn:
            a = {**self._one(conn, p, account), "tenant_id": p.scope.tenant_id}
            if good["categories"] is not None:
                known = conn.execute(text("SELECT node_id FROM taxonomy_nodes WHERE node_id::text = ANY(:n)"), {"n": [str(c) for c in good["categories"]]}).scalars().all()
                if len(known) != len(good["categories"]):
                    raise _error(422, "VALIDATION_FAILED", "one of the categories does not exist")
                good["categories"] = list(known)
            return self._write(conn, p, key, a, good, "active", reason, expected_version)

    def pause(self, p: Principal, account: str, reason: str) -> dict[str, Any]:
        """The emergency stop of one channel: at once, by every person with a part in releases, also where publishing is switched off."""
        role = next((r for r in ("release_human", "release_reviewer", "publisher") if r in p.roles), "release_human")
        key = self.release._person(p, role, None)
        with self.db.scoped(p.scope.tenant_id) as conn:
            a = {**self._one(conn, p, account), "tenant_id": p.scope.tenant_id}
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('policy:' || :a))"), {"a": account})
            old = newest(conn, p.scope.tenant_id, account)
            if old is not None and old["state"] == "paused":
                return self._view(conn, a)
            return self._write(conn, p, key, a, {k: (old or NO_RULES)[k] for k in RULES}, "paused", reason, old["version"] if old else 0)

    def _write(self, conn: Connection, p: Principal, key: str, a: Mapping[str, Any], rules: Mapping[str, Any], state: str, reason: str, before: int) -> dict[str, Any]:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('policy:' || :a))"), {"a": a["account_id"]})
        old = newest(conn, a["tenant_id"], a["account_id"])
        if (old["version"] if old else 0) != before:
            raise _error(409, "VERSION_CONFLICT", "somebody changed this meanwhile; reload and look at it again")
        try:
            conn.execute(text(
                "INSERT INTO publishing_policies (tenant_id, brand_id, account_id, version, state, languages, categories, days, from_time, to_time, min_score,"
                " needs_logo, max_age_days, max_attempts, reason, set_by, setter_key, session_id) VALUES (:t, :b, :a, :v, :st, :languages, CAST(:categories AS uuid[]),"
                " :days, :from_time, :to_time, :min_score, :needs_logo, :max_age_days, :max_attempts, :why, :u, :k, :s)"),
                {**rules, "t": a["tenant_id"], "b": a["brand_id"], "a": a["account_id"], "v": before + 1, "st": state, "why": reason, "u": p.actor_id, "k": key,
                 "s": p.session_id})
        except IntegrityError as e:
            raise _error(409, "VERSION_CONFLICT", "somebody changed this meanwhile; reload and look at it again") from e
        self.engine._audit(conn, a["tenant_id"], a["brand_id"], p.actor_id, "publication.policy_" + ("stopped" if state == "paused" else "set"), str(uuid.uuid4()),
                           {"account_id": a["account_id"], "version": before + 1, "reason": reason,
                            "rules": {k: [str(x) for x in v] if isinstance(v, list) else v for k, v in rules.items()}})
        return self._view(conn, a)


__all__ = ["LANGUAGES", "MISSING", "NO_RULES", "Policies", "RULES", "SENTENCE", "WAITS", "in_window", "newest", "next_time", "refusal"]

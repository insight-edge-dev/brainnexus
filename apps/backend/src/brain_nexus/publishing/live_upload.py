"""Whether the application itself may publish one piece now, for example a video on YouTube (Mission 47; PROPOSED, beyond RC4; closed by default). Migration 0127.

This is the one supported way to a real upload. It adds nothing to what a release by hand asks for and takes nothing away. In this order:

1. a staging or production server with ``BN_YOUTUBE_PUBLISH_ENABLED=1``, and the publisher worker: no other program sends (``sends``);
2. the installed build is signed and named people cleared it for exactly this place (T19, T47: ``release_records.clearances``), and no
   incident of this client, brand or of YouTube is open;
3. the first upload of a place is its single trial (T51): private, with a GO of its own, and its receipt read back from YouTube. The next
   one waits until a person recorded the trial as passed;
4. a GO (T50) for exactly this file, text, channel, visibility and time, after an independent review: ``manual_release`` with the way
   ``application``, the same three people and roles. Or, after the trial, a standing authorization of a named person: one channel and format
   (or one automation there), the category of the brand, a number per day, one visibility, if wanted a number in all and an end, and for every piece
   a passing, current AI verdict on exactly this version (``routine_verdict``; until that part is joined the answer is no). Whoever made, planned or automated the piece
   never gave it. Regulated or not clearly harmless content, paid promotion and content for children always need a GO of their own;
5. everything ``manual_release`` checks about the piece itself, read again: approval, rights, words, files, links, takeover, switches.

What differs from platform to platform stands in ``publishing.routes``; the examples above are those of YouTube.

``permission`` answers with a ``Permission`` or with the code of what is missing (``TEXT``: the words, and who can give it). The engine asks
before an attempt, the gate asks again when it decides and right before every request that counts. ``claim`` writes the upload down before
the first byte (``application_uploads``; the database refuses what does not fit); ``close`` ends it together with its job. Between the two
the outcome may be unknown: then only a lookup or a person settles it, and nothing is sent again.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.environment import ConfigError, canonical_env
from brain_nexus.core import approval_decision as AD
from brain_nexus.core import trading_signals
from brain_nexus.core.authz import Principal, account_in_scope, property_in_scope
from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.content_items import AUTOMATION_PREFIX
from brain_nexus.core.contracts import EvidenceReceipt, PublishRequest, format_utc
from brain_nexus.core.release_records import clearances
from brain_nexus.publishing import day_limit, near_repeat, platform_rules, policy, routine, routine_verdict
from brain_nexus.publishing.engine.service import CLOSED, EXECUTABLE, PublishingEngine, _sha
from brain_nexus.publishing.release_platforms import ReleaseError
from brain_nexus.publishing.routes import ROUTES

WAY, WHATSAPP = "application", "whatsapp"  # posted by hand: WhatsApp has no official way in for programs
LATE = timedelta(hours=4)
OWNER, REVIEWER, GO_GIVER, PUBLISHER, ADMIN, OPERATOR = (
    "the person who runs the server", "a release reviewer (not the maker, not the person who gives the GO)",
    "the named person who gives the GO", "a publisher", "a platform administrator", "a person who may connect channels")
# code -> what is missing, and who can give it
TEXT: dict[str, tuple[str, str]] = {
    "LIVE_PUBLISHING_OFF": ("Publishing on this platform by the application is switched off on this installation.", OWNER),
    "UPLOADS_RUN_IN_WORKER": ("Only the publisher worker of the server uploads. It sends this by itself when everything is there.", OWNER),
    "PROPERTY_REQUIRED": ("The channel belongs to no property yet.", ADMIN),
    "ACCOUNT_NOT_CONNECTED": ("No real channel is connected to this account.", OPERATOR),
    "RELEASE_NOT_CLEARED": ("The installed version is not cleared for this place: it needs the signature of the owner, the check on the test"
                            " server, the independent check, a launch check without a serious failure, and a started trial.",
                            "the named people of the release (page Releases)"),
    "INCIDENT_OPEN": ("An incident is open for this client, this brand or the platform.", "the people who repair and close incidents"),
    "GO_BEFORE_INCIDENT": ("There was a critical incident after the GO. Take this release back and ask for a new one: people look at it again.",
                           f"{PUBLISHER} asks again, then {REVIEWER} and {GO_GIVER}"),
    "TRIAL_WAITS": ("The first upload of this place is made. The next one waits until the trial is recorded as passed.",
                    "the person of the first check (page Releases), after looking at it on the platform"),
    "TRIAL_WITHOUT_UPLOAD": ("The trial of this version was passed without an upload by the application. A new trial has to be started for it.",
                             "the named people of the release (page Releases)"),
    "TRIAL_PRIVATE_ONLY": ("The first upload of a place is private. Plan it again as private.", PUBLISHER),
    "NEEDS_GO": ("Nobody has released exactly this video yet.", f"{PUBLISHER} asks for it, then {REVIEWER}, then {GO_GIVER}"),
    "GO_PENDING": ("The release is asked for, and people still have to review it and give the GO.", f"{REVIEWER}, then {GO_GIVER}"),
    "GO_FOR_SOMETHING_ELSE": ("The file, the words, the channel, the visibility or the time changed after the GO. It needs a new one.",
                              f"{PUBLISHER} asks again, then {REVIEWER} and {GO_GIVER}"),
    "NEEDS_OWN_GO": ("This piece never goes out on a standing permission: it is regulated, not clearly harmless, made for children or contains"
                     " paid promotion.", f"{PUBLISHER} asks for a release, then {REVIEWER} and {GO_GIVER}"),
    policy.MISSING: ("No publishing policy is set for this channel.", GO_GIVER),
    "BY_HAND_OFF": ("Posting by hand is switched off on this installation.", OWNER),
    "FIRST_POST_MISSING": ("The first real post of this channel has not been made and passed yet. People release that one each on their own.",
                           f"{PUBLISHER} asks for it, then {REVIEWER}, then {GO_GIVER}"),
    "AUTHORIZATION_ENDED": ("The standing permission of this channel and format was ended or is over.", GO_GIVER),
    "AUTHORIZATION_USED_UP": ("The standing permission of this channel and format is used up.", GO_GIVER),
    "AUTHORIZATION_DAY_FULL": ("The standing permission allows no more uploads today. It can go tomorrow, with a new time.", GO_GIVER),
    "OTHER_CATEGORY": ("The category of the brand is no longer the one the standing permission was given for.", GO_GIVER),
    "CATEGORY_NOT_ON_RECORD": ("No category is set for this brand. A standing permission is given for exactly one.", ADMIN),
    routine_verdict.NO_VERDICT: ("The AI review has not passed exactly this version, or its result is no longer current.",
                                 f"the AI review; or {PUBLISHER} asks for a release of its own, then {REVIEWER} and {GO_GIVER}"),
    routine_verdict.UNHEARD: ("This piece speaks, and nobody has listened to it yet. One person does that; then it goes out by itself.",
                              "somebody who approves pieces (the page of the piece, Check by AI agents)"),
    "AUTHORIZATION_NEEDS_TIME": ("A standing permission covers only videos with a planned time after it was given.", PUBLISHER),
    "TIME_PASSED": ("The planned time is over. Choose a new one.", PUBLISHER),
    "SAME_PERSON": ("The person who released this also had a part in making it.", "another person with the same role"),
    "SYNTHETIC_EVIDENCE": ("A record behind this release is not a real signed record.", "the named people of the release"),
    "PERMISSION_CHANGED": ("The permission changed while the upload was prepared. It is looked at again.", PUBLISHER),
    "ALREADY_PUBLISHED": ("This file was already posted to this channel.", PUBLISHER),
    "UPLOAD_NOT_SETTLED": ("It is not known yet what became of an earlier upload of this video.", PUBLISHER),
}
CODES = frozenset(TEXT)


BY_HAND = ("I allow the application to hand ordinary pieces of this channel to a publisher, who posts them, within these numbers, until I end it."
           " Regulated and unclear pieces still wait for a person.")


def allowed_on(platform: str) -> tuple[str, tuple[str, ...], tuple[str, ...]] | None:
    """(what a person confirms, formats, visibilities) of a standing permission on this platform; ``None``: there is none."""
    if platform == WHATSAPP:
        return BY_HAND, ("channel_update",), ("public",)
    return (r.statement, r.formats, r.visibilities) if (r := ROUTES.get(platform)) is not None else None


def own_record(kind: str, **facts: Any) -> tuple[str, str]:
    """(where, checksum) of a decision a signed-in person makes in the application: the record is the decision, so nobody types a file and its
    checksum. The checksum covers everything the person decided about."""
    said = {k: format_utc(v) if isinstance(v, datetime) else None if v is None else str(v) for k, v in facts.items()}
    return f"recorded in this application: {kind.lower()} by a signed-in person", _sha({"kind": kind, **said})


def incident(db: Any, conn: Connection, tenant: str, brand: str, platform: str, since: datetime | None = None) -> bool:
    """An open incident of the client or the brand, or one of the platform or of everything, which stands with the operator. ``since``: a critical one
    that began after this moment, also when it is closed by now."""
    q = "SELECT 1 FROM guardian_incidents WHERE tenant_id=:t AND " + ("state <> 'closed' AND (state = 'open' OR severity = 'critical')" if since is None
                                                                       else "severity = 'critical' AND opened_at > :s") + " AND "
    if conn.execute(text(q + "(brand_id IS NULL OR brand_id=:b) LIMIT 1"), {"t": tenant, "b": brand, "s": since}).first() is not None:
        return True
    with db.scoped(operator_tenant()) as own:
        return own.execute(text(q + "(scope_level='global' OR (scope_level='platform' AND scope_key=:pl) OR (scope_level='tenant' AND"
                                    " scope_key=:c) OR (scope_level='brand' AND scope_key=:b)) LIMIT 1"),
                           {"t": operator_tenant(), "c": tenant, "b": brand, "pl": platform, "s": since}).first() is not None


def go_before_incident(db: Any, conn: Connection, release: Mapping[str, Any], platform: str) -> bool:
    """Mission 48 (R3.6): what people released before a critical incident is looked at again after it."""
    at = conn.execute(text("SELECT max(created_at) FROM manual_release_decisions WHERE tenant_id=:t AND release_id=:r AND kind='GO'"),
                      {"t": release["tenant_id"], "r": release["release_id"]}).scalar()
    return at is not None and incident(db, conn, release["tenant_id"], release["brand_id"], platform, since=at)


@dataclass(frozen=True)
class Permission:
    basis: str  # GO | STANDING
    record_id: uuid.UUID
    manifest: str
    canary: bool
    channel: str
    visibility: str
    day: date
    evidence: tuple[EvidenceReceipt, ...]
    release_id: uuid.UUID | None = None
    authorization_id: uuid.UUID | None = None
    verdict: str | None = None  # the AI verdict a standing upload rests on


@dataclass(frozen=True)
class Place:
    record: dict[str, Any]
    canary: bool
    channel: str
    zone: ZoneInfo


class _No(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def visibility_of(job: Mapping[str, Any]) -> str:
    r = ROUTES.get(job["platform"])
    return str(job["content"].get("privacy_status") or (r.visibilities[0] if r else "public"))


def worker(job: Mapping[str, Any]) -> Principal:
    from brain_nexus.workflows.publication import machine_principal

    return machine_principal(job["tenant_id"], job["brand_id"])


@dataclass
class LiveUploads:
    engine: PublishingEngine
    config: Any
    transport: Any
    release: Any = None  # ``manual_release.ManualRelease``; set right after both exist
    environ: Mapping[str, str] | None = None
    routine: routine_verdict.RoutineRelease = routine_verdict.routine_release  # joined with ``core.ai_governance`` later; until then: no
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))

    # ---- is it open here ---------------------------------------------------------------------------------
    def env(self) -> Mapping[str, str]:
        return os.environ if self.environ is None else self.environ

    def on(self, platform: str) -> bool:
        """This installation is a server, and its switch for this platform is on."""
        try:
            here = canonical_env(self.env().get("BN_ENV"))
            same = here == canonical_env(self.engine.settings.env) and here in ("staging", "production")
        except ConfigError:
            return False
        return same and platform in ROUTES and ROUTES[platform].on(self)

    def sends(self, platform: str) -> bool:
        return self.on(platform) and ROUTES[platform].sends(self)

    def sends_any(self) -> bool:
        return any(self.sends(x) for x in ROUTES)

    def concerns(self, job: Mapping[str, Any]) -> bool:
        return self.on(job["platform"])

    # ---- the place ---------------------------------------------------------------------------------------
    def _incident(self, conn: Connection, tenant: str, brand: str, platform: str) -> bool:
        return incident(self.engine.db, conn, tenant, brand, platform)

    def by_hand(self, conn: Connection, tenant: str, brand: str, prop: str | None, account: str) -> Place | str:
        """The place of a WhatsApp channel whose first real post was made and passed, or the code of what is missing."""
        from brain_nexus.publishing.manual_release import closed_reasons

        if closed_reasons(self.engine.settings, self.environ):
            return "BY_HAND_OFF"
        if prop is None:
            return "PROPERTY_REQUIRED"
        found = clearances(conn, tenant, brand, prop, WHATSAPP)
        if not found:
            return "RELEASE_NOT_CLEARED"
        if self._incident(conn, tenant, brand, WHATSAPP):
            return "INCIDENT_OPEN"
        a = {"t": tenant, "a": account}
        link = conn.execute(text("SELECT channel_url FROM manual_releases WHERE tenant_id=:t AND account_id=:a AND outcome='PUBLISHED' ORDER BY updated_at DESC"
                                 " LIMIT 1"), a).scalar()
        passed = next((r for r in found if r["state"] == "passed"), None)
        if link is None or passed is None:
            return "FIRST_POST_MISSING"
        zone = day_limit.zone_of(conn.execute(text("SELECT timezone FROM social_accounts WHERE tenant_id=:t AND account_id=:a"), a).scalar())
        return Place(passed, False, link, zone)

    def place(self, conn: Connection, tenant: str, brand: str, prop: str | None, account: str, platform: str) -> Place | str:
        """The cleared place of this account, or the code of what is missing."""
        if not self.on(platform):
            return "LIVE_PUBLISHING_OFF"
        if prop is None:
            return "PROPERTY_REQUIRED"
        a = {"t": tenant, "a": account}
        channel = ROUTES[platform].channel(conn, tenant, account)
        if channel is None:
            return "ACCOUNT_NOT_CONNECTED"
        found = clearances(conn, tenant, brand, prop, platform)
        if not found:
            return "RELEASE_NOT_CLEARED"
        if self._incident(conn, tenant, brand, platform):
            return "INCIDENT_OPEN"
        zone = day_limit.zone_of(conn.execute(text("SELECT timezone FROM social_accounts WHERE tenant_id=:t AND account_id=:a"), a).scalar())
        done = set(conn.execute(text("SELECT record_id FROM application_uploads WHERE tenant_id=:t AND canary AND state='PUBLISHED' AND"
                                     " record_id = ANY(:r)"), {"t": tenant, "r": [r["release_id"] for r in found]}).scalars())
        if (r := next((r for r in found if r["state"] == "passed" and r["release_id"] in done), None)) is not None:
            return Place(r, False, channel, zone)
        if (r := next((r for r in found if r["state"] == "canary"), None)) is not None:
            return Place(r, True, channel, zone)
        return "TRIAL_WITHOUT_UPLOAD"

    @staticmethod
    def _row(conn: Connection, job: Mapping[str, Any]) -> dict[str, Any] | None:
        """The upload of this job that is on its way or done."""
        r = conn.execute(text("SELECT * FROM application_uploads WHERE tenant_id=:t AND job_id=:j AND state <> 'NOT_SENT'"),
                         {"t": job["tenant_id"], "j": uuid.UUID(str(job["job_id"]))}).mappings().first()
        return dict(r) if r else None

    # ---- the decision ------------------------------------------------------------------------------------
    def permission(self, conn: Connection, job: dict[str, Any]) -> Permission | str:
        """May the publisher worker send this job now? ``conn`` is scoped to the client and brand of the job."""
        if not self.on(job["platform"]):
            return "LIVE_PUBLISHING_OFF"
        if not self.sends(job["platform"]):
            return "UPLOADS_RUN_IN_WORKER"
        try:
            return self._permission(conn, job)
        except _No as e:
            return e.code
        except ReleaseError as e:
            return e.code[:64]

    def missing(self, conn: Connection, job: dict[str, Any]) -> tuple[str, str, str] | None:
        """(code, what is missing, who can give it) as the pages say it; asked by programs that never send. ``None``: nothing is missing."""
        try:
            if not self.on(job["platform"]):
                raise _No("LIVE_PUBLISHING_OFF")
            self._permission(conn, job)
            return None
        except _No as e:
            return e.code, *TEXT[e.code]
        except ReleaseError as e:
            words = {**platform_rules.REAL_SENTENCE, **day_limit.SENTENCE, **near_repeat.SENTENCE, **policy.SENTENCE, **trading_signals.GATE_SENTENCE}.get(e.code, e.message)
            return e.code, words[:1].upper() + words[1:] + ("" if words.endswith(".") else "."), "the team that made and planned this piece"

    def _permission(self, conn: Connection, job: dict[str, Any]) -> Permission:
        place = self.place(conn, job["tenant_id"], job["brand_id"], job["property_id"], job["account_id"], job["platform"])
        if isinstance(place, str):
            raise _No(place)
        mine, seen = self._row(conn, job), visibility_of(job)
        if place.canary:
            if conn.execute(text("SELECT 1 FROM application_uploads WHERE tenant_id=:t AND record_id=:r AND canary AND state <> 'NOT_SENT' AND"
                                 " job_id <> :j"), {"t": job["tenant_id"], "r": place.record["release_id"], "j": uuid.UUID(str(job["job_id"]))}
                            ).first() is not None:
                raise _No("TRIAL_WAITS")
            if seen != ROUTES[job["platform"]].first:
                raise _No("TRIAL_PRIVATE_ONLY")
        if mine is not None and mine["record_id"] != place.record["release_id"]:
            raise _No("PERMISSION_CHANGED")  # begun under another trial: ``tidy`` ends it when nothing can exist on YouTube
        go = self._go(conn, job, place, seen)
        if isinstance(go, str) and (place.canary or go in ("GO_PENDING", "GO_FOR_SOMETHING_ELSE", "GO_BEFORE_INCIDENT")):
            raise _No(go)
        authors, _ = self.release.check_for_upload(conn, worker(job), job, standing=isinstance(go, str))
        gates = tuple(self._gate(place, g) for g in ("T19", "T47"))
        day = self.clock().astimezone(place.zone).date()
        base = {"record_id": place.record["release_id"], "manifest": place.record["manifest_sha256"], "canary": place.canary,
                "channel": place.channel, "visibility": seen, "day": mine["channel_day"] if mine else day}
        if not isinstance(go, str):
            if {go["reviewer_key"], go["go_key"], go["requester_key"]} & set(authors):
                raise _No("SAME_PERSON")
            if mine is not None and mine["release_id"] != go["release_id"]:
                raise _No("PERMISSION_CHANGED")
            return Permission(basis="GO", release_id=go["release_id"], evidence=(*gates, self._word(conn, job, go)), **base)
        g = self.standing(conn, job, place, seen, set(authors), mine, base["day"])
        if mine is not None and mine["authorization_id"] != g["authorization_id"]:
            raise _No("PERMISSION_CHANGED")
        return Permission(basis="STANDING", authorization_id=g["authorization_id"], verdict=self.verdict(conn, job, g), **base, evidence=(*gates, self._receipt(
            f"standing:{g['authorization_id']}", "T50", g["created_at"], g["evidence_sha256"], g["expires_at"] or place.record["expires_at"], g["evidence_ref"])))

    def verdict(self, conn: Connection, job: Mapping[str, Any], g: Mapping[str, Any]) -> str:
        """The passing, current AI verdict on exactly this version; without one nothing goes out on a standing authorization."""
        now = self.clock()
        v = self.routine(conn, tenant_id=job["tenant_id"], brand_id=job["brand_id"], property_id=job["property_id"], approval_id=job["approval_id"],
                         asset_sha256=job["asset_sha256"], content_sha256=_sha(job["content"]), platform=job["platform"], fmt=job["format"],
                         category_id=g["category_id"], now=now)
        if not routine_verdict.passes(v, job["asset_sha256"], now):
            raise _No(routine_verdict.missing(v))
        return str(v.verdict_id)

    @staticmethod
    def _category(conn: Connection, tenant: str, brand: str) -> tuple[uuid.UUID, str] | None:
        """The main category of the brand now: (id, its name for people)."""
        r = conn.execute(text("SELECT s.node_id, (SELECT string_agg(n.name, ' / ' ORDER BY u.pos DESC) FROM unnest(taxonomy_lineage(s.node_id)) WITH"
                              " ORDINALITY u(id, pos) JOIN taxonomy_nodes n ON n.node_id=u.id) FROM brand_niche_selections s WHERE s.tenant_id=:t AND"
                              " s.brand_id=:b AND s.status='active' AND s.is_primary"), {"t": tenant, "b": brand}).first()
        return (r[0], str(r[1])) if r else None

    @staticmethod
    def _receipt(rid: str, kind: str, at: datetime, digest: str, until: datetime, name: str) -> EvidenceReceipt:
        if name.upper().startswith("MOCK-") or "SYNTHETIC" in name.upper():
            raise _No("SYNTHETIC_EVIDENCE")
        return EvidenceReceipt(receipt_id=rid, kind=kind, source="PRIVATE_ACTUAL", synthetic=False, observed_at=format_utc(at), digest=digest,
                               expires_at=format_utc(until))

    def _gate(self, place: Place, gate: str) -> EvidenceReceipt:
        r = place.record
        d = next(x for x in r["decisions"] if x["gate"] == gate and x["manifest_sha256"] == r["manifest_sha256"])
        return self._receipt(f"{gate}:{d['seq']}", gate, d["decided_at"], d["evidence_sha256"], r["expires_at"],
                             d["evidence_name"])

    def _word(self, conn: Connection, job: Mapping[str, Any], go: Mapping[str, Any]) -> EvidenceReceipt:
        d = conn.execute(text("SELECT seq, evidence_ref, evidence_sha256, created_at FROM manual_release_decisions WHERE tenant_id=:t AND release_id=:r"
                              " AND kind='GO' ORDER BY seq DESC LIMIT 1"), {"t": job["tenant_id"], "r": go["release_id"]}).mappings().one()
        return self._receipt(f"release:{go['release_id']}", "T50", d["created_at"], d["evidence_sha256"], go["expires_at"], d["evidence_ref"])

    def _go(self, conn: Connection, job: dict[str, Any], place: Place, seen: str) -> dict[str, Any] | str:
        """The GO for exactly this, or the code of what is missing."""
        r = conn.execute(text("SELECT * FROM manual_releases WHERE tenant_id=:t AND job_id=:j AND way='application' AND state IN ('REQUESTED',"
                              " 'REVIEWED', 'GO', 'PLACED') ORDER BY created_at DESC LIMIT 1"),
                         {"t": job["tenant_id"], "j": uuid.UUID(str(job["job_id"]))}).mappings().first()
        if r is None or r["expires_at"] <= self.clock():
            return "NEEDS_GO"
        same = (job["asset_sha256"], _sha(job["content"]), str(job["approval_id"]), job["account_id"], job["not_before"], seen,
                ROUTES[job["platform"]].link(place.channel))
        if same != (r["asset_sha256"], r["content_sha256"], str(r["approval_id"]), r["account_id"], r["planned_at"], r["visibility"], r["channel_url"]):
            return "GO_FOR_SOMETHING_ELSE"
        if r["state"] not in ("GO", "PLACED"):
            return "GO_PENDING"
        return "GO_BEFORE_INCIDENT" if go_before_incident(self.engine.db, conn, r, job["platform"]) else dict(r)

    # ---- standing authorizations -------------------------------------------------------------------------
    def _automation(self, conn: Connection, job: Mapping[str, Any]) -> tuple[uuid.UUID | None, set[str]]:
        """The automation that made the piece of this job, and the people behind it."""
        aid = conn.execute(text(
            "SELECT r.automation_id FROM brain_executions x JOIN automation_runs r ON r.tenant_id=x.tenant_id AND x.idempotency_key = :p ||"
            " r.run_id::text WHERE x.tenant_id=:t AND x.brand_id=:b AND x.objective->>'kind'='production_run_b9c' AND"
            " x.result->'state'->>'approval_id' = :a ORDER BY x.created_at DESC LIMIT 1"),
            {"p": AUTOMATION_PREFIX, "t": job["tenant_id"], "b": job["brand_id"], "a": str(job["approval_id"])}).scalar()
        return (None, set()) if aid is None else (aid, self._people(conn, job["tenant_id"], aid))

    @staticmethod
    def _keys(conn: Connection, tenant: str, actors: Any) -> set[str]:
        return {k for a in actors if a for k in (AD.human_key(conn, tenant, a), f"actor:{a}") if k}

    def _people(self, conn: Connection, tenant: str, automation: uuid.UUID) -> set[str]:
        return self._keys(conn, tenant, conn.execute(text(
            "SELECT created_by FROM automations WHERE tenant_id=:t AND automation_id=:a UNION SELECT created_by FROM automation_versions WHERE"
            " tenant_id=:t AND automation_id=:a"), {"t": tenant, "a": automation}).scalars().all())

    def _harmless(self, conn: Connection, job: Mapping[str, Any]) -> bool:
        """Clearly an ordinary piece. Everything that is not known to be one needs a GO of its own."""
        c = job["content"]
        r = conn.execute(text("SELECT p.risk_class, p.slug, a.risk_class AS said, a.level FROM properties p JOIN approvals a ON a.tenant_id=:t AND"
                              " a.approval_id=:a WHERE p.property_id=:p"), {"t": job["tenant_id"], "a": job["approval_id"], "p": job["property_id"]}
                         ).mappings().first()
        return r is not None and r["risk_class"] == "STANDARD" and r["slug"] not in self.engine.settings.regulated_properties \
            and r["said"] == "standard" and not str(r["level"] or "L4").startswith("L4") and (job["platform"] == WHATSAPP
            or job["platform"] in ROUTES and ROUTES[job["platform"]].plain(c))

    def standing(self, conn: Connection, job: dict[str, Any], place: Place, seen: str, authors: set[str], mine: dict[str, Any] | None,
                 day: date) -> dict[str, Any]:
        """The authorization that covers this job on this day. ``_No`` with the code of what is missing."""
        uses = ("(SELECT count(*) FROM (SELECT u.channel_day AS day FROM application_uploads u WHERE u.authorization_id=g.authorization_id AND u.state <> 'NOT_SENT'"
                " AND u.job_id <> :j UNION ALL SELECT m.channel_day FROM manual_releases m WHERE m.authorization_id=g.authorization_id AND m.job_id <> :j AND"
                " (m.state='PLACED' OR m.outcome='PUBLISHED')) x")
        rows = [dict(r) for r in conn.execute(text(
            f"SELECT g.*, e.created_at AS ended_at, {uses}) AS used, {uses} WHERE x.day=:d) AS today FROM upload_authorizations g LEFT JOIN"
            " upload_authorization_ends e ON e.authorization_id=g.authorization_id WHERE g.tenant_id=:t AND g.brand_id=:b AND g.property_id=:p AND"
            " g.platform=:pl AND g.account_id=:a AND g.channel_id=:c AND g.format=:f AND g.visibility=:v AND g.environment=:env ORDER BY g.created_at DESC"),
            {"j": uuid.UUID(str(job["job_id"])), "d": day, "pl": job["platform"], "t": job["tenant_id"], "b": job["brand_id"], "p": job["property_id"], "a": job["account_id"],
             "c": place.channel, "f": job["format"], "v": seen, "env": canonical_env(self.engine.settings.env)}).mappings()]
        automation, people = self._automation(conn, job)
        rows = [r for r in rows if r["automation_id"] in (None, automation)]
        if not rows:
            raise _No("NEEDS_GO")
        if not self._harmless(conn, job):
            raise _No("NEEDS_OWN_GO")
        if policy.newest(conn, job["tenant_id"], job["account_id"]) is None:
            raise _No(policy.MISSING)
        timed = job["platform"] != WHATSAPP  # a hand-over happens when a person takes it, not at a time
        category = self._category(conn, job["tenant_id"], job["brand_id"])
        now, made = self.clock(), authors | people | self._keys(conn, job["tenant_id"], [job["created_by"]])
        why = "NEEDS_GO"
        for r in reversed(rows) if mine is None else [r for r in rows if r["authorization_id"] == mine["authorization_id"]]:
            why = ("AUTHORIZATION_ENDED" if r["ended_at"] is not None or (r["expires_at"] is not None and r["expires_at"] <= now) else
                   "OTHER_CATEGORY" if category is None or category[0] != r["category_id"] else
                   "AUTHORIZATION_NEEDS_TIME" if timed and (job["not_before"] is None or job["not_before"] < r["created_at"]) else
                   "TIME_PASSED" if timed and job["not_before"] + LATE < now else "SAME_PERSON" if {r["giver_key"], f"actor:{r['given_by']}"} & made else
                   "AUTHORIZATION_USED_UP" if r["in_all"] is not None and r["used"] >= r["in_all"] else "AUTHORIZATION_DAY_FULL" if r["today"] >= r["per_day"] else "")
            if not why:
                return r
        raise _No(why)

    # ---- the gate ----------------------------------------------------------------------------------------
    def at_the_gate(self, conn: Connection, req: PublishRequest) -> str | None:
        """Asked by ``PublishGate`` for every live request, when it decides and again right before each request that counts."""
        kind, _, ref = req.idempotency_key.partition(":")
        if kind != "pub" or not self.sends(req.route.platform):
            return "LIVE_PUBLISHING_OFF"
        job = self.engine._job(conn, req.route.scope.tenant_id, ref.partition(":")[0])
        if (job["platform"], job["asset_sha256"], job["account_id"], job["format"], job["approval_id"]) != (
                req.route.platform, req.asset_sha256, req.route.account_id, req.route.format, req.approval_id):
            return "GO_FOR_SOMETHING_ELSE"
        got = self.permission(conn, job)
        if isinstance(got, str):
            return got
        return None if got.evidence == req.evidence and self._row(conn, job) is not None else "PERMISSION_CHANGED"

    # ---- the record --------------------------------------------------------------------------------------
    def claim(self, conn: Connection, job: dict[str, Any], got: Permission, actor: str) -> str | None:
        """Write the upload down before anything leaves. ``None``: written, or it stands already. The database checks it once more."""
        if (mine := self._row(conn, job)) is not None:
            return None if mine["state"] == "SENDING" else "ALREADY_PUBLISHED"
        try:
            with conn.begin_nested():
                conn.execute(text(
                    "INSERT INTO application_uploads (tenant_id, brand_id, property_id, account_id, job_id, basis, release_id, authorization_id, verdict_ref, record_id,"
                    " manifest_sha256, canary, asset_sha256, content_sha256, channel_id, visibility, planned_at, channel_day, state) VALUES (:t, :b, :p,"
                    " :a, :j, :basis, :r, :au, :ver, :rec, :m, :can, :h, :c, :ch, :v, :at, :d, 'SENDING')"),
                    {"t": job["tenant_id"], "b": job["brand_id"], "p": job["property_id"], "a": job["account_id"], "j": job["job_id"], "basis": got.basis,
                     "r": got.release_id, "au": got.authorization_id, "ver": got.verdict, "rec": got.record_id, "m": got.manifest, "can": got.canary, "h": job["asset_sha256"],
                     "c": _sha(job["content"]), "ch": got.channel, "v": got.visibility, "at": job["not_before"], "d": got.day})
                if got.release_id is not None:
                    conn.execute(text("UPDATE manual_releases SET state='PLACED', placed_by=:u WHERE tenant_id=:t AND release_id=:r"),
                                 {"u": actor, "t": job["tenant_id"], "r": got.release_id})
        except IntegrityError as e:
            return "ALREADY_PUBLISHED" if getattr(e.orig, "sqlstate", "") == "23505" else "PERMISSION_CHANGED"
        return None

    def close(self, conn: Connection, job: dict[str, Any], actor: str) -> None:
        """Called with every change of a job's state: a job that is over ends its upload and its release. In any program."""
        if job["platform"] not in ROUTES or job["state"] not in CLOSED:
            return
        ref = str(job["platform_ref"] or "")
        self._end(conn, job, ref if job["state"] == "PUBLISHED" else None, (job["receipt"] or {}).get("privacy_status"))
        for r in conn.execute(text("UPDATE manual_releases SET state='REVOKED' WHERE tenant_id=:t AND job_id=:j AND way='application' AND state IN"
                                   " ('REQUESTED', 'REVIEWED', 'GO') RETURNING release_id"), {"t": job["tenant_id"], "j": job["job_id"]}).scalars().all():
            self.engine._event(conn, job, "manual_release.revoke", actor, state=job["state"], detail={"release_id": str(r)})

    @staticmethod
    def _end(conn: Connection, job: Mapping[str, Any], video: str | None, seen: str | None) -> bool:
        a = {"t": job["tenant_id"], "j": uuid.UUID(str(job["job_id"]))}
        r = conn.execute(text("UPDATE application_uploads SET state=:s, video_id=:v, seen_visibility=:seen, ended_at=clock_timestamp() WHERE tenant_id=:t"
                              " AND job_id=:j AND state='SENDING' RETURNING release_id"),
                         {**a, "s": "PUBLISHED" if video else "NOT_SENT", "v": video, "seen": seen if video else None}).first()
        if r is not None and r[0] is not None:
            conn.execute(text("UPDATE manual_releases SET state='CLOSED', outcome=:o, placement_url=:u WHERE tenant_id=:t AND release_id=:r AND"
                              " state='PLACED'"), {"o": "PUBLISHED" if video else "NOT_PLACED", "t": a["t"], "r": r[0],
                                                  "u": ROUTES[job["platform"]].post_link(video) if video else None})
        return r is not None

    def tidy(self, conn: Connection, job: dict[str, Any], *, now: bool = False) -> bool:
        """An upload whose permission ran out (or ``now``: is taken back) while nothing can exist on YouTube is ended as not sent. While the
        outcome is unknown it stays as it is."""
        mine = self._row(conn, job)
        if mine is None or mine["state"] != "SENDING" or job["state"] not in EXECUTABLE:
            return False
        if ROUTES[job["platform"]].maybe_sent(conn, job["tenant_id"], uuid.UUID(str(job["job_id"]))):
            return False
        until = conn.execute(text("SELECT expires_at FROM manual_releases WHERE tenant_id=:t AND release_id=:r"),
                             {"t": job["tenant_id"], "r": mine["release_id"]}).scalar() if mine["basis"] == "GO" else mine["planned_at"] + LATE
        if not now and (until is None or until > self.clock()):
            return False
        return self._end(conn, job, None, None)

    # ---- what people do ----------------------------------------------------------------------------------
    def _account(self, conn: Connection, p: Principal, account_id: str) -> dict[str, Any]:
        r = conn.execute(text("SELECT account_id, brand_id, property_id, platform FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                         {"t": p.scope.tenant_id, "a": account_id}).mappings().first()
        if r is None or allowed_on(r["platform"]) is None or p.scope.brand_id not in (None, r["brand_id"]):
            raise ReleaseError(404, "NOT_FOUND", "this channel was not found")
        if not account_in_scope(p, account_id) or not property_in_scope(p, r["property_id"]):
            raise ReleaseError(403, "SCOPE_DENIED", "this account is outside your access")
        conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": r["brand_id"]})
        return dict(r)

    def _place(self, conn: Connection, tenant: str, a: Mapping[str, Any]) -> Place | str:
        where = (conn, tenant, a["brand_id"], a["property_id"], a["account_id"])
        return self.by_hand(*where) if a["platform"] == WHATSAPP else self.place(*where, a["platform"])

    def authorize(self, p: Principal, account_id: str, *, fmt: str, visibility: str, per_day: int, reason: str, confirmed: bool, in_all: int | None = None,
                  expires_at: datetime | None = None, automation_id: str | None = None) -> dict[str, Any]:
        """The standing authorization of a named person: separate from every approval of a piece, and exact. It counts until it is ended or used
        up; an end date is possible. The record is this decision itself: the person confirms ``STATEMENT`` with the values shown."""
        now = self.clock()
        with self.engine.db.scoped(p.scope.tenant_id) as conn:
            a = self._account(conn, p, account_id)
        key = self.release._person(p, "release_human", "by_hand" if a["platform"] == WHATSAPP else WAY)
        statement, formats, visibilities = allowed_on(a["platform"]) or ("", (), ())
        if not confirmed:
            raise ReleaseError(422, "CONFIRMATION_REQUIRED", "read the sentence and confirm it")
        if expires_at is not None and (expires_at.tzinfo is None or expires_at <= now):
            raise ReleaseError(422, "VALIDATION_FAILED", "the end lies in the future; leave it empty for none")
        if in_all is not None and per_day > in_all:
            raise ReleaseError(422, "VALIDATION_FAILED", "the number for one day is not higher than the number in all")
        if fmt not in formats or visibility not in visibilities:
            raise ReleaseError(422, "VALIDATION_FAILED", "this channel has no such format or visibility")
        with self.engine.db.scoped(p.scope.tenant_id) as conn:
            a = self._account(conn, p, account_id)
            if policy.newest(conn, p.scope.tenant_id, account_id) is None:
                raise ReleaseError(409, policy.MISSING, TEXT[policy.MISSING][0])
            place = self._place(conn, p.scope.tenant_id, a)
            if isinstance(place, str) or place.canary:
                code = place if isinstance(place, str) else "TRIAL_WAITS"
                raise ReleaseError(409, code, TEXT[code][0])
            aid = None
            if automation_id is not None:
                aid = conn.execute(text("SELECT automation_id FROM automations WHERE tenant_id=:t AND brand_id=:b AND automation_id::text=:i"),
                                   {"t": p.scope.tenant_id, "b": a["brand_id"], "i": automation_id}).scalar()
                if aid is None:
                    raise ReleaseError(404, "NOT_FOUND", "this brand has no such automation")
                if {key, f"actor:{p.actor_id}"} & self._people(conn, p.scope.tenant_id, aid):
                    raise ReleaseError(409, "SAME_PERSON", "you made this automation: another person gives its permission")
            category = self._category(conn, p.scope.tenant_id, a["brand_id"])
            if category is None:
                raise ReleaseError(409, "CATEGORY_NOT_ON_RECORD", TEXT["CATEGORY_NOT_ON_RECORD"][0])
            ref, sha = own_record("standing authorization", statement=statement, person=key, session=p.session_id, account=account_id, channel=place.channel,
                                  format=fmt, visibility=visibility, per_day=per_day, in_all=in_all, automation=aid, category=category[0], ends=expires_at,
                                  reason=reason, at=now)
            gid = conn.execute(text(
                "INSERT INTO upload_authorizations (tenant_id, brand_id, property_id, account_id, channel_id, platform, format, automation_id, category_id, visibility, per_day,"
                " in_all, environment, given_by, giver_key, session_id, statement, reason, evidence_ref, evidence_sha256, expires_at) VALUES (:t, :b, :p, :a, :c, :pl, :f,"
                " :au, :cat, :v, :d, :n, :env, :by, :k, :s, :said, :why, :ref, :sha, :x) RETURNING authorization_id"),
                {"t": p.scope.tenant_id, "b": a["brand_id"], "p": a["property_id"], "a": account_id, "c": place.channel, "f": fmt, "au": aid, "cat": category[0],
                 "v": visibility, "d": per_day, "n": in_all, "env": canonical_env(self.engine.settings.env), "by": p.actor_id, "k": key,
                 "s": p.session_id, "pl": a["platform"], "said": statement, "why": reason, "ref": ref, "sha": sha, "x": expires_at}).scalar_one()
            self.engine._audit(conn, p.scope.tenant_id, a["brand_id"], p.actor_id, "publication.standing_authorization_given", str(gid),
                               {"account_id": account_id, "format": fmt, "category": category[1], "per_day": per_day, "in_all": in_all, "visibility": visibility})
            return self._view(conn, p.scope.tenant_id, gid)

    def end(self, p: Principal, authorization_id: str, reason: str) -> dict[str, Any]:
        """Ending is easy: every person with a part in releases can do it, at once. It also works while uploads are switched off."""
        role = next((r for r in ("release_human", "release_reviewer", "publisher") if r in p.roles), "release_human")
        self.release._person(p, role, None)
        with self.engine.db.scoped(p.scope.tenant_id) as conn:
            g = conn.execute(text("SELECT authorization_id, account_id FROM upload_authorizations WHERE tenant_id=:t AND authorization_id::text=:i"),
                             {"t": p.scope.tenant_id, "i": authorization_id}).mappings().first()
            if g is None:
                raise ReleaseError(404, "NOT_FOUND", "this permission was not found")
            a = self._account(conn, p, g["account_id"])
            if conn.execute(text("INSERT INTO upload_authorization_ends (authorization_id, tenant_id, brand_id, ended_by, reason) VALUES (:g, :t, :b, :u,"
                                 " :r) ON CONFLICT (authorization_id) DO NOTHING"),
                            {"g": g["authorization_id"], "t": p.scope.tenant_id, "b": a["brand_id"], "u": p.actor_id, "r": reason}).rowcount:
                self.engine._audit(conn, p.scope.tenant_id, a["brand_id"], p.actor_id, "publication.standing_authorization_ended", authorization_id,
                                   {"account_id": g["account_id"], "reason": reason})
            return self._view(conn, p.scope.tenant_id, g["authorization_id"])

    def _view(self, conn: Connection, tenant: str, gid: Any = None, account: str | None = None) -> Any:
        rows = conn.execute(text(
            "SELECT g.authorization_id::text, g.account_id, g.format, g.automation_id::text, g.visibility, (SELECT string_agg(n.name, ' / ' ORDER BY u.pos DESC) FROM unnest(taxonomy_lineage(g.category_id)) WITH ORDINALITY u(id, pos) JOIN taxonomy_nodes n ON n.node_id=u.id) AS category, g.per_day, g.in_all, g.given_by, g.reason,"
            " g.expires_at, g.created_at, e.created_at AS ended_at, e.ended_by, e.reason AS end_reason, (SELECT count(*) FROM application_uploads u"
            " WHERE u.authorization_id=g.authorization_id AND u.state <> 'NOT_SENT') + (SELECT count(*) FROM manual_releases m WHERE m.authorization_id="
            "g.authorization_id AND (m.state='PLACED' OR m.outcome='PUBLISHED')) AS used FROM upload_authorizations g LEFT JOIN"
            " upload_authorization_ends e ON e.authorization_id=g.authorization_id WHERE g.tenant_id=:t AND (g.authorization_id=:g OR g.account_id=:a)"
            " ORDER BY g.created_at DESC LIMIT 50"), {"t": tenant, "g": gid, "a": account}).mappings().all()
        now = self.clock()
        out = [{**{k: format_utc(v) if isinstance(v, datetime) else v for k, v in r.items()},
                "state": "ended" if r["ended_at"] else "over" if r["expires_at"] is not None and r["expires_at"] <= now else
                "used_up" if r["in_all"] is not None and r["used"] >= r["in_all"] else "active"}
               for r in rows]
        return out[0] if gid is not None else out

    def overview(self, p: Principal, account_id: str) -> dict[str, Any]:
        """For the page of one channel: is anything missing, in words, and what was allowed and sent."""
        self.engine._internal(p)
        with self.engine.db.scoped(p.scope.tenant_id) as conn:
            a = self._account(conn, p, account_id)
            place = self._place(conn, p.scope.tenant_id, a)
            code = place if isinstance(place, str) else None
            stage = "closed" if code else "trial" if place.canary else "open"  # type: ignore[union-attr]
            if stage == "trial" and conn.execute(text("SELECT 1 FROM application_uploads WHERE tenant_id=:t AND record_id=:r AND canary AND"
                                                      " state <> 'NOT_SENT'"), {"t": p.scope.tenant_id, "r": place.record["release_id"]}).first():  # type: ignore[union-attr]
                code = "TRIAL_WAITS"
            ups = conn.execute(text("SELECT job_id::text, basis, canary, visibility, seen_visibility, state, video_id, created_at, ended_at FROM"
                                    " application_uploads WHERE tenant_id=:t AND account_id=:a ORDER BY created_at DESC LIMIT 20"),
                               {"t": p.scope.tenant_id, "a": account_id}).mappings().all()
            category = self._category(conn, p.scope.tenant_id, a["brand_id"])
            statement, formats, visibilities = allowed_on(a["platform"]) or ("", (), ())
            return {"account_id": account_id, "platform": a["platform"], "switched_on": code != "BY_HAND_OFF" if a["platform"] == WHATSAPP else self.on(a["platform"]),
                    "stage": stage, "statement": statement, "formats": list(formats), "visibilities": list(visibilities), "policy_version": (policy.newest(conn, p.scope.tenant_id, account_id) or {}).get("version", 0),
                    "without_a_person": routine_verdict.accepted(conn, routine.PART) is not None, "category": category[1] if category else None,
                    "missing": [{"code": code, "what": TEXT[code][0], "who": TEXT[code][1]}] if code else [],
                    "authorizations": self._view(conn, p.scope.tenant_id, account=account_id),
                    "uploads": [{k: format_utc(v) if isinstance(v, datetime) else v for k, v in u.items()} for u in ups]}

    def of_job(self, conn: Connection, job: dict[str, Any]) -> dict[str, Any] | None:
        """What still stands between this job and its upload by the application; ``None`` where the application never uploads."""
        if job["platform"] not in ROUTES:
            return None
        no = self.missing(conn, job) if job["state"] in EXECUTABLE else None
        mine = self._row(conn, job)
        return {"switched_on": self.on(job["platform"]), "ready": job["state"] in EXECUTABLE and no is None, "basis": mine["basis"] if mine else None,
                "missing": [{"code": no[0], "what": no[1], "who": no[2]}] if no else []}


__all__ = ["CODES", "LiveUploads", "Permission", "Place", "TEXT", "WAY", "allowed_on", "own_record", "visibility_of"]

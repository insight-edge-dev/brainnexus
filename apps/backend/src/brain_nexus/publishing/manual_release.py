"""Manual release of one WhatsApp update or one YouTube video (Mission 44 and 45; PROPOSED ADR-0075 and its extension to
YouTube, beyond RC4; closed by default).

WhatsApp Channels have no publishing API and the upload to YouTube is not released, so a person posts by hand. This module
decides whether that person may, and keeps the record. It sends nothing itself. What differs between the platforms is in
``release_platforms``. One item goes through these steps, each by a signed-in person::

    REQUESTED -> REVIEWED -> GO -> PLACED -> CLOSED (PUBLISHED with its receipt, or NOT_PLACED)
             \\---------------\\----> REVOKED / EXPIRED

* Closed (``closed_reasons``) unless this is a staging or production installation with ``BN_MANUAL_RELEASE_ENABLED=1``.
  ``BN_LIVE_PUBLISHING`` stays refused at start-up and the engine still sends nothing real.
* One open release in the whole installation, for exact files, one exact text and one channel link.
* The independent reviewer, the person who gives the GO and the person who posts are three different people. None of them
  made the content; the reviewer did not approve it either. "Person" is the identity-provider user.
* Every check is made again at every step: the approval of this hash and its sign-offs, a financial sign-off for a regulated
  property, kill switches, owner toggles, planning scope, account status, development-test and synthetic material.
* A YouTube video is released as a private upload only. A link counts once in the whole installation, and never when it comes
  from a stand-in.
* A review lasts 72 hours, a GO 4 hours. Nothing is extended. A work order is handed out once.

Mission 47 (PROPOSED): the way ``application``. The same request, independent review and GO by three people, for a video that the publisher
worker uploads itself at the planned time (``live_upload``). Its switch is ``BN_YOUTUBE_PUBLISH_ENABLED``, its channel the connected one, its
time and visibility stand on the release, and its GO lasts until 4 hours after the planned time. Nobody posts and nobody types a receipt.

The hand-over (``hand_over``, WhatsApp): after the first real post of a channel was made and passed with the steps above, a standing authorization of a
named person covers the ordinary updates of that channel. A publisher takes one over in one step, posts it and confirms it with its link.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.environment import DEPLOYED, ConfigError, canonical_env
from brain_nexus.core import approval_decision as AD
from brain_nexus.core import trading_signals
from brain_nexus.core.authz import Principal, account_in_scope, is_client, property_in_scope
from brain_nexus.core.contracts import PublishMode, PublishRequest, Route, format_utc
from brain_nexus.core.guardian import stop
from brain_nexus.media import media_status, output_class
from brain_nexus.memory import revocation
from brain_nexus.publishing import destinations, near_repeat, notices, platform_rules, policy, routine, routine_verdict, urgent
from brain_nexus.publishing.day_limit import SENTENCE as WAITS, behind, zone_of
from brain_nexus.publishing.engine.service import CLOSED, PublishingEngine, _sha
from brain_nexus.publishing.release_platforms import ReleaseError, ReleasePath, WhatsAppPath, YouTubePath
from brain_nexus.publishing.live_upload import TEXT, WAY, LiveUploads, _No, own_record, visibility_of
from brain_nexus.publishing.routes import ROUTES
from brain_nexus.publishing.whatsapp import from_approved
from brain_nexus.publishing.whatsapp.adapter import WhatsAppAdapter

SWITCH = "BN_MANUAL_RELEASE_ENABLED"
REVIEWER_ROLE, GO_ROLE, PUBLISHER_ROLE = "release_reviewer", "release_human", "publisher"
REVIEW_FOR, GO_FOR = timedelta(hours=72), timedelta(hours=4)
OPEN = ("REQUESTED", "REVIEWED", "GO", "PLACED")
WAITING = ("PENDING", "HELD")
JOB_HOLD = "MANUAL_RELEASE_OPEN"
COLS = ("release_id, tenant_id, brand_id, account_id, job_id, approval_id, asset_sha256, content_sha256, platform,"
        " channel_url, environment, state, outcome, author_keys, signer_keys, requested_by, requester_key, reviewed_by, reviewer_key,"
        " go_by, go_key, placed_by, placer_key, placement_url, expires_at, created_at, updated_at, way, planned_at, visibility, authorization_id")
SHOWN = ("release_id", "brand_id", "account_id", "job_id", "approval_id", "asset_sha256", "content_sha256", "platform", "channel_url",
         "environment", "state", "outcome", "requested_by", "reviewed_by", "go_by", "placed_by", "placement_url",
         "expires_at", "created_at", "updated_at", "way", "planned_at", "visibility", "authorization_id")
REASONS = {
    "NOT_DEPLOYED": "This is a development or test installation. Real posts are only possible on a staging or production"
                    " server.",
    "SWITCHED_OFF": f"The manual release is switched off ({SWITCH} is not 1).",
    "UPLOADS_OFF": TEXT["LIVE_PUBLISHING_OFF"][0],
}


def closed_reasons(settings: Any, environ: Mapping[str, str] | None = None, way: str = "by_hand", platform: str | None = None) -> list[str]:
    """Why no manual release can be made here. Empty = the steps below may be used; it never means "approved". For the way ``application`` the switch
    of the platform of the item counts; without a platform one of them has to be on, and ``live_upload.place`` asks for the right one."""
    env = os.environ if environ is None else environ
    try:
        deployed = canonical_env(settings.env) in DEPLOYED and canonical_env(env.get("BN_ENV")) == canonical_env(settings.env)
    except ConfigError:
        deployed = False
    off = "UPLOADS_OFF" if way == WAY else "SWITCHED_OFF"
    switches = [f"BN_{x.upper()}_PUBLISH_ENABLED" for x in ROUTES if platform in (None, x)] if way == WAY else [SWITCH]
    return ([] if deployed else ["NOT_DEPLOYED"]) + ([] if any(env.get(s, "") == "1" for s in switches) else [off])


def open_release(conn: Connection, tenant: str, job_id: Any) -> dict[str, Any] | None:
    """The open release by hand that holds this job, if any. One of the application holds nothing: it is what the upload waits for."""
    r = conn.execute(text(f"SELECT {COLS} FROM manual_releases WHERE tenant_id=:t AND job_id=:j AND state = ANY(:s)"
                          " AND way='by_hand' AND (state='PLACED' OR expires_at > clock_timestamp())"),
                     {"t": tenant, "j": uuid.UUID(str(job_id)), "s": list(OPEN)}).mappings().first()
    return dict(r) if r else None


def _bad_evidence(ref: str) -> bool:
    u = ref.upper()
    return u.startswith("MOCK-") or "SYNTHETIC" in u


@dataclass
class ManualRelease:
    engine: PublishingEngine
    whatsapp: WhatsAppAdapter
    environ: Mapping[str, str] | None = None
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    live: LiveUploads | None = None  # Mission 47: the way ``application``

    def __post_init__(self) -> None:
        self.paths: dict[str, ReleasePath] = {x.platform: x for x in (WhatsAppPath(self.whatsapp), YouTubePath(), *(r.path for r in ROUTES.values() if r.path))}

    @property
    def db(self) -> Any:
        return self.engine.db

    # ---- who ---------------------------------------------------------------------------------------------
    def _person(self, p: Principal, role: str, way: str | None = "by_hand", platform: str | None = None) -> str:
        """The caller's human key. Everything that is not a signed-in person of this client's team is refused. ``way`` ``None``: taking
        something back also works where nothing can be released."""
        if way is not None and (why := closed_reasons(self.engine.settings, self.environ, way, platform)):
            raise ReleaseError(409, "MANUAL_RELEASE_CLOSED", " ".join(REASONS[w] for w in why), {"reasons": why})
        if is_client(p):
            raise ReleaseError(403, "FORBIDDEN", "client users have no part in a release")
        if AD.is_workload(p):
            raise ReleaseError(403, "WORKLOAD_IDENTITY_REFUSED", "an agent, worker or automation can never take part in a release")
        if not p.human or not p.user_id or not p.session_id:
            raise ReleaseError(403, "SIGNED_IN_PERSON_REQUIRED", "a release needs a person signed in through the identity"
                               " provider")
        if role not in p.roles:
            raise ReleaseError(403, "RELEASE_ROLE_REQUIRED", f"the role {role} is required")
        return f"user:{p.user_id}"

    def _way(self, p: Principal, release_id: str) -> str:
        with self.db.scoped(p.scope.tenant_id) as conn:
            return conn.execute(text("SELECT way FROM manual_releases WHERE tenant_id=:t AND release_id::text=:r"),
                                {"t": p.scope.tenant_id, "r": str(release_id)}).scalar() or "by_hand"

    def _platform(self, p: Principal, *, job_id: str | None = None, release_id: str | None = None) -> str | None:
        """The platform of the item, only to ask for its own switch; who may see it is asked later, as before."""
        table, col, ref = ("publication_jobs", "job_id", job_id) if job_id is not None else ("manual_releases", "release_id", release_id)
        with self.db.scoped(p.scope.tenant_id) as conn:
            got = conn.execute(text(f"SELECT platform FROM {table} WHERE tenant_id=:t AND {col}::text=:r"), {"t": p.scope.tenant_id, "r": str(ref)}).scalar()
        return got if got in ROUTES else None

    # ---- what --------------------------------------------------------------------------------------------
    def _job(self, conn: Connection, p: Principal, job_id: str) -> dict[str, Any]:
        job = self.engine._job(conn, p.scope.tenant_id, job_id, lock=True)
        self.engine._visible(p, job)
        if job["platform"] not in self.paths:
            raise ReleaseError(409, "NO_RELEASE_BY_HAND", "this platform has no release by hand")
        conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": job["brand_id"]})
        return job

    def _request(self, p: Principal, job: dict[str, Any], release_id: Any) -> tuple[Principal, PublishRequest]:
        dp = self.engine._delivery_principal(p, job)
        return dp, PublishRequest(
            route=Route(scope=dp.scope, platform=job["platform"], account_id=job["account_id"], format=job["format"]),
            asset_sha256=job["asset_sha256"], idempotency_key=f"release:{release_id}", config_generation=1,
            destinations=tuple(destinations.links(job["content"])),
            mode=PublishMode.live, author_id=job["created_by"], approval_id=job["approval_id"])

    def check_for_upload(self, conn: Connection, p: Principal, job: dict[str, Any], *, standing: bool = False) -> tuple[list[str], list[str]]:
        """The same questions for an upload of the application, before it and between its parts. An attempt that failed before a video
        could exist may be repeated; the engine decides that. ``standing``: it rests on a standing authorization, not on a GO."""
        return self._check_item(conn, p, job, uuid.UUID(int=0), way=WAY, running=True, standing=standing)

    def _check_item(self, conn: Connection, p: Principal, job: dict[str, Any], release_id: Any, *, way: str = "by_hand", running: bool = False,
                    asked: bool = False, standing: bool = False) -> tuple[list[str], list[str]]:
        """Everything about the item itself. Returns (keys of its authors, keys of its approvers). ``asked``: people prepare it for later.
        ``standing``: only then an authorization can take the place of the approval of this piece (``routine``)."""
        tenant, brand, sha = job["tenant_id"], job["brand_id"], job["asset_sha256"]

        def refuse(code: str, message: str) -> None:
            raise ReleaseError(409, code, message)

        if job["state"] in CLOSED if running else job["state"] not in WAITING or job["attempts"]:
            refuse("JOB_NOT_WAITING", "only a job that was never handed over can be released")
        if output_class.is_test_client(conn, tenant):
            refuse("DEVELOPMENT_TEST_OUTPUT", "this is an internal test client; its material is never published")
        if way != WAY:  # Mission 48 (R3.6): an upload of the application is asked the same where its place is looked up
            from brain_nexus.publishing.live_upload import TEXT, incident

            if incident(self.engine.db, conn, tenant, brand, job["platform"]):
                refuse("INCIDENT_OPEN", TEXT["INCIDENT_OPEN"][0])
        dp, req = self._request(p, job, release_id)
        if (why := self.engine.gate.common_refusal(conn, dp, req)):
            refuse(why, {**stop.SENTENCE, destinations.NOT_REGISTERED: "a link of this piece leads to a page that is not registered",
                         destinations.WRONG_PLACE: "a link of this piece leads to a page approved for other platforms or languages only",
                         destinations.NO_LINKS: destinations.NO_LINKS_TEXT, "PROPERTY_REQUIRED": AD.PLACE_TEXT}.get(why, "the publish gate refuses this publication"))
        status = conn.execute(text("SELECT status FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                              {"t": tenant, "a": job["account_id"]}).scalar()
        if status in ("suspended", "disabled", "archived"):
            refuse(f"ACCOUNT_{status.upper()}", "the account is not in use")
        row = AD.load(conn, job["approval_id"]) if job["approval_id"] else None
        if row is None or (row["tenant_id"], row["brand_id"]) != (tenant, brand):
            refuse("APPROVAL_REQUIRED", "the update has no approval")
        if int(row.get("content_version") or 1) != job["content_version"]:
            refuse("CONTENT_VERSION_MISMATCH", "people approved another version of this piece")
        if (blocked := revocation.approval_block(conn, brand, job["approval_id"])):
            refuse(blocked, "the approval was withdrawn")
        slugs = self.engine.settings.regulated_properties
        free = standing and row["decision"] == "PENDING" and routine.covered(conn, row["approval_id"], sha, job["account_id"])
        if row["decision"] == "PENDING" and not free:
            refuse("APPROVAL_NOT_GO", "the approval does not cover this file now")
        row, why = AD.under(conn, row, job["property_id"], sha, regulated_slugs=slugs)  # Mission 47: a post about the whole brand, under this property
        if why:
            refuse(why, "the approval does not cover this file now")
        times = [s["created_at"] for s in AD._signoffs(conn, row) if s["decision"] == "approve"]
        st = AD.state(conn, row, at=max(times) if times else self.clock(), regulated_slugs=slugs)
        if not free and (st.legacy or not st.signers or any(not s["approver_human"] or not s.get("approver_user_id") for s in st.signers)):
            refuse("APPROVER_NOT_SIGNED_IN", "every approver must be a person signed in through the identity provider")
        if AD.needs_financial(st):
            refuse("FINANCIAL_REVIEW_REQUIRED", "regulated content needs the sign-off of a financial reviewer")
        if (way == WAY or standing) and (why := routine_verdict.eligible(
                conn, tenant_id=tenant, brand_id=brand, property_id=job["property_id"], approval_id=job["approval_id"], account_id=job["account_id"],
                platform=job["platform"], regulated=st.requirement.regulated_content, asset_sha256=sha, content=job["content"] or {}, now=self.clock())):
            refuse(*why)  # a person who posts by hand keeps the signature of the financial reviewer asked for above
        self.paths[job["platform"]].check(conn, job, way)
        if (why := media_status.publication_refusal(conn, tenant, brand, sha, job["approval_id"])):
            refuse(why, media_status.WHY.get(why, "nobody has approved exactly this version for publication"))
        authors = AD.forbidden_keys(conn, row, AD._run_for(conn, tenant, str(row["approval_id"])))
        # a person nobody can identify could also be the reviewer: every author is a signed-in person or one of our agents
        ids = [k.removeprefix("actor:") for k in authors if k.startswith("actor:")]
        if not ids or any(not i.startswith(AD.WORKLOAD_PREFIXES)
                          and not (AD.human_key(conn, tenant, i) or "").startswith("user:") for i in ids):
            refuse("AUTHOR_NOT_KNOWN", "the person who made this is not known to the identity provider")
        # The gate finds the links of a release through its record. Before that record exists they are asked for the job itself, so
        # that a request which cannot go on never takes the one place of the installation.
        if (why := stop.publish_refusal(conn, tenant, brand, job["platform"], f"pub:{job['job_id']}:0", sha)):
            refuse(why, stop.SENTENCE.get(why, "the publish gate refuses this publication"))
        if (why := platform_rules.release_refusal(conn, tenant, brand, job["platform"], job["approval_id"], req.destinations)):  # Mission 46 (G46-01, T048)
            refuse(why, platform_rules.REAL_SENTENCE[why])
        if (why := near_repeat.refusal(conn, job, practice=False)):  # Mission 45 (G46-14)
            refuse(why, near_repeat.SENTENCE[why])
        if (why := trading_signals.publish_refusal(conn, tenant, brand, job["platform"], sha)):  # Mission 47 (PROPOSED ADR-0081)
            refuse(why, trading_signals.GATE_SENTENCE[why])
        if (why := policy.refusal(conn, self.db, job, now=self.clock(), asked=asked)):  # Mission 47: what may go out on this channel at all
            refuse(why, policy.SENTENCE[why])
        return sorted(authors), sorted({s["human_key"] for s in st.signers})

    # ---- the record --------------------------------------------------------------------------------------
    def _load(self, conn: Connection, p: Principal, release_id: str, *states: str) -> dict[str, Any]:
        try:
            rid = uuid.UUID(str(release_id))
        except ValueError:
            raise ReleaseError(404, "NOT_FOUND", "release not found") from None
        r = conn.execute(text(f"SELECT {COLS} FROM manual_releases WHERE tenant_id=:t AND release_id=:r FOR UPDATE"),
                         {"t": p.scope.tenant_id, "r": rid}).mappings().first()
        if r is None or p.scope.brand_id not in (None, r["brand_id"]):
            raise ReleaseError(404, "NOT_FOUND", "release not found")
        if states and r["state"] not in states:
            raise ReleaseError(409, "RELEASE_STATE", f"the release is {r['state']}", {"expected": list(states)})
        if states and r["state"] != "PLACED" and r["expires_at"] <= self.clock():
            raise ReleaseError(409, "RELEASE_EXPIRED", "the release expired; start again")
        return dict(r)

    def _decision(self, conn: Connection, p: Principal, job: dict[str, Any], release_id: Any, kind: str, key: str,
                  reason: str, ref: str | None = None, sha: str | None = None) -> None:
        conn.execute(text(
            "INSERT INTO manual_release_decisions (tenant_id, release_id, kind, actor_id, human_key, session_id, reason,"
            " evidence_ref, evidence_sha256) VALUES (:t, :r, :k, :a, :h, :s, :why, :ref, :sha)"),
            {"t": p.scope.tenant_id, "r": uuid.UUID(str(release_id)), "k": kind, "a": p.actor_id, "h": key,
             "s": p.session_id, "why": reason, "ref": ref, "sha": sha})
        self.engine._event(conn, job, f"manual_release.{kind.lower()}", p.actor_id, state=job["state"],
                           detail={"release_id": str(release_id)})

    @staticmethod
    def _move(conn: Connection, release_id: Any, state: str, **cols: Any) -> None:
        sets = ", ".join(["state=:state", *(f"{k}=:{k}" for k in cols)])
        conn.execute(text(f"UPDATE manual_releases SET {sets} WHERE release_id=:r"), {"state": state, "r": release_id, **cols})

    @staticmethod
    def _same(r: dict[str, Any], job: dict[str, Any], asset: str, content: str) -> None:
        now = (job["asset_sha256"], _sha(job["content"]), str(job["approval_id"]), job["account_id"])
        if now != (r["asset_sha256"], r["content_sha256"], str(r["approval_id"]), r["account_id"]):
            raise ReleaseError(409, "JOB_CHANGED", "the job is no longer what the release names")
        if (asset, content) != (r["asset_sha256"], r["content_sha256"]):
            raise ReleaseError(409, "CONTENT_CHANGED", "this is not the version you were shown; open the package again")

    def view(self, r: Mapping[str, Any], decisions: list[Any] | None = None) -> dict[str, Any]:
        out = {k: format_utc(v) if isinstance(v, datetime) else str(v) if isinstance(v, uuid.UUID) else v
               for k, v in r.items() if k in SHOWN}
        if out["state"] in ("REQUESTED", "REVIEWED", "GO") and r["expires_at"] <= self.clock():
            out["state"] = "EXPIRED"
        return out | {"decisions": [{**dict(d), "created_at": format_utc(d["created_at"])} for d in decisions or []]}

    def _view(self, conn: Connection, tenant: str, release_id: Any) -> dict[str, Any]:
        a = {"t": tenant, "r": uuid.UUID(str(release_id))}
        r = conn.execute(text(f"SELECT {COLS} FROM manual_releases WHERE tenant_id=:t AND release_id=:r"), a).mappings().one()
        return self.view(r, conn.execute(text(
            "SELECT kind, actor_id, reason, evidence_ref, evidence_sha256, created_at FROM manual_release_decisions"
            " WHERE tenant_id=:t AND release_id=:r ORDER BY seq"), a).mappings().all())

    # ---- reading -----------------------------------------------------------------------------------------
    def status(self, p: Principal, job_id: str) -> dict[str, Any]:
        """What the page shows for one job. ``open`` says only that the steps can be used here."""
        why = closed_reasons(self.engine.settings, self.environ)
        brand = self.engine.get(p, job_id)["brand_id"]  # scope check
        with self.db.scoped(p.scope.tenant_id, brand) as conn:
            job = self.engine._job(conn, p.scope.tenant_id, job_id)
            upload = self.live.of_job(conn, job) if self.live else None
            alike = near_repeat.view(conn, job, near_repeat.is_practice(conn, job)) if job["state"] in WAITING else None
            rid = conn.execute(text("SELECT release_id FROM manual_releases WHERE tenant_id=:t AND job_id=:j"
                                    " ORDER BY created_at DESC LIMIT 1"),
                               {"t": p.scope.tenant_id, "j": uuid.UUID(job_id)}).scalar()
            last = self._view(conn, p.scope.tenant_id, rid) if rid else None
        return {"open": not why, "reasons": [{"code": w, "message": REASONS[w]} for w in why], "release": last, "alike": alike, "upload": upload,
                "roles": {"request": PUBLISHER_ROLE, "review": REVIEWER_ROLE, "go": GO_ROLE, "place": PUBLISHER_ROLE}}

    def package(self, p: Principal, job_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """(package, job): what the operator gets for this job; it knows whether the work order is open."""
        platform = self.engine.get(p, job_id)["platform"]
        if platform not in self.paths:
            raise ReleaseError(409, "NO_RELEASE_BY_HAND", "this platform has no release by hand")
        return self.paths[platform].package(self.engine, p, job_id, self.status(p, job_id))

    # ---- the steps ---------------------------------------------------------------------------------------
    def _for_upload(self, conn: Connection, job: dict[str, Any]) -> tuple[str, str]:
        """(channel link, visibility) of a release the application uploads itself. Refused before it takes the one place of the installation."""
        route = ROUTES.get(job["platform"])
        if self.live is None or route is None:
            raise ReleaseError(409, "NO_UPLOAD_HERE", "the application does not publish on this platform by itself")
        place = self.live.place(conn, job["tenant_id"], job["brand_id"], job["property_id"], job["account_id"], route.platform)
        seen, now, at = visibility_of(job), self.clock(), job["not_before"]
        no = place if isinstance(place, str) else "TRIAL_PRIVATE_ONLY" if place.canary and seen != route.first else "TIME_PASSED" \
            if at is not None and at <= now else None
        if no is None and place.canary and conn.execute(text(  # type: ignore[union-attr]
                "SELECT 1 FROM application_uploads WHERE tenant_id=:t AND record_id=:r AND canary AND state <> 'NOT_SENT'"),
                {"t": job["tenant_id"], "r": place.record["release_id"]}).first() is not None:  # type: ignore[union-attr]
            no = "TRIAL_WAITS"
        if no:
            raise ReleaseError(409, no, TEXT[no][0])
        if at is not None and at > now + REVIEW_FOR - GO_FOR:
            raise ReleaseError(409, "TOO_EARLY", "a release is asked for at most 68 hours before the planned time")
        return route.link(place.channel), seen  # type: ignore[union-attr]

    def request(self, p: Principal, job_id: str, *, channel_url: str = "", reason: str, way: str = "by_hand") -> dict[str, Any]:
        key = self._person(p, PUBLISHER_ROLE, way, self._platform(p, job_id=job_id) if way == WAY else None)
        rid = uuid.uuid4()
        with self.db.scoped(p.scope.tenant_id) as conn:
            conn.execute(text("SELECT manual_releases_expire()"))
        try:
            with self.db.scoped(p.scope.tenant_id) as conn:
                job = self._job(conn, p, job_id)
                seen = None
                if way == WAY:
                    self.live and self.live.tidy(conn, job)  # an earlier GO that ran out unused makes room for a new one
                    channel_url, seen = self._for_upload(conn, job)
                channel_url = self.paths[job["platform"]].channel(conn, job, channel_url or self._known(conn, job))
                self._once(conn, job)
                authors, signers = self._check_item(conn, p, job, rid, way=way, running=way == WAY, asked=True)
                if way == WAY and key in authors:
                    raise ReleaseError(409, "SAME_PERSON", "you made this piece: another publisher asks for its upload")
                if behind(conn, self._request(p, job, rid)[1]):  # C097: the one place of the installation stays free for it
                    raise ReleaseError(409, urgent.FIRST, WAITS[urgent.FIRST])
                conn.execute(text(
                    "INSERT INTO manual_releases (release_id, tenant_id, brand_id, account_id, job_id, approval_id,"
                    " asset_sha256, content_sha256, platform, channel_url, environment, state, author_keys, signer_keys, requested_by,"
                    " requester_key, expires_at, way, planned_at, visibility) VALUES (:r, :t, :b, :a, :j, :ap, :h, :c, :pl, :u, :env, 'REQUESTED',"
                    " :au, :si, :by, :k, :exp, :way, :at, :seen)"),
                    {"r": rid, "t": job["tenant_id"], "b": job["brand_id"], "a": job["account_id"], "j": job["job_id"],
                     "ap": job["approval_id"], "h": job["asset_sha256"], "c": _sha(job["content"]), "pl": job["platform"], "u": channel_url,
                     "env": canonical_env(self.engine.settings.env), "au": authors, "si": signers, "by": p.actor_id,
                     "k": key, "exp": self.clock() + REVIEW_FOR, "way": way, "at": job["not_before"] if way == WAY else None, "seen": seen})
                self._decision(conn, p, job, rid, "REQUEST", key, reason)
                notices.release(conn, job, {"release_id": rid, "state": "REQUESTED", "way": way, "expires_at": self.clock() + REVIEW_FOR})
                return self._view(conn, p.scope.tenant_id, rid)
        except IntegrityError:
            raise ReleaseError(409, "ANOTHER_RELEASE_IS_OPEN", "one release at a time: another one is still open in this"
                               " installation") from None

    @staticmethod
    def _known(conn: Connection, job: dict[str, Any]) -> str:
        """The link of this channel as people released it last, so that nobody looks it up again."""
        return conn.execute(text("SELECT channel_url FROM manual_releases WHERE tenant_id=:t AND account_id=:a AND outcome='PUBLISHED' ORDER BY updated_at DESC LIMIT 1"),
                            {"t": job["tenant_id"], "a": job["account_id"]}).scalar() or ""

    @staticmethod
    def _once(conn: Connection, job: dict[str, Any]) -> None:
        if conn.execute(text("SELECT 1 FROM manual_releases WHERE tenant_id=:t AND account_id=:a AND asset_sha256=:h"
                             " AND (state='PLACED' OR outcome='PUBLISHED') UNION ALL SELECT 1 FROM application_uploads WHERE tenant_id=:t AND"
                             " account_id=:a AND asset_sha256=:h AND state <> 'NOT_SENT'"),
                        {"t": job["tenant_id"], "a": job["account_id"], "h": job["asset_sha256"]}).first() is not None:
            raise ReleaseError(409, "ALREADY_PUBLISHED", "this file or text was already posted to this channel")

    def review(self, p: Principal, release_id: str, *, asset_sha256: str, content_sha256: str, evidence_ref: str | None = None,
               evidence_sha256: str | None = None, reason: str) -> dict[str, Any]:
        """The independent review of the release (gate T47). The record is this decision itself, made by a signed-in person; a record that is
        kept somewhere else can be named with its hash."""
        return self._sign(p, release_id, "REVIEW", REVIEWER_ROLE, "REQUESTED", "REVIEWED", asset_sha256, content_sha256,
                          evidence_ref, evidence_sha256, reason)

    def go(self, p: Principal, release_id: str, *, asset_sha256: str, content_sha256: str, evidence_ref: str | None = None,
           evidence_sha256: str | None = None, reason: str) -> dict[str, Any]:
        """The named person's GO (gate T50) for this one canary (T51)."""
        return self._sign(p, release_id, "GO", GO_ROLE, "REVIEWED", "GO", asset_sha256, content_sha256, evidence_ref,
                          evidence_sha256, reason)

    def _sign(self, p: Principal, release_id: str, kind: str, role: str, before: str, after: str, asset: str, content: str,
              ref: str | None, sha: str | None, reason: str) -> dict[str, Any]:
        way = self._way(p, release_id)
        key = self._person(p, role, way, self._platform(p, release_id=release_id) if way == WAY else None)
        if (ref is None) != (sha is None):
            raise ReleaseError(422, "VALIDATION_FAILED", "a record that is kept somewhere else needs its place and its checksum")
        if ref is not None and _bad_evidence(ref):
            raise ReleaseError(422, "SYNTHETIC_EVIDENCE", "the evidence must be a real signed record")
        with self.db.scoped(p.scope.tenant_id) as conn:
            r = self._load(conn, p, release_id, before)
            job = self._job(conn, p, str(r["job_id"]))
            self._same(r, job, asset, content)
            if way == WAY and (self._for_upload(conn, job)[0], job["not_before"]) != (r["channel_url"], r["planned_at"]):
                raise ReleaseError(409, "JOB_CHANGED", "the channel or the time is no longer what the release names")
            authors, signers = self._check_item(conn, p, job, r["release_id"], way=way, running=way == WAY, asked=True)
            banned = {r["requester_key"], *r["author_keys"], *authors}
            banned |= {*r["signer_keys"], *signers} if kind == "REVIEW" else {r["reviewer_key"]}
            if key in banned:
                raise ReleaseError(409, "SAME_PERSON", "another person must do this step: you already had a part in this"
                                   " content or this release")
            until = r["expires_at"]
            if kind == "REVIEW":
                self._move(conn, r["release_id"], after, reviewed_by=p.actor_id, reviewer_key=key)
            else:
                until = min(until, max(self.clock(), r["planned_at"] or self.clock()) + GO_FOR)
                self._move(conn, r["release_id"], after, go_by=p.actor_id, go_key=key, expires_at=until)
            if ref is None:
                ref, sha = own_record(kind, release_id=r["release_id"], person=key, session=p.session_id, asset_sha256=asset, content_sha256=content,
                                      channel_url=r["channel_url"], planned_at=r["planned_at"], visibility=r["visibility"], reason=reason, at=self.clock())
            self._decision(conn, p, job, r["release_id"], kind, key, reason, ref, sha)
            notices.release(conn, job, {**r, "state": after, "expires_at": until})
            return self._view(conn, p.scope.tenant_id, r["release_id"])

    @staticmethod
    def _by_hand(r: dict[str, Any]) -> dict[str, Any]:
        if r["way"] == WAY:
            raise ReleaseError(409, "SENT_BY_THE_APPLICATION", "the application uploads this video itself and reads the receipt from YouTube" if
                               r["platform"] == "youtube" else "the application posts this itself and keeps the answer of the platform as the receipt")
        return r

    def place(self, p: Principal, release_id: str, *, asset_sha256: str, content_sha256: str, reason: str = "") -> dict[str, Any]:
        """Hand the work order to the person who posts. From here on something may be public, so the job can only be closed
        with a receipt or with "not posted"."""
        key = self._person(p, PUBLISHER_ROLE)
        try:
            with self.db.scoped(p.scope.tenant_id) as conn:
                r = self._by_hand(self._load(conn, p, release_id, "GO"))
                job = self._job(conn, p, str(r["job_id"]))
                self._same(r, job, asset_sha256, content_sha256)
                authors, _ = self._check_item(conn, p, job, r["release_id"])
                from brain_nexus.publishing.live_upload import TEXT, go_before_incident

                if go_before_incident(self.engine.db, conn, r, job["platform"]):
                    raise ReleaseError(409, "GO_BEFORE_INCIDENT", TEXT["GO_BEFORE_INCIDENT"][0])
                if key in {r["reviewer_key"], r["go_key"], *r["author_keys"], *authors}:
                    raise ReleaseError(409, "SAME_PERSON", "another person must post: you made, reviewed or released this"
                                       " update")
                if job["not_before"] is not None and job["not_before"] > self.clock():
                    raise ReleaseError(409, "NOT_DUE", "the update is planned for later")
                self._once(conn, job)
                return self._hand(conn, p, job, r, key, reason)
        except IntegrityError:
            raise ReleaseError(409, "ALREADY_PUBLISHED", "this file or text was already posted to this channel") from None

    def _hand(self, conn: Connection, p: Principal, job: dict[str, Any], r: Mapping[str, Any], key: str, reason: str) -> dict[str, Any]:
        """The work order: the gate looks at everything again, and from here on something may be public."""
        dp, req = self._request(p, job, r["release_id"])
        out = self.engine.gate.open_manual_release(conn, dp, req, r["release_id"])
        if out.decision.value != "ALLOW":
            raise ReleaseError(409, out.reason, {**WAITS, **platform_rules.REAL_SENTENCE, **near_repeat.SENTENCE, **trading_signals.GATE_SENTENCE}.get(out.reason, "the publish gate refuses this publication"))
        self._move(conn, r["release_id"], "PLACED", placed_by=p.actor_id, placer_key=key)
        job = self.engine._set(conn, job, p.actor_id, "RECONCILE_REQUIRED", "MANUAL_WORK_ORDER_ISSUED", "manual_work_order_opened", attempts=1,
                               gate_key=req.idempotency_key, synthetic=False, detail={"release_id": str(r["release_id"])})
        self.paths[job["platform"]].ledger(conn, self.engine._ctx(job, p.actor_id, 1), "MANUAL_WORK_ORDER", "MANUAL_RELEASE",
                                           {"release_id": str(r["release_id"]), "channel_url": r["channel_url"]})
        self._decision(conn, p, job, r["release_id"], "PLACE", key, reason or "took this update over to post it")
        return self._view(conn, p.scope.tenant_id, r["release_id"])

    # ---- the hand-over on a standing authorization ---------------------------------------------------------
    def _allowed(self, conn: Connection, p: Principal, brand: str | None, account: str | None = None) -> list[dict[str, Any]]:
        """The authorizations for WhatsApp channels in this person's reach that are in force."""
        rows = conn.execute(text(
            "SELECT g.*, s.display_name AS account_name, s.timezone FROM upload_authorizations g JOIN social_accounts s ON s.account_id=g.account_id AND"
            " s.tenant_id=g.tenant_id WHERE g.tenant_id=:t AND g.platform='whatsapp' AND (CAST(:b AS text) IS NULL OR g.brand_id=:b) AND (CAST(:a AS text) IS NULL"
            " OR g.account_id=:a) AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp()) AND NOT EXISTS (SELECT 1 FROM upload_authorization_ends e WHERE"
            " e.authorization_id=g.authorization_id) ORDER BY g.created_at"), {"t": p.scope.tenant_id, "b": p.scope.brand_id or brand, "a": account}).mappings()
        return [dict(r) for r in rows if account_in_scope(p, r["account_id"]) and property_in_scope(p, r["property_id"])]

    def waiting(self, p: Principal, brand: str | None) -> list[dict[str, Any]]:
        """Finished ordinary pieces a publisher can take over now, and why another one waits. Reads only."""
        self.engine._internal(p)
        assert self.live is not None
        out: list[dict[str, Any]] = []
        with self.db.scoped(p.scope.tenant_id) as conn:
            for g in self._allowed(conn, p, brand):
                conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": g["brand_id"]})
                place = self.live.by_hand(conn, g["tenant_id"], g["brand_id"], g["property_id"], g["account_id"])
                for x in routine.pieces(conn, g, open_jobs=True):
                    if any(o["approval_id"] == str(x["approval_id"]) and o["account_id"] == g["account_id"] for o in out):
                        continue
                    got = place if isinstance(place, str) else routine.basis(conn, self.live, g, x, self.clock())
                    why = got if isinstance(got, str) else None
                    out.append({"approval_id": str(x["approval_id"]), "account_id": g["account_id"], "account_name": g["account_name"], "title": routine.subject(x),
                                "planned": f"{x['planned_date']} {x['slot_local']}" if x["planned_date"] else None, "ready": why is None,
                                "why": None if why is None else {**policy.SENTENCE, **{k: v[0] for k, v in TEXT.items()}, **routine.SENTENCE}.get(why, "A person decides.")})
        return out

    def hand_over(self, p: Principal, *, approval_id: str, account_id: str) -> dict[str, Any]:
        """One step: this person takes a finished ordinary update over and posts it. The standing authorization stands in the place of the review
        and the GO; the same checks run, and the receipt is given as always."""
        key, now, rid = self._person(p, PUBLISHER_ROLE), self.clock(), uuid.uuid4()
        live = self.live
        assert live is not None
        with self.db.scoped(p.scope.tenant_id) as conn:
            conn.execute(text("SELECT manual_releases_expire()"))
        with self.db.scoped(p.scope.tenant_id) as conn:
            why, open_job = routine.NONE, None
            for g in self._allowed(conn, p, None, account_id):
                conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": g["brand_id"]})
                piece = next((x for x in routine.pieces(conn, g, open_jobs=True, limit=1000) if str(x["approval_id"]) == approval_id), None)
                if piece is None:
                    continue
                if (why := routine.consider(conn, live, g, piece, now)) is None:
                    open_job = piece["open_job"]
                    break
            if why is not None:
                raise ReleaseError(409, why, {**policy.SENTENCE, **{k: v[0] for k, v in TEXT.items()}, **routine.SENTENCE}.get(why, "A person decides about this piece."))
        if open_job is None:
            open_job = from_approved.plan(self.engine, p, approval_id=approval_id, account_id=account_id, idempotency_key=f"hand-over:{approval_id}:{account_id}")[1]["job_id"]
        try:
            with self.db.scoped(p.scope.tenant_id) as conn:
                job = self._job(conn, p, str(open_job))
                place = live.by_hand(conn, job["tenant_id"], job["brand_id"], job["property_id"], job["account_id"])
                if isinstance(place, str):
                    raise ReleaseError(409, place, TEXT[place][0])
                self._once(conn, job)
                authors, _ = self._check_item(conn, p, job, rid, standing=True)
                day = now.astimezone(zone_of(place.zone.key)).date()
                try:
                    g = live.standing(conn, job, place, "public", set(authors), None, day)
                    verdict = live.verdict(conn, job, g)
                except _No as e:
                    raise ReleaseError(409, e.code, TEXT[e.code][0]) from None
                if key in {g["giver_key"], *authors}:
                    raise ReleaseError(409, "SAME_PERSON", "another person must post: you made this update or gave the standing permission")
                r = conn.execute(text(
                    f"INSERT INTO manual_releases (release_id, tenant_id, brand_id, account_id, job_id, approval_id, asset_sha256, content_sha256, platform, channel_url,"
                    " environment, state, author_keys, signer_keys, requested_by, requester_key, expires_at, way, authorization_id, channel_day) VALUES (:r, :t, :b, :a, :j,"
                    f" :ap, :h, :c, 'whatsapp', :u, :env, 'REQUESTED', :au, :si, :by, :k, :exp, 'by_hand', :g, :d) RETURNING {COLS}"),
                    {"r": rid, "t": job["tenant_id"], "b": job["brand_id"], "a": job["account_id"], "j": job["job_id"], "ap": job["approval_id"], "h": job["asset_sha256"],
                     "c": _sha(job["content"]), "u": place.channel, "env": canonical_env(self.engine.settings.env), "au": authors, "si": [g["giver_key"]],
                     "by": p.actor_id, "k": key, "exp": now + GO_FOR, "g": g["authorization_id"], "d": day}).mappings().one()
                self._decision(conn, p, job, rid, "REQUEST", key, f"on the standing permission of {g['given_by']}; AI review {verdict}"[:500])
                return self._hand(conn, p, job, dict(r), key, "")
        except IntegrityError as e:
            if getattr(e.orig, "sqlstate", "") == "23514":
                raise ReleaseError(409, "PERMISSION_CHANGED", "the standing permission changed or is used up; look at it again") from None
            raise ReleaseError(409, "ALREADY_PUBLISHED", "this file or text was already posted to this channel") from None

    def receipt(self, p: Principal, release_id: str, *, placement_url: str, asset_sha256: str, observed_at: datetime | None = None,
                note: str = "", visibility: str | None = None) -> dict[str, Any]:
        """The person who posted records the link of the post; without a time it counts as seen now. What counts as one is the platform's to say; a link that was
        recorded anywhere in the installation counts for nothing."""
        key = self._person(p, PUBLISHER_ROLE)
        try:
            return self._receipt(p, key, release_id, placement_url, observed_at or self.clock(), asset_sha256, note or "posted, and seen on the channel", visibility)
        except IntegrityError:
            raise ReleaseError(409, "LINK_ALREADY_USED", "this link is already recorded for another post") from None

    def _receipt(self, p: Principal, key: str, release_id: str, link: str, observed_at: datetime, asset_sha256: str, note: str,
                 visibility: str | None) -> dict[str, Any]:
        with self.db.scoped(p.scope.tenant_id) as conn:
            r = self._by_hand(self._load(conn, p, release_id, "PLACED"))
            job = self._job(conn, p, str(r["job_id"]))
            if key != r["placer_key"]:
                raise ReleaseError(409, "NOT_THE_PUBLISHER", "the person who opened the work order records its receipt")
            path = self.paths[job["platform"]]
            placement_url, ref, proof = path.placement(conn, r, link, visibility)
            if observed_at.tzinfo is None or not r["updated_at"] - timedelta(minutes=5) <= observed_at <= self.clock():
                raise ReleaseError(422, "OBSERVED_AT_INVALID", "the time must be after the work order was opened and not in"
                                   " the future")
            if asset_sha256 != r["asset_sha256"]:
                raise ReleaseError(409, "ASSET_HASH_MISMATCH", "the receipt names another file")
            facts = {"asset_sha256": asset_sha256, "observed_at": format_utc(observed_at), "release_id": str(r["release_id"])}
            path.ledger(conn, self.engine._ctx(job, p.actor_id, 1), "MANUAL_RECEIPT", "RECORDED_BY_HUMAN",
                        {**facts, "note": note, "recorded_by": p.actor_id}, placement_url)
            job = self.engine._set(conn, job, p.actor_id, "PUBLISHED", None, "published", platform_ref=ref,
                                   receipt={"platform": job["platform"], "path": "manual", "placement_url": placement_url, **facts,
                                            "synthetic": False, "source": "MANUAL_ADMIN_ATTESTED", **proof},
                                   detail={"release_id": str(r["release_id"])})
            conn.execute(text("UPDATE publish_records SET delivery_ref=:d WHERE tenant_id=:t AND idempotency_key=:k"),
                         {"d": placement_url, "t": p.scope.tenant_id, "k": f"release:{r['release_id']}"})
            self._move(conn, r["release_id"], "CLOSED", outcome="PUBLISHED", placement_url=placement_url)
            self._decision(conn, p, job, r["release_id"], "RECEIPT", key, note)
            for hook in self.engine.hooks:
                hook(conn, job)
            return self._view(conn, p.scope.tenant_id, r["release_id"])

    def not_placed(self, p: Principal, release_id: str, *, reason: str) -> dict[str, Any]:
        """The person who held the work order states that nothing was posted. The job is closed; a new try starts again."""
        key = self._person(p, PUBLISHER_ROLE)
        with self.db.scoped(p.scope.tenant_id) as conn:
            r = self._by_hand(self._load(conn, p, release_id, "PLACED"))
            if key != r["placer_key"]:
                raise ReleaseError(409, "NOT_THE_PUBLISHER", "the person who opened the work order says whether it was posted")
            job = self.engine._set(conn, self._job(conn, p, str(r["job_id"])), p.actor_id, "FAILED_TERMINAL",
                                   "MANUAL_NOT_PLACED", "failed", detail={"reason": reason})
            self._move(conn, r["release_id"], "CLOSED", outcome="NOT_PLACED")
            self._decision(conn, p, job, r["release_id"], "NOT_PLACED", key, reason)
            return self._view(conn, p.scope.tenant_id, r["release_id"])

    def revoke(self, p: Principal, release_id: str, *, reason: str) -> dict[str, Any]:
        """Stopping is easy: any person with a part in releases can do it, at any step before the work order."""
        role = next((x for x in (GO_ROLE, REVIEWER_ROLE, PUBLISHER_ROLE) if x in p.roles), GO_ROLE)
        way = self._way(p, release_id)
        key = self._person(p, role, None if way == WAY else way)
        with self.db.scoped(p.scope.tenant_id) as conn:
            r = self._load(conn, p, release_id, *(("REQUESTED", "REVIEWED", "GO", "PLACED") if way == WAY else ("REQUESTED", "REVIEWED", "GO")))
            job = self._job(conn, p, str(r["job_id"]))
            if r["state"] != "PLACED":
                self._move(conn, r["release_id"], "REVOKED")
            elif self.live is None or not self.live.tidy(conn, job, now=True):  # its upload began: only while nothing can exist on YouTube
                raise ReleaseError(409, "UPLOAD_NOT_SETTLED", TEXT["UPLOAD_NOT_SETTLED"][0])
            self._decision(conn, p, job, r["release_id"], "REVOKE", key, reason)
            return self._view(conn, p.scope.tenant_id, r["release_id"])


__all__ = ["ManualRelease", "ReleaseError", "closed_reasons", "open_release", "SWITCH", "JOB_HOLD", "REVIEWER_ROLE", "GO_ROLE"]

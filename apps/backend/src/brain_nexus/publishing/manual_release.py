"""Manual release of one WhatsApp update (Mission 44; PROPOSED ADR-0075, beyond RC4; closed by default).

WhatsApp Channels have no publishing API, so a person posts by hand. This module decides whether that person may, and keeps
the record. It sends nothing itself. One update goes through these steps, each by a signed-in person::

    REQUESTED -> REVIEWED -> GO -> PLACED -> CLOSED (PUBLISHED with its receipt, or NOT_PLACED)
             \\---------------\\----> REVOKED / EXPIRED

* Closed (``closed_reasons``) unless this is a staging or production installation with ``BN_MANUAL_RELEASE_ENABLED=1``.
  ``BN_LIVE_PUBLISHING`` stays refused at start-up and the engine still sends nothing real.
* One open release in the whole installation, for one exact file, one exact text and one channel link.
* The independent reviewer, the person who gives the GO and the person who posts are three different people. None of them
  made the content; the reviewer did not approve it either. "Person" is the identity-provider user.
* Every check is made again at every step: the approval of this hash and its sign-offs, a financial sign-off for a regulated
  property, kill switches, owner toggles, planning scope, account status, development-test and synthetic material.
* A review lasts 72 hours, a GO 4 hours. Nothing is extended. A work order is handed out once.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.environment import DEPLOYED, ConfigError, canonical_env
from brain_nexus.core import approval_decision as AD
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.contracts import PublishMode, PublishRequest, Route, format_utc
from brain_nexus.media import media_status, output_class, rights_records
from brain_nexus.memory import revocation
from brain_nexus.publishing.engine.service import PublishingEngine, _sha
from brain_nexus.publishing.whatsapp import from_approved
from brain_nexus.publishing.whatsapp import package as PK
from brain_nexus.publishing.whatsapp.adapter import WhatsAppAdapter

SWITCH = "BN_MANUAL_RELEASE_ENABLED"
REVIEWER_ROLE, GO_ROLE, PUBLISHER_ROLE = "release_reviewer", "release_human", "publisher"
REVIEW_FOR, GO_FOR = timedelta(hours=72), timedelta(hours=4)
CHANNEL = re.compile(r"https://(?:www\.)?whatsapp\.com/channel/[A-Za-z0-9]{10,64}")
OPEN = ("REQUESTED", "REVIEWED", "GO", "PLACED")
WAITING = ("PENDING", "HELD")
JOB_HOLD = "MANUAL_RELEASE_OPEN"
COLS = ("release_id, tenant_id, brand_id, account_id, job_id, approval_id, asset_sha256, content_sha256, channel_url,"
        " environment, state, outcome, author_keys, signer_keys, requested_by, requester_key, reviewed_by, reviewer_key,"
        " go_by, go_key, placed_by, placer_key, placement_url, expires_at, created_at, updated_at")
SHOWN = ("release_id", "brand_id", "account_id", "job_id", "approval_id", "asset_sha256", "content_sha256", "channel_url",
         "environment", "state", "outcome", "requested_by", "reviewed_by", "go_by", "placed_by", "placement_url",
         "expires_at", "created_at", "updated_at")
REASONS = {
    "NOT_DEPLOYED": "This is a development or test installation. Real posts are only possible on a staging or production"
                    " server.",
    "SWITCHED_OFF": f"The manual release is switched off ({SWITCH} is not 1).",
}


class ReleaseError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def closed_reasons(settings: Any, environ: Mapping[str, str] | None = None) -> list[str]:
    """Why no manual release can be made here. Empty = the steps below may be used; it never means "approved"."""
    env = os.environ if environ is None else environ
    try:
        deployed = canonical_env(settings.env) in DEPLOYED and canonical_env(env.get("BN_ENV")) == canonical_env(settings.env)
    except ConfigError:
        deployed = False
    return ([] if deployed else ["NOT_DEPLOYED"]) + ([] if env.get(SWITCH, "") == "1" else ["SWITCHED_OFF"])


def open_release(conn: Connection, tenant: str, job_id: Any) -> dict[str, Any] | None:
    """The open release that holds this job, if any."""
    r = conn.execute(text(f"SELECT {COLS} FROM manual_releases WHERE tenant_id=:t AND job_id=:j AND state = ANY(:s)"
                          " AND (state='PLACED' OR expires_at > clock_timestamp())"),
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

    @property
    def db(self) -> Any:
        return self.engine.db

    # ---- who ---------------------------------------------------------------------------------------------
    def _person(self, p: Principal, role: str) -> str:
        """The caller's human key. Everything that is not a signed-in person of this client's team is refused."""
        if (why := closed_reasons(self.engine.settings, self.environ)):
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

    # ---- what --------------------------------------------------------------------------------------------
    def _job(self, conn: Connection, p: Principal, job_id: str) -> dict[str, Any]:
        job = self.engine._job(conn, p.scope.tenant_id, job_id, lock=True)
        self.engine._visible(p, job)
        if job["platform"] != "whatsapp":
            raise ReleaseError(409, "NOT_A_WHATSAPP_JOB", "only a WhatsApp update can be released by hand")
        conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": job["brand_id"]})
        return job

    def _request(self, p: Principal, job: dict[str, Any], release_id: Any) -> tuple[Principal, PublishRequest]:
        dp = self.engine._delivery_principal(p, job)
        return dp, PublishRequest(
            route=Route(scope=dp.scope, platform=job["platform"], account_id=job["account_id"], format=job["format"]),
            asset_sha256=job["asset_sha256"], idempotency_key=f"release:{release_id}", config_generation=1,
            mode=PublishMode.live, author_id=job["created_by"], approval_id=job["approval_id"])

    def _check_item(self, conn: Connection, p: Principal, job: dict[str, Any], release_id: Any) -> tuple[list[str], list[str]]:
        """Everything about the item itself. Returns (keys of its authors, keys of its approvers)."""
        tenant, brand, sha = job["tenant_id"], job["brand_id"], job["asset_sha256"]

        def refuse(code: str, message: str) -> None:
            raise ReleaseError(409, code, message)

        if job["state"] not in WAITING or job["attempts"]:
            refuse("JOB_NOT_WAITING", "only a job that was never handed over can be released")
        if output_class.is_test_client(conn, tenant):
            refuse("DEVELOPMENT_TEST_OUTPUT", "this is an internal test client; its material is never published")
        dp, req = self._request(p, job, release_id)
        if (why := self.engine.gate.common_refusal(conn, dp, req)):
            refuse(why, "the publish gate refuses this publication")
        if (k := self.whatsapp.store.killed(conn, tenant, job["account_id"])):
            refuse("ACCOUNT_KILL_SWITCH", f"a kill switch is on ({k})")
        status = conn.execute(text("SELECT status FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                              {"t": tenant, "a": job["account_id"]}).scalar()
        if status in ("suspended", "disabled", "archived"):
            refuse(f"ACCOUNT_{status.upper()}", "the account is not in use")
        self._check_material(conn, job)
        row = AD.load(conn, job["approval_id"]) if job["approval_id"] else None
        if row is None or (row["tenant_id"], row["brand_id"]) != (tenant, brand):
            refuse("APPROVAL_REQUIRED", "the update has no approval")
        if (blocked := revocation.approval_block(conn, brand, job["approval_id"])):
            refuse(blocked, "the approval was withdrawn")
        slugs = self.engine.settings.regulated_properties
        if (why := AD.publish_authorization(conn, row, sha, regulated_slugs=slugs)):
            refuse(why, "the approval does not cover this file now")
        times = [s["created_at"] for s in AD._signoffs(conn, row) if s["decision"] == "approve"]
        st = AD.state(conn, row, at=max(times) if times else self.clock(), regulated_slugs=slugs)
        if st.legacy or not st.signers or any(not s["approver_human"] or not s.get("approver_user_id") for s in st.signers):
            refuse("APPROVER_NOT_SIGNED_IN", "every approver must be a person signed in through the identity provider")
        if st.requirement.regulated_content and not any(s["capacity"] == "financial" for s in st.signers):
            refuse("FINANCIAL_REVIEW_REQUIRED", "regulated content needs the sign-off of a financial reviewer")
        self._check_source(conn, job)
        if (why := media_status.publication_refusal(conn, tenant, brand, sha, job["approval_id"])):
            refuse(why, media_status.WHY.get(why, "nobody has approved exactly this version for publication"))
        authors = AD.forbidden_keys(conn, row, AD._run_for(conn, tenant, str(row["approval_id"])))
        # a person nobody can identify could also be the reviewer: every author is a signed-in person or one of our agents
        ids = [k.removeprefix("actor:") for k in authors if k.startswith("actor:")]
        if not ids or any(not i.startswith(AD.WORKLOAD_PREFIXES)
                          and not (AD.human_key(conn, tenant, i) or "").startswith("user:") for i in ids):
            refuse("AUTHOR_NOT_KNOWN", "the person who made this is not known to the identity provider")
        return sorted(authors), sorted({s["human_key"] for s in st.signers})

    @staticmethod
    def _check_material(conn: Connection, job: dict[str, Any]) -> None:
        """The exact text, or a file the library knows as real. Never the sandbox's own or test material."""
        c, sha = job["content"], job["asset_sha256"]
        if c.get("media_type", "none") in ("none", "poll"):
            if c.get("media_type") == "poll" or sha != PK.text_sha(c.get("text", "")):
                raise ReleaseError(409, "ASSET_HASH_MISMATCH", "the approved hash is not the hash of exactly this text")
            return
        if (named := c.get("media_sha256")) not in (None, sha):  # a production piece: its approval covers words and file
            if (bad := from_approved.refusal(conn, job["tenant_id"], job["brand_id"], job["approval_id"],
                                             PK.text_sha(c.get("text", "")), named)):
                raise ReleaseError(409, *bad)
            sha = named
        got = media_status.of(conn, job["tenant_id"], job["brand_id"], [sha])[sha]
        if got["development_test"]:
            raise ReleaseError(409, "DEVELOPMENT_TEST_OUTPUT", "a development test file is never published")
        own = conn.execute(text("SELECT synthetic FROM media_assets WHERE tenant_id=:t AND brand_id=:b AND sha256=:s"),
                           {"t": job["tenant_id"], "b": job["brand_id"], "s": sha}).scalars().all()
        if got["origin"] in ("TEST_FIXTURE", "UNKNOWN") or not own or any(own):
            raise ReleaseError(409, "SYNTHETIC_ITEM", "this file is sandbox material or not in the media library")
        rights = rights_records.effective(conn, job["tenant_id"], job["brand_id"], sha)
        if "whatsapp" not in rights["uses"]:
            raise ReleaseError(409, "RIGHTS_NOT_CLEARED", "the rights of this file are not cleared for WhatsApp",
                               {"reasons": rights["reasons"]})

    @staticmethod
    def _check_source(conn: Connection, job: dict[str, Any]) -> None:
        """The run that wrote the text must have used a real provider and no practice answer. The words of a real production
        run are those of its script; the simulated draft it was opened with is no part of them."""
        p = from_approved.piece(conn, job["tenant_id"], job["brand_id"], job["approval_id"])
        if p is not None and p["sha256"] == job["asset_sha256"]:
            return
        rows = conn.execute(text(
            "SELECT jsonb_path_exists(result, '$.**.answer_source ? (@ == \"provider\")') AS made,"
            " jsonb_path_exists(result, '$.**.answer_source ? (@ like_regex \"^mock\")') AS mock FROM brain_executions"
            " WHERE tenant_id=:t AND brand_id=:b AND (approval_id = CAST(:a AS uuid) OR result->'state'->>'approval_id' ="
            " CAST(:a AS text) OR result->'state'->'w16'->>'approval_id' = CAST(:a AS text))"),
            {"t": job["tenant_id"], "b": job["brand_id"], "a": str(job["approval_id"])}).all()
        if not rows or not any(r[0] for r in rows) or any(r[1] for r in rows):
            raise ReleaseError(409, "SYNTHETIC_ITEM", "the text of this update was not written by a real provider run")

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
        self.engine.get(p, job_id)  # scope check
        with self.db.scoped(p.scope.tenant_id) as conn:
            rid = conn.execute(text("SELECT release_id FROM manual_releases WHERE tenant_id=:t AND job_id=:j"
                                    " ORDER BY created_at DESC LIMIT 1"),
                               {"t": p.scope.tenant_id, "j": uuid.UUID(job_id)}).scalar()
            last = self._view(conn, p.scope.tenant_id, rid) if rid else None
        return {"open": not why, "reasons": [{"code": w, "message": REASONS[w]} for w in why], "release": last,
                "roles": {"request": PUBLISHER_ROLE, "review": REVIEWER_ROLE, "go": GO_ROLE, "place": PUBLISHER_ROLE}}

    def package(self, p: Principal, job_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """(package, job): what the operator gets for this job; it knows whether the work order is open."""
        return PK.load(self.engine, self.whatsapp, p, job_id, release=self.status(p, job_id))

    # ---- the steps ---------------------------------------------------------------------------------------
    def request(self, p: Principal, job_id: str, *, channel_url: str, reason: str) -> dict[str, Any]:
        key = self._person(p, PUBLISHER_ROLE)
        if not CHANNEL.fullmatch(channel_url):
            raise ReleaseError(422, "CHANNEL_URL_INVALID", "give the link of the channel: https://whatsapp.com/channel/…")
        rid = uuid.uuid4()
        with self.db.scoped(p.scope.tenant_id) as conn:
            conn.execute(text("SELECT manual_releases_expire()"))
        try:
            with self.db.scoped(p.scope.tenant_id) as conn:
                job = self._job(conn, p, job_id)
                authors, signers = self._check_item(conn, p, job, rid)
                self._once(conn, job)
                conn.execute(text(
                    "INSERT INTO manual_releases (release_id, tenant_id, brand_id, account_id, job_id, approval_id,"
                    " asset_sha256, content_sha256, channel_url, environment, state, author_keys, signer_keys, requested_by,"
                    " requester_key, expires_at) VALUES (:r, :t, :b, :a, :j, :ap, :h, :c, :u, :env, 'REQUESTED', :au, :si,"
                    " :by, :k, :exp)"),
                    {"r": rid, "t": job["tenant_id"], "b": job["brand_id"], "a": job["account_id"], "j": job["job_id"],
                     "ap": job["approval_id"], "h": job["asset_sha256"], "c": _sha(job["content"]), "u": channel_url,
                     "env": canonical_env(self.engine.settings.env), "au": authors, "si": signers, "by": p.actor_id,
                     "k": key, "exp": self.clock() + REVIEW_FOR})
                self._decision(conn, p, job, rid, "REQUEST", key, reason)
                return self._view(conn, p.scope.tenant_id, rid)
        except IntegrityError:
            raise ReleaseError(409, "ANOTHER_RELEASE_IS_OPEN", "one release at a time: another one is still open in this"
                               " installation") from None

    @staticmethod
    def _once(conn: Connection, job: dict[str, Any]) -> None:
        if conn.execute(text("SELECT 1 FROM manual_releases WHERE tenant_id=:t AND account_id=:a AND asset_sha256=:h"
                             " AND (state='PLACED' OR outcome='PUBLISHED')"),
                        {"t": job["tenant_id"], "a": job["account_id"], "h": job["asset_sha256"]}).first() is not None:
            raise ReleaseError(409, "ALREADY_PUBLISHED", "this file or text was already posted to this channel")

    def review(self, p: Principal, release_id: str, *, asset_sha256: str, content_sha256: str, evidence_ref: str,
               evidence_sha256: str, reason: str) -> dict[str, Any]:
        """The independent review of the release (gate T47) with the reference and hash of its signed record."""
        return self._sign(p, release_id, "REVIEW", REVIEWER_ROLE, "REQUESTED", "REVIEWED", asset_sha256, content_sha256,
                          evidence_ref, evidence_sha256, reason)

    def go(self, p: Principal, release_id: str, *, asset_sha256: str, content_sha256: str, evidence_ref: str,
           evidence_sha256: str, reason: str) -> dict[str, Any]:
        """The named person's GO (gate T50) for this one canary (T51)."""
        return self._sign(p, release_id, "GO", GO_ROLE, "REVIEWED", "GO", asset_sha256, content_sha256, evidence_ref,
                          evidence_sha256, reason)

    def _sign(self, p: Principal, release_id: str, kind: str, role: str, before: str, after: str, asset: str, content: str,
              ref: str, sha: str, reason: str) -> dict[str, Any]:
        key = self._person(p, role)
        if _bad_evidence(ref):
            raise ReleaseError(422, "SYNTHETIC_EVIDENCE", "the evidence must be a real signed record")
        with self.db.scoped(p.scope.tenant_id) as conn:
            r = self._load(conn, p, release_id, before)
            job = self._job(conn, p, str(r["job_id"]))
            self._same(r, job, asset, content)
            authors, signers = self._check_item(conn, p, job, r["release_id"])
            banned = {r["requester_key"], *r["author_keys"], *authors}
            banned |= {*r["signer_keys"], *signers} if kind == "REVIEW" else {r["reviewer_key"]}
            if key in banned:
                raise ReleaseError(409, "SAME_PERSON", "another person must do this step: you already had a part in this"
                                   " content or this release")
            if kind == "REVIEW":
                self._move(conn, r["release_id"], after, reviewed_by=p.actor_id, reviewer_key=key)
            else:
                self._move(conn, r["release_id"], after, go_by=p.actor_id, go_key=key,
                           expires_at=min(r["expires_at"], self.clock() + GO_FOR))
            self._decision(conn, p, job, r["release_id"], kind, key, reason, ref, sha)
            return self._view(conn, p.scope.tenant_id, r["release_id"])

    def place(self, p: Principal, release_id: str, *, asset_sha256: str, content_sha256: str, reason: str) -> dict[str, Any]:
        """Hand the work order to the person who posts. From here on something may be public, so the job can only be closed
        with a receipt or with "not posted"."""
        key = self._person(p, PUBLISHER_ROLE)
        try:
            with self.db.scoped(p.scope.tenant_id) as conn:
                r = self._load(conn, p, release_id, "GO")
                job = self._job(conn, p, str(r["job_id"]))
                self._same(r, job, asset_sha256, content_sha256)
                authors, _ = self._check_item(conn, p, job, r["release_id"])
                if key in {r["reviewer_key"], r["go_key"], *r["author_keys"], *authors}:
                    raise ReleaseError(409, "SAME_PERSON", "another person must post: you made, reviewed or released this"
                                       " update")
                if job["not_before"] is not None and job["not_before"] > self.clock():
                    raise ReleaseError(409, "NOT_DUE", "the update is planned for later")
                self._once(conn, job)
                dp, req = self._request(p, job, r["release_id"])
                out = self.engine.gate.open_manual_release(conn, dp, req, r["release_id"])
                if out.decision.value != "ALLOW":
                    raise ReleaseError(409, out.reason, "the publish gate refuses this publication")
                self._move(conn, r["release_id"], "PLACED", placed_by=p.actor_id, placer_key=key)
                job = self.engine._set(conn, job, p.actor_id, "RECONCILE_REQUIRED", "MANUAL_WORK_ORDER_ISSUED",
                                       "manual_work_order_opened", attempts=1, gate_key=req.idempotency_key,
                                       synthetic=False, detail={"release_id": str(r["release_id"])})
                self.whatsapp._ledger(conn, self.engine._ctx(job, p.actor_id, 1), path="manual", state="MANUAL_WORK_ORDER",
                                      code="MANUAL_RELEASE", detail={"release_id": str(r["release_id"]),
                                                                     "channel_url": r["channel_url"]}, synthetic=False)
                self._decision(conn, p, job, r["release_id"], "PLACE", key, reason)
                return self._view(conn, p.scope.tenant_id, r["release_id"])
        except IntegrityError:
            raise ReleaseError(409, "ALREADY_PUBLISHED", "this file or text was already posted to this channel") from None

    def receipt(self, p: Principal, release_id: str, *, placement_url: str, observed_at: datetime, asset_sha256: str,
                note: str) -> dict[str, Any]:
        """The person who posted records the link of the update. Only a link below the released channel counts."""
        key = self._person(p, PUBLISHER_ROLE)
        with self.db.scoped(p.scope.tenant_id) as conn:
            r = self._load(conn, p, release_id, "PLACED")
            job = self._job(conn, p, str(r["job_id"]))
            if key != r["placer_key"]:
                raise ReleaseError(409, "NOT_THE_PUBLISHER", "the person who opened the work order records its receipt")
            if not re.fullmatch(re.escape(r["channel_url"]) + r"/[0-9]{1,12}", placement_url):
                raise ReleaseError(422, "PLACEMENT_URL_INVALID", "give the link of the update itself: it starts with the link"
                                   " of the released channel and ends with a number")
            if observed_at.tzinfo is None or not r["updated_at"] - timedelta(minutes=5) <= observed_at <= self.clock():
                raise ReleaseError(422, "OBSERVED_AT_INVALID", "the time must be after the work order was opened and not in"
                                   " the future")
            if asset_sha256 != r["asset_sha256"]:
                raise ReleaseError(409, "ASSET_HASH_MISMATCH", "the receipt names another file")
            facts = {"asset_sha256": asset_sha256, "observed_at": format_utc(observed_at), "release_id": str(r["release_id"])}
            self.whatsapp._ledger(conn, self.engine._ctx(job, p.actor_id, 1), path="manual", state="MANUAL_RECEIPT",
                                  code="RECORDED_BY_HUMAN", message_id=placement_url,
                                  detail={**facts, "note": note, "recorded_by": p.actor_id}, synthetic=False)
            job = self.engine._set(conn, job, p.actor_id, "PUBLISHED", None, "published", platform_ref=placement_url,
                                   receipt={"delivery_ref": f"whatsapp-manual:{placement_url}", "platform": "whatsapp",
                                            "path": "manual", "placement_url": placement_url, **facts, "synthetic": False,
                                            "source": "MANUAL_ADMIN_ATTESTED", "verified": "LINK_OF_RELEASED_CHANNEL"},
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
            r = self._load(conn, p, release_id, "PLACED")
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
        key = self._person(p, role)
        with self.db.scoped(p.scope.tenant_id) as conn:
            r = self._load(conn, p, release_id, "REQUESTED", "REVIEWED", "GO")
            self._move(conn, r["release_id"], "REVOKED")
            self._decision(conn, p, self._job(conn, p, str(r["job_id"])), r["release_id"], "REVOKE", key, reason)
            return self._view(conn, p.scope.tenant_id, r["release_id"])


__all__ = ["ManualRelease", "ReleaseError", "closed_reasons", "open_release", "SWITCH", "JOB_HOLD", "REVIEWER_ROLE", "GO_ROLE"]

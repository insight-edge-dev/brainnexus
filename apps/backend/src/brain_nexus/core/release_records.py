"""Named people, two checks and one trial per release (Mission 45; sandbox, pre-T00). Migration 0074.

A platform administrator records who built a release, who checks it on the test server (T19) and who checks it independently
(T47): three different people, one exact place, an end date. Only the named person decides their check, with the digest of
the evidence; each decision holds for the build that is installed at that moment, so a new build needs new decisions. The trial
with one brand (canary) starts only on a server, with a build the owner signed, and is confirmed by the person of the first
check, from something they saw. This module records and refuses. It installs nothing, publishes nothing and takes nothing back.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core import release_manifest as RM
from brain_nexus.core.approval_decision import human_key
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, operator_tenant, require_platform_admin, row
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.redaction import redact

SERVERS = ("staging", "production")
NEEDED = "RELEASE_NOT_CLEARED"
PERSON = {"T19": "qa", "T47": "human"}
# What stands between a release and its trial, in the order a person would solve it.
MISSING = {
    "ENDED": "the time of this record is over; make a new one", "NO_MANIFEST": "this installation was started without a release manifest",
    "NOT_SIGNED": "the owner has not signed this build", "T19": "the check on the test server is not passed for this build",
    "T47": "the independent check is not passed for this build", "NOT_A_SERVER": "a trial runs only on a server, not on this computer",
    "NO_LAUNCH_CHECK": "no launch check of this brand has ended since this build was made", "P0_OPEN": "the last launch check found a serious failure",
    "ANOTHER_TRIAL": "another release is on trial"}


def _decisions(conn: Connection, tenant: str, release: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text("SELECT * FROM release_decisions WHERE tenant_id=:t AND release_id=:r ORDER BY seq DESC"),
                                          {"t": tenant, "r": release}).mappings()]


def _passed(decisions: list[dict[str, Any]], gate: str, manifest: str | None) -> bool:
    """The newest decision for this build is GO. Newest first."""
    d = next((x for x in decisions if x["gate"] == gate and x["manifest_sha256"] == manifest), None)
    return bool(d and d["decision"] == "GO")


def launch_check(conn: Connection, tenant: str, brand: str) -> dict[str, Any] | None:
    """The newest launch check (W25) of this brand that ended, and whether it found a serious failure (T084). Asked under the
    client's own claim. A check that still runs or was cancelled says nothing; it does not cover up the one before."""
    r = conn.execute(text("SELECT execution_id, created_at, failure, result->>'status' AS said FROM brain_executions WHERE tenant_id=:t"
                          " AND brand_id=:b AND spec_workflow_id='W25' AND result->>'status' IS NOT NULL AND status <> 'CANCELLED'"
                          " ORDER BY created_at DESC, execution_id LIMIT 1"), {"t": tenant, "b": brand}).mappings().first()
    if r is None:
        return None
    return {"execution_id": str(r["execution_id"]), "at": r["created_at"], "p0": r["said"] == "P0_OPEN",
            "failure": str((r["failure"] or {}).get("message") or "")[:400]}


def clearances(conn: Connection, tenant: str, brand: str, prop: str | None, platform: str) -> list[dict[str, Any]]:
    """The records that clear the installed build for exactly this place now, each with its decisions (``decisions``, newest first); the
    newest first. Asked under the client's own claim; any doubt gives none."""
    m = RM.status()
    if m["state"] != "VALID":
        return []
    sha = m["manifest"]["manifest_sha256"]
    if (found := launch_check(conn, tenant, brand)) and found["p0"]:
        return []  # found after the trial began: shut at once, whatever was decided before
    out = []
    for r in conn.execute(text(
            "SELECT * FROM release_records WHERE scope_tenant=:t AND scope_brand=:b AND scope_property=:p AND platform=:pl AND manifest_sha256=:m"
            " AND state IN ('canary', 'passed') AND expires_at > clock_timestamp() ORDER BY started_at DESC"),
            {"t": tenant, "b": brand, "p": prop, "pl": platform, "m": sha}).mappings().all():
        d = _decisions(conn, r["tenant_id"], r["release_id"])
        if _passed(d, "T19", sha) and _passed(d, "T47", sha):
            out.append({**r, "decisions": d})
    return out


def live_refusal(conn: Connection, env: str, tenant: str, brand: str, prop: str | None, platform: str) -> str | None:
    """Asked before anything goes live on a server: is the installed build cleared for exactly this place? ``None`` = go on.
    Development and tests have no release. Asked under the client's own claim; any doubt is a refusal."""
    if env not in SERVERS:
        return None
    return None if clearances(conn, tenant, brand, prop, platform) else NEEDED


class ReleaseRecords:
    def __init__(self, db: Any, settings: Any):
        self.db, self.env, self.store = db, settings.env, ClientStore(db, settings)

    def _event(self, conn: Connection, release: Any, event: str, actor: str, **detail: Any) -> None:
        op = operator_tenant()
        conn.execute(text("INSERT INTO release_events (tenant_id, release_id, event, detail, actor) VALUES (:t, :r, :e, CAST(:d AS jsonb), :a)"),
                     {"t": op, "r": release, "e": event, "d": json.dumps(detail, default=str), "a": actor})
        self.store._audit(conn, op, actor, f"release.{event}", str(release), {k: v for k, v in detail.items() if k in ("gate", "decision")})

    @staticmethod
    def _plain(**v: str) -> None:
        for k, x in v.items():
            if redact(x) != x:
                raise ClientError(422, "SECRET_REFUSED", f"{k} looks like it contains a key or a password")

    @staticmethod
    def _find(conn: Connection, release_id: str, lock: bool = True) -> dict[str, Any]:
        r = conn.execute(text("SELECT * FROM release_records WHERE tenant_id=:t AND release_id=:r" + (" FOR UPDATE" if lock else "")),
                         {"t": operator_tenant(), "r": uuid.UUID(release_id)}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "release not found")
        return dict(r)

    def _missing(self, conn: Connection, r: dict[str, Any], decisions: list[dict[str, Any]], found: dict[str, Any] | None) -> list[str]:
        m = RM.status()
        sha = (m["manifest"] or {}).get("manifest_sha256") if m["state"] in ("VALID", "UNSIGNED") else None
        other = conn.execute(text("SELECT 1 FROM release_records WHERE tenant_id=:t AND state='canary' AND release_id<>:r"),
                             {"t": operator_tenant(), "r": r["release_id"]}).first()
        made = str((m["manifest"] or {}).get("created_at") or "9999")  # a build without a time was checked by nobody
        no = {"ENDED": r["expires_at"] <= datetime.now(timezone.utc), "NO_MANIFEST": sha is None, "NOT_SIGNED": m["state"] != "VALID",
              "T19": not _passed(decisions, "T19", sha), "T47": not _passed(decisions, "T47", sha),
              "NO_LAUNCH_CHECK": found is None or not found["p0"] and format_utc(found["at"]) < made, "P0_OPEN": bool(found and found["p0"]),
              "NOT_A_SERVER": self.env not in SERVERS, "ANOTHER_TRIAL": other is not None}
        return [k for k, v in no.items() if v]

    def _launch(self, r: dict[str, Any]) -> dict[str, Any] | None:
        with self.db.scoped(r["scope_tenant"], r["scope_brand"]) as conn:
            return launch_check(conn, r["scope_tenant"], r["scope_brand"])

    def _open(self, conn: Connection, r: dict[str, Any], decisions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """What is missing, in words; a serious failure with its name, who built the release, and where the check can be read."""
        found, out = self._launch(r), []
        for k in self._missing(conn, r, decisions, found):
            words, href = MISSING[k], None
            if k == "P0_OPEN" and found:
                words = f"{words}: {redact(found['failure']) or 'see the check'}. {r['builder']} built this release and corrects it"
                href = f"/executions/workflow/{found['execution_id']}"
            out.append({"code": k, "text": words, "href": href})
        return out

    def _view(self, conn: Connection, r: dict[str, Any]) -> dict[str, Any]:
        d = _decisions(conn, r["tenant_id"], r["release_id"])
        ev = conn.execute(text("SELECT event, detail, actor, at FROM release_events WHERE tenant_id=:t AND release_id=:r ORDER BY seq LIMIT 500"),
                          {"t": r["tenant_id"], "r": r["release_id"]}).mappings()
        sha = (RM.installed() or {}).get("manifest_sha256")
        return {**row(r), "decisions": [{**row(x), "for_this_build": x["manifest_sha256"] == sha} for x in d], "events": [row(e) for e in ev],
                "missing": self._open(conn, r, d) if r["state"] == "open" else []}

    # ---- people ------------------------------------------------------------------------------------------------
    def list(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            rows = conn.execute(text("SELECT * FROM release_records WHERE tenant_id=:t ORDER BY created_at DESC LIMIT 100"),
                                {"t": operator_tenant()}).mappings().all()
            return {"me": p.actor_id, "items": [self._view(conn, dict(r)) for r in rows]}

    def record(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        """The named people of a release (the ``h0`` record)."""
        require_platform_admin(p)
        op, who = operator_tenant(), {k: (body.get(k) or "").strip() for k in ("builder", "qa", "human")}
        if not all(who.values()):  # Mission 47: the people who hold these duties until they are withdrawn (part 5 of the amendment; else they are named here)
            from brain_nexus.core import standing_roles as SR

            with self.db.scoped(op) as conn:
                held = {k: SR.holder(conn, d) for k, d in SR.OF_RELEASE.items() if not who[k]}
            if any(h is None for h in held.values()):
                raise ClientError(422, "THREE_PEOPLE_REQUIRED", "name the builder and the two people who check; nobody holds each of these duties at this moment")
            who |= {k: h["account"] for k, h in held.items() if h}
        self._plain(name=body["name"], **who)
        if body["expires_at"] <= datetime.now(timezone.utc):
            raise ClientError(422, "VALIDATION_FAILED", "the end is in the past")
        self.store.ensure_operator()
        if body["scope_tenant"] == op or body["scope_tenant"] not in self.store.tenant_ids():
            raise ClientError(404, "NOT_FOUND", "client not found")
        with self.db.scoped(body["scope_tenant"]) as conn:
            if conn.execute(text("SELECT 1 FROM properties WHERE tenant_id=:t AND brand_id=:b AND property_id=:p"),
                            {"t": body["scope_tenant"], "b": body["scope_brand"], "p": body["scope_property"]}).first() is None:
                raise ClientError(404, "NOT_FOUND", "this brand has no such property")
        with self.db.scoped(op) as conn:
            if len({human_key(conn, op, a) for a in who.values()}) < 3 or len({a.lower() for a in who.values()}) < 3:
                raise ClientError(422, "THREE_PEOPLE_REQUIRED", "the builder and the two people who check are three different people")
            r = dict(conn.execute(text(
                "INSERT INTO release_records (tenant_id, name, scope_tenant, scope_brand, scope_property, platform, builder, qa, human, expires_at,"
                " created_by) VALUES (:t, :n, :st, :sb, :sp, :pl, :builder, :qa, :human, :x, :by) RETURNING *"),
                {"t": op, "n": body["name"].strip(), "st": body["scope_tenant"], "sb": body["scope_brand"], "sp": body["scope_property"],
                 "pl": body["platform"], **who, "x": body["expires_at"], "by": p.actor_id}).mappings().one())
            self._event(conn, r["release_id"], "recorded", p.actor_id, **who)
            return self._view(conn, r)

    def decide(self, p: Principal, release_id: str, gate: str, decision: str, evidence_sha256: str, evidence_name: str, intent: str
               ) -> dict[str, Any]:
        """One check by its named person (the ``stage-gate`` decision)."""
        require_platform_admin(p)
        self._plain(evidence_name=evidence_name, intent=intent)
        m = RM.installed()
        op = operator_tenant()
        from brain_nexus.core import standing_roles as SR

        with self.db.scoped(op) as conn:  # Mission 47: its own transaction, so a suspension stays on record
            no = SR.refuse_suspended(conn, SR.OF_RELEASE[PERSON[gate]], p.actor_id)
        if no:
            raise ClientError(409, no, "your duty is suspended until a Super Admin confirms it (AI Governance Center)")
        try:
            with self.db.scoped(op) as conn:
                r = self._find(conn, release_id)
                if p.actor_id != r[PERSON[gate]]:
                    raise ClientError(403, "NOT_YOUR_CHECK", f"this check belongs to {r[PERSON[gate]]}")
                if r["state"] != "open" or r["expires_at"] <= datetime.now(timezone.utc):
                    raise ClientError(409, "WRONG_STATE", "this release takes no decision any more")
                if m is None:
                    raise ClientError(409, "NO_MANIFEST", MISSING["NO_MANIFEST"])
                if gate == "T47" and decision == "GO" and not _passed(_decisions(conn, op, r["release_id"]), "T19", m["manifest_sha256"]):
                    raise ClientError(409, "ORDER", MISSING["T19"])
                conn.execute(text(
                    "INSERT INTO release_decisions (tenant_id, scope_tenant, release_id, gate, decision, manifest_sha256, evidence_sha256, evidence_name,"
                    " intent, decided_by) VALUES (:t, :st, :r, :g, :d, :m, :e, :en, :i, :by)"),
                    {"t": op, "st": r["scope_tenant"], "r": r["release_id"], "g": gate, "d": decision, "m": m["manifest_sha256"],
                     "e": evidence_sha256, "en": evidence_name.strip(), "i": intent.strip(), "by": p.actor_id})
                self._event(conn, r["release_id"], "decided", p.actor_id, gate=gate, decision=decision, evidence=evidence_name)
                return self._view(conn, r)
        except IntegrityError:
            raise ClientError(409, "ALREADY_USED", "this evidence was used for a decision already") from None

    def _state(self, conn: Connection, r: dict[str, Any], state: str, **cols: Any) -> dict[str, Any]:
        at = "started_at" if state == "canary" else "ended_at"
        return dict(conn.execute(text(f"UPDATE release_records SET state=:s, {at}=clock_timestamp(), manifest_sha256=coalesce(:m, manifest_sha256)"
                                      " WHERE tenant_id=:t AND release_id=:r RETURNING *"),
                                 {"s": state, "m": cols.get("manifest"), "t": r["tenant_id"], "r": r["release_id"]}).mappings().one())

    def start(self, p: Principal, release_id: str, reason: str) -> dict[str, Any]:
        """The GO of the independent person for the one trial. Refused while anything is missing."""
        require_platform_admin(p)
        self._plain(reason=reason)
        try:
            with self.db.scoped(operator_tenant()) as conn:
                r = self._find(conn, release_id)
                if p.actor_id != r["human"]:
                    raise ClientError(403, "NOT_YOUR_CHECK", f"only {r['human']} starts the trial")
                if r["state"] != "open":
                    raise ClientError(409, "WRONG_STATE", "this release was on trial already or is withdrawn")
                if (no := self._missing(conn, r, _decisions(conn, r["tenant_id"], r["release_id"]), self._launch(r))):
                    raise ClientError(409, NEEDED, "; ".join(MISSING[k] for k in no), details={"missing": no})
                r = self._state(conn, r, "canary", manifest=RM.installed()["manifest_sha256"])  # type: ignore[index]
                self._event(conn, r["release_id"], "canary_started", p.actor_id, reason=reason)
                return self._view(conn, r)
        except IntegrityError:
            raise ClientError(409, NEEDED, MISSING["ANOTHER_TRIAL"], details={"missing": ["ANOTHER_TRIAL"]}) from None

    def observe(self, p: Principal, release_id: str, what: str, evidence: str) -> dict[str, Any]:
        require_platform_admin(p)
        self._plain(what=what, evidence=evidence)
        with self.db.scoped(operator_tenant()) as conn:
            r = self._find(conn, release_id)
            if r["state"] != "canary":
                raise ClientError(409, "WRONG_STATE", "this release is not on trial")
            self._event(conn, r["release_id"], "observed", p.actor_id, what=what, evidence=evidence)
            return self._view(conn, r)

    def _upload_is_known(self, r: dict[str, Any]) -> None:
        """Mission 47: while the trial upload of the application has no receipt yet, nobody can say that the trial passed."""
        with self.db.scoped(r["scope_tenant"], r["scope_brand"]) as conn:
            if conn.execute(text("SELECT 1 FROM application_uploads WHERE tenant_id=:t AND record_id=:r AND canary AND state='SENDING'"),
                            {"t": r["scope_tenant"], "r": r["release_id"]}).first() is not None:
                raise ClientError(409, "UPLOAD_NOT_CONFIRMED", "the trial upload has no receipt from YouTube yet; wait for it, then look at the video")

    def finish(self, p: Principal, release_id: str, result: str, reason: str) -> dict[str, Any]:
        """passed: by the person of the first check, after something was observed. rolled_back, withdrawn: by every administrator."""
        require_platform_admin(p)
        self._plain(reason=reason)
        with self.db.scoped(operator_tenant()) as conn:
            r = self._find(conn, release_id)
            if r["state"] != ("open" if result == "withdrawn" else "canary"):
                raise ClientError(409, "WRONG_STATE", "that does not fit where this release stands")
            if result == "passed":
                if p.actor_id != r["qa"]:
                    raise ClientError(403, "NOT_YOUR_CHECK", f"only {r['qa']} confirms the trial")
                if conn.execute(text("SELECT 1 FROM release_events WHERE tenant_id=:t AND release_id=:r AND event='observed'"),
                                {"t": r["tenant_id"], "r": r["release_id"]}).first() is None:
                    raise ClientError(409, "NOTHING_OBSERVED", "record first what was seen on trial, and where")
                self._upload_is_known(r)
            r = self._state(conn, r, result)
            self._event(conn, r["release_id"], "canary_passed" if result == "passed" else result, p.actor_id, reason=reason)
            return self._view(conn, r)


__all__ = ["MISSING", "NEEDED", "ReleaseRecords", "clearances", "launch_check", "live_refusal"]

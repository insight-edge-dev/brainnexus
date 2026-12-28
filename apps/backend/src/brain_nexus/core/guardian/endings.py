"""Approvals and rights that ended, and what still depends on them (Mission 45, blocker RL08; sandbox, pre-T00). Migration 0069.

``sweep`` runs every minute for every brand and may run again at any time, after a crash or an outage too: each end is recorded
once, a post that has not started waits (``HELD`` with the reason), and each post that is public, or may be, with a file whose
right ended becomes one lasting entry. A publication and its receipt are never changed and nothing is taken down: a person says
what they did and when they saw it, another person confirms it.

The publish gate does not trust the sweep: ``rights_refusal`` reads the rights again before each send, so a sweep that did not
run lets nothing through. An approval that ended is refused there as before.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.approval_decision import human_key
from brain_nexus.core.authz import Principal, why_not_property
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, operator_tenant, row
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.guardian import SYSTEM
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import measure as ME
from brain_nexus.core.redaction import redact

SOURCE, MEASURE = "ending", "endings_pass"
APPROVAL, RIGHTS, UNREADABLE = "APPROVAL_EXPIRED", "RIGHTS_ENDED", "RIGHTS_UNREADABLE"
UNSENT, UNKNOWN = ("PENDING", "FAILED_RETRYABLE", "HELD"), ("DELIVERING", "RECONCILE_REQUIRED")
FRESH = timedelta(minutes=5)
_HASH = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")
TEAM, CONFIRM = frozenset({"tenant_admin", "brand_editor", "publisher"}), frozenset({"tenant_admin", "sandbox_approver"})
OUTCOMES = {"taken_down": "I took it down", "renewed": "The right was renewed", "never_public": "It was never public"}


def files_of(content: Any, asset_sha256: str) -> list[str]:
    """Every file a post names, with the post itself."""
    return list(dict.fromkeys([asset_sha256, *_HASH.findall(json.dumps(content, default=str))]))


def ended_rights(conn: Connection, tenant: str, brand: str, shas: list[str], now: datetime, known: dict[str, Any] | None = None
                 ) -> list[dict[str, Any]]:
    """The rights these files rest on that were given and are over. A right nobody decided is not here: other rules refuse it.
    ``known``: what one pass has read already."""
    from brain_nexus.media import rights_records as RR

    out: dict[str, dict[str, Any]] = {}
    known = {} if known is None else known
    for sha in shas:
        if sha not in known:
            known[sha] = RR.effective(conn, tenant, brand, sha, as_of=format_utc(now))
        for s in known[sha]["sources"]:
            why = ("revoked" if s["decision"] in ("REVOKED", "RESTRICTED") else
                   "expired" if s["decision"] == "CLEARED" and s["expires_at"] and s["expires_at"] <= format_utc(now) else None)
            if why:
                out[s["decision_id"]] = {"decision_id": s["decision_id"], "sha256": s["sha256"], "why": why}
    return list(out.values())


def rights_refusal(conn: Connection, tenant: str, brand: str, contents: list[Any], asset_sha256: str, now: datetime | None = None
                   ) -> str | None:
    from brain_nexus.media import rights_records as RR

    known: dict[str, Any] = {}
    shas = list(dict.fromkeys(h for c in contents or [{}] for h in files_of(c, asset_sha256)))
    if ended_rights(conn, tenant, brand, shas, now or datetime.now(timezone.utc), known):
        return RIGHTS
    return UNREADABLE if any(RR.UNREADABLE in k["reasons"] for k in known.values()) else None


class Endings:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.store = db, settings, ClientStore(db, settings)

    # ---- the sweep ---------------------------------------------------------------------------------------------
    @staticmethod
    def _record(conn: Connection, tenant: str, brand: str) -> None:
        """Each end once, whoever sweeps and however often. The database's own clock decides."""
        a = {"t": tenant, "b": brand}
        conn.execute(text(
            "INSERT INTO guardian_endings (tenant_id, brand_id, kind, ref, subject, why, ended_at) SELECT tenant_id, brand_id, 'approval',"
            " approval_id::text, coalesce(asset_sha256, subject_ref), 'expired', expires_at FROM approvals WHERE tenant_id=:t AND"
            " brand_id=:b AND decision IN ('GO', 'PENDING') AND expires_at <= clock_timestamp() ON CONFLICT DO NOTHING"), a)
        conn.execute(text(
            "INSERT INTO guardian_endings (tenant_id, brand_id, kind, ref, subject, why, ended_at) SELECT :t, :b, 'right',"
            " decision_id::text, sha256, CASE WHEN decision='CLEARED' THEN 'expired' ELSE 'revoked' END,"
            " CASE WHEN decision='CLEARED' THEN expires_at ELSE created_at END FROM (SELECT DISTINCT ON (sha256) * FROM"
            " media_rights_decisions WHERE tenant_id=:t AND brand_id=:b ORDER BY sha256, seq DESC) d WHERE decision <> 'CLEARED' OR"
            " expires_at <= clock_timestamp() ON CONFLICT DO NOTHING"), a)

    def sweep(self, tenant: str, brand: str) -> dict[str, int]:
        from brain_nexus.publishing.engine.registry import AdapterRegistry
        from brain_nexus.publishing.engine.service import PublishingEngine

        eng = PublishingEngine(self.db, self.settings, AdapterRegistry())
        held = 0
        with self.db.scoped(tenant, brand) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('guardian.endings:' || :t || ':' || :b, 0))"),
                         {"t": tenant, "b": brand})  # two sweeps of one brand follow each other
            self._record(conn, tenant, brand)
            now = conn.execute(text("SELECT clock_timestamp()")).scalar_one()
            over = {r["ref"]: r["ending_id"] for r in conn.execute(text(
                "SELECT ref, ending_id FROM guardian_endings WHERE tenant_id=:t AND brand_id=:b AND kind='right'"),
                {"t": tenant, "b": brand}).mappings()}
            jobs = conn.execute(text(
                "SELECT j.job_id, j.state, j.last_code, j.synthetic, j.platform, j.platform_ref, j.asset_sha256, j.content,"
                " a.expires_at <= clock_timestamp() AS approval_over FROM publication_jobs j LEFT JOIN approvals a ON"
                " a.tenant_id=j.tenant_id AND a.approval_id=j.approval_id WHERE j.tenant_id=:t AND j.brand_id=:b AND j.state = ANY(:s)"
                " ORDER BY j.created_at"), {"t": tenant, "b": brand, "s": [*UNSENT, *UNKNOWN, "PUBLISHED"]}).mappings().all()
            known: dict[str, Any] = {}
            for j in jobs:
                gone = ended_rights(conn, tenant, brand, files_of(j["content"], j["asset_sha256"]), now, known) if over else []
                if j["state"] in UNSENT:
                    code = RIGHTS if gone else APPROVAL if j["approval_over"] else None
                    held += bool(code) and self._hold(conn, eng, tenant, str(j["job_id"]), str(code))
                elif not j["synthetic"]:  # a practice delivery is public nowhere
                    for g in gone:
                        conn.execute(text(
                            "INSERT INTO guardian_end_items (tenant_id, brand_id, ending_id, job_id, platform, platform_ref, todo) VALUES"
                            " (:t, :b, :e, :j, :pl, :ref, :d) ON CONFLICT DO NOTHING"),
                            {"t": tenant, "b": brand, "e": over[g["decision_id"]], "j": j["job_id"], "pl": j["platform"],
                             "ref": j["platform_ref"], "d": "take_down_or_renew" if j["state"] == "PUBLISHED" else "find_out"})
            self._alerts(conn, tenant, brand)
        return {"jobs": len(jobs), "held": held}

    @staticmethod
    def _hold(conn: Connection, eng: Any, tenant: str, job_id: str, code: str) -> bool:
        cur = eng._job(conn, tenant, job_id, lock=True)  # read again under its lock: it may have started since
        if cur["state"] not in UNSENT or (cur["state"] == "HELD" and cur["last_code"] in (APPROVAL, RIGHTS)) or eng._released(conn, cur):
            return False
        eng._set(conn, cur, SYSTEM, "HELD", code, "held", detail={"stage": "ended_approval_or_right"})
        return True

    @staticmethod
    def _alerts(conn: Connection, tenant: str, brand: str) -> None:
        a = {"t": tenant, "b": brand}
        link, found = "/platform/guardian/endings", []
        for code, what, act in ((APPROVAL, "the approval ended", "Ask for a new approval of the piece."),
                                (RIGHTS, "the right to a file in it ended", "Renew the right, or make the piece without this file.")):
            n = conn.execute(text("SELECT count(*) FROM publication_jobs WHERE tenant_id=:t AND brand_id=:b AND state='HELD' AND"
                                  " last_code=:c"), {**a, "c": code}).scalar_one()
            if n:
                found.append(AL.Finding(SOURCE, "ending.posts_wait", f"ending:{brand}:{code}", "warning", f"{n} post(s) wait: {what}",
                                        "Other posts go on.", act, link, brand_id=brand))
        for i in conn.execute(text("SELECT item_id, platform, todo FROM guardian_end_items WHERE tenant_id=:t AND brand_id=:b AND state"
                                   " <> 'settled'"), a).mappings():
            public = i["todo"] == "take_down_or_renew"
            found.append(AL.Finding(
                SOURCE, "ending.public", f"ending:item:{i['item_id']}", "critical",
                f"A post on {i['platform']} {'uses' if public else 'may use'} a file without a right",
                "The right ended or was taken back. This system takes nothing down." if public else
                "It is not known whether the post arrived, and the right to a file in it ended.",
                "Take it down on the platform or renew the right, then record it.", link, brand_id=brand, subject_type="publication",
                subject_id=str(i["item_id"])))
        others = [r[0] for r in conn.execute(text("SELECT fingerprint FROM guardian_alerts WHERE tenant_id=:t AND source=:s AND"
                                                  " state='open' AND brand_id IS DISTINCT FROM :b"), {**a, "s": SOURCE})]
        AL.settle(conn, tenant, SOURCE, found, keep=others, how="nothing depends on it any more, or two people settled it")

    def run(self) -> dict[str, Any]:
        """One pass over every client. One brand that fails does not stop the others, and the pass then counts as failed."""
        import logging

        op, failed, brands = operator_tenant(), 0, 0
        self.store.ensure_operator()
        for t in self.store.tenant_ids():
            if t == op:
                continue
            with self.db.scoped(t) as conn:
                mine = [r[0] for r in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t ORDER BY brand_id"), {"t": t})]
            for b in mine:
                brands += 1
                try:
                    self.sweep(t, b)
                except Exception:  # noqa: BLE001 - counted, shown and alerted below
                    failed += 1
                    logging.getLogger("brain_nexus.guardian").exception("sweep failed", extra={"event": "guardian_sweep_failed"})
        with self.db.scoped(op) as conn:
            ME.store(conn, op, MEASURE, "all", float(failed), "failed", "critical" if failed else "ok", "the sweep itself", brands=brands)
            found = [AL.Finding("ending_sweep", "ending.sweep_failed", "ending:sweep", "critical", "Ended approvals and rights are not swept",
                                f"{failed} of {brands} brands failed. The gate still refuses each post whose approval or right ended.",
                                "Look at the log of the core worker.", "/platform/guardian/endings")] if failed else []
            AL.settle(conn, op, "ending_sweep", found, how="the sweep runs again")
        return {"brands": brands, "failed": failed}

    def last(self, now: datetime | None = None) -> dict[str, Any]:
        with self.db.scoped(operator_tenant()) as conn:
            r = conn.execute(text("SELECT measured_at, value FROM guardian_measurements WHERE tenant_id=:t AND measure=:m ORDER BY"
                                  " measured_at DESC LIMIT 1"), {"t": operator_tenant(), "m": MEASURE}).first()
        return {"at": r[0].isoformat() if r else None, "every_minutes": 1, "failed": int(r[1]) if r else None,
                "running": bool(r and (now or datetime.now(timezone.utc)) - r[0] <= FRESH)}

    # ---- people ------------------------------------------------------------------------------------------------
    def _where(self, p: Principal, tenant: str) -> None:
        if not is_platform_admin(p) and tenant != p.scope.tenant_id:
            raise ClientError(403, "SCOPE_DENIED", "client is outside the authenticated scope")

    def _item(self, conn: Connection, p: Principal, tenant: str, item: str) -> dict[str, Any]:
        r = conn.execute(text("SELECT * FROM guardian_end_items WHERE tenant_id=:t AND item_id=:i FOR UPDATE"),
                         {"t": tenant, "i": uuid.UUID(item)}).mappings().first()
        if r is None or p.scope.brand_id not in (None, r["brand_id"]):
            raise ClientError(404, "NOT_FOUND", "entry not found")
        prop = conn.execute(text("SELECT property_id FROM publication_jobs WHERE tenant_id=:t AND job_id=:j"),
                            {"t": tenant, "j": r["job_id"]}).scalar()
        if (why := why_not_property(p, prop)) is not None:  # Mission 46
            raise ClientError(403, "SCOPE_DENIED", why)
        return dict(r)

    def _save(self, conn: Connection, p: Principal, i: dict[str, Any], event: str, **cols: Any) -> dict[str, Any]:
        sets = ", ".join(f"{k}=:{k}" for k in cols)
        out = dict(conn.execute(text(f"UPDATE guardian_end_items SET {sets} WHERE item_id=:i RETURNING *"),
                                {**cols, "i": i["item_id"]}).mappings().one())
        self.store._audit(conn, i["tenant_id"], p.actor_id, f"guardian.ending_{event}", str(i["item_id"]),
                          {"job_id": str(i["job_id"]), "outcome": out["outcome"]})
        return out

    def report(self, p: Principal, tenant: str, item: str, outcome: str, note: str, observed_at: datetime) -> dict[str, Any]:
        """A person says what they did and when they saw it. A new report replaces one that nobody confirmed."""
        self._where(p, tenant)
        if not p.human or not (is_platform_admin(p) or p.roles & TEAM):
            raise ClientError(403, "ROLE_REQUIRED", "a person of the team reports this")
        if redact(note) != note:
            raise ClientError(422, "SECRET_REFUSED", "the note looks like it contains a key or a password")
        with self.db.scoped(tenant) as conn:
            i = self._item(conn, p, tenant, item)
            if i["state"] == "settled":
                raise ClientError(409, "WRONG_STATE", "this entry is settled")
            if not i["created_at"] - timedelta(days=1) <= observed_at <= datetime.now(timezone.utc) + timedelta(minutes=1):
                raise ClientError(422, "VALIDATION_FAILED", "say when you saw it: after the right ended, and not in the future")
            return self.view(self._save(conn, p, i, "reported", state="reported", outcome=outcome, report_note=note.strip(),
                                        observed_at=observed_at, reported_by=p.actor_id,
                                        reported_key=human_key(conn, tenant, p.actor_id, p.user_id)))

    def confirm(self, p: Principal, tenant: str, item: str) -> dict[str, Any]:
        """A second person looked. "Renewed" counts only when the record of the right says so."""
        self._where(p, tenant)
        if not p.human or not (is_platform_admin(p) or p.roles & CONFIRM):
            raise ClientError(403, "ROLE_REQUIRED", "an administrator or an approver confirms this")
        with self.db.scoped(tenant) as conn:
            brand = self._item(conn, p, tenant, item)["brand_id"]
        with self.db.scoped(tenant, brand) as conn:
            i = self._item(conn, p, tenant, item)
            if i["state"] != "reported":
                raise ClientError(409, "WRONG_STATE", "nobody has reported yet what was done")
            me = human_key(conn, tenant, p.actor_id, p.user_id)
            if me == i["reported_key"] or p.actor_id == i["reported_by"]:
                raise ClientError(403, "SECOND_PERSON_REQUIRED", "another person confirms it, not the one who reported it")
            if i["outcome"] == "renewed":
                j = conn.execute(text("SELECT content, asset_sha256 FROM publication_jobs WHERE tenant_id=:t AND job_id=:j"),
                                 {"t": tenant, "j": i["job_id"]}).mappings().one()
                if (code := rights_refusal(conn, tenant, brand, [j["content"]], j["asset_sha256"])) == UNREADABLE:
                    raise ClientError(409, code, "the record of where a file in this post comes from cannot be read: add the file again")
                if code:
                    raise ClientError(409, RIGHTS, "the right to a file in this post is still over: record its renewal in the media library")
            out = self._save(conn, p, i, "settled", state="settled", settled_by=p.actor_id, settled_key=me,
                             settled_at=datetime.now(timezone.utc))
            AL.resolve(conn, tenant, f"ending:item:{item}", "two people settled it", p.actor_id)
            return self.view(out)

    @staticmethod
    def view(i: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in row(i).items() if not k.endswith("_key")}

    def list(self, tenants: list[str], brand: str | None) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        waiting: list[dict[str, Any]] = []
        for t in tenants:
            with self.db.scoped(t) as conn:
                a = {"t": t, "b": brand}
                items += [self.view(dict(r)) for r in conn.execute(text(
                    "SELECT i.*, e.why, e.ended_at FROM guardian_end_items i JOIN guardian_endings e USING (tenant_id, ending_id) WHERE"
                    " i.tenant_id=:t AND (CAST(:b AS text) IS NULL OR i.brand_id=:b) ORDER BY (i.state = 'settled'), i.created_at DESC"
                    " LIMIT 200"), a).mappings()]
                waiting += [row(r) for r in conn.execute(text(
                    "SELECT tenant_id, brand_id, job_id, platform, last_code AS why, updated_at AS since FROM publication_jobs WHERE"
                    " tenant_id=:t AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND state='HELD' AND last_code = ANY(:c) ORDER BY"
                    " updated_at DESC LIMIT 200"), {**a, "c": [APPROVAL, RIGHTS]}).mappings()]
        return {"items": items, "waiting": waiting, "sweep": self.last()}


__all__ = ["APPROVAL", "Endings", "OUTCOMES", "RIGHTS", "UNREADABLE", "ended_rights", "files_of", "rights_refusal"]

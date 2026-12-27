"""W27/W28 Guardian (Batch 5 lane E): context facts, step inputs (by step index), finalizers and the approval hook.

Context (prepare), in the requester's tenant/brand scope:

* ``guardian_request``: the structured request (observations are caller data, manual or synthetic; note sanitized).
* ``as_of``: the system clock.
* W27 only: ``watchdog_state`` (the independent watchdog's allowlisted state, read-only, path from
  ``BN_WATCHDOG_STATE``), ``backup_state`` (``read_backup_state``: path from ``BN_BACKUP_DIR`` only, read-only,
  checksums verified, never restored or written) and ``credit_client`` (how long the client's
  own credits last) or, for a client without any, ``credit_wallet`` (the brand's synthetic W30 wallet, RLS).

Finalize checks the sealed hash chain, then writes one PENDING approval (author = the requester) or ends HELD:
W27 with an open P0 (watchdog unobservable, backup/restore unverified, uncontained P0 security incident); W28 with no
observation at all. Nothing is probed, restored, recharged, switched, acknowledged, reset or published.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path
from typing import TYPE_CHECKING, Any

from brain_nexus.agents.central_brain.analytics_pipeline import _insert_approval, _item, _now, _val
from brain_nexus.agents.central_brain.contracts import ContextItem, ExecutionContext, ExecutionPlan, ObjectiveRequest, Trust
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.agents.central_brain.skills_analytics import chain_ok

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

BACKUP_ENV = "BN_BACKUP_DIR"
WATCHDOG_ENV = "BN_WATCHDOG_STATE"
BACKUP_ID = re.compile(r"^[0-9]{8}T[0-9]{6}Z$")
SUM_LINE = re.compile(r"^([0-9a-f]{64}) [ *]\./([A-Za-z0-9][A-Za-z0-9_.-]{0,120})$")
MAX_SUMS_BYTES = 64 * 1024
MAX_FILE_BYTES = 8 * 1024 ** 3
PENDING_TEXT = {"W27": "continuity evidence recorded; pending independent human approval (nothing retried, "
                       "restored, recharged or switched)",
                "W28": "lifecycle evidence recorded; pending independent human approval (nothing probed or renewed)"}


def read_backup_state(path: str | None) -> dict[str, Any]:
    """Read-only backup metadata: ``<dir>/LATEST`` -> ``<dir>/<id>/SHA256SUMS`` -> every listed file re-hashed.
    The directory comes only from the environment; no request names a path. Never writes or restores."""
    if not path:
        return {"status": "MISSING", "reason": f"{BACKUP_ENV} not configured: backup state unknown",
                "latest_backup_id": None, "files": []}
    base = Path(path)
    try:
        latest = (base / "LATEST").read_text(encoding="ascii")[:64].strip()
    except (OSError, UnicodeDecodeError):
        return {"status": "MISSING", "reason": "no LATEST pointer to a verified backup", "latest_backup_id": None,
                "files": []}
    if not BACKUP_ID.fullmatch(latest):
        return {"status": "INVALID", "reason": "malformed LATEST pointer", "latest_backup_id": None, "files": []}
    d = base / latest
    try:
        sums = d / "SHA256SUMS"
        if sums.stat().st_size > MAX_SUMS_BYTES:
            raise ValueError("SHA256SUMS too large")
        lines = [x for x in sums.read_text(encoding="ascii").splitlines() if x.strip()]
    except (OSError, UnicodeDecodeError, ValueError) as e:
        return {"status": "INVALID", "reason": f"checksum list unreadable ({type(e).__name__})",
                "latest_backup_id": latest, "files": []}
    files, ok = [], bool(lines)
    for line in lines:
        m = SUM_LINE.fullmatch(line)
        if m is None:
            return {"status": "INVALID", "reason": "malformed checksum line", "latest_backup_id": latest, "files": []}
        want, name = m.groups()
        f = d / name
        try:
            st = f.stat()
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_FILE_BYTES:
                raise ValueError("not a bounded regular file")
            h = hashlib.sha256()
            with f.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            match = h.hexdigest() == want
        except (OSError, ValueError):
            match, st = False, None
        ok = ok and match
        files.append({"name": name, "byte_size": st.st_size if st else None, "checksum_ok": match})
    return {"status": "OK" if ok else "CHECKSUM_MISMATCH",
            "reason": "checksums verified" if ok else "a listed file is missing or its checksum differs",
            "latest_backup_id": latest, "files": files}


def request_fact(req: ObjectiveRequest) -> dict[str, Any]:
    g = req.guardian
    assert g is not None
    d = g.model_dump(mode="json")
    note, notes = sanitize(g.note) if g.note else (None, [])
    d["note"], d["note_notes"] = (note or None) and note[:500], notes
    return d


def guardian_context(brain: CentralBrain, p: Any, req: ObjectiveRequest) -> tuple[ContextItem, ...]:
    fact = request_fact(req)
    items = [_item("guardian_request", fact, "request:guardian (observations/note are data)", Trust.UNTRUSTED),
             _item("as_of", {"utc": _now()}, "system:clock")]
    if fact["workflow"] == "W27":
        from brain_nexus.agents.central_brain import credit_client
        from brain_nexus.agents.central_brain import credit_ledger as cl
        from brain_nexus.config import provisional_defaults as pd
        from brain_nexus.agents.central_brain.credit_pipeline import wallet_fact
        from brain_nexus.sandbox.watchdog_router import read_watchdog_state

        tenant, brand = p.scope.tenant_id, req.brand_id
        own = credit_client.health(brain.db, tenant, pd.LOW_RUNWAY_DAYS)
        if own is not None:
            credits = _item("credit_client", own, "db:the client's credits, their use and its subscription (RLS)")
        else:
            with brain.db.scoped(tenant, brand) as conn:
                w = wallet_fact(cl.get_wallet(conn, tenant, brand))
            credits = _item("credit_wallet", w, "db:credit_wallets (synthetic W30 test credits, RLS)", ok=w is not None)
        items += [_item("watchdog_state", read_watchdog_state(os.environ.get(WATCHDOG_ENV)),
                        "watchdog:state file (read-only, allowlisted)"),
                  _item("backup_state", read_backup_state(os.environ.get(BACKUP_ENV)),
                        "backups:LATEST+SHA256SUMS (read-only)"),
                  credits]
    return tuple(items)


# ---- step inputs ------------------------------------------------------------------------------------
def _scope(ctx: ExecutionContext) -> dict[str, Any]:
    return {"tenant_id": ctx.scope.tenant_id, "brand_id": ctx.scope.brand_id or "", "property_id": ctx.scope.property_id}


def step_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
                execution_id: str = "") -> dict[str, Any]:
    req = _val(ctx, "guardian_request", {})
    scope, as_of = _scope(ctx), _val(ctx, "as_of", {}).get("utc", "")
    by = {s.workflow_step_index: prior.get(s.step_id) or {} for s in plan.steps}
    idx = step.workflow_step_index
    if plan.workflow_id == "W27":
        if idx == 1:
            return {"scope": scope, "as_of": as_of, "events": list(req.get("provider_events") or [])}
        if idx == 2:
            return {"scope": scope, "as_of": as_of, "billing": list(req.get("billing") or []), "wallet": _val(ctx, "credit_wallet"),
                    "client_credits": _val(ctx, "credit_client"), "errors": by[1]}
        if idx == 3:
            return {"scope": scope, "as_of": as_of, "watchdog": _val(ctx, "watchdog_state", {"status": "MISSING"}),
                    "billing": by[2]}
        if idx == 4:
            return {"scope": scope, "lanes": list(req.get("lanes") or []), "errors": by[1], "billing": by[2],
                    "watchdog": by[3]}
        if idx == 5:
            return {"scope": scope, "as_of": as_of, "backup": _val(ctx, "backup_state", {"status": "MISSING"}),
                    "restore_receipt": req.get("restore_receipt"),
                    "security_incidents": list(req.get("security_incidents") or []), "failover": by[4]}
    if plan.workflow_id == "W28":
        if idx == 1:
            return {"scope": scope, "as_of": as_of, "assets": list(req.get("assets") or [])}
        if idx == 2:
            return {"scope": scope, "as_of": as_of, "endpoints": list(req.get("endpoints") or []), "assets": by[1]}
        if idx == 3:
            return {"scope": scope, "as_of": as_of, "credentials": list(req.get("credentials") or []),
                    "endpoints": by[2]}
        if idx == 4:
            return {"scope": scope, "as_of": as_of, "capacity": list(req.get("capacity") or []), "assets": by[1],
                    "endpoints": by[2], "credentials": by[3]}
    raise KeyError((plan.workflow_id, step.role_id, step.capability_id))


# ---- finalize ---------------------------------------------------------------------------------------
def _fail(message: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    return "HELD", {"failure": {"failure_class": "OUTPUT_INVALID", "message": message}}, {}


def _outs(plan: ExecutionPlan, outputs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [outputs.get(s.step_id) or {} for s in sorted(plan.steps, key=lambda s: s.workflow_step_index)]


def _done(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan, result: dict[str, Any], hold: tuple[str, str] | None,
          title: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    if hold is not None:
        return "HELD", {"result": result, "failure": {"failure_class": "POLICY_HOLD", "code": hold[0],
                                                      "message": hold[1]}}, {"status": result["status"]}
    approval_id = _insert_approval(brain, row, result["payload_sha256"], title, plan.approval.level)
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": result["payload_sha256"], "status": result["status"]}


def _payload(lines: list[str]) -> tuple[str, str]:
    p = "\n".join(lines)
    return p, hashlib.sha256(p.encode("utf-8")).hexdigest()


def finalize_w27(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    outs = _outs(plan, outputs)
    if len(outs) != 5 or not chain_ok(outs):
        return _fail("final validation failed: W27 error/billing/watchdog/failover/backup hash chain mismatch")
    err, bill, wd, fo, bk = outs
    p0 = [f["detail"] for f in wd["findings"] if f["severity"] == "P0"] + list(bk["p0"])
    by: dict[str, int] = {}
    for r in err["rows"]:
        by[r["decision"]] = by.get(r["decision"], 0) + 1
    status = "P0_OPEN" if p0 else "GREEN" if (bill["all_green"] and wd["detection"] ==
                                              "INDEPENDENT_WATCHDOG_OBSERVING" and not fo["degraded"]) else "NOT_GREEN"
    lines = [f"Provider errors: {by} (nothing retried here; uncertain charges reconciled, never duplicated).",
             f"Billing: {sum(1 for r in bill['rows'] if r['status'] == 'GREEN')}/{len(bill['rows'])} green, "
             f"{bill['alerts']} alert(s), isolated {list(bill['isolated_providers'])}; no recharge.",
             *([f"Credits of the client: {own['why']}."] if (own := bill.get("client_credits")) else []),
             f"Watchdog {wd['watchdog_status']}: {wd['detection']}; {len(wd['incidents'])} open incident(s), "
             f"{wd['escalated']} escalated, {wd['duplicates_suppressed']} duplicate(s) suppressed; never acked/reset.",
             f"Failover: {fo['degraded']} lane(s) degraded and held; nothing switched.",
             f"Backup {bk['backup_status']} ({bk['latest_backup_id'] or 'none'}); restore {bk['restore']}; "
             "no restore executed.", *[f"P0: {x}" for x in p0],
             "Approve to accept this continuity evidence; nothing is retried, restored, recharged or published."]
    payload, psha = _payload(lines)
    result = {"kind": "business_continuity", "workflow": "W27", "title": f"Guardian continuity ({status})",
              "status": status, "payload": payload, "payload_sha256": psha, "provider_errors": err,
              "billing": bill, "watchdog": wd, "failover": fo, "backup": bk, "p0": p0,
              "approval_level": plan.approval.level, "independent_approval_required": True, "findings": [],
              "claims": [], "applied": False, "published": False, "synthetic": True}
    hold = ("P0_UNVERIFIED", "P0 open: " + "; ".join(p0)) if p0 else None
    return _done(brain, row, plan, result, hold, f"Guardian continuity {status}")


def finalize_w28(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    outs = _outs(plan, outputs)
    if len(outs) != 4 or not chain_ok(outs):
        return _fail("final validation failed: W28 asset/endpoint/credential/capacity hash chain mismatch")
    a, e, c, k = outs
    lines = [f"Assets: {len(a['rows'])} ({len(a['blocked'])} expired and blocked, {len(a['flagged'])} unknown "
             f"flagged, {len(a['notices'])} renewal notice(s)).",
             f"Endpoints: {e['alerts']} alert/unknown; new publishing blocked for {list(e['publishing_blocked_destinations'])}"
             "; nothing probed.",
             f"Credentials: halted {list(c['halted_lanes'])}, held {list(c['held_lanes'])}; "
             f"{c['privilege_expansions_refused']} privilege expansion(s) refused, {c['model_downgrades']} silent "
             "model downgrade(s) refused.",
             f"Capacity: {k['overall']} ({len(k['isolated_lanes'])} overloaded lane(s) isolated).",
             "Approve to accept this lifecycle evidence; nothing is renewed, probed, granted or published."]
    payload, psha = _payload(lines)
    result = {"kind": "asset_lifecycle", "workflow": "W28", "title": f"Asset & provider lifecycle ({k['overall']})",
              "status": k["overall"], "payload": payload, "payload_sha256": psha, "assets": a, "endpoints": e,
              "credentials": c, "capacity": k, "approval_level": plan.approval.level,
              "independent_approval_required": True, "findings": [], "claims": [], "applied": False,
              "published": False, "synthetic": True}
    hold = (("NO_OBSERVATIONS", "no asset, endpoint, credential or capacity observation: nothing to evidence")
            if not (a["rows"] or e["rows"] or c["rows"] or k["rows"]) else None)
    return _done(brain, row, plan, result, hold, f"Asset lifecycle {k['overall']}")


def finalize_guardian(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                      outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    return {"W27": finalize_w27, "W28": finalize_w28}[plan.workflow_id](brain, row, plan, outputs)


def on_guardian_decision(row: dict[str, Any], actor: str, decision: str) -> dict[str, Any]:
    """Recorded only. A GO never retries, restores, recharges, switches, acknowledges, renews or publishes."""
    return {"workflow": row.get("spec_workflow_id"), "approved": decision == "GO", "approver_id": actor,
            "recorded_only": True, "applied": False, "published": False}


__all__ = ["guardian_context", "step_inputs", "finalize_guardian", "on_guardian_decision", "read_backup_state",
           "PENDING_TEXT", "BACKUP_ENV"]

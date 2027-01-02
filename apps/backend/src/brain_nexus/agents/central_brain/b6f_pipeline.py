"""W13/W15/W31-W34 (Batch 6 lane F): context facts, step inputs (by step index), finalize and the approval hook.

Context (prepare), in the requester's tenant/brand scope:

* ``b6f_request``: the structured request (caller data, manual or synthetic; note sanitized; UNTRUSTED).
* ``as_of``: the system clock.
* W31 only: ``commercial_config`` from ``config.commercial_pending`` (plans, gateway, invoice policy; all
  PENDING_OWNER). Never from a request.
* W34 only: ``registry_ids``: every role, capability and workflow id of the pinned registry (orphan check).

Inputs that need a registry the sandbox does not have stay fail-closed: a W15 destination is never "verified", there
is no consent basis and platform link rules are unknown (so W15 holds); a W31 signing key is never configured.

Finalize checks the sealed hash chain. Any hold or P0 ends the run HELD for an independent human (with the evidence
attached); otherwise one PENDING approval is written (author = the requester). W34 always holds: it never produces
acceptance evidence and T47/T50/T51 stay PENDING. Nothing is applied, billed, deployed or published.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from brain_nexus.agents.central_brain.analytics_pipeline import _insert_approval, _item, _now, _val
from brain_nexus.agents.central_brain.contracts import ContextItem, ExecutionContext, ExecutionPlan, ObjectiveRequest, Trust
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.agents.central_brain.skills_analytics import chain_ok
from brain_nexus.config import commercial_pending as cp
from brain_nexus.core import engine_change
from brain_nexus.core.service_names import plain

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

WORKFLOWS = frozenset({"W13", "W15", "W31", "W32", "W33", "W34", "W25"})  # W25: Batch 7 lane E
STEPS = {"W13": 6, "W15": 7, "W31": 3, "W32": 3, "W33": 3, "W34": 6, "W25": 7}
TITLES = {"W13": "Organic SEO diagnostics", "W15": "Audience journey and CTA", "W31": "Subscription & entitlements",
          "W32": "Multi-tenant self-service", "W33": "Multiverse monitoring", "W34": "Engineering certification prep",
          "W25": "Launch gate readiness preparation"}
PENDING_TEXT = {w: f"{TITLES[w]} evidence recorded; pending independent human approval (nothing applied or "
                   "published)" for w in WORKFLOWS}
GATE_ORDER = ("T19", "T47", "T50", "T51")
# Batch 7 lane E: task and ADR ids pinned from docs/h0/TASK_ALLOCATION.csv (T00-T51) and DECISIONS.md
# (ADR-0001..ADR-0034); test_b7e_w25 checks them against those files. W34 step 1 treats them as known ids.
H0_TASK_IDS: tuple[str, ...] = tuple(f"T{i:02d}" for i in range(52))
ADR_IDS: tuple[str, ...] = tuple(f"ADR-{i:04d}" for i in range(1, 41))  # B8 lane E: +ADR-0035..0040
MIGRATIONS_DIR = Path(__file__).resolve().parents[4] / "migrations" / "versions"  # apps/backend/migrations


def request_fact(req: ObjectiveRequest) -> dict[str, Any]:
    b = req.b6f
    assert b is not None
    d = b.model_dump(mode="json")
    note, notes = sanitize(b.note) if b.note else (None, [])
    d["note"], d["note_notes"] = (note or None) and note[:500], notes
    return d


def b6f_context(brain: CentralBrain, p: Any, req: ObjectiveRequest) -> tuple[ContextItem, ...]:
    fact = request_fact(req)
    read = (fact.get(fact["workflow"].lower()) or {}).get("from_records")
    items = [_item("b6f_request", fact, f"request:{fact['workflow']} ({'stored records, read by the server' if read else 'caller data'})", Trust.UNTRUSTED),
             _item("as_of", {"utc": _now()}, "system:clock")]
    if fact["workflow"] == "W31":
        items.append(_item("commercial_config", {"plan_catalog": cp.PLAN_CATALOG, "payment_gateway": cp.PAYMENT_GATEWAY,
                                                 "invoice_policy": cp.INVOICE_POLICY},
                           "config:commercial_pending (PENDING_OWNER)"))
    if fact["workflow"] == "W34":
        reg = brain.registry
        ids = sorted(set(reg.agents) | set(reg.capabilities) | set(reg.workflows) | set(H0_TASK_IDS)
                     | set(ADR_IDS))  # Batch 7 lane E: + pinned task/ADR ids (no false orphans)
        items.append(_item("registry_ids", {"ids": ids}, "registry:pinned snapshot + docs/h0 task/ADR ids"))
    if fact["workflow"] == "W15":  # Batch 7 lane E: consent / destination / link-rule registries (deny by default)
        items.append(_item("registry_facts", w15_registry_facts(brain, p, req, fact),
                           "registries: ACTIVE entries only (approved, current, non-synthetic)"))
    if fact["workflow"] == "W25":  # Batch 7 lane E: real repo / registry / catalog / settings facts only
        items.extend(w25_context(brain, fact, _scope_ids(brain, p, req)[0]))
    return tuple(items)


# ---- Batch 7 lane E: registry facts for W15 -----------------------------------------------------------
def _scope_ids(brain: CentralBrain, p: Any, req: ObjectiveRequest) -> tuple[str | None, str | None]:
    tenant = getattr(getattr(p, "scope", None), "tenant_id", None)
    return tenant, req.brand_id


def w15_registry_facts(brain: CentralBrain, p: Any, req: ObjectiveRequest, fact: dict[str, Any]) -> dict[str, Any]:
    """ACTIVE entries for this request's CTA urls, measurement platform and link-rule platform. Any failure or a
    missing scope -> unavailable (every lookup unknown: W15 holds)."""
    d = fact.get("w15") or {}
    urls = sorted({c["url"] for c in d.get("ctas", [])})
    platform = (d.get("target_platform") or "").strip().lower()
    tenant, brand = _scope_ids(brain, p, req)
    empty = {"available": False, "destinations": {}, "consent": None, "link_rule": None}
    if not tenant or not brand:
        return empty
    from brain_nexus.publishing.registries.store import RegistryStore

    try:
        st = RegistryStore(brain.db)
        dest = st.resolve(tenant, brand, "destination", urls)
        consent = st.resolve(tenant, brand, "consent", [platform] if platform else [])
        link = st.resolve(tenant, brand, "link_rule", [platform] if platform else [])
    except Exception:  # noqa: BLE001  fail closed: a registry that cannot be read verifies nothing
        return empty
    c = consent.get(platform)
    lr = link.get(platform)
    return {"available": True,
            "destinations": {u: {"entry_id": e["entry_id"], "regulated": bool(e["value"].get("regulated"))}
                             for u, e in dest.items()},
            "consent": None if c is None else {"entry_id": c["entry_id"], "basis": c["value"]["basis"],
                                               "purpose": c["value"]["purpose"]},
            "link_rule": None if lr is None else {"entry_id": lr["entry_id"],
                                                  "links_allowed": bool(lr["value"]["links_allowed"])}}


# ---- Batch 7 lane E: W25 facts (pinned registry, live catalog, settings, migration files) -----------------------
def migration_heads(directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Heads of the migration graph, parsed from the revision files (nothing is imported or executed)."""
    revs: set[str] = set()
    downs: set[str] = set()
    for f in sorted(directory.glob("*.py")):
        src = f.read_text(encoding="utf-8")
        r = re.search(r'^revision\s*=\s*"([^"]+)"', src, re.M)
        dn = re.search(r'^down_revision\s*=\s*"([^"]+)"', src, re.M)
        if r:
            revs.add(r.group(1))
        if dn:
            downs.add(dn.group(1))
    return sorted(revs - downs)


def _coverage(brain: CentralBrain, lanes: list[str]) -> list[dict[str, Any]]:
    reg = brain.registry
    out = []
    for w in sorted(set(lanes)):
        if w not in reg.workflows:
            out.append({"workflow_id": w, "known": False, "mappings": []})
            continue
        ms = []
        for r, c, wf in sorted(reg.mappings):
            if wf != w:
                continue
            impl = reg.implementation(r, c, w)
            ms.append({"role_id": r, "capability_id": c, "priority": reg.capabilities[c].priority,
                       "implemented": impl is not None, "tested": bool(impl and impl.tests),
                       "executable": reg.executable_pair(r, c)})
        out.append({"workflow_id": w, "known": True, "mappings": ms})
    return out


def _db_facts(brain: CentralBrain, tenant: str) -> dict[str, Any]:
    facts: dict[str, Any] = {"available": False, "tables": [], "role_superuser": None, "role_bypassrls": None,
                             "revision_current": None}
    from sqlalchemy import text

    try:
        with brain.db.scoped(tenant) as conn:
            rows = conn.execute(text(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c"
                " JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = current_schema()"
                " AND c.relkind = 'r' AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid"
                " AND a.attname = 'tenant_id' AND NOT a.attisdropped) ORDER BY c.relname")).all()
            role = conn.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
                                ).first()
        facts.update({"available": True, "tables": [{"table": r[0], "rls": bool(r[1]), "forced": bool(r[2])}
                                                    for r in rows],
                      "role_superuser": None if role is None else bool(role[0]),
                      "role_bypassrls": None if role is None else bool(role[1])})
    except Exception:  # noqa: BLE001  fail closed: unavailable facts hold the security step
        return facts
    try:
        # Batch 8 lane E: the read-only SECURITY DEFINER function of migration 0018 (revision string only; the app
        # role has no grant on alembic_version). Before 0018 the call fails and the revision stays unknown.
        with brain.db.scoped(tenant) as conn:
            v = conn.execute(text("SELECT bn_schema_revision()")).first()
        facts["revision_current"] = v[0] if v and v[0] else None
    except Exception:  # noqa: BLE001  not readable by the app role: unknown
        facts["revision_current"] = None
    return facts


def restore_drill(now: datetime | None = None) -> dict[str, Any] | None:
    """The newest restore check as its own record says (Mission 45, O47). A failed one fails, and one that is too old counts as
    not run. None: this installation has no record, so what a person states is all there is."""
    from brain_nexus.core.guardian import backups

    at = now or datetime.now(timezone.utc)
    b = backups.read(at)
    if b["restore_at"] is None:
        return None
    state = backups.judge(b, at)["restore_check"]["state"]
    day = b["restore_at"].strftime("%Y%m%dT%H%M%SZ")
    return {"drill_id": f"restore-check-{day}", "kind": "backup_restore", "environment": "sandbox", "real_side_effect": False,
            "result": {"ok": "PASS", "critical": "FAIL"}.get(state, "NOT_RUN"), "evidence_kind": "manual",
            "ref": f"record of the restore check {day}"}


def w25_context(brain: CentralBrain, fact: dict[str, Any], tenant: str | None) -> list[ContextItem]:
    d = fact.get("w25") or {}
    s = brain.settings
    heads = migration_heads()
    items = [
        _item("w25_restore", {"drill": restore_drill()}, "backups:record of the newest restore check (read-only)"),
        _item("w25_coverage", {"lanes": _coverage(brain, list(d.get("launch_lanes", [])))},
              "registry:pinned snapshot (mappings, handlers, tests, sandbox policy)"),
        _item("w25_platforms", {"known": sorted(s.platforms.known),
                                "planning_scope": sorted(s.platforms.in_planning_scope),
                                "live_publishing_enabled": bool(s.platforms.live_publishing_enabled)},
              "config:settings.platforms"),
        _item("w25_migrations", {"heads": heads, "head": heads[0] if len(heads) == 1 else None},
              "repo:migrations/versions (parsed, not executed)"),
    ]
    items.append(_item("w25_db", _db_facts(brain, tenant) if tenant else {"available": False},
                       "db:pg_catalog (forced RLS, application role flags, alembic revision)"))
    return items


# ---- step inputs ------------------------------------------------------------------------------------
def _scope(ctx: ExecutionContext) -> dict[str, Any]:
    return {"tenant_id": ctx.scope.tenant_id, "brand_id": ctx.scope.brand_id or "", "property_id": ctx.scope.property_id}


def _rows(out: dict[str, Any], key: str, value: str) -> list[dict[str, Any]]:
    return [r for r in out.get("rows") or [] if r.get(key) == value]


# the fields a step needs by its contract; with stored records they stay empty and are not looked at
RECORDED_BLANK: dict[str, dict[int, dict[str, Any]]] = {
    "W31": {1: {"plan_catalog": None, "subscription": None, "requests": []}, 2: {"gateway": None, "webhooks": []}, 3: {"invoice_policy": None, "invoices": []}},
    "W32": {1: {"niche_config": {}, "lanes": []}, 2: {"probes": []}, 3: {}}}


def step_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
                execution_id: str = "") -> dict[str, Any]:
    wf = plan.workflow_id
    req = _val(ctx, "b6f_request", {})
    d = req.get(wf.lower()) or {}
    scope, as_of = _scope(ctx), _val(ctx, "as_of", {}).get("utc", "")
    by = {s.workflow_step_index: prior.get(s.step_id) or {} for s in plan.steps}
    idx = step.workflow_step_index
    prev = (by.get(idx - 1) or {}).get("sha256") if idx > 1 else None
    if wf in ("W31", "W32") and d.get("from_records"):  # Mission 45: what the server read, nothing typed
        return {"scope": scope, "recorded": d.get("recorded", []), **RECORDED_BLANK[wf][idx], **({"prior_sha256": prev} if idx > 1 else {}),
                **({} if wf == "W32" and idx < 3 else {"as_of": as_of})}
    if wf == "W13":
        if idx == 1:
            return {"scope": scope, "queries": d.get("queries", [])}
        if idx == 2:
            return {"scope": scope, "pages": d.get("pages_audit", []), "prior_sha256": prev}
        if idx == 3:
            return {"scope": scope, "pages": d.get("pages_links", []), "prior_sha256": prev,
                    "non_indexable": [r["url"] for r in by[2].get("rows") or [] if not r.get("indexable")],
                    "new_page_requests": d.get("new_page_requests", [])}
        if idx == 4:
            return {"scope": scope, "candidates": d.get("reference_candidates", []), "prior_sha256": prev}
        if idx == 5:
            return {"scope": scope, "actions": d.get("actions", []), "prior_sha256": prev}
        if idx == 6:
            return {"scope": scope, "rows": d.get("search_console_rows", []), "design": d.get("design", "none"),
                    "prior_sha256": prev}
    if wf == "W15":
        if idx == 1:
            return {"scope": scope, "stages": d.get("stages", [])}
        if idx == 2:
            return {"scope": scope, "asset_intent": d.get("asset_intent"), "prior_sha256": prev,
                    "stage_ids": [r["stage_id"] for r in by[1].get("rows") or []],
                    "eligible_destinations": d.get("eligible_destinations", []), "ctas": d.get("cta_intents", [])}
        if idx == 3:
            return {"scope": scope, "matched_cta_ids": [r["cta_id"] for r in _rows(by[2], "decision", "INTENT_MATCHED")],
                    "allowed_hosts": d.get("allowed_hosts", []), "ctas": d.get("ctas", []), "prior_sha256": prev}
        rf = _val(ctx, "registry_facts", {}) or {}  # Batch 7 lane E: ACTIVE registry entries only
        dest = rf.get("destinations") or {}
        if idx == 4:
            regulated = {x["cta_id"] for x in d.get("destinations", []) if x.get("regulated_destination")}
            url_of = {c["cta_id"]: c["url"] for c in d.get("ctas", [])}
            # verified only by an ACTIVE destination registry entry for the exact url (else fail closed)
            return {"scope": scope, "prior_sha256": prev, "items": [
                {"cta_id": r["cta_id"], "qa": r["qa"],
                 "regulated_destination": r["cta_id"] in regulated
                 or bool((dest.get(url_of.get(r["cta_id"], "")) or {}).get("regulated")),
                 "destination_verified": url_of.get(r["cta_id"]) in dest} for r in by[3].get("rows") or []]}
        if idx == 5:  # consent basis only from an ACTIVE consent registry entry (else None: held)
            c = rf.get("consent")
            return {"scope": scope, "consent_basis": (c["basis"] if c else None), "tags": d.get("tags", []),
                    "prior_sha256": prev,
                    "proposed_cta_ids": [r["cta_id"] for r in _rows(by[4], "decision", "APPROVAL_PROPOSED")]}
        if idx == 6:
            ok = _rows(by[4], "decision", "APPROVAL_PROPOSED")
            cta = ok[0]["cta_id"] if ok else None
            url = next((c["url"] for c in d.get("ctas", []) if c["cta_id"] == cta), None)
            lr = rf.get("link_rule")  # an ACTIVE link-rule entry for the platform, else unknown (held)
            return {"scope": scope, "cta_id": cta, "url": url, "platform": d.get("target_platform", ""),
                    "platform_links_allowed": (lr["links_allowed"] if lr else None), "prior_sha256": prev}
        if idx == 7:
            return {"scope": scope, "stage_order": d.get("funnel_stage_order", []),
                    "events": d.get("funnel_events", []), "prior_sha256": prev}
    if wf == "W31":
        cfg = _val(ctx, "commercial_config", {})
        if idx == 1:
            return {"scope": scope, "as_of": as_of, "plan_catalog": cfg.get("plan_catalog"),
                    "subscription": d.get("subscription"), "requests": d.get("requests", [])}
        if idx == 2:
            return {"scope": scope, "as_of": as_of, "gateway": cfg.get("payment_gateway"), "signing_key": None,
                    "webhooks": d.get("webhooks", []), "prior_sha256": prev}
        if idx == 3:
            return {"scope": scope, "as_of": as_of, "invoice_policy": cfg.get("invoice_policy"),
                    "invoices": d.get("invoices", []), "changes": d.get("invoice_changes", []),
                    "lifecycle": d.get("lifecycle", []), "prior_sha256": prev}
    if wf == "W32":
        if idx == 1:
            return {"scope": scope, "niche_config": d.get("niche_config", {}), "lanes": d.get("lanes", [])}
        if idx == 2:
            return {"scope": scope, "probes": d.get("probes", []), "revocations": d.get("revocations", []),
                    "usage": d.get("usage", []), "prior_sha256": prev}
        if idx == 3:
            return {"scope": scope, "as_of": as_of, "exports": d.get("exports", []),
                    "deletions": d.get("deletions", []), "provider_rights": d.get("provider_rights", []),
                    "prior_sha256": prev}
    if wf == "W33":
        if idx == 1:  # the actor's scope is the authenticated scope; only the target comes from the request
            acts = [{"action_id": a["action_id"], "actor_authenticated": True, "actor_scope": scope,
                     "target_scope": {**scope, "brand_id": a["target_brand_id"]}} for a in d.get("actions", [])]
            return {"scope": scope, "metrics": d.get("metrics", []), "actions": acts}
        if idx == 2:
            return {"scope": scope, "viewer": d.get("viewer", "team"), "records": d.get("records", []),
                    "decision_actions": d.get("decision_actions", []), "prior_sha256": prev}
        if idx == 3:
            return {"scope": scope, "candidates": d.get("candidates", []), "compared": d.get("compared", []),
                    "prior_sha256": prev}
    if wf == "W34":
        if idx == 1:
            return {"scope": scope, "known_ids": _val(ctx, "registry_ids", {}).get("ids", []),
                    "decisions": d.get("decisions", [])}
        if 2 <= idx <= 5:
            gate = GATE_ORDER[idx - 2]
            g = next((x for x in d.get("gates", []) if x["gate"] == gate), {})
            return {"scope": scope, "gate": gate, "checklist": g.get("checklist", []),
                    "evidence": g.get("evidence", []), "prior_sha256": prev}
        if idx == 6:
            return {"scope": scope, "commercial_gates": d.get("commercial_gates", []),
                    "authorized_client_scopes": d.get("authorized_client_scopes", []),
                    "requested_client_scopes": d.get("requested_client_scopes", []), "prior_sha256": prev}
    if wf == "W25":  # Batch 7 lane E
        return w25_step_inputs(idx, ctx, d, scope, as_of, by, prev)
    raise KeyError((wf, step.role_id, step.capability_id))


def w25_step_inputs(idx: int, ctx: ExecutionContext, d: dict[str, Any], scope: dict[str, Any], as_of: str,
                    by: dict[int, dict[str, Any]], prev: str | None) -> dict[str, Any]:
    plat = _val(ctx, "w25_platforms", {}) or {}
    if idx == 1:
        return {"scope": scope, "lanes": (_val(ctx, "w25_coverage", {}) or {}).get("lanes", [])}
    if idx == 2:
        db = _val(ctx, "w25_db", {}) or {}
        return {"scope": scope, "db_facts_available": bool(db.get("available")), "tables": db.get("tables", []),
                "role_superuser": db.get("role_superuser"), "role_bypassrls": db.get("role_bypassrls"),
                "tests": d.get("security_tests", []), "prior_sha256": prev}
    if idx == 3:
        drills, measured = list(d.get("drills", [])), (_val(ctx, "w25_restore", {}) or {}).get("drill")
        if measured:  # the record counts, not what somebody typed about the same drill
            drills = [x for x in drills if x["kind"] != measured["kind"]] + [measured]
        return {"scope": scope, "drills": drills,
                "revision_head": (_val(ctx, "w25_migrations", {}) or {}).get("head"),
                "revision_current": (_val(ctx, "w25_db", {}) or {}).get("revision_current"), "prior_sha256": prev}
    if idx == 4:
        return {"scope": scope, "as_of": as_of, "metrics": d.get("metrics", []), "prior_sha256": prev}
    if idx == 5:
        return {"scope": scope, "rights": d.get("rights", []), "data_uses": d.get("data_uses", []),
                "requested_platforms": d.get("requested_platforms", []), "known_platforms": plat.get("known", []),
                "planning_scope": plat.get("planning_scope", []),
                "live_publishing_enabled": bool(plat.get("live_publishing_enabled")), "prior_sha256": prev}
    if idx == 6:
        steps = [{"step": i, "capability_id": by[i].get("capability_id", ""), "status": by[i].get("status", "HELD"),
                  "holds": len(by[i].get("holds") or []), "findings": len(by[i].get("findings") or [])}
                 for i in range(1, 6) if by.get(i)]
        return {"scope": scope, "steps": steps, "activation_phases": d.get("activation_phases", []),
                "rollback_ref": d.get("rollback_ref"), "prior_sha256": prev}
    if idx == 7:
        return {"scope": scope, "canary": d.get("canary"), "planning_scope": plat.get("planning_scope", []),
                "prior_sha256": prev}
    raise KeyError(("W25", idx))


# ---- finalize ---------------------------------------------------------------------------------------
def finalize_b6f(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    wf = plan.workflow_id
    outs = [outputs.get(s.step_id) or {} for s in sorted(plan.steps, key=lambda s: s.workflow_step_index)]
    if len(outs) != STEPS[wf] or not chain_ok(outs):
        return "HELD", {"failure": {"failure_class": "OUTPUT_INVALID",
                                    "message": f"final validation failed: {wf} evidence hash chain mismatch"}}, {}
    statuses = [o["status"] for o in outs]
    holds = [f"step {o['step']} {o['capability_id']}: {h}" for o in outs for h in o["holds"]]
    p0 = "P0_OPEN" in statuses
    overall = ("P0_OPEN" if p0 else "PENDING_OWNER" if "PENDING_OWNER" in statuses else "HELD" if holds
               else "NOT_GREEN" if "NOT_GREEN" in statuses else "SANDBOX_CALCULATED")
    lines = [f"Step {o['step']} {o['capability_id']}: {o['status']} ({len(o['rows'])} row(s), "
             f"{len(o['findings'])} finding(s), {len(o['holds'])} hold(s))"
             + (f"; first hold: {o['holds'][0][:160]}" if o["holds"] else "")  # Batch 7 lane E: actionable
             + (f"; first finding: {o['findings'][0][:160]}" if o["findings"] and not o["holds"] else "")
             for o in outs]
    # Mission 45: figures the server read itself may propose a cheaper engine; the text a person approves says so
    change = None if holds or p0 else engine_change.proposed((((row.get("objective") or {}).get("b6f") or {}).get("w33") or {}), outs) \
        if wf == "W33" else None
    lines += [plain(r["text"]) for o in outs for r in o["rows"] if "comparison_id" in r]  # W33: who decides reads what was compared
    if change:
        lines.append(change["text"])
    lines.append(f"Approve to accept this evidence; nothing {'else ' if change else ''}is applied, billed, deployed, released or published."
                 if not (holds or "P0_OPEN" in statuses) else
                 "Held for an independent named human: resolve the holds above; nothing is applied, billed, "
                 "deployed, released or published.")
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    result = {"kind": "b6f_evidence", "workflow": wf, "title": f"{TITLES[wf]} ({overall})", "status": overall,
              "payload": payload, "payload_sha256": psha, "steps": outs, "holds": holds,
              "approval_level": plan.approval.level, "independent_approval_required": True,
              "acceptance_evidence": False,
              "gates_pending": list(GATE_ORDER) + ["T48"] if wf == "W34" else list(GATE_ORDER) if wf == "W25" else [],
              "findings": [], "claims": [], "applied": False, "published": False, "synthetic": True,
              **({"engine_change": change} if change else {})}
    if p0 or holds:
        code = "P0_OPEN" if p0 else "PENDING_OWNER" if overall == "PENDING_OWNER" else "HUMAN_GATE_HELD"
        msg = ("P0 open: " + "; ".join(f for o in outs if o["status"] == "P0_OPEN" for f in o["findings"])) if p0 \
            else "held for an independent human: " + "; ".join(holds[:6])
        return "HELD", {"result": result, "failure": {"failure_class": "POLICY_HOLD", "code": code,
                                                      "message": msg[:1000]}}, {"status": overall}
    approval_id = _insert_approval(brain, row, psha, change["title"] if change else f"{TITLES[wf]} {overall}", plan.approval.level)
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "status": overall}


def on_b6f_decision(row: dict[str, Any], actor: str, decision: str) -> dict[str, Any]:
    """Recorded only. A GO never applies, bills, mints, deletes, deploys, releases or publishes anything."""
    return {"workflow": row.get("spec_workflow_id"), "approved": decision == "GO", "approver_id": actor,
            "recorded_only": True, "applied": False, "published": False}


__all__ = ["b6f_context", "step_inputs", "finalize_b6f", "on_b6f_decision", "PENDING_TEXT", "WORKFLOWS"]


# Batch 8 lane E: W13/W15 format variants (skills_b8e_seo, skills_b8e_journey). The W15 native-analytics reviews
# (C062/C103) read a ``native_analytics`` snapshot resolved here, in the requester's scope, from the brain's
# ``native_analytics`` source (default ``DisabledNativeAnalytics``: coverage NONE, nothing fetched; a refusal is
# recorded as coverage NONE). C075 receives the run's as_of. Other runs: context and step inputs unchanged.
from brain_nexus.agents.central_brain.skills_b8e_journey import NATIVE_PLATFORM as _B8E_NATIVE  # noqa: E402
from brain_nexus.agents.central_brain.skills_b8e_seo import NEEDS_AS_OF as _B8E_AS_OF  # noqa: E402
from brain_nexus.analytics.native_b8e import DisabledNativeAnalytics as _B8EDisabled  # noqa: E402

_B8E_VARIANT_CAP = {"youtube_diagnostics": "C062", "whatsapp_channel_review": "C103"}
_b8e_context_before = b6f_context
_b8e_step_inputs_before = step_inputs


def _b8e_native(brain: CentralBrain, tenant: str | None, brand: str | None, platform: str) -> dict[str, Any]:
    src = getattr(brain, "native_analytics", None) or _B8EDisabled()
    if not tenant or not brand:
        return {"tenant_id": tenant or "-", "brand_id": brand or "-", "platform": platform, "coverage": "NONE",
                "reason": "no tenant/brand scope: nothing read", "metrics": [], "synthetic": False}
    try:
        return src.snapshot(tenant, brand, platform).model_dump(mode="json")  # type: ignore[arg-type]
    except Exception as e:  # noqa: BLE001  refused or failed: unavailable, never fabricated
        return {"tenant_id": tenant, "brand_id": brand, "platform": platform, "coverage": "NONE",
                "reason": f"native analytics refused: {str(e)[:200] or type(e).__name__}", "metrics": [],
                "synthetic": False}


def b6f_context(brain: CentralBrain, p: Any, req: ObjectiveRequest) -> tuple[ContextItem, ...]:  # noqa: F811
    items = _b8e_context_before(brain, p, req)
    b = req.b6f
    cap = _B8E_VARIANT_CAP.get(getattr(b.w15, "variant", None) or "") if b is not None and b.w15 else None
    if cap is None:
        return items
    tenant, brand = _scope_ids(brain, p, req)
    return items + (_item("native_analytics", _b8e_native(brain, tenant, brand, _B8E_NATIVE[cap]),
                          f"analytics:{_B8E_NATIVE[cap]} native source (default disabled)"),)


def step_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext,  # noqa: F811
                prior: dict[str, dict[str, Any]], execution_id: str = "") -> dict[str, Any]:
    out = _b8e_step_inputs_before(plan, step, ctx, prior, execution_id)
    key = (plan.workflow_id, step.workflow_step_index, step.capability_id)
    if key in _B8E_AS_OF:
        out["as_of"] = _val(ctx, "as_of", {}).get("utc", "")
    if plan.workflow_id == "W15" and step.capability_id in _B8E_NATIVE:
        out["native"] = _val(ctx, "native_analytics", None) or _b8e_native(None, None, None,  # type: ignore[arg-type]
                                                                           _B8E_NATIVE[step.capability_id])
    return out


# Batch 9 lane 2: W15 format ``whatsapp_invite`` (A33 C101, skills_b9b_journey). Deterministic facts resolved here in
# the requester's tenant/brand scope, never from the request: post approvals (``approvals``: GO, named human approver
# who is not the requester, PRIVATE_ACTUAL, non-synthetic, unexpired, exact post hash), ACTIVE destination entries for
# the invite urls and ACTIVE link-rule entries for the origin platforms. Any failure or missing scope -> nothing
# verified (the invite holds). Other runs: unchanged.
_b9b_context_before = b6f_context
_b9b_step_inputs_before = step_inputs


def _b9b_approval(conn: Any, approval_id: str, post_sha: str, requester: str, tenant: str, brand: str
                  ) -> dict[str, Any]:
    from sqlalchemy import text as _text

    from brain_nexus.core.separation import is_self_decision

    a = conn.execute(_text(
        "SELECT asset_sha256, author_id, approver_id, approver_role, approver_human, decision, source, synthetic,"
        " COALESCE(expires_at > now(), false) AS live FROM approvals WHERE approval_id = CAST(:a AS uuid)"
        " AND tenant_id = :t AND brand_id = :b"), {"a": approval_id, "t": tenant, "b": brand}).mappings().first()
    if a is None:
        return {"verified": False, "reason": "APPROVAL_NOT_FOUND in this tenant/brand scope"}
    if a["synthetic"] or a["source"] != "PRIVATE_ACTUAL":
        return {"verified": False, "reason": "SYNTHETIC_APPROVAL"}
    if not a["approver_human"] or not a["approver_id"]:
        return {"verified": False, "reason": "APPROVER_NOT_NAMED_HUMAN"}
    if any(is_self_decision(x, a["approver_id"]) for x in (a["author_id"], requester)):
        return {"verified": False, "reason": "SELF_APPROVAL"}
    if a["decision"] != "GO":
        return {"verified": False, "reason": "APPROVAL_NOT_GO"}
    if a["asset_sha256"] != post_sha:
        return {"verified": False, "reason": "POST_HASH_MISMATCH"}
    if not a["live"]:
        return {"verified": False, "reason": "APPROVAL_EXPIRED"}
    return {"verified": True, "reason": "GO by a named human for the exact post hash"}


def b9b_invite_facts(brain: CentralBrain, p: Any, req: ObjectiveRequest, invites: list[dict[str, Any]]
                     ) -> dict[str, Any]:
    empty: dict[str, Any] = {"registry_available": False, "post_approvals": {}, "active_destinations": {},
                             "link_rules": {}}
    tenant, brand = _scope_ids(brain, p, req)
    requester = str(getattr(p, "actor_id", "") or "")
    if not tenant or not brand or not invites:
        return empty
    from brain_nexus.publishing.registries.store import RegistryStore

    approvals: dict[str, Any] = {}
    try:
        with brain.db.scoped(tenant, brand) as conn:
            for i in invites:
                approvals[i["post_approval_id"]] = _b9b_approval(conn, i["post_approval_id"], i["post_sha256"],
                                                                 requester, tenant, brand)
    except Exception:  # noqa: BLE001  fail closed: nothing verified
        approvals = {i["post_approval_id"]: {"verified": False, "reason": "approval lookup failed"} for i in invites}
    try:
        st = RegistryStore(brain.db)
        dest = st.resolve(tenant, brand, "destination", sorted({i["destination_url"] for i in invites}))
        plats = sorted({i["origin_platform"].strip().lower() for i in invites})
        link = st.resolve(tenant, brand, "link_rule", plats)
    except Exception:  # noqa: BLE001
        return {**empty, "post_approvals": approvals}
    return {"registry_available": True, "post_approvals": approvals,
            "active_destinations": {u: e["entry_id"] for u, e in dest.items()},
            "link_rules": {k: {"entry_id": e["entry_id"], "links_allowed": bool(e["value"]["links_allowed"])}
                           for k, e in link.items()}}


def b6f_context(brain: CentralBrain, p: Any, req: ObjectiveRequest) -> tuple[ContextItem, ...]:  # noqa: F811
    items = _b9b_context_before(brain, p, req)
    b = req.b6f
    if b is None or b.w15 is None or getattr(b.w15, "variant", None) != "whatsapp_invite":
        return items
    invites = [i.model_dump(mode="json") for i in b.w15.invites]
    return items + (_item("invite_facts", b9b_invite_facts(brain, p, req, invites),
                          "approvals + registries: verified GO / ACTIVE entries only (requester scope)"),)


def step_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext,  # noqa: F811
                prior: dict[str, dict[str, Any]], execution_id: str = "") -> dict[str, Any]:
    out = _b9b_step_inputs_before(plan, step, ctx, prior, execution_id)
    if (plan.workflow_id, step.workflow_step_index, step.capability_id) != ("W15", 1, "C101"):
        return out
    d = (_val(ctx, "b6f_request", {}) or {}).get("w15") or {}
    f = _val(ctx, "invite_facts", None) or {"registry_available": False, "post_approvals": {},
                                             "active_destinations": {}, "link_rules": {}}
    return {**out, "invites": d.get("invites", []), **f}


# Pre-existing defect on base 4c9027e: DECISIONS.md gained ADR-0041..0044 (PROPOSED) but the pinned id list did not,
# so W34 would report them as orphans (test_b7e_w25::test_pinned_task_and_adr_ids_match_the_sources failed on base).
ADR_IDS = tuple(f"ADR-{i:04d}" for i in (*range(1, 56), 59, 60, 61, 62, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91))  # home session: + ADR-0059..0062, 0065..0068; Mission 38: + ADR-0069..0071; Mission 44: + ADR-0072..0076, Mission 45: + ADR-0077, ADR-0078, Mission 47: + ADR-0079, 0080, 0081, 0082, 0083, 0084, 0085, 0086, 0087, Mission 48: + ADR-0088..0091 (PROPOSED; 0056..0058, 0063, 0064 unused)
# end Batch 9 lane 2

# Mission 40 recovery S6B: W15 format variants ``cta_copy_placement`` (A35 C044, step 3), ``conversion_ingestion``
# (A36 C125, step 5) and ``attribution_privacy`` (A36 C126, step 5) (skills_m40r_journey). Each receives exactly its
# default capability's inputs (C121 / C122) plus facts this run already holds: the request's CTA intents, target
# platform and funnel order/counts, the step-1 accepted stages, brand-policy disabled platforms and the ACTIVE registry
# entries resolved above (consent purpose, destination verification, link rule). Other runs: unchanged.
_S6B_W15_STEPS = frozenset({("W15", 3, "C044"), ("W15", 5, "C125"), ("W15", 5, "C126")})
_s6b_step_inputs_before = step_inputs


def step_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext,  # noqa: F811
                prior: dict[str, dict[str, Any]], execution_id: str = "") -> dict[str, Any]:
    out = _s6b_step_inputs_before(plan, step, ctx, prior, execution_id)
    key = (plan.workflow_id, step.workflow_step_index, step.capability_id)
    if key not in _S6B_W15_STEPS:
        return out
    from brain_nexus.agents.central_brain.compliance import disabled_platforms

    d = (_val(ctx, "b6f_request", {}) or {}).get("w15") or {}
    by = {s.workflow_step_index: prior.get(s.step_id) or {} for s in plan.steps}
    rf = _val(ctx, "registry_facts", {}) or {}  # ACTIVE registry entries only (fail closed: unknown)
    stages = [r["stage_id"] for r in by[1].get("rows") or [] if r.get("stage_id")]
    if key[1] == 3:
        lr = rf.get("link_rule")
        rules = (_val(ctx, "brand_policy", {}) or {}).get("rules") or []
        return {**out, "asset_intent": d.get("asset_intent"), "cta_intents": d.get("cta_intents", []),
                "accepted_stage_ids": stages, "target_platform": d.get("target_platform", ""),
                "disabled_platforms": sorted(disabled_platforms(rules)),
                "links_allowed": lr["links_allowed"] if lr else None}
    c = rf.get("consent")
    out = {**out, "consent_purpose": c["purpose"] if c else None, "funnel_events": d.get("funnel_events", [])}
    if key[2] == "C125":
        dest = rf.get("destinations") or {}
        url_of = {x["cta_id"]: x["url"] for x in d.get("ctas", [])}
        regulated = {x["cta_id"] for x in d.get("destinations", []) if x.get("regulated_destination")}
        order = d.get("funnel_stage_order", [])
        return {**out, "outcome_stage": order[-1] if order else None, "destinations": [
            {"cta_id": cid, "url": url_of.get(cid), "verified": url_of.get(cid) in dest,
             "regulated": cid in regulated or bool((dest.get(url_of.get(cid) or "") or {}).get("regulated"))}
            for cid in out["proposed_cta_ids"]]}
    return {**out, "stage_order": d.get("funnel_stage_order", []), "accepted_stage_ids": stages,
            "cta_stages": [{"cta_id": x["cta_id"], "stage_id": x["stage_id"]} for x in d.get("cta_intents", [])]}
# end Mission 40 recovery S6B

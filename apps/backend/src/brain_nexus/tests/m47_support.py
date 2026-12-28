"""Two clients with an automation each, approved content rules, and the switch for routine operation (Mission 47). Not a test module.
Every provider is the simulated one of this process; the people are invented."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from brain_nexus.tests import m43_automation_support as M
from brain_nexus.tests.m43_automation_support import AU, ok

RULES, REVIEW = "/sandbox/v1/platform/content-rules", "/sandbox/v1/ai-review"


def rule(c: Any, w: Any, *, category: str = "general", language: str = "en", for_tenant: str | None = None, for_brand: str | None = None, forbidden=("get rich",),
         allowed=(), action: str = "HOLD", days: int | None = None, approve: bool = True) -> dict[str, Any]:
    """Written by one Super Admin, approved by another."""
    body = {"for_tenant": for_tenant, "for_brand": for_brand, "category": category, "language": language, "title": f"Rules for {category} content ({language})",
            "allowed": list(allowed), "forbidden": list(forbidden), "notice_required": category == "financial", "action": action}
    made = ok(c.post(RULES, headers=w.h("padmin1"), json=body), 201)["items"][0]
    return decide(c, w, made, days=days) if approve else made


def decide(c: Any, w: Any, r: dict[str, Any], *, who: str = "padmin2", decision: str = "approved", days: int | None = None, code: int = 201, **kw: Any) -> dict[str, Any]:
    got = c.post(f"{RULES}/{r['policy_id']}/decisions", headers=w.h(who), json={
        "decision": decision, "policy_sha256": r["policy_sha256"], "person_name": "Petra Policy", "person_role": "Head of content", "reason": "read and compared",
        "days": days, **kw})
    out = ok(got, code)
    return next(i for i in out["items"] if i["policy_id"] == r["policy_id"]) if code == 201 else out


def switch(c: Any, w: Any, cid: str, mode: str, *, days: int | None = None, who: str | None = None, code: int = 201, **kw: Any) -> dict[str, Any]:
    return ok(c.post(f"{REVIEW}/brands/{cid}-one", headers=w.h(who or f"{cid}:admin1"), json={
        "mode": mode, "person_name": "Nora Named", "accept": True, "days": days, **kw}), code)


def scheduled(c: Any, w: Any, store: Any, cid: str, topic: str, name: str, template: str = "whatsapp_educational", **settings: Any) -> dict[str, Any]:
    """One automation on a schedule, fired once, with the shipped executor; returns its run."""
    from brain_nexus.workflows.automation.execution import runner_executor

    svc, h = c.app.state.sandbox, w.h(f"{cid}-one:editor")
    aid = M.automation(c, w, cid, template, name=name, topic_rotation=[topic], **settings)
    s = ok(c.post(f"{AU}/{aid}/schedules", headers=h, json={"kind": "daily", "spec": {"times": ["09:00"]}, "timezone": "UTC"}), 201)
    slot = datetime.fromisoformat(s["next_run_at"].replace("Z", "+00:00")).astimezone(timezone.utc)
    out = store.fire(cid, s["schedule_id"], slot, now=slot + timedelta(minutes=1), executor_factory=lambda p: runner_executor(svc, c.app, p))
    return ok(c.get(f"{AU}/runs/{out['run_id']}", headers=h))["run"]


def piece(c: Any, w: Any, cid: str, run: dict[str, Any], who: str = "editor") -> dict[str, Any]:
    return ok(c.get(f"{REVIEW}/pieces/{run['detail']['result']['run_id']}", headers=w.h(f"{cid}-one:{who}")))


def stages(c: Any, w: Any, cid: str, run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    v = ok(c.get(f"/sandbox/v1/production/runs/{run['detail']['result']['run_id']}", headers=w.h(f"{cid}-one:editor")))
    return {s["key"]: s for s in v["stages"]}

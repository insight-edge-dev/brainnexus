"""Mission 43 automation test support: a synthetic client with one brand, knowledge and approved automations, all made
through the API. Not a test module."""

from __future__ import annotations

import secrets
from typing import Any

from brain_nexus.tests import m41ld_support as S

P, C, AU = "/sandbox/v1/platform", "/sandbox/v1/clients", "/sandbox/v1/automations"


def ok(r, code: int = 200) -> dict[str, Any]:
    assert r.status_code == code, r.text
    return r.json()


def err(r, status: int, code: str) -> dict[str, Any]:
    assert (r.status_code, r.json().get("error_code")) == (status, code), r.text
    return r.json()


def world(prefix: str, n: int) -> S.World:
    w = S.world(prefix, n)
    for cid in w.clients:
        for key, roles in (("writer", ["viewer"]), ("reviewer", ["brand_editor"]), ("approver", ["sandbox_approver"])):
            t = secrets.token_urlsafe(32)
            w.tok[f"{cid}-one:{key}"] = t
            w.table[t] = {"actor_id": f"{cid}-one-{key}", "roles": roles, "tenant_id": cid, "brand_id": f"{cid}-one",
                          "human": True}
    return w


def set_up(c, w: S.World, cid: str, nodes: dict, root: str, niche: str, facts) -> dict[str, Any]:
    """Category, niche, grant, approved client notes and independently reviewed brand memory for ``<cid>-one``."""
    b, admin = f"{cid}-one", w.h(f"{cid}:admin1")
    ok(c.post(f"{P}/clients/{cid}/taxonomy", headers=w.h("padmin1"), json={"node_id": nodes[root]["node_id"]}), 201)
    node = nodes[niche]["node_id"]
    ok(c.put(f"{C}/{cid}/brands/{b}/niches", headers=admin, json={"node_ids": [node], "primary_node_id": node}))
    ok(c.post(f"{C}/{cid}/brands/{b}/knowledge-grants", headers=admin,
              json={"node_id": node, "reason": "own notes"}), 201)
    for i, (title, content) in enumerate(facts):
        iid = ok(c.post(f"{C}/{cid}/client-intelligence", headers=admin, json={"ai_use": "allowed",
            "title": title, "content": content, "node_id": node, "source_label": "synthetic notes", "synthetic": True}),
            201)["item_id"]
        ok(c.post(f"{C}/{cid}/client-intelligence/{iid}/review", headers=w.h(f"{cid}:admin2"),
                  json={"decision": "approve", "note": "checked"}))
        ok(c.post("/sandbox/v1/knowledge/items", headers=w.h(f"{b}:editor"), json={
            "brand_id": b, "kind": "knowledge", "title": title, "content": content,
            "source_ref": f"synthetic:m43:{cid}:{i}", "topic": title}), 201)
        doc = ok(c.post("/sandbox/v1/knowledge/documents", headers=w.h(f"{b}:writer"), json={
            "brand_id": b, "title": title, "content": content, "source_ref": f"synthetic:m43:{cid}:doc{i}",
            "domain": "brand", "topic": title}), 201)
        for chunk in doc["chunk_ids"]:
            ok(c.post(f"/sandbox/v1/knowledge/chunks/{chunk}/review", headers=w.h(f"{b}:reviewer"),
                      json={"brand_id": b, "decision": "APPROVED", "note": "independent review"}))
    return {"node": node}


def automation(c, w: S.World, cid: str, template: str, *, name: str, event: str | None = None, activate: bool = True,
               **settings) -> str:
    """Create, validate, approve (independently) and activate one automation; returns its id."""
    from brain_nexus.workflows.automation import definition as D

    b = f"{cid}-one"
    d = D.template_definition(template, trigger="event_trigger" if event else "schedule_trigger", **settings)
    if event:
        d["nodes"][0]["config"] = {"event": event}
    a = ok(c.post(AU, headers=w.h(f"{b}:editor"), json={"brand_id": b, "name": name, "template_id": template, "definition": d}),
           201)
    aid = a["automation_id"]
    v = ok(c.post(f"{AU}/{aid}/versions/1/validate", headers=w.h(f"{b}:editor")))
    assert v["valid"], v["issues"]
    ap = ok(c.post(f"{AU}/{aid}/versions/1/approve", headers=w.h(f"{b}:approver"), json={"note": "independent review"}))
    if activate:
        ok(c.post(f"{AU}/{aid}/status", headers=w.h(f"{b}:editor"),
                  json={"status": "active", "expected_version": ap["version"]}))
    return aid


def request(c, w: S.World, key: str, brand: str, aid: str, topic: str, idem: str, **kw) -> str:
    """An accepted content request, as the owner of the request record calls it. Returns the queued run id."""
    from brain_nexus.workflows.automation.store import AutomationStore

    svc = c.app.state.sandbox
    p = svc.principal(w.h(key)["Authorization"], client_ok=True)
    return AutomationStore(svc.db, svc.settings).queue_requested_run(p, None, brand, aid, topic, idempotency_key=idem, **kw)


def runs(c, w: S.World, cid: str, aid: str) -> list[dict[str, Any]]:
    return ok(c.get(f"{AU}/runs", headers=w.h(f"{cid}-one:editor"), params={"automation_id": aid, "limit": 100}))["items"]


def set_client(c, w: S.World, cid: str, status: str) -> None:
    v = ok(c.get(f"{C}/{cid}", headers=w.h(f"{cid}:admin1")))["version"]
    ok(c.post(f"{P}/clients/{cid}/status", headers=w.h("padmin1"),
              json={"status": status, "reason": "M43 test", "expected_version": v}))

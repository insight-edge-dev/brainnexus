"""What a production run ordered, retrieved and stored (Mission 44, beyond RC4; sandbox, pre-T00). Read-only.

``load`` reads the records around a run: its files in the media library (type, purpose, origin and release), the provider
requests it ordered with the recorded reason for each engine and the metered cost, and the knowledge it retrieved.
``enrich`` puts them on the steps of the graph. A figure nobody recorded stays ``None`` ("not reported"), never zero.
Provider requests, reasons, costs and retrieved sources are operator information: they are not read for a client.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from brain_nexus.media import asset_roles, media_status, run_requests
from brain_nexus.workflows import execution_graph as eg

ROLE_STAGE = {"artwork": "image_generation", "narration": "voiceover", "presenter": "video_composition",
              "b_roll": "video_composition", "motion": "video_composition"}
ROLE_NAME = {"artwork": "Picture", "narration": "Narration", "presenter": "Presenter clip", "b_roll": "Scene clip",
             "motion": "Motion graphic"}
MAX_NODES = 40


def _shas(g: eg.Graph) -> list[str]:
    return sorted({a["sha256"] for n in g.nodes for a in n.detail.get("assets") or []})


def _recorded(g: eg.Graph) -> dict[str, bool]:
    return {a["sha256"]: bool(a.get("synthetic", True)) for n in g.nodes for a in n.detail.get("assets") or []}


def load(db: Any, tenant: str, brand: str, row: dict[str, Any] | None, children: list[Any], g: eg.Graph, *,
         client: bool) -> dict[str, Any]:
    shas = _shas(g)
    out: dict[str, Any] = {"files": {}, "requests": [], "research": []}
    with db.scoped(tenant, brand) as conn:
        if not client and row is not None:
            out["requests"] = run_requests.of_run(conn, tenant, brand, str(row["execution_id"]), row.get("result"))
            shas = sorted({*shas, *(r["asset_sha256"] for r in out["requests"] if r["asset_sha256"])})
            out["research"] = [dict(r) for r in conn.execute(text(
                "SELECT DISTINCT ON (item_ref) item_id, title, source_label, level, usage, freshness, synthetic"
                " FROM knowledge_references WHERE tenant_id = :t AND brand_id = :b AND execution_id = ANY(:e)"
                " ORDER BY item_ref, (usage = 'cited') DESC LIMIT 50"),
                {"t": tenant, "b": brand, "e": [row["execution_id"], *children]}).mappings()]
        if shas:
            kinds = media_status.of(conn, tenant, brand, shas, recorded=_recorded(g))
            out["statuses"] = kinds
            out["files"] = {r["sha256"]: dict(r) for r in conn.execute(text(
                "SELECT sha256, mime_type, asset_role, synthetic, label FROM media_assets WHERE tenant_id = :t"
                " AND brand_id = :b AND sha256 = ANY(:s)"), {"t": tenant, "b": brand, "s": shas}).mappings()}
    return out


def files(g: eg.Graph) -> list[dict[str, Any]]:
    """The files of the run, finished ones first, then those of the content item, then the working files."""
    seen: dict[str, dict[str, Any]] = {}
    for n in g.nodes:
        for a in n.detail.get("assets") or []:
            have = seen.get(a["sha256"])
            if have is None or (a.get("in_content", True) and not have["in_content"]):
                seen[a["sha256"]] = {"in_content": True, **a, "node": n.id}
    return sorted(seen.values(), key=lambda a: (not asset_roles.is_final(a["role"]), not a["in_content"]))[:80]


def enrich(g: eg.Graph, extra: dict[str, Any], *, client: bool) -> None:
    files, by = extra["files"], g.by_id()
    if not client:
        for i, r in enumerate(extra["requests"][:MAX_NODES]):
            _add_request(g, by, i, r)
        if extra["research"] and "research" in by:
            by["research"].detail["sources"] = [
                {"key": eg._text(r["title"] or r["item_id"], 200), "status": r["usage"], "source": r["source_label"],
                 "trust": " · ".join(x for x in (r["level"], r["freshness"], "synthetic" if r["synthetic"] else None) if x),
                 "references": []} for r in extra["research"]]
    for n in g.nodes:
        for a in n.detail.get("assets") or []:
            f = files.get(a["sha256"])
            if f:
                a.update(mime_type=a.get("mime_type") or f["mime_type"], role=a.get("role") or f["asset_role"],
                         synthetic=bool(f["synthetic"]))
            a["media_status"] = extra.get("statuses", {}).get(a["sha256"])


def _add_request(g: eg.Graph, by: dict[str, eg.Node], i: int, r: dict[str, Any]) -> None:
    stage = ROLE_STAGE.get(r["role"], "video_composition")
    asset = {"sha256": r["asset_sha256"], "mime_type": None, "role": None, "synthetic": not r["real"],
             "in_content": False} if r["asset_sha256"] else None
    use = {"provider": r["provider"], "model": r["model"], "real": r["real"]}
    n = eg.Node(f"q-{i}", f"{ROLE_NAME.get(r['role'], r['role'])} · {r['need_id'].split(':', 1)[-1]}", "provider", r["state"],
                sub=r["provider"], group="Provider requests", started_at=r["started_at"], finished_at=r["finished_at"],
                reason=r["note"] if r["state"] not in ("completed", "running") else None, assets=1 if asset else 0)
    n.detail = {"purpose": "One order to a provider, through the gateway that checks approval and budget.",
                "requests": [r], "assets": [asset] if asset else [],
                "provider": {"mode": "real" if r["real"] else "none", "uses": [use]}}
    g.nodes.append(n)
    g.edges.append((n.id, stage))
    g.mark(n.started_at, n.id, "running")
    g.mark(n.finished_at, n.id, n.state, n.reason)
    if stage in by:
        d = by[stage].detail
        d.setdefault("requests", []).append(r)
        p = d.setdefault("provider", {"mode": "none", "uses": []})
        if use not in p.setdefault("uses", []):
            p["uses"].append(use)
        if r["real"]:
            p["mode"] = "real"
            by[stage].sub = ", ".join(dict.fromkeys(u["provider"] for u in p["uses"] if u["provider"] != "mock"))


__all__ = ["enrich", "files", "load"]

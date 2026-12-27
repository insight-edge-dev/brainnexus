"""Where a content item comes from (Mission 43; operator OP-04, beyond RC4; sandbox): its category, research references,
the agents and providers that made it, and the rights of its files. Read from the stored records only: a part that no
record carries is ``None`` ("not reported"), never an empty claim.

A client viewer sees the category, whether the output is real or simulated, and the rights. The research references,
agents, providers and models are the working records of the client's team, so a viewer gets ``internal = None``.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.contracts import format_utc

# provenance kinds of a production stage that mean "a provider answered" (production_b9c StageOut.provenance)
_KINDS = {"real": "real", "real_provider": "real", "mock": "simulated", "mock_provider": "simulated"}


def _s(v: Any, n: int) -> str | None:
    return v[:n] if isinstance(v, str) and v else None


def _providers(stages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for s in stages:
        pv = s.get("provenance")
        if not isinstance(pv, dict) or not pv.get("kind"):
            continue
        out.append({"stage_index": s.get("index") if isinstance(s.get("index"), int) else 0,
                    "stage": _s(s.get("name"), 120) or _s(s.get("key"), 80) or "stage",
                    "kind": _KINDS.get(str(pv["kind"]), "computed"), "provider_id": _s(pv.get("provider_id"), 80),
                    "model_id": _s(pv.get("model_id"), 120), "origin": _s(pv.get("origin"), 80)})
    return out


def opening(title: str | None, ref: str) -> str | None:
    """A stored passage has no title of its own and is named by how it begins. Older records stop there in the middle of a word."""
    if not title or not ref.startswith("mem:") or len(title) != 120 or " " not in title or title[-1] in ".!?।…":
        return title
    return title.rsplit(" ", 1)[0].rstrip(" ,;:") + " …"


def _agents(stages: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    for s in stages:
        steps = (s.get("evidence") or {}).get("plan_steps") if isinstance(s.get("evidence"), dict) else None
        if isinstance(steps, list):
            from brain_nexus.agents.central_brain.service import default_registry

            reg = default_registry()
            who, what = {k: a.name for k, a in reg.agents.items()}, {k: c.name for k, c in reg.capabilities.items()}
            return [{"role_id": _s(x.get("role_id"), 80), "role": who.get(x.get("role_id")), "capability_id": _s(x.get("capability_id"), 80),
                     "capability": what.get(x.get("capability_id")), "status": _s(x.get("status"), 40)} for x in steps if isinstance(x, dict)][:30]
    return None


def about(db: Any, p: Principal, tid: str, brand: str | None, *, raw_stages: list[dict[str, Any]],
          execution_ids: list[str], assets: list[dict[str, Any]]) -> dict[str, Any]:
    shas = [a["sha256"] for a in assets]
    category: list[dict[str, Any]] = []
    research: list[dict[str, Any]] = []
    rights: dict[str, int] = {}
    if brand:
        with db.scoped(tid, brand) as conn:
            category = [{"path": r[0], "primary": bool(r[1])} for r in conn.execute(text(
                "SELECT (SELECT string_agg(n.name, ' / ' ORDER BY u.pos DESC)"
                "          FROM unnest(taxonomy_lineage(s.node_id)) WITH ORDINALITY u(id, pos)"
                "          JOIN taxonomy_nodes n ON n.node_id = u.id), s.is_primary"
                " FROM brand_niche_selections s WHERE s.tenant_id = :t AND s.brand_id = :b AND s.status = 'active'"
                " ORDER BY s.is_primary DESC, s.selected_at LIMIT 10"), {"t": tid, "b": brand}) if r[0]]
            if shas:
                rights = {r[0]: int(r[1]) for r in conn.execute(text(
                    "SELECT rights_status, count(*) FROM media_assets WHERE tenant_id = :t AND brand_id = :b"
                    " AND sha256 = ANY(:s) GROUP BY rights_status"), {"t": tid, "b": brand, "s": shas})}
            if not is_client(p) and execution_ids:
                research = [{"title": opening(_s(r["title"], 300), r["item_ref"]) or r["item_id"], "source": r["source_label"],
                             "source_kind": r["source_kind"], "level": r["level"], "usage": r["usage"],
                             "freshness": r["freshness"], "category": r["node_path"], "synthetic": bool(r["synthetic"]),
                             "item_id": r["item_id"], "supports_claims": bool(r["claim_support"]),
                             "permission": r["permission_basis"], "used_at": format_utc(r["used_at"]),
                             "used_by": sorted({x for x in r["used_by"] if x})[:20]}
                            for r in conn.execute(text(
                                "SELECT DISTINCT ON (item_ref) item_ref, item_id, title, source_label, source_kind, level,"
                                " usage, freshness, node_path, synthetic, permission_basis,"
                                " bool_or(claim_support) OVER w AS claim_support, max(created_at) OVER w AS used_at,"
                                " array_agg(role_id) OVER w AS used_by FROM knowledge_references WHERE tenant_id = :t"
                                " AND brand_id = :b AND execution_id = ANY(:e) WINDOW w AS (PARTITION BY item_ref)"
                                " ORDER BY item_ref, (usage = 'cited') DESC LIMIT 50"),
                                {"t": tid, "b": brand, "e": [uuid.UUID(x) for x in execution_ids]}).mappings()]
    providers = _providers(raw_stages)
    answered = [x for x in providers if x["kind"] in ("real", "simulated")]
    generation = None
    if assets or answered:
        # real only when nothing that made it, and none of its files, is a simulation
        kinds = {x["kind"] for x in answered} | {"simulated" if a["synthetic"] else "real" for a in assets}
        generation = "mixed" if len(kinds) > 1 else kinds.pop()
    return {"category": category or None, "generation": generation,
            "rights": {"by_status": [{"status": k, "files": n} for k, n in sorted(rights.items())],
                       "not_in_library": len(shas) - sum(rights.values())} if shas else None,
            "internal": None if is_client(p) else {"research": research or None, "agents": _agents(raw_stages),
                                                   "providers": providers or None}}


__all__ = ["about"]

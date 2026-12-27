"""Mission 41 Lane D (operator-approved beyond RC4; OP-05, OP-17): dynamic category taxonomy, per-client
authorization and per-brand niche selection (sandbox, pre-T00). Migration ``0043_category_intelligence``.

* The Industry -> Category -> Subcategory -> Niche tree is platform DATA (``taxonomy_nodes``), never code: any
  industry can be added. Only a human ``platform_admin`` in the operator tenant creates, renames, moves, retires or
  restores a node (``require_platform_admin`` + the platform claim the write policies demand). Every change advances the
  node's version and the database itself writes the history row (``taxonomy_node_versions``); nodes are never deleted.
* ``seed_sandbox`` loads a small, diverse, synthetic seed (``core/data/taxonomy_seed_sandbox.json``: finance/forex and
  fitness, food, education, travel, software), labelled with its seed id. It is test structure, not a market taxonomy.
* A platform admin authorizes subtrees per client (``client_taxonomy_authorizations``, tenant predicate + platform
  claim on writes). Authorizing a node authorizes its whole subtree.
* A client admin (human ``tenant_admin``, tenant-wide) selects a brand's niches only inside the authorized set; the
  API refuses anything else and the RLS policy of ``brand_niche_selections`` refuses it again in the database.

Missing data is reported as missing (``None`` / absent), never as zero. Nothing here calls a provider or the network.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import audit
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import (ClientError, ClientStore, claim, is_platform_admin, operator_tenant,
                                      require_client_admin, require_platform_admin, row)
from brain_nexus.core.contracts import EventStatus, Scope
from brain_nexus.infra.db import Database

LABEL = "Mission 41 Lane D (operator-approved beyond RC4)"
LEVELS = ("industry", "category", "subcategory", "niche")
PARENT_LEVEL = {"category": "industry", "subcategory": "category", "niche": "subcategory"}
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
SEED_FILE = Path(__file__).resolve().parent / "data" / "taxonomy_seed_sandbox.json"
MAX_SELECTIONS = 12
MAX_KEYWORDS = 40
NODE_COLS = ("node_id, parent_id, level, slug, name, description, keywords, status, version, sandbox_seed, "
             "created_by, created_at, updated_by, updated_at, retired_by, retired_at")


# ---- shared helpers (also used by memory.category_knowledge and memory.learning_center) ----------------------------
def audit_event(conn: Connection, settings: Settings, *, tenant: str, actor: str, event_type: str, ref: str,
                detail: dict[str, Any], brand: str | None = None, niche: str | None = None, ok: bool = True) -> None:
    """One K01 audit event in ``tenant``'s chain (the caller's transaction must hold that tenant's claim)."""
    env = audit.audit_envelope(
        tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=event_type, task_id=ref,
        correlation_id=ref, idempotency_key=f"{ref}:{event_type}:{uuid.uuid4()}", payload_ref=f"m41ld:{ref}",
        status=EventStatus.accepted if ok else EventStatus.rejected)
    if niche:
        env = env.model_copy(update={"niche_id": niche})
    audit.append(conn, settings.audit_hmac_key, settings.audit_key_id, env, detail)


def audit_both(conn: Connection, settings: Settings, p: Principal, tenant: str, event_type: str, ref: str,
               detail: dict[str, Any], *, brand: str | None = None, niche: str | None = None) -> None:
    """Client chain always; the operator chain too when a platform admin acted (same transaction)."""
    claim(conn, tenant, brand)
    audit_event(conn, settings, tenant=tenant, actor=p.actor_id, event_type=event_type, ref=ref, detail=detail,
                brand=brand, niche=niche)
    if is_platform_admin(p) and tenant != operator_tenant():
        claim(conn, operator_tenant())
        audit_event(conn, settings, tenant=operator_tenant(), actor=p.actor_id, event_type=event_type, ref=ref,
                    detail={**detail, "client": tenant}, niche=niche)
        claim(conn, tenant, brand)


def db_message(e: DBAPIError) -> str:
    diag = getattr(getattr(e, "orig", None), "diag", None)
    msg = getattr(diag, "message_primary", None) or str(getattr(e, "orig", e)).splitlines()[0]
    return str(msg)[:300]


def uuid_or_422(v: Any, what: str) -> str:
    try:
        return str(uuid.UUID(str(v)))
    except (ValueError, TypeError, AttributeError):
        raise ClientError(422, "VALIDATION_FAILED", f"{what} must be a UUID") from None


def brand_principal(p: Principal, tenant_id: str, brand_id: str) -> Principal:
    """``p`` narrowed to one brand of its own tenant (a tenant-wide member may address any brand of its client; a
    brand-scoped member only its own brand). Raises 403 otherwise. Brand existence is checked by the caller's query."""
    if p.scope.tenant_id != tenant_id:
        raise ClientError(403, "SCOPE_DENIED", "client is outside the authenticated scope")
    if p.scope.brand_id is not None and p.scope.brand_id != brand_id:
        raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
    if p.scope.brand_id == brand_id:
        return p
    return replace(p, scope=Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=None))


def tenant_reader(p: Principal, tenant_id: str) -> None:
    if is_platform_admin(p):
        return
    if p.scope.tenant_id != tenant_id:
        raise ClientError(403, "SCOPE_DENIED", "client is outside the authenticated scope")


def clean_keywords(values: Any) -> list[str]:
    if values is None:
        return []
    if not isinstance(values, (list, tuple)):
        raise ClientError(422, "VALIDATION_FAILED", "keywords must be a list of strings")
    out: list[str] = []
    for v in values:
        k = re.sub(r"\s+", " ", str(v)).strip().lower()
        if not 1 <= len(k) <= 60:
            raise ClientError(422, "VALIDATION_FAILED", "each keyword must be 1-60 characters")
        if k not in out:
            out.append(k)
    if len(out) > MAX_KEYWORDS:
        raise ClientError(422, "VALIDATION_FAILED", f"at most {MAX_KEYWORDS} keywords per node")
    return out


# ---- the node index (the catalogue is small; one read per request) --------------------------------------------------
def node_index(conn: Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute(text(f"SELECT {NODE_COLS} FROM taxonomy_nodes LIMIT 20000")).mappings().all()
    return {str(r["node_id"]): row(r) for r in rows}


def lineage(index: dict[str, dict[str, Any]], node_id: str) -> list[str]:
    """``node_id`` and its ancestors, nearest first (bounded: the tree has four levels)."""
    out, cur = [], node_id
    while cur and cur in index and len(out) < 8:
        out.append(cur)
        cur = index[cur]["parent_id"]
    return out


def children_map(index: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    kids: dict[str, list[str]] = {}
    for nid, n in index.items():
        if n["parent_id"]:
            kids.setdefault(n["parent_id"], []).append(nid)
    return kids


def subtree(index: dict[str, dict[str, Any]], node_id: str, kids: dict[str, list[str]] | None = None) -> set[str]:
    kids = kids if kids is not None else children_map(index)
    out, todo = set(), [node_id]
    while todo:
        cur = todo.pop()
        if cur in out or cur not in index:
            continue
        out.add(cur)
        todo.extend(kids.get(cur, ()))
    return out


def path_label(index: dict[str, dict[str, Any]], node_id: str) -> str:
    return " > ".join(index[n]["name"] for n in reversed(lineage(index, node_id)))


def decorate(index: dict[str, dict[str, Any]], node_id: str) -> dict[str, Any]:
    n = dict(index[node_id])
    line = list(reversed(lineage(index, node_id)))
    n["path"] = [{"node_id": x, "name": index[x]["name"], "level": index[x]["level"]} for x in line]
    n["path_label"] = " > ".join(index[x]["name"] for x in line)
    n["effective_status"] = ("retired" if any(index[x]["status"] == "retired" for x in line) else "active")
    return n


def authorized_roots(conn: Connection, tenant_id: str) -> list[dict[str, Any]]:
    """The tenant's active authorizations (tenant-predicated RLS: the transaction must hold ``tenant_id``'s claim)."""
    return [row(r) for r in conn.execute(text(
        "SELECT authorization_id, node_id, granted_by, granted_at, reason FROM client_taxonomy_authorizations"
        " WHERE tenant_id=:t AND status='active' ORDER BY granted_at"), {"t": tenant_id}).mappings()]


def authorized_set(index: dict[str, dict[str, Any]], roots: list[dict[str, Any]]) -> dict[str, str]:
    """node id -> authorization id, for every ACTIVE node inside an active authorization (retired subtrees excluded)."""
    kids = children_map(index)
    out: dict[str, str] = {}
    for a in roots:
        for nid in subtree(index, str(a["node_id"]), kids):
            if decorate(index, nid)["effective_status"] == "active":
                out.setdefault(nid, str(a["authorization_id"]))
    return out


def brand_selected_nodes(conn: Connection, index: dict[str, dict[str, Any]], tenant_id: str,
                         brand_id: str, allowed: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """The brand's active selections that are still usable: node active and still inside an active authorization.
    The transaction must hold the (tenant, brand) claim. ``allowed``: ``authorized_set``, when this transaction has just read it."""
    if allowed is None:
        allowed = authorized_set(index, authorized_roots(conn, tenant_id))
    rows = conn.execute(text(
        "SELECT selection_id, node_id, is_primary, selected_by, selected_at FROM brand_niche_selections"
        " WHERE tenant_id=:t AND brand_id=:b AND status='active' ORDER BY is_primary DESC, selected_at"),
        {"t": tenant_id, "b": brand_id}).mappings().all()
    return [row(r) for r in rows if str(r["node_id"]) in allowed]


# ---- store -------------------------------------------------------------------------------------------------------
@dataclass
class TaxonomyStore:
    db: Database
    settings: Settings

    @contextmanager
    def _platform(self) -> Iterator[Connection]:
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            yield conn

    def _audit_platform(self, conn: Connection, p: Principal, event_type: str, ref: str, detail: dict[str, Any],
                        niche: str | None = None) -> None:
        audit_event(conn, self.settings, tenant=operator_tenant(), actor=p.actor_id, event_type=event_type, ref=ref,
                    detail=detail, niche=niche)

    def _audit_platform_read(self, p: Principal, event_type: str, detail: dict[str, Any]) -> None:
        with self.db.scoped(operator_tenant()) as conn:
            self._audit_platform(conn, p, event_type, operator_tenant(), detail)

    # ---- platform admin: nodes ----------------------------------------------------------------------------------
    def list_nodes(self, p: Principal, *, include_retired: bool = True) -> dict[str, Any]:
        require_platform_admin(p)
        with self._platform() as conn:
            index = node_index(conn)
        nodes = [decorate(index, n) for n in index]
        if not include_retired:
            nodes = [n for n in nodes if n["effective_status"] == "active"]
        nodes.sort(key=lambda n: n["path_label"].lower())
        counts = {lv: sum(1 for n in nodes if n["level"] == lv) for lv in LEVELS}
        return {"nodes": nodes, "counts": counts, "label": LABEL,
                "sandbox_seed_nodes": sum(1 for n in nodes if n["sandbox_seed"])}

    def get_node(self, p: Principal, node_id: str) -> dict[str, Any]:
        require_platform_admin(p)
        nid = uuid_or_422(node_id, "node_id")
        with self._platform() as conn:
            index = node_index(conn)
            if nid not in index:
                raise ClientError(404, "NOT_FOUND", "taxonomy node not found")
            versions = [row(r) for r in conn.execute(text(
                "SELECT version, action, parent_id, level, slug, name, description, keywords, status, actor_id,"
                " reason, created_at FROM taxonomy_node_versions WHERE node_id=:n ORDER BY version DESC LIMIT 200"),
                {"n": nid}).mappings()]
        out = decorate(index, nid)
        out["children"] = sorted((decorate(index, c) for c in children_map(index).get(nid, [])),
                                 key=lambda n: n["name"].lower())
        out["versions"] = versions
        return out

    def _create(self, conn: Connection, p: Principal, index: dict[str, dict[str, Any]], *, level: str,
                parent_id: str | None, slug: str, name: str, description: str | None, keywords: list[str],
                seed: str | None = None, reason: str | None = None) -> str:
        if level not in LEVELS:
            raise ClientError(422, "VALIDATION_FAILED", "level must be one of " + ", ".join(LEVELS))
        if (level == "industry") != (parent_id is None):
            raise ClientError(422, "VALIDATION_FAILED", "an industry has no parent; every other level needs one")
        if not SLUG.match(slug or ""):
            raise ClientError(422, "VALIDATION_FAILED", "slug must be lowercase letters, digits and hyphens")
        name = re.sub(r"\s+", " ", name or "").strip()
        if not 1 <= len(name) <= 120:
            raise ClientError(422, "VALIDATION_FAILED", "name must be 1-120 characters")
        if parent_id is not None:
            parent = index.get(parent_id)
            if parent is None:
                raise ClientError(404, "NOT_FOUND", "parent node not found")
            if parent["level"] != PARENT_LEVEL[level]:
                raise ClientError(422, "LEVEL_MISMATCH", f"a {level} must sit under a {PARENT_LEVEL[level]}")
            if decorate(index, parent_id)["effective_status"] != "active":
                raise ClientError(409, "PARENT_RETIRED", "the parent node is retired")
        try:
            with conn.begin_nested():
                nid = str(conn.execute(text(
                    "INSERT INTO taxonomy_nodes (tenant_id, parent_id, level, slug, name, description, keywords,"
                    " sandbox_seed, created_by, updated_by, change_reason) VALUES (:t, :par, :lv, :s, :n, :d,"
                    " CAST(:k AS text[]), :seed, :a, :a, :r) RETURNING node_id"),
                    {"t": operator_tenant(), "par": parent_id, "lv": level, "s": slug, "n": name, "d": description,
                     "k": keywords, "seed": seed, "a": p.actor_id, "r": reason}).scalar_one())
        except IntegrityError as e:
            if "sibling_slug" in str(e.orig):
                raise ClientError(409, "NODE_EXISTS", "a sibling node already uses this slug") from None
            raise ClientError(409, "CONSTRAINT_VIOLATION", db_message(e)) from None
        index[nid] = {"node_id": nid, "parent_id": parent_id, "level": level, "slug": slug, "name": name,
                      "description": description, "keywords": keywords, "status": "active", "version": 1,
                      "sandbox_seed": seed, "created_by": p.actor_id, "created_at": None, "updated_by": p.actor_id,
                      "updated_at": None, "retired_by": None, "retired_at": None}
        return nid

    def create_node(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        ClientStore(self.db, self.settings).ensure_operator()
        parent = uuid_or_422(body["parent_id"], "parent_id") if body.get("parent_id") else None
        with self._platform() as conn:
            index = node_index(conn)
            nid = self._create(conn, p, index, level=body["level"], parent_id=parent, slug=body["slug"],
                               name=body["name"], description=body.get("description"),
                               keywords=clean_keywords(body.get("keywords")), reason=body.get("reason"))
            self._audit_platform(conn, p, "platform.taxonomy.node_created", nid,
                                 {"node_id": nid, "level": body["level"], "parent_id": parent, "slug": body["slug"]},
                                 niche=nid if body["level"] == "niche" else None)
            index = node_index(conn)
        return decorate(index, nid)

    def _locked(self, conn: Connection, nid: str, expected_version: int) -> dict[str, Any]:
        cur = conn.execute(text(f"SELECT {NODE_COLS} FROM taxonomy_nodes WHERE node_id=:n FOR UPDATE"),
                           {"n": nid}).mappings().first()
        if cur is None:
            raise ClientError(404, "NOT_FOUND", "taxonomy node not found")
        if cur["version"] != expected_version:
            raise ClientError(409, "VERSION_CONFLICT", "the node changed since it was read",
                              {"version": cur["version"]})
        return row(cur)

    def _apply(self, conn: Connection, nid: str, sets: dict[str, Any], p: Principal, reason: str | None) -> None:
        cols = ", ".join(f"{k}=:{k}" if k != "keywords" else "keywords=CAST(:keywords AS text[])" for k in sets)
        try:
            with conn.begin_nested():
                conn.execute(text(f"UPDATE taxonomy_nodes SET {cols}{', ' if cols else ''}version=version+1,"
                                  " updated_by=:actor, updated_at=now(), change_reason=:reason WHERE node_id=:n"),
                             {**sets, "actor": p.actor_id, "reason": reason, "n": nid})
        except IntegrityError as e:
            if "sibling_slug" in str(e.orig):
                raise ClientError(409, "NODE_EXISTS", "a sibling node already uses this slug") from None
            raise ClientError(409, "CONSTRAINT_VIOLATION", db_message(e)) from None

    def update_node(self, p: Principal, node_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Rename (name / slug) and edit description / keywords. Optimistic: ``expected_version`` must match."""
        require_platform_admin(p)
        nid = uuid_or_422(node_id, "node_id")
        sets: dict[str, Any] = {}
        if body.get("name") is not None:
            name = re.sub(r"\s+", " ", body["name"]).strip()
            if not 1 <= len(name) <= 120:
                raise ClientError(422, "VALIDATION_FAILED", "name must be 1-120 characters")
            sets["name"] = name
        if body.get("slug") is not None:
            if not SLUG.match(body["slug"]):
                raise ClientError(422, "VALIDATION_FAILED", "slug must be lowercase letters, digits and hyphens")
            sets["slug"] = body["slug"]
        if "description" in body and body["description"] is not None:
            sets["description"] = body["description"].strip() or None
        if body.get("keywords") is not None:
            sets["keywords"] = clean_keywords(body["keywords"])
        if not sets:
            raise ClientError(422, "VALIDATION_FAILED", "nothing to change")
        with self._platform() as conn:
            cur = self._locked(conn, nid, int(body["expected_version"]))
            self._apply(conn, nid, sets, p, body.get("reason"))
            self._audit_platform(conn, p, "platform.taxonomy.node_updated", nid,
                                 {"node_id": nid, "changed": sorted(sets), "version": cur["version"] + 1},
                                 niche=nid if cur["level"] == "niche" else None)
            index = node_index(conn)
        return decorate(index, nid)

    def move_node(self, p: Principal, node_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        nid = uuid_or_422(node_id, "node_id")
        new_parent = uuid_or_422(body["parent_id"], "parent_id")
        with self._platform() as conn:
            cur = self._locked(conn, nid, int(body["expected_version"]))
            if cur["level"] == "industry":
                raise ClientError(422, "LEVEL_MISMATCH", "an industry has no parent and cannot be moved")
            index = node_index(conn)
            parent = index.get(new_parent)
            if parent is None:
                raise ClientError(404, "NOT_FOUND", "parent node not found")
            if parent["level"] != PARENT_LEVEL[cur["level"]]:
                raise ClientError(422, "LEVEL_MISMATCH",
                                  f"a {cur['level']} must sit under a {PARENT_LEVEL[cur['level']]}")
            if new_parent == cur["parent_id"]:
                raise ClientError(409, "NO_CHANGE", "the node already sits under this parent")
            if decorate(index, new_parent)["effective_status"] != "active":
                raise ClientError(409, "PARENT_RETIRED", "the new parent node is retired")
            self._apply(conn, nid, {"parent_id": new_parent}, p, body.get("reason"))
            self._audit_platform(conn, p, "platform.taxonomy.node_moved", nid,
                                 {"node_id": nid, "from_parent": cur["parent_id"], "to_parent": new_parent},
                                 niche=nid if cur["level"] == "niche" else None)
            index = node_index(conn)
        return decorate(index, nid)

    def set_status(self, p: Principal, node_id: str, body: dict[str, Any], *, retire: bool) -> dict[str, Any]:
        """Retire (never delete) or restore a node. Retiring needs a reason and no active children; brands that
        selected it keep the row, but it is no longer usable (views flag it, the composer ignores it)."""
        require_platform_admin(p)
        nid = uuid_or_422(node_id, "node_id")
        reason = (body.get("reason") or "").strip()
        if len(reason) < 3:
            raise ClientError(422, "VALIDATION_FAILED", "a reason (3-500 characters) is required")
        with self._platform() as conn:
            cur = self._locked(conn, nid, int(body["expected_version"]))
            if (cur["status"] == "retired") == retire:
                raise ClientError(409, "NO_CHANGE", f"the node is already {cur['status']}")
            index = node_index(conn)
            if retire:
                active_kids = [c for c in children_map(index).get(nid, []) if index[c]["status"] == "active"]
                if active_kids:
                    raise ClientError(409, "NODE_HAS_ACTIVE_CHILDREN", "retire the active children first",
                                      {"active_children": len(active_kids)})
                self._apply(conn, nid, {"status": "retired", "retired_by": p.actor_id,
                                        "retired_at": datetime.now(timezone.utc)}, p, reason)
            else:
                parent = cur["parent_id"]
                if parent and decorate(index, parent)["effective_status"] != "active":
                    raise ClientError(409, "PARENT_RETIRED", "restore the parent node first")
                self._apply(conn, nid, {"status": "active", "retired_by": None, "retired_at": None}, p, reason)
            self._audit_platform(conn, p, "platform.taxonomy.node_retired" if retire else
                                 "platform.taxonomy.node_restored", nid, {"node_id": nid, "reason": reason},
                                 niche=nid if cur["level"] == "niche" else None)
            index = node_index(conn)
        return decorate(index, nid)

    def seed_sandbox(self, p: Principal) -> dict[str, Any]:
        """Idempotent: a node that already exists under the same parent with the same slug is kept as it is."""
        require_platform_admin(p)
        seed = json.loads(SEED_FILE.read_text(encoding="utf-8"))
        ClientStore(self.db, self.settings).ensure_operator()
        created, existing = 0, 0
        with self._platform() as conn:
            index = node_index(conn)
            by_key = {(n["parent_id"], n["slug"]): nid for nid, n in index.items()}

            def walk(nodes: list[dict[str, Any]], parent: str | None, depth: int) -> None:
                nonlocal created, existing
                for n in nodes:
                    key = (parent, n["slug"])
                    if key in by_key:
                        nid = by_key[key]
                        existing += 1
                    else:
                        nid = self._create(conn, p, index, level=LEVELS[depth], parent_id=parent, slug=n["slug"],
                                           name=n["name"], description=n.get("description"),
                                           keywords=clean_keywords(n.get("keywords")), seed=seed["seed_id"],
                                           reason="sandbox seed")
                        by_key[key] = nid
                        created += 1
                    if n.get("children"):
                        if depth >= len(LEVELS) - 1:
                            raise ClientError(422, "VALIDATION_FAILED", "the seed is deeper than four levels")
                        walk(n["children"], nid, depth + 1)

            walk(seed["nodes"], None, 0)
            self._audit_platform(conn, p, "platform.taxonomy.seeded", seed["seed_id"],
                                 {"seed_id": seed["seed_id"], "created": created, "existing": existing,
                                  "synthetic": True})
        return {"seed_id": seed["seed_id"], "created": created, "existing": existing, "synthetic": True,
                "label": seed["label"]}

    # ---- platform admin: client authorizations -------------------------------------------------------------------
    def _client_exists(self, conn: Connection, tenant_id: str) -> None:
        if tenant_id == operator_tenant():
            raise ClientError(422, "VALIDATION_FAILED", "the platform operator is not a client")
        if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).first() is None:
            raise ClientError(404, "NOT_FOUND", "client not found")

    def authorize(self, p: Principal, tenant_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        nid = uuid_or_422(body["node_id"], "node_id")
        with self.db.scoped(tenant_id) as conn:
            claim(conn, tenant_id, platform=True)
            self._client_exists(conn, tenant_id)
            index = node_index(conn)
            if nid not in index:
                raise ClientError(404, "NOT_FOUND", "taxonomy node not found")
            if decorate(index, nid)["effective_status"] != "active":
                raise ClientError(409, "NODE_RETIRED", "a retired node cannot be authorized")
            have = conn.execute(text("SELECT authorization_id FROM client_taxonomy_authorizations WHERE tenant_id=:t"
                                     " AND node_id=:n AND status='active'"), {"t": tenant_id, "n": nid}).first()
            if have is not None:
                aid, created = str(have[0]), False
            else:
                aid = str(conn.execute(text(
                    "INSERT INTO client_taxonomy_authorizations (tenant_id, node_id, granted_by, reason)"
                    " VALUES (:t, :n, :a, :r) RETURNING authorization_id"),
                    {"t": tenant_id, "n": nid, "a": p.actor_id, "r": body.get("reason")}).scalar_one())
                created = True
                audit_both(conn, self.settings, p, tenant_id, "client.taxonomy.authorized", aid,
                           {"authorization_id": aid, "node_id": nid, "path": path_label(index, nid)},
                           niche=nid if index[nid]["level"] == "niche" else None)
        return {"authorization_id": aid, "tenant_id": tenant_id, "node_id": nid, "created": created,
                "node": decorate(index, nid)}

    def revoke(self, p: Principal, tenant_id: str, authorization_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        aid = uuid_or_422(authorization_id, "authorization_id")
        reason = (body.get("reason") or "").strip()
        if len(reason) < 3:
            raise ClientError(422, "VALIDATION_FAILED", "a reason (3-500 characters) is required")
        with self.db.scoped(tenant_id) as conn:
            claim(conn, tenant_id, platform=True)
            r = conn.execute(text(
                "UPDATE client_taxonomy_authorizations SET status='revoked', revoked_by=:a, revoked_at=now(),"
                " revoke_reason=:r WHERE authorization_id=:i AND tenant_id=:t AND status='active'"
                " RETURNING node_id"), {"a": p.actor_id, "r": reason, "i": aid, "t": tenant_id}).first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "no active authorization with this id for this client")
            audit_both(conn, self.settings, p, tenant_id, "client.taxonomy.revoked", aid,
                       {"authorization_id": aid, "node_id": str(r[0]), "reason": reason})
        return {"authorization_id": aid, "tenant_id": tenant_id, "node_id": str(r[0]), "status": "revoked"}

    def matrix(self, p: Principal) -> dict[str, Any]:
        """Clients x authorized nodes. Each client's rows are read in that client's own RLS scope (audited)."""
        require_platform_admin(p)
        clients = [t for t in ClientStore(self.db, self.settings).tenant_ids() if t != operator_tenant()]
        self._audit_platform_read(p, "platform.taxonomy.authorizations_viewed", {"clients": len(clients)})
        out_clients, cells = [], []
        index: dict[str, dict[str, Any]] = {}
        for t in clients:
            with self.db.scoped(t) as conn:
                if not index:
                    index = node_index(conn)
                info = conn.execute(text("SELECT tenant_id, name, display_name, status FROM tenants"
                                         " WHERE tenant_id=:t"), {"t": t}).mappings().first()
                if info is None:
                    continue
                out_clients.append(row(info))
                for a in authorized_roots(conn, t):
                    nid = str(a["node_id"])
                    cells.append({**a, "tenant_id": t, "node_id": nid,
                                  "path_label": path_label(index, nid) if nid in index else None,
                                  "effective_status": decorate(index, nid)["effective_status"]
                                  if nid in index else None})
        if not index:
            with self._platform() as conn:
                index = node_index(conn)
        nodes = sorted((decorate(index, n) for n in index if index[n]["level"] in ("industry", "category")),
                       key=lambda n: n["path_label"].lower())
        return {"clients": out_clients, "authorizations": cells, "nodes": nodes, "label": LABEL}

    # ---- client side ---------------------------------------------------------------------------------------------
    def client_taxonomy(self, p: Principal, tenant_id: str) -> dict[str, Any]:
        """The client's authorized subtrees (tenant members and the platform admin)."""
        tenant_reader(p, tenant_id)
        if is_platform_admin(p) and tenant_id != operator_tenant():
            self._audit_platform_read(p, "platform.taxonomy.client_viewed", {"client": tenant_id})
        with self.db.scoped(tenant_id) as conn:
            index = node_index(conn)
            roots = authorized_roots(conn, tenant_id)
        allowed = authorized_set(index, roots)
        nodes = sorted((decorate(index, n) | {"authorization_id": a} for n, a in allowed.items()),
                       key=lambda n: n["path_label"].lower())
        return {"tenant_id": tenant_id,
                "authorizations": [{**a, "tenant_id": tenant_id, "node_id": str(a["node_id"]),
                                    "path_label": path_label(index, str(a["node_id"])),
                                    "effective_status": decorate(index, str(a["node_id"]))["effective_status"]}
                                   for a in roots],
                "nodes": nodes, "label": LABEL}

    def brand_niches(self, p: Principal, tenant_id: str, brand_id: str) -> dict[str, Any]:
        if is_platform_admin(p):
            if tenant_id != operator_tenant():
                self._audit_platform_read(p, "platform.taxonomy.brand_viewed",
                                          {"client": tenant_id, "brand": brand_id})
        else:
            brand_principal(p, tenant_id, brand_id)
        with self.db.scoped(tenant_id, brand_id) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": brand_id, "t": tenant_id}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            index = node_index(conn)
            allowed = authorized_set(index, authorized_roots(conn, tenant_id))
            rows = [row(r) for r in conn.execute(text(
                "SELECT selection_id, node_id, is_primary, selected_by, selected_at FROM brand_niche_selections"
                " WHERE tenant_id=:t AND brand_id=:b AND status='active' ORDER BY is_primary DESC, selected_at"),
                {"t": tenant_id, "b": brand_id}).mappings()]
            grants = conn.execute(text("SELECT count(*) FROM brand_knowledge_grants WHERE tenant_id=:t AND"
                                       " brand_id=:b AND status='active'"), {"t": tenant_id, "b": brand_id}).scalar()
        sel = []
        for r in rows:
            nid = str(r["node_id"])
            node = decorate(index, nid) if nid in index else None
            usable = nid in allowed
            sel.append({**r, "node_id": nid, "node": node, "usable": usable,
                        "unusable_reason": None if usable else (
                            "node retired" if node and node["effective_status"] == "retired"
                            else "no longer inside an authorized subtree")})
        return {"tenant_id": tenant_id, "brand_id": brand_id, "selections": sel,
                "available": sorted((decorate(index, n) for n in allowed), key=lambda n: n["path_label"].lower()),
                "max_selections": MAX_SELECTIONS, "active_knowledge_grants": int(grants or 0), "label": LABEL}

    def set_brand_niches(self, p: Principal, tenant_id: str, brand_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_client_admin(p, tenant_id)
        wanted = [uuid_or_422(n, "node_ids[]") for n in body.get("node_ids") or []]
        if len(set(wanted)) != len(wanted):
            raise ClientError(422, "VALIDATION_FAILED", "node_ids must be unique")
        if len(wanted) > MAX_SELECTIONS:
            raise ClientError(422, "VALIDATION_FAILED", f"at most {MAX_SELECTIONS} niches per brand")
        primary = uuid_or_422(body["primary_node_id"], "primary_node_id") if body.get("primary_node_id") else None
        if primary is not None and primary not in wanted:
            raise ClientError(422, "VALIDATION_FAILED", "primary_node_id must be one of node_ids")
        with self.db.scoped(tenant_id, brand_id) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": brand_id, "t": tenant_id}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            index = node_index(conn)
            allowed = authorized_set(index, authorized_roots(conn, tenant_id))
            outside = [n for n in wanted if n not in allowed]
            if outside:
                raise ClientError(403, "NICHE_NOT_AUTHORIZED",
                                  "every niche must lie inside a subtree the platform authorized for this client",
                                  {"node_ids": outside})
            cur = {str(r[0]): str(r[1]) for r in conn.execute(text(
                "SELECT node_id, selection_id FROM brand_niche_selections WHERE tenant_id=:t AND brand_id=:b"
                " AND status='active'"), {"t": tenant_id, "b": brand_id})}
            removed = [n for n in cur if n not in wanted]
            added = [n for n in wanted if n not in cur]
            # removals first (a row that is no longer authorized may still be active: removing it always passes the
            # policy); every row left active is in ``wanted``, which lies inside the authorized set
            for n in removed:
                conn.execute(text("UPDATE brand_niche_selections SET status='removed', is_primary=false,"
                                  " removed_by=:a, removed_at=now() WHERE selection_id=:s"),
                             {"a": p.actor_id, "s": cur[n]})
            conn.execute(text("UPDATE brand_niche_selections SET is_primary=false WHERE tenant_id=:t AND brand_id=:b"
                              " AND status='active' AND is_primary"), {"t": tenant_id, "b": brand_id})
            for n in added:
                conn.execute(text("INSERT INTO brand_niche_selections (tenant_id, brand_id, node_id, selected_by)"
                                  " VALUES (:t, :b, :n, :a)"), {"t": tenant_id, "b": brand_id, "n": n,
                                                                 "a": p.actor_id})
            if primary is not None:
                conn.execute(text("UPDATE brand_niche_selections SET is_primary=true WHERE tenant_id=:t AND"
                                  " brand_id=:b AND node_id=:n AND status='active'"),
                             {"t": tenant_id, "b": brand_id, "n": primary})
            audit_both(conn, self.settings, p, tenant_id, "client.brand_niches.updated", brand_id,
                       {"brand_id": brand_id, "added": added, "removed": removed, "primary_node_id": primary},
                       brand=brand_id, niche=primary)
        out = self.brand_niches(p, tenant_id, brand_id)
        out["changes"] = {"added": added, "removed": removed}
        return out


__all__ = ["LABEL", "LEVELS", "TaxonomyStore", "audit_both", "audit_event", "authorized_roots", "authorized_set",
           "brand_principal", "brand_selected_nodes", "children_map", "decorate", "lineage", "node_index",
           "path_label", "subtree", "tenant_reader", "uuid_or_422"]

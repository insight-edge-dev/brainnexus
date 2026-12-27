"""An approved onboarding becomes records: a draft property with its regions, rights and goals (Mission 45, UI 07; sandbox).

Called once per approved W01 run, after the independent decision. What the run proposed is written down as a DRAFT with every
switch off (``core.properties``); nothing starts, no permission is assumed and no figure is invented:

* an onboarding of an existing brand fills the brand's own draft if nobody has worked on it yet, otherwise it adds a draft;
* an approved proposal of a new brand creates that brand (within the client's brand limit) with its first draft;
* rights come only from what the request said about its material; without that they stay "unknown", which blocks activation;
* a web address the request named becomes a *proposed* address of the property, for another person to approve.

``source_ref`` makes it happen once, also when the decision is handled again.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import limit_refusals, properties
from brain_nexus.core.clients import ClientError, ClientStore
from brain_nexus.core.property_gate import _place
from brain_nexus.infra.db import Database


def _values(row: dict[str, Any]) -> dict[str, Any]:
    res, asked = row["result"], (row.get("objective") or {}).get("onboarding") or {}
    u, mem = res["universe"], res.get("memory") or {}
    items = [i for i in mem.get("proposed_items") or [] if isinstance(i, dict)]
    prefs = mem.get("preferences") or asked.get("preferences") or {}
    said = Counter(str(k.get("rights") or "unknown") for k in asked.get("knowledge") or [])
    known = {k for k in said if k != "unknown"}
    basis = "unknown" if not said or "unknown" in said else "owned" if known == {"owned"} else (
        "licensed" if known <= {"licensed", "public_domain"} else "mixed")
    audience = next((str(i.get("content") or "") for i in items if i.get("kind") == "audience"), "")
    identity = {"description": u["description"][:1000], "niche": u["niche"][:200], "audience": audience[:500] or None,
                "tone": ", ".join(prefs.get("tone_words") or [])[:300] or None}
    return {
        "identity": {k: v for k, v in identity.items() if v}, "languages": list(prefs.get("languages") or []),
        "regions": [asked["jurisdiction"]] if asked.get("jurisdiction") else [],
        "goals": [{"metric": o["metric"], "target": o["target"], "unit": o["unit"], "days": o["horizon_days"]}
                  for o in u.get("objectives") or []],
        "rights": {"basis": basis, "note": "From the approved onboarding: " + (", ".join(
            f"{n} × {k.replace('_', ' ')}" for k, n in sorted(said.items())) or "nothing was said about rights") + "."},
        "regulated": bool(u.get("regulated"))}


def create(db: Database, settings: Settings, row: dict[str, Any], approver: str) -> dict[str, Any]:
    """The records of one approved run: ``{"created": True, "property_id", "brand_id"}`` or why there are none."""
    tid, brand, ref = row["tenant_id"], row["brand_id"], f"onboarding:{row['execution_id']}"
    u = row["result"]["universe"]
    try:
        with db.scoped(tid) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('onboarding:' || :r))"), {"r": ref})
            have = conn.execute(text("SELECT property_id, brand_id FROM properties WHERE tenant_id=:t AND source_ref=:r"),
                                {"t": tid, "r": ref}).first()
            if have is not None:
                return {"created": False, "reason": "already recorded", "property_id": have[0], "brand_id": have[1]}
            clients, values = ClientStore(db, settings), _values(row)
            if u["mode"] == "new_brand_proposal":
                brand = _new_brand(conn, clients, tid, u["proposed_brand_name"], approver)
            name = u["proposed_brand_name"] or u["brand_name"]
            pid = f"{brand}-main"
            main = conn.execute(text("SELECT property_id, version, status, created_by FROM properties WHERE tenant_id=:t AND"
                                     " property_id=:p"), {"t": tid, "p": pid}).mappings().first()
            free = main is not None and main["status"] == "draft" and main["version"] == 0
            if main is None:
                properties.insert(conn, tid, brand, {**values, "name": name}, row["actor_id"], property_id=pid,
                                  origin="onboarding", source_ref=ref)
            elif free:
                _fill(conn, tid, brand, pid, values, ref, approver)
            else:
                pid = properties.insert(conn, tid, brand, {**values, "name": f"{name} – {u['niche']}"[:120],
                                                           "slug": f"o-{str(row['execution_id'])[:8]}"}, row["actor_id"],
                                        origin="onboarding", source_ref=ref)
            place = (u.get("commercial_destination") or {}).get("value")
            if place and _place(place) is not None and len(place) < 990:
                conn.execute(text("INSERT INTO property_destinations (tenant_id, brand_id, property_id, url, label, purpose,"
                                  " proposed_by) VALUES (:t, :b, :p, :u, 'From the onboarding', 'other', :a)"),
                             {"t": tid, "b": brand, "p": pid, "u": place, "a": row["actor_id"]})
            clients._audit(conn, tid, approver, "property.created", tid,
                           {"property_id": pid, "origin": "onboarding", "execution_id": str(row["execution_id"])}, brand=brand)
            return {"created": True, "property_id": pid, "brand_id": brand, "status": "draft"}
    except ClientError as e:
        if e.code == limit_refusals.CODE:
            limit_refusals.note(db, settings, tid, None, approver, "max_brands")
        return {"created": False, "reason": e.message, "code": e.code}
    except IntegrityError:
        return {"created": False, "reason": "a record with this name exists already", "code": "PROPERTY_EXISTS"}


def _new_brand(conn: Any, clients: ClientStore, tid: str, name: str, by: str) -> str:
    slug = properties._slug(name)
    if len(slug) < 2:
        raise ClientError(422, "VALIDATION_FAILED", "the name of the new brand needs letters or digits a-z")
    limit = conn.execute(text("SELECT max_brands FROM client_entitlements WHERE tenant_id=:t FOR UPDATE"), {"t": tid}).scalar()
    used = conn.execute(text("SELECT count(*) FROM brands WHERE tenant_id=:t AND status <> 'archived'"), {"t": tid}).scalar_one()
    if limit is not None and used >= limit:
        raise ClientError(422, "LIMIT_EXCEEDED", "the client's limit of brands is reached; the new brand was not created")
    brand = f"{tid}-{slug}"[:63].strip("-")
    clients._insert_brand(conn, tid, {"brand_id": brand, "name": name}, by)
    return brand


def _fill(conn: Any, tid: str, brand: str, pid: str, values: dict[str, Any], ref: str, by: str) -> None:
    conn.execute(text(
        "UPDATE properties SET identity=CAST(:i AS jsonb), languages=:l, regions=:r, goals=CAST(:g AS jsonb), rights=CAST(:ri AS"
        " jsonb), risk_class=CASE WHEN :reg THEN 'REGULATED' ELSE risk_class END, source_ref=:ref, version=version+1, updated_by=:by,"
        " updated_at=now() WHERE property_id=:p"),
        {"i": properties._json(values["identity"]), "l": values["languages"], "r": values["regions"],
         "g": properties._json(values["goals"]), "ri": properties._json(values["rights"]), "reg": values["regulated"], "ref": ref,
         "by": by, "p": pid})
    properties.event(conn, tid, brand, pid, "changed", by, 1, {"origin": "onboarding", "source_ref": ref})


__all__ = ["create"]

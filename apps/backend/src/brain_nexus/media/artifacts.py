"""Produced media artifacts: signed short-lived access, access-state checks, revocation and retention
(Mission 39 lane F, 2026-12-23; sandbox, pre-T00).

Storage stays content addressed behind the store interface (``LocalAssetStore`` for development, ``S3AssetStore`` with
``BN_MEDIA_STORE_BACKEND=s3``); keys are always ``<prefix>/<tenant>/<brand>/...`` (see ``store.py`` / ``s3_store.py``).
Buckets are never public and no pre-signed object-store URL is ever handed out: a client gets bytes only through the
backend, with a token minted here.

* ``sign_access`` / ``verify_access``: an HMAC-SHA256 token over ``(tenant, brand, sha256, purpose, exp, nonce)``.
  TTL <= ``MAX_TTL_S`` (15 min). Key: ``BN_MEDIA_ACCESS_SIGNING_KEY`` (required in staging/production; a random
  per-process key in development, so tokens never survive a restart). A token is bound to its tenant and brand: the
  content route re-derives the scope from the token and the read goes through the scoped store, so a token can never
  reach another tenant's key.
* ``access_state``: deterministic refusal unless the asset is registered in ``media_assets`` for this brand, its
  lifecycle state is ACTIVE, its retention has not elapsed and no active ``derived_artifact_holds`` row names it.
  Checked when a token is minted AND again on every read (a revocation after minting wins).
* ``apply_revocation``: runs the M38 lane I sweep (``memory.revocation.sweep_conn``: direct holds on assets whose
  provenance references a tombstoned subject, e.g. ``presenter_consent:<avatar>`` or a revoked memory item), then
  propagates transitively along ``provenance.derived_from`` (an asset built from a held asset is held too,
  ``via='propagated'``). Policy: every derived asset is HELD; a **synthetic** held asset is also soft-deleted
  (``SOFT_DELETED``; the registry's system actor may change synthetic assets only) and, when the tenant retention
  policy auto-purges synthetic assets, purge is requested. A non-synthetic held asset needs a human purge decision.
  Physical deletion is never done by code (``physical_delete: NEVER_BY_CODE``, as in ``retention.py``).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import uuid
from typing import Any, Literal

from sqlalchemy import text

MAX_TTL_S = 900
DEFAULT_TTL_S = 300
SIGNING_KEY_ENV = "BN_MEDIA_ACCESS_SIGNING_KEY"
_SHA = re.compile(r"^[0-9a-f]{64}$")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
Purpose = Literal["preview", "download"]
_DEV_KEY = secrets.token_bytes(32)  # per-process: development tokens die with the process
SYSTEM_ACTOR = "system:media-revocation"


class AccessRefused(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _signing_key(env: dict[str, str] | None = None) -> bytes:
    from brain_nexus.config.environment import canonical_env

    e = os.environ if env is None else env
    raw = (e.get(SIGNING_KEY_ENV) or "").strip()
    if raw:
        if len(raw) < 32:
            raise AccessRefused(503, "ACCESS_SIGNING_KEY_WEAK", f"{SIGNING_KEY_ENV} must be at least 32 characters")
        return hashlib.sha256(b"bn.media.access.v1\x00" + raw.encode("utf-8")).digest()
    if canonical_env(e.get("BN_ENV")) in ("staging", "production"):
        raise AccessRefused(503, "ACCESS_SIGNING_KEY_MISSING", f"{SIGNING_KEY_ENV} is required outside development")
    return _DEV_KEY


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign_access(tenant_id: str, brand_id: str, sha256: str, *, purpose: Purpose = "preview",
                ttl_s: int = DEFAULT_TTL_S, now: float | None = None, env: dict[str, str] | None = None) -> dict:
    if not (_ID.match(tenant_id) and _ID.match(brand_id)):
        raise AccessRefused(422, "VALIDATION_FAILED", "invalid tenant or brand id")
    if not _SHA.match(sha256):
        raise AccessRefused(422, "VALIDATION_FAILED", "sha256 must be lowercase hex")
    if not 1 <= int(ttl_s) <= MAX_TTL_S:
        raise AccessRefused(422, "VALIDATION_FAILED", f"ttl_s must be 1..{MAX_TTL_S}")
    exp = int((time.time() if now is None else now) + int(ttl_s))
    payload = {"v": 1, "t": tenant_id, "b": brand_id, "s": sha256, "p": purpose, "exp": exp,
               "n": secrets.token_hex(8)}
    body = _b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    mac = _b64(hmac.new(_signing_key(env), body.encode("ascii"), hashlib.sha256).digest())
    return {"token": f"{body}.{mac}", "expires_at_epoch": exp, "ttl_s": int(ttl_s), "purpose": purpose}


def verify_access(token: str, *, now: float | None = None, env: dict[str, str] | None = None) -> dict[str, Any]:
    """The token's payload, or ``AccessRefused`` (401 invalid/forged, 410 expired). Constant-time MAC check."""
    if not token or len(token) > 1024 or token.count(".") != 1:
        raise AccessRefused(401, "ACCESS_TOKEN_INVALID", "access token is malformed")
    body, mac = token.split(".")
    want = _b64(hmac.new(_signing_key(env), body.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(want, mac):
        raise AccessRefused(401, "ACCESS_TOKEN_INVALID", "access token signature is invalid")
    try:
        p = json.loads(_unb64(body))
    except ValueError as e:
        raise AccessRefused(401, "ACCESS_TOKEN_INVALID", "access token payload is invalid") from e
    if not (isinstance(p, dict) and p.get("v") == 1 and _SHA.match(str(p.get("s"))) and _ID.match(str(p.get("t")))
            and _ID.match(str(p.get("b")))):
        raise AccessRefused(401, "ACCESS_TOKEN_INVALID", "access token payload is invalid")
    if int(p.get("exp", 0)) <= (time.time() if now is None else now):
        raise AccessRefused(410, "ACCESS_TOKEN_EXPIRED", "access token has expired")
    return p


# ---- access state ----------------------------------------------------------------------------------------------------
def access_state(db: Any, tenant_id: str, brand_id: str, sha256: str) -> dict[str, Any]:
    """The registered asset if it may be served now; ``AccessRefused`` otherwise (deterministic, re-run per read)."""
    from brain_nexus.media.lifecycle import MediaAssetRegistry
    from brain_nexus.memory import revocation

    a = MediaAssetRegistry(db).get(tenant_id, brand_id, sha256)
    if a is None:
        raise AccessRefused(404, "NOT_FOUND", "asset is not registered in this brand")
    if a["state"] != "ACTIVE":
        raise AccessRefused(410, "ASSET_NOT_ACTIVE", f"asset lifecycle state {a['state']}")
    if a["expired_by_date"]:
        raise AccessRefused(410, "ASSET_RETENTION_ELAPSED", "asset retention period elapsed")
    with db.scoped(tenant_id, brand_id) as conn:
        h = revocation.holds(conn, brand_id, artifact_kind="media_asset", artifact_id=a["asset_id"])
    if h:
        raise AccessRefused(423, "ASSET_HELD_REVOKED_SOURCE",
                            f"asset is held: derived from a revoked source (tombstone {h[0]['tombstone_id']})")
    return a


# ---- revocation ------------------------------------------------------------------------------------------------------
def _propagate(conn: Any, tenant_id: str, brand_id: str, max_rounds: int = 8) -> list[dict[str, Any]]:
    """Hold every media asset whose provenance names (``derived_from``) a held media asset's sha256, transitively."""
    from brain_nexus.memory import revocation

    new: list[dict[str, Any]] = []
    for _ in range(max_rounds):
        held = revocation.holds(conn, brand_id, artifact_kind="media_asset")
        if not held:
            break
        ids = sorted({h["artifact_id"] for h in held})
        rows = conn.execute(text("SELECT asset_id::text AS id, sha256 FROM media_assets WHERE brand_id = :b"
                                 " AND asset_id::text = ANY(:ids)"), {"b": brand_id, "ids": ids}).mappings().all()
        sha_of = {r["id"]: r["sha256"] for r in rows}
        added = 0
        for h in held:
            sha = sha_of.get(h["artifact_id"])
            if not sha:
                continue
            children = conn.execute(text(
                "SELECT asset_id::text FROM media_assets WHERE brand_id = :b AND sha256 <> :s"
                " AND jsonb_exists(provenance -> 'derived_from', :s) ORDER BY asset_id"), {"b": brand_id, "s": sha})
            for (cid,) in children.all():
                if revocation._insert_hold(conn, tenant_id, brand_id, "media_asset", cid, h["tombstone_id"], sha,
                                           "propagated"):
                    new.append({"artifact_kind": "media_asset", "artifact_id": cid, "tombstone_id": h["tombstone_id"],
                                "matched_ref": sha, "via": "propagated"})
                    added += 1
        if not added:
            break
    return new


def apply_revocation(db: Any, tenant_id: str, brand_id: str, *, actor_id: str = SYSTEM_ACTOR) -> dict[str, Any]:
    """Sweep active tombstones over this brand's media (direct + propagated holds), then apply the policy action to
    every held media asset (see the module docstring). Idempotent."""
    from brain_nexus.media import retention
    from brain_nexus.media.lifecycle import LifecycleError, MediaAssetRegistry
    from brain_nexus.memory import revocation

    with db.scoped(tenant_id, brand_id) as conn:
        direct = [h for h in revocation.sweep_conn(conn, tenant_id, brand_id) if h["artifact_kind"] == "media_asset"]
        propagated = _propagate(conn, tenant_id, brand_id)
        held = revocation.holds(conn, brand_id, artifact_kind="media_asset")
        rows = conn.execute(text("SELECT asset_id::text AS id, sha256 FROM media_assets WHERE brand_id = :b"
                                 " AND asset_id::text = ANY(:ids)"),
                            {"b": brand_id, "ids": sorted({h["artifact_id"] for h in held})}).mappings().all()
    reg = MediaAssetRegistry(db)
    pol, _ = retention.load_policy(tenant_id)
    deleted, purge_requested, needs_human = [], [], []
    for r in sorted(rows, key=lambda x: x["sha256"]):
        a = reg.get(tenant_id, brand_id, r["sha256"])
        if a is None:
            continue
        if not a["synthetic"]:
            needs_human.append(a["sha256"])  # held (unservable); purge needs a human decision
            continue
        try:
            if a["state"] == "ACTIVE":
                a = reg.transition(tenant_id, brand_id, a["sha256"], "soft_delete", actor_id=actor_id,
                                   actor_human=False, reason="derived from a revoked source")
                deleted.append(a["sha256"])
            if pol.auto_request_purge_synthetic and a["state"] == "SOFT_DELETED":
                reg.transition(tenant_id, brand_id, a["sha256"], "request_purge", actor_id=actor_id,
                               actor_human=False, reason="derived from a revoked source (synthetic auto-purge)")
                purge_requested.append(a["sha256"])
        except LifecycleError:
            continue
    return {"direct_holds": direct, "propagated_holds": propagated, "held_assets": sorted(r["sha256"] for r in rows),
            "soft_deleted": deleted, "purge_requested": purge_requested, "needs_human_purge": needs_human,
            "physical_delete": "NEVER_BY_CODE", "synthetic": True}


def read_for_token(db: Any, store: Any, token: str, *, now: float | None = None) -> tuple[bytes, dict[str, Any]]:
    """Verify a token, re-check the access state, read through the token's own scope (hash-verified by the store)."""
    p = verify_access(token, now=now)
    a = access_state(db, p["t"], p["b"], p["s"])
    data = store.get(p["t"], p["b"], p["s"])
    if hashlib.sha256(data).hexdigest() != p["s"]:  # belt and braces; the stores verify too
        raise AccessRefused(500, "ASSET_CORRUPTED", "content hash mismatch")
    return data, {**a, "purpose": p["p"], "request_id": str(uuid.uuid4())}


__all__ = ["AccessRefused", "DEFAULT_TTL_S", "MAX_TTL_S", "SIGNING_KEY_ENV", "access_state", "apply_revocation",
           "read_for_token", "sign_access", "verify_access"]

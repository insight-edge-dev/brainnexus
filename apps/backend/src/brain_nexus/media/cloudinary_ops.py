"""Database side of the Cloudinary media store (Mission 41 lane B, operator OP-12; sandbox, pre-T00).

* ``DbGovernor``: who may call Cloudinary, decided by deterministic code from the human activation records
  (``provider_activation_records`` for provider ``cloudinary``, capability ``cloudinary-media-store``):

  - **read** (provider reads, client URLs, listings): live OWNER_VERIFY of the current store config hash, live
    PROVIDER_APPROVE naming the capability, live independent BILLING_APPROVE, no staging shutdown, no kill switch
    (global, client or provider ``cloudinary``);
  - **write** (uploads): all of the above AND a live GO with requests left. Each upload reserves one RESERVED row
    under a per-tenant advisory lock, so concurrent uploads can never exceed the GO's ``max_requests``;
  - **development testing** (PROPOSED ADR-0072): when the owner's development authorization decides for the client, it
    replaces the three records and the GO. Every upload counts against its number of uploads and the storage limit of
    the installation; a stopped test stays viewable until the authorization ends; media workers get no grant;
  - **a server** (``BN_CLOUDINARY_ENABLED=1``, PROPOSED ADR): the one record of ``media.store_activation`` replaces the three records and
    the GO; the switches of the owner, the kill switches and the staging shutdown stay;
  - usage lines go to ``staging_usage_records`` (NON_BILLABLE; model id ``cloudinary:<meter>``; cost UNKNOWN until a
    rate card exists: prices are PENDING_OWNER, never invented).

* ``issue_grant`` / ``release_grant``: the bounded authorization a database-less media worker carries (checked here
  against the same records; upload tickets pre-reserved; HMAC-bound to the account secret, see ``cloudinary_store``).
* ``ingest_usage``: loads the usage journal of database-less processes into the ledger (idempotent).
* ``purge``: the audited operator purge of ONE ``PURGE_PENDING`` asset (Admin API delete, then a human ``PURGED``
  event). Never automatic: only ``./dev.sh cloudinary purge`` (interactive human) calls it. On a server a person removes
  a file in the media library (``library.purge_local``).
* ``reconcile``: database records vs the Cloudinary listing (missing, orphaned, mismatched, purge incomplete).
* ``migration_plan``: which local assets WOULD be uploaded (no upload, no request).
* ``usage_summary``: bytes and operations per meter for one brand.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text

from brain_nexus.connectors import activation_b91 as act
from brain_nexus.connectors import development_mode as dev
from brain_nexus.connectors import staging_usage as su
from brain_nexus.core import owner_toggles as OT  # Mission 41 lane H (QA501-Q03-03)
from brain_nexus.media import cloudinary_store as cs

ACTOR = "system:cloudinary-media-store"
GO_CODES = frozenset({"HUMAN_GO_MISSING", "GO_EXHAUSTED", "GO_BUDGET_EXHAUSTED", "GO_OPERATOR_MISMATCH"})
RECORD_KINDS = ("OWNER_VERIFY", "PROVIDER_APPROVE", "BILLING_APPROVE")


def _lock(conn: Any, tenant_id: str) -> None:
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"cloudinary-go:{tenant_id}"})


def _epoch(v: Any) -> float:
    return v.timestamp() if isinstance(v, datetime) else float(v)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class DbGovernor:
    source = "DB"

    def __init__(self, db: Any, settings: cs.StoreSettings, *, actor_id: str = ACTOR,
                 environ: Mapping[str, str] | None = None, app_settings: Any = None, account: str | None = None):
        """``account``: the digest of the account whose keys the store holds (``cloudinary_store.account_tag``; a server only)."""
        self.db, self.settings, self.actor_id, self.environ = db, settings, actor_id[:128], environ
        self.server, self.account = settings.cost_basis == "SERVER_RECORD", account
        self.app_settings = app_settings

    def development(self, conn: Any, tenant_id: str) -> dict[str, Any] | None:
        if self.server:
            return None
        if self.app_settings is None:
            from brain_nexus.config.settings import load_settings

            self.app_settings = load_settings()
        return dev.current(conn, tenant_id, cs.PROVIDER_ID, environ=self.environ, settings=self.app_settings)

    def _record_codes(self, conn: Any, tenant_id: str, op: str, nbytes: int) -> set[str]:
        if self.server:
            from brain_nexus.media import store_activation

            return set(store_activation.problems(conn, self.account, nbytes=nbytes, write=op == "write"))
        a = self.development(conn, tenant_id)
        if a is None:
            return {p["code"] for p in act.activation_problems(
                conn, tenant_id, cs.PROVIDER_ID, config_sha256=self.settings.config_sha256(), model_ids=[cs.CAPABILITY])}
        who = a["operator_actor_id"]  # a read names no person; an upload is asked for the person below
        codes = {p["code"] for p in dev.problems(conn, a, config_sha256=self.settings.config_sha256(),
                                                 model_ids=[cs.CAPABILITY], actor_id=who, human=True, nbytes=nbytes)}
        if op != "write":
            return codes & (dev.READ_CODES | {"DEVELOPMENT_MODEL_NOT_ALLOWED"})
        if (why := dev.uploader_problem(a)) is not None:
            codes.add(why)
        if self.settings.cost_basis != "OWNER_ATTESTED_FREE_PLAN":  # an upload may never cost money in this mode
            codes.add("CLOUDINARY_FREE_PLAN_REQUIRED")
        return codes

    # -- decisions (deterministic; every missing pre-condition listed)
    def problems(self, conn: Any, tenant_id: str, op: str, brand_id: str | None = None, nbytes: int = 0) -> list[str]:
        codes = self._record_codes(conn, tenant_id, op, nbytes)
        own = not (self.server and op == "purge")  # Mission 47: a client that was switched off can still be deleted
        # Mission 41 lane H (QA501-Q03-03): an owner OFF of the client (or of this brand) or of the Cloudinary route
        if own and OT.off_ref(conn, tenant_id, brand_id, "provider", cs.PROVIDER_ID) is not None:
            codes.add(OT.OFF_CODE)
        if conn.execute(text("SELECT 1 FROM kill_switches WHERE enabled=false AND ((level='global' AND key='*') OR"
                             " (level='tenant' AND key=:t AND :own) OR (level='brand' AND key=:b AND :own) OR (level='provider' AND key=:p))"),
                        {"t": tenant_id, "b": brand_id or "", "p": cs.PROVIDER_ID, "own": own}).first() is not None:
            codes.add("KILL_SWITCH")  # Mission 42: the same switches the provider gateway obeys, reads included
        if su.shutdown_active(conn, tenant_id, self.environ):
            codes.add("STAGING_SHUTDOWN")
        if not self.settings.allows(tenant_id):
            codes.add("TENANT_NOT_ALLOWLISTED")
        if op != "write":
            codes -= GO_CODES
        return sorted(codes)

    def authorization(self) -> cs.CloudinaryAuthorization:
        readable, writable, missing = set(), set(), set()
        for t in self.settings.allowed_tenants:
            with self.db.scoped(t) as conn:
                r = self.problems(conn, t, "read")
                w = self.problems(conn, t, "write")
            missing |= set(r)
            if not r:
                readable.add(t)
            if not w:
                writable.add(t)
        if not readable:
            raise cs.CloudinaryNotAuthorized(sorted(missing))
        return cs.CloudinaryAuthorization("DB", self.settings.config_sha256(), frozenset(readable),
                                          frozenset(writable))

    def require(self, tenant_id: str, op: str) -> None:
        with self.db.scoped(tenant_id) as conn:
            codes = self.problems(conn, tenant_id, op)
        if codes:
            raise cs.CloudinaryNotAuthorized(codes)

    def begin_upload(self, tenant_id: str, brand_id: str, sha256: str, nbytes: int, synthetic: bool) -> str:
        key = f"cld:up:{uuid.uuid4().hex}"
        with self.db.scoped(tenant_id) as conn:
            _lock(conn, tenant_id)  # serializes reservations: the GO's request count can never be exceeded
            codes = self.problems(conn, tenant_id, "write", brand_id, nbytes)
            a = self.development(conn, tenant_id)
            if a is not None and not codes and (no := dev.book_upload(conn, a, nbytes)) is not None:
                codes = [no]
            if a is not None and codes and (why := dev.stop_for(codes)) and "DEVELOPMENT_STOPPED" not in codes:
                dev.stop(conn, why, provider_id=cs.PROVIDER_ID, detail=", ".join(codes))
            if not codes:
                su.record(conn, tenant_id, self.event(cs.UsageLine(tenant_id, brand_id, key, "RESERVED", "upload",
                                                                   input_units=nbytes, asset_sha256=sha256,
                                                                   synthetic=synthetic)))
        if codes:  # raised after the transaction, so that the stop is kept
            raise cs.CloudinaryNotAuthorized(codes)
        return key

    def record(self, line: cs.UsageLine) -> None:
        with self.db.scoped(line.tenant_id) as conn:
            su.record(conn, line.tenant_id, self.event(line))

    def event(self, line: cs.UsageLine) -> su.UsageEvent:
        attested = self.settings.cost_basis in ("OWNER_ATTESTED_FREE_PLAN", "SERVER_RECORD")
        priced = line.kind != "RESERVED"
        return su.UsageEvent(
            kind=line.kind, request_key=line.request_key[:200], provider_id=cs.PROVIDER_ID, actor_id=self.actor_id,
            synthetic=bool(line.synthetic), brand_id=line.brand_id, model_id=f"cloudinary:{line.meter}",
            input_units=line.input_units, output_units=line.output_units, cost_microcredits=None,
            cost_status="UNKNOWN" if priced else None,  # rate card PENDING_OWNER: never a fabricated cost
            charge_status=("NONE" if attested else "UNKNOWN") if priced else None,
            reason=(line.detail or None) and line.detail[:300],
            evidence_ref=(f"media-asset:{line.asset_sha256}" if line.asset_sha256 else None))


# ---- grants for database-less workers --------------------------------------------------------------------------------
def issue_grant(db: Any, creds: cs.CloudinaryCredentials, settings: cs.StoreSettings, path: str | os.PathLike[str],
                *, tenants: Mapping[str, int], hours: float, actor_id: str, synthetic: bool = False,
                now: float | None = None, index_root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Check the live records per tenant, pre-reserve ``tenants[t]`` upload tickets against the GO (RESERVED rows)
    and write the HMAC-bound grant. Bounded by every record's expiry, the GO's and ``hours`` (<= 24)."""
    if not 0 < hours <= cs.GRANT_MAX_S / 3600:
        raise ValueError("hours must be within (0, 24]")
    now = time.time() if now is None else now
    gov = DbGovernor(db, settings, actor_id=actor_id)
    if gov.server:  # there a media worker writes to the server's own disk and never talks to the managed store
        raise cs.CloudinaryNotAuthorized(("SERVER_NEEDS_NO_WORKER_GRANTS",))
    gid = secrets.token_hex(16)
    payload: dict[str, Any] = {"schema": cs.GRANT_SCHEMA, "grant_id": gid, "config_sha256": settings.config_sha256(),
                               "issued_at": now, "issued_by": actor_id[:128], "tenants": {}}
    for t, tickets in sorted(tenants.items()):
        if not isinstance(tickets, int) or isinstance(tickets, bool) or not 0 <= tickets <= act.GO_MAX_REQUESTS:
            raise ValueError(f"write tickets must be 0..{act.GO_MAX_REQUESTS}")
        with db.scoped(t) as conn:
            _lock(conn, t)
            if codes := gov.problems(conn, t, "read"):
                raise cs.CloudinaryNotAuthorized(codes)
            if gov.development(conn, t) is not None:  # a grant works without the database: no stop could reach it
                raise cs.CloudinaryNotAuthorized(("DEVELOPMENT_NO_WORKER_GRANTS",))
            until = min([now + hours * 3600] + [_epoch(act.latest(conn, t, cs.PROVIDER_ID, k)["expires_at"])
                                                for k in RECORD_KINDS])
            entry = {"read_until": until, "write_until": 0, "write_tickets": 0}
            if tickets:
                if codes := gov.problems(conn, t, "write"):
                    raise cs.CloudinaryNotAuthorized(codes)
                go = act.latest(conn, t, cs.PROVIDER_ID, "GO")
                used, _ = act._go_usage(conn, t, cs.PROVIDER_ID, go["created_at"])
                if tickets > int(go["max_requests"]) - used:
                    raise cs.CloudinaryNotAuthorized(("GO_EXHAUSTED",), f"the GO allows {int(go['max_requests']) - used}"
                                                     " more uploads")
                for n in range(tickets):
                    su.record(conn, t, su.UsageEvent(kind="RESERVED", request_key=cs.grant_ticket_key(gid, t, n),
                                                     provider_id=cs.PROVIDER_ID, actor_id=actor_id[:128],
                                                     synthetic=synthetic, model_id="cloudinary:upload",
                                                     reason="media-worker grant ticket"))
                entry.update(write_until=min(until, _epoch(go["expires_at"])), write_tickets=tickets)
        payload["tenants"][t] = entry
    cs.write_grant(path, creds, payload)
    root = cs.index_root_for_grant(path) if index_root is None else index_root
    d = Path(root) / "_grants" / gid
    d.mkdir(parents=True, exist_ok=True)
    cs.write_json_atomic(d / "tenants.json", {"grant_id": gid, "tenants": sorted(payload["tenants"])})
    pulse_grants(db, settings, root, now=now)
    return {"event": "cloudinary-grant-issued", "grant_id": gid, "network_calls": 0,
            "tenants": {t: {"read_until": _iso(e["read_until"]), "write_until": _iso(e["write_until"]) if
                            e["write_until"] else None, "write_tickets": e["write_tickets"]}
                        for t, e in payload["tenants"].items()}}


def pulse_grants(db: Any, settings: cs.StoreSettings, index_root: str | os.PathLike[str], *,
                 now: float | None = None) -> dict[str, list[str]]:
    """Confirm (or withdraw) every issued grant from the live records: the same checks as at issuance, kill switches,
    owner switches and the staging shutdown included. Runs in the core worker, which has the database and no provider
    credential. Returns the refusal codes per ``grant/tenant``."""
    now = time.time() if now is None else now
    gov, out = DbGovernor(db, settings), {}
    for meta in sorted((Path(index_root) / "_grants").glob("*/tenants.json")):
        try:
            doc = json.loads(meta.read_text(encoding="utf-8"))
            gid, tenants = str(doc["grant_id"]), [str(t) for t in doc["tenants"]]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if gid != meta.parent.name:
            continue
        state: dict[str, dict[str, list[str]]] = {}
        for t in tenants:
            with db.scoped(t) as conn:
                # the grant's own tickets are reserved against the GO: "exhausted" is its normal state, not a refusal
                write = [c for c in gov.problems(conn, t, "write") if c not in ("GO_EXHAUSTED", "GO_BUDGET_EXHAUSTED")]
                state[t] = {"read": gov.problems(conn, t, "read"), "write": write}
            out[f"{gid}/{t}"] = write
        cs.write_pulse(index_root, gid, now, state)
    return out


def start_pulse(db: Any, env: Mapping[str, str], stop: threading.Event) -> threading.Thread | None:
    """The core worker's loop around ``pulse_grants`` (Cloudinary store selected only). A failed round writes nothing:
    the last pulse ages out and the media workers stop by themselves."""
    from brain_nexus.media.s3_store import selected_backend

    if selected_backend(env) != cs.BACKEND or cs.on_server(env):
        return None
    try:
        root, settings = cs.index_root_from(env), cs.StoreSettings.load(cs.default_config_path(env))
    except cs.CloudinaryNotConfigured as e:  # nothing to confirm: the media workers stay refused
        logging.getLogger(__name__).warning("grant confirmation is off: %s", e.code if hasattr(e, "code") else e)
        return None

    def loop() -> None:
        while not stop.is_set():
            try:
                pulse_grants(db, settings, root)
            except Exception as e:  # noqa: BLE001 - the loop must survive a database restart; silence is fail-closed
                logging.getLogger(__name__).warning("grant confirmation failed: %s", type(e).__name__)
            stop.wait(cs.PULSE_EVERY_S)

    t = threading.Thread(target=loop, name="cloudinary-grant-pulse", daemon=True)
    t.start()
    return t


def release_grant(db: Any, creds: cs.CloudinaryCredentials, settings: cs.StoreSettings,
                  path: str | os.PathLike[str], index_root: str | os.PathLike[str], *, actor_id: str,
                  synthetic: bool = False) -> dict[str, Any]:
    """Ingest the journal, RELEASE every unclaimed ticket and remove the grant file (it authorizes nothing after)."""
    payload = cs.read_grant(path, creds, settings, now=None)
    ingested = ingest_usage(db, settings, index_root)
    released = 0
    gid = str(payload["grant_id"])
    for t, e in payload["tenants"].items():
        claimed = cs.claimed_tickets(index_root, gid, t)
        with db.scoped(t) as conn:
            for n in range(int(e.get("write_tickets", 0))):
                if n not in claimed and su.record(conn, t, su.UsageEvent(
                        kind="RELEASED", request_key=cs.grant_ticket_key(gid, t, n), provider_id=cs.PROVIDER_ID,
                        actor_id=actor_id[:128], synthetic=synthetic, model_id="cloudinary:upload",
                        reason="grant released: ticket unused")) is not None:
                    released += 1
    Path(path).unlink(missing_ok=True)
    for name in ("tenants.json", "pulse.json"):  # a worker that still holds the grant in memory is refused at once
        (Path(index_root) / "_grants" / gid / name).unlink(missing_ok=True)
    return {"event": "cloudinary-grant-released", "grant_id": gid, "released_tickets": released,
            "ingested": ingested["ingested"], "network_calls": 0}


def ingest_usage(db: Any, settings: cs.StoreSettings, index_root: str | os.PathLike[str]) -> dict[str, Any]:
    journal = cs.UsageJournal(index_root)
    gov = DbGovernor(db, settings)
    n = 0
    for p, line in journal.lines():
        with db.scoped(line.tenant_id) as conn:
            su.record(conn, line.tenant_id, gov.event(line))  # ON CONFLICT DO NOTHING: a repeat is a no-op
        journal.mark_ingested(p)
        n += 1
    return {"ingested": n}


# ---- registration --------------------------------------------------------------------------------------------------
def storage_identity(store: Any, tenant_id: str, brand_id: str, sha: str) -> tuple[str, str, dict[str, Any] | None]:
    """``(backend, storage_key, provider object)`` to record in ``media_assets`` / ``media_storage_objects``."""
    backend = getattr(store, "backend", "local")
    working = getattr(store, "working", None)
    if backend == cs.BACKEND and working is not None and store.provider_object(tenant_id, brand_id, sha) is None:
        store.head(tenant_id, brand_id, sha)  # Mission 43 (D5): a working file, kept on local storage only
        return "local", working.storage_key(tenant_id, brand_id, sha), None
    if backend == cs.BACKEND:
        obj = store.provider_object(tenant_id, brand_id, sha)
        if obj is None:
            raise cs.CloudinaryError("CLOUDINARY_OBJECT_UNKNOWN", "the asset has no recorded Cloudinary identity",
                                     status=409)
        return backend, store.storage_key(tenant_id, brand_id, sha), obj
    key = store.storage_key(tenant_id, brand_id, sha) if hasattr(store, "storage_key") else \
        f"{tenant_id}/{brand_id}/objects/{sha[:2]}/{sha}"
    return (backend if backend in ("local", "s3") else "local"), key, None


# ---- operator purge ------------------------------------------------------------------------------------------------
def purge(db: Any, app_settings: Any, store: Any, tenant_id: str, brand_id: str, sha: str, *, actor_id: str,
          human_name: str, reason: str) -> dict[str, Any]:
    """Physically delete ONE ``PURGE_PENDING`` Cloudinary asset (Admin API), then record the human ``PURGED`` event
    and an audit record. Refused for any other state or backend. Callers: the interactive operator CLI only."""
    from brain_nexus.core import audit
    from brain_nexus.core.contracts import EventStatus
    from brain_nexus.media.lifecycle import LifecycleError, MediaAssetRegistry

    reg = MediaAssetRegistry(db)
    a = reg.get(tenant_id, brand_id, sha)
    if a is None:
        raise LifecycleError(404, "NOT_FOUND", "asset is not registered in this brand")
    if a["state"] != "PURGE_PENDING":
        raise LifecycleError(409, "ILLEGAL_TRANSITION", f"purge needs PURGE_PENDING (state {a['state']})")
    obj = a.get("storage_object")
    if not obj or obj.get("provider") != cs.PROVIDER_ID:
        raise LifecycleError(409, "NOT_A_CLOUDINARY_ASSET", "the asset has no Cloudinary storage object")
    if reg.on_hold(tenant_id, brand_id, sha):  # before the provider delete; the database guard is the backstop
        raise LifecycleError(409, "LEGAL_HOLD", "the asset is on legal hold")
    result = store.purge_object(tenant_id, brand_id, sha, obj)
    if getattr(store, "working", None) is not None:  # the working copy of a purged asset goes too
        store.working.delete(tenant_id, brand_id, sha)
    out = reg.record_purged(tenant_id, brand_id, sha, actor_id=actor_id, reason=reason)
    with db.scoped(tenant_id, brand_id) as conn:
        env = audit.audit_envelope(tenant_id=tenant_id, brand_id=brand_id, property_id=None, actor_id=actor_id[:128],
                                   event_type="media_asset.purged", task_id="n/a", correlation_id=f"purge:{sha}",
                                   idempotency_key=f"cloudinary-purge:{brand_id}:{sha}",
                                   payload_ref=f"media_assets:{a['asset_id']}", status=EventStatus.accepted)
        audit.append(conn, app_settings.audit_hmac_key, app_settings.audit_key_id, env,
                     {"provider": cs.PROVIDER_ID, "public_id": obj["public_id"], "version": obj["version"],
                      "result": result, "human_name": human_name[:120], "reason": reason[:300]})
    return {"event": "cloudinary-purged", "asset_id": a["asset_id"], "sha256": sha, "result": result,
            "state": out["state"], "network_calls": store.network_calls}


def purge_client(store: Any, tenant_id: str) -> dict[str, int]:
    """The deletion of a whole client on a server (``core.commercial.privacy``, which asked for every permission before): each file under its
    folder at the managed store, known to a record or not. Finished only when the listing is empty; a break in between is simply repeated."""
    prefix = "/".join((store.settings.public_id_root, store.settings.environment, tenant_id)) + "/"
    done = size = 0
    while found := store.list_remote(tenant_id, op="purge")["resources"]:
        before = done
        for r in found:
            brand, _, sha = r["public_id"].removeprefix(prefix).rpartition("/")
            if store.purge_object(tenant_id, brand, sha, r) == "deleted":
                done, size = done + 1, size + int(r.get("bytes") or 0)
        if done == before:  # listed, and yet nothing to delete
            raise cs.CloudinaryError("CLOUDINARY_PURGE_UNCONFIRMED", "the store still lists files that it says are deleted", status=502, retryable=True)
    return {"files": done, "bytes": size}


# ---- reconcile + plan + usage -----------------------------------------------------------------------------------------
def _brands(db: Any, tenant_id: str) -> list[str]:
    with db.scoped(tenant_id) as conn:
        return [r[0] for r in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t ORDER BY brand_id"),
                                           {"t": tenant_id})]


def db_objects(db: Any, tenant_id: str, brand_id: str) -> list[dict[str, Any]]:
    from brain_nexus.media.lifecycle import MediaAssetRegistry

    with db.scoped(tenant_id, brand_id) as conn:  # every one: a record that is left out here would make its object look like nobody's
        rows = conn.execute(text(f"SELECT * FROM ({MediaAssetRegistry._SELECT} WHERE a.tenant_id=:t AND a.brand_id=:b) x WHERE x.backend=:be OR"
                                 " x.storage_object IS NOT NULL ORDER BY x.created_at DESC, x.asset_id"), {"t": tenant_id, "b": brand_id, "be": cs.BACKEND}).mappings().all()
    return [MediaAssetRegistry._view(r) for r in rows]


def reconcile(db: Any, store: Any, tenant_id: str, brand_id: str | None = None) -> dict[str, Any]:
    """Report only (never repairs or deletes): records whose object is missing, objects no record names (orphaned),
    size/version/hash mismatches and purges that left an object behind."""
    brands = [brand_id] if brand_id else _brands(db, tenant_id)
    want: dict[str, dict[str, Any]] = {}
    for b in brands:
        for a in db_objects(db, tenant_id, b):
            o = a.get("storage_object") or {}
            if o.get("public_id"):
                want[o["public_id"]] = {**a, "brand_id": b}
    listing = store.list_remote(tenant_id, brand_id)
    have = {r["public_id"]: r for r in listing["resources"]}
    missing, orphaned, mismatched, purge_incomplete, matched = [], [], [], [], 0
    for pid, a in sorted(want.items()):
        o, r = a["storage_object"], have.get(pid)
        if a["state"] == "PURGED":
            if r is not None:
                purge_incomplete.append({"public_id": pid, "sha256": a["sha256"]})
            continue
        if r is None:
            missing.append({"public_id": pid, "sha256": a["sha256"], "state": a["state"]})
            continue
        why = []
        if r.get("bytes") is not None and int(r["bytes"]) != int(o["bytes"]):
            why.append("bytes")
        if r.get("version") is not None and int(r["version"]) != int(o["version"]):
            why.append("version")
        ctx = r.get("context") or {}
        if ctx.get("bn_sha256") not in (None, a["sha256"]) or not pid.endswith("/" + a["sha256"]):
            why.append("sha256")
        if why:
            mismatched.append({"public_id": pid, "sha256": a["sha256"], "fields": why})
        else:
            matched += 1
    for pid in sorted(set(have) - set(want)):
        orphaned.append({"public_id": pid, "bytes": have[pid].get("bytes")})
    return {"event": "cloudinary-reconcile", "tenant_id": tenant_id, "brand_id": brand_id, "matched": matched, "listed": len(have),
            "missing": missing, "orphaned": orphaned, "mismatched": mismatched, "purge_incomplete": purge_incomplete,
            "listing_truncated": bool(listing.get("truncated")), "repairs_made": 0,
            "network_calls": getattr(store, "network_calls", None)}


def migration_plan(local_store: Any, settings: cs.StoreSettings, tenant_id: str, brand_id: str) -> dict[str, Any]:
    """What a migration of the local assets WOULD upload (no upload, no request); executing it is not implemented."""
    view = cs.CloudinaryIndexView(Path(local_store.root) / "_plan-only", settings)
    items, total = [], 0
    for rec in local_store.list(tenant_id, brand_id):
        rt = cs.resource_type_for(rec.info)
        ok = rec.byte_size <= settings.max_bytes[rt]
        items.append({"sha256": rec.sha256, "bytes": rec.byte_size, "kind": rec.info.kind, "resource_type": rt,
                      "public_id": view.public_id(tenant_id, brand_id, rec.sha256), "within_plan_limit": ok,
                      "synthetic": bool(rec.provenance.synthetic)})
        total += rec.byte_size if ok else 0
    return {"event": "cloudinary-migration-plan", "tenant_id": tenant_id, "brand_id": brand_id, "items": items,
            "bytes_to_upload": total, "uploads_made": 0, "network_calls": 0, "execution": "NOT_IMPLEMENTED"}


def usage_summary(conn: Any, tenant_id: str, brand_id: str) -> dict[str, Any]:
    rows = conn.execute(text(
        "SELECT model_id, kind, count(*), sum(input_units), sum(output_units) FROM staging_usage_records"
        " WHERE tenant_id=:t AND provider_id='cloudinary' AND brand_id=:b GROUP BY model_id, kind"),
        {"t": tenant_id, "b": brand_id}).all()
    agg: dict[tuple[str, str], tuple[int, int | None, int | None]] = {
        (str(r[0]).removeprefix("cloudinary:"), r[1]): (int(r[2]), r[3], r[4]) for r in rows}

    def n(meter: str, *kinds: str) -> int:
        return sum(agg.get((meter, k), (0, None, None))[0] for k in kinds)

    def units(meter: str, idx: int, *kinds: str) -> int | None:
        vals = [agg[(meter, k)][idx] for k in kinds if (meter, k) in agg and agg[(meter, k)][idx] is not None]
        return int(sum(vals)) if vals else None  # None = not reported, never zero

    stored = conn.execute(text(
        "SELECT count(*), sum(o.bytes) FROM media_storage_objects o WHERE o.tenant_id=:t AND o.brand_id=:b AND NOT"
        " EXISTS (SELECT 1 FROM media_asset_events e WHERE e.asset_id = o.asset_id AND e.event = 'PURGED')"),
        {"t": tenant_id, "b": brand_id}).one()
    return {"provider": cs.PROVIDER_ID, "uploads": n("upload", "SETTLED", "RECONCILED"),
            "uploads_uncertain": n("upload", "UNCERTAIN"),
            "uploaded_bytes": units("upload", 2, "SETTLED", "RECONCILED"),
            "deliveries": n("delivery", "SETTLED"), "delivered_bytes": units("delivery", 2, "SETTLED"),
            "client_urls_issued": n("url_issued", "SETTLED"), "purges": n("purge", "SETTLED"),
            "stored_objects": int(stored[0]), "stored_bytes": int(stored[1]) if stored[1] is not None else None,
            "derived_operations": None,  # no transformation is requested by this store (not reported, never zero)
            "price": "PENDING_OWNER", "billing_scope": su.BILLING_SCOPE}


__all__ = ["ACTOR", "DbGovernor", "db_objects", "ingest_usage", "issue_grant", "migration_plan", "purge", "purge_client",
           "reconcile", "release_grant", "storage_identity", "usage_summary"]

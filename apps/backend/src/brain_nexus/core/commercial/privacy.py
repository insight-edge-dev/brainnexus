"""A client's own data: take it along, have it deleted, and see who of the platform looked at it (T43; migration 0065).

Export      the client's administrator gets one file (ZIP) at once: what the client gave, what was made for it and what was
            decided, from a fixed list of tables and columns. ``manifest.json`` names every file with its hash. Secrets, keys,
            what a supplier costs and the inner working of the application are never in it. Every file is named with the state of its
            licence, also one that is not in the ZIP. What the client gave and what was made for it is handed out in every state; material
            of somebody else (``third_party``) only with a cleared licence, because handing it on would be a use of its own.
            The client's library and every collected text go the same way (``core.handing_on``): each is named with its source, its
            licence and the answer to "May AI read it?"; what the platform or another client keeps in its library is not the client's.
Deletion    asked for by the client's administrator, approved by another person (a platform administrator), carried out after
            a waiting period, never while a legal hold exists. ``privacy_rules`` says for every table whether it is erased or why
            it stays. The database function checks all of this again. The result is counted afterwards and kept as proof. It is done
            only when nothing that has to go is left; otherwise the request stays open, names what is left (tables and numbers), and is
            carried out again. What stays by rule is named with its reason and is not "left". The records go first, in one
            transaction that also writes down the folders of the client; the files go last, from that list, so that a hold, a withdrawal
            or a break-off before the records are gone leaves records and files whole, and a later try finds the files that are left.
            Every place that stores files is compared with the records of the client first and named in the result. Nothing begins
            while a place that should hold files shows none; when they are really lost, one person of the platform says so and a second
            one confirms it. Such files are "not found" in the result, never "erased".
Support     every time a platform administrator opened or changed something of the client, from the audit chain.

Nothing here reaches into backups or the systems of a provider; the result says so in plain words.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, _json, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.commercial import invoices, subscriptions
from brain_nexus.core.commercial.common import audit_both, audit_row, client_of, known_client, now_utc, sees_documents, words
from brain_nexus.core.handing_on import OWN, why_not
from brain_nexus.core.notifications import notify
from brain_nexus.core.separation import is_same_person
from brain_nexus.core.taxonomy import node_index, path_label
from brain_nexus.media import rights_records
from brain_nexus.sandbox.api_state import forget_client

MIN_WAIT_DAYS, MAX_WAIT_DAYS = 7, 90
MAX_FILES_BYTES = 500 * 1024 * 1024
STORE_ENV = "BN_MEDIA_STORE_DIR"
# file: (table, columns). Only what is named here ever leaves the application.
EXPORTS: dict[str, tuple[str, str]] = {
    "brands": ("brands", "brand_id, name, status, settings, created_at"),
    "accounts": ("social_accounts", "account_id, brand_id, platform, handle, display_name, status, language, timezone, target_audience,"
                                    " content_categories, approved_formats, instructions, created_at"),
    "team": ("client_team_members", "actor_id, display_name, roles, brand_id, status, created_at"),
    "automations": ("automations", "automation_id, brand_id, name, status, created_at"),
    "automation_versions": ("automation_versions", "automation_id, version, definition, state, created_at, approved_at"),
    "content": ("content_index", "content_id, brand_id, platform, format, title, topic, language, status, created_at, scheduled_at"),
    "content_texts": ("brain_executions", "execution_id, brand_id, created_at, result->'state'->'title' AS title, result->'state'->'script'"
                                          " AS script, result->'state'->'package' AS package"),
    "content_feedback": ("content_revisions", "content_id, brand_id, kind, feedback, created_at"),
    "content_requests": ("client_content_requests", "request_id, brand_id, topic, details, format, language, wanted_by, state, decision_note, created_at"),
    "content_plans": ("content_strategies", "strategy_id, brand_id, version, status, payload, valid_from, valid_to, created_at"),
    "calendar": ("content_calendar_entries", "entry_id, brand_id, platform, planned_date, slot_local, timezone, topic, angle, category, format,"
                                             " status, language, created_at"),
    "pronunciations": ("voice_pronunciations", "brand_id, language, written, spoken, created_at, retired_at"),
    "memory": ("memory_items", "item_id, brand_id, kind, title, content, tags, status, created_at"),
    "memory_texts": ("memory_chunks", "chunk_id, brand_id, content, source_kind, source_ref, approval_state, tags, created_at"),
    "knowledge": ("client_intelligence_items", "item_id, entry_id, entry_version, source_id, external_ref, title, content, source_label, permission_basis, ai_use, ai_use_at, published_at, collected_at, review_state,"
                                               " status, created_at, coalesce(expires_at <= now(), false) OR status = 'revoked' AS over"),
    "library": ("knowledge_entries", "entry_id, brand_id, node_id, kind, purpose, title, description, tags, owner, trust, permission_basis, source_url, valid_from,"
                                     " valid_until, status, current_version, synthetic, ai_use, ai_use_by, ai_use_at, ai_use_note, created_at, updated_at, ended_at,"
                                     " end_reason, coalesce(valid_until <= now(), false) AS over"),
    "library_versions": ("knowledge_entry_versions", "entry_id, brand_id, version, filename, media_type, byte_size, sha256, truncated, status, review_state, reviewed_at,"
                                                     " review_note, note, created_at, jsonb_path_query_array(sections, '$[*].item_id') AS passages,"
                                                     " original IS NOT NULL AS original_kept"),
    "knowledge_sources": ("knowledge_sources", "source_id, name, source_type, url, permission_basis, ai_use, ai_use_at, status, created_at"),
    "knowledge_documents": ("knowledge_documents", "document_id, filename, media_type, byte_size, sha256, created_at"),
    "research_sources": ("research_sources", "source_id, brand_id, source_type, name, url, permission_basis, ai_use, ai_use_at, status, created_at"),
    "research": ("research_items", "item_id, brand_id, source_id, competitor_id, item_type, title, content, url, ai_use, ai_use_at, published_at, tags, created_at"),
    "competitors": ("competitors", "competitor_id, brand_id, name, display_name, description, category, website_url, tags, created_at"),
    "briefs": ("intelligence_briefs", "brief_id, brand_id, title, summary, sections, status, created_at"),
    "trends": ("trend_signals", "signal_id, brand_id, title, description, status, created_at"),
    "media": ("media_assets", "asset_id, brand_id, sha256, mime_type, kind, byte_size, width, height, duration_ms, label, source, license_status,"
                              " rights_status, synthetic, asset_role, expires_at, created_at"),
    "approvals": ("approvals", "approval_id, brand_id, subject_ref, decision, decision_note, synthetic, created_at, decided_at"),
    "publications": ("publication_jobs", "job_id, brand_id, platform, account_id, format, content, state, platform_ref, synthetic, created_at"),
    "channel_figures": ("youtube_analytics_snapshots", "snapshot_id, brand_id, level, video_id, period_start, period_end, metrics, created_at"),
    "notifications": ("client_notifications", "brand_id, severity, title, detail, created_at"),
    "credits": ("credit_ledger_entries", "kind, available_delta, reserved_delta, consumed_delta, reason, created_at"),
}
NO_ORIGINAL = "no original is kept: it was read from an address, refused or deleted"
JOINED = ("knowledge", "library", "library_versions", "memory_texts", "research", "research_sources", "knowledge_sources")  # texts before their sources
_PRIVATE = re.compile(r"token|secret|credential|password|cookie|api_?key|embedding|cost|microcredit|spend|estimate|budget|provider|"
                      r"model_id|prompt|storage_key|signed_url", re.I)
NOT_REACHED = ("Backups made before: they end with their own retention period. After a backup is restored, this deletion must be carried out"
               " again.", "Copies that a provider keeps under its own terms: ask the provider.",
               "What was already published on a channel: remove it there.")
NOT_FINISHED, FILES_LISTED = "privacy.deletion_not_finished", "privacy.deletion_files_listed"
ELSEWHERE_ERASED = "privacy.managed_files_erased"  # Mission 47: what the managed media store of a server gave back, before the records went
LOSS_STATED, LOSS_CONFIRMED = "privacy.files_lost_stated", "privacy.files_lost_confirmed"
CAME_BACK_LATER = ("Files that two people said are lost: when their storage comes back after this deletion was finished, they are still on it and nothing looks"
                   " for them. Delete them there by hand.")
MARKER = ".bn-storage"  # in the root of each place, with an id: this is the storage that was looked at, and not an empty folder in its stead
NOT_REACHED_NOW = "FILES_NOT_REACHED"
MADE = "(objective->>'kind' = 'production_run_b9c' AND jsonb_typeof(result->'state'->'pass') = 'object')"  # a run that wrote into its folder
PLACES = {"media": "media files", "voice": "list of the recorded voices", "voice_old": "older list of the recorded voices", "runs": "folders of production runs",
          "paid": "files that suppliers were paid for"}
PAID_FOR = ("image", "speech", "video", "video_agent")  # orders that are answered with files
NOT_MATCHED = "FILES_NOT_MATCHED"
NAMED = 200  # so many single files that were not found are named by their hash; the number is always the whole
READS = {"platform.client.viewed": "opened the page of your organization", "platform.client_page.read": "read a page of your organization",
         "platform.media_library.read": "looked at your files", "platform.executions.viewed": "looked at how a piece was made",
         "platform.taxonomy.client_viewed": "looked at your topics", "platform.taxonomy.brand_viewed": "looked at the topics of a brand",
         "commercial.costs_viewed": "looked at the orders made for you", "platform.content.media_accessed": "opened a file of a piece",
         "client.knowledge.asked": "asked your knowledge a question"}
READING = ("viewed", "read", "listed", "media_accessed", r"knowledge\.asked")  # how the record of a mere look ends


def _clean(v: Any) -> Any:
    """Keys that name a secret, a supplier or its cost never leave, at any depth."""
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items() if not _PRIVATE.search(str(k))}
    return [_clean(x) for x in v] if isinstance(v, list) else v


def _room(files: dict[str, Any]) -> int:
    """What still fits into one export: pictures, films and the files of the library share it."""
    return MAX_FILES_BYTES - sum(f["bytes"] for name, f in files.items() if name.startswith("files/"))


def _tree(root: str | Path | None, *parts: str) -> Path | None:
    """A folder below ``root``, or nothing when a name could lead out of it."""
    if not root:
        return None
    base = Path(root).resolve()
    p = base.joinpath(*parts).resolve()
    return p if p != base and base in p.parents and p.exists() else None


def _root(place: str) -> str | Path | None:
    """Where files of clients lie on this server: the media, the voices, the runs of the production."""
    if place == "media":
        return os.environ.get(STORE_ENV)
    if place in ("voice", "voice_old"):
        from brain_nexus.media.voice_tasks import VoiceCache

        return VoiceCache().root if place == "voice" else VoiceCache().older
    if place == "paid":
        from brain_nexus.connectors.provider_setup import paid_files_dir

        return paid_files_dir()
    from brain_nexus.agents.central_brain.production_b9c import runs_dir

    return runs_dir()


def _reached(place: str) -> bool:
    return bool(root := _root(place)) and Path(root).is_dir()


def _marker(place: str, *, make: bool = False) -> str | None:
    """The id that this storage carries. No deletion of a client removes it. ``make`` only where files of a client were really found."""
    try:
        if not _reached(place):
            return None
        file = Path(str(_root(place))) / MARKER
        if make and not (file.is_file() and file.read_text(encoding="ascii").strip()):
            file.write_text(uuid.uuid4().hex, encoding="ascii")
        return file.read_text(encoding="ascii").strip() or None if file.is_file() else None
    except (OSError, UnicodeDecodeError):  # it cannot be read or written now: then nothing can be erased there either
        return None


def _stored(tenant: str, files: list[tuple[str, str, int]]) -> tuple[int, int, list[str]]:
    """How many of these files are there with their content, their bytes, and the hashes of the others."""
    from brain_nexus.media.store import LocalAssetStore

    if not _reached("media"):
        return 0, 0, sorted(sha for _brand, sha, _size in files)
    store = LocalAssetStore(str(_root("media")))
    there = [store.content_there(tenant, brand, sha) for brand, sha, _size in files]
    return sum(there), sum(f[2] for f, ok in zip(files, there, strict=True) if ok), sorted(f[1] for f, ok in zip(files, there, strict=True) if not ok)


def _files_in(folder: Path | None) -> int:
    if folder is not None and folder.is_file():
        return 1
    return sum(1 for f in folder.rglob("*") if f.is_file()) if folder is not None and folder.exists() else 0


def _sums(folders: list[dict[str, Any]], *, now: bool = False) -> dict[str, int]:
    """Files of each place: as they were written down, or those that are there now."""
    out: dict[str, int] = {}
    for f in folders:
        n = _files_in(_tree(_root(f["place"]), f["name"])) if now else int(f["files"])
        out[f["place"]] = out.get(f["place"], 0) + n
    return out


def _columns(conn: Connection, table: str) -> set[str]:
    return set(conn.execute(text("SELECT attname FROM pg_attribute WHERE attrelid=to_regclass(:t) AND attnum > 0 AND NOT attisdropped"), {"t": table}).scalars())


def deletion_begun(conn: Connection, tenant: str) -> bool:
    """The records of this client were erased, or are being erased: nothing of it is taken in from elsewhere any more."""
    return bool(conn.execute(text("SELECT EXISTS (SELECT 1 FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type' = :e)"),
                             {"t": tenant, "e": FILES_LISTED}).scalar_one())


def _managed_store(db: Any) -> Any:
    """The managed media store of a server while its switch is on and this program holds the keys; else None (media on this disk only)."""
    from brain_nexus.media import cloudinary_store
    from brain_nexus.media.media_jobs import job_store
    from brain_nexus.media.store import MediaStoreError

    if (os.environ.get("BN_MEDIA_STORE_BACKEND") or "").strip().lower() != "cloudinary" or not cloudinary_store.on_server():
        return None
    try:
        store = job_store(db=db)
    except (MediaStoreError, ValueError):
        return None
    return store if isinstance(getattr(store, "managed", None), cloudinary_store.CloudinaryAssetStore) else None


class Privacy:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.clients = db, settings, ClientStore(db, settings)

    @staticmethod
    def _admin(p: Principal) -> str:
        t = client_of(p)
        if not sees_documents(p):
            raise ClientError(403, "CLIENT_ADMIN_REQUIRED", "only the administrator of the client decides about its data")
        return t

    def _brands(self, tenant: str) -> list[str]:
        with self.db.scoped(tenant) as conn:
            return list(conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t ORDER BY brand_id"), {"t": tenant}).scalars())

    def _rows(self, tenant: str, brands: list[str], table: str, what: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        with self.db.scoped(tenant) as conn:
            by_brand = "brand_id" in _columns(conn, table)
        for b in [None, *brands] if by_brand else [None]:
            cond = "true" if not by_brand else "brand_id=:b" if b else "(brand_id IS NULL OR brand_id <> ALL(:all))"
            with self.db.scoped(tenant, b) as conn:
                out += [dict(r) for r in conn.execute(text(f"SELECT {what} FROM {table} WHERE tenant_id=:t AND {cond}"),
                                                      {"t": tenant, "b": b, "all": brands}).mappings()]
        return out

    # ---- the client --------------------------------------------------------------------------------------------------------
    def mine(self, p: Principal) -> dict[str, Any]:
        t = self._admin(p)
        with self.db.scoped(t) as conn:
            return {**self._state(conn, t, client=True), "rules": self._rules(conn), "waiting_days": [MIN_WAIT_DAYS, MAX_WAIT_DAYS],
                    "not_reached": list(NOT_REACHED)}

    @staticmethod
    def _rules(conn: Connection) -> list[dict[str, Any]]:
        return [dict(r) for r in conn.execute(text(
            "SELECT rule, what FROM privacy_rules WHERE what NOT LIKE 'belongs to the platform%' GROUP BY rule, what ORDER BY rule, what")).mappings()]

    @staticmethod
    def _held(conn: Connection, tenant: str) -> list[dict[str, Any]]:
        return [row(r) for r in conn.execute(text(
            "SELECT entry_id, reason, person_name, recorded_at FROM legal_holds h WHERE tenant_id=:t AND kind='PLACED' AND NOT EXISTS (SELECT 1"
            " FROM legal_holds x WHERE x.lifts=h.entry_id) ORDER BY recorded_at"), {"t": tenant}).mappings()]

    def _state(self, conn: Connection, tenant: str, *, client: bool) -> dict[str, Any]:
        items = [row(r) for r in conn.execute(text(
            "SELECT request_id, kind, state, reason, requested_by, requested_at, decided_at, decision_reason, not_before, keep_records_until AS records_kept_to, result,"
            " done_at FROM privacy_requests WHERE tenant_id=:t ORDER BY requested_at DESC LIMIT 100"), {"t": tenant}).mappings()]
        tried = {r[0]: r[1] for r in conn.execute(text(  # the last try of a deletion that is not finished
            "SELECT DISTINCT ON (event->'detail'->>'request') event->'detail'->>'request', event->'detail' FROM audit_log WHERE tenant_id=:t AND"
            " event->'envelope'->>'event_type' = :e ORDER BY 1, chain_index DESC"), {"t": tenant, "e": NOT_FINISHED})}
        for i in items:
            if i["kind"] == "DELETION" and i["result"] is None and i["request_id"] in tried:
                i["result"] = tried[i["request_id"]]
            if client and i["result"]:  # who of the platform said that files are lost stays with the platform
                i["result"] = {k: v for k, v in i["result"].items() if k not in ("loss", "erased_in", "lost_in", "files_not_matched")}
        held = self._held(conn, tenant)
        return {"requests": items, "on_hold": bool(held), "holds": [] if client else held}

    def _tried(self, conn: Connection, tenant: str, request_id: str) -> dict[str, Any]:
        """What the tries of an unfinished deletion did so far; empty when it has not begun."""
        return next((r["result"] or {} for r in self._state(conn, tenant, client=False)["requests"] if r["request_id"] == request_id), {})

    def export(self, p: Principal, *, with_files: bool) -> tuple[BinaryIO, dict[str, Any]]:
        """The file and its manifest. The file is not kept; its hash and what was in it are."""
        t = self._admin(p)
        brands, files, counts = self._brands(t), {}, {}
        out: BinaryIO = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)  # type: ignore[assignment]  # noqa: SIM115 - the answer closes it
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            def add(name: str, data: bytes) -> None:
                z.writestr(name, data)
                files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}

            def read(name: str) -> list[dict[str, Any]]:
                return [_clean(row(r)) for r in self._rows(t, brands, *EXPORTS[name])]

            media: list[dict[str, Any]] = []
            joined = {name: read(name) for name in JOINED}
            unread = self._library(z, t, joined, files, with_files=with_files)
            unread_texts = self._texts(joined)
            for name in EXPORTS:
                rows = joined.pop(name) if name in joined else read(name)
                if name == "content_texts":
                    rows = [r for r in rows if r["title"] or r["script"] or r["package"]]
                if name == "media":
                    media = rows
                counts[name] = len(rows)
                if name != "media":
                    add(f"data/{name}.json", json.dumps(rows, ensure_ascii=False, indent=1, default=str).encode())
            with self.db.scoped(t) as conn:
                docs = {"documents": invoices.of_client(conn, t, client=True),
                        "subscription": subscriptions.view_of(conn, t, subscriptions.advance(conn, t), client=True)}
            add("data/plan_and_documents.json", json.dumps(docs, ensure_ascii=False, indent=1, default=str).encode())
            for b in {x["brand_id"] for x in media}:  # as it is today: a later clearance, a revocation and an end all count
                with self.db.scoped(t, b) as conn:
                    for x in media:
                        if x["brand_id"] == b:
                            now = rights_records.effective(conn, t, b, x["sha256"])
                            x["licence_today"] = {"cleared": now["status"] == "CLEARED", "for": now["uses"], "until": now["expires_at"], "why_not": now["reasons"]}
            if with_files:
                left_out = self._media_files(z, t, media, files)
            else:
                left_out = {"files": len(media), "why": "files were not asked for"}
                for x in media:
                    x |= {"file": None, "why_not_included": "files were not asked for"}
            add("data/media.json", json.dumps(media, ensure_ascii=False, indent=1, default=str).encode())
            unclear = [{k: x[k] for k in ("asset_id", "file", "label", "source", "license_status", "licence_today", "why_not_included")}
                       for x in media if not x["licence_today"]["cleared"]]
            manifest = {"client": t, "made_at": now_utc().isoformat(), "rows": counts, "files": files, "media_not_included": left_out,
                        "files_without_a_cleared_licence": unclear, "library_not_included": unread, "texts_not_included": unread_texts,
                        "never_included": "keys and secrets, what a supplier costs, how the application works inside, other clients, the platform's own library"}
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        out.seek(0)
        h = hashlib.sha256()
        while part := out.read(1 << 20):
            h.update(part)
        size = out.tell()
        out.seek(0)
        proof = {"sha256": h.hexdigest(), "bytes": size, "rows": counts, "files": len(files), "media_not_included": left_out["files"],
                 "library_not_included": len(unread), "texts_not_included": len(unread_texts)}
        with self.db.scoped(t) as conn:
            rid = conn.execute(text(
                "INSERT INTO privacy_requests (tenant_id, kind, state, reason, requested_by, result, done_by, done_at) VALUES (:t, 'EXPORT', 'done',"
                " 'the client took its data along', :a, CAST(:r AS jsonb), :a, clock_timestamp()) RETURNING request_id"),
                {"t": t, "a": p.actor_id, "r": _json(proof)}).scalar_one()
            audit_both(conn, self.settings, t, p.actor_id, "privacy.exported", f"privacy:{rid}", {k: proof[k] for k in ("sha256", "bytes", "files")})
        return out, proof

    def _library(self, z: zipfile.ZipFile, tenant: str, data: dict[str, list[dict[str, Any]]], files: dict[str, Any], *, with_files: bool) -> list[dict[str, Any]]:
        """Joins entries, versions, passages and original files; returns the versions whose words or file are not handed out, with the reason."""
        with self.db.scoped(tenant) as conn:
            index = node_index(conn)
            changed = {(r.entry, r.what): r.at for r in conn.execute(text(  # when the licence of an entry, or its date, was changed last
                "SELECT event->'detail'->>'entry_id' AS entry, what, max(created_at) AS at FROM audit_log,"
                " jsonb_array_elements_text(CASE jsonb_typeof(event->'detail'->'changed') WHEN 'array' THEN event->'detail'->'changed' ELSE '[]' END) what"
                " WHERE tenant_id=:t AND event->'envelope'->>'event_type' = 'client.knowledge.entry_edited' AND what IN ('permission_basis', 'valid_until')"
                " AND NOT (what = 'permission_basis' AND coalesce(event->'detail'->'licence' <@ CAST(:own AS jsonb), false)) GROUP BY 1, 2"),
                {"t": tenant, "own": json.dumps(OWN)})}  # from one word for "our own" to the other is no change
        entries = {e["entry_id"]: e for e in data["library"]}
        for e in entries.values():
            node, e["over"] = e.pop("node_id"), bool(e["over"])
            e["subject"] = path_label(index, node) if node in index else None
        handed: set[str] = set()
        out: list[dict[str, Any]] = []
        data["library_versions"] = sorted((v for v in data["library_versions"] if v["entry_id"] in entries), key=lambda v: (v["entry_id"], v["version"]))
        for v in data["library_versions"]:
            e, kept, at = entries[v["entry_id"]], v.pop("original_kept"), v["reviewed_at"]
            approved = v["review_state"] == "approved"
            later = [when for what in ("permission_basis", *(() if e["permission_basis"] in OWN else ("valid_until",)))
                     if (when := changed.get((v["entry_id"], what))) and not (approved and when < datetime.fromisoformat(at))]
            why = why_not(e["permission_basis"], approved=approved, over=e["over"], changed=bool(later))
            v |= {"file": None, "why_not_included": why}
            if why is None:
                handed |= set(v["passages"])
                v["why_not_included"] = self._library_file(z, tenant, v, files, with_files=with_files) if kept else NO_ORIGINAL
            if v["file"] is None and (why or with_files):
                out.append({"entry_id": v["entry_id"], "version": v["version"], "title": e["title"], "permission_basis": e["permission_basis"],
                            "words_included": why is None, "why": v["why_not_included"]})
        for k in data["knowledge"]:  # the passages of a version follow it; a later approved version may hold the same passage
            own = entries.get(k["entry_id"], {}).get("permission_basis") in OWN and (k["entry_id"], "permission_basis") not in changed
            if k["entry_id"] and k["item_id"] not in handed and not own:
                k |= {"content": None, "why_not_included": "see the version of this entry in library_versions.json"}
        for e in entries.values():
            e.pop("over")
        return out

    @staticmethod
    def _texts(data: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
        """Takes the words out of collected texts that may not be handed on, and names them with their source and the reason."""
        sources = {s["source_id"]: s for name in ("knowledge_sources", "research_sources") for s in data[name]}
        out: list[dict[str, Any]] = []

        def hold(name: str, key: str, x: dict[str, Any], why: str | None, *, title: str | None, basis: str | None, address: str | None, source: str | None) -> None:
            if why:
                x |= {"content": None, "why_not_included": why}
                out.append({"file": f"data/{name}.json", "id": x[key], "title": title, "source": source, "address": address, "permission_basis": basis, "why": why})

        for k in data["knowledge"]:
            over, s = k.pop("over"), sources.get(k["source_id"]) or {}
            if not k["entry_id"]:
                hold("knowledge", "item_id", k, why_not(k["permission_basis"], approved=k["review_state"] == "approved", over=over), title=k["title"],
                     basis=k["permission_basis"], address=k["external_ref"] or s.get("url"), source=k["source_label"])
        research: dict[str, tuple[str | None, dict[str, Any]]] = {}
        for x in data["research"]:
            s = sources.get(x["source_id"]) or {}
            own_words = not (x["source_id"] or x["url"] or x["competitor_id"])  # typed by a person of the client, from nowhere else
            why = None if own_words else why_not(s.get("permission_basis"))
            named = {"title": x["title"], "basis": s.get("permission_basis"), "address": x["url"] or s.get("url"), "source": s.get("name")}
            research[f"research_item:{x['item_id']}"] = why, named
            hold("research", "item_id", x, why, **named)
        unknown = why_not(None), {"title": None, "basis": None, "address": None, "source": None}
        for m in data["memory_texts"]:
            if m["source_kind"] == "research":  # taken from a research text, with its words
                why, named = research.get(m["source_ref"], unknown)
                hold("memory_texts", "chunk_id", m, why, **named)
        return out

    def _library_file(self, z: zipfile.ZipFile, tenant: str, v: dict[str, Any], files: dict[str, Any], *, with_files: bool) -> str | None:
        """Puts the original of one version into the ZIP; the answer is why not."""
        if not with_files:
            return "files were not asked for"
        if int(v["byte_size"]) > _room(files):
            return "over the size of one export"
        with self.db.scoped(tenant, v["brand_id"]) as conn:
            original = conn.execute(text("SELECT original FROM knowledge_entry_versions WHERE tenant_id=:t AND entry_id=CAST(:e AS uuid) AND version=:v"),
                                    {"t": tenant, "e": v["entry_id"], "v": v["version"]}).scalar()
        if original is None:  # deleted while this file was made
            return NO_ORIGINAL
        end = re.fullmatch(r".*\.([A-Za-z0-9]{1,8})", v["filename"] or "")
        v["file"] = f"files/library/{v['entry_id']}/version-{v['version']}.{end[1].lower() if end else 'txt'}"
        z.writestr(v["file"], bytes(original))
        files[v["file"]] = {"sha256": hashlib.sha256(original).hexdigest(), "bytes": len(original)}
        return None

    @staticmethod
    def _media_files(z: zipfile.ZipFile, tenant: str, media: list[dict[str, Any]], files: dict[str, Any]) -> dict[str, Any]:
        from brain_nexus.media.store import AssetNotFound, LocalAssetStore, MediaStoreError

        root, missing, too_much, held, room = os.environ.get(STORE_ENV), 0, 0, 0, _room(files)
        store = LocalAssetStore(root) if root else None
        for m in media:
            m |= {"file": None, "why_not_included": None}
            if m["source"] == "third_party" and not m["licence_today"]["cleared"]:
                held += 1
                m["why_not_included"] = "material of somebody else without a cleared licence"
                continue
            size = int(m["byte_size"] or 0)
            if size > room:
                too_much += 1
                m["why_not_included"] = "over the size of one export"
                continue
            try:
                if store is None:
                    raise AssetNotFound("no store")
                data = store.get(tenant, m["brand_id"], m["sha256"])
            except (LookupError, RuntimeError, ValueError, OSError, MediaStoreError):
                missing += 1
                m["why_not_included"] = "not on this server"
                continue
            room -= len(data)
            name = f"files/{m['brand_id']}/{m['sha256'][:24]}.{(m['mime_type'] or 'application/bin').split('/')[-1].split('+')[0]}"
            m["file"] = name
            if name in files:
                continue
            z.writestr(zipfile.ZipInfo(name), data)  # pictures and films are packed already
            files[name] = {"sha256": m["sha256"], "bytes": len(data)}
        return {"files": missing + too_much + held,
                "why": f"{missing} not on this server, {too_much} over the size of one export, {held} of somebody else without a cleared licence"}

    def ask_deletion(self, p: Principal, reason: str) -> dict[str, Any]:
        t, why = self._admin(p), words(reason, "reason", 5)
        with self.db.scoped(t) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"bn-privacy:{t}"})
            if conn.execute(text("SELECT 1 FROM privacy_requests WHERE tenant_id=:t AND kind='DELETION' AND state IN ('requested', 'approved')"), {"t": t}).first():
                raise ClientError(409, "REQUEST_EXISTS", "a request to delete waits already")
            rid = conn.execute(text("INSERT INTO privacy_requests (tenant_id, kind, state, reason, requested_by) VALUES (:t, 'DELETION', 'requested',"
                                    " :w, :a) RETURNING request_id"), {"t": t, "w": why, "a": p.actor_id}).scalar_one()
            audit_both(conn, self.settings, t, p.actor_id, "privacy.deletion_requested", f"privacy:{rid}", {"reason": why})
            claim(conn, operator_tenant(), platform=True)
            notify(conn, operator_tenant(), "privacy.deletion_requested", "critical", "A client asks for the deletion of its data",
                   "Decide about it under Client data.", "privacy_request", str(rid), dedup_key=f"privacy:{rid}")
        return self.mine(p)

    def _change(self, conn: Connection, p: Principal, tenant: str, request_id: str, event: str, states: tuple[str, ...], detail: dict[str, Any],
                **new: Any) -> dict[str, Any]:
        r = conn.execute(text("SELECT * FROM privacy_requests WHERE tenant_id=:t AND request_id::text=:r AND kind='DELETION' FOR UPDATE"),
                         {"t": tenant, "r": request_id}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "there is no such request")
        if r["state"] not in states:
            raise ClientError(409, "INVALID_TRANSITION", f"this request is {r['state']} already")
        if new.get("state") in ("approved", "refused") and is_same_person(conn, tenant, p, r["requested_by"]):
            raise ClientError(403, "SELF_APPROVAL", "somebody else than the person who asked must decide")
        conn.execute(text(f"UPDATE privacy_requests SET {', '.join(f'{k}=:{k}' for k in new)} WHERE request_id=:_r"), {**new, "_r": r["request_id"]})
        audit_both(conn, self.settings, tenant, p.actor_id, f"privacy.{event}", f"privacy:{request_id}", detail)
        return dict(r)

    def withdraw(self, p: Principal, request_id: str) -> dict[str, Any]:
        t = self._admin(p)
        with self.db.scoped(t) as conn:
            self._change(conn, p, t, request_id, "deletion_withdrawn", ("requested", "approved"), {}, state="withdrawn")
            if self._tried(conn, t, request_id):  # records are gone already; taken back now, the rest would lie there for good
                raise ClientError(409, "ALREADY_BEGUN", "the deletion has begun already and cannot be taken back")
        return self.mine(p)

    def support_log(self, p: Principal, *, limit: int = 100) -> dict[str, Any]:
        """Who of the platform opened or changed something of this client. The operator's chain holds every such event. The last ``limit``
        changes and the last ``limit`` looks: many looks never push a change out of the list."""
        t = self._admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            got = conn.execute(text(
                "SELECT what, created_at, reason FROM (SELECT *, row_number() OVER (PARTITION BY what ~ :looks ORDER BY chain_index DESC) AS nth FROM (SELECT"
                " event->'envelope'->>'event_type' AS what, created_at, event->'detail'->>'reason' AS reason, chain_index FROM audit_log WHERE tenant_id=:o AND"
                " event->'detail'->>'client' = :t) e) x WHERE nth <= :n ORDER BY chain_index DESC"),
                {"o": operator_tenant(), "t": t, "n": limit, "looks": f"({'|'.join(READING)})$"}).all()
        items = [{"at": row({"x": r.created_at})["x"], "read_only": re.search(f"({'|'.join(READING)})$", r.what) is not None,
                  "what": READS.get(r.what) or " ".join(r.what.split(".")[-2:]).replace("_", " "), "reason": (r.reason or None)} for r in got]
        return {"items": items, "limit": limit}

    # ---- the platform administrator --------------------------------------------------------------------------------------------
    def overview(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        items = []
        for t in self.clients.tenant_ids():
            with self.db.scoped(t) as conn:
                c = conn.execute(text("SELECT coalesce(display_name, name) AS name, status FROM tenants WHERE tenant_id=:t"), {"t": t}).one()
                items.append({"tenant_id": t, "name": c.name, "client_status": c.status, **self._state(conn, t, client=False)})
        with self.db.scoped(operator_tenant()) as conn:
            return {"items": items, "rules": self._rules(conn), "waiting_days": [MIN_WAIT_DAYS, MAX_WAIT_DAYS], "not_reached": list(NOT_REACHED)}

    def decide(self, p: Principal, tenant: str, request_id: str, b: dict[str, Any]) -> dict[str, Any]:
        """``records_kept_to``: how long the records that stay are kept; it comes from the owner, nothing is assumed."""
        require_platform_admin(p)
        why, keep = words(b["reason"], "reason", 5), b.get("records_kept_to")
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            if b["approve"]:
                if isinstance(keep, date) and keep < now_utc().date():
                    raise ClientError(422, "VALIDATION_FAILED", "the end of keeping the records lies in the past")
                until = now_utc() + timedelta(days=int(b["waiting_days"]))
                self._change(conn, p, tenant, request_id, "deletion_approved", ("requested",), {"reason": why, "not_before": until.isoformat()},
                             state="approved", decided_by=p.actor_id, decided_at=now_utc(), decision_reason=why, not_before=until, keep_records_until=keep)
            else:
                self._change(conn, p, tenant, request_id, "deletion_refused", ("requested",), {"reason": why}, state="refused", decided_by=p.actor_id,
                             decided_at=now_utc(), decision_reason=why)
            notify(conn, tenant, "privacy.decided", "warning", "Your request to delete your data was " + ("approved" if b["approve"] else "refused"),
                   why, "privacy_request", request_id, dedup_key=f"privacy-decided:{request_id}")
        return self.overview(p)

    def hold(self, p: Principal, tenant: str, b: dict[str, Any]) -> dict[str, Any]:
        """Place a legal hold, or lift one (``lifts``). While one exists nothing of the client is erased."""
        require_platform_admin(p)
        name, why, lifts = words(b["person_name"], "name", 3, 120), words(b["reason"], "reason", 5), b.get("lifts")
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"bn-privacy:{tenant}"})
            if lifts is None and conn.execute(text("SELECT 1 FROM privacy_requests WHERE tenant_id=:t AND kind='DELETION' AND state='done'"), {"t": tenant}).first():
                raise ClientError(409, "NOTHING_TO_HOLD", "everything of this client is erased already; nothing is left to hold")
            if lifts is not None and lifts not in {str(h["entry_id"]) for h in self._held(conn, tenant)}:
                raise ClientError(409, "NO_SUCH_HOLD", "this hold does not exist or was lifted already")
            eid = conn.execute(text("INSERT INTO legal_holds (tenant_id, kind, lifts, reason, person_name, recorded_by) VALUES (:t, :k,"
                                    " CAST(:l AS uuid), :w, :n, :a) RETURNING entry_id"),
                               {"t": tenant, "k": "LIFTED" if lifts else "PLACED", "l": lifts, "w": why, "n": name, "a": p.actor_id}).scalar_one()
            audit_both(conn, self.settings, tenant, p.actor_id, "privacy.hold_lifted" if lifts else "privacy.hold_placed", f"hold:{eid}",
                       {"reason": why, "person": name})
        return self.overview(p)

    def _plan(self, tenant: str, request_id: str) -> dict[str, Any]:
        """What a deletion would do, counted now."""
        brands = self._brands(tenant)
        with self.db.scoped(tenant) as conn:
            rules = {r[0]: r[1] for r in conn.execute(text("SELECT table_name, rule FROM privacy_rules"))}
            tables = [r[0] for r in conn.execute(text(
                "SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='tenant_id' AND NOT a.attisdropped WHERE"
                " c.relkind='r' AND c.relnamespace='public'::regnamespace ORDER BY 1"))]
            needs: dict[str, set[str]] = {t: set() for t in tables}
            for child, parent in conn.execute(text("SELECT conrelid::regclass::text, confrelid::regclass::text FROM pg_constraint WHERE contype='f'")):
                if parent in needs and child in needs and child != parent:
                    needs[parent].add(child)
            rid = conn.execute(text("SELECT request_id FROM privacy_requests WHERE tenant_id=:t AND request_id::text=:r AND kind='DELETION'"),
                               {"t": tenant, "r": request_id}).scalar()
            if rid is None:
                raise ClientError(404, "NOT_FOUND", "there is no such request")
            order: list[str] = []
            todo = [t for t in tables if rules.get(t) == "ERASE"]
            while todo:  # a table goes when nothing that is still to be erased points at it
                free = [t for t in todo if not (needs[t] & set(todo))] or todo[:1]
                order += free
                todo = [t for t in todo if t not in free]
            rows = {t: self._erase(conn, rid, t, count=True)["rows"] for t in order}
            # FORCE ROW LEVEL SECURITY binds the owner too: without its policies (0118) a table would erase nothing and say nothing
            closed = conn.execute(text("SELECT c.relname FROM pg_class c WHERE c.relnamespace='public'::regnamespace AND c.relname = ANY(:t) AND c.relrowsecurity"
                                       " AND 2 <> (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid AND p.polname IN ('privacy_erase_sees',"
                                       " 'privacy_erase_takes')) ORDER BY 1"), {"t": order}).scalars().all()
            bare = conn.execute(text("SELECT c.relname FROM pg_class c WHERE c.relnamespace='public'::regnamespace AND c.relkind IN ('r', 'p') AND c.relname = ANY(:t)"),
                                {"t": [t for t, r in rules.items() if r == "ERASE" and t not in tables]}).scalars().all()  # to be erased, but no client in its rows
            folders = self._folders(conn, tenant, brands, str(rid))
            begun = bool(self._tried(conn, tenant, str(rid)))
            without = [t for t in tables if t not in rules]
            readable = set(conn.execute(text("SELECT t FROM unnest(CAST(:t AS text[])) AS t WHERE has_table_privilege(to_regclass(t), 'SELECT')"), {"t": without}).scalars())
            elsewhere = 0
            here: list[tuple[str, str, int]] = []
        for b in brands:
            with self.db.scoped(tenant, b) as conn:
                here += [(b, sha, int(size or 0)) for sha, size in conn.execute(text(
                    "SELECT sha256, byte_size FROM media_assets a WHERE tenant_id=:t AND brand_id=:b AND backend = 'local' AND coalesce((SELECT e.state_after FROM"
                    " media_asset_events e WHERE e.asset_id=a.asset_id ORDER BY e.created_at DESC, e.event_id DESC LIMIT 1), '') <> 'PURGED'"), {"t": tenant, "b": b})]
                elsewhere += conn.execute(text(
                    "SELECT count(*) FROM media_assets a WHERE tenant_id=:t AND brand_id=:b AND (backend <> 'local' OR EXISTS (SELECT 1 FROM"
                    " media_storage_objects o WHERE o.asset_id=a.asset_id)) AND coalesce((SELECT e.state_after FROM media_asset_events e WHERE"
                    " e.asset_id=a.asset_id ORDER BY e.created_at DESC, e.event_id DESC LIMIT 1), '') <> 'PURGED'"), {"t": tenant, "b": b}).scalar_one()
                elsewhere += conn.execute(text(  # sent, and nobody knows whether it arrived
                    "SELECT count(*) FROM media_upload_tasks k WHERE k.tenant_id=:t AND k.brand_id=:b AND k.state='UNCERTAIN' AND NOT EXISTS (SELECT 1 FROM"
                    " media_assets a JOIN media_storage_objects o ON o.asset_id=a.asset_id WHERE a.tenant_id=k.tenant_id AND a.brand_id=k.brand_id AND"
                    " a.sha256=k.sha256)"), {"t": tenant, "b": b}).scalar_one()
        with self.db.scoped(tenant) as conn:
            places = self._places(conn, tenant, brands, str(rid), here)
            missing = self._away(conn, tenant, str(rid)) if begun else [m for m in places if not m["found"]]
            loss = self._loss(conn, tenant, str(rid), missing) if missing else {}
        # named whether rows are seen or not: the application may be the one that is not shown them
        undecided = {t: len(self._rows(tenant, brands, t, "1 AS x")) if t in readable else 0 for t in without}
        return {"id": rid, "order": order, "rows": rows, "undecided": undecided, "closed": sorted({*closed, *bare}), "files_elsewhere": elsewhere, "folders": folders,
                "places": places, "missing": missing, "loss": loss}

    def _places(self, conn: Connection, tenant: str, brands: list[str], request_id: str, media: list[tuple[str, str, int]]) -> list[dict[str, Any]]:
        """For every place that stores files: what the records of the client say, and how much of it is there. A folder that exists and holds
        nothing of it is not the storage: its volume may not be mounted. Once the records are gone, what was written down then is what counts."""
        if (before := self._tried(conn, tenant, request_id)) and "places" in before:
            return before["places"]
        runs = [str(r["execution_id"]) for r in self._rows(tenant, brands, "brain_executions", f"execution_id, {MADE} AS made") if r["made"]]
        voices = any(r["made"] for r in self._rows(tenant, brands, "provider_requests", "NOT synthetic AND operation = 'speech' AND state IN ('SUCCEEDED', 'RECONCILED') AS made"))
        voices, orders = voices or _tree(_root("voice_old"), tenant) is not None, self._orders(tenant, brands, files=True)
        answered = orders & {ref for ref in self._paid_files().values() if ref}
        found, size, without = _stored(tenant, media)
        said = {"media": (len(media), sum(m[2] for m in media), found, size),
                "voice": (int(voices), None, int(any(_tree(_root(k), tenant) is not None for k in ("voice", "voice_old"))), None),
                "paid": (len(orders), None, len(answered), None),
                "runs": (len(runs), None, sum(_tree(_root("runs"), r) is not None for r in runs), None)}
        return [{"place": PLACES[k], "records": n, "found": have, "not_found": max(n - have, 0), "bytes_not_found": None if b is None else b - (there or 0),
                 **({"files": without[:NAMED]} if k == "media" and found and without else {})}
                for k, (n, b, have, there) in said.items() if n]

    def _away(self, conn: Connection, tenant: str, request_id: str) -> list[dict[str, Any]]:
        """Places with files that were written down and are not erased yet, where the storage of then does not answer and the one in its stead,
        if there is one, does not hold them all."""
        listed, before = self._listed(conn, tenant, request_id), self._tried(conn, tenant, request_id)
        there, rest = _sums(listed["folders"], now=True), self._rest(_sums(listed["folders"]), before)
        return [{"place": PLACES[k], "records": n - there[k], "found": there[k], "not_found": n - there[k], "bytes_not_found": None} for k, n in rest.items()
                if n > there[k] and (_marker(k) or "") != listed["markers"].get(k)]

    @staticmethod
    def _rest(files: dict[str, int], so_far: dict[str, Any]) -> dict[str, int]:
        """In each place: the files that are neither erased nor said to be lost."""
        return {k: n - so_far.get("erased_in", {}).get(k, 0) - so_far.get("lost_in", {}).get(k, 0) for k, n in files.items()}

    @staticmethod
    def _listed(conn: Connection, tenant: str, request_id: str) -> dict[str, Any]:
        """The folders and the ids of their storages, as the last try wrote them down."""
        d = conn.execute(text("SELECT event->'detail' FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type' = :e AND"
                              " event->'detail'->>'request' = :r ORDER BY chain_index DESC LIMIT 1"), {"t": tenant, "e": FILES_LISTED, "r": request_id}).scalar() or {}
        return {"folders": d.get("folders") or [], "markers": d.get("markers") or {}}

    def _orders(self, tenant: str, brands: list[str], *, files: bool = False) -> set[str]:
        """The suppliers' references of the orders of a client; with ``files`` only of those that were answered with a file."""
        what = "provider_request_ref AS ref, operation, state, synthetic"
        return {str(r["ref"]) for r in self._rows(tenant, brands, "provider_requests", what) if r["ref"] and (
            not files or (r["operation"] in PAID_FOR and r["state"] in ("SUCCEEDED", "RECONCILED") and not r["synthetic"]))}

    @staticmethod
    def _paid_files() -> dict[str, str | None]:
        from brain_nexus.connectors.adapters.mock_media import PaidFileStore

        return PaidFileStore.orders(Path(root)) if (root := _root("paid")) else {}

    def _paid(self, tenant: str, brands: list[str]) -> tuple[list[str], list[str]]:
        """Paid files of this client, by its orders (which stay on record), and the files of which nobody can say whose they are. A file of
        another client's order is neither."""
        orders, files = self._orders(tenant, brands), self._paid_files()
        mine, rest = [f for f, ref in files.items() if ref in orders], {f: ref for f, ref in files.items() if ref not in orders}
        for t in {operator_tenant(), *self.clients.tenant_ids()} if any(rest.values()) else ():
            if t != tenant and (theirs := self._orders(t, self._brands(t))):
                rest = {f: ref for f, ref in rest.items() if ref not in theirs}
        return mine, sorted(rest)

    def _loss(self, conn: Connection, tenant: str, request_id: str, missing: list[dict[str, Any]]) -> dict[str, Any]:
        """What two people said about exactly these missing files since the last try; another number of missing files, or a storage that was
        there in between, needs to be said again."""
        what, out = [{"place": m["place"], "records": m["records"]} for m in missing], {}
        for event, d, at in conn.execute(text(
                "SELECT event->'envelope'->>'event_type', event->'detail', created_at FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type'"
                " IN (:a, :b) AND event->'detail'->>'request' = :r AND chain_index > coalesce((SELECT max(l.chain_index) FROM audit_log l WHERE l.tenant_id=:t AND"
                " l.event->'envelope'->>'event_type' = :e AND l.event->'detail'->>'request' = :r), -1) ORDER BY chain_index"),
                {"t": tenant, "a": LOSS_STATED, "b": LOSS_CONFIRMED, "e": FILES_LISTED, "r": request_id}):
            if d["missing"] == what:
                out["stated" if event == LOSS_STATED else "confirmed"] = {k: d[k] for k in ("by", "person_name", "reason")} | {"at": row({"x": at})["x"]}
        return out

    def files_lost(self, p: Principal, tenant: str, request_id: str, b: dict[str, Any]) -> dict[str, Any]:
        """The files that nobody finds are really gone: one person of the platform says it, a second one says it again. Only then a deletion begins."""
        require_platform_admin(p)
        name, why = words(b["person_name"], "name", 3, 120), words(b["reason"], "reason", 5)
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            self._lock(conn, tenant, request_id)
            x = self._plan(tenant, request_id)
            if conn.execute(text("SELECT state FROM privacy_requests WHERE request_id=:r"), {"r": x["id"]}).scalar_one() != "approved":
                raise ClientError(409, "NOT_APPROVED", "nobody approved this deletion, or it is over")
            if not x["missing"]:
                raise ClientError(409, "NOTHING_MISSING", "every place that should hold files of this client shows some; nothing is lost as a whole")
            said = self._loss(conn, tenant, str(x["id"]), x["missing"])
            if "confirmed" in said:
                raise ClientError(409, "ALREADY_DECIDED", "two people said this already")
            if "stated" in said and is_same_person(conn, operator_tenant(), p, said["stated"]["by"]):
                raise ClientError(403, "SELF_APPROVAL", "somebody else than the person who said it first must confirm it")
            audit_both(conn, self.settings, tenant, p.actor_id, LOSS_CONFIRMED if "stated" in said else LOSS_STATED, f"privacy:{request_id}", {
                "request": str(x["id"]), "missing": [{"place": m["place"], "records": m["records"]} for m in x["missing"]], "by": p.actor_id, "person_name": name, "reason": why})
        return self.overview(p)

    def _folders(self, conn: Connection, tenant: str, brands: list[str], request_id: str) -> list[dict[str, Any]]:
        """The folders of the client: those written down by an earlier try (their records are gone by now) and those that are there today."""
        known = {(f["place"], f["name"]): int(f["files"]) for f in self._listed(conn, tenant, request_id)["folders"]}
        for r in self._rows(tenant, brands, "brain_executions", f"execution_id, {MADE} AS made"):
            if r["made"] or _tree(_root("runs"), str(r["execution_id"])) is not None:  # a name without its folder too: it may come back
                known.setdefault(("runs", str(r["execution_id"])), 0)
        for name in self._paid(tenant, brands)[0]:
            known.setdefault(("paid", name), 0)
        for place, name in [("media", tenant), ("media", f"_cloudinary/{tenant}"), ("voice", tenant), ("voice_old", tenant),
                            *(k for k in known if k[0] in ("runs", "paid"))]:
            if (folder := _tree(_root(place), name)) is not None:
                known[place, name] = max(_files_in(folder), known.get((place, name), 0))
        return [{"place": a, "name": b, "files": n} for (a, b), n in known.items()]

    @staticmethod
    def _erase(conn: Connection, rid: uuid.UUID, table: str, *, count: bool) -> dict[str, int]:
        return conn.execute(text("SELECT privacy_erase(:r, :t, :c)"), {"r": rid, "t": table, "c": count}).scalar_one()

    def preview(self, p: Principal, tenant: str, request_id: str) -> dict[str, Any]:
        require_platform_admin(p)
        x = self._plan(tenant, request_id)
        with self.db.scoped(tenant) as conn:
            problems = self._problems(conn, tenant, x)
        return {"request_id": request_id, "rows": sum(x["rows"].values()), "tables": {k: v for k, v in x["rows"].items() if v},
                "undecided": x["undecided"], "files_elsewhere": x["files_elsewhere"], "folders": sum(f["files"] > 0 for f in x["folders"]),
                "missing": [{k: m[k] for k in ("place", "records", "bytes_not_found")} for m in x["missing"]], "loss_stated": x["loss"].get("stated"),
                "loss_confirmed": "confirmed" in x["loss"], "problems": problems}

    def _kept(self, conn: Connection, tenant: str) -> list[dict[str, Any]]:
        """What stays by rule: the reason, and how many records of this client it is."""
        out: dict[str, int] = {}
        brands = self._brands(tenant)
        for table, what in conn.execute(text("SELECT table_name, what FROM privacy_rules WHERE rule='KEEP' AND what NOT LIKE 'belongs to the platform%'"
                                             " ORDER BY what, table_name")).all():
            columns = _columns(conn, table)
            if "tenant_id" not in columns:
                continue
            for b in [None, *brands] if "brand_id" in columns else [None]:
                claim(conn, tenant, b)
                cond = "true" if "brand_id" not in columns else "brand_id=:b" if b else "(brand_id IS NULL OR brand_id <> ALL(:all))"
                n = conn.execute(text(f"SELECT count(*) FROM {table} WHERE tenant_id=:t AND {cond}"), {"t": tenant, "b": b, "all": brands}).scalar_one()
                out[what] = out.get(what, 0) + n
        claim(conn, tenant)
        return [{"what": what, "records": n} for what, n in out.items() if n]

    def _problems(self, conn: Connection, tenant: str, x: dict[str, Any]) -> list[dict[str, str]]:
        status = known_client(conn, tenant)
        r = conn.execute(text("SELECT state, not_before FROM privacy_requests WHERE request_id=:r"), {"r": x["id"]}).one()
        held = self._held(conn, tenant)
        out = []
        if r.state != "approved":
            out.append(("NOT_APPROVED", "nobody approved the deletion yet" if r.state == "requested" else f"the request is {r.state}"))
        elif r.not_before > now_utc():
            out.append(("STILL_WAITING", f"the waiting period ends on {r.not_before:%d %b %Y}"))
        if held:
            out.append(("LEGAL_HOLD", "a legal hold forbids the deletion: " + held[0]["reason"]))
        if status != "archived":
            out.append(("CLIENT_NOT_ARCHIVED", "archive the client first; then nothing new can come into being"))
        if x["undecided"]:
            out.append(("DATA_NOT_CLASSIFIED", "for these tables nobody decided whether their records are erased: " + ", ".join(sorted(x["undecided"]))))
        if x["closed"]:
            out.append(("DATA_OUT_OF_REACH", "the deletion cannot reach these records; the operator must open them to it first (a migration with"
                        " privacy_reach()): " + ", ".join(x["closed"])))
        if x["files_elsewhere"] and _managed_store(self.db) is None:
            out.append(("FILES_ELSEWHERE", f"{x['files_elsewhere']} files lie in the external media store; the operator must delete them there first, or"
                        " switch that store on again on this server and repeat this"))
        if x["missing"] and "confirmed" not in x["loss"]:
            out.append((NOT_REACHED_NOW, "on record, but not found where it is stored: " + ", ".join(f"{m['place']} ({m['records']})" for m in x["missing"]) +
                        ". If the storage cannot be reached now, try again later. If it is lost for good, one person of the platform says so and a second one confirms it"))
        return [{"code": a, "text": b} for a, b in out]

    def _allowed(self, conn: Connection, tenant: str, x: dict[str, Any]) -> None:
        if problems := self._problems(conn, tenant, x):
            code = problems[0]["code"]
            raise ClientError(503 if code == NOT_REACHED_NOW else 409, code, problems[0]["text"], {"problems": problems})

    @staticmethod
    def _lock(conn: Connection, tenant: str, request_id: str) -> None:
        """From here a hold, a withdrawal and a change of the client's state wait, or they are there already and are seen."""
        conn.execute(text("SET LOCAL lock_timeout = '10s'"))
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"bn-privacy:{tenant}"})  # as a hold does
        conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t FOR NO KEY UPDATE"), {"t": tenant})
        conn.execute(text("SELECT 1 FROM privacy_requests WHERE tenant_id=:t AND request_id::text=:r FOR UPDATE"), {"t": tenant, "r": request_id})

    def carry_out(self, p: Principal, tenant: str, request_id: str, confirm: str) -> dict[str, Any]:
        """The records in one transaction, then the files. Whatever fails or is left: the same call goes on with the work."""
        require_platform_admin(p)
        if confirm != tenant:
            raise ClientError(422, "CONFIRMATION_DIFFERS", "type the id of the client exactly")
        try:
            with self.db.scoped(tenant) as alone:
                if not alone.execute(text("SELECT pg_try_advisory_xact_lock(hashtext(:k))"), {"k": f"bn-privacy-run:{tenant}"}).scalar_one():
                    raise ClientError(409, "ALREADY_RUNNING", "somebody is carrying out this deletion right now")
                x = self._plan(tenant, request_id)
                self._allowed(alone, tenant, x)
                self._erase_elsewhere(p, tenant, x)
                if self._erase_records(p, tenant, request_id):
                    self._erase_files(p, tenant, request_id)
        except DBAPIError as e:
            if any(w in str(e.orig).lower() for w in ("lock timeout", "deadlock detected")):
                raise ClientError(503, "BUSY", "somebody is changing this client or its request right now; try again") from None
            if "PRIVACY:" in str(e.orig):  # the database refuses it by itself
                raise ClientError(409, "NOT_ALLOWED_NOW", "the database refused the deletion: not approved, still waiting, on legal hold, or the client is not archived") from None
            raise
        return self.overview(p)

    def _erase_elsewhere(self, p: Principal, tenant: str, x: dict[str, Any]) -> None:
        """The client's files at the managed store of a server, first: the records say what lies there. An empty listing ends it, not the records.
        Its number goes on record at once."""
        from brain_nexus.media.cloudinary_ops import purge_client
        from brain_nexus.media.cloudinary_store import CloudinaryNotAuthorized
        from brain_nexus.media.store import MediaStoreError

        if (store := _managed_store(self.db)) is None:
            return
        try:
            gone = purge_client(store, tenant)
        except CloudinaryNotAuthorized as e:
            if not x["files_elsewhere"] and "STORE_NOT_ACTIVATED" in e.codes:  # nothing was ever sent there
                return
            raise ClientError(503, "MEDIA_STORE_NOT_REACHED", "the external media store may not be used now, so the client's files there cannot be deleted; nothing"
                              " else was erased", {"codes": list(e.codes)}) from None
        except (MediaStoreError, ValueError) as e:
            raise ClientError(503, "MEDIA_STORE_NOT_REACHED", "the external media store did not confirm that every file of the client is deleted; no record was"
                              " erased. Try again later", {"codes": [str(getattr(e, "code", type(e).__name__))]}) from None
        if gone["files"]:
            with self.db.scoped(tenant) as conn:
                audit_both(conn, self.settings, tenant, p.actor_id, ELSEWHERE_ERASED, f"privacy:{x['id']}", {"request": str(x["id"]), **gone})

    @staticmethod
    def _erased_elsewhere(conn: Connection, tenant: str, request_id: str) -> int:
        return int(conn.execute(text("SELECT coalesce(sum((event->'detail'->>'files')::bigint), 0) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type'"
                                     " = :e AND event->'detail'->>'request' = :r"), {"t": tenant, "e": ELSEWHERE_ERASED, "r": request_id}).scalar_one())

    def _erase_records(self, p: Principal, tenant: str, request_id: str) -> bool:
        """Asked again under the lock, then every record in one transaction, with the list of the folders. True: no record is left."""
        from brain_nexus.memory import withdrawals

        with self.db.scoped(tenant) as conn:
            self._lock(conn, tenant, request_id)
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('bn-storage-marker'))"))  # two deletions give one storage one id
            x = self._plan(tenant, request_id)
            self._allowed(conn, tenant, x)
            before = self._tried(conn, tenant, str(x["id"]))
            ended = withdrawals.end_copies(conn, self.settings, tenant=tenant)  # what it shared with every client ends, and points at it no more
            erased, todo = dict.fromkeys((t for t in x["order"] if x["rows"][t]), 0), [t for t in x["order"] if x["rows"][t]]
            while todo:  # tables that point at each other have no right order: what a later table still needed goes in the next round
                got = {t: self._erase(conn, x["id"], t, count=False) for t in todo}
                erased = {t: n + (got[t]["erased"] if t in got else 0) for t, n in erased.items()}
                todo = [t for t in todo if got[t]["left"]] if any(g["erased"] for g in got.values()) else []
            conn.execute(text("UPDATE brands SET settings='{}'::jsonb WHERE tenant_id=:t"), {"t": tenant})
            conn.execute(text("UPDATE tenants SET settings='{}'::jsonb, version=version+1 WHERE tenant_id=:t"), {"t": tenant})
            for b in self._brands(tenant):
                claim(conn, tenant, b)
                conn.execute(text("UPDATE social_accounts SET instructions=NULL, target_audience=NULL, version=version+1 WHERE tenant_id=:t AND"
                                  " brand_id=:b"), {"t": tenant, "b": b})
            claim(conn, tenant)
            # counted again, and against the count before: a record that is neither erased nor seen again is left, not gone
            left = {t: n for t in x["order"] if (n := max(self._erase(conn, x["id"], t, count=True)["rows"], x["rows"][t] - erased.get(t, 0)))}
            total = {t: n for t in {**before.get("erased", {}), **erased} if (n := before.get("erased", {}).get(t, 0) + erased.get(t, 0))}
            looked = self._looked(tenant, x, before, self._listed(conn, tenant, str(x["id"]))["markers"])
            markers, sums = looked.pop("markers"), _sums(x["folders"])
            audit_row(conn, self.settings, tenant, p.actor_id, FILES_LISTED, f"privacy:{request_id}", {"request": str(x["id"]), "folders": x["folders"], "markers": markers})
            said = self._said(before, x["missing"], x["loss"])
            self._not_finished(conn, p, tenant, x["id"], {
                "tries": before.get("tries", 0) + 1, "erased": total, "left": left, "kept": self._kept(conn, tenant), "rows_erased": sum(total.values()),
                "files_erased": sum(looked["erased_in"].values()), "files_left": sum(self._rest(sums, looked).values()),
                "files_not_found": sum(m["not_found"] for m in looked["places"]) + sum(looked["lost_in"].values()), **looked, **said,
                **{k: before[k] for k in ("old_state_entries_erased",) if k in before},
                "not_reached": [*NOT_REACHED, *([CAME_BACK_LATER] if said else [])]})
        withdrawals.publish(self.settings, ended)
        return not left

    def _looked(self, tenant: str, x: dict[str, Any], before: dict[str, Any], markers: dict[str, str]) -> dict[str, Any]:
        """What the storages show at the beginning of this try. A storage with files of the client is given an id, or its own is taken over: a copy
        that was brought back is the storage from now on. What was said to be lost and is there again is no longer lost."""
        erased, lost, places = dict(before.get("erased_in", {})), dict(before.get("lost_in", {})), x["places"]
        files = _sums(x["folders"])
        if before:  # two people said that these are lost
            for k in PLACES:
                lost[k] = lost.get(k, 0) + sum(m["not_found"] for m in x["missing"] if m["place"] == PLACES[k])
        for k, now in _sums(x["folders"], now=True).items():
            if not now:
                continue
            if (mark := _marker(k, make=True)) is None:
                raise ClientError(503, NOT_REACHED_NOW, "a folder with files of the client cannot be reached now; try again later")
            if before and k not in markers:  # nothing was there when the records went
                places = [self._again(tenant, m, k, x["folders"]) if m["place"] == PLACES[k] else m for m in places]
            elif before and (markers[k] != mark or lost.get(k)):
                lost[k] = max(files[k] - erased.get(k, 0) - now, 0)
            markers = {**markers, k: mark}
        return {"markers": markers, "erased_in": erased, "lost_in": {k: n for k, n in lost.items() if n}, "places": places}

    def _again(self, tenant: str, m: dict[str, Any], place: str, folders: list[dict[str, Any]]) -> dict[str, Any]:
        """A place that showed nothing while the records were there, and has files of the client now: counted by its files."""
        n, size = 1, 0
        if place == "media":
            objects = [p.stat().st_size for b in self._brands(tenant) for p in Path(str(_root("media")), tenant, b, "objects").glob("*/*") if p.is_file()]
            n, size = len(objects), sum(objects)
        elif place in ("runs", "paid"):  # of a paid file, its content and not its note
            n = sum(_files_in(_tree(_root(place), f["name"])) > 0 for f in folders if f["place"] == place and not f["name"].endswith(".json"))
        found = min(n, m["records"])
        return {**{k: v for k, v in m.items() if k != "files"}, "found": found, "not_found": m["records"] - found, "bytes_not_found": None if m["bytes_not_found"] is None else max(m["bytes_not_found"] - size, 0)}

    def _not_finished(self, conn: Connection, p: Principal, tenant: str, rid: uuid.UUID, so_far: dict[str, Any]) -> None:
        audit_both(conn, self.settings, tenant, p.actor_id, NOT_FINISHED, f"privacy:{rid}", {"request": str(rid), "finished": False, **so_far})

    @staticmethod
    def _said(so_far: dict[str, Any], missing: list[dict[str, Any]], loss: dict[str, Any]) -> dict[str, Any]:
        """For the proof: every loss that two people confirmed, with its places."""
        said = list(so_far.get("loss", []))
        if missing and (new := {"places": [m["place"] for m in missing], "stated": loss["stated"], "confirmed": loss["confirmed"]}) not in said:
            said.append(new)
        return {"loss": said} if said else {}

    @staticmethod
    def _remove(folders: list[dict[str, Any]], markers: dict[str, str]) -> tuple[dict[str, int], int]:
        """Removes them, and then counts what is left in each place. Only a storage that carries its id before and after the count has told the truth."""
        for f in folders:
            if (folder := _tree(_root(f["place"]), f["name"])) is not None:
                if folder.is_file():
                    with contextlib.suppress(OSError):  # counted below
                        folder.unlink()
                else:
                    shutil.rmtree(folder, ignore_errors=True)
        same = lambda: all(_marker(k) == markers[k] for k in {f["place"] for f in folders} & set(markers))  # noqa: E731
        steady = same()
        left, empty = _sums(folders, now=True), sum(_tree(_root(f["place"]), f["name"]) is not None for f in folders)
        if not (steady and same()):
            raise ClientError(503, NOT_REACHED_NOW, "a folder with files of the client cannot be reached now; try again later")
        return left, sum(left.values()) or empty

    def _erase_files(self, p: Principal, tenant: str, request_id: str) -> None:
        """After the records, from the list, and only when nothing forbids it by now. Their number goes on record at once, in its own transaction:
        files do not come back when a later step breaks off."""
        with self.db.scoped(tenant) as conn:
            self._lock(conn, tenant, request_id)
            rid = conn.execute(text("SELECT request_id FROM privacy_requests WHERE tenant_id=:t AND request_id::text=:r"), {"t": tenant, "r": request_id}).scalar_one()
            self._allowed(conn, tenant, {"id": rid, "undecided": {}, "closed": [], "files_elsewhere": 0, "missing": self._away(conn, tenant, str(rid)), "loss": {}})
            so_far = {k: v for k, v in self._tried(conn, tenant, str(rid)).items() if k not in ("request", "finished")}
            folders, markers = self._folders(conn, tenant, self._brands(tenant), str(rid)), self._listed(conn, tenant, str(rid))["markers"]
            if any(n and _marker(k) != markers.get(k, "") for k, n in _sums(folders, now=True).items()):  # it came back, or was changed, since the records went
                raise ClientError(503, NOT_REACHED_NOW, "a storage changed while the records were erased; carry it out again")
            sums, before = _sums(folders), dict(so_far)
            rest = self._rest(sums, so_far)
            todo = [f for f in folders if rest[f["place"]] > 0 or _tree(_root(f["place"]), f["name"]) is not None]
            left, so_far["files_left"] = self._remove(todo, markers)
            so_far["erased_in"] = so_far["erased_in"] | {k: sums[k] - n - so_far["lost_in"].get(k, 0) for k, n in left.items()}
            so_far["files_erased"] = sum(so_far["erased_in"].values())
            try:
                so_far["old_state_entries_erased"] = so_far.get("old_state_entries_erased", 0) + forget_client(self.settings.sandbox_state_file, tenant)
                state_file = True
            except (OSError, ValueError, KeyError, RuntimeError):
                state_file = False
            so_far["files_not_matched"] = self._paid(tenant, self._brands(tenant))[1]
            if so_far != before:
                with self.db.scoped(tenant) as record:
                    self._not_finished(record, p, tenant, rid, so_far)
            if so_far["files_left"]:
                raise ClientError(503, "FILES_IN_USE", "the records are erased, but some files are in use; carry it out again later", {"files": so_far["files_left"]})
            if not state_file:
                raise ClientError(503, "FILES_IN_USE", "the records are erased, but the state file of the older installation could not be changed; carry it"
                                  " out again later")
            if strange := so_far["files_not_matched"]:
                raise ClientError(409, NOT_MATCHED, f"the records and the files of the client are erased, but for {len(strange)} paid files no order of any client"
                                  " is known, so nobody can say whose they are: " + ", ".join(strange[:3]) + (" and more" if len(strange) > 3 else "") +
                                  ". If an order is running, try again when it is done. Otherwise a person looks at them, removes them or puts them"
                                  " elsewhere, and then the deletion is carried out again", {"files": strange})
            so_far = {k: v for k, v in so_far.items() if k not in ("erased_in", "lost_in", "files_not_matched")}
            proof = {"finished": True, **so_far, "kept": self._kept(conn, tenant), "files_erased_elsewhere": self._erased_elsewhere(conn, tenant, str(rid))}
            proof["sha256"] = hashlib.sha256(_json(proof).encode()).hexdigest()
            conn.execute(text("UPDATE privacy_requests SET state='done', done_by=:a, done_at=clock_timestamp(), result=CAST(:r AS jsonb) WHERE"
                              " request_id=:i"), {"a": p.actor_id, "r": _json(proof), "i": rid})
            audit_both(conn, self.settings, tenant, p.actor_id, "privacy.deletion_done", f"privacy:{request_id}",
                       {"rows": proof["rows_erased"], "files": proof["files_erased"], "sha256": proof["sha256"]})


__all__ = ["EXPORTS", "MAX_WAIT_DAYS", "MIN_WAIT_DAYS", "Privacy"]

"""Mission 45 (operator-approved beyond RC4; sandbox, pre-T00): the library of knowledge people feed (migration 0079).

An entry is one file, text, address, picture or transcript with its scope: the platform, a category, one client, or one
brand of a client. Its text is searched as items of the two existing knowledge tables, one per section, so there is one
search and one set of rules for who may read what. This module stores what people decide (feed, edit, new version, back to
an earlier one, approve, archive, delete); ``memory.feed_work`` reads the files.

* Who feeds: shared entries only a platform administrator; a client's entries its administrator; entries of one brand also
  an editor of that brand. Nobody approves their own version. Private knowledge never moves up by itself.
* Only the items of the current version of an active entry are ``active``, and every search reads ``active`` only.
* An identical file for the same place is stored once: the second upload answers with the entry that exists.
* Deleting takes the text out for good (file, sections, search passages) and stops the pieces made from it
  (``memory.withdrawals``). What remains is the title, who did what, and the hash.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

from sqlalchemy import Connection, text

from brain_nexus.core import ai_use
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import (ClientError, claim, is_platform_admin, operator_tenant, require_client_admin,
                                      require_platform_admin, row)
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.separation import SELF_APPROVAL, is_same_person
from brain_nexus.core.taxonomy import (audit_both, audit_event, authorized_roots, authorized_set, brand_selected_nodes, clean_keywords,
                                       decorate, lineage, node_index, path_label, subtree, tenant_reader, uuid_or_422)
from brain_nexus.memory import withdrawals
from brain_nexus.memory.enrichment import ITEM_TABLE, NOT_REPORTED, language_of, suggest

UTC = timezone.utc
MB = 1024 * 1024
MAX_FILE, MAX_TEXT_FILE = 20 * MB, 2 * MB
# extension -> (kind of entry, media type, largest size)
FILES: dict[str, tuple[str, str, int]] = {
    "txt": ("file", "text/plain", MAX_TEXT_FILE), "md": ("file", "text/markdown", MAX_TEXT_FILE),
    "html": ("file", "text/html", MAX_TEXT_FILE), "htm": ("file", "text/html", MAX_TEXT_FILE),
    "csv": ("file", "text/csv", MAX_TEXT_FILE), "json": ("file", "application/json", MAX_TEXT_FILE),
    "pdf": ("file", "application/pdf", MAX_FILE),
    "docx": ("file", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", MAX_FILE),
    "xlsx": ("file", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", MAX_FILE),
    "pptx": ("file", "application/vnd.openxmlformats-officedocument.presentationml.presentation", MAX_FILE),
    "srt": ("transcript", "application/x-subrip", MAX_TEXT_FILE), "vtt": ("transcript", "text/vtt", MAX_TEXT_FILE),
    "png": ("image", "image/png", MAX_FILE), "jpg": ("image", "image/jpeg", MAX_FILE),
    "jpeg": ("image", "image/jpeg", MAX_FILE), "webp": ("image", "image/webp", MAX_FILE)}
INSTEAD = {"doc": "save it as .docx", "xls": "save it as .xlsx", "ppt": "save it as .pptx", "docm": "save it as .docx without macros",
           "xlsm": "save it as .xlsx without macros", "pptm": "save it as .pptx without macros", "zip": "add the files one by one",
           "rar": "add the files one by one", "7z": "add the files one by one", "mp3": "add its transcript (.srt, .vtt or text)",
           "wav": "add its transcript (.srt, .vtt or text)", "mp4": "add its transcript (.srt, .vtt or text)",
           "mov": "add its transcript (.srt, .vtt or text)", "gif": "save it as .png", "svg": "save it as .png",
           "rtf": "save it as .docx", "odt": "save it as .docx", "ods": "save it as .xlsx", "odp": "save it as .pptx",
           "eml": "copy the text into a text entry", "pages": "save it as .docx", "numbers": "save it as .xlsx"}
BASES = ("own_property", "public_api_terms", "licensed", "client_supplied", "open_license")
OPEN = ("uploaded", "queued", "extracting", "checking", "indexing")
ENTRY = ("e.entry_id, e.tenant_id, e.level, e.brand_id, e.node_id, e.kind, e.title, e.description, e.tags, e.agents, e.owner, e.trust,"
         " e.permission_basis, e.source_url, e.valid_from, e.valid_until, e.status, e.current_version, e.synthetic, e.created_by,"
         " e.created_at, e.updated_at, e.ended_by, e.ended_at, e.end_reason, e.purpose, e.ai_use,"
         " e.ai_use_by, e.ai_use_at, e.ai_use_note")
VERSION = ("v.version, v.filename, v.media_type, v.byte_size, v.sha256, v.original IS NOT NULL AS has_original, v.extractor,"
           " v.char_count, v.truncated, v.measured, v.status, v.review_state, v.reviewed_by, v.reviewed_at, v.review_note, v.note,"
           " v.created_by, v.created_at, jsonb_array_length(v.sections) AS section_count")
JOB = ("j.job_id, j.entry_id, j.version, j.batch_id, j.action, j.stage, j.error_code, j.error_text, j.attempts, j.next_try_at,"
       " j.history, j.created_by, j.created_at, j.updated_at, j.finished_at")
# What a person can do about a failure. The sentence is part of the answer, so every page says the same.
REMEDY = {
    "PDF_WITHOUT_TEXT": "Run a text recognition (OCR) over the scan and add the new file, or type the important parts as a text.",
    "DOCUMENT_PROTECTED": "Remove the password and add the file again.",
    "MACROS_REFUSED": "Save the file without macros and add it again.",
    "DOCUMENT_INVALID": "Open the file, save it again and add the new copy.",
    "DOCUMENT_TOO_LARGE": "Split the file or save a smaller copy.", "ARCHIVE_TOO_LARGE": "Save a smaller copy of the document.",
    "ARCHIVE_PATH_REFUSED": "This file was not made by an office program in the usual way. Save it again and add the new copy.",
    "DOCUMENT_TOO_SLOW": "Split the file into smaller ones.", "READER_STOPPED": "Save the file again in another format and add it.",
    "DOCUMENT_EMPTY": "The file holds no text. Add another one.", "DTD_REFUSED": "Save the file again with an office program.",
    "SECRET_REFUSED": "Remove passwords and keys from the text and add it again. The file was not kept.",
    "FETCH_OFF": "Fetching pages is switched off here. Copy the text of the page into a text entry, or ask the platform administrator.",
    "HOST_NOT_ALLOWED": "The platform administrator must first allow this website. Until then copy its text into a text entry.",
    "ROBOTS_DISALLOWED": "The website does not allow programs to read this page. Ask its owner, or copy the text if you may use it.",
    "WORKER_STOPPED": "The work stopped several times. Try again; if it happens again, save the file in another format.",
}
NOT_APPROVED = "not approved"
WAITS = ("guide", "competitors")  # a new version is used only after another person approved it
OTHERWISE = "Try again. If it fails again, add the text of the file as a text entry."


def remedy(code: str | None) -> str | None:
    return None if code is None else REMEDY.get(code, OTHERWISE)


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _when(v: Any, what: str) -> datetime | None:
    if v in (None, ""):
        return None
    try:
        at = v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        raise ClientError(422, "VALIDATION_FAILED", f"{what} must be a date") from None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def file_type(filename: str) -> tuple[str, str, tuple[str, str, int]]:
    """``(clean name, extension, (kind, media type, largest size))`` or a refusal that says what to do instead."""
    name = re.sub(r"[\x00-\x1f<>:\"|?*]", "", re.split(r"[\\/]", filename or "")[-1]).strip()[:200]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in FILES:
        what = f"files of the type .{ext}" if ext else "files without a type in their name"
        raise ClientError(422, "FILE_TYPE_NOT_SUPPORTED", f"{what} cannot be read; " + INSTEAD.get(
            ext, "possible are: " + ", ".join(sorted(FILES))), {"filename": name})
    return name, ext, FILES[ext]


_COUNTERS = re.compile(r"(utm_\w+|gclid|fbclid|msclkid|igshid|mc_[ce]id)", re.I)


def same_address(url: str) -> str:
    """Two spellings of one address are one reference: without the protocol, the counters of campaigns and a last slash."""
    u = urlsplit(url.strip())
    rest = sorted((k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if not _COUNTERS.fullmatch(k))
    return f"{(u.netloc or '').lower().removesuffix(':443').removesuffix(':80')}{u.path.rstrip('/')}?{urlencode(rest)}"


_READY = "e.current_version IS NOT NULL AND e.status = 'active'"
STATES = {  # the state of an entry ``e`` as every page shows it
    "in_use": f"{_READY} AND (e.valid_until IS NULL OR e.valid_until > now()) AND (e.valid_from IS NULL OR e.valid_from <= now())",
    "expired": f"{_READY} AND e.valid_until <= now()", "not_yet_valid": f"{_READY} AND e.valid_from > now()",
    "archived": "e.status = 'archived'", "deleted": "e.status = 'deleted'", "not_ready": "e.status = 'preparing'",
    "to_approve": "e.status IN ('preparing', 'active') AND EXISTS (SELECT 1 FROM knowledge_entry_versions v WHERE v.entry_id ="
                  " e.entry_id AND v.review_state = 'unreviewed' AND v.status IN ('review', 'current'))",
    "failed": "e.status = 'preparing' AND EXISTS (SELECT 1 FROM knowledge_entry_versions v WHERE v.entry_id = e.entry_id AND"
              " v.status = 'failed') AND NOT EXISTS (SELECT 1 FROM knowledge_entry_versions v WHERE v.entry_id = e.entry_id"
              " AND v.status IN ('preparing', 'review', 'current'))"}


@dataclass(frozen=True)
class Place:
    """Where knowledge lives, after the caller was found to be allowed there. ``brand``: the claim to read with."""
    level: str
    tenant: str
    brand: str | None = None

    @property
    def table(self) -> str:
        return ITEM_TABLE[self.level]


@dataclass
class Library:
    db: Any
    settings: Any
    agents: Callable[[], Sequence[str]] | None = None  # the known agent roles; None: not checked here

    # ---- who -----------------------------------------------------------------------------------------------------------
    def _read(self, p: Principal, level: str, tenant_id: str | None) -> Place:
        if level == "shared":
            require_platform_admin(p)
            return Place("shared", operator_tenant())
        tenant_reader(p, tenant_id or "")
        if tenant_id == operator_tenant():
            raise ClientError(422, "VALIDATION_FAILED", "the platform operator is not a client")
        return Place("client", tenant_id or "", p.scope.brand_id)

    def _write(self, p: Principal, level: str, tenant_id: str | None, brand_id: str | None) -> Place:
        here = self._read(p, level, tenant_id)
        if level == "client" and not (brand_id and p.scope.tenant_id == here.tenant and p.scope.brand_id == brand_id
                                      and "brand_editor" in p.roles and p.human and not is_client(p)):
            require_client_admin(p, here.tenant)
        return Place(here.level, here.tenant)

    @contextmanager
    def scope(self, at: Place, *, write: bool = False) -> Iterator[Connection]:
        with self.db.scoped(at.tenant, None if write else at.brand) as conn:
            if at.level == "shared":
                claim(conn, at.tenant, platform=True)
            yield conn

    def audit(self, conn: Connection, p: Principal, at: Place, event: str, ref: str, detail: dict[str, Any]) -> None:
        if at.level == "shared":
            audit_event(conn, self.settings, tenant=at.tenant, actor=p.actor_id, event_type=f"platform.knowledge.{event}", ref=ref,
                        detail=detail)
            claim(conn, at.tenant, platform=True)
        else:
            audit_both(conn, self.settings, p, at.tenant, f"client.knowledge.{event}", ref, detail)

    # ---- what a person states ---------------------------------------------------------------------------------------------
    def _details(self, conn: Connection, p: Principal, at: Place, d: dict[str, Any]) -> dict[str, Any]:
        index = node_index(conn)
        node = uuid_or_422(d["node_id"], "node_id") if d.get("node_id") else None
        if node is not None:
            if node not in index or decorate(index, node)["effective_status"] != "active":
                raise ClientError(422, "VALIDATION_FAILED", "this category does not exist or was retired")
            if at.level == "client" and node not in authorized_set(index, authorized_roots(conn, at.tenant)):
                raise ClientError(403, "NICHE_NOT_AUTHORIZED", "this category is not open for this client")
        brand = (d.get("brand_id") or None) if at.level == "client" else None
        if d.get("brand_id") and at.level == "shared":
            raise ClientError(422, "VALIDATION_FAILED", "shared knowledge belongs to no brand")
        if brand and conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                                  {"b": brand, "t": at.tenant}).first() is None:
            raise ClientError(404, "NOT_FOUND", "brand not found")
        agents = list(dict.fromkeys(str(a) for a in d.get("agents") or []))
        if self.agents is not None and (unknown := sorted(set(agents) - set(self.agents()))):
            raise ClientError(422, "VALIDATION_FAILED", "unknown agents: " + ", ".join(unknown[:5]))
        trust = d.get("trust") or "normal"
        basis = d.get("permission_basis") or ("client_supplied" if at.level == "client" else None)
        if trust not in ("high", "normal", "low") or basis not in BASES or (at.level == "shared" and basis == "client_supplied"):
            raise ClientError(422, "VALIDATION_FAILED", "say how far this is trusted and why it may be used")
        start, end = _when(d.get("valid_from"), "valid_from"), _when(d.get("valid_until"), "valid_until")
        if end is not None and end <= (start or datetime.min.replace(tzinfo=UTC)):
            raise ClientError(422, "VALIDATION_FAILED", "the last day must be after the first day")
        title = re.sub(r"\s+", " ", d.get("title") or "").strip()[:300]
        if not title:
            raise ClientError(422, "VALIDATION_FAILED", "a title is required")
        described = (d.get("description") or "").strip()[:4000] or None
        for t in (title, described, d.get("source_url")):
            if t and secret_kinds(t):
                raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a password or key; nothing was stored")
        return {"node": node, "brand": brand, "title": title, "description": described, "tags": clean_keywords(d.get("tags"))[:20],
                "agents": agents, "trust": trust, "basis": basis, "from": start, "until": end,
                "owner": re.sub(r"\s+", " ", d.get("owner") or "").strip()[:200] or p.actor_id}

    # ---- feeding ----------------------------------------------------------------------------------------------------------
    def _content(self, d: dict[str, Any]) -> dict[str, Any]:
        """The bytes and kind of what was handed over: a file, a text or an address."""
        given = [k for k in ("data", "text", "url") if d.get(k) not in (None, "", b"")]
        if len(given) != 1:
            raise ClientError(422, "VALIDATION_FAILED", "hand over exactly one of: a file, a text, an address")
        if given == ["data"]:
            name, _, (kind, media, most) = file_type(d.get("filename") or "")
            data = d["data"]
            if len(data) > most:
                raise ClientError(422, "FILE_TOO_LARGE", f"{name} is larger than {most // MB} MB", {"filename": name})
            if kind == "image" and len((d.get("description") or "").strip()) < 10:
                raise ClientError(422, "DESCRIPTION_REQUIRED", "say in a sentence what the picture shows; nobody guesses it",
                                  {"filename": name})
            return {"kind": kind, "media": media, "filename": name, "data": data, "url": None}
        if given == ["text"]:
            body = d["text"].strip()
            if len(body.encode("utf-8")) > MAX_TEXT_FILE:
                raise ClientError(422, "FILE_TOO_LARGE", f"the text is larger than {MAX_TEXT_FILE // MB} MB")
            if secret_kinds(body):
                raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a password or key; nothing was stored")
            spoken = d.get("text_kind") == "transcript"
            return {"kind": "transcript" if spoken else "text", "media": "text/plain", "filename": None,
                    "data": body.encode("utf-8"), "url": None}
        from brain_nexus.sandbox.knowledge_acquisition import UrlRefused, check_url

        url = d["url"].strip().split("#", 1)[0]
        try:
            check_url(url)
        except UrlRefused as e:
            raise ClientError(422, e.code, e.message) from None
        return {"kind": "address", "media": "text/uri-list", "filename": None, "data": b"", "url": url}

    def feed(self, p: Principal, level: str, tenant_id: str | None, d: dict[str, Any], *,
             request_key: str | None = None) -> dict[str, Any]:
        """Store what was handed over and a waiting job. Answers with the entry, its job and whether it existed before."""
        at = self._write(p, level, tenant_id, d.get("brand_id"))
        if d.get("purpose") == "competitors" and d.get("brand_id") and not d.get("study"):
            raise ClientError(422, "USE_THE_COMPETITOR_PAGE", "what one brand sees at its competitors is written on the page Competitors, with its evidence")
        got = self._content(d)
        if not d.get("title"):
            d = {**d, "title": (got["filename"] or "").rsplit(".", 1)[0] or got["url"] or _first_line(got["data"])}
        sha = hashlib.sha256(got["data"] or (got["url"] or "").encode("utf-8")).hexdigest()
        with self.scope(at, write=True) as conn:
            if request_key and (old := conn.execute(text(
                    "SELECT job_id, entry_id FROM knowledge_feed_jobs WHERE tenant_id=:t AND request_key=:k"),
                    {"t": at.tenant, "k": request_key}).first()) is not None:
                return self._answer(conn, at, str(old[1]), str(old[0]), existed=False)
            f = self._details(conn, p, at, d)
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"feed:{at.level}:{at.tenant}:{sha}"})
            index, purpose = node_index(conn), d.get("purpose") or "facts"
            twins = self._twins(conn, at, sha, got["url"], purpose)
            same = next((x for x in twins if (x["brand_id"], x["node_id"]) == (f["brand"], f["node"])), None)
            if same is None and purpose == "facts":
                same = self._wider(conn, at, f, twins, index)
            if same is not None:
                return self._answer(conn, at, same["entry_id"], None, existed=True)
            if at.level == "client" and purpose == "facts":
                self._not_shared_already(conn, at, f, sha, got["url"], index)
            # the same content of another brand stays its own entry; only who may open that entry is told about it
            also = [{"entry_id": x["entry_id"], "title": x["title"], "brand_id": x["brand_id"],
                     "category": path_label(index, x["node_id"]) if x["node_id"] in index else None}
                    for x in twins if p.scope.brand_id is None or x["brand_id"] in (None, p.scope.brand_id)][:10]
            eid = str(conn.execute(text(
                "INSERT INTO knowledge_entries (tenant_id, level, brand_id, node_id, kind, title, description, tags, agents, owner,"
                " trust, permission_basis, source_url, valid_from, valid_until, synthetic, created_by, purpose,"
                f" {ai_use.COLUMNS}) VALUES (:t, :l, :b, :n, :k,"
                f" :ti, :de, :tg, :ag, :ow, :tr, :pb, :u, :vf, :vu, :syn, :a, :pu, {ai_use.VALUES}) RETURNING entry_id"),
                {**ai_use.stated(p, d.get("ai_use"), d.get("ai_use_note")), "t": at.tenant, "l": at.level, "b": f["brand"], "n": f["node"], "k": got["kind"], "ti": f["title"],
                 "de": f["description"], "tg": f["tags"], "ag": f["agents"], "ow": f["owner"], "tr": f["trust"], "pb": f["basis"],
                 "u": got["url"], "vf": f["from"], "vu": f["until"], "syn": bool(d.get("synthetic")), "a": p.actor_id,
                 "pu": d.get("purpose") or "facts"}).scalar_one())
            jid = self._version(conn, p, at, eid, f["brand"], got, sha, action="add", batch=d.get("batch_id"), key=request_key, note=d.get("note"))
            self.audit(conn, p, at, "entry_fed", eid, {"entry_id": eid, "kind": got["kind"], "sha256": sha, "brand_id": f["brand"],
                                                       "node_id": f["node"]})
            return self._answer(conn, at, eid, jid, existed=False, also=also)

    def _twins(self, conn: Connection, at: Place, sha: str, url: str | None, purpose: str) -> list[dict[str, Any]]:
        """Every entry of this place with the same content, or with the same address in another spelling; the oldest first."""
        where, given = "v.sha256=:h", {"t": at.tenant, "l": at.level, "h": sha, "pu": purpose}
        if url:
            where, given = "(v.sha256=:h OR (e.kind = 'address' AND lower(e.source_url) LIKE :host))", {
                **given, "host": f"%://{(urlsplit(url).hostname or '').lower()}%"}
        rows = [row(r) for r in conn.execute(text(
            "SELECT e.entry_id, e.title, e.brand_id, e.node_id, e.source_url, v.sha256, (e.status = 'preparing' AND v.status NOT IN ('failed', 'rejected')"
            f" OR ({STATES['in_use']} AND v.version = e.current_version)) AS usable FROM knowledge_entry_versions v JOIN knowledge_entries e"
            f" USING (entry_id) WHERE v.tenant_id=:t AND v.level=:l AND {where} AND e.status <> 'deleted' AND v.status <> 'erased'"
            " AND e.purpose=:pu ORDER BY v.created_at"), given).mappings()]
        out: dict[str, dict[str, Any]] = {}
        for x in rows:
            x.update({k: str(x[k]) for k in ("entry_id", "node_id") if x[k]})
            if x["sha256"] == sha or (url and same_address(x["source_url"] or "") == same_address(url)):
                kept = out.setdefault(x["entry_id"], x)
                kept["usable"] = kept["usable"] or x["usable"]
        return list(out.values())

    def _wider(self, conn: Connection, at: Place, f: dict[str, Any], twins: list[dict[str, Any]], index: dict[str, Any]) -> dict[str, Any] | None:
        """An entry that holds for this place already: for all brands of the client, or for a wider category."""
        near = [None, *(lineage(index, f["node"]) if f["node"] else ())]
        wide = [x for x in twins if x["usable"] and x["node_id"] in near and x["brand_id"] in (None, f["brand"])]
        if at.level == "shared" or not f["brand"]:
            return next((x for x in wide if x["brand_id"] == f["brand"]), None)
        grants = [str(n) if n else None for n in conn.execute(text(
            "SELECT node_id FROM brand_knowledge_grants WHERE tenant_id=:t AND brand_id=:b AND status='active'"),
            {"t": at.tenant, "b": f["brand"]}).scalars()]
        reads = [x for x in wide if x["brand_id"] or any(g is None or (x["node_id"] and g in lineage(index, x["node_id"])) for g in grants)]
        return next(iter(reads), None)

    def _not_shared_already(self, conn: Connection, at: Place, f: dict[str, Any], sha: str, url: str | None, index: dict[str, Any]) -> None:
        """What the platform keeps for a whole category is not stored again by each of its brands: they read the one entry."""
        reach: set[str] = set()
        if f["brand"]:
            allowed = authorized_set(index, authorized_roots(conn, at.tenant))
            with self.db.scoped(at.tenant, f["brand"]) as own:  # the categories of a brand are read under the claim of that brand only
                chosen = [str(s["node_id"]) for s in brand_selected_nodes(own, index, at.tenant, f["brand"])]
            for n in chosen:
                reach |= (set(lineage(index, n)) | subtree(index, n)) & set(allowed)
        there = Place("shared", operator_tenant())
        with self.scope(there) as other:
            x = next((x for x in self._twins(other, there, sha, url, "facts") if x["usable"] and (x["node_id"] is None or x["node_id"] in reach)), None)
        if x is not None:
            where = f"for the category {path_label(index, x['node_id'])}" if x["node_id"] else "for every client"
            raise ClientError(409, "ALREADY_SHARED", f"the platform keeps exactly this {where}, and it is read here already: nothing was stored a second time",
                              {"title": x["title"]})

    def _version(self, conn: Connection, p: Principal, at: Place, eid: str, brand: str | None, got: dict[str, Any], sha: str, *,
                 action: str, batch: str | None = None, key: str | None = None, note: str | None = None) -> str:
        n = conn.execute(text("SELECT coalesce(max(version), 0) + 1 FROM knowledge_entry_versions WHERE entry_id=:e"),
                         {"e": eid}).scalar_one()
        conn.execute(text(
            "INSERT INTO knowledge_entry_versions (entry_id, tenant_id, level, brand_id, version, filename, media_type, byte_size,"
            " sha256, original, note, created_by) VALUES (:e, :t, :l, :b, :n, :f, :m, :z, :h, :o, :no, :a)"),
            {"e": eid, "t": at.tenant, "l": at.level, "b": brand, "n": n, "f": got["filename"], "m": got["media"],
             "z": len(got["data"]), "h": sha, "o": got["data"] or None, "no": (note or "").strip()[:500] or None, "a": p.actor_id})
        return self._job(conn, p, at, eid, brand, n, action, batch=batch, key=key)

    def _job(self, conn: Connection, p: Principal, at: Place, eid: str, brand: str | None, version: int, action: str, *,
             batch: str | None = None, key: str | None = None) -> str:
        if conn.execute(text("SELECT 1 FROM knowledge_feed_jobs WHERE entry_id=:e AND finished_at IS NULL"), {"e": eid}).first():
            raise ClientError(409, "ALREADY_WORKING", "this entry is being worked on; wait until it is ready")
        steps = [{"stage": s, "at": now_iso()} for s in (["uploaded", "queued"] if action in ("add", "new_version") else ["queued"])]
        return str(conn.execute(text(
            "INSERT INTO knowledge_feed_jobs (tenant_id, level, brand_id, entry_id, version, batch_id, action, history, request_key,"
            " created_by) VALUES (:t, :l, :b, :e, :v, :ba, :ac, CAST(:h AS jsonb), :k, :a) RETURNING job_id"),
            {"t": at.tenant, "l": at.level, "b": brand, "e": eid, "v": version, "ba": uuid_or_422(batch, "batch_id") if batch
             else str(uuid.uuid4()), "ac": action, "h": json.dumps(steps), "k": key, "a": p.actor_id}).scalar_one())

    # ---- reading ----------------------------------------------------------------------------------------------------------
    def _entry(self, conn: Connection, at: Place, entry_id: str, *, lock: bool = False) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {ENTRY} FROM knowledge_entries e WHERE e.entry_id=:e AND e.tenant_id=:t AND e.level=:l"
                              + (" FOR UPDATE" if lock else "")),
                         {"e": uuid_or_422(entry_id, "entry_id"), "t": at.tenant, "l": at.level}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "this entry does not exist here")
        return dict(r)

    def _answer(self, conn: Connection, at: Place, eid: str, jid: str | None, *, existed: bool,
                also: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        e = self._show([self._entry(conn, at, eid)], node_index(conn), conn)[0]
        job = jid and self._jobs(conn, at, "j.job_id = CAST(:j AS uuid)", {"j": jid}, 1)[0]
        return {"entry": e, "job": job or e["last_job"], "already_there": existed, "also_in": also or []}

    def _jobs(self, conn: Connection, at: Place, where: str, params: dict[str, Any], limit: int) -> list[dict[str, Any]]:
        rows = conn.execute(text(
            f"SELECT {JOB}, e.title, e.status = 'deleted' AS entry_deleted, e.kind, e.brand_id, e.node_id, v.filename, v.byte_size FROM knowledge_feed_jobs j"
            " JOIN knowledge_entries e USING (entry_id) JOIN knowledge_entry_versions v ON v.entry_id = j.entry_id AND v.version = j.version"
            f" WHERE j.tenant_id=:t AND j.level=:l AND {where} ORDER BY j.created_at DESC, j.job_id LIMIT :n"),
            {**params, "t": at.tenant, "l": at.level, "n": limit}).mappings()
        out = []
        for r in rows:
            d = row(r)
            d["what_to_do"] = remedy(d["error_code"])
            d["can_retry"] = not d["entry_deleted"] and d["stage"] in ("failed", "stopped") and d["error_code"] != "SECRET_REFUSED"
            out.append(d)
        return out

    def _show(self, rows: list[dict[str, Any]], index: dict[str, Any], conn: Connection) -> list[dict[str, Any]]:
        """Entries as pages read them: ``state`` is one plain word for where the entry stands."""
        ids = [str(r["entry_id"]) for r in rows]
        versions = {(str(v["entry_id"]), v["version"]): row(v) for v in conn.execute(text(
            f"SELECT v.entry_id, {VERSION} FROM knowledge_entry_versions v WHERE v.entry_id = ANY(CAST(:i AS uuid[]))"),
            {"i": ids}).mappings()}
        jobs = {str(j["entry_id"]): row(j) for j in conn.execute(text(
            f"SELECT DISTINCT ON (j.entry_id) {JOB} FROM knowledge_feed_jobs j WHERE j.entry_id = ANY(CAST(:i AS uuid[]))"
            " ORDER BY j.entry_id, j.created_at DESC"), {"i": ids}).mappings()}
        now, out = datetime.now(UTC), []
        for r in rows:
            eid, nid = str(r["entry_id"]), str(r["node_id"]) if r["node_id"] else None
            job = jobs.get(eid)
            if job:
                job["what_to_do"] = remedy(job["error_code"])
            cur = versions.get((eid, r["current_version"]))
            if r["status"] in ("archived", "deleted"):
                state = r["status"]
            elif cur is None:
                state = "working" if job and job["stage"] in OPEN else {"review": "waits_for_review", "stopped": "stopped"}.get(
                    (job or {}).get("stage", ""), "failed")
            elif r["valid_until"] is not None and r["valid_until"] <= now:
                state = "expired"
            elif r["valid_from"] is not None and r["valid_from"] > now:
                state = "not_yet_valid"
            else:
                state = "in_use"
            out.append({**row(r), "node_path": path_label(index, nid) if nid in index else None, "state": state, "current": cur,
                        "last_job": job, "scope": "brand" if r["brand_id"] else ("client" if r["level"] == "client" else (
                            "category" if nid else "platform")),
                        "versions": max((v for e, v in versions if e == eid), default=0)})
        return out

    def entries(self, p: Principal, level: str, tenant_id: str | None, *, q: str = "", state: str | None = None, kind: str | None = None,
                node_id: str | None = None, brand_id: str | None = None, agent: str | None = None, tag: str | None = None,
                trust: str | None = None, review: str | None = None, purpose: str | None = None, changed_from: str | None = None,
                changed_until: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        at = self._read(p, level, tenant_id)
        where, par = ["e.tenant_id=:t", "e.level=:l"], {"t": at.tenant, "l": at.level}
        with self.scope(at) as conn:
            index = node_index(conn)
            if q.strip():
                from brain_nexus.memory import search

                pats = search.Query.of(q[:400], search.terms_in_force(conn)).patterns() or ["%" + re.sub(r"[%_\\]", "", q[:100].lower()) + "%"]
                par["pats"] = pats
                where.append("(search_text(e.title || ' ' || coalesce(e.description, '') || ' ' || array_to_string(e.tags, ' ')) LIKE ANY"
                             f"(CAST(:pats AS text[])) OR EXISTS (SELECT 1 FROM {at.table} i WHERE i.entry_id = e.entry_id AND i.entry_version"
                             " = e.current_version AND i.status IN ('active', 'archived') AND search_text(i.title || ' ' || i.content) LIKE"
                             " ANY(CAST(:pats AS text[]))))")
            states = STATES
            if state:
                if state not in states:
                    raise ClientError(422, "VALIDATION_FAILED", "state must be one of: " + ", ".join(states))
                where.append(states[state])
            else:
                where.append("e.status <> 'deleted'")
            for name, value, sql in (("kind", kind, "e.kind = :kind"), ("brand", brand_id, "e.brand_id = :brand"),
                                     ("agent", agent, "(cardinality(e.agents) = 0 OR :agent = ANY(e.agents))"),
                                     ("tag", (tag or "").strip().lower(), ":tag = ANY(e.tags)"), ("trust", trust, "e.trust = :trust"),
                                     ("purpose", purpose, "e.purpose = :purpose"),
                                     ("since", _when(changed_from, "changed_from"), "e.updated_at >= :since"),
                                     ("before", _when(changed_until, "changed_until"), "e.updated_at <= :before"),
                                     ("review", review, "EXISTS (SELECT 1 FROM knowledge_entry_versions v WHERE v.entry_id = e.entry_id"
                                                        " AND v.version = e.current_version AND v.review_state = :review)")):
                if value:
                    par[name] = value
                    where.append(sql)
            if node_id:
                par["nodes"] = sorted(subtree(index, uuid_or_422(node_id, "node_id")))
                where.append("e.node_id = ANY(CAST(:nodes AS uuid[]))")
            cond = " AND ".join(where)
            total = conn.execute(text(f"SELECT count(*) FROM knowledge_entries e WHERE {cond}"), par).scalar_one()
            rows = [dict(r) for r in conn.execute(text(
                f"SELECT {ENTRY} FROM knowledge_entries e WHERE {cond} ORDER BY e.updated_at DESC, e.entry_id LIMIT :n OFFSET :o"),
                {**par, "n": max(1, min(limit, 200)), "o": max(0, offset)}).mappings()]
            out = self._show(rows, index, conn)
            counts = {k: conn.execute(text(f"SELECT count(*) FROM knowledge_entries e WHERE e.tenant_id=:t AND e.level=:l AND {v}"),
                                      {"t": at.tenant, "l": at.level}).scalar_one() for k, v in states.items()}
            shut = []
            if at.level == "client":  # a brand uses what was fed for the whole client only after the client's administrator allowed it
                shut = [dict(r) for r in conn.execute(text(
                    "SELECT b.brand_id, b.name, EXISTS (SELECT 1 FROM brand_knowledge_grants g WHERE g.brand_id = b.brand_id AND g.status = 'active')"
                    " AS partly FROM brands b WHERE b.tenant_id=:t AND (CAST(:own AS text) IS NULL OR b.brand_id = :own) AND NOT EXISTS (SELECT 1"
                    " FROM brand_knowledge_grants g WHERE g.brand_id = b.brand_id AND g.status = 'active' AND g.node_id IS NULL)"
                    " ORDER BY b.name LIMIT 200"), {"t": at.tenant, "own": p.scope.brand_id}).mappings()]
        return {"brands_without_access": shut, "level": level, "tenant_id": at.tenant, "entries": out, "total": total, "counts": counts,
                "may_feed": {"all": self._may(p, level, tenant_id, None), "brand_id": p.scope.brand_id if p.scope.brand_id and self._may(
                    p, level, tenant_id, p.scope.brand_id) else None}}

    def _may(self, p: Principal, level: str, tenant_id: str | None, brand_id: str | None) -> bool:
        try:
            self._write(p, level, tenant_id, brand_id)
        except ClientError:
            return False
        return True

    def jobs(self, p: Principal, level: str, tenant_id: str | None, *, batch_id: str | None = None, open_only: bool = False,
             limit: int = 50) -> dict[str, Any]:
        at = self._read(p, level, tenant_id)
        where, par = "true", {}
        if batch_id:
            where, par = "j.batch_id = CAST(:b AS uuid)", {"b": uuid_or_422(batch_id, "batch_id")}
        if open_only:
            where += " AND j.finished_at IS NULL"
        with self.scope(at) as conn:
            return {"jobs": self._jobs(conn, at, where, par, max(1, min(limit, 200))),
                    "waiting": conn.execute(text("SELECT count(*) FROM knowledge_feed_jobs WHERE tenant_id=:t AND level=:l AND finished_at"
                                                 " IS NULL"), {"t": at.tenant, "l": at.level}).scalar_one()}

    def entry(self, p: Principal, level: str, tenant_id: str | None, entry_id: str, *, version: int | None = None) -> dict[str, Any]:
        """One entry with all versions, the sections of one of them and what used it."""
        at = self._read(p, level, tenant_id)
        with self.scope(at) as conn:
            index = node_index(conn)
            e = self._show([self._entry(conn, at, entry_id)], index, conn)[0]
            eid = e["entry_id"]
            e["history"] = [row(v) for v in conn.execute(text(
                f"SELECT {VERSION} FROM knowledge_entry_versions v WHERE v.entry_id=:e ORDER BY v.version DESC"), {"e": eid}).mappings()]
            shown = version or e["current_version"] or e["history"][0]["version"]
            e["shown_version"] = shown
            e["sections"] = [row(r) for r in conn.execute(text(
                f"SELECT i.item_id, i.section, i.title, i.content, i.status, i.quarantine_reason, i.topics FROM {at.table} i JOIN"
                " knowledge_entry_versions v ON v.entry_id = i.entry_id AND v.version = i.entry_version WHERE i.entry_id=:e AND"
                " i.entry_version=:v AND v.sections @> jsonb_build_array(jsonb_build_object('item_id', i.item_id::text))"
                " ORDER BY i.section"), {"e": eid, "v": shown}).mappings()]
            e["jobs"] = self._jobs(conn, at, "j.entry_id = CAST(:e AS uuid)", {"e": eid}, 20)
            may_write = self._may(p, level, tenant_id, e["brand_id"])
            body = "\n".join([e["title"], *(x["content"] for x in e["sections"])])[:200_000]
            e["language"] = None if (lang := language_of(body)) == NOT_REPORTED else lang
            may_be = sorted(index) if level == "shared" else authorized_set(index, authorized_roots(conn, at.tenant))
            e["may_belong_to"] = [] if e["node_id"] or e["status"] == "deleted" else [
                {**s, "path": path_label(index, s["node_id"])} for s in suggest(index, may_be, body)]
            v = next(x for x in e["history"] if x["version"] == shown)
            mine = is_same_person(conn, at.tenant, p, v["created_by"])
        e["used_by"] = self.uses(at, eid, p)
        e["may"] = {"edit": may_write and e["status"] != "deleted", "review": may_write and p.human and v["status"] in ("current", "review")
                    and v["review_state"] == "unreviewed" and not mine}
        return e

    def original(self, p: Principal, level: str, tenant_id: str | None, entry_id: str, version: int) -> tuple[bytes, str, str]:
        at = self._read(p, level, tenant_id)
        with self.scope(at) as conn:
            self._entry(conn, at, entry_id)
            r = conn.execute(text("SELECT original, media_type, filename FROM knowledge_entry_versions WHERE entry_id=:e AND version=:v"),
                             {"e": uuid_or_422(entry_id, "entry_id"), "v": version}).first()
        if r is None or r[0] is None:
            raise ClientError(404, "NOT_FOUND", "the original is not kept (deleted, refused, or read from an address)")
        return bytes(r[0]), r[1], r[2] or f"entry-{version}.txt"

    # ---- what used it -------------------------------------------------------------------------------------------------------
    def uses(self, at: Place, entry_id: str, p: Principal, limit: int = 50) -> list[dict[str, Any]]:
        """The pieces that were given or cited a section of this entry. Each client is read in its own scope; a shared
        entry's list is for the platform administrator, who sees the client's name and not the piece."""
        out: list[dict[str, Any]] = []
        with self.db.scoped(at.tenant) as conn:
            ids = [str(r[0]) for r in conn.execute(text(f"SELECT item_id FROM {at.table} WHERE entry_id=:e"), {"e": entry_id})]
            if not ids:
                return []
            for t in withdrawals._tenants(conn, at.level, at.tenant):
                claim(conn, t)
                brands = [str(b[0]) for b in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t ORDER BY brand_id"), {"t": t})]
                for b in brands if p.scope.brand_id is None else [x for x in brands if x == p.scope.brand_id]:
                    claim(conn, t, b)
                    for r in conn.execute(text(
                            f"SELECT e.execution_id, {withdrawals.piece_title('e')},"
                            " e.status, max(k.created_at) AS used_at, max(k.entry_version) AS version, bool_or(k.usage = 'cited') AS cited"
                            " FROM knowledge_references k JOIN brain_executions e ON e.execution_id = k.execution_id WHERE k.brand_id=:b"
                            " AND k.item_id = ANY(CAST(:i AS text[])) AND k.usage IN ('provided', 'cited') GROUP BY e.execution_id, e.objective,"
                            " e.status ORDER BY used_at DESC LIMIT :n"), {"b": b, "i": ids, "n": limit}).mappings():
                        d = {**row(r), "tenant_id": t, "brand_id": b}
                        if at.level == "shared":
                            d.update(execution_id=None, title=None)
                        out.append(d)
        return sorted(out, key=lambda x: str(x["used_at"]), reverse=True)[:limit]

    # ---- deciding -----------------------------------------------------------------------------------------------------------
    def _items(self, conn: Connection, at: Place, eid: str, version: int, status: str, *, old: str | None = None) -> int:
        """Give the sections of one version a new state. Only the sections the version really consists of."""
        return conn.execute(text(
            f"UPDATE {at.table} i SET status=:s FROM knowledge_entry_versions v WHERE v.entry_id=:e AND v.version=:v AND"
            " i.entry_id = v.entry_id AND i.entry_version = v.version AND i.status <> 'revoked' AND"
            " v.sections @> jsonb_build_array(jsonb_build_object('item_id', i.item_id::text))" + (" AND i.status = :old" if old else "")),
            {"s": status, "e": eid, "v": version, "old": old}).rowcount

    def make_current(self, conn: Connection, at: Place, e: dict[str, Any], version: int) -> None:
        """This version answers questions from now on; the one before it is kept as old."""
        eid = str(e["entry_id"])
        if e["current_version"] is not None and e["current_version"] != version:
            self._items(conn, at, eid, e["current_version"], "old")
            conn.execute(text("UPDATE knowledge_entry_versions SET status='old' WHERE entry_id=:e AND version=:v"),
                         {"e": eid, "v": e["current_version"]})
        refused = e["status"] == "archived" and e["end_reason"] == NOT_APPROVED  # another version ends that state
        self._items(conn, at, eid, version, "archived" if e["status"] == "archived" and not refused else "active")
        conn.execute(text("UPDATE knowledge_entry_versions SET status='current' WHERE entry_id=:e AND version=:v"), {"e": eid, "v": version})
        conn.execute(text("UPDATE knowledge_entries SET current_version=:v, updated_at=now()" + (
            ", status='active', ended_by=NULL, ended_at=NULL, end_reason=NULL" if refused or e["status"] == "preparing" else "")
            + " WHERE entry_id=:e"), {"e": eid, "v": version})

    def _change(self, p: Principal, level: str, tenant_id: str | None, entry_id: str) -> tuple[Place, dict[str, Any]]:
        """The entry, after the caller was found to be allowed to change it."""
        at = self._read(p, level, tenant_id)
        with self.scope(at) as conn:
            e = self._entry(conn, at, entry_id)
        at = self._write(p, level, tenant_id, e["brand_id"])
        if e["status"] == "deleted":
            raise ClientError(409, "INVALID_STATE", "this entry was deleted")
        return at, e

    def edit(self, p: Principal, level: str, tenant_id: str | None, entry_id: str, d: dict[str, Any]) -> dict[str, Any]:
        at, e = self._change(p, level, tenant_id, entry_id)
        d = {k: v for k, v in d.items() if v is not None or k in ("node_id", "brand_id", "valid_from", "valid_until", "description")}
        d = {"node_id": e["node_id"], "brand_id": e["brand_id"], "title": e["title"], "description": e["description"], "tags": e["tags"],
             "agents": e["agents"], "owner": e["owner"], "trust": e["trust"], "permission_basis": e["permission_basis"],
             "valid_from": e["valid_from"], "valid_until": e["valid_until"], **d}
        if (d["brand_id"] or None) != e["brand_id"]:
            self._write(p, level, tenant_id, None)  # moving between brands is for the administrator of the client
        moved = (d["brand_id"] or None) != e["brand_id"], (d["node_id"] or None) != (e["node_id"] and str(e["node_id"]))
        if e["purpose"] != "facts" and (moved[0] or (moved[1] and e["purpose"] == "guide")):
            raise ClientError(422, "KEEP_THE_PLACE", "a guide or a text about competitors stays where it was approved; write a new one for the other place")
        with self.scope(at, write=True) as conn:
            self._entry(conn, at, entry_id, lock=True)
            f = self._details(conn, p, at, d)
            if e["kind"] == "image" and len(f["description"] or "") < 10:
                raise ClientError(422, "DESCRIPTION_REQUIRED", "say in a sentence what the picture shows")
            conn.execute(text(
                "UPDATE knowledge_entries SET brand_id=:b, node_id=:n, title=:ti, description=:de, tags=:tg, agents=:ag, owner=:ow,"
                " trust=:tr, permission_basis=:pb, valid_from=:vf, valid_until=:vu, updated_at=now() WHERE entry_id=:e"),
                {"b": f["brand"], "n": f["node"], "ti": f["title"], "de": f["description"], "tg": f["tags"], "ag": f["agents"],
                 "ow": f["owner"], "tr": f["trust"], "pb": f["basis"], "vf": f["from"], "vu": f["until"], "e": e["entry_id"]})
            for t in ("knowledge_entry_versions", "knowledge_feed_jobs"):
                conn.execute(text(f"UPDATE {t} SET brand_id=:b WHERE entry_id=:e AND brand_id IS DISTINCT FROM :b"),
                             {"b": f["brand"], "e": e["entry_id"]})
            conn.execute(text(
                f"UPDATE {at.table} SET node_id=:n, agents=:ag, trust=:tr, permission_basis=:pb, valid_from=:vf, expires_at=:vu,"
                " source_label=:ti" + (", brand_id=:b" if at.level == "client" else "") + " WHERE entry_id=:e AND status <> 'revoked'"),
                {"n": f["node"], "ag": f["agents"], "tr": f["trust"], "pb": f["basis"], "vf": f["from"], "vu": f["until"],
                 "ti": f["title"][:200], "b": f["brand"], "e": e["entry_id"]})
            self.audit(conn, p, at, "entry_edited", str(e["entry_id"]), {"entry_id": str(e["entry_id"]), "changed": sorted(
                k for k, new in (("brand_id", f["brand"]), ("title", f["title"]), ("trust", f["trust"]), ("agents", f["agents"]),
                                 ("tags", f["tags"]), ("owner", f["owner"]), ("valid_from", f["from"]), ("valid_until", f["until"]),
                                 ("description", f["description"]), ("permission_basis", f["basis"])) if new != e[k])
                + (["node_id"] if f["node"] != (str(e["node_id"]) if e["node_id"] else None) else []),
                **({"licence": [e["permission_basis"], f["basis"]]} if f["basis"] != e["permission_basis"] else {})})
        if e["kind"] == "image" and f["description"] != e["description"]:
            return self.again(p, level, tenant_id, entry_id)["entry"]  # the description is what is searched
        return self.entry(p, level, tenant_id, entry_id)

    def new_version(self, p: Principal, level: str, tenant_id: str | None, entry_id: str, d: dict[str, Any], *,
                    request_key: str | None = None) -> dict[str, Any]:
        """The version in use keeps answering until the new one is ready."""
        at, e = self._change(p, level, tenant_id, entry_id)
        got = self._content({**d, "description": d.get("description") or e["description"]})
        if got["kind"] == "address" or (got["kind"] == "image") != (e["kind"] == "image"):
            raise ClientError(422, "VALIDATION_FAILED", "a new version is a file or text of the same kind; an address is refreshed instead")
        sha = hashlib.sha256(got["data"]).hexdigest()
        with self.scope(at, write=True) as conn:
            e = self._entry(conn, at, entry_id, lock=True)
            eid = str(e["entry_id"])
            if request_key and (old := conn.execute(text("SELECT job_id FROM knowledge_feed_jobs WHERE tenant_id=:t AND request_key=:k AND"
                                                         " entry_id=:e"), {"t": at.tenant, "k": request_key, "e": eid}).scalar()) is not None:
                return self._answer(conn, at, eid, str(old), existed=False)
            newest = conn.execute(text("SELECT max(version) FROM knowledge_entry_versions WHERE entry_id=:e"), {"e": eid}).scalar()
            if d.get("after_version") is not None and d["after_version"] != newest:
                raise ClientError(409, "VERSION_CONFLICT", f"somebody added version {newest} in the meantime; read it first", {"version": newest})
            if (same := conn.execute(text("SELECT version FROM knowledge_entry_versions WHERE entry_id=:e AND sha256=:h AND status IN"
                                          " ('current', 'old', 'review')"), {"e": eid, "h": sha}).scalar()) is not None:
                raise ClientError(409, "SAME_AS_BEFORE", f"this is exactly version {same}", {"version": same})
            jid = self._version(conn, p, at, eid, e["brand_id"], got, sha, action="new_version", key=request_key, note=d.get("note"))
            self.audit(conn, p, at, "version_fed", eid, {"entry_id": eid, "sha256": sha, "note": d.get("note")})
            return self._answer(conn, at, eid, jid, existed=False)

    def again(self, p: Principal, level: str, tenant_id: str | None, entry_id: str) -> dict[str, Any]:
        """Read the newest version once more; an address is fetched again as a new version."""
        at, e = self._change(p, level, tenant_id, entry_id)
        with self.scope(at, write=True) as conn:
            e = self._entry(conn, at, entry_id, lock=True)
            eid = str(e["entry_id"])
            last = conn.execute(text("SELECT version, status, original IS NOT NULL FROM knowledge_entry_versions WHERE entry_id=:e ORDER BY"
                                     " (version = :c) DESC NULLS LAST, version DESC LIMIT 1"), {"e": eid, "c": e["current_version"]}).one()
            newest = conn.execute(text("SELECT version, status, original IS NOT NULL FROM knowledge_entry_versions WHERE entry_id=:e"
                                       " ORDER BY version DESC LIMIT 1"), {"e": eid}).one()
            use = newest if newest[1] in ("failed", "preparing") else last
            if e["kind"] == "address":
                if use[1] in ("failed", "preparing"):
                    jid = self._job(conn, p, at, eid, e["brand_id"], use[0], "refresh")
                else:
                    got = {"media": "text/uri-list", "filename": None, "data": b"", "url": e["source_url"]}
                    sha = hashlib.sha256(f"{e['source_url']}#{uuid.uuid4()}".encode()).hexdigest()  # replaced by the hash of the page
                    jid = self._version(conn, p, at, eid, e["brand_id"], got, sha, action="refresh")
            elif not use[2]:
                raise ClientError(409, "ORIGINAL_MISSING", "the original is not kept; add the file again as a new version")
            else:
                jid = self._job(conn, p, at, eid, e["brand_id"], use[0], "again")
            self.audit(conn, p, at, "entry_read_again", eid, {"entry_id": eid, "version": use[0]})
            return self._answer(conn, at, eid, jid, existed=False)

    def retry(self, p: Principal, level: str, tenant_id: str | None, job_id: str) -> dict[str, Any]:
        at = self._read(p, level, tenant_id)
        with self.scope(at) as conn:
            found = self._jobs(conn, at, "j.job_id = CAST(:j AS uuid)", {"j": uuid_or_422(job_id, "job_id")}, 1)
        if not found:
            raise ClientError(404, "NOT_FOUND", "this job does not exist here")
        if not found[0]["can_retry"]:
            raise ClientError(409, "INVALID_STATE", "only failed or stopped work can be tried again")
        return self.again(p, level, tenant_id, found[0]["entry_id"])

    def stop(self, p: Principal, level: str, tenant_id: str | None, job_id: str) -> dict[str, Any]:
        at = self._read(p, level, tenant_id)
        jid = uuid_or_422(job_id, "job_id")
        with self.scope(at) as conn:
            found = self._jobs(conn, at, "j.job_id = CAST(:j AS uuid)", {"j": jid}, 1)
        if not found:
            raise ClientError(404, "NOT_FOUND", "this job does not exist here")
        at = self._write(p, level, tenant_id, found[0]["brand_id"])
        with self.scope(at, write=True) as conn:
            done = conn.execute(text(
                "UPDATE knowledge_feed_jobs SET stage='stopped', finished_at=now(), updated_at=now(), lease_until=NULL, history = history ||"
                " CAST(:h AS jsonb) WHERE job_id=:j AND finished_at IS NULL RETURNING entry_id, version"),
                {"j": jid, "h": json.dumps([{"stage": "stopped", "at": now_iso(), "by": p.actor_id}])}).first()
            if done is None:
                raise ClientError(409, "INVALID_STATE", "this work has already ended")
            conn.execute(text("UPDATE knowledge_entry_versions SET status='failed' WHERE entry_id=:e AND version=:v AND status='preparing'"),
                         {"e": done[0], "v": done[1]})
            self.audit(conn, p, at, "work_stopped", str(done[0]), {"job_id": jid, "entry_id": str(done[0])})
            return self._jobs(conn, at, "j.job_id = CAST(:j AS uuid)", {"j": jid}, 1)[0]

    def use_version(self, p: Principal, level: str, tenant_id: str | None, entry_id: str, version: int, reason: str) -> dict[str, Any]:
        """Back to an earlier version. Its approval counts again; nothing is read anew."""
        at, _ = self._change(p, level, tenant_id, entry_id)
        with self.scope(at, write=True) as conn:
            e = self._entry(conn, at, entry_id, lock=True)
            v = conn.execute(text("SELECT status FROM knowledge_entry_versions WHERE entry_id=:e AND version=:v"),
                             {"e": e["entry_id"], "v": version}).scalar()
            if v is None:
                raise ClientError(404, "NOT_FOUND", "this version does not exist")
            if v != "old":
                raise ClientError(409, "INVALID_STATE", "only an earlier version that was in use can be used again")
            before = e["current_version"]
            self.make_current(conn, at, e, version)
            self.audit(conn, p, at, "version_used_again", str(e["entry_id"]), {"entry_id": str(e["entry_id"]), "from": before, "to": version,
                                                                              "reason": reason[:500]})
        return self.entry(p, level, tenant_id, entry_id)

    def review(self, p: Principal, level: str, tenant_id: str | None, entry_id: str, version: int, decision: str,
               note: str | None) -> dict[str, Any]:
        """Another person approves a version (it may then support a statement), or refuses it (it is taken out of use). For a
        version that was held back because of its text, an approval also puts it into use."""
        at, _ = self._change(p, level, tenant_id, entry_id)
        if not p.human:
            raise ClientError(403, "HUMAN_REQUIRED", "a person decides")
        with self.scope(at, write=True) as conn:
            e = self._entry(conn, at, entry_id, lock=True)
            v = conn.execute(text("SELECT status, review_state, created_by FROM knowledge_entry_versions WHERE entry_id=:e AND version=:v"
                                  " FOR UPDATE"), {"e": e["entry_id"], "v": version}).mappings().first()
            if v is None:
                raise ClientError(404, "NOT_FOUND", "this version does not exist")
            if is_same_person(conn, at.tenant, p, v["created_by"]):
                raise ClientError(403, SELF_APPROVAL, "the person who added a version cannot decide about it")
            if v["status"] not in ("current", "review") or v["review_state"] != "unreviewed":
                raise ClientError(409, "INVALID_STATE", "this version is not waiting for a decision")
            held, good = v["status"] == "review", decision == "approve"
            odd = held and conn.execute(text(f"SELECT 1 FROM {at.table} WHERE entry_id=:e AND entry_version=:v AND status='quarantined' LIMIT 1"),
                                        {"e": e["entry_id"], "v": version}).first() is not None
            if odd and good and len((note or "").strip()) < 10:
                raise ClientError(422, "NOTE_REQUIRED", "say why this text may be used")
            state = "approved" if good else "rejected"
            par = {"s": state, "a": p.actor_id, "n": (note or "").strip()[:1000] or None, "e": e["entry_id"], "v": version}
            conn.execute(text("UPDATE knowledge_entry_versions SET review_state=:s, reviewed_by=:a, reviewed_at=now(), review_note=:n"
                              " WHERE entry_id=:e AND version=:v"), par)
            conn.execute(text(f"UPDATE {at.table} SET review_state=:s, reviewed_by=:a, reviewed_at=now() WHERE entry_id=:e AND"
                              " entry_version=:v AND status <> 'revoked'"), par)
            if good and held:
                self.make_current(conn, at, e, version)
            elif not good:
                self._items(conn, at, str(e["entry_id"]), version, "old")
                conn.execute(text("UPDATE knowledge_entry_versions SET status='failed' WHERE entry_id=:e AND version=:v"), par)
                if not held or e["current_version"] is None:  # nothing is in use until somebody goes back or adds a version
                    conn.execute(text("UPDATE knowledge_entries SET status='archived', ended_by=:a, ended_at=now(), end_reason=:why,"
                                      " updated_at=now() WHERE entry_id=:e AND status IN ('active', 'preparing')"), {**par, "why": NOT_APPROVED})
            self.audit(conn, p, at, "version_reviewed", str(e["entry_id"]), {"entry_id": str(e["entry_id"]), "version": version,
                                                                            "decision": decision, "note": par["n"]})
        return self.entry(p, level, tenant_id, entry_id)

    def archive(self, p: Principal, level: str, tenant_id: str | None, entry_id: str, reason: str) -> dict[str, Any]:
        at, _ = self._change(p, level, tenant_id, entry_id)
        with self.scope(at, write=True) as conn:
            e = self._entry(conn, at, entry_id, lock=True)
            if e["status"] != "active":
                raise ClientError(409, "INVALID_STATE", "only an entry in use can be archived")
            self._items(conn, at, str(e["entry_id"]), e["current_version"], "archived", old="active")
            conn.execute(text("UPDATE knowledge_entries SET status='archived', ended_by=:a, ended_at=now(), end_reason=:r, updated_at=now()"
                              " WHERE entry_id=:e"), {"a": p.actor_id, "r": reason[:500], "e": e["entry_id"]})
            self.audit(conn, p, at, "entry_archived", str(e["entry_id"]), {"entry_id": str(e["entry_id"]), "reason": reason[:500]})
        return self.entry(p, level, tenant_id, entry_id)

    def bring_back(self, p: Principal, level: str, tenant_id: str | None, entry_id: str) -> dict[str, Any]:
        at, _ = self._change(p, level, tenant_id, entry_id)
        with self.scope(at, write=True) as conn:
            e = self._entry(conn, at, entry_id, lock=True)
            state = conn.execute(text("SELECT status FROM knowledge_entry_versions WHERE entry_id=:e AND version=:v"),
                                 {"e": e["entry_id"], "v": e["current_version"]}).scalar()
            if e["status"] != "archived":
                raise ClientError(409, "INVALID_STATE", "only an archived entry can be brought back")
            if state != "current":
                raise ClientError(409, "VERSION_NEEDED", "its last version was not approved; add a new version or go back to an earlier one")
            self._items(conn, at, str(e["entry_id"]), e["current_version"], "active", old="archived")
            conn.execute(text("UPDATE knowledge_entries SET status='active', ended_by=NULL, ended_at=NULL, end_reason=NULL, updated_at=now()"
                              " WHERE entry_id=:e"), {"e": e["entry_id"]})
            self.audit(conn, p, at, "entry_brought_back", str(e["entry_id"]), {"entry_id": str(e["entry_id"])})
        return self.entry(p, level, tenant_id, entry_id)

    def consequence(self, p: Principal, level: str, tenant_id: str | None, entry_id: str) -> dict[str, Any]:
        """What a deletion does, counted now, before anybody confirms it."""
        at, e = self._change(p, level, tenant_id, entry_id)
        used = self.uses(at, str(e["entry_id"]), p, limit=1000)
        with self.scope(at) as conn:
            n = conn.execute(text("SELECT count(*), coalesce(sum(byte_size), 0) FROM knowledge_entry_versions WHERE entry_id=:e"),
                             {"e": e["entry_id"]}).one()
            copies = ai_use.copies_of(conn, at.tenant, "entry_id", e["entry_id"]) if at.level == "client" else []
        return {"entry_id": str(e["entry_id"]), "title": e["title"], "versions": n[0], "bytes": int(n[1]), "pieces": len(used),
                "clients": len({u["tenant_id"] for u in used}), "brands": len({u["brand_id"] for u in used}),
                "text": ("The files, their text and their search passages are removed for good. The title, the hash and who did what stay in"
                         " the record. " + (f"{len(used)} piece(s) were made with this knowledge; they wait until another person releases them."
                                            if used else "No piece was made with this knowledge.")
                         + (" What was shared from it with every client is taken back, and its words are removed, too." if copies else ""))}

    def delete(self, p: Principal, level: str, tenant_id: str | None, entry_id: str, reason: str) -> dict[str, Any]:
        at, _ = self._change(p, level, tenant_id, entry_id)
        ledger: list[dict[str, Any]] = []
        held = 0
        with self.scope(at, write=True) as conn:
            e = self._entry(conn, at, entry_id, lock=True)
            eid = str(e["entry_id"])
            if at.level == "client":  # offers first, then texts, in the order of a decision about an offer: neither waits for the other
                conn.execute(text("SELECT p.promotion_id FROM knowledge_promotions p JOIN client_intelligence_items i ON i.item_id = p.client_item_id"
                                  " WHERE i.entry_id=:e ORDER BY p.promotion_id FOR UPDATE OF p"), {"e": eid})
            conn.execute(text("UPDATE knowledge_feed_jobs SET stage='stopped', finished_at=now(), updated_at=now(), lease_until=NULL,"
                              " history = history || CAST(:h AS jsonb) WHERE entry_id=:e AND finished_at IS NULL"),
                         {"e": eid, "h": json.dumps([{"stage": "stopped", "at": now_iso(), "by": p.actor_id}])})
            ids = [str(r[0]) for r in conn.execute(text(
                f"UPDATE {at.table} SET status='revoked', revoked_by=:a, revoked_at=now(), revoke_reason=:r, title='(deleted)',"
                " content='(deleted)', content_sha256=encode(sha256(convert_to(item_id::text, 'UTF8')), 'hex'), topics='{}', entities='[]',"
                " classification=NULL WHERE entry_id=:e RETURNING item_id"), {"a": p.actor_id, "r": reason[:500], "e": eid})]
            conn.execute(text("UPDATE knowledge_chunks SET content='(deleted)' WHERE tenant_id=:t AND level=:l AND item_id = ANY(CAST(:i AS"
                              " uuid[]))"), {"t": at.tenant, "l": at.level, "i": ids})
            conn.execute(text("UPDATE knowledge_entry_versions SET status='erased', original=NULL, sections='[]', measured='{}' WHERE"
                              " entry_id=:e"), {"e": eid})
            conn.execute(text("UPDATE knowledge_entries SET status='deleted', ended_by=:a, ended_at=now(), end_reason=:r, description=NULL,"
                              " updated_at=now() WHERE entry_id=:e"), {"a": p.actor_id, "r": reason[:500], "e": eid})
            self.audit(conn, p, at, "entry_deleted", eid, {"entry_id": eid, "reason": reason[:500], "sections": len(ids)})
            for i in ids:
                got, n = withdrawals.hold_item(conn, self.settings, level=at.level, item_id=i, tenant=at.tenant, actor_id=p.actor_id,
                                               reason=reason)
                ledger += got
                held += n
            if at.level == "client":
                ledger += withdrawals.end_copies(conn, self.settings, tenant=at.tenant, item_ids=ids)
                withdrawals.take_out_words(conn, tenant=at.tenant, item_ids=ids)
        withdrawals.publish(self.settings, ledger)
        return {"entry_id": eid, "status": "deleted", "held": held}


def _first_line(data: bytes) -> str:
    return next((x.strip("# ").strip()[:120] for x in data.decode("utf-8", "replace").splitlines() if x.strip("# ").strip()), "")


__all__ = ["FILES", "Library", "MAX_FILE", "MAX_TEXT_FILE", "Place", "REMEDY", "file_type", "is_platform_admin", "now_iso", "remedy"]

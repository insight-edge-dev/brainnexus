"""Mission 45 (operator-approved beyond RC4; sandbox, pre-T00): the work on what people feed.

One stored job per version: queued, extracting, checking, indexing, then ready, waits for review or failed. A worker takes a
job with a lease; every step first proves that the lease is still its own, and the index is written in one transaction, so a
worker that stops in the middle leaves the job for the next one and nothing half done. The core worker runs ``start_feed_loop``;
an installation without a separate worker lets the API do the job right after its answer (``work_off``).

What is stored is the person's own text. Nothing in it is ever followed: text that reads like an instruction to a program is
held back until another person decides, text that holds a password or key is refused and not kept.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import re
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.connectors import document_parse as dp
from brain_nexus.connectors import safe_parse as sp
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.clients import claim
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.taxonomy import audit_event, node_index
from brain_nexus.memory import enrichment
from brain_nexus.memory.embeddings import SyntheticHashingEmbedder, vec_literal
from brain_nexus.memory.library import WAITS, Library, Place, _when, now_iso

_LOG = logging.getLogger("brain_nexus.knowledge_feed")
LEASE = timedelta(minutes=4)
TRIES = 3
MAX_SECTIONS, SECTION = 400, 6000
EVERY_S = 2.0


class Failed(Exception):
    """The file itself is the reason: trying again without a change gives the same result."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class LeaseLost(Exception):
    pass


HOLDS_NUMBER = "holds the number of an identity document or a payment card"


@dataclass
class Text:
    sections: list[tuple[str, str]]
    extractor: str
    measured: dict[str, Any]
    truncated: bool
    title: str = ""


# ---- what is about persons ------------------------------------------------------------------------------------------------------
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<![\w.])(?:(?:\+91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}|\+\d{1,3}(?:[\s-]?\d{2,5}){2,4})(?![\w])")
_TWELVE = re.compile(r"(?<![\w-])[2-9]\d{3}([\s-]?)\d{4}\1\d{4}(?![\w-])")
_TAX_ID = re.compile(r"\b[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z]\b")
_CARD = re.compile(r"(?<![\w-])\d(?:[ -]?\d){12,18}(?![\w-])")
_D = ("0123456789", "1234067895", "2340178956", "3401289567", "4012395678", "5987604321", "6598710432", "7659821043", "8765932104", "9876543210")
_P = ("0123456789", "1576283094", "5803796142", "8916043527", "9453126870", "4286573901", "2793806415", "7046913258")


def _verhoeff(digits: str) -> bool:
    c = 0
    for i, d in enumerate(reversed(digits)):
        c = int(_D[c][int(_P[i % 8][int(d)])])
    return c == 0


def _luhn(digits: str) -> bool:
    return len(set(digits)) > 1 and sum(sum(divmod(int(d) * (1 + i % 2), 10)) for i, d in enumerate(reversed(digits))) % 10 == 0


def personal(body: str) -> dict[str, int]:
    """How many different details of persons a text names. Numbers of an identity document or of a payment card count only
    when their check digit is right. The details themselves are never returned."""
    plain = lambda s: re.sub(r"\D", "", s)  # noqa: E731
    cards = {plain(m[0]) for m in _CARD.finditer(body) if _luhn(plain(m[0]))}
    ids = {plain(m[0]) for m in _TWELVE.finditer(body) if _verhoeff(plain(m[0]))} | {m[0] for m in _TAX_ID.finditer(body)}
    phones = {plain(m[0])[-10:] for m in _PHONE.finditer(body)}
    found = {"emails": len({m[0].lower() for m in _EMAIL.finditer(body)}), "phones": len(phones), "id_numbers": len(ids), "card_numbers": len(cards)}
    return {k: n for k, n in found.items() if n}


# ---- how well a file could be read ------------------------------------------------------------------------------------------------
_BROKEN = re.compile(r"[\ufffd\ue000-\uf8ff]|\(cid:\d+\)")


def reading(got: Text) -> dict[str, Any]:
    """Counted, not guessed: pages or slides that gave no text, and signs the file does not explain. PROPOSED limits: from half
    of the pages or a tenth of the signs on it is "poor"; from a tenth of the pages, a hundredth of the signs or when only the
    beginning was read, "partly"."""
    m, body = got.measured, "".join(b for _, b in got.sections)
    total = int(m.get("pages") or m.get("slides") or 0)
    without = sum(int(m.get(k) or 0) for k in ("pages_without_text", "pages_unreadable", "slides_without_text"))
    empty, broken = without / total if total else 0.0, len(_BROKEN.findall(body)) / max(len(body), 1)
    state = "poor" if empty >= 0.5 or broken >= 0.1 else "partly" if empty >= 0.1 or broken >= 0.01 or got.truncated else "complete"
    return {"state": state, "of": total, "without_text": without, "broken_signs": round(broken, 3)}


# ---- the text of a file -----------------------------------------------------------------------------------------------------
def _split(title: str, body: str) -> list[tuple[str, str]]:
    """Sections of a size that can be quoted. Paragraphs stay whole where they can."""
    from brain_nexus.sandbox.knowledge_collectors import _parts

    out: list[tuple[str, str]] = []
    for head, part in _parts(title, body):
        if len(part) <= SECTION:
            out.append((head, part))
            continue
        cur, n = "", 0
        for para in part.split("\n\n"):
            for piece in [para[i:i + SECTION] for i in range(0, len(para), SECTION)]:
                if cur and len(cur) + len(piece) + 2 > SECTION:
                    n += 1
                    out.append((f"{head} ({n})", cur))
                    cur = ""
                cur = f"{cur}\n\n{piece}".strip()
        if cur:
            out.append((f"{head} ({n + 1})", cur))
    return out


def _colours(m: dict[str, Any]) -> str:
    return ", ".join(f"{c['colour']} ({round(c['share'] * 100)} %)" for c in m.get("main_colours") or [])


def read_text(media: str, data: bytes, title: str, description: str | None, kind: str, *, isolation: str = "subprocess") -> Text:
    """The sections of one stored file, or ``Failed`` with a reason a person can act on."""
    from brain_nexus.sandbox.knowledge_collectors import docx_text

    lim = dp.DocumentLimits()
    measured: dict[str, Any] = {}
    truncated = False
    try:
        if media.startswith("image/"):
            got = dp.read("image", data, lim, isolation=isolation)
            measured = got["measured"]
            facts = f"Measured: {measured['width']} x {measured['height']} points, main colours {_colours(measured)}."
            return Text([(title, f"{(description or '').strip()}\n\n{facts}")], "picture-1", measured, False)
        short = media.rsplit(".", 1)[-1]
        if media == "application/pdf" or short in ("sheet", "presentation"):
            name = {"application/pdf": "pdf", "sheet": "xlsx", "presentation": "pptx"}[media if media == "application/pdf" else short]
            got = dp.read(name, data, lim, isolation=isolation)
            parts = [x for s in got["sections"] for x in ([(s["title"], s["text"])] if len(s["text"]) <= SECTION else _split(s["title"], s["text"]))]
            measured, truncated, how = got["measured"], got["truncated"], f"{name}-1"
        elif short == "document":
            dp.check_archive(data, lim).close()
            parts, how = _split(title, docx_text(data)), "docx-1"
        elif media == "text/csv":
            try:
                rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
            except (UnicodeDecodeError, csv.Error):
                raise Failed("DOCUMENT_INVALID", "the table is not a readable CSV file in UTF-8") from None
            truncated, measured = len(rows) > lim.rows, {"rows": len(rows)}
            parts, how = [(s["title"], s["text"]) for s in dp.table_sections(title, rows[:lim.rows], lim)], "csv-1"
        elif kind == "transcript" or media in ("application/x-subrip", "text/vtt"):
            body = sp.parse(data, "text/plain", "utf-8", isolation=isolation).text
            timed = dp.transcript_sections(body)
            parts = [(f"{title}, {s['title']}", s["text"]) for s in timed] or _split(title, body)
            how, measured = "transcript-1", {"timed_parts": len(timed)}
        else:
            ctype = {"text/html": "text/html", "application/json": "application/json"}.get(media, "text/plain")
            got_doc = sp.parse(data, ctype, "utf-8", isolation=isolation)
            parts, truncated, how = _split(got_doc.title or title, got_doc.text), got_doc.truncated, f"{ctype.rsplit('/', 1)[-1]}-1"
    except (dp.DocumentRefused, sp.ParseRefused) as e:
        raise Failed(e.code, e.message) from None
    except Exception as e:  # noqa: BLE001 - the older readers raise CollectorError with a code
        if (code := getattr(e, "code", None)) and isinstance(code, str):
            raise Failed(code, getattr(e, "message", str(e))) from None
        raise
    parts = [(dp.clean(t).strip()[:300] or title, dp.clean(b).strip()) for t, b in parts]
    parts = [(t, b) for t, b in parts if b]
    if not parts:
        raise Failed("DOCUMENT_EMPTY", "no text was found in it")
    return Text(parts[:MAX_SECTIONS], how, measured, truncated or len(parts) > MAX_SECTIONS)


# ---- the worker ---------------------------------------------------------------------------------------------------------------
@dataclass
class FeedWorker:
    db: Any
    settings: Any
    name: str = field(default_factory=lambda: f"{socket.gethostname()}:{os.getpid()}:{threading.get_ident()}")
    egress: Any = None
    isolation: str = "subprocess"
    embedder: SyntheticHashingEmbedder = field(default_factory=SyntheticHashingEmbedder)
    after: Callable[[str], None] | None = None  # tests: called when a stage was stored

    def __post_init__(self) -> None:
        self.lib = Library(self.db, self.settings)

    def waiting(self, limit: int = 20) -> list[tuple[str, str, str]]:
        with self.db.engine.begin() as conn:
            return [(r[0], r[1], str(r[2])) for r in conn.execute(text("SELECT tenant_id, level, job_id FROM knowledge_feed_waiting(:n)"),
                                                                  {"n": limit})]

    def run_once(self, limit: int = 20) -> int:
        """Work off what waits now. Returns how many jobs this worker finished."""
        return sum(self.work(Place(level, tenant), jid) is not None for tenant, level, jid in self.waiting(limit))

    # one stage at a time, each in its own transaction and only with a live lease
    def _stage(self, at: Place, jid: str, stage: str, **detail: Any) -> None:
        with self.lib.scope(at, write=True) as conn:
            self._mark(conn, jid, stage, **detail)
        if self.after:
            self.after(stage)

    def _mark(self, conn: Connection, jid: str, stage: str, *, code: str | None = None, why: str | None = None, **detail: Any) -> None:
        ends = stage in ("ready", "review", "failed")
        step = {"stage": stage, "at": now_iso(), **({"code": code} if code else {}), **{k: v for k, v in detail.items() if v is not None}}
        if conn.execute(text(
                "UPDATE knowledge_feed_jobs SET stage=:s, error_code=:c, error_text=:w, updated_at=now(), history = history || CAST(:h AS"
                " jsonb), lease_until = CASE WHEN :ends THEN NULL ELSE now() + CAST(:l AS interval) END, finished_at = CASE WHEN :ends THEN"
                " now() END WHERE job_id=:j AND worker=:me AND finished_at IS NULL AND lease_until > now() RETURNING job_id"),
                {"s": stage, "c": code, "w": (why or "")[:500] or None, "h": json.dumps([step]), "ends": ends, "l": LEASE, "j": jid,
                 "me": self.name}).first() is None:
            raise LeaseLost(jid)

    def work(self, at: Place, jid: str) -> str | None:
        """Take one job and bring it to an end. None: another worker has it, or it is tried again later."""
        with self.lib.scope(at, write=True) as conn:
            job = conn.execute(text(
                "UPDATE knowledge_feed_jobs SET worker=:me, lease_until = now() + CAST(:l AS interval), attempts = attempts + 1,"
                " next_try_at=NULL, updated_at=now() WHERE job_id = (SELECT job_id FROM knowledge_feed_jobs WHERE job_id=:j AND finished_at"
                " IS NULL AND (lease_until IS NULL OR lease_until < now()) FOR UPDATE SKIP LOCKED) RETURNING entry_id, version, attempts,"
                " action, created_by"), {"me": self.name, "l": LEASE, "j": jid}).mappings().first()
        if job is None:
            return None
        try:
            if job["attempts"] > TRIES:
                raise Failed("WORKER_STOPPED", "the work was started several times and never came to an end")
            return self._carry_out(at, jid, dict(job))
        except LeaseLost:
            return None
        except Failed as e:
            return self._fail(at, jid, dict(job), e)
        except Exception as e:  # noqa: BLE001 - the database, the disk or a defect: try again later, then say so
            _LOG.warning("knowledge job stopped: %s", type(e).__name__)
            if job["attempts"] >= TRIES:
                return self._fail(at, jid, dict(job), Failed("WORKER_STOPPED", f"the work stopped {job['attempts']} times ({type(e).__name__})"))
            with self.lib.scope(at, write=True) as conn:
                conn.execute(text("UPDATE knowledge_feed_jobs SET stage='queued', lease_until=NULL, next_try_at = now() + CAST(:w AS interval),"
                                  " updated_at=now(), history = history || CAST(:h AS jsonb) WHERE job_id=:j AND worker=:me AND finished_at IS NULL"),
                             {"w": timedelta(seconds=10 * job["attempts"]), "j": jid, "me": self.name,
                              "h": json.dumps([{"stage": "queued", "at": now_iso(), "again_because": type(e).__name__}])})
            return None

    def _fail(self, at: Place, jid: str, job: dict[str, Any], e: Failed) -> str | None:
        try:
            with self.lib.scope(at, write=True) as conn:
                self._mark(conn, jid, "failed", code=e.code[:64], why=e.message)
                keep = "" if e.code != "SECRET_REFUSED" else ", original=NULL"
                conn.execute(text(f"UPDATE knowledge_entry_versions SET status = CASE status WHEN 'preparing' THEN 'failed' ELSE status END{keep}"
                                  " WHERE entry_id=:e AND version=:v"), {"e": job["entry_id"], "v": job["version"]})
        except LeaseLost:
            return None
        return "failed"

    def _fetch(self, at: Place, url: str) -> tuple[bytes, str, dict[str, Any]]:
        """One page of the web, only through the guarded fetcher (public addresses, allowed hosts, robots.txt)."""
        from brain_nexus.connectors.egress import EgressRefused
        from brain_nexus.sandbox.knowledge_collectors import USER_AGENT, NetworkCollector, default_egress, page_text

        egress = self.egress or default_egress(self.db)
        if egress is None:
            raise Failed("FETCH_OFF", "fetching pages from the internet is switched off on this installation")
        c = NetworkCollector("website_fetch", egress, isolation=self.isolation)
        try:
            if not c._robots(url).can_fetch(USER_AGENT, url):
                raise Failed("ROBOTS_DISALLOWED", "the website does not allow programs to read this page")
            res = c._get(url)
            title, body, published = page_text(res, c._parse(res))
        except (EgressRefused, sp.ParseRefused) as e:
            raise Failed(e.code, e.message) from None
        except Failed:
            raise
        except Exception as e:
            if isinstance(code := getattr(e, "code", None), str):
                raise Failed(code, getattr(e, "message", str(e))) from None
            raise
        if not body.strip():
            raise Failed("DOCUMENT_EMPTY", "the page holds no text")
        return f"# {title}\n\n{body}".encode(), "text/markdown", {
            "page_title": title, "fetched_at": now_iso(), "published_at": format_utc(_when(published, "published_at")) if published else None,
            "test_transport": c.synthetic}

    def _carry_out(self, at: Place, jid: str, job: dict[str, Any]) -> str:
        eid, n = str(job["entry_id"]), job["version"]
        self._stage(at, jid, "extracting")
        with self.lib.scope(at) as conn:
            e = self.lib._entry(conn, at, eid)
            v = dict(conn.execute(text("SELECT media_type, original, created_by FROM knowledge_entry_versions WHERE entry_id=:e AND version=:v"),
                                  {"e": eid, "v": n}).mappings().one())
        page: dict[str, Any] = {}
        data, media = v["original"], v["media_type"]
        if e["kind"] == "address" and job["action"] in ("add", "refresh"):
            data, media, page = self._fetch(at, e["source_url"])
        if data is None:
            raise Failed("ORIGINAL_MISSING", "the original is not kept")
        got = read_text(media, bytes(data), e["title"], e["description"], e["kind"], isolation=self.isolation)
        got.measured.update(page)
        got.title = e["title"][:200]
        self._stage(at, jid, "checking", sections=len(got.sections))
        if any(secret_kinds(f"{t}\n{b}") for t, b in got.sections):
            raise Failed("SECRET_REFUSED", "the text holds something that looks like a password or key; it was not kept")
        from brain_nexus.sandbox.intelligence_collect import instruction_like_text

        got.measured["reading"] = reading(got)
        about = personal("\n".join(f"{t}\n{b}" for t, b in got.sections))
        if about:
            got.measured["personal"] = about
        odd = {i: "reads like an instruction" for i, (t, b) in enumerate(got.sections) if instruction_like_text(f"{t}\n{b}")}
        odd = {i: HOLDS_NUMBER for i, (t, b) in enumerate(got.sections) if personal(f"{t}\n{b}").keys() & {"id_numbers", "card_numbers"}} | odd
        self._stage(at, jid, "indexing", held_back=len(odd) or None)
        end = self._index(at, jid, job, got, odd, bytes(data) if page else None, media)
        if self.after:
            self.after(end)
        return end

    def _index(self, at: Place, jid: str, job: dict[str, Any], got: Text, odd: dict[int, str], fetched: bytes | None, media: str) -> str:
        """Everything that makes the version findable, in one transaction with the end of the job."""
        eid, n = str(job["entry_id"]), job["version"]
        name = got.title
        got.sections = [(t if t.startswith(name) else f"{name}: {t}"[:300], b) for t, b in got.sections]  # found by its title too
        vectors = self.embedder.embed([f"{t}\n{b}" for t, b in got.sections]).vectors
        with self.lib.scope(at, write=True) as conn:
            e = self.lib._entry(conn, at, eid, lock=True)
            v = conn.execute(text("SELECT version, status, review_state, sections, sha256 FROM knowledge_entry_versions WHERE entry_id=:e AND"
                                  " version=:v FOR UPDATE"), {"e": eid, "v": n}).mappings().one()
            index = node_index(conn)
            node = str(e["node_id"]) if e["node_id"] else None
            if fetched is not None:
                sha = hashlib.sha256(fetched).hexdigest()
                cur = conn.execute(text("SELECT version FROM knowledge_entry_versions WHERE entry_id=:e AND sha256=:h AND status='current'"),
                                   {"e": eid, "h": sha}).scalar()
                if cur is not None and cur != n:  # the page says the same as before
                    conn.execute(text("UPDATE knowledge_entry_versions SET status='failed', note='the page had not changed' WHERE entry_id=:e AND"
                                      " version=:v"), {"e": eid, "v": n})
                    conn.execute(text("UPDATE knowledge_entry_versions SET measured = measured || CAST(:m AS jsonb) WHERE entry_id=:e AND"
                                      " version=:c"), {"e": eid, "c": cur, "m": json.dumps({"checked_again_at": now_iso()})})
                    self._mark(conn, jid, "ready", unchanged=True)
                    return "ready"
                conn.execute(text("UPDATE knowledge_entry_versions SET original=:o, media_type=:m, byte_size=:z, sha256=:h WHERE entry_id=:e AND"
                                  " version=:v"), {"o": fetched, "m": media, "z": len(fetched), "h": sha, "e": eid, "v": n})
            before = [s.get("sha") for s in v["sections"]]
            hashes = [hashlib.sha256(f"{t}\n{b}".encode()).hexdigest() for t, b in got.sections]
            if before == hashes and v["status"] in ("current", "old", "review"):  # read again, nothing changed: ids and approval stay
                self._mark(conn, jid, "review" if v["status"] == "review" else "ready", unchanged=True)
                return "review" if v["status"] == "review" else "ready"
            if v["sections"]:
                self.lib._items(conn, at, eid, n, "old")
            sections = []
            for i, ((title, body), vec) in enumerate(zip(got.sections, vectors, strict=True)):
                iid = self._item(conn, at, e, job, i, title, body, vec, media)
                enrichment.apply(conn, level=at.level, tenant=at.tenant, item_id=iid, node_id=node, title=title, content=body,
                                 synthetic=bool(e["synthetic"]), embedder=self.embedder, index=index, dedupe=not odd)
                sections.append({"n": i + 1, "title": title, "chars": len(body), "item_id": iid, "sha": hashes[i],
                                 **({"held_back": True} if i in odd else {})})
            conn.execute(text(
                "UPDATE knowledge_entry_versions SET sections=CAST(:s AS jsonb), extractor=:x, char_count=:c, truncated=:tr,"
                " measured=CAST(:m AS jsonb), status = CASE WHEN status='current' THEN status ELSE 'review' END, review_state='unreviewed',"
                " reviewed_by=NULL, reviewed_at=NULL, review_note=NULL WHERE entry_id=:e AND version=:v"),
                {"s": json.dumps(sections), "x": got.extractor, "c": sum(len(b) for _, b in got.sections), "tr": got.truncated,
                 "m": json.dumps(got.measured), "e": eid, "v": n})
            if odd or e["purpose"] in WAITS:
                why = next((odd[i] for i in sorted(odd, key=lambda i: odd[i] == HOLDS_NUMBER)), None)  # an order in the text is the graver reason
                conn.execute(text(f"UPDATE {at.table} SET status='quarantined', quarantine_reason=:w WHERE entry_id=:e"
                                  " AND entry_version=:v AND item_id = ANY(CAST(:i AS uuid[]))"),
                             {"e": eid, "v": n, "w": why, "i": [s["item_id"] for s in sections] if odd else []})
                if v["status"] == "current":  # the same version read anew now needs a decision: it leaves use until then
                    conn.execute(text("UPDATE knowledge_entry_versions SET status='review' WHERE entry_id=:e AND version=:v"), {"e": eid, "v": n})
                    conn.execute(text("UPDATE knowledge_entries SET current_version=NULL, status='preparing' WHERE entry_id=:e AND status='active'"),
                                 {"e": eid})
                self._mark(conn, jid, "review", held_back=len(odd) or None)
                self._audit(conn, at, job, "version_held_back", {"entry_id": eid, "version": n, "sections": len(odd)})
                return "review"
            self.lib.make_current(conn, at, e, n)
            self._mark(conn, jid, "ready", sections=len(sections), characters=sum(s["chars"] for s in sections))
            self._audit(conn, at, job, "version_ready", {"entry_id": eid, "version": n, "sections": len(sections)})
        return "ready"

    def _audit(self, conn: Connection, at: Place, job: dict[str, Any], event: str, detail: dict[str, Any]) -> None:
        side = "platform" if at.level == "shared" else "client"
        audit_event(conn, self.settings, tenant=at.tenant, actor="system:knowledge-feed", event_type=f"{side}.knowledge.{event}",
                    ref=str(job["entry_id"]), detail={**detail, "asked_by": job["created_by"]})
        claim(conn, at.tenant, platform=at.level == "shared")

    def _item(self, conn: Connection, at: Place, e: dict[str, Any], job: dict[str, Any], i: int, title: str, body: str, vec: Any,
              media: str) -> str:
        shared = at.level == "shared"
        # the text may stand in several entries and versions; what is unique is this section of this version of this entry
        key = hashlib.sha256(f"{e['entry_id']}:{job['version']}:{i}:{time.time_ns()}".encode()).hexdigest()
        return str(conn.execute(text(
            f"INSERT INTO {at.table} (tenant_id, node_id, title, content, content_sha256, {'source_kind' if shared else 'origin, brand_id'},"
            " source_label, permission_basis, external_ref, expires_at, valid_from, status, synthetic, created_by, embedding, space_id, dim,"
            " embedding_synthetic, entry_id, entry_version, section, agents, trust, purpose) VALUES (:t, :n, :ti, :c, :h,"
            f" {chr(39) + 'library' + chr(39) if shared else chr(39) + 'human' + chr(39) + ', :b'}, :sl, :pb, :er, :vu, :vf, 'old', :syn, :a,"
            " CAST(:v AS vector), :sp, :dim, true, :e, :ev, :s, :ag, :tr, :pu) RETURNING item_id"),
            {"t": at.tenant, "n": e["node_id"], "ti": title[:300], "c": body[:20000], "h": key, "b": e["brand_id"], "sl": e["title"][:200],
             "pb": e["permission_basis"], "er": (e["source_url"] or None) and e["source_url"][:500], "vu": e["valid_until"], "vf": e["valid_from"],
             "syn": bool(e["synthetic"]), "a": job["by"] if job.get("by") else self._author(conn, job), "v": vec_literal(vec, len(vec)),
             "sp": self.embedder.embedder_id, "dim": len(vec), "e": e["entry_id"], "ev": job["version"], "s": i + 1, "ag": e["agents"],
             "tr": e["trust"], "pu": e["purpose"]}).scalar_one())

    @staticmethod
    def _author(conn: Connection, job: dict[str, Any]) -> str:
        """Who added the version (not who asked to read it again): the person who may not approve it."""
        job["by"] = conn.execute(text("SELECT created_by FROM knowledge_entry_versions WHERE entry_id=:e AND version=:v"),
                                 {"e": job["entry_id"], "v": job["version"]}).scalar_one()
        return job["by"]


def work_off(db: Any, settings: Any, level: str, tenant: str, job_id: str, *, egress: Any = None) -> None:
    """The one job of a request, where no separate worker runs. Never raises: the job itself says how it ended."""
    try:
        FeedWorker(db, settings, egress=egress).work(Place(level, tenant), job_id)
    except Exception as e:  # noqa: BLE001 - it stays queued and is taken by the next look
        _LOG.warning("knowledge job was not started: %s", type(e).__name__)


def start_feed_loop(db: Any, settings: Any, stop: threading.Event, get: Callable[[str], str | None] = os.environ.get) -> threading.Thread | None:
    if db is None or (get("BN_KNOWLEDGE_FEED_LOOP") or "1").strip().lower() in ("0", "off", "false", "no"):
        return None

    def loop() -> None:
        worker = FeedWorker(db, settings)
        while not stop.is_set():
            done = 0
            try:
                done = worker.run_once()
            except Exception as e:  # noqa: BLE001 - the loop must survive a restart of the database
                _LOG.warning("the look for fed knowledge failed: %s", type(e).__name__)
            stop.wait(0.1 if done else EVERY_S)

    t = threading.Thread(target=loop, name="knowledge-feed", daemon=True)
    t.start()
    return t


__all__ = ["FeedWorker", "Failed", "LEASE", "Text", "read_text", "start_feed_loop", "work_off"]

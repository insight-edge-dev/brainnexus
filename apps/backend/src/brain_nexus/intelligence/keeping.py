"""What is given out, how long words are kept, and what is taken away (Mission 48; PROPOSED ADR-0089).

* ``export``  everything of one company as one file: settings, sources with their approval, pages with their days, statements with the words they rest on, open questions.
              The full text of a page is in it only when the right to keep it was given. It names no account of another client and no key.
* ``sweep``   the words of a page end after the time in the profile; its address, days and check sums stay, and so does an approved statement with its short quote.
* ``remove``  one page: its words and statements are gone here and out of use in the library; it is not read again.
The deletion of a whole client is the platform's own (``core.commercial.privacy``): every table here has its rule there."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, row
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.taxonomy import uuid_or_422
from brain_nexus.intelligence.profiles import Research

GONE, GONE_FACT, FORMAT = "(deleted)", "(deleted) text", "brain-nexus-company-research/1"
MOST = 20_000
LISTS = {
    "sources": "SELECT source_id, url, host, kind, category, name, competitor, found_by, found_at_url, evidence, relevance, terms_url, robots, full_text, state, proposed_at, decided_at,"
               " decision_note, last_read_at FROM ci_sources ORDER BY proposed_at, source_id",
    "pages": "SELECT d.document_id, d.source_id, d.url, d.state, d.state_why, d.title, d.version, d.published_at, d.published_confidence, d.published_how, d.modified_at, d.discovered_at,"
             " d.collected_at, d.checked_at, d.same_as, v.text_sha256, v.language, v.media, v.flags, CASE WHEN s.full_text THEN v.text END AS text FROM ci_documents d JOIN ci_sources s USING"
             " (source_id) LEFT JOIN ci_document_versions v ON v.document_id=d.document_id AND v.version=d.version ORDER BY d.discovered_at, d.document_id",
    "statements": "SELECT fact_id, document_id, document_version, source_id, kind, statement, quote, quote_start, event_from, event_to, event_confidence, subject, topics, entities, relations,"
                  " figures, confidence, extracted_by, also_in, state, held_why, stale_since, stale_why, good_until, decided_at, decision_note, synthetic, created_at FROM ci_facts ORDER BY"
                  " created_at, fact_id",
    "questions": "SELECT gap_id, question, why, times, state, created_at, updated_at FROM ci_gaps ORDER BY created_at, gap_id"}


def sweep(conn: Connection, days: int, now: datetime) -> int:
    """The words of old versions and of old pages. Marked, so nobody takes the missing words for a short page."""
    return conn.execute(text("UPDATE ci_document_versions SET text=:g WHERE text <> :g AND collected_at < :before"), {"g": GONE, "before": now - timedelta(days=days)}).rowcount


class Keeping(Research):
    def export(self, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
        self.writer(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            pr = self.need_profile(conn)
            out: dict[str, Any] = {"format": FORMAT, "made_at": format_utc(self.clock()), "tenant_id": tenant, "brand_id": brand, "profile": pr["settings"].model_dump(mode="json"),
                                   "profile_version": pr["version"]}
            for name, sql in LISTS.items():
                rows = [row(r) for r in conn.execute(text(f"{sql} LIMIT {MOST + 1}")).mappings()]
                out[name], out[f"{name}_cut_off"] = rows[:MOST], len(rows) > MOST
            self.audit(conn, p, tenant, brand, "exported", brand, {k: len(out[k]) for k in LISTS})
        return out

    def remove(self, p: Principal, tenant: str, brand: str, document_id: str, reason: str) -> dict[str, Any]:
        from brain_nexus.intelligence.facts import take_back
        from brain_nexus.memory import withdrawals

        self.writer(p, tenant, brand)
        did = uuid_or_422(document_id, "document_id")
        with self.scope(tenant, brand) as conn:
            st = conn.execute(text("SELECT state FROM ci_documents WHERE document_id=:d FOR UPDATE"), {"d": did}).scalar()
            if st is None:
                raise ClientError(404, "NOT_FOUND", "this page does not exist")
            if st == "deleted":
                raise ClientError(409, "INVALID_STATE", "this page was removed already")
            entries = take_back(conn, self.settings, tenant, brand, "document_id = :x", {"x": did}, p.actor_id, reason)
            items = [str(x) for x in conn.execute(text("SELECT item_id FROM ci_facts WHERE document_id=:d AND item_id IS NOT NULL"), {"d": did}).scalars()]
            n = conn.execute(text("UPDATE ci_facts SET statement=:g, quote=:g, entities='[]', relations='[]', figures='[]' WHERE document_id=:d"), {"g": GONE_FACT, "d": did}).rowcount
            conn.execute(text("UPDATE ci_document_versions SET text=:g WHERE document_id=:d"), {"g": GONE, "d": did})
            conn.execute(text("UPDATE ci_documents SET state='deleted', state_why='REMOVED_BY_PERSON', title=NULL, entry_text=NULL WHERE document_id=:d"), {"d": did})
            self.audit(conn, p, tenant, brand, "page_removed", did, {"document_id": did, "reason": reason, "statements": n, "library_entries": len(items)})
        withdrawals.publish(self.settings, entries)
        return {"document_id": did, "state": "deleted", "statements": n, "pieces_held": len(entries)}


class Pages(Research):
    """The pages that were found, for people: filter, look inside, compare the versions."""

    COLS = ("d.document_id, d.source_id, d.url, d.title, d.state, d.state_why, d.version, d.published_at, d.published_confidence, d.published_how, d.modified_at, d.discovered_at, d.collected_at,"
            " d.checked_at, d.same_as, s.name AS source, s.category, s.competitor, v.language, v.media, v.bytes, v.flags, v.synthetic, v.truncated,"
            " (SELECT count(*) FROM ci_facts f WHERE f.document_id=d.document_id) AS statements")
    FROM = " FROM ci_documents d JOIN ci_sources s USING (source_id) LEFT JOIN ci_document_versions v ON v.document_id=d.document_id AND v.version=d.version"

    def listing(self, p: Principal, tenant: str, brand: str, *, state: str | None = None, source_id: str | None = None, q: str | None = None, date_from: Any = None, date_to: Any = None,
                undated: bool | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        import re

        self.reader(p, tenant, brand)
        w, par = ["true"], {"n": limit, "o": offset}
        for sql, k, v in (("d.state=:state", "state", state), ("d.source_id=CAST(:src AS uuid)", "src", source_id and uuid_or_422(source_id, "source_id")),
                          ("(d.title ILIKE :q OR d.url ILIKE :q)", "q", q and "%" + re.sub(r"([%_\\])", r"\\\1", q) + "%"), ("d.published_at >= CAST(:a AS date)", "a", date_from),
                          ("d.published_at < CAST(:z AS date) + 1", "z", date_to)):
            if v:
                w.append(sql)
                par[k] = v
        if undated is not None:
            w.append("d.published_at IS NULL" if undated else "d.published_at IS NOT NULL")
        where = " AND ".join(w)
        with self.scope(tenant, brand) as conn:
            rows = [row(r) for r in conn.execute(text(f"SELECT {self.COLS}{self.FROM} WHERE {where} ORDER BY d.published_at DESC NULLS LAST, d.discovered_at DESC, d.document_id LIMIT :n OFFSET"
                                                      " :o"), par).mappings()]
            total = conn.execute(text(f"SELECT count(*){self.FROM} WHERE {where}"), par).scalar_one()
            counts = {r[0]: r[1] for r in conn.execute(text("SELECT state, count(*) FROM ci_documents GROUP BY 1"))}
        return {"pages": rows, "total": total, "counts": counts, "may_change": self.may_write(p, tenant, brand)}

    def one(self, p: Principal, tenant: str, brand: str, document_id: str) -> dict[str, Any]:
        self.reader(p, tenant, brand)
        did = uuid_or_422(document_id, "document_id")
        with self.scope(tenant, brand) as conn:
            d = conn.execute(text(f"SELECT {self.COLS}{self.FROM} WHERE d.document_id=:d"), {"d": did}).mappings().first()
            if d is None:
                raise ClientError(404, "NOT_FOUND", "this page does not exist")
            vs = [row(r) for r in conn.execute(text("SELECT version, text, text_sha256, language, media, bytes, reader, truncated, flags, synthetic, collected_at FROM ci_document_versions WHERE"
                                                    " document_id=:d ORDER BY version DESC LIMIT 10"), {"d": did}).mappings()]
        for v in vs:
            v["text"], v["cut_off"] = v["text"][:60_000], len(v["text"]) > 60_000
        return {**row(d), "versions": vs}


__all__ = ["FORMAT", "GONE", "Keeping", "Pages", "sweep"]

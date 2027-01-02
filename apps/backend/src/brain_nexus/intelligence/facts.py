"""Statements about a company with the exact words they rest on (Mission 48; PROPOSED ADR-0089).

Fixed rules take sentences out of a page that name a day, a figure or an event; a model may add more (``by_model``), and only with words that stand in the
page. Everything waits for a person who did not add it. An approved statement becomes an entry of ``client_intelligence_items``, the one store that content is
made from, with its source, right, day and permission for AI. It leaves that store when it is withdrawn, when its source is revoked, when the page says
something else, or when it is too old. Nothing is approved by a program."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, claim, row
from brain_nexus.core.separation import SELF_APPROVAL, own_accounts
from brain_nexus.core.taxonomy import uuid_or_422
from brain_nexus.intelligence import rules as R
from brain_nexus.intelligence.profiles import SYSTEM, CiProfileIn, Research

RULES = "rules-1"
PER_PAGE, BULK = 40, 100
KINDS: tuple[tuple[str, re.Pattern[str]], ...] = tuple((k, re.compile(p, re.I)) for k, p in (
    ("acquisition", r"\b(acquir(?:e[ds]?|ing)|acquisition|takeover|bought|merge[ds]?(?: with)?|merger)\b"),
    ("funding", r"\b(raised|funding round|series [a-h]\b|invested|investment round|ipo\b|went public|listed on)"),
    ("leadership", r"\b(appoint(?:s|ed|ment)|named (?:as )?(?:its |the |new )*(?:chief|ceo|cfo|chair|president|head|director)|resign(?:s|ed)|steps? down|joins? as|ceo|chief executive)\b"),
    ("partnership", r"\b(partner(?:s|ed|ship)?|collaborat\w+|joint venture|agreement with|teams? up)\b"),
    ("launch", r"\b(launch(?:es|ed)?|introduc(?:es|ed)|unveil(?:s|ed)|releas(?:es|ed)|rolled out|now available|opened|founded|established)\b"),
    ("pricing", r"\b(price[sd]?|pricing|fees?|costs?|subscription|discount)\b"),
    ("regulation", r"\b(licen[cs]e[ds]?|regulat(?:or|ed|ion|ory)|authori[sz]ed by|fined|penalt(?:y|ies)|complian(?:ce|t)|circular|directive|registered with|sebi|fca|esma)\b"),
    ("result", r"\b(revenue|profit|turnover|earnings|loss(?:es)?|grew|growth|increased|decreased|users?|customers?|students?|clients?|market share)\b"),
    ("event", r"\b(conference|webinar|award(?:ed|s)?|won|summit|exhibition|ceremony|event)\b")))
_FIGURE = re.compile(r"(?<![\w.])(?:(USD|EUR|GBP|INR|Rs\.?|US\$|[$€£₹])\s?)?(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?(%|per ?cent|percent|million|billion|crore|lakh|thousand|bn|m\b|k\b)?", re.I)
_SCALE = {"million": 1e6, "m": 1e6, "billion": 1e9, "bn": 1e9, "crore": 1e7, "lakh": 1e5, "thousand": 1e3, "k": 1e3}
_NAME = r"[A-Z][\w&.'-]*(?:\s+(?:of|and|&)?\s*[A-Z][\w&.'-]*){0,4}"
_RELATION = tuple((rel, re.compile(p)) for rel, p in (
    ("acquired", rf"({_NAME})\s+(?:has\s+)?(?:acquired|bought|completed the acquisition of)\s+({_NAME})"),
    ("partners with", rf"({_NAME})\s+(?:has\s+)?(?:partnered|partners|teamed up|signed an agreement)\s+with\s+({_NAME})"),
    ("appointed", rf"({_NAME})\s+(?:has\s+)?(?:appointed|named|hired)\s+({_NAME})"),
    ("launched", rf"({_NAME})\s+(?:has\s+)?(?:launched|introduced|unveiled|released)\s+(?:the\s+|its\s+|a\s+)?({_NAME})")))
COLS = ("f.fact_id, f.document_id, f.document_version, f.source_id, f.kind, f.statement, f.quote, f.quote_start, f.event_from, f.event_to, f.event_confidence, f.subject, f.topics,"
        " f.entities, f.relations, f.figures, f.confidence, f.extracted_by, CAST(f.also_in AS text[]) AS also_in, f.state, f.held_why, f.stale_since, f.stale_why, f.good_until, f.proposed_by, f.decided_by, f.decided_at,"
        " f.decision_note, f.item_id, f.synthetic, f.created_at, d.url, d.title AS page_title, d.published_at, d.published_confidence, d.published_how, d.modified_at, d.discovered_at,"
        " d.collected_at, s.name AS source, s.category, s.competitor, s.host, s.state AS source_state")
FROM = " FROM ci_facts f JOIN ci_documents d USING (document_id) JOIN ci_sources s ON s.source_id = f.source_id"


class NotReadable(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


# ---- taking statements out of a text --------------------------------------------------------------------------------------------------
def figures(sentence: str) -> list[dict[str, Any]]:
    out = []
    for m in _FIGURE.finditer(sentence):
        cur, num, unit = m[1], m[2], (m[3] or "").lower().replace(" ", "")
        value = float(num.replace(",", "")) * _SCALE.get(unit, 1)
        if not cur and not unit and "," not in num and (1900 <= value <= 2100 or value < 10):
            continue  # a year or a day of the month; "1,900" is neither
        what = " ".join([w for w in R.words(sentence[:m.start()])[-4:] if len(w) > 2] + [w for w in R.words(sentence[m.end():])[:2] if len(w) > 2])
        out.append({"value": value, "unit": "percent" if unit in ("%", "percent") else (cur or "").upper() or "count", "text": m[0].strip()[:60], "about": what[:80]})
    return out[:10]


def subject_of(sentence: str, s: CiProfileIn, source: dict[str, Any]) -> tuple[str | None, bool]:
    """(who it is about, was it named). A page of the company or of a competitor that says "we" speaks about itself."""
    low = sentence.lower()
    for x in (*s.competitors, *s.names, *s.products, *s.people, *s.regulators):
        if len(x) >= 2 and re.search(rf"(?<!\w){re.escape(x.lower())}(?!\w)", low):
            return x, True
    if source["category"] == "competitor":
        return source["competitor"], False
    if source["category"] == "company":
        return (s.names[0] if s.names else source["name"]), False
    return None, False


def candidates(s: CiProfileIn, source: dict[str, Any], title: str, body: str) -> list[dict[str, Any]]:
    """What the fixed rules find: a sentence with a kind of event or a figure, about somebody or something the profile names. The statement is the sentence itself."""
    from brain_nexus.memory.enrichment import entities_of

    out, seen = [], set()
    known = {x.lower(): k for k, xs in (("company", (*s.names, *s.competitors)), ("person", s.people), ("product", s.products), ("authority", s.regulators)) for x in xs}
    for start, sentence in R.sentences(body):
        if not 30 <= len(sentence) <= 600 or sentence.endswith("?") or (key := R.sha(sentence)) in seen:
            continue
        kind = next((k for k, rx in KINDS if rx.search(sentence)), None)
        nums, day = figures(sentence), R.days_in(sentence)
        topics = [x for x in s.topics if re.search(rf"(?<!\w){re.escape(x.lower())}(?!\w)", sentence.lower())]
        subject, named = subject_of(sentence, s, source)
        if (kind is None and not nums) or (subject is None and not topics) or (kind in ("result", "pricing") and not nums and not day):
            continue
        seen.add(key)
        points = 35 + (20 if day and day[2] == R.STATED else 10 if day else 0) + (15 if kind else 0) + (15 if named else 0) + (10 if source["category"] in ("company", "regulator") else 0)
        ents = [{"kind": known.get(e["value"].lower(), "other"), "name": e["value"]} for e in entities_of("", sentence) if e["kind"] in ("name", "acronym")]
        ents += [{"kind": k, "name": n} for n, k in ((x, known[x.lower()]) for x in (*s.names, *s.competitors, *s.products, *s.people, *s.regulators))
                 if n.lower() in sentence.lower() and all(e["name"].lower() != n.lower() for e in ents)]
        rel = [{"subject": m[1].strip()[:160], "relation": name, "object": m[2].strip(" .")[:160]} for name, rx in _RELATION if (m := rx.search(sentence))]
        out.append({"kind": kind or "figure", "statement": sentence, "quote": sentence, "quote_start": start, "key": key, "day": day, "subject": subject, "topics": topics[:24],
                    "entities": ents[:20], "relations": rel, "figures": nums, "confidence": min(95, points)})
    out.sort(key=lambda x: (-x["confidence"], x["quote_start"]))
    return out[:PER_PAGE]


def store(conn: Connection, tenant: str, brand: str, s: CiProfileIn, *, source_id: str, document_id: str, version: int, found: Iterable[dict[str, Any]], by: str, proposed_by: str,
          held: str | None, synthetic: bool, now: datetime) -> int:
    n = 0
    for f in found:
        day = f["day"]
        # the same words in another page are one statement with one more place where it stands
        if (known := conn.execute(text("SELECT fact_id FROM ci_facts WHERE fact_key=:k AND document_id<>:d AND state IN ('waiting', 'approved', 'held') AND stale_since IS NULL"
                                       " ORDER BY created_at LIMIT 1"), {"k": f["key"], "d": document_id}).scalar()) is not None:
            conn.execute(text("UPDATE ci_facts SET also_in = also_in || CAST(:d AS uuid) WHERE fact_id=:f AND NOT CAST(:d AS uuid) = ANY(also_in) AND cardinality(also_in) < 200"),
                         {"d": document_id, "f": known})
            continue
        n += conn.execute(text(
            "INSERT INTO ci_facts (tenant_id, brand_id, document_id, document_version, source_id, kind, statement, quote, quote_start, fact_key, event_from, event_to, event_confidence,"
            " subject, topics, entities, relations, figures, confidence, extracted_by, state, held_why, good_until, proposed_by, synthetic, created_at) VALUES (:t, :b, :d, :v, :s, :k, :st, :q,"
            " :qs, :key, :ef, :et, :ec, :su, :tp, CAST(:en AS jsonb), CAST(:re AS jsonb), CAST(:fi AS jsonb), :c, :by, :state, :hw, :gu, :pb, :syn, :now)"
            " ON CONFLICT (tenant_id, brand_id, document_id, fact_key) DO UPDATE SET stale_since=NULL, stale_why=NULL WHERE ci_facts.stale_since IS NOT NULL AND ci_facts.state='waiting'"),
            {"t": tenant, "b": brand, "d": document_id, "v": version, "s": source_id, "k": f["kind"], "st": f["statement"], "q": f["quote"], "qs": f["quote_start"], "key": f["key"],
             "ef": day[0] if day else None, "et": day[1] if day else None, "ec": day[2] if day else R.UNKNOWN, "su": f["subject"] and f["subject"][:120], "tp": f["topics"],
             "en": json.dumps(f["entities"]), "re": json.dumps(f["relations"]), "fi": json.dumps(f["figures"]), "c": f["confidence"], "by": by, "state": "held" if held else "waiting",
             "hw": held, "gu": now + timedelta(days=s.fresh_days), "pb": proposed_by, "syn": synthetic, "now": now}).rowcount
    return n


def take_out(conn: Connection, tenant: str, brand: str, s: CiProfileIn, *, source: dict[str, Any], document_id: str, version: int, title: str, body: str, published: datetime | None,
             held: str | None, synthetic: bool, now: datetime) -> int:
    n = store(conn, tenant, brand, s, source_id=str(source["source_id"]), document_id=document_id, version=version, found=candidates(s, source, title, body), by=RULES,
              proposed_by=SYSTEM, held=held, synthetic=synthetic, now=now)
    conn.execute(text("UPDATE ci_document_versions SET extracted_by=:b WHERE document_id=:d AND version=:v"), {"b": RULES, "d": document_id, "v": version})
    return n


# ---- out of use ------------------------------------------------------------------------------------------------------------------------
def _items(conn: Connection, tenant: str, brand: str, sql: str, par: dict[str, Any]) -> None:
    """Change entries of the library: they are written for the whole client, so the scope changes for this one statement."""
    claim(conn, tenant)
    conn.execute(text(sql), par)
    claim(conn, tenant, brand)


def mark_stale(conn: Connection, tenant: str, brand: str, document_id: str, body: str | None, why: str, now: datetime) -> int:
    """Statements whose words no longer stand in the page. The library stops giving them to content at once; a person sees why."""
    rows = conn.execute(text("SELECT fact_id, quote, item_id FROM ci_facts WHERE document_id=:d AND state IN ('waiting', 'approved', 'held') AND stale_since IS NULL"), {"d": document_id}).all()
    flat = None if body is None else " ".join(R.words(body))
    gone = [r for r in rows if flat is None or " ".join(R.words(r[1])) not in flat]
    # the same words may stand in another page that is still there: then the statement stays
    others = {str(r[0]): r[1] for r in conn.execute(text(
        "SELECT f.fact_id, array_agg(v.text) FROM ci_facts f JOIN ci_documents d ON d.document_id = ANY(f.also_in) AND d.state='read' JOIN ci_sources s ON s.source_id=d.source_id AND"
        " s.state IN ('approved', 'paused') JOIN ci_document_versions v ON v.document_id=d.document_id AND v.version=d.version WHERE f.fact_id = ANY(:i) GROUP BY 1"),
        {"i": [r[0] for r in gone]})} if gone else {}
    gone = [r for r in gone if not any(" ".join(R.words(r[1])) in " ".join(R.words(t)) for t in others.get(str(r[0]), ()))]
    if gone:
        conn.execute(text("UPDATE ci_facts SET stale_since=:n, stale_why=:w, good_until=:n WHERE fact_id = ANY(:i)"), {"n": now, "w": why, "i": [r[0] for r in gone]})
        if ids := [r[2] for r in gone if r[2]]:
            _items(conn, tenant, brand, "UPDATE client_intelligence_items SET expires_at=:n WHERE item_id = ANY(:i) AND status='active'", {"n": now, "i": ids})
    return len(gone)


def take_back(conn: Connection, settings: Any, tenant: str, brand: str, where: str, par: dict[str, Any], actor: str, reason: str) -> list[dict[str, Any]]:
    """Withdraw statements: out of the library, and every piece that used one is held (``memory.withdrawals``). Returns the entries to publish after the commit."""
    from brain_nexus.memory import withdrawals

    rows = conn.execute(text(f"UPDATE ci_facts SET state='revoked', decision_note=:why WHERE {where} AND state IN ('waiting', 'approved', 'held') RETURNING item_id"),
                        {**par, "why": reason[:1000]}).all()
    entries: list[dict[str, Any]] = []
    ids = [str(r[0]) for r in rows if r[0]]
    if ids:
        claim(conn, tenant)
        conn.execute(text("UPDATE client_intelligence_items SET status='revoked', revoked_by=:a, revoked_at=now(), revoke_reason=:r WHERE item_id = ANY(CAST(:i AS uuid[])) AND"
                          " status <> 'revoked'"), {"a": actor, "r": reason[:500], "i": ids})
        for i in ids:
            entries += withdrawals.hold_item(conn, settings, level="client", item_id=i, tenant=tenant, actor_id=actor, reason=reason)[0]
        entries += withdrawals.take_back_copies(conn, settings, tenant=tenant, item_ids=ids)
        claim(conn, tenant, brand)
    return entries


# ---- people decide -------------------------------------------------------------------------------------------------------------------------
class Facts(Research):
    def listing(self, p: Principal, tenant: str, brand: str, *, state: str | None = None, kind: str | None = None, category: str | None = None, subject: str | None = None,
                source_id: str | None = None, document_id: str | None = None, fact_id: str | None = None, topic: str | None = None, q: str | None = None, date_from: date | None = None,
                date_to: date | None = None, stale: bool | None = None, limit: int = 50,
                offset: int = 0) -> dict[str, Any]:
        self.reader(p, tenant, brand)
        w, par = ["true"], {"n": limit, "o": offset}
        for sql, k, v in (("f.state = :state", "state", state), ("f.kind = :kind", "kind", kind), ("s.category = :category", "category", category), ("f.subject = :subject", "subject", subject),
                          ("f.source_id = CAST(:source AS uuid)", "source", source_id and uuid_or_422(source_id, "source_id")),
                          ("f.document_id = CAST(:doc AS uuid)", "doc", document_id and uuid_or_422(document_id, "document_id")),
                          ("f.fact_id = CAST(:fact AS uuid)", "fact", fact_id and uuid_or_422(fact_id, "fact_id")), (":topic = ANY(f.topics)", "topic", topic),
                          ("(f.statement ILIKE :q OR d.title ILIKE :q)", "q", q and "%" + re.sub(r"([%_\\])", r"\\\1", q) + "%"),
                          ("f.event_to >= :df", "df", date_from), ("f.event_from <= :dt", "dt", date_to)):
            if v is not None and v != "":
                w.append(sql)
                par[k] = v
        if stale is not None:
            w.append("(f.stale_since IS NOT NULL OR f.good_until <= now()) = :stale")
            par["stale"] = stale
        where = " AND ".join(w)
        with self.scope(tenant, brand) as conn:
            rows = [row(r) for r in conn.execute(text(f"SELECT {COLS}{FROM} WHERE {where} ORDER BY f.confidence DESC, f.created_at DESC, f.fact_id LIMIT :n OFFSET :o"), par).mappings()]
            total = conn.execute(text(f"SELECT count(*){FROM} WHERE {where}"), par).scalar_one()
            counts = {r[0]: r[1] for r in conn.execute(text("SELECT state, count(*) FROM ci_facts GROUP BY 1"))}
            mine = own_accounts(conn, tenant, p, [r["proposed_by"] for r in rows])
        may = self.may_write(p, tenant, brand)
        for r in rows:
            r["may_decide"] = may and r["state"] in ("waiting", "held") and r["stale_since"] is None and r["proposed_by"] not in mine
        return {"facts": rows, "total": total, "counts": counts, "may_change": may}

    def decide(self, p: Principal, tenant: str, brand: str, fact_ids: Sequence[str], decision: str, note: str | None) -> dict[str, Any]:
        """Approve or refuse exactly the statements that were chosen, each for itself. One that cannot be decided says why; the others are decided."""
        self.writer(p, tenant, brand)
        ids = list(dict.fromkeys(uuid_or_422(x, "fact_ids") for x in fact_ids))
        if not 1 <= len(ids) <= BULK:
            raise ClientError(422, "VALIDATION_FAILED", f"choose between 1 and {BULK} statements")
        results = []
        with self.scope(tenant, brand) as conn:
            pr = self.need_profile(conn)
            rows = {str(r["fact_id"]): dict(r) for r in conn.execute(text(
                f"SELECT {COLS}, s.knowledge_source_id, k.permission_basis, k.name AS ks_name, k.status AS ks_status, k.trust, k.node_id{FROM} LEFT JOIN knowledge_sources k ON"
                " k.source_id = s.knowledge_source_id WHERE f.fact_id = ANY(CAST(:i AS uuid[])) ORDER BY f.fact_id FOR UPDATE OF f"), {"i": ids}).mappings()}
            mine = own_accounts(conn, tenant, p, [r["proposed_by"] for r in rows.values()])
            for fid in ids:
                f = rows.get(fid)
                bad = ("NOT_FOUND" if f is None else SELF_APPROVAL if f["proposed_by"] in mine else "INVALID_STATE" if f["state"] not in ("waiting", "held") else
                       "STALE" if decision == "approve" and f["stale_since"] is not None else
                       "SOURCE_NOT_OPEN" if decision == "approve" and (f["source_state"] not in ("approved", "paused") or f["ks_status"] == "revoked") else
                       "NOTE_REQUIRED" if f["state"] == "held" and decision == "approve" and not (note or "").strip() else None)
                if bad:
                    results.append({"fact_id": fid, "done": False, "why": bad})
                    continue
                item = self._project(conn, tenant, brand, pr["settings"], f, p.actor_id) if decision == "approve" else None
                conn.execute(text("UPDATE ci_facts SET state=:s, decided_by=:a, decided_at=now(), decision_note=:n, item_id=:i WHERE fact_id=:f"),
                             {"s": "approved" if decision == "approve" else "refused", "a": p.actor_id, "n": (note or "").strip()[:1000] or None, "i": item, "f": fid})
                if decision == "approve":
                    self._names(conn, tenant, brand, f)
                results.append({"fact_id": fid, "done": True, "item_id": item})
            done = [r["fact_id"] for r in results if r["done"]]
            if done:
                self.audit(conn, p, tenant, brand, "facts_decided", done[0], {"decision": decision, "fact_ids": done, "note": note})
        return {"decision": decision, "results": results, "decided": len(done)}

    def _project(self, conn: Connection, tenant: str, brand: str, s: CiProfileIn, f: dict[str, Any], by: str) -> str:
        """The approved statement as an entry of the library, for this brand alone."""
        from brain_nexus.memory import enrichment
        from brain_nexus.memory.embeddings import SyntheticHashingEmbedder, vec_literal

        now, emb = self.clock(), SyntheticHashingEmbedder()
        when = f"{f['event_from']}" + (f" to {f['event_to']}" if f["event_to"] != f["event_from"] else "") if f["event_from"] else "day not stated"
        title = f"{f['subject'] or f['source']}: {f['kind']} ({when})"[:300]
        body = f["statement"] if f["statement"] == f["quote"] else f"{f['statement']}\nIn the words of the source: \"{f['quote']}\""
        v = emb.embed([f"{title}\n{body}"]).vectors[0]
        claim(conn, tenant)
        iid = str(conn.execute(text(
            "INSERT INTO client_intelligence_items (tenant_id, node_id, brand_id, title, content, content_sha256, origin, source_id, source_label, permission_basis, external_ref, published_at,"
            " collected_at, expires_at, valid_from, review_state, reviewed_by, reviewed_at, status, synthetic, created_by, embedding, space_id, dim, embedding_synthetic, trust) VALUES (:t, :n,"
            " :b, :ti, :c, :h, 'collected', :s, :sl, :pb, :er, :pub, :col, :exp, NULL, 'approved', :a, now(), 'active', :syn, :cb, CAST(:v AS vector), :sp, :dim, true, :tr) RETURNING item_id"),
            {"t": tenant, "n": f["node_id"], "b": brand, "ti": title, "c": body[:20000], "h": hashlib.sha256(f"ci-fact:{f['fact_id']}".encode()).hexdigest(), "s": f["knowledge_source_id"],
             "sl": f["ks_name"], "pb": f["permission_basis"], "er": f["url"][:500], "pub": f["published_at"], "col": f["collected_at"] or now, "exp": now + timedelta(days=s.fresh_days),
             "a": by, "syn": f["synthetic"], "cb": f["proposed_by"], "v": vec_literal(v, len(v)), "sp": emb.embedder_id, "dim": len(v), "tr": f["trust"]}).scalar_one())
        enrichment.apply(conn, level="client", tenant=tenant, item_id=iid, node_id=str(f["node_id"]), title=title, content=body, synthetic=f["synthetic"], embedder=emb, dedupe=False, now=now)
        claim(conn, tenant, brand)
        conn.execute(text("UPDATE ci_facts SET good_until=:g WHERE fact_id=:f"), {"g": now + timedelta(days=s.fresh_days), "f": f["fact_id"]})
        return iid

    @staticmethod
    def _names(conn: Connection, tenant: str, brand: str, f: dict[str, Any]) -> None:
        def entity(kind: str, name: str) -> str:
            return str(conn.execute(text(
                "INSERT INTO ci_entities AS e (tenant_id, brand_id, kind, name, name_key, first_seen, last_seen) VALUES (:t, :b, :k, :n, :key, :a, :z) ON CONFLICT (tenant_id, brand_id, name_key)"
                " DO UPDATE SET first_seen=least(e.first_seen, EXCLUDED.first_seen), last_seen=greatest(e.last_seen, EXCLUDED.last_seen), kind=CASE WHEN e.kind='other' THEN EXCLUDED.kind ELSE"
                " e.kind END RETURNING entity_id"), {"t": tenant, "b": brand, "k": kind, "n": name[:160], "key": " ".join(R.words(name))[:160] or name.lower()[:160], "a": f["event_from"],
                                                     "z": f["event_to"]}).scalar_one())

        for e in f["entities"]:
            entity(e["kind"], e["name"])
        for r in f["relations"]:
            conn.execute(text("INSERT INTO ci_relations (tenant_id, brand_id, fact_id, subject_id, relation, object_id) VALUES (:t, :b, :f, :s, :r, :o) ON CONFLICT DO NOTHING"),
                         {"t": tenant, "b": brand, "f": f["fact_id"], "s": entity("other", r["subject"]), "r": r["relation"], "o": entity("other", r["object"])})

    def revoke(self, p: Principal, tenant: str, brand: str, fact_id: str, reason: str) -> dict[str, Any]:
        self.writer(p, tenant, brand)
        fid = uuid_or_422(fact_id, "fact_id")
        with self.scope(tenant, brand) as conn:
            st = conn.execute(text("SELECT state FROM ci_facts WHERE fact_id=:f FOR UPDATE"), {"f": fid}).scalar()
            if st is None:
                raise ClientError(404, "NOT_FOUND", "this statement does not exist")
            if st not in ("waiting", "approved", "held"):
                raise ClientError(409, "INVALID_STATE", f"this statement is {st}")
            entries = take_back(conn, self.settings, tenant, brand, "fact_id = :x", {"x": fid}, p.actor_id, reason)
            self.audit(conn, p, tenant, brand, "fact_revoked", fid, {"fact_id": fid, "reason": reason, "held": len(entries)})
        from brain_nexus.memory import withdrawals

        withdrawals.publish(self.settings, entries)
        return {"fact_id": fid, "state": "revoked", "pieces_held": len(entries)}

    def add(self, p: Principal, tenant: str, brand: str, document_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """A person reads a kept page and adds what the rules did not see. The words have to stand in the page; another person approves it."""
        self.writer(p, tenant, brand)
        did = uuid_or_422(document_id, "document_id")
        with self.scope(tenant, brand) as conn:
            d = conn.execute(text("SELECT d.document_id, d.source_id, d.version, v.text, v.synthetic FROM ci_documents d JOIN ci_document_versions v ON v.document_id=d.document_id AND"
                                  " v.version=d.version WHERE d.document_id=:d AND d.state='read'"), {"d": did}).mappings().first()
            if d is None:
                raise ClientError(404, "NOT_FOUND", "this page is not kept")
            at = d["text"].find(body["quote"])
            if at < 0:
                raise ClientError(422, "NOT_IN_THE_PAGE", "these words do not stand in the page; copy them exactly")
            s = self.need_profile(conn)["settings"]
            day = (body["event_from"], body.get("event_to") or body["event_from"], R.STATED) if body.get("event_from") else R.days_in(body["quote"])
            found = {"kind": body["kind"], "statement": body["statement"].strip(), "quote": body["quote"], "quote_start": at, "key": R.sha(body["statement"]), "day": day,
                     "subject": body.get("subject"), "topics": [], "entities": [], "relations": [], "figures": figures(body["quote"]), "confidence": 80}
            n = store(conn, tenant, brand, s, source_id=str(d["source_id"]), document_id=did, version=d["version"], found=[found], by="person", proposed_by=p.actor_id, held=None,
                      synthetic=d["synthetic"], now=self.clock())
            if not n:
                raise ClientError(409, "KNOWN", "this statement is already in the list")
            fid = str(conn.execute(text("SELECT fact_id FROM ci_facts WHERE document_id=:d AND fact_key=:k"), {"d": did, "k": found["key"]}).scalar_one())
            self.audit(conn, p, tenant, brand, "fact_added", fid, {"fact_id": fid, "document_id": did})
        return {"fact_id": fid, "state": "waiting"}


__all__ = ["BULK", "Facts", "NotReadable", "RULES", "candidates", "figures", "mark_stale", "store", "take_back", "take_out"]

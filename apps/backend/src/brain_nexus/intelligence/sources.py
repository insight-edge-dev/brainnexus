"""Where a company's story may be read (Mission 48; PROPOSED ADR-0089).

An address comes from a person, from the profile (the company's own website), or was found in the list of pages, in a feed or in a link of a page
that was read. Nothing here makes an address up: every one names where it was found. It is read only after a person who did not propose it
approved it, with the terms of the site, the right to use it and the answer whether AI may read it. Searching the web needs a search provider; none is
connected, so that way says so (``SEARCH_NOT_CONNECTED``)."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Connection, text

from brain_nexus.core import ai_use
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, claim, row
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.separation import SELF_APPROVAL, is_same_person
from brain_nexus.core.taxonomy import uuid_or_422
from brain_nexus.intelligence import rules as R
from brain_nexus.intelligence.profiles import SYSTEM, CiProfileIn, Research

COLLECTOR = "company_research"
MAX_SOURCES = 2000  # for one company: a list nobody can look through is no list
COLS = ("source_id, url, host, kind, category, name, competitor, found_by, found_at_url, evidence, relevance, relevance_why, terms_url, robots, full_text, state,"
        " proposed_by, proposed_at, decided_by, decided_at, decision_note, knowledge_source_id, max_pages, min_delay_ms, failures, open_again_at, last_error,"
        " last_read_at, listed_all, synthetic")
SEARCH_OFF = ("SEARCH_NOT_CONNECTED", "no search provider is connected; addresses come from people, from the company's own site and from pages that were read")


def static_check(url: str) -> str:
    from brain_nexus.sandbox.knowledge_acquisition import UrlRefused, check_url

    clean = R.clean_url(url)
    try:
        check_url(clean or url)
    except UrlRefused as e:
        raise ClientError(422, "URL_REFUSED", e.message, {"reason": e.code}) from None
    if clean is None:
        raise ClientError(422, "URL_REFUSED", "this is not the https address of a public page", {"reason": "URL_INVALID"})
    return clean


def judge(url: str, name: str, words: str, s: CiProfileIn) -> tuple[int, list[str], str, str | None]:
    """How well an address fits (0-100) with the reasons, its kind of source and the competitor it belongs to. Fixed rules, no model."""
    host, hay = (urlsplit(url).hostname or "").removeprefix("www."), f"{url} {name} {words}".lower()
    points, why, category, rival = 10, [], "industry", None
    own = {d.removeprefix("www.") for d in s.domains} | ({(urlsplit(s.website).hostname or "").removeprefix("www.")} if s.website else set())
    if any(host == d or host.endswith("." + d) for d in own if d):
        points, category = 90, "company"
        why.append("the company's own domain")
    for r in s.competitors:
        key = "".join(R.words(r))
        if len(key) >= 3 and (key in "".join(R.words(host)) or r.lower() in hay):
            points, category, rival = max(points, 60), "competitor", r
            why.append(f"names the competitor {r}")
            break
    for label, given, plus in (("the company", s.names, 40), ("a regulator", s.regulators, 40), ("a product", s.products, 20), ("a topic", s.topics, 15),
                               ("the industry", [*([s.industry] if s.industry else []), *s.sub_industries], 15), ("a region", s.regions, 5)):
        if hit := next((x for x in given if len(x) >= 3 and x.lower() in hay), None):
            points += plus
            why.append(f"names {label}: {hit}")
            if label == "a regulator" and rival is None and category == "industry":
                category = "regulator"
    if host.endswith((".gov", ".gov.in", ".gov.uk", ".europa.eu", ".nic.in")) and category == "industry":
        points, category = points + 20, "regulator"
        why.append("an address of an authority")
    if any(x.lower() in hay for x in s.leave_out):
        points = 0
        why.append("names something the profile leaves out")
    if s.left_out(host):
        points = 0
        why.append("a domain that the profile leaves out")
    return max(0, min(100, points)), why, category, rival


def not_left_out(s: CiProfileIn, host: str | None) -> None:
    if s.left_out(host):
        raise ClientError(409, "DOMAIN_LEFT_OUT", f"the profile leaves out {host}; change the profile first")


def add(conn: Connection, tenant: str, brand: str, s: CiProfileIn, *, url: str, name: str, kind: str, found_by: str, found_at: str | None, evidence: str,
        by: str, category: str | None = None, competitor: str | None = None, terms_url: str | None = None, full_text: bool = False,
        synthetic: bool = False) -> str | None:
    """A candidate. None: this address is known already, whatever was decided about it (a refused one does not come back by itself)."""
    if conn.execute(text("SELECT count(*) FROM ci_sources")).scalar_one() >= MAX_SOURCES:
        return None
    if s.left_out(urlsplit(url).hostname):
        return None
    points, why, cat, rival = judge(url, name, evidence, s)
    if (least := {"person": (50, "named by a person"), "profile": (90, "stands in the profile of the company")}.get(found_by)) is not None:
        points, why = max(points, least[0]), [*why, least[1]]
    cat, rival = (category, competitor if category == "competitor" else None) if category else (cat, rival)
    r = conn.execute(text(
        "INSERT INTO ci_sources (tenant_id, brand_id, url, url_key, host, kind, category, name, competitor, found_by, found_at_url, evidence, relevance,"
        " relevance_why, terms_url, full_text, proposed_by, synthetic, max_pages) VALUES (:t, :b, :u, :k, :h, :kind, :cat, :n, :c, :f, :fu, :e, :r, :w, :tu, :ft, :a, :syn, :mp)"
        " ON CONFLICT (tenant_id, brand_id, url_key) DO NOTHING RETURNING source_id"),
        {"t": tenant, "b": brand, "u": url, "k": R.url_key(url), "h": urlsplit(url).hostname, "kind": kind, "cat": cat, "n": name[:200] or urlsplit(url).hostname,
         "c": rival, "f": found_by, "fu": found_at, "e": evidence[:500], "r": points, "w": why, "tu": terms_url, "ft": full_text, "a": by, "syn": synthetic,
         "mp": s.pages_per_source}).first()
    return str(r[0]) if r else None


class Sources(Research):
    def listing(self, p: Principal, tenant: str, brand: str, *, state: str | None = None, category: str | None = None, limit: int = 100, offset: int = 0) -> dict[str, Any]:
        self.reader(p, tenant, brand)
        where, par = "true", {"n": limit, "o": offset}
        for k, v in (("state", state), ("category", category)):
            if v:
                where, par[k] = f"{where} AND s.{k} = :{k}", v
        with self.scope(tenant, brand) as conn:
            rows = [row(r) for r in conn.execute(text(
                f"SELECT {', '.join('s.' + c.strip() for c in COLS.split(','))}, k.permission_basis, k.ai_use, k.status AS library_status,"
                " (SELECT count(*) FROM ci_documents d WHERE d.source_id = s.source_id) AS pages_found,"
                " (SELECT count(*) FROM ci_documents d WHERE d.source_id = s.source_id AND d.state = 'read') AS pages_read"
                f" FROM ci_sources s LEFT JOIN knowledge_sources k ON k.source_id = s.knowledge_source_id WHERE {where}"
                " ORDER BY (s.state = 'candidate') DESC, s.relevance DESC, s.proposed_at DESC, s.source_id LIMIT :n OFFSET :o"), par).mappings()]
            counts = {r[0]: r[1] for r in conn.execute(text("SELECT state, count(*) FROM ci_sources GROUP BY 1"))}
            total = conn.execute(text(f"SELECT count(*) FROM ci_sources s WHERE {where}"), par).scalar_one()
        may = self.may_write(p, tenant, brand)
        for r in rows:
            r["may_decide"] = may and r["state"] == "candidate" and r["proposed_by"] != p.actor_id
        return {"sources": rows, "total": total, "counts": counts, "may_change": may, "search": {"connected": False, "why": SEARCH_OFF[1]}}

    def propose(self, p: Principal, tenant: str, brand: str, body: dict[str, Any]) -> dict[str, Any]:
        self.writer(p, tenant, brand)
        url, terms = static_check(body["url"]), static_check(body["terms_url"]) if body.get("terms_url") else None
        if secret_kinds(" ".join(str(v) for v in body.values() if isinstance(v, str))):
            raise ClientError(422, "SECRET_REFUSED", "a field looks like it contains a credential")
        if (body.get("category") == "competitor") != bool((body.get("competitor") or "").strip()):
            raise ClientError(422, "VALIDATION_FAILED", "a source about a competitor, and only that, names the competitor")
        if body["kind"] == "youtube_channel":
            from brain_nexus.sandbox.knowledge_acquisition import CollectorError
            from brain_nexus.sandbox.knowledge_collectors import channel_feed_url

            try:
                url = channel_feed_url(url)
            except CollectorError as e:
                raise ClientError(422, e.code, e.message) from None
        with self.scope(tenant, brand) as conn:
            s = self.need_profile(conn)["settings"]
            not_left_out(s, urlsplit(url).hostname)
            sid = add(conn, tenant, brand, s, url=url, name=body.get("name") or urlsplit(url).hostname or url, kind=body["kind"], found_by="person", found_at=None,
                      evidence=body.get("why") or "named by a person", by=p.actor_id, category=body.get("category"), competitor=body.get("competitor"),
                      terms_url=terms, full_text=bool(body.get("full_text")))
            if sid is None:
                raise ClientError(409, "SOURCE_KNOWN", "this address is already in the list, with what was decided about it")
            self.audit(conn, p, tenant, brand, "source_proposed", sid, {"source_id": sid, "host": urlsplit(url).hostname, "kind": body["kind"]})
        return self.one(p, tenant, brand, sid)

    def from_profile(self, p: Principal, tenant: str, brand: str) -> list[str]:
        """The company's own pages as candidates. They still need the other person."""
        self.writer(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            s = self.need_profile(conn)["settings"]
            urls = list(dict.fromkeys([*([s.website] if s.website else []), *(f"https://{d}/" for d in s.domains)]))
            out = [add(conn, tenant, brand, s, url=u, name=urlsplit(u).hostname or u, kind="website", found_by="profile", found_at=None,
                       evidence="stands in the profile of the company", by=p.actor_id, category="company") for u in urls]
        return [x for x in out if x]

    def one(self, p: Principal, tenant: str, brand: str, source_id: str) -> dict[str, Any]:
        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            return row(self._get(conn, uuid_or_422(source_id, "source_id")))

    @staticmethod
    def _get(conn: Connection, sid: str, *, lock: bool = False) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {COLS} FROM ci_sources WHERE source_id=:s" + (" FOR UPDATE" if lock else "")), {"s": sid}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "this source does not exist")
        return dict(r)

    def decide(self, p: Principal, tenant: str, brand: str, source_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Approve (terms, right, AI) or refuse one address. The person who proposed it cannot."""
        self.writer(p, tenant, brand)
        sid, note = uuid_or_422(source_id, "source_id"), (body.get("note") or "").strip() or None
        with self.scope(tenant, brand) as conn:
            cur = self._get(conn, sid, lock=True)
            if cur["state"] != "candidate":
                raise ClientError(409, "INVALID_STATE", f"this source is already {cur['state']}")
            if is_same_person(conn, tenant, p, cur["proposed_by"]):
                raise ClientError(403, SELF_APPROVAL, "the person who proposed a source cannot decide about it")
            if body["decision"] == "refuse":
                conn.execute(text("UPDATE ci_sources SET state='refused', decided_by=:a, decided_at=now(), decision_note=:n WHERE source_id=:s"),
                             {"a": p.actor_id, "n": note, "s": sid})
            else:
                ks = self._open(conn, p, tenant, brand, cur, body)
                conn.execute(text("UPDATE ci_sources SET state='approved', decided_by=:a, decided_at=now(), decision_note=:n, knowledge_source_id=:k, terms_url=:tu,"
                                  " full_text=:ft, max_pages=coalesce(:mp, max_pages), min_delay_ms=coalesce(:md, min_delay_ms) WHERE source_id=:s"),
                             {"a": p.actor_id, "n": note, "k": ks, "tu": static_check(body.get("terms_url") or cur["terms_url"]), "ft": bool(body.get("full_text", cur["full_text"])),
                              "mp": body.get("max_pages"), "md": body.get("min_delay_ms"), "s": sid})
            self.audit(conn, p, tenant, brand, "source_decided", sid, {"source_id": sid, "decision": body["decision"], "host": cur["host"], "note": note})
        return self.one(p, tenant, brand, sid)

    def _open(self, conn: Connection, p: Principal, tenant: str, brand: str, cur: dict[str, Any], body: dict[str, Any]) -> str:
        """The record in the library that keeps deciding about the texts of this source: right, terms and the answer for AI."""
        from brain_nexus.sandbox.knowledge_acquisition import PERMISSION_BASES

        pr = self.need_profile(conn)
        s: CiProfileIn = pr["settings"]
        not_left_out(s, cur["host"])
        terms = body.get("terms_url") or cur["terms_url"]
        if not terms or not body.get("terms_read"):
            raise ClientError(422, "COMPLIANCE_REQUIRED", "name the page with the terms of this site and say that you read it")
        if body.get("permission_basis") not in PERMISSION_BASES:
            raise ClientError(422, "PERMISSION_BASIS_REQUIRED", "say on which right this source is read: " + ", ".join(PERMISSION_BASES))
        if not s.node_id:
            raise ClientError(409, "NO_SUBJECT", "choose in the profile to which subject of the library the facts belong")
        terms = static_check(terms)
        claim(conn, tenant)  # the library's records are written for the whole client
        ks = str(conn.execute(text(
            "INSERT INTO knowledge_sources (tenant_id, level, node_id, name, source_type, url, collector, permission_basis, terms_url, terms_reviewed_by, terms_reviewed_at,"
            " robots_policy, compliance_notes, backfill_days, retention_days, synthetic, created_by, competitor_label, fresh_for_days, schedule_state,"
            f" {ai_use.COLUMNS}) VALUES (:t, 'client', :n, :name, :st, :u, '{COLLECTOR}', :pb, :tu, :a, now(), 'allowed', :cn, 365, :rd, false, :a, :cl, :fd, 'absent',"
            f" {ai_use.VALUES}) RETURNING source_id"),
            {**ai_use.stated(p, body.get("ai_use"), body.get("ai_use_note")), "t": tenant, "n": s.node_id, "name": cur["name"], "u": cur["url"],
             "st": "competitor" if cur["category"] == "competitor" else {"feed": "rss_feed", "api": "api", "document": "publication", "youtube_channel": "youtube_channel"}.get(cur["kind"], "website"),
             "pb": body["permission_basis"], "tu": terms, "a": p.actor_id, "cn": f"company research of {brand}; robots.txt is asked before every page",
             "rd": min(3650, s.keep_text_days), "cl": cur["competitor"], "fd": s.fresh_days}).scalar_one())
        claim(conn, tenant, brand)
        return ks

    def change(self, p: Principal, tenant: str, brand: str, source_id: str, action: str, reason: str) -> dict[str, Any]:
        """``pause`` and ``go_on``: reading only. ``revoke``: its texts and facts are out of use everywhere, at once; for good."""
        self.writer(p, tenant, brand)
        sid = uuid_or_422(source_id, "source_id")
        entries: list[dict[str, Any]] = []
        with self.scope(tenant, brand) as conn:
            cur = self._get(conn, sid, lock=True)
            allowed = {"pause": ("approved",), "go_on": ("paused",), "revoke": ("candidate", "approved", "paused")}[action]
            if cur["state"] not in allowed:
                raise ClientError(409, "INVALID_STATE", f"this source is {cur['state']}")
            if action == "go_on":
                not_left_out(self.need_profile(conn)["settings"], cur["host"])
            new = {"pause": "paused", "go_on": "approved", "revoke": "revoked"}[action]
            conn.execute(text("UPDATE ci_sources SET state=:n, failures=0, open_again_at=NULL WHERE source_id=:s"), {"n": new, "s": sid})
            if cur["knowledge_source_id"]:
                claim(conn, tenant)
                conn.execute(text("UPDATE knowledge_sources SET status=:n, updated_at=now() WHERE source_id=:k"),
                             {"n": {"paused": "paused", "approved": "active", "revoked": "revoked"}[new], "k": cur["knowledge_source_id"]})
                claim(conn, tenant, brand)
            if action == "revoke":
                from brain_nexus.intelligence.facts import take_back

                conn.execute(text("UPDATE ci_batches SET state='cancelled', lease_until=NULL, finished_at=now() WHERE source_id=:s AND state='waiting'"), {"s": sid})
                entries = take_back(conn, self.settings, tenant, brand, "source_id = :x", {"x": sid}, p.actor_id, reason)
            self.audit(conn, p, tenant, brand, "source_changed", sid, {"source_id": sid, "action": action, "reason": reason, "facts_out_of_use": len(entries)})
        from brain_nexus.memory import withdrawals

        withdrawals.publish(self.settings, entries)
        return self.one(p, tenant, brand, sid)

    def ai(self, p: Principal, tenant: str, brand: str, source_id: str, answer: str, note: str) -> dict[str, Any]:
        """Another answer to "may AI read it" for a source that is open. A no holds at once for everything that came from it; a yes needs somebody else than the person who
        proposed the source, as at the approval."""
        self.writer(p, tenant, brand)
        sid = uuid_or_422(source_id, "source_id")
        said = ai_use.stated(p, answer, note)
        with self.scope(tenant, brand) as conn:
            cur = self._get(conn, sid, lock=True)
            if cur["state"] not in ("approved", "paused") or not cur["knowledge_source_id"]:
                raise ClientError(409, "INVALID_STATE", f"this source is {cur['state']}")
            if answer == "allowed" and is_same_person(conn, tenant, p, cur["proposed_by"]):
                raise ClientError(403, SELF_APPROVAL, "the person who proposed a source cannot open it for AI")
            claim(conn, tenant)
            before = conn.execute(text("SELECT ai_use FROM knowledge_sources WHERE source_id=:k FOR UPDATE"), {"k": cur["knowledge_source_id"]}).scalar_one()
            conn.execute(text("UPDATE knowledge_sources SET ai_use=:ai_use, ai_use_by=:ai_use_by, ai_use_at=:ai_use_at, ai_use_note=:ai_use_note, updated_at=now() WHERE source_id=:k"),
                         {**said, "k": cur["knowledge_source_id"]})
            ai_use.to_copies(conn, tenant, "source_id", cur["knowledge_source_id"], answer)
            claim(conn, tenant, brand)
            self.audit(conn, p, tenant, brand, "source_ai_use", sid, {"source_id": sid, "from": before, "to": answer, "rests_on": note})
        return self.one(p, tenant, brand, sid)


__all__ = ["COLLECTOR", "SEARCH_OFF", "SYSTEM", "Sources", "add", "judge", "static_check"]

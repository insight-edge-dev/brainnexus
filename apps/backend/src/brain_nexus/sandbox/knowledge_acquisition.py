"""Mission 41 Lane D (operator-approved beyond RC4; OP-06): taxonomy-aware knowledge acquisition (sandbox, pre-T00).

Extends the Intelligence Hub collectors (``sandbox.intelligence_collect``) to taxonomy nodes:

* sources (``knowledge_sources``) are attached to a taxonomy node. A **platform** source (operator tenant, platform
  admin only) feeds shared industry knowledge; a **client** source (its tenant, client admin only, node inside the
  client's authorized taxonomy) feeds that client's private intelligence;
* every source records its ``permission_basis``, terms / robots compliance metadata and rate limits. A source whose
  robots policy is ``disallowed`` can never be active; a real collector needs a URL, a terms URL, a recorded terms
  review and robots ``allowed`` / ``not_applicable`` (CHECK in the table, validated here first);
* URLs are SSRF-checked with the M38 egress rules (``connectors.egress``): https only, no userinfo, default port, no
  IP literals or numeric host forms, no local / internal / metadata names; ``check_resolution`` refuses loopback,
  private, link-local, CGNAT, reserved, multicast and cloud-metadata answers (every answer must be public) and
  ``check_redirect`` re-validates each redirect hop (bounded). Resolution happens only through an injected resolver;
* historical backfill (``backfill_days`` window) and continuous collection (``workflows.knowledge_schedules``:
  Temporal schedules, incremental from the cursor);
* collectors: ``fixture`` (deterministic synthetic entries derived from the node's own names and keywords, any
  industry), ``manual`` (entries supplied by the caller) and the REAL kinds ``rss``, ``website_fetch``,
  ``public_api``, ``youtube_channel``, which ship DISABLED: the adapter validates the URL statically and refuses with
  ``COLLECTOR_DISABLED`` before any network I/O (no DNS, no socket);
* Mission 43: the working collectors live in ``sandbox.knowledge_collectors`` and replace the disabled adapter only
  while ``BN_CONNECTOR_EGRESS_ENABLED`` is on (every fetch goes through the allowlisted egress fetcher); authorized
  file imports (documents, licensed data, social exports, client knowledge); enrichment, chunks and near-duplicate
  links on every stored item; failure backoff, recovery of interrupted runs and an explicit retry.

Collected items land unreviewed (context only); an independent human review makes them claim support. Instruction-like
text is quarantined, credential-like text is rejected, duplicates are skipped by content hash.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin, urlsplit

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.connectors.egress import (_HOST_RE, HARD_MAX_REDIRECTS, MAX_URL_LEN, _is_ip_literal, address_problem,
                                           numeric_host)
from brain_nexus.core import ai_use
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import (ClientError, ClientStore, claim, is_platform_admin, operator_tenant,
                                      require_client_admin, require_platform_admin, row)
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.taxonomy import (LABEL, audit_both, audit_event, authorized_roots, authorized_set, decorate,
                                       node_index, path_label, tenant_reader, uuid_or_422)
from brain_nexus.infra.db import Database
from brain_nexus.memory import enrichment
from brain_nexus.memory.embeddings import SyntheticHashingEmbedder, vec_literal
from brain_nexus.sandbox.knowledge_collectors import (IMPORT_COLLECTORS, NETWORK_COLLECTORS, NetworkCollector, backoff,
                                                       channel_feed_url, collection_on, default_egress, extract_document,
                                                       handed_over)

UTC = timezone.utc
FIXTURE, MANUAL = "fixture", "manual"
REAL_COLLECTORS = NETWORK_COLLECTORS
ENTRY_COLLECTORS = (MANUAL,) + IMPORT_COLLECTORS  # a human supplies the entries or the file
COLLECTORS = (FIXTURE, MANUAL) + REAL_COLLECTORS + IMPORT_COLLECTORS
SOURCE_TYPES = ("website", "rss_feed", "api", "dataset", "publication", "manual_entry", "fixture", "youtube_channel",
                "competitor", "social", "licensed_data", "document", "client_knowledge")
DEFAULT_TYPE = {FIXTURE: "fixture", "rss": "rss_feed", "website_fetch": "website", "public_api": "api",
                "youtube_channel": "youtube_channel", "document_upload": "document", "licensed_import": "licensed_data",
                "social_export": "social", "client_knowledge": "client_knowledge"}
# a refusal by configuration or policy is not a source failure: it does not back the source off
NOT_A_FAILURE = frozenset({"COLLECTOR_DISABLED", "EGRESS_DISABLED", "KILL_SWITCH", "NO_POLICY", "HOST_NOT_ALLOWLISTED",
                           "CONNECTOR_UNKNOWN", "CONNECTOR_NOT_APPROVED", "CONNECTOR_RECORD_ENDED", "CONNECTOR_MAY_NOT"})  # core.connector_records
STALE_RUN = timedelta(minutes=30)
MAX_ATTEMPTS = 5
PERMISSION_BASES = ("own_property", "public_api_terms", "licensed", "client_supplied", "open_license")
ROBOTS = ("allowed", "disallowed", "not_applicable", "unknown")
SYSTEM_ACTOR = "system:knowledge-scheduler"
ALLOWED_SCHEMES = frozenset({"https"})
DENY_HOSTS = frozenset({"localhost", "metadata", "metadata.google.internal", "instance-data", "kubernetes",
                        "kubernetes.default", "host.docker.internal", "gateway.docker.internal"})
DENY_SUFFIXES = (".localhost", ".local", ".internal", ".intranet", ".lan", ".home.arpa", ".corp", ".localdomain",
                 ".svc", ".cluster.local")
MAX_REDIRECTS = 3
SOURCE_COLS = ("source_id, tenant_id, level, node_id, name, source_type, url, collector, permission_basis, terms_url,"
               " terms_reviewed_by, terms_reviewed_at, robots_policy, robots_checked_at, attribution_required,"
               " attribution_text, compliance_notes, rate_limit_per_minute, max_items_per_run, min_interval_minutes,"
               " fetch_interval_minutes, sandbox_interval_seconds, backfill_days, retention_days, status, cursor,"
               " last_collected_at, last_run_at, schedule_state, schedule_error, schedule_synced_at, synthetic,"
               " created_by, created_at, updated_at, competitor_label, consecutive_failures, next_retry_at,"
               " last_error_code, trust, fresh_for_days, ai_use, ai_use_by, ai_use_at, ai_use_note")
RUN_COLS = ("run_id, tenant_id, source_id, level, mode, trigger, collector, status, window_start, window_end,"
            " cursor_before, cursor_after, new_count, duplicate_count, rejected_count, quarantined_count, error_code,"
            " idempotency_key, temporal_workflow_id, actor_id, detail, synthetic, started_at, finished_at, attempt,"
            " retry_of")


# ---- SSRF-safe URL validation ----------------------------------------------------------------------------------------
class UrlRefused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


Resolver = Callable[[str, int], Sequence[str]]


def check_url(url: str, *, schemes: frozenset[str] = ALLOWED_SCHEMES) -> tuple[str, int]:
    """Static checks (no I/O). Returns ``(host, port)``; raises ``UrlRefused`` with a stable code."""
    if not isinstance(url, str) or not url or len(url) > MAX_URL_LEN or any(c in url for c in "\r\n\t\x00 \\"):
        raise UrlRefused("URL_INVALID", "URL is empty, too long or contains whitespace/control characters")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise UrlRefused("URL_INVALID", "unparseable URL") from None
    scheme = parts.scheme.lower()
    if scheme not in schemes:
        raise UrlRefused("SCHEME_REFUSED", f"scheme {scheme or '(none)'} is not allowed (https only)")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise UrlRefused("CREDENTIALS_IN_URL", "userinfo in URLs is refused")
    if parts.fragment:
        raise UrlRefused("URL_INVALID", "fragments are refused")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise UrlRefused("URL_INVALID", "missing host")
    if _is_ip_literal(host):
        why = address_problem(host.strip("[]"))
        raise UrlRefused(why or "IP_LITERAL_REFUSED", "IP literals are refused (name a public DNS host)")
    if numeric_host(host):
        raise UrlRefused("IP_LITERAL_REFUSED", "numeric host forms are refused")
    if not _HOST_RE.match(host):
        raise UrlRefused("HOST_INVALID", "host is not a valid DNS name (IDNs must be punycode)")
    if host in DENY_HOSTS or host.endswith(DENY_SUFFIXES) or "." not in host:
        raise UrlRefused("HOST_DENIED", "local, internal and metadata host names are refused")
    if port not in (None, 443):
        raise UrlRefused("PORT_REFUSED", "only the default https port is allowed")
    return host, 443


def check_resolution(host: str, port: int, resolver: Resolver) -> list[str]:
    """Every resolved address must be public unicast (a mixed answer is a rebinding/poisoning signal)."""
    try:
        addrs = list(resolver(host, port))
    except (OSError, UnicodeError) as e:
        raise UrlRefused("DNS_FAILED", type(e).__name__) from None
    if not addrs:
        raise UrlRefused("DNS_EMPTY", "no address")
    for a in addrs:
        if (why := address_problem(a)) is not None:
            raise UrlRefused(why, "a resolved address is not a public unicast address")
    return addrs


def check_redirect(current_url: str, location: str, hop: int, resolver: Resolver, *,
                   max_hops: int = MAX_REDIRECTS) -> str:
    """Validate one redirect hop exactly like the first request (fresh resolution). Returns the absolute URL."""
    if hop > min(max_hops, HARD_MAX_REDIRECTS):
        raise UrlRefused("TOO_MANY_REDIRECTS", f"more than {min(max_hops, HARD_MAX_REDIRECTS)} redirects")
    nxt = urljoin(current_url, location)
    host, port = check_url(nxt)
    check_resolution(host, port, resolver)
    return nxt


def validate_chain(url: str, redirects: Sequence[str], resolver: Resolver, *, max_hops: int = MAX_REDIRECTS) -> dict:
    """The whole decision for a URL and the redirect chain a fetch would follow (used by tests and the API)."""
    host, port = check_url(url)
    addrs = check_resolution(host, port, resolver)
    cur = url
    for i, loc in enumerate(redirects, start=1):
        cur = check_redirect(cur, loc, i, resolver, max_hops=max_hops)
    return {"url": url, "final_url": cur, "host": host, "addresses": addrs, "hops": len(redirects)}


# ---- collectors ----------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class KnowledgeEntry:
    external_ref: str | None
    title: str
    content: str
    published_at: datetime | None
    synthetic: bool


class CollectorError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


_ANGLES = ("a beginner explainer", "a common-mistakes checklist", "a step-by-step how-to",
           "a myth-versus-fact comparison", "a short FAQ")


class TaxonomyFixtureCollector:
    """SYNTHETIC. One deterministic entry per UTC day of the window, built from the node's own names and keywords
    (any industry: nothing here knows about finance or any other domain). Links use the reserved ``.invalid`` TLD."""

    kind, synthetic = FIXTURE, True

    def fetch(self, source: dict[str, Any], node: dict[str, Any], since: datetime, until: datetime,
              limit: int) -> list[KnowledgeEntry]:
        keywords = list(node.get("keywords") or []) or [node["name"].lower()]
        path = node.get("path_label") or node["name"]
        day = since.astimezone(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
        if day <= since:
            day += timedelta(days=1)
        out: list[KnowledgeEntry] = []
        while day <= until and len(out) < limit:
            h = int(hashlib.sha256(f"{source['source_id']}:{day.date().isoformat()}".encode()).hexdigest(), 16)
            kw = keywords[h % len(keywords)]
            angle = _ANGLES[(h // 7) % len(_ANGLES)]
            slug = re.sub(r"[^a-z0-9]+", "-", kw.lower()).strip("-") or "topic"
            out.append(KnowledgeEntry(
                external_ref=f"https://fixtures.invalid/{node['slug']}/{day.date().isoformat()}/{slug}",
                title=f"{node['name']}: audience questions about {kw} ({day.date().isoformat()})",
                # the source name keeps two fixture sources on one node from producing "duplicate" synthetic entries
                content=(f"SYNTHETIC sandbox fixture ({source.get('name') or 'fixture source'}) for {path}. Recurring "
                         f"audience interest in '{kw}' suggests {angle}. Keep it factual, general and non-promotional; "
                         f"cite the brand's own approved knowledge for any specific claim."),
                published_at=day, synthetic=True))
            day += timedelta(days=1)
        return out


class ManualCollector:
    """Entries supplied by the caller (a human), exactly as given. Not synthetic."""

    kind, synthetic = MANUAL, False

    def __init__(self, entries: list[dict[str, Any]] | None):
        self.entries = entries or []

    def fetch(self, source: dict[str, Any], node: dict[str, Any], since: datetime, until: datetime,
              limit: int) -> list[KnowledgeEntry]:
        out = []
        for e in self.entries[:limit]:
            pub = e.get("published_at")
            if isinstance(pub, str):
                pub = datetime.fromisoformat(pub.replace("Z", "+00:00"))
            out.append(KnowledgeEntry(external_ref=e.get("external_ref"), title=str(e["title"]),
                                      content=str(e["content"]), published_at=pub, synthetic=False))
        return out


class DisabledNetworkCollector:
    """A real collector kind. It exists so a source can be registered with its permission basis and compliance
    record; every fetch validates the URL statically and then refuses before any I/O (no DNS, no socket)."""

    synthetic = False

    def __init__(self, kind: str):
        self.kind = kind

    def fetch(self, source: dict[str, Any], node: dict[str, Any], since: datetime, until: datetime,
              limit: int) -> list[KnowledgeEntry]:
        try:
            check_url(source.get("url") or "")
        except UrlRefused as e:
            raise CollectorError(e.code, e.message) from None
        raise CollectorError("COLLECTOR_DISABLED", f"the {self.kind} collector is disabled in the sandbox (external "
                             "access is off); no request was made")


COMPANY_RESEARCH = "company_research"  # Mission 48: sources of ``brain_nexus.intelligence``; never read by this module


def collector_for(kind: str, entries: list[dict[str, Any]] | None = None, egress: Any = None):
    if kind == FIXTURE:
        return TaxonomyFixtureCollector()
    if kind in ENTRY_COLLECTORS:
        return ManualCollector(entries)
    if kind in REAL_COLLECTORS and egress is not None:
        return NetworkCollector(kind, egress)
    if kind in REAL_COLLECTORS:
        return DisabledNetworkCollector(kind)
    raise CollectorError("COLLECTOR_UNKNOWN", f"unknown collector {kind!r}")


def freshness_label(src: dict[str, Any], now: datetime) -> str:
    if src.get("status") == "revoked":
        return "revoked"
    if src.get("collector") in ENTRY_COLLECTORS:
        return "manual"
    if src.get("collector") in REAL_COLLECTORS and not collection_on():
        return "collector_disabled"
    last = src.get("last_collected_at")
    if last is None:
        return "never_collected"
    if isinstance(last, str):
        last = datetime.fromisoformat(last.replace("Z", "+00:00"))
    iv = int(src.get("sandbox_interval_seconds") or 0) or int(src.get("fetch_interval_minutes") or 1440) * 60
    age = (now - last).total_seconds()
    if days := src.get("fresh_for_days"):  # Mission 45: a person said how long this source's knowledge stays good
        return "stale" if age > days * 86400 else ("aging" if age > days * 86400 * 0.75 else "fresh")
    return "fresh" if age <= 1.5 * iv else ("aging" if age <= 3 * iv else "stale")


def next_collection(src: dict[str, Any], now: datetime) -> str | None:
    """When the stored schedule collects next (its slots start at the epoch, as Temporal counts them); None when it does not."""
    if src.get("status") != "active" or src.get("schedule_state") != "synced":
        return None
    iv = int(src.get("sandbox_interval_seconds") or 0) or int(src.get("fetch_interval_minutes") or 1440) * 60
    at = now
    if retry := src.get("next_retry_at"):  # after failures the runs before this time are refused
        at = max(at, datetime.fromisoformat(str(retry).replace("Z", "+00:00")))
    return format_utc(datetime.fromtimestamp((int(at.timestamp()) // iv + 1) * iv, UTC))


def _sha(s: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", s.strip().lower()).encode("utf-8")).hexdigest()


def _instruction_like(s: str) -> bool:
    from brain_nexus.sandbox.intelligence_collect import instruction_like_text

    return instruction_like_text(s)


# ---- sources + runner ------------------------------------------------------------------------------------------------
@dataclass
class KnowledgeAcquisition:
    db: Database
    settings: Settings
    embedder: SyntheticHashingEmbedder = field(default_factory=SyntheticHashingEmbedder)
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    egress: Any = None  # connectors.egress.EgressFetcher; None = the configured one (off by default)
    schedules: Any = None  # workflows.knowledge_schedules.KnowledgeSchedules (built lazily)

    def _sched(self):
        if self.schedules is None:
            from brain_nexus.workflows.knowledge_schedules import KnowledgeSchedules

            self.schedules = KnowledgeSchedules(self.db)
        return self.schedules

    def _deployed(self) -> bool:
        from brain_nexus.config.environment import DEPLOYED, canonical_env

        return canonical_env(self.settings.env) in DEPLOYED

    def _owner(self, p: Principal | None, level: str, tenant_id: str | None) -> str:
        """The tenant that owns a source of ``level`` and the authorization for acting on it."""
        if level == "shared":
            if p is not None:
                require_platform_admin(p)
            return operator_tenant()
        if level != "client" or not tenant_id:
            raise ClientError(422, "VALIDATION_FAILED", "level is 'shared' or 'client' (with tenant_id)")
        if p is not None:
            require_client_admin(p, tenant_id)
        return tenant_id

    def _scope(self, tenant: str):
        from contextlib import contextmanager

        @contextmanager
        def cm():
            with self.db.scoped(tenant) as conn:
                if tenant == operator_tenant():
                    claim(conn, tenant, platform=True)
                yield conn
        return cm()

    # ---- registration ---------------------------------------------------------------------------------------
    def create_source(self, p: Principal, level: str, tenant_id: str | None, body: dict[str, Any]) -> dict[str, Any]:
        tenant = self._owner(p, level, tenant_id)
        collector = body.get("collector") or FIXTURE
        if collector not in COLLECTORS:
            raise ClientError(422, "VALIDATION_FAILED", "collector must be one of " + ", ".join(COLLECTORS))
        basis = body.get("permission_basis")
        if basis not in PERMISSION_BASES:
            raise ClientError(422, "PERMISSION_BASIS_REQUIRED", "permission_basis must be one of "
                              + ", ".join(PERMISSION_BASES))
        if level == "shared" and basis == "client_supplied":
            raise ClientError(422, "VALIDATION_FAILED", "a platform source cannot rest on client-supplied rights")
        robots = body.get("robots_policy") or "not_applicable"
        if robots not in ROBOTS:
            raise ClientError(422, "VALIDATION_FAILED", "robots_policy must be one of " + ", ".join(ROBOTS))
        if robots == "disallowed":
            raise ClientError(422, "ROBOTS_DISALLOWED", "the site's robots policy disallows collection")
        for key in ("url", "terms_url"):
            if body.get(key):
                try:
                    check_url(body[key])
                except UrlRefused as e:
                    raise ClientError(422, "URL_REFUSED", e.message, {"field": key, "reason": e.code}) from None
        if body.get("source_type") and body["source_type"] not in SOURCE_TYPES:
            raise ClientError(422, "VALIDATION_FAILED", "source_type must be one of " + ", ".join(SOURCE_TYPES))
        if (body.get("source_type") == "competitor") != bool((body.get("competitor_label") or "").strip()):
            raise ClientError(422, "VALIDATION_FAILED", "a competitor source (and only one) names its competitor_label")
        if collector == "client_knowledge" and level != "client":
            raise ClientError(422, "VALIDATION_FAILED", "client knowledge is never a platform source")
        if collector == "licensed_import" and (basis != "licensed" or not body.get("terms_reviewed")
                                               or not (body.get("compliance_notes") or "").strip()):
            raise ClientError(422, "COMPLIANCE_REQUIRED", "a licensed import needs permission_basis licensed, a "
                              "recorded terms review and the licence reference in compliance_notes")
        if collector == "social_export" and (basis not in ("own_property", "client_supplied")
                                             or not (body.get("compliance_notes") or "").strip()):
            raise ClientError(422, "COMPLIANCE_REQUIRED", "a social export needs the account owner's authorization: "
                              "permission_basis own_property or client_supplied, and its reference in "
                              "compliance_notes")
        if collector == "youtube_channel" and body.get("url"):
            try:
                channel_feed_url(body["url"])
            except CollectorError as e:
                raise ClientError(422, e.code, e.message) from None
        if collector in REAL_COLLECTORS:
            if not body.get("url") or not body.get("terms_url") or not body.get("terms_reviewed"):
                raise ClientError(422, "COMPLIANCE_REQUIRED", "a real collector needs url, terms_url and a recorded "
                                  "terms review (terms_reviewed=true)")
            if robots not in ("allowed", "not_applicable"):
                raise ClientError(422, "COMPLIANCE_REQUIRED", "a real collector needs robots_policy allowed or "
                                  "not_applicable")
        if body.get("sandbox_interval_seconds") and self._deployed():
            raise ClientError(422, "SANDBOX_CADENCE_REFUSED", "the sandbox test cadence is refused in deployed "
                              "profiles")
        if secret_kinds(json.dumps({k: v for k, v in body.items() if isinstance(v, str)})):
            raise ClientError(422, "SECRET_REFUSED", "a field looks like it contains a credential")
        node = uuid_or_422(body["node_id"], "node_id")
        if level == "shared":
            ClientStore(self.db, self.settings).ensure_operator()
        with self._scope(tenant) as conn:
            index = node_index(conn)
            if node not in index or decorate(index, node)["effective_status"] != "active":
                raise ClientError(404, "NOT_FOUND", "active taxonomy node not found")
            if level == "client" and node not in authorized_set(index, authorized_roots(conn, tenant)):
                raise ClientError(403, "NICHE_NOT_AUTHORIZED", "the node is not inside this client's authorized "
                                  "taxonomy")
            reviewed = bool(body.get("terms_reviewed"))
            sid = str(conn.execute(text(
                "INSERT INTO knowledge_sources (tenant_id, level, node_id, name, source_type, url, collector,"
                " permission_basis, terms_url, terms_reviewed_by, terms_reviewed_at, robots_policy, robots_checked_at,"
                " attribution_required, attribution_text, compliance_notes, rate_limit_per_minute, max_items_per_run,"
                " min_interval_minutes, fetch_interval_minutes, sandbox_interval_seconds, backfill_days,"
                " retention_days, synthetic, created_by, competitor_label, trust, fresh_for_days,"
                f" {ai_use.COLUMNS}) VALUES (:t, :lv, :n, :name, :st, :url, :col, :pb, :tu,"
                " :trb, :tra, :rp, :rca, :ar, :at, :cn, :rl, :mi, :mn, :fi, :sbx, :bd, :rd, :syn, :a, :cl, :trust, :fresh,"
                f" {ai_use.VALUES}) RETURNING source_id"),
                {**ai_use.stated(p, body.get("ai_use"), body.get("ai_use_note")), "t": tenant, "lv": level, "n": node, "name": body["name"].strip(), "trust": body.get("trust") or "normal",
                 "fresh": body.get("fresh_for_days"),
                 "st": body.get("source_type") or DEFAULT_TYPE.get(collector, "manual_entry"),
                 "url": body.get("url"), "col": collector, "pb": basis, "tu": body.get("terms_url"),
                 "trb": p.actor_id if reviewed else None, "tra": self.clock() if reviewed else None, "rp": robots,
                 "rca": self.clock() if robots in ("allowed", "disallowed") else None,
                 "ar": bool(body.get("attribution_required")), "at": body.get("attribution_text"),
                 "cn": body.get("compliance_notes"), "rl": int(body.get("rate_limit_per_minute") or 6),
                 "mi": int(body.get("max_items_per_run") or 20), "mn": int(body.get("min_interval_minutes") or 60),
                 "fi": int(body.get("fetch_interval_minutes") or 1440), "sbx": body.get("sandbox_interval_seconds"),
                 "bd": int(body.get("backfill_days") or 30), "rd": int(body.get("retention_days") or 365),
                 "syn": collector == FIXTURE, "a": p.actor_id,
                 "cl": (body.get("competitor_label") or "").strip() or None}).scalar_one())
            ev = "platform.knowledge.source_created" if level == "shared" else "client.knowledge.source_created"
            detail = {"source_id": sid, "node_id": node, "collector": collector, "permission_basis": basis}
            if level == "shared":
                audit_event(conn, self.settings, tenant=tenant, actor=p.actor_id, event_type=ev, ref=sid,
                            detail=detail, niche=node)
            else:
                audit_both(conn, self.settings, p, tenant, ev, sid, detail, niche=node)
        self._sched().sync(tenant, [sid])
        return self.get_source(p, level, tenant_id, sid)

    def _source(self, conn: Connection, tenant: str, sid: str, *, lock: bool = False) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {SOURCE_COLS} FROM knowledge_sources WHERE source_id=:s AND tenant_id=:t"
                              + (" FOR UPDATE" if lock else "")), {"s": sid, "t": tenant}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "knowledge source not found")
        return row(r)

    def _present(self, src: dict[str, Any], index: dict[str, Any]) -> dict[str, Any]:
        nid = str(src["node_id"])
        return {**src, "node_path": path_label(index, nid) if nid in index else None,
                "freshness": freshness_label(src, self.clock()), "next_collection_at": next_collection(src, self.clock()),
                "collector_enabled": src["collector"] not in REAL_COLLECTORS or self._way_open(),
                "network_access": src["collector"] in REAL_COLLECTORS and self._way_open()}

    def _way_open(self) -> bool:
        return self.egress is not None or collection_on()

    def _hand_over(self, level: str, tenant: str, source_id: str, **args: Any) -> dict[str, Any] | None:
        """Mission 48 (B-16): the research worker reads for this program, which has no way out. None: it is read (or refused) here."""
        if self.egress is not None or not handed_over():
            return None
        with self._scope(tenant) as conn:
            src = self._source(conn, tenant, source_id)
        if src["collector"] not in REAL_COLLECTORS or src["level"] != level:
            return None
        from brain_nexus.workflows.feed_collection import HandOverFailed, hand_over

        try:
            got = hand_over("knowledge", {"level": level, "tenant_id": tenant if level == "client" else None, "source_id": source_id, **args},
                            key=args.get("idempotency_key"))
        except HandOverFailed:
            raise ClientError(503, "COLLECTION_WAITING", "the program that reads websites did not answer yet; the list of collections shows it when it ran") from None
        if got.refused is not None:
            raise ClientError(got.refused["status"], got.refused["code"], got.refused["message"])
        return got.run

    def _egress(self) -> Any:
        return self.egress if self.egress is not None else default_egress(self.db)

    def get_source(self, p: Principal, level: str, tenant_id: str | None, source_id: str) -> dict[str, Any]:
        tenant = operator_tenant() if level == "shared" else (tenant_id or "")
        if level == "shared":
            require_platform_admin(p)
        else:
            tenant_reader(p, tenant)
        sid = uuid_or_422(source_id, "source_id")
        with self._scope(tenant) as conn:
            src = self._source(conn, tenant, sid)
            if src["level"] != level:
                raise ClientError(404, "NOT_FOUND", "knowledge source not found")
            return self._present(src, node_index(conn))

    def list_sources(self, p: Principal, level: str, tenant_id: str | None) -> dict[str, Any]:
        tenant = operator_tenant() if level == "shared" else (tenant_id or "")
        if level == "shared":
            require_platform_admin(p)
        else:
            tenant_reader(p, tenant)
        with self._scope(tenant) as conn:
            index = node_index(conn)
            rows = [row(r) for r in conn.execute(text(
                f"SELECT {SOURCE_COLS} FROM knowledge_sources WHERE tenant_id=:t AND level=:lv ORDER BY created_at"
                " DESC LIMIT 500"), {"t": tenant, "lv": level}).mappings()]
        return {"level": level, "tenant_id": tenant, "sources": [self._present(r, index) for r in rows],
                "label": LABEL, "network_access": self._way_open(), "may_change": self._may_change(p, level, tenant)}

    def _may_change(self, p: Principal, level: str, tenant: str) -> bool:
        try:
            self._owner(p, level, tenant)
        except ClientError:
            return False
        return True

    def set_status(self, p: Principal, level: str, tenant_id: str | None, source_id: str,
                   status: str) -> dict[str, Any]:
        tenant = self._owner(p, level, tenant_id)
        sid = uuid_or_422(source_id, "source_id")
        if status not in ("active", "paused", "revoked"):
            raise ClientError(422, "VALIDATION_FAILED", "status must be active, paused or revoked")
        with self._scope(tenant) as conn:
            src = self._source(conn, tenant, sid, lock=True)
            if src["level"] != level:
                raise ClientError(404, "NOT_FOUND", "knowledge source not found")
            if src["status"] == "revoked":
                raise ClientError(409, "SOURCE_REVOKED", "a revoked source is final")
            if status == "active" and src["robots_policy"] == "disallowed":
                raise ClientError(409, "ROBOTS_DISALLOWED", "the site's robots policy disallows collection")
            conn.execute(text("UPDATE knowledge_sources SET status=:s, updated_at=now() WHERE source_id=:i"),
                         {"s": status, "i": sid})
            if level == "shared":
                audit_event(conn, self.settings, tenant=tenant, actor=p.actor_id,
                            event_type="platform.knowledge.source_status", ref=sid,
                            detail={"source_id": sid, "status": status})
            else:
                audit_both(conn, self.settings, p, tenant, "client.knowledge.source_status", sid,
                           {"source_id": sid, "status": status})
        self._sched().sync(tenant, [sid])
        return self.get_source(p, level, tenant_id, sid)

    def change_source(self, p: Principal, level: str, tenant_id: str | None, source_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Name, refresh time, trust and how long its knowledge stays good (Mission 45). What the source is and why it may
        be used stays as it was registered. A new trust holds for what was collected already, too."""
        tenant = self._owner(p, level, tenant_id)
        sid = uuid_or_422(source_id, "source_id")
        change = {k: body[k] for k in ("name", "fetch_interval_minutes", "trust", "fresh_for_days") if k in body}
        if not change or any(v is None for k, v in change.items() if k != "fresh_for_days"):
            raise ClientError(422, "VALIDATION_FAILED", "nothing to change was given")
        if "name" in change:
            change["name"] = change["name"].strip()
            if not change["name"] or secret_kinds(change["name"]):
                raise ClientError(422, "VALIDATION_FAILED", "a source needs a name")
        with self._scope(tenant) as conn:
            src = self._source(conn, tenant, sid, lock=True)
            if src["level"] != level:
                raise ClientError(404, "NOT_FOUND", "knowledge source not found")
            if src["status"] == "revoked":
                raise ClientError(409, "SOURCE_REVOKED", "a revoked source is final")
            if change.get("fetch_interval_minutes") and change["fetch_interval_minutes"] < src["min_interval_minutes"]:
                raise ClientError(422, "INTERVAL_TOO_SHORT", f"this source may be read every {src['min_interval_minutes']} minutes at most")
            conn.execute(text(f"UPDATE knowledge_sources SET {', '.join(f'{k}=:{k}' for k in change)}, updated_at=now() WHERE source_id=:i"),
                         {**change, "i": sid})
            if "trust" in change:
                table = "shared_knowledge_items" if level == "shared" else "client_intelligence_items"
                conn.execute(text(f"UPDATE {table} SET trust=:tr WHERE tenant_id=:t AND source_id=:i"),
                             {"tr": change["trust"], "t": tenant, "i": sid})
            detail = {"source_id": sid, "changed": {k: {"from": src[k], "to": v} for k, v in change.items() if k != "name"},
                      "renamed": "name" in change}
            if level == "shared":
                audit_event(conn, self.settings, tenant=tenant, actor=p.actor_id, event_type="platform.knowledge.source_changed", ref=sid,
                            detail=detail)
            else:
                audit_both(conn, self.settings, p, tenant, "client.knowledge.source_changed", sid, detail)
        if "fetch_interval_minutes" in change:
            self._sched().sync(tenant, [sid])
        return self.get_source(p, level, tenant_id, sid)

    def runs(self, p: Principal, level: str, tenant_id: str | None, source_id: str) -> dict[str, Any]:
        self.get_source(p, level, tenant_id, source_id)  # authorization + existence
        tenant = operator_tenant() if level == "shared" else (tenant_id or "")
        with self._scope(tenant) as conn:
            rows = [row(r) for r in conn.execute(text(
                f"SELECT {RUN_COLS} FROM knowledge_collection_runs WHERE tenant_id=:t AND source_id=:s"
                " ORDER BY started_at DESC LIMIT 100"), {"t": tenant, "s": source_id}).mappings()]
        return {"source_id": source_id, "runs": rows}

    # ---- the runner -----------------------------------------------------------------------------------------
    def run(self, p: Principal | None, level: str, tenant_id: str | None, source_id: str, *, mode: str = "incremental",
            trigger: str = "api", idempotency_key: str | None = None, entries: list[dict[str, Any]] | None = None,
            temporal_workflow_id: str | None = None, actor_id: str | None = None,
            document: dict[str, Any] | None = None, retry_of: dict[str, Any] | None = None) -> dict[str, Any]:
        """One collection run: run row first (own transaction), fetch with no transaction held, then one transaction
        persists items + cursor + counts. ``p`` None means the scheduler (system actor, schedule trigger)."""
        tenant = self._owner(p, level, tenant_id)
        actor = p.actor_id if p is not None else (actor_id or SYSTEM_ACTOR)
        sid = uuid_or_422(source_id, "source_id")
        if mode not in ("backfill", "incremental"):
            raise ClientError(422, "VALIDATION_FAILED", "mode must be backfill or incremental")
        if (p is not None and not entries and document is None and
                (done := self._hand_over(level, tenant, sid, mode=mode, trigger=trigger, idempotency_key=idempotency_key, actor_id=actor, retry_of=retry_of))):
            return done
        now = self.clock()
        with self._scope(tenant) as conn:
            src = self._source(conn, tenant, sid, lock=True)
            if src["level"] != level:
                raise ClientError(404, "NOT_FOUND", "knowledge source not found")
            if idempotency_key:
                dup = conn.execute(text(f"SELECT {RUN_COLS} FROM knowledge_collection_runs WHERE tenant_id=:t AND"
                                        " source_id=:s AND idempotency_key=:k"),
                                   {"t": tenant, "s": sid, "k": idempotency_key}).mappings().first()
                if dup is not None:
                    return {**row(dup), "duplicate": True}
            if level == "client":  # Mission 41 lane F: a suspended / archived client starts no new collection
                st = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tenant}).scalar()
                if st in ("suspended", "archived"):
                    raise ClientError(403, f"CLIENT_{st.upper()}", f"client is {st}: new collection is refused")
            if src["status"] != "active":
                raise ClientError(409, "SOURCE_NOT_ACTIVE", f"the source is {src['status']}")
            if src["robots_policy"] == "disallowed":
                raise ClientError(409, "ROBOTS_DISALLOWED", "the site's robots policy disallows collection")
            if src["collector"] == COMPANY_RESEARCH:
                raise ClientError(409, "READ_BY_RESEARCH", "this website belongs to the company research of a brand; it is read there, in parts")
            if src["collector"] in ENTRY_COLLECTORS and not entries:
                raise ClientError(422, "ENTRIES_REQUIRED", "this source collects only the entries or file supplied")
            if entries and src["collector"] not in ENTRY_COLLECTORS:
                raise ClientError(422, "ENTRIES_NOT_ALLOWED", "only a manual source accepts supplied entries")
            # the taxonomy decision is re-made on every run: a retired node or a revoked client authorization stops
            # collection at once (the source row itself stays, auditable)
            index = node_index(conn)
            nid = str(src["node_id"])
            if nid not in index or decorate(index, nid)["effective_status"] != "active":
                raise ClientError(409, "NODE_NOT_ACTIVE", "the source's taxonomy node is retired or missing")
            if level == "client" and nid not in authorized_set(index, authorized_roots(conn, tenant)):
                raise ClientError(403, "NICHE_NOT_AUTHORIZED", "the source's node is no longer inside this client's "
                                  "authorized taxonomy")
            recent = conn.execute(text("SELECT count(*) FROM knowledge_collection_runs WHERE tenant_id=:t AND"
                                       " source_id=:s AND started_at > :since"),
                                  {"t": tenant, "s": sid, "since": now - timedelta(minutes=1)}).scalar_one()
            if recent >= src["rate_limit_per_minute"]:
                raise ClientError(429, "RATE_LIMITED", "the source's rate limit (runs per minute) is reached",
                                  {"rate_limit_per_minute": src["rate_limit_per_minute"]})
            if trigger == "schedule" and src["last_run_at"] is not None:
                last = datetime.fromisoformat(src["last_run_at"].replace("Z", "+00:00"))
                gap = int(src["sandbox_interval_seconds"] or 0) or src["min_interval_minutes"] * 60
                if (now - last).total_seconds() < gap * 0.9:
                    raise ClientError(429, "RATE_LIMITED", "the source's minimum interval has not elapsed")
            if trigger == "schedule" and src["next_retry_at"] is not None:
                if now < datetime.fromisoformat(src["next_retry_at"].replace("Z", "+00:00")):
                    raise ClientError(429, "RETRY_BACKOFF", "the source is backing off after repeated failures")
            self._recover(conn, tenant, sid, now)
            running = conn.execute(text("SELECT 1 FROM knowledge_collection_runs WHERE tenant_id=:t AND source_id=:s"
                                        " AND status='running'"), {"t": tenant, "s": sid}).first()
            if running is not None and src["collector"] in REAL_COLLECTORS:
                raise ClientError(409, "RUN_IN_PROGRESS", "a collection of this source is still running")
            cursor = src["cursor"] or {}
            position = cursor.get("position")
            if mode == "incremental" and position:
                since = datetime.fromisoformat(position.replace("Z", "+00:00"))
            else:
                mode, since = "backfill", now - timedelta(days=int(src["backfill_days"]))
            if retry_of is not None and retry_of["window_start"]:  # the failed window again, up to now
                since = datetime.fromisoformat(retry_of["window_start"].replace("Z", "+00:00"))
            if src["collector"] in ENTRY_COLLECTORS:
                mode = "manual"  # the supplied entries are the whole run: no backfill / incremental window applies
            run_id = str(conn.execute(text(
                "INSERT INTO knowledge_collection_runs (tenant_id, source_id, level, mode, trigger, collector, status,"
                " window_start, window_end, cursor_before, idempotency_key, temporal_workflow_id, actor_id, synthetic,"
                " started_at, attempt, retry_of) VALUES (:t, :s, :lv, :m, :tr, :c, 'running', :ws, :we,"
                " CAST(:cb AS jsonb), :k, :wf, :a, :syn, :we, :att, CAST(:ro AS uuid)) RETURNING run_id"),
                {"t": tenant, "s": sid, "lv": level, "m": mode, "tr": trigger, "c": src["collector"], "ws": since,
                 "we": now, "cb": json.dumps(cursor), "k": idempotency_key, "wf": temporal_workflow_id, "a": actor,
                 "syn": src["collector"] == FIXTURE,
                 "att": int(retry_of["attempt"]) + 1 if retry_of is not None else 1,
                 "ro": retry_of["run_id"] if retry_of is not None else None}).scalar_one())
            conn.execute(text("UPDATE knowledge_sources SET last_run_at=:n WHERE source_id=:s"), {"n": now, "s": sid})
            node = decorate(index, nid)
        # fetch: no transaction held; real collectors refuse here before any I/O
        collector = collector_for(src["collector"], entries, self._egress())
        if isinstance(collector, NetworkCollector):
            collector.correlation_id = f"knowledge-run-{run_id}"
        try:
            fetched = collector.fetch(src, node, since, now, len(entries) if entries else int(src["max_items_per_run"]))
            error = None
        except CollectorError as e:
            fetched, error = [], e
        except Exception as e:  # noqa: BLE001 - the run must not stay "running"; the type is recorded, no content
            fetched, error = [], CollectorError("COLLECTOR_ERROR", type(e).__name__)
        fetch_info = {**getattr(collector, "detail", {}), "network_calls": getattr(collector, "network_calls", 0)}
        with self._scope(tenant) as conn:
            if error is not None:
                conn.execute(text("UPDATE knowledge_collection_runs SET status='failed', error_code=:e,"
                                  " finished_at=:fin, detail=CAST(:d AS jsonb) WHERE run_id=:r"),
                             {"e": error.code, "d": json.dumps({**fetch_info, "message": error.message}),
                              "r": run_id, "fin": max(self.clock(), now)})
                if error.code not in NOT_A_FAILURE:
                    fails = int(src["consecutive_failures"]) + 1
                    conn.execute(text("UPDATE knowledge_sources SET consecutive_failures=:n, next_retry_at=:at,"
                                      " last_error_code=:e WHERE source_id=:s"),
                                 {"n": fails, "at": now + backoff(fails), "e": error.code[:64], "s": sid})
                audit_event(conn, self.settings, tenant=tenant, actor=actor, event_type="knowledge.collection_failed",
                            ref=run_id, detail={"run_id": run_id, "source_id": sid, "error_code": error.code},
                            ok=False)
                return self._run_row(conn, tenant, run_id)
            counts = {"new": 0, "duplicate": 0, "rejected": 0, "quarantined": 0}
            new_ids: list[str] = []
            near = 0
            latest = position
            if getattr(collector, "position", None) is not None:
                iso = format_utc(collector.position)
                latest = iso if latest is None or iso > latest else latest
            table = "shared_knowledge_items" if level == "shared" else "client_intelligence_items"
            for e in fetched:
                body = f"{e.title}\n{e.content}"
                if secret_kinds(body) or not e.title.strip() or not e.content.strip():
                    counts["rejected"] += 1
                    continue
                quarantined = _instruction_like(body)
                v = self.embedder.embed([body]).vectors[0]
                kind_cols = ("source_kind, source_id" if level == "shared" else "origin, source_id")
                kind_vals = "'curated_source', :s" if level == "shared" else "'collected', :s"
                r = conn.execute(text(
                    f"INSERT INTO {table} (tenant_id, node_id, title, content, content_sha256, {kind_cols}, run_id,"
                    " source_label, permission_basis, external_ref, published_at, collected_at, expires_at, status,"
                    " quarantine_reason, synthetic, created_by, embedding, space_id, dim, embedding_synthetic, trust)"
                    f" VALUES (:t, :n, :ti, :c, :h, {kind_vals}, :run, :sl, :pb, :er, :pub, :now, :exp, :st, :qr,"
                    " :syn, :a, CAST(:v AS vector), :sp, :dim, true, :trust) ON CONFLICT DO NOTHING RETURNING item_id"),
                    {"t": tenant, "n": str(src["node_id"]), "ti": e.title[:300], "c": e.content[:20000],
                     "h": _sha(body), "s": sid, "run": run_id, "sl": src["name"][:200], "pb": src["permission_basis"],
                     "er": (e.external_ref or None) and e.external_ref[:500], "pub": e.published_at, "now": now,
                     "exp": now + timedelta(days=int(src["retention_days"])),
                     "st": "quarantined" if quarantined else "active", "trust": src["trust"],
                     "qr": "instruction-like text" if quarantined else None, "syn": e.synthetic, "a": actor,
                     "v": vec_literal(v, len(v)), "sp": self.embedder.embedder_id, "dim": len(v)}).first()
                if r is None:
                    counts["duplicate"] += 1
                    continue
                counts["quarantined" if quarantined else "new"] += 1
                new_ids.append(str(r[0]))
                if src["collector"] in REAL_COLLECTORS and e.external_ref and not quarantined:
                    # an updated page or entry: the newer text replaces the older one in retrieval (kept, expired)
                    conn.execute(text(f"UPDATE {table} SET expires_at=:now WHERE tenant_id=:t AND source_id=:s AND"
                                      " external_ref=:er AND item_id<>:i AND (expires_at IS NULL OR expires_at > :now)"),
                                 {"now": now, "t": tenant, "s": sid, "er": e.external_ref[:500], "i": r[0]})
                info = enrichment.apply(conn, level=level, tenant=tenant, item_id=str(r[0]), node_id=nid,
                                        title=e.title[:300], content=e.content[:20000], synthetic=e.synthetic,
                                        embedder=self.embedder, index=index, now=now,
                                        dedupe=not quarantined and src["collector"] != FIXTURE)
                near += info["semantic_duplicate_of"] is not None
                if e.published_at is not None:
                    iso = format_utc(e.published_at)
                    latest = iso if latest is None or iso > latest else latest
            earlier = enrichment.enrich_missing(conn, level=level, tenant=tenant)  # items stored before enrichment
            after = {**cursor, "position": latest} if latest else cursor
            conn.execute(text("UPDATE knowledge_sources SET cursor=CAST(:c AS jsonb), last_collected_at=:n,"
                              " consecutive_failures=0, next_retry_at=NULL, last_error_code=NULL, updated_at=now()"
                              " WHERE source_id=:s"), {"c": json.dumps(after), "n": now, "s": sid})
            if document is not None:
                conn.execute(text(
                    "INSERT INTO knowledge_documents (tenant_id, level, source_id, run_id, filename, media_type,"
                    " byte_size, sha256, extractor, char_count, part_count, truncated, uploaded_by) VALUES (:t, :lv,"
                    " :s, :r, :filename, :media_type, :byte_size, :sha256, :extractor, :char_count, :part_count,"
                    " :truncated, :a)"), {**document, "t": tenant, "lv": level, "s": sid, "r": run_id, "a": actor})
            conn.execute(text(
                "UPDATE knowledge_collection_runs SET status='completed', finished_at=:fin, cursor_after=CAST(:ca AS"
                " jsonb), new_count=:nc, duplicate_count=:dc, rejected_count=:rc, quarantined_count=:qc,"
                " detail=CAST(:d AS jsonb) WHERE run_id=:r"),
                {"ca": json.dumps(after), "nc": counts["new"], "dc": counts["duplicate"], "rc": counts["rejected"],
                 "qc": counts["quarantined"], "d": json.dumps({**fetch_info, "item_ids": new_ids[:200],
                                                                  "semantic_duplicates": near,
                                                                  "enriched_earlier": earlier}),
                 "r": run_id, "fin": max(self.clock(), now)})
            audit_event(conn, self.settings, tenant=tenant, actor=actor, event_type="knowledge.collection_completed",
                        ref=run_id, detail={"run_id": run_id, "source_id": sid, **counts},
                        niche=str(src["node_id"]) if node["level"] == "niche" else None)
            return self._run_row(conn, tenant, run_id)

    # ---- Mission 43: imports, recovery, retry ------------------------------------------------------------------
    def import_document(self, p: Principal, level: str, tenant_id: str | None, source_id: str, filename: str,
                        data: bytes, idempotency_key: str | None = None) -> dict[str, Any]:
        """One authorized file into an import source. The bytes are not kept: hash, size and extractor are."""
        src = self.get_source(p, level, tenant_id, source_id)
        self._owner(p, level, tenant_id)
        if src["collector"] not in IMPORT_COLLECTORS:
            raise ClientError(422, "NOT_AN_IMPORT_SOURCE", "files go into a document, licensed, social or client "
                              "knowledge source")
        if secret_kinds(filename or ""):
            raise ClientError(422, "SECRET_REFUSED", "the file name looks like it contains a credential")
        try:
            doc = extract_document(filename, data, max_items=int(src["max_items_per_run"]))
        except CollectorError as e:
            raise ClientError(422, e.code, e.message) from None
        entries = [{"title": e.title, "content": e.content, "external_ref": e.external_ref,
                    "published_at": e.published_at} for e in doc.entries]
        return self.run(p, level, tenant_id, source_id, mode="incremental", trigger="api", entries=entries,
                        idempotency_key=idempotency_key, document={
                            "filename": re.split(r"[\\/]", filename)[-1].strip()[:200], "media_type": doc.media_type,
                            "byte_size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                            "extractor": doc.extractor, "char_count": doc.char_count, "part_count": len(entries),
                            "truncated": doc.truncated})

    def _recover(self, conn: Connection, tenant: str, sid: str | None, now: datetime) -> int:
        """Runs left ``running`` by a crashed process become ``failed`` / RUN_INTERRUPTED (their items were never
        committed: items, cursor and completion share one transaction)."""
        return conn.execute(text(
            "UPDATE knowledge_collection_runs SET status='failed', error_code='RUN_INTERRUPTED', finished_at=:n"
            " WHERE tenant_id=:t AND status='running' AND started_at < :old"
            + (" AND source_id=:s" if sid else "")), {"n": now, "t": tenant, "old": now - STALE_RUN, "s": sid}).rowcount

    def retry_run(self, p: Principal, level: str, tenant_id: str | None, source_id: str, run_id: str,
                  idempotency_key: str | None = None) -> dict[str, Any]:
        """Collect a failed run's window again. The new run names the failed one; attempts are bounded."""
        tenant = self._owner(p, level, tenant_id)
        sid, rid = uuid_or_422(source_id, "source_id"), uuid_or_422(run_id, "run_id")
        with self._scope(tenant) as conn:
            self._recover(conn, tenant, sid, self.clock())
            old = conn.execute(text(f"SELECT {RUN_COLS} FROM knowledge_collection_runs WHERE tenant_id=:t AND"
                                    " source_id=:s AND run_id=:r AND level=:lv"),
                               {"t": tenant, "s": sid, "r": rid, "lv": level}).mappings().first()
            if old is None:
                raise ClientError(404, "NOT_FOUND", "collection run not found")
            old = row(old)
            if old["status"] != "failed":
                raise ClientError(409, "INVALID_STATE", f"the run is {old['status']}")
            if old["collector"] in ENTRY_COLLECTORS:
                raise ClientError(409, "SUPPLY_AGAIN", "supply the entries or file again; they were not kept")
            if int(old["attempt"]) >= MAX_ATTEMPTS:
                raise ClientError(409, "ATTEMPTS_EXHAUSTED", f"a run is retried at most {MAX_ATTEMPTS - 1} times")
        return self.run(p, level, tenant_id, source_id, mode="incremental" if old["mode"] == "incremental" else
                        "backfill", trigger="manual", idempotency_key=idempotency_key or f"retry:{rid}", retry_of=old)

    def documents(self, p: Principal, level: str, tenant_id: str | None, source_id: str) -> dict[str, Any]:
        src = self.get_source(p, level, tenant_id, source_id)
        with self._scope(src["tenant_id"]) as conn:
            rows = [row(r) for r in conn.execute(text(
                "SELECT document_id, run_id, filename, media_type, byte_size, sha256, extractor, char_count, part_count,"
                " truncated, uploaded_by, created_at FROM knowledge_documents WHERE tenant_id=:t AND source_id=:s"
                " ORDER BY created_at DESC LIMIT 200"), {"t": src["tenant_id"], "s": source_id}).mappings()]
        return {"source_id": source_id, "documents": rows}

    def _run_row(self, conn: Connection, tenant: str, run_id: str) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {RUN_COLS} FROM knowledge_collection_runs WHERE run_id=:r AND tenant_id=:t"),
                         {"r": run_id, "t": tenant}).mappings().one()
        return {**row(r), "duplicate": False}


__all__ = ["COLLECTORS", "CollectorError", "ENTRY_COLLECTORS", "DisabledNetworkCollector", "KnowledgeAcquisition", "KnowledgeEntry",
           "REAL_COLLECTORS", "TaxonomyFixtureCollector", "UrlRefused", "check_redirect", "check_resolution",
           "check_url", "collector_for", "validate_chain"]

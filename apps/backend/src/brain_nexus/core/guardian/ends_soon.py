"""What ends soon (Mission 48, B-05; T25/T27, PROPOSED where it goes beyond RC4; sandbox, pre-T00). One list, read from the records themselves.

Every permission, right, budget, record and certificate of this installation that has an end date: what it is, when it ends, what stops then,
who renews it and on which page. The Super Admin sees the platform's own and those of every client; a client's people see their own.

* A warning comes 14, 7, 3 and 1 day before, each once, through the alerts (``alerts.raise_alert``: a new level is a new notice; ``remind``
  leaves this source out). A step that is not shorter than the whole life of the thing is left out: what was allowed for 7 days warns at 3 and 1.
* When it has ended the alert says so once and stays for ``KEEP`` days, or until somebody renewed it.
* ``told``: another check warns of this one already (renewals, links, content rules, routine operation, access keys, keys of the interface). It
  is in the list and gets no second alert. Those checks use ``step`` as well.
* **Nothing is renewed here, and nothing here refuses work.** The code that uses a thing asks for its end date at each use, so an end takes effect also when no
  check runs. ``test_m48_ends_soon.py`` proves that for every kind of this list, and that no table with an end date was forgotten.

A date is "the last day it works" (UTC). A connection whose platform does not say when it ends is listed as not known, never guessed.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.clients import claim, operator_tenant
from brain_nexus.core.guardian import alerts as AL

SOURCE = "expiry"
STEPS = (1, 3, 7, 14)
AHEAD, KEEP = 60, 30  # days the list looks ahead, and days an end stays in it
ADMIN, TEAM, SUPER, PLATFORM_TEAM = "The client's administrator", "The brand's team, with a second person", "The Super Admin", "The platform team"


@dataclass(frozen=True)
class Kind:
    label: str
    stops: str
    who: str
    page: str | None           # where a client's people renew it; None: only the platform team can
    platform_page: str


KINDS: dict[str, Kind] = {
    # ---- of the platform ----
    "real_content": Kind("Real AI content on this server", "No real text, picture, voice or film is ordered for anybody. Test pieces go on.", "The Super Admin approves again, the reviewer confirms", None, "/spending"),
    "paid_test": Kind("Permission for paid tests", "No paid test order leaves. Simulated tests go on.", "The person named in the record, with a second person", None, "/readiness"),
    "connector": Kind("Approval of an outside source", "The application fetches or sends nothing there any more.", "Two administrators of the platform", None, "/platform/guardian/providers"),
    "release_permission": Kind("Permission for releases without a question", "Every release waits for a person.", SUPER, None, "/platform/releases"),
    "release_record": Kind("Record of a release", "It takes no decision and starts nothing any more.", "The person who prepared the release", None, "/platform/release"),
    "media_store": Kind("Permission for the media storage", "Finished pieces stay on the server and are not copied there.", SUPER, None, "/platform/media-store"),
    "spending_limit": Kind("Spending limit of the platform", "Orders under this limit are refused until a new one is set.", SUPER, None, "/platform/budgets"),
    "content_rules": Kind("Content rules", "Every piece they are for waits for a person.", "A named qualified person approves a new version", None, "/policy"),
    "notice": Kind("Notice under a piece", "Pieces that need this notice are not made or published for real.", "A named reviewer approves the wording again", None, "/platform/notices"),
    "finance_record": Kind("Decision about financial content", "Financial pieces that rest on it wait.", "The person named in the record", "/platform/finance", "/platform/finance"),
    "reseller": Kind("Client of a reseller", "New work of this client counts for no reseller.", SUPER, None, "/platform/clients"),
    "internal_certificate": Kind("Certificate between the programs of the server", "The programs no longer accept each other: automation stands still.", "The person who runs the server (handover, section 10)", None, "/platform/guardian/renewals"),
    "model": Kind("Model of a provider", "Orders that need this model are refused.", "The person who keeps the provider configuration", None, "/platform/provider-selection"),
    "voice_group": Kind("Voices of a provider", "Pieces with one of these voices are refused.", "Choose other voices for the brands that use them", None, "/avatar-studio/voices"),
    # ---- of a client ----
    "asset": Kind("Entry of the renewals", "What its entry says it blocks.", "The person named in the entry", "/workspace/watch/renewals", "/platform/guardian/renewals"),
    "work_exception": Kind("Work without a subscription", "No new paid work starts. Everything that exists stays.", PLATFORM_TEAM, None, "/platform/commercial/clients/{tenant}"),
    "subscription": Kind("Subscription", "No new paid work starts. Everything that exists stays.", PLATFORM_TEAM, None, "/platform/commercial/clients/{tenant}"),
    "credits": Kind("Credits", "What is left of these credits is lost.", "Nobody: use them before", "/plan", "/platform/commercial/clients/{tenant}"),
    "budget": Kind("Budget for real AI content", "No real piece is ordered for this client. Simulated pieces go on.", "The billing approver", "/spending", "/spending"),
    "standing_budget": Kind("Standing approval of an automation", "Its scheduled pieces are not made for real any more.", "The billing approver", "/spending", "/spending"),
    "presenter": Kind("Right to a presenter", "No new piece shows this presenter.", TEAM, "/avatar-studio/rights", "/avatar-studio/rights"),
    "voice_right": Kind("Right to a voice", "No new piece speaks with this voice.", TEAM, "/avatar-studio/rights", "/avatar-studio/rights"),
    "voice": Kind("Voice", "No new piece speaks with this voice.", "The brand's team chooses another voice", "/avatar-studio/voices", "/avatar-studio/voices"),
    "media_right": Kind("Right to a file", "Posts with this file wait.", TEAM, "/media/library", "/media/library"),
    "reference": Kind("Right to a reference", "It is not used for new pieces.", TEAM, "/creative/references", "/creative/references"),
    "approval": Kind("Approval of a piece that still waits to go out", "The piece is not published.", "The approver looks at it again", "/approvals", "/approvals"),
    "publishing_permission": Kind("Standing permission to publish", "Every post of this channel needs its own release by a person.", "A person who may publish for the brand", "/platforms", "/platforms"),
    "routine": Kind("Routine operation", "A person decides about every piece.", "The person who switched it on", None, "/platform/ai-governance"),
    "search_right": Kind("Right to search figures", "No new figures come in.", TEAM, "/search-figures", "/search-figures"),
    "strategy": Kind("Content strategy", "It is no longer followed when topics are chosen.", TEAM, "/workspace/strategy", "/platform/strategies"),
    "claim": Kind("Checked statement", "It is not used in new pieces.", TEAM, "/intelligence/claims", "/intelligence/claims"),
    "knowledge": Kind("Entry of the library", "The agents do not read it any more.", "The person who keeps the library", "/intelligence/library", "/platform/library"),
    "interface_key": Kind("Key of the client's own system", "That system gets no answer any more.", ADMIN, "/my-data", "/platform/commercial/data"),
    "access": Kind("Access of a person", "This person can no longer open it.", ADMIN, "/admin", "/admin"),
    "access_key": Kind("Access key", "The connection that uses it stops.", "The person who keeps the connection", "/security", "/security"),
    "website_certificate": Kind("Certificate of a website", "Posts with a link to it wait.", "Who runs that website", "/workspace/watch/links", "/platform/guardian/links"),
    "connection": Kind("Connection of a channel", "Its posts wait until a person connects it again.", ADMIN, "/workspace/watch/connections", "/platform/guardian/connections"),
}
PRIVATE = frozenset({"access", "interface_key", "access_key"})  # only an administrator reads whose access or which key it is; an alert names neither
# Every table with a column that sounds like an end is read below or named here with the reason (a test compares this with the database).
NOT_LISTED = {
    "ai_release_reviews": "an answer of an agent, asked again by itself", "ai_routine_releases": "one decision about one piece",
    "ai_verdicts": "an answer of an agent, asked again by itself", "auth_sessions": "a sign-in", "client_intelligence_items": "one section of an entry of the library",
    "shared_knowledge_items": "one section of an entry of the library", "client_invitations": "an open question of a few days", "client_invoices": "a period in the books",
    "approval_signoffs": "part of an approval, which is listed", "knowledge_feed_jobs": "a lease of a worker", "manual_releases": "one post of one day",
    "media_assets": "how long a file is kept; the library shows it", "memory_chunks": "memory of the brand: old entries leave by themselves",
    "memory_items": "memory of the brand: old entries leave by themselves", "paid_start_codes": "a code of a few minutes", "plan_step_events": "a due day of a plan, not an end",
    "platform_admin_requests": "an open question of a few days", "platform_oauth_states": "minutes of a sign-in", "platform_token_vault": "renewed by itself; a lost one is a connection",
    "privacy_requests": "the end of a duty to keep, decided on its own page", "release_candidates": "one offered release, checked again by itself", "research_items": "findings leave by themselves",
    "research_raw_evidence": "findings leave by themselves", "taxonomy_nodes": "taken out of use by a person", "trading_signal_events": "part of a signal of hours",
    "trading_signals": "a signal of hours", "trend_signals": "a signal of days", "video_jobs": "a copy of the right, which is listed", "voice_pronunciations": "taken out of use by a person",
    "whatsapp_engine_leases": "a lease of a worker", "whatsapp_gateway_accounts": "a limit of the platform that ends by itself", "work_assignments": "a task of a person",
    "channel_oauth_sessions": "minutes of a sign-in", "ci_batches": "a lease of a worker", "ci_model_orders": "a lease of a worker",
    "ci_facts": "one statement of the company research; it leaves use by itself and says so on its page",
    "youtube_oauth_sessions": "minutes of a sign-in", "guardian_asset_blocks": "a copy of the entry, which is listed", "search_runs": "a period of figures",
}


@dataclass(frozen=True)
class End:
    """``at``: the first moment it does not work any more. ``since``: when this permission began, if known."""
    kind: str
    key: str
    name: str
    at: datetime
    since: datetime | None = None
    brand_id: str | None = None
    told: bool = False
    note: str = ""


def _utc(v: datetime | date | None) -> datetime | None:
    """A day counts until it is over."""
    if v is None or isinstance(v, datetime):
        return v
    return datetime.combine(v + timedelta(days=1), time(), timezone.utc)


def days_left(at: datetime, now: datetime) -> int:
    """Whole days until the last day it works. -1 or less: it has ended."""
    if at <= now:
        return min(-1, (at.date() - now.date()).days)
    return ((at - timedelta(microseconds=1)).astimezone(timezone.utc).date() - now.astimezone(timezone.utc).date()).days


def step(at: datetime, now: datetime, since: datetime | None = None) -> str | None:
    """``14d`` | ``7d`` | ``3d`` | ``1d`` | ``ended``, or nothing to say yet."""
    if at <= now:
        return "ended"
    left = days_left(at, now)
    n = next((s for s in STEPS if left <= s), None)
    return None if n is None or (since is not None and at - since <= timedelta(days=n)) else f"{n}d"


def in_words(at: datetime, now: datetime) -> str:
    left = days_left(at, now)
    return "has ended" if at <= now else "ends today" if left == 0 else "ends tomorrow" if left == 1 else f"ends in {left} days"


# ---- reading ---------------------------------------------------------------------------------------------------------------------------
def _q(conn: Connection, sql: str, **a: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(sql), a).mappings()]


def _simple(conn: Connection, kind: str, sql: str, **a: Any) -> Iterator[End]:
    """``sql`` gives k, n, e and, if it has them, s (since), b (brand) and x (a note)."""
    for r in _q(conn, sql, **a):
        if (at := _utc(r["e"])) is not None:
            yield End(kind, f"{kind}:{r['k']}", r["n"], at, _utc_start(r.get("s")), r.get("b"), note=r.get("x") or "")


def _utc_start(v: datetime | date | None) -> datetime | None:
    return v if v is None or isinstance(v, datetime) else datetime.combine(v, time(), timezone.utc)


def _money_names(p: str | None) -> str:
    from brain_nexus.connectors.client_spend import NAMES

    return NAMES.get(p or "", p or "all providers")


def _internal_certificates() -> Iterator[End]:
    """The certificate this program shows to Temporal; those of the other programs were made on the same day by the same script."""
    path = (os.environ.get("BN_TEMPORAL_TLS_CERT_FILE") or "").strip()
    if not path:
        return
    from cryptography import x509

    with open(path, "rb") as f:
        c = x509.load_pem_x509_certificate(f.read())
    yield End("internal_certificate", "internal_certificate:temporal", "Certificates between the programs", c.not_valid_after_utc, c.not_valid_before_utc)


def _models(environ: Any = None) -> Iterator[End]:
    """Models that an order would use and whose provider has announced their end."""
    from brain_nexus.connectors import model_routing as mr
    from brain_nexus.connectors.provider_setup import provider_config_path

    path = provider_config_path(environ)
    if not path.is_file():
        return
    for (provider, model), day in mr.model_ends(mr.load_config(path), routed=True).items():
        yield End("model", f"model:{provider}:{model}", f"{model} of {_money_names(provider)}", datetime.combine(day, time(), timezone.utc))


def platform(conn: Connection, now: datetime) -> list[End]:
    """What the platform itself holds. ``conn`` carries the claim of the operator."""
    from brain_nexus.core.connector_records import CONNECTORS, _counts, _rows
    from brain_nexus.core.finance_records import _ROWS
    from brain_nexus.media import voice_ends as ve

    op, out = operator_tenant(), []
    out += _simple(conn, "real_content", "SELECT a.seq AS k, 'Real AI content on this server' AS n, a.expires_at AS e, a.created_at AS s FROM generation_activations a WHERE a.tenant_id=:t"
                   " AND a.kind='OWNER_APPROVE' AND NOT EXISTS (SELECT 1 FROM generation_activations x WHERE x.tenant_id=:t AND x.seq > a.seq AND x.environment IS NOT DISTINCT FROM"
                   " a.environment AND x.kind IN ('OWNER_APPROVE', 'END')) AND NOT EXISTS (SELECT 1 FROM generation_activations x WHERE x.tenant_id=:t AND x.kind='END' AND x.seq > a.seq)", t=op)
    records: dict[str, list[dict[str, Any]]] = {}
    for r in _rows(conn):
        records.setdefault(r["connector_id"], []).append(r)
    for key, rows in records.items():
        if (r := _counts(rows)) is not None:
            out.append(End("connector", f"connector:{key}", CONNECTORS[key].label if key in CONNECTORS else key, _utc(r["until"]), r["decided_at"]))  # type: ignore[arg-type]
    out += _simple(conn, "release_permission", "SELECT environment AS k, 'Permission for releases without a question' AS n, expires_at AS e, at AS s FROM (SELECT DISTINCT ON (environment) *"
                   " FROM release_policies WHERE tenant_id=:t AND kind IN ('GRANT', 'END') ORDER BY environment, seq DESC) q WHERE kind='GRANT'", t=op)
    out += _simple(conn, "release_record", "SELECT release_id AS k, name AS n, expires_at AS e, created_at AS s FROM release_records WHERE tenant_id=:t AND state IN ('open', 'canary')", t=op)
    out += _simple(conn, "media_store", "SELECT seq AS k, 'Permission for the media storage' AS n, expires_at AS e, created_at AS s FROM (SELECT * FROM media_store_activations WHERE tenant_id=:t"
                   " ORDER BY seq DESC LIMIT 1) q WHERE kind='ACTIVATE'", t=op)
    out += [e for e in _rules(conn, op) if e.at is not None]
    for kind in ("jurisdiction", "market_data", "asset_class"):
        out += _finance(conn, _ROWS, op, kind)
    out += _simple(conn, "reseller", "SELECT assignment_id AS k, client_tenant_id AS n, ends_on AS e, starts_on AS s FROM reseller_clients WHERE tenant_id=:t AND ended_at IS NULL", t=op)
    out += _internal_certificates()
    out += _models()
    for provider, rows in ve.announced().items():
        for category, day in rows.items():
            n = conn.execute(text("SELECT count(*) FROM provider_people WHERE provider_id=:p AND kind='voice' AND person_type=:c AND available"), {"p": provider, "c": category}).scalar() or 0
            out.append(End("voice_group", f"voice_group:{provider}:{category}", f"Ready-made voices of {_money_names(provider)} ({category})", _utc(day),  # type: ignore[arg-type]
                           note=f"{n} of these voices are in the library." if n else ""))
    return out


def _budgets(conn: Connection) -> list[End]:
    """``conn`` carries the claim of a platform administrator: nobody else reads these rows."""
    out = []
    for b in _q(conn, "SELECT * FROM (SELECT DISTINCT ON (scope_key, period) * FROM spending_budgets WHERE tenant_id=:t ORDER BY scope_key, period, seq DESC) q WHERE kind <> 'END' AND ends_at IS NOT NULL", t=operator_tenant()):
        what = " · ".join(x for x in (b["client_id"], b["client_brand_id"], b["provider_id"] and _money_names(b["provider_id"]), b["workflow_kind"]) if x) or "everything together"
        out.append(End("spending_limit", f"spending_limit:{b['scope_key']}:{b['period']}", f"Spending limit for {what}", b["ends_at"], b["created_at"]))
    return out


def _rules(conn: Connection, op: str) -> list[End]:
    """Content rules and notices: the newest decided version of each place counts."""
    out = list(_simple(conn, "content_rules", "SELECT policy_id AS k, title || ' (version ' || version || ')' AS n, valid_until AS e, created_at AS s FROM (SELECT DISTINCT ON (p.for_tenant, p.for_brand,"
                       " p.category, p.language) p.policy_id, p.title, p.version, e.event, e.valid_until, e.created_at FROM compliance_policies p JOIN LATERAL (SELECT * FROM compliance_policy_events x"
                       " WHERE x.policy_id = p.policy_id ORDER BY x.seq DESC LIMIT 1) e ON true WHERE p.tenant_id=:t AND e.event IN ('approved', 'ended') ORDER BY p.for_tenant, p.for_brand, p.category,"
                       " p.language, p.version DESC) q WHERE event='approved'", t=op))
    out = [End(e.kind, e.key, e.name, e.at, e.since, None, True) for e in out]
    out += _simple(conn, "notice", "SELECT coalesce(for_tenant, '*') || ':' || coalesce(for_brand, '*') || ':' || category || ':' || language AS k, 'Notice: ' || category || ' (' || language || ')' AS n,"
                   " valid_until AS e, at AS s FROM (SELECT DISTINCT ON (for_tenant, for_brand, category, language) * FROM compliance_notices WHERE tenant_id=:t AND event <> 'written' ORDER BY for_tenant,"
                   " for_brand, category, language, seq DESC) q WHERE event='approved'", t=op)
    return out


def _finance(conn: Connection, sql: str, tenant: str, kind: str) -> list[End]:
    """Per subject the newest decided version counts, as in ``finance_records``."""
    out, done = [], set()
    for r in _q(conn, sql, t=tenant, k=kind):
        if r["subject_key"] in done or r["event"] is None:
            continue
        done.add(r["subject_key"])
        if r["event"] == "authorized" and r["valid_until"] is not None:
            out.append(End("finance_record", f"finance_record:{kind}:{r['subject_key']}"[:200], f"{ {'jurisdiction': 'Country', 'market_data': 'Market data', 'asset_class': 'Kind of investment', 'licence': 'Licence'}[kind]}: {r['subject_key']}",
                           r["valid_until"], r["decided_at"]))
    return out


def client(conn: Connection, tenant: str, now: datetime) -> list[End]:
    """What one client holds, under its own claim (the operator has access of people, tests and library entries too)."""
    from brain_nexus.core.commercial import subscriptions, wallet, work_exceptions
    from brain_nexus.core.finance_records import _ROWS

    out: list[End] = []
    out += [End("asset", f"asset:{r['asset_id']}", r["name"], _utc(r["ends_on"]), None, r["brand_id"], True) for r in _q(  # type: ignore[arg-type]
        conn, "SELECT * FROM guardian_assets WHERE tenant_id=:t AND retired_at IS NULL AND end_known='date'", t=tenant)]
    sub = subscriptions._latest(conn, tenant)
    exc = work_exceptions.newest(conn, tenant)
    if tenant != operator_tenant() and work_exceptions.state(exc, sub, now) in ("in_force", "over") and exc["valid_until"] is not None:  # type: ignore[index]
        out.append(End("work_exception", f"work_exception:{exc['seq']}", "Work without a subscription", exc["valid_until"], exc["recorded_at"]))  # type: ignore[index]
    if sub is not None and sub["after_end"] == "STOP" and (at := sub["grace_until"] if sub["state"] == "grace" else sub["period_end"] if sub["state"] == "expired" or (
            sub["state"] in subscriptions.WORKS and sub["ends_at_period_end"]) else None) is not None:
        out.append(End("subscription", f"subscription:{sub['subscription_id']}:{sub['period_no']}", "Subscription" if sub["state"] != "trial" else "Trial", at, sub["period_start"],
                       note="The payment is late." if sub["state"] == "grace" else ""))
    lots: dict[datetime, int] = {}
    for x in wallet.lots(wallet._entries(conn, tenant)):
        if x.ends is not None and x.left > 0:
            lots[x.ends] = lots.get(x.ends, 0) + x.left
    out += [End("credits", f"credits:{at:%Y%m%dT%H%M}", f"{left / 1_000_000:,.2f} credits", at) for at, left in lots.items()]
    for r in _q(conn, "SELECT q.*, a.name AS automation FROM (SELECT DISTINCT ON (coalesce(brand_id, ''), coalesce(provider_id, ''), coalesce(automation_id, '')) * FROM client_spend_approvals WHERE"
                " tenant_id=:t ORDER BY coalesce(brand_id, ''), coalesce(provider_id, ''), coalesce(automation_id, ''), seq DESC) q LEFT JOIN automations a ON CAST(a.automation_id AS text) ="
                " q.automation_id AND a.tenant_id = q.tenant_id WHERE q.kind='APPROVE' AND q.expires_at IS NOT NULL", t=tenant):
        standing = r["automation_id"] is not None
        out.append(End("standing_budget" if standing else "budget", f"budget:{r['brand_id'] or '*'}:{r['provider_id'] or '*'}:{r['automation_id'] or '*'}",
                       f"Standing approval of \"{r['automation'] or 'an automation'}\"" if standing else f"Budget at {_money_names(r['provider_id'])}", r["expires_at"], r["created_at"], r["brand_id"]))
    out += _tests(conn, tenant)
    out += _people(conn, tenant, now)
    # An approval matters while something approved still waits to go out. Its end is told by ``endings`` as well, which holds the post.
    out += _simple(conn, "approval", "SELECT a.approval_id AS k, 'Approval of a post for ' || initcap(min(j.platform)) || coalesce(' planned for ' || to_char(min(j.not_before) AT TIME ZONE 'UTC',"
                   " 'YYYY-MM-DD'), '') AS n, a.expires_at AS e, a.created_at AS s, a.brand_id AS b FROM approvals a JOIN publication_jobs j ON j.approval_id = a.approval_id AND j.tenant_id = a.tenant_id"
                   " AND j.state IN ('PENDING', 'HELD', 'FAILED_RETRYABLE') WHERE a.tenant_id=:t AND a.decision='GO' AND a.expires_at IS NOT NULL GROUP BY a.approval_id, a.expires_at, a.created_at,"
                   " a.brand_id", t=tenant)
    out += _simple(conn, "publishing_permission", "SELECT g.authorization_id AS k, 'Publishing to ' || initcap(g.platform) || ' (' || g.visibility || ')' || coalesce(', ' || s.display_name, '') AS n,"
                   " g.expires_at AS e, g.created_at AS s, g.brand_id AS b FROM upload_authorizations g LEFT JOIN social_accounts s ON s.account_id = g.account_id AND s.tenant_id = g.tenant_id WHERE"
                   " g.tenant_id=:t AND NOT EXISTS (SELECT 1 FROM upload_authorization_ends x WHERE x.authorization_id = g.authorization_id) AND NOT EXISTS (SELECT 1 FROM upload_authorizations n WHERE"
                   " n.tenant_id = g.tenant_id AND n.account_id = g.account_id AND n.format = g.format AND n.visibility = g.visibility AND n.category_id = g.category_id AND n.automation_id IS NOT"
                   " DISTINCT FROM g.automation_id AND n.created_at > g.created_at)", t=tenant)
    # Facebook says until when the access of the person who connected the Page counts; Telegram and Google name no end (``unknown``)
    out += _simple(conn, "connection", "SELECT c.connection_id AS k, coalesce(s.display_name, c.title, c.external_id) || ' on ' || initcap(c.platform) AS n, LEAST(c.token_expires_at,"
                   " c.data_access_expires_at) AS e, c.connected_at AS s, c.brand_id AS b FROM channel_connections c LEFT JOIN social_accounts s ON s.account_id = c.account_id AND s.tenant_id ="
                   " c.tenant_id WHERE c.tenant_id=:t AND c.status = 'connected' AND NOT c.synthetic", t=tenant)
    out += [End(e.kind, e.key, e.name, e.at, e.since, e.brand_id, True) for e in _simple(
        conn, "routine", "SELECT brand_id AS k, 'Routine operation' AS n, valid_until AS e, created_at AS s, brand_id AS b FROM (SELECT DISTINCT ON (brand_id) * FROM ai_review_settings WHERE"
        " tenant_id=:t ORDER BY brand_id, seq DESC) q WHERE mode='ROUTINE'", t=tenant)]
    out += _simple(conn, "strategy", "SELECT DISTINCT ON (brand_id) strategy_id AS k, 'Content strategy, version ' || version AS n, valid_to AS e, valid_from AS s, brand_id AS b FROM content_strategies"
                   " WHERE tenant_id=:t AND status='APPROVED' ORDER BY brand_id, version DESC", t=tenant)
    out += _simple(conn, "knowledge", "SELECT entry_id AS k, title AS n, valid_until AS e, coalesce(valid_from, created_at) AS s, brand_id AS b FROM knowledge_entries WHERE tenant_id=:t AND"
                   " status='active' AND valid_until IS NOT NULL", t=tenant)
    out += [End(e.kind, e.key, e.name, e.at, e.since, e.brand_id, True) for e in _simple(
        conn, "interface_key", "SELECT key_id AS k, name AS n, expires_at AS e, created_at AS s, brand_id AS b FROM interface_keys WHERE tenant_id=:t AND revoked_at IS NULL", t=tenant)]
    out += _simple(conn, "access", "SELECT actor_id AS k, 'Access of ' || display_name AS n, access_expires_at AS e, brand_id AS b FROM client_team_members WHERE tenant_id=:t AND status='active'", t=tenant)
    out += _simple(conn, "access", "SELECT g.grant_id AS k, 'Access of ' || coalesce(m.display_name, g.actor_id) || ' as ' || g.role AS n, g.expires_at AS e, g.created_at AS s, g.brand_id AS b FROM"
                   " member_access_grants g JOIN client_team_members m ON m.actor_id = g.actor_id AND m.tenant_id = g.tenant_id AND m.status='active' WHERE g.tenant_id=:t AND g.revoked_at IS NULL", t=tenant)
    for r in _q(conn, "SELECT * FROM (SELECT DISTINCT ON (brand_id, final_host) * FROM guardian_destination_checks WHERE tenant_id=:t AND NOT stand_in AND final_host IS NOT NULL ORDER BY brand_id,"
                " final_host, seq DESC) q WHERE certificate_ends_at IS NOT NULL", t=tenant):
        out.append(End("website_certificate", f"website_certificate:{r['brand_id']}:{r['final_host']}"[:250], f"Certificate of {r['final_host']}", r["certificate_ends_at"], None, r["brand_id"], True))
    if tenant != operator_tenant():
        out += _finance(conn, _ROWS, tenant, "licence")
        out += _access_keys(conn, tenant)
    return out


def _tests(conn: Connection, tenant: str) -> list[End]:
    """Permissions for paid tests: the newest line of each decides."""
    out: list[End] = []
    for r in _q(conn, "SELECT DISTINCT ON (provider_id, kind) provider_id, kind, expires_at AS e, created_at AS s FROM provider_activation_records a WHERE tenant_id=:t AND kind <> 'REVOKE' AND NOT EXISTS"
                " (SELECT 1 FROM provider_activation_records x WHERE x.tenant_id = a.tenant_id AND x.provider_id = a.provider_id AND x.kind='REVOKE' AND x.revokes IN (a.kind, 'ALL') AND x.seq > a.seq)"
                " ORDER BY provider_id, kind, seq DESC", t=tenant):
        what = {"OWNER_VERIFY": "confirmed prices", "PROVIDER_APPROVE": "permission", "BILLING_APPROVE": "budget", "GO": "start"}[r["kind"]]
        out.append(End("paid_test", f"paid_test:{r['provider_id']}:{r['kind']}", f"Paid tests with {_money_names(r['provider_id'])}: {what}", r["e"], r["s"]))
    for table, col in (("staging_eval_authorizations", "action"), ("development_authorizations", "kind")):
        for r in _q(conn, f"SELECT * FROM (SELECT DISTINCT ON (provider_id) provider_id, {col} AS act, expires_at AS e, created_at AS s FROM {table} WHERE tenant_id=:t ORDER BY provider_id, seq DESC) q"
                    " WHERE act='AUTHORIZE' AND e IS NOT NULL", t=tenant):
            out.append(End("paid_test", f"paid_test:{table}:{r['provider_id']}", f"Paid tests with {_money_names(r['provider_id'])}", r["e"], r["s"]))
    out += _simple(conn, "paid_test", "SELECT DISTINCT ON (provider_id) 'limit:' || provider_id AS k, 'Spending limit for tests with ' || provider_id AS n, expires_at AS e FROM spend_limits WHERE tenant_id=:t"
                   " AND decision='APPROVED' AND NOT synthetic AND max_microcredits > 0 ORDER BY provider_id, expires_at DESC", t=tenant)
    return out


def _people(conn: Connection, tenant: str, now: datetime) -> list[End]:
    """Presenters and voices a second person approved, and the voices themselves when their provider ends them."""
    from brain_nexus.media import studio_library as sl

    out, voices = [], {}
    newest: dict[tuple[str, str], dict[str, Any]] = {}
    for r in sl._rights(conn, tenant):  # newest first
        if r["status"] == "APPROVED":
            k = (r["kind"], r["person_id"])
            newest[k] = max(newest.get(k, r), r, key=lambda x: x["expires_on"])
    for (kind, person), r in newest.items():
        out.append(End("presenter" if kind == "avatar" else "voice_right", f"{kind}_right:{person}", f"{r['display_name']}", _utc(r["expires_on"]),  # type: ignore[arg-type]
                       r["decided_at"], r["brands"][0] if len(r["brands"]) == 1 else None))
        if r["expires_on"] >= now.date():
            for v in ([person] if kind == "voice" else r["voice_ids"]):
                voices[v] = r["brands"][0] if len(r["brands"]) == 1 else None
    for v in _q(conn, "SELECT DISTINCT ON (voice_id) voice_id, brand_id FROM video_jobs WHERE tenant_id=:t AND NOT synthetic AND created_at > :s ORDER BY voice_id, created_at DESC",
                t=tenant, s=now - timedelta(days=60)):
        voices.setdefault(v["voice_id"], v["brand_id"])
    for x in _q(conn, "SELECT * FROM provider_people WHERE kind='voice' AND person_id = ANY(:v)", v=list(voices)):
        if (end := sl.voice_end(x)) is not None:
            at = datetime.fromtimestamp(x["facts"]["ends_at_unix"], timezone.utc) if not end.announced else _utc(end.on)
            out.append(End("voice", f"voice:{x['provider_id']}:{x['person_id']}", f"Voice {x['name']} of {_money_names(x['provider_id'])}", at, None, voices[x["person_id"]], note=end.note))  # type: ignore[arg-type]
    return out


def _access_keys(conn: Connection, tenant: str) -> list[End]:
    from brain_nexus.agents.central_brain.skills_security import credential_state
    from brain_nexus.core.guardian.access_records import _date, _records

    out = []
    for (brand, name), h in _records(conn, tenant).items():
        cur = credential_state(h)["current"]
        if cur is not None and (at := _date(cur.get("expires_at"))) is not None:
            out.append(End("access_key", f"access_key:{brand}:{name}", name, at, _date(cur.get("issued_at")), brand, True))
    return out


def of_brand(conn: Connection, tenant: str, brand: str) -> list[End]:
    """Tables that are read for one brand at a time."""
    a = {"t": tenant, "b": brand}
    out = list(_simple(conn, "reference", "SELECT reference_id AS k, title AS n, expires_on AS e, created_at AS s, brand_id AS b FROM creative_references WHERE tenant_id=:t AND brand_id=:b AND"
                       " archived_at IS NULL AND verdict='approved'", **a))
    out += _simple(conn, "search_right", "SELECT connection_id AS k, 'Search figures of ' || site AS n, expires_on AS e, coalesce(decided_at, created_at) AS s, brand_id AS b FROM search_connectors WHERE"
                   " tenant_id=:t AND brand_id=:b AND state='confirmed'", **a)
    out += _simple(conn, "claim", "SELECT c.claim_id AS k, left(c.statement, 120) AS n, c.expires_at AS e, c.submitted_at AS s, c.brand_id AS b FROM brand_claims c WHERE c.tenant_id=:t AND c.brand_id=:b"
                   " AND EXISTS (SELECT 1 FROM brand_claim_decisions d WHERE d.claim_id = c.claim_id AND d.decision='supported') AND NOT EXISTS (SELECT 1 FROM brand_claim_decisions d WHERE d.claim_id ="
                   " c.claim_id AND d.decision IN ('withdrawn', 'rejected'))", **a)
    out += _simple(conn, "media_right", "SELECT decision_id AS k, 'Right to ' || label AS n, expires_at AS e, created_at AS s, brand_id AS b FROM (SELECT DISTINCT ON (d.sha256) d.*,"
                   " coalesce(nullif(m.label, ''), 'a file') AS label FROM media_rights_decisions d LEFT JOIN media_assets m ON m.asset_id = d.asset_id AND m.tenant_id = d.tenant_id"
                   " WHERE d.tenant_id=:t AND d.brand_id=:b ORDER BY d.sha256, d.seq DESC) q WHERE decision='CLEARED'", **a)
    return out


def no_end_known(conn: Connection, tenant: str) -> list[dict[str, Any]]:
    """Connected channels and entries whose end nobody knows. A guess would be worse than saying so."""
    from brain_nexus.core.guardian import connections

    out = [{"kind": "connection", "name": f"{x['name']} on {x['platform'].capitalize()}", "brand_id": x["brand_id"], "why": "The platform does not say when this permission ends. "
            + ("It has ended: a person connects the channel again." if x["state"] == "critical" else "A lost connection is reported at once.")}
           for x in connections.read(conn, tenant) if x["ends_at"] is None]
    return out + [{"kind": "asset", "name": r["name"], "brand_id": r["brand_id"], "why": "Nobody has entered the end date."} for r in _q(
        conn, "SELECT name, brand_id FROM guardian_assets WHERE tenant_id=:t AND retired_at IS NULL AND end_known='unknown' ORDER BY name", t=tenant)]


# ---- the list and the warnings ---------------------------------------------------------------------------------------------------------
def collect(db: Any, settings: Any, tenant: str, now: datetime) -> list[End]:
    """Everything of one client, or of the platform when ``tenant`` is the operator."""
    op = tenant == operator_tenant()
    with db.scoped(tenant) as conn:
        out = client(conn, tenant, now) + (platform(conn, now) if op else [])
        brands = [r[0] for r in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t AND status <> 'archived' ORDER BY brand_id"), {"t": tenant})]
    for b in brands:
        with db.scoped(tenant, b) as conn:
            out += of_brand(conn, tenant, b)
    if op:
        with db.scoped(tenant) as conn:
            claim(conn, tenant, platform=True)
            out += _budgets(conn)
    return out


def finding(e: End, tenant: str, now: datetime) -> AL.Finding | None:
    level = step(e.at, now, e.since)
    if level is None or e.told or (level == "ended" and now - e.at > timedelta(days=KEEP)):
        return None
    k = KINDS[e.kind]
    name = k.label if e.kind in PRIVATE else e.name[:140]
    last = (e.at - timedelta(microseconds=1)).astimezone(timezone.utc)
    return AL.Finding(SOURCE, f"expiry.{e.kind}", f"expiry:{e.key}"[:290], "warning" if level in ("14d", "7d") else "critical", f"{name} {in_words(e.at, now)}",
                      f"{k.label}. {'Its last day was' if level == 'ended' else 'Its last day is'} {last:%Y-%m-%d} (UTC). {'This has stopped: ' if level == 'ended' else 'After that: '}{k.stops}"
                      + (f" {e.note}" if e.note else ""), f"{k.who}. Nothing is renewed by itself.", (k.platform_page if tenant == operator_tenant() or k.page is None else k.page).replace("{tenant}", tenant),
                      "ends", e.key[:200], e.brand_id, level)


def check(db: Any, settings: Any, tenant: str, now: datetime | None = None) -> int:
    at = now or datetime.now(timezone.utc)
    found = [f for e in collect(db, settings, tenant, at) if (f := finding(e, tenant, at)) is not None]
    with db.scoped(tenant) as conn:
        AL.settle(conn, tenant, SOURCE, found, how="it was renewed, or it is no longer used")
    return len(found)


def view(e: End, tenant: str, now: datetime, *, platform_view: bool) -> dict[str, Any]:
    k = KINDS[e.kind]
    page = k.platform_page if platform_view else k.page
    return {"kind": e.kind, "kind_label": k.label, "key": e.key, "name": e.name, "tenant_id": tenant, "brand_id": e.brand_id, "last_day": (e.at - timedelta(microseconds=1)).astimezone(timezone.utc).date().isoformat(),
            "ends_at": e.at, "days_left": days_left(e.at, now), "state": "ended" if e.at <= now else "critical" if days_left(e.at, now) <= 3 else "warning" if days_left(e.at, now) <= STEPS[-1] else "ok",
            "words": in_words(e.at, now), "stops": k.stops, "who": k.who, "page": page.replace("{tenant}", tenant) if page else None, "note": e.note or None}


def listing(db: Any, settings: Any, tenants: list[str], now: datetime, *, platform_view: bool, brand: str | None = None, admin: bool = True, days: int = AHEAD) -> dict[str, Any]:
    """The newest state of the records themselves: nothing here waits for a check to run. ``brand``: this person belongs to one brand."""
    items, unknown = [], []
    for t in tenants:
        for e in collect(db, settings, t, now):
            if (brand is None or e.brand_id in (None, brand)) and (admin or e.kind not in PRIVATE) and now - timedelta(days=KEEP) <= e.at <= now + timedelta(days=days):
                items.append(view(e, t, now, platform_view=platform_view))
        with db.scoped(t) as conn:
            for u in no_end_known(conn, t):
                if brand is None or u["brand_id"] in (None, brand):
                    k = KINDS[u["kind"]]
                    unknown.append({**u, "tenant_id": t, "kind_label": k.label, "page": k.platform_page if platform_view else k.page})
    items.sort(key=lambda x: (x["ends_at"], x["name"]))
    return {"items": items, "no_end_known": unknown, "steps": sorted(STEPS, reverse=True), "days": days, "at": now}


__all__ = ["End", "KINDS", "NOT_LISTED", "SOURCE", "STEPS", "check", "collect", "days_left", "finding", "in_words", "listing", "step"]

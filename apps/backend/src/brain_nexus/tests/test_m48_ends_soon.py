"""Mission 48 (B-05): what ends soon. One list for the Super Admin and one per client, warnings 14, 7, 3 and 1 day before, and for every kind of
thing with an end the proof that its end refuses work. Everything is invented; no provider, no outside address, no spend."""

from __future__ import annotations

import ast
import hashlib
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import destinations as DE
from brain_nexus.core.guardian import ends_soon as ES
from brain_nexus.tests.test_gateway_db import P, clean_limits, insert_limit, oreq, real_gw  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_guardian_db import G, H, OP, _token, c, no, ok, open_alerts, people, two_clients  # noqa: F401 - fixture
from brain_nexus.tests.test_staging_usage_db import staging_auth  # noqa: F401 - fixture

A, B = "m48ea", "m48eb"
people(A, B)
_token(f"{A}:two", actor_id=f"{A}-two", roles=["tenant_admin"], tenant_id=A, brand_id=f"{A}-two", human=True)  # an administrator of one brand
DAY = timedelta(days=1)
SHA = "a" * 64
TAG = uuid.uuid4().hex[:8]


def now_() -> datetime:
    return datetime.now(timezone.utc)


def test_the_steps_are_said_in_plain_words_and_one_that_is_no_warning_is_left_out():
    now = datetime(2027, 1, 1, 9, tzinfo=timezone.utc)
    midnight = lambda n: datetime(2027, 1, 1, tzinfo=timezone.utc) + timedelta(days=n + 1)  # noqa: E731 - the end of the day in n days
    assert [ES.step(midnight(n), now) for n in (15, 14, 8, 7, 4, 3, 2, 1, 0, -1)] == [None, "14d", "14d", "7d", "7d", "3d", "3d", "1d", "1d", "ended"]
    assert [ES.in_words(midnight(n), now) for n in (14, 1, 0, -1)] == ["ends in 14 days", "ends tomorrow", "ends today", "has ended"]
    assert ES.step(midnight(6), now, now - timedelta(hours=1)) is None  # allowed for a week: the first word comes three days before
    assert ES.step(midnight(3), now, now - 3 * DAY) == "3d"
    assert ES._utc(date(2027, 1, 5)) == datetime(2027, 1, 6, tzinfo=timezone.utc)  # a day counts until it is over


# ---- one row of every kind -----------------------------------------------------------------------------------------------------------------
def rows(at: datetime) -> list[tuple[str, dict]]:
    """Records as other parts of the program leave them, all with the same end. ``at`` is a midnight, so a day and a moment agree."""
    last, since, b = (at - DAY).date(), at - timedelta(days=100), f"{A}-one"
    me = {"actor_id": "m48e", "human_name": "Nora Named"}
    policy, finance, licence, claim, wallet = (uuid.uuid4() for _ in range(5))
    approval, connector = uuid.uuid4(), uuid.uuid4()
    of = {"tenant_id": OP}
    mine = {"tenant_id": A, "brand_id": b}
    return [
        ("generation_activations", {**of, **me, "kind": "OWNER_APPROVE", "statement": "real pieces may be made", "human_role": "platform_admin", "user_id": "u", "environment": "staging",
                                    "config_sha256": SHA, "safeguards": 1, "openai_microcredits": 1, "elevenlabs_microcredits": 1, "heygen_microcredits": 1, "total_microcredits": 1,
                                    "expires_at": at, "created_at": since}),
        ("connector_records", {**of, "record_id": connector, "connector_id": "knowledge_rss", "kind": "record", "may": ["read"], "what": "reads headlines of the news",
                               "terms_url": "https://news.test/terms", "terms_read_on": since.date(), "terms": "reading is allowed", "until": last, "person_name": "Nora Named", "recorded_by": "m48e"}),
        ("connector_records", {**of, "record_id": uuid.uuid4(), "connector_id": "knowledge_rss", "kind": "review", "of_record": connector, "outcome": "APPROVED", "reason": "read as well",
                               "person_name": "Paul Second", "recorded_by": "m48e-2"}),
        ("release_policies", {**of, "environment": "staging", "kind": "GRANT", "words": "small changes", **me, "user_id": "u", "kinds": ["routine"], "first_production": False, "timezone": "UTC",
                              "weekdays": [1, 2, 3, 4, 5, 6, 7], "from_minute": 0, "to_minute": 0, "per_week": 50, "trial_minutes": 30, "expires_at": at, "at": since}),
        ("release_records", {**of, "release_id": uuid.uuid4(), "name": f"release {TAG}", "scope_tenant": A, "scope_brand": b, "scope_property": "p", "platform": "whatsapp", "builder": "a", "qa": "b",
                             "human": "c", "expires_at": at, "state": "open", "created_by": "a", "created_at": since}),
        ("media_store_activations", {**of, "kind": "ACTIVATE", "reason": "finished pieces", "person_name": "Nora Named", "actor_id": "m48e", "attestation": "SIGNED_IN", "account_tag": "a" * 32,
                                     "no_extra_cost": True, "max_uploads": 10, "max_total_bytes": 10_000_000, "max_file_bytes": 1_000_000, "expires_at": at, "created_at": since}),
        ("compliance_policies", {**of, "policy_id": policy, "for_tenant": A, "for_brand": b, "category": "general", "language": "hi", "version": 1, "title": f"rules {TAG}", "allowed": [], "forbidden": ["get rich"],
                                 "notice_required": False, "action": "HOLD", "policy_sha256": SHA, "actor_id": "m48e"}),
        ("compliance_policy_events", {**of, "policy_id": policy, "for_tenant": A, "policy_sha256": SHA, "event": "approved", "person_name": "Nora Named", "person_role": "Head of content", "reason": "read it",
                                      "valid_until": at, "actor_id": "m48e", "created_at": since}),
        ("compliance_notices", {**of, "event_id": uuid.uuid4(), "category": "financial", "language": "xy", "version": 1, "wording": "This is no advice.", "notice_sha256": SHA, "event": "approved",
                                "origin": "page", "person_name": "Nora Named", "qualification_stated": "as stated", "actor_role": "financial_reviewer", "reason": "read it", "valid_until": at, "actor_id": "m48e", "at": since}),
        ("finance_records", {**of, "record_id": finance, "kind": "market_data", "subject_key": f"feed-{TAG}", "version": 1, "value": {"name": "a feed"}, "value_sha256": SHA, "written_by": "m48e",
                             "written_key": "m48e"}),
        ("finance_record_events", {**of, "record_id": finance, "event": "authorized", "value_sha256": SHA, "person_name": "Nora Named", "person_role": "financial_reviewer", "valid_until": at, "actor_id": "m48e",
                                   "actor_key": "m48e", "created_at": since}),
        ("reseller_clients", {**of, "assignment_id": uuid.uuid4(), "client_tenant_id": A, "reseller_id": uuid.uuid4(), "starts_on": since.date(), "ends_on": last}),
        ("spending_budgets", {**of, **me, "scope": "client", "client_id": A, "period": "custom", "kind": "SET", "version": 1, "max_microcredits": 1000, "human_role": "platform_admin",
                              "human": True, "reason": "for the trial", "loosens": False, "starts_at": since, "ends_at": at, "created_at": since}),
        ("guardian_assets", {"tenant_id": A, "asset_id": uuid.uuid4(), "kind": "domain", "name": f"shop {TAG}", "owner_name": "Owner", "end_known": "date", "ends_on": last, "auto_renew": "unknown", "proof": "invoice 7", "proof_on": since.date(), "created_by": "x"}),
        ("work_exceptions", {"tenant_id": A, "step": "given", "origin": "person", "reason": "works before the contract", "actor_id": "m48e", "valid_until": at, "recorded_at": since}),
        ("credit_ledger_entries", {"tenant_id": A, "transaction_id": uuid.uuid4(), "wallet_id": wallet, "kind": "grant", "idempotency_key": f"m48e-{TAG}", "granted_delta": 5_000_000,
                                   "available_delta": 5_000_000, "reserved_delta": 0, "consumed_delta": 0, "reason": "test", "actor_id": "m48e", "grant_kind": "promotional", "expires_at": at,
                                   "synthetic": True, "created_at": since}),
        ("client_spend_approvals", {"tenant_id": A, **me, "provider_id": "openai", "kind": "APPROVE", "period": "month", "max_microcredits": 10, "per_run_max_microcredits": 10, "config_sha256": SHA,
                                    "human_role": "billing_approver", "human": True, "attestation": "SIGNED_IN", "reason": "for tests", "expires_at": at, "created_at": since}),
        ("client_spend_approvals", {**mine, **me, "automation_id": str(uuid.uuid4()), "kind": "APPROVE", "period": "total", "max_microcredits": 10, "per_run_max_microcredits": 10, "config_sha256": SHA,
                                    "human_role": "billing_approver", "human": True, "attestation": "SIGNED_IN", "reason": "for tests", "expires_at": at, "created_at": since}),
        ("staging_eval_authorizations", {"tenant_id": A, "provider_id": "openai", "action": "AUTHORIZE", "purpose": "staging_evaluation", "allowed_models": ["m"], "authorized_by": "m48e",
                                         "authorizer_human": True, "evidence_ref": "r", "synthetic": False, "expires_at": at, "created_at": since}),
        ("spend_limits", {"tenant_id": A, "limit_id": uuid.uuid4(), "provider_id": "heygen", "decision": "APPROVED", "max_microcredits": 10, "requested_by": "x", "source": "s", "synthetic": False,
                          "expires_at": at}),
        *[("studio_rights", {"tenant_id": A, "right_id": uuid.uuid4(), "provider_id": "heygen" if k == "avatar" else "elevenlabs", "kind": k, "person_id": f"{k}{TAG}", "display_name": f"{k} {TAG}",
                             "custom": False, "subject": "stock", "consent_ref": "contract", "brands": [b], "uses": ["whatsapp"], "expires_on": last, "requested_by": "x", "status": "APPROVED",
                             "decided_by": "y", "decided_at": since, "voice_ids": [f"spoken{TAG}"] if k == "avatar" else [], "languages": ["en"] if k == "voice" else []}) for k in ("avatar", "voice")],
        ("provider_people", {**of, "provider_id": "heygen", "kind": "voice", "person_id": f"spoken{TAG}", "name": f"Bella {TAG}", "source": "file", "last_seen_at": since,
                             "facts": {"ends_at_unix": int(at.timestamp())}, "available": True}),
        ("channel_connections", {**mine, "connection_id": uuid.uuid4(), "account_id": f"page-{TAG}", "platform": "facebook", "external_id": "1234567890", "title": f"The Page {TAG}", "operator_id": "77",
                                 "status": "connected", "granted": ["pages_manage_posts"], "token_ref": f"vault://test/{TAG}", "data_access_expires_at": at, "synthetic": False, "transport": "mock",
                                 "connected_by": "x", "connected_at": since}),
        ("media_rights_decisions", {**mine, "decision_id": uuid.uuid4(), "asset_id": uuid.uuid4(), "sha256": hashlib.sha256(TAG.encode()).hexdigest(), "decision": "CLEARED", "reason": "bought",
                                    "evidence_ref": "contract-7", "uses": ["youtube"], "expires_at": at, "decided_by": "x", "actor_human": True, "created_at": since}),
        ("approvals", {**mine, "approval_id": approval, "subject_ref": "piece", "asset_sha256": SHA, "author_id": f"m48e{TAG}", "approver_id": "y", "approver_role": "sandbox_approver", "approver_human": True,
                       "risk_class": "standard", "level": "L3_human", "decision": "GO", "source": "SANDBOX", "synthetic": True, "expires_at": at, "created_at": since}),
        ("publication_jobs", {**mine, "job_id": uuid.uuid4(), "platform": "whatsapp", "account_id": "x", "idempotency_key": f"m48e-{TAG}", "billable_key": hashlib.sha256(TAG[::-1].encode()).hexdigest(),
                              "request_sha256": SHA, "asset_sha256": SHA, "content_version": 1, "format": "whatsapp_text", "content": {"text": "x"}, "approval_id": approval, "state": "PENDING",
                              "automated": False, "synthetic": True, "created_by": "x"}),
        ("upload_authorizations", {**mine, "authorization_id": uuid.uuid4(), "property_id": "p", "account_id": "x", "platform": "youtube", "channel_id": "UC" + "a" * 22, "format": "short_video",
                                   "category_id": uuid.uuid4(), "visibility": "private", "per_day": 1, "in_all": 3, "environment": "staging", "given_by": "x", "giver_key": "user:x", "session_id": "s",
                                   "statement": "private videos may be published", "reason": "test", "evidence_ref": "ref", "evidence_sha256": SHA, "expires_at": at, "created_at": since}),
        ("ai_review_settings", {**mine, "mode": "ROUTINE", "statement": "routine", "person_name": "Nora Named", "actor_id": "m48e", "valid_until": at, "created_at": since}),
        ("content_strategies", {**mine, "strategy_id": uuid.uuid4(), "version": 1, "status": "APPROVED", "payload": {}, "payload_sha256": hashlib.sha256(b"{}").hexdigest(), "source": "person", "basis": {},
                                "valid_from": since.date(), "valid_to": last, "created_by": "x", "edited_by": "x", "decided_by": "y", "decided_at": since}),
        ("knowledge_entries", {"tenant_id": A, "entry_id": uuid.uuid4(), "level": "client", "kind": "text", "title": f"book {TAG}", "owner": "x", "permission_basis": "licensed", "created_by": "x",
                               "status": "active", "current_version": 1, "valid_until": at, "created_at": since}),
        ("interface_keys", {"tenant_id": A, "key_id": uuid.uuid4(), "name": f"key {TAG}", "secret_sha256": hashlib.sha256(uuid.uuid4().bytes).hexdigest(), "may": ["pieces"], "per_minute": 1,
                            "expires_at": at, "created_by": "x", "created_at": since}),
        ("client_team_members", {"tenant_id": A, "actor_id": f"kim{TAG}", "display_name": f"Kim {TAG}", "roles": ["viewer"], "status": "active", "created_by": "x", "updated_by": "x",
                                 "access_mode": "all", "access_expires_at": at}),
        ("guardian_destination_checks", {**mine, "url": f"https://{TAG}.test/", "result": "healthy", "code": "OK", "final_host": f"{TAG}.test", "certificate_ends_at": at, "stand_in": False,
                                         "checked_by": "x", "duration_ms": 1, "redirects": 0}),
        ("creative_references", {**mine, "reference_id": uuid.uuid4(), "kind": "palette", "variant": "any", "title": f"colours {TAG}", "rights": "licensed", "rights_note": "", "expires_on": last,
                                 "verdict": "approved", "decided_by": "x", "decided_at": since, "measured": {}, "analyzer": "a", "recorded": {}, "created_by": "x"}),
        ("search_connectors", {**mine, "connection_id": uuid.uuid4(), "connector_id": "search_console", "site": f"https://{TAG}.test", "rights": "own_site", "rights_note": "our site",
                               "registered_by": "x", "daily_quota": 1, "fresh_for_hours": 24, "state": "confirmed", "decided_by": "y", "decided_at": since, "expires_on": last}),
        ("brand_claims", {**mine, "claim_id": claim, "statement": f"The shop {TAG} is open", "statement_sha256": SHA, "kind": "fact", "sources": [{}, {}], "chunk_id": uuid.uuid4(), "submitted_by": "x",
                          "expires_at": at, "submitted_at": since}),
        ("brand_claim_decisions", {**mine, "decision_id": uuid.uuid4(), "claim_id": claim, "decision": "supported", "actor_id": "y", "note": "read both"}),
        ("finance_records", {"tenant_id": A, "record_id": licence, "kind": "licence", "subject_key": f"licence-{TAG}", "version": 1, "value": {"name": "a licence"}, "value_sha256": SHA, "written_by": "x", "written_key": "x"}),
        ("finance_record_events", {"tenant_id": A, "record_id": licence, "event": "authorized", "value_sha256": SHA, "person_name": "Nora Named", "person_role": "financial_reviewer", "valid_until": at, "actor_id": "x",
                                   "actor_key": "x", "created_at": since}),
    ]


def put(x, table: str, row: dict) -> None:
    v = {k: json.dumps(e) if isinstance(e, dict) or (isinstance(e, list) and k in ("allowed", "forbidden", "sources")) else e for k, e in row.items()}
    marks = ", ".join(f"CAST(:{k} AS jsonb)" if v[k] is not row[k] else f":{k}" for k in v)
    x.execute(text(f"INSERT INTO {table} ({', '.join(v)}) VALUES ({marks})"), v)


KEPT = [t for t, _ in rows(now_())]


@pytest.fixture(scope="module")
def world(c, admin_engine):  # noqa: F811
    out = two_clients(c, A, B)
    ok(c.post(f"/sandbox/v1/clients/{A}/brands", headers=H("one"), json={"brand_id": f"{A}-two", "name": "Two"}), 201)
    yield out
    with admin_engine.begin() as x:  # the downgrades of older migrations refuse while such records exist
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("guardian_alert_events", "guardian_alerts"):
            x.execute(text(f"DELETE FROM {t} WHERE tenant_id = ANY(:t)"), {"t": [A, B, OP]})


@pytest.fixture
def ends(admin_engine, world):
    """``ends(days)``: everything ends so many days after today, at midnight."""
    def make(days: int) -> datetime:
        at = datetime.combine(now_().date() + timedelta(days=days + 1), datetime.min.time(), timezone.utc)
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            for t, r in rows(at):
                put(x, t, r)
        return at

    def clear() -> None:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            for t in dict.fromkeys((*KEPT, "guardian_alert_events", "guardian_alerts")):
                x.execute(text(f"DELETE FROM {t} WHERE tenant_id = ANY(:t)" + (" AND actor_id LIKE 'kim%'" if t == "client_team_members" else "")), {"t": [A, B, OP]})

    clear()
    yield make
    clear()


# ---- nothing was forgotten -----------------------------------------------------------------------------------------------------------------
SOUNDS_LIKE_AN_END = "(expire|expiry|ends|end_|valid|until|renew|retire|shutdown|due)"
NOT_AN_END = {"guardian_alerts"}


def test_every_table_with_an_end_is_in_the_list_or_named_with_a_reason(admin_engine):
    """A new table with an end date fails here until somebody lists it or writes down why not."""
    with admin_engine.connect() as x:
        found = {r[0] for r in x.execute(text(
            "SELECT DISTINCT c.table_name FROM information_schema.columns c JOIN information_schema.tables t USING (table_schema, table_name) WHERE c.table_schema = 'public' AND"
            " t.table_type = 'BASE TABLE' AND c.data_type IN ('date', 'timestamp with time zone', 'timestamp without time zone') AND c.column_name ~ :r"), {"r": SOUNDS_LIKE_AN_END})}
    read = set(KEPT) | {"client_subscriptions", "provider_activation_records", "development_authorizations", "member_access_grants", "youtube_connections"}
    assert found - read - set(ES.NOT_LISTED) == set()
    assert not set(ES.NOT_LISTED) & read
    assert all(len(why) > 8 for why in ES.NOT_LISTED.values())


# ---- the list ------------------------------------------------------------------------------------------------------------------------------
PLATFORM = {"real_content", "connector", "release_permission", "release_record", "media_store", "spending_limit", "content_rules", "notice", "finance_record", "reseller", "voice_group"}
CLIENT = {"asset", "work_exception", "credits", "budget", "standing_budget", "paid_test", "presenter", "voice_right", "voice", "media_right", "reference", "approval", "publishing_permission", "routine", "connection",
          "search_right", "strategy", "claim", "knowledge", "interface_key", "access", "website_certificate", "finance_record"}


def listed(c, who: str, **q) -> dict:  # noqa: F811
    return ok(c.get(f"{G}/ends-soon", headers=H(who), params=q))


def test_the_list_of_the_super_admin_and_of_each_client(c, ends):  # noqa: F811
    at = ends(5)
    got = listed(c, "one")
    ours = [x for x in got["items"] if x["ends_at"].startswith(f"{at:%Y-%m-%dT%H:%M}")]
    assert {x["kind"] for x in ours if x["tenant_id"] == OP} >= PLATFORM - {"voice_group"} and {x["kind"] for x in ours if x["tenant_id"] == A} == CLIENT
    assert [x["ends_at"] for x in got["items"]] == sorted(x["ends_at"] for x in got["items"]) and got["steps"] == [14, 7, 3, 1]
    for x in ours:
        assert (x["days_left"], x["words"], x["state"], x["last_day"]) == (5, "ends in 5 days", "warning", (at - DAY).date().isoformat()), x
        assert x["name"] and x["stops"] and x["who"] and x["page"].startswith("/") and "{" not in x["page"], x
    # a client reads its own, says where it can act itself, and nothing of the platform or of another client
    mine = listed(c, f"{A}:admin")
    assert {x["tenant_id"] for x in mine["items"]} == {A} and {x["kind"] for x in mine["items"]} == CLIENT
    page = {x["kind"]: x["page"] for x in mine["items"]}
    assert page["work_exception"] is None and page["budget"] == "/spending" and not any(p and p.startswith("/platform/") and p != "/platform/finance" for p in page.values())
    assert listed(c, f"{B}:admin")["items"] == [] and TAG not in json.dumps(listed(c, f"{B}:admin"))
    no(c.get(f"{G}/ends-soon", headers=H(f"{B}:admin"), params={"tenant_id": A}), 403, "SCOPE_DENIED")
    assert {x["tenant_id"] for x in listed(c, "one", tenant_id=B)["items"]} <= {B}
    # people of a brand: their brand and what is for the whole client; not whose access or which key ends
    kinds = {x["kind"] for x in listed(c, f"{A}:author")["items"]}
    assert kinds == CLIENT - {"access", "interface_key"}
    other = listed(c, f"{A}:two")
    assert {x["brand_id"] for x in other["items"]} == {None} and "access" not in {x["kind"] for x in other["items"]}
    # only what is near, unless somebody asks for more
    assert not [x for x in listed(c, f"{A}:admin", days=4)["items"] if x["days_left"] >= 5]
    assert c.get(f"{G}/ends-soon", headers=H("one"), params={"days": 0}).status_code == 422 and c.get(f"{G}/ends-soon").status_code == 401


def test_what_has_ended_stays_on_the_list_and_says_so(c, ends):  # noqa: F811
    at = ends(-1)
    for who, tenant, kinds in (("one", OP, PLATFORM - {"voice_group"}), (f"{A}:admin", A, {"work_exception", "budget", "approval", "connection"})):
        ours = [x for x in listed(c, who)["items"] if x["tenant_id"] == tenant and x["ends_at"].startswith(f"{at:%Y-%m-%dT%H:%M}")]
        assert {x["kind"] for x in ours} >= kinds
        assert {(x["days_left"], x["words"], x["state"], x["last_day"]) for x in ours} == {(-1, "has ended", "ended", (at - DAY).date().isoformat())}


def test_an_end_nobody_knows_is_said_and_never_guessed(c, world, admin_engine):  # noqa: F811
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        put(x, "guardian_assets", {"tenant_id": A, "asset_id": uuid.uuid4(), "kind": "domain", "name": f"no date {TAG}", "owner_name": "Owner", "end_known": "unknown", "auto_renew": "unknown", "proof": "nobody knows", "proof_on": now_().date(), "created_by": "x"})
    got = listed(c, f"{A}:admin")["no_end_known"]
    assert [(x["kind"], x["why"]) for x in got if x["name"] == f"no date {TAG}"] == [("asset", "Nobody has entered the end date.")]
    assert not [x for x in listed(c, f"{B}:admin")["no_end_known"] if TAG in x["name"]]


# ---- the warnings --------------------------------------------------------------------------------------------------------------------------
def test_warnings_come_at_14_7_3_and_1_day_each_once_and_at_the_end(c, ends, db, settings, admin_engine):  # noqa: F811
    at = ends(20)
    seen: dict[int, dict[str, tuple[str, int]]] = {}
    for left in (20, 15, 14, 13, 8, 7, 5, 3, 2, 1, 0, -1, -2):
        when = at - (left + 1) * DAY + timedelta(hours=9)
        for t in (OP, A):
            ES.check(db, settings, t, when)
            ES.check(db, settings, t, when)  # the next pass says nothing new
            with db.scoped(t) as conn:
                AL.remind(conn, t, when + timedelta(hours=8))  # nor does the reminder
        seen[left] = {a["kind"]: (a["level"], a["notify_count"]) for t in (OP, A) for a in open_alerts(db, t, ES.SOURCE) if a["kind"] != "expiry.voice_group"}
    told = {"expiry." + k for k in (PLATFORM | CLIENT) - {"voice_group", "content_rules", "asset", "routine", "interface_key", "website_certificate"}}
    assert seen[20] == seen[15] == {}
    for left, want in {14: ("14d", 1), 13: ("14d", 1), 8: ("14d", 1), 7: ("7d", 2), 5: ("7d", 2), 3: ("3d", 3), 2: ("3d", 3), 1: ("1d", 4), 0: ("1d", 4), -1: ("ended", 5), -2: ("ended", 5)}.items():
        # the voice belongs to the presenter: without a right to the presenter nobody uses it, and nothing is left to say about it
        assert seen[left] == dict.fromkeys(told - ({"expiry.voice"} if left < 0 else set()), want), left
    # the words name the thing, the day, what stops, who renews it and where; the names of people and keys stay on the page
    alerts = {a["kind"]: a for a in open_alerts(db, A, ES.SOURCE)}
    a = alerts["expiry.publishing_permission"]
    assert a["title"].endswith("has ended") and f"{(at - DAY):%Y-%m-%d}" in a["detail"] and "needs its own release" in a["detail"] and a["action"].endswith("Nothing is renewed by itself.")
    assert (a["link"], a["brand_id"], a["severity"]) == ("/platforms", f"{A}-one", "critical")
    assert "Kim" not in json.dumps(alerts["expiry.access"], default=str) and alerts["expiry.access"]["title"] == "Access of a person has ended"
    assert open_alerts(db, B, ES.SOURCE) == []
    # renewed by a person: the alert closes by itself
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE upload_authorizations SET expires_at = :e WHERE tenant_id = :t"), {"e": at + 90 * DAY, "t": A})
    ES.check(db, settings, A, at + DAY)
    assert "expiry.publishing_permission" not in {a["kind"] for a in open_alerts(db, A, ES.SOURCE)}
    # after a month the end is history
    ES.check(db, settings, A, at + (ES.KEEP + 1) * DAY)
    assert open_alerts(db, A, ES.SOURCE) == []


def test_the_check_belongs_to_the_pass_of_the_guardian(c, world, db, settings):  # noqa: F811
    from brain_nexus.core.guardian.checks import NAMES

    assert NAMES["ends_soon"] == "What ends soon"


# ---- an end refuses work -------------------------------------------------------------------------------------------------------------------
# kind -> (test file, test, words of the refusal in it). They run in the same suite; here only that none disappears.
PROVED = {
    "real_content": ("test_m45_generation_activation_db", "test_date_prices_safeguards_and_another_server_each_close_it", "ACTIVATION_EXPIRED"),
    "paid_test": ("test_staging_usage_db", "test_provider_allow_list_and_expired_authorization", "HUMAN_AUTHORIZATION_MISSING"),
    "release_record": ("test_m47_application_uploads", "test_every_missing_gate_holds_the_upload", "RELEASE_NOT_CLEARED/ended"),
    "media_store": ("test_m47_cloudinary_server", "test_an_ended_record_and_a_large_file_are_refused", "expires_at = now() - interval"),
    "spending_limit": ("test_m47_provider_money_db", "test_from_one_date_to_another", "LIMIT_CLIENT_EXPIRED"),
    "notice": ("test_m47_compliance_notices", "test_a_notice_goes_from_draft_to_in_force_to_replaced", "valid_until = CASE"),
    "voice_group": ("test_m44_voice_ends", "test_real_orders_are_refused_after_the_day_unless_the_account_still_lists_it", "codes"),
    "voice": ("test_m44_voice_ends", "test_real_orders_are_refused_after_the_day_unless_the_account_still_lists_it", "codes"),
    "asset": ("test_m45_guardian_db", "test_what_ran_out_stops_what_depends_on_it_and_nothing_else", "DEPENDENCY_RAN_OUT"),
    "work_exception": ("test_m45_work_exceptions", "test_allowed_with_one_until_its_end_and_only_for_the_named_client", "SUBSCRIPTION_MISSING"),
    "subscription": ("test_m45_commercial_db", "test_a_subscription_gives_credits_renews_and_ends", "SUBSCRIPTION_ENDED"),
    "credits": ("test_m45_commercial_db", "test_credits_that_end_first_are_used_first_and_what_is_left_ends", "expire_due"),
    "budget": ("test_m45_client_spending_db", "test_expired_used_up_changed_and_a_figure_that_moved", "EXPIRED"),
    "standing_budget": ("test_m45_automation_spending_db", "test_only_a_standing_approval_in_force_makes_it_real", "CLIENT_STANDING_EXPIRED"),
    "presenter": ("test_heygen_webhook_and_tasks", "test_real_requests_need_recorded_consent_brand_voice_and_use", "AVATAR_CONSENT_EXPIRED"),
    "voice_right": ("test_m39_elevenlabs_adapter", "test_consent_missing_revoked_expired_or_out_of_scope_is_held", "HELD"),
    "media_right": ("test_m45_guardian_endings", "test_a_right_that_ended_holds_what_waits_and_lists_what_is_public", "HELD"),
    "approval": ("test_m45_guardian_endings", "test_a_post_whose_approval_ended_waits_once_and_others_go_on", "APPROVAL_EXPIRED"),
    "publishing_permission": ("test_m47_application_uploads", "test_ordinary_videos_go_out_by_themselves_after_the_trial", "AUTHORIZATION_ENDED"),
    "interface_key": ("test_m45_client_interface", "test_a_key_ends_and_a_stopped_client_reads_nothing", "KEY_INVALID"),
    "access": ("test_m45_access", "test_an_end_date_ends_it_without_anybody_doing_anything", "ACCESS_EXPIRED"),
    "knowledge": ("test_m45_library", "test_refused_expired_future_archived_knowledge_is_not_found", "expired"),
}
HERE = {"connector", "release_permission", "content_rules", "finance_record", "reseller", "routine", "strategy", "claim", "reference", "search_right", "website_certificate", "model"}
OUTSIDE = {"internal_certificate": "TLS itself: no program accepts a certificate after its day", "access_key": "only a record: the platform that gave the key refuses it",
           "connection": "Facebook itself refuses it, and a lost one holds its posts (test_m48_facebook, test_m45_guardian_connections)"}


def test_every_kind_has_a_proof_that_its_end_refuses_work():
    assert set(PROVED) | HERE | set(OUTSIDE) == set(ES.KINDS) and not HERE & set(PROVED)
    for kind, (file, name, words) in PROVED.items():
        source = (Path(__file__).parent / f"{file}.py").read_text(encoding="utf-8")
        assert name in {n.name for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)} and words in source, (kind, name)


def test_what_ended_is_refused_and_what_ends_later_works(ends, db, settings, admin_engine):
    from brain_nexus.core import ai_governance, compliance_policies, connector_records, content_strategy, finance_records
    from brain_nexus.core.search_figures import SearchFigures
    from brain_nexus.core.content_items import ContentError
    from brain_nexus.media.creative.references import usable
    from brain_nexus.memory import claims
    from brain_nexus.memory.active_learning import payload_sha256

    b = f"{A}-one"

    def answers() -> dict[str, bool]:
        """What the code that does the work answers. True: it may go on."""
        out = {}
        with db.scoped(OP) as conn:
            code = connector_records.refusal(conn, "knowledge_rss", "read")
            out["connector"] = code is None
            assert code is None or (code[0] == connector_records.ENDED and code[1])
            why = conn.execute(text("SELECT why FROM release_policy_now('staging')")).scalar()
            out["release_permission"] = "POLICY_OVER" not in why
            assert not {"NO_POLICY", "POLICY_ENDED"} & set(why)
        with db.scoped(A, b) as conn:
            out["content_rules"] = compliance_policies.in_force(conn, A, b, "general", "hi") != []
            out["finance_record"] = finance_records.data_source(conn, f"feed-{TAG}") is not None and finance_records.licences(conn, A, b) != []
            out["reseller"] = conn.execute(text("SELECT count(*) FROM reseller_clients")).scalar() == 1
            out["routine"] = ai_governance.mode(conn, A, b) == "ROUTINE"
            out["strategy"] = content_strategy.in_force(conn, A, b) is not None
            ref = dict(conn.execute(text("SELECT *, archived_at IS NOT NULL AS archived FROM creative_references WHERE title = :n"), {"n": f"colours {TAG}"}).mappings().one())
            out["reference"] = usable(ref, now_().date()) == ""
            cl = conn.execute(text("SELECT * FROM brand_claims WHERE statement LIKE :n"), {"n": f"%{TAG}%"}).mappings().one()
            out["claim"] = claims.state(cl["kind"], [{"decision": "supported", "actor_id": "y"}], cl["expires_at"], now_()) == "in_use"
            right = dict(conn.execute(text("SELECT * FROM search_connectors WHERE site = :s"), {"s": f"https://{TAG}.test"}).mappings().one())
            try:
                SearchFigures._usable(right)
                out["search_right"] = True
            except ContentError as e:
                assert e.code == "RIGHT_ENDED" and "ended" in e.message
                out["search_right"] = False
            link = f"https://{TAG}.test/"
            out["website_certificate"] = DE.refusal(conn, A, b, [link]) is None
            assert out["website_certificate"] or DE.refusal(conn, A, b, [link]) == DE.UNHEALTHY  # looked at a moment ago and healthy then
        return out

    def digest() -> None:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("UPDATE content_strategies SET payload_sha256 = :s WHERE tenant_id = :t"), {"s": payload_sha256({}), "t": A})

    ends(2)
    digest()
    assert answers() == dict.fromkeys(HERE - {"model"}, True)
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for t in KEPT:
            x.execute(text(f"DELETE FROM {t} WHERE tenant_id = ANY(:t)" + (" AND actor_id LIKE 'kim%'" if t == "client_team_members" else "")), {"t": [A, OP]})
    ends(-1)
    digest()
    assert answers() == dict.fromkeys(HERE - {"model"}, False)


def test_a_model_its_provider_switched_off_gets_no_order(db, settings, admin_engine, clean_limits, staging_auth):  # noqa: F811
    gw, built = real_gw(db, settings, {"BN_ENV": "dev", "BN_PROVIDER_REAL_ENABLED": "1"})
    insert_limit(admin_engine)
    today, p = now_().date(), P()
    gw.model_ends = {("openai", "test-model"): today}
    out = gw.execute(p, p.scope, oreq())
    assert out.reason == "MODEL_ENDED" and f"{today:%Y-%m-%d}" in out.error.message and built == [] and gw.real_calls == {}
    gw.model_ends = {("openai", "test-model"): today + DAY}
    assert gw.execute(p, p.scope, oreq()).reason == "SUCCEEDED"


def test_the_days_of_the_models_come_from_the_configuration(tmp_path, monkeypatch):
    from brain_nexus.connectors import model_routing as mr

    data = {"purposes": [{"purpose": "x"}]}
    c1, c2 = (type("C", (), {"model_id": m, "shutdown_date": d}) for m, d in (("old", "2027-01-06"), ("new", None)))
    monkeypatch.setattr(mr, "purpose_routes_from", lambda d: (type("P", (), {"provider_id": "openai", "candidates": (c1, c2), "model_id": "new", "usable": True}),))
    monkeypatch.setattr(mr, "routes_from", lambda d: ())
    assert mr.model_ends(data) == {("openai", "old"): date(2027, 1, 6)} and mr.model_ends(data, routed=True) == {}
    monkeypatch.setattr(mr, "routes_from", lambda d: (type("R", (), {"provider_id": "openai", "model_id": "old"}),))
    assert mr.model_ends(data, routed=True) == {("openai", "old"): date(2027, 1, 6)}


def test_the_certificate_between_the_programs_is_read_from_the_file(tmp_path, monkeypatch):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    end = now_().replace(microsecond=0) + 9 * DAY
    key, name = ec.generate_private_key(ec.SECP256R1()), x509.Name([])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1).not_valid_before(end - 90 * DAY).not_valid_after(end)
            .sign(key, hashes.SHA256()))
    monkeypatch.delenv("BN_TEMPORAL_TLS_CERT_FILE", raising=False)
    assert list(ES._internal_certificates()) == []
    f = tmp_path / "c.crt"
    f.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    monkeypatch.setenv("BN_TEMPORAL_TLS_CERT_FILE", str(f))
    [e] = ES._internal_certificates()
    assert e.at == end and ES.step(e.at, now_(), e.since) == "14d"


def test_every_page_a_warning_opens_exists():
    app = Path(__file__).parents[4] / "frontend" / "app"
    for kind, k in ES.KINDS.items():
        for page in filter(None, (k.page, k.platform_page)):
            at = app
            for part in page.strip("/").split("/"):
                at = next((d for d in (at / part, *at.glob("[[]*")) if d.is_dir() and (part[0] != "{") == (d.name == part)), None) or next(iter(at.glob("[[][[]...*")), at / part)
            assert (at / "page.tsx").is_file(), (kind, page)

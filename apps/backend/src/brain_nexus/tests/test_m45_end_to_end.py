"""Mission 45: one client from its first record to what it learned, and what is stored after every step.

client -> brand -> knowledge -> approved signal -> request -> real piece -> revision -> approval -> rights -> publication prepared and recorded ->
clicks and conversions -> learning -> the next piece.

Every provider is a stand-in of ``m44_real`` at its network edge, the database is a throwaway one, no key and no money. NOBODY
POSTED ANYTHING: the release runs with a staging configuration made up here, its link leads nowhere, and the reports of the
website are signed with a key made here. People are signed in through a stand-in of the identity provider.

``apps/backend/scripts/end_to_end_check.sh`` runs it and keeps what it prints."""

from __future__ import annotations

import json
import os
import secrets
import time
import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import topic_choice
from brain_nexus.connectors import activation_b91 as act
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.guardian import destinations as GD
from brain_nexus.media.creative import render
from brain_nexus.media.rights_records import SOURCES
from brain_nexus.memory import active_learning
from brain_nexus.publishing.conversions import signature
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.whatsapp import config as wc
from brain_nexus.publishing.whatsapp.mock_transport import MockGatewayTransport
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as A
from brain_nexus.tests import test_m44_manual_release as MR
from brain_nexus.tests import test_research_api as R
from brain_nexus.tests.m44_support import cleared_build, drop_m45_conversions
from brain_nexus.tests.m45_paid import paid_client
from brain_nexus.tests.test_m39_wa_api import _wa_account
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    PROVIDERS, _no_network, fakes, inputs, live_gw, people, rows)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_guardian_unit import NOTICE
from brain_nexus.tests.test_m45_guardian_unit import PAGE as PAGE_ANSWER
from brain_nexus.tests.test_m45_guardian_unit import Page, public

pytestmark = pytest.mark.skipif(not render.available(), reason="Node.js with Playwright/Chromium is not installed")
API, ITEMS, REQUESTS = "/sandbox/v1", "/sandbox/v1/content/items", "/sandbox/v1/content/requests"
PAGE, KEY_REF, CHANNEL = "https://shop.example/course", "BN_CALLBACK_KEY_M45_E2E", MR.CHANNEL
FACTS = [
    ("Risk per trade", "Decide in advance how much of the account may be lost on a single trade, and write that limit down."),
    ("Placing a stop loss", "A stop loss closes a position at a level that was set before. Place it where the idea is proven wrong."),
    ("Position size", "The size of a position follows from the distance to the stop loss and from the amount that may be lost.")]
TOPIC = "What a stop loss is for"
THEME = "stop loss, position size and risk per trade"  # names every fact above: the search gives nothing that has no word of it
RELEASERS = {"poster": ["publisher"], "checker": ["release_reviewer"], "go": ["release_human"], "money": ["financial_reviewer"]}


class Evidence:
    """What is stored after each step, read from the database and printed; with ``BN_EVIDENCE_FILE`` also written there."""

    def __init__(self) -> None:
        self.n, self.path = 0, os.environ.get("BN_EVIDENCE_FILE")
        self._out(f"END-TO-END CHECK, {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. TEST FIXTURES: throwaway database, stand-in"
                  " providers, no key, no money, nothing posted.")

    def _out(self, line: str) -> None:
        print(line, flush=True)
        if self.path:
            with Path(self.path).open("a", encoding="utf-8") as f:
                f.write(line + "\n")

    def __call__(self, title: str, **stored) -> None:
        self.n += 1
        self._out(f"\n{self.n:2}. {title}")
        for k, v in stored.items():
            self._out(f"      {k.replace('_', ' ')}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)}")


@pytest.fixture
def told():
    return Evidence()


@pytest.fixture
def signed_in(monkeypatch, admin_engine):
    """Every test person has an account at the identity provider, as on a server: approvals and releases ask for one. It belongs
    to the brand the person signs in for."""
    users: dict[tuple[str, str], str] = {}
    plain = DevTokenAuthenticator.authenticate

    def authenticate(self, authorization):
        p = plain(self, authorization)
        uid = users.get((p.scope.tenant_id, p.actor_id))
        return replace(p, user_id=uid, session_id=f"s-{p.actor_id}") if uid and p.human else p

    monkeypatch.setattr(DevTokenAuthenticator, "authenticate", authenticate)

    def add(tenant: str, people_: dict[str, tuple[list[str], str | None]]) -> None:
        with admin_engine.begin() as c:
            for actor, (roles, brand) in people_.items():
                users[tenant, actor] = str(c.execute(text(
                    "WITH u AS (INSERT INTO users (issuer, subject) VALUES ('https://m45e2e.example', :a) RETURNING user_id),"
                    " m AS (INSERT INTO tenant_memberships (user_id, tenant_id, brand_id, actor_id, roles, kind, human, created_by)"
                    " SELECT user_id, :t, :b, :a, :r, :k, true, 'm45e2e' FROM u) SELECT user_id FROM u"),
                    {"t": tenant, "b": brand, "a": actor, "r": roles, "k": "client" if "client_viewer" in roles else "internal"}).scalar_one())

    return add


@pytest.fixture
def own_niche(admin_engine):
    """The shared knowledge that other files of the run left in this niche is away meanwhile. It is approved and may be read by every
    client of the niche, so a left-over text about the same subject would, rightly, be a candidate for this client's subject too."""
    with admin_engine.begin() as c:
        left = list(c.execute(text("UPDATE shared_knowledge_items SET status='quarantined' WHERE status='active' RETURNING item_id")).scalars())
    yield
    with admin_engine.begin() as c:
        c.execute(text("UPDATE shared_knowledge_items SET status='active' WHERE item_id = ANY(:i)"), {"i": left})


@pytest.fixture
def world(db, settings, admin_engine, tmp_path, monkeypatch, own_niche):
    """The people of two clients, and a program that answers them. The clients do not exist yet."""
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        monkeypatch.setenv(k, str(tmp_path / k.lower()))
    monkeypatch.setenv(KEY_REF, "k" * 40)
    w = A.world("m45e2e", 2)
    cid = w.clients[0]
    for name, roles in RELEASERS.items():
        t = secrets.token_urlsafe(32)
        w.tok[name], w.table[t] = t, {"actor_id": f"{name}-{cid}", "roles": roles, "tenant_id": cid, "brand_id": f"{cid}-one", "human": True}
    http = inprocess.build_client(settings, db, w.table)

    def call(who: str, method: str, path: str, body=None, status: int = 200):
        r = http.request(method, f"{API}{path}", headers=w.h(who, idem=True), **({"json": body} if body is not None else {}))
        assert r.status_code == status, (method, path, r.status_code, r.text[:1200])
        return r.json()

    yield SimpleNamespace(w=w, http=http, call=call, cid=cid, b=f"{cid}-one", other=w.clients[1])
    drop_m45_conversions(admin_engine)
    with admin_engine.begin() as c:  # these records cannot be deleted by design; other files of the run count real rows
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("manual_release_decisions", "manual_releases", "publish_records", "whatsapp_send_ledger", "publication_job_events",
                  "publication_jobs"):
            c.execute(text(f"DELETE FROM {t} WHERE tenant_id=:t"), {"t": cid})


@pytest.fixture
def scope(world, told, admin_engine, db, settings):
    """In place of the tests' own client: this one is made by the platform's people through the API, with its knowledge."""
    W, cid, b = world.w, world.cid, world.b

    def make(_tag: str) -> tuple[str, str]:
        for t in W.clients:  # content about trading is regulated: such a client needs a financial reviewer for every approval
            made = world.call("padmin1", "POST", "/platform/clients", {
                "tenant_id": t, "display_name": f"Client {t} (test)", "settings": {"regulated": True},
                "brands": [{"brand_id": f"{t}-{n}", "name": f"{t} brand {n}"} for n in ("one", "two")]}, 201)
            world.call("padmin1", "POST", f"/platform/clients/{t}/status", {
                "status": "active", "reason": "end-to-end check", "expected_version": made["version"]})
        told("CLIENT: created and set active by the Super Admin", **dict(zip(("client", "name", "status"), rows(
            admin_engine, "SELECT tenant_id, display_name, status FROM tenants WHERE tenant_id=:t", t=cid)[0], strict=True)),
             second_client_as_witness=world.other)
        nodes = S.seed(world.http, W)
        A.set_up(world.http, W, cid, nodes, S.FOREX, S.FOREX_BEGINNERS, FACTS)
        told("BRAND: its category was allowed by the Super Admin and its niche chosen by the client",
             brands=[r[0] for r in rows(admin_engine, "SELECT brand_id FROM brands WHERE tenant_id=:t ORDER BY 1", t=cid)],
             niche=S.FOREX_BEGINNERS)
        n = lambda table, more="": rows(admin_engine, f"SELECT count(*) FROM {table} WHERE tenant_id=:t {more}", t=cid)[0][0]  # noqa: E731
        got = {"client_notes_approved_by_a_second_person": n("client_intelligence_items", "AND review_state='approved'"),
               "knowledge_items_of_the_brand": n("memory_items"), "document_parts_approved": n("memory_chunk_reviews", "AND decision='APPROVED'")}
        told("KNOWLEDGE: stored for this client only", **got)
        assert min(got.values()) >= len(FACTS), got
        return cid, b

    yield make
    for prov in (*PROVIDERS, "cloudinary"):
        act.revoke(db, settings, people(cid)["owner"], provider_id=prov, what="ALL", reason="test teardown")


@pytest.fixture
def x(world, told, signed_in, client, monkeypatch, db, settings, admin_engine):  # noqa: F811
    x = paid_client(client, monkeypatch, db, settings, "e2e")
    signed_in(x.tn, {**{f"{k}-{x.tn}": (["publisher"], None if k == "boss" else x.b) for k in (*RELEASERS, "maker", "second", "reader", "approver", "boss")},
                     **{world.w.spec(k)["actor_id"]: (world.w.spec(k)["roles"], world.w.spec(k).get("brand_id")) for k in world.w.tok if k.startswith(x.tn)}})
    x.world, x.told = world, told
    x.item = lambda cid, k="maker": x.call(k, "GET", f"{ITEMS}/{cid}")
    x.run = lambda rid: rows(admin_engine, "SELECT status, objective->>'ai_mode', objective->>'wishes' FROM brain_executions WHERE"
                             " execution_id=CAST(:r AS uuid)", r=rid)[0]
    x.yes = lambda offer: {"paid": {"confirm": True, "max_microcredits": offer["max_microcredits"], "code": x.codes["maker"]}}
    x.sql = lambda q, **kw: rows(admin_engine, q, t=x.tn, **kw)
    return x


def subject_of_a_signal(x, choose) -> tuple[str, str]:
    """What people asked, entered by the editor and approved by another person, chooses the subject. Also the id of that approval."""
    call, b, told = x.world.call, x.b, x.told
    first = choose()
    plain = first["selected"]["topic"]
    # the strict check on calls to trade holds back the words "Risk per trade"; the two other subjects may be entered as noticed
    asked = next(c["topic"] for c in first["candidates"] if c["topic"] in {t for t, _ in FACTS[1:]} - {plain} and not c["excluded"])
    made = call(f"{b}:editor", "POST", "/research/signals", {
        "brand_id": b, "sources": [R.src(), R.src("s-news", category="news")], "signals": [{
            **R.sig("asked"), "kind": "community_question", "topic": asked, "claim": f"{TOPIC}: asked in three classes", "urgency": "high"}]}, 202)
    assert made["approval_id"], made
    waiting = choose()
    assert (waiting["selected"]["topic"], waiting["signals_used"]) == (plain, []), waiting["effect"]  # nobody approved it yet
    aid, ap = made["approval_id"], f"{x.tn}:approver"
    seen = next(a for a in call(ap, "GET", "/approvals")["items"] if a["approval_id"] == aid)
    body = {"decision": "approve", "asset_hash": seen["asset_hash"], "note": "seen at two places"}
    call(f"{b}:editor", "POST", f"/approvals/{aid}/decision", body, 403)  # not by the one who entered it
    call(ap, "POST", f"/approvals/{aid}/decision", body)
    now = choose()
    assert now["selected"]["topic"] == asked and now["effect"]["changed_by_signals"] and now["effect"]["without_signals"] == plain, now["effect"]
    told("SIGNAL: entered by the editor, steers nothing until another person approved it, then it chooses the subject",
         observation=f"{TOPIC}: asked in three classes", subject_before=plain, subject_while_it_waited=waiting["selected"]["topic"],
         subject_after_the_approval=asked, said=now["effect"]["summary"])
    return asked, aid


def decision(it: dict, version: int, **kw) -> dict:
    return {"asset_hash": it["actions"]["asset_hash"], "content_version": it["actions"]["content_version"], "expected_version": version, **kw}


def finished(x, content_id: str, rid: str) -> dict:
    """The worker makes the piece, with the stand-ins."""
    x.work(rid)
    v = x.get_run(rid)
    assert v["run_status"] == "AWAITING_APPROVAL", [(s["key"], s["status"], s.get("reason")) for s in v["stages"]
                                                   if s["status"] not in ("PASS", "NOT_APPLICABLE")]
    return x.item(content_id)


def registered(x, registry: str, subject: str, value: dict) -> None:
    """An entry of the brand's lists: recorded by an editor, approved by another person."""
    call, b = x.world.call, x.b
    e = call(f"{b}:editor", "POST", f"/registries/{registry}/entries", {"subject_key": subject, "action": "RECORD", "value": value}, 201)
    ok = call(f"{b}:approver", "POST", f"/registries/{registry}/entries/{e['entry_id']}/review", {"decision": "approve"}, 201)
    assert ok["status"] == "ACTIVE", ok


def reported(x, kind: str, visit: str, minutes: float) -> dict:
    raw = json.dumps({"event_id": f"e-{uuid.uuid4().hex}", "journey": "course", "visit": visit, "kind": kind, "reverses": None,
                      "occurred_at": (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()}).encode()
    ts = str(int(time.time()))
    r = x.world.http.post(f"{API}/webhooks/conversions/{x.tn}/{x.b}/shop", content=raw,
                          headers={"x-bn-timestamp": ts, "x-bn-signature": signature(raw, ts, "k" * 40)})
    assert r.status_code == 200, r.text
    return r.json()


def released(x, job: str, prop: str, settings, db, admin_engine) -> dict:
    """The release by hand on a server that a test made up: request, review, GO, work order, receipt, by four people."""
    call, b = x.world.call, x.b
    s = build_services(db, replace(settings, env="staging"), whatsapp_transport=MockGatewayTransport(),
                       whatsapp_config=wc.load_whatsapp_config({"BN_ENV": "test"}.get))
    s.release.environ = MR.OPEN_ENV
    x.world.http.app.state.publishing_services = s
    pack = call("poster", "GET", f"/whatsapp/jobs/{job}/package")
    seen = {k: pack[k] for k in ("asset_sha256", "content_sha256")}
    with cleared_build(admin_engine, x.tn, b, [(prop, "whatsapp")]):
        call("poster", "POST", f"/whatsapp/jobs/{job}/release", {"channel_url": CHANNEL, "reason": "the first post"}, 409)
        checked = GD.Destinations(db, transport=Page({PAGE: PAGE_ANSWER}), resolver=public).check_one(x.tn, b, PAGE)
        assert checked["result"] == "healthy", checked  # the post carries the page with its tags; the check is about the page
        x.told("LINK: the release was refused until the page behind the link was checked; a stand-in for the network answered",
               page=PAGE, result=checked["result"])
        no = call("poster", "POST", f"/whatsapp/jobs/{job}/release", {"channel_url": CHANNEL, "reason": "the first post"}, 409)
        assert no["error_code"] == "PAGE_NOT_LOOKED_AT", no
        read = next(l for l in call(f"{b}:editor", "GET", "/guardian/links")["items"] if l["url"] == PAGE)["content"]
        registered(x, "page_look", PAGE, {"looked_on": datetime.now(timezone.utc).date().isoformat(), "page_sha256": read["look_sha256"], "device": "A made up phone",
                                          "notice": "seen", "touch": "easy", "form": "no_form", "thanks": "no_form"})
        x.told("PAGE: refused until a person looked at the page on a phone and another one approved that; the look is made up", refused_with=no["error_code"])
        rid = call("poster", "POST", f"/whatsapp/jobs/{job}/release", {"channel_url": CHANNEL, "reason": "the first post"}, 201)["release_id"]
        call("checker", "POST", f"/whatsapp/releases/{rid}/review", {**seen, **MR.EV, "reason": "reviewed"})
        call("go", "POST", f"/whatsapp/releases/{rid}/go", {**seen, **MR.EV, "reason": "GO for one post"})
        call("poster", "POST", f"/whatsapp/releases/{rid}/place", {**seen, "reason": "posting now"})
        return call("poster", "POST", f"/whatsapp/releases/{rid}/receipt", {
            "placement_url": f"{CHANNEL}/{uuid.uuid4().int % 10**9}", "observed_at": datetime.now(timezone.utc).isoformat(),
            "asset_sha256": seen["asset_sha256"], "note": "test: nothing was posted"})


def test_one_client_from_its_first_record_to_what_it_learned(x, told, settings, db, admin_engine, monkeypatch):  # noqa: PLR0915
    monkeypatch.setenv(GD.ENABLED_ENV, "1")
    monkeypatch.setattr(Page, "certificate_ends_at", datetime.now(timezone.utc) + timedelta(days=60))
    call, b, ed, ap = x.world.call, x.b, f"{x.b}:editor", f"{x.b}:approver"
    registered(x, "destination", PAGE, {"regulated": False, "notice": NOTICE})
    x.allow()

    # ---- an approved signal chooses the subject
    choose = lambda: topic_choice.choose(db, settings, x.world.w.p(ed), x.tn, b, THEME, "whatsapp")  # noqa: E731
    topic, signal = subject_of_a_signal(x, choose)

    # ---- request and first real piece
    rid = x.call("reader", "POST", REQUESTS, {"brand_id": b, "topic": topic, "format": "static", "details": "Please keep it short."}, 201)["request_id"]
    told("REQUEST: written by the client's own person", **dict(zip(("topic", "details", "state"), x.sql(
        "SELECT topic, details, state FROM client_content_requests WHERE tenant_id=:t")[0], strict=True)))
    assert x.sql("SELECT topic FROM client_content_requests WHERE tenant_id=:t") == [(topic,)]
    offer = x.call("maker", "POST", f"{REQUESTS}/{rid}/offer", {})
    cid = x.call("maker", "POST", f"{REQUESTS}/{rid}/accept", x.yes(offer))["content_id"]
    first = cid.removeprefix("pr-")
    it = finished(x, cid, first)
    n1, spent = len(x.fake.seen), x.see()["budgets"][0]["spent_microcredits"]
    assert (x.run(first)[1], it["status"], it["version"]) == ("real", "awaiting_approval", 1) and n1 and spent > 0
    told("PIECE: made with stand-in providers after a person confirmed the highest cost", content=cid, mode=x.run(first)[1],
         wishes_taken_over=x.run(first)[2], orders_to_the_stand_ins=x.fake.calls, spent_is_within_the_confirmed_cost=spent <= offer["max_microcredits"],
         files=len(it["assets"]), knowledge_used=x.sql("SELECT count(DISTINCT item_ref) FROM knowledge_references WHERE tenant_id=:t")[0][0])

    # ---- revision and second real piece
    x.call("approver", "POST", f"{ITEMS}/{cid}/revision", decision(it, 1, feedback="The headline is too long."))
    offer = x.call("maker", "POST", f"{ITEMS}/{cid}/regenerate/offer", {"expected_version": 1})
    second = x.call("maker", "POST", f"{ITEMS}/{cid}/regenerate", {"expected_version": 1, **x.yes(offer)})["production_run_id"]
    it = finished(x, cid, second)
    assert it["version"] == 2 and "The headline is too long." in x.run(second)[2]
    link = it["script"]["measured_link"]
    assert (link["code"], link["page"]) == ("ADDED", PAGE) and f"Read more: {PAGE}?utm_source=whatsapp" in it["script"]["text"], link
    told("REVISION: asked for by the approver, made again for a newly confirmed highest cost", version=it["version"], mode=x.run(second)[1],
         told_to_the_writer=x.run(second)[2].splitlines(), its_own_measured_link=link["text"], paid_runs=x.sql("SELECT count(*) FROM client_paid_runs WHERE tenant_id=:t")[0][0])

    # ---- rights, then approval: a piece whose pictures are not cleared cannot be approved for publication
    assert len(x.fake.seen) > n1
    no = x.call("approver", "POST", f"{ITEMS}/{cid}/approve", decision(x.item(cid, "approver"), 2, for_publication=True), 409)
    assert no["error_code"] == "PASSPORT_CHECKS_FAILED" and not x.sql("SELECT 1 FROM approvals WHERE tenant_id=:t AND decision='GO' AND approval_id::text<>:s", s=signal), no
    sources = [r[0] for r in x.sql("SELECT sha256 FROM media_assets WHERE tenant_id=:t AND NOT synthetic AND source = ANY(:s)", s=sorted(SOURCES))]
    assert sources  # rights are decided on what the piece was made from; the finished file inherits them
    for sha in sources:
        call(ap, "POST", f"/creative/assets/{sha}/rights", {"brand_id": b, "decision": "CLEARED", "uses": ["whatsapp"], "evidence_ref":
             "vault:rights/e2e", "licensor": "the client", "reason": "made for this client"})
    told("RIGHTS: the approval was refused before, now a person cleared what the piece was made from", refused_with=no["error_code"],
         files_cleared=len(sources))
    it = x.item(cid, "approver")
    body = decision(it, 2, for_publication=True)
    no = x.call("approver", "POST", f"{ITEMS}/{cid}/approve", body, 409)
    assert (no["error_code"], no["details"]["checks"]) == ("PASSPORT_CHECKS_OPEN", ["facts"]), no
    told("OPEN POINT: the fixed words of the stand-in writer are not backed by this client's knowledge; the approver has to confirm it by name",
         said=no["message"])
    body["confirmed_checks"] = ["facts"]
    x.call("maker", "POST", f"{ITEMS}/{cid}/approve", body, 403)
    half = x.call("approver", "POST", f"{ITEMS}/{cid}/approve", body)
    assert half["item"]["status"] == "awaiting_approval" and not x.sql("SELECT 1 FROM approvals WHERE tenant_id=:t AND decision='GO' AND approval_id::text<>:s", s=signal), half
    done = call("money", "POST", f"/content/items/{cid}/approve", body)
    aid, kind, go = x.sql("SELECT approval_id::text, approver_kind, decision FROM approvals WHERE tenant_id=:t AND decision='GO' AND approval_id::text<>:s", s=signal)[0]
    assert done["item"]["status"] == "approved" and (kind, go) == ("HUMAN_PUBLICATION", "GO")
    told("APPROVAL: for publication, of exactly this version, by a content approver and a financial reviewer who made no part of it", decision=go, kind=kind,
         signed_by=[r[0] for r in x.sql("SELECT approver_actor_id FROM approval_signoffs WHERE tenant_id=:t AND decision='approve' AND approval_id::text<>:s", s=signal)])

    # ---- publication, prepared and recorded
    prop = x.sql("SELECT DISTINCT property_id FROM brain_executions WHERE tenant_id=:t AND objective->>'ai_mode'='real'")
    assert len(prop) == 1 and prop[0][0]  # a piece of a request has the brand's property; its starter is signed in for the brand only
    account = _wa_account(admin_engine, f"m45e2e-{uuid.uuid4().hex[:8]}", tenant=x.tn, brand=b, prop=prop[0][0])
    job = call("poster", "POST", "/whatsapp/jobs/from-approval", {"approval_id": aid, "account_id": account}, 201)["job_id"]
    pack = call("poster", "GET", f"/whatsapp/jobs/{job}/package")
    shut = call("poster", "GET", f"/whatsapp/jobs/{job}/release")
    assert PAGE in pack["text"] and pack["may_post"] is False
    call("poster", "POST", f"/whatsapp/jobs/{job}/release", {"channel_url": CHANNEL, "reason": "the first post"}, 409)
    told("PUBLICATION PREPARED: a job with exactly the approved words and file; the release is closed on this installation",
         job=job, state=x.sql("SELECT state FROM publication_jobs WHERE tenant_id=:t")[0][0], may_post=pack["may_post"],
         release_closed_because=shut.get("reasons") or shut.get("closed") or [])
    rel = released(x, job, prop[0][0], settings, db, admin_engine)
    state, synthetic = x.sql("SELECT state, synthetic FROM publication_jobs WHERE tenant_id=:t")[0]
    assert (rel["outcome"], state) == ("PUBLISHED", "PUBLISHED")
    told("RELEASE BY HAND, on a made-up staging server: NOBODY POSTED ANYTHING, the link leads nowhere", state=state, outcome=rel["outcome"],
         steps=[r[0] for r in x.sql("SELECT kind FROM manual_release_decisions WHERE tenant_id=:t ORDER BY created_at")])

    # ---- what came back
    registered(x, "consent", "website-visitors", {"basis": "consent banner", "purpose": "measuring results"})
    registered(x, "callback_source", "shop", {"provider": "own-website", "provider_account": f"{x.tn}.example", "destination": PAGE, "key_ref": KEY_REF})
    registered(x, "journey", "course", {"name": "Course page", "job_id": job, "destination": PAGE, "source": "shop", "consent": "website-visitors",
                                        "expires_on": (date.today() + timedelta(days=30)).isoformat()})
    visits = [f"v{uuid.uuid4().hex[:12]}" for _ in range(3)]
    for v in visits:
        assert reported(x, "click", v, 0.0)["counted"]
    assert reported(x, "conversion", visits[0], 0.0)["counted"]
    got = next(t for t in call(ed, "GET", "/conversions")["totals"] if t["how"] == "reported")
    assert (got["clicks"], got["conversions"]) == (3, 1)
    told("CONVERSIONS: signed reports of the client's website (signed by this test)", clicks=got["clicks"], conversions=got["conversions"],
         stored_events=x.sql("SELECT count(*) FROM visit_events WHERE tenant_id=:t")[0][0])

    # ---- report and learning
    last = x.sql("SELECT execution_id::text FROM brain_executions WHERE tenant_id=:t AND result->'state'->>'approval_id'=:a", a=aid)[0][0]
    said = call(ed, "GET", "/conversions/learning")["groups"]
    assert [g["state"] for g in said] == ["too_few"]  # one piece proves nothing, and the rule says so
    now = topic_choice.choose(db, settings, x.world.w.p(ed), x.tn, b, THEME, "whatsapp")
    assert now["selected"], (now["reason"], [(c["topic"], c["excluded"]) for c in now["candidates"]])
    before = now["selected"]["topic"]
    scope_ = {"scope_level": "brand", "tenant_id": x.tn, "brand_id": b}
    pid = call(f"{x.tn}:admin1", "POST", "/learning/proposals", {**scope_, "kind": "strategy", "target_key": "strategy:next-pieces", "payload": {
        "topic_mix": {"risk": 1.0}, "topic_preferences": {"avoid": [before]}, "hook_style": "key_fact"},
        "rationale": f"{got['clicks']} clicks and {got['conversions']} conversion of the piece {cid}, run {last}"}, 201)["proposal_id"]
    for step in ("evaluate", "approve", "activate"):
        call(f"{x.tn}:approver", "POST", f"/learning/proposals/{pid}/{step}", scope_)
    after = topic_choice.choose(db, settings, x.world.w.p(ed), x.tn, b, THEME, "whatsapp")
    assert after["effect"]["changed"] and after["selected"]["topic"] != before and after["effect"]["without_learning"] == before
    status, basis = x.sql("SELECT status, rationale FROM learning_proposals WHERE tenant_id=:t")[0]
    told("LEARNING: the fixed rule says it is too little; a person proposed on their own judgement, another one approved it", rule=said[0]["text"],
         status=status, rationale=basis,
         next_topic_without_it=before, next_topic_with_it=after["selected"]["topic"])

    # ---- nobody else saw or got anything
    other = x.world.other
    assert active_learning.active(db, other, f"{other}-one") is None
    x.world.call(f"{other}-one:editor", "GET", f"/content/items/{cid}", status=404)
    left = {t: rows(admin_engine, f"SELECT count(*) FROM {t} WHERE tenant_id=:t", t=other)[0][0] for t in (
        "client_content_requests", "brain_executions", "approvals", "publication_jobs", "visit_events", "learning_proposals")}
    assert not any(left.values()), left
    b_ = x.see()["budgets"][0]
    assert b_["held_microcredits"] == 0
    told("THE OTHER CLIENT: sees nothing of it and has nothing of it", stored_for_it=left)

"""Mission 46: what somebody limited to one property starts, stops, continues, holds or changes is known to belong to that property. A record
of another property or of none is refused with the reason and stands in the audit chain; nothing changes. People of the whole brand and the
administrator of the client keep all of it. API over a throwaway database; everything is synthetic, nothing is ordered."""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core.authz import OTHER_PROPERTY, WHOLE_BRAND
from brain_nexus.scenarios import inprocess

A = "m46ph"
ONE, S = f"{A}-one", "/sandbox/v1"
MAIN = f"{ONE}-main"
EVERY = ["tenant_admin", "publisher", "brand_editor", "sandbox_approver", "account_owner", "billing_approver", "requester"]
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "admin", "whole", "page", "given")}
TABLE = {
    TOK["padmin"]: {"actor_id": f"{A}-padmin", "roles": ["platform_admin"], "tenant_id": "platform-operator", "human": True},
    TOK["admin"]: {"actor_id": f"{A}-admin", "roles": ["tenant_admin"], "tenant_id": A, "human": True},
    TOK["whole"]: {"actor_id": f"{A}-whole", "roles": EVERY, "tenant_id": A, "brand_id": ONE, "human": True},
    TOK["page"]: {"actor_id": f"{A}-page", "roles": EVERY, "tenant_id": A, "brand_id": ONE, "property_id": MAIN, "human": True},
    # judged by the team list like a session; the account itself is limited to one property
    TOK["given"]: {"actor_id": f"{A}-given", "roles": ["publisher", "brand_editor"], "tenant_id": A, "brand_id": ONE, "property_id": MAIN,
                   "human": True, "rostered": True}}
B = {"brand_id": ONE}
WHY = {**B, "reason": "a synthetic reason"}
X = str(uuid.UUID(int=46))
SHA = "a" * 64


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"{A}-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:700]}"
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m46ph-runs")))
    with inprocess.build_client(settings, db, TABLE) as client:
        cr = ok(client.post(f"{S}/platform/clients", headers=H("padmin"), json={
            "tenant_id": A, "display_name": f"{A} (synthetic)", "max_brands": 4, "max_accounts": 20, "max_automations": 20, "brands": [{"brand_id": ONE, "name": ONE}]}), 201)
        ok(client.post(f"{S}/platform/clients/{A}/status", headers=H("padmin"), json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def second(c):
    return ok(c.post(f"{S}/clients/{A}/brands/{ONE}/properties", headers=H("admin"), json={"name": "Second page", "kind": "branded"}), 201)["property_id"]


@pytest.fixture(scope="module")
def put(admin_engine, c):
    """One row as the program keeps it, without what its writer would do around it."""
    def go(table: str, **row):
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join(f':{k}' for k in row)})"), row)
    return go


def refused(r, prop: str | None) -> None:
    assert (r.status_code, r.json().get("error_code"), r.json().get("message")) == (
        403, "SCOPE_DENIED", WHOLE_BRAND if prop is None else OTHER_PROPERTY), f"{prop}: {r.status_code} {r.text[:400]}"


def let(r) -> None:
    """Whatever is answered, it is not the refusal of somebody limited to one property."""
    assert r.status_code not in (401, 405, 500) and r.json().get("message") not in (WHOLE_BRAND, OTHER_PROPERTY), f"{r.status_code} {r.text[:400]}"


def noted(admin_engine) -> int:
    with admin_engine.connect() as x:
        return x.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type' IN"
                              " ('access.whole_brand_refused', 'access.other_property_refused')"), {"t": A}).scalar_one()


def three(c, admin_engine, second, make, ask, hidden=False) -> None:
    """``make(property)`` one record, ``ask(record, who)`` the request: another property and none are refused, the own one is not.
    ``hidden``: what belongs to another property is not even shown, so the answer is that there is no such record."""
    for prop in (second, None):
        rec, before = make(prop), noted(admin_engine)
        r = ask(rec, "page")
        if hidden and prop == second:
            assert (r.status_code, r.json()["error_code"]) == (404, "NOT_FOUND"), r.text[:300]
        else:
            refused(r, prop)
            assert noted(admin_engine) == before + 1
        let(ask(rec, "whole"))
    let(ask(make(MAIN), "page"))


# ---- runs ------------------------------------------------------------------------------------------------------------
def run(put, prop: str | None, *, kind: str | None = None, status="RUNNING", **more) -> str:
    e = uuid.uuid4()
    objective = {"kind": kind, "pipeline": "whatsapp", "topic": "How bread rises"} if kind else {
        "objective": "How bread rises", "brand_id": ONE, "property_id": prop, "platform": "youtube", "channel_id": "c", "format": "short"}
    put("brain_executions", execution_id=e, tenant_id=A, brand_id=ONE, property_id=prop, actor_id=f"{A}-whole", correlation_id="m46ph",
        idempotency_key=f"m46ph-{e}", request_sha256="0" * 64, temporal_workflow_id=f"central-brain-{e}", spec_workflow_id=None, status=status,
        objective=json.dumps(objective), result=json.dumps(more.get("result", {})))
    return str(e)


@pytest.mark.parametrize("what", ["continue", "end"])
def test_an_unfinished_run_of_another_property_is_neither_continued_nor_ended(c, second, put, admin_engine, what, monkeypatch):
    from brain_nexus.agents.central_brain.service import CentralBrain

    monkeypatch.setattr(CentralBrain, "run", lambda *a, **kw: {})  # nobody works on these rows
    three(c, admin_engine, second, lambda prop: run(put, prop),
          lambda e, who: c.post(f"{S}/executions/workflow/{e}/{what}", headers=H(who), json={"reason": "a synthetic reason"} if what == "end" else None))


def test_the_page_of_a_run_offers_nothing_that_would_be_refused(c, second, put):
    for prop, offered in ((second, False), (None, False), (MAIN, True)):
        g = ok(c.get(f"{S}/executions/workflow/{run(put, prop)}/graph", headers=H("page")))
        assert (g["unfinished"] is not None) is offered, prop


def test_the_choice_for_a_stopped_piece_belongs_to_its_property(c, second, put, admin_engine):
    three(c, admin_engine, second, lambda prop: run(put, prop, kind="production_run_b9c", status="HELD"),
          lambda e, who: c.post(f"{S}/executions/production/{e}/provider-choice", headers=H(who), json={"choice": "wait"}))


def test_the_presenter_of_a_run_is_ordered_for_the_own_property_only(c, second, put, admin_engine):
    three(c, admin_engine, second, lambda prop: run(put, prop, kind="production_run_b9c", status="HELD"),
          lambda e, who: c.post(f"{S}/production/runs/{e}/presenter-video", headers=H(who), json={"provider_id": "mock", "avatar_id": "mock-avatar", "voice_id": "mock-voice"}))


DO_IT = {"objective": "Create an educational WhatsApp message explaining how bread rises.", "brand_id": ONE, "platform": "whatsapp", "channel_id": f"{ONE}-whatsapp"}


def property_of(admin_engine, execution_id: str) -> str | None:
    with admin_engine.connect() as x:
        return x.execute(text("SELECT property_id FROM brain_executions WHERE execution_id=CAST(:e AS uuid)"), {"e": execution_id}).scalar_one()


def test_an_order_without_a_property_is_for_the_own_one(c, second, admin_engine):
    r = c.post(f"{S}/brain/executions", headers=H("page"), json=DO_IT)
    assert r.status_code in (200, 202), r.text[:400]
    assert property_of(admin_engine, r.json()["execution_id"]) == MAIN
    refused(c.post(f"{S}/brain/executions", headers=H("page"), json={**DO_IT, "property_id": second}), second)
    r = c.post(f"{S}/brain/executions", headers=H("whole"), json=DO_IT)
    assert r.status_code in (200, 202) and property_of(admin_engine, r.json()["execution_id"]) is None


def test_a_production_without_a_property_is_for_the_own_one(c, second, admin_engine):
    body = {"brand_id": ONE, "pipeline": "whatsapp", "topic": "How bread rises"}
    r = c.post(f"{S}/production/runs", headers=H("page"), json=body)
    assert r.status_code in (200, 202), r.text[:400]
    assert property_of(admin_engine, r.json()["run_id"]) == MAIN
    refused(c.post(f"{S}/production/runs", headers=H("page"), json={**body, "property_id": second}), second)
    let(c.post(f"{S}/production/runs", headers=H("whole"), json=body))


def test_a_test_of_the_services_is_not_started_for_another_property(c, second):
    refused(c.post(f"{S}/benchmark/runs", headers=H("page"), json={"brand_id": ONE, "stage": "smoke", "property_id": second}), second)


SESSION = {**B, "question": "Which subject comes first this month?", "trigger": "complex_content", "perspectives": ["editorial"],
           "options": [{"title": "Yeast", "summary": "How bread rises"}], "outcome_criteria": ["somebody bakes"]}


def test_a_run_about_the_whole_brand_is_started_by_people_of_the_whole_brand():
    """Every structured request goes through the same door: the ones that make something for a property get it, the others are refused."""
    from brain_nexus.agents.central_brain import context as cx
    from brain_nexus.agents.central_brain.contracts import ObjectiveRequest
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope

    page = Principal(actor_id="p", roles=frozenset(EVERY), scope=Scope(tenant_id=A, brand_id=ONE, property_id=MAIN), human=True)
    whole = Principal(actor_id="w", roles=frozenset(EVERY), scope=Scope(tenant_id=A, brand_id=ONE, property_id=None), human=True)
    plain = ObjectiveRequest(objective="How bread rises", brand_id=ONE, platform="whatsapp", channel_id="c")
    known = {"calendar_entry_id", "portfolio", "schedule", "policy_change", "context_handoff", "manual_evidence", "prompt_optimization",
             "credential_lifecycle", "agent_factory", "think_tank", "onboarding", "cockpit", "failure_recovery", "standard_pipeline", "article",
             "usage_metering", "credit_ledger", "analytics", "research", "guardian", "b6f"}
    assert cx._STRUCTURED == known  # a new kind of request is looked at before somebody of one property can start it
    for k in sorted(known):
        req = plain.model_copy(update={k: object()})
        assert cx.for_person(whole, req) is req
        if k in {"calendar_entry_id", "portfolio", "schedule", "standard_pipeline", "article", "research", "analytics"}:
            assert cx.for_person(page, req).property_id == MAIN
        else:
            with pytest.raises(cx.ContextScopeError) as e:
                cx.for_person(page, req)
            assert (e.value.code, e.value.message) == ("SCOPE_DENIED", WHOLE_BRAND), k


def test_a_session_of_the_think_tank_is_for_the_whole_brand(c):
    refused(c.post(f"{S}/think-tank/sessions", headers=H("page"), json=SESSION), None)
    let(c.post(f"{S}/think-tank/sessions", headers=H("whole"), json=SESSION))


def test_the_repair_of_a_failed_run_belongs_to_the_property_of_that_run(c, second, put, admin_engine):
    three(c, admin_engine, second, lambda prop: run(put, prop, status="FAILED"),
          lambda e, who: c.post(f"{S}/recovery/events", headers=H(who), json={**B, "subject_execution_id": e, "trigger": "timeout"}))


# ---- grants ----------------------------------------------------------------------------------------------------------
def test_no_grant_goes_beyond_the_property_of_the_account(c, second, put, admin_engine):
    at = f"{S}/clients/{A}/team"
    put("tenant_memberships", user_id=uuid.uuid4(), tenant_id=A, brand_id=ONE, property_id=MAIN, actor_id=f"{A}-given",
        roles=["publisher", "brand_editor"], kind="internal", human=True, active=True, created_by="test")
    m = ok(c.post(at, headers=H("admin"), json={"actor_id": f"{A}-given", "display_name": "Given", "roles": ["publisher", "brand_editor"], "choose_access": True}), 201)

    def give(version: int, *grants):
        return ok(c.put(f"{at}/{A}-given/access", headers=H("admin"), json={"expected_version": version, "reason": "agreed with the client",
                                                                           "grants": [{"brand_id": ONE, **g} for g in grants]}))

    got = give(m["version"], {"role": "full"})
    assert got["only_property"]["property_id"] == MAIN and got["whole_client"] is False  # the page says so
    take = {"reason": "a synthetic reason"}
    refused(c.post(f"{S}/automations/takeovers/{ONE}/take", headers=H("given"), json=take), None)
    refused(c.post(f"{S}/executions/workflow/{run(put, second)}/end", headers=H("given"), json=take), second)
    let(c.post(f"{S}/executions/workflow/{run(put, MAIN)}/end", headers=H("given"), json=take))
    give(got["version"], {"role": "viewer", "property_id": second})
    r = c.get(f"{S}/content/items", headers=H("given"))
    assert (r.status_code, r.json()["error_code"]) == (403, "ACCESS_NONE"), r.text[:300]


# ---- what ended after it went out ------------------------------------------------------------------------------------
@pytest.mark.parametrize("what", ["report", "confirm"])
def test_an_ended_right_is_settled_by_people_of_the_property(c, second, put, admin_engine, what):
    def make(prop: str | None) -> str:
        j, e, i = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        h = hashlib.sha256(j.bytes).hexdigest()
        put("publication_jobs", job_id=j, tenant_id=A, brand_id=ONE, property_id=prop, platform="youtube", account_id="none", idempotency_key=f"m46ph-{j}",
            billable_key=h, request_sha256=h, asset_sha256=h, content_version=1, format="short_video", content="{}", state="CANCELLED", automated=False, created_by="test")
        put("guardian_endings", ending_id=e, tenant_id=A, brand_id=ONE, kind="right", ref=str(e), subject=h, why="expired", ended_at=datetime.now(timezone.utc))
        put("guardian_end_items", item_id=i, tenant_id=A, brand_id=ONE, ending_id=e, job_id=j, platform="youtube", todo="find_out", state="open")
        return str(i)

    body = {"tenant_id": A} if what == "confirm" else {"tenant_id": A, "outcome": "never_public", "note": "it never went out", "observed_at": datetime.now(timezone.utc).isoformat()}
    three(c, admin_engine, second, make, lambda i, who: c.post(f"{S}/guardian/endings/{i}/{what}", headers=H(who), json=body))


# ---- one piece -------------------------------------------------------------------------------------------------------
PIECE = {
    "correct it": ("corrections", {"kind": "wrong_fact", "remedy": "withdraw", "what_is_wrong": "a synthetic mistake"}),
    "judge it": ("feedback", {"version": 1, "piece_sha256": SHA, "verdict": "do_not_use"}),
    "record what it is": ("passport", {"passport_sha256": SHA}),
    "relate it": ("related", {"to_content": f"pr-{X}", "kind": "background", "reason": "a synthetic reason"}),
    "propose what is related": ("related/propose", None),
    "make it for a place": ("native", {"platform": "youtube", "format": "short_video"}),
    "translate it": ("derived/translation", {"language": "hi", "words": {"a": "b"}, "translator": "Asha Rao"}),
    "cut it": ("derived/short", {}),
}


@pytest.mark.parametrize("name", PIECE)
def test_a_piece_of_another_property_or_of_none_is_not_changed(c, second, put, admin_engine, name):
    path, body = PIECE[name]
    three(c, admin_engine, second, lambda prop: run(put, prop, kind="production_run_b9c", status="HELD"),
          lambda e, who: c.post(f"{S}/content/items/pr-{e}/{path}", headers=H(who), json=body), hidden=True)


def test_a_piece_of_no_property_stays_readable_and_says_why_it_is_closed(c, put):
    e = run(put, None, kind="production_run_b9c", status="HELD")
    ok(c.get(f"{S}/content/items/pr-{e}", headers=H("page")))
    got = ok(c.get(f"{S}/content/corrections", headers=H("page"), params={"content_id": f"pr-{e}"}))
    assert got["can_open"] is False and got["why_not"] == WHOLE_BRAND
    assert ok(c.get(f"{S}/content/corrections", headers=H("whole"), params={"content_id": f"pr-{e}"}))["can_open"] is True


@pytest.fixture(scope="module")
def signed_in(put):
    """The two people have an account of their own, as ratings want it."""
    for who, prop in (("page", MAIN), ("whole", None)):
        put("tenant_memberships", user_id=uuid.uuid4(), tenant_id=A, brand_id=ONE, property_id=prop, actor_id=f"{A}-{who}", roles=["brand_editor"],
            kind="internal", human=True, active=True, created_by="test")


@pytest.mark.parametrize("what", ["ratings", "examples"])
def test_a_finished_piece_is_judged_by_people_of_its_property(c, second, put, admin_engine, signed_in, what):
    said = {"piece_sha256": SHA, "scores": {"clear": 5}, "promise_kept": True, "use_it": True} if what == "ratings" else {"label": "good", "why": "it is easy to follow"}
    done = {"state": {"approval_id": X, "package": {"files": [{"asset_sha256": "b" * 64, "role": "static", "mime_type": "image/png"}]}}}
    three(c, admin_engine, second, lambda prop: run(put, prop, kind="production_run_b9c", status="AWAITING_APPROVAL", result=done),
          lambda e, who: c.post(f"{S}/quality/{what}", headers=H(who), json={**B, "content_id": f"pr-{e}", **said}))


# ---- files and the work on them --------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def file(put):
    def make(prop: str | None, *, named=True) -> str:
        i, s = uuid.uuid4(), secrets.token_hex(32)
        put("media_assets", asset_id=i, tenant_id=A, brand_id=ONE, sha256=s, backend="local", storage_key=s, byte_size=10, source="manual_upload",
            license_status="PENDING", synthetic=False, provenance=json.dumps({"source": "manual_upload", "synthetic": False, "derived_from": []}),
            rights_status="BLOCKED", retention_days=365, expires_at=datetime.now(timezone.utc) + timedelta(days=365), registered_by="test", registered_human=True)
        if named:
            put("media_asset_scopes", asset_id=i, tenant_id=A, brand_id=ONE, property_id=prop, basis="person", named_by="test")
        return s
    return make


FILES = {
    "hold it": ("media/library/assets/{s}/hold", lambda s: {**WHY, "action": "PLACE"}),
    "remove it for good": ("media/library/assets/{s}/purge", lambda s: {**WHY, "confirm": s[:12]}),
    "keep it": ("media/library/assets/{s}/reusable", lambda s: B),
    "send it again": ("media/library/assets/{s}/retry-upload", lambda s: B),
    "name it": ("media/library/assets/{s}/made-for", lambda s: {**B, "property_id": MAIN}),
    "put it away": ("creative/assets/{s}/lifecycle", lambda s: {**WHY, "action": "soft_delete"}),
    "decide its rights": ("creative/assets/{s}/rights", lambda s: {**WHY, "decision": "RESTRICTED"}),
}


@pytest.mark.parametrize("name", FILES)
def test_a_file_of_another_property_or_of_the_brand_is_not_touched(c, second, file, admin_engine, name):
    path, body = FILES[name]
    three(c, admin_engine, second, file, lambda s, who: c.post(f"{S}/{path.replace('{s}', s)}", headers=H(who), json=body(s)))
    refused(c.post(f"{S}/{path.replace('{s}', s := file(None, named=False))}", headers=H("page"), json=body(s)), None)  # nobody said whose it is


def job_row(put, table: str, prop: str | None, by: str) -> str:
    e, j = run(put, prop, kind="production_run_b9c", status="HELD"), uuid.uuid4()
    head = {"job_id": j, "tenant_id": A, "brand_id": ONE, "idempotency_key": f"m46ph-{j}", "attempt": 1, "correlation_id": f"prod-{e[:8]}", "created_by": by}
    if table == "video_jobs":
        put(table, **head, provider_id="mock", state="HELD", task_id="clip", run_id=f"prod-{e[:8]}", spec_sha256=SHA, script_sha256=SHA, script_chars=9, avatar_id="look",
            voice_id="voice", settings="{}", bound_seconds=5, synthetic=True)
    else:
        put(table, **head, job_type="media_validation", request_sha256=SHA, state="CANCELLED", workflow_id=f"media-{j}", params="{}", error_code="CANCELLED",
            finished_at=datetime.now(timezone.utc))
    return str(j)


@pytest.mark.parametrize(("table", "path"), [("video_jobs", "creative/video/presenter/jobs"), ("media_jobs", "media/jobs")])
def test_the_making_of_a_file_is_stopped_by_people_of_its_property(c, second, put, admin_engine, table, path):
    def ask(j, who):
        return c.post(f"{S}/{path}/{j}/cancel", headers=H(who), json=B)

    three(c, admin_engine, second, lambda prop: job_row(put, table, prop, f"{A}-whole"), ask)
    let(ask(job_row(put, table, None, f"{A}-page"), "page"))  # what they ordered themselves


# ---- knowledge ------------------------------------------------------------------------------------------------------
def entry(put, prop: str | None) -> str:
    i = uuid.uuid4()
    put("memory_items", item_id=i, tenant_id=A, brand_id=ONE, property_id=prop, content="Bread rises because of yeast.", embedding=str([0.1] * 8), trust="trusted",
        kind="knowledge", title="Yeast", source_ref="test", version=1, status="active", tags=[], content_sha256=secrets.token_hex(32), created_by="test")
    return str(i)


def test_an_entry_of_the_brand_is_neither_withdrawn_nor_replaced(c, second, put, admin_engine):
    three(c, admin_engine, second, lambda prop: entry(put, prop),
          lambda i, who: c.post(f"{S}/knowledge/items/{i}/withdraw", headers=H(who), json=WHY))
    three(c, admin_engine, second, lambda prop: entry(put, prop), lambda i, who: c.post(f"{S}/knowledge/items", headers=H(who), json={
        **B, "kind": "knowledge", "title": "Yeast again", "content": f"Bread rises because of yeast {uuid.uuid4()}.", "source_ref": "test", "replaces": i}))


def test_a_document_of_somebody_of_one_property_is_for_that_property(c, admin_engine):
    said = {**B, "title": "Yeast and time", "source_ref": "test"}
    for who, prop in (("page", MAIN), ("whole", None)):
        got = ok(c.post(f"{S}/knowledge/documents", headers=H(who), json={**said, "content": f"Dough needs warmth and time to rise well. {uuid.uuid4()}"}), 201)
        with admin_engine.connect() as x:
            assert set(x.execute(text("SELECT property_id FROM memory_chunks WHERE chunk_id::text = ANY(:i)"), {"i": got["chunk_ids"]}).scalars()) == {prop}


def test_a_text_that_waits_is_judged_by_people_of_its_property(c, second, put, admin_engine):
    def make(prop):
        i = uuid.uuid4()
        put("memory_chunks", chunk_id=i, tenant_id=A, brand_id=ONE, property_id=prop, document_sha256=SHA, chunk_index=0, content="Yeast needs warmth.",
            content_sha256=secrets.token_hex(32), normalized_sha256=secrets.token_hex(32), source_kind="brand_document", source_ref="test", actor_id="somebody",
            origin="human", approval_state="PENDING", trust="untrusted", domain="brand", synthetic=True)
        return str(i)

    three(c, admin_engine, second, make, lambda i, who: c.post(f"{S}/knowledge/chunks/{i}/review", headers=H(who), json={**B, "decision": "APPROVED", "note": "read it"}))


# ---- what holds for the whole brand or the whole client --------------------------------------------------------------
LATER = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
CONTROLS = {
    "stop the test of the services": ("staging-eval/shutdown", {"reason": "a synthetic reason"}),
    "go on with it": ("staging-eval/resume", {"reason": "a synthetic reason"}),
    "take its permission back": ("staging-eval/authorizations/revoke", {"reason": "a synthetic reason"}),
    "permit it": ("staging-eval/authorizations", {"allowed_models": ["synthetic-model"], "expires_at": LATER, "evidence_ref": "synthetic-ref"}),
    "correct its count": ("staging-eval/corrections", {"corrects_seq": 999999, "cost_microcredits": 0, "reason": "a synthetic reason", "evidence_ref": "synthetic-ref"}),
    "collect from a source": (f"intelligence/sources/{X}/collect?brand_id={ONE}", {}),
    "judge a brief": (f"intelligence/briefs/{X}/review?brand_id={ONE}", {"decision": "reviewed", "note": "read"}),
    "write a brief": (f"intelligence/briefs/generate?brand_id={ONE}", {"title": "This week"}),
    "work out what is new": (f"intelligence/analysis/run?brand_id={ONE}", {}),
    "watch a competitor": (f"intelligence/competitors?brand_id={ONE}", {"name": "Synthetic rival"}),
    "decide about a claim": (f"claims/{X}/decision", {**B, "decision": "supported", "note": "read it"}),
    "give back what was withdrawn": (f"withdrawals/{X}/release", WHY),
    "put a draft of an instruction away": (f"prompts/drafts/{X}/set-aside", WHY),
    "test a draft of an instruction": (f"prompts/drafts/{X}/test", {**B, "topic": "How bread rises"}),
    "send a draft of an instruction": (f"prompts/drafts/{X}/send", B),
    "ask about an instruction": (f"prompts/versions/{X}/specialist", B),
    "bring finished files in": ("media/library/uploads/run", B),
    "enter files that were found": ("media/library/register-found", B),
    "look after all presenter jobs": ("creative/video/presenter/jobs/reconcile", B),
}


@pytest.mark.parametrize("name", CONTROLS)
def test_what_holds_for_the_whole_brand_is_not_for_somebody_of_one_property(c, admin_engine, name):
    path, body = CONTROLS[name]
    before = noted(admin_engine)
    refused(c.post(f"{S}/{path}", headers=H("page"), json=body), None)
    assert noted(admin_engine) == before + 1
    let(c.post(f"{S}/{path}", headers=H("whole"), json=body))
    assert noted(admin_engine) == before + 1


def test_somebody_of_one_property_may_propose_and_the_whole_brand_decides(c):
    of = {"scope_level": "brand", "tenant_id": A, "brand_id": ONE}
    made = ok(c.post(f"{S}/learning/proposals", headers=H("page"), json={**of, "kind": "strategy", "target_key": "strategy:tone", "payload": {
        "topic_mix": {"bread": 1.0}, "hook_style": "key_fact"}, "rationale": "a synthetic reason"}), 201)["proposal_id"]
    for step in ("approve", "activate", "reject", "rollback"):
        refused(c.post(f"{S}/learning/proposals/{made}/{step}", headers=H("page"), json={**of, "reason": "a synthetic reason"}), None)
    let(c.post(f"{S}/learning/proposals/{made}/reject", headers=H("whole"), json={**of, "reason": "a synthetic reason"}))


# ---- the emergency stop ---------------------------------------------------------------------------------------------
def test_the_emergency_stop_stays_with_the_brand_the_client_and_the_platform(c):
    at, why = f"{S}/automations/takeovers/{ONE}", {"reason": "a synthetic reason"}
    for who in ("whole", "admin"):
        t = ok(c.post(f"{at}/take", headers=H(who), json=why))
        assert t["active"]
        assert ok(c.post(f"{at}/release", headers=H(who), json={"expected_fence": t["fence"]}))["active"] is False
    for level in ({"level": "brand", "tenant_id": A, "brand_id": ONE, "confirm": ONE}, {"level": "tenant", "tenant_id": A, "confirm": A}):
        made = ok(c.post(f"{S}/work/stops", headers=H("padmin"), json={**level, **why}), 201)
        ok(c.post(f"{S}/work/stops/{made['pause_id']}/end", headers=H("padmin"), json=why))

"""Mission 44: origin and release over the API and in the publish gate (DB-backed; ``./dev.sh test backend``).

One client has a mock production (a test fixture); its second brand has the same kind of production whose stored files are
rewritten as a real provider would leave them (provider and request recorded), so the rules can be tried without any
provider call. A second client sees neither.
"""

from __future__ import annotations

import json
import secrets
import uuid
from dataclasses import replace
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.media import media_status as ms
from brain_nexus.core.contracts import Decision, PublishRequest, Route, Scope
from brain_nexus.publishing.gate import PublishGate
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.m44_support import drop_file_leftovers, drop_m44_rows

FIX, REAL, DRAFT, OTHER = "brand-m44s-fix", "brand-m44s-real", "brand-m44s-draft", "brand-m44s-other"
MAKER = ["publisher", "brand_editor"]
_SPECS: dict[str, dict] = {
    "fix": {"actor_id": "m44s-fix", "roles": MAKER, "tenant_id": T1, "brand_id": FIX},
    "real": {"actor_id": "m44s-real", "roles": MAKER, "tenant_id": T1, "brand_id": REAL},
    "draft": {"actor_id": "m44s-draft", "roles": MAKER, "tenant_id": T1, "brand_id": DRAFT},
    "other": {"actor_id": "m44s-other", "roles": MAKER, "tenant_id": T2, "brand_id": OTHER},
    "boss": {"actor_id": "m44s-boss", "roles": ["tenant_admin", *MAKER], "tenant_id": T1},
    "token": {"actor_id": "m44s-token", "roles": ["sandbox_approver"], "tenant_id": T1},
    "person": {"actor_id": "m44s-person", "roles": ["sandbox_approver"], "tenant_id": T1},
    "money": {"actor_id": "m44s-money", "roles": ["financial_reviewer"], "tenant_id": T1},
    "viewer": {"actor_id": "m44s-viewer", "roles": ["client_viewer"], "tenant_id": T1},
}
TOK = {k: secrets.token_urlsafe(32) for k in _SPECS}


class Accounts(DevTokenAuthenticator):
    """The person and the financial reviewer sign in with an account of their own; every other caller holds a shared access token."""

    def authenticate(self, authorization):
        p = super().authenticate(authorization)
        return replace(p, user_id=str(uuid.uuid5(uuid.NAMESPACE_DNS, p.actor_id))) if p.actor_id in ("m44s-person", "m44s-money") else p


def call(c, who, path, code=200, method="get", body=None, **params):
    h = {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": uuid.uuid4().hex}
    r = c.request(method, f"/sandbox/v1/{path}", headers=h, params=params, json=body)
    assert r.status_code == code, (path, r.status_code, r.text[:700])
    return r


@pytest.fixture(scope="module")
def env(db, settings, tmp_path_factory):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app

    mp = pytest.MonkeyPatch()
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        mp.setenv(k, str(tmp_path_factory.mktemp("m44s")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m44s-cfg") / "absent.json"))
    for t, b in ((T1, FIX), (T1, REAL), (T1, DRAFT), (T2, OTHER)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=b.replace("brand", "prop"))
    table = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in _SPECS.items()}
    with TestClient(create_app(settings=settings, db=db, authn=Accounts(table))) as c:
        yield c
    mp.undo()


def produce(env, who, brand):
    r = env.post("/sandbox/v1/production/runs", headers={
        "Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": uuid.uuid4().hex}, json={
        "brand_id": brand, "property_id": brand.replace("brand", "prop"), "pipeline": "whatsapp",
        "planned_date": (date.today() + timedelta(days=311)).isoformat()})
    assert r.status_code == 202 and r.json()["run_status"] == "AWAITING_APPROVAL", r.text[:800]
    return r.json()["run_id"]


def files_of(c, run) -> list[str]:
    return [r[0] for r in c.execute(text(
        "SELECT DISTINCT x->>'asset_sha256' FROM brain_executions, jsonb_path_query(result, '$.stages[*].media[*]') x"
        " WHERE execution_id = :r AND x->>'asset_sha256' IS NOT NULL"), {"r": run})]


def says(c, run, origin):
    """What the run's own design record says its finished files are."""
    c.execute(text(
        "UPDATE brain_executions SET result = jsonb_set(result, '{stages}', (SELECT jsonb_agg(CASE WHEN s ? 'evidence'"
        " AND n = 1 THEN jsonb_set(s, '{evidence,design}', jsonb_build_object('media_origin', CAST(:o AS text)))"
        " ELSE s #- '{evidence,design,media_origin}' END ORDER BY n) FROM jsonb_array_elements(result->'stages')"
        " WITH ORDINALITY x(s, n))) WHERE execution_id = :r"), {"r": run, "o": origin})


def store(engine, run, brand, *, tenant=T1, provenance=None, synthetic=False, source="provider_generated", only=None,
          role="provider_artwork_image"):
    """Write the run's files as a provider would leave them."""
    prov = {"source": source, "provider_id": "openai", "request_id": "req-1"} if provenance is None else provenance
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        shas = only or files_of(c, run)
        if not synthetic and not only:
            says(c, run, "REAL_AI_GENERATED")
        assert shas
        for sha in shas:
            c.execute(text("DELETE FROM media_assets WHERE tenant_id=:t AND brand_id=:b AND sha256=:s"),
                      {"t": tenant, "b": brand, "s": sha})
            c.execute(text(
                "INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, mime_type, byte_size,"
                " label, source, license_status, synthetic, asset_role, provenance, rights_status, retention_days, expires_at,"
                " registered_by, registered_human, created_at) VALUES (:i, :t, :b, :s, 'local', :s, 'image/png', 10, 'm44s file',"
                " :src, :lic, :syn, :role, CAST(:p AS jsonb), 'BLOCKED', 30, now() + interval '30 days',"
                " 'x', true, now() - interval '1 minute')"),
                {"i": uuid.uuid4(), "t": tenant, "b": brand, "s": sha, "src": source, "syn": synthetic, "role": role,
                 "lic": "SYNTHETIC" if synthetic else "PENDING", "p": json.dumps(prov)})
        drop_file_leftovers(c)  # the rights decisions about the files that stood there before
        # the index of the Content Command Center is told by the run's own record
        c.execute(text("INSERT INTO content_index_dirty (tenant_id, kind, ref) VALUES (:t, 'run', :r)"), {"t": tenant, "r": run})
    return shas


@pytest.fixture(scope="module")
def runs(env, admin_engine):
    out = {"fix": produce(env, "fix", FIX), "real": produce(env, "real", REAL), "draft": produce(env, "draft", DRAFT),
           "other": produce(env, "other", OTHER)}
    with admin_engine.begin() as c:
        out["shas"] = files_of(c, out["fix"])
    yield out
    drop_m44_rows(admin_engine)


def status_of(env, who, run, **q):
    return call(env, who, f"content/items/pr-{run}", **q).json()["media_status"]


def real_words(engine, run):
    """The practice run gets words of its own, as a run leaves them that a real provider wrote; its approval names them."""
    from brain_nexus.agents.central_brain.production_script import piece_sha
    from brain_nexus.tests.m45_content_support import words

    script = words("Position size in three steps")
    sha = piece_sha(script["sha256"], [])
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(
            "UPDATE brain_executions SET result = jsonb_set(jsonb_set(jsonb_set(result, '{state,script}', CAST(:s AS jsonb)),"
            " '{state,payload_sha256}', to_jsonb(CAST(:h AS text))), '{stages}',"
            " (SELECT jsonb_agg(CASE WHEN s->>'key' = 'script_generation' THEN s || '{\"provenance\": {\"kind\": \"real\"}}' ELSE s END"
            " ORDER BY n) FROM jsonb_array_elements(result->'stages') WITH ORDINALITY x(s, n))) WHERE execution_id = :r"),
            {"s": json.dumps(script), "h": sha, "r": run})
        c.execute(text("UPDATE approvals SET asset_sha256 = :h WHERE approval_id::text = (SELECT result#>>'{state,approval_id}'"
                       " FROM brain_executions WHERE execution_id = :r)"), {"h": sha, "r": run})


def clear_rights(env, who, brand, shas):
    """A person who did not make the files decides about their rights, over the same route as the page."""
    for sha in shas:
        call(env, who, f"creative/assets/{sha}/rights", 200, "post", {
            "brand_id": brand, "decision": "CLEARED", "uses": ["whatsapp"], "evidence_ref": "vault:rights/m44s", "licensor": "the client",
            "reason": "own picture"})


def decision(env, who, run, code=200, publication=False, confirm=()):
    d = call(env, "boss", f"content/items/pr-{run}").json()
    ap = d["approval"]
    return call(env, who, f"approvals/{ap['approval_id']}/decision", code, "post",
                {"decision": "approve", "asset_hash": ap["asset_hash"], "for_publication": publication,
                 "confirmed_checks": list(confirm)}).json(), ap["approval_id"]


def test_a_mock_production_is_a_test_fixture_everywhere(env, runs):
    s = status_of(env, "fix", runs["fix"])
    assert (s["origin"], s["release"], s["code"]) == ("TEST_FIXTURE", "NOT_APPROVED", ms.FIXTURE)
    d = call(env, "viewer", f"content/items/pr-{runs['fix']}").json()
    assert d["assets"] and {a["media_status"]["origin"] for a in d["assets"]} == {"TEST_FIXTURE"}
    g = call(env, "fix", f"executions/production/{runs['fix']}/graph").json()
    assert g["media_status"]["origin"] == "TEST_FIXTURE"
    row = next(i for i in call(env, "fix", "approvals", limit=100).json()["items"]
               if (i["about"] or {}).get("content_id") == f"pr-{runs['fix']}")
    assert row["about"]["media_status"]["code"] == ms.FIXTURE
    entries = [e for e in call(env, "fix", "calendar/entries").json()["items"] if e["media_status"]]
    assert entries and {e["media_status"]["origin"] for e in entries} == {"TEST_FIXTURE"}
    one = call(env, "fix", f"calendar/entries/{entries[0]['entry_id']}").json()["entry"]
    assert one["media_status"] == entries[0]["media_status"]


def test_a_test_fixture_is_refused_for_publication_and_still_rehearses(env, runs):
    got, aid = decision(env, "person", runs["fix"], 409, True)
    assert got["error_code"] == ms.FIXTURE and "test fixture" in got["message"].lower()
    got, _ = decision(env, "token", runs["fix"])
    assert (got["decision"], got["approver_kind"]) == ("GO", "SANDBOX_SYNTHETIC")
    s = status_of(env, "fix", runs["fix"])
    assert s["release"] == "NOT_APPROVED" and s["rehearsed"] is True and s["code"] == ms.FIXTURE
    runs["fix_approval"] = aid


@pytest.mark.parametrize("prov,kw,origin", [
    ({"provider_id": "openai"}, {}, "UNKNOWN"), ({"request_id": "r"}, {}, "UNKNOWN"),
    ({"provider_id": "mock-image", "request_id": "r"}, {}, "TEST_FIXTURE"),
    ({"provider_id": "openai", "request_id": "r"}, {"synthetic": True}, "TEST_FIXTURE"),
    ({"derived_from": ["ab" * 32]}, {"source": "sandbox_rendered"}, "UNKNOWN"),
    ({"derived_from": ["ref:script:1"]}, {"source": "sandbox_rendered"}, "OWN_RENDER"),
    ({}, {"source": "manual_upload"}, "UPLOADED"),
    ({"provider_id": "openai", "request_id": "r"}, {}, "REAL_AI_GENERATED")])
def test_the_origin_comes_from_the_stored_records(env, runs, admin_engine, prov, kw, origin):
    store(admin_engine, runs["real"], REAL, provenance=prov, **kw)
    assert status_of(env, "real", runs["real"])["origin"] == origin


def test_one_stand_in_part_makes_the_whole_piece_a_fixture(env, runs, admin_engine):
    shas = store(admin_engine, runs["real"], REAL)
    part = "cd" * 32
    store(admin_engine, runs["real"], REAL, only=[part], synthetic=True, source="synthetic", provenance={})
    store(admin_engine, runs["real"], REAL, only=shas[:1], source="sandbox_rendered", provenance={"derived_from": [part]})
    assert status_of(env, "real", runs["real"])["origin"] == "TEST_FIXTURE"
    store(admin_engine, runs["real"], REAL, only=[part])
    assert status_of(env, "real", runs["real"])["origin"] == "REAL_AI_GENERATED"


@pytest.mark.parametrize("role,prov,origin", [
    ("layer:chart", {}, "REAL_AI_GENERATED"), ("layer:typography", {}, "REAL_AI_GENERATED"),
    ("layer:artwork", {}, "TEST_FIXTURE"), ("video", {}, "TEST_FIXTURE"),
    ("layer:chart", {"provider_id": "mock-image"}, "TEST_FIXTURE")])
def test_a_drawn_layer_a_test_render_made_first_does_not_make_a_real_piece_a_fixture(env, runs, admin_engine, role, prov, origin):
    shas = store(admin_engine, runs["real"], REAL)
    part, real = "ce" * 32, "cf" * 32
    store(admin_engine, runs["real"], REAL, only=[part], synthetic=True, source="synthetic", provenance=prov, role=role)
    store(admin_engine, runs["real"], REAL, only=[real])
    store(admin_engine, runs["real"], REAL, only=shas[:1], source="sandbox_rendered", provenance={"derived_from": [part, real]})
    assert status_of(env, "real", runs["real"])["origin"] == origin
    store(admin_engine, runs["real"], REAL, only=[part])  # no fixture stays behind


def test_a_run_that_calls_itself_a_fixture_is_one_and_its_word_never_makes_a_file_real(env, runs, admin_engine):
    store(admin_engine, runs["real"], REAL)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        ask = lambda: ms.of_approval(c, T1, REAL, c.execute(text(  # noqa: E731
            "SELECT result->'state'->>'approval_id' FROM brain_executions WHERE execution_id = :r"),
            {"r": runs["real"]}).scalar())
        assert ask()["origin"] == "REAL_AI_GENERATED"
        says(c, runs["real"], "TEST_FIXTURE")
        s = ask()
        assert (s["origin"], s["release"], s["code"]) == ("TEST_FIXTURE", "NOT_APPROVED", ms.FIXTURE)
    store(admin_engine, runs["real"], REAL, provenance={"provider_id": "mock"}, synthetic=True, source="synthetic")
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        says(c, runs["real"], "REAL_AI_GENERATED")
        assert ask()["origin"] == "TEST_FIXTURE"
    store(admin_engine, runs["real"], REAL)


def test_an_internal_test_clients_real_output_is_a_development_test(env, runs, admin_engine):
    store(admin_engine, runs["real"], REAL)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO internal_test_clients (tenant_id, marked_by) VALUES (:t, 'm44s') ON CONFLICT DO NOTHING"),
                  {"t": T1})
    try:
        s = status_of(env, "real", runs["real"])
        assert (s["origin"], s["development_test"], s["code"]) == ("REAL_AI_GENERATED", True, ms.TEST)
        assert decision(env, "person", runs["real"], 409, True)[0]["error_code"] == ms.TEST
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM internal_test_clients WHERE tenant_id=:t AND marked_by='m44s'"), {"t": T1})


def test_draft_wording_is_refused(env, runs, admin_engine):
    store(admin_engine, runs["draft"], DRAFT)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE brain_executions SET result = jsonb_set(result, '{state,draft_wording}', '[\"hi disclaimer\"]')"
                       " WHERE execution_id = :r"), {"r": runs["draft"]})
    assert status_of(env, "draft", runs["draft"])["code"] == ms.DRAFT
    assert decision(env, "person", runs["draft"], 409, True)[0]["error_code"] == ms.DRAFT


def publish(gate, brand, sha, approval, key):
    """A live attempt. The evidence is well formed, so the question about the piece itself is what decides."""
    from brain_nexus.tests.test_publishing import REAL_EVIDENCE, principal

    scope = Scope(tenant_id=T1, brand_id=brand, property_id=brand.replace("brand", "prop"))
    p = replace(principal(roles=("publisher",), actor="m44s-pub"), scope=scope)
    return gate.publish(p, PublishRequest(
        route=Route(scope=p.scope, platform="youtube", account_id="acct-1", format="post"), asset_sha256=sha,
        idempotency_key=f"m44s-{key}-{uuid.uuid4()}", config_generation=1, mode="live", author_id="author-1",
        approval_id=approval, evidence=(REAL_EVIDENCE,)))


def test_a_real_piece_needs_a_person_with_their_own_account_and_then_is_approved(env, runs, admin_engine, db, settings):
    shas = store(admin_engine, runs["real"], REAL)
    s = status_of(env, "real", runs["real"])
    assert (s["origin"], s["release"], s["code"], s["reason"]) == ("REAL_AI_GENERATED", "NOT_APPROVED", None, ms.WAITING)
    for who, why in (("token", "NO_ACCOUNT"), ("person", None)):  # the page says it before they try; the rest stays open to both
        acts = call(env, who, f"content/items/pr-{runs['real']}").json()["actions"]
        assert (acts["approve"]["allowed"], acts["reject"]["allowed"], acts["why_not_publish"]) == (True, True, why), who
    assert decision(env, "token", runs["real"], 403, True)[0]["error_code"] == "PERSONAL_ACCOUNT_REQUIRED"
    # its words are still the sample of a practice run and nobody decided about the rights of its files
    got, _ = decision(env, "person", runs["real"], 409, True)
    assert (got["error_code"], got["details"]["checks"]) == ("PASSPORT_CHECKS_FAILED", ["words", "rules"])
    real_words(admin_engine, runs["real"])
    got, _ = decision(env, "person", runs["real"], 409, True)
    assert (got["error_code"], got["details"]["checks"]) == ("PASSPORT_CHECKS_FAILED", ["rules"])
    clear_rights(env, "person", REAL, shas)
    left = [k["key"] for k in call(env, "boss", f"content/items/pr-{runs['real']}/passport").json()["checks"] if k["state"] != "pass"]
    if left:  # an open point is confirmed by name
        assert decision(env, "person", runs["real"], 409, True)[0]["error_code"] == "PASSPORT_CHECKS_OPEN"
    # the piece is about trading: the content approver alone does not complete it, a financial reviewer signs as well
    assert decision(env, "person", runs["real"], 200, True, confirm=left)[0]["decision"] == "PENDING"
    got, aid = decision(env, "money", runs["real"], 200, True, confirm=left)
    assert (got["decision"], got["approver_kind"]) == ("GO", ms.PUBLICATION_KIND)
    s = status_of(env, "real", runs["real"])
    assert (s["release"], s["approved_by"], s["rehearsed"]) == ("APPROVED_FOR_PUBLICATION", "m44s-money", False)
    assert s["approved_at"]
    gate = PublishGate(db, settings)
    with admin_engine.connect() as c:
        words = c.execute(text("SELECT asset_sha256 FROM approvals WHERE approval_id=:a"), {"a": aid}).scalar()
    assert publish(gate, REAL, words, aid, "ok").reason == "LIVE_PUBLISHING_OFF"  # cleared, and real publishing is off for all
    out = publish(gate, REAL, shas[0], aid, "file")  # an approval names its words; the gate takes nothing else under it
    assert (out.decision, out.reason) == (Decision.HOLD, "ASSET_HASH_MISMATCH")
    with admin_engine.connect() as c:
        fixed = c.execute(text("SELECT asset_sha256 FROM approvals WHERE approval_id=:a"), {"a": runs["fix_approval"]}).scalar()
    out = publish(gate, FIX, fixed, runs["fix_approval"], "fixture")
    assert (out.decision, out.reason) == (Decision.DENY, ms.FIXTURE)
    # a file that arrives after the decision was never seen by the person
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE media_assets SET created_at = now() + interval '1 minute' WHERE brand_id=:b AND sha256=:s"),
                  {"b": REAL, "s": shas[0]})
    s = status_of(env, "real", runs["real"])
    assert s["release"] == "NOT_APPROVED" and s["reason"] == ms.CHANGED
    assert publish(gate, REAL, words, aid, "late").reason == "NOT_APPROVED_FOR_PUBLICATION"
    store(admin_engine, runs["real"], REAL)


def test_lists_are_filtered_by_both_and_the_overview_says_what_is_a_fixture(env, runs):
    ids = lambda **q: {i["content_id"] for i in call(env, "boss", "content/items", limit=100, **q).json()["items"]}  # noqa: E731
    fix, real, draft = (f"pr-{runs[k]}" for k in ("fix", "real", "draft"))
    assert fix in ids(origin="TEST_FIXTURE") and not {real, draft} & ids(origin="TEST_FIXTURE")
    assert ids(origin="REAL_AI_GENERATED") >= {real, draft} and fix not in ids(origin="REAL_AI_GENERATED")
    assert ids(release="APPROVED_FOR_PUBLICATION") == {real} and {fix, draft} <= ids(release="NOT_APPROVED")
    call(env, "boss", "content/items", 422, origin="REAL")
    o = call(env, "boss", "content/overview").json()["by_origin"]
    assert o["test_fixture"] >= 1 and o["real_ai_generated"] >= 2
    lib = lambda **q: call(env, "boss", "media/library", brand_id=REAL, **q).json()["items"]  # noqa: E731
    got = lib(origin="REAL_AI_GENERATED")
    assert got and {i["media_status"]["origin"] for i in got} == {"REAL_AI_GENERATED"}
    assert lib(origin="TEST_FIXTURE", q="m44s file") == []
    assert {i["media_status"]["release"] for i in lib(release="APPROVED_FOR_PUBLICATION")} == {"APPROVED_FOR_PUBLICATION"}


def test_lists_are_filtered_by_language_and_by_provider_and_a_client_sees_no_provider(env, runs, admin_engine):
    fix, real = f"pr-{runs['fix']}", f"pr-{runs['real']}"
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE brain_executions SET objective = jsonb_set(objective, '{language}', '\"hi\"') WHERE execution_id=:r"),
                  {"r": runs["real"]})
        for need, provider in (("voice", "elevenlabs"), ("scene", "openai")):
            c.execute(text(
                "INSERT INTO provider_request_links (tenant_id, brand_id, request_key, kind, provider_id, execution_id, brief_id,"
                " need_id, role, ordered_by) VALUES (:t, :b, :k, 'ORDERED', :p, :r, 'brief', :n, 'narration', 'x')"),
                {"t": T1, "b": REAL, "p": provider, "k": f"m44s-{provider}", "r": runs["real"], "n": need})
        c.execute(text("INSERT INTO content_index_dirty (tenant_id, kind, ref) VALUES (:t, 'run', :r)"), {"t": T1, "r": runs["real"]})
    got = lambda who="boss", **q: call(env, who, "content/items", limit=100, **q).json()  # noqa: E731
    own = {f"pr-{r}" for r in runs.values()}  # the client also has runs of other test files
    ids = lambda **q: {i["content_id"] for i in got(**q)["items"]} & own  # noqa: E731
    assert ids(language="hi") == {real} and ids(provider="elevenlabs") == {real} == ids(provider="openai", language="hi")
    assert ids(provider="heygen") == set() and ids(language="en", provider="openai") == set()
    page = got()
    assert {"id": "hi", "label": "Hindi"} in page["facets"]["languages"]
    assert {"elevenlabs", "openai"} <= {f["id"] for f in page["facets"]["providers"]}
    one = {i["content_id"]: (i["language"], i["providers"]) for i in page["items"]}
    assert one[real] == ("hi", ["elevenlabs", "openai"]) and one[fix][1] == []
    assert call(env, "boss", f"content/items/{real}").json()["providers"] == ["elevenlabs", "openai"]
    seen = got("viewer")
    assert seen["facets"]["providers"] == [] and {i["providers"] is None for i in seen["items"]} == {True}
    assert call(env, "viewer", f"content/items/{real}").json()["providers"] is None
    call(env, "viewer", "content/items", 403, provider="openai")


def test_a_downloaded_fixture_is_named_one(env, runs):
    d = call(env, "fix", f"content/items/pr-{runs['fix']}").json()
    sha = d["assets"][0]["sha256"]
    r = call(env, "fix", f"content/items/pr-{runs['fix']}/media/{sha}/download")
    assert 'filename="TEST-FIXTURE_' in r.headers["content-disposition"]


def test_another_client_sees_nothing_of_it(env, runs, db):
    call(env, "other", f"content/items/pr-{runs['fix']}", 404)
    mine = call(env, "other", "content/items", limit=100, origin="REAL_AI_GENERATED").json()["items"]
    assert not {i["content_id"] for i in mine} & {f"pr-{runs['real']}", f"pr-{runs['draft']}"}
    assert not call(env, "other", "content/items", limit=100, release="APPROVED_FOR_PUBLICATION").json()["items"]
    with db.scoped(T2, OTHER) as conn:  # even a direct question about the other client's file knows nothing
        assert ms.of(conn, T1, REAL, runs["shas"])[runs["shas"][0]]["origin"] == "UNKNOWN"


# the reading of 2026-12-26, kept as the measure for the quicker one: it opened every large result once per approval
FORMER = r"""
SELECT m.sha #>> '{}' AS sha, e.execution_id, e.result->'state'->'draft_wording' AS draft, ap.decision, ap.approver_kind,
       ap.approver_human, ap.approver_id, ap.asset_sha256 = e.result->'state'->>'payload_sha256' AS same_words,
       (ap.expires_at IS NULL OR ap.expires_at > now()) AS live,
       (SELECT max(s.created_at) FROM approval_signoffs s WHERE s.tenant_id = ap.tenant_id
          AND s.approval_id = ap.approval_id AND s.decision = 'approve' AND s.content_version = ap.content_version) AS at,
       (SELECT max(a.created_at) FROM media_assets a WHERE a.tenant_id = e.tenant_id AND a.brand_id = e.brand_id
          AND a.sha256 = m.sha #>> '{}') AS stored
  FROM brain_executions e
  CROSS JOIN LATERAL (SELECT jsonb_path_query(e.result, '$.stages[*].media[*].asset_sha256') AS sha
                      UNION SELECT jsonb_path_query(e.result, '$.state.package.files[*].sha256')) m
  LEFT JOIN approvals ap ON ap.tenant_id = e.tenant_id AND ap.brand_id = e.brand_id
                        AND ap.approval_id::text = e.result->'state'->>'approval_id'
 WHERE e.tenant_id = :t AND e.brand_id = :b AND e.objective->>'kind' = 'production_run_b9c' AND m.sha #>> '{}' = ANY(:s)
   AND (CAST(:r AS text) IS NULL OR e.execution_id::text = :r)
 ORDER BY e.created_at DESC
"""


def test_the_quicker_reading_finds_exactly_what_the_former_one_found(env, runs, db):
    seen = 0
    for tenant, brand, run in ((T1, FIX, "fix"), (T1, REAL, "real"), (T1, DRAFT, "draft"), (T2, OTHER, "other")):
        with db.scoped(tenant, brand) as c:
            assert c.execute(text("SHOW jit")).scalar_one() == "off"  # compiling a query cost seconds, the reading itself 0.06 s
            for only in (None, runs[run], runs["other" if run != "other" else "fix"]):
                args = {"t": tenant, "b": brand, "s": [*runs["shas"], *files_of(c, runs[run]), "0" * 64], "r": only}
                new, old = ([dict(r) for r in c.execute(text(q), args).mappings()] for q in (ms._RUNS, FORMER))
                key = lambda r: (str(r["execution_id"]), r["sha"])  # noqa: E731
                assert sorted(new, key=key) == sorted(old, key=key)
                assert [r["execution_id"] for r in new] == [r["execution_id"] for r in old]  # newest first
                seen += len(new)
        with db.scoped(T2 if tenant == T1 else T1, brand) as c:  # nobody else reads it
            assert c.execute(text(ms._RUNS), {**args, "r": None}).all() == []
    assert seen >= 8

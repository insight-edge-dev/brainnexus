"""Mission 45 (contract K14): the twelve kinds of demand and the subject and role levels of the map of the work, over the API. Runs, pieces
and visits are rows of a throwaway database; no website reported anything."""

from __future__ import annotations

import json
import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain.skills_research import Stream
from brain_nexus.app import create_app
from brain_nexus.core import work_streams as W
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.content_items import FORMAT_LABELS
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.test_m45_result_learning import api  # noqa: F401  (published pieces with visits)

MAP = "/sandbox/v1/work/map"
OP = "platform-operator"


@pytest.fixture
def x(db, settings, admin_engine, api):  # noqa: F811
    who = {"padmin": (["platform_admin"], OP, None), "admin": (["tenant_admin"], T1, None), "viewer": (["client_viewer"], T1, api.b), "other": (["tenant_admin"], T2, None)}
    tok = {k: secrets.token_urlsafe(32) for k in who}
    table = {tok[k]: {"actor_id": f"m45k14-{k}", "roles": r, "tenant_id": t, "brand_id": b, "human": True} for k, (r, t, b) in who.items()}
    http = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(table)), raise_server_exceptions=False)
    node, made = str(uuid.uuid4()), []

    def see(k, status=200, **at):
        r = http.get(MAP, headers={"Authorization": f"Bearer {tok[k]}"}, params=at)
        assert r.status_code == status, r.text
        return r.json()

    def research(*found, brand=None):
        run = uuid.uuid4()
        out = [{"topic": t, "stream": s, "expires_at": e, "synthetic": syn} for t, s, e, syn in found]
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
                           " temporal_workflow_id, spec_workflow_id, status, objective, result) VALUES (:e, :t, :b, 'agent:run', 'c', :k, :h, :k, 'W03', 'RUNNING', '{}',"
                           " CAST(:r AS jsonb))"), {"e": run, "t": T1, "b": brand or api.b, "k": f"m45k14-{run}", "h": "0" * 64, "r": json.dumps({"opportunities": out})})

    def listed(topic, status="published", fmt="whatsapp", platform="whatsapp", brand=None):
        made.append(cid := f"pr-{uuid.uuid4()}")
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO content_index (tenant_id, content_id, brand_id, status, platform, format, title, topic, created_at, updated_at) VALUES (:t, :c, :b,"
                           " :s, :p, :f, :x, :x, now(), now())"), {"t": T1, "c": cid, "b": brand or api.b, "s": status, "p": platform, "f": fmt, "x": topic})
        return cid

    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO taxonomy_nodes (node_id, tenant_id, level, slug, name, created_by, updated_by) VALUES (:n, :t, 'industry', :s, 'Bread for beginners', 'test', 'test')"),
                  {"n": node, "t": OP, "s": f"m45k14-{node[:8]}"})
        c.execute(text("INSERT INTO brand_niche_selections (tenant_id, brand_id, node_id, is_primary, selected_by) VALUES (:t, :b, :n, true, 'test')"), {"t": T1, "b": api.b, "n": node})
    yield type("X", (), {"b": api.b, "b2": api.b2, "node": node, "piece": staticmethod(api.piece), **{f.__name__: staticmethod(f) for f in (see, research, listed)}})
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM content_index WHERE content_id = ANY(:c)"), {"c": made})
        c.execute(text("DELETE FROM brand_niche_selections WHERE node_id::text = :n"), {"n": node})
        c.execute(text("DELETE FROM taxonomy_nodes WHERE node_id::text = :n"), {"n": node})


def one(d, key):
    return next(s for s in d["streams"] if s["key"] == key)


def test_the_view_names_exactly_the_kinds_the_research_knows_and_every_format_has_a_role():
    assert list(W.STREAMS) == list(Stream.__args__) and len(W.STREAMS) == 12
    assert set(W.MAKES) == set(FORMAT_LABELS) and all(name for _id, name in W.roles().values())


def test_each_kind_goes_from_the_opportunity_to_what_was_reported_and_nothing_missing_is_a_zero(x):
    before = x.see("padmin", tenant_id=T1, brand_id=x.b)["streams"]
    assert len(before) == 12 and all(s["figures"] is None and s["found"] == 0 and "No research" in s["why"] for s in before)
    far, gone = "2099-01-01T00:00:00.000Z", "2020-01-01T00:00:00.000Z"
    x.research(("Sourdough in winter", "seasonal", far, False), ("Why does bread sink", "underserved_questions", far, True), ("Bread fair", "predictive", gone, False))
    x.research(("winter sourdough", "seasonal", far, False), ("no kind recorded", None, far, False))  # the same subject again, and one from before kinds were kept
    d = x.see("padmin", tenant_id=T1, brand_id=x.b)
    s, q, p = one(d, "seasonal"), one(d, "underserved_questions"), one(d, "predictive")
    assert (s["found"], s["open"], s["pieces"], s["figures"], s["why"]) == (1, 1, 0, None, "No piece was made from it yet.")
    assert (q["open"], q["practice"]) == (1, 1) and (p["found"], p["open"]) == (1, 0)
    x.listed("Sourdough in winter", "approved")
    assert "Nothing of it is published" in one(x.see("admin", brand_id=x.b), "seasonal")["why"]
    x.listed("Sourdough in winter")
    assert "No page has reported" in one(x.see("admin", brand_id=x.b), "seasonal")["why"]
    x.piece("Sourdough in winter", 6, 2)
    x.piece("Sourdough in winter", 3, 0, how="practice")
    s = one(x.see("admin", brand_id=x.b), "seasonal")
    assert (s["pieces"], s["published"], s["why"]) == (2, 1, None)
    assert s["figures"] == [{"how": "reported", "visits": 6, "results": 2}, {"how": "practice", "visits": 3, "results": 0}]  # never one sum
    assert one(x.see("admin"), "seasonal")["figures"] == s["figures"]  # the client as a whole
    assert one(x.see("padmin"), "seasonal")["found"] >= 1  # and all clients


def test_a_kind_is_seen_by_the_team_only_and_never_across_brands_or_clients(x):
    x.research(("Sourdough in winter", "seasonal", "2099-01-01T00:00:00.000Z", False))
    x.listed("Sourdough in winter", brand=x.b2)  # the same words at another brand are not its piece
    assert one(x.see("admin", brand_id=x.b), "seasonal")["pieces"] == 0 and one(x.see("admin", brand_id=x.b2), "seasonal")["found"] == 0
    assert x.see("viewer")["streams"] is None and x.see("viewer")["subjects"] is None
    assert all(s["found"] == 0 for s in x.see("other")["streams"])


def test_the_path_goes_through_the_subject_to_the_brands_that_have_it(x):
    x.listed("A first loaf", "failed")
    x.listed("Something else", brand=x.b2)
    top = x.see("padmin")
    mine = next(n for n in top["subjects"] if n["id"] == x.node)
    assert (mine["level"], mine["label"], mine["counts"]["wrong"], mine["counts"]["published"]) == ("subject", "Bread for beginners", 1, 0)
    assert next(n for n in top["subjects"] if n["id"] == "-")["label"] == "No subject chosen" and top["subjects"][-1]["id"] == "-"
    here = x.see("padmin", subject=x.node)
    assert [s["level"] for s in here["path"]] == ["agency", "subject"] and [n["id"] for n in here["children"]] == [T1] and here["subjects"] is None
    assert (here["counts"]["wrong"], here["counts"]["published"]) == (1, 0)
    client = x.see("padmin", subject=x.node, tenant_id=T1)
    assert [s["level"] for s in client["path"]] == ["agency", "subject", "client"] and [n["id"] for n in client["children"]] == [x.b]
    assert client["money"] is None and client["basis"] is None and [r["brand_id"] for r in client["plan"]] == [x.b]  # the whole client's figures are not this subject's
    assert [s["level"] for s in x.see("padmin", subject=x.node, tenant_id=T1, brand_id=x.b)["path"]] == ["agency", "subject", "client", "brand"]
    x.see("padmin", 404, subject=x.node, tenant_id=T1, brand_id=x.b2)
    x.see("padmin", 404, subject=x.node, tenant_id=T2)
    x.see("padmin", 404, subject=str(uuid.uuid4()))
    x.see("admin", 404, subject=x.node)  # a client begins at itself


def test_below_a_platform_stands_the_role_in_charge(x):
    text_piece, picture = x.listed("A first loaf"), x.listed("A loaf in pictures", "failed", "carousel")
    at = {"brand_id": x.b, "property_id": "-", "platform": "whatsapp"}
    d = x.see("admin", **at)
    names = {n["label"]: n["id"] for n in d["children"]}
    assert d["below"] == "role" and set(names) == {"Writing & Scripting Agent", "Visual Design Agent"} and "carousel" not in str(d["children"])
    down = x.see("admin", **at, role=names["Visual Design Agent"])
    assert down["below"] == "automation" and down["path"][-1]["label"] == "Visual Design Agent" and down["counts"]["wrong"] == 1 and down["counts"]["published"] == 0
    leaf = x.see("admin", **at, role=names["Visual Design Agent"], automation_id="-")
    assert [n["id"] for n in leaf["children"]] == [picture] and text_piece not in str(leaf["children"])
    x.see("admin", 404, **at, role="A99")
    x.see("padmin", 422, role=names["Visual Design Agent"])

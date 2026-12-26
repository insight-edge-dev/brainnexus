"""Mission 43 (operator OP-11, beyond RC4): provider selections by client, brand, language, content type and length
(migration 0049). Synthetic clients created through the API; no provider is called."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media.provider_selection import ProviderSelections
from brain_nexus.tests import m41ld_support as S

URL = "/sandbox/v1/platform/provider-selections"


def drop_selections(engine) -> None:
    """Test hygiene: the 0049 downgrade refuses while selections exist (nothing is deleted by design)."""
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM provider_selection_versions"))
        c.execute(text("DELETE FROM provider_selection_rules"))


@pytest.fixture(scope="module")
def env(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PROVIDER_PIPELINES", str(tmp_path_factory.mktemp("m43sel") / "absent.json"))  # no file registry
    w = S.world("m43sel")
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(w.table)))
    S.onboard(c, w)
    yield c, w
    mp.undo()
    drop_selections(admin_engine)


def make(c, w, name, selection, *, who="padmin1", **scope):
    return c.post(URL, headers=w.h(who), json={"name": name, "selection": selection, "reason": "test choice", **scope})


def ok(r, code=201):
    assert r.status_code == code, r.text
    return r.json()


def preview(c, w, tenant, brand, **kw):
    return ok(c.get(f"{URL}/preview", headers=w.h("padmin1"), params={"tenant_id": tenant, "brand_id": brand, **kw}), 200)


def test_the_most_specific_selection_decides_and_other_clients_are_untouched(env):
    c, w = env
    a, b = w.clients
    one, two = f"{a}-one", f"{a}-two"
    assert preview(c, w, a, one)["narration"] == "openai"
    ok(make(c, w, "Client A voice", {"narration": "elevenlabs"}, tenant_id=a))
    ok(make(c, w, "Brand one presenter", {"presenter": "none"}, tenant_id=a, brand_id=one))
    ok(make(c, w, "Hindi voice", {"narration": "openai", "voices": {"hi": "voice-hi-1"}}, tenant_id=a, language="hi"))
    ok(make(c, w, "Long Hindi", {"narration": "none"}, tenant_id=a, language="hi", content_type="longform", min_seconds=600))
    ok(make(c, w, "Morning show", {"narration": "mock"}, tenant_id=a, brand_id=one, automation_id="auto-1"))
    p = preview(c, w, a, one)
    assert (p["narration"], p["presenter"]) == ("elevenlabs", "none")
    assert p["decided_by"] == ["default", "db:client:Client A voice", "db:brand:Brand one presenter"]
    assert preview(c, w, a, two)["presenter"] == "heygen"
    hi = preview(c, w, a, two, language="hi")
    assert hi["narration"] == "openai" and hi["voices"] == {"hi": "voice-hi-1"}
    assert preview(c, w, a, two, language="hi", content_type="longform", seconds=700)["narration"] == "none"
    assert preview(c, w, a, two, language="hi", content_type="longform", seconds=300)["narration"] == "openai"
    assert preview(c, w, a, two, language="hi", content_type="longform")["narration"] == "openai"  # length unknown
    assert preview(c, w, a, one, language="hi", automation_id="auto-1")["narration"] == "mock"  # the automation wins
    assert preview(c, w, b, f"{b}-one", language="hi")["decided_by"] == ["default"]


def test_only_a_human_platform_administrator_may_read_or_change_selections(env):
    c, w = env
    a = w.clients[0]
    for who in (f"{a}:admin1", f"{a}-one:editor", f"{a}:viewer", "pbot"):
        assert make(c, w, "No", {"narration": "mock"}, who=who, tenant_id=a, brand_id=f"{a}-two").status_code == 403
        assert c.get(URL, headers=w.h(who)).status_code == 403
        assert c.get(f"{URL}/preview", headers=w.h(who), params={"tenant_id": a, "brand_id": f"{a}-one"}).status_code == 403


def test_versions_conflicts_and_retirement(env):
    c, w = env
    b = w.clients[1]
    r = ok(make(c, w, "Voice", {"narration": "elevenlabs"}, tenant_id=b, brand_id=f"{b}-one"))
    dup = make(c, w, "Again", {"narration": "mock"}, tenant_id=b, brand_id=f"{b}-one")
    assert dup.status_code == 409 and dup.json()["error_code"] == "SELECTION_EXISTS"
    url, h = f"{URL}/{r['rule_id']}", w.h("padmin2")
    u = ok(c.patch(url, headers=h, json={"expected_version": 1, "selection": {"narration": "openai"}, "reason": "cheaper"}), 200)
    assert u["version"] == 2 and u["updated_by"] != r["updated_by"]
    stale = c.patch(url, headers=h, json={"expected_version": 1, "reason": "stale edit"})
    assert stale.status_code == 409 and stale.json()["error_code"] == "VERSION_CONFLICT"
    assert preview(c, w, b, f"{b}-one")["narration"] == "openai"
    gone = ok(c.post(f"{url}/retire", headers=h, json={"expected_version": 2, "reason": "back to default"}), 200)
    assert gone["status"] == "retired" and preview(c, w, b, f"{b}-one")["decided_by"] == ["default"]
    assert c.patch(url, headers=h, json={"expected_version": 3, "reason": "revive"}).json()["error_code"] == "SELECTION_RETIRED"
    hist = ok(c.get(f"{url}/history", headers=h), 200)["items"]
    times = [v for x in hist for r in (x, x["record"]) for k, v in r.items() if k.endswith("_at")]
    assert len(times) > len(hist) and all(re.fullmatch(r"[\d-]{10}T[\d:]{8}\.\d{3}Z", t) for t in times), times
    assert [x["version"] for x in hist] == [3, 2, 1] and hist[2]["record"]["selection"] == {"narration": "elevenlabs"}
    ok(make(c, w, "Voice", {"narration": "mock"}, tenant_id=b, brand_id=f"{b}-one"))  # the case is free again


def test_impossible_or_incomplete_selections_are_refused(env):
    c, w = env
    a, b = w.clients
    bad = make(c, w, "Lip sync", {"narration": "openai", "presenter_audio": "external_audio_lipsync"}, tenant_id=b,
               brand_id=f"{b}-two")
    assert bad.status_code == 422 and bad.json()["error_code"] == "SELECTION_INCOHERENT"
    assert preview(c, w, b, f"{b}-two")["decided_by"] == ["default"]  # nothing was stored
    assert make(c, w, "Empty", {}, tenant_id=b).json()["error_code"] == "SELECTION_INVALID"
    assert make(c, w, "Voice id", {"voices": {"hindi": "x"}}, tenant_id=b).json()["error_code"] == "SELECTION_INVALID"
    assert make(c, w, "No client", {"narration": "mock"}, brand_id=f"{b}-two").json()["error_code"] == "SCOPE_INCOMPLETE"
    other = make(c, w, "Wrong client", {"narration": "mock"}, tenant_id=a, brand_id=f"{b}-two")
    assert other.status_code == 409


def test_the_database_keeps_clients_apart_and_history_intact(env, db, admin_engine):
    c, w = env
    a, b = w.clients
    with db.scoped(b) as conn:
        assert conn.execute(text("SELECT count(*) FROM provider_selection_rules WHERE tenant_id=:a"), {"a": a}).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM provider_selection_versions WHERE tenant_id=:a"), {"a": a}).scalar() == 0
    with pytest.raises(DBAPIError), db.scoped(b) as conn:  # a client's transaction cannot write a selection
        conn.execute(text("INSERT INTO provider_selection_rules (rule_id, name, tenant_id, selection, reason, updated_by)"
                          " VALUES (gen_random_uuid(), 'x', :b, '{\"narration\":\"mock\"}', 'abc', 'x')"), {"b": b})
    for sql in ("DELETE FROM provider_selection_rules", "UPDATE provider_selection_versions SET version=9",
                "TRUNCATE provider_selection_versions"):
        with pytest.raises(DBAPIError), admin_engine.begin() as conn:
            conn.execute(text(sql))


def test_a_file_registry_still_works_and_the_database_wins(env, db, settings, tmp_path, monkeypatch):
    c, w = env
    a = w.clients[0]
    f = tmp_path / "pipelines.json"
    f.write_text('{"clients": {"%s": {"text": "mock", "narration": "openai"}}, "rules": [{"name": "short", "when":'
                 ' {"max_seconds": 30}, "use": {"presenter": "none"}}]}' % a, encoding="utf-8")
    monkeypatch.setenv("BN_PROVIDER_PIPELINES", str(f))
    sel, problem = ProviderSelections(db, settings).resolve(a, f"{a}-two", seconds=20)
    assert problem is None and sel.text == "mock" and sel.presenter == "none" and sel.narration == "elevenlabs"
    f.write_text("{broken", encoding="utf-8")
    sel, problem = pp.resolve_safe(f"{a}-two", tenant_id=a, db=db)
    assert problem and problem.startswith("PIPELINE_REGISTRY_INVALID")

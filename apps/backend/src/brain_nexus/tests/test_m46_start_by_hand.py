"""Mission 46: who works for the whole client, and the Super Admin, start an approved automation by hand, try a failed run again
and start what is due (throwaway DB, no provider). The run is handed to the background service of the one brand; without that
service the start is refused in words a person understands, and nothing is left behind.

Found in the running application: the client's administrator had the button and was always refused."""

from __future__ import annotations

import secrets
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.workflows.automation import runs

B, BO = "brand-m46h", "brand-m46h-o"
AU = "/sandbox/v1/automations"
_SPECS = {"author": {"roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
          "approver": {"roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
          "owner": {"roles": ["tenant_admin"], "tenant_id": T1},
          "reader": {"roles": ["client_viewer"], "tenant_id": T1},
          "job": {"roles": ["brand_editor"], "tenant_id": T1, "human": False},
          "foreign": {"roles": ["tenant_admin"], "tenant_id": T2},
          "super": {"roles": ["platform_admin"], "tenant_id": operator_tenant()}}
TOK = {k: secrets.token_urlsafe(32) for k in _SPECS}
TABLE = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, "actor_id": f"m46h-{k}", **v} for k, v in _SPECS.items()}
OF = {"super": {"tenant_id": T1}}  # the Super Admin names the client


@pytest.fixture(scope="module")
def api(db, settings, tmp_path_factory):
    mp, root = pytest.MonkeyPatch(), tmp_path_factory.mktemp("m46h")
    for k, v in {"BN_PRODUCTION_RUNS_DIR": root / "runs", "BN_MEDIA_STORE_DIR": root / "media",
                 "BN_PROVIDER_CONFIG": root / "absent.json", "BN_AUTOMATION_TEMPORAL_SYNC": "0"}.items():
        mp.setenv(k, str(v))
    mp.delenv("BN_TEMPORAL_DISPATCH", raising=False)
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=B, property_id="prop-m46h")
    inprocess.seed_brand(settings, db, tenant_id=T2, brand_id=BO, property_id="prop-m46h-o")
    with inprocess.build_client(settings, db, TABLE) as c:
        yield c
    mp.undo()


def post(api, who: str, path: str, body: dict | None = None):
    return api.post(f"{AU}{path}", params=OF.get(who), json=body or {},
                    headers={"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m46h-{uuid.uuid4()}"})


@pytest.fixture(scope="module")
def auto(api) -> str:
    """An automation that a second person approved and that is active."""
    r = post(api, "author", "", {"brand_id": B, "name": "Started by hand", "template_id": "whatsapp_educational",
                                 "settings": {"topic_hint": "Risk management basics for forex beginners"}})
    assert r.status_code == 201, r.text
    aid = r.json()["automation_id"]
    for who, step in (("author", "validate"), ("approver", "approve")):
        r = post(api, who, f"/{aid}/versions/1/{step}", {"note": "read and right"} if step == "approve" else None)
        assert r.status_code == 200, r.text
    a = api.get(f"{AU}/{aid}", headers={"Authorization": f"Bearer {TOK['author']}"}).json()
    r = post(api, "author", f"/{aid}/status", {"status": "active", "expected_version": a["version"]})
    assert r.status_code == 200, r.text
    return str(aid)


@pytest.fixture
def sent(monkeypatch) -> list[tuple[str, str]]:
    """The background service is set up; what it is handed is written down here."""
    out: list[tuple[str, str]] = []
    monkeypatch.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "1")
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "queue")
    monkeypatch.setattr(runs, "start_run_workflow", lambda t, r, **kw: out.append((t, r)) or "wf")
    return out


def stored(db, aid: str) -> list[tuple[str, str, str]]:
    with db.scoped(T1, B) as conn:
        return [tuple(r) for r in conn.execute(text(
            "SELECT run_id::text, status, trigger FROM automation_runs WHERE automation_id::text=:a ORDER BY created_at"), {"a": aid})]


def end(db, run_id: str, status: str) -> None:
    with db.scoped(T1, B) as conn:
        conn.execute(text("UPDATE automation_runs SET status=:s WHERE run_id::text=:r"), {"s": status, "r": run_id})


@pytest.mark.parametrize("who", ["owner", "super"])
def test_a_start_by_hand_goes_to_the_service_of_the_brand(api, db, auto, sent, who):
    before = len(stored(db, auto))
    r = post(api, who, f"/{auto}/runs", {"trigger": "manual"})
    assert (r.status_code, r.json()["status"]) == (202, "queued"), r.text
    run = r.json()["run_id"]
    assert sent == [(T1, run)] and stored(db, auto)[before:] == [(run, "queued", "manual")]
    with db.scoped(T1, B) as conn:  # the request itself, with its wide rights, made nothing
        assert conn.execute(text("SELECT count(*) FROM brain_executions WHERE brand_id=:b"), {"b": B}).scalar_one() == 0

    end(db, run, "failed")
    r = post(api, who, f"/runs/{run}/retry")
    again = r.json()
    assert (r.status_code < 300, again["status"], again["attempt"]) == (True, "queued", 2), r.text
    assert sent == [(T1, run), (T1, again["run_id"])]
    end(db, again["run_id"], "cancelled")


def test_what_waits_is_started_for_the_whole_client(api, db, auto, sent):
    r = post(api, "owner", f"/{auto}/runs", {"trigger": "manual"})
    run = r.json()["run_id"]
    sent.clear()
    r = post(api, "owner", "/scheduler/tick", {"execute": True})
    assert r.status_code == 200 and r.json()["executed"] == [], r.text
    assert (T1, run) in sent  # the run that nobody had taken yet
    end(db, run, "cancelled")


def test_who_may_not_start_it_is_still_refused(api, db, auto, sent):
    before = stored(db, auto)
    failed = next(r for r, s, _ in before if s == "failed")
    for who, codes in {"foreign": (403, 404), "reader": (403,), "job": (403, 409)}.items():
        for path in (f"/{auto}/runs", f"/runs/{failed}/retry"):
            assert post(api, who, path, {"trigger": "manual"} if path.endswith("runs") else None).status_code in codes, (who, path)
    assert sent == [] and stored(db, auto) == before


def test_without_the_service_the_refusal_is_said_in_plain_words(api, db, auto):
    before = stored(db, auto)
    failed = next(r for r, s, _ in before if s == "failed")
    for who in ("owner", "super"):
        for path, body in ((f"/{auto}/runs", {"trigger": "manual"}), (f"/runs/{failed}/retry", None)):
            r = post(api, who, path, body)
            assert (r.status_code, r.json()["error_code"]) == (409, "BRAND_SCOPED_PRINCIPAL_REQUIRED"), r.text
            assert "one brand only" in r.json()["message"] and "principal" not in r.json()["message"]
    assert stored(db, auto) == before

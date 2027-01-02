"""The invented company of Mission 48 for its tests. Not a test module. ``of(prefix)``: clients of its own for each test file, so that several files can run on one database."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import ClientError
from brain_nexus.intelligence.profiles import CiProfileIn
from brain_nexus.intelligence.reader import Reader
from brain_nexus.intelligence.sources import Sources
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m48_web as M

YES = {"decision": "approve", "terms_url": "https://harbour-school.example.com/terms", "terms_read": True, "permission_basis": "own_property", "ai_use": "allowed", "full_text": True,
       "min_delay_ms": 0}


def profile(c, **more):
    return CiProfileIn(**{"history_from": "2018-01-01", "website": f"https://{M.OWN}/", "names": ["Harbour School"], "competitors": ["Riverbank Academy"], "topics": ["risk"],
                        "regulators": ["Example Conduct Authority"], "node_id": c.node, "part": "year", "depth": 1, **more})


def refused(code, fn, *a, **k):
    with pytest.raises(ClientError) as e:
        fn(*a, **k)
    assert e.value.code == code, e.value
    return e.value


def reader(db, settings, web, **more):
    return Reader(db, settings, egress=web.way(), isolation="inline", sleep=lambda _s: None, **more)


def run(r, tenant=None, rounds=200):
    """The worker: what is due, then every waiting part, until nothing is left."""
    out = []
    for _ in range(rounds):
        r.due()
        todo = [w for w in r.waiting(50) if tenant is None or w[0] == tenant]
        if not todo:
            r.due()
            return out
        out += [r.work(*w) for w in todo]
    raise AssertionError("the work does not end")


def rows(db, tenant, brand, sql, **par):
    with db.scoped(tenant, brand) as conn:
        return [dict(x) for x in conn.execute(text(sql), par).mappings()]


def tidy(db, tenant, brand):
    """Open work of a test is ended after it: the next test, or the next file on this database, does not find it."""
    with db.scoped(tenant, brand) as conn:
        conn.execute(text("UPDATE ci_batches SET state='cancelled', lease_until=NULL, finished_at=now() WHERE state IN ('waiting', 'running')"))
        conn.execute(text("UPDATE ci_jobs SET state='cancelled', finished_at=now() WHERE finished_at IS NULL"))


def of(prefix: str) -> SimpleNamespace:
    W = S.world(prefix)
    A, B = W.clients
    ONE, TWO, OTHER = f"{A}-one", f"{A}-two", f"{B}-one"

    @pytest.fixture(scope="module")
    def c(db, settings):
        from brain_nexus.tests.conftest import TOKEN_TABLE

        before = os.environ.get("BN_TEMPORAL_DISPATCH")
        os.environ["BN_TEMPORAL_DISPATCH"] = "queue"
        try:
            with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
                S.onboard(client, W)
                nodes = S.seed(client, W)
                for t in (A, B):
                    r = client.post(f"/sandbox/v1/platform/clients/{t}/taxonomy", headers=W.h("padmin1"), json={"node_id": nodes[S.FOREX]["node_id"]})
                    assert r.status_code == 201, r.text
                client.node = nodes[S.FOREX]["node_id"]
                yield client
                for t, b in ((A, ONE), (A, TWO), (B, OTHER)):
                    tidy(db, t, b)
        finally:
            os.environ.pop("BN_TEMPORAL_DISPATCH") if before is None else os.environ.update(BN_TEMPORAL_DISPATCH=before)

    def approve_source(db, settings, brand, url, kind="website", by=f"{ONE}:editor", **more):
        s = Sources(db, settings)
        src = s.propose(W.p(by), A, brand, {"url": url, "kind": kind, "why": "the site itself", **{k: v for k, v in more.items() if k in ("category", "competitor", "name")}})
        return s.decide(W.p(f"{A}:admin1"), A, brand, src["source_id"], {**YES, **{k: v for k, v in more.items() if k not in ("category", "competitor", "name")}})

    return SimpleNamespace(W=W, A=A, B=B, ONE=ONE, TWO=TWO, OTHER=OTHER, c=c, approve_source=approve_source)

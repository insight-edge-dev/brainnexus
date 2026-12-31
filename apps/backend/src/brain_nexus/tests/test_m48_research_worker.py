"""Mission 48 (B-16; PROPOSED ADR-0089): the worker that reads approved websites. What it may hold, one pass through a real Temporal, and the feeds that the
API gives to it because the API has no way out. Invented pages from memory; no request leaves the machine."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import partial

import pytest

from brain_nexus.config.environment import ConfigError
from brain_nexus.config.settings import load_worker_config
from brain_nexus.connectors import egress as eg
from brain_nexus.intelligence.jobs import Jobs
from brain_nexus.intelligence.profiles import Profiles
from brain_nexus.intelligence.sources import Sources
from brain_nexus.sandbox import knowledge_collectors as KC
from brain_nexus.tests import m48_web as M
from brain_nexus.tests import m48_company as C
from brain_nexus.tests.m48_company import YES, profile, rows
from brain_nexus.tests.test_m48_intake_path import Feed, HOST
from brain_nexus.workflows import company_research as CR
from brain_nexus.workflows import feed_collection as FC
from brain_nexus.workflows import knowledge_schedules as KS
from brain_nexus.workflows import research_schedules as RS
from brain_nexus.workflows import worker_main as wm

X = C.of("m48cw")
A, ONE, W, c = X.A, X.ONE, X.W, X.c

GOOD = {"BN_ENV": "dev", "BN_RESEARCH_WORKER_ENABLED": "1", "BN_CONNECTOR_EGRESS_ENABLED": "1"}


def test_the_worker_with_a_way_out_is_off_as_shipped_and_holds_no_key():
    assert wm.guard("research", GOOD) == [] and wm.role_queue("research", {}) == "proto-research"
    for change, word in (({"BN_RESEARCH_WORKER_ENABLED": "0"}, "off by default"), ({"BN_RESEARCH_WORKER_ENABLED": ""}, "off by default"),
                         ({"BN_CONNECTOR_EGRESS_ENABLED": "0"}, "BN_CONNECTOR_EGRESS_ENABLED=1"), ({"BN_PROVIDER_REAL_ENABLED": "1"}, "must be 0"),
                         ({"BN_YOUTUBE_PUBLISH_ENABLED": "1"}, "belongs to the publisher"), ({"BN_LIVE_PUBLISHING": "1"}, "must be off"),
                         ({"BN_RESEARCH_QUEUE": "proto-core"}, "must differ"), ({"BN_RESEARCH_QUEUE": "elsewhere"}, "must start with")):
        assert word in " ".join(wm.guard("research", {**GOOD, **change})), change
    s3 = {"BN_MEDIA_STORE_BACKEND": "s3", wm.MEDIA_S3_SCOPE_ENV: wm.MEDIA_S3_SCOPE}
    cloud = {"BN_MEDIA_STORE_BACKEND": "cloudinary", wm.MEDIA_S3_SCOPE_ENV: wm.MEDIA_S3_SCOPE}
    for more in ({"OPENAI_API_KEY": "x"}, {"BN_YOUTUBE_TOKEN_KEY": "x"}, {"BN_PROVIDER_KEYBOX_SECRET": "0" * 64}, {**s3, "BN_MEDIA_S3_SECRET_ACCESS_KEY": "x"},
                 {**cloud, "CLOUDINARY_API_SECRET": "x"}, {"BN_DB_ADMIN_PASSWORD": "x"}):
        assert list(more)[-1] in " ".join(wm.guard("research", {**GOOD, **more})), more
    assert "research activities" in " ".join(wm.check_registration("core", [], ["company_research_batch"]))
    assert wm.check_registration("research", ["CompanyResearchPassWorkflow", "FeedCollectionWorkflow"], sorted(wm.ROLE_ACTIVITIES["research"])) == []
    with pytest.raises(ConfigError):
        load_worker_config({"BN_RESEARCH_QUEUE": "proto-media"}.get, for_api=False)


def test_who_reads_a_feed_follows_the_two_switches(monkeypatch):
    k = {"tenant_id": "t-one", "level": "client", "source_id": "00000000-0000-0000-0000-000000000001", "collector": "rss", "status": "active", "fetch_interval_minutes": 60}
    r = {**k, "brand_id": "t-one-b", "url": "https://x.example.com/f", "metadata": {"feed": {"approved_by": "somebody", "approved_url": "https://x.example.com/f"}}}
    for own, research, on, queue in (("0", "0", False, ""), ("1", "0", True, ""), ("0", "1", True, "proto-research"), ("1", "1", True, "")):
        monkeypatch.setenv("BN_CONNECTOR_EGRESS_ENABLED", own)
        monkeypatch.setenv("BN_RESEARCH_COLLECTION", research)
        assert (KC.collection_on(), KC.collect_queue()) == (on, queue)
        assert KS.desired_state(k) == RS.desired_state(r) == ("active" if on else "absent")
        if on:
            assert KS.build_schedule(k, "proto-core").action.args[0].collect_queue == RS.build_schedule(r, "proto-core").action.args[0].collect_queue == queue
        assert KS._collect_queue({**k, "collector": "fixture"}) == ""


class Worker:
    """``worker_main._build_workers("research")`` on its own loop, with pages from memory instead of the way out."""

    def __init__(self, queue):
        self.queue, self.ready, self.error, self.loop, self.stop = queue, threading.Event(), None, None, None
        self.t = threading.Thread(target=self._main, name="m48-research", daemon=True)

    def _main(self):
        async def run():
            self.loop, self.stop = asyncio.get_running_loop(), asyncio.Event()
            self.client = await wm._connect(os.environ)
            with ThreadPoolExecutor(max_workers=4) as ex:
                async with wm._all(wm._build_workers("research", self.client, ex)):
                    self.ready.set()
                    await self.stop.wait()
        try:
            asyncio.run(run())
        except BaseException as e:  # noqa: BLE001
            self.error = e
            self.ready.set()

    def __enter__(self):
        self.t.start()
        assert self.ready.wait(90) and self.error is None, self.error
        return self

    def __exit__(self, *exc):
        if self.loop and self.stop:
            self.loop.call_soon_threadsafe(self.stop.set)
        self.t.join(60)

    def do(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(180)


@pytest.fixture
def work(db, settings, monkeypatch):
    """The research worker of this test; the test itself is the API: no way out of its own."""
    from brain_nexus.config import settings as cfg

    web = M.Web(M.harbour())
    feed = Feed()
    way = eg.EgressFetcher({"knowledge_rss": eg.ConnectorEgressPolicy.from_dict("knowledge_rss", {"hosts": [HOST]})}, transport=feed,
                           resolver=lambda h, p: ["93.184.216.34"], enabled=True)
    monkeypatch.setattr(cfg, "load_settings", lambda *_a, **_k: settings)
    monkeypatch.setattr(CR, "CompanyResearchActivities", partial(CR.CompanyResearchActivities, egress=web.way(), isolation="inline", sleep=lambda _s: None))
    monkeypatch.setattr(FC, "FeedActivities", partial(FC.FeedActivities, egress=way))
    monkeypatch.setenv("BN_RESEARCH_QUEUE", f"proto-research-{secrets.token_hex(3)}")
    monkeypatch.setenv("BN_RESEARCH_COLLECTION", "1")
    monkeypatch.delenv("BN_CONNECTOR_EGRESS_ENABLED", raising=False)
    with Worker(os.environ["BN_RESEARCH_QUEUE"]) as w:
        w.web, w.feed = web, feed
        yield w


def test_one_pass_reads_a_history_and_the_next_one_finds_nothing_to_do(c, work, db, settings, capsys):
    ed, ad, S1 = W.p(f"{ONE}:editor"), W.p(f"{A}:admin1"), Sources(db, settings)
    Profiles(db, settings).save(ed, A, ONE, profile(c))
    S1.decide(ad, A, ONE, S1.from_profile(ed, A, ONE)[0], YES)
    j = Jobs(db, settings).start(ed, A, ONE, "history")

    async def go(n):
        return await work.client.execute_workflow(CR.WORKFLOW_NAME, 3, id=f"m48-pass-{n}-{secrets.token_hex(3)}", task_queue=work.queue,
                                                  execution_timeout=timedelta(minutes=3))
    one = work.do(go(1))
    done = next(x for x in Jobs(db, settings).listing(ed, A, ONE)["jobs"] if x["job_id"] == j["job_id"])
    assert done["state"] == "done" and one["failed"] == 0 and one["parts"] >= 3 and one["finish"]["finish"] >= 1, (one, done)
    n = rows(db, A, ONE, "SELECT count(*) AS n FROM ci_documents WHERE state='read'")[0]["n"]
    asked = len(work.web.asked)
    assert n >= 10 and work.do(go(2))["parts"] == 0 and len(work.web.asked) == asked
    with capsys.disabled():
        print("\none pass:", json.dumps({"parts": one["parts"], "pages_read": n, "requests": asked}))


def test_the_schedule_is_made_once_and_a_pass_that_runs_is_not_started_twice(work):
    from temporalio.client import ScheduleOverlapPolicy

    async def go():
        try:
            a, b = await CR.ensure(work.client, work.queue), await CR.ensure(work.client, work.queue, 2)
            d = await work.client.get_schedule_handle(CR.SCHEDULE_ID).describe()
            return a, b, d
        finally:
            await work.client.get_schedule_handle(CR.SCHEDULE_ID).delete()
    a, b, d = work.do(go())
    assert a in ("created", "updated") and b == "updated"
    assert d.schedule.policy.overlap == ScheduleOverlapPolicy.SKIP and d.schedule.spec.intervals[0].every == timedelta(minutes=1)


def test_a_feed_that_a_person_asks_for_is_read_by_the_worker_and_keeps_the_name_of_the_person(c, work, db, settings):
    h = W.h(f"{A}:admin1")
    body = {"node_id": c.node, "name": "School news", "collector": "rss", "url": f"https://{HOST}/feed.xml", "ai_use": "allowed", "terms_url": f"https://{HOST}/terms",
            "terms_reviewed": True, "robots_policy": "allowed", "permission_basis": "public_api_terms"}
    made = c.post(f"/sandbox/v1/clients/{A}/knowledge-sources", headers=h, json=body)
    assert made.status_code == 201, made.text
    src = made.json()
    assert src["collector_enabled"] and src["network_access"] and src["freshness"] == "never_collected"
    r = c.post(f"/sandbox/v1/clients/{A}/knowledge-sources/{src['source_id']}/collect", headers={**h, "Idempotency-Key": "feed-1"}, json={})
    assert r.status_code == 200 and (r.json()["status"], r.json()["new_count"], work.feed.calls) == ("completed", 1, 1), r.text
    again = c.post(f"/sandbox/v1/clients/{A}/knowledge-sources/{src['source_id']}/collect", headers={**h, "Idempotency-Key": "feed-1"}, json={})
    assert again.json()["run_id"] == r.json()["run_id"] and work.feed.calls == 1
    item = rows(db, A, None, "SELECT item_id FROM client_intelligence_items WHERE source_id=:s", s=src["source_id"])[0]["item_id"]
    own = c.post(f"/sandbox/v1/clients/{A}/client-intelligence/{item}/review", headers=h, json={"decision": "approve"})
    assert (own.status_code, own.json()["error_code"]) == (403, "SELF_APPROVAL")

    # paused: the worker refuses in its own words, and the page says the same
    base = f"/sandbox/v1/clients/{A}/knowledge-sources/{src['source_id']}"
    assert c.post(f"{base}/status", headers=h, json={"status": "paused"}).status_code == 200
    no = c.post(f"{base}/collect", headers=h, json={})
    assert (no.status_code, no.json()["error_code"]) == (409, "SOURCE_NOT_ACTIVE"), no.text

    # the same through a schedule: the core worker's workflow gives it to this queue
    req = KS.KnowledgeFireRequest(A, "client", src["source_id"], (datetime.now(timezone.utc) + timedelta(hours=1)).replace(microsecond=0).isoformat(), "wf")
    got = FC.hand_over("knowledge_scheduled", req.__dict__)
    assert (got.run["outcome"], got.run["reason"], got.run["slot"]) == ("refused", "SOURCE_NOT_ACTIVE", req.slot) and work.feed.calls == 1


def test_when_the_worker_does_not_answer_the_page_says_so(monkeypatch):
    monkeypatch.setenv("BN_RESEARCH_QUEUE", f"proto-nobody-{secrets.token_hex(3)}")
    with pytest.raises(FC.HandOverFailed):
        FC.hand_over("knowledge", {"tenant_id": "t", "source_id": "s"}, wait_s=2)

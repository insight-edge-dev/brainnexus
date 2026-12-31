"""Mission 48, fault scenario R3.17: a recurring schedule whose list of subjects is used up (PROPOSED, beyond RC4).

Throwaway database, mock providers. The schedule fires as the scheduler does it; nothing is generated for a subject that is planned already.
``xfail(strict)`` marks an expected result the product does not give yet.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as M
from brain_nexus.tests.m43_automation_support import AU, ok
from brain_nexus.workflows.automation import definition as D
from brain_nexus.workflows.automation.execution import runner_executor
from brain_nexus.workflows.automation.store import AutomationStore

W = M.world("m48tp", 1)
A = W.clients[0]
BR = f"{A}-one"
FACTS = (("Feed the starter", "Feed a sourdough starter with equal weights of flour and water before baking bread."),
         ("Bread dough hydration", "Hydration is the weight of water divided by the weight of flour in bread dough."))


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp = pytest.MonkeyPatch()
    for k, v in (("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m48tp-runs"))), ("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m48tp-media"))),
                 ("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m48tp-cfg") / "absent.json")), ("BN_AUTOMATION_TEMPORAL_SYNC", "0")):
        mp.setenv(k, v)
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        M.set_up(client, W, A, S.seed(client, W), S.BAKING, S.SOURDOUGH, FACTS)
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def used_up(c):
    """A daily schedule with one subject: the first day makes it, the next three find nothing left. (schedule id, automation id, runs)"""
    svc = c.app.state.sandbox
    store = AutomationStore(svc.db, svc.settings)
    aid = M.automation(c, W, A, "whatsapp_educational", name="One subject", topic_rotation=["Proofing baskets"])
    s = ok(c.post(f"{AU}/{aid}/schedules", headers=W.h(f"{BR}:editor"), json={"kind": "daily", "spec": {"times": ["11:00"]}, "timezone": "UTC"}), 201)
    first, out = datetime.fromisoformat(s["next_run_at"]), []
    for day in range(4):
        slot = first + timedelta(days=day)
        got = store.fire(A, s["schedule_id"], slot, now=slot + timedelta(minutes=1), executor_factory=lambda p: runner_executor(svc, c.app, p))
        out.append(ok(c.get(f"{AU}/runs/{got['run_id']}", headers=W.h(f"{BR}:editor"))))
    return s["schedule_id"], aid, out


def test_r3_17_a_list_holds_at_most_twenty_subjects():
    twenty = [f"Subject {i}" for i in range(20)]
    assert len(D.AutomationSettings.model_fields["topic_rotation"].metadata) and D.template_definition("whatsapp_educational", topic_rotation=twenty)
    with pytest.raises(ValueError):
        D.AutomationSettings(content_format="x", topic_rotation=[*twenty, "One more"])


def test_r3_17_with_no_subject_left_every_run_is_held_and_nothing_is_made(used_up):
    _, _, runs = used_up
    assert [r["status"] for r in runs] == ["awaiting_approval", "held", "held", "held"]
    for r in runs[1:]:
        result = r["run"]["detail"].get("result") or {}
        assert not result.get("waiting_for") and "PLANNED" in str(r), r  # no piece, and the reason is said


SAYS = ("status_reason", "degraded", "last_skipped")  # where a schedule can say why it starts nothing (the last one: mission/m48-topics)


@pytest.mark.xfail(strict=True, raises=(AssertionError, pytest.fail.Exception),
                   reason="M48 defect: a schedule without a subject left stays active and fires on; nothing shows it as paused or degraded")
def test_r3_17_the_schedule_itself_says_that_it_has_no_subject_left(c, used_up):
    sid, _, _ = used_up
    s = ok(c.get(f"{AU}/schedules/{sid}", headers=W.h(f"{BR}:editor")))
    row = s.get("schedule") or s
    assert row["status"] != "active" or any(row.get(k) for k in SAYS), {k: row.get(k) for k in ("status", "consecutive_failures", *SAYS)}

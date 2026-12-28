"""Mission 43: a media worker that is slow to save its outputs keeps heartbeating (DB-free; sandbox, pre-T00).

Found through ``test_killed_media_worker_mid_presenter_timeline...`` under load: the commit (write every output, read it
back, write the record) sent no heartbeat, so a commit longer than the heartbeat timeout made Temporal cancel a healthy
worker and start a second attempt."""

from __future__ import annotations

import time

import pytest

from brain_nexus.media import media_job_exec as X
from brain_nexus.media.store import Provenance
from brain_nexus.workflows import media_activities as MA

SLOW_S = 1.2


@pytest.fixture
def run(monkeypatch, tmp_path):
    from temporalio.testing import ActivityEnvironment

    monkeypatch.setenv("BN_ENV", "test")
    monkeypatch.setenv("BN_MEDIA_STORE_BACKEND", "local")
    monkeypatch.setenv("BN_MEDIA_STORE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("BN_MEDIA_SCRATCH_DIR", str(tmp_path / "scratch"))

    def handler(job_type, params, internal, ctx, prog):
        rec = ctx.store.put(ctx.tenant_id, ctx.brand_id, b"output bytes", Provenance(source="synthetic", synthetic=True),
                            label="out.txt")
        return {"ok": True}, rec.sha256

    monkeypatch.setattr(X, "run_handler", handler)
    inp = MA.MediaJobExecInput(job_id="00000000-0000-4000-8000-000000000001", attempt=1, tenant_id="t-hb",
                               brand_id="b-hb", job_type="static", params={}, internal={}, actor_id="actor-hb",
                               correlation_id="corr-hb", as_of="2026-12-25", heartbeat_s=0.1)
    beats: list[tuple[float, dict]] = []

    def go():
        beats.clear()
        env = ActivityEnvironment()
        env.on_heartbeat = lambda *d: beats.append((time.monotonic(), d[0]))
        return env.run(MA.media_job_execute, inp)

    return go, beats


def _longest_gap(beats) -> float:
    at = [t for t, _ in beats]
    return max(b - a for a, b in zip(at, at[1:]))


def test_a_slow_commit_and_a_slow_reuse_check_keep_heartbeating(run, monkeypatch):
    go, beats = run
    commit, load = X.StagedStore.commit, X.load_commit
    monkeypatch.setattr(X.StagedStore, "commit", lambda self, *a: (time.sleep(SLOW_S), commit(self, *a))[1])
    first = go()
    assert first.status == "SUCCEEDED" and first.reused is False
    assert sum(d["stage"] == "committing" for _, d in beats) >= 5
    assert _longest_gap(beats) < SLOW_S / 2

    monkeypatch.setattr(X, "load_commit", lambda *a: (time.sleep(SLOW_S), load(*a))[1])
    again = go()  # the retry: verifying a large stored output is slow too
    assert again.reused is True and again.output_sha256 == first.output_sha256
    assert _longest_gap(beats) < SLOW_S / 2


def test_a_failed_commit_still_fails_and_stops_the_heartbeat(run, monkeypatch):
    go, beats = run

    def broken(self, *a):
        time.sleep(0.3)
        raise OSError("disk full")

    monkeypatch.setattr(X.StagedStore, "commit", broken)
    with pytest.raises(OSError, match="disk full"):
        go()
    n = len(beats)
    time.sleep(0.4)
    assert len(beats) == n

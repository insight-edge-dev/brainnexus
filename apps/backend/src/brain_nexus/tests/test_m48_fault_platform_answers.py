"""Mission 48, fault scenarios: what one platform answers never harms another platform or the budget of tries (PROPOSED, beyond RC4).

Scenario IDs: R2.2, R2.4, R3.12, R3.16. The stand-in for Google of Mission 39 and the stand-in gateway for WhatsApp; no network.
A test marked ``xfail(strict)`` writes down the expected result of the specification where the product does something else today; it
fails loudly as soon as the product is right, so that the mark is taken away.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import pytest

from brain_nexus.publishing.youtube.transport import TransportResponse
from brain_nexus.tests.test_m39_yt_api import H, _account, _connect, _submit, env  # noqa: F401 (fixture)

JOBS = "/sandbox/v1/publishing/jobs"


def job_of(env, admin_engine, name: str) -> tuple[str, str]:  # noqa: F811
    """A connected channel of its own and one waiting job."""
    aid = _account(admin_engine, f"m48-{name}-{uuid.uuid4().hex[:6]}")
    assert _connect(env["client"], env["mock"], aid)[1].status_code == 200
    return aid, _submit(env["client"], aid, sha=env["assets"].add(os.urandom(1000))).json()["job_id"]


def run(env, job: str) -> dict:  # noqa: F811
    r = env["client"].post(f"{JOBS}/{job}/execute", headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def wait_s(r: dict) -> float:
    return (datetime.fromisoformat(r["next_attempt_at"]) - datetime.now(UTC)).total_seconds()


@pytest.mark.parametrize(("status", "reason", "state", "code"), [
    (400, "invalidVideoMetadata", "FAILED_TERMINAL", "BAD_REQUEST"),
    (403, "forbidden", "FAILED_TERMINAL", "PERMISSION_DENIED"),
    (403, "quotaExceeded", "FAILED_RETRYABLE", "QUOTA_EXCEEDED"),
    (400, "uploadLimitExceeded", "FAILED_RETRYABLE", "QUOTA_EXCEEDED"),
    (429, "rateLimitExceeded", "FAILED_RETRYABLE", "RATE_LIMITED"),
    (500, "backendError", "FAILED_RETRYABLE", "TEMPORARY_UNAVAILABLE"),
    (503, "backendError", "FAILED_RETRYABLE", "TEMPORARY_UNAVAILABLE"),
])
def test_r3_12_every_answer_of_youtube_before_the_upload_has_its_own_end(env, admin_engine, monkeypatch, status, reason, state, code):  # noqa: F811
    """R3.12: malformed or refused requests are not repeated, a full quota waits, a fault of the platform is tried again later. No video in any case."""
    mock = env["mock"]
    _, job = job_of(env, admin_engine, "answer")
    before = mock.inserted
    monkeypatch.setattr(mock, "_upload_init", lambda *a: mock._err(status, reason))
    r = run(env, job)
    assert (r["state"], r["last_code"], r["platform_ref"], r["attempts"]) == (state, code, None, 1), r
    assert mock.inserted == before
    if state == "FAILED_RETRYABLE":
        assert wait_s(r) > 0
        assert env["client"].post(f"{JOBS}/{job}/execute", headers=H).json()["error_code"] == "RETRY_NOT_DUE"


def test_r3_12_a_full_quota_at_the_upload_waits_for_the_new_day_of_the_platform(env, admin_engine, monkeypatch):  # noqa: F811
    from brain_nexus.publishing.youtube.adapter import _seconds_to_pt_midnight

    mock = env["mock"]
    _, job = job_of(env, admin_engine, "quota")
    monkeypatch.setattr(mock, "_upload_init", lambda *a: mock._err(403, "quotaExceeded"))
    left = _seconds_to_pt_midnight(datetime.now(UTC))
    assert wait_s(run(env, job)) >= left - 60


@pytest.mark.xfail(strict=True, raises=(AssertionError, pytest.fail.Exception), reason="M48 defect: a full quota at the channel check is retried after seconds, not after the reset of the quota")
def test_r3_12_a_full_quota_at_the_channel_check_waits_for_the_new_day_too(env, admin_engine, monkeypatch):  # noqa: F811
    from brain_nexus.publishing.youtube.adapter import _seconds_to_pt_midnight

    mock = env["mock"]
    _, job = job_of(env, admin_engine, "quota-check")
    monkeypatch.setattr(mock, "_channels", lambda *a: mock._err(403, "quotaExceeded"))
    left = _seconds_to_pt_midnight(datetime.now(UTC))
    r = run(env, job)
    assert r["last_code"] == "QUOTA_EXCEEDED" and wait_s(r) >= left - 60, (r["last_code"], r["next_attempt_at"])


@pytest.mark.xfail(strict=True, raises=(AssertionError, pytest.fail.Exception), reason="M48 defect: a refused permission at the channel check is tried again instead of being held for a person")
def test_r3_12_a_refused_permission_at_the_channel_check_is_not_repeated(env, admin_engine, monkeypatch):  # noqa: F811
    mock = env["mock"]
    _, job = job_of(env, admin_engine, "perm-check")
    monkeypatch.setattr(mock, "_channels", lambda *a: mock._err(403, "forbidden"))
    assert run(env, job)["state"] in ("HELD", "FAILED_TERMINAL")


def answered(status: int, retry_after: str) -> TransportResponse:
    return TransportResponse(status, {"Content-Type": "application/json", "Retry-After": retry_after},
                             b'{"error": {"code": 429, "errors": [{"reason": "rateLimitExceeded"}]}}')


@pytest.mark.xfail(strict=True, raises=(AssertionError, pytest.fail.Exception), reason="M48 defect: the YouTube client does not read Retry-After; it waits by its own rule only")
def test_r2_2_the_pause_the_platform_asks_for_is_kept(env, admin_engine, monkeypatch):  # noqa: F811
    mock = env["mock"]
    _, job = job_of(env, admin_engine, "pause")
    monkeypatch.setattr(mock, "_upload_init", lambda *a: answered(429, "7200"))
    assert wait_s(run(env, job)) >= 7100


@pytest.mark.parametrize("value", ["", "soon", "-5", "NaN", "inf", "9" * 400, "Wed, 99 Foo 2026 99:99:99 GMT", "\x00\x01"])
def test_r3_16_a_malformed_pause_never_breaks_or_skips_the_pause(env, admin_engine, monkeypatch, value):  # noqa: F811
    """R3.16: whatever stands in the header, there is one attempt, a finite positive pause, and no video."""
    mock = env["mock"]
    _, job = job_of(env, admin_engine, "odd")
    before = mock.inserted
    monkeypatch.setattr(mock, "_upload_init", lambda *a: answered(429, value))
    r = run(env, job)
    assert (r["state"], r["last_code"], r["attempts"]) == ("FAILED_RETRYABLE", "RATE_LIMITED", 1) and mock.inserted == before
    assert 0 < wait_s(r) <= 90000


@pytest.mark.parametrize("body", [b"", b"<html>busy</html>", b"[]", b'{"error": null}', b'{"error": {"errors": null}}', b'{"error": {"errors": ["x"]}}', b"\xff\xfe\x00"])
def test_r3_16_an_answer_that_is_no_proper_answer_is_a_fault_and_never_a_success(env, admin_engine, monkeypatch, body):  # noqa: F811
    mock = env["mock"]
    _, job = job_of(env, admin_engine, "odd-body")
    before = mock.inserted
    monkeypatch.setattr(mock, "_upload_init", lambda *a: TransportResponse(503, {}, body))
    r = run(env, job)
    assert (r["state"], r["platform_ref"]) == ("FAILED_RETRYABLE", None) and mock.inserted == before, r


def test_r2_4_mixed_results_stay_each_on_its_own(env, admin_engine, monkeypatch):  # noqa: F811
    """R2.4: one published, one unknown, one refused, one WhatsApp post that waits for a person. Repeating the whole set sends nothing twice:
    only the job that may be repeated moves, and each keeps its own state."""
    c, mock = env["client"], env["mock"]
    (_, good), (_, lost), (_, bad) = (job_of(env, admin_engine, n) for n in ("mix-a", "mix-b", "mix-c"))
    wa = _account(admin_engine, f"m48-mix-wa-{uuid.uuid4().hex[:6]}", platform="whatsapp")
    words = f"m48 {uuid.uuid4()}"
    r = c.post(JOBS, headers={**H, "Idempotency-Key": f"k-{uuid.uuid4()}"}, json={
        "account_id": wa, "asset_sha256": env["assets"].add(words.encode()), "format": "channel_update",
        "content": {"text": words, "media_type": "none"}, "content_version": 1})
    assert r.status_code == 201, r.text
    post, before = r.json()["job_id"], mock.inserted
    assert run(env, good)["state"] == "PUBLISHED"
    monkeypatch.setattr(mock, "fail_final_response", 1)
    monkeypatch.setattr(mock, "fail_status_queries", 99)
    assert run(env, lost)["state"] == "RECONCILE_REQUIRED"
    with monkeypatch.context() as m:
        m.setattr(mock, "_upload_init", lambda *a: mock._err(400, "invalidVideoMetadata"))
        assert run(env, bad)["state"] == "FAILED_TERMINAL"
    assert run(env, post)["state"] == "RECONCILE_REQUIRED"  # a work order for a person, nothing is sent
    states = {j: c.get(f"{JOBS}/{j}", headers=H).json()["state"] for j in (good, lost, bad, post)}
    assert states == {good: "PUBLISHED", lost: "RECONCILE_REQUIRED", bad: "FAILED_TERMINAL", post: "RECONCILE_REQUIRED"}
    assert mock.inserted == before + 2  # the published one and the one whose answer was lost
    for j, state in states.items():  # everything again: whatever the answer is, no state changes and no video is made
        again = c.post(f"{JOBS}/{j}/execute", headers=H)
        assert again.status_code == 409 or again.json()["state"] == state, again.text
    assert mock.inserted == before + 2
    assert {j: c.get(f"{JOBS}/{j}", headers=H).json()["state"] for j in states} == states
    monkeypatch.setattr(mock, "fail_status_queries", 0)  # YouTube answers again: found, not uploaded a second time
    assert c.post(f"{JOBS}/{lost}/reconcile", headers=H).json()["state"] == "PUBLISHED" and mock.inserted == before + 2
    assert c.get(f"{JOBS}/{post}", headers=H).json()["state"] == "RECONCILE_REQUIRED"


def test_r2_2_a_platform_that_is_slow_does_not_stop_the_other_platform(env, admin_engine, monkeypatch):  # noqa: F811
    """R2.2: YouTube answers 429; the WhatsApp job of the same brand is handed to a person as always, in the meantime."""
    c, mock = env["client"], env["mock"]
    _, slow = job_of(env, admin_engine, "slow")
    monkeypatch.setattr(mock, "_upload_init", lambda *a: mock._err(429, "rateLimitExceeded"))
    assert run(env, slow)["state"] == "FAILED_RETRYABLE"
    wa, words = _account(admin_engine, f"m48-slow-wa-{uuid.uuid4().hex[:6]}", platform="whatsapp"), f"m48 {uuid.uuid4()}"
    r = c.post(JOBS, headers={**H, "Idempotency-Key": f"k-{uuid.uuid4()}"}, json={
        "account_id": wa, "asset_sha256": env["assets"].add(words.encode()), "format": "channel_update",
        "content": {"text": words, "media_type": "none"}, "content_version": 1}).json()
    done = run(env, r["job_id"])
    assert (done["state"], done["last_code"]) == ("RECONCILE_REQUIRED", "MANUAL_WORK_ORDER_ISSUED")

"""Mission 45: when a workflow cannot run, the answer says whether the workflow server is away, and the log keeps the cause."""

from __future__ import annotations

import asyncio
import socket

import pytest

from brain_nexus.sandbox.service import SandboxError, SandboxService
from brain_nexus.workflows.worker import WorkflowServerUnreachable, connect


def _refusal(fn) -> SandboxError:
    with pytest.raises(SandboxError) as e:
        SandboxService._brain_call(None, fn)
    assert (e.value.status, e.value.error_code, e.value.retryable) == (503, "WORKFLOW_UNAVAILABLE", True)
    return e.value


def test_a_workflow_server_that_does_not_answer_is_named(monkeypatch, caplog):
    with socket.socket() as s:  # bound and not listening: nobody else can answer on this port
        s.bind(("127.0.0.1", 0))
        monkeypatch.setenv("BN_TEMPORAL_TARGET", f"127.0.0.1:{s.getsockname()[1]}")
        e = _refusal(lambda: asyncio.run(connect()))
    assert e.message == "central brain could not run: the workflow server does not answer"
    assert isinstance(e.__cause__, WorkflowServerUnreachable)
    assert "Failed client connect" in caplog.text and "127.0.0.1" not in e.message


def test_another_failure_keeps_its_type_and_its_words_stay_in_the_log(caplog):
    def broken():
        raise RuntimeError("can't start new thread")

    e = _refusal(broken)
    assert e.message == "central brain could not run: RuntimeError"
    assert "can't start new thread" in caplog.text and "new thread" not in e.message

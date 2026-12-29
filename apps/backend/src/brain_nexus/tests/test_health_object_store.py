"""An installation that keeps its media on its own volume or at Cloudinary has no object store. The health answer must not
call it half broken for that, and must still say so where media is kept in one."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from brain_nexus.sandbox import service as S


class _Conn:
    def execute(self, *_a, **_k):
        return None


def _health(monkeypatch, env: str, backend: str | None, open_ports: set[int]) -> dict:
    monkeypatch.delenv("BN_MEDIA_STORE_BACKEND", raising=False)
    if backend:
        monkeypatch.setenv("BN_MEDIA_STORE_BACKEND", backend)
    monkeypatch.setattr(S, "_port_open", lambda _host, port, *_a, **_k: port in open_ports)
    rc = SimpleNamespace(env=env, temporal_host_port=lambda: ("t", 1), objectstore_host_port=lambda: ("o", 2), watchdog_host_port=lambda: ("w", 3))
    svc = SimpleNamespace(db=SimpleNamespace(scoped=lambda *_a: nullcontext(_Conn())), settings=SimpleNamespace(runtime=rc),
                          worker_probe=lambda: SimpleNamespace(read=lambda: ("ok", True)))
    return S.SandboxService.system_health(svc)


@pytest.mark.parametrize("backend", [None, "local", "cloudinary"])
@pytest.mark.parametrize("env", ["staging", "production"])
def test_a_server_without_an_object_store_is_not_half_broken(monkeypatch, env, backend):
    h = _health(monkeypatch, env, backend, {1})
    assert (h["status"], h["objectstore"]) == ("ok", "not used")


def test_a_server_that_keeps_media_in_one_reports_it(monkeypatch):
    down = _health(monkeypatch, "production", "s3", {1})
    assert (down["status"], down["objectstore"]) == ("degraded", "unavailable")
    up = _health(monkeypatch, "production", "s3", {1, 2})
    assert (up["status"], up["objectstore"]) == ("ok", "ok")


def test_other_failures_still_count_and_a_development_computer_asks_as_before(monkeypatch):
    assert _health(monkeypatch, "staging", "cloudinary", set())["status"] == "degraded"  # the workflow engine is away
    assert _health(monkeypatch, "development", None, {1})["objectstore"] == "unavailable"

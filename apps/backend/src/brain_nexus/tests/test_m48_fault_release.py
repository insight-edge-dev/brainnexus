"""Mission 48, fault scenarios: a failing test is never reported as success, and a program meets a database of another version (PROPOSED).

Scenario IDs: R3.8, R3.13. No network. The program is started against the throwaway database only.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator

REPO = Path(__file__).resolve().parents[5]


def shell() -> str:
    """The shell of Git on Windows: ``bash`` on the path may be that of another system."""
    git = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git" / "bin" / "bash.exe"
    return str(git) if os.name == "nt" and git.exists() else "bash"


@pytest.mark.parametrize(("body", "ok"), [("assert True", True), ("assert False", False), ("raise RuntimeError('x')", False)])
def test_r3_8_the_runner_of_the_repository_gives_the_result_of_the_tests_on(tmp_path, body, ok):
    """The end of ``test_backend`` in ``dev.sh`` is taken as it stands and run on a planted test: its exit code is that of pytest."""
    src = (REPO / "dev.sh").read_text(encoding="utf-8")
    fn = src[src.index("test_backend() {"):]
    fn = fn[:fn.index("\n}\n") + 3]
    assert "set -euo pipefail" in src and "|| true" not in fn
    (tmp_path / "test_planted.py").write_text(f"def test_planted():\n    {body}\n", encoding="utf-8")
    script = ("set -euo pipefail\nsay() { :; }\nci_pg_start() { :; }\nci_temporal_start() { :; }\nci_pg_stop() { :; }\nci_temporal_stop() { :; }\n"
              "py() { printf '%s' \"$BN_PLANTED_PY\"; }\nCI_PG_PORT=0 CI_TEMPORAL_PORT=0 CI_ENV_FILE=none BACKEND=\"$BN_PLANTED\"\n"
              + fn + "test_backend test_planted.py\necho REACHED\n")
    (tmp_path / "run.sh").write_text(script, encoding="utf-8", newline="\n")
    tmp = tmp_path / "t"
    tmp.mkdir()
    r = subprocess.run([shell(), (tmp_path / "run.sh").as_posix()], capture_output=True, text=True, timeout=120, check=False, cwd=tmp_path,
                       env={**os.environ, "BN_PLANTED": tmp_path.as_posix(), "BN_PLANTED_PY": Path(sys.executable).as_posix(), "BN_TEST_TMP_ROOT": tmp.as_posix()})
    assert (r.returncode == 0, "REACHED" in r.stdout) == (ok, ok), (r.returncode, r.stdout[-600:], r.stderr[-600:])


@pytest.fixture
def other_version(admin_engine):
    """The database says it is one step older than this program."""
    with admin_engine.begin() as c:
        was = c.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        c.execute(text("UPDATE alembic_version SET version_num='0001_m48_other'"))
    yield
    with admin_engine.begin() as c:
        c.execute(text("UPDATE alembic_version SET version_num=:v"), {"v": was})


@pytest.mark.xfail(strict=True, raises=(AssertionError, pytest.fail.Exception), reason="M48 defect: neither /readyz nor the start of a program compares the version of the database with the one it was built for")
def test_r3_13_a_program_is_not_ready_on_a_database_of_another_version(db, settings, other_version):
    r = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator({}))).get("/readyz")
    assert r.status_code == 503, (r.status_code, r.text[:300])

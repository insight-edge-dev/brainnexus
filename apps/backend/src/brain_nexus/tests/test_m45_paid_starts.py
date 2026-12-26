"""Mission 45: the command that gives a person the code for paid starts. Fake terminal, fake database, no money."""

from __future__ import annotations

import io
import re
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import paid_starts as cmd  # noqa: E402

from brain_nexus.core.human_session import AGENT_MARKERS  # noqa: E402

ARGS = ["code", "--client", "client-1", "--person", "olga@example.test", "--name", "Olga Owner"]


class _Tty(io.StringIO):
    def isatty(self):
        return True


class _Db:
    """Keeps what was written; ``known``: is there such a client."""

    def __init__(self, known=True):
        self.known, self.rows = known, []

    @contextmanager
    def scoped(self, *_a):
        yield self

    def execute(self, sql, args):
        if str(sql).lstrip().startswith("INSERT"):
            self.rows.append(args)
        return self

    def first(self):
        return (1,) if self.known else None


def _run(args=ARGS, *, env=None, tty=True, typed=None, db=None):
    out, db = _Tty() if tty else io.StringIO(), db or _Db()

    def answer(_prompt):
        line = next(x.strip() for x in out.getvalue().splitlines() if x.startswith("    I "))
        return line if typed is None else typed

    rc = cmd.main(args, {"stdin": _Tty(), "stdout": out, "environ": env or {}, "input_fn": answer, "db_factory": lambda: (db, None)})
    return rc, out.getvalue(), db


def test_the_marks_of_an_ai_session_reach_the_workers():
    """The clean environment of a worker would hide who started it: ``dev.sh`` hands exactly the known marks on."""
    text = (Path(__file__).resolve().parents[5] / "dev.sh").read_text(encoding="utf-8")
    assert tuple(re.search(r'^AGENT_MARKS="([^"]+)"$', text, re.M).group(1).split()) == AGENT_MARKERS
    assert "for k in $AGENT_MARKS; do" in text


def test_a_person_gets_a_code_and_only_its_hash_is_stored():
    rc, out, db = _run()
    code = next(x.split(": ")[1] for x in out.splitlines() if x.startswith("Your code: "))
    assert rc == 0 and len(db.rows) == 1 and len(code) == 14
    assert code not in str(db.rows) and code.replace("-", "") not in str(db.rows) and db.rows[0]["a"] == "olga@example.test"


@pytest.mark.parametrize("change,code", [
    *(({"env": {m: "1"}}, "AGENT_OR_CI_SESSION") for m in AGENT_MARKERS),
    ({"tty": False}, "INTERACTIVE_TERMINAL_REQUIRED"), ({"typed": "yes"}, "CONFIRMATION_MISMATCH"),
    ({"env": {"BN_ENV": "production"}}, "NOT_ON_A_SERVER"), ({"env": {"BN_ENV": "nowhere"}}, "ENVIRONMENT_UNKNOWN"),
    ({"args": [*ARGS[:-1], "Olga"]}, "FULL_NAME_REQUIRED"), ({"db": _Db(known=False)}, "CLIENT_UNKNOWN")])
def test_everything_else_is_refused_and_writes_nothing(change, code):
    rc, out, db = _run(**change)
    assert rc == cmd.REFUSED and out.strip().splitlines()[-1].startswith(code) and db.rows == []

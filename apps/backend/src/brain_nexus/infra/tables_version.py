"""Do the tables belong to this program (Mission 48, R3.13; sandbox, pre-T00).

After an update that stopped half way, or a return to an older release without its backup, a program and the tables are of two versions. Then the API is not
ready and a worker does not start, instead of writing into tables it does not know. The installer asks the same (``install.example.sh``, check)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from brain_nexus.core.content_items import SCHEMA_REVISION


def problem(db: Any) -> str | None:
    """What does not fit, in words without a value of the server, or ``None``. A database that does not answer raises, as it does elsewhere."""
    with db.engine.connect() as conn:
        if conn.execute(text("SELECT to_regprocedure('public.bn_schema_revision()') IS NULL")).scalar():
            return "the tables of this application are not there yet"
        have = conn.execute(text("SELECT public.bn_schema_revision()")).scalar()
    return None if have == SCHEMA_REVISION else f"the tables are at {have or 'no version'}, this program was made for {SCHEMA_REVISION}"


__all__ = ["problem"]

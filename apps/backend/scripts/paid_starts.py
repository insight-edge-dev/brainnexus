"""``./dev.sh paid-starts code``: the code with which a person proves to be one before money is allowed or spent (Mission 45,
PROPOSED ADR-0076; development installations only).

HUMAN ONLY: an interactive terminal that no AI or CI session started. It shows who asks, reads one typed sentence and prints a
code that is valid for that person and client for at most 12 hours; only its hash is stored. The code alone spends nothing: a
budget has to be allowed and each piece confirmed on the page.

    ./dev.sh paid-starts code --client <client id> --person <the id the page shows> --name "First Last"
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from openai_activation import _db_and_settings, confirm, human_guard  # noqa: E402

ID = re.compile(r"^[^\s\x00-\x1f]{1,128}$")
REFUSED = 3


def main(argv: list[str] | None = None, io: dict[str, Any] | None = None) -> int:
    from sqlalchemy import text

    from brain_nexus.config.environment import DEPLOYED, ConfigError, canonical_env
    from brain_nexus.connectors.activation_b91 import valid_full_name
    from brain_nexus.media.client_spending import CODE_HOURS, new_code

    io = io or {"stdin": sys.stdin, "stdout": sys.stdout, "environ": os.environ, "input_fn": input, "db_factory": _db_and_settings}
    ap = argparse.ArgumentParser(prog="./dev.sh paid-starts", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["code"])
    ap.add_argument("--client", required=True, help="client id, as the page shows it")
    ap.add_argument("--person", required=True, help="your id, as the page shows it")
    ap.add_argument("--name", required=True, help="your first and last name")
    a = ap.parse_args(argv)
    say = lambda s: print(s, file=io["stdout"], flush=True)  # noqa: E731

    def refuse(code: str, why: str) -> int:
        say(f"{code}: {why}")
        return REFUSED

    if (why := human_guard(io["stdin"], io["stdout"], io["environ"])) is not None:
        return refuse(why, "a person runs this in their own terminal; nothing was written")
    try:
        if canonical_env(io["environ"].get("BN_ENV") or "dev") in DEPLOYED:
            return refuse("NOT_ON_A_SERVER", "on a server the sign-in of the person counts; no code is needed")
    except ConfigError:
        return refuse("ENVIRONMENT_UNKNOWN", "BN_ENV names no known environment")
    if not valid_full_name(a.name):
        return refuse("FULL_NAME_REQUIRED", "give your first and last name")
    if not ID.match(a.client) or not ID.match(a.person):
        return refuse("ID_INVALID", "copy client and person from the page")
    db, _settings = io["db_factory"]()
    with db.scoped(a.client) as conn:
        if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": a.client}).first() is None:
            return refuse("CLIENT_UNKNOWN", "there is no such client")
    say(f"\nClient {a.client}, person {a.person}.\nWith the code this person can allow a budget and start paid pieces on the pages, "
        "inside the limits that are allowed there.")
    if (why := confirm("may start paid work", a.name, stdin=io["stdin"], stdout=io["stdout"], environ=io["environ"],
                       input_fn=io["input_fn"])) is not None:
        return refuse(why, "nothing was written")
    code, until = new_code(db, a.client, a.person, a.name)
    say(f"\nYour code: {code}\nValid until {until:%Y-%m-%d %H:%M} UTC (at most {CODE_HOURS} hours). Type it on the page; do not pass it "
        "on.\nAn earlier code of yours is no longer valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""``./dev.sh sandbox away``: an encrypted copy of a backup away from this computer (Mission 45). Guide: docs/operations/BACKUP_AWAY.md.

  status                    what is decided, what is missing, and every copy (reads only)
  key FILE                  HUMAN ONLY: record the PUBLIC key (a file with one to three lines "age1...")
  destination               HUMAN ONLY: approve where the copies go; asks for everything and contacts nothing
  stop                      HUMAN ONLY: end the approval of the destination
  make [BACKUP]             encrypt the newest backup, or the one of that time
  send [BACKUP]             send that copy to the approved destination, read it back and compare it
  look                      read every copy at the destination again and compare it

A private key is never asked for and never taken here. Nothing is deleted here. To open a copy again:
  ./dev.sh sandbox restore-check --encrypted FILE --identity KEYFILE
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from brain_nexus.infra import backup_away as A  # noqa: E402
from openai_activation import confirm, human_guard  # noqa: E402

REFUSED = 3


def _size(n: int) -> str:
    return f"{n / 10**9:.2f} GB" if n >= 10**8 else f"{n / 10**6:.1f} MB"


def status(rec: A.Records, env: Any) -> list[str]:
    s = A.summary(rec.backups, env)
    if s["problem"]:
        return [s["problem"]]
    k, d = s["key"], s["destination"]
    out = [f"Public key: {', '.join(x[:12] + '...' for x in k['keys'])}, recorded by {k['recorded_by']} on {k['recorded_at'][:10]}." if k else
           "Public key: none recorded. Nothing is encrypted.",
           f"Destination: {d['kind']}, {d['address']} ({d['region']}), each copy kept {d['keep_days']} days, approved by {d['approved_by']} on {d['approved_at'][:10]}." if d else
           "Destination: none approved. Nothing is sent.", f"Sending: {'switched on' if s['sending'] else 'switched off'} ({A.SWITCH})."]
    for c in s["copies"]:
        where = f"sent {c['sent_at'][:10]}, keep until {c['keep_until'][:10]}, {'found again' if c['found'] else 'NOT FOUND or changed'} {c['looked_at'][:10]}" if c["sent_at"] else "not sent"
        back = "" if c["returned_at"] is None else f", opened and restored {c['returned_at'][:10]}: {'all fits' if c['returned_ok'] else 'A PROBLEM'}"
        out.append(f"  {c['name']}  {_size(c['bytes'])}  {where}{back}\n    SHA-256 {c['sha256']}\n    holds {', '.join(h['file'] for h in c['holds'])}")
    return out if s["copies"] else [*out, "No encrypted copy exists."]


def main(argv: list[str] | None = None, io: dict[str, Any] | None = None) -> int:
    from brain_nexus.connectors.activation_b91 import valid_full_name

    io = io or {"stdin": sys.stdin, "stdout": sys.stdout, "environ": os.environ, "input_fn": input}
    env, ask = io["environ"], io["input_fn"]
    ap = argparse.ArgumentParser(prog="./dev.sh sandbox away", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["status", "key", "destination", "stop", "make", "send", "look"])
    ap.add_argument("what", nargs="?", help="key: the file with the public key; make and send: the time of a backup")
    a = ap.parse_args(argv)
    say = lambda s: print(s, file=io["stdout"], flush=True)  # noqa: E731

    def person(action: str) -> tuple[str, str]:
        name, reason = " ".join(ask("Your first and last name: ").split()), ask("Why, in one sentence: ").strip()
        if not valid_full_name(name):
            raise A.Refused("FULL_NAME_REQUIRED", "Give your first and last name.")
        if not 5 <= len(reason) <= 300 or A.PRIVATE in reason.upper():
            raise A.Refused("REASON_REQUIRED", "Say why in 5 to 300 characters.")
        if (why := confirm(action, name, stdin=io["stdin"], stdout=io["stdout"], environ=env, input_fn=ask)) is not None:
            raise A.Refused(why, "Nothing was recorded.")
        return name, reason

    try:
        base = env.get(A.DIR_ENV)
        if not base or not Path(base).is_dir():
            raise A.Refused("NO_BACKUP", "There is no folder with backups yet: ./dev.sh sandbox backup")
        rec = A.Records(base)
        if a.command in ("key", "destination", "stop") and (why := human_guard(io["stdin"], io["stdout"], env)) is not None:
            raise A.Refused(why, "A person decides this in their own terminal. Nothing was recorded.")
        if a.command == "status":
            say("\n".join(status(rec, env)))
        elif a.command == "key":
            if not a.what or not Path(a.what).is_file():
                raise A.Refused("NO_KEY_FILE", "Name the file that holds the public key.")
            keys = A.public_keys(Path(a.what).read_text(encoding="utf-8-sig")[:20_000])
            say("Every new copy can be opened only with the private key that belongs to:\n  " + "\n  ".join(keys))
            name, reason = person("hold the private key of these copies")
            rec.add("key", keys=keys, person=name, reason=reason)
            say("Recorded. Copies made before keep the key they were made with.")
        elif a.command == "destination":
            kind = ask("Kind (disk or s3): ").strip().lower()
            address = ask("Folder on the disk, or https://<host of the store>/<bucket>: ").strip().strip('"')
            region = ask("Region of the store, or where the disk is kept: ").strip()
            days = ask("How many days a copy is kept: ").strip()
            d = A.check_destination(kind, address, region, int(days) if days.isdecimal() else 0, rec.backups)
            say(f"\nEncrypted copies of the whole application go to {d['address']} ({d['region']}). Nothing is sent now.")
            name, reason = person("approve this destination")
            rec.add("destination", person=name, reason=reason, **d)
            say(f"Recorded. Copies are sent only while {A.SWITCH}=1 is set.")
        elif a.command == "stop":
            if rec.destination() is None:
                raise A.Refused("NO_DESTINATION", "No destination is approved.")
            name, reason = person("end the approval of this destination")
            rec.add("destination_ended", person=name, reason=reason)
            say("Recorded. Nothing is sent any more. What lies there stays there.")
        elif a.command == "make":
            c = A.make(rec, a.what, env=env)
            say(f"Encrypted: {rec.folder / (c['name'] + '.tar.age')} ({_size(c['bytes'])})\nSHA-256 {c['sha256']}\nThis computer cannot open it again.")
        elif a.command == "send":
            s = A.send(rec, a.what, env=env)
            say(f"Sent, read back and compared: {s['name']} ({_size(s['bytes'])}). Keep until {s['keep_until'][:10]}.")
        else:
            seen = A.look(rec, env=env)
            say("\n".join(f"{x['name']}: {'there and unchanged' if x['found'] else 'NOT FOUND or changed'}" for x in seen) or "No copy was sent to this destination yet.")
            return 0 if all(x["found"] for x in seen) else 2
    except A.Refused as e:
        say(f"{e.code}: {e}")
        return REFUSED
    except EOFError:
        say("CONFIRMATION_NOT_TYPED: Nothing was recorded.")
        return REFUSED
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

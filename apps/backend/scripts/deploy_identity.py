"""The administrators of a staging/production server, from the server itself. PREPARED; production is on HOLD.

  python scripts/deploy_identity.py bootstrap-admin --issuer ISSUER --subject SUB --actor ACTOR_ID --confirm-first-admin
  python scripts/deploy_identity.py request-admin --issuer ISSUER --subject SUB --actor ACTOR_ID --person "FULL NAME" \
      --requested-by "FULL NAME" --reason "..."
  python scripts/deploy_identity.py confirm-admin --request REQUEST_ID --confirmed-by "FULL NAME"
  python scripts/deploy_identity.py end-sessions --actor ACTOR_ID --by "FULL NAME" --reason "..."

``bootstrap-admin``: the first administrator, one time only; refuses if one exists or ever existed.

``request-admin`` (Mission 45, PROPOSED): asks for a further one. It gives nothing. An existing platform administrator
confirms or refuses it in the application (Administration page). If the existing one is lost, ``confirm-admin`` does it here:
a second person types their own name; neither the person who asked nor the new administrator can confirm, and while an
administrator who could answer exists it opens 24 hours after the request. Nobody makes themselves an administrator.

``end-sessions``: ends every open session of a platform administrator at once, in every organization. The account stays: stop
the person at the sign-in provider too, or let another administrator remove them.

ISSUER must equal the configured BN_OIDC_ISSUER; SUB is the person's exact ``sub`` at that provider. Every command writes its
audit record in the same transaction, uses the application database role (never the migration credentials) and prints no
subject and no secret. The names are what the person at the server typed: recorded, not proven. A request or a confirmation is
typed by a person: refused in an AI or CI session. Exit codes: 0 done, 2 refused.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

ACTOR = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
AGENT_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_AGENT_SDK", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED",
                 "CURSOR_AGENT", "AIDER_MODEL", "GITHUB_ACTIONS", "CI")
BY_A_PERSON = ("request-admin", "confirm-admin")


def _args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    first, more = sub.add_parser("bootstrap-admin"), sub.add_parser("request-admin")
    for p in (first, more):
        p.add_argument("--issuer", required=True)
        p.add_argument("--subject", required=True)
        p.add_argument("--actor", required=True)
    first.add_argument("--confirm-first-admin", action="store_true")
    more.add_argument("--person", required=True, help="full name of the new administrator")
    more.add_argument("--requested-by", required=True, help="your full name")
    more.add_argument("--reason", required=True)
    second = sub.add_parser("confirm-admin")
    second.add_argument("--request", required=True)
    second.add_argument("--confirmed-by", required=True, help="your full name")
    end = sub.add_parser("end-sessions")
    end.add_argument("--actor", required=True)
    end.add_argument("--by", required=True, help="your full name")
    end.add_argument("--reason", required=True)
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    a = _args(argv)
    from brain_nexus.config.environment import DEPLOYED, ConfigError, bootstrap_environment
    from brain_nexus.config.settings import load_settings
    from brain_nexus.core.audit import AuditUnavailable
    from brain_nexus.core.identity_admin import AdminError, bootstrap_platform_admin
    from brain_nexus.core.oidc import load_oidc_config
    from brain_nexus.core.platform_admins import WAIT_HOURS, PlatformAdmins
    from brain_nexus.infra.db import Database

    def refuse(why: str) -> int:
        print(f"REFUSED: {why}", file=sys.stderr)
        return 2

    try:
        s, src = load_settings(), bootstrap_environment()
        if s.env not in DEPLOYED:
            return refuse(f"staging/production only (BN_ENV={s.env}); development uses ./dev.sh idp seed")
        if a.command in BY_A_PERSON and any(os.environ.get(m) for m in AGENT_MARKERS):
            return refuse("a person asks for and confirms a platform administrator; this is an AI or CI session")
        if a.command == "bootstrap-admin" and not a.confirm_first_admin:
            return refuse("this gives one person full platform administration; add --confirm-first-admin")
        if a.command in ("bootstrap-admin", "request-admin"):
            if a.issuer != (src.get("BN_OIDC_ISSUER") or ""):
                return refuse("--issuer is not the configured BN_OIDC_ISSUER")
            if not ACTOR.match(a.actor) or not a.subject.strip() or a.subject != a.subject.strip() or len(a.subject) > 255:
                return refuse("--actor or --subject is malformed")
            # discovery is not fetched: only the role map is needed, and the endpoints may come from the provider
            dead = {k: a.issuer.rstrip("/") + "/unused" for k in ("authorization_endpoint", "token_endpoint", "jwks_uri")}
            cfg = load_oidc_config(src, discovered=dead)
            if cfg is None or not any("platform_admin" in r for r in cfg.role_mapping.internal.values()):
                return refuse("BN_OIDC_ROLE_MAP gives no provider group the role platform_admin: this person could not sign in")
        db = Database(s.app_dsn())
        try:
            admins = PlatformAdmins(db, s)
            if a.command == "bootstrap-admin":
                out = {"created": True, **bootstrap_platform_admin(db, s, issuer=a.issuer, subject=a.subject, actor_id=a.actor)}
            elif a.command == "request-admin":
                r = admins.ask(issuer=a.issuer, subject=a.subject, actor_id=a.actor, person_name=a.person,
                               requested_by=a.requested_by, reason=a.reason)
                out = {"requested": True, "created": False, "request_id": r["request_id"], "actor_id": r["actor_id"],
                       "expires_at": r["expires_at"].isoformat(),
                       "next": "a platform administrator confirms it in the application, page Administration; "
                               + ("if none can, a second person runs confirm-admin "
                                  + (f"after {WAIT_HOURS} hours" if r["able_to_act"] else "now"))}
            elif a.command == "confirm-admin":
                out = {"created": True, **admins.confirm_on_server(a.request, confirmed_by=a.confirmed_by)}
            else:
                out = {"ended_sessions": admins.end_sessions(actor_id=a.actor, by=a.by, reason=a.reason), "actor_id": a.actor}
        finally:
            db.dispose()
    except (AdminError, ConfigError) as e:
        return refuse(str(e))
    except AuditUnavailable:
        return refuse("the audit key is not available; nothing was changed")
    print(json.dumps({"environment": s.env, **out}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""The first administrator of a staging/production server. One time only. PREPARED; production is on HOLD.

  python scripts/deploy_identity.py bootstrap-admin --issuer ISSUER --subject SUB --actor ACTOR_ID --confirm-first-admin

ISSUER must equal the configured BN_OIDC_ISSUER; SUB is the person's exact ``sub`` at that provider. Writes one human
``platform_admin`` membership in the operator tenant and its audit record (``core.identity_admin.
bootstrap_platform_admin``), and refuses if one exists or ever existed. Everybody else is added in the application.
Uses the application database role (never the migration credentials). Prints no subject and no secret.
Exit codes: 0 created, 2 refused.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

ACTOR = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=["bootstrap-admin"])
    ap.add_argument("--issuer", required=True)
    ap.add_argument("--subject", required=True)
    ap.add_argument("--actor", required=True)
    ap.add_argument("--confirm-first-admin", action="store_true")
    a = ap.parse_args(argv)
    from brain_nexus.config.environment import DEPLOYED, ConfigError, bootstrap_environment
    from brain_nexus.config.settings import load_settings
    from brain_nexus.core.identity_admin import AdminError, bootstrap_platform_admin
    from brain_nexus.core.oidc import load_oidc_config
    from brain_nexus.infra.db import Database

    def refuse(why: str) -> int:
        print(f"REFUSED: {why}", file=sys.stderr)
        return 2

    try:
        s, src = load_settings(), bootstrap_environment()
        if s.env not in DEPLOYED:
            return refuse(f"staging/production only (BN_ENV={s.env}); development uses ./dev.sh idp seed")
        if not a.confirm_first_admin:
            return refuse("this gives one person full platform administration; add --confirm-first-admin")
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
            out = bootstrap_platform_admin(db, s, issuer=a.issuer, subject=a.subject, actor_id=a.actor)
        finally:
            db.dispose()
    except (AdminError, ConfigError) as e:
        return refuse(str(e))
    print(json.dumps({"environment": s.env, "created": True, **out}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

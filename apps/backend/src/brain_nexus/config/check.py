"""Configuration verification: ``python -m brain_nexus.config.check [--require-provider-key]``.

Prints one JSON report: environment, files read, and for every documented variable whether it is set and
from which layer. Then the startup validation result and the provider-credential presence. **Never a value.**
Mission 39 lane I: a ``hardening`` section (Temporal mTLS, metrics exposure, tombstone ledger local + off-host,
provider present-or-disabled); any refusal there makes the report invalid (exit 1).
Makes no network call and opens no database connection. Exit codes: 0 valid, 1 invalid, 2 a required item absent.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from brain_nexus.config import environment as E

# Documented variables (docs/operations/CONFIGURATION.md). Secrets are marked so the report can say so.
VARIABLES: dict[str, bool] = {  # name -> is_secret
    "BN_ENV": False, "BN_INSTALLED_AS": False,
    "BN_PG_HOST": False, "BN_PG_PORT": False, "BN_DB_NAME": False, "BN_DB_OWNER_ROLE": False,
    "BN_DB_APP_ROLE": False, "BN_PROTO_APP_PASSWORD": True,
    "POSTGRES_USER": False, "POSTGRES_PASSWORD": True, "POSTGRES_DB": False, "POSTGRES_PORT": False,
    "BN_PROTO_AUDIT_HMAC_KEY": True, "BN_PROTO_AUDIT_KEY_ID": False,
    "BN_TEMPORAL_TARGET": False, "BN_TEMPORAL_NAMESPACE": False, "BN_OBJECTSTORE_ENDPOINT": False,
    "BN_WATCHDOG_URL": False, "BN_WATCHDOG_STATE": False, "BN_WATCHDOG_PROBE_HOSTS": False,
    "BN_BACKUP_DIR": False, "BN_BACKUP_AWAY_SEND": False, "BN_BACKUP_AWAY_S3_FILE": False, "BN_AGE_PROGRAM": False, "BN_SANDBOX_STATE_FILE": False,
    "BN_PROVIDER_REAL_ENABLED": False, "BN_PROVIDER_CONFIG": False, "BN_PROVIDER_GATEWAY_CONFIG": False,
    "OPENAI_API_KEY": True, "HEYGEN_API_KEY": True, "HEYGEN_WEBHOOK_SECRET": True,
    "ELEVENLABS_API_KEY": True, "ELEVENLABS_VOICE_ID_EN": False, "ELEVENLABS_VOICE_ID_HI": False,
    "ELEVENLABS_MODEL_ID": False,
    "BN_PROTO_DEV_TOKENS": True, "BN_LIVE_PUBLISHING": False, "BN_MANUAL_RELEASE_ENABLED": False,
    # YouTube / Google (Mission 39 lane YT): presence only.
    "GOOGLE_PROJECT_ID": False, "GOOGLE_REDIRECT_URI": False, "GOOGLE_CLIENT_ID": True,
    "GOOGLE_CLIENT_SECRET": True, "YOUTUBE_API_KEY": True, "BN_YOUTUBE_TOKEN_KEY": True,
    "BN_YOUTUBE_REAL_TRANSPORT": False, "BN_YOUTUBE_CONNECT_ENABLED": False, "BN_YOUTUBE_PUBLISH_ENABLED": False,
    # Telegram and Facebook (Mission 48, PROPOSED).
    "BN_TELEGRAM_CONNECT_ENABLED": False, "BN_TELEGRAM_PUBLISH_ENABLED": False, "BN_FACEBOOK_CONNECT_ENABLED": False,
    "BN_FACEBOOK_PUBLISH_ENABLED": False, "BN_FACEBOOK_REDIRECT_URIS": False, "META_APP_ID": False, "META_APP_SECRET": True,
    # Mission 39 lane I: Temporal mTLS, metrics exposure, tombstone ledger (local + off-host), log format.
    # (Provider credential presence for ElevenLabs/YouTube is reported in result['hardening']['provider_enablement'].)
    "BN_TEMPORAL_TLS_CA_FILE": False, "BN_TEMPORAL_TLS_CERT_FILE": False, "BN_TEMPORAL_TLS_KEY_FILE": False,
    "BN_TEMPORAL_TLS_SERVER_NAME": False, "BN_METRICS_ENABLED": False, "BN_METRICS_TOKEN": True,
    "BN_TOMBSTONE_LEDGER_PATH": False, "BN_TOMBSTONE_OFFHOST_BACKEND": False, "BN_TOMBSTONE_OFFHOST_DIR": False,
    "BN_TOMBSTONE_S3_ENDPOINT": False, "BN_TOMBSTONE_S3_BUCKET": False, "BN_TOMBSTONE_S3_ACCESS_KEY_ID": True,
    "BN_TOMBSTONE_S3_SECRET_ACCESS_KEY": True, "BN_LOG_FORMAT": False,
    # Mission 47: accounts of people at the sign-in service, made by the application.
    "BN_IDP_PEOPLE_URL": False, "BN_IDP_PEOPLE_SECRET": True,
    # Mission 44: signs the short-lived links to protected media (media/artifacts.py).
    "BN_MEDIA_ACCESS_SIGNING_KEY": True,
    # Mission 45: Guardian checks, places of the queue. The values behind BN_ALERT_<name> are named on the page Alert receivers.
    "BN_BACKUP_METRICS_DIR": False, "BN_GUARDIAN_CHECK_MINUTES": False, "BN_DESTINATION_CHECKS_ENABLED": False,
    "BN_ALERT_DELIVERY_ENABLED": False, "BN_PUBLIC_ORIGIN": False, "BN_MAX_RUNNING_RUNS": False,
    "BN_RESERVED_URGENT_RUNS": False, "BN_HOLD_LOW_PRIORITY_MEMORY_PERCENT": False,
    # Mission 45 (PROPOSED ADR-0076): real AI content for clients, off by default.
    "BN_CLIENT_SPENDING_ENABLED": False, "BN_CLOUDINARY_ENABLED": False, "BN_GENERATION_WORKER_ENABLED": False,
    "BN_PROVIDER_ACCOUNTS": False,
    # Mission 47 (PROPOSED ADR-0085): provider keys entered on the page; each secret half belongs to one program alone.
    "BN_PROVIDER_KEYBOX_PUBLIC": False, "BN_PROVIDER_KEYBOX_SECRET": True, "BN_WEB_KEYBOX_PUBLIC": False, "BN_WEB_KEYBOX_SECRET": True,
    "BN_PUBLISHER_KEYBOX_PUBLIC": False, "BN_PUBLISHER_KEYBOX_SECRET": True,
    # Mission 48 (B-16, B-21; PROPOSED ADR-0089): reading approved websites, and which workers that are off by default are missed when they stop.
    "BN_RESEARCH_COLLECTION": False, "BN_RESEARCH_QUEUE": False, "BN_RESEARCH_WORKER_ENABLED": False, "BN_CONNECTOR_EGRESS_ENABLED": False,
    "BN_CONNECTOR_EGRESS_CONFIG": False, "BN_WATCH_WORKER_GENERATION": False, "BN_WATCH_WORKER_PUBLISHER": False,
}


def report(environ: dict[str, str] | None = None) -> tuple[dict, int]:
    from brain_nexus.config.settings import SettingsError, load_settings

    try:
        sources = E.bootstrap_environment(environ)
    except E.ConfigError as e:
        return {"valid": False, "error": str(e), "network_calls": 0}, 1
    variables = {name: {"set": sources.present(name), "source": sources.source(name), "secret": secret}
                 for name, secret in VARIABLES.items()}
    result: dict = {"environment": sources.env, "files_read": list(sources.files_read), "variables": variables,
                    "network_calls": 0, "database_connections": 0}
    code = 0
    try:
        s = load_settings()
        result["valid"] = True
        result["database"] = {"name": s.db.name, "persistent": s.db.persistent, "host_set": bool(s.pg_host)}
        result["app_credentials"] = "present" if s.app_role_password else "absent"
    except SettingsError as e:  # message names keys only
        result["valid"], result["error"] = False, str(e)
        code = 1
    env = os.environ if environ is None else environ
    result["provider"] = {
        "credential_env": "OPENAI_API_KEY",
        "credential": "present" if env.get("OPENAI_API_KEY") else "absent",
        "credential_source": sources.source("OPENAI_API_KEY"),
        "real_enabled_flag": env.get("BN_PROVIDER_REAL_ENABLED", "0") == "1",
        "note": "presence only; spending is governed by the gateway (registry decision, DB spend limit, GO)",
    }
    # Presence only, per provider (never a value). `provider` above stays the OpenAI block for compatibility.
    result["providers"] = {
        pid: {"credential_env": var, "credential": "present" if env.get(var) else "absent",
              "credential_source": sources.source(var)}
        for pid, var in (("openai", "OPENAI_API_KEY"), ("heygen", "HEYGEN_API_KEY"),
                         ("heygen_webhook", "HEYGEN_WEBHOOK_SECRET"), ("google_client_id", "GOOGLE_CLIENT_ID"),
                         ("google_client_secret", "GOOGLE_CLIENT_SECRET"), ("youtube_api_key", "YOUTUBE_API_KEY"),
                         ("youtube_token_key", "BN_YOUTUBE_TOKEN_KEY"), ("elevenlabs", "ELEVENLABS_API_KEY"))
    }
    # Mission 39 lane I: insecure deployment combinations (names/states only; config/hardening.py).
    from brain_nexus.config import hardening

    result["hardening"] = hardening.check(env)
    if not result["hardening"]["ok"]:
        result["valid"], code = False, max(code, 1)
    return result, code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m brain_nexus.config.check", description=__doc__.split("\n\n")[0])
    ap.add_argument("--require-provider-key", action="store_true",
                    help="exit 2 when OPENAI_API_KEY is absent (still never prints it)")
    a = ap.parse_args(argv)
    result, code = report()
    if code == 0 and a.require_provider_key and result["provider"]["credential"] != "present":
        code = 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())

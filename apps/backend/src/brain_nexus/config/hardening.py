"""Deployment hardening checks for ``python -m brain_nexus.config.check`` (Mission 39 lane I; sandbox, pre-T00).

Pure: reads names from a mapping, checks local file metadata for the Temporal mTLS files in staging/production, makes
no network call and opens no database connection. Reports names and states only, never a value.

Refusals (make ``config.check`` exit 1) - insecure combinations:

* Temporal mTLS configured incompletely (any environment), absent in production, or (staging/production) a file that
  is missing, not PEM or a group/world-readable key;
* ``/metrics`` enabled in staging/production without ``BN_METRICS_TOKEN`` (or an invalid metrics setting);
* production without the local tombstone ledger (``BN_TOMBSTONE_LEDGER_PATH``) or without an off-host copy
  (``BN_TOMBSTONE_OFFHOST_BACKEND``); an off-host backend configured incompletely (any environment);
* staging/production without ``BN_MEDIA_ACCESS_SIGNING_KEY``, or with one under 32 characters (no protected media opens);
* ``BN_YOUTUBE_CONNECT_ENABLED`` neither 0 nor 1; or 1 outside staging/production, or without the Google client, its redirect
  address and the key for the stored grants (Mission 45);
* ``BN_YOUTUBE_PUBLISH_ENABLED`` neither 0 nor 1; or 1 outside staging/production (Mission 47, PROPOSED);
* a provider whose real execution is enabled (``BN_PROVIDER_REAL_ENABLED=1``) without its credential
  ("present-or-disabled"); production with real execution enabled at all (Production HOLD).

Warnings (reported, exit unchanged): staging without mTLS; the off-host ``dir`` backend in production (it is only
off-host if that directory is a mount of another host - the check cannot prove it); text logs in staging/production.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from brain_nexus.config import generation_worker
from brain_nexus.config.environment import DEPLOYED, PRODUCTION, STAGING, ConfigError, canonical_env

# provider id -> credential variable names (presence only). Real execution is one global switch today
# (BN_PROVIDER_REAL_ENABLED, refused in production) plus the gateway's registry decision and DB spend limits.
PROVIDER_CREDENTIALS: dict[str, tuple[str, ...]] = {
    "openai": ("OPENAI_API_KEY",),
    "heygen": ("HEYGEN_API_KEY",),
    "elevenlabs": ("ELEVENLABS_API_KEY",),
    "youtube": ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"),
}


CONNECT_NEEDS = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI", "BN_YOUTUBE_TOKEN_KEY")


def _present(env: Mapping[str, str], k: str) -> bool:
    return bool((env.get(k) or "").strip())


def check(env: Mapping[str, str]) -> dict[str, Any]:
    from brain_nexus.config.observability import load_metrics_config
    from brain_nexus.config.temporal_tls import TLS_FILES, load_temporal_tls

    name = canonical_env(env.get("BN_ENV"))
    refusals: list[str] = []
    warnings: list[str] = []
    out: dict[str, Any] = {"environment": name}

    # Temporal mTLS (API client + workers)
    tls: dict[str, Any] = {"required": name == PRODUCTION, "files_set": [k for k in TLS_FILES if _present(env, k)]}
    try:
        t = load_temporal_tls(env, name)
        tls.update(t.describe() if t else {"enabled": False})
        if t is None and name == STAGING:
            warnings.append("staging connects to Temporal without mTLS (required in production)")
    except ConfigError as e:
        tls.update({"enabled": False, "error": str(e)})
        refusals.append(f"temporal mTLS: {e}")
    out["temporal_tls"] = tls

    # metrics exposure
    try:
        mc = load_metrics_config(env.get, name)
        out["metrics"] = {"enabled": mc.enabled, "token": "present" if mc.protected else "absent",
                          "queue_depth": mc.queue_depth, "media_jobs": mc.media_jobs}
    except ConfigError as e:
        out["metrics"] = {"error": str(e)}
        refusals.append(f"metrics: {e}")

    # tombstone ledger (local + off-host)
    from brain_nexus.memory.revocation_offhost import BACKEND_ENV, DIR_ENV, S3_ENV, endpoint_is_https_or_loopback

    backend = (env.get(BACKEND_ENV) or "").strip().lower() or "off"
    led: dict[str, Any] = {"local_path_set": _present(env, "BN_TOMBSTONE_LEDGER_PATH"), "offhost_backend": backend}
    if backend == "s3":
        need = [v for k, v in S3_ENV.items() if k != "region"]
        missing = [v for v in need if not _present(env, v)]
        led["s3_settings_missing"] = missing
        if missing:
            refusals.append("off-host tombstone ledger (s3) is missing: " + ", ".join(missing))
        ep = env.get(S3_ENV["endpoint"]) or ""
        if ep and not endpoint_is_https_or_loopback(ep):
            refusals.append(f"{S3_ENV['endpoint']} must be https (plain http only on loopback)")
        if name in DEPLOYED and ep and endpoint_is_https_or_loopback(ep) and not ep.lower().startswith("https://"):
            refusals.append(f"{name} refuses a loopback/plain-http off-host ledger endpoint")
    elif backend == "dir":
        if not _present(env, DIR_ENV):
            refusals.append(f"{BACKEND_ENV}=dir needs {DIR_ENV}")
        if name == PRODUCTION:
            warnings.append("off-host ledger 'dir' backend in production: only off-host if the directory is a mount "
                            "of another host (not provable here; prefer s3 with object lock)")
    elif backend not in ("off", "none", "0"):
        refusals.append(f"{BACKEND_ENV} must be dir, s3 or off")
    if name == PRODUCTION:
        if not led["local_path_set"]:
            refusals.append("production requires BN_TOMBSTONE_LEDGER_PATH (tombstone ledger outside the DB backup set)")
        if backend in ("off", "none", "0"):
            refusals.append("production requires an off-host tombstone ledger copy (BN_TOMBSTONE_OFFHOST_BACKEND)")
    out["tombstone_ledger"] = led

    # key of the short-lived links to protected media (media/artifacts.py answers 503 without it)
    signing = (env.get("BN_MEDIA_ACCESS_SIGNING_KEY") or "").strip()
    out["media_access_signing_key"] = "absent" if not signing else ("present" if len(signing) >= 32 else "too_short")
    if name in DEPLOYED and not signing:
        refusals.append(f"{name} requires BN_MEDIA_ACCESS_SIGNING_KEY (protected media cannot be opened without it)")
    elif signing and len(signing) < 32:
        refusals.append("BN_MEDIA_ACCESS_SIGNING_KEY must be at least 32 characters")

    # providers: present-or-disabled
    real = (env.get("BN_PROVIDER_REAL_ENABLED") or "0").strip()
    provs: dict[str, Any] = {}
    for pid, names in PROVIDER_CREDENTIALS.items():
        have = all(_present(env, k) for k in names)
        state = "disabled" if real == "0" else ("enabled" if have else "enabled_without_credential")
        provs[pid] = {"credential_env": list(names), "credential": "present" if have else "absent",
                      "real_execution": state}
        if state == "enabled_without_credential":
            refusals.append(f"provider {pid}: real execution enabled without {', '.join(names)}")
    if real != "0" and name == PRODUCTION and not generation_worker.real_allowed(env):
        refusals.append("production is on HOLD: BN_PROVIDER_REAL_ENABLED must be 0")
    out["provider_enablement"] = provs

    # connecting YouTube channels (Mission 45, PROPOSED): a switch of its own; publishing stays off whatever it says
    connect = (env.get("BN_YOUTUBE_CONNECT_ENABLED") or "0").strip()
    page = _present(env, "BN_WEB_KEYBOX_SECRET")  # the client is entered on the page Providers instead (Mission 47, PROPOSED ADR-0085)
    missing = [k for k in CONNECT_NEEDS if not _present(env, k) and not (page and k.startswith("GOOGLE_CLIENT_"))]
    out["youtube_connect"] = {"enabled": connect == "1", "missing": missing}
    if connect not in ("0", "1"):
        refusals.append("BN_YOUTUBE_CONNECT_ENABLED must be 0 or 1")
    elif connect == "1":
        if name not in DEPLOYED:
            refusals.append("BN_YOUTUBE_CONNECT_ENABLED=1 is only for a staging or production server")
        if missing:
            refusals.append("BN_YOUTUBE_CONNECT_ENABLED=1 needs " + ", ".join(missing))

    # uploads to YouTube by the application (Mission 47, PROPOSED): the switch alone opens nothing (``publishing.live_upload``)
    publish = (env.get("BN_YOUTUBE_PUBLISH_ENABLED") or "0").strip()
    out["youtube_publish"] = {"enabled": publish == "1"}
    if publish not in ("0", "1"):
        refusals.append("BN_YOUTUBE_PUBLISH_ENABLED must be 0 or 1")
    elif publish == "1" and name not in DEPLOYED:
        refusals.append("BN_YOUTUBE_PUBLISH_ENABLED=1 is only for a staging or production server")

    # Telegram and Facebook (Mission 48, PROPOSED): the same two switches each, closed for the installation until a Super Admin opens the platform
    for platform in ("telegram", "facebook"):
        for act in ("connect", "publish"):
            k = f"BN_{platform.upper()}_{act.upper()}_ENABLED"
            said = (env.get(k) or "0").strip()
            out[f"{platform}_{act}"] = {"enabled": said == "1"}
            if said not in ("0", "1"):
                refusals.append(f"{k} must be 0 or 1")
            elif said == "1" and name not in DEPLOYED:
                refusals.append(f"{k}=1 is only for a staging or production server")
            elif said == "1" and act == "connect":
                need = ["BN_YOUTUBE_TOKEN_KEY"]  # the key of the vault, for the access of every platform
                if platform == "facebook":
                    need += ["BN_FACEBOOK_REDIRECT_URIS", *([] if page else ["META_APP_ID", "META_APP_SECRET"])]
                if gone := [x for x in need if not _present(env, x)]:
                    refusals.append(f"{k}=1 needs " + ", ".join(gone))

    # Mission 47: accounts of people at the sign-in service (core/sign_in_accounts.py)
    people = _present(env, "BN_IDP_PEOPLE_URL")
    out["people_accounts"] = {"enabled": people}
    if people and len((env.get("BN_IDP_PEOPLE_SECRET") or "").strip()) < 32:
        refusals.append("BN_IDP_PEOPLE_URL needs BN_IDP_PEOPLE_SECRET (32 or more characters)")

    if name in DEPLOYED and (env.get("BN_LOG_FORMAT") or "").strip().lower() == "text":
        warnings.append(f"{name} with BN_LOG_FORMAT=text: logs are not structured (JSON is the default)")
    out["refusals"], out["warnings"] = refusals, warnings
    out["ok"] = not refusals
    return out


__all__ = ["PROVIDER_CREDENTIALS", "check"]

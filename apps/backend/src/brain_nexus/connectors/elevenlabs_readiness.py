"""ElevenLabs readiness (Mission 39 lane E; shared by ``scripts/elevenlabs_tool.py readiness`` and the read-only
``GET /sandbox/v1/providers/elevenlabs/readiness`` route). Pure: zero network, presence-only for the credential
(never its value), local config + consent registry + the human voice-check marker. Not an approval of anything.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

PROVIDER = "elevenlabs"


def voice_check_marker() -> Path:
    from brain_nexus.config.environment import REPO_ROOT

    return REPO_ROOT / ".local" / "elevenlabs_voice_check.json"



def _route(data: dict[str, Any]) -> dict[str, Any] | None:
    return next((r for r in data.get("routes", []) or [] if r.get("provider_id") == PROVIDER
                 and r.get("operation") == "speech"), None)


def _rate(data: dict[str, Any], model: str | None) -> dict[str, Any] | None:
    return next((r for r in data.get("rates", []) or [] if r.get("provider_id") == PROVIDER
                 and r.get("model_id") == model), None)


ACTIONS: dict[str, tuple[int, str, str]] = {
    "PROVIDER_CONFIG_MISSING": (0, "operator (technical)", "./dev.sh elevenlabs prepare-config"),
    "PURCHASE_PENDING": (1, "owner", "choose an ElevenLabs plan with API access (elevenlabs.io); create an API key"),
    "CREDENTIAL_ABSENT": (2, "owner", "put ELEVENLABS_API_KEY in the root .env with an editor (never echoed)"),
    "VOICE_CHECK_PENDING": (3, "owner (human terminal)", "./dev.sh elevenlabs voice-check --language en and --language "
                                                         "hi (free reads: voice exists, model lists the language)"),
    "VOICE_CONSENT_MISSING": (4, "owner", "record voice consent in .local/elevenlabs_voices.json (template "
                                          "apps/backend/config/elevenlabs_voices.example.json) for each voice + brand"),
    "ROUTE_PENDING_OWNER": (5, "owner", "edit .local/providers.json: the elevenlabs speech route model_id "
                                        "(eleven_multilingual_v2), source OWNER_VERIFIED"),
    "RATE_PENDING_OWNER": (5, "owner", "same edit: rate unit 'character', input_microcredits_per_unit = USD per "
                                       "character x 1e6 from YOUR plan's price page; source OWNER_VERIFIED"),
    "MODEL_MISMATCH": (5, "owner", "the routed model must equal providers.elevenlabs.model_id / ELEVENLABS_MODEL_ID"),
    "OWNER_VERIFICATION_PENDING": (6, "owner (account_owner)", "./dev.sh elevenlabs owner-verify --name \"<full name>\" "
                                                               "--actor-id <id> --evidence-ref <ref>"),
    "PROVIDER_APPROVAL_MISSING": (7, "owner (account_owner)", "./dev.sh elevenlabs authorize ... --models "
                                                              "eleven_multilingual_v2"),
    "HUMAN_AUTHORIZATION_MISSING": (7, "owner (account_owner)", "(written by authorize)"),
    "BILLING_APPROVAL_MISSING": (8, "independent billing_approver", "./dev.sh elevenlabs billing-approve ... "
                                 "--max-microcredits <chars x rate> --operator-id <id> --operator-name \"...\""),
    "HUMAN_GO_MISSING": (9, "owner, not the operator", "./dev.sh elevenlabs go ... --max-requests 1 "
                                                       "--max-microcredits <bound>"),
    "REAL_EXECUTION_DISABLED": (10, "operator, run time only", "BN_PROVIDER_REAL_ENABLED=1 for the single run, then unset"),
}


def readiness(env: Any, *, data: dict[str, Any] | None, consents: dict[str, Any], voice_check_done: bool,
              db_codes: list[str] | None) -> dict[str, Any]:
    from brain_nexus.connectors.adapters.elevenlabs_adapter import elevenlabs_config_from

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, code: str, detail: str) -> None:
        checks.append({"check": name, "status": "PASS" if ok else "FAIL", "code": None if ok else code,
                       "detail": detail})

    sec = ((data or {}).get("providers") or {}).get(PROVIDER)
    check("provider_config", sec is not None, "PROVIDER_CONFIG_MISSING", "providers.elevenlabs section in the config")
    cfg = None
    try:
        cfg = elevenlabs_config_from(data or {}, environ=env)
    except ValueError as e:
        checks.append({"check": "provider_config_valid", "status": "FAIL", "code": "PROVIDER_CONFIG_INVALID",
                       "detail": str(e)[:200]})
    key_env = (sec or {}).get("api_key_env") or "ELEVENLABS_API_KEY"
    check("api_key", bool(env.get(key_env)), "CREDENTIAL_ABSENT", f"{key_env} present (boolean only)")
    route = _route(data or {})
    model = route.get("model_id") if route and route.get("source") == "OWNER_VERIFIED" else None
    check("route", bool(model), "ROUTE_PENDING_OWNER", "OWNER_VERIFIED elevenlabs speech route")
    if model and cfg is not None:
        check("model_matches_config", model == cfg.model_id, "MODEL_MISMATCH",
              "routed model equals the adapter model")
    rate = _rate(data or {}, model or (cfg.model_id if cfg else None))
    check("rate", bool(rate) and rate.get("source") == "OWNER_VERIFIED" and rate.get("unit") == "character"
          and isinstance(rate.get("input_microcredits_per_unit"), int), "RATE_PENDING_OWNER",
          "OWNER_VERIFIED per-character rate for the routed model")
    check("adapter_enabled", bool(cfg and cfg.enabled), "OWNER_VERIFICATION_PENDING",
          "providers.elevenlabs.enabled (set by owner-verify)")
    voices = dict(cfg.voice_ids) if cfg else {}
    covered = sorted(lang for lang, v in voices.items() if v in consents)
    check("voice_consent", bool(voices) and set(covered) == set(voices), "VOICE_CONSENT_MISSING",
          f"consent on record for {covered or 'no'} language voice(s) of {sorted(voices)}")
    check("voice_check", voice_check_done, "VOICE_CHECK_PENDING",
          "voice availability + model language check run by a human (free reads)")
    check("real_execution_flag", env.get("BN_PROVIDER_REAL_ENABLED") == "1", "REAL_EXECUTION_DISABLED",
          "BN_PROVIDER_REAL_ENABLED=1 only for the run")
    if db_codes is None:
        checks.append({"check": "activation_records", "status": "NOT_CHECKED", "code": "DB_NOT_CHECKED",
                       "detail": "run with --db for owner-verify / authorize / billing / GO records"})
    else:
        for c in db_codes:
            checks.append({"check": "activation_records", "status": "FAIL", "code": c, "detail": "activation record"})
    missing = sorted({c["code"] for c in checks if c["status"] != "PASS" and c["code"]})
    if "CREDENTIAL_ABSENT" in missing:
        missing.append("PURCHASE_PENDING")
    steps = sorted({ACTIONS[c] for c in missing if c in ACTIONS})
    return {"event": "elevenlabs-readiness", "provider": PROVIDER, "ready": not missing, "checks": checks,
            "missing": missing, "voices": voices, "model_id": cfg.model_id if cfg else None,
            "next_actions": [{"order": o, "who": w, "action": a} for o, w, a in steps], "network_calls": 0}


def local_readiness(env: Any | None = None) -> dict[str, Any]:
    """Readiness from the local files only (no DB activation records: reported as NOT_CHECKED)."""
    from brain_nexus.connectors.provider_setup import provider_config_path
    from brain_nexus.media.voice_tasks import load_consents

    env = os.environ if env is None else env
    path = provider_config_path(env)
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    try:
        consents = load_consents()
    except ValueError:
        out = readiness(env, data=data, consents={}, voice_check_done=voice_check_marker().is_file(), db_codes=None)
        out["checks"].append({"check": "voice_consent_registry", "status": "FAIL", "code": "CONSENT_REGISTRY_INVALID",
                              "detail": "the voice consent registry could not be parsed"})
        out["missing"] = sorted(set(out["missing"]) | {"CONSENT_REGISTRY_INVALID"})
        out["ready"] = False
        return out
    return readiness(env, data=data, consents=consents, voice_check_done=voice_check_marker().is_file(), db_codes=None)


__all__ = ["ACTIONS", "PROVIDER", "local_readiness", "readiness", "voice_check_marker"]

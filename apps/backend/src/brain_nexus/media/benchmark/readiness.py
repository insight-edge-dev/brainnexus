"""Provider readiness matrix of the real benchmark: 5 providers x 15 checks (Mission 41 Lane E, operator-approved
beyond RC4).

Every cell is backed by an existing readiness tool's output (``tool``: the offline ``readiness`` command of the
provider, reduced to check names, statuses and codes: never a value, an identifier or an account id), by an existing
code path (``source``: a module, function, command or test file of this repository), or it is ``PENDING_OWNER`` /
``HELD``. Statuses:

* ``READY``           the tool reports the check as passing;
* ``MISSING``         the tool (or the recorded activation status) reports what is missing (``codes``);
* ``PENDING_OWNER``   only the owner can establish it (account, plan, rate, consent, identifiers): no tool can;
* ``HELD``            deliberately held by scope (no upload, no publication, an unverified route);
* ``IMPLEMENTED``     the code path exists and is tested with mock / fake transports only: NOT live-validated;
* ``NOT_APPLICABLE``.

``matrix(tools)`` is pure (the generator ``apps/backend/scripts/m41_provider_readiness.py`` runs the tools offline and
writes ``docs/sandbox/M41_PROVIDER_READINESS.json``). Prices are AI-read planning figures (ESTIMATED) or
PENDING_OWNER: never admissible to the gateway, never an authorization."""

from __future__ import annotations

from typing import Any

from brain_nexus.connectors.activation_b91 import GO_MAX_REQUESTS
from brain_nexus.media.benchmark import LABEL
from brain_nexus.media.benchmark.costs import MOCK_FIRST_STAGE_OBJECTS, STAGE_STORE_UPLOADS

SCHEMA_ID = "bn.benchmark.m41.provider_readiness.v1"
PROVIDERS = ("openai", "elevenlabs", "heygen", "cloudinary", "youtube")
FIRST_STAGE_PROVIDERS = ("openai", "elevenlabs", "heygen", "cloudinary")
CHECKS: tuple[tuple[str, str], ...] = (
    ("credential_presence", "Credential presence (names only)"),
    ("endpoints", "Endpoints"),
    ("models", "Models / engines"),
    ("current_pricing", "Current pricing (AI-read = ESTIMATED)"),
    ("account_limits", "Account limits"),
    ("permissions", "Permissions / activation records"),
    ("avatar_voice_consent", "Avatar / voice consent"),
    ("external_audio_compatibility", "External-audio compatibility"),
    ("budget_configuration", "Budget configuration"),
    ("maximum_possible_charge", "Maximum possible charge"),
    ("idempotency", "Idempotency"),
    ("reconciliation", "Reconciliation"),
    ("kill_switch", "Kill switch"),
    ("output_validation", "Output validation"),
    ("storage_integration", "Storage integration"),
)
STATUSES = ("READY", "MISSING", "PENDING_OWNER", "HELD", "IMPLEMENTED", "NOT_APPLICABLE")
TOOLS = {
    "openai": "./dev.sh openai readiness (apps/backend/scripts/staging_eval.py readiness)",
    "elevenlabs": "./dev.sh elevenlabs readiness (apps/backend/scripts/elevenlabs_tool.py readiness)",
    "heygen": "./dev.sh heygen readiness (apps/backend/scripts/heygen_tool.py readiness)",
    "cloudinary": "./dev.sh cloudinary readiness (apps/backend/scripts/cloudinary_tool.py readiness)",
    "youtube": "publishing.youtube.config.load_youtube_config().readiness() (presence-only)",
}
NAMES_ONLY_RECORD = "docs/sandbox/evidence/m40r_provider_readiness.md"
# Variable NAMES recorded as present / absent in the operator checkout's root .env by that record (2026-12-24, names
# only, no value). A tool run elsewhere (a worktree without .env) reports its own presence in the cell status.
RECORDED_PRESENCE: dict[str, dict[str, Any]] = {
    "openai": {"present": ["OPENAI_API_KEY"], "absent": []},
    "elevenlabs": {"present": ["ELEVENLABS_API_KEY", "ELEVENLABS_MODEL_ID", "ELEVENLABS_VOICE_ID_EN",
                               "ELEVENLABS_VOICE_ID_HI"], "absent": []},
    "heygen": {"present": ["HEYGEN_API_KEY"], "absent": ["HEYGEN_WEBHOOK_SECRET"]},
    "cloudinary": {"present": [], "absent": [], "status": "NOT_RECORDED"},
    "youtube": {"present": ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_PROJECT_ID", "GOOGLE_REDIRECT_URI",
                            "YOUTUBE_API_KEY"], "absent": ["YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"]},
}
ACTIVATION_STATUS_SOURCE = ("./dev.sh <provider> status for tenant-sandbox on 2026-12-24 (Mission 41 operator "
                            "brief): OWNER_VERIFY, PROVIDER_APPROVE, BILLING_APPROVE and GO are all absent")
GW = "apps/backend/src/brain_nexus/connectors/provider_gateway.py"
ACT = "apps/backend/src/brain_nexus/connectors/activation_b91.py"
SU = "apps/backend/src/brain_nexus/connectors/staging_usage.py"
PA = "apps/backend/src/brain_nexus/media/provider_assets.py"
CS = "apps/backend/src/brain_nexus/media/cloudinary_store.py"
CO = "apps/backend/src/brain_nexus/media/cloudinary_ops.py"


def _cell(status: str, detail: str, *, source: str | None = None, codes: list[str] | tuple[str, ...] = (),
          tool: str | None = None, value: Any = None) -> dict[str, Any]:
    assert status in STATUSES, status
    out: dict[str, Any] = {"status": status, "detail": detail}
    if codes:
        out["codes"] = sorted(set(codes))
    if source:
        out["source"] = source
    if tool:
        out["tool"] = tool
    if value is not None:
        out["value"] = value
    return out


def _from_tool(t: dict[str, Any], prov: str, check_names: tuple[str, ...], ok: str, detail: str, *,
               source: str | None = None, missing_status: str = "MISSING") -> dict[str, Any]:
    """A cell from the named checks of the tool output (``ok`` only when every one of them is PASS)."""
    found = [c for c in t.get("checks") or [] if c.get("check") in check_names]
    failed = [c for c in found if c.get("status") != "PASS"]
    codes = [x for c in failed for x in (c.get("codes") or ([c["code"]] if c.get("code") else []))]
    if not found:
        return _cell("PENDING_OWNER", f"{detail} (the tool reports no such check)", source=source, tool=TOOLS[prov])
    if not failed:
        return _cell(ok, detail, source=source, tool=TOOLS[prov])
    return _cell(missing_status, detail, source=source, tool=TOOLS[prov], codes=codes)


def _activation(prov: str, live: dict[str, Any] | None) -> dict[str, Any]:
    if live is not None:  # the API overlay: the running stack's own records for the caller's tenant (read-only)
        absent = [k for k, v in live.items() if not v]
        return _cell("READY" if not absent else "MISSING", "activation records in this stack's database "
                     "(presence only)", codes=[f"{k}_MISSING" for k in absent], source=f"{ACT} status()")
    return _cell("MISSING", "no live activation record (owner-verify, authorize, billing-approve, go)",
                 codes=["OWNER_VERIFICATION_PENDING", "PROVIDER_APPROVAL_MISSING", "BILLING_APPROVAL_MISSING",
                        "HUMAN_GO_MISSING"], source=ACTIVATION_STATUS_SOURCE)


def _common(prov: str) -> dict[str, dict[str, Any]]:
    return {
        "idempotency": _cell("IMPLEMENTED", "one logical request per idempotency key: a duplicate SUCCEEDED replays "
                             "the stored answer, a duplicate UNCERTAIN stays HOLD (never re-sent)",
                             source=f"{GW} (provider_requests UNIQUE (tenant_id, idempotency_key)); tests "
                                    "test_gateway_db.py, test_staging_usage_db.py, test_m41_le_benchmark_live_db.py"),
        "reconciliation": _cell("IMPLEMENTED", "an UNCERTAIN charge is settled or released only by a billing "
                                "approver with evidence (never retried)",
                                source=f"{GW} ProviderGateway.reconcile; ./dev.sh {prov} reconcile --request-key K "
                                       "(--actual-microcredits N | --no-charge)"),
        "kill_switch": _cell("IMPLEMENTED", "emergency shutdown + kill switches deny every real request at once; "
                             "revoke ends the records",
                             source=f"{SU} shutdown(); ./dev.sh {prov} kill --reason R; ./dev.sh {prov} revoke "
                                    "--what ALL --reason R; test_m41_le_benchmark_live_db.py"),
    }


def _openai(t: dict[str, Any], plan: dict[str, Any], live: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    cells = _common("openai")
    cells.update({
        "credential_presence": _from_tool(t, "openai", ("api_key",), "READY", "OPENAI_API_KEY presence (boolean)",
                                          source=NAMES_ONLY_RECORD),
        "endpoints": _from_tool(t, "openai", ("provider_config",), "READY", "SDK default endpoint: Responses, "
                                "Images, audio speech / Realtime (base_url only when configured)",
                                source="apps/backend/src/brain_nexus/connectors/adapters/openai_adapter.py"),
        "models": _from_tool(t, "openai", ("model_config", "owner_verification"), "READY", "every route is "
                             "PENDING_OWNER until owner-verify (AI_DOCS_READ model ids are never routable)",
                             source="apps/backend/config/openai_models.example.json", missing_status="PENDING_OWNER"),
        "current_pricing": _from_tool(t, "openai", ("pricing", "owner_verification"), "READY", "per-image ceilings "
                                      "need OWNER_VERIFIED (size, quality) rates; docs-read prices are "
                                      "DOCS_READ_UNVERIFIED (ESTIMATED, "
                                      "never admissible)", missing_status="PENDING_OWNER",
                                      source="apps/backend/scripts/prepare_provider_config.py"),
        "account_limits": _cell("PENDING_OWNER", "project rate limits / usage tier are not read (no network); the "
                                "owner checks them in the account"),
        "permissions": _activation("openai", live),
        "avatar_voice_consent": _cell("PENDING_OWNER", "no OpenAI voice is approved (provider_tasks.APPROVED_VOICES "
                                      "is empty): an OpenAI narration is HELD VOICE_PENDING_OWNER",
                                      source="apps/backend/src/brain_nexus/media/provider_tasks.py"),
        "external_audio_compatibility": _cell("NOT_APPLICABLE", "OpenAI audio is not used for presenter lip-sync"),
        "budget_configuration": _cell("MISSING", "no BILLING_APPROVE record; proposed initial cap USD 5.00 "
                                      "(per request 0.05, per run 0.50, daily 1.00)",
                                      codes=["BILLING_APPROVAL_MISSING"], source=f"{ACT} PROPOSED_BUDGET"),
        "maximum_possible_charge": _cell("PENDING_OWNER", "L1 artwork image: PENDING_OWNER (no OWNER_VERIFIED "
                                         "per-image ceiling)", value=_line(plan, "L1", "artwork"),
                                         source="apps/backend/src/brain_nexus/media/benchmark/costs.py"),
        "output_validation": _cell("IMPLEMENTED", "image bytes ingested with hash + size + type re-verified, "
                                   "provider provenance, rights UNKNOWN, publish BLOCKED",
                                   source=f"{PA} ingest_gateway_asset"),
        "storage_integration": _cell("IMPLEMENTED", "stored in the configured media store (Cloudinary when "
                                     "selected and authorized)", source=f"{PA}; {CS}"),
    })
    return cells


def _elevenlabs(t: dict[str, Any], plan: dict[str, Any], live: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    cells = _common("elevenlabs")
    cells.update({
        "credential_presence": _from_tool(t, "elevenlabs", ("api_key",), "READY", "ELEVENLABS_API_KEY presence "
                                          "(boolean)", source=NAMES_ONLY_RECORD),
        "endpoints": _from_tool(t, "elevenlabs", ("provider_config",), "READY", "POST /v1/text-to-speech/{voice_id} "
                                "on a documented base URL (allow-list)",
                                source="apps/backend/src/brain_nexus/connectors/adapters/elevenlabs_adapter.py"),
        "models": _from_tool(t, "elevenlabs", ("route",), "READY", "speech route model eleven_multilingual_v2 "
                             "(docs-named) needs owner verification", missing_status="PENDING_OWNER"),
        "current_pricing": _from_tool(t, "elevenlabs", ("rate",), "READY", "planning price USD 0.08 / 1K chars "
                                      "(AI-read, ESTIMATED; ./dev.sh elevenlabs estimate)",
                                      missing_status="PENDING_OWNER"),
        "account_limits": _cell("PENDING_OWNER", "the plan's character quota / concurrency are not read (the free "
                                "voice-check reads are HUMAN ONLY)", source="./dev.sh elevenlabs voice-check"),
        "permissions": _activation("elevenlabs", live),
        "avatar_voice_consent": _from_tool(t, "elevenlabs", ("voice_consent", "voice_check"), "READY",
                                           "voice consent per voice + brand (.local/elevenlabs_voices.json) and the "
                                           "human voice check", missing_status="PENDING_OWNER",
                                           source="apps/backend/config/elevenlabs_voices.example.json"),
        "external_audio_compatibility": _cell("HELD", "ElevenLabs narration -> HeyGen audio_asset_id lip-sync "
                                              "(external_audio_lipsync) is MOCK ONLY until owner verification; the "
                                              "benchmark preflight refuses it (EXTERNAL_AUDIO_LIPSYNC_UNVERIFIED)",
                                              source="apps/backend/src/brain_nexus/media/provider_pipeline.py"),
        "budget_configuration": _cell("MISSING", "no BILLING_APPROVE record; the 600-char sample (USD 0.048, "
                                      "ESTIMATED) fits the proposed per-request limit USD 0.05",
                                      codes=["BILLING_APPROVAL_MISSING"], source=f"{ACT} PROPOSED_BUDGET"),
        "maximum_possible_charge": _cell("PENDING_OWNER", "L2 narration: ESTIMATED only (the owner-verified rate is "
                                         "pending)", value=_line(plan, "L2", "narration"),
                                         source="apps/backend/src/brain_nexus/media/benchmark/costs.py"),
        "output_validation": _cell("IMPLEMENTED", "audio type and size checked by the adapter; ingest re-verifies "
                                   "hash + size",
                                   source=f"{PA} ingest_gateway_asset; test_m39_elevenlabs_gateway_db.py"),
        "storage_integration": _cell("IMPLEMENTED", "stored in the configured media store; narration cache by "
                                     "billable key", source="apps/backend/src/brain_nexus/media/voice_tasks.py"),
    })
    return cells


def _heygen(t: dict[str, Any], plan: dict[str, Any], live: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    cells = _common("heygen")
    missing = set(t.get("missing") or [])
    cells.update({
        "credential_presence": _from_tool(t, "heygen", ("api_key",), "READY", "HEYGEN_API_KEY presence (boolean); "
                                          "HEYGEN_WEBHOOK_SECRET absent in the names-only record (status is polled)",
                                          source=NAMES_ONLY_RECORD),
        "endpoints": _from_tool(t, "heygen", ("provider_config",), "READY", "POST /v3/videos (Idempotency-Key), GET "
                                "/v3/videos/{id}, POST /v3/assets on https://api.heygen.com",
                                source="apps/backend/src/brain_nexus/connectors/adapters/heygen_adapter.py"),
        "models": _from_tool(t, "heygen", ("engine",), "READY", "one engine with a pinned resolution, chosen and "
                             "verified by the owner", missing_status="PENDING_OWNER"),
        "current_pricing": _from_tool(t, "heygen", ("rate",), "READY", "planning range USD 3-6 per minute, billed in "
                                      "60 s increments (AI-read, ESTIMATED; ./dev.sh heygen estimate)",
                                      missing_status="PENDING_OWNER"),
        "account_limits": _cell("PENDING_OWNER", "prepaid wallet balance and plan limits (wallet check is HUMAN "
                                "ONLY: ./dev.sh heygen catalog wallet)", codes=["PURCHASE_PENDING"] if
                                "PURCHASE_PENDING" in missing else []),
        "permissions": _activation("heygen", live),
        "avatar_voice_consent": _from_tool(t, "heygen", ("consent",), "READY", "avatar consent (+ approved voices) in "
                                           ".local/heygen_avatars.json", missing_status="PENDING_OWNER",
                                           source="apps/backend/config/heygen_avatars.example.json"),
        "external_audio_compatibility": _cell("HELD", "audio_asset_id lip-sync with ElevenLabs narration is MOCK ONLY "
                                              "until owner verification; provider_tts (HeyGen voice) is the live "
                                              "route of the benchmark", source="docs/sandbox/HEYGEN_INTEGRATION.md"),
        "budget_configuration": _cell("HELD", "CONFLICT: one 60 s increment costs USD 3-6 (ESTIMATED), above the "
                                      "proposed per-request USD 0.05, per-run USD 0.50 and daily USD 1.00 limits "
                                      "(USD 6 is also above the USD 5.00 total and the provider_activation_records "
                                      "CHECK of 5,000,000 microcredits): no HeyGen clip can be billing-approved "
                                      "under the proposal; a provider-specific proposal is a reviewed code change "
                                      "(plus a migration for a worst case above 5,000,000 microcredits)",
                                      codes=["BILLING_APPROVAL_MISSING", "ESTIMATE_ABOVE_PROPOSED_PER_REQUEST_LIMIT"],
                                      source=f"{ACT} PROPOSED_BUDGET; apps/backend/migrations/versions/"
                                             "0019_billing_approval.py"),
        "maximum_possible_charge": _cell("PENDING_OWNER", "L3 presenter: script bounded to 456 chars = ONE 60 s "
                                         "increment: ESTIMATED USD 3.00-6.00", value=_line(plan, "L3", "presenter"),
                                         source="apps/backend/src/brain_nexus/media/video_tasks.py duration_bound_s"),
        "output_validation": _cell("IMPLEMENTED", "the clip is ingested with hash + size re-verified and probed "
                                   "(MP4, duration)", source="apps/backend/src/brain_nexus/media/render/"
                                                             "presenter_video.py ingest_real"),
        "storage_integration": _cell("IMPLEMENTED", "clip, thumbnail and captions stored in the configured media "
                                     "store", source=f"{PA}"),
    })
    return cells


def _cloudinary(t: dict[str, Any], plan: dict[str, Any], live: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    creds = t.get("credentials") or {}
    absent = sorted(k for k, v in creds.items() if not v)
    blockers = list(t.get("blockers") or [])
    cells = _common("cloudinary")
    cells.update({
        "credential_presence": _cell("READY" if creds and not absent else "MISSING", "CLOUDINARY_CLOUD_NAME, "
                                     "CLOUDINARY_API_KEY, CLOUDINARY_API_SECRET presence (names only; not listed in "
                                     "the Mission 40 names-only record)", codes=[f"{k}_ABSENT" for k in absent],
                                     tool=TOOLS["cloudinary"]),
        "endpoints": _cell("IMPLEMENTED", "Upload API (signed, authenticated delivery) and Admin API (HUMAN ONLY "
                           "check / reconcile / purge) on https://api.cloudinary.com/v1_1", source=f"{CS} API_BASE"),
        "models": _cell("NOT_APPLICABLE", "capability cloudinary-media-store (authorize --models "
                        "cloudinary-media-store)"),
        "current_pricing": _cell("PENDING_OWNER", "cost_basis PENDING_OWNER (OWNER_ATTESTED_FREE_PLAN only for a "
                                 "free-plan account; a paid plan needs a rate card)",
                                 codes=["COST_BASIS_PENDING_OWNER"], source=f"{CS} settings_problems"),
        "account_limits": _cell("PENDING_OWNER", "plan limits (max_bytes) stay PENDING_OWNER defaults until the owner "
                                "edits .local/cloudinary_store.json", tool=TOOLS["cloudinary"],
                                codes=[b for b in blockers if b in ("CONFIG_MISSING",)]),
        "permissions": _activation("cloudinary", live) if live is not None else _cell(
            "MISSING", "activation records + backend selection (BN_MEDIA_STORE_BACKEND=cloudinary); the API secret "
            "is account-wide (dedicated product environment key: PENDING_OWNER)", tool=TOOLS["cloudinary"],
            codes=blockers + ["OWNER_VERIFICATION_PENDING", "HUMAN_GO_MISSING"], source=ACTIVATION_STATUS_SOURCE),
        "avatar_voice_consent": _cell("NOT_APPLICABLE", "a store holds no likeness decision (consent is checked "
                                      "before generation)"),
        "external_audio_compatibility": _cell("NOT_APPLICABLE", "a store does not process audio"),
        "budget_configuration": _cell("HELD", f"CONFLICT: each upload reserves one GO request and one GO allows at "
                                      f"most {GO_MAX_REQUESTS} (24 h); the live first stage stores up to "
                                      f"{STAGE_STORE_UPLOADS['first']} objects (ESTIMATED upper bound; the mock "
                                      f"first stage stored {MOCK_FIRST_STAGE_OBJECTS[0]} and "
                                      f"{MOCK_FIRST_STAGE_OBJECTS[1]} on a fresh brand). The preflight refuses "
                                      "CLOUDINARY_GO_UPLOADS_INSUFFICIENT: a reviewed L00 decision (see the "
                                      "checklist)",
                                      codes=["STAGE_UPLOADS_ABOVE_GO_MAX_REQUESTS", "BILLING_APPROVAL_MISSING",
                                             "HUMAN_GO_MISSING"],
                                      source=f"{ACT} GO_MAX_REQUESTS; {CO}; apps/backend/src/brain_nexus/media/"
                                             "benchmark/costs.py STAGE_STORE_UPLOADS"),
        "maximum_possible_charge": _cell("PENDING_OWNER", "cost basis PENDING_OWNER", value=_line(plan, "L1",
                                                                                                    "store")),
        "idempotency": _cell("IMPLEMENTED", "public id derived from the content hash; one object per (tenant, "
                             "brand, provider, sha256)",
                             source="apps/backend/migrations/versions/0041_cloudinary_media_store.py; "
                                    "test_m41_lb_cloudinary_db.py"),
        "reconciliation": _cell("IMPLEMENTED", "database records vs the Cloudinary listing (HUMAN ONLY, report "
                                "only); usage journal ingest", source=f"{CO} reconcile, ingest_usage; ./dev.sh "
                                                                     "cloudinary reconcile --tenant T"),
        "output_validation": _cell("IMPLEMENTED", "every read re-verifies the stored hash; short-lived authorized "
                                   "delivery (an expiring URL is never the asset identity)", source=CS),
        "storage_integration": _cell("IMPLEMENTED", "selected only with BN_MEDIA_STORE_BACKEND=cloudinary AND live "
                                     "records; otherwise 503 CLOUDINARY_NOT_AUTHORIZED, never a fallback",
                                     source="apps/backend/src/brain_nexus/media/media_jobs.py job_store; "
                                            f"{CO} storage_identity",
                                     codes=[b for b in blockers if b == "BACKEND_NOT_SELECTED"]),
    })
    return cells


def _youtube(t: dict[str, Any], plan: dict[str, Any], live: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    creds = t.get("credentials") or {}
    absent = sorted(k for k, v in creds.items() if v != "present")
    reasons = [r.get("code") for r in t.get("reasons") or [] if r.get("code")]
    src = "apps/backend/src/brain_nexus/publishing/youtube"
    return {
        "credential_presence": _cell("READY" if creds and not absent else "MISSING", "GOOGLE_CLIENT_ID, "
                                     "GOOGLE_CLIENT_SECRET, YOUTUBE_API_KEY, BN_YOUTUBE_TOKEN_KEY presence; the "
                                     "names-only record lists no refresh token (no channel connected)",
                                     codes=[f"{k}_ABSENT" for k in absent] + reasons, tool=TOOLS["youtube"],
                                     source=NAMES_ONLY_RECORD),
        "endpoints": _cell("IMPLEMENTED", "OAuth token endpoint, Data API resumable upload, Analytics / Reporting "
                           "(sandbox transport; real transport OFF)", source=f"{src}/google_api.py, upload.py"),
        "models": _cell("NOT_APPLICABLE", "no model"),
        "current_pricing": _cell("NOT_APPLICABLE", "no charge (quota units only)"),
        "account_limits": _cell("PENDING_OWNER", "the project's daily quota is the configured default until the "
                                "owner verifies it", source=f"{src}/config.py (BN_YOUTUBE_DAILY_UNITS)"),
        "permissions": _cell("HELD", "OAuth consent and channel authorization are owner actions (no OAuth flow by "
                             "the AI); the benchmark never uploads", codes=["CHANNEL_NOT_AUTHORIZED"]),
        "avatar_voice_consent": _cell("NOT_APPLICABLE", "not a generation provider"),
        "external_audio_compatibility": _cell("NOT_APPLICABLE", "not a generation provider"),
        "budget_configuration": _cell("NOT_APPLICABLE", "no charge"),
        "maximum_possible_charge": _cell("NOT_APPLICABLE", "USD 0: thumbnails are produced, never uploaded"),
        "idempotency": _cell("IMPLEMENTED", "one publisher per physical account through the sole delivery gateway; a "
                             "duplicate never double-publishes (sandbox)", source="apps/backend/src/brain_nexus/"
                                                                                   "publishing"),
        "reconciliation": _cell("NOT_APPLICABLE", "no charge and no upload in the benchmark"),
        "kill_switch": _cell("HELD", "live publishing OFF; a disabled platform provably denies",
                             source="test_publishing.py"),
        "output_validation": _cell("IMPLEMENTED", "thumbnails validated (16:9 long-form / 9:16 Shorts) by the "
                                   "composer checks and the creative QC",
                                   source="apps/backend/src/brain_nexus/media/composer/checks.py validate_thumbnail"),
        "storage_integration": _cell("NOT_APPLICABLE", "no upload: thumbnails stay in the brand's media store"),
    }


def _line(plan: dict[str, Any] | None, item: str, step: str) -> dict[str, Any] | None:
    for x in (plan or {}).get("lines") or []:
        if x.get("item") == item and x.get("step") == step:
            return {k: x.get(k) for k in ("label", "max_usd_low", "max_usd_high", "max_microcredits", "derivation")}
    return None


def reduce_tool(prov: str, raw: dict[str, Any] | None) -> dict[str, Any]:
    """Only check names, statuses, codes and presence booleans of a tool output (never a value or identifier)."""
    raw = raw or {}
    out: dict[str, Any] = {"ready": bool(raw.get("ready")), "network_calls": raw.get("network_calls", 0)}
    if prov == "youtube":
        out["credentials"] = {k: ("present" if v == "present" else "absent")
                              for k, v in (raw.get("credentials") or {}).items()}
        out["reasons"] = [{"code": r.get("code")} for r in raw.get("reasons") or []]
        out["ready"] = raw.get("status") == "READY_FOR_SANDBOX"
        return out
    if prov == "cloudinary":
        out["credentials"] = {k: bool((v or {}).get("present")) for k, v in (raw.get("credentials") or {}).items()}
        out["blockers"] = sorted(str(b) for b in raw.get("blockers") or [])
        out["backend_selected"] = raw.get("backend_selected") if raw.get("backend_selected") in (
            "local", "s3", "cloudinary") else None
        return out
    checks = []
    for c in raw.get("checks") or []:
        codes = c.get("codes") if isinstance(c.get("codes"), list) else ([c["code"]] if c.get("code") else [])
        checks.append({"check": str(c.get("check")), "status": str(c.get("status")),
                       "codes": [str(x) for x in codes][:8]})
    out["checks"] = checks
    miss = raw.get("missing") or []
    out["missing"] = sorted({(m.get("code") if isinstance(m, dict) else str(m)) for m in miss if m})
    return out


def matrix(tools: dict[str, dict[str, Any]], *, plan: dict[str, Any] | None = None,
           live_records: dict[str, dict[str, Any]] | None = None, generated_on: str | None = None) -> dict[str, Any]:
    """The 5 x 15 matrix from REDUCED tool outputs (``reduce_tool``) and the first stage's live cost plan."""
    build = {"openai": _openai, "elevenlabs": _elevenlabs, "heygen": _heygen, "cloudinary": _cloudinary,
             "youtube": _youtube}
    rows = []
    for prov in PROVIDERS:
        t = tools.get(prov) or {}
        cells = build[prov](t, plan or {}, (live_records or {}).get(prov))
        assert set(cells) == {k for k, _ in CHECKS}, (prov, set(cells) ^ {k for k, _ in CHECKS})
        cells["credential_presence"]["recorded_presence"] = {**RECORDED_PRESENCE[prov], "source": NAMES_ONLY_RECORD,
                                                             "recorded_on": "2026-12-24"}
        rows.append({"provider_id": prov, "tool": TOOLS[prov], "tool_ready": bool(t.get("ready")),
                     "tool_network_calls": t.get("network_calls", 0),
                     "cells": [{"check": k, "label": lab, **cells[k]} for k, lab in CHECKS]})
    pending = [f"{r['provider_id']}:{c['check']}" for r in rows for c in r["cells"] if c["status"] == "PENDING_OWNER"]
    held = [f"{r['provider_id']}:{c['check']}" for r in rows for c in r["cells"] if c["status"] == "HELD"]
    counts = {s: sum(1 for r in rows for c in r["cells"] if c["status"] == s) for s in STATUSES}
    # the live first stage uses OpenAI, ElevenLabs, HeyGen and Cloudinary (YouTube is never called by the benchmark)
    blocking = [f"{r['provider_id']}:{c['check']}" for r in rows if r["provider_id"] in FIRST_STAGE_PROVIDERS
                for c in r["cells"] if c["status"] in ("MISSING", "PENDING_OWNER", "HELD")]
    return {"schema_id": SCHEMA_ID, "label": LABEL, "generated_on": generated_on, "providers": list(PROVIDERS),
            "checks": [{"check": k, "label": lab} for k, lab in CHECKS], "statuses": list(STATUSES), "rows": rows,
            "counts": counts, "pending_owner": pending, "held": held, "first_stage_blocking": blocking,
            "ready_for_live_first_stage": not blocking,
            "network_calls": 0, "names_only_record": NAMES_ONLY_RECORD,
            "note": "plan, not an authorization: every cell is a tool output (codes only), a code path, or "
                    "PENDING_OWNER / HELD; AI-read prices are ESTIMATED and never admissible"}


__all__ = ["CHECKS", "FIRST_STAGE_PROVIDERS", "PROVIDERS", "SCHEMA_ID", "STATUSES", "TOOLS", "matrix", "reduce_tool"]

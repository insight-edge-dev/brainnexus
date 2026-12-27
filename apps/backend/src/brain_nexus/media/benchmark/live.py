"""Provider samples of the benchmark: request preparation, the live-mode preflight, the stage reservation and the
gated execution (Mission 41 Lane E, operator-approved beyond RC4).

The samples (L1 artwork image, L2 narration, L3 presenter clip) are built with the SAME request builders production
uses (``provider_tasks.prepare_image``, ``voice_tasks.prepare_narration`` / ``provider_tasks.prepare_voiceover``,
``video_tasks.prepare_avatar_video``: consent, voice, clip-bound and segmentation checks included) for the provider
the provider-pipeline configuration selects for the brand (``provider_pipeline.resolve`` + ``for_mode``).

Live mode, BEFORE anything is submitted (``preflight``): every activation record (owner verification of the config
hash, provider approval with the routed model, independent billing approval, a live GO for this operator), the
registry decision, routing, an admissible owner-verified rate (the gateway's own read-only estimate), the adapter,
kill switches and the staging shutdown, the consents, the media store selection, the Cloudinary GO's upload requests
left against the objects the stage stores, and the stage maximum against the approved per-request, per-run, daily,
total and GO limits (what is LEFT of each, from the authoritative ledgers). When the owner's development authorization
decides (PROPOSED ADR-0072), its limits and its installation-wide ledger replace the activation records and the GO; for a
client's paid run (PROPOSED ADR-0076) the client's budget, the confirmed maximum of the run and the owner's ceilings do. Any
problem refuses the whole stage with
every code and ``network_calls: 0``; nothing is reserved. When everything holds, the stage maximum is recorded as
the stage reservation and each provider gets a ``RunExecuteHandle`` whose client-side ceiling is that provider's
share (never more than approved, never raised later).

Execution (``execute_samples``) sends the samples in order through those handles (the gateway re-checks every gate
and reserves per request), with deterministic billable keys, so a replay never submits twice (a duplicate SUCCEEDED
request replays its stored answer; a duplicate UNCERTAIN request stays HOLD). The run halts at the first refusal,
failure or uncertain charge: an UNCERTAIN charge is never retried, it waits for the billing approver's
reconciliation (``./dev.sh <provider> reconcile``). Non-synthetic answers are ingested with provider provenance
(rights UNKNOWN, publish BLOCKED); synthetic mock answers get the product's own SYNTHETIC stand-ins.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import text

from brain_nexus.media.benchmark.definition import BenchmarkDefinition, BenchmarkSample, definition

LIVE_SAMPLES = ("L1", "L2", "L3")
ROLE_OF = {"L1": "text", "L2": "narration", "L3": "presenter"}


@dataclass
class SampleInputs:
    """Owner-chosen ids for a live run (never invented): HeyGen avatar + voice, ElevenLabs voice. Consent registries
    default to the git-ignored owner files; tests inject them."""

    avatar_id: str | None = None
    presenter_voice_id: str | None = None
    narration_voice_id: str | None = None
    language: str = "en"
    avatar_consents: dict[str, Any] | None = None
    voice_consents: dict[str, Any] | None = None
    as_of: date | None = None


@dataclass
class PreparedSample:
    sample_id: str
    provider_id: str
    request: Any | None            # ProviderRequest (None when HELD / not applicable)
    status: str                    # PREPARED | HELD | NOT_APPLICABLE
    reason: str
    spec_sha256: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


def providers_for(pipeline: Any, mode: str) -> dict[str, str]:
    sel = pipeline.for_mode("real" if mode == "live" else "mock")
    return {"text": sel.text, "narration": sel.narration, "presenter": sel.presenter,
            "presenter_audio": sel.presenter_audio}


def run_key(run_id: str) -> str:
    """The gateway run id of a benchmark run (per-run limits and the run ceiling are keyed by it)."""
    return f"bm41-{run_id}"


def _task_id(sample_id: str) -> str:
    return f"bm41-{sample_id.lower()}"


def prepare_samples(*, tenant_id: str, brand_id: str, correlation_id: str, gateway_run_id: str,
                    providers: dict[str, str], inputs: SampleInputs, sample_ids: tuple[str, ...] = LIVE_SAMPLES,
                    d: BenchmarkDefinition | None = None) -> dict[str, PreparedSample]:
    from brain_nexus.media import provider_tasks as pt
    from brain_nexus.media import video_tasks as vt
    from brain_nexus.media import voice_tasks as vo

    d = d or definition()
    out: dict[str, PreparedSample] = {}
    for sid in sample_ids:
        s: BenchmarkSample = d.sample(sid)
        prov = providers.get(ROLE_OF[sid], "none")
        if sid == "L1":
            task = pt.ImageTask(task_id=_task_id(sid), brief=s.text, width=s.width or 1024,
                                height=s.height or 1024, quality="low", purpose="feed_visual")
            p = pt.prepare_image(task, tenant_id=tenant_id, brand_id=brand_id, correlation_id=correlation_id,
                                 provider_id=prov, run_id=gateway_run_id)
            out[sid] = PreparedSample(sid, prov, p.request, p.status, p.reason, p.spec_sha256)
        elif sid == "L2":
            if prov == "none":
                out[sid] = PreparedSample(sid, prov, None, "NOT_APPLICABLE", "the provider pipeline selects no "
                                                                             "narration")
                continue
            if s.max_chars is not None and len(s.text) > s.max_chars:
                out[sid] = PreparedSample(sid, prov, None, "HELD", f"SCRIPT_ABOVE_BOUND: {len(s.text)} > "
                                                                   f"{s.max_chars} chars (never truncated)")
                continue
            if prov == "elevenlabs":
                tasks = vo.prepare_narration(
                    vo.NarrationTask(task_id=_task_id(sid), script=s.text, language=inputs.language,
                                     voice_id=inputs.narration_voice_id, use="short_narration"),
                    tenant_id=tenant_id, brand_id=brand_id, correlation_id=correlation_id,
                    consents=inputs.voice_consents if inputs.voice_consents is not None else vo.load_consents_safe(),
                    as_of=inputs.as_of, run_id=gateway_run_id)
                if len(tasks) != 1:
                    out[sid] = PreparedSample(sid, prov, None, "HELD", "SEGMENTED: the sample must be one request")
                    continue
                t = tasks[0]
                out[sid] = PreparedSample(sid, prov, t.request, t.status, t.reason, t.spec_sha256)
            else:  # mock (synthetic) or openai (held without an owner-approved voice: none is invented)
                t = pt.prepare_voiceover(pt.VoiceTask(task_id=_task_id(sid), script=s.text,
                                                      voice_id=inputs.narration_voice_id if prov != "mock" else None,
                                                      language=inputs.language),
                                         tenant_id=tenant_id, brand_id=brand_id, correlation_id=correlation_id,
                                         provider_id=prov, run_id=gateway_run_id)
                out[sid] = PreparedSample(sid, prov, t.request, t.status, t.reason, t.spec_sha256)
        elif sid == "L3":
            if prov == "none":
                out[sid] = PreparedSample(sid, prov, None, "NOT_APPLICABLE", "the provider pipeline selects no "
                                                                             "presenter")
                continue
            if s.max_chars is not None and len(s.text) > s.max_chars:
                out[sid] = PreparedSample(sid, prov, None, "HELD", f"SCRIPT_ABOVE_BOUND: {len(s.text)} > "
                                                                   f"{s.max_chars} chars (never truncated)")
                continue
            mock = prov == "mock"
            avatar = vt.MOCK_AVATAR if mock else inputs.avatar_id
            voice = vt.MOCK_VOICE if mock else inputs.presenter_voice_id
            if not avatar or not voice:
                out[sid] = PreparedSample(sid, prov, None, "HELD", "AVATAR_OR_VOICE_PENDING_OWNER: the owner names "
                                          "a consented avatar and its approved voice (none is invented)")
                continue
            from brain_nexus.media.render import presenter_video as pv

            task = vt.AvatarVideoTask(task_id=_task_id(sid), script=s.text, avatar_id=avatar, voice_id=voice,
                                      aspect_ratio="9:16", use="short_presenter", language=inputs.language)
            consents = inputs.avatar_consents if inputs.avatar_consents is not None else \
                pv.load_consents_safe(prov, None)
            p = vt.prepare_avatar_video(task, tenant_id=tenant_id, brand_id=brand_id, correlation_id=correlation_id,
                                        provider_id=prov, consents=consents, billing_increment_s=pv._increment(),
                                        as_of=inputs.as_of, run_id=gateway_run_id)
            out[sid] = PreparedSample(sid, prov, p.request, p.status, p.reason, p.spec_sha256,
                                      {"bound_s": (p.request.max_output_units if p.request is not None else None),
                                       "chars": len(s.text)})
    return out


# ---- preflight -------------------------------------------------------------------------------------------------------
def _spent(conn: Any, tenant_id: str, provider_id: str, *, day: bool = False, run_id: str | None = None) -> int:
    """Non-synthetic spend of the provider (reserved, uncertain and settled), as the gateway counts it."""
    from brain_nexus.connectors.provider_gateway import ProviderGateway

    sql = ProviderGateway._SPENT_SQL
    params: dict[str, Any] = {"t": tenant_id, "p": provider_id, "s": False}
    if day:
        sql += " AND r.created_at >= date_trunc('day', now())"
    if run_id is not None:
        sql += " AND r.idempotency_key LIKE :k"
        params["k"] = f"pr:{hashlib.sha256(run_id.encode()).hexdigest()[:16]}:%"
    return int(conn.execute(text(sql), params).scalar_one())


PRIOR_CODES = {"UNCERTAIN": "RECONCILIATION_REQUIRED", "PENDING": "DUPLICATE_IN_FLIGHT", "SENT": "DUPLICATE_IN_FLIGHT"}


def _priors(gw: Any, tenant_id: str, brand_id: str, prepared: dict[str, PreparedSample]) -> dict[str, str]:
    """The state of an earlier gateway request with the same billable key (deterministic keys: the same sample of
    the same brand is the same request), per sample id. Read-only."""
    keys = {sid: ps.request.idempotency_key for sid, ps in prepared.items()
            if ps.request is not None and ps.status == "PREPARED" and ps.provider_id != "mock"}
    if not keys:
        return {}
    with gw.db.scoped(tenant_id, brand_id) as conn:
        rows = conn.execute(text("SELECT idempotency_key, state FROM provider_requests WHERE tenant_id=:t"
                                 " AND idempotency_key = ANY(:k)"), {"t": tenant_id, "k": list(keys.values())}).all()
    state = {str(k): str(s) for k, s in rows}
    return {sid: state[k] for sid, k in keys.items() if k in state}


def _route(gw: Any, request: Any) -> tuple[Any | None, str | None]:
    from brain_nexus.connectors.provider_types import ProviderError

    if gw.route_resolver is None or request.model_id is not None:
        return request, None
    try:
        return gw.route_resolver(request), None
    except ProviderError as e:
        return None, str(e.message)[:200]


def _store_capacity(gw: Any, conn: Any, tenant_id: str, uploads: int, miss: Any) -> dict[str, Any]:
    """The Cloudinary GO must cover every upload of the stage BEFORE any provider is paid: an output that cannot be
    stored would halt the run after the spend (INGEST_FAILED). One upload = one GO request (``_go_usage``)."""
    from brain_nexus.connectors import activation_b91 as act

    if (a := gw.development(conn, tenant_id, "cloudinary")) is not None:  # the owner's development authorization
        from brain_nexus.connectors import development_mode as dev

        left = int(a["max_requests"]) - dev.used_requests(conn, a)
        if left < uploads:
            miss("CLOUDINARY_GO_UPLOADS_INSUFFICIENT", f"the development authorization has {left} uploads left; the stage "
                 f"uploads up to {uploads} finished files", "cloudinary")
        return {"planned_uploads": uploads, "go_max_requests": int(a["max_requests"]), "go_requests_left": left}
    go = act.latest(conn, tenant_id, "cloudinary", "GO")
    if go is None:
        miss("CLOUDINARY_GO_MISSING", f"no live Cloudinary GO: the stage stores up to {uploads} objects and each "
             "upload is one GO request", "cloudinary")
        return {"planned_uploads": uploads, "go_max_requests": None, "go_requests_left": None}
    used, _spent_go = act._go_usage(conn, tenant_id, "cloudinary", go["created_at"])
    left = int(go["max_requests"]) - used
    if left < uploads:
        miss("CLOUDINARY_GO_UPLOADS_INSUFFICIENT", f"the Cloudinary GO has {left} upload requests left; the stage "
             f"uploads up to {uploads} finished files (one GO request each; at most {act.GO_MAX_REQUESTS} per GO)",
             "cloudinary")
    return {"planned_uploads": uploads, "go_max_requests": int(go["max_requests"]), "go_requests_left": left}


class _Problems:
    """Every missing pre-condition once: one already reported for all providers or samples is not repeated."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def __call__(self, code: str, detail: str, provider: str | None = None, sample: str | None = None) -> None:
        if any(x["code"] == code and x["provider_id"] in (None, provider) and x["sample_id"] in (None, sample)
               for x in self.rows):
            return
        self.rows.append({"code": code, "detail": detail[:300], "provider_id": provider, "sample_id": sample})


def _check_requests(gw: Any, principal: Any, prepared: dict[str, PreparedSample], expected: dict[str, str | None],
                    miss: _Problems) -> tuple[dict[str, Any], dict[str, int], dict[str, int], dict[str, Any]]:
    """The request part of a live check: route, admissible rate, earlier outcome, every activation record and what is
    left of every approved limit. Returns (per provider items, new spend, handle ceilings, limits seen)."""
    from brain_nexus.connectors import activation_b91 as act
    from brain_nexus.connectors import client_spend as cs
    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.connectors.provider_gateway import APPROVED_DECISIONS, estimate_request

    client = getattr(gw, "paid_run", None) is not None  # a client's own content (Mission 45)
    t, b = principal.scope.tenant_id, principal.scope.brand_id
    # (sample, estimate, routed request, replay): a replay = an earlier SUCCEEDED request with the same billable key
    # (the gateway answers it from its record: no provider call, no new spend, no GO request)
    per_provider: dict[str, list[tuple[str, int | None, Any, bool]]] = {}
    priors = _priors(gw, t, b, prepared)
    for sid, ps in prepared.items():
        want = expected.get(sid)
        if ps.provider_id == "mock":
            miss("MOCK_PROVIDER_IN_LIVE_MODE", "the provider pipeline resolves this step to the mock provider",
                 "mock", sid)
            continue
        if want is not None and ps.provider_id != want:
            miss("PIPELINE_PROVIDER_MISMATCH", f"{sid} is defined for {want}; the brand's provider pipeline resolves "
                 f"{ps.provider_id!r} (owner config .local/provider_pipelines.json; the benchmark never overrides it)",
                 ps.provider_id, sid)
            continue
        if ps.status == "NOT_APPLICABLE":
            continue
        if ps.status != "PREPARED" or ps.request is None:
            code = ps.reason.split(":")[0].strip() or "SAMPLE_HELD"
            miss(code, ps.reason, ps.provider_id, sid)
            continue
        prior = priors.get(sid)
        if prior is not None and prior != "SUCCEEDED":  # never re-sent: the gateway would refuse or hold it
            miss(PRIOR_CODES.get(prior, "PRIOR_REQUEST_FINAL"),
                 f"{sid}: an earlier request with this billable key is {prior}"
                 + (": the billing approver reconciles it first (./dev.sh "
                    f"{ps.provider_id} reconcile --request-key {ps.request.idempotency_key}); it is never retried"
                    if prior == "UNCERTAIN" else ": the gateway never sends it again (a new variant is an owner "
                                                 "decision)"), ps.provider_id, sid)
            continue
        routed, why = _route(gw, ps.request)
        if routed is None or routed.model_id is None:
            miss("MODEL_NOT_ROUTED", why or "no owner-verified route for this request", ps.provider_id, sid)
            per_provider.setdefault(ps.provider_id, []).append((sid, None, ps.request, False))
            continue
        est = estimate_request(gw, routed)
        if est is None:
            miss("COST_UNKNOWN", "no admissible OWNER_VERIFIED rate (an AI-read price is never admissible)",
                 ps.provider_id, sid)
        per_provider.setdefault(ps.provider_id, []).append((sid, est, routed, prior == "SUCCEEDED"))
    reservation: dict[str, int] = {}
    ceilings: dict[str, int] = {}
    limits_seen: dict[str, Any] = {}
    with gw.db.scoped(t) as conn:
        tests = {prov: a for prov in per_provider if (a := gw.development(conn, t, prov)) is not None}
    for prov, items in sorted(per_provider.items()):  # the gateway's own staging readiness (records, allow-lists)
        for m in [] if prov in tests or client else gw.staging_readiness(t, prov, [r.model_id for _s, _e, r, _rp in items]):
            miss(m["code"], m["detail"], prov)
    with gw.db.scoped(t) as conn:
        for prov, items in sorted(per_provider.items()):
            spec = gw.registry.get(prov)
            if spec is None or gw._decision(spec) not in APPROVED_DECISIONS:
                miss("PROVIDER_NOT_APPROVED", "the registry decision is not APPROVED", prov)
            if prov not in gw._factories:
                miss("ADAPTER_NOT_REGISTERED", "no adapter factory is registered for this provider", prov)
            ks = gw.kill_switch_status(t, prov)
            if ks.get("kill_switch"):
                miss("KILL_SWITCH_ACTIVE", f"kill switch {ks['kill_switch']}", prov)
            if ks.get("staging_shutdown"):
                miss("STAGING_SHUTDOWN", f"emergency shutdown ({ks['staging_shutdown']})", prov)
            new = [(s, e) for s, e, _r, rp in items if not rp]
            known = None if any(e is None for _s, e, _r, _rp in items) else sum(int(e) for _s, e in new)
            models = [r.model_id for _s, _e, r, _rp in items]
            a = tests.get(prov)
            if client:
                with gw.db.scoped(t, b) as of_brand:
                    for code in cs.order_problems(of_brand, gw, principal, prov, known or 0):
                        miss(code, cs.details([code]), prov)
            elif a is not None:  # the owner's development authorization decides; what is left of it is checked below
                for m in dev.problems(conn, a, config_sha256=gw.provider_config_sha256, model_ids=models,
                                      actor_id=principal.actor_id, human=bool(getattr(principal, "human", False)),
                                      facts=dev.facts_of(gw)):
                    if m["code"] != "DEVELOPMENT_REQUESTS_USED" or new:
                        miss(m["code"], m["detail"], prov)
            elif gw.activation_required:
                for m in act.activation_problems(conn, t, prov, config_sha256=gw.provider_config_sha256,
                                                 model_ids=models, estimate_microcredits=known or 0,
                                                 actor_id=principal.actor_id):
                    if m["code"] == "GO_EXHAUSTED" and not new:
                        continue  # replays only: the gateway answers them from its record (no GO request)
                    miss(m["code"], m["detail"], prov)
            else:
                miss("ACTIVATION_NOT_REQUIRED_BY_GATEWAY", "the gateway is not configured with the activation records "
                                                           "(no owner provider config): refused", prov)
            lim = cs.limit_of(prov) if client else act.billing_limit(conn, t, prov) if a is None else dev.limit_of(a)
            go = None if client else act.latest(conn, t, prov, "GO") if a is None else a
            limits_seen[prov] = {"billing": lim, "go": None if go is None else {
                "max_requests": int(go["max_requests"]), "max_microcredits": int(go["max_microcredits"])}}
            if known is None or lim is None:
                continue
            for s, e in new:
                if e is not None and e > int(lim["per_request_max_microcredits"]):
                    miss("STAGE_ABOVE_PER_REQUEST_LIMIT", f"{s}: estimate {e} > approved per-request "
                         f"{lim['per_request_max_microcredits']} microcredits", prov, s)
            gw_run = items[0][2].run_id
            run_used = _spent(conn, t, prov, run_id=gw_run) if a is None else \
                dev.committed(conn, prov, tenant_id=t, run_id=gw_run)
            if run_used + known > int(lim["per_run_max_microcredits"]):
                miss("STAGE_ABOVE_PER_RUN_LIMIT", f"run {run_used} + stage {known} > approved per-run "
                     f"{lim['per_run_max_microcredits']}", prov)
            day_used = _spent(conn, t, prov, day=True) if a is None else dev.committed(conn, prov, today=True)
            if day_used + known > int(lim["daily_max_microcredits"]):
                miss("DAILY_BUDGET_EXHAUSTED", f"today {day_used} + stage {known} > approved daily "
                     f"{lim['daily_max_microcredits']}", prov)
            total_used = _spent(conn, t, prov) if a is None else dev.committed(conn, prov)
            if total_used + known > int(lim["max_microcredits"]):
                miss("TOTAL_BUDGET_EXHAUSTED", f"used {total_used} + stage {known} > approved total "
                     f"{lim['max_microcredits']}", prov)
            if go is not None and new:  # the GO's microcredit ceiling is checked by activation_problems
                n = act._go_usage(conn, t, prov, go["created_at"])[0] if a is None else dev.used_requests(conn, a)
                if n + len(new) > int(go["max_requests"]):
                    miss("GO_REQUESTS_INSUFFICIENT", f"GO requests left {int(go['max_requests']) - n} < "
                         f"{len(new)} needed", prov)
            reservation[prov] = known
            # the run handle counts a replayed answer at its recorded cost: its ceiling covers every request of the
            # provider in this stage (new spend stays bounded by the reservation above: a replay spends nothing)
            ceilings[prov] = sum(int(e) for _s, e, _r, _rp in items if e is not None)
        if (tests or client) and (total := dev.committed(conn) + sum(v for k, v in reservation.items() if client or k in tests)
                                  ) > dev.TOTAL_CAP:
            miss("TOTAL_BUDGET_EXHAUSTED", f"tests and client content of all providers together would reach {total} of "
                 f"{dev.TOTAL_CAP} microcredits")
    return per_provider, reservation, ceilings, limits_seen


def check(gw: Any, principal: Any, prepared: dict[str, PreparedSample], *, confirm_spend: bool,
          max_microcredits: int | None, expected: dict[str, str | None] | None = None,
          store_uploads: int | None = None, miss: _Problems | None = None) -> dict[str, Any]:
    """Every live pre-condition of a set of prepared requests, all problems and not only the first. Read-only: no
    adapter, no reservation. ``store_uploads``: finished files that will go to Cloudinary, checked against its GO."""
    miss = miss or _Problems()
    t = principal.scope.tenant_id
    if not getattr(principal, "human", False):
        miss("HUMAN_OPERATOR_REQUIRED", "real generation is started by a named human operator")
    if not confirm_spend:
        miss("CONFIRM_SPEND_REQUIRED", "confirm_spend must be true for a live run")
    if not gw.real_execution_enabled():
        miss("REAL_EXECUTION_DISABLED", "BN_PROVIDER_REAL_ENABLED is not 1")
    per_provider, reservation, ceilings, limits_seen = _check_requests(gw, principal, prepared, expected or {}, miss)
    from brain_nexus.media import provider_accounts as pa

    # our pieces are commercial: the plan of the account has to allow it (Mission 44)
    voices = [str(r.options["voice_id"]) for _s, _e, r, _rp in per_provider.get("elevenlabs", ()) if r.options.get("voice_id")]
    facts = (getattr(gw, "account_facts", None) or pa.load)()
    for code, prov, why in pa.problems(facts, list(per_provider), voice_ids=voices):
        miss(code, why, prov)
    if any(r.operation.value in ("image", "video") for _s, _e, r, _rp in per_provider.get("elevenlabs", ())) and (small := pa.too_small_for_pictures(facts)):
        miss(small[0], small[2], small[1])
    notes = pa.warnings(facts, voices)
    if speech := [r for _s, _e, r, replay in per_provider.get("elevenlabs", ()) if not replay and r.operation.value == "speech"]:
        from brain_nexus.connectors import speech_credits as sc

        with gw.db.scoped(t) as conn:  # all of it before the first order, not half of it after the pictures are paid
            credits, have = sum(sc.needed(conn, r) for r in speech), sc.balance(conn, facts)
        if have is None:
            miss(sc.UNKNOWN, "nobody has read the credits of the ElevenLabs account yet (./dev.sh activate-benchmark "
                             "--read-accounts, or the reading in the Avatar & Voice Studio)", "elevenlabs")
        elif credits > have.left:
            miss(sc.EXCEEDED, f"the speech needs up to {credits} credits, {have.left} are left", "elevenlabs")
    store_seen = None
    if store_uploads:
        with gw.db.scoped(t) as conn:
            store_seen = _store_capacity(gw, conn, t, int(store_uploads), miss)
    total = sum(reservation.values())
    if max_microcredits is None:
        miss("MAX_MICROCREDITS_REQUIRED", "give the ceiling (max_microcredits) the operator accepts")
    elif reservation and total > max_microcredits:
        miss("STAGE_CEILING_BELOW_ESTIMATE", f"estimate {total} > the operator's ceiling {max_microcredits}")
    probs = miss.rows
    return {"ok": not probs, "problems": probs, "codes": sorted({p["code"] for p in probs}),
            "reservation_microcredits": reservation if not probs else {},
            "handle_ceilings_microcredits": ceilings if not probs else {},
            "replays": sorted(s for items in per_provider.values() for s, _e, _r, rp in items if rp),
            "stage_estimate_microcredits": total if reservation else None,
            "limits": {k: {"billing": (None if v["billing"] is None else {
                kk: v["billing"][kk] for kk in ("max_microcredits", "per_request_max_microcredits",
                                                "per_run_max_microcredits", "daily_max_microcredits")}),
                "go": v["go"]} for k, v in limits_seen.items()},
            "warnings": notes, "store": store_seen, "network_calls": 0, "reserved": 0 if probs else total}


def preflight(gw: Any, principal: Any, prepared: dict[str, PreparedSample], *, stage: str, confirm_spend: bool,
              max_microcredits: int | None, media_backend: str, store_uploads: int | None = None,
              expected: dict[str, str | None] | None = None, d: BenchmarkDefinition | None = None) -> dict[str, Any]:
    """``check`` for a benchmark stage: the stage must be defined for live mode, its finished files go to Cloudinary,
    and each request goes to the provider it is defined for."""
    d = d or definition()
    miss = _Problems()
    if d.stage(stage).live != "DEFINED":
        miss("LIVE_STAGE_NOT_DEFINED", f"live mode is not defined for this stage ({d.stage(stage).note})")
    if media_backend != "cloudinary":
        miss("CLOUDINARY_NOT_SELECTED", f"a live stage stores on Cloudinary; the media store is {media_backend!r}")
    known = {s.sample_id: s.live_provider for s in d.samples}
    return check(gw, principal, prepared, confirm_spend=confirm_spend, max_microcredits=max_microcredits,
                 expected=expected if expected is not None else {k: known.get(k) for k in prepared},
                 store_uploads=store_uploads if media_backend == "cloudinary" else None, miss=miss)


# ---- execution -------------------------------------------------------------------------------------------------------
def _outcome_status(out: Any) -> tuple[str, str]:
    from brain_nexus.core.contracts import Decision

    if out is None:
        return "REFUSED", "RUN_CEILING"
    if out.decision is Decision.ALLOW:
        return "SUCCEEDED", out.reason
    if out.decision is Decision.HOLD or out.reason == "UNCERTAIN" or (
            out.error is not None and getattr(out.error, "charge", None) is not None
            and out.error.charge.value != "NONE"):
        return "UNCERTAIN", out.reason
    return "REFUSED", out.reason


def execute_samples(gw: Any, principal: Any, prepared: dict[str, PreparedSample], *, gateway_run_id: str,
                    ceilings: dict[str, int | None], store: Any, ctx_factory: Any, register: Any,
                    order: tuple[str, ...] = LIVE_SAMPLES) -> dict[str, Any]:
    """Send the prepared samples in order (one handle per provider). Returns per-sample records + halt reason."""
    from brain_nexus.connectors.provider_gateway import RunExecuteHandle
    from brain_nexus.connectors.provider_types import ProviderError

    handles: dict[str, RunExecuteHandle] = {}
    records: dict[str, dict[str, Any]] = {}
    halted: dict[str, Any] | None = None
    before = dict(gw.real_calls)
    for sid in order:
        ps = prepared.get(sid)
        if ps is None:
            continue
        rec: dict[str, Any] = {"sample_id": sid, "provider_id": ps.provider_id, "prepared": ps.status,
                               "reason": ps.reason, "request_key": ps.request.idempotency_key if ps.request else None,
                               "gateway_run_id": gateway_run_id}
        records[sid] = rec
        if halted is not None:
            rec.update(status="NOT_SENT", reason=f"RUN_HALTED: {halted['code']}")
            continue
        if ps.status == "NOT_APPLICABLE":
            rec["status"] = "NOT_APPLICABLE"
            continue
        if ps.status != "PREPARED" or ps.request is None:
            rec["status"] = "HELD"
            halted = {"code": ps.reason.split(":")[0], "sample_id": sid}
            continue
        h = handles.get(ps.provider_id)
        if h is None:
            h = handles[ps.provider_id] = RunExecuteHandle(gw, principal, principal.scope, run_id=gateway_run_id,
                                                           max_microcredits=ceilings.get(ps.provider_id))
        n_before = len(h.outcomes)
        try:
            resp = h.execute(ps.request)
        except ProviderError as e:
            out = h.outcomes[-1] if len(h.outcomes) > n_before else None
            status, reason = _outcome_status(out)
            rec.update(status=status, reason=reason, error_kind=e.kind.value,
                       request_id=str(out.request_id) if out is not None and out.request_id else None,
                       reconciliation="REQUIRED: billing approver, ./dev.sh <provider> reconcile --request-key "
                                      f"{ps.request.idempotency_key} (never retried)" if status == "UNCERTAIN"
                       else None)
            halted = {"code": "RECONCILIATION_REQUIRED" if status == "UNCERTAIN" else reason, "sample_id": sid}
            continue
        out = h.outcomes[-1]
        rec.update(status="SUCCEEDED", reason=out.reason, duplicate=bool(out.duplicate),
                   request_id=str(out.request_id) if out.request_id else None, synthetic=bool(resp.synthetic),
                   model_id=resp.model_id, provider_request_ref=None if resp.synthetic else resp.provider_request_ref,
                   usage={"input_units": resp.usage.input_units, "output_units": resp.usage.output_units,
                          "cost_microcredits": resp.usage.cost_microcredits, "cost_status": resp.usage.cost_status})
        try:
            rec["assets"] = _store_output(gw, sid, ps, resp, store=store, ctx_factory=ctx_factory)
            register([a["sha256"] for a in rec["assets"]])
        except Exception as e:  # noqa: BLE001 - an ingest problem stops the run; it is recorded, never hidden
            rec["ingest"] = f"INGEST_FAILED: {getattr(e, 'code', type(e).__name__)}"
            halted = {"code": "INGEST_FAILED", "sample_id": sid}
    calls = {k: v - before.get(k, 0) for k, v in gw.real_calls.items() if v - before.get(k, 0)}
    return {"samples": records, "halted": halted, "network_calls": sum(calls.values()), "calls_by_provider": calls,
            "spent_microcredits": {k: h.spent_microcredits for k, h in handles.items()}}


def _store_output(gw: Any, sid: str, ps: PreparedSample, resp: Any, *, store: Any, ctx_factory: Any
                  ) -> list[dict[str, Any]]:
    """Non-synthetic: ingest with provider provenance (hash + size re-verified). Synthetic (mock): the product's own
    SYNTHETIC stand-ins (no provider bytes exist), labelled as such."""
    from brain_nexus.media import provider_assets as pa
    from brain_nexus.media import voice_tasks as vo

    ctx = ctx_factory()
    t, b = ctx.tenant_id, ctx.brand_id
    if not resp.synthetic:
        if resp.asset is None:
            raise pa.ProviderMediaError("ASSET_MISSING", "the provider answer carries no asset")
        role = {"L1": "provider_artwork_image", "L2": "provider_narration", "L3": "provider_presenter_video"}[sid]
        try:  # a replayed answer: its bytes were ingested by the original run (content addressed, hash re-verified)
            have = store.head(t, b, resp.asset.sha256)
        except Exception:  # noqa: BLE001 - not stored yet (AssetNotFound): ingest it below
            have = None
        if have is not None and not have.provenance.synthetic:
            return [{"role": role, "sha256": have.sha256, "mime_type": have.info.mime_type,
                     "byte_size": have.byte_size, "duration_ms": have.info.duration_ms, "synthetic": False,
                     "provider_generated": True, "label": getattr(have, "label", None), "reused": True}]
        reader = vo.gateway_reader(gw, ps.provider_id)
        if reader is None:
            raise pa.ProviderMediaError("ASSET_READER_MISSING", "no asset reader bound for this provider")
        ing = pa.ingest_gateway_asset(store, t, b, resp.asset, reader, as_of=ctx.as_of, role=role)
        return [{"role": role, "sha256": ing.sha256, "mime_type": ing.mime_type, "byte_size": ing.byte_size,
                 "duration_ms": ing.duration_ms, "synthetic": False, "provider_generated": True,
                 "label": ing.label}]
    if sid == "L1":
        return []  # the mock answers with a reference only: the creative lab draws its procedural stand-in
    if sid == "L2":
        from brain_nexus.media.render import audio as raudio
        from brain_nexus.media.render.pipelines import _store
        from brain_nexus.media.voice_tasks import estimate_duration_s

        ms = int(max(1.5, estimate_duration_s(len(ps.request.input_texts[0]))["typical_s"]) * 1000)
        wav = raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=ms, frequency_hz=196, level_dbfs=-24.0))
        a = _store(ctx, "narration_placeholder", wav, synthetic=True, provider=("mock", None),
                   label="SYNTHETIC narration stand-in (tone, not speech): mock provider answer")
        return [{"role": "narration_placeholder", "sha256": a.asset_sha256, "mime_type": a.mime_type,
                 "byte_size": a.byte_size, "duration_ms": a.duration_ms, "synthetic": True,
                 "provider_generated": False, "label": a.label}]
    from brain_nexus.media import video_tasks as vt
    from brain_nexus.media.render import presenter_video as pv

    o = ps.request.options
    task = vt.AvatarVideoTask(task_id=_task_id(sid), script=ps.request.input_texts[0], avatar_id=o["avatar_id"],
                              voice_id=o.get("voice_id") or vt.MOCK_VOICE, aspect_ratio=o.get("aspect_ratio", "9:16"),
                              use="short_presenter")
    est = int(max(2.0, len(task.script) / 14.0) * 1000)
    m = pv.mock_assets(ctx, task, est)
    if m.get("_uncertain"):
        raise pa.ProviderMediaError("RENDERER_UNAVAILABLE", m["_uncertain"])
    out = [{"role": "presenter_placeholder", "sha256": m["asset_sha256"], "duration_ms": m.get("duration_ms"),
            "synthetic": True, "provider_generated": False,
            "label": "SYNTHETIC presenter placeholder (no avatar, no AI video): mock provider answer"}]
    for k in ("thumbnail_sha256", "captions_sha256"):
        if m.get(k):
            out.append({"role": k.replace("_sha256", ""), "sha256": m[k], "synthetic": True,
                        "provider_generated": False})
    return out


__all__ = ["LIVE_SAMPLES", "PreparedSample", "ROLE_OF", "SampleInputs", "check", "execute_samples", "preflight",
           "prepare_samples", "providers_for", "run_key"]

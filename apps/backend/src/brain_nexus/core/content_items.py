"""Content Command Center read model (Mission 41 lane A; sandbox, pre-T00; operator-approved OP-04/OP-13/OP-14,
beyond RC4).

A **content item** is one piece of content a client is producing, from research to its publication receipt. It is a
read model over the authoritative records and never stores a lifecycle of its own:

* identity: ``ar-<automation run id>`` when an automation queued it (retries ``<key>:retry:<n>``, ``<key>:auto:<n>`` of that run fold into
  the same item as later versions), otherwise ``pr-<production run id>``; a regeneration recorded in
  ``content_revisions`` (migration 0042) adds its new production run to the item as the next version;
* lifecycle: derived on every read by ``derive`` (a pure function) from the production run (stages, run status,
  waiting state), the automation run, the approval row, the schedule intent and the publication jobs. "Published"
  needs a non-synthetic publication job in state PUBLISHED with a platform reference and a receipt; in this sandbox
  live publishing is OFF (``publication_jobs.live_enabled`` is constrained to false), so nothing can be published and
  a prepared schedule is only ever "Scheduled".

Scope (fail closed, deterministic): a platform administrator reads every client (each client in its own RLS scope,
every read recorded in the operator audit chain) and never acts on a client's content; everybody else is pinned to
its own tenant (and brand / property when the membership is scoped). Client principals (``client_viewer``) read only.
Supplier costs are returned only to a platform administrator or an internal cost role of the tenant. Nothing here
returns stage evidence, provenance, prompts, credential references or tokens.

"Not reported" is ``None``, never 0: a count is a real count of rows that exist; performance numbers that no verified
source recorded are ``None``.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Generator
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.core import check_words, content_about, content_index, storyboard_view
from brain_nexus.core.access_scope import whole_client
from brain_nexus.core.authz import Principal, is_client, why_not_property
from brain_nexus.core.clients import CLIENT_REQUIRED, ClientError, ClientStore, is_client_person, is_platform_admin, operator_tenant, sees_supplier_costs, target_tenant
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.plain_reasons import NEARLY_PLANNED, for_client, lifecycle_for_client, plain, stages_for_client
from brain_nexus.infra.db import Database
from brain_nexus.media.asset_roles import is_final
from brain_nexus.publishing import made_public, progress
from brain_nexus.publishing.progress import WORDS as PROGRESS

# Alembic head (Mission 41 central merges: 0041 Cloudinary store -> 0042 content items -> 0043 category intelligence).
# Single constant read by the
# migration tip tests; the orchestrator updates it when a later migration lands.
SCHEMA_REVISION = "0137_telegram_facebook"


def run_root(key: str) -> str:
    """The idempotency key of the first run of a chain of retries (by a person ``:retry:``, by itself ``:auto:``)."""
    return key.split(":retry:")[0].split(":auto:")[0]


STATUSES: tuple[str, ...] = ("researching", "planning", "generating", "rendering", "quality_review",
                             "revision_required", "awaiting_approval", "approved", "scheduled", "publishing",
                             "published", "failed", "held", "cancelled")
STATUS_LABELS = {"researching": "Researching", "planning": "Planning", "generating": "Generating",
                 "rendering": "Rendering", "quality_review": "Quality review", "revision_required": "Revision required",
                 "awaiting_approval": "Awaiting approval", "approved": "Approved", "scheduled": "Scheduled",
                 "publishing": "Publishing", "published": "Published", "failed": "Failed", "held": "Held",
                 "cancelled": "Cancelled"}
FORMAT_LABELS = {"whatsapp": "WhatsApp post", "shorts": "YouTube Short", "longform": "YouTube long-form video",
                 "static": "Static creative", "carousel": "Carousel", "article": "Article"}
LANGUAGES = {"en": "English", "hi": "Hindi"}
FORMAT_PLATFORM = {"whatsapp": "whatsapp", "static": "whatsapp", "carousel": "whatsapp", "shorts": "youtube",
                   "longform": "youtube"}  # what a plan can count
PIECE_PLATFORM = {**FORMAT_PLATFORM, "article": "website"}  # where a finished piece belongs
PRODUCTION_KIND = "production_run_b9c"
AUTOMATION_PREFIX = "production-b9c:automation:"
REGEN_PREFIX = "content-regen:"
STAGE_PHASE: dict[int, str] = {1: "researching", 2: "researching", 3: "planning", 4: "planning", 5: "planning",
                               **{i: "generating" for i in range(6, 14)}, 14: "rendering", 15: "quality_review"}
# The content timeline (research -> ... -> performance) over the nineteen production stages.
TIMELINE: tuple[tuple[str, str, tuple[int, ...]], ...] = (
    ("research", "Research", (1, 2)),
    ("planning", "Planning", (3,)),
    ("brief", "Brief", (4, 5)),
    ("generation", "Generation", (6, 7, 8, 9, 10, 11, 12, 13)),
    ("rendering", "Rendering", (14,)),
    ("quality_review", "Quality review", (15,)),
    ("approval", "Approval", (16,)),
    ("scheduling", "Scheduling", (17,)),
    ("publication", "Publication", ()),
    ("performance", "Performance", (18, 19)),
)
FINAL_STAGE = frozenset({"PASS", "HELD", "BLOCKED", "FAILED", "NOT_APPLICABLE"})
_PRECEDENCE = ("FAILED", "BLOCKED", "HELD", "WAITING", "PENDING", "PASS", "NOT_APPLICABLE")
STALL_AFTER = timedelta(minutes=15)
CONTENT_ID = re.compile(r"^(pr|ar)-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$")
SHA = re.compile(r"^[0-9a-f]{64}$")
SAFE_FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")  # a bare artifact file name (never a path)
SUBTITLE_MIMES = ("text/vtt", "application/x-subrip", "text/srt")
PREVIEWABLE = frozenset({"image/png", "image/jpeg", "image/gif", "video/mp4", "audio/wav", "text/vtt", "audio/mpeg",
                         "video/webm"})  # the creative preview route's set (sandbox/media_router._PREVIEWABLE)
AUTHOR_ROLES = frozenset({"tenant_admin", "brand_editor", "publisher"})  # = workflows.automation.store.AUTHOR_ROLES
FACETS = ("clients", "brands", "platforms", "formats", "destinations", "automations", "languages", "providers")
# a regeneration plans a calendar entry and releases the previous one: the calendar writer roles (calendar_router)
REGEN_ROLES = frozenset({"publisher", "brand_editor"})
STOPPED = ("held", "failed", "cancelled")
REGENERATE_FROM = frozenset({"revision_required", "failed", "held"})
# nobody works on such a piece: it may leave the lists. It is back by itself as soon as it moves or gets a new version.
ARCHIVE_FROM = frozenset({"revision_required", "approved", "published", "failed", "held", "cancelled"})
MAX_LIST = 100
IN_ARCHIVE = "This piece is in the archive. Bring it back first."
LIVE_OFF = ("Live publishing is switched off, so no platform has published anything and none can have confirmed it. "
            "A planned time is a plan, not a publication.")


class ContentError(ClientError):
    """Same shape as ``ClientError`` (status, code, message, details); the router maps both to ``SandboxError``."""


# ---- small helpers ------------------------------------------------------------------------------------------------
def _dt(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if isinstance(v, str) and v:
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return None


def _ts(v: Any) -> str | None:
    d = _dt(v)
    return format_utc(d) if d else None


def _uuid(v: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(v))
    except (TypeError, ValueError):
        return None


def _int(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _agg(statuses: list[str]) -> str:
    present = [s for s in statuses if s]
    if not present:
        return "PENDING"
    if all(s == "NOT_APPLICABLE" for s in present):
        return "NOT_APPLICABLE"
    for s in _PRECEDENCE:
        if s in present and s != "NOT_APPLICABLE":
            return s
    return "PENDING"


def asset_kind(mime: str | None) -> str:
    m = (mime or "").split(";")[0].strip().lower()
    if m.startswith("image/"):
        return "image"
    if m.startswith("video/"):
        return "video"
    if m.startswith("audio/"):
        return "audio"
    if m in SUBTITLE_MIMES:
        return "subtitle"
    if m == "application/json":
        return "manifest"
    return "document"


def _slide(role: str | None) -> int | None:
    r = str(role or "")
    if r.startswith("slide_") and r[6:].isdigit():
        return int(r[6:])
    return None


def _channel_label(channel_id: str | None, brand_id: str) -> str | None:
    if not channel_id:
        return None
    m = re.match(rf"^{re.escape(brand_id)}-(whatsapp|youtube)-(\d+)$", channel_id)
    if m:
        return f"{'WhatsApp' if m.group(1) == 'whatsapp' else 'YouTube'} channel {m.group(2)}"
    return "Website" if channel_id == f"{brand_id}-website" else channel_id


def _explain(code: str | None) -> str | None:
    if not code:
        return None
    from brain_nexus.workflows.automation.store import EXPLAIN

    return f"{code}: {EXPLAIN[code]}" if code in EXPLAIN else code


# ---- lifecycle (pure) ---------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Facts:
    """Everything the lifecycle depends on, read from the authoritative records of ONE version."""

    automation_status: str | None = None     # automation_runs.status (None: not automation-originated)
    test: bool = False                       # a test run of an automation: it ends with the decision
    automation_error: str | None = None
    has_run: bool = False                    # a production run exists for this version
    run_status: str | None = None            # production result run_status
    exec_status: str | None = None           # brain_executions.status of the production run
    waiting_stage: str | None = None         # result.waiting_for.stage
    stages: tuple[tuple[int, str, str, str], ...] = ()  # (index, key, status, reason)
    approval: str | None = None              # approvals.decision of the run's approval (PENDING/GO/REJECTED/REVOKED)
    decision_note: str | None = None         # what the approver wrote with the decision
    revision_feedback: str | None = None     # a reviewer revision request recorded for this version
    withdrawn: str | None = None             # why the approval was withdrawn (approvals.revoked_reason)
    made_later: bool = False                 # its files were stored after the run, which itself made none (Mission 46)
    edited: bool = False                     # a person's edited version: a person also plans when it goes out (Mission 45)
    taken_over: str | None = None            # who has the piece in hand now
    article: bool = False                    # Mission 47, C065: publishing on a website is switched off, so its way ends with the decision
    schedule_state: str | None = None        # schedule_intents.state (PREPARED/CANCELLED/SUPERSEDED)
    publications: tuple[tuple[str, bool, bool], ...] = ()  # (state, synthetic, verified: platform_ref + receipt)
    stalled: bool = False
    progress: str | None = None              # publishing.progress: where the leading publication job stands


# what has to happen before a planned publication goes out (publishing.progress)
NEXT_STEP = {"PLANNED": "people release it", "WAITING_FOR_RELEASE": "people release it",
             "RELEASED": "the publisher posts it once and records the link",
             "WILL_BE_SENT": "the application uploads it at its time",
             "PLAN_AGAIN": "a person plans this publication again"}


def _verified(pb: dict[str, Any]) -> bool:
    """A real publication that the public can see, with its reference and its receipt."""
    return bool(pb["state"] == "PUBLISHED" and not pb["synthetic"] and pb["platform_ref"] and pb["has_receipt"]
                and not pb["private"])


_TAKEN = "a person of the team has taken over this piece; nothing goes on until it is handed back"
_HAND_BACK = "the person who has the piece hands it back"
#: what has to be true again before a stopped automation run can be tried again
_FIRST = {"CLIENT_SUSPENDED": "when the client is active again, ", "BRAND_NOT_ACTIVE": "when the brand is active again, ",
          "OWNER_TOGGLE_OFF": "when an owner has switched it on again, "}


def ended_early(f: Facts) -> bool:
    """The automation run ended while its production run still stood open and unfinished (Mission 46): nothing works on this version and
    nothing goes on by itself, although the production run alone still says that it runs."""
    return (f.has_run and f.automation_status in ("held", "failed", "cancelled") and f.exec_status in ("RUNNING", "PLANNED")
            and f.run_status in (None, "RUNNING", "PLANNED", "QUEUED"))


def _revoked(f: Facts) -> str:
    """Why the approval was withdrawn, from its record; a policy change is only named when the record names one."""
    why = f.withdrawn or ""
    if why.startswith("REAL_PIECE_NOT_MADE"):
        return f"MEDIA_MADE_LATER: {why}" if f.made_later else why
    return "the approval was revoked by a brand policy change" if why.startswith("policy v") else f"APPROVAL_WITHDRAWN: {why}"


def derive(f: Facts) -> tuple[str, str, str | None]:
    """(status, reason, required action) of one version. Deterministic; never reads anything itself."""
    if not f.has_run:
        a, why = f.automation_status, _explain(f.automation_error)
        if f.taken_over and a in ("queued", "running"):
            return "held", _TAKEN, _HAND_BACK
        if a in ("cancelled", "skipped"):
            return "cancelled", why or f"the automation run was {a}", None
        if a == "failed":
            return "failed", why or "the automation run failed", "retry the automation run or start a new run"
        if a == "held":
            return "held", why or "the automation run is held", "a human resolves the hold"
        if a == "queued":
            return "planning", why or "queued: the automation run waits for a worker slot", None
        if a == "running":
            return "planning", "the automation run is starting its production run", None
        return "held", "no production run is linked to this automation run", "start a new run"
    if f.progress == "WITHDRAWN":  # Mission 45: it was out and a person saw that it is gone
        return "cancelled", PROGRESS["WITHDRAWN"][1], None
    if f.progress in ("CORRECTING", "CORRECTED"):
        return "published", PROGRESS[f.progress][1], \
            "a person changes or removes it on the platform and writes what they saw" if f.progress == "CORRECTING" else None
    if f.progress == "MADE_PUBLIC":
        return "published", PROGRESS["MADE_PUBLIC"][1], None
    for state, synthetic, verified in f.publications:
        if state == "PUBLISHED" and not synthetic and verified:
            return "published", "a verified platform receipt is recorded", None
    if f.progress in ("UPLOADED_PRIVATE", "UPLOADED_BY_APP", "KEPT_PRIVATE"):
        return "publishing", PROGRESS[f.progress][1], "a person makes the video public on YouTube and records its link"
    for state, synthetic, _ in f.publications:
        if state in ("PENDING", "DELIVERING", "RECONCILE_REQUIRED") and not synthetic:
            return "publishing", PROGRESS[f.progress][1] if f.progress else f"publication job {state}", None
    if f.automation_status == "cancelled":
        return "cancelled", _explain(f.automation_error) or "the automation run was cancelled", None
    if f.waiting_stage == "paused" and f.exec_status == "RUNNING":  # Mission 45
        return "held", "a platform administrator stopped this work; it goes on from here when the stop ends", None
    by = {i: (k, s, r) for i, k, s, r in f.stages}
    failed = [(i, r) for i, (_, s, r) in sorted(by.items()) if s == "FAILED"]
    if failed or f.run_status == "FAILED" or f.exec_status == "FAILED":
        reason = failed[0][1] if failed else "the production run failed"
        return "failed", reason, "regenerate a new version (or retry the automation run)"
    if f.taken_over:
        return "held", _TAKEN, _HAND_BACK
    if f.approval == "REVOKED" and (f.withdrawn or "").startswith(("PIECE_EDITED", "PIECE_STOPPED")):  # Mission 45
        return "cancelled", ("a person edited this version; the edited version replaces it" if f.withdrawn.startswith("PIECE_EDITED")
                             else "a person stopped this piece: " + f.withdrawn.partition(": ")[2]), None
    if f.approval in ("REJECTED", "REVOKED"):
        said = f": {f.decision_note}" if f.decision_note else ""
        why = f.revision_feedback or (f"the approver rejected this version{said}" if f.approval == "REJECTED" else _revoked(f))
        return "revision_required", why, "regenerate a new version"
    if f.revision_feedback and f.approval != "GO":
        return "revision_required", f.revision_feedback, "regenerate a new version"
    if f.approval == "GO":
        if f.progress in NEXT_STEP:
            return "scheduled", PROGRESS[f.progress][1], NEXT_STEP[f.progress]
        if f.progress in ("FAILED", "NOT_POSTED", "UNKNOWN"):
            return "approved", f"approved; {PROGRESS[f.progress][0].lower()}: {PROGRESS[f.progress][1]}", \
                "a person looks at the publication job"
        s17 = by.get(17)
        if s17 and s17[1] == "PASS" and f.schedule_state == "PREPARED":
            return "scheduled", "its time is set; publishing is switched off, so nothing is published", None
        if s17 and s17[1] in ("HELD", "BLOCKED"):
            return "held", s17[2] or "scheduling preparation is held", "a human resolves the hold"
        if f.schedule_state in ("CANCELLED", "SUPERSEDED"):
            return "approved", f"approved; its publishing time was {f.schedule_state.lower()}", None
        if f.test:
            return "approved", "approved in a test run: a test ends here, nothing is scheduled or published", None
        if f.article:
            return "approved", "approved by an independent approver; an article is not posted, because publishing on a website is switched off", None
        if f.edited:
            return "approved", "approved by an independent approver", "a person plans when it goes out"
        if f.automation_status == "awaiting_approval":  # Mission 43: the automation goes on by itself
            return "approved", "approved by an independent approver; the automation prepares the schedule next", None
        return "approved", "approved by an independent approver; scheduling preparation runs when the run resumes", \
            "the run's requester resumes it (scheduling preparation)"
    if ended_early(f):
        code = f.automation_error or ""
        why = _explain(code) or ""
        if ": " not in why:  # no code, or one without a sentence of its own
            why = (f"{code}: " if code else "") + "the automation run stopped before the piece was finished"
        return "failed" if f.automation_status == "failed" else "held", why, \
            _FIRST.get(code, "") + "a person tries the automation run again or asks for a new version"
    making = next(((i, k) for i, (k, s, _r) in sorted(by.items()) if i < 16 and s not in FINAL_STAGE), None)
    if f.approval == "PENDING" and making and f.exec_status == "RUNNING":  # nothing to look at yet (Mission 43)
        return STAGE_PHASE.get(making[0], "generating"), \
            f"stage {making[0]} ({making[1].replace('_', ' ')}) in progress; approval opens when it is finished", None
    if f.approval == "PENDING" and f.schedule_state == "PREPARED":  # Mission 47: a routine piece; no person approved it
        return "scheduled", "checked by AI agents as routine and its time is prepared; no person approved it, and nothing is published without that", None
    if f.approval == "PENDING":
        return "awaiting_approval", "an independent approver decides this version", \
            "an independent approver approves, rejects or requests a revision"
    if f.run_status in ("AWAITING_EVIDENCE", "AWAITING_REVIEW", "COMPLETED"):
        return "scheduled", "scheduling prepared; live publishing is OFF, so nothing is published", None
    if f.exec_status in ("HELD", "PREPARED") or f.run_status in ("COMPLETED_WITH_HOLDS", "REJECTED"):
        held = [(i, r) for i, (_, s, r) in sorted(by.items()) if s in ("HELD", "BLOCKED")]
        return "held", held[0][1] if held else "the run finished without an approval request", \
            "a human resolves the hold, then regenerate"
    cur = next(((i, k, s, r) for i, (k, s, r) in sorted(by.items()) if s not in FINAL_STAGE), None)
    if cur is None:
        return "planning", "the production run is starting", None
    phase = STAGE_PHASE.get(cur[0], "generating")
    if cur[0] == 16:
        return "awaiting_approval", "the approval request is being created", None
    if cur[0] >= 17:
        return "scheduled", "scheduling prepared; performance evidence is pending", None
    reason = cur[3] if cur[2] == "WAITING" and cur[3] else f"stage {cur[0]} ({cur[1].replace('_', ' ')}) in progress"
    if f.stalled:
        reason += " (no progress recorded for over 15 minutes)"
    return phase, reason, ("resume the run" if cur[2] == "WAITING" else None)


# ---- the read model -----------------------------------------------------------------------------------------------
_PROD_SQL = (
    "SELECT execution_id, brand_id, property_id, actor_id, idempotency_key, status, objective, created_at, updated_at,"
    " result->>'run_status' AS run_status, result->'waiting_for' AS waiting_for,"
    " (result->'state') - 'knowledge' - 'presenter_pipeline' - 'w16' - 'image_request' - 'spend_baseline' AS state,"
    " CASE WHEN jsonb_typeof(result->'state'->'knowledge') = 'array'"
    "      THEN jsonb_array_length(result->'state'->'knowledge') END AS knowledge_count,"
    " (SELECT coalesce(jsonb_agg(jsonb_build_object('index', s->'index', 'key', s->'key', 'name', s->'name',"
    "    'status', s->'status', 'reason', left(s->>'reason', 400), 'started_at', s->'started_at',"
    "    'finished_at', s->'finished_at', 'duration_ms', s->'duration_ms', 'error', s->'error', 'media', s->'media',"
    "    'cost', s->'cost')), '[]'::jsonb)"
    "  FROM jsonb_array_elements(CASE WHEN jsonb_typeof(result->'stages') = 'array' THEN result->'stages'"
    "                                 ELSE '[]'::jsonb END) s) AS stages"
    " FROM brain_executions WHERE tenant_id = :t AND objective->>'kind' = 'production_run_b9c'"
    " AND (:tests OR NOT (objective ? 'test'))")  # Mission 44: a draft test is not content (only its files are readable)
#: the same runs with only what the status, its reason and the title are derived from: no files, no cost, no times of the
#: steps. ``jsonb_to_record`` opens a large stored result once, not once per field
_BRIEF_SQL = (
    "SELECT execution_id, brand_id, property_id, actor_id, idempotency_key, status, objective, created_at, updated_at,"
    " x.run_status, x.waiting_for, jsonb_build_object('approval_id', x.state->'approval_id', 'schedule', x.state->'schedule',"
    "  'payload_sha256', x.state->'payload_sha256', 'title', x.state->'title', 'selected_topic', x.state->'selected_topic',"
    "  'channel', x.state->'channel') AS state, NULL AS knowledge_count,"
    " (SELECT coalesce(jsonb_agg(jsonb_build_object('index', s->'index', 'key', s->'key', 'status', s->'status',"
    "    'reason', left(s->>'reason', 400))), '[]'::jsonb)"
    "  FROM jsonb_array_elements(CASE WHEN jsonb_typeof(x.stages) = 'array' THEN x.stages ELSE '[]'::jsonb END) s) AS stages"
    " FROM brain_executions CROSS JOIN LATERAL jsonb_to_record(CASE WHEN jsonb_typeof(result) = 'object' THEN result ELSE"
    "  '{}'::jsonb END) AS x(run_status text, waiting_for jsonb, state jsonb, stages jsonb)"
    " WHERE tenant_id = :t AND objective->>'kind' = 'production_run_b9c' AND (:tests OR NOT (objective ? 'test'))")
_AUTO_SQL = (
    "SELECT r.run_id, r.brand_id, r.automation_id, r.automation_version, r.schedule_id, r.account_id, r.trigger,"
    " r.scheduled_for, r.idempotency_key, r.status, r.attempt, r.error_code, r.detail->'result' AS result,"
    " r.detail->'plan'->>'pipeline' AS pipeline, r.detail->'plan'->>'topic_hint' AS topic,"
    " r.estimated_cost_microcredits, r.actual_cost_microcredits, r.created_by, r.created_at, r.started_at,"
    " r.finished_at, a.name AS automation_name"
    " FROM automation_runs r LEFT JOIN automations a ON a.automation_id = r.automation_id AND a.tenant_id = r.tenant_id"
    " WHERE r.tenant_id = :t")


ONE_MAKING = timedelta(minutes=10)  # a film and its cover are stored within one rendering
_LATER_SQL = (  # what was deleted, has expired or is held back is not offered
    "SELECT u.run, a.sha256 AS sha, a.asset_role AS role, a.mime_type AS mime, a.width, a.height, a.duration_ms, a.synthetic,"
    " a.created_at AS at FROM media_assets a CROSS JOIN LATERAL (SELECT DISTINCT substring(x.ref FROM"
    " 'production-run:([0-9a-f-]{36})') AS run FROM jsonb_array_elements_text(CASE WHEN jsonb_typeof(a.provenance->'derived_from')"
    " = 'array' THEN a.provenance->'derived_from' ELSE '[]'::jsonb END) x(ref)) u"
    " WHERE a.tenant_id = :t AND a.brand_id = :b AND a.asset_role IS NOT NULL AND u.run = ANY(:ids)"
    " AND (a.expires_at IS NULL OR a.expires_at > now())"
    " AND coalesce((SELECT e.state_after FROM media_asset_events e WHERE e.asset_id = a.asset_id"
    "  ORDER BY e.created_at DESC, e.event_id DESC LIMIT 1), 'ACTIVE') = 'ACTIVE'"
    " ORDER BY a.created_at DESC, a.asset_id")


def _norm_stages(raw: Any) -> list[dict[str, Any]]:
    from brain_nexus.agents.central_brain.production_b9c import STAGES

    out: dict[int, dict[str, Any]] = {}
    for s in raw if isinstance(raw, list) else []:
        if not isinstance(s, dict):
            continue
        idx = _int(s.get("index"))
        if idx is None:
            continue
        err = s.get("error") if isinstance(s.get("error"), dict) else None
        out[idx] = {
            "index": idx, "key": str(s.get("key") or ""), "name": str(s.get("name") or ""),
            "status": str(s.get("status") or "PENDING"), "reason": str(s.get("reason") or "")[:400],
            "started_at": _ts(s.get("started_at")), "finished_at": _ts(s.get("finished_at")),
            "duration_ms": _int(s.get("duration_ms")),
            "error": ({"code": str(err.get("code") or "STAGE_ERROR")[:80],
                       "message": str(err.get("message") or "")[:300],
                       "recoverable": bool(err.get("recoverable", True)),
                       "recovery": str(err.get("recovery") or "")[:300]}
                      if err else None),
            "media": [m for m in (s.get("media") or []) if isinstance(m, dict)][:40],
            "cost": s.get("cost") if isinstance(s.get("cost"), dict) else {},
            "evidence": s.get("evidence") if isinstance(s.get("evidence"), dict) else None}
    for i, k, n in STAGES:
        out.setdefault(i, {"index": i, "key": k, "name": n, "status": "PENDING", "reason": "", "started_at": None,
                           "finished_at": None, "duration_ms": None, "error": None, "media": [], "cost": {},
                           "evidence": None})
    return [out[i] for i in sorted(out)]


@dataclass
class _Version:
    created_at: datetime
    origin: str                      # automation | retry | manual | regeneration | manual_edit
    arun: dict[str, Any] | None = None
    prun: dict[str, Any] | None = None
    regen: dict[str, Any] | None = None   # the content_revisions row that created this version


@dataclass
class _Tenant:
    """The records of one client that the content items being read are derived from."""

    tid: str
    name: str | None
    brands: dict[str, str]
    prod: dict[str, dict[str, Any]]
    auto: dict[str, dict[str, Any]]
    revisions: list[dict[str, Any]]
    approvals: dict[str, dict[str, Any]]
    intents: dict[str, dict[str, Any]]
    pubs: list[dict[str, Any]]
    accounts: dict[str, dict[str, Any]]
    archive: dict[str, dict[str, Any]]    # content_id -> its last archive event
    correcting: set[str] = field(default_factory=set)  # items with an open correction that needs a corrected version
    taken: dict[str, dict[str, Any]] = field(default_factory=dict)  # content_id: who has it in hand (Mission 45)
    later: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # run without a file of its own: what was made for it later
    why_not: dict[str, str | None] = field(default_factory=dict)  # open approval -> why the person who looks cannot decide it (Mission 46)


def _outside(p: Principal) -> bool:
    """Nobody signed in for a client is told which engines the platform uses, also not the client's own team."""
    return is_client(p) or is_client_person(p)


def _costs_visible(p: Principal) -> bool:
    return sees_supplier_costs(p)


@dataclass
class ContentCenter:
    db: Database
    settings: Settings

    @property
    def clients(self) -> ClientStore:
        return ClientStore(self.db, self.settings)

    # ---- scope -------------------------------------------------------------------------------------------------
    def scopes(self, p: Principal, tenant_id: str | None, *, all_clients: bool = False) -> list[tuple[str, str | None]]:
        """(tenant, brand) pairs the principal reads. A platform admin names a client, or (``all_clients``) reads
        every client; anyone else is pinned to its own tenant and membership brand."""
        if is_platform_admin(p):
            if tenant_id:
                return [(tenant_id, None)]
            if not all_clients:
                raise ContentError(422, CLIENT_REQUIRED, "tenant_id is required for a platform administrator")
            return [(t, None) for t in self.clients.tenant_ids() if t != operator_tenant()]
        tid = target_tenant(p, tenant_id)
        return [(tid, p.scope.brand_id)]

    def _audit(self, p: Principal, event_type: str, detail: dict[str, Any]) -> None:
        if is_platform_admin(p):
            cs = self.clients
            cs.ensure_operator()  # idempotent: the operator chain exists before its first platform read
            cs._audit_platform_read(p, event_type, detail)

    # ---- loading -----------------------------------------------------------------------------------------------
    @staticmethod
    def _names(conn: Any, tid: str, brand: str | None, *, strict: bool = True) -> tuple[str, dict[str, str]]:
        """The client's name and its brands (only ``brand`` when one is named). A brand the client does not have is a
        404 (``strict``) or no brand at all (a platform-wide list)."""
        name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"),
                            {"t": tid}).scalar()
        if name is None and tid == operator_tenant():  # the operator tenant row is created on first use
            return "Platform operator", {}
        if name is None:
            raise ContentError(404, "NOT_FOUND", "client not found")
        brands = {r[0]: r[1] for r in conn.execute(text(
            "SELECT brand_id, name FROM brands WHERE tenant_id=:t AND (CAST(:b AS text) IS NULL OR brand_id = :b)"
            " ORDER BY brand_id"), {"t": tid, "b": brand})}
        if strict and brand is not None and brand not in brands:
            raise ContentError(404, "NOT_FOUND", "brand not found")
        return name, brands

    def _load(self, tid: str, brand: str | None, content_ids: list[str], *, tests: bool = False,
              runs_sql: str = _PROD_SQL) -> _Tenant:
        """The records the named content items consist of (and no others): only these ids can be read from it."""
        roots = [uuid.UUID(c[3:]) for c in content_ids if c.startswith("ar-")]
        runs = [uuid.UUID(c[3:]) for c in content_ids if c.startswith("pr-")]
        args: dict[str, Any] = {"t": tid, "b": brand}
        pargs = {**args, "tests": tests}
        bsql = " AND (CAST(:b AS text) IS NULL OR brand_id = :b)"
        auto: dict[str, dict[str, Any]] = {}
        prod: dict[str, dict[str, Any]] = {}
        with self.db.scoped(tid) as conn:
            name, brands = self._names(conn, tid, brand)
            if roots:  # an automation run and its retries (by a person ``:retry:<n>``, by itself ``:auto:<n>``)
                for r in conn.execute(text(
                        _AUTO_SQL + bsql.replace("brand_id", "r.brand_id") + " AND split_part(split_part(r.idempotency_key,"
                        " ':retry:', 1), ':auto:', 1) IN (SELECT o.idempotency_key FROM automation_runs o WHERE o.tenant_id = :t"
                        " AND o.run_id = ANY(:roots)) ORDER BY r.created_at DESC"), {**args, "roots": roots}).mappings():
                    auto[str(r["run_id"])] = dict(r)
            # the chain's production runs: linked by result.run_id or by the run's idempotency key
            linked = [u for u in (_uuid((a["result"] or {}).get("run_id")) for a in auto.values()) if u]
            for r in conn.execute(text(runs_sql + bsql + " AND (execution_id = ANY(:ids) OR"
                                       " idempotency_key = ANY(:keys)) ORDER BY created_at DESC"),
                                  {**pargs, "ids": runs + linked, "keys": [AUTOMATION_PREFIX + k for k in auto]}
                                  ).mappings():
                prod[str(r["execution_id"])] = dict(r)
        revisions: list[dict[str, Any]] = []
        correcting: set[str] = set()
        archive: dict[str, dict[str, Any]] = {}
        for b in sorted({r["brand_id"] for r in (*auto.values(), *prod.values()) if r["brand_id"]}):
            with self.db.scoped(tid, b) as conn:  # content_revisions has a brand policy: read it per brand
                revisions += [dict(r) for r in conn.execute(text(
                    "SELECT * FROM content_revisions WHERE tenant_id=:t AND brand_id=:b AND (content_id = ANY(:c) OR"
                    " new_run_id = ANY(:e)) ORDER BY created_at"),
                    {"t": tid, "b": b, "c": content_ids, "e": [uuid.UUID(e) for e in prod]}).mappings()]
                correcting |= set(conn.execute(text(
                    "SELECT content_id FROM content_corrections WHERE tenant_id=:t AND brand_id=:b AND content_id = ANY(:c)"
                    " AND state = 'open' AND remedy = 'correct'"), {"t": tid, "b": b, "c": content_ids}).scalars())
                archive.update({r["content_id"]: dict(r) for r in conn.execute(text(
                    "SELECT DISTINCT ON (content_id) content_id, event, content_version, reason, actor_id, created_at"
                    " FROM content_archive_events WHERE tenant_id=:t AND brand_id=:b AND content_id = ANY(:c)"
                    " ORDER BY content_id, seq DESC"), {"t": tid, "b": b, "c": content_ids}).mappings()})
        wanted = set(content_ids)
        regen_runs = [u for u in (r["new_run_id"] for r in revisions if r["content_id"] in wanted) if u]
        with self.db.scoped(tid) as conn:
            if regen_runs:
                for r in conn.execute(text(runs_sql + bsql + " AND execution_id = ANY(:rr)"),
                                      {**pargs, "rr": regen_runs}).mappings():
                    prod[str(r["execution_id"])] = dict(r)
            aids = list({u for u in (_uuid((r["state"] or {}).get("approval_id")) for r in prod.values()) if u})
            iids = list({u for u in (_uuid(((r["state"] or {}).get("schedule") or {}).get("intent_id"))
                                    for r in prod.values()) if u})
            shas = list({s for s in ((r["state"] or {}).get("payload_sha256") for r in prod.values())
                         if isinstance(s, str) and SHA.match(s)})
            approvals = {str(r["approval_id"]): dict(r) for r in conn.execute(text(
                "SELECT approval_id, brand_id, property_id, author_id, subject_ref, decision, asset_sha256, approver_id,"
                " approver_kind, approver_human, decision_note, content_version, revoked_reason, created_at,"
                " expires_at FROM approvals WHERE tenant_id=:t AND approval_id = ANY(:a)"),
                {"t": tid, "a": aids}).mappings()} if aids else {}
            intents = {str(r["intent_id"]): dict(r) for r in conn.execute(text(
                "SELECT intent_id, brand_id, channel_id, platform, approval_id, asset_sha256, scheduled_at, timezone,"
                " local_time, state, publish_state, manual_only, cancel_reason, created_at, updated_at"
                " FROM schedule_intents WHERE tenant_id=:t AND intent_id = ANY(:i)"),
                {"t": tid, "i": iids}).mappings()} if iids else {}
            pubs = [dict(r) for r in conn.execute(text(
                "SELECT job_id, brand_id, platform, account_id, state, approval_id, asset_sha256, platform_ref, not_before,"
                " receipt IS NOT NULL AS has_receipt, receipt->>'privacy_status' = 'private' AS private, synthetic,"
                " attempts, last_code, created_at, updated_at"
                " FROM publication_jobs WHERE tenant_id=:t AND (approval_id = ANY(:a) OR asset_sha256 = ANY(:s))"),
                {"t": tid, "a": aids, "s": shas}).mappings()] if (aids or shas) else []
            stands = progress.of_jobs(conn, tid, [pb["job_id"] for pb in pubs])
            shown = made_public.confirmed(conn, tid, [(pb["brand_id"], pb["job_id"]) for pb in pubs if pb["private"] and not pb["synthetic"]])
            pubs = [{**pb, "progress": stands[str(pb["job_id"])], "out_at": pb["updated_at"]} for pb in pubs]
            for pb in pubs:
                if (seen := shown.get(str(pb["job_id"]))):  # Mission 45: two people say that the public can see it since then
                    pb.update(private=False, out_at=seen["public_at"])
            accounts = {r["account_id"]: dict(r) for r in conn.execute(text(
                "SELECT account_id, brand_id, property_id, platform, handle, display_name, status FROM social_accounts"
                " WHERE tenant_id=:t"), {"t": tid}).mappings()}
            taken = {r["content_id"]: dict(r) for r in conn.execute(text(
                "SELECT p.content_id, p.production_run_id, p.automation_run_id, coalesce(m.display_name, p.holder) AS name FROM"
                " piece_takeovers p LEFT JOIN client_team_members m ON m.tenant_id=p.tenant_id AND m.actor_id=p.holder"
                " WHERE p.tenant_id=:t AND p.active AND p.content_id = ANY(:c)"), {"t": tid, "c": content_ids}).mappings()}
        later = {} if runs_sql is _BRIEF_SQL else self._made_later(tid, prod)
        return _Tenant(tid, name, brands, prod, auto, revisions, approvals, intents, pubs, accounts, archive, correcting, taken, later)

    def summaries(self, p: Principal | None, tid: str, content_ids: list[str], *, brand: str | None = None
                  ) -> dict[str, dict[str, Any]]:
        """The current view of the named items, computed from their records; an id that is not an item is left out."""
        d = self._load(tid, brand, content_ids)
        self._deciding(p, d)
        items = self._assemble(d)
        rows = [self._summary(p, d, c, items[c]) for c in content_ids if c in items]
        self._mark_outputs(tid, rows)
        self._mark_providers(p, tid, rows)
        for r in rows:
            r.pop("_found", None)
        return {r["content_id"]: r for r in rows}

    def standing(self, p: Principal, tid: str, content_ids: list[str], *, brand: str | None = None) -> dict[str, dict[str, Any]]:
        """Where the named items stand and why, by the same rules as ``summaries``, without their files, costs and engines
        (Mission 45): for a list of many pieces that shows none of those."""
        d = self._load(tid, brand, content_ids, runs_sql=_BRIEF_SQL)
        items = self._assemble(d)
        keep = ("brand_id", "brand_name", "title", "status", "status_reason", "required_action", "updated_at", "production_run_id")
        return {c: {k: s[k] for k in keep} for c in content_ids if c in items for s in [self._summary(p, d, c, items[c])]}

    def _ended_runs(self, tid: str, brand: str | None, field: str, values: list[str]) -> dict[str, str]:
        """``{run: value}`` of the newest production run for each value of ``field`` in its state, when that run or its automation run
        ended without a result (Mission 46). Only these are looked at more closely."""
        if not values:
            return {}
        with self.db.scoped(tid, brand) as conn:
            return {str(run): value for value, run in conn.execute(text(
                f"SELECT n.value, n.execution_id FROM (SELECT DISTINCT ON ({field}) {field} AS value, e.execution_id, e.status, e.idempotency_key"
                " FROM brain_executions e WHERE e.tenant_id=:t AND (CAST(:b AS text) IS NULL OR e.brand_id=:b)"
                f" AND e.objective->>'kind'='production_run_b9c' AND {field} = ANY(:v) ORDER BY {field}, e.created_at DESC) n"
                " LEFT JOIN automation_runs a ON a.tenant_id=:t AND n.idempotency_key = :prefix || a.run_id::text"
                " WHERE n.status IN ('HELD', 'FAILED') OR a.status IN ('held', 'failed', 'cancelled')"),
                {"t": tid, "b": brand, "v": values, "prefix": AUTOMATION_PREFIX})}

    def stopped_entries(self, tid: str, brand: str, entry_ids: list[str]) -> dict[str, dict[str, Any]]:
        """``{entry_id: where its piece stands}`` of the calendar entries whose newest version stopped (Mission 46), by the rule of the
        content list."""
        runs = self._ended_runs(tid, brand, "e.result->'state'->'entry'->>'entry_id'", [str(e) for e in entry_ids])
        ids = sorted(content_index.pieces_of(self, tid, brand, set(runs))) if runs else []
        out = {}
        for cid, s in (self.standing(None, tid, ids, brand=brand) if ids else {}).items():
            entry = runs.get(s["production_run_id"] or "")
            if entry and s["status"] in STOPPED:
                said, nxt = plain(s["status"], s["status_reason"], s["required_action"])
                out[entry] = {"content_id": cid, "status": s["status"], "label": STATUS_LABELS[s["status"]], "reason": said, "next_step": nxt}
        return out

    def stopped_requests(self, tid: str, brand: str | None, asked: dict[str, str]) -> set[str]:
        """Of the approvals in ``asked`` (``{approval_id: content_id}``) those that ask about a version that stopped. Read from the records:
        a production run reads the list of approvals too, and must not bring the index of its client up to date on the way."""
        runs = self._ended_runs(tid, brand, "e.result->'state'->>'approval_id'", list(asked))
        ids = sorted({asked[a] for a in runs.values()})
        return {runs[s["production_run_id"]] for s in (self.standing(None, tid, ids, brand=brand) if ids else {}).values()
                if s["status"] in STOPPED and s["production_run_id"] in runs}

    def _mark_outputs(self, tid: str, rows: list[dict[str, Any]]) -> None:
        """Origin and release of every piece and its files (Mission 44, ``media.media_status``), each judged by the
        approval of its own version."""
        from brain_nexus.media import media_status

        want: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            r["media_status"] = None
            if r["brand_id"] and r["_files"]:
                want.setdefault(r["brand_id"], []).append(r)
        for brand, some in want.items():
            with self.db.scoped(tid, brand) as conn:
                found = media_status.of_versions(conn, tid, brand, [(r["production_run_id"], r["_files"]) for r in some])
            for r, files in zip(some, found, strict=True):
                r["media_status"], r["_found"] = media_status.overall(files.values()), files
        for r in rows:
            r.pop("_files")

    def _mark_providers(self, p: Principal | None, tid: str, rows: list[dict[str, Any]]) -> None:
        """The engines the shown version ordered media from; ``None`` for a client: which engines are used is for operators."""
        hidden = p is not None and _outside(p)
        for r in rows:
            r["providers"] = None if hidden else []
        if hidden:
            return
        for brand in {r["brand_id"] for r in rows if r["brand_id"] and r["production_run_id"]}:
            mine = [r for r in rows if r["brand_id"] == brand and r["production_run_id"]]
            with self.db.scoped(tid, brand) as conn:
                found = dict(conn.execute(text(
                    "SELECT execution_id, array_agg(DISTINCT provider_id ORDER BY provider_id) FROM provider_request_links"
                    " WHERE tenant_id = :t AND brand_id = :b AND execution_id = ANY(:e) GROUP BY execution_id"),
                    {"t": tid, "b": brand, "e": [r["production_run_id"] for r in mine]}).all())
            for r in mine:
                r["providers"] = list(found.get(r["production_run_id"]) or [])[:32]

    # ---- assembly ----------------------------------------------------------------------------------------------
    @staticmethod
    def _assemble(d: _Tenant) -> dict[str, list[_Version]]:
        items: dict[str, list[_Version]] = {}
        claimed: set[str] = set()
        by_key = {a["idempotency_key"]: rid for rid, a in d.auto.items()}
        prod_of_auto: dict[str, str] = {}
        for rid, a in d.auto.items():
            linked = str((a["result"] or {}).get("run_id") or "")
            if linked in d.prod:
                prod_of_auto[rid] = linked
        for eid, r in d.prod.items():
            k = r["idempotency_key"] or ""
            if k.startswith(AUTOMATION_PREFIX) and k[len(AUTOMATION_PREFIX):] in d.auto:
                prod_of_auto.setdefault(k[len(AUTOMATION_PREFIX):], eid)
        for rid, a in d.auto.items():
            root = by_key.get(run_root(a["idempotency_key"]), rid)
            if root not in d.auto:
                root = rid
            prun = d.prod.get(prod_of_auto.get(rid, ""))
            if prun is not None:
                claimed.add(str(prun["execution_id"]))
            items.setdefault(f"ar-{root}", []).append(
                _Version(a["created_at"], "automation" if rid == root else "retry", arun=a, prun=prun))
        regen_of: dict[str, dict[str, Any]] = {}
        for rv in d.revisions:
            if rv["kind"] in ("regeneration", "manual_edit") and rv["new_run_id"] is not None:
                regen_of[str(rv["new_run_id"])] = rv
        for eid, rv in regen_of.items():
            prun = d.prod.get(eid)
            if prun is None or eid in claimed:
                continue
            claimed.add(eid)
            items.setdefault(rv["content_id"], []).append(_Version(prun["created_at"], rv["kind"], prun=prun,
                                                                   regen=rv))
        for eid, r in d.prod.items():
            # a run an automation started belongs to that automation's item, even when its run is not loaded here
            if eid not in claimed and not (r["idempotency_key"] or "").startswith(AUTOMATION_PREFIX):
                items.setdefault(f"pr-{eid}", []).append(_Version(r["created_at"], "manual", prun=r))
        for cid in list(items):
            vs = sorted(items[cid], key=lambda v: (v.created_at, v.origin != "automation"))
            if not any(v.origin in ("automation", "manual") for v in vs):
                items.pop(cid)  # a regeneration whose original is outside this scope: never an orphan item
                continue
            items[cid] = vs
        return items

    # ---- per-version facts -------------------------------------------------------------------------------------
    @staticmethod
    def _facts(d: _Tenant, cid: str, v: _Version, number: int) -> tuple[Facts, dict[str, Any]]:
        a, r = v.arun, v.prun
        ctx: dict[str, Any] = {"stages": [], "state": {}, "approval": None, "intent": None, "pubs": []}
        hand = d.taken.get(cid) or {}
        holder = hand.get("name") if str((r or {}).get("execution_id") or "") == str(hand.get("production_run_id") or "") or (
            a and hand.get("automation_run_id") == a["run_id"]) else None  # the version in hand, not the earlier ones
        if r is None:
            return Facts(automation_status=a["status"] if a else None, taken_over=holder,
                         automation_error=a["error_code"] if a else None), ctx
        state = r["state"] or {}
        stages = _norm_stages(r["stages"])
        ap = d.approvals.get(str(state.get("approval_id") or ""))
        s16 = next((s for s in stages if s["index"] == 16), {})
        decision = ap["decision"] if ap else None
        intent = d.intents.get(str((state.get("schedule") or {}).get("intent_id") or ""))
        sha = state.get("payload_sha256")
        pubs = [p for p in d.pubs if (ap and str(p["approval_id"] or "") == str(ap["approval_id"]))
                or (sha and p["asset_sha256"] == sha)]
        fb = next((rv["feedback"] for rv in d.revisions if rv["kind"] == "revision_requested"
                   and rv["content_id"] == cid and str(rv["source_run_id"]) == str(r["execution_id"])), None)
        updated = _dt(r["updated_at"])
        stalled = bool(r["status"] == "RUNNING" and not r["waiting_for"] and updated
                       and datetime.now(timezone.utc) - updated > STALL_AFTER)
        ctx.update(stages=stages, state=state, approval=ap, intent=intent, pubs=pubs, s16=s16)
        return Facts(
            automation_status=a["status"] if a else None, automation_error=a["error_code"] if a else None,
            test=bool(a and a["trigger"] == "test"),
            has_run=True, run_status=r["run_status"] or "RUNNING", exec_status=r["status"],
            waiting_stage=(r["waiting_for"] or {}).get("stage") if isinstance(r["waiting_for"], dict) else None,
            stages=tuple((s["index"], s["key"], s["status"], s["reason"]) for s in stages),
            withdrawn=(ap or {}).get("revoked_reason"), made_later=str(r["execution_id"]) in d.later,
            edited="manual_edit" in (r["objective"] or {}), taken_over=holder, article=(r["objective"] or {}).get("pipeline") == "article",
            approval=decision, decision_note=(ap or {}).get("decision_note"), revision_feedback=fb,
            schedule_state=intent["state"] if intent else None,
            publications=tuple((p["state"], bool(p["synthetic"]), _verified(p)) for p in pubs),
            progress=(progress.leading(p["progress"] for p in pubs) or {}).get("key"),
            stalled=stalled), ctx

    def _made_later(self, tid: str, prod: dict[str, dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        """The finished files of runs that recorded none (Mission 46): the film failed in the run and was made afterwards from its
        script, which the file names as its source. Only the newest making counts. The run, its approval and its state stay as they
        are: nobody approved these files, and nothing here opens an approval."""
        empty: dict[str, list[str]] = {}
        for rid, r in prod.items():
            if r["brand_id"] and not self._assets(_norm_stages(r["stages"]), r["state"] or {}, 1):
                empty.setdefault(r["brand_id"], []).append(rid)
        out: dict[str, list[dict[str, Any]]] = {}
        for brand, ids in empty.items():
            with self.db.scoped(tid, brand) as conn:
                for a in conn.execute(text(_LATER_SQL), {"t": tid, "b": brand, "ids": ids}).mappings():
                    mine = out.setdefault(a["run"], [])
                    if is_final(a["role"]) and a["role"] not in {m["role"] for m in mine} and (
                            not mine or mine[0]["at"] - a["at"] <= ONE_MAKING):
                        mine.append(dict(a))
        return {k: v for k, v in out.items() if v}

    @classmethod
    def _files(cls, d: _Tenant, r: dict[str, Any], stages: list[dict[str, Any]], state: dict[str, Any], version: int
               ) -> list[dict[str, Any]]:
        """The files of one version: those its run recorded, else those that were made for it later."""
        return cls._assets(stages, state, version) or [
            {"sha256": a["sha"], "role": a["role"], "kind": asset_kind(a["mime"]), "mime_type": a["mime"], "stage_key": "video_composition",
             "width": a["width"], "height": a["height"], "duration_ms": a["duration_ms"], "synthetic": a["synthetic"],
             "slide_index": _slide(a["role"]), "previewable": a["mime"] in PREVIEWABLE, "version": version}
            for a in d.later.get(str(r["execution_id"]), [])]

    @staticmethod
    def _assets(stages: list[dict[str, Any]], state: dict[str, Any], version: int) -> list[dict[str, Any]]:
        seen: dict[str, dict[str, Any]] = {}
        for s in stages:
            for m in s["media"]:
                sha = m.get("asset_sha256")
                if not (isinstance(sha, str) and SHA.match(sha)) or sha in seen:
                    continue
                mime = m.get("mime_type") if isinstance(m.get("mime_type"), str) else None
                seen[sha] = {"sha256": sha, "role": m.get("role") if isinstance(m.get("role"), str) else None,
                             "kind": asset_kind(mime), "mime_type": mime, "stage_key": s["key"], "width": None,
                             "height": None, "duration_ms": None, "synthetic": bool(m.get("synthetic", True)),
                             "slide_index": _slide(m.get("role")), "previewable": (mime or "") in PREVIEWABLE,
                             "version": version}
        for f in ((state.get("package") or {}).get("files") or []):
            sha = f.get("sha256") if isinstance(f, dict) else None
            if not (isinstance(sha, str) and SHA.match(sha)):
                continue
            cur = seen.setdefault(sha, {"sha256": sha, "role": f.get("role"), "kind": asset_kind(f.get("mime_type")),
                                        "mime_type": f.get("mime_type"), "stage_key": "video_composition",
                                        "width": None, "height": None, "duration_ms": None,
                                        "synthetic": bool(f.get("synthetic", True)),
                                        "slide_index": _slide(f.get("role")),
                                        "previewable": (f.get("mime_type") or "") in PREVIEWABLE, "version": version})
            for k in ("width", "height", "duration_ms"):
                if cur.get(k) is None and _int(f.get(k)) is not None:
                    cur[k] = f[k]
        return list(seen.values())[:60]

    @staticmethod
    def _thumbnail(assets: list[dict[str, Any]]) -> str | None:
        imgs = [a for a in assets if a["kind"] == "image" and a["previewable"]]
        for pref in ("thumbnail", "cover"):
            for a in imgs:
                if pref in str(a["role"] or ""):
                    return a["sha256"]
        slides = sorted((a for a in imgs if a["slide_index"] is not None), key=lambda a: a["slide_index"])
        return (slides or imgs or [{"sha256": None}])[0]["sha256"]

    def _summary(self, p: Principal | None, d: _Tenant, cid: str, versions: list[_Version]) -> dict[str, Any]:
        from brain_nexus.core.content_lifecycle import phases

        cur = versions[-1]
        facts, ctx = self._facts(d, cid, cur, len(versions))
        status, reason, action = derive(facts)
        first = versions[0]
        a = next((v.arun for v in reversed(versions) if v.arun), None)
        r = cur.prun or next((v.prun for v in reversed(versions) if v.prun), None)
        obj = (r or {}).get("objective") or {}
        state = ctx["state"]
        brand = (r or a or {}).get("brand_id")
        pipeline = obj.get("pipeline") or (a or {}).get("pipeline")
        assets = self._files(d, cur.prun, ctx["stages"], state, len(versions)) if cur.prun else []
        where = phases(facts, ctx["stages"], requested_at=None, requested_by=None)
        gone = d.archive.get(cid)
        archived = bool(gone and gone["event"] == "archive" and gone["content_version"] == len(versions)
                        and status in ARCHIVE_FROM and not self._works(cur, facts))
        acc = d.accounts.get((a or {}).get("account_id") or "") if a else None
        channel = state.get("channel") if isinstance(state.get("channel"), str) else None
        if acc:
            dest = {"kind": "account", "id": acc["account_id"], "label": acc["display_name"] or acc["handle"],
                    "platform": acc["platform"], "handle": acc["handle"], "status": acc["status"]}
        elif channel:
            dest = {"kind": "channel", "id": channel, "label": _channel_label(channel, brand or ""),
                    "platform": PIECE_PLATFORM.get(pipeline or ""), "handle": None, "status": None}
        else:
            dest = None
        intent = ctx["intent"]
        ap = ctx["approval"]
        planned = min((pb["not_before"] for pb in ctx["pubs"] if pb["not_before"] and pb["progress"]["key"] in NEXT_STEP), default=None)
        holds = sum(1 for s in ctx["stages"] if s["status"] in ("HELD", "BLOCKED"))
        out = {
            "content_id": cid, "tenant_id": d.tid, "client_name": d.name if p is not None and is_platform_admin(p) else None,
            "brand_id": brand, "brand_name": d.brands.get(brand or ""), "property_id": (r or {}).get("property_id"),
            "title": str(state.get("title") or state.get("selected_topic") or obj.get("topic") or (a or {}).get("topic") or "Untitled content")[:200],
            "topic": state.get("selected_topic") or obj.get("topic") or (a or {}).get("topic"), "format": pipeline,
            "format_label": FORMAT_LABELS.get(pipeline or "", pipeline),
            "language": str(obj["language"])[:32] if obj.get("language") else None,
            "platform": (dest or {}).get("platform") or PIECE_PLATFORM.get(pipeline or ""), "destination": dest,
            "automation": ({"automation_id": str(a["automation_id"]), "name": a.get("automation_name"),
                            "run_id": str(a["run_id"]), "trigger": a["trigger"], "attempt": int(a["attempt"])}
                           if a else None),
            "origin": first.origin, "status": status, "status_label": STATUS_LABELS[status],
            "status_reason": reason[:400], "required_action": action, "stalled": facts.stalled,
            **dict(zip(("reason_text", "next_step"), plain(status, reason[:400], action), strict=True)),
            "phase": where["current"], "phase_label": where["current_label"], "stopped_label": where["stopped_label"],
            "archived": archived, "archived_at": _ts(gone["created_at"]) if archived else None,
            "archived_by": gone["actor_id"] if archived else None, "archive_reason": gone["reason"] if archived else None,
            "media_kind": next((k for k in ("video", "image", "audio") if any(x["kind"] == k and x["previewable"] for x in assets)), None),
            "version": len(versions), "versions_count": len(versions),
            "production_run_id": str(cur.prun["execution_id"]) if cur.prun else None,
            "approval_id": str(ap["approval_id"]) if ap else None, "approval_decision": ap["decision"] if ap else None,
            "may_decide": p is not None and (status == "awaiting_approval" or facts.approval == "PENDING" and status == "scheduled") and self._no_decision(p, d, cur, facts, ap) is None,
            "scheduled_at": _ts(planned or (intent["scheduled_at"] if intent and intent["state"] == "PREPARED" else None)),
            "publication_progress": progress.leading(pb["progress"] for pb in ctx["pubs"]),
            "published_at": None,
            "thumbnail_sha256": self._thumbnail(assets), "asset_count": len(assets),
            "real_asset_count": sum(1 for x in assets if not x["synthetic"]),
            # without a file its run decides: a run with real AI is no simulation, even when it stored nothing (D-65)
            "synthetic": any(x["synthetic"] for x in assets) if assets else
            ((cur.prun or {}).get("objective") or {}).get("ai_mode") != "real",
            "_files": {x["sha256"]: x["synthetic"] for x in assets}, "holds": holds, "created_at": _ts(first.created_at),
            "updated_at": _ts(max(_dt(x) for x in [(cur.prun or {}).get("updated_at"), (cur.arun or {}).get(
                "finished_at"), cur.created_at] if _dt(x))),
        }
        verified = [pb for pb in ctx["pubs"] if _verified(pb)]
        if status == "published" and verified:
            out["published_at"] = _ts(max(_dt(pb["out_at"]) for pb in verified))
        return for_client(out) if p is not None and is_client_person(p) else out

    @staticmethod
    def _works(v: _Version, f: Facts) -> bool:
        """A run of this version goes on right now, whatever its last step says."""
        return bool((v.prun and v.prun["status"] == "RUNNING" and not v.prun["waiting_for"] and not f.stalled and not ended_early(f))
                    or (v.arun and v.arun["status"] in ("queued", "running") and not v.prun))

    # ---- list --------------------------------------------------------------------------------------------------
    def list(self, p: Principal, *, tenant_id: str | None = None, brand_id: str | None = None,
             status: list[str] | None = None, phase: str | None = None, archived: bool = False, limit: int = 25,
             offset: int = 0, **narrow: Any) -> dict[str, Any]:
        for s in status or []:
            if s not in STATUSES:
                raise ContentError(422, "VALIDATION_FAILED", "status must be one of " + ", ".join(STATUSES))
        filters = {**self._filters(p, brand_id, **narrow), "phase": phase, "archived": archived}
        lim, off = max(1, min(int(limit), MAX_LIST)), max(0, int(offset))
        facets: dict[str, dict[str, str | None]] = {k: {} for k in FACETS}
        found: list[tuple[datetime, str, str, str | None]] = []
        counts = {s: 0 for s in STATUSES}
        truncated, put_away = False, 0
        with closing(self._searched(p, tenant_id, brand_id, facets)) as clients:
            for conn, tid, brand, prop, brands, complete in clients:
                truncated = truncated or not complete
                page, per_status, put, combos = content_index.search(conn, tid, brand=brand, prop=prop, filters=filters,
                                                                     status=status or (), top=off + lim)
                put_away += put
                self._facet_labels(conn, tid, brands, combos, facets)
                for s, n in per_status.items():
                    counts[s] += n
                found += [(updated, cid, tid, brand) for updated, cid in page]
        if _outside(p):
            facets["providers"] = {}
        found.sort(key=lambda f: (f[0], f[1]), reverse=True)
        shown = found[off:off + lim]
        live = self._live(p, shown)
        rows = [live[(f[2], f[1])] for f in shown if (f[2], f[1]) in live]
        if is_platform_admin(p):
            self._audit(p, "platform.content.listed", {"client": tenant_id, "brand": brand_id, "returned": len(rows)})
        return {"items": rows, "total": sum(n for s, n in counts.items() if not status or s in status), "limit": lim,
                "offset": off,
                "status_counts": [{"status": s, "label": STATUS_LABELS[s], "count": counts[s]} for s in STATUSES],
                "facets": self._facet_view(facets), "archived_count": put_away,
                "truncated": truncated, "live_publishing": "OFF", "synthetic": True}

    @staticmethod
    def _facet_view(facets: dict[str, dict[str, str | None]]) -> dict[str, list[dict[str, str]]]:
        return {k: [{"id": i, "label": v or i} for i, v in sorted(m.items()) if i] for k, m in facets.items()}

    @staticmethod
    def _filters(p: Principal, brand_id: str | None, *, platform: str | None = None, destination: str | None = None,
                 fmt: str | None = None, origin: str | None = None, release: str | None = None, language: str | None = None,
                 provider: str | None = None, automation_id: str | None = None, created_from: datetime | None = None,
                 created_to: datetime | None = None, q: str | None = None) -> dict[str, Any]:
        """What narrows a list or the board, after the checks that belong to it."""
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise ContentError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        if provider and _outside(p):
            raise ContentError(403, "SCOPE_DENIED", "which providers are used is visible to operators only")
        return {"platform": platform or None, "destination": destination or None, "fmt": fmt or None,
                "automation": automation_id or None, "origin": origin, "release": release,
                "language": language or None, "provider": provider or None,
                "since": created_from, "until": created_to, "q": q or None}

    def _searched(self, p: Principal, tenant_id: str | None, brand_id: str | None, facets: dict[str, dict[str, str | None]]
                  ) -> Generator[tuple[Connection, str, str | None, str | None, dict[str, str], bool], None, None]:
        """Every client in scope with its index up to date: (connection, tenant, brand, property, brand names, complete).
        What is read of a client is read on that connection, in the transaction that found its index up to date; the caller
        closes the iterator, which ends the open transaction also after an error."""
        strict = not is_platform_admin(p) or tenant_id is not None
        prop = None if is_platform_admin(p) else p.scope.property_id
        for tid, scope_brand in self.scopes(p, tenant_id, all_clients=True):
            brand = brand_id or scope_brand
            with self.db.scoped(tid) as conn:
                facets["clients"][tid], brands = self._names(conn, tid, brand, strict=strict)
                shown = brand is None or brand in brands
                complete = not content_index.pending(conn, tid)
                if shown and complete:
                    yield conn, tid, brand, prop, brands, True
            if shown and not complete:  # brought up to date outside the reading transaction: it takes connections of its own
                with whole_client():  # Mission 45: the client's index is kept as a whole; what is shown is limited when read
                    complete = content_index.refresh(self, tid)
                with self.db.scoped(tid) as conn:
                    yield conn, tid, brand, prop, brands, complete

    def _live(self, p: Principal, found: list[tuple[datetime, str, str, str | None]]) -> dict[tuple[str, str], dict[str, Any]]:
        """The found pieces (updated, piece, tenant, brand) as they are now, read again from their records."""
        live: dict[tuple[str, str], dict[str, Any]] = {}
        for tid, brand in dict.fromkeys((f[2], f[3]) for f in found):
            got = self.summaries(p, tid, [f[1] for f in found if f[2] == tid], brand=brand)
            live.update({(tid, cid): it for cid, it in got.items() if self._visible(p, it)})
        return live

    # ---- the board: from the idea to what was learned ------------------------------------------------------------
    def board(self, p: Principal, *, tenant_id: str | None = None, brand_id: str | None = None, per_phase: int = 6,
              **narrow: Any) -> dict[str, Any]:
        """The pieces in scope at each step of the one lifecycle, newest first, and the open requests (ideas nobody has
        started yet). Counts are complete; ``per_phase`` limits only the cards."""
        from brain_nexus.core.content_lifecycle import PHASES

        wanted = self._filters(p, brand_id, **narrow)
        filters, top = {**wanted, "phase": None, "archived": False}, max(1, min(int(per_phase), 24))
        # a request has no destination, automation, origin, release or engine: such a filter leaves none of them
        ideas_match = not any(wanted[k] for k in ("destination", "automation", "origin", "release", "provider"))
        facets: dict[str, dict[str, str | None]] = {k: {} for k in FACETS}
        counts = {k: 0 for k, _ in PHASES}
        found: dict[str, list[tuple[datetime, str, str, str | None]]] = {k: [] for k in counts}
        ideas: list[dict[str, Any]] = []
        n_ideas = put_away = 0
        truncated = False
        with closing(self._searched(p, tenant_id, brand_id, facets)) as clients:
            for conn, tid, brand, prop, brands, complete in clients:
                truncated = truncated or not complete
                per, rows = content_index.by_phase(conn, tid, brand=brand, prop=prop, filters=filters, top=top)
                put_away += content_index.archived_count(conn, tid, brand=brand, prop=prop, filters=filters)
                self._facet_labels(conn, tid, brands, content_index.choices(conn, tid, brand=brand, prop=prop), facets)
                if ideas_match:
                    open_ = conn.execute(text(
                        "SELECT request_id, brand_id, topic, format, language, wanted_by, requested_by, created_at,"
                        " count(*) OVER () AS n FROM client_content_requests WHERE tenant_id = :t AND state = 'SUBMITTED'"
                        " AND (CAST(:b AS text) IS NULL OR brand_id = :b) AND (CAST(:fmt AS text) IS NULL OR format = :fmt)"
                        " AND (CAST(:formats AS text[]) IS NULL OR format = ANY(:formats))"
                        " AND (CAST(:language AS text) IS NULL OR language = :language)"
                        " AND (CAST(:since AS timestamptz) IS NULL OR created_at >= :since)"
                        " AND (CAST(:until AS timestamptz) IS NULL OR created_at < :until)"
                        " AND (CAST(:q AS text) IS NULL OR strpos(lower(topic), lower(:q)) > 0)"
                        " ORDER BY created_at DESC, request_id DESC LIMIT :top"),
                        {**{k: wanted[k] for k in ("fmt", "language", "since", "until", "q")}, "t": tid, "b": brand, "top": top,
                         "formats": [f for f, pl in FORMAT_PLATFORM.items() if pl == wanted["platform"]] if wanted["platform"] else None}
                        ).mappings().all()
                    n_ideas += open_[0]["n"] if open_ else 0
                    ideas += [{**r, "tenant_id": tid, "client_name": facets["clients"][tid] if is_platform_admin(p) else None,
                               "brand_name": brands.get(r["brand_id"])} for r in open_]
                for k, n in per.items():
                    counts[k] += n
                for k, updated, cid in rows:
                    found[k].append((updated, cid, tid, brand))
        if _outside(p):
            facets["providers"] = {}
        shown = {k: sorted(v, key=lambda f: (f[0], f[1]), reverse=True)[:top] for k, v in found.items()}
        live = self._live(p, [f for v in shown.values() for f in v])
        ideas.sort(key=lambda r: (r["created_at"], str(r["request_id"])), reverse=True)
        if is_platform_admin(p):
            self._audit(p, "platform.content.listed", {"client": tenant_id, "brand": brand_id, "returned": len(live), "view": "board"})
        return {"ideas_count": n_ideas,
                "ideas": [{"request_id": str(r["request_id"]), "tenant_id": r["tenant_id"], "client_name": r["client_name"],
                           "brand_id": r["brand_id"], "brand_name": r["brand_name"], "topic": r["topic"],
                           "format_label": FORMAT_LABELS[r["format"]], "requested_by": r["requested_by"],
                           "wanted_by": r["wanted_by"].isoformat() if r["wanted_by"] else None,
                           "created_at": _ts(r["created_at"])} for r in ideas[:top]],
                "columns": [{"phase": k, "label": label, "count": counts[k],
                             "items": [live[(f[2], f[1])] for f in shown[k] if (f[2], f[1]) in live]} for k, label in PHASES],
                "total": sum(counts.values()), "archived_count": put_away, "facets": self._facet_view(facets),
                "truncated": truncated, "live_publishing": "OFF", "synthetic": True}

    @staticmethod
    def _facet_labels(conn: Any, tid: str, brands: dict[str, str], combos: list[Any],
                      facets: dict[str, dict[str, str | None]]) -> None:
        """What the filters can be set to, with the labels the items themselves carry."""
        dests = [c.destination_id for c in combos if c.destination_id]
        autos = [u for u in (_uuid(c.automation_id) for c in combos if c.automation_id) if u]
        accounts = {r[0]: r[1] or r[2] for r in conn.execute(text(
            "SELECT account_id, display_name, handle FROM social_accounts WHERE tenant_id=:t AND account_id = ANY(:a)"),
            {"t": tid, "a": dests})} if dests else {}
        names = {str(r[0]): r[1] for r in conn.execute(text(
            "SELECT automation_id, name FROM automations WHERE tenant_id=:t AND automation_id = ANY(:a)"),
            {"t": tid, "a": autos})} if autos else {}
        for c in combos:
            facets["brands"][c.brand_id or ""] = brands.get(c.brand_id or "")
            if c.platform:
                facets["platforms"][c.platform] = c.platform
            if c.format:
                facets["formats"][c.format] = FORMAT_LABELS.get(c.format, c.format)
            if c.destination_id:
                facets["destinations"][c.destination_id] = accounts.get(c.destination_id) or _channel_label(
                    c.destination_id, c.brand_id or "")
            if c.automation_id:
                facets["automations"][c.automation_id] = names.get(c.automation_id)
            if c.language:
                facets["languages"][c.language] = LANGUAGES.get(c.language, c.language)
            facets["providers"].update({x: x for x in c.providers or []})

    @staticmethod
    def _visible(p: Principal, it: dict[str, Any]) -> bool:
        if is_platform_admin(p):
            return True
        if p.scope.brand_id is not None and it["brand_id"] != p.scope.brand_id:
            return False
        return not (p.scope.property_id is not None and it["property_id"] not in (None, p.scope.property_id))

    # ---- one item ----------------------------------------------------------------------------------------------
    def _resolve(self, p: Principal, tenant_id: str | None, content_id: str, *, tests: bool = False
                 ) -> tuple[_Tenant, str, list[_Version], dict[str, Any]]:
        if not CONTENT_ID.match(content_id or ""):
            raise ContentError(404, "NOT_FOUND", "content item not found")
        (tid, scope_brand), = self.scopes(p, tenant_id)
        d = self._load(tid, scope_brand, [content_id], tests=tests)
        self._deciding(p, d)
        versions = self._assemble(d).get(content_id)
        if not versions:
            raise ContentError(404, "NOT_FOUND", "content item not found")
        summary = {**self._summary(p, d, content_id, versions), "media_status": None}
        summary.pop("_files")
        self._mark_providers(p, d.tid, [summary])
        if not self._visible(p, summary):
            raise ContentError(404, "NOT_FOUND", "content item not found")
        return d, content_id, versions, summary

    def _of_run(self, p: Principal, tenant_id: str | None, content_id: str) -> str | None:
        """The piece a production run belongs to, when a link names it by that run. Whoever may not see it gets the same 404."""
        from brain_nexus.core.content_passport import brand_claim, content_id_of, run_of_id

        if not CONTENT_ID.match(content_id or "") or not content_id.startswith("pr-"):
            return None
        (tid, brand), = self.scopes(p, tenant_id)
        with self.db.scoped(tid, brand) as conn:
            run = run_of_id(conn, tid, content_id[3:])
            if run is None:
                return None
            with brand_claim(conn, run["brand_id"]):
                named = content_id_of(conn, tid, run)
        return named if named != content_id else None

    def get(self, p: Principal, content_id: str, *, tenant_id: str | None = None, version: int | None = None
            ) -> dict[str, Any]:
        from brain_nexus.media import media_status

        try:
            d, cid, versions, summary = self._resolve(p, tenant_id, content_id)
        except ContentError:  # named by one of its runs: an automation made it, or the run is a later version of a piece
            named = self._of_run(p, tenant_id, content_id)
            if named is None:
                raise
            d, cid, versions, summary = self._resolve(p, tenant_id, named)
        self._audit(p, "platform.content.viewed", {"client": d.tid, "content_id": cid})
        n = len(versions) if version is None else version
        if not 1 <= n <= len(versions):
            raise ContentError(404, "NOT_FOUND", f"version {version} does not exist (1..{len(versions)})")
        sel = versions[n - 1]
        facts, ctx = self._facts(d, cid, sel, n)
        status, reason, action = derive(facts)
        full = self._full_run(d.tid, sel.prun) if sel.prun else None
        stages = _norm_stages(((full or {}).get("result") or {}).get("stages")) if full else ctx["stages"]
        state = ((full or {}).get("result") or {}).get("state") or ctx["state"]
        assets = []
        for i, v in enumerate(versions, 1):
            if v.prun is not None:
                vs = stages if i == n else _norm_stages(v.prun["stages"])
                assets += self._files(d, v.prun, vs, state if i == n else (v.prun["state"] or {}), i)
        shown = [{"brand_id": summary["brand_id"], "production_run_id": str(v.prun["execution_id"]) if v.prun else None,
                  "_files": {a["sha256"]: a["synthetic"] for a in assets if a["version"] == i}} for i, v in enumerate(versions, 1)]
        self._mark_outputs(d.tid, shown)
        assets = [{**a, "media_status": shown[a["version"] - 1].get("_found", {}).get(a["sha256"])} for a in assets]
        client = is_client_person(p)
        told = stages_for_client(stages) if client else stages  # the codes of a run are for the people of the platform
        status_of = media_status.overall(a["media_status"] for a in assets if a["version"] == n)
        out = {**summary, "media_status": status_of,
               "selected_version": n, "selected_status": status, "selected_status_label": STATUS_LABELS[status],
               "selected_status_reason": reason[:400], "selected_required_action": action,
               **dict(zip(("selected_reason_text", "selected_next_step"), plain(status, reason[:400], action), strict=True)),
               "versions": [self._version_view(d, cid, v, i) for i, v in enumerate(versions, 1)],
               "timeline": self._timeline(told, ctx, sel, numbered=not client),
               "assets": assets,
               "script": self._script(d.tid, state) if sel.prun else None,
               "quality": check_words.quality(self._quality(told, state)),
               "approval": self._approval_view(d.tid, ctx["approval"]),
               "schedule": self._intent_view(ctx["intent"]),
               "publication": self._publication_view(ctx["pubs"]),
               "performance": self._performance(told, self._figures(d.tid, ctx["pubs"])),
               "knowledge_references": int(sel.prun["knowledge_count"]) if sel.prun and
               sel.prun.get("knowledge_count") is not None else None,
               "revisions": [self._revision_view(rv, versions) for rv in d.revisions if rv["content_id"] == cid],
               "retry": self._retry_view(sel),
               "actions": self._actions(p, d, cid, versions, summary),
               "costs": {**self._costs(stages, sel), "media": self._media_requests(d.tid, summary["brand_id"], sel, full)}
               if _costs_visible(p) else None,
               "costs_visible": _costs_visible(p),
               "about": content_about.about(
                   self.db, p, d.tid, summary["brand_id"],
                   raw_stages=[s for s in (((full or {}).get("result") or {}).get("stages") or []) if isinstance(s, dict)],
                   execution_ids=[str(u) for u in (_uuid((state.get("run") or {}).get("execution_id")),
                                                   sel.prun["execution_id"] if sel.prun else None) if u],
                   assets=[a for a in assets if a["version"] == n]),
               "links": {"execution": (None if is_client(p) else f"/executions/automation/{sel.arun['run_id']}" if sel.arun
                                       else f"/executions/production/{sel.prun['execution_id']}" if sel.prun else None),
                         "production_run": (f"/production?run={sel.prun['execution_id']}"
                                            if sel.prun and not is_client(p) and not is_platform_admin(p) else None),
                         "automation": ("/automations" if sel.arun and not is_client(p) else None)},
               "live_publishing": "OFF", "publication_note": LIVE_OFF}
        return for_client(out) if client else out

    def storyboard(self, p: Principal, content_id: str, *, tenant_id: str | None = None, version: int | None = None
                   ) -> dict[str, Any]:
        """The storyboard kept with one version of the item (``None``: none was kept). It is read from the production
        record of the report that the run itself names, in the item's own tenant and brand."""
        d, cid, versions, summary = self._resolve(p, tenant_id, content_id)
        self._audit(p, "platform.content.viewed", {"client": d.tid, "content_id": cid, "part": "storyboard"})
        n = len(versions) if version is None else version
        if not 1 <= n <= len(versions):
            raise ContentError(404, "NOT_FOUND", f"version {version} does not exist (1..{len(versions)})")
        run = versions[n - 1].prun
        full = self._full_run(d.tid, run) if run else None
        stages = _norm_stages(((full or {}).get("result") or {}).get("stages"))
        report = next((r for s in reversed(stages) if isinstance(made := (s.get("evidence") or {}).get("design"), dict)
                       and isinstance(r := made.get("report_id"), str)), None)
        raw = None
        if run and report:
            with self.db.scoped(d.tid, run["brand_id"]) as conn:
                raw = conn.execute(text(
                    "SELECT COALESCE(report->'production'->'storyboard', report->'production'->'video'->'storyboard') "
                    "FROM creative_qc_reports WHERE tenant_id=:t AND brand_id=:b AND report_id=:r"),
                    {"t": d.tid, "b": run["brand_id"], "r": report}).scalar()
        return {"content_id": cid, "version": n, "storyboard": storyboard_view.storyboard_view(raw)}

    def lifecycle(self, p: Principal, content_id: str, *, tenant_id: str | None = None, version: int | None = None
                  ) -> dict[str, Any]:
        """Where the item is (``content_lifecycle.phases``) and which outputs of each phase this caller can open."""
        from brain_nexus.core import content_lifecycle as cl

        d, cid, versions, summary = self._resolve(p, tenant_id, content_id)
        self._audit(p, "platform.content.viewed", {"client": d.tid, "content_id": cid, "part": "lifecycle"})
        n = len(versions) if version is None else version
        if not 1 <= n <= len(versions):
            raise ContentError(404, "NOT_FOUND", f"version {version} does not exist (1..{len(versions)})")
        v = versions[n - 1]
        facts, ctx = self._facts(d, cid, v, n)
        with self.db.scoped(d.tid) as conn:
            asked = conn.execute(text("SELECT request_id, requested_by, created_at FROM client_content_requests"
                                      " WHERE tenant_id = :t AND brand_id = :b AND content_id = :c LIMIT 1"),
                                 {"t": d.tid, "b": summary["brand_id"], "c": cid}).mappings().first() if n == 1 else None
        ap, intent = self._approval_view(d.tid, ctx["approval"]), self._intent_view(ctx["intent"])
        signed = [s["signed_at"] for s in (ap or {}).get("signoffs", []) if s["signed_at"]]
        pub = self._publication_view(ctx["pubs"])["verified"]
        by = (v.prun or {}).get("actor_id") or (v.arun or {}).get("created_by")
        client = is_client_person(p)
        view = cl.phases(
            facts, stages_for_client(ctx["stages"]) if client else ctx["stages"], requested_at=_ts(asked["created_at"] if asked else v.created_at),
            requested_by=asked["requested_by"] if asked else by,
            approval={"requested_at": ap["requested_at"], "decided_at": max(signed) if signed else None,
                      "note": ap["note"] or ap["revoked_reason"]} if ap else None,
            intent=intent, published_at=pub[0]["published_at"] if pub else None,
            published_note=f"{pub[0]['platform']} {pub[0]['platform_ref']}" if pub else None)
        if client:
            view = lifecycle_for_client(view)
        outputs: dict[str, list[dict[str, Any]]] = {k: [] for k in cl.ORDER}

        def add(phase: str, kind: str, label: str, shas: list[str] | None = None) -> None:
            outputs[phase].append({"kind": kind, "label": label, "assets": shas or []})
        assets = self._files(d, v.prun, ctx["stages"], ctx["state"], n) if v.prun else []
        index_of = {s["key"]: s["index"] for s in ctx["stages"]}
        for phase, idx in cl.STAGES_OF.items():
            shas = [a["sha256"] for a in assets if index_of.get(a["stage_key"]) in idx]
            if shas:
                add(phase, "media", f"{len(shas)} file{'' if len(shas) == 1 else 's'}", shas)
        if v.prun and v.prun.get("knowledge_count") and not is_client(p):
            add("researching", "research", f"{int(v.prun['knowledge_count'])} knowledge reference(s)")
        if (ctx["state"].get("run") or {}).get("execution_id"):
            outputs["generating"].insert(0, {"kind": "script", "label": "Script and captions", "assets": []})
        if any(s["index"] == 15 and s["status"] in ("PASS", "HELD", "FAILED") for s in ctx["stages"]):
            add("quality_review", "quality", "Quality result")
        if ap:
            add("awaiting_approval", "approval", "Approval request")
            if ap["decision"] != "PENDING":
                add("approved", "approval", "Decision and sign-offs")
        if intent:
            add("scheduled", "schedule", "Schedule")
        if pub:
            add("published", "publication", "Platform receipt")
        if any(s["index"] == 18 and s["status"] == "PASS" for s in ctx["stages"]):
            add("performance", "performance", "Recorded observations (synthetic)")
        for ph in view["phases"]:
            ph["outputs"] = outputs[ph["key"]]
        return {**view, "item_id": cid, "content_id": cid, "request_id": str(asked["request_id"]) if asked else None,
                "tenant_id": d.tid, "version": n, "versions_count": len(versions)}

    def _full_run(self, tid: str, prun: dict[str, Any]) -> dict[str, Any] | None:
        with self.db.scoped(tid) as conn:
            r = conn.execute(text("SELECT result FROM brain_executions WHERE tenant_id=:t AND execution_id=:e"),
                             {"t": tid, "e": prun["execution_id"]}).mappings().first()
        return dict(r) if r else None

    def _version_view(self, d: _Tenant, cid: str, v: _Version, n: int) -> dict[str, Any]:
        facts, ctx = self._facts(d, cid, v, n)
        status, reason, _ = derive(facts)
        r, a = v.prun, v.arun
        state = ctx["state"]
        return {"version": n, "origin": v.origin, "status": status, "status_label": STATUS_LABELS[status],
                "status_reason": reason[:300], "reason_text": plain(status, reason[:300], None)[0], "created_at": _ts(v.created_at),
                "production_run_id": str(r["execution_id"]) if r else None,
                "automation_run_id": str(a["run_id"]) if a else None,
                "run_status": r["run_status"] if r else None, "requested_by": (r or a or {}).get(
                    "actor_id" if r else "created_by"),
                "title": str(state.get("title") or ((r or {}).get("objective") or {}).get("topic") or "")[:200] or None,
                "payload_sha256": state.get("payload_sha256") if isinstance(state.get("payload_sha256"), str) else None,
                "approval_id": str(ctx["approval"]["approval_id"]) if ctx["approval"] else None,
                "approval_decision": ctx["approval"]["decision"] if ctx["approval"] else None,
                "asset_count": len(self._files(d, r, ctx["stages"], state, n)) if r else 0,
                "package_complete": (state.get("package") or {}).get("complete") if state.get("package") else None}

    @staticmethod
    def _timeline(stages: list[dict[str, Any]], ctx: dict[str, Any], v: _Version, *, numbered: bool = True) -> list[dict[str, Any]]:
        by = {s["index"]: s for s in stages}
        out = []
        for key, name, src in TIMELINE:
            ss = [by[i] for i in src if i in by]
            events: list[dict[str, Any]] = []
            if key == "research" and v.arun:
                a = v.arun
                events.append({"kind": "automation_queued", "at": _ts(a["created_at"]),
                               "detail": f"{a['trigger']} trigger, attempt {a['attempt']}"})
                if a["started_at"]:
                    events.append({"kind": "automation_started", "at": _ts(a["started_at"]), "detail": None})
            status = _agg([s["status"] for s in ss]) if ss else "PENDING"
            if key == "approval" and ctx.get("approval"):
                ap = ctx["approval"]
                events.append({"kind": "approval_requested", "at": _ts(ap["created_at"]),
                               "detail": f"content version {ap['content_version']}"})
                if ap["decision"] != "PENDING":
                    events.append({"kind": f"approval_{ap['decision'].lower()}", "at": None,
                                   "detail": (ap["decision_note"] or ap["revoked_reason"] or None)})
                status = {"GO": "PASS", "REJECTED": "HELD", "REVOKED": "HELD"}.get(ap["decision"], status)
            if key == "scheduling" and ctx.get("intent"):
                it = ctx["intent"]
                events.append({"kind": f"schedule_{it['state'].lower()}", "at": _ts(it["created_at"]),
                               "detail": f"for {_ts(it['scheduled_at'])} ({it['timezone']} {it['local_time']});"
                                         " NOT_PUBLISHED"})
            if key == "publication":
                pubs = ctx.get("pubs") or []
                verified = [pb for pb in pubs if _verified(pb)]
                for pb in pubs:
                    test = pb["progress"]["key"] == "TEST_ONLY"
                    events.append({"kind": "synthetic_delivery" if test else f"publication_{pb['state'].lower()}",
                                   "at": _ts(pb["updated_at"]),
                                   "detail": f"{pb['platform']}: {pb['progress']['label']}" + (" (synthetic: not a publication)"
                                                                                               if test else "")})
                status = "PASS" if verified else "NOT_APPLICABLE" if not pubs else "PENDING"
                reason = ("verified platform receipt recorded" if verified else
                          "live publishing is OFF: nothing is published in this sandbox")
            else:
                reason = "; ".join((f"[{s['index']}] " if numbered else "") + s["reason"][:200] for s in ss if s["status"] != "PENDING"
                                   and s["reason"])[:800]
            starts = [s["started_at"] for s in ss if s["started_at"]]
            ends = [s["finished_at"] for s in ss if s["finished_at"]]
            durs = [s["duration_ms"] for s in ss if s["duration_ms"] is not None]
            out.append({"key": key, "name": name, "status": status, "reason": reason,
                        "started_at": min(starts) if starts else None,
                        "finished_at": max(ends) if ends and status not in ("PENDING", "WAITING") else None,
                        "duration_ms": sum(durs) if durs else None,
                        "errors": [{**s["error"], "stage_index": s["index"], "stage_key": s["key"]} for s in ss
                                   if s["error"]],
                        "stages": [{k: s[k] for k in ("index", "key", "name", "status", "reason", "started_at",
                                                      "finished_at", "duration_ms")} for s in ss],
                        "events": events})
        return out

    def _script(self, tid: str, state: dict[str, Any]) -> dict[str, Any] | None:
        eid = _uuid((state.get("run") or {}).get("execution_id"))
        if eid is None:
            return None
        with self.db.scoped(tid) as conn:
            r = conn.execute(text("SELECT result, steps, spec_workflow_id FROM brain_executions WHERE tenant_id=:t AND"
                                  " execution_id=:e"), {"t": tid, "e": eid}).mappings().first()
        if r is None:
            return None
        res = r["result"] if isinstance(r["result"], dict) else {}
        body = str(res.get("payload") or "")
        steps = {s.get("capability_id"): (s.get("output") or {}) for s in (r["steps"] or []) if isinstance(s, dict)}
        cap = (steps.get("C026") or {}).get("caption") if isinstance(steps.get("C026"), dict) else None
        meta = steps.get("C027") if isinstance(steps.get("C027"), dict) else {}
        design = steps.get("C024") if isinstance(steps.get("C024"), dict) else {}
        alts = [str(x.get("alt_text"))[:300] for x in (design.get("assets") or []) if isinstance(x, dict)
                and x.get("alt_text")][:20]
        made = meta.get("hashtags") or meta.get("tags")  # the step stores them as hashtags
        tags = [str(t)[:60] for t in made][:30] if isinstance(made, list) else []
        real = state.get("script") if isinstance(state.get("script"), dict) else None
        edited = state.get("manual_edit") if isinstance(state.get("manual_edit"), dict) else None
        if edited and not real:  # Mission 45: a person's version of a sample piece
            from brain_nexus.agents.central_brain.production_script import text_of

            body, cap, meta, tags = text_of(edited), None, {}, []
            res = {"title": edited["title"], "payload_sha256": edited["sha256"]}
        if real:  # Mission 44: the approval is about these words; the simulated draft is no part of a real piece
            from brain_nexus.agents.central_brain.production_script import text_of

            body, cap, meta, alts, tags = text_of(real), None, {}, [], []
            res = {"title": real["title"], "payload_sha256": real["sha256"]}
        return {"generation_execution_id": str(eid), "workflow_id": r["spec_workflow_id"],
                "title": str(res.get("title") or "")[:200] or None, "text": body[:60_000],
                "chars": len(body), "truncated": len(body) > 60_000,
                "payload_sha256": res.get("payload_sha256") if isinstance(res.get("payload_sha256"), str) else None,
                "caption": str(cap)[:4000] if cap else None,
                "metadata_title": str(meta.get("title"))[:200] if meta.get("title") else None,
                "metadata_description": str(meta.get("description"))[:5000] if meta.get("description") else None,
                "tags": tags, "alt_texts": alts, "synthetic": not real, "measured_link": self._link(real)}

    @staticmethod
    def _link(real: dict[str, Any] | None) -> dict[str, Any] | None:
        """Which registered page the text of a real piece leads to, or why it leads nowhere (Mission 45)."""
        from brain_nexus.agents.central_brain.production_script import text_of
        from brain_nexus.publishing import destinations

        if real and real.get("edited_by"):  # what the fixed rule did before no longer says anything
            found = destinations.links(text_of(real))
            return {"code": "BY_PERSON", "page": destinations.norm(found[0]) if found else None,
                    "text": "A person wrote these words" + (" and their link." if found else "; they have no link.")}
        return real.get("link") if real else None

    @staticmethod
    def _quality(stages: list[dict[str, Any]], state: dict[str, Any]) -> dict[str, Any]:
        s15 = next((s for s in stages if s["index"] == 15), None) or {}
        ev = s15.get("evidence") or {}
        scores = ev.get("scores") if isinstance(ev.get("scores"), dict) else {}
        pkg = state.get("package") if isinstance(state.get("package"), dict) else None
        return {"evaluation_status": s15.get("status"), "evaluation_reason": (s15.get("reason") or "")[:400] or None,
                "scores": [{"criterion": str(k)[:80], "score": v} for k, v in sorted(scores.items())
                           if isinstance(v, (int, float)) and not isinstance(v, bool)],
                "advisory": True,
                "package_complete": pkg.get("complete") if pkg else None,
                "package_missing": [str(x) for x in (pkg or {}).get("missing") or []][:30],
                "package_failing": [str(x) for x in (pkg or {}).get("failing") or []][:30],
                "checks": [{"key": str(i.get("key")), "group": i.get("group"), "required": bool(i.get("required")),
                            "present": bool(i.get("present")), "ok": bool(i.get("ok")),
                            "detail": str(i.get("detail") or "")[:300]}
                           for i in (pkg or {}).get("items") or [] if isinstance(i, dict)][:40],
                "holds": [{"stage_index": s["index"], "stage_key": s["key"], "status": s["status"],
                           "reason": s["reason"][:300]} for s in stages if s["status"] in ("HELD", "BLOCKED")],
                "findings": [f for s in stages for f in storyboard_view.findings(s.get("evidence"))][:40],
                "note": "evaluation scores are advisory (never a gate or an approval); package checks are "
                        "deterministic"}

    def _approval_view(self, tid: str, ap: dict[str, Any] | None) -> dict[str, Any] | None:
        if ap is None:
            return None
        with self.db.scoped(tid) as conn:
            signoffs = [dict(r) for r in conn.execute(text(
                "SELECT approver_actor_id, approver_human, capacity, decision, content_version, policy, note,"
                " created_at FROM approval_signoffs WHERE tenant_id=:t AND approval_id=:a ORDER BY created_at"),
                {"t": tid, "a": ap["approval_id"]}).mappings()]
        return {"approval_id": str(ap["approval_id"]), "decision": ap["decision"], "asset_hash": ap["asset_sha256"],
                "content_version": int(ap["content_version"] or 1), "requested_at": _ts(ap["created_at"]),
                "expires_at": _ts(ap["expires_at"]), "approver_id": ap["approver_id"],
                "approver_kind": ap["approver_kind"], "note": ap["decision_note"],
                "revoked_reason": ap["revoked_reason"],
                "signoffs": [{"approver_id": s["approver_actor_id"], "human": bool(s["approver_human"]),
                              "capacity": s["capacity"], "decision": s["decision"],
                              "content_version": int(s["content_version"]), "policy": s["policy"], "note": s["note"],
                              "signed_at": _ts(s["created_at"])} for s in signoffs],
                "rule": "Another person decides: whoever asked for this piece or wrote it cannot approve it. An approval here is a "
                        "rehearsal and opens no real publication."}

    @staticmethod
    def _intent_view(it: dict[str, Any] | None) -> dict[str, Any] | None:
        if it is None:
            return None
        return {"intent_id": str(it["intent_id"]), "state": it["state"], "scheduled_at": _ts(it["scheduled_at"]),
                "timezone": it["timezone"], "local_time": it["local_time"], "channel_id": it["channel_id"],
                "platform": it["platform"], "publish_state": it["publish_state"],
                "manual_only": bool(it["manual_only"]),
                "cancel_reason": it["cancel_reason"], "created_at": _ts(it["created_at"])}

    @staticmethod
    def _publication_view(pubs: list[dict[str, Any]]) -> dict[str, Any]:
        verified = [pb for pb in pubs if _verified(pb)]
        return {"verified": [{"job_id": str(pb["job_id"]), "platform": pb["platform"], "account_id": pb["account_id"],
                              "platform_ref": pb["platform_ref"], "published_at": _ts(pb["out_at"]),
                              "progress": pb["progress"]}
                             for pb in verified],
                "synthetic_deliveries": sum(1 for pb in pubs if pb["synthetic"] and pb["state"] == "PUBLISHED"),
                "jobs": [{"job_id": str(pb["job_id"]), "platform": pb["platform"], "state": pb["state"],
                          "synthetic": bool(pb["synthetic"]), "attempts": int(pb["attempts"]),
                          "last_code": pb["last_code"], "updated_at": _ts(pb["updated_at"]), "progress": pb["progress"],
                          "planned_for": _ts(pb["not_before"]) if pb["not_before"] else None} for pb in pubs][:20],
                "note": LIVE_OFF}

    def _figures(self, tid: str, pubs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        from brain_nexus.publishing.youtube import analytics

        with self.db.scoped(tid) as conn:
            return analytics.of_jobs(conn, tid, [pb["job_id"] for pb in pubs if pb["state"] == "PUBLISHED"])

    @staticmethod
    def _performance(stages: list[dict[str, Any]], figures: list[dict[str, Any]]) -> dict[str, Any]:
        real = any(not f["synthetic"] for f in figures)
        s18 = next((s for s in stages if s["index"] == 18), None) or {}
        ev = s18.get("evidence") or {}
        points = []
        for m in ev.get("metrics") or []:
            if isinstance(m, dict) and isinstance(m.get("metric"), str):
                val = m.get("value")
                points.append({"metric": m["metric"][:80],
                               "value": val if isinstance(val, (int, float)) and not isinstance(val, bool) else None})
        return {"status": s18.get("status") or "PENDING", "reason": (s18.get("reason") or "")[:400] or None,
                "observations": points[:30], "figures": figures, "synthetic": not real, "verified_analytics": real,
                "note": "figures as the platform reported them" if real else "no verified platform analytics exist (publishing and analytics are OFF); recorded "
                        "observations are synthetic and never a performance claim"}

    @staticmethod
    def _revision_view(rv: dict[str, Any], versions: list[_Version]) -> dict[str, Any]:
        new_v = next((i for i, v in enumerate(versions, 1) if v.prun is not None and rv["new_run_id"] is not None
                      and str(v.prun["execution_id"]) == str(rv["new_run_id"])), None)
        return {"revision_id": str(rv["revision_id"]), "kind": rv["kind"], "source_version": int(rv["source_version"]),
                "new_version": new_v, "feedback": rv["feedback"], "requested_by": rv["requested_by"],
                "requested_human": bool(rv["requested_human"]), "created_at": _ts(rv["created_at"])}

    @staticmethod
    def _retry_view(v: _Version) -> dict[str, Any]:
        from brain_nexus.workflows.automation.store import MAX_ATTEMPTS

        a = v.arun
        return {"automation_run_id": str(a["run_id"]) if a else None, "attempt": int(a["attempt"]) if a else None,
                "max_attempts": MAX_ATTEMPTS if a else None,
                "automation_status": a["status"] if a else None, "error_code": a["error_code"] if a else None,
                "error": _explain(a["error_code"]) if a else None,
                "retryable": bool(a and a["status"] in ("failed", "held") and int(a["attempt"]) < MAX_ATTEMPTS)}

    def _media_requests(self, tid: str, brand: str | None, v: _Version, full: dict[str, Any] | None
                        ) -> list[dict[str, Any]]:
        from brain_nexus.media import run_requests

        if v.prun is None or not brand:
            return []
        with self.db.scoped(tid, brand) as conn:
            return run_requests.of_run(conn, tid, brand, str(v.prun["execution_id"]), (full or {}).get("result"))

    @staticmethod
    def _costs(stages: list[dict[str, Any]], v: _Version) -> dict[str, Any]:
        cs = [s["cost"] for s in stages if s["cost"]]

        def total(k: str) -> int | None:
            vals = [int(c[k]) for c in cs if isinstance(c.get(k), int)]
            return sum(vals) if vals else None
        a, state = v.arun or {}, (v.prun or {}).get("state") or {}
        return {"provider_requests": total("provider_requests"), "mock_requests": total("mock_requests"),
                "real_requests": total("real_requests"), "real_spent_microcredits": total("real_spent_microcredits"),
                "estimated_upper_bound_units": total("estimated_upper_bound_units"),
                "automation_estimated_microcredits": a.get("estimated_cost_microcredits"),
                "automation_actual_microcredits": a.get("actual_cost_microcredits"),
                "real_spend_authorized": bool(state.get("paid") or state.get("script"))}

    # ---- actions -----------------------------------------------------------------------------------------------
    def _deciding(self, p: Principal | None, d: _Tenant) -> None:
        """Mission 46: ask the decision itself about all open approvals of a page at once, so that no button is offered which it refuses:
        also to a second account of whoever made or asked for the piece, and to a person who signed this version already."""
        from brain_nexus.core.approval_decision import is_decider, why_not_all

        rows = [a for a in d.approvals.values() if a["decision"] == "PENDING"]
        if p is None or not rows or is_platform_admin(p) or p.scope.tenant_id != d.tid or not is_decider(p):
            return  # refused by the role alone
        with self.db.scoped(d.tid, p.scope.brand_id) as conn:
            d.why_not = why_not_all(conn, p, d.tid, rows, [uuid.UUID(e) for e in d.prod])

    @staticmethod
    def _no_decision(p: Principal, d: _Tenant, cur: _Version, facts: Facts, ap: dict[str, Any] | None) -> str | None:
        """Why this person cannot decide about this version, or None. One rule for the lists and for the piece's own page."""
        from brain_nexus.core.approval_decision import DECIDER_ROLES, is_workload

        if is_platform_admin(p) or p.scope.tenant_id != d.tid:
            return ("A platform administrator reads client content; only the client's own team acts on "
                    "it (separation of duties).")
        if is_client(p):
            return "Client viewer accounts are read-only."
        if not p.roles & DECIDER_ROLES:
            return "Needs the role Approver or Financial reviewer."
        if is_workload(p):
            return "A workload identity can never approve."
        if ap is None:
            return "This version has no approval request yet."
        if facts.taken_over:
            return f"{facts.taken_over} has taken over this piece; it is decided after it was handed back."
        if ap["decision"] != "PENDING":
            return f"The approval is already {ap['decision']}."
        why = d.why_not.get(str(ap["approval_id"]))
        if why == "OWN_WORK" or p.actor_id in (ap["author_id"], (cur.prun or {}).get("actor_id")):
            return "Separation of duties: the requester or author of this content cannot decide it."
        if why == "OTHER_PROPERTY":
            return "You work for one property, and this is not only about that property: somebody who works for the whole brand decides about it."
        if why == "SIGNED":
            return "You signed this version already. Another person has to sign it too."
        return None

    @staticmethod
    def not_theirs(p: Principal, d: _Tenant, versions: list[_Version]) -> str | None:
        """Mission 46: why somebody limited to one property may not change this piece. It belongs to the property of its production run;
        before there is one, to that of the account its automation works for."""
        cur = versions[-1]
        prop = cur.prun["property_id"] if cur.prun else (d.accounts.get((cur.arun or {}).get("account_id") or "") or {}).get("property_id")
        return why_not_property(p, prop)

    def _actions(self, p: Principal, d: _Tenant, cid: str, versions: list[_Version], summary: dict[str, Any]
                 ) -> dict[str, Any]:
        from brain_nexus.core.approval_decision import why_not_publish

        def no(reason: str) -> dict[str, Any]:
            return {"allowed": False, "reason": reason}
        yes = {"allowed": True, "reason": None}
        cur = versions[-1]
        facts, ctx = self._facts(d, cid, cur, len(versions))
        status = summary["status"]
        ap = ctx["approval"]
        outside = is_platform_admin(p) or p.scope.tenant_id != d.tid
        theirs = None if outside or is_client(p) else self.not_theirs(p, d, versions)
        why = self._no_decision(p, d, cur, facts, ap)
        decide = no(why) if why else yes
        unfinished = no("The work on this version stopped before it was finished: there is nothing to approve. It can be rejected.")
        if outside or is_client(p):
            regen = decide
        else:
            if theirs:
                regen = no(theirs)
            elif not p.roles & REGEN_ROLES:
                regen = no("Needs the role Publisher or Editor: a new version also plans its day in the calendar.")
            elif facts.taken_over:
                regen = no(f"{facts.taken_over} has taken over this piece.")
            elif cur.prun is None:
                regen = no("This version never started a production run: retry the automation run instead.")
            elif p.scope.brand_id != cur.prun["brand_id"]:
                regen = no(f"Needs a membership scoped to brand {cur.prun['brand_id']}: a production run reads that "
                           "brand's memory, which is per brand.")
            elif status not in REGENERATE_FROM and cid not in d.correcting:  # Mission 45: a mistake asks for a new version
                regen = no(f"Regeneration is offered when a version needs revision, failed or is held (now "
                           f"{STATUS_LABELS[status]}).")
            else:
                regen = yes
        retry = self._retry_view(cur)
        if outside or is_client(p):
            rt = no("Only the client's own authors retry automation runs.")
        elif theirs:
            rt = no(theirs)
        elif not cur.arun:
            rt = no("This version was not started by an automation.")
        elif not p.roles & AUTHOR_ROLES:
            rt = no("Needs the role Administrator, Editor or Publisher.")
        elif facts.taken_over:
            rt = no(f"{facts.taken_over} has taken over this piece.")
        elif not retry["retryable"]:
            rt = no("Only failed or held automation runs with attempts left can be retried.")
        else:
            rt = yes
        run = cur.prun
        waiting = run["waiting_for"] if run and isinstance(run["waiting_for"], dict) else None
        if outside or is_client(p):
            res = no("Only the run's requester resumes it.")
        elif run is None:
            res = no("This version has no production run.")
        elif run["status"] != "RUNNING" or not waiting:
            res = no(f"Nothing to resume: the run is {run['run_status'] or run['status']}.")
        elif facts.taken_over:
            res = no(f"{facts.taken_over} has taken over this piece.")
        elif run["actor_id"] != p.actor_id and str(run["actor_id"]).startswith("automation-runner:"):
            res = no("The automation continues this run by itself after the decision.")
        elif run["actor_id"] != p.actor_id:
            res = no(f"Only the run's requester ({run['actor_id']}) can resume it.")
        elif waiting.get("stage") == "approval" and (ap is None or ap["decision"] == "PENDING"):
            res = no("The run waits for the independent approval decision.")
        else:
            res = yes
        gone = summary["archived"]
        if gone and regen["allowed"]:
            regen = no(IN_ARCHIVE)
        if gone and rt["allowed"]:
            rt = no(IN_ARCHIVE)
        if outside or is_client(p):
            keep = no("Only the client's own team moves a piece into or out of the archive.")
        elif theirs:
            keep = no(theirs)
        elif not p.human:
            keep = no("A person moves a piece into or out of the archive.")
        elif not p.roles & AUTHOR_ROLES:
            keep = no("Needs the role Administrator, Editor or Publisher.")
        else:
            keep = yes
        put = (keep if not keep["allowed"] else no("The piece is already in the archive.") if gone else
               no("Its run is still at work.") if self._works(cur, facts) else
               no(f"Only a piece that nobody works on can be archived (now {STATUS_LABELS[status]}).")
               if status not in ARCHIVE_FROM else yes)
        intent = ctx["intent"]
        if intent is None or intent["state"] != "PREPARED":
            stop = no("Nothing is scheduled for this version.")
        elif outside or is_client(p):
            stop = no("Only the client's own team changes its schedule.")
        elif theirs:
            stop = no(theirs)
        elif not p.roles & REGEN_ROLES:
            stop = no("Needs the role Publisher or Editor.")
        elif p.scope.brand_id != intent["brand_id"]:
            stop = no(f"Needs a membership of the brand {intent['brand_id']}.")
        else:
            stop = yes
        return {"archive": put, "restore": keep if not keep["allowed"] or gone else no("The piece is not in the archive."),
                "cancel_schedule": {**stop, "intent_id": str(intent["intent_id"]) if intent else None},
                "approve": unfinished if decide["allowed"] and ended_early(facts) else decide, "reject": decide, "request_revision": decide, "regenerate": regen,
                "why_not_publish": why_not_publish(p, "CLOSED" if ap is None or ap["decision"] != "PENDING" else
                                                   d.why_not.get(str(ap["approval_id"]), "ROLE")),  # not asked: refused by the role alone
                "retry_automation": {**rt, "run_id": retry["automation_run_id"]},
                "resume": {**res, "run_id": str(run["execution_id"]) if run else None},
                "needs_purpose": regen["allowed"] and any(s == "HELD" and r.startswith(NEARLY_PLANNED) for _, _, s, r in facts.stages),
                "asset_hash": ap["asset_sha256"] if ap else None,
                "content_version": int(ap["content_version"] or 1) if ap else None,
                "expected_version": len(versions)}

    def record_archive(self, p: Principal, d: _Tenant, content_id: str, versions: list[_Version], *, event: str,
                       reason: str | None) -> None:
        if (why := self.not_theirs(p, d, versions)) is not None:
            raise ContentError(403, "SCOPE_DENIED", why)
        cur = versions[-1].prun or versions[-1].arun or {}
        with self.db.scoped(d.tid, cur["brand_id"]) as conn:
            conn.execute(text("INSERT INTO content_archive_events (tenant_id, brand_id, content_id, event, content_version,"
                              " reason, actor_id, actor_human) VALUES (:t, :b, :c, :e, :v, :r, :u, :h)"),
                         {"t": d.tid, "b": cur["brand_id"], "c": content_id, "e": event, "v": len(versions), "r": reason,
                          "u": p.actor_id[:200], "h": bool(p.human)})

    def current_for_action(self, p: Principal, content_id: str, tenant_id: str | None = None
                           ) -> tuple[_Tenant, list[_Version], dict[str, Any], dict[str, Any]]:
        """The item's current version, its approval row and the computed actions (used by the action routes)."""
        d, cid, versions, summary = self._resolve(p, tenant_id, content_id)
        _, ctx = self._facts(d, cid, versions[-1], len(versions))
        return d, versions, ctx, self._actions(p, d, cid, versions, summary)

    def record_revision(self, p: Principal, d: _Tenant, content_id: str, versions: list[_Version], *, kind: str,
                        feedback: str | None, new_run_id: str | None = None, approval_id: str | None = None
                        ) -> dict[str, Any]:
        """Append one ``content_revisions`` row (idempotent per item, kind and source version)."""
        cur = versions[-1]
        src = cur.prun
        if src is None:
            raise ContentError(409, "NO_PRODUCTION_RUN", "this version has no production run")
        with self.db.scoped(d.tid, src["brand_id"]) as conn:
            conn.execute(text(
                "INSERT INTO content_revisions (revision_id, tenant_id, brand_id, property_id, content_id, kind,"
                " source_run_id, source_version, new_run_id, approval_id, feedback, requested_by, requested_human,"
                " synthetic) VALUES (:id, :t, :b, :pr, :c, :k, :s, :sv, :n, :a, :f, :u, :h, true)"
                " ON CONFLICT (tenant_id, content_id, kind, source_run_id) DO NOTHING"),
                {"id": uuid.uuid4(), "t": d.tid, "b": src["brand_id"], "pr": src["property_id"], "c": content_id,
                 "k": kind, "s": src["execution_id"], "sv": len(versions),
                 "n": _uuid(new_run_id) if new_run_id else None,
                 "a": _uuid(approval_id) if approval_id else None, "f": feedback, "u": p.actor_id[:200],
                 "h": bool(p.human)})
            r = conn.execute(text("SELECT * FROM content_revisions WHERE tenant_id=:t AND content_id=:c AND kind=:k"
                                  " AND source_run_id=:s"),
                             {"t": d.tid, "c": content_id, "k": kind, "s": src["execution_id"]}).mappings().one()
        return dict(r)

    def regeneration_of(self, d: _Tenant, content_id: str, versions: list[_Version]) -> dict[str, Any] | None:
        src = versions[-1].prun
        return next((rv for rv in d.revisions if rv["kind"] == "regeneration" and rv["content_id"] == content_id
                     and src is not None and str(rv["source_run_id"]) == str(src["execution_id"])), None)

    # ---- media -------------------------------------------------------------------------------------------------
    def media_asset(self, p: Principal, content_id: str, sha: str, *, tenant_id: str | None = None,
                    audit: bool = True) -> dict[str, Any]:
        """One asset of one item in the caller's scope (404 for anything else) and where its bytes may be read:
        the configured media store, else the production run's own artifact file (named by the run record in RLS
        scope; the router verifies the bytes hash to ``sha`` before serving). The files of a draft test are readable
        by the team that can open the test, never by the client; the test itself stays out of the content."""
        if not SHA.match(sha or ""):
            raise ContentError(404, "NOT_FOUND", "asset not found")
        d, cid, versions, summary = self._resolve(p, tenant_id, content_id, tests=not is_client(p))
        for i, v in enumerate(versions, 1):
            if v.prun is None:
                continue
            stages = _norm_stages(v.prun["stages"])
            state = v.prun["state"] or {}
            for a in self._files(d, v.prun, stages, state, i):
                if a["sha256"] != sha:
                    continue
                if audit:
                    self._audit(p, "platform.content.media_accessed", {"client": d.tid, "content_id": cid,
                                                                       "sha256": sha})
                files = [m.get("file") for s in stages for m in s["media"] if m.get("asset_sha256") == sha]
                files += [f.get("file") for f in ((state.get("package") or {}).get("files") or [])
                          if isinstance(f, dict) and f.get("sha256") == sha]
                name = next((f for f in files if isinstance(f, str) and SAFE_FILE.match(f)), None)
                pipeline = ((v.prun.get("objective") or {}).get("pipeline") or "")
                return {"tenant_id": d.tid, "brand_id": v.prun["brand_id"], "asset": a,
                        "run_id": str(v.prun["execution_id"]), "pipeline": pipeline if SAFE_FILE.match(pipeline)
                        else None, "file": name}
        if summary["brand_id"] is not None:  # Mission 45: a Short that was cut out of this film; a client sees an accepted one
            from brain_nexus.core.derived_versions import cut_file

            with self.db.scoped(d.tid, summary["brand_id"]) as conn:
                cut = cut_file(conn, d.tid, summary["brand_id"], cid, sha, accepted_only=is_client(p))
            if cut is not None:
                if audit:
                    self._audit(p, "platform.content.media_accessed", {"client": d.tid, "content_id": cid, "sha256": sha})
                return {"tenant_id": d.tid, "brand_id": summary["brand_id"], "asset": cut, "run_id": None, "pipeline": None, "file": None}
        raise ContentError(404, "NOT_FOUND", "asset not found")

    # ---- published library ---------------------------------------------------------------------------------------
    def published(self, p: Principal, *, tenant_id: str | None = None, limit: int = 25, offset: int = 0
                  ) -> dict[str, Any]:
        from brain_nexus.media import media_status

        lim, off = max(1, min(int(limit), MAX_LIST)), max(0, int(offset))
        verified: list[dict[str, Any]] = []
        counts = {"synthetic_deliveries": 0, "synthetic_receipts": 0, "prepared_schedules": 0, "private_uploads": 0}
        # the public cannot see a private video, unless one person recorded that it is public now and another one confirmed it
        public = " AND (receipt->>'privacy_status' IS DISTINCT FROM 'private' OR job_id = ANY(CAST(:ok AS uuid[])))"
        for tid, brand in self.scopes(p, tenant_id, all_clients=True):
            a = {"t": tid, "b": brand}
            bsql = " AND (CAST(:b AS text) IS NULL OR brand_id = :b)"
            with self.db.scoped(tid) as conn:
                private = conn.execute(text(
                    "SELECT brand_id, job_id FROM publication_jobs WHERE tenant_id=:t AND NOT synthetic AND state='PUBLISHED'"
                    " AND receipt->>'privacy_status' = 'private'" + bsql), a).all()
                shown = made_public.confirmed(conn, tid, [(x, j) for x, j in private])
                a["ok"] = sorted(shown)
                for r in conn.execute(text(
                        "SELECT job_id, brand_id, platform, account_id, platform_ref, approval_id, asset_sha256,"
                        " format, updated_at FROM publication_jobs WHERE tenant_id=:t AND state='PUBLISHED' AND NOT"
                        " synthetic AND platform_ref IS NOT NULL AND receipt IS NOT NULL" + public + bsql +
                        " ORDER BY updated_at DESC LIMIT 1000"), a).mappings():
                    verified.append({"tenant_id": tid, "job_id": str(r["job_id"]), "brand_id": r["brand_id"],
                                     "platform": r["platform"], "account_id": r["account_id"],
                                     "platform_ref": r["platform_ref"], "format": r["format"],
                                     "approval_id": str(r["approval_id"]) if r["approval_id"] else None,
                                     "asset_sha256": r["asset_sha256"], "published_at": _ts(shown.get(str(r["job_id"]), {}).get("public_at") or r["updated_at"])})
                counts["synthetic_deliveries"] += conn.execute(text(
                    "SELECT count(*) FROM publication_jobs WHERE tenant_id=:t AND synthetic AND state='PUBLISHED'" + bsql),
                    a).scalar_one()
                counts["private_uploads"] += len(private) - len(shown)
                counts["synthetic_receipts"] += conn.execute(text(
                    "SELECT count(*) FROM platform_receipts WHERE tenant_id=:t" + bsql), a).scalar_one()
                counts["prepared_schedules"] += conn.execute(text(
                    "SELECT count(*) FROM schedule_intents WHERE tenant_id=:t AND state='PREPARED'" + bsql),
                    a).scalar_one()
        self._audit(p, "platform.content.published_listed", {"client": tenant_id, "returned": len(verified)})
        verified.sort(key=lambda x: x["published_at"] or "", reverse=True)
        page = verified[off:off + lim]
        for v in page:
            with self.db.scoped(v["tenant_id"], v["brand_id"]) as conn:
                v["progress"] = progress.of_jobs(conn, v["tenant_id"], [v["job_id"]])[v["job_id"]]
                v["media_status"] = media_status.of_approval(conn, v["tenant_id"], v["brand_id"], v["approval_id"]) or \
                    media_status.of(conn, v["tenant_id"], v["brand_id"], [v["asset_sha256"]])[v["asset_sha256"]]
        return {"items": page, "total": len(verified), "limit": lim, "offset": off,
                "not_publications": counts, "live_publishing": "OFF", "explanation": LIVE_OFF,
                "rule": "only a real post is listed, with the number the platform gave it and a receipt; what is planned, prepared, "
                        "private or practice is never listed"}

    # ---- overview ------------------------------------------------------------------------------------------------
    def overview(self, p: Principal, *, tenant_id: str | None = None) -> dict[str, Any]:
        from brain_nexus.media.media_status import ORIGINS

        now = datetime.now(timezone.utc)
        week = now + timedelta(days=7)
        clients = []
        tot = {s: 0 for s in STATUSES}
        made_of: dict[str | None, int] = {}
        upcoming = 0
        pending_approvals = 0
        truncated = False
        for tid, brand in self.scopes(p, tenant_id, all_clients=True):
            with whole_client():  # Mission 45: the client's index is kept as a whole; what is shown is limited when read
                truncated = not content_index.refresh(self, tid) or truncated
            prop = None if is_platform_admin(p) else p.scope.property_id
            with self.db.scoped(tid) as conn:
                name, _ = self._names(conn, tid, brand)
                counts = {s: 0 for s in STATUSES} | content_index.counts(conn, tid, brand=brand, prop=prop)
                for k, n in content_index.origins(conn, tid, brand=brand, prop=prop).items():
                    made_of[k] = made_of.get(k, 0) + n
                upcoming += content_index.scheduled_between(conn, tid, now, week, brand=brand, prop=prop)
                pend = conn.execute(text("SELECT count(*) FROM approvals WHERE tenant_id=:t AND decision='PENDING'"
                                         " AND (CAST(:b AS text) IS NULL OR brand_id = :b)"),
                                    {"t": tid, "b": brand}).scalar_one()
            pending_approvals += pend
            for s in STATUSES:
                tot[s] += counts[s]
            clients.append({"tenant_id": tid, "name": name, "items": sum(counts.values()),
                            "awaiting_approval": counts["awaiting_approval"], "revision_required":
                            counts["revision_required"], "failed": counts["failed"], "held": counts["held"],
                            "scheduled": counts["scheduled"], "published": counts["published"],
                            "pending_approvals": int(pend)})
        self._audit(p, "platform.content.overview_viewed", {"client": tenant_id, "clients": len(clients)})
        in_flight = sum(tot[s] for s in ("researching", "planning", "generating", "rendering", "quality_review"))
        return {"items": sum(tot.values()), "in_production": in_flight,
                "by_origin": {**{o.lower(): made_of.get(o, 0) for o in ORIGINS}, "no_media": made_of.get(None, 0)},
                "status_counts": [{"status": s, "label": STATUS_LABELS[s], "count": tot[s]} for s in STATUSES],
                "scheduled_next_7_days": upcoming, "pending_approvals": pending_approvals,
                "published_verified": tot["published"],
                "clients": clients if is_platform_admin(p) else [], "truncated": truncated,
                "performance": {"reported": False, "views": None, "engagement_rate": None,
                                "reason": "no verified platform analytics exist: live publishing and analytics are "
                                          "OFF"},
                "live_publishing": "OFF", "synthetic": True,
                "generated_at": format_utc(now)}


__all__ = ["CONTENT_ID", "SCHEMA_REVISION", "STATUSES", "STATUS_LABELS", "ContentCenter", "ContentError", "Facts",
           "derive"]

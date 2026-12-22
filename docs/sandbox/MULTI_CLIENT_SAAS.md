# Multi-client SaaS, Automation Studio and scheduling (Mission 37, sandbox, pre-T00)

**Status: PROPOSED beyond RC4.** Implemented and tested in the sandbox only. It is not client-approved scope and not gate evidence. Every item needs a named independent reviewer. Paid execution, live publishing, production schedules and commercial activation stay **OFF**. The database pins them: changing them needs a reviewed migration plus T19 → T47 → T50 → T51.

## Hierarchy and data model (migration `0023_multi_client`)

The hierarchy runs: Platform → client organization (`tenants`) → brands → properties → social accounts (`social_accounts`) → automations (`automations`, `automation_versions`, `automation_schedules`, `automation_runs`) → content (production runs, i.e. Central Brain executions) and analytics.

| Table | Purpose | Notable pins / guards |
|---|---|---|
| `tenants` (+cols) | Client lifecycle: `onboarding`, `active`, `suspended`, `archived`. Also holds plan, settings and version. | `paid_execution_enabled` and `publishing_enabled` are always false (CHECK). Archived is terminal (trigger). SELECT-only platform policy. |
| `tenant_lifecycle_events` | Every status change: who, why, from, to, plus reconciliation detail | Append-only |
| `brands` (+cols) | Brand status, settings and version | INSERT/UPDATE are granted on named columns only |
| `social_accounts` | Account registry for all platforms | `live_enabled` is always false. `credential_ref` must be a `vault://` reference. Each platform handle is unique per client. |
| `subscription_plans` | Plan catalogue: entitlements and limits | `price_status` is always `PENDING_OWNER`, and there is no price column. Only a platform-admin transaction can write here. |
| `client_entitlements` | Per-client plan, credit allocation, spend limit, maximum brands/accounts/automations, concurrent-run cap | Versioned |
| `automations` / `automation_versions` | Typed, versioned DAG definitions | A version's content never changes. The approver must be a different actor from the author (CHECK). Approved versions can only be superseded. `production_enabled` is always false. |
| `automation_schedules` | Daily, weekly and interval schedules per account, using IANA time zones and a missed-run policy | `production_enabled` is always false |
| `automation_runs` | One row per execution | `UNIQUE (tenant, idempotency_key)`. `synthetic` is always true. |

Every tenant-owned table has forced RLS with the tenant predicate.

## Authority (deterministic, `core/clients.py`)

- **Platform admin** (`platform_admin`):
  - Must be a human, internal principal.
  - Needs a tenant-wide membership in the operator tenant `BN_PLATFORM_OPERATOR_TENANT` (default `platform-operator`).
  - On OIDC sessions it needs MFA on every request (`DEFAULT_PRIVILEGED_ROLES`).
  - Can create clients, change their lifecycle, plans and limits, and read cross-client aggregates.
  - Gets **no RLS bypass**. Listing uses the SELECT-only `tenants_platform_read` policy, and every per-client number is read inside that client's own RLS scope.
  - Each action is audited in the operator chain **and** in the client's chain, in the same transaction.
- **Client admin** (`tenant_admin`, tenant-wide, human): manages its own client's settings and brands. Only a platform admin can change the plan.
- **Accounts**: managed by a human `tenant_admin` or a brand `publisher`. Machine and client principals are refused.
- **Automations**:
  - Authors are `tenant_admin`, `brand_editor` or `publisher`.
  - The approver of a version must be a **different** human `sandbox_approver` or `tenant_admin`.
  - Execution requires a **brand-scoped** principal (`BRAND_SCOPED_PRINCIPAL_REQUIRED`), because brand memory and the production stages accept only one.
  - The scheduler tick is run by the brand's non-human `automation_runner` workload identity (or a human tenant admin). A platform admin never executes inside a client.
- **Client viewers** (`client_viewer`): read-only access to their own client profile, brands, accounts, automation history and usage. Supplier costs are hidden from them.

## Lifecycle and suspension

The allowed transitions are:
- `onboarding` → `active`, `suspended` or `archived`
- `active` → `suspended`
- `suspended` → `active` or `archived`
- `archived` is terminal

What suspension does:
- Queued automation runs are cancelled with code `CLIENT_SUSPENDED`.
- Runs already in flight are reported for reconciliation.
- Everything that would start new work is refused: scheduler ticks, manual and test runs, production runs, content requests, and adding accounts.
- History stays readable.
- Other clients are not affected (this is tested).

Archiving requires that no run is still in flight (`RUNS_IN_FLIGHT`). It also archives the client's schedules.

## Automation Studio (`workflows/automation/definition.py`)

**Node catalogue.** The catalogue is closed. It contains:
- triggers: schedule, manual, approved event
- research and opportunity scoring
- Central Brain
- script, image and voice generation
- the HeyGen presenter
- media rendering and subtitles
- financial claim validation, quality assurance and human approval
- scheduling preparation and authorized publication (held)
- analytics and optimization proposals

Each node's configuration is strict (`extra=forbid`). No node can run code or fetch an arbitrary URL.

**Validation rejects:**
- unknown node types
- duplicate node IDs or edges
- dangling or incompatible connections (each node declares which nodes it `accepts` from)
- cycles
- anything other than exactly one trigger
- unreachable nodes
- providers not authorized for the client, or a provider used for the wrong operation
- unknown or ineligible accounts
- budgets above the client's spending limit
- node ceilings above the automation budget
- any generation or media output that does not reach a human approval
- any path into scheduling or publication that skips claim validation, QA or approval (`MANDATORY_CONTROL_MISSING` / `CONTROL_BYPASSED`)

**Compilation** maps a valid definition onto the existing production-run pipeline: W06 WhatsApp, W09 Shorts, W08 long-form (with presenter) and W10 static/carousel, all in `ai_mode=mock`. Publication compiles to `PREPARED_HELD`.

**Cost preview** is the sum of the configured per-node ceilings. It is labelled `CONFIGURED_CEILING_NOT_A_PRICE`. If any node prefers a real provider, the preview also returns a `REAL_PROVIDER_HELD` warning.

**Templates:** `whatsapp_educational`, `youtube_short`, `youtube_longform_presenter`, `static_graphic`, `carousel`.

**Version flow:** DRAFT → VALIDATED → APPROVED (by an independent approver; the version is re-validated at approval time) → SUPERSEDED.

## Scheduling (`workflows/automation/schedule.py`, `store.tick`)

**Schedule kinds:**
- `daily`: a list of `times`
- `weekly`: `weekdays` plus `times`
- `interval`: an approved `every_minutes` value (60–1440) plus an anchor time

**Daylight saving:**
- A local time that does not exist (spring-forward gap) runs at the first valid instant after the gap.
- A local time that occurs twice (fall-back overlap) runs once, at its first occurrence.
- All slots are stored in UTC.

**Missed runs:**
- `skip` runs a slot only if the scheduler reaches it within 15 minutes of the slot time.
- `run_once` runs the most recent missed slot once; it never bursts.
- Resuming a paused schedule never back-fills the paused period.

**Duplicate prevention:** each run's key is `sched:<schedule_id>:<UTC slot>` (UNIQUE). Due schedules are read with `FOR UPDATE SKIP LOCKED`, and every guard runs under a per-client row lock. Concurrent ticks therefore cannot run the same slot twice, and cannot overshoot the client's concurrency cap or budget.

**Guards checked on every run:**
- client status
- brand is `active`
- account is eligible
- automation is active and has an approved version (manual and scheduled runs); a test run needs a validated version
- the run's ceiling, plus the month-to-date ceilings, fits within the account budget (`ACCOUNT_BUDGET_EXCEEDED`) and the client spending limit (`CLIENT_SPEND_LIMIT_EXCEEDED`)
- concurrency (`CONCURRENCY_LIMIT`)

**Fairness:**
- Across clients: each client has its own concurrency cap.
- Within a client: queued runs are taken round-robin across automations.
- Retries are capped at 3 attempts; after that the run is escalated to a human (`RETRY_EXHAUSTED`).

**Temporal driver (Mission 38 lane A):** every schedule now has its own Temporal Schedule (`bn-auto-<tenant>-<schedule>`), fired on the core worker under a worker-only `automation_runner` identity, sharing the tick's guards and idempotency key. Design, identity model, enforcement, escalation and limitations: `docs/sandbox/AUTOMATION_SCHEDULER.md`. The API tick remains as a server-side fallback. Production schedules stay disabled.

## Knowledge base (`memory/knowledge_router.py`)

- `POST /sandbox/v1/knowledge/documents` runs `MemoryIntelligence.ingest`. Chunks written by a human start in PENDING.
- `POST /sandbox/v1/knowledge/chunks/{id}/review` records an independent human review. Self-review is refused.
- `POST /sandbox/v1/knowledge/items` lets a human `brand_editor` add a trusted brand item (guideline, tone, audience or knowledge).
- `GET /sandbox/v1/knowledge` lists items and chunks for the caller's brand.

The knowledge base is per brand: forced brand RLS plus `authorize_brand`. Tests show a newly onboarded client reaching the independent approval gate only after its knowledge has been approved.

## Commercial summaries (`GET /sandbox/v1/clients/{tenant_id}/usage?month=YYYY-MM`)

- Spending is summarised per client, brand, account and automation. The figures are the reserved ceilings of runs (estimates, not prices).
- The actual cost the gateway recorded is shown as `None` (not reported) when no real cost exists, never as 0.
- Credit wallets are included.
- Budget alerts are raised at 50 %, 80 % and 100 % of the spending limit.
- Supplier (provider) costs are returned only to platform admins and the internal roles `tenant_admin`, `billing_approver` and `account_owner`.
- Prices are `PENDING_OWNER`, and no payment exists.

## API

- `/sandbox/v1/platform/*`: overview, clients, client status, limits, plans
- `/sandbox/v1/clients/{tenant_id}`: profile, lifecycle, brands, usage
- `/sandbox/v1/accounts`
- `/sandbox/v1/knowledge`
- `/sandbox/v1/automations`: templates, catalog, validate, CRUD, versions, approve, status, clone, schedules, runs, cancel, retry, scheduler tick

The contracts are in `packages/contracts/openapi.json`.

## Tests

- `test_m37_multiclient.py` (DB): creates three synthetic clients through the API, each with two brands and three or more accounts. It runs independent schedules and ticks through the production pipeline, and covers the suspension drill, isolation, approval separation, budgets, concurrency, cancel/retry, the DB pins, both audit chains, and usage.
- `test_m37_knowledge.py` (DB): the knowledge-base flow, ending with a scheduled run reaching `awaiting_approval`.
- `test_m37_schedule_unit.py` (pure): schedule kinds, daylight saving, missed-run policies and validation.

## Mission 38 lane E: client maturity (migration `0027_client_maturity`, PROPOSED beyond RC4)

AI-run sandbox work, pre-T00. Not gate evidence. Each item needs a named independent reviewer. The migration is chained to `0023_multi_client` in the lane and is re-chained centrally.

### Data (forced RLS with the tenant predicate; no cross-tenant policy added)

| Table / change | Purpose | Guards |
|---|---|---|
| `client_team_members` | Client team roster: `(tenant, actor_id)` → display name, roles, optional brand, `active`/`disabled`, version | Roles CHECK-pinned to the closed allowlist; `client_viewer` alone; `tenant_admin` tenant-wide and never with an approval power; identity immutable; version +1 per change (trigger) |
| `client_notifications` | In-app notification records (no email, SMS or push) | Content immutable; `read_at`/`read_by` set once; no DELETE/TRUNCATE; `UNIQUE (tenant, dedup_key)` |
| `social_accounts.status` | Gains `suspended` | Downgrade turns `suspended` into `disabled` before restoring the old CHECK |
| Trigger `automation_runs_notify` | Notifies run `failed` / `held`, and budget alerts when month-to-date reserved ceilings reach 80 % / 100 % of the spending limit | Runs as the invoking role under RLS (no SECURITY DEFINER); deduplicated per run+status and per month+threshold |

### Team roster and authorization

The roster is separate from `tenant_memberships`. A membership is bound to an IdP identity (issuer + subject), keeps its roles immutable and can only be changed by an MFA-proven OIDC `tenant_admin` session. The dashboard manages people by actor id. So the roster can only **narrow**: `core.team.overlay` runs on every OIDC-session request (`SandboxService.principal`).
- A `disabled` row is refused (`TEAM_MEMBER_DISABLED`).
- Effective roles are session roles AND roster roles; if nothing is left the request is refused (`TEAM_ROLES_EXCLUDED`).
- A roster brand pins a tenant-wide session to that brand; a session for another brand is refused (`TEAM_SCOPE_MISMATCH`).
- No row leaves the session unchanged, unless the client setting `team_roster_required` is true (`TEAM_MEMBER_REQUIRED`).
- Dev bearer tokens (development/test only) are not overlaid.

Write rules: human tenant-wide `tenant_admin` of the client, or a platform admin. Roles must come from `tenant_admin, brand_editor, publisher, sandbox_reviewer, sandbox_approver, billing_approver, viewer, client_viewer` (`ROLE_NOT_ALLOWED` otherwise); `platform_admin`, `agent` and `automation_runner` are never assignable, and `tenant_admin` is never combined with `sandbox_approver` or `billing_approver`. No self-escalation (`SELF_ESCALATION`): a caller may only remove roles from, narrow or disable its own row. The last active `tenant_admin` of a roster cannot be removed, demoted or disabled (`LAST_ADMIN`), not even by a platform admin. A suspended client may narrow or disable members but not add, widen or re-enable them (`CLIENT_SUSPENDED`). An archived client refuses every change.

### Notifications

`core.notifications.notify(conn, tenant, kind, severity, title, detail="", subject_type=None, subject_id=None, brand_id=None, *, dedup_key=None) -> str | None`. The transaction must already carry the same tenant claim, otherwise `NotificationError` is raised (fail closed). Title and detail are redacted for credential-like text. Emitters: client suspended / reactivated / activated / archived (`ClientStore.transition`), every account status change (`AccountStore.transition`), run failed / held and budget thresholds (DB trigger). Lane A calls `notify()` for schedule escalations. Read state is per client organization, not per user.

Lane A integration: `core.notifications.escalation_hook(conn, tenant_id, brand_id, schedule_id, detail)` matches lane A's `ESCALATION_HOOKS` call (`hook(conn, tid, brand_id, schedule_id, detail)`) and writes one critical `schedule.escalated` notification per escalation (deduplicated by schedule + last run). `register_escalation_hook()` appends it once, and is called when the API routers are built. The scheduler worker process must call it too (central, at merge). Cascades that change schedules outside the automation store call `core.schedule_sync.sync_after_cascade` **after commit**: account suspend/disable/archive, brand pause/archive, and every client transition (all of the client's schedules). It calls lane A's `AutomationStore._sync` when present, skips when absent, and logs a failure without ever raising. Fire-time guards and `reconcile` repair any drift.

### API (all under `/sandbox/v1/clients/{tenant_id}`; human principals; brand-scoped principals see only their brand plus client-wide rows)

| Route | Who |
|---|---|
| `GET /team` → `{items: TeamMember[], total}` | any human of the client (client viewers too) |
| `POST /team` → 201 `TeamMember` · `PATCH /team/{actor_id}` | `tenant_admin` / platform admin |
| `GET /notifications?limit&offset&unread` · `POST /notifications/{id}/read` | read: any human of the client; mark read: internal humans only (client viewers never write) |
| `GET /audit?limit&offset&action` (exact event type, or a prefix ending in `.`) | any human of the client; from the client's own HMAC chain; no payload details |
| `GET /media?brand_id&kind&limit&offset` (`kind`: image, video, audio, subtitle, document) | any human of the client; metadata only |
| `GET /analytics?month=YYYY-MM` | any human of the client |
| `GET /brands/{brand_id}/policies` (effective approval policy, language, tone, timezone with their source) | any human of the client |

Analytics "held" counts `held` plus `awaiting_approval` runs. `content_packages` counts runs that produced a production run. A field is `null` when its source table holds no row for that brand and month: it is never 0.

### Dashboard lifecycle audit (create organization → monitor results)

| Step | State after Mission 38 lane E | Gap |
|---|---|---|
| Create organization | Platform admin API (M37) | — |
| Add brand | M37; brand settings validated (M38: `approval_policy`, `language`, `tone`, `timezone`, `audience`, `brand_voice`, `content_pillars`; `""` clears) | — |
| Configure knowledge and policies | Knowledge API (M37); effective brand policies endpoint (M38) | `dual_independent` approval policy is **recorded, not enforced** by the approval gates. Not verified that Central Brain prompts consume brand tone/language. |
| Add social accounts | Multiple accounts per brand (tested); temporary account suspension with resume (M38) | Real OAuth / WhatsApp connection stays disabled (governance). Schedules paused by a suspension are not resumed automatically. |
| Assign users | Team roster + session overlay (M38) | The roster is not identity provisioning: a real login still needs an IdP membership granted through `/sandbox/v1/admin/memberships` (MFA session). No invitation flow, no email. |
| Configure automation / set synthetic schedule | M37 | Temporal Schedule driver: lane A |
| Generate content | Production pipeline in mock mode | Real providers held by activation gates |
| Review content | Existing approval routes; `approvals_pending` in analytics | No client-scoped review endpoint under `/clients/{tenant_id}` |
| Monitor results | Notifications, audit history, media library, analytics (M38) | Media `run_id` is always `null`: no stored link between media assets and automation runs. Assets only in the file store show the meta-file time as `created_at` (local) or `null` (S3). No real platform analytics (publishing OFF). Read state is per client, not per user. |

Tests: `test_m38_client_maturity.py` (DB).

## Known limitations

- The Temporal Schedule driver is implemented in the sandbox (Mission 38 lane A); see `AUTOMATION_SCHEDULER.md` for its limitations.
- Real provider execution is held by the existing activation gates.
- WhatsApp connection is limited to the manual-administrator synthetic path.
- YouTube OAuth exchange stays disabled.
- Disabled platforms (Instagram, Facebook, X, Telegram, google_seo) and the website can only be recorded as `disabled`.
- Plan prices, payments and invoicing are not implemented, and that is intended: they are pending the owner and the commercial gates.

# BRAIN NEXUS — rules for every AI coding agent

Release **5.0.2-RC4** (frozen engineering reference) · Engineering **GO** · Production **HOLD** · Live/paid **OFF**.
Read `CURRENT_STATUS.md` and `TASK_QUEUE.md` first in every session. Details live in `docs/`; keep this file short.

## Sources of truth (precedence, highest first)
1. `reference/current_handoff/` status + scope records (only distribution/device/client-planning wording).
2. `reference/frozen_rc4/RC4_CORRECTIVE_OVERLAY/` (closeout, gate status, requirements index).
3. `reference/frozen_rc4/RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/TEAM_REQUIREMENTS_TREE_RC3.json` — all 627 requirements and embedded registries.
4. `…/V501_LOCKED_BASELINE/` V5.0.1 files (`executionV501.json`, `buildTicketsV501.json`, `contracts/openapi-v501.json`, `AI_CODING_AGENT_PROMPTS_V501.md`, `MASTER_PRD_V501.md`).
Older editions are history. **Never edit anything under `reference/` or the ZIPs.** Machine views: `docs/h0/*.json|csv`.

## Hard prohibitions
- No real provider/API call, paid usage, trial activation, purchase, server provisioning, or external publication. Real adapters ship disabled.
- No secrets, tokens, account IDs or client data in Git, logs, tests or docs. Use `.env` (ignored) + vault references.
- Never mark synthetic/mock output as real evidence; synthetic receipts carry `"synthetic": true` and cannot satisfy a gate.
- Never invent requirement/task/ticket IDs, commands, owners, approvals, timestamps or test results. Unknown → `PENDING`/`HELD`.
- Do not modify tests to hide failures. Do not push, force-push, merge to protected branches or create remotes without human approval.
- Do not add dependencies without a reason tied to a requirement; pin exact versions.
- AI review never replaces the required independent human review.

## Architecture rules (see `ARCHITECTURE.md`, `DECISIONS.md`)
- Modular monolith; Bible T02 modules: `core agents prompt_registry workflows memory connectors media publishing analytics web infra tests config`.
- Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2 + Alembic, PostgreSQL 16 + pgvector with **forced RLS**.
- **Temporal is the sole durable scheduler/state authority.** LangGraph only for bounded graphs *inside* an activity. No Celery.
- Worker queues: core (`proto-core`) + its `-scheduler` queue for schedule fires (own slots, never shares the pipeline's) + media (`proto-media`). A blocking activity must never wait on work that needs its own slot pool.
- Deterministic code (never an LLM) decides: authN/authZ, tenant/brand scope, cost reservation, idempotency, approvals, publish authorization.
- Agents are registry data (65 roles, 185 capabilities) run by one shared engine; each keeps its identity, tool allowlist and acceptance tests.
- Every event uses the K01 canonical envelope (tenant_id, property_id, task_id, correlation_id, idempotency_key …).
- Per-brand memory by default; cross-brand sharing disabled; untrusted input quarantined.
- One publisher per physical account through the sole delivery gateway; disabled platforms must provably deny.

## Repository layout (sandbox branch `integration/monorepo-sandbox`)
`apps/backend` (agents/Central Brain stay here) · `apps/frontend` · `packages/contracts/openapi.json` (single API contract; regenerate, never hand-edit) · `packages/schemas` · `infra/compose` · root `./dev.sh`. Backend tests drop their DB: run them only via `./dev.sh test backend` (throwaway Postgres).

## Workflow
- Branch `feat/<TASK-ID>-<slug>` in its own worktree; one agent per worktree; never edit files owned by another active task.
- Change shared contracts only in a dedicated PR reviewed by L00.
- Commit messages reference task/ticket IDs. PR body: requirements covered, files, decisions, test output, security notes, limitations, rollback, required reviewer.

## Definition of Done (per task)
Code + mapped requirement IDs + passing unit/contract/negative/isolation tests + docs + evidence file + rollback steps + **named independent reviewer sign-off**. Status values: NOT_STARTED, IN_PROGRESS, IMPLEMENTED, TESTED, REVIEW_PENDING, VERIFIED, BLOCKED, HELD, DEFERRED. VERIFIED requires independent evidence. Update `CURRENT_STATUS.md`, `TASK_QUEUE.md` and `docs/h0/TASK_ALLOCATION.csv` when status changes.

## Must-test invariants
Disabled platforms cannot publish · cross-brand memory access denied · unauthorized actor denied · unapproved paid call denied · unapproved production action denied · duplicate execution never double-publishes · synthetic evidence rejected by gates · failed tasks recover per contract.

## Standing directive (owner, Mission 37, 2026-12-22)
RC4 is the **mandatory minimum**, not the ceiling. Implement every applicable RC4 requirement, then improve beyond it.
- Complete RC4 traceability (`docs/sandbox/TRACEABILITY_MATRIX.*`); classify every item honestly (implemented+tested, partial, mock-only, not live-validated, missing, disabled by scope, externally blocked, governance-blocked, proposed beyond RC4).
- Functional implementation, not placeholders; every UI action is backed by a validated backend path.
- Multi-client SaaS: Platform → Client org (tenant) → Brands → Properties → Social accounts → Automations → Content/analytics; onboard clients without code or SQL.
- Professional UX, intelligent automation, content quality, security, reliability, cost optimization, continuous improvement.
- Accurate reporting: never fabricate implementation, metrics or test evidence; missing data is "not reported", never zero.
- Beyond-RC4 work is labelled **PROPOSED** and never misrepresented as client-approved scope. Governance gates above still apply.
- Never put confidential specification text in the repository; reference it by path/ID only.

## Operator-approved product requirements (Mission 41, 2026-12-24; beyond RC4)
Authoritative list: `docs/sandbox/PRODUCT_REQUIREMENTS_OPERATOR.md` (OP-01…OP-17). RC4 stays the minimum and its gates
still apply; these items are operator-approved enhancements, labelled as such and never presented as RC4 requirements.
- Separate **Super Admin** and **Client** dashboards; isolation enforced server-side (API, RLS, object ownership, media
  delivery), never by frontend filtering. Content Command Center with full lifecycle in both.
- Category intelligence (Industry → Category → Subcategory → Niche, dynamic), permitted historical + continuous data
  acquisition, Creative DNA, three knowledge levels (shared approved / private client / brand memory), Central Brain
  must use collected knowledge and record which references it used.
- **Cloudinary** is the primary managed media store/delivery (PostgreSQL stays authoritative for ownership/metadata);
  private/authenticated delivery, short-lived authorized access, never persist expiring URLs as asset identity.
- Real OpenAI/ElevenLabs/HeyGen content only through the provider gateway and the guarded activation records;
  credentials in `.env` authorize nothing. External uploads, real data collection and publishing need explicit
  authorization. Learning is RAG/memory/proposal based with human-approved promotion; no automatic fine-tuning.

## Production gate
T19 staging → T47 independent gate → T50 named human GO → T51 single exact canary; T48 later. No deadline overrides this.

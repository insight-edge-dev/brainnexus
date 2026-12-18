# Central Brain V1 — sandbox implementation notes

Status: **sandbox prototype, pre-T00** (ADR-0021). This is not task completion and not gate evidence. Every
formal task stays `NOT_STARTED` in `docs/h0/TASK_ALLOCATION.csv` until T00 is signed. All tests below were
run by an AI agent; an independent human reviewer is still required.

Commits on `integration/monorepo-sandbox` (local only; nothing pushed, B-02): `1eaa397` core · `f8238a1`
API + Content Studio · `08ccb10` T22 watchdog foundation + cancel fix · `c2d11f6` brand-memory repeat check.

## What it does

An objective such as *"Create educational WhatsApp content explaining basic risk management in forex
trading"* goes through these steps:

1. **Intent** (`agents/central_brain/intent.py`). Input is sanitized and HTML, zero-width and control
   characters are stripped. Instruction-like text is kept as data and flagged. Classification uses
   deterministic rules (`deterministic_rules_v1`, `llm_reasoning: false`): finance terms → REGULATED;
   signals/guarantees/promotions → PROHIBITED (denied before any step).
2. **Context** (`context.py`). Scope is checked first. Then items are assembled, each with source, trust
   and status: tenant, brand, property, channel, brand guidelines, audience, topic knowledge, content
   history, constraints and capabilities. Items the system does not have are marked **MISSING**
   (audience, market research) and never invented. Untrusted retrieved text is quarantined.
3. **Plan and route** (`planner.py`). Rules select spec workflow **W12** (educational + WhatsApp).
   Receivers come from the workflow steps plus role mapping, never from a model (ADR-0005). Each step
   carries an explanation and rejected candidates. Publishing (A29) is `BLOCKED_BY_POLICY` and community
   (A32) is `NOT_REACHED`. Approval level: `L4_qualified_human` for regulated content (ADR-0020).
   `validate_plan` checks cycles, bounds, tools, mock-only spend, the registry hash and the plan digest.
4. **Execute** (`engine.py`, `skills.py`). One shared engine runs the executable pairs
   A14/C018 → A15/C096 → A28/C036 → A43/C034. For each step it authorizes the step, checks the tool
   allowlist and validates the input. It reserves spend through the zero-spend gateway (idempotent per
   step), runs the handler (LangGraph only inside A15), revalidates the output and adds a synthetic
   evidence receipt and a handoff.
5. **Finalize** (`service.py`). The adapted text must match the reviewed hash. The approval is created
   with the creator ≠ reviewer rule. The draft is stored as **quarantined** content history, and a
   near-duplicate of prior brand content becomes an advisory finding. The execution stops at
   `AWAITING_APPROVAL`. Nothing is ever approved or published automatically.
6. **Durability** (`workflows/central_brain.py`). `CentralBrainWorkflow` on Temporal (the sole durable
   authority) gives per-step retry policies, timeouts and cancellation. The PostgreSQL projection
   (`brain_executions`, append-only `brain_execution_events`, HMAC-chained audit) is the queryable view
   (ADR-0026).
7. **Human decision** feeds brand memory as feedback that supersedes the content item.

## Honest agent status (registry snapshot `prompt_registry/data/registry_snapshot.json`)

| Level | Count | Meaning |
|---|---|---|
| Registered (spec) | 65 roles · 185 capabilities · 34 workflows · 504 mappings | loaded from the pinned RC3 tree; structural fields only |
| Implemented | 4 roles / 4 capabilities | A14 C018, A15 C096, A28 C036, A43 C034 |
| Tested | 4 | unit + integration tests per pair |
| Executable | 4 | also authorized by `SANDBOX_EXECUTION_POLICY` |

The other 61 roles are `REGISTERED` and cannot run: the engine denies them (`registry.not_implemented`).
No empty stubs were created to inflate the count.

## Interfaces

- API (sandbox, Bearer + `Idempotency-Key`):
  - `GET /sandbox/v1/brain/registry`
  - `POST /sandbox/v1/brain/executions` (202 new · 200 replay · 409 key reuse with a different body · 403 scope)
  - `GET /sandbox/v1/brain/executions[/{id}]` (tenant/brand isolated)
- Content Studio: the "Execution engine" selector. `sandbox_workflow` stays the default and
  `central_brain` is opt-in. Approvals of `brain:*` items are recorded as brand-memory feedback.
- Seed: `./dev.sh sandbox init` idempotently adds the synthetic knowledge pack for `brand-synthetic-a`.
  Its provenance says synthetic and not independently verified.

## Verified on 2026-12-18 (AI-run; laptop)

`./dev.sh test backend` **321 passed** · `./dev.sh test contracts` ok×3 · `./dev.sh test frontend`
tsc + eslint + build + offline Playwright **40/40** · `./dev.sh test integration` **12/12** (includes
the Studio Central Brain path on `bn_sandbox_dev`) · `./dev.sh health` 6/6 OK. The live API run of the
example objective reached `AWAITING_APPROVAL` with the 4 steps above and an L4 approval.

## Limitations (deliberate)

- Routing and drafting are deterministic templates over approved brand knowledge. This is **not**
  LLM reasoning and should not be described as such. The provider gateway is mock-only (₹0 cap).
- Only educational WhatsApp text is supported. YouTube and other intents are refused or held with a reason.
- Claim typing is conservative: every factual sentence needs brand-knowledge support or it is flagged.
  No external market research is fetched (MISSING by design).
- The repetition check is lexical (Jaccard ≥ 0.8), not semantic.
- Formal T03/T05/T06 items such as the context passport, worker lease and registry-driven prompts are
  only partly covered. See the task packs in `docs/tasks/`.

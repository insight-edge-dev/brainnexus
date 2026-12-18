# Central Brain V1 — sandbox implementation notes

Status: **sandbox prototype, pre-T00** (ADR-0021). This is not task completion and not gate evidence. Every
formal task stays `NOT_STARTED` in `docs/h0/TASK_ALLOCATION.csv` until T00 is signed. All tests below were
run by an AI agent; an independent human reviewer is still required.

Commits on `integration/monorepo-sandbox` (local only; nothing pushed, B-02): `1eaa397` core · `f8238a1`
API + Content Studio · `08ccb10` T22 watchdog foundation + cancel fix · `c2d11f6` brand-memory repeat check ·
W09 YouTube Shorts (2026-12-19, see §W09 below).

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
3. **Plan and route** (`planner.py`). Rules select spec workflow **W12** (educational + WhatsApp) or
   **W09** (educational + YouTube → vertical Short; see §W09).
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
| Implemented | 9 roles / 11 capabilities | W12: A14 C018, A15 C096, A28 C036, A43 C034 · W09: A15 C021, A18 C022, A19 C051, A21 C031, A20 C056, A28 C027, A22 C039 |
| Tested | 9 / 11 | unit + integration tests per pair |
| Executable | 9 / 11 | also authorized by `SANDBOX_EXECUTION_POLICY`; each pair only in the workflow its implementation declares |

The other 56 roles are `REGISTERED` and cannot run: the engine denies them (`registry.not_implemented`).
No empty stubs were created to inflate the count.

## W09 YouTube Shorts (2026-12-19)

`agents/central_brain/skills_video.py`, 7 deterministic handlers in the spec's W09 order. They produce
**specifications and manifests, not media**. No video, speech or image is rendered, synthesized or
fetched, because no such adapter is authorized. Every artifact is hashed and marked
`synthetic` / `rendered: false`.

| Step | Pair | Output | Checks (failing → HELD) |
|---|---|---|---|
| 1 | A15 C021 Script narrative | hook, one beat per approved knowledge point, closing, finance disclosure; timed by narration *and* caption reading pace | fits duration, every beat sourced, not bait |
| 2 | A18 C022 Storyboard | shot per beat, on-screen text boxes inside the safe area of `sandbox.youtube_shorts.v1` | safe zone, contiguous timeline, destination-specific profile |
| 3 | A19 C051 Shorts cut | render **manifest** (`MANIFEST_ONLY`, mock render queue) | duration, aspect, codec profile, pacing |
| 4 | A21 C031 Caption QA | timed cues + SRT | ≤ 42 chars/line, ≤ 2 lines, ≤ 17 chars/s, no overlap |
| 5 | A20 C056 Cover variants | 3 controlled headline variants, spec of the selected one | no clipped text, no bait/misleading wording |
| 6 | A28 C027 Metadata | publish **candidate**: title, description, ≤ 3 hashtags taken from the topic, hashes of all 4 assets in the payload | length, relevance, disclosure, no links, assets complete |
| 7 | A22 C039 Creative QA | claim ledger + content policy on the narrative; any upstream failed check is a CRITICAL defect | defects → BLOCKED; else HOLD_FOR_HUMAN_APPROVAL of the exact payload hash |

Planner: 7 steps × 3 attempts × 20 s would exceed the 300 s cap. The planner now shrinks per-step
timeouts to fit (14 s here) and never raises the total; below 5 s it HOLDs (`PLAN_BUDGET`). Routing and
`authorize_step` now also require the implementation to be **declared for the workflow**. Tests caught
this: before the fix, W12 borrowed the W09-only C027. The profile and caption rules are sandbox
configuration, not platform facts. Check them against the platform's published rules before any real
render. Studio: choose a YouTube channel plus the Central Brain engine. The result shows the
short-video package and the SRT.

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

## Verified on 2026-12-19 (AI-run; laptop; W09)

`./dev.sh test backend` **344 passed** · contracts ok×3 · frontend offline Playwright **40/40** (tsc, eslint, build)
· `./dev.sh test integration` **13/13**. This includes the live Studio W09 run on `bn_sandbox_dev`, which ended
at a pending approval. `./dev.sh health` 6/6 · watchdog 0 open incidents · audit chain valid (134 rows).

## Limitations (deliberate)

- Routing and drafting are deterministic templates over approved brand knowledge. This is **not**
  LLM reasoning and should not be described as such. The provider gateway is mock-only (₹0 cap).
- Supported: educational WhatsApp text (W12) and educational YouTube Shorts as a planned package (W09).
  Long-form YouTube, other platforms and other intents are refused or held with a reason. W09 renders nothing.
- Claim typing is conservative: every factual sentence needs brand-knowledge support or it is flagged.
  No external market research is fetched (MISSING by design).
- The repetition check is lexical (Jaccard ≥ 0.8), not semantic.
- Formal T03/T05/T06 items such as the context passport, worker lease and registry-driven prompts are
  only partly covered. See the task packs in `docs/tasks/`.

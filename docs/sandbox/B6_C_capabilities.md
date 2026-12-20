# Batch 6 lane C: capability coverage (sandbox, pre-T00)

AI-run, not gate evidence. Production HOLD, live publishing OFF, paid execution OFF, real spend cap 0.

## What was added

There are four new executable (role, capability) pairs. Each is a **format variant** of an existing, pinned W02/W03 step, in `agents/central_brain/skills_b6c_research.py`:

- It consumes the same typed input as the step's default capability.
- It runs the default handler first, so every gate of the default capability still applies.
- It returns the same sealed, hash-chained output type, so the step input builder and the finalizer are unchanged.

| Role | Capability | Workflow / step | Format that selects it | Requirement row |
|---|---|---|---|---|
| A05 | C003 Weekly trend synthesis | W02 step 6 | `weekly_trend_synthesis` | CA44-C003 |
| A05 | C004 Monthly theme synthesis | W02 step 6 | `monthly_theme_synthesis` | CA44-C004 |
| A06 | C006 Emerging signals | W03 step 1 | `emerging_signals` | CA44-C006 |
| A11 | C007 Predictive hypotheses | W03 step 4 | `predictive_hypotheses` | CA44-C007 |

### Follow-up (same lane): editorial format variants, in `agents/central_brain/skills_b6c_editorial.py`

| Role | Capability | Workflow / step (platform) | Format | Default kept | Requirement row |
|---|---|---|---|---|---|
| A15 | C020 Opening hook | W12 step 2 (whatsapp) | `opening_hook` | C096 | CA44-C020 |
| A17 | C078 Glossary/tools/research page | W11 step 1 (article) | `glossary` | C014 | CA44-C078 |

- **C020:** runs C096 unchanged (bounded LangGraph, typed model task with deterministic fallback, approved knowledge only), then opens the copy with the shortest evidence-linked point instead of the generic intro. It adds no new claim, CTA or bait. C036 (length, structure, disclaimer) and C034 (independent review) still run on the result.
- **C078:** runs C014 unchanged, with every gate kept. When no sections are requested, the outline becomes one alphabetical entry per approved term, each defined only by its item. A HOLD, or a requested outline, is returned exactly as C014 made it. Website publishing stays disabled.
- **Inputs (`service.py` block):** a variant gets exactly the inputs of its default capability (`planner.VARIANT_DEFAULTS`). The builders see the default ID in its place, so author lookups keep working.
- **Routing:** W11 step 1 is now pinned to C014, which is today's selection. Without the pin, C078's Google / Search platform would outrank C014.
- **Not reachable:**
  - C020 in W06: W06 entries come from calendar formats (`text_post`, ...).
  - C020 on YouTube: W12 is WhatsApp only.

Only the workflows that were tested are declared. A11 C007 is also mapped to W05 and W18, but neither is declared. The requirement status stays `NOT_STARTED` / `PENDING_PRIVATE` in docs/h0: this is sandbox work only.

## Rules enforced (tests in `tests/test_cb_b6c_research.py`)

### C003 and C004
- The variant synthesizes only demand records that the evidence registry admitted (recorded, or labelled synthetic).
- A record is placed in a week or month only when its whole period fits inside it. A record that spans more than one is counted, never split or interpolated.
- With fewer than two buckets the result is `INSUFFICIENT_HISTORY`.
- Non-consecutive buckets are flagged as a gap and never filled.
- The direction is labelled "not a forecast". No threshold was invented: FLAT means the values are equal.
- The C001 baseline, the Day 1 "not held" rule and the human hold are unchanged.

### C006
- Every C002 status is kept: entitlement, deduplication, expiry, and Telegram as reporting-only.
- Admitted candidates are flagged as follows:
  - EMERGING: one admitted source for the topic in this run.
  - ESTABLISHED: two or more admitted sources.
- The flag never verifies a signal: A09 still decides.

### C007
- Every C015 rule is kept: verified signals only, no ranking claim, expiry.
- Each opportunity is stated as a labelled, falsifiable hypothesis with its revalidation deadline. It can be tested only through a W18 bounded experiment, which is not run here.

## Planner and validation (block marked `# Batch 6 lane C` at the end of `planner.py`)

- **Routing:** each variant is added to `PLATFORM_STEP_CAPABILITY` under `(workflow, step, "research", format)`.
  - Any other format keeps the existing `(workflow, step)` pin.
  - The default W02 and W03 plans are therefore unchanged.
- **Validation:** `validate_plan` is wrapped.
  - Why: the plan does not carry its format, so the original check would report a declared variant as a pin violation.
  - For steps listed in `STEP_PIN_ALTERNATIVES`, a declared variant is accepted in place of the pin.
  - Every other check is unchanged, and so is the pin check for every other step and capability (tested).

**Proposed ADR text (for main/L00):** "A pinned step may declare format variants. A variant has the same typed input and output as the pinned capability. It is selected only through an explicit request format and is accepted by plan validation in place of the pin."

## Not implemented, and the missing dependency

- **A05, A06, A11, A08 and A07:**
  - A06 C097 (WhatsApp) and A06 C112 (X): platform-specific breaking/verified updates. The research platform has no WhatsApp or X scope. Missing: an enabled channel for that platform, plus a verified-event policy (CHANNEL_UPDATE is HELD by the planner).
  - A11 C007 for W05 and W18: these are not declared. A11 owns no W05 step and no W18 step. Missing: a planner routing decision (owner).
  - A08 C009 (unanswered-question mining). Deciding that a question is "unanswered" needs an index of published content or brand knowledge in the W03 context, and none exists.
  - A07 C010. A07 owns no step in W02 or W05. Missing: a planner routing decision, plus a permitted public reference retrieval connector (disabled stub, entitlement unknown).
- **A16 C019 (W06/W11):** the existing decision is that the C038 report already contains the claim ledger (`skills_factcheck`), and a step routes one capability. Registering C019 would add a capability that never runs.
- **A15 C020, C057, C089, C106, C113 and C114:**
  - C089, C106, C113 and C114 are for Facebook, Telegram and X. Those platforms have no channel in the sandbox (`PLATFORM_LABELS`) and are disabled.
  - C020: done as a W12 variant (see the follow-up section above).
  - C057 (YouTube description and references): the A15 step output in W08/W09 is a script (`LongScriptOutput`/short script), which has no description field. The description is produced by A28 C027 at step 6. Missing: an output-contract decision. A variant that returns the same type cannot carry it honestly.
- **A28 C085, C093 and C117** (Instagram, Facebook, X metadata): the platforms are disabled. Missing: platform enablement and current platform rules.
- **A17 C078, C099 and C105:**
  - C099 (WhatsApp) and C105 (Telegram): W11 runs only on the article platform.
  - C078: done as a W11 variant (see the follow-up section above).
- **A42 C087, C109 and C118** (Instagram, Telegram, X compliance): the platforms are disabled. Missing: platform source rules and current policy receipts for them.
- **A29 C102 and C108** (publishing adapters): A29 is a publishing role. Only prepare-only C040 may run while live publishing is OFF. C102 and C108 need approved publishing adapters and an authorized endpoint.
- **A39 C128** (Own Website / First-party): the website scope is PENDING. W18 runs on the analytics platform, and its step 4 is pinned to C049.
- **A30 C055, C100 and C110; A31 C061, C086, C092, C095 and C104 (non-W15):** A30 and A31 own no step in W08, W12, W14 or W16. Missing: a planner routing decision (owner), plus native analytics or profile access for the platform.
- **A32 C012, C054, C084, C091, C098, C107 and C116 (W12 step 6):**
  - The step follows A29 step 5, which is blocked while live publishing is OFF, so step 6 is never reached.
  - It also needs an authorized feedback ingestion connector.
  - Most of these capabilities are for platforms without a sandbox channel.
- **A49 O49, A56 O56, A59 O59 and A60 O60:** these roles own no step in W21, W07–W10, W18, W23 or W26 (W21 steps are A50–A54 and A40). Missing: a planner routing decision (owner) for a specialist-review step.

## Rollback

1. Revert the lane commit, or delete:
   - `skills_b6c_research.py`;
   - `tests/test_cb_b6c_research.py`;
   - the `# Batch 6 lane C` blocks at the end of `skills.py` and `planner.py`.
2. Revert the follow-up commits ea6e218 and b11d7a0 (editorial variants). Their expected-value changes are reverted with them:
   - the `WHATSAPP_PLAN_DIGEST` values in `test_cb_w06_youtube.py`;
   - the C020 rejection reason in `test_cb_planner.py` and the C078 rejection reason in `test_cb_article_skills.py`;
   - the not_implemented example in `test_cb_registry.py`, C089 back to C020;
   - the counts 89 → 87.
3. Revert 8d2303a (research variants): counts 87 → 83. Revert 20d214b (the list of allowed acceptance modules in `test_cb_skills.py`).

There is no migration, no schema change, no API contract change and no nav entry.

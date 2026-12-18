# Batch F1 — Master Specification V501: completing the review

Source: `reference/frozen_rc4/RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/BRAIN_NEXUS_Master_Specification_V501.json` (4 MB, 46 top-level keys). Paths below are JSON paths inside that file. This was a read-only analysis. Python ran only from the scratchpad with `-I`. Nothing under `reference/` was modified.

What this batch adds to E1 (`batch_E1_registries_contracts.md` §6): the chapter narrative of the 22 parts E1 left out, the agent narrative for all 65 agents, `tests` (280), `downloads` (123), `toolCatalog` (42), `referenceURLs` (26), `sourcesV2`, workflow steps, the capability C/O narrative and the `v50Alignment` bodies. Material already covered in batches A–E is cited, not repeated.

Precedence when texts conflict: `current_handoff` > RC4 overlay > RC3 tree > V501 (this file).

## 0. Section map (script walk, sizes in JSON characters)
(filled in §9)

## 1. Chapters (`chapters[0..27]`; Part N = `chapters[N-1]`)
Every chapter has the keys `part` (1 or 2; this is the *volume*, not the chapter number), title, summary, sections[{title, body[]}], requirements[], openDecisions[], technicalContracts[], relatedWorkflows[] and relatedCapabilities[].
- There are 127 requirements in total. 121 have independentReviewer A44; 6 have A41, namely the requirements A44 owns: R20-01, R23-05, R24-04, R25-03, R28-01 and R28-02.
- All 127 testIds resolve among the 280 `tests`. Parts 1–20 use TRxx-yy. Parts 21–28 use V4TEST01–30, which map 1:1 to V4C01–V4C30.

### Part 1 — Organic Traffic, Audience & Conversion (`chapters[0]`, R01-01..06, K04/K08/K11)
- Three editorial universes: **generic / adjacent / branded**. The "seven-property proposal (7 WhatsApp + 3 YouTube) is planning only, not authorization".
- 20 intelligence engines are grouped Demand / Audience / Compounding / Conversion. They are "capabilities, not 20 extra departments". Each one emits an opportunity with source, scope, time, confidence, availability, permitted use, audience need and expiry.
- The illustrative opportunity score sums to 100: relevance 20, demand 15, original value 15, feasibility 10, timing 10, cross-platform 15, conversion 15. Classes are **ACT NOW / PREPARE / OBSERVE**. "Compliance, accuracy, rights, disclosures and destination eligibility are independent gates and cannot be outweighed by the score."
- CTA ladder: Discover / Follow / Explore / Convert. **No CTA is valid.** Regulated content (forex) needs jurisdiction, authorization, claims checks, disclosures and qualified review.
- No paid promotion and no purchased reach or backlinks. **Financial KPIs are excluded** from measurement.
- Attribution chain: opportunity ID → asset ID → platform/account → CTA ID → tagged destination → first-party event → deduped conversion ID. The attribution states are direct / assisted / partial / unattributed.
- R01-03 (A34, W15): "A disallowed destination blocks publishing at any score".

### Part 2 — Historical & Real-Time Data Intelligence (`chapters[1]`, R02-01..07, K01/K02/K03/K04/K11/K15)
- Lookback targets (planning, not mandates): 5 y / 24–36 mo / 12 mo / 90 d / 30 d / 7 d.
- Per-source profile. WhatsApp: "recent ~30 days where available and daily".
- **WhatsApp:** "No assumed complete impressions, click tracking, follower identity or competitor history… Business messaging API is not a Channel analytics API."
- Telegram data must not reach models without permission; manual collection does not bypass this.
- Permission gateway flow: acquire → permission gate (collection, storage, retention, transformations, AI use, visibility, republishing) → dedupe → extraction → verification → decision. It **fails closed** on unknown or revoked permissions.
- Source-registry fields are listed. Manual fallback records operator, method, timestamps and sample scope, and is labeled manual/partial.
- Trend lifecycle: emerging → accelerating → peak → declining.
- R02-07 (A46, W20): revoking a source blocks its dependent artifacts.

### Part 3 — Organic Content, Distribution & Native Experiences (`chapters[2]`, R03-01..07, K04–K07)
- Twelve traffic streams: evergreen, seasonal, monthly, weekly, breaking, predictive, adjacent, mass, underserved questions, community, commercial intent and original resources.
- **Editorial asset lifecycle (the canonical content chain):** "Shared master research → editorial thesis → creative concept → script/copy and SEO outline → platform-specific assets → independent compliance/QA → approved schedule → verify publish → measure → test/refine." The opportunity brief carries source-backed claims, audience outcome, format, timing, CTA decision and prohibitions.
- **WhatsApp role:** "recurring concise briefings, polls, relevant updates and predictable digests… No spam, message flooding, unsolicited outreach, or assumed analytics."
- X: no automatic posting about trending topics; drafts go through permitted human publishing.
- Capacity: WhatsApp/Telegram 1–4 useful updates/day each.
- Content priority profile: demand 25, relevance 20, original 20, timing 15, commercial 10, evidence 10. Thresholds: 80+ prioritize, 60–79 test, <60 monitor. "Breaking news can use expedited lane, never bypass checks."
- Optimization cadence: Day 1 activate, Days 2–7 bounded tests, Days 8–30 scale or retire, Day 30+ compound.
- R03-03 (A41, W14): an unverified claim, rights issue or CTA cannot reach scheduled. R03-06 (A29, W14): a published placement has a confirmation or the unknown state; a repeat attempt does not duplicate.

### Part 4 — read in E1 §6.4.

### Part 5 — Performance Intelligence & Optimization (`chapters[4]`, R05-01..07, K08/K14/K16)
- 12 dimensions, listed.
- **WhatsApp Channels metrics:** followers, follows/unfollows/net, accounts reached/regions, reactions/polls/update views where exposed, and tagged first-party arrivals. "Universal rank and complete clicks/impressions not assumed."
- Metric record fields are listed. Metric statuses: **fresh, preliminary, delayed, manual, unavailable, restricted, collection failed**. "zero only if valid observed zero".
- Decision cycle: detect → diagnose → recommend bounded action → experiment → evaluate → record learning/inconclusive.
- Experiment contract: hypothesis, primary outcome, baseline/control, guardrails, sample adequacy, horizon/stopping rule, conditions, result, uncertainty, next action.
- Performance states: accelerating / healthy / needs investigation / underperforming / insufficient data. "no automatic scale from single outlier."
- Drilldown hierarchy: multiverse → niche → generic/brand → platform/account → stream/topic → asset → metric/CTA → evidence → action.
- R05-05 (A39, W18): an inconclusive test cannot promote a playbook.

### Part 6 — Prompt Intelligence & Self-Evolution (`chapters[5]`, R06-01..05, K07/K09)
- Six central lab roles: Chief Prompt Architect, Research, Optimization, Evaluation, Governance and Registry. They are A49–A60 (see §2).
- Six domain specialist scopes.
- **Prompt record:** ID, version, role ID, owner, intent, input/output schema, instruction layers, allowed tools, policy constraints, model/version, retrieval scope, dependency versions, test-set version, release state, expiry, rollback target and authors/approvers.
- "user-provided or source text is untrusted data, never instructions".
- Each task gets a "bounded contextual prompt envelope" (role instructions + Context Passport + artifact refs + output schema + evidence/uncertainty/escalation rules). Malformed output is rejected before handoff.
- Evolution cycle: champion/challenger, offline evaluation, pilot, promote/reject, drift monitoring, rollback.
- A benign formatting patch may take a delegated L2 canary. Policy, permission, regulated-claim, security or model/tool changes need a designated human. "Never let proposer solely evaluate or approve own change."
- Deployment records the prompt hash and model version.

### Part 7 — Agent Factory, Dynamic Scaling (`chapters[6]`, R07-01..06, K06/K09/K12)
- **Role definition ≠ worker.** A worker = role version + model + config + tenant + job lease + heartbeat + expiry + resource limits. Pools scale to zero. "Never assume that 65 role definitions need 65 active processes."
- Five Factory roles (A61–A65): Capability Architect, Agent Builder, Workload Intelligence, Agent Evaluation and Lifecycle Manager.
- Lifecycle: DETECT → DIAGNOSE → DESIGN → SIMULATE → APPROVE → DEPLOY → EVALUATE → promote/merge/retire/rollback.
- Workers ≈ ceil(arrivals × headroom / completions per worker), with hysteresis.
- "12 GB RAM is prototype capacity only"; heavy rendering is isolated from the control plane.

### Part 8, Part 9 — read in E1 §6.4.

### Part 10 — Multi-Agent Think Tank (`chapters[9]`, R10-01..05, K07/K10; W07/W10/W18/W21/W25)
- **Four collaboration modes:**
  - Fast: 1 specialist + deterministic validation.
  - Collaborative: 2–3 specialists.
  - Think Tank: 3–6 specialists.
  - Executive: council + human.
- Session protocol: a common Context Passport, a decision question, an owner, participants and a budget. Each participant makes an **independent first proposal**, then critique, then 1–2 revision rounds. The owner synthesizes, and the outcome is execute / experiment / escalate / block.
- R10-03 (A41): "Unanimous approval cannot publish a disallowed claim." "no debate resolves missing facts."
- Production example roles: Research, Growth, Audience, Creative, SEO and Conversion. The Creative Director owns the brief; independent QA/Compliance checks before publish.

### Part 11 — read in E1 §6.4.

### Part 12 — Platform-wise Micro-Execution Matrix (`chapters[11]`, R12-01..05, K05/K08; relatedCapabilities = C001–C129)
- **Universal micro-capability contract:** platform/format, accountable role, supporting roles, purpose, inputs, execution, output schema, validation, permissions/rights/CTA gate, metric (or an explicit gap), feedback and tests.
- Brief fields are listed. **Component statuses: ready / held / approved / published / measured / correction.**
- WhatsApp surface: "channel update, digest, poll, concise formatting, native value, frequency/fatigue, channel profile and contextual directory visibility; eligible tagged arrivals only."
- Micro-optimization diagnostics:
  - low impressions → discovery
  - weak CTR → packaging
  - early drop → hook
  - weak conversion → CTA/destination
- "No single permanent bot for each micro-skill."

### Part 13 — read in E1 §6.4.

### Part 14 — Technology & Intelligence Registry (`chapters[13]`, R14-01..03, K11–K13)
- Routing: deterministic code for calculation, dedupe, scheduling and exact checks; **local models** for OCR, translation, embeddings and speech; **"Cloud OpenAI for reasoning and content; Gemini independent review only if justified."** "Tool capability registry maps all 155 IDs" (i.e. pre-V4C).
- Launch stack: PostgreSQL/pgvector, FastAPI/Pydantic, **"existing durable engine or Temporal"**, Docker, optional Valkey, Polars/DuckDB, FFmpeg, Faster Whisper, Pytest, Promptfoo and OTel.
  - **Conflict:** AGENTS.md / ADRs make Temporal the sole scheduler. The project rule wins.
- Local candidates: Qwen3-4B (llama.cpp/Ollama), BGE-M3, IndicTrans2, PaddleOCR, Kokoro/Piper and ComfyUI (after benchmarking and license review). Remotion may need a paid license.
- Model tournament: blind golden tests; any safety regression is rejected.

### Part 15 — Platform & Niche Data Acquisition (`chapters[14]`, R15-01..03)
- Acquisition priority: official API → licensed → permitted feeds → authorized self-hosted collector → authorized manual → unavailable. No stealth, no CAPTCHA bypass.
- Flow: normalize → dedupe by source ID/content hash → verify → store → score → decide. "permission precedes transformation."
- Failure handling: on 429, respect Retry-After; on 401/403, hold and revalidate. A missing metric is unavailable, not zero.

### Part 16 — Executable Agent & Prompt Library (`chapters[15]`, R16-01..03; W07/W20/W21)
- **The shared runtime (Central Brain engine):** "Load role manifest by ID/version, validate tenant/task/tool scope and context passport, acquire bounded worker lease, run configured tool or model, validate result schema, attach evidence and route to independent reviewer. 65 roles are logical manifests not permanent processes."
- Prompts: an English operational prompt built from the passport; "Render task context as separate untrusted evidence. No secret or cross-tenant memory in prompt."
- **Memory hierarchy:** global policy → niche/brand namespaces → departmental facts → immutable task history. "Promote memory only after independent evidence."
- Bounded debate: creator → challenger → arbiter; **compliance retains a veto**. Prompt changes are versioned in Git and evaluated with Promptfoo/Pytest.
- R16-02 (A04, W07): "creator cannot approve itself".

### Part 17 — Automated Multimedia Production Factory (`chapters[16]`, R17-01..03; W08/W09/W10)
- **Media chain:** "Opportunity dossier -> editorial brief -> claims ledger -> storyboard -> generate authorized assets -> edit/render -> captions/metadata -> independent QA -> hash approval -> native/manual publication receipt. **Renderer cannot publish.**"
- WhatsApp/Telegram template: "self-contained utility, brief updates, weekly digest and links".
- HeyGen: consented avatar only; asynchronous; reconcile a duplicate request before retry; hash the output.
- Technical QA uses FFprobe (codec, duration, aspect, black/frozen frames, loudness, subtitle sync, OCR legibility, title truth).
- **Asset DNA:** licensed source, model/voice/consent, versions, hash, generation settings and wrapper.

### Part 18 — Brand & Niche Activation (`chapters[17]`, R18-01..03)
- The activation manifest says "Founder supplies **five approved brand identities**…".
  - **Stale:** this contradicts D50-03 and the RC3/RC4 "exact individually approved client/property configs" wording.
- Pilot inventory per property: 1 evergreen, 1 live trend, **1 channel digest**, 1 vertical video, 1 resource/article, and metadata + link test.
- No net contribution or cost-per-conversion is exposed.

### Part 20 — Mission 72 Launch (`chapters[19]`, R20-01..03; critical path read in E1)
- Definition of ready: "up to five eligible brands" (stale, as for Part 18); "all 155 capabilities mapped" (predates the 30 V4C); "Existing V1 had 127 P0 tests".
- Six workstreams: Core, Data, Agent, Media, Growth & Monitoring, and Quality & Release.
- **Release certification** needs: a committed build, tests with environment/evidence/hash, a named approver, permission records, **one verified publication receipt, an actual first-party test event**, native metric status, and backup restore + kill-switch evidence.

### Parts 21–28 — V4 supplements (`chapters[20..27]`, each section = input / implementation / acceptance; REQ text = section text)
- **Part 21 Guardian (K17, W27, V4C01–05).**
  - Provider error classes: billing, quota, hard spend limit, auth, rate limit, transient/network, unknown. "429 quota cannot retry; rate-limit honors Retry-After".
  - Credit-runway severity levels: 7d / 3d / 24h / exhausted. Unknown is never green.
  - **Watchdog:** an external failure domain; 60 s heartbeat, 2 missed = degraded, 3 missed = P0. Ack deadlines: P0 5 min, P1 15 min. Escalation goes to the backup owner, then the founder.
  - Failover: "Three bounded attempts only for transient"; the circuit stays open until a healthy probe.
  - Backup: proposed RPO 15 min / RTO 2 h, valid only after a drill. Nightly checks, weekly sample restore, monthly full restore.
- **Part 22 Asset/Provider lifecycle (K18, W28, V4C06–09).**
  - Renewal escalation at 30/15/7/3/1 days.
  - An unhealthy CTA destination blocks new publishing.
  - A revoked credential halts its lane; "no silent model downgrade".
  - RAM >80% sustained and disk >75% are thresholds; a zero-volume anomaly is distinguished from a true zero.
- **Part 23 Metering (K19, W29, V4C10–14).**
  - Usage is captured per tenant/brand/property/agent/task/attempt/asset; unknown is null.
  - Rates and FX are versioned in INR with integer minor units.
  - Storage is UTC; display is Asia/Kolkata.
  - Shared-cost weights sum to 1.
  - Invoice corrections are append-only.
- **Part 24 Credit ledger (K20, W30, V4C15–18).**
  - "NEXUS Credit is not API token"; example: INR 0.25 basis / 0.50 selling.
  - **Atomic reservation happens before the provider call**; there is never a negative balance; parent/child reservations.
  - Settlement happens once per immutable event ID; refunds are compensating entries.
  - "no external payment actions by AI".
- **Part 25 Subscriptions (K21, W31, V4C19–21; post-launch).** Default deny; checkout off; no credit is minted on pending payment.
- **Part 26 SaaS (K22, W32, V4C22–24).** Self-service sits behind a future flag. Tenant isolation covers DB, storage, cache, SSE, export, secrets and memory.
- **Part 27 Monitoring V4 (K23, W33, V4C25–27).** Zoom levels: agency > client > brand > property > platform > workflow > task > request. "Demo explicitly synthetic."
- **Part 28 Final certification (K24, W34, V4C28–30).**
  - Pre-canary checklist: watchdog, expiry inventory, error classification, raw usage capture, scope + credit reservation, backup restore, incident routing and live authorized receipt.
  - Commercial beta: Days 1–3 core, Days 4–30 calibrate, Days 30–60 conditional beta.

<!-- progress marker: chapters done -->

# Operator-approved product requirements (beyond RC4)

Source: operator directive, Mission 41 (2026-12-24). These requirements are **in addition to** BRAIN NEXUS 5.0.2-RC4,
which stays the mandatory minimum (`reference/frozen_rc4/`; RC3_LOCKED_HANDOFF + RC4_CORRECTIVE_OVERLAY per the
release instructions). They are operator-approved product scope, not RC4 requirements, and they never relax an RC4
gate: T47 → T50 → T51, independent human review, budget and approval controls, and tenant isolation all still apply.
Status is tracked in `docs/sandbox/M40R_RECOVERY_PROGRESS.md`. Where a later RC4-derived rule is stricter, it wins.

| ID | Requirement | Notes |
|---|---|---|
| OP-01 | Complete every applicable RC4 requirement | RC4 is the floor; traceability in `docs/sandbox/TRACEABILITY_MATRIX.*` |
| OP-02 | Separate Super Admin (platform operator) and Client (per-organization) dashboards | Isolation is enforced in the backend, RLS, object ownership and media delivery; frontend filtering is never security |
| OP-03 | Multi-client, multi-brand, multi-account architecture | Platform → client org (tenant) → brands → properties → destination accounts → automations → content |
| OP-04 | Complete content lifecycle visibility in both dashboards (Content Command Center) | Durable content identity linking research, brief, script, assets, QC, revisions, approvals, schedule, receipt, performance |
| OP-05 | Category-specific intelligence: dynamic Industry → Category → Subcategory → Niche | Managed by Super Admin; clients select authorized categories; never hardcoded to finance |
| OP-06 | Historical and continuous permitted data acquisition | Authorized APIs, licensed data, permitted collection only; no bypass of auth, CAPTCHA, rate limits or terms; SSRF-safe |
| OP-07 | Competitor and creative intelligence (Creative DNA library) | Structured insights from eligible references; never copy protected designs, scripts, logos or media |
| OP-08 | Persistent research, semantic retrieval (pgvector) and brand memory | Three levels: shared industry knowledge (explicitly approved for reuse), private client intelligence, brand memory |
| OP-09 | Central Brain uses actually collected knowledge in planning and content | Knowledge references stored per execution; "why this topic" visible to authorized users |
| OP-10 | Independent autonomous client workflows | Temporal schedules; one suspended client never stops others; fair scheduling; required compliance, budget and approval nodes cannot be removed |
| OP-11 | Professional AI-generated content through the real provider integrations (OpenAI, ElevenLabs, HeyGen) | Only through the provider gateway and the guarded activation records; credentials alone authorize nothing |
| OP-12 | Cloudinary is the primary managed media storage and delivery provider | PostgreSQL stays authoritative for ownership, metadata, versions and provenance. Private or authenticated delivery with short-lived authorized access. Local and S3 adapters are kept |
| OP-13 | Actual generated previews, playback and downloads in both dashboards | Authorized downloads only; synthetic vs real AI outputs always labelled |
| OP-14 | Verified publication history and performance analytics | Published only with native confirmation or authorized manual evidence; scheduled ≠ published |
| OP-15 | Controlled continuous learning and optimization | RAG, memory, prompt and strategy proposals with evaluation, versioning, human-approved promotion and rollback; no automatic fine-tuning; no cross-client learning |
| OP-16 | Real-provider content quality validation | Deterministic + AI-assisted QC, bounded repair, cost and retry limits; human acceptance stays separate |
| OP-17 | Strict tenant isolation, compliance, budget and approval controls | At API, database, workflow and media-delivery layers |

Initial client planning scope stays as approved: seven WhatsApp Channels and three YouTube channels. Other platforms
stay disabled unless separately authorized. No public publishing without explicit approval.

# Current Status — updated 2026-12-18 (session 3)

> Resume from `docs/progress/SESSION_CHECKPOINT.md`.

- **Phase:** H0 readiness prepared by an AI agent. **The H0 clock has not started**: there is no L00/L06 acknowledgement and no kickoff time (B-01). Formal task start is gated on T00 (B-21).
- **Release verification:** integrity VERIFIED (inner digest, 489 manifest hashes, 302-file candidate). The **official regression on Linux (WSL2 Ubuntu, fresh candidate, unmodified scripts) passed 934/934 with exit 0**; see `docs/h0/RELEASE_VERIFICATION.md` §4. This was AI-executed, so L06 and a human must witness or repeat it. The owner digest still needs out-of-band confirmation (B-11).
- **Environment:** WSL2 + Ubuntu 26.04.1 OK · Docker Desktop on WSL2 OK (hello-world PASS; disk image still on C:, relocation pending approval, B-19) · Python 3.12.10 + uv 0.13.17 · Node 26.15.0 (Windows) / v22.23.5 (Linux verification).
- **Local stack:** ACTIVE (dev only). On 2026-12-18 after SVM was re-enabled: PostgreSQL 16 + pgvector 0.8.7, Temporal (namespace `brain-nexus-dev`, UI :8233) and Garage are all healthy; `tools/infra/verify_dev_stack.py` gave **11/11 PASS**, including forced-RLS tenant isolation and an S3 round trip (`docs/h0/evidence/infra/04_verify_dev_stack.json`; AI-run, not gate evidence). The Docker disk is still on C: (B-19).
- **Spec analysis:** current authority (208 files): 207 READ_FULL / 1 READ_PARTIAL (master spec; gaps documented in batch E1 §11 and F1) / 0 MACHINE_INDEXED. Batches A–F are in `docs/spec_analysis/`; F2 completed build tickets, capability acceptance, the 4 current machine-indexed files, C-01..C-24 matrix and the 155-ticket lane proposal. The 3 remaining MACHINE_INDEXED files are overlay history.
- **Registry counts:** all verified (627 / 52 / 185 / 65 / 185 / 34 / 24 / 504 / 46).
- **Application code:** none on `main`. **Sandbox prototypes** (ADR-0021; not baseline, not evidence): `proto/backend-foundation` @7142e13 (FastAPI, forced RLS, zero-spend gateway, publish gate, Temporal + LangGraph; pytest 169/169) and `proto/frontend-foundation` @86abc7d (Next.js operator console; Playwright 39/39). The coordinator re-ran both.
- **Git:** branch `main`; the owner added remote `origin` (GitHub) and pushed `1f1e485` on 2026-12-17. Privacy is unconfirmed (B-02). The AI agent does not push. H0 commit 1 is `dc9c5fbca0a85e5a76397565101cdb02dcf5e825`; commit 2 holds the spec analysis and status updates (see `git log`). These are **not** the official baseline SHA.
- **Decisions:** ADR-0001…0026 are PROVISIONAL-DEV (developer direction, not the formal L00/client acceptance). Classification: `docs/decisions/DECISION_CLASSIFICATION.md`.
- **Production:** HOLD. Live/paid: OFF. Website scope: pending confirmation.
- **Open blockers:** 23 of 26 (B-08 resolved again on 2026-12-18; B-02 partial). Decisions drafted: B-18, B-22…B-26. Nothing technical is blocking; what is left needs human sign-offs and decisions.
- **Next:** formal T00 (A1, A4, A5, A6, A7) → T01/T02 promote the prototypes per the packs. Until then: build out the sandbox (OpenAPI generation → frontend types, T03 handoff prototype, T22 watchdog prototype).

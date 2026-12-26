# Brain Nexus product testing guide (Mission 39, local sandbox)

Release 5.0.2-RC4 · Engineering GO · **Production HOLD** · **Live publishing OFF** · **Paid usage OFF**.

This guide is for a human tester on the development machine. Everything here runs against the local sandbox.
- Nothing publishes to a real platform.
- Nothing calls a paid provider.
- Every receipt the sandbox produces carries `synthetic: true`, and it can never satisfy a release gate.
- Every synthetic identity's decision is recorded `approver_human=false`.

## 0. Status labels used in this guide

| Label | Meaning |
|---|---|
| **IMPLEMENTED + SANDBOX-TESTED** | Code exists and runs end to end in the sandbox. It is covered by backend tests on a disposable DB and/or by the connected browser suite against the running stack. |
| **MOCK-ONLY** | Implemented and tested, but the external side is a mock transport or mock provider. It has never been exercised against the real service. |
| **EXTERNALLY BLOCKED** | Needs something outside the codebase: a purchase, an owner verification, a platform approval, or a platform-terms decision. |
| **GOVERNANCE-BLOCKED** | Needs a named human decision or an independent gate (T47/T50/T51) that no AI or synthetic record can provide. |
| **PROPOSED** | Beyond RC4. Built in the sandbox, but not client-approved scope. |
| **PRODUCTION-VERIFIED** | **Nothing** in this repository is production-verified. No production deployment, real provider call or live publication has been made. |

## 1. Start the stack

Run these from the repository root in Git Bash. In PowerShell, use `.\dev.ps1 <same arguments>`.

```bash
./dev.sh infra up            # Postgres 16 + pgvector, Temporal, Garage (S3 mock); volumes are never deleted
./dev.sh idp up              # dev-only loopback OIDC provider on :8189 (writes .run/idp.env)
./dev.sh up                  # migrate (never resets) + watchdog + backend + frontend; loads .run/idp.env
./dev.sh idp seed            # grant the synthetic IdP users their memberships (idempotent)
./dev.sh workers start all   # optional: Temporal workers core :8091 and media :8092
./dev.sh status              # health + DB revision, row counts, audit chain
```

Order matters:
- **`./dev.sh stop` also stops the IdP** and every other process recorded in `.run/*.pid`. After a stop, run `idp up` **before** `up`. Otherwise the backend starts without OIDC and sign-in is unavailable.
- `./dev.sh up` rebuilds the frontend when its sources changed. Always restart after pulling changes.

To use the Temporal queue dispatch instead of in-process dispatch, run `BN_TEMPORAL_DISPATCH=queue ./dev.sh up` and then `./dev.sh workers start all`.

To stop everything: `./dev.sh stop && ./dev.sh workers stop all && ./dev.sh infra stop` (data is kept).

**Before running `./dev.sh sandbox migrate` by hand, take a backup with `./dev.sh sandbox backup`.** Never run `./dev.sh sandbox reset` unless you intend to wipe the persistent sandbox. It is interactive and destructive.

### URLs

| What | URL |
|---|---|
| Frontend | http://127.0.0.1:3100/ |
| Backend API (OpenAPI at `/docs`) | http://127.0.0.1:8000/ |
| Temporal UI | http://127.0.0.1:8233/ |
| Watchdog | http://127.0.0.1:8090/ |
| Worker health (core / media) | http://127.0.0.1:8091/ · http://127.0.0.1:8092/ |
| Dev IdP | http://127.0.0.1:8189/ |
| WhatsApp gateway (only if started, §7) | http://127.0.0.1:47811/ (HMAC-signed; unsigned requests get 401) |

## 2. Who you are signed in as

There are two ways to act in the UI.

**Without a sign-in (development build only),** the BFF uses a server-side development token.
- The default principal is `sandbox-operator`: `publisher` + `sandbox_approver` on `tenant-synthetic-1` / `brand-synthetic-a`.
- A second label, `demo-brand`, exists. `/media`, `/production` and `/session` show a selector when two or more labels exist.
- The browser only ever sees labels, never tokens.

**Dev IdP sign-in** (on `/admin`, choose "Sign in as tenant admin (tenant-wide)", then pick a user on the DEVELOPMENT ONLY page; for another user, open the login with `login_hint` or pick it on that page):

| User | Roles | Notes |
|---|---|---|
| `dev-admin` | `tenant_admin`, tenant-wide on `tenant-synthetic-1` | The client administrator (human principal). |
| `dev-operator` | `publisher` + `sandbox_approver`, brand scope | Synthetic. |
| `dev-approver` | `sandbox_approver`, brand scope | Signs in with MFA. Use it to approve someone else's request. |
| `dev-approver-nomfa` | `sandbox_approver` | Refused at login without MFA. This is expected. |
| `dev-suspended` | `publisher` | Refused with `ACCOUNT_SUSPENDED`. This is expected. |
| `dev-platform-admin` | `platform_admin`, tenant-wide on the operator tenant (`platform-operator`) | **Super Admin portal** (Mission 41 lane I). On `/session`, choose **Sign in to the Super Admin workspace**, then pick `dev-platform-admin`. Human principal, MFA. |
| `dev-client-viewer` | `client_viewer` (client membership), `tenant-synthetic-1` / `brand-synthetic-a` | **Client portal, read-only** (Mission 41 lane I). On `/session`, choose **Sign in with identity provider**, then pick `dev-client-viewer`. |

An IdP session always takes precedence over the development token. Sign out on `/admin`.

**Super Admin in development (Mission 41 lane I, operator instruction 2026-12-24).** The only development identity holding `platform_admin` is `dev-platform-admin`, a synthetic user of the loopback dev IdP.
- Platform administration needs a human, MFA-authenticated, tenant-wide member of the operator tenant (`BN_PLATFORM_OPERATOR_TENANT`, default `platform-operator`).
- `./dev.sh idp seed` bootstraps this one membership server-side.
- `platform_admin` is never assignable through the admin API (`ROLE_NOT_ASSIGNABLE`) or `BN_AUTH_ADMIN_ASSIGNABLE_ROLES`, and no principal can elevate itself.
- A token without MFA gets no role (`NO_ROLES`).
- The identity has no membership in any client tenant.
- The dev IdP refuses deployed environments and non-loopback binds, so no staging or production identity is created by this repository. See §3.

## 3. Super Admin (platform) dashboard: **IMPLEMENTED + SANDBOX-TESTED (backend, fixture UI, connected browser sign-in)**

The pages are `/platform`, `/platform/clients`, `/platform/clients/[tenantId]`, `/platform/plans` and `/platform/readiness`.

What you can test by hand today:
1. Open `/platform` and `/platform/clients` as the default principal or as `dev-admin`. The page must say **not permitted** with `PLATFORM_ADMIN_REQUIRED`. It must not show a connection error or any other client's data. This is also checked in the connected suite.
2. Open `/platform/readiness`. It shows the provider and platform readiness panels (YouTube readiness and quota, WhatsApp readiness, ElevenLabs / OpenAI / HeyGen readiness).

What is covered only by automated tests (the backend on a disposable DB, plus the frontend against fixture backends):
- client creation;
- lifecycle (suspend, resume, archive);
- plans and limits;
- cross-client aggregates;
- the audited platform-admin cross-tenant publishing reads, cancel and revoke (**PROPOSED**, Lane J).

Run them with `./dev.sh test backend` and `./dev.sh test frontend`.

Every platform action is audited in both the operator chain and the client chain, and grants no RLS bypass.

To test the Super Admin UI by hand in development:
1. Run `./dev.sh idp up` and `./dev.sh idp seed`. Restart the backend if it was already running (`./dev.sh stop && ./dev.sh up`).
2. Open http://127.0.0.1:3100/session and choose **Sign in to the Super Admin workspace**.
3. Pick `dev-platform-admin`.

The navigation then shows the Super Admin layout (Platform, Content operations, Creative production, Intelligence & automation, Category intelligence, Insights & costs, System, Administration). Open `/platform`, `/platform/clients` and `/platform/readiness`. The connected spec `e2e-integration/m41-portals-sign-in.spec.ts` drives the same journey in Chromium.

A real (non-development) platform administrator still needs an owner decision: a human `platform_admin` membership in the operator tenant through the production identity provider, with MFA.

## 4. Client dashboard, brands, channels and team: **IMPLEMENTED + SANDBOX-TESTED**

Sign in as `dev-admin` (the client `tenant_admin`).

| Task | Where | Notes |
|---|---|---|
| Client overview, usage, analytics, notifications | `/workspace` | Tabs: `connections`, `publishing`, `team`, `analytics`. Missing figures show "not reported", never 0. |
| Brands | `/workspace`, `/onboarding` | A client admin creates and edits brands (`POST/PATCH /clients/{tenant}/brands`). Synthetic seed: `brand-synthetic-a`, `brand-synthetic-b` (tenant 1) and `brand-synthetic-c` (tenant 2). The demo brand is `brand-demo-synthetic`. |
| Social accounts / channels | `/platforms`, `/workspace?tab=connections` | 19 channel rows: **7 WhatsApp channels**, **3 YouTube channels**, and the disabled platforms. Instagram, Facebook, Telegram, X and websites are shown disabled and are provably denied by the registry and the publish gate. |
| Team and invitations | `/workspace?tab=team` | "Invite a person" → "Create invitation" shows the token **once**. Repeating the same request is idempotent: the replay does not show the token again and explains why. You can also revoke an invitation and narrow, disable or re-enable a member. The last active `tenant_admin` cannot be removed (`LAST_ADMIN`). No user can escalate their own access (`SELF_ESCALATION`). |
| Tenant isolation | sign in as a `tenant-synthetic-1` user, then try `tenant-synthetic-2` IDs in the API | Must be refused (forced RLS). Covered by the isolation tests. |

**A new client (tenant) can only be created by a platform admin** (§3). In a dev session, test with the seeded synthetic tenants. For the scripted three-client flow, see `test_m38_e2e_three_clients.py` and Scenario D (§13).

## 5. Automation Studio and autonomous scheduling: **IMPLEMENTED + SANDBOX-TESTED (Temporal Schedules)**

Pages: `/automations`, `/automations/[id]`, `/automations/[id]/editor` and `/automations/[id]/runs/[runId]`. `/studio` is the Content Studio.

1. On `/automations`, create an automation from a template, or clone one.
2. In the editor, build or change the steps. Validate (`POST /automations/validate`) and save a version.
3. **Approval of the version:**
   - It must be approved by a **different** human `sandbox_approver` or `tenant_admin`. Self-approval is refused.
   - With the dev identities, the author is `dev-operator`. Sign in as `dev-approver` (MFA) to approve.
   - That approval is still synthetic (`approver_human=false`).
4. Activate the automation. Add a schedule; schedules are Temporal Schedules on the `<core>-scheduler` queue.
   - Use **Pause/Resume** on the schedule, or the automation's status action (`active | paused | archived`). "Paused automations keep their schedules but start no runs."
5. Start a run with "Test run (latest validated version)" or "Manual run (approved version)" (an active automation with an approved version), or wait for a schedule fire.
   - Each fire is visible under `/automations/schedules/{id}/fires` and on the run page.
   - A run that reaches approval or publishing stops at **AWAITING_APPROVAL** or **HELD**. Scheduling never bypasses approvals.
6. Cancel or retry a run from the run page.

Schedule drift reconcile is `POST /automations/scheduler/reconcile` (**PROPOSED**, Lane J; tenants listed in `BN_SCHEDULE_RECONCILE_TENANTS`).

### Manual takeover and automation suspension

- **Suspend an automation:** use the automation's Pause action (UI), the schedule Pause (UI), or the WhatsApp client kill switch (§7, UI).
- **Cascade pause:** revoking a YouTube connection pauses its schedules. The automation resumes on reconnect, and Lane J added auto-resume.
- **Manual takeover of a brand** has backend routes but **no UI button**: `POST /sandbox/v1/automations/takeovers/{brand_id}/take` and `/release`, plus `GET /sandbox/v1/automations/takeovers/{brand_id}`.
  - While a takeover is active, automated publication for that brand is HELD (`TAKEOVER_ACTIVE`). Pending approvals are fenced (`APPROVAL_FENCED`).
  - The Publishing tab shows each job's "Takeover fence". Test it through the API at http://127.0.0.1:8000/docs.

## 6. Content production: Shorts, long-form, static and carousel: **MOCK-ONLY providers, IMPLEMENTED + SANDBOX-TESTED pipeline**

The fastest end-to-end demonstration:

```bash
./dev.sh demo init                 # idempotent synthetic demo brand
./dev.sh demo run shorts           # or: whatsapp | longform | static | carousel | all
./dev.sh demo list
```

Reports and media go to `.local/demo/runs/<UTC timestamp>/`. View them on **`/demo`**.

Through the UI:
1. `/studio` (Content Studio) or `/production` starts a production run for a brand and property.
2. The run passes through research → script → creative direction → images → narration → (presenter) → FFmpeg assembly → QA.
3. Every provider step uses the **mock provider**.
4. The run stops at human approval.

Media:
- `/media` lists the assets for the brand.
- `/media/{asset_id}/content` streams the preview.
- `GET /creative/assets/{sha}/download` downloads an asset (brand-scoped; another brand's asset is refused).

Media jobs run on the `proto-media` worker (`/media/jobs`, visible at :8092 when started). Object storage is the local Garage S3 **mock**. Real S3 has not been tested.

**Known gap (Scenario A):** a production run's approval is bound to the **script payload** hash, and the rendered video has a different hash. No product path moves that approval onto the rendered asset. Before publishing, the author must rebind it with `POST /approvals/{id}/revision` ("Record content revision" on `/approvals`), which creates content version 2. Fresh independent sign-offs are then needed. This is a design follow-up, not a bypass.

Format limits come from `/platforms/format-limits`. YouTube Shorts is ≤180 s; long-form is anything above that. Loudness targets and WhatsApp media limits are **PENDING_OWNER** (not verified against platform documentation).

## 7. WhatsApp: content and publishing simulation

| Path | Status |
|---|---|
| **Manual admin work order** (default): Brain Nexus prepares the post, a human posts it in WhatsApp and records a **synthetic** receipt | IMPLEMENTED + SANDBOX-TESTED |
| Experimental engines (Baileys, whatsapp-web.js) via the local gateway | MOCK-ONLY (`fake` engine). **EXTERNALLY BLOCKED** for real use: both libraries are unofficial clients and violate WhatsApp's Terms. The official WhatsApp Business Platform has not been procured. |

Manual path:
1. `./dev.sh demo run whatsapp`, or produce a post in `/studio`.
2. Approve it as a different human approver.
3. On `/platforms`, open the WhatsApp channel's work order. Dispatch it, then record the receipt (`/platforms/work-orders/{id}/receipts`, or `POST /whatsapp/jobs/{job_id}/manual-receipt`). The receipt must be `synthetic: true`; a non-synthetic sandbox receipt is refused.
4. `/workspace?tab=publishing` shows the job history and the outcome.

Experimental gateway (fake mode; for the UI panels only):

```bash
cd apps/whatsapp-gateway && npm ci --ignore-scripts && npm test     # 41 Node tests
```

`npm start` in fake mode needs `BN_WA_GATEWAY_SECRET` (≥32 characters) and `BN_WA_SESSION_KEY` (64 hex characters) **in the gateway process environment only**. Never commit them. The gateway listens on 127.0.0.1:47811, with `BN_WA_ENGINE_MODE=fake` as the default.

Under `/workspace?tab=connections` → WhatsApp panel:
- the engine selection, publishing lease, capability matrix (17 UNVERIFIED and 15 UNSUPPORTED cells; **0 SUPPORTED**), send ledger and events;
- "Engage client kill switch" and "Release client kill switch".

A real engine send is refused (`REAL_SEND_REQUIRES_LIVE_GATE`). There is no QR image encoder in the UI; the QR payload is returned once with `no-store`.

The live test procedure is in `docs/sandbox/WHATSAPP_GATEWAY.md` §8. It has **not** been executed and needs written owner authorization, a dedicated test number and channel, and acceptance of the ban risk.

## 8. YouTube: connection, Shorts and long-form publishing simulation: **MOCK-ONLY transport, IMPLEMENTED + SANDBOX-TESTED**

1. `/workspace?tab=connections` → YouTube → connect. With the mock transport, use **"Sandbox mock consent"** (`POST /youtube/oauth/mock-consent`). This creates an encrypted-vault connection to a synthetic channel. The real Google OAuth redirect page is `/oauth/youtube/callback` (redirect URI `http://127.0.0.1:3100/oauth/youtube/callback`).
2. Readiness: `GET /youtube/readiness` reports `READY_FOR_SANDBOX` (all four credentials present; checked by name only). It **does not** authorise a live upload. The quota ledger is at `GET /youtube/quota` and on `/platform/readiness`.
3. Produce a Short (`./dev.sh demo run shorts`) or a long-form video (`./dev.sh demo run longform`), then approve it.
4. Create a publishing job, then start it:
   - `POST /publishing/jobs`, then `POST /publishing/jobs/{id}/start` with an `Idempotency-Key`.
   - Without an independent approval the job is **HELD** and no workflow starts.
   - With one, `PublicationWorkflow` runs a resumable mock upload (256 KiB chunks), a processing poll and receipt verification.
5. Run the same start again: it must not double-publish. Three layers prevent it: the engine idempotency key, the billable key, and the gate's sticky ALLOW.
6. Analytics: `/workspace?tab=analytics`. Analytics and Reporting API data are mocked; missing values are "not reported". Optimisations are **proposals only** (`applied: false`, `requires_human_approval: true`).

## 9. OpenAI → ElevenLabs → HeyGen pipeline: **MOCK-ONLY; every real path EXTERNALLY / GOVERNANCE-BLOCKED**

The selection of which provider handles which step is configuration:
- file: `.local/provider_pipelines.json` (`BN_PROVIDER_PIPELINES`);
- template: `apps/backend/config/provider_pipelines.example.json`;
- precedence: automation > brand > default.

The slots and their options:

| Slot | Options |
|---|---|
| `text` | `openai` \| `mock` |
| `narration` | `elevenlabs` \| `openai` \| `mock` \| `none` |
| `presenter` | `heygen` \| `mock` \| `none` |
| `presenter_audio` | `provider_tts` \| `external_audio_lipsync` (mock-only until owner verification) \| `assembly` |

A production run in `mock` mode always uses the mock provider. Every request goes through the single provider gateway and its zero-cap default.

Readiness (offline, zero network, never prints a secret):

```bash
./dev.sh openai readiness          # NOT READY (exit 2): ADAPTER_DISABLED, OWNER_VERIFICATION_PENDING, DB_GATES_NOT_CHECKED, REAL_EXECUTION_DISABLED
./dev.sh heygen readiness          # NOT READY: CONSENT_MISSING, ENGINE_PENDING_OWNER, OWNER_VERIFICATION_PENDING, RATE_PENDING_OWNER, REAL_EXECUTION_DISABLED
./dev.sh elevenlabs readiness      # NOT READY: PROVIDER_CONFIG_MISSING, ROUTE/RATE_PENDING_OWNER, OWNER_VERIFICATION_PENDING, VOICE_CONSENT_MISSING, VOICE_CHECK_PENDING, REAL_EXECUTION_DISABLED
./dev.sh elevenlabs estimate --chars 12000 --language hi --usd-per-1k 0.08   # cost bound only; no request
```

The same results appear on `/providers` and `/platform/readiness`, or via `GET /sandbox/v1/providers/elevenlabs/readiness`. In all three cases the API key is present, and that alone authorises nothing.

## 10. Approval, rejection and content revision: **IMPLEMENTED + SANDBOX-TESTED**

Page: `/approvals`. The sign-off panel shows progress, approver, content version, policy, financial review and publish authorization.

1. **Approve:** sign in as `dev-approver` (MFA) and approve a request authored by someone else.
   - Self-approval is refused.
   - A regulated property needs the stricter path.
   - The decision is recorded with `session_id` and is still synthetic.
2. **Reject:** reject with a reason. The run stays held and nothing publishes.
3. **Revision:** "Record content revision" (`POST /approvals/{id}/revision`) creates a new content version. Any earlier approval no longer applies to the new version, which needs a fresh decision.
4. **Financial review:** a paid step needs an independent `billing_approver`. With real execution disabled, it remains HELD.

## 11. Analytics, usage, credits and cost monitoring: **IMPLEMENTED + SANDBOX-TESTED (synthetic data)**

| Page | Shows |
|---|---|
| `/analytics` | Metrics, attribution and optimisation proposals (never auto-applied) |
| `/usage` | Usage per client, brand and provider; supplier costs are hidden from client viewers |
| `/credits` | Wallet, ledger, price book, reconciliation and credit runs |
| `/spend`, `/budget` | Spend caps and reservations. The spend cap is 0 and paid usage is OFF. |
| `/health`, `/readiness`, `/security`, `/evidence` | Service health, gate readiness and evidence (synthetic evidence is labelled and rejected by gates) |

## 12. What blocks controlled real API testing (exact)

| Provider | Present | Blockers (in order) |
|---|---|---|
| OpenAI | API key (present; checked by name) | Owner verification of models and prices → provider authorization → independent billing approval → written GO for one run → console budget ≤ USD 5 → `BN_PROVIDER_REAL_ENABLED=1` for one shell only. See `docs/sandbox/OPENAI_ACTIVATION_GUIDE.md`. |
| ElevenLabs | API key, EN/HI voice IDs, model ID | `./dev.sh elevenlabs prepare-config` (owner's choice: it changes the config hash) → human `voice-check` (free real reads) → voice consent records → owner-verified route and rate from the plan → owner-verify / authorize / billing-approve / GO. See `docs/sandbox/ELEVENLABS_INTEGRATION.md`. |
| HeyGen | API key | Credit purchase → catalog reads → avatar consent → engine and rate `OWNER_VERIFIED` → owner-verify / authorize / billing-approve / GO. `external_audio_lipsync` stays mock-only until owner-verified. See `docs/sandbox/HEYGEN_INTEGRATION.md`. |
| YouTube | Client ID, client secret, API key, token key | Owner-side verification of the consent screen, test users, redirect URI and API enablement. Then `BN_YOUTUBE_REAL_TRANSPORT=1` + `BN_PROVIDER_REAL_ENABLED=1` for a real OAuth connection. **Live uploads stay DENY** until T47 independent gate → T50 named human GO → T51 single exact canary. A quota extension or compliance audit is needed beyond the default quota. |
| WhatsApp | none | A platform-terms decision. The official Business Platform is not procured, and the unofficial engines violate the Terms. Then written owner authorization, a dedicated test number and channel, and a live non-synthetic delivery gate that does not yet exist (§7). |

Workers refuse `*_KEY`, `*_SECRET` and `*_TOKEN` variables in their environment. A queue-mode publication therefore stops with `CREDENTIALS_NOT_IN_WORKER`; a publisher worker role with vault access is **PROPOSED**.

## 13. Automated checks you can rerun

```bash
./dev.sh test backend        # full backend suite on a throwaway Postgres + Temporal (never touches bn_sandbox_dev)
./dev.sh test frontend       # tsc, eslint, unit, fixture-backed Playwright
./dev.sh test integration    # connected Playwright suite against the running stack (needs ./dev.sh up; IdP for the sign-in test)
./dev.sh test contracts      # packages/contracts/openapi.json matches the backend; generated types up to date
./dev.sh test migrations     # single head; upgrade/downgrade/upgrade on a throwaway Postgres
./dev.sh test security       # security test selection + scans
./dev.sh config check        # configuration names/sources and key presence (never values)
./dev.sh deploy check        # staging/production templates (no deploy)
./dev.sh selftest
```

End-to-end Scenarios A–E (Shorts, long-form, WhatsApp, multi-client, failure/security) are in `apps/backend/src/brain_nexus/tests/test_m39_e2e_scenarios.py`. Run them with `./dev.sh test backend src/brain_nexus/tests/test_m39_e2e_scenarios.py`. They are mock-only and their receipts are synthetic.

The latest recorded results are in `docs/sandbox/M39_CLOSURE.md`.

## 14. Mission 43 walkthrough (operator-approved, beyond RC4; all providers simulated)

Sign in at http://127.0.0.1:3100/session and pick a person on the DEVELOPMENT ONLY page.

| Person | Tenant | Brand field |
|---|---|---|
| `dev-platform-admin` (Super Admin) | `platform-operator` | leave empty |
| `demo-forex-owner`, `demo-forex-manager` | `demo-forex` | leave empty |
| `demo-forex-editor`, `-reviewer`, `-approver`, `-viewer` | `demo-forex` | `demo-forex-brand` |

`demo-bakery` and `demo-fitness` have the same six people. `./dev.sh demo clients --list` shows the clients;
`./dev.sh demo clients` creates them on a machine that has none.

| Page | What to try |
|---|---|
| `/platform/clients` | Super Admin: open a client, see its state, suspend and reactivate it |
| `/platform/provider-selection` | Super Admin: choose who writes, narrates and presents for a client, brand, language or content type; a choice does not activate a provider |
| `/operations` | Super Admin: content and media of every client, failures, waiting decisions |
| `/content`, `/content/{id}` | the pieces of one client: preview, download, sources, quality report, versions, approve or reject |
| `/content/requests` | editor: ask for a piece; manager: accept it. Production takes about two minutes |
| `/media/library` | every file with preview, single download and package download |
| `/creative/briefs` | Creative Lab: make a still, carousel or video from the brand's own words and figures |
| `/automations`, `/automations/{id}/editor` | schedules, manual run, suspend, manual takeover; visual workflow editor with drafts and versions |
| `/executions` | live state of every run, its graph, step details and replay |
| `/intelligence/brain` | Central Brain monitor: roles, capabilities and what they did in the last days |
| `/intelligence`, `/platform/taxonomy` | category intelligence and the category tree |

Pictures and videos are really rendered on this machine. Voices are timing tones, so every narrated video stays `HELD`
until a real voice is authorized. Publishing is simulated.

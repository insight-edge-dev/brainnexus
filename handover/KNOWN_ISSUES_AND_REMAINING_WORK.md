# Known issues and remaining work

2026-12-26. `B/` = `apps/backend/src/brain_nexus/`, `F/` = `apps/frontend/`, `D/` = `infra/deploy/`. Severity: **S1** stops a main purpose or risks money, data
or a wrong publication; **S2** a main function is missing or wrong; **S3** limited. Full history: `docs/sandbox/DEFECT_REGISTER_M44.md`.

Nothing in S1 stops the installation of a staging server for sign-in, planning and simulated runs.

## Fixed in the last hours: confirm in your release

Made on separate branches on 2026-12-26 and to be merged into the release by the coordinator. Check them; if one is missing, it is an open S2.

| Fault | How to check | File |
|---|---|---|
| Signed-out visitors got no sign-in form | open `/` in a private window: a form or "Please sign in" | `F/src/components/views/SignInView.tsx` |
| No page to accept an invitation | open the invitation link | page `/invitation` (new) |
| A sign-in could be finished in a browser that did not start it (login CSRF) | copy a callback address into another browser: refused | `F/app/api/auth/[...path]/route.ts` |
| `/providers` showed an error | open `/providers` as Super Admin | `B/connectors/model_routing.py` |
| Limits did not say that 0 means "no limit" | client page of the Super Admin | `F/src/components/m37/PlatformClientDetailView.tsx` |
| Provider keys in `app.env` stopped a worker | `worker_main check --role core` with the filled files | `D/topology/compose.workers.yml` |

## S1: missing before real content or a publication

| # | Issue and effect | How to see it | Recommended fix | File |
|---|---|---|---|---|
| 1 | **No real generation on a server.** Production refuses the switch, the worker for real orders runs only with `BN_ENV=dev`, and the workers have no way out | `python -m brain_nexus.workflows.worker_main check --role generation` with server settings | an accepted ADR, then: a server mode for this worker with keys in its own secrets file, limited egress, budgets and approvals per client; security review; T19 and T47 for it | `B/workflows/worker_main.py` (`guard`), `B/config/settings.py`, `B/connectors/development_mode.py` |
| 2 | **Creative quality not accepted.** The owner rejected the first four real pieces (pictures of other trades, slide look, too little presenter). New versions were composed from the same paid files; acceptance PENDING | the owner looks at them on the development computer; they are not in the repository | wait for the owner's judgement per piece. Fix the engine for every piece, not for these four | `B/media/creative/director.py`, `category.py`, `diagrams.py`, `edit.py` |
| 3 | **The stop-loss presenter Short is held:** presenter visible 30 % of the time, 45 % needed; rights also open. The leverage Short (98 points) is held for the rights decision | check `P-PRESENTER-TIME` | a third presenter clip and the rights decision. A new paid version: `./dev.sh activate-benchmark --stage smoke --again D01,D06,D09,D10`, at most USD 6.52, **typed by the owner only**, on the development computer | `B/media/creative/qc.py` (`PRESENTER_MIN_SHARE`) |
| 4 | **H.264 licence (D-9) undecided.** The media image contains an FFmpeg with OpenH264 | – | owner with legal advice, before the image is used outside the project | `docs/sandbox/B8_C_ffmpeg_licensing.md`, `apps/backend/Dockerfile` |
| 5 | **YouTube has no release step and no live mode**; a channel cannot be connected on a server (`BN_PROVIDER_REAL_ENABLED=1` needed); the key for stored grants has no secrets file for the API alone | Workspace, Connections in production: `REAL_CONNECTION_OFF` | order: a switch for connecting only and a secrets file; the manual release for YouTube; ADR for a live mode; egress for the publisher | `B/publishing/youtube/transport.py`, `B/publishing/manual_release.py`, `B/publishing/gate.py`, `D/topology/compose.publisher.yml` |
| 6 | **No independent review, no named reviewers.** ADR-0072 to ADR-0075 are PROPOSED | `DECISIONS.md` | the owner names people; they review and sign | – |

## S2: main functions with a gap

| # | Issue and effect | How to see it | Recommended fix | File |
|---|---|---|---|---|
| 7 | **Only one platform administrator can be made.** If that person is lost, nobody can take over in the app | run `bootstrap-admin` twice: `PLATFORM_ADMIN_EXISTS` | a server-side command that adds a second one, with audit record and two people. Until then keep the first account recoverable at the provider | `B/core/identity_admin.py`, `apps/backend/scripts/deploy_identity.py` |
| 8 | **Super Admin cannot connect a client's channels**; the client's own people must | Workspace, Connections as Super Admin | decide whether this is intended; if so, say it on the page | `B/publishing/youtube/connections.py` |
| 9 | **Automation link in the Super Admin's list loses the client** | `/automations` as Super Admin, open an entry of a client | add the client to the link | `F/src/components/m37/AutomationsView.tsx:127` |
| 10 | **Takeover status answers 403 for the Super Admin** | automation page of a client as Super Admin | allow reading, keep taking over with the client; negative test | `B/core/takeover.py` (`get`) |
| 11 | **A changed client plan does not change the limits.** Limits are copied when the client is created | change the plan, look at the limits | apply on confirmation, with audit | `B/core/clients.py` (`set_limits`) |
| 12 | **Credit allocation is display only**; what limits spending is the spend limit and the provider budgets | set a small allocation, start a run | enforce it, or remove the field | `B/core/clients.py` |
| 13 | **No billing.** No price, invoice or payment | `/platform/plans` | separate decision and project | – |
| 14 | **Old incidents stay frozen on `/health`**, and no button acknowledges them | stop and start a service, open `/health` | an audited action, or clear text with the command. Today: `watchdog ack` or `reset` in the container | `B/sandbox/watchdog_router.py`, `B/analytics/watchdog/__main__.py` |
| 15 | **No page to plan a YouTube job**, though the API can | `/content/[contentId]`: only WhatsApp is offered | a form next to `F/src/components/m44/PlanWhatsApp.tsx` with cover, "made for kids", synthetic content, paid promotion | `B/publishing/youtube/from_approved.py` |
| 16 | **Cloudinary is not usable on a server yet**; media stays on the volume | `BN_MEDIA_STORE_BACKEND` unset | named security review, host firewall, then the overlay | `D/topology/compose.media-egress.yml` |
| 17 | **No model looks at finished pictures or videos** (D-10) | – | until then a person looks at every piece | `B/connectors/provider_gateway.py` |
| 18 | **Alerts reach nobody** until a receiver is set; the watchdog has test receivers only | send a test alert | owner names the channel | `D/monitoring/alertmanager.yml.example`, `infra/watchdog/deploy.json` |
| 19 | **Studio requests and repeat protection of older API routes live in the memory of the API** | restart the API: open requests of this kind are gone | one API process only; later move them to the database | `B/sandbox/service.py` |
| 20 | **The dashboard starts simulated runs only**; real runs start from the guarded command | start a run in the app: marked TEST FIXTURE | part of item 1 | `B/agents/central_brain/production_b9c.py` |
| 21 | **Releases are unsigned** | `/platform/release` | the owner makes and registers a key | `tools/release/manifest.py`, `D/release/signers.json` |
| 22 | **A managed database cannot be reached** by the migration and the core worker: internal networks only | use an outside `BN_PG_HOST` | bundled database for now, or a reviewed overlay | `D/compose.yml`, `D/topology/compose.workers.yml` |

## S3: limited

| # | Issue | Recommended fix | File |
|---|---|---|---|
| 23 | `/demo` stays in the menu in production | hide it outside development | `F/src/lib/nav.ts`, `F/src/lib/portal.ts` |
| 24 | Proxy accepts 50 MB, the app 64 MB | set about 70 MB after review | `D/proxy/Caddyfile.example`, `F/src/lib/media-tools.ts` |
| 25 | The API has no FFmpeg by design: it stores new provider speech without measuring it, and `/render/renderer` says unavailable | keep; say so on the page | `B/media/render/engine.py` |
| 26 | An OpenAI answer that wrote to the prompt cache is booked at its reserved maximum (D-60): overstated, never understated | the billing approver enters the invoice figure | `B/connectors/usage_cost_b8a.py` |
| 27 | The entry of a real run that stored no file is labelled TEST FIXTURE (D-65) | correct the label | `B/core/content_items.py` |
| 28 | WhatsApp jobs: one finished file only, no carousel, no text-only piece | extend after the first manual release | `B/publishing/whatsapp/from_approved.py` |
| 29 | Hindi risk notice is a draft (D-13) | a financial reviewer approves it | `B/media/creative/wording.json` |
| 30 | All signed-out visitors share one rate limit | pass on the address safely | `B/core/rate_limit.py` |
| 31 | `ghcr.io` was unreachable at times while building | `UV_IMAGE` argument, see the handover, section C | `apps/backend/Dockerfile` |

## Never measured or tried

A Linux server; HTTPS and certificate renewal; a real sign-in provider with the app on a server; load and many clients; pieces longer than the test clip on the media worker;
backup to real storage; rollback between two releases; the release workflow; e-mail alerts.

## Documents that lag behind the code

| Document | What is outdated |
|---|---|
| `docs/operations/M44_PUBLISHING_GAPS.md`, gaps 1, 4 and part of 6 to 9 | "an approved piece cannot become a YouTube job": built on the server side since commit `4fd90bf`; approved pieces wait for a release and are not used up by the mock |
| `docs/operations/M44_MORNING_LAUNCH_HANDOFF.md` | "no real AI content", "USD 0 spent": four real pieces were made later that day |
| `docs/sandbox/PRODUCT_COMPLETION_MATRIX.csv` | "adapter ready, never called for real" for OpenAI, ElevenLabs, HeyGen; "no upload authorized" for Cloudinary: all were used in the paid test |
| `docs/sandbox/DEFECT_REGISTER_M44.md`, D-01 and D-02 | "not yet seen with a real answer": seen since |
| `docs/operations/M44_DEPLOYMENT_GAPS.md` | below its update table it keeps the original findings; most of group A is closed |
| `CURRENT_STATUS.md` | everything below its first block is history |
| `docs/operations/M44_DEPLOY_RUNBOOK.md`, section 3 | it does not say that the image workflow accepts only the newest commit of `main` with a green CI run |

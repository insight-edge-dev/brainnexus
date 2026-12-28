# Known issues and remaining work

2026-12-28. `B/` = `apps/backend/src/brain_nexus/`, `F/` = `apps/frontend/`, `D/` = `infra/deploy/`. Severity: **S1** stops a main purpose or risks money, data
or a wrong publication; **S2** a main function is missing or wrong; **S3** limited. Full history: `docs/sandbox/DEFECT_REGISTER_M44.md`.

Nothing in S1 stops the installation of a staging server for sign-in, planning and simulated runs.

## Fixed on 26 December: confirm in your release

Made on 2026-12-26 and merged into this release. Check them after the installation; if one does not hold, it is an open S2.

| Fault | How to check | File |
|---|---|---|
| Signed-out visitors got no sign-in form | open `/` in a private window: a form or "Please sign in" | `F/src/components/views/SignInView.tsx` |
| No page to accept an invitation | open the invitation link | page `/invitation` (new) |
| A sign-in could be finished in a browser that did not start it (login CSRF) | copy a callback address into another browser: refused | `F/app/api/auth/[...path]/route.ts` |
| `/providers` showed an error | open `/providers` as Super Admin | `B/connectors/model_routing.py` |
| Limits did not say that 0 means "no limit" | client page of the Super Admin | `F/src/components/m37/PlatformClientDetailView.tsx` |
| Provider names in `app.env` stopped the core worker | `worker_main check --role core` with the filled files | `D/topology/compose.workers.yml` |
| Production could show a simulated YouTube channel as connected | connect in production: `REAL_CONNECTION_OFF` | `B/publishing/youtube/connections.py` |

## What stops real functions on a server

Two different things, and both are needed. Details: [PROVIDER_CONFIGURATION_GUIDE.md](PROVIDER_CONFIGURATION_GUIDE.md) (section 9) and
[PUBLISHING_ACTIVATION_GUIDE.md](PUBLISHING_ACTIVATION_GUIDE.md) (sections 3 to 5 and 10).

**Gates:** T19, T47, T50, T51. Until then `BN_PROVIDER_REAL_ENABLED` is fixed at `0` in `D/compose.yml` and `D/topology/compose.workers.yml`, and production refuses any other
value (`B/config/settings.py`).

**Engineering, in this order:**

1. **Generation:** built (M45, PROPOSED ADR-0076 and ADR-0078), closed. What is left is for people: the Super Admin approves the amounts and a second person confirms them on
   the page Spending Approvals; the owner judges the way out (`D/topology/compose.generation.yml`).
2. **Cloudinary:** built (M47), off. Left for people: the keys, the switch and one confirmation on the page "Media Storage".
3. **YouTube:** connecting, the upload by the application and the release by hand are built (M47) and off. Left for people: a Google project, a phone-verified test channel, the review
   of the way out, the recorded checks and one private first upload.
4. **WhatsApp Channels:** a person posts by hand with a prepared hand-over, because WhatsApp offers no official interface for Channels; closed until ADR-0075 is accepted.
5. **AI review instead of a person for ordinary pieces, and releases that start by themselves:** built (M47), closed until the amendment is recorded on the page AI Governance Center.

## S1: missing before real content or a publication

| # | Issue and effect | How to see it | Recommended fix | File |
|---|---|---|---|---|
| 1 | **No real generation on a server yet: prepared (M45), closed.** The server mode of the worker, its overlay with its own secrets file and way out, and the client budgets are built. Nothing is ordered until the Super Admin and a second person open it in the application ([REAL_CONTENT_ACTIVATION.md](REAL_CONTENT_ACTIVATION.md)). Rehearsed with invented people; no real order from a server yet | page `/spending`: what is missing and who can give it; `python tools/ci/topology_check.py` (rule P16) | both people decide; the owner accepts or changes ADR-0076 and ADR-0078. A filter for the way out is not built | `B/core/generation_activation.py`, `D/topology/compose.generation.yml` |
| 2 | **Creative quality not accepted.** The owner rejected the first four real pieces (pictures of other trades, slide look, too little presenter). New versions were composed from the same paid files; acceptance PENDING. What of them is left: "Creative defects" below | the owner looks at them on the development computer; they are not in the repository | wait for the owner's judgement per piece. Fix the engine for every piece, not for these four | `B/media/creative/director.py`, `category.py`, `diagrams.py`, `edit.py` |
| 3 | **The stop-loss presenter Short is held** for two open points: the rights decision and the brand kit. The presenter is now visible 49 % of the time (45 % needed) after one more clip, ordered by the owner; 98 of 100 points. The leverage Short (98 points) is held for the rights decision | the checks of the piece on its page | a person decides the rights and settles the open point of the brand kit. No new order is needed for this | `B/media/creative/qc.py` |
| 4 | **H.264 licence (D-9) undecided.** The media image contains an FFmpeg with OpenH264 | – | owner with legal advice, before the image is used outside the project | `docs/sandbox/B8_C_ffmpeg_licensing.md`, `apps/backend/Dockerfile` |
| 5 | **No video was ever uploaded to YouTube.** Built, tested with a stand-in, all off (PROPOSED): connecting a channel, a release by hand, and since Mission 47 the upload by the application with its trial and standing permissions | piece page: "Plan for YouTube"; Workspace, Publishing: the release says why it is closed | security review; accept ADR-0083; the two YouTube switches; a firewall that limits the publisher worker to Google; the recorded checks and one private first upload. Steps: `PUBLISHING_ACTIVATION_GUIDE.md`, sections 2 to 6 | `B/publishing/live_upload.py`, `B/publishing/youtube/transport.py`, `B/publishing/gate.py`, `D/topology/compose.youtube-publish.yml` |
| 6 | **No independent review, no named reviewers.** ADR-0072 to ADR-0078 and ADR-0083 are PROPOSED. ADR-0077 holds the values and rules chosen where the specification leaves them open; they are in use in development | `DECISIONS.md` | the owner names people; they review and sign | – |
| 7 | **The GitHub repository is public, by the owner's explicit decision** (2026-12-26). Everybody can read the code, the documents and the history. Before the release the whole history was searched: no key or password was found | open its address in a private browser window | never commit a secret, a client's data or specification text; run `./dev.sh test security` before every push. The branches `main` and `development/dec21-home` had no protection rule on 2026-12-26: the owner should require the CI checks and one human review | repository settings |

## S2: main functions with a gap

| # | Issue and effect | How to see it | Recommended fix | File |
|---|---|---|---|---|
| 8 | **Done (M45): a second platform administrator, and recovery.** Asked for on the server, confirmed in the app by another administrator, or on the server by a second named person. The last one can never be removed | [SUPER_ADMIN_SETUP.md](SUPER_ADMIN_SETUP.md), section 5; page `/admin` | the owner accepts or changes the proposed decision, then makes a second administrator | `B/core/platform_admins.py`, `apps/backend/scripts/deploy_identity.py` |
| 9 | **Done (M45): the rule stays** that only the client's own people connect its channels; the page says so to the Super Admin | Workspace, Channel connections as Super Admin | – | `F/src/components/m39/ConnectionsTab.tsx` |
| 10 | **Done (M45): links to an automation keep the client** | `/automations` as Super Admin, open an entry of a client, reload | – | `F/src/lib/multiclient-client.ts` (`automationHref`) |
| 11 | **Done (M45): the Super Admin reads the takeover status**; taking over and handing back stay with the client | automation page of a client as Super Admin | – | `B/core/takeover.py` |
| 12 | **Done (M45): a new plan changes the limits**, after old and new values were shown and confirmed with a reason | client page of the Super Admin, Plan | – | `B/core/clients.py` (`change_plan`) |
| 13 | **Done (M45): the credits of a month are enforced** where a run of an automation sets its limit aside; 0 = no limit. Runs started outside an automation are not counted, as with the spend limit | set small credits, start a run: `CLIENT_CREDITS_USED_UP` | – | `B/workflows/automation/store.py` (`_budget_checks`) |
| 14 | **No money can be received.** Plans, prices, wallet, invoices and credit notes are built (M45). Payments exist only as a simulated gateway, are off, and cannot be switched on in production. Tax and legal text were not reviewed by a person | `/platform/plans`; `BN_PAYMENTS_ENABLED` | the owner chooses a gateway and names a tax and a legal reviewer; then the gateway is built | `B/core/commercial/payments.py`, `invoices.py` |
| 15 | **Done (M45): a platform administrator acknowledges an incident** with a reason, and the page says what it means. Closing it stays with a named person at the watchdog's own command | stop and start a service, open `/health` | – | `B/core/incident_ack.py`, `F/src/components/m45/WatchdogIncidents.tsx` |
| 16 | **Closed (Mission 45):** a YouTube job is planned on the page of the approved piece, with a preview | `/content/[contentId]`: "Plan for YouTube" | – | `F/src/components/m44/PlanYouTube.tsx` |
| 17 | **Cloudinary on a server is built (M47) and off.** Never tried with the real service from a server; the installation walk tries it against a stand-in. It frees no disk space, and no command brings everything back from it | `BN_CLOUDINARY_ENABLED=0` | keys, switch, then the Super Admin connects it once: page "Media Storage" | `D/topology/compose.cloudinary.yml`, `B/media/store_activation.py` |
| 18 | **No model looks at finished pictures or videos** (D-10) | – | until then a person looks at every piece | `B/connectors/provider_gateway.py` |
| 19 | **Alerts reach nobody** until a receiver is set; the watchdog has test receivers only | send a test alert | owner names the channel | `D/monitoring/alertmanager.yml.example`, `infra/watchdog/deploy.json` |
| 20 | **Done (M45): studio requests and the repeat protection of the older routes are in the database** and survive a restart of the API | restart the API: open requests are still there | – | `B/sandbox/api_state.py`, migration 0062 |
| 21 | **Built (M45), off by default: "Create content" can make the real piece.** The page shows the highest cost and what is missing, and a person confirms the amount. The money is allowed on the page "Spending approvals". Proved with stand-in providers only; no real order was made this way. Articles (M47, C065) go the same way, words only: they need a credit price that two administrators set, and they end with the approval, because publishing on a website is switched off | `/spending`, `/avatar-studio/plan` | the owner allows a first small budget and starts one piece in development, with `BN_CLIENT_SPENDING_ENABLED=1` and the generation worker | `B/media/client_spending.py`, `F/src/components/m45/` |
| 22 | **No release was signed on `main` yet.** Built (M47): GitHub builds, checks and signs each release of `main` once the owner sets one variable; servers verify it before they install. Rehearsed with an authority of its own | page Releases | the owner sets `BN_RELEASE_IMAGES_ENABLED` ([RELEASES.md](RELEASES.md)) | `.github/workflows/release-images.yml`, `B/core/release_provenance.py` |
| 23 | **A managed database cannot be reached** by the migration and the core worker: internal networks only | use an outside `BN_PG_HOST` | bundled database for now, or a reviewed overlay | `D/compose.yml`, `D/topology/compose.workers.yml` |

## S3: limited

| # | Issue | Recommended fix | File |
|---|---|---|---|
| 24 | **Done (M45):** `/demo` exists only on a development computer | – | `F/src/lib/nav.ts` (`menuFor`) |
| 25 | **Done (M46):** the proxy accepted 50 MB, the app 64 MB. The proxy file now takes 70 MB on the one address that stores a media file, and 50 MB everywhere else | whoever installs the proxy reviews the file, as before | `D/proxy/Caddyfile.example`, `F/src/lib/media-tools.ts`, `B/tests/test_m46_upload_limit.py` |
| 26 | **Done (M46):** the API has no FFmpeg by design and stores new provider speech without measuring it. The page "Media" now says both in plain words | – | `F/src/components/views/MediaCatalog.tsx`, `B/media/render/engine.py` |
| 27 | An OpenAI answer that wrote to the prompt cache is booked at its reserved maximum (D-60): overstated, never understated | the billing approver enters the invoice figure | `B/connectors/usage_cost_b8a.py` |
| 28 | **Done (M45):** a real run that stored no file says NO FILE YET instead of TEST FIXTURE | – | – | `B/core/content_items.py` |
| 29 | **Done (M45):** a WhatsApp piece of words only can be made and planned; it has no file and says so | – | `B/publishing/whatsapp/from_approved.py`, `B/agents/central_brain/production_b9c.py` |
| 30 | The Hindi wording of the compliance notices is a draft (D-13). A server makes no Hindi piece until it is approved | a qualified person approves it on the page "Compliance Notices" (M47) | `B/media/creative/wording.json`, `B/core/compliance_notices.py` |
| 31 | **Done (M45):** signed-out visitors are limited one by one; the address counts only from the trusted proxy. Behind a CDN the proxy file needs a change first | – | `F/src/lib/client-address.ts`, `D/compose.yml`, `D/proxy/Caddyfile.example` |
| 32 | `ghcr.io` was unreachable at times while building | `UV_IMAGE` argument, see the handover, section C | `apps/backend/Dockerfile` |
| 33 | **Done (M46):** people of a client read what a service does, not the name of its supplier; amounts of suppliers were never shown. A few codes and the choice of an engine in the studio keep their names | – | `B/core/service_names.py` |
| 34 | **Done (M46):** one browser test goes from the button to the database: an automation is set up, a second person approves it, it is started by hand, one run fails, it is tried again and the result waits for approval; the database holds two attempts and one waiting result, whatever is clicked twice. A second one does it with the account of a whole client and a real worker; the attempts themselves are proven in `test_m46_retry_cycle.py` | nothing | `F/e2e-integration/m46-automation-journey.spec.ts`, run by `B/tests/test_m46_automation_pages.py` |
| 35 | The rules that refuse calls to buy or sell compare wording (English and usual Hindi). A call in unusual words can pass, and some ordinary sentences are refused wrongly; the tests hold examples of both | none by more wording rules: the second person who approves the observation and the checks on the finished piece stand behind them. An accepted text is not a check for investment advice | `B/agents/central_brain/trade_calls.py` |
| 36 | A deletion of a client does not reach the previous state that a restore on this computer keeps: the database `bn_sandbox_dev_kept_<time>` and the file `.local/data/sandbox_state.kept_<time>.json`. Backups made before the deletion hold the client too | when nobody needs the way back (`put-back`) any more, a person with the rights of the database administrator drops that database and removes the file. After a `put-back`, or after an older backup is restored, the deletion is carried out again | `dev.sh` (`restore_sandbox`), `apps/backend/scripts/sandbox_db.py` |
| 37 | `./dev.sh sandbox restore` puts back the database and the state file, not the files: `media_store.tar.gz`, `production_runs.tar.gz` and `paid_media.tar.gz` stay packed in the folder of the backup, and a piece whose file is not on the disk cannot be played | after `./dev.sh stop`, by hand, and without overwriting anything: `docs/operations/DEV_ENVIRONMENT.md`, section 1a | `dev.sh` (`restore_sandbox`) |

## Creative defects of the four revised pieces

From a review of 26 December by a second **AI**, not by the owner or another person. It replaces no acceptance. On 28 December the list was compared with
the engine: "Done" means that the engine is corrected or a check names the fault, each with a test. It says nothing about the four old
pieces, which were not made again, and nobody has judged the look of new ones by it.

| Piece | Its judgement |
|---|---|
| Graphic (D01) | competitive, narrowly |
| Thumbnail (D06) | acceptable with defects |
| Short on leverage | acceptable with defects |
| Short on stop-loss, presenter | not acceptable yet as a presenter video |

Good in all: clean sound, exact caption times, correct arithmetic, no promise of profit, pictures that belong to the subject.

Defects, largest effect first. Fix them in the engine (`B/media/creative/`), for every piece. The files are the likely places, not a proven cause.

| # | Defect | Recommended fix | File |
|---|---|---|---|
| C1 | **Corrected in the newer version:** the presenter was visible 29.6 %, now 49 % | – | `direct.py`, `qc.py` |
| C2 | Presenter's clothes and room do not suit the brand. **Done (M45), the second part:** closed eyes at the start are covered by the title card, and a clip where they stay closed longer is refused (`P-EYES`) | a person chooses another look | look in `/avatar-studio`; `edit.py`, `head.py`, `qc_media.py` |
| C3 | **Done (M45):** the stop-loss chart gave no reason for the level; it shows the last low it rests on | – | `diagrams.py` |
| C4 | **Done (M44):** the position-size scene (5 units) did not connect with the 10,000 position before it; one worked example runs through all trading pictures of a piece | – | `diagrams.py` (`worked_example`) |
| C5 | **Done (M45):** hard changes between light and dark scenes, grey-blue wash; a piece plays in one light, and a jump is a fault (`V-MOOD`) | – | `edit.py` (`mood_of`), `shots.py`, `qc_media.py` |
| C6 | **Done (M45):** candle colours changed their meaning between themes; rising and falling have two fixed colours | – | `diagrams.py` |
| C7 | **Done (M45):** main content nearly still for up to 2.8 s; a scene that explains is measured in the finished file, and more than 1.7 s is a fault (`V-STANDS`; 3.5 s in a long film) | – | `diagrams.py`, `edit.py`, `qc_media.py` |
| C8 | **Done (M45):** "First stop" and "Moved stop" overlapped for 0.3 s, a counter left its block at 0.5 s; both are corrected, and the positions are checked during the movement (`V-CHARTMOVE`) | – | `diagrams.py`, `html.py`, `qc.py` |
| C9 | **Done (M45):** the thumbnail said TRADE SIZE while its headline asked about LOSS; the block names what the headline asks | – | `stills.py` (`block_word`) |
| C10 | **Done (M45):** the graphic showed the answer above the question; a question stands first | – | `stills.py` (`compositions`) |
| C11 | **Done (M45):** long caption blocks, closing card only about 1.5 s; captions of an upright video are one line for at most 2.2 s, and a closing card under 2.2 s is noted (`S-CLOSING`) | – | `edit.py`, `qc_media.py`, `B/media/composer/captions.py` |
| C12 | Loudness -16.2 LUFS. This meets the engine's own target of -16 | decide the target per platform first | `produce.py` |

## Waits for something outside the code

| What is missing | What it stops |
|---|---|
| A server (T19), an independent verifier (T47), a named GO (T50), one real post (T51) | every publication and every finding from real results |
| Named independent reviewers | the activation of the agent roles; ADR-0072 to ADR-0077 |
| Accounts and keys for sources of data, a website or a shop | reports and market data that come in by themselves; until then people enter or upload them |
| Decisions about the place of some abilities in the workflows | those abilities stay unused there |
| Orders the owner starts | comparing instructions and models on real answers |

## Never measured or tried

A Linux server; HTTPS and certificate renewal; a real sign-in provider with the app on a server; load and many clients; pieces longer than the test clip on the media worker;
backup to real storage; the signed release workflow on `main`; e-mail alerts; the check of a provider key entered in the application; a real article; Cloudinary from a server;
sign-in at Google and an upload; the hand-over of a WhatsApp post. Rolling back between two releases was rehearsed on a throwaway machine, also after a power cut.

## Documents that lag behind the code

| Document | What is outdated |
|---|---|
| `docs/operations/M44_PUBLISHING_GAPS.md` | the list of gaps is of 2026-12-26; its first lines say which ones are closed |
| `docs/operations/M44_MORNING_LAUNCH_HANDOFF.md` | "no real AI content", "USD 0 spent": four real pieces were made later that day |
| `docs/sandbox/PRODUCT_COMPLETION_MATRIX.csv` | "adapter ready, never called for real" for OpenAI, ElevenLabs, HeyGen; "no upload authorized" for Cloudinary: all were used in the paid test |
| `docs/sandbox/DEFECT_REGISTER_M44.md`, D-01 and D-02 | "not yet seen with a real answer": seen since |
| `docs/operations/M44_DEPLOYMENT_GAPS.md` | below its update table it keeps the original findings; most of group A is closed |
| `CURRENT_STATUS.md` | only its newest block counts; everything below it is history |
| `AI_DEPLOYMENT_HANDOVER.md`, section A | the counts of requirements come from Mission 38 and are more favourable than a later count; images and money spent are of 26 December |
| `docs/operations/M44_DEPLOY_RUNBOOK.md`, section 3 | it does not say that the image workflow accepts only the newest commit of `main` with a green CI run |

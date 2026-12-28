# Release verification report

2026-12-28. Started by AI agents, on GitHub CI and on **one Windows development computer**. Nothing ran on a server. This is no independent
review and no evidence for a gate (T19, T47, T50, T51).

## State of 28 December 2026

| Item | Value |
|---|---|
| Last complete run before this document | GitHub CI run `52223514843` on `main` after PR 6 (`26396a2a`): 16 of 16 jobs green |
| What the run covers | backend tests in 10 parts; migrations on an empty database, with Temporal; types, lint, build, offline browser tests and contracts of the frontend; WhatsApp gateway with stand-ins; image builds without a push; deployment templates; dependency audit; secret scan |
| Final commit and its run | see PR 7 on GitHub. Changes made after PR 6 are covered only by that run |
| Database head | `0129_ai_governance`. The numbers are not the order: the last steps are `0120_day_digest`, `0122_undecided_runs`, `0116_ai_use_permission`, `0118_deletion_reaches`, `0121_shared_copy_end`, `0123_media_made_later`, `0124_work_exceptions`, `0125_generation_activation`, `0126_store_and_wording`, `0130_financial_publishing`, `0132_provider_keys`, `0127_application_uploads`, `0134_platform_switches`, `0128_spending_budgets`, `0131_release_automation`, `0129_ai_governance` |
| Running on the development computer | when this was written: the content of PR 6, with synthetic demo clients. The update to this release comes before its merge |
| Automations | on 28 December the daily schedules of three demo clients started by themselves; each run waits for approval. The starts of 27 December were missed and were not made up |
| Presenter film on stop-loss | presenter visible 49 % of the time (45 % needed), 98 of 100 points; **held** for the rights decision and the brand kit |
| Publications, server installations | none |

Everything below is the report of 26 December. It stays as the record of that day and does not describe the current code.

# Report of 26 December 2026

## Release

| Item | Value |
|---|---|
| Commit of the first results below | `525d5501edc80ae5f7f83ca168530bc0c91c8421` |
| Final release commit | the merge into `main` that contains this file. A commit cannot name itself: read it with `git log -1 origin/main`; the handover ZIP states it in `RELEASE_INFO.md` |
| Changes between the two | sign-in form, invitation page, sign-in bound to the browser; Keycloak overlay; provider names kept from the workers; no simulated YouTube channel in production; corrected tests; this handover. No database change |
| Pull request, CI | `development/dec21-home` into `main` on GitHub; address and result in `RELEASE_INFO.md` of the ZIP |
| Release tag | see `RELEASE_INFO.md` |
| Image digests | not published: `release-images.yml` is off. The local test images are not a release |
| Database head | `0061_owner_test_budget`, the same in both |
| API contract | `packages/contracts/openapi.json` |
| GitHub repository | **public by the owner's explicit decision** (2026-12-26). The outgoing and the public history were searched: no real key or password was found |
| Signature | none; releases are unsigned until the owner registers a key |

## Results on the tested commit

The coordinator reported these; the author of this file did not repeat them.

| Check | Result |
|---|---|
| Three images built from `525d550` | done |
| `tools/ci/media_image_check.sh`: does the media image render, without network | passed |
| `tools/ci/rc_up_check.sh`: the whole stack with staging rules, without HTTPS proxy and sign-in provider | passed |
| Small stage from end to end (D01, D06, D09, D10) and the activation tests | passed |
| Creative modules | 540 passed |
| Handover and worker tests | 18 passed |
| Secret scan, `deploy_check` | passed |

Earlier, from the documents: the stack also started with **production** rules on this computer (`docs/operations/M44_DEPLOY_RUNBOOK.md`, section 9). In the night before,
134 of 134 browser checks and 5,757 of 5,758 other checks passed on an **older** state; the failed one was repaired
(`docs/operations/M44_MORNING_LAUNCH_HANDOFF.md`, section B). A complete run of all tests on `525d550` is **not** reported.

## Results on the final code

GitHub CI repeats the backend tests, migrations, contracts, types, lint, build, offline browser tests, dependency audit, image builds and the image scan on the
pushed commit. Its result is on the pull request and in `RELEASE_INFO.md` of the ZIP. On the development computer:

| Check | Result |
|---|---|
| Backend tests, complete (6,202 in two halves) | started on commit `abc799a`, the last one with changed application code; result in `RELEASE_INFO.md` |
| Types and lint of the frontend | passed |
| Offline browser tests | 851 of 852 passed. The last one expected that an MP3 cannot be played, which had become wrong; the test was corrected and passes |
| Sign-in form, invitation, sign-in bound to the browser | passed, offline and against a running backend with the development sign-in provider |
| Contracts, schemas, generated types | passed, no difference |
| WhatsApp gateway | types and 41 of 41 tests passed |
| Dependency audit (npm) | 0 known vulnerabilities |
| Secret scan, `deploy_check`, server layout (14 combinations) | passed |
| Keycloak on the server | every step passed on one running installation; **never in one uninterrupted run from empty** ([SUPER_ADMIN_SETUP.md](SUPER_ADMIN_SETUP.md), section 9) |
| Media rendering in the image, whole stack with staging rules | passed with images from `525d550`; for the final code see `RELEASE_INFO.md` |

## Real AI content

| Item | Value |
|---|---|
| Pieces | 4: one graphic, one thumbnail, one Short without a presenter, one Short with a presenter |
| Paid, once, by the owner | about USD 3.42: HeyGen 1.90, OpenAI 1.473, ElevenLabs 0.048. Cloudinary: one private upload |
| First versions | **rejected by the owner**: unrelated workshop pictures, slide look, too little presenter |
| Current versions | composed again from the paid voice and presenter files, free of charge |
| Owner acceptance | **PENDING** |

| Piece | Automatic check | State |
|---|---|---|
| Graphic (D01) | 98 | passed, waits for a person |
| Thumbnail (D06) | 98 | passed, waits for a person |
| Short on leverage | 98 | held: rights decision |
| Short on stop-loss, presenter | – | held: presenter visible 29.6 % of the time, 45 % needed; rights decision. Newer version: see the state of 28 December |

A second AI, not the owner, also reviewed the revised pieces: graphic competitive (narrowly), thumbnail and leverage Short acceptable with defects, stop-loss Short not
acceptable yet as a presenter video. The defects are in [KNOWN_ISSUES_AND_REMAINING_WORK.md](KNOWN_ISSUES_AND_REMAINING_WORK.md).

A score is no acceptance. These pieces are development tests: they can never be published and are not in the repository.

## Read in the repository for this report

Confirmed by reading at `525d550`, not by running:

- Production refuses `BN_PROVIDER_REAL_ENABLED` other than `0` (`apps/backend/src/brain_nexus/config/settings.py`, `hardening.py`), and the compose files fix it at `0`.
- The worker for real orders starts with `BN_ENV=dev` only (`workflows/worker_main.py`, `guard`).
- A live publication is refused with `LIVE_PUBLISHING_OFF` (`publishing/gate.py`). The production job in `.github/workflows/production.yml` is locked (`if: ${{ false }}`).
- The image workflow never deploys and is off until the owner sets a variable (`.github/workflows/release-images.yml`).
- Provider names in `app.env` are withheld from the workers, and production does not show a simulated YouTube channel as connected (read, not run).
- The first administrator can be made once (`core/identity_admin.py`, `PLATFORM_ADMIN_EXISTS`).
- `reference/`, `.env` and `.local/` are ignored by Git; no file below `reference/` is tracked.

## Not verified

A server, HTTPS, a real sign-in, backup to real storage, monitoring as a whole, rollback between two releases, load, an independent review. See
[KNOWN_ISSUES_AND_REMAINING_WORK.md](KNOWN_ISSUES_AND_REMAINING_WORK.md).

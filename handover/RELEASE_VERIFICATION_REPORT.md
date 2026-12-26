# Release verification report

2026-12-26. Everything here ran on **one Windows development computer**, started by AI agents. Nothing ran on a server. This is no independent
review and no evidence for a gate (T19, T47, T50, T51).

## Release

| Item | Value |
|---|---|
| Commit the tests below refer to | `525d5501edc80ae5f7f83ca168530bc0c91c8421` |
| Final release commit | **TO BE COMPLETED BY COORDINATOR** |
| Changes between the two | **TO BE COMPLETED BY COORDINATOR** (sign-in, Keycloak overlay, environment and provider changes, this handover) |
| Release tag, pull request | **TO BE COMPLETED BY COORDINATOR** |
| Merged into `main`, CI result there | **TO BE COMPLETED BY COORDINATOR** |
| Image digests | **TO BE COMPLETED BY COORDINATOR** ("not published" if the workflow did not run) |
| Database head | `0061_owner_test_budget` at `525d550`; final: **TO BE COMPLETED BY COORDINATOR** |
| API contract | `packages/contracts/openapi.json` |
| GitHub repository private | it was found **public** on 2026-12-26. **TO BE COMPLETED BY COORDINATOR** |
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

## Results on the final commit

| Check | Command | Result |
|---|---|---|
| Backend tests | `./dev.sh test backend` | **TO BE COMPLETED BY COORDINATOR** |
| Frontend: types, lint, build, offline browser tests | `./dev.sh test frontend` | **TO BE COMPLETED BY COORDINATOR** |
| Contracts | `./dev.sh test contracts` | **TO BE COMPLETED BY COORDINATOR** |
| Migrations | `./dev.sh test migrations` | **TO BE COMPLETED BY COORDINATOR** |
| Secret scan | `./dev.sh test security` | **TO BE COMPLETED BY COORDINATOR** |
| Deployment files | `./dev.sh deploy check` | **TO BE COMPLETED BY COORDINATOR** |
| Images and stack | `tools/ci/image_auth_check.sh`, `media_image_check.sh`, `rc_up_check.sh` | **TO BE COMPLETED BY COORDINATOR** |
| Sign-in form, invitation, sign-in bound to the browser | tests of the sign-in branch | **TO BE COMPLETED BY COORDINATOR** |

Write "not run" where a check was not run.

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
| Short on stop-loss, presenter | – | held: presenter visible 29.6 % of the time, 45 % needed; rights decision |

A second AI, not the owner, also reviewed the revised pieces: graphic competitive (narrowly), thumbnail and leverage Short acceptable with defects, stop-loss Short not
acceptable yet as a presenter video. The defects are in [KNOWN_ISSUES_AND_REMAINING_WORK.md](KNOWN_ISSUES_AND_REMAINING_WORK.md).

A score is no acceptance. These pieces are development tests: they can never be published and are not in the repository.

## Read in the repository for this report

Confirmed by reading at `525d550`, not by running:

- Production refuses `BN_PROVIDER_REAL_ENABLED` other than `0` (`apps/backend/src/brain_nexus/config/settings.py`, `hardening.py`), and the compose files fix it at `0`.
- The worker for real orders starts with `BN_ENV=dev` only (`workflows/worker_main.py`, `guard`).
- A live publication is refused with `LIVE_PUBLISHING_OFF` (`publishing/gate.py`). The production job in `.github/workflows/production.yml` is locked (`if: ${{ false }}`).
- The image workflow never deploys and is off until the owner sets a variable (`.github/workflows/release-images.yml`).
- On the branch `feat/M44-release-env`: provider names in `app.env` are withheld from the workers, and production does not show a simulated YouTube channel as connected (read, not run).
- The first administrator can be made once (`core/identity_admin.py`, `PLATFORM_ADMIN_EXISTS`).
- `reference/`, `.env` and `.local/` are ignored by Git; no file below `reference/` is tracked.

## Not verified

A server, HTTPS, a real sign-in, backup to real storage, monitoring as a whole, rollback between two releases, load, an independent review. See
[KNOWN_ISSUES_AND_REMAINING_WORK.md](KNOWN_ISSUES_AND_REMAINING_WORK.md).

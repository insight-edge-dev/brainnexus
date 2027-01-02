# Publishing: what is missing before the first pieces can go out

State 2026-12-26, found by reading the code and official pages only. Nothing was run, connected or published. **Publishing is OFF and stays OFF**; this file switches nothing on. Every change below is **PROPOSED (beyond RC4)**. The gates T19, T47, T50 and T51 still apply. `P/` = `apps/backend/src/brain_nexus/publishing/`. Line numbers are those of today; other files are being edited.

**Update 2026-12-27 (Mission 45).** Closed in code, tested against stand-ins only: gaps 1, 4, 5, 6, 7, 8, 10 and 11. Gap 2: the release by hand
exists for YouTube (closed by default); the live mode does not. Gap 3: the switch for connecting exists (off by default). Gap 9: title,
description and language come from the approved piece, subscribers are not notified; the category is not set. Open: 12, 13. What is left before a live upload:
[PUBLISHING_ACTIVATION_GUIDE.md](../../handover/PUBLISHING_ACTIVATION_GUIDE.md), section 2. The text below is the state before that.

## 1. The path today

(26 December; since 31 December Telegram and Facebook are built and off.) Enabled for planning: **WhatsApp Channels and YouTube** only. Off by scope: Instagram, X, Telegram, Google SEO. Excluded: Facebook. Website: waits for a scope decision (`P/platforms/descriptors.py:57-85`).

| Step | WhatsApp | YouTube |
|---|---|---|
| Approval | A signed-in person approves exactly the words and finished files (`HUMAN_PUBLICATION`) | the same |
| Approved piece becomes a job | Button "Plan exactly this piece" → `P/whatsapp/from_approved.py` | **missing** (gap 1) |
| Release by three people | `P/manual_release.py`; closed here, needs a server and `BN_MANUAL_RELEASE_ENABLED=1` | **missing** (gap 2) |
| Sending | A channel administrator posts by hand | Upload code is complete, but only the mock may run (`P/youtube/adapter.py:281`) |
| Receipt | Link of the update, recorded by the person who posted | Read back with `videos.list` (mock only) |

| First piece | Can go to | State |
|---|---|---|
| Educational graphic | WhatsApp | path complete, closed by default |
| Faceless Short, presenter Short | YouTube; also WhatsApp as one video | YouTube blocked by gaps 1 to 4 |
| Thumbnail 16:9 | YouTube, only together with a long 16:9 video | it is a cover, not a post; no long video is among the first four pieces |

Pieces of the paid test belong to an internal test client and can **never** be published (`from_approved.py:75`). The first real pieces must be made again for a real client.

## 2. Gaps, most important first

**Blocks YouTube completely**

1. **An approved piece cannot become a YouTube job.** The approval covers a combined hash of words and files (`production_script.piece_sha`). The adapter loads the video by the job's hash and requires the file to have that same hash (`P/youtube/adapter.py:285-289`): the combined hash ends as `ASSET_UNAVAILABLE`, the file's own hash as `ASSET_HASH_MISMATCH` (`P/engine/service.py:355`). No page creates a YouTube job either (`publishingApi` in `apps/frontend/src/lib/publishing-client.ts:166` has no create or start). *Change:* `P/youtube/from_approved.py` like the WhatsApp one; add `media_sha256` to the YouTube content, upload that file and keep the job hash = approval hash; a "Plan for YouTube" form next to `PlanWhatsApp`.
2. **No release and no live mode.** The gate answers `LIVE_PUBLISHING_OFF` to every live request (`P/gate.py:213`). A regulated brand is held even in the sandbox: the gate wants the role `release_human` on the approval itself (`gate.py:139`), content approvals never carry it (`core/approval_decision.py:405-409`). The descriptor names "manual" as YouTube's fallback (`descriptors.py:66`), but the manual release accepts WhatsApp only (`manual_release.py:123`, `gate.py:325`) and a real YouTube receipt is refused (`P/platforms/store.py:429`). *Change, smallest first:* let the manual release accept YouTube, so a person uploads in YouTube Studio and records the link. The API upload is the T51 change: needs an ADR, independent review, GO.
3. **A real channel cannot be connected on a server.** The real Google connection needs `BN_PROVIDER_REAL_ENABLED=1` (`P/youtube/transport.py:109`), the switch for paid providers. The server template fixes it at 0 (`infra/deploy/compose.yml:46`) and production refuses 1 (`config/settings.py:146`). *Change:* a separate switch for connecting and reading only (for example `BN_YOUTUBE_CONNECT_ENABLED`); uploads stay refused.
4. **A rehearsal can use up a real piece.** WhatsApp jobs with a real approval wait for a release (`service.py:423-426`); YouTube jobs do not. Once gap 1 is fixed, one click on "Run one sandbox attempt" would mark the job published (synthetic), and the same version is then refused as a duplicate. *Change:* apply the hold to both.

**Would publish something wrong or incomplete**

5. **The cover of a Short may be lost.** Google: set a Short's thumbnail only after `processingStatus` is `succeeded`. The adapter sets it directly after the upload (`adapter.py:410-417`). The status check that follows asks three times without a pause (`:260-269`), and the receipt counts as verified while the video is still processing (`:453-461`). *Change:* a waiting step in the workflow, then the thumbnail, then the receipt.
6. **Thumbnail and captions are not checked for approval, rights or test material.** Only existence, hash and size (thumbnail) or readability (captions) are (`adapter.py:290-309`). *Change:* both must be files of an approved piece; `media_status` and `rights_records` (use `youtube`) for every file, video included.
7. **The facts about the file are typed, not read.** Duration, size and type come from the request (`P/platforms/formats.py:101-103`); shape is not checked, so a 16:9 video passes as a Short. YouTube needs square or vertical, at most 3 minutes. *Change:* read width, height, duration, size and type from `media_assets`; refuse a wide Short; warn when a 9:16 cover is missing for a Short or the cover is not 16:9 for a long video (minimum 640 px).
8. **Declarations.** "Made for kids" and "altered or synthetic" must be decided (good, `adapter.py:170-179`), but no form asks. "No" to synthetic is refused only when the job hash is a known AI file (`service.py:274-281`); with gap 1 fixed it must look at the video file. **Paid promotion is never declared**: since 2026-11-16 an omitted value is no longer "no". *Change:* suggest "yes" for a realistic AI presenter; ask for paid promotion and send `paidProductPlacementDetails` (also in `part`, `upload.py:55`).
9. **Text fields.** Title (at most 90) and description exist in the piece's package (`production_b9c.py`, `production_script.description`) but nothing carries them to a job. The description has the risk notice, **not** "made with AI". Category, language and subscriber notification are not sent (`adapter.py:83-96`); Google notifies by default. *Change:* fill from the package, add the AI line before approval so that it is approved too, set category and language, notification off for the canary.

**Smaller**

10. **A real connection never shows as "authorized".** The database knows only `pending` and `authorized_synthetic` (`migrations/versions/0023_multi_client.py:112`), so confirming a real channel labels it synthetic. *Change:* a new state in a central migration.
11. **WhatsApp accepts PDF files** (`from_approved.py:25`), but WhatsApp says PDFs cannot be shared to a channel. *Change:* refuse them.
12. **Two places to connect YouTube.** The form on `/platforms` can never finish (`P/platforms/store.py:266-282`). Only Workspace, **Connections** works. *Change:* link there instead.
13. **Outdated documents.** `docs/sandbox/YOUTUBE_INTEGRATION.md`: section 7 says "core queue", it is the publisher queue; section 5 lists as open two points now confirmed: access ends after 7 days in *Testing*, and `youtube.upload` is enough for thumbnails. Its consent-screen steps lack phone verification of the channel. `M44_LAUNCH_RUNBOOK.md` row 16 (connect) cannot be done on the server before gap 3.

**Checked and in order:** requested permissions (upload, read, analytics; captions need `youtube.force-ssl` in addition), title 100 / description 5,000 / tags 500 characters, 256 GiB per video, 50 MB per thumbnail, 100 uploads a day, no double upload, scheduled time only with "private". Unverified Google projects may publish publicly since 2026-11-02.
**No official limit found** for WhatsApp Channels: text length, video size. The app says "pending"; the administrator checks the preview.

## 3. Connecting an account (owner)

**YouTube.** Steps 1 to 4 can be done now. Step 5 waits for gap 3; connecting only prepares, it publishes nothing.
1. youtube.com/verify: verify the channel by phone. Without it there are no own thumbnails and no videos over 15 minutes.
2. Google Cloud console: YouTube Data API v3 and Analytics API enabled; consent screen *External*; permissions `youtube.upload`, `youtube.readonly`, `yt-analytics.readonly`; the channel owner as test user.
3. In *Testing* the connection ends after 7 days. Before regular use press **Publish app** and apply for verification; until then Google shows a warning, at most 100 users.
4. OAuth client, type *Web application*, return address exactly `https://<host>/oauth/youtube/callback`. Put client ID, secret, return address and the 64-character token key into the server's secret files, never into chat or Git.
5. In the app: Workspace, add the YouTube account **with its property** (without one the gate refuses, `gate.py:183`), handle = the channel ID starting with `UC`. Then
   **Connections**, **Connect channel**, choose the right channel at Google, allow all three permissions. Compare the channel name shown.

**WhatsApp.** Nothing is connected and no password is stored. Create the channel in WhatsApp, make the publisher an administrator, add the account with its property in the Workspace, keep the link `https://whatsapp.com/channel/…` ready for the release.

**All other platforms:** nothing to do; the app refuses them until the scope is changed in writing.

## 4. First publication

**First WhatsApp, with the educational graphic**: the only complete path. Follow [M44_LAUNCH_RUNBOOK.md](M44_LAUNCH_RUNBOOK.md), all rows and the go/no-go list. YouTube comes second:

| # | Who | Step | Possible today |
|---|---|---|---|
| 1 | Owner | Server, T19 signed, people named, real client and brand | no |
| 2 | Author | Makes the Short again for the real client; all files real | no: real providers do not run on a server yet (runbook row 5) |
| 3 | Financial reviewer | Watches the whole video, reads title, description, notice and AI line; **approves for publication** | after 2 |
| 4 | Publisher | "Plan for YouTube": channel, cover, made for kids, synthetic content, paid promotion | no, gaps 1, 6 to 9 |
| 5 | Independent reviewer (T47) | Compares video, texts, declarations and channel; signs | no, gap 2 |
| 6 | Release approver (T50) | GO for this one video on this one channel | no, gap 2 |
| 7 | Publisher (T51) | One upload as **private**, in Studio or later by the app; waits until processing is finished; checks picture, sound, cover, labels | no, gap 2 |
| 8 | Publisher | Sets it to public once, records the link | no, gap 2 |
| 9 | Person on duty | Looks after 1 hour and after 24 hours. Something wrong: set it to private first, then report | after 8 |

Author, independent reviewer, release approver and publisher are different people. An AI takes none of these steps.
**Order of work:** gaps 1 and 4, then 5 to 9, then the manual YouTube release (2), then 3. All of it can be built and tested with the mock while publishing is OFF.

**Official pages read on 2026-12-26:** developers.google.com/youtube/v3 (`docs/videos`, `docs/videos/insert`, `docs/thumbnails/set`, `revision_history`), developers.google.com/identity/protocols/oauth2, support.google.com/youtube/answer/15424877, /72431, /171664 and /14328491, support.google.com/cloud/answer/15549945, faq.whatsapp.com/290544379966533.

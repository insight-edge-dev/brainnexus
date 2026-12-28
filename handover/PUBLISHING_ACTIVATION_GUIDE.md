# Publishing activation guide

2026-12-26. For the person or AI agent that takes over the deployment. **Nothing has been published, uploaded or connected so far. Public
publishing stays off until section 6 is fulfilled.** Setting names: `PRODUCTION_ENVIRONMENT_CHECKLIST.md`.

## 1. What is supported

| | State | Meaning |
|---|---|---|
| Plan, approve, schedule; content package for WhatsApp; receipts and history | **Supported** | works and is tested |
| WhatsApp Channel, posted by hand with a recorded release | **Supported, closed** | the switch stays `0` until ADR-0075 is accepted |
| YouTube: plan a video from an approved piece | **Supported** | works and is tested; nothing is uploaded |
| YouTube: connect a channel; release of one private upload by hand | **Built, closed** | two switches, both off (section 2) |
| YouTube: upload by the application, receipt, retry | **Built, tested against a stand-in for Google only** | refused everywhere (section 2) |
| YouTube analytics | **Built, tested against a stand-in only** | needs a connected channel |
| WhatsApp: one file, several pictures in a fixed order, or text only | **Supported, closed** | text only: no production format makes such a piece yet |
| Automatic posting to a WhatsApp Channel | **Unavailable** | WhatsApp offers no official interface for Channels |
| Unofficial WhatsApp gateway | **Experimental, development only** | refused on every server, can get a number blocked. **Never production-ready** |
| Instagram, Facebook, Telegram, X, website | **Unavailable** | refused by the program |

**Links.** Every page a publication links to must be recorded under Policy, **Destination verification**, and approved by another person. Without
that, planning is refused (`DESTINATION_NOT_REGISTERED`); if the entry is revoked later, the release and the gate refuse too.

**Results of a link (PROPOSED).** Under Policy a person registers a **journey**: one published piece, the page it links to, the consent to measure and
the last day. Clicks and results are recorded by hand with proof, or reported by a registered **reporting source** with a signed message. Each counts
once. The Analytics page shows reported, by hand and practice figures apart; no forecast is made. Reports from outside cannot arrive on a server yet:
the proxy publishes no webhook path, and the source's key must be given to the API alone (`BN_CALLBACK_KEY_…`, `docs/operations/CONFIGURATION.md`).

**Day limits and targets (PROPOSED, Mission 45).** On the calendar page an administrator of the client or a publisher sets, per channel and format,
how many pieces are wanted a week and how many may go out on one day of the channel. The publish gate keeps the day limit: a practice delivery is held
(`DAILY_LIMIT_REACHED`), and a work order for a release by hand is refused until another day. A piece counts from the moment a person holds its work
order, also while its result is unknown; "not posted" frees the place. Practice never uses up a real place. A target only compares; nothing is made
because of it. The day follows the time zone of the account; without one it is UTC.

**One time, not two.** A piece with a calendar entry has one time: moving the entry moves its open publication, cancelling it cancels both. Once
people have released a publication for a time, the entry cannot be moved under it. "Planned" and "prepared" are never shown as "published".

**Planning again.** A job belongs to exactly the version people approved. After a cancelled job the piece can be planned again. When the approval of a
piece ended (its words changed, or a mistake was found), its open job says "Needs a new approval", and after a new approval "Has to be planned
again": the publisher plans it on the page of the piece, and the old job ends by itself. What was sent, or may have been sent, is never planned again.

**A send that does not come back.** A person marks it as unknown in the Publishing tab. It is never sent again until **another** person has looked at
the channel and recorded what is there.

**Figures.** YouTube figures are kept in revisions: a later answer replaces the earlier one, an older or repeated one changes nothing. After 72 hours
they are shown as old. "Not reported" is never a zero. Each video is compared only with videos of the same channel and format over the same number of
days after its publication, and only if there are enough of them; a difference is a question for a planned comparison, never a cause. What a figure
counts is recorded under Policy, **Meaning of a figure**, and shown after another person has approved it.

On a server, a job that was typed by hand and has no human publication approval is delivered to the stand-in and gets a receipt marked
**synthetic**. Such a receipt is no proof of a post. Approved real pieces never go that way; they wait for a release.

## 2. YouTube: what is built and what stops it

| Part | State | Opened by |
|---|---|---|
| Connect a channel on a server | **built, off** (PROPOSED, Mission 45) | `BN_YOUTUBE_CONNECT_ENABLED=1` with `topology/compose.youtube-connect.yml` and `youtube-connect.env`, after a security review |
| Plan a video from an approved piece, with a preview of exactly what would be sent | **works** | – |
| Release by hand: a person uploads one **private** video in YouTube Studio and records its link | **built, closed** (PROPOSED, extends ADR-0075) | the same switch and gates as for WhatsApp (section 6) |
| Upload by the application | **refused** (`LIVE_PUBLISHING_OFF`, `REAL_SEND_REQUIRES_LIVE_GATE`) | not possible with a setting; see below |

Connecting is separate from publishing. With the connect switch the API can reach four things at Google only: exchange or renew a grant, end a
grant, and ask which channel it belongs to. Uploads, statistics and every other address are refused inside the program. Paid providers stay
off (`BN_PROVIDER_REAL_ENABLED=0`). The API alone gets the Google client and the key for stored grants; every worker refuses to start with
the switch, and `tools/ci/topology_check.py` (rule P16) checks the files.

**Prepared for a live upload and tested against the stand-in:** visibility read back; waiting until YouTube has processed the video (a Short gets
its cover only then); cover and captions; no second upload; a grant that can be ended. **Still missing for it:**

1. an accepted decision record for a live mode, and signatures for T19, T47, T50 and T51;
2. a live answer of the gate for one released job (`publishing/gate.py` refuses all of them today), and the engine and the adapter accepting a real connection for that job only;
3. a real receipt from the engine: today only a person's record counts as real;
4. a way out for the publisher worker, limited to Google's addresses, with a security review (`topology/compose.publisher.yml` has none);
5. reading statistics of a real channel: the connect switch does not allow it;
6. Google's own check of the project, and one real private upload that proves the behaviour the stand-in only imitates.

## 3. YouTube: preparation by the owner

Once, in the Google Cloud console:

1. Enable *YouTube Data API v3*, *YouTube Analytics API* and *YouTube Reporting API*.
2. Consent screen: type *External*, authorised domain = your domain, scopes `youtube.upload`, `youtube.readonly`, `yt-analytics.readonly`.
   Add `youtube.force-ssl` only for caption files.
3. OAuth client of type *Web application*, redirect address exactly:

   ```text
   https://<host>/oauth/youtube/callback
   ```

   The same text goes into `GOOGLE_REDIRECT_URI`. One different character, and connecting is refused.
4. While the app is "in testing", add every channel owner as a test user. Grants of such an app are commonly reported to end after 7 days
   (not verified here). For lasting use, publish the app and pass Google's verification.

For each of the three channels:

1. Verify the channel by phone (needed for own thumbnails and long videos).
2. In the application: Workspace, add the account with its brand and the channel ID (`UC…`, 24 characters).
3. The **channel owner** opens Workspace, **Connections**, connects the account, signs in at Google, picks the right channel and grants every permission.
4. A person confirms the channel. A channel can be connected only once in the whole installation; a different channel is refused (`CHANNEL_MISMATCH`).

## 4. YouTube: how it behaves

| Subject | Behaviour |
|---|---|
| Grant | stored encrypted; never shown or logged. Access is renewed by itself. If Google refuses, the account shows `needs_reauth` and the owner connects again |
| Revoke | in Connections; also possible in the Google account of the owner |
| Visibility | always sent explicitly. First upload: **private**. It is read back; more visible than approved goes to a person (`PRIVACY_MORE_OPEN_THAN_APPROVED`) |
| AI declaration | a piece made with AI must declare it, else `SYNTHETIC_MEDIA_NOT_DECLARED` |
| Scheduling | the workflow waits until the planned time and survives a restart |
| Receipt | written only after YouTube reports the video on the right channel |
| No duplicates | same file, channel and version upload once. An unclear end is checked at YouTube first and never sent again blindly |
| Interrupted upload | continues where it stopped; a failed cover or caption never causes a second video |
| Stuck job | `RECONCILE_REQUIRED`: use **Reconcile** in the Publishing tab; if it stays unclear, a person looks in YouTube Studio and records what is true |
| Quota | default 10,000 units and 100 uploads a day for the Google project |

First real check, only after section 6: one approved video, uploaded as private; compare title, channel, visibility, cover and receipt; run
the same job again and see that no second video appears; revoke and see that the next upload is refused.

## 5. WhatsApp Channels: posting by hand

For each of the seven channels: create it, make the person who posts an administrator, add the account with its brand in Workspace, and keep
its link `https://whatsapp.com/channel/…`. No password, key or connection is stored.

| Step | Page or address (`/sandbox/v1` before each) | Who |
|---|---|---|
| 1 Plan | "Plan for WhatsApp" on the approved piece; `POST /whatsapp/jobs/from-approval` | publisher |
| 2 Ask for release | `POST /whatsapp/jobs/{job_id}/release` | publisher |
| 3 Independent review, valid 72 hours | `POST /whatsapp/releases/{release_id}/review` | `release_reviewer` (T47) |
| 4 GO for this one post, valid 4 hours | `POST /whatsapp/releases/{release_id}/go` | `release_human` (T50) |
| 5 Open the work order and post by hand | `POST /whatsapp/releases/{release_id}/place` | publisher, channel administrator (T51) |
| 6 Record the post | `POST /whatsapp/releases/{release_id}/receipt` | the same person |
| Not posted, or stop | `…/not-placed`, `…/revoke` | |

- Post only from a package that does **not** say `DO NOT POST`, with exactly its words and file.
- Steps 3, 4 and 5 need three different people, none of whom made the content. The two release roles need two-step sign-in and must be named
  in `BN_AUTH_ADMIN_ASSIGNABLE_ROLES` before an administrator can give them.
- One release at a time in the whole installation. A posted file is never released again for that channel.
- If the person is not sure whether the post went out, they look in the channel first and then record "posted" or "not posted".

### The same way for YouTube (private upload by hand)

Same steps, people, roles and time limits, with `/youtube` instead of `/whatsapp` in the addresses. What differs:

- Plan: "Plan for YouTube" on the approved piece. The person answers three questions (made for kids, altered or synthetic, paid promotion), sees the
  preview and plans exactly that. Words and files come from the approved piece and cannot be typed.
- Ask for the release with the link `https://www.youtube.com/channel/UC…`.
- Upload in YouTube Studio as **private**, with the title, description, cover and settings of the package.
- Record the link of the video and confirm that it is private. The application checks the form of the link and that no video, file or release is used
  twice. It cannot look at YouTube: whether the video is there is what the person states.
- The piece then shows "Uploaded as private", not "Published". Making it public is a separate decision, not covered by this release.

## 6. The gates

| Gate | Requires | Who |
|---|---|---|
| T19 | staging runs on a real server and is tested there | lead developer and independent tester |
| T47 | independent review of the release | a person who built neither the product nor the content |
| T50 | written GO | a named release approver |
| T51 | one single controlled post, checked with its receipt | owner chooses the channel, the publisher posts |

They need named people. No command, setting or AI agent can stand in for a signature. To open the WhatsApp way: T19 done → ADR-0075 accepted in
`DECISIONS.md` by an independent reviewer → `BN_MANUAL_RELEASE_ENABLED=1` in `backend.config.env` → restart the API → section 5 for one post.

It also needs a real, approved piece. A server cannot make one today (`PROVIDER_CONFIGURATION_GUIDE.md`, section 9), and test pieces are refused.

To stop everything: set `BN_MANUAL_RELEASE_ENABLED=0` and restart, revoke the open release, and use the emergency stop of the account.

## 7. Tested

Mission 45 added `test_m45_youtube_release.py`, `test_m45_youtube_connect.py`, `test_m45_whatsapp_files.py`, `test_m45_progress.py`,
`test_m45_client_view.py`, `test_m45_migration_0064.py`, `test_m45_conversions.py`, `test_m45_unknown_result.py`, `test_m45_piece_performance.py`,
`test_m45_format_settings.py`, `test_m45_plan_again.py` and `apps/frontend/e2e/connected-m45-publishing.spec.ts`. The numbers below are older.

373 targeted tests passed on 2026-12-26 on the development computer, with stand-ins for Google and WhatsApp. No test reached a real platform.
Main files in `apps/backend/src/brain_nexus/tests/`: `test_m39_yt_api.py`, `test_m44_youtube_wire.py`, `test_m44_publisher.py`,
`test_m44_from_approved.py`, `test_m44_manual_release.py`.

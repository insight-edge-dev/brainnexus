# Publishing activation guide

2026-12-28. For the owner, the operator of the server and the people who release. **Nothing has been published, uploaded or connected so far, and every
switch is off.** Names of settings: `PRODUCTION_ENVIRONMENT_CHECKLIST.md`, `docs/operations/CONFIGURATION.md`.

An installed server can upload approved videos to YouTube by itself once the people below have recorded their decisions. No change of the program is needed
at that moment. The rules are **PROPOSED** (ADR-0083) until the owner accepts them. They were tested with a stand-in for Google; no test reached YouTube.

## 1. What is supported

| | State | Opened by |
|---|---|---|
| Plan, approve, schedule; packages; receipts and history | **works** | – |
| YouTube: connect a channel | built, off | `BN_YOUTUBE_CONNECT_ENABLED=1` after a security review (step 2) |
| YouTube: the application uploads, at the planned time, with receipt and recovery | built, off | `BN_YOUTUBE_PUBLISH_ENABLED=1` **and** everything in sections 3 to 5 |
| Rules and emergency stop of each channel | works; without rules nothing goes out by itself | section 6 |
| YouTube: ordinary videos on a standing permission | built, off: needs the switches of this page, the AI review of the brand and part 4 of the amendment | section 6 |
| WhatsApp: finished updates handed over without a GO for each | built, off, needs the same | sections 6 and 9 |
| YouTube: figures of a connected channel | built, off | the same switch as uploads |
| YouTube: one private upload by hand | built, off | `BN_MANUAL_RELEASE_ENABLED=1` (section 9) |
| WhatsApp Channel, posted by hand with a recorded release | built, off | `BN_MANUAL_RELEASE_ENABLED=1` (section 9), the signed release and its record for WhatsApp (sections 3 and 5). It needs nothing of Google |
| Automatic posting to a WhatsApp Channel | **not possible** | WhatsApp offers no official interface for Channels |
| Unofficial WhatsApp gateway | development only | refused on every server; it can get a number blocked |
| Telegram channel, Facebook Page: the application posts (PROPOSED) | built, off; tested with stand-ins only | section 12 |
| Instagram, X, website | not available | refused by the program |

`BN_LIVE_PUBLISHING` and `BN_YOUTUBE_REAL_TRANSPORT` stay `0`: the templates of the server fix them, and the publisher worker refuses to start with another value. They are not the way.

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

## 2. What Google asks for (read on 28 December 2026)

| Fact | Source |
|---|---|
| **Uploads of a project that Google has not checked are no longer locked as private** (change of 2 November 2026; from July 2020 until then they were). Some copies of Google's pages still show the old rule. If YouTube does keep a video private, the application shows "kept private by YouTube" and never calls it public | [revision history](https://developers.google.com/youtube/v3/revision_history), [quota and audits](https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits) |
| Without an audit: 100 uploads a day for the whole project, 10,000 units a day for everything else together. More needs Google's audit. The day begins at midnight Pacific Time | same page, [costs](https://developers.google.com/youtube/v3/determine_quota_cost) |
| While the consent screen is of type External and in status **Testing**, every grant ends after **7 days**: the channel has to be connected again each week | [OAuth 2.0](https://developers.google.com/identity/protocols/oauth2) |
| A grant also ends when it was not used for six months or when its owner takes it back | same page |

Once, by the owner, in the Google Cloud console:

1. Make a project. Enable *YouTube Data API v3*, *YouTube Analytics API* and *YouTube Reporting API*.
2. Consent screen: type *External*, authorised domain = your domain, scopes `youtube.upload`, `youtube.readonly`, `yt-analytics.readonly`; `youtube.force-ssl` only
   for caption files. For lasting use set the status to *In production* and pass the verification Google asks for. While it is *Testing*, add each channel owner as
   a test user.
3. OAuth client of type *Web application* with exactly this redirect address: `https://<host>/oauth/youtube/callback`.
4. Give project ID, client ID and client secret to the operator, for the form of the server. Never into the repository, a ticket or a chat.

For each channel: verify it by phone (own covers, long videos), and add the account with its brand, property and channel ID (`UC…`) in Workspace.

## 3. Switch it on (operator)

A security review of the way out comes first. Docker cannot limit the publisher worker to Google; the firewall of the server must. It needs `oauth2.googleapis.com`,
`www.googleapis.com`, `youtubeanalytics.googleapis.com` and `youtubereporting.googleapis.com`. They share Google's addresses, so the rule allows port 443 to the ranges Google
publishes for its own services, and DNS, and rejects everything else: `sudo bash infra/deploy/host/publisher_firewall.example.sh`, once. After step 2 and `$I files …`, before
`$I start`: `sudo bn up --no-start --no-deps worker-publisher && sudo brain-nexus-publisher-firewall network`. `sudo brain-nexus-publisher-firewall check` shows at any time whether
it is in force; it also holds after a restart of the server.

1. The signed release manifest (owner; the key stays with the owner, only its public part is in `infra/deploy/release/signers.json`):

   ```bash
   python tools/release/manifest.py build --out ../activation
   python tools/release/manifest.py sign ../activation/release-manifest.json --key <key file outside the repository> --key-id <name>
   python tools/release/manifest.py verify ../activation/release-manifest.json
   ```

   Both files, `release-manifest.json` and `release-manifest.json.sig`, go into `/root/brain-nexus-setup/activation`.
2. In `/root/brain-nexus-setup/server.env`: `BN_YOUTUBE_CONNECT_ENABLED=1`, `BN_YOUTUBE_PUBLISH_ENABLED=1`. The second switch is refused without the first.
   The Google app is entered by the Super Admin on the page **Providers**, or in this file (`GOOGLE_PROJECT_ID`, `GOOGLE_CLIENT_ID`,
   `GOOGLE_CLIENT_SECRET`: all three or none).
3. ```bash
   cd /srv/brain-nexus/release; I="sudo bash infra/deploy/host/install.example.sh"
   $I files /root/brain-nexus-setup/server.env && $I check && $I start && $I health
   ```

   `health` ends with `ok    worker publisher takes work`. **Nothing is uploaded by this.** Workspace, Connections now says for each channel what is still missing
   and who can give it.

What the switch starts: `topology/compose.publisher.yml` with `compose.youtube-publish.yml`. The publisher worker alone gets a way out, the Google client and the key
for the stored grants (`secrets/publisher.env`), and no key of another provider. It reads the finished videos and cannot change them. The API gets the switch to say what
is missing; it never uploads.

**Together with Cloudinary.** The worker reads videos from the disk of the server, where every file stays also when finished media is kept at Cloudinary. It needs no Cloudinary key.

## 4. Connect the channel (channel owner)

1. The channel owner opens Workspace, **Connections**, connects the account, signs in at Google, picks the right channel and grants every permission.
2. Another channel than the recorded one is refused. A channel is connected only once in the whole installation.
3. Switches of the brand: YouTube and "analytics" on for the property. Set the day limit, the posting times and the word on the audience of the channel: a real upload
   waits while one of them is unknown.

## 5. The people, and the single first upload

| Step | Where | Who |
|---|---|---|
| Record the release: client, brand, property, YouTube, and three different people | page **Releases** | a platform administrator |
| Launch check of the brand (W25), after this release was built | page **Runs**, "Before a launch" | a person of the team |
| **T19** the test on the staging server is passed | page **Releases** | the first named person |
| **T47** the independent check is passed | page **Releases** | the second named person: did not build it and gives no GO |
| Start the trial | page **Releases** | the same independent person |
| Plan one approved video, visibility **private** | page of the piece, "Plan for YouTube" | publisher |
| Ask for its release: "The application, at the planned time" | Publishing tab of the piece | publisher who did not make the piece |
| Independent review of this one video | same place | `release_reviewer` |
| **T50** GO for exactly this file, words, channel, visibility and time | same place | `release_human`, a third person |
| **T51** the upload | the publisher worker, at the planned time | nobody presses anything |
| Look at the video in YouTube Studio, write down what was seen, record the trial as passed | page **Releases** | the person of T19 |

- T19 and T47 name a signed record and its checksum on the page Releases; made-up or test records are refused. For the review and the GO of a video the application writes the record itself.
- The records count for **one build and one place**. A new signed release needs T19, T47, a new trial and one new private first upload.
- One trial at a time in the whole installation, and one open release at a time. An open release for a planned video also makes a WhatsApp release or hand-over wait.
- A release is asked for at most 68 hours before the planned time. The GO lasts until 4 hours after it. If file, words, channel, visibility or time change, it needs a new GO.
- The two release roles need two-step sign-in. **A Super Admin** gives them on the team page of the client, also with an invitation; an administrator of the client cannot. One person never
  holds both (since Mission 48, migration `0135_release_roles`). No setting on the server is needed. For somebody who signs in at the sign-in provider, its groups must give the same role.
- Whoever has to act next reads it in the notifications of the client: planned and needs its release, waits for the review, waits for the GO, post it now. Nothing is sent by e-mail.
- Until the trial is recorded as passed, the second upload of the place waits, whatever was released.

After that, each further video needs its own request, review and GO, or section 6. The next channel or brand starts at the top of this table.

## 6. Rules of a channel, and ordinary pieces on a standing permission

Workspace, Connections, **"What may go out on each channel"**. Two forms, each saved once:

**1. The rules** (`release_human`): languages, categories, days and hours on the clock of the channel, lowest score of the quality check, approved logo, days a piece stays
usable, number of tries. How many go out on one day, the shortest gap and the quiet hours stay in the content calendar. A change is a new version; old ones are kept. The
rules are checked right before each upload and each hand-over, also when the piece has a GO. **"Stop this channel now"** holds everything at once; any person with a release role
can press it. Saving the rules opens the channel again.

**2. The standing permission** (`release_human`, after the first real post of the channel): short or long videos, or the updates of a WhatsApp Channel; visibility; how many on
one day (1 to 20); a reason; and one confirmation. A number in all, an end date and a single automation are possible, not needed: without them it counts until a person ends it.
It holds for the main category the brand has at that moment. No file or checksum is typed; the application writes the record. It is never changed, only ended ("End it now").

A video goes out on it only if **all** of this is true at the moment of sending: the first upload is passed; it was planned for a time after the permission was given and is at most
4 hours late; channel, format, visibility, category and rules fit; the number is not used up; the person who gave the permission did not make, plan or automate it; its rights are
cleared; and **the AI review has passed exactly this file, and its result is still current**. Regulated content, paid promotion, content for children, an undeclared answer
or an unclear risk always need a GO of their own.

**What is asked every time**, in `publishing/routine_verdict.py`:

| Question | Answer now | Effect |
|---|---|---|
| Has the AI review passed this version? | no, until the brand has it switched on: page of any automation of the brand, **"Check by AI agents"**. A spoken piece also needs one person who listened to it | nothing goes out on a standing permission |
| Is part 4 of the amendment in force? | no, until the founder, L00 and L06 recorded it (below) | a person approves each piece for publication, **and nothing is sent on the permission alone**: an approved video is planned by the worker at its calendar time (if that is less than two hours ahead: about a day later), then needs its own request, review and GO before that time (section 5). With yes, an ordinary piece is planned and sent without that |
| May a regulated piece go to the countries of this channel? | the rules for financial content answer; no while the compliance check of exactly this piece has not passed | it waits, and says why |

**The AI Governance Center** (Platform, `/platform/ai-governance`) holds what this rests on:

1. **Rules for what pieces say.** A Super Admin writes them for each subject and language, for everybody, one client or one brand; for financial rules another person approves. Until
   a rule is approved, every piece the agents check waits for a person.
2. **Changes of the specification.** Each person signs in with an own account and records an own answer about the same file: the founder decides each part; L00 (who may be the
   founder) and L06 (always another person, who built nothing of this software) record their reviews. Then one person confirms the evidence of a part once. AI sessions are refused.
   "Withdraw" counts at once.
3. **Money for these looks.** Three agents also read each new version of the software. They ask a model only after a Super Admin allowed an amount; without it people check alone.
4. **People with a duty.** Who builds, checks and lets go of a release until somebody ends it. It counts only while part 5 of the amendment is in force.

## 7. How an upload behaves

| Subject | Behaviour |
|---|---|
| Checked again | right before each request that counts: switch, signed build, T19, T47, trial, open incidents, channel, GO or standing permission, approval, rights, links, stops, limits |
| Not at its time | a video whose time passed while no worker ran is held until a person chooses a new time |
| Receipt | written only after YouTube reports the video on the right channel; visibility is read back |
| Broken connection | continues where it stopped; a failed cover or caption never causes a second video |
| Unclear end | never sent again. It is looked up at YouTube by itself. If it stays unclear, a person looks in YouTube Studio and **another** person confirms what is there |
| No duplicates | one file goes to one channel once, also across releases by hand and by the application |
| Grant | stored encrypted, never shown. If Google refuses it, the account asks to be connected again |
| AI declaration | a piece made with AI must declare it |
| Private stays private | "Uploaded" is not "published". Making a private video public is a separate decision of people |

**Figures.** Every six hours the worker reads the figures of each connected channel: the last 28 days, the 28 before, and the first 7 and 28 days of each video. They reach the
Analytics page, the comparison of pieces and what became of an observation, marked as real. Nothing is changed because of them without a person.

## 8. Stop

| To stop | Do |
|---|---|
| one video | take back its release, or cancel the job. Once sending began this works only while nothing can exist on YouTube |
| all videos on a standing permission | "End it now" at the channel |
| everything on one channel | "Stop this channel now", also for what has a GO |
| YouTube, a brand or everything | the emergency stop; or open an incident: uploads of that place are held until it is closed |
| the whole function | `BN_YOUTUBE_PUBLISH_ENABLED=0` in the form, then `$I files …`: the publisher worker is stopped and removed |
| the grant of a channel | Connections, or the Google account of its owner |

## 9. WhatsApp Channels: posting by hand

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
- Steps 3, 4 and 5 need three different people, none of whom made the content. The two release roles need two-step sign-in; a Super Admin gives
  them on the team page of the client (section 5).
- One release at a time in the whole installation. A posted file is never released again for that channel.
- The link of the channel is typed only the first time. The receipt is the link of the post; no time or note is needed.
- If the person is not sure whether the post went out, they look in the channel first and then record "posted" or "not posted".

### After the first post: take over and post

With the rules and a standing permission of section 6, steps 2 to 5 become one. In Workspace, Publishing, **"Ready to post on WhatsApp"** lists the finished updates and says why
another one waits. The publisher presses "Take it over", gets the words and files, posts them on the phone, and gives the link: "I posted it". The person who posts is not the one who
gave the permission or made the update. One at a time. `GET` and `POST /publishing/hand-overs`.

### The same way for YouTube (private upload by hand)

Same steps, people, roles and time limits, with `/youtube` instead of `/whatsapp` in the addresses. What differs:

- Plan: "Plan for YouTube" on the approved piece. The person answers three questions (made for kids, altered or synthetic, paid promotion), sees the
  preview and plans exactly that. Words and files come from the approved piece and cannot be typed.
- Ask for the release with the link `https://www.youtube.com/channel/UC…`.
- Upload in YouTube Studio as **private**, with the title, description, cover and settings of the package.
- Record the link of the video and confirm that it is private. The application checks the form of the link and that no video, file or release is used
  twice. It cannot look at YouTube: whether the video is there is what the person states.
- The piece then shows "Uploaded as private", not "Published". Making it public is a separate decision, not covered by this release.

## 10. The gates

| Gate | Requires | Who |
|---|---|---|
| T19 | staging runs on a real server and is tested there, with this release | lead developer and independent tester |
| T47 | independent review of the release | a person who built neither the product nor the content |
| T50 | written GO | a named release approver |
| T51 | one single controlled upload or post, checked with its receipt | owner chooses the channel |

They need named people. No command, setting or AI agent can stand in for a signature. For posting by hand (section 9): the release signed by the owner (section 3, step 1), a record on the
page **Releases** for exactly this client, brand, property and WhatsApp with T19 and T47 passed and its trial started (section 5), ADR-0075 accepted in `DECISIONS.md`, and
`BN_MANUAL_RELEASE_ENABLED=1` in the form. Without the record the work order is refused (`RELEASE_NOT_CLEARED`). Only one trial runs at a time: record the one of WhatsApp as passed
before the one of YouTube starts, or the other way round. For uploads: section 5, and ADR-0083 accepted.
Whether an ADR is accepted is for people to keep; the program does not read it.

It also needs a real, approved piece ([REAL_CONTENT_ACTIVATION.md](REAL_CONTENT_ACTIVATION.md)). Test pieces are refused.

## 11. Tested, and not tested

Tests in `apps/backend/src/brain_nexus/tests/`: `test_m47_routine_publishing.py` (rules of a channel, pieces without a person, hand-over), `test_m47_application_uploads.py` (the rules of a server, with a stand-in for Google: every single missing gate, trial, standing
permission, unclear end, another client), `test_m47_publish_topology.py`, `test_m47_migration_0127.py`; before that `test_m44_manual_release.py`, `test_m45_youtube_release.py`,
`test_m45_youtube_connect.py`, `test_m39_yt_api.py`, `test_m44_youtube_wire.py`, `test_m44_publisher.py`.

**Not tested, because it needs people and Google:** a real grant, a real upload, real figures, the firewall of the server. The first private upload of section 5 is that test.

## 12. Telegram channels and Facebook Pages (PROPOSED)

Built on 31 December 2026 and tested with stand-ins for both platforms. No test reached Telegram or Meta. People, gates, signed release, GO, rules of a channel and emergency
stop are those of sections 3 to 6 and 8. A Facebook post can first be made unpublished, seen only by the people who manage the Page. Telegram has nothing like it: the one controlled post
(T51) is seen by every subscriber, so use a channel made for the trial.

| | Telegram | Facebook |
|---|---|---|
| The channel owner prepares | A bot made with Telegram's `@BotFather`, added to the channel as an administrator who may post | A Facebook Page, and a person with the right to create content there |
| The owner of the installation prepares | nothing | An app at Meta with `https://<host>/oauth/facebook/callback` as redirect address. For Pages of people without a role in that app: Meta's Business Verification and App Review for `pages_show_list`, `pages_manage_posts`, `pages_read_engagement`, and `read_insights` for figures |
| Entered in the application | the key of the bot, by the person who connects the channel | App ID and App secret under Guardian, Providers |
| Switches in `server.env` | `BN_TELEGRAM_CONNECT_ENABLED=1`, then `BN_TELEGRAM_PUBLISH_ENABLED=1` | `BN_FACEBOOK_CONNECT_ENABLED=1`, then `BN_FACEBOOK_PUBLISH_ENABLED=1` |
| Firewall of the upload program | `publisher_firewall.example.sh telegram` | `publisher_firewall.example.sh facebook` |

Steps:

1. `sudo bash infra/deploy/host/publisher_firewall.example.sh telegram facebook`, naming only the platforms that are used. Then the switches, and `install.sh switch FORM`. The last
   lines of `health` say whether the upload program may reach each platform.
2. A Super Admin opens the platform on the page **Platforms**. Until then nobody can connect a channel there and nothing goes out.
3. Add the account with its brand and property in Workspace, then connect it under **Connections**. The application asks the platform which channel it is and whether it may post there.
4. Record the release for this client, brand, property and platform (section 5), and make the one controlled post.

**When an answer is lost.** The application never repeats such a post by itself. Facebook is asked whether the post is there. Telegram offers no way to ask, so a person looks in the
channel and records the link, or that nothing is there.

**Meta's review takes as long as Meta needs**, and nothing here can speed it up. Until it is granted, only Pages of people with a role in the app can be connected.

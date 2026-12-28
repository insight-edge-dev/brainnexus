# Provider configuration guide

2026-12-26. For the person or AI agent that takes over the deployment. Key names and files: `PRODUCTION_ENVIRONMENT_CHECKLIST.md`.

## 1. What works where

| | Development computer | Staging server | Production server |
|---|---|---|---|
| Real provider calls | **Yes**, capped, after the owner's typed decision | **No.** The program allows it, the server files switch it off (`BN_PROVIDER_REAL_ENABLED: "0"`, enforced by `tools/ci/topology_check.py`, rule P7) | **No.** The program refuses to start with any other value (Production HOLD) |
| Worker that places real orders | Yes (`generation`) | No, it refuses every server | No |
| Purpose the database accepts | `development_test` | `staging_evaluation` | none exists yet |

Installing the keys on a server switches nothing on. **Do not change the switch, the P7 rule or the HOLD check to "make it work".**
Real generation on a server is unfinished engineering plus the gates T19, T47 and T50; the ordered list is in section 9.

Already tried with real money on the development computer (owner, 2026-12-26): USD 3.42 in total (HeyGen 1.90, OpenAI 1.473,
ElevenLabs 0.048). The four pieces came out; the owner rejected their creative quality. The reworked versions await the owner's decision.

## 2. Rules for every provider

- **Order of checks:** owner's verification of models and prices → provider approval → spending limit → GO → rights → order.
  One missing step refuses the order, and nothing is sent.
- **Only a person can activate.** The commands ask for a typed sentence in a real terminal and refuse AI and CI sessions. An AI agent
  may run `readiness`, `estimate`, `--check` and `--stop`, never the decision. Do not work around this.
- **Prices:** `model_id` and rates start empty and marked `PENDING_OWNER`. Without a verified price the order is refused (`COST_UNKNOWN`).
  The owner reads the price in the signed-in account and enters the most they accept.
- **Limits for tests:** USD 10 each for OpenAI, ElevenLabs and HeyGen (HyperFrames shares HeyGen's). They count over all development tests
  ever made and never start again.
- **Retries:** at most three attempts, and only when it is certain that nothing was charged. An order with an unclear charge is never sent
  again; the billing approver settles it with `reconcile`. The same need has the same key, so it is bought once.
- **Automatic stop:** limit reached, unclear charge, three provider failures in a row, cost above the reservation, or changed prices or accounts.

## 3. Development: `activate-benchmark`

Windows: `.\dev.ps1`; Git Bash: `./dev.sh`. The person who owns the account types these commands.

| Step | Command | Who | Effect |
|---|---|---|---|
| 1 | `activate-benchmark --new` | anyone | copies the empty form to `.local/benchmark_approval.json` (never committed, no key in it) |
| 2 | `activate-benchmark --read-accounts` | person | reads plan, voices, presenters and prices; free |
| 3 | fill in the form | owner | names, accepted prices, limits, four rights questions |
| 4 | `activate-benchmark --stage smoke --check` | anyone, offline | what is missing and the highest possible cost |
| 5 | `activate-benchmark --stage smoke` | **owner** | shows everything, asks for one sentence, prints the start command |
| stop | `activate-benchmark --stop` | anyone | ends all paid orders at once |

`--guided` asks the questions of steps 2 to 5 one after another. `--again D01,D06` makes finished pieces anew and **pays again**.
Highest cost: small stage USD 5.02; all 18 pieces USD 19.68; the pending rework of four pieces USD 6.52. The permission ends after 7 days.
Results: `http://127.0.0.1:3100/benchmark`. Everything from this mode is refused for publishing (`DEVELOPMENT_TEST_OUTPUT`).

## 4. Staging: three people (prepared, not usable on a server yet)

For `<provider>` = `openai`, `elevenlabs`, `heygen` or `cloudinary`:

| Order | Command | Who |
|---|---|---|
| 1 | `./dev.sh <provider> prepare-config` | operator |
| 2 | `./dev.sh <provider> owner-verify` | account owner |
| 3 | `./dev.sh <provider> authorize` | account owner |
| 4 | `./dev.sh <provider> billing-approve` | independent billing approver: not the owner, not the operator; at most USD 10, at most 7 days |
| 5 | `./dev.sh <provider> go` | account owner, not the operator; at most 24 hours |
| Check | `./dev.sh <provider> readiness --db` | anyone; no call to the provider |
| End | `./dev.sh <provider> revoke --what ALL --reason …` or `kill --reason …` | anyone |

Each command shows its parameters with `--help`. The server images contain `apps/backend/scripts/openai_activation.py --provider <provider>`, not `dev.sh`.

## 5. The providers

### OpenAI: scripts and pictures

- Key `OPENAI_API_KEY`. Models and prices: `.local/providers.json`, template `apps/backend/config/providers.example.json`;
  candidates with sources: `apps/backend/config/openai_models.example.json`.
- Text: `gpt-6.2-sol`, planned with USD 2.00 (input) and USD 10.00 (output) per million tokens.
- Pictures: candidate `gpt-image-2.6-sunburst`, high quality, planned with at most USD 0.075 each.
- Check the prices again on the signed-in account before every new decision.

### ElevenLabs: narration

- Key `ELEVENLABS_API_KEY`; voices `ELEVENLABS_VOICE_ID_EN`, `ELEVENLABS_VOICE_ID_HI`; model `ELEVENLABS_MODEL_ID`, default
  `eleven_multilingual_v2` (English and Hindi, at most 10,000 characters per order).
- Planned with USD 0.08 per 1,000 characters. Free check by a person: `./dev.sh elevenlabs voice-check`.
- **Decision needed now: the English voice Bella ends.** ElevenLabs states that its default voices expire on 31 December 2026. After that
  day the application refuses Bella unless a new account reading still finds the voice. The owner chooses a lasting English voice (sign ∞
  in the Voice Library), then reads the accounts again and saves it in the Avatar & Voice Studio. Anjali (Hindi) has 730 days' notice.

### HeyGen: presenter clips

- Key `HEYGEN_API_KEY`. It uses the **prepaid API balance**; a Creator or Pro subscription does not pay for API calls. The balance ends after 12 months.
- HeyGen shows "from" prices only, so the owner's figure is the maximum:

| Engine | From | Planned at most |
|---|---|---|
| Avatar 6, 1080p, per second | USD 0.05 | USD 0.10 |
| Avatar 3, 1080p, per second | USD 0.01 | USD 0.04 |
| Video 1, 768p, per second | USD 0.02 | USD 0.06 |
| HyperFrames, 1080p, per minute | USD 0.15 | USD 0.60 |

- Open: does HeyGen bill seconds or started minutes? The form asks (`heygen_billing_step_seconds`, 1 or 60). With 60 the test is refused.
- A clip is collected by asking HeyGen repeatedly. The webhook route exists, but the proxy does not publish it.
- A presenter needs a consent record for the brand. A real person's likeness needs that person's signed consent.

### HyperFrames: motion graphics

HyperFrames is an engine of HeyGen (`hyperframes-render`): same key, balance and limit, no installation. It is used only when it is
selected; the default is the application's own engine. Figures in it come only from approved facts. It has not been tried with real money.

### Cloudinary: private media storage

- Keys `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`. Use an environment of its own: the secret covers all of it.
- Files are stored as `authenticated`: nothing opens without a signature, and people get the media through the application, never by a
  permanent Cloudinary address.

**On a server** (built in M47, never tried with the real service from a server). `install.sh` is the installer of
[DEPLOYMENT_HANDOVER.md](../DEPLOYMENT_HANDOVER.md):

1. `BN_CLOUDINARY_ENABLED=1` in section 6 of the form, then `install.sh files`, `check`, `start`. The three keys: a Super Admin enters them on
   **Guardian, Providers** (section 8a), or they stand in section 7 of the form, all three or none.
2. **Once:** the Super Admin opens **Platform, Media Storage** and presses "Connect": the number of uploads, the space, the largest file and the
   reason. The person states that the plan of this account costs nothing extra; a plan that can charge is not supported. It counts until somebody
   stops it. The same page shows what is used, sets new limits and stops new uploads.
3. The same at the terminal, for whoever runs the server: `install.sh cloudinary`, `cloudinary-status`, `cloudinary-stop`.

What to know:

- **Every file stays on the server's disk.** Cloudinary is a second, private place for finished media. It frees no disk space.
- **It works by itself.** Within minutes the finished files of every real piece are stored there, also while the piece waits for its approval. Nobody
  confirms a file, and storing approves nothing. Pieces of the last 30 days that were made before the connection follow too; for older approved ones
  use the media library, tab "Uploads and checks", button "Collect approved files and upload".
- **An upload that failed goes on by itself**: ten minutes later, then after longer waits, up to forty times. After that a person has to ask again.
- **"Compare records with files"** on that tab also asks Cloudinary what it holds and names what is missing there. It repairs nothing.
- **One file for good**: delete it in the media library, ask for removal, then "Remove permanently". On a server it goes from both places. After the
  retention time a file is no longer shown, but nothing is erased by itself.
- **Switching on or off loses nothing.** After switching off, everything is read from the disk. A file that is missing or damaged on the disk is
  read from Cloudinary while the store is on, and written back. There is no command that brings everything back.
- **The nightly backup holds the disk, not Cloudinary.** It says how many files are also there and how many have no copy on the disk.
- **Deleting a client** deletes its files in both places. While the store is switched off, such a deletion waits and says so.
- The keys are in the API and, with real content, in the generation worker. No other program has them.

**On a development computer:** `./dev.sh cloudinary prepare-config --tenant <client>` writes a switched-off settings file, selected with
`BN_MEDIA_STORE_BACKEND=cloudinary` and activated as in section 4. Free check by a person: `./dev.sh cloudinary check`.

### YouTube Analytics

Reads views, watch time, subscribers, likes, comments and shares, plus impressions from the Reporting API. Scope
`yt-analytics.readonly`, given when the channel is connected (`PUBLISHING_ACTIVATION_GUIDE.md`). Built and tested against a stand-in only.
A missing value stays "not reported"; it is never shown as 0. The results are proposals that a person decides about.

## 6. Voices and presenter chosen by the owner

| | Choice | Where it is set |
|---|---|---|
| English voice | Bella, only until 2026-12-31 | `apps/backend/config/studio_initial_preferences.json`, used once at the first import |
| Hindi voice | Anjali | same |
| Presenter for the test | Kavya Indoor Front (`Kavya_standing_indoor_front`), works with Avatar 6 and Avatar 3 | test form only; not a product default |

After the first import the choice is made in the application: Avatar & Voice Studio, and per client, brand or automation at
`/platform/provider-selection`. A choice is no consent and switches no spending on.

## 7. Rights

Read on the official pages on 2026-12-25; no legal advice. Sources: `docs/approvals/M44_RIGHTS_EVIDENCE.md`.

| Subject | Reading | Open |
|---|---|---|
| ElevenLabs, paid plan | commercial use allowed | nothing said about use in another provider's avatar |
| HeyGen, API balance, stock presenter | HeyGen's explanation says yes; not exclusive | its terms do not name the API balance: get a written answer before the first real publication |
| AI disclosure | a piece with an artificial voice or presenter must say so; the application checks it | |
| Hindi wording of the compliance notices | draft | a qualified person approves it on the page "Compliance Notices" |
| FFmpeg in the media image | built without GPL parts, H.264 by OpenH264 | licence decision D-9 of the owner |

Every provider file starts as "rights not decided". An approver who did not create it records the decision before any design can be cleared.

## 8. Check after installation, without cost

1. The API and the workers start with the keys in `app.env`.
2. `/readyz` on port 8000 of the API container answers 200 (the container health check uses it; the proxy does not publish it).
3. The configuration check reports each provider's credential as present and real execution as `disabled`.
4. A production run in the normal (not real) mode finishes; its files are marked as synthetic.

## 8a. Keys in the application (OpenAI, ElevenLabs, HeyGen, Google, Cloudinary)

PROPOSED ADR-0085. On a server a Super Admin manages these keys on **Guardian, Providers, Keys**; the form is not needed for it.

| On the page | What happens |
|---|---|
| Enter or replace a key | it is sealed for the generation worker at once; nobody can read it again, the page shows its last four characters. The worker asks the provider one free question. Passed: this key counts, the stored form of the one before is destroyed. Not passed: the one before stays in use and the page says what to do |
| Check | the same free question again. It orders nothing |
| Withdraw | the next order is refused at once, also a second try of a running one. An order the provider already has goes on. The key in the settings file is **not** used in its place |
| Use the key of the server file | the key in `generation.env` counts again |

- Withdrawing here does not end the key at the provider. Delete it in the provider's own console too when it may have been seen.
- Budgets, approvals and what was used so far stay as they are: they belong to the provider, not to the key.
- The keys can be checked only while the generation worker runs (`BN_REAL_CONTENT_ENABLED=1`).
- `BN_PROVIDER_KEYBOX_SECRET` opens the stored keys. The installer makes it once and keeps it in `internal-secrets.env`. Another installation, or the
  loss of that file: enter the keys again. It is in no backup of the database, so a stolen database backup opens no key.
- **Google and YouTube**: project ID, client ID, client secret and API key of the platform's own app, on the same card. They are used at once, without
  a restart. With `BN_YOUTUBE_CONNECT_ENABLED=1` Google is asked first and a refused pair is not stored; otherwise the page says that nobody checked it.
  Another client: channels that were connected with the one before are connected again. The channels themselves are on the page YouTube.
- **Cloudinary**: cloud name, API key and API secret, on the same card, sealed for the web backend and the generation worker. They are used at once.
  With `BN_CLOUDINARY_ENABLED=1` Cloudinary is asked first (one free `GET /ping`) and refused keys are not stored. A new key of the same account
  changes nothing else; another cloud name is another account and is connected once more under Platform, Media Storage. Withdrawn: new files stay on
  this server, which has every file anyway; the data of a client with files at Cloudinary cannot be deleted until keys are there again.
- Not yet: Meta (accounts of it cannot be connected yet), WhatsApp and market data (nothing here uses a key). A development
  computer keeps using its `.env`.

## 9. Real generation on a server

Built and closed until people decide (M45, PROPOSED ADR-0076 and ADR-0078). Who does what, step by step: [REAL_CONTENT_ACTIVATION.md](REAL_CONTENT_ACTIVATION.md).

| Kind of server | Needs |
|---|---|
| `staging` | the Super Admin's approval of the amounts and a second person's confirmation, in the application. It holds through every normal update, until somebody ends it or its price list changes, or to its end date if one was chosen |
| `production` | the same, and one release on this installation that passed T19 and T47 |
| both | the owner's judgement on the way out to the internet (Docker cannot limit it to the providers); an approved budget of the client; a person who confirms the exact highest cost of each piece, or a standing approval |

The older activation of section 4 is not used for this.

**In development** the same pages work with `BN_CLIENT_SPENDING_ENABLED=1` for the API and the workers and `BN_GENERATION_WORKER_ENABLED=1`. The person proves to be one with a
code: `./dev.sh paid-starts code`, in their own terminal; the page shows the whole line. Start the API and the workers from that terminal too: a program that an AI session started
refuses every paid start. All pieces together count against the owner's limit of USD 10 for each provider and USD 40 in all.

**When a provider does not answer**, the real piece stops: nothing is put in its place and no other provider is chosen by itself. The page of the run names the missing
and the kept parts. A person waits and tries again later, or goes on with another engine. That one is checked first (opened by the Super Admin, right to the voice, plan of the
account, confirmed price, the client's money) and the result is kept with the decision. A new try pays only for what is missing. Today only the voice has a second engine
(HeyGen voice instead of ElevenLabs), and it stays refused until its price is confirmed.

A real order never runs inside the web request: the generation worker makes it.

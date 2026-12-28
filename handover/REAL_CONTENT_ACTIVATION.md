# Real AI content on the staging server: guided activation

For three people: the **owner**, the **independent reviewer** and the **operator** (who runs the server). Written on 28 December 2026.

At the end a person makes real pieces with OpenAI, ElevenLabs and HeyGen from the dashboard, and chosen automations do it on schedule, both within budgets
that a person approved. **Publishing stays off.** The server is not installed again: this is an update and two switches.

**T19, T47 and T50 are not needed for this.** They belong to production rules. A staging server needs the signatures of two people.

## The three controls

| Control | Opened by | Alone it does |
|---|---|---|
| 1. Making real content: `BN_REAL_CONTENT_ENABLED` | the signed record of steps 1 to 6 | nothing is ordered: no money is approved |
| 2. Spending: `BN_CLIENT_SPENDING_ENABLED` and an approved budget | the Super Admin, for each client and provider (step 9) | nothing is ordered while control 1 is closed |
| 3. Publishing: `BN_MANUAL_RELEASE_ENABLED`, `BN_YOUTUBE_CONNECT_ENABLED` | not part of this guide. Leave both at `0` | |

## Who does what

| Person | Signs or approves | Must not be |
|---|---|---|
| **Owner** | accepts ADR-0076; signs the record as `account_owner`; approves budgets as Super Admin | the person who starts a paid piece |
| **Independent reviewer**: a named person who can judge the security of a server and has not built this one | the security review of ADR-0076; signs the record as `independent_reviewer` | the owner, or the developer. An AI review does not count |
| **Operator** | nothing. Installs, copies four files, sets two switches | |
| **Editor** of a client: a second account, role `brand_editor` or `publisher` | confirms the highest cost of each piece | the person who approved the money |

The program checks each of these separations except one: that the reviewer is really independent. The owner answers for that. If the operator
is the reviewer, the same person runs the server and judges it; choose somebody else if you can.

## Before the start (owner, once)

- The server runs with `BN_DEPLOY_ENV=staging` ([DEPLOYMENT_HANDOVER.md](../DEPLOYMENT_HANDOVER.md), sections 3 to 7). The existing provider keys are in the form (`install.sh keys`).
- **Choose a lasting English voice.** ElevenLabs ends its default voices on 31 December 2026. After that day the program refuses the voice Bella.
- HeyGen takes API orders from the prepaid API balance, not from a subscription. Check that there is one.

## Step 1. The review (reviewer)

Read ADR-0076 in [DECISIONS.md](../DECISIONS.md) and these files:

| File | Question |
|---|---|
| `infra/deploy/topology/compose.generation.yml` | Does only the worker `worker-generation` hold the provider keys and the way out? |
| `apps/backend/src/brain_nexus/config/generation_gate.py` | Can a server open without two valid signatures? |
| `apps/backend/src/brain_nexus/connectors/client_spend.py`, migration `0062_client_spending` | Can anything be ordered without an approved budget, or above it? |
| `infra/deploy/host/install.example.sh`, `tools/ci/install_walk.sh` (part `live`) | Is it switched off by default, and does off really mean off? |

Decide in writing, at least about these points:

1. **The way out.** Docker cannot limit the worker to the addresses of the three providers, and these addresses change. Is the server's own protection enough for staging, or
   must a filtering proxy be built first? (That would be development.)
2. The owner's ceilings (step 9) and that the server starts counting from zero.
3. A dishonest administrator of the sign-in service could make two accounts for one person.

Result: a short signed note, or a review on the pull request of step 3. "No" or "only if" is a valid result; then the server stays closed.

## Step 2. Two keys (owner and reviewer, each on their own computer)

Git Bash, macOS or Linux. Choose a passphrase and keep it. The file `gate-key.pem` never leaves this computer.

```bash
mkdir -p ~/brain-nexus-key && cd ~/brain-nexus-key
openssl genpkey -algorithm ed25519 -aes256 -out gate-key.pem
openssl pkey -in gate-key.pem -pubout                        # send only these three lines
```

## Step 3. One reviewed change (owner and reviewer)

A pull request with exactly three things:

- `apps/backend/src/brain_nexus/config/generation_gate_signers.json` gets both public keys: `key_id`, `role`, `person_ref` (a code such as `P1`, never a name), `public_key_pem`;
- ADR-0076 in `DECISIONS.md` changes from `PROPOSED` to `ACCEPTED`, with the date and the place of the review;
- the two tests that demand an empty list today (`test_m45_generation_gate.py`, `test_m45_generation_activation.py`) name the new state.

The developer or an AI may prepare it. The **reviewer approves it on GitHub, the owner merges it** when all checks are green. Note the new commit of `main`: it is the *release* below.

## Step 4. Update the server to this release (operator)

[DEPLOYMENT_HANDOVER.md](../DEPLOYMENT_HANDOVER.md), section 10, "Update". The switches are still `0`. Data and accounts stay. A server that is not installed yet starts with this release at once.

## Step 5. The record (owner, then reviewer)

Each in a fresh clone at the release, with [uv](https://docs.astral.sh/uv/) installed:

```bash
git clone https://github.com/insight-edge-dev/brainnexus.git bn-release && cd bn-release && git checkout <release>
py() { uv run --no-project --python 3.12 --with pydantic --with cryptography python "$@"; }
```

**Owner:**

```bash
mkdir -p ../activation
py tools/release/manifest.py build --out ../activation
py tools/release/generation_gate.py new --environment staging --days 90 --manifest ../activation/release-manifest.json --out ../activation/gate.json
py tools/release/generation_gate.py sign ../activation/gate.json --key ~/brain-nexus-key/gate-key.pem --key-id <your key_id> --role account_owner
```

Send `gate.json` and `release-manifest.json` to the reviewer. **Reviewer:** read what the command shows (server, release, dates) before you type the passphrase.

```bash
py tools/release/generation_gate.py sign gate.json --key ~/brain-nexus-key/gate-key.pem --key-id <your key_id> --role independent_reviewer
py tools/release/generation_gate.py verify gate.json --environment staging --manifest release-manifest.json      # "OPEN: …"
```

`verify` names everything that is missing. Send `gate.json` back.

## Step 6. Four files for the operator (owner)

Copy into the same folder, from the project on the owner's computer: `.local/providers.json` (models and prices the owner confirmed) and `.local/provider_gateway.json`
(which providers are approved). The folder `activation` now holds `release-manifest.json`, `gate.json`, `providers.json`, `provider_gateway.json`. They hold no key. They are not for the public
repository.

## Step 7. Switch it on (operator)

```bash
sudo install -d -m 0700 /root/brain-nexus-setup/activation       # copy the four files into it
sudo nano /root/brain-nexus-setup/server.env                     # BN_REAL_CONTENT_ENABLED=1 and BN_CLIENT_SPENDING_ENABLED=1. The two publishing switches stay 0
cd /srv/brain-nexus/release; I="sudo bash infra/deploy/host/install.example.sh"
$I files /root/brain-nexus-setup/server.env && $I check && $I start && $I health
```

`check` refuses an incomplete record and names what is missing (`GATE_…`). `health` ends with `ok    worker generation takes work`. Nothing has been ordered.

## Step 8. Read the provider accounts (a person at the server's terminal)

```bash
sudo bash infra/deploy/host/install.example.sh read-accounts
```

Free; it orders nothing. It reads plan, voices, presenters and balance, and puts presenters and voices into the Avatar & Voice Studio. **Repeat it every 7 days**, also after choosing another
voice: with an older reading real voices and presenters are refused. A program or an AI session is refused.

## Step 9. Rights and money (Super Admin, in the dashboard)

1. **Avatar & Voice Studio:** "Collections" → **New collection** with the presenter and the voice, open to the client. Then "Own avatars and rights" → **Record a right** for each: brands, languages, uses, end date, and where the
   permission is written down. A Super Admin approves it. The likeness or voice of a real person needs that person's signed consent and a second person's approval.
2. **Spending Approvals** → choose the client → **Allow a budget**, once for each of OpenAI, ElevenLabs and HeyGen: amount for each day, week or month, the most for one piece, an end date.
3. Only for automations: **Allow an automation to spend**: one automation, one total, an end date.

The owner's ceilings are fixed in the program: **USD 10 for each provider and USD 40 together, for the whole installation and for ever.** The new server counts from zero and does not know what was spent
before. Already used until 28 December 2026: OpenAI USD 1.47, ElevenLabs USD 0.05, HeyGen USD 2.90. To keep the owner's limit as a whole, allow at most **OpenAI 8.52, ElevenLabs 9.95, HeyGen 7.10** in all.

## Step 10. The first real piece (the editor, not the person who allowed the money)

**Client Workspace** → choose the brand → "Create content": topic and what is made → **Continue** → "Make it for real" → **What does the real piece cost?** The page shows the highest
price, or everything that is missing. Then **Make the real piece** and confirm. Begin in
English with one picture post, then a narrated piece, then one with a presenter. The finished piece waits for approval; it is not published.

**Scheduled:** the automation makes its next *scheduled* piece for real once it has its standing approval. A run that somebody starts by hand on the automation page is always a simulation.

## Keeping it open, and closing it

| What | Ends | Renew with |
|---|---|---|
| Reading of the accounts | after 7 days | step 8 |
| Signed record | on its date (at most 92 days) **and with every new release** | step 5, then `$I files … && $I check && $I start` |
| Budgets and standing approvals | on their date (at most 92 days), when used up, or when prices change | step 9 |

If an update is urgent and the record is not signed yet: both switches to `0`, update, sign, switch on again. Until then pieces are simulated and say so.

**Stop at once:** `sudo bn stop worker-generation`. **Switch off:** both switches to `0`, `$I files …`, `$I start`. Paid files stay. A single client: end the budget on "Spending Approvals".

## Two additions, whenever you want them

- **Hindi pieces.** A server makes none until a named person has approved the Hindi wording of the notices that stand on them. The Super Admin, or
  a person of the platform's team with the role *Financial reviewer*, opens **Platform, Compliance Notices**, reads both languages side by side
  and approves or refuses with name, qualification and reason, once for each notice and language, never for each piece. The approval counts until it is
  withdrawn or replaced; an end date is possible. The application keeps the qualification
  as it was stated; nobody checks it there. It counts at once. "Withdraw the approval" also holds finished pieces that are not published yet.
- **Other words for a notice**, for every client or for one brand: "Write a new version" on the same page saves a draft. A second person
  approves it; then it replaces the one before. No update of the software is needed.
- **Finished media also at Cloudinary.** Keys and `BN_CLOUDINARY_ENABLED=1` in the form, then "Connect" on the page **Media Storage**, once:
  [Cloudinary](PROVIDER_CONFIGURATION_GUIDE.md#cloudinary-private-media-storage).

## What this does not do yet

| Missing | Kind |
|---|---|
| Hindi pieces with a calculated example (a return over years): the note under the figures exists in English only. A server refuses such a piece before anything is ordered | development, then the approval of the wording |
| Ceilings above USD 10 / USD 40 | the owner's decision, then a reviewed change of code and database |
| A filter that lets the worker reach only the three providers | the reviewer's decision (step 1), then development if wanted |
| A second provider when one fails | the HeyGen voice exists, but its price is not confirmed |
| Role `billing_approver` at sign-in | development. Until then the Super Admin approves budgets |
| Publishing | see [PUBLISHING_ACTIVATION_GUIDE.md](PUBLISHING_ACTIVATION_GUIDE.md) |

Tried on a fresh machine with invented people and throwaway keys: steps 4 to 7, both refusals and switching off. The orders themselves ran against stand-ins under server rules. **No real order has been made from a server yet.**

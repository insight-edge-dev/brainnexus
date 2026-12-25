# Owner approval request: development test with real providers

Prepared on 2026-12-26 for the account owner. **Nothing is approved yet. No provider has produced anything and nothing has been
paid.** This one request replaces all earlier open questions about licences, prices and spending.

## What you decide

**One decision: may we make real test content on this computer for at most USD 22.60?** It has two stages:

1. **Small stage, at most USD 6.84:** one financial graphic, one YouTube thumbnail, one narrated Short with its own picture for
   every scene, one presenter Short with Kavya, and one spoken Hindi scene.
2. **Full stage:** six more pieces, among them real Hindi videos. It starts only when you, or the operator you name, have looked
   at the first results and start it.

One typed sentence covers both stages, or only the small one if you prefer (see "What to do"). You decide alone. You may start
the test yourself.

| You permit | At most |
|---|---|
| Paid orders at OpenAI (scripts and pictures) | USD 6.28 |
| Paid orders at ElevenLabs (voices) | USD 1.32, about 17,000 credits |
| Paid orders at HeyGen (presenter, moving scenes) | USD 15.00 |
| Private storage at Cloudinary | 27 files, no charge on the free plan |
| The presenter Kavya and the voices Bella and Anjali | for the internal test client `demo-forex` only |
| Time | 7 days |

With the same sentence you confirm the prices you typed, your right to use the presenter and voices, and seven facts (below).

**Nothing is published.** Every result is marked as a development test, and the system refuses to publish it later.

## What you get

| Piece | Language | Made with | Stage |
|---|---|---|---|
| Financial graphic | English | OpenAI picture, our own design engine | small |
| YouTube thumbnail | English | OpenAI picture, our own design engine | small |
| Faceless Short | English | ElevenLabs voice, one OpenAI picture per scene | small |
| Presenter Short | English | HeyGen Avatar 6, ElevenLabs voice, OpenAI pictures between the presenter scenes | small |
| One narrated scene | Hindi | ElevenLabs voice (sound only) | small |
| Infographic, carousel | English | OpenAI pictures | full |
| Faceless Short | **Hindi** | ElevenLabs voice, OpenAI pictures | full |
| Hybrid Short: presenter and moving scenes | English | Avatar 6, HeyGen Video 1, ElevenLabs, OpenAI pictures | full |
| Motion graphics video | English | HeyGen HyperFrames | full |
| Long educational video | English | ElevenLabs, OpenAI pictures, our own charts | full |

OpenAI writes every script from the seven facts and nothing else. **There are no stand-ins:** if a picture, voice or presenter
clip is missing or refused, that piece is not made, and you see which part failed and why.

## What it can cost at most

| | OpenAI | ElevenLabs | HeyGen | Together |
|---|---|---|---|---|
| **Small stage:** orders | 21 | 12 | 3 | 36 |
| Most for one order | USD 0.10 | USD 0.08 | USD 4.80 | |
| Most in total | USD 1.78 | USD 0.26 | USD 4.80 | **USD 6.84** |
| **Full stage,** small stage included: orders | 69 | 35 | 9 | 113 |
| Most in total, with paid replacements | USD 6.28 | USD 1.32 | USD 15.00 | **USD 22.60** |

The scripts are written during the test, so we cannot list each text now. Instead every piece has a fixed maximum of orders,
characters and seconds. An order above it is refused before it is sent. The command shows the exact total for your prices before
you type the sentence.

At the lowest prices HeyGen shows, the small stage costs at most USD 3.93 and the full stage about USD 14.

### Prices you confirm

| Price | You saw or the page says | We plan with |
|---|---|---|
| OpenAI picture, high quality | USD 0.053 plus the text of the order | USD 0.075 |
| OpenAI script model `gpt-6.2-sol`, one million tokens | USD 2 in, USD 10 out | the same, already filled in |
| ElevenLabs, 1,000 characters | USD 0.08 | USD 0.08 |
| **HeyGen Avatar 6, one second** | from USD 0.05 | **USD 0.10** |
| HeyGen Video 1, one second (full stage) | from USD 0.02 | USD 0.06 |
| HeyGen HyperFrames, one minute (full stage) | from USD 0.15 | USD 0.60 |

**HeyGen shows only "from" prices and bills "at the rate in force when it is made".** So the figure you type is the most you
accept. If HeyGen charges more, the test stops. Please also check whether HeyGen bills every second or every started minute. With
whole minutes the test would not fit into the limits, and the command refuses it.

## Rights

Checked on the official pages; the sources are in `M44_RIGHTS_EVIDENCE.md`.

| | Commercial use | Please know |
|---|---|---|
| **HeyGen**, prepaid API balance, stock presenter Kavya | Yes, HeyGen says so in its explanation of 2026-12-07 | The terms do not name the API balance. Ask HeyGen support for a written answer before the first real publication. Other customers can use the same presenter. |
| **Anjali**, Hindi, Voice Library | Yes, on your paid plan | Her owner must give 730 days' notice before withdrawing the voice. |
| **Bella**, English, standard voice | Yes, on your paid plan | **ElevenLabs has announced that its standard voices end on 31 December 2026.** |

**We recommend another English voice for lasting use.** Look for the ∞ sign in the ElevenLabs Voice Library: those voices have no
end date. Bella is fine for a test until 31 December. After that day the system refuses Bella unless a new reading of your
account still finds the voice. To change the voice, write its ID into the form (`english_voice_id`) or choose it in the
Avatar & Voice Studio. Some library voices cost more; the system reads that factor and refuses a price that is too low.

Kavya, Bella and Anjali are only the choice for this test. You can change all three in the form and in the dashboard.

## Facts and Hindi wording

**Seven facts.** All scripts use only the approved facts of the test client: risk per trade, position sizing, placing a
stop-loss, stop-loss discipline, leverage in practice, keeping a trading journal and reading a currency pair. The command shows the full text of each. With your sentence you
confirm that they are correct, for this test only. If a fact changes later, the permission ends.

**Hindi notice.** The risk notice in the Hindi videos uses our draft wording, as you allowed for tests. It is not approved for
publication: a financial reviewer still has to approve it.

## What protects your money

- **Fixed limits that never start again:** all development tests together can never cost more than USD 15 per provider and
  USD 45 in total.
- Every order is checked and its cost reserved before it is sent. An order with an unclear charge is never sent again.
- Only a person can start a test. Schedules and automations cannot.
- The test stops by itself when a limit is reached, a charge is unclear, a provider fails three times in a row, an order costs
  more than planned, or the prices, facts or accounts change.
- All speech must fit into your ElevenLabs credits before the first order is sent.
- Anyone may stop the test at any time.

## What to do

You type these commands in Windows PowerShell, in the project folder. An AI session is refused.

1. Create the form `.local\benchmark_approval.json`:

   ```powershell
   .\dev.ps1 activate-benchmark --new
   ```

2. Read your accounts. This is free and orders nothing. It also puts the presenters and voices into the Avatar & Voice Studio, so
   no separate import is needed. **Please run it again even if you ran it before:** the older reading does not contain your
   ElevenLabs credits.

   ```powershell
   .\dev.ps1 activate-benchmark --read-accounts
   ```

3. Fill in the form. Leave `mode` at `development`. `client_id` is `demo-forex` and `brand_id` is
   `demo-forex-brand`. Under `owner` and
   `operator` type your first and last name, and `demo-forex-owner` as `actor_id` in both, if you start the test yourself. Add the
   prices you accept, the day you checked them and the answers about rights. Never write a key or password into it.
4. See what is still missing, and the highest cost:

   ```powershell
   .\dev.ps1 activate-benchmark --stage full --check
   ```

5. Decide. The command shows prices, rights and facts and asks for your one sentence:

   ```powershell
   .\dev.ps1 activate-benchmark --stage full
   ```

6. The command then shows two start commands. Start the **small stage** with the first one. Look at the results in the dashboard at
   `/benchmark`.
7. Only if you are satisfied, start the **full stage** with the second one.

To approve only the small stage, write `--stage smoke` instead of `--stage full` in steps 4 and 5.

To stop all paid orders at once:

```powershell
.\dev.ps1 activate-benchmark --stop
```

## Not part of this request

Publishing to any channel, tests for real clients, staging and production, server purchases, deployment, pushing the code, and the
independent approvals that production still needs. The prices were not checked by a second person, so results of this test are no
evidence for an acceptance. Your keys stay as they are, as you decided on 2026-12-25; we still recommend replacing them later.

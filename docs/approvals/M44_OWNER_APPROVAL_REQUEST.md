# Owner approval request: first real content for at most USD 5.02

Prepared on 2026-12-26 for the account owner. **Nothing has been bought and no provider has produced anything yet.** This page
replaces all earlier requests about licences, prices and spending. It follows your written test budget of 2026-12-26: at most
USD 10 for each provider, with HeyGen and HyperFrames sharing one USD 10.

There are two stages. **The small stage is ready:** a financial graphic, a YouTube thumbnail, a narrated Short, a Short with a
realistic presenter and one spoken Hindi scene, for at most USD 5.02. The full stage makes 18 pieces in all, small stage included,
for at most USD 19.68. We are still testing it, and you decide about it later.

## What you do: one command, about ten questions, one sentence

You type this in Windows PowerShell, in the project folder. An AI session is refused at this point, on purpose.

1. **Decide about the small stage.**

   ```powershell
   .\dev.ps1 activate-benchmark --guided --stage smoke
   ```

   The command reads your accounts (free, it orders nothing). Then it asks for your name, whether you accept the prices below, and
   whether you hold the rights to the voices and the presenter. It shows the highest cost and the facts for the scripts. At the
   end you type one sentence. The answers are kept, so you can stop and continue later. **Once every question is answered, leave
   `--guided` out:** `.\dev.ps1 activate-benchmark --stage smoke` goes straight to the sentence.

2. **Start it.** Copy the start command it prints. You see each piece and the money spent while it works.
3. **Look at the results** at `http://127.0.0.1:3100/benchmark`.
4. **Only if you are satisfied, decide about the full stage** with the same command without `--stage smoke`. Your answers are still
   there; it asks for one new sentence and prints the start command. Finished pieces are used again and not paid twice.

To stop all paid orders at once:

```powershell
.\dev.ps1 activate-benchmark --stop
```

## What it can cost at most

| | OpenAI | ElevenLabs | HeyGen | Together |
|---|---|---|---|---|
| **Small stage:** orders | 21 | 12 | 2 | 35 |
| Most in total | USD 1.76 | USD 0.26 | USD 3.00 | **USD 5.02** |
| **Full stage,** small stage included: orders | 100 | 43 | 11 | 154 |
| Most in total, with paid replacements | USD 8.40 | USD 1.44 | USD 9.84 | **USD 19.68** |
| **Your limit** | USD 10 | USD 10 | USD 10 | |
| Most for one order | USD 0.10 | USD 0.08 | USD 1.60 | |

Cloudinary keeps up to 36 finished files privately. That costs nothing on the free plan.

The scripts are written during the test, so we cannot list every text now. Every piece has a fixed maximum of orders, characters
and seconds, and an order above it is refused before it is sent. If HeyGen charges its lowest prices, the small stage costs at
most USD 3.03 and the full stage at most USD 11.96.

### Prices you confirm

| Price | You saw or the page says | We plan with |
|---|---|---|
| OpenAI picture, high quality | USD 0.053 plus the text of the order | USD 0.075 |
| OpenAI script model `gpt-6.2-sol`, one million tokens | USD 2 in, USD 10 out | the same |
| ElevenLabs, 1,000 characters | USD 0.08 | USD 0.08 |
| **HeyGen Avatar 6, one second** | from USD 0.05 | **USD 0.10** |
| HeyGen Avatar 3, one second (full stage) | from USD 0.01 | USD 0.04 |
| HeyGen Video 1, one second (full stage) | from USD 0.02 | USD 0.06 |
| HeyGen HyperFrames, one minute (full stage) | from USD 0.15 | USD 0.60 |

**HeyGen shows only "from" prices.** The figure you accept is the most you will pay: if HeyGen charges more, the test stops.
Please check whether HeyGen bills every second or every started minute. With whole minutes the test does not fit into your limit,
and the command refuses it.

## What you get: 18 pieces

| Piece | Language | Made with | Stage |
|---|---|---|---|
| Financial graphic | English | OpenAI picture, our own design engine | small |
| YouTube thumbnail | English | OpenAI picture, our own design engine | small |
| Faceless Short | English | ElevenLabs voice, one OpenAI picture per scene | small |
| Presenter Short | English | HeyGen Avatar 6, ElevenLabs voice, OpenAI pictures | small |
| Presenter Short | **Hindi** | HeyGen **Avatar 3**, ElevenLabs voice, OpenAI pictures | full |
| Faceless Short | **Hindi** | ElevenLabs voice, OpenAI pictures | full |
| Hybrid Short: presenter and moving scenes | English | Avatar 6, HeyGen Video 1, ElevenLabs, OpenAI pictures | full |
| Motion graphics video | English | HeyGen HyperFrames, ElevenLabs, OpenAI pictures | full |
| Long educational video | English | ElevenLabs, OpenAI pictures, our own charts | full |
| Three social media graphics | English | OpenAI pictures, our own design engine | full |
| Market education graphic | English | OpenAI picture, our own design engine | full |
| Infographic | English | OpenAI picture, our own design engine | full |
| Carousel | English | OpenAI pictures, our own design engine | full |
| Second YouTube thumbnail | English | OpenAI picture, our own design engine | full |
| WhatsApp post | English | OpenAI picture, our own design engine | full |
| Branded announcement | English | OpenAI picture, our own design engine | full |

The small stage also makes one spoken Hindi scene, so that you can judge the voice before a Hindi video is made.

**What USD 10 at HeyGen does not cover.** A third video with Avatar 6 does not fit. The Hindi presenter therefore uses the simpler
Avatar 3, and there is no Hindi hybrid video. The presenter is on screen at the beginning and the end of a Short, and the
pictures tell the part between.

OpenAI writes every script from seven approved facts and nothing else. **There are no stand-ins:** if a picture, voice or
presenter clip is missing or refused, that piece is not made, and you see which part failed and why.

**Nothing is published.** Every result is marked as a development test, and the system refuses to publish it later.

## Rights

Checked on the official pages; the sources are in `M44_RIGHTS_EVIDENCE.md`.

| | Commercial use | Please know |
|---|---|---|
| **HeyGen**, prepaid API balance, stock presenter Kavya | Yes, HeyGen says so in its explanation of 2026-12-07 | The terms do not name the API balance. Ask HeyGen support for a written answer before the first real publication. Other customers can use the same presenter. |
| **Anjali**, Hindi, Voice Library | Yes, on your paid plan | The voice's owner must give 730 days' notice before withdrawing the voice. |
| **Bella**, English, standard voice | Yes, on your paid plan | **ElevenLabs has announced that its standard voices end on 31 December 2026.** |

**We recommend another English voice for lasting use.** Look for the ∞ sign in the ElevenLabs Voice Library: those voices have no
end date. Bella is fine for a test until 31 December. After that day the system refuses this voice unless a new reading of your account
still finds the voice.

Kavya, Bella and Anjali are only the choice for this test. You can change all three in the Avatar & Voice Studio, or in the form
`.local\benchmark_approval.json` before you type the sentence.

## Facts and Hindi wording

**Seven facts.** They cover risk per trade, position sizing, placing a stop-loss, stop-loss discipline, leverage in practice,
keeping a trading journal and reading a currency pair. The command shows the full text of each. With your sentence you confirm
that they are correct, for this test only. If a fact changes later, the permission ends.

**Hindi notice.** The risk notice in the Hindi videos uses our draft wording, as you allowed for tests. A financial reviewer still
has to approve it before publication.

## What protects your money

- **Your limits never start again.** All development tests together can never cost more than USD 10 for each provider.
- Every order is checked and its cost reserved before it is sent. An order with an unclear charge is never sent again.
- Only a person can start a test. Schedules and automations cannot.
- The test stops by itself when a limit is reached, a charge is unclear, a provider fails three times in a row, an order costs
  more than planned, or the prices, facts or accounts change.
- All speech must fit into your ElevenLabs credits before the first order is sent.
- The permission ends after 7 days. Anyone may stop the test at any time.

## If you prefer single steps

```powershell
.\dev.ps1 activate-benchmark --new                    # writes the form with our proposals
.\dev.ps1 activate-benchmark --read-accounts          # reads your accounts, free
.\dev.ps1 activate-benchmark --stage smoke --check    # shows what is missing and the highest cost
.\dev.ps1 activate-benchmark --stage smoke            # asks for your sentence
```

Between the second and the third step you fill in the form. Never write a key or password into it. Please read the accounts again
even if you did it before: the older reading does not contain your ElevenLabs credits.

## Not part of this request

Publishing to any channel, tests for real clients, staging and production, server purchases, deployment, pushing the code, and the
independent approvals that production still needs. The prices were not checked by a second person, so results of this test are no
evidence for an acceptance. Your keys stay as they are, as you decided on 2026-12-25; we still recommend replacing them later.

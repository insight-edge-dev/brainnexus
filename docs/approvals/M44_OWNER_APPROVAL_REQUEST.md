# Owner approval request: development test with real providers

Prepared on 2026-12-25 for the account owner. **Nothing is approved yet. No provider has been called and nothing has been
paid.** Prices come from public pages and from your own signed-in HeyGen account. You confirm them before they count.

## What you decide

**One decision: may we run one paid development test on this computer, for at most USD 16.81 in total?** It has two stages:

1. **Small stage**, at most USD 3.42: one picture post, one presenter video, one spoken sentence.
2. **Full stage**: all 12 pieces. It starts only when you, or the operator you name, start it after looking at the first
   results.

One typed sentence covers both stages. You decide alone, no separate billing approver is needed, and you may start the test
yourself. If you prefer to decide twice, approve only the small stage first (see "What to do").

With the sentence you permit exactly this:

| You permit | Limit |
|---|---|
| Paid orders at OpenAI | at most USD 1.50 |
| Paid orders at ElevenLabs | at most USD 0.38; we expect no more than about 4,700 of your credits |
| Paid orders at HeyGen | at most USD 14.93 |
| Private storage at Cloudinary | at most 23 files and 591 MB, no charge on the free plan |
| Use of the presenter Kavya and the voices Bella and Anjali | for the internal test brand only |
| Time | at most 7 days |

You also confirm the prices you typed and your right to use the presenter and the voices commercially.

Your keys stay as they are ("existing keys kept, owner decision 2026-12-25; exposure risk known"). We still recommend
replacing them later.

## Your accounts

| Account | Last known state (2026-12-25) | Enough? |
|---|---|---|
| ElevenLabs | Creator plan active, 131,000 credits shown, none used, renews 2027-01-25 | Yes. Commercial use needs a paid plan, and you have one |
| HeyGen | Wallet with USD 100 | Yes for the amount. One open question about the licence, see below |
| OpenAI | Balance not read | Please check that at least USD 1.50 is available |
| Cloudinary | Plan not read | You confirm in the form that it is the free plan |

**Please read the accounts once more before you approve** (step 2). The command now also reads your ElevenLabs credits. While
they are not known, the system refuses every paid speech order.

## Which rules apply where

| | Who approves | What is allowed |
|---|---|---|
| **Development test** (this request) | You alone | Paid tests on this computer, only for the internal demo clients. Results cannot be published. |
| **Staging and acceptance** | You, plus an independent billing approver, plus a separate operator | Unchanged. Not part of this request. |
| **Production and real clients** | As for staging, after the independent production gates | Unchanged: on hold. |

The specification asks for a spending limit that you approve explicitly. It does not ask for a separate billing approver
during development; that was our own stricter rule (ADR-0028, ADR-0045). ADR-0072 proposes the change. The specification does
want the prices checked by a second person. **That check is still open**, so results of this test are no evidence for an
acceptance or for production.

## What protects your money

- **Fixed upper limits.** Whatever you approve, all development tests together can never cost more than USD 15 per provider and
  USD 45 in total. These limits do not start again: they count everything these tests ever spent, reserved or left unclear.
  A new approval or a restart does not change that.
- **Every order is checked and reserved before it is sent.** An order whose charge is unclear is never sent again.
- **A person starts every test.** Schedules and automations cannot.
- **An approval is valid for at most 7 days.**
- **Credits are checked first.** All speech of a stage must fit into your remaining ElevenLabs credits before the first order
  is sent.
- **The test stops by itself** when the approved stages are finished, a limit is reached, a charge is unclear, a provider
  fails three times in a row, an order costs more than reserved, or the prices, models, plan or balance change. Then only a new sentence
  from you starts it again.
- **Anyone may stop it** at any time, in the dashboard or with the command below.

A changed plan or balance is noticed only when a person reads the accounts again (step 2 below).

## What it can cost at most

| | OpenAI | ElevenLabs | HeyGen | Together |
|---|---|---|---|---|
| **Small stage:** orders | 1 | 2 | 1 | 4 |
| Most for one order | USD 0.08 | USD 0.04 | USD 3.30 | |
| Most in total | USD 0.08 | USD 0.04 | USD 3.30 | **USD 3.42** |
| **Full stage:** orders, small stage included | 14 | 12 | 6 | 32 |
| Paid replacements a person may order | 6 | 3 | 0 | 9 |
| Most for one order | USD 0.08 | USD 0.06 | USD 6.10 | |
| Most in total | USD 1.50 | USD 0.38 | USD 14.93 | **USD 16.81** |

These totals use the higher prices we assume until you confirm yours. At the "from" prices you saw in HeyGen, the full stage
costs at most USD 12.82. That includes the Avatar 3 comparison and two HeyGen replacements.

**The one price that matters most:** Avatar 6, 1080p, normal speed, per second. You saw "from USD 0.05"; we plan with
USD 0.10, the price in an older quote. Up to USD 0.08, everything fits. Above that, the Avatar 3 comparison is left out. Above
USD 0.10, the full stage may not fit into USD 15, and the command then refuses it.

| Price used for the plan | You saw or the page says | We plan with | Still to confirm |
|---|---|---|---|
| OpenAI picture, high quality | USD 0.053 plus the text of the order | USD 0.075 | Yes |
| ElevenLabs, 1,000 characters | USD 0.08 | USD 0.08 | Yes |
| HeyGen Avatar 6, second | from USD 0.05 | USD 0.10 | **Yes, and whether every second or every started minute is billed** |
| HeyGen Avatar 3, second | from USD 0.01 | USD 0.04 | Yes, only for the comparison |
| HeyGen Video 1, second | from USD 0.02 | USD 0.06 | Yes, for the full stage |
| HeyGen HyperFrames, minute | from USD 0.15 | USD 0.60 | Yes, for the full stage |

**HeyGen publishes only "from" prices, no upper prices.** So type the most you accept per second or minute. That figure is the
limit of each order. If HeyGen charges more, the test stops. For Video 1 your account check answered "not estimable": HeyGen
cannot say the price in advance. We treat it as not known, never as free, and order it only under the maximum you type.

**ElevenLabs credits:** the small stage needs at most 480 credits, both stages together at most 4,739 with replacements. That
is under 4 % of the 131,000 shown. The count is one credit per character; a Voice Library voice such as Anjali can cost more,
and the system then uses the factor ElevenLabs names. The credits come out of the plan you already pay. We still count them in
dollars against the limit.

Reading the accounts (step 2) also asks HeyGen to calculate Video 1 and Avatar 6 for our lengths. HeyGen does not charge for
this. For some kinds of billing HeyGen cannot calculate in advance; the command then says "not estimable", and the limits
above stay as they are. HeyGen never calculates Avatar 3, HyperFrames or our exact presenter order. The price list decides.

**Storage:** the finished files go to your private Cloudinary space: 3 files (at most 96 MB) in the small stage, 20 files
(at most 495 MB) in the full stage. The approval keeps room for both, 23 files and 591 MB. The test runs only if you
confirm that this account is on the free plan.

## What you get

| Piece | Language | Made with |
|---|---|---|
| 3 static posts, 1 infographic, 1 carousel (4 slides), 2 YouTube thumbnails | English | OpenAI pictures (`gpt-image-2.6-sunburst`); text and figures by our own design engine |
| Motion graphics video, 30 seconds | English | HeyGen HyperFrames |
| Faceless Short with narration | Hindi | ElevenLabs (`eleven_multilingual_v2`), OpenAI pictures |
| Presenter Short, 30 seconds of presenter | English | HeyGen Avatar 6, ElevenLabs voice |
| Presenter and cinematic scenes | Hindi | Avatar 6 for 30 seconds, HeyGen Video 1 for 15 seconds |
| Long educational video | English | Avatar 6 for 60 seconds, Video 1 for 15 seconds, narration, pictures |
| Comparison clip, 60 seconds, if the money allows | English | HeyGen Avatar 3 |

The small stage makes one static post, the English presenter Short and one sentence of Hindi narration. The full stage uses
them again and does not buy them twice. In the Hindi videos the titles,
headings, captions and notices are in Hindi too. Please let a Hindi reader check the wording when you review them.

Every result is marked "development test, not approved for publication". **Nothing is published, and the system refuses to
publish these files later.** You review everything in the dashboard at `/benchmark`.

## Presenter and voices

- **Presenter:** Kavya Indoor Front (`Kavya_standing_indoor_front`), your choice of 2026-12-25 for this benchmark. HeyGen lists
  it for Avatar 6 and Avatar 3. The form is already filled in with it; you can enter another ID in `rights.avatar_id`. It is
  used only for this benchmark and is not the presenter of any client. **You still have to confirm the right to use it**: the
  form asks for that, and nothing runs before you answer.
- **Bella** (English, `hpp4J3VqNfWAUOO0d1Us`): a standard ElevenLabs voice. Your account check found it.
- **Anjali** (Hindi, `Kfn3fYy8XcPyUvbTxn1H`): from the public Voice Library. Your account check found it. Its owner must give
  730 days' notice before withdrawing it.
- You can change both voices in the form. For all three you confirm: commercial use, use of the voice for a speaking avatar,
  where the licence is written down, and until when it is valid.

| What the terms say (read 2026-12-25) | What the system does |
|---|---|
| ElevenLabs allows commercial use only on a **paid plan**. | Refuses a free or unknown plan. |
| The owner of a Voice Library voice can withdraw it. Files made before the notice period ends stay usable. | Shows the notice period; refuses a withdrawn voice. |
| ElevenLabs forbids personal financial advice without a qualified professional and an AI notice. | The texts are general education only. |
| HeyGen allows commercial use of stock presenters on eligible paid plans. | Refuses the free plan. |
| HeyGen requires a notice that the video was made with AI. | Every video with a voice or presenter says so, or it is not made. |

**Please ask HeyGen one question:** does bought API credit count as a paid plan for commercial use? Their terms do not say.

## What to do

You type these commands in Windows PowerShell, in the project folder. An AI session is refused.

1. Create the form `.local\benchmark_approval.json`:

   ```powershell
   .\dev.ps1 activate-benchmark --new
   ```

2. Read your plans, voices, presenters and prices. This is free and orders nothing:

   ```powershell
   .\dev.ps1 activate-benchmark --read-accounts
   ```

   The command first shows the settings file, when it was last saved, and the voice IDs it really uses. **Save `.env` in the
   editor first (Ctrl+S):** an unsaved change is not read. At the end it names a local page with the presenter pictures. To
   open that page again later: `.\dev.ps1 activate-benchmark --previews`.

3. Fill in the form. Leave `mode` at `development`. Name yourself as owner, and yourself or another person as operator. Type
   the prices you accept; the column "We plan with" above holds our proposal. Do not put a key or password into the form.
4. See everything that is still missing, and the highest cost:

   ```powershell
   .\dev.ps1 activate-benchmark --stage full --check
   ```

5. Decide. The command shows the prices, rights and limits and asks for your one sentence for both stages:

   ```powershell
   .\dev.ps1 activate-benchmark --stage full
   ```

6. The command then shows two start commands. Start the **small stage** with the first one and look at the results in the
   dashboard at `/benchmark`.
7. Only if you are satisfied, start the **full stage** with the second one.

To approve only the small stage, write `--stage smoke` in steps 4 and 5. The full stage then needs a second decision.

To stop all paid orders at once:

```powershell
.\dev.ps1 activate-benchmark --stop
```

## Not part of this request

Publishing to any channel, tests for real clients, staging and production, server purchases, deployment, pushing the code,
and the independent T00 approval that production still needs.

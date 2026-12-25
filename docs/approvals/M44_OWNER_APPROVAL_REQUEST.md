# Owner approval request: real content benchmark

Prepared on 2026-12-25 for the account owner. **Nothing is approved yet. No provider has been called and nothing has been
paid.** Prices come from public pages and from your own signed-in HeyGen account. You confirm them before they count.

## What you decide

1. **Allow a first small stage**, then look at the results.
2. **Allow the full stage** with all twelve pieces, if the first stage is good.
3. **A spending limit of USD 15 for each of OpenAI, ElevenLabs and HeyGen, USD 45 together.** An independent billing
   approver sets it. This person is neither you nor the operator.
4. **The presenter and the two voices**, and your right to use them.

Your keys stay as they are ("existing keys kept, owner decision 2026-12-25; exposure risk known"). We still recommend
replacing them later.

## What it can cost at most

The test stops before an order that would pass a limit. An order whose charge is unclear is never sent again.

| | OpenAI | ElevenLabs | HeyGen | Together |
|---|---|---|---|---|
| **First stage:** orders | 1 | 2 | 1 | 4 |
| Most for one order | USD 0.08 | USD 0.04 | USD 3.30 | |
| Most in total | USD 0.08 | USD 0.04 | USD 3.30 | **USD 3.42** |
| **Full stage:** orders, first stage included | 14 | 12 | 6 | 32 |
| Paid replacements a person may order | 6 | 3 | 0 | 9 |
| Most for one order | USD 0.08 | USD 0.06 | USD 6.10 | |
| Most in total | USD 1.50 | USD 0.38 | USD 14.93 | **USD 16.81** |

These totals use the higher prices we assume until you confirm yours. At the "from" prices you saw in HeyGen, the full stage
costs at most USD 12.86. That includes the Avatar 3 comparison and two HeyGen replacements.

**The one price that matters most:** Avatar 6, 1080p, normal speed, per second. You saw "from USD 0.05"; we plan with
USD 0.10, the price in an older quote. Up to USD 0.08, everything fits. Above that, the Avatar 3 comparison is left out. Above USD 0.10, the full stage may
not fit into USD 15, and the command then refuses it.

| Price used for the plan | You saw or the page says | We plan with | Still to confirm |
|---|---|---|---|
| OpenAI picture, high quality | USD 0.053 plus the text of the order | USD 0.075 | Yes |
| ElevenLabs, 1,000 characters | USD 0.08 | USD 0.08 | Yes |
| HeyGen Avatar 6, second | from USD 0.05 | USD 0.10 | **Yes, and whether every second or every started minute is billed** |
| HeyGen Avatar 3, second | from USD 0.01 | USD 0.04 | Yes, only for the comparison |
| HeyGen Video 1, second | from USD 0.02 | USD 0.06 | Yes, for the full stage |
| HeyGen HyperFrames, minute | from USD 0.15 | USD 0.60 | Yes, for the full stage |

The command `--read-accounts` below asks HeyGen to calculate Video 1 and Avatar 6 for our lengths. HeyGen does not charge
for this. It cannot calculate Avatar 3, HyperFrames or our exact presenter order, so the price list still decides.

**Storage:** the finished files go to your private Cloudinary space: 3 files (at most 96 MB) in the first stage, 20 files
(at most 495 MB) in the full stage. The free plan covers this without a charge.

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

The first stage makes one static post, the English presenter Short and one sentence of Hindi narration. The full stage uses
them again and does not buy them twice. On the screen, Hindi videos show English headings; the Hindi words come as subtitles.
**Nothing is published.** You review everything in the dashboard at `/benchmark`.

## Presenter and voices

- **Presenter:** not chosen yet, because HeyGen's list can only be read with your key. `--read-accounts` recommends three
  business presenters with previews. It names a presenter as Indian only if HeyGen says so. You choose.
- **Voices:** the English and Hindi ElevenLabs voices that are already set up.

| What the terms say (read 2026-12-25) | What the system does |
|---|---|
| ElevenLabs allows commercial use only on a **paid plan**. | Refuses a free or unknown plan. |
| The owner of a Voice Library voice can withdraw it. Files made before the notice period ends stay usable. | Shows the notice period; refuses a withdrawn voice. |
| ElevenLabs forbids personal financial advice without a qualified professional and an AI notice. | The texts are general education only. |
| HeyGen allows commercial use of stock presenters on eligible paid plans. | Refuses the free plan. |
| HeyGen requires a notice that the video was made with AI. | Every video with a voice or presenter says so, or it is not made. |

**Please ask HeyGen one question:** does bought API credit count as a paid plan for commercial use? Their terms do not say.

## What to do

A person types these commands in Git Bash, in the project folder. An AI session is refused.

1. `./dev.sh activate-benchmark --new` creates the form `.local/benchmark_approval.json`.
2. `./dev.sh activate-benchmark --read-accounts` reads your plans, voices, presenters and prices. It is free and orders nothing.
3. Fill in the form. Do not put a key or password into it.
4. `./dev.sh activate-benchmark --check` lists everything that is still missing, and the highest cost.
5. `./dev.sh activate-benchmark` asks for four typed sentences: you confirm the rights, you confirm the prices and
   providers, **the billing approver** approves the limits, and you give the GO.
6. The operator starts the stage with the command shown at the end. The GO is valid for 24 hours.

For the full stage, repeat steps 4 to 6 with `--stage full`.

`./dev.sh activate-benchmark --stop` stops all paid orders at once. Anyone may use it.

## Not part of this request

Publishing to any channel, server purchases, deployment, pushing the code, and the independent T00 approval that production
still needs.

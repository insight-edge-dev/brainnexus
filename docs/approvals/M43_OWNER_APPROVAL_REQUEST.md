# Owner approval request: first real content test

Prepared 2026-12-25 for the account owner. **Nothing here is approved, and nothing has been called or paid for.**
Prices were read from the providers' public pages by an AI; the owner has to confirm each one before it can be used.

## What you would be approving

One controlled test for one brand: a designed graphic with a real AI picture, and a short presenter video with a real
voice. Nothing is published. You review the results in the dashboard at `/benchmark`.

| # | Call | Exact limit | Highest cost |
|---|---|---|---|
| 1 | OpenAI: one picture (`gpt-image-2.6-flare`, 1024×1024, low quality) | 1 request | USD 0.025 by the price page; proposed limit USD 0.05 |
| 2 | ElevenLabs: one English narration | 1 request, at most 600 characters | USD 0.048 at USD 0.08 per 1,000 characters |
| 3 | HeyGen: one vertical presenter clip | 1 request, at most 456 characters, billed as at most 60 seconds | **Not known.** HeyGen shows the price per minute only after sign-in. Planning range: USD 3 to 6 |
| 4 | Cloudinary: store the finished files, private | 5 uploads | No charge on the free plan, if your account is on it |

**Total: at most USD 5.10** if you accept the HeyGen limit of USD 5.00 proposed below. The system stops before a call that
could exceed a limit, and it never repeats a call whose charge is unclear.

## Decisions needed

| # | Decision | Recommendation |
|---|---|---|
| A | **HeyGen price.** Sign in at platform.heygen.com and note the API price per minute for the avatar engine you will use. | If it is USD 5 per minute or less, approve B. If it is more, leave the presenter clip out of the first test. |
| B | **HeyGen limit.** Today the code allows USD 0.05 per request, so no clip can run. Allow USD 5.00 for one request, one run, one day and in total, for HeyGen only. | Approve after A. This is a reviewed code change; it stays within the database's USD 5.00 maximum. |
| C | **OpenAI picture limit** of USD 0.05 for the picture in row 1. | Approve after checking the price page. |
| D | **ElevenLabs rate** of USD 0.08 per 1,000 characters. | Approve after checking your plan. |
| E | **Cloudinary plan.** Confirm that the account is on the free plan, or give its rates. | Confirm. |
| F | **The larger test** (all twelve content types). | Decide after seeing the first results. It has no budget and cannot start. |

HeyGen's default avatar engine changes on 1 January 2027, so confirm the price for the engine on the day of the test.

## Before any real call

1. **Replace the exposed keys**: ElevenLabs, the YouTube/Google client secret and the Google API key. Create new ones in
   the provider dashboards, put them in `.env` with an editor, then revoke the old ones. Do not change
   `BN_YOUTUBE_TOKEN_KEY` or any other encryption key; stored connections would become unreadable.
2. **Voice consent**: the voice, whose voice it is, the licence reference, the brand, English, and an end date
   (`.local/elevenlabs_voices.json`).
3. **Presenter consent**: the avatar, whose likeness it is or that it is a stock avatar, the licence reference, the brand,
   and an end date (`.local/heygen_avatars.json`).
4. **Name three different people**: the owner, the operator who runs the test, and an independent billing approver. The
   system refuses the approval if the approver is also the owner or the operator.
5. **Select the providers** for the brand at `/platform/provider-selection`: narration by ElevenLabs, presenter by HeyGen
   with the provider's own voice.

The exact commands are in sections 4 and 6 of `docs/sandbox/M41_REAL_BENCHMARK_APPROVAL_CHECKLIST.md`. A person has to type
them; an AI session is refused.

## Not part of this request

- Publishing to YouTube or WhatsApp, and any upload to a channel.
- Server purchases, deployment and pushing the code.
- The independent T00 approval, which production still needs.

## Answer

| Decision | Yes / No / Amount | Name | Date |
|---|---|---|---|
| A HeyGen price per minute | | | |
| B HeyGen limit USD 5.00 | | | |
| C OpenAI picture limit USD 0.05 | | | |
| D ElevenLabs rate | | | |
| E Cloudinary plan | | | |
| F Larger test | | | |

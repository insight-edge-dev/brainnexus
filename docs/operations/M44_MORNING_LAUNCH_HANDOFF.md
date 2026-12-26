# Mission 44: morning handoff

For the owner. Night of 2026-12-26. One page per topic; the action list is section F.

## A. Status in short

- **The application works on this computer** with both dashboards, automations on their own schedules, a live view of every run,
  and three invented clients side by side. The complete way from "start" to "approved and in the calendar" was walked in a
  real browser.
- **There is still no real AI content.** The app takes the permission for paid orders only from a person who types one sentence. That
  protection refuses an AI session, and it was not bypassed. **Everything you can see today is a drawn stand-in**, marked
  TEST FIXTURE. The first four real pieces need you for about ten questions and cost at most USD 5.02 (section F, step 1).
- **A first real publication today at 3 PM IST is not possible.** Reasons and the shortest honest way: section G.
- USD 0 was spent. Nothing was published, uploaded or pushed. No data was deleted.

## B. What was checked

| What | Result |
|---|---|
| Both dashboards in a real browser, against the running application | 134 of 134 checks passed, none skipped |
| Everything behind the pages, final state | 5,757 of 5,758 checks passed. The one that fails is the **full** paid test: four of its 18 pieces are held (section C) |
| Client: approve, then calendar | a second person approved a piece; its entry is prepared for 1 January 2027; nothing was sent |
| Automations on their own schedule | they started by themselves for all three clients during the night |
| Three clients at once | nobody could read another client's data. One client was suspended and activated again |
| Program stopped by force in the middle of a run | the run went on after the restart; nothing was made twice |
| Secrets in the project files | none found |

"Passed" means: it works on this computer with invented clients and stand-in media. It is not an RC4 acceptance and not an
independent review. Nine features count as seen working from end to end ([record](../sandbox/ACCEPTANCE_M44.json)); all others
stay "built, not verified" in the feature list.

## C. Content

| What | State |
|---|---|
| Real pictures, voices, presenters | none yet; they wait for step 1 of section F |
| Small real stage: financial graphic, thumbnail, English Short without presenter, English Short with presenter, one Hindi scene | ready to start |
| Full real stage, 18 pieces in English and Hindi | **do not start it yet.** With stand-ins all 18 pieces are made, but the checks hold four: the hybrid Short, the long video and two Hindi pieces |
| Look of graphics, carousel, Shorts | new type, layouts and shot-by-shot editing. Judged only with neutral stand-in pictures. **You decide when you see real ones** |
| Hindi risk notice | your draft wording, for tests only; a financial reviewer must approve it |

Every piece of the paid test is marked as a development test and can never be published, whatever its quality.

## D. Money

| Provider | Your limit | Reserved or spent | Orders | Small stage, at most | Full stage, at most |
|---|---|---|---|---|---|
| OpenAI | USD 10 | USD 0 | 0 | USD 1.76 | USD 8.40 |
| ElevenLabs | USD 10 | USD 0 | 0 | USD 0.26 | USD 1.44 |
| HeyGen with HyperFrames | USD 10 together | USD 0 | 0 | USD 3.00 | USD 9.84 |
| Cloudinary | USD 10 | USD 0 | 0 | USD 0 | USD 0 |

The database itself refuses an order above USD 10 for one provider. The full stage includes the small one.

## E. Open the application

It is running now. Address: <http://127.0.0.1:3100/session>. It opens only on this computer.

| You want to be | Do this |
|---|---|
| Super Admin | "Platform operator", then `dev-platform-admin` |
| Owner of a client | the client, no brand, then for example `demo-forex-owner` |
| The person who approves | the client **and** its brand, then for example `demo-forex-approver` |

The clients are `demo-forex`, `demo-bakery` and `demo-fitness`. All are invented. This sign-in is for development and has no passwords.

If a page does not open, in Git Bash in the project folder:

```bash
export BN_MEDIA_STORE_BACKEND=local BN_TEMPORAL_DISPATCH=queue
./dev.sh idp up && ./dev.sh up && ./dev.sh wa up && ./dev.sh health
```

More: [operator guide](../guides/OPERATOR_GUIDE.md), [showing it to a client](../guides/CLIENT_DEMONSTRATION.md).

## F. What only you can do, in this order

**1. Allow and start the small real test** (about ten questions, at most USD 5.02). Open **Windows PowerShell** in the project folder:

```powershell
.\dev.ps1 activate-benchmark --guided --stage smoke
```

It asks about ten questions, shows the highest cost and lets you type one sentence. Then copy the start command it prints. What it
asks and why: [approval request](../approvals/M44_OWNER_APPROVAL_REQUEST.md). To stop at any time:
`.\dev.ps1 activate-benchmark --stop`.

**2. Look at the results** at <http://127.0.0.1:3100/benchmark> and say in one sentence per piece what is good and what is not.

**3. Choose an English voice that stays.** ElevenLabs ends its standard voices, Bella among them, on 31 December 2026. Take one with
the ∞ sign. You change it in the Avatar & Voice Studio.

**4. Name the people.** A finance brand needs at least four:

| Role | Decides | Must not be |
|---|---|---|
| Author | orders and edits the content | any of the others below |
| Financial reviewer, may also approve for the brand | claims, risk notice, Hindi wording | the author |
| Independent reviewer (T47) | the system and the release are acceptable | anyone who built it or made the content |
| Release approver (T50) | GO for one exact piece on one exact channel | author, reviewer, publisher |
| Publisher, administrator of the channel | posts once, records the link | author, reviewer, release approver |

You can take one of these places, not two. Someone must also be on duty for 24 hours after the post.

**5. Choose the server, the domain and the sign-in provider.** The list with sizes and prices:
[deployment readiness](DEPLOYMENT_READINESS.md). For orientation: USD 100 to 168 a month for one server, read on 21 December.

**6. Ask HeyGen support in writing** whether prepaid API credit allows commercial use of its stock presenters. The answer is needed
before the first real publication with a presenter.

**Decisions that can wait**

| Decision | Where |
|---|---|
| Let the app read your provider accounts, for current lists of voices and presenters (free) | Provider Selection, "Reading from the providers" |
| Search by meaning: allow one OpenAI embedding model (cents) | Owner decisions |
| Eight old runs of 20 December are still open: continue or end each | the page of the run |
| A signing key for releases | Release page |
| Copy the backups to another disk; the backup folder is `.local\backups` | this computer |
| Logo, colours and fonts of the first real brand | Client Workspace, brand settings |

## G. This afternoon, and the way to the first publication

**Why not today:** there is no server and no domain; the test on a server (T19), the independent review (T47) and the signed GO (T50) have not
taken place; the people are not named; real content does not exist yet, and what the paid test makes can never be published.
No deadline replaces these steps.

**The shortest honest way:** one English update with one picture in one WhatsApp Channel. A channel administrator posts it by hand and
records the link. YouTube comes second. No date can be promised, because it depends on the server and the people.

**What this afternoon can bring:**

| Time | Who | What |
|---|---|---|
| start | you | section F, step 1; the small test then runs by itself |
| then | you | section F, step 2 |
| then | you and a colleague | the rehearsal at the end of the [launch runbook](M44_LAUNCH_RUNBOOK.md): the whole way of a WhatsApp update with invented data, free |
| then | you | names, server and domain (steps 4 and 5) |

## H. What is left

**Needs you or an outside party:** everything in section F.

**Needs more development:**

| What | Effect today |
|---|---|
| Four pieces of the full test are held. Hybrid Short: contrast of the risk notice 4.4 instead of 4.5. Long video: one page with six points is too full. Two Hindi pieces: their topic is not recognised in the approved knowledge | the full test waits, the small one does not |
| Real providers on a server | the server version cannot make real pieces yet |
| WhatsApp job from an approved piece | only pieces with one file; no carousels, no text-only pieces |
| No model looks at finished pictures or videos | a person must look at every piece |
| The long real video: its facts hold about 195 words, its script needs 330 | the claim check may stop it; that would cost about USD 0.20 |
| The notice "made with AI" stands on the files, not yet in the text under a post | add it before a first post |
| 67 partial RC4 requirements | most need an independent reviewer or one of the 29 placement decisions |

**Good to know:**

- "Daily short lesson" of the forex demo is held each morning. Its fixed topics are used up and still wait for approval. Approve or
  reject those pieces, or set "Topic" to "The brand's approved knowledge" in the automation.
- One entry "Storing baked bread" of the bakery demo stays on "drafting". It is a leftover of a fault that was fixed tonight; it can be
  cancelled in the calendar.

All known faults: [defect register](../sandbox/DEFECT_REGISTER_M44.md). Every feature with its state:
[feature list](../sandbox/PRODUCT_COMPLETION_MATRIX.csv).

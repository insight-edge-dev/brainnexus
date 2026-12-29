# Runbook: the first real publication

State on 2026-12-26. Read this top to bottom once before you start. It is written for the owner and the people who help.

## The answer first

**A real publication through Brain Nexus at 3 PM IST on 2026-12-26 is not possible.** Not on YouTube and not on WhatsApp. The
reasons are people, a server and one missing piece of the app, not a few missing clicks:

- There is no server, no domain and no sign-in provider. Real posts are refused on a development computer.
- The staging test (T19), the independent review (T47) and the signed GO (T50) have not taken place. No deadline replaces them.
- Everything made so far on this computer is a development test. The app marks it so and refuses to publish it, for ever.
- Financial content needs a qualified financial reviewer. None is named.
- The server cannot make a real piece yet. A code change is needed first (row 5).

**The shortest honest route** is one English update with one real picture or video in one WhatsApp Channel, posted by hand by a
channel administrator, with its link recorded in the app. Text alone does not work: the app gives the approval for publication only
to a piece whose files are all real. A piece with several finished files, such as a carousel, does not work either. YouTube comes
second. No date can be promised: it depends on the server, the domain, the people below and the missing piece in row 5.

**What can be done today:** the complete rehearsal with invented data (last section), and naming the people.

## What stops a real publication

"In the app" means a Super Admin opens **Platform** and then **Owner decisions**. A recorded decision is a note: it switches nothing on.

| # | What is missing | Who decides | Exact action |
|---|---|---|---|
| 1 | Formal start and scope (T00) | Owner, lead developer, independent tester | Sign [T00_APPROVAL_PACKAGE.md](../approvals/T00_APPROVAL_PACKAGE.md). In the app: "Formal start and scope" |
| 2 | Named people who check independently | Owner | In the app: "People who check independently" |
| 3 | Server, domain, sign-in provider | Owner | The list in [DEPLOYMENT_READINESS.md](DEPLOYMENT_READINESS.md) |
| 4 | Staging test (T19) | Lead developer and independent tester | Run and sign it on the server. No command can stand in for it |
| 5 | A way to make a real piece on the server | Owner and lead developer, then a code change | Not built. The server templates switch real providers off, and the worker for real orders runs in development only, so no real piece can be made on the server |
| 6 | Financial reviewer | Owner names a qualified person | An administrator gives the role on the page `/admin`. The reviewer decides under **Approvals** |
| 7 | Hindi financial wording is a draft | Financial reviewer who reads Hindi | Approve or correct the wording. Use English until then |
| 8 | Notices for each subject | Qualified person | In the app: "Notices for each subject" |
| 9 | HeyGen: does bought credit allow commercial use? | HeyGen answers in writing; the owner records it | In the app: "Commercial use at HeyGen". Needed only for presenter videos |
| 10 | Independent review of the release (T47) | Independent reviewer, not involved in the product or the content | In the app, on the job: **Record my independent review** |
| 11 | Acceptance of ADR-0075, the manual release | The same or another independent reviewer | Sign the ADR in `DECISIONS.md`. Only then set `BN_MANUAL_RELEASE_ENABLED=1` on the server |
| 12 | GO (T50) | Release approver, a named person | In the app, on the job: **Give the GO for one post** |
| 13 | Which channel, and one single post (T51) | Owner chooses; the publisher posts | In the app: "First real channel". On the job: **Open the work order**, then **Record the post** |

Only for YouTube, in addition:

| # | What is missing | Who decides | Exact action |
|---|---|---|---|
| 14 | Google consent screen: state unknown | Owner | Google Cloud console: note whether it is in testing or published, and add the channel owner as a test user |
| 15 | Return address registered at Google | Owner | Add `https://<host>/oauth/youtube/callback` exactly |
| 16 | Channel connected | Channel owner | Workspace, **Connections**, connect YouTube |
| 17 | Real upload switched on | Lead developer, after T50 | Not built: the code has no live mode for YouTube, by design. It is part of T51 |

## The people

At least **four** different people for a financial brand:

| Person | Does | Must not be |
|---|---|---|
| Author | Orders or edits the content | Reviewer, release approver or publisher |
| Financial reviewer, who may also be the brand approver if your rules allow it | Approves the content | Author, independent reviewer |
| Independent reviewer | Checks the release | Anyone who made or approved the content |
| Release approver | Gives the GO | Author, independent reviewer, publisher |
| Publisher, a channel administrator | Posts and records the link | Author, independent reviewer, release approver |

The app compares the people who are signed in and refuses a second role. An AI or an automation can never take one of these
steps. A Super Admin gives `release_reviewer` and `release_human` on the team page of the client (Mission 48). `financial_reviewer` can be given on
`/admin` only after it is added to `BN_AUTH_ADMIN_ASSIGNABLE_ROLES` on the server.

The app checks its own rules. "Independent of the product" is a promise that only the owner can keep.

## Go or no-go

Go only if every answer is yes. One "no" means no post.

- [ ] T19 and T47 are signed, and I have seen the signed records.
- [ ] A backup from today exists and was restored once on this server.
- [ ] A test alert reached the person on duty.
- [ ] The text is real, approved in the app, and I read it word by word.
- [ ] The financial reviewer approved this exact text.
- [ ] The notice "for education only" is in it. No promise of profit, no advice to buy or sell.
- [ ] The channel in the app is the channel on the phone.
- [ ] The publisher and the person on duty are both reachable now.
- [ ] We know who deletes the post if something is wrong.

## The bundle for the decision

`./dev.sh launch-run` makes the launch run (W25) once on a named state and keeps one folder: every test of the green run by
name, the abilities that are still open, the way back with its backup, the seven sealed steps and the release manifest.

```
./dev.sh launch-run --check --state <commit> --green-run <number of the GitHub run> --before <commit that ran before> \
    --tenant <client> --brand <brand> --open-work <private list, CSV> --out <new folder outside the repository>
```

With `--check` it only says what is missing. Without it, it writes the folder. The state must be checked out without changes,
the run must have tested the same files, and a backup of the state before must have been restored once. The launch run always
ends held and records no GO: the bundle is what the named person reads before deciding, not the decision. Keep the folder
private, and note the printed digest with the decision.

## First publication, step by step

The person at each step signs in with their own account. All steps are on the job: **Workspace**, **Publishing history**, open the
job.

These steps can be done only after rows 1 to 13 are settled.

1. **Author** orders the update in a production run and edits it. Every file in it must be real.
2. **Financial reviewer** opens the piece under **Content**, presses **Approve** and chooses **Approve for publication: exactly these
   words and files**. Any later change needs a new approval.
3. **Publisher** opens the same piece, chooses the channel under **Plan for WhatsApp** and presses **Plan exactly this piece**.
   The job carries exactly the approved words and the one finished file. It appears under **Publishing history** and waits.
   The app refuses it, and says why, if anything is not exactly what was approved.
4. **Publisher** presses **Download the package** and reads it. At this point it says
   "DO NOT POST. This package is for checking only."
5. **Publisher** enters the link of the channel and presses **Ask for the release**. It is valid for 72 hours.
6. **Independent reviewer** compares text and channel with the package, enters where the signed review is kept and its SHA-256, and
   presses **Record my independent review**. PowerShell gives the number: `(Get-FileHash review.pdf).Hash.ToLower()`.
7. **Release approver** goes through the go/no-go list, signs it and presses **Give the GO for one post**. It is valid for 4 hours.
8. **Publisher** presses **Open the work order** and downloads the package again. It now names the channel and the steps.
9. **Publisher** opens the channel in the official WhatsApp app, pastes the text with **Copy the text**, attaches the
   file from the package if there is one, compares both, and posts **once**.
10. **Publisher** copies the link of the new update, enters it and presses **Record the post**.
11. Check that the job shows "Published" with this link in the Super Admin and in the client dashboard.

If nothing was posted, press **Not posted** and write why. If you are not sure whether it was posted, look in the channel first. Never
post a second time to be safe.

If a step takes too long, the release expires by itself and starts again at step 5. **Stop this release** works at any time before step 8.

## If something is wrong

| Problem | Do this |
|---|---|
| Wrong text or wrong channel, already posted | The publisher deletes the update in WhatsApp at once. Then record what happened: **Record the post** with its link, and an incident note. Do not hide it with "Not posted" |
| Anything unclear before posting | **Stop this release** |
| Stop all WhatsApp work | Workspace, **Connections**, the kill switch of the WhatsApp account |
| Close real posting | Set `BN_MANUAL_RELEASE_ENABLED=0` on the server and restart the backend |
| The new version misbehaves | `rollback.example.sh`, see [DEPLOYMENT_READINESS.md](DEPLOYMENT_READINESS.md) |
| Data is wrong or lost | Stop the backend. Restore the last backup into a new database. A named person decides |

## Watching afterwards

- **At once:** the publisher opens the update from a second phone. Text, link and notice are right.
- **During the first hour:** the publisher stays reachable and looks at the channel again.
- **The same day:** the person on duty checks that all services are healthy and no alert is open.
- **The next day:** the publisher notes views and reactions by hand. WhatsApp offers no interface for them, so the app shows "not
  reported" until then.
- **Then:** owner and independent reviewer sign that the first post is closed. Only after that may anyone ask for a second one.

## Rehearsal, possible today

This uses invented data, costs nothing and publishes nothing.

1. `./dev.sh up`, then sign in.
2. Workspace, **Publishing history**: open a planned WhatsApp update of a demo client, or plan one from an approved item.
3. Download the package. It says "DO NOT POST".
4. The section "Release for one real post" says that real posting is closed here and why. That is correct.
5. Record the rehearsal with the invented receipt. The job shows "Published" and is marked as synthetic in both dashboards.

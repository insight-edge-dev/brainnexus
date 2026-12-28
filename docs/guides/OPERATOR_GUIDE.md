# Operator guide

For the person who runs Brain Nexus on this computer. Client instructions: `CLIENT_DEMONSTRATION.md`.

## Start, stop, check

In Git Bash, in the project folder, with Node 24 first on the path:

```bash
export BN_MEDIA_STORE_BACKEND=local BN_TEMPORAL_DISPATCH=queue
./dev.sh idp up && ./dev.sh up && ./dev.sh wa up
./dev.sh health
```

`./dev.sh up` never deletes data. To stop: `./dev.sh workers stop all; ./dev.sh stop`.
Never run `./dev.sh sandbox reset`: it deletes the database.

Open <http://127.0.0.1:3100/session>.

| You are | Sign in with |
|---|---|
| Super Admin | "Platform operator", then `dev-platform-admin` |
| Owner or manager of a client | the client, no brand; for example `demo-forex-owner` |
| Editor, reviewer, approver, viewer | the client **and** its brand; for example `demo-forex-approver` |

## Set up a new client

1. **Plans** `/platform/plans`: create a plan if none fits.
2. **Clients** `/platform/clients`: create the client and its first brand, then activate it.
3. **Client Taxonomy Access**: allow the subjects the client may use.
4. **Client Workspace**: brand settings, connected accounts, team. Accounts start as drafts; a login is never typed here.
5. **Avatar & Voice Studio**: open a collection of presenters and voices to the client. **Content Settings**: the defaults.
6. The client then chooses its niches, content strategy and preferences.

## Make content

1. **Automation Studio**: take a template, choose the account, change steps in the workflow editor.
2. Validate, then start a test run. A test never enters the calendar and is never published.
3. **Another person** approves the version. Then activate it and add a schedule.
4. Follow the run in **Operations Center**. Results are in **Content Command Center** and **Media Library**.
5. **Approvals**: the author can never approve their own piece.

## What the labels mean

| Label | Meaning |
|---|---|
| TEST FIXTURE | drawn or silent stand-in; never publishable |
| REAL AI GENERATED | made by a paid provider |
| REVIEW REQUIRED, APPROVED, SCHEDULED, HELD, FAILED | where the piece stands |
| PUBLISHED | only with a checked receipt |

A piece from the paid development test is real, but it can never be published either.

## Paid tests

Only a person can allow and start them; see `docs/approvals/M44_OWNER_APPROVAL_REQUEST.md`. Stop everything at once:
`.\dev.ps1 activate-benchmark --stop`.

## When something goes wrong

| You see | Do |
|---|---|
| A run stays queued | `./dev.sh health`; if a worker is down: `./dev.sh workers start all`. The run continues by itself. |
| A run is HELD | open it: the reason and the next step are shown there |
| One client must stop | **Clients**, open the client, suspend. Other clients continue. |
| A person must take over a brand | automation page, "Take manual control" |
| Before an update | `./dev.sh sandbox backup`, then `./dev.sh sandbox migrate` |

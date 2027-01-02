# Production deployment: the ordered checklist

> **Start here: [DEPLOYMENT_HANDOVER.md](../DEPLOYMENT_HANDOVER.md)** (28 December 2026), one guide from `git clone` to the checks, with one form for all settings and a
> rehearsed installer. This page stays as a list to tick off; R1 to R9 are the older way by hand.

Commands are in [the runbook](../docs/operations/M44_DEPLOY_RUNBOOK.md) (R1 to R9 = its sections). Which commands were tried and which were not:
[AI_DEPLOYMENT_HANDOVER.md](../AI_DEPLOYMENT_HANDOVER.md), section C. **Do the whole list for staging first.** Production follows after T19, T47 and T50,
on a server of its own, with the same image digests.

## 1. Before you touch the server

- [ ] Release commit checked out; `git log -1` shows the commit in [RELEASE_VERIFICATION_REPORT.md](RELEASE_VERIFICATION_REPORT.md)
- [ ] You know that the GitHub repository is public by the owner's decision: nothing secret goes into it
- [ ] Written approval for the server and its monthly cost
- [ ] Everything in the table of R1 is there, or you know who brings it
- [ ] Sign-in provider chosen: own Keycloak or another that fits ([SUPER_ADMIN_SETUP.md](SUPER_ADMIN_SETUP.md))
- [ ] D-9 (H.264 licence) decided by the owner before the media image leaves the project
- [ ] Named: independent tester, alert contact with a substitute, holder of the private backup key

## 2. Server and network

- [ ] Ubuntu 24.04, 4 vCPU, 16 GB RAM, 250 GB; nothing else runs on it
- [ ] Bootstrap script read, filled in, run (R2). Old SSH session kept open until a new login works
- [ ] DNS: `dig +short <name>` prints the server's address; `CAA` allows Let's Encrypt. Second name for Keycloak if used
- [ ] From outside only 22, 80 and 443 answer; 22 only from the allowed range

## 3. Images, settings, secrets

- [ ] Three image digests: API, website, media worker (R3). The workflow needs the variable `BN_RELEASE_IMAGES_ENABLED=true`; otherwise build on the staging server
      from the release commit (section C, "Note on images")
- [ ] `deploy.env` and `backend.config.env` filled ([PRODUCTION_ENVIRONMENT_CHECKLIST.md](PRODUCTION_ENVIRONMENT_CHECKLIST.md)); no `REPLACE_` and no `example` left
- [ ] Production starts from `deploy.production.env.example` and also has the off-host tombstone ledger
- [ ] Secret files mode 0600, each password different
- [ ] Internal certificates made; the authority's private key taken offline; end date noted (365 days by default)
- [ ] Backup script, `backup.env`, `rclone.conf` and recipients installed (R6). **Before** the migration

## 4. Database and Temporal

- [ ] `bn config --quiet`; `config.check` says `"valid": true`; both worker checks are clean (R4)
- [ ] Database started and provisioned
- [ ] Temporal: role, two databases, tables, server, namespace
- [ ] Backup made, then migration; `status` says `"up_to_date": true`, head `0137_telegram_facebook` or the newer one of your release. The numbers are not the order: the last steps are `0120`, `0122`, `0116`, `0118`, `0121`, `0123`, `0124`, `0125`, `0126`, `0130`, `0132`, `0127`, `0134`, `0128`, `0131`, `0129`, `0135`, `0136`, `0138`, `0139`, `0137`

## 5. Start and first sign-in

- [ ] Keycloak started and set up, if used
- [ ] `bn up -d --wait`; `bn ps` shows every service healthy (R5)
- [ ] `https://<name>/` answers 200 with a valid certificate; `http://` goes to `https://`
- [ ] `/readyz` ready; both workers `polling`; media self-check `"ok": true`
- [ ] First administrator made (works once) and signed in with two steps
- [ ] A signed-out visitor sees the sign-in form and no data

## 6. Prove that it works

- [ ] Two test clients, each with its own person, invited in the app; neither sees the other, also not by typing an address
- [ ] One automation made, approved by a second person, started by its schedule, ends at the approval
- [ ] One finished picture opens and downloads
- [ ] `worker-core` restarted in the middle of a run: the run ends once, nothing is doubled
- [ ] Server restarted: all services come back
- [ ] A real provider order and a publication are **refused**

## 7. Operations

- [ ] Backup timer active; one backup is at the other provider
- [ ] Restore test on another computer passed; time noted
- [ ] Monitoring running; a named person confirmed a test alert
- [ ] First line in `releases.tsv`; rollback dry run passed. With a second release: one real rollback on staging
- [ ] Emergency stop known to at least two people (section G of the handover)

## 8. Hand over for the gates

- [ ] Results written down with date and commit, failures included
- [ ] T19 signed by the independent tester. Then T47, then T50. An agent signs none of them
- [ ] Real providers and publishing still off

## When something fails

- [ ] Read the message: it names the setting, not its value
- [ ] `bn ps`, then `bn logs --tail 100 <service>`. Remove names and addresses before you share a log
- [ ] Look for the symptom in section J of the handover, then in [KNOWN_ISSUES_AND_REMAINING_WORK.md](KNOWN_ISSUES_AND_REMAINING_WORK.md)
- [ ] One service only? `bn up -d --wait <service>` after the fix
- [ ] Changed a setting? `config.check` again, before the start
- [ ] A new release is the cause and the database schema is the same: rollback. Schema changed: restore into a new database
- [ ] Data could be lost, or a key leaked: `bn stop proxy`, tell the owner, then `docs/sandbox/INCIDENT_RESPONSE_RUNBOOK.md`
- [ ] Never: `down -v`, an edited check, a hand-made change in the database, a test run against the server's database

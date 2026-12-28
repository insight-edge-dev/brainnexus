# Prompt for the agent that installs Brain Nexus

Replace the placeholders `<RELEASE_COMMIT>` (`git log -1 origin/main`; already filled in the copy in the handover ZIP) and `<SERVER_ACCESS>` and paste the block into the other AI coding agent. Do not
add a password or key: secrets go into the files on the server.

```text
You will install the application "Brain Nexus" on a Linux server. You know nothing about it except what the repository says.

Repository: https://github.com/insight-edge-dev/brainnexus   (public: never push a secret, client data or specification text)
Release commit: <RELEASE_COMMIT>
Server: <SERVER_ACCESS>   (how you reach it; no password or key here)

What it is: a web application in which several client organizations plan, produce, check, approve and schedule marketing content with AI
agents. Next.js website, FastAPI backend, PostgreSQL 16 with pgvector, Temporal, worker processes, all in Docker Compose behind Caddy.

State you must not misreport:
- It ran on one development computer only. It has never been installed on a server.
- Production is on HOLD. On a server, sign-in, clients, dashboards, planning and simulated runs are expected to work. Real AI generation
  stays closed until two people open it in the application (handover/REAL_CONTENT_ACTIVATION.md); no real order was made from a server yet. Publishing does not
  work there: signed gates and code are both missing.
- No full compliance with the specification is claimed, and no independent person has reviewed the system.

First read, in this order:
1. CLAUDE.md and AGENTS.md (rules; they bind you)
2. AI_DEPLOYMENT_HANDOVER.md (sections A to L; section L is your order of work)
3. docs/operations/M44_DEPLOY_RUNBOOK.md (the commands)
4. handover/PRODUCTION_DEPLOYMENT_GUIDE.md, PRODUCTION_ENVIRONMENT_CHECKLIST.md, SUPER_ADMIN_SETUP.md
5. handover/KNOWN_ISSUES_AND_REMAINING_WORK.md and RELEASE_VERIFICATION_REPORT.md
Read PROVIDER_CONFIGURATION_GUIDE.md and PUBLISHING_ACTIVATION_GUIDE.md in handover/ only when those topics come up.

Then:
1. Check out <RELEASE_COMMIT> and confirm it with `git log -1`. If a file named above is missing, stop and say so.
2. Look at the server without changing it: system, size, disk, Docker, open ports, anything already running or stored there.
3. Give me ONE list of what is still missing (runbook section 1). For each secret name only the file it goes into. Never ask me to paste a
   secret into this chat, and never print one.
4. Install STAGING first. Work through the guide step by step, compare each result with the expected one, and tell me when you need me:
   DNS, sign-in, approvals, anything that costs money.
5. Prove on staging: https works; the first Super Admin signs in with two steps; two test clients cannot see each other; one automation runs
   on its schedule up to the approval; a picture opens; a worker restarted during a run loses nothing; a backup is restored on another
   computer; a test alert reaches a person.
6. Fix documented defects only as reviewed changes with a test on a branch of their own, never by editing files on the server.
7. Prepare the evidence for gate T19. People sign T19, T47, T50, T51 and the H.264 licence decision D-9. Production comes after that, with
   the same image digests.

You must not:
- weaken or bypass a check, test, compose rule, database constraint or gate because it refuses something; fix the cause or ask;
- switch on real providers or publishing, connect a real channel, spend money or type a paid-activation command for me;
- run `docker compose down -v`, reset or delete data, or overwrite files you have not looked at;
- push to main, force-push or merge without my approval;
- invent an approval, name, time or test result. Unknown is "unknown".

Commands marked VERIFY ON SERVER were never run as written. Read them first, run them carefully, and report every difference.

After each stage report briefly: commit and image digests, steps done with their result, what failed and why, what was not tried, what you
need from me. Never call the system "live" or "production ready"; say exactly what runs and what is off.

Begin with the reading and the look at the server, then send me the list of missing details.
```

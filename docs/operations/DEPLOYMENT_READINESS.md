# Deployment readiness

State on 2026-12-26. Nothing is deployed and nothing is bought. The templates are ready and checked offline. A server cannot
start yet, because it needs a sign-in provider, a domain and a few choices that only the owner can make.

## In short

| Part | State |
|---|---|
| Images, compose files, separate workers, HTTPS proxy, database TLS | Ready as templates. `./dev.sh deploy check` passes: 10 combinations of services, staging and production |
| Health checks, restart, limits for CPU, memory and processes, log limits | In every long-running service. Documented exceptions: the official PostgreSQL and Temporal images |
| Backup, restore, rollback | Scripts ready, dry runs pass. Never run on a server |
| Alerts | Rules ready. **No receiver**: an alert would reach nobody |
| Secrets | Read only from files outside the repository. **No secret manager chosen** |
| Sign-in | The server refuses to start without a real sign-in provider. **None chosen** |
| Real AI orders on a server | **Not possible today.** The templates switch real providers off and the worker for real orders runs in development only |
| Real publishing on a server | Off. One WhatsApp update by hand is prepared and closed (ADR-0075, proposed) |

## What the owner must provide before staging can start

| # | What | Who | Why |
|---|---|---|---|
| 1 | Written approval to buy, with a monthly limit | Owner | Nothing is bought without it |
| 2 | Server and region | Owner, with legal advice on where client data may be kept | Everything runs there |
| 3 | Domain and DNS access, contact address for the certificate | Owner | HTTPS and Google sign-in need a fixed address |
| 4 | Sign-in provider with two-step sign-in | Owner and lead developer | People, roles and approvals depend on it |
| 5 | Secret manager | Lead developer | Writes the secret files on the server |
| 6 | Object storage | Lead developer | Media files. For Cloudinary: which plan |
| 7 | Backup storage at a second provider, and who keeps the private backup key | Owner | A backup on the same server is not a backup |
| 8 | Where alerts go, and who answers | Owner | Otherwise nobody notices a failure |
| 9 | Temporal: own server or cloud, and the image version | Lead developer | Schedules and workflows run on it |
| 10 | Licence position for FFmpeg and H.264 | Owner, with legal advice | Video rendering on the server |
| 11 | Signed start of staging (T19) | Owner, lead developer, independent tester | The rule before any real use |

## Server for staging or a pilot

- One server: 4 vCPU, 16 GB memory, at least 250 GB SSD, Ubuntu 24.04 LTS, Docker Engine.
- One very small server at a **different** provider that watches the first: 1 to 2 vCPU, 1 to 2 GB, 25 to 40 GB.
- Two private storage buckets: one for media near the server, one for backups at the other provider.
- Open to the internet: ports 80 and 443 only. SSH only from named addresses.
- Price range read on 2026-12-21: USD 100 to 168 a month before tax. Check again before buying.

One server is good for staging and one supervised first post. It is not the production layout: that needs three servers
(4 vCPU/16 GB/250 GB, 8/32/1 TB, 16/64/1 TB) and the external watcher. Details, options and prices:
[VPS_DEPLOYMENT_PLAN.md](VPS_DEPLOYMENT_PLAN.md).

## Memory plan for the one server

These are the limits in the templates. A service that goes over its limit is restarted; it cannot take the others down.

| Service | CPU | Memory |
|---|---|---|
| PostgreSQL | 2 | 4 GB |
| Backend | 2 | 2 GB |
| Core worker | 2 | 2 GB |
| Media worker | 2 | 2 GB |
| Temporal | 1 | 2 GB |
| Frontend | 1 | 1 GB |
| Watcher | 0.5 | 256 MB |
| Publishing worker (off) | 1 | 1 GB |

Together these are 13.25 GB of memory without the publishing worker, so 16 GB is the size to buy. The processor limits add up to
more than 4 on purpose: not everything works at the same time. The real load has not been measured on a server; that is part of T19.

## Order of the first installation

Each step ends with a check. Stop at the first one that fails.

1. Harden the server: reviewed copy of `infra/deploy/host/bootstrap.example.sh`.
2. CI builds both images from the reviewed commit. Write down the two digests.
3. Write `/etc/brain-nexus/deploy.env` from `infra/deploy/deploy.env.example` and
   `infra/deploy/topology/topology.env.example`. Production also needs `topology.production.env.example`.
4. The secret manager writes the files named there, mode 0600. Templates with the names: `infra/deploy/secrets/`.
5. Check without starting:
   `docker compose -f infra/deploy/compose.yml -f infra/deploy/topology/compose.workers.yml -f infra/deploy/topology/compose.proxy.yml --env-file /etc/brain-nexus/deploy.env config --quiet`
6. Create the database roles: the same command with `run --rm migrate python scripts/deploy_db.py provision`.
7. Back up, then migrate: `--profile migrate run --rm migrate`.
8. Start: `up -d --wait`. Then open `https://<host>/` and check that the watcher shows every service as healthy.
9. Restore the backup into a new database once and compare: `python scripts/restore_verify.py --backup DIR`.
10. Send one test alert and have the named person confirm that it arrived.

[DEPLOYMENT.md](DEPLOYMENT.md) has the details of every step.

## Going back

- **Application:** `infra/deploy/release/rollback.example.sh <deploy.env> <releases.tsv> <release>`. It is a dry run unless
  told otherwise, starts the earlier image digests, and never touches the database.
- **Database:** never downgrade on live data. Restore the backup made before the migration, into a new database.
- **Everything off:** `docker compose ... stop`. Never `down -v`: it deletes the data.

## Security check of the changes since Mission 43

| Checked | Result |
|---|---|
| Secrets in the repository (`tools/ci/secret_scan.py`) | 0 findings |
| Requests from other websites (CSRF), rate limits | Apply to every new route: both sit in front of all routes |
| Server-side requests to foreign addresses (SSRF) | One new route loads provider previews. It has a fixed list of hosts, follows no redirect, sends no key, limits the size and checks the type of the file |
| YouTube connection | **Fixed:** a redirect could have carried the account's token to another host. Redirects are refused now |
| Decisions about rights, owner decisions, provider switches | Need a named person with the right role; an AI session is refused for the rights decision |
| New program calls (FFmpeg) | Fixed argument lists, no shell |
| Publishing worker | **Fixed:** its settings were missing from both templates, and in production it would have had no certificate for Temporal. The check covers it now |
| Known gaps in third-party packages | No package was added or changed since Mission 43. The licence check passes (0 refused, 18 to review). **Known weaknesses were not looked up today**, because the tools need the internet; CI runs them. Known and open: `orjson`, no fixed version when last read ([SECURITY_VERIFICATION.md](SECURITY_VERIFICATION.md)) |

An independent security review (T47) has not taken place. These checks were made by an AI and do not replace it.

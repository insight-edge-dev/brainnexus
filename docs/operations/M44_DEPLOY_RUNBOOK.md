# Runbook: install Brain Nexus on one Linux server

> **Start here: [DEPLOYMENT_HANDOVER.md](../../DEPLOYMENT_HANDOVER.md)** (28 December 2026), one guide from `git clone` to the checks, with one form for all settings and a
> rehearsed installer. The steps below are the older way by hand, kept for the explanations. Where the two differ, the
> guide is right: the order of sections 3, 4 and 6 below stops at the first backup.

2026-12-26. Written for the person who installs, as `sudo` user on Ubuntu 24.04. **Production is on HOLD and publishing is OFF.**
Do sections 1 to 6 for **staging** first; production is the same with its own values, after the gates in section 7. What was tried
on this project's laptop and what was not: section 9.

## 1. What the owner must supply

| What | Exact format |
|---|---|
| Server | 4 vCPU, 16 GB RAM, 250 GB NVMe or more, Ubuntu 24.04 LTS, public IPv4. Written approval with a monthly limit |
| SSH | the installer's **public** key as a file (`ssh-ed25519 AAAA… name`), and the address range allowed to connect (`203.0.113.7/32`) |
| Domain + DNS | one name, e.g. `console.example.com`: `A` record → server IPv4 (`AAAA` only if IPv6 works), `CAA` record `0 issue "letsencrypt.org"`; an e-mail address for the certificate |
| Sign-in provider | OpenID Connect over https: issuer URL, client ID, secret (if confidential), callback `https://<name>/auth/callback`, a `groups` claim, two-step sign-in reported as `amr: ["mfa"]`; token and key addresses on the issuer's own host (so not Google directly). The first administrator's exact `sub` and a group for them |
| Image registry | GitHub registry of the repository, variable `BN_RELEASE_IMAGES_ENABLED=true`; for the server a token that can only read packages |
| Off-host backup | S3-type bucket at **another** provider: endpoint, bucket, key limited to it; an `age1…` public key whose private half stays offline with a named person |
| Tombstone ledger (production) | second bucket: https endpoint, region, key without delete rights, object lock on |
| Production credentials | OpenAI, ElevenLabs, HeyGen, Google, Cloudinary: **not needed to install and not accepted by the server today** |
| Named people | independent tester (T19), independent reviewer (T47), release approver (T50), alert contact + substitute, financial reviewer |

## 2. Server

```bash
sudo BN_BOOTSTRAP_CONFIRM=I-HAVE-WRITTEN-AUTHORIZATION ADMIN_USER=ops ADMIN_SSH_PUBKEY_FILE=/root/ops.pub ADMIN_CIDR=203.0.113.7/32 \
  HOST_ROLE=staging DOCKER_VERSION='<apt-cache madison docker-ce>' DOCKER_GPG_FINGERPRINT='<docs.docker.com>' bash bootstrap.sh  # copy of infra/deploy/host/bootstrap.example.sh
sudo git clone --branch <release tag> <repository> /srv/brain-nexus/release && cd /srv/brain-nexus/release
dig +short console.example.com        # must print the server address before section 5: the certificate needs it
```

## 3. Images, settings, secrets

GitHub → Actions → **Release images** → commit SHA of `main`. It prints three lines `BN_…_IMAGE=ghcr.io/…@sha256:…`:
API, website, and `BN_MEDIA_WORKER_IMAGE` for the worker that makes pictures and videos.

```bash
E=/etc/brain-nexus; D=infra/deploy
cat $D/deploy.env.example $D/topology/topology.env.example $D/topology/topology.production.env.example | sudo tee $E/deploy.env >/dev/null  # production: deploy.production.env.example first
sudo cp $D/backend.config.env.example $E/backend.config.env
sudo install -d $E/proxy && sudo cp $D/proxy/Caddyfile.example $E/proxy/Caddyfile
sudo install -d -o 10002 -g 10002 -m 0700 /var/lib/brain-nexus/caddy/{data,config} /var/log/brain-nexus/caddy
for f in app migration frontend db-server temporal; do sudo install -m 0600 $D/secrets/$f.env.example $E/secrets/$f.env; done
sudo bash $D/host/internal_certs.example.sh $E temporal            # database and Temporal certificates; move internal-ca/ca.key offline
sudoedit $E/deploy.env $E/backend.config.env                        # every REPLACE_/example value; BN_PG_HOST=postgres, BN_TEMPORAL_TARGET=temporal:7233,
                                                                    # BN_TEMPORAL_TLS_SERVER_NAME=temporal, BN_TEMPORAL_RETENTION=720h, BN_CADDY_IMAGE=caddy:2.11.9@sha256:<digest>
sudoedit $E/secrets/app.env                                         # and the others: from the secret manager, or openssl rand -hex 32. Never by chat or mail
sudo docker login ghcr.io                                           # the read-only token
```

`migration.env` = `db-server.env` for the bundled database. In `temporal.env`: `DB=postgres12`, `DB_PORT=5432`,
`POSTGRES_USER=temporal`, `POSTGRES_SEEDS=postgres` and a password of its own. `frontend.env` stays without values.

## 4. Check, database, Temporal (once)

```bash
bn() { sudo docker compose -f $D/compose.yml -f $D/topology/compose.workers.yml -f $D/topology/compose.workers-mtls.yml -f $D/topology/compose.db-tls.yml \
  -f $D/topology/compose.proxy.yml --env-file /etc/brain-nexus/deploy.env --profile bundled-db --profile bundled-temporal "$@"; }
bn config --quiet && bn pull
bn run --rm --no-deps backend python -m brain_nexus.config.check                      # "valid": true, or stop
for r in core media; do bn run --rm --no-deps worker-$r python -m brain_nexus.workflows.worker_main check --role $r; done
bn up -d --wait postgres
bn run --rm --no-deps migrate python scripts/deploy_db.py provision
bn exec postgres sh -c 'psql -U "$POSTGRES_USER" -d postgres'    # CREATE ROLE temporal LOGIN PASSWORD '…'; CREATE DATABASE temporal OWNER temporal; CREATE DATABASE temporal_visibility OWNER temporal;
bn run --rm --no-deps temporal-schema && bn up -d --wait temporal && bn run --rm --no-deps temporal-namespace
sudo /usr/local/sbin/brain-nexus-backup                          # section 6: the backup comes before the migration, or it refuses
bn run --rm --no-deps migrate && bn run --rm --no-deps migrate python scripts/deploy_db.py status   # "up_to_date": true
```

## 5. Start, first administrator, health

```bash
bn up -d --wait && bn ps                                         # every line "healthy"; all services start again by themselves after a crash or reboot
curl -fsS -o /dev/null -w '%{http_code}\n' https://console.example.com/              # 200, valid certificate
bn exec backend python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/readyz').read())"        # "ready"
bn exec worker-core python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8091/status').read())"    # "polling"; same for worker-media
bn run --rm --no-deps backend python scripts/deploy_identity.py bootstrap-admin --issuer <issuer> --subject <sub> --actor <id> --confirm-first-admin  # works once
```

A second administrator belongs to the start: `request-admin` on the server, confirmed by the first one at `/admin` (`handover/SUPER_ADMIN_SETUP.md`, section 5).
Then the administrator signs in with two steps, creates one test client and checks that a second client cannot see it.
**Monitoring:** fill `/etc/brain-nexus/monitoring.env` and `monitoring/` (`infra/deploy/monitoring/*.example`), start
`compose.monitoring.yml` with the profiles `server app-local postgres workers metrics-agent`. Alerts reach **nobody** until you write `webhook` or
`email` in the two `receiver:` lines of `alertmanager.yml` and fill its secret file (steps at the top of the file). Then send a test alert,
`docker exec <alertmanager> amtool alert add alertname=TEST severity=P0 --alertmanager.url=http://127.0.0.1:9093`, and have the named person confirm it.
**Can it render?** `bn exec worker-media python -m brain_nexus.media.render.selfcheck` → `"ok": true`.

### 5a. Sign-in provider on this server (PROPOSED: Keycloak; the owner decides)

Everything about accounts, first administrator, recovery, invitations and deactivation: **`handover/SUPER_ADMIN_SETUP.md`**. In short:

```bash
# once more `-f $D/topology/compose.idp.yml` at the end of the files in `bn`; a second DNS name auth.<domain> → this server
sudo tee -a $E/deploy.env < $D/topology/idp.env.example >/dev/null; sudo cp $D/proxy/auth.caddy.example $E/proxy/auth.caddy
sudo install -m 0600 $D/secrets/idp.env.example $E/secrets/idp.env; sudo install -m 0755 $D/host/idp_admin.example.sh /usr/local/sbin/idp_admin.sh
sudoedit $E/deploy.env $E/secrets/idp.env $E/secrets/app.env $E/backend.config.env $E/backup.env   # BN_IDP_CLIENT_SECRET_VALUE equal in idp.env and app.env;
                                                                  # block KEYCLOAK-BEGIN…END in backend.config.env; `keycloak` in BN_BACKUP_DATABASES
export BN_DEPLOY_ENV=staging; bn up -d --wait postgres && sudo -E idp_admin.sh database && bn up -d --wait idp && sudo -E idp_admin.sh setup
sudo -E idp_admin.sh first-admin OWNER-EMAIL                     # link by e-mail or one-time password; prints the bootstrap-admin command for section 5
```

- Settings: `BN_AUTH_HOST`, `BN_IDP_CADDYFILE`, `BN_IDP_SECRETS_FILE`, `BN_IDP_ADMIN_PORT`, `BN_IDP_MEMORY`, `BN_IDP_SMTP_HOST/PORT/FROM/STARTTLS/AUTH` (deploy.env);
  secrets `KC_DB_PASSWORD`, `KC_BOOTSTRAP_ADMIN_CLIENT_SECRET`, `BN_IDP_CLIENT_SECRET_VALUE`, `BN_IDP_SMTP_USER`, `BN_IDP_SMTP_PASSWORD` (idp.env).
- Open to the internet: the sign-in pages only. The administration console: `ssh -L 18080:127.0.0.1:18080 …`, then `http://localhost:18080/admin/`.
- About 0.6 GB more memory (limit 1 GB). The first start takes 2 to 4 minutes.
- A deleted Super Admin account cannot be made again: back up the database `keycloak`, and never delete that account.
- Repeat the whole trial on any computer with Docker: `tools/ci/idp_up_check.sh <backend image> <frontend image>` (removes everything it made).

## 6. Backup, restore, stop, go back

```bash
sudo install -m 0755 $D/backup/backup.example.sh /usr/local/sbin/brain-nexus-backup; sudo install -m 0644 $D/backup/consistent_dump.sh /usr/local/sbin/; sudo install -m 0600 $D/backup/backup.env.example $E/backup.env
sudo rclone config --config $E/rclone.conf                       # remote "offsite"; age1… into $E/backup-recipients.txt; BN_BACKUP_DRY_RUN=0 (install these before section 4)
for u in service timer; do sudo cp $D/backup/brain-nexus-backup.$u.example /etc/systemd/system/brain-nexus-backup.$u; done; sudo systemctl enable --now brain-nexus-backup.timer
BN_RESTORE_DRILL_DRY_RUN=0 BN_RESTORE_DRILL_AGE_IDENTITY_FILE=<key> bash $D/backup/restore_drill.example.sh $E/backup.env   # on another computer; note the time
```

- **The pages under Watch & Alerts** show the age of the backup and of the last restore check. Set `BN_BACKUP_METRICS_HOST_DIR` in
  `deploy.env` to the folder `BN_NODE_TEXTFILE_DIR`, and after a drill on another computer copy its `brain_nexus_restore_drill.prom` there.
- **Link checks and alerts to a person (PROPOSED, off):** they need a way out for the core worker. After a security review add
  `topology/compose.guardian-egress.yml` after the workers file, fill in `secrets/guardian.env`, and set the two switches in
  `deploy.env`. Until then every post that carries a link waits, and alerts are seen only in the application.
- **Real restore:** with `infra/deploy/host/move_data.example.sh` ([DEPLOYMENT_HANDOVER.md](../../DEPLOYMENT_HANDOVER.md), section 9). It restores into a **new** database, then `deploy_db.py status`, `audit-verify`, `post-restore --confirm-restored`; all must end with 0 before anyone signs in and before a worker starts. Then people release what is held (`DEPLOYMENT.md` §5, "After a restore").
- **Stop everything for visitors:** `bn stop proxy`. **Stop all automation:** `bn stop worker-core worker-media`. **Stop all:** `bn stop`. Never `down -v`: it deletes the data.
  In the app: Owner switches, and the WhatsApp kill switch. A leaked provider key is revoked at the provider.
- **Update:** back up, new digests in `deploy.env`, `bn pull`, migrate, `bn up -d --wait`, add a line to `releases.tsv`.
- **Rollback** (dry run without the two settings; refuses if the database schema differs, then restore instead):
  `sudo BN_ROLLBACK_DRY_RUN=0 BN_ROLLBACK_CONFIRM=rollback-staging-<id> BN_RELEASE_REPO=<earlier release> BN_ROLLBACK_COMPOSE_OVERLAYS="topology/compose.workers.yml topology/compose.workers-mtls.yml topology/compose.db-tls.yml topology/compose.proxy.yml" bash $D/release/rollback.example.sh $E/deploy.env $E/releases.tsv <id>`

## 7. Why nothing can be published, and who releases it

- The templates fix `BN_PROVIDER_REAL_ENABLED=0`; production refuses to start with anything else. `BN_LIVE_PUBLISHING` is refused in every environment.
- The publishing worker is not in the command above, is off by its own switch and has no way out to the internet.
- The production job in GitHub is locked (`if: false`). No setting in this runbook opens any of this.
- **T19** staging test signed → **T47** independent review → **T50** named person's GO → **T51** one single post. In this order; each needs a signature, none can be replaced by a command.
- One release has one number, on the server, the pages, the specification and the list of open work. Build the manifest with
  all of them, on the computer that has the private files:
  `python tools/release/manifest.py build --out <folder> --specification <RELEASE_MANIFEST.json> --open-work <list.csv>`.
  Another number, or a changed file of the specification, is refused. Only numbers, digests and counts go into the manifest;
  links of the list that lead nowhere are named in the terminal and counted on the page Release Origin.
- These people and their decisions are recorded on the page Release Origin. Set `BN_RELEASE_MANIFEST` first: each decision
  holds for the installed build only. Until both checks are passed for that build and its trial is started there, a server
  refuses to open a post by hand (`RELEASE_NOT_CLEARED`). Taking a release back on the page shuts this way at once; the
  earlier version is installed with the steps of this guide.

## 8. The development sign-in cannot exist here

`/sign-in?as=<person>` only works with the development identity provider on the same computer. On a server: the backend refuses any sign-in
address that is not https; the browser sends `as` to a loopback address only; the development provider is not in the image and refuses to run
with server settings; the image refuses `BN_ENV=dev` and development tokens. Tests: `test_m44_deploy_gaps.py`, `tools/ci/image_auth_check.sh`.

## 9. Tried and not tried

`tools/ci/rc_up_check.sh <backend image> <frontend image> <media image>` starts these files, without the HTTPS proxy, with throwaway secrets and removes everything again.

- **Tried here, 2026-12-26, with staging and with production rules:** both images build and run; migrations to `0061`; refusal without a backup; Temporal set up; all
  seven services healthy; API ready; three work queues polled; TLS to the database, client certificates to Temporal; first
  administrator once; a stopped worker comes back. About 1 GB of memory at rest. `/readyz` also says `objectstore: unavailable`: no object store was set up; it does not decide readiness.
- **The media image renders, tried without network:** `tools/ci/media_image_check.sh <media image> <folder>` made one still (1080×1080) and one clip
  (1080×1920, 5.5 s, H.264 + AAC) from test fixtures, both marked TEST FIXTURE. Highest memory 811 MB, 59 s for the clip on this busy laptop. The limit is
  4 GB with 1.5 GB of it for files, one job at a time; longer pieces and load were not measured. With real provider media: not tried here.
- **Alerts:** a test alert reached a webhook on this computer with `webhook` set, and nobody with the template as it is. E-mail: settings checked only.
- **Not tried:** a real Linux server, the HTTPS proxy, sections 2, 5 (address and certificate) and 6 with real storage, the release workflow, a real
  sign-in, the rest of monitoring, rollback between two releases, load. The database restore was tried with small test data only.
- **Known limits:** the FFmpeg build uses OpenH264; the owner must decide the H.264 licence question (D-9) before this image is used outside the project.
  Media stays on the server's disk; Cloudinary is a second place that one switch adds
  (`compose.cloudinary.yml`, M47); Temporal 1.32.4 and the 150 database connections are proposals (T13). All of this needs a human review.

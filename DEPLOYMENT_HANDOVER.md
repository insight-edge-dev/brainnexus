# Brain Nexus: deployment handover

For the person who installs Brain Nexus on a server. You need this repository, the values listed in section 2, and nothing else: no access to the
developer's computer and no earlier conversation. Written on 28 December 2026.

**The plan is a fresh installation:** a new server, an empty database, a new Super Admin. Nothing of the development computer comes along except the keys of the
outside services. Read sections 2 to 7 in this order. Section 8 is not needed.

**What you get:** the complete application behind https on one Linux server, with sign-in, roles, database, workflow server, two workers, nightly encrypted
backups and a watchdog. **What stays closed at first:** real AI content and publishing. Content runs end as marked test pieces until
two people open real content in the application: two files, two switches in the same form and two confirmations, without a new installation
([handover/REAL_CONTENT_ACTIVATION.md](handover/REAL_CONTENT_ACTIVATION.md)). Publishing is a separate matter (section 11).

| | |
|---|---|
| Repository | `https://github.com/insight-edge-dev/brainnexus.git`, branch `main`. It is public: never commit a secret, a filled form or client data |
| The one form for all settings | [infra/deploy/server.env.example](infra/deploy/server.env.example) |
| The installer | [infra/deploy/host/install.example.sh](infra/deploy/host/install.example.sh) |
| Rehearsed | sections 3 to 7, 9 and 10 run as an automatic test on a fresh Ubuntu 24.04 machine: [tools/ci/install_walk.sh](tools/ci/install_walk.sh). What it cannot prove is in section 12 |

## 1. How it fits together

```
Internet ── 443/80 ── Caddy (certificate) ─┬─ console name ── Next.js ── FastAPI ─┬─ PostgreSQL 16 + pgvector
                                           └─ auth name ───── Keycloak            ├─ Temporal ─┬─ worker-core
                                                                                  └─ watchdog  └─ worker-media (FFmpeg, Chromium)
```

Everything runs in Docker on one server. Only 80 and 443 are open to everybody, and 22 to your own address.

| Place on the server | Holds | In the backup? |
|---|---|---|
| `/srv/brain-nexus/release` | the clone of this repository | no, it is on GitHub |
| `/root/brain-nexus-setup/server.env` | your filled form | **no: keep a copy in a password manager** |
| `/root/brain-nexus-setup/<env>/internal-secrets.env` | the secrets that the installer made | **no: keep a copy in a password manager** |
| `/etc/brain-nexus/` | the settings as the services read them. Made from the form; do not edit here | no, made again from the form |
| Docker volumes `brain-nexus-<env>-…` | database, media, production runs | yes |

`staging` and `production` are two **sets of rules**, not two addresses:

| | `BN_DEPLOY_ENV=staging` | `BN_DEPLOY_ENV=production` |
|---|---|---|
| Can be installed today | **yes, also under the final domain name** | not before the gates T19, T47 and T50 are signed (section 11) |
| Images | built on the server from the clone | only by digest from the workflow "Release images" |
| Record of deletions at another provider | recommended | required, or it does not start |

**Install with `staging`, also on the server that is meant for production.** For the people who use it the two are the same application at the same address. **This is not
the final state: the same server gets the `production` rules later**, with the same two addresses, all data and no new installation. The tool is
[infra/deploy/host/promote.example.sh](infra/deploy/host/promote.example.sh); the order of the steps stands at its top. It needs T19, T47 and T50 signed by people, the three
images by digest, the bucket for the record of deletions, free disk space of three times the data plus 2 GB, and a time without visitors. It copies into new volumes and compares every
row; the old volumes stay, and there is a way back. After the switch everybody signs in again, publishing accounts and open orders wait until a person has looked at them, and real AI
content is approved again by two people. Never change `BN_DEPLOY_ENV` in the form of an installed server by hand.

## 2. What must be ready before you start

| # | What | Needed | Who |
|---|---|---|---|
| 1 | Server: Ubuntu 24.04 LTS, x86-64, 4 vCPU, 16 GB memory, 250 GB disk, public IPv4, nothing else on it | yes | owner |
| 2 | Your SSH **public** key, and the public address from which you connect | yes | you |
| 3 | Two DNS names with `A` records to the server, e.g. `console.example.com` and `auth.example.com`. No `AAAA` record unless IPv6 works. A `CAA` record, if there is one, must allow `letsencrypt.org` | yes | owner |
| 4 | An e-mail address for the certificate | yes | owner |
| 5 | A private bucket (S3 type, or anything else that `rclone` can write to) at **another** provider for backups, with an access key for this bucket only | yes | owner |
| 6 | A key pair for the backups, made with `age-keygen -o brain-nexus-backup.key` on a computer that is **not** the server. The line `age1…` goes into the form. The file stays offline with a named person. Without it no backup can be opened | yes | owner |
| 7 | E-mail address of the first Super Admin, and their phone with an authenticator app | yes | owner |
| 8 | E-mail service (SMTP, port 587): host, user, password, sender. Without it you hand over one-time passwords yourself | recommended | owner |
| 9 | A second bucket for the record of deletions: object lock on, key without the right to delete | recommended; required in production | owner |
| 10 | The existing `.env` with the keys of OpenAI, ElevenLabs, HeyGen, Google, YouTube and Cloudinary. The owner hands it over personally | not needed to install; section 4 takes the keys out of it | owner |

Get secrets through a password manager or another encrypted way. Never by chat or e-mail.

## 3. Prepare the server

Sign in as `root` with your key. Leave this first session open until step 4 works.

```bash
apt-get update && apt-get install -y git
git clone https://github.com/insight-edge-dev/brainnexus.git /srv/brain-nexus/release
cd /srv/brain-nexus/release && git log -1 --oneline            # compare with the commit the owner named

# 1. your PUBLIC key in a file, one line, begins with ssh-ed25519 or ssh-rsa
nano /root/ops.pub

# 2. the newest Docker version for Ubuntu 24.04
v="5:$(curl -fsSL https://download.docker.com/linux/ubuntu/dists/noble/pool/stable/amd64/ | grep -oE 'docker-ce_[^"_]+' | sort -uV | tail -1 | cut -d_ -f2)"; echo "$v"

# 3. updates, SSH with keys only, firewall, Docker. Put in YOUR address; compare the fingerprint with docs.docker.com
BN_BOOTSTRAP_CONFIRM=I-HAVE-WRITTEN-AUTHORIZATION ADMIN_USER=ops ADMIN_SSH_PUBKEY_FILE=/root/ops.pub ADMIN_CIDR=203.0.113.7/32 \
  HOST_ROLE=staging DOCKER_VERSION="$v" DOCKER_GPG_FINGERPRINT=9DC858229FC7DD38854AE2D88D81803C0EBFCD88 \
  bash infra/deploy/host/bootstrap.example.sh
passwd ops                                                     # needed for sudo; SSH still takes the key only
```

`I-HAVE-WRITTEN-AUTHORIZATION` says that the owner allowed this server. If your address changes, you can only come in through the console of the
server's provider: `ufw allow from <new address> to any port 22 proto tcp`.

```bash
# 4. in a NEW window, before you close the first one
ssh ops@SERVER            # then: sudo -v
dig +short console.example.com; dig +short auth.example.com     # both must print the server's address
```

If the provider has a firewall of its own, open 80 and 443 to everybody and 22 to your address there too.

## 4. Fill in the form

All following commands as `ops`, in `/srv/brain-nexus/release`.

```bash
cd /srv/brain-nexus/release
sudo install -d -m 0700 /root/brain-nexus-setup
sudo install -m 0600 infra/deploy/server.env.example /root/brain-nexus-setup/server.env
sudo nano /root/brain-nexus-setup/server.env
```

**The owner's existing `.env`** is a development file. It is never used as it is: it holds development switches, addresses of the old computer and a path that does not exist
here. Bring it to `/root/brain-nexus-setup/old.env` by an encrypted way (e.g. `scp` to your home folder, then `sudo mv`) and let the installer take only the keys out of it:

```bash
sudo bash infra/deploy/host/install.example.sh keys /root/brain-nexus-setup/server.env /root/brain-nexus-setup/old.env    # prints names only
sudo shred -u /root/brain-nexus-setup/old.env                                                                              # and the copy in your home folder
```

It fills empty lines of part 7 of the form and says what it left behind. The keys then wait: a service reads them only when its switch of part 6 is on. All of them can also be entered, changed
and withdrawn later by a Super Admin in the application (**Guardian, Providers**); a key entered there wins.
Encryption keys and passwords of the old computer are not taken along: a fresh server makes its own.

The form explains every line. The names are the ones that the application reads. In short:

| Part of the form | Names | |
|---|---|---|
| 1 Server | `BN_DEPLOY_ENV`, `BN_PUBLIC_HOST`, `BN_AUTH_HOST`, `BN_ACME_EMAIL` | **required** |
| | `BN_BACKEND_IMAGE`, `BN_FRONTEND_IMAGE`, `BN_MEDIA_WORKER_IMAGE` | production only; empty with staging |
| | `BN_TEMPORAL_RETENTION` | has a value |
| 2 Backup | `BN_BACKUP_RCLONE_REMOTE`, `BN_BACKUP_APPROVED_BY`, `BN_BACKUP_APPROVED_ON`, `BN_BACKUP_REGION`, `BN_BACKUP_KEEP_DAYS`, `BN_BACKUP_AGE_PUBLIC_KEY` | **required** |
| 3 Record of deletions | `BN_TOMBSTONE_S3_ENDPOINT`, `BN_TOMBSTONE_S3_BUCKET`, `BN_TOMBSTONE_S3_REGION`, `BN_TOMBSTONE_S3_ACCESS_KEY_ID`, `BN_TOMBSTONE_S3_SECRET_ACCESS_KEY` | all five, or none (staging) |
| 4 E-mail | `BN_IDP_SMTP_HOST`, `BN_IDP_SMTP_PORT`, `BN_IDP_SMTP_FROM`, `BN_IDP_SMTP_USER`, `BN_IDP_SMTP_PASSWORD` | recommended |
| 5 Internal secrets | `BN_PROTO_AUDIT_HMAC_KEY`, `BN_PROTO_AUDIT_KEY_ID`, `BN_YOUTUBE_TOKEN_KEY`, `BN_MEDIA_ACCESS_SIGNING_KEY`, `BN_METRICS_TOKEN`, `BN_PROTO_APP_PASSWORD`, `BN_IDP_CLIENT_SECRET_VALUE`, `KC_DB_PASSWORD`, `KC_BOOTSTRAP_ADMIN_CLIENT_SECRET`, `POSTGRES_PASSWORD`, `POSTGRES_PWD` | **leave empty**: made once by the installer |
| 6 What is switched on | `BN_REAL_CONTENT_ENABLED`, `BN_CLIENT_SPENDING_ENABLED`, `BN_MANUAL_RELEASE_ENABLED`, `BN_YOUTUBE_CONNECT_ENABLED`, `BN_YOUTUBE_PUBLISH_ENABLED`, the same two for `TELEGRAM` and `FACEBOOK`, `BN_CLOUDINARY_ENABLED`, `BN_RESEARCH_COLLECTION` (1 = automatic collection from approved websites), `BN_ALERT_DELIVERY_ENABLED` (1 = alerts also go to people outside the application), `BN_SUPER_ADMIN_PASSWORD_ONLY` (1 = Super Admins sign in without an authenticator app; the owner accepts the risk) | all `0` at the first installation. The first two: [handover/REAL_CONTENT_ACTIVATION.md](handover/REAL_CONTENT_ACTIVATION.md) |
| 7 Outside services | `OPENAI_API_KEY`, `ELEVENLABS_API_KEY`, `HEYGEN_API_KEY`, `HEYGEN_WEBHOOK_SECRET`, `ELEVENLABS_VOICE_ID_EN`, `ELEVENLABS_VOICE_ID_HI`, `ELEVENLABS_MODEL_ID`, `GOOGLE_PROJECT_ID`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `YOUTUBE_API_KEY`, `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`, `BN_ALERT_SENDER`, `BN_ALERT_CHAT`, `BN_ALERT_CHAT_SECOND`, `BN_ALERT_WEBHOOK`, `BN_ALERT_WEBHOOK_SECOND` | optional, filled by the step above or entered in the application; used only with the switches of part 6 |

- **`HEYGEN_WEBHOOK_SECRET` stays empty.** Finished clips are asked for (polled), so no notice from HeyGen is needed, and the proxy answers 404 on
  every `/webhooks/…` address. It would matter only after a reviewed change of the proxy and a webhook registered at HeyGen.
- The redirect address for Google is made from `BN_PUBLIC_HOST`: `https://<console name>/oauth/youtube/callback`. The same text must stand in Google
  Cloud, at an OAuth client of type "Web application". Needed only when YouTube is opened.
- Every other setting has a fixed, tested value in the templates. The full list with explanations:
  [handover/PRODUCTION_ENVIRONMENT_CHECKLIST.md](handover/PRODUCTION_ENVIRONMENT_CHECKLIST.md).
- **To change a setting later:** change the form, then one command: `sudo bash infra/deploy/host/install.example.sh switch /root/brain-nexus-setup/server.env`
  (it does `files`, `check`, `start` and `health`). A form from an earlier release needs no change: a line it does not have means "off". Changes made directly in `/etc/brain-nexus`
  are overwritten. The passwords of part 5 are the exception: once the databases exist they cannot be changed through the form.

## 5. Install

One script, one step at a time. It stops at the first problem and says why. Every step can be repeated.

```bash
I="sudo bash infra/deploy/host/install.example.sh"             # in every new session again

$I files /root/brain-nexus-setup/server.env    # "still missing: nothing"; prints names, never values
sudo rclone config --config /etc/brain-nexus/rclone.conf       # n = new remote, name: offsite, type: s3 (or yours), endpoint and key of the backup bucket
sudo chmod 0600 /etc/brain-nexus/rclone.conf
sudo rclone lsd offsite: --config /etc/brain-nexus/rclone.conf # must answer without an error (a key for one bucket only: rclone ls offsite:BUCKET)

$I build                                       # makes the three images here; the media image takes longest. Production: skip
$I check                                       # settings accepted by Docker, the API and both workers
$I database                                    # PostgreSQL, its roles and four databases
$I temporal                                    # tables, server and namespace of the workflow server
$I backup                                      # first encrypted backup at the other provider; switches on the nightly timer
$I migrate                                     # all tables of the application. Refuses without a backup younger than 3 hours
$I start                                       # Keycloak first (2 to 4 minutes at its first start), then everything; gets the certificates
$I health                                      # every line "ok"; ends with "health done"
```

Right after `files`: put `/etc/brain-nexus/internal-ca/ca.key` and copies of `server.env` and `internal-secrets.env` into the owner's password manager.
**Without `internal-secrets.env` a backup cannot be brought back to life on another server.** Then remove `ca.key` from the server
(`sudo shred -u /etc/brain-nexus/internal-ca/ca.key`).

From now on `sudo bn` is Docker Compose with all the right files: `sudo bn ps`, `sudo bn logs --tail 100 backend`, `sudo bn restart worker-core`.
**Never `bn down -v`: it deletes the data.**

**SSL:** Caddy gets both certificates from Let's Encrypt at the first `start` and renews them by itself. It needs correct DNS and open ports 80 and 443,
nothing else. If it fails: `sudo bn logs --tail 50 proxy`, correct the DNS, `sudo bn restart proxy`. Let's Encrypt limits repeated attempts, so
correct the DNS before you try again.

**Images for production:** the owner sets the repository variable `BN_RELEASE_IMAGES_ENABLED` to `true` (GitHub → Settings → Secrets and variables →
Actions → Variables). Then Actions → "Release images" → Run workflow with the newest commit of `main` that has a green CI run. It prints the three lines
for part 1 of the form. On the server once: `sudo docker login ghcr.io` with a token that may only read packages.

## 6. First Super Admin, roles, authentication

The application stores no passwords. Accounts live in Keycloak on this server; the application adds what a person may do. **Both sides must agree**, and
removing either one takes the right away. No account and no password exists in the repository.

```bash
export BN_DEPLOY_ENV=staging
# with an e-mail service: the person gets a link, valid 24 hours
sudo -E idp_admin.sh first-admin OWNER@EXAMPLE.COM
# without one: check the address with the person first. A one-time password appears once, on this screen only
sudo -E idp_admin.sh first-admin OWNER@EXAMPLE.COM --address-checked
```

The command prints a line `Subject (sub): …` and the complete next command. Run that one with `sudo` in front:

```bash
sudo bn run --rm --no-deps backend python scripts/deploy_identity.py bootstrap-admin \
  --issuer https://auth.example.com/realms/brain-nexus --subject <sub> --actor owner --confirm-first-admin      # "created": true
```

It works exactly once; afterwards it is refused for everybody (`PLATFORM_ADMIN_EXISTS`).

The Super Admin then opens `https://console.example.com/sign-in?client=platform-operator`, sets a password of 14 or more characters and connects the authenticator
app. **Without an e-mail service this first sign-in ends with a refusal. That is correct:** a new authenticator is no proof yet. Sign in once more with
password and code.

**Make a second Super Admin soon**, or the loss of one account costs a day and two people: `idp_admin.sh add EMAIL bn-platform-admins` prints the next command
(`request-admin`, only the names and the reason are missing), and the first one confirms on the page `/admin`. More:
[handover/SUPER_ADMIN_SETUP.md](handover/SUPER_ADMIN_SETUP.md), section 5. Never delete a Super Admin's account in Keycloak.

**Other people: no command on the server.** The Super Admin makes the client under **Platform → Clients**, then opens its team page (**People & Access** lists every client) →
**Invitations**: name, e-mail address, role. In the same step the application makes the account in Keycloak with the matching group. The person gets the link to choose a password by
e-mail; without an e-mail service the page shows a password that works once, to the Super Admin only. The invitation link is shown once: send it to that person. The independent
reviewer of the platform is invited on **People & Access** itself.

**Billing approver.** Without one, an order at a provider whose cost is unclear stays reserved for good: a Super Admin cannot settle it, another person looks at the bill. Orders belong
to one organization, so the Super Admin invites this person on the team page of **each client** with real orders, and on **People & Access** for the platform's own. It is given alone, without another role and for all brands. The
person signs in for that client (`/sign-in?client=…`) and settles under **Spending Approvals**.

| Role in the invitation | Group the application gives in Keycloak | May | Authenticator |
|---|---|---|---|
| platform administrator: not by invitation, see above | `bn-platform-admins` | run the platform: clients, plans, health. No approval of a client's content | required |
| Administrator | `bn-client-admins` | run one client: people, brands, settings | required |
| Approver | `bn-client-approvers` | approve content | required |
| Financial reviewer | `bn-financial-reviewers` | review financial content | required |
| Billing approver: only the Super Admin gives it | `bn-billing-approvers` | settle orders whose cost is unclear and allow spending, for the organization of the invitation only | required |
| Release reviewer: only the Super Admin gives it | `bn-release-reviewers` | the independent review of each publication, for the organization of the invitation only | required |
| Release approver: only the Super Admin gives it, never to the release reviewer | `bn-release-approvers` | the GO of each publication, for the organization of the invitation only | required |
| Editor | `bn-client-editors` | make and edit content | if set up |
| Publisher | `bn-client-publishers` | plan publications | if set up |
| Reviewer | `bn-client-reviewers` | review | if set up |
| Read-only | `bn-client-viewers` | read only; needs an address of its own | if set up |

A client's administrator does the same for their own client; on a server without an e-mail service they change roles and suspend, and the Super Admin invites. The person first sets the
password, then opens the invitation. The one who makes a piece cannot approve it, so a client needs at least two people.

Roles, brands and pages, suspend, take back, remove, a lost phone or password: all on the team page; each changes both sides. When Keycloak did not answer, the page says so and
**Repeat** finishes it. What administrators did stands on **People & Access**. A server that was installed before this release gets the needed account by `files` and `start` of the normal
update (section 10); accounts made earlier by command stay and are managed from the page too.

**A lost or misused account of a Super Admin:** [handover/SUPER_ADMIN_SETUP.md](handover/SUPER_ADMIN_SETUP.md), sections 5 and 8.
Keycloak's own console is closed from outside: `ssh -L 18080:127.0.0.1:18080 ops@SERVER`, then `http://localhost:18080/admin/`.

## 7. Check that it works

```bash
sudo bash infra/deploy/host/install.example.sh health                                       # all "ok"
sudo bn exec worker-media python -m brain_nexus.media.render.selfcheck | tail -5            # "ok": true = pictures and videos can be made
sudo bn run --rm --no-deps -T migrate python scripts/deploy_db.py audit-verify              # every chain "valid": true
sudo systemctl list-timers brain-nexus-backup.timer                                         # next backup tonight
sudo reboot                                                                                  # afterwards: health again, everything came back by itself
```

From **another** computer: `nmap -Pn SERVER` shows only 80 and 443 (22 only from your address).

In the browser:

1. `http://console…` goes to `https://console…`, with a valid certificate. A private window shows the sign-in page and no data.
2. The Super Admin signs in with password and code, and sees the platform pages.
3. Make two test clients with one person each. Neither sees the other, also not by typing an address.
4. As the first client: make an automation, let a second person approve it, start it. It ends at the approval, marked as a test, because real AI calls are closed.
5. Open and download one finished picture.
6. Try a real AI order or a publication: it must be **refused**.

## 8. Not planned: moving the data of the old computer

**Skip this section.** The owner decided on a fresh installation. The tools stay here in case that changes. They work only on a new, empty server, before its first start.

| Comes along | Does not |
|---|---|
| all clients, brands, content, approvals, plans, history, the audit trail, media, production runs, files of paid orders | accounts and passwords of the old computer (nobody from there can sign in), the provider keys, workflows that were still running |

**You need** the file `brain-nexus-data.tar.gpg` with its `.sha256`, and its password by telephone. The server must be new and empty.

**On the old computer** (the owner, Git Bash, in the repository folder; its database keeps running):

```bash
./dev.sh stop
./dev.sh sandbox backup                    # prints the folder: .local/backups/<TIME>
bash infra/deploy/host/pack_data.example.sh .local/backups/<TIME> /d/transfer/brain-nexus-data.tar.gpg
```

`/d/transfer` is an example: any existing folder outside the repository. The file is encrypted and also holds the old audit key. Bring the `.tar.gpg` and the `.sha256` to
`/root/brain-nexus-setup/` on the server. Tell the password (`….password.txt`) by telephone, never together with the file. Do not work on the old
computer afterwards: the two installations do not know of each other.

**On the server**, sections 3 and 4 done, before section 5:

```bash
cd /srv/brain-nexus/release
I="sudo bash infra/deploy/host/install.example.sh"; V="sudo bash infra/deploy/host/move_data.example.sh"
F=/root/brain-nexus-setup/server.env; D=/root/brain-nexus-setup/data/<TIME>

$V unpack /root/brain-nexus-setup/brain-nexus-data.tar.gpg $F      # asks for the password; puts the old audit key into the form
$I files $F                                # then rclone config as in section 5
$I build && $I check && $I database && $I temporal
$V check $D                                # changes nothing: is it whole, does it fit, is this server empty?
$V restore $D                              # all or nothing; compares every table and every file; ends with "restore done"
$I backup && $I migrate
$V finish                                  # ends with "ready: install.sh start"
$I start && $I health
```

If `restore` stops, do not start the server. `$V undo $D` empties it again (only before the first start), then repeat.

**Super Admin after a move.** `bootstrap-admin` is refused, because the moved data already holds an administrator. Two people are needed, and one day:

```bash
export BN_DEPLOY_ENV=staging; ISS=https://auth.example.com/realms/brain-nexus
sudo -E idp_admin.sh first-admin OWNER@EXAMPLE.COM --address-checked           # note the sub; do not run the command it prints
sudo bn run --rm --no-deps backend python scripts/deploy_identity.py request-admin --issuer $ISS --subject <sub> --actor owner-1 \
  --person "Full Name" --requested-by "Name of the first person at the server" --reason "server after the move"
# 24 hours later, a SECOND person, who did not ask and is not the new administrator:
sudo bn run --rm --no-deps backend python scripts/deploy_identity.py confirm-admin --request <request id> --confirmed-by "Full Name"
```

The wait protects against somebody who takes over a server; it is not a fault. Then remove the old administrator under **People & Access**, and invite the
other people again (section 6).

Accounts and orders of the old installation are **held** until a person has compared them (Workspace, Publishing; Spending). Nothing is published or paid because of
the move. Afterwards delete `$D`, the `.tar.gpg` and the password file: they hold everything about every client.

Tried on 28 December 2026 with a real copy of the data: 298 tables and 104,861 rows, each table equal to the original; 4,697 files; every signature of the
audit trail valid; no client sees a row of another. Not tried by a person yet: the two commands with the 24 hours.

## 9. Backup and restore

Every night at 21:00 UTC (02:30 in India) all four databases, the media and the production runs go encrypted to the other provider. The server keeps three days.

```bash
sudo systemctl start brain-nexus-backup.service && journalctl -u brain-nexus-backup.service -n 5 --no-pager      # a backup now
sudo rclone ls offsite:BUCKET --config /etc/brain-nexus/rclone.conf | tail                                        # what is there
```

**Test a restore every week on another computer** with Docker and a clone of this repository. It opens the newest backup in a throwaway database without
network, compares every table and removes everything again:

```bash
# there: backup.env and rclone.conf from the server's /etc/brain-nexus, and the private age key
sudo RCLONE_CONFIG=/root/rclone.conf BN_RESTORE_DRILL_DRY_RUN=0 BN_RESTORE_DRILL_AGE_IDENTITY_FILE=/root/brain-nexus-backup.key \
  bash infra/deploy/backup/restore_drill.example.sh /root/backup.env                                               # "restore-drill: OK"
```

(`BN_RESTORE_DRILL_REPO` in that `backup.env` is the folder of the clone.)

**A real restore** uses the same script as section 8. It needs the backup, the private age key, and the **same** `server.env` and `internal-secrets.env` as before.

```bash
cd /srv/brain-nexus/release                # at the commit that was installed, or a newer one
I="sudo bash infra/deploy/host/install.example.sh"; V="sudo bash infra/deploy/host/move_data.example.sh"; F=/root/brain-nexus-setup/server.env

# a NEW server: sections 3 and 4; both secret files back at their places under /root/brain-nexus-setup; then
#   $I files $F, rclone config as in section 5, $I build, $I check

sudo rclone copy offsite:BUCKET/staging/brain-nexus-staging-<time>.tar.age /root/ --config /etc/brain-nexus/rclone.conf
$V unpack /root/brain-nexus-staging-<time>.tar.age /root/brain-nexus-backup.key        # the key comes to the server for this only
D=/root/brain-nexus-setup/data/<time>

# the SAME server: stop it and set aside what is there. Nothing is deleted; it prints how to delete it later
sudo bn stop && $V aside $D --confirm brain_nexus_staging

$I database && $I temporal && $V check $D && $V restore $D
$I backup && $I migrate && $V finish && $I start && $I health
sudo shred -u /root/brain-nexus-backup.key; sudo rm -r "$D" /root/brain-nexus-staging-<time>.tar.age
```

Accounts come back with it: the Super Admin signs in as before, and no second bootstrap is needed. Everybody signs in again. What could have been published
or paid after the backup is held until a person has compared it. Workflows that were running do not come back; schedules are made again by themselves.

## 10. Update and rollback

**The normal way after the first installation** is the page **Releases**: the Super Admin confirms a release once, and the server does the rest and goes back by itself when
something fails. It is switched on once: [handover/RELEASES.md](handover/RELEASES.md). The commands below stay for a server where it is off, and for repairs.

**Update** to a newer `main`:

```bash
cd /srv/brain-nexus/release && sudo git log -1 --format=%H | sudo tee -a /root/brain-nexus-setup/releases.txt   # remember where you were
sudo git fetch origin && sudo git checkout <new commit>
I="sudo bash infra/deploy/host/install.example.sh"
$I files /root/brain-nexus-setup/server.env && $I build && $I check
$I backup && $I migrate && $I start && $I health                # with production: new digests in the form instead of `build`
```

**Back to a release from before one of the switches:** the older installer refuses a name in the form that it does not know. Set the switch to `0`, run
`install.sh switch`, take its lines out of the form, then go back.

**With real AI content open,** it stays open. Leave the two files in `activation/` where they are. Only a release that changes the rules about money closes it; the page
**Spending Approvals** then says so, and the Super Admin and the reviewer confirm again.

Each release has its own images, named after its commit; the earlier ones stay on the server for the way back.

**Rollback** to the release before:

```bash
sudo git checkout <earlier commit>
$I files /root/brain-nexus-setup/server.env && $I start && $I health     # with production: the earlier digests in the form first
```

`start` refuses when the database belongs to another release ("the tables do not belong to this release"). This happens when the update changed the tables.
Migrations only go forward: then restore, on the same server, the backup that `$I backup` made just before the update (section 9), or correct the fault in a newer release. Never change
the database by hand.

**Stop:** paid AI orders only `sudo bn stop worker-generation`; visitors only `sudo bn stop proxy`; automation only `sudo bn stop worker-core worker-media`; everything `sudo bn stop`. Start again: `$I start`.

**Once a year:** the internal certificates between the services are valid for 365 days. Before that:

```bash
cd /etc/brain-nexus && sudo mkdir -p old && sudo mv pg-tls temporal-tls internal-ca old/ && cd /srv/brain-nexus/release
$I files /root/brain-nexus-setup/server.env && sudo bn up -d --force-recreate --wait && $I health
```

## 11. What stays closed, and who opens it

| Closed | Why | Opened by |
|---|---|---|
| `BN_DEPLOY_ENV=production` | the release gates are not signed. The program starts, but nobody has allowed it | **T19** staging test signed by an independent tester → **T47** independent review → **T50** GO of a named person, in this order |
| Real AI content (OpenAI, ElevenLabs, HeyGen) | the switches are `0`, and with `1` nothing is ordered until two people opened it. Content runs end as marked test pieces | the Super Admin and a second person, the reviewer, on the page **Spending Approvals**. Not T19, T47 or T50 on `staging`; on `production` one release with T19 and T47 passed. Step by step: [handover/REAL_CONTENT_ACTIVATION.md](handover/REAL_CONTENT_ACTIVATION.md) |
| Spending | no client has a budget | the Super Admin, for each client and provider, in the dashboard (same guide, section 6) |
| Uploads to YouTube by the application | built, switched off (PROPOSED). `BN_LIVE_PUBLISHING` stays refused everywhere | a security review, `BN_YOUTUBE_PUBLISH_ENABLED=1` in the form, the recorded **T19** and **T47** and a GO (**T50**), then **T51** one single private upload. [Publishing guide](handover/PUBLISHING_ACTIVATION_GUIDE.md) |
| Posting by hand (WhatsApp, YouTube) | built, switched off | the gates above and `BN_MANUAL_RELEASE_ENABLED=1` (same guide, section 9) |
| Connecting YouTube channels | built, switched off | a security review, then `BN_YOUTUBE_CONNECT_ENABLED=1` in the form |
| Cloudinary | the server keeps media on its own disk | `BN_CLOUDINARY_ENABLED=1` in the form, the three keys there or on the page Guardian, Providers, `install.sh files`, `check`, `start`, then once the Super Admin connects it on the page "Media Storage" (or one person at the terminal: `install.sh cloudinary`). Works with and without real AI content: [Cloudinary](handover/PROVIDER_CONFIGURATION_GUIDE.md#cloudinary-private-media-storage) |
| Alerts to people | switched off (`BN_ALERT_DELIVERY_ENABLED=0`) | the owner chooses who gets them: `BN_ALERT_SENDER` and `BN_ALERT_CHAT` (Telegram) or `BN_ALERT_WEBHOOK` in the form, `BN_ALERT_DELIVERY_ENABLED=1`, `install.sh switch`. Then a Super Admin adds the receiver on the page **Guardian, Alert receivers**, sends the test and switches it on. A second step for alerts nobody confirms: the names ending in `_SECOND`. The watchdog tells the same people by itself when the application is down; its test: `bn exec watchdog python -m brain_nexus.analytics.watchdog test-alert --config infra/watchdog/deploy.json --state /var/lib/brainnexus/watchdog/watchdog.sqlite`. More: [docs/operations/MONITORING.md](docs/operations/MONITORING.md) |
| Automatic collection from websites | switched off (`BN_RESEARCH_COLLECTION=0`): the program that fetches pages does not run | `BN_RESEARCH_COLLECTION=1` in the form and `install.sh switch`. On a server installed before this release bring `ca.key` back to `/etc/brain-nexus/internal-ca/` for that one command: the new program needs its own certificate. Then two administrators complete the record `company_research` on the page **Guardian, Providers**. It reads only sources that a person approved in the application, on public addresses, port 443. The addresses of the page **Knowledge Sources** (feeds and files) also have to stand in `/etc/brain-nexus/connectors/hosts.json`, in the form of `apps/backend/config/connector_egress.json`; without that file they stay closed. The company research does not need it. Back to `0` and `switch`: it is stopped and removed |
| Releases that start without a person | the page **Releases** says so; until then a person orders each release there | the proposed amendment of the specification, accepted by the people it names, then a Super Admin on the page |
| The media image outside the project | the H.264 licence question (**D-9**) is not decided | the owner, with legal advice |

A key in the form opens none of these. Do not change a check, a compose rule or a database constraint to get past a refusal: each needs a person's decision.

## 12. Known limits

- **Never done on a real server so far:** certificates of Let's Encrypt, a real e-mail service, a backup to a real bucket, the workflow "Release images", load. The
  rehearsal uses its own certificate authority and a folder in place of the bucket.
- One server has no failover: while it is down, the application is down.
- Keycloak, Temporal in this form and several rules are proposals that a named person still has to accept (`PROPOSED` in [DECISIONS.md](DECISIONS.md)).
- Automatic posting to WhatsApp Channels, Instagram and X does not exist. For Telegram channels and Facebook Pages it is built and off, and was never tried with the real platforms.
- After a data move the files of old paid orders lie in a volume of their own. They are in every backup, but deleting a client does not reach them while paid AI calls
  are closed: remove that client's files there by hand, and note it.
- `/readyz` may say `objectstore: unavailable`. No object store is used; it does not decide readiness.
- Everything else that is open: [handover/KNOWN_ISSUES_AND_REMAINING_WORK.md](handover/KNOWN_ISSUES_AND_REMAINING_WORK.md).

## 13. Troubleshooting

First `sudo bn ps`, then `sudo bn logs --tail 100 <service>`. Messages name the setting, never its value. Remove names and addresses before you share a log.

| What you see | Cause | What to do |
|---|---|---|
| `still missing: …` | an empty required line in the form | fill it, repeat `files` |
| `not a name of the form` | a line that does not belong there, often copied from a development `.env` | remove it. A development `.env` is never used on a server |
| `no image … first install.sh build` | the clone is at another commit than the images | `build` |
| `build` stops at `uv` / `ghcr.io` | that registry cannot be reached | `sudo BN_BUILD_ARGS="--build-arg UV_IMAGE=astral/uv@sha256:8378047194bd6f361220fb1a9af9cebb3f348ae967f2c7d5997d47fc3dd64fe9" bash infra/deploy/host/install.example.sh build` |
| `build` is killed | not enough memory | 16 GB, or add swap for the build; `sudo bn stop` during an update |
| `the application refuses these settings` | the names are printed above it | correct the form, `files`, `check` |
| `no backup` | rclone remote, bucket or key | `sudo rclone lsd offsite: --config /etc/brain-nexus/rclone.conf` |
| Pieces stay simulated although both switches are `1` | the page **Spending Approvals** names what is missing and who can give it | [guide](handover/REAL_CONTENT_ACTIVATION.md) |
| A real presenter or voice is refused although it worked last week | the worker could not read the provider accounts for 7 days | `sudo bn logs --tail 100 worker-generation`; by hand `read-accounts` (guide, section 5) |
| `BACKUP_REQUIRED` or "refusing to migrate" | no checked backup younger than 180 minutes | `backup`, then `migrate` |
| No certificate | DNS, port 80, or a `CAA` record | section 5, SSL |
| Keycloak not healthy at the first start | it needs 2 to 4 minutes and about 1 GB | wait, repeat `start`; `sudo bn logs idp` |
| Signed in at Keycloak, refused by the application | group and role do not fit, no authenticator used, or no invitation accepted | section 6; reasons on the page `/admin`. After the very first sign-in: sign in once more |
| `PLATFORM_ADMIN_EXISTS` | the first Super Admin already exists | sign in as that person, or `request-admin` |
| Invitation: `EMAIL_MISMATCH`, `IDP_ROLES_MISSING`, `EMAIL_NOT_VERIFIED` | another address, another group, address never confirmed | team page → the person → **Check sign-in**; or revoke the invitation and invite again |
| A run stays queued | a worker is down | `sudo bn ps`; `sudo bn restart worker-core`. The run continues by itself |
| A run is HELD | a check found something, or an input is missing | the reason is at the top of its page |
| Media does not open, 503 | `BN_MEDIA_ACCESS_SIGNING_KEY` missing | `files` makes it, then `start` |
| Certificate errors between the services after a year | internal certificates ended | section 10, "Once a year" |
| Disk full | media, images of old releases, logs | `df -h`, `sudo docker image ls`; remove only images of releases you will not return to. Never `docker volume prune` |
| Data could be lost, or a key leaked | | `sudo bn stop proxy`, tell the owner, then [docs/sandbox/INCIDENT_RESPONSE_RUNBOOK.md](docs/sandbox/INCIDENT_RESPONSE_RUNBOOK.md) |

More cases: [AI_DEPLOYMENT_HANDOVER.md](AI_DEPLOYMENT_HANDOVER.md), section J.

## 14. Report back to the owner

Commit installed, result of each step of section 7, what was not tried, where the backup key and the two secret files are kept, and who is Super Admin. "Installed" is
not "live": what section 11 lists is still closed.

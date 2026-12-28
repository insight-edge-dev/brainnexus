# Super Admin and sign-in: set-up instructions for the deployment

> **Start here: [DEPLOYMENT_HANDOVER.md](../DEPLOYMENT_HANDOVER.md)** (28 December 2026), one guide from `git clone` to the checks, with one form for all settings and a
> rehearsed installer. The installer already did sections 2 and 3 of this page; continue with section 4.

For the person or agent who installs the server. Needs only this repository and the runbook `docs/operations/M44_DEPLOY_RUNBOOK.md`
(sections 1 to 4 come first). `example.com` stands for the owner's domain everywhere. Marks: **[tried]** = done on a development
computer on 2026-12-26 with the real files, staging rules, https with a temporary certificate authority and throwaway accounts
(`tools/ci/idp_up_check.sh`). **[verify]** = never done yet; check it on the server.

Production is on HOLD and publishing is OFF. Nothing here changes that.

## 1. How sign-in works

- The application stores no passwords. It accepts people from one OpenID Connect provider. The files here use **Keycloak 26.8.4** on the same
  server. This is a **proposal**: the owner must agree before it is used. Another provider works if it gives an https issuer, a `groups` claim,
  and `amr: ["mfa"]` after a second factor.
- A role works only when **both** sides give it: the provider puts the person in a group, and the application has a membership for that person
  in one client. Removing either one is enough to take the role away.
- Privileged roles work only after password **and** authenticator code. The provider asks for it, and the application checks it again.

| Provider group | Role in the application | Authenticator |
|---|---|---|
| `bn-platform-admins` | `platform_admin` (Super Admin) | required |
| `bn-client-admins` | `tenant_admin` | required |
| `bn-client-approvers` | `sandbox_approver` | required |
| `bn-financial-reviewers` | `financial_reviewer` | required |
| `bn-client-editors` / `bn-client-publishers` / `bn-client-reviewers` | `brand_editor` / `publisher` / `sandbox_reviewer` | asked for if the person has one |
| `bn-client-viewers` | `client_viewer` (read only; removes every other role) | asked for if the person has one |

**The reviewer of real AI content** (`bn-financial-reviewers`) is invited by the Super Admin on the page Spending Approvals, into the platform's own organization, and sees
only that one section: [REAL_CONTENT_ACTIVATION.md](REAL_CONTENT_ACTIVATION.md).

`billing_approver` appears in the team page but has no group: the application's sign-in rules do not know this role today. Do not invite with it.

## 2. What to ask the owner

1. Agreement to use Keycloak on this server.
2. A second name, e.g. `auth.example.com`, with an `A` record to the server (next to `console.example.com`).
3. **The Super Admin's e-mail address.** It becomes the sign-in name. Use a personal mailbox, not a shared one.
4. An e-mail service: host, port, sender address, user, password. Optional, but without it there are no one-time links and no self-service
   password recovery.
5. An authenticator app on the owner's phone.

Never ask the owner for a password and never send one by chat or e-mail.

## 3. Install the provider

Run in the release folder as in the runbook. `bn` is the runbook's function with one more file at the end of the list:
`-f $D/topology/compose.idp.yml`. Use it in this form from now on, also for updates and for the overlay list of the rollback script.

```bash
E=/etc/brain-nexus; D=infra/deploy
sudo tee -a $E/deploy.env < $D/topology/idp.env.example >/dev/null
sudo cp $D/proxy/auth.caddy.example $E/proxy/auth.caddy
sudo cp $D/proxy/Caddyfile.example $E/proxy/Caddyfile            # it must contain the line: import /etc/caddy/sites/*.caddy
sudo install -m 0600 $D/secrets/idp.env.example $E/secrets/idp.env
sudo install -m 0755 $D/host/idp_admin.example.sh /usr/local/sbin/idp_admin.sh
sudoedit $E/deploy.env            # BN_AUTH_HOST=auth.example.com, BN_IDP_SMTP_* (leave the host empty if there is no e-mail service)
sudoedit $E/secrets/idp.env       # three values from: openssl rand -hex 32
sudoedit $E/secrets/app.env       # BN_IDP_CLIENT_SECRET_VALUE = the SAME value as in idp.env
sudoedit $E/backend.config.env    # the block KEYCLOAK-BEGIN … KEYCLOAK-END: remove "# " before every BN_ line, put in both host names
sudoedit $E/backup.env            # add keycloak to BN_BACKUP_DATABASES
```

Keep `BN_OIDC_DISCOVERY=false`. With discovery the API waits for the provider, and the proxy in front of the provider waits for the API.

```bash
export BN_DEPLOY_ENV=staging                                     # or production; it must match deploy.env
bn config --quiet && bn pull
bn up -d --wait postgres
sudo -E idp_admin.sh database                                    # once: role and database `keycloak`                       [tried]
bn up -d --wait idp                                              # the first start takes 2 to 4 minutes; imports the realm once   [tried]
sudo -E idp_admin.sh setup                                       # console address and e-mail; again after changing BN_IDP_SMTP_*  [tried]
# continue with the runbook: Temporal, backup, migration, then everything:
bn up -d --wait
curl -fsS https://auth.example.com/realms/brain-nexus/.well-known/openid-configuration | head -c 200      # [verify] certificate
curl -s -o /dev/null -w '%{http_code}\n' https://auth.example.com/admin/                                 # must print 404      [tried]
```

The realm is in `infra/deploy/idp/realm.json`, without passwords or real addresses. It contains:

- Realm `brain-nexus`, no self-registration, e-mail check, recovery by e-mail, sign-in pause after 5 wrong attempts, passwords of 14 or more characters.
- Client `brain-nexus-console`: confidential, authorization code with PKCE S256, exactly one return address
  `https://console.example.com/auth/callback` (used by sign-in and by invitations), no password grant, no refresh tokens.
- Token contents: `groups`, `email`, `email_verified`, `amr`. `mfa` is in `amr` only after a code from an authenticator that already existed.
- Event log for 90 days. Sign-in is asked again every time; there is no silent sign-in.

After the first start the file is not read again. Later changes are made in the console: `ssh -L 18080:127.0.0.1:18080 ops@server`, then
`http://localhost:18080/admin/`. Make a personal console account once with `sudo -E idp_admin.sh console-account <name>` [verify].

## 4. The first Super Admin

```bash
sudo -E idp_admin.sh first-admin OWNER-EMAIL
```

- **With an e-mail service** the owner gets a link, valid 24 hours, and sets their own password and authenticator there.
- **Without one**, add `--address-checked` after confirming the address with the owner. The command shows a one-time password once, on the
  terminal only. The owner should be present or on the phone. At the first sign-in they replace it and set up the authenticator.

The command prints the person's `sub` and the complete next command. Run that once:

```bash
bn run --rm --no-deps backend python scripts/deploy_identity.py bootstrap-admin \
  --issuer https://auth.example.com/realms/brain-nexus --subject <sub> --actor owner --confirm-first-admin
```

It answers `"created": true`. Every later run is refused (`PLATFORM_ADMIN_EXISTS`), also for another person. [tried]

**Without an e-mail service, tell the owner this:** the sign-in in which they set up the authenticator ends with a refusal from the
application. That is correct, because a new authenticator is no proof yet. They sign in a second time with password and code. [tried]

**Sign-in address:** `https://console.example.com/sign-in`, button "Platform administration" (new page, tested separately, not by the check
above). Direct link: `https://console.example.com/sign-in?client=platform-operator`.

Check: after sign-in the session shows `platform_admin` and `mfa: true`. [tried at the API]

## 5. Recovery

| What happened | What to do | |
|---|---|---|
| Forgotten password, e-mail works | "Forgot password" on the sign-in page. The authenticator is still asked for | [tried] |
| Forgotten password, no e-mail service | `sudo -E idp_admin.sh reset-password EMAIL` | [verify] |
| Lost phone | `sudo -E idp_admin.sh reset-authenticator EMAIL`, only after checking by voice or in person who is asking. It renews password and authenticator together | [tried with e-mail] |
| Lost Super Admin (both) | the same `reset-authenticator`. The account keeps its `sub`, so the application still knows the person. No second bootstrap is needed or possible | [tried with e-mail] |
| Super Admin's mailbox is gone | in the console change the address of the **existing** account, then `reset-authenticator` | [verify] |

- **Never delete the Super Admin's account in Keycloak.** A new account has a new `sub`, and the application refuses a second bootstrap for ever.
  Then only the recovery below, or a restore of the database `keycloak`, helps. This is why that database must be in the backup.
- **Make a second Super Admin soon after the first** (Mission 45; the way is a proposed decision). With only one, a loss costs a day and two people.

  1. Make the person's account at the sign-in provider, in the group for `platform_admin`, and note its `sub`.
  2. On the server, somebody asks for them. This gives nothing yet:

     ```bash
     bn run --rm --no-deps backend python scripts/deploy_identity.py request-admin --issuer <issuer> --subject <sub> --actor <id> \
       --person "Full Name" --requested-by "Full Name" --reason "second administrator"
     ```
  3. The present Super Admin opens **Administrators** (`/admin`), speaks with the person, and confirms or refuses. Nobody can confirm themselves.
- **The only Super Admin is lost for good:** the same request, then a **second person** confirms it on the server. That person did not ask and is
  not the new administrator. While an administrator exists who could still answer in the app, this opens 24 hours after the request; a request
  is open for 7 days:

  ```bash
  bn run --rm --no-deps backend python scripts/deploy_identity.py confirm-admin --request <request id> --confirmed-by "Full Name"
  ```
  The names are what the people at the server type; they are written into the audit log, not proven. Keep access to the server with people you trust.
- **A Super Admin's computer or phone was stolen:** another Super Admin ends all their sessions under **Administrators**, or on the server:
  `deploy_identity.py end-sessions --actor <id> --by "Full Name" --reason "..."`. Then lock or reset the account at the provider.
- **If a Super Admin leaves:** another one removes them under **Administrators**. The last one can never be removed: add the successor first.

## 6. Clients and invitations

1. The Super Admin creates the client and its brands: **Platform → Clients**. [tried at the API]
2. Make the person's account, in the group for the role: `sudo -E idp_admin.sh add EMAIL bn-client-admins`. They get the one-time link, or you get
   a one-time password (then add `--address-checked`). [tried with e-mail]
3. In the application: the client's team page → **Invitations** → the same e-mail address, the matching role. Copy the link shown there. It is shown
   once: `https://console.example.com/invitation#client=<client>&token=<token>`. Send it through a trusted channel. It lasts 72 hours unless changed.
4. The person first uses the one-time link of step 2, then opens the invitation and signs in. [tried at the API; the page: verify]

The invitation fails with `IDP_ROLES_MISSING` if the group does not fit the role, with `EMAIL_MISMATCH` for another address, and with
`EMAIL_NOT_VERIFIED` if the address was never confirmed. After 5 mismatches it is locked: revoke it and invite again.

**Changing a role:** set the group with `idp_admin.sh groups EMAIL GROUP…` [tried] and change the role in the application. The team page can only take
rights away from an existing membership. For more rights, remove the member and invite again with a new actor id; an old id is never reused. [verify]

## 7. Keeping clients apart

Separation is enforced by the API and by the database, not by the pages. Tried: an administrator of client B gets `403 SCOPE_DENIED` for client A, no
list of clients, and `403 NO_MEMBERSHIP` when signing in to client A. Repeat it on the server with two test clients before real clients are added.

## 8. Deactivating a person

Do **both**, in this order:

1. Application: client's team page → **Suspend** (can be undone) or **Remove** (final). This ends open sessions at once.
2. Server: `sudo -E idp_admin.sh disable EMAIL`. This stops every new sign-in.

Step 2 alone leaves an open session working until it ends: 30 minutes without use, 8 hours at most. [tried]

**The only administrator of a client** cannot be suspended or removed (`409 LAST_ADMIN`), not even by the Super Admin [tried]. Invite a second
`tenant_admin` first. In an emergency suspend the whole client under **Platform → Clients**: by the code that ends every session of that client at
once. [verify] Then run step 2 and reactivate the client.

**Super Admin account misused:** nobody else can end that session in the application. Run `idp_admin.sh disable EMAIL`, then `bn stop proxy`,
which closes the site for everybody. Keep it closed for more than 30 minutes: an unused session ends by itself after that time.

## 9. What was tried, and what was not

Tried on 2026-12-26 with `tools/ci/idp_up_check.sh`, images built from commit `525d550`, staging rules, real tokens from Keycloak:

- Keycloak runs read-only and without capabilities, with its database over verified TLS. Its console, `master` realm, account pages, registration and
  metrics are closed from outside (14 addresses and 8 path tricks). Another return address and a sign-in without PKCE are refused.
- First owner without e-mail: one-time password, own password, authenticator; bootstrap once; second time refused; signed in with `mfa: true`.
- Password only: `amr=["pwd"]`, and the application refuses the administrator (`403 NO_ROLES`), even when the provider was set wrongly on purpose.
  Setting up an authenticator during a sign-in also gives only `["pwd"]`. Password and code: `["pwd","mfa"]`.
- Two clients, two invited people, each sees only their own client. A one-time link works once.
- Recovery by e-mail and `reset-authenticator` for the owner: same `sub`, Super Admin again.
- Suspended person: open session ended at once. Disabled account: no new sign-in. Five wrong passwords: the right one waits too.

The steps passed one after another on one running installation, with corrections to the scripts in between. **The final version of the check has not
yet passed in one uninterrupted run from an empty start.** Run it once: `tools/ci/idp_up_check.sh <backend image> <frontend image>`. It needs about 2 GB of
free memory and 10 to 20 minutes, and removes everything it made.

Not tried: a real server, public certificates, a real e-mail service (SMTP with STARTTLS and a password), production rules, the web pages `/sign-in` and
`/invitation` in a browser, sign-in to the console by a person, a restore of the database `keycloak`, an upgrade of Keycloak, load. The
application's own user names, roles and pages were tried through the API and its proxy, not by clicking.

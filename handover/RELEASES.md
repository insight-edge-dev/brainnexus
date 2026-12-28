# Releases on the server

For the **Super Admin** (the owner) and the **operator** (who runs the server). Written on 28 December 2026. Rules: PROPOSED ADR-0082.

After one setup nobody types a command for an update. The server finds a new release by itself and shows it on the page **Releases** (Installation) with what it changes and what was
checked. The Super Admin confirms once. The server makes a backup, installs, watches, and goes back by itself when something is wrong.

| Who | Does what | How often |
|---|---|---|
| Owner | lets the project publish releases (part 1) | once |
| Operator | switches the program on (part 2) | once for each server |
| Super Admin | confirms a release on the page | each release, until the amendment is in force |
| A second person | confirms on the page that exactly this release worked on the test server | each release, on `production` only, until the amendment is in force |
| Operator | looks at the server when the page says so | only when a way back did not work |

Nobody copies a test result, a digest or a file. The build of GitHub signs them, and the server checks the signature.

## 1. Owner: publish releases, once

On GitHub, in the repository: *Settings, Secrets and variables, Actions, Variables*: `BN_RELEASE_IMAGES_ENABLED` = `true`.

From then on each commit on `main` whose checks passed is built, rehearsed on a separate machine and published to the package list of the project. The signature is public and stays for
ever; it names the commit and the digests, nothing about clients. Protect `main`: whoever can write there can make a release.

## 2. Operator: switch it on, once

The server is installed and healthy ([DEPLOYMENT_HANDOVER.md](../DEPLOYMENT_HANDOVER.md), sections 1 to 8).

```bash
sudo docker login ghcr.io          # only while the packages of the project are private: a token that may read packages, nothing else
cd /srv/brain-nexus/release
sudo python3 infra/deploy/host/release_updater.example.py enable --form /root/brain-nexus-setup/server.env --confirm <address of the website>
```

It answers `switched on. Everything else is on the page "Releases"`. The form stays where it is: the program writes the digests of a new release into it. Do not change files in the
release folder by hand; it then refuses.

**Before the switch from staging to production rules:** `sudo brain-nexus-release disable`. After the switch, the same `enable` command again, with the form of production.
The same on the way back to staging. The switch refuses while this is switched on, and `enable` refuses the form of the other kind of server. A standing authorization counts only for
the kind of server it was given on: staging does not open production.

## 3. Super Admin: install a release

1. Open **Releases**. The newest release says **What it changes** and **What is still open**.
2. **Install this release**, read the sentence, **Install it now**. It counts for 24 hours.
3. The page shows each step. The pages can be away for some minutes. At the end it says **Installed**, or **Went back to the release before**.

A release with a missing or failed check has no install button. Nobody can pass that; a newer release can.
On `production` a second person first presses **I checked it on the test server**. Neither of the two worked on the release.

**When a release changes the database** and the server goes back, what people entered during the trial is set aside, not merged. Choose a quiet hour.

## 4. Stop and open again

**Stop all releases now** works at once. A release that has not changed anything yet stops; one that is being installed ends its trial or goes back.
After a stop, a way back or a critical incident nothing starts by itself until a person presses **Open again**. A newer release can still be installed with your own confirmation.

## 5. Releases that start by themselves

They need the proposed amendment of the specification, accepted by the people it names. Until then the page says **A person orders each release**, and there is nothing to switch on.
After that the Super Admin sets the limits on the page once: kinds of change, days and hours, how many in seven days, how long the trial is, and whether the first installation on the
main server is included. No end date is needed. Three separate AI agents must agree on each release. The first installation on the main server and sensitive changes are announced four
hours before. Always with a person: data that cannot be brought back, changes of the release controls, and files no rule knows.

## 6. When a way back did not work

The page says **A person has to look at the server**. The server tries nothing more.

```bash
sudo brain-nexus-release status                      # what it did last, and why
sudo ls /var/lib/brain-nexus/release/logs            # the output of each step
sudo bn ps                                           # what runs
```

Repair it with DEPLOYMENT_HANDOVER.md, sections 9 and 10; the backup from just before is named in `status`. Then press **I looked at the server** on the page. Only when the website cannot
be opened: `sudo brain-nexus-release settled --confirm RUN` (`status` names RUN).

Switch everything off: `sudo brain-nexus-release disable`. The application keeps running.

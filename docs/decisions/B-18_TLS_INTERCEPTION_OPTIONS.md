# B-18 · AVG HTTPS interception: options for developer tooling

Status: **PROPOSED**. The decision belongs to the developer-workstation owner. Date: 2026-12-18. Drafted by an AI agent, so this is not a decision.

**Finding.** On Windows, HTTPS traffic is re-signed by AVG Antivirus with the issuer "AVG Web/Mail Shield Root". Because of this:

- uv rejects the connection by default;
- the winget msstore source fails;
- traffic from WSL2 was **not** intercepted.

Sources: `docs/h0/ENVIRONMENT_INVENTORY.json` → `host.tls_interception`, and `docs/h0/BLOCKERS_REGISTER.csv` row B-18. `docs/tasks/T01_TECHNOLOGY_LOCK.md` step 1 already requires `uv.lock` **with hashes** for this reason. ADR-0014 pins images and packages by digest or hash, and ADR-0015 makes WSL2 the official verification host.

**Local check (2026-12-18).** I ran `uv help` against uv 0.13.17. It exposes the following flags:

- `--system-certs` (`UV_SYSTEM_CERTS`)
- `--tls-ca-store system|bundled` (`UV_TLS_CA_STORE`)

`UV_NATIVE_TLS` is **not listed** in this version. Support for `SSL_CERT_FILE` was not verified. Confirm both against the uv documentation during T01.

## Options

| # | Option | How | Security trade-off |
|---|---|---|---|
| 1 | Exclude package hosts from AVG Web Shield HTTPS scanning | The owner changes the AVG settings for the PyPI, npm, Node, GitHub release and Docker registry hosts. The exact host list is set at T01. | **+** Tools see the publishers' real certificates again, and certificate validation is end-to-end. **−** AVG stops scanning those hosts, which adds little for signed or hashed packages. It also needs an owner change to a system setting, which an agent must not make. |
| 2 | Trust the AVG root explicitly | Use `uv --tls-ca-store system` (or `--system-certs`) for each command. Export the AVG root to PEM for `SSL_CERT_FILE` / `NODE_EXTRA_CA_CERTS` if needed. Git on Windows already uses the Windows store. | **+** Works today with no setting change. **−** Every tool then trusts a local re-signing CA whose key sits on this machine. Upstream certificate validation is delegated to AVG, and how well AVG does that is unknown. A compromise of the AVG proxy would make man-in-the-middle attacks invisible. Setting it globally widens the exposure, so keep it scoped to each command and never put it in repository config. |
| 3 | Do all dependency resolution and installs from WSL (or containers) only | Run `uv lock`, `uv sync --frozen`, `pnpm install --frozen-lockfile` and image pulls inside WSL2 Ubuntu or Docker. | **+** No interception was observed there, it matches ADR-0015 and the Linux production target, and it needs no trust change. **−** Windows-native tooling paths are not exercised. Whether WSL is still free of interception must be re-checked by looking at the certificate issuer after each AVG update. |

**Never use:** `--allow-insecure-host`, `UV_INSECURE_HOST`, `NODE_TLS_REJECT_UNAUTHORIZED=0`, `git -c http.sslVerify=false`, or pip `--trusted-host`.

## Whatever option is chosen: hash-pinned lockfiles

- Commit `uv.lock` (with hashes) and `pnpm-lock.yaml` (with integrity fields), and pin container images by digest (ADR-0014).
- Installs use only `--frozen` / `--frozen-lockfile`.
- Create and refresh lockfiles **in WSL**, where traffic is not intercepted, so that the hashes are taken from an unmodified source. Windows installs then only verify against those hashes.
- Hashes catch tampered artifacts. They do **not** protect a lockfile that was resolved through a compromised channel. That is why the place where the lockfile is generated matters.

## Recommendation

1. Adopt **Option 3** as the default for all dependency resolution and installs, with hash-pinned lockfiles as above.
2. Allow **Option 2** only as a per-command fallback on Windows (`--tls-ca-store system`), and never through global environment variables or repository config.
3. **Option 1** is optional and up to the owner. If the owner chooses it, the owner makes the change and records it, then re-runs the issuer check to confirm.

Human decision: the workstation owner accepts this or chooses otherwise, and records it in `DECISIONS.md`. Status: PENDING. Agents do not change AVG or any system setting.

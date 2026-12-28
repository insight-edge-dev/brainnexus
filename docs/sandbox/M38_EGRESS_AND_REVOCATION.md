# M38 lane I: egress-validating fetcher, sandboxed parser, revocation tombstones

Sandbox, pre-T00. Engineering work only: nothing here is VERIFIED. The independent L06 review is still required, and so
is the "actual private connector test" that QA501-Q08-03 names. Production HOLD; live and paid execution OFF; no
real connector is enabled.

It closes gaps 3 and 6 of `docs/sandbox/RC4_REQUIREMENTS_STATUS_M38.md`.

| Gap | Requirement IDs (wording: `docs/h0/REQUIREMENTS_TRACEABILITY.json`) | Status after lane I |
|---|---|---|
| 3 egress fetcher + sandboxed parser | QA501-Q08-03 (key SSRF_PARSER), T07 | Implemented and tested against mock resolution, a fake transport and a loopback server. **Not live-validated**: no real connector, no real DNS, no TLS endpoint. Real egress is disabled by default. |
| 6 revocation across restore, replay and derived artefacts | QA501-Q07-03 (RESTORE_TOMBSTONE), QA501-Q02-04 (REVOKE_RECALL), QA501-Q07-06 (REVOKE_SCOPE), T088 | Implemented and tested in the throwaway test database. The restore is simulated in-database. No restore drill has been run on a real server. Presenter consent is covered only partially (see the remaining gaps). |

## 1. Egress fetcher (`apps/backend/src/brain_nexus/connectors/egress.py`)

Connectors must fetch external content through `EgressFetcher.fetch(connector_id, url, brand_id=, correlation_id=)`
and no other path. For each hop, the checks run in the order below, and the first failure wins. Every attempt
produces one `FetchRecord`, whether it is allowed or refused.

1. **Enablement.** `BN_CONNECTOR_EGRESS_ENABLED` must be `1`. The default is OFF.
2. **Kill switch.** `db_kill_switch(db)` stops egress on either of two `kill_switches` rows: global `*`, or provider
   `connector:<id>`. If the table cannot be read, the kill switch fails closed and egress stays stopped.
3. **Policy.** The connector must have a policy with at least one host. Policies come from
   `apps/backend/config/connector_egress.json`, or from `BN_CONNECTOR_EGRESS_CONFIG`. The shipped file contains no
   connectors, so every connector is denied by default. A host can be allowed for a whole connector (`hosts`) or for
   one brand only (`brand_hosts`). Allowlist entries must be DNS names: IP addresses and numeric forms are rejected
   when the config loads.
4. **URL.**
   - `https` only. `http` is accepted only in the explicit `loopback_test_mode`.
   - Userinfo (`user:pw@`) is refused.
   - Only port 443 is accepted.
   - The URL is capped at 2048 characters, and whitespace or control characters are refused.
5. **Host.**
   - IP literals are refused, including IPv6 and IPv4-mapped forms.
   - Any host whose last label is numeric is refused. This covers decimal `2130706433`, octal `0177.0.0.1`, hex
     `0x7f.0.0.1` and `0x7f000001`, and short forms such as `127.1`.
   - Only ASCII LDH names are accepted, so IDNs must arrive as punycode.
   - The host must be on the allowlist for that connector or brand.
6. **Per-host rate limit.** A sliding window per `connector|host`, with an injectable clock.
7. **DNS.**
   - The injected resolver (`system_resolver` in real use) is called exactly once per hop.
   - Every returned address must pass `address_problem`. A mixed answer is refused, because it signals rebinding or
     poisoning.
   - The following are refused: loopback, private, link-local, multicast, unspecified, reserved, CGNAT
     (100.64/10), documentation and benchmark ranges, scoped (`%zone`) addresses, and the cloud metadata addresses
     169.254.169.254, fd00:ec2::254, 100.100.100.200 and 169.254.170.2.
   - IPv6 addresses that embed IPv4 are checked against the embedded IPv4 address. This covers IPv4-mapped,
     IPv4-compatible, NAT64 64:ff9b::/96, 6to4 and Teredo.
8. **Connection.** The transport connects to the exact validated IP. The hostname is used only for TLS SNI,
   certificate verification and the `Host` header. Because the transport never resolves the name, there is no DNS
   rebinding window between the check and the connect.
9. **Request.**
   - GET only.
   - `Accept-Encoding: identity`, `Connection: close`, and no cookies.
   - Connect, read and total deadlines apply. A watchdog thread shuts the socket down when the total deadline passes,
     which also bounds a server that sends its headers or body one byte at a time (slowloris).
10. **Response.**
    - Redirects are off by default (`max_redirects = 0`, hard maximum 5). When a connector allows redirects, every
      `Location` is checked again from step 4, with a fresh resolution.
    - Bodies are capped: the declared `Content-Length` is checked first, then the streamed byte count.
    - Any `Content-Encoding` other than identity is refused, which prevents decompression bombs.
    - The content type must be on the connector's allowlist.
    - The status must be 200.

`FetchRecord` contains the correlation id, connector, brand, host, path (with the query string dropped), pinned IP,
hops, outcome, code, status, bytes, content type, duration, and whether the transport was synthetic. It never contains
credentials, query strings or bodies.

**Test isolation.** Under pytest, or when `BN_ENV=test`, the real `SocketTransport` is refused with
`REAL_TRANSPORT_IN_TEST`. The only exception is `loopback_test_mode=True` with an injected resolver, and that mode
only ever connects to `127.0.0.1`. The tests use a fake transport, and an in-process slow server bound to
127.0.0.1.

## 2. Sandboxed parser (`apps/backend/src/brain_nexus/connectors/safe_parse.py`)

**Isolation.** `parse(bytes, content_type, charset)` runs the parse in a child process with these properties:

- The child is started as `sys.executable -I -S` with an empty environment. On Windows only `SYSTEMROOT` is passed,
  because Python needs it to start.
- The module is loaded from its file path. At module level it imports only the standard library.
- A wall-clock timeout kills the child (`PARSE_TIMEOUT`).
- On POSIX, the child also gets `RLIMIT_AS`, `RLIMIT_CPU` and `RLIMIT_NOFILE`.
- A child that crashes (`PARSER_CRASHED`) or exceeds a limit cannot take the backend down.
- `isolation="inline"` applies the same bounds without the process boundary. It exists for unit tests.

**Bounds per format:**

- **JSON.** Nesting depth is pre-scanned on the decoded text before `json.loads` runs, so deep input fails cleanly
  instead of hitting recursion limits. The parser also enforces a node cap, refuses NaN and Infinity, and refuses
  duplicate keys. Python's integer-digit limit applies.
- **XML.** Expat refuses any DOCTYPE, which rules out billion laughs, XXE and parameter-entity XXE. Entity and
  notation declarations are refused, external entity references are refused, and parameter-entity parsing is off.
  Depth and node caps apply.
- **HTML.** The stdlib `HTMLParser` is used.
  - The contents of `script`, `style`, `template`, `iframe`, `object`, `embed`, `svg`, `math`, `noscript` and
    `head` are dropped. The title is kept.
  - Event attributes are ignored.
  - Only `http(s)` links are recorded, as strings, and they are never fetched.
  - Depth, node and text caps apply.
- **Text.** Decoded with an allowlisted charset. An unknown charset falls back to UTF-8 with replacement. Control
  characters are stripped.

**Flags.** Zero-width and bidi control characters are flagged as `hidden_unicode` and removed from the text.
Prompt-injection markers are flagged with the existing detector, `agents.central_brain.intent.INJECTION_MARKERS`.

**Destination: quarantine only.** `quarantine_document` calls `MemoryIntelligence.ingest(trusted=False,
origin="system", source_kind="import")`. The `trusted=False` value is fixed: no argument can make fetched content
trusted. The chunk is stored with trust `quarantined`, so it is never a retrieval candidate and never knowledge. It is
tagged `external`, `quarantined` and `connector_<id>`, plus `injection_flagged` and `hidden_unicode` when those flags
fire. `fetch_and_quarantine` chains fetch, parse and quarantine into one call.

## 3. Revocation tombstones (`apps/backend/src/brain_nexus/memory/revocation.py`, migration `0030_revocation_propagation`)

**Tables.** Migration 0030 adds three tables. All three use FORCE RLS with the tenant + brand predicate (the same as
`memory_items`), grant the app role SELECT and INSERT only, and have `forbid_mutation` triggers that refuse UPDATE,
DELETE and TRUNCATE.

- **`revocation_tombstones`.** One row per revocation event.
  - The row stores the subject id **and** its content hash: the normalized hash for chunks, the content hash for
    brand-memory items, and the asset hash for approvals.
  - `generation` versions repeated revocations of the same subject.
  - The reason is stored only as a digest (`reason_sha256`). No content is stored.
  - `revoked_by_ref` names the artefact that performed the revocation, for example the W26 run. The sweep never holds
    that artefact.
- **`revocation_reinstatements`.** At most one per tombstone. A DB CHECK requires a human reviewer. The reviewer must
  not be the revoker, must hold `brand_editor`, and must not be an agent. Approval tombstones can never be reinstated:
  a revoked approval needs a fresh approval.
- **`derived_artifact_holds`.** One row per artefact that was built from a tombstoned subject. A hold is active for as
  long as its tombstone is active.

**Which revocation paths write a tombstone.** Each path writes it in the same transaction as its own effect:

| Path | Kind | Hook |
|---|---|---|
| `MemoryIntelligence.revoke` | `memory_chunk` (chunk id + normalized hash) | `memory/intelligence.py` |
| `BrandMemory.retract_knowledge` (W26 and editor) | `memory_item` (item id + content hash) | `memory/brand_memory.py` (a second transaction after the retraction version) |
| `PolicyStore.apply` (W26 approval REVOKED) | `approval` (approval id) | `core/policy.py` |
| `revoke_presenter_consent` | `presenter_consent` (avatar id, per brand) | new function |

**Checks that hold everywhere:**

- **Retrieval.** `intelligence._LIVE` gains `chunk_not_tombstoned`, and so do `duplicates` and
  `retrieval.similar_content`. `BrandMemory.knowledge` gains `item_not_tombstoned`. These predicates match the
  subject id *or* the content hash. A row that was re-inserted (by a restore or a replay) or re-ingested with the
  same hash therefore stays excluded, even when its own `memory_revocations` row or retraction version is missing.
- **Re-ingestion.** `MemoryIntelligence.ingest` stores nothing for a piece whose normalized hash has an active
  tombstone, and reports it in `IngestResult.tombstoned`. `BrandMemory.add_knowledge` raises `TombstoneRefused` for
  retracted content. Both stay that way until an independent human calls `revocation.reinstate`. After
  reinstatement, new ingestion is live again, but the original subject's own revocation stays in place.
- **Replay.**
  - Revocation is idempotent: a replayed revoke writes no second tombstone.
  - A replayed ingest stays refused.
  - A replayed approval decision on a revoked approval gets 409 `APPROVAL_REVOKED`. The existing check covers this,
    and the new tombstone check covers it after a restore.
  - The W26 `policy_id` idempotency is unchanged.
- **Approvals.** `revocation.approval_block` is called from the sandbox approval decision (`sandbox/service.py`,
  which returns 409 `APPROVAL_REVOKED` or `DERIVED_FROM_REVOKED`) and from the publish gate (`publishing/gate.py`,
  which returns HOLD `APPROVAL_REVOKED` or `DERIVED_FROM_REVOKED`). Both checks use the tombstone, so a restored
  `GO` row is still blocked.

**Ledger.** `TombstoneLedger` (`BN_TOMBSTONE_LEDGER_PATH`) is an append-only JSONL file, chained with HMAC-SHA256. It
uses the audit key (`BN_PROTO_AUDIT_HMAC_KEY` / `BN_PROTO_AUDIT_KEY_ID`). It records ids, hashes and digests only.

- It **must live outside the database backup set**: a separate volume, retention and failure domain. A database
  restore cannot roll it back.
- Entries are written after commit (`publish`).
- `sync_ledger` appends any database tombstones or reinstatements the ledger lacks. Run it before each backup. It
  closes the crash window between a commit and the ledger write.

**Restore.**

- `reconcile_after_restore(db, settings, ledger)` runs from `scripts/deploy_db.py post-restore --confirm-restored`,
  after FM-7 session revocation and before traffic is routed. It works as follows:
  - It verifies the chain. A tampered, reordered or forged ledger raises `LedgerError`, and post-restore exits 2
    (fail closed).
  - It re-inserts every missing tombstone and reinstatement with its original id (`restored_from_ledger = true`).
  - It re-creates each subject's own effect: the `memory_revocations` row, and `approvals.decision = 'REVOKED'`.
  - It re-runs the sweep and audits one `revocation.reconciled_after_restore` event per scope.
- `scripts/restore_verify.py --tombstone-ledger FILE` verifies the ledger and lists `tombstones_to_reapply` for the
  restored copy.

## 4. Derived artefacts (holds)

`sweep_conn(conn, tenant, brand, tombstones)` is deterministic and idempotent. It runs automatically on each
revocation (for the new tombstone) and on every reconcile.

**What it scans.** The recorded provenance of:

- `brain_executions`: objective, normalized, context, plan, steps, result, failure. This covers Central Brain runs,
  production runs, content packages, stage outputs, presenter scripts and cached contexts.
- `context_handoffs`: passport, record, receipt, feedback, and the `approval_id` column.
- `media_assets`: provenance.
- `memory_embeddings`: for revoked chunks and for copies with the same hash.

**How it matches.** It uses `references()`: whole string leaves, embedded UUIDs (`mem:<uuid>`, `brain:<uuid>:…`,
`memory_chunk:<uuid>#sha256=…`), embedded 64-hex hashes, and `:`/`#`/`=` tokens. These are compared against the
tombstone's subject id, and also against its content hash for chunks and items. Approval tombstones match on the
approval id only: the asset itself is not revoked, its approval is.

**Propagation.** Approvals and handoffs of a held execution are held too (`via = propagated`).

**Never held:** the artefact named in `revoked_by_ref`, and W26 runs. Both record the revocation; they are not built
from the subject.

**Enforcement.** `assert_reusable` is the check to call before reusing a package or context in a new run. Approval
decisions and the publish gate already call `approval_block`.

## 5. Tests (throwaway Postgres; `./dev.sh test backend`)

- **`tests/test_m38i_egress.py` (65 tests):**
  - defaults: disabled by default, the shipped config allows nothing, the real transport is refused in tests
  - kill switch, from the DB
  - 22 URL and host cases, covering scheme, IP literals, decimal/octal/hex/short forms, userinfo, port and IDN
  - 21 resolved-address cases, covering private, loopback, metadata, IPv4-mapped, NAT64, 6to4, CGNAT, multicast and
    scoped addresses
  - mixed DNS answers
  - a rebinding resolver: public first, then private
  - redirects to the metadata IP, to another host, a downgrade to http, rebinding on a redirect hop, and a redirect
    loop
  - size bombs (streamed and declared), gzip, a disallowed content type, a non-200 status
  - the rate limit
  - slowloris on the body and on the headers against a real loopback socket
  - the loopback byte cap
  - billion laughs, XXE and parameter-entity XXE
  - deep XML and JSON, the node cap, NaN, duplicate keys, huge integers
  - HTML scripts and iframes dropped, links recorded, injection markers and hidden unicode flagged
  - the parse timeout
  - end to end into the quarantine (never a retrieval candidate)
- **`tests/test_m38i_revocation.py` (17 tests):**
  - retrieval exclusion and ledger content (no reason text, no content)
  - replayed revoke and replayed or variant re-ingest
  - independent reinstatement (the revoker, a non-human and a non-editor are refused)
  - restore predating the revocation, resolved by reconcile (with idempotency checked)
  - partial restore: the tombstone still wins
  - a revoked approval through a simulated restore and the gate's approval check
  - a tampered, reordered or forged ledger
  - `sync_ledger` after a crash
  - retracted knowledge through partial and full restore, plus refusal to re-add it
  - a derived package and its approval held, with the approval API returning 409 `DERIVED_FROM_REVOKED`
  - a package built on a revoked approval is held, while the revoking run is not
  - a presenter consent revocation holds the scripts that use the avatar
  - `references()`
  - tenant and brand isolation of tombstones and holds (reads, cross-tenant writes refused)
  - append-only enforcement for the app role
  - the restore_verify ledger check
  - deploy_db post-restore: reconciles, and exits 2 on a bad ledger

## 6. Limits and remaining gaps (honest)

**Egress:**

- **Real transport not exercised.** The HTTPS `SocketTransport` path (TLS, SNI, certificate verification) has no
  test against a real TLS endpoint. The tests use a fake transport, or plain http on loopback. The private connector
  test that QA501-Q08-03 requires before native access is still **missing**, and it is externally blocked: there is no
  connector entitlement or account.
- **No connector uses the fetcher yet.** No real connector exists (`source_connectors.DisabledRealSourceAdapter`
  still refuses construction). Wiring a connector to `fetch_and_quarantine` comes after owner and L00 approval of
  an allowlist entry.
- **Weaker isolation on Windows.** The parser child has no rlimits on Windows, so only the timeout and the
  input/output caps bound it. There is no seccomp or network namespace on any OS: the parser code does no I/O, but
  the child process could reach the network if the parser code were ever compromised. Running the parser in a
  container with no network is proposed for a deployment.
- **Rate limits are per process.** They are not shared across workers.
- **`FetchRecord` is not persisted.** Records go to logging and to the injected recorder, not to an audit table. A
  persisted audit of egress is still to be added when a real connector lands.
- **No promotion path.** Nothing moves a document from quarantine to trusted knowledge. Promotion would need a human
  review path, which does not exist yet.

**Revocation:**

- **Ledger durability.** The ledger is single-writer per file, and the sandbox has no ledger volume
  (`BN_TOMBSTONE_LEDGER_PATH` is not set by `dev.sh` or by the compose files, which lane H owns). Until it is set,
  only the database tombstones exist. They protect against replay and re-ingestion, but not against a full restore
  that predates the revocation. A deployment must set the path to storage outside the backup set and run
  `sync_ledger` before each backup.
- **Crash window.** A revocation committed after the last `sync_ledger`, followed by a crash before the ledger write
  and then the loss of the database, is lost. The window is one revocation write.
- **Retraction is not atomic.** `BrandMemory.retract_knowledge` writes its tombstone in a second transaction after
  the retraction version. If that second write fails, the item is still excluded normally, because the retraction
  version supersedes it.
- **Presenter consent: no submission-time check yet.** `revoke_presenter_consent` and `presenter_consent_revoked`
  exist, but the file-based consent check (`media/video_tasks.consent_problem`) and the presenter orchestration
  (`media/render/presenter_orchestration.py`, lane B/F) do not call them yet. That is a one-line hook for those lanes.
  Until it lands, a revoked avatar is blocked only through held artefacts.
- **Reuse is not checked inside production runs.** The production-run engine (`agents/central_brain/production_b9c.py`,
  lanes C/F) does not call `assert_reusable` before reusing earlier stage outputs. Approval and publish are blocked,
  but a new run could still copy text out of a held package. Suggested hook: call
  `revocation.assert_reusable(conn, brand, "brain_execution", <source run id>)` wherever a run reuses another run's
  outputs.
- **Sweep cost.** The sweep is a LIKE prefilter followed by a Python scan, paged at 500 rows. That is fine at sandbox
  volume. Real volume needs a provenance index (for example a `derived_from` table written at build time).
- **Reasons are digests only.** Tombstone reasons are stored as digests. The human-readable reason stays in the
  HMAC-chained audit log and in `memory_revocations`.
- **Rejected chunk reviews are not tombstoned.** A REJECTED chunk review (`memory_chunk_reviews`) is not a
  revocation and gets no tombstone. A restore that predates a rejection could therefore make the chunk a PENDING
  candidate again. It would still be UNVERIFIED and never `claim_support`.

## 7. Operations

```bash
# deployed (staging/production, HOLD): after restoring a backup, before routing traffic
BN_TOMBSTONE_LEDGER_PATH=/srv/bn-ledger/tombstones.jsonl \
  python apps/backend/scripts/deploy_db.py post-restore --confirm-restored   # exit 2 = ledger invalid: do not serve
# restore drill: report tombstones the backup lacks
python apps/backend/scripts/restore_verify.py --backup DIR --tombstone-ledger /srv/bn-ledger/tombstones.jsonl --json
```

**Rollback.** Revert the lane I commits and run `alembic downgrade 0029_platform_directory`. That drops the three
tables, so the tombstone rows are lost, but the ledger file survives.

## 8. Feeds of current news and dates (Mission 46, connector `research_feed`)

A source of the Intelligence Hub with the collector `rss` reads RSS, Atom or a calendar file (iCalendar). It is off as shipped. A feed is read
only when all of this holds, asked again at every read:

1. `BN_CONNECTOR_EGRESS_ENABLED=1` for the API and the worker.
2. The connector record `research_feed` ("read"): one administrator of the platform records it, another one approves it (Guardian, Connectors).
3. The host stands in `connector_egress.json` for this brand. No publisher is preset:
   `{"connectors": {"research_feed": {"brand_hosts": {"<brand_id>": ["news.example.org"]}, "max_redirects": 2, "content_types":
   ["application/rss+xml", "application/atom+xml", "application/xml", "text/xml", "text/calendar"]}}}`
4. A second person of the client approved exactly this address (Intelligence Hub, Sources). Another address needs a new approval.

Entries are kept as research items: untrusted, with address, time of publication and of reading, and an end. An entry without a time, title or
address is left out and counted in the run. AI reads them only after a person answered "May AI read it?" for the source.

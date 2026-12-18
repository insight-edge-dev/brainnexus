# ADR-0018 · Evidence and release signing (B-24)

| Field | Value |
|---|---|
| Status | **PROPOSED**. Awaiting L00 + L06 decision and a named independent reviewer (PENDING). |
| Blocker | B-24 (`docs/h0/BLOCKERS_REGISTER.csv`) |
| Related | ADR-0017 (spend_limit claim is a signed gate artifact), batch D open question 5 (signing) and 15 (clock tolerance) |
| Tasks touched | T00 (H0), T14, T19, T47, T49, T50, T51; reference gates PKG-05, COV-03, G4 |
| Date | 2026-12-18 (draft) |

## 1. Context (quoted evidence)

Precedence: `reference/current_handoff` > RC4 overlay > RC3 tree > V501.

- **Current handoff**: `reference/current_handoff/RC4_CURRENT_HANDOFF_STATUS.json`
  - `verification.digital_signature_present_or_verified: false`
  - Gate G4 `PASS_ENGINEERING_INTEGRITY`: "revision 22 download hash and owner exact-digest approval; no digital signature assertion"
  - Bundle: "not a new runtime release or new owner-signed outer digest"
- **RC4 overlay**:
  - `requirements/RC4_GATE_STATUS.json`, PKG-05 (P1, HOLD): "Unsigned new candidate; historical original detached signature not present." Closure: "Verify exact ZIP using trusted separately distributed digest; authorized signature if provenance required; verify original signed release separately."
  - COV-03 (P0, HOLD): "A44 role label used for both owner and reviewer; separate named actors not established." Closure: "Distinct authenticated maker, peer verifier, second L06 reviewer and human approver; self-review denial." Reference: R13-02.
  - `RC4_CLOSEOUT.md` G4: "A self-generated checksum is not a signature."
- **RC3 tree**: `TEAM_REQUIREMENTS_TREE_RC3.json`
  - Every query leaf has `evidenceRequired` = {`source: PRIVATE_ACTUAL`, `signedH0Assignment`, `exactScope`, `releaseSha`, `testCommandArgv`, `artifactPathAndSha256`, `namedDistinctVerifier`, `observedAtUTC`, `syntheticEvidence: "REFERENCE_ONLY_NEVER_AUTHORIZES_PRODUCTION"`}.
  - QA501-Q01-03 (T19): "stale signed stage or synthetic artifact cannot pass."
  - QA501-Q01-04 (T47): "Independent actual named verifier distinct from maker/builder and human GO… Verify role separation, chronology, invalid signature, missing or revoked approval denial."
  - QA501-Q01-05 (T50): "Named human release owner or authorized backup gives exact fresh GO; agents and reviewer cannot substitute."
  - QA501-Q09-03: "Task implementer, actual independent verifier, human release owner are distinct… same-person/relabelled… deny."
  - QA501-Q09-07 (T51): "simulated evidence never certifies."
  - `executionTasks` T19, T47 and T51 each require a "Signed … claim" (`staging_readiness`, `staging_gate` and `canary_receipt`). T50 requires a "Signed staging human_release_approval claim includes exact candidate asset hash, platform, rollback, spend-limit reference, human approval reference, authorized approver, GO and expiry."
  - `contracts[K24].acceptance` / R28-01: "No live label on mock; signed go/no-go and eligible scoped rollout."
- **V501 baseline**: `…/V501_LOCKED_BASELINE/`
  - `runtime/execution_readiness.py` docstring: "Trust requires a privately provisioned HMAC key and authenticated review/evidence ingestion upstream. Never package the private evidence index, key, artifact directory or approval records."
  - In the same file, `signature()` is `hmac.new(key, canonical(record minus 'signature'), sha256)`, compared with `hmac.compare_digest`. The key is rejected if `len(key)<32`.
  - `runtime/query_acceptance_v501.py`: the same HMAC scheme; "Never use synthetic results in this validator for real certification"; requires `source == "PRIVATE_ACTUAL"`; always returns `production_authorized: False`.
  - `RELEASE_VERIFICATION_V501.md` describes the release check: detached `.sig` checked with `openssl pkeyutl -verify -pubin -inkey V501_RELEASE_PUBLIC_KEY.pem -rawin …`. Its rules: "Use trusted out-of-band key fingerprint from release owner, not only same origin… A signature is origin evidence only if key pin independently trusted… Release-specific key, not production credential; no private signing material public."
  - `V501_RELEASE_PUBLIC_KEY.pem` is an Ed25519 SubjectPublicKeyInfo (batch D). No `.sig` is present.
  - Batch D (`test_heal_v45.py` etc.): "verifier credential cannot sign release".
- **Problem.** HMAC is symmetric: every holder of the key can produce a valid signature for any actor. HMAC therefore proves that a record is intact and that it came from a key holder. It does **not** prove *which* maker, verifier or human signed it. COV-03, QA501-Q09-03 and QA501-Q01-05 all depend on distinct, attributable actors.

## 2. Options

| # | Option | Integrity | Attribution / non-repudiation | Fit with reference | Key burden |
|---|---|---|---|---|---|
| S1 | **HMAC-SHA256 only** (reference as-is) | Yes | **No.** A shared key lets any verifier forge a maker's or a human's GO. | Exact | One vault secret per environment |
| S2 | **Ed25519 detached only**, for all evidence | Yes | Yes, per signer key | Diverges: reference validators and tests are HMAC-based | One key per signer, plus a public-key registry |
| S3 | **Hybrid** (recommended): HMAC for the internal evidence store; Ed25519 detached for gate claims, H0 and release artifacts | Yes | Yes, where it matters (T19/T47/T50/T51, H0, release) | HMAC record path preserved; asymmetric layer is additive | One HMAC key per environment, plus Ed25519 keys for named gate actors and one release key |

## 3. Decision (recommended: S3)

### 3.1 What gets which signature
| Artifact | HMAC (service) | Ed25519 (personal/role key, detached) |
|---|---|---|
| Evidence-store records (`task_id, stage, release_sha, scope, owner_ref, reviewer_ref, observed_at, status, artifact_path, sha256`), plus meter/ledger audit rows | **Required**: canonical JSON as in the reference `canonical()` | — |
| H0 assignment record (`QUERY_H0_ASSIGNMENTS`) | Required | **Required**: release human |
| Query acceptance manifest (`QUERY_ACCEPTANCE_MANIFEST`, phases BEFORE_T47…FULL) | Required | **Required**: named distinct verifier |
| T19 `staging_readiness` / T47 `staging_gate` | Required | **Required**: maker key (T19); second independent L06 reviewer key (T47) |
| T50 `human_release_approval` (GO/HOLD) | Required | **Required**: named human approver key from `human_approvers`; no service, agent or reviewer key is accepted |
| T51 `canary_receipt` | Required | **Required**: independent receipt verifier |
| `spend_limit` claim (ADR-0017) | Required | **Required**: `billing_approver` |
| Release ZIP / SBOM / lockfile digests (PKG-05, T01) | — | **Required**: release-specific key, with a fingerprint pinned out of band |

The Ed25519 signature is computed over the same canonical JSON bytes that the HMAC covers (RFC 8785-style sorted keys, `allow_nan=False`). The signed payload must also include `signer_key_id`, `environment`, `release_sha` and `expires_at`, so that a signature cannot be replayed across environments or releases.

### 3.2 Key custody (no secrets in git)
- **HMAC keys**: at least 32 bytes (reference check), one per environment (dev / ci / staging / production). The application holds only a vault reference (`vault://nexus/<env>/evidence-hmac`); config and git never contain the key. Rotation keeps `key_id` in each record, and old keys stay verify-only.
- **Ed25519 signer keys**: the private key never leaves the signer's custody. The custody medium (hardware token, OS keystore or KMS) is a human decision (§6). The repository holds **public keys and fingerprints only**, in a registry `config/trust/signers.json` with fields `{key_id, role_ref, lane, valid_from, valid_until, revoked_at}`. `role_ref` is an opaque H0 reference, never a personal name (RC3 tree `teamQueryTree.queries[*].raci.actualNamedOwners`: "never publish names or identity values").
- **Release key**: release-specific, not a production credential (`RELEASE_VERIFICATION_V501.md`). The fingerprint is distributed through a separate trusted channel. The current handoff relies on owner exact-digest approval, and that remains valid for G4 until a key exists.
- **Separation**:
  - A verifier key cannot sign a release.
  - A maker key cannot sign the T47 or T50 claim for its own artifact.
  - The service HMAC key cannot satisfy any Ed25519-required slot.
  - All three rules are checked against the H0 assignment (COV-03, R13-02).

### 3.3 Synthetic evidence rejection (fail closed)
A gate validator rejects a record before checking its signature if any of the following is true:
- `synthetic: true` appears anywhere.
- `source != "PRIVATE_ACTUAL"`.
- `environment ∉ {staging, production}` for gate stages.
- It is signed by a key whose registry entry is `environment: test`.
- The HMAC key fingerprint matches a denylisted fixture key. This includes the reference fixture key quoted in batch D.

Test and CI trust stores are separate files, and the staging/production validator refuses to load them. Mock receipts from ADR-0017 carry `synthetic: true` and therefore can never satisfy T19–T51.

### 3.4 What T47 and T50 need from this ADR
- **T47**: one `staging_gate` manifest per task, Ed25519-signed by the second independent L06 reviewer. It binds the exact T19 asset hash, platform and rollback_ref. Its `observed_at` is strictly after T19 and after every prerequisite. Each artifact digest is distinct and never reused across tasks or roles. An invalid or revoked signature, a self-review, or an open incident results in HOLD (QA501-Q01-04, QA501-Q09-05).
- **T50**: `human_release_approval` is Ed25519-signed by a key mapped to a principal in `human_approvers` in the signed H0. It is distinct from the T47 reviewer and from the maker. It binds asset_hash, platform, rollback_ref, approval_ref, `spend_limit_ref` (ADR-0017), `expires_at` and `decision: GO`, and it carries a stage of `staging`. An expired, unused or revoked approval results in HOLD (QA501-Q01-05, QA501-Q09-06).
- **T51**: a production `canary_receipt` signed by an independent verifier, with a receipt time strictly after T50 and before T50 expiry.
- **Chronology clock**: the server UTC time from one trusted source (millisecond resolution) is written into the signed payload. The tolerance rule stays open (batch D Q15; see §6).

## 4. Enforcement points
1. Evidence ingestion API: verify the HMAC, then the Ed25519 signature (where §3.1 requires it), then the registry (key valid at `observed_at` and not revoked), then the role/H0 binding, then the synthetic checks. Any failure rejects the record, and the rejection itself is audited.
2. Release-gate evaluator (T19→T47→T50→T51): a port of the reference `execution_readiness` and `query_acceptance_v501` semantics, with an asymmetric-signature check added for each gate slot.
3. CI: `verify-release` job checks the ZIP/SBOM detached signature against the pinned fingerprint. Without a signature, the job reports `UNSIGNED_HOLD` and never claims PASS (G4/PKG-05).
4. Trust-registry change: only through a PR reviewed by L00 and L06 (shared contract rule in AGENTS.md).

## 5. Tests required
- Bad, missing or truncated HMAC → reject. Bad Ed25519 signature → reject. Valid HMAC with a missing Ed25519 signature on a gate slot → reject.
- A T50 claim signed by the reviewer, the maker, an agent or service key, or a non-listed human → reject (QA501-Q01-05, COV-03).
- A key that is revoked, expired before `observed_at`, or of the wrong environment → reject. Changing `release_sha`, `environment` or `scope` after signing → reject.
- `synthetic: true`, `source: SYNTHETIC`, the fixture HMAC key, or a test-store key at a gate → reject. A mock receipt from ADR-0017 → reject.
- Chronology: delta 0 or −1 between gates → reject (reference strict rule). A T51 receipt after T50 expiry → HOLD.
- Artifact digest reused across tasks or roles → reject. A symlinked or traversal path → reject.
- Verifier key used to sign a release artifact → reject.
- Release verification: a tampered ZIP fails. An unsigned ZIP reports `UNSIGNED_HOLD`. A fingerprint mismatch fails.

## 6. Human decisions needed (all PENDING)
1. **L00 + L06**: choose S1, S2 or S3. This ADR recommends S3. With S1, record explicitly that COV-03 attribution is backed only by process and audit, not by cryptography.
2. **Owner / release owner**: whether RC4-derived and future internal releases must carry an Ed25519 detached signature (PKG-05: "authorized signature if provenance required"). If yes, who holds the release key, and over which channel the fingerprint is pinned.
3. **L00**: the custody medium for personal signer keys (hardware token, OS keystore or KMS) and the vault product for HMAC keys. Both need a requirement-tied dependency justification (e.g. the `cryptography` package for Ed25519, pinned per ADR-0014).
4. **L06**: the clock source and tolerance for strict chronology (batch D Q15).
5. **H0**: the actual `role_ref` → key_id bindings for the maker, peer verifier, second L06 reviewer, human approver and backup approver (COV-03). Until these exist, T19–T51 stay HOLD.

## 7. Consequences and rollback
- Gate evidence remains HOLD until the H0 key bindings exist. That is consistent with the current PRIVATE-H0 HOLD.
- Rollback: the Ed25519 layer is additive. Removing it returns the system to S1, and the HMAC record path is unchanged.

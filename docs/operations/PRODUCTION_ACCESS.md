# Production access and release controls

T13 (QA501-Q05-03), with T24 recovery and T42 isolation dependencies. Production HOLD.
This branch prepares review. It does not change the release reference or task status.

## Trust boundary

The deployment Compose file supplies BN_ENV to the frontend. Deployed modes deny anonymous
sandbox requests, ignore all configured developer principals, hide demo files and require
a matching origin on unsafe session requests. Unset mode remains compatible with local
development. Use the supplied deployment manifest, explicitly set production and verify
that developer credentials are absent. Keep the server-only backend hostname allowlisted.
Require the backend's own session validation, membership checks and client-viewer policy.
The frontend guard does not verify identity by itself.

Before ingress, validate the approved issuer, exact callback and logout paths, role mapping,
privileged MFA and origin against the actual host. Check revocation, same-tenant brand
boundaries, cross-tenant denial and approved-only client views. Verify the signed-out UI
cannot display sensitive material. Do not publish the developer proxy. Preserve the existing
database and state. Never run destructive initialization or point the deployment template
at new volumes as a shortcut for the in-place transition.

## Release lock

The production readiness workflow is manual and only accepts a current main SHA with a
successful push run of all five CI jobs. It checks for independent backup-readiness and
rollback-readiness GitHub checks from a trusted app on that SHA within 24 hours. No such
app is assumed. Configure the repository variable PRODUCTION_RECOVERY_APP_ID only after
reviewing the attestation source. A missing app or missing checks must block the workflow.
No SSH credentials are read. The production job is disabled and has no deployment command.

Before implementing the deploy step, require a protected production environment, named
independent reviewers, no self-review, no bypass and main-only deployment. Recheck the
SHA and evidence after approval. Require restored backup evidence, immutable image digests,
a compatible schema and a rehearsed rollback plan. Check readiness, sign-in, role denial,
brand isolation, approvals, worker health and disabled publishing before routing traffic.
Stop ingress on failure. Roll back only to approved compatible digests. If no previous
production release exists, keep maintenance mode and protected data in place. Reverting
these frontend guards requires closing ingress first.

The single existing host conflicts with the frozen T13 multi-host topology. A formally
reviewed disposition and T19, T47, T50 and applicable T51 evidence remain outstanding.
Do not provision hosts or treat local or synthetic tests as release approval.

## Local engineering evidence

The backend suite passed 2,305 tests using disposable test dependencies through dev.sh.
The updated branch passed frontend type checking, lint, build and 268 offline tests.
A connected run against the older local service reported 72 passes and 20 failures including missing routes.
The freshly built branch against the existing local sandbox passed 94 connected checks
with one skipped. Login was unavailable. Both deployment templates passed Compose validation
including missing-variable rejection. No trusted certificate, external identity test,
off-host recovery, GitHub workflow run or independent human verification is claimed.

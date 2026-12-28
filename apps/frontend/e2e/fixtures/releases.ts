/** Mission 47 (PROPOSED ADR-0082): answers of GET release-center. Invented people and releases. */
import type { ReleaseCandidateOut, ReleaseCenterOut, ReleaseRunOut } from "../../src/contracts/generated";

const T = "2026-12-28T10:00:00.000Z";
export const NEW = "b".repeat(40);
export const NOW = "a".repeat(40);

export const candidate = (over: Partial<ReleaseCandidateOut> = {}): ReleaseCandidateOut => ({
  candidate_id: "6f1c1c1e-0000-4000-8000-000000000001", commit: NEW, from_commit: NOW, at: T, valid_until: "2027-01-27T10:00:00.000Z",
  kinds: [{ id: "database", title: "Database", sensitive: true, files: ["apps/backend/migrations/versions/9999_example.py"] }], state: "held",
  conditions: [
    { id: "origin", group: "origin", title: "Built by our own build", state: "ok", text: "The build of GitHub" },
    { id: "secrets", group: "checks", title: "No secret in the code", state: "ok", text: "1 job" },
    { id: "order", group: "permission", title: "A person ordered it", state: "person", text: "Nobody has ordered this release." },
  ],
  images: { "brain-nexus-backend": `sha256:${"c".repeat(64)}` }, package_sha256: "d".repeat(64), origin: "The build of GitHub", events: [], may_install: true, may_check: false, may_refuse: true, ...over,
});

export const run = (over: Partial<ReleaseRunOut> = {}): ReleaseRunOut => ({
  run_id: "6f1c1c1e-0000-4000-8000-000000000002", commit: NEW, from_commit: NOW, at: T, first_production: false, state: "running", allowed_by: "Olga Owner", ordered: true, trust: "github", real: true,
  events: [{ text: "The programs were fetched and compared", at: T, detail: "" }, { text: "A backup was made, opened and compared", at: T, detail: "" }], ...over,
});

export const releases = (over: Partial<ReleaseCenterOut> = {}): ReleaseCenterOut => ({
  server: true, environment: "staging", accepted: false, needs_people: "A person orders each release here.", state: "people", why: [], policy: null, stopped: null, releases: [candidate()], runs: [],
  statement: "I allow this server to install releases by itself within these limits.", order_statement: "Install this release now. I looked at what it changes.", checked_statement: "I used exactly this release on the test server, and it worked.",
  kinds: [{ id: "routine", title: "Routine", sensitive: false }, { id: "database", title: "Database", sensitive: true }], always_person: ["Data that cannot be brought back", "The release controls themselves"],
  may_grant: false, may_stop: true, may_end: false, may_reopen: false, ...over,
});

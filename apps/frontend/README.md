# BRAIN NEXUS operator console — frontend foundation prototype

> **PROTOTYPE — not the official baseline; not evidence for any task/gate.**
> T00 is not signed. This is sandbox preparation only, not the completion of any task.
> All displayed data is **SYNTHETIC** mock data. No real channel names, client data or account IDs.

Release context: 5.0.2-RC4 · Engineering GO · **Production HOLD** · **Live publishing OFF** · **Paid usage OFF** · Spend cap 0.

## What it is

A Next.js (App Router) + TypeScript (strict) operator console with Playwright tests. Premium dark UI (design tokens in
`app/globals.css`, inline SVG icons in `src/components/ui/Icon.tsx`; no UI dependencies added). The application shell
(`src/components/shell/`) has a sidebar (planned modules are labelled and are not links), a topbar (breadcrumbs, mode,
live health, operator) and a compact safety strip on every page: Production HOLD · Live publishing OFF · Paid usage
OFF · Spend cap ₹0 · Synthetic data · Sandbox prototype.

| Route | Content |
|---|---|
| `/` | Overview: KPI grid (channels in scope, pending approvals, brands, real spend, health, services), content pipeline (implemented vs planned stages), WhatsApp/YouTube platform cards, approval preview, live system health, recent activity (workflows, content requests, receipts, audit) |
| `/studio` | Content Studio (connected only): brand/property/authorized-channel/format/topic/brief → `POST /sandbox/v1/content-requests` (Temporal `ContentTaskWorkflow`, mock provider) → steps, draft preview, claim check, approval status. Offline mode shows no simulated output |
| `/platforms` | Platform cards + searchable/filterable channel table (19 records; 7 WhatsApp + 3 YouTube authorized for planning; all others OFF / pending owner decision; every live control disabled) |
| `/workflows` | Workflow executions + agent roster from the sandbox API |
| `/approvals` | Status tabs, detail panel with content preview. Connected mode: Approve/Reject are enabled only for PENDING non-signal items when the backend context grants `sandbox_approver`, always behind a confirmation dialog, with an Idempotency-Key; the backend issues a synthetic receipt only. Signal items stay HOLD. Offline mode keeps the named-approver guard (all disabled) |
| `/spend` | Real spend, ₹0 cap, remaining budget, denied attempts, provider access (real provider blocked at cap 0), mock usage ledger |
| `/health` | Service health, audit-chain validity, backend safety flags, sandbox receipts |

`BN_NEXT_DIST_DIR` (optional) builds/serves from another directory, so a new build can be verified while the old one is
still served. `BN_E2E_PORT` (optional) moves the offline Playwright server off port 3100.

Client Studio is **not** rebuilt here. It stays a separate product (ADR-0019, PROPOSED).

## Layout

- `src/contracts/types.ts`: hand-written TS mirror of the **PROPOSED** ADR-0016 representation: K01 `Envelope` (fields from the RC3 tree `contracts[0]`), `Scope {tenant_id, brand_id|null, property_id|null}`, `Route`, `TaskStatus` (AGENTS.md status values).
- `src/contracts/validate.ts`: dependency-free runtime validator. It rejects camelCase keys at any depth, timestamps that are not RFC 3339 UTC `YYYY-MM-DDTHH:MM:SS.mmmZ`, and scopes with a property but no brand, and it checks the K01 required keys.
  **To be replaced by types and validators generated from the backend OpenAPI after the T04 freeze.**
- `src/lib/api.ts`: typed client for the backend prototype (`GET /healthz`, `POST /v501/tasks`). **MOCK mode is the default.** Only `NEXT_PUBLIC_BN_API_MODE=live-local` makes HTTP calls, and only to a loopback base URL. Tests make no network calls.
- `src/lib/policy.ts`: UI-side guards (approver / signal HOLD / zero spend). The backend remains the authority.
- `src/mock/data.ts`: all synthetic data.
- `e2e/console.spec.ts`: browser tests. `e2e/contracts.spec.ts`, `e2e/home-e-units.spec.ts`: Node-only unit tests (validator, API client, guards, reported-value helpers).
- `e2e/connected-*.spec.ts` (project `connected-fixtures`): Connected Sandbox Mode against hermetic `/api/**` fixtures on a second server (`BN_E2E_CONNECTED_PORT`, default `BN_E2E_PORT`+50; BFF base on a closed loopback port). Fails if a connected page renders offline mock data or a default for an unreported field (ADR-0068, PROPOSED).

API types: `npm run gen:api` regenerates `src/contracts/generated.ts` from `../../packages/contracts/openapi.json` (the single authoritative copy, exported by `apps/backend/scripts/export_openapi.py`); `npm run gen:api:check` fails if they drift. From the repo root, `./dev.sh test frontend` and `./dev.sh test integration` wrap the commands below.

## Run (Windows host, AVG TLS interception = blocker B-18)

```bash
export NEXT_TELEMETRY_DISABLED=1
NODE_OPTIONS=--use-system-ca npm ci
NODE_OPTIONS=--use-system-ca npx playwright install chromium
npx next build          # also generates next-env.d.ts, which tsc needs
npx tsc --noEmit
npx eslint .
npx playwright test     # starts `next start` on 127.0.0.1:3100
```

`next lint` was removed in Next.js 16, so linting uses `eslint .` with the flat config from `eslint-config-next`.

## Known limitations

- ESLint is pinned to 9.39.5, which npm marks as deprecated. `eslint-plugin-react`, `eslint-plugin-import` and `eslint-plugin-jsx-a11y` do not yet declare ESLint 10 in their peer ranges.
- TypeScript is pinned to 6.0.3, not 7.x, because `eslint-config-next@16.5.3` requires `typescript >=4.8.4 <6.1.0`.
- Playwright is pinned to 2 workers. With the default worker count, page navigations timed out on this host. The cause has not been diagnosed.
- The a11y checks are basic: one h1, landmarks, accessible names, and a skip link. There is no automated WCAG audit, because axe would be an extra dependency.
- No kill-switch controls are shown. Any real kill switch must be backend-enforced (K12 proposed defaults), and none exists yet.

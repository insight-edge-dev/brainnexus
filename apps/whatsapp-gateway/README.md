# whatsapp-gateway (EXPERIMENTAL / PROPOSED — Mission 39 lane WA)

Loopback-only Node.js service with two engines behind one contract: **Baileys** (`baileys` 7.3.0) and
**whatsapp-web.js** (1.34.8, Puppeteer 24.38.0). Both are *unofficial* WhatsApp clients; WhatsApp's Terms forbid
them. The gateway therefore ships disabled, refuses staging/production, defaults to the fake engine, and is never
connected to WhatsApp by tests. The RC4 path for WhatsApp Channels remains the manual admin work order.

Full design, capability matrix, platform-terms findings, dependency pins and the (not executed) live-test
procedure: [`docs/sandbox/WHATSAPP_GATEWAY.md`](../../docs/sandbox/WHATSAPP_GATEWAY.md).

```bash
cd apps/whatsapp-gateway
PUPPETEER_SKIP_DOWNLOAD=1 npm ci     # .npmrc: ignore-scripts=true (no Chromium download, no install scripts)
npm run typecheck
npm test                             # node:test, fake engines only, no network
```

Never run `npm install` in `apps/frontend` from a lane worktree (its node_modules is a junction).

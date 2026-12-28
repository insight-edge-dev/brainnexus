/**
 * Entry point: `npm start` (node src/main.ts). EXPERIMENTAL; default mode "fake" (no library is loaded, no network).
 * Real mode loads Baileys / whatsapp-web.js only after every config gate passes (config.ts). Never in staging or
 * production. The process logs only its start line and fatal config errors (names, never values).
 */
import { loadConfig } from "./config.ts";
import { BaileysFactory, loadBaileys } from "./engines/baileys.ts";
import { FakeEngineFactory } from "./engines/fake.ts";
import { BrowserPool, loadWwebjs, WwebjsFactory } from "./engines/wwebjs.ts";
import { Gateway } from "./gateway.ts";
import { buildServer, listen } from "./server.ts";
import { parseKey, SessionStore } from "./sessions.ts";
import { GatewayState } from "./state.ts";
import type { EngineFactory, EngineName } from "./types.ts";

async function main(): Promise<void> {
  const cfg = loadConfig();
  const factories: Partial<Record<EngineName, EngineFactory>> = {};
  for (const e of cfg.engines) {
    if (cfg.mode === "fake") factories[e] = new FakeEngineFactory(e);
    else if (e === "baileys") factories[e] = new BaileysFactory(await loadBaileys());
    else factories[e] = new WwebjsFactory(await loadWwebjs(), { pool: new BrowserPool(cfg.maxBrowsers),
                                                                executablePath: cfg.chromePath });
  }
  const gw = new Gateway({ factories, sessions: new SessionStore(cfg.dataDir, parseKey(cfg.sessionKeyHex)),
                           state: new GatewayState(cfg.dataDir) });
  const server = buildServer(gw, cfg.secret);
  const port = await listen(server, cfg.port, cfg.host);
  process.stdout.write(`whatsapp-gateway (EXPERIMENTAL, mode=${cfg.mode}) listening on ${cfg.host}:${port}\n`);
  const shutdown = () => { server.close(); void gw.close().finally(() => process.exit(0)); };
  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);
}

main().catch((e: unknown) => {
  process.stderr.write(`whatsapp-gateway refused to start: ${(e as Error).message}\n`);
  process.exit(1);
});

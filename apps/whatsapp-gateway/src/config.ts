/**
 * Gateway configuration (environment only; names, never values, appear in errors).
 *
 *   BN_ENV                       dev | development | test. staging / production are REFUSED (hard-disabled).
 *   BN_WA_GATEWAY_SECRET         shared HMAC secret with the backend (>= 32 characters). Required.
 *   BN_WA_SESSION_KEY            64 hex chars, AES-256-GCM key for session files. Required.
 *   BN_WA_GATEWAY_PORT           loopback port (default 47811). The host is always 127.0.0.1: no public listener.
 *   BN_WA_DATA_DIR               session + state directory (default .local/whatsapp-gateway; gitignored).
 *   BN_WA_ENGINE_MODE            fake (default) | real. real requires BN_WHATSAPP_GATEWAY_ENABLED=1 AND
 *                                BN_PROVIDER_REAL_ENABLED=1 and is refused under test (BN_ENV=test or node --test).
 *   BN_WA_ENGINES                comma list of engines to enable (default baileys,wwebjs).
 *   BN_WA_MAX_BROWSERS           whatsapp-web.js concurrent browsers (default 2, max 8).
 *   BN_WA_CHROME_PATH            operator-installed Chromium/Chrome for whatsapp-web.js (never downloaded).
 */
import type { EngineName } from "./types.ts";
import { ENGINES } from "./types.ts";

export class ConfigError extends Error {}

export interface GatewayConfig {
  env: "development" | "test";
  host: "127.0.0.1";
  port: number;
  secret: Buffer;
  sessionKeyHex: string;
  dataDir: string;
  mode: "fake" | "real";
  engines: EngineName[];
  maxBrowsers: number;
  chromePath: string | undefined;
}

const ALIASES: Record<string, "development" | "test" | "staging" | "production"> = {
  dev: "development", development: "development", test: "test", staging: "staging", stage: "staging",
  production: "production", prod: "production",
};

export function loadConfig(env: NodeJS.ProcessEnv = process.env): GatewayConfig {
  const e = ALIASES[(env.BN_ENV ?? "dev").trim().toLowerCase()];
  if (!e) throw new ConfigError("BN_ENV is not a known environment");
  if (e === "staging" || e === "production") {
    throw new ConfigError(`the experimental WhatsApp gateway is hard-disabled in ${e} (unofficial clients violate ` +
                          "WhatsApp's Terms; production HOLD)");
  }
  const secret = env.BN_WA_GATEWAY_SECRET ?? "";
  if (secret.length < 32) throw new ConfigError("BN_WA_GATEWAY_SECRET is missing or shorter than 32 characters");
  const key = env.BN_WA_SESSION_KEY ?? "";
  if (!/^[0-9a-fA-F]{64}$/.test(key)) throw new ConfigError("BN_WA_SESSION_KEY must be 64 hex characters");
  const port = Number(env.BN_WA_GATEWAY_PORT ?? "47811");
  if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new ConfigError("BN_WA_GATEWAY_PORT is invalid");
  const mode = (env.BN_WA_ENGINE_MODE ?? "fake").trim().toLowerCase();
  if (mode !== "fake" && mode !== "real") throw new ConfigError("BN_WA_ENGINE_MODE is fake or real");
  if (mode === "real") {
    if (env.BN_WHATSAPP_GATEWAY_ENABLED !== "1") throw new ConfigError("real mode needs BN_WHATSAPP_GATEWAY_ENABLED=1");
    if (env.BN_PROVIDER_REAL_ENABLED !== "1") throw new ConfigError("real mode needs BN_PROVIDER_REAL_ENABLED=1");
    if (e === "test" || env.NODE_TEST_CONTEXT !== undefined) {
      throw new ConfigError("real engines are never used under test");
    }
  }
  const engines = (env.BN_WA_ENGINES ?? "baileys,wwebjs").split(",").map((s) => s.trim()).filter(Boolean);
  if (!engines.length || !engines.every((x) => (ENGINES as readonly string[]).includes(x))) {
    throw new ConfigError("BN_WA_ENGINES lists unknown engines");
  }
  const maxBrowsers = Number(env.BN_WA_MAX_BROWSERS ?? "2");
  if (!Number.isInteger(maxBrowsers) || maxBrowsers < 1 || maxBrowsers > 8) {
    throw new ConfigError("BN_WA_MAX_BROWSERS is 1-8");
  }
  return { env: e, host: "127.0.0.1", port, secret: Buffer.from(secret, "utf8"), sessionKeyHex: key,
           dataDir: env.BN_WA_DATA_DIR || ".local/whatsapp-gateway", mode, engines: engines as EngineName[],
           maxBrowsers, chromePath: env.BN_WA_CHROME_PATH || undefined };
}

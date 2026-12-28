/**
 * Encrypted per-tenant, per-account session storage.
 *
 * Layout: <dataDir>/sessions/<h(tenant)>/<h(tenant, account)>/  (0700). Directory names are SHA-256 derived, so a
 * tenant or account id can never traverse paths, and no id appears on disk. Each file is AES-256-GCM sealed with
 * the key from BN_WA_SESSION_KEY (64 hex chars); the AAD binds tenant, account and file name, so a file copied to
 * another account or renamed fails to open. Writes are atomic (temp file + rename). Session material is never
 * logged and never returned by any route. revoke() removes the whole account directory.
 *
 * Limitation (documented): a Chromium profile (whatsapp-web.js userDataDir, ``directory()``) is written by the
 * browser itself and cannot be sealed by this vault; it lives inside the same 0700 account directory and is deleted
 * on revoke. Use full-disk encryption on any host that runs the wwebjs engine.
 */
import { createCipheriv, createDecipheriv, createHash, randomBytes } from "node:crypto";
import { mkdir, readdir, readFile, rename, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import type { SessionVault } from "./types.ts";
import { GatewayError } from "./types.ts";

const NAME_RE = /^[a-z0-9][a-z0-9._-]{0,150}$/;
const MAGIC = "bn-wa-session:v1";

export function parseKey(hex: string | undefined): Buffer {
  if (!hex || !/^[0-9a-fA-F]{64}$/.test(hex)) {
    throw new GatewayError(500, "SESSION_KEY_INVALID", "BN_WA_SESSION_KEY must be 64 hex characters (32 bytes)");
  }
  return Buffer.from(hex, "hex");
}

function h(...parts: string[]): string {
  return createHash("sha256").update(parts.join("\u0000")).digest("hex").slice(0, 32);
}

export function seal(key: Buffer, aad: string, plain: Buffer): Buffer {
  const iv = randomBytes(12);
  const c = createCipheriv("aes-256-gcm", key, iv);
  c.setAAD(Buffer.from(aad));
  const ct = Buffer.concat([c.update(plain), c.final()]);
  return Buffer.from(JSON.stringify({ v: 1, iv: iv.toString("base64"), tag: c.getAuthTag().toString("base64"),
                                      ct: ct.toString("base64") }));
}

export function open(key: Buffer, aad: string, sealed: Buffer): Buffer {
  let o: { v?: number; iv?: string; tag?: string; ct?: string };
  try {
    o = JSON.parse(sealed.toString("utf8"));
  } catch {
    throw new GatewayError(500, "SESSION_CORRUPT", "session file is not a sealed envelope");
  }
  if (o.v !== 1 || !o.iv || !o.tag || o.ct === undefined) {
    throw new GatewayError(500, "SESSION_CORRUPT", "session file is not a sealed envelope");
  }
  try {
    const d = createDecipheriv("aes-256-gcm", key, Buffer.from(o.iv, "base64"));
    d.setAAD(Buffer.from(aad));
    d.setAuthTag(Buffer.from(o.tag, "base64"));
    return Buffer.concat([d.update(Buffer.from(o.ct, "base64")), d.final()]);
  } catch {
    throw new GatewayError(500, "SESSION_UNDECRYPTABLE", "session file failed authentication (wrong key or account)");
  }
}

export class SessionStore {
  private readonly root: string;
  private readonly key: Buffer;
  constructor(dataDir: string, key: Buffer) {
    this.root = join(dataDir, "sessions");
    this.key = key;
  }

  accountDir(tenantId: string, accountId: string): string {
    return join(this.root, h(tenantId), h(tenantId, accountId));
  }

  vault(tenantId: string, accountId: string): SessionVault {
    const dir = this.accountDir(tenantId, accountId);
    const sealedDir = join(dir, "sealed");
    const key = this.key;
    const aad = (name: string) => `${MAGIC}:${h(tenantId)}:${h(tenantId, accountId)}:${name}`;
    const check = (name: string) => {
      if (!NAME_RE.test(name)) throw new GatewayError(400, "SESSION_NAME_INVALID", "invalid session file name");
    };
    return {
      async read(name) {
        check(name);
        try {
          return open(key, aad(name), await readFile(join(sealedDir, name)));
        } catch (e) {
          if ((e as NodeJS.ErrnoException).code === "ENOENT") return null;
          throw e;
        }
      },
      async write(name, data) {
        check(name);
        await mkdir(sealedDir, { recursive: true, mode: 0o700 });
        const tmp = join(sealedDir, `.${name}.${randomBytes(6).toString("hex")}.tmp`);
        await writeFile(tmp, seal(key, aad(name), data), { mode: 0o600 });
        await rename(tmp, join(sealedDir, name));
      },
      async remove(name) {
        check(name);
        await rm(join(sealedDir, name), { force: true });
      },
      async list(prefix) {
        try {
          return (await readdir(sealedDir)).filter((n) => !n.startsWith(".") && n.startsWith(prefix));
        } catch (e) {
          if ((e as NodeJS.ErrnoException).code === "ENOENT") return [];
          throw e;
        }
      },
      async directory(sub) {
        check(sub);
        const p = join(dir, "profiles", sub);
        await mkdir(p, { recursive: true, mode: 0o700 });
        return p;
      },
    };
  }

  /** Deletes every session file (sealed material and browser profile) of the account. */
  async revoke(tenantId: string, accountId: string): Promise<void> {
    await rm(this.accountDir(tenantId, accountId), { recursive: true, force: true, maxRetries: 3 });
  }
}

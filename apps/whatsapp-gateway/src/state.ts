/**
 * Durable, non-secret gateway state: kill switches, lease fences, enforcement blocks and the send ledger
 * (idempotency + content-hash duplicate prevention). Stored as JSON under <dataDir>/state (no session material, no
 * message text: only hashes, ids and outcomes). Fail closed: unreadable kill-switch state engages the global switch.
 */
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { EngineName, Receipt, SignalCode } from "./types.ts";

export const acctKey = (tenantId: string, accountId: string): string =>
  createHash("sha256").update(`${tenantId}\u0000${accountId}`).digest("hex");

export interface KillState {
  global: { engaged: boolean; reason: string | null; at: string | null };
  accounts: Record<string, { engaged: boolean; reason: string; at: string }>;
}
export interface FenceState { engine: EngineName; fence: number; observed_at: string }
export interface BlockState { code: SignalCode; detail: string; at: string; until: string | null }
export interface LedgerRecord extends Omit<Receipt, "status"> {
  status: Receipt["status"] | "PENDING";
  acct: string;
  superseded_by: string | null;
  reconciled: boolean;
}

interface Persisted {
  kill: KillState;
  fences: Record<string, FenceState>;
  blocks: Record<string, BlockState>;
  ledger: Record<string, LedgerRecord>; // key: acct + "\u0000" + idempotency_key
}

export class GatewayState {
  private readonly file: string | null;
  data: Persisted;
  failClosedReason: string | null = null;

  constructor(dataDir: string | null) {
    this.file = dataDir ? join(dataDir, "state", "gateway-state.json") : null;
    this.data = { kill: { global: { engaged: false, reason: null, at: null }, accounts: {} }, fences: {}, blocks: {},
                  ledger: {} };
    if (this.file) {
      mkdirSync(join(dataDir as string, "state"), { recursive: true, mode: 0o700 });
      try {
        this.data = JSON.parse(readFileSync(this.file, "utf8")) as Persisted;
        // a send that was in flight when the process died has an unknown outcome
        for (const r of Object.values(this.data.ledger)) {
          if (r.status === "PENDING") {
            r.status = "AMBIGUOUS";
            r.code = "GATEWAY_RESTARTED_MID_SEND";
          }
        }
      } catch (e) {
        if ((e as NodeJS.ErrnoException).code !== "ENOENT") {
          this.failClosedReason = "STATE_UNREADABLE";
          this.data.kill.global = { engaged: true, reason: "state file unreadable: fail closed", at: new Date().toISOString() };
        }
      }
    }
  }

  save(): void {
    if (!this.file) return;
    const tmp = `${this.file}.tmp`;
    writeFileSync(tmp, JSON.stringify(this.data), { mode: 0o600 });
    renameSync(tmp, this.file);
  }

  ledgerKey(acct: string, idem: string): string {
    return `${acct}\u0000${idem}`;
  }
}

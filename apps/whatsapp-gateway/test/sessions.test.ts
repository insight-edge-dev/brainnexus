import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { open, parseKey, seal, SessionStore } from "../src/sessions.ts";
import { KEY, rejects, T1, T2, tempDir } from "./helpers.ts";

const SECRET_BYTES = Buffer.from("noise-key-material-SHOULD-NEVER-BE-PLAINTEXT");

test("encryption round trip; ciphertext on disk holds no plaintext and no ids", async () => {
  const dir = tempDir();
  const s = new SessionStore(dir, KEY);
  const v = s.vault(T1, "acct-1");
  await v.write("creds.json", SECRET_BYTES);
  assert.deepEqual(await v.read("creds.json"), SECRET_BYTES);
  const acctDir = s.accountDir(T1, "acct-1");
  const raw = readFileSync(join(acctDir, "sealed", "creds.json"));
  assert.ok(!raw.includes(SECRET_BYTES));
  assert.ok(!acctDir.includes(T1) && !acctDir.includes("acct-1"));
  assert.equal(await v.read("absent.json"), null);
  assert.deepEqual(await v.list("cre"), ["creds.json"]);
});

test("a sealed file copied to another tenant/account, or opened with another key, fails authentication", async () => {
  const dir = tempDir();
  const s = new SessionStore(dir, KEY);
  await s.vault(T1, "acct-1").write("creds.json", SECRET_BYTES);
  const sealed = readFileSync(join(s.accountDir(T1, "acct-1"), "sealed", "creds.json"));
  const other = s.vault(T2, "acct-1");
  await other.write("creds.json", Buffer.from("placeholder"));
  writeFileSync(join(s.accountDir(T2, "acct-1"), "sealed", "creds.json"), sealed);
  await rejects(other.read("creds.json"), "SESSION_UNDECRYPTABLE");
  await rejects(new SessionStore(dir, randomBytes(32)).vault(T1, "acct-1").read("creds.json"),
                "SESSION_UNDECRYPTABLE");
  assert.throws(() => open(KEY, "aad-x", seal(KEY, "aad-y", SECRET_BYTES)), { code: "SESSION_UNDECRYPTABLE" } as never);
  assert.throws(() => open(KEY, "a", Buffer.from("not json")), { code: "SESSION_CORRUPT" } as never);
});

test("revoke deletes every session file of that account only (sealed + browser profile)", async () => {
  const dir = tempDir();
  const s = new SessionStore(dir, KEY);
  const v = s.vault(T1, "acct-1");
  await v.write("creds.json", SECRET_BYTES);
  const profile = await v.directory("wwebjs");
  writeFileSync(join(profile, "Cookies"), "x");
  await s.vault(T1, "acct-2").write("creds.json", SECRET_BYTES);
  await s.revoke(T1, "acct-1");
  assert.ok(!existsSync(s.accountDir(T1, "acct-1")));
  assert.deepEqual(await s.vault(T1, "acct-2").read("creds.json"), SECRET_BYTES);
});

test("file names are validated (no traversal); session key must be 32 bytes hex", async () => {
  const v = new SessionStore(tempDir(), KEY).vault(T1, "acct-1");
  await rejects(v.write("../escape", SECRET_BYTES), "SESSION_NAME_INVALID");
  await rejects(v.directory("../x"), "SESSION_NAME_INVALID");
  assert.throws(() => parseKey("abc"), { code: "SESSION_KEY_INVALID" } as never);
  assert.throws(() => parseKey(undefined), { code: "SESSION_KEY_INVALID" } as never);
  assert.equal(parseKey("ab".repeat(32)).length, 32);
});

test("atomic writes leave no temp files", async () => {
  const s = new SessionStore(tempDir(), KEY);
  const v = s.vault(T1, "acct-1");
  for (let i = 0; i < 5; i++) await v.write("creds.json", Buffer.from(String(i)));
  assert.deepEqual(readdirSync(join(s.accountDir(T1, "acct-1"), "sealed")), ["creds.json"]);
});

import assert from "node:assert/strict";
import { test } from "node:test";
import { canonical, ReplayGuard, sign, SKEW_MS, verify } from "../src/auth.ts";

const SECRET = Buffer.from("test-secret-0123456789abcdef0123456789abcdef");
const NOW = 1_766_400_000_000;
const sig = (ts: string, nonce: string, body: Buffer, path = "/v1/send") =>
  sign(SECRET, "POST", path, ts, nonce, body);

test("cross-language vector (pinned identically in the Python bridge test)", () => {
  const body = Buffer.from('{"a":1}');
  assert.equal(canonical("post", "/v1/send", "1766400000000", "nonce-0123456789abcdef", body),
               "bn-wa-v1\nPOST\n/v1/send\n1766400000000\nnonce-0123456789abcdef\n" +
               "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862");
  assert.equal(sign(SECRET, "POST", "/v1/send", "1766400000000", "nonce-0123456789abcdef", body),
               "899dc170f463b66bfdf0f7886d0b27c1f3dd9198b52809189a3d1ae843aa03c1");
});

test("valid signature accepted once; replay refused", () => {
  const g = new ReplayGuard(() => NOW);
  const body = Buffer.from("{}");
  const h = { timestamp: String(NOW), nonce: "nonce-aaaaaaaaaaaaaaaa", signature: sig(String(NOW), "nonce-aaaaaaaaaaaaaaaa", body) };
  assert.equal(verify(SECRET, g, "POST", "/v1/send", h, body, NOW), null);
  assert.equal(verify(SECRET, g, "POST", "/v1/send", h, body, NOW), "AUTH_REPLAY");
});

test("missing headers, skew, bad nonce, tampered body / path / method refused", () => {
  const g = new ReplayGuard(() => NOW);
  const body = Buffer.from('{"x":1}');
  const n = "nonce-bbbbbbbbbbbbbbbb";
  const good = sig(String(NOW), n, body);
  assert.equal(verify(SECRET, g, "POST", "/v1/send", { timestamp: undefined, nonce: n, signature: good }, body, NOW),
               "AUTH_MISSING");
  const old = String(NOW - SKEW_MS - 1);
  assert.equal(verify(SECRET, g, "POST", "/v1/send", { timestamp: old, nonce: n, signature: sig(old, n, body) }, body,
                      NOW), "AUTH_TIMESTAMP_SKEW");
  assert.equal(verify(SECRET, g, "POST", "/v1/send", { timestamp: String(NOW), nonce: "short", signature: good }, body,
                      NOW), "AUTH_NONCE_INVALID");
  assert.equal(verify(SECRET, g, "POST", "/v1/send", { timestamp: String(NOW), nonce: n, signature: good },
                      Buffer.from('{"x":2}'), NOW), "AUTH_SIGNATURE_INVALID");
  assert.equal(verify(SECRET, g, "POST", "/v1/kill", { timestamp: String(NOW), nonce: n, signature: good }, body, NOW),
               "AUTH_SIGNATURE_INVALID");
  assert.equal(verify(SECRET, g, "GET", "/v1/send", { timestamp: String(NOW), nonce: n, signature: good }, body, NOW),
               "AUTH_SIGNATURE_INVALID");
  assert.equal(verify(Buffer.from("another-secret-another-secret-another"), g, "POST", "/v1/send",
                      { timestamp: String(NOW), nonce: n, signature: good }, body, NOW), "AUTH_SIGNATURE_INVALID");
  // the nonce was never consumed by the failed attempts: the legitimate request still passes
  assert.equal(verify(SECRET, g, "POST", "/v1/send", { timestamp: String(NOW), nonce: n, signature: good }, body, NOW),
               null);
});

test("nonces expire after twice the skew window", () => {
  let t = NOW;
  const g = new ReplayGuard(() => t);
  assert.ok(g.accept("nonce-cccccccccccccccc"));
  assert.ok(!g.accept("nonce-cccccccccccccccc"));
  t += 2 * SKEW_MS + 1;
  assert.ok(g.accept("nonce-cccccccccccccccc")); // but its timestamp would now be outside the window anyway
});

test("nonce flood fails closed", () => {
  const g = new ReplayGuard(() => NOW, 3);
  assert.ok(g.accept("nonce-1111111111111111") && g.accept("nonce-2222222222222222") && g.accept("nonce-3333333333333333"));
  assert.ok(!g.accept("nonce-4444444444444444"));
});

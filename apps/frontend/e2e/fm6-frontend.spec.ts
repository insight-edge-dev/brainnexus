/**
 * Final mission FM-6 offline checks. No test talks to the backend.
 */
import { expect, test } from "@playwright/test";
import { contentRange, parseRange, proxyRange } from "../src/lib/http-range";

test("parseRange: single ranges, suffix, open-ended, clamping, unsatisfiable, ignored forms", () => {
  expect(parseRange(null, 100)).toBeNull();
  expect(parseRange("bytes=0-9", 100)).toEqual({ start: 0, end: 9 });
  expect(parseRange("bytes=90-", 100)).toEqual({ start: 90, end: 99 });
  expect(parseRange("bytes=-10", 100)).toEqual({ start: 90, end: 99 });
  expect(parseRange("bytes=-500", 100)).toEqual({ start: 0, end: 99 });
  expect(parseRange("bytes=50-5000", 100)).toEqual({ start: 50, end: 99 });
  expect(parseRange("bytes=100-", 100)).toBe("unsatisfiable");
  expect(parseRange("bytes=-0", 100)).toBe("unsatisfiable");
  expect(parseRange("bytes=0-0", 0)).toBe("unsatisfiable");
  expect(parseRange("bytes=9-3", 100)).toBeNull();
  expect(parseRange("bytes=0-1,5-6", 100)).toBeNull();
  expect(parseRange("bytes=-", 100)).toBeNull();
  expect(parseRange("items=0-1", 100)).toBeNull();
  expect(parseRange("bytes=1234567890123456-", 100)).toBeNull();
  expect(contentRange({ start: 0, end: 9 }, 100)).toBe("bytes 0-9/100");
  expect(contentRange("unsatisfiable", 100)).toBe("bytes */100");
});

test("proxyRange: backend 206/416 passed through; a full 200 is sliced; malformed upstream Content-Range not trusted", () => {
  const data = new Uint8Array([...Array(20).keys()]).buffer;
  expect(proxyRange(206, "bytes 0-4/20", data.slice(0, 5), "bytes=0-4")).toMatchObject({ status: 206, contentRange: "bytes 0-4/20" });
  expect(proxyRange(416, "bytes */20", new ArrayBuffer(0), "bytes=30-")).toMatchObject({ status: 416, body: null, contentRange: "bytes */20" });
  const sliced = proxyRange(200, null, data, "bytes=5-9");
  expect(sliced.status).toBe(206);
  expect(sliced.contentRange).toBe("bytes 5-9/20");
  expect([...new Uint8Array(sliced.body as ArrayBuffer)]).toEqual([5, 6, 7, 8, 9]);
  expect(proxyRange(200, null, data, "bytes=20-")).toMatchObject({ status: 416, contentRange: "bytes */20" });
  expect(proxyRange(200, null, data, null)).toMatchObject({ status: 200 });
  expect(proxyRange(404, null, data, "bytes=0-1")).toMatchObject({ status: 404 });
  // a 206 with a header-injection attempt is not echoed
  expect(proxyRange(206, "bytes 0-4/20\r\nSet-Cookie: x=1", data, "bytes=0-4").contentRange).toBeUndefined();
});

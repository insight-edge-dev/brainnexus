import { expect, test } from "@playwright/test";
import { clientAddress } from "../src/lib/client-address";
import { NAV_GROUPS, menuFor } from "../src/lib/nav";
import { portalNav } from "../src/lib/portal";

/** Mission 45 units: no browser. */
const ON = { BN_TRUST_PROXY_CLIENT_ADDRESS: "1" };

test.describe("the visitor's address for the rate limit", () => {
  test("is told only where the deployment says that a proxy is in front", () => {
    for (const env of [{}, { BN_TRUST_PROXY_CLIENT_ADDRESS: "" }, { BN_TRUST_PROXY_CLIENT_ADDRESS: "true" }]) {
      expect(clientAddress("198.51.100.7", env)).toBeNull();
    }
    expect(clientAddress("198.51.100.7", ON)).toBe("198.51.100.7");
    expect(clientAddress("2001:db8::7", ON)).toBe("2001:db8::7");
    expect(clientAddress(null, ON)).toBeNull();
  });

  test("is the last entry, the one the proxy wrote, never one from outside", () => {
    expect(clientAddress("10.0.0.1, 203.0.113.9 , 198.51.100.7", ON)).toBe("198.51.100.7");
    for (const bad of ["198.51.100.7, unknown", "198.51.100.7,", "198.51.100.7:4711", "fe80::1%eth0", "999.1.1.1", "a\r\nX: 1", ""]) {
      expect(clientAddress(bad, ON), bad).toBeNull();
    }
  });
});

test("the demonstration page is in no menu of a server", () => {
  for (const groups of [NAV_GROUPS, portalNav("super_admin"), portalNav("client")]) {
    const all = groups.flatMap((g) => g.items.map((i) => i.href));
    const onServer = menuFor(groups, false).flatMap((g) => g.items.map((i) => i.href));
    expect(onServer).not.toContain("/demo");
    expect(onServer).toEqual(all.filter((h) => h !== "/demo"));
    expect(menuFor(groups, true)).toBe(groups);
  }
});

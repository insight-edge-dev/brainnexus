"use client";

/** On the older pages with practice figures: where the real ones are (Mission 45). */
import Link from "next/link";
import { portalKind } from "../../../lib/portal";
import { useShellStatus } from "../../shell/ShellStatus";
import { Notice } from "../../ui/primitives";

export function RealFigures({ what }: { what: "usage" | "credits" }) {
  const { portal } = useShellStatus();
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  const [href, label] = kind !== "super_admin" ? ["/plan", "Plan and credits"] : what === "usage" ? ["/platform/commercial/costs", "What suppliers cost"] : ["/platform/commercial", "Clients and credits"];
  return (
    <Notice tone="warn">
      <span data-testid="real-figures">
        <strong>This page only holds practice figures.</strong> {what === "usage" ? "Every real order is recorded by itself." : "The credits that pieces really use are counted by themselves."} See <Link href={href}>{label}</Link>.
      </span>
    </Notice>
  );
}

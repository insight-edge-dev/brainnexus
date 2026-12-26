"use client";

/**
 * Where a page stands (Mission 45): agency, client, brand, property, platform, workflow and task, as far as the page
 * knows them, then the page itself. A page with a record says so with `useTrail`; the others show their place in the menu.
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { areaAt, areasFor, viewOf } from "../../lib/areas";
import { portalKind, findPortalNav, portalNav } from "../../lib/portal";
import { useShellStatus } from "./ShellStatus";

export type Step = { level: "client" | "brand" | "property" | "platform" | "workflow" | "task"; label: string; href?: string };
const ORDER: Step["level"][] = ["client", "brand", "property", "platform", "workflow", "task"];
const LEVEL: Record<Step["level"], string> = { client: "Client", brand: "Brand", property: "Property", platform: "Platform", workflow: "Workflow", task: "Task" };

const Ctx = createContext<{ steps: Step[]; set: (s: Step[]) => void }>({ steps: [], set: () => undefined });

export function TrailProvider({ children }: { children: ReactNode }) {
  const [steps, set] = useState<Step[]>([]);
  const v = useMemo(() => ({ steps, set }), [steps]);
  return <Ctx.Provider value={v}>{children}</Ctx.Provider>;
}

/** The record a page shows; unknown levels are left out. */
export function useTrail(steps: (Step | null | undefined | false | "")[]): void {
  const { set } = useContext(Ctx);
  const key = JSON.stringify(steps.filter(Boolean));
  useEffect(() => {
    set(JSON.parse(key) as Step[]);
    return () => set([]);
  }, [key, set]);
}

export function Trail() {
  const pathname = usePathname() ?? "/";
  const { portal } = useShellStatus();
  const { steps } = useContext(Ctx);
  const me = portal.status === "ok" ? portal.data : null;
  const kind = portalKind(me), view = viewOf(me);
  const found = findPortalNav(kind, pathname);
  if (pathname === "/" || !found) return null;
  const groups = portalNav(kind);
  const area = view ? areaAt(areasFor(view, groups), groups, pathname)?.area : null;
  const deeper = found.entry.href !== pathname;
  const first = area?.items[0]?.href;
  const name = area?.items.length === 1 && found.entry.href === first ? area.label : found.entry.label; // an area of one page is that page
  const known = ORDER.flatMap((l) => steps.filter((s) => s.level === l));
  return (
    <div className="trail">
      {deeper && found.entry.href ? (
        <Link className="btn btn-sm btn-ghost" href={found.entry.href} data-testid="trail-back">← {name}</Link>
      ) : null}
      <nav aria-label="Breadcrumb" data-testid="trail">
        <ol>
          <li><Link href="/">{view === "client" ? "Overview" : "Brain Nexus"}</Link></li>
          {known.map((s) => (
            <li key={`${s.level}-${s.label}`} data-level={s.level}>
              <span className="sr-only">{LEVEL[s.level]}: </span>
              {s.href ? <Link href={s.href}>{s.label}</Link> : <span>{s.label}</span>}
            </li>
          ))}
          {known.length === 0 && area && area.label !== name ? <li>{first && first !== pathname ? <Link href={first}>{area.label}</Link> : area.label}</li> : null}
          {known.length === 0 && !area ? <li>{found.group}</li> : null}
          <li aria-current="page">{name}</li>
        </ol>
      </nav>
    </div>
  );
}

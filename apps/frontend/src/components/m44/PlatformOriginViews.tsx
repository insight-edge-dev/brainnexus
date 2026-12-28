"use client";

/** Super Admin (Mission 44): where every brand's content strategy stands (D-11), and where this installation comes from (D-16). */
import Link from "next/link";
import { Fragment } from "react";
import type { ReleaseState, StrategyRows } from "../../contracts/generated";
import { STATUS_TEXT, strategyApi } from "../../lib/content-strategy";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { RELEASE_REF } from "../../lib/nav";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectedOnly } from "../m37/common";
import { ToneBadge } from "../m41ld/common";
import { PrioritiesCard } from "../m45/PlanSteps";
import { ReleaseRecords } from "../m45/ReleaseRecords";
import { EmptyState, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

export function PlatformStrategiesView({ mode }: { mode: ApiMode }) {
  const header = <PageHeader eyebrow="Platform" title="Content strategies" subtitle="Which brands follow an approved strategy, and which are still without one. The client's own approver decides about each version." />;
  const res = useSandbox<StrategyRows>(mode, strategyApi.all);
  if (mode === "offline-demo") return <>{header}<ConnectedOnly what="The list of content strategies" /></>;
  return (
    <ResourceGate resources={[res]} header={header} loadingLabel="Loading the strategies…" rows={3}>
      {() => {
        const items = (res.state.data as StrategyRows).items;
        return (
          <>
            {header}
            <div className="mb-2"><PrioritiesCard mode={mode} /></div>
            <section className="card card-pad stack" aria-label="Strategies of all brands">
              {items.length === 0 ? <EmptyState icon="users" title="No client has a brand yet." /> : (
                <div className="table-wrap">
                  <table className="table" data-testid="strategies-table">
                    <thead><tr><th>Client</th><th>Brand</th><th>In force</th><th>Newest version</th><th /></tr></thead>
                    <tbody>
                      {items.map((r) => (
                        <tr key={`${r.tenant_id}|${r.brand_id}`} data-testid="strategies-row">
                          <td>{r.client_name}</td>
                          <td>{r.brand_name}</td>
                          <td>{r.in_force_version ? <ToneBadge tone="ok">Version {r.in_force_version}</ToneBadge> : <ToneBadge tone="warn">None</ToneBadge>}{r.valid_to ? <span className="small muted"> until {r.valid_to}</span> : null}</td>
                          <td>{r.latest_version ? `Version ${r.latest_version}: ${STATUS_TEXT[r.latest_status ?? "DRAFT"].toLowerCase()}` : "none written"}</td>
                          <td><Link className="btn btn-sm" href={`/workspace/strategy?tenant=${encodeURIComponent(r.tenant_id)}&brand=${encodeURIComponent(r.brand_id)}`}>Open</Link></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        );
      }}
    </ResourceGate>
  );
}

type Manifest = { created_at: string; source: { commit: string; uncommitted_files: number }; migration_head: string; digests: Record<string, string>; images: { image: string; digest: string | null }[]; sbom: { packages: number; sha256: string }; tests: { name: string; sha256: string }[]; manifest_sha256: string };
const SAID = { NO_MANIFEST: "Origin not recorded", UNSIGNED: "Unsigned", VALID: "Signed", INVALID: "Signature does not fit", CHANGED: "Changed afterwards", UNKNOWN_KEY: "Unknown key", REVOKED_KEY: "Withdrawn key" } as const;

const PART: Record<ReleaseState["numbers"][number]["part"], string> = { server: "Server", manifest: "Release manifest", specification: "Specification", open_work: "Open work" };

/** One release has one number: what each part says of itself. A part that was not compared never borrows the number. */
function Numbers({ r }: { r: ReleaseState }) {
  const pages = RELEASE_REF === r.release;
  const one = !pages ? false : r.one_number;
  return (
    <section className="card card-pad stack" data-testid="release-numbers" data-one={String(one)}>
      <h2 className="card-title">Release number {r.release}</h2>
      <p style={{ margin: 0 }}>
        <ToneBadge tone={one ? "ok" : one === false ? "bad" : "warn"}>{one ? "The same everywhere" : one === false ? "Not the same everywhere" : "Not everything compared"}</ToneBadge>
      </p>
      <dl className="kv">
        <dt>Pages</dt><dd>{RELEASE_REF}{pages ? "" : ". The pages belong to another release than the server; install both from one release"}</dd>
        {r.numbers.map((n) => <Fragment key={n.part}><dt>{PART[n.part]}</dt><dd data-testid={`release-number-${n.part}`}>{n.release ? `${n.release} · ` : ""}{n.text}</dd></Fragment>)}
      </dl>
    </section>
  );
}

export function ReleaseView({ mode }: { mode: ApiMode }) {
  const header = <PageHeader eyebrow="Platform" title="Release origin" subtitle="From which code, packages and database version this installation was built, and whether the owner has signed that." />;
  const res = useSandbox<ReleaseState>(mode, strategyApi.release);
  if (mode === "offline-demo") return <>{header}<ConnectedOnly what="The release origin" /></>;
  return (
    <ResourceGate resources={[res]} header={header} loadingLabel="Reading the release manifest…" rows={2}>
      {() => {
        const r = res.state.data as ReleaseState;
        const m = r.manifest as Manifest | null;
        const rows: [string, string][] = m ? [
          ["Code", `${m.source.commit}${m.source.uncommitted_files ? `, but ${m.source.uncommitted_files} file(s) differed from it` : ""}`],
          ["Database version", m.migration_head],
          ["Packages", `${m.sbom.packages}, list ${m.sbom.sha256}`],
          ["API contract", m.digests.api_contract],
          ["Images", m.images.map((i) => `${i.image}${i.digest ? "" : " (not pinned)"}`).join(", ")],
          ["Test reports", m.tests.map((t) => t.name).join(", ") || "none named"],
          ["Digest of the manifest", m.manifest_sha256],
          ["Written", formatUtc(m.created_at)],
        ] : [];
        return (
          <>
            {header}
            <section className="card card-pad stack mb-2" data-testid="release" data-state={r.state}>
              <p style={{ margin: 0 }}><ToneBadge tone={r.state === "VALID" ? "ok" : r.state === "UNSIGNED" || r.state === "NO_MANIFEST" ? "warn" : "bad"}>{SAID[r.state]}</ToneBadge> {r.text}.</p>
              {rows.length ? <dl className="kv">{rows.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}</dl> : null}
              <p className="small muted" style={{ margin: 0 }}>A signature shows who vouches for this build. It approves no release: that stays a decision of named people.</p>
            </section>
            <Numbers r={r} />
            <ReleaseRecords mode={mode} />
          </>
        );
      }}
    </ResourceGate>
  );
}

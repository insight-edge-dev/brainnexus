"use client";

/**
 * Mission 41 lane A (operator-approved, beyond RC4): the Published Content Library. It lists only verified
 * publications: a non-synthetic publication job in state PUBLISHED with a platform reference and a receipt. Live
 * publishing is OFF in this sandbox, so the library is honestly empty, and it says what exists instead (prepared
 * schedules, synthetic deliveries and receipts), none of which is ever shown as published.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { PublishedList } from "../../contracts/generated";
import { contentApi } from "../../lib/content-client";
import { formatUtc, shortId } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { platformApi } from "../../lib/multiclient-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectedOnly, Pager, clientLabel } from "../m37/common";
import { ProgressBadge } from "../m44/ProgressBadge";
import { MediaBadge } from "../m44/MediaBadge";
import { ReadyPieces } from "../m45/ReadyPieces";
import { useShellStatus } from "../shell/ShellStatus";
import { Icon } from "../ui/Icon";
import { EmptyState, PageHeader } from "../ui/primitives";
import { SectionGate } from "./common";

const LIMIT = 25;

function Header({ admin }: { admin: boolean }) {
  return (
    <PageHeader
      eyebrow={admin ? "Super Admin · every client" : "Client portal"}
      title="Published Library"
      subtitle="Pieces that a platform has confirmed as published. Planned or private pieces and tests are never listed here."
      actions={
        <Link className="btn" href="/content" data-testid="published-content-link">
          <Icon name="inbox" size={15} /> Content Command Center
        </Link>
      }
    />
  );
}

export function PublishedLibraryView({ mode }: { mode: ApiMode }) {
  if (mode !== "connected-sandbox") {
    return (
      <>
        <Header admin={false} />
        <ConnectedOnly what="The Published Library" />
      </>
    );
  }
  return <Library mode={mode} />;
}

function Library({ mode }: { mode: ApiMode }) {
  const { portal } = useShellStatus();
  const admin = portal.data?.platform_role === "platform_admin";
  const id = useId();
  const [client, setClient] = useState("");
  const [offset, setOffset] = useState(0);
  const tenantParam = admin && client ? client : null;
  const load = useCallback(() => contentApi.published(tenantParam, LIMIT, offset), [tenantParam, offset]);
  const list = useSandbox<PublishedList>(mode, load);
  const loadClients = useCallback(() => (admin ? platformApi.clients({ limit: 100 }) : Promise.resolve(null)), [admin]);
  const clients = useSandbox(mode, loadClients);
  return (
    <div className="stack" data-testid="published-library">
      <Header admin={admin} />
      {admin ? (
        <div className="toolbar">
          <div className="field">
            <label htmlFor={id}>Client</label>
            <select id={id} className="select" value={client} onChange={(e) => (setOffset(0), setClient(e.target.value))} data-testid="published-filter-client">
              <option value="">All clients</option>
              {(clients.state.data?.items ?? []).map((c) => (
                <option key={c.tenant_id} value={c.tenant_id}>
                  {clientLabel(c)} ({c.tenant_id})
                </option>
              ))}
            </select>
          </div>
        </div>
      ) : null}
      <SectionGate state={list.state} retry={list.retry} what="Published library" testId="published-state">
        {(d) => (
          <section className="card" aria-labelledby="published-h">
            <div className="card-head">
              <h2 id="published-h">Verified publications</h2>
              {d.items.length && d.not_publications.private_uploads ? <span className="small muted">{d.not_publications.private_uploads} private upload(s) are not listed: the public cannot see them.</span> : null}
              <span className="small muted">Live publishing: {d.live_publishing}</span>
            </div>
            {d.items.length === 0 ? (
              <div className="card-body stack">
                <EmptyState icon="check" title="Nothing has been published" testId="published-empty">
                  {d.explanation}
                </EmptyState>
                <details className="support small" data-testid="published-not-publications">
                  <summary>What is not counted as published</summary>
                  <p>
                    {d.not_publications.prepared_schedules} prepared schedule(s), {d.not_publications.synthetic_deliveries} test delivery record(s), {d.not_publications.synthetic_receipts} test receipt(s) and{" "}
                    {d.not_publications.private_uploads} private upload(s) that the public cannot see. Rule: {d.rule}.
                  </p>
                </details>
              </div>
            ) : (
              <>
                <div className="table-wrap">
                  <table data-testid="published-table">
                    <thead>
                      <tr>
                        <th scope="col">Published</th>
                        {admin ? <th scope="col">Client</th> : null}
                        <th scope="col">Brand</th>
                        <th scope="col">Platform · account</th>
                        <th scope="col">Format</th>
                        <th scope="col">Platform reference</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.items.map((p) => (
                        <tr key={p.job_id} data-testid="published-row">
                          <td className="nowrap">
                            {formatUtc(p.published_at)}
                            <div>
                              <ProgressBadge p={p.progress} />
                            </div>
                          </td>
                          {admin ? <td className="mono">{p.tenant_id}</td> : null}
                          <td>{p.brand_id}</td>
                          <td>
                            {p.platform}
                            <div className="cell-sub mono">{p.account_id}</div>
                          </td>
                          <td>
                            {p.format}
                            <div>
                              <MediaBadge of={p} long />
                            </div>
                          </td>
                          <td className="mono small">
                            {p.platform_ref}
                            <div className="cell-sub">asset {shortId(p.asset_sha256, 12)}</div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div style={{ padding: "0.75rem 1.25rem" }}>
                  <Pager total={d.total} limit={d.limit} offset={d.offset} onChange={setOffset} testId="published-pager" />
                </div>
              </>
            )}
          </section>
        )}
      </SectionGate>
      {list.state.data?.items.length === 0 ? <ReadyPieces mode={mode} tenantId={tenantParam} admin={admin} /> : null}
    </div>
  );
}

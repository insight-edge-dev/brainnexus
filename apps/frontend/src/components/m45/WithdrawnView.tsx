"use client";

/**
 * /intelligence/withdrawn (Mission 45): what this brand may no longer rely on, which pieces wait because of it, and the
 * release by an editor other than the person who withdrew it.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { WithdrawalList, WithdrawalOut } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc, humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { trustApi } from "../../lib/trust-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectedOnly, ReasonDialog, ScopeBar, useAction, useWorkspaceScope } from "../m37/common";
import { LdHeader, LdStatus, LdTabs, NoBrandInScope, ToneBadge } from "../m41ld/common";
import { EmptyState } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

function Header() {
  return (
    <LdHeader
      area="client"
      title="Withdrawn knowledge"
      subtitle="When knowledge, a source, an access or an approval is withdrawn, everything made from it waits. Another editor than the one who withdrew it can release those pieces."
      actions={<LdTabs area="client" current="/intelligence/withdrawn" />}
    />
  );
}

export function WithdrawnView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="The withdrawn knowledge page" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const reader = scope.roles?.includes("platform_admin") ?? false;
  return (
    <ResourceGate resources={[scope.ctx]} header={<Header />} loadingLabel="Loading your memberships…" rows={1}>
      {() => (
        <>
          <Header />
          <ScopeBar scope={scope} testId="withdrawn-scope" />
          {scope.tenantId && scope.brandId ? (
            <Withdrawals key={`${scope.tenantId}|${scope.brandId}`} mode={mode} brand={scope.brandId} tenant={reader ? scope.tenantId : undefined} />
          ) : (
            <NoBrandInScope loading={scope.client.state.status === "loading"} testId="withdrawn-no-brand" />
          )}
        </>
      )}
    </ResourceGate>
  );
}

function Withdrawals({ mode, brand, tenant }: { mode: ApiMode; brand: string; tenant?: string }) {
  const load = useCallback(() => trustApi.withdrawals(brand, tenant), [brand, tenant]);
  const list = useSandbox<WithdrawalList>(mode, load);
  const [ask, setAsk] = useState<WithdrawalOut | null>(null);
  const a = useAction();
  return (
    <ResourceGate resources={[list]} header={null} loadingLabel="Loading what was withdrawn…" rows={3}>
      {() => {
        const items = list.state.data?.items ?? [];
        return (
          <div className="stack section" data-testid="withdrawn">
            <LdStatus a={a} testId="withdrawn" />
            {items.length === 0 ? (
              <EmptyState icon="shield" title="Nothing was withdrawn in this brand." testId="withdrawn-empty">
                Withdraw an entry on the knowledge page, or a claim on the claims page, and what was made from it appears here.
              </EmptyState>
            ) : (
              items.map((w) => (
                <section className="card" key={w.tombstone_id} data-testid="withdrawn-card" data-kind={w.subject_kind} data-released={w.released_by ? "yes" : "no"}>
                  <div className="card-head">
                    <div>
                      <h2>{w.title ?? w.what}</h2>
                      <p className="small muted">
                        {w.what} · by {w.actor_id}, {formatUtc(w.created_at)}
                      </p>
                    </div>
                    <ToneBadge tone={w.released_by ? "ok" : w.pieces.length ? "bad" : "idle"} testId="withdrawn-state">
                      {w.released_by ? "Pieces released" : w.pieces.length ? `${w.pieces.length} waiting` : "Nothing was made from it"}
                    </ToneBadge>
                  </div>
                  <div className="card-body stack">
                    {w.pieces.length ? (
                      <ul style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid="withdrawn-pieces">
                        {w.pieces.map((x) => (
                          <li key={x.execution_id}>
                            <Link href={`/intelligence/why?execution_id=${x.execution_id}`}>{x.title ?? "Piece without a title"}</Link>
                            <span className="small muted">
                              {" "}
                              · {humanize(x.status).toLowerCase()} · {formatUtc(x.created_at)}
                            </span>
                          </li>
                        ))}
                      </ul>
                    ) : null}
                    {w.approvals_waiting && !w.released_by ? (
                      <p className="small muted">
                        {w.approvals_waiting} {w.approvals_waiting === 1 ? "approval" : "approvals"} cannot be given or used until then.
                      </p>
                    ) : null}
                    {w.released_by ? (
                      <p className="small">
                        Released by {w.released_by}, {w.released_at ? formatUtc(w.released_at) : "time not reported"}.
                      </p>
                    ) : w.subject_kind === "claim_challenge" ? (
                      <p className="small">
                        Somebody doubts this statement. <Link href="/intelligence/claims">Answer it on the claims page.</Link>
                      </p>
                    ) : w.can_release ? (
                      <div>
                        <button type="button" className="btn btn-sm btn-success" disabled={a.busy} onClick={() => setAsk(w)} data-testid="withdrawn-release">
                          Release the pieces
                        </button>
                      </div>
                    ) : w.subject_kind === "approval" ? (
                      <p className="small muted">A withdrawn approval does not come back: ask for a new one.</p>
                    ) : (
                      <p className="small muted">A brand editor other than {w.actor_id} can release these pieces.</p>
                    )}
                  </div>
                </section>
              ))
            )}
            {ask ? (
              <ReasonDialog
                title={`Release the pieces made from "${(ask.title ?? ask.what).slice(0, 90)}"?`}
                confirmLabel="Release"
                tone="success"
                busy={a.busy}
                reasonLabel="Why these pieces are still right (kept in the record)"
                testId="withdrawn-dialog"
                onCancel={() => setAsk(null)}
                onConfirm={(reason) => {
                  const w = ask;
                  setAsk(null);
                  a.run(async () => {
                    await trustApi.release(w.tombstone_id, { brand_id: brand, reason }, ldKey("release"));
                    list.refresh();
                    return "Released. The pieces go on where they stopped; each still needs its own approval.";
                  });
                }}
              >
                <p>The knowledge itself stays withdrawn for new pieces. Add it again, or ask an administrator to put it back, if new pieces should use it.</p>
              </ReasonDialog>
            ) : null}
          </div>
        );
      }}
    </ResourceGate>
  );
}

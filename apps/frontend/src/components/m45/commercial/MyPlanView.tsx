"use client";

/** /plan: a client's own plan, limits, credits and documents (Mission 45, T37 to T40). Never what a supplier costs. */
import Link from "next/link";
import type { InvoiceList, MyPlan } from "../../../contracts/generated";
import { myPlanApi, rupees } from "../../../lib/commercial-client";
import { creditsText } from "../../../lib/credits";
import { formatInt, formatUtc } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { portalKind } from "../../../lib/portal";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError } from "../../m37/common";
import { useShellStatus } from "../../shell/ShellStatus";
import { EmptyState, LoadingState, Notice } from "../../ui/primitives";
import { BrandLimits } from "./BrandLimits";
import { Card, CommercialPage, DataTable } from "./kit";
import { CreditEntries, CreditNumbers, Documents, History, PlanFacts } from "./shared";

export function MyPlanView({ mode }: { mode: ApiMode }) {
  const { portal } = useShellStatus();
  const reads = portalKind(portal.status === "ok" ? portal.data : null) === "client_viewer"; // a read-only account does not open /credits
  return (
    <CommercialPage<MyPlan>
      mode={mode}
      eyebrow="Account"
      title="Plan and credits"
      subtitle="What your plan contains, how many credits you have, and what they were used for."
      load={myPlanApi.plan}
      loadingLabel="Reading your plan…"
    >
      {(r) => {
        const s = r.subscription;
        return (
          <>
            {!s && !r.may_work ? (
              <div data-testid="plan-stopped">
                <Notice tone="bad">
                  <strong>No new paid work can start: there is no subscription.</strong> Ask the platform team to start one, or to allow work without one for a while. Everything that exists can still be read and exported.
                </Notice>
              </div>
            ) : s && !s.works ? (
              <div data-testid="plan-stopped">
                <Notice tone="bad">
                  <strong>No new work can start.</strong>{" "}
                  {s.state === "draft" ? "Your subscription has not started yet." : s.state === "suspended" ? "Your subscription is paused." : "Your subscription has ended."} Pieces that are finished stay here. Please talk to your contact person.
                </Notice>
              </div>
            ) : s?.state === "grace" ? (
              <Notice tone="warn">A payment is late. Work goes on for a few days.</Notice>
            ) : null}
            <Card title="Your plan" testId="my-plan">
              {s ? (
                <div className="card-body">
                  <PlanFacts s={s} showPrice={r.sees_documents} />
                </div>
              ) : (
                <EmptyState title="No subscription" testId="no-subscription">
                  {r.may_work
                    ? `The platform team allows you to work without one${r.exception?.valid_until ? ` until ${formatUtc(r.exception.valid_until)}` : ""}. You work under the limits below, and no credits are needed for a piece.`
                    : "The limits below count again when you have one."}
                </EmptyState>
              )}
              <DataTable
                testId="my-limits"
                caption="Your limits"
                head={["Limit", "In use", "Allowed"]}
                rows={r.limits.map((l) => ({ key: l.limit, cells: [l.text.charAt(0).toUpperCase() + l.text.slice(1), l.in_use === null ? "—" : formatInt(l.in_use), l.allowed === null ? "not set" : formatInt(l.allowed)] }))}
              />
              {r.monthly_credit_limit_microcredits ? <p className="card-body small">Your limit for one month: {creditsText(r.monthly_credit_limit_microcredits)}.</p> : null}
            </Card>
            {s || r.credits.exists ? (
              <Card
                title="Credits"
                testId="my-credits"
                note={r.credit_price ? `One credit costs ${rupees(r.credit_price.micropaisa)}${r.credit_price.status === "EXAMPLE" ? " (only an example, not a real price)" : ""}.` : undefined}
              >
                <div className="card-body">
                  {r.credits.exists && r.credits.available_microcredits === null ? (
                    <p className="small" data-testid="credits-of-the-whole">How many credits your organization has is shown to people who work for all of its brands. The start of a piece checks whether enough are free.</p>
                  ) : (
                    <CreditNumbers w={r.credits} />
                  )}
                  {r.credits.exists && !reads ? (
                    <p className="small mt-1">
                      <Link href="/credits" data-testid="plan-credit-records">Credit records of a brand</Link>: compare open holds with what was made, hold credits for other work, or close a hold.
                    </p>
                  ) : null}
                </div>
                <CreditEntries w={r.credits} own={r.own_brands_only} />
                {r.own_brands_only ? (
                  <p className="card-body small muted" data-testid="own-brands-only">
                    {r.credits.available_microcredits === null ? "" : "The numbers above are for your whole organization. "}The list names only the pieces of the brands you work for.
                  </p>
                ) : null}
              </Card>
            ) : null}
            {s || r.credits.exists ? <BrandLimits mode={mode} load={myPlanApi.brandLimits} save={myPlanApi.setBrandLimit} /> : null}
            {r.sees_documents ? <MyDocuments mode={mode} /> : null}
            {r.sees_documents && r.history.length ? (
              <Card title="What happened to the subscription">
                <History items={r.history} />
              </Card>
            ) : null}
          </>
        );
      }}
    </CommercialPage>
  );
}

function MyDocuments({ mode }: { mode: ApiMode }) {
  const r = useSandbox<InvoiceList>(mode, myPlanApi.invoices);
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="documents-error" />;
  if (!r.state.data) return <LoadingState label="Reading your documents…" rows={1} />;
  return (
    <Card title="Invoices" note="Selling is switched off. These documents are simulated, and nothing has to be paid." testId="my-documents">
      <Documents items={r.state.data.items} empty="There is no document for you yet." />
    </Card>
  );
}

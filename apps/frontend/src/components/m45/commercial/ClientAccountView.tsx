"use client";

/**
 * /platform/commercial/clients/[tenantId]: subscription, credits and documents of one client, with everything a Super Admin
 * can decide about them (Mission 45, T36, T38 to T40). Documents and payments are simulated.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { CreditHold, InvoiceList, InvoiceOut, PlansWithTerms, SubscriptionOut, SubscriptionView, WalletOut } from "../../../contracts/generated";
import { creditsText } from "../../../lib/credits";
import { commercialApi, dayOf, rupeesOfPaisa, typedOf, unitsOf } from "../../../lib/commercial-client";
import { formatUtc } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { intentKey } from "../../../lib/multiclient-client";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError, ActionStatus, useAction } from "../../m37/common";
import { EmptyState, LoadingState } from "../../ui/primitives";
import { BrandLimits } from "./BrandLimits";
import { AskDialog, Card, CommercialPage, DataTable, REASON, SwitchedOff, type Ask } from "./kit";
import { CreditEntries, CreditNumbers, Documents, History, KIND, PlanFacts } from "./shared";

const PERIODS = [["month", "Monthly"], ["year", "Yearly"]] as const;
const micro = (v: string) => unitsOf(v, 6);
const CREDITS: Ask = { name: "credits", label: "Credits", kind: "number", check: (v) => ((micro(v) ?? 0) > 0 ? null : "Write a number above zero.") };

export function ClientAccountView({ mode, tenantId }: { mode: ApiMode; tenantId: string }) {
  const load = useCallback(() => commercialApi.subscription(tenantId), [tenantId]);
  const limits = useCallback(() => commercialApi.brandLimits(tenantId), [tenantId]);
  const clients = useSandbox(mode, commercialApi.clients); // only for the name in the title
  const name = clients.state.data?.items.find((x) => x.tenant_id === tenantId)?.name;
  const [moved, setMoved] = useState(0); // a paid document or a new period changes credits and documents too
  return (
    <CommercialPage<SubscriptionView>
      mode={mode}
      eyebrow="Commercial"
      title={`Plan and credits of ${name ?? "the client"}`}
      subtitle={<>Everything here is recorded with the person and the reason. Client ID: <code>{tenantId}</code></>}
      load={load}
      loadingLabel="Reading the subscription…"
      actions={
        <Link className="btn btn-sm" href="/platform/commercial">
          All clients
        </Link>
      }
    >
      {(r, put, refresh) => (
        <>
          <SwitchedOff />
          <Subscription
            mode={mode}
            tenant={tenantId}
            r={r}
            put={(n) => {
              put(n);
              setMoved((x) => x + 1);
            }}
          />
          <Credits key={`c${moved}`} mode={mode} tenant={tenantId} />
          <BrandLimits key={`b${moved}`} mode={mode} load={limits} save={(brand, b) => commercialApi.setBrandLimit(tenantId, brand, b)} />
          <Papers
            key={`d${moved}`}
            mode={mode}
            tenant={tenantId}
            onPaid={() => {
              refresh();
              setMoved((x) => x + 1);
            }}
          />
        </>
      )}
    </CommercialPage>
  );
}

type Step = "start" | "plan" | "extra" | "end_later" | "keep" | "end_now" | "suspend" | "restore" | "go_on" | "stop";
const STEP: Record<string, [button: string, title: string, text: string]> = {
  end_later: ["End with this period", "End the subscription with this period?", "Work goes on until the period is over."],
  keep: ["Do not end it", "Take the end back?", "The subscription goes on as before."],
  end_now: ["End now", "End the subscription now?", "The period ends at once. A new subscription is needed to begin again."],
  suspend: ["Pause", "Pause the subscription?", "No new work can start until it is resumed. Pieces in work are finished."],
  restore: ["Resume", "Resume the subscription?", "New work can start again."],
  go_on: ["Let the client work without one", "Let the client work without a subscription?", "The client then works under its own limits and uses no credits."],
  stop: ["Stop new work", "Stop new work?", "Without a subscription no new work can start."],
};

function stepsOf(s: SubscriptionOut | null): Step[] {
  if (!s) return ["start"];
  if (s.state === "expired") return ["start", s.after_end === "GO_ON" ? "stop" : "go_on"];
  if (s.state === "suspended") return ["restore", "end_now"];
  if (s.state === "draft") return ["end_now"];
  return ["plan", ...(s.offered_add_ons.length ? (["extra"] as const) : []), s.ends_at_period_end ? "keep" : "end_later", "suspend", "end_now"];
}

function Subscription({ mode, tenant, r, put }: { mode: ApiMode; tenant: string; r: SubscriptionView; put: (r: SubscriptionView) => void }) {
  const s = r.subscription ?? null;
  const decides = !s || s.state === "expired"; // a running or paused subscription decides about the work itself
  const [step, setStep] = useState<Step | null>(null);
  const [history, setHistory] = useState(false);
  const word: Record<string, string> = { start: "Start a subscription", plan: "Change the plan", extra: "Add an extra" };
  return (
    <Card
      title="Subscription"
      testId="client-subscription"
      actions={stepsOf(s).map((k, i) => (
        <button key={k} type="button" className={`btn btn-sm${i === 0 ? " btn-primary" : ""}`} data-testid={`sub-${k}`} onClick={() => setStep(k)}>
          {word[k] ?? STEP[k][0]}
        </button>
      ))}
    >
      {s ? (
        <div className="card-body">
          <PlanFacts s={s} />
        </div>
      ) : (
        <EmptyState title="No subscription" testId="no-subscription">
          {r.may_work ? "The client works under its own limits and uses no credits." : "No new paid work can start. Start a subscription, or allow work without one for a while."}
        </EmptyState>
      )}
      {decides ? <WithoutOne tenant={tenant} r={r} put={put} /> : null}
      <div className="card-body">
        <button type="button" className="btn btn-sm" aria-expanded={history} onClick={() => setHistory(!history)} data-testid="sub-history">
          {history ? "Hide what happened" : "Show what happened"}
        </button>
      </div>
      {history ? <History items={r.history} /> : null}
      {step === "start" || step === "plan" ? <PickPlan mode={mode} tenant={tenant} s={step === "plan" ? s : null} onClose={() => setStep(null)} put={put} /> : null}
      {step === "extra" && s ? (
        <AskDialog
          title="Add an extra"
          confirmLabel="Add it"
          testId="extra-dialog"
          onClose={() => setStep(null)}
          asks={[{ name: "id", label: "Extra", kind: "select", wide: true, options: s.offered_add_ons.map((a) => [a.add_on_id, `${a.name}, ${rupeesOfPaisa(a.price_paisa)}`] as const) }, REASON]}
          onSubmit={async (v) => put(await commercialApi.addOn(tenant, { add_on_id: v.id, reason: v.reason.trim(), expected_version: s.version }))}
        >
          <p>{s.payment_needed ? "An extra with a price counts when its document is paid." : "The extra counts at once. With a price, a draft of a document is made."}</p>
        </AskDialog>
      ) : null}
      {step && STEP[step] && s ? (
        <AskDialog
          title={STEP[step][1]}
          confirmLabel={STEP[step][0]}
          tone={step === "end_now" || step === "suspend" || step === "stop" ? "danger" : "primary"}
          testId="step-dialog"
          onClose={() => setStep(null)}
          asks={[...(step === "end_now" || step === "end_later" ? [{ name: "go_on", label: "After the end the client may work on without a subscription", kind: "check", optional: true } as Ask] : []), REASON]}
          onSubmit={async (v) => put(await commercialApi.act(tenant, { action: step as "keep", go_on_without: v.go_on === "yes", reason: v.reason.trim(), expected_version: s.version }))}
        >
          <p>{STEP[step][2]}</p>
        </AskDialog>
      ) : null}
    </Card>
  );
}

/** The recorded permission to start paid work without a subscription: who gave it, why and until when. */
function WithoutOne({ tenant, r, put }: { tenant: string; r: SubscriptionView; put: (r: SubscriptionView) => void }) {
  const [ask, setAsk] = useState<"give" | "withdraw" | null>(null);
  const e = r.exception;
  const on = e?.state === "in_force";
  const by = e?.origin === "system" ? "recorded by the system, no person decided it" : `given by ${e?.actor_id ?? "a platform administrator"}`;
  return (
    <div className="card-body stack" data-testid="work-exception" data-state={e?.state ?? "none"}>
      <p className="small" style={{ margin: 0 }}>
        <strong>Work without a subscription:</strong>{" "}
        {!on && r.may_work
          ? "allowed, because it was agreed that work goes on after the end."
          : !e
          ? "not allowed."
          : on
            ? `allowed ${e.valid_until ? `until ${formatUtc(e.valid_until)}` : "until it is withdrawn"}, ${by}. Reason: ${e.reason ?? "not recorded"}.`
            : e.state === "withdrawn"
              ? `not allowed. The permission was withdrawn on ${formatUtc(e.recorded_at)}. Reason: ${e.reason ?? "not recorded"}.`
              : e.state === "over"
                ? `not allowed. The permission ended on ${formatUtc(e.valid_until)}.`
                : "not allowed. The permission from before the last subscription no longer counts."}
      </p>
      <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
        <button type="button" className="btn btn-sm" data-testid="exception-give" onClick={() => setAsk("give")}>
          {on ? "Change the permission" : "Allow work without one"}
        </button>
        {on ? (
          <button type="button" className="btn btn-sm" data-testid="exception-withdraw" onClick={() => setAsk("withdraw")}>
            Withdraw the permission
          </button>
        ) : null}
      </div>
      {ask === "give" ? (
        <AskDialog
          title="Allow work without a subscription?"
          confirmLabel="Allow it"
          testId="exception-dialog"
          onClose={() => setAsk(null)}
          asks={[{ name: "days", label: "For how many days", kind: "number", check: (v) => (/^\d+$/.test(v) && +v >= 1 && +v <= 366 ? null : "Write a whole number from 1 to 366.") }, REASON]}
          onSubmit={async (v) => put(await commercialApi.giveException(tenant, { valid_until: new Date(Date.now() + +v.days * 86_400_000).toISOString(), reason: v.reason.trim() }))}
        >
          <p>This client can then start paid work under its own limits, without credits. Your name, the reason and the end are recorded.</p>
        </AskDialog>
      ) : null}
      {ask === "withdraw" ? (
        <AskDialog
          title="Withdraw the permission?"
          confirmLabel="Withdraw it"
          tone="danger"
          testId="exception-dialog"
          onClose={() => setAsk(null)}
          asks={[REASON]}
          onSubmit={async (v) => put(await commercialApi.withdrawException(tenant, v.reason.trim()))}
        >
          <p>No new paid work can start. Pieces in work are finished, and everything can still be read.</p>
        </AskDialog>
      ) : null}
    </div>
  );
}

function PickPlan({ mode, tenant, s, onClose, put }: { mode: ApiMode; tenant: string; s: SubscriptionOut | null; onClose: () => void; put: (r: SubscriptionView) => void }) {
  const plans = useSandbox<PlansWithTerms>(mode, commercialApi.plans);
  if (plans.state.status === "error")
    return (
      <div className="card-body">
        <ActionError error={plans.state.error} testId="plans-error" />
      </div>
    );
  if (!plans.state.data) return <LoadingState label="Reading the plans…" rows={1} />;
  const usable = plans.state.data.items.filter((p) => p.active && p.terms);
  const of = (id: string) => usable.find((p) => p.plan_id === id)?.terms?.terms;
  if (!usable.length)
    return (
      <p className="card-body notice warn" data-testid="no-usable-plan">
        <span>
          No plan has terms yet. Enter them under <Link href="/platform/commercial/prices">Prices and plans</Link> first.
        </span>
      </p>
    );
  return (
    <AskDialog
      title={s ? "Change the plan" : "Start a subscription"}
      confirmLabel={s ? "Change the plan" : "Start"}
      testId="plan-dialog"
      onClose={onClose}
      initial={{ plan_id: usable.find((p) => p.plan_id !== s?.plan_id)?.plan_id ?? usable[0].plan_id, period: s?.billing_period ?? "month" }}
      asks={[
        { name: "plan_id", label: "Plan", kind: "select", options: usable.map((p) => [p.plan_id, p.name] as const) },
        { name: "period", label: "Billed", kind: "select", options: PERIODS, when: (v) => !s || v.when === "period_end" },
        ...(s
          ? [{ name: "when", label: "When", kind: "select", wide: true, options: [["period_end", "With the next period"], ["now", "Now: limits and additional credits at once, the price from the next period"]] } as Ask]
          : ([
              { name: "trial", label: "Begin with the trial of this plan", kind: "check", optional: true, when: (v) => !!of(v.plan_id)?.trial_days },
              { name: "pay", label: "The first document must be paid before work starts (simulated)", kind: "check", optional: true, when: (v) => !v.trial && !!(v.period === "year" ? of(v.plan_id)?.price_year_paisa : of(v.plan_id)?.price_month_paisa) },
            ] as Ask[])),
        REASON,
      ]}
      onSubmit={async (v) => {
        const base = { plan_id: v.plan_id, reason: v.reason.trim() };
        put(
          s
            ? await commercialApi.changePlan(tenant, { ...base, billing_period: (v.when === "now" ? s.billing_period : v.period) as "month", when: v.when as "now", expected_version: s.version })
            : await commercialApi.start(tenant, { ...base, billing_period: v.period as "month", with_trial: v.trial === "yes" && !!of(v.plan_id)?.trial_days, payment_needed: v.pay === "yes" && !v.trial }),
        );
      }}
    >
      {(v) => {
        const t = of(v.plan_id);
        const year = (s && v.when === "now" ? s.billing_period : v.period) === "year";
        return t ? (
          <p data-testid="plan-dialog-facts">
            {rupeesOfPaisa(year ? t.price_year_paisa : t.price_month_paisa)} and {creditsText(year ? t.credits_year_microcredits : t.credits_month_microcredits)} a {year ? "year" : "month"}.
            {t.trial_days ? ` Trial: ${t.trial_days} days with ${creditsText(t.trial_microcredits ?? 0)}.` : ""}
          </p>
        ) : null;
      }}
    </AskDialog>
  );
}

function Credits({ mode, tenant }: { mode: ApiMode; tenant: string }) {
  const load = useCallback(() => commercialApi.credits(tenant), [tenant]);
  const r = useSandbox<WalletOut>(mode, load);
  const [newest, setNewest] = useState<WalletOut | null>(null);
  const [asking, setAsking] = useState<{ what: "give" | "correct" | "refund" | "release"; key: string; hold?: CreditHold } | null>(null);
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="credits-error" />;
  const w = newest ?? r.state.data;
  if (!w) return <LoadingState label="Reading the credits…" rows={1} />;
  const ask = (what: "give" | "correct" | "refund" | "release", hold?: CreditHold) => setAsking({ what, key: intentKey(`credits-${what}`), hold });
  const h = asking?.hold;
  const left = h ? (h.settled_microcredits ?? 0) - h.refunded_microcredits : 0;
  return (
    <Card
      title="Credits"
      testId="client-credits"
      note={w.balanced === false ? <strong data-testid="not-balanced">The balance does not fit the entries. Do not give credits before this is explained.</strong> : !w.exists ? "No credits were ever given, so there is nothing to correct yet. Every change is an entry of its own." : "Every change is an entry of its own. A correction is a new entry."}
      actions={
        <>
          <button type="button" className="btn btn-sm btn-primary" data-testid="credits-give" onClick={() => ask("give")}>
            Give credits
          </button>
          <button type="button" className="btn btn-sm" data-testid="credits-correct" disabled={!w.exists} onClick={() => ask("correct")}>
            Correct
          </button>
        </>
      }
    >
      <div className="card-body">
        <CreditNumbers w={w} />
      </div>
      <DataTable
        testId="credit-holds"
        caption="Credits of the pieces"
        empty="No piece has used credits yet."
        head={["Piece", "Since", "Credits", "State", ""]}
        rows={w.holds.map((x) => ({
          key: x.reservation_id,
          data: { state: x.state },
          cells: [
            <span key="p">
              {x.piece ?? (x.pipeline ? (KIND[x.pipeline] ?? "A piece") : "A piece")}
              <div className="cell-sub">
                {x.used_by_brand_id ?? ""}
                {x.quantity ? ` · up to ${x.quantity}` : ""}
                {x.parent_reservation_id ? " · extra work for a piece" : ""}
              </div>
            </span>,
            formatUtc(x.created_at),
            creditsText(x.amount_microcredits),
            <span key="s">
              {x.state === "RESERVED" ? "Held" : x.state === "SETTLED" ? `Used ${creditsText(x.settled_microcredits ?? 0)}` : "Given back"}
              {x.refunded_microcredits ? <div className="cell-sub">{creditsText(x.refunded_microcredits)} given back later</div> : null}
            </span>,
            x.state === "RESERVED" ? (
              <button key="b" type="button" className="btn btn-sm" data-testid="hold-release" onClick={() => ask("release", x)}>
                Let go
              </button>
            ) : x.state === "SETTLED" && (x.settled_microcredits ?? 0) > x.refunded_microcredits ? (
              <button key="b" type="button" className="btn btn-sm" data-testid="hold-refund" onClick={() => ask("refund", x)}>
                Give back
              </button>
            ) : null,
          ],
        }))}
      />
      <CreditEntries w={w} />
      {asking?.what === "give" ? (
        <AskDialog
          title="Give credits"
          confirmLabel="Give"
          testId="give-dialog"
          onClose={() => setAsking(null)}
          asks={[CREDITS, { name: "kind", label: "As", kind: "select", options: [["promotional", "A gift"], ["manual", "An agreed addition"]] }, { name: "ends", label: "They end on", kind: "date", optional: true, check: (v) => (v > new Date().toISOString().slice(0, 10) ? null : "Choose a later day.") }, REASON]}
          onSubmit={async (v) => setNewest(await commercialApi.give(tenant, { microcredits: micro(v.credits)!, kind: v.kind as "manual", ends_at: v.ends ? `${v.ends}T00:00:00.000Z` : null, reason: v.reason.trim() }, asking.key))}
        />
      ) : asking?.what === "correct" ? (
        <AskDialog
          title="Correct the free credits"
          confirmLabel="Correct"
          testId="correct-dialog"
          onClose={() => setAsking(null)}
          asks={[{ ...CREDITS, label: "Credits more, or with a minus less", check: (v) => (micro(v) ? null : "Write a number, for example -20.") }, REASON]}
          onSubmit={async (v) => setNewest(await commercialApi.correct(tenant, { microcredits: micro(v.credits)!, reason: v.reason.trim() }, asking.key))}
        />
      ) : asking?.what === "refund" && h ? (
        <AskDialog
          title="Give credits back"
          confirmLabel="Give back"
          testId="refund-dialog"
          onClose={() => setAsking(null)}
          initial={{ credits: typedOf(left, 6) }}
          asks={[{ ...CREDITS, hint: `At most ${creditsText(left)}`, check: (v) => ((micro(v) ?? 0) > 0 && micro(v)! <= left ? null : `More than zero and at most ${creditsText(left)}.`) }, REASON]}
          onSubmit={async (v) => setNewest(await commercialApi.refund(tenant, h.reservation_id, { microcredits: micro(v.credits)!, reason: v.reason.trim() }, asking.key))}
        />
      ) : asking?.what === "release" && h ? (
        <AskDialog title="Let the held credits go?" confirmLabel="Let go" testId="release-dialog" onClose={() => setAsking(null)} asks={[REASON]} onSubmit={async (v) => setNewest(await commercialApi.release(tenant, h.reservation_id, v.reason.trim()))}>
          <p>{creditsText(h.amount_microcredits)} become free again. This is refused while the piece is still being made.</p>
        </AskDialog>
      ) : null}
    </Card>
  );
}

function Papers({ mode, tenant, onPaid }: { mode: ApiMode; tenant: string; onPaid: () => void }) {
  const load = useCallback(() => commercialApi.invoices(tenant), [tenant]);
  const r = useSandbox<InvoiceList>(mode, load);
  const [newest, setNewest] = useState<InvoiceList | null>(null);
  const [asking, setAsking] = useState<{ what: "tax" | "discard" | "note"; i: InvoiceOut } | null>(null);
  const a = useAction();
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="documents-error" />;
  const d = newest ?? r.state.data;
  if (!d) return <LoadingState label="Reading the documents…" rows={1} />;
  const act = (fn: () => Promise<InvoiceList>, done: string, after?: () => void) =>
    void a
      .run(async () => {
        setNewest(await fn());
        return done;
      })
      .then((ok) => ok && after?.());
  const b = (id: string, label: string, onClick: () => void) => (
    <button key={id} type="button" className="btn btn-sm" data-testid={`document-${id}`} disabled={a.busy} onClick={onClick}>
      {label}
    </button>
  );
  const i = asking?.i;
  return (
    <Card title="Documents" note="All documents are simulated. A draft can be changed; an issued one never changes and is corrected with a credit note." testId="client-documents">
      {a.done || a.error ? (
        <div className="card-body">
          <ActionStatus a={a} testId="documents" />
        </div>
      ) : null}
      <Documents
        items={d.items}
        empty="No document yet. The first one is drafted when a plan with a price starts."
        actions={(x) =>
          x.status === "DRAFT"
            ? [
                b("tax", "Tax and date", () => setAsking({ what: "tax", i: x })),
                b("issue", "Issue", () => act(() => commercialApi.issue(tenant, x.invoice_id), "The simulated document was issued. It does not change any more.")),
                b("discard", "Discard", () => setAsking({ what: "discard", i: x })),
              ]
            : x.status === "ISSUED" && x.kind === "INVOICE"
              ? [
                  ...(x.payment === "open" || x.payment === "failed" ? [b("pay", "Simulate a payment", () => act(() => commercialApi.askPayment(tenant, x.invoice_id), "A simulated payment waits for an answer."))] : []),
                  ...(x.payment === "waiting"
                    ? [
                        b("paid", "It succeeds", () => act(() => commercialApi.answerPayment(tenant, x.invoice_id, "payment.succeeded"), "The simulated payment succeeded.", onPaid)),
                        b("failed", "It fails", () => act(() => commercialApi.answerPayment(tenant, x.invoice_id, "payment.failed"), "The simulated payment failed.")),
                      ]
                    : []),
                  ...(x.credited_paisa < x.net_paisa ? [b("note", "Credit note", () => setAsking({ what: "note", i: x }))] : []),
                ]
              : null
        }
      />
      {asking?.what === "tax" && i ? (
        <AskDialog
          title="Tax and date of the draft"
          confirmLabel="Save"
          testId="tax-dialog"
          onClose={() => setAsking(null)}
          initial={{ rate: i.tax_rate_percent ?? "", note: i.tax_note ?? "", due: i.due_on ?? "" }}
          asks={[
            { name: "rate", label: "Tax in percent", kind: "number", optional: true, hint: "Empty: nobody decided a tax rate. The application never assumes one.", check: (v) => (/^\d{1,3}(\.\d{1,4})?$/.test(v.trim()) && Number(v) <= 100 ? null : "A number from 0 to 100.") },
            { name: "due", label: "To be paid by", kind: "date", optional: true },
            { name: "note", label: "Note about the tax", optional: true, wide: true, max: 300 },
          ]}
          onSubmit={async (v) => setNewest(await commercialApi.setTax(tenant, i.invoice_id, { tax_rate_percent: v.rate.trim() || null, tax_note: v.note.trim() || null, due_on: v.due || null }))}
        />
      ) : asking?.what === "discard" && i ? (
        <AskDialog title="Discard this draft?" confirmLabel="Discard" tone="danger" testId="discard-dialog" onClose={() => setAsking(null)} asks={[REASON]} onSubmit={async (v) => setNewest(await commercialApi.discard(tenant, i.invoice_id, v.reason.trim()))}>
          <p>It stays in the list as discarded.</p>
        </AskDialog>
      ) : asking?.what === "note" && i ? (
        <AskDialog
          title={`Credit note for ${i.number ?? "this invoice"}`}
          confirmLabel="Draft the credit note"
          testId="note-dialog"
          onClose={() => setAsking(null)}
          initial={{ amount: typedOf(i.net_paisa - i.credited_paisa, 2) }}
          asks={[{ name: "amount", label: "Amount before tax in rupees", kind: "number", check: (v) => ((unitsOf(v, 2) ?? 0) > 0 && unitsOf(v, 2)! <= i.net_paisa - i.credited_paisa ? null : `More than zero and at most ${rupeesOfPaisa(i.net_paisa - i.credited_paisa)}.`) }, REASON]}
          onSubmit={async (v) => setNewest(await commercialApi.creditNote(tenant, i.invoice_id, { net_paisa: unitsOf(v.amount, 2)!, reason: v.reason.trim() }))}
        >
          <p>The invoice of {dayOf(i.issued_at)} stays as it is.</p>
        </AskDialog>
      ) : null}
    </Card>
  );
}

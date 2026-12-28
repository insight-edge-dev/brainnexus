"use client";

/** Parts that the client's own page and the Super Admin's page of a client show in the same way (Mission 45). */
import { useState, type ReactNode } from "react";
import type { InvoiceOut, SubscriptionEvent, SubscriptionOut, WalletOut } from "../../../contracts/generated";
import { DOCUMENT_TEXT, ENTRY_TEXT, EVENT_TEXT, PAYMENT_TEXT, creditsOrUnknown, dayOf, rupeesOfPaisa, say } from "../../../lib/commercial-client";
import { creditsText } from "../../../lib/credits";
import { formatUtc, platformLabel } from "../../../lib/format";
import { KpiCard } from "../../ui/primitives";
import { DataTable, Example } from "./kit";
import { StateBadge } from "./ClientsCreditsView";

export const KIND: Record<string, string> = { whatsapp: "WhatsApp message", static: "Picture", carousel: "Carousel", shorts: "Short video", longform: "Long video", article: "Article" };

const PAPER_EVENT: Record<string, string> = {
  drafted: "Draft made",
  changed: "Tax or date changed",
  issued: "Issued",
  discarded: "Discarded",
  credited: "Credit note issued",
  payment_waiting: "Payment asked for (simulated)",
  payment_failed: "Payment failed (simulated)",
  paid: "Paid (simulated)",
};

export function PlanFacts({ s, showPrice = true }: { s: SubscriptionOut; showPrice?: boolean }) {
  const period = s.billing_period === "year" ? "year" : "month";
  return (
    <dl className="kv" data-testid="plan-facts">
      <dt>Plan</dt>
      <dd>
        <strong data-testid="plan-name">{s.plan_name}</strong> <Example on={s.terms_status === "EXAMPLE"} />
      </dd>
      <dt>State</dt>
      <dd>
        <StateBadge state={s.state} />
        {s.ends_at_period_end ? " It ends with this period." : null}
        {s.state === "grace" && s.grace_until ? ` Work goes on until ${dayOf(s.grace_until)}.` : null}
        {s.state === "draft" ? " It starts when its first document is paid." : null}
        {s.state === "expired" ? (s.after_end === "GO_ON" ? " Work goes on without a subscription." : " No new work can start.") : null}
      </dd>
      <dt>Period</dt>
      <dd>{s.period_start ? `${dayOf(s.period_start)} to ${dayOf(s.period_end)}, one ${period}` : `one ${period}, not started`}</dd>
      {showPrice ? (
        <>
          <dt>Price</dt>
          <dd>
            {rupeesOfPaisa(s.price_paisa)}
            {s.price_paisa !== null ? ` a ${period}` : ""}
          </dd>
        </>
      ) : null}
      <dt>Credits a {period}</dt>
      <dd>
        {creditsText(s.credits_per_period_microcredits)}. Unused ones {s.unused_credits === "stay" ? "stay" : "end with the period"}.
      </dd>
      <dt>Kinds of content</dt>
      <dd>{s.pipelines ? s.pipelines.map((k) => KIND[k] ?? k).join(", ") : "all"}</dd>
      <dt>Platforms</dt>
      <dd>{s.platforms ? s.platforms.map(platformLabel).join(", ") : "all"}</dd>
      <dt>Credits for one piece</dt>
      <dd>
        {Object.entries(s.charges).map(([k, n]) => (
          <div key={k}>
            {KIND[k] ?? k}: {n === null ? "not known" : creditsText(n)}
          </div>
        ))}
      </dd>
      {s.add_ons.length ? (
        <>
          <dt>Extras</dt>
          <dd>{s.add_ons.map((a) => a.name).join(", ")}</dd>
        </>
      ) : null}
      {s.next_plan ? (
        <>
          <dt>Next period</dt>
          <dd data-testid="next-plan">changes to {s.next_plan.plan_name ?? "another plan"}, one {s.next_plan.billing_period}</dd>
        </>
      ) : null}
    </dl>
  );
}

export function History({ items }: { items: SubscriptionEvent[] }) {
  return (
    <DataTable
      testId="subscription-history"
      caption="What happened to the subscription"
      empty="Nothing happened yet."
      head={["When", "What", "State after it"]}
      rows={items.map((e, i) => ({ key: `${e.happened_at}-${i}`, cells: [formatUtc(e.happened_at), say(EVENT_TEXT, e.event), <StateBadge key="s" state={e.to_state} />] }))}
    />
  );
}

export function CreditNumbers({ w }: { w: WalletOut }) {
  return (
    <div className="grid grid-kpi">
      <KpiCard label="Free credits" value={w.exists ? creditsOrUnknown(w.available_microcredits) : "none yet"} icon="receipt" testId="credits-free" />
      <KpiCard label="Held for pieces in work" value={w.exists ? creditsOrUnknown(w.held_microcredits) : "—"} icon="clock" testId="credits-held" />
      <KpiCard label="Used in this period" value={w.used_this_period_microcredits === null ? "—" : creditsOrUnknown(w.used_this_period_microcredits)} icon="activity" testId="credits-used" />
      <KpiCard label="End soon" value={w.ending.length ? creditsText(w.ending[0].microcredits) : "none"} icon="alert" note={w.ending.length ? `on ${dayOf(w.ending[0].ends_at)}` : undefined} />
    </div>
  );
}

/** `own`: the list names only the pieces of the reader's brands, so an empty one says nothing about the others. */
export function CreditEntries({ w, own = false }: { w: WalletOut; own?: boolean }) {
  const signed = (n: number) => (n > 0 ? `+${creditsText(n)}` : creditsText(n));
  return (
    <DataTable
      testId="credit-entries"
      caption="Every change of the credits"
      empty={own ? "No credits have moved for the pieces of your brands yet." : "No credits have moved yet."}
      head={["When", "What", "Free credits", "For"]}
      rows={w.entries.map((e) => ({
        key: e.entry_id,
        data: { kind: e.kind },
        cells: [
          formatUtc(e.created_at),
          <span key="k">
            {ENTRY_TEXT[e.kind] ?? e.kind}
            {e.ends_at ? <div className="cell-sub">end on {dayOf(e.ends_at)}</div> : null}
          </span>,
          e.available_change ? signed(e.available_change) : e.used_change ? `${creditsText(e.used_change)} used` : "no change",
          e.piece ?? e.reason ?? "—",
        ],
      }))}
    />
  );
}

/** The documents, each to be opened; `actions` adds what the Super Admin can do with one. */
export function Documents({ items, actions, empty }: { items: InvoiceOut[]; actions?: (i: InvoiceOut) => ReactNode; empty: string }) {
  const [open, setOpen] = useState<string | null>(null);
  const one = items.find((i) => i.invoice_id === open);
  const name = (i: InvoiceOut) => `${i.kind === "INVOICE" ? "Invoice" : "Credit note"} ${i.number ?? "(no number yet)"}`;
  return (
    <>
      <DataTable
        testId="documents"
        caption="Documents"
        empty={empty}
        head={["Document", "Period", "Amount", "State", "Payment", ""]}
        rows={items.map((i) => ({
          key: i.invoice_id,
          data: { status: i.status, payment: i.payment },
          cells: [
            <span key="n">
              <strong>{name(i)}</strong>
              <div className="cell-sub">Simulated</div>
            </span>,
            i.period_start ? `${dayOf(i.period_start)} to ${dayOf(i.period_end)}` : "—",
            <span key="a">
              {i.total_paisa === null ? `${rupeesOfPaisa(i.net_paisa)} before tax` : rupeesOfPaisa(i.total_paisa)}
              {i.credited_paisa ? <div className="cell-sub">{rupeesOfPaisa(i.credited_paisa)} given back by credit notes</div> : null}
            </span>,
            say(DOCUMENT_TEXT, i.status),
            say(PAYMENT_TEXT, i.payment),
            <span key="b" className="btn-row">
              <button type="button" className="btn btn-sm" aria-expanded={open === i.invoice_id} data-testid="document-open" onClick={() => setOpen(open === i.invoice_id ? null : i.invoice_id)}>
                {open === i.invoice_id ? "Close" : "Open"}
              </button>
              {actions?.(i)}
            </span>,
          ],
        }))}
      />
      {one ? (
        <div className="card-body stack" data-testid="document">
          <h3>{name(one)}</h3>
          <p className="notice warn">
            <span>
              <strong>Simulated document.</strong> It is not an invoice in the sense of the law, and nothing has to be paid.
            </span>
          </p>
          <DataTable
            testId="document-lines"
            caption="Lines"
            head={["For", "Number", "Each", "Amount"]}
            rows={one.lines.map((l, i) => ({ key: String(i), cells: [l.text, l.quantity, rupeesOfPaisa(l.unit_paisa), rupeesOfPaisa(l.amount_paisa)] }))}
          />
          <dl className="kv">
            <dt>Before tax</dt>
            <dd>{rupeesOfPaisa(one.net_paisa)}</dd>
            <dt>Tax</dt>
            <dd data-testid="document-tax">{one.tax_rate_percent === null ? "no tax rate was decided, so none is added" : `${rupeesOfPaisa(one.tax_paisa)} (${Number(one.tax_rate_percent)} %)`}{one.tax_note ? `. ${one.tax_note}` : ""}</dd>
            <dt>Total</dt>
            <dd>{rupeesOfPaisa(one.total_paisa, "not known without a tax rate")}</dd>
            <dt>To pay</dt>
            <dd>{one.kind === "CREDIT_NOTE" || one.payment === "paid" || one.payment === "not_needed" ? "nothing" : rupeesOfPaisa(one.amount_due_paisa)}{one.due_on ? `, by ${one.due_on}` : ""}</dd>
          </dl>
          <DataTable testId="document-events" caption="What happened to it" head={["When", "What"]} rows={one.events.map((e, i) => ({ key: String(i), cells: [formatUtc(e.created_at), say(PAPER_EVENT, e.event)] }))} />
        </div>
      ) : null}
    </>
  );
}

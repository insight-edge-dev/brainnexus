"use client";

/**
 * /credits for a client with credits of its own (Mission 45): the client's wallet, the open holds of the brand with what the records say
 * about them, and the runs that write the wallet. No amount is typed anywhere: a hold names a kind of work and how many, and the approved
 * price does the rest. What a person says was made counts only after a second person approved the run.
 */
import { useState } from "react";
import type { CreditLedgerOut, CreditReconciliationOut, CreditRunCreate, CreditRunResult, CreditWalletOut } from "../../../contracts/generated";
import { ENTRY_TEXT, creditsOrUnknown, say } from "../../../lib/commercial-client";
import { creditsText } from "../../../lib/credits";
import { formatUtc } from "../../../lib/format";
import { usageWriteApi } from "../../../lib/usage-client";
import { OwnRecordsOnly } from "../../ClientReadGate";
import { KpiCard, Notice } from "../../ui/primitives";
import { ItemList, RunCard } from "../../ui/workflow";
import { errText, newKey } from "../../forms/shared";
import { AskDialog, Card, DataTable, type Ask, type Values } from "./kit";

const SAYS: Record<string, string> = {
  GOES_ON: "The work goes on",
  MADE: "It was made",
  NOT_MADE: "Nothing was made",
  UNKNOWN: "No record knows",
};
const SAYS_TONE: Record<string, string> = { GOES_ON: "info", MADE: "ok", NOT_MADE: "ok", UNKNOWN: "warn" };

/** "Print for the fair" → "Print-for-the-fair": the name under which a hold is found again. */
export const holdName = (v: string) => v.trim().replace(/\s+/g, "-");
const NAME = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$/;
const whole = (v: string) => (/^[1-9]\d{0,4}$/.test(v.trim()) ? null : "Write a whole number of at least 1.");

/** Holds that a run made by name, newest first: only these can be closed by a person. What a second person decided already is left out. */
export function namedHolds(runs: CreditRunResult[]): { name: string; unit: string; quantity: number }[] {
  const out = new Map<string, { name: string; unit: string; quantity: number }>();
  const mine = runs.filter((r) => r.wallet_of === "client");
  const closed = new Set(mine.filter((r) => r.approval_decision === "GO").flatMap((r) => (r.ledger_results ?? []).filter((x) => x.decision === "WAITS_FOR_A_PERSON").map((x) => String(x.op_key))));
  for (const r of mine.filter((x) => x.approval_decision !== "REJECTED"))
    for (const x of r.ledger_results ?? [])
      if (x.op === "reserve" && x.decision === "RESERVED" && typeof x.op_key === "string" && !out.has(x.op_key) && !closed.has(`${x.op_key}.end`))
        out.set(x.op_key, { name: x.op_key, unit: String(x.unit ?? ""), quantity: Number(x.quantity ?? 0) });
  return [...out.values()];
}

export function ClientLedger({ w, ledger, recon, runs, unread, block: role, totals, onDone }: { w: CreditWalletOut; ledger: CreditLedgerOut | null; recon: CreditReconciliationOut | null; runs: CreditRunResult[]; unread: string[]; /** what this person's role is missing to write a record, or null */ block: string | null; /** the totals are told to this person */ totals: boolean; onDone: () => void }) {
  const [open, setOpen] = useState<"hold" | "close" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<CreditRunResult | null>(null);
  const block = role ?? (totals ? null : "People who work for all brands of your organization compare, hold and close credits.");
  const work = w.work ?? [];
  const holds = w.open_holds ?? [];
  const priced = work.filter((x) => x.microcredits !== null && x.microcredits !== undefined);
  const names = namedHolds(runs);
  const nameOf = (unit: string) => work.find((x) => x.unit === unit)?.name ?? unit;

  async function send(body: Partial<CreditRunCreate>) {
    const r = await usageWriteApi.submitCreditRun({ brand_id: w.brand_id, trigger: "authorized_request", operations: [], price_changes: [], ...body }, newKey());
    setDone(r);
    onDone();
  }
  async function compare() {
    setBusy(true);
    setError(null);
    try {
      await send({ trigger: "scheduled_reconciliation" });
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const hold: Ask[] = [
    { name: "unit", label: "Kind of work", kind: "select", options: priced.map((x) => [x.unit, `${x.name}: ${creditsText(x.microcredits as number)}`] as const) },
    { name: "quantity", label: "How many", kind: "number", max: 5, check: whole },
    { name: "name", label: "Short name, to find it again", max: 80, wide: true, check: (v) => (NAME.test(holdName(v)) ? null : "Use letters, digits, spaces and - _ . only.") },
  ];
  const close: Ask[] = [
    { name: "name", label: "Hold", kind: "select", wide: true, options: names.map((x) => [x.name, `${x.name}: ${x.quantity} x ${nameOf(x.unit)}`] as const) },
    { name: "what", label: "What became of it", kind: "select", options: [["settle", "It was made"], ["release", "Not made or not needed"]] },
    { name: "quantity", label: "How many were made", kind: "number", max: 5, when: (v) => v.what !== "release", check: whole },
  ];
  const sendHold = (v: Values) => send({ operations: [{ op: "reserve", op_key: holdName(v.name), unit: v.unit, quantity: Number(v.quantity) }] });
  const sendClose = (v: Values) =>
    send({
      operations: [
        v.what === "release"
          ? { op: "release", op_key: `${v.name}.end`.slice(0, 120), reservation_op_key: v.name }
          : { op: "settle", op_key: `${v.name}.end`.slice(0, 120), reservation_op_key: v.name, quantity: Number(v.quantity) },
      ],
    });

  return (
    <div className="stack" data-testid="client-ledger">
      {w.stop ? (
        <Notice tone="warn">
          <span data-testid="client-ledger-stop">Nothing new can be held: {w.stop}.</span>
        </Notice>
      ) : null}
      {totals ? (
        <div className="grid grid-kpi" data-testid="client-ledger-wallet">
          <KpiCard label="Free" value={creditsOrUnknown(w.available_microcredits)} note="Credits of the client, for all its brands" icon="receipt" tone="green" />
          <KpiCard label="Held" value={creditsOrUnknown(w.reserved_microcredits)} note={`${holds.length} open for this brand`} icon="lock" tone="amber" />
          <KpiCard label="Used" value={creditsOrUnknown(w.consumed_microcredits)} note="Since the wallet was opened" icon="activity" />
        </div>
      ) : (
        <Notice tone="info">
          <span data-testid="client-ledger-whole">How many credits your organization has is shown to people who work for all of its brands. The holds and entries below are those of this brand.</span>
        </Notice>
      )}
      {recon && recon.state !== "BALANCED" && recon.state !== "NO_WALLET" ? (
        <Notice tone="bad">
          <span data-testid="client-ledger-unbalanced">The entries of this wallet do not add up to its balance. Nothing is corrected by itself; a platform administrator has to look at it.</span>
        </Notice>
      ) : null}
      {unread.length ? (
        <Notice tone="warn">
          <span data-testid="client-ledger-unread">Could not be read at the moment: {unread.join(", ")}. This does not mean that there are none.</span>
        </Notice>
      ) : null}
      <Card
        title="Open holds of this brand"
        note="Work holds its credits when it starts and closes them when it ends. Where that did not happen, the records of the work are asked."
        testId="client-ledger-holds"
        actions={
          <OwnRecordsOnly>
            <button type="button" className="btn btn-primary" onClick={() => void compare()} disabled={busy || !!block} data-testid="ledger-compare">
              {busy ? "Comparing…" : "Compare with the records"}
            </button>
            <button type="button" className="btn" onClick={() => setOpen("hold")} disabled={!!block || !!w.stop || priced.length === 0} data-testid="ledger-hold">
              Hold credits
            </button>
            {names.length ? (
              <button type="button" className="btn" onClick={() => setOpen("close")} disabled={!!block} data-testid="ledger-close">
                Say what was made
              </button>
            ) : null}
          </OwnRecordsOnly>
        }
      >
        <OwnRecordsOnly>
          {block || (!w.stop && priced.length === 0) ? (
            <p className="card-body small muted" data-testid="ledger-missing">
              {block ?? "Credits can be held by hand as soon as the platform team has approved a price for a kind of work. Comparing works without it."}
            </p>
          ) : null}
        </OwnRecordsOnly>
        <DataTable
          testId="ledger-open"
          caption="Open holds and what the records say"
          empty="Nothing is held for this brand."
          head={["For", "Held", "The records say", "Will be used"]}
          rows={holds.map((h) => ({
            key: h.hold_id,
            data: { says: h.says },
            cells: [
              h.quantity ? `${h.quantity} x ${h.piece}` : h.piece,
              creditsText(h.amount_microcredits),
              <span key="s">
                <span className={`badge badge-${SAYS_TONE[h.says]}`}>{SAYS[h.says]}</span> <span className="muted small">{h.why}</span>
              </span>,
              h.says === "MADE" ? creditsText(h.used_microcredits) : h.says === "NOT_MADE" ? "nothing, it comes back" : "not known yet",
            ],
          }))}
        />
        {error ? (
          <div className="card-body">
            <Notice tone="bad">{error}</Notice>
          </div>
        ) : null}
        {done ? (
          <div className="card-body" role="status" data-testid="ledger-done">
            <Notice tone={done.status === "AWAITING_APPROVAL" ? "ok" : "warn"}>
              {done.failure_message ?? ((done.ledger_results ?? []).length ? (done.ledger_results ?? []).map((x) => String(x.text ?? "")).join(". ") : "Nothing had to be written.")}
              {done.approval_id ? " Another person confirms this record under Approvals." : null}
            </Notice>
          </div>
        ) : null}
      </Card>
      <Card
        title="What work uses"
        note={w.price_version ? `Credits for work outside a finished piece, approved price version ${w.price_version}.` : "Credits for work outside a finished piece. No price is approved yet."}
        testId="client-ledger-price"
      >
        <DataTable
          testId="ledger-price"
          caption="Credits for each kind of work"
          head={["Kind of work", "Credits"]}
          rows={work.map((x) => ({
            key: x.unit,
            cells: [x.name, x.microcredits === null || x.microcredits === undefined ? <span key="n" className="muted">no approved price, it cannot be ordered</span> : creditsText(x.microcredits)],
          }))}
        />
      </Card>
      <Card title="Entries for this brand" note="Newest first. An entry never changes; a correction is a new one." testId="client-ledger-entries">
        <DataTable
          testId="ledger-entries"
          caption="Entries of the wallet for this brand"
          empty={ledger ? "No entry for this brand yet." : unread.includes("entries") ? "The entries could not be read." : "Loading…"}
          head={["When", "What", "Free", "Held", "Used", "Reason"]}
          rows={[...(ledger?.items ?? [])].reverse().map((e) => ({
            key: e.transaction_id,
            data: { kind: e.kind },
            cells: [e.created_at ? formatUtc(e.created_at) : "—", say(ENTRY_TEXT, e.kind), creditsText(e.available_delta), creditsText(e.reserved_delta), creditsText(e.consumed_delta), e.reason],
          }))}
        />
      </Card>
      {runs.map((r) => (
        <RunCard key={r.execution_id} run={{ ...r, approval_id: r.approval_id ?? null }} testId="w30-run" title={r.wallet_of === "client" ? "Credits compared and written" : "Run with test credits"} approvalWhat="this record of the client's credits" stepsFallback={<></>}>
          <ItemList
            testId="ledger-run-lines"
            none="Nothing had to be written."
            items={[...(r.ledger_results ?? []).map((x) => (typeof x.text === "string" ? x.text : say({}, String(x.decision ?? "")))), ...(r.held ?? []).map((x) => `Open: ${x}`)]}
          />
        </RunCard>
      ))}
      {open === "hold" ? <AskDialog title="Hold credits for work" asks={hold} confirmLabel="Hold them" testId="ledger-hold-dialog" onClose={() => setOpen(null)} onSubmit={sendHold}><p className="muted">For work that is not ordered in this application. The credits follow from the approved price; nobody types an amount.</p></AskDialog> : null}
      {open === "close" ? <AskDialog title="Say what was made" asks={close} confirmLabel="Send for approval" testId="ledger-close-dialog" onClose={() => setOpen(null)} onSubmit={sendClose}><p className="muted">This counts after another person approved it. What was not made comes back to the client.</p></AskDialog> : null}
    </div>
  );
}

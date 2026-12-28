"use client";

/** Licences and registrations of one client: what is stated about them. Another client never sees them (PROPOSED ADR-0081). */
import { useCallback, useMemo, useState } from "react";
import type { FinanceRecordsOut, Licence } from "../../contracts/generated";
import { allCountries, financeApi, instrumentName, KINDS } from "../../lib/finance-client";
import { regionName } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Choice, Confirmed, OnRecord, Several, Text } from "./parts";

const EMPTY = { country: "", holder: "", what: "", number: "", authority: "", register_url: "", kinds: [] as string[], asset_classes: [] as string[] };

export function Licences({ mode, tenant, classes }: { mode: ApiMode; tenant?: string | null; classes: string[] }) {
  const load = useCallback(() => financeApi.records("licence", tenant), [tenant]);
  const s = useSandbox<FinanceRecordsOut>(mode, load);
  const [now, setNow] = useState<FinanceRecordsOut | null>(null);
  const [open, setOpen] = useState(false);
  const [f, setF] = useState(EMPTY);
  const [end, setEnd] = useState("");
  const [name, setName] = useState("");
  const [ok, setOk] = useState(false);
  const a = useAction();
  const countries = useMemo(() => [["", "Choose"] as const, ...allCountries().map((c) => [c.code, c.name] as const)], []);
  const set = (x: Partial<typeof f>) => setF((o) => ({ ...o, ...x }));
  const save = (confirm: boolean) =>
    void a.run(async () => {
      setNow(await financeApi.licence({ value: f as Licence, confirm, full_name: name.trim() || null, ends_on: end || null, tenant_id: tenant ?? null }));
      setOpen(false);
      setF(EMPTY);
      setOk(false);
      return confirm ? "On record." : "Saved as a draft. It counts for nothing yet.";
    });
  return (
    <SectionGate state={s.state} retry={s.retry} what="The licences" testId="licences-gate">
      {(first) => {
        const d = now ?? first;
        return (
          <div className="stack" data-testid="licences">
            <p className="small" style={{ margin: 0 }}>Signals, recommendations and financial promotions need the licence or registration of a responsible person or company in every country they are meant for. We keep what you state and do not check it.</p>
            {d.items.map((x) => {
              const v = (x.in_force ?? x.newest).value as unknown as Licence;
              return (
                <OnRecord key={x.subject_key} kind="licence" tenant={tenant} s={x} title={`${v.holder}, ${regionName(v.country)}`} onDone={setNow} testId="licence" onEdit={() => (setF({ ...EMPTY, ...v }), setOpen(true))}>
                  <span className="small">{v.what}, number {v.number}, {v.authority}. <a href={v.register_url} target="_blank" rel="noreferrer">Public register</a></span>
                </OnRecord>
              );
            })}
            {d.items.length ? null : <p className="small muted" style={{ margin: 0 }} data-testid="licences-none">No licence is on record.</p>}
            {open ? (
              <form className="stack" data-testid="licence-form" aria-label="A licence or registration" onSubmit={(e) => e.preventDefault()}>
                <div className="form-grid">
                  <Choice label="Country" value={f.country} options={countries} onChange={(country) => set({ country })} testId="licence-country" />
                  <Text label="Responsible person or company" value={f.holder} onChange={(holder) => set({ holder })} max={200} testId="licence-holder" />
                  <Text label="Kind of licence or registration" value={f.what} onChange={(what) => set({ what })} max={200} testId="licence-what" />
                  <Text label="Number" value={f.number} onChange={(number) => set({ number })} max={110} testId="licence-number" />
                  <Text label="Authority" value={f.authority} onChange={(authority) => set({ authority })} max={200} testId="licence-authority" />
                  <Text label="Address of the public register" type="url" value={f.register_url} onChange={(register_url) => set({ register_url })} max={500} testId="licence-register" />
                  <Several legend="It covers" options={KINDS} value={f.kinds} onChange={(kinds) => set({ kinds })} testId="licence-kinds" />
                  <Several legend="For these instruments" options={classes.map((c) => [c, instrumentName(c)] as const)} value={f.asset_classes} onChange={(asset_classes) => set({ asset_classes })} testId="licence-classes" />
                </div>
                <Confirmed statement={d.statement} busy={a.busy} name={name} onName={setName} ok={ok} onOk={setOk} onSave={save} onClose={() => setOpen(false)}>
                  <Text label="Ends on (may stay empty)" type="date" value={end} onChange={setEnd} testId="finance-end" />
                </Confirmed>
              </form>
            ) : (
              <div className="btn-row"><button type="button" className="btn" onClick={() => (setF(EMPTY), setOpen(true))} data-testid="licence-open">Add a licence or registration</button></div>
            )}
            <ActionStatus a={a} testId="licence" />
          </div>
        );
      }}
    </SectionGate>
  );
}

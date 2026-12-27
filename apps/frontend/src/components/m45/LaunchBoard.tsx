"use client";

/**
 * The launch of a client: its brands, their properties and what is still open (Mission 45, T16). Every answer is stored as a
 * draft when it is given, so the page can be left at any time and goes on where it was. Used on /onboarding and in the
 * workspace under Properties.
 */
import { useCallback, useEffect, useId, useState } from "react";
import type { ClientLaunch, PropertyIn } from "../../contracts/generated";
import { brandIdOf, launchApi } from "../../lib/launch-client";
import type { ApiMode } from "../../lib/mode";
import { clientsApi } from "../../lib/multiclient-client";
import { KIND_MARK } from "../../lib/property-kind";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, useAction, type WorkspaceScope } from "../m37/common";
import { EmptyState, LoadingState } from "../ui/primitives";
import { PlacesMap } from "../m46/PlacesMap";
import { BrandBasics } from "./BrandBasics";
import { BrandFormCheck } from "./BrandFormCheck";
import { Field, SaveRow, useErrors } from "./fields";
import { PropertyBadge, PropertySteps } from "./PropertySteps";
import { ExportButton } from "./ExportButton";

/** Give it the client as `key`: what is open belongs to one client. */
export function LaunchBoard({ mode, scope, withForm = false, accessChanges = 0 }: { mode: ApiMode; scope: WorkspaceScope; withForm?: boolean; accessChanges?: number }) {
  const tid = scope.tenantId as string;
  const load = useCallback(() => launchApi.launch(tid), [tid]);
  const got = useSandbox<ClientLaunch>(mode, load);
  const { refresh } = got;
  useEffect(() => { if (accessChanges) refresh(); }, [accessChanges, refresh]); // somebody's access can close an open point
  const [picked, setPicked] = useState<string | null>(null);
  const [adding, setAdding] = useState<string | null>(null); // "brand", or the brand a property is added to
  const [archived, setArchived] = useState(false);
  const [basics, setBasics] = useState<string | null>(null); // the brand whose own settings are open
  const [form, setForm] = useState(false);
  const a = useAction();
  const l = got.state.data?.tenant_id === tid ? got.state.data : null;
  if (got.state.status === "error" && !l)
    return (
      <div className="stack" data-testid="launch-error">
        <ActionError error={got.state.error} />
        <div><button type="button" className="btn btn-sm" onClick={got.retry}>Try again</button></div>
      </div>
    );
  if (!l) return <LoadingState label="Loading the launch…" rows={4} />;
  const brands = l.brands.filter((b) => b.status !== "archived");
  const props = l.properties.filter((p) => archived || p.status !== "archived");
  const waiting = props.filter((p) => p.status === "requested" && p.requested_by !== scope.actorId);
  const current = picked ?? props.find((p) => p.status === "draft" && p.brand_id === scope.brandId)?.property_id ?? props.find((p) => p.status === "draft")?.property_id ?? null;
  const full = l.max_brands !== null && brands.length >= l.max_brands;
  const added = (id: string, text: string) => {
    setAdding(null);
    setPicked(id);
    void a.run(async () => text);
    got.refresh();
    scope.client.refresh();
  };
  return (
    <div className="stack" data-testid="launch-board">
      <section className="card" aria-labelledby="launch-h">
        <div className="card-head">
          <div>
            <h2 id="launch-h">Brands and properties</h2>
            <p>
              A property is one page or channel of a brand. Everything new is a draft and switched off. You can leave at any time and go on later.
            </p>
          </div>
          <div className="btn-row">
            <ExportButton tid={tid} what="properties" brandId={null} month={null} label="Download the list" />
            {l.may_edit ? <button type="button" className="btn btn-primary" data-testid="add-brand" disabled={full} onClick={() => setAdding("brand")}>Add a brand</button> : null}
          </div>
        </div>
        <div className="card-body stack">
          {full && l.may_edit ? <p className="small muted" style={{ margin: 0 }}>{l.max_brands === 1 ? "The plan allows one brand, and it is used." : `The plan allows ${l.max_brands} brands, and all are used.`} The platform administrator can raise the limit.</p> : null}
          {waiting.length ? <p data-testid="launch-waiting" style={{ margin: 0 }}><strong>{waiting.length === 1 ? "One property waits" : `${waiting.length} properties wait`} for activation:</strong> {waiting.map((p) => p.name).join(", ")}</p> : null}
          {adding === "brand" ? <BrandForm tid={tid} onCancel={() => setAdding(null)} onDone={(id, name) => added(`${id}-main`, `The brand ${name} is there, with its first property as a draft.`)} /> : null}
          {brands.length === 0 ? <EmptyState title="No brand yet" testId="launch-empty">{l.may_edit ? "Add the first brand to begin." : "An administrator adds the first brand."}</EmptyState> : null}
          {brands.map((b) => {
            const mine = props.filter((p) => p.brand_id === b.brand_id);
            return (
              <div key={b.brand_id} data-testid="launch-brand" data-brand={b.brand_id}>
                <div className="btn-row" style={{ justifyContent: "space-between" }}>
                  <h3 style={{ margin: 0 }}>{b.name}</h3>
                  <div className="btn-row">
                    <button type="button" className="btn btn-sm" data-testid="open-basics" aria-expanded={basics === b.brand_id} onClick={() => setBasics(basics === b.brand_id ? null : b.brand_id)}>{basics === b.brand_id ? "Close the brand settings" : "Voice, look and plan"}</button>
                    {l.may_edit ? <button type="button" className="btn btn-sm" data-testid="add-property" onClick={() => setAdding(b.brand_id)}>Add a property</button> : null}
                  </div>
                </div>
                {basics === b.brand_id ? <BrandBasics mode={mode} tid={tid} brandId={b.brand_id} can={l.may_edit} actorId={scope.actorId} /> : null}
                {adding === b.brand_id ? <PropertyForm tid={tid} brandId={b.brand_id} others={l.properties} onCancel={() => setAdding(null)} onDone={(id, name) => added(id, `${name} is there as a draft.`)} /> : null}
                {mine.length === 0 ? <p className="small muted">No property yet.</p> : (
                  <ul className="list">
                    {mine.map((p) => (
                      <li key={p.property_id} className="list-row" data-testid="launch-property" data-property={p.property_id} data-status={p.status}>
                        <button type="button" className="btn btn-ghost" aria-current={current === p.property_id ? "true" : undefined} data-testid="open-property" onClick={() => setPicked(p.property_id)}>{p.name}</button>
                        <span className="small muted">{KIND_MARK[p.kind] ? `${KIND_MARK[p.kind]} · ` : ""}{p.status === "active" || p.status === "archived" ? "" : p.missing.length === 0 ? "nothing open" : p.missing.length === 1 ? "one point open" : `${p.missing.length} points open`}</span>
                        <PropertyBadge status={p.status} />
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            );
          })}
          {l.properties.some((p) => p.status === "archived") ? <label className="check-row small"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Show archived properties</label> : null}
          <PlacesMap key={tid} mode={mode} tid={tid} stamp={`${l.properties.map((p) => p.version).join("-")}`} />
          <ActionStatus a={a} testId="launch" />
        </div>
      </section>
      {current ? <PropertySteps key={current} mode={mode} tid={tid} propertyId={current} tenantParam={scope.tenantParam} actorId={scope.actorId} accessChanges={accessChanges} onChanged={got.refresh} /> : props.length ? <p className="muted" data-testid="pick-one">Choose a property above to see or change it.</p> : null}
      {withForm && scope.brandId ? (
        <section className="card card-pad stack" aria-labelledby="form-h">
          <h2 id="form-h">Or answer one form and have it checked</h2>
          <p style={{ margin: 0 }}>The answers are checked, another person decides about them, and then they appear above as a draft.</p>
          <div><button type="button" className="btn" aria-expanded={form} data-testid="form-open" onClick={() => setForm(!form)}>{form ? "Close the form" : "Open the form"}</button></div>
          {form ? <BrandFormCheck key={scope.brandId} mode={mode} scope={scope} properties={l.properties} onOpen={setPicked} /> : null}
        </section>
      ) : null}
    </div>
  );
}

function BrandForm({ tid, onCancel, onDone }: { tid: string; onCancel: () => void; onDone: (id: string, name: string) => void }) {
  const id = useId();
  const [name, setName] = useState("");
  const a = useAction();
  const bid = brandIdOf(tid, name);
  const { shown, wrong, submit } = useErrors({ name: bid ? null : name.trim() ? "Use at least one letter or digit from a to z; the name can be changed later." : "Write the name of the brand." });
  return (
    <form
      className="card card-pad stack"
      data-testid="brand-form"
      noValidate
      onSubmit={(e) => submit(e, () => void a.run(async () => { await clientsApi.addBrand(tid, { brand_id: bid, name: name.trim() }); onDone(bid, name.trim()); }))}
    >
      <Field id={`${id}-n`} label="Name of the brand" error={shown.name}><input id={`${id}-n`} className="input" data-testid="new-brand-name" autoFocus value={name} maxLength={120} onChange={(e) => setName(e.target.value)} /></Field>
      <div className="btn-row">
        <SaveRow can busy={a.busy} wrong={wrong} label="Add" testId="new-brand-save" />
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
      </div>
      <ActionStatus a={a} testId="new-brand" />
    </form>
  );
}

function PropertyForm({ tid, brandId, others, onCancel, onDone }: { tid: string; brandId: string; others: ClientLaunch["properties"]; onCancel: () => void; onDone: (id: string, name: string) => void }) {
  const id = useId();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<NonNullable<PropertyIn["kind"]>>("branded");
  const [from, setFrom] = useState("");
  const a = useAction();
  const { shown, wrong, submit } = useErrors({ name: name.trim().length < 2 ? "Give the property a name of at least two letters." : null });
  return (
    <form
      className="card card-pad stack"
      data-testid="property-form"
      noValidate
      onSubmit={(e) => submit(e, () => void a.run(async () => { const r = await launchApi.create(tid, brandId, { name: name.trim(), kind, ...(from ? { copy_from: from } : {}) }); onDone(r.property_id, r.name); }))}
    >
      <div className="form-grid">
        <Field id={`${id}-n`} label="Name" error={shown.name}><input id={`${id}-n`} className="input" data-testid="new-property-name" autoFocus value={name} maxLength={120} onChange={(e) => setName(e.target.value)} /></Field>
        <div className="field"><label htmlFor={`${id}-k`}>Type</label><select id={`${id}-k`} className="select" data-testid="new-property-kind" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}><option value="branded">Branded</option><option value="generic">Generic: a page of its own</option><option value="adjacent">Neighbouring: about a subject next to the brand&apos;s</option></select></div>
        <div className="field">
          <label htmlFor={`${id}-c`}>Start with the settings of</label>
          <select id={`${id}-c`} className="select" data-testid="new-property-copy" value={from} onChange={(e) => setFrom(e.target.value)}>
            <option value="">Nothing: begin empty</option>
            {others.filter((p) => p.status !== "archived").map((p) => <option key={p.property_id} value={p.property_id}>{p.brand_name}: {p.name}</option>)}
          </select>
          <span className="field-hint">Copies languages, regions, goals and rights. People, addresses, accounts and switches are never copied.</span>
        </div>
      </div>
      <div className="btn-row">
        <SaveRow can busy={a.busy} wrong={wrong} label="Add" testId="new-property-save" />
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
      </div>
      <ActionStatus a={a} testId="new-property" />
    </form>
  );
}

"use client";

/**
 * /platform/provider-selection: the Super Admin chooses which provider writes, narrates and presents, for the platform,
 * a client, a brand, or by language, content type and length (Mission 43, operator OP-11, beyond RC4; sandbox,
 * pre-T00). The most specific selection wins; "Check a piece" shows which one decides. Choosing a provider activates
 * nothing and approves no spending.
 */
import Link from "next/link";
import { Fragment, useCallback, useId, useState } from "react";
import type { ProviderChoice, ProviderSelectionList, ProviderSelectionOut, ProviderSelectionPreview } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { clientsApi, platformApi, type ClientOut } from "../../lib/multiclient-client";
import { choiceName, conditionText, CONTENT_TYPES, languageName, LANGUAGES, providerSelectionApi, selectionText, settingName, sourceText, STEPS, toggleMay, type StepKey } from "../../lib/provider-selection-client";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { useActorRoles } from "../forms/shared";
import { ActionStatus, ConnectedOnly, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { PeoplePicker } from "../m44/PeoplePicker";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

const PEOPLE = ["avatar", "voice_en", "voice_hi"] as const;
const ADMIN = { anyOf: ["platform_admin"], what: "Choosing providers" } as const;

function Header() {
  return (
    <PageHeader
      eyebrow="Platform · Super Admin"
      title="Provider selection"
      subtitle="Choose who writes, narrates and presents each piece, and what each client may choose itself. Set it for everyone, one client, one brand, or only for a language, content type or length. The most specific choice wins."
      actions={
        <Link className="btn btn-sm" href="/avatar-studio/preferences" data-testid="open-studio">
          Open the Avatar &amp; Voice Studio
        </Link>
      }
    />
  );
}

export function ProviderSelectionView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Provider selection" />
      </>
    );
  return <Connected mode={mode} />;
}

interface Draft {
  id: string | null;
  version: number;
  name: string;
  tenant_id: string;
  brand_id: string;
  language: string;
  content_type: string;
  min_seconds: string;
  max_seconds: string;
  steps: Partial<Record<StepKey, string>>;
  voices: Record<string, string>;
  avatar: string;
  may: Record<string, string[]>;
}
const EMPTY: Draft = { id: null, version: 0, name: "", tenant_id: "", brand_id: "", language: "", content_type: "", min_seconds: "", max_seconds: "", steps: {}, voices: {}, avatar: "", may: {} };

const draftOf = (r: ProviderSelectionOut): Draft => ({
  id: r.rule_id,
  version: r.version,
  name: r.name,
  tenant_id: r.tenant_id ?? "",
  brand_id: r.brand_id ?? "",
  language: r.language ?? "",
  content_type: r.content_type ?? "",
  min_seconds: r.min_seconds ? String(r.min_seconds) : "",
  max_seconds: r.max_seconds ? String(r.max_seconds) : "",
  steps: Object.fromEntries(STEPS.map(({ key }) => [key, r.selection[key] ?? ""])) as Draft["steps"],
  voices: { ...(r.selection.voices ?? {}) },
  avatar: r.selection.avatar ?? "",
  may: { ...(r.selection.client_may ?? {}) },
});

function choiceOf(d: Draft): ProviderChoice {
  const voices = Object.fromEntries(Object.entries(d.voices).filter(([, v]) => v.trim()).map(([k, v]) => [k, v.trim()]));
  return { ...Object.fromEntries(STEPS.filter(({ key }) => d.steps[key]).map(({ key }) => [key, d.steps[key]])), voices, ...(d.avatar ? { avatar: d.avatar } : {}), ...(Object.keys(d.may).length ? { client_may: d.may } : {}) } as ProviderChoice;
}

function useBrands(mode: ApiMode, tenantId: string): ClientOut["brands"] {
  const load = useCallback(() => (tenantId ? clientsApi.get(tenantId) : Promise.resolve(null)), [tenantId]);
  const res = useSandbox<ClientOut | null>(mode, load);
  return res.state.data?.tenant_id === tenantId ? res.state.data.brands ?? [] : [];
}

function Select({ label, value, onChange, options, any, disabled, testId }: { label: string; value: string; onChange: (v: string) => void; options: readonly { value: string; label: string }[]; any: string; disabled?: boolean; testId?: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} className="select" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} data-testid={testId}>
        <option value="">{any}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}

function Seconds({ label, value, onChange, disabled }: { label: string; value: string; onChange: (v: string) => void; disabled?: boolean }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} className="input" type="number" min={1} max={86400} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function Connected({ mode }: { mode: ApiMode }) {
  const [showRetired, setShowRetired] = useState(false);
  const loadList = useCallback(() => providerSelectionApi.list(showRetired), [showRetired]);
  const list = useSandbox<ProviderSelectionList>(mode, loadList);
  const loadClients = useCallback(() => platformApi.clients({ limit: 100 }), []);
  const clients = useSandbox(mode, loadClients);
  const block = roleBlock(useActorRoles(mode), ADMIN);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [dialog, setDialog] = useState<{ kind: "save" } | { kind: "retire"; row: ProviderSelectionOut } | null>(null);
  const a = useAction();
  const brands = useBrands(mode, draft.tenant_id);
  const nameId = useId();
  const voiceId = useId();
  const refresh = list.refresh;

  const set = (patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch }));
  const choice = choiceOf(draft);
  const chosen = STEPS.some(({ key }) => choice[key]) || Object.keys(choice.voices ?? {}).length > 0 || !!draft.avatar || Object.keys(draft.may).length > 0;
  const editing = draft.id !== null;
  const num = (v: string) => (v ? Number(v) : null);

  const save = (reason: string) => {
    setDialog(null);
    void a
      .run(async () => {
        if (draft.id) {
          await providerSelectionApi.update(draft.id, { expected_version: draft.version, name: draft.name.trim(), selection: choice, reason });
          return `Saved “${draft.name.trim()}”.`;
        }
        await providerSelectionApi.create({
          name: draft.name.trim(),
          tenant_id: draft.tenant_id || null,
          brand_id: draft.brand_id || null,
          language: draft.language || null,
          content_type: draft.content_type || null,
          min_seconds: num(draft.min_seconds),
          max_seconds: num(draft.max_seconds),
          selection: choice,
          reason,
        });
        return `Added “${draft.name.trim()}”.`;
      })
      .then((ok) => {
        if (ok) setDraft(EMPTY);
        refresh();
      });
  };

  return (
    <ResourceGate resources={[list, clients]} header={<Header />} loadingLabel="Loading provider selections…" rows={3}>
      {() => {
        const data = list.state.data as ProviderSelectionList;
        const orgs = (clients.state.data?.items ?? []).map((c) => ({ value: c.tenant_id, label: c.display_name ?? c.tenant_id }));
        const nameOf = (t: string) => orgs.find((o) => o.value === t)?.label ?? t;
        return (
          <>
            <Header />
            <Notice tone="info">Choosing a provider does not switch it on. A paid request still needs an activated provider, an approved budget and recorded consent. Test runs always use the simulated provider.</Notice>
            <RoleNote reason={block} testId="ps-role-note" />
            <ActionStatus a={a} testId="ps-action" />

            <section className="card section" aria-labelledby="ps-list-h">
              <div className="card-head">
                <div>
                  <h2 id="ps-list-h">Current choices</h2>
                  <p className="small muted">Without a choice here, OpenAI writes and narrates and HeyGen presents.</p>
                </div>
                <label className="small">
                  <input type="checkbox" checked={showRetired} onChange={(e) => setShowRetired(e.target.checked)} data-testid="ps-show-retired" /> Show retired
                </label>
              </div>
              {data.items.length === 0 ? (
                <EmptyState icon="plug" title="No choices yet." testId="ps-empty">
                  Every piece uses the built-in default. Add a choice below.
                </EmptyState>
              ) : (
                <div className="table-wrap">
                  <table data-testid="ps-table">
                    <thead>
                      <tr>
                        <th scope="col">Name</th>
                        <th scope="col">For</th>
                        <th scope="col">Applies to</th>
                        <th scope="col">Choice</th>
                        <th scope="col">Last change</th>
                        <th scope="col">
                          <span className="sr-only">Actions</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.items.map((r) => (
                        <tr key={r.rule_id} data-testid="ps-row" data-status={r.status}>
                          <th scope="row" className="cell-title">
                            {r.name}
                            {r.status === "retired" ? <div className="cell-sub">retired</div> : null}
                          </th>
                          <td>
                            {r.tenant_id ? nameOf(r.tenant_id) : "Every client"}
                            {r.brand_id ? <div className="cell-sub">brand {r.brand_id}</div> : null}
                          </td>
                          <td>{conditionText(r)}</td>
                          <td style={{ minWidth: 220 }}>{selectionText(r.selection)}</td>
                          <td>
                            {formatUtc(r.updated_at)}
                            <div className="cell-sub">
                              {r.updated_by} · {r.reason}
                            </div>
                          </td>
                          <td>
                            {r.status === "active" ? (
                              <span className="row">
                                <button type="button" className="btn btn-sm" disabled={!!block || a.busy} onClick={() => setDraft(draftOf(r))} data-testid="ps-edit">
                                  Edit
                                </button>
                                <button type="button" className="btn btn-sm btn-danger" disabled={!!block || a.busy} onClick={() => setDialog({ kind: "retire", row: r })} data-testid="ps-retire">
                                  Retire
                                </button>
                              </span>
                            ) : null}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <div className="stack section">
              <section className="card" aria-labelledby="ps-form-h">
                <div className="card-head">
                  <div>
                    <h2 id="ps-form-h">{editing ? `Edit “${draft.name}”` : "Add a choice"}</h2>
                    <p className="small muted">{editing ? "Who and what it applies to is fixed. Retire it and add a new one to change that." : "Leave a field open to apply the choice to everything."}</p>
                  </div>
                </div>
                <form
                  className="card-body stack"
                  data-testid="ps-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (draft.name.trim() && chosen) setDialog({ kind: "save" });
                  }}
                >
                  <div className="field">
                    <label htmlFor={nameId}>Name</label>
                    <input id={nameId} className="input" required maxLength={60} pattern="[A-Za-z0-9][A-Za-z0-9 ._\-]*" value={draft.name} onChange={(e) => set({ name: e.target.value })} data-testid="ps-name" />
                  </div>
                  <div className="form-grid">
                    <Select label="Client" any="Every client" value={draft.tenant_id} options={orgs} disabled={editing} onChange={(v) => set({ tenant_id: v, brand_id: "" })} testId="ps-client" />
                    <Select label="Brand" any="Every brand" value={draft.brand_id} options={(brands ?? []).map((b) => ({ value: b.brand_id, label: b.name ?? b.brand_id }))} disabled={editing || !draft.tenant_id} onChange={(v) => set({ brand_id: v })} testId="ps-brand" />
                    <Select label="Language" any="Any language" value={draft.language} options={LANGUAGES} disabled={editing} onChange={(v) => set({ language: v })} testId="ps-language" />
                    <Select label="Content type" any="Any content type" value={draft.content_type} options={CONTENT_TYPES} disabled={editing} onChange={(v) => set({ content_type: v })} testId="ps-type" />
                    <Seconds label="From (seconds)" value={draft.min_seconds} disabled={editing} onChange={(v) => set({ min_seconds: v })} />
                    <Seconds label="Up to (seconds)" value={draft.max_seconds} disabled={editing} onChange={(v) => set({ max_seconds: v })} />
                  </div>
                  <fieldset className="fieldset">
                    <legend>What this choice sets</legend>
                    <div className="form-grid">
                      {STEPS.map(({ key, label }) => (
                        <Select key={key} label={label} any="No change" value={draft.steps[key] ?? ""} options={(data.choices[key] ?? []).map((v) => ({ value: v, label: choiceName(v) }))} onChange={(v) => set({ steps: { ...draft.steps, [key]: v } })} testId={`ps-step-${key}`} />
                      ))}
                    </div>
                  </fieldset>
                  <fieldset className="fieldset" data-testid="ps-client-may">
                    <legend>What the client may choose itself</legend>
                    <p className="small muted" style={{ margin: 0 }}>
                      The client sees only the ticked options, under Content Settings. Nothing ticked: the client cannot change it.
                    </p>
                    <div className="may-grid">
                      {Object.entries(data.client_options).map(([key, options]) => (
                        <div key={key} role="group" aria-label={settingName(key)}>
                          <strong className="small">{settingName(key)}</strong>
                          {options.map((o) => (
                            <label key={o} className="row small" style={{ gap: "0.35rem", flexWrap: "nowrap" }}>
                              <input type="checkbox" checked={(draft.may[key] ?? []).includes(o)} onChange={() => set({ may: toggleMay(draft.may, key, o) })} data-testid={`ps-may-${key}-${o}`} /> {choiceName(o)}
                            </label>
                          ))}
                        </div>
                      ))}
                    </div>
                  </fieldset>
                  <fieldset className="fieldset">
                    <legend>Presenter and voices</legend>
                    {draft.avatar || Object.values(draft.voices).some(Boolean) || PEOPLE.some((k) => draft.may[k]?.length) ? (
                      <p className="small" style={{ margin: 0 }} data-testid="ps-people-summary">
                        Presenter: {draft.avatar ? <code>{draft.avatar}</code> : "no change"}
                        {LANGUAGES.map((l) => (draft.voices[l.value] ? <Fragment key={l.value}> · {l.label} voice: <code>{draft.voices[l.value]}</code></Fragment> : null))}
                        {PEOPLE.map((k) => (draft.may[k]?.length ? <Fragment key={k}> · {settingName(k)}: client may choose from {draft.may[k].length}</Fragment> : null))}
                      </p>
                    ) : null}
                    {draft.tenant_id ? (
                      <PeoplePicker mode={mode} tenant={draft.tenant_id} brand={draft.brand_id} value={draft} onChange={(v) => set(v)} />
                    ) : (
                      <p className="small muted" data-testid="ps-people-hint" style={{ margin: 0 }}>
                        Choose a client above to see the presenters and voices with their samples and recorded consent.
                      </p>
                    )}
                    <details>
                      <summary className="small">Enter a voice ID by hand</summary>
                      <div className="form-grid">
                        {LANGUAGES.map((l) => (
                          <div className="field" key={l.value}>
                            <label htmlFor={`${voiceId}-${l.value}`}>{l.label} voice ID (optional)</label>
                            <input id={`${voiceId}-${l.value}`} className="input" maxLength={128} pattern="[A-Za-z0-9_\-]*" value={draft.voices[l.value] ?? ""} onChange={(e) => set({ voices: { ...draft.voices, [l.value]: e.target.value } })} />
                          </div>
                        ))}
                      </div>
                    </details>
                  </fieldset>
                  <div className="row">
                    <button type="submit" className="btn btn-primary" disabled={!!block || a.busy || !draft.name.trim() || !chosen} data-testid="ps-save">
                      {editing ? "Save changes…" : "Add choice…"}
                    </button>
                    {editing ? (
                      <button type="button" className="btn btn-ghost" onClick={() => setDraft(EMPTY)}>
                        Cancel
                      </button>
                    ) : null}
                  </div>
                </form>
              </section>
              <Check mode={mode} orgs={orgs} />
              <section className="card" aria-labelledby="ps-cap-h">
                <div className="card-head">
                  <h2 id="ps-cap-h">What the presenter provider offers</h2>
                </div>
                <ul className="card-body small plain" style={{ paddingLeft: "2.2rem" }} data-testid="ps-capabilities">
                  {data.capabilities.map((c) => (
                    <li key={c.key}>
                      <strong>{c.name}</strong> <span className={`badge ${c.status === "used" ? "badge-ok" : "badge-neutral"}`}>{c.status === "used" ? "in use" : c.status === "optional" ? "optional" : "not used"}</span> {c.note}
                    </li>
                  ))}
                </ul>
              </section>
            </div>

            {dialog ? (
              <ReasonDialog
                title={dialog.kind === "save" ? (editing ? `Save “${draft.name.trim()}”?` : `Add “${draft.name.trim()}”?`) : `Retire “${dialog.row.name}”?`}
                confirmLabel={dialog.kind === "save" ? "Save" : "Retire"}
                tone={dialog.kind === "save" ? "primary" : "danger"}
                busy={a.busy}
                testId="ps-dialog"
                onCancel={() => setDialog(null)}
                onConfirm={(reason) => {
                  if (dialog.kind === "save") return save(reason);
                  const row = dialog.row;
                  setDialog(null);
                  void a.run(async () => {
                    await providerSelectionApi.retire(row.rule_id, row.version, reason);
                    return `Retired “${row.name}”.`;
                  }).then(refresh);
                }}
              >
                <p>{dialog.kind === "save" ? selectionText(choice) : "New pieces use the next choice that applies. Finished pieces do not change."}</p>
              </ReasonDialog>
            ) : null}
          </>
        );
      }}
    </ResourceGate>
  );
}

function Check({ mode, orgs }: { mode: ApiMode; orgs: { value: string; label: string }[] }) {
  const [q, setQ] = useState({ tenant_id: "", brand_id: "", language: "", content_type: "", seconds: "" });
  const [out, setOut] = useState<ProviderSelectionPreview | null>(null);
  const a = useAction();
  const brands = useBrands(mode, q.tenant_id);
  const set = (patch: Partial<typeof q>) => {
    setQ((x) => ({ ...x, ...patch }));
    setOut(null);
  };
  return (
    <section className="card" aria-labelledby="ps-check-h">
      <div className="card-head">
        <div>
          <h2 id="ps-check-h">Check a piece</h2>
          <p className="small muted">See which provider a piece would use, and which choice decides it.</p>
        </div>
      </div>
      <form
        className="card-body stack"
        data-testid="ps-check"
        onSubmit={(e) => {
          e.preventDefault();
          void a.run(async () => setOut(await providerSelectionApi.preview(q)));
        }}
      >
        <div className="grid grid-2">
          <Select label="Client" any="Choose a client…" value={q.tenant_id} options={orgs} onChange={(v) => set({ tenant_id: v, brand_id: "" })} testId="ps-check-client" />
          <Select label="Brand" any="Choose a brand…" value={q.brand_id} options={(brands ?? []).map((b) => ({ value: b.brand_id, label: b.name ?? b.brand_id }))} disabled={!q.tenant_id} onChange={(v) => set({ brand_id: v })} testId="ps-check-brand" />
          <Select label="Language" any="Not decided" value={q.language} options={LANGUAGES} onChange={(v) => set({ language: v })} testId="ps-check-language" />
          <Select label="Content type" any="Not decided" value={q.content_type} options={CONTENT_TYPES} onChange={(v) => set({ content_type: v })} />
          <Seconds label="Length (seconds)" value={q.seconds} onChange={(v) => set({ seconds: v })} />
        </div>
        <button type="submit" className="btn" disabled={a.busy || !q.brand_id} data-testid="ps-check-run">
          Check
        </button>
        <ActionStatus a={a} testId="ps-check-action" />
        {out ? (
          <div className="stack" data-testid="ps-check-result">
            {out.problem ? <Notice tone="warn">The configuration cannot be read, so the built-in default is shown: {out.problem}</Notice> : null}
            <dl className="kv">
              {STEPS.map(({ key, label }) => (
                <Fragment key={key}>
                  <dt>{label}</dt>
                  <dd data-testid={`ps-check-${key}`}>{choiceName(out[key])}</dd>
                </Fragment>
              ))}
              <dt>Who presents</dt>
              <dd>{out.avatar ? <code>{out.avatar}</code> : "not chosen"}</dd>
              <dt>Voices</dt>
              <dd>{Object.keys(out.voices).length ? Object.entries(out.voices).map(([k, v]) => `${languageName(k)}: ${v}`).join(" · ") : "not chosen"}</dd>
              <dt>Client may choose</dt>
              <dd>{Object.keys(out.client_may).length ? Object.keys(out.client_may).map(settingName).join(", ") : "nothing"}</dd>
            </dl>
            <p className="small muted">Decided by, weakest first: {out.decided_by.map(sourceText).join(" → ")}.</p>
          </div>
        ) : null}
      </form>
    </section>
  );
}

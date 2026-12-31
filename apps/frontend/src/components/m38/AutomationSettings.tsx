"use client";

/**
 * Mission 38 (PROPOSED beyond RC4; sandbox, pre-T00): the Automation Studio settings fields, shared by the workflow
 * editor's settings panel and the automation detail page's settings card. Settings live in the versioned definition:
 * changing them always creates a new draft version (POST /automations/{id}/versions), which needs validation, an
 * independent approval and activation before it can run. Provider preferences are recorded, but while paid execution
 * is OFF every step runs on the mock provider, and the form says so.
 * Mission 39 lane G: topic rotation and runs-per-day limit (backend fields the Studio did not send), the approval
 * policy wording (single / dual independent), the backend bound of 1–3 approvers, and an honest note that narration
 * voice selection (EN/HI) is not an automation field in this build (provider pipeline config; reported as a gap).
 */
import { CreditsInput } from "../m44/CreditsInput";
import { useAccountsTab } from "../m45/accountsTab";
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import Link from "next/link";
import { accountIneligible, approverPolicyText, cleanSettings, parseTopics, prefersReal, settingsErrors } from "../../lib/automation-settings";
import {
  APPROVAL_STAGES,
  CONTENT_FORMATS,
  MANDATORY_APPROVAL_STAGE,
  accountsApi,
  automationsApi,
  microcredits,
  type AccountRow,
  type AutomationDetail,
  type DefSettings,
  type Definition,
} from "../../lib/multiclient-client";
import { humanize } from "../../lib/format";
import { choiceName } from "../../lib/provider-selection-client";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useClientAudience } from "../../lib/use-audience";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, RoleNote, type Action, type WorkspaceScope } from "../m37/common";

/** The brand's accounts for the picker (GET /accounts?brand_id); eligibility is decided per row. */
/** The accounts to choose from: for somebody limited to one property only those of that property. */
export function useBrandAccounts(mode: ApiMode, tp: string | null, brandId: string, property: string | null) {
  const load = useCallback(async () => {
    const all = await accountsApi.list(tp, { brand_id: brandId, limit: 100 });
    return property ? { ...all, items: all.items.filter((x) => x.property_id === property) } : all;
  }, [tp, brandId, property]);
  return useSandbox(mode, load);
}

/** An optional setting that nobody has set: said so, it is not a missing answer. */
const NOT_SET = "not set";
const providerText = (v: string | undefined): string => (!v || v === "mock" ? "simulated" : choiceName(v));

function intOrUndef(v: string): number | undefined {
  if (v.trim() === "") return undefined;
  const n = Number(v);
  return Number.isFinite(n) ? n : NaN;
}

export function AccountPicker({
  accounts,
  brandId,
  format,
  value,
  onChange,
  disabled,
  testId = "acct-picker",
}: {
  accounts: AccountRow[] | null;
  brandId: string;
  format: string;
  value: string[];
  onChange: (ids: string[]) => void;
  disabled?: boolean;
  testId?: string;
}) {
  const tab = useAccountsTab();
  if (accounts === null)
    return (
      <p className="small muted" role="status" data-testid={`${testId}-loading`}>
        <span className="spinner" aria-hidden="true" /> Loading the brand&apos;s accounts…
      </p>
    );
  if (accounts.length === 0)
    return (
      <p className="small muted" data-testid={`${testId}-empty`}>
        This brand has no accounts yet. Add one in the client workspace under {tab}.
      </p>
    );
  return (
    <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }} data-testid={testId}>
      <legend className="field-label">Target accounts</legend>
      <ul className="list" style={{ border: "1px solid var(--border)", borderRadius: 8 }}>
        {accounts.map((a) => {
          const why = accountIneligible(a, brandId, format);
          const checked = value.includes(a.account_id);
          return (
            <li key={a.account_id} className="list-row" data-testid={`${testId}-row`} data-account={a.account_id} data-eligible={why ? "false" : "true"}>
              <label className="check-row grow">
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={disabled || (!!why && !checked)}
                  onChange={(e) => onChange(e.target.checked ? [...value, a.account_id] : value.filter((x) => x !== a.account_id))}
                />{" "}
                <span>
                  {a.display_name} <span className="muted small">· {a.platform} · {a.handle}</span>
                  {why ? (
                    <span className="small muted" data-testid={`${testId}-why`}>
                      {" "}
                      — not eligible: {why}
                    </span>
                  ) : null}
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      <span className="field-hint">Only active, planning-enabled accounts of this brand whose platform carries this content format can be chosen.</span>
    </fieldset>
  );
}

/** The settings form fields. Pure UI: `onChange` receives the next settings object. */
export function SettingsFields({
  s,
  onChange,
  readOnly,
  accounts,
  brandId,
  testIdPrefix = "set",
}: {
  s: DefSettings;
  onChange: (next: DefSettings) => void;
  readOnly: boolean;
  accounts: AccountRow[] | null;
  brandId: string;
  testIdPrefix?: string;
}) {
  const id = useId();
  const client = useClientAudience(); // the page of the providers is closed for a client: the words stay, without a link
  const p = testIdPrefix;
  const pp = s.provider_preferences ?? {};
  const ar = s.approval_requirements ?? {};
  const stages = ar.stages ?? [MANDATORY_APPROVAL_STAGE];
  const set = (patch: Partial<DefSettings>) => onChange({ ...s, ...patch });
  const [topicsRaw, setTopicsRaw] = useState((s.topic_rotation ?? []).join("\n"));
  const runsPerDay = s.budget_limits?.max_runs_per_day;
  return (
    <div className="stack" data-testid={`${p}-fields`}>
      <div className="field">
        <label htmlFor={`${id}-f`}>Content format</label>
        <select id={`${id}-f`} className="select" data-testid={`${p}-format`} disabled={readOnly} value={s.content_format} onChange={(e) => set({ content_format: e.target.value })}>
          {CONTENT_FORMATS.filter((f) => f !== "article").map((f) => (
            <option key={f} value={f}>
              {humanize(f)}
            </option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={`${id}-ci`}>Content instructions</label>
        <textarea
          id={`${id}-ci`}
          className="textarea"
          data-testid={`${p}-instructions`}
          disabled={readOnly}
          maxLength={2000}
          rows={4}
          value={s.content_instructions ?? ""}
          aria-describedby={`${id}-ci-h`}
          onChange={(e) => set({ content_instructions: e.target.value || undefined })}
        />
        <span id={`${id}-ci-h`} className="field-hint">
          {(s.content_instructions ?? "").length}/2000 · wishes for the writer: wording, emphasis and order. They never change a fact, an approval, a budget or a notice; a wish about one of these is left out.
        </span>
      </div>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-l`}>Language</label>
          <select id={`${id}-l`} className="select" data-testid={`${p}-language`} disabled={readOnly} value={s.language ?? ""} onChange={(e) => set({ language: e.target.value || undefined })}>
            <option value="">The language of the brand</option>
            <option value="en">English</option>
            <option value="hi">Hindi</option>
            {s.language && s.language !== "en" && s.language !== "hi" ? <option value={s.language}>{s.language} (cannot be written, choose another one)</option> : null}
          </select>
        </div>
        <div className="field" data-testid={`${p}-creative`}>
          <span className="field-label">Creative profile</span>
          {s.creative_profile_id ? (
            <span className="small">
              {s.creative_profile_id}: kept as a note, no piece is changed by it.{" "}
              {readOnly ? null : (
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => set({ creative_profile_id: undefined })}>
                  Take it out
                </button>
              )}
            </span>
          ) : (
            <span className="small muted">None is approved yet, so there is none to choose. Pieces use the usual layout of their format.</span>
          )}
        </div>
      </div>
      <div className="field">
        <label htmlFor={`${id}-a`}>Audience</label>
        <input id={`${id}-a`} className="input" data-testid={`${p}-audience`} disabled={readOnly} maxLength={500} value={s.audience ?? ""} onChange={(e) => set({ audience: e.target.value || undefined })} />
      </div>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-tsrc`}>Topic source</label>
          <select id={`${id}-tsrc`} className="select" data-testid={`${p}-topic-source`} disabled={readOnly} value={s.topic_source ?? "requested"} onChange={(e) => set({ topic_source: e.target.value === "knowledge" || e.target.value === "queue" ? e.target.value : undefined, on_no_topic: undefined })}>
            <option value="requested">Topic hint or rotation below</option>
            <option value="knowledge">The brand&apos;s approved knowledge</option>
            <option value="queue">The approved subjects of the brand</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-fsrc`}>Format</label>
          <select id={`${id}-fsrc`} className="select" data-testid={`${p}-format-source`} disabled={readOnly} value={s.format_source ?? "fixed"} onChange={(e) => set({ format_source: e.target.value === "learning" ? "learning" : undefined })}>
            <option value="fixed">Always the format above</option>
            <option value="learning">Follow the brand&apos;s approved learning</option>
          </select>
        </div>
        {s.topic_source === "knowledge" ? (
          <div className="field">
            <label htmlFor={`${id}-tno`}>If no topic is good enough</label>
            <select id={`${id}-tno`} className="select" data-testid={`${p}-no-topic`} disabled={readOnly} value={s.on_no_topic ?? "hold"} onChange={(e) => set({ on_no_topic: e.target.value === "use_requested" ? "use_requested" : undefined })}>
              <option value="hold">Hold the run for a person</option>
              <option value="use_requested">Use the topic hint</option>
            </select>
          </div>
        ) : null}
      </div>
      <div className="field">
        <label htmlFor={`${id}-t`}>Topic hint</label>
        <input id={`${id}-t`} className="input" data-testid={`${p}-topic`} disabled={readOnly} maxLength={200} value={s.topic_hint ?? ""} onChange={(e) => set({ topic_hint: e.target.value || null })} />
      </div>
      <div className="field">
        <label htmlFor={`${id}-tr`}>Topic rotation (one per line, optional)</label>
        <textarea
          id={`${id}-tr`}
          className="textarea"
          rows={3}
          data-testid={`${p}-topics`}
          disabled={readOnly}
          value={topicsRaw}
          aria-describedby={`${id}-tr-h`}
          onChange={(e) => {
            setTopicsRaw(e.target.value);
            const t = parseTopics(e.target.value);
            set({ topic_rotation: t.length ? t : undefined });
          }}
        />
        <span id={`${id}-tr-h`} className="field-hint">
          Each recurring run takes the next topic; a fixed topic holds every run after the first (one active calendar entry per topic and channel). At most 20 here: they join “Subjects for the next pieces” when the version is approved, and more can be added there without a limit.
        </span>
      </div>
      <div className="notice info" data-testid={`${p}-voice-gap`}>
        <div className="small">
          <strong>Narration voice and language.</strong> The language above decides the language of the script. The voice comes from the voice preferences of the brand; the
          step “Select voice” in the workflow editor can name another one for this automation.
        </div>
      </div>
      <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }} data-testid={`${p}-providers`}>
        <legend className="field-label">Preferred providers</legend>
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-ps`}>Script</label>
            <select id={`${id}-ps`} className="select" data-testid={`${p}-provider-script`} disabled={readOnly} value={pp.script ?? "mock"} onChange={(e) => set({ provider_preferences: { ...pp, script: e.target.value as "mock" | "openai" } })}>
              <option value="mock">Simulated</option>
              <option value="openai">{choiceName("openai")} (switched off)</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-pr`}>Presenter</label>
            <select id={`${id}-pr`} className="select" data-testid={`${p}-provider-presenter`} disabled={readOnly} value={pp.presenter ?? "mock"} onChange={(e) => set({ provider_preferences: { ...pp, presenter: e.target.value as "mock" | "heygen" } })}>
              <option value="mock">Simulated</option>
              <option value="heygen">{choiceName("heygen")} (switched off)</option>
            </select>
          </div>
        </div>
        <p className="small muted">
          Which provider and voice each client, brand, language and content type uses is set in{" "}
          {client ? "provider selection" : <Link href="/platform/provider-selection">provider selection</Link>} (platform administrators).
        </p>
        <p className="small" data-testid={`${p}-provider-effective`} data-real={prefersReal(pp) ? "true" : "false"}>
          <span className="badge badge-hold">simulated: paid work is switched off</span>{" "}
          {prefersReal(pp) ? "A real provider is preferred. It works only after it was approved and switched on; until then the run is simulated." : "Every step is simulated."}
        </p>
      </fieldset>
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-b`}>Budget per run (credits; a limit, not a price)</label>
          <CreditsInput
            id={`${id}-b`}
            data-testid={`${p}-budget`}
            disabled={readOnly}
            value={Number.isFinite(s.budget_microcredits) ? String(s.budget_microcredits) : ""}
            onChange={(v) => set({ budget_microcredits: intOrUndef(v) ?? NaN })}
          />
        </div>
        <div className="field">
          <label htmlFor={`${id}-rpd`}>Runs per day (optional limit)</label>
          <input
            id={`${id}-rpd`}
            className="input"
            inputMode="numeric"
            data-testid={`${p}-runs-per-day`}
            disabled={readOnly}
            value={runsPerDay === undefined || runsPerDay === null ? "" : String(runsPerDay)}
            onChange={(e) => {
              const n = intOrUndef(e.target.value);
              set({ budget_limits: n === undefined ? undefined : { ...(s.budget_limits ?? {}), max_runs_per_day: n } });
            }}
          />
        </div>
        <div className="field">
          <label htmlFor={`${id}-mb`}>Monthly budget (credits, optional)</label>
          <CreditsInput
            id={`${id}-mb`}
            data-testid={`${p}-monthly`}
            disabled={readOnly}
            value={!Number.isFinite(s.monthly_budget_microcredits ?? NaN) ? "" : String(s.monthly_budget_microcredits)}
            onChange={(v) => set({ monthly_budget_microcredits: intOrUndef(v) })}
          />
        </div>
      </div>
      <fieldset className="field" style={{ border: 0, padding: 0, margin: 0 }} data-testid={`${p}-approval`}>
        <legend className="field-label">Approval requirements</legend>
        <div className="chip-row">
          {APPROVAL_STAGES.map((st) => {
            const mandatory = st === MANDATORY_APPROVAL_STAGE;
            return (
              <label key={st} className="check-row">
                <input
                  type="checkbox"
                  data-testid={`${p}-stage-${st}`}
                  checked={mandatory || stages.includes(st)}
                  disabled={readOnly || mandatory}
                  aria-describedby={mandatory ? `${id}-mand` : undefined}
                  onChange={(e) => set({ approval_requirements: { ...ar, stages: e.target.checked ? [...new Set([...stages, st])] : stages.filter((x) => x !== st) } })}
                />{" "}
                {humanize(st)}
                {mandatory ? <span className="badge badge-hold"> required</span> : null}
              </label>
            );
          })}
        </div>
        <div className="field" style={{ maxWidth: 240 }}>
          <label htmlFor={`${id}-ma`}>Independent approvers</label>
          <select id={`${id}-ma`} className="select" data-testid={`${p}-approvers`} disabled={readOnly} value={String(ar.min_approvers ?? 1)} onChange={(e) => set({ approval_requirements: { ...ar, stages, min_approvers: Number(e.target.value) } })}>
            {[1, 2, 3].map((n) => (
              <option key={n} value={n}>
                {n} · {approverPolicyText(n)}
              </option>
            ))}
          </select>
        </div>
        <span id={`${id}-mand`} className="field-hint">
          Financial claim validation, quality assurance and one independent human approval are mandatory: requirements can be raised, never lowered.
        </span>
      </fieldset>
      <AccountPicker accounts={accounts} brandId={brandId} format={s.content_format} value={s.account_ids ?? []} onChange={(ids) => set({ account_ids: ids })} disabled={readOnly} testId={`${p}-accounts`} />
    </div>
  );
}

/** Read-only summary of an automation's current settings (latest version). */
export function SettingsSummary({ s }: { s: DefSettings | null | undefined }) {
  if (!s) return <p className="muted">No settings yet.</p>;
  const pp = s.provider_preferences;
  const ar = s.approval_requirements;
  return (
    <dl className="kv" data-testid="settings-summary">
      <dt>Format</dt>
      <dd>{humanize(s.content_format)}</dd>
      <dt>Instructions</dt>
      <dd data-testid="settings-summary-instructions">{s.content_instructions || NOT_SET}</dd>
      <dt>Language · audience</dt>
      <dd>
        {s.language || `language ${NOT_SET}`} · {s.audience || `audience ${NOT_SET}`}
      </dd>
      <dt>Creative profile</dt>
      <dd>{s.creative_profile_id || s.creative_profile ? `${s.creative_profile_id || s.creative_profile} (a note, no piece is changed by it)` : "none approved yet"}</dd>
      <dt>Providers</dt>
      <dd data-testid="settings-providers">
        script {providerText(pp?.script)} · presenter {providerText(pp?.presenter)} <span className="badge badge-hold">simulated: paid work is switched off</span>
      </dd>
      <dt>Budget</dt>
      <dd data-testid="settings-budget">
        per run {microcredits(s.budget_microcredits)} · monthly {typeof s.monthly_budget_microcredits === "number" ? microcredits(s.monthly_budget_microcredits) : NOT_SET}
      </dd>
      <dt>Approval</dt>
      <dd data-testid="settings-approval">
        {(ar?.stages ?? [MANDATORY_APPROVAL_STAGE]).map(humanize).join(", ")} · {ar?.min_approvers ?? 1} independent {(ar?.min_approvers ?? 1) === 1 ? "approver" : "approvers"} ({approverPolicyText(ar?.min_approvers)})
      </dd>
      <dt>Topic rotation</dt>
      <dd data-testid="settings-topics">{s.topic_rotation?.length ? s.topic_rotation.join(" → ") : s.topic_source === "knowledge" ? "chosen from the brand's approved knowledge" : s.topic_source === "queue" ? "the approved subjects of the brand, one after the other" : "none (fixed topic)"}</dd>
      <dt>Runs per day</dt>
      <dd data-testid="settings-runs-per-day">{typeof s.budget_limits?.max_runs_per_day === "number" ? s.budget_limits.max_runs_per_day : NOT_SET}</dd>
      <dt>Accounts</dt>
      <dd>{s.account_ids?.length ? s.account_ids.join(", ") : "none selected"}</dd>
    </dl>
  );
}

/**
 * Detail page card: view the settings, edit them and save them as a new draft version. The page owns the save action:
 * a save changes the version this card is keyed by, and the confirmation must survive that remount.
 */
export function SettingsCard({ mode, scope, a, act, onSaved }: { mode: ApiMode; scope: WorkspaceScope; a: AutomationDetail; act: Action; onSaved: () => void }) {
  const tp = scope.tenantParam;
  const def = a.latest_definition as Definition | undefined;
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(a.name);
  const [s, setS] = useState<DefSettings | null>(def?.settings ?? null);
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.automationAuthor) ?? a.not_yours ?? null;
  const accounts = useBrandAccounts(editing ? mode : "offline-demo", tp, a.brand_id, scope.property);
  const errs = s ? settingsErrors(s, { spendLimit: scope.client.state.data?.entitlements?.spend_limit_microcredits ?? null }) : [];
  if (!name.trim()) errs.unshift("Name: required");
  return (
    <section className="card mt-2" aria-labelledby="set-h" data-testid="auto-settings">
      <div className="card-head">
        <h2 id="set-h">Settings (v{a.latest_version})</h2>
        <button
          type="button"
          className="btn btn-sm"
          data-testid="settings-edit"
          aria-expanded={editing}
          disabled={!!block || !def || a.status === "archived"}
          onClick={() => {
            setEditing((v) => !v);
            setS(def?.settings ?? null);
            setName(a.name);
            act.reset();
          }}
        >
          {editing ? "Close" : "Edit settings"}
        </button>
      </div>
      <div className="card-body stack">
        {!editing || !s ? (
          <SettingsSummary s={def?.settings} />
        ) : (
          <form
            className="stack"
            data-testid="settings-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (errs.length || !def) return;
              void act.run(async () => {
                const r = await automationsApi.saveVersion(tp, a.automation_id, {
                  expected_latest_version: a.latest_version,
                  definition: { ...def, settings: cleanSettings(s) },
                  ...(name.trim() !== a.name ? { name: name.trim() } : {}),
                });
                setEditing(false);
                onSaved();
                return `Saved as draft v${r.latest_version}. Validate it and get an independent approval before it can run.`;
              });
            }}
          >
            <div className="field">
              <label htmlFor="set-name">Name</label>
              <input id="set-name" className="input" data-testid="settings-name" maxLength={160} value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <SettingsFields s={s} onChange={setS} readOnly={false} accounts={accounts.state.data?.items ?? null} brandId={a.brand_id} testIdPrefix="settings" />
            {errs.length ? (
              <ul className="muted small" data-testid="settings-errors">
                {errs.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            ) : null}
            <div>
              <button type="submit" className="btn btn-primary" data-testid="settings-save" disabled={act.busy || errs.length > 0}>
                {act.busy ? "Saving…" : "Save as new draft version"}
              </button>
            </div>
          </form>
        )}
        <RoleNote reason={block} testId="settings-role-note" />
        <ActionStatus a={act} testId="settings" />
      </div>
    </section>
  );
}

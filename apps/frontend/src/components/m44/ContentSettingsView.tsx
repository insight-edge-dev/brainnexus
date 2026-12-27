"use client";

/**
 * /settings/content (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00): what a client may choose about its own
 * content: presenter, voices, engines and quality, cut down to the options the platform team opened. The backend checks
 * every choice again, and the recorded consent still decides whether a person or voice can be used.
 */
import { useCallback, useId, useState } from "react";
import type { PeopleOut, ProviderOption, ProviderOptionsChoice, ProviderOptionsOut } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useClientAudience } from "../../lib/use-audience";
import { choiceName, providerOptionsApi, settingHelp, settingName } from "../../lib/provider-selection-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ConnectedOnly, RoleNote, ScopeBar, ScopeOnNotFound, useAction, useWorkspaceScope } from "../m37/common";
import { SectionGate } from "../m41/common";
import { ScopeRequired } from "../ScopeRequired";
import Link from "next/link";
import { EmptyState, LoadingState, Notice, PageHeader } from "../ui/primitives";
import { PresenterCard, VoiceRow } from "./People";

function Header() {
  return <PageHeader eyebrow="Settings" title="Content settings" subtitle="Choose who presents, which voice speaks and how your pieces are made. You see the options that are open to your organization." actions={
        <Link className="btn btn-sm" href="/avatar-studio/presenters" data-testid="open-studio">
          Open the Avatar &amp; Voice Studio
        </Link>
      } />;
}

export function ContentSettingsView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Content settings" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  useClientAudience();
  const scope = useWorkspaceScope(mode);
  const reading = scope.admin && !!scope.tenantParam;
  const known = scope.settled && (!!scope.client.state.data || !!scope.client.state.error);
  return (
    <div className="stack" data-testid="content-settings">
      <Header />
      {scope.ctx.state.error ? <SectionGate state={scope.ctx.state} retry={scope.ctx.retry} what="Your account" testId="settings-account">{() => null}</SectionGate> : null}
      {!known && !scope.ctx.state.error ? <LoadingState label="Loading your settings…" rows={2} /> : null}
      {known && scope.admin && !reading ? <ScopeRequired missing="client" /> : null}
      {known && (!scope.admin || reading) ? (
        <>
          <ScopeBar scope={scope} testId="settings-scope" />
          {reading ? <Notice tone="info">You are reading a client&apos;s settings. Open or close options for it under Provider Selection.</Notice> : null}
          <Settings key={`${scope.tenantId}/${scope.brandId}`} mode={mode} tenant={scope.tenantParam} brand={scope.brandId} mayChange={!scope.admin && !!scope.roles?.includes("tenant_admin")} reading={reading} />
        </>
      ) : null}
      <ScopeOnNotFound scope={scope} error={scope.client.state.error} />
    </div>
  );
}

function Settings({ mode, tenant, brand, mayChange, reading }: { mode: ApiMode; tenant: string | null; brand: string | null; mayChange: boolean; reading: boolean }) {
  const loadOptions = useCallback(() => providerOptionsApi.get(tenant, brand), [tenant, brand]);
  const loadPeople = useCallback(() => providerOptionsApi.people(tenant, brand), [tenant, brand]);
  const options = useSandbox<ProviderOptionsOut>(mode, loadOptions);
  const people = useSandbox<PeopleOut>(mode, loadPeople);
  return (
    <SectionGate state={options.state} retry={options.retry} what="Settings" testId="settings-state" rows={2}>
      {(d) =>
        d.settings.length === 0 ? (
          <section className="card">
            <EmptyState icon="settings" title="Nothing to choose yet" testId="settings-empty">
              The platform team chooses the presenter, the voices and the engines for your content. Ask them to open options for you, and they appear here.
            </EmptyState>
          </section>
        ) : (
          <Form key={d.version} d={d} people={people.state.data} mayChange={mayChange} reading={reading} tenant={tenant} brand={brand} onSaved={() => (options.refresh(), people.refresh())} />
        )
      }
    </SectionGate>
  );
}

function Form({ d, people, mayChange, reading, tenant, brand, onSaved }: { d: ProviderOptionsOut; people: PeopleOut | null; mayChange: boolean; reading: boolean; tenant: string | null; brand: string | null; onSaved: () => void }) {
  const saved = Object.fromEntries(d.settings.map((s) => [s.key, s.chosen && s.options.includes(s.chosen) ? s.chosen : ""]));
  const [pick, setPick] = useState<Record<string, string>>(saved);
  const a = useAction();
  const changed = d.settings.some((s) => pick[s.key] !== saved[s.key]);
  const save = () =>
    void a
      .run(async () => {
        const choice = Object.fromEntries(Object.entries(pick).filter(([, v]) => v)) as ProviderOptionsChoice;
        await providerOptionsApi.save(tenant, brand, { choice, expected_version: d.version });
        return "Saved. New pieces use these settings; finished pieces do not change.";
      })
      .then((ok) => ok && onSaved());
  const plain = d.settings.filter((s) => s.key !== "avatar" && !s.key.startsWith("voice_"));
  const faces = d.settings.find((s) => s.key === "avatar");
  const voices = d.settings.filter((s) => s.key.startsWith("voice_"));
  const set = (k: string, v: string) => setPick((x) => ({ ...x, [k]: v }));
  return (
    <form
      className="stack"
      data-testid="settings-form"
      data-version={d.version}
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
    >
      {d.problem ? <Notice tone="warn">The settings could not be read completely. The platform&apos;s own choice is used until this is repaired.</Notice> : null}
      <p className="small muted" style={{ margin: 0 }}>
        {d.brand_id ? "These settings are for the brand chosen above." : "These settings are for all brands of your organization."} Test pieces are always simulated; a real person or voice also needs a recorded consent.
        {d.updated_by ? ` Last changed by ${d.updated_by} on ${formatUtc(d.updated_at)}.` : ""}
      </p>
      {plain.length ? (
        <section className="card">
          <div className="card-head">
            <h2>How your pieces are made</h2>
          </div>
          <div className="card-body form-grid">
            {plain.map((s) => (
              <Choice key={s.key} s={s} value={pick[s.key]} disabled={!mayChange} onChange={(v) => set(s.key, v)} />
            ))}
          </div>
        </section>
      ) : null}
      {faces ? (
        <section className="card" data-testid="settings-avatar">
          <div className="card-head">
            <div>
              <h2>{settingName("avatar")}</h2>
              <p className="small muted">{settingHelp("avatar")}</p>
            </div>
          </div>
          <div className="card-body stack">
            <Platform s={faces} value={pick.avatar} disabled={!mayChange} onClear={() => set("avatar", "")} name={(x) => people?.presenters.find((p) => p.avatar_id === x)?.name || null} />
            {people ? (
              <ul className="person-grid">
                {people.presenters
                  .filter((p) => faces.options.includes(p.avatar_id))
                  .map((p) => (
                    <PresenterCard key={p.avatar_id} f={p} picked={pick.avatar === p.avatar_id}>
                      <button type="button" className="btn btn-sm" disabled={!mayChange} aria-pressed={pick.avatar === p.avatar_id} onClick={() => set("avatar", p.avatar_id)} data-testid="person-use">
                        {pick.avatar === p.avatar_id ? "Your choice" : "Choose"}
                      </button>
                    </PresenterCard>
                  ))}
              </ul>
            ) : (
              <p className="small muted">Loading the presenters…</p>
            )}
          </div>
        </section>
      ) : null}
      {voices.map((s) => (
        <section className="card" key={s.key} data-testid={`settings-${s.key}`}>
          <div className="card-head">
            <div>
              <h2>{settingName(s.key)}</h2>
              <p className="small muted">{settingHelp(s.key)}</p>
            </div>
          </div>
          <div className="card-body stack">
            <Platform s={s} value={pick[s.key]} disabled={!mayChange} onClear={() => set(s.key, "")} name={(x) => people?.voices.find((v) => v.voice_id === x)?.name || null} />
            <ul className="voice-list">
              {(people?.voices ?? [])
                .filter((v) => s.options.includes(v.voice_id))
                .map((v) => (
                  <VoiceRow key={v.voice_id} v={v} picked={pick[s.key] === v.voice_id}>
                    <button type="button" className="btn btn-sm" disabled={!mayChange} aria-pressed={pick[s.key] === v.voice_id} onClick={() => set(s.key, v.voice_id)} data-testid="voice-use">
                      {pick[s.key] === v.voice_id ? "Your choice" : "Choose"}
                    </button>
                  </VoiceRow>
                ))}
            </ul>
          </div>
        </section>
      ))}
      <div className="row" style={{ gap: "0.75rem", flexWrap: "wrap" }}>
        <button type="submit" className="btn btn-primary" disabled={!mayChange || !changed || a.busy} data-testid="settings-save">
          {a.busy ? "Saving…" : "Save settings"}
        </button>
        {changed && mayChange ? (
          <button type="button" className="btn btn-ghost" onClick={() => setPick(saved)}>
            Undo my changes
          </button>
        ) : null}
        {!mayChange && !reading ? <RoleNote reason="An administrator of your organization changes these settings." testId="settings-role-note" /> : null}
      </div>
      <ActionStatus a={a} testId="settings-action" />
    </form>
  );
}

function Choice({ s, value, disabled, onChange }: { s: ProviderOption; value: string; disabled: boolean; onChange: (v: string) => void }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{settingName(s.key)}</label>
      <select id={id} className="select" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} aria-describedby={`${id}-h`} data-testid={`settings-${s.key}`}>
        <option value="">Platform&apos;s choice{!value && s.in_use ? ` (${choiceName(s.in_use)})` : ""}</option>
        {s.options.map((o) => (
          <option key={o} value={o}>
            {choiceName(o)}
          </option>
        ))}
      </select>
      <span id={`${id}-h`} className="small muted">
        {settingHelp(s.key)}
      </span>
    </div>
  );
}

function Platform({ s, value, disabled, onClear, name }: { s: ProviderOption; value: string; disabled: boolean; onClear: () => void; name: (id: string) => string | null }) {
  return (
    <p className="small row" style={{ margin: 0, gap: "0.6rem", flexWrap: "wrap" }}>
      <span>
        In use now: <strong>{s.in_use ? (name(s.in_use) ?? "chosen by the platform team") : "not set"}</strong>
      </span>
      {value ? (
        <button type="button" className="btn btn-sm" disabled={disabled} onClick={onClear}>
          Use the platform&apos;s choice
        </button>
      ) : null}
    </p>
  );
}

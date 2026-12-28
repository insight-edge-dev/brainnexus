"use client";

/**
 * Who presents and speaks by default, and how: one page for every level. Each setting says its value, where that value comes
 * from, and what would count if nothing were set here. The most specific level wins: platform, client, brand, channel,
 * automation, and last the single piece. Nothing here needs a file of the installation to be edited.
 */
import { useCallback, useEffect, useId, useState } from "react";
import type { StudioPreferences, StudioSetting } from "../../contracts/generated";
import { accountsApi, automationsApi, explainError } from "../../lib/multiclient-client";
import { changesOf, LEVEL_TEXT, optionText, originText, PEOPLE_SETTINGS, studioApi, type Place } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice } from "../ui/primitives";
import { VoiceEnds, type Desk } from "./parts";
import { PickDialog } from "./PeopleBrowser";
import { Pronunciations } from "./Pronunciations";

export type PrefLevel = "platform" | "client" | "brand" | "channel" | "automation";

const HINT: Record<string, string> = {
  mode: "Automatic picks the best match among the people open to the brand. The other choice uses exactly the ones named here.",
  avatar: "Used when the choice is not automatic; preferred when it is.",
  voice_en: "Speaks English pieces.",
  voice_hi: "Speaks Hindi pieces.",
  speech_model: "Automatic looks at language, length, quality and remaining credits.",
  pace: "How fast the voice speaks. Some speech models keep their own pace.",
  delivery: "Calm and even, or lively.",
  presenter_engine: "How the presenter is animated.",
  narration: "Who turns the script into speech.",
  presenter: "Who makes the presenter video.",
  presenter_audio: "Where the presenter's sound comes from.",
  script: "Who writes the script. Our own rules are for when OpenAI is away: approved sentences only, plainer and free.",
  pictures: "Who makes the pictures. The second one is for when the first is away; it needs a confirmed price.",
  broll: "Supporting pictures and clips.",
  motion: "Titles, charts and moving graphics.",
  quality: "A higher level costs more.",
};
const GROUPS = [
  { title: "Presenter and voice", keys: ["mode", "avatar", "voice_en", "voice_hi"] },
  { title: "How the voice speaks", keys: ["pace", "delivery"] },
  { title: "How speech and presenter are made", keys: ["narration", "speech_model", "presenter", "presenter_engine", "presenter_audio"] },
  { title: "Script, pictures and quality", keys: ["script", "pictures", "broll", "motion", "quality"] },
];

const valueText = (s: StudioSetting): string => (s.key in PEOPLE_SETTINGS ? (s.value_name ?? (s.value ? "somebody who is not in the stored list" : "Nobody named")) : optionText(s.value));
const inheritedText = (s: StudioSetting): string => (s.key in PEOPLE_SETTINGS ? (s.inherited_name ?? (s.inherited ? "somebody who is not in the stored list" : "nobody named")) : optionText(s.inherited));

/** The voice that counts here may be one the provider ends; its date comes with the voice, read for the chosen client. */
function SetVoiceEnds({ desk, id }: { desk: Desk; id: string }) {
  const { tenant, brand } = desk.at;
  const load = useCallback(() => studioApi.person({ provider_id: "elevenlabs", kind: "voice", person_id: id }, { tenant, brand }), [id, tenant, brand]);
  return <VoiceEnds day={useSandbox(desk.mode, load).state.data?.voice?.ends_on} />;
}

function Setting({ desk, s, draft, name, onDraft, onPick, locked }: { desk: Desk; s: StudioSetting; draft: Record<string, string | null>; name: string | undefined; onDraft: (v: string | null) => void; onPick: () => void; locked: boolean }) {
  const id = useId();
  const changed = s.key in draft && draft[s.key] !== s.set_here;
  const here = s.key in draft ? draft[s.key] : s.set_here;
  const off = locked || !s.may_change;
  const person = s.key in PEOPLE_SETTINGS;
  return (
    <li className={`as-setting${changed ? " is-changed" : ""}`} data-testid={`pref-${s.key}`} data-level={s.level} data-changed={changed}>
      <div>
        <label htmlFor={person ? undefined : id} className="as-setting-name">{s.label}</label>
        <span className="small muted">{HINT[s.key]}</span>
      </div>
      <div>
        <strong data-testid={`pref-${s.key}-value`}>{valueText(s)}</strong>
        <span className="small muted" data-testid={`pref-${s.key}-origin`}>
          {originText(s)}
        </span>
        {PEOPLE_SETTINGS[s.key]?.kind === "voice" && s.value && (!desk.admin || desk.at.tenant) ? <SetVoiceEnds desk={desk} id={s.value} /> : null}
      </div>
      <div>
        {person ? (
          <span className="btn-row" role="group" aria-label={s.label}>
            <button type="button" className="btn btn-sm" disabled={off} onClick={onPick} data-testid={`pref-${s.key}-pick`}>
              {changed && here ? `${name ?? "New choice"} (change)` : here ? "Change" : "Choose"}
            </button>
            {here ? (
              <button type="button" className="btn btn-sm btn-ghost" disabled={off} onClick={() => onDraft(null)} data-testid={`pref-${s.key}-inherit`}>
                Use inherited
              </button>
            ) : null}
          </span>
        ) : (
          <select id={id} className="select" value={here ?? ""} disabled={off} onChange={(e) => onDraft(e.target.value || null)} data-testid={`pref-${s.key}-select`}>
            <option value="">Inherited: {inheritedText(s)}</option>
            {(s.options.includes(here ?? "") || !here ? s.options : [here, ...s.options]).map((o) => (
              <option key={o} value={o}>
                {optionText(o)}
              </option>
            ))}
          </select>
        )}
        <span className="small muted">
          {changed ? "Not saved yet. " : ""}
          {here ? (person ? `Without it: ${inheritedText(s)}` : "Set at this level") : "Not set at this level"}
          {!s.may_change && !locked ? ". Not open for you to change" : ""}
        </span>
      </div>
    </li>
  );
}

function MayChoose({ p, may, onChange, busy }: { p: StudioPreferences; may: Record<string, string[]>; onChange: (m: Record<string, string[]>) => void; busy: boolean }) {
  const closed = p.settings.filter((s) => s.options.length > 0 && s.key !== "mode");
  const toggle = (k: string, v: string) => {
    const now = may[k] ?? [];
    const next = now.includes(v) ? now.filter((x) => x !== v) : [...now, v];
    const out = { ...may, [k]: next };
    if (!next.length) delete out[k];
    onChange(out);
  };
  return (
    <details className="as-filters" data-testid="client-may">
      <summary>What clients may choose themselves</summary>
      <p className="small muted">Presenters and voices are opened with collections and recorded rights. For the other settings, tick the options a client&rsquo;s administrator may pick. Whether the choice is automatic is always open to them.</p>
      <div className="as-may">
        {closed.map((s) => (
          <fieldset key={s.key} disabled={busy}>
            <legend>{s.label}</legend>
            {s.options.map((o) => (
              <label key={o} className="check-row">
                <input type="checkbox" checked={(may[s.key] ?? []).includes(o)} onChange={() => toggle(s.key, o)} data-testid={`may-${s.key}-${o}`} />
                {optionText(o)}
              </label>
            ))}
          </fieldset>
        ))}
      </div>
    </details>
  );
}

function Form({ desk, p, place, onSaved, reload }: { desk: Desk; p: StudioPreferences; place: Place; onSaved: (message: string) => void; reload: () => void }) {
  const [draft, setDraft] = useState<Record<string, string | null>>({});
  const [names, setNames] = useState<Record<string, string>>({});
  const [may, setMay] = useState(p.client_may);
  const [pick, setPick] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const a = useAction();
  const mine = desk.admin || desk.clientAdmin;
  const changes = changesOf(p.settings, draft);
  const mayChanged = desk.admin && JSON.stringify(may) !== JSON.stringify(p.client_may);
  const count = Object.keys(changes).length + (mayChanged ? 1 : 0);
  const conflict = !!a.error && explainError(a.error).code === "VERSION_CONFLICT";
  const byKey = new Map(p.settings.map((s) => [s.key, s]));
  useEffect(() => {
    if (!count) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [count]);
  const save = async (reason: string) => {
    const ok = await a.run(async () => {
      await studioApi.savePreferences(place, { changes, expected_version: p.version, reason, ...(mayChanged ? { client_may: may } : {}) });
    });
    setAsking(false);
    if (ok) onSaved("The preferences were saved. They count for pieces planned from now on.");
  };
  const engine = draft.presenter_engine ?? byKey.get("presenter_engine")?.value;
  return (
    <div className="stack" data-testid="preferences" data-level={p.level} data-version={p.version}>
      {p.problem ? <Notice tone="warn">{p.problem}</Notice> : null}
      {!mine ? <RoleNote reason={desk.viewer ? "You can read these settings. A client administrator changes them." : "The client's administrator or a Super Admin changes these settings."} /> : null}
      {p.settings.some((s) => s.fallback) ? (
        <p className="small muted" data-testid="fallback-note">Values marked &ldquo;start value of the installation&rdquo; count only until something is set here.</p>
      ) : null}
      {GROUPS.map((g) => (
        <section key={g.title} aria-label={g.title}>
          <h3 className="as-h3">{g.title}</h3>
          <ul className="as-settings">
            {g.keys.map((k) => byKey.get(k)).filter((s): s is StudioSetting => !!s).map((s) => (
              <Setting key={s.key} desk={desk} s={s} draft={draft} name={names[s.key]} locked={!mine || a.busy} onDraft={(v) => setDraft((d) => ({ ...d, [s.key]: v }))} onPick={() => setPick(s.key)} />
            ))}
          </ul>
        </section>
      ))}
      {desk.admin && (p.level === "platform" || p.level === "client" || p.level === "brand") ? <MayChoose p={p} may={may} onChange={setMay} busy={a.busy} /> : null}
      <ActionStatus a={a} testId="preferences" />
      {conflict ? (
        <button type="button" className="btn" onClick={reload} data-testid="preferences-reload">
          Load the current values
        </button>
      ) : null}
      {mine ? (
        <div className="as-save" data-testid="preferences-bar">
          <span className="small" role="status">{count ? `${count} change${count === 1 ? "" : "s"} not saved` : "No changes"}</span>
          <span className="btn-row">
            <button type="button" className="btn btn-sm btn-ghost" disabled={!count || a.busy} onClick={() => (setDraft({}), setMay(p.client_may), a.reset())}>
              Discard
            </button>
            <button type="button" className="btn btn-sm btn-primary" disabled={!count || a.busy} onClick={() => setAsking(true)} data-testid="preferences-save">
              Save
            </button>
          </span>
        </div>
      ) : null}
      {asking ? (
        <ReasonDialog title={`Save for: ${LEVEL_TEXT[p.level]}`} confirmLabel="Save" busy={a.busy} onCancel={() => setAsking(false)} onConfirm={(r) => void save(r)} testId="preferences-reason">
          <p>These settings apply to every new piece at this level, unless a more specific level sets something else. Nothing is ordered and nothing is billed.</p>
        </ReasonDialog>
      ) : null}
      {pick ? (
        <PickDialog
          desk={desk}
          kind={PEOPLE_SETTINGS[pick].kind}
          language={PEOPLE_SETTINGS[pick].language}
          engine={pick === "avatar" && engine && engine !== "auto" ? engine : null}
          title={`Choose: ${byKey.get(pick)?.label ?? ""}`}
          picked={draft[pick] ?? byKey.get(pick)?.set_here}
          onClose={() => setPick(null)}
          onPick={(x) => (setDraft((d) => ({ ...d, [pick]: x.person_id })), setNames((n) => ({ ...n, [pick]: x.name })), setPick(null))}
        />
      ) : null}
    </div>
  );
}

export function PreferencesSection({ desk, tenantName, start }: { desk: Desk; tenantName: string | null; start?: { level: PrefLevel; id: string | null } }) {
  const id = useId();
  const { tenant, brand } = desk.at;
  const [level, setLevel] = useState<PrefLevel>(start?.level ?? "brand");
  const [target, setTarget] = useState<string>(start?.id ?? "");
  const [done, setDone] = useState<string | null>(null);
  const loadTargets = useCallback(async (): Promise<{ id: string; name: string }[]> => {
    if (!brand) return [];
    if (level === "channel") return (await accountsApi.list(tenant, { brand_id: brand, limit: 100 })).items.map((x) => ({ id: x.account_id, name: x.display_name || x.account_id }));
    if (level === "automation") return (await automationsApi.list(tenant, { brand_id: brand, limit: 100 })).items.map((x) => ({ id: x.automation_id, name: x.name }));
    return [];
  }, [tenant, brand, level]);
  const targets = useSandbox(desk.mode, loadTargets);
  const chosen = targets.state.data?.some((t) => t.id === target) ? target : (targets.state.data?.[0]?.id ?? "");
  const inner = level === "channel" || level === "automation";
  const waiting = inner && !chosen;
  const load = useCallback(async () => {
    if (waiting) return null;
    return studioApi.preferences({
      tenant: level === "platform" ? null : tenant,
      brand: level === "platform" || level === "client" ? null : brand,
      account: level === "channel" ? chosen : null,
      automation: level === "automation" ? chosen : null,
    });
  }, [waiting, level, tenant, brand, chosen]);
  const res = useSandbox(desk.mode, load);
  const levels: { v: PrefLevel; t: string }[] = desk.admin && !tenant ? [{ v: "platform", t: "The whole platform" }] : [
    ...(desk.admin ? [{ v: "platform" as const, t: "The whole platform" }] : []),
    ...(!desk.brandOnly ? [{ v: "client" as const, t: `Client${tenantName ? `: ${tenantName}` : ""}` }] : []),
    { v: "brand", t: "This brand" },
    { v: "channel", t: "One channel" },
    { v: "automation", t: "One automation" },
  ];
  const place: Place = { tenant: level === "platform" ? null : tenant, brand: level === "platform" || level === "client" ? null : brand, account: level === "channel" ? chosen : null, automation: level === "automation" ? chosen : null };
  return (
    <div className="stack">
    <section className="card" aria-label="Preferences">
      <div className="card-head">
        <h2>Preferences</h2>
      </div>
      <div className="card-body stack">
        <div className="as-search">
          <div className="field">
            <label htmlFor={`${id}-level`}>Settings for</label>
            <select id={`${id}-level`} className="select" value={level} onChange={(e) => (setLevel(e.target.value as PrefLevel), setDone(null))} data-testid="pref-level">
              {levels.map((l) => (
                <option key={l.v} value={l.v}>
                  {l.t}
                </option>
              ))}
            </select>
          </div>
          {inner ? (
            <div className="field">
              <label htmlFor={`${id}-target`}>{level === "channel" ? "Channel" : "Automation"}</label>
              <select id={`${id}-target`} className="select" value={chosen} disabled={!targets.state.data?.length} onChange={(e) => (setTarget(e.target.value), setDone(null))} data-testid="pref-target">
                {!targets.state.data?.length ? <option value="">{targets.state.status === "loading" ? "Loading…" : "None"}</option> : null}
                {(targets.state.data ?? []).map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          <ol className="as-path" aria-label="Order of the levels, the most specific wins">
            {["platform", "client", "brand", "channel", "automation", "request"].map((l) => (
              <li key={l} aria-current={l === level ? "step" : undefined}>
                {LEVEL_TEXT[l]}
              </li>
            ))}
          </ol>
        </div>
        {done ? <ActionStatus a={{ done, error: null }} testId="preferences-saved" /> : null}
        {inner && !targets.state.data ? (
          <SectionGate state={targets.state} retry={targets.retry} what={level === "channel" ? "Channels" : "Automations"} testId="preferences-gate">
            {() => null}
          </SectionGate>
        ) : waiting ? (
          <EmptyState icon="settings" title={level === "channel" ? "This brand has no channel yet" : "This brand has no automation yet"} testId="pref-no-target">
            The brand&rsquo;s own settings count until there is one.
          </EmptyState>
        ) : (
          <SectionGate state={res.state} retry={res.retry} what="Preferences" testId="preferences-gate">
            {(p) => (p ? <Form key={`${level}|${chosen}|${brand}|${tenant}|${p.version}`} desk={desk} p={p} place={place} onSaved={(m) => (setDone(m), res.refresh())} reload={res.retry} /> : null)}
          </SectionGate>
        )}
      </div>
    </section>
    {brand && (level === "brand" || level === "channel" || level === "automation") ? <Pronunciations desk={desk} /> : null}
    </div>
  );
}

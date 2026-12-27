"use client";

/**
 * Settings of the workflow steps that need a person or an engine (Select Avatar, Select Voice, narration, presenter, clips,
 * motion graphics): plain words instead of ids, the same picker as the studio, and what counts when a step only says "as set
 * in the preferences".
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { StudioSetting } from "../../contracts/generated";
import { useClientAudience } from "../../lib/use-audience";
import { optionText, originText, studioApi, type Kind } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { PersonDialog, PickDialog } from "./PeopleBrowser";
import type { Desk } from "./parts";
import { PersonPicture } from "./Previews";

type Config = Record<string, unknown>;
const STEPS: Record<string, { person?: { kind: Kind; field: string; what: string }; engine?: { field: string; label: string; setting: string; options: string[] }; cost?: number }> = {
  select_avatar: { person: { kind: "avatar", field: "avatar_id", what: "Presenter" } },
  select_voice: { person: { kind: "voice", field: "voice_id", what: "Voice" }, engine: { field: "speech_model", label: "Speech model", setting: "speech_model", options: ["automatic", "eleven_multilingual_v2", "eleven_v4", "eleven_v3", "eleven_flash_v2_5", "eleven_flash_v2"] } },
  generate_narration: { engine: { field: "engine", label: "Who speaks the script", setting: "narration", options: ["elevenlabs", "openai", "heygen", "none"] }, cost: 2_000 },
  generate_presenter_video: { engine: { field: "engine", label: "Presenter engine", setting: "presenter_engine", options: ["auto", "avatar_6", "avatar_3"] }, cost: 50_000 },
  generate_b_roll: { engine: { field: "engine", label: "Clips and pictures", setting: "broll", options: ["picture", "auto", "video_1", "elevenlabs_clip"] }, cost: 2_000 },
  generate_motion_graphics: { engine: { field: "engine", label: "Moving graphics", setting: "motion", options: ["own", "auto", "hyperframes"] }, cost: 2_000 },
};
export const hasStepSettings = (type: string): boolean => type in STEPS;

function Named({ desk, kind, id }: { desk: Desk; kind: Kind; id: string }) {
  const { tenant, brand } = desk.at;
  const [open, setOpen] = useState(false);
  const provider = kind === "avatar" ? ("heygen" as const) : ("elevenlabs" as const);
  const load = useCallback(() => studioApi.person({ provider_id: provider, kind, person_id: id }, { tenant, brand }), [provider, kind, id, tenant, brand]);
  const p = useSandbox(desk.mode, load);
  if (p.state.status === "error") return <p className="small" role="alert" data-testid="step-person" data-state="ERROR">{p.state.error?.status === 404 ? "The chosen person is not in the list any more, or not open to this client. Choose somebody else." : "The chosen person cannot be read now."}</p>;
  const d = p.state.data;
  if (!d) return <p className="small muted" role="status">Loading the chosen {kind === "avatar" ? "presenter" : "voice"}…</p>;
  return (
    <div className="as-step-person" data-testid="step-person" data-state="READY">
      {kind === "avatar" ? <PersonPicture p={d} tenant={tenant} /> : null}
      <span className="as-grow"><strong>{d.name}</strong>{!d.selectable ? <span className="small muted">{d.blocked_by.map((n) => n.message).join(" ")}</span> : null}</span>
      <button type="button" className="btn btn-sm btn-ghost" onClick={() => setOpen(true)}>{kind === "avatar" ? "Look" : "Listen"}</button>
      {open ? <PersonDialog desk={desk} who={d} onClose={() => setOpen(false)} /> : null}
    </div>
  );
}

export function StepSettings({ desk, type, config, readOnly, automation, language, onConfig }: { desk: Desk; type: string; config: Config; readOnly: boolean; automation: string; language: string | null; onConfig: (c: Config) => void }) {
  useClientAudience();
  const id = useId();
  const step = STEPS[type];
  const { tenant, brand } = desk.at;
  const load = useCallback(() => studioApi.preferences({ tenant, brand, automation }), [tenant, brand, automation]);
  const prefs = useSandbox(desk.mode, load);
  const [picking, setPicking] = useState(false);
  const set = (x: Config) => onConfig(Object.fromEntries(Object.entries({ ...config, ...x }).filter(([, v]) => v !== undefined && v !== null && v !== "")));
  const setting = (key: string): StudioSetting | undefined => prefs.state.data?.settings.find((s) => s.key === key);
  const counts = (key: string, person = false) => {
    const s = setting(key);
    if (!s) return <span className="small muted">{prefs.state.status === "error" ? "What the preferences say cannot be read now." : "Reading the preferences…"}</span>;
    const v = person ? (s.value_name ?? (s.value ? "somebody who is not in the stored list" : "nobody named")) : optionText(s.value);
    return <span className="small muted" data-testid={`step-inherited-${key}`}>In the preferences: {v} ({originText(s).replace(/^./, (x) => x.toLowerCase())}).</span>;
  };
  const person = step.person;
  const personKey = person ? (person.kind === "avatar" ? "avatar" : language === "hi" ? "voice_hi" : "voice_en") : "";
  const mode = typeof config.mode === "string" ? config.mode : "inherit";
  const named = person && typeof config[person.field] === "string" ? (config[person.field] as string) : null;
  const engine = step.engine;
  const now = engine && typeof config[engine.field] === "string" ? (config[engine.field] as string) : "inherit";
  const open = (key: string, v: string) => desk.admin || !setting(key) || setting(key)!.options.includes(v);
  const cost = typeof config.max_microcredits === "number" ? config.max_microcredits : null;
  const [money, setMoney] = useState(cost === null ? "" : String(cost / 1_000_000));
  const badMoney = money.trim() !== "" && !(Number(money) >= 0 && Number(money) <= 5);
  return (
    <div className="stack" data-testid="step-settings" data-step={type}>
      {person ? (
        <>
          <div className="field">
            <label htmlFor={`${id}-mode`}>How the {person.what.toLowerCase()} is chosen</label>
            <select id={`${id}-mode`} className="select" value={mode} disabled={readOnly} data-testid="cfg-mode" onChange={(e) => (e.target.value === "manual" && !named ? setPicking(true) : set(e.target.value === "manual" ? { mode: "manual" } : { mode: e.target.value === "inherit" ? undefined : e.target.value, [person.field]: undefined }))}>
              <option value="inherit">As set in the preferences</option>
              <option value="automatic">Automatic: best match open to the brand</option>
              <option value="manual">Always the same {person.what.toLowerCase()}</option>
            </select>
          </div>
          {named ? <Named desk={desk} kind={person.kind} id={named} /> : null}
          {named || mode === "manual" ? <span><button type="button" className="btn btn-sm" disabled={readOnly} onClick={() => setPicking(true)} data-testid="step-pick">{named ? `Choose another ${person.what.toLowerCase()}` : `Choose the ${person.what.toLowerCase()}`}</button></span> : null}
          {mode === "inherit" ? <>{counts("mode")}{counts(personKey, true)}</> : null}
        </>
      ) : null}
      {engine ? (
        <div className="field">
          <label htmlFor={`${id}-e`}>{engine.label}</label>
          <select id={`${id}-e`} className="select" value={now} disabled={readOnly} data-testid={`cfg-${engine.field}`} onChange={(e) => set({ [engine.field]: e.target.value === "inherit" ? undefined : e.target.value })}>
            <option value="inherit">As set in the preferences</option>
            {engine.options.map((o) => (<option key={o} value={o}>{optionText(o)}{open(engine.setting, o) ? "" : " (not open to this client)"}</option>))}
          </select>
          {now === "inherit" ? counts(engine.setting) : !open(engine.setting, now) ? <span className="field-hint" role="alert">This is not open to the client, so the preference counts instead.</span> : null}
        </div>
      ) : null}
      {step.cost !== undefined ? (
        <div className="field">
          <label htmlFor={`${id}-c`}>Most this step may cost (USD)</label>
          <input id={`${id}-c`} className="input" inputMode="decimal" value={money} disabled={readOnly} placeholder={`usual limit ${step.cost / 1_000_000}`} aria-invalid={badMoney} data-testid="cfg-max_microcredits"
            onChange={(e) => {
              const v = e.target.value;
              setMoney(v);
              if (v.trim() === "") set({ max_microcredits: undefined });
              else if (Number(v) >= 0 && Number(v) <= 5) set({ max_microcredits: Math.round(Number(v) * 1_000_000) });
            }} />
          {badMoney ? <span className="field-hint" role="alert">Between 0 and 5.</span> : <span className="field-hint">A ceiling, not a price. Simulated runs cost nothing.</span>}
        </div>
      ) : null}
      <span className="small"><Link href={`/avatar-studio/preferences?level=automation&id=${encodeURIComponent(automation)}${tenant ? `&tenant=${encodeURIComponent(tenant)}` : ""}${brand ? `&brand=${encodeURIComponent(brand)}` : ""}`} data-testid="step-preferences">Preferences of this automation</Link></span>
      {picking && person ? (
        <PickDialog desk={desk} kind={person.kind} title={`Choose the ${person.what.toLowerCase()}`} picked={named} language={person.kind === "voice" ? language : null} onClose={() => setPicking(false)} onPick={(p) => (set({ mode: "manual", [person.field]: p.person_id }), setPicking(false))} />
      ) : null}
    </div>
  );
}

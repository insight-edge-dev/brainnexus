"use client";

/**
 * The brand itself (Mission 45, T16): who it speaks to, how, in which colours, with which plan, who approves and presents.
 * The list shows what is really stored and what applies where nothing was chosen; the form saves what belongs to the brand,
 * the other points have their own page.
 */
import Link from "next/link";
import { useCallback, useId } from "react";
import type { BrandBasicsOut, BrandOut } from "../../contracts/generated";
import { useKept } from "../../lib/kept";
import { COLOURS, HEX, POINT_PAGE, launchApi, readable } from "../../lib/launch-client";
import type { ApiMode } from "../../lib/mode";
import { clientsApi } from "../../lib/multiclient-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, rememberScope, useAction, type Action } from "../m37/common";
import { LoadingState, StatusBadge } from "../ui/primitives";
import { Field, SaveRow, useErrors } from "./fields";

const STATE = { set: ["ok", "Chosen"], standard: ["idle", "Standard"], open: ["pending", "Open"] } as const;
const TEXTS = ["audience", "tone", "brand_voice", "timezone", "approval_policy"] as const;
type Form = Record<(typeof TEXTS)[number] | (typeof COLOURS)[number]["key"] | "pillars", string>;

function formOf(b: BrandOut): Form {
  const t = (k: string) => (typeof b.settings[k] === "string" ? (b.settings[k] as string) : "");
  return {
    ...(Object.fromEntries([...TEXTS, ...COLOURS.map((c) => c.key)].map((k) => [k, t(k)])) as Omit<Form, "pillars">),
    pillars: Array.isArray(b.settings.content_pillars) ? (b.settings.content_pillars as string[]).join(", ") : "",
  };
}

export function BrandBasics({ mode, tid, brandId, can, actorId }: { mode: ApiMode; tid: string; brandId: string; can: boolean; actorId: string | null }) {
  const load = useCallback(() => Promise.all([launchApi.basics(tid, brandId), clientsApi.brand(tid, brandId)]).then(([list, brand]) => ({ list, brand })), [tid, brandId]);
  const got = useSandbox<{ list: BrandBasicsOut; brand: BrandOut }>(mode, load);
  const a = useAction();
  const d = got.state.data;
  if (got.state.status === "error" && !d)
    return (
      <div className="stack" data-testid="basics-error">
        <ActionError error={got.state.error} />
        <div><button type="button" className="btn btn-sm" onClick={got.retry}>Try again</button></div>
      </div>
    );
  if (!d || d.list.brand_id !== brandId) return <LoadingState label="Loading the brand…" rows={3} />;
  return (
    <div className="card card-pad stack" data-testid="basics" data-ready={d.list.ready}>
      <p style={{ margin: 0 }}><strong>{d.list.ready} of {d.list.items.length}</strong> chosen. The properties can start without the rest; the text beside each point says what applies until then.</p>
      <ul className="list">
        {d.list.items.map((i) => {
          const page = POINT_PAGE[i.key];
          return (
            <li key={i.key} className="list-row" data-testid="basics-point" data-key={i.key} data-state={i.state}>
              <span><strong>{i.label}</strong><br /><span className="small muted" style={{ overflowWrap: "anywhere" }}>{i.detail}</span></span>
              <span className="btn-row" style={{ alignItems: "center" }}>
                <StatusBadge value={STATE[i.state][0]} label={STATE[i.state][1]} />
                {page ? <Link className="btn btn-sm" href={`${page.href}?tenant=${encodeURIComponent(tid)}&brand=${encodeURIComponent(brandId)}`} onClick={() => rememberScope(tid, brandId)}>{page.label}</Link> : null}
              </span>
            </li>
          );
        })}
      </ul>
      {can ? <BasicsForm key={JSON.stringify(formOf(d.brand))} tid={tid} b={d.brand} a={a} kept={`${actorId ?? ""}:${brandId}:basics`} onSaved={got.refresh} /> : <p className="small muted" data-testid="basics-read-only" style={{ margin: 0 }}>You can read this. An administrator changes it.</p>}
      <ActionStatus a={a} testId="basics" />
    </div>
  );
}

const ZONES: string[] = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];

function zoneOk(z: string): boolean {
  try {
    return !!new Intl.DateTimeFormat("en", { timeZone: z });
  } catch {
    return false;
  }
}

function BasicsForm({ tid, b, a, kept, onSaved }: { tid: string; b: BrandOut; a: Action; kept: string; onSaved: () => void }) {
  const id = useId();
  const stored = formOf(b);
  const [v, setV] = useKept<Form>(kept, stored);
  const pillars = v.pillars.split(",").map((x) => x.trim()).filter(Boolean);
  const { shown, wrong, submit } = useErrors<string>({
    pillars: pillars.length > 20 ? "At most 20 themes." : pillars.some((x) => x.length > 80) ? "Each theme has at most 80 letters. Put a comma between two themes." : null,
    timezone: v.timezone && !zoneOk(v.timezone.trim()) ? "This time zone is not known. Choose one from the list, for example Asia/Kolkata." : null,
    ...Object.fromEntries(COLOURS.map((c) => [c.key, v[c.key] && !HEX.test(v[c.key].trim()) ? "Write the colour as # and six digits, for example #1A2B3C." : null])),
  });
  const set = (k: keyof Form) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value });
  const both = HEX.test(v.color_text) && HEX.test(v.color_background);
  const save = () =>
    void a.run(async () => {
      const changed: Record<string, unknown> = {};
      for (const k of [...TEXTS, ...COLOURS.map((c) => c.key)]) if (v[k].trim() !== stored[k]) changed[k] = v[k].trim();
      if (v.pillars !== stored.pillars) changed.content_pillars = pillars.length ? pillars : "";
      if (!Object.keys(changed).length) return "Nothing was changed.";
      try {
        await clientsApi.updateBrand(tid, b.brand_id, { expected_version: b.version, settings: changed });
      } finally {
        onSaved(); // also after a refusal: somebody else may have changed the brand
      }
      return "Saved.";
    });
  return (
    <form className="stack" data-testid="basics-form" noValidate onSubmit={(e) => submit(e, save)}>
      <fieldset disabled={a.busy} className="form-grid" style={{ border: 0, padding: 0, margin: 0 }}>
        <Field id={`${id}-a`} label="Who the brand speaks to"><textarea id={`${id}-a`} className="textarea" data-testid="basics-audience" value={v.audience} maxLength={1000} onChange={set("audience")} /></Field>
        <Field id={`${id}-v`} label="What its voice is like"><textarea id={`${id}-v`} className="textarea" data-testid="basics-voice" value={v.brand_voice} maxLength={500} placeholder="for example: like a patient teacher, short sentences, no slang" onChange={set("brand_voice")} /></Field>
        <Field id={`${id}-t`} label="Tone in a few words"><input id={`${id}-t`} className="input" data-testid="basics-tone" value={v.tone} maxLength={200} placeholder="for example: calm, plain" onChange={set("tone")} /></Field>
        <Field id={`${id}-p`} label="Main themes" hint="With a comma between them" error={shown.pillars}><input id={`${id}-p`} className="input" data-testid="basics-pillars" value={v.pillars} maxLength={1700} onChange={set("pillars")} /></Field>
        <Field id={`${id}-z`} label="Time zone" error={shown.timezone}><input id={`${id}-z`} className="input" data-testid="basics-timezone" list={`${id}-zones`} value={v.timezone} maxLength={64} placeholder="for example: Asia/Kolkata" onChange={set("timezone")} /></Field>
        <Field id={`${id}-o`} label="Who approves a piece">
          <select id={`${id}-o`} className="select" data-testid="basics-approval" value={v.approval_policy} onChange={set("approval_policy")}>
            <option value="">As set for the whole client</option>
            <option value="single_independent">One other person</option>
            <option value="dual_independent">Two different people</option>
          </select>
        </Field>
      </fieldset>
      <datalist id={`${id}-zones`}>{ZONES.map((z) => <option key={z} value={z} />)}</datalist>
      <fieldset disabled={a.busy} className="stack" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="field-label">Colours of new pieces</legend>
        <div className="form-grid">
          {COLOURS.map((c) => (
            <div key={c.key} style={{ display: "flex", gap: "0.5rem", alignItems: "stretch" }}>
              <span className="swatch" aria-hidden="true" style={{ background: HEX.test(v[c.key].trim()) ? v[c.key].trim() : "transparent" }} />
              <div style={{ flex: 1 }}><Field id={`${id}-${c.key}`} label={c.label} error={shown[c.key]}><input id={`${id}-${c.key}`} className="input" data-testid={`basics-${c.key}`} value={v[c.key]} maxLength={7} placeholder="#1A2B3C" onChange={set(c.key)} /></Field></div>
            </div>
          ))}
        </div>
        {both && readable(v.color_text, v.color_background) < 4.5 ? <p className="small" data-testid="basics-contrast" style={{ margin: 0 }}>This text is hard to read on this background. In finished pieces it is replaced by black or white.</p> : null}
        <p className="small muted" style={{ margin: 0 }}>Empty means: the neutral colour of the platform. A typeface of your own needs its licensed font file, which the platform administrator adds. A logo is not placed on pieces yet.</p>
      </fieldset>
      <SaveRow can busy={a.busy} wrong={wrong} label="Save the brand" testId="basics-save" />
    </form>
  );
}

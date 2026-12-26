"use client";

/** The fields of a reporting source and of a journey (Mission 45). Everything that exists already is chosen, never typed. */
import { useCallback } from "react";
import type { JourneyChoices } from "../../contracts/generated";
import { conversionsApi } from "../../lib/conversions-client";
import { platformLabel } from "../../lib/format";
import type { RegistryDraft } from "../../lib/registries-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError } from "../m37/common";

export function MeasuringFields({ kind, brandId, d, set }: { kind: "callback_source" | "journey"; brandId: string; d: RegistryDraft; set: (p: Partial<RegistryDraft>) => void }) {
  const load = useCallback(() => conversionsApi.choices(brandId), [brandId]);
  const { state } = useSandbox<JourneyChoices>("connected-sandbox", load);
  const c = state.data;
  if (state.error) return <ActionError error={state.error} testId="measuring-error" />;
  if (!c) return <p className="small muted" role="status">Loading what can be chosen…</p>;
  const input = (k: "provider" | "providerAccount" | "keyRef" | "title" | "expiresOn", label: string, type = "text") => (
    <label className="field">
      <span>{label}</span>
      <input className="input" type={type} maxLength={120} value={d[k]} onChange={(e) => set({ [k]: e.target.value })} data-testid={`registry-${k}`} />
    </label>
  );
  const select = (k: "destination" | "jobId" | "source" | "consent", label: string, items: { value: string; label: string }[], none: string, also: Partial<RegistryDraft> = {}) => (
    <label className="field">
      <span>{label}</span>
      <select className="select" value={d[k]} onChange={(e) => set({ [k]: e.target.value, ...also })} data-testid={`registry-${k}`}>
        <option value="">{none}</option>
        {items.map((i) => <option key={i.value} value={i.value}>{i.label}</option>)}
      </select>
    </label>
  );
  const plain = (v: string[]) => v.map((x) => ({ value: x, label: x }));
  if (kind === "callback_source")
    return (
      <>
        {select("destination", "Page it reports about", plain(c.destinations), c.destinations.length ? "Choose a page" : "No page is registered yet")}
        {input("provider", "Provider")}
        {input("providerAccount", "Account at the provider, for example the address of the website")}
        {input("keyRef", "Name of its key on the server")}
      </>
    );
  const piece = c.pieces.find((p) => p.job_id === d.jobId);
  return (
    <>
      {input("title", "Title")}
      {select("jobId", "Published piece", c.pieces.map((p) => ({ value: p.job_id, label: `${platformLabel(p.platform)}: ${p.title}${p.practice ? " (practice, not real)" : ""}` })), c.pieces.length ? "Choose a piece" : "No published piece links to a registered page", { destination: "", source: "" })}
      {select("destination", "Page it leads to", plain(piece?.destinations ?? []), "Choose a page", { source: "" })}
      {select("source", "Who reports what happens there", c.sources.filter((s) => s.destination === d.destination).map((s) => ({ value: s.source, label: s.source })), "Nobody yet: people record it by hand")}
      {select("consent", "Consent to measure", plain(c.consents), c.consents.length ? "Choose a consent" : "No consent is registered yet")}
      {input("expiresOn", "Last day", "date")}
    </>
  );
}

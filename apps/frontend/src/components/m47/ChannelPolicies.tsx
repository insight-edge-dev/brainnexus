"use client";

/**
 * What may go out on each channel of a brand, and its emergency stop (Mission 47, PROPOSED).
 * GET /publishing/policies · PUT /publishing/policies/{account} · POST …/stop. The server keeps every rule right before a piece goes out;
 * without saved rules nothing goes out by itself. Below them stand the uploads and the standing permissions of the channel.
 */
import { useCallback, useState } from "react";
import type { ChannelPolicy, PolicyRules } from "../../contracts/generated";
import { platformName } from "../../lib/command";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { channelApi } from "../../lib/publishing-client";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice } from "../ui/primitives";
import { UploadPermissions } from "./UploadPermissions";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const LANGUAGE = { en: "English", hi: "Hindi" } as const;

export function ChannelPolicies({ mode, brandId, roles, under }: { mode: ApiMode; brandId: string; roles: string[] | null; under: string }) {
  const list = useSandbox(mode, useCallback(() => channelApi.policies(brandId), [brandId]));
  return (
    <section className="card" aria-labelledby="ch-policy-h" data-testid="channel-policies">
      <div className="card-head">
        <div>
          <h2 id="ch-policy-h">What may go out on each channel</h2>
          <p>The rules are checked again right before every piece. Without saved rules nothing goes out by itself.</p>
        </div>
      </div>
      <div className="card-body stack">
        <SectionGate state={list.state} retry={list.retry} what="The rules of the channels" testId="ch-policy-state" rows={1}>
          {(d) =>
            d.items.length ? (
              <ul className="list">{d.items.map((c) => <Channel key={`${c.account_id}-${c.version}`} c={c} roles={roles} onDone={list.refresh} />)}</ul>
            ) : (
              <EmptyState title="No channel for this brand" testId="ch-policy-empty">Add one under {under} first.</EmptyState>
            )
          }
        </SectionGate>
      </div>
    </section>
  );
}

function said(c: ChannelPolicy): string {
  const r = c.rules;
  return [
    r.languages?.length ? r.languages.map((x) => LANGUAGE[x]).join(" and ") : "every language",
    r.categories?.length ? r.categories.map((x) => c.category_names[x] ?? "a removed category").join(", ") : "every category",
    r.days?.length ? r.days.map((x) => DAYS[x - 1]).join(", ") : "every day",
    r.from_time && r.to_time ? `${r.from_time} to ${r.to_time} (${c.timezone})` : "at any hour",
    r.min_score != null ? `at least ${r.min_score} points` : null,
    r.needs_logo ? "only with an approved logo" : null,
    r.max_age_days ? `up to ${r.max_age_days} days after its approval` : null,
    `at most ${r.max_attempts ?? 5} tries`,
  ].filter(Boolean).join("; ");
}

function Channel({ c, roles, onDone }: { c: ChannelPolicy; roles: string[] | null; onDone: () => void }) {
  const act = useAction();
  const [r, setR] = useState<PolicyRules>(c.rules);
  const [why, setWhy] = useState("");
  const [stopping, setStopping] = useState(false);
  const block = roleBlock(roles, { anyOf: ["release_human"], what: "Setting the rules of a channel" });
  const noStop = roleBlock(roles, { anyOf: ["release_human", "release_reviewer", "publisher"], what: "Stopping a channel" });
  const flip = <T,>(list: T[] | null | undefined, x: T): T[] | null => {
    const next = (list ?? []).includes(x) ? (list ?? []).filter((y) => y !== x) : [...(list ?? []), x];
    return next.length ? next : null;
  };
  const half = !!r.from_time !== !!r.to_time || (!!r.from_time && r.from_time === r.to_time);
  const done = (ok: boolean) => {
    if (ok) onDone();
  };
  const save = () => act.run(async () => void (await channelApi.savePolicy(c.account_id, { ...r, days: r.days ? [...r.days].sort() : null, expected_version: c.version, reason: why.trim() }))).then(done);
  const number = (k: "min_score" | "max_age_days" | "max_attempts", label: string, min: number, max: number) => (
    <label className="field">
      <span>{label}</span>
      <input className="input" type="number" min={min} max={max} value={r[k] ?? ""} data-testid={`policy-${k}`} onChange={(e) => setR({ ...r, [k]: e.target.value === "" ? (k === "max_attempts" ? undefined : null) : Number(e.target.value) })} />
    </label>
  );
  return (
    <li className="list-row stack" style={{ alignItems: "stretch" }} data-testid="channel-policy" data-account={c.account_id} data-state={c.state}>
      <div className="btn-row" style={{ justifyContent: "space-between" }}>
        <strong>{platformName(c.platform)}: {c.account_name}</strong>
        <span className={`badge ${c.state === "active" ? "badge-ok" : c.state === "paused" ? "badge-bad" : "badge-hold"}`} data-testid="policy-state">
          {c.state === "active" ? "Rules in force" : c.state === "paused" ? "Stopped" : "No rules yet"}
        </span>
      </div>
      {c.state === "paused" ? <Notice tone="warn">Nothing goes out on this channel. {c.set_by ?? "A person"} stopped it{c.set_at ? `, ${formatUtc(c.set_at)}` : ""}: {c.reason} Saving the rules opens it again.</Notice> : null}
      {c.state === "active" ? <p className="small" data-testid="policy-said">Allowed: {said(c)}. Set by {c.set_by ?? "a person"}{c.set_at ? `, ${formatUtc(c.set_at)}` : ""}.</p> : null}
      <p className="small muted">
        {c.limits.length ? c.limits.map((x) => `${x.format.replaceAll("_", " ")}: ${x.per_day ?? "no number"} a day`).join("; ") : "No number per day is set"}. {c.min_gap_minutes != null ? `At least ${c.min_gap_minutes} minutes apart. ` : ""}
        {c.quiet_from && c.quiet_to ? `Quiet from ${c.quiet_from} to ${c.quiet_to}. ` : ""}These numbers are set in the content calendar.{c.open_corrections ? ` ${c.open_corrections} open corrections on this channel.` : ""}
      </p>
      <details data-testid="policy-form">
        <summary>{c.version ? "Change the rules" : "Set the rules"}</summary>
        <form className="stack" onSubmit={(e) => { e.preventDefault(); if (!block && !half && !act.busy && why.trim().length >= 3) void save(); }}>
          <fieldset className="btn-row"><legend className="small">Languages (none chosen: every language)</legend>
            {(["en", "hi"] as const).map((x) => <label className="check-row" key={x}><input type="checkbox" data-testid={`policy-${x}`} checked={!!r.languages?.includes(x)} onChange={() => setR({ ...r, languages: flip(r.languages, x) })} /> {LANGUAGE[x]}</label>)}
          </fieldset>
          {Object.keys(c.category_names).length ? (
            <fieldset className="btn-row"><legend className="small">Categories (none chosen: every category)</legend>
              {Object.entries(c.category_names).map(([x, name]) => <label className="check-row" key={x}><input type="checkbox" checked={!!r.categories?.includes(x)} onChange={() => setR({ ...r, categories: flip(r.categories, x) })} /> {name}</label>)}
            </fieldset>
          ) : null}
          <fieldset className="btn-row"><legend className="small">Days (none chosen: every day)</legend>
            {DAYS.map((x, i) => <label className="check-row" key={x}><input type="checkbox" data-testid={`policy-day-${i + 1}`} checked={!!r.days?.includes(i + 1)} onChange={() => setR({ ...r, days: flip(r.days, i + 1) })} /> {x}</label>)}
          </fieldset>
          {(["from_time", "to_time"] as const).map((k) => (
            <label className="field" key={k}><span>{k === "from_time" ? "From" : "To"} ({c.timezone}; empty: any hour)</span>
              <input className="input" type="time" value={r[k] ?? ""} data-testid={`policy-${k}`} onChange={(e) => setR({ ...r, [k]: e.target.value || null })} />
            </label>
          ))}
          {number("min_score", "Lowest score of the quality check (empty: no such rule)", 0, 100)}
          {number("max_age_days", "Days a piece stays usable after its approval (empty: no such rule)", 1, 365)}
          {number("max_attempts", "Tries before a person looks at it", 1, 10)}
          <label className="check-row"><input type="checkbox" checked={!!r.needs_logo} onChange={(e) => setR({ ...r, needs_logo: e.target.checked })} /> Only while an approved logo of the brand may be used</label>
          <label className="field"><span>Reason</span><input className="input" value={why} maxLength={500} data-testid="policy-reason" onChange={(e) => setWhy(e.target.value)} /></label>
          <div className="btn-row"><button type="submit" className="btn btn-sm btn-primary" data-testid="policy-save" disabled={act.busy || !!block || half || why.trim().length < 3}>Save these rules</button></div>
          <RoleNote reason={block} testId="policy-role-note" />
        </form>
      </details>
      {c.state !== "paused" && !noStop ? <div className="btn-row"><button type="button" className="btn btn-sm btn-danger" data-testid="policy-stop" disabled={act.busy} onClick={() => setStopping(true)}>Stop this channel now</button></div> : null}
      {stopping ? (
        <ReasonDialog title={`Stop ${c.account_name}?`} confirmLabel="Stop it" tone="danger" busy={act.busy} testId="policy-stop-dialog" onCancel={() => setStopping(false)}
          onConfirm={(reason) => { setStopping(false); void act.run(async () => void (await channelApi.stop(c.account_id, reason))).then(done); }}>
          <p>Nothing goes out on this channel any more, also what already has a GO. What is published stays where it is.</p>
        </ReasonDialog>
      ) : null}
      <ActionStatus a={act} testId="policy-action" />
      {c.platform === "youtube" || c.platform === "whatsapp" ? <UploadPermissions accountId={c.account_id} roles={roles} version={c.version} /> : null}
    </li>
  );
}

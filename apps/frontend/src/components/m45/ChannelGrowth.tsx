"use client";

/**
 * How the channels develop (Mission 45; GET /channel-growth): the figures people entered and approved over time, the pieces that invite to
 * a channel, and whether its audience is tired of posts. What nobody entered is unknown, never 0. Nothing is fetched and nothing is posted.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { ChannelGrowth as View, GrowthAccount, GrowthSeries } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { formatUtc, humanize, platformLabel, regionName } from "../../lib/format";
import { growthApi, registriesApi } from "../../lib/registries-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { useClientRead } from "../ClientReadGate";
import { newKey, useActorRoles, usePropertyLimit, YOUR_PROPERTY } from "../forms/shared";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";
import { FilterSelect } from "../ui/kit";
import { TrendChart } from "../ui/surface";
import { figures } from "./NextSteps";
import { RegistryReview } from "./RegistryReview";

const NAME: Record<string, string> = { new_followers: "New followers", unfollows: "People who left", poll_votes: "Votes in polls" };
const nameOf = (m: string) => NAME[m] ?? humanize(m);
const MISSING = { TIMES: "the shortest gap and the quiet hours", DAY: "the most posts on one day", AUDIENCE: "a word about the audience that still counts" } as const;
const STATE = { ACTIVE: "approved", PENDING_REVIEW: "waits for another person", REJECTED: "rejected" } as const;
const lineOf = (s: GrowthSeries) => `${nameOf(s.metric)}${s.region ? `, only ${regionName(s.region)}` : ""}${s.kind === "native" ? "" : `, ${humanize(s.kind).toLowerCase()}`}${s.days ? `, per ${s.days === 1 ? "day" : `${s.days} days`}` : ""}${s.practice ? " (practice, not real)" : ""}`;
const day = (iso: string) => iso.slice(0, 10);

export function ChannelGrowth({ brandId }: { brandId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="card fold" data-testid="channel-growth" onToggle={(e) => e.currentTarget.open && setOpen(true)}>
      <summary>How the channels develop</summary>
      {open ? <div className="card-body stack"><Growth brandId={brandId} /></div> : null}
    </details>
  );
}

function Growth({ brandId }: { brandId: string }) {
  const load = useCallback(() => growthApi.view(brandId), [brandId]);
  const { state, refresh } = useSandbox<View>("connected-sandbox", load);
  const roles = useActorRoles("connected-sandbox");
  const reading = useClientRead();
  const v = state.data;
  if (state.error) return <ActionError error={state.error} testId="channel-growth-error" />;
  if (!v) return <p className="small muted" role="status">Loading the channels…</p>;
  return (
    <>
      <Figures v={v} />
      <Invitations v={v} />
      <section className="stack" aria-labelledby="audience-h" data-testid="audience">
        <h3 id="audience-h" style={{ margin: 0 }}>Is the audience tired of posts?</h3>
        <p className="small muted" style={{ margin: 0 }}>A person looks at who left and what people answer, and says until when posting may go on. Another person approves it. Without it nothing goes out by itself; a person can still release a piece.</p>
        {v.accounts.length ? v.accounts.map((a) => <Audience key={a.account_id} a={a} brandId={brandId} roles={roles} onDone={refresh} />) : <p className="small muted" style={{ margin: 0 }} data-testid="audience-none">This brand has no account yet. {reading ? null : <Link href="/workspace?tab=accounts">Set up an account</Link>}</p>}
      </section>
    </>
  );
}

function Figures({ v }: { v: View }) {
  const known = v.channels.filter((c) => c.series.length);
  const [id, setId] = useState("");
  const [line, setLine] = useState("");
  const c = known.find((x) => x.channel_id === id) ?? known[0];
  const keyOf = (s: GrowthSeries) => [s.metric, s.kind, s.unit, s.days, s.practice, s.region].join("|");
  if (!c) return <p className="small muted" style={{ margin: 0 }} data-testid="growth-none">No figure of a channel is approved yet, so nothing is known about its followers. Enter figures by hand on this page; another person approves them.</p>;
  const s = c.series.find((x) => keyOf(x) === line) ?? c.series.find((x) => x.stands && !x.practice && !x.region) ?? c.series[0];
  const last = s.points[s.points.length - 1];
  const n = (x: number) => x.toLocaleString("en");
  return (
    <section className="stack" aria-labelledby="growth-h" data-testid="growth-figures" data-channel={c.channel_id}>
      <h3 id="growth-h" style={{ margin: 0 }}>Figures over time</h3>
      <div className="grid grid-2">
        <FilterSelect label="Channel" value={c.channel_id} onChange={(x) => { setId(x); setLine(""); }} options={known.map((x) => ({ value: x.channel_id, label: x.label ?? x.channel_id }))} testId="growth-channel" />
        <FilterSelect label="Figure" value={keyOf(s)} onChange={setLine} options={c.series.map((x) => ({ value: keyOf(x), label: lineOf(x) }))} testId="growth-line" />
      </div>
      <p className="small" style={{ margin: 0 }} data-testid="growth-last">
        {last.value === null ? `Not known on ${day(last.end_at)}: ${last.reason ?? "no reason was given"}.` : `${n(last.value)} ${s.stands ? "on" : "until"} ${day(last.end_at)}.`}
        {s.change === null ? "" : ` ${s.change > 0 ? "+" : ""}${n(s.change)} since ${day(s.points[s.points.length - 2].end_at)}. Why is not known from this figure.`}
      </p>
      <TrendChart label={`${c.label ?? c.channel_id}: ${lineOf(s)}`} now={s.points.map((x) => x.value)} days={s.points.map((x) => day(x.end_at))} unit={s.unit === "count" ? undefined : s.unit} />
      <p className="small muted" style={{ margin: 0 }} data-testid="growth-regions">
        {c.series.some((x) => x.region && !x.practice) ? "Figures of one region stand for themselves. They are not added up, and a region nobody entered is unknown." : "Nobody has entered where the followers are. That is unknown."}
      </p>
      {c.unknown.length ? <p className="small muted" style={{ margin: 0 }} data-testid="growth-unknown">Nobody has entered: {c.unknown.map((m) => nameOf(m).toLowerCase()).join(", ")}. That is unknown, not 0. WhatsApp shows some of it only for some channels.</p> : null}
    </section>
  );
}

function Invitations({ v }: { v: View }) {
  const reading = useClientRead();
  const name = (id: string) => v.accounts.find((a) => a.account_id === id)?.name ?? id;
  return (
    <section className="stack" aria-labelledby="invitations-h" data-testid="invitations">
      <h3 id="invitations-h" style={{ margin: 0 }}>Invitations to a channel</h3>
      {v.invitations.length ? (
        <ul className="list" style={{ margin: 0, padding: 0 }}>
          {v.invitations.map((x) => (
            <li key={x.content_id} className="list-row" data-testid="invitation" data-status={x.status}>
              <div className="stack" style={{ gap: 4, minWidth: 0, overflowWrap: "anywhere" }}>
                <span className="small"><strong><Link href={contentHref(x.content_id, reading?.tenant_id ?? null)}>{x.title}</Link></strong> ({platformLabel(x.platform)}) invites to <strong>{name(x.account_id)}</strong>: “{x.words}” → {x.destination}</span>
                <span className="small muted">{STATE[x.status]}. {x.figures ? figures(x.figures) : "Not measured: no counted journey starts at this piece."}</span>
              </div>
            </li>
          ))}
        </ul>
      ) : <p className="small muted" style={{ margin: 0 }}>No piece invites to a channel yet. Choose “Invites to follow one of our channels” under what a piece asks its reader to do.</p>}
      <p className="small muted" style={{ margin: 0 }}>A click is no follower. Where a follower came from is not known.</p>
    </section>
  );
}

function Audience({ a, brandId, roles, onDone }: { a: GrowthAccount; brandId: string; roles: string[] | null; onDone: () => void }) {
  const act = useAction();
  const reading = useClientRead();
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ looked: "", on: "", until: "" });
  const limit = usePropertyLimit("connected-sandbox", YOUR_PROPERTY);
  const block = roleBlock(roles, ROLE_REQUIREMENTS.registryAuthor);
  const e = a.audience;
  const missing = f.looked.trim().length < 10 || !f.on || !f.until || f.until <= f.on;
  const send = (action: "RECORD" | "REVOKE") =>
    void act
      .run(async () => {
        await registriesApi.create("audience", { subject_key: a.account_id, action, value: action === "RECORD" ? { what_was_seen: f.looked.trim(), seen_on: f.on, until: f.until } : {}, brand_id: brandId, note: null }, newKey());
        return action === "RECORD" ? "Stored. It counts after another person approved it." : "Taken back. Nothing goes out here by itself now.";
      })
      .then((ok) => {
        if (!ok) return;
        setOpen(false);
        onDone();
      });
  return (
    <div className="stack" style={{ gap: 6, overflowWrap: "anywhere" }} data-testid="audience-account" data-account={a.account_id}>
      <strong className="small">{a.name} ({platformLabel(a.platform)})</strong>
      <span className="small" data-testid="audience-state">
        {a.last_day ? `Not tired, counts until ${a.last_day}. Looked at: ${e?.value.what_was_seen} (${e?.author_id}, ${e?.value.seen_on}).` : e?.status === "PENDING_REVIEW" ? `${e.author_id} looked on ${e.value.seen_on}: ${e.value.what_was_seen}. Would count until ${e.value.until}; waits for another person.` : a.withdrawn ? `Taken back by ${a.withdrawn.by}, ${formatUtc(a.withdrawn.at)}.` : e ? `Does not count: ${e.status === "REJECTED" ? "another person rejected it" : `it ended on ${e.value.until}`}.` : "Nobody has said anything about this audience."}
      </span>
      {a.automatic.length ? a.automatic.map((x) => (
        <span key={x.format} className="small" data-testid="audience-automatic" data-ready={x.missing.length === 0}>
          {humanize(x.format)} by itself: {x.missing.length ? <>held. Missing: {x.missing.map((m) => MISSING[m]).join(", ")}. {!reading && x.missing.some((m) => m !== "AUDIENCE") ? <Link href="/calendar">Set the limits in the calendar</Link> : null}</> : a.rules ? "held, see below." : "all limits are known. Posting for real is switched off."}
        </span>
      )) : <span className="small muted">No format of this account goes out by itself; a person starts every post.</span>}
      {a.rules ? <span className="small" data-testid="audience-rules">Held for real posts: {a.rules}. {reading ? null : <Link href="/policy">Read the rules on the policy page</Link>}</span> : null}
      {e?.status === "PENDING_REVIEW" ? <RegistryReview registry="audience" brandId={brandId} entry={e} roles={roles} onDone={onDone} testId="audience" /> : null}
      {reading ? null : block ? <RoleNote reason={block} testId="audience-role" /> : open ? (
        <form className="stack" data-testid="audience-form" onSubmit={(x) => { x.preventDefault(); if (!missing && !act.busy) send("RECORD"); }}>
          <RoleNote reason={limit} testId="audience-property" />
          <div className="grid grid-2">
            <label className="field"><span>What you looked at, and what you saw</span><input className="input" maxLength={300} value={f.looked} onChange={(x) => setF({ ...f, looked: x.target.value })} data-testid="audience-looked" /></label>
            <label className="field"><span>Day you looked</span><input className="input" type="date" value={f.on} onChange={(x) => setF({ ...f, on: x.target.value })} data-testid="audience-on" /></label>
            <label className="field"><span>Counts until (at most 31 days later)</span><input className="input" type="date" value={f.until} onChange={(x) => setF({ ...f, until: x.target.value })} data-testid="audience-until" /></label>
          </div>
          <div className="btn-row">
            <button type="submit" className="btn btn-sm btn-primary" disabled={missing || act.busy} data-testid="audience-save">Not tired: save for the second person</button>
            <button type="button" className="btn btn-sm" onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </form>
      ) : (
        <div className="btn-row">
          <button type="button" className="btn btn-sm" onClick={() => setOpen(true)} data-testid="audience-edit">I looked at the audience</button>
          {e ? <button type="button" className="btn btn-sm" disabled={act.busy} onClick={() => send("REVOKE")} data-testid="audience-tired">The audience is tired: hold</button> : null}
        </div>
      )}
      <ActionStatus a={act} testId="audience" />
    </div>
  );
}

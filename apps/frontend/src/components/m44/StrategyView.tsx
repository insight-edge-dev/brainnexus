"use client";

/**
 * /workspace/strategy: the content strategy of a brand (Mission 44, D-11). The client's team writes a version, another
 * person approves it, and from then on planning, calendar and scripts follow it. "Suggest" fills the form from what the
 * system knows and says where each value comes from; what nobody has told it stays open. The Super Admin sees and prepares
 * versions for a client but never approves one. GET/PUT /content-strategy… · POST …/submit|decision|withdraw.
 */
import { Fragment, useCallback, useState } from "react";
import type { PlanPerson, StrategyOverview, StrategyProposal, StrategyVersion } from "../../contracts/generated";
import { EMPTY, FORMATS, METRICS, PLATFORMS, STATUS_TEXT, fromStrategy, lines, strategyApi, strategyErrors, type Draft, type Where } from "../../lib/content-strategy";
import { formatUtc, humanize, platformLabel } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors, newKey, usePropertyLimit, WHOLE_BRAND } from "../forms/shared";
import { ActionStatus, ConnectedOnly, ReasonDialog, RoleNote, ScopeBar, useAction, useWorkspaceScope } from "../m37/common";
import { NoBrandInScope, ToneBadge } from "../m41ld/common";
import { DaysCard, WaysCard } from "../m45/PlanRecords";
import { AssumptionsField, PlanSteps, PrioritiesCard, StepsField } from "../m45/PlanSteps";
import { EmptyState, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

const TONE = { DRAFT: "idle", SUBMITTED: "warn", APPROVED: "ok", REJECTED: "bad", WITHDRAWN: "idle" } as const;

function Header() {
  return <PageHeader title="Content strategy" subtitle="What this brand's content is for, about which subjects, in which formats and how often. The approved version guides planning, the calendar and every script." />;
}

export function StrategyView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="The content strategy" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const { brandId: brand, tenantParam } = scope;
  return (
    <ResourceGate resources={[scope.ctx]} header={<Header />} loadingLabel="Loading your memberships…" rows={1}>
      {() => (
        <>
          <Header />
          <ScopeBar scope={scope} testId="strategy-scope" />
          {scope.tenantId && brand ? <div className="mt-2 mb-2"><PrioritiesCard key={scope.tenantId} mode={mode} own={{ tenant: tenantParam }} /></div> : null}
          {!brand ? (
            <NoBrandInScope scope={scope} testId="strategy-no-brand">
              A content strategy belongs to a brand. Add a brand in the workspace first.
            </NoBrandInScope>
          ) : (
            <Brand key={`${scope.tenantId}|${brand}`} mode={mode} brand={brand} tenant={tenantParam} />
          )}
        </>
      )}
    </ResourceGate>
  );
}

function Brand({ mode, brand, tenant }: { mode: ApiMode; brand: string; tenant: string | null }) {
  const load = useCallback(() => strategyApi.overview({ brand_id: brand, tenant_id: tenant }), [brand, tenant]);
  const res = useSandbox<StrategyOverview>(mode, load);
  const [editing, setEditing] = useState<{ draft: Draft; from: string; to: string; proposal: StrategyProposal | null; key: string } | null>(null);
  const a = useAction();
  const where: Where = { brand_id: brand, tenant_id: tenant };
  const limit = usePropertyLimit(mode, WHOLE_BRAND);
  return (
    <ResourceGate resources={[res]} header={null} loadingLabel="Loading the strategy…" rows={2}>
      {() => {
        const o = res.state.data as StrategyOverview;
        const now = o.versions.find((v) => v.strategy_id === o.in_force) ?? null;
        const open = o.versions.find((v) => v.status === "DRAFT" || v.status === "SUBMITTED") ?? null;
        const edit = (v: StrategyVersion | null) =>
          setEditing({ draft: v ? fromStrategy(v.payload) : EMPTY, from: v?.status === "DRAFT" ? (v.valid_from ?? "") : "", to: v?.status === "DRAFT" ? (v.valid_to ?? "") : "", proposal: null, key: newKey() });
        const suggest = () =>
          a.run(async () => {
            const p = await strategyApi.proposal(where);
            setEditing({ draft: fromStrategy({ ...EMPTY, pillars: [{ name: "", share: 100, words: [] }], ...(p.suggested as Partial<Draft>) }), from: p.valid_from, to: p.valid_to, proposal: p, key: newKey() });
          });
        return (
          <div className="stack">
            <section className="card card-pad stack" data-testid="strategy-now" data-version={now?.version ?? ""}>
              <h2 style={{ margin: 0 }}>{now ? `In force: version ${now.version}` : "No approved strategy yet"}</h2>
              <p style={{ margin: 0 }}>{o.note}</p>
              {now ? (
                <>
                  <Summary v={now} />
                  <p className="small muted" style={{ margin: 0 }}>
                    Approved by {now.decided_by} on {formatUtc(now.decided_at)}, valid from {now.valid_from}
                    {now.valid_to ? ` to ${now.valid_to}` : ""}. Followed by {o.used_by_runs} production run(s) and {o.planned_items} calendar item(s).
                  </p>
                </>
              ) : null}
              {o.can_write && !editing && open?.status !== "SUBMITTED" ? (
                <div className="btn-row">
                  <button type="button" className="btn btn-primary" onClick={() => edit(open ?? now)} data-testid="strategy-edit">
                    {open ? "Continue the draft" : now ? "Write a new version" : "Write the strategy"}
                  </button>
                  {!open ? (
                    <button type="button" className="btn" disabled={a.busy} onClick={suggest} data-testid="strategy-suggest">
                      Suggest from what is known
                    </button>
                  ) : null}
                </div>
              ) : null}
              <RoleNote reason={limit} testId="strategy-limit" />
              <ActionStatus a={a} testId="strategy-suggest" />
            </section>
            {now ? <PlanSteps items={o.next_steps ?? []} where={where} onChanged={res.refresh} /> : null}
            <WaysCard key={o.versions[0]?.updated_at ?? "none"} mode={mode} where={where} onUse={o.can_write && !editing && open?.status !== "SUBMITTED" && (open ?? now) ? (channels) => {
              const v = open ?? now;
              if (v) setEditing({ draft: { ...fromStrategy(v.payload), channels }, from: v.status === "DRAFT" ? (v.valid_from ?? "") : "", to: v.status === "DRAFT" ? (v.valid_to ?? "") : "", proposal: null, key: newKey() });
            } : null} />
            <DaysCard mode={mode} where={where} />
            {editing ? (
              <Editor key={editing.key} where={where} team={o.team ?? []} start={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); res.refresh(); }} />
            ) : null}
            <Versions where={where} items={o.versions} inForce={o.in_force} onChanged={res.refresh} />
          </div>
        );
      }}
    </ResourceGate>
  );
}

function Summary({ v }: { v: StrategyVersion }) {
  const s = v.payload;
  const rows: [string, string][] = [
    ["Goals", s.goals.join("; ")],
    ["Audience", s.audience],
    ["Subjects", s.pillars.map((p) => `${p.name} ${p.share}%`).join(", ")],
    ["Platforms", s.channels.map((c) => `${platformLabel(c.platform)}: ${c.formats.map((f) => FORMATS[f]).join(", ")}, ${c.posts_per_week} a week`).join("; ")],
    ["Brand's name", s.branded_share === null || s.branded_share === undefined ? "no share named" : `on pages for ${s.branded_share}% of the pieces`],
    ["Tone", (s.tone ?? []).join("; ") || "not described"],
    ["Languages", s.languages.map((l) => (l === "hi" ? "Hindi" : "English")).join(", ")],
    ["Never about", (s.avoid ?? []).join(", ") || "nothing named"],
    ["Steps", (s.steps ?? []).map((x) => `${x.title}, until ${x.due}`).join("; ") || "nothing named"],
    ["Assumes", (s.assumptions ?? []).join("; ") || "nothing named"],
    ["Measured by", (s.kpis ?? []).map((k) => `${humanize(k.metric)}${k.target === null || k.target === undefined ? "" : ` (target ${k.target})`}`).join(", ") || "nothing named"],
  ];
  return (
    <dl className="kv" data-testid="strategy-summary">
      {rows.map(([k, t]) => (
        <Fragment key={k}>
          <dt>{k}</dt>
          <dd>{t}</dd>
        </Fragment>
      ))}
    </dl>
  );
}

/** WhatsApp formats are made for WhatsApp only, the others for every other platform. */
const fits = (format: string, platform: string) => format.startsWith("whatsapp_") === (platform === "whatsapp");

function Editor({ where, team, start, onClose, onSaved }: { where: Where; team: PlanPerson[]; start: { draft: Draft; from: string; to: string; proposal: StrategyProposal | null }; onClose: () => void; onSaved: () => void }) {
  const [d, setD] = useState<Draft>(start.draft);
  const [text, setText] = useState({ goals: start.draft.goals.join("\n"), tone: start.draft.tone.join("\n"), avoid: start.draft.avoid.join("\n") });
  const [from, setFrom] = useState(start.from);
  const [to, setTo] = useState(start.to);
  const [tried, setTried] = useState(false);
  const a = useAction();
  const p = start.proposal;
  const full: Draft = { ...d, goals: lines(text.goals), tone: lines(text.tone), avoid: lines(text.avoid) };
  const errors = strategyErrors(full, from, to);
  const put = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((x) => ({ ...x, [k]: v }));
  const change = <T,>(list: T[], i: number, v: Partial<T>) => list.map((x, n) => (n === i ? { ...x, ...v } : x));
  const origin = (k: string) =>
    p ? (
      <span className="small muted" data-testid={`strategy-origin-${k}`}>
        {p.basis[k] ? `Suggested from ${p.basis[k].from}.` : p.open[k] ? `Open: ${p.open[k]}.` : ""}
      </span>
    ) : null;
  const area = (k: "goals" | "tone" | "avoid", label: string, hint: string) => (
    <label className="field">
      <span>{label}</span>
      <textarea className="input" rows={3} value={text[k]} placeholder={hint} onChange={(e) => setText((t) => ({ ...t, [k]: e.target.value }))} data-testid={`strategy-${k}`} />
      {origin(k)}
    </label>
  );
  return (
    <form
      className="card card-pad stack"
      data-testid="strategy-form"
      onSubmit={(e) => {
        e.preventDefault();
        setTried(true);
        if (errors.length) return;
        a.run(async () => {
          await strategyApi.save(where, { strategy: full, valid_from: from || null, valid_to: to || null, from_proposal: !!p });
          onSaved();
        });
      }}
    >
      <h2 style={{ margin: 0 }}>{p ? "Suggested strategy" : "Strategy"}</h2>
      {p ? <p style={{ margin: 0 }} data-testid="strategy-proposal-note"><ToneBadge tone="warn">Suggestion</ToneBadge> {p.note}</p> : null}
      {area("goals", "Goals, one per line", "for example: more people ask for a consultation")}
      <label className="field">
        <span>Audience</span>
        <textarea className="input" rows={2} maxLength={800} value={d.audience} onChange={(e) => put("audience", e.target.value)} data-testid="strategy-audience" />
        {origin("audience")}
      </label>
      <fieldset className="fieldset">
        <legend>Subjects and their share of all pieces</legend>
        {origin("pillars")}
        {d.pillars.map((x, i) => (
          <div key={i} className="btn-row" data-testid="strategy-pillar">
            <input className="input" style={{ flex: "2 1 12rem", width: "auto" }} aria-label={`Subject ${i + 1}`} value={x.name} maxLength={80} placeholder="Subject" onChange={(e) => put("pillars", change(d.pillars, i, { name: e.target.value }))} />
            <input className="input" style={{ maxWidth: "6rem" }} type="number" min={1} max={100} aria-label={`Share of subject ${i + 1} in percent`} value={x.share} onChange={(e) => put("pillars", change(d.pillars, i, { share: Number(e.target.value) }))} />
            <span className="small" style={{ alignSelf: "center" }}>%</span>
            <input className="input" style={{ flex: "3 1 14rem", width: "auto" }} aria-label={`Other words for subject ${i + 1}`} defaultValue={(x.words ?? []).join(", ")} placeholder="Other words, with commas" onChange={(e) => put("pillars", change(d.pillars, i, { words: e.target.value.split(",").map((w) => w.trim()).filter(Boolean) }))} />
            <button type="button" className="btn btn-sm" disabled={d.pillars.length === 1} onClick={() => put("pillars", d.pillars.filter((_, n) => n !== i))}>Remove</button>
          </div>
        ))}
        <div><button type="button" className="btn btn-sm" disabled={d.pillars.length >= 8} onClick={() => put("pillars", [...d.pillars, { name: "", share: Math.max(1, 100 - d.pillars.reduce((n, y) => n + (y.share || 0), 0)), words: [] }])} data-testid="strategy-add-pillar">Add a subject</button></div>
      </fieldset>
      <fieldset className="fieldset">
        <legend>Platforms, formats and rhythm</legend>
        {origin("channels")}
        {d.channels.map((c, i) => (
          <div key={i} className="stack" data-testid="strategy-channel">
            <div className="btn-row">
              <select className="input" style={{ flex: "0 1 16rem", width: "auto" }} aria-label={`Platform ${i + 1}`} value={c.platform} onChange={(e) => put("channels", change(d.channels, i, { platform: e.target.value as (typeof PLATFORMS)[number], formats: c.formats.filter((f) => fits(f, e.target.value)) }))}>
                {PLATFORMS.map((x) => <option key={x} value={x}>{platformLabel(x)}</option>)}
              </select>
              <input className="input" style={{ maxWidth: "6rem" }} type="number" min={0} max={21} aria-label={`Pieces per week on platform ${i + 1}`} value={c.posts_per_week} onChange={(e) => put("channels", change(d.channels, i, { posts_per_week: Number(e.target.value) }))} />
              <span className="small" style={{ alignSelf: "center" }}>a week</span>
              <button type="button" className="btn btn-sm" disabled={d.channels.length === 1} onClick={() => put("channels", d.channels.filter((_, n) => n !== i))}>Remove</button>
            </div>
            <div className="btn-row">
              {(Object.keys(FORMATS) as (keyof typeof FORMATS)[]).filter((f) => fits(f, c.platform) || c.formats.includes(f)).map((f) => (
                <label key={f} className="check-row small">
                  <input type="checkbox" checked={c.formats.includes(f)} onChange={(e) => put("channels", change(d.channels, i, { formats: e.target.checked ? [...c.formats, f] : c.formats.filter((y) => y !== f) }))} /> {FORMATS[f]}
                </label>
              ))}
            </div>
          </div>
        ))}
        <label className="field"><span>Pieces for pages with the brand&apos;s name, in percent (optional; the rest is for pages without it)</span>
          <input className="input" style={{ maxWidth: "9rem" }} type="number" min={0} max={100} step={1} value={d.branded_share ?? ""} placeholder="not named" onChange={(e) => put("branded_share", e.target.value === "" ? null : Number(e.target.value))} data-testid="strategy-branded" />
        </label>
        <div><button type="button" className="btn btn-sm" disabled={d.channels.length >= 8} onClick={() => put("channels", [...d.channels, { platform: PLATFORMS.find((x) => !d.channels.some((c) => c.platform === x)) ?? "website", formats: [], posts_per_week: 1 }])}>Add a platform</button></div>
      </fieldset>
      {area("tone", "Tone, one rule per line", "for example: plain words, no promises")}
      <div className="field">
        <span>Languages</span>
        <div className="btn-row">
          {(["en", "hi"] as const).map((l) => (
            <label key={l} className="check-row">
              <input type="checkbox" checked={d.languages.includes(l)} onChange={(e) => put("languages", e.target.checked ? [...d.languages, l] : d.languages.filter((x) => x !== l))} /> {l === "hi" ? "Hindi" : "English"}
            </label>
          ))}
        </div>
        {origin("languages")}
      </div>
      {area("avoid", "Subjects to avoid, one per line", "for example: crypto trading")}
      <fieldset className="fieldset">
        <legend>Numbers to watch</legend>
        {origin("kpis")}
        {d.kpis.map((k, i) => (
          <div key={i} className="btn-row">
            <select className="input" aria-label={`Number ${i + 1}`} value={k.metric} onChange={(e) => put("kpis", change(d.kpis, i, { metric: e.target.value as (typeof METRICS)[number] }))}>
              {METRICS.map((x) => <option key={x} value={x}>{humanize(x)}</option>)}
            </select>
            <input className="input" style={{ maxWidth: "9rem" }} type="number" min={0} step="any" aria-label={`Target of number ${i + 1}, optional`} value={k.target ?? ""} placeholder="no target" onChange={(e) => put("kpis", change(d.kpis, i, { target: e.target.value === "" ? null : Number(e.target.value) }))} />
            <button type="button" className="btn btn-sm" onClick={() => put("kpis", d.kpis.filter((_, n) => n !== i))}>Remove</button>
          </div>
        ))}
        <div><button type="button" className="btn btn-sm" disabled={d.kpis.length >= 8} onClick={() => put("kpis", [...d.kpis, { metric: METRICS.find((m) => !d.kpis.some((k) => k.metric === m)) ?? "views", target: null }])}>Add a number</button></div>
      </fieldset>
      <StepsField steps={d.steps} goals={lines(text.goals)} team={team} onChange={(v) => put("steps", v)} />
      <AssumptionsField value={d.assumptions} onChange={(v) => put("assumptions", v)} />
      <div className="btn-row">
        <label className="field"><span>Valid from</span><input className="input" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label className="field"><span>Valid until, optional</span><input className="input" type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
      </div>
      {tried ? <FormErrors errors={errors} testId="strategy-errors" /> : null}
      <ActionStatus a={a} testId="strategy-save" />
      <div className="btn-row">
        <button type="submit" className="btn btn-primary" disabled={a.busy} data-testid="strategy-save">{a.busy ? "Saving…" : "Save as draft"}</button>
        <button type="button" className="btn" disabled={a.busy} onClick={onClose}>Close without saving</button>
      </div>
    </form>
  );
}

function Versions({ where, items, inForce, onChanged }: { where: Where; items: StrategyVersion[]; inForce: string | null; onChanged: () => void }) {
  const a = useAction();
  const [refusing, setRefusing] = useState<StrategyVersion | null>(null);
  const act = (fn: () => Promise<StrategyVersion>, words: string) =>
    a.run(async () => {
      const v = await fn();
      onChanged();
      return `Version ${v.version} ${words}.`;
    });
  return (
    <section className="card card-pad stack" data-testid="strategy-versions">
      <h2 style={{ margin: 0 }}>Versions</h2>
      <ActionStatus a={a} testId="strategy-version" />
      {items.length === 0 ? <EmptyState icon="file" title="Nobody has written a strategy for this brand yet." testId="strategy-none">Until one is approved, planning uses the brand&apos;s knowledge and approved learning only.</EmptyState> : null}
      {items.map((v) => (
        <details key={v.strategy_id} data-testid="strategy-version" data-status={v.status} open={v.status === "SUBMITTED"}>
          <summary>
            Version {v.version} <ToneBadge tone={TONE[v.status]}>{v.strategy_id === inForce ? "In force" : v.expired && v.status === "APPROVED" ? "Ended" : STATUS_TEXT[v.status]}</ToneBadge>{" "}
            <span className="small muted">written by {v.created_by}, {formatUtc(v.created_at)}{v.source === "proposal" ? ", started from a suggestion" : ""}</span>
          </summary>
          <div className="stack">
            <Summary v={v} />
            {v.decided_by ? <p className="small" style={{ margin: 0 }}>Decided by {v.decided_by}, {formatUtc(v.decided_at)}{v.decision_note ? `: ${v.decision_note}` : ""}</p> : null}
            {(v.gaps ?? []).length && (v.status === "DRAFT" || v.status === "SUBMITTED") ? <div className="small" data-testid="strategy-gaps"><strong>Still open:</strong><ul style={{ margin: "0.25rem 0 0" }}>{v.gaps.map((g) => <li key={g}>{g}</li>)}</ul></div> : null}
            {v.waits_for ? <p className="small" style={{ margin: 0 }} data-testid="strategy-waits">Waits for {v.waits_for}.</p> : null}
            <div className="btn-row">
              {v.can.submit ? <button type="button" className="btn btn-primary btn-sm" disabled={a.busy} onClick={() => act(() => strategyApi.submit(where, v.strategy_id, newKey()), "waits for approval")} data-testid="strategy-submit">Send for approval</button> : null}
              {v.can.decide ? (
                <>
                  <button type="button" className="btn btn-primary btn-sm" disabled={a.busy} onClick={() => act(() => strategyApi.decide(where, v.strategy_id, true, null, newKey()), "is approved")} data-testid="strategy-approve">Approve</button>
                  <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setRefusing(v)} data-testid="strategy-refuse">Refuse</button>
                </>
              ) : null}
              {v.can.withdraw ? <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => act(() => strategyApi.withdraw(where, v.strategy_id, newKey()), "is withdrawn")} data-testid="strategy-withdraw">{v.strategy_id === inForce ? "Stop using it" : "Withdraw"}</button> : null}
            </div>
          </div>
        </details>
      ))}
      {refusing ? (
        <ReasonDialog
          title={`Refuse version ${refusing.version}`}
          confirmLabel="Refuse"
          onCancel={() => setRefusing(null)}
          onConfirm={(note) => { const v = refusing; setRefusing(null); void act(() => strategyApi.decide(where, v.strategy_id, false, note, newKey()), "is refused"); }}
        />
      ) : null}
    </section>
  );
}

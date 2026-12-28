"use client";

/**
 * /platform/sources and /intelligence/sources (Mission 45): the places that are read again and again. When each was read,
 * when it is read next, what went wrong and what to do; how far it is trusted; reading now, switching off and on.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { KnowledgeRunList, KnowledgeSourceIn, KnowledgeSourceList, KnowledgeSourceOut } from "../../contracts/generated";
import { ldKey, sourcesApi } from "../../lib/category-intel";
import { formatUtc } from "../../lib/format";
import { AI_USE_TEXT, BASIS_TEXT, NO_AI_ANSWER, TRUST_TEXT, aiUseBody, basesFor, type Owner } from "../../lib/library-client";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { SyntheticLabel } from "../SyntheticLabel";
import { DataTable, Drawer, StateTag } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";
import { AiUseDecide, AiUseField, AiUseList } from "./AiUse";
import { KnowledgePage, type Area, type KnowledgePlace } from "./knowledge-place";

type Kind = KnowledgeSourceOut["collector"];
const KINDS: Record<string, string> = {
  website_fetch: "Website", rss: "News feed (RSS)", youtube_channel: "YouTube channel", public_api: "Public data service", fixture: "Invented test data",
  manual: "Typed by hand", document_upload: "Documents", licensed_import: "Licensed data", social_export: "Export of an own account", client_knowledge: "Knowledge of the client",
};
const READS = ["website_fetch", "rss", "youtube_channel", "public_api"]; // these need the internet
const BY_HAND = ["manual", "document_upload", "licensed_import", "social_export", "client_knowledge"];
const EVERY: [number, string][] = [[60, "Every hour"], [360, "Every 6 hours"], [1440, "Every day"], [10080, "Every week"], [43200, "Every 30 days"]];
export const everyText = (minutes: number) => EVERY.find(([m]) => m === minutes)?.[1] ?? (minutes % 1440 === 0 ? `Every ${minutes / 1440} days` : minutes % 60 === 0 ? `Every ${minutes / 60} hours` : `Every ${minutes} minutes`);
const TROUBLE: Record<string, string> = {
  COLLECTOR_DISABLED: "Reading from the internet is switched off here. The platform administrator can switch it on.",
  HOST_NOT_ALLOWED: "This website is not on the list of allowed websites. The platform administrator can add it.",
  ROBOTS_DISALLOWED: "The website does not allow programs to read this page. Ask its owner, or remove the source.",
  RATE_LIMITED: "It was read too often in a short time. The next planned reading will do.",
  COLLECTOR_INTERRUPTED: "The reading was interrupted. Read it again.",
};
export const troubleText = (code: string | null | undefined, said?: unknown) => (code ? (TROUBLE[code] ?? `The source could not be read${typeof said === "string" && said ? `: ${said}` : ". Check its address and read it again."}`) : null);

function state(s: KnowledgeSourceOut): [Parameters<typeof StateTag>[0]["state"], string] {
  if (s.status === "revoked") return ["archived", "Ended"];
  if (s.status === "paused") return ["paused", "Switched off"];
  if (BY_HAND.includes(s.collector)) return ["done", "By hand"];
  if (!s.collector_enabled) return ["blocked", "Internet is off"];
  if (s.consecutive_failures) return ["error", `Failed ${s.consecutive_failures} ${s.consecutive_failures === 1 ? "time" : "times"}`];
  if (s.freshness === "stale" || s.freshness === "aging") return ["old", s.freshness === "stale" ? "Out of date" : "Getting old"];
  return s.last_collected_at ? ["observed", "Up to date"] : ["requested", "Not read yet"];
}

const apiOf = (owner: Owner) => sourcesApi(owner === null ? { level: "shared" } : { level: "client", tenantId: owner });

export function SourceManagerView({ mode, area }: { mode: ApiMode; area: Area }) {
  return (
    <KnowledgePage mode={mode} area={area} testId="sources" title="Sources" subtitle="Places that are read again and again: when each was read, when it is read next, how far it is trusted, and what to do when something goes wrong.">
      {(place) => <Sources key={place.key} mode={mode} area={area} place={place} />}
    </KnowledgePage>
  );
}

function Sources({ mode, area, place }: { mode: ApiMode; area: Area; place: KnowledgePlace }) {
  const load = useCallback(() => apiOf(place.owner).list(), [place.owner]);
  const list = useSandbox<KnowledgeSourceList>(mode, load);
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [decided, setDecided] = useState(0);
  const a = useAction();
  const shown = list.state.data?.sources.find((s) => s.source_id === open);
  return (
    <div className="stack section">
      <SectionGate state={list.state} retry={list.retry} what="the sources" testId="sources-state" rows={4}>
        {(d) => (
          <>
            {!d.network_access ? (
              <Notice tone="warn">
                <span data-testid="sources-offline">Reading from the internet is switched off in this installation, so websites, feeds and channels wait. The platform administrator can switch it on for named websites. Until then, hand over texts and files on the page </span>
                <Link href={area === "platform" ? "/platform/feed" : "/intelligence/feed"}>Feed</Link>.
              </Notice>
            ) : null}
            {!d.may_change ? <Notice>You can see the sources. Adding and changing them is for the administrator.</Notice> : null}
            <section className="card" aria-labelledby="sources-h">
              <div className="card-head">
                <h2 id="sources-h">All sources</h2>
                {d.may_change ? (
                  <button type="button" className="btn btn-primary btn-sm" aria-expanded={adding} onClick={() => setAdding((v) => !v)} data-testid="source-new">
                    {adding ? "Close" : "Add a source"}
                  </button>
                ) : null}
              </div>
              {adding ? (
                <div className="card-body">
                  <NewSource
                    place={place}
                    busy={a.busy}
                    onAdd={(body) =>
                      a.run(async () => {
                        const s = await apiOf(place.owner).create(body, ldKey("source"));
                        setAdding(false);
                        list.refresh();
                        return `"${s.name}" is stored.${s.collector_enabled ? "" : " It waits until reading from the internet is switched on."}`;
                      })
                    }
                  />
                </div>
              ) : null}
              {a.done || a.error ? (
                <div className="card-body">
                  <ActionStatus a={a} testId="sources-action" />
                </div>
              ) : null}
              <DataTable
                caption="Sources"
                testId="sources-table"
                rows={d.sources}
                rowKey={(s) => s.source_id}
                onOpen={(s) => setOpen(s.source_id)}
                none={<EmptyState icon="database" title="No source yet." testId="sources-empty">A source is a website, a feed or a channel that is read regularly. Single documents belong on the page Feed.</EmptyState>}
                columns={[
                  {
                    id: "name",
                    head: "Source",
                    cell: (s) => (
                      <>
                        {s.name} {s.synthetic ? <SyntheticLabel /> : null}
                        <div className="small muted" style={{ fontWeight: 400 }}>
                          {KINDS[s.collector] ?? "Other"} · {s.node_path ?? "subject not reported"}
                        </div>
                      </>
                    ),
                  },
                  { id: "state", head: "State", cell: (s) => <StateTag state={state(s)[0]} testId="source-state">{state(s)[1]}</StateTag> },
                  { id: "last", head: "Last read", cell: (s) => (s.last_collected_at ? formatUtc(s.last_collected_at) : "Never") },
                  { id: "next", head: "Next reading", cell: (s) => (s.next_collection_at ? formatUtc(s.next_collection_at) : "Not planned") },
                  { id: "trust", head: "Trust", cell: (s) => TRUST_TEXT[s.trust ?? "normal"].split(":")[0], wide: true },
                ]}
              />
            </section>
            {d.may_change || area === "client" ? <AiUseList key={decided} mode={mode} owner={place.owner} brands={place.brands} onChanged={list.refresh} /> : null}
          </>
        )}
      </SectionGate>
      {shown ? <SourceDrawer key={shown.source_id} mode={mode} area={area} s={shown} owner={place.owner} mayChange={!!list.state.data?.may_change} onClose={() => setOpen(null)} onChanged={list.refresh} onDecided={() => (setDecided((n) => n + 1), list.refresh())} /> : null}
    </div>
  );
}

function SourceDrawer({ mode, area, s, owner, mayChange, onClose, onChanged, onDecided }: { mode: ApiMode; area: Area; s: KnowledgeSourceOut; owner: Owner; mayChange: boolean; onClose: () => void; onChanged: () => void; onDecided: () => void }) {
  const id = useId();
  const api = apiOf(owner);
  const loadRuns = useCallback(() => apiOf(owner).runs(s.source_id), [owner, s.source_id]);
  const runs = useSandbox<KnowledgeRunList>(mode, loadRuns);
  const a = useAction();
  const [f, setF] = useState({ name: s.name, every: s.fetch_interval_minutes, trust: s.trust ?? "normal", days: s.fresh_for_days ? String(s.fresh_for_days) : "" });
  const [ending, setEnding] = useState(false);
  const act = (fn: () => Promise<string>) =>
    a.run(async () => {
      try {
        return await fn();
      } finally {
        onChanged(); // a failed reading is stored too
        runs.refresh();
      }
    });
  const byHand = BY_HAND.includes(s.collector);
  const over = s.status === "revoked";
  const days = f.days.trim() ? Number(f.days) : null;
  const bad = !f.name.trim() || (days !== null && (!Number.isInteger(days) || days < 1 || days > 3650));
  const same = f.name.trim() === s.name && f.every === s.fetch_interval_minutes && f.trust === (s.trust ?? "normal") && days === (s.fresh_for_days ?? null);
  const read = (what: "incremental" | "backfill") =>
    act(async () => {
      const r = await api.collect(s.source_id, { mode: what }, ldKey("collect"));
      if (r.status === "failed") throw new Error(troubleText(r.error_code, r.detail?.message) ?? "The source could not be read.");
      return r.new_count ? `${r.new_count} new ${r.new_count === 1 ? "text" : "texts"} stored.${r.quarantined_count ? ` ${r.quarantined_count} held back for a person.` : ""}` : "Read. Nothing new was found.";
    });
  return (
    <Drawer title={s.name} subtitle={`${KINDS[s.collector] ?? "Other"} · ${s.node_path ?? "subject not reported"}`} onClose={onClose} testId="source">
      <div className="row">
        <StateTag state={state(s)[0]}>{state(s)[1]}</StateTag>
        {s.synthetic ? <SyntheticLabel /> : null}
      </div>
      {s.last_error_code ? (
        <p className="small" data-testid="source-trouble">
          <strong>{troubleText(s.last_error_code)}</strong>
          {s.next_retry_at ? ` It is tried again after ${formatUtc(s.next_retry_at)}.` : ""}
        </p>
      ) : null}
      {mayChange && !over ? (
        <div className="btn-row" data-testid="source-actions">
          {!byHand ? (
            <>
              <button type="button" className="btn btn-sm btn-primary" disabled={a.busy || s.status !== "active" || !s.collector_enabled} onClick={() => read("incremental")} data-testid="source-read">
                Read now
              </button>
              <button type="button" className="btn btn-sm" disabled={a.busy || s.status !== "active" || !s.collector_enabled} onClick={() => read("backfill")} data-testid="source-read-back">
                Read the last {s.backfill_days} days
              </button>
            </>
          ) : (
            <Link className="btn btn-sm" href={area === "platform" ? "/platform/feed" : "/intelligence/feed"}>
              Hand over a text or file
            </Link>
          )}
          {s.status === "active" ? (
            <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => act(async () => (await api.setStatus(s.source_id, { status: "paused" }, ldKey("pause")), "Switched off. What it brought stays."))} data-testid="source-off">
              Switch off
            </button>
          ) : (
            <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => act(async () => (await api.setStatus(s.source_id, { status: "active" }, ldKey("resume")), "Switched on."))} data-testid="source-on">
              Switch on
            </button>
          )}
          <button type="button" className="btn btn-sm btn-danger" disabled={a.busy} onClick={() => setEnding(true)} data-testid="source-end">
            End for good…
          </button>
        </div>
      ) : null}
      {!byHand && !s.collector_enabled && !over ? <p className="small muted">It can be read when reading from the internet is switched on for this website.</p> : null}
      <ActionStatus a={a} testId="source-action" />
      <dl className="kv">
        <Kv label="Address" value={s.url ? <span className="mono">{s.url}</span> : "none"} />
        <Kv label="Last read" value={s.last_collected_at ? formatUtc(s.last_collected_at) : "Never"} />
        <Kv label="Next reading" value={s.next_collection_at ? formatUtc(s.next_collection_at) : byHand ? "Only when somebody adds something" : "Not planned"} testId="source-next" />
        <Kv label="Why we may use it" value={BASIS_TEXT[s.permission_basis as keyof typeof BASIS_TEXT] ?? "not reported"} />
        <Kv label="May AI read it?" value={`${AI_USE_TEXT[s.ai_use][0]}. ${s.ai_use === "unknown" ? AI_USE_TEXT.unknown[2] : `${s.ai_use_by ?? "Somebody"}, ${s.ai_use_at ? formatUtc(s.ai_use_at) : "time not reported"}: ${s.ai_use_note ?? "no reason given"}`}`} testId="source-ai-use" />
        <Kv label="Terms" value={s.terms_reviewed_at ? `read on ${formatUtc(s.terms_reviewed_at)}` : "not read by a person yet"} />
        {s.compliance_notes ? <Kv label="Reference" value={s.compliance_notes} /> : null}
        {s.competitor_label ? <Kv label="About the competitor" value={s.competitor_label} /> : null}
        <Kv label="Added by" value={`${s.created_by}, ${formatUtc(s.created_at)}`} />
      </dl>
      {mayChange && !over ? (
        <>
          <h3>May AI read it?</h3>
          <p className="small muted">Your answer holds at once for everything it brought and will bring.</p>
          <AiUseDecide owner={owner} items={[{ kind: "source", id: s.source_id }]} now={s.ai_use} onDone={onDecided} />
        </>
      ) : null}
      {mayChange && !over ? (
        <form
          className="stack"
          data-testid="source-settings"
          onSubmit={(e) => {
            e.preventDefault();
            if (!bad && !same) act(async () => (await api.change(s.source_id, { name: f.name.trim(), fetch_interval_minutes: f.every, trust: f.trust, fresh_for_days: days }), "Saved."));
          }}
        >
          <h3>Settings</h3>
          <div className="form-grid">
            <div className="field">
              <label htmlFor={`${id}-n`}>Name</label>
              <input id={`${id}-n`} className="input" value={f.name} maxLength={200} onChange={(e) => setF({ ...f, name: e.target.value })} data-testid="source-name" />
            </div>
            <div className="field">
              <label htmlFor={`${id}-e`}>How often it is read</label>
              <select id={`${id}-e`} className="select" value={f.every} disabled={byHand} onChange={(e) => setF({ ...f, every: Number(e.target.value) })} data-testid="source-every">
                {[...EVERY, ...(EVERY.some(([m]) => m === s.fetch_interval_minutes) ? [] : [[s.fetch_interval_minutes, everyText(s.fetch_interval_minutes)] as [number, string]])].map(([m, t]) => (
                  <option key={m} value={m}>
                    {t}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor={`${id}-t`}>How far do you trust it?</label>
              <select id={`${id}-t`} className="select" value={f.trust} onChange={(e) => setF({ ...f, trust: e.target.value as typeof f.trust })} data-testid="source-trust">
                {Object.entries(TRUST_TEXT).map(([k, t]) => (
                  <option key={k} value={k}>
                    {t}
                  </option>
                ))}
              </select>
              <span className="field-hint">Holds for everything it brought so far as well.</span>
            </div>
            <div className="field">
              <label htmlFor={`${id}-d`}>Out of date after (days)</label>
              <input id={`${id}-d`} className="input" inputMode="numeric" value={f.days} placeholder="three times its interval" onChange={(e) => setF({ ...f, days: e.target.value })} data-testid="source-days" />
            </div>
          </div>
          <div>
            <button type="submit" className="btn btn-sm btn-primary" disabled={a.busy || bad || same} data-testid="source-save">
              Save
            </button>
          </div>
        </form>
      ) : null}
      <h3>Readings</h3>
      <SectionGate state={runs.state} retry={runs.retry} what="the readings" testId="source-runs-state">
        {(d) =>
          d.runs.length === 0 ? (
            <p className="small muted" data-testid="source-runs-empty">It was not read yet.</p>
          ) : (
            <ul className="list" data-testid="source-runs">
              {d.runs.slice(0, 30).map((r) => (
                <li key={r.run_id} className="list-row" data-testid="source-run">
                  <div className="grow">
                    <div>{r.status === "failed" ? troubleText(r.error_code, r.detail?.message) : r.status === "running" ? "Being read now" : `${r.new_count} new, ${r.duplicate_count} known already${r.quarantined_count ? `, ${r.quarantined_count} held back` : ""}${r.rejected_count ? `, ${r.rejected_count} refused` : ""}`}</div>
                    <div className="small muted">
                      {formatUtc(r.started_at)} · {r.trigger === "schedule" ? "planned" : "by a person"}
                      {r.attempt && r.attempt > 1 ? ` · attempt ${r.attempt}` : ""}
                    </div>
                  </div>
                  <StateTag state={r.status === "failed" ? "error" : r.status === "running" ? "running" : "done"} />
                </li>
              ))}
            </ul>
          )
        }
      </SectionGate>
      {ending ? (
        <ReasonDialog title={`End "${s.name.slice(0, 80)}" for good?`} confirmLabel="End for good" tone="danger" busy={a.busy} reasonLabel="Why (for your own notes in this step)" testId="source-end-dialog" onCancel={() => setEnding(false)} onConfirm={() => act(async () => (await api.setStatus(s.source_id, { status: "revoked" }, ldKey("revoke")), setEnding(false), "Ended. It is never read again."))}>
          <p>It is never read again and cannot be switched on again. What it brought stays findable until it runs out; take single texts back on the page &quot;What we know&quot;.</p>
        </ReasonDialog>
      ) : null}
    </Drawer>
  );
}

function NewSource({ place, busy, onAdd }: { place: KnowledgePlace; busy: boolean; onAdd: (b: KnowledgeSourceIn) => void }) {
  const id = useId();
  const [f, setF] = useState({ kind: "website_fetch" as Kind, name: "", node: "", url: "", terms: "", read: false, robots: "", basis: "", every: 1440, trust: "normal" as "high" | "normal" | "low", days: "", rival: "", ref: "", ai: NO_AI_ANSWER });
  const set = <K extends keyof typeof f>(k: K, v: (typeof f)[K]) => setF((x) => ({ ...x, [k]: v }));
  const net = READS.includes(f.kind);
  const web = (u: string) => /^https?:\/\/[^\s/]+\.[^\s/]+/i.test(u.trim());
  const days = f.days.trim() ? Number(f.days) : null;
  const missing = [
    !f.name.trim() && "a name",
    !f.node && "the subject area",
    net && !web(f.url) && "the address (https://…)",
    net && !web(f.terms) && "the address of its terms of use",
    net && !f.read && "your confirmation that you read the terms",
    net && f.robots !== "allowed" && f.robots !== "not_applicable" && "that programs may read it",
    !f.basis && "why we may use it",
    days !== null && (!Number.isInteger(days) || days < 1 || days > 3650) && "a number of days from 1 to 3650, or nothing",
  ].filter(Boolean) as string[];
  return (
    <form
      className="stack"
      data-testid="source-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (missing.length) return;
        onAdd({
          node_id: f.node, name: f.name.trim(), collector: f.kind as KnowledgeSourceIn["collector"], url: net ? f.url.trim() : null, terms_url: net ? f.terms.trim() : null, terms_reviewed: f.read,
          robots_policy: net ? (f.robots as "allowed") : "not_applicable", permission_basis: f.basis as KnowledgeSourceIn["permission_basis"], fetch_interval_minutes: f.every, trust: f.trust, fresh_for_days: days,
          ...aiUseBody(f.ai), ...(f.ref.trim() ? { compliance_notes: f.ref.trim() } : {}), ...(f.rival.trim() ? { source_type: "competitor" as const, competitor_label: f.rival.trim() } : {}),
        });
      }}
    >
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-k`}>What is it?</label>
          <select id={`${id}-k`} className="select" value={f.kind} onChange={(e) => set("kind", e.target.value)} data-testid="source-kind">
            {[...READS, "fixture"].map((k) => (
              <option key={k} value={k}>
                {KINDS[k]}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-n`}>Name</label>
          <input id={`${id}-n`} className="input" value={f.name} maxLength={200} onChange={(e) => set("name", e.target.value)} data-testid="source-form-name" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-s`}>Subject area</label>
          <select id={`${id}-s`} className="select" value={f.node} onChange={(e) => set("node", e.target.value)} data-testid="source-form-node">
            <option value="">Choose…</option>
            {place.nodes.map((n) => (
              <option key={n.node_id} value={n.node_id}>
                {n.path_label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-b`}>Why may we use it?</label>
          <select id={`${id}-b`} className="select" value={f.basis} onChange={(e) => set("basis", e.target.value)} data-testid="source-form-basis">
            <option value="">Choose…</option>
            {basesFor(place.owner).map((k) => (
              <option key={k} value={k}>
                {BASIS_TEXT[k]}
              </option>
            ))}
          </select>
        </div>
        <AiUseField value={f.ai} onChange={(v) => set("ai", v)} />
        {net ? (
          <>
            <div className="field span-2">
              <label htmlFor={`${id}-u`}>Address</label>
              <input id={`${id}-u`} className="input" type="url" value={f.url} maxLength={2048} placeholder="https://" onChange={(e) => set("url", e.target.value)} data-testid="source-form-url" />
            </div>
            <div className="field">
              <label htmlFor={`${id}-t`}>Address of its terms of use</label>
              <input id={`${id}-t`} className="input" type="url" value={f.terms} maxLength={2048} placeholder="https://" onChange={(e) => set("terms", e.target.value)} data-testid="source-form-terms" />
            </div>
            <div className="field">
              <label htmlFor={`${id}-r`}>May programs read it?</label>
              <select id={`${id}-r`} className="select" value={f.robots} onChange={(e) => set("robots", e.target.value)} data-testid="source-form-robots">
                <option value="">Choose…</option>
                <option value="allowed">Yes, the website allows it (robots.txt)</option>
                <option value="not_applicable">It is made for programs (feed or data service)</option>
              </select>
              <span className="field-hint">If it does not allow programs, it cannot be a source.</span>
            </div>
            <label className="check-row span-2">
              <input type="checkbox" checked={f.read} onChange={(e) => set("read", e.target.checked)} data-testid="source-form-read" /> I read the terms and they allow this use. My name and the time are recorded.
            </label>
          </>
        ) : (
          <p className="small muted span-2">Invented texts for trying things out. They are marked as test data everywhere.</p>
        )}
        <div className="field">
          <label htmlFor={`${id}-e`}>How often it is read</label>
          <select id={`${id}-e`} className="select" value={f.every} onChange={(e) => set("every", Number(e.target.value))}>
            {EVERY.map(([m, t]) => (
              <option key={m} value={m}>
                {t}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-tr`}>How far do you trust it?</label>
          <select id={`${id}-tr`} className="select" value={f.trust} onChange={(e) => set("trust", e.target.value as typeof f.trust)}>
            {Object.entries(TRUST_TEXT).map(([k, t]) => (
              <option key={k} value={k}>
                {t}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-d`}>Out of date after (days, optional)</label>
          <input id={`${id}-d`} className="input" inputMode="numeric" value={f.days} onChange={(e) => set("days", e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-c`}>Competitor it belongs to (optional)</label>
          <input id={`${id}-c`} className="input" value={f.rival} maxLength={120} onChange={(e) => set("rival", e.target.value)} />
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-f`}>Licence or agreement, if there is one</label>
          <input id={`${id}-f`} className="input" value={f.ref} maxLength={500} onChange={(e) => set("ref", e.target.value)} />
        </div>
      </div>
      {missing.length ? (
        <p className="small muted" data-testid="source-form-missing">
          Still needed: {missing.join(", ")}.
        </p>
      ) : null}
      <div>
        <button type="submit" className="btn btn-primary" disabled={busy || missing.length > 0} data-testid="source-form-save">
          Add the source
        </button>
      </div>
    </form>
  );
}

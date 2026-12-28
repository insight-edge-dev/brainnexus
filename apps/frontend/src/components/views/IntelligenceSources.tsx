"use client";

/**
 * Mission 40 recovery PA: research sources (single + bulk registration, permission basis, Collect now / Backfill /
 * manual import, pause / resume / revoke, Temporal schedule status) and the collection run history. Every control
 * calls the generated client; the backend decides every rule (scope, roles, permission basis, cadence).
 */
import Link from "next/link";
import { useCallback, useEffect, useId, useState } from "react";
import type { CollectionRun, ScheduleStatus, SourceCreate, SourceOut } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { formatUtc, humanize, shortId } from "../../lib/format";
import {
  COLLECTED_TYPES,
  FEED_TYPES,
  MANUAL_TYPES,
  PERMISSION_BASES,
  freshnessText,
  freshnessTone,
  parseSourceRows,
  runSummary,
  sourcePolicyError,
  type PermissionBasis,
  type SourceType,
} from "../../lib/intelligence";
import { errText, newKey } from "../forms/shared";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, StatusBadge } from "../ui/primitives";
import { NO_AI_ANSWER, aiUseBody } from "../../lib/library-client";
import { AiUseField } from "../m45/AiUse";

export function FreshnessBadge({ value }: { value: string | null | undefined }) {
  const t = freshnessTone(value);
  const cls = t === "ok" ? "badge-ok" : t === "bad" ? "badge-bad" : t === "warn" ? "badge-warn" : "badge-neutral";
  return (
    <span className={`badge ${cls}`} data-testid="freshness-badge" title="fresh: within 1.5 collection intervals; aging: within 3; stale: older">
      {freshnessText(value)}
    </span>
  );
}

function useAction<T>() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<T | null>(null);
  const run = useCallback(async (fn: () => Promise<T>): Promise<T | null> => {
    setBusy(true);
    setError(null);
    try {
      const r = await fn();
      setResult(r);
      return r;
    } catch (e) {
      setError(errText(e));
      return null;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, result, run, setResult, setError };
}

// ---- registration ---------------------------------------------------------------------------------------------------
function RegisterSource({ brandId, disabled, onDone }: { brandId: string; disabled: string | null; onDone: () => void }) {
  const id = useId();
  const [type, setType] = useState<SourceType>("youtube_channel");
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [basis, setBasis] = useState<PermissionBasis | "">("public_api_terms");
  const [backfill, setBackfill] = useState("14");
  const [retention, setRetention] = useState("180");
  const [cadence, setCadence] = useState<"" | "30" | "60">("");
  const [ai, setAi] = useState(NO_AI_ANSWER);
  const [real, setReal] = useState(false);
  const act = useAction<SourceOut>();
  const feed = real && FEED_TYPES.includes(type);
  const manual = MANUAL_TYPES.includes(type);
  const policy = sourcePolicyError(type, basis);
  const bf = Number(backfill);
  const rt = Number(retention);
  const errors = [
    !name.trim() ? "A name is required." : null,
    url && !/^https?:\/\/\S+$/.test(url) ? "The URL must start with http:// or https://." : null,
    feed && !/^https:\/\/\S+$/.test(url) ? "A feed needs its address, starting with https://." : null,
    !Number.isInteger(bf) || bf < 1 || bf > 90 ? "Backfill is 1 to 90 days." : null,
    !Number.isInteger(rt) || rt < 1 || rt > 3650 ? "Retention is 1 to 3650 days." : null,
    policy,
  ].filter((x): x is string => !!x);
  const submit = async () => {
    const body: SourceCreate = {
      source_type: type,
      name: name.trim(),
      url: url.trim() || null,
      collector: manual ? "manual" : feed ? "rss" : "fixture",
      permission_basis: basis || null,
      backfill_days: bf,
      retention_days: rt,
      sandbox_interval_seconds: cadence && !feed ? (Number(cadence) as 30 | 60) : null,
      ...aiUseBody(ai),
    };
    if (await act.run(() => sandboxApi.createSource(brandId, body, newKey()))) {
      setName("");
      setUrl("");
      onDone();
    }
  };
  return (
    <section className="card" data-testid="register-source">
      <div className="card-head">
        <div>
          <h2>Register a source</h2>
          <p>A feed of news or dates can be read from its address once that is approved. Other collected sources give test data. The rest is entered by a person.</p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-type`}>Source type</label>
            <select id={`${id}-type`} className="select" value={type} onChange={(e) => setType(e.target.value as SourceType)} data-testid="source-type">
              <optgroup label="Collected">
                {COLLECTED_TYPES.map((t) => (
                  <option key={t} value={t}>{humanize(t)}</option>
                ))}
              </optgroup>
              <optgroup label="Manual import">
                {MANUAL_TYPES.map((t) => (
                  <option key={t} value={t}>{humanize(t)}</option>
                ))}
              </optgroup>
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-name`}>Name</label>
            <input id={`${id}-name`} className="input" maxLength={300} value={name} onChange={(e) => setName(e.target.value)} data-testid="source-name" />
          </div>
          {FEED_TYPES.includes(type) && (
            <div className="field">
              <label htmlFor={`${id}-how`}>What is read</label>
              <select id={`${id}-how`} className="select" value={real ? "feed" : "test"} onChange={(e) => setReal(e.target.value === "feed")} data-testid="source-how">
                <option value="test">Test data</option>
                <option value="feed">The feed at this address</option>
              </select>
              {feed && <span className="field-hint">RSS, Atom or a calendar file. Another person has to approve the address before it is read.</span>}
            </div>
          )}
          <div className="field">
            <label htmlFor={`${id}-url`}>{feed ? "Address of the feed" : "URL (optional)"}</label>
            <input id={`${id}-url`} className="input" maxLength={2000} value={url} placeholder="https://" onChange={(e) => setUrl(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-basis`}>Permission basis {manual && <span className="muted">(not needed for manual import)</span>}</label>
            <select id={`${id}-basis`} className="select" value={basis} onChange={(e) => setBasis(e.target.value as PermissionBasis | "")} data-testid="source-basis">
              <option value="">None recorded</option>
              {PERMISSION_BASES.map((b) => (
                <option key={b.value} value={b.value}>{b.label}</option>
              ))}
            </select>
            <span className="field-hint">{PERMISSION_BASES.find((b) => b.value === basis)?.help ?? "Collection without a recorded basis is refused."}</span>
          </div>
          <AiUseField value={ai} onChange={setAi} />
          <div className="field">
            <label htmlFor={`${id}-bf`}>Backfill window (days, 1–90)</label>
            <input id={`${id}-bf`} className="input" inputMode="numeric" value={backfill} onChange={(e) => setBackfill(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-rt`}>Retention (days, 1–3650)</label>
            <input id={`${id}-rt`} className="input" inputMode="numeric" value={retention} onChange={(e) => setRetention(e.target.value)} />
          </div>
          {!manual && !feed && (
            <div className="field">
              <label htmlFor={`${id}-cad`}>For tests</label>
              <select id={`${id}-cad`} className="select" value={cadence} onChange={(e) => setCadence(e.target.value as "" | "30" | "60")}>
                <option value="">Off (daily interval)</option>
                <option value="30">Every 30 s (for tests)</option>
                <option value="60">Every 60 s (for tests)</option>
              </select>
              <span className="field-hint">Only on a test computer; a real server refuses it.</span>
            </div>
          )}
        </div>
        {name && errors.length > 0 && (
          <Notice tone="warn">
            {errors.map((e) => (
              <div key={e}>{e}</div>
            ))}
          </Notice>
        )}
        {disabled && <Notice tone="warn">{disabled}</Notice>}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={!!disabled || act.busy || errors.length > 0} onClick={submit} data-testid="register-source-submit">
            <Icon name="plug" size={14} /> {act.busy ? "Registering…" : "Register source"}
          </button>
        </div>
        {act.error && <Notice tone="bad">Registration refused: {act.error}</Notice>}
        {act.result && !act.error && (
          <Notice tone="ok">
            Registered <strong>{act.result.name}</strong>. {act.result.feed?.sentence} ({humanize(act.result.collector)} collector, schedule {humanize(act.result.schedule_state)}).
          </Notice>
        )}
      </div>
    </section>
  );
}

function BulkRegister({ brandId, disabled, onDone }: { brandId: string; disabled: string | null; onDone: () => void }) {
  const id = useId();
  const [text, setText] = useState("");
  const act = useAction<{ count: number }>();
  const parsed = parseSourceRows(text);
  const submit = async () => {
    if (await act.run(() => sandboxApi.bulkCreateSources(brandId, { sources: parsed.rows }, newKey()))) {
      setText("");
      onDone();
    }
  };
  return (
    <section className="card" data-testid="bulk-register">
      <div className="card-head">
        <div>
          <h2>Bulk registration</h2>
          <p>Paste up to 50 rows: <code>source_type, name, url, permission_basis</code> (tab, comma or semicolon separated). All rows are registered or none.</p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="field">
          <label htmlFor={`${id}-rows`}>Rows</label>
          <textarea
            id={`${id}-rows`}
            className="textarea"
            value={text}
            placeholder={"source_type,name,url,permission_basis\nyoutube_channel,Rival finance channel,https://youtube.example/rival,public_api_terms\nwhatsapp_channel,Our WhatsApp channel,,own_property"}
            onChange={(e) => setText(e.target.value)}
            data-testid="bulk-rows"
          />
        </div>
        {text.trim() && (
          <div data-testid="bulk-preview">
            {parsed.errors.length > 0 ? (
              <Notice tone="warn">
                {parsed.errors.map((e) => (
                  <div key={e}>{e}</div>
                ))}
              </Notice>
            ) : (
              <p className="muted small">{parsed.rows.length} valid rows: {parsed.rows.map((r) => r.name).join(", ")}</p>
            )}
          </div>
        )}
        {disabled && <Notice tone="warn">{disabled}</Notice>}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" disabled={!!disabled || act.busy || parsed.errors.length > 0 || parsed.rows.length === 0} onClick={submit} data-testid="bulk-submit">
            <Icon name="layers" size={14} /> {act.busy ? "Registering…" : `Register ${parsed.rows.length || ""} sources`}
          </button>
        </div>
        {act.error && <Notice tone="bad">Nothing was registered: {act.error}</Notice>}
        {act.result && !act.error && <Notice tone="ok">Registered {act.result.count} sources.</Notice>}
      </div>
    </section>
  );
}

// ---- per-source actions ---------------------------------------------------------------------------------------------
function ScheduleDetail({ brandId, sourceId }: { brandId: string; sourceId: string }) {
  const [s, setS] = useState<ScheduleStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    sandboxApi.sourceSchedule(brandId, sourceId).then((x) => live && setS(x), (e) => live && setErr(errText(e)));
    return () => {
      live = false;
    };
  }, [brandId, sourceId]);
  if (err) return <Notice tone="bad">Schedule status unavailable: {err}</Notice>;
  if (!s) return <p className="muted small">Loading schedule…</p>;
  const t = s.temporal;
  return (
    <dl className="kv" data-testid="schedule-detail">
      <dt>Schedule in the work queue</dt>
      <dd><code>{s.temporal_schedule_id}</code></dd>
      <dt>Desired / recorded</dt>
      <dd>
        <StatusBadge value={s.desired_state} /> / <StatusBadge value={s.recorded_state} />
        {!s.sync_enabled && <span className="muted"> (not carried out here: the timer is switched off)</span>}
      </dd>
      <dt>Interval</dt>
      <dd>every {s.interval_seconds >= 3600 ? `${Math.round(s.interval_seconds / 3600)} h` : `${s.interval_seconds} s`}{s.sandbox_cadence ? " (for tests)" : ""}</dd>
      {s.schedule_error && (
        <>
          <dt>Last sync error</dt>
          <dd className="muted">{s.schedule_error}</dd>
        </>
      )}
      <dt>What the timer reports</dt>
      <dd>
        {t ? (
          <>
            <StatusBadge value={t.state} /> {t.num_actions != null && <span className="muted">· {t.num_actions} fires</span>}
            {t.error && <span className="muted"> · {t.error}</span>}
            {t.next_action_times && t.next_action_times.length > 0 && <div className="small">Next: {formatUtc(t.next_action_times[0])}</div>}
            {t.recent_actions && t.recent_actions.length > 0 && (
              <div className="small">Last fired: {formatUtc(t.recent_actions[t.recent_actions.length - 1].started_at ?? null)}</div>
            )}
          </>
        ) : (
          <span className="muted">Not reported</span>
        )}
      </dd>
    </dl>
  );
}

function ManualImport({ brandId, source, onDone }: { brandId: string; source: SourceOut; onDone: () => void }) {
  const id = useId();
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [link, setLink] = useState("");
  const act = useAction<CollectionRun>();
  const submit = async () => {
    const r = await act.run(() =>
      sandboxApi.collectSource(brandId, source.source_id, { mode: "manual", entries: [{ title: title.trim(), content, url: link.trim() || null, synthetic: false }] }, newKey()),
    );
    if (r) {
      setTitle("");
      setContent("");
      setLink("");
      onDone();
    }
  };
  return (
    <div className="stack" data-testid="manual-import">
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-t`}>Title</label>
          <input id={`${id}-t`} className="input" maxLength={500} value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-u`}>Link (optional)</label>
          <input id={`${id}-u`} className="input" maxLength={2000} value={link} onChange={(e) => setLink(e.target.value)} />
        </div>
        <div className="field span-2">
          <label htmlFor={`${id}-c`}>Content</label>
          <textarea id={`${id}-c`} className="textarea" maxLength={20000} value={content} onChange={(e) => setContent(e.target.value)} />
        </div>
      </div>
      <div className="btn-row">
        <button type="button" className="btn btn-primary btn-sm" disabled={act.busy || !title.trim()} onClick={submit}>
          {act.busy ? "Importing…" : "Import entry"}
        </button>
      </div>
      {act.error && <Notice tone="bad">Import refused: {act.error}</Notice>}
      {act.result && !act.error && <Notice tone="ok">{runSummary(act.result)}</Notice>}
    </div>
  );
}

function SourceRow({ brandId, s, canWrite, canRule, platform, onDone }: { brandId: string; s: SourceOut; canWrite: string | null; canRule: string | null; platform: boolean; onDone: () => void }) {
  const [open, setOpen] = useState<"" | "schedule" | "manual">("");
  const [days, setDays] = useState(String(s.backfill_days));
  const [confirm, setConfirm] = useState(false);
  const [reason, setReason] = useState("");
  const act = useAction<string>();
  const revoked = s.status === "revoked";
  const manual = s.collector === "manual";
  const collect = (mode: "incremental" | "backfill") =>
    act.run(async () => {
      const r = await sandboxApi.collectSource(brandId, s.source_id, mode === "backfill" ? { mode, days: Number(days) } : { mode }, newKey());
      onDone();
      return `${mode === "backfill" ? "Backfill" : "Collection"} ${r.status}: ${runSummary(r)}`;
    });
  const setStatus = (status: "active" | "paused") =>
    act.run(async () => {
      const r = await sandboxApi.updateSource(brandId, s.source_id, { status });
      onDone();
      return `Source ${r.status}; schedule ${humanize(r.schedule_state)}.`;
    });
  const revoke = () =>
    act.run(async () => {
      const r = await sandboxApi.revokeSource(brandId, s.source_id, reason.trim() || "revoked in the console", newKey());
      setConfirm(false);
      onDone();
      return `Revoked: ${r.items_revoked} items withdrawn, ${r.raw_evidence_deleted} raw payloads deleted, ${r.signals_expired} signals expired, ${r.knowledge_revoked} knowledge chunks revoked.`;
    });
  const block = canWrite ?? (revoked ? "This source is revoked." : null);
  const feed = revoked ? null : s.feed;
  const unread = !!feed && feed.state !== "ready";
  const approve = () =>
    act.run(async () => {
      const r = await sandboxApi.approveFeed(brandId, s.source_id, s.url ?? "", newKey());
      onDone();
      return `Address approved. ${r.feed?.sentence ?? ""}`;
    });
  return (
    <>
      <tr data-testid="source-row">
        <td>
          <div className="cell-title">{s.name} {s.synthetic && <SyntheticLabel />}</div>
          <div className="cell-sub">{humanize(s.source_type)}{s.url ? ` · ${s.url}` : ""}</div>
          {feed && (
            <div className="cell-sub" data-testid="feed-state">
              {feed.sentence}
              {feed.approved_at ? ` Address approved ${formatUtc(feed.approved_at)}.` : ""}
              {feed.state === "waiting" && !feed.may_approve ? " This has to be another person than the one who entered it, with the right to do so." : ""}
              {feed.state === "no_record" && platform && <> <Link href="/platform/guardian/providers">Open the connectors</Link></>}
            </div>
          )}
          {feed?.may_approve && (
            <button type="button" className="btn btn-primary btn-sm" disabled={!!canRule || act.busy} title={canRule ?? undefined} onClick={approve} data-testid="feed-approve">
              Approve this address
            </button>
          )}
        </td>
        <td>
          <div>{humanize(s.collector)}</div>
          <div className="cell-sub">{s.permission_basis ? humanize(s.permission_basis) : "no basis recorded"}</div>
        </td>
        <td><StatusBadge value={s.status} /></td>
        <td><FreshnessBadge value={s.freshness} /></td>
        <td>{s.last_collected_at ? formatUtc(s.last_collected_at) : <span className="muted">never</span>}</td>
        <td>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(open === "schedule" ? "" : "schedule")} data-testid="schedule-toggle">
            {humanize(s.schedule_state)}
          </button>
        </td>
        <td>
          <div className="btn-row">
            {!manual && (
              <>
                <button type="button" className="btn btn-sm" disabled={!!block || unread || act.busy || s.status !== "active"} onClick={() => collect("incremental")} data-testid="collect-now">
                  <Icon name="refresh" size={13} /> Collect now
                </button>
                <span className="row">
                  <input className="input" style={{ width: 56 }} aria-label="Backfill days" inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
                  <button type="button" className="btn btn-sm" disabled={!!block || unread || act.busy || s.status !== "active"} onClick={() => collect("backfill")} data-testid="backfill">
                    Backfill
                  </button>
                </span>
              </>
            )}
            {manual && (
              <button type="button" className="btn btn-sm" disabled={!!block || act.busy} onClick={() => setOpen(open === "manual" ? "" : "manual")} data-testid="manual-toggle">
                Import entry
              </button>
            )}
            {s.status === "active" && !manual && (
              <button type="button" className="btn btn-ghost btn-sm" disabled={!!canRule || act.busy} onClick={() => setStatus("paused")} data-testid="source-pause">Pause</button>
            )}
            {(s.status === "paused" || s.status === "error") && (
              <button type="button" className="btn btn-ghost btn-sm" disabled={!!canRule || act.busy} onClick={() => setStatus("active")} data-testid="source-resume">Resume</button>
            )}
            {!revoked && (
              <button type="button" className="btn btn-danger btn-sm" disabled={!!canRule || act.busy} onClick={() => setConfirm(true)} data-testid="revoke">
                Revoke
              </button>
            )}
          </div>
        </td>
      </tr>
      {(open || act.error || act.result) && (
        <tr>
          <td colSpan={7}>
            <div className="stack">
              {act.error && <Notice tone="bad">{act.error}</Notice>}
              {act.result && !act.error && <Notice tone="ok">{act.result}</Notice>}
              {open === "schedule" && <ScheduleDetail brandId={brandId} sourceId={s.source_id} />}
              {open === "manual" && <ManualImport brandId={brandId} source={s} onDone={onDone} />}
            </div>
          </td>
        </tr>
      )}
      {confirm && (
        <ConfirmDialog title={`Revoke ${s.name}?`} confirmLabel="Revoke source" confirmTone="danger" busy={act.busy} onConfirm={revoke} onCancel={() => setConfirm(false)} testId="revoke-dialog">
          <p>Its items leave every analysis, its raw payloads are deleted, its schedule is removed and any knowledge promoted from it is revoked. This cannot be undone.</p>
          <div className="field">
            <label htmlFor={`revoke-${s.source_id}`}>Reason (recorded in the audit log)</label>
            <input id={`revoke-${s.source_id}`} className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
          </div>
        </ConfirmDialog>
      )}
    </>
  );
}

export function SourcesPanel({ mode, brandId, rev, canWrite, canRule, platform, onChanged }: { mode: ApiMode; brandId: string; rev: number; canWrite: string | null; canRule: string | null; platform: boolean; onChanged: () => void }) {
  const loader = useCallback(() => sandboxApi.intelligenceSources(brandId), [brandId]);
  const { state, refresh } = useSandbox<SourceOut[]>(mode, loader);
  useEffect(() => {
    if (rev > 0) refresh();
  }, [rev, refresh]);
  const sources = state.data ?? [];
  return (
    <div className="stack" data-testid="sources-panel">
      <div className="grid grid-2">
        <RegisterSource brandId={brandId} disabled={canRule} onDone={onChanged} />
        <BulkRegister brandId={brandId} disabled={canRule} onDone={onChanged} />
      </div>
      <section className="card">
        <div className="card-head">
          <div>
            <h2>Sources ({sources.length})</h2>
            <p>Test data is marked as such. What a feed brings is somebody else&apos;s text, not a checked fact; each run is listed in the history with its numbers and errors.</p>
          </div>
        </div>
        {state.status === "loading" ? (
          <LoadingState label="Loading sources" rows={1} />
        ) : state.status === "error" ? (
          <div className="card-body"><Notice tone="bad">Sources unavailable: {state.error?.message} ({state.error?.error_code})</Notice></div>
        ) : sources.length === 0 ? (
          <EmptyState icon="database" title="No research sources registered for this brand." />
        ) : (
          <div className="table-wrap">
            <table data-testid="source-table">
              <thead>
                <tr>
                  <th scope="col">Source</th>
                  <th scope="col">Collector / basis</th>
                  <th scope="col">Status</th>
                  <th scope="col">Freshness</th>
                  <th scope="col">Last collected</th>
                  <th scope="col">Schedule</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {sources.map((s) => (
                  <SourceRow key={s.source_id} brandId={brandId} s={s} canWrite={canWrite} canRule={canRule} platform={platform} onDone={onChanged} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export function CollectionsPanel({ mode, brandId, rev, sources }: { mode: ApiMode; brandId: string; rev: number; sources: SourceOut[] }) {
  const loader = useCallback(() => sandboxApi.intelligenceCollections(brandId), [brandId]);
  const { state, refresh } = useSandbox<CollectionRun[]>(mode, loader);
  useEffect(() => {
    if (rev > 0) refresh();
  }, [rev, refresh]);
  const names = new Map(sources.map((s) => [s.source_id, s.name]));
  const runs = state.data ?? [];
  return (
    <section className="card" data-testid="collections-panel">
      <div className="card-head">
        <div>
          <h2>Collection history</h2>
          <p>Every run: who or what triggered it (schedule, API, person), its window, counts and any error. A failed run is shown with its error code, never as zero items.</p>
        </div>
      </div>
      {state.status === "loading" ? (
        <LoadingState label="Loading collection runs" rows={1} />
      ) : state.status === "error" ? (
        <div className="card-body"><Notice tone="bad">Collection history unavailable: {state.error?.message}</Notice></div>
      ) : runs.length === 0 ? (
        <EmptyState icon="clock" title="No collection has run for this brand yet." />
      ) : (
        <div className="table-wrap">
          <table data-testid="collection-table">
            <thead>
              <tr>
                <th scope="col">Started</th>
                <th scope="col">Source</th>
                <th scope="col">Mode / trigger</th>
                <th scope="col">Status</th>
                <th scope="col">Result</th>
                <th scope="col">Window</th>
                <th scope="col">Run</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.collection_id} data-testid="collection-row">
                  <td>{formatUtc(r.started_at ?? r.created_at)}</td>
                  <td>{(r.source_id && names.get(r.source_id)) ?? shortId(r.source_id)} {r.synthetic && <SyntheticLabel />}</td>
                  <td>
                    {humanize(r.mode)}
                    <div className="cell-sub">{humanize(r.trigger)}{r.actor_id ? ` · ${r.actor_id}` : ""}</div>
                  </td>
                  <td><StatusBadge value={r.status} /></td>
                  <td>
                    {runSummary(r)}
                    {r.error_detail && <div className="cell-sub">{r.error_detail}</div>}
                  </td>
                  <td className="small">{r.window_start ? `${formatUtc(r.window_start)} → ${formatUtc(r.window_end)}` : "—"}</td>
                  <td className="small"><code title={r.temporal_workflow_id ?? r.idempotency_key ?? ""}>{shortId(r.collection_id)}</code></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}


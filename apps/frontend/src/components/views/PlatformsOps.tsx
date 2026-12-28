"use client";

/**
 * Final mission FM-6 (pass 2): platform connector operations on /platforms over fm-5's /sandbox/v1/platforms/*.
 * Connectors (with the exact blocker of every disabled platform and the website), readiness, channel health, channel
 * config (expected_version; vault reference names only), format limits + validation, YouTube quota check, work orders
 * (create, detail, manual receipt, requeue, cancel), recorded imports and native analytics/feedback views. A channel is
 * connected in the client workspace. Nothing here sends or publishes anything.
 */
import Link from "next/link";
import { useCallback, useId, useState, type ReactNode } from "react";
import type {
  BrandList,
  PlatformChannelConfigView,
  PlatformWorkOrderView,
} from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { DISPATCH_BLOCKER, parseCredentialRefs, platformsApi } from "../../lib/platforms-client";
import { commentRows, EMPTY_COMMENT, EMPTY_FIGURE, EMPTY_POST, figureRows, isoDay, postContent, postErrors, quotaOps, type PostPlatform } from "../../lib/platform-forms";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { ConnectionError } from "../ConnectionError";
import { ScopeRequired } from "../ScopeRequired";
import { SyntheticLabel } from "../SyntheticLabel";
import { EmptyState, LoadingState, Notice, StatusBadge } from "../ui/primitives";
import { BrandSelect, errText, newKey, useActorRoles } from "../forms/shared";
import { ChannelSelect, CommentLines, FigureLines, PostFields, useChannels } from "../m45/PlatformForms";

function hostOf(u: string): string {
  try {
    return new URL(u).hostname;
  } catch {
    return u.slice(0, 60);
  }
}

function Card({ title, sub, testId, children }: { title: string; sub: string; testId: string; children: ReactNode }) {
  return (
    <section className="card" data-testid={testId}>
      <div className="card-head">
        <div>
          <h2>
            {title} <SyntheticLabel />
          </h2>
          <p>{sub}</p>
        </div>
      </div>
      <div className="card-body stack">{children}</div>
    </section>
  );
}

function Load<T>({ load, label, children }: { load: () => Promise<T>; label: string; children: (d: T, refresh: () => void) => ReactNode }) {
  const s = useSandbox<T>("connected-sandbox", load);
  if (s.state.status === "error" && s.state.error) return <ConnectionError error={s.state.error} onRetry={s.retry} />;
  if (!s.state.data) return <LoadingState label={`Loading ${label}…`} rows={1} />;
  return <>{children(s.state.data, s.refresh)}</>;
}

/** One POST/PUT with busy/error/result state; `block` disables it with the reason shown. */
function useAction<R>() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<R | null>(null);
  async function run(fn: () => Promise<R>, after?: (r: R) => void) {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const r = await fn();
      setResult(r);
      after?.(r);
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  /** Clears a shown confirmation (it describes the saved version, not a later edit). */
  const clear = () => setResult(null);
  return { busy, error, result, run, clear };
}

type LocalAction<R> = ReturnType<typeof useAction<R>>;

function Block({ reason, testId }: { reason: string | null; testId: string }) {
  return reason ? (
    <p className="small muted" data-testid={testId}>
      {reason}
    </p>
  ) : null;
}

function Connectors() {
  return (
    <Load load={platformsApi.connectors} label="connectors">
      {(d) => (
        <div className="table-wrap">
          <table className="table" data-testid="platform-connectors">
            <thead>
              <tr>
                <th scope="col">Platform</th>
                <th scope="col">State</th>
                <th scope="col">Publishing</th>
                <th scope="col">Blocker / reason</th>
              </tr>
            </thead>
            <tbody>
              {d.items.map((c) => (
                <tr key={c.platform} data-testid="platform-connector" data-platform={c.platform} data-state={c.state}>
                  <th scope="row">{c.label}</th>
                  <td>
                    <StatusBadge value={c.state} label={humanize(c.state)} />
                  </td>
                  <td className="small">
                    {humanize(c.publishing_method)} · live {String(c.live_enabled)} · analytics {humanize(c.analytics_source)} · OAuth {c.oauth_supported ? "supported (exchange disabled)" : "no"}
                  </td>
                  <td className="small">
                    {c.reason}
                    {c.sources.length > 0 && (
                      <div className="cell-sub">
                        Sources:{" "}
                        {c.sources.map((s, i) => (
                          <span key={s.url}>
                            {i ? ", " : ""}
                            <a href={s.url} target="_blank" rel="noreferrer noopener">
                              {hostOf(s.url)}
                            </a>{" "}
                            ({s.accessed})
                          </span>
                        ))}
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Load>
  );
}

function Readiness({ brand }: { brand: string }) {
  const load = useCallback(() => platformsApi.readiness(brand), [brand]);
  const loadHealth = useCallback(() => platformsApi.health(brand), [brand]);
  return (
    <>
      <Load load={load} label="readiness">
        {(d) => (
          <ul className="small" data-testid="platform-readiness" style={{ margin: 0, paddingLeft: "1.1rem" }}>
            <li>Production {d.production ?? "HOLD"} · live publishing {String(d.live_publishing_enabled ?? false)}</li>
            {d.items.map((i) => (
              <li key={i.platform} data-testid="platform-readiness-item" data-platform={i.platform}>
                <strong>{i.platform}</strong>: {humanize(i.state)} · {i.configured_count}/{i.planning_channel_count} channel(s) configured · path {i.publish_path}
                {i.blockers.length ? ` · blockers: ${i.blockers.map((b) => `${b.code} (${b.dependency})`).join("; ")}` : ""}
              </li>
            ))}
          </ul>
        )}
      </Load>
      <Load load={loadHealth} label="channel health">
        {(d) =>
          d.items.length === 0 ? (
            <p className="muted">No WhatsApp or YouTube channel in scope.</p>
          ) : (
            <div className="table-wrap">
              <table className="table" data-testid="platform-health">
                <thead>
                  <tr>
                    <th scope="col">Channel</th>
                    <th scope="col">Readiness</th>
                    <th scope="col">Credentials (reference names)</th>
                    <th scope="col">Work orders</th>
                    <th scope="col">Blockers</th>
                  </tr>
                </thead>
                <tbody>
                  {d.items.map((h) => (
                    <tr key={h.channel_id} data-testid="platform-health-row" data-readiness={h.readiness}>
                      <th scope="row">
                        {h.label} <span className="cell-sub">{h.platform}</span>
                      </th>
                      <td className="small">
                        <StatusBadge value={h.readiness} label={humanize(h.readiness)} /> · adapter {h.adapter} · kill switch {h.kill_switch_engaged ? "engaged" : "not engaged"}
                        {h.oauth ? ` · OAuth connected ${String(h.oauth.connected)}, last attempt ${h.oauth.last_attempt_outcome ?? "none"}` : ""}
                      </td>
                      <td className="small">{h.credentials.length ? h.credentials.map((c) => `${c.kind}: ${c.ref} (${humanize(c.status)})`).join("; ") : "none"}</td>
                      <td className="small">{h.work_orders.map((w) => `${humanize(w.state)} ${w.count}`).join(", ") || "none"}</td>
                      <td className="small">{h.blockers.map((b) => `${b.code} (${b.dependency})`).join("; ") || "none"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </Load>
    </>
  );
}

/**
 * Mission 42: holds the save action of one channel. A save changes the version, which remounts ConfigEditor with the
 * new values and would discard its confirmation (same defect as the workflow editor, commit cf905a7).
 */
function ChannelConfig(props: { c: PlatformChannelConfigView; brand: string; block: string | null; onSaved: () => void }) {
  const save = useAction<PlatformChannelConfigView>();
  return <ConfigEditor key={props.c.version} {...props} act={save} />;
}

function ConfigEditor({ c, brand, block, act, onSaved }: { c: PlatformChannelConfigView; brand: string; block: string | null; act: LocalAction<PlatformChannelConfigView>; onSaved: () => void }) {
  const id = useId();
  const [name, setName] = useState(c.display_name);
  const [tz, setTz] = useState(c.timezone);
  const [cap, setCap] = useState(c.manual_daily_capacity === null ? "" : String(c.manual_daily_capacity));
  const [refs, setRefs] = useState(c.credential_refs.map((r) => `${r.kind}=${r.ref}`).join("\n"));
  const [scopes, setScopes] = useState(c.oauth_scopes.join(" "));
  const [redirect, setRedirect] = useState(c.oauth_redirect_uri ?? "");
  const [events, setEvents] = useState(false);
  const edit = (set: (v: string) => void) => (e: { target: { value: string } }) => {
    set(e.target.value);
    if (act.result) act.clear();
  };
  const parsedRefs = parseCredentialRefs(refs);
  const errors: string[] = [];
  if (!name.trim()) errors.push("Display name is required");
  if (!tz.trim()) errors.push("Timezone is required (IANA name)");
  if (cap.trim() && !/^\d{1,5}$/.test(cap.trim())) errors.push("Manual daily capacity: a whole number, or blank");
  if (!parsedRefs.ok) errors.push(parsedRefs.error);
  if (redirect.trim() && !/^https?:\/\//.test(redirect.trim())) errors.push("OAuth redirect URI must be an http(s) URL");
  const loadEvents = useCallback(() => platformsApi.configEvents(brand, c.channel_id), [brand, c.channel_id]);
  return (
    <div className="stack" data-testid="platform-config" data-channel={c.channel_id} data-version={c.version}>
      <p className="small" style={{ margin: 0 }}>
        <strong>{c.label}</strong> ({c.platform}) · {humanize(c.publishing_method)} · version {c.version} · {c.configured ? "configured" : "not configured"}
        {c.updated_by ? ` · last change by ${c.updated_by} ${c.updated_at ? formatUtc(c.updated_at) : ""}` : ""}
      </p>
      <div className="grid grid-2">
        <div className="field">
          <label htmlFor={`${id}-n`}>Display name</label>
          <input id={`${id}-n`} className="input" maxLength={120} value={name} onChange={edit(setName)} data-testid="platform-config-name" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-tz`}>Timezone</label>
          <input id={`${id}-tz`} className="input" maxLength={64} value={tz} onChange={edit(setTz)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-cap`}>Manual daily capacity</label>
          <input id={`${id}-cap`} className="input" value={cap} onChange={edit(setCap)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-r`}>Credential references (kind=vault://…, one per line; names only, never secrets)</label>
          <textarea id={`${id}-r`} className="input" rows={2} value={refs} onChange={edit(setRefs)} data-testid="platform-config-refs" />
        </div>
        {c.platform === "youtube" && (
          <>
            <div className="field">
              <label htmlFor={`${id}-s`}>OAuth scopes (space separated)</label>
              <input id={`${id}-s`} className="input" value={scopes} onChange={edit(setScopes)} />
            </div>
            <div className="field">
              <label htmlFor={`${id}-u`}>OAuth redirect URI</label>
              <input id={`${id}-u`} className="input" value={redirect} onChange={edit(setRedirect)} />
            </div>
          </>
        )}
      </div>
      {errors.length > 0 && <ul className="muted small">{errors.map((e) => <li key={e}>{e}</li>)}</ul>}
      <div className="btn-row">
        <button
          type="button"
          className="btn btn-primary"
          disabled={act.busy || errors.length > 0 || block !== null}
          data-testid="platform-config-save"
          onClick={() =>
            act.run(
              () =>
                platformsApi.updateConfig(c.channel_id, {
                  brand_id: brand || null,
                  display_name: name.trim(),
                  timezone: tz.trim(),
                  expected_version: c.version,
                  manual_daily_capacity: cap.trim() ? Number(cap) : null,
                  credential_refs: parsedRefs.ok ? parsedRefs.value : [],
                  oauth_scopes: scopes.split(/\s+/).filter(Boolean),
                  oauth_redirect_uri: redirect.trim() || null,
                  property_id: c.property_id,
                }),
              onSaved,
            )
          }
        >
          Save (expects version {c.version})
        </button>
        <button type="button" className="btn" onClick={() => setEvents(!events)} aria-expanded={events}>
          {events ? "Hide history" : "Change history"}
        </button>
        {c.platform === "youtube" && (
          <Link className="btn" href="/workspace?tab=connections" data-testid="platform-connect-youtube">
            Connect with YouTube
          </Link>
        )}
      </div>
      <Block reason={block} testId="platform-config-block" />
      {act.error && <Notice tone="bad">{act.error}. A version conflict means someone else changed this channel: reload and retry.</Notice>}
      {act.result && (
        <div role="status" data-testid="platform-config-saved">
          <Notice tone="ok">Saved as version {act.result.version}.</Notice>
        </div>
      )}
      {events && (
        <Load load={loadEvents} label="config history">
          {(d) =>
            d.items.length === 0 ? (
              <p className="muted small">No changes recorded.</p>
            ) : (
              <ul className="small">
                {d.items.map((e) => (
                  <li key={e.version}>
                    v{e.version} by {e.actor_id} at {formatUtc(e.created_at)}: {Object.keys(e.change).join(", ") || "no fields"}
                  </li>
                ))}
              </ul>
            )
          }
        </Load>
      )}
    </div>
  );
}

function Channels({ brand, block }: { brand: string; block: string | null }) {
  const load = useCallback(() => platformsApi.channels(brand), [brand]);
  return (
    <Load load={load} label="channel configuration">
      {(d, refresh) =>
        d.items.length === 0 ? (
          <p className="muted">No configurable channel (WhatsApp/YouTube) in scope.</p>
        ) : (
          <>{d.items.map((c) => <ChannelConfig key={c.channel_id} c={c} brand={brand} block={block} onSaved={refresh} />)}</>
        )
      }
    </Load>
  );
}

function FormatTools() {
  const id = useId();
  const [platform, setPlatform] = useState<PostPlatform>("youtube");
  const [post, setPost] = useState(EMPTY_POST);
  const [plan, setPlan] = useState(() => ({ day: isoDay(Date.now()), uploads: "1", covers: "1", captions: "1" }));
  const v = useAction<Awaited<ReturnType<typeof platformsApi.validate>>>();
  const qa = useAction<Awaited<ReturnType<typeof platformsApi.quota>>>();
  const missing = postErrors(platform, post);
  const day = quotaOps(plan);
  return (
    <>
      <Load load={platformsApi.limits} label="format limits">
        {(d) => (
          <div className="table-wrap">
            <table className="table" data-testid="platform-limits">
              <thead>
                <tr>
                  <th scope="col">Platform · field</th>
                  <th scope="col">Limit</th>
                  <th scope="col">Status / source</th>
                </tr>
              </thead>
              <tbody>
                {d.items.map((l) => (
                  <tr key={`${l.platform}-${l.field}`} data-status={l.status}>
                    <th scope="row">
                      {l.platform} · {l.field}
                    </th>
                    <td>{l.value === null ? "Unknown" : `${l.value} ${l.unit}`}</td>
                    <td className="small">
                      {l.status} · <a href={l.source_url} target="_blank" rel="noreferrer noopener">source</a> ({l.accessed}) {l.note}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Load>
      <h3>Check the words of a post</h3>
      <div className="field">
        <label htmlFor={`${id}-p`}>Platform</label>
        <select id={`${id}-p`} className="select" value={platform} onChange={(e) => (setPlatform(e.target.value as PostPlatform), v.clear())} data-testid="platform-validate-platform">
          <option value="youtube">YouTube</option>
          <option value="whatsapp">WhatsApp Channel</option>
        </select>
      </div>
      <PostFields platform={platform} d={post} onChange={(d) => (setPost(d), v.clear())} testId="platform-validate-post" words />
      {missing.length > 0 && <p className="muted small">{missing.join(". ")}.</p>}
      <div className="btn-row">
        <button type="button" className="btn" disabled={v.busy || missing.length > 0} onClick={() => v.run(() => platformsApi.validate(platform, postContent(platform, post), newKey()))} data-testid="platform-validate">
          Check
        </button>
      </div>
      {v.error && <Notice tone="bad">{v.error}</Notice>}
      {v.result && (
        <Notice tone={v.result.verdict === "INVALID" ? "bad" : "ok"}>
          <span data-testid="platform-validate-result">
            {v.result.verdict === "INVALID" ? "Not allowed on this platform. " : "Fits the documented rules. "}
            {v.result.issues.map((i) => `${humanize(i.field)}: ${i.message}`).join("; ")}
          </span>
        </Notice>
      )}
      <h3>Does one day of uploads fit?</h3>
      <div className="grid grid-2">
        {(
          [
            ["day", "Day", "date"],
            ["uploads", "Videos", "number"],
            ["covers", "Cover pictures", "number"],
            ["captions", "Caption files", "number"],
          ] as const
        ).map(([k, label, type]) => (
          <label key={k} className="field">
            <span>{label}</span>
            <input className="input" type={type} min={type === "number" ? 0 : undefined} value={plan[k]} onChange={(e) => (setPlan({ ...plan, [k]: e.target.value }), qa.clear())} data-testid={`platform-quota-${k}`} />
          </label>
        ))}
      </div>
      {day.error && <p className="muted small">{day.error}</p>}
      <div className="btn-row">
        <button type="button" className="btn" disabled={qa.busy || day.error !== null} onClick={() => qa.run(() => platformsApi.quota(day.ops, newKey()))} data-testid="platform-quota">
          Check the day
        </button>
      </div>
      {qa.error && <Notice tone="bad">{qa.error}</Notice>}
      {qa.result && (
        <Notice tone={qa.result.ok ? "ok" : "warn"}>
          <span data-testid="platform-quota-result">
            {qa.result.days.map((d) => `${d.day}: ${d.uploads} upload(s) and ${d.units} further units ${d.fits ? "fit" : "do not fit"}`).join("; ")}. Compared with the standard allowance YouTube documents, not with
            a figure of your own project.
          </span>
        </Notice>
      )}
    </>
  );
}

function WorkOrderDetail({ w, brand, pub, editor, onChanged }: { w: PlatformWorkOrderView; brand: string; pub: string | null; editor: string | null; onChanged: () => void }) {
  const id = useId();
  const [reason, setReason] = useState("");
  const [reconciled, setReconciled] = useState(false);
  const [kind, setKind] = useState<"PUBLISHED" | "FAILED">("PUBLISHED");
  const [observedAt, setObservedAt] = useState("");
  const [url, setUrl] = useState("");
  const [failure, setFailure] = useState("TIMEOUT");
  const act = useAction<PlatformWorkOrderView>();
  const reasonOk = reason.trim().length >= 3;
  const tsOk = !Number.isNaN(Date.parse(observedAt));
  const done = w.state === "CANCELLED" || w.state === "RECEIPT_RECORDED" || w.state === "FAILED_TERMINAL";
  return (
    <div className="stack" data-testid="work-order-detail" data-state={w.state}>
      <p className="small" style={{ margin: 0 }}>
        {humanize(w.method)} · format {w.format_verdict} · attempts {w.attempts}/{w.max_attempts} · sent {String(w.sent)} · request <code>{shortId(w.request_sha256)}</code>
        {w.last_failure ? ` · last failure ${w.last_failure}` : ""}
        {w.retry_decision ? ` · retry decision ${w.retry_decision.action}${w.retry_decision.delay_seconds !== null ? ` in ${w.retry_decision.delay_seconds}s` : ""}: ${w.retry_decision.reason}` : ""}
      </p>
      {w.receipts.length > 0 && (
        <ul className="small" data-testid="work-order-receipts">
          {w.receipts.map((r) => (
            <li key={r.receipt_id}>
              {r.kind} {r.verdict} at {formatUtc(r.observed_at)} by {r.recorded_by}
              {r.failure_code ? ` (${r.failure_code})` : ""}
              {r.placement_url ? ` · ${r.placement_url}` : ""} · test
            </li>
          ))}
        </ul>
      )}
      <p className="small muted" data-testid="work-order-dispatch-blocker">
        {DISPATCH_BLOCKER}
      </p>
      {!done && (
        <>
          <div className="grid grid-2">
            <div className="field">
              <label htmlFor={`${id}-k`}>Manual receipt</label>
              <select id={`${id}-k`} className="select" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
                <option value="PUBLISHED">Published manually</option>
                <option value="FAILED">Failed</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor={`${id}-o`}>Seen at (your local time)</label>
              <input id={`${id}-o`} className="input" type="datetime-local" value={observedAt} onChange={(e) => setObservedAt(e.target.value)} />
            </div>
            {kind === "PUBLISHED" ? (
              <div className="field">
                <label htmlFor={`${id}-u`}>Placement URL (optional)</label>
                <input id={`${id}-u`} className="input" value={url} onChange={(e) => setUrl(e.target.value)} />
              </div>
            ) : (
              <div className="field">
                <label htmlFor={`${id}-f`}>Failure code</label>
                <select id={`${id}-f`} className="select" value={failure} onChange={(e) => setFailure(e.target.value)}>
                  {["RATE_LIMITED", "TEMPORARY_UNAVAILABLE", "TIMEOUT", "QUOTA_EXCEEDED", "PERMISSION_DENIED", "CREDENTIAL_MISSING", "FORMAT_REJECTED", "CHANNEL_NOT_FOUND", "POLICY_REJECTED", "UNKNOWN_OUTCOME"].map((f) => (
                    <option key={f}>{f}</option>
                  ))}
                </select>
              </div>
            )}
          </div>
          <div className="btn-row">
            <button
              type="button"
              className="btn"
              disabled={act.busy || pub !== null || !tsOk}
              data-testid="work-order-receipt"
              onClick={() =>
                act.run(
                  () =>
                    platformsApi.receipt(
                      w.work_order_id,
                      {
                        brand_id: brand || null,
                        kind,
                        asset_sha256: w.asset_sha256,
                        observed_at: new Date(observedAt).toISOString(),
                        placement_url: kind === "PUBLISHED" ? url.trim() || null : null,
                        failure_code: kind === "FAILED" ? (failure as NonNullable<Parameters<typeof platformsApi.receipt>[1]["failure_code"]>) : null,
                        synthetic: true,
                        note: null,
                      },
                      newKey(),
                    ),
                  onChanged,
                )
              }
            >
              Record test receipt
            </button>
          </div>
          {!tsOk && <p className="small muted">Say when you saw it.</p>}
          <div className="field">
            <label htmlFor={`${id}-r`}>Reason (requeue / cancel, 3+ characters)</label>
            <input id={`${id}-r`} className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="work-order-reason" />
          </div>
          <label className="row small">
            <input type="checkbox" checked={reconciled} onChange={(e) => setReconciled(e.target.checked)} /> Reconciled: confirmed NOT published (needed to requeue after an unknown outcome)
          </label>
          <div className="btn-row">
            <button type="button" className="btn" disabled={act.busy || pub !== null || !reasonOk} onClick={() => act.run(() => platformsApi.requeue(w.work_order_id, { brand_id: brand || null, reason: reason.trim(), reconciled_not_published: reconciled }, newKey()), onChanged)} data-testid="work-order-requeue">
              Requeue
            </button>
            <button type="button" className="btn" disabled={act.busy || editor !== null || !reasonOk} onClick={() => act.run(() => platformsApi.cancel(w.work_order_id, { brand_id: brand || null, reason: reason.trim() }, newKey()), onChanged)} data-testid="work-order-cancel">
              Cancel
            </button>
          </div>
          <Block reason={pub} testId="work-order-publisher-block" />
          <Block reason={pub ? null : editor} testId="work-order-editor-block" />
        </>
      )}
      {act.error && <Notice tone="bad">{act.error}</Notice>}
      {act.result && <Notice tone="ok">Work order is now {humanize(act.result.state)}.</Notice>}
    </div>
  );
}

function WorkOrders({ brand, pub, editor }: { brand: string; pub: string | null; editor: string | null }) {
  const id = useId();
  const [n, setN] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  const [channel, setChannel] = useState("");
  const [sha, setSha] = useState("");
  const [post, setPost] = useState(EMPTY_POST);
  const channels = useChannels(brand);
  const platform = channels.state.data?.items.find((c) => c.channel_id === channel)?.platform;
  const create = useAction<PlatformWorkOrderView>();
  const load = useCallback(() => platformsApi.workOrders(brand), [brand]);
  const errors: string[] = [];
  if (!platform) errors.push("Choose a channel");
  if (!/^[0-9a-f]{64}$/.test(sha.trim())) errors.push("Checksum of the file: copy it from the Media Library");
  if (platform) errors.push(...postErrors(platform, post));
  return (
    <>
      <div className="grid grid-2">
        <ChannelSelect s={channels} value={channel} onChange={setChannel} testId="work-order-channel" />
        <div className="field">
          <label htmlFor={`${id}-s`}>Checksum of the approved file</label>
          <input id={`${id}-s`} className="input" value={sha} onChange={(e) => setSha(e.target.value)} data-testid="work-order-sha" />
        </div>
      </div>
      {platform ? <PostFields platform={platform} d={post} onChange={setPost} testId="work-order-post" /> : null}
      {errors.length > 0 && <ul className="muted small" data-testid="work-order-errors">{errors.map((e) => <li key={e}>{e}</li>)}</ul>}
      <div className="btn-row">
        <button
          type="button"
          className="btn btn-primary"
          disabled={create.busy || errors.length > 0 || editor !== null}
          data-testid="work-order-create"
          onClick={() => platform && create.run(() => platformsApi.createWorkOrder({ brand_id: brand || null, channel_id: channel, asset_sha256: sha.trim(), content: postContent(platform, post, sha), intent_id: null }, newKey()), () => setN((x) => x + 1))}
        >
          Prepare work order (held, never sent)
        </button>
      </div>
      <Block reason={editor} testId="work-order-create-block" />
      {create.error && <Notice tone="bad">{create.error}</Notice>}
      {create.result && <Notice tone="ok">Prepared {shortId(create.result.work_order_id)}: {humanize(create.result.state)}; sent {String(create.result.sent)}.</Notice>}
      <Load key={n} load={load} label="work orders">
        {(d, refresh) =>
          d.items.length === 0 ? (
            <EmptyState icon="platforms" title="No work orders" testId="work-orders-empty">
              A work order is a prepared, held publication for a human to perform manually.
            </EmptyState>
          ) : (
            <div className="stack">
              {d.items.map((w) => (
                <div key={w.work_order_id} className="card card-pad" style={{ boxShadow: "none" }} data-testid="work-order" data-state={w.state}>
                  <div className="row">
                    <strong className="grow">
                      {w.platform} · {w.channel_id} · <code>{shortId(w.work_order_id)}</code>
                    </strong>
                    <StatusBadge value={w.state} label={humanize(w.state)} />
                    <button type="button" className="btn btn-sm" aria-expanded={open === w.work_order_id} onClick={() => setOpen(open === w.work_order_id ? null : w.work_order_id)}>
                      {open === w.work_order_id ? "Hide" : "Details"}
                    </button>
                  </div>
                  {open === w.work_order_id && <WorkOrderDetail w={w} brand={brand} pub={pub} editor={editor} onChanged={refresh} />}
                </div>
              ))}
            </div>
          )
        }
      </Load>
    </>
  );
}

function ImportsAndNative({ brand, editor }: { brand: string; editor: string | null }) {
  const id = useId();
  const [n, setN] = useState(0);
  const [channel, setChannel] = useState("");
  const [kind, setKind] = useState<"analytics" | "feedback">("analytics");
  const [start, setStart] = useState(() => isoDay(Date.now() - 7 * 86_400_000));
  const [end, setEnd] = useState(() => isoDay(Date.now() - 86_400_000));
  const [figures, setFigures] = useState([EMPTY_FIGURE]);
  const [comments, setComments] = useState([EMPTY_COMMENT]);
  const channels = useChannels(brand);
  const create = useAction<Awaited<ReturnType<typeof platformsApi.createImport>>>();
  const load = useCallback(() => platformsApi.imports(brand), [brand]);
  const loadA = useCallback(() => Promise.all([platformsApi.nativeAnalytics("youtube", brand), platformsApi.nativeAnalytics("whatsapp", brand), platformsApi.nativeFeedback("youtube", brand), platformsApi.nativeFeedback("whatsapp", brand)]), [brand]);
  const said = kind === "analytics" ? figureRows(figures) : commentRows(comments);
  const errors = [...(channel ? [] : ["Choose a channel"]), ...(start && end && start <= end ? [] : ["Choose the first and the last day, in this order"]), ...said.errors];
  return (
    <>
      <Load load={loadA} label="native analytics and feedback">
        {(d) => (
          <ul className="small" data-testid="platform-native" style={{ margin: 0, paddingLeft: "1.1rem" }}>
            {d.map((v, i) => (
              <li key={i}>
                {v.platform} {"metrics" in v ? "analytics" : "feedback"}: coverage {v.coverage} — {v.reason}
                {"metrics" in v && v.metrics.length ? ` · ${v.metrics.map((m) => `${m.metric} ${m.value ?? "Unknown"}`).join(", ")}` : ""}
                {"items" in v && v.items.length ? ` · ${v.items.length} item(s)` : ""}
              </li>
            ))}
          </ul>
        )}
      </Load>
      <div className="grid grid-2">
        <ChannelSelect s={channels} value={channel} onChange={setChannel} testId="platform-import-channel" />
        <div className="field">
          <label htmlFor={`${id}-k`}>Kind</label>
          <select id={`${id}-k`} className="select" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)} data-testid="platform-import-kind">
            <option value="analytics">Figures</option>
            <option value="feedback">Comments</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-s`}>First day</label>
          <input id={`${id}-s`} type="date" className="input" value={start} onChange={(e) => setStart(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-e`}>Last day</label>
          <input id={`${id}-e`} type="date" className="input" value={end} onChange={(e) => setEnd(e.target.value)} />
        </div>
      </div>
      {kind === "analytics" ? <FigureLines rows={figures} onChange={setFigures} /> : <CommentLines rows={comments} onChange={setComments} />}
      {errors.length > 0 && <ul className="muted small">{errors.map((e) => <li key={e}>{e}</li>)}</ul>}
      <div className="btn-row">
        <button
          type="button"
          className="btn"
          disabled={create.busy || errors.length > 0 || editor !== null}
          onClick={() => create.run(() => platformsApi.createImport({ brand_id: brand || null, channel_id: channel, kind, period_start: start, period_end: end, rows: said.rows, synthetic: true }, newKey()), () => setN((x) => x + 1))}
          data-testid="platform-import-create"
        >
          Record test import
        </button>
      </div>
      <Block reason={editor} testId="platform-import-block" />
      {create.error && <Notice tone="bad">{create.error}</Notice>}
      {create.result && <Notice tone="ok">Recorded {create.result.row_count} row(s); {create.result.removed_pii} personal field(s) removed.</Notice>}
      <Load key={n} load={load} label="imports">
        {(d) =>
          d.items.length === 0 ? (
            <p className="muted small">No imports recorded.</p>
          ) : (
            <ul className="small" data-testid="platform-imports">
              {d.items.map((i) => (
                <li key={i.import_id}>
                  {i.platform} {i.kind} · {i.channel_id} · {i.row_count} row(s) · {formatUtc(i.period_start)}–{formatUtc(i.period_end)} by {i.recorded_by} · test
                </li>
              ))}
            </ul>
          )
        }
      </Load>
    </>
  );
}

function Connected() {
  const brands = useSandbox<BrandList>("connected-sandbox", sandboxApi.brands);
  const [chosen, setChosen] = useState("");
  const roles = useActorRoles("connected-sandbox");
  if (brands.state.status === "error" && brands.state.error) return <ConnectionError error={brands.state.error} onRetry={brands.retry} />;
  if (!brands.state.data) return <LoadingState label="Loading brands…" rows={1} />;
  const brand = chosen || brands.state.data.items[0]?.brand_id || "";
  const pub = roleBlock(roles, ROLE_REQUIREMENTS.platformPublisher);
  const editor = roleBlock(roles, ROLE_REQUIREMENTS.platformEditor);
  // Mission 42: only these two cards need no brand; every other request would just be refused.
  if (!brand)
    return (
      <div className="stack" data-testid="platform-ops">
        <ScopeRequired missing="brand" />
        <Card title="State of each platform" sub="What works and what is still missing." testId="platform-connectors-card">
          <Connectors />
        </Card>
        <Card title="Format limits" sub="The documented limits of each platform with their source. A check here sends nothing." testId="platform-format-card">
          <FormatTools />
        </Card>
      </div>
    );
  return (
    <div className="stack" data-testid="platform-ops" key={brand}>
      <BrandSelect id="platform-ops-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
      <Notice tone="info">
        <span data-testid="platform-practice-note">
          Channel settings, deliveries and entries on this page are practice of the platform: real publishing does not read them, and a receipt or an entry is stored as a test. The people of a client work with the real
          ones on their own pages: accounts under Brand &amp; account, posting times and limits in the Calendar, a delivery on the approved piece and under Publishing history, figures under Performance. Real comments
          cannot be entered yet: the permission to read them from YouTube is missing, or the owner&apos;s decision that a person may enter them.
        </span>
      </Notice>
      <Card title="Settings of each channel" sub="Settings of the practice deliveries on this page: name, time zone, deliveries a day. A change needs the publisher role and gets a new version." testId="platform-channels-card">
        <Channels brand={brand} block={pub} />
      </Card>
      {/* what an engineer or publisher needs now and then: not the first thing on the page (Mission 45) */}
      <details className="card fold">
        <summary>Technical state, format limits, manual delivery and figures entered by hand</summary>
        <div className="card-body stack">
          <Card title="State of each platform" sub="What works and what is still missing." testId="platform-connectors-card">
            <Connectors />
          </Card>
          <Card title="Ready to use?" sub="What is set up and what still blocks each platform. Publishing stays switched off." testId="platform-readiness-card">
            <Readiness brand={brand} />
          </Card>
          <Card title="Format limits" sub="The documented limits of each platform with their source. A check here sends nothing." testId="platform-format-card">
            <FormatTools />
          </Card>
          <Card title="Delivery by hand" sub="Practice: an order is prepared and a test receipt is recorded. Nothing is sent from here." testId="platform-work-orders-card">
            <WorkOrders brand={brand} pub={pub} editor={editor} />
          </Card>
          <Card title="Figures and comments entered by hand" sub="Practice: they are stored as test entries and are never shown as figures of the platform." testId="platform-imports-card">
            <ImportsAndNative brand={brand} editor={editor} />
          </Card>
        </div>
      </details>
    </div>
  );
}

export function PlatformsOps({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo") {
    return (
      <Notice tone="warn">
        <span data-testid="platform-ops-offline">
          Orders, receipts and imports are not part of the offline demonstration. {DISPATCH_BLOCKER}
        </span>
      </Notice>
    );
  }
  return <Connected />;
}

"use client";

/**
 * Final mission FM-6 (pass 2): platform connector operations on /platforms over fm-5's /sandbox/v1/platforms/*.
 * Connectors (with the exact blocker of every disabled platform and the website), readiness, channel health, channel
 * config (expected_version; vault reference names only), format limits + validation, YouTube quota check, work orders
 * (create, detail, manual receipt, requeue, cancel; dispatch shows its permanent 409 blocker), recorded imports, native
 * analytics/feedback views and YouTube OAuth start (exchange disabled). Nothing here sends or publishes anything.
 */
import { useCallback, useId, useState, type ReactNode } from "react";
import type {
  BrandList,
  PlatformChannelConfigView,
  PlatformOAuthStartView,
  PlatformWorkOrderView,
} from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { DISPATCH_BLOCKER, OAUTH_CALLBACK_BLOCKER, parseCredentialRefs, parseObject, parseQuotaOps, platformsApi } from "../../lib/platforms-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { TS_MS } from "../../lib/validators";
import { ConnectionError } from "../ConnectionError";
import { ScopeRequired } from "../ScopeRequired";
import { SyntheticLabel } from "../SyntheticLabel";
import { EmptyState, LoadingState, Notice, StatusBadge } from "../ui/primitives";
import { BrandSelect, errText, newKey, useActorRoles } from "../forms/shared";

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
  const oauth = useAction<PlatformOAuthStartView>();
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
          <button type="button" className="btn" disabled={oauth.busy || block !== null} onClick={() => oauth.run(() => platformsApi.oauthStart(c.channel_id, brand, newKey()))} data-testid="platform-oauth-start">
            Start YouTube OAuth (prepare only)
          </button>
        )}
      </div>
      <Block reason={block} testId="platform-config-block" />
      {act.error && <Notice tone="bad">{act.error}. A version conflict means someone else changed this channel: reload and retry.</Notice>}
      {act.result && (
        <div role="status" data-testid="platform-config-saved">
          <Notice tone="ok">Saved as version {act.result.version}.</Notice>
        </div>
      )}
      {oauth.error && <Notice tone="bad">{oauth.error}</Notice>}
      {oauth.result && (
        <Notice tone="warn">
          <span data-testid="platform-oauth-result">
            OAuth prepared (state {shortId(oauth.result.state_id)}, PKCE {oauth.result.code_challenge_method}, expires {formatUtc(oauth.result.expires_at)}). Client id reference{" "}
            <code>{oauth.result.client_id_ref}</code> resolved: {String(oauth.result.client_id_resolved)}; token stored: {String(oauth.result.token_stored)}. Authorization URL template:{" "}
            <code>{oauth.result.authorization_url_template}</code>. {OAUTH_CALLBACK_BLOCKER}
          </span>
        </Notice>
      )}
      {c.platform === "youtube" && !oauth.result && <p className="small muted">{OAUTH_CALLBACK_BLOCKER}</p>}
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
  const [platform, setPlatform] = useState("youtube");
  const [content, setContent] = useState('{"title": "Sample title", "description": "Sample description"}');
  const [ops, setOps] = useState("videos.insert 2026-12-22T09:00:00.000Z");
  const v = useAction<Awaited<ReturnType<typeof platformsApi.validate>>>();
  const qa = useAction<Awaited<ReturnType<typeof platformsApi.quota>>>();
  const parsed = parseObject(content, "Content");
  const parsedOps = parseQuotaOps(ops);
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
      <div className="grid grid-2">
        <div className="field">
          <label htmlFor={`${id}-p`}>Validate for platform</label>
          <select id={`${id}-p`} className="select" value={platform} onChange={(e) => setPlatform(e.target.value)} data-testid="platform-validate-platform">
            {["youtube", "whatsapp", "instagram", "facebook", "x", "telegram", "website"].map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-c`}>Content (JSON)</label>
          <textarea id={`${id}-c`} className="input" rows={2} value={content} onChange={(e) => setContent(e.target.value)} />
        </div>
      </div>
      {!parsed.ok && <p className="muted small">{parsed.error}</p>}
      <div className="btn-row">
        <button type="button" className="btn" disabled={v.busy || !parsed.ok} onClick={() => parsed.ok && v.run(() => platformsApi.validate(platform, parsed.value, newKey()))} data-testid="platform-validate">
          Validate format
        </button>
      </div>
      {v.error && <Notice tone="bad">{v.error} (disabled platforms answer PLATFORM_DISABLED; the website answers WEBSITE_SCOPE_PENDING)</Notice>}
      {v.result && (
        <Notice tone={v.result.verdict === "INVALID" ? "bad" : "ok"}>
          <span data-testid="platform-validate-result">
            {v.result.verdict}: {v.result.issues.length ? v.result.issues.map((i) => `${i.severity} ${i.field} ${i.code} — ${i.message}`).join("; ") : "no issues"}
          </span>
        </Notice>
      )}
      <div className="field">
        <label htmlFor={`${id}-q`}>YouTube quota check (one &quot;method UTC-timestamp&quot; per line)</label>
        <textarea id={`${id}-q`} className="input" rows={2} value={ops} onChange={(e) => setOps(e.target.value)} />
      </div>
      {!parsedOps.ok && <p className="muted small">{parsedOps.error}</p>}
      <div className="btn-row">
        <button type="button" className="btn" disabled={qa.busy || !parsedOps.ok} onClick={() => parsedOps.ok && qa.run(() => platformsApi.quota(parsedOps.value, newKey()))} data-testid="platform-quota">
          Check quota
        </button>
      </div>
      {qa.error && <Notice tone="bad">{qa.error}</Notice>}
      {qa.result && (
        <Notice tone={qa.result.ok ? "ok" : "warn"}>
          {qa.result.code} ({qa.result.quota_source}): {qa.result.days.map((d) => `${d.day} ${d.units} units, ${d.uploads} upload(s) ${d.fits ? "fits" : "exceeds"}`).join("; ")}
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
  const [observedAt, setObservedAt] = useState(new Date().toISOString().replace(/\.\d{3}Z$/, ".000Z"));
  const [url, setUrl] = useState("");
  const [failure, setFailure] = useState("TIMEOUT");
  const act = useAction<PlatformWorkOrderView>();
  const reasonOk = reason.trim().length >= 3;
  const tsOk = TS_MS.test(observedAt);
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
              {r.placement_url ? ` · ${r.placement_url}` : ""} · synthetic
            </li>
          ))}
        </ul>
      )}
      <div className="btn-row">
        <button type="button" className="btn" disabled data-testid="work-order-dispatch" aria-describedby={`${id}-d`}>
          Dispatch
        </button>
      </div>
      <p id={`${id}-d`} className="small muted" data-testid="work-order-dispatch-blocker">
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
              <label htmlFor={`${id}-o`}>Observed at (UTC)</label>
              <input id={`${id}-o`} className="input" value={observedAt} onChange={(e) => setObservedAt(e.target.value)} />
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
                        observed_at: observedAt,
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
              Record synthetic receipt
            </button>
          </div>
          {!tsOk && <p className="small muted">Observed at: UTC timestamp like 2026-12-22T09:00:00.000Z.</p>}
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
  const [content, setContent] = useState('{"text": "Sample message (synthetic)"}');
  const create = useAction<PlatformWorkOrderView>();
  const load = useCallback(() => platformsApi.workOrders(brand), [brand]);
  const parsed = parseObject(content, "Content");
  const errors: string[] = [];
  if (!channel.trim()) errors.push("Channel id is required");
  if (!/^[0-9a-f]{64}$/.test(sha.trim())) errors.push("Asset sha256: 64 lowercase hex characters (from the Media Library)");
  if (!parsed.ok) errors.push(parsed.error);
  return (
    <>
      <div className="grid grid-2">
        <div className="field">
          <label htmlFor={`${id}-c`}>Channel id</label>
          <input id={`${id}-c`} className="input" value={channel} onChange={(e) => setChannel(e.target.value)} data-testid="work-order-channel" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-s`}>Approved asset sha256</label>
          <input id={`${id}-s`} className="input" value={sha} onChange={(e) => setSha(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-j`}>Content (JSON)</label>
          <textarea id={`${id}-j`} className="input" rows={2} value={content} onChange={(e) => setContent(e.target.value)} />
        </div>
      </div>
      {errors.length > 0 && <ul className="muted small" data-testid="work-order-errors">{errors.map((e) => <li key={e}>{e}</li>)}</ul>}
      <div className="btn-row">
        <button
          type="button"
          className="btn btn-primary"
          disabled={create.busy || errors.length > 0 || editor !== null}
          data-testid="work-order-create"
          onClick={() => parsed.ok && create.run(() => platformsApi.createWorkOrder({ brand_id: brand || null, channel_id: channel.trim(), asset_sha256: sha.trim(), content: parsed.value, intent_id: null }, newKey()), () => setN((x) => x + 1))}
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
  const [start, setStart] = useState("2026-12-01T00:00:00.000Z");
  const [end, setEnd] = useState("2026-12-08T00:00:00.000Z");
  const [rows, setRows] = useState('[{"metric": "views", "value": 10}]');
  const create = useAction<Awaited<ReturnType<typeof platformsApi.createImport>>>();
  const load = useCallback(() => platformsApi.imports(brand), [brand]);
  const loadA = useCallback(() => Promise.all([platformsApi.nativeAnalytics("youtube", brand), platformsApi.nativeAnalytics("whatsapp", brand), platformsApi.nativeFeedback("youtube", brand), platformsApi.nativeFeedback("whatsapp", brand)]), [brand]);
  let parsedRows: Record<string, unknown>[] | null = null;
  try {
    const v: unknown = JSON.parse(rows);
    if (Array.isArray(v) && v.every((x) => x && typeof x === "object" && !Array.isArray(x))) parsedRows = v as Record<string, unknown>[];
  } catch {
    parsedRows = null;
  }
  const errors: string[] = [];
  if (!channel.trim()) errors.push("Channel id is required");
  if (!TS_MS.test(start) || !TS_MS.test(end)) errors.push("Period: UTC timestamps with milliseconds");
  else if (Date.parse(end) <= Date.parse(start)) errors.push("Period end must be after period start");
  if (!parsedRows) errors.push("Rows: a JSON array of objects");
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
        <div className="field">
          <label htmlFor={`${id}-c`}>Channel id</label>
          <input id={`${id}-c`} className="input" value={channel} onChange={(e) => setChannel(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-k`}>Kind</label>
          <select id={`${id}-k`} className="select" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
            <option value="analytics">analytics</option>
            <option value="feedback">feedback</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-s`}>Period start (UTC)</label>
          <input id={`${id}-s`} className="input" value={start} onChange={(e) => setStart(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-e`}>Period end (UTC)</label>
          <input id={`${id}-e`} className="input" value={end} onChange={(e) => setEnd(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-r`}>Rows (JSON array; personal data is removed by the backend)</label>
          <textarea id={`${id}-r`} className="input" rows={2} value={rows} onChange={(e) => setRows(e.target.value)} />
        </div>
      </div>
      {errors.length > 0 && <ul className="muted small">{errors.map((e) => <li key={e}>{e}</li>)}</ul>}
      <div className="btn-row">
        <button
          type="button"
          className="btn"
          disabled={create.busy || errors.length > 0 || editor !== null}
          onClick={() => parsedRows && create.run(() => platformsApi.createImport({ brand_id: brand || null, channel_id: channel.trim(), kind, period_start: start, period_end: end, rows: parsedRows!, synthetic: true }, newKey()), () => setN((x) => x + 1))}
          data-testid="platform-import-create"
        >
          Record synthetic import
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
                  {i.platform} {i.kind} · {i.channel_id} · {i.row_count} row(s) · {formatUtc(i.period_start)}–{formatUtc(i.period_end)} by {i.recorded_by} · synthetic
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
        <Card title="Connectors" sub="Every platform with its state and the exact blocker; disabled platforms and the website provably deny." testId="platform-connectors-card">
          <Connectors />
        </Card>
        <Card title="Format limits, validation & quota" sub="Documented limits with sources; validation and quota checks are local and send nothing." testId="platform-format-card">
          <FormatTools />
        </Card>
      </div>
    );
  return (
    <div className="stack" data-testid="platform-ops" key={brand}>
      <BrandSelect id="platform-ops-brand" brands={brands.state.data.items} value={brand} onChange={setChosen} />
      <Card title="Connectors" sub="Every platform with its state and the exact blocker; disabled platforms and the website provably deny." testId="platform-connectors-card">
        <Connectors />
      </Card>
      <Card title="Readiness & channel health" sub="What is configured and what still blocks each platform. Live publishing stays OFF." testId="platform-readiness-card">
        <Readiness brand={brand} />
      </Card>
      <Card title="Channel configuration" sub="Human publisher only; optimistic concurrency (expected_version); credentials are vault reference names, never values." testId="platform-channels-card">
        <Channels brand={brand} block={pub} />
      </Card>
      <Card title="Format limits, validation & quota" sub="Documented limits with sources; validation and quota checks are local and send nothing." testId="platform-format-card">
        <FormatTools />
      </Card>
      <Card title="Publishing work orders" sub="Prepared and held; a human publishes manually and records a synthetic receipt. Dispatch is always refused." testId="platform-work-orders-card">
        <WorkOrders brand={brand} pub={pub} editor={editor} />
      </Card>
      <Card title="Native analytics, feedback & imports" sub="Native sources are disabled; recorded imports are synthetic and never presented as platform data." testId="platform-imports-card">
        <ImportsAndNative brand={brand} editor={editor} />
      </Card>
    </div>
  );
}

export function PlatformsOps({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo") {
    return (
      <Notice tone="warn">
        <span data-testid="platform-ops-offline">
          Connector operations (configuration, work orders, receipts, imports, OAuth preparation) need the local backend; Offline Demo Mode shows none. {DISPATCH_BLOCKER}
        </span>
      </Notice>
    );
  }
  return <Connected />;
}

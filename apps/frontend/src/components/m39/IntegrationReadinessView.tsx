"use client";

/**
 * /platform/readiness: Super Admin integration and infrastructure readiness (Mission 39 lane G; sandbox, pre-T00).
 * - Providers  GET /providers (OpenAI, HeyGen, ElevenLabs as registered in the single provider gateway: enabled,
 *              configured, decision, circuit, real calls) · GET /creative/video/presenter/readiness (HeyGen blockers)
 * - YouTube    GET /youtube/readiness (presence-only: NOT READY reasons by name, never values) · GET /youtube/quota
 * - Infrastructure  GET /system/health · GET /media/workers · GET /watchdog/state (optional)
 * Every section loads on its own; a 403 is "not permitted", an absent route is "not available" with the contract it
 * needs. READY_FOR_SANDBOX means configuration is present; it never authorizes a live call. Live/paid stay OFF.
 */
import { useCallback } from "react";
import type { ElevenLabsReadiness, HealthResponse, MediaWorkersOut, PresenterReadiness, ProviderHealthItem, ProviderHealthList } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { healthApi } from "../../lib/health-client";
import { optionalGet } from "../../lib/optional";
import { providersApi } from "../../lib/providers-client";
import { youtubeApi } from "../../lib/publishing-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { formatInt, formatUtc, humanize } from "../../lib/format";
import { NOT_REPORTED, reported } from "../../lib/reported";
import { useSandbox } from "../../lib/use-sandbox";
import { Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { WATCHDOG_MEANS } from "../../lib/watchdog-words";
import { SectionState } from "../ui/resource";
import { whatsappApi, type WaReadiness } from "../../lib/whatsapp-client";
import { ConnectedOnly } from "../m37/common";
import { PlatformTabs } from "../m37/PlatformOverviewView";

function avail<T>(p: Promise<T>) {
  return p.then((data) => ({ available: true as const, data }));
}

function Header() {
  return (
    <PageHeader
      eyebrow="Platform"
      title="Integration readiness"
      subtitle="What is set up and what is still missing for AI services, YouTube, WhatsApp and the servers. Ready means that everything is set up; it does not start anything paid and publishes nothing."
      actions={<PlatformTabs current="/platform/readiness" />}
    />
  );
}

export function IntegrationReadinessView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="Integration readiness" />
      </>
    );
  return (
    <>
      <Header />
      <div className="notice warn mt-1" data-testid="ir-safety">
        <div>
          <span className="badge badge-hold">Live publishing OFF</span> <span className="badge badge-hold">Paid execution OFF</span> <span className="badge badge-hold">Publishing stopped</span>
          <span className="small"> Credentials are checked by name only; no value is ever shown.</span>
        </div>
      </div>
      <div className="grid grid-2 mt-2">
        <Providers mode={mode} />
        <YouTube mode={mode} />
        <WhatsApp mode={mode} />
        <Infrastructure mode={mode} />
      </div>
    </>
  );
}

/** One provider's readiness row from the gateway report (absent = not registered = not reported). */
export function providerVerdict(p: ProviderHealthItem | undefined, realExecution: string | null): { ready: boolean; reasons: string[] } {
  if (!p) return { ready: false, reasons: ["not registered in the provider gateway (not reported)"] };
  const reasons: string[] = [];
  if (p.kind !== "real") reasons.push(`kind ${p.kind}: no real adapter`);
  if (!p.enabled) reasons.push("adapter disabled");
  if (!p.configured) reasons.push("credential or route not configured");
  if (p.decision && !/^(APPROVED|ACTIVE|ENABLED)/.test(p.decision)) reasons.push(`registry decision ${p.decision}`);
  if (p.circuit_state !== "CLOSED") reasons.push(`circuit ${p.circuit_state}`);
  if (p.approved_cap_microcredits <= 0) reasons.push("no approved spending cap (0)");
  if (realExecution !== "ENABLED") reasons.push(`real execution ${realExecution ?? NOT_REPORTED}`);
  return { ready: reasons.length === 0, reasons };
}

const PROVIDERS = [
  { id: "openai", label: "OpenAI (script, copy, images)" },
  { id: "heygen", label: "HeyGen (presenter video)" },
  { id: "elevenlabs", label: "ElevenLabs (narration EN/HI)" },
] as const;

/** GET /sandbox/v1/providers/elevenlabs/readiness (local files only; zero network). Unavailable if the route is absent. */
function ElevenLabs({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => optionalGet<ElevenLabsReadiness>("providers/elevenlabs/readiness", "ElevenLabs readiness"), []);
  const el = useSandbox(mode, load);
  return (
    <div className="stack" data-testid="ir-elevenlabs">
      <h3>ElevenLabs narration</h3>
      <SectionState state={el.state} retry={el.retry} what="ElevenLabs readiness" contract="GET /sandbox/v1/providers/elevenlabs/readiness" testId="ir-el-state">
        {(r: ElevenLabsReadiness) => (
          <div className="stack" data-testid="ir-el" data-ready={String(r.ready === true)}>
            <div className="row" style={{ justifyContent: "space-between" }}>
              <span className="small">
                Real execution <strong>{r.real_execution}</strong> · network calls {r.network_calls ?? NOT_REPORTED} · model <code>{reported(r.model_id)}</code> · checked {formatUtc(r.checked_at)}
              </span>
              {r.ready === true ? <span className="badge badge-ok">READY</span> : <span className="badge badge-hold">NOT READY</span>}
            </div>
            <p className="small" data-testid="ir-el-voices">
              Voices:{" "}
              {Object.keys(r.voices ?? {}).length
                ? Object.entries(r.voices)
                    .map(([lang, id]) => `${lang.toUpperCase()} ${id}`)
                    .join(" · ")
                : NOT_REPORTED}
            </p>
            <div className="table-wrap">
            <table className="table small" data-testid="ir-el-checks">
              <caption className="sr-only">ElevenLabs readiness checks</caption>
              <thead>
                <tr>
                  <th scope="col">Check</th>
                  <th scope="col">Status</th>
                  <th scope="col">Detail</th>
                </tr>
              </thead>
              <tbody>
                {r.checks.map((c) => (
                  <tr key={c.check} data-testid="ir-el-check" data-status={c.status}>
                    <td>{c.check}</td>
                    <td>
                      <span className={`badge ${c.status === "PASS" ? "badge-ok" : c.status === "FAIL" ? "badge-bad" : "badge-neutral"}`}>{c.status}</span>
                      {c.code ? (
                        <>
                          {" "}
                          <code>{c.code}</code>
                        </>
                      ) : null}
                    </td>
                    <td>{c.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
            {r.missing.length ? (
              <ul className="small" data-testid="ir-el-missing">
                {r.missing.map((m) => (
                  <li key={m}>
                    <code>{m}</code>
                  </li>
                ))}
              </ul>
            ) : null}
            {r.next_actions.length ? (
              <ol className="small" data-testid="ir-el-next">
                {[...r.next_actions]
                  .sort((a, b) => a.order - b.order)
                  .map((n) => (
                    <li key={`${n.order}-${n.action}`}>
                      <strong>{n.who}</strong>: {n.action}
                    </li>
                  ))}
              </ol>
            ) : null}
            <p className="small muted">Activation records (purchase, rate, named approval) are checked only by the operator CLI with the database (./dev.sh elevenlabs readiness --db).</p>
          </div>
        )}
      </SectionState>
    </div>
  );
}

function Providers({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => providersApi.health(), []);
  const prov = useSandbox(mode, load);
  const loadP = useCallback(() => optionalGet<PresenterReadiness>("creative/video/presenter/readiness", "presenter readiness"), []);
  const pres = useSandbox(mode, loadP);
  return (
    <section className="card" aria-labelledby="ir-prov-h" data-testid="ir-providers">
      <div className="card-head">
        <h2 id="ir-prov-h">AI providers</h2>
      </div>
      <div className="card-body stack">
        <SectionState state={prov.state} retry={prov.retry} what="Provider readiness" contract="GET /sandbox/v1/providers" testId="ir-prov-state">
          {(d: ProviderHealthList) => (
            <>
              <p className="small" data-testid="ir-real-execution">
                Real execution: <strong>{d.real_execution}</strong> · checked {formatUtc(d.checked_at)}
              </p>
              <ul className="list">
                {PROVIDERS.map(({ id, label }) => {
                  const item = d.items.find((x) => x.provider_id === id);
                  const v = providerVerdict(item, d.real_execution);
                  return (
                    <li key={id} className="list-row stack" style={{ alignItems: "stretch" }} data-testid="ir-provider" data-provider={id} data-ready={String(v.ready)}>
                      <div className="row" style={{ justifyContent: "space-between" }}>
                        <strong>{label}</strong>
                        {v.ready ? <span className="badge badge-ok">READY</span> : <span className="badge badge-hold">NOT READY</span>}
                      </div>
                      {item ? (
                        <span className="small muted">
                          {item.kind} · {item.enabled ? "enabled" : "disabled"} · {item.configured ? "configured" : "not configured"} · decision {reported(item.decision)} · real calls{" "}
                          {formatInt(item.real_calls_total)} · last error {reported(item.last_error_kind)}
                        </span>
                      ) : null}
                      {!v.ready ? (
                        <ul className="small" data-testid="ir-provider-reasons">
                          {v.reasons.map((r) => (
                            <li key={r}>{r}</li>
                          ))}
                        </ul>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            </>
          )}
        </SectionState>
        <ElevenLabs mode={mode} />
        <h3>HeyGen presenter</h3>
        <SectionState state={pres.state} retry={pres.retry} what="Presenter readiness" contract="GET /sandbox/v1/creative/video/presenter/readiness" testId="ir-presenter-state">
          {(p: PresenterReadiness) => (
            <dl className="kv" data-testid="ir-presenter">
              <dt>Real execution</dt>
              <dd>{p.real_execution_enabled ? "enabled" : "disabled"}</dd>
              <dt>Registry decision</dt>
              <dd>{reported(p.heygen_registry_decision)}</dd>
              <dt>Rate configured</dt>
              <dd>{p.heygen_rate_configured ? "yes" : "no"}</dd>
              <dt>Consent registry</dt>
              <dd>
                {humanize(p.consent_registry)} · {p.consents.length} consent(s)
              </dd>
              <dt>Publication</dt>
              <dd>
                <span className="badge badge-hold">{p.publish}</span>
              </dd>
              <dt>Blockers</dt>
              <dd data-testid="ir-presenter-blockers">{p.blockers.length ? p.blockers.join(", ") : "none reported"}</dd>
            </dl>
          )}
        </SectionState>
      </div>
    </section>
  );
}

/** GET /sandbox/v1/whatsapp/readiness (EXPERIMENTAL; manual admin work order is the default path). */
function WhatsApp({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => whatsappApi.readiness(), []);
  const wa = useSandbox(mode, load);
  return (
    <section className="card" aria-labelledby="ir-wa-h" data-testid="ir-whatsapp">
      <div className="card-head">
        <h2 id="ir-wa-h">WhatsApp connection (experimental)</h2>
        <span className="badge badge-warn">EXPERIMENTAL · PROPOSED</span>
      </div>
      <div className="card-body stack">
        <SectionState state={wa.state} retry={wa.retry} what="WhatsApp readiness" contract="GET /sandbox/v1/whatsapp/readiness" testId="ir-wa-state">
          {(r: WaReadiness) => (
            <dl className="kv" data-testid="ir-wa" data-status={r.status}>
              <dt>Status</dt>
              <dd>
                <span className="badge badge-hold">{humanize(r.status)}</span>
              </dd>
              <dt>Default path</dt>
              <dd>{r.default_path ?? NOT_REPORTED}</dd>
              <dt>Experimental engines</dt>
              <dd>
                {r.experimental_allowed === true ? "allowed with test accounts" : r.experimental_allowed === false ? "hard-disabled" : NOT_REPORTED} · <code>{reported(r.experimental_reason)}</code>
              </dd>
              <dt>Transport</dt>
              <dd>{reported(r.transport)}</dd>
              <dt>Gateway secret</dt>
              <dd data-testid="ir-wa-credentials">{r.credentials ? Object.entries(r.credentials).map(([k, v]) => `${k}: ${v}`).join(" · ") || "none" : NOT_REPORTED}</dd>
              <dt>Engine sends</dt>
              <dd>{reported(r.engine_real_sends)}</dd>
            </dl>
          )}
        </SectionState>
      </div>
    </section>
  );
}

function YouTube({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => avail(youtubeApi.readiness()), []);
  const r = useSandbox(mode, load);
  const loadQ = useCallback(() => avail(youtubeApi.quota()), []);
  const q = useSandbox(mode, loadQ);
  return (
    <section className="card" aria-labelledby="ir-yt-h" data-testid="ir-youtube">
      <div className="card-head">
        <h2 id="ir-yt-h">YouTube</h2>
      </div>
      <div className="card-body stack">
        <SectionState state={r.state} retry={r.retry} what="YouTube readiness" contract="GET /sandbox/v1/youtube/readiness" testId="ir-yt-state">
          {(d) => (
            <>
              <p data-testid="ir-yt-status" data-status={d.status}>
                {d.status === "READY_FOR_SANDBOX" ? <span className="badge badge-ok">READY FOR TESTS</span> : <span className="badge badge-hold">NOT READY</span>}{" "}
                <span className="small muted">transport {d.transport} · real transport flag {d.real_transport_flag ? "set" : "not set"} · real transport usable: no</span>
              </p>
              {d.reasons.length ? (
                <ul className="small" data-testid="ir-yt-reasons">
                  {d.reasons.map((x) => (
                    <li key={x.code}>
                      <code>{x.code}</code> — {x.detail}
                    </li>
                  ))}
                </ul>
              ) : null}
              <dl className="kv">
                <dt>Google project</dt>
                <dd>{d.project_id_configured ? <code>{d.project_id}</code> : "not configured"}</dd>
                <dt>Credentials (presence only)</dt>
                <dd data-testid="ir-yt-credentials">
                  {Object.entries((d.credentials ?? {}) as Record<string, unknown>)
                    .map(([k, v]) => `${k}: ${v === "present" ? "present" : v === "absent" ? "absent" : NOT_REPORTED}`)
                    .join(" · ") || NOT_REPORTED}
                </dd>
                <dt>Redirect URIs</dt>
                <dd data-testid="ir-yt-redirects">{d.redirect_uris.length ? d.redirect_uris.join(", ") : "none allowlisted"}</dd>
                <dt>Quota (configured)</dt>
                <dd>
                  {formatInt(d.quota.daily_units)} units/day · {formatInt(d.quota.daily_uploads)} uploads/day ({humanize(d.quota.source)})
                </dd>
              </dl>
              <div>
                <div className="field-label">Owner actions pending</div>
                <ul className="small" data-testid="ir-yt-owner">
                  {d.owner_actions_pending.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
              </div>
            </>
          )}
        </SectionState>
        <SectionState state={q.state} retry={q.retry} what="YouTube quota" contract="GET /sandbox/v1/youtube/quota" testId="ir-yt-quota-state">
          {(d) => (
            <p className="small" data-testid="ir-yt-quota">
              Project usage on {d.day}:{" "}
              {Object.entries(d.project_usage as Record<string, unknown>)
                .map(([k, v]) => `${humanize(k)} ${typeof v === "number" ? formatInt(v) : NOT_REPORTED}`)
                .join(" · ") || NOT_REPORTED}{" "}
              of {formatInt(d.daily_units)} units / {formatInt(d.daily_uploads)} uploads ({humanize(d.source)}; source accessed {d.accessed}).
            </p>
          )}
        </SectionState>
      </div>
    </section>
  );
}

const HEARTBEAT: Record<string, string> = { ok: "Answers", "sandbox-in-api": "No worker of its own: the application server does the work" };

function Infrastructure({ mode }: { mode: ApiMode }) {
  const loadH = useCallback(() => avail(sandboxApi.systemHealth()), []);
  const h = useSandbox(mode, loadH);
  const loadW = useCallback(() => optionalGet<MediaWorkersOut>("media/workers", "media worker status"), []);
  const w = useSandbox(mode, loadW);
  const loadD = useCallback(() => healthApi.watchdog(), []);
  const d = useSandbox(mode, loadD);
  return (
    <section className="card" aria-labelledby="ir-inf-h" data-testid="ir-infra">
      <div className="card-head">
        <h2 id="ir-inf-h">Infrastructure</h2>
      </div>
      <div className="card-body stack">
        <SectionState state={h.state} retry={h.retry} what="System health" contract="GET /sandbox/v1/system/health" testId="ir-health-state">
          {(x: HealthResponse) => (
            <dl className="kv" data-testid="ir-health">
              <dt>Status</dt>
              <dd>
                <StatusBadge value={x.status} />
              </dd>
              <dt>Database · work queue · file store</dt>
              <dd>
                {x.database ?? NOT_REPORTED} · {x.temporal ?? NOT_REPORTED} · {x.objectstore ?? NOT_REPORTED}
              </dd>
              <dt>Worker heartbeat</dt>
              <dd>{x.worker_heartbeat ? (HEARTBEAT[x.worker_heartbeat] ?? x.worker_heartbeat) : NOT_REPORTED}</dd>
              <dt>Watchdog last seen</dt>
              <dd>{x.watchdog_last_seen ? formatUtc(x.watchdog_last_seen) : NOT_REPORTED}</dd>
              <dt>Production · live · paid</dt>
              <dd>
                {x.production} · {x.live_publishing ? "ON" : "OFF"} · {x.paid_usage ? "ON" : "OFF"}
              </dd>
            </dl>
          )}
        </SectionState>
        <SectionState state={w.state} retry={w.retry} what="Workers" contract="GET /sandbox/v1/media/workers" testId="ir-workers-state">
          {(x) => (
            <div className="small" data-testid="ir-workers">
              {x.dispatch === "queue" ? "Workers of their own do the work." : "The application server does the work itself."} General worker: {x.core_pollers === null ? NOT_REPORTED : `${x.core_pollers} running`}. Media worker:{" "}
              {x.media_pollers === null ? NOT_REPORTED : `${x.media_pollers} running`}.
              <details data-technical>
                <summary>Technical details</summary>
                Way of working <code>{x.dispatch}</code>, queues <code>{x.core_queue}</code> and <code>{x.media_queue}</code>. {x.note}
              </details>
            </div>
          )}
        </SectionState>
        <SectionState state={d.state} retry={d.retry} what="Watchdog" contract="GET /sandbox/v1/watchdog/state" testId="ir-watchdog-state">
          {(x) => (
            <p className="small" data-testid="ir-watchdog">
              Watchdog <StatusBadge value={x.status === "OK" ? "ok" : "degraded"} label={x.status} /> · {x.open_incidents ? x.open_incidents.length : NOT_REPORTED} open incident(s). {x.reason}{x.open_incidents?.length ? ` ${WATCHDOG_MEANS}` : ""}
            </p>
          )}
        </SectionState>
        <Notice tone="info">Security and audit monitoring: each client&apos;s audit history is in its workspace (Audit history tab); administrator sessions and login denials are under Tenant administration.</Notice>
      </div>
    </section>
  );
}

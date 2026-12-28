"use client";

/**
 * Mission 43 (beyond RC4): a client asks for a piece of content and follows what became of it.
 *
 * Any person of the client except a read-only viewer can ask. A publisher or brand editor accepts (this starts one
 * ordinary production run or one run of an automation, with every existing check and the independent approval) or declines with a reason. The status
 * shown for an accepted request is the status of its content item. A Super Admin reads all requests and answers none.
 */
import Link from "next/link";
import { useCallback, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { LifecycleBadge } from "../m44/LifecycleBadge";
import { contentHref, isProducing } from "../../lib/content-client";
import {
  REQUEST_ERROR_TEXT,
  REQUEST_FORMATS,
  REQUEST_LANGUAGES,
  REQUEST_STATES,
  REQUEST_STATE_LABEL,
  contentRequestsApi,
  languageLabel,
  type ClientContentRequest,
  type ClientContentRequestIn,
  type ClientContentRequestList,
  type RequestState,
} from "../../lib/content-requests-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { automationsApi, intentKey, registerErrorText } from "../../lib/multiclient-client";
import { SandboxApiError } from "../../lib/sandbox-client";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ConnectedOnly, Pager, ReasonDialog, ScopeBar, useAction, useWorkspaceScope, type WorkspaceScope } from "../m37/common";
import { SectionGate } from "../m41/common";
import { RealRun } from "../m45/RealRun";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Icon } from "../ui/Icon";
import { EmptyState, PageHeader } from "../ui/primitives";
import { LifecycleStrip } from "./Lifecycle";
import "../m45/content-board.css";

registerErrorText(REQUEST_ERROR_TEXT);
const LIMIT = 20;
const STATE_BADGE: Record<RequestState, string> = { SUBMITTED: "badge-warn", ACCEPTED: "badge-info", DECLINED: "badge-bad", CANCELLED: "badge-neutral" };

function Header() {
  return (
    <PageHeader
      eyebrow="Content"
      title="Content requests"
      subtitle="Ask for a piece of content and see what became of it. Accepting a request starts its production; the finished content still needs an independent approval, and nothing is published from here."
      actions={
        <Link className="btn" href="/content">
          <Icon name="inbox" size={15} /> All content
        </Link>
      }
    />
  );
}

export function ContentRequestsView({ mode }: { mode: ApiMode }) {
  if (mode !== "connected-sandbox")
    return (
      <>
        <Header />
        <ConnectedOnly what="Content requests" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const [everyClient, setEveryClient] = useState(true);
  const [state, setState] = useState<RequestState | "">("");
  const [offset, setOffset] = useState(0);
  // Until the memberships are known, no request goes out: it could name the wrong client.
  const tenant = scope.admin && !everyClient ? scope.tenantParam : null;
  const load = useCallback(() => contentRequestsApi.list({ tenant_id: tenant, state: state || undefined, limit: LIMIT, offset }), [tenant, state, offset]);
  const list = useSandbox<ClientContentRequestList>(scope.ctx.state.status === "loading" ? "offline-demo" : mode, load);
  const counts = new Map((list.state.data?.state_counts ?? []).map((c) => [c.state, c.count]));
  return (
    <div className="stack" data-testid="content-requests">
      <Header />
      {scope.admin ? (
        <section className="card" aria-label="Client">
          <div className="card-body stack">
            <label className="row small" style={{ gap: "0.5rem" }}>
              <input type="checkbox" checked={everyClient} onChange={(e) => (setOffset(0), setEveryClient(e.target.checked))} data-testid="requests-every-client" /> Show the requests of every client
            </label>
            {everyClient ? null : <ScopeBar scope={scope} testId="requests-scope" />}
            <p className="small muted" style={{ margin: 0 }}>
              You read requests here. Only the client&apos;s own team answers them. Each read is recorded in the audit trail.
            </p>
          </div>
        </section>
      ) : null}
      {list.state.data?.can_submit ? <RequestForm scope={scope} onSent={() => (setState(""), setOffset(0), list.refresh())} /> : null}
      <section className="card" aria-labelledby="requests-h">
        <div className="card-head">
          <h2 id="requests-h">Requests</h2>
        </div>
        <div className="chip-row" role="group" aria-label="Request state" style={{ padding: "0.75rem 1.25rem" }}>
          {(["", ...REQUEST_STATES] as const).map((s) => (
            <button key={s || "all"} type="button" className={`btn btn-sm ${state === s ? "btn-primary" : ""}`} aria-pressed={state === s} data-testid={`requests-state-${s || "all"}`} onClick={() => (setOffset(0), setState(s))}>
              {s ? REQUEST_STATE_LABEL[s] : "All"}
              {s && counts.has(s) ? <span className="tab-count"> {counts.get(s)}</span> : null}
            </button>
          ))}
        </div>
        <SectionGate state={list.state} retry={list.retry} what="Content requests" testId="requests-list-state">
          {(d) =>
            d.items.length === 0 ? (
              <EmptyState title={state ? "No request in this state" : "No content requests yet"} testId="requests-empty">
                {state ? "Choose another state, or show all requests." : d.can_submit ? "Fill in the form above to ask for the first one." : "Requests appear here when the client's team asks for content."}
              </EmptyState>
            ) : (
              <>
                <ul className="stack" style={{ listStyle: "none", margin: 0, padding: "0 1.25rem 1rem" }} data-testid="requests-list">
                  {d.items.map((r) => (
                    <Row key={r.request_id} r={r} admin={scope.admin} automations={d.can_accept_with_automation} onChanged={list.refresh} onFollow={list.poll} />
                  ))}
                </ul>
                <div style={{ padding: "0.75rem 1.25rem" }}>
                  <Pager total={d.total} limit={d.limit} offset={d.offset} onChange={setOffset} testId="requests-pager" />
                </div>
              </>
            )
          }
        </SectionGate>
      </section>
    </div>
  );
}

function RequestForm({ scope, onSent }: { scope: WorkspaceScope; onSent: () => void }) {
  const ids = { topic: useId(), format: useId(), language: useId(), details: useId(), by: useId(), brand: useId() };
  const [topic, setTopic] = useState("");
  const [details, setDetails] = useState("");
  const [format, setFormat] = useState<ClientContentRequestIn["format"]>("shorts");
  const [language, setLanguage] = useState("en");
  const [by, setBy] = useState("");
  const a = useAction();
  const sent = useRef<{ body: string; key: string } | null>(null);
  const today = new Date().toISOString().slice(0, 10);
  const ready = topic.trim().length >= 3 && !!scope.brandId && !a.busy;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready) return;
    const body: ClientContentRequestIn = { brand_id: scope.brandId, topic: topic.trim(), details: details.trim() || null, format, language, wanted_by: by || null };
    const same = JSON.stringify(body);
    if (sent.current?.body !== same) sent.current = { body: same, key: intentKey("content-request") };
    const key = sent.current.key;
    const ok = await a.run(async () => {
      await contentRequestsApi.submit(body, key);
      return "The request was sent. A publisher or brand editor of your team answers it.";
    });
    if (!ok) return;
    sent.current = null;
    setTopic("");
    setDetails("");
    setBy("");
    onSent();
  };
  return (
    <section className="card" aria-labelledby={`${ids.topic}-h`}>
      <div className="card-head">
        <h2 id={`${ids.topic}-h`}>Ask for content</h2>
      </div>
      <form className="card-body stack" onSubmit={submit} data-testid="request-form">
        <div className="form-grid">
          <div className="field span-2">
            <label htmlFor={ids.topic}>Topic</label>
            <input id={ids.topic} className="input" required minLength={3} maxLength={200} value={topic} onChange={(e) => setTopic(e.target.value)} data-testid="request-topic" placeholder="What should the content be about?" />
          </div>
          <div className="field">
            <label htmlFor={ids.format}>Format</label>
            <select id={ids.format} className="select" value={format} onChange={(e) => setFormat(e.target.value as ClientContentRequestIn["format"])} data-testid="request-format">
              {REQUEST_FORMATS.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.language}>Language</label>
            <select id={ids.language} className="select" value={language} onChange={(e) => setLanguage(e.target.value)} data-testid="request-language">
              {REQUEST_LANGUAGES.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.by}>Wanted by (optional)</label>
            <input id={ids.by} type="date" className="input" min={today} value={by} onChange={(e) => setBy(e.target.value)} data-testid="request-by" />
          </div>
          <div className="field">
            <label htmlFor={ids.brand}>Brand</label>
            <select id={ids.brand} className="select" value={scope.brandId ?? ""} disabled={scope.brands.length < 2} onChange={(e) => scope.tenantId && scope.select(scope.tenantId, e.target.value)} data-testid="request-brand">
              {scope.brands.length === 0 ? <option value="">{scope.client.state.data ? "No brand" : "Loading…"}</option> : null}
              {scope.brands.map((b) => (
                <option key={b.brand_id} value={b.brand_id}>
                  {b.name}
                </option>
              ))}
            </select>
          </div>
          <div className="field span-2">
            <label htmlFor={ids.details}>Details for your team (optional)</label>
            <textarea id={ids.details} className="input" rows={3} maxLength={4000} value={details} onChange={(e) => setDetails(e.target.value)} aria-describedby={`${ids.details}-hint`} data-testid="request-details" />
            <span id={`${ids.details}-hint`} className="field-hint">
              The person who answers reads this, and a single production follows it in wording and emphasis. It changes no approval, no price and no fact.
            </span>
          </div>
        </div>
        <div className="btn-row">
          <button type="submit" className="btn btn-primary" disabled={!ready} data-testid="request-submit">
            {a.busy ? "Sending…" : "Send request"}
          </button>
        </div>
        <ActionStatus a={a} testId="request-form" />
      </form>
    </section>
  );
}

/** The page got no answer: the connection broke, or the page's own server stopped waiting. A refusal has its own reason. */
const noAnswer = (e: unknown) => e instanceof SandboxApiError && (e.status === 0 || e.errorCode === "BACKEND_UNAVAILABLE");

function Row({ r, admin, automations, onChanged, onFollow }: { r: ClientContentRequest; admin: boolean; automations: boolean; onChanged: () => void; onFollow: () => void }) {
  const a = useAction();
  const [ask, setAsk] = useState<"accept" | "decline" | "cancel" | null>(null);
  const [progress, setProgress] = useState(false);
  const [starting, setStarting] = useState(false);
  const [unanswered, setUnanswered] = useState(false);
  const paid = useMemo(() => contentRequestsApi.paid(r.request_id, r.topic), [r.request_id, r.topic]);
  const busyStart = r.starting || starting;
  const producing = isProducing(r.content_status);
  const open = r.state === "SUBMITTED";
  usePoll(onFollow, 5_000, busyStart || producing || (unanswered && open));
  // with a worker the production is queued at once; without one the answer comes only when the piece is made
  const accept = async (automationId: string | null) => {
    setAsk(null);
    setStarting(true);
    setUnanswered(false);
    let lost = false;
    const ok = await a.run(async () => {
      try {
        await contentRequestsApi.accept(r.request_id, automationId);
      } catch (e) {
        if (!noAnswer(e)) throw e;
        lost = true; // no refusal: the work may go on, and only the stored request knows
        return null;
      }
      return automationId ? "Accepted. The automation run is queued." : "Accepted. The simulated production has started; its progress is shown below.";
    });
    setUnanswered(lost);
    if (ok && !lost) onChanged();
    else onFollow();
    setStarting(false);
  };
  const act = async (fn: () => Promise<unknown>, done: string) => {
    const ok = await a.run(async () => {
      await fn();
      return done;
    });
    setAsk(null);
    if (ok) onChanged();
  };
  return (
    <li className="card" data-testid="request-row" data-request-id={r.request_id} data-state={r.state}>
      <div className="card-body stack" style={{ gap: "0.5rem" }}>
        <div className="row" style={{ justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap" }}>
          <strong>{r.topic}</strong>
          <span className={`badge ${STATE_BADGE[r.state]}`} data-testid="request-state">
            {busyStart ? "Production is starting" : REQUEST_STATE_LABEL[r.state]}
          </span>
        </div>
        <p className="small muted" style={{ margin: 0 }}>
          {admin ? `${r.client_name ?? r.tenant_id} · ` : ""}
          {r.brand_name ?? r.brand_id} · {r.format_label} · language: {languageLabel(r.language)} · asked by {r.requested_by} on {formatUtc(r.created_at)}
          {r.wanted_by ? ` · wanted by ${r.wanted_by}` : ""}
        </p>
        {r.details ? <p style={{ margin: 0, whiteSpace: "pre-wrap" }}>{r.details}</p> : null}
        {r.from_signal && r.state === "SUBMITTED" ? (
          <p className="small" style={{ margin: 0 }} data-testid="request-signal">
            {r.from_signal.make === "update" ? "A news update" : "An answer to what people ask"}, from an approved observation.{" "}
            {r.from_signal.in_force ? `It can be made until ${formatUtc(r.from_signal.expires_at)}.` : `It can no longer be made: it held until ${formatUtc(r.from_signal.expires_at)}, or AI may not read where it was seen.`}
          </p>
        ) : null}
        {r.decided_by ? (
          <p className="small" style={{ margin: 0 }} data-testid="request-decision">
            {REQUEST_STATE_LABEL[r.state]} by {r.decided_by} on {formatUtc(r.decided_at)}
            {r.decision_note ? `: ${r.decision_note}` : "."}
          </p>
        ) : null}
        {r.content_id ? (
          <p className="small" style={{ margin: 0 }} data-testid="request-content">
            <Link href={contentHref(r.content_id, admin ? r.tenant_id : null)}>Open the content</Link>{" "}
            {r.content_status ? <LifecycleBadge status={r.content_status} label={r.content_status_label} /> : <span className="muted">status not reported</span>}{" "}
            {r.content_status_reason ? <span className="muted">{r.content_status_reason}</span> : null}
          </p>
        ) : null}
        <details onToggle={(e) => setProgress(e.currentTarget.open)} data-testid="request-progress">
          <summary className="small">Progress</summary>
          {progress ? <LifecycleStrip itemId={`rq-${r.request_id}`} tenant={admin ? r.tenant_id : null} onChange={onChanged} /> : null}
        </details>
        {busyStart || producing ? (
          <p className="small" style={{ margin: 0 }} role="status" data-testid="request-starting">
            <span className="spinner" aria-hidden="true" /> The content is being produced. This can take several minutes. The work goes on without this page: you can leave it and come back.
          </p>
        ) : unanswered && open ? (
          <p className="small" style={{ margin: 0 }} role="status" data-testid="request-unanswered">
            The server has not answered yet, so it is not known here whether the production started. If it did, it goes on, and this page shows it by itself. If nothing appears, accept again: that never starts a second piece.
          </p>
        ) : null}
        {!busyStart && (r.can_accept || r.can_decline || r.can_cancel) ? (
          <div className="btn-row">
            {r.can_accept ? (
              <button type="button" className="btn btn-sm btn-primary" disabled={a.busy} onClick={() => setAsk("accept")} data-testid="request-accept">
                Accept (simulated, free)
              </button>
            ) : null}
            {r.can_decline ? (
              <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setAsk("decline")} data-testid="request-decline">
                Decline
              </button>
            ) : null}
            {r.can_cancel ? (
              <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setAsk("cancel")} data-testid="request-cancel">
                Withdraw request
              </button>
            ) : null}
          </div>
        ) : null}
        {!busyStart && r.can_accept ? (
          <details className="request-real" data-testid="request-real">
            <summary className="small">Have real AI providers make it</summary>
            <RealRun
              heading="Make this request for real"
              api={paid}
              piece={async () => ({ piece: paid.piece, people: null })}
              signature={r.request_id}
              disabled={a.busy}
              tenant={null}
              onStarted={() => void act(async () => undefined, "Accepted. The real piece is being made for at most the amount you confirmed.")}
            />
          </details>
        ) : null}
        <ActionStatus a={a} testId="request-action" />
      </div>
      {ask === "accept" ? (
        <AcceptDialog r={r} automations={automations && r.from_signal?.make !== "update"} busy={a.busy} onCancel={() => setAsk(null)} onAccept={(id) => void accept(id)} />
      ) : null}
      {ask === "decline" ? (
        <ReasonDialog title="Decline this request" confirmLabel="Decline" tone="danger" busy={a.busy} reasonLabel="Reason (the person who asked sees it)" onCancel={() => setAsk(null)} onConfirm={(reason) => act(() => contentRequestsApi.decline(r.request_id, reason), "Declined.")} testId="request-decline-dialog" />
      ) : null}
      {ask === "cancel" ? (
        <ConfirmDialog title="Withdraw this request?" confirmLabel="Withdraw request" busy={a.busy} onCancel={() => setAsk(null)} onConfirm={() => act(() => contentRequestsApi.cancel(r.request_id), "Withdrawn.")}>
          <p>The request “{r.topic}” is closed. You can ask again with a new request.</p>
        </ConfirmDialog>
      ) : null}
    </li>
  );
}

/** One production run, or one run of an automation of the brand (offered only when the server can start one). */
function AcceptDialog({ r, automations, busy, onCancel, onAccept }: { r: ClientContentRequest; automations: boolean; busy: boolean; onCancel: () => void; onAccept: (automationId: string | null) => void }) {
  const id = useId();
  const [chosen, setChosen] = useState("");
  const load = useCallback(() => automationsApi.list(null, { brand_id: r.brand_id, status: "active", limit: 100 }), [r.brand_id]);
  const list = useSandbox(automations ? "connected-sandbox" : "offline-demo", load);
  const items = list.state.data?.items ?? [];
  return (
    <ConfirmDialog title="Start production for this request?" confirmLabel="Accept and start" busy={busy} onCancel={onCancel} onConfirm={() => onAccept(chosen || null)}>
      {automations ? (
        <div className="field">
          <label htmlFor={id}>Produce it with</label>
          <select id={id} className="select" value={chosen} onChange={(e) => setChosen(e.target.value)} data-testid="request-accept-with">
            <option value="">One single production</option>
            {items.map((x) => (
              <option key={x.automation_id} value={x.automation_id} disabled={!!x.not_yours}>
                Automation: {x.name}{x.not_yours ? " (not for your property)" : ""}
              </option>
            ))}
          </select>
          <span className="field-hint" data-testid="request-accept-automations">
            {list.state.error ? `The automations could not be loaded: ${list.state.error.message}` : !list.state.data ? "Loading the automations of this brand…" : items.length ? `Only active automations of this brand are listed.${items.some((x) => x.not_yours) ? " What does not work for your property alone is started by somebody who works for the whole brand." : ""}` : "This brand has no active automation."}
          </span>
        </div>
      ) : null}
      <p>
        One run starts for “{r.topic}”{chosen ? "" : ` (${r.format_label})`}. It passes the usual checks and then waits for an independent approval. Nothing is published.
      </p>
      <p className="small muted">{chosen ? "The automation gets the topic, language and format of the request, not its details: its own instructions count." : r.language === "hi-Latn" ? "A single production cannot be made in Hinglish; English and Hindi are possible." : "The production uses the topic, format, date, language and wishes of the request. It is simulated and costs nothing."}</p>
    </ConfirmDialog>
  );
}

"use client";

/**
 * /platform/notices (Mission 47; beyond RC4; sandbox, pre-T00): the sentences that must stand on a piece, by subject, English and Hindi side
 * by side and any further language below, for every client or for one brand. GET/POST /sandbox/v1/platform/notices and POST …/{digest}/decision. A new wording is a draft
 * until another person approves it; the newest approval is in force. Nothing here approves a piece.
 */
import { useCallback, useId, useState } from "react";
import type { ComplianceNotices, NoticeCategory, NoticeDecisionIn, NoticeIn, NoticeSide, NoticeVersion } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { clientsApi, intentKey, platformApi, qs, seg } from "../../lib/multiclient-client";
import { sandboxGet, sandboxPost } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ConnectedOnly, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Notice, PageHeader } from "../ui/primitives";

const PATH = "platform/notices";
const STATE: Record<NoticeVersion["state"], [string, string]> = {
  draft: ["draft", "badge-warn"], in_force: ["in force", "badge-ok"], replaced: ["replaced by a newer one", "badge"], refused: ["refused", "badge-warn"],
  withdrawn: ["approval withdrawn", "badge-warn"], ended: ["approval is over", "badge-warn"],
};
type Place = { tenant_id: string | null; brand_id: string | null };
type Decision = NoticeDecisionIn["decision"];
type Ask = { kind: "decide"; c: NoticeCategory; s: NoticeSide; v: NoticeVersion; decision: Decision } | { kind: "write"; c: NoticeCategory; s: NoticeSide | null };

export function ComplianceNoticesView({ mode }: { mode: ApiMode }) {
  return (
    <div className="stack" data-testid="notices">
      <PageHeader eyebrow="Platform" title="Compliance notices" subtitle="The sentences that must stand on every piece, by subject and language. A named person approves each wording." />
      {mode === "offline-demo" ? <ConnectedOnly what="Compliance notices" /> : <Connected mode={mode} />}
    </div>
  );
}

function Connected({ mode }: { mode: ApiMode }) {
  const [at, setAt] = useState<Place>({ tenant_id: null, brand_id: null });
  const load = useCallback(() => sandboxGet<ComplianceNotices>(`${PATH}${qs({ tenant_id: at.tenant_id, brand_id: at.brand_id })}`), [at]);
  const r = useSandbox<ComplianceNotices>(mode, load);
  const act = useAction();
  const [ask, setAsk] = useState<Ask | null>(null);
  const open = (a: Ask) => (act.reset(), setAsk(a));
  const send = (path: string, body: NoticeIn | NoticeDecisionIn, done: string) =>
    void act.run(async () => {
      await sandboxPost<ComplianceNotices>(path, body, intentKey("compliance-notice"));
      setAsk(null);
      r.refresh();
      return done;
    });
  return (
    <>
      <Notice tone="info">A draft counts nowhere on the server. A Hindi piece is made there only when its notice is in force. A notice is approved once for each version and language, not for each piece.</Notice>
      <PlacePicker mode={mode} at={at} onChange={(p) => (act.reset(), setAt(p))} />
      <ActionStatus a={act} testId="notice" />
      <SectionGate state={r.state} retry={r.retry} what="The notices" testId="notices-state" rows={5}>
        {(d) => (
          <>
            <strong data-testid="notices-count">{d.missing ? `${d.missing} notices are not in force` : "Every notice is in force"}</strong>
            {d.categories.map((c) => (
              <section key={c.category} className="card" aria-labelledby={`notice-${c.category}`} data-testid="notice-category" data-category={c.category}>
                <div className="card-head"><h2 id={`notice-${c.category}`}>{c.name}</h2></div>
                <div className="card-body grid grid-2">
                  {c.sides.map((s) => <Side key={s.language} c={c} s={s} onAsk={open} />)}
                </div>
                <div className="card-body"><button type="button" className="btn btn-sm" onClick={() => open({ kind: "write", c, s: null })} data-testid="notice-other-language">Write it in another language…</button></div>
              </section>
            ))}
            {ask?.kind === "write" ? (
              <Write ask={ask} languages={d.languages} longest={d.longest} forBrand={!!at.brand_id} busy={act.busy} error={act.error} onCancel={() => (act.reset(), setAsk(null))}
                onSend={(language, text, reason) => send(PATH, { ...at, category: ask.c.category, language, text, reason }, "Saved as a draft. Another person has to approve it.")} />
            ) : ask ? (
              <Decide key={`${ask.v.notice_sha256}-${ask.decision}`} ask={ask} max={d.max_days} busy={act.busy} error={act.error} onCancel={() => (act.reset(), setAsk(null))}
                onSend={(b) => send(`${PATH}/${seg(ask.v.notice_sha256)}/decision`, { ...at, ...b }, DONE[ask.decision])} />
            ) : null}
          </>
        )}
      </SectionGate>
    </>
  );
}

/** For every client, or for one brand of one client. */
function PlacePicker({ mode, at, onChange }: { mode: ApiMode; at: Place; onChange: (p: Place) => void }) {
  const id = useId();
  const [tenant, setTenant] = useState("");
  const list = useSandbox(mode, useCallback(() => platformApi.clients({ limit: 100 }), []));
  const one = useSandbox(mode, useCallback(() => (tenant ? clientsApi.get(tenant) : Promise.resolve(null)), [tenant]));
  const brands = one.state.data?.tenant_id === tenant ? one.state.data?.brands ?? [] : [];
  return (
    <div className="grid grid-2">
      <div className="field">
        <label htmlFor={`${id}-t`}>For whom</label>
        <select id={`${id}-t`} className="select" value={tenant} data-testid="notice-client" onChange={(e) => (setTenant(e.target.value), onChange({ tenant_id: null, brand_id: null }))}>
          <option value="">Every client</option>
          {(list.state.data?.items ?? []).map((c) => <option key={c.tenant_id} value={c.tenant_id}>{c.display_name || c.tenant_id}</option>)}
        </select>
      </div>
      {tenant ? (
        <div className="field">
          <label htmlFor={`${id}-b`}>Brand</label>
          <select id={`${id}-b`} className="select" value={at.brand_id ?? ""} data-testid="notice-brand" onChange={(e) => onChange(e.target.value ? { tenant_id: tenant, brand_id: e.target.value } : { tenant_id: null, brand_id: null })}>
            <option value="">Choose a brand…</option>
            {brands.map((b) => <option key={b.brand_id} value={b.brand_id}>{b.name ?? b.brand_id}</option>)}
          </select>
        </div>
      ) : null}
    </div>
  );
}

function Side({ c, s, onAsk }: { c: NoticeCategory; s: NoticeSide; onAsk: (a: Ask) => void }) {
  const waiting = s.versions.filter((v) => v.notice_sha256 === s.in_force || v.state === "draft");
  const first = waiting.length ? waiting : s.versions.slice(0, 1);
  const rest = s.versions.filter((v) => !first.includes(v));
  return (
    <div className="stack" data-testid="notice-side" data-language={s.language}>
      <h3 style={{ margin: 0 }}>{s.language_name}</h3>
      {s.missing ? <p className="small" style={{ margin: 0 }} data-testid="notice-missing">Not in force: {s.missing}.</p> : null}
      {first.map((v) => <Version key={v.notice_sha256} c={c} s={s} v={v} onAsk={onAsk} />)}
      {rest.length ? (
        <details>
          <summary className="small">Other versions ({rest.length})</summary>
          <div className="stack">{rest.map((v) => <Version key={v.notice_sha256} c={c} s={s} v={v} onAsk={onAsk} />)}</div>
        </details>
      ) : null}
      <div><button type="button" className="btn btn-sm" onClick={() => onAsk({ kind: "write", c, s })} data-testid="notice-write">Write a new version…</button></div>
    </div>
  );
}

function Version({ c, s, v, onAsk }: { c: NoticeCategory; s: NoticeSide; v: NoticeVersion; onAsk: (a: Ask) => void }) {
  const d = v.decision;
  const counts = v.state === "in_force" || v.state === "replaced";
  const ask = (decision: Decision) => onAsk({ kind: "decide", c, s, v, decision });
  return (
    <article className="stack" style={{ gap: 6 }} data-testid="notice-version" data-state={v.state} data-key={v.notice_sha256}>
      <p style={{ margin: 0 }} lang={s.language}>{v.text}</p>
      <div className="small muted">
        <span className={`badge ${STATE[v.state][1]}`}>{STATE[v.state][0]}</span> Version {v.version}{v.for_brand ? ", only for this brand" : ", for every client"}
      </div>
      {d ? (
        <p className="small muted" style={{ margin: 0 }} data-testid="notice-decision">
          {d.person_name}, {formatUtc(d.decided_at)}: {d.reason} Qualification as stated, not checked: {d.qualification_stated}.{d.valid_until ? ` Counts until ${formatUtc(d.valid_until)}.` : ""}
        </p>
      ) : null}
      <div className="btn-row">
        {v.state === "in_force" ? null : <button type="button" className="btn btn-sm btn-primary" onClick={() => ask("approved")} data-testid="notice-approve">Approve…</button>}
        {v.state === "draft" ? <button type="button" className="btn btn-sm" onClick={() => ask("refused")} data-testid="notice-refuse">Refuse…</button> : null}
        {counts ? <button type="button" className="btn btn-sm" onClick={() => ask("withdrawn")} data-testid="notice-withdraw">Withdraw the approval…</button> : null}
      </div>
    </article>
  );
}

const TITLE: Record<Decision, [string, string]> = { approved: ["Approve this notice", "Approve"], refused: ["Refuse this notice", "Refuse"], withdrawn: ["Withdraw the approval", "Withdraw"] };
const DONE: Record<Decision, string> = {
  approved: "Approved. It is in force now.", refused: "Refused.", withdrawn: "Withdrawn. It counts at once, also for finished pieces that are not published.",
};

function Decide({ ask, max, busy, error, onCancel, onSend }: { ask: Extract<Ask, { kind: "decide" }>; max: number; busy: boolean; error: unknown; onCancel: () => void; onSend: (b: Omit<NoticeDecisionIn, "tenant_id" | "brand_id">) => void }) {
  const id = useId();
  const { c, s, v, decision } = ask;
  const [f, setF] = useState({ name: "", why: "", days: "" });
  const days = f.days.trim() ? Number(f.days) : null; // empty: until it is withdrawn or replaced
  const wrong = f.name.trim().length < 3 || f.why.trim().length < 5 || (decision === "approved" && days !== null && !(Number.isInteger(days) && days >= 1 && days <= max));
  const english = c.sides.find((x) => x.language === "en");
  const beside = s.language === "en" ? null : english?.versions.find((x) => x.notice_sha256 === english.in_force) ?? english?.versions[0];
  return (
    <ReasonDialog title={TITLE[decision][0]} confirmLabel={TITLE[decision][1]} tone={decision === "approved" ? "success" : "danger"} reasonLabel="Reason" minLength={5} busy={busy} confirmDisabled={wrong} testId="notice-dialog" onCancel={onCancel}
      onConfirm={(reason) => onSend({ decision, reason, person_name: f.name.trim(), qualification: f.why.trim(), days: decision === "approved" ? days : null, after: v.decision?.event_id ?? null })}>
      {beside ? <p>{beside.text}</p> : null}
      <p lang={s.language}>{v.text}</p>
      <div className="field">
        <label htmlFor={`${id}-n`}>Name of the person who decides</label>
        <input id={`${id}-n`} className="input" value={f.name} maxLength={120} autoComplete="name" onChange={(e) => setF({ ...f, name: e.target.value })} data-testid="notice-name" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-q`}>Qualification, as this person states it (nobody checks it here)</label>
        <input id={`${id}-q`} className="input" value={f.why} maxLength={300} onChange={(e) => setF({ ...f, why: e.target.value })} data-testid="notice-qualification" />
      </div>
      {decision === "approved" ? (
        <div className="field">
          <label htmlFor={`${id}-d`}>End after how many days (up to {max}; empty: until it is withdrawn or replaced)</label>
          <input id={`${id}-d`} className="input" type="number" min={1} max={max} value={f.days} onChange={(e) => setF({ ...f, days: e.target.value })} data-testid="notice-days" />
        </div>
      ) : null}
      {error ? <ActionError error={error} testId="notice-dialog-error" /> : null}
    </ReasonDialog>
  );
}

function Write({ ask: { c, s }, languages, longest, forBrand, busy, error, onCancel, onSend }: { ask: Extract<Ask, { kind: "write" }>; languages: ComplianceNotices["languages"]; longest: number; forBrand: boolean; busy: boolean; error: unknown; onCancel: () => void; onSend: (language: string, text: string, reason: string) => void }) {
  const id = useId();
  const [text, setText] = useState("");
  const others = languages.filter((x) => !c.sides.some((y) => y.language === x.language));
  const [language, setLanguage] = useState(s?.language ?? others[0]?.language ?? "");
  const name = s?.language_name ?? others.find((x) => x.language === language)?.name ?? "";
  return (
    <ReasonDialog title={s ? `New version: ${c.name}, ${name}` : `Another language: ${c.name}`} confirmLabel="Save as a draft" reasonLabel="Why a new version" minLength={5} busy={busy} confirmDisabled={!language || text.trim().length < 5} testId="notice-new" onCancel={onCancel} onConfirm={(reason) => onSend(language, text.trim(), reason)}>
      <p>{forBrand ? "Only for this brand." : "For every client."} Short and without figures: it stands in small print on every picture.</p>
      {s ? null : (
        <div className="field">
          <label htmlFor={`${id}-l`}>Language</label>
          <select id={`${id}-l`} className="select" value={language} onChange={(e) => setLanguage(e.target.value)} data-testid="notice-language">
            {others.map((x) => <option key={x.language} value={x.language}>{x.name}</option>)}
          </select>
          <p className="small muted" style={{ margin: 0 }}>Forbidden promises are recognised in English and Hindi only. The person who approves has to look for them.</p>
        </div>
      )}
      <div className="field">
        <label htmlFor={`${id}-t`}>The notice in {name}</label>
        <textarea id={`${id}-t`} className="textarea" lang={language} value={text} maxLength={longest} onChange={(e) => setText(e.target.value)} data-testid="notice-text" />
      </div>
      {error ? <ActionError error={error} testId="notice-new-error" /> : null}
    </ReasonDialog>
  );
}

"use client";

/** What pieces may say: rules by subject, language and brand. Written by a Super Admin, in force when a named person approved exactly this version. */
import { useId, useState, type FormEvent } from "react";
import type { ContentRule, ContentRuleDecisionIn, ContentRuleIn, ContentRules } from "../../contracts/generated";
import { aiGovernanceApi } from "../../lib/ai-governance-client";
import { formatUtc, humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Card } from "../m45/GuardianFrame";
import { EmptyState } from "../ui/primitives";

const STATE: Record<ContentRule["state"], readonly [string, string]> = {
  draft: ["warn", "Waits for approval"], approved: ["ok", "In force"], replaced: ["idle", "Replaced"], over: ["warn", "Ran out"], refused: ["idle", "Refused"], ended: ["idle", "Ended"],
};
const LANGUAGE = { en: "English", hi: "Hindi" } as const;
const phrases = (v: string) => [...new Set(v.split("\n").map((x) => x.trim()).filter(Boolean))];

export function ContentRulesCard({ mode }: { mode: ApiMode }) {
  const s = useSandbox<ContentRules>(mode, aiGovernanceApi.rules);
  const a = useAction();
  const [form, setForm] = useState<"new" | { rule: ContentRule; decision: ContentRuleDecisionIn["decision"] } | null>(null);
  const run = (words: string, send: () => Promise<unknown>) => void a.run(async () => { await send(); setForm(null); s.refresh(); return words; });
  const open = (f: typeof form) => (a.reset(), setForm(f));
  return (
    <Card id="content-rules" title="Rules for what pieces say" sub="Every piece is compared with these rules in its own language. A piece without rules for its subject waits for a person.">
      {form ? null : <ActionStatus a={a} testId="content-rules" />}
      <SectionGate state={s.state} retry={s.retry} what="The rules" testId="content-rules-state">
        {(d) => (
          <>
            <p className="small" style={{ margin: 0 }}>Always refused, whatever a rule says: {d.always_refused.join("; ")}. A regulated statement always waits for the qualified person.</p>
            {d.may_write && form !== "new" ? <span className="btn-row"><button type="button" className="btn btn-primary" onClick={() => open("new")} data-testid="rule-new">Write rules…</button></span> : null}
            {form === "new" ? <WriteForm busy={a.busy} onClose={() => open(null)} onSend={(b) => run("Written. The rules count when somebody approves them.", () => aiGovernanceApi.write(b))}><ActionStatus a={a} testId="content-rules" /></WriteForm> : null}
            {d.items.length ? (
              <ul className="list">
                {d.items.map((r) => (
                  <li key={r.policy_id} className="list-row" data-testid="content-rule" data-state={r.state} style={{ flexWrap: "wrap", alignItems: "flex-start" }}>
                    <div className="grow stack" style={{ minWidth: 0, flexBasis: 260, gap: "0.25rem" }}>
                      <div className="list-title" style={{ whiteSpace: "normal" }}>{r.title} <span className={`badge badge-${STATE[r.state][0]}`}>{STATE[r.state][1]}</span></div>
                      <div className="list-sub" style={{ whiteSpace: "normal" }}>{humanize(r.category)}, {LANGUAGE[r.language]}, version {r.version}. For {r.for_brand ?? r.for_tenant ?? "every client"}.</div>
                      {r.person_name ? <div className="small">{r.person_name}, {r.person_role}, {formatUtc(r.decided_at)}: {r.reason}{r.valid_until ? ` Until ${formatUtc(r.valid_until)}.` : ""}{r.qualification_stated ? ` Qualification as stated by ${r.qualification_stated_by}, not verified: ${r.qualification_stated}.` : ""}</div> : null}
                      <details className="small" open={r.state === "draft" || undefined}><summary>What they say</summary><dl className="kv small">
                        <dt>Not allowed</dt><dd>{r.forbidden.join("; ") || "nothing more"}</dd><dt>Allowed all the same</dt><dd>{r.allowed.join("; ") || "nothing"}</dd>
                        <dt>Then</dt><dd>{r.action === "BLOCK" ? "the piece is stopped" : "the piece waits for a person"}</dd><dt>Required sentence</dt><dd>{r.notice_required ? "yes" : "no"}</dd>
                      </dl></details>
                    </div>
                    <span className="btn-row">
                      {r.may_decide ? <><button type="button" className="btn btn-sm btn-primary" onClick={() => open({ rule: r, decision: "approved" })} data-testid="rule-approve">Approve…</button><button type="button" className="btn btn-sm" onClick={() => open({ rule: r, decision: "refused" })} data-testid="rule-refuse">Refuse…</button></> : null}
                      {r.state === "draft" && !r.may_decide ? <span className="small muted">Another person approves these.</span> : null}
                      {r.may_end ? <button type="button" className="btn btn-sm" onClick={() => open({ rule: r, decision: "ended" })} data-testid="rule-end">End…</button> : null}
                    </span>
                    {form && form !== "new" && form.rule.policy_id === r.policy_id ? <DecideForm key={form.decision} rule={r} decision={form.decision} busy={a.busy} onClose={() => open(null)} onSend={(b) => run("Recorded in your name.", () => aiGovernanceApi.decide(r.policy_id, b))}><ActionStatus a={a} testId="content-rules" /></DecideForm> : null}
                  </li>
                ))}
              </ul>
            ) : <EmptyState icon="shield" title="No rules yet">Until somebody approves rules, every piece the agents check waits for a person.</EmptyState>}
          </>
        )}
      </SectionGate>
    </Card>
  );
}

function WriteForm({ busy, onSend, onClose, children }: { busy: boolean; onSend: (b: ContentRuleIn) => void; onClose: () => void; children: React.ReactNode }) {
  const id = useId();
  const [f, setF] = useState({ title: "", category: "general", other: "", language: "en" as "en" | "hi", tenant: "", brand: "", forbidden: "", allowed: "", notice: false, action: "HOLD" as "HOLD" | "BLOCK" });
  const set = (x: Partial<typeof f>) => setF((o) => ({ ...o, ...x }));
  const category = f.category === "other" ? f.other.trim().toLowerCase().replace(/[^a-z]+/g, "_").replace(/^_+|_+$/g, "") : f.category;
  const money = category === "financial";
  const ready = f.title.trim().length >= 5 && category.length >= 2 && (!f.brand.trim() || !!f.tenant.trim());
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (ready) onSend({ for_tenant: f.tenant.trim() || null, for_brand: f.brand.trim() || null, category, language: f.language, title: f.title.trim(), allowed: phrases(f.allowed), forbidden: phrases(f.forbidden), notice_required: money || f.notice, action: f.action });
  };
  return (
    <form className="stack" onSubmit={submit} aria-label="New rules" data-testid="rule-form">
      <div className="form-grid">
        <div className="field"><label htmlFor={`${id}-t`}>Name of the rules</label><input id={`${id}-t`} className="input" maxLength={160} value={f.title} onChange={(e) => set({ title: e.target.value })} data-testid="rule-title" /></div>
        <div className="field"><label htmlFor={`${id}-c`}>Subject</label><select id={`${id}-c`} className="select" value={f.category} onChange={(e) => set({ category: e.target.value })} data-testid="rule-category"><option value="general">Every subject</option><option value="financial">Financial</option><option value="other">Another subject</option></select></div>
        {f.category === "other" ? <div className="field"><label htmlFor={`${id}-o`}>Which subject?</label><input id={`${id}-o`} className="input" maxLength={40} value={f.other} onChange={(e) => set({ other: e.target.value })} /></div> : null}
        <div className="field"><label htmlFor={`${id}-l`}>Language</label><select id={`${id}-l`} className="select" value={f.language} onChange={(e) => set({ language: e.target.value as "en" | "hi" })} data-testid="rule-language"><option value="en">English</option><option value="hi">Hindi</option></select></div>
        <div className="field"><label htmlFor={`${id}-te`}>Only for this client (optional)</label><input id={`${id}-te`} className="input" maxLength={64} value={f.tenant} onChange={(e) => set({ tenant: e.target.value })} data-testid="rule-tenant" /><span className="field-hint">Its short name. Empty: for every client.</span></div>
        <div className="field"><label htmlFor={`${id}-b`}>Only for this brand (optional)</label><input id={`${id}-b`} className="input" maxLength={128} value={f.brand} onChange={(e) => set({ brand: e.target.value })} /></div>
      </div>
      <div className="field"><label htmlFor={`${id}-f`}>Not allowed, one phrase per line</label><textarea id={`${id}-f`} className="textarea" value={f.forbidden} onChange={(e) => set({ forbidden: e.target.value })} data-testid="rule-forbidden" /></div>
      <div className="field"><label htmlFor={`${id}-w`}>Allowed all the same, one phrase per line (optional)</label><textarea id={`${id}-w`} className="textarea" value={f.allowed} onChange={(e) => set({ allowed: e.target.value })} data-testid="rule-allowed" /></div>
      <div className="field"><label htmlFor={`${id}-a`}>When a piece breaks a rule</label><select id={`${id}-a`} className="select" value={f.action} onChange={(e) => set({ action: e.target.value as "HOLD" | "BLOCK" })}><option value="HOLD">It waits for a person</option><option value="BLOCK">It is stopped</option></select></div>
      <label className="check-row"><input type="checkbox" checked={money || f.notice} disabled={money} onChange={(e) => set({ notice: e.target.checked })} /> <span>The piece has to carry its required sentence{money ? " (always for financial content)" : ""}</span></label>
      <span className="btn-row"><button type="submit" className="btn btn-primary" disabled={!ready || busy} data-testid="rule-submit">{busy ? "Writing…" : "Write them down"}</button><button type="button" className="btn" disabled={busy} onClick={onClose}>Close</button></span>
      {children}
    </form>
  );
}

const DECIDE = { approved: "Approve these rules", refused: "Refuse these rules", ended: "End these rules now" } as const;

function DecideForm({ rule, decision, busy, onSend, onClose, children }: { rule: ContentRule; decision: ContentRuleDecisionIn["decision"]; busy: boolean; onSend: (b: ContentRuleDecisionIn) => void; onClose: () => void; children: React.ReactNode }) {
  const id = useId();
  const [f, setF] = useState({ name: "", role: "", reason: "", q: "", qb: "" });
  const field = (k: keyof typeof f, label: string, hint?: string) => <div className="field"><label htmlFor={`${id}-${k}`}>{label}</label><input id={`${id}-${k}`} className="input" maxLength={k === "q" ? 300 : 120} value={f[k]} onChange={(e) => setF((o) => ({ ...o, [k]: e.target.value }))} data-testid={`rule-${k}`} />{hint ? <span className="field-hint">{hint}</span> : null}</div>;
  const qualified = rule.category === "financial" && decision === "approved";
  const ready = f.name.trim().includes(" ") && f.role.trim().length >= 3 && f.reason.trim().length >= 5 && !!f.q.trim() === !!f.qb.trim();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (ready) onSend({ decision, policy_sha256: rule.policy_sha256, person_name: f.name.trim(), person_role: f.role.trim(), reason: f.reason.trim(), days: null, qualification_stated: f.q.trim() || null, qualification_stated_by: f.qb.trim() || null });
  };
  return (
    <form className="stack" style={{ flexBasis: "100%" }} onSubmit={submit} aria-label={DECIDE[decision]} data-testid="rule-decision">
      <div className="form-grid">{field("name", "Your first and last name")}{field("role", "Your role")}{field("reason", "Why?")}
        {qualified ? <>{field("q", "Financial qualification, as stated (optional)", "It is shown as stated. The platform does not verify it.")}{field("qb", "Who states it")}</> : null}</div>
      <span className="btn-row"><button type="submit" className={`btn btn-${decision === "approved" ? "primary" : "danger"}`} disabled={!ready || busy} data-testid="rule-decide">{busy ? "Recording…" : DECIDE[decision]}</button><button type="button" className="btn" disabled={busy} onClick={onClose}>Close</button></span>
      {children}
    </form>
  );
}

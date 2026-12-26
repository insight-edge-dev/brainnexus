"use client";

/**
 * /intelligence/claims (Mission 45): a person enters a statement with its sources, another person reads it against them.
 * Only then the content may use it. A doubt stops the statement and the pieces made with it at once.
 */
import { useCallback, useId, useState } from "react";
import type { ClaimDecisionIn, ClaimIn, ClaimList, ClaimOut } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { CHECK_TEXT, CLAIM_ACTION, CLAIM_KIND, CLAIM_STATE, trustApi, type ClaimDecision } from "../../lib/trust-client";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors } from "../forms/shared";
import { ConnectedOnly, ReasonDialog, ScopeBar, useAction, useWorkspaceScope } from "../m37/common";
import { LdHeader, LdStatus, LdTabs, NoBrandInScope, ToneBadge } from "../m41ld/common";
import { EmptyState } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

function Header() {
  return (
    <LdHeader
      area="client"
      title="Claims"
      subtitle="Statements the content may rely on. Each one has at least two independent sources and is read by a second person before it is used."
      actions={<LdTabs area="client" current="/intelligence/claims" />}
    />
  );
}

export function ClaimsView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="The claims page" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const reader = scope.roles?.includes("platform_admin") ?? false;
  return (
    <ResourceGate resources={[scope.ctx]} header={<Header />} loadingLabel="Loading your memberships…" rows={1}>
      {() => (
        <>
          <Header />
          <ScopeBar scope={scope} testId="claims-scope" />
          {scope.tenantId && scope.brandId ? (
            <Claims key={`${scope.tenantId}|${scope.brandId}`} mode={mode} brand={scope.brandId} tenant={reader ? scope.tenantId : undefined} />
          ) : (
            <NoBrandInScope loading={scope.client.state.status === "loading"} testId="claims-no-brand" />
          )}
        </>
      )}
    </ResourceGate>
  );
}

type Checked = NonNullable<ClaimDecisionIn["checked"]>;

function Claims({ mode, brand, tenant }: { mode: ApiMode; brand: string; tenant?: string }) {
  const load = useCallback(() => trustApi.claims(brand, tenant), [brand, tenant]);
  const claims = useSandbox<ClaimList>(mode, load);
  const [adding, setAdding] = useState(false);
  const [ask, setAsk] = useState<{ claim: ClaimOut; decision: ClaimDecision } | null>(null);
  const [checked, setChecked] = useState<Checked>([]);
  const a = useAction();
  const needsChecks = ask?.decision === "supported" || ask?.decision === "expert_confirmed";
  return (
    <ResourceGate resources={[claims]} header={null} loadingLabel="Loading the claims…" rows={3}>
      {() => {
        const items = claims.state.data?.items ?? [];
        return (
          <div className="stack section" data-testid="claims">
            {tenant ? (
              <p className="small muted">You read this client&apos;s claims. Only the client&apos;s own team enters and decides them.</p>
            ) : (
              <div className="btn-row">
                <button type="button" className="btn btn-primary btn-sm" aria-expanded={adding} onClick={() => setAdding((v) => !v)} data-testid="claim-add-open">
                  {adding ? "Close" : "Enter a claim"}
                </button>
              </div>
            )}
            <LdStatus a={a} testId="claim" />
            {adding ? (
              <ClaimForm
                brand={brand}
                busy={a.busy}
                onSubmit={(body) =>
                  a.run(async () => {
                    await trustApi.submit(body, ldKey("claim"));
                    setAdding(false);
                    claims.refresh();
                    return "Entered. Another person now reads it against the sources; until then the content does not use it.";
                  })
                }
              />
            ) : null}
            {items.length === 0 ? (
              <EmptyState icon="file" title="No claims yet." testId="claims-empty">
                Enter the first statement the content should be able to rely on.
              </EmptyState>
            ) : (
              items.map((c) => (
                <ClaimCard
                  key={c.claim_id}
                  c={c}
                  busy={a.busy}
                  onAsk={(decision) => {
                    setChecked([]);
                    setAsk({ claim: c, decision });
                  }}
                />
              ))
            )}
            {ask ? (
              <ReasonDialog
                title={`${CLAIM_ACTION[ask.decision].button}: "${ask.claim.statement.slice(0, 90)}"`}
                confirmLabel={CLAIM_ACTION[ask.decision].button}
                tone={CLAIM_ACTION[ask.decision].tone}
                busy={a.busy}
                reasonLabel="Your reason (kept with the claim)"
                confirmDisabled={needsChecks && checked.length < 3}
                testId="claim-dialog"
                onCancel={() => setAsk(null)}
                onConfirm={(note) => {
                  const { claim, decision } = ask;
                  setAsk(null);
                  a.run(async () => {
                    await trustApi.decide(claim.claim_id, { brand_id: brand, decision, note, checked }, ldKey("claim-decision"));
                    claims.refresh();
                    return `${CLAIM_ACTION[decision].done}. ${CLAIM_ACTION[decision].explain}`;
                  });
                }}
              >
                <p>{CLAIM_ACTION[ask.decision].explain}</p>
                {needsChecks
                  ? (Object.keys(CHECK_TEXT) as (keyof typeof CHECK_TEXT)[]).map((key) => (
                      <label key={key} className="check-row">
                        <input
                          type="checkbox"
                          checked={checked.includes(key)}
                          onChange={(e) => setChecked((cur) => (e.target.checked ? [...cur, key] : cur.filter((x) => x !== key)))}
                          data-testid={`claim-check-${key}`}
                        />{" "}
                        {CHECK_TEXT[key]}
                      </label>
                    ))
                  : null}
              </ReasonDialog>
            ) : null}
          </div>
        );
      }}
    </ResourceGate>
  );
}

function ClaimCard({ c, busy, onAsk }: { c: ClaimOut; busy: boolean; onAsk: (d: ClaimDecision) => void }) {
  const s = CLAIM_STATE[c.state];
  return (
    <section className="card" data-testid="claim-card" data-state={c.state}>
      <div className="card-head">
        <div>
          <h2>{c.statement}</h2>
          <p className="small muted">
            {CLAIM_KIND[c.kind]}
            {c.jurisdiction ? ` · holds for ${c.jurisdiction}` : ""}
            {c.expires_at ? ` · until ${formatUtc(c.expires_at)}` : ""} · entered by {c.submitted_by}, {formatUtc(c.submitted_at)}
          </p>
        </div>
        <ToneBadge tone={s.tone} testId="claim-state">
          {s.text}
        </ToneBadge>
      </div>
      <div className="card-body stack">
        <ul className="stack" style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid="claim-sources">
          {c.sources.map((x) => (
            <li key={`${x.title}|${x.quote}`}>
              {x.url ? (
                <a href={x.url} target="_blank" rel="noreferrer noopener">
                  {x.title}
                </a>
              ) : (
                <strong>{x.title}</strong>
              )}
              {x.published_on ? <span className="small muted"> · {x.published_on}</span> : null}
              <br />
              <q>{x.quote}</q>
            </li>
          ))}
        </ul>
        {c.calculation ? (
          <p className="small">
            Calculation, done again by the system: {c.calculation.expression} = {c.calculation.result}
          </p>
        ) : null}
        {c.decisions.length ? (
          <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid="claim-history">
            {c.decisions.map((d) => (
              <li key={`${d.decision}|${d.decided_at}`}>
                {CLAIM_ACTION[d.decision].done} by {d.actor_id}, {formatUtc(d.decided_at)}: {d.note}
              </li>
            ))}
          </ul>
        ) : null}
        <p className="small muted" data-testid="claim-use">
          Used by {c.used_by} {c.used_by === 1 ? "run" : "runs"}
          {c.waiting ? ` · ${c.waiting} ${c.waiting === 1 ? "waits" : "wait"} because of it` : ""}
        </p>
        {c.options.length ? (
          <div className="btn-row">
            {c.options.map((d) => (
              <button key={d} type="button" className={`btn btn-sm btn-${CLAIM_ACTION[d].tone}`} disabled={busy} onClick={() => onAsk(d)} data-testid={`claim-${d}`}>
                {CLAIM_ACTION[d].button}
              </button>
            ))}
          </div>
        ) : null}
      </div>
    </section>
  );
}

interface SourceRow {
  title: string;
  url: string;
  published_on: string;
  quote: string;
}
const EMPTY: SourceRow = { title: "", url: "", published_on: "", quote: "" };

function ClaimForm({ brand, busy, onSubmit }: { brand: string; busy: boolean; onSubmit: (b: ClaimIn) => void }) {
  const id = useId();
  const [statement, setStatement] = useState("");
  const [kind, setKind] = useState<ClaimIn["kind"]>("fact");
  const [topic, setTopic] = useState("");
  const [place, setPlace] = useState("");
  const [until, setUntil] = useState("");
  const [calc, setCalc] = useState({ expression: "", result: "" });
  const [rows, setRows] = useState<SourceRow[]>([{ ...EMPTY }, { ...EMPTY }]);
  const set = (i: number, k: keyof SourceRow, v: string) => setRows((cur) => cur.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const errors: string[] = [];
  if (statement.trim().length < 10) errors.push("Statement: at least 10 characters.");
  rows.forEach((r, i) => {
    if (r.title.trim().length < 3) errors.push(`Source ${i + 1}: who says it?`);
    if (r.url && !/^https?:\/\/[^\s/]+\.\S+$/.test(r.url.trim())) errors.push(`Source ${i + 1}: the address starts with https://`);
    if (r.quote.trim().length < 10) errors.push(`Source ${i + 1}: copy the words that support the statement.`);
  });
  if (kind === "regulated" && (place.trim().length < 2 || !until)) errors.push("A regulated statement needs the country it holds for and an end date (one year at the latest).");
  if (calc.expression.trim() && !/^-?\d+(\.\d+)?$/.test(calc.result.trim())) errors.push("Calculation: enter its result as a number.");
  return (
    <form
      className="card card-body stack"
      data-testid="claim-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (errors.length) return;
        onSubmit({
          brand_id: brand,
          statement: statement.trim(),
          kind,
          topic: topic.trim().length >= 3 ? topic.trim() : null,
          jurisdiction: place.trim() || null,
          expires_at: until ? `${until}T23:59:59.000Z` : null,
          calculation: calc.expression.trim() ? { expression: calc.expression.trim(), result: calc.result.trim() } : null,
          sources: rows.map((r) => ({ title: r.title.trim(), url: r.url.trim() || null, published_on: r.published_on || null, quote: r.quote.trim() })),
        });
      }}
    >
      <div className="form-grid">
        <div className="field span-2">
          <label htmlFor={`${id}-s`}>Statement</label>
          <textarea id={`${id}-s`} className="textarea" maxLength={500} value={statement} onChange={(e) => setStatement(e.target.value)} data-testid="claim-statement" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-k`}>What it is</label>
          <select id={`${id}-k`} className="select" value={kind} onChange={(e) => setKind(e.target.value as ClaimIn["kind"])} data-testid="claim-kind">
            {Object.entries(CLAIM_KIND).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-t`}>Topic it belongs to (optional)</label>
          <input id={`${id}-t`} className="input" maxLength={200} value={topic} onChange={(e) => setTopic(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-p`}>Country it holds for{kind === "regulated" ? "" : " (optional)"}</label>
          <input id={`${id}-p`} className="input" maxLength={80} value={place} onChange={(e) => setPlace(e.target.value)} data-testid="claim-place" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-u`}>Counts until{kind === "regulated" ? "" : " (optional)"}</label>
          <input id={`${id}-u`} className="input" type="date" value={until} onChange={(e) => setUntil(e.target.value)} data-testid="claim-until" />
        </div>
        {rows.map((r, i) => (
          <fieldset key={i} className="field span-2" data-testid="claim-source">
            <legend>Source {i + 1}</legend>
            <div className="form-grid">
              <input className="input" aria-label={`Source ${i + 1}: who says it`} placeholder="Who says it" maxLength={200} value={r.title} onChange={(e) => set(i, "title", e.target.value)} />
              <input className="input" aria-label={`Source ${i + 1}: address`} placeholder="https://… (optional)" maxLength={500} value={r.url} onChange={(e) => set(i, "url", e.target.value)} />
              <input className="input" aria-label={`Source ${i + 1}: date`} type="date" value={r.published_on} onChange={(e) => set(i, "published_on", e.target.value)} />
              <textarea className="textarea span-2" aria-label={`Source ${i + 1}: its words`} placeholder="The words that support the statement" maxLength={1000} value={r.quote} onChange={(e) => set(i, "quote", e.target.value)} />
            </div>
            {rows.length > 2 ? (
              <button type="button" className="btn btn-sm" onClick={() => setRows((cur) => cur.filter((_, j) => j !== i))}>
                Remove source {i + 1}
              </button>
            ) : null}
          </fieldset>
        ))}
        <div className="field">
          <label htmlFor={`${id}-c`}>Calculation (when the figure is worked out)</label>
          <input id={`${id}-c`} className="input" placeholder="(12 - 10) / 10 * 100" maxLength={200} value={calc.expression} onChange={(e) => setCalc({ ...calc, expression: e.target.value })} data-testid="claim-calc" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-r`}>Its result</label>
          <input id={`${id}-r`} className="input" inputMode="decimal" value={calc.result} onChange={(e) => setCalc({ ...calc, result: e.target.value })} data-testid="claim-calc-result" />
        </div>
      </div>
      <FormErrors errors={errors} testId="claim-errors" />
      <div className="btn-row">
        <button type="button" className="btn btn-sm" disabled={rows.length >= 10} onClick={() => setRows((cur) => [...cur, { ...EMPTY }])}>
          Add another source
        </button>
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || errors.length > 0} data-testid="claim-submit">
          {busy ? "Checking…" : "Enter the claim"}
        </button>
      </div>
    </form>
  );
}

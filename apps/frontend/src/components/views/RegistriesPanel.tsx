"use client";

/**
 * Final mission FM-6: consent / destination / link-rule registries on /policy (GET|POST
 * /sandbox/v1/registries/{registry}/entries, POST .../{entry_id}/review). Append-only history; a RECORD counts only when
 * ACTIVE (approved by a different human sandbox_approver). Controls are disabled with the reason when this principal
 * lacks the role (lib/roles.ts) or the entry cannot be reviewed; the backend still authorizes every request.
 * Offline the form stays editable so validation can be checked; submitting is disabled. Nothing is published.
 */
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { RegistryEntryList, RegistryEntryView } from "../../contracts/generated";
import { EMPTY_REGISTRY_DRAFT, FIXED_SUBJECT, PAGE_FORMS, REGISTRIES, REGISTRY_STATUS_TEXT, registriesApi, registryBody, registryDraftErrors, reviewBlock, type RegistryDraft, type RegistryName } from "../../lib/registries-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { OwnRecordsOnly, useClientRead } from "../ClientReadGate";
import { ConnectionError } from "../ConnectionError";
import { RoleNote } from "../m37/common";
import { SyntheticLabel } from "../SyntheticLabel";
import { EmptyState, LoadingState, Notice, StatusBadge } from "../ui/primitives";
import { YT_METRIC_LABEL } from "../../lib/publishing-client";
import { MeasuringFields } from "../m44/MeasuringFields";
import { FormErrors, errText, newKey, useActorRoles, usePropertyLimit, WHOLE_BRAND, YOUR_PROPERTY } from "../forms/shared";

const EMPTY: RegistryEntryList = { items: [], next_cursor: null };

function valueText(e: RegistryEntryView): string {
  if (e.action === "REVOKE") return "revoked";
  return Object.entries(e.value)
    .filter(([, v]) => v !== null)
    .map(([k, v]) => `${humanize(k)}: ${String(v)}`)
    .join(" · ");
}

/** What depends on the entry: a revocation stops all of it at once. */
function usedText(u: NonNullable<RegistryEntryView["used_by"]>): string {
  const parts = [
    [u.published, "published"],
    [u.waiting, "waiting to be published"],
    [u.journeys, u.journeys === 1 ? "journey" : "journeys"],
    [u.sources, u.sources === 1 ? "source" : "sources"],
  ].filter(([n]) => n !== 0);
  return parts.length ? `Used by: ${parts.map(([n, w]) => `${n} ${w}`).join(", ")}` : "Not used yet";
}

function EntryRow({ e, reviewerBlock, onDone }: { e: RegistryEntryView; reviewerBlock: string | null; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const block = reviewBlock(e, reviewerBlock);
  async function decide(decision: "approve" | "reject") {
    setBusy(true);
    setError(null);
    try {
      await registriesApi.review(e.registry, e.entry_id, { decision, brand_id: null, note: null }, newKey());
      onDone();
    } catch (x) {
      setError(errText(x));
    } finally {
      setBusy(false);
    }
  }
  return (
    <tr data-testid="registry-entry" data-status={e.status} data-entry-id={e.entry_id}>
      <th scope="row">
        <code title={e.subject_key}>{e.subject_key.length > 48 ? `${e.subject_key.slice(0, 48)}…` : e.subject_key}</code>
      </th>
      <td data-label="Entry">
        <div style={{ overflowWrap: "anywhere" }}>
          {e.action} · {valueText(e)} {e.synthetic && <SyntheticLabel />}
          {e.used_by ? (
            <div className="muted small" data-testid="registry-used-by">
              {usedText(e.used_by)}
            </div>
          ) : null}
        </div>
      </td>
      <td data-label="Status">
        <div>
          <StatusBadge value={e.status} />
          <div className="muted small">{REGISTRY_STATUS_TEXT[e.status]}</div>
        </div>
      </td>
      <td className="small" data-label="Author">
        <div style={{ overflowWrap: "anywhere" }}>
          {e.author_id} ({e.author_role})
          <div className="muted">
            <time dateTime={e.created_at}>{formatUtc(e.created_at)}</time> · <code title={e.entry_sha256}>{shortId(e.entry_sha256)}</code>
          </div>
        </div>
      </td>
      <td data-label="Review">
        {e.status === "PENDING_REVIEW" ? (
          <div className="stack">
            <div className="btn-row">
              <button type="button" className="btn btn-sm" disabled={busy || block !== null} onClick={() => decide("approve")} data-testid="registry-approve">
                Approve
              </button>
              <button type="button" className="btn btn-sm" disabled={busy || block !== null} onClick={() => decide("reject")} data-testid="registry-reject">
                Reject
              </button>
            </div>
            {block && <span className="muted small" data-testid="registry-review-block">{block}</span>}
            {error && <span className="small" role="alert">{error}</span>}
          </div>
        ) : (
          <span className="muted small">{e.review ? `${e.review.decision} by ${e.review.reviewer_id}` : "No review"}</span>
        )}
      </td>
    </tr>
  );
}

function EntryForm({ registry, brandId, offline, authorBlock, onDone }: { registry: RegistryName; brandId: string; offline: boolean; authorBlock: string | null; onDone: () => void }) {
  const id = useId();
  const [d, setD] = useState<RegistryDraft>({ registry, ...EMPTY_REGISTRY_DRAFT });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<RegistryEntryView | null>(null);
  const draft = { ...d, registry, subject: FIXED_SUBJECT[registry] ?? d.subject };
  const errors = registryDraftErrors(draft);
  const meta = REGISTRIES.find((r) => r.id === registry)!;
  const set = (p: Partial<RegistryDraft>) => setD((x) => ({ ...x, ...p }));
  const disabledReason = offline ? "This is not possible in the offline demonstration." : authorBlock;
  async function submit(ev: React.FormEvent) {
    ev.preventDefault();
    if (errors.length || disabledReason) return;
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      setDone(await registriesApi.create(registry, registryBody(draft, brandId), newKey()));
      onDone();
    } catch (x) {
      setError(errText(x));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="stack" onSubmit={submit} data-testid="registry-form" data-registry={registry}>
      <div className="grid grid-2">
        <div className="field">
          <label htmlFor={`${id}-action`}>Action</label>
          <select id={`${id}-action`} className="select" value={d.action} onChange={(e) => set({ action: e.target.value as RegistryDraft["action"] })} data-testid="registry-action">
            <option value="RECORD">Record</option>
            <option value="REVOKE">Revoke (applies at once)</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-subject`}>{meta.subject}</label>
          {registry === "metric" ? (
            <select id={`${id}-subject`} className="select" value={d.subject} onChange={(e) => set({ subject: e.target.value })} data-testid="registry-subject">
              <option value="">Choose a figure</option>
              {Object.entries(YT_METRIC_LABEL).map(([k, t]) => <option key={k} value={`youtube:${k}`}>YouTube: {t}</option>)}
            </select>
          ) : (
            <input id={`${id}-subject`} className="input" maxLength={500} value={draft.subject} readOnly={registry in FIXED_SUBJECT} onChange={(e) => set({ subject: e.target.value })} data-testid="registry-subject" />
          )}
        </div>
        {d.action === "RECORD" && registry === "consent" && (
          <>
            <div className="field">
              <label htmlFor={`${id}-basis`}>Lawful basis</label>
              <input id={`${id}-basis`} className="input" maxLength={200} value={d.basis} onChange={(e) => set({ basis: e.target.value })} data-testid="registry-basis" />
            </div>
            <div className="field">
              <label htmlFor={`${id}-purpose`}>Purpose</label>
              <input id={`${id}-purpose`} className="input" maxLength={200} value={d.purpose} onChange={(e) => set({ purpose: e.target.value })} data-testid="registry-purpose" />
            </div>
            <label className="check-row">
              <input type="checkbox" checked={d.pages} onChange={(e) => set({ pages: e.target.checked })} data-testid="registry-consent-pages" />
              <span>
                Visitors also agree that it is counted which registered pages they open in one visit
                <span className="field-hint" style={{ display: "block" }}>Without this, a website that reports pages is refused. Whether somebody comes back another day is never recorded.</span>
              </span>
            </label>
          </>
        )}
        {d.action === "RECORD" && registry === "destination" && (
          <>
            <div className="field">
              <label htmlFor={`${id}-for`}>What the page is for (optional)</label>
              <input id={`${id}-for`} className="input" maxLength={200} value={d.purpose} onChange={(e) => set({ purpose: e.target.value })} placeholder="For example: course about risk" data-testid="registry-page-purpose" />
            </div>
            <label className="field">
              <span>Languages of the texts it may stand in (empty: every)</span>
              <input className="input" maxLength={60} value={d.languages} placeholder="For example: en, hi" onChange={(e) => set({ languages: e.target.value })} data-testid="registry-page-languages" />
            </label>
            <label className="field">
              <span>Platform it may stand on</span>
              <select className="select" value={d.platforms} onChange={(e) => set({ platforms: e.target.value as RegistryDraft["platforms"] })} data-testid="registry-page-platforms">
                <option value="">Every platform</option>
                <option value="whatsapp">WhatsApp only</option>
                <option value="youtube">YouTube only</option>
              </select>
            </label>
            <label className="field">
              <span>Page that takes its place (optional, registered itself)</span>
              <input className="input" maxLength={500} value={d.replacement} onChange={(e) => set({ replacement: e.target.value })} data-testid="registry-page-replacement" />
            </label>
            <label className="row">
              <input type="checkbox" checked={d.regulated} onChange={(e) => set({ regulated: e.target.checked })} /> Regulated destination
            </label>
            <label className="field">
              <span>Notice that has to stand on the page</span>
              <textarea className="input" rows={3} maxLength={500} value={d.notice} onChange={(e) => set({ notice: e.target.value })} placeholder="Exactly as it stands there: who runs the page and what it earns" data-testid="registry-page-notice" />
              <span className="field-hint">The page is read with every check of the link. Real posts wait until these words stand visibly on it.</span>
            </label>
            <fieldset className="field">
              <legend>What forms on the page may ask for (nothing ticked: none of these)</legend>
              {PAGE_FORMS.map((f) => (
                <label key={f.id} className="row">
                  <input type="checkbox" checked={d.forms.includes(f.id)} onChange={(e) => set({ forms: e.target.checked ? [...d.forms, f.id] : d.forms.filter((x) => x !== f.id) })} data-testid={`registry-form-${f.id}`} /> {f.label}
                </label>
              ))}
            </fieldset>
          </>
        )}
        {d.action === "RECORD" && registry === "link_rule" && (
          <label className="row">
            <input type="checkbox" checked={d.linksAllowed} onChange={(e) => set({ linksAllowed: e.target.checked })} /> Links allowed on this platform
          </label>
        )}
        {d.action === "RECORD" && registry === "metric" &&
          ([["title", "Short name", 60], ["counts", "What it counts", 300], ["countWindow", "Which days it covers (optional)", 100], ["sourceUrl", "Where the platform describes it (https)", 500], ["numerator", "For a rate: what is divided", 200], ["denominator", "For a rate: what it is divided by", 200], ["refresh", "How often the platform renews it (optional)", 200], ["splitBy", "How it can be split (optional)", 200], ["permission", "The right it needs (optional)", 200]] as const).map(([k, label, max]) => (
            <label key={k} className="field">
              <span>{label}</span>
              <input className="input" maxLength={max} value={d[k]} onChange={(e) => set({ [k]: e.target.value })} data-testid={`registry-${k}`} />
            </label>
          ))}
        {d.action === "RECORD" && registry === "visit_rule" &&
          ([["title", "Short name", 60, "For example: Read the page"], ["counts", "What has to happen on the page", 300, "For example: open for 30 seconds and read to the end"]] as const).map(([k, label, max, example]) => (
            <label key={k} className="field">
              <span>{label}</span>
              <input className="input" maxLength={max} value={d[k]} placeholder={example} onChange={(e) => set({ [k]: e.target.value })} data-testid={`registry-${k}`} />
            </label>
          ))}
        {d.action === "RECORD" && !offline && brandId && (registry === "callback_source" || registry === "journey") && <MeasuringFields kind={registry} brandId={brandId} d={d} set={set} />}
        <div className="field">
          <label htmlFor={`${id}-note`}>Note (optional)</label>
          <input id={`${id}-note`} className="input" maxLength={1000} value={d.note} onChange={(e) => set({ note: e.target.value })} />
        </div>
      </div>
      <p className="muted small">{meta.hint} A recorded entry waits for a second person who may approve; it never publishes anything.</p>
      <FormErrors errors={errors} testId="registry-errors" />
      <div className="btn-row">
        <button type="submit" className="btn btn-primary" disabled={busy || errors.length > 0 || disabledReason !== null} data-testid="registry-submit">
          {busy ? "Recording…" : d.action === "RECORD" ? "Record entry" : "Revoke subject"}
        </button>
      </div>
      {disabledReason && <p className="muted small" data-testid="registry-submit-block">{disabledReason}</p>}
      {error && <Notice tone="bad">{error}</Notice>}
      {done && (
        <Notice tone="ok">
          <span role="status" data-testid="registry-recorded">
            {done.action === "REVOKE" ? "Withdrawn" : "Recorded"}: <code>{done.subject_key}</code>. {REGISTRY_STATUS_TEXT[done.status]}.
          </span>
        </Notice>
      )}
    </form>
  );
}

function ConnectedEntries({ registry, brandId, reviewerBlock }: { registry: RegistryName; brandId: string; reviewerBlock: string | null }) {
  const tenant = useClientRead()?.tenant_id ?? null;
  const load = useCallback(() => (brandId ? registriesApi.entries(registry, brandId, tenant) : Promise.resolve(EMPTY)), [registry, brandId, tenant]);
  const s = useSandbox<RegistryEntryList>("connected-sandbox", load);
  if (s.state.status === "error" && s.state.error) return <ConnectionError error={s.state.error} onRetry={s.retry} />;
  if (!s.state.data) return <LoadingState label="Loading registry entries…" rows={2} />;
  if (s.state.data.items.length === 0)
    return (
      <EmptyState icon="file" title="No entries yet" testId="registry-empty">
        Nothing is recorded for this brand. What is missing here counts as not allowed.
      </EmptyState>
    );
  return (
    <div className="table-wrap">
      <table className="data-table" data-testid="registry-entries">
        <thead>
          <tr>
            <th scope="col">Subject</th>
            <th scope="col">Entry</th>
            <th scope="col">Status</th>
            <th scope="col">Author</th>
            <th scope="col">Review</th>
          </tr>
        </thead>
        <tbody>
          {s.state.data.items.map((e) => (
            <EntryRow key={e.entry_id} e={e} reviewerBlock={reviewerBlock} onDone={s.refresh} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function RegistriesPanel({ mode, brandId }: { mode: ApiMode; brandId: string }) {
  const offline = mode === "offline-demo";
  const [registry, setRegistry] = useState<RegistryName>("consent");
  const [nonce, setNonce] = useState(0);
  const roles = useActorRoles(mode);
  const limited = usePropertyLimit(mode, WHOLE_BRAND);
  const ofProperty = registry === "journey"; // a journey belongs to the property of its publication
  const authorBlock = roleBlock(roles, ROLE_REQUIREMENTS.registryAuthor) ?? (ofProperty ? null : limited);
  const reading = useClientRead();
  const reviewerBlock = reading ? "Only the client's own team decides here." : roleBlock(roles, ROLE_REQUIREMENTS.registryReviewer);
  return (
    <section className="card" data-testid="registries-panel">
      <div className="card-head">
        <div>
          <h2>Consent, pages, link rules, sources, journeys, visits and figures</h2>
          <p>A publication links only to a page that is registered here. An entry counts when another person has approved it; a revocation applies at once.</p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="chip-row" role="tablist" aria-label="Registry">
          {REGISTRIES.map((r) => (
            <button key={r.id} type="button" role="tab" aria-selected={registry === r.id} className={`btn btn-sm${registry === r.id ? " btn-primary" : ""}`} onClick={() => setRegistry(r.id)} data-testid={`registry-tab-${r.id}`}>
              {r.title}
            </button>
          ))}
        </div>
        {offline ? (
          <Notice tone="warn">The offline demonstration has no entries.</Notice>
        ) : (
          <ConnectedEntries key={`${registry}-${brandId}-${nonce}`} registry={registry} brandId={brandId} reviewerBlock={reviewerBlock} />
        )}
        <OwnRecordsOnly>
          <RoleNote reason={ofProperty && limited ? YOUR_PROPERTY : null} testId="registry-property" />
          <EntryForm key={`${registry}-${brandId}`} registry={registry} brandId={brandId} offline={offline} authorBlock={authorBlock} onDone={() => setNonce((n) => n + 1)} />
        </OwnRecordsOnly>
      </div>
    </section>
  );
}

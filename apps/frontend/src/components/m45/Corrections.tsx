"use client";

/**
 * Mission 45 (T08): a mistake found in a piece. Recording it stops what was not sent and lists everything that depends on the piece.
 * What is already public can only be changed by a person on the platform: the list says so and asks when they saw the result.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { CorrectionIn, CorrectionItem, CorrectionList, CorrectionOut, CorrectionWaiting } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { passportApi } from "../../lib/passport-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ChooseClient, ConnectedOnly, ReasonDialog, RoleNote, ScopeBar, useAction, useWorkspaceScope } from "../m37/common";
import { SectionGate } from "../m41/common";
import { AppName } from "../shell/Look";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";

const ITEM: Record<CorrectionItem["state"], { label: string; badge: string }> = {
  open: { label: "To do", badge: "badge-warn" },
  stopped: { label: "Stopped by itself", badge: "badge-ok" },
  done: { label: "Done", badge: "badge-ok" },
  not_needed: { label: "Not needed", badge: "badge-neutral" },
};

/** A local time of the browser as the exact moment the backend keeps. */
export const localMoment = (v: string): string | null => {
  const d = new Date(v);
  return v && !Number.isNaN(d.getTime()) ? d.toISOString() : null;
};

function ItemDialog({ c, x, needed, onClose, onDone }: { c: CorrectionOut; x: CorrectionItem; needed: boolean; onClose: () => void; onDone: () => void }) {
  const a = useAction();
  const id = useId();
  const [seen, setSeen] = useState("");
  const [proof, setProof] = useState("");
  const place = x.kind === "published";
  return (
    <ReasonDialog
      title={needed ? (place ? "It is gone or changed on the platform" : "This point is done") : "This point is not needed"}
      confirmLabel="Save"
      busy={a.busy}
      minLength={5}
      reasonLabel={needed ? "What you did or saw" : "Why nothing has to change"}
      confirmDisabled={place && (!localMoment(seen) || proof.trim().length < 3)}
      onCancel={onClose}
      testId="correction-item-dialog"
      onConfirm={(note) =>
        void a
          .run(async () => {
            await passportApi.correctionItem(c.correction_id, x.item_id, { note, needed, observed_at: place ? localMoment(seen) : null, evidence: place ? proof.trim() : null });
          })
          .then((ok) => ok && onDone())
      }
    >
      <p className="small" style={{ margin: 0 }}>
        {x.label}
        {x.link ? (
          <>
            {" "}
            <a href={x.link} target="_blank" rel="noreferrer">
              Open it
            </a>
          </>
        ) : null}
      </p>
      {place ? (
        <div className="field">
          <label htmlFor={id}>When did you see it on the platform?</label>
          <input id={id} className="input" type="datetime-local" value={seen} onChange={(e) => setSeen(e.target.value)} data-testid="correction-seen-at" />
          <span className="field-hint"><AppName /> cannot take anything down. Do it on the platform first, then look at the public page.</span>
          <label htmlFor={`${id}-e`}>Where is the proof kept?</label>
          <input id={`${id}-e`} className="input" maxLength={500} value={proof} onChange={(e) => setProof(e.target.value)} placeholder="Name of the screenshot, or a link" data-testid="correction-evidence" />
        </div>
      ) : null}
      <ActionStatus a={a} testId="correction-item" />
    </ReasonDialog>
  );
}

const HELD: Record<CorrectionWaiting["state"], [string, string]> = { waiting: ["Needs a new approval", "badge-warn"], approved_again: ["Approved again", "badge-ok"], refused: ["Refused", "badge-neutral"] };

/** What was approved before a mistake was found. Each piece is looked at and approved again on its own page. */
function HeldPieces({ rows, tenant }: { rows: readonly CorrectionWaiting[]; tenant: string | null }) {
  return (
    <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0, gap: "0.4rem" }} data-testid="correction-waiting">
      {rows.map((w) => (
        <li key={w.approval_id} className="row small" style={{ gap: "0.5rem", flexWrap: "wrap" }} data-testid="held-piece" data-state={w.state}>
          <span className={`badge ${HELD[w.state][1]}`}>{HELD[w.state][0]}</span>
          {w.content_id ? <Link href={contentHref(w.content_id, tenant, null, w.native ? "platforms" : undefined)}>{w.title}</Link> : <Link href="/approvals">{w.title}</Link>}
        </li>
      ))}
    </ul>
  );
}

const span = (m: number) => (m < 60 ? `${m} min` : m < 2880 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${Math.floor(m / 1440)} days`);

/** From the record of the mistake. What nobody wrote down stays unknown; it is never shown as 0. */
function tookText(c: CorrectionOut): string {
  const t = c.times;
  const seen = !t.public_places
    ? "Nothing of it was public."
    : t.minutes_public_after !== null
      ? `Gone or changed on every platform after ${span(t.minutes_public_after)}.`
      : `Seen gone or changed at ${t.seen_changed} of ${t.public_places} public ${t.public_places === 1 ? "place" : "places"}.`;
  return `What was not sent yet stopped at once. ${seen}${t.minutes_until_closed !== null ? ` Closed after ${span(t.minutes_until_closed)}.` : ""}`;
}

export function CorrectionCard({ c, tenant, onChange, showPiece = false }: { c: CorrectionOut; tenant: string | null; onChange: () => void; showPiece?: boolean }) {
  const a = useAction();
  const [item, setItem] = useState<{ x: CorrectionItem; needed: boolean } | null>(null);
  const [closing, setClosing] = useState(false);
  return (
    <article className="card" data-testid="correction" data-state={c.state} data-id={c.correction_id}>
      <div className="card-head">
        <h3 style={{ margin: 0 }}>
          {c.kind_label} <span className={`badge ${c.state === "open" ? "badge-warn" : "badge-ok"}`}>{c.state === "open" ? "Open" : "Closed"}</span>
        </h3>
        <span className="small muted">
          Version {c.content_version} · {formatUtc(c.opened_at)}
        </span>
      </div>
      <div className="card-body stack">
        <dl className="kv">
          <dt>What is wrong</dt>
          <dd>{c.what_is_wrong}</dd>
          <dt>{c.remedy === "correct" ? "What is right" : "Decision"}</dt>
          <dd>{c.remedy === "correct" ? c.what_is_right : "The piece is taken back. No corrected version is made."}</dd>
          <dt>How long it took</dt>
          <dd data-testid="correction-times">{tookText(c)}</dd>
          {c.closed_note ? (
            <>
              <dt>Closed</dt>
              <dd>
                {c.closed_note} ({c.closed_at ? formatUtc(c.closed_at) : ""})
              </dd>
            </>
          ) : null}
        </dl>
        {showPiece && !c.content_id.startsWith("nv-") ? (
          <Link className="small" href={contentHref(c.content_id, tenant)} data-testid="correction-piece">
            Open the piece
          </Link>
        ) : null}
        <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0, gap: "0.6rem" }} data-testid="correction-items">
          {c.items.map((x) => (
            <li key={x.item_id} data-testid="correction-item" data-kind={x.kind} data-state={x.state}>
              <span className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
                <span className={`badge ${ITEM[x.state].badge}`}>{ITEM[x.state].label}</span>
                <span className="small">{x.link ? <a href={x.link} target="_blank" rel="noreferrer">{x.label}</a> : x.label}</span>
                {x.state === "open" ? <strong className="small">{x.todo_label}</strong> : null}
              </span>
              {x.note ? (
                <span className="small muted" style={{ display: "block" }}>
                  {x.note}
                  {x.observed_at ? ` · seen ${formatUtc(x.observed_at)}` : ""}
                  {x.evidence ? ` · proof: ${x.evidence}` : ""}
                </span>
              ) : null}
              {x.state === "open" && c.can_act ? (
                <span className="btn-row" style={{ marginTop: "0.3rem" }}>
                  <button type="button" className="btn btn-sm" onClick={() => setItem({ x, needed: true })} data-testid="correction-item-done">
                    Done
                  </button>
                  {x.kind !== "published" ? (
                    <button type="button" className="btn btn-sm" onClick={() => setItem({ x, needed: false })} data-testid="correction-item-skip">
                      Not needed
                    </button>
                  ) : null}
                </span>
              ) : null}
            </li>
          ))}
        </ul>
        {c.waiting.length ? (
          <div className="stack" style={{ gap: "0.4rem" }}>
            <strong className="small">Pieces of the same place that were approved and not sent</strong>
            <HeldPieces rows={c.waiting} tenant={tenant} />
          </div>
        ) : null}
        {c.state === "open" ? (
          <div>
            <button type="button" className="btn btn-primary" disabled={!!c.close_blocked} onClick={() => setClosing(true)} data-testid="correction-close">
              Close the correction
            </button>
            <RoleNote reason={c.close_blocked} testId="correction-close-why" />
          </div>
        ) : null}
        {item ? (
          <ItemDialog
            key={item.x.item_id}
            c={c}
            x={item.x}
            needed={item.needed}
            onClose={() => setItem(null)}
            onDone={() => {
              setItem(null);
              onChange();
            }}
          />
        ) : null}
        {closing ? (
          <ReasonDialog
            title="Close the correction"
            confirmLabel="Close it"
            busy={a.busy}
            minLength={5}
            reasonLabel="What you checked"
            onCancel={() => setClosing(false)}
            testId="correction-close-dialog"
            onConfirm={(note) =>
              void a
                .run(async () => {
                  await passportApi.closeCorrection(c.correction_id, note);
                })
                .then((ok) => {
                  if (!ok) return;
                  setClosing(false);
                  onChange();
                })
            }
          >
            <ActionStatus a={a} testId="correction-close" />
          </ReasonDialog>
        ) : null}
      </div>
    </article>
  );
}

function OpenForm({ contentId, kinds, onDone }: { contentId: string; kinds: CorrectionList["kinds"]; onDone: () => void }) {
  const a = useAction();
  const id = useId();
  const [f, setF] = useState<{ kind: string; remedy: CorrectionIn["remedy"]; wrong: string; right: string }>({ kind: "wrong_fact", remedy: "correct", wrong: "", right: "" });
  const ready = f.wrong.trim().length >= 5 && (f.remedy === "withdraw" || f.right.trim().length > 0);
  return (
    <form
      className="stack"
      data-testid="correction-form"
      onSubmit={(e) => {
        e.preventDefault();
        void a
          .run(async () => {
            await passportApi.openCorrection(contentId, {
              kind: f.kind as CorrectionIn["kind"],
              remedy: f.remedy,
              what_is_wrong: f.wrong.trim(),
              what_is_right: f.remedy === "correct" ? f.right.trim() : null,
            });
          })
          .then((ok) => ok && onDone());
      }}
    >
      <p className="small" style={{ margin: 0 }}>
        The approval of this piece ends at once, planned sending is cancelled, and every other piece of the same place that is approved and not sent yet needs a new approval.
      </p>
      <div className="toolbar">
        <div className="field">
          <label htmlFor={`${id}-k`}>What kind of mistake is it?</label>
          <select id={`${id}-k`} className="select" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })} data-testid="correction-kind">
            {kinds.map((k) => (
              <option key={k.key} value={k.key}>{k.label}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-r`}>What should happen?</label>
          <select id={`${id}-r`} className="select" value={f.remedy} onChange={(e) => setF({ ...f, remedy: e.target.value as CorrectionIn["remedy"] })} data-testid="correction-remedy">
            <option value="correct">Make a corrected version</option>
            <option value="withdraw">Take the piece back</option>
          </select>
        </div>
      </div>
      <div className="field">
        <label htmlFor={`${id}-w`}>What is wrong?</label>
        <textarea id={`${id}-w`} className="textarea" maxLength={2000} value={f.wrong} onChange={(e) => setF({ ...f, wrong: e.target.value })} data-testid="correction-wrong" />
      </div>
      {f.remedy === "correct" ? (
        <div className="field">
          <label htmlFor={`${id}-ri`}>What is right?</label>
          <textarea id={`${id}-ri`} className="textarea" maxLength={2000} value={f.right} onChange={(e) => setF({ ...f, right: e.target.value })} data-testid="correction-right" />
        </div>
      ) : null}
      <div>
        <button type="submit" className="btn btn-danger" disabled={!ready || a.busy} data-testid="correction-open">
          {a.busy ? "Working…" : "Record the mistake and stop everything"}
        </button>
      </div>
      <ActionStatus a={a} testId="correction-open" />
    </form>
  );
}

export function CorrectionPanel({ mode, contentId, tenant, onChange }: { mode: ApiMode; contentId: string; tenant: string | null; onChange: () => void }) {
  const load = useCallback(() => passportApi.corrections({ content_id: contentId, tenant_id: tenant ?? undefined }), [contentId, tenant]);
  const s = useSandbox<CorrectionList>(mode, load);
  const again = () => {
    s.refresh();
    onChange();
  };
  return (
    <div className="stack" data-testid="corrections">
      <SectionGate state={s.state} retry={s.retry} what="Corrections" testId="corrections-state">
        {(d) => (
          <>
            {d.items.map((c) => (
              <CorrectionCard key={c.correction_id} c={c} tenant={tenant} onChange={again} />
            ))}
            {d.items.some((c) => c.state === "open") ? (
              <Notice>
                A corrected version is written only from approved knowledge. Correct the wrong entry in the <Link href="/workspace?tab=knowledge">Knowledge base</Link> of the brand first (the passport names the entries), then request a new version of
                this piece and have it approved.
              </Notice>
            ) : (
              <section className="card">
                <div className="card-head">
                  <h2>Something is wrong with this piece</h2>
                </div>
                <div className="card-body">
                  {d.can_open ? <OpenForm contentId={contentId} kinds={d.kinds} onDone={again} /> : <RoleNote reason={d.why_not} testId="corrections-why-not" />}
                </div>
              </section>
            )}
          </>
        )}
      </SectionGate>
    </div>
  );
}

/** One list of everything that still waits for its new approval, over all corrections. */
function AllHeld({ items, tenant }: { items: readonly CorrectionOut[]; tenant: string | null }) {
  const rows = [...new Map(items.flatMap((c) => c.waiting).filter((w) => w.state === "waiting").map((w) => [w.approval_id, w])).values()];
  if (!rows.length) return null;
  return (
    <section className="card" data-testid="held-pieces" aria-labelledby="held-h">
      <div className="card-head">
        <h2 id="held-h">Waiting for a new approval ({rows.length})</h2>
      </div>
      <div className="card-body stack">
        <p className="small" style={{ margin: 0 }}>These pieces were approved before a mistake was found in another piece of the same place. Nothing of them is sent until a person has looked at each one again, also after the correction is closed.</p>
        <HeldPieces rows={rows} tenant={tenant} />
      </div>
    </section>
  );
}

/** Every correction of the client, open ones first. */
export function CorrectionsView({ mode }: { mode: ApiMode }) {
  const head = <PageHeader eyebrow="Content" title="Corrections" subtitle="Mistakes found in pieces, what they stopped, and what a person still has to take down or change." />;
  if (mode !== "connected-sandbox")
    return (
      <>
        {head}
        <ConnectedOnly what="This page" />
      </>
    );
  return (
    <>
      {head}
      <AllCorrections mode={mode} />
    </>
  );
}

function AllCorrections({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const { ready, brandId, tenantParam, tenantId } = scope;
  const load = useCallback(
    () => (ready && tenantId ? passportApi.corrections({ brand_id: brandId ?? undefined, tenant_id: tenantParam ?? undefined }) : new Promise<CorrectionList>(() => {})),
    [ready, brandId, tenantParam, tenantId],
  );
  const s = useSandbox<CorrectionList>(mode, load);
  return (
    <div className="stack">
      <ScopeBar scope={scope} />
      {scope.choose ? <ChooseClient /> : (
        <SectionGate state={s.state} retry={s.retry} what="Corrections" testId="corrections-state">
          {(d) =>
            d.items.length ? (
              <div className="stack" data-testid="corrections-list">
                <AllHeld items={d.items} tenant={tenantParam} />
                {d.items.map((c) => (
                  <CorrectionCard key={c.correction_id} c={c} tenant={tenantParam} onChange={s.refresh} showPiece />
                ))}
              </div>
            ) : (
              <div className="card">
                <EmptyState title="No corrections" testId="corrections-empty">
                  A mistake is recorded on the page of the piece, under &quot;Corrections&quot;.
                </EmptyState>
              </div>
            )
          }
        </SectionGate>
      )}
    </div>
  );
}

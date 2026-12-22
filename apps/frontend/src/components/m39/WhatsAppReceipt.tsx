"use client";

/**
 * WhatsApp manual placement receipt (Mission 39 lane G; RC4 manual admin work order). POST
 * /sandbox/v1/whatsapp/jobs/{job_id}/manual-receipt by a human publisher, synthetic only (live publishing OFF: a real
 * receipt is refused with LIVE_PUBLISHING_OFF). The job then needs Reconcile to reach PUBLISHED (synthetic).
 */
import { useState } from "react";
import { WA_ROLES, receiptErrors, whatsappApi } from "../../lib/whatsapp-client";
import { roleBlock } from "../../lib/roles";
import { ActionStatus, RoleNote, useAction } from "../m37/common";

function localNow(): string {
  const d = new Date(Date.now() - new Date().getTimezoneOffset() * 60_000);
  return d.toISOString().slice(0, 16);
}

export function WhatsAppReceipt({ jobId, assetSha256, roles, onDone }: { jobId: string; assetSha256: string; roles: string[] | null; onDone: () => void }) {
  const act = useAction();
  const [url, setUrl] = useState("");
  const [observed, setObserved] = useState(localNow);
  const [note, setNote] = useState("");
  const block = roleBlock(roles, WA_ROLES.receipt);
  const errors = receiptErrors({ url, observedAt: observed, note });
  return (
    <form
      className="stack"
      data-testid="wa-receipt"
      aria-labelledby={`wa-rc-${jobId}`}
      onSubmit={(e) => {
        e.preventDefault();
        if (errors.length || block) return;
        void act
          .run(async () => {
            const r = await whatsappApi.manualReceipt(jobId, {
              placement_url: url.trim(),
              observed_at: new Date(observed).toISOString(),
              asset_sha256: assetSha256,
              synthetic: true,
              note: note.trim() || null,
            });
            return `Receipt recorded (${r.state}${r.synthetic ? ", synthetic" : ""}). Reconcile the job to confirm it.`;
          })
          .then((ok) => {
            if (ok) onDone();
          });
      }}
    >
      <h3 id={`wa-rc-${jobId}`}>Manual placement receipt (WhatsApp work order)</h3>
      <p className="small">A human publisher posted the update by hand and records where it appeared. Sandbox receipts are synthetic; a real receipt is refused while live publishing is OFF.</p>
      <label className="field" htmlFor={`wa-rc-url-${jobId}`}>
        <span>Channel update URL</span>
        <input id={`wa-rc-url-${jobId}`} className="input" data-testid="wa-receipt-url" value={url} placeholder="https://whatsapp.com/channel/…" onChange={(e) => setUrl(e.target.value)} />
      </label>
      <label className="field" htmlFor={`wa-rc-at-${jobId}`}>
        <span>Observed at (your local time)</span>
        <input id={`wa-rc-at-${jobId}`} type="datetime-local" className="input" data-testid="wa-receipt-at" value={observed} onChange={(e) => setObserved(e.target.value)} />
      </label>
      <label className="field" htmlFor={`wa-rc-note-${jobId}`}>
        <span>Note (optional)</span>
        <input id={`wa-rc-note-${jobId}`} className="input" data-testid="wa-receipt-note" value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      <p className="small muted" data-testid="wa-receipt-hash">
        Asset hash (from the job): <code>{assetSha256}</code> · synthetic: yes (fixed)
      </p>
      {errors.length ? (
        <ul className="small" data-testid="wa-receipt-errors" aria-live="polite">
          {errors.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      <div className="btn-row">
        <button type="submit" className="btn btn-sm btn-primary" data-testid="wa-receipt-submit" disabled={act.busy || !!block || errors.length > 0}>
          Record synthetic receipt
        </button>
      </div>
      <RoleNote reason={block} testId="wa-receipt-role-note" />
      <ActionStatus a={act} testId="wa-receipt" />
    </form>
  );
}

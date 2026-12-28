"use client";

/**
 * /platform/media-store (Mission 47; beyond RC4; sandbox, pre-T00): the Super Admin connects the private second place of finished media once.
 * GET/POST /sandbox/v1/platform/media-store and POST …/stop. Afterwards every finished piece goes there by itself; nobody confirms a file.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { MediaStoreConnect, MediaStoreStop, MediaStoreView as Store } from "../../contracts/generated";
import { formatInt, formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { intentKey } from "../../lib/multiclient-client";
import { sandboxGet, sandboxPost } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ConnectedOnly, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Notice, PageHeader } from "../ui/primitives";

const PATH = "platform/media-store";
const gb = (bytes: number) => `${(bytes / 1e9).toFixed(bytes >= 1e10 ? 0 : 2)} GB`;

export function MediaStoreView({ mode }: { mode: ApiMode }) {
  return (
    <div className="stack" data-testid="media-store">
      <PageHeader eyebrow="Platform" title="Media storage" subtitle="Finished pictures and videos are also kept in a private store at Cloudinary. Connect it once; then every finished piece goes there by itself." />
      {mode === "offline-demo" ? <ConnectedOnly what="Media storage" /> : <Connected mode={mode} />}
    </div>
  );
}

function Connected({ mode }: { mode: ApiMode }) {
  const r = useSandbox<Store>(mode, useCallback(() => sandboxGet<Store>(PATH), []));
  const act = useAction();
  const [ask, setAsk] = useState<"connect" | "stop" | null>(null);
  const close = () => (act.reset(), setAsk(null));
  const send = (path: string, body: MediaStoreConnect | MediaStoreStop, done: string) =>
    void act.run(async () => {
      await sandboxPost<Store>(path, body, intentKey("media-store"));
      setAsk(null);
      r.refresh();
      return done;
    });
  return (
    <>
      <Notice tone="info">Every file stays on this server too. The store is private: nothing in it can be opened by a public address. It is no backup.</Notice>
      <ActionStatus a={act} testId="media-store" />
      <SectionGate state={r.state} retry={r.retry} what="The media storage" testId="media-store-state" rows={4}>
        {(d) => (
          <section className="card" aria-label="Store">
            <div className="card-body stack">
              <div><span className={`badge ${d.open ? "badge-ok" : "badge-warn"}`} data-testid="media-store-open">{d.open ? "Connected" : "Not in use"}</span></div>
              {!d.switched_on || !d.keys_present ? (
                <p style={{ margin: 0 }} data-testid="media-store-off">{d.switched_on ? <>The keys of the store are missing. Enter them on the page <Link href="/platform/guardian/providers">Guardian, Providers</Link>; then connect the store here.</> : "The store is switched off on this server. Whoever runs the server switches it on in the server's form."} Until then every file stays on the server alone.</p>
              ) : (
                <ul style={{ margin: 0 }} data-testid="media-store-problems">{d.problems.map((x) => <li key={x.code}>{x.text}</li>)}</ul>
              )}
              {d.limits ? (
                <p className="small" style={{ margin: 0 }} data-testid="media-store-used">
                  {formatInt(d.uploads_used)} of {formatInt(d.limits.max_uploads)} uploads and {gb(d.bytes_stored)} of {gb(d.limits.max_total_bytes)} are used. Limits set on {formatUtc(d.limits.created_at)}.{d.limits.expires_at ? ` They count until ${formatUtc(d.limits.expires_at)}.` : ""} At a limit new uploads wait; no file is lost.
                </p>
              ) : null}
              <div className="btn-row">
                {d.switched_on && d.keys_present ? <button type="button" className="btn btn-primary" onClick={() => (act.reset(), setAsk("connect"))} data-testid="media-store-connect">{d.limits ? "Set new limits…" : "Connect…"}</button> : null}
                {d.open ? <button type="button" className="btn" onClick={() => (act.reset(), setAsk("stop"))} data-testid="media-store-stop">Stop new uploads…</button> : null}
              </div>
            </div>
          </section>
        )}
      </SectionGate>
      {ask === "connect" ? <Connect busy={act.busy} error={act.error} onCancel={close} onSend={(b) => send(PATH, b, "Connected. Finished pieces go there by themselves within a few minutes.")} /> : null}
      {ask === "stop" ? (
        <ReasonDialog title="Stop new uploads" confirmLabel="Stop" tone="danger" reasonLabel="Reason" minLength={5} busy={act.busy} testId="media-store-stop-dialog" onCancel={close} onConfirm={(reason) => send(`${PATH}/stop`, { reason }, "Stopped. Files that lie there stay readable.")}>
          <p>Nothing is deleted. New pieces stay on the server alone until somebody connects the store again.</p>
          {act.error ? <ActionError error={act.error} testId="media-store-error" /> : null}
        </ReasonDialog>
      ) : null}
    </>
  );
}

function Connect({ busy, error, onCancel, onSend }: { busy: boolean; error: unknown; onCancel: () => void; onSend: (b: MediaStoreConnect) => void }) {
  const id = useId();
  const [f, setF] = useState({ uploads: "5000", gb: "20", mb: "60", free: false });
  const uploads = Number(f.uploads), total = Number(f.gb), mb = Number(f.mb);
  const wrong = !f.free || !(Number.isInteger(uploads) && uploads >= 1 && uploads <= 1_000_000) || !(total >= 0.001 && total <= 10_000) || !(Number.isInteger(mb) && mb >= 1 && mb <= 67);
  const number = (key: "uploads" | "gb" | "mb", label: string) => (
    <div className="field">
      <label htmlFor={`${id}-${key}`}>{label}</label>
      <input id={`${id}-${key}`} className="input" type="number" min={0} value={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.value })} data-testid={`media-store-${key}`} />
    </div>
  );
  return (
    <ReasonDialog title="Connect the media storage" confirmLabel="Connect" reasonLabel="Reason" minLength={5} busy={busy} confirmDisabled={wrong} testId="media-store-dialog" onCancel={onCancel}
      onConfirm={(reason) => onSend({ uploads, total_gb: total, file_mb: mb, plan_costs_nothing_extra: f.free, reason })}>
      {number("uploads", "Uploads at most")}
      {number("gb", "Space at most, in GB")}
      {number("mb", "Largest single file, in MB (at most 67)")}
      <label className="small"><input type="checkbox" checked={f.free} onChange={(e) => setF({ ...f, free: e.target.checked })} data-testid="media-store-free" /> The plan of this Cloudinary account costs nothing extra within these limits.</label>
      {error ? <ActionError error={error} testId="media-store-error" /> : null}
    </ReasonDialog>
  );
}

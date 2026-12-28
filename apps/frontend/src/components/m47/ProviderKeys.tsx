"use client";

/** The keys of the providers (Mission 47, PROPOSED ADR-0085). A key goes in and never comes out: the page knows its last four characters.
 *  The platform's own app at Google and its account at Cloudinary stand here too; the accounts that are connected with that app are managed on
 *  their own pages. */
import { useId, useRef, useState } from "react";
import type { ProviderKeyCheck, ProviderKeyList, ProviderKeyState } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { providerKeysApi } from "../../lib/guardian-ops-client";
import type { ApiMode } from "../../lib/mode";
import { useModal } from "../../lib/use-modal";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Card, StateBadge } from "../m45/GuardianFrame";
import { Notice } from "../ui/primitives";

const RIGHT: Record<string, string> = { openai: "to read the list of models", elevenlabs: "to read the account and the models", heygen: "to read the account", cloudinary: "to use its Admin API" };
const LOOK: Record<ProviderKeyState["state"], { state: "ok" | "warning" | "critical" | "unknown"; label: string }> = {
  works: { state: "ok", label: "Works" }, not_checked: { state: "unknown", label: "Not checked" }, problem: { state: "critical", label: "Does not work" },
  no_key: { state: "unknown", label: "No key" }, closed: { state: "critical", label: "Withdrawn" },
};
/** What a person calls it: one key, the platform's own app, or the keys of an account. */
const WORDS = {
  key: { it: "key", at: "key of", Now: "Key", one: "a" }, app: { it: "app", at: "app at", Now: "App", one: "the" },
  keys: { it: "keys", at: "keys of", Now: "Keys of the account", one: "the" },
} as const;
/** What stands still while this server may not speak to the provider, and what ends when somebody withdraws. */
const OFF: Record<string, string> = {
  google: "Connecting accounts is switched off on this server. The app can be entered; nobody checks it before that is switched on.",
  cloudinary: "Storing media there is switched off on this server. The keys can be entered; nobody checks them before that is switched on.",
};
const LATER = new Set(["RATE_LIMITED", "PROVIDER_NOT_REACHED", "PROVIDER_ERROR", "ANSWER_NOT_READABLE"]);

/** What a person can do about a check that failed. */
export function problemText(name: string, id: string, c: ProviderKeyCheck, waits: boolean): string {
  if (c.code === "KEY_REJECTED" && id === "google") return `${name} does not know this client. Copy the ID and the secret once more from the project there.`;
  if (c.code === "KEY_REJECTED" && id === "cloudinary") return `${name} does not know this account. Copy the cloud name, the API key and the API secret once more from there.`;
  if (c.code === "KEY_REJECTED") return `${name} refuses this key. Copy it once more from your account there, or make a new one.`;
  if (c.code === "NOT_PERMITTED") return `${name} knows this key, but it has no right ${RIGHT[id]}. Give it that right there, then check again.`;
  if (c.code === "KEY_NOT_READABLE") return "This server cannot open the stored key, because it was set up anew. Enter the key again.";
  if (c.code === "NO_KEY") return "There is no key in the settings file of the server. Enter one.";
  if (c.code === "AGENT_OR_CI_SESSION") return "The worker was started by an AI or test session, which asks no provider. A person has to start it.";
  if (LATER.has(c.code)) return `${name} did not answer properly. ${waits ? "The check is repeated by itself in about ten minutes." : "Check again later."}`;
  return `The check failed (${c.code}).`;
}

export function ProviderKeysCard({ mode }: { mode: ApiMode }) {
  const r = useSandbox<ProviderKeyList>(mode, providerKeysApi.list);
  const act = useAction();
  const [ask, setAsk] = useState<{ x: ProviderKeyState; what: "key" | "revoke" | "file" } | null>(null);
  const close = () => (act.reset(), setAsk(null));
  usePoll(r.poll, 5_000, !!r.state.data?.items.some((x) => x.open_since && !x.no_answer));
  const save = (fn: () => Promise<ProviderKeyList>, said: string) => void act.run(async () => {
    await fn();
    setAsk(null);
    r.refresh();
    return said;
  });
  const choose = (x: ProviderKeyState, what: "key" | "revoke" | "file") => () => (act.reset(), setAsk({ x, what }));
  return (
    <SectionGate state={r.state} retry={r.retry} what="The keys" testId="keys-state">
      {(d) => (
        <Card id="keys" title="Keys" sub="What you save is locked at once for the program that needs it. Nobody can read it again, also not here.">
          <ActionStatus a={act} testId="key" />
          <p className="small">Another key changes no budget and no approval, and what was used so far stays counted. A check reads and orders nothing.</p>
          {d.can_store ? null : <Notice tone="warn"><span data-testid="keys-no-box">Keys cannot be entered on this installation yet. The keys of its settings file are used. On a server, the installer of this release adds what is missing.</span></Notice>}
          {d.can_store && !d.worker_running ? <Notice tone="warn"><span data-testid="keys-no-worker">The worker for real content is not running. You can enter a key; it is checked and used once that worker runs.</span></Notice> : null}
          <ul className="list">{d.items.map((x) => {
            const name = x.name;
            return (
              <li key={x.provider_id} className="list-row" data-testid="provider-key" data-key-of={x.provider_id} data-state={x.state} style={{ flexWrap: "wrap" }}>
                <StateBadge state={LOOK[x.state].state} label={LOOK[x.state].label} />
                <div className="grow" style={{ minWidth: 220, overflowWrap: "anywhere" }}>
                  <div className="list-title">{name}</div>
                  <div className="list-sub" style={{ whiteSpace: "normal" }} data-testid="key-now"><Now x={x} /></div>
                  {x.waiting ? <div className="small" data-testid="key-waiting"><strong>New key ending in {x.waiting.last4}: </strong>
                    {x.waiting_check ? problemText(name, x.provider_id, x.waiting_check, true) : x.no_answer ? "" : "being checked. "}
                    {x.source === "closed" ? " Nothing is ordered until it passes." : x.state === "no_key" ? "" : " Until it passes, the key from before is used."}</div> : null}
                  {x.no_answer ? <div className="small" data-testid="key-no-answer">Nobody has answered the check yet. Only the worker for real content can check a key.</div> : x.open_since && !x.waiting ? <div className="small muted">Being checked…</div> : null}
                  {x.can_ask ? null : <div className="small" data-testid="app-off">{OFF[x.provider_id]}</div>}
                  {x.history.length ? <details className="small"><summary>What was changed ({x.history.length})</summary><ol>{x.history.map((h) => (
                    <li key={`${h.kind}-${h.at}`}>{formatUtc(h.at)}, {h.by}: {h.kind === "SET" ? `${x.app ? `${WORDS[x.what].it}, secret` : "key"} ending in ${h.last4} entered${h.destroyed ? " (destroyed since)" : ""}` : h.kind === "REVOKE" ? "withdrawn" : "the one of the settings file chosen"}{h.reason ? `. ${h.reason}` : ""}</li>))}</ol></details> : null}
                </div>
                {d.can_store ? <button type="button" className="btn btn-sm" data-testid="key-set" onClick={choose(x, "key")}>{x.source === "page" ? `Replace the ${WORDS[x.what].it}…` : `Enter ${WORDS[x.what].one} ${WORDS[x.what].it}…`}</button> : null}
                {x.may_check ? <button type="button" className="btn btn-sm" data-testid="key-check" disabled={act.busy || (!!x.open_since && !x.no_answer)} onClick={() => save(() => providerKeysApi.check(x.provider_id), x.app ? `${name} was asked. The answer stands here.` : `${name} is asked. The answer appears here.`)}>Check</button> : null}
                {x.may_revoke ? <button type="button" className="btn btn-sm" data-testid="key-revoke" onClick={choose(x, "revoke")}>Withdraw…</button> : null}
                {x.may_use_file ? <button type="button" className="btn btn-sm" data-testid="key-file" onClick={choose(x, "file")}>Use the {WORDS[x.what].it} of the server file…</button> : null}
              </li>);
          })}</ul>
          <div data-testid="keys-not-yet"><h3 className="small">Not supported here yet</h3><ul className="small">{d.not_yet.map((n) => <li key={n.provider_id}>{n.name}: {n.text}</li>)}</ul></div>
          {ask?.what === "key" ? <KeyDialog key={ask.x.provider_id} x={ask.x} busy={act.busy} error={act.error} onCancel={close} onSend={(v) => save(() => providerKeysApi.set(ask.x.provider_id, v), ask.x.app ? "Stored. In use from now on." : "Stored. It is used as soon as it passes the check.")} /> : null}
          {ask?.what === "revoke" ? (
            <ReasonDialog title={`Withdraw the ${WORDS[ask.x.what].at} ${ask.x.name}`} confirmLabel="Withdraw" tone="danger" busy={act.busy} testId="key-revoke-dialog" onCancel={close} onConfirm={(why) => save(() => providerKeysApi.revoke(ask.x.provider_id, why), ask.x.what === "app" ? "Withdrawn. No account is connected with it any more." : ask.x.what === "keys" ? "Withdrawn. New files stay on this server alone." : "Withdrawn. Nothing more is ordered with this provider.")}>
              {ask.x.what === "keys" ? <p>From now on nothing more is stored there, and what is stored here is destroyed. Files that lie there stay there; this server has every one of them too. The data of a client with files there cannot be deleted until the keys are entered again. The keys of the server file are not used in their place.</p>
                : ask.x.what === "app" ? <p>From now on no account can be connected with it, and the access of the connected ones is not renewed. What is stored here is destroyed. The app of the server file is not used in its place.</p>
                : <p>The next order is refused at once, and the stored key is destroyed. An order the provider already has goes on. The key of the server file is not used in its place.</p>}
              <p>If somebody may have seen {ask.x.app ? "the secret, make a new one" : "the key, delete it"} in your account at {ask.x.name} too.</p>
              {act.error ? <ActionError error={act.error} testId="key-revoke-error" /> : null}
            </ReasonDialog>) : null}
          {ask?.what === "file" ? (
            <ReasonDialog title={`Use the ${WORDS[ask.x.what].it} of the server file for ${ask.x.name}`} confirmLabel="Use" busy={act.busy} testId="key-file-dialog" onCancel={close} onConfirm={(why) => save(() => providerKeysApi.useFile(ask.x.provider_id, why), `From now on the server file counts for ${ask.x.name}.`)}>
              <p>What was entered here is destroyed. What the operator put into the settings file of the server is used from now on.{ask.x.file_has_key === false ? " There is nothing in that file at the moment, so nothing works with it." : ""}</p>
              {act.error ? <ActionError error={act.error} testId="key-file-error" /> : null}
            </ReasonDialog>) : null}
        </Card>
      )}
    </SectionGate>
  );
}

function Now({ x }: { x: ProviderKeyState }) {
  const { name, app } = x, w = WORDS[x.what];
  if (x.state === "closed" && x.what === "keys") return <>Nothing more is stored at {name} until you enter the keys or choose those of the server file. Every file is on this server too.</>;
  if (x.state === "closed") return app ? <>No account can be connected with {name} until you enter an app or choose the one of the server file.</> : <>Nothing is ordered with {name} until you enter a key or choose the one of the server file.</>;
  if (x.state === "no_key") return <>No {w.it} here and none in the settings file of the server.</>;
  const which = x.in_use ? `${w.Now}${x.in_use.label ? ` ${x.in_use.label}, secret` : ""} ending in ${x.in_use.last4}, entered ${formatUtc(x.in_use.at)} by ${x.in_use.by}.` : x.file_has_key === null ? "The key of the server file, if there is one: the worker has not said yet." : `${x.what === "keys" ? "Keys" : w.Now} of the server file.`;
  const c = x.check;
  return <>{which} {c ? c.ok ? <>Checked {formatUtc(c.at)}.{c.can.length ? ` Can make: ${c.can.join(", ")}.` : ""}{c.plan ? ` Plan: ${c.plan}.` : ""}{c.missing_models.length ? ` It does not reach these models of the price list: ${c.missing_models.join(", ")}.` : ""}</> : <>{problemText(name, x.provider_id, c, false)} ({formatUtc(c.at)})</> : app && x.in_use ? (x.what === "keys" ? "Nobody has checked them." : "Nobody has checked it.") : null}</>;
}

function KeyDialog({ x, busy, error, onCancel, onSend }: { x: ProviderKeyState; busy: boolean; error: unknown; onCancel: () => void; onSend: (values: Record<string, string>) => void }) {
  const id = useId();
  const ref = useRef<HTMLDialogElement>(null);
  const [v, setV] = useState<Record<string, string>>({});
  useModal(ref);
  const replaces = x.source === "page";
  const ready = x.fields.every((f) => !f.required || v[f.name]?.trim());
  const send = () => onSend(Object.fromEntries(x.fields.map((f) => [f.name, v[f.name]?.trim() ?? ""]).filter(([, t]) => t)));
  return (
    <dialog ref={ref} className="modal" aria-labelledby={`${id}-t`} data-testid="key-dialog" onCancel={(e) => { e.preventDefault(); if (!busy) onCancel(); }}>
      <form autoComplete="off" onSubmit={(e) => { e.preventDefault(); if (!busy && ready) send(); }}>
        <div className="modal-head"><h2 id={`${id}-t`}>{replaces ? "Replace" : "Enter"} the {WORDS[x.what].at} {x.name}</h2></div>
        <div className="modal-body stack">
          {x.what === "keys" ? <p>The account in which finished pictures and videos are stored a second time. {x.can_ask ? `${x.name} is asked first whether it knows the account; that costs nothing. If not, nothing is stored.` : "They are stored without a check, because storing media there is switched off on this server."} They are used at once.{replaces ? " The ones before are destroyed." : ""} An account with another cloud name has to be connected once more on the page Media storage.</p>
            : x.app ? <p>The platform&apos;s own app, with which the accounts of all clients are connected. {x.can_ask ? `${x.name} is asked first whether it knows the app; if not, nothing is stored.` : "It is stored without a check, because connecting accounts is switched off on this server."} It is used at once.{replaces ? " The one before is destroyed. Accounts that were connected with another app have to be connected again." : ""}</p>
            : <p>{x.name} is asked once whether the key works. That costs nothing. {replaces ? "Until it passes, the key from before is used; then that one is destroyed." : ""}</p>}
          {x.fields.map((f, i) => (
            <div className="field" key={f.name}>
              <label htmlFor={`${id}-${f.name}`}>{f.label}{f.required ? "" : " (optional)"}</label>
              <input id={`${id}-${f.name}`} className="input" type={f.secret ? "password" : "text"} autoComplete="off" spellCheck={false} autoFocus={i === 0} value={v[f.name] ?? ""} maxLength={1024} onChange={(e) => setV({ ...v, [f.name]: e.target.value })} data-testid={x.fields.length === 1 ? "key-value" : `key-value-${f.name}`} aria-describedby={`${id}-${f.name}-h`} />
              <span id={`${id}-${f.name}-h`} className="field-hint">{f.hint ? `${f.hint}. ` : ""}{f.secret ? `From your account at ${x.name}. After saving, only the last four characters are shown.` : "This is no secret."}</span>
            </div>))}
          {error ? <ActionError error={error} testId="key-dialog-error" /> : null}
        </div>
        <div className="modal-foot">
          <button type="button" className="btn" onClick={onCancel} disabled={busy} data-testid="key-cancel">Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={busy || !ready} data-testid="key-save">{busy ? "Working…" : !x.can_ask ? "Save" : "Save and check"}</button>
        </div>
      </form>
    </dialog>
  );
}

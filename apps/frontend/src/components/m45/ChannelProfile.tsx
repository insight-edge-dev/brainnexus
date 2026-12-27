"use client";

/**
 * The profile of a channel (Mission 45): what it says about itself, where it links to, which account of the platform is meant, who
 * looks after it and who can get it back. One person writes a version, another one decides about it; the approved one stays in
 * force until then. Nothing here connects the channel or changes it at the platform.
 */
import { useCallback, useId, useState } from "react";
import type { ChannelProfileOut, ProfileIn, ProfileVersion } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { platformName } from "../../lib/command";
import { accountsApi } from "../../lib/multiclient-client";
import { useSandbox } from "../../lib/use-sandbox";
import { localText, workApi } from "../../lib/work-client";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { StateTag, type StateName } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";

const PART = { looks_after: "Looks after the channel", recovery_owner: "Gets it back when access is lost", recovery_second: "Second person for that" } as const;
const PAGE: Record<string, string> = { healthy: "works", unhealthy: "does not work", not_checked: "not checked", unknown: "not checked" };

export function ChannelProfiles({ mode, brandId }: { mode: ApiMode; brandId: string }) {
  const id = useId();
  const accounts = useSandbox(mode, useCallback(() => accountsApi.list(null, { brand_id: brandId, limit: 100 }), [brandId]));
  const [chosen, setChosen] = useState<string | null>(null);
  return (
    <section className="card" aria-labelledby="ch-profile-h" data-testid="channel-profiles">
      <div className="card-head">
        <div>
          <h2 id="ch-profile-h">Profile and people of a channel</h2>
          <p>What the channel says about itself, and who can get it back. One person writes it, another one approves it.</p>
        </div>
      </div>
      <div className="card-body stack">
        <SectionGate state={accounts.state} retry={accounts.retry} what="The channels" testId="ch-profile-accounts" rows={1}>
          {(d) => {
            const shown = d.items.filter((a) => a.status !== "archived");
            const now = shown.find((a) => a.account_id === chosen) ?? shown[0];
            if (!now) return <EmptyState icon="globe" title="No channel yet" testId="ch-profile-empty">Add an account in the Connected accounts tab first.</EmptyState>;
            return (
              <>
                <div className="field">
                  <label htmlFor={id}>Channel</label>
                  <select id={id} className="select" value={now.account_id} onChange={(e) => setChosen(e.target.value)} data-testid="ch-profile-pick">
                    {shown.map((a) => (
                      <option key={a.account_id} value={a.account_id}>{a.display_name} · {platformName(a.platform)}</option>
                    ))}
                  </select>
                </div>
                <OneProfile key={now.account_id} mode={mode} accountId={now.account_id} />
              </>
            );
          }}
        </SectionGate>
      </div>
    </section>
  );
}

function OneProfile({ mode, accountId }: { mode: ApiMode; accountId: string }) {
  const profile = useSandbox<ChannelProfileOut>(mode, useCallback(() => workApi.channelProfile(accountId), [accountId]));
  const a = useAction();
  const [dialog, setDialog] = useState<"write" | "refuse" | null>(null);
  const done = (msg: string) => {
    setDialog(null);
    profile.refresh();
    return msg;
  };
  return (
    <SectionGate state={profile.state} retry={profile.retry} what="The profile" testId="ch-profile-state" rows={3}>
      {(d) => (
        <>
          {dialog ? null : <ActionStatus a={a} testId="ch-profile" />}
          {d.identity_fits === false ? (
            <Notice tone="bad"><span data-testid="ch-profile-wrong"><strong>Another account is connected than the one in the profile.</strong> Connected is {d.connected_as?.title ?? d.connected_as?.identity}. Find out which one is right before anything is published.</span></Notice>
          ) : null}
          {d.current ? <Version v={d.current} state="approved" word="In force" testId="ch-profile-current" /> : <p className="small" data-testid="ch-profile-none">No profile is approved for this channel yet. If its access is lost, nobody is named who can get it back.</p>}
          {d.proposed ? (
            <>
              <Version v={d.proposed} state="requested" word="Waits for a decision" testId="ch-profile-proposed" />
              <div className="btn-row">
                <button type="button" className="btn btn-primary" disabled={!d.actions.decide.allowed || a.busy} data-testid="ch-profile-approve" onClick={() => void a.run(async () => (await workApi.decideProfile(accountId, { version: d.proposed!.version, approve: true, note: null }), done("Approved. It is in force now.")))}>
                  Approve it
                </button>
                <button type="button" className="btn" disabled={!d.actions.decide.allowed || a.busy} data-testid="ch-profile-refuse" onClick={() => (a.reset(), setDialog("refuse"))}>
                  Refuse it…
                </button>
              </div>
              {d.actions.decide.allowed ? null : <RoleNote reason={d.actions.decide.reason} testId="ch-profile-decide-reason" />}
            </>
          ) : (
            <div>
              <button type="button" className="btn" disabled={!d.actions.write.allowed || a.busy} data-testid="ch-profile-write" onClick={() => (a.reset(), setDialog("write"))}>
                {d.current ? "Write a new version…" : "Write the profile…"}
              </button>
              {d.actions.write.allowed ? null : <RoleNote reason={d.actions.write.reason} testId="ch-profile-write-reason" />}
            </div>
          )}
          {d.earlier.length ? (
            <details className="small" data-testid="ch-profile-earlier">
              <summary>Earlier versions ({d.earlier.length})</summary>
              <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.2rem" }}>
                {d.earlier.map((v) => (
                  <li key={v.version}>
                    Version {v.version} by {v.written_by_name}, {localText(v.written_at)}: {v.state === "refused" ? `refused by ${v.decided_by_name}: ${v.decision_note}` : "replaced by a newer one"}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
          {dialog === "write" ? <WriteDialog d={d} busy={a.busy} error={a.error} onCancel={() => setDialog(null)} onSave={(b) => void a.run(async () => (await workApi.writeProfile(accountId, b), done("Saved. Another person decides about it.")))} /> : null}
          {dialog === "refuse" ? <RefuseDialog busy={a.busy} error={a.error} onCancel={() => setDialog(null)} onRefuse={(note) => void a.run(async () => (await workApi.decideProfile(accountId, { version: d.proposed!.version, approve: false, note }), done("Refused. What was in force before stays in force.")))} /> : null}
        </>
      )}
    </SectionGate>
  );
}

function Version({ v, state, word, testId }: { v: ProfileVersion; state: StateName; word: string; testId: string }) {
  return (
    <div className="stack" style={{ gap: "0.4rem" }} data-testid={testId}>
      <div className="chip-row"><StateTag state={state}>{word}</StateTag><span className="small muted">Version {v.version} by {v.written_by_name}, {localText(v.written_at)}{v.decided_by_name ? `; approved by ${v.decided_by_name}` : ""}</span></div>
      <p style={{ margin: 0, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{v.description}</p>
      <dl className="kv">
        <dt>Links</dt>
        <dd style={{ overflowWrap: "anywhere" }}>{v.links.length ? v.links.join(", ") : "none"}</dd>
        <dt>Account at the platform</dt>
        <dd style={{ overflowWrap: "anywhere" }}>{v.platform_identity ?? "not recorded"}</dd>
        {v.people.map((x) => (
          <Person key={x.part} part={PART[x.part]} name={x.name} active={x.active} />
        ))}
      </dl>
    </div>
  );
}

function Person({ part, name, active }: { part: string; name: string; active: boolean }) {
  return (
    <>
      <dt>{part}</dt>
      <dd>{name}{active ? null : <strong className="small" data-testid="ch-profile-gone"> · no longer in the team. Name somebody else.</strong>}</dd>
    </>
  );
}

function WriteDialog({ d, busy, error, onSave, onCancel }: { d: ChannelProfileOut; busy: boolean; error: unknown; onSave: (b: ProfileIn) => void; onCancel: () => void }) {
  const id = useId();
  const was = (part: keyof typeof PART) => d.current?.people.find((x) => x.part === part && x.active)?.actor_id ?? "";
  const [text, setText] = useState(d.current?.description ?? "");
  const [links, setLinks] = useState<string[]>((d.current?.links ?? []).filter((x) => d.pages.some((p) => p.url === x)));
  const [identity, setIdentity] = useState(d.current?.platform_identity ?? d.connected_as?.identity ?? "");
  const [who, setWho] = useState({ looks_after: was("looks_after"), recovery_owner: was("recovery_owner"), recovery_second: was("recovery_second") });
  const same = !!who.recovery_owner && who.recovery_owner === who.recovery_second;
  const named = identity.trim();
  const ready = text.trim().length >= 10 && !!who.looks_after && !!who.recovery_owner && !!who.recovery_second && !same && (named === "" || named.length >= 3) && links.length <= 10;
  return (
    <ConfirmDialog title={`Profile of ${d.name}`} confirmLabel="Save for the decision" busy={busy} confirmDisabled={!ready} testId="ch-profile-dialog" onCancel={onCancel} onConfirm={() => ready && onSave({ expected_version: d.version, description: text.trim(), links, platform_identity: named || null, ...who })}>
      <p className="small">Never write a password or a key here.</p>
      <div className="field">
        <label htmlFor={`${id}-text`}>What the channel says about itself ({text.length} of 1000, at least 10)</label>
        <textarea id={`${id}-text`} className="textarea" value={text} maxLength={1000} onChange={(e) => setText(e.target.value)} data-testid="ch-profile-text" />
      </div>
      <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0, gap: "0.35rem" }}>
        <legend className="small">Links in the profile</legend>
        {d.pages.length ? d.pages.map((p) => (
          <label key={p.url} className="row small" style={{ gap: "0.4rem", overflowWrap: "anywhere" }}>
            <input type="checkbox" checked={links.includes(p.url)} onChange={(e) => setLinks(e.target.checked ? [...links, p.url] : links.filter((x) => x !== p.url))} />
            {p.url} · {PAGE[p.state] ?? "not checked"}
          </label>
        )) : <p className="small muted" style={{ margin: 0 }}>The brand has approved no page yet. Only approved pages can be linked.</p>}
      </fieldset>
      <div className="field">
        <label htmlFor={`${id}-ident`}>Name or number of the account at the platform (optional)</label>
        <input id={`${id}-ident`} className="input" value={identity} maxLength={200} onChange={(e) => setIdentity(e.target.value)} />
      </div>
      {(Object.keys(PART) as (keyof typeof PART)[]).map((part) => (
        <div className="field" key={part}>
          <label htmlFor={`${id}-${part}`}>{PART[part]}</label>
          <select id={`${id}-${part}`} className="select" value={who[part]} onChange={(e) => setWho({ ...who, [part]: e.target.value })} data-testid={`ch-profile-${part}`}>
            <option value="">Choose a person</option>
            {d.people.map((x) => (
              <option key={x.actor_id} value={x.actor_id}>{x.name}</option>
            ))}
          </select>
        </div>
      ))}
      {same ? <p className="small" role="status" data-testid="ch-profile-same">Name two different people. If one is away, the other one can still get the channel back.</p> : null}
      {error ? <ActionError error={error} testId="ch-profile-error" /> : null}
    </ConfirmDialog>
  );
}

function RefuseDialog({ busy, error, onRefuse, onCancel }: { busy: boolean; error: unknown; onRefuse: (note: string) => void; onCancel: () => void }) {
  const id = useId();
  const [note, setNote] = useState("");
  const ready = note.trim().length >= 5;
  return (
    <ConfirmDialog title="Refuse this profile?" confirmLabel="Refuse it" confirmTone="danger" busy={busy} confirmDisabled={!ready} testId="ch-profile-refuse-dialog" onCancel={onCancel} onConfirm={() => ready && onRefuse(note.trim())}>
      <div className="field">
        <label htmlFor={id}>What has to change (at least 5 characters)</label>
        <textarea id={id} className="textarea" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} data-testid="ch-profile-note" />
      </div>
      {error ? <ActionError error={error} /> : null}
    </ConfirmDialog>
  );
}

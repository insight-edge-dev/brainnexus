"use client";

/**
 * What each piece asks its reader to do (Mission 45): purpose, next step, words and page as a person wrote them and another one approved
 * them, beside the counted clicks and results. GET /next-steps; written through the registry `next_step`. Nothing is published.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { NextSteps as View, StepFigures, StepPiece } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { platformLabel } from "../../lib/format";
import { accountsApi, type AccountRow } from "../../lib/multiclient-client";
import { registriesApi, stepsApi } from "../../lib/registries-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { useClientRead } from "../ClientReadGate";
import { newKey, useActorRoles, usePropertyLimit, YOUR_PROPERTY } from "../forms/shared";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";
import { RegistryReview } from "./RegistryReview";

const STATE = { ACTIVE: ["badge-ok", "approved"], PENDING_REVIEW: ["badge-warn", "waits for another person"], REJECTED: ["badge-bad", "rejected"] } as const;
const HOW = { reported: "Reported by the website", by_hand: "Recorded by a person" } as const;
const n = (x: number, one: string) => `${x} ${x === 1 ? one : `${one}s`}`;
export const figures = (f: StepFigures[]) => f.filter((x) => x.clicks || x.results).map((x) => `${HOW[x.how]}: ${n(x.clicks, "click")}, ${n(x.results, "result")}`).join(" · ") || "0 clicks, 0 results";

export function NextSteps({ brandId }: { brandId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="card fold" data-testid="next-steps" onToggle={(e) => e.currentTarget.open && setOpen(true)}>
      <summary>What each piece asks its reader to do</summary>
      {open ? <div className="card-body stack"><Steps brandId={brandId} /></div> : null}
    </details>
  );
}

function Steps({ brandId }: { brandId: string }) {
  const load = useCallback(() => stepsApi.view(brandId), [brandId]);
  const { state, refresh } = useSandbox<View>("connected-sandbox", load);
  const roles = useActorRoles("connected-sandbox");
  const limit = usePropertyLimit("connected-sandbox", YOUR_PROPERTY);
  const reading = useClientRead();
  const [edit, setEdit] = useState<string | null>(null);
  const block = roleBlock(roles, ROLE_REQUIREMENTS.registryAuthor);
  const v = state.data;
  if (state.error) return <ActionError error={state.error} testId="next-steps-error" />;
  if (!v) return <p className="small muted" role="status">Loading the pieces…</p>;
  if (!v.pieces.length) return <p className="small muted" data-testid="next-steps-empty">There is no finished piece yet.</p>;
  const word = (list: View["purposes"], key: string | null | undefined) => list.find((x) => x.key === key)?.label ?? "";
  return (
    <>
      <p className="small muted" style={{ margin: 0 }}>One person writes it, another one approves it. A piece that only informs asks for nothing. Clicks and results stand beside it; they do not show what caused them.</p>
      {v.groups.length ? (
        <ul className="list" style={{ margin: 0, padding: 0 }} data-testid="next-steps-groups">
          {v.groups.map((g) => (
            <li key={g.purpose} className="list-row" data-testid="next-steps-group" data-purpose={g.purpose}>
              <span className="small"><strong>{g.label}</strong>: {n(g.pieces, "piece")}{g.measured ? `, ${g.measured} measured. ${figures(g.figures)}` : ", none measured yet"}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {reading ? null : <RoleNote reason={block ?? limit} testId="next-steps-role" />}
      <ul className="list" style={{ margin: 0, padding: 0 }}>
        {v.pieces.map((x) => {
          const e = x.entry;
          return (
            <li key={x.content_id} className="list-row" data-testid="next-step" data-piece={x.content_id} data-status={e?.status ?? "NONE"} style={{ display: "block" }}>
              <div className="stack" style={{ gap: 4, overflowWrap: "anywhere" }}>
                <strong><Link href={contentHref(x.content_id, reading?.tenant_id ?? null)}>{x.title}</Link> {e ? <span className={`badge ${STATE[e.status][0]}`}>{STATE[e.status][1]}</span> : null}</strong>
                <span className="small muted">{platformLabel(x.platform)}{x.says ? ` · its last sentence: ${x.says}` : ""}</span>
                {e ? (
                  <>
                    <span className="small">{word(v.purposes, e.value.purpose)}. The reader needs: {e.value.need}</span>
                    {e.value.purpose === "none" ? null : <span className="small">{e.value.step} “{e.value.words}” {word(v.places, e.value.where)}{e.value.destination ? ` → ${e.value.destination}` : ", without a link"}{e.value.notice ? ` · Notice: ${e.value.notice}` : ""}</span>}
                  </>
                ) : <span className="small muted">Nobody has written down yet what this piece asks for.</span>}
                <span className="small">{x.figures ? figures(x.figures) : <span className="muted">Not measured: no counted journey starts at this piece.</span>}</span>
                {e?.status === "PENDING_REVIEW" ? <RegistryReview registry="next_step" brandId={brandId} entry={e} roles={roles} onDone={refresh} testId="next-step" /> : null}
                {reading || block ? null : edit === x.content_id ? (
                  <Form brandId={brandId} x={x} v={v} onClose={() => setEdit(null)} onDone={() => { setEdit(null); refresh(); }} />
                ) : (
                  <div className="btn-row"><button type="button" className="btn btn-sm" onClick={() => setEdit(x.content_id)} data-testid="next-step-edit">{e ? "Change" : "Write it down"}</button></div>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </>
  );
}

const TEXTS = [["need", "What the reader needs", 200], ["step", "What the reader can do next", 200], ["words", "The words of the invitation", 200], ["destination", "Registered page (optional, https)", 500], ["notice", "Notice beside the link (only for a regulated page)", 300]] as const;

function Form({ brandId, x, v, onClose, onDone }: { brandId: string; x: StepPiece; v: View; onClose: () => void; onDone: () => void }) {
  const act = useAction();
  const was = x.entry?.value;
  const [f, setF] = useState({ purpose: String(was?.purpose ?? "none"), need: was?.need ?? "", step: was?.step ?? "", words: was?.words ?? "", where: String(was?.where ?? (x.platform === "youtube" ? "description" : "text")), destination: was?.destination ?? "", notice: was?.notice ?? "" });
  const [account, setAccount] = useState(was?.account_id ?? "");
  const asks = f.purpose !== "none", follow = f.purpose === "follow";
  const missing = f.need.trim().length < 5 || (asks && (f.step.trim().length < 5 || f.words.trim().length < 3)) || (follow && (!account || !f.destination.trim()));
  const save = () =>
    act
      .run(async () => {
        const value = asks ? { purpose: f.purpose, need: f.need.trim(), step: f.step.trim(), words: f.words.trim(), where: f.where, destination: f.destination.trim() || null, notice: f.notice.trim() || null, ...(follow ? { account_id: account } : {}) } : { purpose: "none", need: f.need.trim() };
        await registriesApi.create("next_step", { subject_key: x.content_id, action: "RECORD", value, brand_id: brandId, note: null }, newKey());
      })
      .then((ok) => ok && onDone());
  return (
    <form className="stack" data-testid="next-step-form" onSubmit={(e) => { e.preventDefault(); if (!missing && !act.busy) void save(); }}>
      <div className="grid grid-2">
        <label className="field">
          <span>Purpose</span>
          <select className="select" value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })} data-testid="next-step-purpose">
            {v.purposes.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
          </select>
        </label>
        {TEXTS.filter(([k]) => asks || k === "need").map(([k, label, max]) => (
          <label key={k} className="field">
            <span>{label}</span>
            <input className="input" maxLength={max} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} data-testid={`next-step-${k}`} />
          </label>
        ))}
        {follow ? <ChannelChoice brandId={brandId} value={account} onChange={setAccount} /> : null}
        {asks ? (
          <label className="field">
            <span>Where it stands</span>
            <select className="select" value={f.where} onChange={(e) => setF({ ...f, where: e.target.value })} data-testid="next-step-where">
              {v.places.filter((p) => (x.platform === "youtube" ? p.key !== "text" : p.key === "text")).map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
            </select>
          </label>
        ) : null}
      </div>
      <div className="btn-row">
        <button type="submit" className="btn btn-sm btn-primary" disabled={missing || act.busy} data-testid="next-step-save">Save for the second person</button>
        <button type="button" className="btn btn-sm" onClick={onClose}>Cancel</button>
      </div>
      <ActionStatus a={act} testId="next-step" />
    </form>
  );
}

/** The own channel an invitation leads to; its page goes into the field for the registered page. */
function ChannelChoice({ brandId, value, onChange }: { brandId: string; value: string; onChange: (id: string) => void }) {
  const load = useCallback(async () => (await accountsApi.list(null, { brand_id: brandId, limit: 100 })).items as AccountRow[], [brandId]);
  const { state } = useSandbox<AccountRow[]>("connected-sandbox", load);
  return (
    <label className="field">
      <span>Channel (put its page into the field of the registered page)</span>
      <select className="select" value={value} onChange={(e) => onChange(e.target.value)} data-testid="next-step-account">
        <option value="">{state.error ? "The accounts could not be read" : !state.data ? "Loading…" : state.data.length ? "Choose a channel" : "This brand has no account yet"}</option>
        {(state.data ?? []).map((a) => <option key={a.account_id} value={a.account_id}>{platformLabel(a.platform)} · {a.display_name}</option>)}
      </select>
    </label>
  );
}

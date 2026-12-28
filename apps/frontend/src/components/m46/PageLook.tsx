"use client";

/**
 * A person looked at a page on a phone (Mission 46, CA44-C121): buttons and fields large enough, the form refuses wrong input, the page after
 * sending appears. Kept in the registry "page_look" for the page as it was read; another person approves it. No page is opened or run here.
 */
import { useId, useState } from "react";
import type { GuardianLink, LinkLook } from "../../contracts/generated";
import { registriesApi } from "../../lib/registries-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { today } from "../../lib/guardian-ops-client";
import { useClientRead } from "../ClientReadGate";
import { newKey, useActorRoles, usePropertyLimit, WHOLE_BRAND } from "../forms/shared";
import { ActionStatus, RoleNote, useAction } from "../m37/common";
import { Field } from "../m45/fields";
import { RegistryReview } from "../m45/RegistryReview";

const STATE: Record<LinkLook["state"], string> = {
  in_order: "Looked at by a person: in order.", problem: "Looked at by a person: there is a problem.", out_of_date: "The page changed since a person looked at it. Somebody has to look again.",
  waiting: "A person looked at it. It counts after another person approved it.", rejected: "Another person rejected this look.",
};
const ASKED = [
  { key: "notice", label: "Do you see the registered notice?", options: [["seen", "Yes, I can read it"], ["not_seen", "No"]] },
  { key: "touch", label: "Can you hit buttons and fields with a finger?", options: [["easy", "Yes, easily"], ["too_small", "No, too small or too close together"]] },
  { key: "form", label: "Does the form refuse wrong input?", options: [["refuses_wrong_input", "Yes, it says what is wrong"], ["accepts_wrong_input", "No, it takes wrong input"], ["no_form", "There is no form"]] },
  { key: "thanks", label: "Does a page appear after sending?", options: [["appears", "Yes"], ["does_not_appear", "No"], ["no_form", "There is no form"]] },
] as const;
type Key = (typeof ASKED)[number]["key"];
const said = (key: Key, value: string) => ASKED.find((a) => a.key === key)?.options.find(([v]) => v === value)?.[1] ?? value;
const EMPTY = { on: "", device: "", remark: "", notice: "", touch: "", form: "", thanks: "" };

export function PageLook({ link, client, onDone }: { link: GuardianLink; client: boolean; onDone: () => void }) {
  const id = useId();
  const act = useAction();
  const reading = useClientRead();
  const roles = useActorRoles("connected-sandbox");
  const limit = usePropertyLimit("connected-sandbox", WHOLE_BRAND);
  const [open, setOpen] = useState(false);
  const [f, setF] = useState(EMPTY);
  const { look, look_sha256: digest, state } = link.content;
  if (state === "not_asked") return null;
  const block = roleBlock(roles, ROLE_REQUIREMENTS.registryAuthor) ?? limit;
  const fits = (f.form === "no_form") === (f.thanks === "no_form");
  const ready = !!digest && !!f.on && f.device.trim().length >= 3 && ASKED.every((a) => f[a.key]) && fits;
  const save = () =>
    void act
      .run(async () => {
        const value = { looked_on: f.on, page_sha256: digest, device: f.device.trim(), notice: f.notice, touch: f.touch, form: f.form, thanks: f.thanks, ...(f.remark.trim() ? { remark: f.remark.trim() } : {}) };
        await registriesApi.create("page_look", { subject_key: link.url, action: "RECORD", value, brand_id: link.brand_id, note: null }, newKey());
        return "Stored. It counts after another person approved it.";
      })
      .then((ok) => {
        if (!ok) return;
        setOpen(false);
        setF(EMPTY);
        onDone();
      });
  return (
    <div className="stack" style={{ gap: 6, marginTop: "0.4rem", whiteSpace: "normal" }} data-testid="page-look" data-state={look?.state ?? "none"}>
      <span className="small">{look ? STATE[look.state] : "Not looked at by a person."}</span>
      {look ? (
        <span className="small muted" data-testid="page-look-record">{look.looked_by}, {look.looked_on}, {look.device}. Notice: {said("notice", look.notice)}. Buttons and fields: {said("touch", look.touch)}. Wrong input: {said("form", look.form)}. After sending: {said("thanks", look.thanks)}.{look.remark ? ` ${look.remark}` : ""}{look.approved_by && look.state !== "rejected" ? ` Approved by ${look.approved_by}.` : ""}</span>
      ) : null}
      {client && look?.state === "waiting" ? <RegistryReview registry="page_look" brandId={link.brand_id} entry={look} roles={roles} onDone={onDone} testId="page-look" /> : null}
      {!client || reading ? null : !digest ? <span className="small muted">Check the link first: a look is about the page as it was read.</span> : block ? <RoleNote reason={block} testId="page-look-role" /> : open ? (
        <form className="stack" data-testid="page-look-form" onSubmit={(e) => { e.preventDefault(); if (ready && !act.busy) save(); }}>
          <p className="field-hint" style={{ margin: 0 }}>Open <a href={link.url} target="_blank" rel="noreferrer">the page</a> on a phone. Send the form only with made-up data.</p>
          <Field id={`${id}-d`} label="Day you looked"><input id={`${id}-d`} className="input" type="date" max={today()} value={f.on} onChange={(e) => setF({ ...f, on: e.target.value })} data-testid="page-look-on" /></Field>
          <Field id={`${id}-p`} label="Phone and browser"><input id={`${id}-p`} className="input" maxLength={100} value={f.device} onChange={(e) => setF({ ...f, device: e.target.value })} data-testid="page-look-device" /></Field>
          {ASKED.map((a) => (
            <Field key={a.key} id={`${id}-${a.key}`} label={a.label}>
              <select id={`${id}-${a.key}`} className="select" value={f[a.key]} onChange={(e) => setF({ ...f, [a.key]: e.target.value })} data-testid={`page-look-says-${a.key}`}>
                <option value="">Choose</option>
                {a.options.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
              </select>
            </Field>
          ))}
          <Field id={`${id}-r`} label="What else you saw (may stay empty)"><input id={`${id}-r`} className="input" maxLength={500} value={f.remark} onChange={(e) => setF({ ...f, remark: e.target.value })} data-testid="page-look-remark" /></Field>
          <div className="btn-row">
            <button type="submit" className="btn btn-sm btn-primary" disabled={!ready || act.busy} data-testid="page-look-save">Save for the second person</button>
            <button type="button" className="btn btn-sm" onClick={() => setOpen(false)}>Cancel</button>
          </div>
          {f.form && f.thanks && !fits ? <p className="field-hint" style={{ margin: 0 }}>Without a form there is no page after sending: both answers have to fit.</p> : null}
        </form>
      ) : <div className="btn-row"><button type="button" className="btn btn-sm" onClick={() => setOpen(true)} data-testid="page-look-open">I looked at it on a phone</button></div>}
      <ActionStatus a={act} testId="page-look" />
    </div>
  );
}

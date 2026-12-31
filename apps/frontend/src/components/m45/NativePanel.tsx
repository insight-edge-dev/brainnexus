"use client";

/**
 * Mission 45 (T08): the same piece in the text, format and details of each allowed platform. A version is made from the words of the
 * piece, people edit it, and each revision needs its own approval. Platforms that are off are only named.
 */
import { useCallback, useId, useState, type ReactNode } from "react";
import type { NativeBodyIn, NativeFormat, NativeVersion, NativeView } from "../../contracts/generated";
import { shortId } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { openChecks, passportApi } from "../../lib/passport-client";
import { useSandbox } from "../../lib/use-sandbox";
import { WHY_NOT_DECIDE } from "../../lib/who-decides";
import { usePropertyLimit, WHOLE_BRAND } from "../forms/shared";
import { ActionStatus, ReasonDialog, RoleNote, useAction, type Action } from "../m37/common";
import { SectionGate } from "../m41/common";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Notice } from "../ui/primitives";
import { WhatsAppPlan } from "../m44/PlanWhatsApp";
import { isChannelPlatform } from "../../lib/channels-client";
import { ChannelPlan } from "../channels/PlanChannel";
import { YouTubePlan } from "../m44/PlanYouTube";
import { ApprovalChecks, CheckList } from "./PassportPanel";

type Settings = { max_title: number | null; max_text: number | null; points: "full" | "headings"; bold_title: boolean; footer: string | null; tags: string[] };
const FROM: Record<string, string> = { platform: "the limits of the platform", brand: "the settings of the brand", property: "the settings of this place" };
const madeWith = (ref: string) => FROM[ref.split(":")[0]] ?? "the limits of the platform";
const words = (v: string) => v.split(",").map((x) => x.trim()).filter(Boolean);

function EditForm({ v, busy, onSave, onCancel }: { v: NativeVersion; busy: boolean; onSave: (b: NativeBodyIn) => void; onCancel: () => void }) {
  const id = useId();
  const [b, setB] = useState({ title: v.body.title ?? "", description: v.body.description ?? "", text: v.body.text ?? "", tags: v.body.tags.join(", "), poll_question: v.body.poll_question ?? "", poll_options: v.body.poll_options.join("\n") });
  const has = (f: string) => v.fields.includes(f);
  const area = (k: "description" | "text", label: string) => (
    <div className="field">
      <label htmlFor={`${id}-${k}`}>{label}</label>
      <textarea id={`${id}-${k}`} className="textarea" rows={8} value={b[k]} maxLength={10000} onChange={(e) => setB({ ...b, [k]: e.target.value })} data-testid={`native-edit-${k}`} />
      <span className="field-hint">{b[k].length} characters</span>
    </div>
  );
  return (
    <form
      className="stack"
      data-testid="native-edit"
      onSubmit={(e) => {
        e.preventDefault();
        onSave({
          ...(has("title") ? { title: b.title } : {}),
          ...(has("description") ? { description: b.description } : {}),
          ...(has("text") ? { text: b.text } : {}),
          ...(has("tags") ? { tags: words(b.tags) } : {}),
          ...(has("poll_question") ? { poll_question: b.poll_question, poll_options: b.poll_options.split("\n").map((x) => x.trim()).filter(Boolean) } : {}),
        });
      }}
    >
      {has("title") ? (
        <div className="field">
          <label htmlFor={`${id}-t`}>Title</label>
          <input id={`${id}-t`} className="input" value={b.title} maxLength={300} onChange={(e) => setB({ ...b, title: e.target.value })} data-testid="native-edit-title" />
        </div>
      ) : null}
      {has("text") ? area("text", "Text") : null}
      {has("description") ? area("description", "Text under the video") : null}
      {has("tags") ? (
        <div className="field">
          <label htmlFor={`${id}-g`}>Tags, separated by commas</label>
          <input id={`${id}-g`} className="input" value={b.tags} onChange={(e) => setB({ ...b, tags: e.target.value })} data-testid="native-edit-tags" />
        </div>
      ) : null}
      {has("poll_question") ? (
        <>
          <div className="field">
            <label htmlFor={`${id}-q`}>Question</label>
            <input id={`${id}-q`} className="input" value={b.poll_question} maxLength={500} onChange={(e) => setB({ ...b, poll_question: e.target.value })} data-testid="native-edit-question" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-o`}>Answers, one per line</label>
            <textarea id={`${id}-o`} className="textarea" value={b.poll_options} onChange={(e) => setB({ ...b, poll_options: e.target.value })} data-testid="native-edit-options" />
          </div>
        </>
      ) : null}
      <span className="btn-row">
        <button type="submit" className="btn btn-primary" disabled={busy} data-testid="native-edit-save">
          Save as a new revision
        </button>
        <button type="button" className="btn" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </span>
    </form>
  );
}

/** What differs for a post that is no version of a piece (``OwnPosts``): where it is sent, and its own form. */
export type Ops = { ask: () => Promise<unknown>; withdraw: (note: string) => Promise<unknown>; form: (close: () => void) => ReactNode };

export function Version({ v, contentId, brandId, can, a, act, ops, children }: { v: NativeVersion; contentId: string; brandId: string | null; can: boolean; a: Action; act: Act; ops?: Ops; children?: ReactNode }) {
  const [mode, setMode] = useState<"" | "edit" | "withdraw" | "approve" | "reject">("");
  const [confirmed, setConfirmed] = useState<string[]>([]);
  const { stops, look } = openChecks(v.checks);
  const ap = v.approval;
  const blocked = ap?.why_not ?? null; // the server says it with the answer and checks it again when somebody decides
  const noPublish = blocked ?? ap?.why_not_publish ?? null; // refusing it can still be possible
  const why = useId();
  const close = () => setMode("");
  const files = Object.entries(v.files).flatMap(([k, list]) => list.map((sha) => `${k === "media" ? "file" : k} ${shortId(sha, 8)}`));
  const decision = (yes: boolean, note: string | null) => ({
    decision: yes ? ("approve" as const) : ("reject" as const),
    asset_hash: ap?.asset_hash ?? "",
    content_version: ap?.content_version ?? null,
    note,
    ...(yes ? { for_publication: true, passport_sha256: v.passport_sha256, confirmed_checks: confirmed } : {}),
  });
  const status = v.withdrawn ? "Withdrawn" : !ap ? "Draft" : ap.decision === "PENDING" ? "Waits for approval" : ap.decision === "GO" ? (v.changed_after_approval ? "Changed after approval" : ap.for_publication ? "Approved for publication" : "Approved in the rehearsal") : "Refused";
  return (
    <article className="card" data-testid="native-version" data-format={`${v.platform}/${v.format}`} data-status={status} data-revision={v.revision}>
      <div className="card-head">
        <h3 style={{ margin: 0 }}>{v.label}</h3>
        <span className="small">
          <span className={`badge ${status === "Approved for publication" ? "badge-ok" : status === "Withdrawn" ? "badge-neutral" : "badge-warn"}`}>{status}</span> <span className="muted">{v.language ? `${v.language === "hi" ? "Hindi" : "English"}, revision ${v.revision}` : `Revision ${v.revision}`}</span>
        </span>
      </div>
      <div className="card-body stack">
        {mode === "edit" && ops ? ops.form(close) : mode === "edit" ? (
          <EditForm v={v} busy={a.busy} onCancel={close} onSave={(b) => act(() => passportApi.editNative(contentId, v.native_id, v.revision, b), "Saved. This revision needs its own approval.", close)} />
        ) : (
          <div className="stack" style={{ gap: "0.5rem" }}>
            {v.body.title ? <strong>{v.body.title}</strong> : null}
            {v.body.text || v.body.description ? (
              <p className="small" lang={v.language ?? undefined} style={{ whiteSpace: "pre-wrap", margin: 0, overflowWrap: "anywhere" }} data-testid="native-text">{v.body.text ?? v.body.description}</p>
            ) : null}
            {v.body.poll_question ? (
              <div className="small">
                <strong>{v.body.poll_question}</strong>
                <ul>{v.body.poll_options.map((o) => <li key={o}>{o}</li>)}</ul>
              </div>
            ) : null}
            {v.body.tags.length ? <p className="small muted" style={{ margin: 0 }}>Tags: {v.body.tags.join(", ")}</p> : null}
            <p className="small muted" style={{ margin: 0 }}>
              {files.length ? `With ${files.join(", ")}. ` : "Text only. "}
              Made with {madeWith(v.settings_from)}. {v.note ?? ""}
            </p>
            {children}
          </div>
        )}
        {!v.withdrawn ? (
          <details open={stops.length > 0}>
            <summary className="small">Checks: {stops.length ? `${stops.length} not fine` : look.length ? `${look.length} to look at` : "all fine"}</summary>
            <div style={{ marginTop: "0.5rem" }}>
              <CheckList checks={v.checks} testId="native-checks" />
            </div>
          </details>
        ) : null}
        {can && !v.withdrawn && mode !== "edit" ? (
          <span className="btn-row">
            <button type="button" className="btn btn-sm" onClick={() => setMode("edit")} data-testid="native-edit-open">Edit</button>
            {!ap ? (
              <button type="button" className="btn btn-sm" disabled={a.busy} data-testid="native-ask" onClick={() => act(() => (ops ? ops.ask() : passportApi.askNative(contentId, v.native_id, v.revision)), "Another person can approve it now.")}>
                Ask for approval
              </button>
            ) : null}
            {ap?.decision === "PENDING" ? (
              <>
                <button type="button" className="btn btn-sm btn-success" disabled={!!noPublish} aria-describedby={noPublish ? why : undefined} onClick={() => { a.reset(); setConfirmed([]); setMode("approve"); }} data-testid="native-approve">Approve for publication</button>
                <button type="button" className="btn btn-sm" disabled={!!blocked} aria-describedby={blocked ? why : undefined} onClick={() => { a.reset(); setMode("reject"); }} data-testid="native-reject">Refuse</button>
              </>
            ) : null}
            <button type="button" className="btn btn-sm" onClick={() => { a.reset(); setMode("withdraw"); }} data-testid="native-withdraw">Withdraw</button>
          </span>
        ) : null}
        {can && !v.withdrawn && mode !== "edit" && noPublish && ap?.decision === "PENDING" ? (
          <div id={why}>
            <RoleNote reason={`${WHY_NOT_DECIDE[noPublish] ?? WHY_NOT_DECIDE.ROLE}.${blocked ? "" : " You can still refuse it."}`} testId="native-blocked" />
          </div>
        ) : null}
        {can && brandId && status === "Approved for publication" && ap && !["poll", "community"].includes(v.format) ? (
          v.platform === "youtube" ? <YouTubePlan approvalId={ap.approval_id} brandId={brandId} onDone={() => undefined} /> : isChannelPlatform(v.platform) ? <ChannelPlan platform={v.platform} approvalId={ap.approval_id} brandId={brandId} onDone={() => undefined} /> : <WhatsAppPlan approvalId={ap.approval_id} brandId={brandId} onDone={() => undefined} />
        ) : null}
        {mode === "approve" ? (
          <ConfirmDialog
            title={`Approve: ${v.label}`}
            confirmLabel="Approve for publication"
            confirmTone="success"
            busy={a.busy}
            confirmDisabled={stops.length > 0 || look.some((c) => !confirmed.includes(c.key))}
            onCancel={close}
            testId="native-approve-dialog"
            onConfirm={() => act(() => passportApi.decide(ap!.approval_id, decision(true, null)), (r) => ((r as { decision?: string }).decision === "PENDING" ? "Your signature is recorded. The approval is not complete yet: another person has to sign as well. The approvals page names who is missing." : "Approved for publication. Nothing was sent."), close)}
          >
            <p className="small">You approve exactly these words and files, revision {v.revision}. Any change needs a new approval.</p>
            <ApprovalChecks checks={v.checks} confirmed={confirmed} onChange={setConfirmed} />
            {a.error ? <ActionStatus a={{ done: null, error: a.error }} testId="native-approve" /> : null}
          </ConfirmDialog>
        ) : null}
        {mode === "reject" || mode === "withdraw" ? (
          <ReasonDialog
            title={mode === "reject" ? `Refuse: ${v.label}` : `Withdraw: ${v.label}`}
            confirmLabel={mode === "reject" ? "Refuse" : "Withdraw"}
            tone="danger"
            busy={a.busy}
            minLength={5}
            reasonLabel="Reason"
            onCancel={close}
            testId="native-reason-dialog"
            onConfirm={(note) =>
              mode === "reject"
                ? act(() => passportApi.decide(ap!.approval_id, decision(false, note)), "Refused.", close)
                : act(() => (ops ? ops.withdraw(note) : passportApi.withdrawNative(contentId, v.native_id, v.revision, note)), "Withdrawn.", close)
            }
          >
            {a.error ? <ActionStatus a={{ done: null, error: a.error }} testId="native-reason" /> : null}
          </ReasonDialog>
        ) : null}
      </div>
    </article>
  );
}

function SettingsForm({ f, busy, hasPlace, limit, onSave, onCancel }: { f: NativeFormat; busy: boolean; hasPlace: boolean; limit: string | null; onSave: (s: Settings, whole: boolean) => void; onCancel: () => void }) {
  const id = useId();
  const [s, setS] = useState<Settings>(f.settings as Settings);
  const [tags, setTags] = useState(s.tags.join(", "));
  const [whole, setWhole] = useState(!hasPlace);
  const num = (v: string) => (v ? Number(v) : null);
  const titled = f.limits.some((l) => l.field === "title");
  return (
    <form
      className="stack"
      data-testid="native-settings-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSave({ ...s, footer: s.footer?.trim() || null, tags: words(tags) }, whole);
      }}
    >
      <div className="toolbar">
        {titled ? (
          <div className="field">
            <label htmlFor={`${id}-mt`}>Longest title</label>
            <input id={`${id}-mt`} className="input" type="number" min={10} max={100} value={s.max_title ?? ""} onChange={(e) => setS({ ...s, max_title: num(e.target.value) })} data-testid="native-set-title" />
          </div>
        ) : null}
        <div className="field">
          <label htmlFor={`${id}-mx`}>Longest text</label>
          <input id={`${id}-mx`} className="input" type="number" min={50} max={5000} value={s.max_text ?? ""} onChange={(e) => setS({ ...s, max_text: num(e.target.value) })} data-testid="native-set-text" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-p`}>Points of the piece</label>
          <select id={`${id}-p`} className="select" value={s.points} onChange={(e) => setS({ ...s, points: e.target.value as Settings["points"] })}>
            <option value="full">With their explanation</option>
            <option value="headings">Headings only</option>
          </select>
        </div>
      </div>
      <div className="field">
        <label htmlFor={`${id}-f`}>Last line of every text (optional)</label>
        <input id={`${id}-f`} className="input" maxLength={300} value={s.footer ?? ""} onChange={(e) => setS({ ...s, footer: e.target.value })} data-testid="native-set-footer" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-g`}>Usual tags, separated by commas (optional)</label>
        <input id={`${id}-g`} className="input" value={tags} onChange={(e) => setTags(e.target.value)} />
      </div>
      {limit ? (
        <RoleNote reason={hasPlace ? "These settings are for the place of this piece. Those of the whole brand are changed by somebody who works for the whole brand." : limit} testId="native-settings-limit" />
      ) : hasPlace ? (
        <label className="row small" style={{ gap: "0.4rem" }}>
          <input type="checkbox" checked={whole} onChange={(e) => setWhole(e.target.checked)} /> For the whole brand, not only the place of this piece
        </label>
      ) : null}
      <span className="btn-row">
        <button type="submit" className="btn btn-primary" disabled={busy || (!!limit && !hasPlace)} data-testid="native-settings-save">Save the settings</button>
        <button type="button" className="btn" onClick={onCancel} disabled={busy}>Cancel</button>
      </span>
    </form>
  );
}

export type Act = (fn: () => Promise<unknown>, done: string | ((answer: unknown) => string), after?: () => void) => void;

export function NativePanel({ mode, contentId, brandId, tenant }: { mode: ApiMode; contentId: string; brandId: string | null; tenant: string | null }) {
  const load = useCallback(() => passportApi.native(contentId, tenant), [contentId, tenant]);
  const s = useSandbox<NativeView>(mode, load);
  const a = useAction();
  const [setting, setSetting] = useState<string | null>(null);
  const limit = usePropertyLimit(mode, WHOLE_BRAND);
  const act: Act = (fn, done, after) =>
    void a
      .run(async () => {
        const answer = await fn();
        s.refresh();
        return typeof done === "string" ? done : done(answer);
      })
      .then((ok) => {
        if (ok) after?.();
      });
  return (
    <div className="stack" data-testid="native">
      <ActionStatus a={a} testId="native-action" />
      <SectionGate state={s.state} retry={s.retry} what="Platform versions" testId="native-state">
        {(d) => (
          <>
            {d.versions.map((v) => (
              <Version key={`${v.native_id}:${v.revision}`} v={v} contentId={contentId} brandId={brandId} can={d.can_change} a={a} act={act} />
            ))}
            <section className="card">
              <div className="card-head">
                <h2>Make a version for a platform</h2>
                <span className="small muted">Own text, format and details for each place.</span>
              </div>
              <div className="card-body stack">
                <RoleNote reason={d.why_not} testId="native-why-not" />
                <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0, gap: "0.75rem" }} data-testid="native-formats">
                  {d.formats.map((f) => {
                    const key = `${f.platform}/${f.format}`;
                    const have = d.versions.find((v) => `${v.platform}/${v.format}` === key && !v.withdrawn);
                    return (
                      <li key={key} data-testid="native-format" data-format={key} data-available={f.available}>
                        <div className="row" style={{ justifyContent: "space-between", gap: "0.5rem", flexWrap: "wrap" }}>
                          <span>
                            <strong className="small">{f.label}</strong>
                            <span className="small muted" style={{ display: "block" }}>
                              {f.reason ?? `Uses ${madeWith(f.settings_from)}.`}
                            </span>
                          </span>
                          {d.can_change ? (
                            <span className="btn-row">
                              <button type="button" className="btn btn-sm" onClick={() => setSetting(setting === key ? null : key)} data-testid="native-settings">Settings</button>
                              <button type="button" className="btn btn-sm" disabled={!f.available || a.busy} data-testid="native-make" onClick={() => act(() => passportApi.makeNative(contentId, f.platform, f.format), "Made. Read it, change it if needed, then ask for its approval.")}>
                                {have ? "Make again" : "Make"}
                              </button>
                            </span>
                          ) : null}
                        </div>
                        {setting === key ? (
                          <SettingsForm
                            f={f}
                            busy={a.busy}
                            hasPlace={!!d.property_id}
                            limit={limit}
                            onCancel={() => setSetting(null)}
                            onSave={(v, whole) => act(() => passportApi.nativeSettings(contentId, { platform: f.platform, format: f.format, settings: v, whole_brand: whole }), "Saved. It applies to versions made from now on.", () => setSetting(null))}
                          />
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
                {d.off.length ? <Notice>Switched off here, so nothing is made for them: {d.off.map((o) => o.label).join(", ")}.</Notice> : null}
              </div>
            </section>
          </>
        )}
      </SectionGate>
    </div>
  );
}

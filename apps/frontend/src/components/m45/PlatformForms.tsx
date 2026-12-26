"use client";
/** The form fields of the platforms page: a channel from the list, the words of a post, figures and comments line by line. */
import { useCallback, useId, type ReactNode } from "react";
import type { PlatformChannelConfigList } from "../../contracts/generated";
import { platformLabel } from "../../lib/format";
import { EMPTY_COMMENT, EMPTY_FIGURE, type CommentRow, type FigureRow, type PostDraft, type PostPlatform } from "../../lib/platform-forms";
import { platformsApi } from "../../lib/platforms-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectionError } from "../ConnectionError";

export type Channel = PlatformChannelConfigList["items"][number];

export function useChannels(brand: string) {
  return useSandbox<PlatformChannelConfigList>("connected-sandbox", useCallback(() => platformsApi.channels(brand), [brand]));
}

export function ChannelSelect({ s, value, onChange, testId }: { s: ReturnType<typeof useChannels>; value: string; onChange: (id: string) => void; testId: string }) {
  const id = useId();
  if (s.state.status === "error" && s.state.error) return <ConnectionError error={s.state.error} onRetry={s.retry} />;
  const items = s.state.data?.items;
  return (
    <div className="field">
      <label htmlFor={id}>Channel</label>
      <select id={id} className="select" value={value} disabled={!items?.length} onChange={(e) => onChange(e.target.value)} data-testid={testId}>
        <option value="">{!items ? "Loading…" : items.length ? "Choose a channel" : "No channel of this brand yet"}</option>
        {items?.map((c) => (
          <option key={c.channel_id} value={c.channel_id}>
            {c.display_name || c.label} · {platformLabel(c.platform)}
          </option>
        ))}
      </select>
    </div>
  );
}

const MEDIA: [PostDraft["media"], string][] = [["none", "Text only"], ["image", "Picture"], ["video", "Video"], ["document", "Document"], ["audio", "Audio"]];

/** `words`: only the words are asked for; the file is not part of what is checked. */
export function PostFields({ platform, d, onChange, testId, words = false }: { platform: PostPlatform; d: PostDraft; onChange: (d: PostDraft) => void; testId: string; words?: boolean }) {
  const id = useId();
  const set = (p: Partial<PostDraft>) => onChange({ ...d, ...p });
  return (
    <div className="stack" data-testid={testId}>
      <div className="grid grid-2">
        {platform === "youtube" ? (
          <>
            <div className="field">
              <label htmlFor={`${id}-f`}>Kind of video</label>
              <select id={`${id}-f`} className="select" value={d.format} onChange={(e) => set({ format: e.target.value as PostDraft["format"] })}>
                <option value="short_video">Short</option>
                <option value="long_video">Long video</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor={`${id}-t`}>Title</label>
              <input id={`${id}-t`} className="input" maxLength={2000} value={d.title} onChange={(e) => set({ title: e.target.value })} data-testid={`${testId}-title`} />
            </div>
          </>
        ) : words ? null : (
          <div className="field">
            <label htmlFor={`${id}-m`}>What is posted</label>
            <select id={`${id}-m`} className="select" value={d.media} onChange={(e) => set({ media: e.target.value as PostDraft["media"] })}>
              {MEDIA.map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>
      <div className="field">
        <label htmlFor={`${id}-x`}>{platform === "youtube" ? "Description" : "Text"}</label>
        <textarea id={`${id}-x`} className="input" rows={3} maxLength={20000} value={d.text} onChange={(e) => set({ text: e.target.value })} data-testid={`${testId}-text`} />
      </div>
      {platform === "youtube" ? (
        <div className="field">
          <label htmlFor={`${id}-g`}>Tags, separated by commas (optional)</label>
          <input id={`${id}-g`} className="input" maxLength={2000} value={d.tags} onChange={(e) => set({ tags: e.target.value })} />
        </div>
      ) : null}
    </div>
  );
}

function Lines<R>({ rows, onChange, empty, line, what }: { rows: R[]; onChange: (r: R[]) => void; empty: R; line: (r: R, set: (p: Partial<R>) => void, i: number) => ReactNode; what: string }) {
  return (
    <div className="stack">
      {rows.map((r, i) => (
        <fieldset key={i} className="grid grid-3" style={{ border: 0, padding: 0, margin: 0, alignItems: "end" }} data-testid="platform-import-line">
          <legend className="sr-only">
            {what} {i + 1}
          </legend>
          {line(r, (p) => onChange(rows.map((x, k) => (k === i ? { ...x, ...p } : x))), i)}
          {rows.length > 1 ? (
            <button type="button" className="btn btn-sm" onClick={() => onChange(rows.filter((_, k) => k !== i))}>
              Remove line {i + 1}
            </button>
          ) : null}
        </fieldset>
      ))}
      <div>
        <button type="button" className="btn btn-sm" disabled={rows.length >= 50} onClick={() => onChange([...rows, empty])} data-testid="platform-import-add">
          Add a line
        </button>
      </div>
    </div>
  );
}

const field = (label: string, value: string, set: (v: string) => void, max: number, testId?: string) => (
  <label className="field">
    <span>{label}</span>
    <input className="input" maxLength={max} value={value} onChange={(e) => set(e.target.value)} data-testid={testId} />
  </label>
);

export function FigureLines({ rows, onChange }: { rows: FigureRow[]; onChange: (r: FigureRow[]) => void }) {
  return (
    <Lines
      rows={rows}
      onChange={onChange}
      empty={EMPTY_FIGURE}
      what="Figure"
      line={(r, set) => (
        <>
          {field("Figure, as the platform calls it", r.metric, (metric) => set({ metric }), 300, "figure-name")}
          {field("Number (empty: not reported)", r.value, (value) => set({ value }), 20, "figure-value")}
          {field("What it counts", r.definition, (definition) => set({ definition }), 300, "figure-definition")}
        </>
      )}
    />
  );
}

const KINDS: [CommentRow["kind"], string][] = [["question", "Question"], ["feedback", "Opinion"], ["poll_response", "Answer to a poll"], ["community_note", "Note from the community"]];

export function CommentLines({ rows, onChange }: { rows: CommentRow[]; onChange: (r: CommentRow[]) => void }) {
  return (
    <Lines
      rows={rows}
      onChange={onChange}
      empty={EMPTY_COMMENT}
      what="Comment"
      line={(r, set) => (
        <>
          <label className="field">
            <span>Kind</span>
            <select className="select" value={r.kind} onChange={(e) => set({ kind: e.target.value as CommentRow["kind"] })}>
              {KINDS.map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {field("What people said, without names", r.text, (text) => set({ text }), 1000, "comment-text")}
          {field("How often", r.count, (count) => set({ count }), 7, "comment-count")}
        </>
      )}
    />
  );
}

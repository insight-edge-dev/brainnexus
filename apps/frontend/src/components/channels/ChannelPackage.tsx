"use client";

/** What a job for a Telegram channel or a Facebook Page would send, exactly (Mission 48; PROPOSED). The backend makes it from the job; nothing is sent here. */
import { useCallback } from "react";
import type { ChannelPackage as Package, ChannelPreview } from "../../contracts/generated";
import { CHANNEL_WORDS, channelsApi, type ChannelPlatform } from "../../lib/channels-client";
import { shortId } from "../../lib/format";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError } from "../m37/common";

const KIND = { none: "Text", image: "Picture", album: "Pictures", video: "Film" } as const;

function facts(f: Package["files"][number]): string {
  return [
    f.mime_type,
    f.width && f.height ? `${f.width}×${f.height}` : null,
    f.duration_seconds ? `${Math.round(f.duration_seconds)} s` : null,
    `${(f.file_size_bytes / 1_000_000).toFixed(2)} MB`,
  ]
    .filter(Boolean)
    .join(" · ");
}

export function ChannelSheet({ s }: { s: Omit<Package, "job_id" | "account_name"> | Omit<ChannelPreview, "approval_id" | "warnings"> }) {
  const say = CHANNEL_WORDS[s.platform];
  return (
    <>
      <dl className="kv" data-testid="channel-sheet">
        <dt>{say.unit === "Page" ? "Page" : "Channel"}</dt>
        <dd>
          {s.channel ? (
            <>
              {s.channel.title ?? "not reported"} <span className="small muted">· {s.channel.external_id}{s.channel.synthetic ? " · practice" : ""}</span>
            </>
          ) : (
            "none is connected"
          )}
        </dd>
        <dt>Sent as</dt>
        <dd>{KIND[s.media_type]}</dd>
        {s.files.map((f, i) => (
          <FileRow key={f.sha256} n={s.files.length > 1 ? i + 1 : null} text={facts(f)} sha={f.sha256} />
        ))}
        <dt>Who can see it</dt>
        <dd data-testid="channel-sheet-seen">{s.visibility === "public" ? "Everybody, at once" : "Not public: only the people who run the Page"}</dd>
        <dt>Paid promotion</dt>
        <dd>{s.paid_promotion === null ? "not reported" : s.paid_promotion ? "yes" : "no"}</dd>
        {s.contains_synthetic_media === null ? null : (
          <>
            <dt>Marked as made with AI</dt>
            <dd>{s.contains_synthetic_media ? "yes" : "no"}</dd>
          </>
        )}
      </dl>
      <span className="field-label">Text ({s.characters} characters)</span>
      <pre className="mono" data-testid="channel-sheet-text" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: "20rem", overflow: "auto" }} tabIndex={0} aria-label="Text of the post">
        {s.text}
      </pre>
    </>
  );
}

function FileRow({ n, text, sha }: { n: number | null; text: string; sha: string }) {
  return (
    <>
      <dt>File{n ? ` ${n}` : ""}</dt>
      <dd>
        {text} <span className="small muted">· {shortId(sha, 12)}</span>
      </dd>
    </>
  );
}

export function ChannelPackage({ platform, jobId, version }: { platform: ChannelPlatform; jobId: string; version: number }) {
  const load = useCallback(() => channelsApi(platform).contentPackage(jobId), [platform, jobId, version]); // eslint-disable-line react-hooks/exhaustive-deps
  const { state: s } = useSandbox<Package>("connected-sandbox", load);
  return (
    <section className="stack" data-testid="channel-package" aria-label="What would be sent">
      <h3>What would be sent</h3>
      {s.error ? <ActionError error={s.error} testId="channel-package-error" /> : s.data ? <ChannelSheet s={s.data} /> : <p className="small muted" role="status">Loading…</p>}
    </section>
  );
}

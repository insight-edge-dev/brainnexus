"use client";

/**
 * What a YouTube job would send, and its package for an upload by hand (Mission 45). The backend makes both from the job and
 * says whether anything may be uploaded; this page never does.
 */
import { useCallback, useState } from "react";
import type { YouTubePackage as Package, YouTubePreview } from "../../contracts/generated";
import { useSandbox } from "../../lib/use-sandbox";
import { youtubeApi, youtubePackageUrl } from "../../lib/publishing-client";
import { ActionError } from "../m37/common";
import { Notice } from "../ui/primitives";

const ROLE = { video: "Video", cover: "Cover", captions: "Captions" } as const;

function facts(f: Package["files"][number]): string {
  return [
    f.width && f.height ? `${f.width}×${f.height}` : null,
    f.seconds ? `${Math.floor(f.seconds / 60)}:${String(Math.round(f.seconds % 60)).padStart(2, "0")} min` : null,
    f.bytes ? `${(f.bytes / 1_000_000).toFixed(1)} MB` : null,
    f.in_library ? null : "not in the media library",
  ]
    .filter(Boolean)
    .join(" · ");
}

/** Every word, file and setting, exactly as in the job. */
export function YouTubeSheet({ s }: { s: Omit<YouTubePreview, "account_id" | "approval_id" | "planned_at" | "warnings"> }) {
  return (
    <>
      <dl className="kv" data-testid="yt-sheet">
        <dt>Channel</dt>
        <dd>
          {s.channel_name ?? "not reported"}
          {s.channel_id ? <span className="small muted"> · {s.channel_id}</span> : <span className="small muted"> · the ID of the channel is not recorded; the reviewers check it</span>}
        </dd>
        <dt>Shown as</dt>
        <dd>{s.format === "short_video" ? "YouTube Short" : "Normal video"}</dd>
        <dt>Title</dt>
        <dd data-testid="yt-sheet-title" style={{ overflowWrap: "anywhere" }}>{s.title}</dd>
        {s.files.map((f) => (
          <FileRow key={f.role} f={f} />
        ))}
        {s.settings.map((x) => (
          <Row key={x.label} label={x.label} value={x.value} />
        ))}
      </dl>
      <span className="field-label">Description</span>
      <pre className="mono" data-testid="yt-sheet-description" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: "20rem", overflow: "auto" }} tabIndex={0} aria-label="Description of the video">
        {s.description}
      </pre>
    </>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </>
  );
}

function FileRow({ f }: { f: Package["files"][number] }) {
  return (
    <>
      <dt>{ROLE[f.role]}</dt>
      <dd style={{ overflowWrap: "anywhere" }}>
        {f.name} <span className="small muted">{facts(f)}</span>
      </dd>
    </>
  );
}

export function YouTubePackage({ jobId, version }: { jobId: string; version: number }) {
  const [copied, setCopied] = useState<string | null>(null);
  // `version`: the job changed, so what may be done with the package may have changed too
  const load = useCallback(() => youtubeApi.contentPackage(jobId), [jobId, version]); // eslint-disable-line react-hooks/exhaustive-deps
  const { state: pack } = useSandbox<Package>("connected-sandbox", load);
  const p = pack.data;
  if (pack.error) return <ActionError error={pack.error} testId="yt-package-error" />;
  if (!p) return <p className="small muted" role="status">Loading the content package…</p>;
  const copy = async (what: string, words: string) => {
    try {
      await navigator.clipboard.writeText(words);
      setCopied(`${what} copied.`);
    } catch {
      setCopied("Your browser did not allow copying. Select the text and copy it by hand.");
    }
  };
  return (
    <section className="stack" data-testid="yt-package" data-may-post={p.may_post} aria-labelledby={`yt-pk-${jobId}`}>
      <h3 id={`yt-pk-${jobId}`}>Content package for the person who uploads</h3>
      {p.notes.length ? <Notice tone="warn">{p.notes.join(" ")}</Notice> : <Notice tone="ok">This video is released for one private upload by hand.</Notice>}
      <YouTubeSheet s={p} />
      <ol className="small" data-testid="yt-package-steps">
        {p.steps.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ol>
      <div className="btn-row">
        <button type="button" className="btn btn-sm" onClick={() => void copy("Title", p.title)}>
          Copy the title
        </button>
        <button type="button" className="btn btn-sm" onClick={() => void copy("Description", p.description)}>
          Copy the description
        </button>
        <a className="btn btn-sm" data-testid="yt-package-download" href={youtubePackageUrl(jobId) ?? undefined} download>
          Download the package
        </a>
        <span className="small" role="status">{copied}</span>
      </div>
    </section>
  );
}

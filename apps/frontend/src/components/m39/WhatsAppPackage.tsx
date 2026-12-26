"use client";

/**
 * The content package of a WhatsApp job (Mission 44): the exact approved text and file with the instructions for the
 * channel administrator. The backend makes it from the job and says whether anything may be posted; this page never does.
 */
import { useCallback, useState } from "react";
import type { WhatsAppPackage as Package } from "../../contracts/generated";
import { useSandbox } from "../../lib/use-sandbox";
import { whatsappApi, whatsappPackageUrl } from "../../lib/whatsapp-client";
import { ActionError } from "../m37/common";
import { Notice } from "../ui/primitives";

const fileText = (f: Package["files"][number]) => `${f.name}${f.in_library ? "" : " (not in the media library)"}`;

export function WhatsAppPackage({ jobId, version }: { jobId: string; version: number }) {
  const [copied, setCopied] = useState<string | null>(null);
  // `version`: the job changed, so what may be done with the package may have changed too
  const load = useCallback(() => whatsappApi.contentPackage(jobId), [jobId, version]); // eslint-disable-line react-hooks/exhaustive-deps
  const { state: pack } = useSandbox<Package>("connected-sandbox", load);
  const p = pack.data;
  if (pack.error) return <ActionError error={pack.error} testId="wa-package-error" />;
  if (!p) return <p className="small muted" role="status">Loading the content package…</p>;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(p.text);
      setCopied("Text copied.");
    } catch {
      setCopied("Your browser did not allow copying. Select the text and copy it by hand.");
    }
  };
  return (
    <section className="stack" data-testid="wa-package" data-may-post={p.may_post} aria-labelledby={`wa-pk-${jobId}`}>
      <h3 id={`wa-pk-${jobId}`}>Content package for the channel administrator</h3>
      {p.notes.length ? <Notice tone="warn">{p.notes.join(" ")}</Notice> : <Notice tone="ok">This update is released for one post by hand.</Notice>}
      <dl className="kv">
        <dt>Channel</dt>
        <dd>{p.channel_name ?? "not reported"}</dd>
        <dt>Text</dt>
        <dd>{p.characters} characters</dd>
        <dt>{p.files.length > 1 ? "Pictures" : "File"}</dt>
        <dd data-testid="wa-package-files" data-count={p.files.length}>
          {p.files.length === 0 ? "No file. This update is text only." : p.files.length === 1 ? fileText(p.files[0]) : null}
          {p.files.length > 1 ? (
            <>
              {p.files.length} pictures, to be posted in this order:
              <ol style={{ margin: 0, paddingLeft: "1.2rem" }}>
                {p.files.map((f, i) => (
                  <li key={`${i}-${f.name}`}>{fileText(f)}</li>
                ))}
              </ol>
            </>
          ) : null}
        </dd>
      </dl>
      <pre className="mono" data-testid="wa-package-text" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: "20rem", overflow: "auto" }} tabIndex={0} aria-label="Text of the update">
        {p.text}
      </pre>
      <ol className="small" data-testid="wa-package-steps">
        {p.steps.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ol>
      <div className="btn-row">
        <button type="button" className="btn btn-sm" data-testid="wa-package-copy" onClick={() => void copy()}>
          Copy the text
        </button>
        <a className="btn btn-sm" data-testid="wa-package-download" href={whatsappPackageUrl(jobId) ?? undefined} download>
          Download the package
        </a>
        <span className="small" role="status">{copied}</span>
      </div>
    </section>
  );
}

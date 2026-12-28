"use client";

/**
 * /platform/feed and /intelligence/feed (Mission 45): hand over files, texts and web pages, and follow what happens to
 * them. The list below the form is read from the stored jobs, so it is the same after a reload and for every colleague.
 */
import Link from "next/link";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { LibraryEntries, LibraryFed, LibraryFeedIn, LibraryJob, LibraryJobs } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc } from "../../lib/format";
import { KIND_TEXT, NO_AI_ANSWER, STAGES, STAGE_TEXT, aiUseBody, dayEnd, dayStart, fileProblem, isOpen, isPicture, libraryApi, stepsDone, words, type AiUseAnswer } from "../../lib/library-client";
import { toBase64 } from "../../lib/m43-ops";
import { bytesText } from "../../lib/media-library-client";
import type { ApiMode } from "../../lib/mode";
import { explainError } from "../../lib/multiclient-client";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { Icon } from "../ui/Icon";
import { EmptyState, Notice } from "../ui/primitives";
import { AiUseField } from "./AiUse";
import { BrandAccess, DetailsFields, KnowledgePage, OnlyReads, emptyDetails, type Area, type DetailsForm, type KnowledgePlace } from "./knowledge-place";

type Chosen = { id: number; file: File; title: string; description: string; key: string; state: "ready" | "sending" | "refused"; problem: string | null };

export function KnowledgeFeedView({ mode, area }: { mode: ApiMode; area: Area }) {
  return (
    <KnowledgePage
      mode={mode}
      area={area}
      testId="feed"
      title="Feed knowledge"
      subtitle="Hand over documents, texts and web pages. They are read, checked and made findable, so that the agents can look things up in them. This does not train an AI model: remove an entry and nobody uses it any more."
    >
      {(place) => <Feed key={place.key} mode={mode} area={area} place={place} />}
    </KnowledgePage>
  );
}

const WAYS = [
  ["files", "Files"],
  ["text", "Text"],
  ["address", "Web page"],
] as const;

function Feed({ mode, area, place }: { mode: ApiMode; area: Area; place: KnowledgePlace }) {
  const loadMay = useCallback(() => libraryApi(place.owner).list({ limit: 1 }), [place.owner]);
  const may = useSandbox<LibraryEntries>(mode, loadMay);
  const loadJobs = useCallback(() => libraryApi(place.owner).jobs(), [place.owner]);
  const jobs = useSandbox<LibraryJobs>(mode, loadJobs);
  usePoll(jobs.poll, 2_500, (jobs.state.data?.waiting ?? 0) > 0);
  const m = may.state.data?.may_feed;
  const libraryHref = area === "platform" ? "/platform/library" : "/intelligence/library";
  return (
    <div className="stack section">
      {jobs.state.data?.jobs.length === 0 && m && (m.all || m.brand_id) ? (
        <section className="card" aria-labelledby="feed-start-h" data-testid="feed-start">
          <div className="card-body">
            <h2 id="feed-start-h">Start here: nothing is known yet</h2>
            <ol className="small" style={{ margin: "0.5rem 0 0", paddingLeft: "1.2rem" }}>
              <li>Drop a document below. A price list, a handbook or answers to frequent questions are a good start.</li>
              <li>Say whom it is for. {place.owner === null ? "“Shared” means every client; choose one client above for private knowledge." : "All brands, or only one."} Everything else can stay as it is.</li>
              <li>Press the button and watch it being read below. Then ask something about it on the page “Ask”.</li>
            </ol>
          </div>
        </section>
      ) : null}
      {may.state.data ? <BrandAccess place={place} d={may.state.data} onChanged={may.refresh} /> : null}
      <SectionGate state={may.state} retry={may.retry} what="your rights" testId="feed-may">
        {() =>
          m && (m.all || m.brand_id) ? (
            <FeedForm place={place} fixedBrand={m.all ? null : m.brand_id} libraryHref={libraryHref} onFed={jobs.refresh} />
          ) : (
            <OnlyReads mode={mode}>You can see what was handed over. Adding knowledge is for the administrator of the client and the editor of a brand.</OnlyReads>
          )
        }
      </SectionGate>
      <section className="card" aria-labelledby="feed-jobs-h">
        <div className="card-head">
          <div>
            <h2 id="feed-jobs-h">What happens to it</h2>
            <p className="small muted" role="status">
              {jobs.state.data ? (jobs.state.data.waiting ? `${jobs.state.data.waiting} still being worked on; this list follows by itself.` : "Nothing is waiting.") : ""}
            </p>
          </div>
          <Link className="btn btn-sm" href={libraryHref}>
            Open the library
          </Link>
        </div>
        <SectionGate state={jobs.state} retry={jobs.retry} what="what was handed over" testId="feed-jobs-state">
          {(d) =>
            d.jobs.length === 0 ? (
              <div className="card-body">
                <EmptyState icon="inbox" title="Nothing was handed over yet." testId="feed-jobs-empty">
                  Add the first document above. A price list, a brand handbook or answers to frequent questions are a good start.
                </EmptyState>
              </div>
            ) : (
              <ul className="list" data-testid="feed-jobs">
                {d.jobs.map((j) => (
                  <JobRow key={j.job_id} job={j} place={place} libraryHref={libraryHref} canChange={!!m && (m.all || (!!m.brand_id && m.brand_id === j.brand_id))} onChanged={jobs.refresh} />
                ))}
              </ul>
            )
          }
        </SectionGate>
      </section>
    </div>
  );
}

function FeedForm({ place, fixedBrand, libraryHref, onFed }: { place: KnowledgePlace; fixedBrand: string | null | undefined; libraryHref: string; onFed: () => void }) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const count = useRef(0);
  const [way, setWay] = useState<(typeof WAYS)[number][0]>("files");
  const [files, setFiles] = useState<Chosen[]>([]);
  const [over, setOver] = useState(false);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [spoken, setSpoken] = useState(false);
  const [url, setUrl] = useState("");
  const [key, setKey] = useState(() => ldKey("feed"));
  const [details, setDetails] = useState<DetailsForm>(() => emptyDetails(place.owner, fixedBrand ?? ""));
  const [ai, setAi] = useState<AiUseAnswer>(NO_AI_ANSWER);
  const [about, setAbout] = useState<"facts" | "competitors">("facts");
  const purpose = details.brand ? "facts" : about; // what one brand sees at others has its own page
  const [there, setThere] = useState<{ id: string; title: string }[]>([]);
  const [also, setAlso] = useState<LibraryFed["also_in"]>([]);
  const a = useAction();
  const api = libraryApi(place.owner);

  const common = (): LibraryFeedIn => ({
    brand_id: details.brand || null,
    purpose,
    node_id: details.node || null,
    tags: words(details.tags),
    agents: details.agents,
    owner: details.owner.trim() || null,
    trust: details.trust,
    permission_basis: details.basis,
    ...aiUseBody(ai),
    valid_from: dayStart(details.from),
    valid_until: dayEnd(details.until),
  });
  const choose = (list: FileList | null) => {
    if (!list?.length) return;
    a.reset();
    const next = [...list].map((file) => {
      const problem = fileProblem(file, place.options);
      count.current += 1;
      return { id: count.current, file, title: file.name.replace(/\.[^.]+$/, ""), description: "", key: ldKey("feed"), state: problem ? ("refused" as const) : ("ready" as const), problem };
    });
    setFiles((f) => [...f, ...next]);
    if (input.current) input.current.value = "";
  };
  const change = (n: number, c: Partial<Chosen>) => setFiles((f) => f.map((x) => (x.id === n ? { ...x, ...c } : x)));

  const sendable = files.filter((f) => !fileProblem(f.file, place.options));
  const sendFiles = () =>
    a.run(async () => {
      const batch = crypto.randomUUID();
      const known: { id: string; title: string }[] = [];
      const twins: NonNullable<LibraryFed["also_in"]> = [];
      let sent = 0;
      let refused = 0;
      // one after another: a refused file never stops the ones behind it, and each keeps its own key for a second try
      for (const f of sendable) {
        change(f.id, { state: "sending", problem: null });
        try {
          const r: LibraryFed = await api.feed(
            { ...common(), filename: f.file.name, content_base64: toBase64(new Uint8Array(await f.file.arrayBuffer())), title: f.title.trim() || null, description: f.description.trim() || null, batch_id: batch },
            f.key,
          );
          if (r.already_there) known.push({ id: r.entry.entry_id, title: r.entry.title });
          else sent += 1;
          twins.push(...(r.also_in ?? []));
          setFiles((all) => all.filter((x) => x.id !== f.id));
          onFed();
        } catch (e) {
          refused += 1;
          change(f.id, { state: "refused", problem: explainError(e).message });
        }
      }
      setThere(known);
      setAlso(twins);
      return sent ? `${sent} ${sent === 1 ? "file is" : "files are"} stored and being read.${refused ? ` ${refused} could not be taken: see the reason at each file.` : ""}` : null;
    });

  const sendOne = (part: LibraryFeedIn, after: () => void) =>
    a.run(async () => {
      setThere([]);
      setAlso([]);
      const r = await api.feed({ ...common(), ...part, title: title.trim() || null }, key);
      setKey(ldKey("feed"));
      setTitle("");
      after();
      onFed();
      setAlso(r.also_in ?? []);
      if (r.already_there) {
        setThere([{ id: r.entry.entry_id, title: r.entry.title }]);
        return null;
      }
      return `"${r.entry.title}" is stored and being read.`;
    });

  const undescribed = sendable.filter((f) => isPicture(f.file.name) && f.description.trim().length < 10).length;
  const datesWrong = !!details.from && !!details.until && details.until < details.from;
  const brandMissing = !!fixedBrand && !details.brand;
  const blocked = a.busy || datesWrong || brandMissing;
  useEffect(() => {
    if (!a.busy) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault(); // closing the page now would drop the files that were not sent yet
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [a.busy]);
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="feed-form">
      <div className="card-head">
        <h2 id={`${id}-h`}>Add knowledge</h2>
        <div className="tabs" role="group" aria-label="What do you hand over?">
          {WAYS.map(([k, label]) => (
            <button key={k} type="button" className="tab" aria-pressed={way === k} onClick={() => setWay(k)} data-testid={`feed-way-${k}`}>
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="card-body stack">
        {way === "files" ? (
          <>
            <div
              className="dropzone"
              data-over={over || undefined}
              onDragOver={(e) => {
                e.preventDefault();
                setOver(true);
              }}
              onDragLeave={() => setOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setOver(false);
                choose(e.dataTransfer.files);
              }}
              data-testid="feed-drop"
            >
              <Icon name="file" size={22} />
              <p>
                <strong>Drop files here</strong> or{" "}
                <button type="button" className="btn btn-sm" onClick={() => input.current?.click()} data-testid="feed-choose">
                  choose files
                </button>
              </p>
              <p className="small muted">
                PDF, Word, Excel, PowerPoint, text, web page files, tables, pictures and subtitles. Up to {Math.round(place.options.largest_file / 1048576)} MB each; plain text files up to {Math.round((place.options.largest_by_type.txt ?? place.options.largest_file) / 1048576)} MB.
              </p>
              <input ref={input} type="file" multiple hidden accept={place.options.file_types.map((t) => `.${t}`).join(",")} onChange={(e) => choose(e.target.files)} data-testid="feed-input" />
            </div>
            {files.length ? (
              <ul className="list" data-testid="feed-files">
                {files.map((f) => (
                  <li key={f.id} className="list-row" style={{ alignItems: "flex-start" }} data-testid="feed-file" data-state={f.state}>
                    <div className="grow stack" style={{ gap: "0.4rem" }}>
                      <div className="small muted">
                        {f.file.name} · {bytesText(f.file.size)}
                      </div>
                      {fileProblem(f.file, place.options) ? null : (
                        <>
                          <input className="input" aria-label={`Title of ${f.file.name}`} value={f.title} maxLength={300} disabled={a.busy} onChange={(e) => change(f.id, { title: e.target.value })} data-testid="feed-file-title" />
                          {isPicture(f.file.name) ? (
                            <textarea className="textarea" style={{ minHeight: 64 }} aria-label={`What ${f.file.name} shows`} placeholder="What does the picture show? Nobody guesses it; your words are what is searched." value={f.description} maxLength={4000} disabled={a.busy} onChange={(e) => change(f.id, { description: e.target.value })} data-testid="feed-file-description" />
                          ) : null}
                        </>
                      )}
                      {f.problem ? (
                        <p className="field-error small" role="alert" data-testid="feed-file-problem">
                          {f.problem}
                        </p>
                      ) : null}
                    </div>
                    <button type="button" className="btn btn-sm" disabled={a.busy} aria-label={`Leave out ${f.file.name}`} onClick={() => setFiles((all) => all.filter((x) => x.id !== f.id))}>
                      {f.state === "sending" ? "Sending…" : "Leave out"}
                    </button>
                  </li>
                ))}
              </ul>
            ) : null}
          </>
        ) : (
          <>
            <div className="field">
              <label htmlFor={`${id}-t`}>Title {way === "address" ? "(empty: the address)" : "(empty: the first line)"}</label>
              <input id={`${id}-t`} className="input" value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} data-testid="feed-title" />
            </div>
            {way === "text" ? (
              <>
                <div className="field">
                  <label htmlFor={`${id}-x`}>Text</label>
                  <textarea id={`${id}-x`} className="textarea" style={{ minHeight: 180 }} value={body} maxLength={2_000_000} onChange={(e) => setBody(e.target.value)} data-testid="feed-text" />
                </div>
                <label className="check-row">
                  <input type="checkbox" checked={spoken} onChange={(e) => setSpoken(e.target.checked)} />
                  <span>This is the transcript of a recording</span>
                </label>
              </>
            ) : (
              <div className="field">
                <label htmlFor={`${id}-u`}>Address of the page</label>
                <input id={`${id}-u`} className="input" type="url" inputMode="url" placeholder="https://" value={url} maxLength={2048} onChange={(e) => setUrl(e.target.value)} data-testid="feed-url" />
                <span className="field-hint">
                  Only this one page is read, once, only if the platform allows its website and the website allows programs to read it. To have a place read again and again, <Link href={libraryHref.replace("/library", "/sources")}>add it as a source</Link>.
                </span>
                {place.options.reads_web_pages ? null : (
                  <Notice tone="warn">
                    <span data-testid="feed-no-web">Reading web pages is switched off in this installation. Copy the text of the page into the part “Text”, or ask the platform administrator to switch it on.</span>
                  </Notice>
                )}
              </div>
            )}
          </>
        )}
        <DetailsFields short place={place} value={details} onChange={setDetails} fixedBrand={fixedBrand} disabled={a.busy} />
        <div className="form-grid">
          <AiUseField value={ai} onChange={setAi} disabled={a.busy} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-about`}>What it is for</label>
          <select id={`${id}-about`} className="select" value={purpose} disabled={a.busy || !!details.brand} onChange={(e) => setAbout(e.target.value as typeof about)} data-testid="feed-purpose">
            <option value="facts">Knowledge the agents may use</option>
            <option value="competitors">What others in this subject do (competitors)</option>
          </select>
          <span className="field-hint">
            {details.brand ? (
              <>
                What one brand sees at its competitors is written on the page <Link href="/intelligence/competitors">Competitors</Link>.
              </>
            ) : purpose === "competitors" ? (
              "Used after another person approved it, as background only: it never proves a statement."
            ) : (
              "Notes about competitors are kept apart, so that nobody takes them for facts."
            )}
          </span>
        </div>
        {datesWrong ? <p className="field-error small">The last day must be after the first day.</p> : null}
        {undescribed && way === "files" ? <p className="small muted">{undescribed === 1 ? "One picture still needs" : `${undescribed} pictures still need`} a sentence about what it shows.</p> : null}
        <div className="btn-row">
          {way === "files" ? (
            <button type="button" className="btn btn-primary" disabled={blocked || sendable.length === 0 || undescribed > 0} onClick={sendFiles} data-testid="feed-send">
              {a.busy ? "Sending…" : sendable.length > 1 ? `Hand over ${sendable.length} files` : "Hand over"}
            </button>
          ) : way === "text" ? (
            <button type="button" className="btn btn-primary" disabled={blocked || body.trim().length < 3} onClick={() => sendOne({ text: body, text_kind: spoken ? "transcript" : "text" }, () => setBody(""))} data-testid="feed-send">
              {a.busy ? "Sending…" : "Hand over"}
            </button>
          ) : (
            <button type="button" className="btn btn-primary" disabled={blocked || !place.options.reads_web_pages || !/^https?:\/\/\S+\.\S+/i.test(url.trim())} onClick={() => sendOne({ url: url.trim() }, () => setUrl(""))} data-testid="feed-send">
              {a.busy ? "Sending…" : "Hand over"}
            </button>
          )}
        </div>
        <ActionStatus a={a} testId="feed-action" />
        {there.length ? (
          <div role="status" data-testid="feed-already">
            <Notice>
              Already in the library, nothing was added twice:{" "}
              {there.map((t, i) => (
                <span key={t.id}>
                  {i ? ", " : ""}
                  <Link href={`${libraryHref}?entry=${t.id}`}>{t.title}</Link>
                </span>
              ))}
              . To replace its text, open it and add a new version.
            </Notice>
          </div>
        ) : null}
        {also?.length ? (
          <div role="status" data-testid="feed-also-in">
            <Notice>
              The same content is also kept elsewhere for this client:{" "}
              {also.map((t, i) => (
                <span key={t.entry_id}>
                  {i ? ", " : ""}
                  <Link href={`${libraryHref}?entry=${t.entry_id}`}>{t.title}</Link> ({t.brand_id ? "one other brand" : "all brands"}{t.category ? `, ${t.category}` : ""})
                </span>
              ))}
              . If it holds for every brand, keep one entry for all brands instead.
            </Notice>
          </div>
        ) : null}
      </div>
    </section>
  );
}

export function StageLine({ job }: { job: Pick<LibraryJob, "stage" | "history"> }) {
  const done = stepsDone(job);
  const [word, tone] = STAGE_TEXT[job.stage];
  return (
    <div className="row" style={{ gap: "0.6rem" }}>
      <span className={`pill ${tone}`} data-testid="job-stage" data-stage={job.stage}>
        {word}
      </span>
      <span className="step-dots" role="img" aria-label={`Step ${Math.min(done + 1, STAGES.length)} of ${STAGES.length}`}>
        {STAGES.map(([k, label], i) => (
          <i key={k} title={label} data-done={i < done || undefined} data-now={(i === done && isOpen(job.stage)) || undefined} />
        ))}
      </span>
    </div>
  );
}

function JobRow({ job, place, libraryHref, canChange, onChanged }: { job: LibraryJob; place: KnowledgePlace; libraryHref: string; canChange: boolean; onChanged: () => void }) {
  const a = useAction();
  const api = libraryApi(place.owner);
  const last = job.history?.at(-1);
  return (
    <li className="list-row" style={{ alignItems: "flex-start" }} data-testid="feed-job" data-stage={job.stage}>
      <div className="grow stack" style={{ gap: "0.35rem" }}>
        <div className="list-title">
          <Link href={`${libraryHref}?entry=${job.entry_id}`}>{job.title}</Link>
          {job.version > 1 ? <span className="muted"> · version {job.version}</span> : null}
        </div>
        <div className="small muted">
          {KIND_TEXT[job.kind]}
          {job.byte_size ? ` · ${bytesText(job.byte_size)}` : ""} · by {job.created_by}, {formatUtc(job.created_at)}
          {last && !isOpen(job.stage) ? ` · ended ${formatUtc(last.at)}` : ""}
        </div>
        {job.entry_deleted ? (
          <span className="small muted" data-testid="job-deleted">Read, and deleted later. Nobody uses it any more.</span>
        ) : (
          <StageLine job={job} />
        )}
        {job.error_text && !job.entry_deleted ? (
          <p className="small" data-testid="job-error">
            <strong>{job.error_text}</strong> {job.what_to_do}
          </p>
        ) : null}
        {job.stage === "review" && !job.entry_deleted ? <p className="small">It waits for a person, because it is about competitors, reads like an instruction to an AI or holds an identity or card number. Another person than {job.created_by} decides in the library whether it may be used.</p> : null}
        <ActionStatus a={a} testId="job-action" />
      </div>
      {canChange ? (
        <div className="btn-row">
          {job.can_retry ? (
            <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => a.run(async () => void (await api.retry(job.job_id, ldKey("retry")), onChanged()))} data-testid="job-retry">
              Try again
            </button>
          ) : null}
          {isOpen(job.stage) ? (
            <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => a.run(async () => void (await api.stop(job.job_id, ldKey("stop")), onChanged()))} data-testid="job-stop">
              Stop
            </button>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}

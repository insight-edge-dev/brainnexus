"use client";

/**
 * /platform/guides and /intelligence/guides (Mission 45): what a subject area needs besides facts. For whom one writes, its
 * terms, what must not be said, which formats and pictures fit, how old knowledge may be. A new version is used only after
 * another person approved it; until then the approved one stays in force, and the page shows both.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { GuideIn, GuideParts, GuideVersion, SubjectGuide, SubjectGuides } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc } from "../../lib/format";
import { libraryApi } from "../../lib/library-client";
import type { ApiMode } from "../../lib/mode";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { StateTag } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";
import { KnowledgePage, type Area, type KnowledgePlace } from "./knowledge-place";

export function SubjectGuidesView({ mode, area }: { mode: ApiMode; area: Area }) {
  return (
    <KnowledgePage mode={mode} area={area} testId="guides" title="Guides" subtitle="What everybody has to know about a subject area before writing about it: audience, terms, limits, formats, pictures. Every agent that works on the subject gets the approved guide with each question.">
      {(place) => <Guides key={`${place.key}:${place.brandId}`} mode={mode} area={area} place={place} />}
    </KnowledgePage>
  );
}

const hrefs = (area: Area) => (area === "platform" ? { library: "/platform/library", subjects: "/platform/taxonomy" } : { library: "/intelligence/library", subjects: "/workspace/niches" });

function Guides({ mode, area, place }: { mode: ApiMode; area: Area; place: KnowledgePlace }) {
  const id = useId();
  const load = useCallback(() => libraryApi(place.owner).guides(), [place.owner]);
  const all = useSandbox<SubjectGuides>(mode, load);
  usePoll(all.poll, 3_000, !!all.state.data?.guides.some((g) => g.entry.state === "not_ready" && !g.waiting && !g.in_force));
  const [node, setNode] = useState("");
  const [brand, setBrand] = useState("");
  const [writing, setWriting] = useState(false);
  const go = hrefs(area);
  const brandName = (b: string | null | undefined) => place.brands.find((x) => x.brand_id === b)?.name ?? b;
  return (
    <div className="stack section">
      <SectionGate state={all.state} retry={all.retry} what="the guides" testId="guides-state" rows={3}>
        {(d) => {
          const g = d.guides.find((x) => x.entry.node_id === node && (x.entry.brand_id ?? "") === brand);
          const may = d.may_change.all || (!!brand && d.may_change.brand_id === brand);
          return (
            <>
              <section className="card">
                <div className="card-body stack">
                  <div className="form-grid">
                    <div className="field">
                      <label htmlFor={`${id}-n`}>Subject area</label>
                      <select
                        id={`${id}-n`}
                        className="select"
                        value={node}
                        onChange={(e) => {
                          setNode(e.target.value);
                          setWriting(false);
                        }}
                        data-testid="guide-node"
                      >
                        <option value="">Choose a subject area…</option>
                        {place.nodes.map((n) => (
                          <option key={n.node_id} value={n.node_id}>
                            {n.path_label}
                            {d.guides.some((x) => x.entry.node_id === n.node_id) ? " (has a guide)" : ""}
                          </option>
                        ))}
                      </select>
                    </div>
                    {place.owner === null ? null : (
                      <div className="field">
                        <label htmlFor={`${id}-b`}>For whom</label>
                        <select
                          id={`${id}-b`}
                          className="select"
                          value={brand}
                          onChange={(e) => {
                            setBrand(e.target.value);
                            setWriting(false);
                          }}
                          data-testid="guide-brand"
                        >
                          <option value="">All brands of the client</option>
                          {place.brands.map((b) => (
                            <option key={b.brand_id} value={b.brand_id}>
                              Only {b.name}
                            </option>
                          ))}
                        </select>
                        <span className="field-hint">A guide of a brand counts before that of the client, and that before the shared one.</span>
                      </div>
                    )}
                  </div>
                  <p className="small muted">
                    A guide also holds for the areas below it. <Link href={go.subjects}>See the subject areas</Link>.
                  </p>
                </div>
              </section>
              {!node ? (
                d.guides.length ? (
                  <section className="card" aria-labelledby={`${id}-all`}>
                    <div className="card-head">
                      <h2 id={`${id}-all`}>Guides that exist</h2>
                    </div>
                    <ul className="list" data-testid="guides-list">
                      {d.guides.map((x) => (
                        <li key={x.entry.entry_id} className="list-row">
                          <div className="grow">
                            <button
                              type="button"
                              className="link-btn"
                              onClick={() => {
                                setNode(x.entry.node_id ?? "");
                                setBrand(x.entry.brand_id ?? "");
                              }}
                            >
                              {x.entry.node_path ?? x.entry.title}
                            </button>
                            <div className="small muted">{x.entry.brand_id ? `Only ${brandName(x.entry.brand_id)}` : place.owner === null ? "For all clients in the subject" : "All brands of the client"}</div>
                          </div>
                          <GuideState g={x} />
                        </li>
                      ))}
                    </ul>
                  </section>
                ) : (
                  <EmptyState icon="layers" title="No guide yet." testId="guides-empty">
                    Choose a subject area above and write down whom you write for and what must not be said. That alone already helps.
                  </EmptyState>
                )
              ) : (
                <>
                  {g ? (
                    <div className="grid-2">
                      <Version title="In force" v={g.in_force} none="Nothing is in force yet: another person has to approve the first version." testId="guide-in-force" />
                      {g.waiting ? (
                        <Version title="Waits for another person" v={g.waiting} none="" testId="guide-waiting">
                          <p className="small">
                            Not used yet. Somebody other than the author approves it:{" "}
                            <Link href={`${go.library}?entry=${g.entry.entry_id}`} data-testid="guide-approve-link">
                              open it in the library
                            </Link>
                            .
                          </p>
                        </Version>
                      ) : null}
                    </div>
                  ) : (
                    <EmptyState icon="layers" title={brand ? `${brandName(brand)} has no guide of its own for this area.` : "This area has no guide yet."} testId="guide-none">
                      {place.owner === null ? "Until there is one, agents only find single texts." : "Until there is one, the guide of the level above is used, if there is one."}
                    </EmptyState>
                  )}
                  {may ? (
                    writing ? (
                      <GuideForm key={`${node}:${brand}:${g?.newest ?? 0}`} place={place} node={node} brand={brand} g={g} onClose={() => setWriting(false)} onSaved={all.refresh} />
                    ) : (
                      <div>
                        <button type="button" className="btn btn-primary" onClick={() => setWriting(true)} data-testid="guide-write">
                          {g ? "Write a new version" : "Write the guide"}
                        </button>
                      </div>
                    )
                  ) : (
                    <Notice>{d.may_change.brand_id ? "You can write the guides of your own brand. Choose it above." : "You can read the guides. Writing them is for the administrator of the client and the editor of a brand."}</Notice>
                  )}
                </>
              )}
            </>
          );
        }}
      </SectionGate>
    </div>
  );
}

function GuideState({ g }: { g: SubjectGuide }) {
  if (g.in_force) return <StateTag state="approved">{g.waiting ? "In force, new version waits" : "In force"}</StateTag>;
  return <StateTag state={g.waiting ? "waiting" : "running"}>{g.waiting ? "Waits for another person" : "Being stored"}</StateTag>;
}

function Version({ title, v, none, testId, children }: { title: string; v: GuideVersion | null | undefined; none: string; testId: string; children?: React.ReactNode }) {
  const p: GuideParts = v?.parts ?? {};
  const list = (x?: string[]) => (
    <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>
      {x?.map((t) => (
        <li key={t}>{t}</li>
      ))}
    </ul>
  );
  return (
    <section className="card" data-testid={testId}>
      <div className="card-head">
        <h2>{title}</h2>
        {v ? <span className="small muted">Version {v.version}</span> : null}
      </div>
      <div className="card-body stack">
        {v ? (
          <>
            {children}
            <dl className="kv">
              {p.audience ? <Kv label="Audience" value={p.audience} /> : null}
              {p.restrictions?.length ? <Kv label="Must not be said" value={list(p.restrictions)} /> : null}
              {p.terms?.length ? <Kv label="Terms" value={list(p.terms.map((t) => `${t.term}: ${t.meaning}`))} /> : null}
              {p.strategy ? <Kv label="Content strategy" value={p.strategy} /> : null}
              {p.formats?.length ? <Kv label="Formats" value={list(p.formats)} /> : null}
              {p.visual ? <Kv label="Pictures and style" value={p.visual} /> : null}
              {p.fresh_days ? <Kv label="Knowledge may be" value={`up to ${p.fresh_days} days old`} /> : null}
            </dl>
            <p className="small muted">
              Written by {v.created_by}
              {v.created_at ? `, ${formatUtc(v.created_at)}` : ""}
              {v.reviewed_by ? `. Approved by ${v.reviewed_by}` : ""}.{v.note ? ` Changed because: ${v.note}` : ""}
            </p>
          </>
        ) : (
          <p className="muted">{none}</p>
        )}
      </div>
    </section>
  );
}

const lines = (s: string) => s.split("\n").map((x) => x.replace(/^[-•]\s*/, "").trim()).filter(Boolean);

function GuideForm({ place, node, brand, g, onClose, onSaved }: { place: KnowledgePlace; node: string; brand: string; g?: SubjectGuide; onClose: () => void; onSaved: () => void }) {
  const id = useId();
  const was: GuideParts = (g?.waiting ?? g?.in_force)?.parts ?? {};
  const [f, setF] = useState({
    audience: was.audience ?? "",
    terms: (was.terms ?? []).map((t) => `${t.term}: ${t.meaning}`).join("\n"),
    restrictions: (was.restrictions ?? []).join("\n"),
    strategy: was.strategy ?? "",
    formats: (was.formats ?? []).join("\n"),
    visual: was.visual ?? "",
    days: was.fresh_days ? String(was.fresh_days) : "",
    note: "",
  });
  const [key] = useState(() => ldKey("guide"));
  const a = useAction();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  const terms = lines(f.terms).map((l) => ({ term: l.split(":")[0].trim(), meaning: l.slice(l.indexOf(":") + 1).trim(), ok: /^[^:]+:.*\S/.test(l) }));
  const wrong = terms.find((t) => !t.ok);
  const days = f.days.trim() ? Number(f.days) : null;
  const badDays = days !== null && (!Number.isInteger(days) || days < 1 || days > 3650);
  const empty = !f.audience.trim() && !terms.length && !lines(f.restrictions).length && !f.strategy.trim() && !lines(f.formats).length && !f.visual.trim() && days === null;
  const save = () =>
    a.run(async () => {
      const body: GuideIn = {
        node_id: node, brand_id: brand || null, newest: g?.newest ?? null, note: f.note.trim() || null,
        audience: f.audience.trim() || null, terms: terms.map(({ term, meaning }) => ({ term, meaning })), restrictions: lines(f.restrictions), strategy: f.strategy.trim() || null,
        formats: lines(f.formats), visual: f.visual.trim() || null, fresh_days: days,
      };
      await libraryApi(place.owner).saveGuide(body, key);
      onSaved();
      return "Stored. It is used as soon as another person approved it.";
    });
  const area = (k: "audience" | "strategy" | "visual" | "terms" | "restrictions" | "formats", label: string, hint: string, rows = 3) => (
    <div className="field">
      <label htmlFor={`${id}-${k}`}>{label}</label>
      <textarea id={`${id}-${k}`} className="textarea" rows={rows} maxLength={4000} value={f[k]} onChange={set(k)} data-testid={`guide-${k}`} />
      <span className="field-hint">{hint}</span>
    </div>
  );
  return (
    <form
      className="card"
      data-testid="guide-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (!empty && !wrong && !badDays && !a.busy) save();
      }}
    >
      <div className="card-head">
        <h2>{g ? `New version (after version ${g.newest})` : "The first version"}</h2>
        <button type="button" className="btn btn-sm" onClick={onClose}>
          Close
        </button>
      </div>
      <div className="card-body stack">
        <div className="form-grid">
          {area("audience", "For whom do we write?", "Used for every brand that did not say it itself.")}
          {area("restrictions", "What must not be said", "One per line. Example: Never promise a result.")}
          {area("terms", "Terms", "One per line: word, colon, meaning.", 4)}
          {area("formats", "Formats that fit", "One per line. Example: Short explaining video.", 4)}
          {area("strategy", "Content strategy", "What our content should achieve in this area.")}
          {area("visual", "Pictures and style", "What pictures should look like, and what they should not show.")}
          <div className="field">
            <label htmlFor={`${id}-d`}>Knowledge is too old after (days)</label>
            <input id={`${id}-d`} className="input" inputMode="numeric" value={f.days} onChange={set("days")} data-testid="guide-days" />
            <span className="field-hint">Older texts are held back. Empty: no limit from this guide.</span>
          </div>
          {g ? (
            <div className="field">
              <label htmlFor={`${id}-w`}>What changed, and why</label>
              <input id={`${id}-w`} className="input" value={f.note} maxLength={1000} onChange={set("note")} data-testid="guide-note" />
            </div>
          ) : null}
        </div>
        {wrong ? (
          <p className="small" role="alert" data-testid="guide-term-wrong">
            Terms: write “{wrong.term}: its meaning” in one line.
          </p>
        ) : null}
        {badDays ? <p className="small" role="alert">Days: a whole number from 1 to 3650, or nothing.</p> : null}
        <ActionStatus a={a} testId="guide-action" />
        <div>
          <button type="submit" className="btn btn-primary" disabled={a.busy || empty || !!wrong || badDays} data-testid="guide-save">
            {a.busy ? "Storing…" : "Store for approval"}
          </button>
        </div>
      </div>
    </form>
  );
}

"use client";

/**
 * How stored knowledge is searched (Mission 44, D-09): by words, always and free; by meaning too, once the owner has
 * authorized a model and a person has prepared the knowledge. GET /category-knowledge/search-state · POST
 * /category-knowledge/semantic-index · GET/PUT /platform/search-terms. The page never offers what would be refused.
 */
import { useCallback, useId, useState } from "react";
import type { SearchStateOut, SearchTermGroup, SearchTermList, SemanticStateOut } from "../../contracts/generated";
import { clientKnowledgeApi, ldKey, sharedKnowledgeAdminApi } from "../../lib/category-intel";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { useAction } from "../m37/common";
import { ResourceGate } from "../ui/resource";
import { LdStatus, ToneBadge } from "./common";

const dollars = (micro: number | null | undefined) => (micro === null || micro === undefined ? "not known" : `$${(micro / 1_000_000).toFixed(4)}`);

export function SearchModeLine({ search }: { search: SearchStateOut }) {
  return (
    <p className="small" style={{ margin: 0 }} data-testid="search-mode" data-mode={search.mode}>
      <ToneBadge tone={search.mode === "meaning" ? "ok" : "idle"}>{search.mode === "meaning" ? "Search by meaning" : "Search by words"}</ToneBadge>{" "}
      <span className="muted">
        {search.mode === "meaning"
          ? search.test_vectors
            ? "with test vectors, not with a real model"
            : "words and meaning together"
          : `words, word forms and words with the same meaning in English and Hindi${search.reason ? `; not by meaning: ${search.reason}` : ""}`}
      </span>
    </p>
  );
}

type Level = "shared" | "client" | "brand";

export function MeaningPanel({ mode, brand, levels, blocked }: { mode: ApiMode; brand: string | null; levels: Level[]; blocked: string | null }) {
  const key = levels.join(",");
  const load = useCallback(() => clientKnowledgeApi.searchState(brand, key.split(",") as Level[]), [brand, key]);
  const state = useSandbox<SemanticStateOut>(mode, load);
  const a = useAction();
  const [sure, setSure] = useState(false);
  return (
    <section className="card card-pad stack" data-testid={`meaning-${levels[0]}`}>
      <h2 style={{ margin: 0 }}>Search by meaning</h2>
      <ResourceGate resources={[state]} header={null} loadingLabel="Reading how the search works…" rows={1}>
        {() => {
          const s = state.state.data as SemanticStateOut;
          const cost = s.estimated_microcredits;
          return (
            <>
              <SearchModeLine search={s} />
              <p className="small" style={{ margin: 0 }}>
                Prepared: {s.passages_ready} passage(s). Missing: {s.passages_missing}.{s.items_left_out ? ` Left out for safety: ${s.items_left_out} item(s).` : ""}
                {s.model_id ? ` Model: ${s.model_id}.` : ""}
              </p>
              {s.job ? (
                <p className="small muted" style={{ margin: 0 }} data-testid="meaning-job">
                  Last preparation: {s.job.status.toLowerCase()}, {s.job.done} of {s.job.passages} passage(s), {s.job.spent_microcredits == null ? "" : `${dollars(s.job.spent_microcredits)} spent, `}started by {s.job.started_by}.{s.job.reason ? ` ${s.job.reason}.` : ""}
                </p>
              ) : null}
              {s.may_start && !blocked ? (
                <>
                  <label className="check-row small">
                    <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} data-testid="meaning-sure" /> Send the missing passages to the provider. Estimated cost: {dollars(cost)}.
                  </label>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={!sure || a.busy}
                    data-testid="meaning-start"
                    onClick={() =>
                      a.run(async () => {
                        const j = await clientKnowledgeApi.prepareMeaning({ brand_id: brand, levels, max_microcredits: cost ?? 0 }, ldKey("meaning"));
                        setSure(false);
                        state.refresh();
                        return j.status === "FINISHED" ? "The knowledge is prepared." : `Paused: ${j.reason ?? "start again to go on"}`;
                      })
                    }
                  >
                    {a.busy ? "Preparing…" : s.job && s.job.status !== "FINISHED" ? "Go on" : "Prepare"}
                  </button>
                </>
              ) : (
                <p className="small muted" style={{ margin: 0 }} data-testid="meaning-refusal">
                  {blocked ?? s.start_refusal}
                </p>
              )}
              <LdStatus a={a} testId="meaning" />
            </>
          );
        }}
      </ResourceGate>
    </section>
  );
}

const words = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

function TermRow({ g, onSaved, blocked }: { g: SearchTermGroup; onSaved: () => void; blocked: string | null }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [en, setEn] = useState(g.en.join(", "));
  const [hi, setHi] = useState(g.hi.join(", "));
  const a = useAction();
  const save = (active: boolean) =>
    a.run(async () => {
      await sharedKnowledgeAdminApi.setTerms(g.key, { en: words(en), hi: words(hi), active });
      onSaved();
      return "Saved. It counts from the next search on.";
    });
  return (
    <li className="list-row" style={{ alignItems: "flex-start" }} data-testid={`term-${g.key}`}>
      <div className="grow stack" style={{ gap: "0.25rem" }}>
        <div className="list-title">
          {g.key.replaceAll("_", " ")} {g.active ? null : <ToneBadge tone="idle">switched off</ToneBadge>} {g.source === "platform" ? <ToneBadge tone="ok">changed here</ToneBadge> : null}
        </div>
        {open ? (
          <>
            <label htmlFor={`${id}-en`} className="small">English, separated by commas</label>
            <input id={`${id}-en`} className="input" value={en} onChange={(e) => setEn(e.target.value)} />
            <label htmlFor={`${id}-hi`} className="small">Hindi, separated by commas</label>
            <input id={`${id}-hi`} className="input" lang="hi" value={hi} onChange={(e) => setHi(e.target.value)} />
            <div className="row" style={{ gap: "0.5rem" }}>
              <button type="button" className="btn btn-primary btn-sm" disabled={a.busy} onClick={() => save(true)}>Save</button>
              <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => save(!g.active)}>{g.active ? "Switch off" : "Switch on"}</button>
            </div>
            <LdStatus a={a} testId={`term-${g.key}-status`} />
          </>
        ) : (
          <div className="small muted">{[...g.en, ...g.hi].join(" · ")}</div>
        )}
      </div>
      <button type="button" className="btn btn-sm" disabled={!!blocked} title={blocked ?? undefined} onClick={() => setOpen((x) => !x)}>
        {open ? "Close" : "Change"}
      </button>
    </li>
  );
}

export function SearchTermsPanel({ mode, blocked }: { mode: ApiMode; blocked: string | null }) {
  const load = useCallback(() => sharedKnowledgeAdminApi.terms(), []);
  const list = useSandbox<SearchTermList>(mode, load);
  const a = useAction();
  const [name, setName] = useState("");
  const [first, setFirst] = useState("");
  const key = name.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  return (
    <section className="card" data-testid="search-terms">
      <div className="card-head">
        <div>
          <h2>Words with the same meaning</h2>
          <p className="small muted">A question that uses one word of a group also finds knowledge that uses another one, in English and in Hindi. Changes count for every client.</p>
        </div>
      </div>
      <div className="card-body stack">
        <ResourceGate resources={[list]} header={null} loadingLabel="Loading the groups…" rows={2}>
          {() => (
            <ul className="list" style={{ maxHeight: "26rem", overflowY: "auto" }}>
              {(list.state.data as SearchTermList).groups.map((g) => (
                <TermRow key={`${g.key}:${g.version ?? 0}`} g={g} onSaved={list.refresh} blocked={blocked} />
              ))}
            </ul>
          )}
        </ResourceGate>
        <form
          className="row"
          style={{ gap: "0.5rem", flexWrap: "wrap" }}
          onSubmit={(e) => {
            e.preventDefault();
            a.run(async () => {
              await sharedKnowledgeAdminApi.setTerms(key, { en: words(first).filter((w) => !/[\u0900-\u097F]/.test(w)), hi: words(first).filter((w) => /[\u0900-\u097F]/.test(w)), active: true });
              setName("");
              setFirst("");
              list.refresh();
              return "Added. It counts from the next search on.";
            });
          }}
        >
          <input className="input" aria-label="Name of a new group" placeholder="New group, for example sovereign bond" value={name} onChange={(e) => setName(e.target.value)} />
          <input className="input grow" aria-label="Its words, separated by commas" placeholder="Its words in both languages, separated by commas" value={first} onChange={(e) => setFirst(e.target.value)} />
          <button type="submit" className="btn btn-primary btn-sm" disabled={!!blocked || a.busy || !/^[a-z]/.test(key) || words(first).length === 0}>Add</button>
        </form>
        <LdStatus a={a} testId="terms-add" />
      </div>
    </section>
  );
}

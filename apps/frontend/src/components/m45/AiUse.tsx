"use client";

/** May AI read this source? The question in every form that adds one, the list of what waits for an answer, and the answer (Mission 45). */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { AiUseOverview, AiUseSource } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc } from "../../lib/format";
import { AI_USE_TEXT, BASIS_TEXT, libraryApi, type AiUseAnswer, type Owner } from "../../lib/library-client";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { DataTable, StateTag } from "../ui/kit";
import { Notice } from "../ui/primitives";
import { Segments } from "../ui/surface";

/** What was left out only because nobody has answered yet, with the way to the answer. */
export function AiWaits({ n, testId }: { n: number; testId: string }) {
  if (!n) return null;
  return (
    <p className="small" data-testid={testId} style={{ margin: 0 }}>
      {n === 1 ? "1 source of market research was" : `${n} sources of market research were`} left out because nobody has said whether AI may read {n === 1 ? "it" : "them"}.{" "}
      <Link href="/intelligence/sources#ai-use-h">May AI read it?</Link>
    </p>
  );
}

/** In a form that adds a source. Leaving it open is possible: then AI does not read it. */
export function AiUseField({ value, onChange, disabled }: { value: AiUseAnswer; onChange: (v: AiUseAnswer) => void; disabled?: boolean }) {
  const id = useId();
  return (
    <>
      <div className="field">
        <label htmlFor={`${id}-a`}>May AI read it?</label>
        <select id={`${id}-a`} className="select" value={value.answer} disabled={disabled} onChange={(e) => onChange({ ...value, answer: e.target.value as AiUseAnswer["answer"] })} aria-describedby={`${id}-h`} data-testid="ai-use-answer">
          <option value="">Not decided yet</option>
          <option value="allowed">Yes</option>
          <option value="refused">No, only people</option>
        </select>
        <span id={`${id}-h`} className="field-hint">{value.answer === "allowed" ? "Your name and the time are recorded." : value.answer ? AI_USE_TEXT.refused[2] : AI_USE_TEXT.unknown[2]}</span>
      </div>
      {value.answer ? (
        <div className="field">
          <label htmlFor={`${id}-n`}>What does this rest on? (optional)</label>
          <input id={`${id}-n`} className="input" value={value.note} maxLength={1000} disabled={disabled} placeholder="A contract, the terms, what the owner said" onChange={(e) => onChange({ ...value, note: e.target.value })} data-testid="ai-use-note" />
        </div>
      ) : null}
    </>
  );
}

const KIND: Record<AiUseSource["kind"], string> = { source: "Source read again and again", entry: "Fed document or text", note: "Written by hand", research_source: "Research source", research_item: "Research text" };
type Ref = Pick<AiUseSource, "kind" | "id" | "brand_id">;
const keyOf = (r: Ref) => `${r.kind}|${r.id}`;

/** One answer for what is chosen. It needs a reason, because somebody may ask for it later. */
export function AiUseDecide({ owner, items, onDone, now }: { owner: Owner; items: Ref[]; onDone: (said: string) => void; now?: AiUseSource["ai_use"] }) {
  const id = useId();
  const [note, setNote] = useState("");
  const a = useAction();
  const give = (answer: "allowed" | "refused") =>
    a.run(async () => {
      const r = await libraryApi(owner).decideAiUse({ answer, note: note.trim(), items: items.map(({ kind, id: i, brand_id }) => ({ kind, id: i, brand_id: brand_id ?? null })) }, ldKey("ai-use"));
      setNote("");
      const said = `Recorded for ${r.decided}: ${r.sentence}`;
      onDone(said);
      return said;
    });
  const ready = items.length > 0 && note.trim().length >= 3 && !a.busy;
  return (
    <div className="stack" data-testid="ai-use-decide">
      <div className="field">
        <label htmlFor={`${id}-n`}>What does your answer rest on?</label>
        <input id={`${id}-n`} className="input" value={note} maxLength={1000} placeholder="A contract, the terms, what the owner said" onChange={(e) => setNote(e.target.value)} data-testid="ai-use-why" />
        <span className="field-hint">{items.length ? "Your name, the time and this reason are recorded. You can change the answer later." : "Choose at least one."}</span>
      </div>
      <div className="btn-row">
        {now !== "allowed" ? (
          <button type="button" className="btn btn-sm btn-primary" disabled={!ready} onClick={() => give("allowed")} data-testid="ai-use-allow">
            AI may read {items.length > 1 ? `these ${items.length}` : "it"}
          </button>
        ) : null}
        {now !== "refused" ? (
          <button type="button" className="btn btn-sm" disabled={!ready} onClick={() => give("refused")} data-testid="ai-use-refuse">
            AI may not read {items.length > 1 ? `these ${items.length}` : "it"}
          </button>
        ) : null}
      </div>
      <ActionStatus a={a} testId="ai-use-action" />
    </div>
  );
}

const STATES = [{ id: "unknown", label: "Not decided" }, { id: "allowed", label: "AI may read" }, { id: "refused", label: "AI may not read" }] as const;

/** Everything of the platform or of one client, by its answer. What nobody decided comes first: AI reads none of it. */
export function AiUseList({ mode, owner, brands, onChanged }: { mode: ApiMode; owner: Owner; brands: { brand_id: string; name: string }[]; onChanged: () => void }) {
  const [state, setState] = useState<AiUseSource["ai_use"]>("unknown");
  const [chosen, setChosen] = useState<string[]>([]);
  const [last, setLast] = useState<string | null>(null);
  const load = useCallback(() => libraryApi(owner).aiUse(state), [owner, state]);
  const list = useSandbox<AiUseOverview>(mode, load);
  return (
    <section className="card" aria-labelledby="ai-use-h" data-testid="ai-use">
      <div className="card-head">
        <div>
          <h2 id="ai-use-h">May AI read it?</h2>
          <p>AI reads a source only after a person said so. People see everything here either way.</p>
          {owner === null ? null : (
            <p className="small muted" data-testid="ai-use-own">
              A no here does not reach a brand&apos;s own entries: AI reads them without this question. They are changed or withdrawn in the{" "}
              <Link href="/workspace?tab=knowledge">Knowledge base</Link> of the brand.
            </p>
          )}
        </div>
        <Segments label="Which sources" value={state} options={[...STATES]} onChange={(s) => (setState(s), setChosen([]), setLast(null))} testId="ai-use-state" />
      </div>
      <SectionGate state={list.state} retry={list.retry} what="what AI may read" testId="ai-use-load" rows={2}>
        {(d) => {
          const open = d.items.filter((r) => r.may_decide);
          const picked = open.filter((r) => chosen.includes(keyOf(r)));
          return (
            <>
              {d.counts.unknown ? (
                <div className="card-body" style={{ paddingBottom: 0 }}>
                  <Notice tone="warn">
                    <span data-testid="ai-use-waiting">
                      {d.counts.unknown === 1 ? "For 1 source nobody has said" : `For ${d.counts.unknown} sources nobody has said`} whether AI may read it. Until then AI does not read it, and nothing from it goes into new content.
                    </span>
                  </Notice>
                </div>
              ) : null}
              <DataTable
                caption="Sources by whether AI may read them"
                testId="ai-use-table"
                rows={d.items}
                rowKey={keyOf}
                none={<p className="small muted" data-testid="ai-use-none">{state === "unknown" ? "Nothing waits for an answer." : "None."}</p>}
                columns={[
                  {
                    id: "name",
                    head: "Source",
                    cell: (r) => (
                      <label className="check-row">
                        {r.may_decide ? <input type="checkbox" checked={chosen.includes(keyOf(r))} onChange={(e) => setChosen((x) => (e.target.checked ? [...x, keyOf(r)] : x.filter((k) => k !== keyOf(r))))} data-testid="ai-use-pick" /> : null}
                        <span style={{ overflowWrap: "anywhere" }}>
                          {r.name}
                          <span className="small muted" style={{ display: "block", fontWeight: 400 }}>
                            {KIND[r.kind]}
                            {r.brand_id ? ` · only ${brands.find((b) => b.brand_id === r.brand_id)?.name ?? "one brand"}` : ""}
                            {r.kind === "source" || r.kind === "research_source" ? ` · ${r.texts} ${r.texts === 1 ? "text" : "texts"}` : ""}
                          </span>
                        </span>
                      </label>
                    ),
                  },
                  { id: "basis", head: "Why we may use it", cell: (r) => BASIS_TEXT[r.permission_basis as keyof typeof BASIS_TEXT] ?? "Not reported" },
                  {
                    id: "said",
                    head: "Answer",
                    wide: true,
                    cell: (r) => (r.ai_use === "unknown" ? <StateTag state="waiting">Not decided</StateTag> : `${r.ai_use_by ?? "Somebody"}, ${r.ai_use_at ? formatUtc(r.ai_use_at) : "time not reported"}: ${r.ai_use_note ?? "no reason given"}`),
                  },
                ]}
              />
              {d.not_shown ? <p className="small muted card-body">{d.not_shown} more are not shown. They appear when these are decided.</p> : null}
              {last && !open.length ? <p className="small card-body" role="status" data-testid="ai-use-last">{last}</p> : null}
              {open.length ? (
                <div className="card-body stack">
                  <div className="btn-row">
                    <button type="button" className="btn btn-sm btn-ghost" onClick={() => setChosen(picked.length === open.length ? [] : open.slice(0, 100).map(keyOf))} data-testid="ai-use-all">
                      {picked.length === open.length ? "Choose none" : `Choose all ${Math.min(open.length, 100)}`}
                    </button>
                    <span className="small muted">{picked.length} chosen</span>
                  </div>
                  <AiUseDecide
                    owner={owner}
                    items={picked}
                    now={state}
                    onDone={(said) => {
                      setLast(said);
                      setChosen([]);
                      list.refresh();
                      onChanged();
                    }}
                  />
                </div>
              ) : d.items.length ? <p className="small muted card-body" data-testid="ai-use-read-only">An administrator decides this; for one brand also its editor.</p> : null}
            </>
          );
        }}
      </SectionGate>
    </section>
  );
}

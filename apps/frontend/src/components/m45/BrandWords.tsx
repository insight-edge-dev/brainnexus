"use client";

/** The word list of a brand (Mission 45): how a name is written, and what the brand never says. Every new piece is checked against it. */
import { useState } from "react";
import type { BrandOut } from "../../contracts/generated";
import { clientsApi } from "../../lib/multiclient-client";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { ActionStatus, RoleNote, type useAction } from "../m37/common";
import { DataTable, StateTag } from "../ui/kit";
import { AskDialog, type Values } from "./commercial/kit";

interface Word {
  word: string;
  use: "write" | "never";
  instead?: string;
  note?: string;
}

const wordsOf = (b: BrandOut): Word[] => (Array.isArray(b.settings.words) ? (b.settings.words as Word[]) : []);
const same = (a: string, b: string) => a.trim().toLocaleLowerCase() === b.trim().toLocaleLowerCase();

export function BrandWords({ tid, b, roles, a, onSaved }: { tid: string; b: BrandOut; roles: string[] | null; a: ReturnType<typeof useAction>; onSaved: () => void }) {
  const words = wordsOf(b);
  const [open, setOpen] = useState<Word | "new" | null>(null);
  const block = roleBlock(roles, ROLE_REQUIREMENTS.clientAdmin) ?? (b.status === "archived" ? "An archived brand cannot be changed." : null);
  const old = open && open !== "new" ? open : null;
  const save = async (next: Word[]) => {
    await clientsApi.updateBrand(tid, b.brand_id, { expected_version: b.version, settings: { words: next } });
    onSaved();
  };
  const submit = async (v: Values) => {
    const w: Word = { word: v.word.trim(), use: v.use as Word["use"], ...(v.use === "never" && v.instead.trim() ? { instead: v.instead.trim() } : {}), ...(v.note.trim() ? { note: v.note.trim() } : {}) };
    await save([...words.filter((x) => x !== old), w].sort((x, y) => x.word.localeCompare(y.word)));
  };
  return (
    <section className="card mt-2" aria-label="Words of the brand" data-testid="brand-words">
      <div className="card-head">
        <div>
          <h2>Words of the brand</h2>
          <p>A piece with a word that the brand never uses stops before a picture or a voice is made. Another way of writing a name is shown to the reviewer. Nothing is changed without a person.</p>
        </div>
        <button type="button" className="btn" disabled={!!block || a.busy} onClick={() => setOpen("new")} data-testid="brand-word-add">
          Add a word
        </button>
      </div>
      <DataTable<Word>
        caption="Words of the brand"
        testId="brand-words-table"
        rows={words}
        rowKey={(w) => w.word}
        none={<p className="muted">No words yet. Add the names of your products as they are written, and words you never want to read.</p>}
        columns={[
          { id: "word", head: "Word", cell: (w) => w.word },
          { id: "use", head: "Rule", cell: (w) => (w.use === "never" ? <StateTag state="blocked">Never used</StateTag> : <StateTag state="approved">Written like this</StateTag>) },
          { id: "instead", head: "Instead", cell: (w) => w.instead ?? "—" },
          { id: "note", head: "Note", cell: (w) => w.note ?? "—" },
          {
            id: "act",
            head: "Change",
            cell: (w) => (
              <span className="btn-row">
                <button type="button" className="btn btn-sm" disabled={!!block || a.busy} onClick={() => setOpen(w)} aria-label={`Change ${w.word}`} data-testid="brand-word-edit">
                  Change
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  disabled={!!block || a.busy}
                  onClick={() =>
                    void a.run(async () => {
                      await save(words.filter((x) => x !== w));
                      return `“${w.word}” was removed from the list.`;
                    })
                  }
                  aria-label={`Remove ${w.word}`}
                  data-testid="brand-word-remove"
                >
                  Remove
                </button>
              </span>
            ),
          },
        ]}
      />
      <div className="card-body">
        <RoleNote reason={block} testId="brand-words-role" />
        <ActionStatus a={a} testId="brand-words" />
      </div>
      {open ? (
        <AskDialog
          title={old ? `Change “${old.word}”` : "Add a word"}
          testId="brand-word-dialog"
          confirmLabel="Save"
          initial={old ? { word: old.word, use: old.use, instead: old.instead ?? "", note: old.note ?? "" } : {}}
          asks={[
            { name: "word", label: "Word or name", max: 80, check: (v) => (words.some((x) => x !== old && same(x.word, v)) ? "This word is in the list already." : null) },
            { name: "use", label: "Rule", kind: "select", options: [["write", "Always written like this"], ["never", "Never used"]] },
            { name: "instead", label: "Use this instead", optional: true, max: 80, when: (v) => v.use === "never" },
            { name: "note", label: "Note for the reviewer", optional: true, wide: true, max: 200 },
          ]}
          onClose={() => setOpen(null)}
          onSubmit={submit}
        />
      ) : null}
    </section>
  );
}

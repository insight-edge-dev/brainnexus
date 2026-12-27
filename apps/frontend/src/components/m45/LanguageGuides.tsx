"use client";

/** The language guides of a brand (Mission 45): how it speaks in one language in one region. The writer and every translator read them. */
import { useState } from "react";
import type { BrandOut } from "../../contracts/generated";
import { clientsApi } from "../../lib/multiclient-client";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { ActionStatus, RoleNote, useAction } from "../m37/common";
import { DataTable } from "../ui/kit";
import { AskDialog, type Values } from "./commercial/kit";

const LANGUAGES = [["en", "English"], ["hi", "Hindi"]] as const;
const PARTS = [
  ["address", "How people are addressed"],
  ["numbers", "Numbers, units and dates"],
  ["examples", "Examples people know"],
  ["avoid", "What is avoided"],
] as const;
type Guide = { language: string; region?: string } & Partial<Record<(typeof PARTS)[number][0], string>>;

const guidesOf = (b: BrandOut): Guide[] => (Array.isArray(b.settings.language_guides) ? (b.settings.language_guides as Guide[]) : []);
const label = (g: Guide) => `${LANGUAGES.find(([k]) => k === g.language)?.[1] ?? g.language}${g.region ? ` for ${g.region}` : ""}`;
const same = (g: Guide, v: Values) => g.language === v.language && (g.region ?? "").toLowerCase() === (v.region ?? "").trim().toLowerCase();

export function LanguageGuides({ tid, b, roles, onSaved }: { tid: string; b: BrandOut; roles: string[] | null; onSaved: () => void }) {
  const guides = guidesOf(b);
  const a = useAction();
  const [open, setOpen] = useState<Guide | "new" | null>(null);
  const block = roleBlock(roles, ROLE_REQUIREMENTS.clientAdmin) ?? (b.status === "archived" ? "An archived brand cannot be changed." : null);
  const old = open && open !== "new" ? open : null;
  const save = async (next: Guide[]) => {
    await clientsApi.updateBrand(tid, b.brand_id, { expected_version: b.version, settings: { language_guides: next } });
    onSaved();
  };
  const submit = async (v: Values) => {
    const g: Guide = { language: v.language };
    if (v.region?.trim()) g.region = v.region.trim();
    for (const [k] of PARTS) if (v[k]?.trim()) g[k] = v[k].trim();
    await save([...guides.filter((x) => x !== old), g].sort((x, y) => label(x).localeCompare(label(y))));
  };
  return (
    <section className="card mt-2" aria-label="Language guides" data-testid="language-guides">
      <div className="card-head">
        <div>
          <h2>Language guides</h2>
          <p>How the brand speaks in one language and region. The writer of a new piece and every translator read the guide of their place. It changes wording and examples, never a fact, a notice or a check.</p>
        </div>
        <button type="button" className="btn" disabled={!!block || a.busy} onClick={() => setOpen("new")} data-testid="language-guide-add">
          Add a guide
        </button>
      </div>
      <DataTable<Guide>
        caption="Language guides"
        testId="language-guides-table"
        rows={guides}
        rowKey={label}
        none={<p className="muted">No guide yet. Pieces follow the tone and the words of the brand.</p>}
        columns={[
          { id: "for", head: "For", cell: label },
          ...PARTS.map(([k, head]) => ({ id: k, head, cell: (g: Guide) => g[k] ?? "—" })),
          {
            id: "act",
            head: "Change",
            cell: (g) => (
              <span className="btn-row">
                <button type="button" className="btn btn-sm" disabled={!!block || a.busy} onClick={() => setOpen(g)} aria-label={`Change ${label(g)}`} data-testid="language-guide-edit">
                  Change
                </button>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  disabled={!!block || a.busy}
                  aria-label={`Remove ${label(g)}`}
                  data-testid="language-guide-remove"
                  onClick={() =>
                    void a.run(async () => {
                      await save(guides.filter((x) => x !== g));
                      return `The guide ${label(g)} was removed.`;
                    })
                  }
                >
                  Remove
                </button>
              </span>
            ),
          },
        ]}
      />
      <div className="card-body">
        <RoleNote reason={block} testId="language-guides-role" />
        <ActionStatus a={a} testId="language-guides-action" />
      </div>
      {open ? (
        <AskDialog
          title={old ? `Change ${label(old)}` : "Add a language guide"}
          testId="language-guide-dialog"
          confirmLabel="Save"
          initial={old ? { language: old.language, region: old.region ?? "", address: old.address ?? "", numbers: old.numbers ?? "", examples: old.examples ?? "", avoid: old.avoid ?? "" } : {}}
          check={(v) => (guides.some((x) => x !== old && same(x, v)) ? "There is a guide for this language and region already." : PARTS.some(([k]) => v[k]?.trim()) ? null : "Say at least one thing.")}
          asks={[
            { name: "language", label: "Language", kind: "select", options: LANGUAGES.map(([k, l]) => [k, l]) },
            { name: "region", label: "Region, as in the profile of the place (empty: every region)", optional: true, max: 60 },
            ...PARTS.map(([name, l]) => ({ name, label: l, optional: true, wide: true, max: 100 })),
          ]}
          onClose={() => setOpen(null)}
          onSubmit={submit}
        />
      ) : null}
    </section>
  );
}

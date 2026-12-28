"use client";

/**
 * Mission 46: the property an account belongs to. Without one the publishing gate refuses everything (PROPERTY_REQUIRED), so the
 * list says it and leads to the field. The choices are the ones the server gives this person for this brand; nothing is chosen
 * for anybody.
 */
import { useCallback } from "react";
import { launchApi } from "../../lib/launch-client";
import type { ApiMode } from "../../lib/mode";
import type { AccountRow } from "../../lib/multiclient-client";
import { useSandbox } from "../../lib/use-sandbox";

export const NO_PLACE = "Nothing can be published from this account until it belongs to a place.";
const STATUS: Record<string, string> = { active: "", archived: " (archived)", paused: " (paused)" };

export interface BrandProperties {
  /** null: not read yet, or not readable */
  items: { property_id: string; name: string; status: string }[] | null;
  failed: boolean;
  /** opens the section where a property is added */
  open: () => void;
}

export function useBrandProperties(mode: ApiMode, tid: string | null, brandId: string, open: () => void): BrandProperties {
  const load = useCallback(() => (tid ? launchApi.list(tid, brandId) : Promise.resolve(null)), [tid, brandId]);
  const { state } = useSandbox(mode, load);
  return { items: state.data?.items ?? null, failed: state.status === "error", open };
}

const label = (p: { name: string; status: string }) => p.name + (STATUS[p.status] ?? " (not active yet)");

/** What the row of an account says about its property. `choose` is missing where this person may not change the account. */
export function PropertyOfAccount({ a, of, choose }: { a: AccountRow; of: BrandProperties; choose?: () => void }) {
  const own = of.items?.find((p) => p.property_id === a.property_id);
  if (a.property_id && own?.status !== "archived")
    return (
      <div className="cell-sub" data-testid="acc-property">
        Property: {own ? label(own) : a.property_id}
      </div>
    );
  if (a.status === "archived") return <div className="cell-sub" data-testid="acc-property">No property</div>;
  return (
    <div className="cell-sub" data-testid="acc-no-property">
      <strong>{own ? `Its property ${own.name} is archived. ` : null}{NO_PLACE}</strong>{" "}
      {choose ? (
        <button type="button" className="btn btn-sm" data-testid="acc-choose-property" onClick={choose}>
          Choose a property
        </button>
      ) : null}
    </div>
  );
}

export function PropertyField({ id, of, value, onChange, current = null, focus = false, testId }: { id: string; of: BrandProperties; value: string; onChange: (v: string) => void; current?: string | null; focus?: boolean; testId: string }) {
  const free = of.items?.filter((p) => p.status !== "archived" || p.property_id === current) ?? [];
  const unknown = !!current && !free.some((p) => p.property_id === current);
  return (
    <div className="field">
      <label htmlFor={id}>Property this account belongs to</label>
      <select id={id} className="select" data-testid={testId} value={value} autoFocus={focus} aria-describedby={`${id}-h`} onChange={(e) => onChange(e.target.value)}>
        <option value="">Not chosen</option>
        {unknown ? <option value={current}>{current}</option> : null}
        {free.map((p) => (
          <option key={p.property_id} value={p.property_id}>
            {label(p)}
          </option>
        ))}
      </select>
      <span id={`${id}-h`} className="field-hint" data-testid={`${testId}-hint`}>
        {of.failed ? "The properties of this brand could not be read. Load the page again to choose one. " : of.items && !free.length ? "This brand has no property yet. " : null}
        {value ? null : NO_PLACE}
      </span>
      {of.items && !free.length ? (
        <div>
          <button type="button" className="btn btn-sm" data-testid={`${testId}-add`} onClick={of.open}>
            Add a property
          </button>
        </div>
      ) : null}
    </div>
  );
}

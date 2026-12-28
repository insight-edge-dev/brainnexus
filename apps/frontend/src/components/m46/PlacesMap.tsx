"use client";

/**
 * Every place a property could go out, also where the platform is off (Mission 46, QA501-Q03-04; GET /clients/{id}/places). Read only: a way
 * out is added and switched under the step "Accounts" of a property.
 */
import { Fragment, useCallback, useState } from "react";
import type { PlaceMap as View } from "../../contracts/generated";
import { FORMAT_TEXT, launchApi, ROUTE_MODE } from "../../lib/launch-client";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError } from "../m37/common";
import { LoadingState, StatusBadge } from "../ui/primitives";

const STATE = {
  PLATFORM_OFF: ["disabled", "Platform off"],
  NO_ACCOUNT: ["idle", "No account"],
  OFF: ["idle", "Off"],
  MANUAL: ["ok", "A person starts it"],
  AUTOMATIC: ["ok", "Automatic after approval"],
} as const satisfies Record<View["cells"][number]["state"], readonly [string, string]>;

/** `stamp`: what was last changed; the map is read again after a change. */
export function PlacesMap({ mode, tid, stamp }: { mode: ApiMode; tid: string; stamp: string }) {
  const [open, setOpen] = useState(false);
  return (
    <details data-testid="places" onToggle={(e) => e.currentTarget.open && setOpen(true)}>
      <summary>All places at a glance</summary>
      {open ? <Places key={stamp} mode={mode} tid={tid} /> : null}
    </details>
  );
}

function Places({ mode, tid }: { mode: ApiMode; tid: string }) {
  const load = useCallback(() => launchApi.places(tid), [tid]);
  const { state } = useSandbox<View>(mode, load);
  const v = state.data;
  if (state.error) return <ActionError error={state.error} testId="places-error" />;
  if (!v) return <LoadingState label="Loading the places…" rows={3} />;
  if (!v.properties.length) return <p className="small muted" data-testid="places-none">No property yet, so there is no place either.</p>;
  const cell = (property: string, platform: string) => v.cells.find((c) => c.property_id === property && c.platform === platform);
  return (
    <div className="stack" style={{ marginTop: 8 }}>
      <p className="small" style={{ margin: 0 }}>{v.properties.length} {v.properties.length === 1 ? "property" : "properties"} on {v.platforms.length} platforms: {v.cells.length} places. A place that is off stays listed. Posting for real is switched off everywhere.</p>
      <div className="table-wrap" tabIndex={0} role="region" aria-label="All places">
        <table className="data-table" data-testid="places-table">
          <thead>
            <tr>
              <th scope="col">Property</th>
              {v.platforms.map((p) => <th key={p.platform} scope="col">{p.label}{p.kind === "search" ? <div className="cell-sub">is found, not posted</div> : null}</th>)}
            </tr>
          </thead>
          <tbody>
            {v.properties.map((x) => (
              <tr key={x.property_id} data-testid="places-row" data-property={x.property_id}>
                <th scope="row">{x.name}<div className="cell-sub">{x.brand_name}</div></th>
                {v.platforms.map((p) => {
                  const c = cell(x.property_id, p.platform);
                  return (
                    <td key={p.platform} data-testid="place" data-platform={p.platform} data-state={c?.state} data-label={p.kind === "search" ? `${p.label} (is found, not posted)` : p.label}>
                      <div>
                      {c ? <StatusBadge value={STATE[c.state][0]} label={STATE[c.state][1]} /> : null}
                      {c?.ways.map((w) => <div key={`${w.account_id}-${w.format}`} className="cell-sub">{w.account_name ?? w.account_id}: {p.formats.find((f) => f.key === w.format)?.label ?? FORMAT_TEXT[w.format] ?? w.format}, {ROUTE_MODE[w.mode].toLowerCase()}</div>)}
                      </div>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details data-testid="places-formats">
        <summary className="small">What each platform knows, and what can be sent from here</summary>
        <dl className="small" style={{ margin: "0.5rem 0 0" }}>
          {v.platforms.map((p) => (
            <Fragment key={p.platform}>
              <dt><strong>{p.label}</strong>{p.why_off ? ` (off: ${p.why_off})` : ""}</dt>
              <dd style={{ margin: "0 0 0.5rem" }} data-testid="places-format-list" data-platform={p.platform}>
                {p.formats.map((f) => `${f.label}${f.possible ? (f.goes_out_as.length ? ` (goes out as ${f.goes_out_as.map((k) => (FORMAT_TEXT[k] ?? k).toLowerCase()).join(" or ")})` : "") : p.on ? " (nothing here sends it yet)" : ""}`).join(", ")}.
              </dd>
            </Fragment>
          ))}
        </dl>
      </details>
    </div>
  );
}

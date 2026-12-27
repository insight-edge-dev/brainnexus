"use client";

/** How many of the client's credits each brand may use in a month; asked again when credits are held for a piece (Mission 45, T35). */
import { useState } from "react";
import type { BrandLimit, BrandLimitIn, BrandLimitList } from "../../../contracts/generated";
import { typedOf, unitsOf } from "../../../lib/commercial-client";
import { creditsText } from "../../../lib/credits";
import type { ApiMode } from "../../../lib/mode";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError } from "../../m37/common";
import { LoadingState } from "../../ui/primitives";
import { AskDialog, Card, DataTable, REASON } from "./kit";

/** `load` and `save`: stable between renders. */
export function BrandLimits({ mode, load, save }: { mode: ApiMode; load: () => Promise<BrandLimitList>; save: (brand: string, b: BrandLimitIn) => Promise<BrandLimitList> }) {
  const r = useSandbox<BrandLimitList>(mode, load);
  const [newest, setNewest] = useState<BrandLimitList | null>(null);
  const [asking, setAsking] = useState<BrandLimit | null>(null);
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="brand-limits-error" />;
  const d = newest ?? r.state.data;
  if (!d) return <LoadingState label="Reading the limits of the brands…" rows={1} />;
  return (
    <Card title="Limits of the brands" note="A brand with a limit can use at most that many of the credits in one month. The month begins on the first day in India." testId="brand-limits">
      <DataTable
        testId="brand-limit-table"
        caption="Limits of credits of each brand"
        empty="There is no brand yet."
        head={["Brand", "Limit for a month", "Used or held this month", "Left", ""]}
        rows={d.items.map((b) => ({
          key: b.brand_id,
          cells: [
            <strong key="n">{b.brand_name}</strong>,
            <span key="l">
              {b.month_microcredits === null ? "No limit of its own" : creditsText(b.month_microcredits)}
              {b.reason ? <div className="cell-sub">{b.reason}</div> : null}
            </span>,
            creditsText(b.used_microcredits),
            b.left_microcredits === null ? "—" : creditsText(b.left_microcredits),
            d.may_change ? (
              <button key="b" type="button" className="btn btn-sm" data-testid="brand-limit-edit" onClick={() => setAsking(b)}>
                Change
              </button>
            ) : null,
          ],
        }))}
      />
      {asking ? (
        <AskDialog
          title={`Limit of ${asking.brand_name}`}
          confirmLabel="Save the limit"
          testId="brand-limit-dialog"
          onClose={() => setAsking(null)}
          initial={{ credits: typedOf(asking.month_microcredits, 6) }}
          asks={[
            { name: "credits", label: "Credits for one month", kind: "number", optional: true, hint: "Empty: no limit of its own. 0: nothing new can start.", check: (v) => (unitsOf(v, 6) !== null && !v.trim().startsWith("-") ? null : "Write a number of credits.") },
            REASON,
          ]}
          onSubmit={async (v) => setNewest(await save(asking.brand_id, { month_microcredits: v.credits.trim() ? unitsOf(v.credits, 6) : null, reason: v.reason.trim(), expected_version: asking.version }))}
        >
          <p>Pieces in work are finished. The free credits of the client stay the outer limit.</p>
        </AskDialog>
      ) : null}
    </Card>
  );
}

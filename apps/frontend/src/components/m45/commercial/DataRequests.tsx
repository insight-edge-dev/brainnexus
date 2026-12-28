"use client";

/** Requests about a client's data, in the client's words and in the Super Admin's list (Mission 45, T43). */
import type { PrivacyRequest, PrivacyRule } from "../../../contracts/generated";
import { dayOf } from "../../../lib/commercial-client";
import { formatInt, formatUtc } from "../../../lib/format";
import type { ReactNode } from "react";
import { DataTable } from "./kit";

const STATE: Record<string, string> = { requested: "Waits for a decision", approved: "Approved, waiting period runs", refused: "Refused", withdrawn: "Taken back", done: "Done" };

export function RequestTable({ items, action, empty }: { items: PrivacyRequest[]; action?: (r: PrivacyRequest) => ReactNode; empty: string }) {
  return (
    <DataTable
      testId="data-requests"
      caption="Requests about the data"
      empty={empty}
      head={["Request", "Asked", "State", "Result", ""]}
      rows={items.map((r) => {
        const x = (r.result ?? {}) as Record<string, unknown>;
        const left = Object.entries((x.left as Record<string, number> | undefined) ?? {});
        const kept = (x.kept as { what: string; records: number }[] | undefined) ?? [];
        const n = (k: string) => (typeof x[k] === "number" ? (x[k] as number) : null);
        const gone = ((x.places as { place: string; records: number; not_found: number }[] | undefined) ?? []).filter((p) => p.not_found > 0);
        const files = n("files_left") ?? 0; // the files go last: the records are erased by then
        const open = r.kind === "DELETION" && (x.finished === false || left.length > 0);
        return {
          key: r.request_id,
          data: { state: r.state, kind: r.kind },
          cells: [
            <span key="k">
              <strong>{r.kind === "EXPORT" ? "Copy of the data" : "Deletion"}</strong>
              {r.kind === "DELETION" ? <div className="cell-sub">{r.reason}</div> : null}
            </span>,
            formatUtc(r.requested_at),
            <span key="s">
              {open ? <strong data-testid="deletion-not-finished">Not finished</strong> : STATE[r.state] ?? r.state}
              {open ? <div className="cell-sub">{r.state === "approved" ? "it was carried out, but something is left; it can be carried out again" : "something was left; ask for the deletion again"}</div> : null}
              {!open && r.state === "approved" && r.not_before ? <div className="cell-sub">nothing is erased before {dayOf(r.not_before)}</div> : null}
              {r.decision_reason ? <div className="cell-sub">{r.decision_reason}</div> : null}
            </span>,
            r.state !== "done" && !open ? (
              "—"
            ) : r.kind === "EXPORT" ? (
              <span key="r">
                {n("bytes") === null ? "Taken" : `${formatInt(Math.ceil((n("bytes") ?? 0) / 1024))} kB`}
                {typeof x.sha256 === "string" ? <div className="cell-sub">fingerprint {x.sha256.slice(0, 16)}…</div> : null}
              </span>
            ) : (
              <span key="r">
                {formatInt(n("rows_erased"))} records and {formatInt(n("files_erased"))} files erased
                {open ? (
                  <div className="cell-sub" data-testid="deletion-left">
                    Left: {[...left.map(([table, rows]) => `${table.replaceAll("_", " ")} (${formatInt(rows)})`), ...(files || !left.length ? [`files (${formatInt(files)})`] : [])].join(", ")}
                  </div>
                ) : (
                  <div className="cell-sub">counted again afterwards: nothing left</div>
                )}
                {gone.length ? (
                  <div className="cell-sub" data-testid="deletion-not-found">
                    On record but not found, so not erased: {gone.map((p) => `${p.place} (${formatInt(p.not_found)} of ${formatInt(p.records)})`).join(", ")}
                  </div>
                ) : null}
                {kept.length ? (
                  <details className="cell-sub" data-testid="deletion-kept">
                    <summary>What stays by rule</summary>
                    <ul>
                      {kept.map((k) => (
                        <li key={k.what}>
                          {k.what} ({formatInt(k.records)})
                        </li>
                      ))}
                    </ul>
                  </details>
                ) : null}
              </span>
            ),
            action?.(r),
          ],
        };
      })}
    />
  );
}

export function Rules({ rules, notReached }: { rules: PrivacyRule[]; notReached: string[] }) {
  const list = (kind: string) => [...new Set(rules.filter((r) => r.rule === kind).map((r) => r.what))];
  return (
    <div className="card-body grid grid-2">
      <div>
        <h3>What a deletion erases</h3>
        <ul className="small">
          {list("ERASE").map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      </div>
      <div>
        <h3>What stays, and why</h3>
        <ul className="small">
          {list("KEEP").map((x) => (
            <li key={x}>{x}</li>
          ))}
          {notReached.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      </div>
    </div>
  );
}

"use client";

/** Everything that waits because it is on hold, was refused or failed, oldest first, and who takes care of it (Mission 45). */
import Link from "next/link";
import { Fragment, useCallback, useState } from "react";
import type { HoldList } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import type { ApiMode } from "../../lib/mode";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { waitText, workApi } from "../../lib/work-client";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice } from "../ui/primitives";
import { AssignPerson, personText } from "./AssignPerson";

const FIRST = 12;

export function HoldsList({ mode, tenant, brand, admin }: { mode: ApiMode; tenant: string | null; brand: string; admin: boolean }) {
  const load = useCallback(() => workApi.holds(tenant, brand || undefined), [tenant, brand]);
  const list = useSandbox<HoldList>(mode, load);
  const [open, setOpen] = useState<string | null>(null);
  const [only, setOnly] = useState<"all" | "nobody">("all");
  const [shown, setShown] = useState(FIRST);
  usePoll(list.poll, 30_000, !!list.state.data && open === null);
  return (
    <section className="card" aria-labelledby="holds-h" data-testid="holds">
      <div className="card-head">
        <div>
          <h2 id="holds-h">On hold</h2>
          <p>Nothing here goes on by itself. The longest waiting stands first.</p>
        </div>
        <label className="row small" style={{ gap: "0.35rem" }}>
          <input type="checkbox" checked={only === "nobody"} onChange={(e) => setOnly(e.target.checked ? "nobody" : "all")} data-testid="holds-nobody" /> Only what nobody has
        </label>
      </div>
      <SectionGate state={list.state} retry={list.retry} what="What is on hold" testId="holds-state">
        {(d) => {
          const items = only === "all" ? d.items : d.items.filter((x) => !x.assignment);
          return (
            <>
              {list.lost ? <div className="card-body"><Notice tone="warn">No connection. This list is old and may have changed.</Notice></div> : null}
              {!d.complete ? <div className="card-body"><Notice tone="warn">{d.total > d.items.length ? `The ${d.items.length} oldest of ${d.total} are listed.` : "The list is still being put together; more may be on hold."}</Notice></div> : null}
              {items.length === 0 ? (
                <EmptyState icon="check" title={d.items.length ? "Everything on hold has a person" : d.complete ? "Nothing is on hold" : "Nothing found so far"} testId="holds-empty" />
              ) : (
                <div className="table-wrap" tabIndex={0} role="region" aria-label="On hold">
                  <table>
                    <thead><tr><th scope="col">Piece</th><th scope="col">Why</th><th scope="col">Waits</th><th scope="col">Who has it</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
                    <tbody>
                      {items.slice(0, shown).map((x) => (
                        <Fragment key={x.content_id}>
                          <tr data-testid="hold-row" data-id={x.content_id} data-status={x.status}>
                            <th scope="row">
                              <Link className="cell-title" href={contentHref(x.content_id, admin ? x.tenant_id : null)}>{x.title}</Link>
                              <div className="cell-sub">{[admin ? x.client_name : null, x.brand_name ?? x.brand_id].filter(Boolean).join(" · ")}</div>
                            </th>
                            <td><strong>{x.label}</strong><div className="small" style={{ whiteSpace: "normal" }}>{x.reason}{x.required_action ? ` Next: ${x.required_action}.` : ""}</div></td>
                            <td className="nowrap">{waitText(x.hours)}</td>
                            <td data-testid="hold-person">{personText(x.assignment)}</td>
                            <td>
                              <button type="button" className="btn btn-sm" aria-expanded={open === x.content_id} onClick={() => setOpen(open === x.content_id ? null : x.content_id)} data-testid="hold-assign">
                                {open === x.content_id ? "Close" : "Person…"}
                              </button>
                            </td>
                          </tr>
                          {open === x.content_id ? (
                            <tr>
                              <td colSpan={5}><AssignPerson kind="hold" refId={x.content_id} tenant={admin ? x.tenant_id : null} onChange={list.refresh} /></td>
                            </tr>
                          ) : null}
                        </Fragment>
                      ))}
                    </tbody>
                  </table>
                  {items.length > shown ? (
                    <p className="btn-row" style={{ padding: "0.75rem 1rem", margin: 0 }}>
                      <span className="small muted">{shown} of {items.length}</span>
                      <button type="button" className="btn btn-sm" onClick={() => setShown(shown + 25)} data-testid="holds-more">Show more</button>
                    </p>
                  ) : null}
                </div>
              )}
            </>
          );
        }}
      </SectionGate>
    </section>
  );
}

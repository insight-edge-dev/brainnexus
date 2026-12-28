"use client";

/** /platform/commercial/data: requests to delete a client's data, legal holds, and carrying a deletion out (Mission 45, T43). */
import { useCallback, useState } from "react";
import type { ClientData, ClientsData, DeletionPreview, PrivacyRequest } from "../../../contracts/generated";
import { commercialApi } from "../../../lib/commercial-client";
import { formatInt, formatUtc } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError } from "../../m37/common";
import { LoadingState, Notice, StatusBadge } from "../../ui/primitives";
import { RequestTable, Rules } from "./DataRequests";
import { AskDialog, Card, CommercialPage, DataTable, PERSON, REASON } from "./kit";
import { MessagesDesk } from "./Messages";

type Asking = { what: "decide" | "carry" | "lost"; c: ClientData; r: PrivacyRequest } | { what: "hold"; c: ClientData } | { what: "lift"; c: ClientData; hold: string };

export function ClientsDataView({ mode }: { mode: ApiMode }) {
  const [asking, setAsking] = useState<Asking | null>(null);
  return (
    <CommercialPage<ClientsData>
      mode={mode}
      eyebrow="Commercial"
      title="Clients' data"
      subtitle="A client can take its data along by itself. A deletion needs the request of the client, your decision, a waiting period and an archived client."
      load={commercialApi.clientsData}
      loadingLabel="Reading the requests…"
    >
      {(r, put) => {
        const busy = r.items.filter((c) => c.requests.length || c.on_hold);
        return (
          <>
            {busy.length ? null : (
              <Notice>
                <span data-testid="no-requests">No client has asked for anything yet, and there is no legal hold.</span>
              </Notice>
            )}
            {busy.map((c) => (
              <Card
                key={c.tenant_id}
                title={c.name}
                testId="client-data"
                note={<StatusBadge value={c.client_status} />}
                actions={
                  <button type="button" className="btn btn-sm" data-testid="hold-place" onClick={() => setAsking({ what: "hold", c })}>
                    Place a legal hold
                  </button>
                }
              >
                {c.holds.map((h) => (
                  <div key={h.entry_id} className="card-body row" data-testid="hold">
                    <span>
                      <strong>Legal hold:</strong> {h.reason} ({h.person_name}, {formatUtc(h.recorded_at)}). Nothing is erased while it exists.
                    </span>
                    <button type="button" className="btn btn-sm" data-testid="hold-lift" onClick={() => setAsking({ what: "lift", c, hold: h.entry_id })}>
                      Lift it
                    </button>
                  </div>
                ))}
                <RequestTable
                  items={c.requests}
                  empty="No request."
                  action={(x) =>
                    x.kind === "DELETION" && x.state === "requested" ? (
                      <button type="button" className="btn btn-sm btn-primary" data-testid="deletion-decide" onClick={() => setAsking({ what: "decide", c, r: x })}>
                        Decide
                      </button>
                    ) : x.kind === "DELETION" && x.state === "approved" ? (
                      <button type="button" className="btn btn-sm btn-danger" data-testid="deletion-carry" onClick={() => setAsking({ what: "carry", c, r: x })}>
                        Check and carry out
                      </button>
                    ) : null
                  }
                />
              </Card>
            ))}
            <Card title="All clients" note="A legal hold can be placed before anybody asks for a deletion." testId="hold-list">
              <DataTable
                testId="hold-table"
                caption="Clients"
                empty="There is no client yet."
                head={["Client", "Legal hold", ""]}
                rows={r.items.map((c) => ({
                  key: c.tenant_id,
                  cells: [
                    c.name,
                    c.on_hold ? "Yes" : "No",
                    <button key="b" type="button" className="btn btn-sm" data-testid="hold-place-any" onClick={() => setAsking({ what: "hold", c })}>
                      Place a legal hold
                    </button>,
                  ],
                }))}
              />
            </Card>
            <MessagesDesk mode={mode} />
            <Card title="What a deletion does">
              <Rules rules={r.rules} notReached={r.not_reached} />
            </Card>
            {asking?.what === "hold" || asking?.what === "lift" ? (
              <AskDialog
                title={asking.what === "hold" ? `Legal hold for ${asking.c.name}` : `Lift the legal hold of ${asking.c.name}?`}
                confirmLabel={asking.what === "hold" ? "Place the hold" : "Lift the hold"}
                testId="hold-dialog"
                onClose={() => setAsking(null)}
                asks={[PERSON, REASON]}
                onSubmit={async (v) => put(await commercialApi.hold(asking.c.tenant_id, { lifts: asking.what === "lift" ? asking.hold : null, person_name: v.person_name.trim(), reason: v.reason.trim() }))}
              >
                <p>{asking.what === "hold" ? "Nothing of this client can be erased until the hold is lifted." : "After this a deletion that was approved can be carried out."}</p>
              </AskDialog>
            ) : asking?.what === "decide" ? (
              <AskDialog
                title={`Deletion for ${asking.c.name}`}
                confirmLabel="Save the decision"
                testId="deletion-dialog"
                onClose={() => setAsking(null)}
                initial={{ days: "14" }}
                asks={[
                  { name: "yes", label: "Decision", kind: "select", options: [["no", "Refuse"], ["yes", "Approve"]] },
                  { name: "days", label: "Waiting period in days", kind: "number", when: (v) => v.yes === "yes", hint: `${r.waiting_days[0]} to ${r.waiting_days[1]}`, check: (v) => (/^\d{1,2}$/.test(v.trim()) && Number(v) >= r.waiting_days[0] && Number(v) <= r.waiting_days[1] ? null : `A whole number from ${r.waiting_days[0]} to ${r.waiting_days[1]}.`) },
                  { name: "keep", label: "The records that stay are kept until", kind: "date", optional: true, when: (v) => v.yes === "yes", hint: "Empty: not decided, so they stay." },
                  REASON,
                ]}
                onSubmit={async (v) => put(await commercialApi.decideDeletion(asking.c.tenant_id, asking.r.request_id, { approve: v.yes === "yes", waiting_days: v.yes === "yes" ? Number(v.days) : 14, records_kept_to: v.yes === "yes" && v.keep ? v.keep : null, reason: v.reason.trim() }))}
              >
                <p>The client wrote: {asking.r.reason}</p>
              </AskDialog>
            ) : asking?.what === "carry" ? (
              <Carry mode={mode} c={asking.c} r={asking.r} onClose={() => setAsking(null)} put={put} onLost={() => setAsking({ what: "lost", c: asking.c, r: asking.r })} />
            ) : asking?.what === "lost" ? (
              <AskDialog
                title={`Files of ${asking.c.name} are lost for good`}
                confirmLabel="Put this on record"
                tone="danger"
                testId="lost-dialog"
                onClose={() => setAsking(null)}
                asks={[PERSON, REASON]}
                onSubmit={async (v) => put(await commercialApi.filesLost(asking.c.tenant_id, asking.r.request_id, { person_name: v.person_name.trim(), reason: v.reason.trim() }))}
              >
                <p>Say this only when the storage was looked at and the files are really gone. Two different people have to say it. The result of the deletion then names these files as not found, not as erased.</p>
              </AskDialog>
            ) : null}
          </>
        );
      }}
    </CommercialPage>
  );
}

function Carry({ mode, c, r, onClose, put, onLost }: { mode: ApiMode; c: ClientData; r: PrivacyRequest; onClose: () => void; put: (d: ClientsData) => void; onLost: () => void }) {
  const load = useCallback(() => commercialApi.previewDeletion(c.tenant_id, r.request_id), [c.tenant_id, r.request_id]);
  const p = useSandbox<DeletionPreview>(mode, load);
  const d = p.state.data;
  const ready = !!d && !d.problems.length;
  return (
    <AskDialog
      title={`Erase the data of ${c.name}`}
      confirmLabel="Erase for good"
      tone="danger"
      testId="carry-dialog"
      onClose={onClose}
      check={() => (ready ? null : "This cannot be carried out yet.")}
      asks={ready ? [{ name: "confirm", label: `Type ${c.tenant_id} to confirm`, wide: true, check: (v) => (v.trim() === c.tenant_id ? null : "This is not the same.") }] : []}
      onSubmit={async (v) => put(await commercialApi.carryOut(c.tenant_id, r.request_id, { confirm: v.confirm.trim() }))}
    >
      {p.state.status === "error" ? (
        <ActionError error={p.state.error} testId="carry-error" />
      ) : !d ? (
        <LoadingState label="Counting…" rows={1} />
      ) : (
        <>
          <p data-testid="carry-counts">
            {formatInt(d.rows)} records in {Object.keys(d.tables).length} tables and {formatInt(d.folders)} folders with files would be erased. This cannot be undone.
          </p>
          {d.problems.map((x) => (
            <Notice key={x.code} tone="warn">
              <span data-testid="carry-problem" data-code={x.code}>
                Not possible yet: {x.text}
              </span>
            </Notice>
          ))}
          {d.missing.length ? (
            <div data-testid="carry-missing">
              <p>Not found: {d.missing.map((x) => `${x.place} (${formatInt(x.records)} on record)`).join(", ")}.</p>
              {d.loss_confirmed ? (
                <p>Two people said that they are lost for good. The result will name them as not found.</p>
              ) : (
                <>
                  {d.loss_stated ? (
                    <p data-testid="carry-loss-stated">
                      {d.loss_stated.person_name} said on {formatUtc(d.loss_stated.at)} that they are lost for good: {d.loss_stated.reason}. A second person has to confirm it.
                    </p>
                  ) : null}
                  <button type="button" className="btn btn-sm" data-testid="carry-lost" onClick={onLost}>
                    {d.loss_stated ? "Confirm the loss" : "They are lost for good"}
                  </button>
                </>
              )}
            </div>
          ) : null}
        </>
      )}
    </AskDialog>
  );
}

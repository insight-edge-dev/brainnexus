"use client";

/** /my-data: take the data along, ask for its deletion, and see who of the platform opened something (Mission 45, T43). */
import { useState } from "react";
import type { MyData, SupportLog } from "../../../contracts/generated";
import { myPlanApi } from "../../../lib/commercial-client";
import { formatUtc } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError, ActionStatus, useAction } from "../../m37/common";
import { LoadingState, Notice } from "../../ui/primitives";
import { RequestTable, Rules } from "./DataRequests";
import { InterfaceKeysCard } from "./InterfaceKeys";
import { MessagesCard } from "./Messages";
import { AskDialog, Card, CommercialPage, DataTable, REASON } from "./kit";

function save(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export function MyDataView({ mode }: { mode: ApiMode }) {
  const [asking, setAsking] = useState(false);
  const [files, setFiles] = useState(false);
  const a = useAction();
  const back = useAction();
  return (
    <CommercialPage<MyData> mode={mode} eyebrow="Account" title="Your data" subtitle="Take it along, ask for its deletion, and see when the operator opened something of yours." load={myPlanApi.data} loadingLabel="Reading…">
      {(r, put, refresh) => {
        const open = r.requests.find((x) => x.kind === "DELETION" && (x.state === "requested" || x.state === "approved"));
        return (
          <>
            {r.on_hold ? <Notice tone="warn">Your data is under a legal hold. It cannot be deleted for now.</Notice> : null}
            <Card title="Take your data along" note="One file with your brands, texts, plans, settings, decisions and your knowledge library with its versions, sources and licences. Keys and secrets are never in it. Every file is named with the state of its licence; material of somebody else without a cleared licence is named, but not handed out." testId="export">
              <div className="card-body stack">
                <label className="check-row">
                  <input type="checkbox" checked={files} disabled={a.busy} data-testid="export-files" onChange={(e) => setFiles(e.target.checked)} /> Also the pictures, sounds, films and the original files of your library (larger, takes longer)
                </label>
                <div>
                  <button
                    type="button"
                    className="btn btn-primary"
                    data-testid="export-start"
                    disabled={a.busy}
                    onClick={() =>
                      void a
                        .run(async () => {
                          const f = await myPlanApi.exportFile(files);
                          save(f.blob, f.name);
                          return "Your file is ready. It was not kept here.";
                        })
                        .then((ok) => ok && refresh())
                    }
                  >
                    {a.busy ? "Making the file…" : "Download my data"}
                  </button>
                </div>
                <ActionStatus a={a} testId="export" />
              </div>
            </Card>
            <Card
              title="Requests"
              testId="my-requests"
              actions={
                open ? null : (
                  <button type="button" className="btn btn-sm btn-danger" data-testid="deletion-ask" onClick={() => setAsking(true)}>
                    Ask for the deletion of my data
                  </button>
                )
              }
            >
              {back.done || back.error ? (
                <div className="card-body">
                  <ActionStatus a={back} testId="withdraw" />
                </div>
              ) : null}
              <RequestTable
                items={r.requests}
                empty="You have not asked for anything yet."
                action={(x) =>
                  x === open ? (
                    <button
                      type="button"
                      className="btn btn-sm"
                      data-testid="deletion-withdraw"
                      disabled={back.busy}
                      onClick={() =>
                        void back.run(async () => {
                          put(await myPlanApi.withdraw(x.request_id));
                          return "The request was taken back. Nothing is deleted.";
                        })
                      }
                    >
                      Take it back
                    </button>
                  ) : null
                }
              />
              <Rules rules={r.rules} notReached={r.not_reached} />
            </Card>
            <InterfaceKeysCard mode={mode} />
            <MessagesCard mode={mode} />
            <Access mode={mode} />
            {asking ? (
              <AskDialog title="Ask for the deletion of your data?" confirmLabel="Ask for the deletion" tone="danger" testId="ask-deletion" onClose={() => setAsking(false)} asks={[REASON]} onSubmit={async (v) => put(await myPlanApi.askDeletion(v.reason.trim()))}>
                <p>
                  A person of the operator decides about it. After that a waiting period of {r.waiting_days[0]} to {r.waiting_days[1]} days runs. You can take the request back until the deletion is carried out. Your work here ends with it.
                </p>
              </AskDialog>
            ) : null}
          </>
        );
      }}
    </CommercialPage>
  );
}

const FIRST = 10; // on a phone every entry is a block of its own

function Access({ mode }: { mode: ApiMode }) {
  const r = useSandbox<SupportLog>(mode, myPlanApi.supportLog);
  const [all, setAll] = useState(false);
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="access-error" />;
  if (!r.state.data) return <LoadingState label="Reading who opened something…" rows={1} />;
  return (
    <Card title="What the operator opened or changed" note={`Every time a person of the operator opened something of yours or changed it. Here are the last ${r.state.data.limit} changes and the last ${r.state.data.limit} looks.`} testId="access">
      <DataTable
        testId="access-table"
        caption="Access by the operator"
        empty="Nobody of the operator has opened anything of yours."
        head={["When", "What", "Only read", "Reason"]}
        rows={(all ? r.state.data.items : r.state.data.items.slice(0, FIRST)).map((x, i) => ({ key: String(i), cells: [formatUtc(x.at), x.what.charAt(0).toUpperCase() + x.what.slice(1), x.read_only ? "Yes" : "No, changed", x.reason ?? "—"] }))}
      />
      {!all && r.state.data.items.length > FIRST ? <div className="card-body"><button type="button" className="btn" onClick={() => setAll(true)} data-testid="access-all">Show all {r.state.data.items.length}</button></div> : null}
    </Card>
  );
}

"use client";

/** Signed messages to another system of a client when pieces changed: the client asks for an address, a person of the operator allows it (Mission 45, T43). */
import { useState } from "react";
import type { ClientMessageAddress, ClientMessageAddresses, MessageAddress, MessageAddresses } from "../../../contracts/generated";
import { commercialApi, myPlanApi } from "../../../lib/commercial-client";
import { formatInt, formatUtc } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError, ActionStatus, useAction } from "../../m37/common";
import { LoadingState, Notice } from "../../ui/primitives";
import { AskDialog, Card, DataTable, PERSON, REASON, type Ask } from "./kit";

const STATE: Record<MessageAddress["state"], string> = { asked: "Waits for the operator", allowed: "Gets messages", refused: "Refused", stopped: "Stopped" };

const asks = (r: MessageAddresses): Ask[] => [
  { name: "name", label: "Which system gets the messages?", max: 80, wide: true, check: (v) => (v.trim().length < 3 ? "Write at least 3 characters." : null) },
  { name: "address", label: "Its address", max: 500, wide: true, hint: "Starts with https:// and has no password in it.", check: (v) => (/^https:\/\/[^\s?#@]+\.[^\s?#@]+$/i.test(v.trim()) ? null : "An address such as https://shop.example/changes, without a question mark.") },
  { name: "brand", label: "For which brand?", kind: "select", options: [["*", "Every brand"], ...r.brands.map((b) => [b.brand_id, `Only ${b.name}`] as const)] },
];

/** Where an address stands and how its messages arrive. */
function Standing({ a }: { a: MessageAddress }) {
  return (
    <>
      {STATE[a.state]}
      {a.state === "refused" && a.decided_reason ? `: ${a.decided_reason}` : ""}
      {a.problem ? (
        <div data-testid="message-problem">
          The last message did not arrive. {a.problem}
          {a.next_at ? ` Next try: ${formatUtc(a.next_at)}.` : ""}
        </div>
      ) : null}
      {a.given_up ? <div>{formatInt(a.given_up)} given up in 30 days</div> : null}
    </>
  );
}

const arrived = (a: MessageAddress) => (a.last_sent_at ? `${formatInt(a.sent)} in 30 days, last ${formatUtc(a.last_sent_at)}` : "None yet");

export function MessagesCard({ mode }: { mode: ApiMode }) {
  const r = useSandbox<MessageAddresses>(mode, myPlanApi.messages);
  const [newer, setNewer] = useState<MessageAddresses | null>(null);
  const [asking, setAsking] = useState(false);
  const [ending, setEnding] = useState<MessageAddress | null>(null);
  const [key, setKey] = useState<{ name: string; key: string } | null>(null);
  const show = useAction();
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="messages-error" />;
  const d = newer ?? r.state.data;
  if (!d) return <LoadingState label="Reading which systems get messages…" rows={1} />;
  const open = d.items.filter((a) => a.state === "asked" || a.state === "allowed").length;
  return (
    <Card
      title="Messages to your other systems"
      note="Another program of yours can hear at once that pieces changed. A message says only which pieces; your program then reads them with its key. The operator checks every address before anything is sent to it."
      testId="messages"
      actions={
        d.on && open < d.most ? (
          <button type="button" className="btn btn-sm" data-testid="message-ask" onClick={() => setAsking(true)}>
            Ask for an address
          </button>
        ) : null
      }
    >
      {d.on ? null : (
        <div className="card-body">
          <Notice tone="info">
            <span data-testid="messages-off">The operator has not switched this on. No message is sent.</span>
          </Notice>
        </div>
      )}
      {key ? (
        <div className="card-body stack" data-testid="signing-key">
          <Notice tone="warn">
            This key proves to {key.name} that a message comes from here. Put it only into that system. Every look at it is recorded.
          </Notice>
          <code data-testid="signing-key-text" style={{ overflowWrap: "anywhere" }}>
            {key.key}
          </code>
          <div className="btn-row">
            <button type="button" className="btn btn-sm" data-testid="signing-key-close" onClick={() => setKey(null)}>
              Hide it
            </button>
          </div>
        </div>
      ) : null}
      <DataTable
        testId="messages-table"
        caption="Addresses that get messages"
        empty="No other system gets messages."
        head={["System", "Address", "State", "Arrived", ""]}
        rows={d.items.map((a) => ({
          key: a.target_id,
          cells: [
            a.name,
            <span key="a" style={{ overflowWrap: "anywhere" }}>
              {a.address}
              {a.brand_id ? ` (only ${a.brand_name ?? a.brand_id})` : ""}
            </span>,
            <Standing key="s" a={a} />,
            arrived(a),
            a.state === "asked" || a.state === "allowed" ? (
              <div key="b" className="btn-row">
                {a.state === "allowed" && d.on ? (
                  <button
                    type="button"
                    className="btn btn-sm"
                    data-testid="signing-key-show"
                    disabled={show.busy}
                    onClick={() =>
                      void show.run(async () => {
                        setKey({ name: a.name, key: (await myPlanApi.signingKey(a.target_id)).key });
                        return "";
                      })
                    }
                  >
                    Show the signing key<span className="sr-only"> of {a.name}</span>
                  </button>
                ) : null}
                <button type="button" className="btn btn-sm btn-danger" data-testid="message-stop" onClick={() => setEnding(a)}>
                  Stop<span className="sr-only"> messages to {a.name}</span>
                </button>
              </div>
            ) : (
              "—"
            ),
          ],
        }))}
      />
      <ActionStatus a={show} testId="signing-key" />
      {asking ? (
        <AskDialog
          title="Ask for an address"
          confirmLabel="Ask the operator"
          testId="message-dialog"
          asks={asks(d)}
          onClose={() => setAsking(false)}
          onSubmit={async (v) => setNewer(await myPlanApi.askMessageAddress({ name: v.name.trim(), address: v.address.trim(), brand_id: v.brand === "*" ? null : v.brand }))}
        />
      ) : null}
      {ending ? (
        <AskDialog title={`Stop messages to ${ending.name}?`} confirmLabel="Stop them" tone="danger" testId="message-end" asks={[]} onClose={() => setEnding(null)} onSubmit={async () => setNewer(await myPlanApi.stopMessageAddress(ending.target_id))}>
          <p>Nothing is sent to it any more, also not what waits now. To start again you ask for the address again.</p>
        </AskDialog>
      ) : null}
    </Card>
  );
}

type Deciding = { a: ClientMessageAddress; stop: boolean };

/** The operator's list: nothing is sent to an address nobody allowed here. */
export function MessagesDesk({ mode }: { mode: ApiMode }) {
  const r = useSandbox<ClientMessageAddresses>(mode, commercialApi.messageAddresses);
  const [newer, setNewer] = useState<ClientMessageAddresses | null>(null);
  const [deciding, setDeciding] = useState<Deciding | null>(null);
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="message-desk-error" />;
  const d = newer ?? r.state.data;
  if (!d) return <LoadingState label="Reading the addresses…" rows={1} />;
  return (
    <Card
      title="Addresses for messages"
      note="A client can ask that another system of its own hears of changed pieces. Allow an address only when you know that it belongs to the client. A message holds no text, no figure and no person."
      testId="message-desk"
    >
      {d.on ? null : (
        <div className="card-body">
          <Notice tone="info">
            <span data-testid="message-desk-off">Messages are switched off for every client. Nothing is sent, whatever is allowed here.</span>
          </Notice>
        </div>
      )}
      <DataTable
        testId="message-desk-table"
        caption="Addresses clients asked for"
        empty="No client asked for an address."
        head={["Client", "System", "Address", "State", "Arrived", ""]}
        rows={d.items.map((a) => ({
          key: a.target_id,
          cells: [
            a.client_name,
            a.name,
            <span key="a" style={{ overflowWrap: "anywhere" }}>
              {a.address}
              {a.brand_id ? ` (only ${a.brand_name ?? a.brand_id})` : ""}
            </span>,
            <Standing key="s" a={a} />,
            arrived(a),
            a.state === "asked" || a.state === "allowed" ? (
              <button key="b" type="button" className={`btn btn-sm${a.state === "asked" ? " btn-primary" : " btn-danger"}`} data-testid="message-decide" onClick={() => setDeciding({ a, stop: a.state === "allowed" })}>
                {a.state === "asked" ? "Decide" : "Stop"}
                <span className="sr-only"> about {a.name}</span>
              </button>
            ) : (
              "—"
            ),
          ],
        }))}
      />
      {deciding ? (
        <AskDialog
          title={deciding.stop ? `Stop messages to ${deciding.a.name}?` : `Messages to ${deciding.a.name}`}
          confirmLabel={deciding.stop ? "Stop them" : "Save the decision"}
          tone={deciding.stop ? "danger" : "primary"}
          testId="message-decision"
          onClose={() => setDeciding(null)}
          asks={[...(deciding.stop ? [] : [{ name: "outcome", label: "Decision", kind: "select", options: [["refuse", "Refuse"], ["allow", "Allow"]] } as const]), PERSON, REASON]}
          onSubmit={async (v) =>
            setNewer(
              await commercialApi.decideMessageAddress(deciding.a.tenant_id, deciding.a.target_id, {
                outcome: deciding.stop ? "stop" : v.outcome === "allow" ? "allow" : "refuse",
                person_name: v.person_name.trim(),
                reason: v.reason.trim(),
              }),
            )
          }
        >
          <p style={{ overflowWrap: "anywhere" }}>
            {deciding.a.client_name}: {deciding.a.address}
          </p>
        </AskDialog>
      ) : null}
    </Card>
  );
}

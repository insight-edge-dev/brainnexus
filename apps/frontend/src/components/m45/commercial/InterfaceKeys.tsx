"use client";

/** The part of /my-data about other systems of the client: a key per system, shown once, withdrawn at any time (Mission 45, T43). */
import { useState } from "react";
import type { InterfaceKey, InterfaceKeys } from "../../../contracts/generated";
import { myPlanApi } from "../../../lib/commercial-client";
import { formatInt, formatUtc } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { useSandbox } from "../../../lib/use-sandbox";
import { ActionError, ActionStatus, useAction } from "../../m37/common";
import { LoadingState, Notice } from "../../ui/primitives";
import { AskDialog, Card, DataTable, type Ask, type Values } from "./kit";

const STATE: Record<InterfaceKey["state"], string> = { works: "Works", ended: "Has ended", withdrawn: "Withdrawn", maker_left: "Has ended: who made it is no administrator any more" };

type May = InterfaceKey["may"][number];
const MAY: Record<May, { ask: string; said: string }> = {
  pieces: { ask: "Read the list of pieces: title, platform, where each stands, when it goes out", said: "the list of pieces" },
  results: { ask: "Read counted results of what went out", said: "results" },
  calendar: { ask: "Read the calendar: what is planned and when", said: "the calendar" },
  ask: { ask: "Ask for a piece of content; a person of your team decides about it", said: "may ask for content" },
};
const ALL = Object.keys(MAY) as May[];
const chosen = (v: Values) => ALL.filter((m) => v[m] === "yes");

/** What a key did in the last 30 days; the days open on request. */
function Use({ k }: { k: InterfaceKey }) {
  if (!k.used.length) return <>{k.last_used_at ? `Last ${formatUtc(k.last_used_at)}` : "Never"}</>;
  const sum = (f: (d: InterfaceKey["used"][number]) => number) => k.used.reduce((n, d) => n + f(d), 0);
  const refused = sum((d) => d.refused);
  return (
    <details data-testid="key-use">
      <summary>
        {formatInt(sum((d) => d.asked))} requests in 30 days{refused ? `, ${formatInt(refused)} refused because it asked too often` : ""}
      </summary>
      <ul>
        {k.used.map((d) => (
          <li key={d.day}>
            {d.day}: {formatInt(d.asked)}
            {d.refused ? `, ${formatInt(d.refused)} refused` : ""}
          </li>
        ))}
      </ul>
    </details>
  );
}

const whole = (most: number) => (v: string) => (/^\d+$/.test(v.trim()) && Number(v) >= 1 && Number(v) <= most ? null : `A whole number from 1 to ${most}.`);

const asks = (r: InterfaceKeys): Ask[] => [
  { name: "name", label: "Which system gets the key?", max: 80, wide: true, check: (v) => (v.trim().length < 3 ? "Write at least 3 characters." : null) },
  { name: "brand", label: "For which brand?", kind: "select", options: [["*", "Every brand"], ...r.brands.map((b) => [b.brand_id, `Only ${b.name}`] as const)] },
  { name: "days", label: "Works for how many days?", kind: "number", check: whole(r.most.days) },
  { name: "per_minute", label: "Requests per minute", kind: "number", check: whole(r.most.per_minute) },
  ...ALL.map((m) => ({ name: m, label: MAY[m].ask, kind: "check", optional: true }) as const),
];

export function InterfaceKeysCard({ mode }: { mode: ApiMode }) {
  const r = useSandbox<InterfaceKeys>(mode, myPlanApi.keys);
  const [newer, setNewer] = useState<InterfaceKeys | null>(null);
  const [making, setMaking] = useState(false);
  const [made, setMade] = useState<string | null>(null);
  const [ending, setEnding] = useState<InterfaceKey | null>(null);
  const copy = useAction();
  if (r.state.status === "error") return <ActionError error={r.state.error} testId="keys-error" />;
  const d = newer ?? r.state.data;
  if (!d) return <LoadingState label="Reading which systems have a key…" rows={1} />;
  const working = d.items.filter((k) => k.state === "works").length;
  return (
    <Card
      title="Your other systems"
      note="Another program of yours can read what you choose, and it can ask for content if you allow it. It can approve, publish and change nothing, and it sees no texts, files, people or costs. A key ends when the person who made it is no longer an administrator."
      testId="keys"
      actions={
        d.on && working < d.most.keys ? (
          <button type="button" className="btn btn-sm" data-testid="key-make" onClick={() => setMaking(true)}>
            Make a key
          </button>
        ) : null
      }
    >
      {d.on ? null : (
        <div className="card-body">
          <Notice tone="info">
            <span data-testid="keys-off">The operator has not switched this on. No other system can read anything.</span>
          </Notice>
        </div>
      )}
      {made ? (
        <div className="card-body stack" data-testid="key-made">
          <Notice tone="warn">
            <strong>Copy the key now.</strong> It is shown only this once. Whoever has it can do what you chose for it.
          </Notice>
          <code data-testid="key-text" style={{ overflowWrap: "anywhere" }}>
            {made}
          </code>
          <p className="muted">
            Your system sends it as “Authorization: Bearer” with every request to an address under {d.address}; {d.address}/about says what the key may do.
          </p>
          <div className="btn-row">
            <button
              type="button"
              className="btn btn-sm"
              data-testid="key-copy"
              onClick={() =>
                void copy.run(async () => {
                  await navigator.clipboard.writeText(made);
                  return "Copied.";
                })
              }
            >
              Copy
            </button>
            <button type="button" className="btn btn-sm" data-testid="key-kept" onClick={() => setMade(null)}>
              I have kept it
            </button>
          </div>
          <ActionStatus a={copy} testId="key-copy" />
        </div>
      ) : null}
      <DataTable
        testId="keys-table"
        caption="Keys of your other systems"
        empty="No other system has a key."
        head={["System", "May", "State", "Works until", "Use", ""]}
        rows={d.items.map((k) => ({
          key: k.key_id,
          cells: [
            k.name,
            `${k.brand_id ? `Only ${k.brand_name ?? k.brand_id}` : "Every brand"}: ${k.may.map((m) => MAY[m].said).join(", ")}; ${k.per_minute} requests per minute`,
            STATE[k.state],
            k.ends_soon ? (
              <strong key="u" data-testid="key-ends-soon">
                {formatUtc(k.expires_at)}: ends soon, make a new one
              </strong>
            ) : (
              formatUtc(k.expires_at)
            ),
            <Use key="n" k={k} />,
            k.state === "works" ? (
              <button type="button" className="btn btn-sm btn-danger" data-testid="key-withdraw" onClick={() => setEnding(k)}>
                Withdraw<span className="sr-only"> the key of {k.name}</span>
              </button>
            ) : (
              "—"
            ),
          ],
        }))}
      />
      {making ? (
        <AskDialog
          title="Make a key for another system"
          confirmLabel="Make the key"
          testId="key-dialog"
          asks={asks(d)}
          initial={{ days: "90", per_minute: "60", pieces: "yes" }}
          check={(v) => (chosen(v).length ? null : "Choose at least one thing the key may do.")}
          onClose={() => setMaking(false)}
          onSubmit={async (v) => {
            const { key, ...rest } = await myPlanApi.makeKey({ name: v.name.trim(), brand_id: v.brand === "*" ? null : v.brand, days: Number(v.days), per_minute: Number(v.per_minute), may: chosen(v) });
            setNewer(rest);
            setMade(key);
          }}
        />
      ) : null}
      {ending ? (
        <AskDialog
          title={`Withdraw the key of ${ending.name}?`}
          confirmLabel="Withdraw the key"
          tone="danger"
          testId="key-end"
          asks={[]}
          onClose={() => setEnding(null)}
          onSubmit={async () => {
            setNewer(await myPlanApi.withdrawKey(ending.key_id));
            setMade(null);
          }}
        >
          <p>From the next request on this system reads nothing. A withdrawn key never works again; you can make a new one.</p>
        </AskDialog>
      ) : null}
    </Card>
  );
}

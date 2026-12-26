"use client";

import { useId } from "react";
import type { SpendingMissing } from "../../contracts/generated";
import { missingText } from "../../lib/spending-client";

/** What keeps a piece from being made for real, and who can give it. */
export function MissingList({ items, testId = "missing" }: { items: readonly SpendingMissing[]; testId?: string }) {
  return (
    <ul className="as-reasons" data-testid={testId}>
      {items.map((m, i) => (
        <li key={`${m.code}-${i}`} data-code={m.code}>
          {missingText(m)} <span className="small muted">Who can change it: {m.who}</span>
        </li>
      ))}
    </ul>
  );
}

/** On a development installation a code from the person's own terminal proves that a person is asking. */
export function CodeField({ command, name, value, onChange, testId }: { command: string; name?: string; value: string; onChange: (v: string) => void; testId: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>Your code</label>
      <input id={id} className="input" autoComplete="off" maxLength={40} value={value} aria-describedby={`${id}-h`} onChange={(e) => onChange(e.target.value)} data-testid={testId} />
      <span id={`${id}-h`} className="field-hint">
        Type this in your own terminal, in the folder of Brain Nexus: <code>{command} --name &quot;{name?.trim() || "First Last"}&quot;</code>. The code works for 12 hours.
      </span>
    </div>
  );
}

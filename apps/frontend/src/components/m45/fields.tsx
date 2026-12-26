"use client";

/** A labelled field that says at the field itself what is wrong, and the way a form refuses to be sent (Mission 45, T16). */
import { cloneElement, useState, type FormEvent, type ReactElement } from "react";

type Control = ReactElement<{ "aria-invalid"?: boolean; "aria-describedby"?: string }>;

export function Field({ label, hint, error, children, id }: { label: string; hint?: string; error?: string | null; children: Control; id: string }) {
  const by = [error ? `${id}-wrong` : "", hint ? `${id}-hint` : ""].filter(Boolean).join(" ");
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {cloneElement(children, { "aria-invalid": error ? true : undefined, "aria-describedby": by || undefined })}
      {error ? <span id={`${id}-wrong`} className="field-error" data-testid="field-error">{error}</span> : null}
      {hint ? <span id={`${id}-hint`} className="field-hint">{hint}</span> : null}
    </div>
  );
}

/**
 * The errors of a form appear when it is sent, not while somebody is still typing; from then on they follow every change.
 * The first wrong field gets the focus.
 */
export function useErrors<K extends string>(found: Partial<Record<K, string | null>>) {
  const [sent, setSent] = useState(false);
  const wrong = Object.values(found).some(Boolean);
  const submit = (e: FormEvent<HTMLFormElement>, go: () => void) => {
    e.preventDefault();
    const form = e.currentTarget;
    if (!wrong) {
      setSent(false);
      return go();
    }
    setSent(true);
    window.requestAnimationFrame(() => form.querySelector<HTMLElement>('[aria-invalid="true"], [data-invalid="true"]')?.focus());
  };
  return { shown: sent ? found : ({} as typeof found), wrong: sent && wrong, submit };
}

export function SaveRow({ can, busy, wrong = false, label = "Save and continue", testId = "step-save" }: { can: boolean; busy: boolean; wrong?: boolean; label?: string; testId?: string }) {
  if (!can) return null;
  return (
    <div className="btn-row" style={{ alignItems: "center" }}>
      <button type="submit" className="btn btn-primary" data-testid={testId} disabled={busy}>{busy ? "Saving…" : label}</button>
      {wrong ? <span className="small" role="alert" data-testid="step-wrong">Not saved yet. Look at the marked fields.</span> : null}
    </div>
  );
}

"use client";

/**
 * Mission 43 (operator-approved beyond RC4; sandbox, pre-T00): the "Result" choice of a submission form.
 *
 * "Standard" is the workflow's usual result; every other choice asks one agent for a more specific one (the request's
 * `variant`). The Central Brain page links here with `?variant=<name>`: the form that offers that name preselects it, a
 * name the form does not know is ignored, and the backend validates the request in any case.
 */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { humanize } from "../../lib/format";

export interface VariantChoice {
  value: string;
  set: (v: string) => void;
  /** true when the address of the page named this form's choice */
  linked: boolean;
}

/** The name asked for by the page address, or "". */
export function useLinkedVariant(options: readonly string[]): string {
  const asked = useSearchParams().get("variant") ?? "";
  return options.includes(asked) ? asked : "";
}

export function useVariant(options: readonly string[]): VariantChoice {
  const linked = useLinkedVariant(options);
  const [value, set] = useState(linked);
  return { value, set, linked: linked !== "" };
}

export function VariantField({ id, options, choice, testId, disabled }: { id: string; options: readonly string[]; choice: VariantChoice; testId: string; disabled?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const { linked } = choice;
  useEffect(() => {
    if (linked) box.current?.scrollIntoView({ block: "center" }); // the form can be far down the page
  }, [linked]);
  return (
    <div className="field" ref={box}>
      <label htmlFor={id}>Result</label>
      <select id={id} className="select" value={choice.value} disabled={disabled} onChange={(e) => choice.set(e.target.value)} data-testid={testId}>
        <option value="">Standard</option>
        {options.map((o) => (
          <option key={o} value={o}>
            {humanize(o)}
          </option>
        ))}
      </select>
    </div>
  );
}

/** Under a recorded run: which specific result was asked for, and where each agent's step can be read. */
export function VariantOutcome({ variant, executionId }: { variant: string | null | undefined; executionId: string }) {
  if (!variant) return null;
  return (
    <p className="small" data-testid="variant-outcome" data-variant={variant}>
      Result asked for: <strong>{humanize(variant)}</strong>. <Link href={`/intelligence/brain?${new URLSearchParams({ execution_id: executionId })}`}>See what each agent did</Link>
    </p>
  );
}

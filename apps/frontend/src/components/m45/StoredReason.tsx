"use client";

/**
 * Why a step stopped, as the record says it (Mission 45). A record can hold what a program answered ("HTTP 409 …
 * ILLEGAL_TRANSITION: …"): people read a sentence, and the platform team finds the stored text under "For technicians".
 */
import { useShellStatus } from "../shell/ShellStatus";
import { splitReason } from "../../lib/stored-reason";

export function StoredReason({ text, testId }: { text: string; testId?: string }) {
  const { said, technical } = splitReason(text);
  return (
    <>
      <span data-testid={testId}>{said}</span>
      {technical ? <ForTechnicians text={technical} /> : null}
    </>
  );
}

/** The stored text itself, folded, and only for the people of the platform. */
export function ForTechnicians({ text }: { text: string }) {
  if (useShellStatus().portal.data?.portal !== "super_admin") return null;
  return (
    <details className="small muted" data-technical data-testid="stored-reason-technical">
      <summary>For technicians</summary>
      <code style={{ overflowWrap: "anywhere" }}>{text}</code>
    </details>
  );
}

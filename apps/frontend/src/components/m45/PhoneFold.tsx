"use client";

/**
 * A part of a page below the part people come for (Mission 45). On a phone it is one line until somebody opens it; on a wider screen it
 * stands there as before, without that line. What somebody has touched stays open when the screen is turned.
 */
import { useState, type ReactNode } from "react";
import { useNarrow } from "../../lib/use-narrow";
import "./calendar.css";

export function PhoneFold({ title, testId, startOpen = false, children }: { title: string; testId: string; startOpen?: boolean; children: ReactNode }) {
  const narrow = useNarrow();
  const [open, setOpen] = useState(startOpen);
  return (
    <details className="phone-fold" data-testid={testId} open={!narrow || open} onToggle={(e) => narrow && e.target === e.currentTarget && setOpen(e.currentTarget.open)}>
      <summary hidden={!narrow}>{title}</summary>
      <div className="stack" onFocus={() => setOpen(true)}>{children}</div>
    </details>
  );
}

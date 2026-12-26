"use client";

/**
 * Mission 45 (RL06/RT04): when a page that follows by itself can no longer read, it says so above everything, and what
 * looks good on it loses its colour until it was read again. Old values never look like the present ones.
 */
import { useEffect } from "react";
import { useOldSince } from "../../lib/use-sandbox";
import { localText } from "../../lib/work-client";
import { Notice } from "../ui/primitives";
import "./old.css";

export function OldBanner() {
  const since = useOldSince();
  useEffect(() => {
    if (since) document.documentElement.dataset.old = "true";
    else delete document.documentElement.dataset.old;
  }, [since]);
  if (!since) return null;
  return (
    <div role="status" data-testid="old-banner" style={{ marginBottom: "0.75rem" }}>
      <Notice tone="warn" icon="clock">
        <strong>What you see is old.</strong> It was read {localText(new Date(since).toISOString())} and cannot be read again at the moment. The page keeps trying; do not decide anything from it before this notice is gone.
      </Notice>
    </div>
  );
}

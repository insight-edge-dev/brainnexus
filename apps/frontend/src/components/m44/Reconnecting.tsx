"use client";

/**
 * Mission 44 (beyond RC4): a view that follows by itself says when it no longer can. What is on screen is the last answer,
 * with its time; it keeps trying (slower each time, at once when the network is back) and goes on by itself.
 */
import { formatTimeUtc } from "../../lib/format";
import type { Lost } from "../../lib/use-sandbox";
import { Notice } from "../ui/primitives";

export function Reconnecting({ lost, onRetry }: { lost: Lost | null; onRetry: () => void }) {
  if (!lost) return null;
  return (
    <Notice tone="warn" icon="clock">
      <span data-testid="reconnecting" data-tries={lost.tries}>
        <strong>The connection was interrupted.</strong> You see the state from {formatTimeUtc(new Date(lost.since).toISOString())}. The work itself goes on, and this page tries again by itself.{" "}
        <button type="button" className="btn btn-sm" onClick={onRetry}>
          Try now
        </button>
      </span>
    </Notice>
  );
}

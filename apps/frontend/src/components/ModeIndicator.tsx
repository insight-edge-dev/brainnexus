import type { ApiMode } from "../lib/mode";

/** Explicit mode indicator. Connected Sandbox Mode is the default. */
export function ModeIndicator({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo") {
    return (
      <span
        className="pill warn"
        data-testid="offline-demo-indicator"
        role="status"
        title="Sample data only. The system is not connected."
      >
        <span className="dot warn" aria-hidden="true" />
        Offline Demo Mode<span className="sr-only"> — sample data only. The system is not connected.</span>
      </span>
    );
  }
  // The normal state needs no pill of its own (Mission 45): the top bar already says whether the services answer.
  return (
    <span className="sr-only" data-testid="mode-indicator" role="status">
      Connected. Test files are marked TEST FIXTURE.
    </span>
  );
}

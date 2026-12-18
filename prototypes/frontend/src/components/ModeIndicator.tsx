import type { ApiMode } from "../lib/mode";

/** Explicit mode indicator. Connected Sandbox Mode is the default. */
export function ModeIndicator({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo") {
    return (
      <span
        className="pill warn"
        data-testid="offline-demo-indicator"
        role="status"
        title="Local mock data only. The backend is not connected."
      >
        <span className="dot warn" aria-hidden="true" />
        Offline Demo Mode<span className="sr-only"> — local mock data only. The backend is not connected.</span>
      </span>
    );
  }
  return (
    <span
      className="pill accent"
      data-testid="mode-indicator"
      role="status"
      title="Local FastAPI backend (synthetic data, mock AI providers)"
    >
      <span className="dot ok" aria-hidden="true" />
      Connected Sandbox Mode<span className="sr-only"> — local FastAPI backend (synthetic data, mock AI providers)</span>
    </span>
  );
}

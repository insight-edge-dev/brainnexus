import type { ApiMode } from "../lib/mode";

/** Explicit mode indicator. Connected Sandbox Mode is the default. */
export function ModeIndicator({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo") {
    return (
      <p className="mode-indicator mode-offline" data-testid="offline-demo-indicator" role="status">
        <strong>Offline Demo Mode</strong> — local mock data only. The backend is not connected.
      </p>
    );
  }
  return (
    <p className="mode-indicator mode-connected" data-testid="mode-indicator" role="status">
      <strong>Connected Sandbox Mode</strong> — local FastAPI backend (synthetic data, mock AI providers).
    </p>
  );
}

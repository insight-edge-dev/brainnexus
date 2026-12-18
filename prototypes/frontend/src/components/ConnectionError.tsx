import type { SandboxErrorInfo } from "../lib/use-sandbox";

/** Visible connection error with a Retry action; used in Connected Sandbox Mode. */
export function ConnectionError({ error, onRetry }: { error: SandboxErrorInfo; onRetry: () => void }) {
  return (
    <section role="alert" data-testid="connection-error" className="connection-error">
      <h2>Connection error</h2>
      <p>
        The frontend cannot load data from the local sandbox backend. <strong>{error.message}</strong>
      </p>
      <p>
        Error code: <code>{error.error_code}</code>
        {error.correlation_id ? (
          <>
            {" "}· Correlation ID: <code data-testid="error-correlation-id">{error.correlation_id}</code>
          </>
        ) : null}
      </p>
      <p>No mock data is shown in Connected Sandbox Mode. Start the backend, then retry.</p>
      <button type="button" onClick={onRetry} data-testid="retry-button">
        Retry connection
      </button>
    </section>
  );
}

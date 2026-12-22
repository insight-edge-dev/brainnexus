import type { SandboxErrorInfo } from "../lib/use-sandbox";
import { Icon } from "./ui/Icon";

/**
 * Visible connection error with a Retry action; used in Connected Sandbox Mode.
 *
 * Mission 38 closure: an HTTP 403 is not a connection problem. The backend answered and refused this principal
 * (e.g. PLATFORM_ADMIN_REQUIRED), so it is shown as "not permitted" with the backend's code. There is no "start the
 * backend" hint and no Retry, because retrying cannot change an authorization decision. Nothing is shown in its place.
 */
export function ConnectionError({ error, onRetry }: { error: SandboxErrorInfo; onRetry: () => void }) {
  const code = (
    <p className="small">
      Error code: <code>{error.error_code}</code>
      {error.correlation_id ? (
        <>
          {" "}· Correlation ID: <code data-testid="error-correlation-id">{error.correlation_id}</code>
        </>
      ) : null}
    </p>
  );
  if (error.status === 403) {
    return (
      <section role="alert" data-testid="access-denied" data-state="FORBIDDEN" className="connection-error">
        <h2>
          <Icon name="lock" size={18} /> Not permitted
        </h2>
        <p>
          The backend refused this request for the current principal. <strong>{error.message}</strong>
        </p>
        {code}
        <p className="small">The backend decides access; no data is shown in its place. Sign in with a principal that holds the required role.</p>
      </section>
    );
  }
  return (
    <section role="alert" data-testid="connection-error" className="connection-error">
      <h2>
        <Icon name="alert" size={18} /> Connection error
      </h2>
      <p>
        The frontend cannot load data from the local sandbox backend. <strong>{error.message}</strong>
      </p>
      {code}
      <p className="small">No mock data is shown in Connected Sandbox Mode. Start the backend, then retry.</p>
      <div>
        <button type="button" className="btn btn-primary" onClick={onRetry} data-testid="retry-button">
          <Icon name="refresh" size={15} /> Retry connection
        </button>
      </div>
    </section>
  );
}

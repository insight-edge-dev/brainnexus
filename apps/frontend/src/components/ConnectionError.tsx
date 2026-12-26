import { usePathname } from "next/navigation";
import { missingScope } from "../lib/scope-required";
import type { SandboxErrorInfo } from "../lib/use-sandbox";
import { ScopeRequired } from "./ScopeRequired";
import { Icon } from "./ui/Icon";

/** Goes to the sign-in page and comes back to this page afterwards. */
function SignInButton() {
  const here = usePathname();
  return (
    <a className="btn btn-primary" data-testid="go-sign-in" href={`/sign-in?next=${encodeURIComponent(here)}`}>
      Sign in
    </a>
  );
}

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
  // Nobody is signed in (or the session ended): the way in, not a hint about the backend.
  if (error.status === 401) {
    return (
      <section role="alert" data-testid="signed-out" data-state="SIGNED_OUT" className="connection-error">
        <h2>
          <Icon name="lock" size={18} /> Please sign in
        </h2>
        <p>You are not signed in, or your session has ended.</p>
        <div>
          <SignInButton />
        </div>
      </section>
    );
  }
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
  // Mission 39 lane G: an HTTP 404 is not a connection problem either. The backend answered: the record does not exist
  // in this principal's scope (structured NOT_FOUND / *_NOT_FOUND), or the route itself is absent (plain HTTP_404).
  // Shown as "not found" with the code; no Retry (retrying cannot make it exist) and nothing shown in its place.
  if (error.status === 404) {
    const routeAbsent = error.error_code === "HTTP_404";
    return (
      <section role="alert" data-testid="not-found" data-state="NOT_FOUND" className="connection-error">
        <h2>
          <Icon name="search" size={18} /> Not found
        </h2>
        <p>
          {routeAbsent
            ? "The backend has no such resource or endpoint in this build."
            : "The backend reports that this record does not exist, or it is outside this principal's scope."}{" "}
          <strong>{error.message}</strong>
        </p>
        {code}
        <p className="small">Nothing is shown in its place. Check the link, or choose another organization or brand.</p>
      </section>
    );
  }
  // Mission 42: a tenant-wide principal (e.g. a Super Admin) without a client or brand in scope. Not a failure at all.
  const missing = missingScope(error);
  if (missing) return <ScopeRequired missing={missing} error={error} />;
  // Mission 42: any other 400/422 is an answer too: the backend is up and rejected this request. Its code is shown;
  // Retry stays (a re-read is harmless) but there is no "start the backend" hint.
  if (error.status === 422 || error.status === 400) {
    return (
      <section role="alert" data-testid="request-rejected" data-state="REJECTED" className="connection-error">
        <h2>
          <Icon name="alert" size={18} /> Request rejected
        </h2>
        <p>
          The backend answered and rejected this request as invalid. <strong>{error.message}</strong>
        </p>
        {code}
        <p className="small">Nothing is shown in its place. If it happens again, report the code above.</p>
        <div>
          <button type="button" className="btn" onClick={onRetry} data-testid="request-rejected-retry">
            <Icon name="refresh" size={15} /> Load again
          </button>
        </div>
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

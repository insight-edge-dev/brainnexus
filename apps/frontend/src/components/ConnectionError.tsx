import { usePathname } from "next/navigation";
import { missingScope } from "../lib/scope-required";
import type { SandboxErrorInfo } from "../lib/use-sandbox";
import { ScopeRequired } from "./ScopeRequired";
import { AppName } from "./shell/Look";
import { Icon } from "./ui/Icon";
import { SupportDetails } from "./ui/SupportDetails";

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
  const code = <SupportDetails error={error} />;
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
          <Icon name="lock" size={18} /> You cannot open this
        </h2>
        <p>
          Your account does not have the right for it. <strong>{error.message}</strong>
        </p>
        <p className="small">Ask an administrator of your organization if you need it.</p>
        {code}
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
            ? <>This version of <AppName /> does not have it.</>
            : "It does not exist, or it belongs to another organization or brand."}{" "}
          <strong>{error.message}</strong>
        </p>
        <p className="small">Check the link, or choose another organization or brand.</p>
        {code}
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
          <Icon name="alert" size={18} /> This could not be loaded
        </h2>
        <p>
          The server could not work with this request. <strong>{error.message}</strong>
        </p>
        <p className="small">If it happens again, give the details below to your administrator.</p>
        {code}
        <div>
          <button type="button" className="btn" onClick={onRetry} data-testid="request-rejected-retry">
            <Icon name="refresh" size={15} /> Load again
          </button>
        </div>
      </section>
    );
  }
  // The service answered, but with a failure or in a form this page does not know: nothing of it is shown, and it is no lost connection.
  const unreadable = error.error_code === "WIRE_CONTRACT";
  const answered = unreadable || (error.status >= 500 && !/^BACKEND_UN|TIMEOUT/.test(error.error_code));
  return (
    <section role="alert" data-testid="connection-error" data-state={unreadable ? "UNREADABLE" : answered ? "FAILED" : "NO_CONNECTION"} className="connection-error">
      <h2>
        <Icon name="alert" size={18} /> {unreadable ? "The answer cannot be shown" : answered ? "The service could not answer" : "No connection to the service"}
      </h2>
      <p>
        {unreadable
          ? "The service sent something in a form this page does not know, so nothing of it is shown. Your data is not changed."
          : <>{answered ? "Something went wrong there. Your data is not changed by looking at this page." : <><AppName /> cannot be reached at the moment.</>} <strong>{error.message}</strong></>}
      </p>
      <p className="small">{answered ? "Try again. If it stays, give the details below to your administrator." : "Wait a moment and try again. On a development computer: start the services first."}</p>
      <div>
        <button type="button" className="btn btn-primary" onClick={onRetry} data-testid="retry-button">
          <Icon name="refresh" size={15} /> Try again
        </button>
      </div>
      {unreadable ? <SupportDetails error={error} more={error.message} /> : code}
    </section>
  );
}

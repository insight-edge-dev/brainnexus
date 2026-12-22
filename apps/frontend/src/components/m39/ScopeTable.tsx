import type { scopeStatus } from "../../lib/publishing-client";
import { NOT_REPORTED } from "../../lib/reported";

/** Granted vs required OAuth scopes, exactly as the backend reported the grant (null = not reported). */
export function ScopeTable({ status, testId = "scope-table" }: { status: ReturnType<typeof scopeStatus>; testId?: string }) {
  return (
    <div className="stack" data-testid={testId} data-complete={status.complete === null ? "unknown" : String(status.complete)}>
      <div className="table-wrap">
        <table>
          <caption className="sr-only">Platform permissions: granted versus required</caption>
          <thead>
            <tr>
              <th scope="col">Permission (scope)</th>
              <th scope="col">Needed for</th>
              <th scope="col">Granted</th>
            </tr>
          </thead>
          <tbody>
            {status.rows.map((r) => (
              <tr key={r.scope} data-testid={`${testId}-row`} data-scope={r.short} data-granted={r.granted === null ? "unknown" : String(r.granted)}>
                <td>
                  <code>{r.short}</code>
                </td>
                <td className="small">{r.required ? "Publishing (required)" : r.short === "yt-analytics.readonly" ? "Analytics (optional)" : "Not requested by this console"}</td>
                <td>
                  {r.granted === null ? (
                    <span className="muted">{NOT_REPORTED}</span>
                  ) : r.granted ? (
                    <span className="badge badge-ok">granted</span>
                  ) : (
                    <span className={`badge ${r.required ? "badge-bad" : "badge-neutral"}`}>not granted</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {status.missingRequired.length ? (
        <p className="small" role="note" data-testid={`${testId}-missing`}>
          Missing required permission: {status.missingRequired.join(", ")}. Reconnect and allow it; the backend refuses publication without it (SCOPES_INSUFFICIENT).
        </p>
      ) : null}
    </div>
  );
}

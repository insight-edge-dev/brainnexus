/** The code of an answer, for the person who has to look into it; closed, because it says nothing to a reader (Mission 45). */
export function SupportDetails({ error, more }: { error: { error_code: string; correlation_id?: string | null }; more?: string }) {
  return (
    <details className="support small">
      <summary>Details for support</summary>
      <p>
        Code: <code>{error.error_code}</code>
        {error.correlation_id ? (
          <>
            {" "}· Reference: <code data-testid="error-correlation-id">{error.correlation_id}</code>
          </>
        ) : null}
        {more ? <><br />{more}</> : null}
      </p>
    </details>
  );
}

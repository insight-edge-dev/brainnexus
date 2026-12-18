import { SyntheticLabel } from "../../src/components/SyntheticLabel";
import { realProviderCallAllowed } from "../../src/lib/policy";
import { MOCK_USAGE, SAFETY } from "../../src/mock/data";

export default function SpendPage() {
  const allowed = realProviderCallAllowed(0);
  return (
    <>
      <h1>Spend</h1>
      <section aria-labelledby="cap-heading">
        <h2 id="cap-heading">Spend cap</h2>
        <p data-testid="spend-cap">
          Cap: <strong>{SAFETY.spend_cap} {SAFETY.spend_cap_currency}</strong> · Paid usage{" "}
          <strong>{SAFETY.paid_usage}</strong> → real provider calls:{" "}
          <strong data-testid="real-calls">{allowed ? "ALLOWED" : "ALL DENIED"}</strong>
        </p>
        <p>Zero-spend enforcement is a backend responsibility (ADR-0017, PROPOSED); this page only displays it.</p>
      </section>
      <section aria-labelledby="usage-heading">
        <h2 id="usage-heading">
          Provider usage (mock) <SyntheticLabel />
        </h2>
        <table>
          <caption>Mock provider usage — synthetic, not evidence</caption>
          <thead>
            <tr>
              <th scope="col">Provider</th>
              <th scope="col">Calls attempted</th>
              <th scope="col">Calls denied</th>
              <th scope="col">Real spend</th>
              <th scope="col">Source</th>
            </tr>
          </thead>
          <tbody>
            {MOCK_USAGE.map((u) => (
              <tr key={u.provider_label}>
                <th scope="row">{u.provider_label}</th>
                <td>{u.calls_attempted}</td>
                <td>{u.calls_denied}</td>
                <td>{u.real_spend}</td>
                <td><SyntheticLabel /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}

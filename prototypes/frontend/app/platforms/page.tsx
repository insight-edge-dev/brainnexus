import { SyntheticLabel } from "../../src/components/SyntheticLabel";
import { PLATFORM_ROWS, type PlatformState } from "../../src/mock/data";

const STATE_TEXT: Record<PlatformState, string> = {
  PLANNING_SCOPE_LIVE_OFF: "Planning scope / live OFF",
  OFF: "OFF",
  PENDING_OWNER_DECISION: "Pending owner decision",
};

export default function PlatformsPage() {
  return (
    <>
      <h1>Platforms</h1>
      <p>
        Approved planning scope: 7 WhatsApp + 3 YouTube channels. Every other platform is OFF. Live
        publishing is OFF for all rows. <SyntheticLabel />
      </p>
      <table data-testid="platform-table">
        <caption>Platform and channel status (synthetic placeholders)</caption>
        <thead>
          <tr>
            <th scope="col">Channel / platform</th>
            <th scope="col">Platform</th>
            <th scope="col">Status</th>
            <th scope="col">Live publishing</th>
          </tr>
        </thead>
        <tbody>
          {PLATFORM_ROWS.map((r) => (
            <tr key={r.id} data-testid="platform-row" data-platform={r.platform} data-state={r.state}>
              <th scope="row">{r.label}</th>
              <td>{r.platform}</td>
              <td>{STATE_TEXT[r.state]}</td>
              <td>
                <button type="button" disabled aria-label={`Enable live publishing for ${r.label} (disabled: live publishing OFF)`} data-testid="live-publish-control">
                  Enable live
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

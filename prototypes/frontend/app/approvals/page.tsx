import { SyntheticLabel } from "../../src/components/SyntheticLabel";
import { approvalDecision, configuredApprover } from "../../src/lib/policy";
import { APPROVAL_QUEUE } from "../../src/mock/data";

export const dynamic = "force-dynamic";

export default function ApprovalsPage() {
  const approver = configuredApprover();
  return (
    <>
      <h1>Approvals</h1>
      <p data-testid="approver-status">
        Named human approver: <strong>{approver ?? "not configured (PENDING)"}</strong>. AI review never
        replaces the required independent human review.
      </p>
      <table>
        <caption>
          Approval queue <SyntheticLabel />
        </caption>
        <thead>
          <tr>
            <th scope="col">Item</th>
            <th scope="col">Channel</th>
            <th scope="col">Classification</th>
            <th scope="col">Requested (UTC)</th>
            <th scope="col">Action</th>
          </tr>
        </thead>
        <tbody>
          {APPROVAL_QUEUE.map((item) => {
            const d = approvalDecision(item, approver);
            const reasonId = `reason-${item.approval_id}`;
            return (
              <tr key={item.approval_id} data-testid="approval-row" data-kind={item.kind}>
                <th scope="row">
                  {item.title} <SyntheticLabel />
                </th>
                <td>{item.channel_label}</td>
                <td>
                  {item.kind === "regulated" && <span className="badge badge-regulated">REGULATED</span>}
                  {item.kind === "signal" && (
                    <>
                      <span className="badge badge-regulated">REGULATED</span>{" "}
                      <span className="badge badge-hold" data-testid="hold-badge">HOLD</span>
                    </>
                  )}
                  {item.kind === "content" && "Standard"}
                </td>
                <td><time dateTime={item.requested_at}>{item.requested_at}</time></td>
                <td>
                  <button
                    type="button"
                    disabled={!d.approvable}
                    aria-describedby={d.approvable ? undefined : reasonId}
                    aria-label={`Approve ${item.title}`}
                    data-testid="approve-button"
                  >
                    Approve
                  </button>
                  {!d.approvable && (
                    <span id={reasonId} className="reason">{d.reason}</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </>
  );
}

"use client";

/** /platform/commercial/applications: people who want to become a client; only an approval creates anything (Mission 45, T41). */
import Link from "next/link";
import { useState } from "react";
import type { SignupItem, SignupQueue } from "../../../contracts/generated";
import { commercialApi } from "../../../lib/commercial-client";
import { formatUtc, platformLabel } from "../../../lib/format";
import type { ApiMode } from "../../../lib/mode";
import { invitationLink } from "../../../lib/sign-in-link";
import { Notice } from "../../ui/primitives";
import { AskDialog, Card, CommercialPage, DataTable, PERSON, REASON } from "./kit";

const words = (x: string[] | null | undefined) => (x?.length ? x.join(", ") : "none named");

export function ApplicationsView({ mode }: { mode: ApiMode }) {
  const [asking, setAsking] = useState<{ i: SignupItem; approve: boolean } | null>(null);
  return (
    <CommercialPage<SignupQueue>
      mode={mode}
      eyebrow="Commercial"
      title="Applications"
      subtitle="An application creates nothing. Only your approval creates the client, its first brand and one invitation."
      load={commercialApi.applications}
      loadingLabel="Reading the applications…"
    >
      {(r, put) => {
        const waiting = r.items.filter((i) => i.state === "waiting");
        const done = r.items.filter((i) => i.state !== "waiting");
        const inv = r.invitation;
        return (
          <>
            <Notice tone={r.open ? "ok" : "info"}>
              <span data-testid="signup-open" data-open={r.open ? "yes" : "no"}>
                {r.open ? "The public form is open." : "The public form is closed: nobody can apply. The operator opens it with a setting of the server."}
              </span>
            </Notice>
            {inv ? (
              <div className="mt-2" data-testid="signup-invitation">
                <Notice tone="ok">
                  <strong>The client was created.</strong>{" "}
                  {inv.token ? (
                    <>
                      Send this link to {inv.email}. It is shown only once and works until {formatUtc(inv.expires_at)}:
                      <br />
                      <code style={{ overflowWrap: "anywhere" }}>{invitationLink(window.location.origin, { client: inv.client_id, token: inv.token })}</code>
                    </>
                  ) : (
                    "Its invitation was made before. Make a new one on the page of the client when the link is lost."
                  )}
                </Notice>
                <p className="small mt-2" data-testid="signup-next">
                  Next: allow this client its subject under <Link href="/platform/taxonomy/authorizations">Subject Areas per Client</Link>. Until then its first piece is held.
                </p>
              </div>
            ) : null}
            {waiting.length ? null : (
              <Card title="Waiting" testId="signup-none">
                <p className="card-body muted">No application waits.</p>
              </Card>
            )}
            {waiting.map((i) => (
              <Card
                key={i.request_id}
                title={i.company}
                testId="signup-item"
                note={`Applied on ${formatUtc(i.created_at)}`}
                actions={
                  <>
                    <button type="button" className="btn btn-sm btn-primary" data-testid="signup-approve" onClick={() => setAsking({ i, approve: true })}>
                      Approve
                    </button>
                    <button type="button" className="btn btn-sm" data-testid="signup-refuse" onClick={() => setAsking({ i, approve: false })}>
                      Refuse
                    </button>
                  </>
                }
              >
                <div className="card-body">
                  <dl className="kv">
                    <dt>Person</dt>
                    <dd>
                      {i.contact_name}, {i.contact_email}
                    </dd>
                    <dt>Website</dt>
                    <dd>{i.website ?? "not named"}</dd>
                    <dt>Brand</dt>
                    <dd>{i.brand_name}</dd>
                    <dt>About it</dt>
                    <dd>{i.answers.about}</dd>
                    <dt>Platforms</dt>
                    <dd>{i.answers.platforms?.length ? i.answers.platforms.map(platformLabel).join(", ") : "none named"}</dd>
                    <dt>Words to use</dt>
                    <dd>{words(i.answers.words_to_use)}</dd>
                    <dt>Words to avoid</dt>
                    <dd>{words(i.answers.words_to_avoid)}</dd>
                    <dt>Proof that the accounts are theirs</dt>
                    <dd>{i.answers.proof}</dd>
                    <dt>Plan</dt>
                    <dd>{i.plan_id ?? "none named"}</dd>
                  </dl>
                </div>
              </Card>
            ))}
            {done.length ? (
              <Card title="Decided">
                <DataTable
                  testId="signup-decided"
                  caption="Decided applications"
                  head={["Company", "Applied", "Decision", "By", "Reason"]}
                  rows={done.map((i) => ({ key: i.request_id, cells: [i.company, formatUtc(i.created_at), i.state === "approved" ? `Approved, client ${i.client_id}` : "Refused, personal data erased", i.person_name ?? "—", i.decision_reason ?? "—"] }))}
                />
              </Card>
            ) : null}
            {asking ? (
              <AskDialog
                title={asking.approve ? `Approve ${asking.i.company}?` : `Refuse ${asking.i.company}?`}
                confirmLabel={asking.approve ? "Approve and create the client" : "Refuse"}
                tone={asking.approve ? "primary" : "danger"}
                testId="signup-dialog"
                onClose={() => setAsking(null)}
                initial={{ client_id: asking.i.suggested_client_id ?? "" }}
                asks={[
                  ...(asking.approve
                    ? [
                        { name: "client_id", label: "Short name of the client", wide: true, max: 63, hint: "Small letters, digits and hyphens. It cannot be changed later.", check: (v: string) => (/^[a-z0-9][a-z0-9_-]{1,62}$/.test(v.trim()) ? null : "Small letters, digits and hyphens only.") },
                        { name: "proved", label: "I checked who owns the accounts, and the proof is good", kind: "check" as const },
                      ]
                    : []),
                  PERSON,
                  REASON,
                ]}
                onSubmit={async (v) => put(await commercialApi.decideApplication(asking.i.request_id, { approve: asking.approve, client_id: asking.approve ? v.client_id.trim() : null, accounts_proved: v.proved === "yes", person_name: v.person_name.trim(), reason: v.reason.trim() }))}
              >
                {asking.approve ? null : <p>The applicant can read the reason. The name and the address of the person are erased at once.</p>}
              </AskDialog>
            ) : null}
          </>
        );
      }}
    </CommercialPage>
  );
}

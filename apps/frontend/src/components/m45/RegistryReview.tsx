"use client";

/** The second person's decision about one registry entry, in place: approve or reject, or why this account cannot. */
import type { RegistryEntryView } from "../../contracts/generated";
import { registriesApi, reviewBlock, type RegistryName } from "../../lib/registries-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { useClientRead } from "../ClientReadGate";
import { newKey, useActor } from "../forms/shared";
import { ActionStatus, RoleNote, useAction } from "../m37/common";

export type Waiting = Pick<RegistryEntryView, "entry_id" | "author_id">;

export function RegistryReview({ registry, brandId, entry, roles, onDone, testId }: { registry: RegistryName; brandId: string; entry: Waiting; roles: string[] | null; onDone: () => void; testId: string }) {
  const act = useAction();
  const actor = useActor("connected-sandbox");
  const reading = useClientRead();
  const own = reviewBlock({ ...entry, action: "RECORD", review: null, synthetic: false } as unknown as RegistryEntryView, actor);
  const block = own ?? roleBlock(roles, ROLE_REQUIREMENTS.registryReviewer);
  const decide = (decision: "approve" | "reject") =>
    void act
      .run(async () => {
        await registriesApi.review(registry, entry.entry_id, { decision, brand_id: brandId, note: null }, newKey());
      })
      .then((ok) => ok && onDone());
  if (reading) return <span className="small muted">Waits for another person of the client.</span>;
  return (
    <div className="stack" style={{ gap: 6 }}>
      <div className="btn-row">
        <button type="button" className="btn btn-sm btn-primary" disabled={act.busy || block !== null} onClick={() => decide("approve")} data-testid={`${testId}-approve`}>Approve</button>
        <button type="button" className="btn btn-sm" disabled={act.busy || block !== null} onClick={() => decide("reject")} data-testid={`${testId}-reject`}>Reject</button>
      </div>
      <RoleNote reason={block} testId={`${testId}-review-note`} />
      <ActionStatus a={act} testId={`${testId}-review`} />
    </div>
  );
}

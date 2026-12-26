"use client";

/**
 * Mission 45: put a piece away, bring it back, and take back its planned time. The backend says who may do it and why not;
 * every success is shown only after the backend stored it. The archive deletes nothing.
 */
import { useState } from "react";
import type { ContentItemDetail } from "../../contracts/generated";
import { contentApi } from "../../lib/content-client";
import { formatUtc } from "../../lib/format";
import { intentKey } from "../../lib/multiclient-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { ActionStatus, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Notice } from "../ui/primitives";

type Open = "archive" | "restore" | "unschedule";

export function PieceKeeping({ d, tenant, latest, onDone }: { d: ContentItemDetail; tenant: string | null; latest: boolean; onDone: () => void }) {
  const a = useAction();
  const [open, setOpen] = useState<Open | null>(null);
  const [key, setKey] = useState("");
  const { archive, restore, cancel_schedule: planned, expected_version } = d.actions;
  if (!archive || !restore) return null;
  const start = (o: Open) => {
    a.reset();
    setKey(intentKey(`content-${o}`));
    setOpen(o);
  };
  const close = () => setOpen(null);
  const finish = (msg: string) => {
    setOpen(null);
    onDone();
    return msg;
  };
  const failed = (id: string) => (a.error ? <ActionStatus a={{ done: null, error: a.error }} testId={id} /> : null);
  const offer = (id: Open, label: string, state: { allowed: boolean; reason: string | null }) => (
    <div data-testid={`content-action-${id}`} data-allowed={state.allowed}>
      <button type="button" className="btn" style={{ width: "100%" }} disabled={!state.allowed || a.busy || !latest} onClick={() => start(id)} data-testid={`content-action-${id}-button`}>{label}</button>
      {!state.allowed ? <RoleNote reason={state.reason} testId={`content-action-${id}-reason`} /> : null}
    </div>
  );
  return (
    <>
      {planned?.intent_id && (planned.allowed || d.schedule?.state === "PREPARED") ? offer("unschedule", "Cancel the planned time", planned) : null}
      {d.archived ? (
        <Notice tone="info">
          <span data-testid="content-archived">In the archive since {formatUtc(d.archived_at ?? null)}, put there by {d.archived_by ?? "not reported"}{d.archive_reason ? `: ${d.archive_reason}` : ""}.</span>
        </Notice>
      ) : null}
      {d.archived ? offer("restore", "Bring back from the archive", restore) : offer("archive", "Put into the archive", archive)}
      {!open ? <ActionStatus a={a} testId="content-keeping" /> : null}
      {open === "archive" ? (
        <ReasonDialog
          title="Put this piece into the archive" confirmLabel="Put into the archive" busy={a.busy} reasonLabel="Why (kept with the piece)" onCancel={close} testId="content-archive-dialog"
          onConfirm={(reason) => void a.run(async () => {
            await contentApi.archive(d.content_id, tenant, { expected_version, reason }, key);
            return finish("The piece is in the archive. You find it under Archived.");
          })}
        >
          <p className="small">It leaves the lists. Nothing is deleted: its files, approval and history stay, and you can bring it back. New work on it brings it back by itself.</p>
          {failed("content-archive")}
        </ReasonDialog>
      ) : null}
      {open === "restore" ? (
        <ConfirmDialog
          title="Bring this piece back" confirmLabel="Bring back" busy={a.busy} onCancel={close} testId="content-restore-dialog"
          onConfirm={() => void a.run(async () => {
            await contentApi.restore(d.content_id, tenant, { expected_version, reason: null }, key);
            return finish("The piece is in the lists again.");
          })}
        >
          <p className="small">It appears in the lists again, as it was.</p>
          {failed("content-restore")}
        </ConfirmDialog>
      ) : null}
      {open === "unschedule" && planned?.intent_id ? (
        <ReasonDialog
          title="Cancel the planned time" confirmLabel="Cancel the planned time" tone="danger" busy={a.busy} reasonLabel="Why (kept with the plan)" onCancel={close} testId="content-unschedule-dialog"
          onConfirm={(reason) => void a.run(async () => {
            await sandboxApi.cancelSchedule(planned.intent_id as string, { reason }, key);
            return finish("The planned time is cancelled. The approval stays.");
          })}
        >
          <p className="small">The piece keeps its approval and its files. It is only no longer planned{d.schedule?.scheduled_at ? ` for ${formatUtc(d.schedule.scheduled_at)}` : ""}.</p>
          {failed("content-unschedule")}
        </ReasonDialog>
      ) : null}
    </>
  );
}

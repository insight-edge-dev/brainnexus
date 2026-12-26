"use client";

import { useEffect, useRef, type ReactNode } from "react";

/** Accessible confirmation dialog built on the native <dialog> element (focus trap + Esc). */
export function ConfirmDialog({
  title,
  children,
  confirmLabel,
  confirmTone = "primary",
  busy,
  confirmDisabled = false,
  onConfirm,
  onCancel,
  testId = "confirm-dialog",
}: {
  title: string;
  children: ReactNode;
  confirmLabel: string;
  confirmTone?: "primary" | "success" | "danger";
  busy?: boolean;
  /** something is still missing in the dialog (Mission 45) */
  confirmDisabled?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  testId?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal();
    return () => {
      if (d?.open) d.close();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      className="modal"
      aria-labelledby={`${testId}-title`}
      data-testid={testId}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) onCancel();
      }}
    >
      <form
        method="dialog"
        onSubmit={(e) => {
          e.preventDefault();
          if (!busy && !confirmDisabled) onConfirm();
        }}
      >
        <div className="modal-head">
          <h2 id={`${testId}-title`}>{title}</h2>
        </div>
        <div className="modal-body">{children}</div>
        <div className="modal-foot">
          <button type="button" className="btn" onClick={onCancel} disabled={busy} data-testid="confirm-cancel">
            Cancel
          </button>
          <button type="submit" className={`btn btn-${confirmTone}`} disabled={busy || confirmDisabled} data-testid="confirm-submit">
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </form>
    </dialog>
  );
}

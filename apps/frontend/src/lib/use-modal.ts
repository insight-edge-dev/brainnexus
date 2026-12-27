"use client";

import { useEffect, useState, type RefObject } from "react";

/**
 * Opens a dialog over the page while its component exists. The browser forgets where the person stood when an open dialog is
 * taken out of the page, so the focus is put back here: on what opened it, or on the page when that is gone (Mission 45).
 */
export function useModal(ref: RefObject<HTMLDialogElement | null>): void {
  // read while the first picture is made: a field of the dialog may take the focus before any effect runs
  const [from] = useState(() => (typeof document === "undefined" ? null : document.activeElement));
  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal();
    return () => {
      if (d?.open) d.close();
      const now = document.activeElement;
      if (now && now !== document.body && !d?.contains(now)) return; // something else was given the focus on purpose
      const back = from instanceof HTMLElement && from !== document.body && from.isConnected ? from : document.getElementById("main");
      back?.focus({ preventScroll: true });
    };
  }, [ref, from]);
}

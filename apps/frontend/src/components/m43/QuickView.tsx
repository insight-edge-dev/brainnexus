"use client";

/** Mission 43: one content item without leaving the page: its lifecycle, its files in place, and the actions this person
 * may take. The same parts as the item's own page; the backend decides every action again. */
import Link from "next/link";
import { useCallback, useEffect, useRef } from "react";
import type { ContentItemDetail } from "../../contracts/generated";
import { contentApi, contentHref } from "../../lib/content-client";
import { useSandbox } from "../../lib/use-sandbox";
import { SectionGate } from "../m41/common";
import { ActionsCard, PreviewPanel } from "../m41/ContentDetailView";
import { LifecycleStrip } from "./Lifecycle";

const stay = () => undefined;

export function QuickView({ contentId, title, tenant, onClose }: { contentId: string; title: string; tenant: string | null; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal();
    return () => {
      if (d?.open) d.close();
    };
  }, []);
  const load = useCallback(() => contentApi.get(contentId, tenant), [contentId, tenant]);
  const item = useSandbox<ContentItemDetail>("connected-sandbox", load);
  return (
    <dialog
      ref={ref}
      className="modal quick-view"
      aria-labelledby="quick-view-h"
      data-testid="quick-view"
      onCancel={(e) => {
        if (e.target !== ref.current) return;
        e.preventDefault();
        onClose();
      }}
    >
      <div className="lightbox-bar">
        <h2 id="quick-view-h" style={{ margin: 0 }}>
          {title}
        </h2>
        <span className="btn-row">
          <Link className="btn btn-sm" href={contentHref(contentId, tenant)} data-testid="quick-view-open">
            Open the full page
          </Link>
          <button type="button" className="btn btn-sm" onClick={onClose} data-testid="quick-view-close">
            Close
          </button>
        </span>
      </div>
      <div className="card-body stack">
        <LifecycleStrip itemId={contentId} tenant={tenant} onChange={item.refresh} />
        <SectionGate state={item.state} retry={item.retry} what="Content item" testId="quick-view-state" rows={2}>
          {(d) => (
            <div className="grid grid-main">
              <PreviewPanel key={`${d.content_id}:${d.selected_version}`} d={d} tenant={tenant} />
              <ActionsCard d={d} tenant={tenant} onDone={item.refresh} onVersion={stay} />
            </div>
          )}
        </SectionGate>
      </div>
    </dialog>
  );
}

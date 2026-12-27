import { useEffect, useRef } from "react";

/** Mission 45: the open page hears that something changed and reads its list again at once, instead of at the next turn of `usePoll`.
 *  The stream names only a kind and a brand; what the person may see is decided when the page reads. Without a stream (switched off,
 *  too many pages, no network) the page stays as current as before. A hidden page holds no connection. */
export type LiveKind = "runs" | "content" | "approvals" | "publications";
type Hearer = (kind: LiveKind) => void;

const hearers = new Set<Hearer>();
let source: EventSource | null = null;
let refused = false; // the server ended it for good: not asked again until the page is opened again

function stop() {
  source?.close();
  source = null;
}

function start() {
  if (source || refused || !hearers.size || document.visibilityState !== "visible" || typeof EventSource === "undefined") return;
  const s = new EventSource("/api/sandbox/live");
  source = s;
  s.addEventListener("changed", (e) => {
    const { kind } = JSON.parse((e as MessageEvent<string>).data) as { kind: LiveKind };
    hearers.forEach((h) => h(kind));
  });
  s.addEventListener("closed", () => {
    refused = true;
    stop();
  });
  s.addEventListener("error", () => {
    if (s.readyState !== EventSource.CLOSED) return; // the browser connects again by itself
    refused = true;
    if (source === s) source = null;
  });
}

const onVisible = () => (document.visibilityState === "visible" ? start() : stop());

/** Calls `refresh` once, shortly after one or more changes of these kinds. Only for a person of one client (`on`). */
export function useLive(refresh: () => void, kinds: readonly LiveKind[], on: boolean) {
  const now = useRef(refresh);
  useEffect(() => {
    now.current = refresh;
  }, [refresh]);
  const wanted = kinds.join(",");
  useEffect(() => {
    if (!on) return;
    let t: number | undefined;
    const hear: Hearer = (kind) => {
      if (!wanted.split(",").includes(kind)) return;
      window.clearTimeout(t);
      t = window.setTimeout(() => now.current(), 400);
    };
    if (!hearers.size) {
      refused = false;
      document.addEventListener("visibilitychange", onVisible);
    }
    hearers.add(hear);
    start();
    return () => {
      window.clearTimeout(t);
      hearers.delete(hear);
      if (hearers.size) return;
      document.removeEventListener("visibilitychange", onVisible);
      stop();
    };
  }, [wanted, on]);
}

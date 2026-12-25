/**
 * Mission 44 (beyond RC4): undo and redo for the workflow editor. Pure. Quick changes of the same thing (typing in one
 * field, nudging one step with the arrow keys) count as one change.
 */
export interface History<T> {
  past: readonly T[];
  future: readonly T[];
  /** What changed last and when; the same tag within MERGE_MS joins the change before it. */
  tag: string | null;
  at: number;
}
export const MERGE_MS = 1200;
const KEEP = 100;
export const emptyHistory = <T>(): History<T> => ({ past: [], future: [], tag: null, at: 0 });

/** `before` is the value that was on the screen when the change was made. */
export function record<T>(h: History<T>, before: T, tag: string | null, now: number): History<T> {
  if (tag !== null && tag === h.tag && now - h.at < MERGE_MS && h.past.length) return { ...h, future: [], at: now };
  return { past: [...h.past, before].slice(-KEEP), future: [], tag, at: now };
}
export function undo<T>(h: History<T>, now: T): { h: History<T>; value: T } | null {
  if (!h.past.length) return null;
  return { value: h.past[h.past.length - 1], h: { past: h.past.slice(0, -1), future: [now, ...h.future], tag: null, at: 0 } };
}
export function redo<T>(h: History<T>, now: T): { h: History<T>; value: T } | null {
  if (!h.future.length) return null;
  return { value: h.future[0], h: { past: [...h.past, now], future: h.future.slice(1), tag: null, at: 0 } };
}

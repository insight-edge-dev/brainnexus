"use client";

/** Before a piece is started: how many credits of the client's plan it holds, and how many are free (Mission 45, T35). */
import { useCallback } from "react";
import Link from "next/link";
import type { MyPlan } from "../../../contracts/generated";
import { creditsOrUnknown, myPlanApi } from "../../../lib/commercial-client";
import { creditsText } from "../../../lib/credits";
import { portalKind } from "../../../lib/portal";
import { useSandbox } from "../../../lib/use-sandbox";
import { useShellStatus } from "../../shell/ShellStatus";
import { Notice } from "../../ui/primitives";

export function PieceCredits({ pipeline }: { pipeline: string }) {
  const { mode, portal } = useShellStatus();
  const kind = portalKind(portal.status === "ok" ? portal.data : null);
  const load = useCallback((): Promise<MyPlan | null> => (kind === "client" ? myPlanApi.plan() : Promise.resolve(null)), [kind]);
  const r = useSandbox<MyPlan | null>(mode, load);
  if (mode === "offline-demo" || kind !== "client" || r.state.status === "loading") return null;
  if (!r.state.data) return r.state.status === "error" ? <p className="small muted" data-testid="piece-credits">How many credits this piece uses could not be read. The start itself checks it.</p> : null;
  const { subscription: s, credits: w } = r.state.data;
  if (!s) return null; // without a subscription no credits are counted
  const plan = <Link href="/plan">Plan and credits</Link>;
  if (!s.works) return <Notice tone="bad"><span data-testid="piece-credits">Your plan does not allow new work now. See {plan}.</span></Notice>;
  if (s.pipelines && !s.pipelines.includes(pipeline)) return <Notice tone="warn"><span data-testid="piece-credits">This kind of content is not part of your plan. See {plan}.</span></Notice>;
  const need = s.charges[pipeline] ?? null;
  const free = w.exists ? w.available_microcredits : 0;
  const short = need !== null && free !== null && free < need;
  const known = w.exists && free === null ? "the start checks whether enough are free" : `${creditsOrUnknown(free)} are free`; // free ones are not shown to a person of chosen brands
  const words = need === null ? "The credits for this kind of piece are not known; the start is refused until they are." : `This piece holds ${creditsText(need)} until it is finished; ${known}. A piece that fails or is rejected gives them back.`;
  return short || need === null ? <Notice tone="warn"><span data-testid="piece-credits">{short ? `Not enough credits: this piece needs ${creditsText(need)}, ${creditsOrUnknown(free)} are free.` : words} See {plan}.</span></Notice> : <p className="small muted" data-testid="piece-credits">{words}</p>;
}

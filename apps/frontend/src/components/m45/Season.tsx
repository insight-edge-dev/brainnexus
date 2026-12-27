"use client";

/** The season of a subject beside its name (Mission 45, criterion 12). It is entered and confirmed on the page of the brand's subjects. */
import { useCallback } from "react";
import type { ApiMode } from "../../lib/mode";
import { asked, inSeason, readSeasons, seasonWord, type Season as S } from "../../lib/seasons";
import { useSandbox } from "../../lib/use-sandbox";
import { useClientRead } from "../ClientReadGate";

export type Seasons = { of: Map<string, S>; failed: boolean };

/** Asks for the subjects shown; the page never waits for it. */
export function useSeasons(mode: ApiMode, brand: string | null | undefined, subjects: readonly string[], tenantId?: string | null): Seasons {
  const read = useClientRead();
  const tenant = tenantId ?? read?.tenant_id ?? null;
  const key = JSON.stringify([...new Set(subjects)].sort());
  const load = useCallback(() => {
    const all = JSON.parse(key) as string[];
    return brand && all.length ? readSeasons(brand, all, tenant) : Promise.resolve(new Map<string, S>());
  }, [brand, key, tenant]);
  const { state } = useSandbox<Map<string, S>>(mode, load);
  return { of: state.data ?? new Map(), failed: state.status === "error" };
}

/** In a list: a few words. With `day`, a piece planned outside the season of its subject says so. */
export function SeasonMark({ seasons, subject, day, long }: { seasons: Seasons; subject: string; day?: string; long?: boolean }) {
  const s = seasons.of.get(asked(subject));
  if (!s) return long && seasons.failed ? <span className="small muted" data-testid="season" data-state="unread">The season of this subject could not be read.</span> : null;
  const out = day ? inSeason(s, day) === false : s.in_season === false;
  const tone = s.state === "not_known" ? "badge-neutral" : out ? "badge-warn" : "badge-ok";
  return (
    <span data-testid="season" data-state={s.state} data-out={out || undefined}>
      <span className={`badge ${tone}`} title={long ? undefined : s.text}>{seasonWord(s)}</span>
      {out ? <span className="small"> {day ? "Planned outside the season" : "Not in season now"}</span> : null}
      {long ? (
        <span className="small muted" style={{ display: "block" }}>
          {s.text}{s.basis ? ` Confirmed by a person${s.basis === "figures" ? ", from recorded figures" : ""}.` : ""}
        </span>
      ) : null}
    </span>
  );
}

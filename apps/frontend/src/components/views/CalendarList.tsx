"use client";

/** The content calendar as a list by day (Mission 45): the same stored entries as the week and the month. */
import type { CalendarEntryOut, ChannelConfigItem } from "../../contracts/generated";
import { dayName } from "../../lib/calendar-days";
import type { Zone } from "../../lib/calendar-view";
import { humanize, platformLabel } from "../../lib/format";
import { withKind } from "../../lib/property-kind";
import { MediaBadge } from "../m44/MediaBadge";
import { LifecycleBadge } from "../m44/LifecycleBadge";
import { ProgressBadge } from "../m44/ProgressBadge";
import { Icon } from "../ui/Icon";
import { StatusBadge } from "../ui/primitives";
import { SeasonMark, type Seasons } from "../m45/Season";

export type Placed = { entry: CalendarEntryOut; day: string; time: string };

/** Two warnings that are read from the stored times. */
export function EntryWarnings({ e }: { e: CalendarEntryOut }) {
  const near = e.conflicts?.length ?? 0;
  return (
    <>
      {near ? <span className="badge badge-warn" data-testid="entry-conflict" title="On this channel another entry is nearer than the smallest gap">{near === 1 ? "Too close to another" : `Too close to ${near} others`}</span> : null}
      {e.time_passed ? <span className="badge badge-warn" data-testid="entry-late">Time has passed</span> : null}
    </>
  );
}

export function CalendarList({ rows, zone, config, labels, selected, onSelect, seasons }: { rows: Placed[]; zone: Zone; config: ChannelConfigItem[]; labels: Record<string, string>; selected: string | null; onSelect: (id: string) => void; seasons?: Seasons }) {
  const days = [...new Set(rows.map((r) => r.day))].sort();
  const channel = (id: string) => config.find((c) => c.channel_id === id)?.label ?? id;
  return (
    <div className="card-body stack" data-testid="calendar-list">
      {days.map((d) => (
        <section key={d} aria-label={dayName(d)}>
          <h3 style={{ marginTop: 0 }}>{dayName(d)}</h3>
          <ul className="list" style={{ margin: 0, padding: 0 }}>
            {rows
              .filter((r) => r.day === d)
              .sort((a, b) => a.time.localeCompare(b.time))
              .map(({ entry: e, time }) => (
                <li key={e.entry_id} className="list-row" style={{ flexWrap: "wrap" }}>
                  <button type="button" className={`btn btn-sm ${selected === e.entry_id ? "btn-primary" : "btn-ghost"}`} style={{ flex: "1 1 16rem", minWidth: 0, textAlign: "left", whiteSpace: "normal", justifyContent: "flex-start", overflowWrap: "anywhere" }} onClick={() => onSelect(e.entry_id)} data-testid="calendar-entry" data-status={e.status}>
                    <Icon name={e.platform === "youtube" ? "youtube" : "whatsapp"} size={14} />
                    <span>
                      <span className="mono">{time}</span> {e.topic}
                      <span className="cell-sub" style={{ display: "block" }}>
                        {platformLabel(e.platform)} · {channel(e.channel_id)} · {humanize(e.format)}
                        {e.property_name ? ` · for ${withKind(e.property_name, e.property_kind)}` : ""}
                        {zone === "channel" ? ` · ${e.timezone}` : ""}
                      </span>
                    </span>
                  </button>
                  <span className="row" style={{ flexWrap: "wrap" }}>
                    {e.stopped ? <LifecycleBadge status={e.stopped.status} label={e.stopped.label} /> : <StatusBadge value={e.status} label={labels[e.status] ?? humanize(e.status)} />}
                    {e.media_status ? <MediaBadge of={e} /> : null}
                    <ProgressBadge p={e.publication_progress} />
                    <EntryWarnings e={e} />
                    {seasons ? <SeasonMark seasons={seasons} subject={e.topic} day={e.planned_date} /> : null}
                  </span>
                </li>
              ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

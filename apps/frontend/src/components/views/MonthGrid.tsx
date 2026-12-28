"use client";

/** The content calendar of one month (Mission 45). On a narrow screen only the days with something in them are listed. */
import { dayName, monthDays, monthName } from "../../lib/calendar-days";
import { humanize } from "../../lib/format";
import { Icon } from "../ui/Icon";
import type { Placed } from "./CalendarList";

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

export function MonthGrid({ day, today, rows, selected, onSelect }: {
  day: string;
  today: string;
  rows: Placed[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const days = monthDays(day);
  const of = (d: string) => rows.filter((r) => r.day === d).sort((a, b) => a.time.localeCompare(b.time));
  return (
    <div className="month" data-testid="calendar-month">
      <div className="month-head" aria-hidden="true">
        {WEEKDAYS.map((w) => (
          <span key={w}>{w.slice(0, 3)}</span>
        ))}
      </div>
      <ol className="month-days" aria-label={monthName(day)}>
        {days.map((d) => {
          const list = of(d);
          return (
            <li key={d} data-testid="calendar-day" data-day={d} data-empty={list.length === 0 || undefined} data-outside={d.slice(0, 7) !== day.slice(0, 7) || undefined} data-today={d === today || undefined}>
              <span className="month-day">
                <span aria-hidden="true">{Number(d.slice(8))}</span>
                <span className="month-day-long">{dayName(d)}</span>
              </span>
              {list.map(({ entry: e, time }) => (
                <button key={e.entry_id} type="button" className="month-entry" aria-pressed={selected === e.entry_id} onClick={() => onSelect(e.entry_id)} data-testid="calendar-entry" data-status={e.status} title={`${e.topic} · ${e.stopped?.label ?? humanize(e.status)}${e.publication_progress ? ` · ${e.publication_progress.label}` : ""}`}>
                  <Icon name={e.platform === "youtube" ? "youtube" : "whatsapp"} size={12} /> <span className="small">{time}</span> {e.conflicts?.length || e.time_passed ? <Icon name="alert" size={12} /> : null} {e.topic}
                  <span className="sr-only"> ({e.stopped?.label ?? humanize(e.status)}{e.conflicts?.length ? ", too close to another entry" : ""}{e.time_passed ? ", its time has passed" : ""})</span>
                </button>
              ))}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

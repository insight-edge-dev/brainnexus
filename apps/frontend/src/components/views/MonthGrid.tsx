"use client";

/** The content calendar of one month (Mission 45). On a narrow screen only the days with something in them are listed. */
import type { CalendarEntryOut } from "../../contracts/generated";
import { dayName, monthDays, monthName } from "../../lib/calendar-days";
import { humanize } from "../../lib/format";
import { Icon } from "../ui/Icon";

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

export function MonthGrid({ day, today, entries, selected, onSelect }: {
  day: string;
  today: string;
  entries: CalendarEntryOut[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const days = monthDays(day);
  const of = (d: string) => entries.filter((e) => e.planned_date === d).sort((a, b) => a.slot_local.localeCompare(b.slot_local));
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
              {list.map((e) => (
                <button key={e.entry_id} type="button" className="month-entry" aria-pressed={selected === e.entry_id} onClick={() => onSelect(e.entry_id)} data-testid="calendar-entry" data-status={e.status} title={`${e.topic} · ${humanize(e.status)}`}>
                  <Icon name={e.platform === "youtube" ? "youtube" : "whatsapp"} size={12} /> <span className="small">{e.slot_local}</span> {e.topic}
                  <span className="sr-only"> ({humanize(e.status)})</span>
                </button>
              ))}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

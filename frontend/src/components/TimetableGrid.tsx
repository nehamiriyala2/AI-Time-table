import clsx from "clsx";
import { DAY_NAMES } from "../lib/solver";
import type { GridCell, ScheduleGridData } from "../lib/types";

interface Props {
  grid: ScheduleGridData;
  days: number[];
  /** "class": the cell's second line is the teacher; "teacher": it is the section. */
  kind: "class" | "teacher";
  compact?: boolean;
  /** Editing (class view of a draft only). Absent = read-only. */
  edit?: { selectedId: number | null; onLesson: (c: GridCell, day: number, period: number) => void; onEmpty: (day: number, period: number) => void };
}

export function TimetableGrid({ grid, days, kind, compact, edit }: Props) {
  const pad = compact ? "px-1.5 py-1" : "px-2.5 py-2";
  return (
    <div className="overflow-x-auto rounded-xl border border-line">
      <table className="w-full min-w-[640px] border-collapse text-left text-sm" aria-label={`Timetable for ${grid.owner_name}`}>
        <thead>
          <tr className="bg-brand-50 text-brand-800">
            <th scope="col" className={clsx("w-28 text-xs font-semibold", pad)}>Period</th>
            {days.map((d) => <th key={d} scope="col" className={clsx("text-xs font-semibold", pad)}>{DAY_NAMES[d]}</th>)}
          </tr>
        </thead>
        <tbody>
          {grid.rows.map((row) => (
            <tr key={row.period} className="border-t border-line">
              <th scope="row" className={clsx("whitespace-nowrap align-middle text-xs font-semibold text-ink", pad)}>
                {row.label}{row.start && row.end && <span className="block font-normal text-muted">{row.start}–{row.end}</span>}
              </th>
              {row.kind !== "TEACHING" ? (
                <td colSpan={days.length} className={clsx("bg-surface text-center text-xs font-medium uppercase tracking-wide text-muted", pad)}>{row.kind === "BREAK" ? "Break" : "Lunch"}</td>
              ) : days.map((d) => {
                const c = row.cells[String(d)];
                if (!c) {
                  return <td key={d} className={clsx("text-xs text-muted/70", pad)}>
                    {edit ? <button type="button" onClick={() => edit.onEmpty(d, row.period)} aria-label={`Empty slot ${DAY_NAMES[d]} ${row.label}`}
                      className="w-full rounded-md border border-dashed border-line px-2 py-2 text-xs hover:border-brand-400 hover:bg-brand-50">Free</button> : "Free"}</td>;
                }
                const second = kind === "class" ? c.teacher : c.section;
                const body = (<><span className="block font-semibold text-ink">{c.subject}</span><span className="block text-xs text-muted">{second}</span>
                  {c.is_double && <span className="mt-0.5 inline-block rounded bg-brand-100 px-1 text-[10px] font-semibold text-brand-800">Double</span>}</>);
                const selected = edit?.selectedId === c.entry_id;
                return (
                  <td key={d} className={clsx("align-top", pad, selected && "bg-amber-50 ring-2 ring-inset ring-amber-400")}>
                    {edit && !c.is_double ? (
                      <button type="button" className="w-full text-left" aria-pressed={selected} aria-label={`${c.subject} ${DAY_NAMES[d]} ${row.label}`} onClick={() => edit.onLesson(c, d, row.period)}>{body}</button>
                    ) : <div title={edit && c.is_double ? "Double periods are one session and cannot be moved" : undefined}>{body}</div>}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

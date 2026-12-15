import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { PageSpinner, ErrorState, InlineAlert } from "../components/ui/States";
import { useToast } from "../components/ui/Toast";
import { api } from "../lib/api";
import { getErrorMessage } from "../lib/errors";
import type { PeriodKind, ScheduleStructure } from "../lib/types";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;

export function PeriodSettings() {
  const q = useQuery({ queryKey: ["structure"], queryFn: api.structure });
  if (q.isPending) return <PageSpinner />;
  if (q.isError) return <><PageHeader title="Periods & school week" /><ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the school schedule" /></>;
  return (
    <>
      <PageHeader title="Periods & school week" subtitle="Working days, period timings, breaks and lunch. No lessons are ever scheduled in a break or lunch slot." />
      {!q.data.configured && <div className="mb-4"><InlineAlert tone="info">Nothing is configured yet. Choose the working days and define the day&apos;s periods below; no defaults are assumed.</InlineAlert></div>}
      <div className="space-y-6"><DaysCard data={q.data} /><PeriodsCard data={q.data} /></div>
    </>
  );
}

function useAfterSave() {
  const qc = useQueryClient();
  return () => { for (const k of ["structure", "requirements-overview", "section-requirements", "availability", "dashboard"]) qc.invalidateQueries({ queryKey: [k] }); };
}

function DaysCard({ data }: { data: ScheduleStructure }) {
  const toast = useToast();
  const after = useAfterSave();
  const [days, setDays] = useState<number[]>(data.working_days);
  const [single, setSingle] = useState(data.single_teacher_per_section_subject);
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => api.saveSettings({ working_days: days, single_teacher_per_section_subject: single }),
    onSuccess: () => { after(); toast.success("Working days saved"); }, onError: (e) => setError(getErrorMessage(e)),
  });
  return (
    <Card className="p-4">
      <h2 className="text-sm font-semibold text-ink">Working days</h2>
      <fieldset className="mt-3 flex flex-wrap gap-2"><legend className="sr-only">Working days</legend>
        {DAYS.map((n, i) => (
          <label key={n} className="flex cursor-pointer items-center gap-2 rounded-lg border border-line px-3 py-1.5 text-sm hover:border-brand-300">
            <input type="checkbox" className="accent-brand-600" checked={days.includes(i)} onChange={(e) => setDays((d) => (e.target.checked ? [...d, i].sort() : d.filter((x) => x !== i)))} />{n}</label>))}
      </fieldset>
      <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" className="accent-brand-600" checked={single} onChange={(e) => setSingle(e.target.checked)} />
        One teacher per subject in each section (a subject is not shared between teachers within a section)</label>
      {error && <div className="mt-3"><InlineAlert>{error}</InlineAlert></div>}
      <div className="mt-4 flex justify-end"><Button loading={save.isPending} disabled={days.length === 0} onClick={() => { setError(null); save.mutate(); }}>Save working days</Button></div>
    </Card>
  );
}

interface SlotRow { kind: PeriodKind; label: string; start: string; end: string }

function PeriodsCard({ data }: { data: ScheduleStructure }) {
  const toast = useToast();
  const after = useAfterSave();
  const [rows, setRows] = useState<SlotRow[]>(data.periods.map((p) => ({ kind: p.kind, label: p.label, start: p.start_time ?? "", end: p.end_time ?? "" })));
  const [error, setError] = useState<string | null>(null);
  const set = (i: number, patch: Partial<SlotRow>) => setRows((r) => r.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const errors = rows.map((r, i) => {
    if ((r.start === "") !== (r.end === "")) return "Give both a start and an end time, or neither.";
    if (r.start && (!TIME.test(r.start) || !TIME.test(r.end))) return "Use 24-hour HH:MM times.";
    if (r.start && r.start >= r.end) return "The end time must be after the start.";
    const prev = rows.slice(0, i).reverse().find((x) => x.end);
    if (r.start && prev && r.start < prev.end) return "Overlaps the previous period.";
    return null;
  });
  const teaching = rows.filter((r) => r.kind === "TEACHING").length;
  const invalid = rows.length === 0 || teaching === 0 || errors.some(Boolean);
  const save = useMutation({
    mutationFn: () => api.savePeriods(rows.map((r, i) => ({ number: i + 1, kind: r.kind, label: r.label, start_time: r.start || null, end_time: r.end || null }))),
    onSuccess: () => { after(); toast.success("Periods saved"); }, onError: (e) => setError(getErrorMessage(e)),
  });
  return (
    <Card className="p-4">
      <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-sm font-semibold text-ink">Daily periods</h2>
        <div className="flex gap-2"><Badge tone="green">{teaching} teaching periods/day</Badge>{data.configured && <Badge tone="gray">{data.weekly_capacity} per section per week</Badge>}</div></div>
      <div className="mt-3 overflow-x-auto"><table className="w-full text-sm" aria-label="Daily periods">
        <thead><tr className="text-left text-xs text-muted"><th className="w-10 py-1">#</th><th>Type</th><th>Label</th><th>Start</th><th>End</th><th><span className="sr-only">Remove</span></th></tr></thead>
        <tbody>{rows.map((r, i) => (
          <tr key={i} className="align-top"><td className="py-1.5 font-medium">{i + 1}</td>
            <td className="pr-2"><select aria-label={`Period ${i + 1} type`} value={r.kind} onChange={(e) => set(i, { kind: e.target.value as PeriodKind })} className="h-9 rounded-lg border border-line bg-white px-2">
              <option value="TEACHING">Teaching</option><option value="BREAK">Break</option><option value="LUNCH">Lunch</option></select></td>
            <td className="pr-2"><input aria-label={`Period ${i + 1} label`} value={r.label} maxLength={40} onChange={(e) => set(i, { label: e.target.value })} className="h-9 w-36 rounded-lg border border-line px-2" /></td>
            <td className="pr-2"><input aria-label={`Period ${i + 1} start`} placeholder="09:00" value={r.start} onChange={(e) => set(i, { start: e.target.value })} className="h-9 w-24 rounded-lg border border-line px-2" /></td>
            <td className="pr-2"><input aria-label={`Period ${i + 1} end`} placeholder="09:45" value={r.end} onChange={(e) => set(i, { end: e.target.value })} className="h-9 w-24 rounded-lg border border-line px-2" />
              {errors[i] && <p role="alert" className="mt-0.5 text-xs text-red-700">{errors[i]}</p>}</td>
            <td>{i === rows.length - 1 && rows.length > 1 && <button type="button" aria-label="Remove last period" onClick={() => setRows((x) => x.slice(0, -1))} className="rounded-lg p-2 text-muted hover:bg-red-50 hover:text-red-700"><Trash2 className="size-4" /></button>}</td></tr>))}</tbody>
      </table></div>
      <div className="mt-3"><Button variant="secondary" size="sm" onClick={() => setRows((x) => [...x, { kind: "TEACHING", label: "", start: "", end: "" }])}><Plus className="size-4" aria-hidden />Add period</Button></div>
      {teaching === 0 && <p role="alert" className="mt-2 text-sm font-medium text-red-700">At least one period must be a teaching period.</p>}
      {error && <div className="mt-3"><InlineAlert>{error}</InlineAlert></div>}
      <p className="mt-3 text-xs text-muted">Once a timetable exists, period numbers and types are locked so saved timetables stay correct; labels and times can still change.</p>
      <div className="mt-4 flex justify-end"><Button loading={save.isPending} disabled={invalid} onClick={() => { setError(null); save.mutate(); }}>Save periods</Button></div>
    </Card>
  );
}

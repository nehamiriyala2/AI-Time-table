import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { useEffect, useMemo, useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { SelectField, TextField } from "../components/ui/Field";
import { EmptyState, ErrorState, InlineAlert, PageSpinner } from "../components/ui/States";
import { useToast } from "../components/ui/Toast";
import { api } from "../lib/api";
import { getErrorMessage } from "../lib/errors";
import type { Availability } from "../lib/types";

const key = (d: number, p: number) => `${d}:${p}`;

export function TeacherAvailability() {
  const teachers = useQuery({ queryKey: ["teachers", { active: true }], queryFn: () => api.teachers({ active: true }) });
  const [teacherId, setTeacherId] = useState<number | null>(null);
  useEffect(() => { if (teacherId === null && teachers.data?.length) setTeacherId(teachers.data[0].id); }, [teachers.data, teacherId]);
  const avail = useQuery({ queryKey: ["availability", teacherId], queryFn: () => api.availability(teacherId!), enabled: teacherId !== null });

  if (teachers.isPending) return <PageSpinner />;
  if (teachers.isError) return <><PageHeader title="Teacher availability" /><ErrorState error={teachers.error} onRetry={() => teachers.refetch()} title="Could not load teachers" /></>;
  return (
    <>
      <PageHeader title="Teacher availability" subtitle="Mark the periods a teacher cannot teach and set their workload limits. Unavailable periods are never scheduled." />
      {teachers.data.length === 0 ? <Card><EmptyState title="No active teachers" description="Add teachers first." /></Card> : (
        <Card className="p-4">
          <div className="mb-4 w-64"><SelectField label="Teacher" value={teacherId ?? ""} onChange={(e) => setTeacherId(Number(e.target.value))}>
            {teachers.data.map((t) => <option key={t.id} value={t.id}>{t.name} · {t.primary_subject_name}</option>)}</SelectField></div>
          {avail.isPending ? <PageSpinner /> : avail.isError ? <ErrorState error={avail.error} onRetry={() => avail.refetch()} title="Could not load availability" />
            : <AvailabilityEditor key={`${avail.data.teacher_id}-${avail.dataUpdatedAt}`} data={avail.data} />}
        </Card>)}
    </>
  );
}

function AvailabilityEditor({ data }: { data: Availability }) {
  const toast = useToast();
  const qc = useQueryClient();
  const initial = useMemo(() => {
    const s = new Set<string>();
    for (const d of data.days) for (const [p, ok] of Object.entries(d.available)) if (!ok) s.add(key(d.day, Number(p)));
    return s;
  }, [data]);
  const [blocked, setBlocked] = useState<Set<string>>(initial);
  const [limits, setLimits] = useState({ daily: String(data.limits.max_daily_periods), weekly: String(data.limits.max_weekly_periods),
    consecutive: data.limits.max_consecutive_periods === null ? "" : String(data.limits.max_consecutive_periods) });
  const [error, setError] = useState<string | null>(null);

  const toggle = (d: number, p: number) => setBlocked((b) => { const n = new Set(b); const k = key(d, p); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const setDay = (d: number, block: boolean) => setBlocked((b) => { const n = new Set(b); for (const p of data.periods) { if (block) n.add(key(d, p.number)); else n.delete(key(d, p.number)); } return n; });

  const num = (v: string) => (v.trim() === "" ? NaN : Number(v));
  const daily = num(limits.daily), weekly = num(limits.weekly), cons = limits.consecutive.trim() === "" ? null : Number(limits.consecutive);
  const limitError = !Number.isInteger(daily) || daily < 0 ? "Daily limit must be a whole number." : !Number.isInteger(weekly) || weekly < 0 ? "Weekly limit must be a whole number."
    : daily > weekly ? "The daily limit cannot be higher than the weekly limit." : cons !== null && (!Number.isInteger(cons) || cons < 1) ? "Consecutive limit must be 1 or more, or blank for no limit." : null;
  const dirty = blocked.size !== initial.size || [...blocked].some((k) => !initial.has(k)) || String(data.limits.max_daily_periods) !== limits.daily
    || String(data.limits.max_weekly_periods) !== limits.weekly || (data.limits.max_consecutive_periods === null ? "" : String(data.limits.max_consecutive_periods)) !== limits.consecutive;

  const save = useMutation({
    mutationFn: () => api.saveAvailability(data.teacher_id, {
      unavailable: [...blocked].map((k) => { const [d, p] = k.split(":").map(Number); return { day: d, period: p }; }),
      limits: { max_daily_periods: daily, max_weekly_periods: weekly, max_consecutive_periods: cons },
    }),
    onSuccess: () => { for (const k of ["availability", "workload", "teachers"]) qc.invalidateQueries({ queryKey: [k] }); toast.success(`Saved availability for ${data.teacher_name}`); },
    onError: (e) => setError(getErrorMessage(e)),
  });

  if (!data.configured) return <InlineAlert tone="info">{data.issues[0]?.message ?? "Configure working days and periods first."}</InlineAlert>;
  const availableNow = data.days.length * data.periods.length - blocked.size;
  return (
    <div className="space-y-5">
      {error && <InlineAlert>{error}</InlineAlert>}
      <div className="overflow-x-auto">
        <table className="w-full border-separate border-spacing-1 text-sm" aria-label={`Availability grid for ${data.teacher_name}`}>
          <thead><tr><th className="w-28 text-left text-xs font-semibold text-muted">Day</th>
            {data.periods.map((p) => <th key={p.number} scope="col" className="text-xs font-semibold text-muted">P{p.number}{p.start_time && <span className="block font-normal">{p.start_time}</span>}</th>)}
            <th className="w-32 text-xs font-semibold text-muted">Whole day</th></tr></thead>
          <tbody>{data.days.map((d) => {
            const allBlocked = data.periods.every((p) => blocked.has(key(d.day, p.number)));
            return (
              <tr key={d.day}><th scope="row" className="text-left font-medium text-ink">{d.name}</th>
                {data.periods.map((p) => { const off = blocked.has(key(d.day, p.number)); return (
                  <td key={p.number}><button type="button" aria-pressed={!off} aria-label={`${d.name} period ${p.number}: ${off ? "unavailable" : "available"}`}
                    onClick={() => toggle(d.day, p.number)}
                    className={clsx("h-9 w-full rounded-md border text-xs font-medium transition-colors", off ? "border-red-200 bg-red-50 text-red-700 hover:bg-red-100" : "border-brand-200 bg-brand-50 text-brand-700 hover:bg-brand-100")}>
                    {off ? "Off" : "Free"}</button></td>); })}
                <td><Button variant="ghost" size="sm" onClick={() => setDay(d.day, !allBlocked)}>{allBlocked ? "Make available" : "Block day"}</Button></td></tr>);
          })}</tbody>
        </table>
      </div>
      <p className="text-xs text-muted">Click a cell to switch it between available (green) and unavailable (red).</p>

      <div className="grid gap-4 sm:grid-cols-3">
        <TextField label="Max periods per day" inputMode="numeric" value={limits.daily} onChange={(e) => setLimits({ ...limits, daily: e.target.value })} />
        <TextField label="Max periods per week" inputMode="numeric" value={limits.weekly} onChange={(e) => setLimits({ ...limits, weekly: e.target.value })} />
        <TextField label="Max consecutive periods" inputMode="numeric" hint="Blank = no limit" value={limits.consecutive} onChange={(e) => setLimits({ ...limits, consecutive: e.target.value })} />
      </div>
      {limitError && <p role="alert" className="text-sm font-medium text-red-700">{limitError}</p>}

      <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
        <Badge tone="blue">{availableNow} available periods/week</Badge>
        <Badge tone="gray">Assigned sections need {data.required_weekly_periods}/week</Badge>
      </div>
      {data.issues.length > 0 && <ul className="space-y-2" aria-label="Availability warnings">{data.issues.map((i) => (
        <li key={i.code}><InlineAlert tone={i.level === "error" ? "error" : "info"}>{i.message}</InlineAlert></li>))}</ul>}
      <div className="flex justify-end gap-2 border-t border-line pt-4">
        <Button variant="secondary" disabled={!dirty || save.isPending} onClick={() => { setBlocked(new Set(initial)); setError(null); }}>Reset</Button>
        <Button loading={save.isPending} disabled={!dirty || !!limitError} onClick={() => { setError(null); save.mutate(); }}>Save availability</Button>
      </div>
    </div>
  );
}

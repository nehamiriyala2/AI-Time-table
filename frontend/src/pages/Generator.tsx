import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Sparkles, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { CheckField, SelectField } from "../components/ui/Field";
import { EmptyState, ErrorState, InlineAlert, PageSpinner } from "../components/ui/States";
import { Table, Td, Th, Tr } from "../components/ui/Table";
import { api } from "../lib/api";
import { getErrorMessage } from "../lib/errors";
import { solverLabel } from "../lib/solver";
import type { GenerateResult, GenerationScope, Preflight, PreflightTeacher, Subject } from "../lib/types";
import { StatusBadge } from "./timetableStatus";

const LIMITS = [15, 30, 60, 120];

export function Generator() {
  const qc = useQueryClient();
  const base = useQuery({ queryKey: ["preflight"], queryFn: () => api.preflight() });
  const subjects = useQuery({ queryKey: ["subjects", "active"], queryFn: () => api.subjects({ active: true }) });
  const [mode, setMode] = useState<"school" | "class">("school");
  const [grade, setGrade] = useState<number | null>(null);
  const [picked, setPicked] = useState<Set<number> | null>(null); // null = every subject
  const [pickedTeachers, setPickedTeachers] = useState<Set<number> | null>(null); // null = every assigned teacher
  const [limit, setLimit] = useState(30);
  const [result, setResult] = useState<GenerateResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const started = useRef(0);

  const grades = [...new Set((base.data?.sections ?? []).map((s) => s.grade))].sort((a, b) => a - b);
  const chosenGrade = grade ?? grades[0] ?? null;
  const scope: GenerationScope | undefined = mode === "class" && chosenGrade !== null
    ? { section_ids: (base.data?.sections ?? []).filter((s) => s.grade === chosenGrade).map((s) => s.section_id),
        ...(picked ? { subject_ids: [...picked] } : {}), ...(pickedTeachers ? { teacher_ids: [...pickedTeachers] } : {}) }
    : undefined;
  const scoped = useQuery({ queryKey: ["preflight", scope], queryFn: () => api.preflight(scope), enabled: !!scope });
  const pre = scope ? scoped : base;

  const gen = useMutation({
    mutationFn: () => { started.current = Date.now(); setElapsed(0); return api.generate({ time_limit_seconds: limit, num_workers: 8, ...(scope ?? {}) }); },
    onSuccess: (r) => { setResult(r); setError(null); },
    onError: (e) => { setResult(null); setError(getErrorMessage(e)); },
    onSettled: () => { for (const k of ["preflight", "timetables", "history", "overview", "dashboard"]) qc.invalidateQueries({ queryKey: [k] }); },
  });
  // A real stopwatch, not a progress bar: the backend reports no intermediate progress while the solver runs.
  useEffect(() => {
    if (!gen.isPending) return;
    const id = setInterval(() => setElapsed(Math.floor((Date.now() - started.current) / 1000)), 500);
    return () => clearInterval(id);
  }, [gen.isPending]);

  if (base.isPending) return <PageSpinner label="Checking the school setup…" />;
  if (base.isError) return <><PageHeader title="Create AI timetable" /><ErrorState error={base.error} onRetry={() => base.refetch()} title="Could not check the school setup" /></>;
  if (pre.isPending) return <PageSpinner label="Checking the selected class…" />;
  if (pre.isError) return <><PageHeader title="Create AI timetable" /><ErrorState error={pre.error} onRetry={() => pre.refetch()} title="Could not check the school setup" /></>;
  const p = pre.data;
  const errors = p.issues.filter((i) => i.level === "error");
  const warnings = p.issues.filter((i) => i.level === "warning");

  return (
    <>
      <PageHeader title="Create AI timetable" subtitle="Choose a class (or the whole school) and its subjects, review the setup, then generate. The result is saved as a new draft; any approved timetable stays in place."
        actions={<Button onClick={() => gen.mutate()} loading={gen.isPending} disabled={!p.can_generate || gen.isPending}><Sparkles className="size-4" aria-hidden />Generate AI Timetable</Button>} />

      <ScopePicker mode={mode} setMode={setMode} grades={grades} grade={chosenGrade} setGrade={(g) => { setGrade(g); }} subjects={subjects.data ?? []} sections={base.data?.sections ?? []} teachers={base.data?.teachers ?? []}
        picked={picked} setPicked={setPicked} pickedTeachers={pickedTeachers} setPickedTeachers={setPickedTeachers} baseline={base.data?.baseline ?? null} disabled={gen.isPending} />

      {gen.isPending && (
        <div className="mb-4" role="status" aria-live="polite"><InlineAlert tone="info">
          The solver is running ({elapsed}s elapsed, up to {limit}s allowed). The server does not report intermediate progress, so none is shown. Please keep this page open.</InlineAlert></div>)}
      {error && <div className="mb-4"><InlineAlert>{error}</InlineAlert></div>}
      {result && <ResultCard result={result} />}

      <Card className="mb-6 p-5">
        <h2 className="text-sm font-semibold">Readiness check</h2>
        {errors.length === 0
          ? <p className="mt-2 flex items-center gap-2 text-sm text-brand-700"><CheckCircle2 className="size-4" aria-hidden />No blocking problems found. Generation is allowed.</p>
          : <p className="mt-2 flex items-center gap-2 text-sm font-medium text-red-700"><XCircle className="size-4" aria-hidden />Generation is blocked until {errors.length === 1 ? "this problem is" : `these ${errors.length} problems are`} fixed.</p>}
        {errors.length > 0 && <ul className="mt-3 space-y-2" aria-label="Blocking problems">{errors.map((i, n) => <li key={n}><InlineAlert>{i.message}</InlineAlert></li>)}</ul>}
        {warnings.length > 0 && (<><h3 className="mt-4 text-xs font-semibold uppercase tracking-wide text-muted">Warnings (do not block)</h3>
          <ul className="mt-2 space-y-2" aria-label="Warnings">{warnings.map((i, n) => <li key={n} className="flex items-start gap-2 text-sm text-amber-900"><AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />{i.message}</li>)}</ul></>)}
        <p className="mt-4 text-xs text-muted">These checks catch impossible set-ups early. Passing them does not guarantee a timetable exists; the solver decides, and the independent validator checks the result.</p>
        {errors.length > 0 && <div className="mt-3 flex flex-wrap gap-2 text-sm">
          <Link className="font-semibold text-brand-700 underline" to="/assignments">Teacher assignments</Link><Link className="font-semibold text-brand-700 underline" to="/availability">Availability</Link>
          <Link className="font-semibold text-brand-700 underline" to="/requirements">Weekly requirements</Link><Link className="font-semibold text-brand-700 underline" to="/periods">Periods</Link></div>}
      </Card>

      {p.configured && <Summary p={p} limit={limit} setLimit={setLimit} disabled={gen.isPending} />}
    </>
  );
}

function ScopePicker({ mode, setMode, grades, grade, setGrade, subjects, sections, teachers, picked, setPicked, pickedTeachers, setPickedTeachers, baseline, disabled }: {
  mode: "school" | "class"; setMode: (m: "school" | "class") => void; grades: number[]; grade: number | null; setGrade: (g: number) => void;
  subjects: Subject[]; sections: Preflight["sections"]; teachers: PreflightTeacher[]; picked: Set<number> | null; setPicked: (s: Set<number> | null) => void;
  pickedTeachers: Set<number> | null; setPickedTeachers: (s: Set<number> | null) => void; baseline: Preflight["baseline"] | null; disabled: boolean;
}) {
  // teachers who are assigned (Teacher assignments) to at least one section of the chosen class, by subject
  const gradeSections = new Set(sections.filter((s) => s.grade === grade).map((s) => s.section_name));
  const forSubject = (id: number) => teachers.filter((t) => t.subject_id === id && t.sections.some((n) => gradeSections.has(n)));
  const allTeachers = teachers.filter((t) => t.sections.some((n) => gradeSections.has(n)));
  const toggleTeacher = (id: number) => {
    const next = new Set(pickedTeachers ?? allTeachers.map((t) => t.teacher_id));
    if (next.has(id)) next.delete(id); else next.add(id);
    setPickedTeachers(next.size === allTeachers.length ? null : next);
  };
  const all = picked === null;
  const toggle = (id: number) => {
    const next = new Set(picked ?? subjects.map((s) => s.id));
    if (next.has(id)) next.delete(id); else next.add(id);
    setPicked(next.size === subjects.length ? null : next);
  };
  return (
    <Card className="mb-6 p-5" aria-label="What to generate">
      <h2 className="text-sm font-semibold">What do you want to generate?</h2>
      <div className="mt-3 flex flex-wrap gap-4 text-sm" role="radiogroup" aria-label="Scope">
        <label className="flex items-center gap-2"><input type="radio" name="scope" checked={mode === "school"} disabled={disabled} onChange={() => setMode("school")} className="accent-brand-600" />Whole school (all classes)</label>
        <label className="flex items-center gap-2"><input type="radio" name="scope" checked={mode === "class"} disabled={disabled || grades.length === 0} onChange={() => setMode("class")} className="accent-brand-600" />One class (all its sections)</label>
      </div>
      {mode === "class" && (
        <div className="mt-4 space-y-4">
          <div className="w-56"><SelectField label="Class" value={grade ?? ""} disabled={disabled} onChange={(e) => setGrade(Number(e.target.value))}>{grades.map((g) => <option key={g} value={g}>Grade {g}</option>)}</SelectField></div>
          <fieldset>
            <legend className="text-sm font-medium">Subjects to schedule</legend>
            <div className="mt-2 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {subjects.map((s) => {
                const on = all || picked.has(s.id);
                const opts = forSubject(s.id);
                return (
                  <div key={s.id} className="rounded-lg border border-line p-3">
                    <CheckField label={s.name} checked={on} disabled={disabled} onChange={() => toggle(s.id)} />
                    {on && (
                      <div className="mt-2 space-y-1.5 border-t border-line pt-2" role="group" aria-label={`${s.name} teachers`}>
                        <p className="text-xs font-medium text-muted">Teachers</p>
                        {opts.length === 0 && <p className="text-xs text-amber-700">No teacher is assigned to this class.</p>}
                        {opts.map((t) => <CheckField key={t.teacher_id} label={t.teacher_name} checked={pickedTeachers === null || pickedTeachers.has(t.teacher_id)} disabled={disabled} onChange={() => toggleTeacher(t.teacher_id)} />)}
                      </div>)}
                  </div>);
              })}
            </div>
            <div className="mt-2 flex gap-3 text-xs">
              <button type="button" className="font-semibold text-brand-700 underline" onClick={() => setPicked(null)} disabled={disabled}>Select all subjects</button>
              <button type="button" className="font-semibold text-brand-700 underline" onClick={() => setPickedTeachers(null)} disabled={disabled}>Select all teachers</button></div>
          </fieldset>
          <p className="text-xs text-muted">Lessons of other classes in the approved timetable stay exactly where they are. The selected class is scheduled around them, so a teacher shared between classes (for example Maths in Grade 6 and Grade 7) is never in two classes at the same time.{baseline ? ` Other classes are kept from version ${baseline.version} (${baseline.status.toLowerCase()}).` : " No timetable exists yet, so this is the first class."}</p>
        </div>)}
    </Card>
  );
}

function Summary({ p, limit, setLimit, disabled }: { p: Preflight; limit: number; setLimit: (n: number) => void; disabled: boolean }) {
  const free = p.total_available_slots - p.total_required_lessons;
  return (
    <>
      <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Fact label="Academic year" value={p.academic_year ?? "None"} />
        <Fact label="Sections" value={String(p.sections.length)} />
        <Fact label="Lessons to schedule" value={String(p.total_required_lessons)} hint={`${p.total_available_slots} slots available, ${free} stay free`} />
        <Fact label="Teachers" value={String(p.teachers.length)} />
      </div>
      <div className="mb-6 grid gap-6 lg:grid-cols-2">
        <Card className="p-5">
          <h2 className="text-sm font-semibold">School week</h2>
          <p className="mt-1 text-sm text-muted">{p.working_day_names.join(", ")}</p>
          <ul className="mt-3 divide-y divide-line text-sm" aria-label="Periods">{p.periods.map((x) => (
            <li key={x.number} className="flex items-center justify-between py-1.5"><span>{x.label || x.kind}</span>
              <span className="flex items-center gap-2 text-muted">{x.start && x.end ? `${x.start}–${x.end}` : ""}{x.kind !== "TEACHING" && <Badge tone="gray">{x.kind === "BREAK" ? "Break" : "Lunch"}</Badge>}</span></li>))}</ul>
        </Card>
        <Card className="p-5">
          <h2 className="text-sm font-semibold">Solver time limit</h2>
          <p className="mt-1 text-sm text-muted">A longer limit gives the solver more time to improve the timetable. It stops earlier if it can prove it has the best one.</p>
          <div className="mt-3 w-48"><SelectField label="Time limit" value={limit} disabled={disabled} onChange={(e) => setLimit(Number(e.target.value))}>{LIMITS.map((s) => <option key={s} value={s}>{s} seconds</option>)}</SelectField></div>
        </Card>
      </div>
      <Card className="mb-6">
        <div className="border-b border-line p-4"><h2 className="text-sm font-semibold">Sections</h2></div>
        {p.sections.length === 0 ? <EmptyState title="No schedulable sections" /> : (
          <Table aria-label="Section demand"><thead><tr><Th>Section</Th><Th>Subjects</Th><Th>Lessons / week</Th><Th>Slots</Th><Th>Free</Th></tr></thead>
            <tbody>{p.sections.map((s) => <Tr key={s.section_id}><Td className="font-semibold">{s.section_name}</Td><Td>{s.subjects}</Td><Td>{s.required_periods}</Td><Td>{s.capacity}</Td>
              <Td>{s.free_periods < 0 ? <Badge tone="red">{-s.free_periods} too many</Badge> : s.required_periods === 0 ? <Badge tone="amber">No requirements</Badge> : s.free_periods}</Td></Tr>)}</tbody></Table>)}
      </Card>
      <Card>
        <div className="border-b border-line p-4"><h2 className="text-sm font-semibold">Teacher workload</h2><p className="text-xs text-muted">Periods the assigned sections need, against what each teacher&apos;s availability and limits allow.</p></div>
        <Table aria-label="Teacher capacity"><thead><tr><Th>Teacher</Th><Th>Subject</Th><Th>Sections</Th><Th>Needed</Th><Th>Can teach</Th><Th>Blocked slots</Th></tr></thead>
          <tbody>{p.teachers.map((t) => <Tr key={t.teacher_id}><Td className="font-medium">{t.teacher_name}</Td><Td>{t.subject_name}</Td>
            <Td>{t.sections.length ? t.sections.join(", ") : <span className="text-amber-700">None</span>}</Td>
            <Td>{t.assigned_demand}</Td><Td>{t.over_capacity ? <Badge tone="red">{t.weekly_capacity}</Badge> : t.weekly_capacity}</Td><Td>{t.unavailable_slots}</Td></Tr>)}</tbody></Table>
      </Card>
    </>
  );
}

const Fact = ({ label, value, hint }: { label: string; value: string; hint?: string }) => (
  <Card className="p-5"><p className="text-sm text-muted">{label}</p><p className="mt-1 text-2xl font-semibold tracking-tight">{value}</p>{hint && <p className="mt-1 text-xs text-muted">{hint}</p>}</Card>
);

function ResultCard({ result }: { result: GenerateResult }) {
  const s = solverLabel(result.solver_status);
  const ok = result.status === "DRAFT";
  const v = result.last_validation;
  const issues = ((result.diagnostics as { precheck?: { message: string; severity: string }[] } | null)?.precheck ?? []).filter((i) => i.severity === "error");
  const core = ((result.diagnostics as { infeasibility?: { core?: string[] } } | null)?.infeasibility?.core ?? []);
  return (
    <Card className="mb-6 p-5" aria-label="Generation result">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-base font-semibold">Version {result.version}</h2><StatusBadge status={result.status} />
        <Badge tone={s.tone}>Solver: {s.text}</Badge>
        {v && <Badge tone={v.is_valid ? "green" : "red"}>{v.is_valid ? `Independent validation passed (${v.entries_checked} lessons)` : "Validation found violations"}</Badge>}
      </div>
      <p className="mt-2 text-sm text-muted">{s.detail}</p>
      {!ok && result.message && <div className="mt-3"><InlineAlert>{result.message}</InlineAlert></div>}
      {!ok && (issues.length > 0 || core.length > 0) && (
        <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-ink" aria-label="Diagnostics">{[...issues.map((i) => i.message), ...core].map((m, n) => <li key={n}>{m}</li>)}</ul>)}
      {!ok && <p className="mt-3 text-sm text-muted">Nothing was saved as a timetable. Fix the problems above and generate again.</p>}
      {ok && <div className="mt-4 flex flex-wrap gap-2">
        <Link to={`/results?tt=${result.id}`}><Button>View timetable</Button></Link>
        <Link to={`/approval?tt=${result.id}`}><Button variant="secondary">Review and approve</Button></Link></div>}
    </Card>
  );
}

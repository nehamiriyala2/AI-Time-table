import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Pencil, Printer } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { SelectField } from "../components/ui/Field";
import { EmptyState, ErrorState, InlineAlert, PageSpinner } from "../components/ui/States";
import { useToast } from "../components/ui/Toast";
import { TimetableGrid } from "../components/TimetableGrid";
import { api } from "../lib/api";
import { getErrorMessage } from "../lib/errors";
import { solverLabel } from "../lib/solver";
import { useTimetableChoice } from "../lib/timetables";
import type { GridCell, ScheduleGridData, TimetableSummary } from "../lib/types";
import { StatusBadge } from "./timetableStatus";

type View = "class" | "teacher" | "school";
const TABS: { id: View; label: string }[] = [{ id: "class", label: "Class-wise" }, { id: "teacher", label: "Teacher-wise" }, { id: "school", label: "Whole school" }];
const gradeOf = (name: string) => parseInt(name, 10);

export function ValidationBadge({ t }: { t: TimetableSummary }) {
  const v = t.last_validation;
  if (!v) return <Badge tone="amber">Not validated yet</Badge>;
  return v.is_valid ? <Badge tone="green">Validated: no violations</Badge> : <Badge tone="red">Violations found</Badge>;
}

export function Results({ initialView = "class" }: { initialView?: View }) {
  const { list, usable, chosen, select, params, setParams } = useTimetableChoice();
  const view = (params.get("view") as View | null) ?? initialView;
  const setView = (v: View) => setParams((p) => { const n = new URLSearchParams(p); n.set("view", v); return n; }, { replace: true });

  if (list.isPending) return <PageSpinner label="Loading timetables…" />;
  if (list.isError) return <><PageHeader title="Timetables" /><ErrorState error={list.error} onRetry={() => list.refetch()} title="Could not load timetables" /></>;
  if (!chosen) return <><PageHeader title="Timetables" /><Card><EmptyState title="No timetable yet" description="Generate one to see class-wise, teacher-wise and whole-school views."
    action={<Link to="/generate"><Button>Create AI timetable</Button></Link>} /></Card></>;
  const s = solverLabel(chosen.solver_status);
  return (
    <>
      <PageHeader title="Timetables" subtitle="Everything below is read from the saved timetable, not recalculated in the browser."
        actions={<Button variant="secondary" onClick={() => window.print()}><Printer className="size-4" aria-hidden />Print</Button>} />
      <Card className="no-print mb-5 flex flex-wrap items-end gap-4 p-4">
        <div className="w-60"><SelectField label="Version" value={chosen.id} onChange={(e) => select(Number(e.target.value))}>
          {usable.map((t) => <option key={t.id} value={t.id}>Version {t.version} · {t.status.toLowerCase()}</option>)}</SelectField></div>
        <div className="flex flex-wrap items-center gap-2 pb-1"><StatusBadge status={chosen.status} /><Badge tone={s.tone}>Solver: {s.text}</Badge><ValidationBadge t={chosen} />
          {chosen.status === "DRAFT" && <Link to={`/approval?tt=${chosen.id}`} className="text-sm font-semibold text-brand-700 underline">Review and approve</Link>}</div>
      </Card>
      <div role="tablist" aria-label="Timetable view" className="no-print mb-4 flex gap-1 border-b border-line">
        {TABS.map((t) => <button key={t.id} role="tab" aria-selected={view === t.id} onClick={() => setView(t.id)}
          className={`-mb-px border-b-2 px-4 py-2.5 text-sm font-medium ${view === t.id ? "border-brand-600 text-brand-700" : "border-transparent text-muted hover:text-ink"}`}>{t.label}</button>)}
      </div>
      {view === "class" && <ClassPanel tt={chosen} />}
      {view === "teacher" && <TeacherPanel tt={chosen} />}
      {view === "school" && <SchoolPanel tt={chosen} />}
    </>
  );
}

function usePdf() {
  const toast = useToast();
  return useMutation({ mutationFn: (a: { path: string; params?: Record<string, number> }) => api.downloadPdf(a.path, a.params),
    onSuccess: (name) => toast.success(`Downloaded ${name}`), onError: (e) => toast.error(getErrorMessage(e)) });
}

function ClassPanel({ tt }: { tt: TimetableSummary }) {
  const toast = useToast();
  const qc = useQueryClient();
  const pdf = usePdf();
  const view = useQuery({ queryKey: ["class-view", tt.id], queryFn: () => api.classView(tt.id) });
  const [grade, setGrade] = useState<number | null>(null);
  const [sectionId, setSectionId] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [sel, setSel] = useState<{ id: number; label: string } | null>(null);
  const [editError, setEditError] = useState<string | null>(null);
  const sections = view.data?.sections ?? [];
  const grades = useMemo(() => [...new Set(sections.map((s) => gradeOf(s.owner_name)))].sort((a, b) => a - b), [sections]);
  useEffect(() => { if (sections.length && (grade === null || !grades.includes(grade))) setGrade(grades[0]); }, [sections, grades, grade]);
  const inGrade = sections.filter((s) => gradeOf(s.owner_name) === grade);
  useEffect(() => { if (inGrade.length && !inGrade.some((s) => s.owner_id === sectionId)) setSectionId(inGrade[0].owner_id); }, [inGrade, sectionId]);
  useEffect(() => { setEditing(false); setSel(null); setEditError(null); }, [tt.id]);
  const grid = sections.find((s) => s.owner_id === sectionId);

  const refresh = () => { for (const k of ["class-view", "teacher-view", "timetables", "history", "timetable"]) qc.invalidateQueries({ queryKey: [k] }); };
  const edit = useMutation({
    mutationFn: (a: { kind: "move"; id: number; day: number; period: number } | { kind: "swap"; id: number; other: number }) =>
      a.kind === "move" ? api.moveEntry(tt.id, a.id, { day: a.day, period: a.period }) : api.swapEntries(tt.id, a.id, a.other),
    onSuccess: () => { setSel(null); setEditError(null); refresh(); toast.success("Change saved. The independent validator found no violations."); },
    onError: (e) => setEditError(getErrorMessage(e)),
  });

  if (view.isPending) return <PageSpinner />;
  if (view.isError) return <ErrorState error={view.error} onRetry={() => view.refetch()} title="Could not load the class timetable" />;
  const canEdit = tt.status === "DRAFT";
  return (
    <div className="space-y-4">
      <div className="no-print flex flex-wrap items-end gap-3">
        <div className="w-36"><SelectField label="Class" value={grade ?? ""} onChange={(e) => setGrade(Number(e.target.value))}>{grades.map((g) => <option key={g} value={g}>Grade {g}</option>)}</SelectField></div>
        <div className="w-36"><SelectField label="Section" value={sectionId ?? ""} onChange={(e) => setSectionId(Number(e.target.value))}>{inGrade.map((s) => <option key={s.owner_id} value={s.owner_id}>{s.owner_name}</option>)}</SelectField></div>
        <Button variant="secondary" disabled={!grid} loading={pdf.isPending} onClick={() => pdf.mutate({ path: `/api/v1/timetables/${tt.id}/export/class.pdf`, params: { section_id: sectionId! } })}><Download className="size-4" aria-hidden />PDF for {grid?.owner_name}</Button>
        {canEdit && <Button variant={editing ? "primary" : "secondary"} aria-pressed={editing} onClick={() => { setEditing((v) => !v); setSel(null); setEditError(null); }}><Pencil className="size-4" aria-hidden />{editing ? "Done editing" : "Edit lessons"}</Button>}
      </div>
      {editing && <InlineAlert tone="info">Click a lesson, then click an empty slot to move it, or another lesson to swap them. Every change is checked by the independent validator and rejected, with nothing saved, if it would break a rule. Double periods cannot be moved.{sel && <> Selected: <strong>{sel.label}</strong>.</>}</InlineAlert>}
      {editError && <InlineAlert>{editError}</InlineAlert>}
      {!grid ? <EmptyState title="No sections in this timetable" /> : (
        <TimetableGrid grid={grid} days={view.data.days} kind="class"
          edit={editing ? {
            selectedId: sel?.id ?? null,
            onLesson: (c: GridCell, d, p) => {
              setEditError(null);
              if (!sel) return setSel({ id: c.entry_id, label: `${c.subject} (day ${d + 1}, period ${p})` });
              if (sel.id === c.entry_id) return setSel(null);
              edit.mutate({ kind: "swap", id: sel.id, other: c.entry_id });
            },
            onEmpty: (d, p) => { if (!sel) return setEditError("Select a lesson first, then choose where to move it."); edit.mutate({ kind: "move", id: sel.id, day: d, period: p }); },
          } : undefined} />)}
    </div>
  );
}

function TeacherPanel({ tt }: { tt: TimetableSummary }) {
  const pdf = usePdf();
  const view = useQuery({ queryKey: ["teacher-view", tt.id], queryFn: () => api.teacherView(tt.id) });
  const [id, setId] = useState<number | null>(null);
  const teachers = view.data?.teachers ?? [];
  useEffect(() => { if (teachers.length && !teachers.some((t) => t.owner_id === id)) setId(teachers[0].owner_id); }, [teachers, id]);
  if (view.isPending) return <PageSpinner />;
  if (view.isError) return <ErrorState error={view.error} onRetry={() => view.refetch()} title="Could not load the teacher timetable" />;
  const g = teachers.find((t) => t.owner_id === id);
  const days = view.data.days;
  const teachingRows = g?.rows.filter((r) => r.kind === "TEACHING") ?? [];
  const perDay = days.map((d) => teachingRows.filter((r) => r.cells[String(d)]).length);
  const slots = teachingRows.length * days.length;
  const sectionsTaught = g ? [...new Set(g.rows.flatMap((r) => Object.values(r.cells).map((c) => c.section ?? "")))].filter(Boolean).sort() : [];
  return (
    <div className="space-y-4">
      <div className="no-print flex flex-wrap items-end gap-3">
        <div className="w-60"><SelectField label="Teacher" value={id ?? ""} onChange={(e) => setId(Number(e.target.value))}>{teachers.map((t) => <option key={t.owner_id} value={t.owner_id}>{t.owner_name}</option>)}</SelectField></div>
        <Button variant="secondary" disabled={!g} loading={pdf.isPending} onClick={() => pdf.mutate({ path: `/api/v1/timetables/${tt.id}/export/teacher.pdf`, params: { teacher_id: id! } })}><Download className="size-4" aria-hidden />PDF for {g?.owner_name}</Button>
      </div>
      {g && <>
        <Card className="grid gap-4 p-4 sm:grid-cols-3">
          <div><p className="text-xs text-muted">Teaching periods per week</p><p className="text-2xl font-semibold" data-testid="teacher-total">{g.total_periods}</p></div>
          <div><p className="text-xs text-muted">Free periods per week</p><p className="text-2xl font-semibold">{slots - g.total_periods}</p></div>
          <div><p className="text-xs text-muted">Sections</p><p className="text-sm font-medium">{sectionsTaught.length ? sectionsTaught.join(", ") : "None"}</p></div>
          <div className="sm:col-span-3"><p className="text-xs text-muted">Periods per day</p>
            <ul className="mt-1 flex flex-wrap gap-2" aria-label="Daily workload">{days.map((d, i) => <li key={d}><Badge tone={perDay[i] ? "green" : "gray"}>{["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][d]}: {perDay[i]}</Badge></li>)}</ul></div>
        </Card>
        <TimetableGrid grid={g} days={days} kind="teacher" />
      </>}
    </div>
  );
}

function SchoolPanel({ tt }: { tt: TimetableSummary }) {
  const pdf = usePdf();
  const view = useQuery({ queryKey: ["class-view", tt.id], queryFn: () => api.classView(tt.id) });
  const [grade, setGrade] = useState<number | "all">("all");
  if (view.isPending) return <PageSpinner />;
  if (view.isError) return <ErrorState error={view.error} onRetry={() => view.refetch()} title="Could not load the school timetable" />;
  const all: ScheduleGridData[] = view.data.sections;
  const grades = [...new Set(all.map((s) => gradeOf(s.owner_name)))].sort((a, b) => a - b);
  const shown = all.filter((s) => grade === "all" || gradeOf(s.owner_name) === grade);
  return (
    <div className="space-y-4">
      <div className="no-print flex flex-wrap items-center gap-2">
        <nav aria-label="Jump to section" className="flex flex-wrap gap-1.5">
          <button onClick={() => setGrade("all")} aria-pressed={grade === "all"} className={`rounded-full border px-3 py-1 text-sm ${grade === "all" ? "border-brand-600 bg-brand-50 text-brand-700" : "border-line text-muted"}`}>All grades</button>
          {grades.map((g) => <button key={g} onClick={() => setGrade(g)} aria-pressed={grade === g} className={`rounded-full border px-3 py-1 text-sm ${grade === g ? "border-brand-600 bg-brand-50 text-brand-700" : "border-line text-muted"}`}>Grade {g}</button>)}
        </nav>
        <span className="mx-1 text-muted">|</span>
        {shown.map((s) => <a key={s.owner_id} href={`#sec-${s.owner_id}`} className="rounded px-2 py-1 text-sm font-medium text-brand-700 hover:bg-brand-50">{s.owner_name}</a>)}
        <Button variant="secondary" className="ml-auto" loading={pdf.isPending} onClick={() => pdf.mutate({ path: `/api/v1/timetables/${tt.id}/export/class.pdf` })}><Download className="size-4" aria-hidden />Whole-school PDF</Button>
      </div>
      <p className="text-sm text-muted">{shown.length} of {all.length} sections shown.</p>
      {shown.map((s) => (
        <section key={s.owner_id} id={`sec-${s.owner_id}`} className="print-page scroll-mt-4" aria-label={`Section ${s.owner_name}`}>
          <h2 className="mb-2 text-base font-semibold">{s.owner_name} <span className="text-sm font-normal text-muted">{s.total_periods} periods a week</span></h2>
          <TimetableGrid grid={s} days={view.data.days} kind="class" compact />
        </section>))}
    </div>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { SelectField } from "../components/ui/Field";
import { Modal } from "../components/ui/Modal";
import { EmptyState, ErrorState, InlineAlert, PageSpinner, Skeleton } from "../components/ui/States";
import { Table, Td, Th, Tr } from "../components/ui/Table";
import { useToast } from "../components/ui/Toast";
import { api } from "../lib/api";
import { getErrorMessage } from "../lib/errors";
import { GRADES } from "../lib/schemas";
import type { RequirementItem, SectionOverview, SectionRequirements, SessionType, Subject } from "../lib/types";

export const SESSION_LABEL: Record<SessionType, string> = { REGULAR: "Regular", LAB: "Lab (double)", PRACTICAL: "Practical (double)", ACTIVITY: "Activity / special" };

function useRefreshRequirements() {
  const qc = useQueryClient();
  return () => { for (const k of ["requirements-overview", "section-requirements", "workload", "assignments", "sections", "dashboard"]) qc.invalidateQueries({ queryKey: [k] }); };
}

export function WeeklyRequirements() {
  const [grade, setGrade] = useState<number | "all">("all");
  const [editing, setEditing] = useState<SectionOverview | null>(null);
  const structure = useQuery({ queryKey: ["structure"], queryFn: api.structure });
  const overview = useQuery({ queryKey: ["requirements-overview", grade], queryFn: () => api.requirementsOverview({ grade: grade === "all" ? undefined : grade }) });

  const rows = overview.data ?? [];
  const st = structure.data;
  return (
    <>
      <PageHeader title="Weekly subject requirements" subtitle="How many periods each subject needs per section every week, including double periods for labs and practicals." />
      {st && !st.configured && <div className="mb-4"><InlineAlert tone="info">The school week is not configured yet, so capacity cannot be checked. <Link to="/periods" className="font-semibold underline">Set working days and periods</Link> first.</InlineAlert></div>}
      {st?.configured && <p className="mb-3 text-sm text-muted">Each section has <strong className="text-ink">{st.weekly_capacity}</strong> teaching periods a week ({st.working_days.length} days × {st.teaching_periods_per_day} periods), room for up to <strong className="text-ink">{st.double_capacity}</strong> double periods.</p>}
      <Card>
        <div className="flex flex-wrap items-end gap-3 border-b border-line p-4">
          <div className="w-40"><SelectField label="Grade" value={grade} onChange={(e) => setGrade(e.target.value === "all" ? "all" : Number(e.target.value))}>
            <option value="all">All grades</option>{GRADES.map((g) => <option key={g} value={g}>Grade {g}</option>)}</SelectField></div>
        </div>
        {overview.isPending ? <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading requirements">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10 w-full" />)}</div>
          : overview.isError ? <div className="p-4"><ErrorState error={overview.error} onRetry={() => overview.refetch()} title="Could not load requirements" /></div>
          : rows.length === 0 ? <EmptyState title="No sections" description="Create classes and sections first." action={<Link to="/sections"><Button>Go to Sections</Button></Link>} />
          : (
            <Table aria-label="Section allocation">
              <thead><tr><Th>Section</Th><Th>Subjects</Th><Th>Allocated</Th><Th>Remaining</Th><Th>Status</Th><Th><span className="sr-only">Actions</span></Th></tr></thead>
              <tbody>{rows.map((s) => {
                const over = s.allocated > s.capacity;
                return (
                  <Tr key={s.section_id}>
                    <Td className="font-semibold">{s.section_name} <span className="text-xs font-normal text-muted">{s.academic_year_name}</span></Td>
                    <Td>{s.subjects}</Td>
                    <Td><div className="flex items-center gap-2"><span>{s.allocated} / {s.capacity}</span>
                      <div className="h-1.5 w-24 overflow-hidden rounded-full bg-surface" aria-hidden><div className={over ? "h-full bg-red-500" : "h-full bg-brand-500"} style={{ width: `${s.capacity ? Math.min(100, (s.allocated / s.capacity) * 100) : 0}%` }} /></div></div></Td>
                    <Td>{s.remaining}</Td>
                    <Td>{!s.active ? <Badge tone="gray">Inactive</Badge> : s.subjects === 0 ? <Badge tone="amber">Not configured</Badge>
                      : s.subjects_without_teacher > 0 ? <Badge tone="amber">{s.subjects_without_teacher} without teacher</Badge> : s.remaining > 0 ? <Badge tone="blue">{s.remaining} free periods</Badge> : <Badge tone="green">Full</Badge>}</Td>
                    <Td><div className="flex justify-end"><Button variant="secondary" size="sm" disabled={!st?.configured} onClick={() => setEditing(s)}>Configure {s.section_name}</Button></div></Td>
                  </Tr>);
              })}</tbody>
            </Table>)}
      </Card>
      <Modal open={!!editing} onClose={() => setEditing(null)} title={editing ? `Weekly requirements for ${editing.section_name}` : ""} description="Leave a subject at 0 if the section does not study it.">
        {editing && <SectionEditor section={editing} sections={rows} onClose={() => setEditing(null)} />}
      </Modal>
    </>
  );
}

interface Row { subject: Subject; weekly: string; doubles: string; type: SessionType }

function SectionEditor({ section, sections, onClose }: { section: SectionOverview; sections: SectionOverview[]; onClose: () => void }) {
  const toast = useToast();
  const refresh = useRefreshRequirements();
  const subjects = useQuery({ queryKey: ["subjects", { active: true }], queryFn: () => api.subjects({ active: true }) });
  const current = useQuery({ queryKey: ["section-requirements", section.section_id], queryFn: () => api.sectionRequirements(section.section_id) });
  if (subjects.isPending || current.isPending) return <PageSpinner />;
  if (subjects.isError || current.isError) return <ErrorState error={subjects.error ?? current.error} onRetry={() => { subjects.refetch(); current.refetch(); }} />;
  return <EditorForm section={section} sections={sections} subjects={subjects.data} current={current.data} onClose={onClose} refresh={refresh} toast={toast} />;
}

function EditorForm({ section, sections, subjects, current, onClose, refresh, toast }: {
  section: SectionOverview; sections: SectionOverview[]; subjects: Subject[]; current: SectionRequirements; onClose: () => void; refresh: () => void; toast: ReturnType<typeof useToast>;
}) {
  const build = (c: SectionRequirements): Row[] => subjects.map((s) => {
    const r = c.requirements.find((x) => x.subject_id === s.id);
    return { subject: s, weekly: r ? String(r.weekly_periods) : "0", doubles: r ? String(r.double_blocks) : "0", type: r?.session_type ?? (s.is_practical ? "PRACTICAL" : "REGULAR") };
  });
  const [rows, setRows] = useState<Row[]>(() => build(current));
  const [serverError, setServerError] = useState<string | null>(null);
  const [copyFrom, setCopyFrom] = useState<number | "">("");
  useEffect(() => { setRows(build(current)); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [current]);

  const set = (i: number, patch: Partial<Row>) => setRows((r) => r.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const parsed = rows.map((r) => ({ ...r, w: Number(r.weekly), d: Number(r.doubles) }));
  const bad = (r: (typeof parsed)[number]): string | null => {
    if (!Number.isInteger(r.w) || r.w < 0 || r.weekly.trim() === "") return "Enter a whole number of periods.";
    if (!Number.isInteger(r.d) || r.d < 0 || r.doubles.trim() === "") return "Enter a whole number of doubles.";
    if (r.w === 0) return null;
    if (r.d * 2 > r.w) return `${r.d} double(s) need ${r.d * 2} periods.`;
    if ((r.type === "LAB" || r.type === "PRACTICAL") && r.d < 1) return "A lab or practical needs at least 1 double.";
    return null;
  };
  const used = parsed.filter((r) => r.w > 0);
  const total = used.reduce((a, r) => a + (Number.isFinite(r.w) ? r.w : 0), 0);
  const totalDoubles = used.reduce((a, r) => a + (Number.isFinite(r.d) ? r.d : 0), 0);
  const over = total > current.capacity, overDoubles = totalDoubles > current.double_capacity;
  const rowErrors = parsed.map(bad);
  const blocked = over || overDoubles || rowErrors.some(Boolean);

  const save = useMutation({
    mutationFn: () => api.saveSectionRequirements(section.section_id, used.map((r): RequirementItem => ({ subject_id: r.subject.id, weekly_periods: r.w, double_blocks: r.d, session_type: r.type }))),
    onSuccess: () => { refresh(); toast.success(`Saved requirements for ${section.section_name}`); onClose(); },
    onError: (e) => setServerError(getErrorMessage(e)),
  });
  const copy = useMutation({
    mutationFn: () => api.copyRequirements(section.section_id, copyFrom as number),
    onSuccess: () => { refresh(); toast.success(`Copied requirements into ${section.section_name}`); onClose(); },
    onError: (e) => setServerError(getErrorMessage(e)),
  });
  const others = sections.filter((s) => s.section_id !== section.section_id && s.subjects > 0);

  return (
    <form onSubmit={(e) => { e.preventDefault(); setServerError(null); if (!blocked) save.mutate(); }} noValidate className="space-y-4">
      {serverError && <InlineAlert>{serverError}</InlineAlert>}
      <div className="flex flex-wrap items-center gap-2 text-sm" aria-live="polite">
        <Badge tone={over ? "red" : "green"}>{total} / {current.capacity} periods</Badge>
        <Badge tone={overDoubles ? "red" : "gray"}>{totalDoubles} / {current.double_capacity} doubles</Badge>
        <span className={over ? "font-medium text-red-700" : "text-muted"}>{over ? `${total - current.capacity} too many for one week` : `${current.capacity - total} periods left unallocated`}</span>
      </div>
      <div className="max-h-[50vh] overflow-auto">
        <table className="w-full text-sm" aria-label={`Requirements for ${section.section_name}`}>
          <thead><tr className="text-left text-xs text-muted"><th className="py-1">Subject</th><th>Periods / week</th><th>Double blocks</th><th>Session</th></tr></thead>
          <tbody>{rows.map((r, i) => (
            <tr key={r.subject.id} className="align-top"><td className="py-1.5 pr-2 font-medium">{r.subject.name}</td>
              <td className="pr-2"><input aria-label={`${r.subject.name} periods per week`} inputMode="numeric" value={r.weekly} onChange={(e) => set(i, { weekly: e.target.value })}
                className="h-9 w-20 rounded-lg border border-line px-2 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20" />
                {rowErrors[i] && <p role="alert" className="mt-0.5 text-xs text-red-700">{rowErrors[i]}</p>}</td>
              <td className="pr-2"><input aria-label={`${r.subject.name} double blocks`} inputMode="numeric" value={r.doubles} onChange={(e) => set(i, { doubles: e.target.value })}
                className="h-9 w-20 rounded-lg border border-line px-2 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20" /></td>
              <td><select aria-label={`${r.subject.name} session type`} value={r.type} onChange={(e) => set(i, { type: e.target.value as SessionType })}
                className="h-9 rounded-lg border border-line bg-white px-2">{(Object.keys(SESSION_LABEL) as SessionType[]).map((t) => <option key={t} value={t}>{SESSION_LABEL[t]}</option>)}</select></td></tr>))}</tbody>
        </table>
      </div>
      {others.length > 0 && (
        <div className="flex flex-wrap items-end gap-2 rounded-lg bg-surface p-3">
          <div className="w-44"><SelectField label="Copy from another section" value={copyFrom} onChange={(e) => setCopyFrom(e.target.value ? Number(e.target.value) : "")}>
            <option value="">Choose…</option>{others.map((s) => <option key={s.section_id} value={s.section_id}>{s.section_name}</option>)}</SelectField></div>
          <Button variant="secondary" disabled={copyFrom === ""} loading={copy.isPending} onClick={() => { setServerError(null); copy.mutate(); }}>Copy (replaces current)</Button>
        </div>)}
      <div className="flex justify-end gap-2 border-t border-line pt-4">
        <Button variant="secondary" onClick={onClose} disabled={save.isPending}>Cancel</Button>
        <Button type="submit" loading={save.isPending} disabled={blocked}>Save requirements</Button>
      </div>
    </form>
  );
}

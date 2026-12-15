import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Search, Trash2 } from "lucide-react";
import { useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { SelectField } from "../components/ui/Field";
import { Modal } from "../components/ui/Modal";
import { EmptyState, ErrorState, InlineAlert, Skeleton } from "../components/ui/States";
import { Table, Td, Th, Tr } from "../components/ui/Table";
import { useToast } from "../components/ui/Toast";
import { api } from "../lib/api";
import { getErrorMessage } from "../lib/errors";
import { useDebounced } from "../lib/hooks";
import type { Assignment, Section, Teacher } from "../lib/types";

function useRefreshAssignments() {
  const qc = useQueryClient();
  return () => { for (const k of ["assignments", "workload", "sections", "dashboard", "requirements-overview", "section-requirements"]) qc.invalidateQueries({ queryKey: [k] }); };
}

export function TeacherAssignments() {
  const toast = useToast();
  const refresh = useRefreshAssignments();
  const [teacherId, setTeacherId] = useState<number | "all">("all");
  const [sectionId, setSectionId] = useState<number | "all">("all");
  const [status, setStatus] = useState<"all" | "active" | "inactive">("all");
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim());
  const [adding, setAdding] = useState(false);
  const [toDelete, setToDelete] = useState<Assignment | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const teachers = useQuery({ queryKey: ["teachers", { active: true }], queryFn: () => api.teachers({ active: true }) });
  const sections = useQuery({ queryKey: ["sections", { active: true }], queryFn: () => api.sections({ active: true }) });
  const filter = { teacher_id: teacherId === "all" ? undefined : teacherId, section_id: sectionId === "all" ? undefined : sectionId,
    active: status === "all" ? undefined : status === "active", q: q || undefined };
  const list = useQuery({ queryKey: ["assignments", filter], queryFn: () => api.assignments(filter) });
  const workload = useQuery({ queryKey: ["workload"], queryFn: () => api.workload() });

  const toggle = useMutation({
    mutationFn: (a: Assignment) => api.updateAssignment(a.id, { active: !a.active }),
    onSuccess: (a) => { refresh(); toast.success(`${a.teacher_name} → ${a.section_name} is now ${a.active ? "active" : "inactive"}`); },
    onError: (e) => setActionError(getErrorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (a: Assignment) => api.deleteAssignment(a.id),
    onSuccess: (_d, a) => { setToDelete(null); refresh(); toast.success(`Removed ${a.teacher_name} from ${a.section_name}`); },
    onError: (e) => { setToDelete(null); setActionError(getErrorMessage(e)); },
  });

  const rows = list.data ?? [];
  const filtered = teacherId !== "all" || sectionId !== "all" || status !== "all" || q !== "";
  return (
    <>
      <PageHeader title="Teacher assignments" subtitle="Which teacher teaches which sections. A teacher teaches their primary subject in every section they are assigned to."
        actions={<Button onClick={() => { setActionError(null); setAdding(true); }}><Plus className="size-4" aria-hidden />Assign teacher</Button>} />

      <Card className="mb-6">
        <div className="border-b border-line p-4"><h2 className="text-sm font-semibold text-ink">Teacher workload</h2>
          <p className="text-xs text-muted">Periods per week the assigned sections need, against each teacher&apos;s weekly limit.</p></div>
        {workload.isPending ? <div className="p-4"><Skeleton className="h-10 w-full" /></div>
          : workload.isError ? <div className="p-4"><ErrorState error={workload.error} onRetry={() => workload.refetch()} title="Could not load workload" /></div>
          : workload.data.length === 0 ? <EmptyState title="No teachers yet" description="Add teachers first." />
          : (
            <Table aria-label="Teacher workload">
              <thead><tr><Th>Teacher</Th><Th>Subject</Th><Th>Sections</Th><Th>Needed / limit</Th><Th>Status</Th></tr></thead>
              <tbody>{workload.data.map((w) => (
                <Tr key={w.teacher_id}>
                  <Td className="font-medium">{w.teacher_name}</Td>
                  <Td>{w.subject_name}</Td>
                  <Td>{w.assigned_sections.length ? w.assigned_sections.join(", ") : <span className="text-muted">None</span>}
                    {w.sections_without_requirement.length > 0 && <p className="text-xs text-amber-700">No weekly requirement yet: {w.sections_without_requirement.join(", ")}</p>}</Td>
                  <Td>{w.required_weekly_periods} / {w.max_weekly_periods}{w.utilisation_percent !== null && <span className="text-muted"> ({w.utilisation_percent}%)</span>}</Td>
                  <Td>{w.overloaded ? <Badge tone="red">Overloaded</Badge> : !w.teacher_active ? <Badge tone="gray">Inactive</Badge> : <Badge tone="green">OK</Badge>}</Td>
                </Tr>))}</tbody>
            </Table>)}
      </Card>

      <Card>
        <div className="flex flex-wrap items-end gap-3 border-b border-line p-4">
          <div className="w-48"><SelectField label="Teacher" value={teacherId} onChange={(e) => setTeacherId(e.target.value === "all" ? "all" : Number(e.target.value))}>
            <option value="all">All teachers</option>{teachers.data?.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</SelectField></div>
          <div className="w-40"><SelectField label="Section" value={sectionId} onChange={(e) => setSectionId(e.target.value === "all" ? "all" : Number(e.target.value))}>
            <option value="all">All sections</option>{sections.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</SelectField></div>
          <div className="w-36"><SelectField label="Status" value={status} onChange={(e) => setStatus(e.target.value as typeof status)}>
            <option value="all">All</option><option value="active">Active</option><option value="inactive">Inactive</option></SelectField></div>
          <div className="relative min-w-48 flex-1">
            <label htmlFor="assign-search" className="sr-only">Search assignments</label>
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" aria-hidden />
            <input id="assign-search" type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search teacher or subject…"
              className="h-10 w-full rounded-lg border border-line pl-9 pr-3 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20" />
          </div>
        </div>
        {actionError && <div className="p-4 pb-0"><InlineAlert>{actionError}</InlineAlert></div>}
        {list.isPending ? <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading assignments">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10 w-full" />)}</div>
          : list.isError ? <div className="p-4"><ErrorState error={list.error} onRetry={() => list.refetch()} title="Could not load assignments" /></div>
          : rows.length === 0 ? (filtered ? <EmptyState title="No assignments match your filters" />
              : <EmptyState title="No assignments yet" description="Assign teachers to the sections they teach." action={<Button onClick={() => setAdding(true)}>Assign teacher</Button>} />)
          : (
            <Table aria-label="Assignments">
              <thead><tr><Th>Teacher</Th><Th>Subject</Th><Th>Section</Th><Th>Periods/week</Th><Th>Status</Th><Th><span className="sr-only">Actions</span></Th></tr></thead>
              <tbody>{rows.map((a) => (
                <Tr key={a.id}>
                  <Td className="font-medium">{a.teacher_name}</Td>
                  <Td>{a.subject_name}</Td>
                  <Td>{a.section_name} <span className="text-xs text-muted">{a.academic_year_name}</span></Td>
                  <Td>{a.required_periods ?? <span className="text-amber-700">Not set</span>}</Td>
                  <Td><Badge tone={a.active ? "green" : "gray"}>{a.active ? "Active" : "Inactive"}</Badge></Td>
                  <Td><div className="flex items-center justify-end gap-1">
                    <Button variant="ghost" size="sm" onClick={() => { setActionError(null); toggle.mutate(a); }} loading={toggle.isPending && toggle.variables?.id === a.id}>{a.active ? "Deactivate" : "Activate"}</Button>
                    <button aria-label={`Remove ${a.teacher_name} from ${a.section_name}`} onClick={() => { setActionError(null); setToDelete(a); }}
                      className="rounded-lg p-2 text-muted hover:bg-red-50 hover:text-red-700"><Trash2 className="size-4" /></button>
                  </div></Td>
                </Tr>))}</tbody>
            </Table>)}
      </Card>

      <Modal open={adding} onClose={() => setAdding(false)} title="Assign teacher to sections" description="Pick a teacher, then every section they should teach. Sections they already teach are skipped.">
        {adding && <AssignForm teachers={teachers.data ?? []} sections={sections.data ?? []} onClose={() => setAdding(false)} onDone={refresh} />}
      </Modal>
      <ConfirmDialog open={!!toDelete} title="Remove assignment?" confirmLabel="Remove" busy={remove.isPending} onCancel={() => setToDelete(null)} onConfirm={() => toDelete && remove.mutate(toDelete)}>
        <strong className="text-ink">{toDelete?.teacher_name}</strong> will no longer teach {toDelete?.subject_name} in <strong className="text-ink">{toDelete?.section_name}</strong>. Use Deactivate to keep the record.
      </ConfirmDialog>
    </>
  );
}

function AssignForm({ teachers, sections, onClose, onDone }: { teachers: Teacher[]; sections: Section[]; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [teacherId, setTeacherId] = useState<number | "">("");
  const [picked, setPicked] = useState<number[]>([]);
  const [filterText, setFilterText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const teacher = teachers.find((t) => t.id === teacherId);
  const visible = sections.filter((s) => s.name.toLowerCase().includes(filterText.trim().toLowerCase()));
  const save = useMutation({
    mutationFn: () => api.assignBulk(teacherId as number, picked),
    onSuccess: (r) => {
      onDone();
      toast.success(`Assigned ${r.created.length} section${r.created.length === 1 ? "" : "s"}${r.already_assigned.length ? `; ${r.already_assigned.length} already assigned` : ""}`);
      onClose();
    },
    onError: (e) => setError(getErrorMessage(e)),
  });
  const invalid = teacherId === "" ? "Choose a teacher." : picked.length === 0 ? "Choose at least one section." : null;
  return (
    <form onSubmit={(e) => { e.preventDefault(); setError(null); if (!invalid) save.mutate(); else setError(invalid); }} noValidate className="space-y-4">
      {error && <InlineAlert>{error}</InlineAlert>}
      <SelectField label="Teacher" required value={teacherId} onChange={(e) => setTeacherId(e.target.value ? Number(e.target.value) : "")}>
        <option value="">Select a teacher…</option>{teachers.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</SelectField>
      <div className="rounded-lg bg-surface px-3 py-2 text-sm text-muted">Subject: <strong className="text-ink">{teacher ? teacher.primary_subject_name : "choose a teacher"}</strong></div>
      <fieldset>
        <legend className="mb-1.5 text-sm font-medium text-ink">Sections <span className="text-red-600" aria-hidden>*</span></legend>
        <label htmlFor="section-filter" className="sr-only">Filter sections</label>
        <input id="section-filter" type="search" value={filterText} onChange={(e) => setFilterText(e.target.value)} placeholder="Filter sections…"
          className="mb-2 h-9 w-full rounded-lg border border-line px-3 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20" />
        <div className="grid max-h-56 grid-cols-3 gap-2 overflow-auto sm:grid-cols-4">
          {visible.map((s) => (
            <label key={s.id} className="flex cursor-pointer items-center gap-2 rounded-lg border border-line px-2.5 py-1.5 text-sm hover:border-brand-300">
              <input type="checkbox" checked={picked.includes(s.id)} onChange={(e) => setPicked((p) => e.target.checked ? [...p, s.id] : p.filter((x) => x !== s.id))} className="accent-brand-600" />{s.name}
            </label>))}
          {visible.length === 0 && <p className="col-span-full text-sm text-muted">No active sections match.</p>}
        </div>
      </fieldset>
      <div className="flex justify-end gap-2 border-t border-line pt-4">
        <Button variant="secondary" onClick={onClose} disabled={save.isPending}>Cancel</Button>
        <Button type="submit" loading={save.isPending}>Assign {picked.length || ""} section{picked.length === 1 ? "" : "s"}</Button>
      </div>
    </form>
  );
}

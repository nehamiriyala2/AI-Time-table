import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Pencil, Plus, Search, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useSearchParams } from "react-router-dom";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { CheckField, SelectField, TextField } from "../components/ui/Field";
import { Modal } from "../components/ui/Modal";
import { EmptyState, ErrorState, InlineAlert, PageSpinner, Skeleton } from "../components/ui/States";
import { Table, Td, Th, Tr } from "../components/ui/Table";
import { useToast } from "../components/ui/Toast";
import { api } from "../lib/api";
import { getErrorMessage } from "../lib/errors";
import { useDebounced, useInvalidateStructure, useYears } from "../lib/hooks";
import { GRADES, sectionSchema, type SectionFormValues } from "../lib/schemas";
import type { ClassItem, Section } from "../lib/types";

function usageText(s: Section): string {
  const u = s.usage;
  const parts = [u.requirements && `${u.requirements} requirement${u.requirements > 1 ? "s" : ""}`, u.teacher_assignments && `${u.teacher_assignments} teacher${u.teacher_assignments > 1 ? "s" : ""}`,
    u.timetable_entries && `${u.timetable_entries} lesson${u.timetable_entries > 1 ? "s" : ""}`].filter(Boolean);
  return parts.length ? parts.join(", ") : "Not used yet";
}

export function Sections() {
  const toast = useToast();
  const invalidate = useInvalidateStructure();
  const [params] = useSearchParams();
  const years = useYears();
  const [yearId, setYearId] = useState<number | null>(null);
  const [grade, setGrade] = useState<number | "all">("all");
  const [status, setStatus] = useState<"all" | "active" | "inactive">("all");
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim());
  const classFilter = params.get("class") ? Number(params.get("class")) : undefined;
  const [dialog, setDialog] = useState<{ section: Section | null } | null>(null);
  const [toDelete, setToDelete] = useState<Section | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    if (yearId === null && years.data?.length) setYearId((years.data.find((y) => y.is_current) ?? years.data[0]).id);
  }, [years.data, yearId]);

  const classes = useQuery({ queryKey: ["classes", { yearId }], queryFn: () => api.classes({ academic_year_id: yearId! }), enabled: yearId !== null });
  const query = { academic_year_id: yearId ?? undefined, grade: grade === "all" ? undefined : grade, class_id: classFilter,
    active: status === "all" ? undefined : status === "active", q: q || undefined };
  const sections = useQuery({ queryKey: ["sections", query], queryFn: () => api.sections(query), enabled: yearId !== null });

  const toggle = useMutation({
    mutationFn: (s: Section) => api.updateSection(s.id, { active: !s.active }),
    onSuccess: (s) => { invalidate(); toast.success(`${s.name} is now ${s.active ? "active" : "inactive"}`); },
    onError: (e) => setActionError(getErrorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (s: Section) => api.deleteSection(s.id),
    onSuccess: (_d, s) => { setToDelete(null); invalidate(); toast.success(`Deleted section ${s.name}`); },
    onError: (e) => { setToDelete(null); setActionError(getErrorMessage(e)); },
  });

  if (years.isPending) return <PageSpinner />;
  if (years.isError) return <><PageHeader title="Sections" /><ErrorState error={years.error} onRetry={() => years.refetch()} title="Could not load academic years" /></>;
  const filtered = q !== "" || grade !== "all" || status !== "all" || classFilter !== undefined;
  const list = sections.data ?? [];
  const activeCount = list.filter((s) => s.active).length;

  return (
    <>
      <PageHeader title="Sections" subtitle="Sections such as 6A or 7B. Each belongs to one class and one academic year."
        actions={<Button disabled={!classes.data?.length} onClick={() => { setActionError(null); setDialog({ section: null }); }}><Plus className="size-4" aria-hidden />Add section</Button>} />

      {years.data.length === 0 ? (
        <Card><EmptyState title="No academic year yet" description="Create an academic year and its classes before adding sections."
          action={<Link to="/classes"><Button>Go to Classes</Button></Link>} /></Card>
      ) : (
        <Card>
          <div className="flex flex-wrap items-end gap-3 border-b border-line p-4">
            <div className="w-44"><SelectField label="Academic year" value={yearId ?? ""} onChange={(e) => setYearId(Number(e.target.value))}>
              {years.data.map((y) => <option key={y.id} value={y.id}>{y.name}{y.is_current ? " (current)" : ""}</option>)}</SelectField></div>
            <div className="w-36"><SelectField label="Grade" value={grade} onChange={(e) => setGrade(e.target.value === "all" ? "all" : Number(e.target.value))}>
              <option value="all">All grades</option>{GRADES.map((g) => <option key={g} value={g}>Grade {g}</option>)}</SelectField></div>
            <div className="w-36"><SelectField label="Status" value={status} onChange={(e) => setStatus(e.target.value as typeof status)}>
              <option value="all">All</option><option value="active">Active</option><option value="inactive">Inactive</option></SelectField></div>
            <div className="relative min-w-48 flex-1">
              <label htmlFor="section-search" className="sr-only">Search sections</label>
              <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" aria-hidden />
              <input id="section-search" type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search e.g. 6A…"
                className="h-10 w-full rounded-lg border border-line pl-9 pr-3 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20" />
            </div>
          </div>
          {sections.data && <p className="border-b border-line bg-surface px-4 py-2 text-xs text-muted" aria-live="polite">{list.length} section{list.length === 1 ? "" : "s"} · {activeCount} active</p>}
          {actionError && <div className="p-4 pb-0"><InlineAlert>{actionError}</InlineAlert></div>}

          {sections.isPending ? <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading sections">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-10 w-full" />)}</div>
            : sections.isError ? <div className="p-4"><ErrorState error={sections.error} onRetry={() => sections.refetch()} title="Could not load sections" /></div>
            : list.length === 0 ? (filtered ? <EmptyState title="No sections match your filters" description="Try a different grade, status or search." />
                : classes.data?.length === 0 ? <EmptyState title="Add a class first" description="Sections are created inside a class (grade)." action={<Link to="/classes"><Button>Go to Classes</Button></Link>} />
                : <EmptyState title="No sections yet" description="Add sections such as A and B to a class." action={<Button onClick={() => setDialog({ section: null })}>Add section</Button>} />)
            : (
              <Table aria-label="Sections">
                <thead><tr><Th>Section</Th><Th>Grade</Th><Th>Academic year</Th><Th>Used by</Th><Th>Status</Th><Th><span className="sr-only">Actions</span></Th></tr></thead>
                <tbody>
                  {list.map((s) => (
                    <Tr key={s.id}>
                      <Td className="font-semibold">{s.name}</Td>
                      <Td>Grade {s.grade}</Td>
                      <Td>{s.academic_year_name}</Td>
                      <Td className="text-muted">{usageText(s)}</Td>
                      <Td><Badge tone={s.active ? "green" : "gray"}>{s.active ? "Active" : "Inactive"}</Badge></Td>
                      <Td>
                        <div className="flex items-center justify-end gap-1">
                          <Button variant="ghost" size="sm" onClick={() => { setActionError(null); toggle.mutate(s); }} loading={toggle.isPending && toggle.variables?.id === s.id}>{s.active ? "Deactivate" : "Activate"}</Button>
                          <button aria-label={`Edit ${s.name}`} onClick={() => { setActionError(null); setDialog({ section: s }); }} className="rounded-lg p-2 text-muted hover:bg-surface hover:text-ink"><Pencil className="size-4" /></button>
                          <button aria-label={`Delete ${s.name}`} disabled={s.in_use} title={s.in_use ? "In use: deactivate instead" : undefined}
                            onClick={() => { setActionError(null); setToDelete(s); }}
                            className="rounded-lg p-2 text-muted hover:bg-red-50 hover:text-red-700 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent disabled:hover:text-muted"><Trash2 className="size-4" /></button>
                        </div>
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            )}
        </Card>
      )}

      <Modal open={!!dialog} onClose={() => setDialog(null)} title={dialog?.section ? `Edit section ${dialog.section.name}` : "Add section"}
        description={dialog?.section ? "A section cannot move to another class." : undefined}>
        {dialog && <SectionForm section={dialog.section} classes={classes.data ?? []} defaultClassId={classFilter} onClose={() => setDialog(null)} />}
      </Modal>
      <ConfirmDialog open={!!toDelete} title="Delete section?" confirmLabel="Delete" busy={remove.isPending}
        onCancel={() => setToDelete(null)} onConfirm={() => toDelete && remove.mutate(toDelete)}>
        Section <strong className="text-ink">{toDelete?.name}</strong> ({toDelete?.academic_year_name}) will be removed permanently. Sections with timetable history or configuration cannot be deleted; deactivate them instead.
      </ConfirmDialog>
    </>
  );
}

function SectionForm({ section, classes, defaultClassId, onClose }: { section: Section | null; classes: ClassItem[]; defaultClassId?: number; onClose: () => void }) {
  const toast = useToast();
  const invalidate = useInvalidateStructure();
  const [serverError, setServerError] = useState<string | null>(null);
  const usable = classes.filter((c) => c.active || c.id === section?.class_id);
  const { register, handleSubmit, formState: { errors } } = useForm<SectionFormValues>({
    resolver: zodResolver(sectionSchema),
    defaultValues: { class_id: section?.class_id ?? defaultClassId ?? usable[0]?.id ?? 0, label: section?.label ?? "", active: section?.active ?? true },
  });
  const save = useMutation({
    mutationFn: (v: SectionFormValues) => (section ? api.updateSection(section.id, { label: v.label, active: v.active }) : api.createSection(v)),
    onSuccess: (s) => { invalidate(); toast.success(section ? `Saved section ${s.name}` : `Added section ${s.name}`); onClose(); },
    onError: (e) => setServerError(getErrorMessage(e)),
  });
  return (
    <form onSubmit={handleSubmit((v) => { setServerError(null); save.mutate(v); })} noValidate className="space-y-4">
      {serverError && <InlineAlert>{serverError}</InlineAlert>}
      <SelectField label="Class" required disabled={!!section} defaultValue={section?.class_id} error={errors.class_id?.message}
        {...(section ? {} : register("class_id", { valueAsNumber: true }))}>
        {usable.map((c) => <option key={c.id} value={c.id}>{c.name} · {c.academic_year_name}</option>)}
      </SelectField>
      <TextField label="Section label" required autoComplete="off" hint="Letters or digits, e.g. A, B or 1" className="uppercase" error={errors.label?.message} {...register("label")} />
      <CheckField label="Active" description="Inactive sections are left out of timetable generation; their history is kept." {...register("active")} />
      <div className="flex justify-end gap-2 border-t border-line pt-4">
        <Button variant="secondary" onClick={onClose} disabled={save.isPending}>Cancel</Button>
        <Button type="submit" loading={save.isPending}>{section ? "Save changes" : "Add section"}</Button>
      </div>
    </form>
  );
}

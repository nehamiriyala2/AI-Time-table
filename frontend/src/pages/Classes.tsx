import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { CalendarPlus, Pencil, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router-dom";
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
import { useInvalidateStructure, useYears } from "../lib/hooks";
import { GRADES, classSchema, yearSchema, type ClassFormValues, type YearFormValues } from "../lib/schemas";
import type { AcademicYear, ClassItem } from "../lib/types";

export function Classes() {
  const toast = useToast();
  const invalidate = useInvalidateStructure();
  const years = useYears();
  const [yearId, setYearId] = useState<number | null>(null);
  const [yearDialog, setYearDialog] = useState(false);
  const [classDialog, setClassDialog] = useState<{ cls: ClassItem | null; grade?: number } | null>(null);
  const [toDelete, setToDelete] = useState<ClassItem | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  // default to the current academic year (else the newest)
  useEffect(() => {
    if (yearId === null && years.data?.length) setYearId((years.data.find((y) => y.is_current) ?? years.data[0]).id);
  }, [years.data, yearId]);

  const classes = useQuery({ queryKey: ["classes", { yearId }], queryFn: () => api.classes({ academic_year_id: yearId! }), enabled: yearId !== null });

  const makeCurrent = useMutation({
    mutationFn: (y: AcademicYear) => api.updateYear(y.id, { is_current: true }),
    onSuccess: (y) => { invalidate(); toast.success(`${y.name} is now the current academic year`); },
    onError: (e) => setActionError(getErrorMessage(e)),
  });
  const toggle = useMutation({
    mutationFn: (c: ClassItem) => api.updateClass(c.id, { active: !c.active }),
    onSuccess: (c) => { invalidate(); toast.success(`${c.name} is now ${c.active ? "active" : "inactive"}`); },
    onError: (e) => setActionError(getErrorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (c: ClassItem) => api.deleteClass(c.id),
    onSuccess: (_d, c) => { setToDelete(null); invalidate(); toast.success(`Deleted ${c.name}`); },
    onError: (e) => { setToDelete(null); setActionError(getErrorMessage(e)); },
  });

  if (years.isPending) return <PageSpinner />;
  if (years.isError) return <><PageHeader title="Classes" /><ErrorState error={years.error} onRetry={() => years.refetch()} title="Could not load academic years" /></>;

  const year = years.data.find((y) => y.id === yearId) ?? null;
  const existing = new Set((classes.data ?? []).map((c) => c.grade));

  return (
    <>
      <PageHeader title="Classes" subtitle="Grades 6–10 for each academic year. Sections belong to a class."
        actions={<>
          <Button variant="secondary" onClick={() => setYearDialog(true)}><CalendarPlus className="size-4" aria-hidden />New academic year</Button>
          <Button disabled={!year} onClick={() => { setActionError(null); setClassDialog({ cls: null }); }}><Plus className="size-4" aria-hidden />Add class</Button>
        </>} />

      {years.data.length === 0 ? (
        <Card><EmptyState title="Create an academic year first" description="Classes and sections belong to an academic year (for example 2026-27)."
          action={<Button onClick={() => setYearDialog(true)}>New academic year</Button>} /></Card>
      ) : (
        <>
          <div className="mb-5 flex flex-wrap items-end gap-3">
            <div className="w-56">
              <SelectField label="Academic year" value={yearId ?? ""} onChange={(e) => setYearId(Number(e.target.value))}>
                {years.data.map((y) => <option key={y.id} value={y.id}>{y.name}{y.is_current ? " (current)" : ""}</option>)}
              </SelectField>
            </div>
            {year && (year.is_current ? <Badge tone="green">Current year: used for timetable generation</Badge>
              : <Button variant="secondary" size="sm" loading={makeCurrent.isPending} onClick={() => { setActionError(null); makeCurrent.mutate(year); }}>Make current year</Button>)}
          </div>
          {actionError && <div className="mb-4"><InlineAlert>{actionError}</InlineAlert></div>}

          <section aria-label="Grade overview" className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            {GRADES.map((g) => {
              const c = classes.data?.find((x) => x.grade === g);
              return (
                <Card key={g} className="p-4">
                  <p className="text-sm font-semibold">Grade {g}</p>
                  {classes.isPending ? <Skeleton className="mt-2 h-6 w-20" /> : c ? (
                    <p className="mt-1 text-2xl font-semibold tabular-nums">{c.section_count}<span className="ml-1 text-sm font-normal text-muted">section{c.section_count === 1 ? "" : "s"}</span></p>
                  ) : (
                    <button onClick={() => setClassDialog({ cls: null, grade: g })} className="mt-2 text-sm font-medium text-brand-700 hover:underline">+ Set up Grade {g}</button>
                  )}
                </Card>
              );
            })}
          </section>

          <Card>
            {classes.isPending ? <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading classes">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10 w-full" />)}</div>
              : classes.isError ? <div className="p-4"><ErrorState error={classes.error} onRetry={() => classes.refetch()} title="Could not load classes" /></div>
              : classes.data.length === 0 ? <EmptyState title={`No classes in ${year?.name} yet`} description="Add Grade 6–10 to start creating sections."
                  action={<Button onClick={() => setClassDialog({ cls: null })}>Add class</Button>} />
              : (
                <Table aria-label="Classes">
                  <thead><tr><Th>Class</Th><Th>Academic year</Th><Th className="text-right">Sections</Th><Th>Status</Th><Th><span className="sr-only">Actions</span></Th></tr></thead>
                  <tbody>
                    {classes.data.map((c) => (
                      <Tr key={c.id}>
                        <Td className="font-medium">{c.name}</Td>
                        <Td>{c.academic_year_name}</Td>
                        <Td className="text-right tabular-nums">
                          <Link className="text-brand-700 hover:underline" to={`/sections?class=${c.id}`}>{c.section_count}</Link>
                          {c.section_count !== c.active_section_count && <span className="ml-1 text-xs text-muted">({c.active_section_count} active)</span>}
                        </Td>
                        <Td><Badge tone={c.active ? "green" : "gray"}>{c.active ? "Active" : "Inactive"}</Badge></Td>
                        <Td>
                          <div className="flex items-center justify-end gap-1">
                            <Button variant="ghost" size="sm" onClick={() => { setActionError(null); toggle.mutate(c); }} loading={toggle.isPending && toggle.variables?.id === c.id}>{c.active ? "Deactivate" : "Activate"}</Button>
                            <button aria-label={`Edit ${c.name}`} onClick={() => { setActionError(null); setClassDialog({ cls: c }); }} className="rounded-lg p-2 text-muted hover:bg-surface hover:text-ink"><Pencil className="size-4" /></button>
                            <button aria-label={`Delete ${c.name}`} disabled={c.section_count > 0} title={c.section_count > 0 ? "Has sections: deactivate instead" : undefined}
                              onClick={() => { setActionError(null); setToDelete(c); }}
                              className="rounded-lg p-2 text-muted hover:bg-red-50 hover:text-red-700 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent disabled:hover:text-muted"><Trash2 className="size-4" /></button>
                          </div>
                        </Td>
                      </Tr>
                    ))}
                  </tbody>
                </Table>
              )}
          </Card>
        </>
      )}

      <YearDialog open={yearDialog} onClose={() => setYearDialog(false)} onCreated={(y) => setYearId(y.id)} />
      {year && <ClassDialog open={!!classDialog} state={classDialog} year={year} taken={existing} onClose={() => setClassDialog(null)} />}
      <ConfirmDialog open={!!toDelete} title="Delete class?" confirmLabel="Delete" busy={remove.isPending}
        onCancel={() => setToDelete(null)} onConfirm={() => toDelete && remove.mutate(toDelete)}>
        <strong className="text-ink">{toDelete?.name}</strong> ({toDelete?.academic_year_name}) will be removed permanently.
      </ConfirmDialog>
    </>
  );
}

function YearDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (y: AcademicYear) => void }) {
  return <Modal open={open} onClose={onClose} title="New academic year" description="The first year you create becomes the current year."><YearForm onClose={onClose} onCreated={onCreated} /></Modal>;
}

function YearForm({ onClose, onCreated }: { onClose: () => void; onCreated: (y: AcademicYear) => void }) {
  const toast = useToast();
  const invalidate = useInvalidateStructure();
  const [serverError, setServerError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors } } = useForm<YearFormValues>({ resolver: zodResolver(yearSchema), defaultValues: { name: "", start_date: "", end_date: "" } });
  const save = useMutation({
    mutationFn: (v: YearFormValues) => api.createYear(v),
    onSuccess: (y) => { invalidate(); toast.success(`Created academic year ${y.name}`); onCreated(y); onClose(); },
    onError: (e) => setServerError(getErrorMessage(e)),
  });
  return (
    <form onSubmit={handleSubmit((v) => { setServerError(null); save.mutate(v); })} noValidate className="space-y-4">
      {serverError && <InlineAlert>{serverError}</InlineAlert>}
      <TextField label="Name" required hint="e.g. 2026-27" autoComplete="off" error={errors.name?.message} {...register("name")} />
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField label="Starts" type="date" required error={errors.start_date?.message} {...register("start_date")} />
        <TextField label="Ends" type="date" required error={errors.end_date?.message} {...register("end_date")} />
      </div>
      <div className="flex justify-end gap-2 border-t border-line pt-4">
        <Button variant="secondary" onClick={onClose} disabled={save.isPending}>Cancel</Button>
        <Button type="submit" loading={save.isPending}>Create year</Button>
      </div>
    </form>
  );
}

function ClassDialog({ open, state, year, taken, onClose }: { open: boolean; state: { cls: ClassItem | null; grade?: number } | null; year: AcademicYear; taken: Set<number>; onClose: () => void }) {
  const cls = state?.cls ?? null;
  return (
    <Modal open={open} onClose={onClose} title={cls ? `Edit ${cls.name}` : "Add class"} description={`Academic year ${year.name}`}>
      {state && <ClassForm cls={cls} year={year} taken={taken} initialGrade={state.grade} onClose={onClose} />}
    </Modal>
  );
}

function ClassForm({ cls, year, taken, initialGrade, onClose }: { cls: ClassItem | null; year: AcademicYear; taken: Set<number>; initialGrade?: number; onClose: () => void }) {
  const toast = useToast();
  const invalidate = useInvalidateStructure();
  const [serverError, setServerError] = useState<string | null>(null);
  const available = GRADES.filter((g) => !taken.has(g) || g === cls?.grade);
  const { register, handleSubmit, formState: { errors } } = useForm<ClassFormValues>({
    resolver: zodResolver(classSchema),
    defaultValues: { grade: cls?.grade ?? initialGrade ?? available[0] ?? 6, active: cls?.active ?? true },
  });
  const save = useMutation({
    mutationFn: (v: ClassFormValues) => (cls ? api.updateClass(cls.id, v) : api.createClass({ academic_year_id: year.id, ...v })),
    onSuccess: (c) => { invalidate(); toast.success(cls ? `Saved ${c.name}` : `Added ${c.name}`); onClose(); },
    onError: (e) => setServerError(getErrorMessage(e)),
  });
  const locked = !!cls && cls.section_count > 0;
  return (
    <form onSubmit={handleSubmit((v) => { setServerError(null); save.mutate(v); })} noValidate className="space-y-4">
      {serverError && <InlineAlert>{serverError}</InlineAlert>}
      {!cls && available.length === 0 && <InlineAlert tone="info">All grades (6–10) already exist in {year.name}.</InlineAlert>}
      {/* a natively disabled field is dropped from the submitted values, so a locked grade stays unregistered
          (its value still comes from the form defaults) */}
      <SelectField label="Grade" required disabled={locked} defaultValue={cls?.grade} hint={locked ? "The grade cannot change while the class has sections." : undefined}
        error={errors.grade?.message} {...(locked ? {} : register("grade", { valueAsNumber: true }))}>
        {available.map((g) => <option key={g} value={g}>Grade {g}</option>)}
      </SelectField>
      <CheckField label="Active" description="Inactive classes are left out of timetable generation." {...register("active")} />
      <div className="flex justify-end gap-2 border-t border-line pt-4">
        <Button variant="secondary" onClick={onClose} disabled={save.isPending}>Cancel</Button>
        <Button type="submit" loading={save.isPending} disabled={!cls && available.length === 0}>{cls ? "Save changes" : "Add class"}</Button>
      </div>
    </form>
  );
}

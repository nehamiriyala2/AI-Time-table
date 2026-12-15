import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { CheckField, SelectField, TextField } from "../components/ui/Field";
import { ErrorState, InlineAlert, PageSpinner } from "../components/ui/States";
import { api } from "../lib/api";
import { getErrorMessage, httpStatus } from "../lib/errors";
import { teacherSchema, type TeacherFormValues } from "../lib/schemas";

const DEFAULTS: TeacherFormValues = {
  name: "", primary_subject_id: 0, max_daily_periods: 6, max_weekly_periods: 30, max_consecutive_periods: null, active: true,
};

export function TeacherForm() {
  const { id } = useParams();
  const teacherId = id ? Number(id) : null;
  const editing = teacherId !== null;
  const nav = useNavigate();
  const qc = useQueryClient();
  const [serverError, setServerError] = useState<string | null>(null);

  const subjects = useQuery({ queryKey: ["subjects", "all"], queryFn: () => api.subjects() });
  const teacher = useQuery({ queryKey: ["teacher", teacherId], queryFn: () => api.teacher(teacherId!), enabled: editing });

  const { register, handleSubmit, reset, formState: { errors } } =
    useForm<TeacherFormValues>({ resolver: zodResolver(teacherSchema), defaultValues: DEFAULTS });

  useEffect(() => {
    if (teacher.data) {
      const { id: _id, primary_subject_name: _n, ...rest } = teacher.data;
      reset(rest);
    }
  }, [teacher.data, reset]);

  const save = useMutation({
    mutationFn: (v: TeacherFormValues) => (editing ? api.updateTeacher(teacherId!, v) : api.createTeacher(v)),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["teachers"] });
      qc.invalidateQueries({ queryKey: ["teacher", teacherId] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      nav("/teachers");
    },
    onError: (e) => setServerError(getErrorMessage(e)),
  });

  if (editing && (!Number.isInteger(teacherId) || teacherId! < 1)) return <ErrorState error={new Error("Invalid teacher id.")} title="Not found" />;
  if (subjects.isPending || (editing && teacher.isPending)) return <PageSpinner />;
  if (subjects.isError) return <ErrorState error={subjects.error} onRetry={() => subjects.refetch()} title="Could not load subjects" />;
  if (teacher.isError)
    return <ErrorState error={httpStatus(teacher.error) === 404 ? new Error("This teacher no longer exists.") : teacher.error}
      onRetry={httpStatus(teacher.error) === 404 ? undefined : () => teacher.refetch()} title="Could not load teacher" />;

  const onSubmit = handleSubmit((v) => { setServerError(null); save.mutate(v); });

  return (
    <>
      <PageHeader title={editing ? "Edit teacher" : "Add teacher"} subtitle="Workload limits are enforced as hard constraints during generation." />
      <Card className="max-w-2xl p-6">
        {subjects.data.filter((s) => s.active).length === 0 && !editing ? (
          <InlineAlert tone="info">No active subjects exist yet. Add a subject (Subjects page) before creating a teacher.</InlineAlert>
        ) : (
          <form onSubmit={onSubmit} noValidate className="space-y-5">
            {serverError && <InlineAlert>{serverError}</InlineAlert>}
            <TextField label="Full name" required autoComplete="off" error={errors.name?.message} {...register("name")} />
            <SelectField label="Primary subject" required error={errors.primary_subject_id?.message} {...register("primary_subject_id", { valueAsNumber: true })}>
              <option value={0} disabled>Select a subject…</option>
              {subjects.data.filter((s) => s.active || s.id === teacher.data?.primary_subject_id).map((s) => <option key={s.id} value={s.id}>{s.name}{s.active ? "" : " (inactive)"}</option>)}
            </SelectField>
            <div className="grid gap-4 sm:grid-cols-3">
              <TextField label="Max periods / day" type="number" inputMode="numeric" min={0} max={12} required error={errors.max_daily_periods?.message}
                {...register("max_daily_periods", { valueAsNumber: true })} />
              <TextField label="Max periods / week" type="number" inputMode="numeric" min={0} max={84} required error={errors.max_weekly_periods?.message}
                {...register("max_weekly_periods", { valueAsNumber: true })} />
              <TextField label="Max consecutive" type="number" inputMode="numeric" min={1} max={12} hint="Leave empty for no limit"
                error={errors.max_consecutive_periods?.message} {...register("max_consecutive_periods", { setValueAs: (v) => (v === "" || v == null ? null : Number(v)) })} />
            </div>
            <CheckField label="Active" description="Inactive teachers are ignored when generating a timetable." {...register("active")} />
            <div className="flex justify-end gap-2 border-t border-line pt-5">
              <Link to="/teachers"><Button variant="secondary">Cancel</Button></Link>
              <Button type="submit" loading={save.isPending}>{editing ? "Save changes" : "Create teacher"}</Button>
            </div>
          </form>
        )}
      </Card>
    </>
  );
}

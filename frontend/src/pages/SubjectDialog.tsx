import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Button } from "../components/ui/Button";
import { CheckField, SelectField, TextField } from "../components/ui/Field";
import { Modal } from "../components/ui/Modal";
import { InlineAlert } from "../components/ui/States";
import { useToast } from "../components/ui/Toast";
import { api } from "../lib/api";
import { getErrorMessage } from "../lib/errors";
import { useInvalidateStructure } from "../lib/hooks";
import { subjectSchema, type SubjectFormValues } from "../lib/schemas";
import type { Subject } from "../lib/types";

const EMPTY: SubjectFormValues = { name: "", code: "", description: "", difficulty: 1, allow_consecutive: false, is_practical: false, active: true };

export function SubjectDialog({ open, subject, onClose }: { open: boolean; subject: Subject | null; onClose: () => void }) {
  return (
    <Modal open={open} onClose={onClose} title={subject ? "Edit subject" : "Add subject"}
      description="Difficulty and consecutive-lesson settings are used by the timetable generator.">
      <SubjectForm subject={subject} onClose={onClose} />
    </Modal>
  );
}

function SubjectForm({ subject, onClose }: { subject: Subject | null; onClose: () => void }) {
  const toast = useToast();
  const invalidate = useInvalidateStructure();
  const [serverError, setServerError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors } } = useForm<SubjectFormValues>({
    resolver: zodResolver(subjectSchema),
    defaultValues: subject ? { name: subject.name, code: subject.code, description: subject.description ?? "", difficulty: subject.difficulty,
      allow_consecutive: subject.allow_consecutive, is_practical: subject.is_practical, active: subject.active } : EMPTY,
  });

  const save = useMutation({
    mutationFn: (v: SubjectFormValues) => {
      const body = { ...v, code: v.code.toUpperCase(), description: v.description || null };
      return subject ? api.updateSubject(subject.id, body) : api.createSubject(body);
    },
    onSuccess: (s) => { invalidate(); toast.success(subject ? `Saved “${s.name}”` : `Added “${s.name}”`); onClose(); },
    onError: (e) => setServerError(getErrorMessage(e)),
  });

  return (
    <form onSubmit={handleSubmit((v) => { setServerError(null); save.mutate(v); })} noValidate className="space-y-4">
      {serverError && <InlineAlert>{serverError}</InlineAlert>}
      <div className="grid gap-4 sm:grid-cols-[1fr_9rem]">
        <TextField label="Subject name" required autoComplete="off" error={errors.name?.message} {...register("name")} />
        <TextField label="Code" required autoComplete="off" hint="e.g. MATH" className="uppercase" error={errors.code?.message} {...register("code")} />
      </div>
      <div>
        <label htmlFor="subject-desc" className="mb-1.5 block text-sm font-medium">Description</label>
        <textarea id="subject-desc" rows={2} aria-invalid={!!errors.description} {...register("description")}
          className="w-full rounded-lg border border-line px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20" />
        {errors.description && <p role="alert" className="mt-1 text-xs font-medium text-red-700">{errors.description.message}</p>}
      </div>
      <SelectField label="Difficulty" required error={errors.difficulty?.message} {...register("difficulty", { valueAsNumber: true })}>
        <option value={1}>1 – Light</option><option value={2}>2 – Medium</option><option value={3}>3 – Demanding</option>
      </SelectField>
      <div className="space-y-3">
        <CheckField label="Practical / laboratory subject" description="Marks subjects taught in a lab or workshop." {...register("is_practical")} />
        <CheckField label="Allow consecutive lessons" description="Whether the generator may place this subject back-to-back." {...register("allow_consecutive")} />
        <CheckField label="Active" description="Inactive subjects are not scheduled and cannot be assigned to new teachers." {...register("active")} />
      </div>
      <div className="flex justify-end gap-2 border-t border-line pt-4">
        <Button variant="secondary" onClick={onClose} disabled={save.isPending}>Cancel</Button>
        <Button type="submit" loading={save.isPending}>{subject ? "Save changes" : "Add subject"}</Button>
      </div>
    </form>
  );
}

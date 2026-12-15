import { useMutation, useQuery } from "@tanstack/react-query";
import { Pencil, Plus, Search, Trash2 } from "lucide-react";
import { useState } from "react";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { SelectField } from "../components/ui/Field";
import { EmptyState, ErrorState, InlineAlert, Skeleton } from "../components/ui/States";
import { Table, Td, Th, Tr } from "../components/ui/Table";
import { useToast } from "../components/ui/Toast";
import { api } from "../lib/api";
import { getErrorMessage } from "../lib/errors";
import { useDebounced, useInvalidateStructure } from "../lib/hooks";
import type { Subject } from "../lib/types";
import { SubjectDialog } from "./SubjectDialog";

const DIFFICULTY = ["", "Light", "Medium", "Demanding"];

function usageText(s: Subject): string {
  const u = s.usage;
  const parts = [u.teachers && `${u.teachers} teacher${u.teachers > 1 ? "s" : ""}`, u.requirements && `${u.requirements} requirement${u.requirements > 1 ? "s" : ""}`,
    u.timetable_entries && `${u.timetable_entries} lesson${u.timetable_entries > 1 ? "s" : ""}`].filter(Boolean);
  return parts.length ? parts.join(", ") : "Not used yet";
}

export function Subjects() {
  const toast = useToast();
  const invalidate = useInvalidateStructure();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<"all" | "active" | "inactive">("all");
  const [kind, setKind] = useState<"all" | "practical" | "theory">("all");
  const q = useDebounced(search.trim());
  const [editing, setEditing] = useState<Subject | null>(null);
  const [creating, setCreating] = useState(false);
  const [toDelete, setToDelete] = useState<Subject | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const params = { q: q || undefined, active: status === "all" ? undefined : status === "active", is_practical: kind === "all" ? undefined : kind === "practical" };
  const subjects = useQuery({ queryKey: ["subjects", params], queryFn: () => api.subjects(params) });

  const toggle = useMutation({
    mutationFn: (s: Subject) => api.updateSubject(s.id, { active: !s.active }),
    onSuccess: (s) => { invalidate(); toast.success(`${s.name} is now ${s.active ? "active" : "inactive"}`); },
    onError: (e) => setActionError(getErrorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (s: Subject) => api.deleteSubject(s.id),
    onSuccess: (_d, s) => { setToDelete(null); invalidate(); toast.success(`Deleted “${s.name}”`); },
    onError: (e) => { setToDelete(null); setActionError(getErrorMessage(e)); },
  });

  const filtered = q !== "" || status !== "all" || kind !== "all";
  return (
    <>
      <PageHeader title="Subjects" subtitle="The subjects taught at the school and how the generator should treat them."
        actions={<Button onClick={() => { setActionError(null); setCreating(true); }}><Plus className="size-4" aria-hidden />Add subject</Button>} />
      <Card>
        <div className="flex flex-wrap items-end gap-3 border-b border-line p-4">
          <div className="relative min-w-60 flex-1">
            <label htmlFor="subject-search" className="sr-only">Search subjects</label>
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" aria-hidden />
            <input id="subject-search" type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search by name or code…"
              className="h-10 w-full rounded-lg border border-line pl-9 pr-3 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20" />
          </div>
          <div className="w-40"><SelectField label="Status" value={status} onChange={(e) => setStatus(e.target.value as typeof status)}>
            <option value="all">All</option><option value="active">Active</option><option value="inactive">Inactive</option></SelectField></div>
          <div className="w-40"><SelectField label="Type" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
            <option value="all">All</option><option value="practical">Practical</option><option value="theory">Theory</option></SelectField></div>
        </div>
        {actionError && <div className="p-4 pb-0"><InlineAlert>{actionError}</InlineAlert></div>}

        {subjects.isPending ? (
          <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading subjects">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-10 w-full" />)}</div>
        ) : subjects.isError ? (
          <div className="p-4"><ErrorState error={subjects.error} onRetry={() => subjects.refetch()} title="Could not load subjects" /></div>
        ) : subjects.data.length === 0 ? (
          filtered ? <EmptyState title="No subjects match your filters" description="Try a different search, status or type." />
            : <EmptyState title="No subjects yet" description="Add the subjects your school teaches before creating teachers and weekly requirements."
                action={<Button onClick={() => setCreating(true)}>Add subject</Button>} />
        ) : (
          <Table aria-label="Subjects">
            <thead><tr><Th>Subject</Th><Th>Code</Th><Th>Difficulty</Th><Th>Type</Th><Th>Used by</Th><Th>Status</Th><Th><span className="sr-only">Actions</span></Th></tr></thead>
            <tbody>
              {subjects.data.map((s) => (
                <Tr key={s.id}>
                  <Td><p className="font-medium">{s.name}</p>{s.description && <p className="max-w-xs truncate text-xs text-muted">{s.description}</p>}</Td>
                  <Td><code className="rounded bg-surface px-1.5 py-0.5 text-xs">{s.code}</code></Td>
                  <Td>{DIFFICULTY[s.difficulty]}</Td>
                  <Td>{s.is_practical ? <Badge tone="blue">Practical</Badge> : <span className="text-muted">Theory</span>}</Td>
                  <Td className="text-muted">{usageText(s)}</Td>
                  <Td><Badge tone={s.active ? "green" : "gray"}>{s.active ? "Active" : "Inactive"}</Badge></Td>
                  <Td>
                    <div className="flex items-center justify-end gap-1">
                      <Button variant="ghost" size="sm" onClick={() => { setActionError(null); toggle.mutate(s); }}
                        loading={toggle.isPending && toggle.variables?.id === s.id}>{s.active ? "Deactivate" : "Activate"}</Button>
                      <button aria-label={`Edit ${s.name}`} onClick={() => { setActionError(null); setEditing(s); }} className="rounded-lg p-2 text-muted hover:bg-surface hover:text-ink"><Pencil className="size-4" /></button>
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

      <SubjectDialog open={creating || !!editing} subject={editing} onClose={() => { setCreating(false); setEditing(null); }} />
      <ConfirmDialog open={!!toDelete} title="Delete subject?" confirmLabel="Delete" busy={remove.isPending}
        onCancel={() => setToDelete(null)} onConfirm={() => toDelete && remove.mutate(toDelete)}>
        <strong className="text-ink">{toDelete?.name}</strong> will be removed permanently. Subjects that teachers, weekly requirements or stored timetables use cannot be deleted; deactivate them instead.
      </ConfirmDialog>
    </>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Search, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { SelectField } from "../components/ui/Field";
import { EmptyState, ErrorState, InlineAlert, Skeleton } from "../components/ui/States";
import { Table, Td, Th, Tr } from "../components/ui/Table";
import { api } from "../lib/api";
import { getErrorMessage } from "../lib/errors";
import type { Teacher } from "../lib/types";

type Filter = "all" | "active" | "inactive";

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => { const id = setTimeout(() => setV(value), ms); return () => clearTimeout(id); }, [value, ms]);
  return v;
}

export function Teachers() {
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const q = useDebounced(search.trim());
  const [toDelete, setToDelete] = useState<Teacher | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const active = filter === "all" ? undefined : filter === "active";
  const teachers = useQuery({ queryKey: ["teachers", { q, active }], queryFn: () => api.teachers({ q: q || undefined, active }) });

  const invalidate = () => { qc.invalidateQueries({ queryKey: ["teachers"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); };
  const toggle = useMutation({
    mutationFn: (t: Teacher) => api.updateTeacher(t.id, { active: !t.active }),
    onSuccess: invalidate, onError: (e) => setActionError(getErrorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (t: Teacher) => api.deleteTeacher(t.id),
    onSuccess: () => { setToDelete(null); invalidate(); },
    onError: (e) => { setToDelete(null); setActionError(getErrorMessage(e)); },
  });

  return (
    <>
      <PageHeader title="Teachers" subtitle="Manage the teaching staff and their workload limits."
        actions={<Link to="/teachers/new"><Button><Plus className="size-4" aria-hidden />Add teacher</Button></Link>} />
      <Card>
        <div className="flex flex-wrap items-end gap-3 border-b border-line p-4">
          <div className="relative min-w-60 flex-1">
            <label htmlFor="teacher-search" className="sr-only">Search teachers</label>
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" aria-hidden />
            <input id="teacher-search" type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search by name…"
              className="h-10 w-full rounded-lg border border-line pl-9 pr-3 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20" />
          </div>
          <div className="w-44">
            <SelectField label="Status" value={filter} onChange={(e) => setFilter(e.target.value as Filter)}>
              <option value="all">All</option><option value="active">Active</option><option value="inactive">Inactive</option>
            </SelectField>
          </div>
        </div>

        {actionError && <div className="p-4 pb-0"><InlineAlert>{actionError}</InlineAlert></div>}

        {teachers.isPending ? (
          <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading teachers">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-10 w-full" />)}</div>
        ) : teachers.isError ? (
          <div className="p-4"><ErrorState error={teachers.error} onRetry={() => teachers.refetch()} title="Could not load teachers" /></div>
        ) : teachers.data.length === 0 ? (
          q || filter !== "all"
            ? <EmptyState title="No teachers match your filters" description="Try a different search or status." />
            : <EmptyState title="No teachers yet" description="Add your first teacher to start building the timetable."
                action={<Link to="/teachers/new"><Button>Add teacher</Button></Link>} />
        ) : (
          <Table aria-label="Teachers">
            <thead><tr><Th>Name</Th><Th>Primary subject</Th><Th className="text-right">Daily</Th><Th className="text-right">Weekly</Th><Th className="text-right">Max consecutive</Th><Th>Status</Th><Th><span className="sr-only">Actions</span></Th></tr></thead>
            <tbody>
              {teachers.data.map((t) => (
                <Tr key={t.id}>
                  <Td className="font-medium">{t.name}</Td>
                  <Td>{t.primary_subject_name ?? "—"}</Td>
                  <Td className="text-right tabular-nums">{t.max_daily_periods}</Td>
                  <Td className="text-right tabular-nums">{t.max_weekly_periods}</Td>
                  <Td className="text-right tabular-nums">{t.max_consecutive_periods ?? "—"}</Td>
                  <Td><Badge tone={t.active ? "green" : "gray"}>{t.active ? "Active" : "Inactive"}</Badge></Td>
                  <Td>
                    <div className="flex items-center justify-end gap-1">
                      <Button variant="ghost" size="sm" onClick={() => { setActionError(null); toggle.mutate(t); }}
                        loading={toggle.isPending && toggle.variables?.id === t.id}>{t.active ? "Deactivate" : "Activate"}</Button>
                      <Link to={`/teachers/${t.id}/edit`} aria-label={`Edit ${t.name}`} className="rounded-lg p-2 text-muted hover:bg-surface hover:text-ink"><Pencil className="size-4" /></Link>
                      <button aria-label={`Delete ${t.name}`} onClick={() => { setActionError(null); setToDelete(t); }}
                        className="rounded-lg p-2 text-muted hover:bg-red-50 hover:text-red-700"><Trash2 className="size-4" /></button>
                    </div>
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>

      <ConfirmDialog open={!!toDelete} title="Delete teacher?" confirmLabel="Delete" busy={remove.isPending}
        onCancel={() => setToDelete(null)} onConfirm={() => toDelete && remove.mutate(toDelete)}>
        <strong className="text-ink">{toDelete?.name}</strong> will be removed permanently. Teachers that appear in a stored timetable cannot be deleted; deactivate them instead.
      </ConfirmDialog>
    </>
  );
}

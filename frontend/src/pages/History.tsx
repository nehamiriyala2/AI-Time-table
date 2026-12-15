import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { EmptyState, ErrorState, Skeleton } from "../components/ui/States";
import { Table, Td, Th, Tr } from "../components/ui/Table";
import { api } from "../lib/api";
import { solverLabel } from "../lib/solver";
import { StatusBadge } from "./timetableStatus";

const when = (s: string | null) => (s ? new Date(s).toLocaleString() : "—");

export function History() {
  const q = useQuery({ queryKey: ["history"], queryFn: api.history });
  return (
    <>
      <PageHeader title="Timetable history" subtitle="Every generated version is kept. A new generation never overwrites or deletes an earlier one." />
      <Card>
        {q.isPending ? <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading history"><Skeleton className="h-10 w-full" /><Skeleton className="h-10 w-full" /></div>
          : q.isError ? <div className="p-4"><ErrorState error={q.error} onRetry={() => q.refetch()} title="Could not load the history" /></div>
          : q.data.length === 0 ? <EmptyState title="No timetables yet" action={<Link to="/generate"><Button>Create AI timetable</Button></Link>} />
          : (
            <Table aria-label="Timetable versions">
              <thead><tr><Th>Version</Th><Th>Status</Th><Th>Solver</Th><Th>Lessons</Th><Th>Validation</Th><Th>Created</Th><Th>Approved</Th><Th><span className="sr-only">Open</span></Th></tr></thead>
              <tbody>{q.data.map((h) => (
                <Tr key={h.id}>
                  <Td className="font-semibold">Version {h.version}</Td><Td><StatusBadge status={h.status} /></Td>
                  <Td>{h.solver_status ? <Badge tone={solverLabel(h.solver_status).tone}>{solverLabel(h.solver_status).text}</Badge> : "—"}</Td>
                  <Td>{h.entries}</Td>
                  <Td>{h.is_valid === null ? <Badge tone="gray">Not validated</Badge> : h.is_valid ? <Badge tone="green">Valid</Badge> : <Badge tone="red">Violations</Badge>}</Td>
                  <Td><span className="block">{when(h.created_at)}</span><span className="text-xs text-muted">{h.created_by_email ?? ""}</span></Td>
                  <Td>{h.approved_at ? <><span className="block">{when(h.approved_at)}</span><span className="text-xs text-muted">{h.approved_by_email ?? "unknown user"}</span></> : "—"}</Td>
                  <Td>{h.entries > 0 && <Link className="text-sm font-semibold text-brand-700 underline" to={`/results?tt=${h.id}`}>Open</Link>}</Td>
                </Tr>))}</tbody>
            </Table>)}
      </Card>
    </>
  );
}

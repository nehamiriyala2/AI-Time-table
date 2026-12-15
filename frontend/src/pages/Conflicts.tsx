import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { SelectField } from "../components/ui/Field";
import { EmptyState, ErrorState, InlineAlert, PageSpinner } from "../components/ui/States";
import { api } from "../lib/api";
import { getErrorMessage } from "../lib/errors";
import { useTimetableChoice } from "../lib/timetables";
import { CATEGORIES, categorise } from "../lib/violations";
import type { ValidationResult } from "../lib/types";

export function Conflicts() {
  const qc = useQueryClient();
  const { list, usable, chosen, select } = useTimetableChoice({ preferDraft: true });
  const [result, setResult] = useState<{ id: number; report: ValidationResult } | null>(null);
  const run = useMutation({
    mutationFn: (id: number) => api.validate(id).then((report) => ({ id, report })),
    onSuccess: (r) => { setResult(r); for (const k of ["timetables", "history", "overview"]) qc.invalidateQueries({ queryKey: [k] }); },
  });
  if (list.isPending) return <PageSpinner />;
  if (list.isError) return <><PageHeader title="Validation report" /><ErrorState error={list.error} onRetry={() => list.refetch()} /></>;
  if (!chosen) return <><PageHeader title="Validation report" /><Card><EmptyState title="No timetable to validate" action={<Link to="/generate"><Button>Create AI timetable</Button></Link>} /></Card></>;
  const report = result?.id === chosen.id ? result.report : null;
  const stored = chosen.last_validation;
  const counts = report?.violation_counts ?? stored?.violation_counts ?? {};
  const valid = report ? report.is_valid : stored?.is_valid ?? null;
  const other = categorise(Object.keys(counts)).other;
  return (
    <>
      <PageHeader title="Validation report" subtitle="The independent validator re-checks every rule against the saved lessons. It is the final authority: a timetable with any violation is never shown as valid and cannot be approved."
        actions={<Button loading={run.isPending} onClick={() => run.mutate(chosen.id)}>Run validation now</Button>} />
      <Card className="mb-5 flex flex-wrap items-end gap-4 p-4">
        <div className="w-60"><SelectField label="Version" value={chosen.id} onChange={(e) => select(Number(e.target.value))}>{usable.map((t) => <option key={t.id} value={t.id}>Version {t.version} · {t.status.toLowerCase()}</option>)}</SelectField></div>
        <div className="pb-1">{valid === null ? <Badge tone="amber">Not validated yet</Badge> : valid ? <Badge tone="green">Valid: 0 violations</Badge> : <Badge tone="red">{Object.values(counts).reduce((a, b) => a + b, 0)} violation(s)</Badge>}</div>
      </Card>
      {run.isError && <div className="mb-4"><InlineAlert>{getErrorMessage(run.error)}</InlineAlert></div>}
      {valid === null && <InlineAlert tone="info">This version has not been validated. Run validation to check it.</InlineAlert>}
      <ul className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4" aria-label="Rule checks">
        {CATEGORIES.map((c) => {
          const n = c.codes.reduce((a, code) => a + (counts[code] ?? 0), 0);
          return (
            <li key={c.id}><Card className="p-4">
              <p className="flex items-center gap-2 text-sm font-semibold">{valid === null ? <ShieldAlert className="size-4 text-muted" aria-hidden /> : n ? <ShieldAlert className="size-4 text-red-600" aria-hidden /> : <CheckCircle2 className="size-4 text-brand-600" aria-hidden />}{c.title}</p>
              <p className={`mt-1 text-sm ${n ? "font-medium text-red-700" : "text-muted"}`}>{valid === null ? "Not checked" : n ? `${n} violation${n > 1 ? "s" : ""}` : "No violations"}</p></Card></li>);
        })}
        {other.length > 0 && <li><Card className="p-4"><p className="text-sm font-semibold">Other</p><p className="mt-1 text-sm font-medium text-red-700">{other.reduce((a, c) => a + counts[c], 0)} violation(s)</p></Card></li>}
      </ul>
      {report && !report.is_valid && (
        <Card className="mt-6">
          <div className="border-b border-line p-4"><h2 className="text-sm font-semibold">Violations ({report.violations.length}{report.violations.length >= 500 ? "+" : ""})</h2></div>
          <ul className="divide-y divide-line" aria-label="Violations">{report.violations.map((v, i) => <li key={i} className="px-4 py-3 text-sm"><Badge tone="red">{v.code}</Badge> <span className="ml-1">{v.message}</span></li>)}</ul>
        </Card>)}
    </>
  );
}

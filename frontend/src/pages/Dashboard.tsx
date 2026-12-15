import { useQuery } from "@tanstack/react-query";
import { BookOpen, CalendarCheck, Clock, GraduationCap, Sparkles, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card, PageHeader, StatCard } from "../components/ui/Card";
import { EmptyState, ErrorState, InlineAlert, Skeleton } from "../components/ui/States";
import { api } from "../lib/api";
import { solverLabel } from "../lib/solver";
import type { TimetableBrief } from "../lib/types";
import { StatusBadge } from "./timetableStatus";

const when = (s: string | null) => (s ? new Date(s).toLocaleString() : "—");

export function Dashboard() {
  const summary = useQuery({ queryKey: ["dashboard"], queryFn: api.dashboard });
  const overview = useQuery({ queryKey: ["overview"], queryFn: api.overview });

  if (summary.isError) return <><PageHeader title="Dashboard" /><ErrorState error={summary.error} onRetry={() => summary.refetch()} /></>;
  const s = summary.data, o = overview.data;
  const stat = (v: number | string | null | undefined) => (v === undefined ? <Skeleton className="h-9 w-16" /> : v ?? "Not set");

  return (
    <>
      <PageHeader title={o?.school_name ?? "Dashboard"} subtitle={o?.academic_year ? `Academic year ${o.academic_year}. Live figures from the school database.` : "Live figures from the school database."}
        actions={<Link to="/generate"><Button><Sparkles className="size-4" aria-hidden />Create AI Timetable</Button></Link>} />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatCard label="Active teachers" value={stat(s?.teachers_active)} hint={s ? `${s.teachers_total} in total` : undefined} icon={<Users className="size-5" />} />
        <StatCard label="Subjects" value={stat(s?.subjects_total)} icon={<BookOpen className="size-5" />} />
        <StatCard label="Classes" value={stat(o?.classes_total)} icon={<GraduationCap className="size-5" />} />
        <StatCard label="Sections" value={stat(s?.sections_active)} icon={<GraduationCap className="size-5" />} />
        <StatCard label="Periods per day" value={stat(overview.isPending ? undefined : o?.periods_per_day ?? null)} hint={o ? `${o.working_days} working days` : undefined} icon={<Clock className="size-5" />} />
      </div>
      {o && !o.structure_configured && <div className="mt-4"><InlineAlert tone="info">The school week is not configured yet. <Link className="font-semibold underline" to="/periods">Set working days and periods</Link>.</InlineAlert></div>}

      <div className="mt-8 grid gap-6 lg:grid-cols-2">
        <Card className="p-5" aria-label="Timetable status">
          <h2 className="text-base font-semibold">Timetable status</h2>
          {overview.isPending ? <Skeleton className="mt-4 h-16 w-full" /> : overview.isError ? <div className="mt-3"><ErrorState error={overview.error} onRetry={() => overview.refetch()} /></div> : (
            <dl className="mt-3 space-y-4 text-sm">
              <Row label="Generation" value={o!.generation_in_progress ? <Badge tone="amber">In progress</Badge> : <Badge tone="gray">Idle</Badge>} />
              <Brief label="Last generated" t={o!.latest} verb="Generated" />
              <Brief label="Approved timetable" t={o!.approved} verb="Approved" empty={<span className="flex items-center gap-2 text-amber-800"><CalendarCheck className="size-4" aria-hidden />No timetable is approved yet</span>} />
            </dl>)}
          <div className="mt-5 flex flex-wrap gap-2">
            <Link to="/results"><Button variant="secondary" disabled={!o?.latest}>View timetable</Button></Link>
            <Link to="/approval"><Button variant="secondary" disabled={!o?.latest}>Review & approve</Button></Link>
            <Link to="/history"><Button variant="secondary">History</Button></Link>
          </div>
        </Card>
        <Card className="p-5" aria-label="Recent activity">
          <h2 className="text-base font-semibold">Recent activity</h2>
          {overview.isPending ? <Skeleton className="mt-4 h-16 w-full" /> : overview.isError ? <div className="mt-3"><ErrorState error={overview.error} onRetry={() => overview.refetch()} /></div> : o!.recent_activity.length === 0 ? <EmptyState title="No activity yet" description="Generating or approving a timetable will appear here." />
            : <ul className="mt-3 divide-y divide-line">{o!.recent_activity.map((a, i) => <li key={i} className="py-2.5 text-sm"><p className="font-medium">{a.text}</p><p className="text-xs text-muted">{when(a.at)}</p></li>)}</ul>}
        </Card>
      </div>
    </>
  );
}

const Row = ({ label, value }: { label: string; value: React.ReactNode }) => <div className="flex items-center justify-between gap-3"><dt className="text-muted">{label}</dt><dd>{value}</dd></div>;

function Brief({ label, t, verb, empty }: { label: string; t: TimetableBrief | null; verb: string; empty?: React.ReactNode }) {
  if (!t) return <Row label={label} value={empty ?? <span className="text-muted">None yet</span>} />;
  const sv = solverLabel(t.solver_status);
  return (
    <div><div className="flex items-center justify-between gap-3"><dt className="text-muted">{label}</dt><dd className="font-medium">Version {t.version}</dd></div>
      <div className="mt-1.5 flex flex-wrap items-center gap-2"><StatusBadge status={t.status} />{t.solver_status && <Badge tone={sv.tone}>{sv.text}</Badge>}
        {t.is_valid === true && <Badge tone="green">Validated</Badge>}{t.is_valid === false && <Badge tone="red">Violations</Badge>}</div>
      <p className="mt-1 text-xs text-muted">{verb} {when(t.at)}{t.by_email ? ` by ${t.by_email}` : ""}</p></div>
  );
}

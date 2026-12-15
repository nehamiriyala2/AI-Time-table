import { BarChart3, BookOpen, CalendarCheck, CalendarClock, CalendarDays, ClipboardList, Clock, FileDown, GraduationCap, Layers, LayoutDashboard,
  Link2, Settings as SettingsIcon, ShieldAlert, Sparkles, Table2, Users, UserCheck, type LucideIcon } from "lucide-react";

export interface NavItem {
  to: string; label: string; icon: LucideIcon; group: string;
  /** false = page not built yet; the route shows a placeholder naming the missing backend API. */
  ready: boolean;
  /** Backend endpoints this module still needs (verified absent from the API, see FRONTEND_API_GAPS.md). */
  needs?: string;
}

export const NAV: NavItem[] = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, group: "Overview", ready: true },
  { to: "/teachers", label: "Teachers", icon: Users, group: "School data", ready: true },
  { to: "/subjects", label: "Subjects", icon: BookOpen, group: "School data", ready: true },
  { to: "/classes", label: "Classes", icon: GraduationCap, group: "School data", ready: true },
  { to: "/sections", label: "Sections", icon: Layers, group: "School data", ready: true },
  { to: "/assignments", label: "Teacher assignments", icon: Link2, group: "School data", ready: true },
  { to: "/availability", label: "Teacher availability", icon: UserCheck, group: "School data", ready: true },
  { to: "/requirements", label: "Weekly requirements", icon: ClipboardList, group: "School data", ready: true },
  { to: "/periods", label: "Periods & school week", icon: Clock, group: "Configuration", ready: true },
  { to: "/generate", label: "Create AI timetable", icon: Sparkles, group: "Timetable", ready: true },
  { to: "/results", label: "Results", icon: CalendarDays, group: "Timetable", ready: true },
  { to: "/class-timetable", label: "Class-wise", icon: Table2, group: "Timetable", ready: true },
  { to: "/teacher-timetable", label: "Teacher-wise", icon: CalendarClock, group: "Timetable", ready: true },
  { to: "/conflicts", label: "Validation report", icon: ShieldAlert, group: "Timetable", ready: true },
  { to: "/approval", label: "Review & approve", icon: CalendarCheck, group: "Timetable", ready: true },
  { to: "/history", label: "Timetable history", icon: FileDown, group: "Timetable", ready: true },
  { to: "/stats", label: "Analytics", icon: BarChart3, group: "Insights", ready: false },
  { to: "/settings", label: "Settings", icon: SettingsIcon, group: "Account", ready: true },
];

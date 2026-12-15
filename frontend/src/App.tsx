import { Generator } from "./pages/Generator";
import { Results } from "./pages/Results";
import { Conflicts } from "./pages/Conflicts";
import { Approval } from "./pages/Approval";
import { History } from "./pages/History";
import { TeacherAssignments } from "./pages/TeacherAssignments";
import { TeacherAvailability } from "./pages/TeacherAvailability";
import { WeeklyRequirements } from "./pages/WeeklyRequirements";
import { PeriodSettings } from "./pages/PeriodSettings";
import { Navigate, Route, Routes } from "react-router-dom";
import { AppLayout } from "./components/layout/AppLayout";
import { NAV } from "./nav";
import { ComingSoon } from "./pages/ComingSoon";
import { Classes } from "./pages/Classes";
import { Dashboard } from "./pages/Dashboard";
import { Login } from "./pages/Login";
import { Sections } from "./pages/Sections";
import { Settings } from "./pages/Settings";
import { Subjects } from "./pages/Subjects";
import { TeacherForm } from "./pages/TeacherForm";
import { Teachers } from "./pages/Teachers";

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<AppLayout />}>
        <Route index element={<Dashboard />} />
        <Route path="teachers" element={<Teachers />} />
        <Route path="teachers/new" element={<TeacherForm />} />
        <Route path="teachers/:id/edit" element={<TeacherForm />} />
        <Route path="subjects" element={<Subjects />} />
        <Route path="classes" element={<Classes />} />
        <Route path="sections" element={<Sections />} />
        <Route path="assignments" element={<TeacherAssignments />} />
        <Route path="availability" element={<TeacherAvailability />} />
        <Route path="requirements" element={<WeeklyRequirements />} />
        <Route path="periods" element={<PeriodSettings />} />
        <Route path="generate" element={<Generator />} />
        <Route path="results" element={<Results />} />
        <Route path="class-timetable" element={<Results initialView="class" />} />
        <Route path="teacher-timetable" element={<Results initialView="teacher" />} />
        <Route path="conflicts" element={<Conflicts />} />
        <Route path="approval" element={<Approval />} />
        <Route path="history" element={<History />} />
        <Route path="settings" element={<Settings />} />
        {NAV.filter((n) => !n.ready).map((n) => <Route key={n.to} path={n.to.slice(1)} element={<ComingSoon />} />)}
        <Route path="*" element={<ComingSoon />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
